"""统一部署搜索(评分制;部署判据件,策略层 mandate_v1):回答「谁上场、去哪一排、选哪颗星」,输出 target_board = {角色名: (排, 选定星)}。
段 0 枚举准备 → 段 1 圈人骨架 → 段 2 补人候选 → 段 3 全量终评取优;评分三层 L1(10⁹)> L2(10⁶,仅锁定窗)> L3 计数制。
金币维零交互(CW 部署免费);rng 由局面哈希播种。
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_bond_equips import (
    achieved_tiers,
    counts_star3_only,
    recount_activation_tagged,
    unit_bond_tags,
)
from sr_od.application.currency_war.kernel.cw_comps import (
    carry_anchor,
    named_units,
    parse_char_position,
)
from sr_od.application.currency_war.kernel.cw_deploy_logic import (
    _bonds_named,
    board_unique_key,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    unit_worn_items,
)
from sr_od.application.currency_war.kernel.cw_intention import (
    transition_active_entries,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.priority import (
    CROSS_LINE_KEEP_NAMES,
    TIER7_BOND_NAMES,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
    deploy_row_pref,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import Comp
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        MandateFrame,
    )

_CW = CurrencyWarService()

# ===== 隔离常量 =====
# 层间数量级隔离:高层任意正分 > 低层满分。L1 两层支配编码:named 层
# (点名件在场率)×10⁹ 严格支配档位层 ×10⁸;层间严格性数据边界 = 过渡 core 规模 m ≤ 9。
_L1_NAMED_SCALE: float = 1_000_000_000.0   # L1 named 层(点名件在场率)满分域
_L1_TIER_SCALE: float = 100_000_000.0      # L1 档位层(羁绊完成度)满分域
_L1_SCALE: float = 1_000_000_000.0         # L1 空羁绊线 members 承载支满分域(仅锁定窗,同 10⁹ 数值不同语义)
_L2_SCALE: float = 1_000_000.0        # L2 锁定非核心满分域(仅锁定窗)
_L3_BUFF_DEBUFF: int = 3
_L3_UNIVERSAL: int = 2
_L3_OTHER: int = 1


@dataclass(frozen=True)
class SearchUnit:
    """枚举基本单位(段 0 产物;唯一性键归一)。
    [索引定义] origin = 'board'(现役场上,带现排)| 'bench';star = 落场后形态星级(银狼 3★ 上场即 1★);raw_star = 换算前的星级,羁绊的激活计数读它(档位按单位自己的星级算,不吃形态换算)。
    key = 唯一性键(开拓者各排形态归一);char_id 空 = None 未知件,段 0 已剔除,不出现在 units。
    """

    key: str
    char_id: str
    star: int
    origin: str
    row: str          # 现排('front'|'back';bench 件 '')
    uid: int | None   # 环境发放实例号(锁匹配;购入/观察件 None)
    raw_star: int     # 换算前的星级(上阵行 / 购入上报时单位自己的星级,装配时快照;必填,漏传在构造时报错)
    equips: tuple[str, ...] = ()   # 卡片下面装备位的装备(羁绊标签装备贡献输入,unit_bond_tags)
    corner_equip: str | None = None   # 卡片左上角件名(None = 没有;经 unit_worn_items 与 equips 同口径进羁绊贡献与排序键贡献)


@dataclass(frozen=True)
class DeploySearchPanel:
    """搜索输入面板(鸭子类型:按状态容器读口全列取值)。
    生产装配 = :func:`build_deploy_panel`;虚拟重算(获取让位评估 /
    can_deploy_single 快照+X)= 调用方替换 ``units``/``current_board``
    后自构同型面板。
    """

    units: tuple[SearchUnit, ...]
    """枚举单位全集(段 0 已过滤:上场锁件不入此集——它们不
    参与任何候选板)。"""
    k_budget: int
    """真人可上场数 = max_units_of − 场上召唤物/系统件 − 场上未知件
    (召唤物占 K——用户确认 2026-10-30)。"""
    front_capacity: int
    back_capacity: int
    """排容量:front 恒 4;back = back_capacity_of − 后排召唤物/未知件
    占格(段 3 排分配扣减,正本 §1.2 段 3 D2-8/D9-2)。"""
    locked: bool                       # 锁定窗(line_members_view.locked)
    locked_comp: Comp | None           # 锁定线(target_comp;锁定窗非空)
    candidate_comps: tuple[Comp, ...]  # 未终局锁定帧终局候选族(候选三线)
    transition_comps: tuple[Comp, ...]
    """未终局锁定帧过渡层条目族(锁定条目在前,候选序跟随;
    cw_intention.transition_active_entries 单一源——终局锁定帧
    过渡层退役恒空元组)。"""
    current_board: dict[str, str]
    """现板面(名 → 现排;稳定键输入 = 与现板面一致数,名+排粒度)。"""


# ===== 评分函数 =====


def _fallback_tier_index(bond: str, head_count: int) -> int:
    """人数阈值 → 档序(trait_by_name.tiers 中 ≥ 人数的最小档序;1 基)。
    Comp.faction_reqs 各档值 = 人数阈值,档位完成度分母 = 该人数对应档序。"""
    tiers = _CW.trait_by_name[bond].tiers if bond in _CW.trait_by_name else ()
    for i, t in enumerate(tiers, start=1):
        if t >= head_count:
            return i
    return len(tiers) or 1


def _achieved_tiers(bond: str, count: int) -> int:
    """激活计数 → 激活到第几档(0 = 一档未成)。
    档位亮不亮看注册表 count_mode:恰好型的羁绊要计数等于档位,其余到档位就亮。
    """
    return achieved_tiers(bond, count)


def _tags_of(u: SearchUnit,
             cache: dict[str, tuple[str, ...]] | None = None) -> tuple[str, ...]:
    """搜索单位的羁绊标签(有缓存走缓存;标签只依赖单位自身)。"""
    if cache is not None and u.char_id in cache:
        return cache[u.char_id]
    tags = unit_bond_tags(u)
    if cache is not None:
        cache[u.char_id] = tags
    return tags


def _tag_counts(units: list[SearchUnit],
                cache: dict[str, tuple[str, ...]] | None = None) \
        -> dict[str, int]:
    """板上单位的羁绊标签多集总和 = 人数(角色完成度读它);标签 =
    角色注册表出身 + 装备贡献(unit_bond_tags)。
    ``cache`` = 板外预计算的单位标签缓存(同板多次评估共用,标签只依赖单位自身)。
    """
    counts: dict[str, int] = {}
    for u in units:
        for tag in _tags_of(u, cache):
            counts[tag] = counts.get(tag, 0) + 1
    return counts


def _activation_counts(units: list[SearchUnit],
                       cache: dict[str, tuple[str, ...]] | None = None) \
        -> dict[str, int]:
    """板上单位的激活计数(已到档数读它):只数三星的羁绊只数 3 星的单位,
    带标签的单位不到 2 个不算激活。
    星级读换算前的 ``raw_star``,不吃形态换算;人数型羁绊的激活计数就是人数。
    """
    return recount_activation_tagged(
        (_tags_of(u, cache), u.raw_star) for u in units)


def _line_form_tier_groups(comp: Comp | None) -> tuple[tuple[str, ...], ...]:
    """线的 L1 键组:档 0 每键一组(终局候选/终局锁定/过渡条目同构)。"""
    if comp is None:
        return ()
    return tuple((k,) for k in comp.core_faction_reqs)


def selection_score(panel: DeploySearchPanel,
                    units: list[SearchUnit],
                    line_comp: Comp | None,
                    line_keys: tuple[str, ...],
                    tag_cache: dict[str, tuple[str, ...]] | None = None,
                    ) -> tuple[float, float, int]:
    """选人分全量终评(段 3 对每个完整候选板重算;DP 组得分只是候选生成内部度量,本函数才是最终板面分)。返回 (L1, L2, L3) 三层分数,层间数量级隔离,调用方字典序承载:
    L1 = named 层(点名件在场率)× 10⁹ + 档位层(角色完成度 × 档位完成度加权平均,权重 = 目标档激活人数)× 10⁸;L2 = 加分层档位完成度加权平均 × 10⁶(仅锁定窗,键集 = 仅 bonus_faction_reqs,flex_factions 恒 L3);L3 = 计数制单位序(羁绊键按已达档、万金油按件)。
    角色完成度读 _tag_counts,已到档数读 _activation_counts;空羁绊线分支见函数体。
    """
    counts = _tag_counts(units, tag_cache)
    activation = _activation_counts(units, tag_cache)
    names = {u.char_id for u in units}
    locked = panel.locked

    l1 = 0.0
    comp: Comp | None = None
    groups: tuple[tuple[str, ...], ...] = ()
    if locked:
        comp = panel.locked_comp
        groups = _line_form_tier_groups(comp)
    elif line_keys:
        comp = line_comp
        if comp is not None:
            groups = _line_form_tier_groups(comp)
        else:
            # 无 Comp 上下文的裸键组(生产路径均以 Comp 入枚举,此为防御分支)。
            groups = tuple((k,) for k in line_keys)
    if groups:
        l1_num = 0.0
        l1_den = 0
        for group in groups:
            best_f = 0.0
            best_w = 1
            for k in group:
                if comp is not None and k in comp.core_faction_reqs:
                    # 终局候选/终局锁定/过渡条目在此同构:档位完成度经注册表档序换算。
                    head = int(comp.core_faction_reqs.get(k, 1))
                    w = max(head, 1)
                    tier_target = _fallback_tier_index(k, head)
                    ach = _achieved_tiers(k, activation.get(k, 0))
                    tier_done = ach / max(tier_target, 1)
                    char_done = min(counts.get(k, 0) / max(head, 1), 1.0)
                    f = char_done * tier_done
                if f * w > best_f * best_w:
                    best_f, best_w = f, w
            l1_num += best_f * best_w
            l1_den += best_w
        tier_rate = (l1_num / l1_den) if l1_den else 0.0
        # named 层 = 点名件在场率,独立分子分母,不进档位层加权平均
        # (named_units:终局单定义件 = core[0],过渡 core 全员;
        # 无 Comp 上下文 → 无点名件,named_rate = 0)。
        named = named_units(comp)
        named_rate = (sum(1 for n_ in named if n_ in names)
                      / len(named)) if named else 0.0
        l1 = named_rate * _L1_NAMED_SCALE + tier_rate * _L1_TIER_SCALE
    elif locked and comp is not None:
        # 空羁绊线(反甲流,档 0 空 ∧ factions=[]):L1 = 成员在场率
        # (分母 = core∪shared 总数),保持 10⁹ 域;不挂 named 层
        # ——members 分子已含定义件,挂则双计。
        members = set(comp.members)
        l1_den = max(len(members), 1)
        l1_num = float(len(members & names))
        l1 = (l1_num / l1_den) * _L1_SCALE

    # ---- L2(锁定线非核心羁绊层,键集 = 仅 bonus_faction_reqs,仅锁定窗)----
    l2 = 0.0
    if locked and panel.locked_comp is not None:
        sub = panel.locked_comp.bonus_faction_reqs
        if sub:
            num = 0.0
            den = 0
            for k, v in sub.items():
                head = int(v)   # 建库校验⑤钉死正整数
                tier_target = _fallback_tier_index(k, head)
                ach = _achieved_tiers(k, activation.get(k, 0))
                w = max(head, 1)
                num += (ach / max(tier_target, 1)) * w
                den += w
            l2 = (num / den) * _L2_SCALE if den else 0.0

    # ---- L3(普通层计数制;一键单归属:更高层键 L3 计分抑制)----
    l1_key_set: set[str] = set()
    for g in groups:
        l1_key_set.update(g)
    l2_key_set: set[str] = set(
        panel.locked_comp.bonus_faction_reqs if locked
        and panel.locked_comp is not None else ())
    l3 = 0
    for bond, cnt in activation.items():
        if bond in l1_key_set or bond in l2_key_set:
            continue   # 单归属:L1/L2 键 L3 计分抑制
        ach = _achieved_tiers(bond, cnt)
        if ach <= 0:
            continue
        coef = (_L3_BUFF_DEBUFF if bond in TIER7_BOND_NAMES
                else _L3_OTHER)
        l3 += ach * coef
    # 万金油按件计(DF-2:万金油组无档结构,按件 ×2)。
    for u in units:
        if u.char_id in CROSS_LINE_KEEP_NAMES:
            l3 += _L3_UNIVERSAL
    return l1, l2, l3


# ============================================================ 段 1/2/3


def _unit_sort_key(u: SearchUnit, comp_pos: Comp | None,
                   current_board: dict[str, str]) -> tuple:
    """组内/骨架内选件序:贡献量分档(卡带双计件贡献 2 > 普通件 1;左上角件
    与下面装备位同口径进贡献判定)→ 件级排偏好序(deploy_row_pref)
    → 稳定键(现板在场优先)→ 名字序。"""
    from sr_od.application.currency_war.kernel.cw_bond_equips import (
        equip_bond_grants,
    )
    worn = unit_worn_items(u)
    contrib = 2 if any(equip_bond_grants(e) for e in worn) else 1
    pref = deploy_row_pref(u.char_id, comp_pos)
    stable = 0 if current_board.get(u.char_id) else 1
    return (-contrib, 0 if pref == 'front' else 1, stable, u.char_id)


def _prefix_cuts(pool: list[SearchUnit], keys: tuple[str, ...]) \
        -> list[int]:
    """骨架前缀截断点集合 = 每键各档激活人数 + 全取(档位形态集合);
    空键集(空羁绊线)时全前缀——无档位基准点,按池序逐件渐进全枚举。"""
    cuts: set[int] = {0, len(pool)}
    if not keys:
        cuts.update(range(len(pool) + 1))
    for k in keys:
        tiers = _CW.trait_by_name[k].tiers if k in _CW.trait_by_name else ()
        for t in tiers:
            if t <= len(pool):
                cuts.add(t)
    return sorted(c for c in cuts if c <= len(pool))


def _assign_rows(members: list[SearchUnit], panel: DeploySearchPanel,
                 comp_pos: Comp | None) -> dict[str, str] | None:
    """段 3 排分配:char_positions 强制 → 场上件现排滞回 →
    deploy_row_pref → back 兜底,加前排保证/前后排容量/开拓者形态
    排约束;溢出时按站位分损失最小者让位,不可解 → None。
    现排滞回:场上件的排偏好起点 = 现排,等分板上现板保持原排;
    char_positions 强制仍最高优先。"""
    cp = (getattr(comp_pos, 'char_positions', None) or {})
    prefs: dict[str, str] = {}
    for u in members:
        hit = cp.get(u.char_id)
        if hit is not None:
            # 槽位级值('front@0' 类)经 parse 取排:排分配只消费排维,
            # 槽位维由 target 第三元承载。
            prefs[u.char_id] = parse_char_position(hit)[0]
        elif u.origin == 'board' and u.row in ('front', 'back'):
            prefs[u.char_id] = u.row
        else:
            prefs[u.char_id] = deploy_row_pref(u.char_id, comp_pos)
    front = [u for u in members if prefs[u.char_id] == 'front']
    back = [u for u in members if prefs[u.char_id] == 'back']
    # 前排保证(出战硬要求前排有角色):前排空 → 从 back(空则全员)挑一人转前排。
    if not front and members:
        sacrifice = min(back or members,
                        key=lambda u: u.char_id)
        front.append(sacrifice)
        if sacrifice in back:
            back.remove(sacrifice)
    # 容量溢出让位:无 char_positions 强制的软偏好件先让;迁移必须无条件(对侧空也迁)
    # ——加「对侧非空」前置会让纯单排偏好板卡死在溢出态。两排全溢出 = K 超物理容(结构不可达,防御)。
    def _soft(u: SearchUnit, row: str) -> int:
        hit = cp.get(u.char_id)
        return 1 if (hit is not None
                     and parse_char_position(hit)[0] == row) else 0
    guard = len(members) + 2
    while (len(front) > panel.front_capacity
           or len(back) > panel.back_capacity) and guard > 0:
        guard -= 1
        if len(front) > panel.front_capacity:
            mv = max(front, key=lambda u: (_soft(u, 'front'), u.char_id))
            front.remove(mv)
            back.append(mv)
        elif len(back) > panel.back_capacity:
            mv = max(back, key=lambda u: (_soft(u, 'back'), u.char_id))
            back.remove(mv)
            front.append(mv)
        else:
            break
    if len(front) > panel.front_capacity \
            or len(back) > panel.back_capacity:
        return None
    rows: dict[str, str] = {}
    for u in front:
        rows[u.char_id] = 'front'
    for u in back:
        rows[u.char_id] = 'back'
    return rows


def _position_score(members: list[SearchUnit], rows: dict[str, str],
                    comp_pos: Comp | None,
                    current_board: dict[str, str]) -> tuple[int, int]:
    """(站位分, 稳定键):站位分 = 分配排对偏好起点(char_positions
    强制 > 场上件现排滞回 > deploy_row_pref,与 :func:`_assign_rows`
    同一 prefs 序)的符合数;稳定键 = 与现板面一致数(名+排粒度,
    星维不进——星变更本就该动板)。"""
    cp = (getattr(comp_pos, 'char_positions', None) or {})
    pos = 0
    for u in members:
        hit = cp.get(u.char_id)
        if hit is not None:
            want = parse_char_position(hit)[0]
        elif u.origin == 'board' and u.row in ('front', 'back'):
            want = u.row
        else:
            want = deploy_row_pref(u.char_id, comp_pos)
        if rows.get(u.char_id) == want:
            pos += 1
    stable = sum(
        1 for u in members
        if current_board.get(u.char_id) == rows.get(u.char_id))
    return pos, stable


def _situation_seed(panel: DeploySearchPanel) -> int:
    """局面哈希播种:同一局面 → 同一 rng 序(跨帧稳定,同帧多次搜索共享同序)。
    哈希用稳定摘要(zlib.crc32),禁裸 ``hash()``——Python 字符串哈希按
    进程随机化(PYTHONHASHSEED),裸哈希会让同 seed 的 sim 轨迹跨进程漂移。"""
    import zlib
    material = ','.join(sorted(
        f'{u.char_id}:{u.star}:{u.origin}' for u in panel.units))
    material += f'|k{panel.k_budget}|f{panel.front_capacity}' \
                f'|b{panel.back_capacity}|lk{int(panel.locked)}' \
                f'|c{len(panel.candidate_comps)}'
    return zlib.crc32(material.encode('utf-8')) & 0xFFFFFFFF


def search_deploy_target(panel: DeploySearchPanel,
                         margin_out: dict | None = None,
                         ) -> dict[str, tuple[str, int]]:
    """统一部署搜索主入口(三段;纯函数零 IO)。返回 target_board = {角色名: (排, 选定星, 槽位或 None)}:槽位 = char_positions 槽位级登记的排内 1 基槽号,None = 执行层自适应落位。
    候选全不可排(容量矛盾)→ 返回空 dict,消费端按现板定型。
    margin_out = 可选次名分量收集出参(挑边差距遥测):传入非 None dict 且搜索成功时填值;缺省 None 不收集;搜索返 {} 时保持空。
    """
    rng = random.Random(_situation_seed(panel))
    comp_pos = panel.locked_comp if panel.locked else None
    tag_cache: dict[str, tuple[str, ...]] = {}

    # ---- 段 1 圈人(骨架 = 档位形态集合)----
    def _pool_of(keys: tuple[str, ...],
                 member_names: frozenset[str]) -> list[SearchUnit]:
        """体系/线骨架件池:羁绊标签 ∩ 键系 ∪ 线名单成员,骨架内按选件序
        排序(锁定窗核心优先逐档:定义件 > core > shared > 标签件)。"""
        comp = panel.locked_comp if panel.locked else None
        anchor = carry_anchor(comp) if comp is not None else ''
        core = set(comp.core_chars) if comp is not None else set()
        pool = [u for u in panel.units
                if (_bonds_named(u.char_id) & set(keys)
                    or u.char_id in member_names)]

        def _line_rank(u: SearchUnit) -> int:
            # 圈人分层仅锁定窗生效:未锁定帧恒 2(定义件/core 取自 locked_comp)。
            if not panel.locked:
                return 2
            if u.char_id == anchor:
                return 0
            if u.char_id in core:
                return 1
            return 2

        pool.sort(key=lambda u: (
            _line_rank(u),
            *_unit_sort_key(u, comp_pos, panel.current_board)))
        return pool

    def _line_keys_of(comp: Comp | None) -> tuple[str, ...]:
        if comp is None:
            return ()
        return tuple(dict.fromkeys(
            k for g in _line_form_tier_groups(comp) for k in g))

    def _member_names_of(comp: Comp | None) -> frozenset[str]:
        if comp is None:
            return frozenset()
        return frozenset(comp.members)


    skeletons: list[tuple[tuple[SearchUnit, ...], Comp | None,
                          tuple[str, ...]]] = []
    if panel.locked and panel.locked_comp is not None:
        comp = panel.locked_comp
        line_keys = _line_keys_of(comp)
        core_hand = {u.char_id for u in panel.units
                     if u.char_id in set(comp.core_chars)}
        if core_hand or not line_keys:
            pool = _pool_of(line_keys, _member_names_of(comp))
            for cut in _prefix_cuts(pool, line_keys):
                skeletons.append((tuple(pool[:cut]), comp, line_keys))
    else:
        # 未终局锁定:过渡层条目骨架 ∪ 终局候选三线,两类同构
        # (条目 Comp 喂评分,档位完成度经注册表档序;过渡条目在前)。
        for comp in panel.transition_comps:
            keys = _line_keys_of(comp)
            pool = _pool_of(keys, _member_names_of(comp))
            for cut in _prefix_cuts(pool, keys):
                skeletons.append((tuple(pool[:cut]), comp, keys))
        for comp in panel.candidate_comps:
            line_keys = _line_keys_of(comp)
            pool = _pool_of(line_keys, _member_names_of(comp))
            for cut in _prefix_cuts(pool, line_keys):
                skeletons.append((tuple(pool[:cut]), comp, line_keys))
    skeletons.append(((), None, ()))   # 空骨架合法(全 L3 散件板)

    # ---- 段 2 补人(候选生成器,近似)----
    l1_keys_all: set[str] = set()
    if panel.locked and panel.locked_comp is not None:
        l1_keys_all.update(_line_keys_of(panel.locked_comp))
    l2_keys_all: set[str] = set(
        panel.locked_comp.bonus_faction_reqs if panel.locked
        and panel.locked_comp is not None else ())

    def _greedy_fill(skel: tuple[SearchUnit, ...],
                     line_keys: tuple[str, ...]) -> list[SearchUnit]:
        """线内件优先占席 + 分组单位序贪心补满:携带 L1/L2 键标签的剩余件
        先取至 K 上限(超出按线内序截断),其余席位按组单位序
        (buff/debuff > 万金油 > 其他羁绊 > 无标签)贪心。"""
        skel_keys = {u.key for u in skel}
        rest = [u for u in panel.units if u.key not in skel_keys]
        budget = panel.k_budget - len(skel)
        if budget <= 0:
            return list(skel)
        taken: list[SearchUnit] = []
        inline = [u for u in rest
                  if _bonds_named(u.char_id)
                  & (l1_keys_all | l2_keys_all | set(line_keys))]
        inline.sort(key=lambda u: _unit_sort_key(u, comp_pos,
                                                 panel.current_board))
        taken.extend(inline[:budget])
        rest2 = [u for u in rest if u not in taken]
        rest2.sort(key=lambda u: _unit_sort_key(u, comp_pos,
                                                panel.current_board))
        for u in rest2:
            if len(taken) >= budget:
                break
            taken.append(u)
        return [*skel, *taken]

    def _group_order_key(g: str, u: SearchUnit) -> tuple:
        """组内选件序。只数三星的羁绊组先比换算前的星级,高星在前——这种羁绊
        只有 3 星才开档,人口不够全上时要把 3 星的留下;星级相同再按通用单位序
        (现板在场的仍优先,不无故换人)。其余组就是通用单位序。"""
        base = _unit_sort_key(u, comp_pos, panel.current_board)
        return (-u.raw_star, base) if counts_star3_only(g) else base

    def _group_variants(skel: tuple[SearchUnit, ...]) \
            -> list[list[SearchUnit]]:
        """组取舍变体(近似 DP 的组间枚举:骨架 + 单组取满的候选,
        补「贪心序压过小组凑档」的覆盖面)。"""
        skel_keys = {u.key for u in skel}
        rest = [u for u in panel.units if u.key not in skel_keys]
        out: list[list[SearchUnit]] = []
        groups: dict[str, list[SearchUnit]] = {}
        for u in rest:
            bonds = _bonds_named(u.char_id)
            g = sorted(bonds)[0] if bonds else ''
            groups.setdefault(g, []).append(u)
        for _g, grp in sorted(groups.items()):
            if counts_star3_only(_g):
                # 只有只数三星的组要看星级;其余组保持面板顺序
                grp.sort(key=lambda u: _group_order_key(_g, u))
            grp = grp[:max(panel.k_budget - len(skel), 0)]
            if grp:
                out.append([*skel, *grp])
        return out

    def _contrib_of(u: SearchUnit) -> int:
        """件贡献量:卡带双计件 2 / 普通件 1(与 _unit_sort_key 首键同源,
        左上角件与下面装备位同口径一并计)。"""
        from sr_od.application.currency_war.kernel.cw_bond_equips import (
            equip_bond_grants,
        )
        worn = unit_worn_items(u)
        return 2 if any(equip_bond_grants(e) for e in worn) else 1

    def _dp_fill(skel: tuple[SearchUnit, ...],
                 line_keys: tuple[str, ...]) -> list[list[SearchUnit]]:
        """分组背包 DP 补人候选:骨架 + 线内件优先占席后,剩余席位按「羁绊分组 + 万金油特组」背包联合分配,补贪心序与单组变体都覆盖不到的多组部分凑档形态(两组各差 1-2 件成档时,贪心全局序可能致两组成档皆失,单组变体只保一组)。
        近似口径(段 3 全量终评兜底):组值 = 组键已达档增量 × L3 系数(按首标签归属单键计,件的次标签贡献不可见);万金油组按件 ×2。
        组内选件序 = _group_order_key(只数三星的组先比换算前的星级)→ _unit_sort_key;DP 取优后剩余席位按同序垫满。"""
        skel_keys = {u.key for u in skel}
        rest = [u for u in panel.units if u.key not in skel_keys]
        budget = panel.k_budget - len(skel)
        if budget <= 0 or not rest:
            return []

        def _srt(u: SearchUnit) -> tuple:
            return _unit_sort_key(u, comp_pos, panel.current_board)

        inline = [u for u in rest
                  if _bonds_named(u.char_id)
                  & (l1_keys_all | l2_keys_all | set(line_keys))]
        inline.sort(key=_srt)
        inline = inline[:budget]
        inline_keys = {u.key for u in inline}
        rest2 = [u for u in rest if u.key not in inline_keys]
        rest2.sort(key=_srt)
        rem_budget = budget - len(inline)
        if rem_budget <= 0:
            return []
        # 基线 = 骨架 ∪ 线内件:组值按含基线全部标签的计数算增量。
        base_units = [*skel, *inline]
        base_counts = _tag_counts(base_units, tag_cache)
        # 分组(首羁绊标签归属;万金油特组按件)。
        groups: dict[str, list[SearchUnit]] = {}
        for u in rest2:
            if u.char_id in CROSS_LINE_KEEP_NAMES:
                groups.setdefault('\0universal', []).append(u)
                continue
            bonds = _bonds_named(u.char_id)
            if bonds:
                groups.setdefault(sorted(bonds)[0], []).append(u)
        for g, grp in groups.items():
            grp.sort(key=lambda u: _group_order_key(g, u))

        def _l3_coef(bond: str) -> int:
            return (_L3_BUFF_DEBUFF if bond in TIER7_BOND_NAMES
                    else _L3_OTHER)

        def _group_values() -> dict[str, list[int]]:
            """每组各取件数 0..len 的组值(增量口径)。"""
            vals: dict[str, list[int]] = {}
            for g, grp in groups.items():
                vs = [0]
                if g == '\0universal':
                    for k in range(1, len(grp) + 1):
                        vs.append(_L3_UNIVERSAL * k)
                else:
                    if counts_star3_only(g):
                        # 只数三星的组键:星级门和上场人数的门都在 kernel 的激活计数
                        # 里,不用 k_eff 的近似——对「基线 + 这组前 k 件」整体重算。
                        base_ach = _achieved_tiers(
                            g, _activation_counts(base_units, tag_cache).get(g, 0))
                        for k in range(1, len(grp) + 1):
                            act = _activation_counts(
                                [*base_units, *grp[:k]], tag_cache).get(g, 0)
                            vs.append((_achieved_tiers(g, act) - base_ach)
                                      * _l3_coef(g))
                    else:
                        base = base_counts.get(g, 0)
                        for k in range(1, len(grp) + 1):
                            k_eff = sum(_contrib_of(u) for u in grp[:k])
                            delta = (_achieved_tiers(g, base + k_eff)
                                     - _achieved_tiers(g, base))
                            vs.append(delta * _l3_coef(g))
                vals[g] = vs
            return vals

        def _knapsack(vals: dict[str, list[int]],
                      ) -> dict[str, int]:
            """分组背包取件数:最大化 Σ组值,Σ件数 ≤ rem_budget;同值取更多件
            (满员优先,与垫满语义一致)。"""
            gnames = sorted(vals)
            # dp[b] = (最优值, 回溯取件数字典);b = 已用席位。
            dp: list[tuple[int, dict[str, int]]] = [
                (0, {}) for _ in range(rem_budget + 1)]
            for g in gnames:
                vs = vals[g]
                cap = len(vs) - 1
                ndp: list[tuple[int, dict[str, int]]] = [
                    (0, {}) for _ in range(rem_budget + 1)]
                for b in range(rem_budget + 1):
                    best = dp[b]
                    for k in range(0, min(cap, b) + 1):
                        cand_v = dp[b - k][0] + vs[k]
                        # 同值取更多件(贪心满员形态对齐;组序字典序
                        # 平局确定性)。
                        cand = (cand_v, dp[b - k][1] | {g: k})
                        if cand_v > best[0] or (cand_v == best[0]
                                                and k > best[1].get(g, 0)):
                            best = cand
                    ndp[b] = best
                dp = ndp
            # 全预算行 = 最优(dp 值对席位占用单调不减,组内同值取更多件)。
            return dp[rem_budget][1]

        out_boards: list[list[SearchUnit]] = []
        seen_mix: set[tuple] = set()
        for _phase in (False,):
            take = _knapsack(_group_values())
            chosen = [*inline]
            for g in sorted(take):
                for u in groups[g][:take[g]]:
                    chosen.append(u)
            # value-中性垫满(剩余席位按组单位序补满,形态与贪心一致)。
            chosen_keys = {u.key for u in chosen}
            for u in rest2:
                if len(chosen) >= budget:
                    break
                if u.key not in chosen_keys:
                    chosen.append(u)
            mix = tuple(sorted(u.key for u in chosen))
            if mix not in seen_mix and len(chosen) <= budget:
                seen_mix.add(mix)
                out_boards.append([*skel, *chosen])
        return out_boards

    candidates: list[tuple[tuple[SearchUnit, ...], Comp | None,
                           tuple[str, ...]]] = []
    for skel, comp, keys in skeletons:
        if len(skel) > panel.k_budget:
            continue
        full = _greedy_fill(skel, keys)
        candidates.append((tuple(full), comp, keys))
        if skel:
            candidates.append((skel, comp, keys))   # 仅骨架变体
        for variant in _group_variants(skel):
            candidates.append((tuple(variant), comp, keys))
        for variant in _dp_fill(skel, keys):
            candidates.append((tuple(variant), comp, keys))

    # 同板去重(成员键集 + 评估上下文)。
    dedup: dict[tuple, tuple[tuple[SearchUnit, ...], Comp | None,
                             tuple[str, ...]]] = {}
    for members, comp, keys in candidates:
        mk = tuple(sorted({u.key for u in members}))
        ctx = comp.name if comp is not None else keys
        dedup.setdefault((mk, ctx), (members, comp, keys))

    # ---- 段 3 评分取优(全量终评 + 排分配 + 字典序)----
    best_key: tuple | None = None
    best_out: tuple[tuple[SearchUnit, ...], dict[str, str]] | None = None
    # 次名分量并行收集(纯观测):条目 = (全排序键, 成员键集, 三层分, 排序板签名);
    # margin_out None 时零收集。
    _scored: list[tuple[tuple, frozenset[str], tuple[float, float, int],
                        list[str]]] = []
    for members, comp, keys in dedup.values():
        l1, l2, l3 = selection_score(panel, list(members), comp, keys,
                                     tag_cache)
        rows = _assign_rows(list(members), panel, comp_pos)
        if rows is None:
            continue
        pos, stable = _position_score(list(members), rows, comp_pos,
                                      panel.current_board)
        rng_tail = rng.random()
        key = (l1, l2, l3, pos, stable, rng_tail)
        if margin_out is not None:
            _scored.append((key, frozenset(u.key for u in members),
                            (l1, l2, l3),
                            sorted(u.char_id for u in members)))
        if best_key is None or key > best_key:
            best_key = key
            best_out = (members, rows)
    if best_out is None:
        return {}
    if margin_out is not None:
        # 挑战者 = 成员集与胜者不同的最高板(排序键与段 3 同款;
        # 同成员集不同 comp/keys 的板不算挑战者)。无挑战者 → 三键 null;
        # 三层全同(尾键决胜)→ 首异层 0/层差 0。
        _winner = max(_scored, key=lambda t: t[0])
        _chal = max((t for t in _scored if t[1] != _winner[1]),
                    key=lambda t: t[0], default=None)
        if _chal is None:
            margin_out.update(runner_up=None, first_diff_layer=None,
                              layer_gap=None)
        else:
            _layer, _gap = 0, 0
            for _i in range(3):
                if _winner[2][_i] != _chal[2][_i]:
                    _layer, _gap = _i + 1, _winner[2][_i] - _chal[2][_i]
                    break
            # layer_gap:首异层为 L1 时是 named(×10⁹)与档位层(×10⁸)的混合差
            # ——数值落 10⁹ 段 = 点名件在场率差,10⁸ 段 = 档位完成度差。
            margin_out.update(runner_up=_chal[3], first_diff_layer=_layer,
                              layer_gap=_gap)
    members, rows = best_out
    # target 第三元 = 槽位级登记的排内 1 基槽号(char_positions 经
    # parse_char_position;无登记/排级 = None → diff 执行层自适应落位)。
    # 槽位不进站位分/排分配(搜索只定排与成员,槽位是执行层落位约束)
    _cp = (getattr(comp_pos, 'char_positions', None) or {}) \
        if comp_pos is not None else {}
    _slots = {
        n: parse_char_position(v)[1] for n, v in _cp.items()}
    return {u.char_id: (rows[u.char_id], u.star,
                        _slots.get(u.char_id)) for u in members}



# ============================================================ 生产装配(段 0)


def build_deploy_panel(session: StrategySession, gs: GameState,
                       frame: MandateFrame | None = None,
                       ) -> DeploySearchPanel:
    """搜索面板生产装配(状态容器读口一次现取)。段 0 过滤在此执行:上场锁件不入枚举(虚拟件 uid=None 按名命中锁名单也视为锁,fail-closed);召唤物/系统件(SYSTEM_UNIT_ROSTER)固定后台末位剔除;未知身份件不入枚举但占 K 占格。
    无上场窗口硬约束:上场时机由骨架/L1 完成度自适应。
    """
    from sr_od.application.currency_war.kernel.cw_comps import get_comp
    from sr_od.application.currency_war.kernel.cw_economy import (
        effective_cost,
    )
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        back_capacity_of,
        bench_entries_of,
        deployed_rows_of,
        max_units_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.line_select import (
        compute_candidates,
        opening_ctx_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
        state_of,
    )

    st = state_of(session)
    # 锁定判据直读 session 的策略状态(target_comp 非空即锁定):
    # 虚拟路径调用方(shop 评估/sell_candidates)传 gs 当 session,
    # 不保证 gs.strategy_state 接入,不能走 state_of(gs)。
    locked = getattr(st, 'target_comp', None) is not None
    locked_comp = getattr(st, 'target_comp', None) if locked else None
    transition_comps = () if locked else transition_active_entries(st)
    candidate_comps: tuple = ()
    if not locked:
        held: set[str] = set()
        for u in _all_units(gs):
            if u.char_id:
                held.add(str(u.char_id))
        cand_names = compute_candidates(frozenset(held),
                                        opening_ctx_of(gs))
        candidate_comps = tuple(c for c in
                                (get_comp(n) for n in cand_names)
                                if c is not None)

    front, back = deployed_rows_of(gs)
    locks = tuple(gs.env_grant_deploy_locks.value or ())
    lock_uids = frozenset(uid for _c, uid, _u in locks)
    lock_names = frozenset(c for c, _uid, _u in locks)

    units: list[SearchUnit] = []
    system_on_board = 0
    unknown_on_board = 0
    back_cap_total = back_capacity_of(gs)
    system_in_back = 0
    unknown_in_back = 0
    lv999_tier = effective_cost(gs, '银狼LV.999')

    def _mk(cid: str, star: int, origin: str, row: str, uid: int | None,
            equips: tuple[str, ...],
            corner_equip: str | None) -> SearchUnit:
        # 银狼 3★ 上场即下档 1★;现档已到 5 费封顶时不降(恒等搬运)。
        eff_star = star
        if cid == '银狼LV.999' and star >= 3 and lv999_tier < 5:
            eff_star = 1
        from types import SimpleNamespace
        return SearchUnit(
            key=board_unique_key(SimpleNamespace(char_id=cid)) or cid,
            char_id=cid, star=eff_star, origin=origin, row=row, uid=uid,
            raw_star=star, equips=equips, corner_equip=corner_equip)

    for row, seq in (('front', front), ('back', back)):
        for u in seq:
            if u is None:
                continue
            cid = str(u.char_id or '')
            if not cid:
                unknown_on_board += 1
                if row == 'back':
                    unknown_in_back += 1
                continue
            if cid in _CW.system_unit_roster:
                # 召唤物/系统件(狸小虎族):固定后台,剔除出枚举但占 K 占格;
                # 判定口径与 predicates.is_unsellable_system_unit 对齐。
                system_on_board += 1
                if row == 'back':
                    system_in_back += 1
                continue
            if (getattr(u, 'uid', None) in lock_uids
                    and getattr(u, 'uid', None) is not None) \
                    or cid in lock_names:
                continue
            units.append(_mk(cid, int(u.star or 1), 'board', row,
                             getattr(u, 'uid', None),
                             tuple(getattr(u, 'equips', None) or ()),
                             getattr(u, 'corner_equip', None)))
    for b in bench_entries_of(gs):
        u = bench_slot_unit(b)
        if u is None or not (u.char_id or ''):
            continue
        cid = str(u.char_id)
        uid = getattr(u, 'uid', None)
        if (uid is not None and uid in lock_uids) or cid in lock_names:
            continue
        units.append(_mk(cid, int(u.star or 1), 'bench', '', uid,
                         tuple(getattr(u, 'equips', None) or ()),
                         getattr(u, 'corner_equip', None)))

    # 同键多副本取最高星(落场后形态比较;板上的低星副本自然落败)。
    by_key: dict[str, SearchUnit] = {}
    for u in units:
        cur = by_key.get(u.key)
        if cur is None or u.star > cur.star \
                or (u.star == cur.star and u.origin == 'board'):
            by_key[u.key] = u
    units = sorted(by_key.values(), key=lambda u: u.char_id)

    current_board = {
        str(u.char_id): row
        for row, seq in (('front', front), ('back', back))
        for u in seq if u is not None and u.char_id}
    return DeploySearchPanel(
        units=tuple(units),
        k_budget=max(max_units_of(gs) - system_on_board
                     - unknown_on_board, 0),
        front_capacity=4,
        back_capacity=max(back_cap_total - system_in_back
                          - unknown_in_back, 0),
        locked=locked,
        locked_comp=locked_comp,
        candidate_comps=candidate_comps,
        transition_comps=transition_comps,
        current_board=current_board,
    )


def _all_units(gs: GameState) -> list:
    """全持牌域(bench ∪ deployed)单位(候选线持有的证据输入)。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_entries_of,
        deployed_rows_of,
    )
    front, back = deployed_rows_of(gs)
    out = [u for u in (*front, *back) if u is not None]
    for b in bench_entries_of(gs):
        u = bench_slot_unit(b)
        if u is not None:
            out.append(u)
    return out


