"""顶栏资源条读数：从画面识别结果解析出各项资源数。

顶栏的图标是同一个形状只换颜色、弹窗开着时还会变暗，模板匹配靠不住，
读数只走文字识别：对「顶栏-资源条」整区识别出一串「文字 + 位置」后按顺序认。
解析规则分两种模式（画面顶栏从左到右的排布见各画面建档）：

- 严的模式（``ticket_leading=True``，只在快速刷取弹窗用）：从右往左数。
  最后一个带斜杠的数是当前开拓力；它前面那个带斜杠的数是快速刷取券；
  两者之间夹着的纯数字是后备开拓力（取紧挨开拓力的那一个），没有按 0。
  带斜杠的数不到两个时整条不采信（这个画面最左边是券数，从左往右会把券当成开拓力）。
- 宽的模式（其它画面）：第一个带斜杠的数是当前开拓力；它左边紧挨的纯数字是
  后备开拓力，没有按 0；它右边紧挨的带斜杠的数是沉浸器，没有是 None。
  开拓力读不到时整条不采信。

深度沉浸器的两个读数解析也在这里：指南横幅的「持有深度沉浸器 N」一行
（``parse_deep_immersifier_count``）和快速提取窗口右上的「N/M」一条
（``parse_slashed_count``），输入都是对应建档区域整区裁剪识别出的文字。
"""

from dataclasses import dataclass

from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
from one_dragon.base.screen.screen_area import ScreenArea
from one_dragon.utils import str_utils
from sr_od.context.sr_context import SrContext

TOP_BAR_AREA_NAME: str = '顶栏-资源条'

DEEP_IMMERSIFIER_LABEL: str = '持有深度沉浸器'
#: 解析横幅和「N/M」时，判两条文字是否同一行的上下中心最大差
SAME_ROW_MAX_OFFSET_Y: int = 30


@dataclass
class ResourceBarReadings:
    """一次顶栏解析的读数；读不到的项是 None。

    power 当前开拓力；reserve 后备开拓力；ticket 快速刷取券（只在严的模式有数）；
    immersifier 沉浸器（只在宽的模式有数）；power_x 开拓力文字的左边缘（全图坐标）。
    """

    power: int | None = None
    reserve: int | None = None
    ticket: int | None = None
    immersifier: int | None = None
    power_x: int | None = None


def _clean_number(text: str) -> tuple[int, bool] | None:
    """清洗一段识别文字，返回 (数值, 原文带不带斜杠)；清洗后不是纯数字返回 None。

    识别会把斜杠认成 1：不带斜杠的 5 位以上纯数字按两种已知形态拆回去
    （231300 -> 23/300、50911000 -> 509/1000），拆不回去的整个丢掉
    （后备开拓力上限 2400，不会有 5 位）。
    """
    t = text.strip().rstrip('+十').strip()
    if '/' in t:
        head = t.split('/')[0]
        return (int(head), True) if head.isdigit() else None
    if not t.isdigit():
        return None
    if len(t) < 5:
        return int(t), False
    if t[-4] == '1' and t[-3:] != '000' and 1 <= len(t) - 4 <= 3:
        return int(t[:-4]), True
    if len(t) >= 6 and t[-5] == '1' and t[-4:] == '1000' and 1 <= len(t) - 5 <= 3:
        return int(t[:-5]), True
    return None


def parse_resource_bar(ocr_items: list[OcrMatchResult],
                       ticket_leading: bool = False) -> ResourceBarReadings:
    """按指定模式解析顶栏识别结果。ocr_items 是整区识别的文字和位置（全图坐标）。"""
    seq: list[tuple[int, int, bool]] = []
    for item in ocr_items:
        cleaned = _clean_number(item.data or '')
        if cleaned is not None:
            seq.append((int(item.x), cleaned[0], cleaned[1]))
    seq.sort()
    if ticket_leading:
        return _parse_strict(seq)
    return _parse_wide(seq)


