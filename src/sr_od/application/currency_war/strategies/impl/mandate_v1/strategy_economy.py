"""策略卡经济通道金等价折算(mandate_v1 共用模块;投资策略屏现金分承载面):折成金等价期望 ``(expected_gold, resolved)``。
resolved=False = fail-closed(缺参/日程不可得/位置缺失帧之外的异常形态),消费端按无现金处理(组装处统一 ``resolved ∧ expected_gold > 0`` 才计,半值禁出)。
剩余口径:从 gs 当前节点起算到局终——开局取卡帧 = 全局期望,局内重发帧 = 剩余期望,同一函数自然覆盖。
已知口径偏差:r_global 含当前节点而「进入新节点给金/XP」类通道语义不含——per-node 通道系统性 +1 节点偏差(同向偏高);boss 通道同族偏高(当前节点即 boss 位时多计一笔)。
待建模通道 fail-closed = 0(见 STRATEGY_ECONOMY_PENDING_MODELING);不计分通道永不为分。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_investments import (
    INVESTMENT_STRATEGIES,
    STRATEGY_ECONOMY,
    EconomyEffect,
    get_strategy,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    PLANE_NODE_TABLES,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.env_economy import (
    XP_GOLD_RATE,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.horizon import (
    r_global,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState

# ===== 字段分类(全字段三分)=====
# 「计分」= v1 通道公式可算;「待建模」= 有字段分支但价值模型缺(fail-closed = 0,建模落地自动进);「不计」= 结构登记永不为分。
# 字段分类校验覆盖「有字段分支」;卡级登记(PENDING_MODELING)覆盖「无字段分支 ∪ 字段已登记未挂值分支」,两适用范围不重叠。

# : 计分通道字段(v1 公式直算,值全 = 注册表游戏定义直读)。
# : gold_at_final_supply:「进入最后一个补给阶段后」金——触发 = 展平全序列最末 supply 位,必经节点,面值交付。
# : gold_next_nodes_amount/count 两半配对用,半字段缺席即分类校验炸出;xp 通道 × XP_GOLD_RATE 折算。
_CASH_SCORED_FIELDS: frozenset[str] = frozenset({
    'instant_gold',
    'gold_at_final_supply',
    'gold_next_nodes_amount', 'gold_next_nodes_count',
    'gold_per_node', 'gold_per_boss_node', 'interest_flat_per_node',
    'xp_per_node', 'xp_instant',
})

# : 待建模通道字段:有字段分支但价值模型缺,fail-closed = 0,建模落地自动进现金分。
# : 分族:息 cap 覆写/升级流/时点大额族/刷新族/XP 通道/轨迹依赖/合成触发族/购买触发族/刷新触发族/血补偿族/状态置位族(streak_set/keep_streak_on_loss 的金流变化轨迹依赖)。
_PENDING_MODELING_FIELDS: frozenset[str] = frozenset({
    'interest_cap_override',
    'gold_per_level_up',
    'gold_at_node', 'gold_at_node_offset',
    'gold_at_level', 'gold_at_level_target',
    'free_refresh_burst', 'free_refresh_per_node',
    'refresh_surprise_every', 'refresh_per_compose',
    'refresh_free_chance', 'refresh_shop_rewrite_every_3cost',
    'free_refresh_cond_gold_above', 'free_refresh_cond_gold_step',
    'free_refresh_cond_cap',
    'free_refresh_cond_prev_node_unspent',
    'xp_per_refresh', 'xp_buy_cost_discount',
    'xp_click_discount_from_level', 'xp_click_discount_from_level_at',
    'win_reward_mult', 'sell_price_mult',
    'gold_per_2star2cost_merge', 'gold_per_3star_merge',
    'gold_per_three_5cost',
    'gold_per_refresh_pair',
    'gold_per_20hp_lost', 'gold_per_hp_lost_now',
    'streak_set',
    'keep_streak_on_loss',
    # 位面开始周期族(xp_per_plane/free_refresh_per_plane):估值通道未建——折算基数须按剩余位面数,现网只有剩余节点数口径,先按待建模塌 0。
    'xp_per_plane', 'free_refresh_per_plane',
    # gold_per_plane 与上两字段同判(位面粒度视界口缺,塌 0);
    # shop_rewrite_forced_cost/unique = 强制店改写呈现面效果(店面内容改写,非现金流),估值范围外。
    'gold_per_plane',
    'shop_rewrite_forced_cost', 'shop_rewrite_forced_unique',
})

# : 不计分通道字段(结构登记、永不为分):
# : xp_buy_hp_cost/hp_gold_swap 由血本位分区排除覆盖;hp 系(hp_instant/回血)= hp 定价通道作废永不折金;难度族需战力建模;负向登记无正账可折。
# : 策略侧等级判据仍读注册表 level_max,与 level_cap_override 禁混读;level_cap_override 零金流结构登记。
_NOT_SCORED_FIELDS: frozenset[str] = frozenset({
    'xp_buy_hp_cost', 'hp_gold_swap', 'boss_end_heal_hp',
    'battle_end_heal_hp',
    'difficulty_delta', 'difficulty_per_streak', 'difficulty_node_types',
    'encounter_tier_extremes_only',
    'future_quality_upgrade', 'difficulty_inflation_exempt',
    'xp_click_surcharge_from_level', 'xp_click_surcharge_from_level_at',
    'hp_max_loss_pct_of_loss', 'hp_max_loss_cap_pct',
    'loss_hp_extra',
    'hp_instant',
    'level_cap_override',
})

# ===== 「待建模」卡级登记(键 = 注册表规范卡名,值 = 未建模分支清单描述)=====
# 适用范围 = 无字段分支 ∪ 字段已登记未挂值分支:字段分类校验只扫已挂值条目,这两种形态扫不到,唯卡级登记覆盖。
# 登记行只是可见性账,非运行时闸——已建模分支照常计分(见 strategy_economy_value docstring);建模落地后改写对应行。
STRATEGY_ECONOMY_PENDING_MODELING: dict[str, str] = {
    # 固定理财系:官方「现在以及每个位面开始时,获得4/6经验值和2/3次免费刷新」。
    # 即时段已挂值(固定理财 xp_instant=4/burst=2,固定理财+ xp_instant=6/burst=3);中途拿卡按所在位面补发,两卡同判。
    # 位面段估值通道未建(归 _PENDING_MODELING_FIELDS 塌 0,激活归估值批)。
    '固定理财': '位面段估值通道未建(xp_per_plane/free_refresh_per_plane'
               '待建模分类塌 0);即时段与位面段把结果写进状态副本的发放分支均已建',
    '固定理财+': '位面段估值通道未建(xp_per_plane/free_refresh_per_plane'
                '待建模分类塌 0);即时段与位面段把结果写进状态副本的发放分支均已建',
    # 公司严选:官方「现在及每个位面开始时，开启一个由5个独特4费角色组成的商店，并获得3金币」。
    # 即时段 instant_gold 面值已计分;位面段金与商店改写为呈现面效果(非现金流);位面段估值通道未建(三字段塌 0,激活归估值批)。
    '公司严选': '位面段估值通道未建(gold_per_plane/shop_rewrite_forced_'
               'cost/unique 待建模分类塌 0);即时段面值已计分,位面段把结果写进状态副本的'
               '发放分支均已建',
    # 孪生素数:首购计数经验分支(2/3/5/7/11——XP_GOLD_RATE 下数值与金同),
    # 字段全缺省 = 纯无字段分支( EconomyEffect(xp_instant=0) 全默认)
    '孪生素数': '首购经验发放已建状态副本写入通道 STRATEGY_FIRST_BUY_XP_GRANTS;估值零登记维持',
    # 藏一手:死亡救援触发卡(奖励随救援触发当场发放,注册行全默认)。
    # 奖励载荷 = cw_investments.STRATEGY_DEATH_SAVE_GRANTS;救援价值不进经济分(归策略立场域)。
    '藏一手': '救援奖励发放已建状态副本写入通道 STRATEGY_DEATH_SAVE_GRANTS(随救援触发);'
              '估值零登记维持(救援价值归策略立场域,后继批立项)',
    # 空仓:物品栏+备战席无装备(消耗品除外)每节点 +2XP,发放通道 = cw_investments.STRATEGY_EMPTY_EQUIP_XP_GRANTS。
    # 条件流不能挂 xp_per_node 无条件通道(系统性失真,孪生素数同判),STRATEGY_ECONOMY 零条目维持。
    '空仓': '空仓经验发放已建状态副本写入通道 STRATEGY_EMPTY_EQUIP_XP_GRANTS;估值零登记维持',
    # 空仓+:即时 10XP 走 xp_instant 通道(现金分自动激活),窗效果条目 2XP 同空仓谓词;估值零登记维持。
    '空仓+': '空仓经验发放已建状态副本写入通道 STRATEGY_EMPTY_EQUIP_XP_GRANTS;估值零登记维持',
    # 人才空洞:备战席角色 ≤4 名每节点 +3XP,发放通道 = cw_investments.STRATEGY_BENCH_COUNT_XP_GRANTS。
    # 条件流不能挂 xp_per_node 无条件通道(系统性失真,空仓同判),STRATEGY_ECONOMY 零条目维持。
    '人才空洞': '备战席计数经验发放已建状态副本写入通道 STRATEGY_BENCH_COUNT_XP_GRANTS;'
              '估值零登记维持',

    '人才济济': '备战席计数经验发放已建状态副本写入通道 STRATEGY_BENCH_COUNT_XP_GRANTS;'
              '估值零登记维持',
    # 免费升舱:现版卡文无经济效果,注册行全默认占位;键保留防 OCR 形变 miss。
    '免费升舱': '即时金尾句已随 V4.7 卡文删除,条目全默认占位;无待建模分支',
    # 超发货币:gold_at_node 族已挂值(归时点大额族待建模);负向分支「失去现有全部金」无字段且方向不明,兼无字段分支故卡级已登记。
    '超发货币': '正向分支兑现条件(5 节点后)概率未建模(gold_at_node 族字段'
               '待建模);负向分支「失去现有全部金」无字段载体,方向不明',
    # —— 注册表外经济语义卡代表例:economy 未注册但 research 已登记经济结构,按无已建模机械成分计 0 分(低估)——
    '被动收入': '每节点 XP 经验发放已建状态副本写入通道 STRATEGY_BENCH_LEFT_COST_XP_GRANTS;估值零登记维持'
               '大于买断制现金流),无字段载体',
    '气氛组': '战斗结束按 0 伤害角色数给 XP,无字段载体',
    '气氛组+': '战斗结束按 0 伤害角色数给 XP 的分支无字段载体(同气氛组);'
              '即时 XP 发放已挂 xp_instant=8',
    '存款回报': '条件免费刷新分支已建模(free_refresh_cond_prev_node_unspent=2,'
              '发放经节点桥,载体在 cw_investments.STRATEGY_ECONOMY);'
              '字段级估值 pending 归 _PENDING_MODELING_FIELDS 刷新族',
    '招财狗': '战斗胜利未损血 → 每佩佩 1 金(轨迹依赖:佩佩数×不败率),'
             '无字段载体',
    '免战牌': '跳过机制分支无经济字段载体(省一场战斗的价值面不折现,'
             '状态副本这一侧已建 = sim battle_skip 消费通道);即时 XP 发放已挂 '
             'xp_instant=30(现金计分)',
    # 合并同类项:刷新出对条件金 gold_per_refresh_pair 频次分布未采;burst 4 刷效果条目已建模,不列缺口。
    '合并同类项': '刷新出对条件金发放(gold_per_refresh_pair)频次分布未采,'
                 '估值 fail-closed=0',
    # 大裁员:卖全场退款无字段载体(退款额依赖场上构成,非估值常量);×2 卖价修饰挂 sell_price_mult(待建模塌 0),施于净额/基础价待实采。
    # 闭合前状态副本侧退款按基础公式记(sim 低估)。
    '大裁员': '卖全场退款分支无字段载体(依赖场上构成,非估值常量);'
              '×2 卖价修饰(sell_price_mult)施径口径待实采,'
              '字段级估值 pending 归 _PENDING_MODELING_FIELDS',
}


# ===== 金等价折算(单一入口)=====


def strategy_economy_value(name: str, gs: GameState) -> tuple[float, bool]:
    """策略卡经济通道金等价期望(单一入口):返回 ``(expected_gold, resolved)``;resolved=False = fail-closed,消费端按无现金处理。
    未入册/全默认无通道/非正金期望 → (0, False)(无通道可装,非异常);位置缺失帧退化 (1, 1) 现读;卡级待建模登记不设运行时闸,已建模分支照常计分。
    instant_gold 勿读 gold_next_nodes_amount 代「现在」分支(长期主义「现在」分支由 amount 现值承载,误读即漏);各通道公式见函数体通道注释。
    """
    st = get_strategy(name)
    eff = st.economy if st is not None else None
    if eff is None or eff == EconomyEffect():
        return (0.0, False)

    node = gs.node.value
    if node is None:
        cur_plane, cur_round = 1, 1
    else:
        cur_plane, cur_round = int(node.plane), int(node.round_num)
    remaining = r_global(gs, cur_plane, cur_round)

    acc = 0.0
    # 通道 1:选卡当场一次性金(面值;「现在」分支另由 gold_next_nodes 承载)
    if eff.instant_gold:
        acc += float(eff.instant_gold)
    # 通道 2:「进入最后一个补给阶段后」金(尾款交付,面值直入)。
    if eff.gold_at_final_supply:
        acc += float(eff.gold_at_final_supply)
    # 通道 3:「现在及接下来 count 次进节点每次 amount 金」分期金(长期主义系)。
    # count 分支按「剩余节点数 − 1」截断:「接下来」不含当前节点,剩余节点数含当前节点。
    if eff.gold_next_nodes_amount and eff.gold_next_nodes_count:
        _compounds = min(eff.gold_next_nodes_count, max(remaining - 1, 0))
        acc += float(eff.gold_next_nodes_amount) * (1 + _compounds)
    # 通道 4:每节点金流
    if eff.gold_per_node:
        acc += float(eff.gold_per_node) * remaining
    # 通道 5:每 boss 节点金;剩余 boss 数 = 场字段序列自当前节点(含)起 'boss' kind 直查,封顶 modeled planes(P3 不计,默认局 P1 段 3→2、P2 起 2→1)。
    # 当前节点即 boss 位时会多计一笔已发放 boss 金(同族偏高,见模块 docstring)。
    if eff.gold_per_boss_node:
        _seqs = gs.node_seq_by_plane.value or PLANE_NODE_TABLES
        _from = max(1, cur_round) - 1   # 自当前节点(含)起;round 缺效防御同旧 or 1 支
        _bosses = sum(
            (seq[_from:] if k == cur_plane else seq).count('boss')
            for k, seq in _seqs.items() if k >= cur_plane)
        acc += float(eff.gold_per_boss_node) * _bosses
    # 通道 6:固定息(每节点固定息上调整数,金等价直读)
    if eff.interest_flat_per_node:
        acc += float(eff.interest_flat_per_node) * remaining
    # 通道 7:每节点 XP 流
    if eff.xp_per_node:
        acc += float(eff.xp_per_node) * remaining * XP_GOLD_RATE
    # 通道 8:即时 XP
    if eff.xp_instant:
        acc += float(eff.xp_instant) * XP_GOLD_RATE

    if acc <= 0.0:
        # fail-closed 门:非正金期望 = 无通道可计(全通道非负,0 即空)
        return (0.0, False)
    return (acc, True)


# ===== 构建期校验(import 即炸)=====


def _validate_field_classification() -> None:
    """EconomyEffect 全字段三分分类校验(未分类字段 = 建模缺口静默,炸出)。
    扫 STRATEGY_ECONOMY 全表非默认字段:必须落「计分/待建模/不计」三类之一,双归属即炸;三分类并集必须恰覆盖 EconomyEffect 全字段闭集(新字段未分类即炸,防静默塌 0)。"""
    from dataclasses import fields as _dc_fields

    _defaults = EconomyEffect()
    _seen: set[str] = set()
    for _eff in STRATEGY_ECONOMY.values():
        for _f in _dc_fields(EconomyEffect):
            if getattr(_eff, _f.name) != getattr(_defaults, _f.name):
                _seen.add(_f.name)
    _classified = _CASH_SCORED_FIELDS | _PENDING_MODELING_FIELDS | _NOT_SCORED_FIELDS
    _unclassified = _seen - _classified
    if _unclassified:
        raise ValueError(
            f"策略经济字段未分类(计分/待建模/不计三分缺位):{sorted(_unclassified)}")
    _double = (_CASH_SCORED_FIELDS & _PENDING_MODELING_FIELDS)
    _double |= (_CASH_SCORED_FIELDS & _NOT_SCORED_FIELDS)
    _double |= (_PENDING_MODELING_FIELDS & _NOT_SCORED_FIELDS)
    if _double:
        raise ValueError(f"策略经济字段双归属(分类互斥破):{sorted(_double)}")
    _all_fields = {_f.name for _f in _dc_fields(EconomyEffect)}
    _missing = _all_fields - _classified
    if _missing:
        raise ValueError(
            f"策略经济字段分类闭集缺位(EconomyEffect 新字段未入三分):{sorted(_missing)}")


def _validate_pending_modeling_registry() -> None:
    """卡级待建模登记校验(断言集合定死,防「兜底」写成恒真断言)。
    ① 键 = 注册表规范名(孤儿即炸);② 值非空;③ economy 条目全默认的卡必须已登记(全默认卡不入字段分类校验视野);④ 按适用范围规则派生的登记卡闭集(固定理财/固定理财+/孪生素数/超发货币)必须已登记。"""
    for _name in STRATEGY_ECONOMY_PENDING_MODELING:
        if _name not in INVESTMENT_STRATEGIES:
            raise ValueError(f"待建模登记表孤儿键(注册表无此卡):{_name!r}")
        if not STRATEGY_ECONOMY_PENDING_MODELING[_name]:
            raise ValueError(f"待建模登记表空描述:{_name!r}")
    # ③ 全默认 economy 条目必须已登记(现仅孪生素数,直调亲核)
    _default_eff = EconomyEffect()
    _all_default = {n for n, eff in STRATEGY_ECONOMY.items()
                    if eff == _default_eff}
    _missing_default = _all_default - set(STRATEGY_ECONOMY_PENDING_MODELING)
    if _missing_default:
        raise ValueError(
            f"全默认 economy 条目缺卡级待建模登记:{sorted(_missing_default)}")
    # ④ 按适用范围规则派生的登记卡闭集必须已登记(固定理财系兼未挂值分支、后两者兼无字段分支,两形态各有代表)。
    _required_closed_set = ('固定理财', '固定理财+', '孪生素数', '超发货币')
    _missing_closed = [n for n in _required_closed_set
                       if n not in STRATEGY_ECONOMY_PENDING_MODELING]
    if _missing_closed:
        raise ValueError(
            f"按辖域规则派生的待建模登记卡闭集缺位:{_missing_closed}")


_validate_field_classification()
_validate_pending_modeling_registry()
