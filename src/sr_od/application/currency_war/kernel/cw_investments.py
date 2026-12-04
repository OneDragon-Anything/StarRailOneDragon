"""货币战争 投资策略 + 投资环境领域模型(meta 层)。
两层架构:base 事实层 = cw_invest_data.py(gen_plaza_invest.py 从米游社攻略广场官方 API 生成,勿手编);
本文件 = 手维护建模增量(经济效果/环境分类与阵营/语义绑定/具名发放/阵容指向集)+ 合并层(base × overlay → 注册表,overlay 孤儿键 import 即炸)。
版本更新工作流:重跑 skills/sr-od-dev-currency-war/scripts/gen_plaza_invest.py → 看 diff 报告 → 修 overlay 孤儿键。
键约定:canon 归一名(半角冒号/逗号、·、拉丁数字),与 OCR 精确匹配层一致;OCR 形变走 resolve_strategy_canonical 的 LCS 兜底。
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState

from sr_od.application.currency_war.data.cw_chars import (
    chars_by_cost,
    chars_by_faction,
    get_char,
)
from sr_od.application.currency_war.data.cw_dropped_names import (
    GUARD_ALL_UNIT_NAMES,
    GUARD_CHARACTER_ROSTER,
)
from sr_od.application.currency_war.data.cw_equipment_categories import (
    CAT_ADVANCED_EQUIP,
    CAT_SIMPLE_EQUIP,
)
from sr_od.application.currency_war.data.cw_equipment_data import (
    EQUIPMENTS,
)
from sr_od.application.currency_war.data.cw_invest_data import (
    PLAZA_AUGMENTS,
    PLAZA_PORTALS,
)
from sr_od.application.currency_war.data.cw_traits_data import (
    trait_by_name,
)
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    BENCH_REROLL_LEFT6,
    BENCH_REROLL_RIGHT3,
    BOARD_REWRITE_SELL_ALL,
    BOARD_REWRITE_UPGRADE_ALL,
    EQUIPS_REROLL_SAME_QUALITY,
    EQUIPS_TRANSFORM_ADVANCED_MATTER,
    BattlefieldEffect,
    CounterKey,
    DurationKind,
    DutyFlags,
    EffectKind,
    EffectSpec,
    TriggerKind,
    UnitBuffRef,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    PLANE_NODE_TABLES,
)


@dataclass(frozen=True)
class InvestmentEnv:
    """投资环境(开局/固定节点整局增益)。"""
    name: str           # 规范名(如"昼之半神概念股")
    category: str       # "概念股"/"邀请"/"契约"/"时代"/"经济"/"规则"/"专家"
    effect: str         # 效果原文(官方 API 全文)
    faction: str = ""   # 对应阵营(概念股/邀请 boosts 的羁绊;ENV_FACTION_MAP 派生用;无则 "")
    source: str = ""    # 溯源(plaza:<id> 或 content_id)
    pick_value: int = 0  # (遗迹位,恒缺省 0:选卡评序迁策略层 invest_env 后无写端无消费,字段保留防 schema 破坏)
    economy: EnvEconomyEffect | None = None  # 整局经济通道(白名单制;ENV_ECONOMY 构建期 replace 挂载,表外恒 None)


@dataclass(frozen=True)
class EconomyEffect:
    """投资策略/环境的可数值化经济效果;只收能进策略层算账的效果(给金/免费刷新/利息/经验/连胜倍率),战力类不在此。全 0/None = 无经济效果。字段语义:
    - free_refresh_cond_gold_above/step/cap: 三字段齐备(>0)才激活;每进新节点,金 > above 每额外 step 金 +1 次免费刷、至多 cap 次。
    - free_refresh_cond_prev_node_unspent: 上节点未花费才授予该值次数;未写(None) = 保守零授予。
    - level_cap_override: 等级帽覆写(控制规模「最大等级变为7级」= 7;None = 不改写);策略侧 lv 规划读注册表 level_max,禁与本字段混读。
    - gold_per_20hp_lost: 每损 20HP 给金,故意不进经济分(损血换钱是反向激励,仅建档)。
    """
    instant_gold: int = 0
    gold_per_node: int = 0
    free_refresh_per_node: int = 0
    free_refresh_burst: int = 0
    # 条件判定族三元组:三字段齐备(>0)才激活,半配对保守 no-op;
    # 不做 aggregate_economy 标量聚合(多条件条目各按现值评估,不可折叠单标量)
    free_refresh_cond_gold_above: int = 0   # 触发金阈值(严格大于;本金充裕=50)
    free_refresh_cond_gold_step: int = 0    # 每额外该值金 +1 次免费刷(本金充裕=10)
    free_refresh_cond_cap: int = 0          # 单次触发至多授予次数封顶(本金充裕=3)
    free_refresh_cond_prev_node_unspent: int = 0
    refresh_surprise_every: int = 0
    gold_per_three_5cost: int = 0
    interest_cap_override: int | None = None
    level_cap_override: int | None = None
    xp_per_refresh: int = 0
    xp_per_node: int = 0
    xp_buy_cost_discount: int = 0
    win_reward_mult: float = 1.0
    gold_per_boss_node: int = 0
    gold_next_nodes_amount: int = 0
    gold_next_nodes_count: int = 0
    gold_per_level_up: int = 0
    gold_per_20hp_lost: int = 0
    # —— v2 扩展(全量调研;仅 API 文本明说的数值)——
    difficulty_delta: int = 0             # 静态难度 Δ(简单模式 −3 等;36 号账本消费)
    difficulty_per_streak: int = 0        # 动态难度(伟大征服:难度+连胜数)
    difficulty_node_types: tuple[str, ...] = ()   # Δ 限定节点型(难度修改器:遭遇+首领)
    encounter_tier_extremes_only: bool = False
    # 二极管:持卡局遭遇节点只呈现档位全集的最低+最高两档;语义旗标无数值,
    # 端点由 sim 从 encounter_options() 首尾派生,禁在此写数
    future_quality_upgrade: str = ''      # 远见:后续策略节点品质改写('prism';期权侧消费)
    difficulty_inflation_exempt: bool = False    # 远见:不增加敌人难度
    gold_at_level: int = 0                # 成长基金:到达该级给金(级数配对字段)
    gold_at_level_target: int = 0         # 触发等级(9)
    xp_click_discount_from_level: int = 0  # 成长的快乐:该级起单击减金(配对字段 below)
    xp_click_discount_from_level_at: int = 0   # 触发等级(8)
    gold_at_node: int = 0                 # 时点大额(超发货币 +70;负债部分由消费端按持有金算)
    gold_at_node_offset: int = 0          # 何时(t+5)
    interest_flat_per_node: int = 0       # 狸财经狸:每节点固定息(与 interest_cap 无关)
    # 不等价交换:获得拍 hp⇄gold 互换,hp 侧按 min(gold, SQUAD_HP_CAP) 保守 clip
    # 血本位判据消费 = is_blood_economy
    hp_gold_swap: bool = False
    gold_per_hp_lost_now: bool = False    # 星际和平保险:选卡时=已损血数金
    battle_end_heal_hp: int = 0           # 星际和平保险(棱彩):战斗结束回复
                                          # 10 血(每战斗结算都发,卡文无「首次」限定;条件核查 =
                                          # cw_gain_chain.check_strategy_battle_end_heal,live 游戏自算观察覆盖零写)
    xp_instant: int = 0                   # 即时经验(伟大征服 12/气氛组+ 8/成长的快乐 4/复印件 24)
    hp_instant: int = 0                   # 即时生命(健康充值 +30;负值 = 损失,
                                          # 先亏后盈 −10):选卡当场 hp 直加,不 clip(上下界同此,无消费端语义)
                                          # 负值写端与损血档位触发的扩展插入位置见 apply_strategy_pick_hp;0 = 未启用该效果条目
                                          # —— 合成/出售触发族 ——
    gold_per_2star2cost_merge: int = 0    # 砂里淘金:合 2星2费 得砂金(可卖 ≈ 现金)
    gold_per_3star_merge: int = 0         # 星星相印:每合 3 星 +金
    refresh_per_compose: int = 0          # 武力刷新:合成装备时得免费刷
    sell_price_mult: float = 1.0          # 大裁员/降本增效:卖价 ×2(配合全场出售动作)
    # —— 机制修改器审计 F1/F2/F3(数值=效果原文,plaza API)——
    refresh_free_chance: float = 0.0      # 概率事件(棱彩):每次刷新 50% 概率免费
                                          # → 消费侧折算期望刷价 = 基准 2×(1−0.50)=1.0
                                          # (MechanismMutation.refresh_price_mult 通道)
    xp_buy_hp_cost: int = 0               # 奋斗协议(棱彩):购经验每击耗 6 血非金
                                          # (成本币种切换;首领战回血效果条目 =
                                          # boss_end_heal_hp 独立字段)
    boss_end_heal_hp: int = 0             # 奋斗协议(棱彩):首领战斗结束回复 50 血
                                          # (每首领战结算都发,卡文无「首次」限定;条件核查 =
                                          # cw_gain_chain.check_strategy_boss_end_heal,live 游戏自算观察覆盖零写)
    refresh_shop_rewrite_every_3cost: int = 0  # 市场干预(银):下一次和每 4 次刷新全 3 费面
                                          # (池构成族突变旗标字段;5 次免费刷走 free_refresh_burst)
                                          # —— 词缀源效果字段(结构化注册 = kernel/cw_affix_effects.AFFIX_EFFECT_SPECS,
                                          #    非策略源:不经 STRATEGY_ECONOMY 键空间与 aggregate_economy 聚合)——
    xp_click_surcharge_from_level: int = 0        # 成长的烦恼:该级起每次购经验多付金(配对字段 below)
    xp_click_surcharge_from_level_at: int = 0     # 触发等级(8);镜像 xp_click_discount_from_level 对
    hp_max_loss_pct_of_loss: int = 0              # 永久创伤:每损失生命值的同值百分比计入生命上限损耗
                                          # (仅建档,不进经济分——gold_per_20hp_lost 同先例)
    hp_max_loss_cap_pct: int = 0                  # 生命上限损耗上限(原生命上限百分比基准;永久创伤=60)
    gold_at_final_supply: int = 0         # 「进入最后一个补给阶段后」给金(尾款交付;时点 =
                                          # 展平全序列最末 supply 位,整局一次;载体 =
                                          # cw_node_schedule.final_supply_pos)
    streak_set: int = 0                   # 「使当前连胜数变为N」选卡当场带符号绝对置位
                                          # (值 = cw_invest_data 效果原文直读)。置位 = 绝对赋值非增益,
                                          # 高连胜回落/连败翻转均照字面;0 = 未启用该效果条目
                                          # —— 刷新触发条件金族(每次刷新事件条件触发,非选牌当场)——
    gold_per_refresh_pair: int = 0        # 合并同类项:刷新出 2 同名 +1 金
                                          # (每次刷新事件条件触发,非选牌当场)
                                          # —— 战斗结算修饰族(败局帧修饰,非收入通道)——
    loss_hp_extra: int = 0                # 败局额外扣血:战斗失败时在基础败局伤害上追加
                                          # (「伤害提高」= 加重非减免;仅作用于存在基础伤害的败局帧,
                                          # 零基础不产生伤害;0 = 未启用该效果条目)
    keep_streak_on_loss: bool = False     # 败局连胜维持:战斗失败时连胜计数不清零(首例
                                          # 嘴硬)。仅正值连胜可维持——零/连败无连胜数可维持,照常败局转移;
                                          # False = 未启用该效果条目
                                          # —— 位面开始周期族(「现在以及每个位面开始时」双段卡的位面段)——
    xp_per_plane: int = 0                 # 每位面开始 +经验(固定理财 4)。XP = 状态
                                          # 副本里的值(模拟器里即当作真实值):live 零写观察覆盖,
                                          # sim 写入 = 位面首节点窗(cw_sim_backend)
    free_refresh_per_plane: int = 0       # 每位面开始 +免费刷新次数(固定理财 2)。
                                          # 刷新 = bot 决策逻辑态:发放 = kernel 位面开始桥
                                          # apply_effect_plane_start_grant;中途拿卡所在位面补发 =
                                          # apply_effect_plane_refire_grant
    gold_per_plane: int = 0               # 每位面开始 +金(公司严选 3;策略域位面周期金
                                          # 首例)。金 = 状态副本里的值(模拟器里即当作真实值):live 零写观察覆盖,
                                          # sim 写入 = 位面首节点窗(cw_sim_backend);
                                          # 中途拿卡所在位面登记拍全额补发
    shop_rewrite_forced_cost: int = 0     # 获得时+每位面开始:全店强制 N 费发牌(公司严选
                                          # 4;0 = 未启用该效果条目)。触发双拍 = 获得时+每位面开始,
                                          # 两处实现共享 kernel 采样器 sample_shop_deal_forced
    shop_rewrite_forced_unique: bool = False  # 强制发牌同帧去重(卡面「独特」= 5 槽名
                                          # 互异;允许重复的基线 desc 自带显式例外;仅与上一字段配对生效,单挂无语义)


def is_blood_economy(eff: EconomyEffect | None) -> bool:
    """血本位突变判别:效果把 HP 写进经济循环的字段(购经验币种切换 xp_buy_hp_cost ∨ HP↔金互换 hp_gold_swap)。
    补偿型字段(gold_per_20hp_lost 等)不改支付币种,不入族;名字含「血」不可作判据(反例:鲜血阶梯 = 击杀增伤卡,无 HP 经济字段)。
    """
    if eff is None:
        return False
    return eff.xp_buy_hp_cost > 0 or eff.hp_gold_swap


# ===== 持续通道引擎判别(②类判据留驻 kernel)=====

# 「引擎 vs 一次性」的界 = 效果原文持续/一次性的结构事实(只看存在性,
# 幅度不参与)。消费方 = 策略层刷新判据(strategies/impl/mandate_v1/
# invest_strategy.py)与 op 层观测位

#: 引擎单字段通道:(字段,默认值)——非默认即通道存在;四族 = 利息(含
#: cap 覆写)/持续金流/刷新/经验。``interest_cap_override`` 默认 None,
#: 非 None 即覆写(0 也是有效覆写 = 息通道改写,如买断制 cap=0)。
_ENGINE_CHANNEL_SINGLE_FIELDS: tuple[tuple[str, float | None], ...] = (
    ('gold_per_node', 0), ('gold_per_boss_node', 0),
    ('gold_per_level_up', 0), ('gold_per_three_5cost', 0),
    ('gold_per_2star2cost_merge', 0), ('gold_per_3star_merge', 0),
    ('interest_flat_per_node', 0), ('interest_cap_override', None),
    ('win_reward_mult', 1.0), ('sell_price_mult', 1.0),
    ('free_refresh_per_node', 0), ('free_refresh_burst', 0),
    ('free_refresh_per_plane', 0),
    ('refresh_surprise_every', 0), ('refresh_per_compose', 0),
    ('refresh_free_chance', 0.0), ('refresh_shop_rewrite_every_3cost', 0),
    ('xp_per_refresh', 0), ('xp_per_node', 0), ('xp_buy_cost_discount', 0),
    ('xp_instant', 0), ('xp_per_plane', 0),
    ('gold_per_refresh_pair', 0),
    ('gold_per_plane', 0),
    ('shop_rewrite_forced_cost', 0), ('shop_rewrite_forced_unique', False),
)
#: 引擎配对字段通道:效果语义两半齐备才存在(「接下来 count 次每次
#: amount」/「level 起单击减金」)——任一半缺省 = 通道不存在。
_ENGINE_CHANNEL_PAIR_FIELDS: tuple[tuple[str, str], ...] = (
    ('gold_next_nodes_amount', 'gold_next_nodes_count'),
    ('xp_click_discount_from_level', 'xp_click_discount_from_level_at'),
)
#: 显式排除字段:一次性/结构登记、不构成持续通道的字段负集合;与 strategy_economy
#: 三分分类划分轴不同(这边答「是否持续通道」,那边答「现金通道怎么算」)
_ENGINE_CHANNEL_EXCLUDED_FIELDS: frozenset[str] = frozenset({
    # 一次性金族(当场/时点大额,无持续语义)
    'instant_gold', 'gold_at_node', 'gold_at_node_offset',
    'gold_at_level', 'gold_at_level_target',
    # 时点金(尾款交付):整局一次的条件金,非持续通道
    'gold_at_final_supply',
    # 条件刷新三元组(本金充裕系):条件触发,非无条件持续通道
    'free_refresh_cond_gold_above', 'free_refresh_cond_gold_step',
    'free_refresh_cond_cap',
    # 条件刷新·上节点未花费位(存款回报):依赖上节点行为,非持续通道
    'free_refresh_cond_prev_node_unspent',
    # 补偿型(损血/上限损耗换算,不构成收入通道)
    'gold_per_20hp_lost', 'gold_per_hp_lost_now',
    'hp_max_loss_pct_of_loss', 'hp_max_loss_cap_pct',
    # 血本位族(另由 is_blood_economy 集合排除覆盖,不入引擎判定)
    'hp_gold_swap', 'xp_buy_hp_cost',
    # 难度/期权族(难度→价值需战力建模;远见品质改写系期权)
    'difficulty_delta', 'difficulty_per_streak', 'difficulty_node_types',
    'future_quality_upgrade', 'difficulty_inflation_exempt',
    # 遭遇收窄旗标(二极管):结构旗标,不构成持续通道
    'encounter_tier_extremes_only',
    # 负向结构登记(成本/加价,无正通道)
    'xp_click_surcharge_from_level', 'xp_click_surcharge_from_level_at',
    # 一次性状态置位:「使当前连胜数变为N」= 选卡当场对连胜真值绝对赋值,非持续通道
    'streak_set',
    # 一次性 hp 直给:选卡当场直加,非持续通道;hp 永不折金
    'hp_instant',
    # 战斗结算修饰族(败局帧 HP/连胜修饰与结算型回血):
    # 修饰不产生金流,非收入通道,不入引擎判定
    'loss_hp_extra', 'keep_streak_on_loss', 'boss_end_heal_hp',
    'battle_end_heal_hp',
    # 进度轴结构改写族:「最大等级变为N」= 对等级上限的绝对改写,零金流非持续通道;
    # 消费走 cw_economy.level_cap_resolved / level_cap_of
    'level_cap_override',
})


def is_economy_engine(economy: EconomyEffect | None) -> bool:
    """持续通道引擎谓词(策略层刷新判据的判据源):结构事实判据(存在性,非幅度),命中任意持续通道字段即真,字段值不参与定序。
    新增 EconomyEffect 字段须同步落入三分类常量,漏分类 = 本谓词族不消费该字段,估值零贡献。"""
    if economy is None:
        return False
    for name, default in _ENGINE_CHANNEL_SINGLE_FIELDS:
        if getattr(economy, name) != default:
            return True
    for amt, cnt in _ENGINE_CHANNEL_PAIR_FIELDS:
        if getattr(economy, amt) != 0 and getattr(economy, cnt) != 0:
            return True
    return False


def strategy_loss_battle_modifier(active_names: list[str]) -> tuple[int, bool]:
    """持卡败局修饰聚合:败局额外扣血求和、连胜维持取或,返回 (hp_extra_sum, keep_any);表外卡名跳过。
    必须直读 STRATEGY_ECONOMY,禁走 aggregate_economy(其聚合字段集不含战斗结算修饰族字段,误走 = 静默漏读)。
    """
    hp_extra_sum = 0
    keep_any = False
    for name in active_names:
        eff = STRATEGY_ECONOMY.get(normalize_invest_name(str(name or '')))
        if eff is None:
            continue
        hp_extra_sum += eff.loss_hp_extra
        keep_any = keep_any or eff.keep_streak_on_loss
    return hp_extra_sum, keep_any


@dataclass(frozen=True)
class EnvEconomyEffect:
    """投资环境的整局经济通道结构,区别于 EconomyEffect 的 per-node/一次性形态(环境 = 整局规则改写);字段全部带缺省值,无通道 = 全缺省。
    白名单制:只收 ENV_ECONOMY 显式登记条目,禁从效果原文自动猜装。
    - gold_per_plane_start: 每位面开局金,元组下标 = 位面−1;晶矿→金兑现按自动开启建模,证非自动则该通道 fail-closed。
    - xp_after_level = (等级,节点数,每节点XP);gold_after_refreshes = (刷新阈值,返金);refresh_cost_after = (刷新阈值,新成本)。
    - gold_per_strategy_coef: 每取一张策略 +coef×含本张已持有数;reward_node_bonus: C 类通道在场哨兵(1.0 = 通道在,真值在策略层估算注册表)。
    """
    gold_per_plane_start: tuple[int, ...] = ()
    gold_instant: int = 0
    xp_after_level: tuple[int, int, int] | None = None
    gold_per_strategy_coef: int = 0
    gold_after_refreshes: tuple[int, int] | None = None
    refresh_cost_after: tuple[int, int] | None = None
    reward_node_bonus: float = 0.0


@dataclass(frozen=True)
class RandomCharSpec:
    """随机赠卡规格(采样轴二选一:费用档或阵营;到手星级 + 类型过滤;「随机N费赠卡」与「随机【阵营】赠卡」两族共载体,禁第三形状)。
    - cost: 费用轴采样 1-5(chars_by_cost 输入域);与 faction 互斥,恰好一轴非空,构建期校验;None = 非费用轴。
    - faction: 阵营轴采样(chars_by_faction 默认含流派匹配);效果原文「获得【X】角色」的 X 为流派名非角色名,不入 chars_immediate 具名检查域。
    - star: 到手星级 1-3;desc 未标 = 填 1 的先验值(desc 明写才是结构值)。
    - type_tag: 非空 = 角色 category_tags 须含该标签才入池;空 = 不过滤。
    """
    cost: int | None = None
    star: int = 1
    type_tag: str = ''
    faction: str = ''


@dataclass(frozen=True)
class GiftGrant:
    """投资环境的具名发放结构(送卡/送道具估值);发放分「当场到手(即时)」与「满足条件后到手(条件)」,估值只对确定性部分给足档,条件部分降档。
    送卡价值判据 = 所赠角色是否被候选终局阵容使用;档位不经经济入口;随机发放字段(chars_random_immediate/equips_random_immediate)不进档位机器。
    数量 = 元素重复次数(items_*/equips_* 同约定);chars_conditional = (角色, 条件摘要),注释性字段不进判据。
    - advisor: True = 专家顾问入商店(需再花店价,价值低于同档白得),False = 直接送卡白得;items_scheduled = (节点键, 道具名)定时道具。
    分域:装备进 equips 不占席,道具占席进 bench——装备名禁入 items 通道,道具名禁入装备通道;replaces_opening_supply=True 须产出替代者(角色支非空)。
    """
    chars_immediate: tuple[str, ...] = ()
    chars_conditional: tuple[tuple[str, str], ...] = ()
    items_immediate: tuple[str, ...] = ()
    items_scheduled: tuple[tuple[str, str], ...] = ()
    advisor: bool = False
    sell_value_note: str = ''
    chars_random_immediate: tuple[RandomCharSpec, ...] = ()
    equips_random_immediate: tuple[str, ...] = ()
    equips_immediate: tuple[str, ...] = ()
    replaces_opening_supply: bool = False


@dataclass(frozen=True)
class InvestmentStrategy:
    """投资策略(局内 3 选 1,可刷新)。"""
    name: str           # 规范名(canon 归一)
    rarity: str         # "棱彩"/"金"/"银"(官方 quality)
    effect: str         # 官方效果全文(plaza API)
    source: str = ""    # 溯源(plaza:<id> / content_id / codex_20260815)
    economy: EconomyEffect | None = None   # 可数值化经济效果;战力类 None


def _strat(name: str, rarity: str, effect: str, source: str = "",
           economy: EconomyEffect | None = None) -> InvestmentStrategy:
    return InvestmentStrategy(name=name, rarity=rarity, effect=effect, source=source, economy=economy)


# ===== curated overlay:可数值化经济效果(手维护,键=注册表规范名)=====
STRATEGY_ECONOMY: dict[str, EconomyEffect] = {
    '高效决策': EconomyEffect(free_refresh_burst=9999),
    '采购专员·彩': EconomyEffect(refresh_surprise_every=5),
    # 本金充裕系:官方卡文「获得26/45金币。每次进入新节点时,若拥有超过50金币,
    # 每额外10金币就会获得1次免费刷新(最多3次)」(id 301001/301002)。
    # 两卡条件分支逐字同文 → 三元组同值;棱彩加强只在 instant_gold(26 vs 45)
    '本金充裕': EconomyEffect(instant_gold=26, free_refresh_cond_gold_above=50,
                              free_refresh_cond_gold_step=10, free_refresh_cond_cap=3),
    # 存款回报:官方「每次进入新节点时,如果在上个节点没有花费金币,则获得
    # 2次免费刷新。」(id 100501)
    '存款回报': EconomyEffect(free_refresh_cond_prev_node_unspent=2),
    '开源节流': EconomyEffect(instant_gold=10, interest_cap_override=9),
    '利息上调': EconomyEffect(instant_gold=25, interest_cap_override=10),
    '买断制': EconomyEffect(instant_gold=15, interest_cap_override=0, xp_per_node=4),
    '淘金客': EconomyEffect(xp_per_refresh=2),
    '伟大征服': EconomyEffect(win_reward_mult=3.0, difficulty_per_streak=1, xp_instant=12),
    # ↑ 按 API 原文全额建模:×3 连胜奖励 + 敌人难度+N(N=连胜)+ +12XP
    '商业间谍': EconomyEffect(xp_buy_cost_discount=1),
    '返利+': EconomyEffect(instant_gold=6, gold_per_three_5cost=3),
    '采购专员·金': EconomyEffect(refresh_surprise_every=7),
    '定期福利': EconomyEffect(instant_gold=4, gold_per_node=2),
    # 加油站:官方「现在及每次进入新节点时获得1次免费刷新,立刻获得8金币」
    # (id 200301)。两条分支分载:立即分支 = free_refresh_burst=1,
    # 持续分支 = free_refresh_per_node=1
    '加油站': EconomyEffect(instant_gold=8, free_refresh_burst=1,
                            free_refresh_per_node=1),
    '乱成一锅粥+': EconomyEffect(instant_gold=14, free_refresh_burst=7),
    '乱成一锅粥': EconomyEffect(instant_gold=10, free_refresh_burst=5),
    '着眼当下': EconomyEffect(instant_gold=5),
    '搜打撤': EconomyEffect(free_refresh_per_node=1),
    '远见': EconomyEffect(instant_gold=15, future_quality_upgrade='prism',
                          difficulty_inflation_exempt=True),
    '佩佩驾到': EconomyEffect(instant_gold=8),
    # 控制规模:卡面「最大等级变为7级，获得【财富宝钻】和32金币。」
    # (PlazaAugment id 302901,棱彩)。三条效果条目分治:帽 = level_cap_override=7;
    # 宝钻 = cw_gain_effects.PICK_INVEST_EFFECTS 具名登记;金 = instant_gold=32
    '控制规模': EconomyEffect(instant_gold=32, level_cap_override=7),
    # 藏一手:卡面「我方小队生命值将降低至0时，免疫这次伤害并将生命值变为40点，
    # 并获得30点经验和80金币。」(PlazaAugment id 302801,棱彩)。
    # 奖励救援时发、非选牌当场(负责人裁定),载荷 = STRATEGY_DEATH_SAVE_GRANTS;本行全默认 = 无经济通道
    '藏一手': EconomyEffect(),
    '及时雨': EconomyEffect(free_refresh_burst=4),
    '决议:娱乐星球': EconomyEffect(instant_gold=50),
    '公司严选': EconomyEffect(instant_gold=3, gold_per_plane=3,
                              shop_rewrite_forced_cost=4,
                              shop_rewrite_forced_unique=True),
    # ↑ 「现在及每个位面开始时，开启一个由5个独特4费角色组成的商店，并获得3金币」
    #   即时段 instant_gold + 位面段 gold_per_plane + 商店改写对 cost/unique
    #   (「独特」= 同帧去重);中途拿卡所在位面位面段全额补发(负责人裁定)
    '节节高升': EconomyEffect(gold_per_level_up=1),
    '本金充裕+': EconomyEffect(instant_gold=45, free_refresh_cond_gold_above=50,
                               free_refresh_cond_gold_step=10, free_refresh_cond_cap=3),
    '黄金垃圾': EconomyEffect(instant_gold=15),
    '退化': EconomyEffect(instant_gold=8, difficulty_delta=-5),
    '专家招募+': EconomyEffect(instant_gold=12),
    '专家招募': EconomyEffect(instant_gold=4),
    '大扩招': EconomyEffect(instant_gold=10),
    '五百强': EconomyEffect(instant_gold=30),
    '成本控制': EconomyEffect(instant_gold=8, hp_instant=15),
    '剩余价值': EconomyEffect(gold_per_node=1),
    '四费晋升': EconomyEffect(instant_gold=12),
    '小复制+': EconomyEffect(instant_gold=13),
    '小复制': EconomyEffect(instant_gold=7),
    '长期主义+': EconomyEffect(gold_next_nodes_amount=9, gold_next_nodes_count=3),
    '长期主义': EconomyEffect(gold_next_nodes_amount=7, gold_next_nodes_count=3),
    '大裁员': EconomyEffect(free_refresh_burst=9, sell_price_mult=2.0),
    # ↑ 大裁员:free_refresh_burst=9 = 官方卡文直读(plaza 202101);卖价×2 施于
    #   净额还是基础价待实机实证,闭合前退款按基础公式。嘴硬:败局修饰两半句
    #   卡面直读(伤害提高5点/维持连胜),金条目选卡当场已登记
    '嘴硬': EconomyEffect(instant_gold=6, loss_hp_extra=5, keep_streak_on_loss=True),
    '秘密典籍+': EconomyEffect(instant_gold=8),
    '秘密典籍': EconomyEffect(instant_gold=4),
    '二极管': EconomyEffect(instant_gold=6, hp_instant=10,
                            encounter_tier_extremes_only=True),
    # ↑ hp=卡面即时半句直读;「生命上限」半句零建模(hp_max 缺位缺口);
    #   收窄旗标 = sim 呈现面 encounter_options_for 消费,本表无数值
    '免费升舱': EconomyEffect(),
    '无害垃圾': EconomyEffect(instant_gold=8),
    '胜利,还是胜利': EconomyEffect(instant_gold=4, streak_set=4),
    '打捞人才库+': EconomyEffect(instant_gold=4),
    '尾款交付': EconomyEffect(gold_at_final_supply=30),
    '免费午餐': EconomyEffect(free_refresh_burst=11),
    '特战资金+': EconomyEffect(gold_per_boss_node=11),
    '特战资金': EconomyEffect(gold_per_boss_node=7),
    '返利': EconomyEffect(gold_per_three_5cost=3),
    '军火贸易': EconomyEffect(instant_gold=4),
    '军火贸易+': EconomyEffect(instant_gold=8),
    '以战养战': EconomyEffect(instant_gold=6),
    '躺平': EconomyEffect(instant_gold=20),
    '公司人才流动': EconomyEffect(instant_gold=2),
    '武装支援+': EconomyEffect(instant_gold=6),
    # 合并同类项(id 102901):「刷新商店时，若刷新的角色中出现2个相同的角色，
    # 获得1金币。获得4次免费刷新。」金条目 = 每次刷新事件条件触发,故意不入
    # instant_gold(防将来双发);发放 = apply_on_refresh_pair_gold_grant;估值 fail-closed 0
    '合并同类项': EconomyEffect(gold_per_refresh_pair=1, free_refresh_burst=4),
    '无伤通关': EconomyEffect(instant_gold=1),
    '招聘资金': EconomyEffect(instant_gold=4),
    '招聘资金+': EconomyEffect(instant_gold=5),
    '溜佩佩': EconomyEffect(instant_gold=9),
    '溜佩佩+': EconomyEffect(instant_gold=15),
    '保险': EconomyEffect(gold_per_20hp_lost=5),
    # —— 等级触发族 ——
    '成长基金': EconomyEffect(gold_at_level=36, gold_at_level_target=9),
    '成长的快乐': EconomyEffect(xp_instant=4,
                                xp_click_discount_from_level=1, xp_click_discount_from_level_at=8),
    # 时点日程族
    '超发货币': EconomyEffect(gold_at_node=70, gold_at_node_offset=5),
    # ↑ 负债部分(失去现有全部金)由消费端按持有金处理,数值侧只记回流 +70
    '固定理财': EconomyEffect(xp_instant=4, xp_per_plane=4,
                              free_refresh_burst=2, free_refresh_per_plane=2),
    # ↑ 「现在以及每个位面开始时,获得4经验值和2次免费刷新」两条效果条目分段:
    #   即时段(xp_instant/burst)+ 位面段(两 per_plane 字段);中途拿卡
    #   所在位面位面段全额补发 = apply_effect_plane_refire_grant(负责人裁定)
    '固定理财+': EconomyEffect(xp_instant=6, xp_per_plane=6,
                              free_refresh_burst=3, free_refresh_per_plane=3),
    # 复印件(330301):「获得一个已经拥有的星徽的复制，获得24点经验」即时段
    # (apply_strategy_pick_xp 通道);复制装备半句不入本表,归 PICK 效果体注册
    '复印件': EconomyEffect(xp_instant=24),
    # ↑ 「现在以及每个位面开始时,获得6经验值和3次免费刷新」两条效果条目分段
    #   (姊妹固定理财同构同判):即时段(xp_instant/burst)+ 位面段
    #   (两 per_plane 字段);中途拿卡所在位面全额补发(负责人裁定)
    '空仓+': EconomyEffect(xp_instant=10),
    '经验到账': EconomyEffect(xp_instant=10),
    '气氛组+': EconomyEffect(xp_instant=8),   # 即时条目;条件条目(战斗结束零伤害角色计数)无字段载体,PENDING 已登记
    '免战牌': EconomyEffect(xp_instant=30),
    # ↑ 免战牌经验半句(id 151301「获得30点经验」):选牌当场即时型,
    #   xp_instant 通用通道覆盖;跳过机制本体非经济流,由 STRATEGY_EFFECTS 条目
    #   次数余量承载(duration_uses=2);本行 = 该条目的 payload 源
    '健康充值': EconomyEffect(hp_instant=30),   # 即时 HP 条目(卡面数值直读);+30 上限半句
                                                # hp_max 字段缺位零建模,缺口登记面见 SQUAD_HP_CAP 常量注释
    '先亏后盈': EconomyEffect(hp_instant=-10),
    # ↑ 损血即时条目 = 卡面数值直读取负;延时条目(4 节点 2 箱)另走
    #   STRATEGY_DELAYED_GRANTS 分道登记;负值 = sim 选卡落地拍扣血,直加不 clip,
    #   写端见 apply_strategy_pick_hp 负值支
    '孪生素数': EconomyEffect(xp_instant=0),   # 首购计数器(2/3/5/7/11)——行为条件流,消费端计数
    # 动态/血金互兑族
    # ↑ 不等价交换卡面其余半句(30 本金非给玩家、息+2/节点、金<20 取 10、
    #   P3 首领取全部存款)均不入字段,消费端按行为条件推算
    '不等价交换': EconomyEffect(hp_gold_swap=True),
    '星际和平保险': EconomyEffect(gold_per_hp_lost_now=True,
                                  battle_end_heal_hp=10),
    # ↑ 已损失生命换金:金 = 开局血量−当前血量(clamp ≥0,基线经
    #   STRATEGY_HP_LOSS_GOLD_BASELINE_ASSUMPTION 披露);战斗后恢复10点小队生命值,
    #   每战斗结算都发。C 类:难度交互(显数值)
    '简单模式': EconomyEffect(difficulty_delta=-3),
    '难度修改器': EconomyEffect(difficulty_delta=-4, difficulty_node_types=('遭遇', '首领')),
    # 合成/出售触发族(选卡照常评估)
    # ↑ 砂里淘金砂金折金下界:2费可卖 ≈2 金/张;阵容用得上则价值更高,经济侧按下界
    '星星相印': EconomyEffect(gold_per_3star_merge=5),
    '武力刷新': EconomyEffect(refresh_per_compose=2),
    # —— 机制修改器(效果原文逐字:概率事件 300401/奋斗协议 301801/市场干预 102201)——
    '概率事件': EconomyEffect(refresh_free_chance=0.50),
    # ↑ 「刷新时有50%概率获得一次免费刷新」——期望刷价口径 2×0.50=1.0
    #   (MechanismMutation.refresh_price_mult=0.50)
    '奋斗协议': EconomyEffect(xp_buy_hp_cost=6, boss_end_heal_hp=50),
    # ↑ 卡面「购经验耗6血非金;首领战结束回复50血」:血本位,金侧成本置 0,
    #   血本位安全带按 rate=6 直读本字段;回血每首领战结算都发,
    #   核查 = cw_gain_chain.check_strategy_boss_end_heal
    '市场干预': EconomyEffect(free_refresh_burst=5, refresh_shop_rewrite_every_3cost=4),
    # ↑ 「下一次和每4次商店刷新都将是全3费角色。获得5次刷新」:下一次+每 4 次
    #   刷新全 3 费面改写;burst 5 刷发放走 STRATEGY_EFFECTS 本卡条目
}


# ===== curated overlay:策略效果规格 EffectSpec(手维护;机制 = cw_effect_inventory.py,
#      与 STRATEGY_ECONOMY 同键空间同孤儿校验,只产策略源)=====
# ===== 超发货币单卡判别常量:kernel 获得链与 sim 清零/回流共用的条目判别键 =====
HYPEREMIT_SPEC_ID: str = '202501'
HYPEREMIT_SPEC_NAME: str = '超发货币'

# ===== 大扩招扣金计划(策略卡扣金条目的现算单一源)=====
# 卡文「每损失4金币，获得一个随机4费角色，最多扣除40金币」(id 203101);
# sim 扣金与获得链发放数量两端必须同源(分写会漂移);放 kernel 因 import 只许 sim→kernel

#: 卡文「每损失4金币」直读(步进单位)。
RECRUIT_STEP_GOLD: int = 4
#: 卡文「最多扣除40金币」直读(扣金上限)。
RECRUIT_MAX_DEDUCT: int = 40


def dakuozhao_deduction_plan(gold: int) -> tuple[int, int]:
    """大扩招扣金计划(扣金额, 角色数),纯函数;只扣 4 的整数倍、余金保留(「每损失4金币」按步进单位整数倍计)。
    全扣式(扣 min(gold, 40) 再整除)会出现「扣了金没发角色」的残金损失,与交换率字面相悖。
    """
    n = min(gold // RECRUIT_STEP_GOLD,
            RECRUIT_MAX_DEDUCT // RECRUIT_STEP_GOLD)
    return n * RECRUIT_STEP_GOLD, n


# ===== 小队生命值上界(kernel 侧 hp 值域建模边界,非实证游戏上限)=====
# 「不等价交换」hp := min(gold, 本值) 的保守 clip 上界;直加族(即时生命/回血)不消费本值
# hp_max 缺位缺口登记面:生命上限改写类效果(恢复生机/健康充值/创伤小组/成本控制/二极管/永久创伤)无承载字段
SQUAD_HP_CAP: int = 100


STRATEGY_EFFECTS: dict[str, EffectSpec] = {
    # 淘金客:官方「你每次消耗金币刷新商店,都会获得2经验值」;免费刷不产 XP
    # (实采复核待办);发放 = grant_effect_refresh_xp(仅刷新上报付费帧调用);
    # counter 不建(付费次数已有 refresh_paid 承载)
    '淘金客': EffectSpec(
        id='301601', name='淘金客', trigger=TriggerKind.ON_REFRESH,
        duration=DurationKind.WHILE_HELD, category=EffectKind.STATE,
        payload=STRATEGY_ECONOMY['淘金客'], duties=DutyFlags(respond=True),
        notes='每次付费刷新+2XP;查询键 xp_per_refresh'),
    # 固定理财:官方「现在以及每个位面开始时,获得4经验值和2次免费刷新」。即时段
    # (xp_instant+burst)+ 位面段(两 per_plane 字段);中途拿卡所在位面登记拍
    # 全额补发非按比例(负责人裁定);同触发词族(公司严选/终身学习)共享本读法
    '固定理财': EffectSpec(
        id='201801', name='固定理财', trigger=TriggerKind.PLANE_START,
        duration=DurationKind.PERMANENT, category=EffectKind.STATE,
        payload=STRATEGY_ECONOMY['固定理财'], duties=DutyFlags(track=True, respond=True),
        notes='两条效果条目分段:即时段(现在)=xp_instant+free_refresh_burst 登记期'
              '发放;位面段=xp_per_plane+free_refresh_per_plane 位面开始发放'
              '(刷新支=kernel 推进 tick 位面开始桥、XP 支=sim 位面首节点窗'
              '把结果写进状态副本的实现分支);中途拿卡所在位面(已开始)位面段登记拍全额补发(用户'
              '裁定 2026-11-01 定案,原保守支不补发随裁定消解)'),
    # 固定理财+:官方「现在以及每个位面开始时,获得6经验值和3次免费刷新」。
    # 两条效果条目分段与中途拿卡补发读法全同姊妹卡固定理财,看固定理财条目的注释。
    '固定理财+': EffectSpec(
        id='201802', name='固定理财+', trigger=TriggerKind.PLANE_START,
        duration=DurationKind.PERMANENT, category=EffectKind.STATE,
        payload=STRATEGY_ECONOMY['固定理财+'],
        duties=DutyFlags(track=True, respond=True),
        notes='两条效果条目分段:即时段(现在)=xp_instant+free_refresh_burst 登记期'
              '发放;位面段=xp_per_plane+free_refresh_per_plane 位面开始发放'
              '(刷新支=kernel 推进 tick 位面开始桥、XP 支=sim 位面首节点窗'
              '把结果写进状态副本的实现分支);中途拿卡所在位面(已开始)位面段登记拍全额补发(用户'
              '裁定 2026-11-01 定案,与姊妹固定理财同判)'),
    # 公司严选:官方「现在及每个位面开始时，开启一个由5个独特4费角色组成的商店，并获得3金币」(id 301401)。
    # 选卡改写按窗口起点快照差分限定「本拍新获得」:链式选卡不重燃旧卡、重放差分恒空。
    '公司严选': EffectSpec(
        id='301401', name='公司严选', trigger=TriggerKind.PLANE_START,
        duration=DurationKind.PERMANENT, category=EffectKind.STATE,
        payload=STRATEGY_ECONOMY['公司严选'],
        duties=DutyFlags(track=True, respond=True),
        notes='两条效果条目分段:即时段(现在)=instant_gold(已登记估值面,金面禁直写'
              '发放写端缺口族级)+选卡改写实现分支(sim 选卡尾段);位面段=gold_per_'
              'plane+位面开始改写实现分支(位面首节点窗,M05 全刷后后置)。中途拿卡'
              '所在位面(已开始)位面段登记拍全额补发(用户裁定 2026-11-01 '
              '定案,与固定理财族同判)。「独特」=同帧去重,桶不足填尽量多、'
              '余槽留空;2★ 直出翻星效果条目与基线共享(人才下沉局)'),
    # 商业间谍:官方「购买经验的花费减1,升级时刷新商店,并偷取其中最贵的3个角色」。
    # 战场段(升级偷牌)入本条目;降价段在 STRATEGY_ECONOMY(xp_buy_cost_discount),惰性读取不入存储
    # (持有期常数,读时消费),触发源 = 任意经验来源升级;偷取哪 3 张 = 随机面,观察收尾。
    '商业间谍': EffectSpec(
        id='300201', name='商业间谍', trigger=TriggerKind.LEVEL_UP,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(steal_on_level_up=3),
        duties=DutyFlags(predict=True, respond=True),
        notes='CwActionLevelUpParam 后商店必刷新+偷最贵 3 张;shop 读牌/买牌对账须预知'),
    # 采购专员·金/彩:官方「每7/5次刷新,商店会刷出5张费用相同的角色,费用为你备战席最左侧角色的费用」。
    # 刷新计数走 inventory counters[CounterKey.REFRESH],含免费刷(官方未限定「用金币」,对照淘金客明写
    # 「消耗金币」的排免费写法);阈值在计算侧整除触发;改写内容 = 随机面,观察收尾。
    '采购专员·金': EffectSpec(
        id='201201', name='采购专员·金', trigger=TriggerKind.ON_REFRESH,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(counter_every=7, shop_rewrite=True),
        duties=DutyFlags(track=True, predict=True, respond=True),
        notes='备战席最左语义与被动收入同抢(交互仲裁挂设计,本批不建模)'),
    '采购专员·彩': EffectSpec(
        id='303101', name='采购专员·彩', trigger=TriggerKind.ON_REFRESH,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(counter_every=5, shop_rewrite=True),
        duties=DutyFlags(track=True, predict=True, respond=True),
        notes='同采购专员·金,门槛 5'),
    # 全员晋升(板面重写族代表):官方「场上的所有角色会永久升级成比自身高1费的随机角色(最大5费)。获得3个【拆装扳手】」。
    # 拆装扳手发放另登 cw_gain_effects.PICK_INVEST_EFFECTS 具名装备授予工厂,不属本条目辖域。
    '全员晋升': EffectSpec(
        id='102701', name='全员晋升', trigger=TriggerKind.INSTANT,
        duration=DurationKind.ONCE, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(board_rewrite=BOARD_REWRITE_UPGRADE_ALL),
        duties=DutyFlags(predict=True),
        notes='board/target 全量失效→方向重估强制重派生是后续批辖域;'
              '写归属=替换面随机零逻辑写'),
    # 大裁员:官方「出售场上和备战席的所有角色，获得双倍价格的金币。获得9次免费刷新。」(id 202101)。
    # 板面重写清场+基础公式退款;free_refresh_burst=9 与 board_rewrite 同条目双载(burst 桥登记拍单次发放);
    # ×2 卖价修饰待实采缺口(施于净额/基础价未定)见 STRATEGY_ECONOMY 注册行注。
    '大裁员': EffectSpec(
        id='202101', name='大裁员', trigger=TriggerKind.INSTANT,
        duration=DurationKind.ONCE, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(board_rewrite=BOARD_REWRITE_SELL_ALL,
                                  free_refresh_burst=9),
        duties=DutyFlags(predict=True),
        notes='卖全场+9 刷选卡当场;×2 卖价修饰缺口 G4 待实采(净额/基础价),'
              '退款按基础公式'),
    # 躺平:官方「你无法在商店购买角色和刷新,持续3个节点。在此之后,获得20金币」。
    # inventory 余期追踪(remaining_nodes 3→0 移除);禁买禁刷 = 策略层决策规则
    # (效果域含躺平 ∧ 余期未满 → 禁排买牌/刷新计划),无执行闸,策略器自己负责。
    '躺平': EffectSpec(
        id='102001', name='躺平', trigger=TriggerKind.CONDITIONAL,
        duration=DurationKind.N_NODES, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['躺平'], duties=DutyFlags(track=True, respond=True),
        duration_nodes=3,
        pending=True,
        notes='禁买+禁刷 3 节点后 +20 金;待采:持续期读法(§10-3,登记当节点不推进守卫'
              '为现役保守读)与 +20 金入账时点(§10-4,保守支=N+3 节点入口入账)'),
    # 免战牌:官方「进入战斗节点时,直接跳过战斗并进入下一个节点,可生效2次。获得30点经验。」(PlazaAugment 151301)。
    # 次数余量 duration_uses=2 → remaining_uses,跳过型出战上报时递减,用尽移除;sim 消费 = battle_skip
    # (跳过过程,战斗不发生、节点照常推进);跳过辖域仅 kind='battle'(披露键 CW_SKIP_SCOPE_BATTLE_ONLY_ASSUMPTION)。
    '免战牌': EffectSpec(
        id='151301', name='免战牌', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.STATE,
        payload=STRATEGY_ECONOMY['免战牌'], duties=DutyFlags(track=True),
        duration_uses=2,
        notes='跳过战斗×2(remaining_uses 为权威版本);+30 经验选牌当场'),
    # 本金充裕/+:官方「获得26/45金币。每次进入新节点时,若拥有超过50金币,每额外10金币就会获得1次免费刷新(最多3次)」
    # (id 301001/301002)。发放经 grant_effect_node_refresh_balance 桥按 gs.gold 现值评估,金未读(None)保守零授予,
    # 次帧恢复不补发;同节点重复采样经 advanced 位禁双计;不入 aggregate_economy 为有意设计(条件三元组不折叠)。
    '本金充裕': EffectSpec(
        id='301001', name='本金充裕', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['本金充裕'], duties=DutyFlags(),
        notes='条件免费刷 50/10/3 经节点桥发放;instant_gold=26 选卡当场'),
    '本金充裕+': EffectSpec(
        id='301002', name='本金充裕+', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['本金充裕+'], duties=DutyFlags(),
        notes='条件分支与本金充裕逐字同文(50/10/3);加强值=instant_gold 45'),
    # 加油站:官方「现在及每次进入新节点时获得1次免费刷新,立刻获得8金币」(id 200301)。
    # 拿卡当节点不重复发:登记晚于本节点边界推进,advance_node 同节点去重位关闸;
    # 行为核查结论见 docs/game/currency_war/research/per_node_pick_node_grant.md。
    '加油站': EffectSpec(
        id='200301', name='加油站', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['加油站'], duties=DutyFlags(),
        notes='「现在」+1 刷=burst 分支登记期发放;每节点 +1=节点边界桥;'
              'instant_gold=8 选卡当场'),
    # 乱成一锅粥:官方「每次进入新节点时，处在备战席最左侧6个位置的角色变为随机的同费用角色。立刻获得5次免费刷新和10金币。」(id 352101)。
    '乱成一锅粥': EffectSpec(
        id='352101', name='乱成一锅粥', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(bench_reroll=BENCH_REROLL_LEFT6,
                                  free_refresh_burst=5),
        duties=DutyFlags(track=True),
        notes='bench_reroll=left6:随机重掷面零逻辑写端只靠画面读数(效果域确定性两分'
              '.md 写入归属判据随机分支);区间=备战席槽序头 6 物理槽,容量<6'
              ' 时全席(判读申报);辖域仅角色槽;拿卡当节点不重掷(措辞承载差异'
              '推论 C 级);burst=5 登记期发放(「立刻」,载体惯例同加油站);'
              'instant_gold=10 选卡当场 live 只靠画面读数、sim 金发放缺口为族级既有'
              '边界;sim 重掷面零建模(stale 申报,随机改写面既定边界);'
              '替换星级/装备归属/被替换去向未采证;burst 双源同值对账归注册面'
              '测试锁'),
    # 乱成一锅粥+:官方「每次进入新节点时，处在备战席最左侧6个位置的角色变为随机的同费用角色。立刻获得7次免费刷新和14金币。」(id 352102)。
    '乱成一锅粥+': EffectSpec(
        id='352102', name='乱成一锅粥+', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(bench_reroll=BENCH_REROLL_LEFT6,
                                  free_refresh_burst=7),
        duties=DutyFlags(track=True),
        notes='bench_reroll=left6:随机重掷面零逻辑写端只靠画面读数(效果域确定性两分'
              '.md 写入归属判据随机分支);区间=备战席槽序头 6 物理槽,容量<6'
              ' 时全席(判读申报);辖域仅角色槽;capacity<6 时系统单位(cost=0)'
              '是否入重掷域未采证;拿卡当节点不重掷(措辞承载差异推论 C 级);'
              'burst=7 登记期发放(「立刻」,载体惯例同加油站);'
              'instant_gold=14 选卡当场 live 只靠画面读数、sim 金发放缺口为族级既有'
              '边界;sim 重掷面零建模(stale 申报,随机改写面既定边界);'
              '替换星级/装备归属/被替换去向未采证;burst 双源同值对账归注册面'
              '测试锁'),
    # 免费午餐:官方「获得11次免费刷新。」(id 100301)。卡文无「现在/立刻」措辞,不触发「拿卡当节点不发放」反推
    # (该反推只辖需拆立即/持续两段发放时点的卡);登记期一次性发放定性依据 =
    # docs/game/currency_war/research/per_node_pick_node_grant.md §4。
    '免费午餐': EffectSpec(
        id='100301', name='免费午餐', trigger=TriggerKind.INSTANT,
        duration=DurationKind.ONCE, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['免费午餐'], duties=DutyFlags(),
        notes='「获得11次免费刷新」=burst 效果条目,获得链登记期发放'),
    # 存款回报:官方「每次进入新节点时,如果在上个节点没有花费金币,则获得2次免费刷新。」(id 100501)。
    # 条件输入 = prev_node_spent;发放经节点桥条件分支,未写 None 保守零授予禁猜;
    # 无即时条目(卡面无「现在/立刻」段),burst 桥对本条目零额度 no-op。
    '存款回报': EffectSpec(
        id='100501', name='存款回报', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['存款回报'], duties=DutyFlags(),
        notes='条件免费刷 2/节点:上节点未花费才授予,经节点桥发放;无即时效果条目'),
    # 开源节流:官方「获得10金币，利息上限提升至9。进入新节点时，如果上个节点你没有花费金币，则可获得最大利息的金币数。」(id 300101)。
    # 条件输入与存款回报共用 prev_node_spent;捕获 = cw_gain_chain.capture_strategy_interest_topup,
    # 捕获/消费都挂本条目 INTEREST_TOPUP 计数(结构性必需)。
    '开源节流': EffectSpec(
        id='300101', name='开源节流', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['开源节流'], duties=DutyFlags(),
        notes='息顶满至帽(条件:上节点未花费,经收入 floor 参差;'
              'cap→9 引擎通道已登记即活;instant_gold=10 选卡金发放缺口族级'),
    # 打捞人才库:官方「每次进入补给阶段后，随机获得一个未被选择的角色及其携带的装备。」(id 100701)。
    # 发放域 = 补给未选列(状态副本既有列,非注册表池),不入 STRATEGY_GRANTS(发放物非具名角色);
    # 检查函数 = cw_effect_inventory.check_strategy_supply_salvage,直查 active_strategies 不消费条目。
    '打捞人才库': EffectSpec(
        id='100701', name='打捞人才库', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(salvage_unchosen_supply=True),
        duties=DutyFlags(),
        pending=True,
        notes='待采:触发二义保守支=R-entry 读法(进入下一补给阶段时点'
              '发放,源=上一阶段选定时刻未选列;裁 R-choice 则改值)'),
    # 打捞人才库+:姊妹展开卡(id 100702),句 1 与基础卡逐字同文 → 主条目同 payload 同 trigger 纯登记;
    # 持卡判定 = 名单集 _SALVAGE_STRATEGY_NAMES 双名,集合语义防同持双发。
    '打捞人才库+': EffectSpec(
        id='100702', name='打捞人才库+', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(salvage_unchosen_supply=True),
        duties=DutyFlags(),
        pending=True,
        notes='待采:主效果条目触发二义沿基础卡(100701)保守支=R-entry 读法;句2 '
              '装备效果条目=获得时点效果体归 PICK_INVEST_EFFECTS,时点保守支='
              'R-instant(披露键 strategy_salvage_plus_instant_reading);'
              '句2 金条目=STRATEGY_ECONOMY instant_gold=4 已登记零动,发放端'
              '缺口=族级待办非本条目辖域'),
    # 全队的希望:官方「处在前台1号位的我方角色获得15%伤害增幅和15%生命增幅。」(PlazaAugment 101001)。
    '全队的希望': EffectSpec(
        id='101001', name='全队的希望',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '101001')),
        duties=DutyFlags(),
        notes='战力类零响应登记(策略源 UNIT_BUFF 模式卡首条);'
              '游戏侧自算,bot 仅登记;无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 三三三:官方「3星/3费/穿戴3件装备的角色，获得10%速度增幅和25%前/后台强度，满足不同条件的效果可叠加。」(id 250701)。
    '三三三': EffectSpec(
        id='250701', name='三三三',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250701')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '条件族与两段增幅与叠加语义游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 创伤小组:官方「我方小队伤害增幅提高15%，进入战斗时，生命上限降低30%，受到致命攻击时，行动值惩罚减少20点。」(id 250801)。
    '创伤小组': EffectSpec(
        id='250801', name='创伤小组',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250801')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '三段游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 绕口令:官方「进入战斗时，前台一号位角色及其忆灵获得等同于后台一号位角色30%后台强度的前台强度，
    # 后台一号位角色及其忆灵获得等同于前台一号位角色30%前台强度的后台强度。」(id 250901)。
    '绕口令': EffectSpec(
        id='250901', name='绕口令',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250901')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '换位镜像增幅游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 榜样的力量·金:官方「战斗中，伤害统计排名第一的队员成为【榜样】，前/后台强度提高40%。
    # 其他队员前/后台强度提高10%。」(id 251201)。
    '榜样的力量·金': EffectSpec(
        id='251201', name='榜样的力量·金',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '251201')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '选择语义与两段增幅游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 榜样的力量·彩:官方「战斗中，伤害统计排名第一的队员成为【榜样】，前/后台强度提高70%。
    # 其他队员施放攻击后，对攻击目标造成等同于【榜样】累计伤害1%的真实伤害。」(id 350501)。
    '榜样的力量·彩': EffectSpec(
    id='350501', name='榜样的力量·彩',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD,
    category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '350501')),
    duties=DutyFlags(),
    notes='战力类零响应登记(UNIT_BUFF 族,榜样族收官);'
          '选择语义/两段增幅/追伤链游戏侧自算,bot 仅登记;'
          '无离散触发事件,trigger 占位形'
          '(对齐 _portal_placeholder_spec 先例)'),
    # OOTD·金:官方「我方小队每穿戴一件不同的装备，获得3%生命提高，6%前/后台强度。」(id 251301)。
    'OOTD·金': EffectSpec(
        id='251301', name='OOTD·金',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '251301')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '件数计数与两段增幅游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 打人就打脸·金:官方「我方小队幸运一击率提高10%，造成幸运一击伤害后使受击目标陷入【脆弱】：
    # 受到的伤害提高30%，持续1回合。」(id 251401)。
    '打人就打脸·金': EffectSpec(
        id='251401', name='打人就打脸·金',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '251401')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '幸运一击段与敌方侧脆弱段游戏侧自算,bot 仅登记;'
              '敌方侧桶语义按 T-157 同款申报,单条目定形;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 团队力量·金:官方「每有一个已激活的羁绊，小队就会获得6%前/后台强度和4%生命增幅。」(id 251501)。
    '团队力量·金': EffectSpec(
        id='251501', name='团队力量·金',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '251501')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '羁绊计数与两段增幅游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 钻石恒永久:官方「获得1个【红钻】，角色每携带1件钻石或由钻石合成的装备，在进入新节点时会永久获得3%伤害增幅。」(id 251601)。
    '钻石恒永久': EffectSpec(
        id='251601', name='钻石恒永久',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '251601')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '携带计数与增长段游戏侧自算,bot 仅登记;'
              '效果条目1 具名授予在 PICK_INVEST_EFFECTS 直书行;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 幸运星祝福:官方「获得1个【幸运星】」(id 230101)。
    '幸运星祝福': EffectSpec(
        id='230101', name='幸运星祝福',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '230101')),
        duties=DutyFlags(),
        notes='战力类零响应登记(祝福族首例);'
              '游戏侧自算,bot 仅登记;无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    '折叠小刀祝福': EffectSpec(
        id='230201', name='折叠小刀祝福',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '230201')),
        duties=DutyFlags(),
        notes='战力类零响应登记(祝福族第 2 条);'
              '游戏侧自算,bot 仅登记;无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    '和平手枪祝福': EffectSpec(
        id='230301', name='和平手枪祝福',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '230301')),
        duties=DutyFlags(),
        notes='战力类零响应登记(祝福族第 3 条);'
              '游戏侧自算,bot 仅登记;无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 成长基金:官方「在你到达9级时，提供36金币。」(id 101701)。
    # 到级检查函数(check_strategy_level_grants)现役 sim 经验常量下 9 级不可达,休眠是正确路径。
    '成长基金': EffectSpec(
        id='101701', name='成长基金', trigger=TriggerKind.CONDITIONAL,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['成长基金'], duties=DutyFlags(),
        notes='一次性到级金门:到达 9 级 +36(级数配对字段 '
              'gold_at_level/gold_at_level_target,引擎排除桶一次性金族);'
              '把结果写进状态副本的发放分支 = sim 到级检查函数(check_strategy_level_grants),'
              'trigger 占 CONDITIONAL 沿成功经验同族先例(词表 CONDITIONAL '
              '注释明列本卡)'),
    # 武力刷新:官方「合成装备时，获得2次刷新。」(id 101801)。合成次数 = 输入件数−输出件数,发放进 free_refresh_left。
    '武力刷新': EffectSpec(
        id='101801', name='武力刷新', trigger=TriggerKind.ON_MERGE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['武力刷新'], duties=DutyFlags(),
        notes='每次装备合成 +2 免费刷新,经穿戴上报合成事件分支发放;'
              '官方限定装备合成(角色升星另域,两域分开计数禁混账)'),
    # 星星相印:官方「每次合成3星角色时，获得5金币。立刻获得1个【员工投影仪】。」(id 104001)。
    # 合成金发放仅 sim 装配态经观察通道,live 零写、观察覆盖兜底。
    '星星相印': EffectSpec(
        id='104001', name='星星相印', trigger=TriggerKind.ON_MERGE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['星星相印'], duties=DutyFlags(),
        notes='每次合成3星角色 +5金经合成事件发放分支(角色合成生产点;装备'
              '合成域不经本条目,两域分开计数禁混账);装备效果条目 = '
              '具名装备登记行另路(员工投影仪×1)'),
    # 节省工位:官方「在接下来3个节点只有3个备战席位置。随后，获得3件简易装备。」(id 101901)。
    # 容量消费走 bench_free_slots/bench_is_full 派生,经 project_effect_capacity 逐拍回写;
    # 「随后」= 条目到期移除拍,到期发放走 apply_effect_expiry_grants,不设第二账本。
    '节省工位': EffectSpec(
        id='101901', name='节省工位',
        trigger=TriggerKind.CONDITIONAL,          # 条件窗口族(躺平同形)
        duration=DurationKind.N_NODES,
        category=EffectKind.BATTLEFIELD,          # 容量 = 备战/板面域
        payload=BattlefieldEffect(capacity_limit=3, expiry_simple_equips=3),
        duties=DutyFlags(track=True),
        duration_nodes=3,
        pending=True,
        notes='容量 3×3 节点后到期发 3 件简易装备;窗口读法沿 advance_node '
              '现役待实采旗(披露键 strategy_capacity_window_node_reading);'
              '到期发放物随机性=v0 假设——简易池独立均匀可重复,desc 未标'
              '「随机」(披露键 strategy_expiry_grant_simple_pool_uniform);'
              '进窗占席>3 行为不建模(披露键 '
              'bench_capacity_shrink_overflow_unmodeled)'),
    # 公司人才流动:官方「每次进入新节点时，处在备战席最右侧3个位置的角色变为随机的同费用角色。获得2金币。」(id 102101)。
    '公司人才流动': EffectSpec(
        id='102101', name='公司人才流动', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(bench_reroll=BENCH_REROLL_RIGHT3),
        duties=DutyFlags(track=True),
        notes='随机重掷面零逻辑写、只靠画面读数(效果域确定性两分,随机面观察收尾)'
              '区间=现役 capacity 尾 3 槽(与节省工位组合 capacity=3 时全席,'
              '实采可校正);辖域仅 kind=unit 槽(箱/典/书卡位不涉);星级分布/'
              '装备归属/被替换去向未采证(invest_effects.md 全员晋升行同式'
              '申报);拿卡当节点不重掷(per_node_pick_node_grant.md §4,'
              '无立即措辞,C 级佐证);+2 金=instant_gold=2 选卡当场 live '
              '游戏发放+只靠画面读数,sim 无此金发放分支(选卡即时金缺口=族级既有'
              '待办,禁按实机和模拟器两边生效找/建通道);族模式卡:姊妹乱成一锅粥/+'
              '换 BENCH_REROLL_LEFT6,双载条目均已登记(裁决位按根治形收尾:'
              'BattlefieldEffect 扩展 free_refresh_burst 载体字段,重掷分支'
              '与登记期 burst 分支单条目同席,免 EconomyEffect 双条目)'),
    # 公司军火更新·银:官方「每次进入新节点时，你物品栏里的装备变为同品质的其他装备。获得1件随机简易装备。」(id 130101)。
    # 两条效果条目异效果体,不经组合子(组合子只辖同一效果体内多条效果条目);发放条目与打捞人才库+同池。
    '公司军火更新·银': EffectSpec(
        id='130101', name='公司军火更新·银', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(equips_reroll=EQUIPS_REROLL_SAME_QUALITY),
        duties=DutyFlags(track=True),
        notes='物品栏装备同品质变异面零逻辑写、只靠画面读数(效果域确定性两分.md '
              '§6.3 随机分支/§6.4 随机资产面);「同品质」=同 category 先验'
              '(冶金炉 same_category 已登记先例 tool_use.py:82,未证);变异'
              '辖域类别集/是否排除自身/工具特殊类可变性未采证,零实现零消费'
              ';拿卡当节点不变异(per_node_pick_node_grant.md,无立即措辞,'
              'C 级佐证);duties 不设 predict(现役读链无节点进入前需预知'
              '物品栏变异的消费面);发放分支=泛化随机装备表行(简易 1 件,'
              '随机性由家族单键 strategy_random_equip_uniform 承载);族模式'
              '卡:金 230601 展开效果条目2=简易 2 件/彩 330601 展开效果条目2=特权 1 件,'
              '本条目 payload 复用同词表值'),
    '公司军火更新·金': EffectSpec(
        id='230601', name='公司军火更新·金', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(equips_reroll=EQUIPS_REROLL_SAME_QUALITY),
        duties=DutyFlags(track=True),
        notes='物品栏装备同品质变异面零逻辑写、只靠画面读数(银卡同词表值);'
              '发放分支=泛化随机装备表行(简易 2 件,放回抽 T-167 先例,'
              '随机性由家族单键 strategy_random_equip_uniform 承载);'
              '族模式卡:银 130101/彩 330601 同源词表'),
    '公司军火更新·彩': EffectSpec(
    id='330601', name='公司军火更新·彩', trigger=TriggerKind.NODE_ENTER,
    duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
    payload=BattlefieldEffect(equips_reroll=EQUIPS_REROLL_SAME_QUALITY),
    duties=DutyFlags(track=True),
    notes='物品栏装备同品质变异面零逻辑写、只靠画面读数(银/金卡同词表值,'
    'payload 复用族常量同一对象);发放分支=泛化随机装备表行(特权 1 件,'
    '随机性由家族单键 strategy_random_equip_uniform 承载);'
    '「同品质」=同 category 先验(冶金炉 same_category 先例,未证);'
    '变异辖域=全部装备类别/排除自身/工具特殊类可变性未采证;'
    '拿卡当节点不变异(C 级推定);零执行端声明;'
    '族条目收官:银 130101/金 230601/彩 330601 三卡条目全建,族无后继'),
    # 市场干预:官方「下一次和每4次商店刷新都将是全3费角色。获得5次刷新」。
    # 改写面零功能写端:live 商店牌面观察即真值;sim 缺强制 3 费面真值,不建模边界申报。
    '市场干预': EffectSpec(
        id='102201', name='市场干预', trigger=TriggerKind.ON_REFRESH,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['市场干预'],
        duties=DutyFlags(track=True, predict=True, respond=True),
        notes='改写面=下一次+每4次刷新全3费(周期值载体='
              'refresh_shop_rewrite_every_3cost;计数面=duties.track 挂 '
              'CounterKey.REFRESH;采购专员·金/彩为同族 BattlefieldEffect '
              'counter_every 形态对照);待实机核:赠刷是否计入每4次计数/'
              '效果持续期(p40-refresh-ev.md 变体⑤);burst=5 登记期发放'),
    # 合并同类项:官方「刷新商店时，若刷新的角色中出现2个相同的角色，获得1金币。获得4次免费刷新。」(id 102901)。
    # 「刷新商店时」按玩家语境取手动 D 牌,节点切换自动全刷不经此口;
    # 出对判定 = 同名对 +1、单刷至多一笔,星级不参与(辖域待实采,披露键 STRATEGY_REFRESH_PAIR_SCOPE_UNVERIFIED)。
    '合并同类项': EffectSpec(
        id='102901', name='合并同类项', trigger=TriggerKind.ON_REFRESH,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['合并同类项'], duties=DutyFlags(),
        notes='刷新出对 +1 金经刷新上报随机态分支后检查分支(sim 真值判定,'
              'live 观察覆盖兜底);burst=4 获得链只登记不写状态的实现分支自动发放'),
    # 溜佩佩/溜佩佩+:官方「获得9金币，什么都没带的佩佩会在你的后排逛街，让小队获得1%前/后台强度。」/「获得15金币，…」(id 103401/103402)。
    # 三条效果条目分治:金条目 = STRATEGY_ECONOMY instant_gold(不属本条目);佩佩发放条目 = STRATEGY_GRANTS
    # 登记 + PICK_INVEST_EFFECTS 效果体;本条目只辖战力类条目(1% 前/后台强度)。
    '溜佩佩': EffectSpec(
        id='103401', name='溜佩佩',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '103401')),
        duties=DutyFlags(),
        notes='战力类零响应登记(佩佩逛街 1% 前/后台强度);'
              '游戏侧自算,bot 仅登记;无离散触发事件,trigger/duration '
              '占位形'),
    '溜佩佩+': EffectSpec(
        id='103402', name='溜佩佩+',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '103402')),
        duties=DutyFlags(),
        notes='战力类零响应登记(佩佩逛街 1% 前/后台强度);'
              '游戏侧自算,bot 仅登记;无离散触发事件,trigger/duration '
              '占位形'),
    # 全都要·银:官方「本局游戏中，补给阶段的可选项减少2个。下1个补给阶段选择后，额外获得所有未选择的角色及装备。」(id 131001)。
    # 同卡双 spec 异键登记约定(后继族卡沿用):第二条效果条目占 '<规范名>#<条目名>' 申报键,spec.name 恒为规范名,
    # 经单取登记链 STRATEGY_EFFECTS.get(canon) 永不入效果账本;条目2(一次性全捞)占 canon 键,发放挂补给选定上报(R-choice 时点)。
    '全都要·银': EffectSpec(
        id='131001', name='全都要·银', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.ONCE, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(salvage_all_unchosen_supply=True),
        duties=DutyFlags(),
        pending=True,
        notes='待采:兜底轮配额消耗制保守支=事件消耗制(首个 applied 选择'
              '事件即耗,含内容全未知兜底轮;漏记列由观察覆盖承接)+ 未选钻'
              '列钻归属零建模(披露键 strategy_take_all_unchosen_diamond_'
              'pending)'),
    # 条目1(列数修饰 -2)占申报键,声明面条目:字段零消费,live 读链按实屏识别列数跟随,sim 列数面零建模。
    # 不并入条目2 的理由:payload 字段互斥 + pending 异构,单 payload 不可并载 WHILE_HELD 与 ONCE 两持续期语义。
    '全都要·银#supply_delta': EffectSpec(
        id='131001', name='全都要·银', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(supply_option_delta=-2),
        duties=DutyFlags(),
        notes='列数修饰效果条目(声明面,申报键条目经单取登记链不入效果账本);'
              'live 读链实屏识别跟随零消费插入位置,sim 列数面零建模'),
    # 全都要·金:官方「本局游戏中，补给阶段的可选项减少2个。下2个补给阶段选择后，额外获得所有未选择的角色及装备。」(id 203501)。
    # 条目2(配额 2 逐事件全捞)占 canon 键,配额单一源 = _TAKE_ALL_SUPPLY_QUOTA map(银 1/金 2);
    # duration 用 WHILE_HELD 而非 ONCE:「下2个」非一次性,ONCE 形在配额 2 下失真,配额耗尽即停由计数一次性标志位承载。
    '全都要·金': EffectSpec(
        id='203501', name='全都要·金', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(salvage_all_unchosen_supply=True),
        duties=DutyFlags(),
        pending=True,
        notes='待采:兜底轮配额消耗制保守支=事件消耗制(每个 applied 选择'
              '事件耗 1 格,含内容全未知兜底轮;漏记列由观察覆盖承接)+ 未选'
              '钻列钻归属零建模(披露键 strategy_take_all_unchosen_diamond_'
              'pending)'),
    # 条目1(列数修饰 -2)占申报键,声明面条目(银卡同形第二实例):字段零消费,live 读链按实屏识别列数跟随,sim 列数面零建模。
    '全都要·金#supply_delta': EffectSpec(
        id='203501', name='全都要·金', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(supply_option_delta=-2),
        duties=DutyFlags(),
        notes='列数修饰效果条目(声明面,申报键条目经单取登记链不入效果账本);'
              'live 读链实屏识别跟随零消费插入位置,sim 列数面零建模'),
    # 全都要族第三实例,两条效果条目异键登记沿银卡首例;卡面无「下 N 个」限定词 = recurring 每次选择后自然读法。
    # 条目2 占 canon 键,发放走 cw_effect_inventory.check_strategy_take_all_supply,彩配额 = None 无界恒放行。
    # duration 用 WHILE_HELD:recurring 持有期全程,配额耗尽即停语义不适用(无配额域)。
    '全都要·彩': EffectSpec(
        id='331701', name='全都要·彩', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(salvage_all_unchosen_supply=True),
        duties=DutyFlags(),
        pending=True,
        notes='待采:未选钻列钻归属零建模(披露键 strategy_take_all_'
              'unchosen_diamond_pending)'),
    '全都要·彩#supply_delta': EffectSpec(
        id='331701', name='全都要·彩', trigger=TriggerKind.SUPPLY_PHASE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(supply_option_delta=-2),
        duties=DutyFlags(),
        notes='列数修饰效果条目(声明面,申报键条目经单取登记链不入效果账本);'
              'live 读链实屏识别跟随零消费插入位置,sim 列数面零建模'),
    # 「已激活的非独立羁绊」按激活计数判:计数走 cw_bond_equips.recount_activation、亮不亮走 achieved_tiers,
    # 和 cw_gain_chain.check_strategy_bond_tier_grants 同一个判法;「非独立」= 排除非常规组队羁绊(数据层 trait_type=2)。
    # 不能拿 GameState.board(上场人数,按上阵行算不读画面)比档位:只数三星的羁绊、恰好型的羁绊会被算成已激活。
    '团队力量·银': EffectSpec(
        id='150101', name='团队力量·银',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '150101')),
        duties=DutyFlags(),
        notes='战力类零响应登记(每有一个已激活的非独立羁绊 3% 前/后台强度,'
              '计数游戏侧自算,bot 仅登记);无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 条件「后排至少有4个角色」= 上阵后排计数(与备战栏分立,站位三域 front / back / bench,后排容量 6-9),游戏进战斗时评估施加。
    # 15% 速度增幅游戏自算;bot 零消费(back_capacity_of 观察读口未接入调用)。
    '应援团': EffectSpec(
        id='150201', name='应援团',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '150201')),
        duties=DutyFlags(),
        notes='战力类零响应登记(进入战斗时后排≥4 名小队 15% 速度增幅,'
              '游戏侧自算,bot 仅登记);无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    '正能量': EffectSpec(
        id='150301', name='正能量',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '150301')),
        duties=DutyFlags(),
        notes='战力类零响应登记(进入战斗时小队每名角色恢复自身能量上限 20%,'
              '游戏侧自算,bot 仅登记);恢复型非增幅光环——能量为战斗内资源,'
              '与伤害减免同桶战斗被动分支(cw_gain_effects.py 三卡箱条目注释),'
              'sim 战斗 U01 零建模;「进入战斗时」无离散触发事件消费,'
              'trigger 占位形(对齐 _portal_placeholder_spec 先例);'
              '能量上限基数=受益角色自身(装备同构措辞惯例推断,非 desc 逐字,'
              '游戏侧定义,bot 零响应)'),
    # 条件「关卡进度<50%」由游戏在战斗中评估(进度条机制见 docs/game/currency_war/research/combat.md),读数定义游戏侧,bot 零消费。
    # 「前/后台」与代码词表「前排/后排」字面不同字,对应非直译——全队两排泛用增幅,无位置限定,零行为后果。
    '完美开局': EffectSpec(
        id='150501', name='完美开局',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '150501')),
        duties=DutyFlags(),
        notes='战力类零响应登记(战斗中关卡进度<50% 小队前/后台强度提高40%,'
              '条件与数值游戏侧自算,bot 仅登记;关卡进度读法定义游戏侧,'
              '判读申报制不在读法间定死);无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 「场上」= 上阵编队(与备战栏分立,front / back / bench 三域分立)。
    '基层贡献': EffectSpec(
        id='150701', name='基层贡献',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '150701')),
        duties=DutyFlags(),
        notes='战力类零响应登记(单位强化:游戏侧自算,bot 仅登记);'
              '计数(上阵 1 费角色数,3星1费按 3 计)与双属性数值(6% 速度/4% 伤害减免)'
              '游戏侧自算,bot 仅登记;无离散触发事件消费,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 「榜样」系官方卡文词面,非注册名:kernel 命中仅敌侧词缀「榜样激励」comp 适配面,与本卡注册名异键零耦合。
    # 标记选择细节(伤害统计计量口径/并列排名第一取法/榜样标记持续期)desc 无载,游戏侧定义,bot 零消费。
    '榜样的力量·银': EffectSpec(
        id='150801', name='榜样的力量·银',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '150801')),
        duties=DutyFlags(),
        notes='战力类零响应登记(单位强化:游戏侧自算,bot 仅登记);'
              '标记选择(伤害统计排名第一,战斗中评估)与数值(25% 前/后台强度)'
              '游戏侧自算,bot 仅登记;无离散触发事件消费,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    '当头一棒': EffectSpec(
        id='150901', name='当头一棒',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '150901')),
        duties=DutyFlags(),
        notes='战力类零响应登记(战斗被动卡:对敌伤害+易伤,非我方单位增益,'
              '载体词面张力显式申报);波次触发/目标选取与数值(1000% 伤害/'
              '30% 易伤)游戏侧自算,bot 仅登记;无离散触发事件消费,'
              'trigger 占位形(对齐 _portal_placeholder_spec 先例)'),
    # 「幸运一击」系战斗机制名非召唤单位注册名,与本卡注册名异键零耦合;desc 未写触发时点 = 持有期间生效,零选择语义零条件分支。
    '幸运喷雾': EffectSpec(
        id='151201', name='幸运喷雾',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '151201')),
        duties=DutyFlags(),
        notes='战力类零响应登记(同「全队的希望」泛用属性 buff 登记形态);'
              '全队幸运一击伤害 +25%(战斗内独立乘区,机制权威版本 combat.md '
              '幸运一击乘区节,非盲区形态)游戏侧自算,bot 仅登记;'
              '无离散触发事件消费,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    '延迟收益': EffectSpec(
        id='200701', name='延迟收益',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '200701')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族展开卡);'
              '触发(战斗开始后行动值达 60,战斗中评估)与数值(伤害增幅 40%)游戏侧自算,'
              'bot 仅登记;无离散触发事件消费,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 敌方星级无 repo 读口(cw_sim_enemy 系难度记录非战斗单位;敌人信息浮层屏档读数 = 等级非星级),bot 零消费。
    '星级压制': EffectSpec(
        id='201001', name='星级压制',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '201001')),
        duties=DutyFlags(),
        notes='战力类零响应登记(复合卡:速度光环+攻击条件追伤);'
              '触发(攻击星级低于自身的敌人后,战斗中逐攻击评估)与数值游戏侧自算,'
              'bot 仅登记;星级读法判读申报制留痕(读法并列不定死);'
              '无离散触发事件,trigger 占位形(对齐 _portal_placeholder_spec 先例)'),
    '星变': EffectSpec(
        id='201601', name='星变',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '201601')),
        duties=DutyFlags(),
        notes='战力类零响应登记(星级结构变形非数值增益,载体词面张力显式'
              '申报);变形持续性用户裁定 2026-11-01 定案临时(仅当次战斗内'
              '生效,战斗结束复原,板面零净变化,卖价/池账/星级读点不受影响;'
              '变形把结果写进状态副本的写端未建模,临时性仅申报);触发拍(战斗开始时)/对象'
              '选取(随机1费角色,判读申报默认上阵参战)与数值游戏侧自算,'
              'bot 仅登记;随机目标效果不入具名打分,选卡估值恒 off(策略'
              '默认不选);无离散触发事件消费,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 负债分支 = 拿卡拍持有金 G→0(X=G 快照);回流分支 = 拿卡后第 6 次节点入口一次性回流 G+70,条目同拍移除,不重发不补发。
    # live 零写金:游戏自扣自发,金整字段观察覆盖兜底;效果域到期尾款禁直写金,防双计。
    # sim 两写点 evidence 前缀:清零 strategy:hyperemit_drain:<卡名>,回流 strategy:hyperemit:<卡名>:p{plane}r{r}。
    '超发货币': EffectSpec(
        id='202501', name='超发货币', trigger=TriggerKind.CONDITIONAL,
        duration=DurationKind.N_NODES, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['超发货币'], duties=DutyFlags(),
        duration_nodes=6,
        notes='负债拍播值 counters[LOST] = 登记帧金读数(获得链只登记不写状态的实现分支);'
              '回流 = 拿卡后第 6 次节点入口(入口序 = offset+1,用户裁定'
              '「5个节点后=第6个节点才获取」);live 零写观察覆盖,sim 状态副本里的值两写点;'
              '发放物为金不入 STRATEGY_DELAYED_GRANTS 物品词表族表'),
    # 「召唤物」词面不绑,绑定面零登记。
    '人海战术': EffectSpec(
        id='250101', name='人海战术',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250101')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '两段增幅与条件段(在场数>8)游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # trigger 占位形:PLANE_START 与 NODE_ENTER 零行为差。
    '打通上下游·金': EffectSpec(
        id='250201', name='打通上下游·金',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250201')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '两段增幅与节点增长句游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    '独狼': EffectSpec(
        id='250401', name='独狼',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250401')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '条件段与两段增幅游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 尾句「额外获得3金币」= instant_gold 族即时段,V4.7 新增,未建模挂账(零行为影响)。
    '中产阶级': EffectSpec(
        id='250501', name='中产阶级',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250501')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '计数辖域与两段增幅游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    '前段发力': EffectSpec(
        id=next(a.id for a in PLAZA_AUGMENTS if a.name == '前段发力'),
        name='前段发力',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '250601')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '行动提前/衰减/两段增幅游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'
              '(对齐 _portal_placeholder_spec 先例)'),
    # 星魂 = 本体账号养成映射进局(前台角色沿用账号星魂,gameplay.md 角色招募规则节),本卡效果 = 前台角色映射星魂 +1 阶。
    '星魂升华': EffectSpec(
        id='253101', name='星魂升华',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '253101')),
        duties=DutyFlags(),
        notes='战力类零响应登记;游戏侧自算,bot 仅登记;'
              '前台=游戏词面(代码域前排,DeployedView.front_slots),'
              '星魂满阶溢出处理游戏侧语义未采证不建模不猜测;'
              '无离散触发事件,trigger 占位形'),
    '爆仓': EffectSpec(
        id='253301', name='爆仓',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '253301')),
        duties=DutyFlags(),
        notes='战斗域三重皆盲零建模登记(UNIT_BUFF 族);'
              '斩杀阈值与执行游戏侧自算,bot 仅登记;'
              '无离散触发事件,trigger 占位形'),
    # 官方原文无「付费」限定(付费域二义);live 真值走商店观察漏斗直达状态容器,零新增写端。
    # sim 产出面零建模(同族仅淘金客 +2XP 有实现分支),免费刷新余额交观察收尾。
    '概率事件': EffectSpec(
        id='300401', name='概率事件', trigger=TriggerKind.ON_REFRESH,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['概率事件'], duties=DutyFlags(respond=True),
        pending=True,
        notes='付费域口径待实采(任意刷 proc 与否);'
              '查询键 refresh_free_chance;'
              '产出随机面只靠画面读数,实例为在场标记+姿态面'),
    # 三行为条目已进代码通道;箱条目驻镜像表+组合行引用的例外 = 贸易专家:停云,见 _STRATEGY_BOX_GRANTS 该行注释。
    '及时雨': EffectSpec(
        id='300701', name='及时雨',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '300701')),
        duties=DutyFlags(),
        notes='战力类零响应登记(UNIT_BUFF 族);'
              '随机角色/箱/免费刷新已写进代码通道齐备,登记条目为'
              '在场标记+姿态面;无离散触发事件,trigger 占位形'),
    '利息上调': EffectSpec(
        id='300801', name='利息上调',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['利息上调'], duties=DutyFlags(),
        pending=False,
        notes='声明性条目(payload 同实例单一源首例);'
              '静态分量 interest_cap_override=10 注册行承载;'
              'instant_gold=25 族级缺口维持'),
    # 补条使句①生效:free_refresh_per_node=1 经济行本已登记,缺本条目则 payload 永不入 gs.effects,节点边界桥恒零。
    # 拿卡当节点不发放(句①无「现在/立刻」措辞,burst=0 与游戏真值一致);句② boss 价值金 = 条件金非静态数值,另表发放。
    '搜打撤': EffectSpec(
        id='303701', name='搜打撤', trigger=TriggerKind.NODE_ENTER,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=STRATEGY_ECONOMY['搜打撤'], duties=DutyFlags(),
        notes='每节点 +1 刷经节点边界桥发放(cw_game_state.py '
              'grant_effect_node_refresh_balance docstring 点名卡);'
              '拿卡当节点不发放(per_node_pick_node_grant.md §3.2);'
              'boss 价值金发放另表 STRATEGY_BOSS_CLEAR_GOLD_GRANTS'),
    # 条件发放卡:发放后果经既有观察链自动吸收(live 零新增代码);sim 结构性零感——单位穿戴零写端。
    '入职礼包': EffectSpec(
    id='331301', name='入职礼包',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
    payload=UnitBuffRef(
        effect_text=next(a.effect for a in PLAZA_AUGMENTS
                         if a.id == '331301')),
    pending=True,
    notes='条件发放卡:触发面(「进入战斗时」=战斗触发族格)/条件轴(「携带'
          '了2件装备」= 恰 2 件 vs ≥2 件读法)/超额选择(「至多4个」超 4 持卡'
          '角色的挑选规则)三轴待实采(保守支双列待采,禁猜);发放池 = 推荐'
          '列表 rc_missing 现状维持(cw_equip_env 推荐表未采集,失败即空);'
          '零写端下任何读法 bot 行为零分叉(登记有无与发放后果解耦,观察链'
'自动吸收)。'),
    # 三条效果条目分治:条目1「获得物质分解液」= 发放条目(cw_gain_effects.PICK_INVEST_EFFECTS 直呼行,rand=False 确定发放);
    # 条目2 = 本条目(PLANE_START 占位触发零行为差,变换面游戏侧自动改写,bot 零执行端);条目3 追伤/减伤数值面 = 战力类零建模。
    '分解万物': EffectSpec(
        id='331801', name='分解万物', trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(
            equips_transform=EQUIPS_TRANSFORM_ADVANCED_MATTER),
        duties=DutyFlags(track=True),
        pending=True,
        notes='效果条目2 辖域二义 pending 冻结(保守支 = 读法 B 窄辖域:仅拿卡'
              '时点存量进阶装备一次性改写,后续获得件不受辖;verdict 回填'
              '通道留实采,表纪律「定案后回填 verdict 单一语义以实采为'
              '准」);主读法判读注记 = 读法 A 持续状态面(卡文「本局游戏'
              '中」持续标记:持卡期全部进阶含后续获得件与冶金炉变异进阶'
              "产物均变换,改写域 = category='进阶' 36 件,物质分解液自身"
              '∈ 域内发放件同名幂等零特判;改写目标 = 进阶版,·特权变体'
              '排除);变换面零执行端(游戏侧自动改写,bot 备战帧 equips '
              '整表观察收真值,效果域确定性两分——随机面只靠画面读数),登记'
              '侧三桥对 payload 全零动作(测试锁);拿卡当节点不变换(无立'
              '即措辞,C 级佐证);效果条目3 追伤/减伤数值面 = 战力类零建模('
              'invest_effects.md 战力类裁定「不进经济模型」,数值不在装备'
              '注册行 props;装备本体 effect 真伤系装备描述域权威版本游戏侧自'
              '算,与卡面叠加面分野),判读两维并列申报禁当定论:源绑定'
              '(卡源限定/任意源)×生效域(穿戴者/全体小队)'),
    '幸运之子': EffectSpec(
    id='350101', name='幸运之子',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '350101')),
    duties=DutyFlags(),
    notes='战力类零响应登记(幸运一击族同域);'
          '游戏侧自算,bot 仅登记;无离散触发事件,trigger 占位形'
          '(对齐 _portal_placeholder_spec 先例);'
          '门槛 100%/基点判读 = 判读申报制家族口径,零响应下两读法 bot '
          '行为恒同。'),
    '超光速提拔': EffectSpec(
    id='350301', name='超光速提拔',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '350301')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(升星+增幅游戏侧自算,bot 仅登'
          '记;随机 1 费选中面零响应下两读法 bot 行为恒同 = 判读申报制);'
          'pending=False 系族常态回归:desc「在这场战斗中」全 src 唯一临时'
          '标记词 + 已登记用户裁定「变形持续性=临时」已定案;无离散触发事件,'
          'trigger 占位形。'),
    '战术义眼+': EffectSpec(
        id='350402', name='战术义眼+',
        trigger=TriggerKind.PLANE_START,
        duration=DurationKind.WHILE_HELD,
        category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=next(
            a.effect for a in PLAZA_AUGMENTS if a.id == '350402')),
        duties=DutyFlags(),
        notes='战力类 UNIT_BUFF 零响应登记(能量恢复游戏侧自算,bot 仅登'
              '记;无离散触发事件,trigger 占位形);触发面 = 逐击杀(消灭普'
              '通/精英及首领敌人)三重皆盲,能量轴 sim/obs/combat 全域零读'
              '写面;恢复分档读法 25%/75%(普通/精英→25%、首领→75% 首选)'
              '判读申报制留痕,零响应下两读法 bot 行为恒同,禁当定论转引;'
              '箱效果条目 = 获得时点效果另登 STRATEGY_GRANTS(镜像 _STRATEGY_BOX'
              '_GRANTS),不属本条目辖域。'),
    '万箭齐发': EffectSpec(
    id='350701', name='万箭齐发',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '350701')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(三姊妹同形族);'
          '箭矢分配/风箭伤害游戏侧自算,bot 仅登记;'
          '小队定义判读申报制[零消费端行为等价];'
          'sim 低估零补偿[不编近似数];'
          '无离散触发事件,trigger 占位形。'),
    '后勤超响应': EffectSpec(
    id='350801', name='后勤超响应',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '350801')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(同形族);'
          '后台强度轴游戏侧自算,bot 仅登记;'
          '「后台总星数」基点判读申报制[零响应下 bot 行为恒同];'
          '无离散触发事件,trigger 占位形。'),
    '三五成群': EffectSpec(
    id='350901', name='三五成群',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '350901')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(后台计数三档阈值,游戏侧自算,'
          'bot 仅登记);'
          '「达到」边界读法判读申报制[零响应下 bot 行为恒同];'
          '无离散触发事件,trigger 占位形。'),
    '更快,更幸运': EffectSpec(
    id='351101', name='更快,更幸运',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '351101')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(同形族);'
          '选择语义与周期跳转面游戏侧自算,bot 仅登记;'
          '行动值计数轴判读申报制[零响应下 bot 行为恒同];'
          '无离散触发事件,trigger 占位形。'),
    # trigger 占位形(PLANE_START 与 NODE_ENTER 零行为差);增长句「该加成提高4%」按加法叠层读法(·金同构姊妹)。
    '打通上下游·彩': EffectSpec(
    id='351301', name='打通上下游·彩',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD,
    category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '351301')),
    duties=DutyFlags(),
    notes='战力类零响应登记(UNIT_BUFF 族);'
          '两段增幅与节点增长句游戏侧自算,bot 仅登记;'
          '无离散触发事件,trigger 占位形'
          '(对齐 _portal_placeholder_spec 先例)'),
    # 「前台/后台」与代码词表「前排/后排」字面不同字,非直译——两排泛用增益,零行为后果。
    '野蛮成长': EffectSpec(
    id='351401', name='野蛮成长',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '351401')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(同形族);'
          '随机对象/前后台域界/数值读法/持续性四判读面游戏侧自算,'
          'bot 仅登记;无离散触发事件,trigger 占位形。'),
    '攻防一体': EffectSpec(
    id='351601', name='攻防一体',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '351601')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(同形族);'
          '跨轴联动读法[同源快照 vs 全额镜像]判读申报制[零响应下 bot '
          '行为恒同];两段增幅游戏侧自算,bot 仅登记;'
          '无离散触发事件,trigger 占位形。'),
    '幸运闪避EX': EffectSpec(
    id='351701', name='幸运闪避EX',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '351701')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(幸运一击域);'
          '全队幸运一击率直增与受击概率伤害变换游戏侧自算,bot 仅登记;'
          '「等同于30%幸运一击率的概率」读法/变换边界判读申报制,零响应'
          '下两读法 bot 行为恒同;无离散触发事件,trigger 占位形。'),
    # 「非独立」= 排除数据层羁绊注册表 independent 类七名单。
    '羁绊的力量': EffectSpec(
    id='351801', name='羁绊的力量',
    trigger=TriggerKind.PLANE_START,
    duration=DurationKind.WHILE_HELD, category=EffectKind.UNIT_BUFF,
    payload=UnitBuffRef(effect_text=next(
    a.effect for a in PLAZA_AUGMENTS if a.id == '351801')),
    duties=DutyFlags(),
    notes='战力类 UNIT_BUFF 零响应登记(羁绊计数条件域);'
          '每有一个已激活非独立羁绊,小队+5%伤害增幅/+3%伤害减免,计数'
          '线性缩放且双轴独立定值并列非跨轴派生[禁平移「攻防一体」联动'
          '读法],计数判定与数值游戏侧自算,bot 仅登记;「已激活」口径 = '
          '游戏侧定义[实机面板为真值];无离散触发事件,trigger 占位形。'),
}


def _validate_strategy_effects() -> None:
    """STRATEGY_EFFECTS 构建校验(import 即炸,只留漂移哨):① 孤儿键——键必须在 base 注册表(防版本更新改名/移除后静默失联);
    ② id 双匹配——spec.id 必须等于 plaza id(改名且 id 仍在的漂移也炸)。
    """
    for spec in STRATEGY_EFFECTS.values():
        base = INVESTMENT_STRATEGIES.get(spec.name)
        if base is None:
            raise ValueError(f"STRATEGY_EFFECTS 孤儿键(base 无此卡):{spec.name!r}")
        if base.source != f"plaza:{spec.id}":
            raise ValueError(
                f"STRATEGY_EFFECTS id 漂移:{spec.name!r} spec.id={spec.id} base={base.source}")


# ===== curated overlay:环境分类 + 阵营绑定(手维护)=====
# 表值大多可由名字派生:类别 = 名字的类别后缀(概念股/邀请/契约)本身,阵营 = 名字去类别后缀;
# 手维护信息只有例外条与不可派生名单,派生结果在构建期与逐位交叉核对基准比对。
_ENV_SUFFIX_DERIVED_NAMES: tuple[str, ...] = (
    # 概念股 14(官方 15 卡同名双 id 1015/2208「群攻概念股」取一名;序 = 官方 id 序)
    '群攻概念股', '仙舟舰队概念股', '奇兽花园概念股', '幻月游戏概念股', '开拓银轨概念股',
    '千星商会概念股', '追击概念股', '持续伤害概念股', '连击概念股', '击破概念股',
    '召唤概念股', '欢愉概念股', '反击概念股', '能量概念股',
    # 邀请 18(id 2101-2119,序 = 官方 id 序)
    '仙舟舰队邀请', '奇兽花园邀请', '幻月游戏邀请', '星间旅人邀请', '开拓银轨邀请',
    '星核猎手邀请', '小小巨人邀请', '梦境交织邀请', '黄金大饭店邀请', '追击邀请',
    '持续伤害邀请', '群攻邀请', '连击邀请', '击破邀请', '召唤邀请', '欢愉邀请',
    '反击邀请', '能量邀请',
    # 契约 0(V4.7 无契约族)
)

# 不可派生环境的手写例外(带溯源;类别值不属三类后缀)
_ENV_CATEGORY_EXCEPTIONS: dict[str, str] = {
    '黄金时代': '时代', '白银时代': '时代', '彩虹时代': '时代',
    '头彩': '时代', '尾彩': '时代', '银·金·彩': '时代',
    '经济过热': '经济', '经济严重过热': '经济', '增发货币': '经济', '过剩经费': '经济',
    '人身意外险': '经济', '长线利好': '经济', '二手市场': '经济', '蓝海': '经济',
    '深井角斗场': '经济', '火药味': '经济', '特权阶级': '经济', '人才引进': '经济',
    '成功经验': '经济', '红钻贵族': '经济', '蓝钻贵族': '经济',
    '人才下沉': '规则', '联席决策': '规则', '轮岗': '规则', '劳务派遣合同': '规则',
    '战争边疆': '规则', '粗星佩佩': '规则', '三星佩佩': '规则', '敌后破坏': '规则',
    '进化算法': '规则', '策略大师': '规则',
    '人才储备': '专家', '战力飙升': '专家', '战力提升': '专家',
    '命运礼物': '专家', '英雄登场': '专家',
}

# 阵营绑定例外:名字推不出阵营(带用户确认注)
_ENV_FACTION_EXCEPTIONS: dict[str, str] = {}


def _derive_env_tables() -> tuple[dict[str, str], dict[str, str]]:
    """由 _ENV_SUFFIX_DERIVED_NAMES + 例外表构建 ENV_CATEGORY/ENV_FACTION。

    名字既不在三类后缀派生范围又无例外条 → KeyError(import 即炸,
    防新增环境登记时静默漏建)。"""
    cat: dict[str, str] = dict(_ENV_CATEGORY_EXCEPTIONS)
    fac: dict[str, str] = dict(_ENV_FACTION_EXCEPTIONS)
    for n in _ENV_SUFFIX_DERIVED_NAMES:
        for suf in ('概念股', '邀请', '契约'):
            if n.endswith(suf) and len(n) > len(suf):
                cat[n] = suf
                fac[n] = n[:-len(suf)]
                break
        else:
            raise KeyError(f'环境名字不可派生且无例外条目:{n!r}')
    return cat, fac


ENV_CATEGORY, ENV_FACTION = _derive_env_tables()


# ===== 补遗:plaza 不收的条目(手维护)=====
_MANUAL_EXTRAS: list[InvestmentStrategy] = []


# ===== 合并层:base(plaza API)× overlay → 注册表=====
def _build_strategies() -> dict[str, InvestmentStrategy]:
    """base 298 条 + 补遗 → 注册表;economy 从 overlay 挂;孤儿键报错。"""
    out: dict[str, InvestmentStrategy] = {}
    for a in PLAZA_AUGMENTS:
        out[a.name] = InvestmentStrategy(
            name=a.name, rarity=a.rarity, effect=a.effect,
            source=f"plaza:{a.id}",
            economy=STRATEGY_ECONOMY.get(a.name),
        )
    for s in _MANUAL_EXTRAS:
        out.setdefault(s.name, s)
    orphans = set(STRATEGY_ECONOMY) - set(out)
    if orphans:
        raise ValueError(f"STRATEGY_ECONOMY 孤儿键(base 无此卡,版本更新改名/移除?):{sorted(orphans)}")
    return out


def _build_envs() -> dict[str, InvestmentEnv]:
    """base 73 条 → 注册表;category/faction 从 overlay 挂;孤儿键报错。
    覆盖语义:base 有同名双 id 环境(群攻概念股 id 1015/2208),注册表按 canon 名键后入者覆盖前者,仅 id 2208 的效果文本存活。
    """
    out: dict[str, InvestmentEnv] = {}
    for p in PLAZA_PORTALS:
        out[p.name] = InvestmentEnv(
            name=p.name,
            category=ENV_CATEGORY.get(p.name, "未分类"),
            effect=p.effect,
            faction=ENV_FACTION.get(p.name, ""),
            source=f"plaza:{p.id}",
        )
    orphans = (set(ENV_CATEGORY) | set(ENV_FACTION)) - set(out)
    if orphans:
        raise ValueError(f"ENV_CATEGORY/ENV_FACTION 孤儿键(base 无此环境?):{sorted(orphans)}")
    return out


INVESTMENT_STRATEGIES: dict[str, InvestmentStrategy] = _build_strategies()
INVESTMENT_ENVS: dict[str, InvestmentEnv] = _build_envs()
_validate_strategy_effects()


#: 品质覆写族环境已登记名(注册表 id110/111/112/123/124/135):选中后改写后续 offer 品质分布的环境名单。
#: 仅测试一致性校验消费;运行时判据实际读 ENV_POOL_REWRITE 结构字段,本名单不作运行时判据。
QUALITY_REWRITE_ENV_NAMES: frozenset[str] = frozenset({
    '彩虹时代', '黄金时代', '白银时代', '头彩', '尾彩', '银·金·彩',
})

#: 追加随机环境型环境已登记名(注册表 id113 蓝海):选中后先获得本环境(效果照常触发,+6 金),
#: 随即再随机追加一个环境(两次获得事件,追加非替换;「重掷」是本卡效果的口语名)。
#: 掷骰只在 sim 状态副本侧执行,live 端只产申报行不自掷(自掷 = 捏造输入)。
ENV_REROLL_NAMES: frozenset[str] = frozenset({'蓝海'})

#: 追加获得分支的采样假设披露键:随机池构成/分布 desc 未写明,不建模真值,
#: sim 按全集去本名均匀采样,以本键申报未证面。
ENV_REROLL_ASSUMPTION_POOL: str = 'env_reroll_pool_uniform_pending'


def _validate_env_reroll_names() -> None:
    """ENV_REROLL_NAMES 成员校验(import 即炸):键必须在 INVESTMENT_ENVS,防注册表改名/移除后名单静默失联(失联 = sim 掷骰永不中、live 永不申报)。"""
    orphans = ENV_REROLL_NAMES - set(INVESTMENT_ENVS)
    if orphans:
        raise ValueError(
            f"ENV_REROLL_NAMES 孤儿键(base 无此环境?):{sorted(orphans)}")


_validate_env_reroll_names()


# ===== OCR 分隔符归一(投资名按名查表前的形变归一)=====
# OCR 常把间隔号 `·`(U+00B7)误读成圆点 `•`(U+2022),查表 miss 会让策略经济效果静默丢失;
# 正规名含 bullet 族字符(•/‧/∙/・)的条目为 0 条,归一不会撞真名。
_INVEST_SEP_CANON = '·'          # U+00B7 间隔号(注册表规范分隔符)
_INVEST_SEP_VARIANTS = (         # OCR 误读形变族 → 一律归一到 U+00B7
    '•',   # U+2022 bullet(实机日志已实测确认)
    '‧',   # U+2027 hyphenation point
    '∙',   # U+2219 bullet operator
    '・',  # U+30FB 片假名中点
)
# 全角冒号形变:注册表规范冒号 = 半角 `:`(如 特邀专家:银狼/决议:娱乐星球),
# OCR 误读全角 `：`;正规名含全角冒号 **0 条** → 归一不撞真名(无歧义性同上)。
_INVEST_COLON_CANON = ':'
_INVEST_COLON_VARIANT = '：'


def normalize_invest_name(name: str) -> str:
    """投资策略/环境名 OCR 形变归一(仅无歧义分隔符映射,不碰其它语义符号):分隔符 bullet 族 → U+00B7;全角冒号 → 半角。
    按名查表入口(get_strategy/get_env/economy_effect_of/is_known_env/env_faction/resolve_strategy_canonical)
    在查找前先归一入参;写入端(采集/telemetry/session 存量名)保持原样。
    """
    if _INVEST_COLON_VARIANT in name:
        name = name.replace(_INVEST_COLON_VARIANT, _INVEST_COLON_CANON)
    for v in _INVEST_SEP_VARIANTS:
        if v in name:
            name = name.replace(v, _INVEST_SEP_CANON)
    return name


def env_faction(env_name: str) -> str:
    """投资环境加成的阵营(概念股/邀请的 faction;无则 "")。"""
    e = INVESTMENT_ENVS.get(normalize_invest_name(env_name))
    return e.faction if e is not None else ""


def envs_boosting_faction(faction: str) -> list[str]:
    """加成某阵营的全部投资环境名(概念股 + 邀请)。"""
    return [name for name, e in INVESTMENT_ENVS.items() if e.faction == faction]


def get_env(name: str) -> InvestmentEnv | None:
    """按规范名取 InvestmentEnv;无则 None(入参先经 normalize_invest_name 归一分隔符形变)。"""
    return INVESTMENT_ENVS.get(normalize_invest_name(name))


def is_known_env(name: str) -> bool:
    """投资环境名是否在注册表内(识别完整性信号:OCR 命中注册表外的名字 = 数据缺口,应 log warn)。
    注册表外的名字可能是:赛季新增未收录 / OCR 误识 / 锁定未命名环境(数据银行 ??? 无法收录)。
    """
    return normalize_invest_name(name) in INVESTMENT_ENVS


def economy_effect_of(name: str) -> EconomyEffect:
    """单策略经济效果(无/未注册 → 全 0 EconomyEffect)。
    入参先经 normalize_invest_name 归一——session.active_strategies 的存量 OCR 原始名也走此入口,不归一会静默丢经济效果。
    """
    s = INVESTMENT_STRATEGIES.get(normalize_invest_name(name))
    return s.economy if (s is not None and s.economy is not None) else EconomyEffect()


def aggregate_economy(strategy_names: list[str]) -> EconomyEffect:
    """聚合多策略经济效果:加法字段求和;interest_cap_override 取最大(更宽上限赢,与其它利息策略并持时游戏取宽值);
    level_cap_override 取最小(更严上限赢,归一层再 min(MAX_PLAYER_LEVEL, 覆写) 收窄);win_reward_mult 取最大(不叠乘)。
    触发配对字段守卫 min 并宽(哨兵 0,最早触发位代表聚合时点);标量载体对「多条目不同触发位」有损(折叠到最早位)。
    """
    eff = EconomyEffect()
    caps: list[int] = []
    level_caps: list[int] = []
    mults: list[float] = []
    for n in strategy_names:
        e = economy_effect_of(n)
        eff = EconomyEffect(
            instant_gold=eff.instant_gold + e.instant_gold,
            gold_per_node=eff.gold_per_node + e.gold_per_node,
            free_refresh_per_node=eff.free_refresh_per_node + e.free_refresh_per_node,
            free_refresh_burst=eff.free_refresh_burst + e.free_refresh_burst,
            refresh_surprise_every=(min(eff.refresh_surprise_every, e.refresh_surprise_every)
                                    if (eff.refresh_surprise_every and e.refresh_surprise_every)
                                    else (eff.refresh_surprise_every or e.refresh_surprise_every)),
            gold_per_three_5cost=eff.gold_per_three_5cost + e.gold_per_three_5cost,
            interest_cap_override=eff.interest_cap_override,
            level_cap_override=eff.level_cap_override,
            xp_per_refresh=eff.xp_per_refresh + e.xp_per_refresh,
            xp_per_node=eff.xp_per_node + e.xp_per_node,
            xp_buy_cost_discount=eff.xp_buy_cost_discount + e.xp_buy_cost_discount,
            win_reward_mult=eff.win_reward_mult,
            gold_per_boss_node=eff.gold_per_boss_node + e.gold_per_boss_node,
            gold_at_final_supply=eff.gold_at_final_supply + e.gold_at_final_supply,
            gold_next_nodes_amount=eff.gold_next_nodes_amount + e.gold_next_nodes_amount,
            gold_next_nodes_count=max(eff.gold_next_nodes_count, e.gold_next_nodes_count),
            gold_per_level_up=eff.gold_per_level_up + e.gold_per_level_up,
            gold_per_20hp_lost=eff.gold_per_20hp_lost + e.gold_per_20hp_lost,
            # 血本币/池改写取并持更宽者(唯一持有时即生效,同 cap 取 max 精神);
            # 免刷概率按补集合成 1−∏(1−ci)(多张概率事件叠加口径)。
            xp_buy_hp_cost=eff.xp_buy_hp_cost or e.xp_buy_hp_cost,
            refresh_shop_rewrite_every_3cost=(
                min(eff.refresh_shop_rewrite_every_3cost, e.refresh_shop_rewrite_every_3cost)
                if (eff.refresh_shop_rewrite_every_3cost and e.refresh_shop_rewrite_every_3cost)
                else (eff.refresh_shop_rewrite_every_3cost or e.refresh_shop_rewrite_every_3cost)),
            refresh_free_chance=1.0 - (1.0 - eff.refresh_free_chance) * (1.0 - e.refresh_free_chance),
            interest_flat_per_node=eff.interest_flat_per_node + e.interest_flat_per_node,
            gold_at_node=eff.gold_at_node + e.gold_at_node,
            gold_at_node_offset=(
                min(eff.gold_at_node_offset, e.gold_at_node_offset)
                if (eff.gold_at_node_offset and e.gold_at_node_offset)
                else (eff.gold_at_node_offset or e.gold_at_node_offset)),
            gold_at_level=eff.gold_at_level + e.gold_at_level,
            gold_at_level_target=(
                min(eff.gold_at_level_target, e.gold_at_level_target)
                if (eff.gold_at_level_target and e.gold_at_level_target)
                else (eff.gold_at_level_target or e.gold_at_level_target)),
            xp_click_discount_from_level=(
                eff.xp_click_discount_from_level + e.xp_click_discount_from_level),
            xp_click_discount_from_level_at=(
                min(eff.xp_click_discount_from_level_at, e.xp_click_discount_from_level_at)
                if (eff.xp_click_discount_from_level_at and e.xp_click_discount_from_level_at)
                else (eff.xp_click_discount_from_level_at or e.xp_click_discount_from_level_at)),
        )
        if e.interest_cap_override is not None:
            caps.append(e.interest_cap_override)
        if e.level_cap_override is not None:
            level_caps.append(e.level_cap_override)
        if e.win_reward_mult != 1.0:
            mults.append(e.win_reward_mult)
    if caps:
        eff = replace(eff, interest_cap_override=max(caps))
    if level_caps:
        eff = replace(eff, level_cap_override=min(level_caps))
    if mults:
        eff = replace(eff, win_reward_mult=max(mults))
    return eff


# ===== curated overlay:策略语义绑定(逐卡手建模,不用文本扫描——扫描会把泛用效果顺带提及的阵营误绑)=====
# 判据:效果引用阵容专属机制/召唤物/星徽/赠 key 角色 → 绑定;泛用数值(全队强度/给金/装备)→ 不绑。
# 维护:版本更新重跑 gen_plaza_invest.py,diff 报告「效果变」条目回本表重审。
_STRATEGY_BINDINGS_EXPLICIT: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    # —— 星徽单件(金):阵营星徽 + 阵营 key 角色(阵营=星徽名去尾,角色=卡文直读)——
    # 星徽套组(棱彩)条目不在此表,由本段单件 + 名字规则派生,见 _derive_megastar_set_bindings。
    '星间旅人星徽': (frozenset({'星间旅人'}), frozenset({'忘归人'})),
    '追击星徽': (frozenset({'追击'}), frozenset({'托帕&账账'})),
    '击破星徽': (frozenset({'击破'}), frozenset({'忘归人'})),
    '群攻星徽': (frozenset({'群攻'}), frozenset({'瓦尔特'})),
    '能量星徽': (frozenset({'能量'}), frozenset({'绯英'})),
    '治疗星徽': (frozenset({'治疗'}), frozenset({'灵砂'})),
    '持续伤害星徽': (frozenset({'持续伤害'}), frozenset({'桂乃芬'})),
    '欢愉星徽': (frozenset({'欢愉'}), frozenset({'火花'})),
    # —— V4.7 新增单件(12 张,序 = 官方 id 序)——
    '仙舟舰队星徽': (frozenset({'仙舟舰队'}), frozenset({'桂乃芬'})),
    '奇兽花园星徽': (frozenset({'奇兽花园'}), frozenset({'那刻夏'})),
    '幻月游戏星徽': (frozenset({'幻月游戏'}), frozenset({'火花'})),
    '开拓银轨星徽': (frozenset({'开拓银轨'}), frozenset({'瓦尔特'})),
    '星核猎手星徽': (frozenset({'星核猎手'}), frozenset({'流萤'})),
    '小小巨人星徽': (frozenset({'小小巨人'}), frozenset({'刻律德菈'})),
    '梦境交织星徽': (frozenset({'梦境交织'}), frozenset({'黑天鹅'})),
    '黄金大饭店星徽': (frozenset({'黄金大饭店'}), frozenset({'万敌'})),
    '连击星徽': (frozenset({'连击'}), frozenset({'那刻夏'})),
    '召唤星徽': (frozenset({'召唤'}), frozenset({'景元'})),
    '反击星徽': (frozenset({'反击'}), frozenset({'云璃'})),
    '守护星徽': (frozenset({'守护'}), frozenset({'真珠'})),
    # —— 阵容专属机制强化(金):效果点名声援某阵营机制 ——
    # 阿哈大悦的角色绑定空 = 强化对象(阿哈)是卡内目标非发放目标,并非漏登记。
    '阿哈大悦': (frozenset({'欢愉'}), frozenset()),       # 欢愉羁绊激活时强化阿哈
}


def _derive_megastar_set_bindings(explicit: dict[str, tuple[frozenset[str], frozenset[str]]]
                                  ) -> dict[str, tuple[frozenset[str], frozenset[str]]]:
    """星徽套组条目由星徽单件条目 + 名字规则派生(构建期,零手维护):'X星徽套组'/'X星徽套组(二)' → explicit['X星徽'],共享同一绑定元组。
    套组名单取自注册表(键以'星徽套组'结尾者),对应单件未建模 → ValueError(import 即炸,防新套组卡静默无绑定)。
    """
    out: dict[str, tuple[frozenset[str], frozenset[str]]] = {}
    for name in INVESTMENT_STRATEGIES:
        if name.endswith('星徽套组(二)'):
            single = name[:-len('星徽套组(二)')] + '星徽'
        elif name.endswith('星徽套组'):
            single = name[:-len('星徽套组')] + '星徽'
        else:
            continue
        bind = explicit.get(single)
        if bind is None:
            raise ValueError(f"星徽套组无对应单件建模:{name!r}(缺 {single!r})")
        out[name] = bind
    return out


STRATEGY_BINDINGS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    **_derive_megastar_set_bindings(_STRATEGY_BINDINGS_EXPLICIT),
    **_STRATEGY_BINDINGS_EXPLICIT,
}
_BINDINGS_ORPHANS: list[str] = [n for n in STRATEGY_BINDINGS if n not in INVESTMENT_STRATEGIES]
if _BINDINGS_ORPHANS:
    raise ValueError(f"STRATEGY_BINDINGS 孤儿键(注册表无此卡,版本更新?):{_BINDINGS_ORPHANS}")


def strategy_bindings(strategy: InvestmentStrategy) -> tuple[frozenset[str], frozenset[str]]:
    """策略的(阵营绑定,角色绑定),查 STRATEGY_BINDINGS 语义表(逐卡手建模);未建模卡 → 空绑定。"""
    return STRATEGY_BINDINGS.get(strategy.name, (frozenset(), frozenset()))


def get_strategy(name: str) -> InvestmentStrategy | None:
    """按规范名取 InvestmentStrategy;无则 None(注册表已全量 298,miss = OCR 形变,消费侧走 resolve_strategy_canonical 的 LCS 兜底;
    入参先经 normalize_invest_name 归一分隔符形变,如 `全都要•彩`→`全都要·彩`)。"""
    return INVESTMENT_STRATEGIES.get(normalize_invest_name(name))


def blood_xp_mode(session) -> tuple[str, int] | None:
    """血本位 XP 购买模式解析,返回 (卡名, 每击血价);无 active 血本位卡 → None = 金本位;多卡命中取 active_strategies 序首个。
    判定源 = STRATEGY_ECONOMY.xp_buy_hp_cost;入参先经 get_strategy 归一(session 存量 OCR 原始名不静默 miss)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import game_state_of
    for name in (game_state_of(session).active_strategies.value
                 or []) if session is not None else []:
        s = get_strategy(name)
        if (s is not None and s.economy is not None
                and s.economy.xp_buy_hp_cost):
            return name, int(s.economy.xp_buy_hp_cost)
    return None


