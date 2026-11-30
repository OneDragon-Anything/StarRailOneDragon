"""货币战争 幕后茶歇画面的读法:标题词面态 + 各选项的文字与点击框。

入口是 :func:`read_tea_break_frame`(认一遍):先按标题词面判态(首页「幕后茶歇」/ 分支「享用茶歇」),
再按态读选项——分支态在「读区-选项卡区」做 OCR、按纵向聚合;首页态在「读区-首页选项卡带」做 OCR、
按横向聚合成卡、再在卡上找按钮。全项目只有 ``observe_tea_break_screen``
(operations/cw_screen/cw_screen_tea_break_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

选项文字没有标准名单(随交互变),不做纠名。选项的点击框是 OCR item 的聚合包围盒(分支态 = 选项卡
包围盒,首页态 = 卡上按钮框),不是画面档区域——多选项列表下档区域中心会落到卡与卡之间。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

#: 幕后茶歇画面名。
TEA_BREAK_SCREEN: str = '货币战争-幕后茶歇'
#: 标题识别标志(两态共字建档锚「茶歇」;态细分靠词面)。
A_TITLE: str = '标识-茶歇标题'
#: 分支态选项卡读区 / 首页态双卡读带。
A_BRANCH_STRIP: str = '读区-选项卡区'
A_HOME_STRIP: str = '读区-首页选项卡带'
#: 确认钮(选卡后点它生效)。
A_CONFIRM: str = '按钮-确认'

#: 态词:首页双卡 / 分支选项 / 读缺。
KIND_HOME: str = 'home'
KIND_BRANCH: str = 'branch'
KIND_UNKNOWN: str = ''

#: 选项卡聚合阈值:分支态纵向列表相邻 item 中心 y 差 ≤ 该值归同卡
#: (卡内选项行距约 68,卡间隙实测 92-122;取 80 居中——两卡〔478→600 差 122 拆开〕/
#: 三卡〔518→610 差 92 拆开〕,100 会把茶歇对话两卡塌缩)。
BRANCH_MERGE_Y: int = 80
#: 首页双卡横向聚合阈值(卡宽约 390 间隙;双卡 x 中心 390/1537)。
HOME_MERGE_X: int = 400
#: 首页卡上按钮词面集(历史样本在案;无命中回落卡带内 y 最大短词 item)。
HOME_BUTTON_WORDS: tuple[str, ...] = ('摇一摇', '聊一聊')
#: 首页按钮回落形态:短词上限(字数),按钮词形。
HOME_BUTTON_FALLBACK_MAX_LEN: int = 4

#: 选项单元 = (选项文本, 点击框 (x1, y1, x2, y2))。
Unit = tuple[str, tuple[int, int, int, int]]


@dataclass
class TeaBreakFrameReading:
    """幕后茶歇一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        kind: 画面态——``KIND_HOME`` / ``KIND_BRANCH`` / ``KIND_UNKNOWN``(标题读缺)。
        units: 选项单元表(选项文本, 点击框),画面物理序;按 ``kind`` 读对应态,另一态不读。
            读缺 = 空表。
    """

    kind: str = KIND_UNKNOWN
    units: list[Unit] = field(default_factory=list)


def _area_rect(ctx: SrContext, area_name: str) -> Rect | None:
    """画面档区域的矩形;区域或画面没建档 = None(调用方显式处理,禁裸坐标)。"""
    si = ctx.screen_loader.get_screen(TEA_BREAK_SCREEN)
    if si is None:
        return None
    area = next((a for a in si.area_list if a.area_name == area_name), None)
    if area is None or area.pc_rect is None:
        return None
    return area.pc_rect


def read_title_kind(ctx: SrContext, screen: MatLike) -> str:
    """标题词面态判别:含「享用」= 分支;含「幕后」= 首页;都读缺 = ``KIND_UNKNOWN``。"""
    rect = _area_rect(ctx, A_TITLE)
    if rect is None:
        return KIND_UNKNOWN
    texts = ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect, crop_first=False)
    full = ''.join(t.data or '' for t in texts)
    if '享用' in full:
        return KIND_BRANCH
    if '幕后' in full:
        return KIND_HOME
    return KIND_UNKNOWN


def merge_items(items: list[OcrMatchResult], axis: str, threshold: int) -> list[Unit]:
    """读区 OCR item 聚合成选项单元。

    ``axis='y'``:纵向列表相邻 item 中心 y 差 ≤ ``threshold`` 归同卡(分支态);
    ``axis='x'``:横向双卡中心 x 差 ≤ ``threshold`` 归同卡(首页态)。
    单元文本 = 卡内 item 文本依序拼接(决策词面跨标题与效果行,聚合后全文可判);
    点击框 = 聚合包围盒。
    """
    pts = [it for it in items if (it.data or '').strip()]
    if axis == 'y':
        pts.sort(key=lambda t: t.y + t.h // 2)
    else:
        pts.sort(key=lambda t: t.x + t.w // 2)

    def _center(it: OcrMatchResult, ax: str) -> int:
        return ((it.y + it.h // 2) if ax == 'y' else (it.x + it.w // 2))

    groups: list[list[OcrMatchResult]] = []
    for it in pts:
        if (groups and _center(it, axis) - _center(groups[-1][-1], axis)
                <= threshold):
            groups[-1].append(it)
        else:
            groups.append([it])
    units: list[Unit] = []
    for grp in groups:
        text = ''.join(t.data or '' for t in grp)
        x1 = min(t.x for t in grp)
        y1 = min(t.y for t in grp)
        x2 = max(t.x + t.w for t in grp)
        y2 = max(t.y + t.h for t in grp)
        units.append((text, (x1, y1, x2, y2)))
    return units


def _read_items(ctx: SrContext, screen: MatLike, area_name: str) -> list[OcrMatchResult]:
    """读区 OCR(item 自带 rect);区域没建档 = 空表。"""
    rect = _area_rect(ctx, area_name)
    if rect is None:
        return []
    return ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect, crop_first=False)


def locate_home_button(card_items: list[OcrMatchResult]) -> OcrMatchResult | None:
    """首页卡上的按钮 item:词面集命中优先,回落 y 最大的短词 item(≤ :data:`HOME_BUTTON_FALLBACK_MAX_LEN` 字)。
    None = 该卡无按钮形态(单元不可点击,丢弃)。"""
    for it in card_items:
        text = it.data or ''
        if any(w in text for w in HOME_BUTTON_WORDS):
            return it
    words = [it for it in card_items
             if 0 < len((it.data or '').strip()) <= HOME_BUTTON_FALLBACK_MAX_LEN]
    if not words:
        return None
    return max(words, key=lambda t: t.y + t.h // 2)


def read_home_units(ctx: SrContext, screen: MatLike) -> list[Unit]:
    """首页态选项单元:卡聚合(文本 = 卡全文)+ 点击框 = 卡上按钮框。

    首页交互 = 点按钮进分支,卡体点击语义未实测不采用。按钮定位 = 卡 x 带内按钮词面命中 item;
    无命中回落该带 y 最大短词 item;全无 = 该卡单元丢弃(不可点击单元不上报,防点了没反应)。
    """
    items = _read_items(ctx, screen, A_HOME_STRIP)
    cards = merge_items(items, axis='x', threshold=HOME_MERGE_X)
    units: list[Unit] = []
    for text, box in cards:
        card_items = [it for it in items
                      if it.x + it.w // 2 >= box[0]
                      and it.x + it.w // 2 <= box[2]]
        button = locate_home_button(card_items)
        if button is not None:
            units.append((text, (button.x, button.y, button.x + button.w, button.y + button.h)))
    return units


def read_branch_units(ctx: SrContext, screen: MatLike) -> list[Unit]:
    """分支态选项单元:纵向聚合,点击框 = 选项卡包围盒(中心落卡体)。"""
    return merge_items(_read_items(ctx, screen, A_BRANCH_STRIP), axis='y',
                       threshold=BRANCH_MERGE_Y)


def read_tea_break_frame(ctx: SrContext, screen: MatLike) -> TeaBreakFrameReading:
    """认一遍:从一张幕后茶歇截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_tea_break_screen``。
    先判态,再按态读选项(另一态不读);态读缺 = 选项不读、空表。
    """
    kind = read_title_kind(ctx, screen)
    if kind == KIND_BRANCH:
        return TeaBreakFrameReading(kind=kind, units=read_branch_units(ctx, screen))
    if kind == KIND_HOME:
        return TeaBreakFrameReading(kind=kind, units=read_home_units(ctx, screen))
    return TeaBreakFrameReading(kind=KIND_UNKNOWN)
