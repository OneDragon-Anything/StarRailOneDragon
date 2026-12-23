import time
from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.cultivation_target_reader import (
    CultivationTargetBand,
    CultivationTargetPage,
    CultivationTargetRow,
    CultivationTargetRowsRead,
    CultivationTargetState,
    read_cultivation_target_page,
    read_cultivation_target_rows,
    select_cultivation_target_row,
)
from sr_od.interastral_peace_guide.guide_def import GuideMission
from sr_od.operations.sr_operation import SrOperation
from sr_od.screen_state import common_screen_state

SCROLL_DRAG_DISTANCE: int = 270
"""续读拖距:可视区高 596 像素,拖 270 以后上下两屏还重叠 326 像素,约两行多一点,够认出接着读的位置"""

SCROLL_READ_LIMIT: int = 3
"""续读次数上限:每屏约三行,三屏够放下九行;超过按「没有读到」收场,防拖拽不动时空转"""

BACK_TO_TOP_DRAG_TIMES: int = 4
"""回顶拖拽次数:每次在「副本列表」上下沿各留 40 像素,行程约一个可视区的八成,四次超过这个页面最长的滚动范围;拖过头只是回弹"""

BACK_TO_TOP_DRAG_INSET: int = 40
"""回顶拖拽起止点离「副本列表」区域上下沿的距离"""

STATUS_SCROLL_NEXT: str = '还要往下读'
STATUS_ROW_SELECTED: str = '已选中'
STATUS_RE_READ: str = '原地重读'

UNREADABLE_REASON: str = '培养目标页没读出来'
NO_TARGET_REASON: str = '游戏里没有设置培养目标'
SCROLL_END_REASON: str = '下面的行没有读到'


