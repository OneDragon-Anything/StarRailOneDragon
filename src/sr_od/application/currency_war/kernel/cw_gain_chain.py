"""货币战争 获得链(gain-chain):获得原语 + 事件回调枚举 + 单级合成。
「获得」时序:注册/落位 → 事件回调 → 3 合 1 升星判断 → 升星产物重进获得角色,无三连同名同星即终止(回调先于升星判断——回调可能补齐第三只;升星产物也触发获得角色回调)。
随机态:rand=True 或状态容器未锚定 → write_logic_rand(未锚定期链落账 = 未验证推算,首观察静默覆盖),锚定后按形参(rand=False → write_logic)。
链原语零吞错(字段写/回调效果分支异常上抛);bench/equips 未观察(None)= 拒落零写;效果内容住 cw_gain_effects.py。
"""
from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_bond_equips import (
    achieved_tiers,
    count_activated_bonds,
)
from sr_od.application.currency_war.kernel.cw_deploy_logic import (
    deployed_bond_counts,
)
from sr_od.application.currency_war.kernel.cw_economy import (
    bench_char_cost,
    sell_refund,
    strategy_interest_floor,
)
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    EQUIP_ACQUIRE_CONSEQUENCES,
    CounterKey,
    EffectKind,
    TriggerKind,
    _portal_acquired_key,
    apply_board_rewrite,
    record_forge_privilege_gain,
    register_portal_from_env,
)
from sr_od.application.currency_war.kernel.cw_exec_state import (
    bench_place,
    bench_slot_unit,
)
from sr_od.application.currency_war.kernel.cw_gain_effects import (
    _STRATEGY_CHAR_GRANT_BINDINGS,
    _STRATEGY_NODE_CHAR_GRANTS,
    PICK_INVEST_EFFECTS,
    roll_random_equip,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchSlot,
    BenchView,
    ChannelSig,
    DeployedView,
    GameState,
    OreSight,
    Unit,
    _bridge_sig,
    _emit_defect,
    anchor_aware_write,
    apply_effect_burst_grant,
    apply_effect_plane_refire_grant,
    bench_units_of,
    bench_view_of_working,
    deployed_indexed_of_view,
    deployed_rows_of,
    deployed_view_of_indexed,
    effective_node_pos,
    grant_xp,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    BENCH_ITEM_KINDS,
    BENCH_ITEM_NAMES,
    DAYLIGHT_EQUIP_XP_NAME_SET,
    ENV_BOSS_GRANTS,
    ENV_GIFTS,
    ENV_REROLL_NAMES,
    HYPEREMIT_SPEC_ID,
    INVESTMENT_ENVS,
    SQUAD_HP_CAP,
    STRATEGY_BENCH_COUNT_XP_GRANTS,
    STRATEGY_BENCH_LEAVE_GOLD_GRANTS,
    STRATEGY_BOND_BATTLE_GRANTS,
    STRATEGY_BOND_TIER_GRANTS,
    STRATEGY_BOSS_BATTLE_GRANTS,
    STRATEGY_BOSS_CLEAR_GOLD_GRANTS,
    STRATEGY_BOSS_COMPLETION_GRANTS,
    STRATEGY_BUY_STAR_FLIP_GRANTS,
    STRATEGY_CONDITIONAL_GRANTS,
    STRATEGY_DEATH_SAVE_GRANTS,
    STRATEGY_DELAYED_GRANTS,
    STRATEGY_DELAYED_OFFERS,
    STRATEGY_ECONOMY,
    STRATEGY_EFFECTS,
    STRATEGY_EMPTY_EQUIP_XP_GRANTS,
    STRATEGY_ENCOUNTER_BATTLE_GRANTS,
    STRATEGY_EQUIP_COUNT_XP_GRANTS,
    STRATEGY_EQUIP_GAIN_CONVERSIONS,
    STRATEGY_FACTION_COUNT_GRANTS,
    STRATEGY_FIRST_BUY_XP_GRANTS,
    STRATEGY_GRANTS,
    STRATEGY_HP_LOSS_GRANTS,
    STRATEGY_KECHUAN_WEAR_GRANTS,
    STRATEGY_LEVEL_GRANTS,
    STRATEGY_MERGE_GRANTS,
    STRATEGY_NODE_REWRITE_TRIGGERS,
    STRATEGY_ORE_OPEN_EFFECTS,
    STRATEGY_PLANE_BOSS_GRANTS,
    STRATEGY_PLANE_START_CHAR_GRANTS,
    STRATEGY_PLANE_START_GRANTS,
    STRATEGY_RANDOM_GRANTS,
    STRATEGY_REWARD_NODE_GRANTS,
    STRATEGY_WIN_GOLD_GRANTS,
    equips_by_category,
    get_strategy,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    PLANE_NODE_TABLES,
    NodePos,
    node_sequence_of,
    resolve_plane_node_seqs,
)
from sr_od.application.currency_war.kernel.cw_ore_reward import (
    OreReward,
    roll_ore_reward,
)
from sr_od.application.currency_war.kernel.cw_pool import grant_char_pool
from sr_od.application.currency_war.kernel.cw_system_cards import (
    _faction_count,
)
from sr_od.services.currency_war.currency_war_def import (
    ITEM_CATEGORY_CONSUMABLE,
    Equipment,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 链内写端缺省署名;动作落地接入显式传同值,新写端新名不沿用旧名
GAIN_CHAIN_PRODUCER: str = 'CwGainChain'

#: 缺陷留存证据 kind 词表(_emit_defect 台账行分键;留存证据不停机)。
#: 其中未观察类 kind(bench/equips 及条件形态)现役生产不可达——生产开局
#: 即有观察值,拒落零写不发出缺陷
DEFECT_OVERFLOW_TAKEN: str = 'gain_chain_overflow_slot_taken'
DEFECT_PORTAL_REGISTER: str = 'gain_chain_portal_register_failed'
DEFECT_STRATEGY_REGISTER: str = 'gain_chain_strategy_register_failed'
#: 超发货币负债播值时金读数 None 的留存证据 kind:负债计数缺省,禁猜测写
DEFECT_LOST_GOLD_UNREAD: str = 'gain_chain_lost_counter_gold_unread'
DEFECT_COND_BENCH_UNOBSERVED: str = 'gain_chain_cond_bench_unobserved'

#: 无效载荷拒绝 kind(策略/环境名归一后为空/'?';属输入校验,非防重复保护)
PICK_INVEST_INVALID_PAYLOAD: str = 'pick_invest_invalid_payload'

#: 追加随机环境的申报行 kind(非缺陷告警;追加环境真值 live 不可观察,申报留证)
ENV_REROLL_DECL: str = 'gain_chain_env_reroll_decl'

#: 敌后破坏(id 146)词缀失效删除分支的采样键(函数内经 action_sampling_rng 解析)
ENV_AFFIX_DISABLE_RNG_TOOL: str = 'env_affix_disable'

#: 选卡时词缀状态容器空(简报失读等)→ 跳过删除的申报行 kind(非缺陷告警):
#: 实机已失效而模型未删,偏差持续无自愈
ENV_AFFIX_DISABLE_EMPTY_DECL: str = 'env_affix_disable_empty_container'

#: 敌后破坏(id 146)环境规范名:词缀失效硬编码分支的判定键(单卡,不入登记表)
ENV_AFFIX_DISABLE_ENV: str = '敌后破坏'

#: 退化(id 260601)策略规范名:词缀失效硬编码分支的判定键(单卡,不入登记表)
STRATEGY_AFFIX_DISABLE_STRATEGY: str = '退化'

#: 选卡时词缀状态容器空(简报失读等)→ 跳过删除的申报行 kind(非缺陷告警):
#: 实机已失效而模型未删,偏差持续无自愈
STRATEGY_AFFIX_DISABLE_EMPTY_DECL: str = 'strategy_affix_disable_empty_container'

#: 获得时点随机策略发放的申报行 kind(非缺陷告警):随机真值 live 不可观察
#: (active_strategies 无观察覆盖通道),申报留证、行为与普通卡逐位一致;
#: 登记表 = cw_investments.STRATEGY_RANDOM_GRANTS
STRATEGY_GRANT_DECL: str = 'gain_chain_strategy_grant_decl'


@dataclass(frozen=True)
class GainOutcome:
    """获得链获得原语出参(gain_invest_env / gain_character / gain_equipment / gain_invest_strategy 四原语共用;留存证据/测试用、零决策消费)。
    landing:'bench' = 落备战槽 / 'overflow' = 溢出位 / 'skipped' = 未落席(环境/装备/策略原语无席位语义,与拒落路径共用此档)。
    placed = 本次原语的字段写主步是否发生(环境 = active_env 写、装备 = 入栏写、角色 = 落位、策略 = 持卡列表写)。
    detail = 拒落/改道因键,'' = 正常;'bench_unobserved'/'equips_unobserved' = 直构域未观察拒落,'overflow_slot_taken' = 溢出位被占零写,
    'invalid_payload' = 无效载荷拒绝,'converted:<卡名>' = 装备获得转换改道。
    """

    placed: bool
    landing: str
    merge_levels: int
    effects: tuple[str, ...]
    detail: str = ''


# ============================================================ 单级合成
# 独立实现单级函数(链式升星需要「单级合成+产物回调」时机,merge_simulate 是一次
# 到底的不动点推演无回调时机);规则逐条对齐 merge_simulate,禁第二套语义


def _entry_ident(x: object) -> tuple[str, int] | None:
    """计数族条目身份读协议(bench 侧 BenchSlot / deployed 侧 Unit /
    溢出侧 BenchSlot;占位件与空槽无身份,fail-closed 跳过禁猜)。"""
    if x is None:
        return None
    if isinstance(x, BenchSlot):
        if x.kind == 'unit' and x.unit is not None:
            return (str(x.unit.char_id), int(x.unit.star or 1))
        return None
    if isinstance(x, Unit):
        return (str(x.char_id), int(x.star or 1))
    return None


def _entry_equips(x: object) -> list[str]:
    """条目装备读(装备继承并入口;BenchSlot → 内嵌 Unit,Unit 直读)。"""
    u = x.unit if isinstance(x, BenchSlot) else x
    return list(getattr(u, 'equips', None) or [])


def _entry_unit(x: object) -> Unit | None:
    """条目 Unit 读(BenchSlot → 内嵌 Unit,Unit 直读;占位件 None)。"""
    return x.unit if isinstance(x, BenchSlot) else x if isinstance(x, Unit) \
        else None


def _merge_inherit_uid(entries: list, gs: GameState | None = None) -> int | None:
    """合成承继实例号:产物 uid = 素材中已发号 uid 的最小值(最老个体承继),素材全未发号 → None(产物新实体)。
    gs 传入时锁域豁免:承继值命中未解锁上场锁记录(env_grant_deploy_locks)→ 弃承继置 None(升星产物上场不被锁拦)。
    缺省 gs=None 零豁免(直构/测试形态)。"""
    units = [e for e in (_entry_unit(x) for x in entries) if e is not None]
    uids = sorted(int(u.uid) for u in units if u.uid is not None)
    if not uids:
        return None
    inherit = uids[0]
    if gs is not None:
        eff = effective_node_pos(gs)
        if eff is not None:
            for _char, uid, unlock in tuple(
                    gs.env_grant_deploy_locks.value or ()):
                if uid == inherit and eff < unlock:
                    return None
    return inherit


def _bump_carrier(carrier: object, new_star: int,
                  new_equips: list[str],
                  merge_uid: int | None = None) -> object:
    """合成载体升星 + 装备继承的 frozen 新构造。
    merge_uid 为 None 时产物显式置 uid=None——漏置则被锁 uid 随 replace 进产物,下场回 bench 后遭守卫误拦;
    非 None 时承继素材实例号(_merge_inherit_uid 产出)。"""
    if isinstance(carrier, BenchSlot):
        if carrier.unit is None:
            raise TypeError('merge 载体 BenchSlot 无 Unit(占位件不可合成)')
        return replace(carrier, unit=replace(carrier.unit, star=new_star,
                                             equips=list(new_equips),
                                             uid=merge_uid))
    if isinstance(carrier, Unit):
        return replace(carrier, star=new_star, equips=list(new_equips),
                       uid=merge_uid)
    raise TypeError(f'merge 载体形状不支持: {type(carrier).__name__}')


def merge_step_once(bench: list[BenchSlot | None],
                    deployed: list[Unit | None],
                    overflow: list[BenchSlot], *,
                    gs: GameState | None = None) -> tuple[str, int] | None:
    """单级 3 合 1(链升星判断):判一次合成、就地推进三域工作表,返回升星产物身份 (char_id, star+1);无同名同星 3 只 → None(链终止)。
    合成池 = bench ∪ deployed ∪ overflow(满栏溢出件必须进池,否则合成永不触发);载体:take 中含场上 → 场上那个的位置,全备战 → 最左。
    素材摘除 = 置 None / 删溢出项;合成摘除腾出的空槽优先承接滞留溢出件;被消耗两只装备全量并入载体;场上同名同星 ≤1 恒成立,违例即抛。
    """
    scan: list[tuple[str, int, object, tuple[str, int] | None]] = (
        [('bench', i, b, _entry_ident(b))
         for i, b in enumerate(bench) if b is not None]
        + [('dep', i, d, _entry_ident(d))
           for i, d in enumerate(deployed or []) if d is not None]
        + [('ovf', j, s, _entry_ident(s))
           for j, s in enumerate(overflow)])
    for _dom, _idx, _item, ident in scan:
        if ident is None or not ident[0]:
            continue
        cid, cstar = ident
        group = [e for e in scan if e[3] == (cid, cstar)]
        if len(group) < 3:
            continue
        take = group[:3]
        dep_take = next((e for e in take if e[0] == 'dep'), None)
        carrier_entry = dep_take if dep_take is not None else take[0]
        inherited: list[str] = []
        ovf_remove: list[int] = []
        for e in take:
            if e is carrier_entry:
                continue
            inherited += _entry_equips(e[2])
            if e[0] == 'ovf':
                ovf_remove.append(e[1])
            elif e[0] == 'bench':
                bench[e[1]] = None
            else:
                deployed[e[1]] = None
        for j in sorted(ovf_remove, reverse=True):
            overflow.pop(j)   # 降序摘除:低索引摘除不位移未摘高索引项
        carrier = carrier_entry[2]
        new_star = cstar + 1
        new_carrier = _bump_carrier(carrier, new_star,
                                    _entry_equips(carrier) + inherited,
                                    merge_uid=_merge_inherit_uid(
                                        [e[2] for e in take], gs=gs))
        if carrier_entry[0] == 'dep':
            deployed[carrier_entry[1]] = new_carrier
        elif carrier_entry[0] == 'bench':
            bench[carrier_entry[1]] = new_carrier
        else:
            # 溢出表索引可能已被本级素材摘除位移,按对象身份重定位
            j = next(k for k, s in enumerate(overflow) if s is carrier)
            overflow[j] = new_carrier
        # 溢出归位:合成腾出的空槽优先承接(merge_simulate 溢出件腾槽归位同款)
        still: list[BenchSlot] = []
        for s in list(overflow):
            if bench_place(bench, s) is None:
                still.append(s)
        overflow[:] = still
        # 恒成立不变量:场上同名同星 ≤1(merge_simulate 出参断言同源)
        dep_keys = [e[3] for e in
                    [('dep', i, d, _entry_ident(d))
                     for i, d in enumerate(deployed) if d is not None]
                    if e[3] is not None and e[3][0]]
        if len(dep_keys) != len(set(dep_keys)):
            raise AssertionError(
                f'merge_step_once 不变量违例:场上同名同星 >1({dep_keys})')
        return (cid, new_star)
    return None


# ============================================================ 链内工作池与写分支


def _select_write(gs: GameState, rand: bool) -> Callable[..., None]:
    """链写通道选择:rand=True(采样链)或状态容器未锚定(开局初始值窗口)→ write_logic_rand(未锚定期链落账 = 未验证推算,首观察静默覆盖);锚定后按形参(rand=False → write_logic)。
    直构状态容器视同未锚定;全部写选择点必经本口,禁散写 write_logic_rand if rand 形态。
    """
    return anchor_aware_write(gs, rand)


def _slot_sig(slots: list) -> list:
    """槽表值签名(变更检测用;判「该域是否需要落一行」,与
    cw_effect_inventory._slot_sig 同构——签名只驱动落行,不承载语义)。"""
    out = []
    for x in (slots or []):
        if x is None:
            out.append(None)
            continue
        ident = _entry_ident(x)
        out.append(None if ident is None else (str(getattr(x, 'kind', 'unit')
                                                   or 'unit'),) + ident
                        + (tuple(_entry_equips(x)),))
    return out


def _dep_sig(deployed: list) -> list:
    """deployed 下标表值签名(变更检测用;None 洞原样)。"""
    out = []
    for d in (deployed or []):
        out.append(None if d is None
                   else (str(d.char_id), int(d.star or 1),
                         tuple(d.equips or ())))
    return out


@dataclass
class _WorkPool:
    """链内工作池:gs 现帧派生的三域工作副本(bench 槽表 + 上阵定长 10 下标工作表)+ 构建时签名。"""

    bench: list[BenchSlot | None]
    dep: list[Unit | None]
    ovf: list[BenchSlot]
    orig_view: BenchView
    orig_dep_view: object = None
    bench_sig: list = field(default_factory=list)
    dep_sig: list = field(default_factory=list)
    #: 构建时溢出位身份('' = 溢出位空;状态容器只存身份串不存星级,链内星级
    #: 经 ovf_star 形参递归传递,观察来源按 1 兜底)
    ovf_name: str = ''


def _build_pool(gs: GameState,
                ovf_star: int | None) -> _WorkPool | None:
    """gs 现帧 → 工作池(回调子链会写 gs,升星判断前必须重建——回调补齐的第三只就在新帧里)。
    bench 未观察 = 无池(返回 None),调用方跳过合成。
    溢出星级:链内溢出单位含链记星级;观察来源的溢出卡星级缺读按 1 兜底。
    """
    orig_view = gs.bench.value
    if orig_view is None:
        return None
    pool = _WorkPool(bench=list(orig_view.slots),
                     dep=deployed_indexed_of_view(gs.deployed.value),
                     ovf=[], orig_view=orig_view,
                     orig_dep_view=gs.deployed.value)
    card = str(gs.overflow_card.value or '')
    if card in BENCH_ITEM_NAMES:
        # 占席道具用身份槽件(道具与角色同款溢出语义),禁造 Unit 假身份进合成素材组;
        # 类别查映射单一源 cw_investments.BENCH_ITEM_KINDS
        pool.ovf.append(BenchSlot(kind=BENCH_ITEM_KINDS[card], item=card))
    elif card:
        pool.ovf.append(BenchSlot(kind='unit', unit=Unit(
            char_id=card, star=int(ovf_star) if ovf_star is not None else 1)))
    pool.ovf_name = card
    pool.bench_sig = _slot_sig(pool.bench)
    pool.dep_sig = _dep_sig(pool.dep)
    return pool


def _overflow_occupied(gs: GameState) -> bool:
    """溢出位占用判定:身份非空,或告警在场而身份未识别(True ∧ '' =
    有卡未识别,字段注释口径)——两种形态都视为占位,第二次溢出禁猜空位。"""
    return bool(gs.overflow_card.value) or gs.overflow_warning.value is True


def _write_merge_step(gs: GameState, pool: _WorkPool, *, rand: bool,
                      sig: ChannelSig, producer: str, evidence: str) -> None:
    """单级合成后的字段写(受影响域各落一行,签名比对判「是否需要落行」)。
    载体在场上 = bench + deployed 两行;溢出位腾空 → overflow 两字段成对清写。"""
    write = _select_write(gs, rand)
    if _slot_sig(pool.bench) != pool.bench_sig:
        write(gs.bench, bench_view_of_working(pool.bench, pool.orig_view),
              produced_by=producer, evidence=evidence, sig=sig)
    if _dep_sig(pool.dep) != pool.dep_sig:
        write(gs.deployed,
              deployed_view_of_indexed(pool.dep, pool.orig_dep_view),
              produced_by=producer, evidence=evidence, sig=sig)
    if pool.ovf_name and not pool.ovf:
        # 溢出件被合成消费/腾槽归位 → 溢出位腾空,两字段成对清写(与落位写对称)
        write(gs.overflow_warning, False, produced_by=producer,
              evidence=evidence, sig=sig)
        write(gs.overflow_card, '', produced_by=producer, evidence=evidence,
              sig=sig)
    elif pool.ovf and not pool.ovf_name:
        # 理论不可达(溢出位只能经落位写产生);保守写身份防账面漂移
        u = pool.ovf[0].unit
        if u is not None:
            write(gs.overflow_card, str(u.char_id), produced_by=producer,
                  evidence=evidence, sig=sig)


class _ChainAcc:
    """链内递归帧共享累计器(效果名/合成级数/写步编号/升星事实)。
    facts = 每级合并的产物身份 (角色名, 新星级),合并升星触发发放采集用,进程内瞬态不入状态容器;
    触发检查由顶层 gain_character 收尾统一发火——链递归中途 gs 写未收束,顶层发火保一致。"""

    def __init__(self) -> None:
        self.effects: list[str] = []
        self.merges: int = 0
        self.step: int = 0
        self.facts: list[tuple[str, int]] = []


def _gain_character_core(gs: GameState, name: str, star: int, *, rand: bool,
                         sig: ChannelSig, evidence: str, producer: str,
                         enter: bool, ovf_star: int | None,
                         acc: _ChainAcc, uid: int | None = None
                         ) -> GainOutcome:
    """gain_character 递归核。帧内链固定时序:落位(仅 enter 帧)→ 回调 → 单级升星判断 → 产物递归。
    产物递归 enter=False:产物已在载体位,不再落位。"""
    placed_flag = False
    landing = 'skipped'
    if enter:
        if gs.bench.value is None:
            # bench 未观察(None):生产开局即种观察值不可达;直构/sim 域仍可 None →
            # 拒落零写,不发出缺陷(真值归首观察覆盖)
            return GainOutcome(placed=False, landing='skipped',
                               merge_levels=acc.merges,
                               effects=tuple(acc.effects),
                               detail='bench_unobserved')
        pool = _build_pool(gs, ovf_star)
        assert pool is not None   # bench 已判非 None,构建恒有池
        write = _select_write(gs, rand)
        # uid = 环境发放链注入的实例号(仅两处赠卡发放传入;商店购入/观察重建缺省 None)
        slot = BenchSlot(kind='unit',
                         unit=Unit(char_id=name, star=star, uid=uid))
        if bench_place(pool.bench, slot) is not None:
            write(gs.bench, bench_view_of_working(pool.bench,
                                                  pool.orig_view),
                  produced_by=producer, evidence=f'{evidence}#place',
                  sig=sig)
            placed_flag = True
            landing = 'bench'
        elif _overflow_occupied(gs):
            # 溢出位已被占(链内第二次溢出):游戏行为未实证,零写 + 留存证据禁猜
            _emit_defect(field_name='overflow_card',
                         expected='溢出位空(可落第二次溢出)',
                         actual=f'溢出位已被占(card={gs.overflow_card.value!r},'
                                f'warning={gs.overflow_warning.value})',
                         evidence=evidence, sig=sig,
                         kind=DEFECT_OVERFLOW_TAKEN)
            return GainOutcome(placed=False, landing='skipped',
                               merge_levels=acc.merges,
                               effects=tuple(acc.effects),
                               detail='overflow_slot_taken')
        else:
            # 席满 → 溢出落位:两字段各一行、同 evidence 同 sig 同组;星级不入状态容器
            # (只有身份串),链内经 ovf_star 传给升星判断
            pool.ovf.append(slot)
            write(gs.overflow_warning, True, produced_by=producer,
                  evidence=f'{evidence}#place', sig=sig)
            write(gs.overflow_card, name, produced_by=producer,
                  evidence=f'{evidence}#place', sig=sig)
            placed_flag = True
            landing = 'overflow'
            ovf_star = star
    # 回调先于升星判断:回调可能补齐第三只同名同星(升星产物也触发回调)
    acc.effects.extend(on_character_gained(gs, name, star, rand=rand,
                                           sig=sig))
    # 升星判断(单级;回调子链已写 gs,必须重建工作池再判)
    pool = _build_pool(gs, ovf_star)
    if pool is not None:
        product = merge_step_once(pool.bench, pool.dep, pool.ovf, gs=gs)
        if product is not None:
            acc.merges += 1
            acc.step += 1
            acc.facts.append(product)   # 升星事实(合并升星触发发放采集)
            _write_merge_step(gs, pool, rand=rand, sig=sig,
                              producer=producer,
                              evidence=f'{evidence}#merge{acc.step}')
            new_ovf_star = (int(pool.ovf[0].unit.star)
                            if pool.ovf and pool.ovf[0].unit is not None
                            else None)
            # 升星产物重进获得角色(回调 → 升星判断 → …;无三连即终止)
            _gain_character_core(gs, product[0], product[1], rand=rand,
                                 sig=sig, evidence=evidence,
                                 producer=producer, enter=False,
                                 ovf_star=new_ovf_star, acc=acc)
    return GainOutcome(placed=placed_flag, landing=landing,
                       merge_levels=acc.merges,
                       effects=tuple(acc.effects), detail='')


# ============================================================ 三原语


def gain_invest_env(gs: GameState, session: object, env_name: str, *,
                    rand: bool, sig: ChannelSig,
                    rng: random.Random | None = None,
                    producer: str = GAIN_CHAIN_PRODUCER) -> GainOutcome:
    """获得投资环境(链原语)。时序:无效载荷拒绝(归一后名为空/'?' = 零写 + 留存证据 PICK_INVEST_INVALID_PAYLOAD)→ 注册 active_env → 效果账本登记(best-effort,失败 log 不阻塞)→ 触发 on_env_gained。
    session=None = 登记分支跳过、字段写照常;rng = 环境随机支采样注入,透传 on_env_gained。
    零防重闸:有效载荷无条件注册 + 无条件触发(投资环境不会第二次给相同牌,同一环境重复上报只可能是代码 bug);字段写/回调效果分支异常上抛。
    """
    canon = normalize_invest_name(str(env_name or ''))
    if not canon or canon == '?':
        _emit_defect(field_name='active_env',
                     expected='有效投资环境名',
                     actual=f'无效载荷:{env_name!r}',
                     evidence='gain_invest_env', sig=sig,
                     kind=PICK_INVEST_INVALID_PAYLOAD)
        return GainOutcome(placed=False, landing='skipped', merge_levels=0,
                           effects=(), detail='invalid_payload')
    write = _select_write(gs, rand)
    write(gs.active_env, canon, produced_by=producer,
          evidence=f'gain_invest_env:{canon}', sig=sig)
    # env 注册即整表落全量节点序列(修饰规则唯一计算点 = resolve_plane_node_seqs,
    # 序列由卡面 desc 确定可算,write_logic 非采样);同局先策略改写后选环境时本写
    # 整表覆盖策略改写(后写赢),双改写叠加零特判;live/sim 同走本链单点覆盖两边
    gs.write_logic(gs.node_seq_by_plane,
                   resolve_plane_node_seqs(canon),
                   produced_by=producer, evidence='node_seq:env', sig=sig)
    if session is not None:
        try:
            register_portal_from_env(session, env_name)
        except Exception as e:  # noqa: BLE001  登记分支 best-effort
            log.warning(f'[cw-gain] portal 登记分支失败(不阻塞):{env_name} {e}')
            _emit_defect(field_name='active_env', expected='portal 登记成功',
                         actual=f'登记分支异常:{e}',
                         evidence=f'gain_invest_env:{env_name}', sig=sig,
                         kind=DEFECT_PORTAL_REGISTER)
    effects = on_env_gained(gs, session, env_name, rand=rand, sig=sig,
                            rng=rng)
    return GainOutcome(placed=True, landing='skipped', merge_levels=0,
                       effects=effects, detail='')


def gain_character(gs: GameState, name: str, star: int, *, rand: bool,
                   sig: ChannelSig, evidence: str,
                   producer: str, uid: int | None = None) -> GainOutcome:
    """获得角色(链固定时序):落位(备战空槽 → bench_place;席满 → 溢出落位写 overflow 两字段;溢出位被占 → 零写留存证据;bench 未观察 = 拒落零写)
    → on_character_gained 回调 → 单级 3 合 1 升星判断(池 = 备战 ∪ 上阵 ∪ 溢出)→ 升星产物递归重进本原语 → 合并升星触发发放收尾(best-effort,异常 log 不阻塞)。链内写共享入口 sig,evidence 加 #place/#mergeN 后缀区分。
    uid = 落位单位的实例号(缺省 None;现役仅环境发放链两处发放刻注入,其余调用点零传 = 单位天然无实例号);溢出善后(腾位/卖牌)不归链——链只如实记账。
    """
    acc = _ChainAcc()
    outcome = _gain_character_core(gs, name, star, rand=rand, sig=sig,
                                   evidence=evidence, producer=producer,
                                   enter=True, ovf_star=None, acc=acc,
                                   uid=uid)
    if acc.facts:
        # 合并升星触发发放(事件携带事实,无 done 一次性标志位);kernel 反向禁模块级
        # import(cw_env_grants 依赖本模块),函数内惰性取防环
        try:
            from sr_od.application.currency_war.kernel.cw_env_grants import (
                check_env_merge_grants,
            )
            check_env_merge_grants(gs, tuple(acc.facts), sig=sig)
        except Exception as e:  # noqa: BLE001  触发分支失败不阻塞(留 log)
            log.warning(f'[cw-gain] 合并升星触发发放分支失败(不阻塞):'
                        f'{acc.facts} {e}')
        # 星星相印合成金:链递归中途 gs 写未收束,故在顶层收尾与相邻两条合成发放
        # 一并发火;函数内自门 sim 装配(live 零写),异常不阻塞链主分支
        try:
            check_strategy_star_merge_gold(gs, tuple(acc.facts), sig=sig,
                                           producer=producer)
        except Exception as e:  # noqa: BLE001  触发分支失败不阻塞(留 log)
            log.warning(f'[cw-gain] 合成金发放分支失败(不阻塞):'
                        f'{acc.facts} {e}')
        # 砂里淘金合成发放:与上方两条效果条目同区顶层发火(递归中途 gs 写未收束);
        # 函数内自门 sim 装配(live 零写),异常不阻塞链主分支
        try:
            check_strategy_merge_grants(gs, tuple(acc.facts), sig=sig)
        except Exception as e:  # noqa: BLE001  触发分支失败不阻塞(留 log)
            log.warning(f'[cw-gain] 策略卡合成发放分支失败(不阻塞):'
                        f'{acc.facts} {e}')
    return outcome


def _equip_gain_conversion_hit(gs: GameState,
                               item: str) -> tuple[str, str] | None:
    """装备获得转换命中判定:持卡 ∩ 转换登记表 ∧ item 属该卡登记源 → (目标名, 卡名);不持卡/未持转换卡/非登记源 = None(零副作用零写零 rng)。
    源形两态:类别词 str = EQUIPMENTS 查类别相等判,名单集 tuple = 成员判;未知名一律不转换(EQUIPMENTS 早退)。
    分派序 = 名单集行 > 类别词行,同优先级内持卡序首中;转换 = 确定事件零 rng;单事件单转换(不重入),目标域分支选型不在本判定件。"""
    held = gs.active_strategies.value
    if not held:
        return None
    eq = _CW.equipments.get(item)
    if eq is None:
        return None
    broad_hit: tuple[str, str] | None = None
    for card in held:
        spec = STRATEGY_EQUIP_GAIN_CONVERSIONS.get(card)
        if spec is None:
            continue
        src = spec[0]
        if isinstance(src, tuple):
            if item in src:
                return spec[1], card
        elif eq.category == src and broad_hit is None:
            broad_hit = (spec[1], card)
    return broad_hit


def equip_gain_conversion_target(gs: GameState, item: str) -> str | None:
    """装备获得转换预测判定(公开只读面,零写零 rng):持卡 ∧ item 属登记源类别 → 转换目标名,否则 None。
    薄转调 _equip_gain_conversion_hit,判定单一源,禁第二份判定表达式。"""
    hit = _equip_gain_conversion_hit(gs, item)
    return None if hit is None else hit[0]


def gain_equipment(gs: GameState, item: str, *, rand: bool,
                   sig: ChannelSig, evidence: str,
                   producer: str) -> GainOutcome:
    """获得装备:equips 追加入栏(栏未观察 = 拒落零写,detail = 'equips_unobserved')→ on_equipment_gained 回调 → 尾段刃锻特权获得计数钩子(record_forge_privilege_gain)。装备无升星判断,出参 merge_levels 恒 0。
    顶段转换拦截(在栏未观察早退之前,直构域持卡也转换):持登记卡 ∧ item 命中登记源 → 不入栏、按目标域两分支发放(零 rng),detail = converted:<卡名>,evidence 前缀 equip_gain_converted:。
    目标 ∈ BENCH_ITEM_NAMES → 转发 gain_bench_item;∉ → 名字替换后落原插入路径(含 on_equipment_gained 以替换名分派);直落不重查守卫 = 单事件单转换。live 零写(实机转换由游戏自算)。"""
    conv = _equip_gain_conversion_hit(gs, item)
    if conv is not None:
        target, card = conv
        if target in BENCH_ITEM_NAMES:
            placed = gain_bench_item(gs, target, rand=False, sig=sig,
                                     evidence=f'equip_gain_converted:{evidence}',
                                     producer=producer)
            return GainOutcome(placed=placed, landing='skipped',
                               merge_levels=0, effects=(),
                               detail=f'converted:{card}')
        inv = gs.equips.value
        if inv is None:
            # equips 未观察:转换发生在入栏前,拒落零写,不回退写原装备入栏
            return GainOutcome(placed=False, landing='skipped',
                               merge_levels=0, effects=(),
                               detail='equips_unobserved')
        write = _select_write(gs, rand=False)
        write(gs.equips, list(inv) + [target], produced_by=producer,
              evidence=f'equip_gain_converted:{evidence}#equip', sig=sig)
        effects = on_equipment_gained(gs, target, rand=False, sig=sig)
        # 刃锻特权化获得计数(锻冶专家):转换目标净新增入栏 = 「获得」1 件,
        # 计数随本分支写通道(rand=False);占席道具分支不达本尾段天然不计
        record_forge_privilege_gain(gs, write=write, sig=sig,
                                    producer=producer)
        return GainOutcome(placed=True, landing='skipped', merge_levels=0,
                           effects=effects, detail=f'converted:{card}')
    inv = gs.equips.value
    if inv is None:
        # equips 未观察(None):生产开局即种观察值不可达;直构/sim 域仍可 None →
        # 拒落零写,不发出缺陷(真值归首观察覆盖)
        return GainOutcome(placed=False, landing='skipped', merge_levels=0,
                           effects=(), detail='equips_unobserved')
    write = _select_write(gs, rand)
    write(gs.equips, list(inv) + [item], produced_by=producer,
          evidence=f'{evidence}#equip', sig=sig)
    effects = on_equipment_gained(gs, item, rand=rand, sig=sig)
    # 刃锻特权化获得计数(锻冶专家,回调之后):每净新增入栏 1 件计数 +1,
    # 达整 10 倍数充能(机制单一源 = cw_effect_inventory.record_forge_privilege_gain);
    # 拒落早退分支不达本尾段,零计数
    record_forge_privilege_gain(gs, write=write, sig=sig, producer=producer)
    return GainOutcome(placed=True, landing='skipped', merge_levels=0,
                       effects=effects, detail='')


def gain_bench_item(gs: GameState, item: str, *, rand: bool,
                    sig: ChannelSig, evidence: str,
                    producer: str = GAIN_CHAIN_PRODUCER) -> bool:
    """获得占席道具(公开发放口):落位语义全部复用 _place_bench_item(备战空槽 → 席满溢出落位 → 溢出位被占零写留存证据),返回是否落位(备战槽或溢出位)。
    rand=False = 确定发放;producer 缺省 = 链缺省署名。
    """
    return _place_bench_item(gs, item, rand=rand, evidence=evidence,
                             sig=sig, producer=producer)


def queue_delayed_invest_offer(gs: GameState, name: str, *,
                               sig: ChannelSig,
                               producer: str = GAIN_CHAIN_PRODUCER
                               ) -> tuple[str, ...]:
    """策略延时 offer 入队原语(策略卡「N个节点后一次定品质三选一」登记写端):查 STRATEGY_DELAYED_OFFERS 登记行,逐条目追加 (卡名, delay_nodes) 到 gs.pending_strategy_offers,
    返回效果串元组 strategy_offer_scheduled:<品质>@<节拍>(每登记条目一枚,登记序)。登记 = 确定事件零采样,写通道仍经 _select_write(未锚定期自动随机态)。
    到点呈现消费不在本原语(归 sim);到点选中的卡若自身带登记行,经获得链 on_strategy_gained 重进本原语再入队;未登记卡调用 = KeyError 响亮(直调误用禁静默)。"""
    legs = STRATEGY_DELAYED_OFFERS[name]
    queued = tuple(gs.pending_strategy_offers.value or ()) \
        + tuple((name, int(leg.delay_nodes)) for leg in legs)
    write = _select_write(gs, rand=False)
    write(gs.pending_strategy_offers, queued, produced_by=producer,
          evidence=f'queue_delayed_invest_offer:{name}', sig=sig)
    return tuple(f'strategy_offer_scheduled:{leg.offer_quality}'
                 f'@{leg.delay_nodes}' for leg in legs)


def queue_delayed_strategy_grant(gs: GameState, name: str, *,
                                 sig: ChannelSig,
                                 producer: str = GAIN_CHAIN_PRODUCER) -> list[str]:
    """策略延时发放入队原语(策略卡「N个节点后获得发放物」登记写端;与 offer 族独立:本族到点产出 = 状态副本发放写入):查 STRATEGY_DELAYED_GRANTS,追加 (卡名, delay_nodes) 到 gs.pending_strategy_grants,
    返回效果串列表 strategy_grant_scheduled:<发放物段>@<节拍>。发放物段:确定行 = 登记物名;随机 choice-set 行 = 封闭集竖线连接(如 红钻|蓝钻);随机类别池行 = 随机<类别>(类别池)。
    登记 = 确定事件零采样,写通道仍经 _select_write;到点发放消费 = discharge_due_strategy_grants(仅 sim 调用);未登记卡调用 = KeyError 响亮。"""
    grant = STRATEGY_DELAYED_GRANTS[name]
    # delay_nodes 标量/元组双形(元组 = 逐节点错峰多节拍),逐节拍各入队一条,
    # 单次 write 回写整批
    delay = grant.delay_nodes
    beats: tuple[int, ...] = delay if isinstance(delay, tuple) \
        else (int(delay),)
    queued = tuple(gs.pending_strategy_grants.value or ()) \
        + tuple((name, int(b)) for b in beats)
    write = _select_write(gs, rand=False)
    write(gs.pending_strategy_grants, queued, produced_by=producer,
          evidence=f'strategy_grant_queue:{name}', sig=sig)
    # Python 3.11 不支持嵌套同引号 f-string,发放物段先取段再拼串
    # (三选一:确定 item / choice-set 竖线连接 / 类别池行池标记)
    item_seg = (grant.item
                or '|'.join(grant.item_choices)
                or f'随机{grant.item_category}(类别池)')
    return [f'strategy_grant_scheduled:{item_seg}'
            f'@{b}' for b in beats]


#: 策略卡条件发放写端署名(写端 = 本模块 check_strategy_conditional_grants,tick 位发放)
_CONDITIONAL_PRODUCER: str = 'strategy_conditional_grant'


def check_strategy_conditional_grants(gs: GameState) -> None:
    """策略卡条件发放检查(节点边界 tick 调用,advanced 位闸,同节点重放零重复检查):遍历持卡 ∩ STRATEGY_CONDITIONAL_GRANTS,跳过已落一次性标志位(strategy_conditional_done)。
    条件 = 角色池(备战 ∪ 上阵 ∪ 溢出)内最大同名单位数 ≥ 阈值(升星产物计 1)→ gain_equipment 发放(rand=False);发放成功(placed)才落一次性标志位。
    拒落域不落标志位(池现值维持达标时后续 tick 重试自愈);bench 未观察 = 池不可评估整个条目跳过;同名计数回落不回滚已发放(标志位 = 「首次」语义)。"""
    view = gs.bench.value
    if view is None:
        return
    counts: dict[str, int] = {}
    for slot in view.slots:
        if slot is not None and slot.kind == 'unit' \
                and slot.unit is not None:
            counts[slot.unit.char_id] = counts.get(slot.unit.char_id, 0) + 1
    for u in deployed_indexed_of_view(gs.deployed.value):
        if u is not None:
            counts[u.char_id] = counts.get(u.char_id, 0) + 1
    ovf = str(gs.overflow_card.value or '')
    if ovf and ovf not in BENCH_ITEM_NAMES:
        counts[ovf] = counts.get(ovf, 0) + 1
    done = tuple(gs.strategy_conditional_done.value or ())
    for name in gs.active_strategies.value or ():
        spec = STRATEGY_CONDITIONAL_GRANTS.get(name)
        if spec is None or name in done:
            continue
        if max(counts.values(), default=0) < spec.threshold_same_name:
            continue
        sig = _bridge_sig(gs)
        evidence = f'strategy_conditional_grant:{name}'
        out = gain_equipment(gs, spec.item, rand=False, sig=sig,
                             evidence=evidence,
                             producer=_CONDITIONAL_PRODUCER)
        if out.placed:
            # 登记事实直写(write_logic 非随机态面;发放与封账同 evidence 同 sig 同组)
            gs.write_logic(gs.strategy_conditional_done, done + (name,),
                           produced_by=_CONDITIONAL_PRODUCER,
                           evidence=evidence, sig=sig)
            done = done + (name,)


#: 策略卡战后触发发放写端署名(写端 = 本模块 check_strategy_battle_grants,sim 结算位发放)
_BATTLE_GRANT_PRODUCER: str = 'strategy_battle_grant'


def check_strategy_battle_grants(gs: GameState, node_kind: str,
                                 sig: ChannelSig) -> tuple[tuple[str, str], ...]:
    """策略卡战后触发发放检查(遭遇节点战斗结算后获得占席道具;唯一调用点 = sim 结算写入,live 零写):
    node_kind != 'encounter' → 空;逐持卡查 STRATEGY_ENCOUNTER_BATTLE_GRANTS(表外卡跳过,多卡同持各自独立)→ 逐道具 gain_bench_item 确定发放(rand=False,evidence strategy_post_battle#<卡名>)。
    无 done 一次性标志位:每次遭遇节点战斗后都发(可重复),防重归调用方节点键守卫;返回实际发放的 (卡名, 道具名) 序列。
    """
    if node_kind != 'encounter':
        return ()
    granted: list[tuple[str, str]] = []
    for name in gs.active_strategies.value or ():
        items = STRATEGY_ENCOUNTER_BATTLE_GRANTS.get(name)
        if not items:
            continue
        for item in items:
            if gain_bench_item(gs, item, rand=False, sig=sig,
                               evidence=f'strategy_post_battle#{name}',
                               producer=_BATTLE_GRANT_PRODUCER):
                granted.append((name, item))
    return tuple(granted)


#: 胜利结算条件金的计数单位(卡面直读「每有一个佩佩」;与招财狗等其他名单一致性归测试锁)
_WIN_GOLD_COUNT_UNIT: str = '佩佩'


def check_strategy_win_gold_grants(gs: GameState, *, won: bool,
                                   hp_delta: int) -> int:
    """策略卡胜利结算条件金检查(战斗胜利后若未损血,每有一个佩佩提供金币;唯一调用点 = sim 结算写入,live 零写):持卡 ∩ STRATEGY_WIN_GOLD_GRANTS 为空 / not won / hp_delta != 0 → 0。
    数合并池(备战 ∪ 上阵 ∪ 溢出)内身份 == _WIN_GOLD_COUNT_UNIT 的单位数 n(不折星,2星佩佩 = 1个;未观察域计 0),返回 n × 表值。
    hp_delta 判据必须与 won 并列:扑满败局 won=False ∧ hp_delta=0 存在,单查 hp_delta==0 会误发;纯读零写,返回金数、写面归调用方(无 sig 入参);无 done 标志位,每战斗结算重查。
    """
    held = [n for n in (gs.active_strategies.value or ())
            if n in STRATEGY_WIN_GOLD_GRANTS]
    if not held or not won or hp_delta != 0:
        return 0
    n = 0
    bench = gs.bench.value
    if bench is not None:
        for slot in bench.slots:
            if slot is not None and slot.kind == 'unit' \
                    and slot.unit is not None \
                    and str(slot.unit.char_id) == _WIN_GOLD_COUNT_UNIT:
                n += 1
    for u in deployed_indexed_of_view(gs.deployed.value):
        if u is not None and str(u.char_id) == _WIN_GOLD_COUNT_UNIT:
            n += 1
    if str(gs.overflow_card.value or '') == _WIN_GOLD_COUNT_UNIT:
        n += 1
    return n * sum(STRATEGY_WIN_GOLD_GRANTS[name] for name in held)


#: 策略卡完美通关穿戴写端署名(写端 = 本模块 check_strategy_kechuan_wear_grants,sim 结算位发放)
_KECHUAN_WEAR_PRODUCER: str = 'strategy_kechuan_wear_grant'

#: 佩佩客串穿戴/离场对象身份(卡面直读;与 _WIN_GOLD_COUNT_UNIT 同名,禁第二字面量)
_KECHUAN_UNIT_IDENTITY: str = _WIN_GOLD_COUNT_UNIT


def _kechuan_owned_uids(gs: GameState) -> frozenset[int]:
    """本卡在场佩佩 uid 集 = 离场倒计时队列 pending_kechuan_leaves 的 uid 全集(队列只登记本卡发放个体,他卡佩佩零入队)。
    2★ 合成产物承继 uid 后仍命中(卡文不区分星级)。"""
    return frozenset(int(uid) for uid, _rem in
                     tuple(gs.pending_kechuan_leaves.value or ()))


def _kechuan_wear_picks(u: Unit | None, held: list[str],
                        owned: frozenset[int],
                        eq_rng: random.Random) -> list[str] | None:
    """单只穿戴采样:非目标单位返回 None;目标 = uid ∈ 本卡集 ∧ 身份 == 佩佩;逐持卡逐档采样(同形卡按名去重,叠加持卡不可达)。"""
    if u is None or u.uid is None or int(u.uid) not in owned \
            or str(u.char_id) != _KECHUAN_UNIT_IDENTITY:
        return None
    picks: list[str] = []
    for name in held:
        category, count = STRATEGY_KECHUAN_WEAR_GRANTS[name]
        for _ in range(count):
            picks.append(roll_random_equip(eq_rng, category))
    return picks


def check_strategy_kechuan_wear_grants(gs: GameState, *, won: bool,
                                       hp_delta: int, sig: ChannelSig,
                                       rng: random.Random | None = None,
                                       ) -> tuple[str, ...]:
    """策略卡完美通关穿戴检查(每完美通关一个战斗节点,佩佩穿戴一件进阶装备;仅 sim 结算写入调用,live 零写):持卡 ∩ STRATEGY_KECHUAN_WEAR_GRANTS 为空 / not won / hp_delta != 0 → 空返回。
    本卡在场佩佩集(_kechuan_owned_uids ∩ 备战 ∪ 上阵;溢出位无 uid 不辖)为空 → 跳写;bench/deployed 逐域未观察 → 该域跳写互不阻塞;逐只 roll_random_equip 采样 1 件直写 Unit.equips append——不走 gain_equipment(穿戴旁路转换拦截,持好运来局穿戴件不转换)。
    含 rng:sim 传独立子流键(装备采样专用,禁复用主流实例);无 done 一次性标志位,每完美通关重查(可重复)。
    """
    held = [n for n in (gs.active_strategies.value or ())
            if n in STRATEGY_KECHUAN_WEAR_GRANTS]
    if not held or not won or hp_delta != 0:
        return ()
    owned = _kechuan_owned_uids(gs)
    if not owned:
        return ()
    # 池空防御归本函数(roll_random_equip 纯采样零防御面):类别池随注册表传导,
    # 池空属数据面事故,log 留证零写
    for name in held:
        if not equips_by_category(STRATEGY_KECHUAN_WEAR_GRANTS[name][0]):
            log.warning(f'[cw-gain] 随机装备类别池空(注册表漂移?):'
                        f'{name} category='
                        f'{STRATEGY_KECHUAN_WEAR_GRANTS[name][0]!r}')
            return ()
    eq_rng = rng if rng is not None else random.Random()
    write = _select_write(gs, True)   # 采样链随机态,单一收束
    effects: list[str] = []
    # 备战域:逐槽穿戴,frozen replace 新构造,有变更才写
    bench_v = gs.bench.value
    if bench_v is not None:
        new_slots: list = []
        bench_dirty = False
        for slot in bench_v.slots:
            u = slot.unit if (slot is not None
                              and slot.kind == 'unit') else None
            picks = _kechuan_wear_picks(u, held, owned, eq_rng)
            if picks is None:
                new_slots.append(slot)
                continue
            bench_dirty = True
            new_slots.append(replace(
                slot, unit=replace(u, equips=[*u.equips, *picks])))
            for item in picks:
                effects.append(f'kechuan_wear:{item}(uid={int(u.uid)})')
        if bench_dirty:
            write(gs.bench,
                  BenchView(slots=new_slots, capacity=bench_v.capacity),
                  produced_by=_KECHUAN_WEAR_PRODUCER,
                  evidence='strategy_kechuan_wear#bench', sig=sig)
    # 上阵域:两排同构(域级未观察 None = 跳过不辖)
    dep_v = gs.deployed.value
    if dep_v is not None:
        new_front: list = []
        new_back: list = []
        dep_dirty = False
        for u in dep_v.front_slots:
            picks = _kechuan_wear_picks(u, held, owned, eq_rng)
            if picks is None:
                new_front.append(u)
                continue
            dep_dirty = True
            new_front.append(replace(u, equips=[*u.equips, *picks]))
            for item in picks:
                effects.append(f'kechuan_wear:{item}(uid={int(u.uid)})')
        for u in dep_v.back_slots:
            picks = _kechuan_wear_picks(u, held, owned, eq_rng)
            if picks is None:
                new_back.append(u)
                continue
            dep_dirty = True
            new_back.append(replace(u, equips=[*u.equips, *picks]))
            for item in picks:
                effects.append(f'kechuan_wear:{item}(uid={int(u.uid)})')
        if dep_dirty:
            write(gs.deployed,
                  DeployedView(front_slots=new_front, back_slots=new_back),
                  produced_by=_KECHUAN_WEAR_PRODUCER,
                  evidence='strategy_kechuan_wear#deployed', sig=sig)
    return tuple(effects)


def check_strategy_star_merge_gold(
        gs: GameState, star_merge_events: tuple[tuple[str, int], ...], *,
        sig: ChannelSig, producer: str) -> None:
    """合成 3 星事件条件金发放(「每次合成3星角色时,获得金币」触发器;调用点 = 买牌上报发火段 + 获得链顶层收尾):star_merge_events = (角色名, 合成后星级) 元组序列;事件空 / to_star==3 事件计数 0 → 零动作。
    发放量 = 3 星事件数 × gold_per_3star_merge(账本 ON_MERGE ∧ ECONOMY 过滤,无命中零动作;级联一次调用只计一个 3 星事件);零 rng,多卡同持各自独立。
    sim 后端未装配(live)或 gold 现值 None → 零写跳过(无 done 标志位,下个合成事件自动重查);金写 = gs.observe 独立 evidence 笔,带 sim:engine: 命名空间。
    """
    if not star_merge_events:
        return
    count = sum(1 for _name, new_star in star_merge_events
                if int(new_star) == 3)
    if count <= 0:
        return
    total = 0
    for e in gs.effects.entries:
        if e.spec.trigger is not TriggerKind.ON_MERGE \
                or e.spec.category is not EffectKind.ECONOMY:
            continue
        n = int(getattr(e.spec.payload, 'gold_per_3star_merge', 0) or 0)
        if n > 0:
            total += n * count
    if total <= 0:
        return
    # kernel → sim 判据经 cw_sim_ports 函数内惰性 import(模块级反向即环);live 未装配早退 = 零写
    from sr_od.application.currency_war.sim.cw_sim_ports import (
        sim_backend_installed,
    )
    if not sim_backend_installed():
        return
    g = gs.gold.value
    if g is None:
        return
    from sr_od.application.currency_war.sim.cw_sim_base import sim_evidence
    gs.observe(gs.gold, int(g) + total,
               evidence=sim_evidence(f'strategy_star_merge_gold:{count}'),
               sig=ChannelSig(family='obs',
                              actor='StrategyStarMergeGoldGrant',
                              mode='synthesized',
                              group_id=f'strategy:star-merge-gold:{producer}'))


def check_strategy_merge_grants(gs: GameState,
                                facts: tuple[tuple[str, int], ...], *,
                                sig: ChannelSig) -> tuple[str, ...]:
    """策略卡合并升星触发发放检查(注册表 = ``cw_investments.STRATEGY_MERGE_GRANTS``):
    判据 = 合成后星级 == 表星级 且费用匹配;判据角色名空串 = 通配任意,非空 = 事件角色名须同名。
    live(sim 未装配)零写——实机发放由游戏自发,星级观察覆盖;返回命中效果串,空 = 零发放。
    """
    if not facts:
        return ()
    held = [n for n in (gs.active_strategies.value or ())
            if n in STRATEGY_MERGE_GRANTS]
    if not held:
        return ()
    hits: list[str] = []
    for cid, new_star in facts:
        for card in held:
            (want_star, want_cost,
             judge_char, _reward) = STRATEGY_MERGE_GRANTS[card]
            if int(new_star) != want_star:
                continue
            ch = _CW.get_char(cid)
            if ch is None or ch.cost != want_cost:
                continue
            if judge_char != '' and cid != judge_char:
                continue   # 具名判据行:事件角色名须同名(空串 = 通配)
            hits.append(card)
            break  # 同一事件同卡只发一次(多卡同持各判各发)
    if not hits:
        return ()
    # kernel → sim 判据经 cw_sim_ports 函数内惰性 import(模块级反向即环);live 未装配早退 = 零写
    from sr_od.application.currency_war.sim.cw_sim_ports import (
        sim_backend_installed,
    )
    if not sim_backend_installed():
        return ()
    effects: list[str] = []
    for card in hits:
        reward = STRATEGY_MERGE_GRANTS[card][3]
        evidence = f'strategy_merge_grant:{card}'
        gain_character(gs, reward, 1, rand=False, sig=sig,
                       evidence=evidence, producer=GAIN_CHAIN_PRODUCER)
        effects.append(evidence)
    return tuple(effects)


#: 策略卡首购经验写端署名(写端 = 本模块 check_strategy_first_buy_xp_grants,买牌上报尾段发放)
_FIRST_BUY_XP_PRODUCER: str = 'strategy_first_buy_xp_grant'


def check_strategy_first_buy_xp_grants(gs: GameState, *, cost: int,
                                       sig: ChannelSig) -> int:
    """策略卡首购经验检查(「获得本投资策略后，首次购买1/2/3/4/5费角色时，获得2/3/5/7/11点经验值」):
    XP 量查表(值下标 = 费用−1),一次性标志位 ``first_buy_xp#<cost>`` 封账;一击多买 k>1 同桶单发。
    一次性标志位写必须先于状态副本写(调换 = 双发窗口);live 零写,实机经验由游戏侧自发入账。
    """
    held = [n for n in (gs.active_strategies.value or ())
            if n in STRATEGY_FIRST_BUY_XP_GRANTS]
    if not held:
        return 0
    if not 1 <= cost <= 5:
        log.info('[cw-gain] 首购经验费用桶域外(零发放留证): cost=%s', cost)
        return 0
    done = tuple(gs.strategy_conditional_done.value or ())
    latch_key = f'first_buy_xp#{cost}'
    if latch_key in done:
        return 0
    amount = sum(STRATEGY_FIRST_BUY_XP_GRANTS[n][cost - 1] for n in held)
    # 一次性标志位写必须先于状态副本写(调换 = 双发窗口,见 docstring 失败语义)
    gs.write_logic(gs.strategy_conditional_done, done + (latch_key,),
                   produced_by=_FIRST_BUY_XP_PRODUCER,
                   evidence=latch_key, sig=sig)
    # kernel → sim 判据经 cw_sim_ports 函数内惰性 import(模块级反向即环);live 未装配 = 零写
    from sr_od.application.currency_war.sim.cw_sim_ports import (
        sim_backend_installed,
    )
    if sim_backend_installed():
        from sr_od.application.currency_war.kernel.cw_game_state import (
            settle_xp_observe,
        )
        from sr_od.application.currency_war.sim.cw_sim_base import (
            obs_sig,
            sim_evidence,
        )
        settle_xp_observe(gs, amount, sig=obs_sig(group_id='sim:xp'),
                          evidence=sim_evidence(f'xp:first_buy:{cost}'))
    return amount


def check_strategy_empty_equip_xp(gs: GameState) -> int:
    """策略卡空仓经验检查(「进入新节点时，如果物品栏和备战席没有任何装备(消耗品除外)，则获得N经验值」):
    消耗品判据 = 统一口 ``is_consumable``(道具注册表类别「消耗品」),消耗品不算装备、跳过;
    策略集/物品栏/备战席任一未观察返回 0。两本注册表都没有的名字 = 读链漂移,告警按装备计零发放。
    纯读零写零 rng;live 不评估本条件(备战席单位穿戴无观察通道),返回多卡求和 XP。
    """
    strategies = gs.active_strategies.value
    equips = gs.equips.value
    bench = gs.bench.value
    if strategies is None or equips is None or bench is None:
        return 0
    held = [n for n in strategies if n in STRATEGY_EMPTY_EQUIP_XP_GRANTS]
    if not held:
        return 0
    for name in equips:
        if _CW.is_consumable(name):
            continue
        if _CW.get_equip_or_item(name) is None:
            log.warning('[cw-gain] 空仓经验物品栏名字不在装备/道具注册表'
                        '(读链漂移?,按装备计零发放): %r', name)
        return 0
    for slot in bench.slots:
        if slot.kind == 'unit' and slot.unit is not None \
                and slot.unit.equips:
            return 0
    return sum(STRATEGY_EMPTY_EQUIP_XP_GRANTS[n] for n in held)


def check_strategy_bench_count_xp(gs: GameState) -> int:
    """策略卡备战席计数经验检查(「节点开始时，如果备战席角色小于等于4名，则获得3经验」):
    计数 = len(bench_units_of),仅 kind='unit' 槽计入;表行 = (op, threshold, xp),返回多卡累加 XP。
    策略集/备战席任一未观察返回 0——bench 未观察须显式拦截,沿 bench_units_of 的空席缺省 [] 会误判「席空 ≤4 恒成立」。
    """
    strategies = gs.active_strategies.value
    bench = gs.bench.value
    if strategies is None or bench is None:
        return 0
    held = [n for n in strategies if n in STRATEGY_BENCH_COUNT_XP_GRANTS]
    if not held:
        return 0
    count = len(bench_units_of(gs))
    total = 0
    for n in held:
        op, threshold, xp = STRATEGY_BENCH_COUNT_XP_GRANTS[n]
        if (op == 'le' and count <= threshold) or \
                (op == 'ge' and count >= threshold):
            total += xp
    return total


# ============================================================ 开源节流条件息顶满(tick 捕获→窗口消费对)
# tick 闸滚位前捕获置数 → sim 节点窗开消费读清(两函数同文件内聚);
# 条件判定单一源 = cw_economy.strategy_interest_floor


def capture_strategy_interest_topup(gs: GameState, *,
                                    frame: str = '') -> None:
    """开源节流条件息顶满捕获:条件判定 = ``cw_economy.strategy_interest_floor``,结果经效果账本
    「开源节流」条目 INTEREST_TOPUP 计数置数(覆盖写非自增,自增会把单拍值放大成错发)。
    调用位必须在 roll_prev_node_spent 之前——滚位后读恒 False 使顶满恒发;frame 仅入日志作节点标识。"""
    floor = strategy_interest_floor(gs)
    spec = STRATEGY_EFFECTS.get('开源节流')
    if spec is not None:
        gs.effects.set_counter(spec.id, CounterKey.INTEREST_TOPUP, floor)
    if floor > 0:
        log.info('[cw-gain] 开源节流息顶满捕获 floor=%s @%s', floor, frame)


def consume_strategy_interest_topup(gs: GameState) -> int:
    """开源节流条件息顶满消费:读 INTEREST_TOPUP 载体 → 立即清零 → 返回 floor 值交收入 floor 参(round_start_income 息分量下限;条目不在场读 0)。
    settle_node_boundary_gold 生产接入落地时须同读+清本载体传 floor 参,禁在其接入调用点现读
    strategy_interest_floor 顶替——live 接入调用点在 tick 滚位之后,现读恒 False。"""
    spec = STRATEGY_EFFECTS.get('开源节流')
    if spec is None:
        return 0
    floor = gs.effects.counter(spec.id, CounterKey.INTEREST_TOPUP)
    gs.effects.set_counter(spec.id, CounterKey.INTEREST_TOPUP, 0)
    return floor


def check_strategy_bench_leave_gold(
        gs: GameState) -> list[tuple[int, str, int]]:
    """策略卡备战席条件离场金检查(「进入新节点时，备战席的1星【花火】/【火花】会留下2/4金币并去别处找乐子」),
    返回离场计划 [(槽位序, 角色名, 离场金), ...]:槽位序 = ``BenchView.slots`` 0 基列表下标(slots[i] = 物理槽 i+1),
    取值时机 = 判定刻快照,消费端须在同一节点窗内定位置空,跨窗复用无效。纯读零写零 rng,live 不评估。
    """
    strategies = gs.active_strategies.value
    bench = gs.bench.value
    if strategies is None or bench is None:
        return []
    rows = {row for name in set(strategies)
            for row in STRATEGY_BENCH_LEAVE_GOLD_GRANTS.get(name, ())}
    if not rows:
        return []
    plan: list[tuple[int, str, int]] = []
    for idx, slot in enumerate(bench.slots):
        if slot is None or slot.kind != 'unit' or slot.unit is None:
            continue
        for name, star, gold in rows:
            if slot.unit.char_id == name \
                    and int(slot.unit.star or 1) == star:
                plan.append((idx, name, gold))
    return plan


def check_strategy_equip_count_xp(gs: GameState) -> int:
    """策略卡装备计数经验检查(「每拥有一件【白昼装备】以及其原型装备，在进入新节点时就获得1点经验」):
    计数 = ``DAYLIGHT_EQUIP_XP_NAME_SET`` 四源持有件数(前排已穿 + 后排已穿 + 备战席已穿 + 装备库存),
    字段未观察 = 该源跳过不猜;返回 = 件数 × 持卡各行值合计。live 不评估本条件。
    """
    strategies = gs.active_strategies.value
    if strategies is None:
        return 0
    held = [n for n in strategies if n in STRATEGY_EQUIP_COUNT_XP_GRANTS]
    if not held:
        return 0
    names = DAYLIGHT_EQUIP_XP_NAME_SET
    count = 0
    for units in deployed_rows_of(gs):
        for u in units:
            count += sum(1 for e in (u.equips or []) if e in names)
    view = gs.bench.value
    if view is not None:
        for s in view.slots:
            if s is not None and s.kind == 'unit' and s.unit is not None:
                count += sum(1 for e in (s.unit.equips or []) if e in names)
    inv = gs.equips.value
    if inv is not None:
        count += sum(1 for e in inv if e in names)
    return count * sum(STRATEGY_EQUIP_COUNT_XP_GRANTS[n] for n in held)


#: 策略卡购买翻星写端署名(写端 = 买牌上报尾段落一次性标志位刻)
BUY_STAR_FLIP_PRODUCER: str = 'strategy_buy_star_flip_grant'


def _buy_star_flip_armed(gs: GameState, *, star: int,
                         cost: int) -> tuple[str, ...]:
    """购买翻星 armed 卡名集派生:过滤 = 未落一次性标志位 ∧ 购买费用匹配 ∧ 购买星级 < 表目标星级。
    仅限翻转谓词 check_strategy_buy_star_flip 消费——置一次性标志位消耗集无星级轴,禁误共用本函数。"""
    held = [n for n in (gs.active_strategies.value or ())
            if n in STRATEGY_BUY_STAR_FLIP_GRANTS]
    if not held:
        return ()
    done = tuple(gs.strategy_conditional_done.value or ())
    armed: list[str] = []
    for card in held:
        if card in done:
            continue
        want_costs, want_star = STRATEGY_BUY_STAR_FLIP_GRANTS[card]
        if int(cost) not in want_costs or int(star) >= want_star:
            continue
        armed.append(card)
    return tuple(armed)


def check_strategy_buy_star_flip(gs: GameState, *, name: str, star: int,
                                 cost: int, sig: ChannelSig) -> bool:
    """策略卡购买翻星检查(「你购买的下1个4费角色将立刻升到2星」):纯谓词零写零 rng,
    一次性封账归 mark_strategy_buy_star_flip_consumed;armed 条件 = 未落一次性标志位 ∧ 费用匹配 ∧ 购买星级 < 目标。
    name/sig 为透传位现役不消费;翻星时序先于合成级联。
    """
    return bool(_buy_star_flip_armed(gs, star=star, cost=cost))


def mark_strategy_buy_star_flip_consumed(gs: GameState, *, cost: int,
                                         sig: ChannelSig) -> tuple[str, ...]:
    """购买翻星一次性封账:消耗集 = 未落一次性标志位 ∧ 购买费用匹配,无星级轴——「下1个4费角色」
    指下一次购买事件、与其星级无关(已 2★ 4 费购买翻转 no-op 照常消耗);与 ``_buy_star_flip_armed`` 分轴勿合一。
    evidence = ``strategy_buy_star_flip:<卡名>``(多卡同拍「+」连接);返回置标志卡名元组。
    """
    done_pre = tuple(gs.strategy_conditional_done.value or ())
    held = [n for n in (gs.active_strategies.value or ())
            if n in STRATEGY_BUY_STAR_FLIP_GRANTS]
    consumable = tuple(
        n for n in held
        if n not in done_pre
        and int(cost) in STRATEGY_BUY_STAR_FLIP_GRANTS[n][0])
    if not consumable:
        return ()
    gs.write_logic(gs.strategy_conditional_done, done_pre + consumable,
                   produced_by=BUY_STAR_FLIP_PRODUCER,
                   evidence='strategy_buy_star_flip:'
                            + '+'.join(consumable),
                   sig=sig)
    return consumable


#: 策略卡到级发放写端署名;公开常量:决策函数纯判定零写,金/一次性标志位两笔写归
#: 调用方,sim 需跨模块引用本署名
LEVEL_GRANT_PRODUCER: str = 'strategy_level_grant'


def check_strategy_level_grants(gs: GameState) -> tuple[str, int] | None:
    """策略卡到级条件发放决策(成长基金):纯读零写零 rng,返回待发放 (规范卡名, 金额) 或 None,
    金 + done 两笔写归调用方执行(live 零接入,金面禁直写)。等级取状态容器现值——拿卡时已 ≥ 目标级同发;
    等级或金未观察返回 None 不封账,值到位后下次检查自动重查。
    """
    done = tuple(gs.strategy_conditional_done.value or ())
    for name in gs.active_strategies.value or ():
        eff = STRATEGY_ECONOMY.get(name)
        if eff is None or eff.gold_at_level_target <= 0:
            continue
        if name in done:
            continue
        level = gs.level.value
        gold = gs.gold.value
        if level is None or gold is None:
            continue
        if int(level) < eff.gold_at_level_target:
            continue
        return (name, int(eff.gold_at_level))
    return None


#: 策略卡等级装备发放写端署名(写端 = 本模块 check_strategy_level_equip_grants,
#: 两笔写均函数内直写,无跨模块引用面故模块私有)
_LEVEL_EQUIP_PRODUCER: str = 'strategy_level_equip_grant'


def check_strategy_level_equip_grants(gs: GameState,
                                      sig: ChannelSig) -> str | None:
    """策略卡等级条件装备发放触发检查(钻石商人):函数内直写——达标发放 ``gain_equipment(rand=False)``
    并同窗落 done 一次性标志位,拒落不封账返回 None 后续自动重试;返回装备名或 None。
    返回装备名供调用方决定是否调宝钻回调(sim 专用,live 刻意忽略返回值);sig 传 logic 族。
    """
    done = tuple(gs.strategy_conditional_done.value or ())
    for name in gs.active_strategies.value or ():
        spec = STRATEGY_LEVEL_GRANTS.get(name)
        if spec is None or name in done:
            continue
        level = gs.level.value
        equips = gs.equips.value
        if level is None or equips is None:
            continue
        if int(level) < spec.level_target:
            continue
        evidence = f'strategy_level_grant:{name}'
        out = gain_equipment(gs, spec.item, rand=False, sig=sig,
                             evidence=evidence,
                             producer=_LEVEL_EQUIP_PRODUCER)
        if not out.placed:
            return None
        # 登记事实直写(发放与封账同 evidence 同 sig 同组,相邻原子)
        gs.write_logic(gs.strategy_conditional_done, done + (name,),
                       produced_by=_LEVEL_EQUIP_PRODUCER,
                       evidence=evidence, sig=sig)
        return spec.item
    return None


#: 策略卡损血档位触发发放写端署名(写端 = 本模块 check_strategy_hp_loss_grants,sim 结算位发放)
_HP_LOSS_GRANT_PRODUCER: str = 'strategy_conditional_grant'


def check_strategy_hp_loss_grants(gs: GameState, hp_lost: int, *,
                                  logic_sig: ChannelSig,
                                  rng: random.Random | None = None,
                                  producer: str = _HP_LOSS_GRANT_PRODUCER,
                                  ) -> tuple[int, list[str]]:
    """策略卡损血档位触发发放检查(「每损失20点小队生命值,获得5金币和1个随机简易装备」,保险):
    周期型无 done 标志——损血按当前局全程累计(余数结转,发放刻取模),未持卡期间损血不入账;防重归调用方节点键幂等守卫。
    返回 (金, 发放装备名表);含 rng,rng 形参缺省回退自掷属猜测口径,正式消费由 sim 传流键。
    """
    spec = STRATEGY_HP_LOSS_GRANTS.get('保险')
    if hp_lost <= 0 or spec is None \
            or '保险' not in (gs.active_strategies.value or ()):
        return 0, []
    threshold, gold_each, equip_cat, equip_cnt = spec
    nd = gs.node.value
    frame = f'p{nd.plane}r{nd.round_num}' if nd is not None else ''
    accum = int(gs.strategy_hp_loss_accum.value or 0) + int(hp_lost)
    gs.write_logic(gs.strategy_hp_loss_accum, accum,
                   produced_by=producer,
                   evidence=f'strategy_hp_loss:accum:{frame}',
                   sig=logic_sig)
    buckets = accum // threshold
    if buckets <= 0:
        return 0, []
    # 发放刻取模回写(同 sig 同窗相邻写;余数跨战结转 = 累积器承载)
    gs.write_logic(gs.strategy_hp_loss_accum, accum % threshold,
                   produced_by=producer,
                   evidence=f'strategy_hp_loss:accum:{frame}',
                   sig=logic_sig)
    gold = buckets * gold_each
    from sr_od.application.currency_war.sim.cw_sim_base import (
        obs_sig,
        sim_evidence,
    )
    gs.observe(gs.gold, int(gs.gold.value or 0) + gold,
               evidence=sim_evidence(f'strategy_hp_loss:{frame}'),
               sig=obs_sig(group_id='sim:strategy'))
    granted: list[str] = []
    pool = equips_by_category(equip_cat)
    if not pool:
        log.warning(f'[cw-gain] 随机装备类别池空(注册表漂移?):'
                    f'保险 category={equip_cat!r}')
        return gold, granted
    eq_rng = rng if rng is not None else random.Random()
    for _ in range(buckets * equip_cnt):
        name = eq_rng.choice(pool)
        gain_equipment(gs, name, rand=True, sig=logic_sig,
                       evidence=f'strategy_hp_loss:{name}',
                       producer=producer)
        granted.append(name)
    return gold, granted


#: 策略卡死亡救援写端署名(写端 = 本模块 take_strategy_death_save);显式传给
#: grant_xp:其缺省词根 'EffectLedgerBridge:成功经验' 系节点窗桥语义,救援 XP 非桥产物
_DEATH_SAVE_PRODUCER: str = 'strategy_death_save'


def take_strategy_death_save(gs: GameState, *,
                             logic_sig: ChannelSig,
                             ) -> tuple[int, int, int] | None:
    """策略卡死亡救援触发检查(「我方小队生命值将降低至0时，免疫这次伤害并将生命值变为40点，并获得30点经验和80金币」,藏一手):
    救援一次性,每局仅首次致死触发;命中落一次性标志位并写 hp/经验/金,返回载荷三元组(hp/经验/金),否则返回 None。
    仅致死预判成立才进本函数;与全局保底独立叠加——不触 apply_hp_outcome、保底位零翻转,保底保留给后续致死。
    """
    spec = STRATEGY_DEATH_SAVE_GRANTS.get('藏一手')
    if spec is None \
            or '藏一手' not in (gs.active_strategies.value or ()) \
            or bool(gs.strategy_death_save_used.value) \
            or gs.hp.value is None:
        return None
    _hp, xp, gold = spec
    nd = gs.node.value
    frame = f'p{nd.plane}r{nd.round_num}' if nd is not None else ''
    gs.write_logic(gs.strategy_death_save_used, True,
                   produced_by=_DEATH_SAVE_PRODUCER,
                   evidence=f'strategy_death_save:latch:{frame}',
                   sig=logic_sig)
    from sr_od.application.currency_war.sim.cw_sim_base import (
        obs_sig,
        sim_evidence,
    )
    gs.observe(gs.hp, _hp,
               evidence=sim_evidence(f'strategy_death_save:hp:{frame}'),
               sig=obs_sig(group_id='sim:strategy'))
    grant_xp(gs, xp, sig=logic_sig,
             evidence=f'strategy_death_save:xp:{frame}',
             produced_by=_DEATH_SAVE_PRODUCER)
    gs.observe(gs.gold, int(gs.gold.value or 0) + gold,
               evidence=sim_evidence(f'strategy_death_save:gold:{frame}'),
               sig=obs_sig(group_id='sim:strategy'))
    return spec


#: 策略卡首领战后发放写端署名(写端 = 本模块 check_strategy_boss_battle_grants,sim 结算位发放)
_BOSS_BATTLE_GRANT_PRODUCER: str = 'strategy_boss_battle_grant'


def check_strategy_boss_battle_grants(gs: GameState, node_kind: str,
                                      sig: ChannelSig,
                                      rng: random.Random | None = None,
                                      ) -> tuple[str, ...]:
    """策略卡首领战后随机装备发放检查(「首领战后,获得1件随机简易装备」,枪在手):node_kind != 'boss' 返回 ()。
    无 done 标志,每次 boss 战斗后都发,败局存活也发(死亡局已在调用方出局);防重归调用方节点键幂等守卫。
    含 rng:rng 形参缺省回退自掷属猜测口径,正式消费由 sim 传流键;返回实际发放装备名序列。
    """
    if node_kind != 'boss':
        return ()
    granted: list[str] = []
    for name in gs.active_strategies.value or ():
        spec = STRATEGY_BOSS_BATTLE_GRANTS.get(name)
        if spec is None:
            continue
        category, count = spec
        # 池空哨归本函数(roll_random_equip 纯采样零防御面,取池与采样器同源)
        pool = equips_by_category(category)
        if not pool:
            log.warning(f'[cw-gain] 随机装备类别池空(注册表漂移?):'
                        f'{name} category={category!r}')
            continue
        eq_rng = rng if rng is not None else random.Random()
        for _ in range(count):
            equip = roll_random_equip(eq_rng, category)
            gain_equipment(gs, equip, rand=True, sig=sig,
                           evidence=f'strategy_boss_battle#{name}',
                           producer=_BOSS_BATTLE_GRANT_PRODUCER)
            granted.append(equip)
    return tuple(granted)


#: 策略卡首领完成固定集发放写端署名(写端 = 本模块 check_strategy_boss_completion_grants)
_BOSS_COMPLETION_GRANT_PRODUCER: str = 'strategy_boss_completion_grant'


def check_strategy_boss_completion_grants(gs: GameState, node_kind: str,
                                          sig: ChannelSig,
                                          producer: str =
                                          _BOSS_COMPLETION_GRANT_PRODUCER,
                                          ) -> None:
    """策略卡首领节点完成固定集发放检查(「下个首领节点后，获得所有类型的简易装备各1个」,武器批发商):
    卡面「下个」= 恰一次,done 一次性标志位函数内自管(幂等守卫只防同战斗重放,不防下一场 boss)。
    逐件 ``gain_equipment(rand=False)`` 确定发放零 rng;全部 placed 才落标志,拒落不落标志后续重试。"""
    if node_kind != 'boss':
        return
    done = tuple(gs.strategy_conditional_done.value or ())
    for name in gs.active_strategies.value or ():
        spec = STRATEGY_BOSS_COMPLETION_GRANTS.get(name)
        if spec is None or name in done:
            continue
        evidence = f'strategy_boss_completion#{name}'
        all_placed = True
        for item in spec.items:
            out = gain_equipment(gs, item, rand=False, sig=sig,
                                 evidence=evidence, producer=producer)
            if not out.placed:
                all_placed = False
        if all_placed:
            gs.write_logic(gs.strategy_conditional_done, done + (name,),
                           produced_by=producer, evidence=evidence, sig=sig)
            done = done + (name,)


_BOSS_CLEAR_GOLD_LATCH_SIG: ChannelSig = ChannelSig(
    family='logic_action', actor='StrategyBossClearGold', mode='compute',
    group_id='sim:strategy')
"""搜打撤 boss 通关价值金条目一次性标志位写笔的渠道签名(kernel 内构 logic_action
族):金笔走 observe(obs 族)与一次性标志位写笔走 write_logic(logic 族)渠道族
互斥,调用方传入的 sim 结算段 obs 族签名复用进一次性标志位写首笔即炸渠道族
校验,故一次性标志位写笔内构(内构先例 = cw_env_grants._GRANT_SIG/_DIAMOND_SIG;
group_id 与金笔同 'sim:strategy' 组——obs/logic 共用组名 = 结算段
在役惯例,同窗两笔组对齐)。"""


def board_bench_char_value_sum(gs: GameState) -> int:
    """场上+备战席全体角色价值合计(搜打撤「所有角色价值」求和;唯一消费点 = ``check_strategy_boss_clear_gold``):
    价值口径 = ``sell_refund`` 现星卖出回金(游戏对「角色价值」的呈现 = 详情面板「+N 出售」卖价);
    域 = deployed 前/后排 + bench unit 槽(占位件与空槽排除,穿戴装备不计入)。仅挂 sim 结算点,禁误用进 live 读链。"""
    front, back = deployed_rows_of(gs)
    units = front + back + bench_units_of(gs)
    return sum(sell_refund(int(u.star), bench_char_cost(u, gs))
               for u in units)


def check_strategy_boss_clear_gold(gs: GameState, sig: ChannelSig) -> None:
    """策略卡首领通关价值金触发检查(「通关下一个首领节点后，获得等同于场上和备战席所有角色价值的金币」,搜打撤):
    「通关」= won 且 kind=='boss' 归调用方守卫;done 标志防跨 boss 重复,调用方节点键幂等守卫防同战斗重放。
    金量 = ``board_bench_char_value_sum``;0 值照发——金笔 +0 与 done 置位照写,0 值短路不落标志会让后继 boss 重触发。"""
    done = tuple(gs.strategy_conditional_done.value or ())
    node = gs.node.value
    # 金笔 evidence 必须带 sim_evidence 前缀:失配抑制按 evidence 前缀判定,无前缀时
    # 「observe 覆盖 logic 写金」的结构可达态(战斗前购买 logic 写金 → boss 胜局仅本
    # 条目收入)会误落生产缺陷台账;函数内惰性 import 防环
    from sr_od.application.currency_war.sim.cw_sim_base import sim_evidence
    evidence = (sim_evidence(f'strategy:boss_clear_value:p{node.plane}'
                             f'r{node.round_num}') if node is not None
                else sim_evidence('strategy:boss_clear_value'))
    for name in gs.active_strategies.value or ():
        if name not in STRATEGY_BOSS_CLEAR_GOLD_GRANTS or name in done:
            continue
        value = board_bench_char_value_sum(gs)
        gold_now = int(gs.gold.value or 0)
        gs.observe(gs.gold, gold_now + value, evidence=evidence, sig=sig)
        gs.write_logic(gs.strategy_conditional_done, done + (name,),
                       produced_by='strategy_boss_clear_gold',
                       evidence=evidence, sig=_BOSS_CLEAR_GOLD_LATCH_SIG)
        done = done + (name,)


def check_strategy_boss_end_heal(gs: GameState) -> int:
    """策略卡首领战结束回血检查(「首领战斗结束时回复50点小队生命值」):逐持卡取 economy.boss_end_heal_hp 求和,未持卡返回 0。
    纯读零写,写面归调用方;每次首领战结算都发(卡面无「首次」限定),防重与 kind == 'boss' 节点类型门均归调用方。
    """
    heal = 0
    for name in gs.active_strategies.value or ():
        strategy = get_strategy(name)
        if strategy is None or strategy.economy is None:
            continue
        heal += int(strategy.economy.boss_end_heal_hp)
    return heal


def check_strategy_hp_loss_gold(gs: GameState, *, opening_hp: int) -> int:
    """策略卡「获得等同于你已损失生命数量的金币」衍生金:「已损失」= opening_hp − 当前 hp(clamp ≥0),开局基线由调用方传 sim 开局模型值 hp_trail[0],负值抛 ValueError。
    逐持卡取 gold_per_hp_lost_now 为 True 的卡,各按已损血全额计入(非按卡分摊);hp 未观察(None)→ 0,回血后高于开局不产生金。
    纯读零写,写面归调用方;判据走逐卡 STRATEGY_ECONOMY 直读,误走 aggregate_economy 聚合会静默零发。
    """
    if opening_hp < 0:
        raise ValueError(
            f'开局基线负值(调用方传参错误,开局真值恒非负):{opening_hp}')
    hp_now = gs.hp.value
    if hp_now is None:
        return 0
    hp_lost = max(0, opening_hp - int(hp_now))
    if hp_lost == 0:
        return 0
    amount = 0
    for name in gs.active_strategies.value or ():
        strategy = get_strategy(name)
        if strategy is None or strategy.economy is None:
            continue
        if strategy.economy.gold_per_hp_lost_now:
            amount += hp_lost
    return amount


def check_strategy_battle_end_heal(gs: GameState) -> int:
    """策略卡战斗结束回血检查(「战斗后恢复10点小队生命值」):逐持卡取 economy.battle_end_heal_hp 求和,未持卡返回 0。
    纯读零写,写面归调用方;每次战斗结算都发,防重与 kind ∈ COMBAT_NODE_TYPES 节点类型门均归调用方。
    """
    heal = 0
    for name in gs.active_strategies.value or ():
        strategy = get_strategy(name)
        if strategy is None or strategy.economy is None:
            continue
        heal += int(strategy.economy.battle_end_heal_hp)
    return heal


def check_strategy_bond_battle_grants(gs: GameState,
                                      sig: ChannelSig,
                                      producer: str = GAIN_CHAIN_PRODUCER,
                                      ) -> bool:
    """策略卡羁绊条件战后发放的武装拍:逐持卡判激活羁绊数 ≥ 表载阈值(上阵行未观察按 0),达标则置武装标记 strategy_bond_battle_armed = True,返回是否武装。
    零采样;采样与发放归下一节点窗的 discharge_strategy_bond_battle_grants(发放时点 = 卡面「进入节点时获得」)。
    败局存活也武装,死亡局由调用方提前出局;防重归调用方节点键幂等守卫;武装标记为单 bool,同族第二张卡入表双持须改逐卡武装态并补发放拍阈值复核。
    """
    held = [n for n in gs.active_strategies.value or ()
            if n in STRATEGY_BOND_BATTLE_GRANTS]
    if not held:
        return False
    front, back = deployed_rows_of(gs)
    activated = count_activated_bonds([*front, *back])
    armed_any = False
    for name in held:
        threshold, _category, _count = STRATEGY_BOND_BATTLE_GRANTS[name]
        if activated < threshold:
            continue
        gs.write_logic(gs.strategy_bond_battle_armed, True,
                       produced_by=producer,
                       evidence=f'strategy_bond_battle#arm:{name}',
                       sig=sig)
        armed_any = True
    return armed_any


def discharge_strategy_bond_battle_grants(gs: GameState, *,
                                          rng: random.Random,
                                          sig: ChannelSig,
                                          producer: str = GAIN_CHAIN_PRODUCER,
                                          ) -> int:
    """武装拍(check_strategy_bond_battle_grants)配对的发放拍:武装标记非 True → 0(None = 未观察未武装,False = 已消费);逐持卡按表载类别取样池逐件 rng.choice 放回采样发放,窗尾把标记置 False,返回实际发放件数。
    rng 形参必填无缺省;发放拍不复核逐卡阈值(武装事实已由武装拍锚定);类别池空仅 log 防御零写。
    """
    if gs.strategy_bond_battle_armed.value is not True:
        return 0
    granted = 0
    for name in gs.active_strategies.value or ():
        spec = STRATEGY_BOND_BATTLE_GRANTS.get(name)
        if spec is None:
            continue
        _threshold, category, count = spec
        pool = equips_by_category(category)
        if not pool:
            log.warning(f'[cw-gain] 随机装备类别池空(注册表漂移?):'
                        f'{name} category={category!r}')
            continue
        for _ in range(count):
            equip = rng.choice(pool)
            gain_equipment(gs, equip, rand=True, sig=sig,
                           evidence=f'strategy_bond_battle#{name}',
                           producer=producer)
            granted += 1
    gs.write_logic(gs.strategy_bond_battle_armed, False,
                   produced_by=producer,
                   evidence='strategy_bond_battle#consume',
                   sig=sig)
    return granted


#: 策略卡羁绊档位条件发放写端署名(写端 = 本模块 check_strategy_bond_tier_grants,sim 结算位发放)
_BOND_TIER_PRODUCER: str = 'strategy_bond_tier_grant'


def check_strategy_bond_tier_grants(gs: GameState,
                                    sig: ChannelSig,
                                    producer: str = _BOND_TIER_PRODUCER,
                                    ) -> tuple[str, ...]:
    """策略卡羁绊档位条件发放(「战斗中首次激活 A/B/C 个不同的非独立羁绊后,获得具名装备」):门槛羁绊未激活 → 本卡跳过;逐持卡取激活的常规组队羁绊全集(trait_type 0/1,排除 trait_type=2 特殊羁绊),激活数达档 gain_equipment(rand=False) 具名发放。
    逐档首达一次性:'<卡名>#<档位>' ∈ strategy_bond_tier_fired 不再发;发放落位(placed)才落标志位,equips 未观察时下窗重试自愈;同拍多档按 tiers 升序逐档各发一件。
    防重归调用方 _settled_key 节点键幂等守卫;返回实际发放 evidence 串元组。
    """
    held = [n for n in gs.active_strategies.value or ()
            if n in STRATEGY_BOND_TIER_GRANTS]
    if not held:
        return ()
    fired = tuple(gs.strategy_bond_tier_fired.value or ())
    granted: list[str] = []
    for name in held:
        spec = STRATEGY_BOND_TIER_GRANTS[name]
        if achieved_tiers(spec.gate_faction,
                          _faction_count(gs, spec.gate_faction)) <= 0:
            continue
        # 「不同的非独立羁绊」判据:排除 trait_type=2 特殊羁绊(官方分类),
        # 计入 0(阵营)/1(流派)常规组队羁绊
        activated = {f for f, t in _CW.trait_by_name.items()
                     if t.trait_type in (0, 1)
                     and achieved_tiers(f, _faction_count(gs, f)) > 0}
        for tier in spec.tiers:
            if len(activated) < tier:
                continue
            latch_key = f'{name}#{tier}'
            if latch_key in fired:
                continue
            evidence = f'strategy_bond_tier:{name}@{tier}'
            out = gain_equipment(gs, spec.item, rand=False, sig=sig,
                                 evidence=evidence, producer=producer)
            if not out.placed:
                continue
            # 登记事实直写(发放与封账同 evidence 同 sig 同组;逐档单笔,同拍多档按 tiers 升序)
            gs.write_logic(gs.strategy_bond_tier_fired, fired + (latch_key,),
                           produced_by=producer, evidence=evidence, sig=sig)
            fired = fired + (latch_key,)
            granted.append(evidence)
    return tuple(granted)


#: 策略卡每节点绑定角色复制发放写端署名(写端 = 本模块 check_strategy_node_char_grants)
_NODE_CHAR_GRANT_PRODUCER: str = 'strategy_node_char_grant'

#: 持复制发放卡而绑定域无键的缺陷 kind(状态机缺口):绑定写端唯一 =
#: 获得效果体 sim 门控写(cw_gain_effects),sim 局持卡必有绑定,live 局零触发
DEFECT_STRATEGY_CHAR_BIND_MISSING: str = 'gain_chain_strategy_char_bind_missing'


def check_strategy_node_char_grants(gs: GameState, *,
                                    prev_kind: str | None,
                                    sig: ChannelSig) -> int:
    """策略卡每节点角色复制发放,两子形:①绑定形逐卡查 gs.strategy_char_grant_bindings,键缺 → DEFECT_STRATEGY_CHAR_BIND_MISSING 留证零发放。
    ①计数 n = 1 + (2 if prev_kind == 'supply' else 0)(prev_kind = 前一进入节点类型,调用方传入),复制恒 1★ rand=False;绑定记角色名身份,出售/再合成原单位不影响发放。
    ②具名形发放名数 = 表行常量,与 prev_kind 无关(禁共用①计数式,共用会在补给后继窗误发 3 名);每节点窗重查无一次性标志位,防重归调用方窗口守卫;返回合计发放名数。
    """
    bindings = dict(gs.strategy_char_grant_bindings.value or {})
    granted = 0
    for name in gs.active_strategies.value or ():
        spec = _STRATEGY_CHAR_GRANT_BINDINGS.get(name)
        if spec is None:
            continue
        bound_name = bindings.get(name)
        if not bound_name:
            _emit_defect(field_name='strategy_char_grant_bindings',
                         expected=f'{name} 的绑定角色名(获得效果体采样后'
                                  f'sim 门控写入)',
                         actual='键缺(持卡未绑定,fail-closed 零发放)',
                         evidence=f'strategy_node_char:{name}', sig=sig,
                         kind=DEFECT_STRATEGY_CHAR_BIND_MISSING)
            continue
        n = 1 + (2 if prev_kind == 'supply' else 0)
        for _ in range(n):
            gain_character(gs, bound_name, 1, rand=False, sig=sig,
                           evidence=f'strategy_node_char:{name}',
                           producer=_NODE_CHAR_GRANT_PRODUCER)
        granted += n
    # ②具名固定子形:计数恒取表行名数,不读 prev_kind——本子形卡文无「补给后」
    # 分句,共用①计数式会在补给后继窗误发 3 名
    for name in gs.active_strategies.value or ():
        spec = _STRATEGY_NODE_CHAR_GRANTS.get(name)
        if spec is None:
            continue
        char, n = spec
        for _ in range(n):
            gain_character(gs, char, 1, rand=False, sig=sig,
                           evidence=f'strategy_node_char:{name}',
                           producer=_NODE_CHAR_GRANT_PRODUCER)
        granted += n
    return granted


#: 策略卡赠礼条件双条目发放写端署名(写端 = 本模块 check_strategy_gift_grants)
_GIFT_GRANT_PRODUCER: str = 'strategy_gift_grant'

#: 赠礼条目键·羁绊人数条目(封账复合键后段;封闭集随表扩展,新条目新常量,
#: 与登记表 STRATEGY_FACTION_COUNT_GRANTS 一一对应)
STRATEGY_GIFT_LEG_FACTION_COUNT: str = 'faction_count'

#: 赠礼条目键·节点类型条目(与 STRATEGY_REWARD_NODE_GRANTS 一一对应;
#: 判定形状 = 持卡后首个 kind=='reward' 节点入窗)
STRATEGY_GIFT_LEG_NEXT_REWARD_NODE: str = 'next_reward_node'

#: 赠礼条目键·奖励节点晶矿条目(与 STRATEGY_REWARD_ORE_GRANTS 一一对应,
#: 判定形状 = 任意 kind=='reward' 节点入窗;晶矿无 placement,发放即封账不设 placed 门)
STRATEGY_GIFT_LEG_REWARD_ORE: str = 'reward_ore'

#: 赠礼条目键·位面-节点合取条目(与 STRATEGY_PLANE_BOSS_GRANTS 一一对应,
#: 判定形状 = 节点窗开时 (位面, 节点类型) 合取;一次性标志位防跨节点重复,窗口幂等守卫不互代)
STRATEGY_GIFT_LEG_P2_BOSS: str = 'p2_boss'




def check_strategy_gift_grants(gs: GameState, *, node_kind: str,
                               sig: ChannelSig) -> tuple[str, ...]:
    """迷之旅人双条目赠礼发放,零 rng 采样(徽面 rand=True 系写通道语义非采样);一次性标志位域 = strategy_grants_done,复合键 '<卡名>#<条目键>',与 strategy_conditional_done 分域。
    条目1(任意节点):激活羁绊人数 ≥ 阈值 → gain_character(rand=False),placed 才发携带装备并落标志位;装备条目 '' = 无装备,落位后直接落标志;deployed 未观察(或带装备条目而 equips 未观察)整条跳过不落标志,下窗重试自愈。
    条目2:kind=='reward' 门(「下一个奖励节点」= 首次可达评估点为下一节点入窗,非 reward 继续等待,局终无 reward 永不发放);placed 才落标志;返回实际发放 evidence 串元组。
    """
    done = tuple(gs.strategy_grants_done.value or ())
    granted: list[str] = []
    held = gs.active_strategies.value or ()
    # —— 条目1:羁绊人数条件(任意节点入窗评估)——
    for name in held:
        spec = STRATEGY_FACTION_COUNT_GRANTS.get(name)
        if spec is None:
            continue
        faction, threshold, char_name, star, equip_name = spec
        latch = f'{name}#{STRATEGY_GIFT_LEG_FACTION_COUNT}'
        if latch in done:
            continue
        deployed = gs.deployed.value
        if deployed is None:
            continue
        if equip_name and gs.equips.value is None:
            continue
        count = deployed_bond_counts(
            {u.char_id for u in deployed_indexed_of_view(deployed)
             if u is not None}).get(faction, 0)
        if count < threshold:
            continue
        evidence = f'strategy_gift:{name}#{STRATEGY_GIFT_LEG_FACTION_COUNT}'
        out = gain_character(gs, char_name, star, rand=False, sig=sig,
                             evidence=evidence,
                             producer=_GIFT_GRANT_PRODUCER)
        if not out.placed:
            continue
        if equip_name:
            # 携带装备同拍入栏(rand=True 是写通道语义非采样);徽写失败不回滚不重试——
            # equips 未观察守卫已挡唯一拒落域,重发角色换徽 = 双发面更劣
            gain_equipment(gs, equip_name, rand=True, sig=sig,
                           evidence=f'{evidence}:equip',
                           producer=_GIFT_GRANT_PRODUCER)
        # 登记事实直写(条件发放条目一次性标志位同款:发放与封账同 evidence 同 sig)
        gs.write_logic(gs.strategy_grants_done, done + (latch,),
                       produced_by=_GIFT_GRANT_PRODUCER,
                       evidence=evidence, sig=sig)
        done = done + (latch,)
        granted.append(evidence)
    # —— 条目2:节点类型条件(kind=='reward' 门控)——
    if node_kind != 'reward':
        return tuple(granted)
    for name in held:
        spec = STRATEGY_REWARD_NODE_GRANTS.get(name)
        if spec is None:
            continue
        char_name, star = spec
        latch = f'{name}#{STRATEGY_GIFT_LEG_NEXT_REWARD_NODE}'
        if latch in done:
            continue
        evidence = (f'strategy_gift:{name}'
                    f'#{STRATEGY_GIFT_LEG_NEXT_REWARD_NODE}')
        out = gain_character(gs, char_name, star, rand=False, sig=sig,
                             evidence=evidence,
                             producer=_GIFT_GRANT_PRODUCER)
        if not out.placed:
            continue
        gs.write_logic(gs.strategy_grants_done, done + (latch,),
                       produced_by=_GIFT_GRANT_PRODUCER,
                       evidence=evidence, sig=sig)
        done = done + (latch,)
        granted.append(evidence)
    return tuple(granted)


def check_strategy_bench_left_cost_xp(gs: GameState) -> int:
    """条件 XP 族第 4 形纯判定(被动收入):备战席最左单位(槽序头第一单位)的基础费用,取 Character.cost 注册值。
    未持卡 / bench 未观察 / 无单位 / cost=0(系统单位)均返回 0;纯读零写零 rng。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_leftmost_unit_of,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        STRATEGY_BENCH_LEFT_COST_XP_GRANTS,
    )
    held = gs.active_strategies.value
    if not held or not (set(held) & set(STRATEGY_BENCH_LEFT_COST_XP_GRANTS)):
        return 0
    unit = bench_leftmost_unit_of(gs)
    if unit is None:
        return 0
    return max(int(unit.char.cost), 0) if getattr(unit.char, 'cost', 0) else 0


def check_strategy_reward_ore_grants(gs: GameState, *, node_kind: str,
                                     sig: ChannelSig) -> int:
    """彩虹矿「进入新的奖励节点时获得1个晶矿」:node_kind != 'reward' → 0;一次性标志位 '<卡名>#reward_ore' ∈ strategy_grants_done → 0;未命中 → 落标志位并返回发矿数(表值)。
    零 rng 纯判定;晶矿无 placement 载体,发放即落标志位,不走 placed 门。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        STRATEGY_REWARD_ORE_GRANTS,
    )
    held = gs.active_strategies.value
    if not held:
        return 0
    total = 0
    done = set(gs.strategy_grants_done.value or ())
    newly: list[str] = []
    for name in held:
        if name not in STRATEGY_REWARD_ORE_GRANTS:
            continue
        latch = f'{name}#{STRATEGY_GIFT_LEG_REWARD_ORE}'
        if latch in done:
            continue
        newly.append(latch)
        total += STRATEGY_REWARD_ORE_GRANTS[name]
    if node_kind != 'reward':
        return 0
    if newly:
        merged = tuple(sorted(set(done) | set(newly)))
        write = _select_write(gs, False)
        write(gs.strategy_grants_done, merged,
              produced_by=GAIN_CHAIN_PRODUCER,
              evidence=f'on_strategy_gained:{"+".join(newly)}#reward_ore',
              sig=sig)
    return total


