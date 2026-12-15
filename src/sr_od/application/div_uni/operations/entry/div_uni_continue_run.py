from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniContinueRun(SrOperation):
    """从差分宇宙入口或模式选择页继续一局进行中的常规演算,回到对局探索画面。
    起点:差分宇宙(入口)或差分宇宙-模式选择;终点:差分宇宙-探索。
    没有进行中的对局时以失败结束(status=没有进行中的对局)。
    只支持常规演算对局:周期演算进行中时「继续进度」在另一张卡上,位置未建档,不支持。
    """

    STATUS_NO_RUNNING: ClassVar[str] = '没有进行中的对局'
    STATUS_IN_EXPLORE: ClassVar[str] = '已进对局探索'

    #: 继续进度节点连等封顶(轮):3D 场景加载留余量
    MAX_CONTINUE_WAITS: ClassVar[int] = 8

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='继续差分宇宙对局')
        self._continue_waits: int = 0  # 继续进度节点的连等轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙', '差分宇宙-模式选择'])
        if screen_name == '差分宇宙':
            return self.round_success(status='在差分宇宙入口')
        if screen_name == '差分宇宙-模式选择':
            return self.round_success(status='在模式选择')
        return self.round_fail(status='起点不对,需在差分宇宙入口或模式选择页')

    @node_from(from_name='起点判定', status='在差分宇宙入口')
    @operation_node(name='打开模式选择')
    def open_mode_select(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return self.round_by_find_and_click_area(
            screen, '差分宇宙', '按钮-开始游戏',
            until_find_all=[('差分宇宙-模式选择', '标题-模式选择')],
            pre_delay=0.3, success_wait=1, retry_wait=1)

    @node_from(from_name='打开模式选择')
    @node_from(from_name='起点判定', status='在模式选择')
    @operation_node(name='判断有无进行中对局')
    def check_running(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self.round_by_find_area(screen, '差分宇宙-模式选择', '文本-进行中').is_success:
            return self.round_success()
        return self.round_fail(status=DivUniContinueRun.STATUS_NO_RUNNING)

    @node_from(from_name='判断有无进行中对局')
    @operation_node(name='继续进度', node_max_retry_times=5)
    def continue_run(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 进对局要加载 3D 场景;加载期「继续进度」消失,点击失败靠节点重试预算兜
        # (5 次 × 2s)。连等封顶:锚(楼层类型)一直等不到时,until 等待不计重试预算
        self._continue_waits += 1
        if self._continue_waits > DivUniContinueRun.MAX_CONTINUE_WAITS:
            return self.round_fail(
                status=f'点继续进度后对局探索画面未出现,连续等待 {self._continue_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-模式选择', '按钮-继续进度',
            until_find_all=[('差分宇宙-探索', '楼层类型')],
            pre_delay=0.5, success_wait=5, retry_wait=2)
        if result.is_success:
            self._continue_waits = 0
            # until 的成功等待已在点击函数里睡过(success_wait=5),换状态不再补等
            return self.round_success(status=DivUniContinueRun.STATUS_IN_EXPLORE)
        return result
