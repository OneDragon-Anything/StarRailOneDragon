"""培养目标页读取:读「指南-生存索引」左列「培养目标」选中后右栏的三段行。

页面有三种样子:没目标(右栏无「进入」)、有目标带材料行、有目标但已养满(没有材料行)。
右栏自上而下三个段,各段上面有一句小标题:材料(「培养还需获取资源」)、隧洞遗器推荐、
位面饰品推荐。行上没有名字,材料行有缺口数字,全部行有单次开拓力和「进入」。

读取函数只做识别和解析,不点击、不写状态。输入图像是框架截图的 RGB 画面,输出不包含图像;
坐标都是 1920×1080 全屏坐标(执行期现读)。
"""

from dataclasses import dataclass, field
from enum import Enum, auto

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.screen.screen_area import ScreenArea
from one_dragon.base.screen.screen_utils import FindAreaResultEnum, find_area_in_screen
from one_dragon.utils import str_utils
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import CultivationTargetBand, GuideMission

ROW_BAND_HALF_HEIGHT: int = 65
"""行带半高:行以「进入」为中心上下各 65 像素,相邻两行「进入」的中心相距约 135 像素"""

WEEKLY_ROW_HEIGHT: int = 135
"""周本行排除距离(一个行高):和周本标志纵向相差不到它的「进入」是周本行的"""

WEEKLY_TIMES_KEYWORD: str = '本周可领取奖励次数'
"""周本行的标志文字:和它纵向相差不到一个行高的「进入」是周本行的,不选;不要求次数是 0/3"""

GAP_STRIP_TOP_OFFSET: int = 15
"""缺口数字条上沿离「进入」中心的纵向距离:实机截图上数字框最高落在中心下方 19 像素,上沿再放宽一点"""

GAP_STRIP_BOTTOM_OFFSET: int = 52
"""缺口数字条下沿离「进入」中心的纵向距离:实机截图上数字框最低落在中心下方 43 像素,下沿再放宽一点"""

BAND_TITLE_CN: dict[CultivationTargetBand, str] = {
    CultivationTargetBand.MATERIAL: '培养还需获取资源',
    CultivationTargetBand.CAVERN: '隧洞遗器推荐',
    CultivationTargetBand.ORNAMENT: '位面饰品推荐',
}

TITLE_MATCH_CUTOFF: float = 0.5
"""小标题、周本标志、「进入」的识别相似度;项目文字识别的缺省值"""

NO_ROW_REASON_CN: dict[CultivationTargetBand, str] = {
    CultivationTargetBand.MATERIAL: '培养目标页的材料行里没有进到本类型副本的行',
    CultivationTargetBand.CAVERN: '培养目标页没有隧洞遗器推荐行',
    CultivationTargetBand.ORNAMENT: '培养目标页没有位面饰品推荐行',
}

NOT_AFFORDABLE_REASON_CN: dict[CultivationTargetBand, str] = {
    CultivationTargetBand.MATERIAL: '培养目标页的材料行里进到本类型副本的行刷不起',
    CultivationTargetBand.CAVERN: '开拓力不够刷隧洞遗器推荐行的任何一行',
    CultivationTargetBand.ORNAMENT: '开拓力和沉浸器不够刷位面饰品推荐行',
}

GAP_UNREADABLE_REASON: str = '材料行的缺口数字读不出'


class CultivationTargetState(Enum):
    NO_TARGET = auto()        # 画面「按钮-添加培养目标」命中
    UNREADABLE = auto()       # 页面没读出来:两个按钮区域都没命中,或者「按钮-更换培养目标」命中了但右栏一个字都没读到
    HAS_TARGET = auto()       # 画面「按钮-更换培养目标」命中


@dataclass
class CultivationTargetRow:
    """培养目标页上的一行"""
    enter_point: Point  # 这一行的「进入」文字框中心,1920×1080 全屏坐标,执行期现读
    band: CultivationTargetBand  # 这一行的「进入」上方最靠下的小标题是哪一句;上方没有小标题时取 band_above;执行期现读
    gap: int | None  # 材料行图标上缺口数字的最大值;推荐行恒为 None,材料行读不出也是 None
    unit_power: int | None  # 这一行写的单次开拓力;None 表示读不出