def _parse_strict(seq: list[tuple[int, int, bool]]) -> ResourceBarReadings:
    """严的模式：从右往左数。带斜杠的数不到两个时整条不采信。"""
    slashed = [i for i, s in enumerate(seq) if s[2]]
    if len(slashed) < 2:
        return ResourceBarReadings()
    power_idx, ticket_idx = slashed[-1], slashed[-2]
    power_x, power, _ = seq[power_idx]
    prev = seq[power_idx - 1]
    reserve = prev[1] if power_idx - 1 > ticket_idx and not prev[2] else 0
    return ResourceBarReadings(power=power, reserve=reserve, ticket=seq[ticket_idx][1], power_x=power_x)


def _parse_wide(seq: list[tuple[int, int, bool]]) -> ResourceBarReadings:
    """宽的模式：第一个带斜杠的数是开拓力。找不到时整条不采信。"""
    for i, (x, num, slashed) in enumerate(seq):
        if not slashed:
            continue
        prev = seq[i - 1] if i >= 1 else None
        reserve = prev[1] if prev is not None and not prev[2] else 0
        next_is_slashed = i + 1 < len(seq) and seq[i + 1][2]
        immersifier = seq[i + 1][1] if next_is_slashed else None
        return ResourceBarReadings(power=num, reserve=reserve, immersifier=immersifier, power_x=x)
    return ResourceBarReadings()


def read_resource_bar(ctx: SrContext, screen: MatLike, screen_name: str,
                      ticket_leading: bool = False) -> ResourceBarReadings | None:
    """读一个画面顶栏的「顶栏-资源条」：裁剪、整区识别、按指定模式解析。

    画面没建这一区时返回 None（区别于「识别到了但没读出数」的全 None 读数）。
    """
    area: ScreenArea | None = ctx.screen_loader.get_area(screen_name, TOP_BAR_AREA_NAME)
    if area is None:
        return None
    rect: Rect = area.rect
    ocr_items = ctx.ocr_service.get_ocr_result_list(screen, rect=rect, crop_first=True)
    return parse_resource_bar(ocr_items, ticket_leading=ticket_leading)


def parse_deep_immersifier_count(ocr_items: list[OcrMatchResult]) -> int | None:
    """从「持有深度沉浸器 N」这一行的识别结果里取 N。

    认两种样子。文字和数字各是一条：先找文字和「持有深度沉浸器」最像的那一条（相似度 0.5），
    再取它右边、和它在同一行的第一个纯数字条目（带杂字的不取）。文字和数字连成一条：
    取那条文字里「持有深度沉浸器」后面紧跟的纯数字（带杂字的不取）。两种都不是时返回 None。
    """
    label_item: OcrMatchResult | None = None
    for item in ocr_items:
        text = (item.data or '').strip()
        if str_utils.find_by_lcs(DEEP_IMMERSIFIER_LABEL, text, percent=0.5):
            label_item = item
            break
    if label_item is None:
        return None
    for item in sorted(ocr_items, key=lambda i: int(i.x)):
        text = (item.data or '').strip()
        if not text.isdigit():
            continue
        if int(item.x) <= int(label_item.x):
            continue
        if abs(item.y + item.h / 2 - (label_item.y + label_item.h / 2)) > SAME_ROW_MAX_OFFSET_Y:
            continue
        return int(text)
    label_text = (label_item.data or '').strip()
    idx = label_text.find(DEEP_IMMERSIFIER_LABEL)
    if idx >= 0:
        tail = label_text[idx + len(DEEP_IMMERSIFIER_LABEL):].strip()
        if tail.isdigit():
            return int(tail)
    return None


def parse_slashed_count(ocr_items: list[OcrMatchResult]) -> tuple[int, int | None] | None:
    """从「N/M」这样的识别结果里取 (N, M)。

    取第一条「纯数字、斜杠、纯数字」的文字。斜杠丢了（认成纯数字）、或者一条都不是，返回 None;
    这时调用方重读,读不出就不往下走,不猜。斜杠在但 M 没认出来时返回 (N, None)。
    """
    for item in ocr_items:
        text = (item.data or '').strip()
        if '/' not in text:
            continue
        head, _, tail = text.partition('/')
        if not head.strip().isdigit():
            continue
        limit = int(tail.strip()) if tail.strip().isdigit() else None
        return int(head.strip()), limit
    return None