def check_strategy_plane_boss_grants(gs: GameState, *, node_pos: NodePos,
                                     sig: ChannelSig) -> str | None:
    """盗用身份「进入第二位面的首领节点时」发放检查:持卡 ∩ 表空 → None;bench 未观察 → None 不落标志位(本窗无自动重试);节点类型函数内现读场字段 node_seq_by_plane,与表值 (位面, 节点类型) 不符 → None。
    一次性标志位 '<卡名>#p2_boss' ∈ strategy_grants_done → None;达标 → gain_character(rand=False) 发放并落标志位,返回发放角色名(仅日志面)。
    零 rng;穿戴条目与【开拓者】未建模,披露键 strategy_worn_equip_unmodeled 申报,持卡局缺这两件为已知低估方向。
    """
    plane, r = int(node_pos[0]), int(node_pos[1])
    held = gs.active_strategies.value or ()
    if not (set(held) & set(STRATEGY_PLANE_BOSS_GRANTS)):
        return None
    if gs.bench.value is None:
        return None
    kind = node_sequence_of(plane, gs.node_seq_by_plane.value)[r - 1]
    done = tuple(gs.strategy_grants_done.value or ())
    granted: str | None = None
    for name in held:
        spec = STRATEGY_PLANE_BOSS_GRANTS.get(name)
        if spec is None:
            continue
        want_plane, want_kind, char_name, star = spec
        if plane != want_plane or kind != want_kind:
            continue
        latch = f'{name}#{STRATEGY_GIFT_LEG_P2_BOSS}'
        if latch in done:
            continue
        evidence = f'strategy_plane_boss#{name}'
        gain_character(gs, char_name, star, rand=False, sig=sig,
                       evidence=evidence, producer=GAIN_CHAIN_PRODUCER)
        gs.write_logic(gs.strategy_grants_done, done + (latch,),
                       produced_by=GAIN_CHAIN_PRODUCER,
                       evidence=evidence, sig=sig)
        done = done + (latch,)
        granted = char_name
    return granted


