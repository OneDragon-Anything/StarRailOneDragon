"""货币战争 投资环境经济通道折算:把投资环境的整局经济通道折成金等价期望 (expected_gold, resolved)。
resolved=False = fail-closed(未入模/估算参数缺失/CI 方向不闭合/剩余期望为 0),恒返 (0.0, False),消费端按无经济通道处理(resolved 且 expected_gold > 0 才计现金分)。
估值是剩余口径:从 gs 当前位面/轮次起算到局终——开局选卡 = 全局期望,局内重发环境 = 剩余期望。
当前位面到达权恒 1.0;严格未来位面权 = 估算注册表 P(位面可达),取无条件到达率 = 条件值下界,低估不高估。
通道分型:A 类精确(游戏定义值直算)/B 类定值(_GOLD_AFTER_REFRESHES_FIXED 无条件计)/C 类估算(每奖励节点期望增益进估算注册表)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_POOL_REWRITE,
    get_env,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState

XP_GOLD_RATE: float = 1.0

# ===== 估算参数键约定(数据批生成自 skills/sr-od-dev-currency-war/scripts/env_economy_estimates.py)=====
_PLANE_ARRIVAL_KEY = 'plane_arrival_p{}'
# C 类扑满化增益 = reward_node_bonus_{变体}(原 invest-env 迭代需估参数③)。
_REWARD_BONUS_KEY = 'reward_node_bonus_{}'


# C 类环境名 → 增益参数变体名。新 C 类环境先落映射再落参,
# 漏映射会被 _validate_estimates_governance 拦下:否则查参恒 miss,通道静默无值。
_REWARD_BONUS_VARIANTS: dict[str, str] = {
    '经济过热': 'normal',
    '经济严重过热': 'super',
}

# 奖励节点槽位结构先验,取对局档案众数;(位面, 轮次) 1 基。
# P3 无样本不计入,剩余期望因此保守低估。
_REWARD_SLOTS: tuple[tuple[int, int], ...] = ((1, 1), (1, 2), (1, 8), (2, 6))

# 取卡序 k(1 基)→ 取卡所在位面:k1 开局、k2 P1 中段(1-3 节点后)、k3 P2 前段。
# 表长 = 基线取卡基数 3:效果原文按「第一个/第三个投资策略」点名;策略大师等额外取卡属策略域价值,不计入经济折算。
# 取卡是绑定节点进入的 overlay 事件,不在节点行圆槽内——取卡结构只认本表,勿从节点行注册表直读。
_STRATEGY_PICK_PLANES: tuple[int, ...] = (1, 1, 2)

# ===== gold_after_refreshes 定值注册 =====
# 键 = 环境规范名,值 = 无条件计的金等价价值,不读局内刷新计数。
# 二手市场 30(阈值 20 次总刷新,返金 30);长线利好 50(阈值 30 次付费刷新,≈ 返金 20 + 过阈值节省)。
_GOLD_AFTER_REFRESHES_FIXED: dict[str, float] = {
    '二手市场': 30.0,
    '长线利好': 50.0,
}


@dataclass(frozen=True)
class EconomyEstimate:
    """估算参数四元组:值、置信区间、数据来源、统计截止。
    ci 两端点参与 fail-closed 方向检验:任一端点重算 expected_gold ≤ 0 → resolved=False。
    重采 = 重跑 skills/sr-od-dev-currency-war/scripts/env_economy_estimates.py 后手工更新本表,值只落代码不自动回写。
    """
    value: float
    ci: tuple[float, float]
    source: str
    cutoff: str


# : 估算注册表:缺位 = 相关通道 fail-closed,补数据登记后自动恢复。
# : reward_node_bonus_normal/super 未登记:遥测无扑满战利品独立字段,增益混入奖励轮净支出不可分离。
ENV_ECONOMY_ESTIMATES: dict[str, EconomyEstimate] = {
    # —— 位面到达率(原 invest-env 迭代需估参数①;完成局命中 110/114 与 10/114)——
    'plane_arrival_p2': EconomyEstimate(
        value=0.9649, ci=(0.9132, 0.9863),
        source='对局档案遥测 146 局(完成局 114)endgame.plane_reached;'
               ' skills/sr-od-dev-currency-war/scripts/env_economy_estimates.py,Wilson 95%',
        cutoff='2026-09-12'),
    'plane_arrival_p3': EconomyEstimate(
        value=0.0877, ci=(0.0483, 0.1540),
        source='对局档案遥测 146 局(完成局 114)endgame.plane_reached;'
               ' skills/sr-od-dev-currency-war/scripts/env_economy_estimates.py,Wilson 95%',
        cutoff='2026-09-12'),
}

# 「待建模」登记表(区别于漏登记):有经济语义、暂无参数化模型的环境。
# 已登记 = 消费端恒 (0.0, False);不入 ENV_ECONOMY(双登记由 _validate_estimates_governance 拒绝),补出模型后迁 ENV_ECONOMY 落参。
# 表内两类条目:待建模与已定案按 0,以条目文案为准。
ENV_ECONOMY_PENDING_MODELING: dict[str, str] = {
    # 刷新概率结构翻倍:概率面已在 cw_shop_odds 已登记,金等价参数化缺失
    '轮岗': '刷新概率结构翻倍(概率面 cw_shop_odds 已登记);金等价参数化缺失',
    '人才下沉': '估值按 0 处理(2026-10-16 用户裁定:2★ 直出收益不计入现金分;'
                'sim 占位概率 ENV_SHOP_TWO_STAR_DEAL_PROB 禁入估值)——系定案,非待建模',
}

# 待验证假设登记:实采定案前按已登记假设建模,证伪后按各条处置修改。
ENV_ECONOMY_PENDING_VERIFICATION: dict[str, str] = {
    # 增发货币按「晶矿自动开启」建模(未实采;「打开20个晶矿后」的战技点契约提示开矿是玩家动作)。
    # 若证伪:bot 能开矿前 gold_per_plane_start 通道应 fail-closed。
    '增发货币晶矿自动开启':
        'gold_per_plane_start 按晶矿自动开启建模(未实采);'
        '证非自动 → bot 具备开矿动作前该通道 fail-closed',
}


def _current_plane_round(gs: GameState) -> tuple[int, int]:
    """当前 (位面, 轮次)。
    开局环境 3 选 1 消费帧的 gs 由 cw_screen_invest_env 直构、node 未写,此时按局首 (1, 1) 评估——剩余口径在局首退化为全局期望。
    """
    node = gs.node.value
    if node is None:
        return (1, 1)
    return (int(node.plane), int(node.round_num))


def _arrival_weight(plane: int, cur_plane: int) -> tuple[float, float, float] | None:
    """位面从当前帧起的可达权 ``(点值, CI低, CI高)``;缺参 → None(fail-closed)。

    当前位面已确定到达(权恒 1,零参数);既往位面权 0;严格未来位面 =
    估算注册表 P(位面可达),CI 端点夹 [0,1] 后供方向检验。
    """
    if plane < cur_plane:
        return (0.0, 0.0, 0.0)
    if plane == cur_plane:
        return (1.0, 1.0, 1.0)
    est = ENV_ECONOMY_ESTIMATES.get(_PLANE_ARRIVAL_KEY.format(plane))
    if est is None:
        return None

    def _clamp(v: float) -> float:
        return min(1.0, max(0.0, float(v)))

    return (_clamp(est.value), _clamp(est.ci[0]), _clamp(est.ci[1]))


def _remaining_reward_nodes(cur_plane: int, cur_round: int) -> float | None:
    """当前帧起的剩余期望奖励节点数(C 类通道视界因子);到达缺参 → None。

    槽位结构 = _REWARD_SLOTS 众数先验:未来位面槽按位面到达权折算,当前
    位面只数轮次 ≥ 当前的槽(含当前轮 = 本节点正在兑现)。位面内槽位变异
    (众数外的合法偏离,见口径文档)不建模,v1 申报。
    """
    total = 0.0
    for _p, _r in _REWARD_SLOTS:
        if _p < cur_plane or (_p == cur_plane and _r < cur_round):
            continue
        _w = _arrival_weight(_p, cur_plane)
        if _w is None:
            return None
        total += _w[0]
    return total


def env_economy_value(name: str, gs: GameState) -> tuple[float, bool]:
    """环境经济通道折成金等价期望的单一入口,返回 (expected_gold, resolved)。
    resolved=False = fail-closed(未入模/估算参数缺失/CI 方向不闭合/剩余期望为 0),恒返 (0.0, False),消费端按无经济通道处理。
    策略卡现金分不走本函数:走 strategy_economy.strategy_economy_value。
    分派:name ∈ ENV_POOL_REWRITE 且带估值语义字段(rewrite_quality 或 offer_structure 非空)→ _pool_rewrite_value(层 E);纯数量事实条目(只有插入位置/刷新/难度豁免字段)落穿普通通道公式,防同键共存形态被层 E 分派遮蔽通道 4 消费。
    """
    _rw = ENV_POOL_REWRITE.get(name)
    if _rw is not None and (_rw.rewrite_quality or _rw.offer_structure):
        return _pool_rewrite_value(name, gs)
    env = get_env(name)
    if env is None or env.economy is None:
        return (0.0, False)
    eff = env.economy
    cur_plane, cur_round = _current_plane_round(gs)
    acc = [0.0, 0.0, 0.0]   # (点值, CI低, CI高)
    params_missing = False

    def _acc(term: tuple[float, float, float]) -> None:
        acc[0] += term[0]
        acc[1] += term[1]
        acc[2] += term[2]

    # 通道 1:选卡当场一次性金(精确,零参数)
    if eff.gold_instant:
        _acc((float(eff.gold_instant), float(eff.gold_instant), float(eff.gold_instant)))
    # 通道 2:位面开局金(增发货币;元组下标 = 位面−1)
    for _idx, _g in enumerate(eff.gold_per_plane_start):
        if not _g:
            continue
        _plane = _idx + 1
        if _plane < cur_plane or (_plane == cur_plane and cur_round > 1):
            continue   # 既往位面/本位面开局已过 → 该笔发放不可再领
        _w = _arrival_weight(_plane, cur_plane)
        if _w is None:
            params_missing = True
            continue
        _acc((_g * _w[0], _g * _w[1], _g * _w[2]))
    # 通道 3:XP 通道(成功经验;假设与折算率见 schema/模块注)
    if eff.xp_after_level is not None:
        _nodes, _per_xp = eff.xp_after_level[1], eff.xp_after_level[2]
        _xg = _nodes * _per_xp * XP_GOLD_RATE
        _acc((_xg, _xg, _xg))
    # 通道 4:策略大师 Σ_k coef×k×P(k);k = 剩余取卡序 1 基、含本张(第 k 张到手发 coef×k)
    if eff.gold_per_strategy_coef:
        _held = len(gs.active_strategies.value or [])
        for _k in range(_held + 1, len(_STRATEGY_PICK_PLANES) + 1):
            _w = _arrival_weight(_STRATEGY_PICK_PLANES[_k - 1], cur_plane)
            if _w is None:
                params_missing = True
                continue
            _gain = eff.gold_per_strategy_coef * _k
            _acc((_gain * _w[0], _gain * _w[1], _gain * _w[2]))
    # 通道 5:刷新阈值返金(定值注册,无条件计,不读局内刷新计数)
    if eff.gold_after_refreshes is not None:
        _fixed = _GOLD_AFTER_REFRESHES_FIXED.get(env.name)
        if _fixed is None:
            params_missing = True
        else:
            _acc((_fixed, _fixed, _fixed))
    # 通道 6:C 类扑满化增益(reward_node_bonus 哨兵;变体分键见 docstring)
    if eff.reward_node_bonus:
        _variant = _REWARD_BONUS_VARIANTS.get(env.name)
        _b = (ENV_ECONOMY_ESTIMATES.get(_REWARD_BONUS_KEY.format(_variant))
              if _variant else None)
        _nodes = _remaining_reward_nodes(cur_plane, cur_round)
        if _b is None or _nodes is None:
            params_missing = True
        else:
            _acc((_b.value * _nodes, _b.ci[0] * _nodes, _b.ci[1] * _nodes))

    if params_missing:
        return (0.0, False)
    if acc[1] <= 0.0 or acc[2] <= 0.0:
        # fail-closed 门:CI 任一端点重算 ≤ 0 = 金期望方向不闭合
        return (0.0, False)
    return (acc[0], True)


def _validate_estimates_governance() -> None:
    """估算治理构建校验,import 时执行。
    ① C 类哨兵条目必须有变体键映射(漏了查参恒 miss,通道静默无值);② 「待建模」登记的环境必须真实存在(∈ INVESTMENT_ENVS)且不与 ENV_ECONOMY 双登记。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_ECONOMY,
        INVESTMENT_ENVS,
    )

    for _env_name, _eff in ENV_ECONOMY.items():
        if _eff.reward_node_bonus and _env_name not in _REWARD_BONUS_VARIANTS:
            raise ValueError(
                f"C 类哨兵条目缺变体映射(参数查询将恒 miss):{_env_name!r}")
    for _name in ENV_ECONOMY_PENDING_MODELING:
        if _name not in INVESTMENT_ENVS:
            raise ValueError(f"待建模登记表孤儿键(注册表无此环境):{_name!r}")
        if _name in ENV_ECONOMY:
            raise ValueError(f"待建模环境与 ENV_ECONOMY 双登记:{_name!r}")


