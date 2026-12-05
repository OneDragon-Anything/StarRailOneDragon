"""统一卖出候选评估器:一个评估函数服务全部卖出触发场景(溢出紧急处理/采晶矿前空位/节末凑息),输入 =(场景,状态容器状态),输出 = 按让位序排序的卖出候选或空。
各场景排序单一源 = ``criteria/priority.sell_order``(部署重排定型后的全局面序列,末位起取用,禁第二排序实现);部署定型内的牌 = 档 1 天然永不先卖。
循环防线与优先级正交(防操作空转):窗口段/L1 同轮禁卖/种子年龄豁免(常规面经 ``sell_exclusions`` 装配)+ 合成素材拒入守卫 + 空板止损守卫。
溢出场景全资格豁免(保命优先);凑息豁免为节末凑息场景参数:候选池剔除线内未达标成员(为利息绝对不可卖,非排序后移;池空 → 零卖出),被迫类卖出(溢出/晶矿/获取让位)不适用。
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_comps import get_comp
from sr_od.application.currency_war.kernel.cw_economy import (
    bench_char_cost,
    cap_resolved_of_session,
    effective_cost,
    next_interest_line,
    sell_refund,
)
from sr_od.application.currency_war.kernel.cw_exec_state import bench_slot_unit
from sr_od.application.currency_war.kernel.cw_game_state import (
    bench_entries_of,
    deployed_rows_of,
    gold_of,
    round_num_of,
    unit_is_unknown,
)
from sr_od.application.currency_war.kernel.cw_intention import (
    locked_buy_cap_hold,
    transition_member_union,
)
from sr_od.application.currency_war.kernel.cw_merge_simulate import (
    merge_material_reject_reason,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.sell_gate import (
    EMPTY_BOARD_SELL_GUARD_KEY,
    dead_pair_exit_release,
    empty_board_sell_blocked,
    sell_exclusions,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.session_scope import (
    line_members_view,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn import predicates

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
        Unit,
    )

# ============================================================ 场景注册表(三触发)


#: 资格面取值:``self_rescue_full`` = 自救扩展面(全放行,仅占位件物理门);
#: ``regular`` = 常规面(循环防线:窗口段/L1 同轮禁卖/种子年龄豁免经
#: sell_exclusions 装配 + 合成素材拒入守卫含释放集旁路)。
FACE_SELF_RESCUE: str = 'self_rescue_full'
FACE_REGULAR: str = 'regular'


@dataclass(frozen=True)
class SellSceneSpec:
    """一个卖出场景的参数行(三触发场景表);本表只声明场景间真实存在差异的参数。
    - ``face``:循环防线资格面(全资格豁免仅溢出;常规面防线清单见模块头);
    - ``cross_tier_only``:跨档止盈(节末凑息独有)——仅「单件退金 ≥ 到下一利息档缺口」的候选可卖,跨不了档零利息收益,一件不卖;
    - ``exempt_unmet_members``:凑息豁免(节末凑息独有)——候选池剔除线内未达标成员,池空零卖出;字段语义详见字段注;
    - ``legacy_channel``:通道标记(None = 不装配)。
    """

    scenario: str                # 场景 id(闭集成员)
    face: str                    # 循环防线资格面(FACE_* 闭集)
    legacy_channel: str | None   # 通道标记(None = 不装配)
    cross_tier_only: bool = False   # 跨档止盈(节末凑息)
    exempt_unmet_members: bool = False
    """凑息豁免(节末凑息独有;32 号稿 §9 凑息豁免):
    候选池剔除线内未达标成员(线内 ∧ 手持 ∧ 星未达目标,谓词单一源 =
    ``priority.interest_exempt_member``)——为利息绝对不可卖,非排序
    后移;达标线内件(完成品居档 2/4,冗余副本落兜底档)与非线内件照常参与。仅利息
    动机场景可声明 True;被迫类(溢出/晶矿/获取让位)恒 False
    (动机二分)。"""


#: 场景注册表(闭集,三触发三场景;禁再立筹资/凑金/腾位类场景——
#: 金不足与席满统一走获取让位评估)。
SCENE_SPECS: dict[str, SellSceneSpec] = {
    'self_rescue': SellSceneSpec(
        'self_rescue', FACE_SELF_RESCUE, None),
    'ore_make_room': SellSceneSpec(
        'ore_make_room', FACE_REGULAR, 'm4_fuel'),
    'node_end_interest': SellSceneSpec(
        'node_end_interest', FACE_REGULAR, 'interest',
        cross_tier_only=True, exempt_unmet_members=True),
}

#: 场景闭集:新场景必须先在此登记再接入调用,枚举外值抛错。
SELL_SCENARIOS: frozenset[str] = frozenset(SCENE_SPECS)

#: 候选池/资格面过滤后为空的拒因键;消费位按各自场景的「无候选」路径处置
#: (自救场景 = 点消耗品出路承接)。
REJECT_NO_CANDIDATES: str = 'no_candidates'

#: 凑息豁免剔光帧观测键:节末凑息跨档止盈后的可行池全为线内未达标成员、
#: 被豁免剔空 → 零卖出动作的帧计数。写点 = :func:`evaluate_sell_candidates`
#: (counters 载体);键名族登记 = telemetry/schema.py 键表节。
INTEREST_EXEMPT_DEPLETED_KEY: str = 'node_end_interest_exempt_depleted'


# ============================================================ 线内身份集


def sell_line_membership(gs: GameState) -> frozenset[str]:
    """卖出侧线内身份集:终局锁定 = 锁定线名单(``line_members_view``);未终局锁定 = 三线实候选成员并集 ∪ 过渡层贡献名单。
    过渡支读口 = ``cw_intention.transition_member_union``,与买面同源,禁各消费点自建第二份名单。
    候选名注册表解析失败跳过并告警——该线贡献空集(少排除 = 多可卖,保守方向)。
    """
    view = line_members_view(gs)
    names: set[str] = set()
    if view.locked:
        names |= set(view.members)
    else:
        for comp_name in state_of(gs).line_candidates:
            comp = get_comp(comp_name) if comp_name else None
            if comp is None:
                log.warning('[cw!][sell-cand] 候选线名解析失败(%s),该线成员不入线内集',
                            comp_name)
                continue
            names |= set(comp.members)
        # 过渡支:未终局锁定帧照常贡献;禁经 direction_comp_of 拼名单。
        names |= transition_member_union(state_of(gs))
    return frozenset(names)


# ============================================================ 评估器(三触发单一入口)


@dataclass(frozen=True)
class SellCandidate:
    """[索引定义] ``idx`` 坐标系随 ``zone`` 分域:``zone='bench'`` = 备战席紧缩占席序(``bench_entries_of`` 列表 0 基下标)。
    ``zone='deployed'`` = 上场紧缩行序(``deployed_rows_of`` 两行拼接〔前排在前〕的 0 基下标)。
    取值时机 = 评估帧现读(候选构造时快照)。
    """

    zone: str            # 'bench' | 'deployed'
    idx: int             # 状态容器内定位键(坐标系见类 docstring)
    unit: Unit           # 候选单位本体(frozen 值对象)
    char_id: str
    star: int
    tier: int | None = None
    """[观测载荷] 统一序列档位分量(``priority.sort_key`` 键首,1..10)。
    取值时机 = 评估帧排序时随键快照;None = 未观测形态(缺省,兼容
    旧构造)。判据零消费——仅供取用观测键(档位分布)读取。
    """
    rng_tail_hit: bool = False
    """[观测载荷] 随机尾键命中:池内存在另一件与本件排序键去尾后
    全同(等价牌群内部随机定序对本件实际生效,随机尾键契约 =
    skill strategy/32_unified_sell_priority.md §7)。
    取值时机同上;缺省 False = 未观测形态。判据零消费。"""


def _deployed_rows_indexed(gs: GameState) -> list[tuple[Unit, str, int]]:
    """上场域 (单位,排,紧缩行序下标) 枚举——候选 idx 的行序坐标系由
    本口单一承载。"""
    front, back = deployed_rows_of(gs)
    out: list[tuple[Unit, str, int]] = []
    idx = 0
    for u in front:
        if u is not None:
            out.append((u, 'front', idx))
            idx += 1
    for u in back:
        if u is not None:
            out.append((u, 'back', idx))
            idx += 1
    return out


def _held_cost(gs: GameState, name: str) -> int | None:
    """手持牌实费档供给(:attr:`HeldUnit.cost`;变费卡升费后现值)。
    未注册名读 0 → 返回 None,回退判据件注册表保守估。"""
    return effective_cost(gs, name) or None


def evaluate_sell_candidates(
        gs: GameState, scenario: str, *,
        counters: dict | None = None,
) -> tuple[tuple[SellCandidate, ...], str]:
    """统一卖出候选评估器(三触发单一入口):输入 =(场景,状态容器状态),输出 =(按让位序排序的候选元组,拒因键——候选非空恒 '',空候选暴露拒因);让位序 = 先卖到后卖,消费位取首位。
    ``tier``/``rng_tail_hit`` = 观测载荷(取用观测键的数据源,判据零消费);``counters`` = 遥测分键表(缺省 None = 守卫纯判读形态,豁免过滤照常、观测键不落)。
    """
    spec = SCENE_SPECS.get(scenario)
    if spec is None:
        raise ValueError(
            f'未知卖出场景 {scenario!r}:合法闭集 = {sorted(SELL_SCENARIOS)}'
            ' (acquisition §3;新场景先登记 SCENE_SPECS 再接入调用)')
    deployed_indexed = _deployed_rows_indexed(gs)
    deployed = [u for u, _row, _idx in deployed_indexed]
    if empty_board_sell_blocked(deployed, counters=counters):
        return (), EMPTY_BOARD_SELL_GUARD_KEY
    bench = bench_entries_of(gs)
    # —— 统一序列路径(部署重排定型 → 全局面序列)——
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        mandate,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        priority as crit_priority,
    )
    frame = mandate.snapshot_frame(gs)
    prep = mandate.assemble_prep_context(gs, gs, frame)
    # 部署定型返回 target_board = 名 → (排, 星);档 1 名集消费 = 键集。
    target_board = mandate.select_deployment(frame, prep)
    target = frozenset(target_board)
    ctx = crit_priority.assemble_priority_context(
        gs, gs, deployed_names=target,
        rng=crit_priority.priority_rng_of(gs))
    excl: frozenset[str] = frozenset()
    release: frozenset[str] = frozenset()
    if spec.face == FACE_REGULAR:
        # 循环防线装配(窗口段/L1 同轮禁卖/种子年龄豁免),禁在本层另设
        # 第二排除面;释放集 = 死库存对素材守卫旁路(dead_pair_exit_release)。
        line = sell_line_membership(gs)
        excl = sell_exclusions(
            gs, tuple(sorted(line)), channel=spec.legacy_channel,
            current_round=round_num_of(gs),
            cap_hold=locked_buy_cap_hold(gs))
        release = dead_pair_exit_release(
            gs, tuple(sorted(line)), bench, deployed,
            round_num_of(gs), cap_hold=locked_buy_cap_hold(gs))
    units: list[crit_priority.HeldUnit] = []
    cands: dict[tuple[str, int], SellCandidate] = {}
    # 档 1(部署定型内,按角色名命中)不进让位输出——部署定型内的牌永不先卖;
    # 备战位上的同名牌同受保护。板空边界:部署外候选真空帧 = 空输出,
    # 不向部署需要面借牌。
    for i, slot in enumerate(bench):
        if predicates.item_slot_unsellable(slot):
            continue
        unit = bench_slot_unit(slot)
        name = str(getattr(unit, 'char_id', '') or '') if unit else ''
        if unit is None or name == '':
            continue
        if predicates.is_unsellable_system_unit(name):
            # 系统召唤单位(cost=0)物理门:不可卖,且实费档缺失会按中费 3 估、
            # 产生无意义排序键。
            continue
        if name in target:
            continue
        if name in excl:
            continue
        if merge_material_reject_reason(
                name, int(getattr(unit, 'star', 1) or 1), bench,
                deployed) and name not in release:
            continue
        units.append(crit_priority.HeldUnit(
            name, int(getattr(unit, 'star', 1) or 1), i, False,
            cost=_held_cost(gs, name)))
        cands[('bench', i)] = SellCandidate(
            zone='bench', idx=i, unit=unit, char_id=name,
            star=int(getattr(unit, 'star', 1) or 1))
    # 场上支:部署定型内已被上道过滤,入池者仅部署重排挤下的换阵牺牲件。
    for unit, _row, idx in deployed_indexed:
        if unit_is_unknown(unit):
            continue
        name = str(unit.char_id or '')
        if name in target:
            continue
        if predicates.is_unsellable_system_unit(name):
            continue
        if name in excl:
            continue
        if merge_material_reject_reason(
                name, int(getattr(unit, 'star', 1) or 1), bench,
                deployed) and name not in release:
            continue
        units.append(crit_priority.HeldUnit(
            name, int(getattr(unit, 'star', 1) or 1), idx, True,
            cost=_held_cost(gs, name)))
        cands[('deployed', idx)] = SellCandidate(
            zone='deployed', idx=idx, unit=unit, char_id=name,
            star=int(getattr(unit, 'star', 1) or 1))
    if not units:
        return (), REJECT_NO_CANDIDATES
    # 排序与观测同键:带键排序回填观测载荷——档位 = 键首分量;
    # 随机尾键命中 = 池内存在另一件键去尾后与本件全同;
    # 键名族登记 = telemetry/schema.py 键表节。
    keyed = crit_priority.sell_order_with_keys(units, ctx)
    _prefixes = [k[:-1] for _u, k in keyed]
    yield_order: list[SellCandidate] = []
    for u, k in reversed(keyed):
        cand = cands[('deployed' if u.deployed else 'bench', u.slot)]
        yield_order.append(replace(
            cand, tier=int(k[0]),
            rng_tail_hit=_prefixes.count(k[:-1]) >= 2))
    if spec.cross_tier_only:
        # 跨档止盈(场景参数):仅「单件退金 ≥ 到下一利息档缺口」者可卖;
        # 无下一档(满档/买断制)= 无卖益,一件不卖。
        _gold = int(gold_of(gs) or 0)
        _line = next_interest_line(_gold, cap_resolved_of_session(gs))
        if _line is None:
            return (), REJECT_NO_CANDIDATES
        _gap = _line - _gold

        def _refund(c: SellCandidate) -> int:
            return sell_refund(int(c.star or 1),
                               bench_char_cost(c.unit, gs))

        yield_order = [c for c in yield_order if _refund(c) >= _gap]
    if not yield_order:
        return (), REJECT_NO_CANDIDATES
    if spec.exempt_unmet_members:
        # 凑息豁免(场景参数):可行池剔除线内未达标成员(priority.interest_exempt_
        # member:线内 ∧ 手持 ∧ 星未达目标)。剔光观测判定 = 可行池非空 ∧ 豁免后空
        # ——只计豁免真正翻转卖出→零动作的帧;本空帧已提前返回不落键;被迫类不走本步。
        kept = [c for c in yield_order
                if not crit_priority.interest_exempt_member(c.char_id, ctx)]
        if not kept and counters is not None:
            counters[INTEREST_EXEMPT_DEPLETED_KEY] = \
                counters.get(INTEREST_EXEMPT_DEPLETED_KEY, 0) + 1
        yield_order = kept
    if not yield_order:
        return (), REJECT_NO_CANDIDATES
    return tuple(yield_order), ''


__all__ = [
    'FACE_REGULAR',
    'FACE_SELF_RESCUE',
    'INTEREST_EXEMPT_DEPLETED_KEY',
    'REJECT_NO_CANDIDATES',
    'SCENE_SPECS',
    'SELL_SCENARIOS',
    'SellCandidate',
    'SellSceneSpec',
    'evaluate_sell_candidates',
    'sell_line_membership',
]
