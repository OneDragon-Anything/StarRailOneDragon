"""货币战争 茶歇奖励推进 op:点「开启」= 节点完成触发器(未点开启节点不推进),做完离开奖励页交回主循环。
无 report 形态:推进型空决策,obs 构造即弃零保留,门判定布尔直接驱动节点流转;「开启」点击发出过
至少一次后经 kernel ``report_node_advance``(trigger = tea_break_finish,来源名 = 本类)上报节点推进。
失配兜底语义:开启后的落点无帧证,推定回备战——落地复查只认「已离开奖励页」(重入时奖励标题不在)。
落点是不是备战由框架画面判定如实写进 status,不是备战也交回主循环按实际画面分发,不做 op 内二次猜测。
"""
from __future__ import annotations

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.tea_break_reward import (
    CwScreenTeaBreakRewardObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

_SCREEN: str = '货币战争-茶歇奖励'
A_TITLE: str = '标识-奖励标题'
A_OPEN: str = '按钮-开启'
#: 点开启连等封顶(含首发):until 等待在框架里无界(锚恒不出现时不设限),节点自设封顶防死循环
OPEN_CLICK_MAX: int = 3


class CwScreenTeaBreakReward(CwOperation):
    """茶歇奖励页:点「开启」→ 落地复查(奖励标题消失;落点是不是备战走框架画面判定)。
    起点:货币战争-茶歇奖励;终点:已点开启并离开奖励页(交回主循环)。"""

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-茶歇奖励')
        # 推进已发标志:区分「首发门 miss = 误分发,fail」与「重入门 miss = 已离开本画面,success」
        self._advanced_once: bool = False
        self._open_rounds: int = 0
        self._advance_reported: bool = False

    def entry_ok(self, screen: MatLike | None) -> bool:
        """入口观察:奖励标题锚(area 键原语,与分发判定同源同参)。"""
        return self.round_by_find_area(
            screen, _SCREEN, A_TITLE, crop_first=False).is_success

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门 + obs 装载(推进型无 report,构造即弃零保留)。

        门 miss = 首发误分发(分发判定帧命中 ∧ op 新帧锚 miss 的过渡帧):
        失败交回主循环重新判定,不在 op 内等待重探。"""
        screen = self.last_screenshot
        if not self.entry_ok(screen):
            return self.round_fail('茶歇奖励入口锚未命中(交回外循环重判)')
        # obs 构造即弃(推进型空决策;on_screen 门布尔直接驱动流转)。
        CwScreenTeaBreakRewardObs(on_screen=True, screen=screen)
        return self.round_success(wait=0)

    def _report_node_advance(self) -> None:
        """tea_break_finish 节点收尾上报(不经 report 接口);局外/session 缺 = 跳过
        (best-effort)。上报后一行世界声明喂入模拟局。"""
        _match = getattr(self.ctx, 'cw_match', None)
        _session = getattr(_match, 'session', None) if _match is not None else None
        if _session is None:
            return
        from sr_od.application.currency_war.kernel.cw_game_state import (
            ChannelSig,
            gs_of_ctx,
            report_node_advance,
        )
        outcome = report_node_advance(
            gs_of_ctx(self.ctx, _session), trigger='tea_break_finish',
            sig=ChannelSig(family='logic_action',
                           actor='CwScreenTeaBreakReward', mode='compute'))
        cw_sim_ports.declare_world(outcome.world_decl)
        log.info('[cw-tea-break-reward] 开启点击已发 → tea_break_finish 上报'
                 '(advanced=%s)', outcome.applied)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=2)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 点「开启」→ 等奖励标题消失(连等封顶 OPEN_CLICK_MAX,超限 = 落点失配 fail 交回主循环)。
        until 等待在框架里无界,画面不变时落地复查恒不过,节点自设封顶;失配兜底语义见模块 docstring。"""
        if self._advanced_once and not self.entry_ok(self.last_screenshot):
            self._advanced_once = False
            back = self.current_prep_screen(self.last_screenshot) is not None
            return self.round_success(
                '茶歇奖励已开启,已回备战(交回主循环)' if back
                else '茶歇奖励已开启(已离开本画面,交回主循环)',
                wait=1)
        self._open_rounds += 1
        if self._open_rounds > OPEN_CLICK_MAX:
            return self.round_fail(
                f'点开启后未切屏(奖励标题恒在,>{OPEN_CLICK_MAX}轮;'
                f'落点失配形态交回主循环按实际画面分发)')
        rr = self.round_by_find_and_click_area(
            self.last_screenshot, _SCREEN, A_OPEN,
            until_not_find_all=[(_SCREEN, A_TITLE)],
            success_wait=2.0, retry_wait=1.0)
        if self.node_clicked and not self._advance_reported:
            self._advance_reported = True
            self._report_node_advance()
        if rr.is_success:
            self._advanced_once = True
            return self.round_success('已点开启,画面已切走(交回主循环)',
                                      wait=0.5)
        self._advanced_once = True
        return rr