@dataclass
class CultivationTargetRowsRead:
    """当前屏一次行读取的结果"""
    rows: list[CultivationTargetRow]  # 当前屏上的行,三个段都有,按画面自上而下排,执行期现读
    band_at_bottom: CultivationTargetBand  # 这一屏最底下处在哪个段;往下拖一屏以后它当 band_above 传回来
    bands_seen: list[CultivationTargetBand]  # 这一屏读到了哪几句段的小标题,按页面从上到下排;执行期现读
    words: frozenset[str] = field(default_factory=frozenset)  # 右栏这一屏读到的全部文字;拖动前后一样说明拖不动了

    def band_ended(self, band: CultivationTargetBand) -> bool:
        """这一屏有没有读到排在 band 后面的段的小标题。读到了,说明 band 这一段到这一屏已经读完"""
        order: list[CultivationTargetBand] = list(CultivationTargetBand)
        idx: int = order.index(band)
        return any(order.index(seen) > idx for seen in self.bands_seen)


@dataclass
class CultivationTargetPage:
    """页面顶部一次整页读取的结果"""
    state: CultivationTargetState
    rows: list[CultivationTargetRow]
    band_at_bottom: CultivationTargetBand
    bands_seen: list[CultivationTargetBand]
    words: frozenset[str]


def _positive_int_of(text: str) -> int | None:
    """识别文字去掉非数字字符后转成正整数;不剩数字或值小于 1 返回 None"""
    digits: str = ''.join(ch for ch in text if ch.isdigit())
    if not digits:
        return None
    value: int = int(digits)
    return value if value >= 1 else None


def _center_in_rect(x: float, y: float, rect_x1: int, rect_y1: int, rect_x2: int, rect_y2: int) -> bool:
    return rect_x1 <= x <= rect_x2 and rect_y1 <= y <= rect_y2


def _read_gap_strip(ctx: SrContext, screen: MatLike, icon_area: ScreenArea, enter_y: int) -> list[int]:
    """单独识别一行材料行的「数字条」,返回其中的正整数。

    数字条 = 横向取「材料行图标区」的横向范围,纵向取「进入」中心下方 GAP_STRIP_TOP_OFFSET
    到 GAP_STRIP_BOTTOM_OFFSET;纵向夹在图标区的纵向范围以内。整块列表识别的检测阶段
    会漏掉部分小数字,单独裁出这一条再识别读得出。
    """
    top: int = max(enter_y + GAP_STRIP_TOP_OFFSET, icon_area.rect.y1)
    bottom: int = min(enter_y + GAP_STRIP_BOTTOM_OFFSET, icon_area.rect.y2)
    if top >= bottom:
        return []
    strip_rect: Rect = Rect(icon_area.rect.x1, top, icon_area.rect.x2, bottom)
    strip_items = ctx.ocr_service.get_ocr_result_list(screen, rect=strip_rect, crop_first=True)
    values: list[int] = []
    for item in strip_items:
        value = _positive_int_of(item.data or '')
        if value is not None:
            values.append(value)
    return values


