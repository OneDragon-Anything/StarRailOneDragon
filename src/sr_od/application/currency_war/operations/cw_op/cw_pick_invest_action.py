"""投资选择确认链动作 op(:class:`CwActionPickInvestOp` 单类文件)。

投资环境/投资策略两屏共用 op(注册表两行同指):按 ``param`` 类型区分画面名、
候选名单域、坐标域与上报函数;确认钮使用画面档「按钮-确认」中心微距拖拽
(两屏静态点击偶发无效,微距拖拽更稳),零读屏、零查找。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.pick_invest_env import (
    report_action_pick_invest_env_param,
)
from sr_od.application.currency_war.kernel.cw_action_report.pick_invest_strategy import (
    report_action_pick_invest_strategy_param,
    taken_strategy_slots,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickInvestEnvParam,
    CwActionPickInvestStrategyParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_candidate,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

INVEST_ENV_SCREEN: str = '货币战争-投资环境'
INVEST_STRATEGY_SCREEN: str = '货币战争-投资策略'
# 确认钮「按钮-确认」是胶囊形按钮,对静态点击免疫(玩家画面卡
# 货币战争-投资环境.md / 货币战争-投资策略.md 记了静态点击偶发无效),所以确认步用
# 微距拖拽:按下 → 横移数像素 → 抬起。横移量与时长沿用投资策略选卡原语实机点验过的值。
CONFIRM_DRAG_DX: int = 5
CONFIRM_DRAG_DURATION_S: float = 0.35


def _reject_caller_fixable(
        ctx: SrContext,
        action: CwActionPickInvestStrategyParam | CwActionPickInvestEnvParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时不报,留给 run 入口。"""
    is_strategy = isinstance(action, CwActionPickInvestStrategyParam)
    screen_name = INVEST_STRATEGY_SCREEN if is_strategy else INVEST_ENV_SCREEN
    gs = game_state_from_ctx(ctx)
    opts = ((gs.invest_strategy_opts.value if is_strategy
             else gs.invest_env_opts.value) if gs is not None else None)
    if not opts:
        return
    slot = slot_int(action.slot, 'slot')
    if not (1 <= slot <= len(opts)):
        raise ValueError(
            f'[cw-pick-invest] {screen_name}槽位越界:slot={slot}(可用值 1..{len(opts)})')
    taken = (taken_strategy_slots(slot, gs.invest_strategy_groups.value, len(opts))
             if is_strategy else (slot,))
    reject_unknown_candidate(opts, screen_name, taken,
                             force=bool(getattr(action, 'force_unknown', False)))


class CwActionPickInvestOp(CwOperation):
    """在投资环境或投资策略画面三选一并确认,把选中的那项记进对局状态。
    起点:货币战争-投资环境 或 货币战争-投资策略 画面(调用前先调 analyze_screen 认出本画面);
    终点:确认已发出,结果由下一帧读屏确认。
    副作用:选定一项投资环境或投资策略,其余两项放弃,不可逆。确认钮是胶囊形按钮,
    确认步用微距拖拽。
    等待:点卡后 0.7 秒,点确认后 1.0 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: 投资环境传 ``CwActionPickInvestEnvParam``,投资策略传
        ``CwActionPickInvestStrategyParam``;``slot`` = 候选 1 基卡位,取值 1–3。
        投资策略画面是分组形态时,``slot`` 落在「两个都带走」组里 = 这一组两张一起生效。
        两类必填字段相同,传字典时必须带 ``__type__`` 写明参数类名,例::

            args={'param': {'__type__': 'CwActionPickInvestEnvParam', 'slot': 1}}
            args={'param': {'__type__': 'CwActionPickInvestStrategyParam', 'slot': 1}}
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext,
                 param: CwActionPickInvestStrategyParam | CwActionPickInvestEnvParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickInvestOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_invest', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单与坐标 → 机械执行(确认用微距拖拽)→ 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        is_strategy = isinstance(action, CwActionPickInvestStrategyParam)
        screen_name = INVEST_STRATEGY_SCREEN if is_strategy else INVEST_ENV_SCREEN
        opts = (gs.invest_strategy_opts.value if is_strategy
                else gs.invest_env_opts.value)
        if not opts:
            log.error('[cw-pick-invest] %s候选名单未就绪', screen_name)
            return self.round_fail(
                f'{screen_name}候选名单未就绪:先 analyze_screen 再动作', wait=0)
        slot = action.slot
        taken_names = [str(opts[s - 1]) for s in taken_strategy_slots(
            slot, gs.invest_strategy_groups.value if is_strategy else None, len(opts))]
        target_pt: Point | None = None
        if cw_sim_ports.mechanical_io_allowed():
            pts = (gs.invest_strategy_opts_xy.value if is_strategy
                   else gs.invest_env_opts_xy.value)
            if pts is None:
                log.error('[cw-pick-invest] %s坐标域未就绪', screen_name)
                return self.round_fail('坐标未就绪，先 analyze_screen 再动作', wait=0)
            if not (1 <= slot <= len(pts)):
                raise AssertionError(
                    f'[cw-pick-invest] {screen_name}坐标域越界:slot={slot} len={len(pts)}')
            xy = pts[slot - 1]
            if not (isinstance(xy, (tuple, list)) and len(xy) == 2
                    and isinstance(xy[0], int) and isinstance(xy[1], int)):
                raise AssertionError(
                    f'[cw-pick-invest] {screen_name}坐标元素非法:slot={slot} xy={xy!r}')
            target_pt = Point(xy[0], xy[1])
        confirm_pt = area_center(self.ctx, '按钮-确认', screen_name)
        if confirm_pt is None:
            raise AssertionError(
                f'[cw-pick-invest] 画面档缺 area:按钮-确认({screen_name})')
        if target_pt is not None:
            safe_click(self, target_pt, tag='cw-pick-invest')
        time.sleep(0.7)
        # 模拟局点击段跳过:确认步按已发出簿记(不点击,照常上报与写回执)。
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(confirm_pt)
            self.ctx.controller.drag_to(
                end=Point(confirm_pt.x + CONFIRM_DRAG_DX, confirm_pt.y),
                start=confirm_pt,
                duration=CONFIRM_DRAG_DURATION_S,
            )
        time.sleep(1.0)
        _sig = ChannelSig(family='logic_action',
                          actor=type(self).__name__, mode='compute')
        _session = getattr(getattr(self.ctx, 'cw_match', None), 'session', None)
        if is_strategy:
            outcome = report_action_pick_invest_strategy_param(
                gs, action, _sig, session=_session)
        else:
            outcome = report_action_pick_invest_env_param(
                gs, action, _sig, session=_session)
        world_decl: WorldDecl | None = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        if not outcome.applied:
            # 最后一道守卫拒单:点击已发生、账未落;禁补点,带拒单码交回调用方重新读屏。
            return self.round_fail(
                f'记账拒单:{outcome.reason}(点击已发生,账未落;重新读屏后再动作)', wait=0)
        detail = (f'投资选择确认链已发(结果已即时上报) '
                  f'slot={slot} name={"|".join(taken_names)}')
        cost = ('选的是哪张策略没有记;它的效果不记账,按它该发的东西不会提前记账,告警到局终'
                if is_strategy else
                '选了哪个环境没有记;按这个环境该发的角色和装备不会提前记账,告警到局终')
        detail = forced_unknown_status(action, detail, outcome.reason,
                                       repairs_by_read=False, consequence=cost)
        note_receipt(self, action, detail=detail, screen=screen_name)
        return self.round_success(detail, data=world_decl, wait=0)
