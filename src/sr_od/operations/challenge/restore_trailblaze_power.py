import time
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import (
    FindAreaResultEnum,
    OcrClickResultEnum,
    find_and_click_area,
    find_area,
    find_template_coord_in_area,
)
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from one_dragon.utils.str_utils import find_best_match_by_similarity
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.power_resource_reader import (
    ResourceBarReadings,
    read_resource_bar,
)
from sr_od.operations.sr_operation import SrOperation

_SCREEN: str = '开拓力补充弹窗'
_TITLE_AREA: str = '标题-开拓力补充弹窗'
_CANCEL_AREA: str = '按钮-取消'
_CONFIRM_AREA: str = '按钮-确认'
_DESC_AREA: str = '说明-选中卡'
_QUANTITY_AREA: str = '卡片行-数量带'
_JADE_SELECTED_AREA: str = '卡-星琼图标-选中'
_CHALLENGE_SCREEN: str = '挑战副本'
_NORMAL_WORLD_SCREEN: str = '大世界'

_STATUS_POPUP_OPEN: str = '弹窗在'
_STATUS_BACKUP: str = '后备开拓力'
_STATUS_FUEL: str = '燃料'
_STATUS_CONFIRMED: str = '已点确认'
_STATUS_MORE_RESTORE: str = '还要补充'

# 三张卡的说明原文(游戏原文);星琼那张的说明里也有「兑换60开拓力」,
# 所以选卡后的核对是「整段最像的必须是刚点的那张」,不是含不含某个词。
_DESC_RESERVE: str = '取出等量后备开拓力'
_DESC_FUEL: str = '兑换60开拓力'
_DESC_STELLAR_JADE: str = '消耗50星琼可兑换60开拓力，还能兑换8次'
_KNOWN_DESCRIPTIONS: list[str] = [_DESC_RESERVE, _DESC_FUEL, _DESC_STELLAR_JADE]

# 卡的图标是模板对(未选中、选中各一份),任一命中就算这张卡在;
# 选中的卡用未选中那份模板去认也刚过默认阈值,所以点卡、找数两份都试。
_RESERVE_ICON_AREAS: list[str] = ['卡-后备开拓力图标-未选中', '卡-后备开拓力图标-选中']
_FUEL_ICON_AREAS: list[str] = ['卡-燃料图标-未选中', '卡-燃料图标-选中']
_SAME_CARD_MAX_DX: int = 20
"""同一张卡两次命中允许的中心 x 差(像素);相邻两张卡的中心相距约 130 像素。"""

_PER_FUEL_POWER: int = 60
"""每个燃料换 60 开拓力(游戏内兑换说明),归位回选卡的轮数上限按它估。"""


