"""差分宇宙「一局」DivUniRunGame:从开局后的第一个选择页(或续局的对局
探索)开始,一站一站走到通关结算页或者失败收场。

分工(负责人定):应用做到点「启动」为止交过来;层操作单元只管这一层、
不管结算页;结算页由一局认。层操作单元失败:暂离重进 1 次,再失败退出
当前局;打输了走同一条路(层操作单元规范 G32)。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.div_uni_screen_state import (
    DivUniScreenState,
    DivUniSettleState,
    get_div_uni_screen_state,
    get_div_uni_settle_state,
)
from sr_od.application.div_uni.operations.entry.div_uni_choose_equation import (
    DivUniChooseEquation,
)
from sr_od.application.div_uni.operations.entry.div_uni_choose_mask import (
    DivUniChooseMask,
)
from sr_od.application.div_uni.operations.entry.div_uni_choose_miracle import (
    DivUniChooseMiracle,
)
from sr_od.application.div_uni.operations.run.div_uni_choose_next_station import (
    DivUniChooseNextStation,
)
from sr_od.application.div_uni.operations.run.div_uni_end_and_settle import (
    DivUniEndAndSettle,
)
from sr_od.application.div_uni.operations.run.div_uni_enter_fight import (
    DivUniEnterFight,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
    find_notice_screen,
)
from sr_od.application.div_uni.operations.run.div_uni_reach_next_station_page import (
    DivUniReachNextStationPage,
)
from sr_od.application.div_uni.operations.run.div_uni_return_to_spawn import (
    DivUniReturnToSpawn,
)
from sr_od.application.div_uni.operations.run.div_uni_run_adventure_region import (
    DivUniRunAdventureRegion,
)
from sr_od.application.div_uni.operations.run.div_uni_run_combat_region import (
    DivUniRunCombatRegion,
)
from sr_od.application.div_uni.operations.run.div_uni_run_event_region import (
    DivUniRunEventRegion,
)
from sr_od.application.div_uni.operations.run.div_uni_run_pass_through_region import (
    DivUniRunPassThroughRegion,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    STATIONS_PER_GAME,
    DivUniRegionResult,
    read_region_type,
    read_station_progress,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.application.div_uni.div_uni_strategy_config import DivUniStrategyConfig


@dataclass
class DivUniLayerRecord:
    """一层的运行记录,一局结束时按先后放进运行结果的 data。"""

    level_type: str  # 层的类型;层操作单元没交、一局自己也读不出时为空串
    station: int | None  # 第几站(认层读到的当前站);没读到为空
    success: bool  # 层操作单元报的是成功还是失败
    status: str  # 层操作单元的状态文字
    result: DivUniRegionResult | None  # 层操作单元交来的三样;没交为空


@dataclass
class DivUniStopInfo:
    """停下交还交回的四样。"""

    station: int | None  # 停在第几站(认层读到的当前站);没读到为空
    level_type: str  # 什么类型;读不出为空串
    reason: str  # 为什么停
    page: str  # 人停在哪一页(DivUniScreenState 的值;认不出写「认不出的页面」)


@dataclass
class DivUniGameResult:
    """一局的运行结果 data,每个出口都带。"""

    started: bool  # 这一局开起来了没有(起步不在欢愉假面页、或选面具已确定即为真)
    layers: list[DivUniLayerRecord]  # 逐层记录,按先后
    stopped: DivUniStopInfo | None  # 停下交还的四样;不是停下交还时为空


class DivUniRunGame(SrOperation):
    """打完差分宇宙的一局:开局三个选择页(欢愉假面、愿力满盈、选择方程)
    → 一站一站循环(认层 → 调这一层的层操作单元 → 过门弹窗链 → 选下一站)
    → 最后一站等通关结算页收场。层操作单元失败:暂离重进 1 次,再失败退出
    当前局(点暂停菜单的「结束并结算」);打输了走同一条路。认出没有层操作
    单元的层(奖励、异常、铸造、储蓄间)不重进,直接退出当前局。
    起点:八类画面人停在哪一类都行——开局三页、对局探索(出生点或层里)、
    暂停菜单、选择下一站页、过门途中的页面(面具升级、选择站点卡、信标
    已部署、站点卡升级、获得站点卡、失去站点卡、说明弹窗)、战后页面
    (战斗中、选择祝福、选择奇物、战后的说明弹窗)、结算页(通关或中途被
    结算)、别的页面(事件页、战斗失败页等)。新局从欢愉假面页走开局三页,
    续局从对局探索直接认层。终点四种:通关(停在通关结算页,上面的按钮
    一个都不点,状态「已通关,停在结算页」);没打完已经退出当前局(停在
    差分宇宙入口或大世界);没打完退不出去(局留在对局里);开关开着时的
    停下交还(局留着,状态以「停下交还」开头)。中途被结算的结算页读两遍
    才退出当前局:第一帧「探索成功」可能还没出齐,隔几秒再读一遍,两遍
    都是「探索中断」才算这一局被结算掉了,通关的局不会被当成没打完。
    副作用:不可逆——面具、奇迹、方程选定即生效,各层的战斗打了、门按了,
    层操作单元失败时暂离重进过(不清对局进度);开关关着且重进后再失败时
    这一局被结束并结算掉。站数按画面左上角括号进度读,读不出按「可能是
    最后一站」处理:先等结算页,等不到再照常过门。运行结果 data:
    DivUniGameResult(这一局开起来了没有、逐层记录、停下交还的四样)。
    耗时一局可到小时级,经 MCP 跑要用不等待结果的方式发起(block=false),
    再用 get_run_status 取结果。

    :param challenge_config: 挑战配置对象(代码里现名策略配置)。现在不
        参与任何判断:选方程、选下一站各自经上下文读当前生效的那一份,
        这里只留出「接一份配置」的位置,可以不传。
    :param stop_on_fail: 失败了怎么办的开关,默认关。关(应用无人值守跑):
        层操作单元失败 → 暂离重进 1 次 → 再失败退出当前局;认出没有层操作
        单元的层不重进,直接退出当前局。开(实机探索、验证用):这两种情况
        都停下交还——对局留着,不暂离、不结算、不乱点,状态文字以「停下
        交还」开头、写清停在第几站、什么类型、为什么停、人停在哪一页,
        四样同时放进 data 的 stopped,并存一张截图。实机探索、验证一局时
        传 True,停下交还的地方由接手的 agent 用键鼠和零散的操作单元把这
        一层打过去、过门、选下一站,再从对局探索发一次续局;应用无人值守
        跑时不开。
    """

    #: 通关收场的状态文字(对外约定)
    STATUS_CLEARED: ClassVar[str] = '已通关,停在结算页'
    #: 停下交还的状态文字开头(对外约定)
    STATUS_STOP_PREFIX: ClassVar[str] = '停下交还'
    #: 各处转去「退出当前局」节点统一带的路由状态
    STATUS_QUIT: ClassVar[str] = '退出当前局'
    #: 已退出当前局(结束并结算成功),后面接它带回的状态
    STATUS_QUIT_DONE: ClassVar[str] = '已退出当前局'
    #: 结束并结算失败,局还留着
    STATUS_QUIT_STUCK: ClassVar[str] = '退出当前局失败,局还留着'
    STATUS_NOTICE_CLOSED: ClassVar[str] = '说明弹窗已关完'
    STATUS_LAYER_FOUND: ClassVar[str] = '层类型已认出'
    STATUS_TYPE_UNREAD: ClassVar[str] = '层类型读不出'
    STATUS_NO_LAYER_OP: ClassVar[str] = '这一层没有层操作单元'
    STATUS_LAYER_FAILED: ClassVar[str] = '层操作单元失败'
    STATUS_LAST_STATION: ClassVar[str] = '最后一站,等结算页'
    STATUS_NOT_LAST: ClassVar[str] = '不是最后一站,去过门弹窗链'
    STATUS_NO_SETTLE: ClassVar[str] = '没等到结算页'
    STATUS_RETRY: ClassVar[str] = '收去对局探索再暂离重进'
    STATUS_POPUP_CLOSED: ClassVar[str] = '说明弹窗关完,重新认画面'
    STATUS_COLLECTED: ClassVar[str] = '已收回对局探索'
    STATUS_COLLECTED_LOOK: ClassVar[str] = '已收回对局探索,回看现在在哪'
    STATUS_REENTERED: ClassVar[str] = '已回出生点'
    STATUS_CHAIN_DONE: ClassVar[str] = '已到选择下一站页'
    STATUS_RETRY_CHAIN: ClassVar[str] = '过门弹窗链失败,重试一次'
    STATUS_STATION_ENTERED: ClassVar[str] = '已进入下一站'
    STATUS_RETRY_CHOOSE: ClassVar[str] = '选下一站失败,重试一次'

    #: 表里有层操作单元的层类型(战斗、精英、首领、冒险、事件、财富、商店、
    #: 休整、空白),传给选下一站的能走名单;建层操作单元的分派见
    #: _build_layer_op,两边同源
    RUNNABLE_TYPES: ClassVar[list[str]] = [
        '战斗', '精英', '首领', '冒险', '事件', '财富', '商店', '休整', '空白',
    ]
    #: 面具固定选第 1 行:挑战配置里没有选面具的字段
    MASK_SLOT_DEFAULT: ClassVar[int] = 1
    #: 奇迹固定选第 1 张:挑战配置里没有选奇迹的字段
    MIRACLE_SLOT_DEFAULT: ClassVar[int] = 1
    #: 等结算页最多看几轮:通关结算页按完门约 6 秒才整页出齐
    SETTLE_WAIT_MAX_ROUNDS: ClassVar[int] = 6
    #: 等结算页每一轮的间隔(秒)
    SETTLE_POLL_WAIT: ClassVar[float] = 1.0
    #: 读到中途被结算的结算页后隔几秒再读一遍:要盖过通关结算页整页出齐
    #: 的约 6 秒(「探索成功」按完门约 2 秒出现、约 6 秒整页出齐)
    INTERRUPT_CONFIRM_WAIT: ClassVar[float] = 6.0
    #: 认层读不出层类型时连等的轮数(这张画面的标志线上有过连续几帧漏认的记录)
    TYPE_READ_MAX_WAITS: ClassVar[int] = 3
    #: 认层读不出层类型时每轮的间隔(秒):层加载时左上角还没出字
    TYPE_READ_WAIT: ClassVar[float] = 1.0
    #: 起步认不出画面时连等的轮数(转场动画时长口径)
    UNKNOWN_SCREEN_MAX_WAITS: ClassVar[int] = 3
    #: 起步认不出画面时每轮的间隔(秒)
    UNKNOWN_SCREEN_WAIT: ClassVar[float] = 1.0
    #: 过门弹窗链失败后的重试次数
    MAX_POPUP_CHAIN_RETRIES: ClassVar[int] = 1
    #: 选下一站失败后的重试次数
    MAX_STATION_CHOOSE_RETRIES: ClassVar[int] = 1
    #: 关说明弹窗的连点封顶(次):开局连弹最多见过 5 层,留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 10

    def __init__(self, ctx: SrContext,
                 challenge_config: DivUniStrategyConfig | None = None,
                 stop_on_fail: bool = False):
        """
        :param ctx: 上下文
        :param challenge_config: 挑战配置对象;现在不参与判断,见类说明
        :param stop_on_fail: 失败了怎么办的开关,默认关,见类说明
        """
        SrOperation.__init__(self, ctx, op_name='差分宇宙 一局')
        # 挑战配置对象:现在不参与任何判断,只留出「接一份配置」的位置
        self.challenge_config: DivUniStrategyConfig | None = challenge_config
        self.stop_on_fail: bool = stop_on_fail  # 失败了怎么办的开关(默认关)
        # 关说明弹窗循环的计数器:「关说明弹窗」节点与「收回对局探索」共用
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniRunGame.MAX_POPUP_CLICKS)
        self._chain_retries: int = 0  # 过门弹窗链节点已重试的次数
        self._choose_retries: int = 0  # 选下一站节点已重试的次数
        self._settle_waits: int = 0  # 等结算页节点已看的轮数
        self._type_read_waits: int = 0  # 认层读不出层类型的连等轮数
        self._unknown_waits: int = 0  # 起步认不出画面的连等轮数
        self._collecting_popup: bool = False  # 收回对局探索正处在关弹窗循环里
        self._collect_reenter: bool = False  # 收回对局探索收完后要不要去暂离重进
        self._record_reenter: bool = False  # 这次暂离重进算不算这一层的重进
        self._layer_reentered: bool = False  # 当前这一层已经重进过(每层最多 1 次)
        self._stations_entered: int = 0  # 本局里选下一站成功的次数(防在过门和选站间打转)
        # 认层读到的当前站与总站(画面左上角括号进度,执行期现读);还没认过层为 None
        self._current_station: int | None = None
        self._station_total: int | None = None
        self._current_level_type: str = ''  # 认层读出的层类型;读不出为空串
        self._started: bool = False  # 这一局开起来了没有
        self._quit_reason: str = ''  # 为什么要退出当前局(退出当前局节点的失败状态要带)
        self._layers: list[DivUniLayerRecord] = []  # 逐层记录,按先后

    @classmethod
    def _build_layer_op(cls, ctx: SrContext, level_type: str) -> SrOperation | None:
        """「层类型 → 层操作单元」的表:给层类型,回造好的层操作单元,
        表里没有(奖励、异常、铸造、储蓄间)回 None。"""
        if level_type == '战斗':
            return DivUniRunCombatRegion(ctx, technique_first=True, equation_slot=1)
        if level_type in ('精英', '首领'):
            # 精英、首领按账号的「吃不吃奇巧零食」开关决定要不要先试秘技
            return DivUniRunCombatRegion(
                ctx, technique_first=ctx.game_config.use_quirky_snacks, equation_slot=1)
        if level_type == '冒险':
            return DivUniRunAdventureRegion(ctx)
        if level_type == '事件':
            return DivUniRunEventRegion(ctx, equation_slot=1)
        if level_type in ('财富', '商店', '休整', '空白'):
            return DivUniRunPassThroughRegion(ctx)
        return None

    def _build_result(self) -> DivUniGameResult:
        return DivUniGameResult(started=self._started, layers=self._layers, stopped=None)

    @node_from(from_name='关说明弹窗', status=STATUS_NOTICE_CLOSED)
    @node_from(from_name='收回对局探索', status=STATUS_COLLECTED_LOOK)
    @node_from(from_name='选方程', status=DivUniChooseEquation.STATUS_NEXT_PAGE)
    @node_from(from_name='选方程', status=DivUniChooseEquation.STATUS_AT_BLESS)
    @node_from(from_name='选方程')  # 兜底:子 op 交回没列到的成功状态,回头认画面最稳
    @node_from(from_name='选奇迹')  # 兜底,同上
    @node_from(from_name='选面具')  # 兜底,同上
    @operation_node(name='看现在在哪', is_start_node=True)
    def look_around(self) -> OperationRoundResult:
        return self._route_current_screen()

    def _route_current_screen(self) -> OperationRoundResult:
        """起点节点:认现在停在哪一页,按认出的分流(§2.3 节点 1 的表)。"""
        screen = self.last_screenshot
        state = get_div_uni_screen_state(self.ctx, screen)
        if state != DivUniScreenState.MASK:
            # 起步画面不是欢愉假面页 = 这一局以前就开起来了
            self._started = True
        if state != DivUniScreenState.UNKNOWN:
            # 认出画面的这一轮把连等轮数清零:本节点一局进多次(关弹窗、
            # 选方程后的回环都回到这里),余量不能带着上一段的旧值
            self._unknown_waits = 0
        if state == DivUniScreenState.EXPLORE:
            # 由前一个节点清:进「认层」以前把层类型连等轮数清零
            self._type_read_waits = 0
        data = self._build_result()
        if state in (DivUniScreenState.MASK, DivUniScreenState.WILL_POWER,
                     DivUniScreenState.EQUATION, DivUniScreenState.EXPLORE,
                     DivUniScreenState.NEXT_STATION, DivUniScreenState.TRANSIT):
            return self.round_success(status=state.value, data=data)
        if state == DivUniScreenState.PAUSE_MENU:
            # 从暂停菜单起步的这次回出生点不算这一层的重进,机会留着
            self._record_reenter = False
            return self.round_success(status=state.value, data=data)
        if state == DivUniScreenState.NOTICE:
            self._popup_state.reset()
            return self.round_success(status=state.value, data=data)
        if state == DivUniScreenState.BATTLE_AFTER:
            if self.stop_on_fail:
                return self._stop_and_yield('起步在战后页面')
            self._collect_reenter = False
            return self.round_success(status=state.value, data=data)
        if state == DivUniScreenState.SETTLE_CLEARED:
            return self._cleared()
        if state == DivUniScreenState.SETTLE_INTERRUPTED:
            second = self._confirm_interrupted()
            if second == DivUniSettleState.CLEARED:
                return self._cleared()
            if second == DivUniSettleState.INTERRUPTED:
                return self._quit_or_stop('起步就确认这局已被中途结算')
            return self._route_rescreened()
        if state == DivUniScreenState.BATTLE_FAILED:
            return self._quit_or_stop('起步在战斗失败页,还没有操作单元能收这一页')
        if state in (DivUniScreenState.ENTRY, DivUniScreenState.MODE_SELECT,
                     DivUniScreenState.REGULAR_CALC, DivUniScreenState.WORLD):
            return self.round_fail(
                status='人不在对局里,先调进差分宇宙或继续进度的操作单元', data=data)
        self._unknown_waits += 1
        if self._unknown_waits > DivUniRunGame.UNKNOWN_SCREEN_MAX_WAITS:
            return self.round_fail(
                status=f'起步连续 {self._unknown_waits} 轮认不出画面,局留着', data=data)
        return self.round_wait(status='起步画面未认出,再等一轮',
                               wait=DivUniRunGame.UNKNOWN_SCREEN_WAIT)

    def _route_rescreened(self) -> OperationRoundResult:
        """中途被结算的结算页确认后不在结算页上了:重新认画面按认出的走。"""
        self.screenshot()
        return self._route_current_screen()

    @node_from(from_name='看现在在哪', status=DivUniScreenState.NOTICE.value)
    @operation_node(name='关说明弹窗')
    def close_notice(self) -> OperationRoundResult:
        return close_notice_popup(self, self.last_screenshot, self._popup_state,
                                  success_status=DivUniRunGame.STATUS_NOTICE_CLOSED)

    @node_from(from_name='看现在在哪', status=DivUniScreenState.MASK.value)
    @operation_node(name='选面具')
    def choose_mask(self) -> OperationRoundResult:
        sub_op = DivUniChooseMask(self.ctx, mask_slot=DivUniRunGame.MASK_SLOT_DEFAULT)
        op_result = sub_op.execute()
        if op_result.success:
            # 面具一确定就收不回,这局算开起来了
            self._started = True
            return self.round_success(status=op_result.status, data=self._build_result())
        return self._fail_while_starting('选面具', op_result)

    @node_from(from_name='看现在在哪', status=DivUniScreenState.WILL_POWER.value)
    @node_from(from_name='选面具', status=DivUniChooseMask.STATUS_AT_WILL_POWER)
    @operation_node(name='选奇迹')
    def choose_miracle(self) -> OperationRoundResult:
        sub_op = DivUniChooseMiracle(self.ctx, slot=DivUniRunGame.MIRACLE_SLOT_DEFAULT)
        op_result = sub_op.execute()
        if op_result.success:
            status = op_result.status
            if status == DivUniChooseMiracle.STATUS_AT_NEXT_STATION:
                self._choose_retries = 0
            elif status == DivUniChooseMiracle.STATUS_AT_CARD_PAGE:
                self._chain_retries = 0
            return self.round_success(status=status, data=self._build_result())
        return self._fail_while_starting('选奇迹', op_result)

    @node_from(from_name='看现在在哪', status=DivUniScreenState.EQUATION.value)
    @node_from(from_name='选面具', status=DivUniChooseMask.STATUS_AT_EQUATION)
    @node_from(from_name='选奇迹', status=DivUniChooseMiracle.STATUS_AT_EQUATION)
    @operation_node(name='选方程')
    def choose_equation(self) -> OperationRoundResult:
        # 不传序号:它按挑战配置的「方程优先级」名单挑,名单是空的取左起第 1 张
        sub_op = DivUniChooseEquation(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            if op_result.status == DivUniChooseEquation.STATUS_IN_EXPLORE:
                # 由前一个节点清:进「认层」以前把层类型连等轮数清零
                self._type_read_waits = 0
            return self.round_success(status=op_result.status, data=self._build_result())
        return self._fail_while_starting('选方程', op_result)

    def _fail_while_starting(self, step: str,
                             op_result: OperationResult) -> OperationRoundResult:
        """开局三页的子操作单元失败:截一张图认画面,还在欢愉假面页这一局
        没开起来,不在则已经开起来了、局留着;都以失败结束,开关开着按
        「停下交还」的格式。"""
        screen = self.screenshot()
        state = get_div_uni_screen_state(self.ctx, screen)
        if state != DivUniScreenState.MASK:
            self._started = True
        if self.stop_on_fail:
            return self._stop_and_yield(f'{step}失败({op_result.status})')
        if state == DivUniScreenState.MASK:
            return self.round_fail(
                status=f'这一局没开起来,画面还在欢愉假面页({step}失败:{op_result.status})',
                data=self._build_result())
        return self.round_fail(
            status=f'开局没走完,局留着({step}失败:{op_result.status})',
            data=self._build_result())

    @node_from(from_name='看现在在哪', status=DivUniScreenState.EXPLORE.value)
    @node_from(from_name='选方程', status=DivUniChooseEquation.STATUS_IN_EXPLORE)
    @node_from(from_name='暂离重进', status=STATUS_REENTERED)
    @node_from(from_name='选下一站', status=STATUS_STATION_ENTERED)
    @operation_node(name='认层')
    def read_layer(self) -> OperationRoundResult:
        screen = self.last_screenshot
        level_type = read_region_type(self.ctx, screen)
        progress = read_station_progress(self.ctx, screen)
        if progress is not None:
            self._current_station, self._station_total = progress
        else:
            # 这一站站数读不出:置回空,不沿用上一站的旧值——分流按「站数
            # 没读到」走等结算页,停下交还与逐层记录才写得出「第几站未知」
            self._current_station = None
            self._station_total = None
        if level_type is not None:
            self._current_level_type = level_type
            # 读出的这一轮把连等轮数清零(下一层从零起算)
            self._type_read_waits = 0
            # 表里有没有这种层按 RUNNABLE_TYPES 查(与 _build_layer_op 同源),
            # 不在这里造一遍层操作单元——造好的由「跑这一层」节点按表再建
            if level_type not in DivUniRunGame.RUNNABLE_TYPES:
                self._quit_reason = f'{level_type}层没有层操作单元'
                if self.stop_on_fail:
                    return self._stop_and_yield(f'{level_type}层没有层操作单元')
                return self.round_success(status=DivUniRunGame.STATUS_NO_LAYER_OP,
                                          data=self._build_result())
            return self.round_success(status=DivUniRunGame.STATUS_LAYER_FOUND,
                                      data=self._build_result())
        # 本轮层类型读不出:清成空串,不沿用上一站的旧值——停下交还的
        # 类型要照实写「层类型未知」,不能沿用上一站的
        self._current_level_type = ''
        self._type_read_waits += 1
        if self._type_read_waits > DivUniRunGame.TYPE_READ_MAX_WAITS:
            self._quit_reason = '层类型连续多轮读不出'
            return self.round_success(status=DivUniRunGame.STATUS_TYPE_UNREAD,
                                      data=self._build_result())
        return self.round_wait(status='层类型读不出,再等一轮',
                               wait=DivUniRunGame.TYPE_READ_WAIT)

    @node_from(from_name='认层', status=STATUS_LAYER_FOUND)
    @operation_node(name='跑这一层', screenshot_before_round=False)
    def run_layer(self) -> OperationRoundResult:
        layer_op = self._build_layer_op(self.ctx, self._current_level_type)
        op_result = layer_op.execute()
        region_result = op_result.data if isinstance(op_result.data, DivUniRegionResult) else None
        record_type = (region_result.level_type
                       if region_result is not None and region_result.level_type
                       else self._current_level_type)
        self._layers.append(DivUniLayerRecord(
            level_type=record_type,
            station=self._current_station,
            success=op_result.success,
            status=op_result.status or '',
            result=region_result,
        ))
        screen = self.screenshot()
        settle = get_div_uni_settle_state(self.ctx, screen)
        if settle == DivUniSettleState.INTERRUPTED:
            second = self._confirm_interrupted()
            if second == DivUniSettleState.CLEARED:
                return self._cleared()
            if second == DivUniSettleState.INTERRUPTED:
                return self._quit_or_stop('层操作单元返回后确认这局已被中途结算')
            return self._route_layer_result(op_result)
        if settle == DivUniSettleState.CLEARED:
            return self._cleared()
        return self._route_layer_result(op_result)

    def _route_layer_result(self, op_result: OperationResult) -> OperationRoundResult:
        """层操作单元返回、确认不在结算页上:按它的成败与是不是最后一站分流。"""
        if not op_result.success:
            self._quit_reason = f'层操作单元失败({op_result.status})'
            return self.round_success(status=DivUniRunGame.STATUS_LAYER_FAILED,
                                      data=self._build_result())
        if self._station_total is None or self._current_station == self._station_total:
            # 最后一站,或站数没读到(按可能是最后一站处理)
            self._settle_waits = 0
            return self.round_success(status=DivUniRunGame.STATUS_LAST_STATION,
                                      data=self._build_result())
        self._chain_retries = 0
        return self.round_success(status=DivUniRunGame.STATUS_NOT_LAST,
                                  data=self._build_result())

    @node_from(from_name='跑这一层', status=STATUS_LAST_STATION)
    @operation_node(name='等结算页')
    def wait_settle(self) -> OperationRoundResult:
        settle = get_div_uni_settle_state(self.ctx, self.last_screenshot)
        if settle == DivUniSettleState.INTERRUPTED:
            second = self._confirm_interrupted()
            if second == DivUniSettleState.CLEARED:
                return self._cleared()
            if second == DivUniSettleState.INTERRUPTED:
                return self._quit_or_stop('等结算页时确认这局已被中途结算')
            return self._poll_settle()
        if settle == DivUniSettleState.CLEARED:
            return self._cleared()
        return self._poll_settle()

    def _poll_settle(self) -> OperationRoundResult:
        self._settle_waits += 1
        if self._settle_waits > DivUniRunGame.SETTLE_WAIT_MAX_ROUNDS:
            self._chain_retries = 0
            return self.round_success(status=DivUniRunGame.STATUS_NO_SETTLE,
                                      data=self._build_result())
        return self.round_wait(status='没等到结算页,再等一轮',
                               wait=DivUniRunGame.SETTLE_POLL_WAIT)

    @node_from(from_name='跑这一层', status=STATUS_LAYER_FAILED)
    @node_from(from_name='认层', status=STATUS_TYPE_UNREAD)
    @operation_node(name='失败处理')
    def handle_fail(self) -> OperationRoundResult:
        if self.stop_on_fail:
            return self._stop_and_yield(self._quit_reason or '层操作单元失败')
        if self._layer_reentered:
            return self.round_success(status=DivUniRunGame.STATUS_QUIT,
                                      data=self._build_result())
        self._collect_reenter = True
        self._record_reenter = True
        return self.round_success(status=DivUniRunGame.STATUS_RETRY,
                                  data=self._build_result())

    @node_from(from_name='失败处理', status=STATUS_RETRY)
    @node_from(from_name='看现在在哪', status=DivUniScreenState.BATTLE_AFTER.value)
    @node_from(from_name='收回对局探索', status=STATUS_POPUP_CLOSED)
    @operation_node(name='收回对局探索')
    def collect_explore(self) -> OperationRoundResult:
        if self._collecting_popup:
            # 上一轮在关弹窗:接着关,不认画面(两层弹窗之间的空档里底下
            # 的对局探索露出来,认画面会把「还没关完」当成「收完了」)
            result = close_notice_popup(self, self.last_screenshot, self._popup_state,
                                        success_status=DivUniRunGame.STATUS_POPUP_CLOSED)
            if result.is_success:
                self._collecting_popup = False
                return result
            if result.is_fail:
                self._collecting_popup = False
                return self._uncollectable(f'说明弹窗关不完({result.status})')
            return result  # 等一等:框架重进本节点,标记不动
        return self._collect_screen(self.last_screenshot)

    def _collect_screen(self, screen) -> OperationRoundResult:
        """收回对局探索的认画面与分流(弹窗、对局探索、战后页面、结算页)。"""
        # 说明弹窗按关闭文字认,不用认画面的函数:它把面具升级、获得站点卡
        # 先认成过门途中的页面,这里会把它们当成收不了
        if find_notice_screen(self, screen) is not None:
            self._collecting_popup = True
            self._popup_state.reset()
            return close_notice_popup(self, screen, self._popup_state,
                                      success_status=DivUniRunGame.STATUS_POPUP_CLOSED)
        state = get_div_uni_screen_state(self.ctx, screen)
        if state == DivUniScreenState.EXPLORE:
            return self._collected()
        if state == DivUniScreenState.BATTLE_AFTER:
            sub_op = DivUniEnterFight(self.ctx, technique_first=False, equation_slot=1)
            op_result = sub_op.execute()
            if op_result.success:
                return self._collected()
            return self._uncollectable(f'战后页面没收完({op_result.status})')
        if state == DivUniScreenState.SETTLE_CLEARED:
            return self._cleared()
        if state == DivUniScreenState.SETTLE_INTERRUPTED:
            second = self._confirm_interrupted()
            if second == DivUniSettleState.CLEARED:
                return self._cleared()
            if second == DivUniSettleState.INTERRUPTED:
                return self._uncollectable('确认这局已被中途结算')
            return self._collect_screen(self.screenshot())
        return self._uncollectable(f'人停在没有操作单元能接手的页面({state.value})')

    def _collected(self) -> OperationRoundResult:
        """收完了:从来处决定去哪(失败处理来的去暂离重进,起步来的回看现在在哪)。"""
        self._collecting_popup = False
        status = (DivUniRunGame.STATUS_COLLECTED if self._collect_reenter
                  else DivUniRunGame.STATUS_COLLECTED_LOOK)
        return self.round_success(status=status, data=self._build_result())

    def _uncollectable(self, detail: str) -> OperationRoundResult:
        self._collecting_popup = False
        return self._quit_or_stop(f'收不回对局探索({detail})')

    @node_from(from_name='收回对局探索', status=STATUS_COLLECTED)
    @node_from(from_name='看现在在哪', status=DivUniScreenState.PAUSE_MENU.value)
    @operation_node(name='暂离重进')
    def reenter_spawn(self) -> OperationRoundResult:
        sub_op = DivUniReturnToSpawn(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            if self._record_reenter:
                self._layer_reentered = True
            self._record_reenter = False
            # 由前一个节点清:回出生点后画面在加载,认层要重新连等
            self._type_read_waits = 0
            return self.round_success(status=DivUniRunGame.STATUS_REENTERED,
                                      data=self._build_result())
        return self._quit_or_stop(f'暂离重进失败({op_result.status})')

    @node_from(from_name='看现在在哪', status=STATUS_QUIT)
    @node_from(from_name='认层', status=STATUS_NO_LAYER_OP)
    @node_from(from_name='跑这一层', status=STATUS_QUIT)
    @node_from(from_name='等结算页', status=STATUS_QUIT)
    @node_from(from_name='失败处理', status=STATUS_QUIT)
    @node_from(from_name='收回对局探索', status=STATUS_QUIT)
    @node_from(from_name='暂离重进', status=STATUS_QUIT)
    @node_from(from_name='过门弹窗链', status=STATUS_QUIT)
    @operation_node(name='退出当前局')
    def quit_game(self) -> OperationRoundResult:
        sub_op = DivUniEndAndSettle(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_fail(
                status=(f'{DivUniRunGame.STATUS_QUIT_DONE}:{self._quit_reason};'
                        f'{op_result.status}'),
                data=self._build_result())
        return self.round_fail(
            status=(f'{DivUniRunGame.STATUS_QUIT_STUCK}({op_result.status}):'
                    f'{self._quit_reason}'),
            data=self._build_result())

    @node_from(from_name='跑这一层', status=STATUS_NOT_LAST)
    @node_from(from_name='等结算页', status=STATUS_NO_SETTLE)
    @node_from(from_name='选奇迹', status=DivUniChooseMiracle.STATUS_AT_CARD_PAGE)
    @node_from(from_name='看现在在哪', status=DivUniScreenState.TRANSIT.value)
    @node_from(from_name='过门弹窗链', status=STATUS_RETRY_CHAIN)
    @operation_node(name='过门弹窗链')
    def popup_chain(self) -> OperationRoundResult:
        sub_op = DivUniReachNextStationPage(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            self._choose_retries = 0
            return self.round_success(status=DivUniRunGame.STATUS_CHAIN_DONE,
                                      data=self._build_result())
        state = get_div_uni_screen_state(self.ctx, self.screenshot())
        if state == DivUniScreenState.SETTLE_CLEARED:
            return self._cleared()
        if state == DivUniScreenState.SETTLE_INTERRUPTED:
            second = self._confirm_interrupted()
            if second == DivUniSettleState.CLEARED:
                return self._cleared()
            if second == DivUniSettleState.INTERRUPTED:
                # 这一局已经被结算了,没有东西可重试
                return self._quit_or_stop('过门弹窗链失败后确认这局已被中途结算')
            return self._retry_chain()
        return self._retry_chain()

    def _retry_chain(self) -> OperationRoundResult:
        self._chain_retries += 1
        if self._chain_retries > DivUniRunGame.MAX_POPUP_CHAIN_RETRIES:
            if self.stop_on_fail:
                return self._stop_and_yield('过门弹窗链重试一次仍失败')
            return self.round_fail(status='过门弹窗链重试一次仍失败,局留着',
                                   data=self._build_result())
        return self.round_success(status=DivUniRunGame.STATUS_RETRY_CHAIN,
                                  data=self._build_result())

    @node_from(from_name='过门弹窗链', status=STATUS_CHAIN_DONE)
    @node_from(from_name='选奇迹', status=DivUniChooseMiracle.STATUS_AT_NEXT_STATION)
    @node_from(from_name='看现在在哪', status=DivUniScreenState.NEXT_STATION.value)
    @node_from(from_name='选下一站', status=STATUS_RETRY_CHOOSE)
    @operation_node(name='选下一站')
    def choose_station(self) -> OperationRoundResult:
        sub_op = DivUniChooseNextStation(self.ctx, follow_priority=True,
                                         runnable_types=list(DivUniRunGame.RUNNABLE_TYPES))
        op_result = sub_op.execute()
        if op_result.success:
            self._stations_entered += 1
            # 进了下一站,这一层的重进机会重新算
            self._layer_reentered = False
            # 由前一个节点清:进「认层」以前把层类型连等轮数清零
            self._type_read_waits = 0
            if self._stations_entered > STATIONS_PER_GAME:
                return self.round_fail(
                    status=(f'进过的站数 {self._stations_entered} 超过一局的站数 '
                            f'{STATIONS_PER_GAME},在过门和选下一站之间打转'),
                    data=self._build_result())
            return self.round_success(status=DivUniRunGame.STATUS_STATION_ENTERED,
                                      data=self._build_result())
        self._choose_retries += 1
        if self._choose_retries > DivUniRunGame.MAX_STATION_CHOOSE_RETRIES:
            if self.stop_on_fail:
                return self._stop_and_yield('选下一站重试一次仍失败')
            return self.round_fail(status='选下一站重试一次仍失败,局留着',
                                   data=self._build_result())
        return self.round_success(status=DivUniRunGame.STATUS_RETRY_CHOOSE,
                                  data=self._build_result())

    def _confirm_interrupted(self) -> DivUniSettleState:
        """「中途被结算的结算页」的确认:隔几秒新截一张图再读一次,原样交回。
        还是 INTERRUPTED 才算确认;变成 CLEARED 是上一帧漏了「探索成功」;
        变成 NONE 是现在不在结算页上了。在节点里直接等、等完重截一张图,
        不用轮次自环(「跑这一层」「过门弹窗链」重进节点会把子操作单元再跑
        一遍);先例是模拟宇宙楼层移动里的裸等 + 重取帧。"""
        time.sleep(DivUniRunGame.INTERRUPT_CONFIRM_WAIT)
        screen = self.screenshot()
        return get_div_uni_settle_state(self.ctx, screen)

    def _cleared(self) -> OperationRoundResult:
        """通关收场:停在结算页,上面的按钮一个都不点,不接出边。"""
        log.info('%s 认出通关结算页,停在结算页收场', self.display_name)
        return self.round_success(status=DivUniRunGame.STATUS_CLEARED,
                                  data=self._build_result())

    def _quit_or_stop(self, reason: str) -> OperationRoundResult:
        """要去退出当前局的出口:开关关着带 STATUS_QUIT 去「退出当前局」
        节点;开着停下交还。"""
        self._quit_reason = reason
        if self.stop_on_fail:
            return self._stop_and_yield(reason)
        return self.round_success(status=DivUniRunGame.STATUS_QUIT,
                                  data=self._build_result())

    def _stop_and_yield(self, reason: str) -> OperationRoundResult:
        """停下交还(开关开着时各失败出口共用):对局留着,不暂离、不结算、
        不乱点。状态文字以「停下交还」开头带四样,四样同时放进 data 的
        stopped,存一张截图,以失败结束。"""
        screen = self.screenshot()
        state = get_div_uni_screen_state(self.ctx, screen)
        page_text = (state.value if state != DivUniScreenState.UNKNOWN
                     else '认不出的页面')
        station_text = (f'第{self._current_station}站'
                        if self._current_station is not None else '第几站未知')
        type_text = self._current_level_type if self._current_level_type else '层类型未知'
        stop_info = DivUniStopInfo(station=self._current_station,
                                   level_type=self._current_level_type,
                                   reason=reason, page=page_text)
        file_name = self.save_screenshot(prefix=DivUniRunGame.STATUS_STOP_PREFIX)
        log.info('%s %s:%s,%s,%s,人停在「%s」,截图 %s', self.display_name,
                 DivUniRunGame.STATUS_STOP_PREFIX, station_text, type_text,
                 reason, page_text, file_name or '没存上')
        return self.round_fail(
            status=(f'{DivUniRunGame.STATUS_STOP_PREFIX}:{station_text},'
                    f'{type_text},{reason},人停在「{page_text}」'),
            data=DivUniGameResult(started=self._started, layers=self._layers,
                                  stopped=stop_info))
