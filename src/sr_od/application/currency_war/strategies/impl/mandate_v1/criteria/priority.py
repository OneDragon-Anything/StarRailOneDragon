"""criteria/priority——角色统一让位优先级判据件。
全部卖出/获取消费点只消费本模块 sort_key / sell_order,禁第二排序实现
(判定规格见 skill strategy/32_unified_sell_priority.md)。
让路方向 = key 大者先卖(档位编号大 = 先卖);「后卖」类属性取负号、
「先卖」类属性取正号。
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_chars import get_char
from sr_od.application.currency_war.data.cw_shop_odds import refresh_prob
from sr_od.application.currency_war.kernel.cw_economy import sell_refund
from sr_od.application.currency_war.kernel.cw_intention import (
    transition_active_entries,
    transition_member_union,
)
from sr_od.application.currency_war.kernel.cw_merge_simulate import (
    star_base_copies,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.levelup import (
    stay_target_of,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.line_select import (
    CANDIDATE_TOP_N,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.protection import (
    CROSS_LINE_KEEP_NAMES,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.session_scope import (
    LineMembersView,
    line_members_view,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        SimAcquisition,
    )

# : 排序键 = (档位, *档内子键, 退金损失, 在手旗标, 随机尾键),字典序比较;
# : 成员档(2/3/4/5/7)①键为 (层, 位次) 二元组。
PriorityKey = tuple[int | float | tuple[int, int], ...]

# : member_rank 判定端缺省(表外/非候选成员)= 过渡层末位 (1, CANDIDATE_TOP_N)
# : ——与第三候选并列垫底,由后续键判别。
RANK_TRANSITION_BOTTOM: tuple[int, int] = (1, CANDIDATE_TOP_N)

# : 档 9 羁绊名单(盛会之星/量子同频/护盾/减益,对应巨星独特加成/
# : 敌人受伤提高+同频/护盾强度+伤害增幅/敌人挂离火)。
TIER7_BOND_NAMES: frozenset[str] = frozenset(
    {'盛会之星', '量子同频', '护盾', '减益'})


@dataclass(frozen=True)
class HeldUnit:
    """手持牌(场上/备战位统一形态;32 号稿 §2)。"""

    name: str
    """角色规范名(注册表键空间)。"""
    star: int
    """该副本星级。"""
    slot: int
    """[索引定义] 持牌状态容器的槽位表下标(备战位槽位表或上场行域,0 基);
    取值时机 = 生成期快照。判据不消费此键(等价牌的卖出序由随机尾键
    承载,槽位号兜底会引入「先买的先卖」系统性偏差,已用户决定废弃)。"""
    deployed: bool
    """是否在部署定型内(场上)。
    [全链零消费声明] 排序键各档全不消费此字段——场上/备战位同档同键
    (在池即可卖 = 统一序列的字面语义,场位身份不参与让位排序);字段
    保留仅作构造面语义自描述,防未来误把「场上」当保护维度接入。"""
    cost: int | None = None
    """牌面当前实费档(档 6/档 10 判定输入;None = 回退注册表起始费)。
    变费卡(现注册表仅银狼LV.999 三档)升费后由装配方供给现值,
    现读单一源 = cw_economy.effective_cost;非变费卡可缺省。"""


@dataclass(frozen=True)
class ShopUnit:
    """商店/补给候选牌(在手旗标恒 = 将获取;32 号稿 §2)。"""

    name: str
    """角色规范名(注册表键空间)。"""
    star: int
    """牌面星级。"""
    cost: int
    """牌面费用档(店卡自报值;变费卡升费后店卡按当前档出现)。"""


@dataclass(frozen=True)
class PriorityContext:
    """排序所需只读输入的装配体(一次性装配,禁散参)。
    档 2/3/4/5/7/8/9 的「持有最高星/总星级数/名下有无副本」均消费
    ``held_copies`` 全量快照(备战位 ∪ 前后台),与池子过滤无关——池子过滤
    只决定哪些牌进入排序输出,聚合判定永远看全量。
    """

    held_copies: dict[str, list[int]]
    """①持牌全量快照:角色名 → 该名全部副本星级列表(读源 = 备战位 ∪
    前后台一次只读取,:func:`held_copies_of`)。"""
    deployed_names: frozenset[str]
    """②部署在场名集(档 1 判定输入;读源 = 部署接口
    ``mandate.select_deployment`` 输出,接口契约见
    details/acquisition-and-sell.md §1)。"""
    line_view: LineMembersView
    """③锁定线名单视图(读口 = session_scope.line_members_view;
    锁定帧成员档(2/3/4/5/7)名单 = members,未锁定帧 = 空名单)。"""
    candidate_members: frozenset[str]
    """④实候选成员并集(读口 = StrategyState.line_candidates 三线经
    COMP_LIBRARY 成员展开 core ∪ shared;**证据门版快照**——12 号篇
    候选入选证据门:零证据线不入候选,热度只作有
    证据线间排序;未锁定帧成员档名单的终局半边。锁定帧候选快照恒空集,
    锁定写入时已清空停算)。"""
    recipe_members: frozenset[str]
    """⑤过渡层贡献名单(读口 = ``cw_intention.transition_active_entries``
    活跃条目经 ``transition_member_set`` 展开〔锁定 = 锁定条目成员,
    未锁 = 候选条目并集〕+ **读前判据 = 终局锁定态**——终局锁定即恒空,
    候选槽/锁定态在锁定写入点同点清空;未终局锁定帧照常贡献,含位面 2
    未终局锁定帧〔换轴:过渡机制生命周期挂钩终局锁定事件〕)。未锁定帧
    成员档名单的过渡半边(32 号稿 §2 双层名单)。"""
    stay_target: tuple[str, int, int] | None
    """⑥当前升星目标 (角色名, 必要星级, 当前实费档)(读口 =
    criteria/levelup.stay_target_of,resolved 实费口径变费卡随档;
    None = 未锁定窗口/无未完成目标,档 6 为空)。"""
    need_star_by_member: dict[str, int]
    """⑦必要星级表(读口 = 锁定帧锁定线知识卡 need_star 字段全量
    照录——达标成员不缺省,完成品保护档 2/4 的锁定帧判定输入;
    未锁定帧 = 实候选三线知识卡 need_star 字段 COMP_LIBRARY 直查、命中
    各线取最大值 + 过渡条目点名成员按条目 need_star 值入表〔命中多条
    目取最大值,保守方向〕)。**未点名过渡成员不入表**(统一缺省 1
    ——过渡成员星级要求统一 need=1);表外成员 = 1(无升星
    要求;判定端缺省,含羁绊半边放大器/凑数件等不经 COMP_LIBRARY
    查询面的名字)。"""
    member_rank: dict[str, tuple[int, int]]
    """档内优先级序数表(档 2/3/4/5/7 ①键,取值规则 = 32 号稿 §2):
    成员名 → (层, 位次) 二元组,
    小 = 优先级高。终局成员 = (0, 线内序数)——各活性线知识卡
    ``member_priority`` 字段直读(cw_comps.member_rank_of,空表/旧数据
    回退 core 两档派生 = core 0/其余 1,32 号稿 §2 取值规则),
    跨线成员取各线最小序数(字典序 min,core 优先于非 core);过渡
    成员 = (1, 线内两档位次)(条目 ``member_rank_of`` 的 core=0/其余=1,
    跨多条目同名成员取最小位次,与终局侧同构);重叠成员归终局(装配序
    终局在前 + 过渡 setdefault,rank 取终局值,零特判)。表外成员判定端缺省
    :data:`RANK_TRANSITION_BOTTOM` = (1, CANDIDATE_TOP_N)。逐角色
    精调归下一迭代外溢。"""
    level: int
    """⑧当前等级(档 10 概率查表键 refresh_prob(level, cost))。"""
    rng: random.Random
    """⑨随机流(档内等价牌的随机尾键;策略器自有随机流
    StrategySession.rng 直用,构造时按 strategy_seed 播种,同 seed
    同序——32 号稿 §7 定案,不新增派生设施)。"""


def held_copies_of(gs: GameState) -> dict[str, list[int]]:
    """持牌全量快照(备战位 ∪ 前后台一次只读取;32 号稿 §2 读源)。

    返回角色名 → 该名全部副本星级列表(同名跨星全部副本参与聚合,
    落档边界的「名下最高星/总星级数」以角色名为聚合键)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_units_of,
        deployed_rows_of,
    )
    copies: dict[str, list[int]] = {}
    front, back = deployed_rows_of(gs)
    for u in (*bench_units_of(gs), *front, *back):
        if u is None or not u.char_id:
            continue
        copies.setdefault(u.char_id, []).append(int(u.star or 1))
    return copies


