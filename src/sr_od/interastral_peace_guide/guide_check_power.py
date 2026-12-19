
import time
from dataclasses import dataclass

import cv2
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_area import ScreenArea
from one_dragon.base.screen.screen_utils import FindAreaResultEnum, find_area
from one_dragon.utils import cv2_utils, str_utils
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
from sr_od.interastral_peace_guide.power_resource_reader import (
    parse_deep_immersifier_count,
    read_resource_bar,
)
from sr_od.operations.sr_operation import SrOperation

#: 开拓力文字左边缘的分界：小于它用三胶囊排布的加号，不小于用两胶囊的（实机 1478–1502 / 1647–1675）
POWER_X_SPLIT: int = 1600
#: 「打开补充弹窗」数识别轮次的封顶
DIALOG_WAIT_ROUNDS: int = 4
#: 同一张卡的两份图标模板（选中、没选中）命中位置的去重距离
CARD_ICON_DEDUP_X: int = 60
#: 卡的图标中心到它正下方数字中心的最远横向距离；相邻两卡图标中心相距约 122–135 像素（实机）
CARD_NUMBER_MAX_OFFSET_X: int = 60
#: 图标下没找到数时，把它正下方这一小段数量带（图标中心左右各这么宽）放大后再认一遍；
#: 单独一个「1」原尺寸认不出（实机：燃料剩 1 个）
CARD_NUMBER_TIGHT_HALF_WIDTH: int = 40
CARD_NUMBER_ENLARGE: float = 3.0


@dataclass
class GuidePowerResult:

    power: int  # 开拓力
    qty: int  # 沉浸器数量
    reserve_power: int = 0  # 后备开拓力
    fuel_count: int = 0  # 燃料数量
    deep_qty: int = 0  # 深度沉浸器数量;没让读、读不到都是 0


