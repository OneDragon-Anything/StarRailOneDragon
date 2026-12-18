"""货币战争 主角光环选择画面 op:位面末 BOSS 战前强制选择,观察 → 决策 → 动作(调 ``CwActionPickAura``)→ 判效,做完交回主循环。
观察 node = 入口门(miss = round_fail 交回主循环)+ 调 ``observe_aura_select_screen`` 认一遍并上报;名字没读到 / 对不上名单 / 区域没建档 = 观察失败交外环重读,禁带病上报。
决策 = 固定规则 v1:左卡(``aura_card_slot=1``)+ 前排第一张预览卡(画面档「前排-1」);记账(光环名写 ``chosen_aura``、归属槽写 ``aura_slot``)由动作 op 在确认点击发出后写,本 op 不写。
判效 = 双锚:回备战家族画面 ∧ 光环屏标题消失,miss 不重试交外环;替换确认弹窗在场同样算成功交回主循环(下一帧派 ``CwScreenAuraReplaceConfirm``)。
坑:板已满且左卡是「占用 2 团队规模」光环 = 超限态,出战被游戏静默拒绝(解除归策略侧);不消费「按钮-返回备战界面」——放弃 = 主角未选,堵主线。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.pick_aura import (
    AURA_REPLACE_CONFIRM_SCREEN,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionPickAuraParam
from sr_od.application.currency_war.obs.cw_aura_select_obs import (
    A_TITLE,
    AURA_SELECT_SCREEN,
    ROW_FRONT,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_aura_action import (
    CwActionPickAura,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_aura_select_observer import (
    observe_aura_select_screen,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )

#: 决策固定规则 v1 的取值(常量化;策略钩子升级位声明见模块头):左卡 + 前排第一张预览卡。
_AURA_CARD_SLOT_V1: int = 1
_ROW_V1: str = ROW_FRONT
_SLOT_V1: int = 1


class CwScreenAuraSelect(CwOperation):
    """主角光环选择:读光环 → 固定规则 v1(左卡 + 前排第一)→ 调选主角光环动作 op → 判效回备战。
    起点:货币战争-主角光环选择;终点:选择完成,画面回货币战争-备战(交回主循环;目标
    角色身上已有光环时先弹替换确认弹窗,同样交回主循环由它处理)。
    消耗:确认后本位面主角绑定生效(不可逆;光环随位面重选)。

    :param ctx: 框架上下文(MCP 反射协议字段)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-主角光环选择')

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门 + 调 ``observe_aura_select_screen`` 一次(认一遍 + 上报)→ 动作。
        门 miss = round_fail 交回主循环重判;光环名没读到 / 归一失败 / 档 area 缺失 = 观察失败 round_fail 交外环重读(底层函数零写零上报,禁带病上报)。"""
        # TODO: 读候选之前等画面稳定(刚进画面时卡名常未渲染完,第一帧常全部认不出);待跟进事项落实后移除本缺口。
        screen = self.last_screenshot
        if not self.round_by_find_area(screen, AURA_SELECT_SCREEN, A_TITLE).is_success:
            return self.round_fail('非主角光环选择屏')
        result = observe_aura_select_screen(
            self.ctx, screen, session=self._session())
        if result.names_unread:
            return self.round_fail(
                f'光环名没读到(left={result.reading.raw_left!r} '
                f'right={result.reading.raw_right!r},观察失败交外环重读)')
        if result.names_unlisted:
            return self.round_fail(
                f'光环名标准化失败(left={result.reading.aura_left!r} '
                f'right={result.reading.aura_right!r},'
                f'观察失败交外环重读)')
        if result.centers_missing:
            return self.round_fail('光环卡中心取不出(档 area 缺失,交外环)')
        if result.slots_missing:
            return self.round_fail('预览槽位档取不出(档 area 缺失,交外环)')
        log.info('[cw-aura] 光环观察 left=%s right=%s(标准化后),'
                 '预览产点 %d 个', result.reading.aura_left,
                 result.reading.aura_right,
                 sum(len(v) for v in result.reading.preview_points.values()))
        return self.round_success('光环已读,交动作', wait=0)

    @node_from(from_name='观察')
    @operation_node(name='动作')
    def act(self) -> OperationRoundResult:
        """调选主角光环动作 op 并读它交回的结果(v1 固定决策:左卡 + 前排槽 1)。

        点卡 / 拖主角 / 微距确认与记账都在动作 op 里;它不成功(对局状态没就绪那类带原因的
        失败)就以失败结束本次访问——不读的话,这个失败在 bot 路径上没人接。"""
        decision = CwActionPickAuraParam(
            aura_card_slot=_AURA_CARD_SLOT_V1, row=_ROW_V1, slot=_SLOT_V1)
        log.info('[cw-aura] 选主角光环动作 拖拽源=(%s, %d),光环卡位 %d(v1 固定左卡+前排第一)',
                 _ROW_V1, _SLOT_V1, _AURA_CARD_SLOT_V1)
        result = CwActionPickAura(self.ctx, decision).run()
        failed = self.round_fail_if_action_op_failed(result, 'CwActionPickAura')
        if failed is not None:
            return failed
        return self.round_success('选主角光环动作已发出,交判效', wait=0.3)

    @node_from(from_name='动作')
    @operation_node(name='判效')
    def verify(self) -> OperationRoundResult:
        """判效:替换确认弹窗在场 → 成功交回主循环(下一帧派弹窗 op);回到备战家族画面(框架画面判定)∧ 光环屏标题消失 → 成功;都不成立 → 失败交回主循环,不重试。"""
        screen = self.last_screenshot
        if self.at_screen(screen, AURA_REPLACE_CONFIRM_SCREEN):
            return self.round_success('替换确认弹窗在场,交回主循环处理弹窗', wait=0.5)
        back = self.current_prep_screen(screen) is not None
        aura_gone = not self.round_by_find_area(
            screen, AURA_SELECT_SCREEN, A_TITLE, crop_first=False).is_success
        if back and aura_gone:
            return self.round_success('已回备战(判效双锚过,交回主循环)',
                                      wait=2.0)
        return self.round_fail(
            f'光环确认未生效(判效双锚 miss:back={back} aura_gone={aura_gone})')
