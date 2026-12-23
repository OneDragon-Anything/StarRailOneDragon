"""「位面饰品快速提取」一轮提取的执行单元（体力计划饰品提取专用）。

流程与等待时长依据（游戏事实）：快速提取的全程是指南「生存索引 → 饰品提取」分类页
点「前往提取」开窗口、在窗口里点某世界行的「提取」、确认弹窗点「确认」、结果画面点
「关闭」回到窗口；一次提取花 1 个深度沉浸器，不进副本、不打战斗，不需要存档。
窗口里列的是指南「饰品提取」分类下的全部世界；把列表拖到底还没有要找的世界时一次都不提。
点「提取」到确认弹窗、点「确认」到结果画面的过渡时长未实机量过，等待取同类弹窗的
先例值并带超时兜底。
"""

import time
from collections.abc import Callable
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import (
    FindAreaResultEnum,
    find_and_click_area,
    find_area,
)
from one_dragon.utils import str_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.open_ornament_quick_extract import (
    OpenOrnamentQuickExtract,
)
from sr_od.interastral_peace_guide.power_resource_reader import parse_slashed_count
from sr_od.operations.sr_operation import SrOperation

SCREEN_WINDOW: str = '指南-生存索引-快速提取弹窗'
SCREEN_CONFIRM: str = '指南-生存索引-快速提取确认弹窗'
SCREEN_RESULT: str = '指南-生存索引-快速提取结果'
SCREEN_SETTLEMENT: str = '指南-生存索引-结算遗器设置弹窗'

#: 找世界行时每次往下拖的距离:不到一行(行距约 122 像素),上下两屏至少重叠两行
SCROLL_FIND_DISTANCE: int = 120
#: 找世界行时往下拖的次数上限:从顶到底常态 14 下、再拖 1 下确认到底,约合 2000 像素,
#: 比现在的列表(约 1420 像素)多出约 580,够新增 4 个世界;拖到底(拖动前后文字一样)也会提前停。
#: 找行节点的 timeout_seconds(60)必须兜得住上限全用完(每下一轮约 1.6 秒,20 下加读不出重试共约 44 秒)
SCROLL_FIND_LIMIT: int = 20
#: 开窗后把列表拖回顶:从中线往回拖的次数和每次手指行程的一半。
#: 每下往回约 250 像素,6 下到顶,8 下留出新版本加世界的余量,拖过头会回弹到顶部
BACK_TO_TOP_DRAG_TIMES: int = 8
BACK_TO_TOP_DRAG_HALF: int = 150
#: 找世界行时两条文字算同一行的上下中心最大差
ROW_MAX_OFFSET_Y: int = 30
#: 找世界行时世界名的模糊匹配阈值,和「认面板上的世界」的口径相同
WORLD_MATCH_CUTOFF: float = 0.5
#: 提取次数的文字前缀和弹窗正文的前缀、难度分界词
EXTRACT_TIMES_PREFIX: str = '提取次数'
ASK_PREFIX: str = '是否快速提取'
DIFF_KEYWORD: str = '难度'

#: 点「提取」后等确认弹窗出现的轮数;每轮等 1 秒。培养设置弹窗、快速刷取弹窗都是 1 秒左右出来
EXTRACT_WAIT_ROUNDS: int = 4
#: 点「确认」后等这么多轮还没出结果,判这一下没点到,重发「确认」
CONFIRM_RESEND_WAIT_ROUNDS: int = 10
#: 「确认」重发的次数上限
CONFIRM_RESEND_LIMIT: int = 3
#: 点「关闭」后等回到窗口的轮数;每轮等 1 秒
RESULT_CLOSE_WAIT_ROUNDS: int = 4

STATUS_OPENED: str = '已打开'
STATUS_ROW_FOUND: str = '已找到'
STATUS_ENOUGH: str = '够'
STATUS_POPUP_OPENED: str = '弹窗已打开'
STATUS_CAN_CONFIRM: str = '可以确认'
STATUS_RESULT_OUT: str = '已出结果'
STATUS_BACK_WINDOW: str = '回到弹窗'
STATUS_COUNT_MATCHED: str = '对得上'
STATUS_GO_CLOSE_UP: str = '去收尾'