def _transition_member_ranks(entries) -> dict[str, tuple[int, int]]:
    """过渡层活跃条目 → 成员位次表:名 → (1, 线内两档位次),层值恒 1 = 过渡层。
    位次 = ``cw_comps.member_rank_of`` 线内两档(core=0/其余=1);多条目同名
    成员跨条目取最小位次。表外成员落判定端缺省 RANK_TRANSITION_BOTTOM。
    """
    from sr_od.application.currency_war.kernel.cw_comps import member_rank_of
    out: dict[str, tuple[int, int]] = {}
    for entry in entries:
        for n, p in member_rank_of(entry).items():
            r = (1, p)
            cur = out.get(n)
            if cur is None or r < cur:
                out[n] = r
    return out


def assemble_priority_context(
        session: StrategySession,
        gs: GameState,
        *,
        deployed_names: frozenset[str],
        held_copies: dict[str, list[int]] | None = None,
        rng: random.Random | None = None) -> PriorityContext:
    """PriorityContext 生产装配:``deployed_names`` = 部署接口(select_deployment)
    输出;``held_copies`` 缺省 = 状态容器现读快照,虚拟重算传入升星模拟后的
    虚拟快照;``rng`` 缺省 = session.rng。两态名单:终局锁定帧 = 锁定线名单
    (过渡层恒空),未锁定帧 = 实候选三线并集 ∪ 过渡层贡献名单;need_star
    过渡条目点名成员按条目值入表(同名取最大),未点名过渡成员缺省 1。
    """
    from sr_od.application.currency_war.kernel.cw_comps import (
        get_comp,
        member_rank_of,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import level_of
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
        state_of,
    )
    view = line_members_view(gs)
    # 方向状态宿主 = gs.strategy_state,装配面统一读 gs 侧,
    # 禁两宿主混读(同帧出现两份方向态)。
    st = state_of(gs)
    members: set[str] = set()
    rank: dict[str, tuple[int, int]] = {}
    need_star: dict[str, int] = {}
    candidate_out: frozenset[str] = frozenset()
    if view.locked:
        members = set(view.members)
        comp = get_comp(view.comp_name) if view.comp_name else None
        if comp is not None:
            # 序数表 = 锁定线知识卡字段直读(空表回退两档派生),包 (0, 线内序数);
            # comp 为 None(锁名不在注册表)→ 不建表,全员走补缺/判定端缺省。
            rank = {n: (0, p) for n, p in member_rank_of(comp).items()}
        # need_star 表 = 锁定线知识卡字段全量照录,达标成员不缺省:
        # 缺省 1 会让 need≥2 完成品保护谓词在锁定帧永不命中;
        # comp 为 None(漂移)→ 表空,判定端缺省照旧。
        need_star = {name: int(need) for name, need
                     in (getattr(comp, 'need_star', None) or {}).items()}
        # 锁定帧:候选快照/过渡层恒空集(锁定写入时已清空),名单 = line_view.members。
    else:
        for line_name in st.line_candidates:
            c = get_comp(line_name) if line_name else None
            if c is None:
                log.warning('[cw][priority] 候选线名解析失败(%s),'
                            '跳过该线(档 2/3/4/5/7 名单缺线)', line_name)
                continue
            members |= set(c.members)
            # 序数表 = 各线知识卡字段直读,包 (0, 线内序数);跨线成员取各线最小序数
            # (core 优先于非 core)。
            for n, p in member_rank_of(c).items():
                r_final = (0, p)
                rank[n] = min(rank.get(n, r_final), r_final)
            for n, need in (getattr(c, 'need_star', None) or {}).items():
                need_star[n] = max(need_star.get(n, 1), int(need))
        candidate_out = frozenset(members)
    for n in members:
        rank.setdefault(n, (0, 1))
    # 过渡支:名单唯一判据 = 终局锁定态——未终局锁定照常贡献,终局锁定恒空
    # (候选槽/锁定态在锁定写入点同点清空);禁经 direction_comp_of 反推名单。
    # 排在终局半边之后:setdefault 使重叠成员取终局 rank、跨条目取最小位次。
    transition_members: frozenset[str] = frozenset()
    if not view.locked:
        entries = transition_active_entries(st)
        transition_ranks = _transition_member_ranks(entries)
        transition_members = transition_member_union(st)
        for n, r in transition_ranks.items():
            rank.setdefault(n, r)
        # 过渡条目点名成员按条目 need_star 值入表,命中多条目或与终局候选同名取
        # 最大值(保守方向);未点名过渡成员缺省 1。
        for entry in entries:
            for n, need in (getattr(entry, 'need_star', None) or {}).items():
                need_star[n] = max(need_star.get(n, 1), int(need))
    return PriorityContext(
        held_copies=held_copies if held_copies is not None
        else held_copies_of(gs),
        deployed_names=deployed_names,
        line_view=view,
        candidate_members=candidate_out,
        recipe_members=transition_members,
        stay_target=stay_target_of(gs),
        need_star_by_member=need_star,
        member_rank=rank,
        level=int(level_of(gs)),
        rng=rng if rng is not None else session.rng,
    )


