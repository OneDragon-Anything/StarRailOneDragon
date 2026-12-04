"""补给画面策略(mandate_v1):判据 = 三级字典序 钻 > 角色〔虚拟全局评估〕> 装备;用字典序而非加法合分——三轴量纲不可通约,轴间不可补偿。
第 1 级 钻:带 ``SupplyOption.has_diamond`` 候选胜出;检测集 = ``kernel/cw_obs_core.DIAMOND_EQUIP_NAMES``(红钻/蓝钻/财富宝钻)。
第 2 级 角色:读到角色名的候选逐个虚拟评估(虚拟置入 → 升星连锁模拟 → 部署重排 → 统一序列定位),被虚拟阵容淘汰的排除;幸存者取虚拟排序键最小,全部淘汰落第 3 级。
第 3 级 装备:直调 ``cw_equip_value.pick_equipment``((tier, base) 字典序,并列取输入序先者);key_equips 可含重复,需求按计数。
刷新判据:手牌三级全空(只看档位不看通用值)∧ ``gs.supply_refresh_left`` ≥1 才建议刷;None = 未观察 → 不建议刷(fail-closed)。输出纯值 dataclass,动作包装留 flow。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_equip_value import (
    equip_tier,
    pick_equipment,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_units_of,
    deployed_rows_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import Comp
    from sr_od.application.currency_war.kernel.cw_events import SupplyOption
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.priority import (
        PriorityKey,
    )


# ===== 输出契约(纯值 dataclass,不含动作词表)=====

@dataclass(frozen=True)
class SupplyDecision:
    """选卡决策。
    [索引定义] slot = 补给候选列物理槽位 1 基(左→右 = 画面列序,对应 ``options[slot - 1]``,与 ``SupplyOption.slot`` 同一坐标系;取值时机 = 本帧决策期快照,恒稳);reason = 归因串(命中级与 tiebreak 路径,仅观测)。
    """
    slot: int
    # [索引定义] 补给候选列物理槽位 1 基(左→右,与 SupplyOption.slot 同基);取值时机 = 本帧决策期快照。
    reason: str


@dataclass(frozen=True)
class SupplyRefreshSuggestion:
    """刷新建议(动作包装 CwActionRefreshSupplyParam 留 flow;次数闸已
    内嵌 :func:`decide`,op 侧对照闸与重调链零改动)。"""
    reason: str


# ===== 判据件(三级字典序 + 闸内嵌刷新;语义见模块头)=====

def decide(options: list[SupplyOption], gs: GameState,
           locked_comp: Comp | None, demoted_endgame: bool,
           *, config: object | None = None,
           ) -> SupplyDecision | SupplyRefreshSuggestion:
    """补给选卡决策(三级字典序:钻 > 角色〔虚拟全局评估〕> 装备;纯值出口,动作包装留 flow)。
    options = 屏上候选(``gs.supply`` payload 槽序,左→右 = 画面列序);locked_comp/demoted_endgame = 第 3 级装备轴参照;config = 随机流种子供给(缺省 None → 策略器构造缺省播法 ``priority.priority_rng_of``)。
    空候选帧 → slot=1 no-options(纯函数定义完备;现役观察层/op 守卫下不应到达)。
    """
    if not options:
        return SupplyDecision(slot=1, reason='no-options')
    diamonds = [o for o in options if o.has_diamond]
    if len(diamonds) == 1:
        return SupplyDecision(slot=diamonds[0].slot, reason='第1级:带钻')
    # 决策比较池:多钻帧 = 带钻候选(钻内细分);无钻帧 = 全体候选。
    # 空 equip 名按未知参与打分(装备表外计 0)。
    pool = diamonds if diamonds else options
    char_pool = [o for o in pool if o.char]
    # 第 2 级:虚拟全局评估(角色候选逐个虚拟判定,幸存者升序)。
    ranked = _rank_char_candidates(char_pool, gs,
                                   config=config) if char_pool else []
    # 刷新判据(仅无钻帧可能三级全空):角色级无幸存 ∧ 装备级全体
    # tier 0(只看档位不看通用值,读法 A)。
    if not diamonds and not ranked and _all_tier_zero(
            options, gs, locked_comp, demoted_endgame):
        left = gs.supply_refresh_left.value
        if left is not None and left >= 1:
            return SupplyRefreshSuggestion(
                reason='refresh: 三级全空(无钻/角色级无幸存/装备全tier0)')
    if ranked:
        o, key = ranked[0]
        return SupplyDecision(
            slot=o.slot,
            reason=f'第2级角色:虚拟全局评估幸存 {o.char} '
                   f'键首档={int(key[0])}')
    return _pick_equip_level(pool, gs, locked_comp, demoted_endgame,
                             bool(diamonds))


def _rank_char_candidates(
        char_pool: list[SupplyOption], gs: GameState, *,
        config: object | None = None,
) -> list[tuple[SupplyOption, PriorityKey]]:
    """第 2 级虚拟全局评估(与商店牌同一逻辑):每候选虚拟置入 → 升星连锁模拟 → 部署重排 → 统一序列定位;淘汰判定 = 排序末位 = 新牌自己。
    仅置换需要存在时适用——置入后备战位仍有空位(含合成净释放)= 无让路对象,候选不经淘汰直接幸存;幸存者按键升序返回(键小 = 优先级高,取首位)。
    判定全程快照纯计算零遥测(禁状态容器深拷贝);装配走统一入口 ``priority.assemble_candidate_eval``(候选恒 1★、选卡零成本)。
    """
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        BENCH_CAPACITY,
        bench_slot_unit,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        mandate,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.priority import (
        assemble_candidate_eval,
        sort_key,
    )
    frame = mandate.snapshot_frame(gs)
    out: list[tuple[SupplyOption, PriorityKey]] = []
    for o in char_pool:
        sim = mandate.simulate_acquired_units(
            frame.bench, frame.deployed, o.char, 1)
        # 位移判定 = 置入后单位可用空槽 ≤ 0(占位件占槽但不计入单位数,与 BENCH_CAPACITY 同口径)。
        # 满位 = 需要让路 → 排序定位;有空位 = 直接幸存(键取新牌虚拟排序键)。
        _n_items = sum(1 for b in frame.bench
                       if bench_slot_unit(b) is None)
        displacement = BENCH_CAPACITY - _n_items - len(sim.bench) <= 0
        # 部署定型:virtual 两半传升星连锁模拟产物,定型真实消费候选置入的虚拟局面(合成/换人定型均被感知)。
        prep = mandate.assemble_prep_context(gs, gs, frame)
        target = mandate.select_deployment(
            frame, prep,
            virtual_bench=[bs for _i, bs in sim.bench],
            virtual_field=sim.field)
        ctx, units = assemble_candidate_eval(
            gs, gs, sim=sim, base_bench_len=len(frame.bench),
            target=target, name=str(o.char), star=1, cost=0,
            config=config)
        # 一次求键(判定消费 sort_key 本体,禁第二套排序实现);升序末位 = 最先让路 = 键最大者。
        if displacement:
            keys = [sort_key(u, ctx) for u in units]
            last = max(range(len(units)), key=lambda i: keys[i])
            if last == len(units) - 1:
                continue   # 末位 = 新牌自己(最易让路)→ 被虚拟阵容淘汰
            out.append((o, keys[-1]))
        else:
            out.append((o, sort_key(units[-1], ctx)))
    out.sort(key=lambda t: t[1])
    return out


def _key_equips(locked_comp: Comp | None,
                demoted_endgame: bool) -> tuple[str, ...]:
    """第 3 级 key 参照(未锁/降格 → 空序列,全体落 tier 0;可含重复,
    需求按计数——``equip_tier`` 契约,禁去重)。"""
    if locked_comp is None or demoted_endgame:
        return ()
    return tuple(locked_comp.key_equips or ())


def _two_accounts(gs: GameState) -> tuple[list[str], list[str]]:
    """两账口径(自 gs 构造):spare = 备用库存账(``gs.equips`` 现值);total = spare + 行域/备战席穿戴账(需求守卫用)。"""
    spare = list(gs.equips.value or [])
    front, back = deployed_rows_of(gs)
    worn = [eq
            for u in (*front, *back, *bench_units_of(gs))
            if u is not None
            for eq in (getattr(u, 'equips', None) or [])]
    return spare, spare + worn


def _all_tier_zero(options: list[SupplyOption], gs: GameState,
                   locked_comp: Comp | None,
                   demoted_endgame: bool) -> bool:
    """装备级「全体落 tier 0」判定(刷新判据第三空;只看档位不看通用值
    ——读法 A,tier 0 内高通用值件帧仍属三级全空)。"""
    spare, total = _two_accounts(gs)
    keys = _key_equips(locked_comp, demoted_endgame)
    return all(equip_tier(o.equip, key_equips=keys,
                          owned_spare=spare, owned_total=total) == 0
               for o in options)


def _pick_equip_level(pool: list[SupplyOption], gs: GameState,
                      locked_comp: Comp | None, demoted_endgame: bool,
                      has_diamond: bool) -> SupplyDecision:
    """第 3 级装备选卡(单一源 = ``pick_equipment``,(tier, base) 字典序,
    并列取输入序先者 = 画面列序)。"""
    spare, total = _two_accounts(gs)
    keys = _key_equips(locked_comp, demoted_endgame)
    k = pick_equipment([o.equip for o in pool], key_equips=keys,
                       owned_spare=spare, owned_total=total)
    o = pool[k]
    tier = equip_tier(o.equip, key_equips=keys,
                      owned_spare=spare, owned_total=total)
    tail = f'第3级装备 {o.equip or "?"} tier={tier}'
    return SupplyDecision(
        slot=o.slot,
        reason=f'第1级带钻 {tail}' if has_diamond else tail)
