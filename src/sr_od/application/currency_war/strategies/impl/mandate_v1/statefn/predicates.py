"""板面/目标线谓词(目标线 K/零重叠)+ 卖出资格物理谓词。目标线 K = 终局成员集(core ∪
shared,成员集单一源 = Comp.members)与零重叠资格(口径见 skill
strategy/12_line_and_intention.md)。升级触发不落本模块,单一源 = criteria/levelup.upgrade_trigger。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_comps import Comp
from sr_od.application.currency_war.kernel.cw_economy import loss_exact
from sr_od.application.currency_war.kernel.cw_exec_state import (
    bench_slot_unit,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    plane_of,
    round_num_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
    )


def line_members(comp: Comp | None) -> tuple[str, ...]:
    """目标线 K = 阵容的终局成员集(core ∪ shared,成员集单一源 = Comp.members)。
    阵容缺(None)→ 空元组(零重叠全开,fail 方向 = 可逆面默认做)。"""
    return comp.members if comp is not None else ()


def zero_overlap(name: str, k: tuple[str, ...]) -> bool:
    """与目标线 K 零重叠(资格条件「与终局阵容锁定零重叠」;
    M4 燃料件卖出的前提之一)。"""
    return name not in k


def item_slot_unsellable(unit: BenchSlot) -> bool:
    """占位件物理门(腾席卖出资格跨通道共享):备战槽非角色占席物品(tome/bookcard/supply_box)
    无卖出交互且无金币现值,任何星级不可变现 ⇒ 恒不入卖出资格集(实机采证见
    docs/game/currency_war/research/board_structure.md 备战栏)。新卖出通道必须经本谓词,禁内联复制 kind 判定;缺省 False 不误伤。
    """
    return bench_slot_unit(unit) is None


def is_unsellable_system_unit(name: str) -> bool:
    """系统召唤单位物理门:真值 = cw_chars.py SYSTEM_UNITS 注册段(投资策略召唤单位,不可卖
    ——真卖是无效交互,且混进卖出序会按中费 3 估、让位排序出无意义键值)。与
    item_slot_unsellable 互补:那面防非角色占席误卖,本面防系统单位误卖;未登记名不拦(卖出失败由上报链兜底)。
    """
    from sr_od.application.currency_war.data.cw_chars import SYSTEM_UNIT_ROSTER
    return name in SYSTEM_UNIT_ROSTER


def p1_blood_floor(state: GameState) -> bool:
    """P1 濒死带域谓词(hp ≤ HP_BAND_NEAR_DEATH ∧ plane == 1 ∧ hp 可信),现行消费面 = 纯观测
    (观测分键的带判定读口,不作决策依据)。不可信帧/hp 无值帧 fail 向不判线;P2+ 半边 =
    p2_blood_floor,两域互补不交;阈值单一源 = lambda_death.HP_BAND_NEAR_DEATH,禁字面量第二份。
    """
    from sr_od.application.currency_war.kernel.cw_discipline_rules import (
        hp_decision_trusted,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.lambda_death import (
        HP_BAND_NEAR_DEATH,
    )
    if state is None:
        return False   # 缺供给 fail-closed(D2 语义族;None 守卫显式化)
    if not hp_decision_trusted(state):
        return False
    if plane_of(state) != 1:
        return False
    hp = state.hp.value
    return hp is not None and hp <= HP_BAND_NEAR_DEATH


def p2_blood_floor(state: GameState) -> bool:
    """P2+ 濒死带域谓词(plane ≥ 2,与 p1_blood_floor 同构同阈、互补不交),现行消费面 = 纯观测
    (观测分键的带判定读口,不作决策依据)。信任门 = hp_decision_trusted(不可信帧 fail 向
    不判线);阈值单一源 = lambda_death.HP_BAND_NEAR_DEATH,禁字面量第二份。
    """
    from sr_od.application.currency_war.kernel.cw_discipline_rules import (
        hp_decision_trusted,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.lambda_death import (
        HP_BAND_NEAR_DEATH,
    )
    if state is None:
        return False   # 缺供给 fail-closed(D2 语义族;None 守卫显式化)
    if not hp_decision_trusted(state):
        return False
    if plane_of(state) < 2:
        return False
    hp = state.hp.value
    return hp is not None and hp <= HP_BAND_NEAR_DEATH


def t5_p1_false(gold: int, spend: int, rounds: int, net_income: int,
                cap_resolved: int) -> bool:
    """T5 未锁定止血买结构判据支撑:L(...) == 0 ⟺ 该帧出否决域(D = P1∧P2∧P3 恒假;P1/P2/P3 系
    历史谓词名承袭);判据全为注册表派生量,零 hp/胜率先验消费。net_income = 逐节点净收入
    Ī 现算值(调用方经 cw_economy.net_income 供给);cap=0 局 L≡0 ⇒ T5 全开方向安全;P1 真帧结构层不发出。
    """
    return loss_exact(gold, spend, rounds, net_income, cap_resolved) == 0


# ===== 前窗/零成型谓词族 =====

# : 零战斗节点词集 = 生产表中文词 + 英文词(战斗性判定的非战斗半边)。英文词与 kernel
# : cw_line_switch._ZERO_LOSS_NODE_KINDS 同集,因其模块私有就地展开,勿再散落第三份。
_FRONT_NONCOMBAT_NODES: frozenset[str] = frozenset(
    {'reward', 'supply', '奖励', '补给'})


def front_window_table_ready(gs: GameState) -> bool:
    """前窗查表前提探针(front_window_frame 的表在场半边;调用方用于
    「P1 帧但表缺」的零静默分键,避免调用侧复刻锚定逻辑)。"""
    return (gs.node_books.plane_node_table_plane == 1
            and bool(gs.node_books.plane_node_table))


def front_window_frame(state: GameState) -> bool:
    """P1 前窗备战帧谓词:plane==1 ∧ 当前轮 ≤ 首个战斗节点槽位(前窗含首战备战帧);节点表现读
    gs.node_books.plane_node_table(位面基准 plane_node_table_plane 防旧表跨位面误读),战斗性 =
    槽词不在 _FRONT_NONCOMBAT_NODES。fail-closed:表缺/基准不符 ⇒ False(分键 p90_front_table_missing);全零战斗词脏表 ⇒ 静默 False 不落分键。
    """
    plane = plane_of(state)
    round_num = round_num_of(state)
    if plane != 1:
        return False
    node_books = state.node_books
    if node_books.plane_node_table_plane != 1:
        return False
    table = node_books.plane_node_table or []
    first_battle_idx: int | None = None
    for i, node in enumerate(table):
        if str(node).strip() not in _FRONT_NONCOMBAT_NODES:
            first_battle_idx = i
            break
    if first_battle_idx is None:
        return False   # 脏表退化域:静默 False(边界注见 docstring)
    return 1 <= int(round_num or 0) <= first_battle_idx + 1


def zero_form_frame(deployed: list) -> bool:
    """零成型帧谓词:per-体系 board_factions[s] < 羁绊注册表[s].tiers[0];体系集 = SYSTEM_CARDS ×
    羁绊注册表 tiers[0] 本地同注册表派生(禁写字面阈值)。板面计数 = deployed_bond_counts
    单一源(bench 持有不计,激活档是板面档);engines_count 是体系合计标量,禁作 per-体系谓词。
    """
    from sr_od.application.currency_war.data.cw_traits_data import (
        trait_by_name,
    )
    from sr_od.application.currency_war.kernel.cw_deploy_logic import (
        deployed_bond_counts,
    )
    from sr_od.application.currency_war.kernel.cw_system_cards import (
        SYSTEM_CARDS,
    )
    system_tiers = tuple(
        (card.judge_factions[0], trait_by_name[card.judge_factions[0]].tiers[0])
        for card in SYSTEM_CARDS.values() if card.card_id != 'seele')
    deployed_names = {d.char_id or '' for d in (deployed or [])
                      if d is not None and (d.char_id or '')}
    board_factions = deployed_bond_counts(deployed_names)
    # 逐体系比较(任一体系达档 = 非零成型帧);全未达档 → 零成型帧。
    return all(board_factions.get(bond, 0) < tier
               for bond, tier in system_tiers)


def advances_four_system(name: str) -> bool:
    """体系推进件判定:角色羁绊标签命中体系键(SYSTEM_CARDS × 羁绊注册表派生,同
    zero_form_frame);零成型帧上全部体系 < tiers[0],任一体系成员买入都单调推进激活进度。
    方向级判定,非金量纲、不构成支出放行。
    """
    if not name:
        return False
    from sr_od.application.currency_war.data.cw_chars import get_char
    from sr_od.application.currency_war.kernel.cw_system_cards import (
        SYSTEM_CARDS,
    )
    ch = get_char(name)
    if ch is None:
        return False
    bonds = {card.judge_factions[0]
             for card in SYSTEM_CARDS.values() if card.card_id != 'seele'}
    return bool(bonds & ({*ch.factions} | {*ch.schools}))


__all__ = [
    'advances_four_system',
    'front_window_frame', 'front_window_table_ready', 'line_members',
    't5_p1_false', 'zero_form_frame', 'zero_overlap',
]
