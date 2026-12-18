from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_choose_curio import (
    DivUniChooseCurio,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
    find_notice_screen,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    BLESS_SCREEN,
    find_bless_cards,
    is_event_dialog_page,
    is_event_options_page,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniClaimBless(SrOperation):
    """把战后连续弹出的「选择祝福」各页选完:每页现找卡、选左起第 N 张、
    点确认,一直处理到回到对局探索画面;连续多页自动继续。
    每页认出后先等 2 秒再点卡(页面淡入,动画没完时游戏不接受点击、
    现找卡也会找不全);点卡后等 1.5 秒看「确认」亮没亮——没亮就是没
    选中,重新现找再重点同一张(只在「确认」没亮时重点,这时没有卡被
    选中,重点不会取消别人的选择),一页最多点 3 次,仍没选中判失败。
    卡的张数和排法会变(常见 3 张等宽;奇物「降维骰子」生效时一页只有 2 张、
    整组居中),点卡前按卡带亮色列投影现找每张卡的横向范围,不按固定卡位点;
    日志与状态写出一页找到几张、点的是第几张、点了几次。页上的卡少于
    slot 时失败,状态写明「这一页只有 N 张卡」;一张都找不到时同样失败。
    页上有灰色不可选的卡时现找分不出,点到它按没选中重点,3 次后失败。
    确认祝福页以后,游戏可能弹出「点击空白处关闭」的说明弹窗(方程展开、
    获得祝福、站点卡升级这类),本 op 会逐个点空白关掉,直到回到对局探索。
    精英战的祝福领完以后,游戏还会弹「选择奇物」页,
    本 op 认出它就调 DivUniChooseCurio 选掉,然后结束。
    事件里调用时(back_to_event=True),领完最后一页祝福游戏回到的是事件
    对话页或事件选项页,本 op 认出事件页就以「祝福领完、已回事件页」成功
    收场;默认(False)时终点仍是对局探索,落在事件页会按原来的路走重试
    预算、报「换页动画中,画面未定」失败。
    起点:差分宇宙-选择祝福;终点:差分宇宙-探索(back_to_event=True 时
    事件对话页/事件选项页也算终点)。
    副作用:祝福、奇物选定即生效,不可逆(不消耗资源)。
    初版不挑卡,按位置固定选第 N 张;选哪张的策略以后再做。
    耗时:一页约 7 秒(含进页先等 2 秒),常见 4 页约 30 秒,出选择奇物再加
    约 5 秒——经 MCP 跑要用不等待结果的方式发起(block=false),再用
    get_run_status 取结果;等结果的方式客户端 30 秒就超时。

    :param slot: 每页选现找出的卡片里左起第几张,取值 1~3;页上没这么多张时
        失败。其它值构造时抛 ValueError。
    :param curio_slot: 弹出「选择奇物」页时选左起第几张,1~3,原样交给
        DivUniChooseCurio;其它值构造时抛 ValueError。没弹这一页时用不到。
    :param back_to_event: 在差分宇宙事件里调用时置 True:领完祝福落回事件
        对话页/事件选项页也算成功收场(状态「祝福领完、已回事件页」)。
        默认 False,终点只认对局探索。
    """

    STATUS_SELECTED: ClassVar[str] = '已选卡'
    STATUS_CONFIRMED: ClassVar[str] = '已确认'
    STATUS_NEXT_PAGE: ClassVar[str] = '下一页'
    STATUS_POPUP: ClassVar[str] = '有说明弹窗'
    STATUS_POPUP_CLOSED: ClassVar[str] = '弹窗已关'
    STATUS_BACK_EXPLORE: ClassVar[str] = '已回对局探索'
    #: 成功收场状态:祝福领完、奇物选完、已回对局探索
    STATUS_BLESS_CURIO_DONE: ClassVar[str] = '祝福领完、奇物选完、已回对局探索'
    #: 成功收场状态(back_to_event=True):祝福领完、已回事件页
    STATUS_BACK_EVENT: ClassVar[str] = '祝福领完、已回事件页'

    #: 最多处理的祝福页数:实测一场战斗最多 4 页,封顶防「确认」点了没生效来回空转
    MAX_PAGES: ClassVar[int] = 12
    #: 每页第一次点卡前的等待(秒):页面淡入动画约 1~2 秒,动画没完时游戏
    #: 不接受点击、现找卡也会找不全
    FADE_IN_WAIT_SECONDS: ClassVar[float] = 2.0
    #: 一页点卡的封顶(次):点完「确认」没亮 = 没选中,重新现找再重点,点满
    #: 还没亮判失败
    MAX_CARD_CLICKS: ClassVar[int] = 3
    #: 点卡后到验「确认」亮没亮的等待(秒)
    CLICK_CHECK_WAIT_SECONDS: ClassVar[float] = 1.5
    #: 确认节点连等封顶(轮):点确认后换页动画通常 1~2 秒
    MAX_CONFIRM_WAITS: ClassVar[int] = 15
    #: 关说明弹窗连点封顶(次):实机见过连弹 3 层,留余量
    MAX_POPUP_CLOSES: ClassVar[int] = 10

    def __init__(self, ctx: SrContext, slot: int = 1, curio_slot: int = 1,
                 back_to_event: bool = False):
        """
        :param ctx: 上下文
        :param slot: 每页选左起第几张祝福卡,1~3
        :param curio_slot: 选择奇物页选左起第几张,1~3
        :param back_to_event: 事件里调用时置 True,落回事件页也算成功
        """
        if slot not in (1, 2, 3):
            raise ValueError(f'slot 只支持 1~3,收到 {slot}')
        if curio_slot not in (1, 2, 3):
            raise ValueError(f'curio_slot 只支持 1~3,收到 {curio_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 选择祝福')
        self.slot: int = slot  # 每页选左起第几张卡(1 起)
        self.curio_slot: int = curio_slot  # 选择奇物页选左起第几张(1 起)
        self.back_to_event: bool = back_to_event  # 事件里调用时落回事件页也算成功
        # 本页计数在换页时清零(下一页标题出现 = 上一页确认已生效)
        self._pages_done: int = 0  # 已确认完的祝福页数
        self._confirm_waits: int = 0  # 确认节点为等页面切换的连续轮数
        self._fadein_waited: bool = False  # 本页是否已等过淡入(第一次点卡前先等)
        self._click_count: int = 0  # 本页已点卡的次数
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniClaimBless.MAX_POPUP_CLOSES)

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[BLESS_SCREEN])
        if screen_name == BLESS_SCREEN:
            return self.round_success(status='在选择祝福')
        return self.round_fail(status='起点不对,应在选择祝福画面')

    @node_from(from_name='起点判定')
    @node_from(from_name='判断去向', status=STATUS_NEXT_PAGE)
    @operation_node(name='选卡', node_max_retry_times=10)
    def choose_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 先判亮色「确认」:亮 = 有卡被选中,直接去确认;走不到这一步(确认
        # 没亮)才点卡,这时没有已选中的卡,重点不会取消别人的选择
        if self.round_by_find_area(screen, BLESS_SCREEN, '按钮-确认-可点').is_success:
            return self.round_success(status=DivUniClaimBless.STATUS_SELECTED)
        if not self._fadein_waited:
            # 每页第一次点卡前先等淡入:动画没完时游戏不接受点击,现找卡也不全
            self._fadein_waited = True
            return self.round_wait(status='刚进这一页,先等页面淡入',
                                   wait=DivUniClaimBless.FADE_IN_WAIT_SECONDS)
        if self._click_count >= DivUniClaimBless.MAX_CARD_CLICKS:
            return self.round_fail(
                status=f'第 {self.slot} 张卡点了 {self._click_count} 次,「确认」仍未变亮')
        # 现找各张卡:卡的张数和排法都会变(3 张等宽 / 2 张居中),按卡带
        # 亮色列投影分段,段中心是点击位置;每次重点前都重新现找(上一帧
        # 可能还在动画中,找得不准)
        cards = find_bless_cards(self.ctx, screen)
        log.info('%s 现找祝福卡:共 %d 张 %s', self.display_name, len(cards), cards)
        if len(cards) < self.slot:
            return self.round_fail(
                status=f'这一页只有 {len(cards)} 张卡,没有第 {self.slot} 张')
        card = cards[self.slot - 1]
        # 卡的点击位置是现找的,不在画面档里;点卡自己的中心
        self.ctx.controller.click(Point(card.click_x, card.click_y))
        self._click_count += 1
        return self.round_wait(
            status=(f'这一页找到 {len(cards)} 张卡,第 {self._click_count} 次点'
                    f'第 {self.slot} 张({card}),等「确认」变亮'),
            wait=DivUniClaimBless.CLICK_CHECK_WAIT_SECONDS)

    @node_from(from_name='选卡', status=STATUS_SELECTED)
    @operation_node(name='确认', node_max_retry_times=10)
    def confirm_page(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # until_not(亮确认消失)在换页动画期间恒不满足,round_wait 无界,连等封顶兜底
        self._confirm_waits += 1
        if self._confirm_waits > DivUniClaimBless.MAX_CONFIRM_WAITS:
            return self.round_fail(
                status=f'点确认后页面未切换,连续等待 {self._confirm_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-选择祝福', '按钮-确认',
            until_not_find_all=[('差分宇宙-选择祝福', '按钮-确认-可点')],
            pre_delay=0.3, success_wait=1, retry_wait=1)
        if result.is_success:
            self._confirm_waits = 0
            return self.round_success(status=DivUniClaimBless.STATUS_CONFIRMED)
        return result

    @node_from(from_name='判断去向', status=STATUS_POPUP)
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return close_notice_popup(self, screen, self._popup_state,
                                  success_status=DivUniClaimBless.STATUS_POPUP_CLOSED)

    @node_from(from_name='确认', status=STATUS_CONFIRMED)
    @node_from(from_name='关说明弹窗', status=STATUS_POPUP_CLOSED)
    @operation_node(name='判断去向', node_max_retry_times=10)
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 说明弹窗最先判:弹窗可能盖在「选择祝福」页上,标题仍认得出;
        # 先判标题会带着弹窗去选卡,点击被弹窗挡住
        if find_notice_screen(self, screen) is not None:
            return self.round_success(status=DivUniClaimBless.STATUS_POPUP)
        # 精英战祝福领完弹「选择奇物」:交给子 op 选掉,
        # 它做完已回对局探索(它的终点即本 op 的终点)
        if self.round_by_find_area(
                screen, '差分宇宙-选择奇物', '标题-选择奇物').is_success:
            sub_op = DivUniChooseCurio(self.ctx, slot=self.curio_slot)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(
                    status=DivUniClaimBless.STATUS_BLESS_CURIO_DONE)
            return self.round_fail(status=op_result.status)
        # 对局探索的标志先于标题判:两张画面同帧都可能出现时,回探索是终态优先
        if self.round_by_find_area(screen, '差分宇宙-探索', '楼层类型').is_success:
            self._popup_state.reset()
            return self.round_success(status=DivUniClaimBless.STATUS_BACK_EXPLORE)
        if self.round_by_find_area(screen, BLESS_SCREEN, '标题-选择祝福').is_success:
            # 确认已生效(上一页吃掉了)= 有进展:本页计数清零,新页重新等淡入再点卡
            self._confirm_waits = 0
            self._popup_state.reset()
            self._fadein_waited = False
            self._click_count = 0
            self._pages_done += 1
            if self._pages_done >= DivUniClaimBless.MAX_PAGES:
                return self.round_fail(
                    status=f'已连续处理 {self._pages_done} 页祝福仍未回对局探索')
            return self.round_success(status=DivUniClaimBless.STATUS_NEXT_PAGE)
        # 事件里调用时,领完最后一页祝福落回的是事件页:在最后的重试之前
        # 多认一次(back_to_event 默认 False,这条不执行,判断顺序不变)
        if self.back_to_event and self._is_event_page(screen):
            return self.round_success(status=DivUniClaimBless.STATUS_BACK_EVENT)
        # 三种去向都没认出 = 换页动画中:走重试预算(节点上限兜底),非无界等待
        return self.round_retry(status='换页动画中,画面未定', wait=1)

    def _is_event_page(self, screen: MatLike) -> bool:
        """事件页:事件选项页(两个标志都在)或事件对话页(「选择」按钮或
        继续箭头)。"""
        return (is_event_options_page(self.ctx, screen)
                or is_event_dialog_page(self.ctx, screen))
