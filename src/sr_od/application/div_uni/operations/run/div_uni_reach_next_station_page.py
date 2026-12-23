from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.entry.div_uni_choose_miracle import (
    DivUniChooseMiracle,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
    find_notice_screen,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    CARD_SCREEN,
    EXPLORE_SCREEN,
    NEXT_STATION_SCREEN,
    find_cards_in_grid,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniReachNextStationPage(SrOperation):
    """把按完随意门以后游戏接着弹出的页面逐个处理掉,停在「选择下一站」页:
    面具升级弹窗、信标已部署弹窗、「获得站点卡」这类说明弹窗、冒险站的
    「××挑战」挑战说明弹窗点空白关闭,愿力满盈页交给 DivUniChooseMiracle
    选奇迹,「选择站点卡」页整片网格现找卡片选第 card_slot 张、点「确定」。
    起点:刚按完随意门,下面任何一种都算——对局探索(按门的动画还没开始,
    等 1 秒再看,连等 3 轮还在则失败「随意门还没按」)、面具升级弹窗、
    愿力满盈页、「选择站点卡」页、信标已部署弹窗、说明弹窗、「选择下一站」
    页本身;其它画面失败「起点画面不是过门以后的页面(认出的是「X」)」。
    终点:差分宇宙-选择下一站。
    副作用:面具升级时愿力清零;奇迹选定就吃了。「重随」不点(会换卡并
    消耗次数)。本 op 不按交互键,按门归 DivUniEnterDoor 或 DivUniRunCombatRegion。
    耗时约 15~30 秒,经 MCP 跑要用不等待结果的方式发起(block=false)。
    「选择站点卡」页刚弹出时卡面可能还没渲染完:现找读到 0 张按「页面
    没出齐」连等(每轮 0.5 秒、最多 6 轮),读到卡才点;连等封顶才失败。
    弹窗链实机见过「面具升级 → 愿力满盈 → 信标已部署」和「…愿力满盈 →
    选择站点卡 → 信标已部署」两种顺序(后者是奇迹选到「指定 1 个区域」类时
    多出的选卡页),本 op 不假设顺序,出哪个处理哪个。

    :param miracle_slot: 愿力满盈页选左起第几张奇迹卡,1~3,原样交给
        DivUniChooseMiracle;其它值构造时抛 ValueError。愿力不够升级面具时
        用不到这个参数。初版不挑卡,固定按位置选,选哪张是以后的策略。
    :param card_slot: 弹出「选择站点卡」页时选第几张卡,1~15,按行从左到右、
        行间从上到下数;其它值构造时抛 ValueError。页上现找的张数没有这么多
        时 op 失败,状态写明找到几张。没弹这页时用不到这个参数。
    """

    STATUS_MASK_UPGRADE: ClassVar[str] = '面具升级弹窗'
    STATUS_CARD_PAGE: ClassVar[str] = '停在选择站点卡'
    STATUS_BEACON: ClassVar[str] = '信标已部署弹窗'
    STATUS_NOTICE_POPUP: ClassVar[str] = '说明弹窗'
    #: 成功收场状态:已到选择下一站页
    STATUS_AT_NEXT_STATION: ClassVar[str] = '已到选择下一站页'

    #: 起点允许的画面(画面级判定清单);说明弹窗类浮层没有独有标志,
    #: 由「点击空白处关闭」文字兜底
    START_SCREENS: ClassVar[list[str]] = [
        NEXT_STATION_SCREEN,
        '差分宇宙-面具升级',
        '差分宇宙-愿力满盈',
        CARD_SCREEN,
        '差分宇宙-信标已部署',
        EXPLORE_SCREEN,
    ]
    #: 起点判定的连等封顶(轮,每轮 1 秒):按门以后的加载画面可能持续几秒,
    #: 探索的「楼层类型」标志线上也有过连续几帧漏认的记录,先再看一会儿再判失败
    MAX_START_WAITS: ClassVar[int] = 15
    #: 判断去向的连等封顶(轮):弹窗链每步 1~3 秒,最长的一条链 6 步;
    #: 选奇迹子 op 自己约 10 秒
    MAX_WHERE_WAITS: ClassVar[int] = 40
    #: 还在对局探索(按门的动画未开始)的连等封顶(轮,每轮 1 秒)
    MAX_EXPLORE_WAITS: ClassVar[int] = 3
    #: 关说明弹窗连点封顶(次):见过的链里最多 2 个弹窗,留 5 倍
    MAX_POPUP_CLICKS: ClassVar[int] = 10
    #: card_slot 取值范围:选择站点卡页三条卡片行、见过 13 张,取上限 15
    MIN_CARD_SLOT: ClassVar[int] = 1
    MAX_CARD_SLOT: ClassVar[int] = 15

    #: 读到 0 张站点卡按「页面没出齐」连等的封顶(轮,每轮等 0.5 秒约 3 秒):
    #: 页面过渡约 1 秒,留数倍余量;连等封顶才判失败,0 张时绝不点卡
    MAX_EMPTY_CARD_WAITS: ClassVar[int] = 6
    #: 读到 0 张站点卡时的轮间等待(秒)
    EMPTY_CARD_ROUND_WAIT: ClassVar[float] = 0.5

    def __init__(self, ctx: SrContext, miracle_slot: int = 1, card_slot: int = 1):
        """
        :param ctx: 上下文
        :param miracle_slot: 愿力满盈页选左起第几张奇迹卡,1~3
        :param card_slot: 弹「选择站点卡」页时选第几张卡,1~15
        """
        if miracle_slot not in (1, 2, 3):
            raise ValueError(f'miracle_slot 只支持 1~3,收到 {miracle_slot}')
        if not DivUniReachNextStationPage.MIN_CARD_SLOT <= card_slot <= DivUniReachNextStationPage.MAX_CARD_SLOT:
            raise ValueError(
                f'card_slot 取值 {DivUniReachNextStationPage.MIN_CARD_SLOT}~'
                f'{DivUniReachNextStationPage.MAX_CARD_SLOT},收到 {card_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 过门后到选择下一站')
        self.miracle_slot: int = miracle_slot  # 愿力满盈页选左起第几张奇迹卡(1 起)
        self.card_slot: int = card_slot  # 选择站点卡页选第几张卡(1 起,按行数)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._start_waits: int = 0  # 起点判定未认出画面时的连等轮数
        self._where_waits: int = 0  # 判断去向节点的连等轮数(认出画面即归零)
        self._explore_waits: int = 0  # 还在对局探索的连等轮数(认出弹窗即归零)
        self._empty_card_waits: int = 0  # 选站点卡节点读到 0 张卡的连等轮数
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniReachNextStationPage.MAX_POPUP_CLICKS)

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=DivUniReachNextStationPage.START_SCREENS)
        if screen_name in DivUniReachNextStationPage.START_SCREENS:
            return self.round_success()
        # 说明弹窗类浮层(获得站点卡、失去站点卡、挑战说明等)没有独有画面标志,
        # 按画面组逐张认「点击空白处关闭」文字
        if find_notice_screen(self, screen) is not None:
            return self.round_success()
        self._start_waits += 1
        if self._start_waits > DivUniReachNextStationPage.MAX_START_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self.round_fail(status=(
                f'起点画面不是过门以后的页面(认出的是「{full_name if full_name else "未认出"}」)'))
        return self.round_wait(status='起点画面未认出,再看一轮', wait=1)

    @node_from(from_name='起点判定')
    @node_from(from_name='关弹窗')
    @node_from(from_name='选站点卡')
    @operation_node(name='判断去向', node_max_retry_times=5)
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._where_waits += 1
        if self._where_waits > DivUniReachNextStationPage.MAX_WHERE_WAITS:
            return self.round_fail(
                status=f'弹窗链未到选择下一站页,连续等待 {self._where_waits - 1} 轮')
        # 判断顺序:先判终点,再判各弹窗,最后才判「还在对局探索」——弹窗盖在
        # 对局探索上时,底下画面的标志有时还认得出,先判它会误判成门没按
        if self.round_by_find_area(
                screen, NEXT_STATION_SCREEN, '标题-选择下一站').is_success:
            return self.round_success(status=DivUniReachNextStationPage.STATUS_AT_NEXT_STATION)
        if self.round_by_find_area(
                screen, '差分宇宙-面具升级', '文本-面具已升级').is_success:
            self._mark_progress()
            return self.round_success(status=DivUniReachNextStationPage.STATUS_MASK_UPGRADE)
        if self.round_by_find_area(
                screen, '差分宇宙-愿力满盈', '标题-愿力满盈').is_success:
            sub_op = DivUniChooseMiracle(self.ctx, slot=self.miracle_slot)
            op_result = sub_op.execute()
            if op_result.success:
                # 它做完已停在落点(选择方程或选择下一站,两页都算
                # 成功);本节点再看一轮认出落点
                self._mark_progress()
                return self.round_wait(status='奇迹已选,继续看下一张画面', wait=1)
            return self.round_fail(status=op_result.status)
        if self.round_by_find_area(
                screen, CARD_SCREEN, '标题-选择站点卡').is_success:
            self._mark_progress()
            return self.round_success(status=DivUniReachNextStationPage.STATUS_CARD_PAGE)
        if self.round_by_find_area(
                screen, '差分宇宙-信标已部署', '标题-信标已部署').is_success:
            self._mark_progress()
            return self.round_success(status=DivUniReachNextStationPage.STATUS_BEACON)
        if find_notice_screen(self, screen) is not None:
            self._mark_progress()
            return self.round_success(status=DivUniReachNextStationPage.STATUS_NOTICE_POPUP)
        # 还在对局探索(上面各弹窗都未命中):按门的动画还没开始——按门归
        # DivUniEnterDoor / DivUniRunCombatRegion,本 op 只等一小段
        if self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            self._explore_waits += 1
            if self._explore_waits > DivUniReachNextStationPage.MAX_EXPLORE_WAITS:
                return self.round_fail(
                    status='随意门还没按,先调 DivUniEnterDoor 或 DivUniRunCombatRegion')
            return self.round_wait(status='按门的动画可能还没开始,再等一轮', wait=1)
        # 弹窗动画中、画面未定:等一轮;连等到封顶失败
        return self.round_wait(status='画面未定,再等一轮', wait=1)

    def _mark_progress(self) -> None:
        """认出弹窗链上的一步 = 有进展:连等计数归零。"""
        self._where_waits = 0
        self._explore_waits = 0

    @node_from(from_name='判断去向', status=STATUS_CARD_PAGE)
    @operation_node(name='选站点卡', node_max_retry_times=5)
    def choose_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 卡片的排法会变(整片网格里现找,行内从左到右、行间从上到下编号)
        cards = find_cards_in_grid(self.ctx, screen)
        log.info('%s 站点卡现找 %d 张:%s', self.display_name, len(cards),
                 ' '.join(repr(card) for card in cards))
        if len(cards) == 0:
            # 刚到页时卡面可能还没渲染完:读到 0 张按「没出齐」等一下再读,
            # 不点卡也不算失败;连等封顶才判失败
            self._empty_card_waits += 1
            if self._empty_card_waits > DivUniReachNextStationPage.MAX_EMPTY_CARD_WAITS:
                return self.round_fail(
                    status='页面未出齐,'
                           f'连续 {self._empty_card_waits - 1} 轮读到 0 张站点卡')
            return self.round_wait(status='页面还没出齐,读到 0 张卡,再等一轮',
                                   wait=DivUniReachNextStationPage.EMPTY_CARD_ROUND_WAIT)
        self._empty_card_waits = 0
        if len(cards) < self.card_slot:
            return self.round_fail(
                status=f'站点卡只找到 {len(cards)} 张,没有第 {self.card_slot} 张')
        card = cards[self.card_slot - 1]
        # 卡的点击位置是现找的,不在画面档里;点这张卡自己的中心
        self.ctx.controller.click(Point(card.click_x, card.click_y))
        # 点「确定」;落点(信标已部署/说明弹窗/选择下一站)交给判断去向接着认
        result = self.round_by_find_and_click_area(
            screen, CARD_SCREEN, '按钮-确定', pre_delay=0.5, success_wait=2, retry_wait=1)
        if not result.is_success:
            return result
        return self.round_success(
            status=f'已选第 {self.card_slot} 张站点卡并确定({card})')

    @node_from(from_name='判断去向', status=STATUS_MASK_UPGRADE)
    @node_from(from_name='判断去向', status=STATUS_BEACON)
    @node_from(from_name='判断去向', status=STATUS_NOTICE_POPUP)
    @operation_node(name='关弹窗')
    def close_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return close_notice_popup(self, screen, self._popup_state)
