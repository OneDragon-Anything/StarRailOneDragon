"""逐光捡金编队屏左栏角色列表的公共回顶与页签名实现。

供忘却之庭(TlFhTeamFillOp)与末日幻影(TlAsTeamFillOp)共用，避免两处各写一份漂移。
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from one_dragon.base.geometry.point import Point
from sr_od.application.treasures_lightward.obs.tl_team_obs import (
    read_character_cells_by_level,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext
    from sr_od.operations.sr_operation import SrOperation

#: 回顶拖动(手指自上而下;单次 800px/0.3s 快拖 = 惯性滚动约 4+ 页,
#: 列表到顶自动钳住;惯性量随列表位置与高度浮动,须配页签名钳制验证)
TOP_FROM: Point = Point(300, 200)
TOP_TO: Point = Point(300, 1000)
TOP_DURATION: float = 0.3
TOP_DRAG_COUNT: int = 3
TOP_MAX_ROUNDS: int = 6
TOP_SETTLE_WAIT: float = 1.2


def page_sig(cells: Sequence[Any]) -> str:
    """当前页签名(可见格识别名集合,用于翻页到底与回顶钳制判定)。

    cells 元素为带 .guess 的识别单元(AnchorCell 鸭子兼容)。
    """
    return '|'.join(sorted(
        filter(None, (
            c.guess.char or (c.guess.candidates[0][0] if c.guess.candidates else '')
            for c in cells
        ))
    ))


def scan_page_sig(ctx: SrContext, image: MatLike) -> str:
    """识别当前帧左栏角色卡并返回页签名。"""
    cells = read_character_cells_by_level(ctx, image)
    return page_sig(cells)


def return_to_top(op: SrOperation) -> bool:
    """循环「快拖回顶 → 等惯性落定 → 截屏扫页签」直到相邻两次非空页签相同。

    Returns:
        True = 页签钳住不变(已到达列表顶部);
        False = 达到 TOP_MAX_ROUNDS 轮上限仍未钳住(调用方应显式失败,不得静默继续)。
    """
    prev_sig = ''
    for _ in range(TOP_MAX_ROUNDS):
        for _ in range(TOP_DRAG_COUNT):
            op.ctx.controller.drag_to(
                TOP_TO, start=TOP_FROM, duration=TOP_DURATION)
        op._after_round_wait(wait=TOP_SETTLE_WAIT)
        op.screenshot()
        sig = scan_page_sig(op.ctx, op.last_screenshot)
        if sig and sig == prev_sig:
            return True
        prev_sig = sig
    return False
