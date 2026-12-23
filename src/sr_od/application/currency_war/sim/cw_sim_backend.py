"""sim 游戏后端 SimBackend(驱动反转;状态副本本体 + 画面状态机 + overlay 触发层):真流程当驱动者,本后端 = sim 状态副本,组合持有 GameState(禁子类),一实例一局。
字段收敛判据(状态容器一份,禁第三形态):实机可观察/影响玩法的状态副本事实 → 状态容器 Field;生成器采样簿记 → 本后端私有。
画面状态机:状态 = (screen_info 档名, 子态载荷),转移源两类:动作后果声明(经 cw_sim_ports.declare_world 喂入 advance)与点击源(经端口 click_answer 感知)。
后端自有采样全部由 seed 派生(stream_rng 流键)。
装配:install_backend = 端口槽装配,uninstall_backend 幂等复位;测试 teardown 必卸(端口槽为进程全局)。
"""
from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_shop_odds import (
    REFRESH_PROB,
    SHOP_SLOTS,
)
from sr_od.application.currency_war.data.cw_synthesis import SYNTHESIS_BASES
from sr_od.application.currency_war.kernel.cw_battle_calib import (
    roll_rotation_per_stage,
)
from sr_od.application.currency_war.kernel.cw_economy import (
    LostNodeRef,
    RoundStartIncome,
    effective_cost,
    round_start_income,
    world_shop_refresh_cost,
)
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    BOARD_REWRITE_SELL_ALL_DEAL,
    CounterKey,
)
from sr_od.application.currency_war.kernel.cw_env_grants import (
    check_env_boss_grants,
    check_env_dot_grants,
    check_env_interest_grants,
    check_env_streak_grants,
    on_diamond_acquired,
)
from sr_od.application.currency_war.kernel.cw_events import (
    EncounterOption,
    PlannerOption,
    SupplyOption,
)
from sr_od.application.currency_war.kernel.cw_gain_chain import (
    GAIN_CHAIN_PRODUCER,
    LEVEL_GRANT_PRODUCER,
    check_strategy_battle_end_heal,
    check_strategy_battle_grants,
    check_strategy_bench_count_xp,
    check_strategy_bench_leave_gold,
    check_strategy_bench_left_cost_xp,
    check_strategy_bond_battle_grants,
    check_strategy_bond_tier_grants,
    check_strategy_boss_battle_grants,
    check_strategy_boss_clear_gold,
    check_strategy_boss_completion_grants,
    check_strategy_boss_end_heal,
    check_strategy_empty_equip_xp,
    check_strategy_equip_count_xp,
    check_strategy_equip_expiry,
    check_strategy_gift_grants,
    check_strategy_hp_loss_gold,
    check_strategy_hp_loss_grants,
    check_strategy_kechuan_wear_grants,
    check_strategy_level_equip_grants,
    check_strategy_level_grants,
    check_strategy_node_char_grants,
    check_strategy_node_rewrite,
    check_strategy_plane_boss_grants,
    check_strategy_plane_start_grants,
    check_strategy_reward_ore_grants,
    check_strategy_win_gold_grants,
    consume_strategy_interest_topup,
    discharge_due_item_grants,
    discharge_due_item_opens,
    discharge_due_kechuan_leaves,
    discharge_due_strategy_grants,
    discharge_strategy_bond_battle_grants,
    gain_bench_item,
    gain_character,
    gain_equipment,
    gain_invest_env,
    gain_invest_strategy,
    take_strategy_death_save,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ENV_XP_WINDOW_DISCLOSURES,
    GAME_STATE_SCHEMA_VERSION,
    GameState,
    NodeKey,
    OreSight,
    ShopPayload,
    clear_pending_loss,
    effective_node_pos,
    node_kind_of,
    observe_node_anchor,
    refresh_shop_randomized_pending_stamp,
    seed_opening_state,
    settle_xp_observe,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_ORE_GRANTS,
    ENV_ORE_PANEL_BONUS,
    ENV_POOL_REWRITE,
    ENV_REROLL_ASSUMPTION_POOL,
    ENV_REROLL_NAMES,
    ENV_SUPPLY_EQUIP_COUNT,
    FORESIGHT_ENV_REWRITE_PRIORITY,
    FORESIGHT_EXEMPTION_READING,
    FORESIGHT_REWRITE_SCREEN_SHAPE,
    HYPEREMIT_SPEC_ID,
    HYPEREMIT_SPEC_NAME,
    INVESTMENT_ENVS,
    INVESTMENT_STRATEGIES,
    STRATEGY_BATTLE_HEAL_SCOPE_ASSUMPTION,
    STRATEGY_BENCH_LEAVE_GOLD_GRANTS,
    STRATEGY_BOSS_HEAL_HP_CAP_ASSUMPTION,
    STRATEGY_BOSS_HEAL_PERFECT_WIN_BIAS,
    STRATEGY_DEATH_SAVE_ASSUMPTION_KEYS,
    STRATEGY_DELAYED_GRANTS,
    STRATEGY_DELAYED_OFFERS,
    STRATEGY_ECONOMY,
    STRATEGY_EFFECTS,
    STRATEGY_HP_LOSS_BUCKET_ASSUMPTION,
    STRATEGY_HP_LOSS_GOLD_BASELINE_ASSUMPTION,
    STRATEGY_NODE_REWRITE_TRIGGERS,
    STRATEGY_PLANE_START_GRANTS,
    STRATEGY_RANDOM_GRANT_ASSUMPTION_UNIFORM_V0,
    STRATEGY_RANDOM_GRANTS,
    STRATEGY_WIN_GOLD_SCOPE_ASSUMPTION,
    StrategyDelayedOffer,
    aggregate_economy,
    dakuozhao_deduction_plan,
    get_strategy,
    normalize_invest_name,
    strategy_loss_battle_modifier,
)
from sr_od.application.currency_war.kernel.cw_levelup_callbacks import (
    take_levelup_world_decl,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    NodePos,
    PlaneSeqMissingError,
    final_supply_pos,
    node_sequence_of,
    sequence_next,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    DIAMOND_EQUIP_NAMES,
)
from sr_od.application.currency_war.kernel.cw_ore_channel import (
    check_ore_declared_level,
    report_spheres_observed,
)
from sr_od.application.currency_war.kernel.cw_overlay_register import (
    consume_screen_change,
)
from sr_od.application.currency_war.kernel.cw_pool import (
    grant_bucket_names,
)
from sr_od.application.currency_war.kernel.cw_reward_node import (
    PIGGY_ENV_NAMES,
)
from sr_od.application.currency_war.kernel.cw_screen_report.box_pick import (
    CwScreenBoxPickObs,
    report_screen_box_pick_obs,
)
from sr_od.application.currency_war.kernel.cw_screen_report.encounter import (
    CwScreenEncounterObs,
    report_screen_encounter_obs,
)
from sr_od.application.currency_war.kernel.cw_screen_report.invest_env import (
    CwScreenInvestEnvObs,
    report_screen_invest_env_obs,
)
from sr_od.application.currency_war.kernel.cw_screen_report.invest_strategy import (
    CwScreenInvestStrategyObs,
    report_screen_invest_strategy_obs,
)
from sr_od.application.currency_war.kernel.cw_screen_report.planner import (
    CwScreenPlannerObs,
    report_screen_planner_obs,
)
from sr_od.application.currency_war.kernel.cw_screen_report.supply_node import (
    CwScreenSupplyNodeObs,
    report_screen_supply_node_obs,
)
from sr_od.application.currency_war.kernel.cw_shop_deal import (
    sample_shop_deal,
    sample_shop_deal_forced,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl
from sr_od.application.currency_war.obs.cw_node_reader import NodeSlot
from sr_od.application.currency_war.obs.cw_plane_detail_obs import (
    PlaneDetailFrameReading,
)
from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.application.currency_war.sim.cw_sim_base import (
    logic_sig,
    obs_sig,
    sim_evidence,
)
from sr_od.application.currency_war.sim.cw_sim_battle import (
    SIM_BATTLE_FACE,
    SIM_REWARD_FREE_WIN_FACE,
    apply_hp_outcome,
    settle_battle,
)
from sr_od.application.currency_war.sim.cw_sim_enemy import (
    BOSS_DEDUP_PENDING,
    DIFFICULTY_BASE_PENDING_U25,
    HOLY_GRAIL_PENDING,
    DifficultyRecord,
    difficulty_of,
    resolve_plane_bosses,
)
from sr_od.application.currency_war.sim.cw_sim_opening import apply_opening
from sr_od.application.currency_war.sim.cw_sim_overlay import (
    OVERLAY_PARAM_PENDING,
)
from sr_od.application.currency_war.sim.cw_sim_run_config import RunConfig
from sr_od.application.currency_war.sim.cw_sim_streams import stream_rng
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

# ============================================================ 画面档名常量

SCREEN_PREP: str = '货币战争-备战'
SCREEN_SHOP: str = '货币战争-备战-开商店'
SCREEN_BRIEFING: str = '货币战争-简报'
SCREEN_INVEST_ENV: str = '货币战争-投资环境'
SCREEN_INVEST_STRATEGY: str = '货币战争-投资策略'
SCREEN_SUPPLY: str = '货币战争-补给'
SCREEN_ENCOUNTER: str = '货币战争-遭遇节点'
SCREEN_BOSS_BRIEFING: str = '货币战争-BOSS简报'
SCREEN_PLANE_TRANSITION: str = '货币战争-位面过渡'
SCREEN_PLANE_INTEL: str = '货币战争-位面详情'
SCREEN_BOX: str = '货币战争-备战-武装箱选择'
SCREEN_EXPERT: str = '货币战争-备战-专家邀请函'
SCREEN_PLANNER: str = '货币战争-银狼升星'
#: 战斗窗口呈现屏,sim 结算瞬时完成(战斗等待动画窗属实机时间维);档名取流程消费面
#: 「货币战争-结算」(currency_war_settlement.yml「按钮-继续挑战」宿主屏),档名错位则推进链不可达。
SCREEN_SETTLE: str = '货币战争-结算'
#: 局终呈现屏(done 后终态;胜利/死亡两源共用);非金路径档名,observe 该档名按未注册报错。
SCREEN_LOBBY: str = '货币战争-大厅'

#: 备战子态载荷值(备战档第二元;'' = 常规备战)
PREP_SUB_ORE: str = 'ore'                    # 晶矿子态(奖励节点,gs.spheres 面板在场)
PREP_SUB_WAIT_ONE_ONE: str = 'wait_one_one'  # 开局补给动画等待变体(瞬时)

# ============================================================ 收入规则件


#: 战斗类节点词表:连胜转移与败态归宿的判据;补给/奖励轮不动连胜。
#: 奖励节点结算走战斗框架但收入分支仍为 reward,不入本表。
COMBAT_NODE_TYPES: frozenset[str] = frozenset({'battle', 'encounter', 'boss'})

#: 非战斗收入分支节点词表;收入分支优先级 supply/reward 先于败补(kernel 分支序),
#: 败态在这些轮保留、待下一战斗轮消费。
INCOME_BRANCH_NODE_TYPES: frozenset[str] = frozenset({'supply', 'reward'})

#: 免战跳过按钮作用的节点范围:仅普通战斗(卡面「进入战斗节点时」的类型读法)。
#: 实机若在遭遇/首领/奖励备战帧也出现按钮,校准挂披露键
#: CW_SKIP_SCOPE_BATTLE_ONLY_ASSUMPTION;失配时单点改本常量,禁按 COMBAT_NODE_TYPES 顺延扩域。
CW_SKIP_NODE_KINDS: frozenset[str] = frozenset({'battle'})


@dataclass(frozen=True)
class IncomeApplied:
    """轮首收入应用回声(账面分解 + 落账后金;局内披露/判读消费)。"""

    row: RoundStartIncome
    gold_before: int
    gold_after: int


def income_modifiers_of(gs: GameState) -> tuple[float, int, int | None]:
    """持卡聚合的收入修饰 (win_reward_mult, interest_flat, cap_override):倍率取最大不叠乘/flat 求和/cap 取宽。
    cap None = 无覆写,由 interest_cap_resolved 归一链回默认。
    """
    eff = aggregate_economy(list(gs.active_strategies.value or []))
    return eff.win_reward_mult, eff.interest_flat_per_node, \
        eff.interest_cap_override


def strategy_xp_per_node_of(gs: GameState) -> int:
    """持卡聚合的每节点静态经验量(买断制 xp_per_node=4;静态量通道,条件 XP 族走各自 check_* 纯判定,禁动态计数挂此)。零 rng 纯读。"""
    return aggregate_economy(list(gs.active_strategies.value or [])).xp_per_node


def strategy_boss_gold_of(gs: GameState) -> int:
    """持卡策略聚合的进 boss 节点金(特战资金系,进 boss 节点每窗一笔,多卡求和)。
    返回 0 = 无该金效果条目,调用方零值零写。
    只 sim 侧补写:live 金由观察覆盖兜底,金面禁 logic 直写防双计;sim 自持账无观察可兜,不发则持卡局金偏低。
    """
    return aggregate_economy(
        list(gs.active_strategies.value or [])).gold_per_boss_node


def strategy_final_supply_gold_of(gs: GameState) -> int:
    """持卡策略聚合的「最后一个补给阶段」金(尾款交付系,多卡求和,整局一次,基准 = 展平全序列最末 supply 位)。
    返回 0 = 无该金效果条目,调用方零值零写。
    只 sim 侧补写:live 金由观察覆盖兜底,金面禁 logic 直写防双计;sim 自持账无观察可兜,不发则持卡局金偏低。
    """
    return aggregate_economy(
        list(gs.active_strategies.value or [])).gold_at_final_supply


def strategy_invest_node_gold_of(gs: GameState) -> int:
    """持卡策略聚合的每节点金(定期福利系,进任意节点窗每窗一笔,多卡求和;剩余价值/按劳分配的注册值 = 条件金每节点期望近似,条件与上限未建模)。
    返回 0 = 无该金效果条目,调用方零值零写。
    只 sim 侧补写:live 金由观察覆盖兜底,金面禁 logic 直写防双计;sim 自持账无观察可兜,不发则持卡局金偏低。
    """
    return aggregate_economy(
        list(gs.active_strategies.value or [])).gold_per_node


#: 分期金「现在」效果条目实存性披露键(实机未证假设):sim 现役只建模「节点」效果条目,
#: 「拿卡当场 +7」是否真发、共 4 次还是 3 次均待实机采证(持卡局金轨迹当场段有无即判);
#: 退役条件 = 实机局采得拿卡帧金轨迹定案。
STRATEGY_GOLD_NEXT_NODES_NOW_LEG_UNVERIFIED: str = (
    'strategy_gold_next_nodes_now_leg_unverified')


def apply_invest_installment_gold(gs: GameState, *, plane: int,
                                  round_num: int) -> int:
    """持卡分期金节点窗效果条目(长期主义系「接下来 count 次」,每卡每窗一笔);递减字段 gs.strategy_gold_next_nodes_left(键 = 卡规范名,值 = 剩余条数)。
    发金按卡名直读注册值,禁 aggregate_economy(count 取 max 丢卡窗、amount 求和错额);注册表缺行/零额 = 跳过不递减下次窗自愈;凡进窗即一期。
    坑:无内建幂等(靠调用方节点窗守卫),窗口路径外直调会双发;evidence 前缀含完整卡名,消费侧过滤禁裸前缀匹配(「长期主义」是「长期主义+」真前缀);返回本窗发金笔数。
    """
    remaining = dict(gs.strategy_gold_next_nodes_left.value or {})
    if not remaining:
        return 0
    fired = 0
    for canon, left in list(remaining.items()):
        if int(left) <= 0:
            continue
        eff = STRATEGY_ECONOMY.get(canon)
        amount = eff.gold_next_nodes_amount if eff is not None else 0
        if amount <= 0:
            continue
        tag = f'strategy:installment:{canon}:p{plane}r{round_num}'
        gs.observe(gs.gold, int(gs.gold.value or 0) + amount,
                   evidence=sim_evidence(tag),
                   sig=obs_sig(group_id='sim:strategy'))
        remaining[canon] = int(left) - 1
        fired += 1
    if fired:
        gs.write_logic(gs.strategy_gold_next_nodes_left, remaining,
                       produced_by='SimBackend',
                       evidence=f'strategy:installment:p{plane}r{round_num}',
                       sig=logic_sig('sim:strategy'))
    return fired


def apply_round_start_income(gs: GameState, *, plane: int, round_num: int,
                             node_type: str, streak: int,
                             pending_loss: LostNodeRef | None = None,
                             interest_floor: int = 0,
                             ) -> IncomeApplied:
    """轮首收入结算并 obs 写金(节点推进序列调用一次);streak = 收入侧无符号连胜计数(带符号派生读 = max(signed, 0))。
    pending_loss = 上一败掉的战斗类节点引用(gs.pending_loss):非 supply/reward 节点传入触发败补;supply/reward 轮不传,败态保留到下一战斗轮;消费后清回 None 由调用方负责。
    interest_floor = 开源节流条件息顶满下限(载体消费位传入,见 _begin_node_window)。
    """
    mult, flat, cap = income_modifiers_of(gs)
    gold_before = int(gs.gold.value or 0)
    effective_loss = (pending_loss
                      if node_type not in INCOME_BRANCH_NODE_TYPES else None)
    row = round_start_income(
        plane, round_num, node_type, gold_before, streak,
        lost_node=effective_loss, win_reward_mult=mult,
        interest_flat=flat, interest_cap=cap, interest_floor=interest_floor)
    gold_after = gold_before + row.total
    tag = f'income:p{plane}r{round_num}'
    gs.observe(gs.gold, gold_after, evidence=sim_evidence(tag),
               sig=obs_sig(group_id=f'sim:{tag}'))
    # 利息累计入账 + 条件发放检查:supply/reward/败补/常规四分支的 interest 都在此一处收尾,
    # check 在金落账后执行。本函数无内建幂等,防重靠调用方窗口守卫(_begin_node_window)——
    # 窗口路径外直调会双加。
    gs.effects.record_interest_earned(row.interest)
    check_env_interest_grants(gs, logic_sig('sim:env'))
    return IncomeApplied(row=row, gold_before=gold_before,
                         gold_after=gold_after)


def streak_income_after(streak: int, *, node_type: str,
                        won: bool, keep_on_loss: bool = False) -> int:
    """收入侧无符号连胜计数转移(战斗类胜 +1/败归零;奖励/补给不动;扑满帧经 node_type='reward' 恒原样返回)。
    keep_on_loss = 败局连胜维持(嘴硬族,仅带符号正值维持;读法边界见 streak_signed_after)。
    本函数保留给纯函数判读/测试对账,后端运行面用状态容器带符号派生,不再用本函数。"""
    if node_type not in COMBAT_NODE_TYPES:
        return streak
    if not won and keep_on_loss:
        return streak if streak > 0 else 0
    return streak + 1 if won else 0


def streak_signed_after(streak_signed: int, *, node_type: str,
                        won: bool, piggy: bool = False,
                        keep_on_loss: bool = False) -> int:
    """状态容器带符号连胜转移(连胜 +/连败 −;战斗类胜 +1/败取负向计数;奖励/补给轮不动)。
    扑满帧例外(piggy=True):胜 +1/败清零——败清零非负账,深井角斗场等连胜触发器读共用账自然跟随。
    keep_on_loss = 败局连胜维持(嘴硬族):仅带符号正值维持(signed>0 → 原值保留,非正值照常转移),辖战斗类与扑满帧两败局分支。"""
    if piggy:
        if won:
            return streak_signed + 1 if streak_signed > 0 else 1
        return streak_signed if (keep_on_loss and streak_signed > 0) else 0
    if node_type not in COMBAT_NODE_TYPES:
        return streak_signed
    if won:
        return streak_signed + 1 if streak_signed > 0 else 1
    if keep_on_loss and streak_signed > 0:
        return streak_signed
    return streak_signed - 1 if streak_signed < 0 else -1


# ============================================================ 经验规则件


#: 节点基础经验表,数值依据 docs/game/currency_war/research/xp-rules.md。
NODE_XP_BY_TYPE: dict[str, int] = {
    'battle': 2,
    'reward': 2,
    'encounter': 2,
    'supply': 0,
    'boss': 12,
}

#: 披露键:BOSS +12 构成、P3 低难度经验、改道类经验均候实机数据,暂未核实。
NODE_XP_PENDING_U17: str = 'node_xp_pending_u17'


def apply_node_xp(gs: GameState, *, node_type: str) -> int:
    """节点结算基础经验入账(补给 +0 = 表内显式档);集外节点型 = 0 经验不入账(词表漂移在调用方暴露)。
    返回本节点实际入账经验量。
    """
    amount = NODE_XP_BY_TYPE.get(node_type, 0)
    if amount <= 0:
        return 0
    settle_xp_observe(gs, amount, sig=obs_sig(group_id='sim:xp'),
                      evidence=sim_evidence('xp:node'))
    return amount


def apply_strategy_pick_xp(gs: GameState, picked: Sequence[str]) -> int:
    """策略选卡落地拍即时经验入账(辖域 = 注册表 xp_instant>0 全体,字段分派非单卡特判)。
    sim 无观察、经验只有自持账,选卡当场即时型不在 kernel 获得链发放,不发则持卡局等级进度失真(下游发牌分布/上阵上限/升级决策全链读等级现值)。
    数额逐卡直读 STRATEGY_ECONOMY,禁 aggregate_economy(聚合字段集不含 xp_instant,误走 = 静默零发放);返回本批实际入账经验总量。
    """
    total = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        eff = STRATEGY_ECONOMY.get(canon)
        amount = eff.xp_instant if eff is not None else 0
        if amount <= 0:
            continue
        settle_xp_observe(gs, amount, sig=obs_sig(group_id='sim:xp'),
                          evidence=sim_evidence(f'xp:strategy_pick:{canon}'))
        total += amount
    return total


def apply_strategy_plane_refire_xp(gs: GameState,
                                   picked: Sequence[str]) -> int:
    """策略选卡落地拍位面段补发经验入账(辖域 = 注册表 xp_per_plane>0 全体):「现在以及每个位面开始时」族中途拿卡时,当前已开始的位面其位面段全额补发。
    位面段 XP 挂 sim 位面首节点窗、只发登记后到达的 (plane,1) 窗,sim 无观察,不补则持卡局等级进度失真;已开始判据 = gs.node 在场(登记恒在节点窗内,进窗已消费位面开始边界),None = 保守零补发(禁猜)。
    数额逐卡直读 STRATEGY_ECONOMY,禁 aggregate_economy(聚合字段集不含 xp_per_plane,误走 = 静默零发放);返回本批入账经验总量。
    """
    if gs.node.value is None:
        return 0
    total = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        eff = STRATEGY_ECONOMY.get(canon)
        amount = eff.xp_per_plane if eff is not None else 0
        if amount <= 0:
            continue
        settle_xp_observe(gs, amount, sig=obs_sig(group_id='sim:xp'),
                          evidence=sim_evidence(
                              f'xp:strategy_plane_refire:{canon}'))
        total += amount
    return total


def apply_strategy_plane_refire_gold(gs: GameState,
                                     picked: Sequence[str]) -> int:
    """策略选卡落地拍位面段补发金入账(辖域 = 注册表 gold_per_plane>0 全体,与 XP 支同判同形):「现在及每个位面开始时」族中途拿卡时,当前已开始的位面其位面段全额补发。
    位面段金挂 sim 位面首节点窗、只发登记后到达的 (plane,1) 窗,live 金由观察覆盖兜底;gs.node 在场才补(已消费位面开始边界),None = 保守零写留待观察覆盖(禁猜)。
    数额逐卡直读 STRATEGY_ECONOMY,禁 aggregate_economy(聚合字段集不含 gold_per_plane,误走 = 静默零发放);返回本批入账卡数。"""
    if gs.node.value is None:
        return 0
    applied = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        eff = STRATEGY_ECONOMY.get(canon)
        amount = eff.gold_per_plane if eff is not None else 0
        if amount <= 0:
            continue
        gold_now = gs.gold.value
        if gold_now is None:
            continue
        gs.observe(gs.gold, int(gold_now) + amount,
                   evidence=sim_evidence(f'strategy:plane_gold_refire:{canon}'),
                   sig=obs_sig(group_id='sim:strategy'))
        applied += 1
    return applied


def apply_strategy_plane_refire_item(gs: GameState,
                                     picked: Sequence[str]) -> int:
    """策略选卡落地拍位面段补发占席道具入席(辖域 = 注册表 STRATEGY_PLANE_START_GRANTS 全体,与 XP/金支同判同形):「每个位面开始时」族中途拿卡补发,当前位面全额。
    位面段发放挂 sim 位面首节点窗、只发登记后到达的 (plane,1) 窗,live 道具入栏由观察覆盖;gs.node 在场才补,None = 保守零写(禁猜)。
    发放 = 逐卡直读 STRATEGY_PLANE_START_GRANTS 按 count 逐件 gain_bench_item(rand=False);返回本批入席件数。
    """
    if gs.node.value is None:
        return 0
    placed = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        grant = STRATEGY_PLANE_START_GRANTS.get(canon)
        if grant is None:
            continue
        for _ in range(grant.count):
            ok = gain_bench_item(gs, grant.item, rand=False,
                                 sig=logic_sig(group_id='sim:strategy'),
                                 evidence=sim_evidence(
                                     f'bench:strategy_plane_refire:{canon}'))
            if ok:
                placed += 1
    return placed




def apply_strategy_pick_hp(gs: GameState, picked: Sequence[str],
                           rng: random.Random) -> int:
    """策略选卡落地拍即时生命入账(辖域 = 注册表 hp_instant≠0 全体,正加负损双向;数额逐卡直读 STRATEGY_ECONOMY,禁 aggregate_economy)。
    不 clip 上下界:hp 可写 >100 与 ≤0,floor/dead 只存在于战斗结算域 apply_hp_outcome,后续败局按其现值分支判定。
    坑:rng 必须显式传流键禁缺省自掷;负 delta 同拍触发 check_strategy_hp_loss_grants,损失量取正入累计器(非减负);返回本批入账笔数。"""
    applied = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        eff = STRATEGY_ECONOMY.get(canon)
        amount = eff.hp_instant if eff is not None else 0
        if amount == 0:
            continue
        hp_now = gs.hp.value
        if hp_now is None:
            continue
        gs.observe(gs.hp, int(hp_now) + amount,
                   evidence=sim_evidence(f'hp:strategy_pick:{canon}'),
                   sig=obs_sig(group_id='sim:battle'))
        applied += 1
        if amount < 0:
            check_strategy_hp_loss_grants(gs, -amount,
                                          logic_sig=logic_sig('sim:strategy'),
                                          rng=rng)
    return applied


def apply_strategy_pick_streak(gs: GameState, picked: Sequence[str]) -> int:
    """策略选卡落地拍连胜置位入账(辖域 = 注册表 streak_set≠0 全体):带符号绝对赋值,desc「使当前连胜数变为4」明文直读,高连胜回落与连败翻转均字面,禁外加 max 现值读法。
    置位在选卡刻、下一结算屏观察覆盖前存在盲窗,观察无法承接,sim 不写则连胜系统性失真。数额逐卡直读 STRATEGY_ECONOMY。
    禁 aggregate_economy(聚合字段集不含 streak_set,误走 = 静默零发放);返回置位卡数。
    """
    applied = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        eff = STRATEGY_ECONOMY.get(canon)
        value = eff.streak_set if eff is not None else 0
        if value == 0:
            continue
        gs.observe(gs.streak, int(value),
                   evidence=sim_evidence(f'streak:strategy_pick:{canon}'),
                   sig=obs_sig(group_id='sim:streak'))
        applied += 1
    return applied


#: 出售发牌卡的判据集(派生,禁硬编码名单):按 STRATEGY_EFFECTS 过滤
#: payload.board_rewrite == BOARD_REWRITE_SELL_ALL_DEAL。
#: 素出售卡('sell_all',如大裁员/降本增效/现金为王)无发牌面不入列,否则 sim 会给它们注入假 2★。
SELL_ALL_REWRITE_STRATEGIES: frozenset[str] = frozenset(
    name for name, spec in STRATEGY_EFFECTS.items()
    if str(getattr(getattr(spec, 'payload', None), 'board_rewrite', '')
           or '') == BOARD_REWRITE_SELL_ALL_DEAL)

#: 出售发牌三档 (费用, 数量),顺序 = 卡文语序(费用降序 3→2→1),禁按费用隐式重排。
SELL_ALL_DEAL_TIERS: tuple[tuple[int, int], ...] = ((3, 1), (2, 2), (1, 2))


def apply_strategy_pick_sell_all_deal(gs: GameState, picked: Sequence[str],
                                      rng: random.Random) -> int:
    """策略选卡落地拍出售发牌效果条目(板面重写族出售支,辖域 = SELL_ALL_REWRITE_STRATEGIES 全体):逐卡逐档同 rng 放回抽,2★ 直接落席。
    「先卖后抽」由插入位置保证(获得链出售清空+退款先行,held 归零);禁实现为「发 3 只 1★ 再合成」(行为等价但证据面失真)。
    rng 必须显式传参(缺省自掷破 sim 确定性),三档共用同一实例按卡文语序推进;桶出口恒缺省 extra_experts 调用方禁自填;空桶 = 零写 + log 警告;返回发放单位数。
    """
    dealt = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        if canon not in SELL_ALL_REWRITE_STRATEGIES:
            continue
        for cost, count in SELL_ALL_DEAL_TIERS:
            bucket = grant_bucket_names(gs, cost)
            if not bucket:
                # 运行期空桶 = 注册表漂移(出售刚清场,该费用档剩余池不应为空);
                # 防御分支只留 log,不改状态容器。
                log.warning(f'[cw-sim] 出售发牌分支空桶(注册表漂移?):'
                            f'cost={cost} card={canon}')
                continue
            for _ in range(count):
                gain_character(gs, rng.choice(bucket), 2, rand=True,
                               sig=logic_sig(group_id='sim:strategy'),
                               evidence='sim:board_rewrite_deal',
                               producer='SimBackend')
                dealt += 1
    return dealt


def apply_strategy_pick_gold_next_nodes_init(
        gs: GameState, picked: Sequence[str]) -> int:
    """策略选卡落地拍分期金剩余效果条数初始化(辖域 = 注册表 gold_next_nodes_count > 0 全体):键 = 卡规范名每卡独立条目,双持姊妹卡各键并存各窗各付各额,禁聚合槽。
    递减状态必须在拿卡刻定格,无初始化写点则 gs.strategy_gold_next_nodes_left 永空 = 分期段整段静默零发;直接赋值 = 同卡重拿重置语义(防御性默认)。
    live 零写(游戏自算自显,假计数入状态容器无纠偏通道);返回初始化条数。
    """
    applied = 0
    for name in picked:
        canon = normalize_invest_name(str(name or ''))
        eff = STRATEGY_ECONOMY.get(canon)
        count = eff.gold_next_nodes_count if eff is not None else 0
        if count <= 0:
            continue
        merged = dict(gs.strategy_gold_next_nodes_left.value or {})
        merged[canon] = int(count)
        gs.write_logic(gs.strategy_gold_next_nodes_left, merged,
                       produced_by='SimBackend',
                       evidence=f'strategy:gold_next_nodes_init:{canon}',
                       sig=logic_sig('sim:strategy'))
        applied += 1
    return applied


# ============================================================ 商店发牌件


#: 轮岗建模假设档披露键(1/5 均匀系假设,实机待核;随局披露面消费)。
ROTATION_ASSUMPTION_DISCLOSURE: str = 'rotation_tier_assumed_uniform'

#: 轮岗环境已登记名(每备战阶段重掷翻倍档;kernel roll_rotation_per_stage)。
ROTATION_ENV_NAME: str = '轮岗'


def effective_deal_probs(level: int, rng: random.Random, *,
                         rotation_on: bool) -> dict[int, float]:
    """本备战期发牌概率表(基线 = ``REFRESH_PROB[level]``;轮岗环境在场
    = 每阶段重掷翻倍档)。"""
    if not rotation_on:
        return dict(REFRESH_PROB.get(level, {}))
    rolled = roll_rotation_per_stage(rng, level)
    return dict(rolled) if rolled is not None \
        else dict(REFRESH_PROB.get(level, {}))


def deal_shop(gs: GameState, rng: random.Random, *, level: int,
              probs: dict[int, float] | None = None,
              tag: str = 'shop:deal') -> None:
    """整店发牌并写状态容器商店载荷(obs 渠道;节点切换自动全刷写点;算法本体 = kernel sample_shop_deal)。
    名集空 → 槽留空(定长 5 槽三态模型的 empty 槽);专家顾问入池由状态容器 gs.unlocked_experts 派生,本层零透传。
    """
    payload = sample_shop_deal(gs, rng, level=level, probs=probs)
    gs.observe(gs.shop, payload, evidence=sim_evidence(tag),
               sig=obs_sig(group_id=f'sim:{tag}'))


# ============================================================ offer 采样件


#: 策略 offer 固定日程,条目 = (plane, round_num);位面 3 的轮 2 槽随位面 3 适用范围自然延后生效。
INVEST_OFFER_SCHEDULE: tuple[tuple[int, int], ...] = ((1, 3), (2, 2), (3, 2))

#: 联席决策环境注册表规范名(id 122;效果原文「在2-6节点进行一次额外的投资策略三选一」)。
JOINT_DECISION_ENV_NAME: str = '联席决策'

#: 联席决策的额外策略选卡槽(节点位置):派生自 kernel ENV_POOL_REWRITE 登记,
#: 勘误/改值只改 kernel 登记处,此处自动跟随。
JOINT_DECISION_EXTRA_SLOT: tuple[int, int] = (
    ENV_POOL_REWRITE[JOINT_DECISION_ENV_NAME].extra_strategy_offer_node)
assert JOINT_DECISION_EXTRA_SLOT is not None, '联席决策登记缺插入位置(数量通道事实残缺)'

OFFER_CANDIDATES: int = 3

#: 策略屏每卡免费刷新基准次数(live OCR 实证常态「刷新次数1」×3);消费 = 基准 + kernel
#: ENV_POOL_REWRITE.extra_pick_refreshes 环境增量。非银·金·彩局刷新重掷的品质按默认分布掷点
#: (卡面 desc 无刷新品质语义)。
STRATEGY_REFRESH_BASE_PER_CARD: int = 1

#: 投资环境屏整组刷新基准次数(环境刷新 = 单全局钮整组重掷一次),
#: 依据 docs/game/currency_war/data/advantage_layouts.md「环境刷新」行。
ENV_REFRESH_BASE: int = 1

#: 品质掷点分布:三档均匀是中性占位非实证,候实机数据回填;
#: 随局披露键见 QUALITY_DISTRIBUTION_DISCLOSURE。
QUALITY_DISTRIBUTION: tuple[tuple[str, float], ...] = (
    ('银', 1.0 / 3.0), ('金', 1.0 / 3.0), ('棱彩', 1.0 / 3.0),
)

#: 品质分布占位披露键(均匀占位非实证;候实机回填后移除)。
QUALITY_DISTRIBUTION_DISCLOSURE: str = 'invest_quality_distribution_uniform_pending'

#: 环境品质维度缺失披露键(PlazaPortal 无 rarity 注册,品质掷点不适用)。
ENV_QUALITY_DISCLOSURE: str = 'env_quality_not_registered'

#: 离群触发点未建模披露键:约 1-2% 的 offer 触发源未归因,不作机制建模。
OFFER_OUTLIER_DISCLOSURE: str = 'invest_offer_outlier_triggers_unmodeled'

#: 策略延时 offer 呈现留证披露键,值 = 触发卡@frame;实机对照面 = 额外选卡屏出现时点。
#: 呈现路由的 rng 流标签分域:延时 offer 走 M11/offer-extra/...,固定日程走 M11/offer/...。
STRATEGY_DELAYED_OFFER_FIRED: str = 'strategy_delayed_offer_fired'

#: 拿卡拍立即 offer 呈现留证披露键,值 = 触发卡@frame;实机对照面 = 拿卡后第二选卡屏出现时点。
#: 与窗首延时 offer 分键,流标签 = 拿卡拍 M11/offer-extra/pick/... vs 窗首 M11/offer-extra/...
# (两个插入位置分键,防同键跨插入位置统计耦合)。
STRATEGY_IMMEDIATE_OFFER_FIRED: str = 'strategy_immediate_offer_fired'

#: 策略延时 offer 顺延留证披露键,值 = 原因(scheduled_slot_occupied/window_cap)+ 悬置余量:
#: 同窗固定日程/联席槽在场、或本窗已呈现一次时,到点条目顺延下一窗,不悬空不丢失。
STRATEGY_DELAYED_OFFER_DEFERRED: str = 'strategy_delayed_offer_deferred'

#: 策略延时发放到点留证披露键,值 = 触发卡@frame:发放物;实机对照面 = 发放物入栏时点。
STRATEGY_DELAYED_GRANT_FIRED: str = 'strategy_delayed_grant_fired'


def offer_slots(plane: int, round_num: int,
                active_env: str | None) -> bool:
    """该 (plane, round_num) 是否存在策略 offer 槽:固定日程 ∨ 联席决策额外槽(挂 2-6,环境按状态容器 active_env 现值判定)。
    环境名不可辨(None/空)→ 仅按固定日程。
    """
    key = (int(plane), int(round_num))
    if key in INVEST_OFFER_SCHEDULE:
        return True
    return (key == JOINT_DECISION_EXTRA_SLOT
            and (active_env or '') == JOINT_DECISION_ENV_NAME)


def _roll_quality(rng: random.Random) -> str:
    """品质掷点(按 :data:`QUALITY_DISTRIBUTION` 加权;概率质量恒和 1)。"""
    qualities = [q for q, _ in QUALITY_DISTRIBUTION]
    weights = [w for _, w in QUALITY_DISTRIBUTION]
    return rng.choices(qualities, weights=weights, k=1)[0]


def sample_strategy_offer(rng: random.Random, excluded: set[str],
                          forced_slots: tuple[str, ...] = (),
                          ) -> tuple[str, ...]:
    """策略 offer 候选生成:先掷品质 → 该品质池均匀取 1,offer 内去重 + 排除已出选项 = 全程不重复;品质池被排除集吃光 → 回退全池(排除后),全池亦空 → 如实少发。
    forced_slots = 三槽品质覆盖向量(坐标系 = 投资界面卡槽物理排位 0..2):非空元素 = 该槽直取目标品质池,'' = 默认掷点。
    excluded = 本局已出过的全部选项名(调用方须把返回值并入);固定品质后照常抽样,可观察面 = 候选全目标品质。
    """
    banned = set(excluded)
    picks: list[str] = []
    for i in range(OFFER_CANDIDATES):
        quality = (forced_slots[i] if i < len(forced_slots)
                   and forced_slots[i] else _roll_quality(rng))
        pool = [n for n, s in INVESTMENT_STRATEGIES.items()
                if s.rarity == quality and n not in banned]
        if not pool:
            pool = [n for n in INVESTMENT_STRATEGIES if n not in banned]
        if not pool:
            break
        name = pool[rng.randrange(len(pool))]
        picks.append(name)
        banned.add(name)
    return tuple(picks)


def sample_strategy_card(rng: random.Random, excluded: set[str],
                         forced_quality: str = '') -> str:
    """单卡采样(刷新重掷分支,与 sample_strategy_offer 同分布同排除契约):forced_quality 非空 = 直取目标品质池(品质承诺跨刷新保持),'' = 默认分布掷点。
    品质池被排除集吃光 → 回退全池(排除后);全池亦空 → 返回 ''(调用方视为刷新未产出)。"""
    quality = forced_quality or _roll_quality(rng)
    pool = [n for n, s in INVESTMENT_STRATEGIES.items()
            if s.rarity == quality and n not in excluded]
    if not pool:
        pool = [n for n in INVESTMENT_STRATEGIES if n not in excluded]
    if not pool:
        return ''
    return pool[rng.randrange(len(pool))]


def sample_env_offer(rng: random.Random, excluded: set[str],
                     ) -> tuple[str, ...]:
    """环境 offer 候选生成(与策略 offer 同构;环境无品质注册 → 排除后全池均匀,品质掷点不适用)。"""
    banned = set(excluded)
    pool = sorted(n for n in INVESTMENT_ENVS if n not in banned)
    if not pool:
        return ()
    k = min(OFFER_CANDIDATES, len(pool))
    return tuple(rng.sample(pool, k))


def rewrite_slot_qualities_for_pick(active_env: str | None,
                                    pick_ordinal: int,
                                    ) -> tuple[str, ...] | None:
    """品质改写判据:当前环境命中改写条目且本次取卡在改写域 → 返回 offer 三槽品质覆盖向量(逐槽直取该品质池);否则 None(按默认分布掷点)。
    全改写型(rewrite_picks = (1,2,3))命中次返回 (q,q,q);部分改写型经 rewrite_settled 定案接入;槽位向量型(银·金·彩,slot_qualities = 卡面三槽品质按位)恒返回登记向量。
    pick_ordinal = 本局策略三选一呈现全局序 1 基,与 ENV_POOL_REWRITE.rewrite_picks 同坐标系;环境名直查不做归一(无 OCR 变异源)。
    """
    rewrite = ENV_POOL_REWRITE.get(active_env or '')
    if rewrite is None:
        return None
    if rewrite.slot_qualities:
        return tuple(rewrite.slot_qualities)
    if rewrite.rewrite_quality == '' \
            or (rewrite.rewrite_picks != (1, 2, 3)
                and not rewrite.rewrite_settled):
        return None
    return (rewrite.rewrite_quality,) * 3 \
        if pick_ordinal in rewrite.rewrite_picks else None


def _offer_extra_refreshes(active_env: str) -> int:
    """策略屏逐卡刷新次数的环境增量(单一源 = kernel
    ``ENV_POOL_REWRITE.extra_pick_refreshes`` 登记;表外环境 = 0)。"""
    rewrite = ENV_POOL_REWRITE.get(active_env or '')
    return rewrite.extra_pick_refreshes if rewrite is not None else 0


# ============================================================ 节点事件件


ENCOUNTER_TIER_COUNT: int = 4

#: sim 节点 kind → 结算环行 node_type 词表;权威版本 = live 归一函数
#: cw_screen_battle_wait._normalize_node_type,因 kernel→operations 禁止反向 import
#: 而同形内联,两边须同步改;supply 不经结算分支恒不入环。
_SIM_KIND_TO_RING_LABEL: dict[str, str] = {
    'battle': '普通战斗', 'encounter': '遭遇',
    'boss': 'boss', 'reward': '奖励',
}

ENCOUNTER_REWARD_GOLD_PLACEHOLDER: int = 20

ENCOUNTER_PARAMS_PENDING_U22: str = 'encounter_tier_params_pending_u22'

#: 晶矿面板单例基准点:取实测 1-8 清关样本(1 金晶矿+5 蓝晶矿+2 灰晶矿)。
REWARD_ORE_PANEL_ANCHOR: tuple[tuple[str, int], ...] = (
    ('金', 1), ('蓝', 5), ('灰', 2),
)
# 面板矿内容不经本模块携带:spheres 写一律经 cw_ore_channel.report_spheres_observed
# 生成附着;分布假设的披露登记在 kernel cw_ore_reward.ORE_ASSUMPTION_KEYS,
# 本模块不重复登记。

#: 位面开局声明矿呈现面披露键:呈现色档(现按 '金' 占位)与是否自动开启均未实采;
#: sim 按「呈现可点」建模,若实机为自动开启,声明条目留至位面过渡被过期清理。
ORE_PLANE_START_PENDING: str = 'ore_plane_start_pending'

BOX_CANDIDATES: int = 4

#: 箱内容池占位披露键:占位 = 8 基础件均匀,候实机数据。
BOX_POOL_PENDING_U24: str = 'box_pool_pending_u24'

#: 补给选项数(3 选 1,画面语义)。
SUPPLY_OPTION_COUNT: int = 3

#: 补给带钻槽位分布的占位披露键:槽位分布未实采,候实机数据。
SUPPLY_DIAMOND_SLOT_PENDING: str = 'supply_diamond_slot_pending_u24'

#: 扑满关不掉血的豁免披露键,依据 docs/game/currency_war/research/invest_effects.md
#: 「经济过热」条;豁免由后端结算分支承载。
PIGGY_NO_HP_LOSS: str = 'piggy_node_no_hp_loss_u01_face'

#: 扑满面板矿占位增量披露键:「掉落(超)多战利品」desc 无数值,sim 面板矿增量为占位值,
#: 非核实游戏事实,待实机采证校准;值串不携数值,量级在 kernel ENV_ORE_PANEL_BONUS。
PIGGY_ORE_PANEL_BONUS_PLACEHOLDER: str = 'piggy_ore_panel_bonus_placeholder'

#: 商店 2★ 直出概率占位披露键(人才下沉 id 121「商店中有概率出现2星角色」desc 无数值,
#: sim 翻星概率为占位值,待实机采证校准);值串不携数值,量级在 kernel
#: ENV_SHOP_TWO_STAR_DEAL_PROB(翻星分支 kernel/cw_shop_deal,sim/live 共用)。
SHOP_TWO_STAR_DEAL_PLACEHOLDER: str = 'shop_two_star_deal_prob_user_placeholder'


def encounter_options() -> tuple[EncounterOption, ...]:
    """遭遇档位集生成(固定四档,奖励包文本为占位):difficulty = kernel 档位序 1 基(1=易..4=难),slot = 档位集 1 基槽位(策略器输出同域)。
    实机敌人词缀构成不建模(随机输出面无消费)。
    """
    return tuple(
        EncounterOption(slot=i, difficulty=i,
                        rewards=[f'金+{ENCOUNTER_REWARD_GOLD_PLACEHOLDER}'
                                 f'(占位,{ENCOUNTER_PARAMS_PENDING_U22})'])
        for i in range(1, ENCOUNTER_TIER_COUNT + 1))


def encounter_options_for(strategy_names: list[str],
                          rng: random.Random | None = None,
                          ) -> tuple[EncounterOption, ...]:
    """遭遇呈现集:恒两张卡(实机画面中央左右各一张,动作 op 只收槽位 1–2);slot = 呈现集 1 基位次(三消费方同域,不重排则策略器输出原档位槽号越界,选遭遇的动作 op 在构造时报 ValueError)。
    持注册表 encounter_tier_extremes_only 任一卡 → 固定取最低档与最高档;不持卡 = 随机取两个不同档按难度升序摆左右;rng 缺省 None = 取全集前两档不随机。
    payload 读法 = get_strategy × normalize_invest_name(同 cw_sim_enemy._strategy_delta_of,禁新立读法)。
    """
    opts = encounter_options()
    if any(s is not None and s.economy is not None
           and s.economy.encounter_tier_extremes_only
           for s in (get_strategy(normalize_invest_name(raw))
                     for raw in strategy_names)):
        pair: tuple[EncounterOption, ...] = (opts[0], opts[-1])
    elif rng is not None:
        pair = tuple(sorted(rng.sample(opts, 2), key=lambda o: o.difficulty))
    else:
        pair = (opts[0], opts[1])
    return tuple(replace(o, slot=i) for i, o in enumerate(pair, 1))


def is_piggy_node(gs: GameState) -> bool:
    """当前奖励节点是否被扑满环境替换(单一源 = ``PIGGY_ENV_NAMES`` ×
    状态容器 ``active_env``;非奖励节点恒 False)。"""
    return (str(node_kind_of(gs) or '') == 'reward'
            and str(gs.active_env.value or '') in PIGGY_ENV_NAMES)


def reward_ore_points() -> tuple[tuple[str, int, int, int], ...]:
    """晶矿面板点集(单例基准点展开;晶矿序 = 色档序内先大后小)。
    [索引定义] 元素 = (色档, x, y, r)(OreSight.points 元素同形);(x, y) = sim 状态副本合成坐标,无画面语义,仅作晶矿身份键(上报按坐标求交)。
    spheres 内容不经本面板携带,一律经 cw_ore_channel.report_spheres_observed 生成附着,点击按附着值兑现。
    """
    points: list[tuple[str, int, int, int]] = []
    i = 0
    for color, count in REWARD_ORE_PANEL_ANCHOR:
        for _ in range(count):
            i += 1
            points.append((color, i * 10, 10, 10))
    return tuple(points)


def reward_ore_panel_points(
        env_name: str) -> tuple[tuple[str, int, int, int], ...]:
    """奖励面板点集 = 基准 8 矿 + 扑满环境占位增量扩尾(纯函数零簿记);增量矿查表 ENV_ORE_PANEL_BONUS(表外环境零增量),色档 = '灰'(色档无内容语义)。
    [索引定义] 元素 = (色档, x, y, r),与 reward_ore_points 同形同坐标系(x/y = sim 状态副本合成坐标,身份键无画面语义)。
    坑:增量点 x 续接基准点序((基准点数+序)*10),禁独立从 1 起号——同批 spheres 写按 (x,y) 身份求交,独立起号会撞键吞点。
    """
    points = list(reward_ore_points())
    bonus = ENV_ORE_PANEL_BONUS.get(str(env_name or ''), 0)
    for _ in range(bonus):
        points.append(('灰', (len(points) + 1) * 10, 10, 10))
    return tuple(points)


def box_options() -> tuple[str, ...]:
    """补给箱 4 选 1 装备候选(占位 = 8 基础件取前 4 定序;箱内容池与生成随机性候实机数据,现固定候选集)。"""
    return tuple(sorted(SYNTHESIS_BASES)[:BOX_CANDIDATES])


def supply_options(rng: random.Random,
                   env_name: str = '') -> tuple[SupplyOption, ...]:
    """补给 3 选项采样:逐槽独立均匀有放回(rng.choice,可重复),每列件数按
    ENV_SUPPLY_EQUIP_COUNT(默认 1,表外环境也每列 1 件)。SupplyOption.char 恒空
    (补给 = 装备选),slot = 选项 1 基物理列位;带钻槽按 equip 级均匀掷,落选项则该选项 has_diamond=True。
    """
    pool = sorted(SYNTHESIS_BASES)
    per_col = ENV_SUPPLY_EQUIP_COUNT.get(
        normalize_invest_name(env_name or ''), 1)
    names = [rng.choice(pool)
             for _ in range(SUPPLY_OPTION_COUNT * per_col)]
    diamond_slot = rng.randrange(len(names))
    return tuple(
        SupplyOption(slot=i + 1, char='',
                     equip=names[i * per_col],
                     extra_equips=tuple(
                         names[i * per_col + 1:(i + 1) * per_col]),
                     has_diamond=(diamond_slot // per_col == i))
        for i in range(SUPPLY_OPTION_COUNT))


# ============================================================ 披露键群

#: 环境结构化经济通道披露键(M02:两位面金通道已结构化,其余候效果批)。
DISCLOSURE_ENV_CHANNELS: str = 'env_economy_channels_pending_m02'

#: 披露键:首版无自发开箱,箱 = 备战席箱件的开箱动作。
DISCLOSURE_BOX_TRIGGER: str = 'box_spawn_trigger_pending_u23'

#: planner 选卡效果披露键:升费分支效果由 pick_planner 上报承载,其余选项效果候补。
DISCLOSURE_PLANNER_EFFECT: str = 'planner_pick_effect_pending_u26'

#: 整店锁披露键:动作词表无锁通道,首版恒解锁、仅披露(字段先行)。
DISCLOSURE_SHOP_LOCK: str = 'shop_lock_sim_engine_state'

DISCLOSURE_P3_UNOBSERVED: str = 'p3_unobserved'

#: 胜利终局披露键:推进超出序列表末位面(位面 3 末 boss 结算存活并走完全部节点);
#: hp 归零败局走结算死亡分支,不经此键。
DISCLOSURE_RUN_COMPLETE: str = 'run_complete'

#: lv10 满级零累计披露键:cap 分母未定,满级后经验不再累计。
DISCLOSURE_LV10_XP: str = 'level_cap_xp_denominator_none'

#: 装备三处未建模的披露键:发放空表、工具效果面、炉拖角色模式。
UNMODELED_GRANTS: str = 'unmodeled_grants'
TOOL_EFFECTS_PENDING: str = 'tool_effects_pending_m10'
FURNACE_CHAR_MODE_PENDING: str = 'furnace_char_mode_pending_m10'

#: 词缀采样占位披露键(reset/affixes 流键):池 = _CW.affix_effects 注册表键集,
#: 张数/分布占位候实机补档。
DISCLOSURE_AFFIX_SAMPLE: str = 'reset_affixes_sample_placeholder'

#: 羁绊档位触发语义披露键:「电平 + 每档一次性」为建模选择非实采,
#: 卡面「激活…时」边沿细节未定案;语义权威 = kernel check_env_bond_tier_grants docstring。
#: 纯声明,不进任何判定分支。
DISCLOSURE_BOND_TIER_SEMANTICS: str = 'env_bond_tier_semantics_level'

#: 策略 boss 金通道披露键(特战资金系;纯声明,不进判定分支):sim 侧效果条目为
#: 「调用方聚合单列」过渡形态(strategy_boss_gold_of + 节点窗收尾独立观察笔);
#: 与轮首收入常量(BASE_INCOME 等)的叠加交互未实证,首次实机持卡局金轨迹对照时核。
DISCLOSURE_STRATEGY_BOSS_GOLD: str = 'strategy_boss_gold_sim_channel'

#: 策略选卡即时效果条目披露键(纯声明,不进判定分支):xp_instant(注册表字段>0 全体)与
#: hp_instant(字段≠0 全体,负值直加不 clip)已建,真即时金 instant_gold 未建——
#: 防止「通道存在 = 全族已覆盖」误读;数额单卡直读注册表现值,无卡别硬编码。
DISCLOSURE_STRATEGY_PICK_INSTANT: str = 'strategy_pick_instant_legs'

#: 免战跳过辖域假设披露键(免战牌;纯声明):跳过仅普通战斗系卡词类型读法假设,
#: 实机在遭遇/首领/奖励帧也替换跳过按钮即失配,可由 live battle_skip 声明落空
#: (ValueError 守卫)或漂移告警观测到;发射点 = 跳过消费拍。
CW_SKIP_SCOPE_BATTLE_ONLY_ASSUMPTION: str = 'cw_skip_scope_battle_only_assumption'

#: 免战跳过结算语义暂定披露键(纯声明):假设 hp/streak/收入不动、被跳节点经验照常入账、
#: 直进下一节点窗;证伪即改 SimBackend._skip_battle 对应支。发射点 = 跳过消费拍。
CW_SKIP_SETTLEMENT_SEMANTICS_PENDING: str = 'cw_skip_settlement_semantics_pending'

#: 策略尾款金·基准点辖域假设披露键(尾款交付;纯声明):「最后一个补给阶段」按全局一次建模,
#: 基准 = 展平全序列最末 supply 位(单一源 cw_node_schedule.final_supply_pos,依据卡文
#: 「最后一个」全局限定词);实机持卡局在非基准 supply 窗金 +30 即证伪为每位面各一次。
DISCLOSURE_FINAL_SUPPLY_GOLD_SCOPE: str = 'final_supply_gold_scope_assumption'

#: 策略尾款金·时点假设披露键(纯声明):「进入…后」按节点进窗拍建模;
#: 拿卡当节点不发放——选卡确认恒晚于窗口前段聚合读,错过基准点即无,合「尾款」语义。
DISCLOSURE_FINAL_SUPPLY_GOLD_TIMING: str = 'final_supply_gold_timing_assumption'

#: 策略卡到级条件触发语义披露键(成长基金金效果条目与钻石商人装备效果条目共用;纯声明):
#: 「拿卡时已 ≥ 目标级也发放」的状态检查型语义未经实机采证;
#: 若证伪为严格跨越事件型,两检查函数同批改读升级事件标记,本键随批退役。
DISCLOSURE_STRATEGY_LEVEL_SEMANTICS: str = 'strategy_level_grant_state_semantics'

#: 策略卡到级条件 sim 休眠披露键(成长基金 + 钻石商人共用;纯声明):现役 sim 经验写源下
#: 等级上界封顶 7 级,低于 3→9 级累计门槛 194,到级两条效果条目休眠恒短路;
#: 经验源扩网使上界 ≥ 194 时休眠锁先触发,本键随批复评退役。
DISCLOSURE_STRATEGY_LEVEL_DORMANT: str = 'strategy_level_grant_dormant_in_sim'

#: 全程披露常量表(恒已登记,与采样值无关的声明面)。
_BASE_DISCLOSURES: dict[str, object] = {
    SIM_BATTLE_FACE: 'random_win_p0.5_hp_loss_uniform_[23,70]',
    QUALITY_DISTRIBUTION_DISCLOSURE: 'uniform_1/3_each_placeholder',
    ENV_QUALITY_DISCLOSURE: 'env_pool_uniform_no_quality_axis',
    OFFER_OUTLIER_DISCLOSURE: 'u07_outlier_1-2pct_not_modeled',
    ENCOUNTER_PARAMS_PENDING_U22: 'count4_gold20_equip0_fixed_set',
    DIFFICULTY_BASE_PENDING_U25: 'base_curve_none_no_interpolation',
    HOLY_GRAIL_PENDING: 'activation_pending_u14',
    BOSS_DEDUP_PENDING: 'with_replacement_per_plane',
    ROTATION_ASSUMPTION_DISCLOSURE: 'tier_uniform_1of5_assumed',
    DISCLOSURE_SHOP_LOCK: 'field_first_no_action_channel_v1_unlocked',
    DISCLOSURE_LV10_XP: 'cap10_zero_accumulate_u18',
    DISCLOSURE_ENV_CHANNELS: 'structured_two_of_env_economy',
    DISCLOSURE_BOX_TRIGGER: 'no_spontaneous_box_first_phase',
    UNMODELED_GRANTS: 'u24_grant_table_empty_first_phase',
    TOOL_EFFECTS_PENDING: 'privilege_projector_token_unmodeled',
    FURNACE_CHAR_MODE_PENDING: 'furnace_drag_char_mode_unmodeled',
    NODE_XP_PENDING_U17: 'boss_xp12_composition_pending',
    PIGGY_NO_HP_LOSS: 'piggy_node_no_hp_loss_exempt',
    PIGGY_ORE_PANEL_BONUS_PLACEHOLDER: 'user_placeholder_pending_field_sampling',
    SHOP_TWO_STAR_DEAL_PLACEHOLDER: 'user_placeholder_pending_field_sampling',
    DISCLOSURE_AFFIX_SAMPLE: 'pool3_uniform_placeholder',
    DISCLOSURE_BOND_TIER_SEMANTICS: 'level_reach_once_per_tier_done_sealed',
    DISCLOSURE_STRATEGY_BOSS_GOLD: 'caller_side_aggregate_pending_t1b_carrier',
    DISCLOSURE_STRATEGY_PICK_INSTANT: 'xp_hp_instant_legs_built_pick_gold_instant_pending',
    DISCLOSURE_FINAL_SUPPLY_GOLD_SCOPE: 'final_supply_global_once_seq_pos_anchor',
    DISCLOSURE_FINAL_SUPPLY_GOLD_TIMING: 'node_window_entry_beat_pick_miss_is_gone',
    DISCLOSURE_STRATEGY_LEVEL_SEMANTICS: 'pick_already_at_level_also_grants_unverified',
    DISCLOSURE_STRATEGY_LEVEL_DORMANT: 'bound_96_lt_threshold_194_cap_level7',
    ORE_PLANE_START_PENDING: 'face_gold_color_auto_open_unverified',
    **ENV_XP_WINDOW_DISCLOSURES,
}

#: 单局驱动步上限(防流程死循环;正常局 < 2000 动作)。
MAX_STEPS: int = 5000

#: 开局词缀采样张数(占位:实机简报词缀张数分布候实机补档)。
AFFIX_SAMPLE_COUNT: int = 3

#: 模态屏族(选卡/弹窗呈现态; dismiss 事件返回底层屏)。
_MODAL_SCREENS: frozenset[str] = frozenset({
    SCREEN_INVEST_ENV, SCREEN_INVEST_STRATEGY, SCREEN_BOX, SCREEN_EXPERT,
    SCREEN_PLANNER, SCREEN_SHOP, SCREEN_PLANE_INTEL,
})

#: sim 不可呈现浮层的「在场识别标志」(画面档 → 识别标志 area 集):这些标志门控同屏
#: 分支分派,画面档匹配语义会误答真、让备战帧被浮层分支抢走;
#: sim 不建模浮层 → 标志恒不可见,状态副本里的值即呈现态查询结果。
_UNPRESENTED_OVERLAY_ANCHORS: dict[str, frozenset[str]] = {
    SCREEN_PREP: frozenset({'标识-简易装备'}),
}

#: 银狼 LV.999 规范名(策划事件合成候选的费用档读键;_CW.characters 规范名)。
_LV999_ID: str = '银狼LV.999'

#: planner 升费卡文案模板,{tier} = 升费后目标费用档(现档 + 1);机制依据
#: docs/game/currency_war/research/equipment_mechanics.md §7。「提升费用」是决策词表
#: (kernel cw_events.decide_planner)与记账分类(classify_planner_branch)的升费关键词,改动须保该字面。
_PLANNER_UPGRADE_CARD_TEXT: str = '提升费用至{tier}费,变为1星银狼LV.999'

#: planner 非升费卡文案两则(事件二选一「其他」分支代表文本),机制依据
#: docs/game/currency_war/research/equipment_mechanics.md §7。文案不含「提升费用」防与升费卡混选;
#: 两则是骇客改件,在 restricted_equipment_names 名单 → 落 equip 分支按拿到装备入账,与实机 OCR 同路径。
_PLANNER_NON_UPGRADE_CARD_TEXTS: tuple[str, str] = ('扑满病毒', '破解芯片')


@dataclass(frozen=True)
class SimRunResult:
    """sim 一局结果:纯结果面,供运行器断言;位面/轮次读状态容器节点键。"""

    final_hp: int
    plane_reached: int
    rounds: tuple[int, int]
    hp_trail: tuple[int, ...]
    unmodeled: dict[str, object]


# ============================================================ 声明驱动推进

#: advance 分派表键集(trigger 封闭集;权威表 = 详设 world-decl.md §3)。'' = 纯画面转移恒合法
#: (backend 只按 next_screen 推进);spy_shop_refresh 与 refresh_invest_* 为同屏状态副本侧分支零转移,
#: open_tome 典籍离席为后端专属过程(实机侧清席归选卡上报,时点分歧见 SimBackend._on_open_tome)。
ADVANCE_TRIGGER_KINDS: frozenset[str] = frozenset({
    '', 'node_advance', 'battle_resolve', 'battle_skip', 'open_box',
    'pick_box_card', 'pick_planner', 'pick_supply',
    'pick_invest_env', 'pick_invest_strategy', 'spy_shop_refresh',
    'pick_encounter', 'refresh_invest_env', 'refresh_invest_strategy',
    'open_tome',
})

#: 对账豁免场景键(建模内合法失配,断言延后至稳态):场景判定 = SimBackend._reconcile_exempt_reason
#: 逐字面量返回,禁第二登记面:① overlay_pending = overlay 队列命中;② offer_presented = offer 日程命中
#: (呈现投资策略屏);③ window_resume_pending = 节点窗让路恢复位未消费。

#: 对账漂移披露键(声明与状态机画面漂移的早期警报):值 = 漂移明细串列表,保留证据不停机。
DECL_SCREEN_DRIFT: str = 'decl_screen_drift'

#: 开件拍代清席(典籍)披露键族(触发 = open_tome 声明;sim 无星徽弹窗呈现面,典籍清席在开件拍代做,live 在选卡拍清)。
#: OPEN_TOME_TIMING_DIVERGENCE = 时点分歧;OPEN_TOME_SCOPE_NOTE = decl.slots 限单槽、与 live 一致;
#: OPEN_TOME_OVERFLOW_MODEL = 仅卖出腾槽归位、上阵/点开免费腾槽不归位;OPEN_TOME_CLEAR_SKIPPED = 清席步未落(值 = 原因串)。
OPEN_TOME_TIMING_DIVERGENCE: str = 'open_tome_timing_divergence_sim_open_live_pick'
OPEN_TOME_SCOPE_NOTE: str = 'open_tome_scope_single_slot_no_divergence'
OPEN_TOME_OVERFLOW_MODEL: str = 'open_tome_overflow_no_return_on_open_as_built'
OPEN_TOME_CLEAR_SKIPPED: str = 'open_tome_clear_skipped'


@dataclass
class SimBackend:
    """sim 游戏后端:一实例一局;构造即 reset——开局采样词缀/boss 名单写状态容器,
    再按 简报屏 → (env_present)投资环境屏 → wait_one_one → P1r1 对应屏 推进。
    状态副本推进只由流程驱动(动作 op → 上报函数族),本后端零私有动作语义。
    """

    #: 局级输入(确定性基准;词缀入 seed 后此字段语义 = override 见下)。
    seed: int
    cfg: RunConfig
    #: 状态容器(组合,唯一一份)。
    gs: GameState = field(init=False)
    # —— 画面状态机(私有;状态 = 档名 + 子态) ——
    _screen: str = field(init=False, default='')
    _sub: str = field(init=False, default='')
    #: 上次广播画面值:语义 = 上次广播值,非上次状态机赋值(SETTLE/LOBBY 豁免点不经过本字段)。
    _announced_screen: str = field(init=False, default='')
    #: 模态返回目标(呈现模态时的底层屏;None = 无挂起返回)。
    _return_screen: str | None = field(init=False, default=None)
    _return_sub: str = field(init=False, default='')
    #: 节点窗口让路恢复位('' = 无挂起):overlay/offer 呈现压住节点屏时的续跑点。
    #: 'offer' = 让路结束复走 offer 检查;'node' = offer 屏返回后直出节点屏。
    _window_resume: str = field(init=False, default='')
    # —— 采样簿记(实机不可观察,后端私有) ——
    excluded_invest: set[str] = field(default_factory=set)
    excluded_env: set[str] = field(default_factory=set)
    #: 策略三选一呈现全局序(1 基,与 ENV_POOL_REWRITE.rewrite_picks 同基;品质改写判据坐标系)。
    #: 在 offer 实际呈现时 +1,呈现一次计一次:开局环境 offer 不经呈现函数不计数,overlay 复走未呈现也不计。
    _invest_pick_ordinal: int = field(init=False, default=0)
    #: offer 刷新授权簿记:_offer_refreshable = 当前 offer 能否刷新(固定日程槽 True / 联席额外槽 False,
    #: 联席 desc 未写明刷新语义,保守不呈现);_offer_forced_slots = 本窗口品质改写槽位(空元组 = 无改写,刷新重掷沿用同向量)。
    #: _offer_refresh_seq = 本窗口刷新流水号(rng 流键分量,呈现时点归零);观察真值走状态容器,本组只承载呈现授权。
    _offer_refreshable: bool = field(init=False, default=False)
    _offer_forced_slots: tuple[str, ...] = field(init=False, default=())
    _offer_refresh_seq: int = field(init=False, default=0)
    #: 获得时点随机策略发放已掷源名集合(远见效果条目②的一次性门):记集合不记布尔 = 多张 grant 卡各自
    #: exactly-once,且拾取落地与直发两个插入位置共用此门。私有暂态,不入状态容器/快照恢复。
    _strategy_grant_fired: set[str] = field(init=False, default_factory=set)
    #: 商店牌面节点级记录:值 = 商店在屏期间 gs.shop 的最后非空观测(发牌/刷新/买卡写点经 _sync_shop_record 懒同步)。
    #: 开店呈现从本记录写回(_open_shop,对偶实机「每次进店读屏」);关店清 gs.shop 不清本记录。
    #: 节点窗起新发牌自然覆盖;整店锁跳过发牌 = 牌面跨节点保留。
    _shop_record: ShopPayload | None = field(init=False, default=None)
    #: 装备库存占位坐标的递增序号(_sync_owned_equip_xy_placeholders 追加占位去重用):局内只增不减,
    #: 序号恒新保证占位坐标恒唯一。不入快照恢复,恢复安全靠占位表本体在状态容器快照内。
    _equip_xy_placeholder_seq: int = field(init=False, default=0)
    #: 武装箱待授予候选下标(装备卡点击源记录;pick_box_card 落地消费)。
    _box_pick_pending: int | None = field(init=False, default=None)
    #: 即时经验效果条目的呈现一次性标志位:offer 呈现置 True,落地拍消费置 None;防重放重复发放。不入快照恢复。
    _strategy_pick_xp_latch: bool | None = field(init=False, default=None)
    #: 连胜置位效果条目的呈现一次性标志位:与 xp 标志位同点置位同拍消费,独立不共享。防重放:
    #: 无标志位时重放会把已转移真值回写成置位值。不入快照恢复。
    _strategy_pick_streak_latch: bool | None = field(init=False, default=None)
    #: 出售发牌效果条目的呈现一次性标志位(板面重写族出售支),独立不共享。防重放:
    #: 发放非幂等,无标志位的重放会把 5 只 2★ 二次发放。不入快照恢复。
    _strategy_pick_sell_deal_latch: bool | None = field(init=False,
                                                        default=None)
    #: 即时生命效果条目的呈现一次性标志位(hp 通道),独立不共享。防重放:
    #: 直加非幂等,无标志位的重放会把 +N hp 二次发放。不入快照恢复。
    _strategy_pick_hp_latch: bool | None = field(init=False, default=None)
    #: 分期金初始化效果条目的呈现一次性标志位(gold-next-nodes 通道),独立不共享。防重放:
    #: 无标志位的重放会把已递减的剩余期数重置回初值,分期多发。不入快照恢复。
    _strategy_pick_gold_next_nodes_latch: bool | None = field(
        init=False, default=None)
    #: 位面段补发经验效果条目的呈现一次性标志位(xp_per_plane 通道),独立不共享。防重放:
    #: 直加非幂等,无标志位的重放会把 +4 XP 二次发放。不入快照恢复。
    _strategy_pick_plane_refire_latch: bool | None = field(init=False,
                                                           default=None)
    #: 超发货币负债效果条目的呈现一次性标志位,独立不共享。防重放:负债清零本身幂等,
    #: 但窗内重放会再记一笔金清零;有标志位则重放零动作零噪声。不入快照恢复。
    _strategy_pick_hyperemit_drain_latch: bool | None = field(
        init=False, default=None)
    #: 大扩招扣金负效果条目的呈现一次性标志位,独立不共享。防重放:
    #: 扣金非幂等,窗内重放会多扣一笔金。不入快照恢复。
    _strategy_pick_recruit_drain_latch: bool | None = field(
        init=False, default=None)
    #: 宝钻状态副本联动效果条目的呈现一次性标志位,独立不共享。防重放:
    #: 回调三写非幂等(diamond_count/back_layout +1),重放会伪 +1。不入快照恢复。
    _strategy_pick_diamond_latch: bool | None = field(init=False, default=None)
    #: 已损血衍生金效果条目的呈现一次性标志位(星际和平保险 id 303001 首例),独立不共享。防重放:
    #: 衍生金非幂等,窗内重放会多加一笔金。不入快照恢复。
    _strategy_pick_hp_loss_gold_latch: bool | None = field(init=False,
                                                           default=None)
    #: 获得链交换效果条目的呈现一次性标志位(不等价交换 hp⇄gold 互换成对),独立不共享。防重放:
    #: 交换写行恰一而轨迹追加非幂等,重放会凭空多配一行。不入快照恢复。
    _strategy_pick_swap_latch: bool | None = field(init=False, default=None)
    #: 超发货币回流效果条目挂起额:remaining==1 的窗口快照跨窗承载,下一入口(第 6 次入口)开窗先付;一次性消费,None = 无挂起。
    #: 机制根因与单载体说明见 _enter_node_window 回流效果条目注释;不入快照恢复。
    _hyperemit_payoff_pending: tuple[str, int] | None = field(
        init=False, default=None)
    # —— 局结果面(消费方 = 运行器断言) ——
    hp_trail: list[int] = field(default_factory=list)
    disclosures: dict[str, object] = field(default_factory=dict)
    #: 难度账快照:每场战斗结算时点记一条(sim 记录选择后的难度)。
    #: 落账点/输入口径见 DifficultyRecord 与 _resolve_battle。
    difficulty_records: list[DifficultyRecord] = field(default_factory=list)
    done: bool = field(init=False, default=False)
    #: 已完成结算的节点键(重入幂等守卫;战斗结算每节点恰一次)。
    _settled_key: tuple[int, int] | None = field(init=False, default=None)
    #: 已进窗的节点序位(节点推进重入幂等守卫;None = 尚无)。
    _entered_pos: NodePos | None = field(init=False, default=None)
    #: 已收尾节点窗口的节点序位(None = 尚无;窗口前段幂等守卫,
    #: :meth:`_begin_node_window`)。
    _window_begun_pos: NodePos | None = field(init=False, default=None)
    #: 窗口起点持有策略快照:选卡拍「本拍新获得」限定效果的判据——消费时取现值差分后前滚并入现值,
    #: 同窗二次落地差分只含新卡(旧卡不重燃),重放差分恒空 = 零写。
    #: 私有暂态,不入状态容器/快照恢复。
    _strategies_at_window_start: tuple[str, ...] = field(init=False,
                                                         default=())
    #: 扑满节点递延收入快照(None = 非扑满窗或已落账):公式「战败时无连胜成分」需胜负,开窗时未知
    #: → 基数冻结(金/进轮连胜/收入修饰/开源节流息顶满下限 = 轮初口径);结算分支胜负后落账并清回 None。
    _strategy_reward_ore_pending: int = 0
    """窗内待呈现晶矿数(买断制块后条件发放效果条目写入,_present_node_screen
    消费;窗内幂等不置零,设计稿 r1-O2 修后写法)。"""
    _piggy_income_snap: (tuple[int, int, tuple[float, int, int | None], int]
                         | None) = field(init=False, default=None)
    #: next_screen 断言延后到稳态再核对的声明队列(豁免场景):
    #: 元素 = (延后时点已进窗节点序位, 声明),每次 advance 入口消费。
    _pending_reconcile: list[tuple[NodePos | None, WorldDecl]] = field(
        init=False, default_factory=list)
    #: 间谍抽牌流键执行序计数器:键 = (位面, 轮) 1 基,值 = 该节点位已执行次数,执行期现读先取后增。
    #: 后端私有簿记,不入状态容器/快照恢复。
    _spy_stream_seq: dict[tuple[int, int], int] = field(
        init=False, default_factory=dict)
    #: 位面详情呈现态·选中位面卡(1 基;None = 详情屏未呈现,开屏置当前节点位面):呈现态私有,不入快照恢复。
    _pd_selected_plane: int | None = field(init=False, default=None)
    #: 位面详情呈现态·boss 节点已选中(详情条「首领」标签呈现判据;切卡/关屏复位)。
    _pd_boss_selected: bool = field(init=False, default=False)
    _steps: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        if self.cfg.game_mode != '标准博弈':
            raise ValueError(
                f'对局类型 {self.cfg.game_mode!r} 不在首版辖域'
                '(sim 首版 = 标准博弈;非标准值显式拒,不猜差异)')
        self.disclosures.update(_BASE_DISCLOSURES)
        # 词缀入 seed(流键 reset/affixes):RunConfig.enemy_affixes 降级
        # override(定向测试定词缀用);常规局按注册表键集采样。
        affixes = tuple(self.cfg.enemy_affixes) \
            or self._sample_affixes(self.seed)
        cfg = replace(self.cfg, enemy_affixes=affixes)
        self.gs = GameState(schema_version=GAME_STATE_SCHEMA_VERSION)
        # 开局先种常量基线:获得链/上报函数族的拒落档门以初始值在场为前提,
        # apply_opening 随后以 obs 真值覆盖,确定性不受影响。
        seed_opening_state(self.gs)
        apply_opening(self.gs, cfg, stream_rng(self.seed, 'M01/opening_hand'))
        bosses = resolve_plane_bosses(cfg.boss_roster_override,
                                      stream_rng(self.seed, 'M20/boss'))
        self.gs.observe(self.gs.plane_bosses, list(bosses),
                        evidence=sim_evidence('boss:roster'),
                        sig=obs_sig(group_id='sim:boss'))
        self.gs.observe(self.gs.shop_locked, False,
                        evidence=sim_evidence('shop_lock:v1_unlocked'),
                        sig=obs_sig(group_id='sim:shop'))
        self.gs.observe(self.gs.diamond_count, 0,
                        evidence=sim_evidence('diamond:opening'),
                        sig=obs_sig(group_id='sim:diamond'))
        self._hp_trail_append()
        # 初始序列:先简报屏(词缀 + boss 载荷已写状态容器),env 屏在简报下一步之后呈现(见 screens/briefing.md 进入链)。
        self._announce_screen(SCREEN_BRIEFING)
        self._screen = SCREEN_BRIEFING

    # ---------------------------------------------------------- 初始序列

    def _sample_affixes(self, seed: int) -> tuple[str, ...]:
        """开局词缀采样(流键 ``reset/affixes``;池 = _CW.affix_effects
        注册表键集均匀无放回;张数/分布占位,披露键恒已登记)。"""
        rng = stream_rng(seed, 'reset/affixes')
        pool = sorted(_CW.affix_effects)
        return tuple(rng.sample(pool, min(AFFIX_SAMPLE_COUNT, len(pool))))

    # ---------------------------------------------------------- 端口五口

    def screen_identity(self) -> str:
        """当前画面 screen_info 档名(状态机唯一答口);答身份前先做呈现检查——动作上报已
        register 的 pending 条目在此压上模态(等价实机「动作落地即弹」,时点 = 宿主返回后的
        首次身份问询),呈现门/消费披露族语义见 :meth:`_present_pending_overlay`。
        """
        self._maybe_finish_wait()
        self._sync_shop_record()
        if self.gs.screen_changes.pending:
            self._present_pending_overlay()
        return self._screen

    def observe(self, screen_name: str) -> object:
        """生成器直出该屏观察产物,注册表 = sim/cw_sim_obs_gen(键 = screen_info 档名,
        同档名子态由该档名生成器按状态机子态内部分派);未注册屏 raise LookupError(防静默失真)。
        惰性导入注册表:注册表反向引用本模块档名常量,模块级互引成环。"""
        self._sync_shop_record()
        from sr_od.application.currency_war.sim.cw_sim_obs_gen import (
            observe_screen,
        )
        return observe_screen(self, screen_name)

    def visible(self, screen_name: str, area_name: str) -> bool:
        """until / 门可见性问询:画面档匹配(问询屏 == 当前呈现屏,模态屏族在场时底层屏区域不可见);
        不可呈现浮层的在场识别标志恒 False(_UNPRESENTED_OVERLAY_ANCHORS);等待变体问询时立即完成。
        坑:「按钮-跳过」在免战辖域外节点落默认 True(与实机不符),禁单独当出战按钮在场判据,须以「出战 miss」为前置再探跳过。"""
        self._maybe_finish_wait()
        self._sync_shop_record()
        if screen_name != self._screen:
            return False
        if screen_name in (SCREEN_PREP, SCREEN_SHOP) \
                and area_name in ('按钮-出战', '按钮-跳过'):
            node = self.gs.node.value
            if node is not None and node.kind in CW_SKIP_NODE_KINDS:
                # battle 节点按钮真值跟子态开关走:免战在场余量>0 → 出战 False/跳过 True;
                # 用尽移除后 → 出战 True/跳过 False。出辖域节点不走本分支,出战恒可见。
                if area_name == '按钮-跳过':
                    return self._skip_card_active()
                return not self._skip_card_active()   # 按钮-出战
        return area_name not in _UNPRESENTED_OVERLAY_ANCHORS.get(
            screen_name, ())

    def _skip_card_active(self) -> bool:
        """免战牌跳过子态开关(免战牌 entry 在场且 remaining_uses > 0);
        问询屏与节点辖域限定由调用方承担。"""
        entry = self.gs.effects.first(STRATEGY_EFFECTS['免战牌'].id)
        return entry is not None and (entry.remaining_uses or 0) > 0

    # ------------------------------------------------------ 屏内子读点答口

    def node_sequence(self) -> list | None:
        """备战节点条读点(sim 答法,查询面零状态容器写):当前呈现屏非备战 → None
        (节点条只在备战帧可见);备战帧按状态副本合成 NodeSlot 行,序列真值 =
        node_sequence_of(位面, 场字段现值)。序列缺键 = None——合不出即不可读,禁静默造行。
        """
        if self._screen != SCREEN_PREP:
            return None
        plane, _r = self._node_pos()
        try:
            node_sequence_of(plane, self.gs.node_seq_by_plane.value)
        except PlaneSeqMissingError:
            return None
        return self._synth_node_slots(plane)

    def plane_intel_view(self) -> PlaneDetailFrameReading:
        """位面详情屏呈现面答口(sim 答法,纯查询零状态容器写):形状 = 认一遍的读数
        PlaneDetailFrameReading,画面 op 在 sim 拿到的与实机认一遍同形。
        坑:敌人难度参考值未建模恒 None;序列缺键时节点条是空表;cx/cy 为合成值,sim 消费面禁读坐标。
        """
        plane = self._pd_selected_plane or 1
        bosses = self.gs.plane_bosses.value
        boss = None
        if bosses is not None and len(bosses) >= plane:
            boss = bosses[plane - 1] or None
        boss_selected = self._pd_boss_selected
        try:
            seq = node_sequence_of(plane, self.gs.node_seq_by_plane.value)
        except PlaneSeqMissingError:
            seq = ()
        return PlaneDetailFrameReading(
            viewing_plane=plane,
            detail_plane=plane,
            nodes=[{'slot': i + 1, 'type': kind, 'cx': (i + 1) * 10, 'cy': (i + 1) * 10}
                   for i, kind in enumerate(seq)],
            node_type_label='首领节点' if boss_selected else None,
            boss_icon_name=boss if boss_selected else None,
            affixes=list(self.gs.enemy_affixes.value or []),
            # 模拟里状态容器那份就是真值(没有文字识别),原样当规范名:
            # op 侧吃的是规范名字段,不给会当「纠名失败」把词缀采空。
            affixes_canonical=list(self.gs.enemy_affixes.value or []),
            difficulty_ref=None,
        )

    def _synth_node_slots(self, plane: int) -> list:
        """位面节点条合成(备战行读点与详情条预览共用,形状与坐标约定见 :meth:`node_sequence`):
        state 按当前节点序位 past/current/upcoming(非当前位面整条 upcoming);当前槽 node_type = 真值,
        未来槽 = 序列真值,过去槽 None;cx/cy 为合成值禁读;序列缺键 = 空表,禁静默造行。"""
        try:
            seq = node_sequence_of(plane, self.gs.node_seq_by_plane.value)
        except PlaneSeqMissingError:
            return []
        cur_plane, r = self._node_pos()
        cur = r if plane == cur_plane else 0
        return [
            NodeSlot(idx=i, cx=(i + 1) * 10, cy=(i + 1) * 10,
                     state='past' if i < cur - 1
                     else ('current' if cur and i == cur - 1 else 'upcoming'),
                     node_type=(None if cur and i < cur - 1 else k),
                     icon_dist=None)
            for i, k in enumerate(seq)
        ]

    def _open_plane_intel(self) -> None:
        """位面详情开屏点击源(备战节点条点击 → 模态呈现)。选中位面初值 = 当前节点位面
        (编排首拍恒点卡 1 重定选中,初值只影响点击前瞬间);非备战帧点击静默忽略(呈现态不翻)。
        """
        if self._screen != SCREEN_PREP:
            return
        self._pd_selected_plane = self._node_pos()[0]
        self._pd_boss_selected = False
        self._present_modal(SCREEN_PLANE_INTEL)

    def _close_plane_intel(self) -> None:
        """位面详情关屏点击源(X 点击 → 模态返回备战;呈现态复位)。"""
        self._pd_selected_plane = None
        self._pd_boss_selected = False
        self._dismiss_modal()


    def click_answer(self, op, screen_name: str, area_name: str,
                     until_find_all, until_not_find_all):
        """sim 点击应答:先处理点击源(状态机转移),再出实机同形 round 结果;
        until 问询经 :meth:`visible` 取转移后真值。"""
        self._maybe_finish_wait()
        self._sync_shop_record()
        self._handle_click_source(screen_name, area_name)
        self._tick()
        return cw_sim_ports.mirror_click_answer(
            op, screen_name, area_name, until_find_all, until_not_find_all)

    # ---------------------------------------------------------- 点击源

    def _handle_click_source(self, screen_name: str, area_name: str) -> None:
        """点击源分派:不入 kernel 事件集的推进型点击。"""
        if screen_name == SCREEN_BRIEFING and area_name == '按钮-下一步':
            self._advance_briefing()
        elif screen_name == SCREEN_BOSS_BRIEFING \
                and area_name == '区域-空白点击':
            # BOSS 简报:点空白关闭模态回备战并自动弹店;boss 战由出战动作触发(battle_resolve)。
            self._dismiss_and_settle_prep()
        elif screen_name == SCREEN_PLANE_TRANSITION \
                and area_name == '区域-空白点击':
            self._begin_node_window()
        elif screen_name == SCREEN_SUPPLY and area_name == '文本-剩余次数':
            self._supply_refresh()
        elif screen_name == SCREEN_BOX and area_name.startswith('装备卡-'):
            self._record_box_click(area_name)
        elif screen_name == SCREEN_PREP and area_name == '按钮-商店':
            self._open_shop()
        elif screen_name == SCREEN_PREP and area_name == '区域-节点条':
            self._open_plane_intel()
        elif screen_name == SCREEN_PLANE_INTEL \
                and area_name.startswith('按钮-位面卡'):
            # 位面卡点击源:建档名「按钮-位面卡N」,剥前缀后余文 = 位面号(1-3);
            # 切卡复位 boss 选中态,详情条随选中位面联动。
            try:
                plane_no = int(area_name.removeprefix('按钮-位面卡'))
            except ValueError:
                return
            if self._screen == SCREEN_PLANE_INTEL and plane_no in (1, 2, 3):
                self._pd_selected_plane = plane_no
                self._pd_boss_selected = False
        elif screen_name == SCREEN_PLANE_INTEL and area_name == '区域-节点条':
            # boss 节点点击源:置位详情条「首领」标签呈现态;识别管线点 boss 后读标签验首领,先验 = 槽序最右。
            if self._screen == SCREEN_PLANE_INTEL:
                self._pd_boss_selected = True
        elif screen_name == SCREEN_PLANE_INTEL \
                and area_name == '按钮-关闭位面详情':
            self._close_plane_intel()

    def _advance_briefing(self) -> None:
        """简报下一步:env_present 且未定局 → 投资环境屏,否则 → wait_one_one 变体。"""
        if self.done:
            return
        if self.cfg.env_present and not (self.gs.active_env.value or ''):
            if self._screen != SCREEN_INVEST_ENV:
                rng = stream_rng(self.seed, 'M02/env-offer')
                opts = sample_env_offer(rng, self.excluded_env)
                self._present_modal(SCREEN_INVEST_ENV)
                # 环境整组刷新呈现:基准 1 次(单全局钮整组重掷,对应 advantage_layouts「环境刷新」行),
                # 计数经 report 观察写端落 env_refresh_left;重掷状态副本侧分支 = _refresh_invest_env。
                report_screen_invest_env_obs(self.gs, CwScreenInvestEnvObs(
                    hit=True,
                    options=[(n, (i + 1) * 10) for i, n in enumerate(opts)],
                    refresh=(ENV_REFRESH_BASE, 10, 20)))
            return
        self._enter_wait_one_one()

    def _enter_wait_one_one(self) -> None:
        """wait_one_one 变体(开局补给动画等待):sim 瞬时呈现,下次问询即完成进 P1r1。"""
        self._announce_screen(SCREEN_PREP)
        self._screen = SCREEN_PREP
        self._sub = PREP_SUB_WAIT_ONE_ONE

    def _maybe_finish_wait(self) -> None:
        """等待变体惰性完成(任何问询/点击时点动画已完成 → 进 P1r1)。"""
        if self._sub == PREP_SUB_WAIT_ONE_ONE and not self.done:
            self._sub = ''
            self._enter_node_window((1, 1))

    def _supply_refresh(self) -> None:
        """补给免费刷新(点击源):剩余闸 left>0 才刷,刷后 left−1。"""
        left = self.gs.supply_refresh_left.value
        if left is None or int(left) <= 0:
            return
        plane, r = self._node_pos()
        used = 1 - int(left)   # 旧计数闸等价推导(保持流键稳定)
        self.gs.observe(self.gs.supply_refresh_left, max(0, int(left) - 1),
                        evidence=sim_evidence('supply:refresh'),
                        sig=obs_sig(group_id='sim:supply'))
        rng = stream_rng(self.seed,
                         f'M18/opts/p{plane}/r{r}/refresh{used + 1}')
        opts = supply_options(rng, normalize_invest_name(
            str(self.gs.active_env.value or '')))
        report_screen_supply_node_obs(self.gs, CwScreenSupplyNodeObs(
            in_node=True, options=list(opts), refresh_left=None))

    def _record_box_click(self, area_name: str) -> None:
        """武装箱候选点击记录:点击的装备卡-N 建档序 = box_card_names 下标;
        授予在 pick_box_card 落地事件消费。"""
        try:
            idx = int(area_name.rsplit('-', 1)[1]) - 1
        except (IndexError, ValueError):
            return
        self._box_pick_pending = idx

    def _open_shop(self) -> None:
        """开店点击源(备战 → 开商店态)。呈现写回对偶实机「每次进店读屏」:
        离屏态(关店已清 gs.shop)以节点级牌面记录 _shop_record 补写,在屏态保持现值零写;
        每次开店以 cw_economy.world_shop_refresh_cost 现算刷价写 gs.shop_refresh_cost,不走 write_logic(观察域字段只收观察写端)。"""
        if self._screen == SCREEN_PREP:
            self._present_modal(SCREEN_SHOP)
            self.gs.observe(self.gs.shop_refresh_cost,
                            world_shop_refresh_cost(self.gs),
                            evidence=sim_evidence('shop:reopen'),
                            sig=obs_sig(group_id='sim:shop:reopen'))
            if self.gs.shop.value is None and self._shop_record is not None:
                self.gs.observe(self.gs.shop, self._shop_record,
                                evidence=sim_evidence('shop:reopen'),
                                sig=obs_sig(group_id='sim:shop:reopen'))

    def _settle_on_prep(self) -> None:
        """落到备战档并按自动弹店规则呈现:节点窗收尾或节点弹窗关闭回备战后游戏自动弹商店
        (close_shop 声明走 '' 纯转移 dismiss 不经本 helper,零重弹面);1-1 例外不弹(例外已内置)。
        _sub 不在此清理,由调用方调用前置定——弹店经 _present_modal 保存 _return_sub、关店恢复(晶矿面板等跨商店会话存续)。"""

        self._announce_screen(SCREEN_PREP)
        self._screen = SCREEN_PREP
        node = self.gs.node.value
        if node is not None and (node.plane, node.round_num) != (1, 1):
            self._open_shop()

    def _dismiss_and_settle_prep(self) -> None:
        """关闭节点弹窗模态回备战并弹店(弹窗选完类落点统一口);节点窗让路恢复位优先——
        resume 场景落 offer/节点屏,不弹店,由 resume 消费链的落点自行触发。"""
        self._dismiss_modal()
        if self._screen == SCREEN_PREP:
            self._settle_on_prep()

    def _sync_shop_record(self) -> None:
        """商店牌面记录懒同步(全部驱动入口调用):在屏 payload 非 None 即跟随记录
        (gs.shop 的一切写点均新建 payload 整体替换);离屏态(关店清 None)不动记录——
        关店清的是呈现不是记录,节点级持久事实由本记录承载。"""

        payload = self.gs.shop.value
        if payload is not None:
            self._shop_record = payload

    def _apply_spy_shop_refresh(self) -> None:
        """商业间谍升级连锁状态副本侧分支(触发 = spy_shop_refresh 声明):①按升级后等级概率表抽 5 张;
        ②偷最贵 3 张入席(席满 = 不入席,最贵序 = 费用降序→星级降序→槽位升序);③剩余 2 张写商店新牌面并入节点级记录;
        计数键 spy_deal_count / spy_steal_placed_count / spy_steal_overflow_count = 抽牌次数 / 入席张数累计 / 溢出张数累计。"""
        from sr_od.application.currency_war.kernel.cw_game_state import (
            BenchSlot,
            BenchView,
            ShopSlot,
            Unit,
        )
        new_level = int(self.gs.level.value or 3)
        plane, r = self._node_pos()
        # 流键执行序后缀:结算排空与买经验会在同窗消费同一 (位面,轮) 流键,不加序会抽到完全相同的 5 张。
        # 后端私有按节点位计数器,每次分支执行先取后增,k 从 0 起(首执行 = '#0');重放同式追加即相容,独立计数器不复用披露计数。
        seq = self._spy_stream_seq.get((plane, r), 0)
        self._spy_stream_seq[(plane, r)] = seq + 1
        rotation_on = (str(self.gs.active_env.value or '')
                       == ROTATION_ENV_NAME)
        deal_rng = stream_rng(self.seed, f'M22/spy-deal/p{plane}/r{r}#{seq}')
        probs = effective_deal_probs(
            new_level,
            stream_rng(self.seed, f'M22/spy-rotation/p{plane}/r{r}#{seq}'),
            rotation_on=rotation_on)
        drawn = sample_shop_deal(self.gs, deal_rng, level=new_level,
                                 probs=probs)
        self.disclosures['spy_deal_count'] = \
            self.disclosures.get('spy_deal_count', 0) + 1

        # ②偷最贵 3 张(确定性最贵序)→ 备战席真实入席。
        content = [s for s in drawn.cards
                   if s.kind == 'content' and s.card is not None]
        ranked = sorted(content,
                        key=lambda s: (-(int(s.card.cost or 0)),
                                       -(int(s.card.star or 1)),
                                       int(s.card.slot or 0)))
        top3 = ranked[:3]
        stolen_slots = {id(s) for s in top3}
        view = self.gs.bench.value
        placed = 0
        overflow = 0
        if view is not None:
            slots = list(view.slots)
            for s in top3:
                spot = next((i for i, b in enumerate(slots)
                             if b is None or b.kind == 'empty'), None)
                if spot is None:
                    overflow += 1   # 席满溢出:不入席 + 计数披露(实机
                    continue        # 观察点,sim 先行形态待实机证实(sim-design.md §8.2))
                slots[spot] = BenchSlot(
                    kind='unit',
                    unit=Unit(char_id=str(s.card.name or ''),
                              star=max(1, int(s.card.star or 1))))
                placed += 1
            self.gs.observe(self.gs.bench,
                            BenchView(slots=slots, capacity=view.capacity),
                            evidence=sim_evidence('shop:spy_steal'),
                            sig=obs_sig(group_id='sim:shop:spy'))
        else:
            overflow = len(top3)   # bench 未观察 = 无席可入,全溢出保守侧
        self.disclosures['spy_steal_placed_count'] = \
            self.disclosures.get('spy_steal_placed_count', 0) + placed
        if overflow:
            self.disclosures['spy_steal_overflow_count'] = \
                self.disclosures.get('spy_steal_overflow_count', 0) + overflow
        _st = getattr(self.gs, 'strategy_state', None)
        ct = getattr(_st, 'cw4_counters', None) if _st is not None else None
        if isinstance(ct, dict):
            if placed:
                ct['spy_steal_placed_frames'] = \
                    ct.get('spy_steal_placed_frames', 0) + 1
            if overflow:
                ct['spy_steal_overflow_frames'] = \
                    ct.get('spy_steal_overflow_frames', 0) + 1

        # 剩余 2 张 = 商店新牌面(被偷槽位置空,原位保留):观察直写后由 _sync_shop_record 懒同步,下次开店呈现。
        new_cards = [ShopSlot(kind='empty') if id(s) in stolen_slots else s
                     for s in drawn.cards]
        self.gs.observe(self.gs.shop,
                        ShopPayload(cards=new_cards,
                                    refresh_probs=drawn.refresh_probs),
                        evidence=sim_evidence('shop:spy_refresh'),
                        sig=obs_sig(group_id='sim:shop:spy'))
        # 信号代次戳刷新(kernel 入口 refresh_shop_randomized_pending_stamp):分支执行 = 信号所指牌面的最终写,
        # 戳刷新为牌面所属节点窗的生效序位——免战跳过路径经验入账早于序位推进,戳会滞后一节点,
        # 不刷新则该源信号下一备战帧被当过期代次清掉。信号未登记 = 零动作。
        refresh_shop_randomized_pending_stamp(self.gs)

    # ------------------------------------------------------ 声明驱动推进

    def advance(self, decl: WorldDecl) -> None:
        """按声明推进状态副本(声明化主入口):按 decl.trigger 分派,集外值 raise ValueError(接错禁静默);
        trigger='' = 纯画面转移(专家邀请函档呈现模态,其余幂等返回),open_tome 走开件拍代清席分支(_on_open_tome);
        入口先消费 _pending_reconcile,完成后 _reconcile_next_screen 等值对账画面档。
        """
        if self.done:
            return
        self._drain_pending_reconciles()
        self._sync_shop_record()
        self._tick()
        if decl.trigger not in ADVANCE_TRIGGER_KINDS:
            raise ValueError(
                f'trigger {decl.trigger!r} 不在 advance 分派表键集 '
                f'{sorted(ADVANCE_TRIGGER_KINDS)}(构造点漂移 = 接入调用 bug,'
                '禁静默)')
        if decl.trigger == 'node_advance':
            if decl.next_screen == '':
                # 局终声明消费分支:kernel 收局(sequence_next = None)声明 next_screen = '',在此做状态副本侧消费。
                self._on_node_advance_terminal()
            else:
                self._on_node_advance()
        elif decl.trigger == 'battle_resolve':
            self._resolve_battle()
        elif decl.trigger == 'battle_skip':
            if decl.next_screen == '':
                # battle_skip 的局终防御分支(后继 None/表外位面;默认辖域战斗节点非位面末,现规则集不可达):
                # 终局消费效果条目,与 node_advance 终局形态对齐。
                self._on_node_advance_terminal()
            else:
                self._skip_battle()
        elif decl.trigger == 'open_box':
            self._on_open_box()
        elif decl.trigger == 'pick_box_card':
            self._on_box_picked()
        elif decl.trigger == 'open_tome':
            # 开件拍代清席分支:sim 无星徽弹窗呈现面,典籍清席在开件拍代做(分歧披露见模块头 OPEN_TOME_* 键族)。
            self._on_open_tome(decl.slots)
        elif decl.trigger == 'pick_planner':
            self._on_overlay_picked('planner')
        elif decl.trigger == 'pick_supply':
            self._on_supply_picked()
        elif decl.trigger == 'pick_encounter':
            self._on_encounter_picked()
        elif decl.trigger == 'pick_invest_env':
            self._on_invest_picked(opening=True)
        elif decl.trigger == 'pick_invest_strategy':
            self._on_invest_picked(opening=False)
        elif decl.trigger == 'spy_shop_refresh':
            # 商业间谍升级连锁状态副本侧分支(sim-design.md §8.2):声明来源 = 上报尾喂入或 advance 尾排空段;
            # 置信号 = kernel 升级值变更回调,不经本层。
            self._apply_spy_shop_refresh()
        elif decl.trigger == 'refresh_invest_strategy':
            # 投资策略屏逐卡刷新状态副本侧分支(上报声明触发;同屏重呈现零转移)。
            self._refresh_invest_strategy(decl.slots)
        elif decl.trigger == 'refresh_invest_env':
            # 投资环境屏整组刷新状态副本侧分支(同上批;环境刷新 = 整组重掷一次)。
            self._refresh_invest_env()
        elif decl.trigger == '':
            # 纯转移分支(next_screen = '' 空声明):统一幂等返回,底层稳态由 _reconcile_next_screen 收敛。
            # 专家邀请函无特判呈现:出现事实由登记(kind = expert_invite)承载,呈现走本分支尾的 pending 检查。
            self._dismiss_modal()
        self._reconcile_next_screen(decl)
        # 步界同步装备库存占位坐标:本步全部名单写落定后再同步,下一决策帧发出面恒可得占位坐标。
        self._sync_owned_equip_xy_placeholders()
        # 升级连锁声明统一排空段:本 advance 的最终商店写,覆盖节点经验/窗口分支/选卡/首购等
        # 全部非买经验源跨级产生的 spy 声明。
        self._drain_pending_levelup_decls()
        # overlay 呈现检查仅放在纯转移分支(声明改底层屏后 open_bookcard 的弹窗呈现入口);
        # 其余分派保留原呈现时机(各自过程内/节点窗起点检查):窗起点 overlay 先于 offer。
        if decl.trigger == '':
            self._present_pending_overlay()

    def _drain_pending_levelup_decls(self) -> None:
        """升级连锁声明统一排空段(advance 尾消费点,取走即清):队列非空则逐项直调 _apply_spy_shop_refresh
        (不走 declare_world 再入,零状态机重入);单项失败上抛,后续项滞留到下一 advance 重试。
        done(局终)守卫跳过——终局升级不刷店;排空即清空,重复 advance 队列已空零双消费。
        """
        if self.done:
            return
        while True:
            decl = take_levelup_world_decl(self.gs)
            if decl is None:
                return
            self._apply_spy_shop_refresh()

    def _reconcile_exempt_reason(self) -> str:
        """当前对账豁免场景(RECONCILE_EXEMPT_KINDS):命中 = 最上层呈现屏 ≠ 底层稳态画面属建模内
        合法形态,断言延后至稳态;''= 稳态可判。"""
        if self.gs.screen_changes.pending:
            return 'overlay_pending'
        if self._screen == SCREEN_INVEST_STRATEGY:
            return 'offer_presented'
        if self._window_resume:
            return 'window_resume_pending'
        return ''

    def _drain_pending_reconciles(self) -> None:
        """消费延后对账队列(advance 入口):已入稳态 = 逐声明补验等值,失配保留证据后一并清空
        (每声明一次,不重复告警);仍在豁免场景继续延后;状态副本已推进过下一节点窗 = 断言时机已过,
        静默丢弃(预测落点屏已被后续窗口替代,保留证据只会误报)。"""
        if not self._pending_reconcile or self._reconcile_exempt_reason():
            return
        for entered_pos, decl in self._pending_reconcile:
            if self._entered_pos != entered_pos:
                continue
            if self._screen != decl.next_screen:
                self._record_decl_drift(decl, self._screen)
        self._pending_reconcile.clear()

    def _record_decl_drift(self, decl: WorldDecl, actual: str) -> None:
        """声明与状态机画面漂移保留证据(不停机,记入 disclosures 作早期警报)。"""
        self.disclosures.setdefault(DECL_SCREEN_DRIFT, []).append(
            f'{decl.trigger or "<pure>"}|{decl.next_screen or "<end>"}'
            f'|{actual}')

    def _reconcile_next_screen(self, decl: WorldDecl) -> None:
        """推进完成后 next_screen 等值对账:断言对象 = 状态机底层稳态画面(让路恢复位消费完、
        overlay 队列弹完后的落点屏),对 next_screen 非空串声明等值断言;豁免场景入延后队列稳态补验;
        不等且不在豁免集 = 漂移保留证据 DECL_SCREEN_DRIFT 不停机(done 时呈现恒大厅,只锁载体)。
        """
        if self.done:
            if self._screen != SCREEN_LOBBY:
                self._record_decl_drift(decl, self._screen)
            return
        if decl.next_screen == '':
            self._record_decl_drift(
                decl, f'done=False screen={self._screen}')
            return
        if self._screen == decl.next_screen:
            return
        if self._reconcile_exempt_reason():
            self._pending_reconcile.append((self._entered_pos, decl))
            return
        self._record_decl_drift(decl, self._screen)

    # ------------------------------------------------ 转移事件 handler 群

    def _on_node_advance(self) -> None:
        """节点推进(kernel 已做观察态门与同序位去重,本层再守序位 = 转移事件重入幂等);
        越界序位不存在——局终走 kernel 终局事件式声明,由 _on_node_advance_terminal 消费。"""
        eff = effective_node_pos(self.gs)
        if eff is None or (self._entered_pos is not None
                           and eff <= self._entered_pos):
            return
        # 节点经验在节点推进时入账(被离开节点的类型;首推进无前节点)
        prev = self.gs.node.value
        if prev is not None:
            apply_node_xp(self.gs, node_type=prev.kind)
        # 策略卡到级金效果条目(成长基金 id 101701 首例;条件判据 = kernel check_strategy_level_grants 纯决策零写):
        # 挂经验入账后 = 跨级事件拍,先于新节点窗轮首收入,达标金计入本窗息算基数;金写走 observe,标志位走 write_logic。
        # 现役经验常量下 9 级不可达(节点 70 + 选卡即时 64 = 上界 134 < 门槛 194),恒短路零写;幂等 = done 标志位 + 序位守卫。
        _grant = check_strategy_level_grants(self.gs)
        if _grant is not None:
            _name, _amount = _grant
            self.gs.observe(
                self.gs.gold, int(self.gs.gold.value or 0) + _amount,
                evidence=sim_evidence(f'strategy:level_gold:{_name}'),
                sig=obs_sig(group_id='sim:strategy'))
            self.gs.write_logic(
                self.gs.strategy_conditional_done,
                tuple(self.gs.strategy_conditional_done.value or ())
                + (_name,),
                produced_by=LEVEL_GRANT_PRODUCER,
                evidence=f'strategy:level_gold:{_name}',
                sig=logic_sig('sim:strategy'))
        # 策略卡到级装备效果条目(钻石商人):发放 + 一次性标志位均在 kernel check_strategy_level_equip_grants 内,
        # logic 渠道、组名 sim:strategy;调用点 = 经验入账后、新节点窗前(宝钻的 deploy_cap +1/后排格数自本窗生效)。
        # 返回非 None → 宝钻回调(入参只传装备名);9 级现役不可达恒短路零写,幂等 = kernel done 标志位 + 序位守卫。
        _equip_grant = check_strategy_level_equip_grants(
            self.gs, logic_sig('sim:strategy'))
        if _equip_grant is not None:
            on_diamond_acquired(self.gs, _equip_grant)
        self._entered_pos = eff
        self._enter_node_window(eff)

    def _on_node_advance_terminal(self) -> None:
        """胜利终局声明消费分支(trigger=node_advance ∧ next_screen=''):XP 入账(被离开节点类型)
        + 胜局披露 + 终局。hp 归零败局走结算死亡分支不经本分支——
        披露集含 DISCLOSURE_RUN_COMPLETE 与否即胜负判别。"""
        prev = self.gs.node.value
        if prev is not None:
            apply_node_xp(self.gs, node_type=prev.kind)
        # 策略卡到级金效果条目的局终点:挂经验入账后、局终声明前 = 末节点跨级发放先于局终。
        # 双点为经验源扩网后前瞻一致(现状态不可达,行为与单点全等);通道/组名/休眠依据同推进点注释。
        _grant = check_strategy_level_grants(self.gs)
        if _grant is not None:
            _name, _amount = _grant
            self.gs.observe(
                self.gs.gold, int(self.gs.gold.value or 0) + _amount,
                evidence=sim_evidence(f'strategy:level_gold:{_name}'),
                sig=obs_sig(group_id='sim:strategy'))
            self.gs.write_logic(
                self.gs.strategy_conditional_done,
                tuple(self.gs.strategy_conditional_done.value or ())
                + (_name,),
                produced_by=LEVEL_GRANT_PRODUCER,
                evidence=f'strategy:level_gold:{_name}',
                sig=logic_sig('sim:strategy'))
        # 策略卡到级装备效果条目的局终点:挂经验入账后、胜局披露前 = 末节点跨级也发放。
        # 双点为经验源扩网后前瞻一致(现状态不可达,与单点行为全等);回调分工与休眠依据同推进点注释。
        _equip_grant = check_strategy_level_equip_grants(
            self.gs, logic_sig('sim:strategy'))
        if _equip_grant is not None:
            on_diamond_acquired(self.gs, _equip_grant)
        self.disclosures[DISCLOSURE_RUN_COMPLETE] = 'survived_p3_boss'
        self._game_over()

    def _on_supply_picked(self) -> None:
        """补给选定落地:带钻选项给宝钻——按 chosen_supply 现值 (角色, 装备名列表) 对 DIAMOND_EQUIP_NAMES
        派生(任一件名命中即钻)写 diamond_count;名字不匹配 = 漏发,下一帧装备/钻数观察暴露失配(非静默)。
        落点 = 关闭补给模态后进下一节点窗(kernel 先行的选卡确认推进已把指针翻到新节点,
        本侧承接窗推进;被离开节点经验与轮首收入等落在下一节点窗)。"""
        chosen = self.gs.chosen_supply.value
        if chosen is not None and any(
                n in DIAMOND_EQUIP_NAMES for n in chosen[1]):
            cur = int(self.gs.diamond_count.value or 0)
            self.gs.observe(self.gs.diamond_count, cur + 1,
                            evidence=sim_evidence('supply:diamond'),
                            sig=obs_sig(group_id='sim:diamond'))
        self.disclosures.setdefault(SUPPLY_DIAMOND_SLOT_PENDING,
                                    'uniform_slot')
        self._dismiss_modal()
        self._on_node_advance()

    def _on_encounter_picked(self) -> None:
        """遭遇选定落地:关闭遭遇模态回备战并自动弹店;遭遇战由出战动作触发
        (battle_resolve 消费 chosen_encounter 现值,确认时已写状态容器)。效果面零写入。"""
        self._dismiss_and_settle_prep()

    def _fire_strategy_random_grants(self, *, plane: int, r: int) -> None:
        """获得链调用后就地判随机策略发放命中即掷(登记表 STRATEGY_RANDOM_GRANTS,现役唯一 = 远见);
        直发路径不经拾取拍,门单挂拾取拍会把效果迟滞到下一拾取拍,违「获得〔远见〕时」语义;
        门 = 源名 ∉ _strategy_grant_fired ∧ ∈ active_strategies;池 = 品质池 − excluded_invest,掷中名不回加 excluded,池空静默跳发零置门。
        """
        held = set(self.gs.active_strategies.value or [])
        for _src, _quality in STRATEGY_RANDOM_GRANTS.items():
            if _src in self._strategy_grant_fired or _src not in held:
                continue
            pool = [n for n, s in INVESTMENT_STRATEGIES.items()
                    if s.rarity == _quality
                    and n not in self.excluded_invest]
            if not pool:
                continue
            # 门先置防重放:标志位消费先于发放判定;发放异常按保守丢失处理,重放不双发。
            self._strategy_grant_fired.add(_src)
            self.disclosures.setdefault(
                STRATEGY_RANDOM_GRANT_ASSUMPTION_UNIFORM_V0, 'uniform_v0')
            rolled = pool[stream_rng(
                self.seed, f'M11/grant/p{plane}/r{r}').randrange(len(pool))]
            gain_invest_strategy(self.gs, None, rolled, rand=False,
                                 sig=logic_sig(
                                     group_id='act:sim@strategy-grant'),
                                 producer='SimBackend',
                                 rng=stream_rng(self.seed,
                                                f'M11/grant/p{plane}'
                                                f'/r{r}-gift'))
            log.info('[cw-sim] 随机策略发放分支:%s 获得 → 发放 %s(%s)',
                     _src, rolled, _quality)

    def _on_invest_picked(self, *, opening: bool) -> None:
        """投资选卡落地(效果 = kernel 获得链,经 report_action_pick_*
        已写状态容器;本层返回 + 去重集累计,排除集读状态容器 opts 现值)。"""
        opts = (self.gs.invest_env_opts.value if opening
                else self.gs.invest_strategy_opts.value) or []
        (self.excluded_env if opening else self.excluded_invest).update(opts)
        # 选卡落地拍大扩招扣金(live 同拍零写,游戏自扣):判别 = 呈现候选 ∩ 持有列表,裸读候选会误燃同框未选卡;
        # 呈现一次性标志位防重放(扣金非幂等);扣金计划 = dakuozhao_deduction_plan,只扣 4 的整数倍、余金保留(invest_effects.md);
        # 不置花费位(强制扣金非玩家操作支出);持金 <4 零写零笔,扣后金先于下窗窗开参与计息。
        if not opening and self._strategy_pick_recruit_drain_latch:
            self._strategy_pick_recruit_drain_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if '大扩招' in picked:
                deduct, cnt = dakuozhao_deduction_plan(
                    int(self.gs.gold.value or 0))
                if cnt > 0:
                    gold_now = int(self.gs.gold.value or 0)
                    self.gs.observe(self.gs.gold, gold_now - deduct,
                                    evidence=sim_evidence(
                                        'strategy:recruit_drain:大扩招'),
                                    sig=obs_sig(group_id='sim:strategy'))
                    log.info('[cw-sim] 大扩招扣金分支:持金 %s 扣 %s'
                             '(发 %s 只 4 费随机角色)',
                             gold_now, deduct, cnt)
        # 追加随机环境型(登记名 = cw_investments.ENV_REROLL_NAMES,现役唯一 = 蓝海 id113):获得链已完成「获得本环境」
        # 全部写分支,本分支再掷卷中名经 gain_invest_env 二次入链(追加非替换);池排除已登记名 = 无重复发金。
        # rng 必须显式传参(缺省会自掷 random.Random(),同 seed 不重放);必须在 _after_modal_pick(进 1-1 节点窗)前完成改写。
        env_now = str(self.gs.active_env.value or '')
        if env_now in ENV_REROLL_NAMES:
            pool = sorted(n for n in INVESTMENT_ENVS
                          if n not in ENV_REROLL_NAMES)
            rolled = pool[stream_rng(
                self.seed, 'M02/env-reroll').randrange(len(pool))]
            self.disclosures.setdefault(ENV_REROLL_ASSUMPTION_POOL,
                                        'uniform_v0')
            gain_invest_env(self.gs, None, rolled, rand=False,
                            sig=logic_sig(group_id='act:sim@env-reroll'),
                            producer='SimBackend',
                            rng=stream_rng(self.seed,
                                           'M02/env-reroll-gift'))
        # 选卡落地拍连胜置位(live 同拍零写):必须在难度旗牌更新之前——旗牌读 gs.streak 现值,先置位才随新值。
        # 带符号绝对置位语义与禁聚合依据见 apply_strategy_pick_streak。
        # 呈现一次性标志位:消费先于判定,交集空亦消费(每呈现窗至多一次落地,无效载荷重放不得再触发)。
        if not opening and self._strategy_pick_streak_latch:
            self._strategy_pick_streak_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if picked:
                apply_strategy_pick_streak(self.gs, picked)
        # 选卡落地拍宝钻联动(拿卡即发宝钻的策略卡族共用,这么大的钻石 首例):sim 自持账补全 diamond_count/deploy_cap/back_layout,
        # live 三域归观察识别器跟踪、逻辑侧禁写。发放落地门 = equips 现值非 None(拒落档下回调会伪写 +1;
        # sim 初始 equips=[] 门恒开,系形态级防御)。一次性标志位防重放(回调三写非幂等);位置在难度旗牌更新之前。
        if not opening and self._strategy_pick_diamond_latch:
            self._strategy_pick_diamond_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if (('这么大的钻石' in picked or '控制规模' in picked or '财富就是力量' in picked or '多元化团队' in picked)
                    and self.gs.equips.value is not None):
                on_diamond_acquired(self.gs, '财富宝钻')
        # 选卡落地拍随机策略发放(远见效果条目②,登记表 = cw_investments.STRATEGY_RANDOM_GRANTS):
        # 位置 = 各已落基准效果条目之后、难度旗牌更新之前——先落先占位、后落顺延,禁跨越已落基准重排;
        # granted 金(+3)与远见自身(豁免后 0)同帧经 _update_difficulty_flag 反映。另一插入位置 = 策略大师直发分支,两处共用一门。
        _grant_plane, _grant_r = self._node_pos()
        self._fire_strategy_random_grants(plane=_grant_plane, r=_grant_r)
        # 「选择后」敌方难度读数即时反映;开局环境选卡时节点未进窗(node None),写点内早退。
        self._update_difficulty_flag()
        # 选卡落地拍即时经验(live 同拍零写,经验面板画面可读;sim 无观察,不发即持卡局等级进度失真):
        # 拿卡名 = 呈现候选 ∩ 持有列表(无效载荷交集空 = 零写);
        # 呈现一次性标志位防重放:标志位消费先于发放判定。
        if not opening and self._strategy_pick_xp_latch:
            self._strategy_pick_xp_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if picked:
                apply_strategy_pick_xp(self.gs, picked)
        # 选卡落地拍位面段补发经验(「现在以及每个位面开始时」族中途拿卡:当前已开始的位面按位面段登记拍全额补发,
        # 后续位面照常;辖域 = 注册表 xp_per_plane>0 全体)。live 同拍零写,sim 不补即持卡局等级进度失真。
        # 拿卡名推导与标志位防重放 = 即时经验效果条目同款;已开始判据/写入形态见 apply_strategy_plane_refire_xp。
        if not opening and self._strategy_pick_plane_refire_latch:
            self._strategy_pick_plane_refire_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if picked:
                apply_strategy_plane_refire_xp(self.gs, picked)
        # 选卡落地拍出售发牌效果条目:sim 状态副本自持账补全。live 同拍零写(发牌由画面观察收尾),
        # sim 无观察,不发即持卡局资产面失真。先卖后抽时序由插入位置天然保证:kernel 获得链
        # (含桥出售面)已先写完,本条目落桶时 held 已归零。rng 显式流键:缺省回退自掷破 sim 确定性。
        if not opening and self._strategy_pick_sell_deal_latch:
            self._strategy_pick_sell_deal_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if picked:
                apply_strategy_pick_sell_all_deal(
                    self.gs, picked, stream_rng(self.seed,
                                                'M24/sell-all-deal'))
        # 选卡落地拍 hp⇄gold 交换的轨迹成对条目(注册表 hp_gold_swap=True 通用通道):kernel 交换写行
        # 已在选卡首链落状态容器,本条目只补 hp_trail 成对追加——每条写行都要有对应轨迹行。配对用一次性
        # 标志位非尾值检测:等值交换(交换前 hp 已 == min(gold,100))尾值看不见该写行;前置保轨迹序与写行序对齐。
        if not opening and self._strategy_pick_swap_latch:
            self._strategy_pick_swap_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            for _n in picked:
                _eff = STRATEGY_ECONOMY.get(_n)
                if _eff is not None and _eff.hp_gold_swap is True:
                    self._hp_trail_append()
        # 选卡落地拍即时生命效果条目(「健康充值」族;注册表 hp_instant≠0 通用通道,正加负损双向):
        # live 同拍零写(游戏自算,血量条观察收尾),sim 须自持账补全。不 clip/禁聚合依据见
        # apply_strategy_pick_hp。负值支写后同拍挂损血档位触发器;rng 显式流键,缺省回退自掷破 sim 确定性。
        if not opening and self._strategy_pick_hp_latch:
            self._strategy_pick_hp_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            for _ in range(apply_strategy_pick_hp(
                    self.gs, picked,
                    stream_rng(self.seed, 'M25/pick-hp-loss'))):
                self._hp_trail_append()
        # 选卡落地拍分期金剩余效果条数初始化(「接下来 count 次」族;注册表 gold_next_nodes_count>0 通用通道):
        # live 同拍零写(游戏自算自显),sim 不初始化则节点窗分期段静默零发。键 = 卡名,每卡独立条目,
        # 同卡重拿重置。
        if not opening and self._strategy_pick_gold_next_nodes_latch:
            self._strategy_pick_gold_next_nodes_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if picked:
                apply_strategy_pick_gold_next_nodes_init(self.gs, picked)
        # 选卡落地拍超发货币负债清零(状态副本真值补全):live 同拍零写(游戏自扣,金面禁直写)。
        # 条目已登记不能单独作本拍信号——条目生命跨 6 个节点入口,只按它判会误清后继窗累积收入,
        # 须再按本拍拿卡名判别;金清零写独立证据笔 strategy:hyperemit_drain:<卡名>;金已为 0 短路零写(−0 重放幂等)。
        if not opening and self._strategy_pick_hyperemit_drain_latch:
            self._strategy_pick_hyperemit_drain_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if HYPEREMIT_SPEC_NAME in picked:
                _em = self.gs.effects.first(HYPEREMIT_SPEC_ID)
                if _em is None:
                    self.disclosures.setdefault(
                        'strategy_hyperemit_bypass_no_entry',
                        'picked_without_registered_effect_entry')
                else:
                    gold_now = int(self.gs.gold.value or 0)
                    if gold_now > 0:
                        _lost = int(_em.counters.get(CounterKey.LOST,
                                                     gold_now))
                        tag = f'strategy:hyperemit_drain:{_em.spec.name}'
                        self.gs.observe(self.gs.gold, 0,
                                        evidence=sim_evidence(tag),
                                        sig=obs_sig(group_id='sim:strategy'))
                        log.info('[cw-sim] 超发货币负债分支:%s 清零 '
                                 '(快照 %s,现持 %s,增量 −%s)',
                                 _em.spec.name, _lost, gold_now, gold_now)
        # 选卡落地拍已损血衍生金(「获得等同于已损失生命值的金币」族;gold_per_hp_lost_now 通用通道):
        # live 同拍零写(游戏自算,金余额观察收尾),sim 须自持账。须先于立即效果条目呈现体:
        # 其 return 早退会吞本拍落地语义。建模假设经 STRATEGY_HP_LOSS_GOLD_BASELINE_ASSUMPTION 披露。
        if not opening and self._strategy_pick_hp_loss_gold_latch:
            self._strategy_pick_hp_loss_gold_latch = None
            picked = [n for n in (self.gs.invest_strategy_opts.value or [])
                      if n in (self.gs.active_strategies.value or [])]
            if picked:
                gold_gain = check_strategy_hp_loss_gold(
                    self.gs, opening_hp=self.hp_trail[0])
                if gold_gain > 0:
                    gold_now = int(self.gs.gold.value or 0)
                    self.gs.observe(self.gs.gold, gold_now + gold_gain,
                                    evidence=sim_evidence(
                                        'strategy:hp_loss_gold'),
                                    sig=obs_sig(group_id='sim:strategy'))
                    self.disclosures.setdefault(
                        STRATEGY_HP_LOSS_GOLD_BASELINE_ASSUMPTION,
                        'opening_minus_current_sim_model_v0')
                    log.info('[cw-sim] 已损血衍生金分支:开局 %s 现值 %s '
                             '衍生金 +%s', self.hp_trail[0],
                             int(self.gs.hp.value or 0), gold_gain)
        # 选卡拍商店改写+位面段补发双效果条目(「现在及每个位面开始时」族):触发面用窗口起点快照差分限定
        # 「本拍新获得」——扫描式遍历会在后续拿他卡时反复触发(卡面「现在」= 获得时点)。中途拿卡判当前
        # 位面已开始 → 登记拍全额补发非按比例,node 为 None = 保守零补发;同拍双触发两条都发禁静默合并。
        if not opening:
            now_held = tuple(self.gs.active_strategies.value or ())
            new_picked = [n for n in now_held
                          if n not in self._strategies_at_window_start]
            self._strategies_at_window_start = now_held
            if new_picked:
                self._apply_strategy_shop_rewrite_gain(new_picked)
                if self.gs.node.value is not None:
                    apply_strategy_plane_refire_gold(self.gs, new_picked)
                    # 位面段占席道具补发(终身学习族,当前位面全额):gs.node 在场判据,None 保守零补发;
                    # 走 gain_bench_item(rand=False),evidence 沿族形分账禁静默合并。
                    apply_strategy_plane_refire_item(self.gs, new_picked)
                    self._apply_strategy_shop_rewrite_refire(new_picked)
        # 拿卡拍立即效果条目(delay_nodes=0 承载,白银投资首例):只处理本拍刚拿卡的 delay-0 条目(remaining 恒 0),
        # 到点条目不入本辖域——顺延语义归窗首到期条目,拿卡拍不抢。弹除+呈现后 resume='node' 不进
        # _after_modal_pick:第二选卡经同一 report 通道重入落地;须在 _after_modal_pick 之前(重入选卡先于模态返回)。
        if not opening:
            queue_now = tuple(self.gs.pending_strategy_offers.value or ())
            picked_now = [n for n in (self.gs.invest_strategy_opts.value or [])
                          if n in (self.gs.active_strategies.value or [])]
            imm_idx = next((i for i, entry in enumerate(queue_now)
                            if entry[0] in picked_now
                            and int(entry[1]) == 0), None)
            if imm_idx is not None:
                imm_name = queue_now[imm_idx][0]
                imm_spec = next(leg for leg in
                                STRATEGY_DELAYED_OFFERS[imm_name]
                                if leg.delay_nodes == 0)
                imm_plane, imm_r = self._node_pos()
                self._present_extra_offer_screen(
                    imm_name, imm_spec, queue=queue_now, idx=imm_idx,
                    rng_key=f'M11/offer-extra/pick/p{imm_plane}/r{imm_r}',
                    evidence=f'present_immediate_extra_offer:{imm_name}',
                    disclosure_key=STRATEGY_IMMEDIATE_OFFER_FIRED)
                return
        self._after_modal_pick(opening=opening)

    def _on_open_box(self) -> None:
        """开箱动作落地 → 武装箱选择画面(候选 = 占位固定集,走 report_screen_box_pick_obs 写入)。"""
        if self._screen == SCREEN_BOX:
            return   # 重入幂等:候选已在场
        self._box_pick_pending = None
        self.disclosures.setdefault(BOX_POOL_PENDING_U24, 'bases4')
        cands = list(box_options())
        self._present_modal(SCREEN_BOX)
        report_screen_box_pick_obs(self.gs, CwScreenBoxPickObs(
            on_screen=True, card_names=cands,
            points=[((i + 1) * 10, 10) for i in range(len(cands))]))

    def _on_box_picked(self) -> None:
        """武装箱选定落地:选中装备走获得链入栏(含获得后果回调);候选点击缺记录 = 状态副本不可辨,披露不猜。"""
        idx = self._box_pick_pending
        self._box_pick_pending = None
        if idx is not None:
            names = self.gs.box_card_names.value or []
            if 0 <= idx < len(names):
                gain_equipment(self.gs, names[idx], rand=False,
                               sig=logic_sig(group_id='act:sim@box'),
                               evidence='sim:box_pick',
                               producer='SimBackend')
            else:
                self.disclosures.setdefault(BOX_POOL_PENDING_U24,
                                            'pick_idx_out_of_range')
        else:
            self.disclosures.setdefault(BOX_POOL_PENDING_U24,
                                        'pick_card_unrecorded')
        self._dismiss_modal()

    def _on_open_tome(self, slots: Sequence[int]) -> None:
        """开典籍动作落地:sim 无星徽弹窗呈现面、选卡拍不存在,本分支 = 典籍离席的 sim 唯一清席点。
        清席:slots 首元 = 被点开备战栏物理槽 1 基 → 下标 −1 定位;该槽存在且 kind=='tome' 才置 empty,
        不触 overflow 两字段;空/越界/None/kind 不符 = 不清 + 披露(多典籍同席合法,只清被点开一枚)。
        """
        self.disclosures.setdefault(
            OPEN_TOME_TIMING_DIVERGENCE, 'sim_clear_at_open/live_clear_at_pick')
        self.disclosures.setdefault(
            OPEN_TOME_SCOPE_NOTE, 'decl_slots_single_slot_same_as_live')
        self.disclosures.setdefault(
            OPEN_TOME_OVERFLOW_MODEL, 'sell_only_return_as_built')
        if not slots:
            self.disclosures.setdefault(OPEN_TOME_CLEAR_SKIPPED, 'slots_empty')
        else:
            idx = int(slots[0]) - 1
            view = self.gs.bench.value
            cur = (view.slots[idx]
                   if view is not None and 0 <= idx < len(view.slots) else None)
            if view is None:
                self.disclosures.setdefault(OPEN_TOME_CLEAR_SKIPPED,
                                            'bench_unobserved')
            elif not (0 <= idx < len(view.slots)) or view.slots[idx] is None:
                self.disclosures.setdefault(OPEN_TOME_CLEAR_SKIPPED,
                                            'slot_out_of_range')
            elif cur.kind == 'empty':
                pass   # 指向合法空槽 = 幂等零写
            elif cur.kind != 'tome':
                self.disclosures.setdefault(OPEN_TOME_CLEAR_SKIPPED,
                                            'slot_kind_mismatch')
            else:
                from sr_od.application.currency_war.kernel.cw_game_state import (
                    BenchSlot,
                    BenchView,
                )
                new_slots = list(view.slots)
                new_slots[idx] = BenchSlot(kind='empty')
                self.gs.observe(
                    self.gs.bench,
                    BenchView(slots=new_slots, capacity=view.capacity),
                    evidence=sim_evidence('open_tome:bench_clear'),
                    sig=obs_sig(group_id='sim:open_tome'))
        self._present_pending_overlay()

    def _on_overlay_picked(self, kind: str) -> None:
        """overlay 选定落地(模态返回 + 呈现检查):效果分支归各自上报,本层零效果;
        pending 数据源 = gs.screen_changes.pending,消费在选卡上报内 consume_screen_change,本层不重复出队。
        """
        if kind == 'planner':
            self.disclosures[DISCLOSURE_PLANNER_EFFECT] = 'picked:report_branch'
        self._dismiss_modal()
        self._present_pending_overlay()

    # ---------------------------------------------------------- 状态机

    def _announce_screen(self, value: str) -> None:
        """画面广播(内部状态机 → 状态容器画面域):SCREEN_SETTLE/SCREEN_LOBBY 不广播——结算/大厅
        事实已由对应行承载,广播只各造一个未注册空壳章;豁免按值不按赋值点(模态返回位可为结算屏)。
        不复用 kernel observe_screen_context:sim 常量值与其同值会误触实机分支;调用点 = self._screen 赋值行前一行。
        """
        if value in (SCREEN_SETTLE, SCREEN_LOBBY):
            return
        self.gs.observe(self.gs.prev_screen, self._announced_screen,
                        evidence=sim_evidence(f'screen:{value}'),
                        sig=obs_sig(group_id='sim:screen'))
        self.gs.observe(self.gs.current_screen, value,
                        evidence=sim_evidence(f'screen:{value}'),
                        sig=obs_sig(group_id='sim:screen'))
        self._announced_screen = value

    def _present_modal(self, screen_name: str) -> None:
        """模态呈现(压住底层画面;返回目标 = 当前屏,选完返回)。"""
        if self._screen == screen_name:
            return
        self._return_screen = self._screen
        self._return_sub = self._sub
        self._announce_screen(screen_name)
        self._screen = screen_name

    def _dismiss_modal(self) -> None:
        """模态返回(幂等:无挂起返回 = 原地不动;节点窗让路恢复位优先)。"""
        resume = self._window_resume
        if resume:
            self._window_resume = ''
            self._return_screen = None
            self._return_sub = ''
            if resume == 'node':
                self._present_node_screen()
            else:
                self._present_offer_or_node_screen()
            return
        ret = self._return_screen
        if ret is None:
            return
        ret_sub = self._return_sub
        self._return_screen = None
        self._return_sub = ''
        self._announce_screen(ret)  # 返回位可为结算屏,值级豁免在 helper 内
        self._screen = ret
        self._sub = ret_sub

    def _after_modal_pick(self, *, opening: bool) -> None:
        """选卡族模态返回(投资双支共用):开局环境态(节点未进窗)→
        wait_one_one;其余 = 模态返回(节点窗让路恢复位优先)。"""
        if opening and self.gs.node.value is None:
            self._return_screen = None
            self._enter_wait_one_one()
            return
        self._dismiss_modal()

    def _present_pending_overlay(self) -> None:
        """overlay 呈现检查(数据源 = 状态容器登记 gs.screen_changes.pending,呈现时机 = advance/步界检查):
        planner 呈现模态并写候选(_present_planner_options);box_card/expert_invite 已由 advance 分派呈现,
        本检查幂等守卫;aha/star_tome 无 sim 呈现面 → 消费 + 逐 kind 披露。当前已在模态屏 = 推迟,返回后再查。
        """
        pending = list(self.gs.screen_changes.pending)
        for entry in pending:
            kind = entry.kind
            if self._screen in _MODAL_SCREENS:
                return   # 模态中:全部推迟(选完返回后再查)
            if kind in ('aha', 'star_tome'):
                # 无 sim 呈现面族:aha 无独立画面档,star_tome 选项注册表缺位且画面 op 无 sim 观察分支
                # (呈现会卡死 observe 重试)→ 只消费 + 披露。
                consume_screen_change(self.gs, kind)
                # 逐 kind 披露(键含 kind,多 kind 同帧不互吞)。
                self.disclosures[f'{OVERLAY_PARAM_PENDING}:{kind}'] = (
                    'aha_auto_consumed' if kind == 'aha'
                    else f'{kind}_options_unmodeled')
                continue
            if kind == 'planner':
                self._present_modal(SCREEN_PLANNER)
                self._present_planner_options()
                return
            if kind in ('box_card', 'expert_invite'):
                # open_* advance 分派已呈现(open_box 写候选/'' 纯转移
                # 呈现 expert);此处幂等守卫——若模态未在(异常序)= 补呈现。
                self._present_modal(
                    SCREEN_BOX if kind == 'box_card' else SCREEN_EXPERT)
                return
            # 集外 kind 不可构造(kind 封闭集在 register 口炸),防御披露。
            consume_screen_change(self.gs, kind)
            self.disclosures[f'{OVERLAY_PARAM_PENDING}:{kind}'] = \
                'unpresentable_kind'

    def _present_planner_options(self) -> None:
        """planner 两卡候选写状态容器(呈现即写槽,与实机观察上报同一条写通道):现档 < 5 →
        [升费卡(目标档 = 现档 + 1), 非升费卡],档 ≥ 5 → 两卡皆非升费(费用封顶);卡位 = 画面物理位 1 基(1 左 / 2 右)。
        必须呈现时写:观察生成器 gen_planner 只回读本槽,槽无写端则恒空,画面 op 决策无候选。
        """
        tier = effective_cost(self.gs, _LV999_ID)
        if tier < 5:
            texts = (_PLANNER_UPGRADE_CARD_TEXT.format(tier=tier + 1),
                     _PLANNER_NON_UPGRADE_CARD_TEXTS[0])
        else:
            texts = _PLANNER_NON_UPGRADE_CARD_TEXTS
        report_screen_planner_obs(self.gs, CwScreenPlannerObs(
            on_screen=True,
            options=[PlannerOption(slot=i, text=t)
                     for i, t in enumerate(texts, 1)]))

    def _node_pos(self) -> tuple[int, int]:
        """当前节点 (位面,轮)(gs.node 现值;未进窗 = (1, 1) 防御面)。"""
        node = self.gs.node.value
        if node is None:
            return 1, 1
        return node.plane, node.round_num

    def _enter_node_window(self, pos: NodePos) -> None:
        """进节点(输入即键;序列平移:写 gs.node + 节点序位观察锚定;
        位面首 = 位面过渡屏,其余序列在 _begin_node_window 收尾)。"""
        seq = node_sequence_of(pos[0], self.gs.node_seq_by_plane.value)
        kind = seq[pos[1] - 1]
        self.gs.observe(self.gs.node,
                        NodeKey(plane=pos[0], round_num=pos[1], kind=kind),
                        evidence=sim_evidence(f'node:p{pos[0]}r{pos[1]}'),
                        sig=obs_sig(group_id='sim:node'))
        # 节点序位锚定(终结动作推进的观察态门以此为前提)。
        # 超发货币回流两拍跨窗挂起:拍① = 窗内现读,remaining_nodes == 1(即下一入口 = 第 6 次入口)时快照回流额挂起,
        # 拍② = 下一窗开窗先付、计入该窗利息基数;跨窗根因 = 节点递减在动作上报路径(kernel advance 尾段)先于本方法,窗内现读恒为 tick 后状态。
        if self._hyperemit_payoff_pending is not None:
            _em_name, _amount = self._hyperemit_payoff_pending
            self._hyperemit_payoff_pending = None
            tag = f'strategy:hyperemit:{_em_name}:p{pos[0]}r{pos[1]}'
            self.gs.observe(
                self.gs.gold, int(self.gs.gold.value or 0) + _amount,
                evidence=sim_evidence(tag),
                sig=obs_sig(group_id='sim:strategy'))
            log.info('[cw-sim] 超发货币回流分支:%s + %s(第 6 入口,p%sr%s)',
                     _em_name, _amount, pos[0], pos[1])
        # 拍① 后行:本窗现读条目,快照回流额挂起待下一窗支付;拍② 支付已在上方先行。
        _em = self.gs.effects.first(HYPEREMIT_SPEC_ID)
        if _em is not None and _em.remaining_nodes == 1:
            self._hyperemit_payoff_pending = (
                _em.spec.name,
                int(_em.counters.get(CounterKey.LOST, 0))
                + int(getattr(_em.spec.payload, 'gold_at_node', 0) or 0))
        observe_node_anchor(self.gs, pos,
                            trigger_screen=self._screen_for_node(kind),
                            actor='SimBackend')
        # 策略卡条件节点序列改写(「进入战斗时若拥有180枚金币,剩余非首领节点替换为奖励节点」族):
        # 触发单一源 = kernel check_strategy_node_rewrite;钉窗开非防漏(位面过渡提前 return 后,
        # 过渡屏点击照常收尾本窗,钉收尾只会迟不会漏)。gold 口径 = 轮首收入前;命中才一拍两写(改写值+一次性标志位)。
        _rw_seqs = check_strategy_node_rewrite(
            self.gs, pos=pos, gold=int(self.gs.gold.value or 0))
        if _rw_seqs is not None:
            _rw_ev = sim_evidence('node_seq:strategy')
            self.gs.write_logic(self.gs.node_seq_by_plane, _rw_seqs,
                                produced_by='SimBackend:strategy_node_rewrite',
                                evidence=_rw_ev,
                                sig=logic_sig('sim:strategy'))
            _rw_done = tuple(self.gs.strategy_conditional_done.value or ())
            _rw_latch = [n for n in (self.gs.active_strategies.value or ())
                         if n in STRATEGY_NODE_REWRITE_TRIGGERS
                         and n not in _rw_done]
            self.gs.write_logic(
                self.gs.strategy_conditional_done,
                _rw_done + tuple(_rw_latch),
                produced_by='SimBackend:strategy_node_rewrite',
                evidence=_rw_ev, sig=logic_sig('sim:strategy'))
        self._window_resume = ''
        if pos[0] > 1 and pos[1] == 1:
            # 位面过渡:全继承无重置;点空白后收尾节点窗口。
            self._announce_screen(SCREEN_PLANE_TRANSITION)
            self._screen = SCREEN_PLANE_TRANSITION
            self._sub = ''
            return
        self._begin_node_window()

    @staticmethod
    def _screen_for_node(kind: str) -> str:
        """节点类型 → 关联屏档名:仅供进窗锚定 observe_node_anchor 的 trigger_screen 消费,
        非呈现稳态屏——窗起点底层恒备战,各节点屏为其上模态,本映射不再参与呈现。"""
        return {'supply': SCREEN_SUPPLY, 'encounter': SCREEN_ENCOUNTER,
                'boss': SCREEN_BOSS_BRIEFING}.get(kind, SCREEN_PREP)

    def _begin_node_window(self) -> None:
        """节点窗口序列(收入 → 环境金 → 商店全刷 → overlay → offer → 节点屏呈现;
        位面过渡点空白与直进节点共用本收尾)。窗口前段(收入/环境金/发牌)对同一节点只执行一次——
        位面过渡点击重放会二次进入本收尾,无守卫则收入真双账;守卫键 = 节点序位 (位面, 轮)。"""
        plane, r = self._node_pos()
        pos_key: NodePos = (plane, r)
        if self._window_begun_pos == pos_key:
            return
        self._window_begun_pos = pos_key
        # 窗口起点持有策略快照(守卫同拍):选卡拍改写/补发双效果条目的差分
        # 基线(重放同窗守卫早退不重拍,差分语义跨重放稳定)。
        self._strategies_at_window_start = tuple(
            self.gs.active_strategies.value or ())
        kind = node_sequence_of(plane, self.gs.node_seq_by_plane.value)[r - 1]
        # 备战画面敌方难度读数观察:窗开即读数可见时点,上窗以来状态变动(连胜/选卡)在此反映;
        # 本窗内选卡的即时反映由 _on_invest_picked 写点承担。
        self._update_difficulty_flag()
        # 策略卡备战席条件离场金(「进入新节点时,备战席的1星【花火】/【火花】留下2/4金币并去别处找乐子」族):
        # kernel 单一源 check_strategy_bench_leave_gold(纯读零写,无「首次」限定,每窗条件成立即触发)。
        # 钉收入段最前:离场金入本节点利息基数、腾槽先于后续读数——本条目也在同窗全部 bench 谓词消费之前,移出单位会改变其输入域。
        from sr_od.application.currency_war.kernel.cw_game_state import (
            BenchSlot,
            BenchView,
        )
        leave_plan = check_strategy_bench_leave_gold(self.gs)
        if leave_plan:
            leave_card = next(
                (n for n in (self.gs.active_strategies.value or ())
                 if n in STRATEGY_BENCH_LEAVE_GOLD_GRANTS), '')
            leave_detail = ';'.join(
                f'{name}@s{slot}+{gold}'
                for slot, name, gold in leave_plan)
            leave_tag = (f'strategy:bench_leave_gold:{leave_card}'
                         f':p{plane}r{r}:{leave_detail}')
            self.gs.observe(
                self.gs.gold,
                int(self.gs.gold.value or 0)
                + sum(g for _, _, g in leave_plan),
                evidence=sim_evidence(leave_tag),
                sig=obs_sig(group_id='sim:strategy'))
            view = self.gs.bench.value
            if view is not None:
                slots = list(view.slots)
                for slot_idx, name, _gold in leave_plan:
                    if 0 <= slot_idx < len(slots):
                        s = slots[slot_idx]
                        if (s is not None and s.kind == 'unit'
                                and s.unit is not None
                                and s.unit.char_id == name):
                            slots[slot_idx] = BenchSlot(kind='empty')
                        else:
                            # 判定与写入之间槽内容漂移的防御(现网不可达:本条目在收入段最前,无前置写席条目):
                            # 留证跳写,不误清他人槽。
                            log.warning(
                                '[cw-sim] bench_leave_gold 槽内容与'
                                '判定漂移,跳写留证: p%sr%s slot=%s',
                                plane, r, slot_idx)
                self.gs.observe(
                    self.gs.bench,
                    BenchView(slots=slots, capacity=view.capacity),
                    evidence=sim_evidence(leave_tag),
                    sig=obs_sig(group_id='sim:strategy'))
        # 投资策略每节点金(定期福利族):进任意节点窗发持卡聚合值,独立观察笔(evidence/sig 与收入笔分键),
        # 禁并入收入写。钉收入段最前:卡面「每次进入新节点时」= 最早时点,窗开先落账,
        # 后续扑满快照与轮首收入的利息基数自然含本笔(与 live「利息计算基数 = 结算前金现值」同向)。
        invest_gold = strategy_invest_node_gold_of(self.gs)
        if invest_gold > 0:
            gold_before = int(self.gs.gold.value or 0)
            tag = f'strategy:invest_node_gold:p{plane}r{r}'
            self.gs.observe(self.gs.gold, gold_before + invest_gold,
                            evidence=sim_evidence(tag),
                            sig=obs_sig(group_id=f'sim:{tag}'))
        # 分期金效果条目(「接下来 count 次」族):窗开先落账、入同节点利息基数(与每节点金聚合条目同插入位置序),
        # 每卡独立 evidence 笔、按卡名直读注册值,互不聚合。全节点型计数:凡进窗即一期
        # (supply/reward/battle/boss/修饰局插入节点照算);游戏终局剩余次数自然蒸发不补发。
        apply_invest_installment_gold(self.gs, plane=plane, round_num=r)
        # 开源节流条件息顶满消费(kernel tick 捕获的窗开消费半边):floor 评估时点 = 进节点时点
        # (卡面「进入新节点时」口径);非扑满支随收入透传,扑满支入快照四元组递延——
        # 结算时重评估会读到扑满节点自身的花费(时点漂移),快照随行禁现读。
        interest_floor = consume_strategy_interest_topup(self.gs)
        # 轮首收入:败局补偿登记待办按 kernel 分支序消费——supply/reward 轮不消费,
        # 败态跨轮保留至下一战斗轮;连胜 = 状态容器带符号派生读。
        pending = self.gs.pending_loss.value
        if is_piggy_node(self.gs):
            # 扑满节点收入递延:统一公式败局形需胜负,窗口开时未知 →
            # 只冻结基数(金/进轮连胜/修饰/顶满下限 = 轮初口径),结算分支
            # 落账(_resolve_battle);支付时点 = 结算屏,与实机一致。
            self._piggy_income_snap = (
                int(self.gs.gold.value or 0),
                max(int(self.gs.streak.value or 0), 0),
                income_modifiers_of(self.gs), interest_floor)
        else:
            # 非扑满清递延快照(纯防御,现网不可达):扑满局奖励节点必走此分支;残留快照若带入
            # 非扑满节点窗,结算分支会给战斗节点叠发一份 reward 收入。防未来「未结算即推进」类流程开口。
            self._piggy_income_snap = None
            apply_round_start_income(
                self.gs, plane=plane, round_num=r, node_type=kind,
                streak=max(int(self.gs.streak.value or 0), 0),
                pending_loss=pending, interest_floor=interest_floor)
        if kind not in INCOME_BRANCH_NODE_TYPES and pending is not None:
            clear_pending_loss(self.gs,
                               sig=obs_sig(group_id='sim:loss'))
        # 位面开局环境发放分道:声明矿环境走声明入队(金在点击兑现时
        # 入账),其余环境保留直发通道(通道留置)。
        self._apply_env_plane_start(plane)
        if r == 1:
            # 位面首节点窗:策略域位面开始 XP(窗口幂等守卫承接重放不双发)。刷新支不在此——
            # 在 kernel 推进边界拍位面开始桥(先推进后开窗,XP 支略后)。
            self._apply_strategy_plane_start_xp(plane)
            # 策略域位面开始金效果条目(公司严选首例,「现在及每个位面开始时」
            # 族位面段金支):XP 支同窗邻位独立笔,注册表直读禁聚合;窗口
            # 幂等守卫承接重放不双发。
            self._apply_strategy_plane_start_gold(plane)
        # 环境定时道具到点发放(「第 N 位面开始时」类环境效果):发放落在该位面 1 号节点窗打开时点
        # (位面过渡屏被点掉时,位面过渡点空白与直进节点共用此收尾),窗口幂等守卫承接重放不双发;
        # 确定发放 rand=False,sig 组名沿 sim:env 与环境金同窗。
        discharge_due_item_grants(self.gs, plane=plane, round_num=r,
                                  rand=False, sig=logic_sig('sim:env'))
        # 环境倒计时件到点开盒(命运礼物):同一收尾点继承窗口幂等守卫
        #(窗口重放不双发);开盒 = 确定事件非采样 → rand=False,
        # sig 组名沿 sim:env 与定时道具发放同窗。
        discharge_due_item_opens(self.gs, rand=False,
                                 sig=logic_sig('sim:env'))
        # 策略位面开始发放检查(「每个位面开始时,获得1个【星徽秘典】」族):位面段发放 = 状态副本落席,
        # 同收尾点继承窗口幂等守卫重放不双发;窗谓词 r==1 + 持卡谓词合成;确定发放 rand=False 沿族。
        check_strategy_plane_start_grants(self.gs, node_pos=(plane, r),
                                          sig=logic_sig('sim:strategy'))
        # 策略延时发放到点入栏(「N个节点后获得发放物」族):同收尾点继承窗口幂等守卫重放不双发;
        # 递减点 = kernel 节点边界 tick,先于本窗开,故递减到 0 的条目在本窗发放。确定行 rand=False,
        # 随机 choice-set 行内部采样(rand=True,独立流 M26,采样不与他流共享);注册表查行失败时条目保留不弹除,披露值以 '?' 标记缺失。
        due_grants = tuple((str(e[0]), int(e[1])) for e in
                           (self.gs.pending_strategy_grants.value or ())
                           if int(e[1]) <= 0)
        if due_grants:
            grant_effects = discharge_due_strategy_grants(
                self.gs, rand=False,
                rng=stream_rng(self.seed,
                               f'M26/strategy-grant/p{plane}/r{r}'),
                sig=logic_sig('sim:strategy_grant'))
            # 披露「选中物」按到期序对位解析效果串:确定行串值 = 登记物,choice-set 行串值 = 掷点结果;
            # 注册表漂移条目无串(防御支)与 choice 行 item='' 空值均以 '?' 标记,不披露空。
            _fired = [fx[len('delayed_grant:'):].split('(placed=')[0]
                      for fx in grant_effects]
            for _idx, (_name, _rem) in enumerate(due_grants):
                _spec = STRATEGY_DELAYED_GRANTS.get(_name)
                if _idx < len(_fired):
                    _item = _fired[_idx]
                elif _spec is not None:
                    _item = _spec.item or '?'
                else:
                    _item = '?'
                self.disclosures[STRATEGY_DELAYED_GRANT_FIRED] = (
                    f'{_name}@{plane}-{r}:{_item}')
        # 首领节点条件发放(劳务派遣合同;kernel check_env_boss_grants 单一源):窗口幂等守卫承接
        # 重放不双发,done boss 键短路兜第二层;sig 与环境金/定时道具发放同组同窗。
        # kind = node_sequence_of(plane, seqs)[r-1](上窗已算),(plane, r) 直传守卫键现值零转换。
        if kind == 'boss':
            check_env_boss_grants(self.gs, node_pos=(plane, r),
                                  rng=stream_rng(self.seed,
                                                 f'M21/env-boss/p{plane}/r{r}'),
                                  sig=logic_sig('sim:env'))
        # 策略 boss 金(特战资金族):进 boss 节点窗发持卡聚合值,独立观察笔(evidence/sig 与收入笔分键)
        # 禁并入收入写。缺口来源:实机进 boss 真发聚合值,sim 自持账无观察可兜,不发即持卡局金系统性偏低。
        # 收尾段位于定时道具后、商店全刷前;零值零写,幂等复用窗口守卫。
        if kind == 'boss':
            boss_gold = strategy_boss_gold_of(self.gs)
            if boss_gold > 0:
                gold_before = int(self.gs.gold.value or 0)
                tag = f'strategy:boss_gold:p{plane}r{r}'
                self.gs.observe(self.gs.gold, gold_before + boss_gold,
                                evidence=sim_evidence(tag),
                                sig=obs_sig(group_id=f'sim:{tag}'))
        # 策略尾款金(尾款交付):进「最后一个补给阶段」节点窗发持卡聚合值。触发器 = 序列位置基准:
        # (位面,轮) == final_supply_pos(展平全序列最末 supply 位,整局一次),与 boss 条目的节点类型
        # 触发器不同形态,不套其判定。独立观察笔禁并入收入写;缺口同 boss 金(sim 自持账无观察可兜)。
        if (plane, r) == final_supply_pos(self.gs.node_seq_by_plane.value):
            supply_gold = strategy_final_supply_gold_of(self.gs)
            if supply_gold > 0:
                gold_before = int(self.gs.gold.value or 0)
                tag = f'strategy:final_supply_gold:p{plane}r{r}'
                self.gs.observe(self.gs.gold, gold_before + supply_gold,
                                evidence=sim_evidence(tag),
                                sig=obs_sig(group_id=f'sim:{tag}'))
        # 环境直发策略取卡(策略大师数量分支):当前节点 == extra_strategy_grant_node → 直接经获得链
        # 发一张随机策略,不开 offer 无选卡屏(禁置 _present_offer_or_node_screen:幂等守卫区段外,
        # resume 复走会双发);到手名并入 excluded_invest,漏并入 = 已拥有策略可再入未来 offer 池。
        _rewrite = ENV_POOL_REWRITE.get(str(self.gs.active_env.value or ''))
        _grant_node = (_rewrite.extra_strategy_grant_node
                       if _rewrite is not None else None)
        if _grant_node == (plane, r):
            _pick_rng = stream_rng(self.seed,
                                   f'M23/env-pick/p{plane}/r{r}')
            _name = sample_strategy_card(_pick_rng, self.excluded_invest)
            if _name:
                self.excluded_invest.add(_name)
                gain_invest_strategy(self.gs, None, _name, rand=False,
                                     sig=logic_sig('sim:env'),
                                     rng=_pick_rng)
                # 直发到手即判随机策略发放:直发是非拾取路径,门单挂拾取拍会迟滞到下一拾取拍,违「获得时点」语义;
                # 与拾取落地拍共用 _fire_strategy_random_grants 一门,exactly-once 由已掷源名集合保证。
                self._fire_strategy_random_grants(plane=plane, r=r)
        # 策略卡每节点角色复制发放(「每次进入新节点时,获得1星的该角色,补给后额外获得2个」族):
        # kernel 单一源 check_strategy_node_char_grants;插入位置在商店全刷前——复制单位先于本窗
        # 商店发牌落席。prev_kind 推导:r=1 跨位面取前位面序列末位(现役恒 boss,分支为防御代码);P1r1 无前节点 = None(基础1名照发)。
        _seqs = self.gs.node_seq_by_plane.value
        _cur_seq = node_sequence_of(plane, _seqs)
        if r >= 2:
            _prev_kind: str | None = _cur_seq[r - 2]
        elif plane >= 2:
            _prev_kind = node_sequence_of(plane - 1, _seqs)[-1]
        else:
            _prev_kind = None
        check_strategy_node_char_grants(self.gs, prev_kind=_prev_kind,
                                        sig=logic_sig('sim:strategy'))
        # 策略卡羁绊条件节点窗交付拍(武装在结算拍锚定,本拍交付):任意节点窗开都查武装,不按 kind 分叉;
        # kernel 单一源 discharge_strategy_bond_battle_grants(armed 非 True 短路),发放物先于本窗
        # 商店发牌落位。rng = 独立子流(装备采样禁复用主流,同 seed 其他流零扰动);live 零写观察覆盖。
        discharge_strategy_bond_battle_grants(
            self.gs, rng=stream_rng(self.seed,
                                    f'M13/{plane}/{r}/strategy-bond'),
            sig=logic_sig('sim:strategy'),
            producer=GAIN_CHAIN_PRODUCER)
        # 策略卡空仓 XP(「进入新节点时,若物品栏和备战席无装备(消耗品除外)则获得2经验」族;
        # 无「首次」限定,每窗可重复):前置的羁绊交付/直发取卡装备写入计入本窗谓词输入
        # (双持武装局星徽先入栏,空仓恒判 0);钉商店全刷前,先写 = 发牌按升级后等级(全刷直读 gs.level)。
        empty_xp = check_strategy_empty_equip_xp(self.gs)
        if empty_xp > 0:
            settle_xp_observe(self.gs, empty_xp,
                              sig=obs_sig(group_id='sim:xp'),
                              evidence=sim_evidence('xp:empty_slot'))
        # 策略卡备战席计数 XP(「节点开始时,备战席角色 ≤4 名则获得3经验」族):计数口径 = bench_units_of
        # 仅单位槽(占位件/空槽不计)。node_char 复制条目写 bench 单位且位于本条目前,其复制单位计入本窗
        # ≤4 判定;钉商店全刷前,先写 = 发牌按升级后等级(全刷直读 gs.level)。
        bench_xp = check_strategy_bench_count_xp(self.gs)
        if bench_xp > 0:
            settle_xp_observe(self.gs, bench_xp,
                              sig=obs_sig(group_id='sim:xp'),
                              evidence=sim_evidence('xp:bench_count'))
        # 装备计数经验(白昼装备族「每拥有一件…进入新节点时就获得1点经验」):无「首次」限定,每节点窗可重复。
        # 位置钉在商店全刷前:全刷直读 gs.level 取发牌概率,XP 先写让本窗发牌按升级后等级。
        # 本窗前面条目已入栏的装备(直发取卡/羁绊交付/延时发放)计入本窗件数(先入栏后计数)。
        equip_xp = check_strategy_equip_count_xp(self.gs)
        if equip_xp > 0:
            settle_xp_observe(self.gs, equip_xp,
                              sig=obs_sig(group_id='sim:xp'),
                              evidence=sim_evidence('xp:equip_count'))
        # 迷之旅人(id 253601)赠礼双条目:①激活4【巡海游侠】→ 获得2星【黄泉】(携【星间旅人星徽】),任意节点入窗评估;
        # ②「进入下一个奖励节点时」获得【波提欧】,先于本窗商店发牌落席(本窗内最早段)。
        # 一次性 = strategy_grants_done 逐条目复合键;角色具名确定发放,零 rng。
        check_strategy_gift_grants(self.gs, node_kind=kind,
                                   sig=logic_sig('sim:strategy'))
        # 被动收入(id 300601):XP = 备战席左一角色的基础费用;cost=0/无单位时判定端零发放。
        left_cost_xp = check_strategy_bench_left_cost_xp(self.gs)
        if left_cost_xp > 0:
            settle_xp_observe(self.gs, left_cost_xp,
                              sig=obs_sig(group_id='sim:xp'),
                              evidence=sim_evidence('xp:bench_left_cost'))
        # 买断制(id 300901)静态 XP:每节点固定 xp_per_node=4,经 strategy_xp_per_node_of 薄读;
        # 静态量通道禁挂动态计数——条件 XP 族走各自 check_* 纯判定。
        strategy_xp = strategy_xp_per_node_of(self.gs)
        if strategy_xp > 0:
            settle_xp_observe(self.gs, strategy_xp,
                              sig=obs_sig(group_id='sim:xp'),
                              evidence=sim_evidence('xp:strategy_per_node'))
        # 彩虹矿(id 301201):进入新的奖励节点时获得 1 个晶矿(kernel 白名单表驱动);
        # 先记窗内 transient,呈现段由 _present_node_screen 补点。
        self._strategy_reward_ore_pending = \
            check_strategy_reward_ore_grants(self.gs, node_kind=kind,
                                             sig=logic_sig('sim:strategy'))
        # 盗用身份(id 352401):进入第二位面的首领节点时获得【火花】(kernel 白名单表驱动);
        # done 复合键 '<卡名>#p2_boss' 一次性兜底,防同局重复发放。
        check_strategy_plane_boss_grants(self.gs, node_pos=(plane, r),
                                         sig=logic_sig('sim:strategy'))
        # 临时工合约(id 301901):进入下个节点时,所有未使用的【员工投影仪】消失(kernel 白名单表驱动);
        # kernel 落一次性标志位并返回移除集,本侧消费返回集执行移除写;移除集空 = 零写。
        expired = check_strategy_equip_expiry(self.gs,
                                              sig=logic_sig('sim:strategy'))
        if expired:
            kept = [e for e in (self.gs.equips.value or [])
                    if e not in expired]
            self.gs.write_logic(self.gs.equips, kept,
                                produced_by='SimBackend:equip_expiry',
                                evidence='strategy_equip_expiry:expiry',
                                sig=logic_sig('sim:strategy'))
        # 佩佩客串(id 331001)周期离场:「进入5个节点后」= 拿卡后第 5 个后继节点窗收尾触发,
        # kernel 函数一并做队列弹除 + 佩佩移除 + 其装备回物品栏 + 计数清账。
        discharge_due_kechuan_leaves(self.gs,
                                     sig=logic_sig('sim:strategy'))
        # 商店全刷(M05:节点切换自动全刷;整店锁跳过)
        if not bool(self.gs.shop_locked.value):
            rotation_on = (str(self.gs.active_env.value or '')
                           == ROTATION_ENV_NAME)
            rng = stream_rng(self.seed, f'M05/deal/p{plane}/r{r}')
            probs = effective_deal_probs(
                int(self.gs.level.value or 3),
                stream_rng(self.seed, f'M05/rotation/p{plane}/r{r}'),
                rotation_on=rotation_on)
            deal_shop(self.gs, rng, level=int(self.gs.level.value or 3),
                      probs=probs, tag=f'shop:deal:p{plane}r{r}')
        # 公司严选:每个位面开始时开启商店,在 M05 全刷之后做后置覆盖(与「替换 M05」玩家所见等价,取改动面最小形)。
        # 效果触发的商店写不走 M05 自动全刷的整店锁豁免(无锁守卫)。
        # 位面首节点窗 shop 域恰两行 = deal 行 + 本覆盖行,复盘工具按「每窗一行 deal」会误报。
        if r == 1:
            self._apply_strategy_plane_start_shop_rewrite(plane, r)
        # overlay 先于 offer(选定经 _dismiss_modal 恢复后复走 offer 检查,让路不吞 offer 槽)。
        # resume='offer' 仅在确实压上模态时置,防无模态消费掉 resume 位;
        # offer 槽屏(模态)在场时 overlay 推迟到选卡后。
        if self.gs.screen_changes.pending:
            _base = self._screen
            self._present_pending_overlay()
            if self._screen != _base:
                self._window_resume = 'offer'
                return
        self._present_offer_or_node_screen()

    def _has_due_extra_offer(self) -> bool:
        """策略延时 offer 到期条目在队列(呈现门判定位,零副作用):
        到点判定 = remaining <= 0(到了及以后都算)。"""
        queue = self.gs.pending_strategy_offers.value or ()
        return any(int(entry[1]) <= 0 for entry in queue)

    def _present_offer_or_node_screen(self) -> None:
        """offer 呈现检查序 = overlay 让路恢复后:策略延时 offer 到期 → offer 日程 → 节点屏呈现;
        窗口前段(收入/环境金/商店全刷)已在本窗起点执行,恢复不重入。优先序 = 固定日程/联席槽 > 期货队列
        (同窗冲突期货顺延并落披露键),槽空闲窗期货先于节点屏呈现;呈现本体 = _present_node_screen。"""
        plane, r = self._node_pos()
        active_env = self.gs.active_env.value
        if self._present_due_extra_offer():
            return
        if offer_slots(plane, r, active_env):
            self._invest_pick_ordinal += 1
            # 远见改写:已持远见时,本屏改为呈现 1 个随机棱彩策略(无法刷新)。
            # 触发只看 active_strategies 现值:远见自身槽呈现时还没入列不命中,后继槽到时已持卡,无需序号追踪。
            # '' 采样失败落回常规三选一路径(正常局不可达)。
            if '远见' in (self.gs.active_strategies.value or []):
                rolled = sample_strategy_card(
                    stream_rng(self.seed,
                               f'M11/offer/p{plane}/r{r}/foresight'),
                    self.excluded_invest, forced_quality='棱彩')
                if rolled:
                    if rewrite_slot_qualities_for_pick(
                            str(active_env or ''),
                            self._invest_pick_ordinal) is not None:
                        self.disclosures.setdefault(
                            FORESIGHT_ENV_REWRITE_PRIORITY,
                            'foresight_wins')
                    self.disclosures.setdefault(
                        FORESIGHT_REWRITE_SCREEN_SHAPE,
                        'single_candidate_screen_sim_v0')
                    self._window_resume = 'node'
                    self._announce_screen(SCREEN_INVEST_STRATEGY)
                    self._screen = SCREEN_INVEST_STRATEGY
                    self._sub = ''
                    # 呈现即置十一条效果条目的一次性标志位:落地拍消费依赖已置位,防重放。
                    self._strategy_pick_xp_latch = True
                    self._strategy_pick_streak_latch = True
                    self._strategy_pick_sell_deal_latch = True
                    self._strategy_pick_hp_latch = True
                    self._strategy_pick_gold_next_nodes_latch = True
                    self._strategy_pick_plane_refire_latch = True
                    self._strategy_pick_hyperemit_drain_latch = True
                    self._strategy_pick_recruit_drain_latch = True
                    self._strategy_pick_diamond_latch = True
                    self._strategy_pick_hp_loss_gold_latch = True
                    self._strategy_pick_swap_latch = True
                    # 远见改写屏逐卡刷新次数为 0(卡面「无法刷新」直读):刷新授权压 False,槽向量簿记同步清零。
                    self._offer_refreshable = False
                    self._offer_forced_slots = ()
                    self._offer_refresh_seq = 0
                    report_screen_invest_strategy_obs(
                        self.gs,
                        CwScreenInvestStrategyObs(
                            entry_ok=True,
                            options=[(rolled, 10, 10)],
                            refresh_slots=[]))
                    return
            fixed_schedule = (plane, r) in INVEST_OFFER_SCHEDULE
            forced = rewrite_slot_qualities_for_pick(str(active_env or ''),
                                                     self._invest_pick_ordinal)
            rng = stream_rng(self.seed, f'M11/offer/p{plane}/r{r}')
            opts = sample_strategy_offer(rng, self.excluded_invest,
                                         forced_slots=forced or ())
            self._window_resume = 'node'
            self._announce_screen(SCREEN_INVEST_STRATEGY)
            self._screen = SCREEN_INVEST_STRATEGY
            self._sub = ''
            # 策略 offer 呈现即置即时经验效果条目一次性标志位(落地拍消费,防重放)。
            self._strategy_pick_xp_latch = True
            # 呈现即置(独立标志位;复呈现再置位无害)。
            self._strategy_pick_streak_latch = True
            # 出售发牌效果条目一次性标志位同点置位(三条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_sell_deal_latch = True
            # 即时生命效果条目一次性标志位同点置位(四条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_hp_latch = True
            # 分期金初始化效果条目一次性标志位同点置位(五条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_gold_next_nodes_latch = True
            # 位面段补发效果条目一次性标志位同点置位(六条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_plane_refire_latch = True
            # 超发货币负债效果条目一次性标志位同点置位(七条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_hyperemit_drain_latch = True
            # 大扩招扣金负效果条目一次性标志位同点置位(八条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_recruit_drain_latch = True
            # 宝钻状态副本联动效果条目一次性标志位同点置位(九条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_diamond_latch = True
            # 已损血衍生金效果条目一次性标志位同点置位(十条效果条目独立一次性标志位同形;防重放窗同界)。
            self._strategy_pick_hp_loss_gold_latch = True
            # 呈现即置;重放会多出一行轨迹,破坏写流与轨迹同序。
            self._strategy_pick_swap_latch = True
            # 刷新授权簿记:固定日程槽逐卡计数(基准 1 + 环境 extra_pick_refreshes);
            # 联席额外槽卡面未写明刷新语义,保守不呈现;重掷沿用本窗改写向量,槽位品质跨刷新保持。
            self._offer_refreshable = fixed_schedule
            self._offer_forced_slots = tuple(forced or ())
            self._offer_refresh_seq = 0
            per_card = (STRATEGY_REFRESH_BASE_PER_CARD
                        + _offer_extra_refreshes(str(active_env or ''))
                        if fixed_schedule else 0)
            refresh_slots = ([(per_card, (i + 1) * 10, 20)
                              for i in range(len(opts))]
                             if fixed_schedule else [])
            report_screen_invest_strategy_obs(self.gs,
                                              CwScreenInvestStrategyObs(
                                                  entry_ok=True,
                                                  options=[
                                                      (n, (i + 1) * 10, 10)
                                                      for i, n in
                                                      enumerate(opts)],
                                                  refresh_slots=refresh_slots))
            return
        self._present_node_screen()

    def _present_due_extra_offer(self) -> bool:
        """策略延时 offer 窗首到期呈现(sim 专用,「N个节点后一次定品质三选一」通道窗首消费端):
        取 pending_strategy_offers 首个 remaining <= 0 条目;delay_nodes=0 立即条目不辖此处(拿卡拍已消费)。
        优先序 = 固定日程/联席槽 > 队列,槽在场让路顺延;呈现即消费不回滚;品质恒 = 登记值。返回是否呈现。"""
        plane, r = self._node_pos()
        active_env = str(self.gs.active_env.value or '')
        if not self._has_due_extra_offer():
            return False
        if offer_slots(plane, r, active_env):
            self.disclosures.setdefault(
                STRATEGY_DELAYED_OFFER_DEFERRED,
                f'scheduled_slot_occupied@'
                f'{sum(1 for e in self.gs.pending_strategy_offers.value or () if int(e[1]) <= 0)}')
            return False
        queue = tuple(self.gs.pending_strategy_offers.value or ())
        due = [(i, entry) for i, entry in enumerate(queue)
               if int(entry[1]) <= 0]
        _idx, (name, _remaining) = due[0]
        # 呈现条目取该卡登记里 delay_nodes 最大的效果条目(delay_nodes=0 立即条目由拿卡拍消费;
        # 到点条目 remaining 随 tick 递减,不可反推原节拍,故从登记表直取)。
        spec = max(STRATEGY_DELAYED_OFFERS[name],
                   key=lambda leg: leg.delay_nodes)
        if due[1:]:
            self.disclosures.setdefault(
                STRATEGY_DELAYED_OFFER_DEFERRED,
                f'window_cap@{len(due) - 1}')
        self._present_extra_offer_screen(
            name, spec, queue=queue, idx=_idx,
            rng_key=f'M11/offer-extra/p{plane}/r{r}',
            evidence=f'present_due_extra_offer:{name}',
            disclosure_key=STRATEGY_DELAYED_OFFER_FIRED)
        return True

    def _present_extra_offer_screen(self, name: str,
                                    spec: StrategyDelayedOffer, *,
                                    queue: tuple, idx: int,
                                    rng_key: str, evidence: str,
                                    disclosure_key: str) -> None:
        """extra offer 呈现体(窗首到期与拿卡拍立即效果条目两插入位置共用):刷新授权逐卡按登记
        refresh_count 呈现(0 = 不可刷);呈现即消费,选卡失败不回滚;品质恒 = 登记值。
        [索引定义] idx = queue 队列下标(调用方进拍快照内的弹出位,恒稳快照值非执行期现读);弹除取 keep = 快照去 idx 位。"""
        plane, r = self._node_pos()
        self._invest_pick_ordinal += 1
        opts = sample_strategy_offer(
            stream_rng(self.seed, rng_key),
            self.excluded_invest,
            forced_slots=(spec.offer_quality,) * OFFER_CANDIDATES)
        keep = queue[:idx] + queue[idx + 1:]
        self.gs.write_logic(self.gs.pending_strategy_offers, keep,
                            produced_by='SimBackend',
                            evidence=evidence,
                            sig=logic_sig(group_id='sim:offer-extra'))
        self._window_resume = 'node'
        self._announce_screen(SCREEN_INVEST_STRATEGY)
        self._screen = SCREEN_INVEST_STRATEGY
        self._sub = ''
        # 呈现即置全部策略一次性标志位(固定日程分支同款):落地拍消费,防重放。
        self._strategy_pick_xp_latch = True
        self._strategy_pick_streak_latch = True
        self._strategy_pick_sell_deal_latch = True
        self._strategy_pick_hp_latch = True
        self._strategy_pick_gold_next_nodes_latch = True
        self._strategy_pick_plane_refire_latch = True
        self._strategy_pick_hyperemit_drain_latch = True
        self._strategy_pick_recruit_drain_latch = True
        self._strategy_pick_diamond_latch = True
        self._strategy_pick_hp_loss_gold_latch = True
        self._strategy_pick_swap_latch = True
        refreshable = spec.refresh_count > 0
        self._offer_refreshable = refreshable
        self._offer_forced_slots = ((spec.offer_quality,) * OFFER_CANDIDATES
                                    if refreshable else ())
        self._offer_refresh_seq = 0
        refresh_slots = ([(spec.refresh_count, (i + 1) * 10, 20)
                          for i in range(len(opts))] if refreshable else [])
        report_screen_invest_strategy_obs(self.gs,
                                          CwScreenInvestStrategyObs(
                                              entry_ok=True,
                                              options=[
                                                  (n, (i + 1) * 10, 10)
                                                  for i, n in
                                                  enumerate(opts)],
                                              refresh_slots=refresh_slots))
        self.disclosures[disclosure_key] = f'{name}@{plane}-{r}'

    def _refresh_invest_strategy(self, slots: tuple[int, ...]) -> None:
        """投资策略屏逐卡刷新状态副本侧分支(上报声明触发,同屏重呈现零转移):逐槽剩余口径闸
        (≤0 = 尽,防御性——op 侧双闸在前,本分支是声明直喂的最后防线)→ 按本窗口改写向量取槽品质重掷单卡,
        槽位品质承诺跨刷新保持;空候选/不可刷新窗/全槽无授权/重掷无产出 = 静默无操作(正常局不可达)。"""
        names = list(self.gs.invest_strategy_opts.value or [])
        if not names or not self._offer_refreshable:
            return
        plane, r = self._node_pos()
        left_map = dict(self.gs.strategy_refresh_left.value or {})
        new_names = list(names)
        new_counts: dict[int, int] = {}
        for s in slots:
            if not 1 <= s <= len(names):
                continue
            i = s - 1
            old = names[i]
            left = int(left_map.get(old, 0) or 0)
            if left <= 0:
                continue
            quality = (self._offer_forced_slots[i]
                       if i < len(self._offer_forced_slots) else '')
            # banned 并入 new_names:同窗多槽重掷时,后槽排除前槽已掷出的新名,守 offer「全程不重复」;
            # 单槽时 new_names[i] 仍是旧名,行为不变。
            banned = set(self.excluded_invest) | set(new_names)
            rolled = sample_strategy_card(
                stream_rng(self.seed,
                           f'M11/offer/p{plane}/r{r}'
                           f'/refresh{self._offer_refresh_seq + 1}'),
                banned, forced_quality=quality)
            if not rolled:
                continue
            self._offer_refresh_seq += 1
            new_names[i] = rolled
            new_counts[i] = left - 1
        if not new_counts:
            return
        counts = [new_counts.get(i, int(left_map.get(n, 0) or 0))
                  for i, n in enumerate(new_names)]
        report_screen_invest_strategy_obs(self.gs, CwScreenInvestStrategyObs(
            entry_ok=True,
            options=[(n, (i + 1) * 10, 10) for i, n in enumerate(new_names)],
            refresh_slots=[(c, (i + 1) * 10, 20)
                           for i, c in enumerate(counts)]))

    def _refresh_invest_env(self) -> None:
        """投资环境屏整组刷新状态副本侧分支(单全局钮整组重掷一次,上报声明触发):
        剩余闸 ≤0/None = 尽(防御性)→ 候选整组重掷(排除累计集 ∪ 当前候选,保证组内全换)→
        整屏重呈现(候选覆盖 + env_refresh_left 写 0);空候选 = 静默无操作(正常局不可达)。"""
        left = self.gs.env_refresh_left.value
        names = list(self.gs.invest_env_opts.value or [])
        if left is None or int(left) <= 0 or not names:
            return
        banned = set(self.excluded_env) | set(names)
        rng = stream_rng(self.seed, 'M02/env-offer/refresh1')
        opts = sample_env_offer(rng, banned)
        report_screen_invest_env_obs(self.gs, CwScreenInvestEnvObs(
            hit=True,
            options=[(n, (i + 1) * 10) for i, n in enumerate(opts)],
            refresh=(0, 10, 20)))

    def _present_node_screen(self) -> None:
        """按节点类型呈现对应屏:所有节点类型底层恒备战档——节点弹窗(补给/遭遇/BOSS 简报)是
        备战上的模态,弹窗关闭回备战并自动弹店(_dismiss_and_settle_prep 系);battle/reward 无节点弹窗,
        备战呈现即自动弹店(_settle_on_prep,1-1 例外内置);reward 晶矿子态保留备战档载荷形态。"""
        self._window_resume = ''
        plane, r = self._node_pos()
        kind = node_sequence_of(plane, self.gs.node_seq_by_plane.value)[r - 1]
        # 所有节点类型统一先呈现备战底层(过渡帧);子态在此清零,防上一节点晶矿子态跨节点残留,本节点子态在各自分支重定。
        self._sub = ''
        self._announce_screen(SCREEN_PREP)
        self._screen = SCREEN_PREP
        if kind == 'supply':
            rng = stream_rng(self.seed, f'M18/opts/p{plane}/r{r}')
            opts = supply_options(rng, normalize_invest_name(
                str(self.gs.active_env.value or '')))
            report_screen_supply_node_obs(self.gs, CwScreenSupplyNodeObs(
                in_node=True, options=list(opts), refresh_left=1))
            self._present_modal(SCREEN_SUPPLY)
            return
        if kind == 'encounter':
            report_screen_encounter_obs(self.gs, CwScreenEncounterObs(
                options=list(encounter_options_for(
                    list(self.gs.active_strategies.value or []),
                    rng=stream_rng(self.seed, f'M16/enc/p{plane}/r{r}'))),
                refresh_left=None))
            self._present_modal(SCREEN_ENCOUNTER)
            return
        if kind == 'boss':
            self._present_modal(SCREEN_BOSS_BRIEFING)
            return
        # 奖励节点面板矿 + 位面开局声明矿同批合并进一次 spheres 写(声明矿挂接入口出队即消费,无首帧判定态);
        # 备战档呈现均查 pending 当前 plane 条目,普通 battle 有条目也单独呈现声明矿(子态同为 PREP_SUB_ORE);
        # 面板矿 = 基准 8 矿 + 扑满环境扩尾;传 len(panel) 让声明矿坐标续接扩尾自动跟随。
        panel = (reward_ore_panel_points(
            str(self.gs.active_env.value or ''))
            if kind == 'reward' else ())
        reward_ore_extra = getattr(self, '_strategy_reward_ore_pending', 0) \
            if kind == 'reward' else 0
        extra_points = tuple(
            ('棱彩', 10 * (len(panel) + i + 1), 10, 10)
            for i in range(reward_ore_extra))
        points = panel + self._plane_start_declared_points(plane, len(panel)) \
            + extra_points
        # spheres 写一律过挂接入口(单一写径,禁第二写径):非 ore 备战也照写 count=0,清掉上一节点残留的矿身份。
        report_spheres_observed(
            self.gs, OreSight(
                count=len(points),
                colors=tuple(dict.fromkeys(p[0] for p in points)),
                points=points),
            obs_sig=obs_sig(group_id='sim:ores'),
            hook_sig=logic_sig('sim:ores'),
            evidence=sim_evidence(f'ores:p{plane}r{r}'))
        self._sub = PREP_SUB_ORE if points else ''
        self._settle_on_prep()

    def _plane_start_declared_points(
            self, plane: int,
            panel_count: int) -> tuple[tuple[str, int, int, int], ...]:
        """位面开局声明矿点列(ore_declared_pending 当前 plane 有条目 → 恰 1 点,无 → 空元组):
        坐标 = 面板序续接 (10*(N+1), 10)(N = 同批面板点数),禁独立从 1 起号——同批撞键会被
        点击载荷 by_xy 求交去重吞点;色档 '金' 为占位(呈现色未实采),r = 10 与面板矿同,条目数 ≤ 1。
        """
        pending = self.gs.ore_declared_pending.value or ()
        if not any(e[1] == plane for e in pending):
            return ()
        return (('金', 10 * (panel_count + 1), 10, 10),)

    def _apply_env_plane_start(self, plane: int) -> None:
        """位面开局环境发放分道(节点窗起点调用):env ∈ ENV_ORE_GRANTS → 声明入队
        (经 kernel check_ore_declared_level,pending/done 双查幂等)——金不再直发,状态副本侧金
        在点击声明矿兑现时入账;env ∉ 且 gold_per_plane_start 非空 → 保留直发(预留通道,现无此形态环境)。
        """
        env_name = normalize_invest_name(str(self.gs.active_env.value or ''))
        if env_name in ENV_ORE_GRANTS:
            check_ore_declared_level(self.gs, hook_sig=logic_sig('sim:env'))
            return
        self._apply_env_plane_gold(plane)

    def _apply_strategy_plane_start_xp(self, plane: int) -> None:
        """策略域位面开始 XP 效果条目(载体 = STRATEGY_ECONOMY.xp_per_plane,字段分派非单卡特判):
        触发 = _begin_node_window 内 r==1(位面首节点窗,窗口幂等守卫承接重放不双发);
        数额 = 同持多卡合计单笔;状态容器缺读(None)= 本拍零写留待观察覆盖禁猜,零值零写。live 无本条目(本函数住 sim),live 真值归观察覆盖。"""
        total = 0
        for e in self.gs.effects.entries:
            n = int(getattr(e.spec.payload, 'xp_per_plane', 0) or 0)
            if n > 0:
                total += n
        if total <= 0:
            return
        settle_xp_observe(self.gs, total, sig=obs_sig(group_id='sim:xp'),
                          evidence=sim_evidence(f'xp:strategy_plane:p{plane}'))

    def _apply_strategy_plane_start_gold(self, plane: int) -> None:
        """策略域位面开始金效果条目(载体 = EconomyEffect.gold_per_plane,注册表直读禁聚合——
        聚合字段集不含本字段,误走 = 静默零发放)。触发 = _begin_node_window 内 r==1(窗口幂等守卫
        防重放双发);同持多卡求和单笔 observe;金缺读(None)= 本拍零写留待观察覆盖禁猜(不取 env 形 None 视 0),零值零写。"""
        total = 0
        for name in (self.gs.active_strategies.value or ()):
            eff = STRATEGY_ECONOMY.get(normalize_invest_name(str(name or '')))
            if eff is not None:
                total += eff.gold_per_plane
        if total <= 0:
            return
        gold_now = self.gs.gold.value
        if gold_now is None:
            return
        self.gs.observe(
            self.gs.gold, int(gold_now) + total,
            evidence=sim_evidence(f'strategy:plane_gold:p{plane}'),
            sig=obs_sig(group_id='sim:strategy'))

    def _apply_strategy_plane_start_shop_rewrite(self, plane: int,
                                                 r: int) -> None:
        """策略域位面开始强制店改写效果条目(商店全刷后后置覆盖):辖域 = 持有表中命中
        shop_rewrite_forced_cost>0 的卡(现役至多一张,流键携卡名防同窗撞流);采样与写经 _write_forced_shop_rewrite。"""
        for name in (self.gs.active_strategies.value or ()):
            canon = normalize_invest_name(str(name or ''))
            eff = STRATEGY_ECONOMY.get(canon)
            if eff is None or eff.shop_rewrite_forced_cost <= 0:
                continue
            self._write_forced_shop_rewrite(
                eff, canon,
                stream_key=f'M28/rewrite-plane/p{plane}r{r}:{canon}',
                tag=f'shop:rewrite:plane:p{plane}r{r}',
                counter_key='shop_rewrite_plane_count')

    def _write_forced_shop_rewrite(self, eff, canon: str, *,
                                   stream_key: str, tag: str,
                                   counter_key: str) -> None:
        """强制店改写采样与状态容器写(三触发拍共享助手:选卡 gain/位面 plane/补发 refire,差异只在
        流键/evidence/计数键);采样 = sample_shop_deal_forced(费用档定死 + unique 去重),写 = gs.observe 直写;
        计数键 gain/plane = 各自触发累计,shortfall = 桶不足 5 事件累计(非缺槽数);位面首节点窗 shop 域恰两行(deal + rewrite:plane)。"""
        rng = stream_rng(self.seed, stream_key)
        payload = sample_shop_deal_forced(
            self.gs, rng, cost=int(eff.shop_rewrite_forced_cost),
            unique=bool(eff.shop_rewrite_forced_unique),
            level=int(self.gs.level.value or 3))
        self.gs.observe(self.gs.shop, payload,
                        evidence=sim_evidence(tag),
                        sig=obs_sig(group_id=f'sim:{tag}'))
        self.disclosures[counter_key] = \
            self.disclosures.get(counter_key, 0) + 1
        content = sum(1 for s in payload.cards if s.card is not None)
        if content < SHOP_SLOTS:
            self.disclosures['shop_rewrite_shortfall_count'] = \
                self.disclosures.get('shop_rewrite_shortfall_count', 0) + 1
            log.info('[cw-sim] 强制店改写短缺:%s 桶 %s 张/5 槽(%s)',
                     canon, content, tag)
        log.info('[cw-sim] 强制店改写:%s → 全店 %s 费 %s(%s)',
                 canon, eff.shop_rewrite_forced_cost,
                 '独特' if eff.shop_rewrite_forced_unique else '不去重', tag)

    def _apply_strategy_shop_rewrite_gain(self,
                                          new_names: Sequence[str]) -> None:
        """选卡拍强制店改写效果条目:辖域 = 本拍新获得表中命中 shop_rewrite_forced_cost>0 的卡
        (流键携卡名防链式选卡同窗撞流)。「本拍新获得」= 窗口起点快照差分——扫描式遍历持有表
        会在后续拿他卡时反复触发,卡面「现在」= 获得时点一次,无此语义。"""
        for name in new_names:
            canon = normalize_invest_name(str(name or ''))
            eff = STRATEGY_ECONOMY.get(canon)
            if eff is None or eff.shop_rewrite_forced_cost <= 0:
                continue
            plane, r = self._node_pos()
            self._write_forced_shop_rewrite(
                eff, canon,
                stream_key=f'M27/rewrite-gain/p{plane}r{r}:{canon}',
                tag=f'shop:rewrite:gain:p{plane}r{r}',
                counter_key='shop_rewrite_gain_count')

    def _apply_strategy_shop_rewrite_refire(self,
                                            new_names: Sequence[str]) -> None:
        """选卡拍位面段补发改写效果条目:中途拿卡判当前位面已开始 → 位面段登记拍全额补发,后续位面照常。
        辖域 = 本拍新获得表中命中 shop_rewrite_forced_cost>0 的卡;独立流键与 evidence(refire)——
        同拍「选卡改写 × 补发改写」双触发两条效果条目都发,共流键会采出同一序列假同貌;node 缺席保守零补发禁猜。"""
        for name in new_names:
            canon = normalize_invest_name(str(name or ''))
            eff = STRATEGY_ECONOMY.get(canon)
            if eff is None or eff.shop_rewrite_forced_cost <= 0:
                continue
            plane, r = self._node_pos()
            self._write_forced_shop_rewrite(
                eff, canon,
                stream_key=f'M29/rewrite-refire/p{plane}r{r}:{canon}',
                tag=f'shop:rewrite:refire:p{plane}r{r}',
                counter_key='shop_rewrite_plane_count')

    def _apply_env_plane_gold(self, plane: int) -> None:
        """环境结构化经济通道·直发分支(位面开局金):非声明矿环境的预留通道,
        声明矿环境已在上游 _apply_env_plane_start 分道绕行。"""
        env_name = normalize_invest_name(str(self.gs.active_env.value or ''))
        env = INVESTMENT_ENVS.get(env_name)
        eff = env.economy if env is not None else None
        if eff is None:
            return
        golds = eff.gold_per_plane_start
        if plane_entry_gold := (golds[plane - 1] if 0 < plane <= len(golds)
                                else 0):
            after = int(self.gs.gold.value or 0) + plane_entry_gold
            self.gs.observe(self.gs.gold, after,
                            evidence=sim_evidence(f'env:plane_gold:p{plane}'),
                            sig=obs_sig(group_id='sim:env'))

    # ---------------------------------------------------------- 结算分支

    def _record_difficulty(self, node: NodeKey, kind: str) -> None:
        """难度账快照落账:时点 = 每场战斗结算入口、连胜转移前,记录「这一仗按什么难度打」;
        遭遇档取 gs.chosen_encounter(发出即写、结算确认后才清,战斗时点在场;仅 encounter 节点读,
        防跨节点残留误计);base 恒 None。纯簿记:零随机流消费、零结算行为影响;_settled_key 守卫后调用,每节点恰一条。
        """
        chosen = (self.gs.chosen_encounter.value
                  if kind == 'encounter' else None)
        self.difficulty_records.append(DifficultyRecord(
            plane=node.plane, round_num=node.round_num, node_kind=kind,
            breakdown=difficulty_of(
                list(self.gs.active_strategies.value or []),
                node_kind=kind,
                streak=abs(int(self.gs.streak.value or 0)),
                encounter_tier=(int(chosen[0])
                                if chosen is not None else None))))

    def _update_difficulty_flag(self) -> None:
        """备战画面敌方难度读数观察写点:值 = 局级输入档 RunConfig.enemy_difficulty(简报开局基线)
        + 已定案修正项(品质通胀/策略静态 Δ/伟大征服连胜项);遭遇档恒不入(遭遇档是遭遇节点内选项维度)。
        写点 = 节点窗开 + 投资选卡落地;局级输入缺省(None)不写——无基线禁出数。
        """
        base = self.cfg.enemy_difficulty
        node = self.gs.node.value
        if base is None or node is None:
            return
        breakdown = difficulty_of(
            list(self.gs.active_strategies.value or []),
            node_kind=node.kind,
            streak=abs(int(self.gs.streak.value or 0)),
            encounter_tier=None)
        # 远见在列时的难度豁免读法:品质分量不计远见棱彩 +6(读法 A 自身豁免)。
        if '远见' in (self.gs.active_strategies.value or []):
            self.disclosures.setdefault(FORESIGHT_EXEMPTION_READING,
                                        'self_exempt_v0')
        self.gs.observe(
            self.gs.enemy_difficulty,
            int(base + breakdown.quality_bonus + breakdown.special_bonus
                + breakdown.strategy_delta),
            evidence=sim_evidence(
                f'difficulty:flag:p{node.plane}r{node.round_num}'),
            sig=obs_sig(group_id='sim:difficulty'))

    def _resolve_battle(self) -> None:
        """coarse 战斗结算(随机输出面;现役唯一来源 = 出战声明 battle_resolve);
        重入幂等守卫 = 已结算节点键。"""
        node = self.gs.node.value
        if node is None:
            return
        key = (node.plane, node.round_num)
        if self._settled_key == key:
            return
        self._settled_key = key
        kind = node.kind
        self._record_difficulty(node, kind)
        rng = stream_rng(self.seed, f'M13/{node.plane}/{node.round_num}')
        outcome = settle_battle(rng, plane=node.plane,
                                round_num=node.round_num)
        if kind == 'reward' and not is_piggy_node(self.gs):
            # 普通奖励关恒胜白拿:奖励关不需要战力,不存在败局——不掉血不掷负。
            # 先采后改写:M13 随机流消耗恒定,同 seed 其他节点随机序列不漂移。
            outcome = replace(outcome, won=True, hp_delta=0, progress=1.0,
                              face=SIM_REWARD_FREE_WIN_FACE)
        if is_piggy_node(self.gs) and outcome.hp_delta < 0:
            # 扑满不掉血豁免(M17:扑满关有战力要求、不掉血)
            outcome = replace(outcome, hp_delta=0)
        # 败局修饰 hp(嘴硬族):插在扑满豁免之后、损血基准/apply_hp_outcome 之前,后续记账全按修饰后的损血。
        # 三重门 = 败局 ∧ 有基础伤害 ∧ 修饰非零;扑满豁免帧 hp_delta=0 无基础伤害不触发;零 rng。
        hp_extra, keep = strategy_loss_battle_modifier(
            list(self.gs.active_strategies.value or []))
        if (not outcome.won) and outcome.hp_delta < 0 and hp_extra:
            outcome = replace(outcome, hp_delta=outcome.hp_delta - hp_extra)
        # hp_before = apply 前现值:保底截断局写后值恒 1,不能由 (hp_delta, 写后值) 反推损血前真值;
        # hp 从未观察(None)时按零损血跳过触发。
        hp_before = int(self.gs.hp.value or 0)
        # 死亡救援(藏一手):致死预判 = hp_before + hp_delta ≤ 0(与 apply_hp_outcome 判据同形);
        # 禁止改写 outcome.hp_delta 实现救援(违反其恒 ≤0 契约)。救援局不调 apply_hp_outcome:
        # 全局保底留给后续致死、dead 恒 False,后段按正常败局走完;保底或救援已用 → take 返回 None 走原路死亡。
        lethal = (outcome.hp_delta < 0 and self.gs.hp.value is not None
                  and hp_before + outcome.hp_delta <= 0)
        save = (take_strategy_death_save(self.gs,
                                         logic_sig=logic_sig('sim:strategy'))
                if lethal else None)
        if save is not None:
            _floor, dead = False, False
            # 救援的建模假设随局披露(desc 无载面,两假设各一键:一次性 + 与全局保底独立叠加)。
            # 键清单以 kernel 的 STRATEGY_DEATH_SAVE_ASSUMPTION_KEYS 为准,值只是声明标记不挂数值。
            for _assume in STRATEGY_DEATH_SAVE_ASSUMPTION_KEYS:
                self.disclosures.setdefault(_assume, 'assumed_v0')
        else:
            _floor, dead = apply_hp_outcome(self.gs, outcome)
        self._hp_trail_append()
        # 结算环帧补写:与 live 同一 ring 读口——killed = won(「挑战成功」胜利标志),hp_after = apply 后 gs.hp 现值。
        # node_type 词表映射按 live 结算行归一同形内联(kernel→operations 反向 import 禁止);
        # 写端走 record_settlement_row 单一写端口,encounter_tier=None 不影响 tier_cleared,补给不经本分支零行。
        from sr_od.application.currency_war.kernel.cw_encounter_selection import (
            record_settlement_row,
        )
        from sr_od.application.currency_war.kernel.cw_performance import (
            RoundOutcome,
        )
        record_settlement_row(
            self.gs,
            RoundOutcome(round_num=node.round_num, plane=node.plane,
                         node_type=kind, comp_tag='',
                         killed=outcome.won,
                         hp_after=int(self.gs.hp.value or 0)),
            plane=node.plane, round_num=node.round_num,
            node_type=_SIM_KIND_TO_RING_LABEL.get(kind, kind),
            difficulty_node=None, encounter_tier=None)
        if dead:
            self._game_over()
            return
        # 连胜转移(M15:状态容器带符号;败局待办登记 M04,消费归下一战斗轮轮首)
        won = outcome.won
        piggy = is_piggy_node(self.gs)
        if self._piggy_income_snap is not None:
            # 扑满收入落账(败局 = 基础+息,胜局 = 基础+进轮连胜×倍率+息)。
            # 基数 = 窗口开快照(息按窗口开金),支付时点与实机结算屏一致;增量落当前金,窗口内购物波动不影响。
            gold_snap, streak_in, (mult, flat, cap), floor = \
                self._piggy_income_snap
            row = round_start_income(
                node.plane, node.round_num, 'reward', gold_snap, streak_in,
                win_reward_mult=mult, interest_flat=flat, interest_cap=cap,
                interest_floor=floor, lost_round=not won)
            gold_now = int(self.gs.gold.value or 0)
            tag = f'income:p{node.plane}r{node.round_num}'
            self.gs.observe(self.gs.gold, gold_now + row.total,
                            evidence=sim_evidence(tag),
                            sig=obs_sig(group_id=f'sim:{tag}'))
            # 利息入账 + 条件发放检查:递延 row 的息按窗口开快照基数;check 在金落账后(同窗金真值先行)。
            # 本分支与常规轮首互斥——扑满节点窗口只冻快照不落账,结算分支一次性消费。
            self.gs.effects.record_interest_earned(row.interest)
            check_env_interest_grants(self.gs, logic_sig('sim:env'))
            self._piggy_income_snap = None
        signed = streak_signed_after(int(self.gs.streak.value or 0),
                                     node_type=kind, won=won, piggy=piggy,
                                     keep_on_loss=keep)
        self.gs.observe(self.gs.streak, signed,
                        evidence=sim_evidence(
                            f'streak:p{node.plane}r{node.round_num}'),
                        sig=obs_sig(group_id='sim:streak'))
        # 环境条件发放:挂连胜落账之后,条件单一源 = kernel check_env_streak_grants。
        # sig 必须是 logic 渠道(触发函数内部走 write_logic_rand,传 obs_sig 会炸渠道族校验);
        # 返回非 None → 宝钻回调,只传装备名;只认财富宝钻,裁决在回调内早退。
        granted = check_env_streak_grants(self.gs, signed,
                                          logic_sig('sim:env'))
        if granted is not None:
            on_diamond_acquired(self.gs, granted)
        # 持续伤害契约:active_env 门真后每场结算发火——写「假设获得黑天鹅」猜测态并累计进度键,
        # 第 ENV_DOT_CONFIRM_BATTLES 场同窗证实;非战斗轮不经结算分支不计数;重入由 _settled_key 挡住,每场恰一次。
        check_env_dot_grants(self.gs, logic_sig('sim:env'), count_battle=True)
        # 策略卡战后触发发放:dot 检查后、败局待办登记前,胜败两态共同路径——
        # 卡文无「胜利」限定,败局存活也发;死亡局在前面提前 return 已出局。
        check_strategy_battle_grants(self.gs, kind,
                                     logic_sig('sim:strategy'))
        # 招财狗胜利金:胜 ∧ 未损血 ∧ 佩佩数达标(kernel 判定);卡面未限定节点类型,按全部结算节点建模,
        # 假设经 STRATEGY_WIN_GOLD_SCOPE_ASSUMPTION 披露键随局申报;金写走 observe 独立笔。
        gold_gain = check_strategy_win_gold_grants(
            self.gs, won=won, hp_delta=outcome.hp_delta)
        if gold_gain > 0:
            gold_now = int(self.gs.gold.value or 0)
            self.gs.observe(
                self.gs.gold, gold_now + gold_gain,
                evidence=sim_evidence(
                    f'strategy_win_gold:p{node.plane}r{node.round_num}'),
                sig=obs_sig(group_id='sim:strategy'))
            self.disclosures.setdefault(
                STRATEGY_WIN_GOLD_SCOPE_ASSUMPTION,
                'all_settlement_nodes_v0')
        # 佩佩客串完美通关穿戴:判定复用 won ∧ hp_delta==0(与胜利金同源);
        # rng 用独立子流键(装备采样专用,禁复用 M13 主流实例,独立子流不扰动同 seed 其他流)。
        check_strategy_kechuan_wear_grants(
            self.gs, won=won, hp_delta=outcome.hp_delta,
            sig=logic_sig('sim:strategy'),
            rng=stream_rng(self.seed,
                           f'M13/{node.plane}/{node.round_num}/kechuan-wear'))
        # 保险损血档位发放:按实际损血触发(胜局零损血/扑满豁免自然零通过,死亡局已提前出局)。
        # 损血实值 = hp_before − 写后现值(保底截断后真值);周期型累积 + 取模发放,无一次性标志位;
        # rng 独立子流 'ins'(装备采样专用,禁复用 M13 主流,独立子流不扰动同 seed 其他流)。
        hp_lost = hp_before - int(self.gs.hp.value or 0)
        gold_gain, _hp_loss_equips = check_strategy_hp_loss_grants(
            self.gs, hp_lost,
            logic_sig=logic_sig('sim:strategy'),
            rng=stream_rng(self.seed,
                           f'M13/{node.plane}/{node.round_num}/ins'))
        if gold_gain > 0:
            self.disclosures.setdefault(
                STRATEGY_HP_LOSS_BUCKET_ASSUMPTION,
                'bucket_carry_truth_diff_battle_only_v0')
        # 枪在手:首领战后随机装备发放,卡面无「胜利」限定,败局存活也发(死亡局已提前出局);
        # kernel 白名单表驱动;rng 独立子流 boss-grant(装备采样专用,禁复用 M13 主流)。
        check_strategy_boss_battle_grants(
            self.gs, kind,
            sig=logic_sig('sim:strategy'),
            rng=stream_rng(self.seed,
                           f'M13/{node.plane}/{node.round_num}/boss-grant'))
        # 羁绊条件战后的武装拍(触发-发放两拍制的前拍):达标只写武装标记,
        # 采样与发放归下一节点窗开拍(卡文「进入节点时获得」,发放时点在节点窗非结算拍);本拍零采样。
        check_strategy_bond_battle_grants(
            self.gs, sig=logic_sig('sim:strategy'),
            producer=GAIN_CHAIN_PRODUCER)
        # 梦境大舞台羁绊档位发放:与上一条两拍制不同,本卡「战斗中…后获得」——发放就在结算拍本拍;
        # kernel 逐档评估 + 逐档首达一次性标志位,具名确定发放。
        check_strategy_bond_tier_grants(self.gs, logic_sig('sim:strategy'))
        # 奋斗协议首领战回血:插位在结算环行与损血差分之后——回血笔不进本场环行、不污染损血判据;
        # 落在本场与次战斗环行之间会让次节点完胜判据(相邻环行 hp 持平差分)漏判,方向偏严,经披露键随局申报。
        # **直加不 clip**(hp_max 字段缺位零上限消费;hp 未观察 None = 无基座零写零追加),observe hp 笔与轨迹追加成对。
        boss_heal = check_strategy_boss_end_heal(self.gs)
        if kind == 'boss' and boss_heal > 0:
            hp_now = self.gs.hp.value
            if hp_now is not None:
                self.gs.observe(
                    self.gs.hp, int(hp_now) + boss_heal,
                    evidence=sim_evidence(
                        f'strategy:boss_heal:p{node.plane}'
                        f'r{node.round_num}'),
                    sig=obs_sig(group_id='sim:strategy'))
                self._hp_trail_append()
                self.disclosures.setdefault(
                    STRATEGY_BOSS_HEAL_HP_CAP_ASSUMPTION,
                    'direct_add_no_clip_v0')
                self.disclosures.setdefault(
                    STRATEGY_BOSS_HEAL_PERFECT_WIN_BIAS,
                    'next_node_perfect_missed_strict_v0')
        # 星际和平保险战斗结束回血:与 boss 回血同族,节点门 = kind ∈ COMBAT_NODE_TYPES——
        # 扑满属 reward 而词表不含,零回血系语义收窄,经 STRATEGY_BATTLE_HEAL_SCOPE_ASSUMPTION 随局申报。
        # 其余同 boss 回血效果条目:插位三重依据、直加不 clip、hp 未观察 None 零写零追加。
        battle_heal = check_strategy_battle_end_heal(self.gs)
        if kind in COMBAT_NODE_TYPES and battle_heal > 0:
            hp_now = self.gs.hp.value
            if hp_now is not None:
                self.gs.observe(
                    self.gs.hp, int(hp_now) + battle_heal,
                    evidence=sim_evidence(
                        f'strategy:battle_heal:p{node.plane}'
                        f'r{node.round_num}'),
                    sig=obs_sig(group_id='sim:strategy'))
                self._hp_trail_append()
                self.disclosures.setdefault(
                    STRATEGY_BATTLE_HEAL_SCOPE_ASSUMPTION,
                    'combat_node_types_piggy_excluded_v0')
                self.disclosures.setdefault(
                    STRATEGY_BOSS_HEAL_HP_CAP_ASSUMPTION,
                    'direct_add_no_clip_v0')
                self.disclosures.setdefault(
                    STRATEGY_BOSS_HEAL_PERFECT_WIN_BIAS,
                    'next_node_perfect_missed_strict_v0')
        # 武器批发商(id 303501):下个首领节点完成后发放固定集,卡面无「胜利」限定,败局存活也发(死亡局已提前出局);
        # 一次性 = strategy_conditional_done 纯卡名标志(kernel 函数内自管),「下个」恰一次,后续首领零重复。
        check_strategy_boss_completion_grants(self.gs, kind,
                                              logic_sig('sim:strategy'))
        # 搜打撤首领通关价值金:「通关」= 胜利限定(won 门);金量 = 场上+备战席全体角色价值,按卖出回金口径。
        # 0 值金笔照发且一次性标志位照落(空场空席结构可达,标志与金笔同窗承载「下一个」恰一次);零 rng。
        if won and kind == 'boss':
            check_strategy_boss_clear_gold(self.gs,
                                           obs_sig(group_id='sim:strategy'))
        if not won and kind in COMBAT_NODE_TYPES:
            self.gs.observe(self.gs.pending_loss,
                            LostNodeRef(plane=node.plane,
                                        round_num=node.round_num,
                                        node_type=kind),
                            evidence=sim_evidence('loss:pending'),
                            sig=obs_sig(group_id='sim:loss'))
        self._screen = SCREEN_SETTLE
        self._sub = ''

    def _skip_battle(self) -> None:
        """免战跳过消费(现役唯一来源 = 出战声明 battle_skip):被跳节点战斗不发生——不掉血、无结算收入、无战后发放;
        被跳节点经验照常入账并直进下一节点窗;入账段镜像 _on_node_advance 现值记账段(含到级金/装备效果条目)——跳过拍 = 跨级事件拍,漏镜像则跨级不触发到级发放;
        uses 递减不在本层(单一写端 = start_battle consume_use 防双写);重入幂等守卫 = 已结算节点键 _settled_key。"""
        node = self.gs.node.value
        if node is None:
            return
        key = (node.plane, node.round_num)
        if self._settled_key == key:
            return
        self._settled_key = key
        self.disclosures.setdefault(CW_SKIP_SCOPE_BATTLE_ONLY_ASSUMPTION,
                                    'battle_only_v0')
        self.disclosures.setdefault(CW_SKIP_SETTLEMENT_SEMANTICS_PENDING,
                                    'hp_streak_income_untouched_v0')
        # 被跳节点经验照常入账(按被离开节点的类型;跳过 = 节点完成)。
        apply_node_xp(self.gs, node_type=node.kind)
        # 到级金记账段镜像(挂经验入账后 = 跨级事件拍),先于新节点窗轮首收入:达标金计入本窗息算基数。
        _grant = check_strategy_level_grants(self.gs)
        if _grant is not None:
            _name, _amount = _grant
            self.gs.observe(
                self.gs.gold, int(self.gs.gold.value or 0) + _amount,
                evidence=sim_evidence(f'strategy:level_gold:{_name}'),
                sig=obs_sig(group_id='sim:strategy'))
            self.gs.write_logic(
                self.gs.strategy_conditional_done,
                tuple(self.gs.strategy_conditional_done.value or ())
                + (_name,),
                produced_by=LEVEL_GRANT_PRODUCER,
                evidence=f'strategy:level_gold:{_name}',
                sig=logic_sig('sim:strategy'))
        _equip_grant = check_strategy_level_equip_grants(
            self.gs, logic_sig('sim:strategy'))
        if _equip_grant is not None:
            on_diamond_acquired(self.gs, _equip_grant)
        # 状态副本直进下一节点窗:位面首过渡/常规窗由 _enter_node_window 内部分支呈现,
        # 新窗效果条目经 _begin_node_window 窗口幂等守卫自动继承。
        eff = effective_node_pos(self.gs)
        nxt = (sequence_next(eff, self.gs.node_seq_by_plane.value)
               if eff is not None else None)
        if nxt is None:
            # 防御臂:声明面预测非空而状态副本后继为 None = 声明与状态机漂移,走终局收尾留证。
            self._on_node_advance_terminal()
            return
        self._entered_pos = nxt
        self._enter_node_window(nxt)

    def _sync_owned_equip_xy_placeholders(self) -> None:
        """装备库存坐标伴随域与逐格伴随读数的占位同步(环境快照通道):写通道 = gs.observe 禁 write_logic(会把伴随域写成逻辑态,破坏 observe-vs-logic 失配告警);
        语义 = 每名条目数差 > 0 时逐差额 append 占位坐标(按计数差非按名存在性);形态 = (-1000 - k, -1000),k 局内只增恒新,与实读格心(y 值域 90-710)恒不相交;
        owned_equip_cells 同拍追加同一序号的格子元素(槽位号 = 同一个 k,名字 = 那件东西,坐标 = 同一占位坐标;
        占位槽位号与坐标都没有几何意义,逐格判的检查在模拟局不判);
        伴随域 None = 空表起算——占位同步自身即环境快照首写端,None 短路会让占位恒不生效;仅挂 SimBackend.advance,实机零执行路径。"""
        owned = self.gs.equips.value
        if owned is None:
            return
        current = self.gs.owned_equip_xy.value
        if current is None:
            current = {}   # 环境快照首写端(见上方 docstring 申报)
        current_cells = self.gs.owned_equip_cells.value
        if current_cells is None:
            current_cells = []   # 环境快照首写端(见上方 docstring 申报)
        counts: dict[str, int] = {}
        for name in owned:
            counts[name] = counts.get(name, 0) + 1
        # 整值换新(frozen 帧替换语义):禁原地改旧帧后写回,新 dict 承载既有条目 + 逐差额追加占位。
        updated: dict[str, list[tuple[int, int]]] = {
            name: list(cands) for name, cands in current.items()}
        updated_cells = list(current_cells)
        appended = False
        for name, want in counts.items():
            have = len(updated.get(name) or [])
            for _ in range(max(0, want - have)):
                self._equip_xy_placeholder_seq += 1
                k = self._equip_xy_placeholder_seq
                updated.setdefault(name, []).append((-1000 - k, -1000))
                updated_cells.append(indexed_point_item(
                    k, cx=-1000 - k, cy=-1000, name=name))
                appended = True
        if not appended:
            return   # 等值零写幂等
        self.gs.observe(self.gs.owned_equip_xy, updated,
                        evidence=sim_evidence('equip_xy:placeholder'),
                        sig=obs_sig(group_id='sim:equip_xy'))
        self.gs.observe(self.gs.owned_equip_cells, updated_cells,
                        evidence=sim_evidence('equip_cells:placeholder'),
                        sig=obs_sig(group_id='sim:equip_xy'))

    # ---------------------------------------------------------- 局结果面

    def _game_over(self) -> None:
        """局终(胜利经 _on_node_advance_terminal / 死亡经结算死亡分支;重入安全),终态呈现 = 大厅屏。
        局终清 pending:局终前板面写仍可能登记弹窗,不清理则局终后身份问询会把模态压上大厅,
        而 advance 对 done 早退不消费——选卡 op 无限重派拖垮整局;簿记(fired 集/计数)不清,生命周期 = 局。"""
        self.done = True
        self._screen = SCREEN_LOBBY
        self._sub = ''
        self.gs.screen_changes.pending.clear()

    def _hp_trail_append(self) -> None:
        hp = self.gs.hp.value
        if hp is not None:
            self.hp_trail.append(int(hp))

    def _tick(self) -> None:
        """驱动步计数(超上限 = 流程死循环响亮暴露)。"""
        self._steps += 1
        if self._steps > MAX_STEPS:
            raise RuntimeError(
                f'超过单局驱动步上限 {MAX_STEPS}(流程疑似死循环)')

    def result(self) -> SimRunResult:
        """局结果面(终局后消费;局中调用 = 各分量现值快照)。"""
        node = self.gs.node.value
        plane = node.plane if node is not None else 1
        round_num = node.round_num if node is not None else 1
        return SimRunResult(
            final_hp=int(self.gs.hp.value or 0),
            plane_reached=plane,
            rounds=(plane, round_num),
            hp_trail=tuple(self.hp_trail),
            unmodeled=dict(self.disclosures))


def install_backend(backend: SimBackend) -> None:
    """装配 sim 后端(端口槽 + kernel 事实事件 sink 订阅 + 动作分支 rng 提供槽单点);
    调用方必卸(uninstall_backend),重复安装 raise。另注入溢出在场选卡清槽解析 =
    BenchSlot(kind='empty')——sim 无 bench 观察通道,不写则占席件永不离席会重发活锁。
    """
    import itertools

    from sr_od.application.currency_war.kernel.cw_action_report import (
        set_action_rng_provider,
        set_overflow_pick_resolver,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import BenchSlot

    seq = itertools.count()
    set_action_rng_provider(
        lambda tool: stream_rng(backend.seed, f'action/{tool}/{next(seq)}'))
    set_overflow_pick_resolver(lambda _gs: BenchSlot(kind='empty'))
    cw_sim_ports.install_sim_backend(backend)


def uninstall_backend() -> None:
    """卸载 sim 后端(端口槽 + 动作分支 rng 提供槽 + 溢出在场选卡清槽解析槽
    复位;幂等)。"""
    from sr_od.application.currency_war.kernel.cw_action_report import (
        set_action_rng_provider,
        set_overflow_pick_resolver,
    )

    set_action_rng_provider(None)
    set_overflow_pick_resolver(None)
    cw_sim_ports.uninstall_sim_backend()
