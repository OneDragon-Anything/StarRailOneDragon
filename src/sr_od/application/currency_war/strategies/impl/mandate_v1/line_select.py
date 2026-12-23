"""终局线选择内核:纯加权和算线分 + top3 候选;判据正本 =
skill strategy/12_line_and_intention.md §1。候选入选证据门 =
env ∨ carry ∨ 插件 > 0,热度只作有证据线间的排序(不是入选理由);
锁定 = P2 兜底唯一路径(plane2_started ∧ p2_strategy_pick_done → 候选首名),
平分按注册序定终局;锁定写入唯一所有者 = session_scope.write_line_lock,禁直写。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_affinity_table import (
    affix_line_score,
    boss_line_score,
    strong_enemy_score,
)
from sr_od.application.currency_war.kernel.cw_comps import (
    COMP_LIBRARY,
    carry_anchor,
    carry_set,
)
from sr_od.application.currency_war.kernel.cw_invest_channels import (
    env_line_bonus,
    strategy_line_bonus,
)
from sr_od.application.currency_war.kernel.cw_line_scales import (
    CARRY_ANCHOR,
    CARRY_CORE,
    HEAT_PER_POINT,
    PLUGIN_BONUS,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import Comp
    from sr_od.application.currency_war.kernel.cw_game_state import GameState


#: 攻略热度映射表(数据源与口径见 skill strategy/12_line_and_intention.md
#: §1.1,十类帖数 → 21 线映射);未登记线取 0。每点 +cw_line_scales.HEAT_PER_POINT,
#: 满热度 274 < 1 插件(持有实证 > 社区先验)。
LINE_HEAT: dict[str, int] = {
    # —— 十类(类级篇数)——
    '列车同行·反震': 165,    # 姬子列车 A 反震(底稿 ~60%×274;批 3 拆分)
    '列车同行·直伤': 70,     # 姬子列车 B 输出(底稿 ~25%×274;批 3 拆分)
    # 姬子类全量 274 篇拆分:A 165 + B 70 + 特化 ≈39(按主输出方向归入,不单列)。
    '命运圣杯红A': 118,     # 圣杯双核心
    '双王圣杯': 118,        # 圣杯双核心
    '狼尊欢愉': 68,         # 银狼欢愉
    '黄泉减益': 50,
    '万敌单C': 40,          # 万敌燃血
    '希儿量子': 38,
    '反甲白厄': 38,         # 白厄反甲
    '大黑塔银河学者': 38,   # 大黑塔群攻
    '绯英欢愉': 25,
    'DOT队': 20,            # DOT 卡芙卡
    '专家桑博DOT': 20,      # DOT 卡芙卡(桑博专家变体)
    # —— 其他长尾桶(~40;桶内终局裁定 = 注册序)——
    '千冶减益': 40,
    '巡海击破': 40,
    '龙丹战技点': 40,
    '火花星间旅人': 40,
    '银枝群攻': 40,
    '昼神阿雅': 40,
    '追击飞霄': 40,
    '景元仙舟': 40,
}

#: COMP_LIBRARY 注册序索引(线名 → 注册下标);全维平分的终局裁定
#: = 注册序首线,显式声明而非靠遍历序隐式定锁。
_COMP_REG_INDEX: dict[str, int] = {c.name: i for i, c in enumerate(COMP_LIBRARY)}

#: 候选数量(用户偏好值)。
CANDIDATE_TOP_N: int = 3


@dataclass(frozen=True)
class OpeningCtx:
    """开局简报上下文:线分词缀/boss/投资/装备分量的输入面,从 GameState 现读。
    enemy_affixes = 词缀名元组(键空间 = AFFIX_EFFECTS 注册名 + 独立强敌键
    「红绿灯」,未注册名透传);plane_bosses = 三位面 boss 名(非 None 项);
    held_invest = 投资持有名集(active_strategies ∪ active_env);
    held_equips = 装备持有多重集(装备证据分量的输入面)。
    """

    enemy_affixes: tuple[str, ...] = ()
    plane_bosses: tuple[str, ...] = ()
    held_invest: frozenset[str] = frozenset()
    held_equips: tuple[str, ...] = ()


def opening_ctx_of(gs: GameState) -> OpeningCtx:
    """开局简报上下文现读(三调用方共用读口)。未观察字段自然为空 =
    对应分量 0 分(缺读不虚构)。
    """
    affixes = tuple(gs.enemy_affixes.value or ())
    bosses = tuple(b for b in (gs.plane_bosses.value or ()) if b)
    equips = tuple(gs.equips.value or ())
    return OpeningCtx(enemy_affixes=affixes, plane_bosses=bosses,
                      held_invest=held_invest_names_of(gs),
                      held_equips=equips)


def held_chars_of(gs: GameState) -> frozenset[str]:
    """持有角色名集(bench ∪ 场上;锁定判定与持有证据分的持有读面)。

    空名不计(占位件/未识别件不构成持有证据)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_units_of,
        deployed_rows_of,
    )
    front, back = deployed_rows_of(gs)
    names = {u.char_id for u in (*front, *back, *bench_units_of(gs))
             if u is not None and u.char_id}
    return frozenset(names)


