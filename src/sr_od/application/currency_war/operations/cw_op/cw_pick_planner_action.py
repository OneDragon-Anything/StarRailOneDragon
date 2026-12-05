"""银狼策划 pick 确认链动作 op(:class:`CwActionPickPlannerOp` 单类文件)。

机械语义:按 ``planner_card_point`` 推算卡身选中点(避开详情按钮区)→ 按画面档
「按钮-骇入确认」中心机械确认 + 固定等待;机械链发出后立即自上报
``report_action_pick_planner_param``(分支类型与归一件名由上报函数按 slot 读
``gs.planner_opts`` 现算)并写回执 ``note_receipt``。零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.pick_planner import (
    report_action_pick_planner_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickPlannerParam,
)
from sr_od.application.currency_war.obs.cw_planner_obs import (
    planner_card_point,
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

PLANNER_SCREEN: str = '货币战争-银狼升星'
CLICK_PRESS_TIME: float = 0.15


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionPickPlannerParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    opts = gs.planner_opts.value if gs is not None else None
    if not opts:
        return
    slot = slot_int(action.slot, 'slot')
    if not (1 <= slot <= len(opts)):
        raise ValueError(
            f'[cw-pick-planner] 银狼策划槽位越界:slot={slot}(可用值 1..{len(opts)})')


class CwActionPickPlannerOp(CwOperation):
    """在银狼策划的「我来当策划」二选一里选定一个方案并确认,把方案效果记进对局状态。
    起点:货币战争-银狼升星画面(调用前先调 analyze_screen 认出本画面);终点:确认点击
    已发出,结果由下一帧读屏确认。
    副作用:选定策划方案(升费或获得装备等),不可逆。
    等待:点卡后 1.2 秒,点确认后 1.0 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionPickPlannerParam``,可传字典 ``{'slot': 1, 'reason': ''}``;
        ``slot`` = 策划卡 1 基卡位,取值 1–2(1 = 左卡,2 = 右卡)。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickPlannerParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickPlannerOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_planner', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单与画面档坐标 → 机械执行 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        slot = action.slot
        opts = gs.planner_opts.value
        if not opts:
            log.error('[cw-pick-planner] 银狼策划候选名单未就绪(planner_opts=%r)', opts)
            return self.round_fail('银狼策划候选名单未就绪:先 analyze_screen 再动作', wait=0)
        opt_name = str(opts[slot - 1].text)
        target = planner_card_point(self.ctx, slot)
        if target is None:
            raise AssertionError(
                f'[cw-pick-planner] 卡位 area 缺失:slot={slot}({PLANNER_SCREEN})')
        confirm_pt = area_center(self.ctx, '按钮-骇入确认', PLANNER_SCREEN)
        if confirm_pt is None:
            raise AssertionError(
                f'[cw-pick-planner] 画面档缺 area:按钮-骇入确认({PLANNER_SCREEN})')
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(target)
            self.ctx.controller.click(target, press_time=CLICK_PRESS_TIME)
        time.sleep(1.2)
        safe_click(self, confirm_pt, tag='cw-pick-planner-confirm')
        time.sleep(1.0)
        outcome = report_action_pick_planner_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        note_receipt(self, action, detail=f'slot={slot} name={opt_name}',
                     screen=PLANNER_SCREEN)
        return self.round_success('策划选择确认链已发(结果已即时上报)',
                                  data=world_decl, wait=0)
