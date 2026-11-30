"""货币战争 **备战顶部节点行识别**(纯 CV;``cw_observation.read_node_sequence`` 包装接入)。

节点行(备战顶部)模型:
- 基础 8 槽(槽 i = 第 1+i 轮),但投资环境会增/改节点(人身意外险 + 补给 / 战争边疆 战斗→遭遇)→
  **每次到备战画面重新识别**,``detect_node_circles`` HoughCircles 动态定圆(圆位置/数量会变,不硬编码)。
- 三态:已过(变暗)/ 当前(高亮,带节点名标签)/ 未来(亮、无标签)。
- 当前节点有节点名文字标签(``cw_observation.read_node_sequence`` 用 OCR 读);未来节点只有图标 → 拿官方
  节点图标库在圆心附近做模板匹配(匹配本体在 ``cw_node_icon_matcher``,和位面详情、位面过渡共用同一套
  模板、尺度和阈值)。
- 节点类型:战斗 / 奖励 / 遭遇 / 补给 四种靠图标认 + 首领(= 位面最后节点,按位置判,头像另走 SIFT 比对)。

⚠️ 判态阈值来自单对局实证,跨对局/版本可能漂移 → 多样本校准。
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

#: 节点行区域(备战顶部;含 boss 节点,用户给权威范围已实测确认:旧值
#: 右界 1280 把 boss 圆(~x1354,r22)截在带外——生产从未检出过 boss 节点就是
#: 这条右界截的)。**单一源 = screen_info 备战屏「区域-节点条」area**;
#: ``cw_observation.read_node_sequence`` 经 ``_area_rect`` 读 yml 传入,
#: 本常量仅作纯 CV 测试与 yml 缺失时的兜底(两者漂移以 yml 为准)。
NODE_ROW_RECT: tuple[int, int, int, int] = (544, 24, 1406, 106)
# 判态阈值(单对局实证 + V 门修正):
# - S 分:未来(低 20-37) vs 当前/过去(高 81-136)——S<60 → 未来;
# - V 分:当前(高 69-132) vs 过去(低 39-65)——V>67 → 当前,else 过去;
# - **V 下限门(63 张误报实证)**:变暗的**过去**节点饱和度 S 也降到未来区间
#   (S<60)→ 仅按 S 判会把过去节点判成未来(实测 63 张「未识别误报」全是此类),下游
#   图标匹配/采集钩子全被污染。真未来节点亮(V 84-99),变暗过去节点暗(V 47-88 mean 67)
#   → 加 V≥V_MIN_UPCOMING 双门:V 低于此且 S 低 → 判「过去(变暗)」而非未来。
#   取 80(真未来实测 min 84 留 4 余量;变暗样本 mean 67 大半拦下)。
STATE_S_UPCOMING: float = 60.0
STATE_V_CURRENT: float = 67.0
V_MIN_UPCOMING: float = 80.0
# 圆心采样半径(HSV 判态用此窗,实证 R=18 稳)
_SAMPLE_R: int = 18


@dataclass
class NodeSlot:
    """节点行一个槽的识别结果。坐标都是节点行裁图上的像素。"""

    idx: int                       # 槽号(左→右 0..)
    cx: int                        # 圆心 x(节点行裁图坐标)
    cy: int                        # 圆心 y(节点行裁图坐标;采集未识别图标定位用)
    state: str                     # past / current / upcoming
    node_type: str | None          # 节点类型(未来格 = 认出的图标在 ICON_NODE_KINDS 里的类型;图标没对上、图标没有类型词〔菱形、茶歇〕、当前、过去 = None;当前类型由节点名标签定)
    icon_dist: float | None        # 图标匹配距离 = 1 − 匹配分(未来格,越小越像;和节点序列 TokenCell.icon_dist 同名同记法);当前 / 过去 = None
    boss: str | None = None        # 最右槽 SIFT 命中的 boss 名(见 classify boss 分支;None=非 boss 位/未命中)
    icon: str | None = None        # 对上的图标名(cw_node_icon_matcher.NODE_ICON_NAMES 之一);没对上 = None
    boss_good: int | None = None   # 最右槽首领头像比对的好匹配数(boss 命中时才有;节点序列的首领格记它)


#: boss SIFT 命中判据(佩佩局已实测确认:巨鹿生物制药 好匹配 5 vs 次名
#: 金血记忆体联盟 1,5:1 断层):好匹配 ≥3 且 ≥2×次名。TM 五版全败(图鉴
#: 全彩+底色 vs 节点红框小图跨渲染态),SIFT 抓局部特征对底色/缩放鲁棒
#: (与角色立绘识别同机制)。
BOSS_SIFT_MIN_GOOD: int = 3
BOSS_SIFT_RATIO: float = 2.0

#: 节点条上首领头像小图比对前的放大倍数。节点条上的头像裁片只有 56 像素宽,原尺寸能提取的特征点只有
#: 30 到 50 个,对的模板和相近的模板分不开,有的帧连第一名都是别的公司;放大到和模板(128 像素)相近的
#: 尺寸再比,第一名和第二名的差距才拉开。两个倍数各比一次,都过断层门且认出同一家才算命中:单个倍数
#: 偶然过线的不算(有的帧两个倍数的第一名各不相同)。标定见测试
#: sr-od-test/test/sr_od/application/currency_war/obs/test_cw_node_reader.py 的
#: ``test_prep_row_boss_avatar_needs_upscaled_comparison``,和同目录 test_cw_plane_transition_obs.py 的
#: ``test_current_season_frames_read_plane_row_and_boss``。
BOSS_SMALL_PATCH_SCALES: tuple[int, ...] = (2, 3)


def load_boss_templates(templates_dir: Path) -> dict[str, tuple]:
    """加载 boss 头像 SIFT 模板库 → ``{boss名: (keypoints, descriptors)}``。

    主源 = 统一模板库 ``assets/template/cw_boss_avatar/<公司名>/raw.png``
    (目录制,键 = 公司目录名 = ``cw_enemy_data.BOSS_MECHANICS`` 规范名;
    对齐 character_avatar 库形态)。raw.png = 原尺度 128px 模板 + alpha 合成
    实机大图标域底色 RGB(34,30,61)——经 60 帧实机语料回归(22 正命中/38 负
    零误报)验证的唯一形态,论证与数字见 skills/sr-od-dev-currency-war/design/
    boss-avatar-library-integration.md。同目录 ``mask.png`` = 透明通道掩码,
    备后续「忽略透明通道匹配」升级(当前链不消费);``src.png`` = 原始透明底
    素材存档(溯源)。旧平铺库 ``currency_war/boss_avatar`` 已退役,不再回退。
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

    Lowe 0.75 比率筛好匹配;命中判据 ``BOSS_SIFT_MIN_GOOD``/``BOSS_SIFT_RATIO``
    (断层分离,防次名撞分)。节点小图(~60px)特征少,单方向(模板→节点)匹配。
    ``scales`` = 比对前把候选图放大的倍数,每个倍数各比一次:都过断层门且认出同一家才命中,
    好匹配数取各倍数里最小的。缺省原尺寸比一次(位面详情的大图标用);节点条上的小图传
    ``BOSS_SMALL_PATCH_SCALES``。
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


