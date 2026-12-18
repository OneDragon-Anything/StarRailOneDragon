"""货币战争 投资策略画面的读法:三个卡位逐格读卡名 + 逐卡刷新剩余次数。
入口 :func:`read_invest_strategy_frame`(认一遍)。卡名逐格归一成名单 ``INVESTMENT_STRATEGIES`` 里的规范名,
认不出的格写认不出标记,不再连坐其它格;三张卡互不相同,多格归到同一个名字按同名冲突降级。
卡有两种排法:常规(卡名在「区域-卡名行」)和分组(左组「选择一个」一张、右组「两个都带走」两张,卡名在
「区域-卡名行-带走形态」,刷新一次刷一组)。两个组标题都读到 = 分组,每个卡位归给离它近的那个组。
整格没读到字的卡位按建档卡区对位(文字框中心落在哪个卡区就是哪一格),格号恒等于卡位;
点击点的横向:读到字的格取文字中心,没读到字的格取卡区中心。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from one_dragon.utils.str_utils import find_by_lcs
from sr_od.application.currency_war.kernel.cw_game_state import CANDIDATE_UNKNOWN
from sr_od.application.currency_war.kernel.cw_investments import (
    INVEST_GROUP_PICK_ONE_TITLE,
    INVEST_GROUP_TAKE_BOTH_TITLE,
    INVESTMENT_STRATEGIES,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SLOT_APPROX,
    SLOT_EXACT,
    SLOT_UNKNOWN,
    SlotResolve,
    _area_rect,
    _ocr,
    demote_duplicate_slots,
    lcs_resolve_strict,
    place_by_area,
    resolve_slot_texts,
)
from sr_od.application.currency_war.obs.cw_node_obs import (
    pair_refresh_counts_to_slots,
    read_invest_refresh_counts,
)
from sr_od.context.sr_context import SrContext

#: 投资策略画面名(currency_war_invest_strategy.yml 的 screen_name)。
INVEST_STRATEGY_SCREEN: str = '货币战争-投资策略'
#: 三张候选卡卡名行的横带(与画面档的 area 名一致)。
A_STRATEGY_NAMES_BAND: str = '区域-卡名行'
#: 分组形态下三张候选卡卡名行的横带(卡比常规形态窄而高,卡名靠下约 80 像素)。
A_STRATEGY_NAMES_BAND_GROUPED: str = '区域-卡名行-带走形态'

#: 两种形态下三个卡位在画面档里的卡区(左→右)。没读到字的卡位,点击点的横向取卡区中心。
_CARD_AREAS: dict[bool, tuple[str, str, str]] = {
    False: ('图标-策略卡1', '图标-策略卡2', '图标-策略卡3'),
    True: ('图标-单选卡', '图标-带走卡A', '图标-带走卡B'),
}
#: 这个画面点卡名才选中:点击点的纵向恒取当前形态卡名带的中心,读没读到字都一样。
_NAME_BAND: dict[bool, str] = {
    False: A_STRATEGY_NAMES_BAND, True: A_STRATEGY_NAMES_BAND_GROUPED,
}

#: 分组形态的两个组:(画面档的组标题 area 名, 组标题, 组里几张卡),按画面从左到右。
#: 两块都认出组标题 = 这一帧是分组形态。张数取自组标题的字面意思;读到的张数不符 = 卡名没读全。
_GROUP_SPECS: tuple[tuple[str, str, int], ...] = (
    ('标识-选择一个', INVEST_GROUP_PICK_ONE_TITLE, 1),
    ('标识-两个都带走', INVEST_GROUP_TAKE_BOTH_TITLE, 2),
)
#: 组标题与识别原文的最长公共子序列下限(占组标题字数的比例;同画面档这两块 area 的 lcs_percent)。
GROUP_TITLE_LCS_PERCENT: float = 0.5

#: 卡名筛选:中文为主、长度合理,滤纯数字/符号噪声(策略名带「·金」「·银」这类符号,但必有汉字)。
#: 上限 10:样本上最长的名字 7 字,留出余量给以后的新卡。
_NAME_MIN, _NAME_MAX = 2, 10

#: 归一里最长公共子序列匹配的下限(坐标系 = 归一候选与名单名的最长公共子序列长度 / 名单名长度)。
#: 和投资环境同一套取值:0.75 = 4 字名字容 1 字文字识别误读,更长的名字更宽;2 字名字读错一个字救不回
#:(1/2 = 0.5),认不出,交回重新观察。
STRATEGY_LCS_THRESHOLD: float = 0.75
#: 歧义拒判的分差(和下限同一量纲;判据 = 过了下限的最高分与次高分之差)。名单里「连击邀请」
#: 「击破邀请」「追击邀请」这类只差一个字的名字很多,读错那一个字时几个名字同分——卡面和名单
#: 一一对应,同分或近分一定是读错了,不猜。
STRATEGY_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class InvestStrategyFrameReading:
    """投资策略一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值:次数给 ``None``,不伪造。画面档缺卡名带或卡区(配置问题)时 ``resolved`` 等列表都是空。
    给 agent 的那一份读不到时给 ``null``,见 ``architecture.md``「画面观察器」一节。
    """

    #: 三个卡位的逐格归一结果(同名冲突降级后),下标 = 卡位 - 1;整格没读到字的卡位
    #: ``canon`` 是 ``CANDIDATE_UNKNOWN``、``raw`` 是空串。
    resolved: list[SlotResolve] = field(default_factory=list)
    #: 每卡位的点击点横向(左→右):读到字的格 = 分到的第一条文字中心,没读到字的格 = 卡区中心;
    #: 与 ``resolved`` 同下标。纵向不在读数里(恒 = 当前形态卡名带的中心,看观察器 ``_card_points``)。
    click_x: list[int] = field(default_factory=list)
    #: 画面上读到的每一条「刷新次数N」:(次数, 文字中心 x, 文字中心 y),按画面从左到右。
    refresh_counts: list[tuple[int, int, int]] = field(default_factory=list)
    #: 配到每个卡位上的刷新次数,下标 = 卡位 - 1 = 同一张卡;那张卡没配到是 ``None``。
    #: 分组形态下一次刷新刷整组,同组各卡拿到的是同一条。
    refresh_slots: list[tuple[int, int, int] | None] = field(default_factory=list)
    #: 分组形态下每个组:(组标题, 组里的卡位),组按画面从左到右,卡位 1 基、恒等于画面物理卡位;不是分组形态 = []。
    groups: list[tuple[str, tuple[int, ...]]] = field(default_factory=list)


def resolve_strategy_name(name: str) -> SlotResolve:
    """一条策略卡名过归一门的逐格结果:
    ①形变归一后精确命中名单(``INVESTMENT_STRATEGIES``)= ``exact``;
    ②不中再做最长公共子序列匹配(下限 ``STRATEGY_LCS_THRESHOLD``,且最高分与次高分之差 ≥
    ``STRATEGY_LCS_AMBIGUITY_MARGIN``)= ``approx``;两段都不中或歧义 = 认不出。"""
    canon = normalize_invest_name(name)
    if canon in INVESTMENT_STRATEGIES:
        return SlotResolve(canon=canon, tier=SLOT_EXACT, raw=name)
    approx = lcs_resolve_strict(
        canon, list(INVESTMENT_STRATEGIES),
        threshold=STRATEGY_LCS_THRESHOLD,
        ambiguity_margin=STRATEGY_LCS_AMBIGUITY_MARGIN)
    return SlotResolve(canon=approx or CANDIDATE_UNKNOWN,
                       tier=SLOT_APPROX if approx else SLOT_UNKNOWN, raw=name)


def _card_area_centers_x(ctx: SrContext, grouped: bool) -> list[int] | None:
    """三个卡位卡区中心的横向坐标(左→右,下标 = 卡位 - 1,取值时机 = 调用时由画面档现取);
    任一卡区没建档 = ``None``。"""
    out: list[int] = []
    for area in _CARD_AREAS[grouped]:
        rect = _area_rect(ctx, area, INVEST_STRATEGY_SCREEN)
        if rect is None:
            return None
        out.append(int(rect.center.x))
    return out


def read_strategy_slots(ctx: SrContext, screen: MatLike,
                        grouped: bool) -> list[tuple[SlotResolve, int]]:
    """三个卡位逐格读数:[(归一结果, 点击点的横向坐标)],下标 = 卡位 - 1。
    读到字的卡位:分到的文字按 ``resolve_slot_texts`` 定名,点击点横向取第一条文字的中心(现役算法)。
    没读到字的卡位:认不出、原文空串,点击点横向取卡区中心。
    卡名带或卡区没建档 = 空表(调用方按缺档处理,不写名单)。"""
    centers_x = _card_area_centers_x(ctx, grouped)
    if centers_x is None:
        return []
    band_rect = _area_rect(ctx, _NAME_BAND[grouped], INVEST_STRATEGY_SCREEN)
    if band_rect is None:
        return []
    raws: list[tuple[str, int]] = []
    for r in _ocr(ctx, screen, band_rect):
        name = (r.data or '').strip()
        if _NAME_MIN <= len(name) <= _NAME_MAX and re.search(r'[一-鿿]', name):
            raws.append((name, int(r.center.x)))
    placed = place_by_area(raws, centers_x)
    out: list[tuple[SlotResolve, int]] = []
    for cx, texts in zip(centers_x, placed, strict=True):
        r = resolve_slot_texts([t for t, _x in texts], resolve_strategy_name)
        out.append((r, texts[0][1] if texts else cx))
    return out


def standardize_invest_strategy_options(
        slots: list[tuple[SlotResolve, int]]) -> list[SlotResolve]:
    """三个卡位的逐格归一结果(互斥屏,多格对上同一个名字按 ``demote_duplicate_slots`` 降级)。"""
    return demote_duplicate_slots([r for r, _x in slots])


def read_invest_group_titles(ctx: SrContext,
                             screen: MatLike) -> list[tuple[str, int]]:
    """读两块组标题区 → ``(组标题, 组标题中心 x)``,按画面从左到右;没认出组标题的那一块不给。

    一个组标题可能被识别拆成几块,也可能连旁边的装饰点阵一起多认出一条别的字:只把认出组标题的那几块并成一个框取中心。
    """
    titles: list[tuple[str, int]] = []
    for area, title, _count in _GROUP_SPECS:
        rect = _area_rect(ctx, area, INVEST_STRATEGY_SCREEN)
        if rect is None:
            continue
        hits = [r for r in _ocr(ctx, screen, rect)
                if find_by_lcs(title, (r.data or '').strip(),
                               percent=GROUP_TITLE_LCS_PERCENT)]
        if not hits:
            continue
        left = min(r.x for r in hits)
        right = max(r.x + r.w for r in hits)
        titles.append((title, int((left + right) / 2)))
    titles.sort(key=lambda t: t[1])
    return titles


def assign_cards_to_groups(card_xs: list[int],
                           group_xs: list[int]) -> list[tuple[int, ...]]:
    """每张卡归给中心离它最近的那个组(纯函数)→ 每组的卡位,1 基、升序,组序同 ``group_xs``。
    [索引定义] ``card_xs`` 的下标 = 画面物理卡位 - 1(逐卡区对位后格号恒等于卡位)。"""
    members: list[list[int]] = [[] for _ in group_xs]
    for slot, x in enumerate(card_xs, 1):
        distances = [abs(group_x - x) for group_x in group_xs]
        members[distances.index(min(distances))].append(slot)
    return [tuple(cards) for cards in members]


def read_invest_strategy_frame(ctx: SrContext, screen: MatLike) -> InvestStrategyFrameReading:
    """认一遍:从一张投资策略截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_invest_strategy_screen``。
    卡名和刷新次数在同一帧上读。常规形态:次数按横坐标就近配到三个卡位,配不上的卡位是 ``None``。
    分组形态(两个组标题都读到):卡名换带读,次数先配到组、组里每张卡用组的,每个卡位归给离它近的组。
    只读到一个组标题的帧照常规形态读——那条带里没有卡名,读数全是整格没读到字,不会写错状态。
    画面档缺卡名带或卡区 = 配置问题,返回全空读数(调用方按缺档处理,不写名单)。
    """
    titles = read_invest_group_titles(ctx, screen)
    grouped = [title for title, _x in titles] == [title for _area, title, _count in _GROUP_SPECS]
    slots = read_strategy_slots(ctx, screen, grouped)
    if not slots:
        return InvestStrategyFrameReading()
    counts = read_invest_refresh_counts(ctx, screen, 'strategy')
    centers_x = [x for _r, x in slots]
    groups: list[tuple[str, tuple[int, ...]]] = []
    if grouped:
        group_xs = [x for _title, x in titles]
        members = assign_cards_to_groups(centers_x, group_xs)
        group_slots = pair_refresh_counts_to_slots(counts, group_xs)
        card_group = {card: gi for gi, cards in enumerate(members) for card in cards}
        refresh_slots = [group_slots[card_group[i]] for i in range(1, len(slots) + 1)]
        groups = list(zip([title for title, _x in titles], members, strict=True))
    else:
        refresh_slots = (pair_refresh_counts_to_slots(counts, centers_x)
                         if counts else [None] * len(slots))
    return InvestStrategyFrameReading(
        resolved=standardize_invest_strategy_options(slots),
        click_x=centers_x,
        refresh_counts=counts, refresh_slots=refresh_slots, groups=groups)