_validate_estimates_governance()


# ===== 品质改写型层 E(ΔV 公式;仅受限直接金流/XP 通道)=====
# μ_E 实测不随品质单调(银 3.31 > 金 2.42),直入现金分会出病态序 → 两参数表保持空,通道恒 fail-closed。
# 转正须过「全通道重算 + 序一致性检验」两道门;重采入口 = skills/sr-od-dev-currency-war/scripts/env_pool_rewrite_estimates.py

# : 取卡序 k(1 基,同 StrategyPoolRewrite.rewrite_picks 坐标系)→ 取卡后剩余节点视界 H_k
# : (按 25 节点结构日程先验从档案实采;重采入口 = skills/sr-od-dev-currency-war/scripts/env_pool_rewrite_estimates.py)。
# : k=3 有效样本 n=3 低于注册门 20 未登记,需 H_3 的通道缺参 fail-closed。
_STRAT_PICK_HORIZONS: dict[int, int] = {1: 23, 2: 15}

# : μ_E per (品质, 视界):品质子池受限通道金流均值估算(值/CI/来源/截止)。
# : 键 = 注册表品质名('棱彩'/'金'/'银')× H_k;缺位 = 恒 fail-closed。
# : 本表保持空:层 E 转正准入门未过(全通道 μ_E 银≥金),复过后随批落参。
STRAT_POOL_ECON_MEANS: dict[tuple[str, int], EconomyEstimate] = {}

