from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseCurio(SrOperation):
    """把精英战打完弹出的「选择奇物」页选完:选左起第 N 张奇物卡、点确认,
    直接回到对局探索画面(实机见过一页;选完没有说明弹窗)。
    起点:差分宇宙-选择奇物;终点:差分宇宙-探索。
    副作用:奇物选定即生效,不可逆(不消耗资源)。
    写法照 DivUniClaimBless:选卡 → 确认-可点出现 → 确认 → 判去向,一次
    点击带一组证据,连续等待自己封顶。初版不挑卡,按位置固定选第 N 张;
    选哪张的策略以后再做。耗时约 5 秒,经 MCP 跑要用不等待结果的方式发起
    (block=false),再用 get_run_status 取结果。

    :param slot: 选左起第几张奇物卡,1~3;其它值构造时抛 ValueError。
    """

    STATUS_SELECTED: ClassVar[str] = '已选奇物'
    STATUS_CONFIRMED: ClassVar[str] = '已确认'
    STATUS_BACK_EXPLORE: ClassVar[str] = '已回对局探索'

    CURIO_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    #: 选卡节点连等封顶(轮):点卡后「确认」由灰变白通常 1 秒内
    MAX_SELECT_WAITS: ClassVar[int] = 10
    #: 确认节点连等封顶(轮):点确认后回探索的加载通常几秒
    MAX_CONFIRM_WAITS: ClassVar[int] = 15

    def __init__(self, ctx: SrContext, slot: int = 1):
        """
        :param ctx: 上下文
        :param slot: 选左起第几张奇物卡,1~3
        """
        if slot not in DivUniChooseCurio.CURIO_SLOT_LIST:
            raise ValueError(f'slot 只支持 1~3(奇物卡从左往右数),收到 {slot}')
        SrOperation.__init__(self, ctx, op_name=f'差分宇宙 选择奇物 第{slot}张')
        self.slot: int = slot  # 选左起第几张奇物卡(1 起)
        self._select_waits: int = 0  # 选卡节点为等「确认」变白的连续轮数
        self._confirm_waits: int = 0  # 确认节点为等回到探索的连续轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-选择奇物'])
        if screen_name == '差分宇宙-选择奇物':
            return self.round_success(status='在选择奇物')
        return self.round_fail(status='起点不对,应在选择奇物画面')

    @node_from(from_name='起点判定')
    @node_from(from_name='判断去向', status=STATUS_SELECTED)
    @operation_node(name='选卡', node_max_retry_times=10)
    def choose_curio(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 「已选中再点卡」会不会取消选择没验过,所以先判可点确认:
        # 这页已选过卡就不点,直接去确认
        if self.round_by_find_area(screen, '差分宇宙-选择奇物', '按钮-确认-可点').is_success:
            self._select_waits = 0
            return self.round_success(status=DivUniChooseCurio.STATUS_SELECTED)
        # 框架的 until 等待不计重试预算,可点确认一直等不到会无限点,连等封顶兜底
        self._select_waits += 1
        if self._select_waits > DivUniChooseCurio.MAX_SELECT_WAITS:
            return self.round_fail(
                status=f'点奇物卡后「确认」未变白,连续等待 {self._select_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-选择奇物', f'奇物卡-{self.slot}',
            until_find_all=[('差分宇宙-选择奇物', '按钮-确认-可点')],
            pre_delay=0.3, success_wait=1.5, retry_wait=0.5)
        if result.is_success:
            self._select_waits = 0
            return self.round_success(status=DivUniChooseCurio.STATUS_SELECTED)
        return result

    @node_from(from_name='选卡', status=STATUS_SELECTED)
    @operation_node(name='确认', node_max_retry_times=10)
    def confirm_curio(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # until_not(可点确认消失)在加载期间恒不满足,round_wait 无界,连等封顶兜底
        self._confirm_waits += 1
        if self._confirm_waits > DivUniChooseCurio.MAX_CONFIRM_WAITS:
            return self.round_fail(
                status=f'点确认后未回对局探索,连续等待 {self._confirm_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-选择奇物', '按钮-确认',
            until_not_find_all=[('差分宇宙-选择奇物', '按钮-确认-可点')],
            pre_delay=0.3, success_wait=1, retry_wait=1)
        if result.is_success:
            self._confirm_waits = 0
            return self.round_success(status=DivUniChooseCurio.STATUS_CONFIRMED)
        return result

    @node_from(from_name='确认', status=STATUS_CONFIRMED)
    @operation_node(name='判断去向', node_max_retry_times=10)
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 对局探索先判(终态);还在本页 = 确认没生效,回选卡重按
        if self.round_by_find_area(screen, '差分宇宙-探索', '楼层类型').is_success:
            return self.round_success(status=DivUniChooseCurio.STATUS_BACK_EXPLORE)
        if self.round_by_find_area(
                screen, '差分宇宙-选择奇物', '标题-选择奇物').is_success:
            return self.round_success(status=DivUniChooseCurio.STATUS_SELECTED)
        # 回探索的加载中:走重试预算(节点上限兜底),非无界等待
        return self.round_retry(status='确认后加载中,画面未定', wait=1)