# : 随机流派生流在策略器状态 scratch 上的挂载键;生命周期 = 局级
# : (状态对象每局全新创建,自然隔离)。
_PRIORITY_RNG_SCRATCH_KEY: str = 'priority.tier_rng'


def assemble_candidate_eval(
        session: StrategySession,
        gs: GameState,
        *,
        sim: SimAcquisition,
        base_bench_len: int,
        target: dict[str, tuple[str, int]],
        name: str, star: int, cost: int,
        config: object | None = None,
) -> tuple[PriorityContext, list[HeldUnit | ShopUnit]]:
    """候选评估装配整函数(获取让位与补给选角的统一入口):虚拟持牌全量快照 →
    优先级装配 → 让位池构造。候选名只从档 1 名集减去、不从 ``target`` 本体
    剔除——候选 = 假设性入场者,进档 1 保护会让「末位 = 候选 → 放弃买入」
    分支不可达。返回 ``(ctx, units)``:``units`` 末位恒为候选 ShopUnit;
    部署定型内件与系统召唤件不入池。
    """
    from sr_od.application.currency_war.kernel.cw_economy import (
        effective_cost,
    )
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn import (
        predicates,
    )
    v_bench = [bs for _i, bs in sim.bench]
    # 段 1:虚拟持牌全量快照(含置入候选与升星连锁产物,聚合判定看全量,与池子过滤无关)。
    v_copies: dict[str, list[int]] = {}
    for u in (*(bench_slot_unit(b) for b in v_bench), *sim.field):
        if u is not None and u.char_id:
            v_copies.setdefault(str(u.char_id), []).append(
                int(u.star or 1))
    # 段 2:优先级装配——档 1 名集 = 定型名集减候选名。
    ctx = assemble_priority_context(
        session, gs,
        deployed_names=frozenset(target) - {name},
        held_copies=v_copies,
        rng=priority_rng_of(session, config))
    # 段 3:让位池 = 部署外全集(定型内件、系统件不入池;field 撤下件 =
    # 虚拟定型换人后被移出定型的在场件,照常入池)。
    target_names = frozenset(target)
    units: list[HeldUnit | ShopUnit] = []
    for orig, bs in sim.bench:
        if orig >= base_bench_len:
            continue   # 置入的新牌 = 由 ShopUnit 承载,不双计
        u = bench_slot_unit(bs)
        if u is None or not u.char_id:
            continue
        if predicates.is_unsellable_system_unit(str(u.char_id)):
            continue
        if str(u.char_id) in target_names:
            continue   # 档 1(部署定型内,按名命中)不入让位池
        units.append(HeldUnit(
            str(u.char_id), int(u.star or 1), orig, False,
            cost=(effective_cost(gs, str(u.char_id)) or None)))
    for _di, u in enumerate(sim.field):
        if u is None or not u.char_id:
            continue
        if predicates.is_unsellable_system_unit(str(u.char_id)):
            continue
        if str(u.char_id) in target_names:
            continue
        units.append(HeldUnit(
            str(u.char_id), int(u.star or 1), _di, True,
            cost=(effective_cost(gs, str(u.char_id)) or None)))
    units.append(ShopUnit(name, star, cost))
    return ctx, units


