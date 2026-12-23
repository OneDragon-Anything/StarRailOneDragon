"""商店概率层:q(槽级命中)/P_shop/E[refreshes]/p̄。概率表本体在 cw_shop_odds(注册表),
本模块不重算 E[refreshes],直接 import 消费;本模块新增实现 = q 与 p̄(多项×超几何精确式)。
防错:第 4 参 c = 同费非目标已拿走数(taken_c),禁传 cost(q_X 模型不含 taken_Y)。
"""
from __future__ import annotations

import itertools
import math

from sr_od.application.currency_war.data.cw_shop_odds import (
    DISTINCT_CARDS_PER_COST,
    POOL_COPIES_PER_CARD,
    REFRESH_PROB,
    SHOP_SLOTS,
    expected_refreshes,
    refresh_prob,
)
from sr_od.application.currency_war.kernel.cw_plane_table import (
    peak_refresh_level,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()


def slot_q(level: int, cost: int, j: int, taken_c: int) -> float:
    """槽级命中概率 q(含池衰减):j = 特定卡持有数(池衰减,分子分母同扣——漏扣会使 q 随
    持牌数系统性低估),taken_c = 同费非目标已拿走数(禁传 cost)。分母 = 同费剩余总副本,
    与注册表 cw_shop_odds._refresh_dist 同式。"""
    p = refresh_prob(level, cost)
    if p <= 0:
        return 0.0
    a = POOL_COPIES_PER_CARD[cost]
    v = DISTINCT_CARDS_PER_COST[cost]
    denom = v * a - j - taken_c
    if denom <= 0 or a - j <= 0:
        return 0.0
    return p * (a - j) / denom


def p_shop(level: int, cost: int, j: int = 0, taken_c: int = 0) -> float:
    """单店至少一张目标卡概率 = 1−(1−q)^SHOP_SLOTS,假设槽间命中独立;注册表权威形态为无放回
    超几何(命中负相关)⇒ 本式低估 P_shop,q 单槽 ≤~0.05 时相对偏差 ≤1e-3 量级。
    消费影响:c/P_shop 类分量随之高估(a7_lower_bound 保守端,v_opt fail-open 端);精确式可经注册表 _refresh_dist 直算。
    """
    q = slot_q(level, cost, j, taken_c)
    return 1.0 - (1.0 - q) ** SHOP_SLOTS


def _collapse_window_threshold(omega: float | None) -> float:
    """塌缩带比值线 ω 解析(缺省 = DEFAULT_REGISTRY.omega_collapse_ratio)。ω 是策略阈值参数
    而非游戏定义量:现值复用 refresh_ev_budget 归零分支的值(未独立标定),勿扩适用范围。
    fail-closed 语义 = ω 越大窗口越窄。
    """
    if omega is None:
        from sr_od.application.currency_war.kernel.cw_registry import (
            DEFAULT_REGISTRY,
        )
        omega = DEFAULT_REGISTRY.omega_collapse_ratio
    return omega


def tier_search_window(level: int, omega: float | None = None) -> frozenset[int]:
    """档级搜索窗口:费档 c 在窗内 ⟺ refresh_prob(level,c) ≥ ω×refresh_prob(峰值级(c),c)
    (等级现读 REFRESH_PROB,峰值级 = cw_plane_table.peak_refresh_level 查表;ω 见
    _collapse_window_threshold)。空集 = 该级全部费档归零,真无窗口帧非门控。
    """
    thr = _collapse_window_threshold(omega)
    out: set[int] = set()
    for c in (1, 2, 3, 4, 5):
        p = refresh_prob(level, c)
        if p <= 0:
            continue
        peak = peak_refresh_level(c)
        p_peak = refresh_prob(peak, c)
        if p_peak > 0 and p >= thr * p_peak:
            out.add(c)
    return frozenset(out)


def card_search_window(level: int, omega: float | None = None) -> frozenset[int]:
    """单卡搜索窗口:判据同 tier_search_window,概率口径换单店命中 p_shop(满池 j=0/taken_c=0)
    ——费档 c 在窗内 ⟺ p_shop(level,c) ≥ ω×p_shop(峰值级(c),c);空集语义同 tier_search_window。
    """
    thr = _collapse_window_threshold(omega)
    out: set[int] = set()
    for c in (1, 2, 3, 4, 5):
        p = p_shop(level, c, 0, 0)
        if p <= 0:
            continue
        peak = peak_refresh_level(c)
        p_peak = p_shop(peak, c, 0, 0)
        if p_peak > 0 and p >= thr * p_peak:
            out.add(c)
    return frozenset(out)


def _char_has_tag(ch: object, tag: str) -> bool:
    return tag in (getattr(ch, 'factions', None) or ()) \
        or tag in (getattr(ch, 'schools', None) or ())


def _tier_stats(tag: str) -> dict[int, tuple[int, int]]:
    """{cost: (目标张数 A, 池总张数 T)}——阵营/流派标签圈目标集。is_hide 在此过滤:官方隐藏态
    不可刷,不进费段统计(数据层不过滤、概率统计消费方过滤)。费用域 = POOL_COPIES_PER_CARD
    键域 1-5,域外费档无模型参数、不可刷不出。
    """
    out: dict[int, tuple[int, int]] = {}
    for cost in sorted({ch.cost for ch in _CW.characters
                        if not ch.is_hide and ch.cost in POOL_COPIES_PER_CARD
                        and _char_has_tag(ch, tag)}):
        a = POOL_COPIES_PER_CARD[cost]
        v = DISTINCT_CARDS_PER_COST[cost]
        n = len([ch for ch in _CW.characters
                 if ch.cost == cost and not ch.is_hide
                 and _char_has_tag(ch, tag)])
        if n:
            out[cost] = (n * a, v * a)
    return out


def p_bar_exact(tag: str, level: int) -> float:
    """p̄(换线命中率)精确式 = 多项×超几何;分母恒用满池 T=v·a(分子修正 + 分母满池)。
    勿用旧 union bound(Σ_cost P(≥1|cost))上界口径,高估 +8.1%。公式参数化:池突变
    (resolved 池改 v_c/a_c)自动正确,无需重推。
    """
    tiers = sorted(REFRESH_PROB.get(level, {}).items())
    tiers = [(c, p) for c, p in tiers if p > 0]
    stats = _tier_stats(tag)
    n = len(tiers)
    total_none = 0.0
    for m_vec in itertools.product(range(SHOP_SLOTS + 1), repeat=n):
        if sum(m_vec) != SHOP_SLOTS:
            continue
        logp = math.lgamma(SHOP_SLOTS + 1) \
            - sum(math.lgamma(m + 1) for m in m_vec)
        for (_cost, p), m in zip(tiers, m_vec, strict=True):
            logp += m * math.log(p)
        none_prod = 1.0
        for (cost, _p), m in zip(tiers, m_vec, strict=True):
            if m == 0 or cost not in stats:
                continue
            a_tgt, tot = stats[cost]
            none_prod *= (math.comb(tot - a_tgt, m) / math.comb(tot, m)
                          if tot - a_tgt >= m else 0.0)
        total_none += math.exp(logp) * none_prod
    return 1.0 - total_none


def slot_q_tag_by_cost(tag: str, level: int,
                       held_counts: dict[str, int] | None = None,
                       extra_copies_by_cost: dict[int, int] | None = None,
                       ) -> dict[int, float]:
    """标签合格集的分费档槽级命中概率 {cost: q_c}(含池衰减):j_c = 已持有该标签卡副本数,
    t_c = 同费非标签已持有副本数。held_counts = 逐角色名副本计数;extra_copies_by_cost =
    已定将买的同标签副本直加 j_c(无名不可入 held_counts 时用,不参与 t_c);分子/分母 ≤ 0 → 该档不计(池耗尽)。
    """
    held = held_counts or {}
    extra = extra_copies_by_cost or {}
    member_names = {ch.name for ch in _CW.characters
                    if ch.cost and _char_has_tag(ch, tag)}
    out: dict[int, float] = {}
    for cost, p in sorted(REFRESH_PROB.get(level, {}).items()):
        if p <= 0:
            continue
        a = POOL_COPIES_PER_CARD[cost]
        v = DISTINCT_CARDS_PER_COST[cost]
        # 多档角色按 get_char 起始费档入池,不按当前费。
        members = [n for n in member_names
                   if _CW.get_char(n).cost == cost]
        n_c = len(members)
        if n_c <= 0:
            continue
        member_set = set(members)
        j_c = sum(held.get(n, 0) for n in members) \
            + int(extra.get(cost, 0))
        t_c = sum(cnt for name, cnt in held.items()
                  if name not in member_set
                  and (ch := _CW.get_char(name)) is not None
                  and ch.cost == cost)
        denom = v * a - j_c - t_c
        numer = n_c * a - j_c
        if denom <= 0 or numer <= 0:
            continue
        out[cost] = p * numer / denom
    return out


def slot_q_tag(tag: str, level: int,
               held_counts: dict[str, int] | None = None,
               extra_copies_by_cost: dict[int, int] | None = None) -> float:
    """标签合格集槽级命中概率 q = Σ_c q_c(分项 = slot_q_tag_by_cost)。全档不计 → 0.0
    (静态不可达,向「锁劣」诚实输出)。"""
    return sum(slot_q_tag_by_cost(tag, level, held_counts,
                                  extra_copies_by_cost).values())


__all__ = [
    'DISTINCT_CARDS_PER_COST', 'POOL_COPIES_PER_CARD',
    'card_search_window', 'expected_refreshes',
    'p_bar_exact', 'p_shop', 'refresh_prob', 'slot_q',
    'slot_q_tag', 'slot_q_tag_by_cost',
    'tier_search_window',
]
