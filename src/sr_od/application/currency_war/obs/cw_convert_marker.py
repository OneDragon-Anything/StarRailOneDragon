"""货币战争 备战画面白厄头顶「可转化」标记识别(obs 纯读)。
语义:白厄在上阵的前排或后排时,他卡片上部有一个紫色发光标记 = 盗火行者这个备战阶段还能把 1 个角色转化为火种;
标记不在 = 这个备战阶段已经转化过;白厄坐在备战席时没有这个标记。
判法:白厄所在卡片区域的顶部一带里,半径 24 像素的圆盘内「亮紫」像素占比的最大值,过门槛算标记在。
标记会闪:单帧没看到不能直接算「不在」,由 :func:`resolve_marker_seen` 结合上一次的值和复看帧定。
本模块全部纯读,可在 CW operation 运行期间被并发调用。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import cv2
import numpy as np

from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    _area_rect,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from sr_od.application.currency_war.kernel.cw_game_state import Unit
    from sr_od.context.sr_context import SrContext

#: 带这个标记的角色(角色注册表规范名)
PHAINON: str = '白厄'
#: 统计亮紫占比的圆盘半径(像素)。有标记的帧峰值占比 0.37,圆心偏 16 像素以内仍不低于 0.20。
RADIUS: int = 24
#: 圆心的横向搜索范围:相对白厄卡片区域水平中心的半宽(像素)。
SEARCH_HALF_WIDTH: int = 24
#: 圆心的纵向搜索范围:相对白厄卡片区域顶边的偏移(像素)。有标记的帧峰值在顶边下方 38 像素;
#: 白厄站前排时的位置没有实机样本,上下各留十几像素盖住前后两排的位置差。
SEARCH_DY: tuple[int, int] = (26, 52)
#: 判「标记在」的占比门槛。依据:有标记的帧 0.37;无标记样本最高 0.10(测试仓备战存档 71 张加白厄在场的
#: 无标记帧 2 张,每张前后排各格都算,共 730 个格子样本)。
THRESHOLD: float = 0.15
#: 没看到标记时的复看次数与间隔(秒)。标记闪烁的周期没有量过,这组取值是估的。
CONFIRM_TRIES: int = 3
CONFIRM_INTERVAL_S: float = 0.3


@dataclass(frozen=True)
class ConvertMarkerReading:
    """白厄卡片上部「可转化」标记的单帧读数。

    Attributes:
        row: 白厄所在的上阵排,``front`` 前排 / ``back`` 后排。
        slot: 白厄所在的物理槽位,1 基(前排 = 画面建档「前排-N」的 N;后排 = 后排槽位表里的槽号)。
        rect: 白厄的卡片区域(画面档坐标);复看时沿用同一块区域。
        score: 亮紫像素占比的最大值。
        seen: 过门槛 = 标记在。复看后的最终判定用 :attr:`seen` 的最终值。
    """

    row: str
    slot: int
    rect: Rect
    score: float
    seen: bool


def bright_purple(screen: MatLike) -> np.ndarray:
    """亮紫软掩膜(0..1):红、蓝都高,绿明显偏低。

    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),输出同高宽的 float32,不产出图像文件。
    """
    r, g, b = (screen[..., i].astype(np.float32) for i in range(3))

    def ramp(x: np.ndarray, lo: float, span: float) -> np.ndarray:
        return np.clip((x - lo) / span, 0.0, 1.0)

    return ramp(r, 115, 77) * ramp(b, 191, 51) * ramp(r - g, 10, 31) * ramp(b - g, 38, 77)


def marker_score(screen: MatLike, rect: Rect) -> float | None:
    """白厄卡片区域顶部一带里,亮紫像素占比的最大值(半径 :data:`RADIUS` 的圆盘内)。

    圆心只在 :data:`SEARCH_HALF_WIDTH` × :data:`SEARCH_DY` 描述的小范围里找:卡片别处自带的紫色元素
    (顶边、装备角标、立绘)占比能到 0.2,搜宽了会误报。
    通道口径:输入 ``screen`` 为 RGB 三通道帧,不产出图像。区域超出画面的部分按纯黑补边(不是亮紫)。
    Returns:
        占比最大值(0..1);``screen`` 是空图 → None。
    """
    h, w = screen.shape[:2]
    if h == 0 or w == 0:
        return None
    cx = (rect.x1 + rect.x2) // 2
    # 多裁一行一列:圆心落在搜索范围最边上时,圆盘要完整落在裁剪区里
    x1, y1 = cx - SEARCH_HALF_WIDTH - RADIUS, rect.y1 + SEARCH_DY[0] - RADIUS
    x2, y2 = cx + SEARCH_HALF_WIDTH + RADIUS + 1, rect.y1 + SEARCH_DY[1] + RADIUS + 1
    # 裁剪区超出画面的部分留纯黑(不是亮紫)
    crop = np.zeros((y2 - y1, x2 - x1, screen.shape[2]), dtype=screen.dtype)
    sy1, sy2, sx1, sx2 = max(0, y1), min(h, y2), max(0, x1), min(w, x2)
    if sy2 > sy1 and sx2 > sx1:
        crop[sy1 - y1:sy2 - y1, sx1 - x1:sx2 - x1] = screen[sy1:sy2, sx1:sx2]
    mask = (bright_purple(crop) > 0.5).astype(np.float32)
    yy, xx = np.mgrid[-RADIUS:RADIUS + 1, -RADIUS:RADIUS + 1]
    disc = ((xx ** 2 + yy ** 2) <= RADIUS ** 2).astype(np.float32)
    coverage = cv2.filter2D(mask, -1, disc / disc.sum(), borderType=cv2.BORDER_CONSTANT)
    # 圆心只取搜索范围里的那些位置(下标 = 画面坐标减去裁剪区左上角)
    window = coverage[RADIUS:RADIUS + SEARCH_DY[1] - SEARCH_DY[0] + 1,
                      RADIUS:RADIUS + 2 * SEARCH_HALF_WIDTH + 1]
    return float(max(0.0, float(window.max())))


def read_convert_marker(ctx: SrContext, screen: MatLike, front_hits: list[tuple[int, Unit]],
                        back_hits: list[tuple[int, Unit]],
                        back_slots: list[tuple[int, Rect]] | None) -> ConvertMarkerReading | None:
    """备战画面读白厄卡片上部的「可转化」标记(纯读)。

    通道口径:输入 ``screen`` 为 RGB 三通道帧,不产出图像。
    Args:
        front_hits: 前排认出的角色 ``[(槽号, 角色)]``,槽号 = 画面建档「前排-N」的 N(1 基)。
        back_hits: 后排认出的角色 ``[(槽号, 角色)]``,槽号 = 后排槽位表里的物理槽号(1 基)。
        back_slots: 后排槽位表 ``[(槽号, 矩形)]``,认后排时用的那一张。

    Returns:
        读数;白厄不在上阵的前后排、后排槽位表或白厄的卡片区域取不到 → None。
    """
    front_slot = next((s for s, u in front_hits if getattr(u, 'char_id', None) == PHAINON), None)
    back_slot = next((s for s, u in back_hits if getattr(u, 'char_id', None) == PHAINON), None)
    if front_slot is not None:
        row, slot, rect = 'front', front_slot, _area_rect(ctx, f'前排-{front_slot}', SCREEN_NAME)
    elif back_slot is not None and back_slots:
        row, slot = 'back', back_slot
        rect = next((r for s, r in back_slots if s == back_slot), None)
    else:
        return None
    if rect is None:
        return None
    score = marker_score(screen, rect)
    if score is None:
        return None
    return ConvertMarkerReading(row=row, slot=slot, rect=rect, score=score, seen=score >= THRESHOLD)


def evidence_of(node_tag: str) -> str:
    """标记写进对局状态时带的证据前缀标签:``convert#<节点标签>``,用来认「本节点已经确认过不在」。"""
    return f'convert#{node_tag}'