def priority_rng_of(session: object,
                    config: object | None = None) -> random.Random:
    """随机流读口:session 宿主自带 rng 槽(StrategySession 形态)直用;
    否则按 ``config.strategy_seed`` 播种局级流并挂策略器状态 scratch
    (键见 :data:`_PRIORITY_RNG_SCRATCH_KEY`),同 seed 同局同序;
    config 缺席帧 None→0(与策略器构造段缺省播法同值)。
    """
    host = getattr(session, 'rng', None)
    if isinstance(host, random.Random):
        return host
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
        state_of,
    )
    st = state_of(session)
    rng = st.scratch.get(_PRIORITY_RNG_SCRATCH_KEY)
    if not isinstance(rng, random.Random):
        seed = getattr(config, 'strategy_seed', None)
        rng = random.Random(seed if seed is not None else 0)
        st.scratch[_PRIORITY_RNG_SCRATCH_KEY] = rng
    return rng


def _member_names(ctx: PriorityContext) -> frozenset[str]:
    """成员档(2/3/4/5/7)阵容成员名单:终局锁定帧 = 锁定线名单;
    未锁定帧 = 实候选三线成员并集 ∪ 过渡层贡献名单。"""
    if ctx.line_view.locked:
        return frozenset(ctx.line_view.members) | frozenset(ctx.recipe_members)
    return frozenset(ctx.candidate_members) | frozenset(ctx.recipe_members)