def read_cultivation_target_rows(ctx: SrContext, screen: MatLike,
                                 band_above: CultivationTargetBand = CultivationTargetBand.MATERIAL
                                 ) -> CultivationTargetRowsRead:
    """读当前这一屏右栏的行,页面在顶部还是拖动过都能用。

    band_above 告诉它「这一屏上面那一截是哪个段」,页面在顶部时传材料。
    输入 screen 是 RGB 画面;输出不含图像,行坐标是 1920×1080 全屏坐标。
    """
    list_area: ScreenArea = ctx.screen_loader.get_area('星际和平指南', '副本列表')
    icon_area: ScreenArea = ctx.screen_loader.get_area('指南-生存索引', '材料行图标区')
    power_area: ScreenArea = ctx.screen_loader.get_area('指南-生存索引', '材料行开拓力区')

    ocr_items = ctx.ocr_service.get_ocr_result_list(screen, rect=list_area.rect, crop_first=True)
    word_centers: list[tuple[str, float, float]] = [
        (item.data or '', item.rect.center.x, item.rect.center.y)
        for item in ocr_items
    ]
    word_list: list[str] = [w for w, _, _ in word_centers]

    def find_title(band: CultivationTargetBand) -> float | None:
        """一句小标题在屏上最靠上那一处的纵坐标;没读到返回 None"""
        idx = str_utils.find_best_match_by_difflib(
            gt(BAND_TITLE_CN[band], 'game'), word_list, cutoff=TITLE_MATCH_CUTOFF)
        if idx is None:
            return None
        target_word: str = word_list[idx]
        ys: list[float] = [y for w, _, y in word_centers if w == target_word]
        return min(ys)

    title_ys: list[tuple[CultivationTargetBand, float]] = []
    for band in CultivationTargetBand:
        title_y = find_title(band)
        if title_y is not None:
            title_ys.append((band, title_y))
    bands_seen: list[CultivationTargetBand] = [band for band, _ in title_ys]

    weekly_y: float | None = None
    weekly_idx = str_utils.find_best_match_by_difflib(
        gt(WEEKLY_TIMES_KEYWORD, 'game'), word_list, cutoff=TITLE_MATCH_CUTOFF)
    if weekly_idx is not None:
        weekly_word: str = word_list[weekly_idx]
        weekly_ys: list[float] = [y for w, _, y in word_centers if w == weekly_word]
        weekly_y = min(weekly_ys)

    enter_word: str = gt('进入', 'game')
    enter_points: list[Point] = []
    for w, x, y in word_centers:
        if str_utils.find_by_lcs(enter_word, w, percent=TITLE_MATCH_CUTOFF):
            if weekly_y is not None and abs(y - weekly_y) < WEEKLY_ROW_HEIGHT:
                continue
            enter_points.append(Point(int(x), int(y)))
    enter_points.sort(key=lambda p: p.y)

    rows: list[CultivationTargetRow] = []
    for enter_point in enter_points:
        band: CultivationTargetBand = band_above
        for title_band, title_y in title_ys:
            if title_y < enter_point.y:
                band = title_band

        gap: int | None = None
        if band == CultivationTargetBand.MATERIAL:
            gap_values: list[int] = []
            for item in ocr_items:
                cx, cy = item.rect.center.x, item.rect.center.y
                if (abs(cy - enter_point.y) <= ROW_BAND_HALF_HEIGHT
                        and _center_in_rect(cx, cy, icon_area.rect.x1, icon_area.rect.y1,
                                            icon_area.rect.x2, icon_area.rect.y2)):
                    value = _positive_int_of(item.data or '')
                    if value is not None:
                        gap_values.append(value)
            gap_values.extend(_read_gap_strip(ctx, screen, icon_area, enter_point.y))
            gap = max(gap_values) if gap_values else None

        power_values: list[int] = []
        for item in ocr_items:
            cx, cy = item.rect.center.x, item.rect.center.y
            text: str = (item.data or '').strip()
            if (text.isdigit()
                    and abs(cy - enter_point.y) <= ROW_BAND_HALF_HEIGHT
                    and _center_in_rect(cx, cy, power_area.rect.x1, power_area.rect.y1,
                                        power_area.rect.x2, power_area.rect.y2)):
                power_values.append(int(text))
        unit_power: int | None = max(power_values) if power_values else None

        rows.append(CultivationTargetRow(enter_point=enter_point, band=band, gap=gap, unit_power=unit_power))

    band_at_bottom: CultivationTargetBand = title_ys[-1][0] if title_ys else band_above
    words: frozenset[str] = frozenset(word_list)
    return CultivationTargetRowsRead(
        rows=rows,
        band_at_bottom=band_at_bottom,
        bands_seen=bands_seen,
        words=words,
    )