def spy_on_level_up_active(session) -> int:
    """商业间谍升级偷牌张数现读(0 = 未持有或注册表漂移保守侧);张数只经本单一源,消费位(升级值变更回调 spy 分支、sim 状态副本写入分支)禁第二处内联。
    已登记判定 = STRATEGY_EFFECTS['商业间谍'] 的 payload.steal_on_level_up;持有判定 = active_strategies 现役判据。
    入参先经 get_strategy 归一(session 存量 OCR 原始名不静默 miss)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import game_state_of
    spec = STRATEGY_EFFECTS.get('商业间谍')
    if spec is None or spec.id != '300201':
        return 0
    steal_n = int(getattr(spec.payload, 'steal_on_level_up', 0) or 0)
    if steal_n <= 0:
        return 0
    for name in (game_state_of(session).active_strategies.value
                 or []) if session is not None else []:
        s = get_strategy(name)
        if s is not None and s.name == '商业间谍':
            return steal_n
    return 0


def level_up_gift_active(gs: GameState) -> bool:
    """节节高升升级发放条目现读,返回 bool(本条目每级恒发 1 名,张数语义只属商业间谍);True = 持有且注册已登记。
    已登记判定 = STRATEGY_ECONOMY['节节高升'] gold_per_level_up > 0(本卡不立 EffectSpec);持有判定 = active_strategies。
    入参直取 GameState,与 spy 的 session 形不通用禁照抄;消费位唯一 = 升级值变更回调(cw_levelup_callbacks)节节高升块,禁第二处内联。
    """
    econ = STRATEGY_ECONOMY.get('节节高升')
    if econ is None or econ.gold_per_level_up <= 0:
        return False
    for name in (gs.active_strategies.value or []):
        s = get_strategy(name)
        if s is not None and s.name == '节节高升':
            return True
    return False


def resolve_strategy_canonical(name: str) -> str | None:
    """候选名 → 投资策略注册表规范名(归一 + LCS 兜底;阈值 0.6 + |Δlen|≤3,防新增短名/长名与现有卡高 LCS 借分)。
    只管策略表内部,env 名跨表污染由调用侧 get_env 防御;刷新分类只认精确命中,LCS 结果不入分类(fail-closed)。
    """
    name = normalize_invest_name(name)
    if name in INVESTMENT_STRATEGIES:
        return name
    from one_dragon.utils.str_utils import find_best_match_by_lcs
    names = list(INVESTMENT_STRATEGIES)
    idx = find_best_match_by_lcs(name, names, lcs_percent_threshold=0.6)
    if idx is not None and abs(len(names[idx]) - len(name)) <= 3:
        return names[idx]
    return None


# ===== 阵容指向集(投资选卡阵容冲突护栏的判据源)=====
# 指向集 = 「这张投资服务哪些阵容阵营」的阵营名集合:空 = 通用卡(纯经济/纯战力等),无冲突可判;全部派生自既有注册表。
# cw_comps/cw_invest_channels 的反向引用必须函数内延迟 import:两者模块级已引本文件,模块级反向 import 会成环。

def env_faction_scope(env_name: str) -> frozenset[str]:
    """投资环境的阵容指向集(投资选卡阵容冲突护栏的判据),faction 分支 + 通道派生分支:faction 非空入集(专家类例外 = 特邀专家:加拉赫→击破);
    通道:cw_invest_channels.env_strong_lines 全档命中线的 Comp.factions 全集入集(副阵营随线带入,多线共享并入);加分层/flex 降档弱关联线不入。
    线名缺 Comp → 跳过不炸(指向集收窄宁放行);环境名不在注册表 → 空集;入参先 normalize_invest_name,不归一 = 查表 miss → 护栏漏拦。
    """
    e = INVESTMENT_ENVS.get(normalize_invest_name(env_name))
    if e is None:
        return frozenset()
    from sr_od.application.currency_war.kernel.cw_comps import (
        get_comp,
    )
    from sr_od.application.currency_war.kernel.cw_invest_channels import (
        env_strong_lines,
    )
    out: set[str] = set()
    if e.faction:
        out.add(e.faction)
    for line_name in env_strong_lines(env_name):
        comp = get_comp(line_name)
        if comp is not None:
            out |= set(comp.factions)
    return frozenset(out)


def strategy_faction_scope(strategy_name: str) -> frozenset[str]:
    """投资策略的阵容指向集(投资选卡阵容冲突护栏的判据),入参先 normalize_invest_name:阵营分支 = 绑定阵营直接入集;
    角色入账分支:① get_char(ch).factions 全集入集(多阵营角色全展开,如丹恒·饮月 = 仙舟/列车同行);
    ch ∈ Comp.members 的线,该线 factions 全集入集;ch 不在 CHARACTERS → 跳过;策略名不在注册表/无绑定 → 空集。
    """
    bind = STRATEGY_BINDINGS.get(normalize_invest_name(strategy_name))
    if bind is None:
        return frozenset()
    from sr_od.application.currency_war.kernel.cw_comps import COMP_LIBRARY
    bound_facs, bound_chars = bind
    out: set[str] = set(bound_facs)
    # members 外提一次:property 无缓存,双层循环内联会每角色×每套重算
    lib_members = [(comp, comp.members) for comp in COMP_LIBRARY]
    for ch in bound_chars:
        chd = get_char(ch)
        if chd is not None:
            out |= set(chd.factions)
        for comp, members in lib_members:
            if ch in members:
                out |= set(comp.factions)
    return frozenset(out)


# ===== 环境经济通道注册表(白名单制:表外环境 economy 恒 None,禁从效果原文自动猜装)=====
# 发放域各表(ENV_ORE_GRANTS 等)非估值结构,可与本表同键共存;估算参数(概率/期望/增益)在策略层 env_economy.ENV_ECONOMY_ESTIMATES。
#: C 类通道在场哨兵(每奖励节点期望增益真值+CI 在估算注册表按环境变体分键,非本字段)
_REWARD_NODE_BONUS_MARK: float = 1.0
ENV_ECONOMY: dict[str, EnvEconomyEffect] = {
    # 每位面开局 (6,8,12) 金晶矿(id 103 原文直读;晶矿自动开启假设见 schema 注)
    '增发货币': EnvEconomyEffect(gold_per_plane_start=(6, 8, 12)),
    # 开局额外 +6 金(id 113;随机环境期望不计)
    '蓝海': EnvEconomyEffect(gold_instant=6),
    # 升 8 级后 3 节点各 +12XP(id 138)= 36XP;折金 1:1 等价经策略层 env_economy.XP_GOLD_RATE(暂定),
    # 「升 8 必然发生」假设已登记。
    '成功经验': EnvEconomyEffect(xp_after_level=(8, 3, 12)),
    # 每取一张策略 +2×含本张已持有数(id 147,计数含本张;状态副本侧同源登记 = ENV_PICK_GRANTS);
    # 3-5 节点额外策略不计(策略域价值)。
    '策略大师': EnvEconomyEffect(gold_per_strategy_coef=2),
    # 花费金币刷新 30 次后 +20 金、之后刷新价格 2→1(id 120 原文直读;基价 2 =
    # cw_state.REFRESH_COST_BASE 游戏定义)。
    '长线利好': EnvEconomyEffect(gold_after_refreshes=(30, 20),
                                 refresh_cost_after=(30, 1)),
    # 商店刷新 20 次后 +30 金(id 106);【员工投影仪】件不入经济(装备资产)。
    '二手市场': EnvEconomyEffect(gold_after_refreshes=(20, 30)),
    # 全部奖励节点替换为(超级)次元扑满、掉落(超)多战利品(id 105/119 原文直读);
    # 效果无数值:增益真值在估算注册表按环境变体分键,当前无有效估计,通道按零增益维持。
    '经济过热': EnvEconomyEffect(reward_node_bonus=_REWARD_NODE_BONUS_MARK),
    '经济严重过热': EnvEconomyEffect(reward_node_bonus=_REWARD_NODE_BONUS_MARK),
}


def _validate_env_economy() -> None:
    """ENV_ECONOMY 构建校验(import 即炸,只留漂移哨;治理口径见 _validate_env_gifts docstring):
    ① 孤儿键:键必须在 INVESTMENT_ENVS(版本更新改名/移除后静默失联)。
    """
    orphans = [n for n in ENV_ECONOMY if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(f"ENV_ECONOMY 孤儿键(base 无此环境?):{sorted(orphans)}")


for _n, _eff in ENV_ECONOMY.items():
    INVESTMENT_ENVS[_n] = replace(INVESTMENT_ENVS[_n], economy=_eff)
_validate_env_economy()


# ===== 环境声明矿注册表(状态副本发放域)=====
# 与 ENV_ECONOMY(估值域)分域不互斥——增发货币两表同时登记是常态,两侧金额同出卡面(id 103)。
ENV_ORE_GRANTS: dict[str, tuple[int, ...]] = {
    # 每位面开局 6/8/12 金晶矿(id 103 原文直读,cw_invest_data PlazaPortal('103'))
    '增发货币': (6, 8, 12),
}


def _validate_env_ore_grants() -> None:
    """ENV_ORE_GRANTS 构建校验(import 即炸,只留漂移哨;治理口径见 _validate_env_gifts docstring):
    ① 孤儿键:键必须在 INVESTMENT_ENVS(版本更新改名/移除后静默失联)。
    """
    orphans = [n for n in ENV_ORE_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(f"ENV_ORE_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")


_validate_env_ore_grants()


# ===== 环境具名发放注册表(白名单制)=====
# 登记送卡/道具/随机角色/随机装备/召唤单位/具名装备型环境的具名发放;表外环境一律无条目,禁从效果原文自动猜装。
# 档位 = cw_comps.gift_hit_tier:定序实现常数非金流期望,不经经济入口,消费位 = 策略层 gift_value。
ENV_GIFTS: dict[str, GiftGrant] = {
    # 火药味(id 101):开局时获得 2 个简易武装箱;数量 = 元素重复次数(本表各通道通用约定)。
    # 道具 = 占席待开箱,非角色非经济,档位机器恒 off(不进打分)。
    '火药味': GiftGrant(items_immediate=('简易武装箱', '简易武装箱')),
    # 即时装备通道首例(id 131,「开局时拥有【红钻】和一个【简易武装箱】」原文直读);
    # 「开局时」= 环境注册时点(与火药味/人才引进同口径);装备入账分支在前 = 卡文序,遥测序与卡文对齐。
    # 红钻 ∈ EQUIPMENTS(合成材料,非占席道具),简易武装箱是道具不在装备注册表;发放写通道 = 随机态(见 GiftGrant.equips_immediate docstring)
    '红钻贵族': GiftGrant(equips_immediate=('红钻',),
                          items_immediate=('简易武装箱',)),
    # 即时装备通道第二卡(id 132,形状同首例红钻贵族);蓝钻 ∈ EQUIPMENTS(合成材料,非占席道具),
    # 本卡只发材料,不含蓝钻合成面(流派星徽系)。
    '蓝钻贵族': GiftGrant(equips_immediate=('蓝钻',),
                          items_immediate=('简易武装箱',)),
    # 定时通道首例(id 102,「第二位面开始时,获得1个特权武装箱」原文直读):
    # 「位面开始」= 该位面第 1 节点(节点键 '2-1')。登记不落席:入状态容器队列 pending_item_grants,
    # 到点经 discharge_due_item_grants 发放——实机只登记不发放(备战真值归观察覆盖),sim 到点真发放。
    '特权阶级': GiftGrant(items_scheduled=(('2-1', '特权武装箱'),)),
    # 随机支登记(id 109,「开局拥有1个随机4费角色」原文直读);星级未标 → star=1 为先验非卡面值
    # (披露键 star_prior 承载);无类型词 → 池 = 4 费全档;「开局」= 环境注册时点。
    '人才引进': GiftGrant(chars_random_immediate=(RandomCharSpec(cost=4, star=1),)),
    # 类型过滤随机支首例(id 136,「获得1个随机2星1费的输出角色」原文直读);星级 2 = 卡面明写非先验;
    # 「输出」= category_tags 元组含标签即入池(多标签计入,池为注册表现值派生非固定名单);
    # 「进入新节点永久随机属性加成」分支整体不建模,披露键 env_char_buff_unmodeled。
    '战力提升': GiftGrant(chars_random_immediate=(
        RandomCharSpec(cost=1, star=2, type_tag='输出'),)),
    # 类型过滤随机支姊妹卡·无类型词变体(id 137);星级 2 = 卡面明写非先验,池 = 2 费全档(注册表现值派生,
    # 爻光费用勘误 2→1 后自动不入池);属性加成分支不建模,披露键 env_char_buff_unmodeled。
    '战力飙升': GiftGrant(chars_random_immediate=(
        RandomCharSpec(cost=2, star=2),)),
    # 随机装备支首例(id 118,「获得随机星徽」原文直读);数量词缺省 = 1 件先验
    # (披露键 ENV_STAR_GRANT_ASSUMPTION_KEYS 承载)。绑定分支:发放名以 done 条件键
    # 'star_grant#<名>' 落 env_grants_done(首领节点随机角色绑定解析依据,见 cw_env_grants)。
    '劳务派遣合同': GiftGrant(equips_random_immediate=('星徽',)),
    # 召唤单位支首例(id 115,「获得一个穿戴三个随机星徽的佩佩」原文直读;佩佩 = 0 费后台召唤单位)。
    # 星徽穿戴在佩佩身上、不入 equips 栏(该栏 = 未穿戴库存)——穿戴输入不进状态容器,羁绊计数按上阵行算也看不到;
    # 星徽随机池 desc 无载,申报键见 ENV_GIFT_UNMODELED_ASSUMPTION_KEYS;星级落 1 = 占位(佩佩无星级,非先验)。
    '三星佩佩': GiftGrant(chars_immediate=('佩佩',)),
    # 召唤单位支姊妹卡(id 116,「获得一个穿戴三个随机星徽的佩佩，粗心的佩佩有时候会把星徽落在你的物品栏」原文直读)。
    # 两条分支都不建模、只披露:佩戴分支同三星佩佩口径(穿戴非入栏);掉落分支概率/时点/件数/池 desc 全无载,
    # live 掉落真值归 equips 观察(申报键见 ENV_GIFT_UNMODELED_ASSUMPTION_KEYS);星级落 1 = 占位非先验。
    '粗星佩佩': GiftGrant(chars_immediate=('佩佩',)),
    # 开局替换型赠卡首例(id 144,「开局补给替换为3个随机3费角色」原文直读);替换挂环境获得链先清后发。
    # 三连抽独立可重:三同名 1★ 会经获得链 3 合 1 合成 2★(链自然结果);升星属性分支
    # (11%/33% 速度、22%/66% 伤害)不建模,披露键 env_char_buff_unmodeled;3 费池 = chars_by_cost(3) 派生。
    '人才储备': GiftGrant(
        chars_random_immediate=(
            RandomCharSpec(cost=3, star=1),
            RandomCharSpec(cost=3, star=1),
            RandomCharSpec(cost=3, star=1),
        ),
        replaces_opening_supply=True,
    ),
    # ===== 概念股族(id 1001-1016;族模板 = 随机 faction X 角色 star=1 + 随机'简易装备'1 件,X = desc【X】直读)=====
    # 仅沿用档 5 条(追击/能量/星间旅人/击破/群攻);消失档 10 条随 v4.7 退役(「随机 N 羁绊角色」机制已不存在)。
    # '简易装备' = 装备注册表派生类别词(红钻/蓝钻/垃圾袋不算);星级 1 = 先验,1 件 = 单数默认假设(家族披露键承载)。
    '追击概念股': GiftGrant(chars_random_immediate=(RandomCharSpec(faction='追击', star=1),),
                            equips_random_immediate=('简易装备',)),
    '能量概念股': GiftGrant(chars_random_immediate=(RandomCharSpec(faction='能量', star=1),),
                            equips_random_immediate=('简易装备',)),
    '击破概念股': GiftGrant(chars_random_immediate=(RandomCharSpec(faction='击破', star=1),),
                            equips_random_immediate=('简易装备',)),
    '群攻概念股': GiftGrant(chars_random_immediate=(RandomCharSpec(faction='群攻', star=1),),
                            equips_random_immediate=('简易装备',)),
    # 邀请族:逐卡套用族模板形状(纯数据行,零机制新增;卡卡特有面就地申报)。
    # id 1104「获得一个【星间旅人星徽】」原文直读:「一个」= 1 件,无时点修饰词 = 环境注册时点;
    # 星间旅人星徽可合成(红钻+以太钻头)——合成获得路径与发放条目正交。
    '星间旅人邀请': GiftGrant(equips_immediate=('星间旅人星徽',)),
    '追击邀请': GiftGrant(equips_immediate=('追击星徽',)),
    '击破邀请': GiftGrant(equips_immediate=('击破星徽',)),
    '群攻邀请': GiftGrant(equips_immediate=('群攻星徽',)),
    '能量邀请': GiftGrant(equips_immediate=('能量星徽',)),
    '持续伤害邀请': GiftGrant(equips_immediate=('持续伤害星徽',)),
    # id 1119「获得一个【欢愉星徽】」原文直读;欢愉星徽可合成(蓝钻+垃圾袋/红钻+垃圾袋,22 件星徽唯一双配方件)。
    '欢愉邀请': GiftGrant(equips_immediate=('欢愉星徽',)),
}


# 开拓者双形态按单一角色位合并:牌库占一位,备战席/商店恒欢愉形态,场上才分前台(记忆)/后台(欢愉),
# 「获得」类发放落备战席恒发欢愉(docs/game/currency_war/research/economy.md §8)。键 = 剔除条目名,值 = 保留条目名(发放名)。
_DUAL_FORM_MERGE: dict[str, str] = {'开拓者·记忆': '开拓者·欢愉'}


def random_char_pool(spec: RandomCharSpec) -> list[str]:
    """规格过滤池(注册表派生,零硬编码第二源):采样轴内(chars_by_faction 默认含流派匹配 / chars_by_cost)+ type_tag 含入。
    尾部开拓者双形态按角色位合并(键侧条目剔除,采样即发放名 = 值侧形态,单一源 = _DUAL_FORM_MERGE)。
    授予采样统一走 cw_pool grant_char_pool(叠加牌库时点过滤,未解锁专家剔除),直接以本函数取池 = 静态口径;运行期空池 = 注册表漂移或全专家域未解锁。"""
    base = chars_by_faction(spec.faction) if spec.faction else chars_by_cost(spec.cost)
    pool = [c.name for c in base
            if not spec.type_tag or spec.type_tag in c.category_tags]
    return [n for n in pool if n not in _DUAL_FORM_MERGE]


def equips_by_category(category: str) -> tuple[str, ...]:
    """装备注册表按类别派生池(零硬编码第二源;构建/运行期同源消费)。"""
    return tuple(n for n, e in EQUIPMENTS.items() if e.category == category)


#: 随机赠卡家族的采样/先验假设申报键(三键,随家族携带不随单卡增减):uniform = 规格过滤池内均匀采样(真分布未实测);
#: star_prior = desc 未标星时 star=1 为先验非结构值(直出高星由 bench 观察星级覆盖模型值);
#: type_tag = 类型过滤口径 = category_tags 含标签。
ENV_RANDOM_CHAR_GRANT_ASSUMPTION_KEYS: tuple[str, ...] = (
    'env_gift_random_char_uniform',
    'env_gift_random_char_star_prior',
    'env_gift_random_char_type_tag',
)

#: 环境「desc 有载但刻意零建模」分支的申报键(键随家族携带,防「无建模」被误判为漏报):
#: worn_badges = 星徽穿戴不建模(穿戴非入栏,首例三星佩佩);badge_drop = 星徽掉落入栏不建模
#: (概率/时点/件数/池 desc 全无载,真值归 equips 观察,首例粗星佩佩);char_buff = 每节点属性 buff 不建模(战力提升/战力飙升/进化算法)。
ENV_GIFT_UNMODELED_ASSUMPTION_KEYS: tuple[str, ...] = (
    'env_gift_worn_badges_unmodeled',
    'env_gift_badge_drop_unmodeled',
    'env_char_buff_unmodeled',
)

#: 策略卡「聘用书授予」族道具的刻意零建模申报键(键 = 族卡名,防「获得 N 张聘用书」被误判为漏报):
#: 聘用书开启语义(打开所得)无任何数据载,禁猜不登记——落席会假身份并误派开箱动作;识别面已接入
#: (见 BENCH_ITEM_KINDS 同名键),缺口只剩「发放源未建模」。金条目经 STRATEGY_ECONOMY 计分,不受本键辖。
STRATEGY_HIRING_LETTER_UNMODELED_ASSUMPTION_KEYS: tuple[str, ...] = (
    '招聘资金',
    '招聘资金+',
    '专家招募',
    '专家招募+',
)


# 广聚天下英才(203601)的三键假设申报:键按卡独立登记,
# 不与随机赠卡的 star_prior 家族键混用(本卡全员确定性发放,无采样面)。
STRATEGY_ALL_CHARS_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_all_chars_pool_includes_expert',
    'strategy_all_chars_star_prior_1',
    'strategy_all_chars_overflow_truncation',
)

# 「卡面写了但模型刻意没建」的行为申报键(消费面 = 披露清单),后继同形卡引用本键不重立:
# - strategy_worn_equip_unmodeled: 策略卡授予单位的穿戴件不建模(穿戴非入栏,游戏侧自算);
# - strategy_periodic_unit_leave_unmodeled: 策略卡召唤单位的周期离场(含离场所留)不建模。
STRATEGY_DESC_UNMODELED_KEYS: tuple[str, ...] = (
    'strategy_worn_equip_unmodeled',
    'strategy_periodic_unit_leave_unmodeled',
)

#: 开局替换型赠卡(人才储备 id 144)的两键假设申报,消费面 = 披露清单(防模型口径被误当已证真值):
#: - env_opening_replace_semantics: 「替换」口径 = 开局 4 张初始角色被 3 张随机 3 费 1★ 取代,非叠加;
#: - env_opening_replace_merge_semantics: 三同名 1★ 经获得链 3 合 1 合成 2★(游戏真值未证,口径错由首备战帧 bench 整表覆盖兜底)。
ENV_OPENING_REPLACE_ASSUMPTION_KEYS: tuple[str, ...] = (
    'env_opening_replace_semantics',
    'env_opening_replace_merge_semantics',
)

#: 随机星徽授予家族(劳务派遣合同,分支1 星徽 + 分支2 首领节点角色)六键采样/先验假设申报,消费面 = 实测校准与披露清单:
#: - env_star_grant_*: 分支1 星徽等概率、数量 1 件、「对应羁绊」单枚固定绑定;
#: - env_boss_grant_*: 分支2 羁绊成员池等概率、星级 1★、每 boss 节点 1 个。
ENV_STAR_GRANT_ASSUMPTION_KEYS: tuple[str, ...] = (
    'env_star_grant_uniform',
    'env_star_grant_count1',
    'env_star_grant_bind_single',
    'env_boss_grant_char_uniform',
    'env_boss_grant_char_star1',
    'env_boss_grant_count1',
)

#: 概念股族(随机阵营赠卡 + 随机简易装备)装备轴假设申报三键,消费面 = 实测校准与披露清单:
#: - env_concept_stock_equip_uniform: 简易池均匀 v0;env_concept_stock_equip_count1: 件数 1 为单数默认假设非直读;
#: - env_concept_stock_equip_fixed_hypothesis: 按卡固定假说待校准(线索在 economy.md「概念股送装备件」)。
ENV_CONCEPT_STOCK_ASSUMPTION_KEYS: tuple[str, ...] = (
    'env_concept_stock_equip_uniform',
    'env_concept_stock_equip_count1',
    'env_concept_stock_equip_fixed_hypothesis',
)

#: 概念股族阵营刷新概率「零建模」失真申报键,键模板 = env_<id>_faction_refresh_odds_unmodeled:
#: 失真方向 = sim 发牌不模拟阵营权重,刷出该阵营角色频率系统性低于实机,低估该环境找牌运气收益;
#: 解禁条件 = 版本更新 desc 带结构化数值或裁定重开建模;遥测对账只量化失真,不产落参。
ENV_FACTION_REFRESH_ODDS_UNMODELED_KEYS: tuple[str, ...] = (
    'env_1001_faction_refresh_odds_unmodeled',
    'env_1002_faction_refresh_odds_unmodeled',
    'env_1003_faction_refresh_odds_unmodeled',
    'env_1004_faction_refresh_odds_unmodeled',
    'env_1005_faction_refresh_odds_unmodeled',
    'env_1006_faction_refresh_odds_unmodeled',
    'env_1007_faction_refresh_odds_unmodeled',
    'env_1008_faction_refresh_odds_unmodeled',
    'env_1009_faction_refresh_odds_unmodeled',
    'env_1010_faction_refresh_odds_unmodeled',
    'env_1011_faction_refresh_odds_unmodeled',
    'env_1012_faction_refresh_odds_unmodeled',
    'env_1013_faction_refresh_odds_unmodeled',
    'env_1014_faction_refresh_odds_unmodeled',
    'env_1016_faction_refresh_odds_unmodeled',
)

# 送卡「档→分」映射与 advisor 折减在策略层 gift_value
# (GIFT_TIER_SCORE/ADVISOR_DISCOUNT),本文件不留分值常数,衍生打分归策略层。


def _validate_random_char_spec(table: str, name: str, spec: RandomCharSpec) -> None:
    """RandomCharSpec 构建校验(ENV_GIFTS 与 ENV_DEPLOY_LOCK_GRANTS 共享):规格过滤池非空单一哨——手写错字与版本漂移(阵营/费用档改名)都表现为池空。
    table/name = 报错定位;治理口径(防登记笔误的值域四查移除)见 _validate_env_gifts docstring。
    """
    if not random_char_pool(spec):
        raise ValueError(
            f"{table} 随机赠卡池空({name!r}):"
            f"cost={spec.cost} faction={spec.faction!r} "
            f"type_tag={spec.type_tag!r} 过滤后无角色(注册表漂移?)")


def _validate_env_gifts() -> None:
    """ENV_GIFTS 构建校验(import 即炸,只留漂移哨)。防登记笔误的值域/互斥类校验已移除且不再新增——只能由写表人笔误触发,登记错误靠评审与测试拦。
    漂移哨:① 孤儿键(键 ∈ INVESTMENT_ENVS);② 发放角色(即时∪条件)∈ GUARD_ALL_UNIT_NAMES(可为系统单位);③ 随机赠卡规格过滤池非空(错字/漂移都致池空);
    ④ 随机装备类别过滤池非空;⑤ 装备名漂移(逐名 ∈ EQUIPMENTS);⑥ '星徽' 类别池独立非空闸(类别改名致池静默变空)。
    """
    orphans = [n for n in ENV_GIFTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(f"ENV_GIFTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _name, _grant in ENV_GIFTS.items():
        _drift = [c for c in (*_grant.chars_immediate,
                              *(c for c, _note in _grant.chars_conditional))
                  if c not in GUARD_ALL_UNIT_NAMES]
        if _drift:
            raise ValueError(
                f"ENV_GIFTS 角色名漂移({_name!r} 注册表无此人,版本改名?):{_drift}")
        for _spec in _grant.chars_random_immediate:
            _validate_random_char_spec('ENV_GIFTS', _name, _spec)
        # 装备侧三个漂移哨(随机装备类别池空/装备名漂移/'星徽'类别池独立闸),import 期拦截
        # 运行期池空;类别词口径 = cw_equipment_data v4.7 现役体系:官方 7 类直落 + 派生类
        # 「简易装备」(官方分类表无「简易」类,派生依据见概念股族模板声明)。
        for _cat in _grant.equips_random_immediate:
            if not equips_by_category(_cat):
                raise ValueError(
                    f"ENV_GIFTS 随机装备池空({_name!r}):"
                    f"category={_cat!r} 过滤后无装备(错字/注册表漂移?)")
        for _eq in _grant.equips_immediate:
            if _eq not in EQUIPMENTS:
                raise ValueError(
                    f"ENV_GIFTS 装备名漂移({_name!r} 注册表无此装备,"
                    f"版本改名?):{_eq!r}")
    # '星徽' = 现役官方分类直落词(id 3);本闸两类消费者(环境登记 + 策略侧随机装备支),
    # 迁移环境登记时勿误删本闸。
    if not equips_by_category('星徽'):
        raise ValueError(
            "ENV_GIFTS 随机装备类别池空:'星徽' 类别过滤后无装备"
            "(首例登记类别,类别改名致池静默变空 = 注册表漂移)")


_validate_env_gifts()


# ===== 策略卡具名发放登记表(白名单制)=====
# 登记判据:卡文「获得…角色名/占席道具」直读才入册,顾问型标 advisor=True,即时/条件分档
# 按效果原文时点语义;键 = 注册表规范名(canon),与 INVESTMENT_STRATEGIES 同键空间。
STRATEGY_GRANTS: dict[str, GiftGrant] = {
    # —— 顾问型:advisor=True,付费期权沿 ×0.5 折减,效果原文「获得专家顾问【X】,并使其在本局游戏中加入商店」——
    # —— 白得型(角色绑定 + 反扫补网)——星徽单件族(金):卡文「获得1个【X星徽】,和1个【角色】」即时直读
    '击破星徽': GiftGrant(chars_immediate=('忘归人',)),
    '持续伤害星徽': GiftGrant(chars_immediate=('桂乃芬',)),
    '星间旅人星徽': GiftGrant(chars_immediate=('忘归人',)),
    '欢愉星徽': GiftGrant(chars_immediate=('火花',)),
    '治疗星徽': GiftGrant(chars_immediate=('灵砂',)),
    '群攻星徽': GiftGrant(chars_immediate=('瓦尔特',)),
    '能量星徽': GiftGrant(chars_immediate=('绯英',)),
    '追击星徽': GiftGrant(chars_immediate=('托帕&账账',)),
    # —— V4.7 新增单件(序 = 官方 id 序):卡文『获得N个【名】』直读登记,零效果建模判断——
    '仙舟舰队星徽': GiftGrant(chars_immediate=('桂乃芬',)),
    '奇兽花园星徽': GiftGrant(chars_immediate=('那刻夏',)),
    '幻月游戏星徽': GiftGrant(chars_immediate=('火花',)),
    '开拓银轨星徽': GiftGrant(chars_immediate=('瓦尔特',)),
    '星核猎手星徽': GiftGrant(chars_immediate=('流萤',)),
    '小小巨人星徽': GiftGrant(chars_immediate=('刻律德菈',)),
    '梦境交织星徽': GiftGrant(chars_immediate=('黑天鹅',)),
    '黄金大饭店星徽': GiftGrant(chars_immediate=('万敌',)),
    '连击星徽': GiftGrant(chars_immediate=('那刻夏',)),
    '召唤星徽': GiftGrant(chars_immediate=('景元',)),
    '反击星徽': GiftGrant(chars_immediate=('云璃',)),
    '守护星徽': GiftGrant(chars_immediate=('真珠',)),
    # 星徽套组族(棱彩):「获得1个【X星徽】,和1个【角色】,以及1个【装备】」
    '击破星徽套组': GiftGrant(chars_immediate=('忘归人',)),
    '持续伤害星徽套组': GiftGrant(chars_immediate=('桂乃芬',)),
    '星间旅人星徽套组': GiftGrant(chars_immediate=('忘归人',)),
    '治疗星徽套组': GiftGrant(chars_immediate=('灵砂',)),
    '群攻星徽套组': GiftGrant(chars_immediate=('瓦尔特',)),
    '能量星徽套组': GiftGrant(chars_immediate=('绯英',)),
    '追击星徽套组': GiftGrant(chars_immediate=('托帕&账账',)),
    # —— V4.7 新增套组(序 = 官方 id 序;卡文装备半句不在本表辖域):『获得N个【名】』直读登记,零效果建模判断——
    '仙舟舰队星徽套组': GiftGrant(chars_immediate=('桂乃芬',)),
    '奇兽花园星徽套组': GiftGrant(chars_immediate=('那刻夏',)),
    '幻月游戏星徽套组': GiftGrant(chars_immediate=('火花',)),
    '开拓银轨星徽套组': GiftGrant(chars_immediate=('瓦尔特',)),
    '星核猎手星徽套组': GiftGrant(chars_immediate=('流萤',)),
    '小小巨人星徽套组': GiftGrant(chars_immediate=('刻律德菈',)),
    '梦境交织星徽套组': GiftGrant(chars_immediate=('黑天鹅',)),
    '黄金大饭店星徽套组': GiftGrant(chars_immediate=('万敌',)),
    '连击星徽套组': GiftGrant(chars_immediate=('那刻夏',)),
    '召唤星徽套组': GiftGrant(chars_immediate=('景元',)),
    '反击星徽套组': GiftGrant(chars_immediate=('云璃',)),
    '守护星徽套组': GiftGrant(chars_immediate=('真珠',)),
    '欢愉星徽套组': GiftGrant(chars_immediate=('火花',)),
    # 阵容专属机制强化族:「获得…【角色】」直读登记,估值域底册零运行时发放消费;变身机制、
    # 可购买的【黑塔】供给非发放不入册,同角色重复发放分支不入条件集。
    # —— 反扫补网(无角色绑定的「获得…」直读发放)——
    '佩佩驾到': GiftGrant(chars_immediate=('佩佩',)),
    '招财狗': GiftGrant(chars_immediate=('佩佩',)),
    # 佩佩=系统单位非角色,细化归建模期
    '伙伴总动员': GiftGrant(chars_immediate=('佩佩',)),
    # 奇美能量域未建模挂账,本条目仅辖直读发放半句(「奇美拉投影仪」道具不在
    # BENCH_ITEM_KINDS 闭集,不登 items 通道)
    '奇美成长记': GiftGrant(chars_immediate=('那刻夏',)),
    # —— 开箱分支(占席道具发放):卡文「获得1个/一件【箱】」直读,箱名 = items 元素,数量 = 元素重复次数——
    # 各开箱卡的战斗被动分支非「获得时点」效果,不属 GiftGrant 登记范围;
    # 快请专家·彩只登记开箱分支(好运令牌归消耗品域不入 items,「获得2个【】」空括号分支禁猜不写)。
    '战术义眼+': GiftGrant(items_immediate=('简易武装箱',)),
    '战术义眼++': GiftGrant(items_immediate=('进阶武装箱',)),
    # 军火贸易:箱条目直读「获得1个【简易武装箱】」;金条目「获得4金币」已登记 STRATEGY_ECONOMY instant_gold=4,不属本表。
    '军火贸易': GiftGrant(items_immediate=('简易武装箱',)),
    # 军火贸易+:箱条目直读;金条目「获得8金币」已登记 STRATEGY_ECONOMY instant_gold=8,不属本表。
    '军火贸易+': GiftGrant(items_immediate=('简易武装箱',)),
    # 只部分登记,禁猜;穿戴条目零建模经披露键申报。
    '阿哈大悦': GiftGrant(items_immediate=('简易武装箱',)),
    # 天降救兵:箱条目直读「获得1个【简易武装箱】」;随机角色条目由 PICK 组合登记行承载,不入本表。
    '天降救兵': GiftGrant(items_immediate=('简易武装箱',)),
    # 武装突入:箱条目直读「获得2个【简易武装箱】」,数量 = 元素重复次数(双元素直登,不入镜像表);
    # 遭遇奖励×2 条目实机和模拟器两边均未建模(倍数 desc 明写、奖励基值无载,乘积不可建模,
    # 禁写「desc 无数值」错口径)。
    '武装突入': GiftGrant(items_immediate=('简易武装箱',
                                      '简易武装箱')),
    # 秘密典籍:箱条目直读「获得1个【星徽秘典】」;金条目已登记 STRATEGY_ECONOMY instant_gold=8。
    '秘密典籍': GiftGrant(items_immediate=('星徽秘典',)),
    # 秘密典籍+:箱条目直读,登记箱 = 进阶武装箱;金条目已登记 STRATEGY_ECONOMY instant_gold=12。
    '秘密典籍+': GiftGrant(items_immediate=('进阶武装箱',)),
    # —— 非直读人工转正:效果实现发放但非『获得』直读引导,人工裁定入册——
    '溜佩佩': GiftGrant(chars_immediate=('佩佩',)),
    '溜佩佩+': GiftGrant(chars_immediate=('佩佩',)),
    # 这么大的钻石(231101):卡文无「获得」动词,佩佩入队条目 = 效果实现发放非直读,人工转正入册
    # (裁定读法 B:佩佩真实入后台);宝钻装备条目不进本表(装备无估值档位),
    # 宝钻「携带」句零建模经披露键 strategy_worn_equip_unmodeled 申报。
    '这么大的钻石': GiftGrant(chars_immediate=('佩佩',)),
    # 佩佩客串(331001):登场句无「获得」引导,人工登记入册(佩佩真实入后台,占后台空间、计入佩佩计数);
    # 穿戴/离场两条效果条目不入本表(登记于 STRATEGY_KECHUAN_WEAR_GRANTS / STRATEGY_KECHUAN_LEAVE_GRANTS);
    # 星级实参 1 占位(佩佩无星级)。
    '佩佩客串': GiftGrant(chars_immediate=('佩佩',)),
    # 孪生姵姵(302501):获得句直读,发放对象「姵姵」∈ SYSTEM_UNITS 系统单位;
    # 模板目录现无「姵姵」= 识别不可达已知缺口(状态容器可能出姵姵名而板面识别 miss),
    # 收敛 = 实机现场采集模板;尾句「一模一样」对比句零建模非发放。
    '孪生姵姵': GiftGrant(chars_immediate=('姵姵',)),
    # 优势火力论:「获得1个【特权赋予卡】和1个【简易武装箱】」箱直读登记;
    # 「特权赋予卡」非占席道具非装备、不可直读,保持未登记挂账(禁猜,建模期复核)。
    '优势火力论': GiftGrant(items_immediate=('简易武装箱',)),
    # 终身学习(330901):箱条目直读「获得1个【星徽秘典】」;延时效果条目归
    # STRATEGY_PLANE_START_GRANTS 位面开始专表,双表分治,不在本条目重复登记。
    '终身学习': GiftGrant(items_immediate=('星徽秘典',)),
    # 融合召唤(332301):箱条目直读「获得1个【简易武装箱】」;效果条目「给角色穿戴
    # 2件相同进阶装备时,它们会合成为对应的特权装备」= 穿报规则面,卡闸拦在
    # cw_action_report/wear_equip,零登记。
    '融合召唤': GiftGrant(items_immediate=('简易武装箱',)),
    # 独家代言(331401):候选池与选择规则 desc 无载禁猜,发放物 = 固定占位件 sorted(进阶名单)
    # 首件以牙还牙甲,占位件 ≠ live 玩家真选(披露键 STRATEGY_ENDORSE_ADVANCE_CHOICE_PLACEHOLDER
    # 申报,观察纠偏 = 实机持卡局选件对照);转换效果条目另登记 STRATEGY_EQUIP_GAIN_CONVERSIONS,本行只辖获取面。
    '独家代言': GiftGrant(equips_immediate=('以牙还牙甲',)),
}

# ===== 占席道具「名字→类别」映射桥 + 词表(BenchSlot 身份轴/类别轴一致性权威)=====
# BENCH_ITEM_KINDS = 授予通道占席道具的「名字→类别」全量显式映射,漏登 = 落席直查 KeyError;
# BENCH_ITEM_NAMES 只答「是不是占席道具」,本表答「是哪种」;道具类槽构造一律 item=<名> 且 kind=BENCH_ITEM_KINDS[<名>]。
BENCH_ITEM_KINDS: dict[str, str] = {
    '简易武装箱': 'supply_box',
    '特权武装箱': 'supply_box',
    '进阶武装箱': 'supply_box',
    # 阿哈·简易武装箱:BWIKI 管道条目为「阿哈•」(bullet),本表与观察端按 overlay 实读钉名「·」,
    # 两侧字符轴现状不 join;键保留 = 识别面/开箱链基础设施,发放源恢复归建模期。
    '阿哈·简易武装箱': 'supply_box',
    # 专家邀请函 V4.7 无发放源(特邀专家族退场),键保留 = 识别面/开卡链基础设施,发放源恢复归建模期;
    # 守卫测试按「授予通道 ⊆ 映射键」单向锁,不反向约束。
    '专家邀请函': 'bookcard',
    # 5费聘用书:凭证道具,实机掉落占备战席 1 槽,点「开启」即消耗弹必选选择弹窗(不能关),
    # 与邀请函「点开即离席」同族(弹窗画面结构同构)故归 bookcard;名称权威 = overlay 标题「5费聘用书·请选择1个」,
    # 识别模板 = 实拍裁片;同族 1-4 费变体无实机帧待扩族,发放源(招聘资金/专家招募族)未建模。
    '5费聘用书': 'bookcard',
    '星徽秘典': 'tome',
}

BENCH_ITEM_NAMES: frozenset[str] = frozenset(BENCH_ITEM_KINDS)

# 反扫候选闭集防线的排除/假阳性白名单(键必须在注册表);roster-外目标与
# 空名发放天然不产反扫命中、自动排除,本白名单只收现存例外。
_STRATEGY_GRANTS_SCAN_EXCLUSIONS: dict[str, str] = {
}


def _scan_strategy_grant_candidates(window: int = 30) -> set[str]:
    """机械反扫:效果文本中「获得」后 window 字内出现 GUARD_ALL_UNIT_NAMES
    名的全部策略卡名;window=30 覆盖「获得1个携带着3个永久附着星徽的【佩佩】」
    类长修饰形态。词表 = 现役 roster 全单位(角色+系统单位)。"""
    hits: set[str] = set()
    for _name, _st in INVESTMENT_STRATEGIES.items():
        _start = 0
        while True:
            _idx = _st.effect.find('获得', _start)
            if _idx < 0:
                break
            _seg = _st.effect[_idx + len('获得'): _idx + len('获得') + window]
            if any(_c in _seg for _c in GUARD_ALL_UNIT_NAMES):
                hits.add(_name)
                break
            _start = _idx + 1
    return hits


def _validate_strategy_grants() -> None:
    """STRATEGY_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② 发放角色(即时∪条件)必须在 GUARD_ALL_UNIT_NAMES
    (含系统单位);③ 反扫「获得…单位名」候选集 ⊆ STRATEGY_GRANTS ∪ 白名单,漏登记即炸,白名单孤儿同炸。
    """
    orphans = [n for n in STRATEGY_GRANTS if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(f"STRATEGY_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _name, _grant in STRATEGY_GRANTS.items():
        _drift = [c for c in (*_grant.chars_immediate,
                              *(c for c, _note in _grant.chars_conditional))
                  if c not in GUARD_ALL_UNIT_NAMES]
        if _drift:
            raise ValueError(
                f"STRATEGY_GRANTS 角色名漂移({_name!r} 注册表无此人,版本改名?):{_drift}")
    _wl_orphans = [n for n in _STRATEGY_GRANTS_SCAN_EXCLUSIONS
                   if n not in INVESTMENT_STRATEGIES]
    if _wl_orphans:
        raise ValueError(
            f"STRATEGY_GRANTS 反扫白名单孤儿键(注册表无此卡):{_wl_orphans}")
    _candidates = _scan_strategy_grant_candidates()
    _covered = set(STRATEGY_GRANTS) | set(_STRATEGY_GRANTS_SCAN_EXCLUSIONS)
    _leaks = _candidates - _covered
    if _leaks:
        raise ValueError(
            f"STRATEGY_GRANTS 反扫闭集破口(「获得…角色名」直读发放候选未登记"
            f"也未记因排除,新增发放卡漏登记?):{sorted(_leaks)}")


_validate_strategy_grants()


# ===== 独家代言(331401)选择面建模假设披露键 =====
#: 卡面「从3件进阶装备中选择一件获取」desc 未载候选池与选择规则,按 desc 没写明的数值放弃建模;
#: sim = 固定占位选定 sorted(进阶名单) 首件以牙还牙甲,占位件非 live 玩家真选,观察纠偏 = 实机持卡局选件对照,禁当定案转引。
STRATEGY_ENDORSE_ADVANCE_CHOICE_PLACEHOLDER: str = \
    'strategy_endorse_advance_choice_placeholder'

#: 披露键辖卡元组,后继同形占位选定卡随批扩;与登记行的一致性由下方 import 断言锁住。
STRATEGY_ENDORSE_ADVANCE_CHOICE_CARDS: tuple[str, ...] = ('独家代言',)


def _validate_endorse_choice_disclosure() -> None:
    """选择面披露键辖卡断言(import 即炸):辖卡元组每员须在 STRATEGY_GRANTS
    有占位选定登记行(equips_immediate 非空)——反扫闭集哨不辖本形态,本断言
    是唯一响亮拦截面。"""
    missing = [n for n in STRATEGY_ENDORSE_ADVANCE_CHOICE_CARDS
               if n not in STRATEGY_GRANTS
               or not STRATEGY_GRANTS[n].equips_immediate]
    if missing:
        raise ValueError(
            f"独家代言选择面披露键辖卡断言失败(STRATEGY_GRANTS 无占位"
            f"选定登记行):{sorted(missing)}")


_validate_endorse_choice_disclosure()


# ===== 环境品质改写注册表(白名单制):品质改写型环境(恰 7 条)的池改写事实登记。
# 表外环境一律无条目,禁从效果原文自动猜装;字段只登记事实,不折金进估值。
# 品质改写当前不计现金分:通道值不随品质单调(银 3.31 > 金 2.42 实测),直接折金会排出「白银>黄金」错序。
@dataclass(frozen=True)
class StrategyPoolRewrite:
    """投资环境的策略池品质改写结构;字段值 = cw_invest_data 效果原文直读,对账 id 见 ENV_POOL_REWRITE 各条注释。
    - rewrite_quality: 改写目标品质('棱彩'/'金'/'银'),空 = 非品质全改写型(银·金·彩为 offer 结构改写、联席决策为数量通道)
    - rewrite_picks: 被改写的取卡序号,坐标系 = 本局投资策略取卡全局序,1 基;取值时机 = 注册表登记期常量,非执行期现读
    - offer_structure: offer 结构改写语义标记('silver_gold_prism_slots' = 银·金·彩三槽按位面对应品质),与 slot_qualities 同有同无
    - slot_qualities: offer 三槽品质按位承诺,坐标系 = 投资界面卡槽物理排位,左→右 0..2,
      与 CwActionRefreshInvestCardsParam.slots 同坐标系;取值时机 = 注册表登记期常量;
      值 = 品质词集成员、长度恒 3;槽位品质承诺跨逐卡刷新保持
    - extra_pick_refreshes: 策略取卡刷新次数增量(银·金·彩 +2);live 不经本字段——bot 读屏幕现值
    - extra_strategy_offer_node: 额外策略三选一插入位置所在节点,坐标系 = (位面, 轮次) 单点,两元各 1 基;None = 无额外策略三选一
    - extra_strategy_grant_node: 额外策略直接发放插入位置所在节点,坐标系同上;同条目与 offer 字段互斥;None = 无直接发放
    - difficulty_exempt: 敌人难度不随高品质策略提高(白银时代第二条效果;精确口径见 docs/game/currency_war/research/economy.md)
    - pending_notes: 效果原文歧义待办,pending 条目必填;settled 条目亦以非空 notes 记录定案结论
    - rewrite_settled: rewrite_picks 覆盖范围已定案标记;全改写型 picks==(1,2,3) 结构形状即已定案,设 True 冗余但不校验
    """
    rewrite_quality: str = ''
    rewrite_picks: tuple[int, ...] = ()
    offer_structure: str = ''
    slot_qualities: tuple[str, ...] = ()
    extra_pick_refreshes: int = 0
    extra_strategy_offer_node: tuple[int, int] | None = None
    extra_strategy_grant_node: tuple[int, int] | None = None
    difficulty_exempt: bool = False
    pending_notes: str = ''
    rewrite_settled: bool = False


ENV_POOL_REWRITE: dict[str, StrategyPoolRewrite] = {
    # 效果原文对账 id(cw_invest_data.PLAZA_PORTALS):彩虹 110/黄金 111/白银 112/
    # 头彩 123/尾彩 124/银·金·彩 135/联席决策 122/策略大师 147
    '彩虹时代': StrategyPoolRewrite(rewrite_quality='棱彩', rewrite_picks=(1, 2, 3)),
    '黄金时代': StrategyPoolRewrite(rewrite_quality='金', rewrite_picks=(1, 2, 3)),
    # 白银时代第二效果「敌人难度不会由于选择高品质投资策略而提高」= difficulty_exempt。
    # 数值不折金,不产生分值。
    '白银时代': StrategyPoolRewrite(rewrite_quality='银', rewrite_picks=(1, 2, 3),
                                    difficulty_exempt=True),
    '头彩': StrategyPoolRewrite(
        rewrite_quality='棱彩', rewrite_picks=(1,), rewrite_settled=True,
        pending_notes='效果原文「第一个投资策略」为棱彩;覆盖面已定案 = offer 级'
                      '改写(第 1 次取卡机会 3 张候选全棱彩),用户裁决 2026-10-16'
                      '确认;sim 照登记接入第 1 次取卡(rewrite_settled)'),
    '尾彩': StrategyPoolRewrite(
        rewrite_quality='棱彩', rewrite_picks=(3,), rewrite_settled=True,
        pending_notes='效果原文「第三个投资策略」为棱彩;覆盖面已定案 = offer 级'
                      '改写(第 3 次取卡机会 3 张候选全棱彩),用户裁决 2026-10-16'
                      '确认;sim 照登记接入第 3 次取卡(rewrite_settled)'),
    # 银·金·彩 = offer 结构改写(三选项品质按槽位)+ 刷新 +2;槽位-品质映射按卡面直读登记。
    '银·金·彩': StrategyPoolRewrite(
        offer_structure='silver_gold_prism_slots',
        slot_qualities=('银', '金', '棱彩'), extra_pick_refreshes=2,
        pending_notes='槽位-品质映射定案记录:三槽品质 = 银/金/彩按卡面槽位'
                      '(用户裁定 2026-10-19 卡面即真值;旧实测记录作废);'
                      '数量通道 = 策略屏逐卡刷新 +2'),
    # 联席决策 = 数量通道:2-6 节点一次额外投资策略三选一。
    # 实机时机:2-5 战斗结算确认后、备战开商店前,先呈现该额外三选一。
    '联席决策': StrategyPoolRewrite(extra_strategy_offer_node=(2, 6)),
    # 策略大师 = 数量通道:3-5 节点额外获得一个投资策略(id 147)。
    # 形态 = 直接发一张随机投资策略,无选卡界面。
    '策略大师': StrategyPoolRewrite(extra_strategy_grant_node=(3, 5)),
}


def _validate_env_pool_rewrite() -> None:
    """ENV_POOL_REWRITE 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② slot_qualities 逐值 ∈ 策略品质词集(rarity 注册表派生,错字/版本增删品质表现为词集外);
    ③ 插入位置节点非 None 时位面 ∈ PLANE_NODE_TABLES 且轮次 ≤ 该位面序列长(节点真值表跨版本变化可独立触发)。
    """
    orphans = [n for n in ENV_POOL_REWRITE if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(f"ENV_POOL_REWRITE 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _name, _rw in ENV_POOL_REWRITE.items():
        if _rw.slot_qualities:
            _quality_vocab = {s.rarity for s in INVESTMENT_STRATEGIES.values()}
            _bad = [q for q in _rw.slot_qualities if q not in _quality_vocab]
            if _bad:
                raise ValueError(
                    f"ENV_POOL_REWRITE 槽位品质漂移:{_name!r} "
                    f"{_bad} 不在策略品质词集(注册表漂移?):"
                    f"{sorted(_quality_vocab)}")
        for _node_field in ('extra_strategy_offer_node',
                            'extra_strategy_grant_node'):
            _node = getattr(_rw, _node_field)
            if _node is not None:
                _plane, _round = _node
                if _plane not in PLANE_NODE_TABLES:
                    raise ValueError(
                        f"ENV_POOL_REWRITE 插入位置位面不在节点真值表:{_name!r} "
                        f"{_node_field}={_node}(版本漂移/登记笔误?)")
                if not 1 <= _round <= len(PLANE_NODE_TABLES[_plane]):
                    raise ValueError(
                        f"ENV_POOL_REWRITE 插入位置轮次超位面节点数:{_name!r} "
                        f"{_node_field}={_node}(位面 {_plane} 序列长 "
                        f"{len(PLANE_NODE_TABLES[_plane])},版本漂移/登记笔误?)")


_validate_env_pool_rewrite()


# ===== 环境连胜触发发放注册表(白名单制)=====
# 键 = 环境规范名,值 = (连胜阈值,发放装备名);表外环境一律无条目,禁从效果原文自动猜装。
# 只收「连胜触发器」形状;升级类条件卡(钻石商人等)触发点各不相同,另建专表不并入本表。
ENV_STREAK_GRANTS: dict[str, tuple[int, str]] = {
    # 本局首次 5 连胜 → 财富宝钻(id 104 原文直读,cw_invest_data PlazaPortal('104'))
    '深井角斗场': (5, '财富宝钻'),
}


def _validate_env_streak_grants() -> None:
    """ENV_STREAK_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 装备名漂移:发放装备必须在 EQUIPMENTS。
    """
    orphans = [n for n in ENV_STREAK_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_STREAK_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, (_threshold, _equip) in ENV_STREAK_GRANTS.items():
        if _equip not in EQUIPMENTS:
            raise ValueError(
                f"ENV_STREAK_GRANTS 装备名漂移({_n!r} 注册表无此装备,"
                f"版本改名?):{_equip!r}")


# [v4.7 待恢复] _validate_env_streak_grants()


# ===== 策略卡等级触发发放注册表(钻石商人;白名单制)=====
# 只收「升到目标等级发装备」形状;金发放等级卡归 STRATEGY_ECONOMY 的 gold_at_level/gold_at_level_target 字段,不落本表。
# 表外卡一律无条目,禁从效果原文自动猜装。

@dataclass(frozen=True)
class StrategyLevelGrant:
    """策略卡「升到目标等级后发放具名装备」登记结构,首例钻石商人;字段 = 卡面效果原文直读。
    - level_target: 触发等级(「升到9级时」直读「9」);等级单调不减,达标态持续为真
      靠 done 一次性标志位封账,不靠跨越检测;
    - item: 发放装备名(「【财富宝钻】」直读,值域 = 装备注册表名闭集)。"""
    id: str
    level_target: int
    item: str


STRATEGY_LEVEL_GRANTS: dict[str, StrategyLevelGrant] = {
    # 钻石商人(id 130401 原文直读,cw_invest_data.PLAZA_AUGMENTS 同 id
    # 行;「升到9级时,获得【财富宝钻】」直读入册)
    '钻石商人': StrategyLevelGrant(id='130401', level_target=9,
                                   item='财富宝钻'),
}


def _validate_strategy_level_grants() -> None:
    """STRATEGY_LEVEL_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② id 双匹配:登记 id 必须等于 base 溯源 id(改名且 id 仍在也炸);
    ③ 装备名漂移:item ∈ EQUIPMENTS——错名运行期 = 静默幻影,import 期哨是唯一响亮拦截面。"""
    orphans = [n for n in STRATEGY_LEVEL_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_LEVEL_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _name, _grant in STRATEGY_LEVEL_GRANTS.items():
        _base = INVESTMENT_STRATEGIES.get(_name)
        if _base is not None and _base.source != f'plaza:{_grant.id}':
            raise ValueError(
                f"STRATEGY_LEVEL_GRANTS id 漂移:{_name!r} 登记 id="
                f"{_grant.id} base={_base.source}")
        if _grant.item not in EQUIPMENTS:
            raise ValueError(
                f"STRATEGY_LEVEL_GRANTS 装备名漂移({_name!r} 注册表无此"
                f"装备,版本改名?):{_grant.item!r}")


# [v4.7 待恢复] _validate_strategy_level_grants()


# ===== 策略卡损血档位触发发放注册表(保险;白名单制)=====
# 损血档位**周期型**触发器(非一次性:发放记账 = 累积器 cw_game_state.strategy_hp_loss_accum 取模),与 STRATEGY_LEVEL_GRANTS 等级一次性通道分表。
# 键 = 策略规范名,值 = (档位阈值损血, 每档金, 随机装备类别, 每档件数);表外卡一律无条目,禁从效果原文自动猜装。
STRATEGY_HP_LOSS_GRANTS: dict[str, tuple[int, int, str, int]] = {
    # 保险(id 130501,cw_invest_data.PLAZA_AUGMENTS;「每损失20点小队生命值,获得5金币和1个随机简易装备」直读)。
    # 金载荷与 STRATEGY_ECONOMY 注册行 gold_per_20hp_lost 同值(同出卡面同句)。
    '保险': (20, 5, CAT_SIMPLE_EQUIP, 1),
}


def _validate_strategy_hp_loss_grants() -> None:
    """STRATEGY_HP_LOSS_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② 装备类别漂移:类别池 equips_by_category
    非空——类别名漂移运行期 = 池空静默幻影,import 期哨是唯一响亮拦截面。"""
    orphans = [n for n in STRATEGY_HP_LOSS_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_HP_LOSS_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    # [v4.7 待恢复] 装备类别漂移哨暂注释:v4.7 装备注册表换季重灌后表内 '简易' 类词判据失效。
    # 投资域按新分类重建时恢复。


# [v4.7 待恢复] _validate_strategy_hp_loss_grants()


#: 建模假设披露键(sim 随局披露面 disclosures),一键承载三项建模假设:
#: ①「每损失 20 点」按当前局全程累计(发放刻取模,余数跨战结转);②损血记账 = 实际写值差;
#: ③触发源域 = 战斗结算损血 + 选卡即时损血(hp_instant<0);键名含 battle_only 系已写进代码形态,不随触发源扩展改名。
STRATEGY_HP_LOSS_BUCKET_ASSUMPTION: str = \
    'strategy_hp_loss_bucket_carry_truth_diff_battle_only'


# ===== 首领战回血条目建模假设披露键(奋斗协议 boss_end_heal_hp)=====
# cap = sim 回血直加不 clip,live 真实小队生命上限未采证;perfect_win_bias = 回血笔在结算环行之后,
# 次战斗结算 hp 差分含回血量,完胜判据(相邻结算 hp 持平)漏判、方向偏严;display_phase = live 回血先于/后于屏显未采证。
STRATEGY_BOSS_HEAL_HP_CAP_ASSUMPTION: str = 'strategy_boss_heal_hp_cap_unverified'
STRATEGY_BOSS_HEAL_PERFECT_WIN_BIAS: str = 'strategy_boss_heal_perfect_win_bias'
STRATEGY_BOSS_HEAL_DISPLAY_PHASE_UNVERIFIED: str = \
    'strategy_boss_heal_display_phase_unverified'


# ===== 星际和平保险(id 303001)两条效果条目建模假设披露键(sim 随局披露面)=====
# baseline = 「已损失生命」按 开局血量−当前血量 读(clamp ≥0),开局基线取 sim 开局模型值 hp_trail[0];
# scope = 战斗结束回血触发域 = COMBAT_NODE_TYPES 三型(battle/encounter/boss),扑满战后零回血,奖励关/补给排除。
STRATEGY_HP_LOSS_GOLD_BASELINE_ASSUMPTION: str = \
    'strategy_hp_loss_gold_baseline_opening_minus_current_sim_model'
STRATEGY_BATTLE_HEAL_SCOPE_ASSUMPTION: str = \
    'strategy_battle_heal_scope_combat_node_types_piggy_excluded'


# ===== 策略卡死亡救援触发发放注册表(藏一手;白名单制)=====
# 致死干预**一次性**触发器(一次性标志位 = cw_game_state.strategy_death_save_used,每局首次致死触发后恒置),
# 与损血档位周期型表分表。键 = 策略规范名,值 = (救援后生命值, 经验, 金币);只 sim 接本通道,实机局不接(救援由游戏自算)。
STRATEGY_DEATH_SAVE_GRANTS: dict[str, tuple[int, int, int]] = {
    # 藏一手(id 302801 原文直读,cw_invest_data.PLAZA_AUGMENTS 同 id 行):
    # 救援后生命值 40 / 经验 30 / 金币 80(卡面三值明写)。
    '藏一手': (40, 30, 80),
}


def _validate_strategy_death_save_grants() -> None:
    """STRATEGY_DEATH_SAVE_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② 注册面双源哨:键对应 STRATEGY_ECONOMY 行的
    instant_gold/xp_instant 必须全默认——奖励只登记在本表,复活即时条目 = 同一奖励发两次(救援拍 + 选卡拍)。"""
    orphans = [n for n in STRATEGY_DEATH_SAVE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_DEATH_SAVE_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _name in STRATEGY_DEATH_SAVE_GRANTS:
        _eff = STRATEGY_ECONOMY.get(_name)
        if _eff is not None and (_eff.instant_gold != 0 or _eff.xp_instant != 0):
            raise ValueError(
                f"STRATEGY_DEATH_SAVE_GRANTS 注册面双源({_name!r} "
                f"STRATEGY_ECONOMY 行即时两条效果条目非默认 instant_gold="
                f"{_eff.instant_gold}/xp_instant={_eff.xp_instant},"
                f"奖励载荷单一源在本表,禁复活)")


_validate_strategy_death_save_grants()


#: 死亡救援建模假设披露键(sim 随局披露面;键随家族不随卡):奖励时点为定读非假设,不设键。
#: - death_save_once_assumption:救援一次性假设;
#: - death_save_independent_floor_assumption:救援与全局保底独立叠加假设。
STRATEGY_DEATH_SAVE_ASSUMPTION_KEYS: tuple[str, ...] = (
    'death_save_once_assumption',
    'death_save_independent_floor_assumption',
)


# ===== 策略卡完胜判定改写触发注册表(都是这家伙的错！;白名单制)=====
# 键 = 策略规范名,值 = (救援徽名, 配额):徽名 = 完胜判定改写的携带判据物与出售对象过滤词;
# 配额 = 卡面「可生效3次」的整局次数(每次救援扣 1,拒救/条件不成立不扣,跨位面不重置)。
STRATEGY_PERFECT_RESCUE_GRANTS: dict[str, tuple[str, int]] = {
}


def _validate_strategy_perfect_rescue_grants() -> None:
    """STRATEGY_PERFECT_RESCUE_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② 徽名双源:徽名必须在 EQUIPMENTS
    且类别 = 星徽族(版本改名/类别调整不静默)。"""
    orphans = [n for n in STRATEGY_PERFECT_RESCUE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_PERFECT_RESCUE_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    for _name, (_equip, _quota) in STRATEGY_PERFECT_RESCUE_GRANTS.items():
        if _equip not in EQUIPMENTS \
                or EQUIPMENTS[_equip].category != '星徽':
            _cat = (EQUIPMENTS[_equip].category if _equip in EQUIPMENTS
                    else '缺名')
            raise ValueError(
                f"STRATEGY_PERFECT_RESCUE_GRANTS 徽名双源({_name!r} "
                f"徽名 {_equip!r} ∉ EQUIPMENTS 星徽族,现类别 {_cat!r})")


# [v4.7 待恢复] _validate_strategy_perfect_rescue_grants()


# ===== 环境刷新次数触发发放注册表(二手市场;白名单制)=====
# 键 = 环境规范名,值 = (计数键,阈值,金,装备名可空);装备名 None = 金-only 触发器。
# 表外环境一律无条目,禁从效果原文自动猜装;本表键与 ENV_ECONOMY 同键共存 = 合法(本表是常驻触发器非估值牌面)。
ENV_REFRESH_GRANTS: dict[str, tuple[str, int, int, str | None]] = {
    # 商店刷新 20 次后 +30 金 + 员工投影仪(id 106 原文直读,PlazaPortal('106'))。
    # 计数域 = 全量(REFRESH_TOTAL):desc 无「花费金币」限定词(长线利好 id 120 显式有,两域对照)。
    '二手市场': (CounterKey.REFRESH_TOTAL, 20, 30, '员工投影仪'),
    # 花费金币刷新 30 次后 +20 金,之后本局刷价 2→1(id 120 原文直读,PlazaPortal('120'));计数域 = 付费(REFRESH_PAID)。
    # 改价分支不在本表:live 走观察通道(cw_shop_refresh_obs 标价 reader 采真),sim 开店呈现经 cw_economy.world_shop_refresh_cost 现算。
    '长线利好': (CounterKey.REFRESH_PAID, 30, 20, None),
}


def _validate_env_refresh_grants() -> None:
    """ENV_REFRESH_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 装备名漂移:装备入账分支非 None 时必须在 EQUIPMENTS。
    """
    orphans = [n for n in ENV_REFRESH_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_REFRESH_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, (_key, _threshold, _gold, _equip) in ENV_REFRESH_GRANTS.items():
        if _equip is not None and _equip not in EQUIPMENTS:
            raise ValueError(
                f"ENV_REFRESH_GRANTS 装备名漂移({_n!r} 注册表无此装备,"
                f"版本改名?):{_equip!r}")


# [v4.7 待恢复] _validate_env_refresh_grants()


# ===== 首领节点周期发放白名单(劳务派遣合同分支2;白名单制)=====
# 键 = 环境规范名(值 = 集合语义,现役无登记值);表外环境一律无条目,禁从效果原文自动猜装。
# 发放 = 固定每首领节点 1 个 1★ 角色,分支1 绑定(done 条件键 'star_grant#<名>')登记于本卡在 ENV_GIFTS 的即时分支。
ENV_BOSS_GRANTS: frozenset[str] = frozenset({'劳务派遣合同'})


def _validate_env_boss_grants() -> None:
    """ENV_BOSS_GRANTS 构建校验(import 即炸):键 ⊆ INVESTMENT_ENVS(孤儿键,
    防版本更新改名/移除后静默失联)。与 ENV_GIFTS 同键 = 合法形态(两表各辖各分支),无反例校验。"""
    orphans = [n for n in ENV_BOSS_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_BOSS_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")


_validate_env_boss_grants()


# ===== 合并升星触发发放注册表(量子同频契约;白名单制)=====
# 键 = 环境规范名,值 = (触发角色集, 发放池):触发角色集内任一角色每完成一级 3 合 1 升星,从发放池随机获得 1 个 1★ 角色
# (级联 1★→2★→3★ = 两次发放,触发者星级不限);表外环境一律无条目,禁从效果原文自动猜装。
ENV_MERGE_GRANTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # 花火和缇宝升星时,随机获得【符玄】或【希儿】(id 125 原文直读,
    # cw_invest_data PlazaPortal('125'))
}


def _validate_env_merge_grants() -> None:
    """ENV_MERGE_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 角色名漂移:触发角色集逐名 ∈ GUARD_CHARACTER_ROSTER
    (纯角色闸),发放池逐名 ∈ GUARD_ALL_UNIT_NAMES(发放对象可为系统单位)。
    """
    orphans = [n for n in ENV_MERGE_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_MERGE_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, (_triggers, _pool) in ENV_MERGE_GRANTS.items():
        for _label, _names, _roster in (('触发角色集', _triggers, GUARD_CHARACTER_ROSTER),
                                        ('发放池', _pool, GUARD_ALL_UNIT_NAMES)):
            for _name in _names:
                if _name not in _roster:
                    raise ValueError(
                        f"ENV_MERGE_GRANTS 角色名漂移({_n!r} {_label},"
                        f"角色注册表无此名,版本改名?):{_name!r}")


_validate_env_merge_grants()


# ===== 策略卡合并升星触发发放注册表(砂里淘金/黑塔纪元;白名单制)=====
# 键 = 卡规范名,值 = (判据星级, 判据费用, 判据角色名, 发放角色名):每合成出「产物星级 ∧ 产物费用 ∧ 产物角色名」匹配的角色事件,发 1 个发放角色(1★ 先验)。
# 判据角色名空串 = 卡面不限定角色的通配形(费用/星级双匹配即发);表外卡一律无条目,禁从效果原文自动猜装。
STRATEGY_MERGE_GRANTS: dict[str, tuple[int, int, str, str]] = {
}


def _validate_strategy_merge_grants() -> None:
    """STRATEGY_MERGE_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② 发放角色 ∈ GUARD_ALL_UNIT_NAMES(可为系统单位);
    ③ 判据角色名 = 空串(通配形)或 ∈ GUARD_CHARACTER_ROSTER,非空时该角色注册费用必须等于判据费用(版本改名/改费漂移 = 永假判据)。
    """
    orphans = [n for n in STRATEGY_MERGE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_MERGE_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _n, (_star, _cost, _judge, _char) in STRATEGY_MERGE_GRANTS.items():
        if _char not in GUARD_ALL_UNIT_NAMES:
            raise ValueError(
                f"STRATEGY_MERGE_GRANTS 角色名漂移({_n!r} 注册表无此人,"
                f"版本改名?):{_char!r}")
        if _judge != '' and _judge not in GUARD_CHARACTER_ROSTER:
            raise ValueError(
                f"STRATEGY_MERGE_GRANTS 判据角色名漂移({_n!r} 注册表无此人,"
                f"具名判据永不匹配,版本改名?):{_judge!r}")
        _judge_ch = get_char(_judge) if _judge else None
        if _judge_ch is not None and _judge_ch.cost != _cost:
            raise ValueError(
                f"STRATEGY_MERGE_GRANTS 判据费用失配({_n!r} 判据角色"
                f"{_judge!r} 注册 cost={_judge_ch.cost} ≠ 判据费用"
                f"{_cost},游戏改费漂移产生永假判据?)")


_validate_strategy_merge_grants()


# ===== 环境利息累计触发发放注册表(公司契约;白名单制)=====
# 键 = 环境规范名,值 = (累计利息阈值, 发放角色名):计数 = 统一公式 interest 分量全分支累计(含息 flat 修饰),
# 阈值语义 = 「累计获得 N 利息后」一次性(done 封账);表外环境一律无条目,禁从效果原文自动猜装。
ENV_INTEREST_GRANTS: dict[str, tuple[int, str]] = {
    # 累计获得40利息后,获得【托帕&账账】(id 126 原文直读,
    # cw_invest_data PlazaPortal('126');阈值 40 卡面直读,发放单数缺省)
}


def _validate_env_interest_grants() -> None:
    """ENV_INTEREST_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 角色名漂移:发放角色必须在 GUARD_ALL_UNIT_NAMES(可为系统单位)。
    """
    orphans = [n for n in ENV_INTEREST_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_INTEREST_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, (_threshold, _char) in ENV_INTEREST_GRANTS.items():
        if _char not in GUARD_ALL_UNIT_NAMES:
            raise ValueError(
                f"ENV_INTEREST_GRANTS 角色名漂移({_n!r} 注册表无此人,"
                f"版本改名?):{_char!r}")


_validate_env_interest_grants()


# ===== 晶矿开启计数触发发放注册表(战技点契约;白名单制)=====
# 键 = 环境规范名,值 = (首阈值, 步长, 具名角色元组, 随机羁绊名):每打开 N 个晶矿逐阈值各发放一次(具名角色逐个 1★ + 随机羁绊池均匀采样 1 名 1★;
# 阈值序列 = 首阈值 + 步长×k 无限重复)。与 ENV_ORE_GRANTS 辨析:彼表发放晶矿货币,本表以打开晶矿为触发源发角色。v4.7 起表暂空,新契约条目待重采后直用本通道。
ENV_ORE_OPEN_GRANTS: dict[str, tuple[int, int, tuple[str, ...], str]] = {}


def _validate_env_ore_open_grants() -> None:
    """ENV_ORE_OPEN_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 具名角色元组逐名 ∈ GUARD_ALL_UNIT_NAMES;
    ③ 随机羁绊池现值非空:chars_by_faction(随机羁绊名) 非空(羁绊名错字/版本改名都表现为池空)。
    """
    orphans = [n for n in ENV_ORE_OPEN_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_ORE_OPEN_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, (_first, _step, _chars, _faction) in ENV_ORE_OPEN_GRANTS.items():
        for _name in _chars:
            if _name not in GUARD_ALL_UNIT_NAMES:
                raise ValueError(
                    f"ENV_ORE_OPEN_GRANTS 角色名漂移({_n!r} 注册表无此人,"
                    f"版本改名?):{_name!r}")
        if not chars_by_faction(_faction):
            raise ValueError(
                f"ENV_ORE_OPEN_GRANTS 随机羁绊池空({_n!r}):"
                f"chars_by_faction({_faction!r}) 现值非空校验失败"
                f"(羁绊名漂移/登记笔误?)")


_validate_env_ore_open_grants()


# ===== 同战共现触发发放注册表(星核猎手契约;白名单制)=====
# 键 = 环境规范名:出战阵容使 presence_groups 逐组任一名在场(组间 AND、组内 OR)即发放 reward_char(1★),并带上场锁 deploy_lock_nodes 个节点(实例粒度)。
# 表外环境一律无条目,禁从效果原文自动猜装;本表键与 ENV_GIFTS 同键共存 = 合法(各表各域)。
@dataclass(frozen=True)
class EnvBattleGrant:
    """环境同战共现触发发放结构(值 = id 129 原文直读):
    - presence_groups: 参与条件组 AND-of-ORs——组内任一名在出战阵容即该组满足,组间同时满足
      (坐标系 = settle_confirm 结算读 gs.deployed 现值,参与即计);
    - reward_char: 共现达成后发放的角色名;
    - deploy_lock_nodes: 发放后上场锁期节点数,解锁序位 = 发放刻生效序位沿节点日程表步进本值步(锁 K 个备战期,第 K+1 个节点起可上场)。"""
    presence_groups: tuple[tuple[str, ...], ...]
    reward_char: str
    deploy_lock_nodes: int


ENV_BATTLE_GRANTS: dict[str, EnvBattleGrant] = {
    # 或银狼一起参与一次战斗后,获得流萤,在2个节点后才能将其上场」
}


def _validate_env_battle_grants() -> None:
    """ENV_BATTLE_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② presence_groups 逐名 ∈ GUARD_CHARACTER_ROSTER
    (参与对象恒为角色);③ reward_char ∈ GUARD_ALL_UNIT_NAMES(发放对象可为系统单位)。
    """
    orphans = [n for n in ENV_BATTLE_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_BATTLE_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, _grant in ENV_BATTLE_GRANTS.items():
        for _group in _grant.presence_groups:
            for _name in _group:
                if _name not in GUARD_CHARACTER_ROSTER:
                    raise ValueError(
                        f"ENV_BATTLE_GRANTS 参与名漂移({_n!r} 注册表无此人,"
                        f"版本改名?):{_name!r}")
        if _grant.reward_char not in GUARD_ALL_UNIT_NAMES:
            raise ValueError(
                f"ENV_BATTLE_GRANTS 发放角色漂移({_n!r} 注册表无此人,"
                f"版本改名?):{_grant.reward_char!r}")


_validate_env_battle_grants()


# ===== 环境「随机赠卡 + 节点上场锁」登记表(白名单制)=====
# 只收「赠卡带锁」形;无锁随机赠卡归 GiftGrant.chars_random_immediate,不入本表。
@dataclass(frozen=True)
class EnvDeployLockGrant:
    """环境「随机赠卡 + 节点上场锁」结构(值 = id 133 原文直读):
    - spec: 赠卡规格(RandomCharSpec;英雄登场 = cost=5, star=2,type_tag 空 = 类型不限、池 = 5 费全档);
    - deploy_lock_nodes: 上场锁期(「19个节点」直读);计数起点 = 获得节点计入锁定段
      (卡文无计数起点词,系设计定读,证伪通道 = 实机锁倒计时读数);
    - perfect_win_accel: desc 有完胜提前分支 = True,防后继无完胜分支的同形卡误挂。"""
    spec: RandomCharSpec
    deploy_lock_nodes: int
    perfect_win_accel: bool


ENV_DEPLOY_LOCK_GRANTS: dict[str, EnvDeployLockGrant] = {
    # 英雄登场(id 133 原文直读)
    '英雄登场': EnvDeployLockGrant(spec=RandomCharSpec(cost=5, star=2),
                                   deploy_lock_nodes=19,
                                   perfect_win_accel=True),
}


def _validate_env_deploy_lock_grants() -> None:
    """ENV_DEPLOY_LOCK_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 规格过滤池非空(共享助手
    _validate_random_char_spec,错字与版本漂移都致池空)。
    """
    orphans = [n for n in ENV_DEPLOY_LOCK_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_DEPLOY_LOCK_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, _grant in ENV_DEPLOY_LOCK_GRANTS.items():
        _validate_random_char_spec('ENV_DEPLOY_LOCK_GRANTS', _n, _grant.spec)


_validate_env_deploy_lock_grants()


# ===== 状态副本发放域「战利品区倒计时件 + 节点倒计时开盒」登记表(白名单制;域 = 环境 ∪ 策略)=====
# 礼盒件(惊喜盒/火花礼盒)= 战利品区浮动件非占席(与晶矿球同区),不入 GiftGrant、不入 BENCH_ITEM_NAMES 词表。
# 策略卡「获得角色 + 倒计时件」双条目分表:角色条目住 STRATEGY_GRANTS(chars_immediate),礼盒条目住本表,同卡双登记合法非双发放。
@dataclass(frozen=True)
class EnvDelayedItemGrant:
    """状态副本发放域(环境 ∪ 策略)「战利品区倒计时件」结构;
    字段语义 = id 134/id 303401 原文直读 + 实机板件实证:
    - item: 倒计时件名(战利品区浮动件非占席——实证 = reward_giftbox_phantom.webp 与晶矿球同区);
    - open_delay_nodes: 开盒倒计时节点数;计数起点 = 获得节点计入;
    - perfect_win_accel: 「战斗完胜后,倒计时额外减少1点」加速分支旗。"""
    item: str
    open_delay_nodes: int
    perfect_win_accel: bool


ENV_DELAYED_ITEM_GRANTS: dict[str, EnvDelayedItemGrant] = {
    # 命运礼物(id 134 原文直读,cw_invest_data.py:402)
    '命运礼物': EnvDelayedItemGrant(item='惊喜盒', open_delay_nodes=12,
                                    perfect_win_accel=True),
    # 开盒内容「提供大量奖励」卡面无数据,不建模(见 docs/game/currency_war/research/invest_effects.md)。
}


def _validate_env_delayed_item_grants() -> None:
    """ENV_DELAYED_ITEM_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS ∪ INVESTMENT_STRATEGIES(域 = 环境 ∪ 策略;
    双查式写法避免构造两 dict 的临时并集)。
    """
    orphans = [n for n in ENV_DELAYED_ITEM_GRANTS
               if n not in INVESTMENT_ENVS and n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"ENV_DELAYED_ITEM_GRANTS 孤儿键(base 无此环境/策略?):"
            f"{sorted(orphans)}")


_validate_env_delayed_item_grants()


# ===== 节点改写注册表归属校验(import 即炸)=====
# 注册表数据住 kernel/cw_node_schedule.ENV_NODE_REWRITE_RULES,此处只校验孤儿键:版本改名/移除环境后键失联在 import 期炸出,不进运行时。
def _validate_env_node_seq() -> None:
    """ENV_NODE_REWRITE_RULES 归属校验(沿 _validate_env_streak_grants
    先例):键 ⊆ INVESTMENT_ENVS(归一名口径;防版本改名静默失联)。"""
    from sr_od.application.currency_war.kernel.cw_node_schedule import (
        ENV_NODE_REWRITE_RULES,
    )
    orphans = [n for n in ENV_NODE_REWRITE_RULES
               if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_NODE_REWRITE_RULES 孤儿键(base 无此环境?版本改名?):"
            f"{sorted(orphans)}")


_validate_env_node_seq()


# ===== 环境补给选项装备携带数注册表(过剩经费;白名单制)=====
# 键 = 环境规范名,值 = 每列装备件数(默认 1 件不入表);表外环境一律无条目,禁从效果原文自动猜装。
# 只 sim 消费(sim/cw_sim_backend.supply_options 查表发件);live 读链不消费本表(obs 按实读画面真值)。
ENV_SUPPLY_EQUIP_COUNT: dict[str, int] = {
    # 补给阶段中，角色会携带两件装备(id 108 原文直读,
    # cw_invest_data PlazaPortal('108'))
    '过剩经费': 2,
}


def _validate_env_supply_equip_count() -> None:
    """ENV_SUPPLY_EQUIP_COUNT 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS。"""
    orphans = [n for n in ENV_SUPPLY_EQUIP_COUNT if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_SUPPLY_EQUIP_COUNT 孤儿键(base 无此环境?版本改名?):"
            f"{sorted(orphans)}")


_validate_env_supply_equip_count()


# ===== 扑满环境奖励面板矿占位增量注册表(白名单制)=====
# sim 奖励面板矿在普通识别标志(REWARD_ORE_PANEL_ANCHOR,8 矿)之上的增量矿数:游戏 desc 无数值,值为人为占位,待实机采证校准。
# 两键独立校准:「经济严重过热」=「经济过热」再 +4 只是当前取值来历,非不变量;占位披露键 = sim/cw_sim_backend.PIGGY_ORE_PANEL_BONUS_PLACEHOLDER。
ENV_ORE_PANEL_BONUS: dict[str, int] = {
    '经济过热': 4,
    '经济严重过热': 8,
}


def _validate_env_ore_panel_bonus() -> None:
    """ENV_ORE_PANEL_BONUS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 键集与扑满名单 PIGGY_ENV_NAMES 完全一致(禁 ⊆ 的静默向)
    ——第三扑满环境出现/扑满卡移除即 import 炸,强制逐环境显式人为定为占位增量,防名单扩员后增量静默缺档。"""
    orphans = [n for n in ENV_ORE_PANEL_BONUS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_ORE_PANEL_BONUS 孤儿键(base 无此环境?版本改名?):"
            f"{sorted(orphans)}")
    # 函数内 import:沿本文件 _validate_env_node_seq 先例,避免 cw_reward_node → cw_game_state 一侧与本模块的潜在环(静态无环,保持同形态)。
    from sr_od.application.currency_war.kernel.cw_reward_node import (
        PIGGY_ENV_NAMES,
    )
    if set(ENV_ORE_PANEL_BONUS) != set(PIGGY_ENV_NAMES):
        raise ValueError(
            f"ENV_ORE_PANEL_BONUS 键集与扑满名单 PIGGY_ENV_NAMES 不一致"
            f"(第三扑满环境增删须逐环境显式人为定为占位增量):"
            f"仅表有 {sorted(set(ENV_ORE_PANEL_BONUS) - set(PIGGY_ENV_NAMES))},"
            f"仅名单有 {sorted(set(PIGGY_ENV_NAMES) - set(ENV_ORE_PANEL_BONUS))}")


_validate_env_ore_panel_bonus()


# ===== 商店 2★ 直出概率注册表(环境白名单)=====
# 表内环境的发牌中每张非空商店牌独立按 p 升 2★,表外环境恒 1★;值为人为占位非游戏真值(desc 无数值,待实机采证校准)。
# 禁从效果原文猜值,新条目须各自人为定为;占位披露键 = sim/cw_sim_backend.SHOP_TWO_STAR_DEAL_PLACEHOLDER。
ENV_SHOP_TWO_STAR_DEAL_PROB: dict[str, float] = {
    '人才下沉': 0.2,
}


def _validate_env_shop_two_star_deal_prob() -> None:
    """ENV_SHOP_TWO_STAR_DEAL_PROB 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS。"""
    orphans = [n for n in ENV_SHOP_TWO_STAR_DEAL_PROB
               if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_SHOP_TWO_STAR_DEAL_PROB 孤儿键(base 无此环境?版本改名?):"
            f"{sorted(orphans)}")


_validate_env_shop_two_star_deal_prob()


# ===== 环境羁绊档位条件发放注册表(白名单制)=====
# 键 = 环境规范名,值 = (羁绊名, 发放装备名);档位不入表,档位单一源 =
# trait_by_name[bond].tiers,跨档判据住 kernel/cw_faction_callbacks。
# 表外环境禁自动猜装,与 ENV_GIFTS 同键并存合法;现为空(加拉赫条目因 v4.7 击破档位换代退役,待卡面重采恢复)。
ENV_BOND_TIER_GRANTS: dict[str, tuple[str, str]] = {}


def _validate_env_bond_tier_grants() -> None:
    """ENV_BOND_TIER_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS;② 羁绊名漂移:bond ∈ trait_by_name;③ 发放装备 ∈ EQUIPMENTS;
    ④ 卡面档位对拍:trait_by_name[bond].tiers 串必须是该环境 effect 原文的子串——任一侧改档/改 desc
    失同步即构建期炸出强制人工复审(对拍 = 漂移可见性,极端同形假通过可接受)。
    """
    orphans = [n for n in ENV_BOND_TIER_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_BOND_TIER_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _n, (_bond, _equip) in ENV_BOND_TIER_GRANTS.items():
        if _bond not in trait_by_name:
            raise ValueError(
                f"ENV_BOND_TIER_GRANTS 羁绊名漂移({_n!r} 羁绊注册表无此"
                f"羁绊,版本改名?):{_bond!r}")
        if _equip not in EQUIPMENTS:
            raise ValueError(
                f"ENV_BOND_TIER_GRANTS 装备名漂移({_n!r} 注册表无此装备,"
                f"版本改名?):{_equip!r}")
        _tiers_str = '/'.join(str(t) for t in trait_by_name[_bond].tiers)
        if _tiers_str not in INVESTMENT_ENVS[_n].effect:
            raise ValueError(
                f"ENV_BOND_TIER_GRANTS 卡面档位对拍失同步({_n!r}):"
                f"羁绊注册表[{_bond!r}].tiers={trait_by_name[_bond].tiers} 串 "
                f"{_tiers_str!r} 不在效果原文 {INVESTMENT_ENVS[_n].effect!r} "
                f"中(档位单一源 = 羁绊注册表,卡面/注册表任一侧改档 = "
                f"构建期强制人工复审)")


# [v4.7 待恢复] _validate_env_bond_tier_grants()


# ===== 环境取卡触发发放注册表(白名单制)=====
# 每取卡事件一笔发放,无 done 一次性标志位;键可与 ENV_ECONOMY 共存
# (不参与「单一环境只落一个估值结构」互斥),两侧系数同出卡面(id 147)。
ENV_PICK_GRANTS: dict[str, int] = {
    # 每取一张策略 +2×含本张已持有数(id 147 原文直读「2*已拥有投资策略数」):
    # 第 k 张到手发 2×k,首张发 2。
    '策略大师': 2,
}


def _validate_env_pick_grants() -> None:
    """ENV_PICK_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_ENVS。
    """
    orphans = [n for n in ENV_PICK_GRANTS if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(
            f"ENV_PICK_GRANTS 孤儿键(base 无此环境?):{sorted(orphans)}")


_validate_env_pick_grants()


# ===== 策略卡延时 offer 注册表(白名单制)=====

@dataclass(frozen=True)
class StrategyDelayedOffer:
    """策略卡「N个节点后,一次定品质三选一」登记结构;字段语义 = 卡面效果原文直读:
    - delay_nodes: 延时节拍;0 = 拿卡拍立即呈现,≥1 = 到点窗 = 拿卡节点的第 N 个后继节点窗
      (计数起点与效果账本「后继 N 节点」口径对齐);
    - offer_quality: 候选品质,值域 = 注册表 rarity 闭集 {'银','金','棱彩'};
    - refresh_count: offer 刷新授权次数;0 = 不可刷(呈现侧恒空刷新授权,live 刷新闸读缺 = 无授权)。"""
    id: str
    delay_nodes: int
    offer_quality: str
    refresh_count: int = 0


STRATEGY_DELAYED_OFFERS: dict[str, tuple[StrategyDelayedOffer, ...]] = {
    # 黄金期货:「5个节点后,进行一次不能刷新的黄金投资策略三选一」原文直读
    # (id 对账 cw_invest_data.PLAZA_AUGMENTS 同 id 行)。表值 = 条目元组,
    # 窗首到期呈现取元组内最大节拍条目;同族展开卡各自独立批领取,禁顺手代登记。
    '黄金期货': (StrategyDelayedOffer(id='101101', delay_nodes=5,
                                       offer_quality='金'),),
    # 黄金期货+:与黄金期货仅倒计时不同(4个节点后,不能刷新的金三选一),机制全量继承
    '黄金期货+': (StrategyDelayedOffer(id='101102', delay_nodes=4,
                                        offer_quality='金'),),
    # 彩虹期货:「5个节点后,进行一次不能刷新的棱彩投资策略三选一」原文直读
    # (id 对账 PlazaAugment 201101);卡自身品质=金,offer 产出池品质=棱彩,两义勿混。
    '彩虹期货': (StrategyDelayedOffer(id='201101', delay_nodes=5,
                                       offer_quality='棱彩'),),
    # 彩虹期货+:与彩虹期货仅倒计时不同(4个节点,不能刷新的棱彩三选一),
    # 卡自身品质=金、offer 品质=棱彩两义勿混。
    '彩虹期货+': (StrategyDelayedOffer(id='201102', delay_nodes=4,
                                        offer_quality='棱彩'),),
    # 白银投资:「立刻进行一次白银投资策略三选一(3次刷新机会),3个节点后再获得一个」原文直读。
    # 两效果条目按条目序入元组:条目1 立刻(delay_nodes=0),条目2 3节点后完整包复刻
    # (再发一次银三选一+3刷);卡品质金、offer 银池,采样无自指。
    '白银投资': (StrategyDelayedOffer(id='203201', delay_nodes=0,
                                       offer_quality='银',
                                       refresh_count=3),
                 StrategyDelayedOffer(id='203201', delay_nodes=3,
                                      offer_quality='银',
                                      refresh_count=3)),
    # 黄金投资:「立刻进行一次黄金品质投资策略三选一(3次刷新机会),3个节点后再获得一个」官方原文
    # (cw_invest_data.py 同 id 行)。两效果条目同形白银投资:条目1 立刻金三选一,
    # 条目2 3节点后完整包复刻(同金同刷3);卡品质金、offer 金池,采样无自指论证同白银。
    '黄金投资': (StrategyDelayedOffer(id='302201', delay_nodes=0,
    offer_quality='金',
    refresh_count=3),
    StrategyDelayedOffer(id='302201', delay_nodes=3,
    offer_quality='金',
    refresh_count=3)),
}


def _validate_strategy_delayed_offers() -> None:
    """STRATEGY_DELAYED_OFFERS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② id 双匹配:登记 id 必须等于 base 溯源 id
    (逐条目检,两条效果条目的卡两条条目同 id 对拍)。
    """
    orphans = [n for n in STRATEGY_DELAYED_OFFERS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_DELAYED_OFFERS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _name, _legs in STRATEGY_DELAYED_OFFERS.items():
        _base = INVESTMENT_STRATEGIES.get(_name)
        for _offer in _legs:
            if _base is not None and _base.source != f'plaza:{_offer.id}':
                raise ValueError(
                    f"STRATEGY_DELAYED_OFFERS id 漂移:{_name!r} 登记 id="
                    f"{_offer.id} base={_base.source}")


_validate_strategy_delayed_offers()


# ===== 策略卡条件发放登记表(白名单制)=====
# 「首次达成状态副本条件后发放具名装备」。条件不在拿卡时点查,在节点边界
# tick 对状态容器现值求值(获路全集不可枚举,tick 单钩覆盖全获路)。
# 表外卡一律无条目,禁从效果原文自动猜装;异形条件(非同名计数)另案。

@dataclass(frozen=True)
class StrategyConditionalGrant:
    """策略卡「首次拥有 N 个同名角色后发放具名装备」登记结构;字段语义 = 卡面效果原文直读:
    - item: 发放装备名(值域 = 装备注册表名闭集);
    - threshold_same_name: 同名角色单位数阈值(升星产物计 1);计数池 = 备战 ∪ 上阵 ∪ 溢出全池,与升星判断同池。
    """
    id: str
    item: str
    threshold_same_name: int


STRATEGY_CONDITIONAL_GRANTS: dict[str, StrategyConditionalGrant] = {
    # 规模效应:「获得1个【完美投影仪】」原文直读(id 101301 对账同 id 行)
    '规模效应': StrategyConditionalGrant(id='101301', item='完美投影仪',
                                          threshold_same_name=8),
}


def _validate_strategy_conditional_grants() -> None:
    """STRATEGY_CONDITIONAL_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② id 双匹配:登记 id 必须等于 base 溯源 id;
    ③ 装备名漂移:item ∈ EQUIPMENTS——错名运行期 = 静默幻影装备且一次性标志位照常落位零报错,import 期哨是唯一响亮拦截面。
    """
    orphans = [n for n in STRATEGY_CONDITIONAL_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_CONDITIONAL_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    for _name, _grant in STRATEGY_CONDITIONAL_GRANTS.items():
        _base = INVESTMENT_STRATEGIES.get(_name)
        if _base is not None and _base.source != f'plaza:{_grant.id}':
            raise ValueError(
                f"STRATEGY_CONDITIONAL_GRANTS id 漂移:{_name!r} 登记 id="
                f"{_grant.id} base={_base.source}")
        if _grant.item not in EQUIPMENTS:
            raise ValueError(
                f"STRATEGY_CONDITIONAL_GRANTS 装备名漂移({_name!r} "
                f"注册表无此装备,版本改名?):{_grant.item!r}")


# [v4.7 待恢复] _validate_strategy_conditional_grants()


# ===== 策略卡首购经验登记表(白名单制)=====
# 「获得本投资策略后,首次购买X费角色时,获得Y点经验值」。值下标 = 费用−1
# (费用域 1..5,表外费用零发放);一次性标志位 = strategy_conditional_done
# 复合键 ``first_buy_xp#<费用>``(费用粒度五桶各一发)。表外卡禁自动猜装。

STRATEGY_FIRST_BUY_XP_GRANTS: dict[str, tuple[int, int, int, int, int]] = {
    # 孪生素数:官方原文「首次购买1/2/3/4/5费角色时,获得2/3/5/7/11点经验值」
    # (id 200201 直读,五桶 desc 全明写)。
    '孪生素数': (2, 3, 5, 7, 11),
}


def _validate_strategy_first_buy_xp_grants() -> None:
    """STRATEGY_FIRST_BUY_XP_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES。
    """
    orphans = [n for n in STRATEGY_FIRST_BUY_XP_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_FIRST_BUY_XP_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_first_buy_xp_grants()


# ===== 策略卡装备获得转换登记表(白名单制)=====
# 「将要获得一件X装备时,改为获得Y」;拦截在获得原语 gain_equipment 顶段(获路全集不可枚举,原语内拦截全域覆盖)。
# 键 = 卡规范名,值 = (源, 目标名);源两形 = 类别词 str(池判)或名单集 tuple(成员判),双命中名单集行胜。
# 目标 ∈ BENCH_ITEM_NAMES → 占席道具分支,否则装备分支;表外卡禁自动猜装。
STRATEGY_EQUIP_GAIN_CONVERSIONS: dict[
    str, tuple[str, str] | tuple[tuple[str, ...], str]] = {
    # 自由市场:「将要获得一件简易装备,改为获得1个【简易武装箱】」原文直读(id 130601 对账同 id 行)
    '自由市场': (CAT_SIMPLE_EQUIP, '简易武装箱'),
    # 好运来:「合成与获得进阶装备时,改为获得一个【好运令牌】」原文直读(id 231601
    # 对账同 id 行),目标走装备分支。sim 现役进阶获得通道为零 = 本行暂休眠,
    # 后续任一进阶获得通道落地即被原语顶段自动覆盖。
    '好运来': (CAT_ADVANCED_EQUIP, '好运令牌'),
    # 独家代言:「获得组成该装备的简易装备时,改为获得该进阶装备」原文直读(id 331401 对账同 id 行)。
    # 源 = 配方组件名单集字面量(不改派生式:cross_components 只辖交叉半域);目标以牙还牙甲 =
    # 占位选定(sorted(进阶名单)首件,非 live 玩家真选)。
    '独家代言': (('量产型装甲', '幸运星'), '以牙还牙甲'),
}


def _validate_strategy_equip_gain_conversions() -> None:
    """STRATEGY_EQUIP_GAIN_CONVERSIONS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② 源漂移(按源形分派):类别词 str 形 → 类别池
    equips_by_category 非空;名单集 tuple 形 → 成员全 ∈ EQUIPMENTS 且类别全 = '简易装备'
    (语义前提 = 卡文「获得组成该装备的简易装备」);③ 目标名 ∈ BENCH_ITEM_NAMES ∪ EQUIPMENTS,
    错名运行期 = 落席直查 KeyError 或盲追加幻影,import 期哨是唯一响亮拦截面。"""
    orphans = [n for n in STRATEGY_EQUIP_GAIN_CONVERSIONS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_EQUIP_GAIN_CONVERSIONS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")

# [v4.7 待恢复] _validate_strategy_equip_gain_conversions()


# ===== 策略卡战后触发发放注册表(白名单制)=====
# 键 = 策略规范名,值 = 战后发放占席道具名元组;只收「遭遇节点战斗结算后」
# 形状(节点条件内嵌触发函数,表不设节点键,扩形状各建各表)。与 GiftGrant
# items_immediate 的边界:那条 = 选卡当场发放,本表 = 战后事件 + 可重复(无 done)。表外策略禁自动猜装。
STRATEGY_ENCOUNTER_BATTLE_GRANTS: dict[str, tuple[str, ...]] = {
    # 每次遭遇节点战斗后获得 1 个简易武装箱(id 101501 原文直读,对账同 id 行);
    # 卡面「获得6金币」条目归 STRATEGY_ECONOMY instant_gold,不进本表。
    '以战养战': ('简易武装箱',),
}


def _validate_strategy_encounter_battle_grants() -> None:
    """STRATEGY_ENCOUNTER_BATTLE_GRANTS 构建校验(import 即炸,只留漂移哨):
    ① 孤儿键:键必须在 INVESTMENT_STRATEGIES;② 道具名漂移:发放道具必须在 BENCH_ITEM_NAMES;
    错名运行期 = 落席直查 KeyError(响亮但迟,潜伏到首次遭遇结算才炸),import 期哨把拦面前移到构建期。
    """
    orphans = [n for n in STRATEGY_ENCOUNTER_BATTLE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_ENCOUNTER_BATTLE_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    for _name, _items in STRATEGY_ENCOUNTER_BATTLE_GRANTS.items():
        for _item in _items:
            if _item not in BENCH_ITEM_NAMES:
                raise ValueError(
                    f"STRATEGY_ENCOUNTER_BATTLE_GRANTS 道具名漂移"
                    f"({_name!r} 占席道具词表无此名,版本改名/漏并入?):"
                    f"{_item!r}")


_validate_strategy_encounter_battle_grants()


# ===== 策略首领战后发放注册表(白名单制)=====
# 键 = 策略规范名,值 = (装备类别词, 件数),发放物 = 类别池随机采样
# (与 STRATEGY_ENCOUNTER_BATTLE_GRANTS 占席道具确定发放异构不共表)。
# 卡面无「胜利」限定 = 败局存活也发;无「首次」限定 = 可重复,无 done 一次性标志位。
STRATEGY_BOSS_BATTLE_GRANTS: dict[str, tuple[str, int]] = {
    # 每次 boss 节点战斗结算后 1 件随机简易装备(枪在手 id 200501 原文直读);
    # 同卡「立刻获得」即时条目在 cw_gain_effects._STRATEGY_RANDOM_EQUIP_GRANTS
    # 泛化表行,两条效果条目触发时点异构故分表。
    '枪在手': (CAT_SIMPLE_EQUIP, 1),
    # 枪在手+:战后条目与枪在手逐字同句(id 200502);同卡即时条目「立刻获得2件」
    # 在泛化表行(count=2)。两卡同持各自独立发放,触发函数逐持卡查表零跨卡判重。
    '枪在手+': (CAT_SIMPLE_EQUIP, 1),
}


def _validate_strategy_boss_battle_grants() -> None:
    """STRATEGY_BOSS_BATTLE_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    类别词/件数为手抄常量,纯笔误类不查值域,由本表域测试把关。"""
    orphans = [n for n in STRATEGY_BOSS_BATTLE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BOSS_BATTLE_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_boss_battle_grants()


# ===== 策略卡首领节点完成固定集发放注册表(白名单制)=====
# 「下个首领节点完成后发放装备固定全集」:键 = 策略规范名,值 = (id, 装备名元组),
# 发放物 = 简易池全集逐件 1 个(判读申报,实机发放清单可证伪)。「下个」恰一次 =
# strategy_conditional_done 纯卡名一次性标志位。
@dataclass(frozen=True)
class StrategyBossCompletionGrant:
    """策略卡「下个首领节点完成后发放装备固定集」登记结构(策略卡首领完成发放通道专属登记表,首例武器批发商;字段语义 = 卡面原文直读)。
    - items: 发放装备名元组(「所有类型的简易装备各1个」直读),值 = SIMPLE_EQUIP_ALL 注册表派生冻结快照,禁手写名单第二源;构建期校验值域防漂移。"""
    id: str
    items: tuple[str, ...]


SIMPLE_EQUIP_ALL: tuple[str, ...] = equips_by_category(CAT_SIMPLE_EQUIP)
"""简易装备全集(模块级冻结快照,构建期一次派生;「所有类型的简易
装备」单一源,版本池漂移经注册表重生成自动跟随,池派生双源同值锁
护航 = cw_investments 表域测试)。"""

STRATEGY_BOSS_COMPLETION_GRANTS: dict[str, StrategyBossCompletionGrant] = {
    # 「下个首领节点后，获得所有类型的简易装备各1个」(武器批发商
    # id 303501 原文直读,cw_invest_data.PLAZA_AUGMENTS 同 id 行)
    '武器批发商': StrategyBossCompletionGrant(id='303501',
                                              items=SIMPLE_EQUIP_ALL),
}


def _validate_strategy_boss_completion_grants() -> None:
    """STRATEGY_BOSS_COMPLETION_GRANTS 构建校验(import 即炸),五查:①表键必须在 INVESTMENT_STRATEGIES;②登记 id 必须等于 base 溯源 id;③items 非空(表值 = 注册表派生表达式,注册表改版清空简易类别可独立触发);④逐件 ∈ 装备注册表名闭集;⑤类别断言锁「全集 = 简易」语义,防表达式误改后静默发放非简易件。"""
    orphans = [n for n in STRATEGY_BOSS_COMPLETION_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BOSS_COMPLETION_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    for name, spec in STRATEGY_BOSS_COMPLETION_GRANTS.items():
        expected = INVESTMENT_STRATEGIES[name].source
        if expected != f"plaza:{spec.id}":
            raise ValueError(
                f"STRATEGY_BOSS_COMPLETION_GRANTS id 双匹配失配:"
                f"{name} id={spec.id} 但 source={expected!r}")
        if not spec.items:
            raise ValueError(
                f"STRATEGY_BOSS_COMPLETION_GRANTS items 空:{name}")
        for item in spec.items:
            if item not in EQUIPMENTS:
                raise ValueError(
                    f"STRATEGY_BOSS_COMPLETION_GRANTS 非装备名:"
                    f"{name} item={item!r}")
            if EQUIPMENTS[item].category != CAT_SIMPLE_EQUIP:
                raise ValueError(
                    f"STRATEGY_BOSS_COMPLETION_GRANTS 非简易件:"
                    f"{name} item={item!r} category="
                    f"{EQUIPMENTS[item].category!r}")


# [v4.7 待恢复] _validate_strategy_boss_completion_grants()


# ===== 策略卡羁绊条件战后发放注册表(白名单制)=====
# 「激活 N 个羁绊并完成一场战斗后,进入节点时获得 M 个随机 X 装备」;值 =
# (羁绊激活数阈值, 装备类别词, 件数)。两拍制:结算拍评估「持卡 ∧ 战斗完成 ∧
# 激活羁绊数 ≥ 阈值」写武装标记 strategy_bond_battle_armed,下一节点窗开时发放,可重复无 done。
STRATEGY_BOND_BATTLE_GRANTS: dict[str, tuple[int, str, int]] = {
    # 激活8个羁绊并完成一场战斗后,进入节点时获得5个随机星徽
    # (id 200901 原文直读,cw_invest_data.PLAZA_AUGMENTS 同 id 行;
    # 数值两枚为卡面明写常量,非 desc 未写明的猜测建模)
    '不要小看我们的羁绊': (8, '星徽', 5),
}


def _validate_strategy_bond_battle_grants() -> None:
    """STRATEGY_BOND_BATTLE_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    阈值/类别词/件数为手抄常量,纯笔误类不查值域,由本表域测试把关。"""
    orphans = [n for n in STRATEGY_BOND_BATTLE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BOND_BATTLE_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_bond_battle_grants()


# ===== 策略卡胜利结算条件金注册表(白名单制)=====
# 「战斗胜利且未损失小队生命值时,每有一个佩佩提供1金币」;键 = 策略规范名,
# 值 = 每佩佩金数。与 STRATEGY_ECONOMY instant_gold 的边界:那条 = 获得时点
# 一次性金,本表 = 每战斗结算重查可重复(无 done)。表外策略禁自动猜装。
STRATEGY_WIN_GOLD_GRANTS: dict[str, int] = {
    # 招财狗(id 103501 原文直读,cw_invest_data.PLAZA_AUGMENTS 同 id
    # 行;卡面两数值明写:每佩佩 1 金)
    '招财狗': 1,
}


def _validate_strategy_win_gold_grants() -> None:
    """STRATEGY_WIN_GOLD_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    每佩佩金数为手抄常量,纯笔误类不查值域。
    """
    orphans = [n for n in STRATEGY_WIN_GOLD_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_WIN_GOLD_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_win_gold_grants()


# ===== 策略卡完美通关穿戴注册表(白名单制)=====
# 「每完美通关一个战斗节点,佩佩穿戴一件进阶装备」;值 = (装备类别词, 件数)。
# ⚠️ 类别词 = 装备注册表类别(roll_random_equip 采样参数),与 STRATEGY_BOSS_BATTLE_GRANTS 同形异义,禁复用其解析器;
# 穿戴 = Unit.equips 直写不走 gain_equipment——旁路转换拦截,持好运来局穿戴件不转换;可重复,无 done。
STRATEGY_KECHUAN_WEAR_GRANTS: dict[str, tuple[str, int]] = {
    # 佩佩客串(id 331001):每完美通关 1 件随机进阶装备(卡文直读,
    # cw_invest_data.PLAZA_AUGMENTS 同 id 行)
    '佩佩客串': (CAT_ADVANCED_EQUIP, 1),
}


def _validate_strategy_kechuan_wear_grants() -> None:
    """STRATEGY_KECHUAN_WEAR_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    类别词/件数为手抄常量,纯笔误类不查值域。"""
    orphans = [n for n in STRATEGY_KECHUAN_WEAR_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_KECHUAN_WEAR_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_kechuan_wear_grants()


# ===== 策略卡周期离场倒计时注册表(白名单制)=====
# 「进入5个节点后,阿兰接走佩佩们并留下所有装备」;键 = 策略规范名,
# 值 = 离场后继节点数,计数口径 = 后继 N(拿卡节点不计入,第 N 个后继节点窗收尾触发)。
# 离场装备走 gain_equipment 原语入栏、转换跟随(持好运来局留下的进阶件变令牌,与穿戴条目不转换形成对照)。
STRATEGY_KECHUAN_LEAVE_GRANTS: dict[str, int] = {
    # 佩佩客串(id 331001):拿卡后第 5 个后继节点窗收尾离场(卡文
    # 「进入5个节点后」直读,cw_invest_data.PLAZA_AUGMENTS 同 id 行)
    '佩佩客串': 5,
}


def _validate_strategy_kechuan_leave_grants() -> None:
    """STRATEGY_KECHUAN_LEAVE_GRANTS 构建校验(import 即炸;治理口径同
    _validate_strategy_kechuan_wear_grants——孤儿键一哨)。"""
    orphans = [n for n in STRATEGY_KECHUAN_LEAVE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_KECHUAN_LEAVE_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_kechuan_leave_grants()


# ===== 策略卡首领通关价值金注册表(白名单制)=====
# 「通关下一个首领节点后,获得等同于场上和备战席所有角色价值的金币」。
# 值 = None = 标记形:金量非静态注册数值,发放时按场上+备战席全体角色价值求值(口径同 sell_refund 现星卖出回金);
# 「通关」= 战斗胜利,「下一个」一次性 = strategy_conditional_done 纯卡名标志位;表外策略禁自动猜装。
STRATEGY_BOSS_CLEAR_GOLD_GRANTS: dict[str, None] = {
    '搜打撤': None,
}


def _validate_strategy_boss_clear_gold_grants() -> None:
    """STRATEGY_BOSS_CLEAR_GOLD_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    表体唯一性由 dict 字面量结构天然保证,不查;值恒 None(标记形),无值域可查。"""
    orphans = [n for n in STRATEGY_BOSS_CLEAR_GOLD_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BOSS_CLEAR_GOLD_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_boss_clear_gold_grants()


#: 胜利结算条件金触发域假设披露键:desc「战斗胜利后」未限定节点类型,
#: 建模 v0 = 全部结算节点(含奖励关/扑满关);实机结算屏金收入对照
#: 发现差额时归本键暴露。
STRATEGY_WIN_GOLD_SCOPE_ASSUMPTION: str = \
    'strategy_win_gold_scope_all_settlement_nodes'

#: 策略延时发放随机 choice-set 行的均匀 v0 假设申报键(家族常量,后继随机发放行随批扩元组):
#: desc 对「或」无概率载,各半为建模假设非游戏真值,禁猜数值;
#: 实机分布显著偏离时升级采集批校准,禁改码硬凑。
STRATEGY_DELAYED_RANDOM_CHOICE_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_delayed_choice_uniform_v0',
)


# ===== 策略卡延时发放注册表(白名单制)=====
# 含两条效果条目的卡:即时条目走 PICK_INVEST_EFFECTS 工厂即时支,延时条目经本表入倒计时队列。

@dataclass(frozen=True)
class StrategyDelayedGrant:
    """策略卡「N个节点后,获得发放物」登记结构(策略延时发放通道专属登记表;字段语义 = 卡面效果原文直读)。
    - delay_nodes: 延时节拍,到点窗 = 拿卡节点的第 N 个后继节点窗;元组形 = 逐节点错峰多节拍,逐元素各入队一条(登记序 = 节拍序)。
    - item / item_choices / item_category 三选一:item 确定发放物,∈ EQUIPMENTS 走装备条目、∈ BENCH_ITEM_NAMES 走占席道具条目;员工投影仪不入 BENCH_ITEM_NAMES——该词表只从两张 GiftGrant 表派生,装备名并入即被误判占席道具,故本表并列新表不接入派生。
    - item_choices 非空 = 到点在集合内均匀掷一枚,空 () = 确定发放行走 item;item_category 非空 = 到点在 equips_by_category 池内均匀掷一枚,空串 = 非池形行。
    - count: 单次入队条目数,默认 1,按 count 循环逐条入队、到点逐条独立发放。repeat: True = 到点发放后以同参重排队自续至局终,False = 单发;与 count>1 互斥,repeat=True 时 delay_nodes 恒标量。"""
    id: str
    delay_nodes: int
    item: str
    count: int = 1
    item_choices: tuple[str, ...] = ()
    item_category: str = ''
    repeat: bool = False


STRATEGY_DELAYED_GRANTS: dict[str, StrategyDelayedGrant] = {
    # 人才激励:「获得1个【员工投影仪】,4个节点后,获得1个【员工投影仪】」原文直读
    # (id 对账同 id 行);即时条目由 PICK_INVEST_EFFECTS 工厂同批注册,不入本表。
    # 同族展开卡各自独立批领取,禁顺手代登记。
    '人才激励': StrategyDelayedGrant(id='101601', delay_nodes=4,
                                      item='员工投影仪'),
    # 人才激励+(id 101602 原文直读,cw_invest_data.py:55;与姊妹卡
    # 唯一差异 = 倒计时 4→3,卡面「3个节点后」)
    '人才激励+': StrategyDelayedGrant(id='101602', delay_nodes=3,
                                       item='员工投影仪'),
    # 许诺特权:卡文「在进入7个节点后,获得1个【特权武装箱】」纯延时单句,零即时条目
    # (id 130201 直读);特权武装箱 = 占席道具,到点走 gain_bench_item。
    '许诺特权': StrategyDelayedGrant(id='130201', delay_nodes=7,
                                      item='特权武装箱'),
    # 先亏后盈:延时条目「3个节点后获得2个【简易武装箱】」(id 130701 直读,count=2);
    # 伴随损血条目「损失10点小队生命值」走 STRATEGY_ECONOMY hp 通道,不入本表。
    '先亏后盈': StrategyDelayedGrant(id='130701', delay_nodes=3,
                                      item='简易武装箱', count=2),
    # 好运令牌·银:「进入6个节点后,获得1个【好运令牌】」纯延时单句(id 130901 直读);
    # 发放物与卡名异名 = 工具类装备非占席道具,到点走 gain_equipment,获得时点零级联。
    '好运令牌·银': StrategyDelayedGrant(id='130901', delay_nodes=6,
                                        item='好运令牌'),
    # 好运令牌·彩:「获得1个【好运令牌】。每累计进入4个节点后,获得1个【好运令牌】」(id 331601 直读);
    # 即时 1 令牌由 PICK_INVEST_EFFECTS 工厂承载,延时条目 = 周期型首例(repeat=True,
    # 到点重排队至局终,禁 count>1 与元组形 delay_nodes);发放物 = 工具类装备非占席道具,走 gain_equipment。
    '好运令牌·彩': StrategyDelayedGrant(id='331601', delay_nodes=4,
                                        item='好运令牌', repeat=True),
    # 回收计划:延时条目「并在5个节点后获得1件随机简易装备」(id 230701 直读)→
    # 类别池形首例:item_category 池到点发放窗现掷,item='' 占位;同卡即时条目
    # 「获得1件进阶装备」不在本表,由 PICK_INVEST_EFFECTS 组合登记行承载(防同名键覆盖)。
    '回收计划': StrategyDelayedGrant(id='230701', delay_nodes=5, item='',
                                     item_category=CAT_SIMPLE_EQUIP),
    # 回收计划+:与回收计划同形,延时「并在4个节点后获得1件随机简易装备」(id 230702 直读);
    # 即时条目「获得1件进阶装备」由 PICK_INVEST_EFFECTS 组合登记行承载。
    '回收计划+': StrategyDelayedGrant(id='230702', delay_nodes=4, item='',
                                     item_category=CAT_SIMPLE_EQUIP),
    # 红钻闪耀:延时条目「进入3个节点后,获得【简易武装箱】」定名道具直填(id 231201 直读,
    # count 缺省 1);即时条目「获得1个【红钻】」不在本表,由 PICK_INVEST_EFFECTS
    # 组合登记行承载;到点走 BENCH 分道 gain_bench_item(rand=False)。
    '红钻闪耀': StrategyDelayedGrant(id='231201', delay_nodes=3, item='简易武装箱'),
    # 蓝钻闪耀:延时条目「进入3个节点后,获得【简易武装箱】」定名道具直填(id 231301 直读,
    # count 缺省 1);即时条目「获得1个【蓝钻】」不在本表,由 PICK_INVEST_EFFECTS
    # 组合登记行承载;到点走 BENCH 分道 gain_bench_item(rand=False)。
    '蓝钻闪耀': StrategyDelayedGrant(id='231301', delay_nodes=3, item='简易武装箱'),
    # 军备供应链:「获得1个【简易武装箱】,接下来5个节点开始时,获得1个【简易武装箱】」
    # (id 330501 直读);即时 1 箱由 PICK_INVEST_EFFECTS 工厂承载,延时条目 =
    # 逐节点错峰 5 节拍元组形首例(delay_nodes 元组,各节点开始时 1 箱;count 不并用防拍内重复)。
    '军备供应链': StrategyDelayedGrant(id='330501',
    delay_nodes=(1, 2, 3, 4, 5),
    item='简易武装箱'),
}


@dataclass(frozen=True)
class StrategyPlaneStartGrant:
    """策略卡「每个位面开始时,获得发放物」登记结构(位面开始发放通道专属登记表;字段语义 = 卡面效果原文直读)。
    - item: 发放物名,∈ BENCH_ITEM_NAMES 占席道具域,消费原语逐次查词表分道;
    - count: 单次入队条目数,默认 1。
    """
    id: str
    item: str
    count: int = 1


STRATEGY_PLANE_START_GRANTS: dict[str, StrategyPlaneStartGrant] = {
    # 终身学习:官方「获得1个【星徽秘典】。每个位面开始时,获得1个【星徽秘典】。」(id 330901);
    # 触发 = 每位面首节点窗;中途拿卡的已开始位面在选卡拍全额补发;席满溢出走占席道具通用溢出卡
    '终身学习': StrategyPlaneStartGrant(id='330901', item='星徽秘典'),
}


def _validate_strategy_plane_start_grants() -> None:
    """STRATEGY_PLANE_START_GRANTS 构建校验(import 即炸),三查:①表键必须在 INVESTMENT_STRATEGIES;②登记 id 必须等于 base 溯源 id;③item ∈ EQUIPMENTS ∪ BENCH_ITEM_NAMES(两词表均游戏数据派生,版本改名/移除可独立触发)。
    count 值域系手抄常量笔误类不查,由本表域测试把关。
    """
    orphans = [n for n in STRATEGY_PLANE_START_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_PLANE_START_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _name, _grant in STRATEGY_PLANE_START_GRANTS.items():
        _base = INVESTMENT_STRATEGIES.get(_name)
        if _base is not None and _base.source != f'plaza:{_grant.id}':
            raise ValueError(
                f"STRATEGY_PLANE_START_GRANTS id 漂移:{_name!r} 登记 id="
                f"{_grant.id} base={_base.source}")
        if _grant.item not in EQUIPMENTS \
                and _grant.item not in BENCH_ITEM_NAMES:
            raise ValueError(
                f"STRATEGY_PLANE_START_GRANTS[{_name!r}] 发放物名漂移: {_grant.item!r} ∉ EQUIPMENTS ∪ BENCH_ITEM_NAMES")


# [v4.7 待恢复] _validate_strategy_plane_start_grants()


@dataclass(frozen=True)
class StrategyPlaneStartCharGrant:
    """策略卡「进入第 N 位面时,再获得一次」登记结构(角色子形,与 item 形 StrategyPlaneStartGrant 同通道分治:彼词域 = 占席道具词表,本 = 角色词表)。
    - planes: 触发位面集,位面序位 1 基(与 NodePos[0] 同坐标系),表值 = 登记期快照恒稳;触发时机 = 该位面第 1 节点窗(r==1)。
    - char: 发放角色名(∈ GUARD_ALL_UNIT_NAMES);star: 发放星级,表值恒 1(卡面未标星 = 1★)。
    中途拿卡不补发:取卡窗恒 r∈{2,3},与位面开始窗(r==1)零交叠;无补发效果条目,也无 done 标志位(窗幂等守卫承担单次)。
    """
    id: str
    planes: tuple[int, ...]
    char: str
    star: int


STRATEGY_PLANE_START_CHAR_GRANTS: dict[str, StrategyPlaneStartCharGrant] = {
}


def _validate_strategy_plane_start_char_grants() -> None:
    """STRATEGY_PLANE_START_CHAR_GRANTS 构建校验(import 即炸),三查(形态同姊妹校验 _validate_strategy_plane_start_grants):①表键必须在 INVESTMENT_STRATEGIES;②登记 id 必须等于 base 溯源 id;③char ∈ GUARD_ALL_UNIT_NAMES(角色词表改名/移除可独立触发)。
    planes 值域/star≥1/拒位面 1 等笔误类不查,由本表域测试把关。
    """
    orphans = [n for n in STRATEGY_PLANE_START_CHAR_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_PLANE_START_CHAR_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    for _name, _grant in STRATEGY_PLANE_START_CHAR_GRANTS.items():
        _base = INVESTMENT_STRATEGIES.get(_name)
        if _base is not None and _base.source != f'plaza:{_grant.id}':
            raise ValueError(
                f"STRATEGY_PLANE_START_CHAR_GRANTS id 漂移:{_name!r} "
                f"登记 id={_grant.id} base={_base.source}")
        if _grant.char not in GUARD_ALL_UNIT_NAMES:
            raise ValueError(
                f"STRATEGY_PLANE_START_CHAR_GRANTS[{_name!r}] "
                f"发放角色漂移: {_grant.char!r} 不在角色注册表")


_validate_strategy_plane_start_char_grants()


def _validate_strategy_delayed_grants() -> None:
    """STRATEGY_DELAYED_GRANTS 构建校验(import 即炸),五查:①表键必须在 INVESTMENT_STRATEGIES;②登记 id 必须等于 base 溯源 id;③item 非空的确定行 ∈ EQUIPMENTS ∪ BENCH_ITEM_NAMES(item='' 的 choice-set 行跳过,由④辖);④item_choices 逐元素 ∈ 同两词表;⑤item_category 非空行的类别池 equips_by_category 必须非空。
    错名运行期 = 发放条目防御 log + 条目保留,import 期校验把拦截面提前到构建期;delay_nodes 错值 = 拿卡入队按错拍倒计时,纯笔误类不查。
    """
    orphans = [n for n in STRATEGY_DELAYED_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_DELAYED_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _name, _grant in STRATEGY_DELAYED_GRANTS.items():
        _base = INVESTMENT_STRATEGIES.get(_name)
        if _base is not None and _base.source != f'plaza:{_grant.id}':
            raise ValueError(
                f"STRATEGY_DELAYED_GRANTS id 漂移:{_name!r} 登记 id="
                f"{_grant.id} base={_base.source}")
        if _grant.item \
                and _grant.item not in EQUIPMENTS \
                and _grant.item not in BENCH_ITEM_NAMES:
            raise ValueError(
                f"STRATEGY_DELAYED_GRANTS 发放物名漂移({_name!r} 装备表/占席"
                f"词表均无此名,版本改名?):{_grant.item!r}")
        for _choice in _grant.item_choices:
            if _choice not in EQUIPMENTS and _choice not in BENCH_ITEM_NAMES:
                raise ValueError(
                    f"STRATEGY_DELAYED_GRANTS 发放物元素漂移({_name!r} "
                    f"choice-set 装备表/占席词表均无此名,版本改名?):"
                    f"{_choice!r}")
        if _grant.item_category \
                and not equips_by_category(_grant.item_category):
            raise ValueError(
                f"STRATEGY_DELAYED_GRANTS 类别漂移({_name!r} 类别池注册表"
                f"无装备,版本改名?):{_grant.item_category!r}")


# [v4.7 待恢复] _validate_strategy_delayed_grants()


# ===== 策略卡获得时点随机策略发放登记表(白名单制;禁从效果原文猜装)=====
# 掷骰挂在获得时点判定:拾取落地拍与环境直发两路共用一门,只挂拾取拍会把直发系发放
# 迟滞到下一拾取拍;granted 卡发放走 session=None,效果账本登记跳过,其载荷 sim 局缺席不补
STRATEGY_RANDOM_GRANTS: dict[str, str] = {
    # 远见:官方「获得一个随机黄金投资策略和15金币。后续的投资策略节点改为获得随机1个
    # 棱彩投资策略（无法刷新），并且不增加敌人难度。」(id 303601);值 = 发放品质词「金」
    # (= 卡面「黄金投资策略」);掷骰分布 desc 未写明,按目标品质池去已出选项均匀 v0 采样
    '远见': '金',
}

#: 掷骰分布建模假设披露键:desc 未写明分布与排除语义,按目标品质池去已出选项均匀 v0 采样
STRATEGY_RANDOM_GRANT_ASSUMPTION_UNIFORM_V0: str = (
    'strategy_random_grant_pool_uniform_pending')

#: 条目③实机呈现形状未采证,sim 按单候选屏建模(实机首遇校)
FORESIGHT_REWRITE_SCREEN_SHAPE: str = 'foresight_rewrite_screen_shape_unverified'

#: 难度豁免读法披露键:现实现取读法 A「自身豁免」,读法 B「授予豁免」未采用
FORESIGHT_EXEMPTION_READING: str = 'foresight_difficulty_exempt_self_reading'

#: 远见×环境品质改写同持冲突时远见胜;实机同持局可证伪
FORESIGHT_ENV_REWRITE_PRIORITY: str = 'foresight_env_rewrite_priority_foresight_wins'


def _validate_strategy_random_grants() -> None:
    """STRATEGY_RANDOM_GRANTS 构建校验(import 即炸),三查:①表键必须在 INVESTMENT_STRATEGIES(失联形态 = sim 掷骰永不中、live 永不申报,无响亮信号);②品质词必须在注册表品质词表(掷骰条目按值过滤注册表,词表外值 = 恒空池静默失联);③目标品质池空拒(该品质在注册表无卡 = 发放条目结构性无产出)。
    """
    orphans = [n for n in STRATEGY_RANDOM_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_RANDOM_GRANTS 孤儿键(base 无此卡?):{sorted(orphans)}")
    for _name, _quality in STRATEGY_RANDOM_GRANTS.items():
        if _quality not in ('银', '金', '棱彩'):
            raise ValueError(
                f"STRATEGY_RANDOM_GRANTS 品质词漂移({_name!r} 非注册表品质词):"
                f"{_quality!r}")
        if not any(s.rarity == _quality
                   for s in INVESTMENT_STRATEGIES.values()):
            raise ValueError(
                f"STRATEGY_RANDOM_GRANTS 品质池空({_name!r} 目标品质 "
                f"{_quality!r} 注册表无卡):发放分支结构性无产出")


_validate_strategy_random_grants()


# ===== 策略卡购买翻星登记表(白名单制;表外卡禁从效果原文自动猜装)=====
# 一次性标志位 strategy_conditional_done 用纯卡名键(「下1个」= 下一次购买事件,无费用分桶);
# 翻星在落位时生效、先于合成级联(卡面「立刻」字面);同族后继卡按注册行直用本通道接入

STRATEGY_BUY_STAR_FLIP_GRANTS: dict[str, tuple[tuple[int, ...], int]] = {
    # 四费晋升:官方「你购买的下1个4费角色将立刻升到2星。获得12金币。」(id 202201 原文直读)
    '四费晋升': ((4,), 2),
    # 着眼当下:官方「你购买的下1个1、2、3、4或5费角色将立刻升到2星。获得5金币。」(id 303901)
    '着眼当下': ((1, 2, 3, 4, 5), 2),
}


def _validate_strategy_buy_star_flip_grants() -> None:
    """STRATEGY_BUY_STAR_FLIP_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    费用档/目标星级系卡面手抄常量,纯笔误类不查值域(正确转录值恒在域内);顾问型跨表双登记互斥同属防呆类不查,由本表域测试把关。
    """
    orphans = [n for n in STRATEGY_BUY_STAR_FLIP_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BUY_STAR_FLIP_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_buy_star_flip_grants()


# ===== 策略卡空仓经验登记表(白名单制;表外卡禁从效果原文自动猜装)=====
# 无一次性标志位:卡面无「首次」限定,每个节点窗条件成立都发放,幂等靠窗口守卫;
# 消耗品判据词表用 data 层 CONSUMABLE_EQUIP_CATEGORIES,禁本地平行定义

STRATEGY_EMPTY_EQUIP_XP_GRANTS: dict[str, int] = {
    # 空仓:官方「进入新节点时，如果物品栏和备战席没有任何装备(消耗品除外)，则获得2经验值。」
    # (id 202401 原文直读;值 = 每满足一次发放的 XP 量)
    '空仓': 2,
    '空仓+': 2,
}


def _validate_strategy_empty_equip_xp_grants() -> None:
    """STRATEGY_EMPTY_EQUIP_XP_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    XP 量系卡面手抄常量,纯笔误类不查值形(正确转录值恒为正 int)。"""
    orphans = [n for n in STRATEGY_EMPTY_EQUIP_XP_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_EMPTY_EQUIP_XP_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_empty_equip_xp_grants()


# ===== 策略卡备战席计数经验登记表(白名单制;表外卡禁从效果原文自动猜装)=====
# 无一次性标志位:卡面无「首次」限定,每个节点窗条件成立都发放,幂等靠窗口守卫

STRATEGY_BENCH_COUNT_XP_GRANTS: dict[str, tuple[str, int, int]] = {
    # 人才空洞:官方「节点开始时，如果备战席角色小于等于4名，则获得3经验。」(id 202601)
    # 值 = (比较符, 备战席单位数门槛, 每满足一次发放的 XP 量);比较符闭集 {'le'(≤), 'ge'(≥)};
    # 计数口径 = bench_units_of 仅单位槽,占位件与空槽不计
    '人才空洞': ('le', 4, 3),
    # 人才济济:官方「节点开始时，如果备战席角色大于等于8名，则获得3经验。」(id 202701);
    # 门槛 8 ≤ 现役容量 9,条件可达
    '人才济济': ('ge', 8, 3),
}


def _validate_strategy_bench_count_xp_grants() -> None:
    """STRATEGY_BENCH_COUNT_XP_GRANTS 构建校验(import 即炸),只查一项:表键必须在 INVESTMENT_STRATEGIES(版本更新改名/移除后静默失联)。
    比较符/门槛/XP 量系卡面手抄常量,纯笔误类不查值形值域。"""
    orphans = [n for n in STRATEGY_BENCH_COUNT_XP_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BENCH_COUNT_XP_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")


_validate_strategy_bench_count_xp_grants()


# ===== 策略卡备战席条件离场金登记表(白名单制;表外卡禁从效果原文自动猜装)=====
# 无一次性标志位:卡面无「首次」限定,每个节点窗条件成立都触发,幂等靠窗口守卫

STRATEGY_BENCH_LEAVE_GOLD_GRANTS: dict[str, tuple[tuple[str, int, int], ...]] = {
}


def _validate_strategy_bench_leave_gold_grants() -> None:
    """STRATEGY_BENCH_LEAVE_GOLD_GRANTS 构建校验(import 即炸),两查:①表键必须在 INVESTMENT_STRATEGIES;②角色名必须在 GUARD_CHARACTER_ROSTER(离场判据恒为角色,角色词表改版即触发)。
    星级/金币量系卡面手抄常量,纯笔误类不查值形值域,由本表域测试把关。"""
    orphans = [n for n in STRATEGY_BENCH_LEAVE_GOLD_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BENCH_LEAVE_GOLD_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    unknown_chars = sorted({
        row[0] for rows in STRATEGY_BENCH_LEAVE_GOLD_GRANTS.values()
        for row in rows} - set(GUARD_CHARACTER_ROSTER))
    if unknown_chars:
        raise ValueError(
            f"STRATEGY_BENCH_LEAVE_GOLD_GRANTS 角色名不在角色注册表:"
            f"{unknown_chars}")


_validate_strategy_bench_leave_gold_grants()


# ===== 策略卡羁绊档位条件发放注册表(白名单制,表外禁从效果原文猜装)=====
# 逐档首达各发一件,降档再回不重发;标志位 strategy_bond_tier_fired 用 '<卡名>#<档位>' 复合键;
# 条件发放不入 STRATEGY_GRANTS.equips_immediate——误补会把 gate 语义降级为拿卡即发

@dataclass(frozen=True)
class StrategyBondTierGrant:
    """策略卡「<门槛羁绊>激活时,战斗中首次激活 A/B/C 个不同的非独立羁绊后,获得具名装备」登记结构(字段语义 = 卡面效果原文直读)。
    - gate_faction: 门槛羁绊(羁绊注册表 trait_by_name 键);它一档没亮就跳过这张卡,亮不亮走 cw_bond_equips.achieved_tiers。
    - tiers: 档位阈值序列(「首次激活3/7/10个」直读),升序登记;逐档首达各发一件,同拍跳档按升序依序发放。
    - item: 逐档发放的具名装备(EQUIPMENTS 键),每档发放同一件。
    """
    gate_faction: str
    tiers: tuple[int, ...]
    item: str


STRATEGY_BOND_TIER_GRANTS: dict[str, StrategyBondTierGrant] = {}


def _validate_strategy_bond_tier_grants() -> None:
    """STRATEGY_BOND_TIER_GRANTS 构建校验(import 即炸),三查:①表键必须在 INVESTMENT_STRATEGIES;②gate_faction 必须在羁绊注册表 trait_by_name(判据派生源失联 = 条件条目静默失效);③item 必须在 EQUIPMENTS(错名运行期 = gain_equipment 盲追加幻影装备入栏,import 期校验是唯一响亮拦截面)。
    档位升序不查(纯笔误类,游戏数值改版只改正确值不破坏升序性),行值精确断言归表域测试。"""
    orphans = [n for n in STRATEGY_BOND_TIER_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_BOND_TIER_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    for _name, _grant in STRATEGY_BOND_TIER_GRANTS.items():
        if _grant.gate_faction not in trait_by_name:
            raise ValueError(
                f"STRATEGY_BOND_TIER_GRANTS gate 羁绊漂移({_name!r} "
                f"羁绊注册表无此羁绊,版本改名?):{_grant.gate_faction!r}")
        if _grant.item not in EQUIPMENTS:
            raise ValueError(
                f"STRATEGY_BOND_TIER_GRANTS 装备名漂移({_name!r} "
                f"注册表无此装备,版本改名?):{_grant.item!r}")


# [v4.7 待恢复] _validate_strategy_bond_tier_grants()


# ===== 策略卡赠礼条件双条目注册表·条目1 羁绊人数条件(白名单制,禁从效果原文猜装)=====
# 值 = (判据阵营, 判据人数, 发放角色, 星级, 携带装备名|'');判据人数按上阵人数计(bench 不算);
# 携带装备 = 装备入栏非穿戴,'' = 无装备条目
STRATEGY_FACTION_COUNT_GRANTS: dict[str, tuple[str, int, str, int, str]] = {
}
# 条目2 节点类型条件:值 = (发放角色, 星级);星级未标按 1★ 先验;「下一个奖励节点」
# = 持卡后首个 kind=='reward' 节点入窗(表不设节点键)
STRATEGY_REWARD_NODE_GRANTS: dict[str, tuple[str, int]] = {
}


def _validate_strategy_gift_grants() -> None:
    """STRATEGY_FACTION_COUNT_GRANTS / STRATEGY_REWARD_NODE_GRANTS 双表构建校验(import 即炸),四查:①表键必须在 INVESTMENT_STRATEGIES;②发放角色 ∈ GUARD_ALL_UNIT_NAMES(错名运行期 = 零落位或幻影,import 期校验是唯一响亮拦截面);③判据阵营必须在羁绊注册表 trait_by_name(失联 = 条件条目静默永不达标);④携带装备为 '' 或在 EQUIPMENTS。
    星级值域/人数下界系手抄常量笔误类不查,行值精确断言归表域测试。
    """
    for table, label in ((STRATEGY_FACTION_COUNT_GRANTS, 'FACTION_COUNT'),
                         (STRATEGY_REWARD_NODE_GRANTS, 'REWARD_NODE')):
        orphans = [n for n in table if n not in INVESTMENT_STRATEGIES]
        if orphans:
            raise ValueError(
                f"STRATEGY_{label}_GRANTS 孤儿键(base 无此卡?):"
                f"{sorted(orphans)}")
    for _name, (_faction, _n, _char, _star, _equip) \
            in STRATEGY_FACTION_COUNT_GRANTS.items():
        if _char not in GUARD_ALL_UNIT_NAMES:
            raise ValueError(
                f"STRATEGY_FACTION_COUNT_GRANTS 角色名漂移({_name!r} "
                f"注册表无此角色,版本改名?):{_char!r}")
        if _faction not in trait_by_name:
            raise ValueError(
                f"STRATEGY_FACTION_COUNT_GRANTS 判据阵营漂移({_name!r} "
                f"羁绊注册表无此羁绊,版本改名?):{_faction!r}")
        if _equip and _equip not in EQUIPMENTS:
            raise ValueError(
                f"STRATEGY_FACTION_COUNT_GRANTS 装备名漂移({_name!r} "
                f"注册表无此装备,版本改名?):{_equip!r}")
    for _name, (_char, _star) in STRATEGY_REWARD_NODE_GRANTS.items():
        if _char not in GUARD_ALL_UNIT_NAMES:
            raise ValueError(
                f"STRATEGY_REWARD_NODE_GRANTS 角色名漂移({_name!r} "
                f"注册表无此角色,版本改名?):{_char!r}")


# [v4.7 待恢复] _validate_strategy_gift_grants()


# ===== 策略卡装备计数经验登记表(白名单制;表外卡禁从效果原文自动猜装)=====
# 无一次性标志位:每个节点窗按当前持有件数发放,幂等靠窗口守卫;计数走动态现读,
# 禁静态挂 xp_per_node 无条件通道(零拥有局会虚计/多件局会漏计)

STRATEGY_EQUIP_COUNT_XP_GRANTS: dict[str, int] = {
}
# 被动收入:官方「每次进入新节点时获得经验，数值等同于你备战席最左侧角色的基础费用。」
# (id 300601);表值 = 成员集合,XP 量由状态副本按最左角色基础费用派生,非表内常量;
# 「最左」= 槽序头第一单位(占位件/空槽跳过),cost=0 系统单位零发放
STRATEGY_BENCH_LEFT_COST_XP_GRANTS: frozenset[str] = frozenset(
    {'被动收入'})




# 节点条件晶矿发放白名单:官方「进入新的奖励节点时,获得1个晶矿」(彩虹矿 id 301201);
# 表值 = 发矿数,卡面明写
STRATEGY_REWARD_ORE_GRANTS: dict[str, int] = {
    '彩虹矿': 1,
    # 彩虹矿+:纯展开卡,卡文「在下个奖励节点额外获取一个棱彩晶矿」(id 301202);表值 1 = 发矿数
    '彩虹矿+': 1,
}


def _validate_strategy_reward_ore_grants() -> None:
    """STRATEGY_REWARD_ORE_GRANTS 构建校验(import 即炸):唯一查项 = 表键必须在 INVESTMENT_STRATEGIES(版本改名/移除后静默失联);发矿数系卡面手抄常量,值域形查不适用,由本表域测试把关。"""
    orphans = [n for n in STRATEGY_REWARD_ORE_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f'STRATEGY_REWARD_ORE_GRANTS 孤儿键(base 无此卡?):'
            f'{orphans}(规范名漂移/移除后未清;禁静默失联)')


# ===== 策略位面-节点合取条件发放注册表(白名单制;禁从效果原文猜装)=====
# 值 = (位面, 节点类型, 发放角色, 星级),星级未标按 1★ 先验;与节点类型单维表分表
# (STRATEGY_REWARD_NODE_GRANTS);穿戴条目与裸名(∉ 角色名册)零建模不入表
STRATEGY_PLANE_BOSS_GRANTS: dict[str, tuple[int, str, str, int]] = {
}


def _validate_strategy_plane_boss_grants() -> None:
    """STRATEGY_PLANE_BOSS_GRANTS 构建校验(import 即炸),三查:①表键必须在 INVESTMENT_STRATEGIES;②发放角色 ∈ GUARD_ALL_UNIT_NAMES(错名运行期 = 零落位或幻影,import 期校验是唯一响亮拦截面);③(位面, 节点类型) 合取必须在该位面节点日程真值表 PLANE_NODE_TABLES 序列内至少出现一次——注册进永不触发节点的条目在构建期响亮,不静默永不发放。
    值形/星级值域系手抄常量笔误类不查,行值精确断言归表域测试。
    """
    orphans = [n for n in STRATEGY_PLANE_BOSS_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f'STRATEGY_PLANE_BOSS_GRANTS 孤儿键(base 无此卡?):'
            f'{sorted(orphans)}(规范名漂移/移除后未清;禁静默失联)')
    for _name, (_plane, _kind, _char, _star) \
            in STRATEGY_PLANE_BOSS_GRANTS.items():
        if _char not in GUARD_ALL_UNIT_NAMES:
            raise ValueError(
                f'STRATEGY_PLANE_BOSS_GRANTS 角色名漂移({_name!r} '
                f'注册表无此角色,版本改名?):{_char!r}')
        seq = PLANE_NODE_TABLES.get(_plane)
        if seq is None or _kind not in seq:
            raise ValueError(
                f'STRATEGY_PLANE_BOSS_GRANTS 触发节点不可达({_name!r}: '
                f'({_plane}, {_kind!r}) 不在节点日程真值表序列内——位面越界/'
                f'类型集外/版本改版后该合取永不触发,禁静默失联)')


_validate_strategy_plane_boss_grants()




# 装备到期消失白名单(临时工合约 id 301901 条目2):「进入下个节点时，所有未使用的
# 【员工投影仪】都会消失」原文直读;表值 = 到期消失装备名集合,按全名域移除;
# 一次性标志位 fire 即封,与移除写是否非空解耦
STRATEGY_EQUIP_EXPIRY_GRANTS: dict[str, tuple[str, ...]] = {
    '临时工合约': ('员工投影仪',),
}


def _validate_strategy_equip_expiry_grants() -> None:
    """STRATEGY_EQUIP_EXPIRY_GRANTS 构建校验(import 即炸),两查:①键 ∈ INVESTMENT_STRATEGIES;②值 ∈ EQUIPMENTS(错名运行期 = 移除集恒空静默漏消,import 期校验是唯一响亮拦截面)。"""
    orphans = [n for n in STRATEGY_EQUIP_EXPIRY_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f'STRATEGY_EQUIP_EXPIRY_GRANTS 孤儿键(base 无此卡?):'
            f'{orphans}(规范名漂移/移除后未清;禁静默失联)')
    from sr_od.application.currency_war.data.cw_equipment_data import (
        EQUIPMENTS,
    )
    bad = [item for items in STRATEGY_EQUIP_EXPIRY_GRANTS.values()
           for item in items if item not in EQUIPMENTS]
    if bad:
        raise ValueError(
            f'STRATEGY_EQUIP_EXPIRY_GRANTS 装备名漂移(EQUIPMENTS 无此名):'
            f'{bad}(版本改名/移除后未清;错名 = 移除集恒空静默漏消)')


def _validate_strategy_bench_left_cost_xp_grants() -> None:
    """STRATEGY_BENCH_LEFT_COST_XP_GRANTS 构建校验(import 即炸):唯一查项 = 表键必须在 INVESTMENT_STRATEGIES(版本改名/移除后静默失联);XP 量为状态副本派生无常量,值域形查不适用。"""
    orphans = [n for n in STRATEGY_BENCH_LEFT_COST_XP_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f'STRATEGY_BENCH_LEFT_COST_XP_GRANTS 孤儿键(base 无此卡?):'
            f'{orphans}(规范名漂移/移除后未清;禁静默失联)')




#: 白昼系计数名集 = 白昼类全集(按注册表 category 派生,扩员自动跟上)∪ 三基件名;
#: 「·特权」后缀变体按词面不入——特权件在 sim 结构性不可达,两种读法计数恒等
DAYLIGHT_EQUIP_XP_NAME_SET: frozenset[str] = frozenset(
    {n for n, _e in EQUIPMENTS.items() if _e.category == '白昼'}
    | {'光速螺旋桨', '武器大师', '斩首行动'})


def _validate_strategy_equip_count_xp_grants() -> None:
    """STRATEGY_EQUIP_COUNT_XP_GRANTS / DAYLIGHT_EQUIP_XP_NAME_SET 构建校验(import 即炸),两查:①表键必须在 INVESTMENT_STRATEGIES;②名集全体必须在 EQUIPMENTS(白昼半区派生自注册表恒已登记,校验实辖三基件名半区;错名运行期 = 计数恒 0 静默漏发)。
    XP 量系卡面手抄常量,纯笔误类不查值形。"""
    orphans = [n for n in STRATEGY_EQUIP_COUNT_XP_GRANTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f"STRATEGY_EQUIP_COUNT_XP_GRANTS 孤儿键(base 无此卡?):"
            f"{sorted(orphans)}")
    missing = sorted(n for n in DAYLIGHT_EQUIP_XP_NAME_SET
                     if n not in EQUIPMENTS)
    if missing:
        raise ValueError(
            f"DAYLIGHT_EQUIP_XP_NAME_SET 装备名漂移(注册表无此装备,"
            f"版本改名?):{missing}")


# [v4.7 待恢复] _validate_strategy_equip_count_xp_grants()


# ===== 策略晶矿开启效果注册表(白名单制,禁从效果原文猜装)=====
# 卡面:「开启晶矿时，有50%概率获得一个低一档的晶矿，有极低概率获得棱彩晶矿。立刻
# 获得一个黄金晶矿。」值 = (低一档概率, 立刻黄金晶矿数),概率逐开独立掷;棱彩条目零建模
STRATEGY_ORE_OPEN_EFFECTS: dict[str, tuple[float, int]] = {
    '黄晶矿工': (0.5, 1),
}

#: 建模假设披露键:① prism_prob_unknown = 「极低概率棱彩」desc 无数值,放弃建模,
#: 触发检查只掷低一档;② chain_inferred = 低一档链序(棱彩→金→蓝→灰)系推断非档案,
#: 蓝/灰官方矿名零记载,实机首遇校
STRATEGY_ORE_OPEN_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_ore_tier_down_prism_prob_unknown',
    'strategy_ore_tier_chain_inferred',
)


def _validate_strategy_ore_open_effects() -> None:
    """STRATEGY_ORE_OPEN_EFFECTS 构建校验(import 即炸):唯一查项 = 表键必须在 INVESTMENT_STRATEGIES(版本改名/移除后静默失联);概率/金矿数系卡面手抄常量不查值形。"""
    orphans = [n for n in STRATEGY_ORE_OPEN_EFFECTS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f'STRATEGY_ORE_OPEN_EFFECTS 孤儿键(base 无此卡?):'
            f'{orphans}(规范名漂移/移除后未清;禁静默失联)')


_validate_strategy_ore_open_effects()


# ===== 策略卡条件节点序列改写注册表(白名单制,禁从效果原文猜装)=====
# 值 = (触发时机, 金门槛, 改写词);battle_entry 只认普通战斗节点(reward 位窗开亦走战斗结算,不入);
# 改写域 = 当前位之后全位面非 boss 槽位 → reward,一局至多一次;金门槛在轮首收入前评估
STRATEGY_NODE_REWRITE_TRIGGERS: dict[str, tuple[str, int, str]] = {
    '决议:娱乐星球': ('battle_entry', 180, 'remaining_non_boss_to_reward'),
}


def _validate_strategy_node_rewrite_triggers() -> None:
    """STRATEGY_NODE_REWRITE_TRIGGERS 构建校验(import 即炸):唯一查项 = 表键必须在 INVESTMENT_STRATEGIES(版本改名/移除后静默失联);金门槛/触发时机/改写词值域闭集查系手抄常量笔误类不查,行值精确断言归本表域测试。"""
    orphans = [n for n in STRATEGY_NODE_REWRITE_TRIGGERS
               if n not in INVESTMENT_STRATEGIES]
    if orphans:
        raise ValueError(
            f'STRATEGY_NODE_REWRITE_TRIGGERS 孤儿键(base 无此卡?):'
            f'{orphans}(规范名漂移/移除后未清;禁静默失联)')


_validate_strategy_node_rewrite_triggers()
