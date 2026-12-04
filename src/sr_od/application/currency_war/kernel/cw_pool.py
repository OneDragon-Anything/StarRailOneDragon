"""货币战争 剩余牌库派生(固定牌库 − 持有;商店发牌与效果随机授予共用的采样空间)。
每卡副本数 1/2 费 27、3/4/5 费 9(常量 = data/cw_shop_odds.py 的 POOL_COPIES_PER_CARD,口径出处 =
docs/game/currency_war/research/economy.md);专家顾问不入基础牌库,解锁后按状态容器
gs.unlocked_experts 并入(每名 EXPERT_COPIES_ASSUMED 副本)。held 由 bench/deployed 星级派生
Σ 3^(star−1)(2★ 计 3、3★ 计 9),无「卖出回池」可变计数;剩余出现负值即 raise(守恒破)。
"""
from __future__ import annotations

from sr_od.application.currency_war.data.cw_chars import (
    CHARACTERS,
    EXPERT_CHARS,
    assert_expert_names,
)
from sr_od.application.currency_war.data.cw_shop_odds import POOL_COPIES_PER_CARD
from sr_od.application.currency_war.kernel.cw_economy import effective_cost
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_units_of,
    deployed_rows_of,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    RandomCharSpec,
    random_char_pool,
)

#: 专家入池副本数(首版建模假设,标注待核;普通卡 3/4/5 费同为 9)。
EXPERT_COPIES_ASSUMED: int = 9

# : 授予出口 v0 披露键(未实测):授予采样是否受商店「持有 ≥9 清空」约束,
# : 现态 = 不受
GRANT_BUCKET_NO_NINE_FILTER_V0: str = 'grant_bucket_no_nine_filter_v0'

#: 授予出口 v0 披露键·维度二(未实测):消费方抽名分布 = **按名均匀**,
#: 非按剩余副本数加权(本出口返回去重名集,不含权重信息)。
GRANT_BUCKET_UNIFORM_BY_NAME_V0: str = 'grant_bucket_uniform_by_name_v0'


def fixed_pool() -> dict[str, int]:
    """基础固定牌库(名 → 副本数):注册表非专家角色 × POOL_COPIES_PER_CARD 按费取副本;专家顾问与
    官方隐藏态(is_hide)不进池,专家解锁后经 remaining_pool 系列从 gs.unlocked_experts 并入。
    多档角色(同名多 cost 条目)按名归并,副本数全档一致。"""
    pool: dict[str, int] = {}
    for ch in CHARACTERS:
        if ch.is_expert or ch.is_hide:
            continue
        copies = POOL_COPIES_PER_CARD.get(ch.cost, 0)
        if copies > 0:
            pool[ch.name] = copies
    return pool


def unlocked_expert_copies(gs: GameState) -> dict[str, int]:
    """已解锁专家的入池副本账(名 → EXPERT_COPIES_ASSUMED);数据源 = 状态容器 gs.unlocked_experts。
    读取口过 assert_expert_names 成员闭集闸,防越界名混池。
    """
    names = tuple(gs.unlocked_experts.value or ())
    assert_expert_names(names)
    return dict.fromkeys(names, EXPERT_COPIES_ASSUMED)


def held_copies(gs: GameState) -> dict[str, int]:
    """持有副本账(名 → Σ 3^(star−1);状态容器 bench/deployed 星级派生)。
    试用与自有角色同池同计数;同名即同档(全场同名角色费用档唯一),按名归并即完整账。
    """
    held: dict[str, int] = {}
    front, back = deployed_rows_of(gs)
    units = list(bench_units_of(gs)) + [d for d in (*front, *back)
                                        if d is not None]
    for u in units:
        name = str(getattr(u, 'char_id', '') or '')
        if not name:
            continue
        star = max(1, int(getattr(u, 'star', 1) or 1))
        held[name] = held.get(name, 0) + 3 ** (star - 1)
    return held


def _remaining_and_held(gs: GameState, *,
                        include_experts: bool,
                        ) -> tuple[dict[str, int], dict[str, int]]:
    """(剩余池, held) 一次派生:剩余 = 固定 − held,守恒破(负值)显式 raise。
    include_experts = 是否并入解锁专家(商店发牌与效果随机授予两出口均 True)。
    held 中不在派生池的名(未解锁直接赠卡单位、cost=0 系统单位)跳过守恒检查。
    """
    fixed = fixed_pool()
    if include_experts:
        fixed.update(unlocked_expert_copies(gs))
    held = held_copies(gs)
    remaining: dict[str, int] = {}
    for name, copies in fixed.items():
        value = copies - held.get(name, 0)
        if value < 0:
            raise ValueError(
                f'牌池守恒破:{name} 剩余 {value} < 0(固定 {copies};'
                '池派生与持有约束不一致)')
        remaining[name] = value
    return remaining, held


def remaining_pool(gs: GameState) -> dict[str, int]:
    """剩余池 = 固定牌库(含解锁专家)− held;负值 = 池守恒破,显式 raise 不夹零
    (实机侧观测噪声同样可触发)。
    """
    return _remaining_and_held(gs, include_experts=True)[0]


def drawable_names(gs: GameState, cost: int) -> list[str]:
    """某费用档当前可进店名集(商店发牌出口)。三条件:effective_cost 档匹配
    (银狼LV.999 升费后当前档 = 状态容器 gs.lv999_cost_tier)∧ 剩余 > 0 ∧ held < 9
    (持有 ≥9 该牌不再进店;1/2 费 27 副本下 held ≥9 时仍有剩余,两条件不可互替)。
    """
    remaining, held = _remaining_and_held(gs, include_experts=True)
    return sorted(
        name for name, left in remaining.items()
        if left > 0 and held.get(name, 0) < 9
        and effective_cost(gs, name) == cost)


def grant_bucket_names(gs: GameState, cost: int) -> list[str]:
    """某费用档当前可被随机授予名集(效果随机授予出口)。两条件:effective_cost 档匹配
    ∧ 剩余 > 0,不含商店「持有 ≥9 清空」过滤(是否受约束未定案,v0 披露见模块常量)。
    纯查询:消费方必须先把回归/摘除写落状态容器再采样(先回归后重抽)。
    """
    remaining, _held = _remaining_and_held(gs, include_experts=True)
    return sorted(
        name for name, left in remaining.items()
        if left > 0 and effective_cost(gs, name) == cost)


def grant_char_pool(gs: GameState, spec: RandomCharSpec) -> list[str]:
    """随机角色授予采样空间 = 规格域 ∩ 当时牌库:random_char_pool 静态派生,
    再剔除未解锁专家(已解锁即入候选)。按名均匀掷骰由消费方承担,副本数/≥9
    过滤语义不在本池;过滤后空 = 全专家域且未解锁(现库不存在),运行期守卫兜底。
    """
    unlocked = frozenset(gs.unlocked_experts.value or ())
    return [n for n in random_char_pool(spec)
            if n not in EXPERT_CHARS or n in unlocked]
