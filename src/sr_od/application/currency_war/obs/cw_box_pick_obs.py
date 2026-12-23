"""货币战争 备战-武装箱选择画面的读法:四个卡位逐格读装备名。
入口 = read_box_pick_frame(认一遍):在「区域-卡名行」做 OCR 找卡名,按建档卡区(装备卡-1..4)对位,
每个卡位分到的文字逐条过归一门纠成装备注册表(EQUIPMENT_ROSTER)规范名,认不出的格写认不出标记,
不再连坐其它格;重复名合法(同一件装备出多张),不做同名冲突降级。格号恒等于卡位。
选卡即终结不可逆,禁猜。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_events import (
    normalize_registry_equip_name,
)
from sr_od.application.currency_war.kernel.cw_game_state import CANDIDATE_UNKNOWN
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SLOT_APPROX,
    SLOT_EXACT,
    SLOT_UNKNOWN,
    SlotResolve,
    _area_rect,
    _ocr,
    lcs_resolve_strict,
    place_by_area,
    resolve_slot_texts,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 武装箱选择画面名。
BOX_PICK_SCREEN: str = '货币战争-备战-武装箱选择'
#: 入口识别标志。
BOX_PICK_MARK: str = '标识-请选择'
#: 卡名行 OCR 区域。
CARD_NAME_ROW: str = '区域-卡名行'
#: 卡身点击 y(点卡名下方一点避「查看详情」按钮;实测)。
CARD_Y: int = 290

#: 四个卡位在画面档里的卡区(左→右)。整格没读到字的卡位按卡区对位,点击点的横向也取卡区中心。
_CARD_AREAS: tuple[str, ...] = ('装备卡-1', '装备卡-2', '装备卡-3', '装备卡-4')

#: 装备注册表键集定序列表(观察标准化门第二段 LCS 兜底的遍历域;
#: sorted 定序保证同分取注册表序首个,确定性不随 frozenset 迭代序漂移)。
EQUIP_ROSTER_LIST: list[str] = sorted(_CW.equipment_roster)

#: OCR 卡名行读数闸上限 = 装备注册表最长名长度(派生,禁手抄常数——新更长注册名自动跟上;
#: 下限 2 滤 OCR 单字噪声)。读数闸先于归一化,手抄上限会把更长的注册名静默丢弃 = 候选集残缺,策略照常选卡不报错。
CARD_NAME_LEN_MAX: int = max(len(n) for n in EQUIP_ROSTER_LIST)
#: OCR 卡名行读数闸下限(字数)。
CARD_NAME_LEN_MIN: int = 2

#: 第二段 LCS 相似阈值(LCS 占比,相对注册表名长度;与 kernel/cw_events _EQUIP_NORM_LCS_FLOOR 同值,
#: 段一唯一命中与段二最高分同门槛):降阈值 = 放行低质错配,选错不可逆。
EQUIP_LCS_THRESHOLD: float = 0.75
#: 歧义拒判分差(与阈值同量纲):过阈值的最高分与次高分之差低于本值 = 注册表内歧义不可分辨,
#: 转换失败,禁直接取最高分(共享词素族阈值挡不住跨名借分,近分必有误读)。
EQUIP_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class BoxPickFrameReading:
    """武装箱选择一帧的读数(认一遍的产物);坐标是 1920×1080 画面上的像素。

    画面档缺卡名行或装备卡区(配置问题)时 ``resolved`` 等列表都是空。
    """

    #: 四个卡位的逐格归一结果(重复名合法,不做同名冲突降级),下标 = 卡位 - 1;
    #: 整格没读到字的卡位 ``canon`` 是 ``CANDIDATE_UNKNOWN``、``raw`` 是空串。
    resolved: list[SlotResolve] = field(default_factory=list)
    #: 每卡位的点击点横向(左→右):读到字的格 = 分到的第一条文字中心,没读到字的格 = 卡区中心;
    #: 与 ``resolved`` 同下标。纵向不在读数里(恒 = ``CARD_Y``,避「查看详情」按钮的实测点击高度)。
    click_x: list[int] = field(default_factory=list)

    @property
    def areas_missing(self) -> bool:
        """画面档缺卡名行或装备卡区(配置问题):没有格可对位,名单没有格可写。"""
        return not self.resolved

    @property
    def cards_unread(self) -> bool:
        """一张卡的名字都没读到(变体字型 / 动画帧)。"""
        return bool(self.resolved) and not any(r.raw for r in self.resolved)

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """读不出名单名字的格位(1 基卡位 = 下标 + 1):对不上名单,或整格没读到字。"""
        return tuple(i for i, r in enumerate(self.resolved, 1)
                     if r.tier == SLOT_UNKNOWN)


def _card_area_centers_x(ctx: SrContext) -> list[int] | None:
    """四个卡位卡区中心的横向坐标(左→右,下标 = 卡位 - 1,取值时机 = 调用时由画面档现取);
    任一卡区没建档 = ``None``。"""
    out: list[int] = []
    for area in _CARD_AREAS:
        rect = _area_rect(ctx, area, BOX_PICK_SCREEN)
        if rect is None:
            return None
        out.append(int(rect.center.x))
    return out


def read_box_slots(ctx: SrContext, screen: MatLike) -> list[tuple[SlotResolve, int]]:
    """四个卡位逐格读数:[(归一结果, 点击点的横向坐标)],下标 = 卡位 - 1。
    读到字的卡位:分到的文字按 ``resolve_slot_texts`` 定名,点击点横向取第一条文字的中心(现役算法)。
    没读到字的卡位:认不出、原文空串,点击点横向取卡区中心。
    卡名行或装备卡区没建档 = 空表(调用方按缺档处理,不写名单)。"""
    centers_x = _card_area_centers_x(ctx)
    if centers_x is None:
        return []
    rect = _area_rect(ctx, CARD_NAME_ROW, BOX_PICK_SCREEN)
    if rect is None:
        return []
    raws: list[tuple[str, int]] = []
    for r in _ocr(ctx, screen, rect):
        if CARD_NAME_LEN_MIN <= len(r.data) <= CARD_NAME_LEN_MAX:
            raws.append((r.data, int(r.center.x)))
    placed = place_by_area(raws, centers_x)
    out: list[tuple[SlotResolve, int]] = []
    for cx, texts in zip(centers_x, placed, strict=True):
        r = resolve_slot_texts([t for t, _x in texts], resolve_box_equip_name)
        out.append((r, texts[0][1] if texts else cx))
    return out


def resolve_box_equip_name(name: str) -> SlotResolve:
    """一条装备卡名过归一门的逐格结果:
    ①形变归一(``normalize_registry_equip_name``)后精确命中装备注册表 = ``exact``;
    ②不中再做最长公共子序列匹配(阈值 ``EQUIP_LCS_THRESHOLD``,且最高分与次高分之差 ≥
    ``EQUIP_LCS_AMBIGUITY_MARGIN``)= ``approx``;两段都不中或歧义 = 认不出。"""
    canon = normalize_registry_equip_name(name)
    if canon in _CW.equipment_roster:
        return SlotResolve(canon=canon, tier=SLOT_EXACT, raw=name)
    approx = standardize_equip_name(name)
    return SlotResolve(canon=approx or CANDIDATE_UNKNOWN,
                       tier=SLOT_APPROX if approx else SLOT_UNKNOWN, raw=name)


def standardize_equip_name(name: str) -> str:
    """观察标准化门:画面上的装备名 → 装备注册表规范名。两段转换:①normalize_registry_equip_name 精确命中;
    ②不中再 LCS 相似(阈值 EQUIP_LCS_THRESHOLD ∧ 最高分与次高分差 ≥ EQUIP_LCS_AMBIGUITY_MARGIN,
    分差过近 = 注册表内歧义不可分辨,禁直接取最高分);两段皆不中或歧义 = 转换失败,返回 ''。
    """
    canon = normalize_registry_equip_name(name)
    if canon in _CW.equipment_roster:
        return canon
    return lcs_resolve_strict(
        name, EQUIP_ROSTER_LIST,
        threshold=EQUIP_LCS_THRESHOLD,
        ambiguity_margin=EQUIP_LCS_AMBIGUITY_MARGIN)


def read_box_pick_frame(ctx: SrContext, screen: MatLike) -> BoxPickFrameReading:
    """认一遍:从一张武装箱选择截图读出全部读数。

    不点击、不截图、不写状态——写状态在 observe_box_pick_screen。
    四张卡按建档卡区对位逐格归一(重复名合法,不做同名冲突降级);认不出的格写认不出标记,
    不再连坐其它格。画面档缺卡名行或装备卡区 = 配置问题,返回全空读数(调用方按缺档处理,不写名单)。
    """
    slots = read_box_slots(ctx, screen)
    if not slots:
        return BoxPickFrameReading()
    return BoxPickFrameReading(
        resolved=[r for r, _x in slots],
        click_x=[x for _r, x in slots])