def _circle_state(row_rgb: np.ndarray, cx: int, cy: int) -> str:
    """圆的态(已过/当前/未来)via HSV 平均饱和度 S + 亮度 V(采样窗 _SAMPLE_R;RGB 输入)。

    判定序(修正):
    1. S ≥ STATE_S_UPCOMING(高饱和)→ 当前/过去:V > STATE_V_CURRENT → current else past;
    2. S < 60(低饱和)但 **V < V_MIN_UPCOMING(暗)** → **past(变暗的过去节点** —— 饱和度
       随亮度一起降,单看 S 会把它误判未来,63 张误报实证);
    3. S < 60 且 V ≥ V_MIN_UPCOMING(低饱和且亮)→ upcoming(真未来,灰白图标亮底)。
    HSV 转换用 RGB2HSV(通道序与输入一致;S/V 对 RGB/BGR 序无关,H 通道有序但本函数不用)。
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
    """节点行裁图(**RGB**,框架截图通道)→ 槽识别列表。纯 CV;模板由调用方传入。

    通道:输入 RGB,内部转灰度(``RGB2GRAY``)再匹配;模板也是灰度(``load_node_icon_templates`` 的产物),
    两侧同口径。测试 fixture 经 imdecode 读到的是 BGR,要先翻成 RGB 再传。

    - HoughCircles 动态定圆(数量/位置随投资环境变)。
    - **两段判态**:
      ① HSV 找「当前槽」:S ≥ STATE_S_UPCOMING 且 V > STATE_V_CURRENT(高饱和高亮,独一);
      ② **位置先验**:节点行时间左→右递进 —— 当前槽左侧一律 past(变暗图标,HSV 单特征
         与真未来交叠 V 79-99 vs 87-88 分不开,63 张误报实证),右侧一律 upcoming。
    - 未来圆在圆心附近拿官方图标库认图标(``cw_node_icon_matcher.match_icon_near``):匹配分 ≥
      ``ICON_TM_THR`` 且图标在 ``ICON_NODE_KINDS`` 里 → ``node_type`` = 那个类型;图标没对上
      (``icon`` = None,上层触发采集钩子,如新节点类型)、或对上了但图标没有类型词(菱形、茶歇)
      → ``node_type`` = None、``icon`` 照给。当前 / 过去的格子不认图标(当前类型由上层读节点名标签定,
      见 cw_observation.read_node_sequence)。
    - **boss 槽**:``boss_templates`` 非空时,**最右槽**(首领=位面最后节点,
      既有位置判,动态槽数适应——投资环境增删节点不锁槽号)SIFT 交叉核对 boss 头像库
      (``match_boss_sift``;红框彩色头像 vs 图鉴全彩模板,TM 五版实证跨渲染态不可行,
      SIFT 局部特征鲁棒)。命中 → ``NodeSlot.boss`` = 首领名、``boss_good`` = 好匹配数;未命中 → None(保守,不猜)。
      头像圆对符号图标模板没有意义,最右槽即使被图标匹配撞上类型也清掉。
    """
    gray = cv2.cvtColor(row_rgb, cv2.COLOR_RGB2GRAY)
    circles = detect_node_circles(gray)
    slots: list[NodeSlot] = []
    # 定位当前槽:取**全场饱和峰**(S 最大且满足 current 门)而非首个命中 —— 光标
    # 悬停会把 past 提亮成伪 current,首个命中的识别标志会左移(左侧变暗图标被划成 upcoming 污染匹配)。
    # 真当前槽 = 高饱和高亮(节点的彩色描边),全场唯一显著峰;取 S 峰值更稳。
    cur_idx = -1
    _best_s = -1.0
    for i, (cx, cy, _r) in enumerate(circles):
        hsv = cv2.cvtColor(row_rgb[max(0, cy - _SAMPLE_R):cy + _SAMPLE_R,
                                   max(0, cx - _SAMPLE_R):cx + _SAMPLE_R], cv2.COLOR_RGB2HSV)
        s = float(hsv[:, :, 1].mean())
        v = float(hsv[:, :, 2].mean())
        if s >= STATE_S_UPCOMING and v > STATE_V_CURRENT and s > _best_s:
            _best_s = s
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
    """三票校验·票C:当前槽(高亮态)的图标对官方图标库 → (类型, 图标匹配距离)。

    和 ``classify_node_row`` 认未来格是同一个匹配(``match_icon_near``),只是当前槽的圆心从 ``slot``
    取;不依赖 / 不影响 classify 给未来格的赋值。匹配分不到 ``ICON_TM_THR``、或对上的图标没有类型词
    → (None, 距离)(无有效命中,票弃权)。输入 RGB(框架截图通道,同 classify)。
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
