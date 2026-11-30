"""货币战争 节点图标匹配:拿官方节点图标库做模板匹配,认出一条节点上每个图标是哪一种。

三处节点条都调它——位面详情底部的节点条、位面过渡画面底部那一行(整条扫描找图标)、备战画面顶部的
节点行(先找圆,再在圆心附近认图标):三处画的是同一套图标,只是位置不同,渲染大小靠多尺度兜住。
模板 = 官方节点图标原图,``assets/template/cw_plane_node_icons/``;每个图标叫什么、哪些名字有实机标签证据,
见那个目录的 README.md。

纯 CV:输入是灰度图裁片和它在 1080p 画面上的左上角,输出是 1080p 坐标;模板加载走 module 级缓存。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.utils import cv2_utils
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log

if TYPE_CHECKING:
    from cv2.typing import MatLike

#: 模板匹配阈值。分离度(灰度多尺度口径,位面详情存档帧族 + 实机帧实测):真节点 0.84-0.95
#: (最低 = 当前节点的金环高亮态 0.842);噪声(当前节点的位置标记、伙伴贴纸碎片、连接线端点)全部 ≤0.75,
#: 且中心 y 都落在节点行中线之外 → 阈值 0.80,调用方另按位置收窄。
#: 标定与回归:测试仓 test_cw_plane_detail_obs.py(位面详情)、test_cw_plane_transition_obs.py(位面过渡)、
#: test_cw_node_reader.py(备战节点行)。
ICON_TM_THR: float = 0.80

#: 节点图标多尺度扫描档:官方图标原尺寸 128px,实机渲染整徽约 32-36px(比例 ≈0.25-0.28);
#: 跨帧渲染尺度微变(当前节点金环放大渲染实测掉到 0.28 档以下会丢分)→ 0.20-0.32 七档取最高分,
#: 步长 0.02 覆盖 ±10% 尺度漂移(先例 = cw_left_panels_obs._BANNER_TM_SCALES 的多尺度纪律)。
ICON_TM_SCALES: tuple[float, ...] = (0.20, 0.22, 0.24, 0.26, 0.28, 0.30, 0.32)

#: 同一个节点被多个模板、多个尺度命中时,各响应的中心重合;相邻节点的圆心距在两条节点上都 ≥135
#: (位面详情实测 135.6 ~ 181.2,位面过渡底部那一行实测 136 ~ 182)→ 去重容差取其半,两侧余量充足。
ICON_MERGE_TOL: int = 60

#: 圆心附近认图标的小窗半径:图标整徽约 32-36px,外圈圆约 46px,找圆得到的圆心有两三个像素的抖动,
#: 30 把整个圆连抖动都盖住。
ICON_SEARCH_HALF: int = 30

#: 模板库里的图标名(= 模板文件名)。前六个的游戏内名字有证据,后四个按图标的样子叫,见 README.md。
NODE_ICON_NAMES: tuple[str, ...] = (
    'battle', 'encounter', 'supply', 'reward', 'tea_break',
    'boss', 'diamond', 'main_star', 'planet', 'skip',
)

#: 图标名 → 节点类型(写进节点序列和节点台账用的词,词表 = ``cw_node_schedule.NODE_KINDS``)。
#: 只收游戏里见过类型名标签的图标:交叉剑 = 战斗、三叉箭头 = 遭遇、星徽宝箱 = 奖励(位面详情、备战顶部
#: 节点行下方的节点名标签直证),购物袋 = 补给、翼形徽章 = 首领(README.md 的证据栏)。菱形(diamond)是
#: 什么节点没有核实,不在表里;茶杯和另外三种图标没有对应的类型词。表里没有的图标,消费方记成「没认出」,
#: 图标名照样给。
ICON_NODE_KINDS: dict[str, str] = {
    'battle': 'battle', 'encounter': 'encounter', 'supply': 'supply',
    'reward': 'reward', 'boss': 'boss',
}

_template_cache: dict[str, MatLike] | None = None
_template_loaded: bool = False


def load_node_icon_templates() -> dict[str, MatLike] | None:
    """加载节点图标模板(灰度;module 级缓存,幂等;缺文件 → 该枚跳过,全缺 → None)。

    模板已按黑底合成,灰度 = 白形暗底,与实机圆徽里的图标同构,所以直接和画面的灰度裁片比。
    """
    global _template_cache, _template_loaded
    if not _template_loaded:
        _template_loaded = True
        cache: dict[str, MatLike] = {}
        base = get_project_root() / 'assets' / 'template' / 'cw_plane_node_icons'
        for name in NODE_ICON_NAMES:
            p = base / f'{name}.webp'
            if not p.is_file():
                log.warning(f'[cw] 节点图标模板缺失:{p}(该类型本帧不检出)')
                continue
            img = cv2_utils.read_image(str(p))
            if img is None:
                log.warning(f'[cw] 节点图标模板解码失败:{p}')
                continue
            cache[name] = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        _template_cache = cache or None
    return _template_cache


def collect_icon_peaks(band_gray: MatLike, x1: int, y1: int,
                       thr: float = ICON_TM_THR) -> list[tuple[float, str, int, int]]:
    """节点条灰度裁片 × 全部模板 × 全部尺度做模板匹配,取峰值。

    Args:
        band_gray: 节点条裁片(灰度)。
        x1: 裁片左上角在 1080p 画面上的 x。
        y1: 裁片左上角在 1080p 画面上的 y。
        thr: 匹配分数下限。

    Returns:
        ``(score, 图标名, cx, cy)`` 列表,cx/cy = 峰值中心的 1080p 坐标;峰值 = 3x3 邻域内最大的那些点。
        同一个节点会有多条(多个模板、多个尺度各一条),去重见 :func:`merge_icon_peaks`。
    """
    cands: list[tuple[float, str, int, int]] = []
    for name, tm in (load_node_icon_templates() or {}).items():
        for s in ICON_TM_SCALES:
            t2 = cv2.resize(tm, (max(8, int(tm.shape[1] * s)),
                                 max(8, int(tm.shape[0] * s))),
                            interpolation=cv2.INTER_AREA)
            if band_gray.shape[0] < t2.shape[0] or band_gray.shape[1] < t2.shape[1]:
                continue
            res = cv2.matchTemplate(band_gray, t2, cv2.TM_CCOEFF_NORMED)
            dil = cv2.dilate(res, np.ones((3, 3), np.uint8))
            mask = (res >= dil - 1e-6) & (res >= thr)
            ys, xs = np.nonzero(mask)
            for yy, xx in zip(ys.tolist(), xs.tolist(), strict=True):
                cands.append((float(res[yy, xx]), name,
                              x1 + xx + t2.shape[1] // 2,
                              y1 + yy + t2.shape[0] // 2))
    return cands


def merge_icon_peaks(cands: list[tuple[float, str, int, int]],
                     tol: int = ICON_MERGE_TOL) -> list[tuple[float, str, int, int]]:
    """跨模板、跨尺度去重:按分数从高到低,中心曼哈顿距 ≤ ``tol`` 的算同一个节点,只留分最高的那条。

    返回按 x 从左到右排好序的 ``(score, 图标名, cx, cy)``。
    """
    kept: list[tuple[float, str, int, int]] = []
    for c in sorted(cands, key=lambda t: -t[0]):
        if all(abs(c[2] - k[2]) + abs(c[3] - k[3]) > tol for k in kept):
            kept.append(c)
    kept.sort(key=lambda t: t[2])
    return kept


def match_icon_near(gray: MatLike, cx: int, cy: int,
                    templates: dict[str, MatLike] | None) -> tuple[float, str] | None:
    """已经知道圆心时认这一格的图标:在圆心附近的小窗里,全部图标 × 全部尺度做模板匹配,取最像的那个。

    和整条扫描(:func:`collect_icon_peaks`)的匹配口径相同(同一组尺度、同样的灰度归一化相关),
    只是把搜索范围收到一个圆的周围,所以同一格只会给出一个答案,不需要再去重。

    Args:
        gray: 节点行灰度图。
        cx: 圆心 x(灰度图坐标)。
        cy: 圆心 y(灰度图坐标)。
        templates: 图标名 → 灰度模板(:func:`load_node_icon_templates` 的产物);空 = 不认。

    Returns:
        ``(匹配分, 图标名)``;模板为空、或小窗装不下任何一档模板 = None。匹配分不到 ``ICON_TM_THR``
        的这里照样返回最像的那个和它的分数,由调用方按「没认出」处理。
    """
    if not templates:
        return None
    h, w = gray.shape[:2]
    win = gray[max(0, cy - ICON_SEARCH_HALF):min(h, cy + ICON_SEARCH_HALF),
               max(0, cx - ICON_SEARCH_HALF):min(w, cx + ICON_SEARCH_HALF)]
    if win.size == 0:
        return None
    best: tuple[float, str] | None = None
    for name, tm in templates.items():
        for s in ICON_TM_SCALES:
            t2 = cv2.resize(tm, (max(8, int(tm.shape[1] * s)), max(8, int(tm.shape[0] * s))),
                            interpolation=cv2.INTER_AREA)
            if win.shape[0] < t2.shape[0] or win.shape[1] < t2.shape[1]:
                continue
            score = float(cv2.minMaxLoc(cv2.matchTemplate(win, t2, cv2.TM_CCOEFF_NORMED))[1])
            if best is None or score > best[0]:
                best = (score, name)
    return best
