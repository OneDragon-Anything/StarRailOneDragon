"""主角光环替换确认弹窗的画面 op:目标角色已有光环时,选主角光环动作 op(CwActionPickAura)点确认后游戏弹出;起点固定「货币战争-主角光环选择-替换确认」,点完等识别标志消失才算成(点了≠成了)。
动作 op 点完即记账:点「确认」= 替换生效,对局状态零写;点「取消」= 保住原光环,把对局状态改回旧值。
取消的旧值由调用方显式传回:动作 op 运行结果 ``data['prev']``,弹窗消失后按它回滚(kernel/cw_action_report/pick_aura.rollback_pick_aura)。
不从回执域取旧值——回执域是容量有限的滚动窗,不是 op 间传状态的通道。
坑:弹窗在场时不要再调选主角光环动作 op——弹窗是模态的,再调一次点击落空却照样记账,取消时拿第二次旧值回滚会回滚到没生效的新值上。
"""
from __future__ import annotations

from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.pick_aura import (
    AURA_REPLACE_CONFIRM_SCREEN,
    ROLLBACK_ACTOR,
    rollback_pick_aura,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

#: 弹窗两个按钮的 area 名(画面档「货币战争-主角光环选择-替换确认」)。
_CONFIRM_AREA: str = '按钮-确认'
_CANCEL_AREA: str = '按钮-取消'
#: 弹窗识别标志 area 名(点了以后等它消失)。
_MARK_AREA: str = '标识-替换确认文案'
_DECISIONS: tuple[str, ...] = ('confirm', 'cancel')


class CwScreenAuraReplaceConfirm(CwOperation):
    """处理主角光环的替换确认弹窗:点「确认」让新光环替换角色原有的,或点「取消」保住原光环并把对局状态里的光环记录改回旧值。
    起点:货币战争-主角光环选择-替换确认(弹窗在场);终点:弹窗消失(回到主角光环选择
    画面或备战)。运行结果 ``data`` = ``{'replaced': 是否替换}``。
    副作用:点「确认」后本位面的主角绑定生效,不可逆。
    等待:点击前 0.3 秒;点后等到弹窗的识别标志消失(没消失每秒再点一次),标志消失后停
    1.5 秒。

    :param ctx: 框架上下文(MCP 反射协议字段)。
    :param decision: 'confirm' = 点「确认」替换;'cancel' = 点「取消」保住原光环并把对局
        状态改回旧值。缺省 'confirm'。
    :param prev: decision='cancel' 时必填:选主角光环动作 op(CwActionPickAura)以
        block=True 调用时运行结果 data 里的 prev(旧值字典,原样传回,至少含 chosen_aura 键)。
        decision='confirm' 时不传。"""

    SCREEN_NAME: ClassVar[str] = AURA_REPLACE_CONFIRM_SCREEN

    def __init__(self, ctx: SrContext, decision: str = 'confirm',
                 prev: dict | None = None):
        if decision not in _DECISIONS:
            raise ValueError(
                f'decision 只能是 {" / ".join(repr(d) for d in _DECISIONS)},得到: {decision!r}')
        if decision == 'cancel' and (not isinstance(prev, dict)
                                     or 'chosen_aura' not in prev):
            raise ValueError(
                "decision='cancel' 时必须传 prev:选主角光环动作 op 以 block=True 调用时运行"
                f"结果 data 里的 prev(至少含 chosen_aura 键),得到: {prev!r}")
        CwOperation.__init__(self, ctx, op_name='主角光环替换确认')
        self.decision: str = decision
        self.prev: dict | None = prev
        # 点击已发出的标志:「等识别标志消失」的直到原语每轮重跑整个节点函数,
        # 重入时弹窗可能已消失(那正是等到的结果),再认入口画面会误判「不是本弹窗」而失败。
        self._clicked: bool = False

    @operation_node(name='点弹窗按钮', is_start_node=True)
    def click(self) -> OperationRoundResult:
        """第一次进节点:认画面(不是本弹窗就失败,零点击)→ 点「确认」或「取消」;
        之后每轮重入只交给直到原语验「弹窗识别标志消失」,没消失它会再点。"""
        if not self._clicked:
            screen = self.last_screenshot
            if self.check_and_update_current_screen(
                    screen, screen_name_list=[self.SCREEN_NAME]) != self.SCREEN_NAME:
                return self.round_fail('非主角光环替换确认弹窗', wait=0)
            if self.decision == 'cancel' and game_state_from_ctx(self.ctx) is None:
                # 取消要改对局状态:没有对局上下文就在点之前失败(点了却改不回旧值)。
                return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
            self._clicked = True
        area = _CONFIRM_AREA if self.decision == 'confirm' else _CANCEL_AREA
        return self.round_by_find_and_click_area(
            self.last_screenshot, self.SCREEN_NAME, area,
            pre_delay=0.3, success_wait=1.5, retry_wait=1.0,
            until_not_find_all=[(self.SCREEN_NAME, _MARK_AREA)])

    @node_from(from_name='点弹窗按钮')
    @operation_node(name='收尾')
    def settle(self) -> OperationRoundResult:
        """弹窗已消失:取消分支把对局状态里的光环记录改回旧值;确认分支零写。"""
        replaced = self.decision == 'confirm'
        if not replaced:
            rollback_pick_aura(
                game_state_from_ctx(self.ctx), self.prev,
                sig=ChannelSig(family='logic_action', actor=ROLLBACK_ACTOR,
                               screen=self.SCREEN_NAME, mode='compute'))
            log.info('[cw-aura] 替换确认弹窗点了「取消」,对局状态的光环记录已改回旧值 %s',
                     self.prev)
        else:
            log.info('[cw-aura] 替换确认弹窗点了「确认」,新光环替换生效')
        return self.round_success(
            '已点「确认」,新光环替换生效' if replaced else '已点「取消」,保住原光环',
            data={'replaced': replaced}, wait=1.0)
