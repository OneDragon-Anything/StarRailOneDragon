from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniCloseInRunMap(SrOperation):
    """在局内地图页点右上关闭,回到对局探索画面。
    起点:差分宇宙-地图(地图页签);终点:差分宇宙-探索。
    其它页签(祝福、方程等)不在本 op 范围,起点判定不认出即失败;
    消耗:零——只关门。

    """

    STATUS_BACK_EXPLORE: ClassVar[str] = '已回对局探索'

    #: 连等封顶(轮):点关闭后回对局探索通常 1 秒内
    MAX_CLOSE_WAITS: ClassVar[int] = 5

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 关闭局内地图')
        self._close_waits: int = 0  # 关闭地图节点的连等轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 「标题-地图」是地图页签独有的 id_mark:切在别的页签时本画面认不出,
        # 走兜底失败(设计约定:别的页签先点「页签-地图」,本 op 不做该兜底)
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-地图'])
        if screen_name == '差分宇宙-地图':
            return self.round_success(status='在地图页')
        return self.round_fail(status='起点不对,应在差分宇宙-地图的地图页签')

    @node_from(from_name='起点判定')
    @operation_node(name='点关闭', node_max_retry_times=5)
    def close_map(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 框架的 until 等待不计重试预算,锚一直等不到会无限点,连等封顶兜底
        self._close_waits += 1
        if self._close_waits > DivUniCloseInRunMap.MAX_CLOSE_WAITS:
            return self.round_fail(
                status=f'点关闭后未回到对局探索,连续等待 {self._close_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-地图', '按钮-关闭',
            until_find_all=[('差分宇宙-探索', '楼层类型')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            # until 的成功等待已在点击函数里睡过(success_wait=1.5),换状态不再补等
            return self.round_success(status=DivUniCloseInRunMap.STATUS_BACK_EXPLORE)
        return result
