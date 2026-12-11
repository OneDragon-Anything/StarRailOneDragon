"""货币战争 投资策略画面的读法:三张候选卡的名字 + 逐卡刷新剩余次数。
入口 :func:`read_invest_strategy_frame`(认一遍)。卡名要归一成名单 ``INVESTMENT_STRATEGIES`` 里的规范名,
对不上名单、或两张卡对上同一个名字 = 归一失败,调用方据此判这一帧观察失败、什么都不写。
卡有两种排法:常规(卡名在「区域-卡名行」)和分组(左组「选择一个」一张、右组「两个都带走」两张,卡名在
「区域-卡名行-带走形态」,刷新一次刷一组)。两个组标题都读到 = 分组,每张卡归给离它近的那个组。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from one_dragon.utils.str_utils import find_by_lcs
from sr_od.application.currency_war.kernel.cw_investments import (
    INVEST_GROUP_PICK_ONE_TITLE,
    INVEST_GROUP_TAKE_BOTH_TITLE,
    INVESTMENT_STRATEGIES,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    lcs_resolve_strict,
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
#:(1/2 = 0.5),归一失败,交回重新观察。
STRATEGY_LCS_THRESHOLD: float = 0.75
#: 歧义拒判的分差(和下限同一量纲;判据 = 过了下限的最高分与次高分之差)。名单里「连击邀请」
#: 「击破邀请」「追击邀请」这类只差一个字的名字很多,读错那一个字时几个名字同分——卡面和名单
#: 一一对应,同分或近分一定是读错了,不猜。
STRATEGY_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class InvestStrategyFrameReading:
    """投资策略一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值:列表给空、次数给 ``None``,不伪造。
    """

    #: 三张候选卡:(画面上的原名, 名字框中心 x, 名字框中心 y),按画面从左到右。
    options: list[tuple[str, int, int]] = field(default_factory=list)
    #: 归一成名单里的规范名以后的三张卡(和 ``options`` 同下标)。``None`` = 没读到卡名,或者读到了但归一失败。
    options_canonical: list[tuple[str, int, int]] | None = None
    #: 画面上读到的每一条「刷新次数N」:(次数, 文字中心 x, 文字中心 y),按画面从左到右。
    refresh_counts: list[tuple[int, int, int]] = field(default_factory=list)
    #: 配到三张卡上的刷新次数,和 ``options`` 同下标是同一张卡;那张卡没读到是 ``None``。
    #: 分组形态下一次刷新刷整组,同组各卡拿到的是同一条。
    refresh_slots: list[tuple[int, int, int] | None] = field(default_factory=list)
    #: 分组形态下每个组:(组标题, 组里的卡位),组按画面从左到右,卡位 1 基、和 ``options`` 同序号;不是分组形态 = []。
    groups: list[tuple[str, tuple[int, ...]]] = field(default_factory=list)

    @property
    def groups_complete(self) -> bool:
        """不是分组形态 = True;是分组形态要每个组读到的卡数都和组标题说的一样,不然这一帧的分组不可用。"""
        return (not self.groups
                or [len(cards) for _title, cards in self.groups]
                == [count for _area, _title, count in _GROUP_SPECS])


def read_invest_strategy_card_names(
        ctx: SrContext, screen: MatLike,
        band: str = A_STRATEGY_NAMES_BAND) -> list[tuple[str, int, int]]:
    """读卡名带 ``band``(常规「区域-卡名行」,分组「区域-卡名行-带走形态」)→ ``(名字, 名字框中心 x, 名字框中心 y)``,
    按画面从左到右;区域没建档 → []。

    文字识别引擎不保证返回顺序,按横坐标排(等值保持识别顺序)。
    """
    rect = _area_rect(ctx, band, INVEST_STRATEGY_SCREEN)
    if rect is None:
        return []
    names: list[tuple[str, int, int]] = []
    for r in _ocr(ctx, screen, rect):
        name = (r.data or '').strip()
        if _NAME_MIN <= len(name) <= _NAME_MAX and re.search(r'[一-鿿]', name):
            names.append((name, int(r.center.x), int(r.center.y)))
    names.sort(key=lambda t: t[1])
    return names


def standardize_invest_strategy_options(
        options: list[tuple[str, int, int]]) -> list[tuple[str, int, int]] | None:
    """把读到的卡名归一成名单里的规范名。任一候选对不上名单、或两个候选对上同一个名字 = 归一失败,
    返回 ``None``;调用方据此判这一帧观察失败、什么都不写(错名写进状态会一路传到选卡决策)。
    """
    registry = list(INVESTMENT_STRATEGIES)
    resolved: list[tuple[str, int, int]] = []
    seen: set[str] = set()
    for name, x, y in options:
        canon = normalize_invest_name(name)
        if canon not in INVESTMENT_STRATEGIES:
            canon = lcs_resolve_strict(
                canon, registry,
                threshold=STRATEGY_LCS_THRESHOLD,
                ambiguity_margin=STRATEGY_LCS_AMBIGUITY_MARGIN)
        if not canon or canon in seen:
            return None
        seen.add(canon)
        resolved.append((canon, x, y))
    return resolved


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
    """每张卡归给中心离它最近的那个组(纯函数)→ 每组的卡位,1 基、升序,组序同 ``group_xs``。"""
    members: list[list[int]] = [[] for _ in group_xs]
    for slot, x in enumerate(card_xs, 1):
        distances = [abs(group_x - x) for group_x in group_xs]
        members[distances.index(min(distances))].append(slot)
    return [tuple(cards) for cards in members]


def read_invest_strategy_frame(ctx: SrContext, screen: MatLike) -> InvestStrategyFrameReading:
    """认一遍:从一张投资策略截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_invest_strategy_screen``。
    卡名和刷新次数在同一帧上读。常规形态:次数按横坐标就近配到每张卡,配不上的卡是 ``None``。
    分组形态(两个组标题都读到):卡名换带读,次数先配到组、组里每张卡用组的,每张卡归给离它近的组。
    只读到一个组标题的帧照常规形态读——那条带里没有卡名,读数是空候选,不会写错状态。
    """
    titles = read_invest_group_titles(ctx, screen)
    grouped = [title for title, _x in titles] == [title for _area, title, _count in _GROUP_SPECS]
    options = read_invest_strategy_card_names(
        ctx, screen,
        A_STRATEGY_NAMES_BAND_GROUPED if grouped else A_STRATEGY_NAMES_BAND)
    counts = read_invest_refresh_counts(ctx, screen, 'strategy')
    card_xs = [x for _name, x, _y in options]
    groups: list[tuple[str, tuple[int, ...]]] = []
    if grouped:
        group_xs = [x for _title, x in titles]
        members = assign_cards_to_groups(card_xs, group_xs)
        group_slots = pair_refresh_counts_to_slots(counts, group_xs)
        card_group = {card: gi for gi, cards in enumerate(members) for card in cards}
        refresh_slots = [group_slots[card_group[i]] for i in range(1, len(options) + 1)]
        groups = list(zip([title for title, _x in titles], members, strict=True))
    else:
        refresh_slots = (pair_refresh_counts_to_slots(counts, card_xs)
                         if counts and options else [None] * len(options))
    return InvestStrategyFrameReading(
        options=options,
        options_canonical=standardize_invest_strategy_options(options),
        refresh_counts=counts, refresh_slots=refresh_slots, groups=groups)