# : π_offer per 取卡序 k(1 基):无改写时第 k 次取卡的 offer 品质分布(品质 → EconomyEstimate)。
# : 「未解析」份额不单列建模,入式前按已知三品质份额归一;缺位该 k = 缺参 fail-closed。
# : 本表与 STRAT_POOL_ECON_MEANS 同批落参(层 E 转正准入门未过,现保持空)。
OFFER_QUALITY_DIST: dict[int, dict[str, EconomyEstimate]] = {}


def _pool_rewrite_value(name: str, gs: GameState) -> tuple[float, bool]:
    """品质改写型层 E 增量期望(ΔV),由 env_economy_value 分派进入。
    rewrite_quality 空(结构改写/联席决策等数量通道)= 结构性 fail-closed:即使参数表全满也 False——数量通道不折金,价值由立场分承载。
    查表缺参(H_k/μ_E/π_offer 任一 miss)或 CI 任一端点 ≤ 0 → (0.0, False);视界用全局先验 _STRAT_PICK_HORIZONS 不随当前帧修正,gs 暂不消费(仅为与单一入口契约形态一致保留)。
    """
    rw = ENV_POOL_REWRITE[name]
    if not rw.rewrite_quality:
        return (0.0, False)
    acc = [0.0, 0.0, 0.0]
    for _k in rw.rewrite_picks:
        _h = _STRAT_PICK_HORIZONS.get(_k)
        if _h is None:
            return (0.0, False)
        _mu_r = STRAT_POOL_ECON_MEANS.get((rw.rewrite_quality, _h))
        _pi_k = OFFER_QUALITY_DIST.get(_k)
        if _mu_r is None or _pi_k is None:
            return (0.0, False)
        _base = [0.0, 0.0, 0.0]
        for _q, _pi in _pi_k.items():
            _mu_q = STRAT_POOL_ECON_MEANS.get((_q, _h))
            if _mu_q is None:
                return (0.0, False)
            _base[0] += _pi.value * _mu_q.value
            _base[1] += _pi.ci[0] * _mu_q.ci[0]
            _base[2] += _pi.ci[1] * _mu_q.ci[1]
        acc[0] += _mu_r.value - _base[0]
        acc[1] += _mu_r.ci[0] - _base[2]
        acc[2] += _mu_r.ci[1] - _base[1]
    if acc[1] <= 0.0 or acc[2] <= 0.0:
        return (0.0, False)
    return (acc[0], True)
