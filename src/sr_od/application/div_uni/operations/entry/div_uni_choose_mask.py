from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseMask(SrOperation):
    """在欢愉假面页选一张开局面具、点确定、关掉「获得面具」弹窗,到选择方程页。
    起点:差分宇宙-欢愉假面;终点:差分宇宙-选择方程。
    副作用:不可逆——确定面具即开局,本页没有关闭按钮、按 ESC 也不退出,
    失败时无法自行脱困,留在画面上由上层兜底。
    面具列表只支持可见区第 1-3 行,不支持滚动。

    :param mask_slot: 面具列表可见区第几行,1-3(从上往下数,随滚动内容变)。
    """

    MASK_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    def __init__(self, ctx: SrContext, mask_slot: int):
        """
        :param ctx: 上下文
        :param mask_slot: 面具列表可见区第几行,1-3
        """
        if mask_slot not in DivUniChooseMask.MASK_SLOT_LIST:
            raise ValueError(
                f'mask_slot 只支持 1-3(可见区行位),收到 {mask_slot};列表滚动未支持')
        SrOperation.__init__(self, ctx, op_name=f'选择差分宇宙面具 第{mask_slot}行')
        self.mask_slot: int = mask_slot  # 面具可见区行位,1-3,对应画面档 area「面具-{n}」

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-欢愉假面'])
        if screen_name != '差分宇宙-欢愉假面':
            return self.round_fail(status='起点不对,需在差分宇宙-欢愉假面页')
        return self.round_success()

    @node_from(from_name='起点判定')
    @operation_node(name='选择面具', node_max_retry_times=5)
    def choose_mask(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 面具行是纯定位区,点击留在本屏;选中验证靠已选子态的「确定」按钮出现
        # (未选子态只有不生效的「选择一张面具」,设计书)
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-欢愉假面', f'面具-{self.mask_slot}',
            until_find_all=[('差分宇宙-欢愉假面', '按钮-确定')],
            pre_delay=0.3, success_wait=1, retry_wait=1)

    @node_from(from_name='选择面具')
    @operation_node(name='确定面具', node_max_retry_times=5)
    def confirm_mask(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点确定后弹「获得面具」弹窗,盖在选择方程页上;弹窗锚 = 其底部的
        # 「点击空白处关闭」文字(建在差分宇宙-选择方程画面档)
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-欢愉假面', '按钮-确定',
            until_find_all=[('差分宇宙-选择方程', '文本-点击空白处关闭')],
            pre_delay=0.3, success_wait=3, retry_wait=1)

    @node_from(from_name='确定面具')
    @operation_node(name='关闭获得面具弹窗', node_max_retry_times=5)
    def close_mask_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 弹窗开着时选择方程页的标题也看得见,所以验证必须带上「关闭文字消失」
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-选择方程', '文本-点击空白处关闭',
            until_find_all=[('差分宇宙-选择方程', '标题-选择方程')],
            until_not_find_all=[('差分宇宙-选择方程', '文本-点击空白处关闭')],
            pre_delay=0.3, success_wait=1, retry_wait=1)
