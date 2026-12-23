"""线可行性原语:E_rounds 估计与线距。换线判据(θ 滞回 + D_min 驻留切换裁决)不存于本模块——锁定为一次性决策、锁后不换线;registry 四参数 line_switch_enabled/theta/debias_delta/min_dwell 为零消费死字段。
保留项(在产消费面):tier_progress/line_distance/e_rounds(现行消费面 = 迁移恒等快照测试);shop_supply/_P2_NODE_TEMPLATE/node_loss_kind(cw_first_passage 掉血分布消费)。
核心公式(候选线 c):distance(c) = need(c) − held(c) − shelf(c)(需求张数 − 持有 − 货架可见可买);E_rounds(c) ≈ distance(c) / per_round(c)。
per_round(c) = (1 + 可负担刷次数) × p̄(c, lv):自然刷 1 次/轮 + 买刷,截断到 bench 空位。
p̄ 同超几何模型(cw_shop_odds 实值;p̄ 乐观偏差:理论满池值未扣 NPC 消耗/争夺,系统性偏乐观 10-20%,消费侧方向判读时知悉)。
"""
from __future__ import annotations

import math

from sr_od.application.currency_war.kernel.cw_comps import Comp
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_free_slots,
    gold_of,
    level_of,
    shop_payload_content_cards,
)
from sr_od.application.currency_war.kernel.cw_registry import (
    DEFAULT_REGISTRY,
    DecisionV2Registry,
)
from sr_od.application.currency_war.kernel.cw_strategy_session import (
    StrategySession,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()


def char_has_tag(ch, tag: str) -> bool:
    """板面标签 = 阵营(factions)∪ 流派(schools)的并集(outcomes board 口径)。"""
    return tag in (getattr(ch, 'factions', None) or ()) \
        or tag in (getattr(ch, 'schools', None) or ())


def p_bar_faction(tag: str, level: int) -> float:
    """p̄:单次刷新至少出 1 张「该标签(阵营∪流派)」件的概率(超几何)。
    多标签联合分布按标签独立取——设计内承认的近似,联合概率高估。
    """
    from sr_od.application.currency_war.data.cw_shop_odds import (
        DISTINCT_CARDS_PER_COST,
        POOL_COPIES_PER_CARD,
        REFRESH_PROB,
    )
    names = [ch.name for ch in _CW.characters
             if ch.cost and char_has_tag(ch, tag)]
    if not names:
        return 0.0
    costs = sorted({ch.cost for ch in _CW.characters
                    if char_has_tag(ch, tag)})
    p_hit_once = 0.0
    shop_slots = 5    # cw_shop_odds.SHOP_SLOTS
    for cost in costs:    # 费用档互斥,可加
        p_cost = REFRESH_PROB.get(level, {}).get(cost, 0.0)
        if p_cost <= 0:
            continue
        a = POOL_COPIES_PER_CARD.get(cost, 9)
        v = DISTINCT_CARDS_PER_COST.get(cost, 13)
        total = v * a
        a_tgt = len([n for n in names
                     if _CW.get_char(n).cost == cost]) * a
        if a_tgt <= 0:
            continue
        for m in range(1, shop_slots + 1):
            if m > total:
                continue
            p_m = math.comb(shop_slots, m) * p_cost ** m \
                * (1 - p_cost) ** (shop_slots - m)
            p_none = (math.comb(total - a_tgt, m) / math.comb(total, m)
                      if total - a_tgt >= m else 0.0)
            p_hit_once += p_m * (1 - p_none)
    return min(1.0, p_hit_once)


def tier_progress(comp: Comp, gs: GameState) -> dict[str, tuple[int, int, int]]:
    """逐档进度 {档: (需求,已持,货架)},线距离口径的分解单一源;消费端 = ``line_distance``(标量和)与 strategies 侧线缺口分解(proof.py),禁第二实现。
    held_t = min(需求,板面档计数),超档不计;shelf_t = 本回合 shop 中该档阵营可见件数,仅当板面档计数仍低于需求时计(买走即 held,不计入刷出期望)。
    """
    tiers = comp.core_faction_reqs
    board = gs.board.value or {}
    out: dict[str, tuple[int, int, int]] = {}
    for f, t in tiers.items():
        held_t = min(t, board.get(f, 0))
        shelf_t = 0
        if held_t < t:
            _payload = gs.shop.value
            for c in shop_payload_content_cards(_payload):
                if (getattr(c, 'faction', '') or '') == f:
                    shelf_t += 1
        out[f] = (t, held_t, shelf_t)
    return out


def line_distance(comp: Comp, gs: GameState) -> int:
    """distance(c) = need − held − shelf(需求张数 − 持有 − 货架可见可买)。
    held 取 board(场上)对阵营档位的占有(超档不计);shelf = 本回合 shop 中「缺档阵营」的可见件数(买走即 held,不计入刷出期望);逐档进度分解单一源 = ``tier_progress``。
    全局 clamp 是本函数的既有意口径——超持仓可跨档抵扣,与逐档 clamp 的缺口分解(proof.py)服务不同消费端。
    """
    prog = tier_progress(comp, gs)
    if not prog:
        return 0
    need = sum(p[0] for p in prog.values())
    held = sum(p[1] for p in prog.values())
    shelf = sum(p[2] for p in prog.values())
    return max(0, need - held - shelf)


def e_rounds(comp: Comp, gs: GameState,
             registry: DecisionV2Registry | None = None,
             session: StrategySession | None = None) -> float:
    """E_rounds(c) ≈ distance / per_round(per_round 见模块注释)。distance=0 → 0.0(已完成);p̄=0(该等级刷不出)→ inf(静态不可达;实测断供归 drought bail 旁路)。
    可负担窗的保利息线 = session resolved 链(``saturation_line(cap_resolved_of_session(session))``):旧 ``reg.interest_floor()`` 不随持卡语境动,买断制局刷新可负担窗被 50 金地板压死,囤金经本车道部分存活。
    ``session=None``(无 session 调用形态/旧测试桩)退注册表派生值,与既有调用形状零漂移。
    """
    reg = registry or DEFAULT_REGISTRY
    dist = line_distance(comp, gs)
    if dist <= 0:
        return 0.0
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        BENCH_CAPACITY,
    )
    p = 0.0
    for f in comp.core_faction_reqs:
        # 标签独立并集:1−∏(1−p_f)(联合概率高估为设计内承认近似,见模块注释)
        p_f = p_bar_faction(f, level_of(gs))
        p = p_f if p <= 0 else 1 - (1 - p) * (1 - p_f)
    if p <= 0:
        return math.inf
    from sr_od.application.currency_war.kernel.cw_economy import (
        cap_resolved_of_session,
        refresh_cost_effective,
        saturation_line,
    )
    # 刷价读 refresh_cost_effective(现值 None 退建模基价);禁在本判据内联第二份读式或裸魔数兜底。
    cost = refresh_cost_effective(gs=gs)
    if session is not None:
        floor = saturation_line(cap_resolved_of_session(session))
    else:
        floor = reg.interest_floor()
    affordable = max(0, (gold_of(gs) - floor) // cost)
    # 席空数 = bench_free_slots(跟随 BenchView.capacity,按实席数截断买刷);
    # bench 未观察 = None → 全席可用缺省(与停用槽表「未观察 = 全空」口径同向)。
    _free_raw = bench_free_slots(gs)
    bench_free = (BENCH_CAPACITY if _free_raw is None
                  else max(0, int(_free_raw)))
    rolls = min(affordable, bench_free)    # 买刷截断到 bench 空位
    per_round = (1 + rolls) * p
    return dist / per_round


#: P2 位面节点模板(economy.md §10.2;表缺/位面基准不符时的投影回退):
#: 实测表第 7 节点为「?」占位,按保守规则转战斗(未知多算一场损失 → 存活估计更短 → 门更紧)。
_P2_NODE_TEMPLATE: list[str] = ['battle', 'battle', 'encounter', 'reward',
                                'encounter', 'reward', 'battle', 'boss']

_ZERO_LOSS_NODE_KINDS: frozenset[str] = frozenset({'reward', 'supply'})


def node_loss_kind(node_type: str) -> str:
    """节点型 → 损血档归一(阈值层投影 cw_first_passage._loss_dist 消费,registry.p2_cond_loss_table 同表分档)。
    boss/遭遇→同名档;奖励/补给→零损档(投影日历轮照走、损血 0);其余(普通战斗/精英/缺读/'?' 占位)→ normal 档。
    未知战斗节点按 normal 档(战斗频率最高档),未知非战斗节点由调用方先归零损档——两类缺读不共用一个兜底。"""
    if node_type == 'boss':
        return 'boss'
    if node_type in ('encounter', 'encounter_v2', '遭遇'):
        return 'encounter'
    if node_type in _ZERO_LOSS_NODE_KINDS:
        return 'reward'
    return 'normal'