def find_world_extract_point(ocr_items: list[OcrMatchResult], world: str) -> Point | None:
    """在世界列表的识别结果里找 world 那一行的「提取」，返回那条「提取」的中心。

    先在世界名里找 world（先全等，再按相似度 0.5 模糊找，阈值和「认面板上的世界」的
    resolve_ornament_by_world 相同），再取和它同一行（上下中心相差不到 30 像素）、
    在它右边的「提取」；名字或「提取」缺一个就返回 None。
    """
    world_item = _find_world_item(ocr_items, world)
    if world_item is None:
        return None
    for item in ocr_items:
        text = _clean_text(item)
        if '提取' not in text:
            continue
        if int(item.x) <= int(world_item.x):
            continue
        if abs(item.y + item.h / 2 - (world_item.y + world_item.h / 2)) > ROW_MAX_OFFSET_Y:
            continue
        return Point(int(item.x + item.w / 2), int(item.y + item.h / 2))
    return None


def _find_world_item(ocr_items: list[OcrMatchResult], world: str) -> OcrMatchResult | None:
    for item in ocr_items:
        if _clean_text(item) == world:
            return item
    texts = [_clean_text(item) for item in ocr_items]
    idx = str_utils.find_best_match_by_difflib(world, texts, cutoff=WORLD_MATCH_CUTOFF)
    if idx is None:
        return None
    return ocr_items[idx]


def _clean_text(item: OcrMatchResult) -> str:
    return ''.join(((item.data or '').strip()).split())


