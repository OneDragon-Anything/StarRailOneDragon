"""货币战争策略器 session 作用域键基建,三块:节点边界处理(:func:`handle_node_boundary`,
节点作用域键重置清单的唯一所有者,其他模块的键显式登记进清单表,禁散写重置逻辑)、
方向状态骨架(:func:`refresh_line_if_needed` 签名前置 / :func:`write_line_lock` 锁定写入 /
:func:`line_members_view` 名单读接口 / :func:`direction_comp_of` 现行方向读口)、
商店会话标记与机会清单存储(本模块只建存储,判定函数归商店会话域)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_comps import get_comp
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_units_of,
    deployed_rows_of,
    effective_node_pos,
    level_of,
)
from sr_od.application.currency_war.kernel.cw_intention import IntentionState
from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
    line_select,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    ShopOpportunity,
    StrategyState,
    state_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import Comp, Unit


# ============================================================ 节点边界处理


# 节点边界重置清单表:每行 = (StrategyState 属性名, 复位值)。
# 其他模块的节点作用域键在此显式登记,禁各自散写重置逻辑。
# 方向状态与单调事实(target_comp/plane2_started 等)不重置:锁定为一次性决策跨节点保留。
_NODE_SCOPE_RESET_TABLE: tuple[tuple[str, object], ...] = (
    ('shop_handled', None),
    ('shop_opportunities', ()),
    ('line_eval_signature', None),
    ('gold_ledger', None),
    ('shop_read_intent', False),
    ('shop_visit_restricted', False),
    ('shop_session_processing', False),
    ('shop_plugin_budget', 0),
    ('yield_plan', None),
    ('x_path_failed', False),
)


def handle_node_boundary(gs: GameState) -> None:
    """节点边界处理函数(备战/商店两决策入口各调同一函数):生效序位变化才执行
    (判重键 ``node_boundary_last_pos``),首次调用同样执行(重置全幂等),
    节点号未观察(None)不执行。
    """
    st = state_of(gs)
    _update_plane2_started(gs, st)
    cur = effective_node_pos(gs)
    if cur is None or st.node_boundary_last_pos == cur:
        return
    prev = st.node_boundary_last_pos
    st.node_boundary_last_pos = cur
    for attr, reset_value in _NODE_SCOPE_RESET_TABLE:
        setattr(st, attr, reset_value)
    # 商店随机态重开信号清扫:信号宿主 = gs.shop_randomized_pending,不在
    # StrategyState 重置表。只清戳 ≠ 当前生效序位的旧源;戳 == 当前序位 = 本节点
    # 推进时刚盖的新戳,保留交本帧重开位消费,一刀切会误清新源。
    sig_gen = gs.shop_randomized_pending
    if sig_gen is not None and sig_gen != cur:
        gs.shop_randomized_pending = None
    log.info('[cw][node-boundary] 节点切换 %s → %s,节点作用域键按清单复位',
             prev, cur)


# : 「第二位面已启动」置位序位下界(时点兜底口径):(位面,轮) 序位元组,均 1 基;
# : (2,1) 即 (2,*) 段最小序位,字典序 ≥ (2,1) ⇔ 首入第二位面段。
_PLANE2_START_MIN_POS: tuple[int, int] = (2, 1)


def _update_plane2_started(gs: GameState, st: StrategyState) -> None:
    """「第二位面已启动」布尔标志维护(单调置位,永不复位)。置位判据 = ``gs.node_hist_pos``
    (单调水位)首入 (2,*):标志语义是历史事实,现值可被纠偏写序中间态拉回,
    故用单调水位而非 ``effective_node_pos`` 现值。
    """
    hist = gs.node_hist_pos
    if hist is not None and hist >= _PLANE2_START_MIN_POS:
        st.plane2_started = True


def plane2_started_of(gs: GameState) -> bool:
    """「第二位面已启动」窗口谓词读口(置位后恒真;3.7 时点兜底消费)。"""
    return state_of(gs).plane2_started


# ============================================================ 方向状态骨架


@dataclass(frozen=True)
class LineMembersView:
    """方向状态读接口的返回视图:消费方消费同一视图,
    禁各自维护第二份名单与口径。
    """

    locked: bool               # 锁定旗标(锁定线槽非空)
    comp_name: str | None      # 锁定线名;未锁定 = None
    members: tuple[str, ...]   # 锁定线名单(core ∪ shared,注册表序去重);未锁定 = 空


def _held_units(gs: GameState) -> list[Unit]:
    """持有单位枚举(备战席 ∪ 场上;方向证据签名的持有读面)。"""
    units: list[Unit] = list(bench_units_of(gs))
    front, back = deployed_rows_of(gs)
    units.extend(front)
    units.extend(back)
    return units


def _direction_signature(gs: GameState, st: StrategyState) -> tuple:
    """方向证据签名:持有名单((char_id, star) 多重集排序)+ 装备 + 投资效果集 + 投资环境
    + 开局词缀/boss + 等级 + 节点号 + 锁定态。等级/环境/词缀/boss 入签名的原因:它们
    现进线分或概率表,变化而签名不变会幂等跳过漏重算。只做相等比较,排序保证顺序无关。
    """
    held = sorted((u.char_id, int(u.star)) for u in _held_units(gs))
    equips = gs.equips.value or ()
    strategies = gs.active_strategies.value or ()
    return (
        tuple(held),
        tuple(sorted(equips)),
        tuple(sorted(strategies)),
        gs.active_env.value or '',
        tuple(sorted(gs.enemy_affixes.value or ())),
        tuple(sorted(b for b in (gs.plane_bosses.value or ()) if b)),
        int(level_of(gs)),
        effective_node_pos(gs),
        st.target_comp,
    )


def _sync_derived_lock_cache(st: StrategyState) -> None:
    """kernel 派生缓存同步(``ist.locked_comp``/``ist.phase`` ← 锁定线槽 target_comp)。
    锁定 ⟺ ``st.target_comp`` 非 None;``phase`` 仅 locked/unlocked 两态。
    ist 缺席时每局全新创建:refresh 先于 flow 方向内务,首帧锁定时 ist 可能尚未就位。
    """
    ist = getattr(st, 'v3_intention', None)
    if not isinstance(ist, IntentionState):
        ist = st.v3_intention = IntentionState()
    name = st.target_comp.name if st.target_comp is not None else None
    ist.locked_comp = name or ''
    ist.phase = 'locked' if name else 'unlocked'


def _update_p2_pick_done(gs: GameState, st: StrategyState) -> None:
    """时点兜底触发分支:P2 起首次投资策略三选一完成侦测。基线 = P1 滑动基线
    (P1 帧持续覆写,进 P2 冻结),P2 集合增长即置位——滑动而非 P2 首帧快照,
    防开局三选一先于首个决策帧完成被吞进基线。防御位:无 P1 帧时以首帧现值兜底。
    """
    current = frozenset(gs.active_strategies.value or ())
    if not st.plane2_started:
        st.p2_pick_baseline = current   # P1 滑动基线(进 P2 冻结)
        return
    if st.p2_strategy_pick_done:
        return
    if st.p2_pick_baseline is None:
        st.p2_pick_baseline = current   # 防御位:P2 首帧前无 P1 帧(中断恢复的对局)
        return
    if current - st.p2_pick_baseline:
        st.p2_strategy_pick_done = True


def _recompute_line_state(gs: GameState, st: StrategyState) -> None:
    """方向状态重算(签名变化时执行;判据本体 = :mod:`line_select`)。锁定后只读锁定线,
    ``target_comp`` 非空时缓存同步后直接返回;未锁定态 = 全线算分取 top3 写候选快照
    (证据门:env∨carry∨插件 > 0 才入,零信号 = 空候选合法),锁定判定命中即写锁。
    """
    _sync_derived_lock_cache(st)
    if st.target_comp is not None:
        return
    _update_p2_pick_done(gs, st)
    held_chars = line_select.held_chars_of(gs)
    opening_ctx = line_select.opening_ctx_of(gs)
    candidates = line_select.compute_candidates(
        held_chars, opening_ctx, evidence_gate=True)
    st.line_candidates = candidates
    lock_name = line_select.evaluate_lock(
        candidates, held_chars, opening_ctx,
        plane2_started=st.plane2_started,
        p2_strategy_pick_done=st.p2_strategy_pick_done)
    if lock_name is not None:
        write_line_lock(gs, lock_name)


def refresh_line_if_needed(gs: GameState) -> None:
    """方向签名前置段,备战/商店两决策入口各挂;帧内时序 = 节点边界重置 → 本函数 → 决策。
    拼签名,与上次相同直接返回(幂等跳过),变化则重算方向状态。节点号在签名构成内,
    节点边界重置置失效签名后必重算。
    """
    st = state_of(gs)
    sig = _direction_signature(gs, st)
    if st.line_eval_signature == sig:
        return
    st.line_eval_signature = sig
    _recompute_line_state(gs, st)


def write_line_lock(gs: GameState, comp_name: str) -> None:
    """锁定写入(一次性决策;连带动作三件的唯一所有者,兼 ``target_comp`` 终态单写者)。
    已锁定 no-op,锁定名解析失败拒绝写入。连带:清 ``shop_handled``、候选快照清空停算、
    kernel 派生缓存同步,并同点清空过渡层——位面切换不触发,只挂钩终局锁定事件。
    """
    st = state_of(gs)
    if st.target_comp is not None:
        return
    comp = get_comp(comp_name)
    if comp is None:
        log.warning('[cw!][line-lock] 锁定线解析失败(%s),拒绝写入(按未锁定)',
                    comp_name)
        return
    st.target_comp = comp
    st.shop_handled = None
    st.line_candidates = ()
    # 过渡层清空的唯一出口(终局锁定写入点;幂等)
    st.transition_candidates = ()
    ist = getattr(st, 'v3_intention', None)
    if isinstance(ist, IntentionState):
        ist.transition_locked = ''
    _sync_derived_lock_cache(st)
    log.info('[cw][line-lock] 方向锁定 → %s(连带:清商店标记/快照清空停算/'
             '过渡层退役清空)',
             comp_name)


def line_members_view(gs: GameState) -> LineMembersView:
    """方向状态读接口:未锁定 → 空名单 + 未锁定旗标(消费方据此走件级评估路径);
    锁定 → 锁定线名单(core_chars ∪ shared_chars,注册表序去重)。
    """
    st = state_of(gs)
    comp = st.target_comp
    if comp is None:
        return LineMembersView(locked=False, comp_name=None, members=())
    members = comp.members
    return LineMembersView(locked=True, comp_name=comp.name, members=members)


def direction_comp_of(gs: GameState) -> Comp | None:
    """现行方向阵容读口,四层优先:① 锁定线 ``target_comp``;② 终局候选首位
    (``line_candidates``);③ 过渡锁定条目;④ 过渡候选首位。四层皆空 = None。
    「现行方向」类消费位统一经本读口,禁消费点自拼四层优先级。
    """
    st = state_of(gs)
    if st.target_comp is not None:
        return st.target_comp
    if st.line_candidates:
        comp = get_comp(st.line_candidates[0])
        if comp is not None:
            return comp
    from sr_od.application.currency_war.kernel.cw_intention import (
        transition_active_entries,
    )
    entries = transition_active_entries(st)
    return entries[0] if entries else None


# ============================================================ 商店会话标记与机会清单存储


def mark_shop_handled(gs: GameState) -> None:
    """商店会话标记写入(仅正常收工位调用):值 = 正常收工帧现读 ``effective_node_pos``
    (位面,轮)。异常退出/失读停机不写;节点号未观察(None)时 no-op。
    """
    st = state_of(gs)
    pos = effective_node_pos(gs)
    if pos is None:
        return
    st.shop_handled = pos


def clear_shop_handled(gs: GameState) -> None:
    """商店会话标记清除(存储口;调用方 = 解拦复核清标记与 :func:`write_line_lock` 连带动作)。"""
    state_of(gs).shop_handled = None


def shop_handled_for_current_node(gs: GameState) -> bool:
    """商店会话标记检查:本节点是否已正常收工处理。
    判定语义 = 值 ≠ 当前节点号视为未处理;跨节点失效由节点边界重置统一清值,
    本值比对作为双保险——标记写入后节点号已推进、边界函数尚未执行的窗口帧即失效。
    """
    st = state_of(gs)
    pos = effective_node_pos(gs)
    return pos is not None and st.shop_handled == pos


def record_shop_opportunity(gs: GameState, record: ShopOpportunity) -> None:
    """未消费机会清单追加记录(写入端 = 商店会话正常收工位)。
    追加序保留:同牌多次记录为独立行,消费端按牌名自取最近态。"""
    st = state_of(gs)
    st.shop_opportunities = tuple(st.shop_opportunities) + (record,)


def shop_opportunities_of(gs: GameState) -> tuple[ShopOpportunity, ...]:
    """未消费机会清单查询(只读快照;消费端 = 3.6 解拦复核)。"""
    return tuple(state_of(gs).shop_opportunities)


def clear_shop_opportunities(gs: GameState) -> None:
    """未消费机会清单清空(存储口):节点边界重置走清单表复位不经本函数,
    本函数 = 解拦消费后的销项口。"""
    state_of(gs).shop_opportunities = ()


__all__ = [
    'LineMembersView',
    'ShopOpportunity',
    'clear_shop_handled',
    'clear_shop_opportunities',
    'direction_comp_of',
    'handle_node_boundary',
    'line_members_view',
    'mark_shop_handled',
    'plane2_started_of',
    'record_shop_opportunity',
    'refresh_line_if_needed',
    'shop_handled_for_current_node',
    'shop_opportunities_of',
    'write_line_lock',
]
