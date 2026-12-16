from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    find_station_cards,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseNextStation(SrOperation):
    """在「选择下一站」页点选一张站点卡、点「确定」,把游戏接着弹的说明弹窗
    (「失去站点卡」这类)点掉,等加载完,停在下一站的对局探索画面。
    起点:差分宇宙-选择下一站;终点:差分宇宙-探索。
    站点卡张数会变(见过 3 张、4 张,整组居中摆),点卡前现找每张卡的横向
    范围,不按张数建卡位。
    副作用:不可逆——确定以后就进了所选的区域,这一页没有关闭 / 返回按钮,
    按 ESC 也没反应。消耗:零——「重抽」会换一批站点卡、花宇宙碎片,本 op
    永不点。初版固定选第 N 张,不挑(哪类区域、什么等级、带不带信标,是以后
    的策略;读卡面内容归画面识别器)。耗时约 10 秒(加载约 6 秒)。

    :param slot: 选从左往右第几张站点卡,1~5;其它值构造时抛 ValueError。
        实际抽到的张数没有这么多时 op 失败,状态写明「只抽到 M 张」。
    """

    STATUS_ALREADY_SELECTED: ClassVar[str] = '这页已选过卡'
    STATUS_CARD_SELECTED: ClassVar[str] = '已选站点卡'
    STATUS_RECONFIRM: ClassVar[str] = '确定没生效,再点一次'
    #: 成功收场状态:已进入下一站(对局探索画面)
    STATUS_ENTERED: ClassVar[str] = '已进入下一站'

    #: 现找卡前先判「按钮-确定-可点」:已经选过卡(比如上一次 op 在这一步
    #: 失败、人手动点了卡)就不用再点(设计书 17)
    ALREADY_SELECTED_AREA: ClassVar[str] = '按钮-确定-可点'

    #: 选卡节点为等「确定」变亮的连等封顶(轮):点卡后「确定」变亮通常 1 秒内
    MAX_SELECT_WAITS: ClassVar[int] = 10
    #: 判断去向的连等封顶(轮,每轮等 1.5 秒,约 22 秒):加载约 6 秒,留 3 倍
    MAX_LOAD_WAITS: ClassVar[int] = 15
    #: 关说明弹窗连点封顶(次):见过 1 个,留余量(设计书 17)
    MAX_POPUP_CLICKS: ClassVar[int] = 3
    #: 确定重按封顶(次):按满没反应判失败
    MAX_RECONFIRM: ClassVar[int] = 3

    def __init__(self, ctx: SrContext, slot: int = 1):
        """
        :param ctx: 上下文
        :param slot: 选从左往右第几张站点卡,1~5
        """
        if slot not in (1, 2, 3, 4, 5):
            raise ValueError(f'slot 只支持 1~5,收到 {slot}')
        SrOperation.__init__(self, ctx, op_name=f'差分宇宙 选择下一站 第{slot}张')
        self.slot: int = slot  # 选从左往右第几张站点卡(1 起)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._select_waits: int = 0  # 选卡节点为等「确定」变亮的连等轮数
        self._load_waits: int = 0  # 判断去向节点为等加载的连等轮数
        self._reconfirm_count: int = 0  # 确定已重按的次数
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniChooseNextStation.MAX_POPUP_CLICKS)
        self._card_clicked: bool = False  # 已点过站点卡(此后只验证「确定」变亮,不重复点)

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-选择下一站'])
        if screen_name == '差分宇宙-选择下一站':
            return self.round_success()
        return self.round_fail(status='起点不对,应在差分宇宙-选择下一站页')

    @node_from(from_name='起点判定')
    @operation_node(name='选卡', node_max_retry_times=5)
    def choose_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 进页面先判「确定」可点:这页已经选过卡就不点,直接去确定
        if self.round_by_find_area(
                screen, '差分宇宙-选择下一站',
                DivUniChooseNextStation.ALREADY_SELECTED_AREA).is_success:
            self._select_waits = 0
            return self.round_success(status=DivUniChooseNextStation.STATUS_ALREADY_SELECTED)
        if self._card_clicked:
            # 已点过卡:只验证「确定」变亮,不重复点(再点已选中的卡会不会
            # 取消选中没验过,能不点就不点);连等封顶兜底
            self._select_waits += 1
            if self._select_waits > DivUniChooseNextStation.MAX_SELECT_WAITS:
                return self.round_fail(
                    status=f'点站点卡后「确定」未变亮,连续等待 {self._select_waits - 1} 轮')
            if self.round_by_find_area(
                    screen, '差分宇宙-选择下一站',
                    DivUniChooseNextStation.ALREADY_SELECTED_AREA).is_success:
                self._select_waits = 0
                return self.round_success(status=DivUniChooseNextStation.STATUS_CARD_SELECTED)
            return self.round_wait(status='已点站点卡,等「确定」变亮', wait=1)
        # 现找各张卡:站点卡张数会变,按卡带白底列投影分段,段中心是点击位置
        cards = find_station_cards(self.ctx, screen)
        if len(cards) < self.slot:
            return self.round_fail(
                status=f'只抽到 {len(cards)} 张站点卡,没有第 {self.slot} 张')
        card = cards[self.slot - 1]
        # 卡的点击位置是现找的,不在画面档里;点卡中心(区域-站点卡带纵坐标中点)
        self.ctx.controller.click(Point(card.click_x, card.click_y))
        self._card_clicked = True
        return self.round_wait(
            status=f'已点第 {self.slot} 张站点卡({card})', wait=0.5)

    @node_from(from_name='选卡')
    @node_from(from_name='判断去向', status=STATUS_RECONFIRM)
    @operation_node(name='确定')
    def confirm(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完交给「判断去向」验落点,不带 until;success_wait 给足加载前段
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-选择下一站', '按钮-确定',
            pre_delay=0.3, success_wait=2, retry_wait=1)

    @node_from(from_name='确定')
    @operation_node(name='判断去向', node_max_retry_times=5)
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 说明弹窗(「失去站点卡」这类)最先判:弹窗盖在这一页上时,底下页面的
        # 标题有时还认得出,先判它会误当成确定没生效;公共关弹窗循环,关完落
        # 下来继续判
        popup_result = close_notice_popup(self, screen, self._popup_state)
        if not popup_result.is_success:
            return popup_result
        # 终点验证只用对局探索的「楼层类型」,不拿「大世界-普通」当证据
        # (对局探索画面上大世界的标志也在)
        if self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            return self.round_success(status=DivUniChooseNextStation.STATUS_ENTERED)
        if self.round_by_find_area(
                screen, '差分宇宙-选择下一站', '标题-选择下一站').is_success:
            # 确定没生效:重按次数 +1,没满 3 次回「确定」
            self._reconfirm_count += 1
            if self._reconfirm_count >= DivUniChooseNextStation.MAX_RECONFIRM:
                return self.round_fail(
                    status=f'确定点了 {DivUniChooseNextStation.MAX_RECONFIRM} 次没反应')
            self._load_waits = 0
            return self.round_success(status=DivUniChooseNextStation.STATUS_RECONFIRM)
        # 加载中:自己数轮数的连续等待——round_wait 不花节点重试预算
        # (round_retry 会,重试预算 5 次约 11 秒,实机加载 10 轮上下根本
        # 等不到;实机验证后修改 R4)
        self._load_waits += 1
        if self._load_waits > DivUniChooseNextStation.MAX_LOAD_WAITS:
            return self.round_fail(
                status=f'加载后没进下一站,连续等待 {self._load_waits - 1} 轮')
        return self.round_wait(status='加载中,未进下一站', wait=1.5)
