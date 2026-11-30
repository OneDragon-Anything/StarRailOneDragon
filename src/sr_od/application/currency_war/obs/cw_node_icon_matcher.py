"""货币战争 节点图标匹配:拿官方节点图标库做模板匹配,认出一条节点上每个图标是哪一种。

位面详情底部的节点条和位面过渡画面底部那一行都调它:两处画的是同一套图标,只是位置不同,渲染大小
靠多尺度扫描兜住。模板 = 官方节点图标原图,``assets/template/cw_plane_node_icons/``;每个图标叫什么、
哪些名字有实机标签证据,见那个目录的 README.md。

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
#: 标定与回归:测试仓 test_cw_plane_detail_obs.py(位面详情)、test_cw_plane_transition_obs.py(位面过渡)。
ICON_TM_THR: float = 0.80

#: 节点图标多尺度扫描档:官方图标原尺寸 128px,实机渲染整徽约 32-36px(比例 ≈0.25-0.28);
#: 跨帧渲染尺度微变(当前节点金环放大渲染实测掉到 0.28 档以下会丢分)→ 0.20-0.32 七档取最高分,
#: 步长 0.02 覆盖 ±10% 尺度漂移(先例 = cw_left_panels_obs._BANNER_TM_SCALES 的多尺度纪律)。
ICON_TM_SCALES: tuple[float, ...] = (0.20, 0.22, 0.24, 0.26, 0.28, 0.30, 0.32)

#: 同一个节点被多个模板、多个尺度命中时,各响应的中心重合;相邻节点的圆心距在两条节点上都 ≥135
#: (位面详情实测 135.6 ~ 181.2,位面过渡底部那一行实测 136 ~ 182)→ 去重容差取其半,两侧余量充足。
ICON_MERGE_TOL: int = 60

#: 模板库里的图标名(= 模板文件名)。前六个的游戏内名字有证据,后四个按图标的样子叫,见 README.md。
NODE_ICON_NAMES: tuple[str, ...] = (
    'battle', 'encounter', 'supply', 'reward', 'tea_break',
    'boss', 'diamond', 'main_star', 'planet', 'skip',
)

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
