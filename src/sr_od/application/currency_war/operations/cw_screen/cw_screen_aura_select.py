"""货币战争 主角光环选择 op(1+N;迭代 2026-11-20-cw-p0-chain design
§2.3 op4,**消费既有 CwSelectProtagonist 不改本体**)。

位面末 BOSS 战前强制选择:选光环卡 → 拖主角 → 确认三步(经
CwSelectProtagonist),做完锚定回备战,交回主循环。

形态(观察/决策/动作/判效):

- 观察 node = 入口门(标识-主角光环标题,miss = round_fail 交回主循环)
  + 调底层函数 ``observe_aura_select_screen`` 一次(认一遍 + 上报,识别
  单一源与画面观察器共用;读法住 ``obs/cw_aura_select_obs``:光环名两段
  纠名〔注册表 ``data/cw_spot_lights.py``〕、光环卡中心、预览槽拖拽源点
  档产点〔槽位 area「前排-N/后排-N」排表;后台格数按对局状态
  ``back_layout`` 选布局档〕;名字没读到 / 对不上名单 / 卡区或槽位区
  没建档 = 观察失败 round_fail 早退交外环重读,禁带病上报)
  → report 落 ``aura_select_opts``(坐标不上报:槽位是固定建档几何,
  动作直接读画面档〔备战部署同口径〕,agent 坐标走 analyze_screen
  extras);obs 经 report 写入后即弃,op 内零观察数据副本(白话禁令)。
- 决策 = op 内固定规则 v1(常量化,**策略钩子升级位声明**:光环认知决策
  归后续策略批,消费既有 ``aura_select_opts`` 零参读,升级批零 game state
  改动):``aura_side='left'``(= idx 0)+ 前排第一张预览卡(=
  画面档「前排-1」,前后台下标寻址同备战部署)。
- 动作 node = ``CwSelectProtagonist(self.ctx, aura_side, source_row,
  source_idx).execute()`` 原样消费(点卡选中/拖入主角槽/微距确认三步;
  拖拽源按前后台槽位下标传给底层 op,坐标由它从画面档槽位 area 现读,
  拖拽时序由它按货币战争拖拽统一口径发,op 零内部识别)。
- 判效 node = 回备战标志在场 ∧ 光环屏标题 miss 双锚(**非 until 原语
  承载**——until 系 area 点击原语专属,本 op 动作经子 op execute 非点击
  原语)。判效 miss 不重试(换抓点/换角色重试是给拖拽缺陷打补丁,缺陷已
  在底层 op 修),两种 miss 各自如实交外环:替换确认弹窗在场(目标角色
  身上已带光环,要决策替换还是取消)= 带原因 round_fail;其余 = 确认未
  生效 round_fail 带双锚现场。判效双锚过 = 选择落地:按本次抓点槽写
  ``aura_slot`` + 按点选的光环卡序号写 ``chosen_aura``(选中光环标准名;
  动作上报 ``report_action_aura_select_param`` 单一写函数,与备战帧光标
  观察同字段互证;抓点落后排越值域跳写交观察收尾)。
  **固定选左卡 + 板已满 + 左卡是「占用 2 团队规模」光环 = 超限态**(出战
  被游戏静默拒绝;备战帧读出 X > Y 由出战前规模超限守卫拦下,解除动作归
  策略侧)——光环代价进状态容器后此形态可算,选哪张卡的决策升级位同上。
  **不消费「按钮-返回备战界面」**(放弃 = 主角未选 = 堵主线
  持续,fail 交外环如实暴露)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.aura_select import (
    report_action_aura_select_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.obs.cw_aura_select_obs import (
    A_TITLE,
    AURA_SELECT_SCREEN,
    ROW_FRONT,
)
from sr_od.application.currency_war.operations.actions.cw_select_protagonist import (
    CwSelectProtagonist,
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

#: 分诊/判效跨档锚(回备战标志;area 在备战档)。
A_PREP_BACK: str = '备战标识-购买经验'
#: 替换确认弹窗(目标角色身上已带光环时,点确认后弹出)的画面与身份锚。
AURA_REPLACE_POPUP_SCREEN: str = '货币战争-主角光环选择-替换确认'
AURA_REPLACE_POPUP_ANCHOR: str = '标识-替换确认文案'
#: 判效 miss 的失败原因词:替换确认弹窗在场(要决策替换还是取消,交外环处置)。
STATUS_REPLACE_POPUP: str = '替换确认弹窗在场,交外环处置'

#: 光环卡侧 → ``aura_select_opts`` 序号(画面物理序:左 = idx 0,右 = idx 1;
#: 选择记账按序号取名,上报层零名字转换)。
_AURA_SIDE_IDX: dict[str, int] = {'left': 0, 'right': 1}
#: 决策固定规则 v1 的光环卡侧(常量化;策略钩子升级位声明见模块头)。
_AURA_SIDE_V1: str = 'left'


class CwScreenAuraSelect(CwOperation):
    """主角光环选择:读光环 → 固定规则 v1(left+前排第一)→ 三步链(经
    CwSelectProtagonist)→ 判效回备战。
    起点:货币战争-主角光环选择;终点:选择完成,画面回货币战争-备战
    (交回主循环)。
    消耗:确认后本位面主角绑定生效(不可逆;光环随位面重选)。

    :param ctx: 框架上下文(MCP 反射协议字段)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-主角光环选择')
        # 本次抓点(排键 + 排内 1 基槽位;动作 node 进入时更新,None = 动作未发;
        # 选择记账消费——判效过后按它落 aura_slot,('front', n) → 前排槽 n
        # (n = aura_slot 值域);('back', ·) = 后排越值域跳写)。
        self._last_grab: tuple[str, int] | None = None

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
        return self.round_success('光环已读,交动作三步链', wait=0)

    @node_from(from_name='观察')
    @operation_node(name='动作')
    def act(self) -> OperationRoundResult:
        """三步链原样消费 CwSelectProtagonist(点卡 → 拖主角 → 微距确认;
        **不改本体**),拖拽源按前后台槽位下标寻址传给底层 op(坐标由它从
        画面档槽位 area 现读,前后台下标寻址同备战部署)。v1 固定决策位 =
        前排槽 1。"""
        row, idx = ROW_FRONT, 1
        self._last_grab = (row, idx)
        log.info('[cw-aura] 三步链 拖拽源=(%s, %d)(v1 固定 %s+前排第一)',
                 row, idx, _AURA_SIDE_V1)
        CwSelectProtagonist(self.ctx, _AURA_SIDE_V1, row, idx).execute()
        return self.round_success('三步链已发,交判效', wait=0.3)

    def _report_aura_slot(self) -> None:
        """选择记账:判效双锚过后光环归属槽 + 选中光环名同拍写 logic(动作上报
        单一函数 ``report_action_aura_select_param``;落点 = 本次抓点,
        与备战帧光标观察同字段同语义互证;光环卡 = 动作 node 固定点
        ``'left'`` = ``aura_select_opts`` idx 0,名字由名单按序号单一源提供)。
        ``chosen_aura`` 的消费点 = 上阵规模占用派生(占 2 光环 → 超限可算),
        不记则超限态算不出来。抓点落后排 = 越前排查值域跳写交观察收尾
        (防御面如实申报;该形态 ``chosen_aura`` 同步缺记——无观察写端补采);
        局外(gs 缺席)= 零写,同观察上报口径。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None or self._last_grab is None:
            return
        row, idx = self._last_grab
        if row != ROW_FRONT:
            log.info('[cw-aura] 抓点落%s槽 %d,越 aura_slot 前排'
                     '值域跳写(交下一备战帧观察收尾)', row, idx)
            return
        report_action_aura_select_param(
            gs, idx, aura_idx=_AURA_SIDE_IDX[_AURA_SIDE_V1],
            sig=ChannelSig(family='logic_action', actor='CwScreenAuraSelect',
                           screen=AURA_SELECT_SCREEN, mode='compute'))

    @node_from(from_name='动作')
    @operation_node(name='判效')
    def verify(self) -> OperationRoundResult:
        """判效双锚:回备战标志在场 ∧ 光环屏标题消失(**非 until 原语承载**,
        见模块 docstring)。miss 不重试——拖拽时序已按货币战争拖拽统一口径
        (按下先停再移),确认没落地是事实而非偶发,换抓点/换角色重试是在
        给缺陷打补丁。两种 miss 各自如实交外环:

        - 替换确认弹窗在场(目标角色身上已带光环):这是要决策的事(替换还是
          取消),不是动作失败——带原因交回,由外环处置弹窗;
        - 其余 miss:确认未生效,带双锚现场交回。"""
        screen = self.last_screenshot
        back = self.round_by_find_area(screen, '货币战争-备战', A_PREP_BACK,
                                       crop_first=False).is_success
        aura_gone = not self.round_by_find_area(
            screen, AURA_SELECT_SCREEN, A_TITLE, crop_first=False).is_success
        if back and aura_gone:
            self._report_aura_slot()
            return self.round_success('已回备战(判效双锚过,交回主循环)',
                                      wait=2.0)
        popup = self.round_by_find_area(
            screen, AURA_REPLACE_POPUP_SCREEN, AURA_REPLACE_POPUP_ANCHOR,
            crop_first=False).is_success
        if popup:
            return self.round_fail(STATUS_REPLACE_POPUP)
        return self.round_fail(
            f'光环确认未生效(判效双锚 miss:back={back} aura_gone={aura_gone})')
