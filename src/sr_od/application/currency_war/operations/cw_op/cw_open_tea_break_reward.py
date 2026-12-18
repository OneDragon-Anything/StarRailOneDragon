"""茶歇开启 op:点一下「货币战争-茶歇奖励/按钮-开启」→ report_node_advance(trigger='tea_break_finish') → 返回。
形态同 CwOpSettleConfirm:不进动作注册表、不写回执、零读屏;推进上报不传 sig,来源名 = 内核缺省登记(本类名)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        LogicOutcome,
    )
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl


class CwOpenTeaBreakReward(CwOperation):
    """点一下茶歇奖励页的「开启」,把茶歇节点推进到下一个节点。

    起点:货币战争-茶歇奖励画面,调用前先用 analyze_screen 认出本画面;
    终点:点击已发出,画面切走由下一帧读屏确认(本 op 不等画面转移)。
    副作用:领取茶歇奖励并完成本节点,不可逆。

    本 op 不认画面,一次运行只点一下:在别的画面调,会在那个坐标点一下并照样
    上报,上报落不落账由对局状态决定。推进上报只有在对局状态里的当前节点来自
    画面观察时才落账。模拟局点击段跳过、上报照旧。本 op 不写回执。

    等待 = 点后 2 秒。

    运行结果 data:上报后的一行世界声明;没有对局上下文时是空的。经 MCP 透出时
    由 ``run_result_data_of`` 整形,键的含义见 ``run_operation`` 工具说明。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-茶歇开启')

    def _report_node_advance(self) -> LogicOutcome | None:
        """tea_break_finish 推进上报;局外/session 缺 = 跳过上报(best-effort,返回 None 不炸主流程)。
        返回 LogicOutcome:applied = 推进落账位;局终出口 = match_end 终结事实(声明 next_screen='')。"""
        _match = getattr(self.ctx, 'cw_match', None)
        _session = getattr(_match, 'session', None) if _match is not None else None
        if _session is None:
            log.info('[cw-open-tea-break] 局外/session 缺 → 跳过推进上报'
                     '(best-effort)')
            return None
        from sr_od.application.currency_war.kernel.cw_game_state import (
            gs_of_ctx,
            report_node_advance,
        )
        return report_node_advance(gs_of_ctx(self.ctx, _session),
                                   trigger='tea_break_finish')

    @operation_node(name='茶歇开启', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """点一下「开启」→ 推进上报 → 交回调用方(画面切走由下一帧读屏确认)。"""
        point = area_center(self.ctx, '按钮-开启', '货币战争-茶歇奖励')
        if point is None:
            raise AssertionError('画面档缺 area:货币战争-茶歇奖励/按钮-开启')
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.click(point, press_time=0)
            self.park_cursor(after_wait=0.1)
        outcome = self._report_node_advance()
        world_decl: WorldDecl | None = (
            outcome.world_decl if outcome is not None else None)
        cw_sim_ports.declare_world(world_decl)
        log.info('[cw-open-tea-break] 开启点击已发 → tea_break_finish 上报'
                 '(advanced=%s)',
                 outcome.applied if outcome is not None else False)
        return self.round_success('开启点击已发,推进已上报', wait=2,
                                  data=world_decl)
