"""奇兽花园选择画面策略(mandate_v1):只管招聘面板(三选一 + 5 档起可刷新),道具使用面板 bot 不处置。
优先序:专属未持有 > 专属已持有(升星版卡 = 效果文字带「→」)> 其余非经济型 > 经济型 > 道具候选
(一条龙不用道具,选了永不被用),同档按槽位升序。刷新建议 = 最佳落经济/道具档 ∧ 次数 > 0 ∧ 本节点
未建议过(``chimera_refreshed_nodes`` 键集保证每节点至多一次)。已招名单 = ``gs.chimera_garden.slots[*].name``,
缺席/None 按未持有处理并在 reason 披露;事实表按名字精确查,表外名字落「其余非经济型」档。输出纯值 dataclass。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.knowledge.cw_chimera_facts import (
    CHIMERA_FACTS,
    CHIMERA_ITEM_CANDIDATES,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_events import ChimeraOption
    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
        StrategyState,
    )

#: 优先档(小 = 优)。
_TIER_EXCLUSIVE_NEW: int = 1
_TIER_EXCLUSIVE_OWNED: int = 2
_TIER_OTHER: int = 3
_TIER_ECONOMIC: int = 4
_TIER_ITEM: int = 5


@dataclass(frozen=True)
class ChimeraPickDecision:
    """选卡决策。[索引定义] slot = 奇美拉候选物理卡位 1 基(左→右 = 调用方传入候选序,
    对应对局状态 ``chimera_opts[slot - 1]``,与 ``ChimeraOption.slot`` 同基);
    取值时机 = 本帧决策期快照。reason = 归因串(仅观测)。"""

    slot: int
    # slot:奇美拉候选物理卡位 1 基(左→右,与 ChimeraOption.slot 同基);本帧决策期快照
    reason: str


@dataclass(frozen=True)
class ChimeraRefreshSuggestion:
    """刷新建议(同节点至多一次;动作包装 ``CwActionRefreshChimeraParam`` 留 flow)。"""

    reason: str


def owned_names(gs: GameState) -> tuple[set[str], bool]:
    """已招名单(纯读):横幅线 ``gs.chimera_garden`` 的 ``slots[*].name``;返回 (名字集, 名单是否可信)。

    名单不可信的情形(按未持有处理,调用方披露):字段缺席/None、横幅不在场(``present`` 为假)、
    槽表为 None、或某已住槽名字为 None。
    """
    field = getattr(gs, 'chimera_garden', None)
    value = getattr(field, 'value', None) if field is not None else None
    if not isinstance(value, dict) or not value.get('present'):
        return set(), False
    slots = value.get('slots')
    if not slots:
        return set(), False
    names: set[str] = set()
    trusted = True
    for slot in slots:
        if not slot.get('occupied'):
            continue
        name = slot.get('name')
        if name is None:
            trusted = False
        else:
            names.add(name)
    return names, trusted


def candidate_tier(opt: ChimeraOption, owned: set[str]) -> tuple[int, str]:
    """一个候选的优先档(纯函数):返回 (档, 档名)。"""
    name = opt.name
    if name in CHIMERA_ITEM_CANDIDATES:
        return _TIER_ITEM, 'item'
    facts = CHIMERA_FACTS.get(name)
    if facts is not None and facts.exclusive:
        if name in owned or '→' in (opt.effect or ''):
            return _TIER_EXCLUSIVE_OWNED, 'exclusive-owned'
        return _TIER_EXCLUSIVE_NEW, 'exclusive-new'
    if facts is not None and facts.economic:
        return _TIER_ECONOMIC, 'economic'
    return _TIER_OTHER, 'other'


def decide(options: list[ChimeraOption], gs: GameState,
           state: StrategyState) -> ChimeraPickDecision | ChimeraRefreshSuggestion:
    """奇兽花园招聘面板决策(初版启发式;纯值出口,flow 包装动作词表)。

    - options = 对局状态 ``chimera_opts``(左→右 = 画面卡列序);
    - 决策序:已招名单 → 逐候选定档 → 最佳候选(档小 = 优,同档槽位小 = 优)→ 最佳落在 ④/⑤ 档且可刷
      且本节点未建议过 → 刷新建议(加节点键);否则选最佳。
    - 节点键 = ``gs.node_pos`` 的 (位面, 节点)。
    """
    if not options:
        return ChimeraPickDecision(slot=1, reason='no-options')
    owned, trusted = owned_names(gs)
    tiers = [candidate_tier(o, owned) for o in options]
    best_i = min(range(len(options)), key=lambda i: (tiers[i][0], i))
    best_tier, tier_name = tiers[best_i]
    trust_note = '' if trusted else '|garden-unread'
    if best_tier >= _TIER_ECONOMIC:
        left = gs.chimera_refresh_left.value
        node = getattr(gs.node_pos, 'value', None)
        plane, node_idx = (node[0], node[1]) if node is not None else (None, None)
        key = (plane, node_idx)
        if left is not None and left > 0 and key not in state.chimera_refreshed_nodes:
            state.chimera_refreshed_nodes.add(key)
            return ChimeraRefreshSuggestion(
                reason=f'chimera|refresh:best={tier_name}|left={left}{trust_note}')
    return ChimeraPickDecision(
        slot=options[best_i].slot,
        reason=f'chimera|pick:{tier_name}:{options[best_i].name}{trust_note}')
