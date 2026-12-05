"""奇兽花园选择面板 pick 确认链动作 op(:class:`CwActionPickChimeraOp` 单类文件)。

机械语义:自读 ``gs.chimera_selected`` 判定 ``need_select``(未选中时按
``gs.chimera_opts[slot - 1].xy`` 点候选选中,已选中则跳过点卡防反选)→
按画面档「按钮-确认选择」中心机械确认 + 固定等待 → 自上报
``report_action_pick_chimera_param`` → 写回执 ``note_receipt``。零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_pick_chimera_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickChimeraParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

CHIMERA_SELECT_SCREEN: str = '货币战争-备战-奇兽花园选择'
SELECT_SETTLE_WAIT_S: float = 0.6
CONFIRM_SUCCESS_WAIT_S: float = 0.9


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionPickChimeraParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    opts = gs.chimera_opts.value if gs is not None else None
    if not opts:
        return
    slot = slot_int(action.slot, 'slot')
    if not (1 <= slot <= len(opts)):
        raise ValueError(
            f'[cw-pick-chimera] param.slot 越界:slot={slot} len={len(opts)}')


class CwActionPickChimeraOp(CwOperation):
    """在奇兽花园选择面板选定一只奇美拉并确认。
    起点:货币战争-备战-奇兽花园选择画面(调用前先调 analyze_screen 认出本画面);终点:确认
    点击已发出,结果由下一帧读屏确认。
    副作用:确认所选奇美拉,不可逆。面板上已有选中卡时只点确认、不再点卡(再点已选卡
    可能反选)。
    等待:点卡后 0.6 秒,点确认后 0.9 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionPickChimeraParam``,可传字典 ``{'slot': 1, 'reason': ''}``;
        ``slot`` = 候选卡 1 基卡位,取值 1 到候选张数。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickChimeraParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickChimeraOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_chimera', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单与选中态 → 机械执行 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        param = self.param
        slot = param.slot
        opts = gs.chimera_opts.value
        if not opts:
            log.error('[cw-pick-chimera] 奇美拉候选名单未就绪(chimera_opts=%r)', opts)
            return self.round_fail('奇美拉候选名单未就绪:先 analyze_screen 再动作', wait=0)
        opt = opts[slot - 1]
        opt_name = str(getattr(opt, 'name', '') or f'slot{slot}')
        need_select = not gs.chimera_selected.value
        if need_select and cw_sim_ports.mechanical_io_allowed():
            if opt.xy is None:
                raise AssertionError(
                    f'[cw-pick-chimera] 状态容器选项缺 xy:slot={slot} opt={opt!r}')
        confirm_pt = area_center(self.ctx, '按钮-确认选择', CHIMERA_SELECT_SCREEN)
        if confirm_pt is None:
            raise AssertionError(
                f'[cw-pick-chimera] 画面档缺 area:按钮-确认选择({CHIMERA_SELECT_SCREEN})')
        if need_select:
            if cw_sim_ports.mechanical_io_allowed() and opt.xy is not None:
                safe_click(self, Point(*opt.xy), tag='cw-pick-chimera')
            time.sleep(SELECT_SETTLE_WAIT_S)
        safe_click(self, confirm_pt, tag='cw-pick-chimera-confirm')
        time.sleep(CONFIRM_SUCCESS_WAIT_S)
        outcome = report_action_pick_chimera_param(
            gs, param,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        note_receipt(self, param, detail=f'slot={slot} name={opt_name}',
                     screen=CHIMERA_SELECT_SCREEN)
        return self.round_success('奇兽花园选择确认已发', data=world_decl, wait=0)