def _unit_cost(unit: HeldUnit | ShopUnit) -> int:
    """牌的费用档(档 6/档 10 判定输入):商店牌 = 牌面自报费用;手持牌 =
    牌面实费档(HeldUnit.cost,缺省回退注册表现查起始费)。未知名/缺值
    按中费 3 保守估。"""
    if isinstance(unit, ShopUnit):
        return int(unit.cost)
    if unit.cost is not None:
        return int(unit.cost)
    ch = get_char(unit.name)
    return int(ch.cost) if ch is not None and ch.cost else 3


def _refund_loss(unit: HeldUnit | ShopUnit) -> int:
    """档内并列金币 tie-break 键:再购同件成本 − 卖出退金(合成手续费的损失)。
    1★ 全额退损失 0 最优,2★+ 折价损失 1——同档并列时选不亏的卖;
    键内取负号(损失大 = 后卖)。"""
    cost = _unit_cost(unit)
    star = int(unit.star or 1)
    return cost * star_base_copies(star) - sell_refund(star, cost)


def _tier7_bond_member(name: str) -> bool:
    """档 9 成员判定:角色自报 factions/schools 与 TIER7_BOND_NAMES 求交
    (函数名沿用旧档号 7,判定对象已是档 9)。"""
    ch = get_char(name)
    if ch is None:
        return False
    return bool((set(ch.factions) | set(ch.schools)) & TIER7_BOND_NAMES)