def held_invest_names_of(gs: GameState) -> frozenset[str]:
    """已持有投资名集(投资策略名单 ∪ 已选投资环境;投资通道派生的输入面)。"""
    strategies = list(gs.active_strategies.value or ())
    env = gs.active_env.value
    if env:
        strategies.append(env)
    return frozenset(strategies)


@dataclass(frozen=True)
class LineScore:
    """线分数值分解,total = 各分量和。证据门 gate_positive =
    env ∨ carry ∨ 插件 > 0,不含热度/装备——热度与装备证据只参与排序,
    不点亮线(买到装备 ≠ 能上人)。
    """

    carry: int      # 证据·carry 层(基准 +8000/名 + 其余 core +4000/名)
    plugin: int     # 证据·插件层(线成员 − carry,+500/名)
    equip: int      # 证据·装备层(key_equips 逐件持有,+500/件=插件档;批 3)
    heat: int       # 攻略热度(LINE_HEAT × +1/点)
    invest: int     # 投资环境分 + 投资策略分(通道派生)
    affix: int  # 词缀分(含重开级/无燃料底线/兜底泛化)
    boss: int       # 敌情克制分(Σ三只 boss + 非 boss 强敌——红绿灯/扑满)

    @property
    def total(self) -> int:
        return (self.carry + self.plugin + self.equip
                + self.heat + self.invest + self.affix + self.boss)

    @property
    def gate_positive(self) -> bool:
        """候选入选证据门(命名访问,禁切片——分量集显式定义)。"""
        return (self.invest > 0 or self.carry > 0
                or self.plugin > 0)


def equip_evidence_bonus(comp: Comp,
                         held_equips: tuple[str, ...]) -> int:
    """装备证据分量:线 key_equips 逐件持有,每件 PLUGIN_BONUS;
    重复件按重复计(多重集)。A/B 拆分线 key_equips 无交集,
    专属装备在手只抬本线证据、姊妹线不动。
    """
    held = Counter(held_equips)
    return PLUGIN_BONUS * sum(min(held.get(name, 0), need)
                              for name, need
                              in Counter(comp.key_equips or []).items())