def panel_from_virtual(session: StrategySession, gs: GameState,
                       bench_slots: list, field_units: list,
                       ) -> DeploySearchPanel:
    """虚拟路径面板:生产面板读口 + 虚拟 bench/场上单位替换(获取让位评估 / can_deploy_single 快照用)。
    bench_slots = 虚拟 bench 槽位条目(升星连锁模拟产物,SimAcquisition.bench 的 BenchSlot);field_units = 虚拟场上单位(排映射 = 现板同名保持原排、新上者 back 兜底)。
    锁/容量过滤与生产装配同一管道。
    """
    panel = build_deploy_panel(session, gs)
    from sr_od.application.currency_war.kernel.cw_economy import (
        effective_cost,
    )
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    locks = tuple(gs.env_grant_deploy_locks.value or ())
    lock_uids = frozenset(uid for _c, uid, _u in locks)
    lock_names = frozenset(c for c, _uid, _u in locks)
    lv999_tier = effective_cost(gs, '银狼LV.999')

    def _mk(cid, star, origin, row, uid, equips, corner_equip):
        eff_star = star
        if cid == '银狼LV.999' and star >= 3 and lv999_tier < 5:
            eff_star = 1
        from types import SimpleNamespace
        return SearchUnit(
            key=board_unique_key(SimpleNamespace(char_id=cid)) or cid,
            char_id=cid, star=eff_star, origin=origin, row=row, uid=uid,
            raw_star=star, equips=equips, corner_equip=corner_equip)

    units: list[SearchUnit] = []
    for u in field_units:
        if u is None or not (u.char_id or ''):
            continue
        cid = str(u.char_id)
        uid = getattr(u, 'uid', None)
        if (uid is not None and uid in lock_uids) or cid in lock_names:
            continue
        units.append(_mk(cid, int(u.star or 1), 'board',
                         panel.current_board.get(cid, 'back'), uid,
                         tuple(getattr(u, 'equips', None) or ()),
                         getattr(u, 'corner_equip', None)))
    for b in bench_slots:
        u = bench_slot_unit(b) if b is not None else None
        if u is None or not (u.char_id or ''):
            continue
        cid = str(u.char_id)
        uid = getattr(u, 'uid', None)
        if (uid is not None and uid in lock_uids) or cid in lock_names:
            continue
        units.append(_mk(cid, int(u.star or 1), 'bench', '', uid,
                         tuple(getattr(u, 'equips', None) or ()),
                         getattr(u, 'corner_equip', None)))
    by_key: dict[str, SearchUnit] = {}
    for u in units:
        cur = by_key.get(u.key)
        if cur is None or u.star > cur.star \
                or (u.star == cur.star and u.origin == 'board'):
            by_key[u.key] = u
    units = sorted(by_key.values(), key=lambda u: u.char_id)
    return DeploySearchPanel(
        units=tuple(units),
        k_budget=panel.k_budget, front_capacity=panel.front_capacity,
        back_capacity=panel.back_capacity, locked=panel.locked,
        locked_comp=panel.locked_comp,
        candidate_comps=panel.candidate_comps,
        transition_comps=panel.transition_comps,
        current_board={
            str(u.char_id): panel.current_board.get(str(u.char_id), 'back')
            for u in field_units if u is not None and u.char_id})