# ===== 策略卡条件节点序列改写域(注册表 = cw_investments.STRATEGY_NODE_
# ===== REWRITE_TRIGGERS,与 env 侧 ENV_NODE_REWRITE_RULES 键域互斥禁互挂)=====

def _remaining_non_boss_to_reward(
        seqs: dict[int, tuple[str, ...]], pos: NodePos,
) -> dict[int, tuple[str, ...]]:
    """改写词实现:「将本局游戏剩余的非首领节点替换为奖励节点」——当前序位之后全位面逐槽 kind != 'boss' → 'reward'(仅 boss 保留),当前位与此前槽位原样复用。
    零 rng 纯计算零写。
    """
    out: dict[int, tuple[str, ...]] = {}
    for plane in sorted(seqs):
        seq = seqs[plane]
        if plane < pos[0]:
            out[plane] = seq
            continue
        mods = list(seq)
        start = pos[1] if plane == pos[0] else 0
        for i in range(start, len(mods)):
            if mods[i] != 'boss':
                mods[i] = 'reward'
        out[plane] = tuple(mods)
    return out


#: 改写词 → 实现分派表(词表单一源):表值笔误 = 键索引 KeyError 响亮可见,
#: 不设 import 期闭集哨;词表扩员在表内扩分派,禁函数体内硬编码词分支
_NODE_REWRITE_WORD_IMPLS: dict[
    str, Callable[[dict[int, tuple[str, ...]], NodePos],
                  dict[int, tuple[str, ...]]],
] = {
    'remaining_non_boss_to_reward': _remaining_non_boss_to_reward,
}


