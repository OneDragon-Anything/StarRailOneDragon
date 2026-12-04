"""投资策略画面策略(mandate_v1)。评分模型 = 统一加法标尺:1 分 := 1 金等价。
总分 = 现金分 + 方向分 + 赠卡分 + 立场分 + 转向轴加分 + 克制减分;
结构分区选卡序 = 阵容冲突护栏出域 → 禁选排除 → 血本位三态 → 组件总分 argmax。
输出::func:`decide` 返回纯值 dataclass(不含动作词表),动作包装留 flow;
设计正本 = skill strategy/29_invest_strategy_screen.md。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_comps import get_comp
from sr_od.application.currency_war.kernel.cw_game_state import GameState
from sr_od.application.currency_war.kernel.cw_invest_channels import (
    strategy_line_bonus,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    INVESTMENT_STRATEGIES,
    STRATEGY_BINDINGS,
    STRATEGY_GRANTS,
    EconomyEffect,
    env_faction_scope,
    get_env,
    get_strategy,
    is_blood_economy,
    is_economy_engine,
    normalize_invest_name,
    resolve_strategy_canonical,
    strategy_faction_scope,
)
from sr_od.application.currency_war.kernel.cw_line_scales import INVEST_DEFINING
from sr_od.application.currency_war.strategies.impl.mandate_v1.gift_value import (
    grant_gift_value,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.line_select import (
    anchor_line_of,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.pick_common import (
    STEERING_PRIORITY_BONUS,
    counter_pick_penalty,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.strategy_economy import (
    strategy_economy_value,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.currency_war_config import (
        CurrencyWarConfig,
    )

#: 定义卡强档阈值:「顶级不刷」= 给 top1 线加分 ≥ 本值的卡不刷新换掉。
#: 实证升档(+750)/定义卡(+500)过阈,概念股/契约档(+300)不入;
#: 基准缺失帧方向分 0 → 不过阈(保守缺省)。
DEFINING_BONUS_MIN: int = INVEST_DEFINING


# ===== 输出契约(纯值 dataclass,不含动作词表)=====

@dataclass(frozen=True)
class InvestStrategyDecision:
    """选卡决策。
    slot = 候选物理槽位 1 基(左→右 1-3,对应 options[slot - 1]),本帧决策期快照;
    reason = 归因串(总分与六组件分解,仅观测);total = 组件总分(分 = 金等价);
    components = 六组件分解(现金,方向,赠卡,立场,转向轴,克制减分),同帧快照,仅观测;
    margin = 竞争域次名遥测,域内不足 2 候选时三键均为 None。
    """
    slot: int
    reason: str
    total: float
    components: tuple[float, float, float, float, float]
    margin: dict | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class StrategyRefreshSuggestion:
    """刷新建议。
    slots = 可刷槽位元组,元素 = 物理槽位 1 基(1-3,对应 options[s - 1]),
    本帧决策期快照,handler 逐槽消费。
    """
    reason: str
    slots: tuple[int, ...]


# ===== 立场分表(每行带理由)=====

@dataclass(frozen=True)
class StanceRow:
    """立场分表行:score = 立场分,reason = 该行登记理由。"""
    score: float
    reason: str


#: 策略卡立场分表,现行无非零行(空表)。只收非零行,未登记卡默认 0;
#: 查表口径 = canonical 名;孤儿键由下方 _validate_stance_registry 校验。
STANCE_SCORE: dict[str, StanceRow] = {}

_STANCE_ZERO = 0.0


def _validate_stance_registry() -> None:
    """立场表孤儿校验:表键必须在注册表(版本改名后漏跟 → import 即炸);
    空表恒真,首行登记起生效。"""
    for _name in STANCE_SCORE:
        if _name not in INVESTMENT_STRATEGIES:
            raise ValueError(f"立场分表孤儿键(注册表无此卡):{_name!r}")


_validate_stance_registry()


# ===== 平分裁决键 =====

#: 品质序 tie-break:棱彩 > 金 > 银(游戏定义;值越大越优)。
_RARITY_TIE_RANK: dict[str, int] = {'银': 0, '金': 1, '棱彩': 2}


def _econ_effect_flag(eff: EconomyEffect | None) -> int:
    """economy 效果有无:非 None 且非全默认才记 1(全默认如孪生素数不算有经济效果)。"""
    return 1 if (eff is not None and eff != EconomyEffect()) else 0


# ===== 单卡组件 =====


def _locked_alignment_n(bindings: tuple[frozenset[str], frozenset[str]] | None,
                        locked_comp: str) -> int:
    """刷新 N 计数 = 绑定元素(阵营 ∪ 角色)命中终局阵容锁定单线的元素数;
    locked_comp 不在 COMP_LIBRARY → 0。
    """
    if bindings is None:
        return 0
    lc = get_comp(locked_comp)
    if lc is None:
        return 0
    bound_facs, bound_chars = bindings
    return (sum(1 for f in bound_facs if f in lc.factions)
            + sum(1 for ch in bound_chars if ch in lc.core_chars))


# ===== 阵容冲突护栏(护栏设计)=====


def _conflict_basis(gs: GameState, locked_comp: str,
                    demoted_endgame: bool) -> frozenset[str]:
    """冲突基准:锁定帧 = 锁线 Comp.factions;未锁定/降格帧 = 已持有投资
    (环境 + 策略)的指向并集。锁线名不可解析 → 空集;基准空 = 护栏不辖,
    选卡行为与无护栏一致。"""
    if locked_comp and not demoted_endgame:
        lc = get_comp(locked_comp)
        return frozenset(lc.factions) if lc is not None else frozenset()
    basis: set[str] = set()
    env_name = gs.active_env.value or ''
    if env_name:
        basis |= env_faction_scope(env_name)
    for name in (gs.active_strategies.value or []):
        basis |= strategy_faction_scope(name)
    return frozenset(basis)


def _components(canonical: str | None, opt: str, gs: GameState,
                locked_comp: str, demoted_endgame: bool,
                evicted: frozenset[str],
                strategy_priority: list[str], anchor,
                core_factions: frozenset[str],
                ) -> tuple[float, float, float, float, float, float, float]:
    """单候选六组件 (现金,方向,赠卡,立场,转向轴,克制减分) + 总分;
    未解析名(垃圾名)→ 全 0。现金分要求解析成功且 > 0,fail-closed 恒 0;
    基准线缺失(anchor=None)→ 方向分 0、克制减分不减。
    """
    if canonical is None:
        return (0.0,) * 7
    cash, resolved = strategy_economy_value(canonical, gs)
    cash_v = cash if (resolved and cash > 0) else 0.0
    direction = float(
        strategy_line_bonus(canonical, anchor) if anchor is not None else 0)
    grant = STRATEGY_GRANTS.get(canonical)
    gift = grant_gift_value(grant, evicted) if grant is not None else 0.0
    stance = STANCE_SCORE[canonical].score if canonical in STANCE_SCORE \
        else _STANCE_ZERO
    steer = STEERING_PRIORITY_BONUS if any(p in opt for p in strategy_priority) \
        else 0.0
    counter = float(counter_pick_penalty(opt, core_factions))
    total = cash_v + direction + gift + stance + steer + counter
    return (cash_v, direction, gift, stance, steer, counter, total)


# ===== 帧评分存档(单次评分循环内随算随记,禁二次评分)=====


@dataclass(frozen=True)
class _Cand:
    """单候选评分存档。
    idx = options 列表下标(0 基,本帧决策期快照);exact = 归一后精确命中注册表
    (LCS 兜底命中不入刷新分类,fail-closed);defining = 给基准线加分 ≥
    DEFINING_BONUS_MIN 的派生顶级位;align_n = 终局阵容锁定帧绑定元素命中数
    (未锁定帧恒 0);off_direction = 护栏出域标记(基准空帧/通用卡恒 False)。
    """
    idx: int
    opt: str
    canonical: str | None
    total: float
    components: tuple[float, float, float, float, float, float]
    forbidden: bool
    blood: bool
    defining: bool
    engine: bool
    exact: bool
    align_n: int
    direction: float
    off_direction: bool


def _score_frame(options: list[str], gs: GameState, locked_comp: str,
                 demoted_endgame: bool, evicted: frozenset[str],
                 strategy_priority: list[str],
                 strategy_forbid: list[str],
                 basis: frozenset[str]) -> list[_Cand]:
    """帧评分一次,选卡/刷新两入口共享。env 名候选跳过解析、0 分垫底;
    LCS 兜底命中即告警(误中会把错卡的现金分赋给形变名)。
    评分帧保留全量候选不前置过滤,出域排除在 :func:`_pick_domain`。"""
    locked_frame = bool(locked_comp) and not demoted_endgame
    # 选卡基准线:锁定帧 = 锁定线,未锁帧 = 候选首名。
    # 顶级保护/方向分/克制减分三处共用同基准,单帧只读一次。
    anchor = anchor_line_of(gs, locked_comp, demoted_endgame)
    # 基准线的档 0 羁绊键集,受克减分判定输入;基准缺失帧 = 空集,减分不触发
    core_factions = frozenset(anchor.core_faction_reqs) \
        if anchor is not None else frozenset()
    cands: list[_Cand] = []
    for i, opt in enumerate(options):
        forbidden = any(p in opt for p in strategy_forbid)
        _norm = normalize_invest_name(opt)
        canonical: str | None = None
        if get_env(opt) is None:
            # env 名防御:防 env 名被 LCS 兜底误解析成策略名;正常帧不可达
            canonical = resolve_strategy_canonical(opt)
            if canonical is not None and _norm not in INVESTMENT_STRATEGIES:
                log.warning(
                    f'[cw!][invest_strategy] LCS 兜底命中(形变名 {opt!r} → '
                    f'{canonical!r});误中会赋错卡全组件分,请核对候选名')
        st = get_strategy(opt) if canonical is not None else None
        exact = st is not None
        eff = st.economy if st is not None else None
        blood = is_blood_economy(eff)
        engine = is_economy_engine(eff) if st is not None else False
        bindings = STRATEGY_BINDINGS.get(canonical) if canonical is not None \
            else None
        align_n = _locked_alignment_n(bindings, locked_comp) \
            if locked_frame else 0
        scope = strategy_faction_scope(canonical) \
            if canonical is not None else frozenset()
        off_direction = bool(basis) and bool(scope) and not (scope & basis)
        cash, direction, gift, stance, steer, counter, total = _components(
            canonical, opt, gs, locked_comp, demoted_endgame, evicted,
            strategy_priority, anchor, core_factions)
        cands.append(_Cand(
            idx=i, opt=opt, canonical=canonical, total=total,
            components=(cash, direction, gift, stance, steer, counter),
            forbidden=forbidden, blood=blood,
            defining=(direction >= DEFINING_BONUS_MIN),
            engine=engine, exact=exact, align_n=align_n,
            direction=direction, off_direction=off_direction))
    return cands


# ===== 平分裁决 =====


def _tie_key(c: _Cand) -> tuple[float, int, int, int]:
    """平分裁决键:总分 → 无 canonical 殿后 → 品质序 → economy 有无。
    无 canonical 恒排后,防并列 0 分帧垃圾名凭槽序压过真卡;
    键同分时槽序先者胜(max 首达语义,不入键)。"""
    if c.canonical is None:
        return (c.total, 0, 0, 0)
    st = INVESTMENT_STRATEGIES[c.canonical]
    return (c.total, 1,
            _RARITY_TIE_RANK.get(st.rarity, 0),
            _econ_effect_flag(st.economy))


def _argmax_tiebreak(cands: list[_Cand]) -> _Cand:
    """组件总分 argmax + 平分裁决键(键同分取槽序先者——max 首达语义)。"""
    return max(cands, key=_tie_key)


# ===== 结构分区 =====


def _pick_domain(cands: list[_Cand]) -> tuple[list[_Cand], str]:
    """结构分区,返回 (竞争域,归因标签串);落地序 = 阵容冲突护栏出域 → 禁选排除
    → 血本位三态。出域/禁选把候选滤空时回退滤前全集 argmax(标签
    off-direction fallback / all-excluded-fallback),不制造空选;常规帧标签空串。
    """
    tags: list[str] = []
    off = [c for c in cands if c.off_direction]
    if off:
        if len(off) == len(cands):
            tags.append('off-direction fallback')
        else:
            cands = [c for c in cands if not c.off_direction]
            tags.append('off-direction')
    live = [c for c in cands if not c.forbidden]
    if not live:
        tags.append('all-excluded-fallback')
        return cands, ' '.join(tags)
    nonblood = [c for c in live if not c.blood]
    # 仅非禁血卡可选(非血域空)→ 血卡间竞争(L2;血克制卡减分照计,近死区)
    domain = nonblood or [c for c in live if c.blood]
    if all(c.blood for c in domain):
        tags.append('blood-forced')
    return domain, ' '.join(tags)


# ===== 决策入口 =====


def _breakdown(c: _Cand) -> str:
    """归因串:总分 + 六组件分解(仅观测,进 reason;形态 = 测试仓
    行为测试 test_invest_strategy.py 锚定的 ``pick total=...`` 前缀)。"""
    _cash, _dir, _gift, _stance, _steer, _counter = c.components
    return (f'pick total={c.total:.0f}'
            f' cash={_cash:.0f} dir={_dir:.0f} gift={_gift:.0f}'
            f' stance={_stance:.0f} steer={_steer:.0f}'
            f' counter={_counter:.0f}')


def _pick_decision(cands: list[_Cand]) -> InvestStrategyDecision:
    """评分帧 → 选卡决策(结构分区 + 组件总分 argmax,平分裁决键取先);
    空候选帧不进本函数,由入口防御。margin = 域内除胜者外按同一
    :func:`_tie_key` 的次名(不足 2 候选 → 三键 None)。"""
    domain, tag = _pick_domain(cands)
    winner = _argmax_tiebreak(domain)
    # 分区标签前缀进 reason(仅观测归因);常规帧无前缀
    reason = f'{tag} {_breakdown(winner)}' if tag else _breakdown(winner)
    runner = max((c for c in domain if c is not winner), key=_tie_key,
                 default=None)
    if runner is None:
        margin: dict = {'runner_up': None, 'runner_up_total': None,
                        'margin': None}
    else:
        margin = {'runner_up': runner.opt, 'runner_up_total': runner.total,
                  'margin': winner.total - runner.total}
    return InvestStrategyDecision(
        slot=winner.idx + 1, reason=reason, total=winner.total,
        components=winner.components, margin=margin)


def decide_pick(options: list[str], gs: GameState, locked_comp: str,
                demoted_endgame: bool, evicted: frozenset[str] | set[str],
                config: CurrencyWarConfig) -> InvestStrategyDecision:
    """纯选卡决策(无刷新判据;与 :func:`decide` 同一评分基线,永不建议刷)。
    独立成口原因:flow 同帧去重 memo 命中后的落选卡走本口,避免重调 decide
    仍返刷新建议;冲突基准在本入口算好传入评分帧。"""
    strategy_priority = list(getattr(config, 'strategy_priority', []) or [])
    strategy_forbid = list(getattr(config, 'strategy_forbid', []) or [])
    if not options:
        # 空候选帧:退化返回 slot=1 并标注,不抛错——op 层已拦空候选,此支仅防御
        return InvestStrategyDecision(
            slot=1, reason='empty-frame: 无候选退化', total=0.0,
            components=(0.0,) * 6)
    basis = _conflict_basis(gs, locked_comp, demoted_endgame)
    cands = _score_frame(options, gs, locked_comp, demoted_endgame,
                         frozenset(evicted), strategy_priority, strategy_forbid,
                         basis)
    return _pick_decision(cands)


def decide(options: list[str], gs: GameState, locked_comp: str,
           demoted_endgame: bool, evicted: frozenset[str] | set[str],
           config: CurrencyWarConfig,
           ) -> InvestStrategyDecision | StrategyRefreshSuggestion:
    """投资策略 3 选 1 决策,返回选卡决策或刷新建议(纯值,动作包装留 flow)。
    options = 屏上候选名列表(状态容器序)。刷新判据:帧级门失败(含未锁定帧)
    整帧不刷,门过则按槽级动作集建议;详见 :func:`_refresh_slots`。
    """
    strategy_priority = list(getattr(config, 'strategy_priority', []) or [])
    strategy_forbid = list(getattr(config, 'strategy_forbid', []) or [])
    if not options:
        return InvestStrategyDecision(
            slot=1, reason='empty-frame: 无候选退化', total=0.0,
            components=(0.0,) * 6)
    basis = _conflict_basis(gs, locked_comp, demoted_endgame)
    cands = _score_frame(options, gs, locked_comp, demoted_endgame,
                         frozenset(evicted), strategy_priority, strategy_forbid,
                         basis)
    locked_frame = bool(locked_comp) and not demoted_endgame

    slots = _refresh_slots(cands, locked_frame)
    if slots:
        return StrategyRefreshSuggestion(
            reason=f'refresh: 帧级门过,可刷槽 {len(slots)}/3', slots=slots)
    return _pick_decision(cands)


def _refresh_slots(cands: list[_Cand],
                   locked_frame: bool) -> tuple[int, ...]:
    """刷新判据,返回可刷槽位元组;空元组 = 不建议刷(帧级门失败或动作集空)。
    分类字段只在帧级门(恰 3 ∧ 全精确)通过后才可消费——先判门后取分类,
    精确 miss 槽的分类值视为不可用,改此顺序会静默击穿。"""
    if len(cands) != 3 or not all(c.exact for c in cands):
        return ()
    # 帧级门③:帧内无帧级顶级卡才刷;被禁/出域卡不入顶级判定
    # (它们永不被选,不构成达档、不阻断触发)
    _top_frame = any((not c.forbidden) and (not c.off_direction)
                     and (c.defining or c.engine)
                     for c in cands)
    if _top_frame:
        return ()
    # 帧级门④:仅终局阵容锁定帧生效,绑定元素命中数 max_N=1 → 整帧不刷
    # (0 或 ≥2 继续);被禁/出域卡不计入 max_N。未锁定帧无 N 语义,不评此门
    if locked_frame:
        max_n = max((c.align_n for c in cands
                     if not c.forbidden and not c.off_direction), default=0)
        if max_n == 1:
            return ()
    # 槽级动作集:非槽级顶级可刷;被禁/出域槽恒入——它们永不被选,
    # 刷新是唯一换掉它们的途径。槽级顶级 = 帧级顶级 ∨ 对齐保护
    # (终局阵容锁定帧 = 非血 ∧ N≥2;未锁定帧恒 False)
    action = [c.idx + 1 for c in cands
              if c.forbidden or c.off_direction
              or not (c.defining or c.engine
                      or (not c.blood and _alignment_guard(c, locked_frame)))]
    # 唯一 L1 槽守卫:L1 = 非血∧非禁∧非出域;恰一个时该槽不可刷——
    # 刷掉它且新卡为血/禁会被三态序强制血选,确定损失分支
    l1 = [c.idx + 1 for c in cands
          if not c.blood and not c.forbidden and not c.off_direction]
    if len(l1) == 1 and l1[0] in action:
        action.remove(l1[0])
    return tuple(action)


def _alignment_guard(c: _Cand, locked_frame: bool) -> bool:
    """槽级对齐保护位(终局阵容锁定帧 N≥2;非血条件由调用方合取)。
    未锁定帧恒 False(保守向不保护)。"""
    if locked_frame:
        return c.align_n >= 2
    return False
