"""货币战争 位面过渡画面的读法:底部节点行(金色圆盘那个位面的全部节点)、当前位面号、点空白推进的坐标。

这块画面上,底部那一行是金色圆盘那个位面的节点,从左到右排成一排圆:走过的格子图标变灰,没走过的亮着,
最右一格是首领头像。格数不固定(默认位面 1 九格、位面 2 和 3 七格;带「人身意外险」这类会加节点的投资环境
会更多),所以每次从画面上找圆,不按固定格数排。开局和刚换位面时全是亮的;画面在位面中途也会出现
(存档帧:位面 1 打到奖励节点时),那时有灰有亮。

入口是 :func:`read_plane_transition_frame`(认一遍),不点击、不截图、不写状态——写状态在
``observe_plane_transition_screen``。链值构造 :func:`build_transition_chain` 把读数拼成状态容器的节点序列。
全项目只有 ``observe_plane_transition_screen``(operations/cw_screen/cw_screen_plane_transition_observer.py)
调它们:画面 op 和画面观察器调的都是那一个函数,识别只有这一段。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.utils.file_utils import get_project_root
from sr_od.application.currency_war.kernel.cw_game_state import (
    NodeChain,
    TokenCell,
)
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect
from sr_od.application.currency_war.obs.cw_node_icon_matcher import (
    ICON_NODE_KINDS,
    collect_icon_peaks,
    merge_icon_peaks,
)
from sr_od.application.currency_war.obs.cw_node_reader import (
    load_boss_templates,
    match_boss_sift,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 位面过渡画面名(assets/game_data/screen_info/currency_war_plane_transition.yml)。
PLANE_TRANSITION_SCREEN: str = '货币战争-位面过渡'
#: 「点击空白处继续」提示的文字区域(画面 op 的入口门用它)。
A_PROMPT: str = '提示-点击空白继续'
#: 点一下就能推进的空白区域。
A_BLANK: str = '区域-空白点击'
#: 底部节点行的读带(圆心 y≈850,圆点从 x≈415 排到 x≈1506)。
A_NODE_ROW: str = '读区-底部节点行'
#: 三个位面圆盘的读区,下标 i 对应位面 i+1;哪个是金的,底部那一行就是哪个位面的。
A_DISCS: tuple[str, ...] = ('读区-位面圆盘1', '读区-位面圆盘2', '读区-位面圆盘3')

#: 圆盘里金色像素(H 15-40、S≥120、V≥120)的占比至少这么多,才算「当前位面的金盘」。
#: 存档帧实测:金盘 0.63-0.66,另两个 0.00。
GOLD_MIN_FRACTION: float = 0.25

#: 圆心取样半径:判走过 / 认图标都只看圆心周围这一块。
_SAMPLE_R: int = 12
#: 圆心内亮像素(V>200)的占比不超过这么多 = 走过了(图标变灰)。存档帧实测:走过的 0.00,
#: 没走过的 0.36-0.69。最右一格是首领头像,亮暗不按这条判。
PASSED_BRIGHT_MAX: float = 0.15

#: 图标匹配中心离圆心不超过这么多像素,就算这个圆的图标(存档帧实测两者相差 ≤2)。
HIT_ASSIGN_TOL: int = 20

#: 首领头像比对的取样半径(存档帧实测:半径 28 能比,22 不够、40 太大)。
#: 这一屏的首领头像比对分辨力弱,比不中是常态:头像小、偏暗,存档帧实测对的模板 10-12 个好匹配、
#: 相近的别的模板 5-8 个,常常过不了「领先第二名 2 倍」的线;比不中时最右一格在节点序列里记 none。
BOSS_PATCH_R: int = 28

_boss_templates: dict[str, tuple] | None = None


@dataclass
class TransitionNode:
    """底部节点行的一格。坐标是 1920×1080 画面上的像素。

    Attributes:
        idx: 格号,从左到右从 0 数(= 该位面第 idx+1 轮)。
        cx: 圆心 x。
        cy: 圆心 y。
        passed: 走过了(图标变灰)。最右一格恒 False。
        icon: 认出的图标名(``cw_node_icon_matcher.NODE_ICON_NAMES`` 之一);走过的格子 / 没认出 / 最右一格 = None。
        score: 图标匹配分(0-1);icon 为 None 时 None。
        boss: 最右一格:首领头像比对命中的首领名;没命中 / 不是最右一格 = None。
        boss_good: 首领头像比对的好匹配数;没命中 = None。
    """

    idx: int
    cx: int
    cy: int
    passed: bool = False
    icon: str | None = None
    score: float | None = None
    boss: str | None = None
    boss_good: int | None = None


@dataclass
class PlaneTransitionFrameReading:
    """位面过渡一帧的读数(认一遍的产物)。

    Attributes:
        plane: 金色圆盘是哪个位面(1-3);三个圆盘里找不出金的 = None。
        nodes: 底部节点行,从左到右;读带没建档 / 一个圆都没找到 = 空表。
        continue_point: 「区域-空白点击」的中心 (x, y);区域没建档 = None。
    """

    plane: int | None = None
    nodes: list[TransitionNode] = field(default_factory=list)
    continue_point: tuple[int, int] | None = None


def read_gold_plane(ctx: SrContext, screen: MatLike) -> int | None:
    """三个位面圆盘里哪个是金的 → 位面号;读区没建档 / 没有够金的 → None。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
    """
    best: int | None = None
    best_frac = 0.0
    for plane, area in enumerate(A_DISCS, start=1):
        rect = _area_rect(ctx, area, PLANE_TRANSITION_SCREEN)
        if rect is None:
            continue
        hsv = cv2.cvtColor(screen[rect.y1:rect.y2, rect.x1:rect.x2], cv2.COLOR_RGB2HSV)
        gold = ((hsv[:, :, 0] >= 15) & (hsv[:, :, 0] <= 40)
                & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 120))
        frac = float(gold.mean())
        if frac > best_frac:
            best, best_frac = plane, frac
    return best if best_frac >= GOLD_MIN_FRACTION else None


def detect_row_circles(band_gray: MatLike) -> list[tuple[int, int, int]]:
    """节点行灰度裁片 → 圆点列表 ``[(cx, cy, r)]``(裁片坐标,左→右)。

    HoughCircles 在 3 倍放大图上找;放大后先做一次 5×5 平滑——走过的格子图标是灰的、边缘弱,
    不平滑找不到它们(存档帧:平滑前 9 个里只找到 2 个,平滑后 9 个全找到)。这组参数在存档帧上
    位面 1 九格、位面 2 和 3 各七格都全找到、不多找。
    """
    big = cv2.resize(band_gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    big = cv2.GaussianBlur(big, (5, 5), 0)
    circ = cv2.HoughCircles(big, cv2.HOUGH_GRADIENT, dp=1, minDist=200,
                            param1=60, param2=30, minRadius=24, maxRadius=90)
    if circ is None:
        return []
    return sorted((int(x / 3), int(y / 3), int(r / 3))
                  for x, y, r in np.round(circ[0]).astype(int))


def is_passed(band_rgb: MatLike, cx: int, cy: int) -> bool:
    """圆心周围亮像素少 = 走过了。输入是节点行裁片(RGB),圆心是裁片坐标。

    取样窗按裁片实际边界裁,圆心贴边时窗口变窄也不越界;窗口整个落在裁片外 = False(不算走过)。
    """
    h, w = band_rgb.shape[:2]
    y0, y1 = max(0, cy - _SAMPLE_R), min(h, cy + _SAMPLE_R)
    x0, x1 = max(0, cx - _SAMPLE_R), min(w, cx + _SAMPLE_R)
    patch = band_rgb[y0:y1, x0:x1]
    if patch.size == 0:
        return False
    v = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)[:, :, 2]
    yy, xx = np.mgrid[y0 - cy:y1 - cy, x0 - cx:x1 - cx]
    inner = (xx ** 2 + yy ** 2) <= _SAMPLE_R ** 2
    return float((v[inner] > 200).mean()) <= PASSED_BRIGHT_MAX


def _get_boss_templates() -> dict[str, tuple]:
    """首领头像模板(``assets/template/cw_boss_avatar``,模板名 = 首领名);只加载一次。"""
    global _boss_templates
    if _boss_templates is None:
        d: Path = get_project_root() / 'assets' / 'template' / 'cw_boss_avatar'
        _boss_templates = load_boss_templates(d) if d.is_dir() else {}
    return _boss_templates


def read_plane_transition_frame(ctx: SrContext, screen: MatLike) -> PlaneTransitionFrameReading:
    """认一遍:从一张位面过渡截图读出当前位面号、底部节点行、推进点。

    不点击、不截图、不写状态。节点行:找圆定格子 → 每格先分走过 / 没走过 → 没走过的格子用官方图标库
    认图标(图标匹配只认位置,认出来再归到离它最近的圆上)→ 最右一格拿首领头像比对。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
    """
    rect = _area_rect(ctx, A_NODE_ROW, PLANE_TRANSITION_SCREEN)
    blank = _area_rect(ctx, A_BLANK, PLANE_TRANSITION_SCREEN)
    reading = PlaneTransitionFrameReading(
        plane=read_gold_plane(ctx, screen),
        continue_point=None if blank is None else (blank.center.x, blank.center.y))
    if rect is None:
        return reading
    band = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    band_gray = cv2.cvtColor(band, cv2.COLOR_RGB2GRAY)
    circles = detect_row_circles(band_gray)
    if not circles:
        return reading
    hits = merge_icon_peaks(collect_icon_peaks(band_gray, rect.x1, rect.y1))
    boss_templates = _get_boss_templates()
    last = len(circles) - 1
    for i, (cx, cy, _r) in enumerate(circles):
        node = TransitionNode(idx=i, cx=rect.x1 + cx, cy=rect.y1 + cy)
        if i == last:
            x0, y0 = cx - BOSS_PATCH_R, cy - BOSS_PATCH_R
            patch = band_gray[max(0, y0):y0 + 2 * BOSS_PATCH_R, max(0, x0):x0 + 2 * BOSS_PATCH_R]
            if boss_templates and patch.shape[0] >= 2 * BOSS_PATCH_R and patch.shape[1] >= 2 * BOSS_PATCH_R:
                hit = match_boss_sift(patch, boss_templates)
                if hit is not None:
                    node.boss, node.boss_good = hit
        else:
            node.passed = is_passed(band, cx, cy)
            if not node.passed:
                near = [h for h in hits if abs(h[2] - node.cx) <= HIT_ASSIGN_TOL
                        and abs(h[3] - node.cy) <= HIT_ASSIGN_TOL]
                if near:
                    _score, node.icon, _hx, _hy = max(near, key=lambda h: h[0])
                    node.score = _score
        reading.nodes.append(node)
    return reading


def build_transition_chain(reading: PlaneTransitionFrameReading) -> NodeChain | None:
    """读数 → 节点序列(状态容器的值,和备战顶部那一行写的是同一个字段、同一种记法)。

    每格:走过的 → dim;最右一格 → 首领头像比对命中记 boss,没命中记 none;没走过的 → 图标在
    :data:`~sr_od.application.currency_war.obs.cw_node_icon_matcher.ICON_NODE_KINDS` 里记对应的类型,
    其余(菱形、茶歇、没认出)记 none。图标格的匹配距离记在 icon_dist(1 − 图标匹配分,越小越像,
    和备战顶部同一记法);首领格的好匹配数记在 boss_good。位面号读不出 / 一格都没有 → None。
    """
    if reading.plane is None or not reading.nodes:
        return None
    last = len(reading.nodes) - 1
    cells: list[TokenCell] = []
    for node in reading.nodes:
        if node.idx == last:
            cells.append(TokenCell('boss', 'sift', boss_good=node.boss_good)
                         if node.boss else TokenCell(None, 'none'))
        elif node.passed:
            cells.append(TokenCell(None, 'dim'))
        else:
            # 最右一格以外不可能是首领:图标库里翼形徽章的图标名也叫 boss,撞上了也不记
            kind = ICON_NODE_KINDS.get(node.icon) if node.icon and node.icon != 'boss' else None
            cells.append(TokenCell(kind, 'icon', icon_dist=round(1.0 - node.score, 4))
                         if kind and node.score is not None else TokenCell(None, 'none'))
    return NodeChain(plane=reading.plane, seq=cells)
