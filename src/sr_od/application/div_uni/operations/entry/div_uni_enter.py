from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guid_choose_tab import GuideChooseTab
from sr_od.interastral_peace_guide.guide_choose_category import GuideChooseCategory
from sr_od.interastral_peace_guide.open_guide import GuideOpen
from sr_od.operations.sr_operation import SrOperation


class DivUniEnter(SrOperation):
    """打开星际和平指南,选「旷宇纷争 → 差分宇宙」并点「前往参与」,进入差分宇宙入口。
    起点:大世界-普通;终点:差分宇宙(入口)。
    已经在差分宇宙入口时直接成功:不做任何点击,指南子 op 不跑。
    在差分宇宙对局内调用时失败(status=当前在差分宇宙对局内，要先暂离):
    不点任何东西、不改变对局进度,要先跑暂离回大世界再调本 op。
    副作用:角色被传送到差分宇宙入口旁(飞翔时针号),不在原位置。
    """

    STATUS_AT_ENTRY: ClassVar[str] = '已在差分宇宙入口'
    STATUS_REACHED_ENTRY: ClassVar[str] = '已到差分宇宙入口'

    GUIDE_TAB_NAME: ClassVar[str] = '旷宇纷争'
    GUIDE_CATEGORY_NAME: ClassVar[str] = '差分宇宙'

    #: 前往参与节点连等封顶(轮):传送后入口页加载留余量
    MAX_GO_PARTICIPATE_WAITS: ClassVar[int] = 10

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='进入差分宇宙')
        self._go_participate_waits: int = 0  # 前往参与节点的连等轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 对局探索画面上「大世界-普通」的标志也在(同帧双画面都精准命中),
        # 先排除在对局里,否则画面判定误认大世界、从对局内开始开指南一路走错
        if self.round_by_find_area(screen, '差分宇宙-探索', '楼层类型').is_success:
            return self.round_fail(status='当前在差分宇宙对局内，要先暂离')
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙', '大世界-普通'])
        if screen_name == '差分宇宙':
            return self.round_success(status=DivUniEnter.STATUS_AT_ENTRY)
        if screen_name == '大世界-普通':
            return self.round_success(status='大世界-普通')
        return self.round_fail(status='起点不对,需先回大世界再进差分宇宙')

    @node_from(from_name='起点判定', status='大世界-普通')
    @operation_node(name='打开指南')
    def open_guide(self) -> OperationRoundResult:
        op = GuideOpen(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开指南')
    @operation_node(name='选择旷宇纷争页签')
    def choose_tab(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(DivUniEnter.GUIDE_TAB_NAME)
        if tab is None:
            return self.round_fail(status='指南数据无「旷宇纷争」页签')
        op = GuideChooseTab(self.ctx, tab)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择旷宇纷争页签')
    @operation_node(name='选择差分宇宙分类')
    def choose_category(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(DivUniEnter.GUIDE_TAB_NAME)
        category = self.ctx.guide_data.best_match_category_by_name(
            DivUniEnter.GUIDE_CATEGORY_NAME, tab)
        if category is None:
            return self.round_fail(status='指南数据无「差分宇宙」分类')
        op = GuideChooseCategory(self.ctx, category)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择差分宇宙分类')
    @operation_node(name='前往参与', node_max_retry_times=15)
    def go_participate(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 传送后要等入口页加载;加载期「前往参与」会消失,点击失败靠节点重试预算兜
        # (15 次 × 2s)。连等封顶:锚(入口标题)一直等不到时,until 等待不计重试预算
        self._go_participate_waits += 1
        if self._go_participate_waits > DivUniEnter.MAX_GO_PARTICIPATE_WAITS:
            return self.round_fail(
                status=f'点前往参与后入口页未出现,连续等待 {self._go_participate_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '指南-旷宇纷争', '按钮-前往参与',
            until_find_all=[('差分宇宙', '标题-差分宇宙')],
            pre_delay=0.5, success_wait=3, retry_wait=2)
        if result.is_success:
            self._go_participate_waits = 0
            # until 的成功等待已在点击函数里睡过(success_wait=3),换状态不再补等
            return self.round_success(status=DivUniEnter.STATUS_REACHED_ENTRY)
        return result
