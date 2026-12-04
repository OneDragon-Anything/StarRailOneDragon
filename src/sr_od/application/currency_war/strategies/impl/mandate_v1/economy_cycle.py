"""经济循环总模型(储备制):金 g 超过储备上限 R* 的部分 ``(g − R*)+``
是死钱,义务 = min((g − R*)+, C_t)。C_t 通道容量 = 非期权可买账 +
备战空位填补账 + 刷价×刷新预算;升级支出不经容量预算。容量只计
当帧跨档件与 3合1 合成件(期权件不计,合成件不占槽),按 bench
空槽逐件扣减。本模块不改刷新帽。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sr_od.application.currency_war.kernel.cw_economy import (
    refresh_cost_effective,
    reserve_cap,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_entries_of,
    bench_free_slots,
    deployed_rows_of,
    gold_of,
    shop_payload_content_cards,
)
from sr_od.application.currency_war.kernel.cw_registry import (
    DEFAULT_REGISTRY,
    DecisionV2Registry,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )


def _crosses_engine_tier(gs: GameState, name: str) -> bool:
    """店内件「当帧跨档」判定:买入后四体系达成数 +1 才算真。
    板面羁绊计数取 state.board,候选贡献 = 角色阵营/流派 ∩
    TRANSITION_TRAITS(与 scoring._cand_system_bonds 同口径)。"""
    from sr_od.application.currency_war.data.cw_chars import get_char
    from sr_od.application.currency_war.kernel.cw_deploy_logic import (
        TRANSITION_TRAITS,
        engines_count,
    )
    ch = get_char(name)
    if ch is None:
        return False
    bonds = set(ch.factions or ()) | set(ch.schools or ())
    fac = dict(gs.board.value or {})
    if not (bonds & {b for b, _t in TRANSITION_TRAITS}):
        return False
    front, back = deployed_rows_of(gs)
    dep_names = {d.char_id for d in (*front, *back) if d is not None}
    before = engines_count(fac, dep_names)
    for b in bonds:
        fac[b] = fac.get(b, 0) + 1
    after = engines_count(fac, dep_names)
    return after > before


def _scan_shop_buy_accounts(gs: GameState,
                            registry: DecisionV2Registry,
                            ) -> tuple[list[int], list[int]]:
    """店内件两路账单一次扫描(防双计;调用方按需取路):
    - countable:非期权正账件费用 = 当帧跨档 ∪ 3合1 合成(合成件不占槽);
    - fill:其余件的备战空位填补费用;升序返回(容量口径取最便宜 k 件
      = 保守侧)。满槽帧不再扩账。
    """
    costs: list[int] = []
    fill: list[int] = []
    from sr_od.application.currency_war.kernel.cw_economy import card_cost
    from sr_od.application.currency_war.kernel.cw_merge_simulate import (
        will_merge_on_buy,
    )
    _entries = bench_entries_of(gs)
    _payload_cards = shop_payload_content_cards(gs.shop.value)
    # 席空数取 bench_free_slots:bench 未观察(None)→ 回退 registry 基线;
    # 已观察帧跟随 BenchView.capacity 的实席数。
    _free_raw = bench_free_slots(gs)
    bench_free = (registry.bench_capacity if _free_raw is None
                  else max(0, int(_free_raw)))
    front, back = deployed_rows_of(gs)
    _deployed_units = [d for d in (*front, *back) if d is not None]
    for sc in _payload_cards:
        name = getattr(sc, 'name', '') or ''
        if not name:
            continue
        merge = will_merge_on_buy(sc, _entries, _deployed_units)
        if merge:
            costs.append(card_cost(sc))   # 合成件不占槽
            continue
        if bench_free <= 0:
            continue    # A-1/A-2:未跨档期权件与满槽帧均不扩账
        bench_free -= 1
        if _crosses_engine_tier(gs, name):
            costs.append(card_cost(sc))
        else:
            fill.append(card_cost(sc))
    fill.sort()
    return costs, fill


def _countable_buy_costs(gs: GameState, session: StrategySession | None,
                         registry: DecisionV2Registry) -> list[int]:
    """店内「非期权」正账件费用表:当帧跨档件(买入后四体系达成数 +1)
    ∪ 3合1 合成件(买入即 2★ 完成,价值在星级阶梯非板面差分)。
    """
    return _scan_shop_buy_accounts(gs, registry)[0]


def bench_fill_account(gs: GameState, registry: DecisionV2Registry) -> int:
    """O1 备战空位填补通道的容量分量:富余帧备战有空位时,店内其余件
    (非跨档非合成)按费用升序取「剩余空槽」件的费用和计入 C_t——
    无目标帧的容量不再结构性为 0。
    依据:富余段买 1★ 退全款 + 利息不减(利息帽截断),已实现成本 0、
    收益 ≥ 0,弱占优。
    """
    return sum(_scan_shop_buy_accounts(gs, registry)[1])


def channel_capacity(gs: GameState, session: StrategySession,
                     registry: DecisionV2Registry) -> int:
    """C_t = 非期权可买账 + 备战空位填补账 + 刷价×刷新预算。
    C_t 无升级分量:升级支出不经容量预算,由升级资金线门(花后守
    ``saturation_line``)与刷新判据资金序另行保护;刷新分量取
    ``refresh_ev_budget`` 预算式。接缝符号函数内懒 import 自 cw_economy
    ——monkeypatch 重钉 cw_economy 符号后属性动态解析,拦截语义不变。
    """
    from sr_od.application.currency_war.kernel import cw_economy as _ke
    total = 0
    total += sum(_countable_buy_costs(gs, session, registry))
    total += bench_fill_account(gs, registry)
    rolls = _ke.refresh_ev_budget(gs, session)
    total += refresh_cost_effective(gs=gs) * rolls
    return total


def overflow(gs: GameState, session: StrategySession) -> int:
    """富余段 (g − R*)+:义务压力的原料;≤0 = 无义务帧。
    R* 来自 kernel cw_economy.reserve_cap(模块级 import,纯查表无桩点)。"""
    return max(0, gold_of(gs) - reserve_cap(gs, session))


def obligation(gs: GameState, session: StrategySession,
               registry: DecisionV2Registry) -> int:
    """义务花销 f = min((g − R*)+, C_t);0 = 无义务。"""
    r = overflow(gs, session)
    if r <= 0:
        return 0
    return min(r, channel_capacity(gs, session, registry))



def disclose_budget(state: Any, session: StrategySession,
                    registry: DecisionV2Registry | None = None) -> None:
    """预算现算 + 遥测披露面写点:四字段 + 键戳是遥测披露,禁作决策
    输入(决策输入 = obs 黑板 + session 状态容器直读)。
    - ``state``:session 状态容器;None = 缺省取 ``game_state_of(session)``;
    - reserve_cap/obligation:现算值幂等覆写(同帧同值,重入无副作用);
    - overflow:``max(0, gold − reserve_cap)`` 直算,禁再调
      ``economy_cycle.overflow``(内部再调 reserve_cap,双算分叉);
    - 键戳 (plane, round) 变更 ⇒ spent/reason 先清零再盖新戳;同键
      重入不清 spent;
    - ``registry``:None → DEFAULT_REGISTRY,各接缝须用同一实例。
    """
    from sr_od.application.currency_war.kernel.cw_economy import (
        reserve_cap,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
        gold_of,
        plane_of,
        round_num_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.economy_cycle import (
        obligation,
    )
    reg = registry or DEFAULT_REGISTRY
    gs = state if state is not None else game_state_of(session)
    st = state_of(session)
    key = (plane_of(gs), round_num_of(gs))
    if st.v3_disclosure_key != key:
        st.v3_release_spent = 0
        st.v3_release_reason = ''
        st.v3_disclosure_key = key
    cap = int(reserve_cap(gs, session))
    st.v3_reserve_cap = cap
    st.v3_reserve_overflow = max(0, gold_of(gs) - cap)
    st.v3_release_budget = int(obligation(gs, session, reg))


def disclose_budget_at_shop_frame(state: Any, session: StrategySession,
                                  registry: DecisionV2Registry | None = None,
                                  ) -> None:
    """店开观察帧披露覆写(双写语义第二写点)。
    备战决策入口披露帧处于关店态,gold 仅店开态可信(关店读空 →
    缺省 0),overflow/obligation 在 prep 帧恒 0 是「金未采」占位,非真 0。
    本写点在商店入口观察帧(店开,gold 为真值)走同一现算链重算并
    覆写三预算字段;键戳同轮 ⇒ 不清 spent(轮界清零由键戳承载)。
    调用方 = cw_screen_buy_cards 段顶(best-effort,失败保留 prep 值)。
    """
    disclose_budget(state, session, registry)
