"""货币战争 · 方向载体模块(过渡候选机器 + 囤货/回退接口;纯逻辑,不碰游戏)。
终局线锁定归策略层候选-锁定制(mandate_v1.session_scope,锁定后不换线);本模块保留三族:
过渡候选机器(update_transition_candidates/``transition_locked``,终局锁定写入即退役清空)、
囤货与回退接口(hoard_target_set/k_empty_window_fallback/``locked_buy_*`` 族)、定型权威(committed_authority)。
本模块只改囤货方向(输出「囤货目标集合」供买侧消费),不改板上、不产出任何上场/换人动作。
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_shop_odds import (
    DISTINCT_CARDS_PER_COST,
    refresh_prob,
)
from sr_od.application.currency_war.kernel.cw_comps import (
    TRANSITION_COMBO_PARTS,
    TRANSITION_LIBRARY,
    Comp,
    bond_score_members,
    derive_key_equips,
    form_progress,
    get_comp,
    transition_bond_of,
)
from sr_od.application.currency_war.kernel.cw_exec_state import (
    BENCH_CAPACITY,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_units_of,
    deployed_rows_of,
    level_of,
    max_units_of,
    plane_of,
    round_num_of,
    shop_payload_content_cards,
)
from sr_od.application.currency_war.kernel.cw_line_scales import (
    FEAR_PENALTY,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    PLANE_NODE_TABLES,
)
from sr_od.application.currency_war.kernel.cw_plugins import (
    cross_line_skeleton as _cross_line_skeleton,
)
from sr_od.application.currency_war.kernel.cw_strategy_session import (
    strategy_state_of,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_registry import (
        DecisionV2Registry,
    )
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )

# ===== 常量 =====
# 跨线骨架件:弱意向态只囤这批。派生自 ``cw_plugins.W16_MAJORITY_LINES``
# (≥3 线过半 8 张 + 恰 2 家族过半且非线级 carry 的边界 2 张),派生规则见 ``cw_plugins.cross_line_skeleton``;快照测试校验派生结果(不等 = 数据错)。


CROSS_LINE_SKELETON: tuple[str, ...] = _cross_line_skeleton()


@dataclass
class IntentionState:
    """方向状态载体(过渡候选机器 + kernel 派生缓存)。
    ``locked_comp``/``phase`` = 锁定线槽派生缓存,写端 = mandate_v1.session_scope;
    ``transition_locked`` = 过渡层锁定态,写端 = update_transition_candidates。
    机器时代字段(``weak_comp``/``lock_layer``/``evicted``/``demoted_endgame`` 等)无写端恒缺省,
    读端按保守缺省语义消费(evicted=∅ 恒空集/demoted=False)。"""

    phase: str = 'unlocked'  # 'unlocked' | 'locked'('weak' 已不可达;派生缓存,写端 = session_scope)
    locked_comp: str = ''              # 锁定线(COMP_LIBRARY 套名)
    lock_layer: int = 0                # 锁定时信号层(撤销出口②的「更高层级」基准)
    lock_plane: int = 0                # 锁定时机(遥测)
    lock_round: int = 0
    forced: bool = False               # 强制终局阵容锁定产生(P3 入口)
    weak_comp: str = ''                # 降级来源线(遥测;弱意向不指向具体线)
    demoted_endgame: bool = False      # 降格终局标记(全不可达;「赢不了就少输」)
    evicted: set[str] = field(default_factory=set)        # 冻结超限移出候选集的线
    transition_locked: str = ''
    """过渡锁定条目名(空 = 未锁;非空 = 锁定条目名;写端单一 =
    ``update_transition_candidates``)。

    - 候选槽内条目成型即锁,锁后不换、不解、不重评(两套阵容库独立、
      各自候选与锁定,用户 2026-11-04 裁定;候选外条目偶然凑齐羁绊
      不锁——计分门控防偶然锁定);
    - 与终局锁定互不覆写:终局锁定写入点 = 过渡层退役清空出口
      (候选槽、本字段同点清空);位面切换不触发退役;
    - 承接旧 ``transition_locked_systems`` 槽的全部职责(锁定后的保护
      对象载体,合并裁定——不并存两套锁定态);
    - 遥测:``serialize_intention`` 字段全量序列化自动携带。
    """

    last_event: str = ''               # 最近一次状态转移(判读/遥测标记点)
    revoke_evidence: dict[str, object] = field(default_factory=dict)
    """撤销出口①开窗的证据字段快照(实机判读标记点,设计 R3.5「无证据
    字段的开窗=守卫失效」;serialize_intention 全量序列化自动携带)。

    - 写入端 = update_intention 撤销出口①开窗分支(唯一写入点,每次
      开窗整体覆写);keys:kind/miss_count/n_req/q/eps/alt_comp/e_alt/
      asset_thickness/a_min(语义见该分支注释)。出口③
      (supply_infeasible)同字段载体:kind/g_locked/alt_comp/g_alt/
      eps/h_eff/hp(见该分支注释)。
    - 清空时机 = _lock(重锁即证据消费完毕)与冻结驱逐/降格(转移
      不经撤销,证据随之失效)。空 dict = 本局尚无撤销开窗。"""

@dataclass(frozen=True)
class HoardTarget:
    """锁后效果的输出契约:囤货目标集合(买侧唯一消费面;不改板上)。
    - ``char_targets``:角色件集合;
    - ``equip_targets``:装备材料件(意向线 equip_assign 投影);
    - ``mode``:'locked' | 'forced' | 'p1_pair' | 'p1_transition'
    (锁定线采购集/强制锁定/过渡层方向采购集/空窗回退见即买并集;token 名沿用历史键面,遥测判读兼容)。
    """

    char_targets: frozenset[str]
    equip_targets: frozenset[str]
    mode: str


# ===== 内部派生 =====


def intention_core(comp: Comp) -> str:
    """一条线的「意向核心」= ``core_chars[0]``(首位为定义件)。
    单一核心保证 miss 计数良定义(避免花火/瓦尔特类共享件在多线间产生噪声信号)。
    """
    return comp.core_chars[0] if comp.core_chars else ''


def _visible_chars(gs: GameState) -> set[str]:
    """当前可见角色规范名:shop 在店 + bench/deployed 到手(识别层已归一)。"""
    names: set[str] = set()
    _shop = gs.shop.value   # payload 域:非当前画面 None(波3 切换)
    for card in shop_payload_content_cards(_shop):
        if card.name:
            names.add(card.name)
    front, back = deployed_rows_of(gs)
    for u in (*front, *back, *bench_units_of(gs)):
        if u is not None and u.char_id:
            names.add(u.char_id)
    return names


def plane_remaining_nodes(gs: GameState, session=None) -> int:
    """位面内剩余节点数(含当前轮;冻结超限的对照量)。
    位面轮数按 ``nodes_of_plane(session)`` 本位面真值(P2=7);
    session 缺省 None → 回退节点序列默认表 P1 长(裸调用兼容)。
    """
    from sr_od.application.currency_war.kernel.cw_node_schedule import (
        node_sequence_of,
    )
    from sr_od.application.currency_war.kernel.cw_plane_table import nodes_of_plane
    n = nodes_of_plane(session) if session is not None \
        else len(node_sequence_of(1, None))
    r = min(max(1, round_num_of(gs)), n)
    return n - r + 1


def total_remaining_nodes(gs: GameState) -> int:
    """全局剩余节点数(可达性对照量):剩余 = Σ_{p>=plane} len − round + 1(含当前节点)。
    位面 ∉ 序列表键集(≥4)→ 0(表外防御);场字段 None(未注册)回退默认表。"""
    seqs = gs.node_seq_by_plane.value
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    p = plane_of(gs)
    if p not in tables:
        return 0
    return sum(len(t) for k, t in tables.items() if k >= p) \
        - round_num_of(gs) + 1


def encounter_window_rounds(char_name: str, level: int) -> float:
    """单张核心的「再遇窗口」期望轮数 ≈ 1/q:单格出该角色概率 r = p(level,cost)/v(忽略 depletion),
    5 格商店至少一张 q = 1-(1-r)^5,期望轮 = 1/q。窗口未开(p=0)→ inf。
    """
    ch = _CW.get_char(char_name)
    if ch is None:
        return 0.0   # 未识别角色:不构成不可达证据,按立即可达处理
    p = refresh_prob(level, ch.cost)
    if p <= 0:
        return float('inf')
    v = DISTINCT_CARDS_PER_COST.get(ch.cost, 13)
    r = p / v   # 单格出该角色近似;owned depletion 留 sim 校准

    q = 1.0 - (1.0 - r) ** 5
    return 1.0 / q if q > 0 else float('inf')


def _core_reachable(comp: Comp, gs: GameState,
                     visible: set[str]) -> bool:
    """强制终局阵容锁定对象限定:核心已在手 或 再遇窗口期望 ≤ 剩余节点数(点0〔修N4〕)。"""
    core = intention_core(comp)
    if not core:
        return False
    if core in visible:
        return True
    return encounter_window_rounds(core, level_of(gs)) <= total_remaining_nodes(gs)




def _owned_chars(gs: GameState) -> set[str]:
    """已到手角色名(bench+deployed;不含 shop 可见——锁定要求贯穿件到手,店里出现过不构成方向承诺)。"""
    front, back = deployed_rows_of(gs)
    return {u.char_id for u in (*front, *back, *bench_units_of(gs))
            if u is not None and u.char_id}


def _asset_thickness(comp: Comp, gs: GameState) -> float:
    """候选线资产厚度:板上+bench 中该线终局件数(副本计星级当量:每副本按其 star 计)。
    终件 = core_chars,非终局件(跨线骨架件等)不抬本线厚度。"""
    _front, _back = deployed_rows_of(gs)
    pool = [*_front, *_back, *bench_units_of(gs)]
    star_of = {u.char_id: u.star for u in pool
               if u is not None and u.char_id}
    return float(sum(star_of.get(name, 0) for name in comp.core_chars))


def _core_miss_q(core: str, level: int) -> float:
    """核心单轮「至少一张出现」概率 q = 1-(1-r)^5(5 格商店;与 encounter_window_rounds 同一静态近似,
    r=p/v 忽略 depletion)。窗口未开(refresh_prob=0)或角色未识别 → 0.0(调用方按上限保险接管)。"""
    ch = _CW.get_char(core)
    if ch is None:
        return 0.0
    p = refresh_prob(level, ch.cost)
    if p <= 0:
        return 0.0
    r = p / DISTINCT_CARDS_PER_COST.get(ch.cost, 13)
    return 1.0 - (1.0 - r) ** 5




def p2_supply_horizon(gs: GameState,
                      session: StrategySession | None = None) -> int:
    """P2 有效供给视界 H = 位面剩余节点数(本位面真值,P2=7)。H 只含日程维,hp 不入视界
    (hp 是对局结果不是策略决策输入)。适用范围 = P2(P1/P3 调用面禁用)。
    """
    return plane_remaining_nodes(gs, session)




def line_completion_feasibility(gs: GameState,
                                comp: Comp | None,
                                session: StrategySession | None = None,
                                visible: set[str] | None = None) -> float:
    """P2 终局锁定可行性 G = P(线核心缺件在有效视界 H 内全部现身):单件现身率 F_m = 1−(1−q_m)^H,
    G = ∏ F_m(缺件独立近似会高估真实 G,故只用于「不可行」侧的保守开闸)。终件口径 = core_chars
    (shared/替班不计);缺件已到手或在店 → 该件按已兑现计;某缺件该级 refresh_prob=0 → G=0;comp 为 None → 0.0。
    """
    if comp is None:
        return 0.0
    h_eff = p2_supply_horizon(gs, session)
    if h_eff <= 0:
        return 0.0
    vis = _visible_chars(gs) if visible is None else visible
    owned = _owned_chars(gs)
    g = 1.0
    for m in comp.core_chars:
        if m in owned or m in vis:
            continue
        q = _core_miss_q(m, level_of(gs))
        if q <= 0.0:
            return 0.0
        g *= 1.0 - (1.0 - q) ** h_eff
        if g <= 0.0:
            break
    return g


# ===== 过渡阵容库候选机器 =====
# 过渡层与终局层两套阵容库独立,各自候选与锁定。本表 = 过渡词缀/boss 减分表:键 = 词缀注册名或 boss 名,值 = 被克制的羁绊名列表,行集依据 = cw_affinity_table 线级登记的羁绊投影。
# 计分 = 成员持有先行 + 词缀/boss 统一减分制(纯减分不设排除——量子熄火等词缀是暂时性削弱,减分足够大时条目自然排不进前 3);量子/贝键组合条目按条目只减 1 次。


TRANSIT_AFFIX_PENALTY: dict[str, list[str]] = {
    '量子熄火': ['量子同频', '贝洛伯格'],  # 克量子/贝键组合条目(希儿量子行登记)
    '丢失幸运': ['量子同频', '贝洛伯格'],  # 同上
    '免死金牌': ['量子同频', '贝洛伯格'],  # 同上
    '极速制冷': ['量子同频', '贝洛伯格'],  # 同上
    '以人为本': ['量子同频', '贝洛伯格'],  # 同上
    '净化身心': ['持续伤害'],             # 敌解负面拆 DOT 结算(DOT队行登记)
    '永久创伤': ['燃血'],                 # 万敌行登记(过渡组合条目暂无燃血键)
    '深穹智械科技': ['救世主'],            # boss 克制登记(同上,暂零命中)
    '红绿灯': ['救世主', '燃血'],          # boss 克制登记(同上,暂零命中)
}

#: 过渡减分单一档:命中一条克制源对条目档 0 键 → 固定负分,量级与终局怕档一致(cw_line_scales.FEAR_PENALTY);不设重开级天文数字档。
#: 终局线分的词缀/boss 面不动(线级登记更细,与本表数据同源、粒度分工)。
TRANSIT_AFFIX_PENALTY_SCORE: float = float(FEAR_PENALTY)

#: 过渡候选数(与终局候选数 ``CANDIDATE_TOP_N`` 同值复用;kernel 禁 import 策略层,两处值禁单侧漂移,改值须两处同改)。
#: 策略层消费点 = shop.py 过渡货架资格臂虚拟帧切片(虚拟/实机帧同 N)。
_TRANSITION_CANDIDATE_TOP_N: int = 3


def transition_entry_of(name: str) -> Comp | None:
    """过渡条目名 → ``TRANSITION_LIBRARY`` 条目;未知名返 None。"""
    for e in TRANSITION_LIBRARY:
        if e.name == name:
            return e
    return None


def transition_member_set(comp: Comp) -> set[str]:
    """过渡组合条目的计分基准集 = 见即买集(禁消费点自算):查 ``TRANSITION_COMBO_PARTS``,
    各块 ``bond_score_members`` 并集,按角色去重。未知名返空集。
    """
    parts = TRANSITION_COMBO_PARTS.get(comp.name)
    if parts is None:
        return set()
    out: set[str] = set()
    for part_name in parts:
        blk = transition_bond_of(part_name)
        if blk is not None:
            out |= bond_score_members(blk)
    return out


def transition_library_buy_now_union() -> frozenset[str]:
    """过渡库全体条目见即买并集(冷启动/空窗回退目标;死循环防线:见即买 → 持有 → 计分 > 0 → 候选形成)。"""
    out: set[str] = set()
    for e in TRANSITION_LIBRARY:
        out |= transition_member_set(e)
    return frozenset(out)


def transition_active_entries(st: object) -> tuple[Comp, ...]:
    """过渡层活跃条目序:过渡锁定 = (锁定条目,);未锁定 = 候选槽条目序(槽存条目名,未注册名跳过)。
    终局锁定帧候选槽/过渡锁定态已在锁定写入点清空,对空输入自然返回空元组。
    ``st`` = 策略器状态鸭子类型参数(读 ``transition_candidates`` 槽与 ``v3_intention.transition_locked``)。
    """
    ist = getattr(st, 'v3_intention', None)
    tl = getattr(ist, 'transition_locked', '') if ist is not None else ''
    if tl:
        e = transition_entry_of(str(tl))
        return (e,) if e is not None else ()
    out: list[Comp] = []
    for name in (getattr(st, 'transition_candidates', None) or ()):
        e = transition_entry_of(str(name))
        if e is not None:
            out.append(e)
    return tuple(out)


def transition_member_union(st: object) -> frozenset[str]:
    """过渡层贡献成员并集(保护名单/买面名单口径单一源):
    活跃条目见即买集的并集。"""
    out: set[str] = set()
    for e in transition_active_entries(st):
        out |= transition_member_set(e)
    return frozenset(out)


def transition_scores(held: frozenset[str] | set[str],
                      sources: tuple[str, ...]) -> list[tuple[str, float]]:
    """过渡组合条目计分与排序(纯函数):持有分(计分成员集 ∩ held)+ 词缀/boss 减分,过滤总分 > 0,
    按(分数降序, 注册序)返回有序全序列表。禁调用侧自排——tie-break 分叉会让虚拟候选序与实机锁定序分叉。
    """
    order = {e.name: i for i, e in enumerate(TRANSITION_LIBRARY)}
    out: list[tuple[str, float]] = []
    for entry in TRANSITION_LIBRARY:
        score = float(len(transition_member_set(entry) & held))
        keys = set(entry.core_faction_reqs)
        for src in sources:
            hit = TRANSIT_AFFIX_PENALTY.get(src)
            if hit and keys & set(hit):
                score += TRANSIT_AFFIX_PENALTY_SCORE
        if score > 0.0:
            out.append((entry.name, score))
    out.sort(key=lambda ns: (-ns[1], order[ns[0]]))
    return out


def update_transition_candidates(gs: GameState, ist: IntentionState,
                                 st: object = None,
                                 ) -> IntentionState:
    """过渡候选机器驱动(每 game-round 恰一次,就地改 ist 并返回;仅未终局锁定帧调用,终局锁定写入即退役清空)。
    计分(持有分 + 词缀/boss 减分)取前 ``_TRANSITION_CANDIDATE_TOP_N`` 写 ``transition_candidates`` 槽(写端唯一 = 本函数,``st`` 缺席不写)。
    候选槽内条目 ``form_progress`` ≥ 1.0 即锁 ``transition_locked``,锁后不换不重评;候选外偶然凑齐羁绊不锁。
    """
    held = _owned_chars(gs)
    sources = (*(gs.enemy_affixes.value or ()),
                *(b for b in (gs.plane_bosses.value or ()) if b))
    ranked = transition_scores(held, sources)
    names = tuple(name for name, _s in ranked[:_TRANSITION_CANDIDATE_TOP_N])
    if st is not None:
        with contextlib.suppress(Exception):
            st.transition_candidates = names
    if not ist.transition_locked:
        for name in names:
            entry = transition_entry_of(name)
            if entry is not None and form_progress(entry, gs) >= 1.0:
                ist.transition_locked = name
                ist.last_event = f'transition_lock:{name}'
                break
    return ist


def _line_hoard(comp: Comp) -> tuple[set[str], set[str]]:
    """意向线囤货采购集:角色件 = ``comp.members`` ∪ 档位键(core/bonus_faction_reqs)命中阵营∪流派的注册表成员;
    装备件 = derive_key_equips 到人配方投影。
    """
    chars = set(comp.members)
    factions = set(comp.core_faction_reqs) | set(comp.bonus_faction_reqs)
    if factions:
        for c in _CW.characters:
            # 档位键常含流派系羁绊(持续伤害/反击/击破等),单看 factions 轴会漏 schools 成员——目标集判定用「阵营 ∪ 流派」全集与档位键作交集。
            if (set(c.factions) | set(c.schools)) & factions:
                chars.add(c.name)
    equips = set(derive_key_equips(comp))
    return chars, equips


def hoard_target_set(gs: GameState, ist: IntentionState,
                     session: StrategySession | None = None,
                     registry: DecisionV2Registry | None = None,
                     visible: set[str] | None = None) -> HoardTarget:
    """锁后效果接口:输出「囤货目标集合」供买侧消费(只改囤货方向,不改板上)。
    终局锁定 → 锁定线采购集;未锁定 → 过渡锁定条目采购集或(过渡候选 ∪ 终局候选三线成员)并集;
    两层候选皆空 → 过渡库见即买并集(死循环防线)。过渡支 equip_targets 恒空。
    """
    if ist.phase == 'locked' and ist.locked_comp:
        comp = get_comp(ist.locked_comp)
        if comp is not None:
            chars, equips = _line_hoard(comp)
            return HoardTarget(frozenset(chars), frozenset(equips),
                               'forced' if ist.forced else 'locked')
    st = strategy_state_of(session) if session is not None else None
    chars: set[str] = set(transition_member_union(st)) if st is not None \
        else set()
    if st is not None:
        # 终局候选三线成员并集(core ∪ shared,与 k_members 名单同口径)
        for name in (getattr(st, 'line_candidates', None) or ()):
            c = get_comp(str(name))
            if c is not None:
                chars |= set(c.members)
    if chars:
        return HoardTarget(frozenset(chars), frozenset(), 'p1_pair')
    # 候选槽为空的回退:过渡库见即买并集
    return HoardTarget(transition_library_buy_now_union(), frozenset(),
                       'p1_transition')


def k_empty_window_fallback(gs: GameState,
                            ist: IntentionState,
                            session: StrategySession | None = None,
                            registry: DecisionV2Registry | None = None,
                            visible: set[str] | None = None,
                            ) -> tuple[frozenset[str], str]:
    """方向读口(``session_scope.direction_comp_of``)为 None 帧的目标成员集兜底,商店域与准备域共用——禁在消费域复制兜底逻辑。
    返回 (成员集, 分带 token),token 供拼遥测键 'shop_k_fallback_<token>':p1_gap = 候选全空 → hoard 回退
    (破「零买入→计分永不涨」死锁环);p1_lock_band = 过渡候选首位条目见即买集,派生空 ⇒ 链 hoard 回退兜底。"""
    st = strategy_state_of(session) if session is not None else None
    entries = transition_active_entries(st) if st is not None else ()
    if entries:
        members = frozenset(transition_member_set(entries[0]))
        return (members or hoard_target_set(
            gs, ist, session=session, registry=registry).char_targets), \
            'p1_lock_band'
    return hoard_target_set(gs, ist, session=session,
                            registry=registry).char_targets, 'p1_gap'


def committed_authority(state: GameState | None,
                        session: StrategySession | None) -> bool:
    """committed(已定型/非双轨期)判定:``target_comp`` 非空或 ``transition_locked`` 非空 → True。
    缺供给(状态/字段不可得)必须落 False 保守侧——缺省 True = 攒息门/双轨买门全开,禁。
    ``state`` = 状态容器单例,禁喂旧帧或手造鸭子镜像。
    """
    st = strategy_state_of(session) if session is not None else None
    if st is not None and getattr(st, 'target_comp', None) is not None:
        return True
    ist = getattr(st, 'v3_intention', None) if st is not None else None
    return bool(getattr(ist, 'transition_locked', '') or '') \
        if ist is not None else False


def committed_from(session: StrategySession,
                   state: GameState | None = None) -> bool:
    """committed 唯一合法读端(kernel 消费面经它取值,体内委托 ``committed_authority``)。
    有现读 state → 直取权威派生;无则取 session 状态容器(game_state_of),仍不可得时仅凭 ist 判定(缺供给 = 保守 False)。
    decision_v2.prep_brain 本名保留 import 重定向,消费方调用零改。
    """
    if state is not None:
        return committed_authority(state, session)
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
    )
    return committed_authority(game_state_of(session), session)


def locked_buy_scope(ist: IntentionState | None,
                     transition_candidates: tuple[str, ...] = (),
                     ) -> frozenset[str] | None:
    """锁定帧买侧「目标/非目标」判定基准 = 过渡层成员并集(锁定条目或候选条目展开)∪ ``locked_comp`` 采购集;
    两者皆空(空窗/降格终局)→ None(不约束)。``transition_candidates`` 参数缺省 () = 无候选供给——
    候选槽在策略器状态,消费方传槽值,禁现场重算第二源。
    """
    if ist is None:
        return None
    scope: set[str] = set()
    if getattr(ist, 'transition_locked', ''):
        e = transition_entry_of(str(ist.transition_locked))
        if e is not None:
            scope |= transition_member_set(e)
    for name in (transition_candidates or ()):
        e = transition_entry_of(str(name))
        if e is not None:
            scope |= transition_member_set(e)
    if ist.phase == 'locked' and ist.locked_comp:
        comp = get_comp(ist.locked_comp)
        if comp is not None:
            chars, _equips = _line_hoard(comp)
            scope |= chars
    return frozenset(scope) if scope else None


def locked_buy_membership(ist: IntentionState | None,
                          cap_hold: int | None = None,
                          ) -> frozenset[str] | None:
    """锁定帧(locked_comp 非空)买侧 line membership 权威口径(M2 义务面 = 锁局承诺面,与 locked_buy_scope 的机会买约束面分层)
    = ``_line_hoard`` 采购集——不能按 line_members 的 core∪shared 判,会漏档位键阵营/流派成员;未锁帧 → None。
    ``cap_hold`` 非 None 且超容 → 截断:core∪shared 优先全保,余量按级内 cost 升序;None = 保宽不截断。
    """
    if ist is None or not getattr(ist, 'locked_comp', ''):
        return None
    scope: set[str] = set()
    if getattr(ist, 'transition_locked', ''):
        e = transition_entry_of(str(ist.transition_locked))
        if e is not None:
            scope |= transition_member_set(e)
    comp = get_comp(ist.locked_comp)
    core_shared: set[str] = set()
    if comp is not None:
        chars, _equips = _line_hoard(comp)
        scope |= chars
        core_shared = set(comp.members)
    if not scope:
        return None
    if cap_hold is not None and len(scope) > cap_hold:
        return frozenset(_obligation_truncate(scope, core_shared, cap_hold))
    return frozenset(scope)


def _obligation_rank(names: set[str] | frozenset[str]) -> list[str]:
    """截断级内序:cost 升序,注册表声明序 tie-break——从 set 迭代会因哈希序使同费 tie-break 跨进程不确定(禁)。
    注册表外残名排末尾,不参与费率比较。"""
    ordered = list(dict.fromkeys(c.name for c in _CW.characters
                                 if c.name in names))
    known = sorted(ordered, key=lambda n: int(_CW.get_char(n).cost or 0))
    return known + sorted(n for n in names if n not in _CW.character_roster)


def _obligation_truncate(scope: set[str], core_shared: set[str],
                         cap_hold: int) -> list[str]:
    """容量可行截断:core∪shared 优先全保,余量按级内序(``_obligation_rank``)补其余 hoard。
    前提 core_shared ⊆ scope(``_line_hoard`` 构造保证)。
    """
    kept_core = _obligation_rank(core_shared)[:cap_hold]
    rest_budget = cap_hold - len(kept_core)
    if rest_budget <= 0:
        return kept_core
    rest_rank = _obligation_rank(scope - core_shared)
    return kept_core + rest_rank[:rest_budget]


def locked_buy_cap_hold(state: GameState | None) -> int | None:
    """容量可行截断的容量上界 = ``BENCH_CAPACITY + max_units(level)`` 现读(lv8 = 17)。
    返回 None = 缺读,消费方保宽——容量不可得帧不做截断收紧。
    """
    if state is None:
        return None
    level = level_of(state)
    if level <= 0:
        return None
    try:
        mu = int(max_units_of(state))
    except Exception:   # noqa: BLE001  容量派生缺供给 = 保宽
        return None
    if mu <= 0:
        return None
    return BENCH_CAPACITY + mu


def locked_faction_scope(ist: IntentionState | None,
                         transition_candidates: tuple[str, ...] = (),
                         ) -> frozenset[str] | None:
    """锁定帧的体系(羁绊键)集(evolve 提案/部署围栏消费)——``locked_buy_scope`` 同判据的阵营口径版本,
    约束需要羁绊键不是件名(off-lock 提案判 target_factions,键不含锁定 faction 会把锁定目标件整档解除)。
    过渡支 = 过渡层条目 ``core_faction_reqs`` 键;终局锁定帧 = core ∪ bonus 档键;两者皆空 → None(不约束)。
    """
    if ist is None:
        return None
    keys: set[str] = set()
    if getattr(ist, 'transition_locked', ''):
        e = transition_entry_of(str(ist.transition_locked))
        if e is not None:
            keys |= set(e.core_faction_reqs)
    for name in (transition_candidates or ()):
        e = transition_entry_of(str(name))
        if e is not None:
            keys |= set(e.core_faction_reqs)
    if ist.phase == 'locked' and ist.locked_comp:
        comp = get_comp(ist.locked_comp)
        if comp is not None:
            keys |= set(comp.core_faction_reqs) | set(comp.bonus_faction_reqs)
    return frozenset(keys) if keys else None


