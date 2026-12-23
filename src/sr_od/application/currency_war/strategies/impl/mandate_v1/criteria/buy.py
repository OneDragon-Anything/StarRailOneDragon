"""criteria/buy——EV 买面:``ev_buy_candidates``(候选生成)与 ``ev_buy_veto``(否决门)一体,
候选生成与否决门不可拆开单独旁路。生产消费点在商店线;prep 帧域 ``shop_cards`` 恒 None
(仅买牌阶段刷新),商店线覆盖外本面 fail-closed 出空候选。
"""
from __future__ import annotations

from dataclasses import dataclass

from sr_od.application.currency_war.strategies.impl.mandate_v1.audit import provisional
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.vopt import (
    refund_full_star_ok,
    tier_match,
)


@dataclass
class BuyCandidate:
    """EV 买候选(序 3-5 追加支出域;字段坐标系:shop 槽位 0-based)。"""

    card_name: str
    cost: int
    star: int
    slot_idx: int          # 定长槽数组下标(0 基)= 物理槽-1(三态定长模型)
    reason: str = 'ev_buy'


def ev_buy_candidates(gold: int, s_reserve: int, shop_cards: list | None,
                      k_members: tuple[str, ...],
                      level: int = 1,
                      *,
                      window: frozenset[int] | None = None,
                      counters: dict | None = None,
                      ) -> tuple[list[BuyCandidate], str]:
    """EV 买候选生成(fail-closed):``shop_cards`` 缺 ⇒ (空,'shop_domain');U_X 未标定 ⇒ (空,'u_unavailable');
    金 < cost + s_reserve ⇒ 过滤并分键 'ev_buy_s_reserve_reject'(s_reserve = 可变现利息线下界 g* − Σ活期退金投影,见 shop.py 预算投影段);
    候选 = 活跃窗口档内 ∧ 1★;``window`` 传帧级现算窗口(空集 = 真无窗口),``None`` = 旧调用面内部查表。
    """
    if not shop_cards:
        return [], 'shop_domain'
    if provisional.is_none('U_X'):
        return [], 'u_unavailable'
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.odds import (
        card_search_window,
    )
    out: list[BuyCandidate] = []
    if window is not None:
        t_search: frozenset[int] = window
    elif not provisional.is_none('T_SEARCH_A'):
        t_search = card_search_window(level)  # 单卡消费位:读法乙(旧调用面)
    else:
        t_search = frozenset()   # T_SEARCH_A None ⇒ 活跃窗口空(fail-closed)
    # slot_idx = 定长槽数组下标(0 基)= 物理槽-1;非 content 槽(empty/unknown)不产候选
    # 禁按紧缩 content 序取下标(定长数组含空槽后两序分叉)
    for i, slot in enumerate(shop_cards):
        card = getattr(slot, 'card', None)
        if getattr(slot, 'kind', '') != 'content' or card is None:
            continue
        if getattr(card, 'card_type', 'character') != 'character':
            continue    # 非角色卡(aha_equip 阿哈装备 / aha_special 特殊效果卡)
                        # 不进 EV 候选:非角色买法未建模,入列会被按角色卡评估误买
        name = getattr(card, 'char_id', '') or ''
        cost = int(getattr(card, 'cost', 0) or 0)
        star = int(getattr(card, 'star', 1) or 1)
        if name in k_members:
            continue            # 线内件走 M2 义务,非 EV 域
        if not tier_match(cost, t_search):
            continue
        if not refund_full_star_ok(star, cost):
            continue  # 发出背书仅 1★
        if gold - cost < s_reserve:
            # 检查点③(可变现下界):拒因分键计数(R3-R5)
            if counters is not None:
                counters['ev_buy_s_reserve_reject'] = \
                    counters.get('ev_buy_s_reserve_reject', 0) + 1
            continue
        out.append(BuyCandidate(name, cost, star, i))
    return out, ''


def ev_buy_veto(candidate: BuyCandidate, gold: int) -> tuple[bool, str]:
    """EV 买否决门:2★+ 候选拒(无 EV 正性证明,fail-closed);金不足拒。"""
    if candidate.star >= 2:
        return True, 'star2p_no_ev_backing'
    if gold < candidate.cost:
        return True, 'unaffordable'
    return False, ''
