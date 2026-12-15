from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniTurnView(SrOperation):
    """在对局探索画面把镜头往左或往右转一个角度,画面留在对局探索。
    起点:差分宇宙-探索;终点:差分宇宙-探索。
    供对局寻路和实机探索调用(经 MCP 人工探索时转不了镜头)。
    消耗:零——只转镜头,人物不动。
    已知项:「一度对应多少像素」按大世界校准,差分宇宙视野若不同,
    实际转角要实测后在调用方换算(见 operation-flow-11.md 未知项)。

    :param angle: 转多少度,正数往右转、负数往左转,取值 -180~180;
        超出范围构造时抛 ValueError。
    """

    #: 角度取值范围(度)
    MIN_ANGLE: ClassVar[float] = -180.0
    MAX_ANGLE: ClassVar[float] = 180.0

    def __init__(self, ctx: SrContext, angle: float = 90.0):
        if not DivUniTurnView.MIN_ANGLE <= angle <= DivUniTurnView.MAX_ANGLE:
            raise ValueError(
                f'angle 取值 {DivUniTurnView.MIN_ANGLE}~{DivUniTurnView.MAX_ANGLE},收到 {angle}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 转镜头')
        self.angle: float = angle  # 转向角度(度),正右负左

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-探索'])
        if screen_name == '差分宇宙-探索':
            return self.round_success(status='在对局探索')
        return self.round_fail(status='起点不对,应在差分宇宙-探索画面')

    @node_from(from_name='起点判定')
    @operation_node(name='转向')
    def turn(self) -> OperationRoundResult:
        # 镜头转向没有屏上控件,只能鼠标相对移动;不用键盘(前向兼容手机模拟器)
        self.ctx.controller.turn_by_angle(self.angle)
        # 转向不产生画面流转,不做转移验证;稍等镜头稳定
        return self.round_success(wait=0.3)
