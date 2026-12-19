from enum import Enum
from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from sr_od.application.div_uni.operations.run.div_uni_reach_next_station_page import (
    DivUniReachNextStationPage,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    read_area_text,
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation


class DivUniEnterDoorAfter(Enum):
    """按完随意门走到哪(DivUniEnterDoor 的 after_door 参数取值)。"""

    #: 处理完过门弹窗链(面具升级、愿力满盈、信标已部署等),停在「选择下一站」页
    NEXT_STATION = 'next_station'
    #: 画面左上角的「楼层类型」消失(进下一站的加载开始)就返回
    FLOOR_TYPE_GONE = 'floor_type_gone'


class DivUniEnterDoor(SrOperation):
    """站在随意门正前方时按交互键「随意门」。按完门走到哪由参数 after_door
    定:next_station(默认)把门后的过场页面处理交给 DivUniReachNextStationPage
    (面具升级、愿力满盈、信标已部署等),停在「选择下一站」页;
    floor_type_gone 在画面左上角的「楼层类型」消失(进下一站的加载开始)
    就返回,门后还有什么页面归调用方接手。
    起点:差分宇宙-探索,且「文本-交互对象」读到「随意门」才算在门前
    (先调 DivUniApproachDoor 走到门前);终点:差分宇宙-选择下一站
    (next_station),或「楼层类型」消失(floor_type_gone)。
    键帽在、文字读到别的 → 门没醒或站错了(如实机见过的「事件」——事件站
    的门在事件做完以前提示是「事件」),失败零动作;
    键帽在、文字没读到(键帽后面是深色景物时文字偶发认不出)→ 用节点重试
    预算再看几轮,用完失败。
    副作用:不可逆——按了随意门就是离开这一站了;面具升级时愿力清零;
    奇迹选定就吃了(发生在 DivUniReachNextStationPage 里,只在 next_station
    取值发生)。「重随」不点(会换卡并消耗次数)。
    耗时约 20 秒(next_station)/约 5 秒(floor_type_gone),经 MCP 跑要用
    不等待结果的方式发起(block=false)。

    :param miracle_slot: 愿力满盈页选左起第几张奇迹卡,1~3,原样经
        DivUniReachNextStationPage 交给 DivUniChooseMiracle;其它值构造时抛
        ValueError。愿力不够升级面具时用不到这个参数。初版不挑卡,固定按
        位置选,选哪张是以后的策略。
    :param card_slot: 弹出「选择站点卡」页时选第几张卡,1~15,按行从左到右、
        行间从上到下数,原样交给 DivUniReachNextStationPage;其它值构造时抛
        ValueError。没弹这页时用不到这个参数。
    :param after_door: 按完门走到哪,取 DivUniEnterDoorAfter 的值:
        'next_station'(默认,处理完过门弹窗链停在「选择下一站」页)或
        'floor_type_gone'(「楼层类型」消失就返回);其它值构造时抛
        ValueError。
    """

    STATUS_REPRESS: ClassVar[str] = '交互没生效,重按随意门'
    #: 按键已生效:对局探索的「楼层类型」消失,过场开始(next_station 取值
    #: 用它交接给弹窗链节点)
    STATUS_DOOR_TAKEN: ClassVar[str] = '门动画开始'
    #: 成功收场状态:「楼层类型」已消失(floor_type_gone 取值到此收场)
    STATUS_FLOOR_GONE: ClassVar[str] = '楼层类型已消失'
    #: 成功收场状态:已到选择下一站页(由 DivUniReachNextStationPage 走到)
    STATUS_AT_NEXT_STATION: ClassVar[str] = '已到选择下一站页'

    #: 起点判定连对局探索都认不出时,用节点重试预算再看几轮、每轮等 1 秒
    #: (这张画面的标志线上有过连续几帧漏认的记录)
    START_MAX_RETRY: ClassVar[int] = 3
    #: 交互键重按封顶(次):按满还没反应判失败
    MAX_REPRESS: ClassVar[int] = 3
    #: 按键后提示消失、楼层类型还在的过渡段连等封顶(轮,每轮 1 秒):
    #: 动画要开始的过渡只该几帧
    MAX_PENDING_WAITS: ClassVar[int] = 5
    #: 按交互键后等弹窗出来的动画时间(秒)
    INTERACT_SETTLE_WAIT: ClassVar[float] = 1.5
    #: card_slot 取值范围:选择站点卡页三条卡片行、见过 13 张,取上限 15
    MIN_CARD_SLOT: ClassVar[int] = 1
    MAX_CARD_SLOT: ClassVar[int] = 15

    def __init__(self, ctx: SrContext, miracle_slot: int = 1, card_slot: int = 1,
                 after_door: str = DivUniEnterDoorAfter.NEXT_STATION.value):
        """
        :param ctx: 上下文
        :param miracle_slot: 愿力满盈页选左起第几张奇迹卡,1~3
        :param card_slot: 弹「选择站点卡」页时选第几张卡,1~15
        :param after_door: 按完门走到哪,取 DivUniEnterDoorAfter 的值
        """
        if miracle_slot not in (1, 2, 3):
            raise ValueError(f'miracle_slot 只支持 1~3,收到 {miracle_slot}')
        if not DivUniEnterDoor.MIN_CARD_SLOT <= card_slot <= DivUniEnterDoor.MAX_CARD_SLOT:
            raise ValueError(
                f'card_slot 取值 {DivUniEnterDoor.MIN_CARD_SLOT}~'
                f'{DivUniEnterDoor.MAX_CARD_SLOT},收到 {card_slot}')
        after_door_values = [item.value for item in DivUniEnterDoorAfter]
        if after_door not in after_door_values:
            raise ValueError(
                f'未知的 after_door: {after_door!r}(可用: {" / ".join(after_door_values)})')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 按随意门进下一站')
        self.miracle_slot: int = miracle_slot  # 愿力满盈页选左起第几张奇迹卡(1 起)
        self.card_slot: int = card_slot  # 选择站点卡页选第几张卡(1 起,按行数)
        self.after_door: DivUniEnterDoorAfter = DivUniEnterDoorAfter(after_door)  # 按完门走到哪
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._pressed: bool = False  # 本轮运行是否已按过交互键
        self._repress_count: int = 0  # 交互键已重按的次数
        self._pending_waits: int = 0  # 提示消失后等动画开始的连等轮数

    def handle_init(self) -> None:
        """每次 execute 前把按键与计数状态归零(实例复用再跑时从干净状态起)。"""
        self._pressed = False
        self._repress_count = 0
        self._pending_waits = 0

    @operation_node(name='起点判定', is_start_node=True, node_max_retry_times=START_MAX_RETRY)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 判两样:在对局探索、「文本-交互对象」读到「随意门」。必须读到文字
        # 才算在门前:事件站的门在事件做完以前提示是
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
    @node_from(from_name='按交互键', status=STATUS_REPRESS)
    @operation_node(name='按交互键')
    def press_interact(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if not self._pressed:
            # 随意门立在 3D 场景里,不是屏上的按钮——对它攻击点击、撞门都没反应,
            # 游戏给它的入口只有交互键(实机实测);模拟宇宙进下层也是
            # 对入口按交互键,同一个先例。按的是配置里的交互键,不写死字母
            self._pressed = True
            self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
            # 落点由本节点下一轮验,不带 until;等弹窗出来的动画时间
            return self.round_wait(status='已按交互键,等门动画开始',
                                   wait=DivUniEnterDoor.INTERACT_SETTLE_WAIT)
        if not self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            # 楼层类型消失:过场开始了。next_station 交接给弹窗链节点;
            # floor_type_gone 到此收场(没有带这个状态的出边,op 成功结束)
            if self.after_door is DivUniEnterDoorAfter.FLOOR_TYPE_GONE:
                return self.round_success(status=DivUniEnterDoor.STATUS_FLOOR_GONE)
            return self.round_success(status=DivUniEnterDoor.STATUS_DOOR_TAKEN)
        if self.round_by_find_area(screen, EXPLORE_SCREEN, '提示-交互键').is_success:
            # 门提示还在:按键没生效,重按;按满封顶失败
            self._repress_count += 1
            if self._repress_count >= DivUniEnterDoor.MAX_REPRESS:
                return self.round_fail(
                    status=f'按了 {DivUniEnterDoor.MAX_REPRESS} 次随意门没反应')
            self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
            return self.round_success(status=DivUniEnterDoor.STATUS_REPRESS,
                                      wait=DivUniEnterDoor.INTERACT_SETTLE_WAIT)
        # 提示没了但楼层类型还在:动画要开始的过渡段,等 1 秒再判;连等满封顶失败
        self._pending_waits += 1
        if self._pending_waits > DivUniEnterDoor.MAX_PENDING_WAITS:
            return self.round_fail(status='按了随意门以后画面没变')
        return self.round_wait(status='门动画还没开始,再等一轮', wait=1)

    @node_from(from_name='按交互键', status=STATUS_DOOR_TAKEN)
    @operation_node(name='处理弹窗')
    def handle_popups(self) -> OperationRoundResult:
        sub_op = DivUniReachNextStationPage(
            self.ctx, miracle_slot=self.miracle_slot, card_slot=self.card_slot)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=DivUniEnterDoor.STATUS_AT_NEXT_STATION)
        return self.round_fail(status=op_result.status)