def check_strategy_plane_start_grants(gs: GameState, *,
                                      node_pos: NodePos,
                                      sig: ChannelSig,
                                      ) -> list[str]:
    """策略卡位面开始发放:窗谓词 = 位面首节点窗(node_pos.r == 1,r 为位面内序位 1 基);持卡 ∩ 各表(item 形 STRATEGY_PLANE_START_GRANTS / 角色子形 STRATEGY_PLANE_START_CHAR_GRANTS),表外卡无条目。
    item 形按 count 逐件 gain_bench_item(rand=False) 入席;角色子形按条目 planes 过滤后 gain_character(rand=False) 入席;两分支无一次性标志位,单次由窗幂等守卫保证。
    中途拿卡不补发:登记晚于该位面开始窗 → 该窗零发放,只余后续位面窗。
    """
    held = [n for n in gs.active_strategies.value or ()
            if n in STRATEGY_PLANE_START_GRANTS]
    held_char = [n for n in gs.active_strategies.value or ()
                 if n in STRATEGY_PLANE_START_CHAR_GRANTS]
    if not held and not held_char:
        return []
    if node_pos[1] != 1:
        return []
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        gain_bench_item,
        gain_character,
    )
    steps: list[str] = []
    for name in held:
        grant = STRATEGY_PLANE_START_GRANTS[name]
        for _ in range(grant.count):
            placed = gain_bench_item(gs, grant.item, rand=False, sig=sig,
                                     evidence='plane_start_grant',
                                     producer=GAIN_CHAIN_PRODUCER)
            steps.append(
                f'plane_start_grant:{grant.item}(placed={placed})')
    plane = node_pos[0]
    for name in held_char:
        grant = STRATEGY_PLANE_START_CHAR_GRANTS[name]
        if plane not in grant.planes:
            continue
        gain_character(gs, grant.char, grant.star, rand=False, sig=sig,
                       evidence=f'plane_start_char_grant:p{plane}',
                       producer=GAIN_CHAIN_PRODUCER)
        steps.append(f'plane_start_grant:{grant.char}({grant.star}★)')
    return steps


