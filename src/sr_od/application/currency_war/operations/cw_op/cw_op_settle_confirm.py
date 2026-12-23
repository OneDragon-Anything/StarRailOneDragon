"""结算确认动作 op:点一下「货币战争-结算/按钮-继续挑战」→ report_node_advance(trigger='settle_confirm') → 返回。
去证据门 = 点击即上报:不做任何确认,推进里只有 node_pos 为观察态才落账(kernel report_node_advance 承载);
死点击自愈链:幻影上报 → 重试上报被观察态门挡 → 某次点击落地 → 等值 reanchor 翻锚定解锁下一节点。
画面由宿主认,本 op 零读屏不认画面——没有「在别的画面点这个坐标」的路径;一次运行只点一下。
随本 op 的仅 = 点击(含长按)/兑现回调/推进上报;结算读点、rounds_done、停留计数留宿主 CwScreenBattleWait。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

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


class CwOpSettleConfirm(CwOperation):
    """点一下结算画面的「继续挑战」,把战斗节点推进到下一个节点。
    起点:货币战争-结算画面(一条龙运行时由宿主战斗等待画面 op 每轮认出结算帧后委托;
    agent 手动局直接调时自己先认画面);终点:货币战争-结算画面(点击后留在原画面,
    转没转走由调用方下一轮判)。

    按动作 op 规范零读屏执行:点击点 = 画面档「按钮-继续挑战」中心,不截图、不找钮;
    一次运行只点一下。点击后按这个顺序做三件事:兑现遭遇奖励、按「节点推进」上报、
    把上报结果交给模拟局。推进上报只有在对局状态里的当前节点来自画面观察时才落账。
    模拟局点击段跳过、上报照旧。本 op 不写回执。

    手动局可以直接调。调用前先用 analyze_screen 确认当前画面是「货币战争-结算」,
    并且先读完结算读数再调(画面点完就走了)。本 op 不认画面:在别的画面调,会在那个坐标
    点一下并照样上报,上报落不落账由对局状态决定。

    运行结果 data:上报后的那份动作后果声明;经 MCP 透出时由 `run_result_data_of` 整形,
    键的含义见 `run_operation` 工具说明。没有对局上下文时是空的。

    :param long_press: 为真时在同一个点按住 0.5 秒。宿主在结算屏一次停留里连续委托
        满 ``SETTLE_STAY_LONG_PRESS`` 次以后传真,是短点击不响应时的兜底;手动局不用传。
    """

    #: 结算屏一次停留里连续进入结算分支多少次以后改长按;计数住在宿主
    #: (CwScreenBattleWait 的 SettlementState.settle_stay_rounds)。
    SETTLE_STAY_LONG_PRESS: ClassVar[int] = 3

    def __init__(self, ctx: SrContext, long_press: bool = False):
        CwOperation.__init__(self, ctx, op_name='货币战争-结算确认')
        self._long_press = long_press

    def _report_node_advance(self) -> LogicOutcome | None:
        """settle_confirm 推进上报;局外/session 缺 = 跳过上报(best-effort,返回 None 不炸主流程)。
        返回 LogicOutcome:applied = 推进落账位;局终出口 = match_end 终结事实(声明 next_screen='')。"""
        _match = getattr(self.ctx, 'cw_match', None)
        _session = getattr(_match, 'session', None) if _match is not None else None
        if _session is None:
            log.info('[cw-settle-confirm] 局外/session 缺 → 跳过推进上报'
                     '(best-effort)')
            return None
        from sr_od.application.currency_war.kernel.cw_game_state import (
            gs_of_ctx,
            report_node_advance,
        )
        return report_node_advance(gs_of_ctx(self.ctx, _session),
                                   trigger='settle_confirm')

    def _claim_encounter_reward(self) -> None:
        """遭遇奖励兑现回调(best-effort:局外/session 缺跳过,异常不炸主流程——兑现是语义账面,
        不阻塞结算推进);判据与单次消费语义 = ``cw_encounter_selection.claim_encounter_reward``。"""
        _match = getattr(self.ctx, 'cw_match', None)
        _session = getattr(_match, 'session', None) if _match is not None else None
        if _session is None:
            return
        try:
            from sr_od.application.currency_war.kernel.cw_encounter_selection import (
                claim_encounter_reward,
            )
            from sr_od.application.currency_war.kernel.cw_game_state import (
                gs_of_ctx,
            )
            _verdict = claim_encounter_reward(gs_of_ctx(self.ctx, _session))
            if _verdict == 'claimed':
                log.info('[cw-settle-confirm] 遭遇奖励已兑现'
                         '(单次消费:chosen 已清)')
            elif _verdict != 'not-encounter':
                log.info('[cw-settle-confirm] 兑现未触发(%s)', _verdict)
        except Exception as e:   # noqa: BLE001  兑现面不阻塞结算
            log.info('[cw-settle-confirm] 兑现回调异常(不阻塞): %s', e)

    @operation_node(name='结算确认', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """点一下「继续挑战」→ 兑现回调 → 推进上报 → 交回宿主(等待归宿主)。"""
        point = area_center(self.ctx, '按钮-继续挑战', '货币战争-结算')
        if point is None:
            # 画面由宿主认出了才委托,走到这里说明画面档缺这一块 = 档案损坏。
            raise AssertionError('画面档缺 area:货币战争-结算/按钮-继续挑战')
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.click(
                point, press_time=0.5 if self._long_press else 0)
            self.park_cursor(after_wait=0.1)
        # 推进上报前先兑现遭遇奖励(先记账后推进的语义顺序)
        self._claim_encounter_reward()
        # 点击即上报:重复上报被 kernel 观察态门挡(零推进),死点击重试链自愈;
        # 上报后一行声明喂入(实机端口未装 = no-op),round 结果 data 携带声明
        outcome = self._report_node_advance()
        world_decl: WorldDecl | None = (
            outcome.world_decl if outcome is not None else None)
        cw_sim_ports.declare_world(world_decl)
        log.info('[cw-settle-confirm] 继续挑战点击已发(%s)→ settle_confirm '
                 '上报(advanced=%s)',
                 '长按' if self._long_press else '短点击',
                 outcome.applied if outcome is not None else False)
        return self.round_success('继续挑战点击已发,推进已上报', wait=0,
                                  data=world_decl)
