from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseEquation(SrOperation):
    """在选择方程页选一张方程、点确认、关掉之后弹出的说明弹窗,进入对局探索画面。
    起点:差分宇宙-选择方程;终点:差分宇宙-探索。
    副作用:不可逆——定下本局的方程;本页按 ESC 不弹菜单,必须选完方程才能往下走。
    「确认」按钮有灰、亮两态,亮态未建档,不做选中验证:点完方程卡直接点确认。

    :param equation_slot: 方程卡序号,1-3(从左往右数)。
    """

    EQUATION_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    #: 关说明弹窗的连点封顶(次):选择面具那边实测连弹 3 层,这里留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 6
    #: 连续这么多轮看不到关闭文字才算弹窗关完(防两层弹窗间的一帧空档)
    POPUP_MISS_ROUNDS_TO_DONE: ClassVar[int] = 2
    #: 验落点节点重试预算内每轮等待;3D 场景加载 + 线上「位面」识别时好时坏,给足
    LANDING_RETRY_WAIT: ClassVar[float] = 2

    def __init__(self, ctx: SrContext, equation_slot: int):
        """
        :param ctx: 上下文
        :param equation_slot: 方程卡序号,1-3
        """
        if equation_slot not in DivUniChooseEquation.EQUATION_SLOT_LIST:
            raise ValueError(
                f'equation_slot 只支持 1-3(方程卡从左往右数),收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name=f'选择差分宇宙方程 第{equation_slot}张')
        self.equation_slot: int = equation_slot  # 方程卡序号,1-3,对应画面档 area「方程-{n}」
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniChooseEquation.MAX_POPUP_CLICKS,
            miss_rounds_to_done=DivUniChooseEquation.POPUP_MISS_ROUNDS_TO_DONE)

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-选择方程'])
        if screen_name != '差分宇宙-选择方程':
            return self.round_fail(status='起点不对,需在差分宇宙-选择方程页')
        return self.round_success()

    @node_from(from_name='起点判定')
    @operation_node(name='选择方程')
    def choose_equation(self) -> OperationRoundResult:
        # 方程卡是纯定位区,点击留在本屏;「确认」的选中态(灰变亮)未建档,
        # 不做选中验证,点完卡直接进确认节点(设计书)
        return self.round_by_click_area(
            '差分宇宙-选择方程', f'方程-{self.equation_slot}',
            pre_delay=0.3, success_wait=0.5, retry_wait=0)

    @node_from(from_name='选择方程')
    @operation_node(name='确认方程')
    def confirm_equation(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完就交给「关说明弹窗」节点,不带 until(设计书);success_wait 给足
        # 3D 场景加载 + 弹窗出现的动画时间,避免弹窗循环误判「没有弹窗」
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-选择方程', '按钮-确认',
            pre_delay=0.3, success_wait=5, retry_wait=1)

    @node_from(from_name='确认方程')
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_notice(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return close_notice_popup(self, screen, self._popup_state)

    @node_from(from_name='关说明弹窗')
    @operation_node(name='验落点', node_max_retry_times=15)
    def check_landing(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 终点验证只用「楼层类型」,不拿「大世界-普通」当证据
        # (对局探索画面上大世界的标志也在,设计书)
        if self.round_by_find_area(screen, '差分宇宙-探索', '楼层类型').is_success:
            return self.round_success(status='已进对局探索')
        # 3D 场景加载期找不到:走节点重试预算,预算用完即「没进对局」
        return self.round_retry(
            status='没进对局,对局探索画面未出现', wait=DivUniChooseEquation.LANDING_RETRY_WAIT)