class GuideCheckPower(SrOperation):
    """打开星际和平指南的「生存索引」页，读当前的开拓力和沉浸器数量；可选再读后备开拓力、燃料、深度沉浸器。
    起点:任意可控画面;终点:指南的「生存索引」页(指南开着)。
    副作用:read_supplement 为真时会点一次开拓力右边的加号打开「开拓力补充」窗口，读完点取消，不消耗任何东西;
    read_deep_immersifier 为真时会先把「生存索引」选到「饰品提取」分类再读数,不消耗任何东西。
    成功时返回数据 data 有五个字段:power 开拓力;qty 沉浸器数量(顶栏是两格排布时游戏不显示沉浸器，按 0);
    reserve_power 后备开拓力(没让读、读不到都是 0);fuel_count 燃料(没让读、窗口打不开、读不到都是 0);
    deep_qty 深度沉浸器数量(指南「饰品提取」分类页右上横幅上的数;没让读、选不到分类、横幅不在画面上、数字读不出都是 0)。
    读不到后备、燃料、深度沉浸器都不算失败，按 0 算并写日志;
    打不开指南、选不到「生存索引」页、读不到开拓力、补充窗口关不掉时失败。

    :param read_supplement: 要不要顺便读后备开拓力和燃料(打开「开拓力补充」窗口读)
    :param read_deep_immersifier: 要不要顺便读深度沉浸器(先把「生存索引」选到「饰品提取」分类,读横幅上的数)
    """

    def __init__(self, ctx: SrContext, read_supplement: bool = False,
                 read_deep_immersifier: bool = False):
        SrOperation.__init__(self, ctx, op_name=gt('指南检查体力'))
        self.read_supplement: bool = read_supplement
        self.read_deep_immersifier: bool = read_deep_immersifier
        self._init_read_state()

    def _init_read_state(self) -> None:
        """一次执行里的读数中间态。"""
        self.power: int | None = None
        self.qty: int | None = None
        self.reserve_power: int | None = None
        self.fuel_count: int | None = None
        self.deep_qty: int = 0
        self.reserve_unread: bool = False
        self.fuel_unread: bool = False
        self.dialog_open_failed: bool = False
        self.plus_clicked: bool = False
        self.dialog_wait_rounds: int = 0

    def handle_init(self) -> None:
        self._init_read_state()

    @operation_node(name='打开指南', is_start_node=True)
    def open_guide(self) -> OperationRoundResult:
        op = GuideOpen(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开指南')
    @operation_node(name='选择生存索引')
    def choose_guide_tab(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        op = GuideChooseTab(self.ctx, tab)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择生存索引')
    @operation_node(name='要不要选饰品提取分类')
    def check_deep_needed(self) -> OperationRoundResult:
        # 「持有深度沉浸器」横幅只在「饰品提取」分类页上有;选到它顶栏一定是三格,沉浸器读数盲区一并没了
        if self.read_deep_immersifier:
            return self.round_success(status='要选')
        return self.round_success(status='不用')

    @node_from(from_name='要不要选饰品提取分类', status='要选')
    @operation_node(name='选择饰品提取分类')
    def choose_ornament_category(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        category = self.ctx.guide_data.best_match_category_by_name(gt('饰品提取', 'game'), tab)
        op = GuideChooseCategory(self.ctx, category)
        op_result = op.execute()
        if op_result.success:
            return self.round_success(status='选上了')
        self.deep_qty = 0
        log.info('没选上饰品提取分类，深度沉浸器按 0 算')
        return self.round_success(status='没选上')

    @node_from(from_name='要不要选饰品提取分类', status='不用')
    @node_from(from_name='选择饰品提取分类', status='没选上')
    @node_from(from_name='读深度沉浸器', status='读到了')
    @node_from(from_name='回顶以后再读')
    @operation_node(name='识别开拓力和沉浸器数量')
    def check_power(self) -> OperationRoundResult:
        readings = read_resource_bar(self.ctx, self.last_screenshot, '指南-生存索引')
        if readings is None or readings.power is None:
            return self.round_retry('检测开拓力和沉浸器数量失败', wait=1)

        # 两格排布（选中非「饰品提取」类别）不显示沉浸器，按 0 算
        qty = readings.immersifier if readings.immersifier is not None else 0
        log.info('检测当前体力 %d 沉浸器数量 %d', readings.power, qty)
        self.power = readings.power
        self.qty = qty

        return self.round_success()

    @node_from(from_name='选择饰品提取分类', status='选上了')
    @operation_node(name='读深度沉浸器')
    def read_deep_immersifier_count(self) -> OperationRoundResult:
        # 子单元执行完画面已切到饰品提取页,last_screenshot 还是选分类前的旧图,先刷新再读
        count = self._read_deep_banner(self.screenshot())
        if count is not None:
            self.deep_qty = count
            return self.round_success(status='读到了')
        # 不原地重试:横幅是静止的文字,页面不动读出来还是一样;先回顶再读一次
        return self.round_success(status='没读到')

    @node_from(from_name='读深度沉浸器', status='没读到')
    @operation_node(name='回到页顶')
    def back_to_top(self) -> OperationRoundResult:
        """把指南右栏的列表拖回页顶:横幅只在右栏最上面看得到。"""
        list_area = self.ctx.screen_loader.get_area('星际和平指南', '副本列表')
        if list_area is not None:
            x: int = list_area.rect.center.x
            point_from = Point(x, list_area.rect.y1 + BACK_TO_TOP_DRAG_INSET)
            point_to = Point(x, list_area.rect.y2 - BACK_TO_TOP_DRAG_INSET)
            for _ in range(BACK_TO_TOP_DRAG_TIMES):
                self.ctx.controller.drag_to(point_to, point_from, duration=0.3)
                time.sleep(0.3)
        # 列表有惯性,等它停稳
        return self.round_success(wait=1)

    @node_from(from_name='回到页顶')
    @operation_node(name='回顶以后再读')
    def re_read_deep_immersifier(self) -> OperationRoundResult:
        count = self._read_deep_banner(self.screenshot())
        if count is not None:
            self.deep_qty = count
            return self.round_success()
        self.deep_qty = 0
        label_found = find_area(ctx=self.ctx, screen=self.last_screenshot,
                                screen_name='指南-生存索引',
                                area_name='文本-持有深度沉浸器') == FindAreaResultEnum.TRUE
        if label_found:
            log.info('看到持有深度沉浸器横幅，数量读不出，按 0 算')
        else:
            log.info('没看到持有深度沉浸器横幅（没停在饰品提取分类页），按 0 算')
        return self.round_success()

    def _read_deep_banner(self, screen: MatLike) -> int | None:
        """读「持有深度沉浸器」横幅上的数量;区域没建、横幅不在画面上、数字读不出都是 None。"""
        area = self.ctx.screen_loader.get_area('指南-生存索引', '横幅-深度沉浸器数量')
        if area is None:
            return None
        ocr_items = self.ctx.ocr_service.get_ocr_result_list(screen, rect=area.rect, crop_first=True)
        return parse_deep_immersifier_count(ocr_items)

    @node_from(from_name='识别开拓力和沉浸器数量')
    @operation_node(name='要不要读补充资源')
    def check_supplement_needed(self) -> OperationRoundResult:
        if not self.read_supplement:
            # 只给开拓力计划用：别的调用方维持原行为，不读、不点加号
            return self.round_success(status='不用')
        return self.round_success(status='要读后备')

    @node_from(from_name='要不要读补充资源', status='要读后备')
    @operation_node(name='读后备开拓力', node_max_retry_times=3)
    def read_reserve_power(self) -> OperationRoundResult:
        readings = read_resource_bar(self.ctx, self.last_screenshot, '指南-生存索引')
        if readings is None or readings.power is None or readings.reserve is None:
            self.reserve_unread = True
            return self.round_retry('后备开拓力读不到', wait=1)
        self.reserve_unread = False
        self.reserve_power = readings.reserve
        return self.round_success()

    @node_from(from_name='要不要读补充资源', status='不用')
    @node_from(from_name='要不要读燃料', status='不用')
    @node_from(from_name='关补充弹窗')
    @operation_node(name='汇总')
    def summarize(self) -> OperationRoundResult:
        if self.reserve_unread:
            log.info('后备开拓力读不到，按 0 算')
        if self.dialog_open_failed:
            log.info('补充弹窗没打开，燃料按 0 算')
        if self.fuel_unread:
            log.info('燃料读不到，按 0 算')
        result = GuidePowerResult(
            self.power, self.qty,
            reserve_power=self.reserve_power if self.reserve_power is not None else 0,
            fuel_count=self.fuel_count if self.fuel_count is not None else 0,
            deep_qty=self.deep_qty,
        )
        return self.round_success(data=result)

    @node_from(from_name='读后备开拓力')
    @node_from(from_name='读后备开拓力', success=False)
    @operation_node(name='要不要读燃料')
    def check_fuel_needed(self) -> OperationRoundResult:
        if not self.read_supplement:
            return self.round_success(status='不用')
        # 「打开补充弹窗」带等待、每轮从头重跑，交棒前清它的两个标记
        self.plus_clicked = False
        self.dialog_wait_rounds = 0
        return self.round_success(status='要读')

    @node_from(from_name='要不要读燃料', status='要读')
    @operation_node(name='打开补充弹窗', timeout_seconds=30, node_max_retry_times=DIALOG_WAIT_ROUNDS)
    def open_supplement_dialog(self) -> OperationRoundResult:
        screen = self.last_screenshot
        found = find_area(ctx=self.ctx, screen=screen,
                          screen_name='开拓力补充弹窗',
                          area_name='标题-开拓力补充弹窗') == FindAreaResultEnum.TRUE
        if found:
            self.dialog_open_failed = False
            return self.round_success(status='已打开')
        if not self.plus_clicked:
            readings = read_resource_bar(self.ctx, screen, '指南-生存索引')
            if readings is None or readings.power is None or readings.power_x is None:
                # 不点：三胶囊排布下另一个位置的加号是沉浸器的，点错开出别的窗口
                self.dialog_open_failed = True
                return self.round_retry('开拓力读不到', wait=0.5)
            if readings.power_x < POWER_X_SPLIT:
                plus_area = '按钮-开拓力加号-三胶囊'
            else:
                plus_area = '按钮-开拓力加号-两胶囊'
            log.info('开拓力文字左边缘 %d，点 %s', readings.power_x, plus_area)
            self.round_by_click_area('指南-生存索引', plus_area,
                                     pre_delay=0.3, success_wait=0.5, retry_wait=0.5)
            self.plus_clicked = True
        self.dialog_wait_rounds += 1
        if self.dialog_wait_rounds >= DIALOG_WAIT_ROUNDS:
            self.dialog_open_failed = True
            return self.round_fail('补充弹窗没打开')
        return self.round_wait(wait=1)

    @node_from(from_name='打开补充弹窗', status='已打开')
    @operation_node(name='读补充弹窗', node_max_retry_times=3)
    def read_supplement_dialog(self) -> OperationRoundResult:
        reserve, fuel = self.read_supplement_counts(self.last_screenshot)
        if fuel is None:
            self.fuel_unread = True
            return self.round_retry('燃料读不到', wait=0.5)
        self.fuel_unread = False
        self.fuel_count = fuel
        if reserve is not None:  # 弹窗里的后备数是游戏要扣的数，读到就覆盖顶栏的
            self.reserve_power = reserve
        return self.round_success()

    @node_from(from_name='打开补充弹窗', success=False)
    @node_from(from_name='读补充弹窗')
    @node_from(from_name='读补充弹窗', success=False)
    @operation_node(name='关补充弹窗')
    def close_supplement_dialog(self) -> OperationRoundResult:
        closed = self.close_popup('开拓力补充弹窗', '标题-开拓力补充弹窗', '按钮-取消')
        if not closed:
            return self.round_fail('补充弹窗关不掉')
        return self.round_success()

    def read_supplement_counts(self, screen: MatLike) -> tuple[int | None, int | None]:
        """读「开拓力补充弹窗」卡片行下的数量:(后备开拓力, 燃料)。读不到的项是 None。

        后备 = 「卡-后备开拓力图标」命中位置正下方最近的数；
        燃料 = 各个「卡-燃料图标」命中位置正下方最近的数相加，有一张卡下面没数就算读不到。
        数量是 0 的卡不显示（后备、燃料都是），所以没有燃料卡时燃料读 0；后备没有卡时是 None，调用方沿用顶栏读数。
        「正下方」要求数字中心离图标中心不超过 CARD_NUMBER_MAX_OFFSET_X，别的卡下面的数不算。
        图标下面没找到数的，把那一小块放大 CARD_NUMBER_ENLARGE 倍再认一遍，还认不出才算没数。
        图标按选中、没选中各一份模板，任一命中即在；同卡两份都命中按一张算。
        """
        band = self.ctx.screen_loader.get_area('开拓力补充弹窗', '卡片行-数量带')
        if band is None:
            return None, None
        numbers = self._read_band_numbers(screen, band)
        reserve_xs = self._match_card_icon_xs(
            screen, ('卡-后备开拓力图标-未选中', '卡-后备开拓力图标-选中'))
        fuel_xs = self._match_card_icon_xs(
            screen, ('卡-燃料图标-未选中', '卡-燃料图标-选中'))
        for icon_x in reserve_xs + fuel_xs:
            if self._number_under(numbers, icon_x) is None:
                value = self._read_number_enlarged(screen, band, icon_x)
                if value is not None:
                    numbers.append((icon_x, value))
        reserve = self._nearest_number(numbers, reserve_xs)
        fuel = self._sum_nearest_numbers(numbers, fuel_xs)
        return reserve, fuel

    def _read_number_enlarged(self, screen: MatLike, band: ScreenArea, icon_x: int) -> int | None:
        """图标正下方那一小段数量带放大以后认出的数字；认不出返回 None。"""
        rect = Rect(max(0, icon_x - CARD_NUMBER_TIGHT_HALF_WIDTH), band.rect.y1,
                    icon_x + CARD_NUMBER_TIGHT_HALF_WIDTH, band.rect.y2)
        part = cv2.resize(cv2_utils.crop_image_only(screen, rect), None,
                          fx=CARD_NUMBER_ENLARGE, fy=CARD_NUMBER_ENLARGE, interpolation=cv2.INTER_CUBIC)
        for item in self.ctx.ocr_service.get_ocr_result_list(part, crop_first=False):
            value = str_utils.get_positive_digits(item.data or '', err=None)
            if value is not None:
                return value
        return None

    def _read_band_numbers(self, screen: MatLike, band: ScreenArea) -> list[tuple[int, int]]:
        """数量带整区识别出的 (数字中心 x, 数值)。"""
        ocr_items = self.ctx.ocr_service.get_ocr_result_list(screen, rect=band.rect, crop_first=True)
        numbers: list[tuple[int, int]] = []
        for item in ocr_items:
            value = str_utils.get_positive_digits(item.data or '', err=None)
            if value is not None:
                numbers.append((int(item.x + item.w / 2), value))
        return numbers

    def _match_card_icon_xs(self, screen: MatLike, area_names: tuple[str, ...]) -> list[int]:
        """一对图标区里的全部命中中心 x（全图坐标），按 x 去重。"""
        xs: list[int] = []
        for area_name in area_names:
            area = self.ctx.screen_loader.get_area('开拓力补充弹窗', area_name)
            if area is None or not area.template_id:
                continue
            mrl = self.ctx.tm.crop_and_match_template(
                screen, area.rect, area.template_sub_dir, area.template_id,
                threshold=area.template_match_threshold)
            if mrl is None:
                continue
            for match in mrl:
                xs.append(int(match.center.x + area.rect.x1))
        xs.sort()
        deduped: list[int] = []
        for x in xs:
            if not deduped or x - deduped[-1] > CARD_ICON_DEDUP_X:
                deduped.append(x)
        return deduped

    @staticmethod
    def _number_under(numbers: list[tuple[int, int]], icon_x: int) -> tuple[int, int] | None:
        """图标中心正下方最近的 (距离, 数值)；离图标中心超过 CARD_NUMBER_MAX_OFFSET_X 的数不算。"""
        candidates = [(abs(num_x - icon_x), value) for num_x, value in numbers]
        candidates = [item for item in candidates if item[0] <= CARD_NUMBER_MAX_OFFSET_X]
        return min(candidates) if candidates else None

    @classmethod
    def _nearest_number(cls, numbers: list[tuple[int, int]], icon_xs: list[int]) -> int | None:
        """各个图标正下方最近的数里离图标最近的那个；没有图标命中或图标下都没有数时 None。"""
        found: list[tuple[int, int]] = []
        for icon_x in icon_xs:
            hit = cls._number_under(numbers, icon_x)
            if hit is not None:
                found.append(hit)
        return min(found)[1] if found else None

    @classmethod
    def _sum_nearest_numbers(cls, numbers: list[tuple[int, int]], icon_xs: list[int]) -> int | None:
        """各个图标正下方最近的数相加；一张图标都没命中时是 0（这种卡不显示就是数量为 0），
        有一张图标下面没有数时 None（读不到）。"""
        if not icon_xs:
            return 0
        found = [cls._number_under(numbers, icon_x) for icon_x in icon_xs]
        if any(hit is None for hit in found):
            return None
        return sum(hit[1] for hit in found if hit is not None)
