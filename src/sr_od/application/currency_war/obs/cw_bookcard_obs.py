"""货币战争 星徽秘典弹窗画面的读法:四个卡位逐格读阵营名。
入口 = read_bookcard_frame(认一遍):全屏 OCR 找「X星徽」卡名、去后缀,按建档卡区(星徽卡-1..4)对位,
每个卡位分到的文字逐条过归一门纠成羁绊注册表(trait_by_name)规范名,认不出的格写认不出标记,
不再连坐其它格;四选一是互斥屏,多格归到同一个名字按同名冲突降级。格号恒等于卡位。
点卡即选不可逆,禁猜。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import CANDIDATE_UNKNOWN
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SLOT_APPROX,
    SLOT_EXACT,
    SLOT_UNKNOWN,
    SlotResolve,
    _area_rect,
    demote_duplicate_slots,
    lcs_resolve_strict,
    place_by_area,
    resolve_slot_texts,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 星徽秘典弹窗画面名。
BOOKCARD_SCREEN: str = '货币战争-星徽秘典弹窗'
#: 入口门 / 落地复查共用的画面识别标志。
BOOKCARD_MARK: str = '标识-星徽秘典'
#: 四张卡的建档 area(画面物理序,左 → 右)。
CARD_AREAS: tuple[str, ...] = ('星徽卡-1', '星徽卡-2', '星徽卡-3', '星徽卡-4')

#: trait_by_name 注册表键集定序列表(观察标准化门第二段 LCS 兜底的遍历域;
#: sorted 定序保证同分取注册表序首个,确定性不随 dict 迭代序漂移)。
FACTION_NAMES: list[str] = sorted(_CW.trait_by_name)
#: 第二段 LCS 相似阈值(LCS 占比,相对注册表名长度):注册表里有一字之差的共享词素族,
#: 降阈值 = 放行邻项错配,而点卡即选不可逆。
FACTION_LCS_THRESHOLD: float = 0.75
#: 歧义拒判分差(与阈值同量纲):过阈值的最高分与次高分之差低于本值 = 注册表内歧义不可分辨,
#: 转换失败,禁直接取最高分(单字误读可对两名同分,近分必有误读,禁猜)。
FACTION_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class BookcardFrameReading:
    """星徽秘典弹窗一帧的读数(认一遍的产物);坐标是 1920×1080 画面上的像素。

    「星徽卡-N」区没建档(配置问题)时 ``resolved`` 等列表都是空。
    """

    #: 四个卡位的逐格归一结果(同名冲突降级后——互斥屏,多格归到同一个名字按
    #: ``demote_duplicate_slots`` 降级),下标 = 卡位 - 1;整格没读到字的卡位
    #: ``canon`` 是 ``CANDIDATE_UNKNOWN``、``raw`` 是空串。
    resolved: list[SlotResolve] = field(default_factory=list)
    #: 每卡位的点击点横向(左→右):读到字的格 = 分到的第一条文字中心,没读到字的格 = 卡区中心;
    #: 与 ``resolved`` 同下标。纵向不在读数里(恒 = 本卡位「星徽卡-N」建档中心 y,看观察器)。
    click_x: list[int] = field(default_factory=list)

    @property
    def areas_missing(self) -> bool:
        """「星徽卡-N」区域没建档(配置问题):没有格可对位,名单没有格可写。"""
        return not self.resolved

    @property
    def cards_unread(self) -> bool:
        """一张卡的名字都没读到(全屏 OCR 没找到任何「X星徽」)。"""
        return bool(self.resolved) and not any(r.raw for r in self.resolved)

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """读不出名单名字的格位(1 基卡位 = 下标 + 1):对不上名单,或整格没读到字。"""
        return tuple(i for i, r in enumerate(self.resolved, 1)
                     if r.tier == SLOT_UNKNOWN)


def read_card_factions(ctx: SrContext, screen: MatLike) -> list[tuple[str, int]]:
    """全屏 OCR 找「X星徽」卡名 → ``[(去掉「星徽」后缀的名字, x 中心)]`` 左 → 右。

    名字此时还是画面上的原样(没过标准化门)。
    """
    ocr = ctx.ocr_service.get_ocr_result_list(screen, crop_first=False)
    cards: list[tuple[str, int]] = []
    for o in ocr:
        t = (o.data or '').strip()
        if t.endswith('星徽') and len(t) > 2:
            cards.append((t[:-2], o.x + o.w // 2))
    cards.sort(key=lambda c: c[1])
    return cards


def standardize_faction(name: str) -> str:
    """观察标准化门:画面上的阵营名 → 羁绊注册表规范名。两段转换:①精确命中 trait_by_name;
    ②不中再 LCS 相似(阈值 FACTION_LCS_THRESHOLD ∧ 最高分与次高分差 ≥ FACTION_LCS_AMBIGUITY_MARGIN,
    分差过近 = 注册表内歧义不可分辨,禁直接取最高分);两段皆不中或歧义 = 转换失败,返回 ''。
    """
    word = (name or '').strip()
    if not word:
        return ''
    if word in _CW.trait_by_name:
        return word
    return lcs_resolve_strict(
        word, FACTION_NAMES,
        threshold=FACTION_LCS_THRESHOLD,
        ambiguity_margin=FACTION_LCS_AMBIGUITY_MARGIN)


def resolve_faction_name(name: str) -> SlotResolve:
    """一条阵营名过归一门的逐格结果:
    ①精确命中羁绊注册表(``trait_by_name``)= ``exact``;
    ②不中再做最长公共子序列匹配(阈值 ``FACTION_LCS_THRESHOLD``,且最高分与次高分之差 ≥
    ``FACTION_LCS_AMBIGUITY_MARGIN``)= ``approx``;两段都不中或歧义 = 认不出。"""
    word = (name or '').strip()
    if word in _CW.trait_by_name:
        return SlotResolve(canon=word, tier=SLOT_EXACT, raw=name)
    approx = standardize_faction(name)
    return SlotResolve(canon=approx or CANDIDATE_UNKNOWN,
                       tier=SLOT_APPROX if approx else SLOT_UNKNOWN, raw=name)


def _card_area_centers_x(ctx: SrContext) -> list[int] | None:
    """四个卡位卡区中心的横向坐标(左→右,下标 = 卡位 - 1,取值时机 = 调用时由画面档现取);
    任一卡区没建档 = ``None``。"""
    out: list[int] = []
    for area in CARD_AREAS:
        rect = _area_rect(ctx, area, BOOKCARD_SCREEN)
        if rect is None:
            return None
        out.append(int(rect.center.x))
    return out


def read_bookcard_slots(ctx: SrContext,
                        screen: MatLike) -> list[tuple[SlotResolve, int]]:
    """四个卡位逐格读数:[(归一结果, 点击点的横向坐标)],下标 = 卡位 - 1。
    读到字的卡位:分到的文字按 ``resolve_slot_texts`` 定名,点击点横向取第一条文字的中心(现役算法)。
    没读到字的卡位:认不出、原文空串,点击点横向取卡区中心。
    「星徽卡-N」区没建档 = 空表(调用方按缺档处理,不写名单)。"""
    centers_x = _card_area_centers_x(ctx)
    if centers_x is None:
        return []
    raws = read_card_factions(ctx, screen)
    placed = place_by_area(raws, centers_x)
    out: list[tuple[SlotResolve, int]] = []
    for cx, texts in zip(centers_x, placed, strict=True):
        r = resolve_slot_texts([t for t, _x in texts], resolve_faction_name)
        out.append((r, texts[0][1] if texts else cx))
    return out


def read_bookcard_frame(ctx: SrContext, screen: MatLike) -> BookcardFrameReading:
    """认一遍:从一张星徽秘典弹窗截图读出全部读数。

    不点击、不截图、不写状态——写状态在 observe_bookcard_screen。
    四张卡按建档卡区对位逐格归一(互斥屏,多格归到同一个名字降级);认不出的格写认不出标记,
    不再连坐其它格。「星徽卡-N」区没建档 = 配置问题,返回全空读数(调用方按缺档处理,不写名单)。
    """
    slots = read_bookcard_slots(ctx, screen)
    if not slots:
        return BookcardFrameReading()
    return BookcardFrameReading(
        resolved=demote_duplicate_slots([r for r, _x in slots]),
        click_x=[x for _r, x in slots])