def interest_exempt_member(name: str, ctx: PriorityContext) -> bool:
    """凑息卖出豁免谓词:线内成员 ∧ 手持 ∧ 星未达目标
    (``is_member ∧ max_star < max(need, 2)``;need ≤ 1 底线两星,
    need ≥ 2 按目标星)。仅供利息动机卖出场景(节末凑息候选池过滤)消费;
    被迫类卖出(溢出/晶矿/获取让位)全员参与统一序列,禁挂本谓词。"""
    copies = ctx.held_copies.get(name, [])
    if not copies:
        return False   # 非手持(档 5 店内未获取件)不豁免——卖出池只有手持件,防御位
    max_star = max(copies)
    need = ctx.need_star_by_member.get(name, 1)
    return name in _member_names(ctx) and max_star < max(need, 2)


def is_kept_unit(unit: HeldUnit | ShopUnit, unit_star: int,
                 copies: list[int]) -> bool:
    """保留张谓词(档 2/档 4 完成品保护共用):本张星级 == 名下最高星 且 该
    最高星仅此一张(``copies`` = 该名全部副本星级聚合快照)。同星多张时全部
    不属保留张,任一张卖出后剩余最高星张自动恢复保留身份。仅 HeldUnit 可为
    保留张,ShopUnit 恒 False——将获取的候选不享受完成品保护,「末位 =
    候选 → 放弃买入」分支保持可达。
    """
    if not isinstance(unit, HeldUnit):
        return False
    max_star = max(copies) if copies else 0
    return unit_star == max_star and copies.count(max_star) == 1


