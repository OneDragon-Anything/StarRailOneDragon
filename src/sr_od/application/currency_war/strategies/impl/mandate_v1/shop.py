"""cw4 商店会话循环 decide_shop_action:一次会话 = 开店动作到关店动作之间的全部商店域决策,
跨刷新重进(op 级)延续同一会话(刷新导致的 op 重进仍是同一会话),会话终结 = 输出关店动作。
入口统一行为 = 首查 visit 内务与 shop_handled 标记(已处理 → 立即关店;受限访问帧豁免)。
店内可做 = 买牌/卖备战席/刷新;店内不做 = 卖场上角色、点消耗品、拖角色上阵、购买经验
(商店画面不买经验,升级在备战画面做)。
"""
from __future__ import annotations

import contextlib
import math
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_shop_odds import (
    expected_refreshes_for_card,
    reencounter_window_frames,
    refresh_prob,
)
from sr_od.application.currency_war.kernel import cw_intention
from sr_od.application.currency_war.kernel.cw_board_by_row import board_by_row
from sr_od.application.currency_war.kernel.cw_bond_equips import (
    achieved_tiers,
    recount_activation_tagged,
    unit_bond_tags,
)
from sr_od.application.currency_war.kernel.cw_comps import (
    carry_set,
    get_comp,
)
from sr_od.application.currency_war.kernel.cw_deploy_logic import (
    deployed_bond_counts,
    record_fresh_buy,
)
from sr_od.application.currency_war.kernel.cw_economy import (
    bench_char_cost,
    card_cost,
    effective_refresh_prob,
    in_must_spend_zone,
    interest,
    refresh_cost_effective,
    sell_refund,
)
from sr_od.application.currency_war.kernel.cw_exec_state import BENCH_CAPACITY
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchSlot,
    GameState,
    Unit,
    bench_entries_of,
    deployed_rows_of,
    effective_node_pos,
    gold_of,
    level_of,
    max_units_of,
    round_num_of,
    shop_payload_content_cards,
)
from sr_od.application.currency_war.kernel.cw_merge_simulate import (
    merge_material_stale_names,
    same_star_count,
    star_base_copies,
)
from sr_od.application.currency_war.kernel.cw_reward_node import (
    reward_node_suppressed,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionBuyCardParam,
    CwActionCloseShopParam,
    CwActionRefreshShopParam,
    CwActionSellBenchParam,
    ShopCard,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
    deploy_plan,
    entry,
    line_select,
    mandate,
    proof,
    sell_gate,
    session_scope,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.audit import (
    provisional,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
    buy as crit_buy,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import contracts
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
    refresh as crit_refresh,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
    shop_session as shop_sess,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
    stockpile as crit_stockpile,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.sell_candidates import (
    sell_line_membership,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

if TYPE_CHECKING:
    from collections.abc import Callable

from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn import (
    predicates,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.interest import (
    saturation_line,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.vopt import (
    refund_full_star_ok,
)

_CW = CurrencyWarService()


def _deployed_units_of(gs: GameState) -> list[Unit]:
    """上场单位域紧缩序(行域 front_row+back_row,前排在前;本模块单一读点)。"""
    front, back = deployed_rows_of(gs)
    return [d for d in (*front, *back) if d is not None]

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import (
        Comp,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        GameState,
        Unit,
    )
    from sr_od.application.currency_war.kernel.cw_vocab import Action
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )

# ===== 商店截断语义 =====
# 发刷新动作即终结本次访问;CwActionCloseShopParam 恒可用。名-槽一致性复检
# 在执行侧 cw_shop_action_ops 的 proposal-vs-expected 断言。


def _r2_card_reserve(gs: GameState) -> int:
    """R2 预算门卡价预留 ρ(单一源 = criteria/refresh.r2_card_reserve):停留目标实费档,未锁窗口恒 0。"""
    return crit_refresh.r2_card_reserve(gs)


#: 冷启动臂成员域 = 过渡库全体条目见即买并集。
#: 死循环防线:见即买 → 持有 → 计分 > 0 → 候选形成。
_COLD_START_NAMES: frozenset[str] = cw_intention.transition_library_buy_now_union()


def _cold_start_member(name: str) -> bool:
    """冷启动成员域判定(键域改造):成员 ∈ 过渡库见即买并集。"""
    return name in _COLD_START_NAMES


def _merge_pair_names(bench: list[BenchSlot],
                      deployed: list[Unit]) -> set[str]:
    """合成可触发名集:全局面(bench∪deployed)同名同星副本恰 2 张(任一星档计数 == 2)的角色名,
    3★ 档不收。星级 None 视同 1★、char_id None 视同 ''(与 _cnt 同口径);资格维不在本谓词,
    调用方各自过滤——只有 2★ 档凑满进度的名买 1★ 不触发合成,勿混入 1★ 通道。
    """
    counts: dict[str, dict[int, int]] = {}
    for c in list(bench) + list(deployed):
        u = mandate._slot_unit(c) \
            if getattr(c, 'kind', None) is not None else c
        cid = (getattr(u, 'char_id', '') or '') if u is not None else ''
        star = int(getattr(u, 'star', 1) or 1) if u is not None else 1
        counts.setdefault(cid, {})
        counts[cid][star] = counts[cid].get(star, 0) + 1
    return {n for n, ss in counts.items()
            if ss.get(1, 0) == 2 or ss.get(2, 0) == 2}


def _frame_search_windows(session: StrategySession, gs: GameState,
                          registry, counters: dict) -> tuple[frozenset[int],
                                                            frozenset[int]]:
    """帧级搜索窗口:费档在窗内 ⟺ 该级命中率 ≥ ω×峰值级命中率(判据 = statefn/odds 的
    card_search_window)。空集 = 真无窗口帧(该级全部费档归零),非门控。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.odds import (
        card_search_window,
        tier_search_window,
    )
    level = level_of(gs)
    omega = registry.omega_collapse_ratio
    return (tier_search_window(level, omega),
            card_search_window(level, omega))


def _refresh_block_key(gs: GameState, gold: int, bench_used: int) -> tuple:
    """刷新负结果记忆比对键(载体 = StrategyState.refresh_blocked):= (生效节点序位
    effective_node_pos 现值, 会话金位, 备战席占席数, 星级目标键 unfinished_star_targets)
    ——任一分量变化即键变、旧记忆失效。取值时机 = 置位帧与消费帧各现读一次,禁快照跨帧复用。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        levelup as _lvl,
    )
    targets = tuple(sorted(
        (t[0], int(t[1])) for t in _lvl.unfinished_star_targets(gs)))
    return (effective_node_pos(gs), int(gold), int(bench_used), targets)


def shop_unbought_reasons(gs: GameState,
                          comp: Comp | None,
                          k_members: tuple[str, ...],
                          ) -> dict[str, str]:
    """商店波未买牌拒因串(遥测字段 shop_rejects 生产端):未买牌名 → 拒因标签——缺口件
    missing_unaffordable(金不足)/missing_bench_full(席满无可腾)/missing_no_path(金席俱足仍未
    发出 = 异常态须查);已持有按形态细分(star_goal_met/merge_ready/stockpile_* 等);线外件与阵容 None = non_line。
    """
    bench = bench_entries_of(gs)
    deployed = _deployed_units_of(gs)
    owned = ({mandate._slot_cid(b) for b in bench}
             | {d.char_id or '' for d in deployed})
    gold = gold_of(gs)
    bench_free = BENCH_CAPACITY - len(bench)
    out: dict[str, str] = {}
    for card in shop_payload_content_cards(gs.shop.value):
        name = card.name or ''
        if not name or name in out:
            continue
        if name in k_members:
            if name in owned:
                # 线内已持有按持有形态细分拒因(与同帧实际动作一致):
                # 锁定后星级达标 → star_goal_met(优先);同星恰 2 张且无 2★ → merge_unaffordable/merge_ready;
                # 恰 1 张 1★ → stockpile_bench_full/stockpile_unaffordable/stockpile_ready;其余 → owned。
                copies = []
                for c in bench:
                    u = mandate._slot_unit(c)
                    if u is not None and (u.char_id or '') == name:
                        copies.append(u)
                for d in deployed:
                    if (d.char_id or '') == name:
                        copies.append(d)
                _need = (getattr(comp, 'need_star', None) or {}).get(name) \
                    if comp is not None else None
                if _need is not None \
                        and session_scope.line_members_view(gs).locked \
                        and max(int(c.star or 1) for c in copies) >= _need:
                    out[name] = 'star_goal_met'
                    continue
                cnt1 = sum(1 for c in copies if (c.star or 1) == 1)
                cnt2 = len(copies) - cnt1
                cost = min((card_cost(c))
                           for c in shop_payload_content_cards(gs.shop.value)
                           if (c.name or '') == name)
                if len(copies) == 2 and cnt2 == 0:
                    out[name] = ('merge_unaffordable' if gold < cost
                                 else 'merge_ready')
                elif cnt1 == 1 and cnt2 == 0:
                    if bench_free <= 0:
                        out[name] = 'stockpile_bench_full'
                    elif gold < cost:
                        out[name] = 'stockpile_unaffordable'
                    else:
                        out[name] = 'stockpile_ready'
                else:
                    out[name] = 'owned'
                continue
            cost = min((card_cost(c)) for c in shop_payload_content_cards(gs.shop.value)
                       if (c.name or '') == name)
            if bench_free <= 0:
                out[name] = 'missing_bench_full'
            elif gold < cost:
                out[name] = 'missing_unaffordable'
            else:
                out[name] = 'missing_no_path'
        else:
            out[name] = 'non_line'
    return out


def count_material_stale(counters: dict, session: StrategySession,
                         bench: list[BenchSlot],
                         deployed: list[Unit],
                         round_num: int) -> None:
    """滞留素材观测分键(纯观测,只写 counters/session 记忆,零行为面;只进商店决策帧,备战帧不计):
    merge_material_stale = 素材对(同名同 1★ ≥2)在场的决策帧计数(名×帧);merge_material_stale_ge2 =
    跨轮仍滞留计数(合成后停止增长,滞留时长由判读端按键差分读)。跨轮记忆 = session.cw4_stale_seen_rounds,名离场即清。
    """
    _stale_names = merge_material_stale_names(bench, deployed)
    if _stale_names:
        counters['merge_material_stale'] = \
            counters.get('merge_material_stale', 0) + len(_stale_names)
    _seen = getattr(state_of(session), 'cw4_stale_seen_rounds', None)
    if _seen is None:
        _seen = {}
        state_of(session).cw4_stale_seen_rounds = _seen
    for _sn in _stale_names:
        _prev = _seen.get(_sn)
        if _prev is not None and _prev < round_num:
            counters['merge_material_stale_ge2'] = \
                counters.get('merge_material_stale_ge2', 0) + 1
    for _sn in [k for k in _seen if k not in _stale_names]:
        del _seen[_sn]
    for _sn in _stale_names:
        _seen[_sn] = round_num


def _obligation_book(session: StrategySession) -> dict:
    """义务类买入镜像簿读口(单一源 = sell_gate.obligation_book_of)。"""
    return sell_gate.obligation_book_of(session)


# ===== 缺口面装载(2★ 直出现货比较子 + s_reserve 拒绝对价)=====

def spot2_direct_out_card(cands: list[ShopCard], name: str, level: int,
                          c_eff: int) -> ShopCard | None:
    """j=1 帧的同名 2★ 直出现货比较子:现货账(星级费用实付)≤ DIY 账(2 张 1★ 基价 + 付费刷新
    期望 c_eff·E)⇔ 发卡。p=0 帧 E=0 = 该级 DIY 结构性不可达(非「零刷新成本」)→ None 维持拒;
    只裁「值不值」,买不买仍走分支内金闸/腾席。A/B 面:基线经 monkeypatch 置恒 None 关闭(fixtures/cw_ab.py)。
    """
    char = _CW.get_char(name)
    if char is None or not char.cost:
        return None
    base = int(char.cost)
    cands2 = [c for c in cands if (c.star or 1) == 2]
    if not cands2:
        return None
    if refresh_prob(level, base) <= 0.0:
        return None
    diy = 2 * base + c_eff * expected_refreshes_for_card(
        level, base, target_star=2, owned=1)
    spot = cands2[0]
    return spot if (spot.cost or 3 * base) <= diy else None


#: p=0 帧再遇窗无界时的入账上限(计入累计会稀释均值读数);
#: 概率可行帧的窗 ≤ 10^3 量级,远达不到此值。
_REMEET_WINDOW_CAP_FRAMES: int = 999_999


def _s_reserve_remeet_frames(level: int, bench, deployed,
                             card: ShopCard) -> int:
    """s_reserve 拒帧的对价侧遥测:被拒现货的再遇窗(自然帧,ceil)。纯遥测累计,禁决策判据消费;
    held 折算 = 全局面同名基础副本数(1★×1/2★×3/3★×9),窗式 = reencounter_window_frames。
    """
    name = card.name or ''
    char = _CW.get_char(name)
    base = int(char.cost) if char is not None and char.cost \
        else card_cost(card)
    held = 0
    for c in list(bench) + list(deployed):
        if c is None:
            continue
        u = mandate._slot_unit(c) \
            if getattr(c, 'kind', None) is not None else c
        if u is None or (u.char_id or '') != name:
            continue
        held += star_base_copies(u.star)
    win = reencounter_window_frames(level, base, held)
    if not math.isfinite(win):
        return _REMEET_WINDOW_CAP_FRAMES
    return int(math.ceil(win))


# ===== 结算线地板(discretionary 买分支的买后裸金下界)=====

def check_settlement_line(gold: int, cost: int, g_star: int) -> tuple[bool, str]:
    """结算线地板:买后裸金不出息律饱和线(gold − cost ≥ g*;g* 由调用方传 saturation_line(cap_resolved)
    派生,禁字面 50——利息帽参数化,买断制 g*=0 时 no-op)。与 s_reserve 账面不同源勿统一;
    ②(b) 当轮档地板(cost ≤ gold − 10×⌊gold/10⌋)是另一形状,不合流。
    """
    if gold - cost < g_star:
        return False, 'settlement_line'
    return True, ''


# ===== 会话循环 =====


#: 机会清单的序类值域。
ORDER_CLASSES: frozenset[str] = frozenset({
    'order_1', 'order_2', 'order_3', 'order_4', 'order_5',
})

#: 会话内累积机会清单的暂存 scratch 键,收工时按收工时牌面过滤后落库。
_BLOCKED_SCRATCH_KEY: str = 'shop36_blocked_records'


def _face_names(gs: GameState) -> set[str]:
    """当前牌面名集(收工清单过滤/店内段验证消费)。"""
    return {c.name or '' for c in shop_payload_content_cards(gs.shop.value)}


def _session_close(gs: GameState, st, counters: dict) -> CwActionCloseShopParam:
    """会话收工:机会清单 = 会话内暂存记录按收工时牌面过滤后落库(会话内刷新后旧牌面记录
    消亡);读数会话(意图标记 ∧ 本会话零处理动作)与受限 visit 不置 shop_handled,其余
    正常收工置;收尾清读数意图/处理旗标(受限 visit 标记下一 visit 入口重取快照)。
    """
    def _count(key: str) -> None:
        counters[key] = counters.get(key, 0) + 1

    _pending = st.scratch.pop(_BLOCKED_SCRATCH_KEY, []) \
        if isinstance(st.scratch, dict) else []
    _face = _face_names(gs)
    st.shop_opportunities = tuple(
        rec for rec in _pending if rec.card_name in _face)
    if st.shop_read_intent and not st.shop_session_processing:
        _count('shop_close_read_noop')
    elif not st.shop_visit_restricted:
        session_scope.mark_shop_handled(gs)
    st.shop_read_intent = False
    st.shop_session_processing = False
    if gold_of(gs) >= 10:
        _count('shop_visit_idle_gold')
    return CwActionCloseShopParam()


def _session_upgrade_check(gs: GameState, session: StrategySession,
                           counters: dict, verdict: tuple) -> Action | None:
    """会话内升级意图出口:商店画面不买经验,升级在备战画面做——本函数只判定 + 关店转场
    (资格门全链判定单一源 = criteria.levelup.upgrade_gate_verdict,经 verdict 传入)。
    命中 ∧ 可发射 → 关店且不置 handled 标记(升级转场非「事情办完」);金不足(不卖牌凑金)/未命中 → None。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        levelup,
    )
    _verdict, _arm, _clicks, _cost = verdict
    if _verdict == levelup.GATE_EMIT:
        # 升级转场关店:不置 handled 标记、不写机会清单——本次关店是升级转场,
        # 商店尚未「事情办完」。
        counters['levelup_transition_close'] = \
            counters.get('levelup_transition_close', 0) + 1
        state_of(gs).shop_read_intent = False
        return CwActionCloseShopParam()
    return None


def decide_shop_action(gs: GameState, session: StrategySession,
                       config: object, *, registry=None) -> Action:
    """商店会话单动作决策:全函数 f(期望态) → 恰一个动作,永不返回 None;「无动作可做」=
    CwActionCloseShopParam 终结动作(恒可用)。每帧按序评估:unknown 窗闸 → visit 入口内务 →
    会话标记门 → 前置升级检查 → 统一买入六序 → 三段式刷新判据 → 收工;刷新 = 访问终结,重进仍是同一会话。
    """
    if getattr(state_of(session), 'cw4_counters', None) is None:
        state_of(session).cw4_counters = {}
    _st = state_of(session)
    counters: dict = _st.cw4_counters

    def _count(key: str) -> None:
        counters[key] = counters.get(key, 0) + 1

    # ---- 1 全 unknown 窗第二线 ----
    _payload_u = gs.shop.value
    if _payload_u is not None and any(
            s.kind == 'unknown' for s in _payload_u.cards):
        return CwActionCloseShopParam()

    # ---- 2 visit 入口内务(读数协议③ + 会话域快照 + 店内段验证)----
    shop_sess.sync_gold_ledger(gs)
    if shop_sess.anchor_gold_ledger_if_new_visit(gs):
        _cap_snap = max_units_of(gs)
        _dep_n = len(_deployed_units_of(gs))
        _st.shop_plugin_budget = (_cap_snap - _dep_n) if _cap_snap else 0
        shop_sess.shop_recheck_drop_off_face(gs)
        # 优先级不足·金语境的解拦签名轴,重开店后首帧评:关门态读不到货架,
        # 签名已变 = 旧货架记录销项,买入臂照常自评。
        shop_sess.shop_recheck_face_signature(gs)
        from sr_od.application.currency_war.strategies.impl.mandate_v1.bridge import (
            launch_restricted_session_active,
        )
        _st.shop_visit_restricted = launch_restricted_session_active(gs)
        if _st.shop_visit_restricted:
            _count('shop_visit_restricted_frame')

    # ---- 3 会话标记门(契约 A 入口统一行为)----
    if not _st.shop_visit_restricted \
            and session_scope.shop_handled_for_current_node(gs):
        _st.shop_read_intent = False
        return CwActionCloseShopParam()

    # ---- 3.5 店内合成结果帧检测(读数协议②合成族;不分源含买入致合成)----
    shop_sess.detect_merge_result_frame(gs)

    # ---- 4 前置升级检查(升级意图出口)----
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        levelup as _crit_levelup,
    )
    _up_verdict, _up_arm, _up_clicks, _up_cost = \
        _crit_levelup.upgrade_gate_verdict(gs, session, registry=registry,
                                           counters=counters)
    _up = _session_upgrade_check(
        gs, session, counters, (_up_verdict, _up_arm, _up_clicks, _up_cost))
    if _up is not None:
        return _up

    # ---- 5 统一买入策略六序(契约 E)----
    _reg = registry
    if _reg is None:
        from sr_od.application.currency_war.kernel.cw_registry import (
            DEFAULT_REGISTRY,
        )
        _reg = DEFAULT_REGISTRY
    gold = shop_sess.session_gold(gs)
    bench = bench_entries_of(gs)
    deployed = _deployed_units_of(gs)
    bench_names = [mandate._slot_cid(b) for b in bench]
    deployed_names = [d.char_id or '' for d in deployed]
    bench_free = BENCH_CAPACITY - len(bench)
    owned = set(bench_names) | set(deployed_names)

    def _cnt(name: str, star: int) -> int:
        """同名同星副本计数(全局面 bench∪deployed;现行单一源)。"""
        n = 0
        for c in bench:
            u = mandate._slot_unit(c)
            if u is not None and (u.char_id or '') == name \
                    and (u.star or 1) == star:
                n += 1
        for d in deployed:
            if (d.char_id or '') == name and (d.star or 1) == star:
                n += 1
        return n

    cap_resolved = mandate._cap_of(session)
    g_star = saturation_line(cap_resolved)
    _cap_hold_now = cw_intention.locked_buy_cap_hold(gs)
    _ist = getattr(_st, 'v3_intention', None)

    _line_view = session_scope.line_members_view(gs)
    _cap_now = max_units_of(gs)
    _lvl_readable = bool(level_of(gs) is not None)

    # —— 序 1 名单解析 ——
    # k = 现行方向阵容,四层优先现读:锁定线→终局候选首位→过渡锁定条目→
    # 过渡候选首位;读口 = direction_comp_of,消费点禁自拼优先级。
    k = session_scope.direction_comp_of(session)
    k_members = predicates.line_members(k)
    # K 空窗回退:k = None ⟺ 终局候选与过渡候选全空,任意位面同判。
    if k is None and _ist is not None:
        _kfb, _band = cw_intention.k_empty_window_fallback(
            gs, _ist, session=session, registry=_reg)
        if _kfb:
            k_members = tuple(sorted(_kfb))
            # 计数键 shop_k_fallback_<band>:p1 两带(p1_gap/p1_lock_band)在役;
            # p2plus 带恒合法空集,不进本支不落键。
            _count(f'shop_k_fallback_{_band}')
    if _line_view.locked:
        buy_members = tuple(sorted(set(_line_view.members)))
        obligation_members = buy_members
    else:
        # 未终局锁定 = 候选态:义务面 = 实候选(经证据门点亮)∪ 过渡层贡献名单
        # (transition_member_union);买面名单 = 义务面。
        # 开局双空窗 = 空买面合法形态,由冷启动臂/货架资格臂兜底。
        _cand_names: set[str] = set(
            cw_intention.transition_member_union(_st))
        for _cn in _st.line_candidates:
            _comp_c = get_comp(_cn) if _cn else None
            if _comp_c is None:
                continue
            _cand_names |= set(_comp_c.members)
        obligation_members = tuple(sorted(_cand_names))
        buy_members = obligation_members
    # —— 缺件集口径分域(仅锁定后有星级口径;未锁期星级目标集恒空)——
    # 锁定后 missing = 未持成员 ∪ 星级缺口成员 − 1★ 档恰 2 张的名(后者归 M2b
    # 免席直发,进序 1 会被席满流程拦);达标集 = need_star − 缺口集,停买拒因 star_goal_met。
    _star_gap_names: frozenset[str] = frozenset()
    _star_done_names: frozenset[str] = frozenset()
    _m2b_fast_names: frozenset[str] = frozenset()
    if _line_view.locked:
        _star_gap_names = frozenset(
            t[0] for t in _crit_levelup.unfinished_star_targets(gs))
        _star_need = set(getattr(k, 'need_star', None) or {})
        _star_done_names = frozenset(
            m for m in obligation_members
            if m in _star_need and m not in _star_gap_names)
        _m2b_fast_names = frozenset(
            m for m in obligation_members if _cnt(m, 1) == 2)
        missing = [m for m in obligation_members
                   if (m not in owned or m in _star_gap_names)
                   and m not in _m2b_fast_names]
    else:
        missing = [m for m in obligation_members if m not in owned]

    # 容量超限告警门(检查对象 = 义务面;分母 = cap_hold 现读)。
    if obligation_members and _cap_hold_now is not None \
            and len(obligation_members) > _cap_hold_now:
        _count('shop_hoard_over_capacity')
        log.warning('[cw!][shop] 义务采购集 |B|=%d > 实用容量上界 '
                    'cap_hold=%d(bench 9 + 上阵 %d):义务面已截断',
                    len(obligation_members), _cap_hold_now,
                    _cap_hold_now - BENCH_CAPACITY)

    count_material_stale(counters, session, bench, deployed,
                         int(round_num_of(gs) or 1))

    # stop_buy 契约核验面:已无真实消费位,保留核验 = 前提违例时
    # 弃权计数照落。
    if contracts.ensure_contract(
            ('proof', 'stop_buy'), contracts.ContractCtx(), counters):
        proof.stop_buy(k, bench_names, deployed_names)

    # —— 预算投影:序 3/4/5 共用的金约束门(经 sell_gate 装配让位卖出防线)——
    # 1★ 全额退口径保留在本投影算术内:一星全额退归预算投影/凑钱目标算术,
    # 非卖出资格过滤,此处显式按 1★ 过滤承载可变现口径。
    _mm_dedup: set[str] = set()
    _line_for_gate = sell_line_membership(gs)
    _p56_excl = sell_gate.sell_exclusions(
        session, tuple(sorted(_line_for_gate)), channel='projection',
        cap_hold=_cap_hold_now, current_round=int(round_num_of(gs) or 1))
    _dp_release = sell_gate.dead_pair_exit_release(
        session, tuple(sorted(_line_for_gate)), bench, deployed,
        int(round_num_of(gs) or 1), cap_hold=_cap_hold_now, counters=counters)
    liquid_refund = sum(sell_refund(1, bench_char_cost(b))
                        for b in mandate.fuel_sell_candidates(
                            bench, tuple(sorted(_line_for_gate)), state=gs,
                            exclude_names=_p56_excl, counters=counters,
                            dedup_names=_mm_dedup,
                            merge_guard_release=_dp_release)
                        if mandate._slot_star(b) == 1)
    s_reserve = g_star - liquid_refund
    tier_w, card_w = _frame_search_windows(session, gs, _reg, counters)
    _front_window = predicates.front_window_frame(gs)
    if (gs.node.value.plane if gs.node.value is not None else None) == 1 \
            and not predicates.front_window_table_ready(gs):
        _count('p90_front_table_missing')
    _zw_armed = False
    if _front_window and predicates.zero_form_frame(deployed):
        _zw_armed = True
        _count('p90_zerostack_frame_armed')
        if not any(predicates.advances_four_system(
                getattr(c, 'name', '') or '')
                for c in shop_payload_content_cards(gs.shop.value)):
            _count('p94_no_activatable')
        elif provisional.is_none('U_X'):
            _count('p94_exemption_refuse')
    with contextlib.suppress(Exception):
        _st.cw4_shop_rejects = shop_unbought_reasons(
            gs, k, obligation_members)
    _t3_protect = mandate.stall_protect_active(
        session, round_num_of(gs), counters=counters)
    _round_sold = mandate.round_sold_names(session, gs)

    ev_arm = getattr(config, 'ev_arm', 'full')
    if ev_arm not in entry.EV_ARM_VALUES:
        ev_arm = 'full'
    skeleton_only = (ev_arm == 'skeleton_only')
    _zone_hit = in_must_spend_zone(gold, session)

    # —— 会话内动作发出公共位 ——
    def _mark_processing() -> None:
        _st.shop_session_processing = True

    def _record_opportunity(card_name: str, blocked_by: str,
                            price: int, order_class: str, *,
                            gold_snapshot: int | None = None,
                            gold_gap: int | None = None,
                            shelf_signature: tuple[str, ...] | None = None,
                            ) -> None:
        """机会清单暂存(收工时按收工时牌面过滤后落库)。gold_snapshot/gold_gap 供金位增量轴解拦,
        shelf_signature 供重开店帧首评签名轴(签名变 = 新货架销项)——仅该键消费,其他键可缺省。
        """
        from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
            ShopOpportunity,
        )
        if not card_name or order_class not in ORDER_CLASSES:
            return
        _st.scratch.setdefault(_BLOCKED_SCRATCH_KEY, []).append(
            ShopOpportunity(card_name=card_name, blocked_by=blocked_by,
                            price=int(price), order_class=order_class,
                            gold_snapshot=gold_snapshot,
                            gold_gap=gold_gap,
                            shelf_signature=shelf_signature))

    def _emit_buy(card: ShopCard, reason: str, *,
                  launch_cause: str | None = None) -> CwActionBuyCardParam:
        """买入动作发出点:fresh 排除登记 + 动作发出登记 + 读数协议伴生入金
        (返利/返利+ 5 费计数——上报链不覆盖的单卡「动作时 +Y 金」型,双写账面与 gs.gold)。"""
        _buy_name = getattr(card, 'name', '') or ''
        # 槽号 = 该牌对象在对局状态商店牌面 cards 里的位置(1 起),按对象身份取,
        # 取不到 = 策略器 bug。不用牌自带 slot 属性:快照恢复路径不保证它与位置一致。
        _slot = next((i + 1 for i, s in enumerate(gs.shop.value.cards)
                      if s.kind == 'content' and s.card is card), None) \
            if gs.shop.value is not None else None
        if _slot is None:
            raise AssertionError(
                f'[cw-shop][emit] 买入牌不在对局状态商店牌面里:name={_buy_name!r}'
                '(策略器 bug)')
        record_fresh_buy(session, gs, _buy_name)
        shop_sess.account_buy_companion_gold(gs, card)
        _mark_processing()
        if _front_window:
            _fw_cost = card_cost(card)
            _count('p90_front_window_buy')
            if _fw_cost >= 3:
                _count('p90_front_buy_cost3p')
            _fw_loss = interest(gold, cap_resolved) - interest(
                max(0, gold - _fw_cost), cap_resolved)
            if _fw_loss >= 1:
                _count('p90_front_buy_cross_tier')
            if _fw_cost <= 2 and _fw_loss > 1:
                _count('p90_front_buy_over_bound')
            if _zw_armed and predicates.advances_four_system(_buy_name):
                _count('p90_zerostack_advancing_buy')
        if (getattr(card, 'star', 1) or 1) == 1 \
                and same_star_count(_buy_name, 1,
                                    bench_entries_of(gs),
                                    _deployed_units_of(gs)) >= 2:
            sell_gate.consume_on_merge(session, _buy_name)
            return CwActionBuyCardParam(slot=_slot, reason=reason,
                                        expect=_buy_name)
        _cause = launch_cause
        if _cause is None:
            _cause = sell_gate.launch_cause_of(reason)
        if _cause is None:
            raise ValueError(
                f'买入臂 {reason!r} 未登记 LAUNCH_CAUSE_BY_ARM 因果类'
                '映射(sell_gate;A4 硬闸——新臂'
                ' 先入映射表归入某因果类才可发射)')
        if sell_gate.register_launch(
                session, _buy_name, cause=_cause,
                round_num=int(round_num_of(gs) or 1),
                star=getattr(card, 'star', 1) or 1,
                cost=card_cost(card)) \
                and _cause == 'obligation' and _buy_name:
            _obligation_book(session)[_buy_name] = \
                int(round_num_of(gs) or 1)
        if _buy_name and sell_gate.seed_acquisition_eligible(
                _buy_name, getattr(card, 'star', 1) or 1,
                bench_entries_of(gs),
                _deployed_units_of(gs)):
            sell_gate.register_seed_acquisition(
                session, _buy_name,
                plane=(gs.node.value.plane if gs.node.value is not None else None),
                round_num=int(round_num_of(gs) or 1))
        if _buy_name:
            sell_gate.register_acquisition(
                session, _buy_name,
                plane=(gs.node.value.plane if gs.node.value is not None else None),
                round_num=int(round_num_of(gs) or 1),
                star=getattr(card, 'star', 1) or 1)
        return CwActionBuyCardParam(slot=_slot, reason=reason,
                                    expect=_buy_name)

    def _emit_sell_cand(cand, *, reason: str, counter_key: str) \
            -> CwActionSellBenchParam | None:
        """评估器候选 → 店内卖出动作(坐标换算:紧缩占席序 → 状态容器槽位表下标;
        失配 = 陈旧帧 fail-closed 返回 None)。观测键随取用落账(档位分布/随机尾键命中)。"""
        vidx = mandate._bench_container_idx_by_compact(gs, cand.idx)
        if vidx is None:
            _count(f'{counter_key}_stale_idx')
            return None
        mandate.record_round_sold(session, gs, cand.char_id)
        _count(counter_key)
        if getattr(cand, 'tier', None) is not None:
            _count(f'{counter_key}_tier_{int(cand.tier)}')
        if getattr(cand, 'rng_tail_hit', False):
            _count(f'{counter_key}_rng_tail_hit')
        _mark_processing()
        return CwActionSellBenchParam(
            slot=vidx + 1, reason=reason,
            income=sell_refund(int(cand.star or 1),
                               bench_char_cost(cand.unit, gs)),
            expect=cand.char_id)

    def _acquire_yield(card: ShopCard, order_class: str,
                       emit_buy: Callable[[], Action] | None = None
                       ) -> Action | None:
        """统一获取让位评估:触发 = 获取受阻于「备战席满 ∨ 金 < 费用」——X 置入虚拟阵容,按统一
        优先级从末位起试探让位;末位 = X → 放弃进机会清单;victim ∈ 备战席 → 本帧卖出;
        victim = 场上件 → 写跨画面计划 + 关店不置标记。受限会话帧不进评估(0 ≤ 花后金 < 饱和线让位会白卖)。
        """
        from sr_od.application.currency_war.kernel.cw_exec_state import (
            bench_slot_unit,
        )
        from sr_od.application.currency_war.strategies.impl.mandate_v1.bridge import (
            launch_restricted_session_active,
        )
        from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.priority import (
            HeldUnit,
            ShopUnit,
            assemble_candidate_eval,
            sell_order_with_keys,
        )
        # 受限会话前置(S7-4/S9-6):真源读口现算,非 visit 快照字面闸。
        if launch_restricted_session_active(gs):
            _count('acquire_yield_restricted_skip')
            return None
        _name = str(card.name or '')
        _star = int(card.star or 1)
        cost = card_cost(card)
        seat_blocked = bench_free <= 0
        gold_blocked = gold < cost
        # 步 1:快照(只读,MandateFrame 禁状态容器深拷贝)。
        frame = mandate.snapshot_frame(gs)
        # 步 2:虚拟阵容 = 快照 + X 置入 + 升星连锁模拟。
        sim = mandate.simulate_acquired_units(
            frame.bench, frame.deployed, _name, _star)
        # 净释放判定 = 置入后单位可用空槽 > 0;占位件占槽不计入单位数
        # (合成释放的是单位槽)。
        _n_items = sum(1 for b in frame.bench
                       if bench_slot_unit(b) is None)
        if BENCH_CAPACITY - _n_items - len(sim.bench) > 0 and not gold_blocked:
            # 合成净释放:无需让路,直接买(emit_buy 在位 = 臂内门链已走全);
            # emit_buy 为 None = 门链未全,零动作交下帧臂内正常路径。
            _count('acquire_swap_merge_free_buy')
            if emit_buy is not None:
                return emit_buy()
            return None
        # 步 3:部署定型(快照 + X)。
        v_bench = [bs for _i, bs in sim.bench]
        prep = mandate.assemble_prep_context(session, gs, frame)
        target_plus = mandate.select_deployment(
            frame, prep, virtual_bench=v_bench, virtual_field=sim.field)
        # 步 4:候选评估装配 = 统一入口(与补给选角同一实现),域差异仅候选牌
        # 三件套——商店 X 按牌面带费;其余见 assemble_candidate_eval docstring。
        ctx, units = assemble_candidate_eval(
            session, gs, sim=sim, base_bench_len=len(frame.bench),
            target=target_plus, name=_name, star=_star, cost=cost,
            config=config)
        keyed = sell_order_with_keys(units, ctx)
        _prefixes = [k[:-1] for _u, k in keyed]

        def _refund_of(u: HeldUnit) -> int:
            # 退金费用档按排序件现值(criteria/priority._unit_cost 同款):变费卡升费后按当前档。
            from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.priority import (
                _unit_cost,
            )
            return sell_refund(int(u.star or 1), _unit_cost(u))

        # 步 5+6:victim 试探(从末位起,前缀 = keyed[k:] 逐位增长)。
        _prefix_refund = 0
        _prefix: list[HeldUnit] = []   # 让位序(末位先卖)
        _t_board: frozenset[str] | None = None
        for _k in range(len(keyed) - 1, -1, -1):
            _v, _vkey = keyed[_k]
            if isinstance(_v, ShopUnit):
                if _k == len(keyed) - 1:
                    # 末位 = X → 放弃买入:买了它该让位的就是它,进机会清单。
                    _count('acquire_swap_declined')
                    _blocked = ('priority_insufficient_gold'
                                if gold_blocked
                                else 'priority_insufficient')
                    _vgold0 = gold - cost + _prefix_refund
                    _record_opportunity(
                        _name, _blocked, cost, order_class,
                        gold_snapshot=gold,
                        gold_gap=max(0, -_vgold0),
                        shelf_signature=tuple(sorted(_face_names(gs))))
                    return None
                # 试探中途遇 X = 排序更低的存量件全试完仍不可足 → 让位池穷尽
                # (X 不可被卖,试探终点),出循环记 gold_short。
                break
            # v = 存量件 → 入前缀,逐项判让位成立。
            _prefix_refund += _refund_of(_v)
            _prefix.append(_v)
            _vgold = gold - cost + _prefix_refund
            _ok = True
            if gold_blocked and _vgold < 0:
                _ok = False   # 金币要求集① 可购性:前缀尚不可足
            if _v.deployed and _st.x_path_failed:
                # x_path_failed 在场 = 本节点内 X 的场上件让位路径已失败,
                # 场上件 victim 一律不成立,次末位承接。
                _ok = False
            if _ok and seat_blocked:
                if _v.deployed:
                    # 场上件席位成立 = 级联腾位:对「当前 − 前缀」重新定型(与步 3 的
                    # 〔当前 + X〕定型输入不同,不可合并),bench 占用较当前降 ≥ 1 才成立。
                    _t_board, _up_n = _prefix_target_board(frame, _prefix)
                    if _up_n < 1:
                        _ok = False   # 净腾不可达 → 次末位
                # 备战件席位成立 = 卖出直接腾 1 格,恒可达。
            if _ok and not _saturation_ok(frame, _prefix, _vgold,
                                          _t_board if _v.deployed else None):
                _ok = False   # 金币要求集② 饱和线不过 → 次末位(S3-1)
            if _ok:
                # victim = v 让位成立 → 按 victim 落位分流(步 6)。
                if _v.deployed:
                    # victim = 场上部署外件 → 写跨画面计划变量 + 关店不置标记。
                    # 席位语境带定型板面 T;纯金语境 T = None,场位缺口由常规部署步补。
                    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
                        YieldPlan,
                        YieldPlanStep,
                    )
                    _steps = [YieldPlanStep(kind='sell', name=u.name)
                              for u in _prefix]
                    if seat_blocked:
                        _steps.append(YieldPlanStep(kind='deploy'))
                    _st.yield_plan = YieldPlan(
                        steps=_steps,
                        target_board=(_t_board if seat_blocked else None),
                        context=('seat' if seat_blocked else 'gold'),
                        node_stamp=effective_node_pos(gs))
                    _count('yield_plan_written')
                    _count('acquire_swap_field_victim')
                    return CwActionCloseShopParam(reason='yield_plan')
                # victim ∈ 备战席 → 本帧店内卖出;虚拟紧缩占席序下标还原成
                # 状态容器槽位表下标,失配 = 陈旧帧,零动作。
                vidx = mandate._bench_container_idx_by_compact(gs, _v.slot)
                if vidx is None:
                    _count('acquire_swap_stale_idx')
                    return None
                mandate.record_round_sold(session, gs, _v.name)
                _count('acquire_swap_sell')
                _count(f'acquire_swap_sell_tier_{int(_vkey[0])}')
                if _prefixes.count(_vkey[:-1]) >= 2:
                    _count('acquire_swap_sell_rng_tail_hit')
                _mark_processing()
                return CwActionSellBenchParam(
                    slot=vidx + 1, reason='shop_swap',
                    income=_refund_of(_v),
                    expect=_v.name)
        # 池穷尽仍不可足 → 机会清单,拦因 gold_short(金位达 price 解拦)。
        _record_opportunity(
            _name, 'gold_short', cost, order_class,
            gold_snapshot=gold, gold_gap=max(0, cost - gold),
            shelf_signature=tuple(sorted(_face_names(gs))))
        _count('acquire_yield_exhausted')
        return None

    def _prefix_target_board(frame, prefix: list) \
            -> tuple[dict[str, tuple[str, int]], int]:
        """净腾校验的「当前 − 前缀」部署定型:与步 3 的「当前 + X」定型输入不同,不可合并。
        返回 (T, 定型上场数)——上场数 = T 相对现板会从 bench 顶上场的件数,净腾 ≥ 1 ⟺ 上场数 ≥ 1。
        虚拟重算纯函数,零遥测。
        """
        from sr_od.application.currency_war.kernel.cw_exec_state import (
            bench_slot_unit,
        )
        _pnames = {u.name for u in prefix}
        _r_bench = [b for b in frame.bench
                    if (getattr(bench_slot_unit(b), 'char_id', '')
                        or '') not in _pnames]
        _r_deployed = [d for d in frame.deployed
                       if d is not None
                       and str(d.char_id or '') not in _pnames]
        _prep = mandate.assemble_prep_context(session, gs, frame)
        _t = mandate.select_deployment(
            frame, _prep,
            virtual_bench=_r_bench, virtual_field=_r_deployed)
        _board_left = {str(d.char_id or '') for d in _r_deployed}
        return _t, len(set(_t) - _board_left)

    def _saturation_ok(frame, prefix: list, vgold: int,
                       t_board: dict[str, tuple[str, int]] | None) -> bool:
        """虚拟交易后局面若进入出战准备态,花后金须 ≥ 饱和线(对现成 readiness 函数重放,不满足 =
        victim 不成立走次末位)。面板时点 = 买 X 帧,board/bench 一律不含 X;board 来源 = 「当前 −
        前缀」定型 T(禁用步 3「当前 + X」产物,混用则口径错位);缺列 fail-closed,max_units 缺读兜底 10⁶。
        """
        from types import SimpleNamespace

        from sr_od.application.currency_war.kernel.cw_exec_state import (
            bench_slot_unit,
        )
        from sr_od.application.currency_war.kernel.cw_game_state import (
            BenchView,
            DeployedView,
            Field,
        )
        from sr_od.application.currency_war.kernel.cw_launch_admission import (
            readiness_launch_decision,
        )
        from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
            launch_deploy_pending_virtual,
        )
        from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.predicates import (
            line_members,
        )
        _g_star = saturation_line(cap_resolved)
        if vgold >= _g_star:
            return True   # 快路径:花后金已 ≥ 线,免重放
        _comp = getattr(_st, 'target_comp', None)
        if _comp is None:
            return True   # 无锁定线 = readiness 恒不 armed,无追加要求
        try:
            _pnames = {u.name for u in prefix}
            # bench = 当前 − 前缀(不含 X);T 缺位(净腾校验未跑的备战件支)按
            # 「当前 − 前缀」现板名集代用——armed 判据只消费板面名集(配方完备与否)。
            _r_bench = [b for b in frame.bench
                        if (getattr(bench_slot_unit(b), 'char_id', '')
                            or '') not in _pnames]
            _r_deployed = [d for d in frame.deployed
                           if d is not None
                           and str(d.char_id or '') not in _pnames]
            _board_names = (set(t_board) if t_board is not None
                            else {str(d.char_id or '')
                                  for d in _r_deployed})
            _pool: dict[str, Unit] = {}
            for u in (*(bench_slot_unit(b) for b in _r_bench),
                      *_r_deployed):
                if u is not None and u.char_id:
                    _pool.setdefault(str(u.char_id), u)
            _t_units = [_pool[n] for n in sorted(_board_names)
                        if n in _pool]
            if len(_t_units) != len(_board_names):
                return False   # T 名不在持有池 = 面板缺列 fail-closed
            from sr_od.application.currency_war.kernel.cw_exec_state import (
                DEPLOYED_FRONT_CAPACITY,
            )
            _panel = SimpleNamespace(
                deployed=Field(value=DeployedView(
                    front_slots=_t_units[:DEPLOYED_FRONT_CAPACITY],
                    back_slots=_t_units[DEPLOYED_FRONT_CAPACITY:])),
                bench=Field(value=BenchView(
                    slots=list(_r_bench), capacity=BENCH_CAPACITY)),
                # 阵营计数从定型板面重推导(SF-2:禁抄真实状态容器)。
                board=Field(value=deployed_bond_counts(set(_board_names))),
                level=Field(value=frame.level),
                deploy_cap=Field(value=(frame.deploy_cap
                                        if frame.deploy_cap is not None
                                        else 10 ** 6)),
                back_layout=Field(value=gs.back_layout.value),
            )
            _decision = readiness_launch_decision(
                _panel, _comp, line_members=line_members,
                deploy_pending_fn=lambda _p: launch_deploy_pending_virtual(
                    session, gs, _r_bench, _t_units))
            if not _decision.get('armed'):
                return True   # 非受限态,无追加要求
        except Exception:   # noqa: BLE001  面板缺列/评估异常 = fail-closed
            return False
        return vgold >= _g_star

    def _buy_view(arm_key: str) -> list[ShopCard]:
        """店内卡全集的 L2 过滤视图(本轮已卖名集剔除;零成型帧推进件前移排序)。"""
        out: list[ShopCard] = []
        for c in shop_payload_content_cards(gs.shop.value):
            n = c.name or ''
            if n and n in _round_sold:
                _count(f'{arm_key}_round_sold_excluded')
                continue
            out.append(c)
        if _zw_armed:
            out.sort(key=lambda c: 0 if predicates.advances_four_system(
                c.name or '') else 1)
        return out

    def _shop_candidates(m: str, arm_key: str = ''):
        if m and mandate.sold_this_round(session, gs, m):
            if arm_key:
                _count(f'{arm_key}_round_sold_excluded')
            return []
        return sorted(
            (c for c in shop_payload_content_cards(gs.shop.value)
             if (c.name or '') == m),
            key=lambda c: (card_cost(c)))

    def _on_target_buy() -> None:
        """D-A45 商店侧半边:买入目标件 ⇒ 干旱计数器重置(现行语义)。"""
        ls = getattr(_st, 'cw4_line_state', None)
        if ls is not None and getattr(ls, 'drought', 0):
            ls.drought = 0
            _count('shop_drought_reset_on_buy')

    # ===== 序 1:目标阵容件 =====
    for m in missing:
        shop_cands = _shop_candidates(m, 'm2')
        if not shop_cands:
            continue
        card = shop_cands[0]
        cost = card_cost(card)
        if bench_free <= 0 or gold < cost:
            def _emit_m2(card=card, m=m, cost=cost) -> Action | None:
                # 净释放直买分支的金门:金不足 = 零动作,交让位凑金路径下帧处置。
                # 循环变量经默认参绑定(ruff B023),本函数当帧即调用,无迟绑定面。
                if gold < cost:
                    return None
                _on_target_buy()
                return _emit_buy(card, 'm2_line_member' if m in k_members
                                 else 'm2_locked_member')
            _sw = _acquire_yield(card, 'order_1', _emit_m2)
            if _sw is not None:
                return _sw
            continue
        _on_target_buy()
        return _emit_buy(card, 'm2_line_member' if m in k_members
                         else 'm2_locked_member')

    # m2_stockpile(分支① 囤分支):给恰持 1 张 1★、无 2★ 的义务面成员买
    # 第二份 1★;受阻(席满/金不足)走统一获取让位评估。
    for m in obligation_members:
        if _cnt(m, 1) != 1 or _cnt(m, 2) != 0:
            continue
        if _line_view.locked:
            if m in _star_gap_names:
                # 星级缺口成员已由序 1 缺件买臂处理,本囤臂跳过——防同帧双重
                # 让位评估与机会清单重复入账。
                continue
            if m in _star_done_names:
                # 星级目标已满足的成员:同名副本零推进,显式停买并计数 star_goal_met。
                _count('star_goal_met')
                continue
        all_cands = _shop_candidates(m, 'm2_stockpile')
        cands1 = [c for c in all_cands if (c.star or 1) == 1]
        _spot2 = spot2_direct_out_card(
            all_cands, m, level_of(gs),
            refresh_cost_effective(gs=gs)) \
            if not cands1 else None
        if _spot2 is not None:
            card = _spot2
            _m_ch = _CW.get_char(m)
            # 费用口径:牌面费缺失按 3 × 角色注册表费推,注册表外未知名按中费 3 保底,
            # 禁未知名查表异常停机。
            cost = card.cost or 3 * int(
                _m_ch.cost if _m_ch is not None and _m_ch.cost else 3)
        elif cands1:
            card = cands1[0]
            cost = card_cost(card)
        else:
            if all_cands:
                _count('m2_stockpile_star_mismatch')
            continue
        if gold < cost:
            _count('stockpile_unaffordable')
            _sw = _acquire_yield(card, 'order_1')
            if _sw is not None:
                return _sw
            continue
        if bench_free <= 0:
            # m2_stockpile 席满分支:金门已过,净释放帧可直买。
            _sw = _acquire_yield(
                card, 'order_1',
                lambda card=card: _emit_buy(card, 'm2_stockpile'))
            if _sw is not None:
                return _sw
            continue
        _on_target_buy()
        if _spot2 is not None:
            _count('m2_stockpile_spot2_buy')
        return _emit_buy(card, 'm2_stockpile')

    # M2b 升星合并完成买入:给 _merge_pair_names 命中且 1★ 档计数 == 2 的名买
    # 第 3 张 1★,买入即合成、净释放 1 席(满栏例外免席)。
    # 只有 2★ 档凑满 3 进度的名买 1★ 不触发合成,归序 1 缺件域。
    _pairs = _merge_pair_names(bench, deployed)
    for m in buy_members:
        if m not in _pairs or _cnt(m, 1) != 2:
            continue
        if _line_view.locked and m in _star_done_names:
            # 达标成员的合成买入同样零推进,拒因键同 star_goal_met。
            _count('star_goal_met')
            continue
        all_cands = _shop_candidates(m, 'm2_merge_completion')
        shop_cands = [c for c in all_cands if (c.star or 1) == 1]
        if not shop_cands:
            if all_cands:
                _count('m2b_star_mismatch')
            continue
        card = shop_cands[0]
        cost = card_cost(card)
        if gold < cost:
            _sw = _acquire_yield(card, 'order_1')
            if _sw is not None:
                return _sw
            continue
        _on_target_buy()
        return _emit_buy(card, 'm2_merge_completion')

    # —— 冷启动臂:未锁定 ∧ 实候选空 ∧ 过渡候选空(开局零持有)时启用 ——
    # 买面 = 货架 ∩ 过渡库见即买并集的 1 费 1★ 件(义务类;1★ 全额退,义务可逆),
    # 防「K 空 → 零买入 → 计分永不涨」死锁环;门链同 m2 义务臂(席满/金不足走让位评估)。
    if not _line_view.locked and not _st.line_candidates \
            and not (getattr(_st, 'transition_candidates', None) or ()):
        for card in _buy_view('cold_start_buy'):
                _cs_name = card.name or ''
                _cs_ch = _CW.get_char(_cs_name) if _cs_name else None
                if _cs_ch is None or int(_cs_ch.cost or 0) != 1 \
                        or int(card.star or 1) != 1:
                    continue
                if not _cold_start_member(_cs_name):
                    continue
                cost = card_cost(card)
                if gold < cost:
                    _sw = _acquire_yield(card, 'order_1')
                    if _sw is not None:
                        return _sw
                    continue
                if bench_free <= 0:
                    _sw = _acquire_yield(
                        card, 'order_1',
                        lambda card=card: _emit_buy(card, 'cold_start_buy'))
                    if _sw is not None:
                        return _sw
                    continue
                _on_target_buy()
                return _emit_buy(card, 'cold_start_buy')

    # —— 货架资格臂:过门即义务 ——
    # 资格 = X 在货架 ∧ X ∈ 某虚拟 top3 线的 CARRY 级;虚拟评估 = compute_candidates(
    # 在手 ∪ 货架),不开证据门、仅本帧零持久化。锁定态不评:与「锁后不换线」互斥。
    if not _line_view.locked:
        _shelf_names = _face_names(gs)
        if _shelf_names:
            _virt_top3 = line_select.compute_candidates(
                frozenset(owned | _shelf_names),
                line_select.opening_ctx_of(gs))
            _qual_names: set[str] = set()
            for _vn in _virt_top3:
                _vc = get_comp(_vn) if _vn else None
                if _vc is None:
                    continue
                _qual_names |= carry_set(_vc)
            if _qual_names:
                for card in _buy_view('shelf_qualify_buy'):
                    _sq_name = card.name or ''
                    if not _sq_name or _sq_name not in _qual_names:
                        continue
                    cost = card_cost(card)
                    if gold < cost:
                        _sw = _acquire_yield(card, 'order_1')
                        if _sw is not None:
                            return _sw
                        continue
                    if bench_free <= 0:
                        _sw = _acquire_yield(
                            card, 'order_1',
                            lambda card=card: _emit_buy(
                                card, 'shelf_qualify_buy'))
                        if _sw is not None:
                            return _sw
                        continue
                    _on_target_buy()
                    return _emit_buy(card, 'shelf_qualify_buy')

    # —— 过渡货架资格臂(与终局资格臂同构窄门,终局侧先消费;过渡未锁定才触发)——
    # 资格 = X 在货架 ∧ X ∈ transition_scores(在手 ∪ 货架)前 _TRANSITION_CANDIDATE_TOP_N
    # 组合的计分成员域;零持久化——虚拟结果不写候选槽,落状态会污染锁定域语义。
    if not _line_view.locked and not (
            getattr(_ist, 'transition_locked', '') or ''):
        _t_shelf = _face_names(gs)
        if _t_shelf:
            _t_open = line_select.opening_ctx_of(gs)
            _t_ranked = cw_intention.transition_scores(
                frozenset(owned | _t_shelf),
                (*_t_open.enemy_affixes, *_t_open.plane_bosses))
            _t_qual_names: set[str] = set()
            for _tn, _s in _t_ranked[
                    :cw_intention._TRANSITION_CANDIDATE_TOP_N]:
                _te = cw_intention.transition_entry_of(_tn)
                if _te is None:
                    continue
                _t_qual_names |= cw_intention.transition_member_set(_te)
            if _t_qual_names:
                for card in _buy_view('transition_shelf_qualify_buy'):
                    _tq_name = card.name or ''
                    if not _tq_name or _tq_name not in _t_qual_names:
                        continue
                    cost = card_cost(card)
                    if gold < cost:
                        _sw = _acquire_yield(card, 'order_1')
                        if _sw is not None:
                            return _sw
                        continue
                    if bench_free <= 0:
                        _sw = _acquire_yield(
                            card, 'order_1',
                            lambda card=card: _emit_buy(
                                card, 'transition_shelf_qualify_buy'))
                        if _sw is not None:
                            return _sw
                        continue
                    _on_target_buy()
                    return _emit_buy(card, 'transition_shelf_qualify_buy')

    # ===== 序 2:场况插件(板面羁绊差一人进下一档;会话累计额度)=====
    if _st.shop_plugin_budget > 0:
        _front_r, _back_r = deployed_rows_of(gs)
        _row_tagged = [(unit_bond_tags(r), getattr(r, 'star', None))
                       for r in (*_front_r, *_back_r) if r is not None]
        _before = recount_activation_tagged(_row_tagged)
        for card in _buy_view('scene_plugin_buy'):
            name = card.name or ''
            if not name:
                continue
            # 羁绊差一人判定:加上这张牌后,它的某个羁绊标签激活档位比不加多。
            # 星级门/上场人数门/档位是否亮都在 cw_bond_equips 激活计数里,这里不另判;
            # 牌的标签只取阵营和流派,星级用牌面星级。
            _u = Unit(char_id=name, star=int(card.star or 1))
            _tags = set(board_by_row([_u], []).front) \
                | set(board_by_row([], [_u]).back)
            _after = recount_activation_tagged(
                [*_row_tagged, (tuple(_tags), _u.star)])
            _gap = any(achieved_tiers(tag, _after.get(tag, 0))
                       > achieved_tiers(tag, _before.get(tag, 0))
                       for tag in _tags)
            if not _gap:
                continue
            cost = card_cost(card)
            # 义务通道语义:序 1/序 2 不走息律门。
            if gold < cost or bench_free <= 0:
                _sw = _acquire_yield(
                    card, 'order_2',
                    lambda card=card: _emit_buy(card, 'scene_plugin_buy'))
                if _sw is not None:
                    return _sw
                if bench_free <= 0 and gold >= cost:
                    _count('scene_plugin_no_seat')
                continue
            _st.shop_plugin_budget -= 1
            _count('scene_plugin_buy_hit')
            return _emit_buy(card, 'scene_plugin_buy')
    elif _st.shop_plugin_budget <= 0:
        # 额度尽即停:上阵空位不属于 {席满, 金不足} 拦因闭集,被拦插件
        # 不进机会清单;部署步消耗空位后判据下帧自然重评。
        _count('scene_plugin_budget_exhausted')

    # ===== 序 4:压牌库件(②(b) 死金 → 档 1 可上场 → M6 富余 → 垫件补位支)=====

    # —— ②(b) 死金压牌库(现行判据本体不动;消费位随会话循环接入调用)——
    if gold < g_star and reward_node_suppressed(gs):
        _dead_gold = gold - 10 * (gold // 10)
        _dg_gap = set(missing)
        # 序 4 两级遍历:prio0 缺口 → prio2 结构门。
        for _dg_prio in (0, 2):
            for card in _buy_view('dead_gold_press_buy'):
                name = card.name or ''
                cost = card_cost(card)
                if not name or cost > _dead_gold:
                    continue
                if _dg_prio == 0:
                    _hit = name in _dg_gap
                else:
                    _hit = ((card.star or 1) == 1
                            and predicates.zero_overlap(name, k_members)
                            and refund_full_star_ok(1, cost))
                    if _hit and mandate.dead_stock_pair_buy_reject_reason(
                            name, card.star or 1, bench, deployed,
                            k_members):
                        _count('press_dead_stock_pair_blocked')
                        _hit = False
                if not _hit:
                    continue
                if gold < cost:
                    continue
                _dg_cause = 'obligation' if _dg_prio == 0 else 'press'
                if bench_free <= 0:
                    _sw = _acquire_yield(
                        card, 'order_4',
                        lambda card=card, cause=_dg_cause: _emit_buy(
                            card, 'dead_gold_press_buy',
                            launch_cause=cause))
                    if _sw is not None:
                        return _sw
                    _count('dead_gold_press_bench_full_gate')
                    continue
                ok2, _ = mandate.check_seats(
                    bench_free, 0, needs_bench=True, needs_board=False,
                    name='', deployed_names=deployed_names)
                if not ok2:
                    break
                _count('dead_gold_press_buy_hit')
                return _emit_buy(card, 'dead_gold_press_buy',
                                 launch_cause=_dg_cause)

    # —— 档 1:可上场非定向买(现行判据本体不动;富余段消费位)——
    if getattr(_ist, 'locked_comp', None) and _zone_hit:
        _pd_vac = (_cap_now - len(deployed)) if _cap_now else None
        if _pd_vac is None:
            _count('press_buy_deployable_cap_unreadable')
        elif _pd_vac < 1:
            _count('press_buy_deployable_no_vacancy')
        else:
            # 可上场预检 = 快照+X 跑统一部署搜索,判 X 能否进 target。
            for card in _buy_view('press_buy_deployable'):
                name = card.name or ''
                if not name or name in obligation_members:
                    continue    # 义务面线内件走序 1 的义务通道,不在这里买
                cost = card_cost(card)
                _pf_ok, _ = check_settlement_line(gold, cost, g_star)
                if not _pf_ok:
                    _count('press_buy_deployable_below_floor')
                    continue
                if (card.star or 1) == 1 \
                        and predicates.zero_overlap(name, k_members) \
                        and refund_full_star_ok(1, cost):
                    _count('press_buy_deployable_filler_excluded')
                    continue
                try:
                    _pd_ok, _pd_why = deploy_plan.can_deploy_single_unified(
                        session, gs, name, int(card.star or 1))
                except Exception:   # noqa: BLE001  查询不可得 fail 向
                    _pd_ok, _pd_why = False, 'precheck_unavailable'
                if not _pd_ok:
                    _count('press_buy_deployable_fenced')
                    _count(f'press_buy_deployable_fenced_{_pd_why}')
                    continue
                if gold < cost:
                    _count('press_buy_deployable_unaffordable')
                    continue
                if bench_free <= 0:
                    # 席满 → 六步流程(金门已过,净释放帧可直买)。
                    _sw = _acquire_yield(
                        card, 'order_4',
                        lambda card=card: _emit_buy(card,
                                                    'press_buy_deployable'))
                    if _sw is not None:
                        return _sw
                    _count('press_buy_deployable_bench_full_gate')
                    continue
                _count('press_buy_deployable_hit')
                return _emit_buy(card, 'press_buy_deployable')

    # —— M6 富余转压牌库 ——
    # 停留刷窗口内(refresh_warranted 为真)本臂停用:窗口内金优先给刷新与目标卡,
    # 囤货买入与刷新争席;求值 = 本帧 M6 触发判定点即时求值(与刷新提案段同帧同参)。

    def _m6_fallback_band(stock_ok: bool) -> Action | None:
        """M6 一星兜底带:升星目标实费带内无货或无升星目标帧时启用——候选 = 与线内成员零重叠的 1★。
        stock_ok = 压牌库 S 预留契约现值(调用方传入):目标线未成型 ⇒ s_reserve 语境前提不成立,
        兜底带同弃权(防同帧双计违例键)。"""
        if not stock_ok:
            return None
        _count('m6_fallback_band_frame')
        for card in _buy_view('m6_fallback'):
            name = card.name or ''
            if not name or (card.star or 1) != 1:
                continue
            if name in obligation_members \
                    or not predicates.zero_overlap(name, k_members):
                continue
            cost = card_cost(card)
            if not refund_full_star_ok(1, cost):
                continue
            if mandate.dead_stock_pair_buy_reject_reason(
                    name, 1, bench, deployed, k_members):
                _count('m6_fallback_dead_stock_pair_blocked')
                continue
            if gold - cost < s_reserve:
                continue
            _count('m6_fallback_band_buy')
            return _emit_buy(card, 'm6_stockpile')
        return None

    _m6_exhausted = gold <= g_star   # 无富余 ⇒ 压牌库候选结构性耗尽(空转)
    _m6_arms = gold > g_star
    if _m6_arms:
        _m6_ok_w, _ = crit_refresh.refresh_warranted(gs, session)
        if _m6_ok_w:
            _count('m6_stay_window_yield')
            _m6_arms = False
    if _m6_arms:
        ok2, _ = mandate.check_seats(
            bench_free, 0, needs_bench=True, needs_board=False,
            name='', deployed_names=deployed_names)
        if not ok2:
            # 席满走让位评估:发射器不注入,净释放帧零动作,下帧席位空由
            # 正常 M6 臂接手;候选已去义务面线内件。
            for card in _buy_view('m6'):
                _m6_name = card.name or ''
                if not _m6_name or _m6_name in obligation_members:
                    continue
                if gold < card_cost(card):
                    continue
                _sw = _acquire_yield(card, 'order_4')
                if _sw is not None:
                    return _sw
            _count('m6_bench_full')
        elif not tier_w:
            _count('m6_overflow_strand')
            # 无升星目标 ⇒ 启用 M6 一星兜底带。
            _fb = _m6_fallback_band(contracts.ensure_contract(
                ('stockpile', 'stockpile_buy'),
                contracts.ContractCtx(k_members=k_members, k_target=k),
                counters))
            if _fb is not None:
                return _fb
            _m6_exhausted = True
        else:
            _stock_ok = contracts.ensure_contract(
                ('stockpile', 'stockpile_buy'),
                contracts.ContractCtx(k_members=k_members, k_target=k),
                counters)
            _p91_band = frozenset(crit_refresh.qualified_member_costs(
                buy_members, bench, deployed, level_of(gs)))
            if _p91_band:
                _count('p91_active_band_frame')
            _m6_cands = _buy_view('m6')
            if _p91_band:
                _m6_cands = sorted(
                    _m6_cands,
                    key=lambda c: 0 if (card_cost(c)) in _p91_band
                    else 1)
            if _front_window:
                _m6_cands = sorted(
                    _m6_cands,
                    key=lambda c: 0 if (card_cost(c)) <= 2 else 1)
            _m6_hit = False
            for card in _m6_cands:
                name = card.name or ''
                if name in obligation_members:
                    _count('m6_line_member_excluded')
                    continue
                cost = card_cost(card)
                okm, _mkey = crit_stockpile.stockpile_buy(
                    gold, s_reserve, bench_free, cost,
                    card.star or 1, tier_w) if _stock_ok else (False, '')
                if not okm:
                    if _mkey == 's_reserve':
                        _count('m6_s_reserve_reject')
                        if name:
                            counters['m6_s_reserve_remeet_frames_sum'] = (
                                counters.get(
                                    'm6_s_reserve_remeet_frames_sum', 0)
                                + _s_reserve_remeet_frames(
                                    level_of(gs), bench, deployed,
                                    card))
                    continue
                if gold < cost:
                    continue
                if _p91_band:
                    _count('p91_m6_same_axis_hit' if cost in _p91_band
                           else 'p91_m6_off_axis_hit')
                _m6_hit = True
                return _emit_buy(card, 'm6_stockpile')
            if not _m6_hit:
                _fb = _m6_fallback_band(_stock_ok)
                if _fb is not None:
                    return _fb
                _m6_exhausted = True

    # —— 垫件补位支:触发 = (停滞支出授权激活 ∨ 富余帧) ∧ 压牌库候选耗尽;
    # 未锁定期停滞授权支休眠,随锁定打开生效。
    _ff_stall_auth = False
    if getattr(_ist, 'locked_comp', None) and _lvl_readable:
        if level_of(gs) - len(deployed) > 0 or _zone_hit:
            _rp = (gs.shop.value.refresh_probs
                   if gs.shop.value is not None else None)
            _causal: list[str] = []
            _chaseable = False
            if _rp is None:
                _chaseable = True   # 概率条不可得:fail 向(视同可追)
            else:
                for _m in k_members:
                    if _cnt(_m, 2) > 0:
                        continue
                    _mch = _CW.get_char(_m)
                    _mcost = _mch.cost if _mch is not None else None
                    if _mcost is None:
                        continue
                    if effective_refresh_prob(
                            gs, level_of(gs), _mcost) <= 0.0:
                        _causal.append(_m)
                    else:
                        _chaseable = True
            if (_causal and not _chaseable) or _zone_hit:
                if _zone_hit:
                    _count('must_spend_l2_trigger')
                if gold > s_reserve:
                    _ff_stall_auth = True
    if (_ff_stall_auth or _zone_hit) and _m6_exhausted:
        _ff_sale = [c for c in _buy_view('fuel_filler_stall')
                    if (c.name or '')
                    and (c.name or '') not in obligation_members
                    and (c.star or 1) == 1
                    and predicates.zero_overlap(c.name or '',
                                                k_members)
                    and refund_full_star_ok(
                        1, card_cost(c))]
        if not _ff_sale:
            _count('fuel_not_on_sale')
        elif bench_free <= 0:
            # 席满走让位评估:发射器不注入,净释放帧零动作,下帧席位空由
            # 正常垫件补位支接手。
            for card in _ff_sale:
                if gold - card_cost(card) < s_reserve:
                    continue
                _sw = _acquire_yield(card, 'order_4')
                if _sw is not None:
                    return _sw
        else:
            for card in _ff_sale:
                name = card.name or ''
                cost = card_cost(card)
                if gold - cost < s_reserve:
                    _count('below_reserve')
                    continue
                try:
                    _ff_ok, _ff_why = deploy_plan.can_deploy_single_unified(
                        session, gs, name, 1)
                except Exception:   # noqa: BLE001  查询不可得
                    _ff_ok, _ff_why = False, 'precheck_unavailable'
                if not _ff_ok:
                    if _ff_why == 'precheck_unavailable':
                        _count('fuel_filler_stall_'
                               'precheck_unavailable')
                    else:
                        _count('fuel_filler_stall_fenced')
                        _count(f'fuel_filler_stall_fenced_'
                               f'{_ff_why}')
                        if _zone_hit:
                            _count(f'fuel_filler_stall_fenced_'
                                   f'l2_{_ff_why}')
                    continue
                _count('fuel_filler_stall_buy')
                mandate.stall_buys_register(
                    session, name, round_num_of(gs))
                _on_target_buy()
                return _emit_buy(card, 'fuel_filler_stall')

    # ===== 序 3/序 5:通用插件 + 凑星件(EV 面照旧,fail-closed)=====
    if not skeleton_only:
        if contracts.ensure_contract(
                ('buy', 'ev_buy_candidates'),
                contracts.ContractCtx(k_members=k_members, k_target=k),
                counters):
            cands, ckey = crit_buy.ev_buy_candidates(
                gold, s_reserve,
                (gs.shop.value.cards if gs.shop.value is not None else []),
                obligation_members,
                level=level_of(gs), window=card_w,
                counters=counters)
            if ckey:
                _count(f'shop_ev_{ckey}')
            elif cands:
                ok_seat, _ = mandate.check_seats(
                    bench_free, 0, needs_bench=True, needs_board=False,
                    name='', deployed_names=deployed_names)
                if not ok_seat:
                    # 席满走让位评估:发射器不注入,净释放帧零动作,下帧由
                    # 正常 EV 买入路径接手。
                    for cand in cands:
                        _slots = (gs.shop.value.cards
                                  if gs.shop.value is not None else [])
                        _slot = (_slots[cand.slot_idx]
                                 if cand.slot_idx < len(_slots) else None)
                        _card = (_slot.card
                                 if _slot is not None
                                 and _slot.kind == 'content' else None)
                        if _card is None:
                            continue
                        _sw = _acquire_yield(_card, 'order_5')
                        if _sw is not None:
                            return _sw
                    _count('shop_ev_bench_wait')
                else:
                    _deferred = []
                    for cand in cands:
                        _slots = (gs.shop.value.cards
                                  if gs.shop.value is not None else [])
                        _slot = (_slots[cand.slot_idx]
                                 if cand.slot_idx < len(_slots) else None)
                        card = (_slot.card
                                if _slot is not None
                                and _slot.kind == 'content' else None)
                        if card is None:
                            continue
                        if mandate.sold_this_round(session, gs,
                                                   card.name or ''):
                            _count('ev_buy_round_sold_excluded')
                            continue
                        veto, _vkey = crit_buy.ev_buy_veto(cand, gold) \
                            if contracts.ensure_contract(
                                ('buy', 'ev_buy_veto'),
                                contracts.ContractCtx(gold=gold),
                                counters) \
                            else (True, '')
                        if veto and not _zone_hit:
                            continue
                        if gold < cand.cost:
                            continue
                        if veto:
                            _deferred.append(card)
                            continue
                        return _emit_buy(card, 'ev_buy')
                    if _deferred:
                        _count('must_spend_ev_deferred')
                        return _emit_buy(_deferred[0], 'ev_buy')
                    _count('shop_ev_all_vetoed')
            else:
                _count('shop_ev_no_candidate')

    # ===== 序 6:纯冗余停买(反向门——不命中任何序即停)=====

    # ===== 刷新链三组件:判据 → 金线闸 → 发射 =====
    # 刷新负结果记忆:提案被拒(金线不足)→ 置会话标记 + 照常收店;重进帧标记在且
    # 状态无变化则跳过刷新提案(免费刷同闸),状态变化(节点/金/席位/星级目标)清标记。
    _block_key = _refresh_block_key(gs, gold, len(bench))
    if _st.refresh_blocked is not None \
            and _st.refresh_blocked != _block_key:
        _st.refresh_blocked = None
    if _st.refresh_blocked is not None:
        _count('shop_refresh_blocked_memory_skip')
    else:
        _free_left = gs.free_refresh_left.value
        if _free_left is not None and int(_free_left) > 0:
            # 免费刷新无条件刷:无判据门,免费次数已登记即刷;免费次数每节点
            # 重置/概率补给,低价值接受;仍受外层负结果记忆闸约束。
            shop_sess.note_refresh_counters(gs, 0)
            _mark_processing()
            return CwActionRefreshShopParam(cost=0,
                                            reason='free_refresh')
        _ok_w = False
        _wkey = 'contract_abstain'
        if contracts.ensure_contract(
                ('refresh', 'refresh_warranted'),
                contracts.ContractCtx(), counters):
            _ok_w, _wkey = crit_refresh.refresh_warranted(gs, session)
        if not _ok_w:
            # 判据拒绝只落拒因计数,不入负结果记忆——循环终止由判据自身承载。
            _count(f'shop_refresh_{_wkey}')
        else:
            # 金线闸:预留 = saturation_line + 停留目标实费档 ρ(ρ = stay_target 实费档,
            # 变费卡随档;未锁窗口 stay_target 恒空 → ρ=0,金线 = g* + 刷价)。
            # 升级优先于刷新:升级推迟期刷新维持拒绝,防「刷新烧凑金 → 升级永久 defer」饿死环。
            _reserve = g_star + _r2_card_reserve(gs)
            if contracts.ensure_contract(
                    ('refresh', 'r2_budget'),
                    contracts.ContractCtx(gold=gold, reserve=_reserve),
                    counters):
                if crit_refresh.r2_budget(
                        gold, _reserve, refresh_cost_effective(gs=gs)):
                    shop_sess.note_refresh_counters(
                        gs, refresh_cost_effective(gs=gs))
                    _mark_processing()
                    return CwActionRefreshShopParam(
                        cost=refresh_cost_effective(gs=gs),
                        reason='star_target')
                # 金线不足拒绝同样置记忆标记:状态不变就不重提刷新,消除重复提刷白转帧。
                if _zone_hit:
                    _count('must_spend_r1_budget_fail')
                _st.refresh_blocked = _block_key

    # ---- 收工 ----
    return _session_close(gs, _st, counters)