def check_strategy_node_rewrite(gs: GameState, *, pos: NodePos,
                                gold: int,
                                ) -> dict[int, tuple[str, ...]] | None:
    """策略卡条件节点序列改写决策(「进入战斗时,若拥有180枚金币,将本局游戏剩余的非首领节点替换为奖励节点」):纯决策零写零 rng,改写字段与一次性标志位追加由调用方一拍两写;改写一局至多一次(卡名 ∈ strategy_conditional_done → None)。
    入参 gold = 轮首收入前的金现值(调用方传窗开插入位置刻现值);pos = 当前节点序位(场字段坐标系,1 基)。
    条件短路:持卡 ∩ STRATEGY_NODE_REWRITE_TRIGGERS 空 → None;触发时机 'battle_entry' 要求当前槽 kind=='battle'(仅普通战斗);gold < 门槛 → None;全过返回改写后全 dict(当前位与 boss 位不动)。
    """
    held = [n for n in gs.active_strategies.value or ()
            if n in STRATEGY_NODE_REWRITE_TRIGGERS]
    if not held:
        return None
    done = gs.strategy_conditional_done.value or ()
    seqs = gs.node_seq_by_plane.value
    kind = node_sequence_of(pos[0], seqs)[pos[1] - 1]
    for name in held:
        if name in done:
            continue
        timing, threshold, word = STRATEGY_NODE_REWRITE_TRIGGERS[name]
        if timing != 'battle_entry' or kind != 'battle':
            continue
        if gold < threshold:
            continue
        return _NODE_REWRITE_WORD_IMPLS[word](
            seqs if seqs is not None else dict(PLANE_NODE_TABLES), pos)
    return None


