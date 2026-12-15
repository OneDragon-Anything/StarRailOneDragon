from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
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
        self._popup_clicks: int = 0  # 关说明弹窗已连点空白的次数
        self._popup_miss_rounds: int = 0  # 关说明弹窗连续未见关闭文字的轮数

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
    def close_notice_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 弹窗盖着探索画面时底下的页面被压暗认不出,关闭文字是唯一锚;
        # 弹窗单独建了「差分宇宙-说明弹窗」画面(只有关闭文字,没设标志,设计书)
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-说明弹窗', '文本-点击空白处关闭',
            pre_delay=0.3, success_wait=0.5, retry_wait=0.5)
        if result.is_fail:  # 区域未配置等真失败原样上抛
            return result
        if result.is_success:
            # 点空白关掉一层;两层弹窗间可能有一帧看不到文字,不能一轮没见就算完
            self._popup_miss_rounds = 0
            self._popup_clicks += 1
            if self._popup_clicks > DivUniChooseEquation.MAX_POPUP_CLICKS:
                return self.round_fail(
                    status=f'说明弹窗关不完,已连点 {self._popup_clicks - 1} 次空白')
            return self.round_wait(status='已点空白关闭一层说明弹窗', wait=0.5)
        # 本轮没看到弹窗
        self._popup_miss_rounds += 1
        if self._popup_miss_rounds >= DivUniChooseEquation.POPUP_MISS_ROUNDS_TO_DONE:
            return self.round_success(status='说明弹窗已关完')
        return self.round_wait(status='未见说明弹窗,再确认一轮', wait=0.5)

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