def reread_seen(frame: MatLike | None, reading: ConvertMarkerReading) -> bool | None:
    """复看一帧:在白厄原先那块卡片区域里标记在不在。

    通道口径:输入 ``frame`` 为 RGB 三通道帧,不产出图像。Returns: 在 / 不在;``frame`` 为空 → None。
    """
    score = None if frame is None else marker_score(frame, reading.rect)
    return None if score is None else score >= THRESHOLD


def resolve_marker_seen(reading: ConvertMarkerReading, reread: Callable[[], bool | None] | None,
                        node_tag: str, prior: tuple[bool | None, str | None]) -> ConvertMarkerReading:
    """定这一帧标记算「在」还是「不在」,返回改好 ``seen`` 的读数。

    单帧看到 → 在。单帧没看到时分三种:

    - 本节点已经确认过「不在」(上一次写的值是不在、证据标签是本节点)→ 直接判不在;
    - 否则(上一次是在、第一次读、换了节点)标记可能正闪暗:用 ``reread`` 复看,每调一次交回一帧的在不在
      (None = 那一帧白厄不在场上,按没看到算);复看到一次「在」就判在,连续 :data:`CONFIRM_TRIES` 次都没看到才判不在;
    - 没有复看手段(``reread`` 为 None)→ 按单帧判。

    Args:
        reread: 复看函数,由调用方给(等待和重新截图都在它里面);None = 没有复看手段。
        node_tag: 当前节点标签,如 ``p1-r3``。
        prior: 对局状态里这个字段现在的 (值, 证据标签)。
    """
    if reading.seen:
        return reading
    prior_value, prior_evidence = prior
    if prior_value is False and prior_evidence == evidence_of(node_tag):
        return reading
    if reread is not None:
        for _ in range(CONFIRM_TRIES):
            if reread() is True:
                return replace(reading, seen=True)
    return reading