# ===== 晶矿开启触发发放域(注册表 = cw_investments.STRATEGY_ORE_OPEN_EFFECTS,
# ===== 与环境侧战技点契约表各建各表禁互挂)=====

#: 触发条目采样具名键(消费点唯一 = check_strategy_ore_open_effects)
_STRATEGY_ORE_OPEN_RNG_TOOL: str = 'strategy_ore_open'

#: live 识别色档('gold'|'blue'|'gray',cw_identity_obs 分类)→ sim 规范色档
#: ('金'/'蓝'/'灰'/'棱彩')归一表;'棱彩' 直通不入本表
_ORE_TIER_LIVE_TO_CANON: dict[str, str] = {
    'gold': '金', 'blue': '蓝', 'gray': '灰',
}

#: 低一档链表(棱彩→金→蓝→灰;灰 = 链底 None 零发放)。链序系推断非官方档案
#: (披露键 strategy_ore_tier_chain_inferred 常驻申报;依据 = 视觉半径带 gold~44/blue~32/gray~18 递减)
#: 未知色档不入表 = 零发放 log 留痕;链序错 = 单档少发非错发(错误方向保守)
_ORE_TIER_NEXT_DOWN: dict[str, str | None] = {
    '棱彩': '金', '金': '蓝', '蓝': '灰', '灰': None,
}

#: 授予矿状态副本写端署名(触发条目+立刻条目共用;与 collect_ore 本体写可辨)
_STRATEGY_ORE_OPEN_PRODUCER: str = 'strategy_ore_open_effects'
#: 触发条目授予矿 spheres 写 evidence 基串(一写一串 <基串>#{授予数})
_STRATEGY_ORE_OPEN_EV: str = 'strategy_ore_open_grant'
#: 立刻条目(获得时点黄金晶矿)spheres 写 evidence 基串(与触发条目分前缀可过滤)
_STRATEGY_ORE_PICK_EV: str = 'strategy_ore_pick_grant'


def _grant_ores_to_world(gs: GameState, tiers: tuple[str, ...], *,
                         sig: ChannelSig, level: int | None,
                         rng: random.Random,
                         evidence_base: str) -> int:
    """授予矿状态副本写(开启触发条目与获得链立刻条目共用,禁两实现):spheres 批尾一次性补点 + ore_rewards 附着两写,返回授予矿数 = len(tiers)。
    授予点 = (档, 序*10, 10, 10),序续接合成形坐标带(x%10==0 ∧ y==10 ∧ r==10,序 = x//10)的 max+1;禁 len 基准——批尾 spheres 是点击摘除后的非连续子集,len 基准会撞键;spheres 未观察(None)→ 直构 OreSight 起底。
    ore_rewards 逐矿 roll_ore_reward(rng, level) 后新 dict 合并一次写(禁就地改);level 为 None → 该批矿不掷内容,点击走既有缺项兜底路径。"""
    if not tiers:
        return 0
    view = gs.spheres.value
    remaining = list(view.points) if view is not None else []
    # 合成形序空间(判别式三条件与序号推导见 docstring;int 归一防浮点形变)
    seqs = [int(q[1]) // 10 for q in remaining
            if int(q[1]) % 10 == 0 and int(q[2]) == 10 and int(q[3]) == 10]
    base = max(seqs, default=0)
    granted_pts: list[tuple[str, int, int, int]] = []
    attach: dict[str, OreReward] = {}
    for j, tier in enumerate(tiers, 1):
        pt = (tier, (base + j) * 10, 10, 10)
        granted_pts.append(pt)
        if level is not None:
            attach[f'{pt[1]},{pt[2]}'] = roll_ore_reward(rng, int(level))
    points = tuple(remaining) + tuple(granted_pts)
    gs.write_logic_rand(gs.spheres, OreSight(
        count=len(points),
        colors=tuple(dict.fromkeys(p[0] for p in points)),
        points=points),
        produced_by=_STRATEGY_ORE_OPEN_PRODUCER,
        evidence=f'{evidence_base}#{len(granted_pts)}', sig=sig)
    if attach:
        merged = dict(gs.ore_rewards.value or {})
        merged.update(attach)
        gs.write_logic_rand(gs.ore_rewards, merged,
                            produced_by=_STRATEGY_ORE_OPEN_PRODUCER,
                            evidence=f'{evidence_base}_attach#{len(attach)}',
                            sig=sig)
    return len(granted_pts)


def check_strategy_ore_open_effects(gs: GameState,
                                    opened_colors: tuple[str, ...], *,
                                    sig: ChannelSig,
                                    level: int | None) -> int:
    """黄晶矿工「开启晶矿时获得低一档矿」逐开掷点(表值概率,可重复无一次性标志位);「极低概率棱彩」无数值未建模(披露键 strategy_ore_tier_down_prism_prob_unknown)。
    opened_colors 空 / 持卡 ∩ 表空 → 0;逐点色档归一(live 英文 → sim 规范域,'棱彩' 直通,未知 log 零发放)→ 链映射取低一档(链底灰跳过)→ 掷中累积;批尾 _grant_ores_to_world 一次写,返回授予矿数。
    rng 函数体内惰性 action_sampling_rng(_STRATEGY_ORE_OPEN_RNG_TOOL, None):首个满足掷点条件的点才取键,零命中流键零消耗(sim 动作序列逐位不变)。
    """
    if not opened_colors:
        return 0
    held = [normalize_invest_name(n)
            for n in (gs.active_strategies.value or ())
            if normalize_invest_name(n) in STRATEGY_ORE_OPEN_EFFECTS]
    if not held:
        return 0
    granted: list[str] = []
    roll_rng: random.Random | None = None
    for color in opened_colors:
        tier = (_ORE_TIER_LIVE_TO_CANON.get(color) if color not in
                _ORE_TIER_NEXT_DOWN else color)
        if tier is None:
            # 未知色档(live 未来新档):宁缺勿造零发放,log 留痕可辨
            log.warning(f'[cw-gain-chain] 晶矿色档不在归一表(宁缺勿造'
                        f'零发放): {color!r}')
            continue
        down = _ORE_TIER_NEXT_DOWN.get(tier)
        if down is None:
            continue   # 链底(灰)零发放
        for card in held:
            if roll_rng is None:
                # 首个满足掷点条件的点确认后才取键(无命中不消耗采样流键)
                from sr_od.application.currency_war.kernel.cw_action_report import (
                    action_sampling_rng,
                )
                roll_rng = action_sampling_rng(
                    _STRATEGY_ORE_OPEN_RNG_TOOL, None)
            if roll_rng.random() < STRATEGY_ORE_OPEN_EFFECTS[card][0]:
                granted.append(down)
    if not granted:
        return 0
    _grant_ores_to_world(gs, tuple(granted), sig=sig, level=level,
                         rng=roll_rng, evidence_base=_STRATEGY_ORE_OPEN_EV)
    return len(granted)