def line_score_breakdown(comp: Comp, held_chars: frozenset[str],
                         opening_ctx: OpeningCtx) -> LineScore:
    """线分数值分解,纯函数(同输入同值)。证据层逐名一档、跨层不重复计分
    (插件 = 线成员命中 − carry);invest 一名只命中自家注册表无双计;
    boss = Σ三只克制 + 非 boss 强敌(红绿灯/扑满)。
    """
    anchor = carry_anchor(comp)
    carry = carry_set(comp)
    core_hits = (carry & held_chars) - {anchor}
    members = set(comp.members)
    plugin_hits = (members & held_chars) - carry
    invest = sum(env_line_bonus(name, comp)
                 + strategy_line_bonus(name, comp)
                 for name in opening_ctx.held_invest)
    return LineScore(
        carry=(CARRY_ANCHOR if anchor in held_chars else 0)
              + CARRY_CORE * len(core_hits),
        plugin=PLUGIN_BONUS * len(plugin_hits),
        equip=equip_evidence_bonus(comp, opening_ctx.held_equips),
        heat=HEAT_PER_POINT * LINE_HEAT.get(comp.name, 0),
        invest=invest,
        affix=affix_line_score(comp.name, opening_ctx.enemy_affixes),
        boss=boss_line_score(comp.name, opening_ctx.plane_bosses)
             + strong_enemy_score(comp.name, opening_ctx.enemy_affixes,
                                  opening_ctx.held_invest),
    )


def line_score_key(comp: Comp, held_chars: frozenset[str],
                   opening_ctx: OpeningCtx) -> int:
    """线分数(12 号稿 §1.1 单值和;排序消费 = 降序,见 :func:`_line_sort_key`)。"""
    return line_score_breakdown(comp, held_chars, opening_ctx).total


def _line_sort_key(comp: Comp, held_chars: frozenset[str],
                   opening_ctx: OpeningCtx) -> tuple[int, int]:
    """全序排序键(线分数降序 + 注册序终局;候选快照与锁定取首的同一全序)。"""
    return (-line_score_key(comp, held_chars, opening_ctx),
            _COMP_REG_INDEX.get(comp.name, len(COMP_LIBRARY)))


def compute_candidates(held_chars: frozenset[str],
                       opening_ctx: OpeningCtx, *,
                       evidence_gate: bool = False) -> tuple[str, ...]:
    """全 21 线算分取 top3 候选,返回线名元组(分数降序,注册序终局)。
    evidence_gate=True 时只收证据门为正的线,可能返回空元组;
    虚拟评估用法:held_chars 传「在手 ∪ 货架」且不开门 = 虚拟 top3。
    """
    ranked = sorted(COMP_LIBRARY,
                    key=lambda c: _line_sort_key(c, held_chars, opening_ctx))
    if evidence_gate:
        ranked = [c for c in ranked
                  if line_score_breakdown(
                      c, held_chars, opening_ctx).gate_positive]
    return tuple(c.name for c in ranked[:CANDIDATE_TOP_N])


def evaluate_lock(candidates: tuple[str, ...],
                  held_chars: frozenset[str],
                  opening_ctx: OpeningCtx, *,
                  plane2_started: bool,
                  p2_strategy_pick_done: bool) -> str | None:
    """锁定判定:返回应终局阵容锁定名,None = 不锁。触发 =
    plane2_started ∧ p2_strategy_pick_done → 候选首名;候选空 →
    全量重算取首名兜底。只在未锁定态被求值,锁后只读由调用侧守卫承载。
    """
    if not (plane2_started and p2_strategy_pick_done):
        return None
    if candidates:
        return candidates[0]
    return compute_candidates(held_chars, opening_ctx)[0]


def anchor_line_of(gs: GameState, locked_comp: str,
                   demoted_endgame: bool) -> Comp | None:
    """选卡基准线:锁定帧(非降格)= 锁定线;未锁/降格帧 = 证据门版候选首名
    现算;空候选 = None(基准缺失帧方向分/克制减分/顶级保护按 0/False
    保守缺省)。锁线名不可解析时回落候选首名。
    """
    from sr_od.application.currency_war.kernel.cw_comps import get_comp
    if locked_comp and not demoted_endgame:
        locked = get_comp(locked_comp)
        if locked is not None:
            return locked
    cands = compute_candidates(held_chars_of(gs), opening_ctx_of(gs),
                               evidence_gate=True)
    return get_comp(cands[0]) if cands else None

