"""货币战争 主角光环选择画面 op(1+N)。

位面末 BOSS 战前强制选择:观察(认一遍 + 上报)→ 决策(固定规则)→ 动作(调选主角光环
动作 op ``CwActionPickAura``:点卡 → 拖主角 → 微距确认)→ 判效,做完交回主循环。

形态(观察/决策/动作/判效):

- 观察 node = 入口门(标识-主角光环标题,miss = round_fail 交回主循环)+ 调底层函数
  ``observe_aura_select_screen`` 一次(认一遍 + 上报,识别单一源与画面观察器共用;读法住
  ``obs/cw_aura_select_obs``:光环名两段纠名〔注册表 ``data/cw_spot_lights.py``〕、光环卡
  中心、预览槽拖拽源点档产点〔槽位 area「前排-N/后排-N」排表;后台格数按对局状态
  ``back_layout`` 选布局档〕、被选中的卡位;名字没读到 / 对不上名单 / 卡区或槽位区没建档
  = 观察失败 round_fail 早退交外环重读,禁带病上报)
  → report 落 ``aura_select_opts`` / ``aura_selected_slot`` / ``aura_protagonist``(坐标不上报:
  槽位是固定建档几何,动作 op 直接读画面档〔备战部署同口径〕,agent 坐标走 analyze_screen
  extras);obs 经 report 写入后即弃,op 内零观察数据副本。
- 决策 = op 内固定规则 v1(常量化,**策略钩子升级位声明**:光环认知决策归后续策略批,
  消费既有 ``aura_select_opts`` 零参读,升级批零 game state 改动):光环卡 = 左卡
  (``aura_card_slot=1``)+ 前排第一张预览卡(= 画面档「前排-1」)。
- 动作 node = ``CwActionPickAura(self.ctx, CwActionPickAuraParam(...)).run()`` 并读它交回的
  结果(不成功 → 以失败结束本次访问,共用助手 ``round_fail_if_action_op_failed``)。选主角
  光环的记账(光环名写 ``chosen_aura``、归属槽写 ``aura_slot``)由动作 op 在确认点击发出后
  写,本 op 不写。
- 判效 node = 回到备战家族画面(框架画面判定 ``current_prep_screen``)∧ 光环屏标题消失 双锚
  (**非 until 原语承载**——until 系 area 点击原语专属,本 op 的动作是动作 op)。判效 miss 不
  重试(确认没落地是事实而非偶发),带双锚现场 round_fail 交外环。替换确认弹窗在场(目标
  角色身上已有光环)同样以成功交回主循环——主循环下一帧按画面身份派
  ``CwScreenAuraReplaceConfirm``。
  **固定选左卡 + 板已满 + 左卡是「占用 2 团队规模」光环 = 超限态**(出战被游戏静默拒绝;
  备战帧读出 X > Y 由出战前规模超限守卫拦下,解除动作归策略侧)——光环代价进状态容器后
  此形态可算,选哪张卡的决策升级位同上。
  **不消费「按钮-返回备战界面」**(放弃 = 主角未选 = 堵主线持续,fail 交外环如实暴露)。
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
        """入口门 + 调底层函数一次(认一遍 + 上报)→ 动作。

        门 miss = round_fail 交回主循环重判;光环名没读到 / 任一槽归一失败 /
        档 area 缺失(卡中心取不出)= 观察失败 round_fail 早退交外环重读
        (底层函数零写零上报,禁带病上报——门全域语义)。"""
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
        """判效:替换确认弹窗在场 → 成功交回主循环(下一帧派弹窗 op);回到备战家族画面
        (框架画面判定)∧ 光环屏标题消失 → 成功;都不成立 → 失败交回主循环,不重试
        (**非 until 原语承载**,见模块 docstring)。"""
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
