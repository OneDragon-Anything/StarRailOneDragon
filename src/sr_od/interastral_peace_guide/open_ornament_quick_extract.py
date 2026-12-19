import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import FindAreaResultEnum, find_area
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guid_choose_tab import GuideChooseTab
from sr_od.interastral_peace_guide.guide_choose_category import GuideChooseCategory
from sr_od.interastral_peace_guide.guide_enter_cultivation_target_row import (
    BACK_TO_TOP_DRAG_INSET,
    BACK_TO_TOP_DRAG_TIMES,
)
from sr_od.interastral_peace_guide.open_guide import GuideOpen
from sr_od.interastral_peace_guide.power_resource_reader import parse_slashed_count
from sr_od.operations.sr_operation import SrOperation

#: 点「前往提取」后等窗口标题出现的轮数上限；每轮等 1 秒。
#: 培养设置弹窗、快速刷取弹窗都是 1 秒左右出来(实机先例),超出按没打开收场
POPUP_WAIT_ROUNDS: int = 4


class OpenOrnamentQuickExtract(SrOperation):
    """打开星际和平指南里的「位面饰品快速提取」窗口，读出深度沉浸器还剩几个。
    起点：任意可控画面（已经停在指南里时直接接着走）；终点：「位面饰品快速提取」窗口开着。
    副作用：零——只开窗口、读数，从不点任何「提取」。
    成功时返回数据 data 是字典：deep_qty 深度沉浸器还剩几个；deep_limit 持有上限（读不到是 None）。
    失败的状态：「没停到饰品提取分类」「快速提取弹窗没打开」「深度沉浸器数量读不出」，
    另有框架自己给的「异常」「执行超时」；失败时不保证画面在哪，由调用方处置。
    """

    def __init__(self, ctx: SrContext) -> None:
        SrOperation.__init__(self, ctx, op_name=gt('指南饰品快速提取开窗'))
        self._goto_clicked: bool = False  # 「前往提取」只点一次，后面各轮只验证窗口标题
        self._wait_rounds: int = 0  # 点过以后等窗口出现的轮数；到 POPUP_WAIT_ROUNDS 按失败收场

    @operation_node(name='打开指南', is_start_node=True)
    def open_guide(self) -> OperationRoundResult:
        op = GuideOpen(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开指南')
    @operation_node(name='选择生存索引')
    def choose_tab(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        op = GuideChooseTab(self.ctx, tab)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择生存索引')
    @operation_node(name='选择饰品提取分类', node_max_retry_times=3)
    def choose_ornament_category(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        category = self.ctx.guide_data.best_match_category_by_name(gt('饰品提取', 'game'), tab)
        op = GuideChooseCategory(self.ctx, category)
        op_result = op.execute()
        if op_result.success:
            # 子单元执行完画面已切到饰品提取页,last_screenshot 还是选分类前的旧图,先刷新再找横幅
            found = self.round_by_find_area(self.screenshot(), '指南-生存索引',
                                            '文本-持有深度沉浸器', retry_wait=0)
            if found.is_success:
                return self.round_success()
        # 横幅只在右栏最上面看得到，先回顶；重跑时再选一次分类、再找
        self._drag_right_column_to_top()
        return self.round_retry('生存索引没有停到饰品提取分类', wait=1)

    @node_from(from_name='选择饰品提取分类')
    @operation_node(name='打开快速提取弹窗', timeout_seconds=30)
    def open_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        found = find_area(ctx=self.ctx, screen=screen,
                          screen_name='指南-生存索引-快速提取弹窗',
                          area_name='标题-位面饰品快速提取')
        if found == FindAreaResultEnum.TRUE:
            return self.round_success(status='已打开')
        if not self._goto_clicked:
            self.round_by_click_area('指南-生存索引', '按钮-前往提取',
                                     pre_delay=0.3, success_wait=1, retry_wait=1)
            self._goto_clicked = True
        # 等待轮数由 _wait_rounds 自控:round_wait 不进重试计数,轮数到上限直接按失败收场
        self._wait_rounds += 1
        if self._wait_rounds >= POPUP_WAIT_ROUNDS:
            self.save_screenshot(prefix='打开快速提取弹窗')
            return self.round_fail('快速提取弹窗没打开')
        return self.round_wait(wait=1)

    @node_from(from_name='打开快速提取弹窗')
    @operation_node(name='读深度沉浸器数量', node_max_retry_times=3)
    def read_deep_count(self) -> OperationRoundResult:
        area = self.ctx.screen_loader.get_area('指南-生存索引-快速提取弹窗', '右上-深度沉浸器数量')
        if area is None:
            return self.round_fail('深度沉浸器数量读不出')
        items = self.ctx.ocr_service.get_ocr_result_list(self.last_screenshot,
                                                         rect=area.rect, crop_first=True)
        parsed = parse_slashed_count(items)
        if parsed is None:
            return self.round_retry('深度沉浸器数量读不出', wait=1)
        deep_qty, deep_limit = parsed
        log.info('窗口右上深度沉浸器 %s/%s', deep_qty, deep_limit)
        return self.round_success(data={'deep_qty': deep_qty, 'deep_limit': deep_limit})

    def _drag_right_column_to_top(self) -> None:
        """把指南右栏的列表拖回页顶：横幅只在右栏最上面看得到。"""
        list_area = self.ctx.screen_loader.get_area('星际和平指南', '副本列表')
        if list_area is None:
            return
        x: int = list_area.rect.center.x
        point_from = Point(x, list_area.rect.y1 + BACK_TO_TOP_DRAG_INSET)
        point_to = Point(x, list_area.rect.y2 - BACK_TO_TOP_DRAG_INSET)
        for _ in range(BACK_TO_TOP_DRAG_TIMES):
            self.ctx.controller.drag_to(point_to, point_from, duration=0.3)
            time.sleep(0.3)