class GuideEnterCultivationTargetRow(SrOperation):
    """进入培养目标页里为入口型条目选中的那一行对应的副本。
    非 MCP 传参单元,仅限代码内调用(mission 是指南数据的领域对象)。
    起点:指南-生存索引(左列「培养目标」已选中);终点:传送加载画面,或停在指南-生存索引(没有可刷的行)。
    选行规则:只在 mission.target_bands 这几段里,看会进到 mission.target_cate 这个类型副本的行,从上往下选第一个刷得起的行。
    返回数据是一句原因:没有可刷的行时说明是哪一种(没设目标、页面没读出来、要找的段在页面上没有行、开拓力不够刷、材料行的缺口数字读不出、下面的行没有读到)。

    :param mission: 轮到的入口型条目;看哪几段、找哪个类型从它的入口字段读
    :param max_power: 这次最多花多少开拓力,用来筛掉开拓力不够刷一次的行;0 表示不筛
    :param ornament_qty: 现在的沉浸器数量,位面饰品推荐段够一个就刷得起
    :param deep_qty: 现在的深度沉浸器数量,位面饰品推荐段有一个也算刷得起
    :param after_y: 从哪一行往下接着看(「进入」的纵坐标,1920×1080 画面坐标);-1 表示从头看、从页面顶部读起
    :param band_above: 当前这一屏上面那一截是哪个段;页面在顶部时是材料
    """

    STATUS_ENTERED: ClassVar[str] = '已进入行'
    STATUS_IDLE: ClassVar[str] = '培养目标页无可刷内容'

    def __init__(self, ctx: SrContext, mission: GuideMission,
                 max_power: int = 0, ornament_qty: int = 0, deep_qty: int = 0,
                 after_y: int = -1,
                 band_above: CultivationTargetBand = CultivationTargetBand.MATERIAL):
        if not mission.target_entry:
            raise ValueError(f'mission 必须是入口型条目(target_entry 为真),实际 {mission.unique_id}')
        if not mission.target_bands:
            raise ValueError(f'mission 的 target_bands 为空: {mission.unique_id}')

        SrOperation.__init__(self, ctx, op_name=f'{gt("指南培养目标选行")} {gt(mission.display_name, "game")}')

        self.mission: GuideMission = mission
        self.max_power: int = max_power
        self.ornament_qty: int = ornament_qty
        self.deep_qty: int = deep_qty
        self.after_y: int = after_y
        # 传给读取函数的「上面那一截是哪个段」;往下拖一屏以后更新成上一屏的 band_at_bottom
        self.band_above: CultivationTargetBand = band_above
        self.selected_row: CultivationTargetRow | None = None  # 选中的那一行;以 STATUS_IDLE 结束时是 None
        # 最后读到的那一屏最底下处在哪个段;给刷本操作单元换行再进时传回
        self.band_at_bottom: CultivationTargetBand = band_above
        # 从头读时各屏里属于本条目要看的段的全部行,按读到的先后;换行再进时不累计;条数给刷本操作单元当换行次数上限
        self.candidate_rows: list[CultivationTargetRow] = []
        self.words: frozenset[str] = frozenset()  # 最后读到的那一屏右栏的全部文字
        # 往下拖之前那一屏的右栏文字;没拖过是 None;拖以后读到的和它一样说明拖不动了
        self._last_words: frozenset[str] | None = None
        self._scroll_count: int = 0  # 已经向下拖动列表几次读后面的行;执行期累加,到续读次数上限为止
        self._page_read: bool = False  # 页面顶部那次整页读取(read_page)做过没有;之后各轮都读当前屏
        self._enter_clicked: bool = False  # 「进入」只点一次,后面各轮只验证

    @operation_node(name='等待画面加载', is_start_node=True, node_max_retry_times=5)
    def wait_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot

        if common_screen_state.in_secondary_ui(self.ctx, screen, '生存索引'):
            if self.after_y == -1:
                return self.round_success()
            else:
                return self.round_success(status=STATUS_RE_READ)
        else:
            return self.round_retry('未在画面 生存索引', wait=1)

    @node_from(from_name='等待画面加载')
    @operation_node(name='回到页顶')
    def back_to_top(self) -> OperationRoundResult:
        result = self.round_by_click_area('指南-生存索引', '条目-培养目标',
                                          pre_delay=0.3, success_wait=1, retry_wait=1)
        if not result.is_success:
            return result
        # 分类已选中时再点条目,页面不会回到顶部,回顶靠把列表拖回开头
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
    @node_from(from_name='等待画面加载', status=STATUS_RE_READ)
    @node_from(from_name='下滚续读')
    @operation_node(name='读取并选行', node_max_retry_times=5)
    def read_and_select(self) -> OperationRoundResult:
        screen = self.last_screenshot

        if not self._page_read and self.after_y == -1:
            page: CultivationTargetPage = read_cultivation_target_page(self.ctx, screen)
            if page.state == CultivationTargetState.UNREADABLE:
                log.info('培养目标页没读出来 重试 %s/%s', self.node_retry_times + 1, self.node_max_retry_times)
                if self.node_retry_times >= self.node_max_retry_times:
                    return self.round_success(status=self.STATUS_IDLE, data=UNREADABLE_REASON)
                return self.round_retry(wait=1)
            self._page_read = True
            if page.state == CultivationTargetState.NO_TARGET:
                return self.round_success(status=self.STATUS_IDLE, data=NO_TARGET_REASON)
            read: CultivationTargetRowsRead = CultivationTargetRowsRead(
                rows=page.rows,
                band_at_bottom=page.band_at_bottom,
                bands_seen=page.bands_seen,
                words=page.words,
            )
        else:
            read = read_cultivation_target_rows(self.ctx, screen, band_above=self.band_above)
            change_btn_area = self.ctx.screen_loader.get_area('指南-生存索引', '按钮-更换培养目标')
            change_btn_found = self.round_by_find_area(screen, '指南-生存索引', change_btn_area.area_name,
                                                       retry_wait=0)
            if not change_btn_found.is_success and not read.words:
                log.info('培养目标页没读出来 重试 %s/%s', self.node_retry_times + 1, self.node_max_retry_times)
                if self.node_retry_times >= self.node_max_retry_times:
                    return self.round_success(status=self.STATUS_IDLE, data=UNREADABLE_REASON)
                return self.round_retry(wait=1)

        self.band_at_bottom = read.band_at_bottom
        self.words = read.words
        if self.after_y == -1:
            target_bands = self.mission.target_bands
            self.candidate_rows.extend([row for row in read.rows if row.band in target_bands])

        row, reason = select_cultivation_target_row(
            read.rows, self.mission, self.max_power, self.ornament_qty, self.deep_qty,
            self.after_y)
        if row is not None:
            self.selected_row = row
            band_rows: list[CultivationTargetRow] = [r for r in read.rows if r.band == row.band]
            row_idx: int = band_rows.index(row) + 1
            log.info('选中 %s 段第 %s 行 缺口 %s 单次开拓力 %s 进入 %s',
                     row.band.value, row_idx, row.gap, row.unit_power, row.enter_point)
            return self.round_success(status=STATUS_ROW_SELECTED)
        if self.after_y != -1:
            return self.round_success(status=self.STATUS_IDLE, data=reason)
        if read.band_ended(max(self.mission.target_bands)):
            return self.round_success(status=self.STATUS_IDLE, data=reason)
        if self._last_words is not None and self.words == self._last_words:
            return self.round_success(status=self.STATUS_IDLE, data=reason)
        if self._scroll_count < SCROLL_READ_LIMIT:
            self.band_above = read.band_at_bottom
            self._last_words = read.words
            return self.round_success(status=STATUS_SCROLL_NEXT)
        return self.round_success(status=self.STATUS_IDLE, data=SCROLL_END_REASON)

    @node_from(from_name='读取并选行', status=STATUS_SCROLL_NEXT)
    @operation_node(name='下滚续读')
    def scroll_next(self) -> OperationRoundResult:
        list_area = self.ctx.screen_loader.get_area('星际和平指南', '副本列表')
        point_from = list_area.rect.center
        point_to = point_from + Point(0, -SCROLL_DRAG_DISTANCE)
        self.ctx.controller.drag_to(point_to, point_from)

        self._scroll_count += 1
        return self.round_success(wait=1)

    @node_from(from_name='读取并选行', status=STATUS_ROW_SELECTED)
    @operation_node(name='进入', node_max_retry_times=20)
    def enter_row(self) -> OperationRoundResult:
        screen = self.last_screenshot

        if not self._enter_clicked:
            self._enter_clicked = True
            # 先 mouse_move 到「进入」、稍停再点:click 后紧接的鼠标移动会被游戏判拖拽,传送不触发
            self.ctx.controller.mouse_move(self.selected_row.enter_point)
            time.sleep(0.1)
            self.ctx.controller.click(press_time=0.1)

        guide_screen_info = self.ctx.screen_loader.get_screen('星际和平指南')
        if guide_screen_info is not None:
            for area in guide_screen_info.area_list:
                if not area.area_name.startswith('等待加载-'):
                    continue
                result = self.round_by_find_area(screen, '星际和平指南', area.area_name, retry_wait=0.1)
                if result.is_success:
                    return self.round_success(status=self.STATUS_ENTERED)

        if self.node_retry_times >= self.node_max_retry_times:
            self.save_screenshot(prefix='进入')
        return self.round_retry(wait=1)
