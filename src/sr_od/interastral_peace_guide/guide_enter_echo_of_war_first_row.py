import time
from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guid_choose_tab import GuideChooseTab
from sr_od.interastral_peace_guide.guide_choose_category import GuideChooseCategory
from sr_od.interastral_peace_guide.guide_early_unlock_prompt import (
    handle_early_unlock_prompt,
)
from sr_od.interastral_peace_guide.guide_enter_cultivation_target_row import (
    BACK_TO_TOP_DRAG_INSET,
    BACK_TO_TOP_DRAG_TIMES,
)
from sr_od.interastral_peace_guide.open_guide import GuideOpen
from sr_od.operations.sr_operation import SrOperation


class GuideEnterEchoOfWarFirstRow(SrOperation):
    """走到星际和平指南「生存索引」的「历战余响」分类页页顶，点第一行的「进入」，进到这一行那个周本的挑战面板。
    第一行是哪个周本由游戏排(设了培养目标时，目标需要的周本排第一)，本操作单元不认首领、不挑行。
    起点:任意可控画面(指南没开就先打开);终点:挑战副本-历战余响(周本的挑战面板)。
    副作用:无——只导航、拖动列表、点「进入」;遇到提前解锁的提示框会点「确认」关闭(不点「取消」,不勾「不再弹出」);不点「挑战」,不消耗开拓力和本周奖励次数。

    :param ctx: 上下文。没有业务参数,构造函数只有 ctx。
    """

    STATUS_ENTERED: ClassVar[str] = '已进入首行'

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name=gt('指南历战余响进首行'))
        self.early_unlock_prompt_confirmed: bool = False

    @operation_node(name='打开指南', is_start_node=True)
    def open_guide(self) -> OperationRoundResult:
        op = GuideOpen(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开指南')
    @operation_node(name='选择TAB')
    def choose_tab(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        op = GuideChooseTab(self.ctx, tab)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择TAB')
    @operation_node(name='选择分类')
    def choose_category(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        category = self.ctx.guide_data.best_match_category_by_name(gt('历战余响', 'game'), tab)
        op = GuideChooseCategory(self.ctx, category)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择分类')
    @operation_node(name='回到页顶')
    def back_to_top(self) -> OperationRoundResult:
        # 列表有惯性,最后一次拖完多等一秒再进下一节点
        list_area = self.ctx.screen_loader.get_area('星际和平指南', '副本列表')
        x: int = list_area.rect.center.x
        point_from = Point(x, list_area.rect.y1 + BACK_TO_TOP_DRAG_INSET)
        point_to = Point(x, list_area.rect.y2 - BACK_TO_TOP_DRAG_INSET)
        for _ in range(BACK_TO_TOP_DRAG_TIMES):
            self.ctx.controller.drag_to(point_to, point_from, duration=0.3)
            time.sleep(0.3)
        return self.round_success(wait=1)

    @node_from(from_name='回到页顶')
    @operation_node(name='点击首行进入', node_max_retry_times=5)
    def click_first_row_enter(self) -> OperationRoundResult:
        screen = self.last_screenshot

        # 下滚以后同一个框里可能是别的行的「进入」,认不到横幅就不点
        top_result = self.round_by_find_area(screen, '指南-生存索引', '文本-本周可领取奖励次数', retry_wait=0)
        if not top_result.is_success:
            return self.round_retry('右栏不在页顶', wait=1)

        return self.round_by_find_and_click_area(screen, '指南-生存索引', '首领首行-进入',
                                                 pre_delay=0.1, success_wait=1, retry_wait=0.5)

    @node_from(from_name='点击首行进入')
    @operation_node(name='等待面板出现', node_max_retry_times=20)
    def wait_panel(self) -> OperationRoundResult:
        screen = self.last_screenshot

        prompt_result = handle_early_unlock_prompt(self, screen)
        if prompt_result is not None:
            return prompt_result

        screen_name: str = self.check_and_update_current_screen(screen, screen_name_list=['挑战副本-历战余响'])
        if screen_name == '挑战副本-历战余响':
            return self.round_success(status=self.STATUS_ENTERED, wait=1)

        if self.node_retry_times >= self.node_max_retry_times:
            self.save_screenshot(prefix='等待面板出现')
            return self.round_fail('点了首行进入没落到挑战画面')
        return self.round_retry('等周本面板出现', wait=1)