class QuickExtractOrnament(SrOperation):
    """用深度沉浸器在「位面饰品快速提取」里为一个世界提取位面饰品，不进副本、不打战斗。
    起点：任意可控画面（已经停在指南里时直接接着走）；终点：指南「生存索引 → 饰品提取」分类页，窗口已关。
    副作用：真实消耗深度沉浸器，一次提取花 1 个，不可退；不花开拓力和沉浸器，不需要存档。
    一轮只提一次，不碰次数滑条。窗口里列的是指南「饰品提取」分类下的全部世界；
    把列表拖到底还没有这个世界时一次都不提。
    成功时状态三种：「提取完成」提满了 max_times 次、深度沉浸器用到了不够再一次，
    或者数量读不出但已提过至少一次；
    「深度沉浸器不够」一次都没提，窗口里的数不到 1；「窗口里没有这个世界」一次都没提。
    返回数据是字典：times 提了几次；deep_left 最后一次读到的剩余数（没读到是 None）。
    失败的状态：「快速提取弹窗没打开：…」「世界列表读不出」「深度沉浸器数量读不出」「确认弹窗没打开」「确认弹窗读不出」
    「提取次数不是 1：N」「确认弹窗的世界不对：…」「确认三次都没生效」「等不到结果」「结果不明」「结果画面关不掉」
    「结算遗器设置弹窗开着」；节点抛异常或超时以后由收尾带出「某个节点执行出错」；另有框架自己给的「异常」「执行超时」。
    失败以前会先把开着的画面关掉（结算遗器设置弹窗除外，它开着时什么都不点）；关不掉时状态带着「关不掉」。
    非 MCP 传参单元，仅限代码内调用（on_extract_success 是运行时回调，不经 MCP 传）。

    :param world: 世界名，写指南数据「饰品提取」分类下的关卡名（例：戏剧中人）。
    :param max_times: 这次最多提几次，>=1；每出一个「获得物品」结果画面算一次。
    :param on_extract_success: 记账回调 (次数, 用的深度沉浸器数)，每出一个结果画面调一次，参数是 (1, 1)。
    """

    STATUS_FINISHED: ClassVar[str] = '提取完成'
    STATUS_DEEP_SHORT: ClassVar[str] = '深度沉浸器不够'
    STATUS_WORLD_NOT_LISTED: ClassVar[str] = '窗口里没有这个世界'

    def __init__(self, ctx: SrContext, world: str, max_times: int,
                 on_extract_success: Callable[[int, int], None] | None = None) -> None:
        if max_times < 1:
            raise ValueError(f'max_times 必须 >= 1，实际 {max_times}')
        SrOperation.__init__(self, ctx, op_name=f'{gt("饰品快速提取")} {gt(world, "game")}')

        self.world: str = world
        self.max_times: int = max_times
        self.on_extract_success: Callable[[int, int], None] | None = on_extract_success

        self.times: int = 0  # 已经提了几次;每出一个「获得物品」结果画面加 1
        self.deep_left: int | None = None  # 最后一次读到的剩余数;没读到是 None
        self._before_count: int | None = None  # 这一轮点「提取」以前读到的数量
        self._extract_point: Point | None = None  # 「找到世界那一行」记下的「提取」的中心
        self._scroll_count: int = 0  # 找世界行时往下拖了几次;执行期累加,到 SCROLL_FIND_LIMIT 为止
        self._last_words: frozenset[str] | None = None  # 上一次拖动前列表里的全部文字;拖后读到一样 = 到底
        self._extract_clicked: bool = False  # 「提取」只点一次，后面各轮只验证弹窗
        self._extract_wait_rounds: int = 0  # 点过「提取」以后等弹窗的轮数
        self._confirm_clicked: bool = False  # 「确认」这一轮点过没有
        self._confirm_wait_rounds: int = 0  # 点过「确认」以后等结果的轮数;到 CONFIRM_RESEND_WAIT_ROUNDS 判重发
        self._confirm_resend_times: int = 0  # 「确认」重发了几次;到 CONFIRM_RESEND_LIMIT 按失败收场
        self._reward_counted: bool = False  # 这一轮的结果画面记过账没有;防同一画面重复记账
        self._close_clicked: bool = False  # 「关闭」只点一次，后面各轮只验证回窗
        self._close_wait_rounds: int = 0  # 点过「关闭」以后等回窗的轮数
        self._exit: tuple[bool, str] | None = None  # 结局 (成败, 状态文字);收尾关窗按它返回
        self._error_node: str = ''  # 最后进入的节点名;节点抛异常或超时后收尾按它拼状态

    @operation_node(name='打开快速提取弹窗', is_start_node=True)
    def open_window(self) -> OperationRoundResult:
        self._error_node = '打开快速提取弹窗'
        op = OpenOrnamentQuickExtract(self.ctx)
        op_result = op.execute()
        if op_result.success:
            data = op_result.data if isinstance(op_result.data, dict) else {}
            self.deep_left = data.get('deep_qty')
            return self.round_success(status=STATUS_OPENED)
        return self._go_close_up(False, f'快速提取弹窗没打开：{op_result.status}')

    @node_from(from_name='打开快速提取弹窗', status=STATUS_OPENED)
    @operation_node(name='回到列表顶部')
    def back_to_top(self) -> OperationRoundResult:
        self._error_node = '回到列表顶部'
        list_area = self.ctx.screen_loader.get_area(SCREEN_WINDOW, '世界列表')
        if list_area is None:
            return self.round_success()
        x: int = list_area.rect.center.x
        middle_y: int = list_area.rect.center.y
        point_from = Point(x, middle_y - BACK_TO_TOP_DRAG_HALF)
        point_to = Point(x, middle_y + BACK_TO_TOP_DRAG_HALF)
        for _ in range(BACK_TO_TOP_DRAG_TIMES):
            self.ctx.controller.drag_to(point_to, point_from, duration=0.3)
            time.sleep(0.3)
        log.info('窗口列表拖回顶部 %d 下', BACK_TO_TOP_DRAG_TIMES)
        return self.round_success(wait=1)

    @node_from(from_name='回到列表顶部')
    @operation_node(name='找到世界那一行', timeout_seconds=60, node_max_retry_times=3)
    def find_world_row(self) -> OperationRoundResult:
        self._error_node = '找到世界那一行'
        screen = self.last_screenshot
        list_area = self.ctx.screen_loader.get_area(SCREEN_WINDOW, '世界列表')
        if list_area is None:
            return self._go_close_up(False, '世界列表读不出')
        items = self.ctx.ocr_service.get_ocr_result_list(screen, rect=list_area.rect, crop_first=True)
        point = find_world_extract_point(items, self.world)
        if point is not None:
            self._extract_point = point
            log.info('找到 %s', self.world)
            return self.round_success(status=STATUS_ROW_FOUND)
        # 判到底只比两个字以上的文字:名字右边的圆圈图标认成的单字不稳定,算进去会把「到底了」认成「还在走」
        words = frozenset(_clean_text(item) for item in items if len(_clean_text(item)) >= 2)
        if not words:
            log.info('世界列表没读出文字 重试 %s/%s', self.node_retry_times + 1, self.node_max_retry_times)
            if self.node_retry_times >= self.node_max_retry_times:
                return self._go_close_up(False, '世界列表读不出')
            return self.round_retry('世界列表读不出', wait=1)
        if self._scroll_count >= SCROLL_FIND_LIMIT or (
                self._last_words is not None and words == self._last_words):
            return self._go_close_up(True, self.STATUS_WORLD_NOT_LISTED)
        self._scroll_count += 1
        self._last_words = words
        log.info('找 %s 往下拖第 %d 下，这一屏有 %s',
                 self.world, self._scroll_count, ' '.join(sorted(words)))
        center = list_area.rect.center
        self.ctx.controller.drag_to(center + Point(0, -SCROLL_FIND_DISTANCE), center, duration=0.3)
        return self.round_wait(wait=1)

    @node_from(from_name='找到世界那一行', status=STATUS_ROW_FOUND)
    @node_from(from_name='核对数量', status=STATUS_COUNT_MATCHED)
    @operation_node(name='够不够再提一次', node_max_retry_times=3)
    def check_deep_enough(self) -> OperationRoundResult:
        self._error_node = '够不够再提一次'
        parsed = self._read_window_count()
        if parsed is None:
            log.info('窗口右上数量读不出 重试 %s/%s', self.node_retry_times + 1, self.node_max_retry_times)
            if self.node_retry_times >= self.node_max_retry_times:
                if self.times > 0:
                    log.info('深度沉浸器数量读不出，不再提')
                    return self._go_close_up(True, self.STATUS_FINISHED)
                return self._go_close_up(False, '深度沉浸器数量读不出')
            return self.round_retry('深度沉浸器数量读不出', wait=1)
        deep_qty, _ = parsed
        self._before_count = deep_qty
        self.deep_left = deep_qty
        if self.times >= self.max_times:
            return self._go_close_up(True, self.STATUS_FINISHED)
        if deep_qty < 1:
            if self.times > 0:
                return self._go_close_up(True, self.STATUS_FINISHED)
            return self._go_close_up(True, self.STATUS_DEEP_SHORT)
        self._extract_clicked = False
        self._extract_wait_rounds = 0
        return self.round_success(status=STATUS_ENOUGH)

    @node_from(from_name='够不够再提一次', status=STATUS_ENOUGH)
    @operation_node(name='点提取', timeout_seconds=30)
    def click_extract(self) -> OperationRoundResult:
        self._error_node = '点提取'
        screen = self.last_screenshot
        if self._confirm_popup_on(screen):
            return self.round_success(status=STATUS_POPUP_OPENED)
        if not self._extract_clicked:
            if self._extract_point is None:
                return self._go_close_up(False, '确认弹窗没打开')
            self._extract_clicked = True
            # 先 mouse_move 到「提取」、稍停再点:click 后紧接的鼠标移动会被游戏判拖拽
            self.ctx.controller.mouse_move(self._extract_point)
            time.sleep(0.1)
            self.ctx.controller.click(press_time=0.1)
            return self.round_wait(wait=1)
        self._extract_wait_rounds += 1
        if self._extract_wait_rounds >= EXTRACT_WAIT_ROUNDS:
            self.save_screenshot(prefix='点提取')
            return self._go_close_up(False, '确认弹窗没打开')
        return self.round_wait(wait=1)

    @node_from(from_name='点提取', status=STATUS_POPUP_OPENED)
    @operation_node(name='核对确认弹窗', node_max_retry_times=3)
    def check_confirm_popup(self) -> OperationRoundResult:
        self._error_node = '核对确认弹窗'
        screen = self.last_screenshot
        times, world_asked = self._read_confirm_popup(screen)
        if not self._confirm_popup_on(screen) or times is None or world_asked is None:
            log.info('确认弹窗读不出 重试 %s/%s', self.node_retry_times + 1, self.node_max_retry_times)
            if self.node_retry_times >= self.node_max_retry_times:
                return self._go_close_up(False, '确认弹窗读不出')
            return self.round_retry('确认弹窗读不出', wait=1)
        if times != 1:
            log.info('确认弹窗提取次数是 %d，不点确认', times)
            return self._go_close_up(False, f'提取次数不是 1：{times}')
        if world_asked != self.world:
            log.info('确认弹窗问的世界是「%s」，要提取的是「%s」', world_asked, self.world)
            return self._go_close_up(False, f'确认弹窗的世界不对：{world_asked}')
        self._confirm_clicked = False
        self._confirm_wait_rounds = 0
        self._confirm_resend_times = 0
        self._reward_counted = False
        return self.round_success(status=STATUS_CAN_CONFIRM)

    @node_from(from_name='核对确认弹窗', status=STATUS_CAN_CONFIRM)
    @operation_node(name='确认', timeout_seconds=30)
    def confirm_extract(self) -> OperationRoundResult:
        self._error_node = '确认'
        screen = self.last_screenshot
        if self._result_screen_on(screen):
            self._count_reward_once()
            self._close_clicked = False
            self._close_wait_rounds = 0
            return self.round_success(status=STATUS_RESULT_OUT)
        if self._confirm_popup_on(screen):
            if not self._confirm_clicked:
                self._confirm_clicked = True
                self._click_confirm(screen)
                return self.round_wait(wait=1)
            self._confirm_wait_rounds += 1
            if self._confirm_wait_rounds >= CONFIRM_RESEND_WAIT_ROUNDS:
                if self._confirm_resend_times < CONFIRM_RESEND_LIMIT:
                    self._confirm_resend_times += 1
                    self._confirm_wait_rounds = 0
                    log.info('确认后弹窗还在，重发第 %d 次', self._confirm_resend_times)
                    self._click_confirm(screen)
                    return self.round_wait(wait=1)
                self.save_screenshot(prefix='确认')
                return self._go_close_up(False, '确认三次都没生效')
            return self.round_wait(wait=1)
        return self.round_wait(wait=1)

    @node_from(from_name='确认', success=False)
    @operation_node(name='超时收尾')
    def timeout_settle(self) -> OperationRoundResult:
        self._error_node = '超时收尾'
        screen = self.last_screenshot
        if self._result_screen_on(screen):
            self._count_reward_once()
            self._close_clicked = False
            self._close_wait_rounds = 0
            return self.round_success(status=STATUS_RESULT_OUT)
        if self._confirm_popup_on(screen):
            return self._go_close_up(False, '等不到结果')
        return self._go_close_up(False, '结果不明')

    @node_from(from_name='确认', status=STATUS_RESULT_OUT)
    @node_from(from_name='超时收尾', status=STATUS_RESULT_OUT)
    @operation_node(name='关闭结果', timeout_seconds=15)
    def close_result(self) -> OperationRoundResult:
        self._error_node = '关闭结果'
        screen = self.last_screenshot
        if self._window_on(screen):
            return self.round_success(status=STATUS_BACK_WINDOW)
        if self._result_screen_on(screen):
            if not self._close_clicked:
                self._close_clicked = True
                self._click_close_result(screen)
                return self.round_wait(wait=1)
            self._close_wait_rounds += 1
            if self._close_wait_rounds >= RESULT_CLOSE_WAIT_ROUNDS:
                self.save_screenshot(prefix='关闭结果')
                return self._go_close_up(False, '结果画面关不掉')
            return self.round_wait(wait=1)
        return self.round_wait(wait=1)

    @node_from(from_name='关闭结果', status=STATUS_BACK_WINDOW)
    @operation_node(name='核对数量', node_max_retry_times=3)
    def check_count_after(self) -> OperationRoundResult:
        self._error_node = '核对数量'
        parsed = self._read_window_count()
        if parsed is None:
            log.info('提取后数量读不出 重试 %s/%s', self.node_retry_times + 1, self.node_max_retry_times)
            if self.node_retry_times >= self.node_max_retry_times:
                log.info('深度沉浸器数量读不出，不再提')
                return self._go_close_up(True, self.STATUS_FINISHED)
            return self.round_retry('数量读不出', wait=1)
        after_count, _ = parsed
        self.deep_left = after_count
        if self._before_count is not None and after_count == self._before_count - 1:
            log.info('提取后深度沉浸器 %d', after_count)
            return self.round_success(status=STATUS_COUNT_MATCHED)
        return self._go_close_up(False, f'消耗和预期不符：提取前 {self._before_count}，提取后 {after_count}')

    @node_from(from_name='打开快速提取弹窗', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='找到世界那一行', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='够不够再提一次', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='点提取', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='核对确认弹窗', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='确认', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='超时收尾', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='关闭结果', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='核对数量', status=STATUS_GO_CLOSE_UP)
    @node_from(from_name='打开快速提取弹窗', success=False)
    @node_from(from_name='找到世界那一行', success=False)
    @node_from(from_name='够不够再提一次', success=False)
    @node_from(from_name='点提取', success=False)
    @node_from(from_name='核对确认弹窗', success=False)
    @node_from(from_name='超时收尾', success=False)
    @node_from(from_name='关闭结果', success=False)
    @node_from(from_name='核对数量', success=False)
    @operation_node(name='收尾关窗')
    def close_up(self) -> OperationRoundResult:
        if self._exit is None:
            self._exit = (False, f'{self._error_node}执行出错')
        screen = self.screenshot()
        if self._settlement_popup_on(screen):
            log.info('「结算遗器设置」弹窗开着，什么都不点')
            return self.round_fail('结算遗器设置弹窗开着')
        stuck: str | None = None
        if self._result_screen_on(self.screenshot()):
            stuck = self._close_screen(SCREEN_RESULT, '按钮-关闭结果', self._result_screen_on)
        if stuck is None and self._confirm_popup_on(self.screenshot()):
            stuck = self._close_screen(SCREEN_CONFIRM, '按钮-取消', self._confirm_popup_on)
        if stuck is None and self._window_on(self.screenshot()):
            stuck = self._close_screen(SCREEN_WINDOW, '按钮-关闭快速提取弹窗', self._window_on)
        if stuck is not None:
            self.save_screenshot(prefix='收尾关窗')
            return self.round_fail(f'{stuck}关不掉')
        success, status = self._exit
        if success:
            return self.round_success(status=status,
                                      data={'times': self.times, 'deep_left': self.deep_left})
        return self.round_fail(status)

    def _read_window_count(self) -> tuple[int, int | None] | None:
        """读窗口右上的「N/M」；读不出返回 None。"""
        area = self.ctx.screen_loader.get_area(SCREEN_WINDOW, '右上-深度沉浸器数量')
        if area is None:
            return None
        items = self.ctx.ocr_service.get_ocr_result_list(self.last_screenshot,
                                                         rect=area.rect, crop_first=True)
        return parse_slashed_count(items)

    def _read_confirm_popup(self, screen: MatLike) -> tuple[int | None, str | None]:
        """读确认弹窗:(提取次数, 弹窗问的世界名)。读不出的项是 None。

        次数取「提取次数」后面跟着的纯数字,带杂字按读不出;世界名取「是否快速提取」之后、
        「难度」之前的文字,要和要提取的世界一字不差才算对上。
        """
        times: int | None = None
        times_area = self.ctx.screen_loader.get_area(SCREEN_CONFIRM, '文本-提取次数')
        if times_area is not None:
            items = self.ctx.ocr_service.get_ocr_result_list(screen, rect=times_area.rect, crop_first=True)
            for item in items:
                text = _clean_text(item)
                if not text.startswith(EXTRACT_TIMES_PREFIX):
                    continue
                tail = text[len(EXTRACT_TIMES_PREFIX):]
                if tail.isdigit():
                    times = int(tail)
                    break
        world_asked: str | None = None
        ask_area = self.ctx.screen_loader.get_area(SCREEN_CONFIRM, '文本-是否快速提取')
        if ask_area is not None:
            items = self.ctx.ocr_service.get_ocr_result_list(screen, rect=ask_area.rect, crop_first=True)
            for item in items:
                text = _clean_text(item)
                if not text.startswith(ASK_PREFIX):
                    continue
                body = text[len(ASK_PREFIX):]
                idx = body.find(DIFF_KEYWORD)
                if idx < 0:
                    continue
                asked = body[:idx]
                if asked:
                    world_asked = asked
                    break
        return times, world_asked

    def _result_screen_on(self, screen: MatLike) -> bool:
        """结果画面在:「标题-获得物品」和「按钮-关闭结果」都找到。"""
        for area_name in ('标题-获得物品', '按钮-关闭结果'):
            if find_area(ctx=self.ctx, screen=screen,
                         screen_name=SCREEN_RESULT, area_name=area_name) != FindAreaResultEnum.TRUE:
                return False
        return True

    def _confirm_popup_on(self, screen: MatLike) -> bool:
        """确认弹窗在:「标题-位面饰品快速提取」和「文本-提取次数」都找到。"""
        for area_name in ('标题-位面饰品快速提取', '文本-提取次数'):
            if find_area(ctx=self.ctx, screen=screen,
                         screen_name=SCREEN_CONFIRM, area_name=area_name) != FindAreaResultEnum.TRUE:
                return False
        return True

    def _window_on(self, screen: MatLike) -> bool:
        """快速提取窗口在:窗口标题找到。"""
        return find_area(ctx=self.ctx, screen=screen,
                         screen_name=SCREEN_WINDOW,
                         area_name='标题-位面饰品快速提取') == FindAreaResultEnum.TRUE

    def _settlement_popup_on(self, screen: MatLike) -> bool:
        return find_area(ctx=self.ctx, screen=screen,
                         screen_name=SCREEN_SETTLEMENT,
                         area_name='标题-结算遗器设置') == FindAreaResultEnum.TRUE

    def _count_reward_once(self) -> None:
        if self._reward_counted:
            return
        self._reward_counted = True
        self.times += 1
        if self.on_extract_success is not None:
            self.on_extract_success(1, 1)
        log.info('快速提取出结果 第 %d 次', self.times)

    def _click_confirm(self, screen: MatLike) -> None:
        find_and_click_area(ctx=self.ctx, screen=screen,
                            screen_name=SCREEN_CONFIRM, area_name='按钮-确认')

    def _click_close_result(self, screen: MatLike) -> None:
        find_and_click_area(ctx=self.ctx, screen=screen,
                            screen_name=SCREEN_RESULT, area_name='按钮-关闭结果')

    def _close_screen(self, screen_name: str, cancel_area: str,
                      is_on: Callable[[MatLike], bool]) -> str | None:
        """照 close_popup 的做法关一个画面:最多点 3 次，没关掉返回画面名。"""
        for _ in range(3):
            screen = self.screenshot()
            if not is_on(screen):
                return None
            find_and_click_area(ctx=self.ctx, screen=screen,
                                screen_name=screen_name, area_name=cancel_area)
            time.sleep(0.5)
        screen = self.screenshot()
        return screen_name if is_on(screen) else None

    def _go_close_up(self, success: bool, status: str) -> OperationRoundResult:
        """写出结局，带「去收尾」成功返回，把画面收尾交给收尾关窗。"""
        self._exit = (success, status)
        return self.round_success(status=STATUS_GO_CLOSE_UP)
