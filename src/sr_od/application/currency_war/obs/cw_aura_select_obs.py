"""货币战争 主角光环选择画面的读法:左右两张光环卡的名字 + 光环卡中心 + 预览槽拖拽源点 + 中央主角槽角色 + 选中态 + 右下角持有金币。
入口是 :func:`read_aura_select_frame`(认一遍):左右两卡各读一次、逐格归一一次,中央主角槽先判有没有卡、有卡认身份。
光环名要归一成名单(``SPOT_LIGHTS``)里的规范名:读错一个字的名字归回原名,下游按名字查效果才查得到;
认不出的格(读不到字,或读到的字过不了归一门)逐格结果里 ``canon`` 是 ``CANDIDATE_UNKNOWN`` 标记,
名单照读,写状态在 ``observe_aura_select_screen``。左右两槽独立解析,重复名合法,不做同名冲突降级。
全项目只有 ``observe_aura_select_screen`` 调本模块(画面 op 与画面观察器都走那一个函数)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import cv2

from sr_od.application.currency_war.kernel.cw_game_state import (
    CANDIDATE_UNKNOWN,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SLOT_APPROX,
    SLOT_EXACT,
    SLOT_UNKNOWN,
    SlotResolve,
    _area_rect,
    _ocr,
    lcs_resolve_strict,
    resolve_slot_texts,
)
from sr_od.application.currency_war.obs.cw_identity_obs import (
    ensure_portrait_templates,
    identify_slots,
)
from sr_od.application.currency_war.obs.cw_observation import read_gold_opt
from sr_od.context.frame_source import frame_is_live
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from sr_od.context.sr_context import SrContext

#: 主角光环选择画面名(cw_aura_select.yml 的 screen_name)。
AURA_SELECT_SCREEN: str = '货币战争-主角光环选择'
#: 入口门/判效共用的标题识别标志(判效另一条 = 回到备战家族画面,走框架画面判定,归画面 op 用)。
A_TITLE: str = '标识-主角光环标题'
#: 左右两张光环卡的卡面区(名字 = 卡内文本条按 y 排序交 :func:`resolve_slot_texts` 定名)。
A_CARD_L: str = '卡-左光环'
A_CARD_R: str = '卡-右光环'
#: 中央主角槽(拖角色入此槽 = 选定本轮主角;槽里显示的头像 = 本轮选定的角色)。
A_CENTER_SLOT: str = '槽-中央主角槽'
#: 选中态的两个读区:横幅(显示第一个没满足的条件;主角和光环都选了才消失)与帽子射向
#: 被选中卡的那段光束(左右各一区)。
A_SELECT_STATE: str = '读区-选择状态'
A_BEAM_L: str = '读区-左光束'
A_BEAM_R: str = '读区-右光束'
#: 右下角「持有 N」的两个读区:金币图标搜索框与数字区(名字与备战画面档同名,挂本画面档)。
#: 金币条整条随预览区布局移位(6 格后排档图标在 x≈1306..1354,7/9 格档右移到 x≈1456..1504),
#: 搜索框罩住两种位置,模板匹配自动定位;数字区右界罩到 7/9 档条位。
A_GOLD_ICON: str = '标识-金币图案'
A_GOLD: str = '文本-金币数'

#: 本画面金币图标模板缩放尺寸:同一张官方画布,本画面图标渲染比备战小(备战 58,
#: 本画面实测 41..45 都能匹配上,43 的两侧余量最大),读链用备战同一条、只换尺寸。
AURA_GOLD_ICON_SIZE: tuple[int, int] = (43, 43)

#: 光束判定:读区里灰度超过 :data:`AURA_BEAM_GRAY_GATE` 的像素占比超过
#: :data:`AURA_BEAM_BRIGHT_RATIO_THR` = 这张卡被选中。
#: 阈值取存档帧两簇之间:未选中 0.000~0.005、选中 0.863~0.874。
AURA_BEAM_GRAY_GATE: int = 165
AURA_BEAM_BRIGHT_RATIO_THR: float = 0.30

#: 光环域标准注册表名(82 条 SpotLight.name,plaza 官方口径镜像,观察标准化门适用)。
_AURA_NAMES: list[str] = [x.name for x in _CW.spot_lights]
#: LCS 相似解析阈值/歧义分差(0.75/0.15,值同 cw_screen_bookcard)。
#: 注册表 4-6 字名为主,1 字误读 4 字名恰过阈。
AURA_LCS_THRESHOLD: float = 0.75
AURA_LCS_AMBIGUITY_MARGIN: float = 0.15

# —— 预览槽拖拽源点排表(坐标来源 = 画面档槽位 area「前排-N/后排-N」,矩形中心 = 卡片中部)——
# 产点不做现算偏移:框歪了改档,不在读法里补
# 预览排键。
ROW_FRONT: str = 'front'
ROW_BACK: str = 'back'
#: 前排槽位档 area 前缀(恒四格)。
_FRONT_AREA_PREFIX: str = '前排-'
#: 前排格数(部署布局固定结构:前排恒 4)。
FRONT_SLOT_COUNT: int = 4
#: 后台格数 → 槽位档 area 前缀(格数取 game state ``back_layout``)。
_BACK_PREFIX_BY_COUNT: dict[int, str] = {
    6: '后排-', 7: '后排7槽-', 8: '后排8槽-', 9: '后排9槽-',
}

# —— 中央主角槽 ——
#: 槽占用判定:槽心 ± 本值像素窗的灰度标准差 > :data:`CENTER_SLOT_OCCUPY_STD_THR` = 槽里有卡。
#: 窗取 40:槽框约 116×119,窗四边离亮框线都在 11 像素以上,框线进窗会顶高空槽标准差。
CENTER_SLOT_OCCUPY_HALF: int = 40
#: 槽占用判定阈值 = 空槽与有卡两簇标准差的中点(存档帧实测:空槽 3.1~3.3、有卡 61~70)。
#: 不用普通槽默认阈值:中央槽带发光装饰、卡面更大,两簇位置按它自己的实测定。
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
    #: 逐格归一结果(恒两项,左 = idx 0):认不出的格(读不到字,或读到的字过不了归一门)
    #: ``canon`` 是 ``CANDIDATE_UNKNOWN``;重复名合法,两格各归各的,不做同名冲突降级。
    resolved: list[SlotResolve] = field(default_factory=list)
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
    #: = 这一帧后排那一排的点位按对局状态里记的后排格数选档。假 = 传的是历史图、
    #: 没有对局上下文,或者对局状态里还没写过后排格数;这时给 agent 的结果里后排那一排是 None。
    #: 取值时机是本帧认一遍时。
    back_count_known: bool = False
    #: 右下角「持有 N」的金币数(刷新光环候选、买东西花的都是它)。图标不在常态位
    #: (被面板盖住/画面在过渡/数字不是纯数字/数值越界) = None,不猜、不补默认值。
    gold: int | None = None

    def _slot_canon(self, idx: int) -> str:
        """``idx`` 那格(0 = 左,1 = 右)归一后的规范名;认不出 = ''(与原字段同形,消费方零改动)。"""
        if idx >= len(self.resolved) or self.resolved[idx].tier == SLOT_UNKNOWN:
            return ''
        return self.resolved[idx].canon

    @property
    def aura_left(self) -> str:
        """左卡归一后的规范名;'' = 该槽两段皆不中(逐格标记见 ``resolved``)。重复名合法。"""
        return self._slot_canon(0)

    @property
    def aura_right(self) -> str:
        """右卡归一后的规范名;'' = 该槽两段皆不中(逐格标记见 ``resolved``)。重复名合法。"""
        return self._slot_canon(1)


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
    只按左区给值:右卡被选中的存档帧一张都没有,右区阈值没有实证——右卡被选中读出来也是 ``None``,与「没有卡被选中」不可区分。读区没建档 → ``None``。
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
    (中央槽裁片尺寸和星行位置都不同于备战席,不在数星标定范围内,不消费星级)。槽区域没建档 = ``(None, None)``。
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


def resolve_aura_name(name: str) -> SlotResolve:
    """一条光环卡名过归一门的逐格结果:
    ①形变归一(空白剥离)后注册表(``SPOT_LIGHTS``)精确命中 = ``exact``;
    ②不中 ``lcs_resolve_strict`` 相似匹配(下限 ``AURA_LCS_THRESHOLD`` ∧ 最高/次高分差
    ≥ ``AURA_LCS_AMBIGUITY_MARGIN``)= ``approx``;两段皆不中或歧义 = 认不出,原文回传。"""
    word = ''.join((name or '').split())
    if not word:
        return SlotResolve(canon=CANDIDATE_UNKNOWN, tier=SLOT_UNKNOWN)
    if word in _AURA_NAMES:
        return SlotResolve(canon=word, tier=SLOT_EXACT, raw=name)
    approx = lcs_resolve_strict(
        word, _AURA_NAMES,
        threshold=AURA_LCS_THRESHOLD,
        ambiguity_margin=AURA_LCS_AMBIGUITY_MARGIN)
    return SlotResolve(canon=approx or CANDIDATE_UNKNOWN,
                       tier=SLOT_APPROX if approx else SLOT_UNKNOWN, raw=name)


def standardize_aura_name(raw: str) -> str:
    """观察标准化门两段转换的字符串口(逐格结果见 :func:`resolve_aura_name`):
    两段皆不中 ∨ 歧义 = ''。"""
    resolved = resolve_aura_name(raw)
    return resolved.canon if resolved.tier != SLOT_UNKNOWN else ''


def read_aura_card_slots(ctx: SrContext, screen: MatLike) -> list[SlotResolve]:
    """左右两卡逐格读数(恒两项,左 = idx 0):卡内文本条按 y 中心升序逐条交
    :func:`resolve_aura_name`,按 :func:`resolve_slot_texts` 定名——逐条归一取首个
    过得去的(徽章被整张识别误检出的「口」「01」这类文本结构上过不了门,不顶掉真卡名);
    都过不去、拼起来能归一才算拼名;仍不中 = 认不出,原文留最靠上的一条(供失败诊断)。
    一条文本都没有 ∨ 区域没建档 = 认不出、原文空串。"""
    out: list[SlotResolve] = []
    for area_name in (A_CARD_L, A_CARD_R):
        rect: Rect | None = _area_rect(ctx, area_name, AURA_SELECT_SCREEN)
        items = sorted(_ocr(ctx, screen, rect),
                       key=lambda t: t.y + t.h // 2)
        texts = [(it.data or '').strip() for it in items]
        out.append(resolve_slot_texts(
            [t for t in texts if t], resolve_aura_name))
    return out


def read_aura_card_names(ctx: SrContext, screen: MatLike) -> tuple[str, str]:
    """左右两卡名字带读到的原文(空白剥离;读不到 = '');逐格定名与原文取舍的规则
    见 :func:`read_aura_card_slots`。供失败诊断与测试消费,写状态的链走
    ``read_aura_select_frame`` 的 ``resolved``。"""
    slots = read_aura_card_slots(ctx, screen)
    return slots[0].raw, slots[1].raw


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
    """后台格数(取 game state ``back_layout``):无对局上下文 / 未写 → 6 基线;
    >9 → 8 格超集(同 back_layout 域口径)。历史图不是正在跑的那一局,不看对局状态(按无对局上下文取 6 基线)。"""
    gs = game_state_from_ctx(ctx) if frame_is_live() else None
    count = gs.back_layout.value if gs is not None else None
    if count is None or count < 6:
        return 6
    if count > 9:
        return 8
    return count


def back_slot_count_known(ctx: SrContext) -> bool:
    """这一帧后排那一排的点位,是不是按这一局记下的后排格数选的档:实时帧、并且对局状态里记着后排格数才是真。
    其余是假,给 agent 的结果里后排那一排给 None。"""
    if not frame_is_live():
        return False
    gs = game_state_from_ctx(ctx)
    count = gs.back_layout.value if gs is not None else None
    return count is not None and count >= 6


def read_preview_slot_points(ctx: SrContext,
                             back_count: int | None = None
                             ) -> dict[str, list[tuple[int, int]]] | None:
    """预览卡拖拽源点产点(排表):键 'front'/'back',各键 = 排内槽位表(画面物理序从左到右),点 = 槽位档 area 矩形中心(卡片中部)。
    抓中部行:9 格档排两端卡顶部被左右光环卡面板盖住(面板下沿约 y=730),中部不受遮挡。
    back_count 缺省 / 未写 → 6 基线,>9 → 8 格超集;对应格数档没建档 = 读不出,不回退别的档(错档坐标会骑真实槽边界);前排缺任一格 ∨ 后台一格都没有 = None。"""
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


def read_aura_gold(ctx: SrContext, screen: MatLike) -> int | None:
    """右下角「持有 N」的金币数;读不到 → None。读法 = 备战 ``read_gold_opt`` 同一条链
    (带掩码模板找金币图标 → 硬币本体右缘往右只裁数字 → 放大识别 → 整串纯数字且在
    GOLD_MIN..GOLD_MAX 内才采),画面档区域挂本画面、模板缩放按本画面图标实测。
    金币条随预览区布局整条移位(两种条位),搜索框罩住两种位置由模板匹配定位。"""
    return read_gold_opt(ctx, screen, screen_name=AURA_SELECT_SCREEN,
                         icon_size=AURA_GOLD_ICON_SIZE)


def read_aura_select_frame(ctx: SrContext, screen: MatLike) -> AuraSelectFrameReading:
    """认一遍:从一张主角光环选择截图读出全部读数。
    不点击、不截图、不写状态——写状态在 ``observe_aura_select_screen``。
    """
    resolved = read_aura_card_slots(ctx, screen)
    center_occupied, center_char = read_center_slot(ctx, screen)
    return AuraSelectFrameReading(
        raw_left=resolved[0].raw, raw_right=resolved[1].raw,
        resolved=resolved,
        aura_centers=read_aura_centers(ctx),
        preview_points=read_preview_slot_points(ctx, back_slot_count(ctx)),
        back_count_known=back_slot_count_known(ctx),
        center_occupied=center_occupied, center_char=center_char,
        selected_slot=read_aura_selected_slot(ctx, screen),
        card_selected=read_aura_card_selected(ctx, screen),
        gold=read_aura_gold(ctx, screen))