def read_cultivation_target_page(ctx: SrContext, screen: MatLike) -> CultivationTargetPage:
    """读页面顶部的培养目标页。只在页面顶部调用。

    输入 screen 是 RGB 画面;输出不含图像,行坐标是 1920×1080 全屏坐标。
    """
    add_area: ScreenArea = ctx.screen_loader.get_area('指南-生存索引', '按钮-添加培养目标')
    if find_area_in_screen(ctx, screen, add_area, screen_name='指南-生存索引') == FindAreaResultEnum.TRUE:
        return CultivationTargetPage(
            state=CultivationTargetState.NO_TARGET,
            rows=[],
            band_at_bottom=CultivationTargetBand.MATERIAL,
            bands_seen=[],
            words=frozenset(),
        )

    change_area: ScreenArea = ctx.screen_loader.get_area('指南-生存索引', '按钮-更换培养目标')
    if find_area_in_screen(ctx, screen, change_area, screen_name='指南-生存索引') != FindAreaResultEnum.TRUE:
        return CultivationTargetPage(
            state=CultivationTargetState.UNREADABLE,
            rows=[],
            band_at_bottom=CultivationTargetBand.MATERIAL,
            bands_seen=[],
            words=frozenset(),
        )

    read: CultivationTargetRowsRead = read_cultivation_target_rows(ctx, screen)
    if not read.words:
        return CultivationTargetPage(
            state=CultivationTargetState.UNREADABLE,
            rows=[],
            band_at_bottom=CultivationTargetBand.MATERIAL,
            bands_seen=[],
            words=frozenset(),
        )

    return CultivationTargetPage(
        state=CultivationTargetState.HAS_TARGET,
        rows=read.rows,
        band_at_bottom=read.band_at_bottom,
        bands_seen=read.bands_seen,
        words=read.words,
    )


def _row_is_affordable(row: CultivationTargetRow, max_power: int, ornament_qty: int,
                       deep_qty: int = 0) -> bool:
    """这一行刷得起吗。max_power 不大于 0 表示不筛开拓力"""
    power_ok: bool = row.unit_power is None or max_power <= 0 or max_power >= row.unit_power
    if row.band == CultivationTargetBand.MATERIAL:
        return power_ok and row.gap is not None and row.gap > 0
    if row.band == CultivationTargetBand.CAVERN:
        return power_ok
    return power_ok or ornament_qty >= 1 or deep_qty >= 1


def select_cultivation_target_row(rows: list[CultivationTargetRow], mission: GuideMission,
                                  max_power: int = 0, ornament_qty: int = 0,
                                  deep_qty: int = 0, after_y: int = -1) -> tuple[CultivationTargetRow | None, str]:
    """选行规则:只在 mission 要看的段里、找会进到本类型副本的行,从上往下选第一个刷得起的。

    rows 是当前屏上读到的行(按画面自上而下排);mission 是轮到的入口型条目;
    max_power 是这次最多花多少开拓力,0 表示不筛;ornament_qty 是现在的沉浸器数量;
    deep_qty 是现在的深度沉浸器数量,位面饰品推荐段有一个也算刷得起;
    after_y 是从哪一行往下接着看(「进入」的纵坐标),纵坐标不大于它的行不算,-1 表示从头看。
    返回 (选中的行, 原因句);选中时原因为空串。
    """
    candidates: list[CultivationTargetRow] = [
        row for row in rows
        if row.band in mission.target_bands
        and (row.unit_power is None or row.unit_power == mission.power)
        and (after_y == -1 or row.enter_point.y > after_y)
    ]
    candidates.sort(key=lambda row: row.enter_point.y)

    for row in candidates:
        if _row_is_affordable(row, max_power, ornament_qty, deep_qty):
            return row, ''

    for band in mission.target_bands:
        band_rows: list[CultivationTargetRow] = [
            row for row in rows
            if row.band == band
            and (row.unit_power is None or row.unit_power == mission.power)
            and (after_y == -1 or row.enter_point.y > after_y)
        ]
        if not band_rows:
            return None, NO_ROW_REASON_CN[band]
        if band == CultivationTargetBand.MATERIAL and any(row.gap is None for row in band_rows):
            return None, GAP_UNREADABLE_REASON
        return None, NOT_AFFORDABLE_REASON_CN[band]

    return None, ''
