"""op 运行结果 data 的对外形态:上报函数产的后果声明,经 run_operation 交给调用方之前在这里整形。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

if TYPE_CHECKING:
    from sr_od.context.sr_context import SrContext


def run_result_data_of(ctx: SrContext | None, data: Any) -> Any:
    """把 op 的内部结果整形成给调用方看的运行结果 data。

    ``data`` 是后果声明时,交回四个键的字典:``predicted_next_screen`` = 声明的
    ``next_screen`` 原值(模型推算的动作后稳态落点,不是读屏);``trigger``、``slots``
    原样;``pending_overlays`` = 对局状态登记簿里此刻待处理的弹窗,每项
    ``{kind, screen_name, slot}``(``slot`` = 占席件开件时被点开的备战栏物理槽,1 基;
    非占席件是 None)。``ctx`` 取不到对局状态时 ``pending_overlays`` 是 None。
    不是后果声明的 data 原样交回。
    """
    if not isinstance(data, WorldDecl):
        return data
    gs = game_state_from_ctx(ctx)
    return {
        'predicted_next_screen': data.next_screen,
        'trigger': data.trigger,
        'slots': list(data.slots),
        'pending_overlays': None if gs is None else [
            {'kind': p.kind, 'screen_name': p.screen_name, 'slot': p.slot}
            for p in gs.screen_changes.pending],
    }
