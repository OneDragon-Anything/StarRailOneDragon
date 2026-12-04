"""货币战争 主角光环选择画面的读法:左右两张光环卡的名字 + 光环卡中心 + 预览槽拖拽源点
+ 中央主角槽里显示的角色 + 选中态(哪张卡被选中、有没有卡被选中)。

入口是 :func:`read_aura_select_frame`(认一遍):左右两卡名各读一次、各归一一次,光环卡中心与
预览槽拖拽源点从画面档取(槽位 area「前排-N/后排-N」,备战部署同款命名),中央主角槽
先判有没有卡、有卡认身份,再读两个选中态。全项目只有 ``observe_aura_select_screen``
(operations/cw_screen/cw_screen_aura_select_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

光环名要归一成名单(``SPOT_LIGHTS``)里的规范名(规范 = screens/op-layer.md §1.1 观察标准化门):
读错一个字的名字归回原名,下游按名字查效果才查得到;对不上名单 = 该槽归一失败,调用方据此判
这一帧观察失败、什么都不写。左右两槽独立解析,重复名合法(两个独立展示槽,不是互斥候选集)。

卡名从哪读、怎么归一、拖拽源点怎么产,只在这里有一份(画面档的区域「卡-左光环」「卡-右光环」)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2

from sr_od.application.currency_war.data.cw_spot_lights import SPOT_LIGHTS
from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    lcs_resolve_strict,
)
from sr_od.application.currency_war.obs.cw_identity_obs import (
    ensure_portrait_templates,
    identify_slots,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from sr_od.context.sr_context import SrContext

#: 主角光环选择画面名(cw_aura_select.yml 的 screen_name)。
AURA_SELECT_SCREEN: str = '货币战争-主角光环选择'
#: 入口门/判效共用的标题识别标志(判效另一条 = 回到备战家族画面,走框架画面判定,归画面 op 用)。
A_TITLE: str = '标识-主角光环标题'
#: 左右两张光环卡的卡面区(名字 = 卡内最靠上的文本条)。
A_CARD_L: str = '卡-左光环'
A_CARD_R: str = '卡-右光环'
#: 中央主角槽(拖角色入此槽 = 选定本轮主角;槽里显示的头像 = 本轮选定的角色)。
A_CENTER_SLOT: str = '槽-中央主角槽'
#: 选中态的两个读区:横幅(显示第一个没满足的条件;主角和光环都选了才消失)与帽子射向
#: 被选中卡的那段光束(左右各一区)。
A_SELECT_STATE: str = '读区-选择状态'
A_BEAM_L: str = '读区-左光束'
A_BEAM_R: str = '读区-右光束'

#: 光束判定:读区里灰度超过 :data:`AURA_BEAM_GRAY_GATE` 的像素占比超过
#: :data:`AURA_BEAM_BRIGHT_RATIO_THR` = 这张卡被选中。两簇离得远——存档帧
#: (sr-od-test/screens/货币战争-主角光环选择/,用例在 obs/test_cw_aura_select_obs.py)
#: 左区未选中 0.000~0.005、左卡选中 0.863~0.874,阈值取两簇之间。
AURA_BEAM_GRAY_GATE: int = 165
AURA_BEAM_BRIGHT_RATIO_THR: float = 0.30

#: 光环域标准注册表名(82 条 SpotLight.name,plaza 官方口径镜像;
#: 观察标准化门适用,design §2.8)。
_AURA_NAMES: list[str] = [x.name for x in SPOT_LIGHTS]
#: LCS 相似解析阈值/歧义分差(值沿 cw_screen_bookcard 同款先例 0.75/0.15;
#: 注册表 4-6 字名为主,1 字误读 4 字名恰过阈)。
AURA_LCS_THRESHOLD: float = 0.75
AURA_LCS_AMBIGUITY_MARGIN: float = 0.15

# —— 预览槽拖拽源点(排表;坐标来源 = 画面档槽位 area「前排-N/后排-N」,
#    备战部署同款命名;矩形按存档帧上的卡片边界标定,矩形中心 = 卡片中部。
#    产点不做任何现算偏移:框歪了改档,不在读法里补)——
#: 预览排键。
ROW_FRONT: str = 'front'
ROW_BACK: str = 'back'
#: 前排槽位档 area 前缀(恒四格)。
_FRONT_AREA_PREFIX: str = '前排-'
#: 前排格数(部署布局固定结构:前排恒 4)。
FRONT_SLOT_COUNT: int = 4
#: 后台格数 → 槽位档 area 前缀(备战同款四档命名;格数取 game state
#: ``back_layout``)。
_BACK_PREFIX_BY_COUNT: dict[int, str] = {
    6: '后排-', 7: '后排7槽-', 8: '后排8槽-', 9: '后排9槽-',
}

# —— 中央主角槽(拖角色入此槽 = 选定本轮主角;槽里显示的头像 = 本轮选定的角色)——
#: 槽占用判定:槽心 ± 本值像素窗的灰度标准差 > :data:`CENTER_SLOT_OCCUPY_STD_THR` = 槽里有卡。
#: 窗取 40:槽框约 116×119,窗落在槽内、四边离框线都在 11 像素以上——框线是亮边,
#: 进窗会把空槽的标准差顶高。
CENTER_SLOT_OCCUPY_HALF: int = 40
#: 槽占用判定阈值 = 空槽与有卡两簇标准差的中点(存档帧实测:空槽 3.1~3.3、
#: 有卡 61~70)。不用普通槽的默认阈值:中央槽带发光装饰、卡面也比普通槽大,
#: 两簇的位置要按它自己的实测来定。
CENTER_SLOT_OCCUPY_STD_THR: float = 32.0
#: 中央槽身份识别门槛(SIFT 内点;实机帧那刻夏 19 内点稳命中,空槽不出假设)。
_CENTER_SLOT_MIN_INLIERS: int = 10


@dataclass
class AuraSelectFrameReading:
    """主角光环选择一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的名字给空串;光环卡中心取不出(档 area 缺失)是 ``None``,不伪造。
    """

    #: 左右两卡名字带读到的原文(空白剥离;读不到 = '')。给失败帧的 agent 结果用。
    raw_left: str = ''
    raw_right: str = ''
    #: 归一成名单规范名以后的左右两卡名;'' = 该槽两段皆不中。两槽独立解析,重复名合法。
    aura_left: str = ''
    aura_right: str = ''
    #: 光环卡中心 (x, y),画面物理序(左, 右);档 area 缺失 = None。
    aura_centers: list[tuple[int, int]] | None = None
    #: 预览卡拖拽源点排表(键 'front'/'back',各键 = 排内槽位表,产点 = 槽位档
    #: 矩形中心);槽位档缺失 = None。
    preview_points: dict[str, list[tuple[int, int]]] | None = None
    #: 中央主角槽占用判定:True = 槽里有卡;False = 空槽;None = 槽区域没建档。
    center_occupied: bool | None = None
    #: 中央主角槽里的角色规范名(本轮选定主角)。空槽 / 没认出来 / 没建档 = None。
    center_char: str | None = None
    #: 哪张卡被选中:1 = 左卡;None = 没有卡被选中、右卡被选中(这一版读不出右卡)、
    #: 或光束读区没建档。
    selected_slot: int | None = None
    #: 有没有卡被选中(看横幅文字);横幅读区没建档 = None。
    card_selected: bool | None = None


def beam_bright_ratio(screen: MatLike, rect: Rect) -> float | None:
    """光束读区里亮像素(灰度超过 :data:`AURA_BEAM_GRAY_GATE`)的占比。纯计算;
    ``screen`` = RGB 画面;读区裁出来没有像素(越界)= ``None``。"""
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    return float((gray > AURA_BEAM_GRAY_GATE).mean())


def read_aura_selected_slot(ctx: SrContext, screen: MatLike) -> int | None:
    """哪张卡被选中:左光束读区的亮像素占比超阈 → 1(左卡被选中);其余 ``None``。

    右光束读区一并建档,但这一版只按左区给值:右卡被选中的存档帧一张都没有,右区的
    阈值没有实证——右卡被选中现在和「没有卡被选中」读出来都是 ``None``,给值留待后续迭代。
    读区没建档 → ``None``。
    """
    rect = _area_rect(ctx, A_BEAM_L, AURA_SELECT_SCREEN)
    if rect is None:
        return None
    ratio = beam_bright_ratio(screen, rect)
    return 1 if ratio is not None and ratio > AURA_BEAM_BRIGHT_RATIO_THR else None


def read_aura_card_selected(ctx: SrContext, screen: MatLike) -> bool | None:
    """有没有卡被选中:看横幅(「读区-选择状态」)的文字。

    横幅显示的是第一个没满足的条件,主角和光环都选了才消失:含「光环」= 还没有卡被选中
    → False;读出了字但不含「光环」(主角还没选、光环已选)→ True;横幅整条消失、文字读成空
    → True;读区没建档 → None(档缺口不当成横幅消失)。
    """
    rect = _area_rect(ctx, A_SELECT_STATE, AURA_SELECT_SCREEN)
    if rect is None:
        return None
    text = ''.join((it.data or '') for it in _ocr(ctx, screen, rect))
    return '光环' not in text


def center_slot_occupied(screen: MatLike, rect: Rect) -> bool:
    """中央主角槽里有没有卡:槽心 ± :data:`CENTER_SLOT_OCCUPY_HALF` 窗的灰度标准差
    过 :data:`CENTER_SLOT_OCCUPY_STD_THR`。纯计算。``screen`` = RGB 画面。"""
    cx, cy = int(rect.center.x), int(rect.center.y)
    h = CENTER_SLOT_OCCUPY_HALF
    crop = screen[cy - h:cy + h, cx - h:cx + h]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    return float(gray.std()) > CENTER_SLOT_OCCUPY_STD_THR


def read_center_slot(ctx: SrContext, screen: MatLike) -> tuple[bool | None, str | None]:
    """中央主角槽:先判有没有卡,有卡再认身份 → ``(占用, 角色规范名)``。

    认身份走备战认角色的同一条链(SIFT 对脸库,``identify_slots``);只认身份不读星级
    (槽框下沿的金边会被数成星,星级在这里不是要读的信息)。槽区域没建档 = ``(None, None)``。
    """
    rect = _area_rect(ctx, A_CENTER_SLOT, AURA_SELECT_SCREEN)
    if rect is None:
        return None, None
    if not center_slot_occupied(screen, rect):
        return False, None
    templates = ensure_portrait_templates(ctx)
    if templates is None:
        return True, None
    hits = identify_slots(screen, templates, [(1, rect)], row='',
                          min_inliers=_CENTER_SLOT_MIN_INLIERS)
    return True, (hits[0][1].char_id if hits else None)


def standardize_aura_name(raw: str) -> str:
    """观察标准化门两段转换:①形变归一(空白剥离)后注册表精确匹配;
    ②不中 ``lcs_resolve_strict`` 相似匹配(次高分差拒判);两段皆不中 ∨ 歧义 =
    转换失败返回 ''(调用方观察失败早退,禁带病上报)。"""
    word = ''.join((raw or '').split())
    if not word:
        return ''
    if word in _AURA_NAMES:
        return word
    return lcs_resolve_strict(
        word, _AURA_NAMES,
        threshold=AURA_LCS_THRESHOLD,
        ambiguity_margin=AURA_LCS_AMBIGUITY_MARGIN)


def read_aura_card_names(ctx: SrContext, screen: MatLike) -> tuple[str, str]:
    """左右两卡名字带 OCR → (左卡原文, 右卡原文)(空白剥离;读不到 = '')。

    卡 area 内取 y 最小 item(图标无文本,名字 = 卡内首个文本 item;效果全文在
    名字带之下,帧证 205441);区域没建档 = ''。
    """
    out: list[str] = []
    for area_name in (A_CARD_L, A_CARD_R):
        rect: Rect | None = _area_rect(ctx, area_name, AURA_SELECT_SCREEN)
        items = [it for it in _ocr(ctx, screen, rect)
                 if (it.data or '').strip()]
        top = min(items, key=lambda t: t.y + t.h // 2) if items else None
        out.append('' if top is None else (top.data or '').strip())
    return out[0], out[1]


def read_aura_centers(ctx: SrContext) -> list[tuple[int, int]] | None:
    """光环卡中心(档 area 中心,左 = idx 0;位置固定仍须上报,商店五槽位先例);
    任一 area 缺失 = None(调用方观察失败早退)。"""
    si = ctx.screen_loader.get_screen(AURA_SELECT_SCREEN)
    if si is None:
        return None
    centers: list[tuple[int, int]] = []
    for name in (A_CARD_L, A_CARD_R):
        area = next((a for a in si.area_list
                     if a.area_name == name), None)
        if area is None or area.pc_rect is None:
            return None
        c = area.pc_rect.center
        centers.append((int(c.x), int(c.y)))
    return centers


def back_slot_count(ctx: SrContext) -> int:
    """后台格数(game state ``back_layout``,备战三信号裁决随时更新):
    无对局上下文 / 未写 → 6 基线(开局种子同值);>9 → 8 格超集,
    同 back_layout 域口径。"""
    gs = game_state_from_ctx(ctx)
    count = gs.back_layout.value if gs is not None else None
    if count is None or count < 6:
        return 6
    if count > 9:
        return 8
    return count


def read_preview_slot_points(ctx: SrContext,
                             back_count: int | None = None
                             ) -> dict[str, list[tuple[int, int]]] | None:
    """预览卡拖拽源点产点(排表):槽位档 area 中心(卡片中部)。

    抓点取卡片中部这一行:9 格档排两端卡的顶部被左右光环卡面板盖住(面板
    下沿约 y=730),中部行不受遮挡。面板只画在卡上面、点击判定区仍是整卡,
    实机从被盖的顶部行也能抓起——中部是稳妥取法,不是唯一可行行。

    排键 'front'/'back',各键 = 排内槽位表(画面物理序从左到右;拖拽决策
    按「前后台下标」寻址,同备战部署口径)。后台格数 = ``back_count``
    (调用方取自 :func:`back_slot_count`;缺省 6 基线,>9 → 8 格超集),
    据此选后台布局档前缀(备战同款「后排/后排7槽/后排8槽/后排9槽」)——
    该格数档没建档 = 读不出,不回退别的档(错档坐标会骑真实槽边界,
    备战基线骑界事故同款)。前排读「前排-1..4」须全在(恒四格);后台读
    「<前缀>1..N」逐格读到缺档为止。前排缺任一格 ∨ 后台一格都没有
    = None(调用方观察失败早退)。给 agent 的坐标走 analyze_screen
    extras(同源同帧),不进对局状态。"""
    if back_count is None or back_count < 6:
        back_count = 6
    elif back_count > 9:
        back_count = 8
    back_prefix = _BACK_PREFIX_BY_COUNT[back_count]
    out: dict[str, list[tuple[int, int]]] = {}
    for row, area_prefix in ((ROW_FRONT, _FRONT_AREA_PREFIX),
                             (ROW_BACK, back_prefix)):
        pts: list[tuple[int, int]] = []
        for i in range(1, 10):
            rect = _area_rect(ctx, f'{area_prefix}{i}', AURA_SELECT_SCREEN)
            if rect is None:
                break
            c = rect.center
            pts.append((int(c.x), int(c.y)))
            if row == ROW_FRONT and i == FRONT_SLOT_COUNT:
                break
        if (row == ROW_FRONT and len(pts) != FRONT_SLOT_COUNT) or not pts:
            return None
        out[row] = pts
    return out


def read_aura_select_frame(ctx: SrContext, screen: MatLike) -> AuraSelectFrameReading:
    """认一遍:从一张主角光环选择截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_aura_select_screen``。
    左右两卡名在同一帧上读、各自过标准化门;光环卡中心与预览槽拖拽源点
    从画面档取;中央主角槽判占用、有卡认身份;最后读两个选中态。
    """
    raw_left, raw_right = read_aura_card_names(ctx, screen)
    center_occupied, center_char = read_center_slot(ctx, screen)
    return AuraSelectFrameReading(
        raw_left=raw_left, raw_right=raw_right,
        aura_left=standardize_aura_name(raw_left),
        aura_right=standardize_aura_name(raw_right),
        aura_centers=read_aura_centers(ctx),
        preview_points=read_preview_slot_points(ctx, back_slot_count(ctx)),
        center_occupied=center_occupied, center_char=center_char,
        selected_slot=read_aura_selected_slot(ctx, screen),
        card_selected=read_aura_card_selected(ctx, screen))
