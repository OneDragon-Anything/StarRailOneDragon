from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.entry.div_uni_choose_miracle import (
    DivUniChooseMiracle,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    CARD_SCREEN,
    EXPLORE_SCREEN,
    find_cards_in_grid,
    read_area_text,
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation


class DivUniEnterDoor(SrOperation):
    """站在随意门正前方时按交互键「随意门」,把游戏接着弹出来的面具升级
    弹窗、愿力满盈选奇迹、信标已部署等说明弹窗逐个处理掉,停在「选择下一站」页。
    起点:差分宇宙-探索,且「文本-交互对象」读到「随意门」才算在门前
    (先调 DivUniApproachDoor 走到门前);终点:差分宇宙-选择下一站。
    键帽在、文字读到别的 → 门没醒或站错了(如实机见过的「事件」——事件站
    的门在事件做完以前提示是「事件」),失败零动作(实机验证后修改 S6);
    键帽在、文字没读到(键帽后面是深色景物时文字偶发认不出)→ 用节点重试
    预算再看几轮,用完失败。
    副作用:不可逆——按了随意门就是离开这一站了;面具升级时愿力清零;
    奇迹选定就吃了。「重随」不点(会换卡并消耗次数)。
    耗时约 20 秒,经 MCP 跑要用不等待结果的方式发起(block=false)。
    弹窗链实机见过「面具升级 → 愿力满盈 → 信标已部署」和「…愿力满盈 →
    选择站点卡 → 信标已部署」两种顺序(后者是奇迹选到「指定 1 个区域」类时
    多出的选卡页),本 op 不假设顺序,出哪个处理哪个;「选择站点卡」页由
    本 op 现找卡片选第 card_slot 张、点确定再接着走。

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
    STATUS_REPRESS: ClassVar[str] = '交互没生效,重按随意门'
    #: 成功收场状态:已到选择下一站页
    STATUS_AT_NEXT_STATION: ClassVar[str] = '已到选择下一站页'

    #: 起点判定连对局探索都认不出时,用节点重试预算再看几轮、每轮等 1 秒
    #: (这张画面的标志线上有过连续几帧漏认的记录)
    START_MAX_RETRY: ClassVar[int] = 3
    #: 判断去向的连等封顶(轮):弹窗链每步 1~3 秒,最长的一条链 6 步;
    #: 选奇迹子 op 自己约 10 秒
    MAX_WHERE_WAITS: ClassVar[int] = 40
    #: 交互键重按封顶(次):按满还没反应判失败
    MAX_REPRESS: ClassVar[int] = 3
    #: 关说明弹窗连点封顶(次):见过的链里最多 2 个弹窗,留 5 倍(设计书 16)
    MAX_POPUP_CLICKS: ClassVar[int] = 10
    #: 按交互键后等弹窗出来的动画时间(秒)
    INTERACT_SETTLE_WAIT: ClassVar[float] = 1.5
    #: card_slot 取值范围:选择站点卡页三条卡片行、见过 13 张,取上限 15
    MIN_CARD_SLOT: ClassVar[int] = 1
    MAX_CARD_SLOT: ClassVar[int] = 15

    def __init__(self, ctx: SrContext, miracle_slot: int = 1, card_slot: int = 1):
        """
        :param ctx: 上下文
        :param miracle_slot: 愿力满盈页选左起第几张奇迹卡,1~3
        :param card_slot: 弹「选择站点卡」页时选第几张卡,1~15
        """
        if miracle_slot not in (1, 2, 3):
            raise ValueError(f'miracle_slot 只支持 1~3,收到 {miracle_slot}')
        if not DivUniEnterDoor.MIN_CARD_SLOT <= card_slot <= DivUniEnterDoor.MAX_CARD_SLOT:
            raise ValueError(
                f'card_slot 取值 {DivUniEnterDoor.MIN_CARD_SLOT}~{DivUniEnterDoor.MAX_CARD_SLOT},'
                f'收到 {card_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 按随意门进下一站')
        self.miracle_slot: int = miracle_slot  # 愿力满盈页选左起第几张奇迹卡(1 起)
        self.card_slot: int = card_slot  # 选择站点卡页选第几张卡(1 起,按行数)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._where_waits: int = 0  # 判断去向节点的连等轮数(认出画面即归零)
        self._repress_count: int = 0  # 交互键已重按的次数
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniEnterDoor.MAX_POPUP_CLICKS)

    @operation_node(name='起点判定', is_start_node=True, node_max_retry_times=START_MAX_RETRY)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 判两样:在对局探索、「文本-交互对象」读到「随意门」。必须读到文字
        # 才算在门前(实机验证后修改 S6):事件站的门在事件做完以前提示是
        # 「事件」,只认键帽会在门前把 F 按到事件上
        if not self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            # 连对局探索都认不出:标志线上有过连续几帧漏认,用重试预算再看
            return self.round_retry(
                status='起点不对或画面未认出,应在差分宇宙-探索画面,再看一轮', wait=1)
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, '文本-交互对象')
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            return self.round_success()
        if self.round_by_find_area(screen, EXPLORE_SCREEN, '提示-交互键').is_success:
            if text != '':
                return self.round_fail(
                    status=f'门前的提示是「{text}」,不是随意门')
            # 键帽在但文字没读到(识别偶发):用节点重试预算再看几轮
            return self.round_retry(
                status='键帽在但随意门文字未读到,再看一轮', wait=1)
        return self.round_fail(
            status='不在随意门前,先调 DivUniApproachDoor 走到门前')

    @node_from(from_name='起点判定')
    @node_from(from_name='判断去向', status=STATUS_REPRESS)
    @operation_node(name='按交互键')
    def press_interact(self) -> OperationRoundResult:
        # 随意门立在 3D 场景里,不是屏上的按钮——对它攻击点击、撞门都没反应,
        # 游戏给它的入口只有交互键(探索 B、探索 C 实测);模拟宇宙进下层也是
        # 对入口按交互键,同一个先例。按的是配置里的交互键,不写死字母
        self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
        # 落点由「判断去向」验,不带 until;等弹窗出来的动画时间
        return self.round_success(wait=DivUniEnterDoor.INTERACT_SETTLE_WAIT)

    @node_from(from_name='按交互键')
    @node_from(from_name='关弹窗')
    @node_from(from_name='选站点卡')
    @operation_node(name='判断去向', node_max_retry_times=5)
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._where_waits += 1
        if self._where_waits > DivUniEnterDoor.MAX_WHERE_WAITS:
            return self.round_fail(
                status=f'弹窗链未到选择下一站页,连续等待 {self._where_waits - 1} 轮')
        # 判断顺序:先判终点,再判各弹窗,最后才判「还在对局探索」——弹窗盖在
        # 对局探索上时,底下画面的标志有时还认得出,先判它会误当成交互没生效
        if self.round_by_find_area(
                screen, '差分宇宙-选择下一站', '标题-选择下一站').is_success:
            return self.round_success(status=DivUniEnterDoor.STATUS_AT_NEXT_STATION)
        if self.round_by_find_area(
                screen, '差分宇宙-面具升级', '文本-面具已升级').is_success:
            self._mark_progress()
            return self.round_success(status=DivUniEnterDoor.STATUS_MASK_UPGRADE)
        if self.round_by_find_area(
                screen, '差分宇宙-愿力满盈', '标题-愿力满盈').is_success:
            sub_op = DivUniChooseMiracle(self.ctx, slot=self.miracle_slot)
            op_result = sub_op.execute()
            if op_result.success:
                # 它做完已停在落点(选择方程或选择下一站,编排者已定两页都算
                # 成功);本节点再看一轮认出落点
                self._mark_progress()
                return self.round_wait(status='奇迹已选,继续看下一张画面', wait=1)
            return self.round_fail(status=op_result.status)
        if self.round_by_find_area(
                screen, CARD_SCREEN, '标题-选择站点卡').is_success:
            self._mark_progress()
            return self.round_success(status=DivUniEnterDoor.STATUS_CARD_PAGE)
        if self.round_by_find_area(
                screen, '差分宇宙-信标已部署', '标题-信标已部署').is_success:
            self._mark_progress()
            return self.round_success(status=DivUniEnterDoor.STATUS_BEACON)
        if self.round_by_find_area(
                screen, '差分宇宙-说明弹窗', '文本-点击空白处关闭').is_success:
            self._mark_progress()
            return self.round_success(status=DivUniEnterDoor.STATUS_NOTICE_POPUP)
        # 「交互没生效」要两样同时在:还在对局探索,右下角的 F 提示也还在。
        # 按完键提示会先消失、弹窗晚一点才出来,这一小段算「等着」不算没生效
        if (self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success
                and self.round_by_find_area(
                    screen, EXPLORE_SCREEN, '提示-交互键').is_success):
            self._repress_count += 1
            if self._repress_count >= DivUniEnterDoor.MAX_REPRESS:
                return self.round_fail(
                    status=f'按了 {DivUniEnterDoor.MAX_REPRESS} 次随意门没反应')
            return self.round_success(status=DivUniEnterDoor.STATUS_REPRESS)
        # 弹窗动画中、按完提示消失还没弹出来:等一轮;连等到封顶失败
        return self.round_wait(status='画面未定,再等一轮', wait=1)

    def _mark_progress(self) -> None:
        """认出弹窗链上的一步 = 有进展:连等与重按计数归零。"""
        self._where_waits = 0
        self._repress_count = 0

    @node_from(from_name='判断去向', status=STATUS_CARD_PAGE)
    @operation_node(name='选站点卡')
    def choose_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 卡片的排法会变(整片网格里现找,行内从左到右、行间从上到下编号;
        # 实机验证后修改 S2)
        cards = find_cards_in_grid(self.ctx, screen)
        log.info('%s 站点卡现找 %d 张:%s', self.display_name, len(cards),
                 ' '.join(repr(card) for card in cards))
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
