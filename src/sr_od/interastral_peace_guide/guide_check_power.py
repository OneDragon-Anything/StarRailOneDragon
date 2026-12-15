
from cv2.typing import MatLike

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
from sr_od.interastral_peace_guide.open_guide import GuideOpen
from sr_od.interastral_peace_guide.power_resource_reader import read_resource_bar
from sr_od.operations.sr_operation import SrOperation

#: 开拓力文字左边缘的分界：小于它用三胶囊排布的加号，不小于用两胶囊的（实机 1478–1502 / 1647–1675）
POWER_X_SPLIT: int = 1600
#: 「打开补充弹窗」数识别轮次的封顶
DIALOG_WAIT_ROUNDS: int = 4
#: 同一张卡的两份图标模板（选中、没选中）命中位置的去重距离
CARD_ICON_DEDUP_X: int = 60


class GuidePowerResult:

    def __init__(self, power: int, qty: int, reserve_power: int = 0, fuel_count: int = 0):
        self.power: int = power  # 体力
        self.qty: int = qty  # 沉浸器数量
        self.reserve_power: int = reserve_power  # 后备开拓力
        self.fuel_count: int = fuel_count  # 燃料数量


class GuideCheckPower(SrOperation):

    def __init__(self, ctx: SrContext, read_supplement: bool = False):
        SrOperation.__init__(self, ctx, op_name=gt('指南检查体力'))
        self.read_supplement: bool = read_supplement
        self._init_read_state()

    def _init_read_state(self) -> None:
        """一次执行里的读数中间态。"""
        self.power: int | None = None
        self.qty: int | None = None
        self.reserve_power: int | None = None
        self.fuel_count: int | None = None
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
    @operation_node(name='识别开拓力和沉浸器数量')
    def check_power(self) -> OperationRoundResult:
        screen = self.last_screenshot
        x, y = self.get_power_and_qty(screen)

        if x is None or y is None:
            return self.round_retry('检测开拓力和沉浸器数量失败', wait=1)

        log.info('检测当前体力 %d 沉浸器数量 %d', x, y)
        self.power = x
        self.qty = y

        return self.round_success()

    @node_from(from_name='识别开拓力和沉浸器数量')
    @operation_node(name='要不要读补充资源')
    def check_supplement_needed(self) -> OperationRoundResult:
        if not self.read_supplement:
            # 只给开拓力计划用：别的调用方即使配置允许也维持原行为，不读、不点加号
            return self.round_success(status='不用')
        config = self.ctx.power_config
        if not config.allow_reserve_power and not config.allow_fuel:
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
        )
        return self.round_success(data=result)

    @node_from(from_name='读后备开拓力')
    @node_from(from_name='读后备开拓力', success=False)
    @operation_node(name='要不要读燃料')
    def check_fuel_needed(self) -> OperationRoundResult:
        if not self.ctx.power_config.allow_fuel:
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
        燃料 = 各个「卡-燃料图标」命中位置正下方最近的数相加。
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
        reserve = self._nearest_number(numbers, reserve_xs)
        fuel = self._sum_nearest_numbers(numbers, fuel_xs)
        return reserve, fuel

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
    def _nearest_number(numbers: list[tuple[int, int]], icon_xs: list[int]) -> int | None:
        """图标中心 x 的正下方最近的数；没有图标命中或没有数时 None。"""
        if not icon_xs or not numbers:
            return None
        best: int | None = None
        best_dist: int | None = None
        for icon_x in icon_xs:
            for num_x, value in numbers:
                dist = abs(num_x - icon_x)
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    best = value
        return best

    @staticmethod
    def _sum_nearest_numbers(numbers: list[tuple[int, int]], icon_xs: list[int]) -> int | None:
        """各个图标正下方最近的数相加；没有图标命中或一个数都对不上时 None。"""
        if not icon_xs or not numbers:
            return None
        total: int | None = None
        for icon_x in icon_xs:
            nearest = min(numbers, key=lambda item: abs(item[0] - icon_x))
            total = nearest[1] if total is None else total + nearest[1]
        return total

    def get_power_and_qty(self, screen: MatLike) -> tuple[int | None, int | None]:
        """
        获取开拓力和沉浸器数量
        :param screen: 屏幕截图
        :return:
        """
        area1 = self.ctx.screen_loader.get_area('指南-生存索引', '生存索引-完整体力')
        ocr_result_list = self.ctx.ocr_service.get_ocr_result_list(screen, rect=area1.rect, crop_first=False)
        if len(ocr_result_list) > 0:
            found_300 = False
            found_slash = False
            power_str = ocr_result_list[0].data
            if power_str[-1] == '+':
                power_str = power_str[:-1]
            if power_str[-3:] == '300':
                found_300 = True
                power_str = power_str[:-3]
            if power_str[-1] == '/':
                found_slash = True
                power_str = power_str[:-1]
            if found_300 and not found_slash and power_str[-1] == '1':  # 有可能 / 识别成 1 了
                power_str = power_str[:-1]

            power = str_utils.get_positive_digits(power_str, err=None)
        else:
            area1 = self.ctx.screen_loader.get_area('指南-生存索引', '生存索引-体力')
            part = cv2_utils.crop_image_only(screen, area1.rect)
            ocr_result = self.ctx.ocr.run_ocr_single_line(part)
            power = str_utils.get_positive_digits(ocr_result, err=None)

        area2 = self.ctx.screen_loader.get_area('指南-生存索引', '生存索引-完整沉浸器数量')
        ocr_result_list = self.ctx.ocr_service.get_ocr_result_list(screen, rect=area2.rect, crop_first=False)
        if len(ocr_result_list) > 0:
            found_12 = False
            found_slash = False
            qty_str = ocr_result_list[0].data
            if qty_str[-1] == '+':
                qty_str = qty_str[:-1]
            if qty_str[-2:] == '12':
                found_12 = True
                qty_str = qty_str[:-2]
            if qty_str[-1] == '/':
                found_slash = True
                qty_str = qty_str[:-1]
            if found_12 and not found_slash and qty_str[-1] == '1':  # 有可能 / 识别成 1 了
                qty_str = qty_str[:-1]
            qty = str_utils.get_positive_digits(qty_str, err=None)
        else:
            area2 = self.ctx.screen_loader.get_area('指南-生存索引', '生存索引-沉浸器数量')
            part = cv2_utils.crop_image_only(screen, area2.rect)
            ocr_result = self.ctx.ocr.run_ocr_single_line(part)
            qty = str_utils.get_positive_digits(ocr_result, err=None)

        return power, qty


def __debug_get_power_and_qty() -> None:
    ctx = SrContext()
    ctx.init_ocr()
    op = GuideCheckPower(ctx)
    from one_dragon.utils import debug_utils
    screen = debug_utils.get_debug_image('_1760254683683')
    print(op.get_power_and_qty(screen))


if __name__ == '__main__':
    __debug_get_power_and_qty()
