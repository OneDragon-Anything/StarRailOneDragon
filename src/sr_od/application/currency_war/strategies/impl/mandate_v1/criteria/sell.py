"""criteria/sell——EV 卖面。两个动作发出位:sell_for_interest(凑息卖)、
funding_support_sell(支付能力变现)。
fail 方向:不可逆卖面缺输入 ⇒ 不评不卖;凑息卖无 fail-closed 输入面。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_economy import (
    bench_char_cost,
    next_interest_line,
    sell_refund,
)
from sr_od.application.currency_war.kernel.cw_exec_state import bench_slot_unit
from sr_od.application.currency_war.kernel.cw_merge_simulate import (
    count_merge_material_blocked,
    merge_material_reject_reason,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.sell_gate import (
    EMPTY_BOARD_SELL_GUARD_KEY,
    empty_board_sell_blocked,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn import predicates

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        GameState,
        Unit,
    )


def _slot_of(b: object, idx: int | None = None) -> int:
    """占席条目 → 卖出候选位键:条目在紧缩占席序(物理槽序)中的 0 基下标
    (Unit.slot 仅作信息位,发出侧经状态容器槽位表枚举对位还原)。"""
    return int(idx if idx is not None else 0)


def _star_of(b: object) -> int:
    """占席条目 → 星级(占位件缺省 1,资格门先拒,值不被消费)。"""
    u = bench_slot_unit(b)
    return int(getattr(u, 'star', 1) or 1) if u is not None else 1


def _cid_of(b: object) -> str:
    """占席条目 → 身份名(占位件 = '')。"""
    u = bench_slot_unit(b)
    return (getattr(u, 'char_id', '') or '') if u is not None else ''


def _deployed_units_of(state: GameState) -> list[Unit]:
    """场上单位域现读(行域紧缩;守卫/素材计数全场域共用同一次解析)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        deployed_rows_of,
    )
    front, back = deployed_rows_of(state)
    return [d for d in (*front, *back) if d is not None]


def sell_for_interest(gold: int, bench: list[BenchSlot],
                      cap_resolved: int,
                      k_members: tuple[str, ...],
                      state: GameState,
                      *,
                      prefer_names: tuple[str, ...] = (),
                      counters: dict | None = None,
                      exclude_names: frozenset[str] | set[str] = frozenset(),
                      defer_names: frozenset[str] | set[str] = frozenset(),
                      merge_guard_release: frozenset[str] | set[str] = frozenset(),
                      dedup_names: set[str] | None = None,
                      ) -> tuple[list[int], str]:
    """凑息卖·回拉动作发出点:金位触发——当前金未达下一利息档线才评资格
    (缺口 = 档线 − 当前金;已达满档/买断制返回 'not_needed');跨档止盈——
    仅「单件退金 ≥ 缺口」者可卖,取退金最小一张,无可行件拒因 'no_tier_gain'。
    资格 = 占位件物理门 ∧ 1★ ∧ 零重叠;``prefer_names`` 刚买件优先,
    ``defer_names`` 整体退出资格集(绝对跳过,非降序);counters 非 None 时记遥测分键。
    """
    # 空板止损守卫:板空帧卖储备换金 = 期权损失换零净金(1★ 全额退),弱劣拒帧;
    # deployed 解析一次,守卫与资格循环共用。
    _deployed = _deployed_units_of(state)
    if empty_board_sell_blocked(_deployed, counters=counters):
        return [], EMPTY_BOARD_SELL_GUARD_KEY
    _line = next_interest_line(int(gold or 0), cap_resolved)
    if _line is None:
        return [], 'not_needed'
    gap = _line - int(gold or 0)
    if gap <= 0:
        return [], 'not_needed'

    def _count(key: str, n: int = 1) -> None:
        if counters is not None:
            counters[key] = counters.get(key, 0) + n

    qualified: list[tuple[int, BenchSlot]] = []
    for i, b in enumerate(bench):
        # 占位件物理门(先于其余资格门短路):占席物品不可卖、无金币现值。
        if predicates.item_slot_unsellable(b):
            continue
        name = _cid_of(b)
        star = _star_of(b)
        if star != 1:
            continue
        if not predicates.zero_overlap(name, k_members):
            continue
        if name in exclude_names:
            continue   # 买面义务集成员禁入卖出资格集(防义务换手)
        if name in defer_names:
            _count('t3_protect_deferred')   # T3 同轮保留:回拉通道绝对跳过
            continue
        if merge_material_reject_reason(name, star, bench, _deployed) \
                and name not in merge_guard_release:
            if counters is not None:
                count_merge_material_blocked(counters, name, dedup_names)
            continue
        qualified.append((i, b))
    # 序:刚买件优先,其余 (star, 紧缩位=物理槽序) 升序。
    prefer = set(prefer_names)
    qualified.sort(key=lambda ib: (0 if _cid_of(ib[1]) in prefer else 1,
                                   _star_of(ib[1]), ib[0]))
    # 跨档止盈:单件退金 ≥ 缺口才卖,取退金最小的一张(并列取紧缩位靠前);
    # 无可行件 = 跨不了档的纯亏资产,一件不卖,拒因 'no_tier_gain';
    # 资格集空 = 无候选,拒因保持 ''(与「有候选凑不出档」分键)。
    if not qualified:
        return [], ''
    feasible: list[tuple[int, int]] = []
    for i, b in qualified:
        refund = sell_refund(1, bench_char_cost(bench_slot_unit(b)))
        if refund >= gap:
            feasible.append((refund, i))
    if not feasible:
        return [], 'no_tier_gain'
    sellback, best_idx = min(feasible)
    out = [best_idx]
    _count('t1_interest_emit_frames')
    _count('t1_interest_gap_total', gap)
    _count('t1_interest_sellback_total', sellback)
    if sellback >= gap:
        _count('t1_pullback_gold_ge_gstar')
    return out, ''


