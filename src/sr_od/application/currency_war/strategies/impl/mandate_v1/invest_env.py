"""投资环境画面策略(mandate_v1)。评分 = 统一加法标尺,单位分,1 分 := 1 金等价(XP 折算经 env_economy.XP_GOLD_RATE)。
总分 = 现金分 + 方向分(恒 0,方向差异由赠卡/立场分承载)+ 赠卡分 + 立场分 + 转向轴加分;现金分仅在 resolved ∧ > 0 时计入。
转向轴 = 用户点名 priority 加分(软偏好)+ forbid 排除出候选;阵容冲突出域槽并入同一排除通道,全排除退化帧在全体候选中取最不负分者(reason 标 all-excluded-fallback)。
建议刷 = 存在排除槽 ∨ 帧最好总分 < REFRESH_THRESHOLD,且 gs.env_refresh_left ≥ 1。
decide 返回纯值 dataclass(动作包装留 flow);decide_pick = 同一评分基线的纯选卡口,供 flow 同帧去重 memo 命中后的落选卡重调(此时再调 decide 仍返建议,落选卡须走本口)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_comps import get_comp
from sr_od.application.currency_war.kernel.cw_game_state import GameState
from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_ECONOMY,
    ENV_GIFTS,
    INVESTMENT_ENVS,
    env_faction_scope,
    get_env,
    strategy_faction_scope,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.env_economy import (
    env_economy_value,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.gift_value import (
    GIFT_TIER_SCORE,
    named_gift_value,
    random_faction_gift_value,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.line_select import (
    anchor_line_of,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.pick_common import (
    STEERING_PRIORITY_BONUS,
    counter_pick_penalty,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.currency_war_config import (
        CurrencyWarConfig,
    )


# ===== 输出契约 =====

@dataclass(frozen=True)
class InvestEnvDecision:
    """选卡决策。
    slot = 候选物理槽位 1 基(左→右 1-3,对应 options[slot - 1];候选序 = 调用方传入序,本帧决策期快照);reason = 归因串(总分与组件分解,仅观测)。
    margin = 次名分量遥测,仅观测、决策面不消费:键 {runner_up, runner_up_total, margin},值取自评分帧 scores(含转向轴,禁用 option_total);
    竞争域仅 1 候选 → 三键 null,空候选帧为 None;遥测键语义正本 = skill strategy/strategy-telemetry.md 的 pick_margin 行。
    """
    slot: int
    reason: str
    margin: dict | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class RefreshSuggestion:
    """刷新建议;是否真刷由 handler 的现读闸与剩余次数对照闸终裁,动作包装留 flow。"""
    reason: str


# ===== 转向轴与自拆台 =====

# 转向轴常数与自拆台/克制判据的单一定义在 mandate_v1/pick_common.py,下方名字是其 re-export。


# ===== 立场分表(每行 = 定值分 + 理由)=====

@dataclass(frozen=True)
class StanceRow:
    """立场分表行:score = 立场分(与其它组件同一标尺,分差有含义);reason = 该行取值的裁定理由。"""
    score: float
    reason: str


# : 环境立场分表。登记「无机械成分」环境(无阵营 ∧ 不在 ENV_GIFTS ∧ 不在 ENV_ECONOMY,价值纯立场)
# : + 少数零值机械环境。机械环境留立场行合法(校验只单向强制:无机械成分必须在表)——勿按「机械成员不入表」
# : 误删起决定作用的行(如火药味/特权阶级 10.0)。表外环境立场恒 0;缺行由 _validate_stance_coverage import 时炸出。
STANCE_SCORE: dict[str, StanceRow] = {
    # —— 时代族 6 条:品质重排只是换随机方式,整体期望不变,记 0 ——
    '彩虹时代': StanceRow(0.0, '品质重排只是换随机方式,整体期望不变(用户裁定 2026-09-23)'),
    '黄金时代': StanceRow(0.0, '品质重排只是换随机方式,整体期望不变(用户裁定 2026-09-23)'),
    '白银时代': StanceRow(0.0, '品质重排只是换随机方式,整体期望不变;「难度不加」安全向小增益一并归零(用户裁定 2026-09-23)'),
    '头彩': StanceRow(0.0, '品质重排只是换随机方式,整体期望不变(用户裁定 2026-09-23)'),
    '尾彩': StanceRow(0.0, '品质重排只是换随机方式,整体期望不变(用户裁定 2026-09-23)'),
    '银·金·彩': StanceRow(0.0, '槽位品质承诺+刷新资源的策略侧价值未建模,保持 0 分(零分基调用户裁定 2026-09-23;槽位映射 2026-10-19 卡面即真值已定案,重评归策略调优批)'),
    # —— C 类经济:现金通道暂零分,补参后自动进现金分 ——
    '经济过热': StanceRow(0.0, 'C 类通道零有效估计,现金分 fail-closed=0;补参后自动进现金分'),
    '经济严重过热': StanceRow(0.0, 'C 类通道零有效估计,现金分 fail-closed=0;补参后自动进现金分'),
    # —— 待建模已登记(ENV_ECONOMY_PENDING_MODELING 维持;建模落地自动进现金分)——
    '轮岗': StanceRow(0.0, '待建模已登记维持(金等价参数化缺失);建模落地自动进现金分'),
    # —— 定案按 0(非待建模;登记语义见 ENV_ECONOMY_PENDING_MODELING 条目文案)——
    '人才下沉': StanceRow(0.0, '估值按 0(2026-10-16 用户裁定);2★ 直出 sim 分支已建'
                          '(kernel 注册表占位 0.2,禁入估值)'),
    # —— 强度类立场:强度效果禁建模,只记立场分(值经用户过目后生效)——
    '进化算法': StanceRow(40.0, '每节点叠 4% 强度+2% 减伤,成长型;宪法一禁强度建模,纯立场。量级参照:20 节点累积接近一条 A 线方向分的量级'),
    # —— 数量/结构通道(策略域不折金,立场承载)——
    '联席决策': StanceRow(25.0, '2-6 额外一次投资策略三选一(数量通道,策略域不折金)'),
    '劳务派遣合同': StanceRow(15.0, '卡面效果 = 随机星徽 + 每首领节点发对应羁绊随机角色(流程侧已建模);资产价值不入估值分,折算登记暂存金额'),
    '人身意外险': StanceRow(15.0, '首领节点前加补给阶段(生存向,发展优先姿态下中性偏正)'),
    '英雄登场': StanceRow(15.0, '白得 2 星 5 费但 19 节点后才可上场(延迟兑现折扣)'),
    '命运礼物': StanceRow(15.0, '惊喜盒 12 节点倒计时,内容随机'),
    '过剩经费': StanceRow(10.0, '补给阶段角色带两件装备'),
    '火药味': StanceRow(10.0, '开局 2 个简易武装箱(装备域价值未建模)'),
    # —— 小规则增益族:效果各异但量级同档;逐条重拍留实机判读后 ——
    '深井角斗场': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    '特权阶级': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    '红钻贵族': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    '蓝钻贵族': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    '人才引进': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    '战争边疆': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    '战力飙升': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后(宪法一:强度立场,用户过目后生效)'),
    '战力提升': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后(宪法一:强度立场,用户过目后生效)'),
    '人才储备': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    '粗星佩佩': StanceRow(0.0, '用户裁定 2026-10-15:效果无法估计,拍 0(掉落分支零建模后无独立可估计价值)'),
    '三星佩佩': StanceRow(0.0, '用户裁定 2026-10-15:召唤填充位,无阵营/流派,星徽佩戴分支不建模'),
    '敌后破坏': StanceRow(10.0, '小规则增益量级;逐条重拍留实机判读后'),
    # —— V4.7 换季新增环境:效果未建模,显式记 0(等价表外);给非 0 分属建模期判断 ——
    '光环采购': StanceRow(0.0, 'V4.7 新增主角光环域环境,效果面未建模挂账,维持表外恒 0 等价的显式 0'),
    '提前登场': StanceRow(0.0, 'V4.7 新增主角光环域环境,效果面未建模挂账,维持表外恒 0 等价的显式 0'),
    '刷刷刷': StanceRow(0.0, 'V4.7 新增环境(免费刷新发放),效果面未建模挂账,维持表外恒 0 等价的显式 0'),
    '青梅牛马': StanceRow(0.0, 'V4.7 新增环境(投影仪系道具发放),效果面未建模挂账,维持表外恒 0 等价的显式 0'),
}

_STANCE_ZERO = StanceRow(0.0, '表外环境立场恒 0')


# ===== 构建期校验(import 即炸)=====

def _validate_stance_coverage() -> None:
    """立场表覆盖校验(import 时执行):无机械成分环境(无阵营 ∧ 不在 ENV_GIFTS ∧ 不在 ENV_ECONOMY,立场表是其唯一分值载体)缺行,或表键是注册表没有的环境 → 直接抛错。"""
    for _name, _env in INVESTMENT_ENVS.items():
        _mechanical = bool(_env.faction) or _name in ENV_GIFTS \
            or _name in ENV_ECONOMY
        if not _mechanical and _name not in STANCE_SCORE:
            raise ValueError(
                f"立场分表缺行(无机械成分环境必须有立场行):{_name!r}")
    for _name in STANCE_SCORE:
        if _name not in INVESTMENT_ENVS:
            raise ValueError(f"立场分表孤儿键(注册表无此环境):{_name!r}")


def _validate_coefficient_tables() -> None:
    """赠卡档分表键完备校验:须覆盖档位机器全部三档,缺键 = 对应卡静默零分 → import 时抛错。"""
    _gift_tiers = {'core', 'shared', 'off'}
    _missing_gift = _gift_tiers - set(GIFT_TIER_SCORE)
    if _missing_gift:
        raise ValueError(
            f"赠卡档分缺键(gift_hit_tier 档域未登记):{sorted(_missing_gift)}")


_validate_stance_coverage()
_validate_coefficient_tables()


# ===== 总分组件 =====

def _components(name: str, gs: GameState, locked_comp: str,
                demoted_endgame: bool,
                evicted: frozenset[str]) -> tuple[float, float, float, float]:
    """单环境四组件 (现金, 方向, 赠卡, 立场);未注册名 → 全 0(OCR 形变)。
    现金分仅在 resolved ∧ > 0 时计入;方向分恒 0(方向差异由赠卡/立场分承载);概念股额外加随机阵营赠卡分(「找牌概率提高」「初始简易装备」不计,结果刻意偏低)。
    立场分查 STANCE_SCORE,表外缺省 0。
    """
    cash, resolved = env_economy_value(name, gs)
    cash_v = cash if (resolved and cash > 0) else 0.0
    env = get_env(name)
    faction = env.faction if env is not None else ''
    _dir = 0.0
    gift = named_gift_value(name, evicted)
    if env is not None and env.category == '概念股' and faction:
        gift += random_faction_gift_value(faction, evicted)
    stance = STANCE_SCORE.get(name, _STANCE_ZERO).score
    return cash_v, _dir, gift, stance


def option_total(name: str, gs: GameState,
                 locked_comp: str = '', demoted_endgame: bool = False,
                 evicted: frozenset[str] | set[str] = frozenset()) -> float:
    """单环境总分 = 现金 + 方向 + 赠卡 + 立场,不含转向轴。
    转向轴(用户本局配置)不进本函数:刷新阈值(全表均值)与运行时评分共用同一无轴基线,保证阈值与得分同口径。
    """
    _cash, _dir, _gift, _stance = _components(
        name, gs, locked_comp, demoted_endgame, frozenset(evicted))
    return _cash + _dir + _gift + _stance


# : 刷新阈值 = 全部环境总分的均值,import 时由注册表+系数+立场表派生(表改则自动随动)。
# : 取均值的依据:重掷免费,重掷后帧最好期望 ≥ 单抽期望 = 全表均值,取均值保守不高估重掷收益;
# : 不用低分位——立场 0 分条目多,分位阈值会沉到 0 附近令判据失效。派生用裸 GameState 桩(node 未写 = 开局帧)。
def _derive_refresh_threshold() -> float:
    """全注册表无轴总分的均值(构建期一次)。"""
    _gs = GameState(schema_version=1)
    return sum(option_total(_n, _gs) for _n in INVESTMENT_ENVS) / len(INVESTMENT_ENVS)


REFRESH_THRESHOLD: float = _derive_refresh_threshold()


# ===== 决策入口 =====

def _conflict_basis(gs: GameState, locked_comp: str,
                    demoted_endgame: bool) -> frozenset[str]:
    """冲突基准(阵容冲突护栏用;与策略侧 invest_strategy._conflict_basis 同款语义,两屏平行实现、互不 import)。
    锁定帧(locked_comp 非空 ∧ 非降格)= 锁线阵容 factions(终局方向已定,历史误持不入基);未锁定/降格帧 = 已持有投资的指向并集(环境+策略,持有只增不减)。
    锁线名不可解析(OCR 漂移/非阵容名)→ 空集;基准空 = 护栏不辖,行为与无护栏一致。指向集查询经 kernel 归一口径(normalize_invest_name),持有名 OCR 形变不静默漏拦。
    """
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


def _score_frame(options: list[str], gs: GameState, locked_comp: str,
                 demoted_endgame: bool, evicted: frozenset[str],
                 env_priority: list[str],
                 env_forbid: list[str],
                 basis: frozenset[str]) -> tuple[list[float], list[float],
                                                 list[tuple[float, ...]],
                                                 list[bool]]:
    """帧评分一次,选卡/刷新两入口共享(勿二次评分)。返回 (总分含转向轴, 转向加分, 五组件, 排除标记)。
    basis = 冲突基准,由调用方入口算好传入;出域槽(候选有指向 ∧ 与基准零交)与禁选并进同一排除标记通道。
    克制减分为组件分量:环境名不含词缀注册名族,该分量现行恒 0(机制与策略屏同源,基准线 = line_select.anchor_line_of)。"""
    anchor = anchor_line_of(gs, locked_comp, demoted_endgame)
    # 选卡基准线的档 0 羁绊键集,作克制减分输入;无基准线时空集 → 减分不触发(保守缺省)
    core_factions = frozenset(anchor.core_faction_reqs) \
        if anchor is not None else frozenset()
    scores: list[float] = []
    steers: list[float] = []
    components: list[tuple[float, ...]] = []
    excluded: list[bool] = []
    for _opt in options:
        _cash, _dir, _gift, _stance = _components(
            _opt, gs, locked_comp, demoted_endgame, evicted)
        _steer = STEERING_PRIORITY_BONUS if any(
            _p in _opt for _p in env_priority) else 0.0
        _counter = float(counter_pick_penalty(_opt, core_factions))
        # 出域标记:基准非空 ∧ 候选有阵营指向 ∧ 与基准零交;通用环境与基准空帧不标记
        _scope = env_faction_scope(_opt)
        _off = bool(basis) and bool(_scope) and not (_scope & basis)
        _excluded = any(_p in _opt for _p in env_forbid) or _off
        scores.append(_cash + _dir + _gift + _stance + _steer + _counter)
        steers.append(_steer)
        components.append((_cash, _dir, _gift, _stance, _counter))
        excluded.append(_excluded)
    return scores, steers, components, excluded


def _runner_up_margin(options: list[str], scores: list[float],
                      best_idx: int, excluded: list[bool]) -> dict:
    """次名分量收集,纯观测、不参与决策。excluded 参数 = 竞争域(传实际排除表;全排除退化帧由调用方传空表 = 全体域,与 argmax 域选择同逻辑)。
    次名 = 域内除胜者外首个最高分(平分取先);域内不足 2 候选 → 三键 null。"""
    runner = -1
    for i in range(len(scores)):
        if i == best_idx or (i < len(excluded) and excluded[i]):
            continue
        if runner < 0 or scores[i] > scores[runner]:
            runner = i
    if runner < 0:
        return {'runner_up': None, 'runner_up_total': None, 'margin': None}
    return {'runner_up': options[runner], 'runner_up_total': scores[runner],
            'margin': scores[best_idx] - scores[runner]}


def _pick_decision(options: list[str], scores: list[float],
                   steers: list[float],
                   components: list[tuple[float, ...]],
                   excluded: list[bool]) -> InvestEnvDecision:
    """评分帧 → 选卡决策:argmax 取最高、平分取先;全排除退化帧对全体候选(含被禁)取最不负分者,reason 标 all-excluded-fallback。
    margin = 竞争域次名(退化帧按全体域取)。"""
    best_idx = _argmax_first(scores, excluded)
    if best_idx < 0:
        best_idx = _argmax_first(scores, [])
        return InvestEnvDecision(
            slot=best_idx + 1,
            reason='all-excluded-fallback '
                   + _breakdown(best_idx, scores, steers, components),
            margin=_runner_up_margin(options, scores, best_idx, []))
    return InvestEnvDecision(
        slot=best_idx + 1, reason=_breakdown(best_idx, scores, steers, components),
        margin=_runner_up_margin(options, scores, best_idx, excluded))


def decide_pick(options: list[str], gs: GameState, locked_comp: str,
                demoted_endgame: bool, evicted: frozenset[str] | set[str],
                config: CurrencyWarConfig) -> InvestEnvDecision:
    """纯选卡决策,无刷新判据,与 decide 同一评分基线。
    独立成口的原因:flow 同帧去重 memo 命中后重调时,再调 decide 仍会返回刷新建议——落选卡必须走本口才能拿到选卡结果(同基线保证零漂移)。
    冲突基准在此入口算好传入,出域槽排除与 decide 同基线。"""
    env_priority = list(getattr(config, 'env_priority', []) or [])
    env_forbid = list(getattr(config, 'env_forbid', []) or [])
    if not options:
        # 空候选帧(观察层失约形态;退化首槽 slot=1,不引入新语义)
        return InvestEnvDecision(slot=1, reason='empty-frame: 无候选退化')
    basis = _conflict_basis(gs, locked_comp, demoted_endgame)
    scores, steers, components, excluded = _score_frame(
        options, gs, locked_comp, demoted_endgame, frozenset(evicted),
        env_priority, env_forbid, basis)
    return _pick_decision(options, scores, steers, components, excluded)


def decide(options: list[str], gs: GameState, locked_comp: str,
           demoted_endgame: bool, evicted: frozenset[str] | set[str],
           config: CurrencyWarConfig) -> InvestEnvDecision | RefreshSuggestion:
    """投资环境 3 选 1 决策,返回纯值(动作包装留 flow)。options = 屏上候选名列表(状态容器序);locked_comp/demoted_endgame/evicted 为意向状态,由 flow 解析后直传。
    禁选(env_forbid 子串匹配)与阵容冲突出域槽均排除出候选;克制减分为组件分量(见 _score_frame)。
    建议刷 = 存在排除槽 ∨ 帧最好总分 < REFRESH_THRESHOLD,且 gs.env_refresh_left ≥ 1 → RefreshSuggestion;否则 → InvestEnvDecision(全排除退化帧走 all-excluded 回退)。
    """
    env_priority = list(getattr(config, 'env_priority', []) or [])
    env_forbid = list(getattr(config, 'env_forbid', []) or [])
    if not options:
        # 空候选帧(观察层失约形态;退化首槽 slot=1,不引入新语义)
        return InvestEnvDecision(slot=1, reason='empty-frame: 无候选退化')
    basis = _conflict_basis(gs, locked_comp, demoted_endgame)
    scores, steers, components, excluded = _score_frame(
        options, gs, locked_comp, demoted_endgame, frozenset(evicted),
        env_priority, env_forbid, basis)
    # forbidden_slot = 存在被排除槽(禁选 ∨ 阵容出域并入 excluded);出域占槽也应刷掉换本线方向机会
    forbidden_slot = any(excluded)
    if forbidden_slot or max(scores) < REFRESH_THRESHOLD:
        # 次数闸 = gs.env_refresh_left ≥ 1;读数 None = 剩余次数未观察到,无法确证 ≥ 1 → 不建议刷(漏建议优于虚发动作)
        refresh_left = gs.env_refresh_left.value
        if refresh_left is not None and refresh_left >= 1:
            if forbidden_slot:
                return RefreshSuggestion(reason='refresh: 禁选槽存在')
            return RefreshSuggestion(
                reason=f'refresh: 帧最好总分 {max(scores):.0f}'
                       f' < 阈值 {REFRESH_THRESHOLD:.1f}')
    return _pick_decision(options, scores, steers, components, excluded)


def _argmax_first(scores: list[float],
                  excluded: list[bool]) -> int:
    """argmax 取最高,平分取先;excluded 槽不入竞争。
    全部被排除 → 返回 -1(调用方决定退化路径)。
    """
    best = -1
    for i, s in enumerate(scores):
        if i < len(excluded) and excluded[i]:
            continue
        if best < 0 or s > scores[best]:
            best = i
    return best


def _breakdown(idx: int, scores: list[float], steers: list[float],
               components: list[tuple[float, ...]]) -> str:
    """归因串:总分 + 五组件分解 + 转向轴,仅观测、进 reason;克制分量现行恒 0,保留字段与策略屏同形。"""
    _cash, _dir, _gift, _stance, _counter = components[idx]
    return (f'pick total={scores[idx]:.0f}'
            f' cash={_cash:.0f} dir={_dir:.0f} gift={_gift:.0f}'
            f' stance={_stance:.0f} steer={steers[idx]:.0f}'
            f' counter={_counter:.0f}')
