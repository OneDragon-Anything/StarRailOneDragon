from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniMoveForward(SrOperation):
    """在对局探索画面让角色往前走一段固定时间,画面留在对局探索。
    起点:差分宇宙-探索;终点:差分宇宙-探索(人物位置前移)。
    只往前走,往左、右、后走不做;与 DivUniTurnView 是一对:一个转镜头,
    一个往前走。供 MCP agent 探索与上层闭环 op(DivUniFightEnemy、
    DivUniApproachDoor)内部步行调用。
    消耗:零——人物位置变了,画面不变。同样的秒数走多远稳不稳定未验
    (设计书 13 未知项),依赖位置的流程不要按固定秒数估路程。

    :param seconds: 走多少秒,取值 0.1~3.0,默认 0.5;超出范围构造时抛
        ValueError。要传带小数的数(如 0.5),传整数(如 1)项目服务会按
        类型不符拒掉。
    """

    #: seconds 取值范围(秒)
    MIN_SECONDS: ClassVar[float] = 0.1
    MAX_SECONDS: ClassVar[float] = 3.0
    #: 走完等人物停稳的时间(秒)
    STOP_WAIT: ClassVar[float] = 0.3

    def __init__(self, ctx: SrContext, seconds: float = 0.5):
        """
        :param ctx: 上下文
        :param seconds: 走多少秒,0.1~3.0
        """
        if not DivUniMoveForward.MIN_SECONDS <= seconds <= DivUniMoveForward.MAX_SECONDS:
            raise ValueError(
                f'seconds 取值 {DivUniMoveForward.MIN_SECONDS}~{DivUniMoveForward.MAX_SECONDS},收到 {seconds}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 往前走')
        self.seconds: float = seconds  # 往前走的秒数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-探索'])
        if screen_name == '差分宇宙-探索':
            return self.round_success(status='在对局探索')
        # 走一步是可逆的小动作,认不出直接失败,调用方看一眼画面重调即可
        return self.round_fail(status='起点不对,应在差分宇宙-探索画面')

    @node_from(from_name='起点判定')
    @operation_node(name='往前走')
    def move_forward(self) -> OperationRoundResult:
        # 3D 场景走路没有屏上控件,只能按住方向键;和模拟宇宙楼层移动同一个做法
        self.ctx.controller.move('w', self.seconds)
        # 走路不产生画面流转,不做转移验证(同 DivUniTurnView 的转向);稍等人物停稳
        return self.round_success(
            status=f'已往前走 {self.seconds} 秒', wait=DivUniMoveForward.STOP_WAIT)