def sort_key(unit: HeldUnit | ShopUnit,
             ctx: PriorityContext) -> PriorityKey:
    """统一优先级排序键:十档判定按序命中即出 + 档内键 + 退金损失 + 在手旗标 +
    随机尾键;key 大者先卖(「后卖」类属性取小键、「先卖」类属性取大键)。
    在手旗标 手持 = 0 / 将获取 = 1;随机尾键 = ctx.rng 现抽,仅全部子键相等
    时参与定序。落档边界:「名下最高星/总星级数」以角色名聚合全部在场+备战
    副本,排序单位 = 单张牌;档 10 概率分档按概率值,同值并入同档低费先卖。
    """
    name = unit.name
    in_hand = 0 if isinstance(unit, HeldUnit) else 1
    tail = ctx.rng.random()
    copies = ctx.held_copies.get(name, [])
    max_star = max(copies) if copies else 0
    total_star = sum(copies)
    unit_star = int(unit.star or 1)
    # 退金损失取负入键(损失大 = 后卖):仅同档现行键全并列时参与定序。
    refund_loss = -_refund_loss(unit)
    is_member = name in _member_names(ctx)
    # 档 1 部署定型需要出战的(按角色名命中)。获取让位评估例外:将获取的
    # 候选不进 deployed_names——保护它会让「末位 = 候选 → 放弃买入」分支
    # 变成不可达。
    if name in ctx.deployed_names:
        return (1, refund_loss, in_hand, tail)
    # 档 2 完成品保护:need≥2 且已达标成员的保留张(名下最高星的唯一一张,
    # 含超额如 3★);达标名下的冗余副本(低星/同星多张)落兜底档 10。
    need = ctx.need_star_by_member.get(name, 1)
    if is_member and need >= 2 and max_star >= need \
            and is_kept_unit(unit, unit_star, copies):
        return (2, ctx.member_rank.get(name, RANK_TRANSITION_BOTTOM),
                -total_star, -unit_star, refund_loss, in_hand, tail)
    # 档 3 有星级要求(need ≥ 2)但还没升到目标星;need = 1 即无升星要求,
    # 未持落档 5、已持未到两星落档 7。
    if is_member and need >= 2 and max_star < need:
        return (3, ctx.member_rank.get(name, RANK_TRANSITION_BOTTOM),
                -total_star, -unit_star, refund_loss, in_hand, tail)
    # 档 4 完成品保护:need≤1(无星级要求)成员到两星后的保留张,按实际
    # 最高星受保;凑两星中间态(max_star<2)不入本档,走档 7。
    if is_member and need <= 1 and max_star >= 2 \
            and is_kept_unit(unit, unit_star, copies):
        return (4, ctx.member_rank.get(name, RANK_TRANSITION_BOTTOM),
                -total_star, -unit_star, refund_loss, in_hand, tail)
    # 档 5 阵容成员还没获取任何副本(仅商店牌可命中:手持牌自身即副本)。
    if is_member and not copies:
        return (5, ctx.member_rank.get(name, RANK_TRANSITION_BOTTOM),
                refund_loss, in_hand, tail)
    # 档 6 费用档等于当前升星目标实费档的牌(压牌库价值;阵容成员各归
    # 档 2/3/4/7,本档不收);目标为 None 本档为空。
    if ctx.stay_target is not None and not is_member \
            and _unit_cost(unit) == ctx.stay_target[2]:
        return (6, -unit_star, refund_loss, in_hand, tail)
    # 档 7 成员已获取、无星级要求(need ≤ 1)、还没到两星(凑两星过程保护)。
    if is_member and copies and need <= 1 and max_star < 2:
        return (7, ctx.member_rank.get(name, RANK_TRANSITION_BOTTOM),
                -total_star, refund_loss, in_hand, tail)
    # 档 8 万金油名单还没到两星(全线留用层;到两星掉兜底档 10)。
    if name in CROSS_LINE_KEEP_NAMES and max_star < 2:
        return (8, -total_star, refund_loss, in_hand, tail)
    # 档 9 buff/debuff 羁绊成员还没到两星(到两星掉兜底档 10)。
    if _tier7_bond_member(name) and max_star < 2:
        return (9, -total_star, refund_loss, in_hand, tail)
    # 档 10 兜底:概率高者先卖(容易再遇),同概率档并入同档、低费先卖,
    # 星级高者后卖。
    prob = refresh_prob(ctx.level, _unit_cost(unit))
    return (10, prob, -_unit_cost(unit), -unit_star,
            refund_loss, in_hand, tail)


def sell_order_with_keys(
        units: list[HeldUnit | ShopUnit],
        ctx: PriorityContext) -> list[tuple[HeldUnit | ShopUnit, PriorityKey]]:
    """统一让位序列带排序键:返回按键升序的 ``(单位, 排序键)`` 列表
    (末位 = 最先让路)。观测消费位从键分量直读:档位 = 键首分量,
    尾键命中 = 池内存在另一件键去尾后与本件全同。
    """
    keyed = [(u, sort_key(u, ctx)) for u in units]
    keyed.sort(key=lambda p: p[1])
    return keyed


def sell_order(units: list[HeldUnit | ShopUnit],
               ctx: PriorityContext) -> list[HeldUnit | ShopUnit]:
    """统一让位序列:返回从「最不该卖」到「最先让路」的升序序列
    (末位 = 最先让路),消费位从末位向前取用。注意:逐牌调 sort_key
    会推进随机流,同 seed 下同输入同序、跨次调用不保证逐位复现。"""
    return [u for u, _k in sell_order_with_keys(units, ctx)]