def check_strategy_equip_expiry(gs: GameState, *,
                                 sig: ChannelSig) -> tuple[str, ...]:
    """临时工合约「进入下个节点时,所有未使用的员工投影仪消失」:移除集 = ∪表值 ∩ gs.equips 按名过滤(不区分装备来源),返回移除集,移除写归调用方同拍;零 rng。
    一次性标志位在本函数内写入(strategy_conditional_done 共域),fire 即封与移除是否非空解耦,重放零重发。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        STRATEGY_EQUIP_EXPIRY_GRANTS,
    )
    held = gs.active_strategies.value
    if not held:
        return ()
    remove: set[str] = set()
    fired: list[str] = []
    done = set(gs.strategy_conditional_done.value or ())
    equips = set(gs.equips.value or ())
    for name in held:
        if name not in STRATEGY_EQUIP_EXPIRY_GRANTS:
            continue
        if name in done:
            continue
        fired.append(name)
        remove |= set(STRATEGY_EQUIP_EXPIRY_GRANTS[name]) & equips
    if fired:
        merged = tuple(sorted(set(done) | set(fired)))
        write = _select_write(gs, False)
        write(gs.strategy_conditional_done, merged,
              produced_by=GAIN_CHAIN_PRODUCER,
              evidence=f'strategy_equip_expiry:{"+".join(fired)}',
              sig=sig)
    return tuple(sorted(remove))


def _node_frame(gs: GameState) -> str:
    """链内 frame 字符串:「位面-轮」统一标识(如 2-3),节点未观察返回空串。"""
    _nd = gs.node.value
    return (f'{_nd.plane}-{_nd.round_num}' if _nd is not None else '')


def gain_invest_strategy(gs: GameState, session: object,
                         strategy_name: str, *, rand: bool,
                         sig: ChannelSig, rng: random.Random | None = None,
                         producer: str = GAIN_CHAIN_PRODUCER) -> GainOutcome:
    """获得投资策略:归一后名空或 '?' → 零写 + 缺陷留证;gs.active_strategies 按名去重追加,已在列表则跳写但后续分支照常(链内不设防重闸)。
    效果账本登记 best-effort(session=None 跳过,失败 log + 留证不阻塞);环境取卡发放 check_env_pick_grants(注册与登记之后、效果触发之前,所有取卡来源共同必经点);on_strategy_gained 触发效果,未收录卡安静不写;字段写分支异常上抛。
    rand=False 确定性入口,效果体采样经子链翻转 rand=True;rng 为采样注入点,缺省在 on_strategy_gained 内生成,sim 可播种。
    """
    canon = normalize_invest_name(str(strategy_name or ''))
    if not canon or canon == '?':
        _emit_defect(field_name='active_strategies',
                     expected='有效投资策略名',
                     actual=f'无效载荷:{strategy_name!r}',
                     evidence='gain_invest_strategy', sig=sig,
                     kind=PICK_INVEST_INVALID_PAYLOAD)
        return GainOutcome(placed=False, landing='skipped', merge_levels=0,
                           effects=(), detail='invalid_payload')
    # ① 注册(按名字去重追加;跳写后登记/效果分支照常)
    cur = list(gs.active_strategies.value or [])
    write = _select_write(gs, rand)
    if canon not in cur:
        write(gs.active_strategies, cur + [canon], produced_by=producer,
              evidence=f'gain_invest_strategy:{canon}', sig=sig)
    # 随机策略发放申报行(登记表 = cw_investments.STRATEGY_RANDOM_GRANTS):名单卡
    # 的获得含一次 live 不可观察的随机掷骰(active_strategies 无观察覆盖通道),
    # 申报留证一行、行为与普通卡逐位一致(fail-closed),rand 两形同产
    if canon in STRATEGY_RANDOM_GRANTS:
        _emit_defect(field_name='active_strategies',
                     expected='随机发放卷中策略名(游戏侧事实)',
                     actual=f'{canon}(获得事实;真值不可观察)',
                     evidence=f'gain_invest_strategy:{canon}', sig=sig,
                     kind=STRATEGY_GRANT_DECL)
    # ② 效果账本登记(best-effort 分支)
    if session is not None:
        try:
            _spec = STRATEGY_EFFECTS.get(canon)
            if _spec is not None:
                _key = _portal_acquired_key(gs, session)
                _frame = _node_frame(gs)
                _entry = gs.effects.register_strategy(_spec, _key)
                # 超发货币负债播值:登记帧金读数快照入条目 counters[LOST];状态容器簿记
                # 非金写,live 行为零变化;金读数 None = 计数缺省 + 缺陷留存证据禁猜测写
                if _spec.id == HYPEREMIT_SPEC_ID:
                    _gold = gs.gold.value
                    if _gold is None:
                        _emit_defect(field_name='gold',
                                     expected='登记帧金读数在场(负债额播值)',
                                     actual=f'gold={_gold!r}',
                                     evidence=f'gain_invest_strategy:{canon}',
                                     sig=sig, kind=DEFECT_LOST_GOLD_UNREAD)
                    else:
                        _entry.counters[CounterKey.LOST] = int(_gold)
                apply_effect_burst_grant(gs, _spec, frame=_frame)
                # 位面段中途拿卡的补发规则(负责人裁定):登记时当前位面已开始 → 该位面段刷新支登记拍全额补发
                # 后续位面开始事件照常;XP 支 = sim 选卡拍补发条目
                apply_effect_plane_refire_grant(gs, _spec, frame=_frame)
                _rw = apply_board_rewrite(gs, _spec, frame=_frame)
                if _rw is not None:
                    log.info('[cw-gain] 板面重写桥:%s(退款 %s/清空域 %s)',
                             _rw.rewrite, _rw.refund_gold,
                             ','.join(_rw.cleared_fields) or '无')
                log.info('[cw-gain] 效果账本登记:%s(acquired=%s)', canon,
                         _key)
        except Exception as e:  # noqa: BLE001  登记分支 best-effort
            log.warning('[cw-gain] 策略登记分支失败(不阻塞):%s %s', canon, e)
            _emit_defect(field_name='active_strategies',
                         expected='效果账本登记成功',
                         actual=f'登记分支异常:{e}',
                         evidence=f'gain_invest_strategy:{canon}', sig=sig,
                         kind=DEFECT_STRATEGY_REGISTER)
    # 环境取卡触发发放(策略大师金币分支);入参 = 注册后现读长度,同名跳写形态下现长度即含本张
    # 放在③策略效果之前:③异常发生在金入账之后,不回吞
    # 函数内 import 避环:cw_env_grants 模块级依赖本模块,提到模块级会循环导入
    from sr_od.application.currency_war.kernel.cw_env_grants import (
        check_env_pick_grants,
    )
    check_env_pick_grants(gs, len(gs.active_strategies.value or []), sig)
    # ③ 触发策略效果
    effects = on_strategy_gained(gs, canon, rand=rand, sig=sig, rng=rng)
    return GainOutcome(placed=True, landing='skipped', merge_levels=0,
                       effects=effects, detail='')


# ============================================================ 枚举回调(现役四枚举)


def _place_bench_item(gs: GameState, item: str, *, rand: bool,
                      evidence: str, sig: ChannelSig,
                      producer: str = GAIN_CHAIN_PRODUCER) -> bool:
    """占席道具(带名)落位,序同角色落位:_build_pool → bench_place → _select_write;槽件类别查 BENCH_ITEM_KINDS 映射,映射外道具名 KeyError 响亮(键缺 = 代码 bug,禁静默兜底)。
    席满 → 落溢出席并阻断进入战斗(与角色同款),身份 = 道具名,消费方按 BENCH_ITEM_NAMES 判 kind;溢出位已被占 → 零写 + 留证禁猜。
    返回是否落位(备战槽或溢出位);producer = 写端署名,缺省链缺省。"""
    if gs.bench.value is None:
        return False
    pool = _build_pool(gs, None)
    assert pool is not None   # bench 已判非 None,构建恒有池
    write = _select_write(gs, rand)
    slot = BenchSlot(kind=BENCH_ITEM_KINDS[item], item=item)
    if bench_place(pool.bench, slot) is not None:
        write(gs.bench, bench_view_of_working(pool.bench, pool.orig_view),
              produced_by=producer, evidence=f'{evidence}#place',
              sig=sig)
        return True
    if _overflow_occupied(gs):
        _emit_defect(field_name='overflow_card',
                     expected='溢出位空(可落第二次溢出)',
                     actual=f'溢出位已被占(card={gs.overflow_card.value!r},'
                            f'warning={gs.overflow_warning.value}),'
                            f'{item} 未落位',
                     evidence=evidence, sig=sig,
                     kind=DEFECT_OVERFLOW_TAKEN)
        return False
    # 席满 → 溢出落位(道具无升星语义,不进合成判断)
    write(gs.overflow_warning, True, produced_by=producer,
          evidence=f'{evidence}#place', sig=sig)
    write(gs.overflow_card, item, produced_by=producer,
          evidence=f'{evidence}#place', sig=sig)
    return True


def _unlock_experts(gs: GameState, chars: tuple[str, ...], *, rand: bool,
                    evidence: str, sig: ChannelSig) -> None:
    """专家顾问解锁入池写原语:权威状态 = gs.unlocked_experts,只增去重,重复解锁幂等。
    专家顾问初始不参与普通商店招募,解锁后经 cw_pool.unlocked_expert_copies 入池,商店即可刷出。
    解锁是确定事实非采样,rand 由调用方透传;越界名写入期经 assert_expert_names 校验炸错。
    """
    if not chars:
        return
    _CW.assert_expert_names(chars)
    current = tuple(gs.unlocked_experts.value or ())
    merged = current + tuple(c for c in chars if c not in current)
    if merged == current:
        return
    write = _select_write(gs, rand)
    write(gs.unlocked_experts, merged, produced_by=GAIN_CHAIN_PRODUCER,
          evidence=evidence, sig=sig)


def _cond_expert_presence_names(gs: GameState) -> set[str] | None:
    """环境获得时刻的在场单位名集合 = 备战席 ∪ 上阵 ∪ 溢出位(唯一消费点 = on_env_gained 条件形态支)。
    溢出位身份串可能是占席道具名(非角色),入集无害:判据按规范名直等,道具名不可能命中触发名。
    bench 未观察 → 返回 None 供调用方 fail-closed。"""
    view = gs.bench.value
    if view is None:
        return None
    names: set[str] = set()
    for slot in view.slots:
        u = bench_slot_unit(slot)
        if u is not None:
            names.add(str(u.char_id))
    for dep in deployed_indexed_of_view(gs.deployed.value):
        if dep is not None:
            names.add(str(dep.char_id))
    card = str(gs.overflow_card.value or '')
    if card:
        names.add(card)
    return names


def on_env_gained(gs: GameState, session: object, env_name: str, *,
                  rand: bool, sig: ChannelSig,
                  rng: random.Random | None = None) -> tuple[str, ...]:
    """「获得投资环境」触发型效果枚举:按环境名分派各登记表与硬编码分支,返回效果串。
    分支覆盖:advisor 送卡/专家解锁、开局替换清席、即时金、随机赠卡锁、随机支、装备/道具(即时+定时)、随机装备、词缀失效删除。
    表外环境安静不写;``rng`` 缺省回退自掷(直构/测试形态,正式调用由上报函数传入)。
    """
    _name = normalize_invest_name(env_name)
    _env = INVESTMENT_ENVS.get(_name)
    _eff = _env.economy if _env is not None else None
    if _eff is not None and _eff.gold_instant:
        write = _select_write(gs, rand)
        write(gs.gold, int(gs.gold.value or 0) + int(_eff.gold_instant),
              produced_by=GAIN_CHAIN_PRODUCER,
              evidence=f'on_env_gained:instant_gold:{_name}', sig=sig)
    if _name in ENV_REROLL_NAMES:
        # 追加随机环境型:选卡后游戏随即再随机获得一个环境;该掷骰 live 端不可观察(active_env 无观察通道)
        # → 只留申报行,选卡字段写序列与普通环境逐位一致;sim 端由 cw_sim_backend._on_invest_picked 二次入链
        _emit_defect(field_name='active_env',
                     expected='追加卷中环境名(游戏侧事实)',
                     actual=f'{_name}(选择事实;真值不可观察)',
                     evidence=f'on_env_gained:{_name}', sig=sig,
                     kind=ENV_REROLL_DECL)
    effects: list[str] = []
    # 随机赠卡锁分支(登记表白名单,放在 ENV_GIFTS 查表之前——表外环境零写径不受扰)
    # 锁随 uid 不随名:守卫匹配键 = uid,掷出的名是猜测、由 bench 首观察静默纠偏,不影响锁的拒/放对象
    # 函数内 import 避环:cw_env_grants 模块级依赖本模块
    from sr_od.application.currency_war.kernel.cw_env_grants import (
        DELAYED_OPEN_ACCEL_KEY,
        DEPLOY_LOCK_UID_KEY_PREFIX,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        effective_node_pos,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_DELAYED_ITEM_GRANTS,
        ENV_DEPLOY_LOCK_GRANTS,
    )
    from sr_od.application.currency_war.kernel.cw_node_schedule import (
        sequence_next,
    )
    _lock = ENV_DEPLOY_LOCK_GRANTS.get(_name)
    if _lock is not None:
        roll_rng = rng if rng is not None else random.Random()
        pool = grant_char_pool(gs, _lock.spec)
        if not pool:
            # 运行期池空 = 注册表漂移或全专家域未解锁(import 期已闸池非空,此处防御兜底)
            # 零写只留 log,不改状态容器不炸链
            log.warning(
                f'[cw-gain] 随机赠卡池空(注册表漂移?):'
                f'{_name} cost={_lock.spec.cost} '
                f'type_tag={_lock.spec.type_tag!r}')
        else:
            name = roll_rng.choice(pool)   # 档内均匀 v0(T-10 披露同族)
            # uid 即上场锁的匹配键:发放刻赋号,随 gain_character 落到单位上
            uid = int(gs.env_grant_uid_seq.value or 0) + 1
            gs.write_logic(gs.env_grant_uid_seq, uid,
                           produced_by=GAIN_CHAIN_PRODUCER,
                           evidence=f'on_env_gained:{_name}#uid', sig=sig)
            gain_character(gs, name, _lock.spec.star, rand=True, sig=sig,
                           evidence=f'on_env_gained:{_name}',
                           producer=GAIN_CHAIN_PRODUCER, uid=uid)
            # 解锁序位 = 获得刻生效序位沿节点日程表步进锁期步数(计数起点 = 获得节点计入)
            # 生效序位未锚定(开局段)→ 防御基准 (1,1)
            # 步进遇 None(局终方向)→ 停留最后合法值
            base = effective_node_pos(gs) or (1, 1)
            unlock = base
            for _ in range(_lock.deploy_lock_nodes):
                nxt = sequence_next(unlock, gs.node_seq_by_plane.value)
                if nxt is None:
                    break   # 局终方向无后继:停留最后合法值(T-30 同款)
                unlock = nxt
            # 落位成败与锁记录解耦:placed=False(溢出位被占零写)时锁记录照写
            gs.write_logic(gs.env_grant_deploy_locks,
                           tuple(gs.env_grant_deploy_locks.value or ())
                           + ((name, uid, unlock),),
                           produced_by=GAIN_CHAIN_PRODUCER,
                           evidence=f'env_deploy_lock:{_name}', sig=sig)
            if _lock.perfect_win_accel:
                # 完胜作用域键 = deploy_lock_uid#<uid>:完胜改写只碰本卡 uid 集
                # 别的环境的锁记录不受本卡完胜加速(卡面「将其」= 本卡赠卡,两环境共存形态可达)
                done = tuple(gs.env_grants_done.value or ())
                gs.write_logic(gs.env_grants_done,
                               done + ((_name,
                                        f'{DEPLOY_LOCK_UID_KEY_PREFIX}'
                                        f'{uid}'),),
                               produced_by=GAIN_CHAIN_PRODUCER,
                               evidence=(f'env_deploy_lock:{_name}'
                                         f'#accel_scope'), sig=sig)
            effects.append(f'env_gift_random:{name}@{_lock.spec.star}star')
            effects.append(f'env_deploy_lock:{name}'
                           f'#uid{uid}@{unlock[0]}-{unlock[1]}')
    # 延迟道具支线(登记表白名单,在 ENV_GIFTS 查表之前):倒计时件 = 战利品区浮动件非占席(实机板件实证)
    # → 纯队列登记零席位写,不碰 bench/overflow;开盒内容不建模(卡面 desc 无载)
    # 解锁位 = 获得刻生效序位沿日程表步进 open_delay_nodes 步(获得节点计入;未锚定 → (1,1);遇 None 停留最后合法值)
    _delayed = ENV_DELAYED_ITEM_GRANTS.get(_name)
    if _delayed is not None:
        base = effective_node_pos(gs) or (1, 1)
        unlock = base
        for _ in range(_delayed.open_delay_nodes):
            nxt = sequence_next(unlock, gs.node_seq_by_plane.value)
            if nxt is None:
                break   # 局终方向无后继:停留最后合法值(deploy_lock 同款)
            unlock = nxt
        write = _select_write(gs, rand)   # 与链内其余写同收束
        write(gs.pending_item_opens,
              tuple(gs.pending_item_opens.value or ())
              + ((_delayed.item, unlock),),
              produced_by=GAIN_CHAIN_PRODUCER,
              evidence=f'on_env_gained:{_name}#open_queue', sig=sig)
        if _delayed.perfect_win_accel:
            done = tuple(gs.env_grants_done.value or ())
            if (_name, DELAYED_OPEN_ACCEL_KEY) not in done:
                # 幂等:重复获得不重写(队列两条独立条目照登记,加速
                # 作用域 done 键只写一次)
                gs.write_logic(gs.env_grants_done,
                               done + ((_name, DELAYED_OPEN_ACCEL_KEY),),
                               produced_by=GAIN_CHAIN_PRODUCER,
                               evidence=f'on_env_gained:{_name}#accel_scope',
                               sig=sig)
        effects.append(f'item_open_scheduled:{_delayed.item}'
                       f'@{unlock[0]}-{unlock[1]}')
    # 词缀失效分支(敌后破坏 id 146「开局时，使一个已生成的敌人词缀失效。」,硬编码不入登记表——单卡零复用面)
    # 建模 = 删除式:从词缀名单均匀随机删 1 个、剩余整条写回;rand=True(live 选卡在开局未锚定窗,自动落随机态)
    # 删除写会触发词缀域写尾 HP 先验回调(cw_opening_hp.on_enemy_affixes_logic_write)
    if _name == ENV_AFFIX_DISABLE_ENV:
        _aff = list(gs.enemy_affixes.value or [])
        if not _aff:
            # 空状态容器边界:选卡时词缀名单空(简报失读等)→ 跳过删除,零写 + 申报行
            _emit_defect(field_name='enemy_affixes',
                         expected='词缀名单非空(可执行失效删除)',
                         actual='空状态容器(实机已失效而模型未删,偏差申报)',
                         evidence=f'on_env_gained:{_name}', sig=sig,
                         kind=ENV_AFFIX_DISABLE_EMPTY_DECL)
        else:
            # 流键分支内自解析:注入槽优先、缺省回退自掷;未命中分支不取槽,不扰他局流键
            # 函数内 import 避环:action_sampling_rng 住 cw_action_report,模块级会循环导入
            from sr_od.application.currency_war.kernel.cw_action_report import (
                action_sampling_rng,
            )
            roll_rng = action_sampling_rng(ENV_AFFIX_DISABLE_RNG_TOOL, None)
            removed = roll_rng.choice(_aff)   # 简报现值池均匀 v0(披露键 1/4)
            kept = list(_aff)
            kept.remove(removed)   # 名单无重复元素,恰删采样命中的 1 个
            write = _select_write(gs, True)
            write(gs.enemy_affixes, kept, produced_by=GAIN_CHAIN_PRODUCER,
                  evidence=f'on_env_gained:{_name}#affix_disable', sig=sig)
            effects.append(f'env_affix_disable:{removed}')
    grant = ENV_GIFTS.get(_name)
    if grant is None:
        return tuple(effects)
    if grant.advisor:
        unlock_tail = '+'.join(grant.chars_immediate)
        if grant.chars_conditional:
            # 条件形态支(首例 = 特邀专家:银狼,「获得角色触发型」族插入位置④):「首次获得」涵盖环境获得之前已发生的获得
            # 环境获得时刻对在场单位(bench ∪ deployed ∪ 溢出位)判一次;环境获得后的首次由 expert_conditional_trigger 承接
            # 本插入位置不走判据函数——此处「获得」= 在场判定本身,非单名获得事件
            presence = _cond_expert_presence_names(gs)
            if presence is None:
                # bench 未观察 → fail-closed 不判零写 + 留缺陷证据
                # (开局种子恒种 bench,生产/模拟器两边不可达——直构/测试形态防御)
                _emit_defect(field_name='bench',
                             expected='环境获得时刻席面可读(条件形态在场判定)',
                             actual='bench 未观察(None)',
                             evidence=f'on_env_gained:{_name}', sig=sig,
                             kind=DEFECT_COND_BENCH_UNOBSERVED)
            elif '银狼LV.999' in presence:
                # 触发角色名 银狼LV.999 只写在 ENV_GIFTS['特邀专家:银狼'].chars_conditional 条件描述散文里(注释性二元组不进判据)
                # 此处与 expert_conditional_trigger 条件①同一映射,改一处要同步另一处
                _unlock_experts(gs, ('银狼',), rand=rand,
                                evidence=f'on_env_gained:{_name}#expert_unlock',
                                sig=sig)
                unlock_tail = '银狼'
            # 未命中/未观察 → 维持现值空尾效果串(事实申报,遥测面零改动;
            # 空尾即「条件形态未触发」的自然读法)
        else:
            _unlock_experts(gs, grant.chars_immediate, rand=rand,
                            evidence=f'on_env_gained:{_name}#expert_unlock',
                            sig=sig)
        return (f'advisor_unlock:{_name}:{unlock_tail}',)
    if grant.replaces_opening_supply:
        # 开局替换清席支(首例 = 人才储备 id 144):「开局补给替换」= 开局初始角色被本环境赠卡取代
        # 移除 bench 上全部 kind='unit' 槽(占席道具槽不在替换面,防御性保留);零角色槽零写,只留效果串
        view = gs.bench.value
        slots = list(view.slots) if view is not None else []
        kept = [s for s in slots if s is None or s.kind != 'unit']
        removed = len(slots) - len(kept)
        if removed:
            write = _select_write(gs, rand)
            write(gs.bench, bench_view_of_working(kept, view),
                  produced_by=GAIN_CHAIN_PRODUCER,
                  evidence=f'on_env_gained:{_name}#opening_replace', sig=sig)
        effects.append(f'env_opening_replace:{removed}')
    for char in grant.chars_immediate:
        # 送卡为确定发放(非采样)→ rand 原样透传
        gain_character(gs, char, 1, rand=rand, sig=sig,
                       evidence=f'on_env_gained:{_name}',
                       producer=GAIN_CHAIN_PRODUCER)
        effects.append(f'env_gift:{char}')
    # 持续伤害锚点键分支:获得刻 best-effort 登记 'dot_anchor#<位面>-<轮>'(纯登记,非门控)
    # 须显式判 node——节点未观察时 _node_frame 返回空串,照抄会产出 'dot_anchor#-' 畸形键
    # 开局三选一获取时 sim 节点尚未进窗(node None)→ 不写是预期;函数内 import 避环
    from sr_od.application.currency_war.kernel.cw_env_grants import (
        DOT_ANCHOR_KEY_PREFIX,
        DOT_CONTRACT_ENV,
    )
    if _name == DOT_CONTRACT_ENV and gs.node.value is not None:
        done = tuple(gs.env_grants_done.value or ())
        gs.write_logic(gs.env_grants_done,
                       done + ((_name,
                                f'{DOT_ANCHOR_KEY_PREFIX}'
                                f'{_node_frame(gs)}'),),
                       produced_by=GAIN_CHAIN_PRODUCER,
                       evidence=f'on_env_gained:{_name}', sig=sig)
    if grant.chars_random_immediate:
        # 随机支:效果体含采样 → 子链 rand=True
        # 星级 = spec.star,是先验值不是结构值;先验错了走随机态由观察覆盖纠偏,不中止链
        # rng 缺省回退自掷(直构/测试形态)
        roll_rng = rng if rng is not None else random.Random()
        for spec in grant.chars_random_immediate:
            pool = grant_char_pool(gs, spec)
            if not pool:
                # 运行期池空 = 注册表漂移或全专家域未解锁(import 期已闸池非空,此处防御兜底)
                # 零写只留 log,不改状态容器不炸链
                log.warning(
                    f'[cw-gain] 随机赠卡池空(注册表漂移?):'
                    f'{_name} cost={spec.cost} type_tag={spec.type_tag!r}')
                continue
            name = roll_rng.choice(pool)
            gain_character(gs, name, spec.star, rand=True, sig=sig,
                           evidence=f'on_env_gained:{_name}',
                           producer=GAIN_CHAIN_PRODUCER)
            effects.append(f'env_gift_random:{name}@{spec.star}star')
    for eq in grant.equips_immediate:
        # 装备 = 确定具名发放,但 rand=True 硬编码(负责人裁定):实际发放未实机核实,卡面文本是唯一证据
        # ——猜测写 + equips 观察覆盖纠偏;rand=True 只声明猜测语义,本分支零采样不需 rng
        # 落位成败与效果串解耦:栏未观察拒落零写时,效果串仍登记
        gain_equipment(gs, eq, rand=True, sig=sig,
                       evidence=f'on_env_gained:{_name}',
                       producer=GAIN_CHAIN_PRODUCER)
        effects.append(f'equip_gift:{eq}')
    for item in grant.items_immediate:
        # 效果串恒登记:与落位成败解耦,落位细节在 _place_bench_item 内
        _place_bench_item(gs, item, rand=rand,
                          evidence=f'on_env_gained:{_name}', sig=sig)
        effects.append(f'item_gift:{item}')
    if grant.equips_random_immediate:
        # 随机装备支(首例劳务派遣合同分支1「获得随机星徽」):类别池内均匀掷骰选名,gain_equipment 入栏
        # 绑定门(ENV_BOSS_GRANTS 成员):绑定语义 = 分支2(首领节点按绑定星徽发角色)——成员落 done 键
        # 'star_grant#<名>' 供分支2 解析,效果串前缀 'env_star_grant:';非成员零 done 键,前缀 'env_equip_random:'
        eq_rng = rng if rng is not None else random.Random()
        bound = _name in ENV_BOSS_GRANTS
        for cat in grant.equips_random_immediate:
            pool = equips_by_category(cat)
            if not pool:
                # 运行期类别池空 = 注册表漂移(import 期已闸类别闭集/池非空,此处防御兜底)
                # 零写只留 log,不改状态容器不炸链
                log.warning(f'[cw-gain] 随机装备类别池空(注册表漂移?):'
                            f'{_name} category={cat!r}')
                continue
            name = eq_rng.choice(pool)
            outcome = gain_equipment(gs, name, rand=True, sig=sig,
                                     evidence=f'on_env_gained:{_name}',
                                     producer=GAIN_CHAIN_PRODUCER)
            # 绑定分支:发放名落 done 键 'star_grant#<名>'(分支2 触发依赖)
            # equips 未观察 → gain_equipment 零写(placed=False)→ 绑定同样不落,禁「绑定在而装备未发」残缺态
            # 函数内 import 避环:cw_env_grants 消费本模块 gain_character,模块级互导成环
            if bound and outcome.placed:
                from sr_od.application.currency_war.kernel.cw_env_grants import (
                    STAR_GRANT_KEY_PREFIX,
                )
                done = tuple(gs.env_grants_done.value or ())
                gs.write_logic(gs.env_grants_done,
                               done + ((_name,
                                        f'{STAR_GRANT_KEY_PREFIX}{name}'),),
                               produced_by=GAIN_CHAIN_PRODUCER,
                               evidence=f'on_env_gained:{_name}#bind',
                               sig=sig)
            prefix = 'env_star_grant:' if bound else 'env_equip_random:'
            effects.append(f'{prefix}{name}')
    if grant.items_scheduled:
        # 定时支:登记不落席,入队待到点(一次 write 回写整表;entry 形见
        # cw_game_state.pending_item_grants 注)。节点键格式 import 期已闸
        #(cw_investments._validate_env_gifts),此处直解析。
        queued = list(gs.pending_item_grants.value or [])
        for _node_key, _item in grant.items_scheduled:
            _plane_s, _round_s = _node_key.split('-')
            queued.append({'env': _name, 'plane': int(_plane_s),
                           'round_num': int(_round_s), 'item': _item})
            effects.append(f'item_scheduled:{_item}@{_node_key}')
        write = _select_write(gs, rand)
        write(gs.pending_item_grants, queued, produced_by=GAIN_CHAIN_PRODUCER,
              evidence=f'on_env_gained:{_name}', sig=sig)
    return tuple(effects)


def discharge_due_item_grants(gs: GameState, *, plane: int, round_num: int,
                              rand: bool, sig: ChannelSig) -> tuple[str, ...]:
    """定时道具到点发放原语:读 pending_item_grants,plane 与 round_num 均与入参相等的条目逐个 _place_bench_item 落位,命中非空才一次 write 回写保留队列。
    返回效果串 item_gift:<名>(与落位成败解耦)。环境发放 = 确定发放,调用方传 rand=False。
    实机局不接本原语(队列登记后保持原样,备战真值由观察覆盖);队列天然幂等:发放即出队,重放调用零写零效果。
    """
    due: list[dict] = []
    keep: list[dict] = []
    for entry in list(gs.pending_item_grants.value or []):
        if int(entry['plane']) == plane and int(entry['round_num']) == round_num:
            due.append(entry)
        else:
            keep.append(entry)
    effects: list[str] = []
    for entry in due:
        _place_bench_item(gs, str(entry['item']), rand=rand,
                          evidence=f'discharge_due_item_grants:'
                                   f'p{plane}-r{round_num}', sig=sig)
        effects.append(f"item_gift:{entry['item']}")
    if due:
        write = _select_write(gs, rand)
        write(gs.pending_item_grants, keep, produced_by=GAIN_CHAIN_PRODUCER,
              evidence=f'discharge_due_item_grants:p{plane}-r{round_num}',
              sig=sig)
    return tuple(effects)


def discharge_due_item_opens(gs: GameState, *, rand: bool,
                             sig: ChannelSig) -> tuple[str, ...]:
    """倒计时件到点开盒原语:读 pending_item_opens,生效序位 ≥ 解锁位的条目为命中并弹除,一次回写保留队列,返回效果串 item_opened:<名>。
    件 = 战利品区浮动件非占席:开盒 = 队列弹除,板件从战利品区消失是游戏侧事实,模型零席位写;开盒内容不建模(披露键 delayed_item_open_content_unmodeled)。
    开盒 = 确定事件,调用方传 rand=False;生效序位未锚定(None)或命中集空 → 零写。唯一调用点 = sim 进节点收尾,实机局不接。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        effective_node_pos,
    )
    eff = effective_node_pos(gs)
    if eff is None:
        return ()
    queue = tuple(gs.pending_item_opens.value or ())
    hit = [entry for entry in queue if entry[1] <= eff]
    if not hit:
        return ()
    keep = tuple(entry for entry in queue if entry[1] > eff)
    write = _select_write(gs, rand)
    write(gs.pending_item_opens, keep, produced_by=GAIN_CHAIN_PRODUCER,
          evidence=f'discharge_due_item_opens:p{eff[0]}-r{eff[1]}',
          sig=sig)
    return tuple(f'item_opened:{item}' for item, _unlock in hit)


