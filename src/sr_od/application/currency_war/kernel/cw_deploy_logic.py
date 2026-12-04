"""deploy 域判定纯逻辑,只收纯决策;输入 = 状态容器形状。
部署「选人 + 落位」计划在策略层 strategies/impl/mandate_v1/deploy_plan.py,本模块不再承载。
现役面:判定 helper / fresh 账本族 / board_unique_key / engines_count 族 / deployed_bond_counts / board_target_line_weight(支撑观测)。
bench = 占席条目 BenchSlot 紧缩序,deployed = 行域 Unit;char_id 空串 = 未识别(围栏语义照旧上)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_chars import (
    get_char,
)
from sr_od.application.currency_war.data.cw_traits_data import trait_by_name
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_of,
    plane_of,
    round_num_of,
)
from sr_od.application.currency_war.kernel.cw_system_cards import SYSTEM_CARDS

if TYPE_CHECKING:

    from sr_od.application.currency_war.kernel.cw_game_state import (
        Unit,
    )

#: 过渡体系(羁绊, 阈值)对:从 SYSTEM_CARDS 派生,阈值经羁绊注册表 trait_by_name。
#: 遗留副本:权威版 = knowledge/cw_engine_facts.TRANSITION_TRAITS,本副本仅为 sim/旧判据消费保留,勿新增消费。
TRANSITION_TRAITS: tuple[tuple[str, int], ...] = tuple(
    (card.judge_factions[0], trait_by_name[card.judge_factions[0]].tiers[0])
    for card in SYSTEM_CARDS.values() if card.card_id != 'seele'
)


def engines_count(board_factions: dict[str, int],
                  deployed_names: frozenset[str] | set[str] = frozenset()
                  ) -> int:
    """过渡体系达成数 = board 羁绊计数达到 TRANSITION_TRAITS(羁绊, 阈值)对的个数;checks 模块经本模块消费(cw_sim 侧同名薄委托)。"""
    return sum(1 for bond, tier in TRANSITION_TRAITS
               if board_factions.get(bond, 0) >= tier)


def is_seele_system_member(char_id: str, bonds: set[str]) -> bool:
    """已退役桩:恒返回 False,签名保留防调用链断裂。"""
    del char_id, bonds
    return False


#: 板面目标线羁绊集 = TRANSITION_TRAITS 键集;纯遥测观测适用,不进任何判据。
SYSTEM_LINE_FACTIONS: frozenset[str] = (
    frozenset(b for b, _t in TRANSITION_TRAITS))


def board_target_line_weight(
        deployed_names: frozenset[str] | set[str] | list[str]) -> int:
    """B_t:板面目标线支撑计数(件级,纯遥测观测面,不进判据)。
    逐件判定 = 全羁绊(factions+schools)∩ SYSTEM_LINE_FACTIONS 非空,命中件计 1,双籍件只计 1;bench 囤件不计入(上场了才算支撑)。
    与换人判据的支撑件计数是不同辖域的两个口径,禁互相替代;B_t 消费只走本函数。
    """
    n = 0
    for name in deployed_names:
        if bool(_bonds_named(name) & SYSTEM_LINE_FACTIONS):
            n += 1
    return n


def _bonds_named(char_id: str) -> set[str]:
    """按名字查全羁绊(factions+schools);未识别/未注册 → 空集。"""
    ch = get_char(char_id) if char_id else None
    if ch is None:
        return set()
    return set(ch.factions) | set(ch.schools)


def deployed_bond_counts(deployed_cids: set[str]) -> dict[str, int]:
    """场上羁绊计数(件级);未注册名不计(无名可判即无阵营信号)。"""
    out: dict[str, int] = {}
    for cid in deployed_cids:
        ch = get_char(cid) if cid else None
        if ch is None:
            continue
        tags = tuple(ch.factions or ()) + tuple(ch.schools or ())
        for f in tags:
            out[f] = out.get(f, 0) + 1
    return out


# 轮内新鲜度排除载体:宿主 = GameState.round_fresh_buys(kernel/cw_game_state.py 字段注),唯一入口 = 本模块 record_fresh_buy。
# 键式 = {'phase': (plane, round_num), 'names': list[str]},位面/轮次推进自动失效。
# 被截断器丢弃的买入意图也入排除集:宁可过度排除(压制合法 swap),不漏记。


def _fresh_phase(state: GameState | None) -> tuple:
    """相位键读法(状态容器读口;None = 缺读缺省 (None, 1))。"""
    if state is None:
        return (None, 1)
    return (plane_of(state), round_num_of(state))


def record_fresh_buy(session: object, gs: GameState | None,
                     name: str) -> None:
    """轮内新鲜度排除登记:动作发出点调用,同一批多个买入意图逐名入集(漏记 = 卖出环切不断)。
    gs 在场写 gs 字段;gs 缺席走 session 状态容器读口兜底,None session 写一次性空载体。
    """
    if not name:
        return
    host = gs if gs is not None else game_state_of(session)
    reg = host.round_fresh_buys.value
    phase = _fresh_phase(gs)
    if not isinstance(reg, dict) or reg.get('phase') != phase:
        names: list[str] = []   # 新相位(或首次):整体换记录(set→list 转形)
    else:
        _cur = reg.get('names')
        names = list(_cur) if isinstance(_cur, list) else []
    if name not in names:
        names.append(name)
    host.write_logic(host.round_fresh_buys, {'phase': phase, 'names': names},
                     produced_by='record_fresh_buy',
                     evidence='fresh_buy_emit',
                     sig=ChannelSig(family='logic_action',
                                    actor='CwDeployLogic', mode='compute'))


def fresh_buys_of(session: object,
                  gs: GameState | None) -> frozenset[str]:
    """读当前位面轮内有效的新鲜买入名集(跨轮 = 空集,自动失效)。"""
    host = gs if gs is not None else game_state_of(session)
    reg = host.round_fresh_buys.value
    if not isinstance(reg, dict):
        return frozenset()
    phase = _fresh_phase(gs)
    if reg.get('phase') != phase:
        return frozenset()
    names = reg.get('names')
    return frozenset(names) if isinstance(names, list) else frozenset()


def fresh_buys_sell_face(session: object) -> frozenset[str]:
    """L1 卖侧「本轮已买」标志读端(fail-closed):相位 (plane, round_num) 自 session 状态容器读口解析,不消费调用方显式传轮。
    黑板帧可得:常规键对读,相位失配 = 空集(轮界自动过期);黑板帧不可得:返回当前记录 names 全集,过度排除上界 = 单轮。
    读取零销账,过期由相位失配整体作废。
    """
    reg = game_state_of(session).round_fresh_buys.value
    if not isinstance(reg, dict):
        return frozenset()
    names = reg.get('names')
    if not isinstance(names, list):
        return frozenset()
    _gs = game_state_of(session)
    node = _gs.node.value
    if node is not None:
        phase = (plane_of(_gs), round_num_of(_gs))
        if reg.get('phase') != phase:
            return frozenset()   # 相位失配 = 跨轮,整体作废(零销账)
        return frozenset(names)
    # 节点未定帧(开局前):fail-closed 排除当前记录全集(方向安全,上界单轮)
    return frozenset(names)


# ===== 板上唯一性守卫 =====



def board_unique_key(bc: Unit) -> str | None:
    """板上同名唯一性判据键:char_id 空(未知身份)→ None 不参与查重;其余 = char_id 本身。"""
    return getattr(bc, 'char_id', '') or None
