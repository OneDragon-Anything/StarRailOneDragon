"""卖上阵角色动作 op(CwActionSellDeployedOp),非终结。
拖后不做判效,落地事实归观察;记账拒单(越界/陈旧提案 = 账未落但拖拽已发出)如实进 round detail,禁补拖(补拖会双卖)。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.sell_deployed import (
    report_action_sell_deployed_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
    observed_back_slot_count,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import CwActionSellDeployedParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_slot,
    slot_int,
)
from sr_od.application.currency_war.prep_actions import (
    drag_char_guarded,
    row_area_centers,
    sell_point,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


def _reject_caller_fixable(ctx: SrContext, action: CwActionSellDeployedParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;后排格数没有观察值时不报,留给 run。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        DEPLOYED_FRONT_CAPACITY,
    )
    from sr_od.application.currency_war.obs.cw_back_layout import (
        _layout_prefixes,
    )
    row = str(action.row)
    if row not in ('front', 'back'):
        raise ValueError(
            f'CwActionSellDeployedParam row={row!r} 非法(front/back)')
    slot = slot_int(action.slot, 'slot')
    back_slot_count = action.back_slot_count
    if row == 'front':
        cap_row = DEPLOYED_FRONT_CAPACITY
    else:
        if back_slot_count is None:
            gs = game_state_from_ctx(ctx)
            back_slot_count = observed_back_slot_count(gs) if gs is not None else None
            if back_slot_count is None:
                return
        else:
            back_slot_count = slot_int(back_slot_count, 'back_slot_count')
        if back_slot_count not in _layout_prefixes():
            raise ValueError(
                f'CwActionSellDeployedParam back_slot_count='
                f'{back_slot_count} 域外(6-9,布局档键域)')
        cap_row = back_slot_count
    if not (1 <= slot <= cap_row):
        raise ValueError(
            f'CwActionSellDeployedParam {row} slot={slot} '
            f'越界(1-{cap_row};back_slot_count={back_slot_count})')
    reject_unknown_slot(game_state_from_ctx(ctx), row, slot,
                        force=bool(getattr(action, 'force_unknown', False)))


class CwActionSellDeployedOp(CwOperation):
    """卖上阵角色:把前排或后排一个槽里的角色拖到出售区卖掉,换金币。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:拖拽已发出,仍在
    备战画面,角色离席与金币由下一帧读屏确认。
    副作用:该槽角色被卖掉(带着的装备退回装备栏),不可逆。拖拽已经发出后即使对局状态没记
    这笔也不要补拖(补拖会卖两次):看运行结果里的状态文案,重新读屏后再决定下一步。
    等待:拖后等 1 秒(卖出动画);``env`` 不传(两参构造)。

    :param param: ``CwActionSellDeployedParam``,可传字典 ``{'row': 'front', 'slot': 2}``;
        ``row`` = 'front'(前排)或 'back'(后排);``slot`` = 排内物理槽位,前排 1 到 4,后排 1 到
        后排格数,越界时报错、零拖拽;``back_slot_count``(可省)= 后排格数 6 到 9,卖后排角色
        时才用,不传时取对局状态里后排格数的读数,没有读数时带原因失败。``income`` /
        ``reason`` / ``expect``(可省)只进记录。目标格是未知格(对局状态里 ``unit`` 的
        ``char_id`` 是空字符串)时,构造 op 就被拒绝,报错里写着「是未知格」;换一个格子,
        或等下一帧认出来再调。自己看过画面、确定这一格是什么的,参数里带
        ``force_unknown=True`` 就照常执行、照常记账;卖出收入这类要知道角色是谁才记得上的
        账不记,以之后一次读屏为准,哪几笔没记写在运行结果的状态文案里。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionSellDeployedParam,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionSellDeployedOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='sell_deployed', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """卖上阵角色:排槽中心 → 出售区机械拖拽。
        (row, slot) 定排与排内 1 基物理槽号(front 1-4 / back 1-N),后排拖点按 back_slot_count 布局档静态解析(扩格帧后排 7-9 可直卖);参数不合法在构造 op 时拒绝;画面档点位表不够长时断言,零拖拽。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionSellDeployedParam = self.param
        from sr_od.application.currency_war.kernel.cw_exec_state import (
            DEPLOYED_FRONT_CAPACITY,
        )
        from sr_od.application.currency_war.obs.cw_back_layout import (
            _layout_prefixes,
        )
        row = str(action.row)
        slot = int(action.slot)
        back_slot_count = action.back_slot_count
        if row == 'front':
            cap_row = DEPLOYED_FRONT_CAPACITY
        else:
            # 没传格数:取对局状态观察值;没有观察值 = 对局状态没就绪,带原因失败、零拖拽(调用方先读屏)。
            if back_slot_count is None:
                back_slot_count = observed_back_slot_count(gs)
                if back_slot_count is None:
                    return self.round_fail_back_layout_unready(
                        'CwActionSellDeployedParam')
            cap_row = back_slot_count
        prefix = ('前排' if row == 'front' else _layout_prefixes()[cap_row])
        pts = row_area_centers(self.ctx, prefix)
        if not (1 <= slot <= len(pts)):
            raise AssertionError(
                f'CwActionSellDeployedParam {row}槽号 {slot} 超出画面'
                f'点位表({len(pts)} 槽——扩格帧需 screen_info 补建档)')
        src = pts[slot - 1]
        if cw_sim_ports.mechanical_io_allowed():
            # 实机机械段:统一拖拽原语从槽中心拖到出售区。
            # sell_point 的 area 缺失时 RuntimeError 直接上抛(不兜底)。
            drag_char_guarded(self, self.ctx, src, sell_point(self.ctx))
            time.sleep(1.0)
        else:
            # sim 局机械拖拽跳过;自上报照走(两执行面同源)。
            pass
        # —— 自上报(机械发出后;槽位反查记账,op 零感知)——
        outcome = report_action_sell_deployed_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        detail = f'卖{row}排{slot} ✓(发出即记账,落地归观察对账)'
        if not outcome.applied:
            # 拒单 = 拖拽已发生但账未落;禁补拖(补拖会双卖)。
            # 处置:重读板面按新状态重派。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落)'
        detail = forced_unknown_status(action, detail, outcome.reason)
        log.info(f'[cw][sell_deployed] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
