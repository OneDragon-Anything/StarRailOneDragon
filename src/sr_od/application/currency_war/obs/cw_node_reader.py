"""货币战争备战顶部节点行识别(纯 CV;cw_observation.read_node_sequence 包装接入)。
基础 8 槽(槽 i = 第 1+i 轮),但投资环境会增/改节点 → 每次到备战画面重新识别,HoughCircles 动态定圆不硬编码。
三态:已过(变暗)/ 当前(高亮,节点名标签由 cw_observation 用 OCR 读)/ 未来(亮、无标签)。
未来节点只有图标 → 官方节点图标库圆心附近模板匹配(本体在 cw_node_icon_matcher,三处共用同套模板/尺度/阈值);首领 = 位面最后节点按位置判,头像另走 SIFT 比对。
判态阈值来自单对局实证,跨对局/版本可能漂移 → 多样本校准。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.utils.file_utils import get_project_root
from sr_od.application.currency_war.obs.cw_node_icon_matcher import (
    ICON_NODE_KINDS,
    ICON_TM_THR,
    match_icon_near,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

#: 节点行区域(备战顶部,含 boss 节点)。权威源 = screen_info 备战屏「区域-节点条」area,
#: cw_observation.read_node_sequence 经 _area_rect 读 yml;本常量仅作纯 CV 测试与 yml 缺失兜底,漂移以 yml 为准。
NODE_ROW_RECT: tuple[int, int, int, int] = (544, 24, 1406, 106)
# 判态阈值:STATE_S_UPCOMING 分未来(S 低)与当前/过去;STATE_V_CURRENT 分当前(亮)与过去。
# V_MIN_UPCOMING = 变暗过去节点的亮度门:变暗的过去节点饱和度也掉进未来区间,仅按 S 判会误判成未来,
# 下游图标匹配/采集钩子被污染;S 低且 V 低于此门 → 判过去。取 80:真未来实测 min 84 留余量。
STATE_S_UPCOMING: float = 60.0
STATE_V_CURRENT: float = 67.0
V_MIN_UPCOMING: float = 80.0
# 首领槽(最右槽)参选 cur_idx 的当轮资格线:首领当轮时游戏给头像画金色装饰框+星光,
# 未到无框,占比直接检测这个框——V 绝对阈值不可用(V 是头像本体亮度,当轮 [123.0, 157.6]
# 对未到 [63.0, 117.8] 间隙仅 5.2,亮首领 upcoming 态还正落金格 V 带内与真当前格赛跑)。
# 取 0.25:boss_gold_ratio 当轮 0.428~0.574(增熵/深穹/金血三首领)对未到 0.000~0.063
# (四首领)零重叠,当轮最小值为未到最大值的 6.8 倍,取间隙中点,双向余量 0.178/0.187。
BOSS_CURRENT_GOLD_RATIO: float = 0.25
# 金色占比采样半径(patch 56×56,与 boss SIFT 头像比对同一块几何)
_BOSS_PATCH_R: int = 28
# 圆心采样半径(HSV 判态用此窗,实证 R=18 稳)
_SAMPLE_R: int = 18


@dataclass
class NodeSlot:
    """节点行一个槽的识别结果。坐标都是节点行裁图上的像素。"""

    idx: int                       # 槽号(左→右 0..)
    cx: int                        # 圆心 x(节点行裁图坐标)
    cy: int                        # 圆心 y(节点行裁图坐标;采集未识别图标定位用)
    state: str                     # past / current / upcoming
    node_type: str | None          # 节点类型(未来格 = 认出的图标在 ICON_NODE_KINDS 里的类型;图标没对上、图标没有类型词〔如茶歇〕、当前、过去 = None;当前类型由节点名标签定)
    icon_dist: float | None        # 图标匹配距离 = 1 − 匹配分(未来格,越小越像;和节点序列 TokenCell.icon_dist 同名同记法);当前 / 过去 = None
    boss: str | None = None        # 最右槽 SIFT 命中的 boss 名(见 classify boss 分支;None=非 boss 位/未命中)
    icon: str | None = None        # 对上的图标名(cw_node_icon_matcher.NODE_ICON_NAMES 之一);没对上 = None
    boss_good: int | None = None   # 最右槽首领头像比对的好匹配数(boss 命中时才有;节点序列的首领格记它)


#: boss SIFT 命中判据:好匹配 ≥ BOSS_SIFT_MIN_GOOD 且 ≥ BOSS_SIFT_RATIO × 次名(断层分离,防次名撞分)。
#: 用 SIFT 因模板匹配对「图鉴全彩 vs 节点红框小图」跨渲染态不可行;SIFT 局部特征对底色/缩放鲁棒。
BOSS_SIFT_MIN_GOOD: int = 3
BOSS_SIFT_RATIO: float = 2.0

#: 节点条上头像裁片仅 ~56px 宽,原尺寸特征点太少、与相近模板分不开;比对前按这些倍数放大到接近模板(128px)尺寸。
#: 两个倍数各比一次,都过断层门且认出同一家才算命中——单个倍数偶然过线的不算。
#: 标定见 sr-od-test/test/sr_od/application/currency_war/obs/test_cw_node_reader.py。
BOSS_SMALL_PATCH_SCALES: tuple[int, ...] = (2, 3)


def load_boss_templates(templates_dir: Path) -> dict[str, tuple]:
    """加载 boss 头像 SIFT 模板库 → {boss名: (keypoints, descriptors)};目录制,键 = 公司目录名 = svc.boss_mechanics 规范名。
    模板 = assets/template/cw_boss_avatar/<公司名>/raw.png(原尺度 128px,alpha 合成实机底色 RGB(34,30,61));同目录 mask.png/src.png 当前链不消费。
    通道:imdecode → GRAY(SIFT 单通道,通道序无关)。
    """
    out: dict[str, tuple] = {}
    sift = cv2.SIFT_create(nfeatures=2000)
    for p in sorted(templates_dir.glob('*/raw.png')):
        img = cv2_utils_read_rgb_gray(str(p))
        if img is None:
            continue
        kp, des = sift.detectAndCompute(img, None)
        if des is not None and len(kp) >= 4:
            out[p.parent.name] = (kp, des)
    return out


#: 项目模板库里的首领头像模板(``get_boss_templates`` 的缓存,进程内只加载一次)。
_BOSS_TEMPLATES: dict[str, tuple] | None = None


def get_boss_templates() -> dict[str, tuple]:
    """项目模板库 ``assets/template/cw_boss_avatar`` 里的首领头像模板,进程内只加载一次。

    读首领头像的三处(备战顶部那一行、位面详情的大图标、位面过渡的节点行)共用这一份。
    目录不存在 = 空库,首领头像一律认不出。
    """
    global _BOSS_TEMPLATES
    if _BOSS_TEMPLATES is None:
        d = get_project_root() / 'assets' / 'template' / 'cw_boss_avatar'
        _BOSS_TEMPLATES = load_boss_templates(d) if d.is_dir() else {}
    return _BOSS_TEMPLATES


def cv2_utils_read_rgb_gray(path: str) -> np.ndarray | None:
    """模板图 → 灰度(imdecode BGR → 灰度;SIFT 只用单通道,通道序无关)。"""
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def match_boss_sift(patch_gray: np.ndarray,
                    boss_templates: dict[str, tuple],
                    scales: tuple[int, ...] = (1,)) -> tuple[str, int] | None:
    """boss 候选小图(灰度)× SIFT 模板库 → (boss 名,好匹配数) | None(未命中)。
    Lowe 0.75 比率筛好匹配,判据 BOSS_SIFT_MIN_GOOD/BOSS_SIFT_RATIO(断层分离,防次名撞分);小图(~60px)特征少,单方向(模板→节点)匹配。
    scales = 比对前放大候选图的倍数,各比一次:都过断层门且认出同一家才命中,好匹配数取各倍数最小;缺省原尺寸比一次(位面详情大图标用),节点条小图传 BOSS_SMALL_PATCH_SCALES。
    """
    if not boss_templates:
        return None
    sift = cv2.SIFT_create(nfeatures=2000)
    bf = cv2.BFMatcher()
    hit_name: str | None = None
    hit_good = 0
    for scale in scales:
        patch = patch_gray if scale == 1 else cv2.resize(
            patch_gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        kp, des = sift.detectAndCompute(patch, None)
        if des is None or len(kp) < 4:
            return None
        scores: list[tuple[int, str]] = []
        for name, (_kp_t, des_t) in boss_templates.items():
            matches = bf.knnMatch(des_t, des, k=2)
            good = [m for m, n in (mn for mn in matches if len(mn) == 2)
                    if m.distance < 0.75 * n.distance]
            scores.append((len(good), name))
        scores.sort(reverse=True)
        g1, n1 = scores[0]
        g2 = scores[1][0] if len(scores) > 1 else 0
        if g1 < BOSS_SIFT_MIN_GOOD or g1 < BOSS_SIFT_RATIO * max(g2, 1):
            return None
        if hit_name is not None and n1 != hit_name:
            return None
        hit_name = n1
        hit_good = g1 if hit_good == 0 else min(hit_good, g1)
    return (hit_name, hit_good) if hit_name is not None else None


def detect_node_circles(row_gray: np.ndarray) -> list[tuple[int, int, int]]:
    """节点行灰度图 → 圆心列表 [(cx, cy, r)](左→右排)。HoughCircles(3x 放大提小圆信噪比)。"""
    big = cv2.resize(row_gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    circ = cv2.HoughCircles(big, cv2.HOUGH_GRADIENT, dp=1, minDist=200,
                            param1=60, param2=40, minRadius=30, maxRadius=75)
    if circ is None:
        return []
    return sorted((int(x / 3), int(y / 3), int(r / 3)) for x, y, r in np.round(circ[0]).astype(int))


def boss_gold_ratio(row_rgb: np.ndarray, cx: int, cy: int) -> float:
    """首领槽圆心处 R28 patch(边长 2×_BOSS_PATCH_R,与 boss SIFT 头像比对同一块几何)
    内金色像素占比(S≥100 且色相 15~35,HSV 按 RGB 输入)——当轮首领头像金色装饰框的直接检测。
    """
    patch = row_rgb[max(0, cy - _BOSS_PATCH_R):cy + _BOSS_PATCH_R,
                    max(0, cx - _BOSS_PATCH_R):cx + _BOSS_PATCH_R]
    hsv = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)
    h, s = hsv[:, :, 0], hsv[:, :, 1]
    return float(((s >= 100) & (h >= 15) & (h <= 35)).sum()) / h.size


def _circle_state(row_rgb: np.ndarray, cx: int, cy: int) -> str:
    """圆的态(已过/当前/未来):圆心采样窗(半径 _SAMPLE_R)HSV 平均 S + V 判定,RGB 输入。
    S ≥ STATE_S_UPCOMING → 按 V 分 current/past;低饱和时 V < V_MIN_UPCOMING = 变暗的过去节点(单看 S 会误判未来),V 够亮 = upcoming。
    HSV 用 RGB2HSV(通道序与输入一致;S/V 对 RGB/BGR 序无关,本函数不用 H)。
    """
    x0, x1 = max(0, cx - _SAMPLE_R), cx + _SAMPLE_R
    y0, y1 = max(0, cy - _SAMPLE_R), cy + _SAMPLE_R
    reg = row_rgb[y0:y1, x0:x1]
    hsv = cv2.cvtColor(reg, cv2.COLOR_RGB2HSV)
    s = float(hsv[:, :, 1].mean())
    v = float(hsv[:, :, 2].mean())
    if s >= STATE_S_UPCOMING:
        return 'current' if v > STATE_V_CURRENT else 'past'
    if v < V_MIN_UPCOMING:
        return 'past'   # 低饱和且暗 = 变暗过去节点(非未来)
    return 'upcoming'


def classify_node_row(row_rgb: np.ndarray, icon_templates: dict[str, MatLike] | None,
                      boss_templates: dict[str, tuple] | None = None) -> list[NodeSlot]:
    """节点行裁图(RGB,框架截图通道)→ 槽识别列表,左→右;纯 CV,模板由调用方传入。
    通道:输入 RGB 内部转灰度(RGB2GRAY),模板也是灰度,两侧同口径;测试 fixture 经 imdecode 读到的是 BGR,要先翻成 RGB 再传。
    判态两段:HSV 定当前槽(S ≥ STATE_S_UPCOMING 且 V > STATE_V_CURRENT),再按位置先验——当前槽左侧一律 past、右侧一律 upcoming。
    未来格圆心附近对官方图标库认图标:匹配分 ≥ ICON_TM_THR 且图标有类型词 → node_type(菱形 = battle);没对上(icon = None,上层触发采集钩子)或无类型词(如茶歇)→ node_type = None、icon 照给。
    boss_templates 非空时最右槽走 SIFT 比对头像库:命中 → boss/boss_good,未命中 None 不猜;最右槽 node_type 恒清空(头像圆对符号图标无意义)。
    """
    gray = cv2.cvtColor(row_rgb, cv2.COLOR_RGB2GRAY)
    circles = detect_node_circles(gray)
    slots: list[NodeSlot] = []
    # 当前槽下标(circles/slot 序号)= 过各自 current 资格门的槽里取 V 峰,不取首个命中
    # (悬停会把 past 提亮成伪 current 使首中点左移);金格门(S ≥ STATE_S_UPCOMING 且
    # V > STATE_V_CURRENT)下走过未杀光的战斗格带红标记,S 与金色当前格互有胜负,金色
    # 当前格 V 全场显著最高;首领槽(最右槽)S 恒过门,参选走当轮资格线
    # boss_gold_ratio ≥ BOSS_CURRENT_GOLD_RATIO(未到 boss 退赛、当轮过线),
    # 不同竞争者各用各的线。
    cur_idx = -1
    _best_v = -1.0
    _last_i = len(circles) - 1
    for i, (cx, cy, _r) in enumerate(circles):
        hsv = cv2.cvtColor(row_rgb[max(0, cy - _SAMPLE_R):cy + _SAMPLE_R,
                                   max(0, cx - _SAMPLE_R):cx + _SAMPLE_R], cv2.COLOR_RGB2HSV)
        s = float(hsv[:, :, 1].mean())
        v = float(hsv[:, :, 2].mean())
        if i == _last_i:
            _passes = (s >= STATE_S_UPCOMING
                       and boss_gold_ratio(row_rgb, cx, cy) >= BOSS_CURRENT_GOLD_RATIO)
        else:
            _passes = s >= STATE_S_UPCOMING and v > STATE_V_CURRENT
        if _passes and v > _best_v:
            _best_v = v
            cur_idx = i
    for i, (cx, cy, _r) in enumerate(circles):
        if cur_idx >= 0:
            state = 'current' if i == cur_idx else ('past' if i < cur_idx else 'upcoming')
        else:
            state = _circle_state(row_rgb, cx, cy)   # 无当前识别标志(罕见)→ 旧单特征兜底
        slot = NodeSlot(idx=i, cx=cx, cy=cy, state=state, node_type=None, icon_dist=None)
        if state == 'upcoming':
            hit = match_icon_near(gray, cx, cy, icon_templates)
            if hit is not None:
                score, name = hit
                slot.icon_dist = round(1.0 - score, 4)   # 没对上时也留着最像那个的距离,日志用
                if score >= ICON_TM_THR:
                    slot.icon = name
                    slot.node_type = ICON_NODE_KINDS.get(name)
        slots.append(slot)
    # boss 槽:最右槽 SIFT(位置判——首领恒为位面最后节点;动态槽数,不锁 9)
    if boss_templates and slots:
        _b = slots[-1]
        _b.node_type = None   # 头像圆对符号图标模板没有意义:最右槽的类型只由下面的头像比对定
        _rr = int(_b.cy and _SAMPLE_R * 1.6)   # boss 图标更大(r22 vs 15-20),采样窗放宽
        _rr = max(_rr, _SAMPLE_R)
        _patch = gray[max(0, _b.cy - _rr):_b.cy + _rr,
                      max(0, _b.cx - _rr):_b.cx + _rr]
        if _patch.size >= 400:
            _hit = match_boss_sift(_patch, boss_templates, BOSS_SMALL_PATCH_SCALES)
            if _hit is not None:
                _b.boss, _b.boss_good = _hit
    return slots


def current_slot_icon_type(row_rgb: np.ndarray, slot: NodeSlot,
                           icon_templates: dict[str, MatLike] | None) -> tuple[str | None, float]:
    """当前槽(高亮态)圆心对官方图标库 → (类型, 图标匹配距离);和 classify_node_row 认未来格是同一个匹配,只从 slot 取圆心,不影响 classify 的赋值。
    匹配分不到 ICON_TM_THR、或对上的图标没有类型词 → (None, 距离)(无有效命中,票弃权)。
    输入 RGB(框架截图通道,同 classify_node_row)。
    """
    if not icon_templates:
        return None, float('inf')
    gray = cv2.cvtColor(row_rgb, cv2.COLOR_RGB2GRAY)
    hit = match_icon_near(gray, slot.cx, slot.cy, icon_templates)
    if hit is None:
        return None, float('inf')
    score, icon = hit
    if score < ICON_TM_THR:
        return None, 1.0 - score
    return ICON_NODE_KINDS.get(icon), 1.0 - score
