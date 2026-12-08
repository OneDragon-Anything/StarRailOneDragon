"""敌人难度派生与 boss 名单:难度 = 纯派生函数,公式成分见本模块常量与策略注册表。
基础难度逐节点曲线候实机数据,补采前 base 按 None 披露、禁插值;溢出 bug(>200 敌 −100%)不建模。
boss:每局 3 位面各 1、池中随机 3(逐位面放回采样);RunConfig.boss_roster_override 局级输入优先。
词缀列表为局级输入(RunConfig);「开局不利」恒 −20 HP 由 cw_opening_hp 承载,词缀采样分支禁再实现任何 HP 类修正。
随机流键:boss 逐位面采样 M20/boss/{plane};设计权威版本见 sim-design.md。
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from sr_od.application.currency_war.kernel.cw_difficulty_account import (
    GROWTH_PER_STREAK,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    get_strategy,
    normalize_invest_name,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 每持 1 个该品质敌人的难度加成;银 = 白档
QUALITY_DIFFICULTY_BONUS: dict[str, int] = {'银': 0, '金': 3, '棱彩': 6}

#: 遭遇等级一~四档的难度加成(0/10/20/30)
ENCOUNTER_TIER_BONUS: tuple[int, ...] = (0, 10, 20, 30)

#: 圣杯试炼加成 +30;首版恒未激活(激活态占位,披露键见 HOLY_GRAIL_PENDING)
HOLY_GRAIL_BONUS: int = 30
HOLY_GRAIL_PENDING: str = 'holy_grail_activation_pending_u14'

#: 基础难度曲线未采样的披露键;base 为 None 时 total 也为 None,禁插值
DIFFICULTY_BASE_PENDING_U25: str = 'difficulty_base_curve_pending_u25'

#: boss 去重占位披露键(池中随机 3 未定放回/不放回,首版逐位面独立放回采样)
BOSS_DEDUP_PENDING: str = 'plane_boss_dedup_pending_u02'


@dataclass(frozen=True)
class DifficultyBreakdown:
    """难度账分解(已定案成分逐项披露;base None = 基础曲线未采)。"""

    #: 基础难度(节点曲线分量),补采实机数据前恒 None
    base: int | None
    #: 持卡品质加成合计(金3/彩6 每持 1)
    quality_bonus: int
    #: 遭遇等级加成(所选档;非遭遇节点 = 0)
    encounter_tier_bonus: int
    #: 特殊加成合计(伟大征服 streak 项;圣杯项未激活恒 0)
    special_bonus: int
    #: 策略静态 Δ 合计(节点型限定已应用;压难度为负值)
    strategy_delta: int
    #: 合计(base None → None:缺基础分量禁出合计值)
    total: int | None


@dataclass(frozen=True)
class DifficultyRecord:
    """难度账快照:每场战斗结算时点一条,记「这一仗按什么难度打」——品质分量/策略静态 Δ 取已选策略结算前现值,
    特殊加成取胜负前连胜(连胜转移在结算后),遭遇档取该节点所选档;base 恒 None(基础曲线未采,禁插值),圣杯恒未激活。
    纯簿记:难度不接入胜负判定,零随机流消费。
    坐标系:plane/round_num = 节点序位(与 gs.node 同源);node_kind = 结算节点类型(battle/encounter/boss/reward 等),非战斗节点不落账。
    """

    plane: int
    round_num: int
    node_kind: str
    breakdown: DifficultyBreakdown


def _strategy_delta_of(strategy_names: list[str], node_kind: str,
                       ) -> tuple[int, int]:
    """策略静态 Δ 合计(节点型限定在此应用)。
    返回 (静态 Δ 合计, 伟大征服族 per_streak 系数合计):动态项与节点无关(连胜驱动),
    静态项按 difficulty_node_types 过滤(注册表词 '遭遇'/'首领' ↔ 'encounter'/'boss')。
    """
    node_type_cn = {'encounter': '遭遇', 'boss': '首领'}.get(node_kind, '')
    delta_sum = 0
    per_streak_sum = 0
    for raw in strategy_names:
        s = get_strategy(normalize_invest_name(raw))
        if s is None or s.economy is None:
            continue
        e = s.economy
        if e.difficulty_delta:
            scoped = e.difficulty_node_types
            if not scoped or node_type_cn in scoped:
                delta_sum += e.difficulty_delta
        if e.difficulty_per_streak:
            per_streak_sum += e.difficulty_per_streak
    return delta_sum, per_streak_sum


def difficulty_of(strategy_names: list[str], *, node_kind: str,
                  streak: int, encounter_tier: int | None = None,
                  base: int | None = None,
                  holy_grail_active: bool = False,
                  ) -> DifficultyBreakdown:
    """难度账派生:纯函数,全部输入显式传入。
    streak = 无符号连胜计数(伟大征服动态项乘子);encounter_tier = 遭遇所选档 1 基(1..4),非遭遇节点传 None;
    base = 基础难度(局级输入档读数可传,节点曲线未采时 None);holy_grail_active = 圣杯激活态(首版恒 False)。
    """
    quality = 0
    for raw in strategy_names:
        s = get_strategy(normalize_invest_name(raw))
        if s is not None:
            # 难度豁免:difficulty_inflation_exempt 为真时该策略自身 rarity 不计品质通胀(全表仅远见挂此标记);
            # 验证用 sim 随局披露键 FORESIGHT_EXEMPTION_READING
            if (s.economy is not None
                    and s.economy.difficulty_inflation_exempt):
                continue
            quality += QUALITY_DIFFICULTY_BONUS.get(s.rarity, 0)
    tier_bonus = (ENCOUNTER_TIER_BONUS[encounter_tier - 1]
                  if encounter_tier is not None
                  and 1 <= encounter_tier <= len(ENCOUNTER_TIER_BONUS) else 0)
    delta, per_streak = _strategy_delta_of(strategy_names, node_kind)
    special = round(per_streak * GROWTH_PER_STREAK * streak)
    if holy_grail_active:
        special += HOLY_GRAIL_BONUS
    known = quality + tier_bonus + special + delta
    total = (base + known) if base is not None else None
    return DifficultyBreakdown(base=base, quality_bonus=quality,
                               encounter_tier_bonus=tier_bonus,
                               special_bonus=special,
                               strategy_delta=delta, total=total)


# ===== boss 名单 =====

def boss_pool() -> tuple[str, ...]:
    """boss 全池:数据源 = data/cw_enemy_data.BOSS_MECHANICS 注册表键集。"""
    return tuple(sorted(_CW.boss_mechanics))


def sample_plane_boss(rng: random.Random, plane: int) -> str:
    """单一位面 boss 采样(池均匀放回;``M20/boss/{plane}`` 流,引擎
    装配逐位面子流——去重语义无档,披露 :data:`BOSS_DEDUP_PENDING`)。"""
    pool = boss_pool()
    return pool[rng.randrange(len(pool))]


def resolve_plane_bosses(override: tuple[str | None, str | None, str | None]
                         | None,
                         sample: random.Random) -> tuple[str | None,
                                                         str | None,
                                                         str | None]:
    """三位面 boss 名单(RunConfig 局级输入优先)。
    override 位非 None 直用,None 位 → 内置池采样。
    sample = 引擎装配的 M20/boss 合流子流(逐位面依序消耗)。
    """
    return tuple(override[i] if override is not None
                 and override[i] is not None
                 else sample_plane_boss(sample, i + 1)
                 for i in range(3))
