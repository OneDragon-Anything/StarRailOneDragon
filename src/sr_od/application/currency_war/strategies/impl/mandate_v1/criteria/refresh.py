"""criteria/refresh——刷新面。
刷新链:判据(:func:`refresh_warranted`,三段式查表)→ 金线闸
(:func:`r2_budget`,预留由 :func:`r2_card_reserve` 供给,调用方装配)
→ 发射。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )


def refresh_warranted(state: GameState,
                      session: StrategySession) -> tuple[bool, str]:
    """三段式刷新判据:值得刷新 ⟺ 存在「当前星级 < 必要星级」的角色 ∧(等级 ∈
    当前停留目标的概率带 ∨ 等级 > 带上界);等级 < 带下界 = 升级优先不刷。
    P1 恒不刷;P2 未锁窗口 = 候选缺件驱动;金前提(R2 预算门)由调用方装配,
    返回 (是否值得刷, 拒因键)。
    """
    from sr_od.application.currency_war.data.cw_chars import get_char
    from sr_od.application.currency_war.data.cw_shop_odds import refresh_prob
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_units_of,
        deployed_rows_of,
        level_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        levelup,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
        state_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.session_scope import (
        line_members_view,
        plane2_started_of,
    )
    if not plane2_started_of(state):
        return False, 'p1_no_refresh'
    level = int(level_of(state))
    view = line_members_view(state)
    if not view.locked:
        # P2 未锁窗口:候选缺件驱动(概率带命中候选 top3 缺件)。
        held: set[str] = set()
        front, back = deployed_rows_of(state)
        for u in (*bench_units_of(state), *front, *back):
            if u is not None:
                held.add(str(u.char_id or ''))
        qualified: list[str] = []
        for comp_name in state_of(state).line_candidates:
            for m in _candidate_members(comp_name):
                if m in held:
                    continue
                ch = get_char(m)
                if ch is None or not ch.cost:
                    continue
                lo, _hi = levelup.prob_band_of_cost(int(ch.cost))
                if level >= lo and refresh_prob(level, int(ch.cost)) > 0.0:
                    qualified.append(m)
        if not qualified:
            return False, 'unlocked_no_qualified_gap'
        return True, ''
    # 锁定后:星级目标驱动(带归属绑定 = 当前停留目标的带)。
    target = levelup.stay_target_of(state)
    if target is None:
        return False, 'no_star_target'
    lo, _hi = levelup.prob_band_of_cost(target[2])
    if level < lo:
        # ①带下界 > 当前等级 → 升级优先,本判据不刷。不设「凑金在途放行刷」支:
        # 放行会烧掉凑金、升级永久 defer(金被刷到带下界)的饿死环;
        # 推迟期攒金收敛(每轮节点收入,金上涨吃息),非死锁。
        return False, 'stay_gate_upgrade_first'
    # ②等级 ∈ 带 / ③等级 > 带上界(被推过,单调不可降——当前即剩余可达最优):
    # 主式为真,照样刷。
    return True, ''


def _candidate_members(comp_name: str) -> tuple[str, ...]:
    """候选线成员解析:注册表线 → 终局成员集(``comp.members``);
    空名/注册表外线名 → 空元组。"""
    from sr_od.application.currency_war.kernel.cw_comps import get_comp
    comp = get_comp(comp_name) if comp_name else None
    if comp is not None:
        return comp.members
    return ()


def r2_budget(gold: int, reserve: int, refresh_cost: int) -> bool:
    """付费刷新预算门(r2;分支①=门关闭)。金−预留 ≥ 刷价才批。"""
    return gold - reserve >= refresh_cost


def _entry_cid(x: object) -> str:
    """占席条目 → 身份名(bench 占席条目 = BenchSlot 解包,deployed 行域
    单位直读;P4 状态容器形统一读点)。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    if getattr(x, 'kind', None) is not None:
        u = bench_slot_unit(x)
        return (getattr(u, 'char_id', '') or '') if u is not None else ''
    return (getattr(x, 'char_id', '') or '')


def _entry_star(x: object) -> int:
    """占席条目 → 星级(bench 占席条目 = BenchSlot 解包,deployed 直读)。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    if getattr(x, 'kind', None) is not None:
        u = bench_slot_unit(x)
        return int(getattr(u, 'star', 1) or 1) if u is not None else 1
    return int(getattr(x, 'star', 1) or 1)


def qualified_member_costs(buy_members: tuple[str, ...],
                           bench: list, deployed: list,
                           level: int) -> list[int]:
    """合格集成员费带 = 未 2★ 成型 ∧ 该级可刷出(refresh_prob>0)成员的
    注册表 cost 列表;注册表缺项/无 cost 成员跳过。返回升序列表,
    空列表 = 合格集空(该级无可追成员)。
    """
    from sr_od.application.currency_war.data.cw_chars import get_char
    from sr_od.application.currency_war.data.cw_shop_odds import refresh_prob

    costs: list[int] = []
    for m in buy_members:
        ch = get_char(m)
        if ch is None or not ch.cost:
            continue
        copies = [c for c in list(bench) + list(deployed)
                  if _entry_cid(c) == m]
        if any(_entry_star(c) >= 2 for c in copies):
            continue
        if refresh_prob(int(level), int(ch.cost)) <= 0.0:
            continue
        costs.append(int(ch.cost))
    return sorted(costs)


def r2_card_reserve(state: GameState) -> int:
    """R2 预算门卡价预留 ρ = 当前停留目标实费档(``stay_target_of`` 返回的
    target[2],变费卡随档);未锁窗口 stay_target 恒空 → ρ = 0(口径而非缺省)。
    ⚠ 本 ρ 与 ``statefn/s_line.py`` 的 ``rho``(整买价值率)同名异义,勿接错源。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        levelup,
    )
    target = levelup.stay_target_of(state)
    return int(target[2]) if target is not None else 0