class RestoreTrailblazePower(SrOperation):
    """在已经弹出的「开拓力补充」窗口里选一种方式补足开拓力，补完等画面归位。
起点:「开拓力补充」弹窗在场;终点:弹窗不在场。
副作用:allow_reserve 为真时会真实消耗后备开拓力,allow_fuel 为真时会真实消耗燃料,不可退;永远不用星琼——星琼那张卡永远不会被点确认。
成功时状态四种:「已补充-在编队」「已补充-在面板」「已补充-已开打」补上了、画面落在哪;「补不了」没补、窗口已经关掉。
失败的状态:「开拓力补充弹窗不在」「弹窗关不掉」「补充的轮数超过上限」,另有框架自己给的「异常」「执行超时」(归位时 10 秒内没落到已知画面);失败时不保证画面在哪。

:param cost: 这一次挑战总共要多少开拓力(单次 × 本次次数),>=1
:param allow_reserve: 允不允许用后备开拓力
:param allow_fuel: 允不允许用燃料
"""

    STATUS_RESTORED_TEAM: ClassVar[str] = '已补充-在编队'
    STATUS_RESTORED_PANEL: ClassVar[str] = '已补充-在面板'
    STATUS_RESTORED_FIGHTING: ClassVar[str] = '已补充-已开打'
    STATUS_CANNOT_RESTORE: ClassVar[str] = '补不了'

    def __init__(self, ctx: SrContext, cost: int, allow_reserve: bool, allow_fuel: bool) -> None:
        SrOperation.__init__(self, ctx, op_name=gt('补充开拓力'))
        self.cost: int = cost
        self.allow_reserve: bool = allow_reserve
        self.allow_fuel: bool = allow_fuel
        # 「后备试过没有」「已点过几张燃料」只在「确认」节点点成功以后才改:
        # 带重试的节点每个识别轮次从头重跑,选卡核对不过重试时刚点的卡还不算试过,
        # 重试仍然先选后备;确认没点成功也不算试过。
        self._confirm_clicked: bool = False
        self._reserve_tried: bool = False
        self._fuel_used_count: int = 0
        self._selected_card: str | None = None
        self._select_back_rounds: int = 0
        """从「归位」带着「还要补充」回到「选卡」的次数,上限 = cost // 60 + 2。"""

    @operation_node(name='入口判定', is_start_node=True)
    def check_entry(self) -> OperationRoundResult:
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(screen, screen_name_list=[_SCREEN])
        if not current:
            return self.round_fail('开拓力补充弹窗不在')
        return self.round_success(status=_STATUS_POPUP_OPEN)

    @node_from(from_name='入口判定', status=_STATUS_POPUP_OPEN)
    @node_from(from_name='归位', status=_STATUS_MORE_RESTORE)
    @operation_node(name='选卡', node_max_retry_times=3)
    def select_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        readings: ResourceBarReadings | None = read_resource_bar(self.ctx, screen, _SCREEN)
        if readings is None or readings.power is None:
            return self.round_retry('顶栏读不到', wait=1)
        power: int = readings.power
        reserve: int = readings.reserve or 0
        fuel: int | None = self._read_fuel_count(screen)
        if fuel is None:
            log.info('%s 燃料数读不到,按 0 处理', self.display_name)
            fuel = 0
        card_reserve = self._read_reserve_on_card(screen)
        if card_reserve is not None and card_reserve != reserve:
            log.info('%s 卡下后备数 %d 与顶栏后备 %d 不一致,以顶栏为准',
                     self.display_name, card_reserve, reserve)
        log.info('%s 顶栏开拓力 %d、后备 %d,燃料 %d', self.display_name, power, reserve, fuel)

        gap: int = self.cost - power
        if gap <= 0:
            if self._confirm_clicked:
                log.info('%s 确认后弹窗仍在，顶栏显示已够', self.display_name)
            return self._close_and_cannot_restore('选卡')

        if self.allow_reserve and not self._reserve_tried and reserve > 0:
            if not self._click_card(screen, _RESERVE_ICON_AREAS):
                return self.round_retry('卡没点上', wait=1)
            self._selected_card = _STATUS_BACKUP
        elif self.allow_fuel and fuel > self._fuel_used_count:
            if not self._click_card(screen, _FUEL_ICON_AREAS):
                return self.round_retry('卡没点上', wait=1)
            self._selected_card = _STATUS_FUEL
        else:
            return self._close_and_cannot_restore('选卡')

        time.sleep(0.5)
        screen = self.screenshot()
        expected = _DESC_RESERVE if self._selected_card == _STATUS_BACKUP else _DESC_FUEL
        desc_text = self._read_selected_description(screen)
        best, _score = find_best_match_by_similarity(desc_text or '', _KNOWN_DESCRIPTIONS, threshold=0)
        if best != expected:
            return self.round_retry('选卡没选中', wait=1)
        if self._jade_selected(screen):
            self.save_screenshot(prefix='选卡')
            log.warning('%s 选中了星琼那张卡,不点确认', self.display_name)
            return self.round_fail('选中了星琼那张卡')
        return self.round_success(status=self._selected_card)

    @node_from(from_name='选卡', status=_STATUS_BACKUP)
    @node_from(from_name='选卡', status=_STATUS_FUEL)
    @operation_node(name='确认', node_max_retry_times=3)
    def confirm(self) -> OperationRoundResult:
        screen = self.last_screenshot
        time.sleep(0.3)
        click = find_and_click_area(ctx=self.ctx, screen=screen,
                                    screen_name=_SCREEN, area_name=_CONFIRM_AREA)
        if click != OcrClickResultEnum.OCR_CLICK_SUCCESS:
            return self.round_retry('确认没点出去', wait=1)
        self._confirm_clicked = True
        if self._selected_card == _STATUS_BACKUP:
            self._reserve_tried = True
        elif self._selected_card == _STATUS_FUEL:
            self._fuel_used_count += 1
        # 成功后等 1.5 秒再进下一节点,避开弹窗关闭的淡出动画
        return self.round_success(status=_STATUS_CONFIRMED, wait=1.5)

    @node_from(from_name='确认', status=_STATUS_CONFIRMED)
    @operation_node(name='归位', timeout_seconds=10)
    def settle(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self._popup_open(screen):
            self._select_back_rounds += 1
            if self._select_back_rounds > self.cost // _PER_FUEL_POWER + 2:
                self.save_screenshot(prefix='归位')
                return self.round_fail('补充的轮数超过上限')
            return self.round_success(status=_STATUS_MORE_RESTORE, wait=1)
        if find_area(ctx=self.ctx, screen=screen,
                     screen_name=_CHALLENGE_SCREEN, area_name='队伍标题') == FindAreaResultEnum.TRUE:
            return self.round_success(status=self.STATUS_RESTORED_TEAM)
        if find_area(ctx=self.ctx, screen=screen,
                     screen_name=_CHALLENGE_SCREEN, area_name='挑战按钮') == FindAreaResultEnum.TRUE:
            return self.round_success(status=self.STATUS_RESTORED_PANEL)
        if find_area(ctx=self.ctx, screen=screen,
                     screen_name=_NORMAL_WORLD_SCREEN, area_name='角色图标') == FindAreaResultEnum.TRUE:
            return self.round_success(status=self.STATUS_RESTORED_FIGHTING)
        return self.round_wait(wait=1)

    @node_from(from_name='选卡', success=False)
    @node_from(from_name='确认', success=False)
    @operation_node(name='出错就关窗')
    def close_on_error(self) -> OperationRoundResult:
        if self.close_popup(_SCREEN, _TITLE_AREA, _CANCEL_AREA):
            return self.round_success(status=self.STATUS_CANNOT_RESTORE)
        self.save_screenshot(prefix='出错就关窗')
        return self.round_fail('弹窗关不掉')

    def _close_and_cannot_restore(self, from_node: str) -> OperationRoundResult:
        """关窗成功按「补不了」返回;关不掉按失败返回去「出错就关窗」,
        「弹窗关不掉」只由它报出。"""
        if self.close_popup(_SCREEN, _TITLE_AREA, _CANCEL_AREA):
            return self.round_success(status=self.STATUS_CANNOT_RESTORE)
        self.save_screenshot(prefix=from_node)
        return self.round_fail(f'{from_node}里关窗没关掉')

    def _popup_open(self, screen: MatLike) -> bool:
        return find_area(ctx=self.ctx, screen=screen,
                         screen_name=_SCREEN, area_name=_TITLE_AREA) == FindAreaResultEnum.TRUE

    def _jade_selected(self, screen: MatLike) -> bool:
        return find_area(ctx=self.ctx, screen=screen,
                         screen_name=_SCREEN, area_name=_JADE_SELECTED_AREA) == FindAreaResultEnum.TRUE

    def _click_card(self, screen: MatLike, area_names: list[str]) -> bool:
        """点一张卡:图标模板对(未选中、选中)任一命中就点命中位置。"""
        for area_name in area_names:
            result = find_and_click_area(ctx=self.ctx, screen=screen,
                                         screen_name=_SCREEN, area_name=area_name)
            if result == OcrClickResultEnum.OCR_CLICK_SUCCESS:
                return True
            if result == OcrClickResultEnum.AREA_NO_CONFIG:
                return False
        return False

    def _read_fuel_count(self, screen: MatLike) -> int | None:
        """读燃料数:数量带的数里 x 最靠近燃料图标命中位置的那个,多个命中位置相加;
        数量带读不出数、或燃料图标一个都没命中时返回 None。"""
        numbers = self._read_quantity_numbers(screen)
        if not numbers:
            return None
        fuel_xs = self._matched_icon_xs(screen, _FUEL_ICON_AREAS)
        if not fuel_xs:
            return None
        return self._sum_nearest_numbers(numbers, fuel_xs)

    def _read_reserve_on_card(self, screen: MatLike) -> int | None:
        """后备图标正下方的数,和顶栏的后备对账用(对不上以顶栏为准,只写日志)。"""
        numbers = self._read_quantity_numbers(screen)
        if not numbers:
            return None
        reserve_xs = self._matched_icon_xs(screen, _RESERVE_ICON_AREAS)
        if not reserve_xs:
            return None
        return self._sum_nearest_numbers(numbers, reserve_xs)

    def _read_quantity_numbers(self, screen: MatLike) -> list[tuple[int, int]]:
        """「卡片行-数量带」整区识别出的纯数字,返回 (中心 x, 数值) 列表;
        区未建档时返回空列表。"""
        area = self.ctx.screen_loader.get_area(_SCREEN, _QUANTITY_AREA)
        if area is None:
            return []
        ocr_items: list[OcrMatchResult] = self.ctx.ocr_service.get_ocr_result_list(
            screen, rect=area.rect, crop_first=True)
        numbers: list[tuple[int, int]] = []
        for item in ocr_items:
            text = (item.data or '').strip()
            if text.isdigit():
                numbers.append((item.center.x, int(text)))
        return numbers

    def _matched_icon_xs(self, screen: MatLike, area_names: list[str]) -> list[int]:
        """一组卡图标模板(未选中、选中)各自在图标带里的命中位置中心 x;
        两份模板命中同一张卡(中心 x 相距不超过 _SAME_CARD_MAX_DX)只算一个。"""
        xs: list[int] = []
        for area_name in area_names:
            match = find_template_coord_in_area(ctx=self.ctx, screen=screen,
                                                screen_name=_SCREEN, area_name=area_name)
            if match is None:
                continue
            # 拿「未选中」的模板去认选中的卡也有 0.76 以上的分,高于阈值 0.7,两份会同时命中
            if all(abs(match.center.x - x) > _SAME_CARD_MAX_DX for x in xs):
                xs.append(match.center.x)
        return xs

    @staticmethod
    def _sum_nearest_numbers(numbers: list[tuple[int, int]], icon_xs: list[int]) -> int:
        """每个图标命中位置取 x 最近的一个数,相加(燃料不止一种时命中多张)。"""
        total: int = 0
        for icon_x in icon_xs:
            nearest = min(numbers, key=lambda item: abs(item[0] - icon_x))
            total += nearest[1]
        return total

    def _read_selected_description(self, screen: MatLike) -> str | None:
        """读「说明-选中卡」的整行文字,读不出文字时返回 None。"""
        screen_area = self.ctx.screen_loader.get_area(_SCREEN, _DESC_AREA)
        if screen_area is None:
            return None
        ocr_items = self.ctx.ocr_service.get_ocr_result_list(
            screen, rect=screen_area.rect, crop_first=True)
        text = ''.join((item.data or '') for item in ocr_items).strip()
        return text or None