def funding_support_sell(gold: int, need_gold: int, bench: list[BenchSlot],
                         k_members: tuple[str, ...],
                         state: GameState,
                         *,
                         exclude_names: frozenset[str] | set[str] = frozenset(),
                         defer_names: frozenset[str] | set[str] = frozenset(),
                         merge_guard_release: frozenset[str] | set[str] = frozenset(),
                         counters: dict | None = None,
                         dedup_names: set[str] | None = None,
                         ) -> tuple[list[int], str]:
    """「支付能力变现」:触发 = gold < need_gold(骨架义务动作金不足),变现
    对象 = 与凑息卖同资格(占位件门 ∧ 1★ ∧ 零重叠);变现金作用于下一备战期
    义务动作,无对象 ⇒ 空。``exclude_names`` 禁入;``defer_names`` 仅降序
    放行(排候选末位,非禁卖);``merge_guard_release`` = 素材守卫旁路。
    """
    if gold >= need_gold:
        return [], 'not_needed'
    # 空板止损守卫:板空帧筹资卖出同弱劣拒帧;deployed 解析一次,
    # 守卫与资格循环共用。
    _deployed = _deployed_units_of(state)
    if empty_board_sell_blocked(_deployed,
                                counters=counters):
        return [], EMPTY_BOARD_SELL_GUARD_KEY
    out: list[int] = []
    remaining = need_gold - gold
    # T3 末位牺牲序:被保件稳定移尾(仅降序放行,非禁卖);位键 = 紧缩序下标。
    for i, b in sorted(enumerate(bench),
                       key=lambda t: (_cid_of(t[1]) in defer_names,
                                      _star_of(t[1]), t[0])):
        # 占位件物理门(先于其余资格门短路):占席物品不可卖、无金币现值。
        if predicates.item_slot_unsellable(b):
            continue
        name = _cid_of(b)
        star = _star_of(b)
        if star != 1:
            continue
        if not predicates.zero_overlap(name, k_members):
            continue
        if name in exclude_names:
            continue   # 买面义务集成员禁入卖出资格集
        if merge_material_reject_reason(name, star, bench, _deployed) \
                and name not in merge_guard_release:
            if counters is not None:
                count_merge_material_blocked(counters, name, dedup_names)
            continue
        out.append(_slot_of(b, i))
        remaining -= sell_refund(1, bench_char_cost(bench_slot_unit(b)))
        if remaining <= 0:
            break
    return out, ''
