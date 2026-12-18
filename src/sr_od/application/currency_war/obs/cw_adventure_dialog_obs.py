"""货币战争 茶歇对话画面的读法:两个子态 + 伙伴名 + 选项卡的选项 + 卡上确认钮。
画面来自幕后茶歇节点点「聊一聊」,与「货币战争-幕后茶歇」「货币战争-茶歇奖励」同一条流程。
入口 = read_adventure_dialog_frame(认一遍);两个子态靠「标识-对话箭头」在不在区分:
对话页(箭头在场)读伙伴卡名字,选项卡页(箭头不在场)读右侧选项卡。
每帧只读所在子态——对话气泡和选项卡画在同一块区域,气泡短句会被当成选项,所以不在对话页读选项卡。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

#: 茶歇对话画面名(assets/game_data/screen_info/cw_adventure_dialog.yml)。
ADVENTURE_DIALOG_SCREEN: str = '货币战争-茶歇对话'
#: 茶歇对话选项步画面名(assets/game_data/screen_info/cw_adventure_dialog_options.yml):
#: 同一对话屏的选项卡子态独立画面档(身份锚 = 玩家头像∧选项返回,与对话页箭头互斥);
#: 读带与读法共用本模块(布局同一画面,读区 rect 挂对话页档,跨两档有效)。
ADVENTURE_DIALOG_OPTIONS_SCREEN: str = '货币战争-茶歇对话-选项'
#: 对话页右下角的箭头模板(画面的识别标志;在不在 = 两个子态的分界;点它推进对话)。
A_ARROW: str = '标识-对话箭头'
#: 伙伴卡的名牌读带(名字在立绘下方)。
A_PARTNER_STRIP: str = '读区-伙伴卡区'
#: 选项卡的选项读带(右侧;对话页的对话气泡也画在这块区域里)。
A_CARD_STRIP: str = '读区-选项卡按钮区'
#: 卡上确认钮的识别域(点了选项卡以后才出现;钮的纵向位置随选中的卡浮动)。
A_CARD_CONFIRM: str = '按钮-卡上确认'

#: 伙伴名候选的字数范围(名牌是一句 2 到 6 个字的短名)。
PARTNER_NAME_LEN_MIN: int = 2
PARTNER_NAME_LEN_MAX: int = 6
#: 选项卡内各行之间的纵向聚合阈值(卡内标题行和说明行相距约 68 到 75 像素,卡与卡之间约 92;取 80 居中;
#: 与 ``obs/cw_tea_break_obs.BRANCH_MERGE_Y`` 同口径同值——卡形同构)。
CARD_MERGE_Y: int = 80
#: 选项卡首行的最长字数:首行是短标题,对话气泡的长句超过它,不收。
CARD_HEAD_MAX_LEN: int = 8
#: 卡上确认钮的词面,和「含这个词且不超过这个字数的文字 = 确认钮、不是选项内容」的字数上限。
CARD_CONFIRM_WORD: str = '确认'
CARD_CONFIRM_WORD_MAX_LEN: int = 4

#: 一张选项卡 = (卡内文字按行拼接, 这张卡各行文字识别框的包围盒 [x1, y1, x2, y2])。
CardUnit = tuple[str, tuple[int, int, int, int]]


@dataclass
class AdventureDialogFrameReading:
    """茶歇对话一帧的读数(认一遍的产物);坐标是 1920×1080 画面像素。
    给 agent 的那一份读不到时给 ``null``,见 ``architecture.md``「画面观察器」一节。
    arrow_on_screen: 对话箭头在不在:True = 对话页,False = 选项卡页(或两个子态都不是的过渡帧)。
    advance_point: 箭头的中心 (x, y),点它推进对话;区域没建档 = None。
    partner_name: 伙伴名(只在对话页读;读不到 / 不在对话页 = None)。
    card_options: 选项卡的选项,自上而下;不在选项卡页 / 一张都没读到 = 空表。
    """

    arrow_on_screen: bool = False
    advance_point: tuple[int, int] | None = None
    partner_name: str | None = None
    card_options: list[CardUnit] = field(default_factory=list)


def arrow_on_screen(ctx: SrContext, screen: MatLike) -> bool:
    """对话箭头在不在(画面 op 的 ``round_by_find_area(...).is_success`` 同义)。"""
    return screen_utils.find_area(
        ctx, screen, ADVENTURE_DIALOG_SCREEN, A_ARROW, crop_first=False) == FindAreaResultEnum.TRUE


def _read_items(ctx: SrContext, screen: MatLike, area_name: str) -> list[OcrMatchResult]:
    """读带 OCR(item 自带 rect);区域没建档 = 空表。"""
    rect = _area_rect(ctx, area_name, ADVENTURE_DIALOG_SCREEN)
    if rect is None:
        return []
    return ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect, crop_first=False)


def read_partner_name(ctx: SrContext, screen: MatLike) -> str | None:
    """伙伴名 OCR(读区-伙伴卡区):取带内 y 最小的中文短词 item(名牌在立绘下方,是带里最靠上的短词;
    存档帧 sr-od-test/screens/货币战争-茶歇对话/选择卡.webp 上名牌中心 y≈783);读不到 = None(report 跳写)。"""
    items = [it for it in _read_items(ctx, screen, A_PARTNER_STRIP)
             if (it.data or '').strip()]
    words = [it for it in items
             if PARTNER_NAME_LEN_MIN <= len(it.data.strip()) <= PARTNER_NAME_LEN_MAX]
    if not words:
        return None
    return min(words, key=lambda t: t.y + t.h // 2).data.strip()


def read_card_units(ctx: SrContext, screen: MatLike) -> list[CardUnit]:
    """选项卡的选项单元:y 聚合(阈值 CARD_MERGE_Y),文本 = 卡内 item 依序拼接,点击框 = 聚合包围盒(与茶歇分支态同口径)。
    两道过滤:①含「确认」的短词 item 剔除(卡上确认钮词面;不剔会把确认词拼进卡文本,决策的词面判断失真);
    ②首行超 CARD_HEAD_MAX_LEN 字的组丢弃(首行 = 短标题;对话气泡长句落进本读带,防箭头 miss 过渡帧把气泡误判成卡选项)。"""
    items = [it for it in _read_items(ctx, screen, A_CARD_STRIP)
             if (it.data or '').strip()
             and not (CARD_CONFIRM_WORD in (it.data or '').strip()
                      and len((it.data or '').strip()) <= CARD_CONFIRM_WORD_MAX_LEN)]
    items.sort(key=lambda t: t.y + t.h // 2)
    groups: list[list[OcrMatchResult]] = []
    for it in items:
        cy = it.y + it.h // 2
        if (groups and cy - (groups[-1][-1].y + groups[-1][-1].h // 2) <= CARD_MERGE_Y):
            groups[-1].append(it)
        else:
            groups.append([it])
    units: list[CardUnit] = []
    for grp in groups:
        head = (grp[0].data or '').strip()
        if len(head) > CARD_HEAD_MAX_LEN:
            continue   # 首行长句 = 对话气泡,非选项卡
        text = ''.join(t.data or '' for t in grp)
        box = (min(t.x for t in grp), min(t.y for t in grp),
               max(t.x + t.w for t in grp), max(t.y + t.h for t in grp))
        units.append((text, box))
    return units


def read_card_confirm_point(ctx: SrContext, screen: MatLike) -> Point | None:
    """卡上确认钮的中心,执行期现读:「按钮-卡上确认」识别域内含「确认」词面的 item rect 中心
    (钮 y 随选中卡浮动——非固定控件,常量不可行;只在点确认之前读一次)。
    区域没建档 / 没读到 = None。"""
    rect = _area_rect(ctx, A_CARD_CONFIRM, ADVENTURE_DIALOG_SCREEN)
    if rect is None:
        return None
    for it in ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect, crop_first=False):
        if CARD_CONFIRM_WORD in (it.data or ''):
            return Point(int(it.x + it.w // 2), int(it.y + it.h // 2))
    return None


def read_adventure_dialog_frame(ctx: SrContext, screen: MatLike) -> AdventureDialogFrameReading:
    """认一遍:从一张茶歇对话截图读出所在子态和它的内容;不点击、不截图、不写状态(写状态在 observe_adventure_dialog_screen)。
    箭头在场 = 对话页,读伙伴名、取箭头中心;不在场 = 读选项卡(读不到 = 空表,调用方按未在选项卡页处置)。
    """
    if arrow_on_screen(ctx, screen):
        rect = _area_rect(ctx, A_ARROW, ADVENTURE_DIALOG_SCREEN)
        return AdventureDialogFrameReading(
            arrow_on_screen=True,
            advance_point=None if rect is None else (rect.center.x, rect.center.y),
            partner_name=read_partner_name(ctx, screen))
    return AdventureDialogFrameReading(card_options=read_card_units(ctx, screen))
