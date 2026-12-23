from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniOpenInRunMap(SrOperation):
    """在对局探索画面点左上角面板的「地图」图标,打开局内地图页。
    起点:差分宇宙-探索;终点:差分宇宙-地图(地图页签)。
    消耗:零——只开门,读数归画面识别器。

    """

    STATUS_MAP_OPENED: ClassVar[str] = '已打开局内地图'

    #: 连等封顶(轮):点图标后地图页通常 1 秒内打开
    MAX_OPEN_WAITS: ClassVar[int] = 5

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 打开局内地图')
        self._open_waits: int = 0  # 打开地图节点的连等轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-探索'])
        if screen_name == '差分宇宙-探索':
            return self.round_success(status='在对局探索')
        return self.round_fail(status='起点不对,应在差分宇宙-探索画面')

    @node_from(from_name='起点判定')
    @operation_node(name='点地图图标', node_max_retry_times=5)
    def open_map(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 框架的 until 等待不计重试预算,锚一直等不到会无限点,连等封顶兜底
        self._open_waits += 1
        if self._open_waits > DivUniOpenInRunMap.MAX_OPEN_WAITS:
            return self.round_fail(
                status=f'点地图图标后地图页未打开,连续等待 {self._open_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-探索', '按钮-地图',
            until_find_all=[('差分宇宙-地图', '标题-地图')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            # until 的成功等待已在点击函数里睡过(success_wait=1.5),换状态不再补等
            return self.round_success(status=DivUniOpenInRunMap.STATUS_MAP_OPENED)
        return result