def discharge_due_strategy_grants(gs: GameState, *, rand: bool,
                                  rng: random.Random,
                                  sig: ChannelSig) -> tuple[str, ...]:
    """策略延时发放到点原语:读 pending_strategy_grants,remaining <= 0 的条目 = 到期,查 STRATEGY_DELAYED_GRANTS 分道发放(装备或道具表消耗品 → 装备栏 / 占席道具 → 备战席)后弹除;仅 sim 调用,live 不接。
    repeat 行发放后以同参重排队,倒计时自续至局终;返回效果串 delayed_grant:<发放物>(placed=<bool>),与落位成败解耦。
    随机行(choice-set / 类别池)内部覆盖 rand=True 并消费 rng(rng 必传,缺省自掷会破 sim 确定性);注册表查行失败防御 = 零写 + log warning + 条目保留不弹除。"""
    queue = tuple(gs.pending_strategy_grants.value or ())
    keep: list[tuple[str, int]] = [tuple(e) for e in queue if int(e[1]) > 0]
    if len(keep) == len(queue):
        return ()
    effects: list[str] = []
    for name, remaining in queue:
        if int(remaining) > 0:
            continue
        grant = STRATEGY_DELAYED_GRANTS.get(name)
        if grant is None:
            log.warning(f'[cw-gain] 策略延时发放注册表查行失败(注册表漂移?),'
                        f'条目保留:{name!r}')
            keep.append((name, int(remaining)))
            continue
        evidence = f'strategy_grant_due:{name}'
        if grant.item_choices:
            # 随机 choice-set 行(首例 = 是钻石总会发光):到点发放窗现掷,随机值不入队(队列只存卡名)
            # 均匀 v0 = 建模假设非游戏真值(披露键 STRATEGY_DELAYED_RANDOM_CHOICE_ASSUMPTION_KEYS)
            # 占席支现役无实成员
            chosen = rng.choice(grant.item_choices)
            grant_rand = True
        elif grant.item_category:
            # 随机类别池行(首例 = 回收计划):到点发放窗现掷,队列只存卡名同上
            # 池 = equips_by_category,均匀 v0 = 建模假设(披露键 STRATEGY_RANDOM_EQUIP_ASSUMPTION_KEYS,类别无关单键)
            # 池空 = 注册表漂移 → 只留 log,条目保留不弹除
            pool = equips_by_category(grant.item_category)
            if not pool:
                log.warning(f'[cw-gain] 策略延时发放类别池空(注册表漂移?),'
                            f'条目保留:{name!r} {grant.item_category!r}')
                keep.append((name, int(remaining)))
                continue
            chosen = rng.choice(pool)
            grant_rand = True
        else:
            chosen = grant.item
            grant_rand = rand
        entry = _CW.get_equip_or_item(chosen)
        if entry is not None and (isinstance(entry, Equipment)
                                  or entry.category == ITEM_CATEGORY_CONSUMABLE):
            outcome = gain_equipment(gs, chosen, rand=grant_rand, sig=sig,
                                     evidence=evidence,
                                     producer=GAIN_CHAIN_PRODUCER)
            placed = outcome.placed
        elif chosen in BENCH_ITEM_NAMES:
            placed = gain_bench_item(gs, chosen, rand=grant_rand, sig=sig,
                                     evidence=evidence,
                                     producer=GAIN_CHAIN_PRODUCER)
        else:
            # 两本表都没有、也不在占席词表:保留条目,留漂移日志
            log.warning(f'[cw-gain] 策略延时发放物双域皆非(import 校验在先,'
                        f'漂移防御),条目保留:{name!r} {chosen!r}')
            keep.append((name, int(remaining)))
            continue
        effects.append(f'delayed_grant:{chosen}(placed={placed})')
        # repeat 行:到点发放后无论落位成败以同参重排队(拒落亦重排,倒计时自续至局终)
        # repeat=True 行禁元组形,标量 int 直读
        if grant.repeat:
            keep.append((name, int(grant.delay_nodes)))
    if tuple(keep) != queue:
        write = _select_write(gs, rand)
        write(gs.pending_strategy_grants, tuple(keep),
              produced_by=GAIN_CHAIN_PRODUCER,
              evidence='strategy_grant_due', sig=sig)
    return tuple(effects)


#: 佩佩客串周期离场的写端署名(discharge_due_kechuan_leaves 于 sim 节点窗收尾弹除时写入)
_KECHUAN_LEAVE_PRODUCER: str = 'strategy_kechuan_leave'


def _remove_kechuan_units(gs: GameState,
                          target_uids: frozenset[int],
                          *, sig: ChannelSig,
                          ) -> tuple[list[int], dict[int, list[str]]]:
    """离场移除原语:扫描备战 ∪ 上阵,uid 命中且身份 == 佩佩的单位自槽位置 None 并收集其装备(rand=True:佩佩个体 = 采样件,移除 = 推算真值)。
    溢出位身份串域无 uid 载体,佩佩在溢出位结构性不可移除 = 不辖(条目照弹,孤悬不再追踪)。
    返回 (按扫描序移除的 uid 表, uid → 装备名表);对象空集零写早退。
    """
    write = _select_write(gs, True)
    removed: list[int] = []
    equips_map: dict[int, list[str]] = {}
    bench_v = gs.bench.value
    if bench_v is not None:
        new_slots: list = []
        dirty = False
        for slot in bench_v.slots:
            u = slot.unit if (slot is not None
                              and slot.kind == 'unit') else None
            if u is None or u.uid is None \
                    or int(u.uid) not in target_uids \
                    or str(u.char_id) != _KECHUAN_UNIT_IDENTITY:
                new_slots.append(slot)
                continue
            dirty = True
            removed.append(int(u.uid))
            equips_map[int(u.uid)] = list(u.equips or [])
            new_slots.append(replace(slot, unit=None))
        if dirty:
            write(gs.bench,
                  BenchView(slots=new_slots, capacity=bench_v.capacity),
                  produced_by=_KECHUAN_LEAVE_PRODUCER,
                  evidence='strategy_kechuan_leave#bench', sig=sig)
    dep_v = gs.deployed.value
    if dep_v is not None:
        new_front: list = []
        new_back: list = []
        dirty = False
        for u in dep_v.front_slots:
            if u is None or u.uid is None \
                    or int(u.uid) not in target_uids \
                    or str(u.char_id) != _KECHUAN_UNIT_IDENTITY:
                new_front.append(u)
                continue
            dirty = True
            removed.append(int(u.uid))
            equips_map[int(u.uid)] = list(u.equips or [])
            new_front.append(None)
        for u in dep_v.back_slots:
            if u is None or u.uid is None \
                    or int(u.uid) not in target_uids \
                    or str(u.char_id) != _KECHUAN_UNIT_IDENTITY:
                new_back.append(u)
                continue
            dirty = True
            removed.append(int(u.uid))
            equips_map[int(u.uid)] = list(u.equips or [])
            new_back.append(None)
        if dirty:
            write(gs.deployed,
                  DeployedView(front_slots=new_front, back_slots=new_back),
                  produced_by=_KECHUAN_LEAVE_PRODUCER,
                  evidence='strategy_kechuan_leave#deployed', sig=sig)
    return removed, equips_map


def discharge_due_kechuan_leaves(gs: GameState, *,
                                 sig: ChannelSig) -> tuple[str, ...]:
    """佩佩客串周期离场弹除原语:「进入5个节点后，阿兰接走佩佩们并留下所有装备」触发器,id 331001。唯一调用点 = sim 节点窗收尾,实机局不接(离场是游戏侧自发,由观察覆盖)。
    读 pending_kechuan_leaves,remaining <= 0 的条目 = 到期(计数口径 = 后继 N,拿卡节点不计入):移除到期佩佩并收集装备,装备逐件走 gain_equipment 转入库存。
    装备转移 rand=True(转移确定性跟随佩佩)且转换拦截自动跟随(进阶件按转换表变令牌);队列弹除回写。
    """
    queue = tuple(gs.pending_kechuan_leaves.value or ())
    due = frozenset(int(uid) for uid, rem in queue if int(rem) <= 0)
    if not due:
        return ()
    removed, equips_map = _remove_kechuan_units(gs, due, sig=sig)
    effects: list[str] = []
    for uid in sorted(due):
        # 条目弹除面(到期即弹 = 离场计时事实,与对象是否在场解耦——
        # 对象空集〔已离场/溢出位豁离场〕时条目照弹孤悬不再追踪)
        effects.append(f'kechuan_left(uid={uid})')
    for uid in removed:
        # 动作面(移除单位 + 装备转移走原语)
        for item in equips_map.get(uid, ()):
            outcome = gain_equipment(gs, item, rand=True, sig=sig,
                                     evidence=f'strategy_kechuan_leave'
                                              f'#uid{uid}',
                                     producer=_KECHUAN_LEAVE_PRODUCER)
            effects.append(f'kechuan_leave:{item}'
                           f'(placed={outcome.placed},uid={uid})')
    keep = tuple(tuple(e) for e in queue if int(e[1]) > 0)
    if keep != tuple(tuple(e) for e in queue):
        write = _select_write(gs, False)   # 倒计时回写 = 推算知识确定面
        write(gs.pending_kechuan_leaves, keep,
              produced_by=_KECHUAN_LEAVE_PRODUCER,
              evidence='strategy_kechuan_leave#latch', sig=sig)
    return tuple(effects)


def expert_conditional_trigger(gs: GameState, char_name: str, *, rand: bool,
                               sig: ChannelSig, evidence: str) -> bool:
    """特邀专家族条件形态触发判据(「首次获得 X 时,顾问入商店」,现役 = 特邀专家:银狼)。三条件全与:
    ①char_name == 银狼LV.999(按规范名直等,费用档无关);②gs.active_env 归一后 == 本卡名;③银狼 ∉ gs.unlocked_experts(已解锁即已触发,防重发;被他通道解锁时短路零写)。
    命中 → _unlock_experts 解锁,返回 True 供调用方发效果串 expert_unlock:银狼;判据纯读 + 条件写,零吞错。
    """
    if char_name != '银狼LV.999':
        return False
    if normalize_invest_name(str(gs.active_env.value or '')) \
            != '特邀专家:银狼':
        return False
    if '银狼' in (gs.unlocked_experts.value or ()):
        return False
    _unlock_experts(gs, ('银狼',), rand=rand,
                    evidence=f'{evidence}#expert_unlock', sig=sig)
    return True


def on_character_gained(gs: GameState, name: str, star: int, *,
                        rand: bool, sig: ChannelSig) -> tuple[str, ...]:
    """「获得角色」触发型效果枚举:转发特邀专家族条件形态判据(expert_conditional_trigger),命中发效果串 expert_unlock:银狼。
    本函数 = 该类效果未来的唯一收敛点,新效果核实后在此加分支;递归子链的 rand 按效果自身性质传。
    """
    _ = star   # 接口位保留(判据按规范名直等,星级/费用档无关;升星产物
    # 递归重进由判据条件③幂等短路,无需星级)
    if expert_conditional_trigger(gs, name, rand=rand, sig=sig,
                                  evidence='on_character_gained'):
        return ('expert_unlock:银狼',)
    return ()


def on_equipment_gained(gs: GameState, item: str, *, rand: bool,
                        sig: ChannelSig) -> tuple[str, ...]:
    """「获得装备」触发型效果枚举:查 EQUIP_ACQUIRE_CONSEQUENCES(装备获得 → 送出单位),命中即送单位入席。
    送出单位为专家顾问(分身墨镜族「解锁并获得」)时先经 _unlock_experts 写解锁再入席,非专家(银狼LV.999)只送单位;表外件安静不写。"""
    granted = EQUIP_ACQUIRE_CONSEQUENCES.get(item)
    if granted is None:
        return ()
    name, star = granted
    effects: list[str] = []
    if name in _CW.expert_chars:
        _unlock_experts(gs, (name,), rand=rand,
                        evidence=f'on_equipment_gained:{item}#expert_unlock',
                        sig=sig)
        effects.append(f'equip_expert_unlock:{name}')
    gain_character(gs, name, star, rand=rand, sig=sig,
                   evidence=f'on_equipment_gained:{item}',
                   producer=GAIN_CHAIN_PRODUCER)
    return (*effects, f'equip_consequence:{name}',)


def on_strategy_gained(gs: GameState, strategy_name: str, *, rand: bool,
                       sig: ChannelSig,
                       rng: random.Random | None = None) -> tuple[str, ...]:
    """「获得投资策略」触发型效果枚举:五条分支依次消费——advisor 解锁(STRATEGY_GRANTS)、词缀失效删除(确定性取尾,rand=True 采样链)、
    延迟道具登记(纯队列零席位写)、economy hp⇄gold 互换、效果体分派(PICK_INVEST_EFFECTS);未收录卡安静不写。
    hp⇄gold 互换须在效果体分支早退之前执行(效果体查表失败提前 return 会吞掉该条目);``rng`` 缺省在本函数体内生成,效果体含采样 → 子链 rand=True。"""
    canon = normalize_invest_name(strategy_name)
    effects: list[str] = []
    _grant = STRATEGY_GRANTS.get(canon)
    if _grant is not None and _grant.advisor:
        _unlock_experts(gs, _grant.chars_immediate, rand=rand,
                        evidence=f'on_strategy_gained:{canon}#expert_unlock',
                        sig=sig)
        effects.append(f'advisor_unlock:{canon}:'
                       f'{"+".join(_grant.chars_immediate)}')
    # 策略链词缀失效分支(退化 id 260601「使最右侧的敌人词缀失效，并使敌人难度-5。获得8金币。」)
    # 建模 = 删除式取尾;难度-5/+8 金由 STRATEGY_ECONOMY 注册行静态承载,无获得时点动作
    if canon == STRATEGY_AFFIX_DISABLE_STRATEGY:
        _aff = list(gs.enemy_affixes.value or [])
        if not _aff:
            # 空状态容器边界:选卡时词缀名单空(简报失读等)→ 跳过删除,零写 + 申报行
            _emit_defect(field_name='enemy_affixes',
                         expected='词缀名单非空(可执行失效删除)',
                         actual='空状态容器(实机已失效而模型未删,偏差申报)',
                         evidence=f'on_strategy_gained:{canon}', sig=sig,
                         kind=STRATEGY_AFFIX_DISABLE_EMPTY_DECL)
        else:
            # 取尾删除:「最右侧」= 状态容器尾元素(容器序 = 词缀横条位置域,读链按 center.x 升序保序,cw_briefing_obs)
            # 确定性选择零掷骰,rng 形参零消费(注入也不改变选择)
            removed = _aff[-1]
            write = _select_write(gs, True)
            write(gs.enemy_affixes, _aff[:-1],
                  produced_by=GAIN_CHAIN_PRODUCER,
                  evidence=f'on_strategy_gained:{canon}#affix_disable',
                  sig=sig)
            effects.append(f'strategy_affix_disable:{removed}')
    # 延迟道具支线(策略卡「获得【角色】+倒计时件」双条目分表的礼盒条目,首例 = 偶像经济火花礼盒;环境道 on_env_gained 同款)
    # 倒计时件 = 战利品区浮动件非占席(实机板件实证)→ 纯队列登记零席位写;开盒内容不建模(卡面 desc 无载)
    # 解锁位 = 获得刻生效序位沿日程表步进 open_delay_nodes 步(获得节点计入;未锚定 → (1,1);遇 None 停留最后合法值)
    from sr_od.application.currency_war.kernel.cw_env_grants import (
        DELAYED_OPEN_ACCEL_KEY,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        effective_node_pos,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_DELAYED_ITEM_GRANTS,
    )
    from sr_od.application.currency_war.kernel.cw_node_schedule import (
        sequence_next,
    )
    _delayed = ENV_DELAYED_ITEM_GRANTS.get(canon)
    if _delayed is not None:
        base = effective_node_pos(gs) or (1, 1)
        unlock = base
        for _ in range(_delayed.open_delay_nodes):
            nxt = sequence_next(unlock, gs.node_seq_by_plane.value)
            if nxt is None:
                break   # 局终方向无后继:停留最后合法值(环境道同款)
            unlock = nxt
        write = _select_write(gs, rand)   # 与链内其余写同收束
        write(gs.pending_item_opens,
              tuple(gs.pending_item_opens.value or ())
              + ((_delayed.item, unlock),),
              produced_by=GAIN_CHAIN_PRODUCER,
              evidence=f'on_strategy_gained:{canon}#open_queue', sig=sig)
        if _delayed.perfect_win_accel:
            done = tuple(gs.env_grants_done.value or ())
            if (canon, DELAYED_OPEN_ACCEL_KEY) not in done:
                # 幂等:重复获得不重写(队列两条独立条目照登记,加速
                # 作用域 done 键只写一次)
                gs.write_logic(gs.env_grants_done,
                               done + ((canon, DELAYED_OPEN_ACCEL_KEY),),
                               produced_by=GAIN_CHAIN_PRODUCER,
                               evidence=(f'on_strategy_gained:{canon}'
                                         f'#accel_scope'), sig=sig)
        effects.append(f'item_open_scheduled:{_delayed.item}'
                       f'@{unlock[0]}-{unlock[1]}')
    # economy 交换条目(不等价交换,卡面「交换你的小队生命值和金币。」,棱彩):零 rng,触发 = economy.hp_gold_swap is True(查无安静零写)
    # hp := min(gold_old, SQUAD_HP_CAP)(保守 clip,上界是建模边界非实证游戏上限);gold := hp_old 无截断;任一 None 双零写
    # hp=0 字面落 0,死亡判定零改(下一败局结算首次归零保底写 1 非死);无幂等标志,重入双发不对称(gold 150→100 永久损失),sim 由 excluded_invest 防重
    _swap_eff = get_strategy(canon)
    if (_swap_eff is not None and _swap_eff.economy is not None
            and _swap_eff.economy.hp_gold_swap is True):
        _hp_old = gs.hp.value
        _gold_old = gs.gold.value
        if _hp_old is not None and _gold_old is not None:
            gs.write_logic(gs.hp, min(int(_gold_old), SQUAD_HP_CAP),
                           produced_by=GAIN_CHAIN_PRODUCER,
                           evidence='strategy:hp_gold_swap', sig=sig)
            gs.write_logic(gs.gold, int(_hp_old),
                           produced_by=GAIN_CHAIN_PRODUCER,
                           evidence='strategy:hp_gold_swap', sig=sig)
    fn = PICK_INVEST_EFFECTS.get(canon)
    if fn is None:
        return tuple(effects)
    roll_rng = rng if rng is not None else random.Random()
    return (*effects, *fn(gs, sig=sig, rng=roll_rng))
