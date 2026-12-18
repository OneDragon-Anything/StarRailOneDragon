"""货币战争动作上报:工具原子七类字段写(report_action_*_use_param 七函数,机械半同构同住一文件)。机械执行直接上报:动作 op 不判成败,机械成功即按成功写状态容器(确定面 write_logic、随机面 write_logic_rand)。
记账路径总契约:记账 = 反查——动作 op 上报实际动过的键(源 = 装备栏槽位号 src_slot,kernel 经 ``gs.owned_equip_cells`` 按槽位号取格;equip 模式目标 = 同一读数按槽位号取格),名字 = 反查产物(op 从对局状态自读,参数面无名字字段)。
反查产物严格摘除(摘不掉 = 名单缺条目,记账拒单零写、就地返回禁接第二笔——抛异常会让框架把节点从头重跑、每遍重新拖;工具 = ``tool_not_in_inventory``,equip 目标键 = ``tool_target_slot_unresolved``);状态推导名维持 ``_remove_one`` 容错;槽位解析失败 = applied=False 拒单零写(交还框架重派,禁补拖;精密扳手 consume=False 豁免不拒单)。
源格/目标格是未知格(有东西但认不出):参数没带 ``force_unknown`` = 拒单 ``target_unknown:equip<槽号>``(角色目标 = ``target_unknown:<排><槽号>``);带了冶金炉、扳手照常(只动条目名下的装备),投影仪复制角色要角色名、算不出,整笔零写;源格认不出带 ``force_unknown`` = 消耗笔算不出(工具名未知,严格摘除没法做),整笔不记;冶金炉/特权卡 equip 目标整笔不记(效果与消耗同笔,禁拆两笔)。
记账载体 = ``gs.equips``:工具消耗移除与效果分支同域合并单笔写,禁拆两笔(拆两笔 = 中间态 + 二次失配面)。变异面(冶金炉/特权卡,原地替换数量不变)不走获得链、不触发获得回调。
动作上报函数族拆分件(每动作一文件;族规约 = 包 ``cw_action_report.__init__`` docstring);本包 → 状态容器单向依赖。
"""
from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

from sr_od.application.currency_war.kernel.cw_economy import bench_char_cost
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    EQUIP_ACQUIRE_CONSEQUENCES,
    privilege_counterpart,
)
from sr_od.application.currency_war.kernel.cw_gain_chain import (
    gain_character,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    LogicOutcome,
    Unit,
    _emit_defect,
    _validate_sig,
    equip_cell_is_unknown,
    owned_equip_cell_at,
    unit_is_unknown,
)
from sr_od.services.currency_war.currency_war_def import (
    CAT_ADVANCED_EQUIP,
    CAT_DIAMOND,
    CAT_PRIVILEGE_EQUIP,
    CAT_SIMPLE_EQUIP,
    CAT_STAR_BADGE,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 本模块写端署名:投影仪 ``gain_character`` 调用与各直写分支 produced_by 同用此值。
TOOL_USE_REPORT_PRODUCER: str = 'CwActionToolUseReport'

#: 缺陷留存证据 kind 词表(_emit_defect 台账行分键;留存证据不停机)。
DEFECT_PRIVILEGE_WORN_UNSUPPORTED: str = 'tool_privilege_worn_unsupported'
#: 槽位解析失败:applied=False 拒单(与穿装 wear_target_unit_missing 同形)。
DEFECT_TARGET_UNIT_MISSING: str = 'tool_target_unit_missing'
DEFECT_BRIDGE_ZERO_WRITE: str = 'tool_bridge_zero_write'
DEFECT_TOKEN_NOT_ADMITTED: str = 'tool_token_not_admitted'
DEFECT_MUTATE_CONSEQUENCE_CANDIDATE: str = 'furnace_mutate_consequence_candidate'
DEFECT_MUTATE_OUT_OF_SCOPE_KEPT: str = 'furnace_mutate_out_of_scope_kept'

#: 拒单码,新码先在此登记;拒单 = applied=False 零写 + 留存证据,
#: 处置 = 交还框架决策循环刷新对照表重派,禁补拖。⚠️ tool_src_slot_unresolved
#: 同时是精密扳手豁免行的 evidence 注记(非拒单),判读按 applied/reason 区分。
REJECT_TOOL_SRC_SLOT_UNRESOLVED: str = 'tool_src_slot_unresolved'
REJECT_TOOL_TARGET_SLOT_UNRESOLVED: str = 'tool_target_slot_unresolved'
#: 源槽位取格到名字、库存名单里已没有它(读屏后名单已变):拒单交回执,
#: 不再抛 ValueError(异常会让框架把节点从头重跑、每遍重新拖)。
REJECT_TOOL_NOT_IN_INVENTORY: str = 'tool_not_in_inventory'
#: 未知格拒单码前缀,后接 ``<排><槽号>``(如 ``target_unknown:front2``);跨动作同一种写法,卖、拖、穿装备、开件一致。
REJECT_TARGET_UNKNOWN: str = 'target_unknown'

#: 冶金炉采样池建模假设披露键:池语义 = 同类别均匀、排除自身,
#: 成员资格轴 = 注册表 category(白名单 :data:`FURNACE_MUTATE_CATEGORIES` 属定案非假设)。
#: 已知边角:简易池 8 件 vs 实机 7 件(光能电池归属)待实测。
FURNACE_MUTATE_POOL_ASSUMPTION_KEYS: tuple[str, ...] = (
    'furnace_mutate_pool_v0_same_category',
)

#: 冶金炉作用域白名单,依据 = 玩家文档 ``05-装备与道具.md``「冶金炉」节:
#: 拖装备变同类随机(星徽/特权装备可用,红钻变蓝钻);未记下可用的类别
#: (餐品/列车/骇客改件、宝钻、固有装备、垃圾袋)不在名单——用了不记账,记了反而是猜。
FURNACE_MUTATE_CATEGORIES: frozenset[str] = frozenset({
    CAT_SIMPLE_EQUIP, CAT_ADVANCED_EQUIP, CAT_PRIVILEGE_EQUIP, CAT_STAR_BADGE, CAT_DIAMOND,
})

#: 模块级缺省 rng(rng=None 时取用):缺省未播种 = 实机采样是猜测,
#: 真实度归观察对账;注入测试传同种子可复现。
_DEFAULT_RNG: random.Random = random.Random()


# ===== 采样池 =====

def furnace_mutate_pool(item_name: str) -> list[str] | None:
    """冶金炉同类别变异池(与 sim ``cw_sim_equips.furnace_reroll`` 同源:
    同 category 池升序、排除被变异件自身)。作用域白名单:目标与产物类别
    均须 ∈ ``FURNACE_MUTATE_CATEGORIES``,名单外类别不可作用、亦不可产出。
    目标件不在注册表或类别越白名单 → None(调用侧 fail-closed 禁猜);
    空池 → [](无同类别可替换件)。"""
    src = _CW.get_equip(item_name)
    if src is None or src.category not in FURNACE_MUTATE_CATEGORIES:
        return None
    return sorted(name for name, e in _CW.equipments.items()
                  if e.category == src.category and name != item_name)


def furnace_mutate_sample(rng: random.Random, item_name: str) -> str | None:
    """冶金炉单次变异采样(:func:`furnace_mutate_pool` 均匀取一;采样算子与
    sim furnace_reroll 同形 ``pool[rng.randrange(len(pool))]``,同种子同
    输入逐次等值)。池不可用 → None。"""
    pool = furnace_mutate_pool(item_name)
    if not pool:
        return None
    return pool[rng.randrange(len(pool))]


# ============================================================ 共用分支

def _remove_one(items: list[str], name: str) -> bool:
    """多重集移除该名一个实例(已登记才减;不在 = 零移除返 False,
    上报无条件不判成败,不因此拒绝)。"""
    if name in items:
        items.remove(name)
        return True
    return False


def _resolve_row_unit(gs: GameState, row: str, slot: int) -> Unit | None:
    """目标身份解析:``row``/``slot``(画面物理排 + 排内槽位 1 基,与执行
    拖点同源坐标)→ deployed 视图子表现读单位(子表下标 = slot-1,
    位置 = 子表下标派生;取值时机 = 上报期现读)。
    行域未观察/槽位无单位(漂移)= None,bug 面由调用方留存证据零写。"""
    view = gs.deployed.value
    if view is None:
        return None
    sub = (view.front_slots if row == 'front' else view.back_slots) or []
    if not 1 <= slot <= len(sub):
        return None
    return sub[slot - 1]


def _write_row_equips_cleared(gs: GameState, row: str, unit: Unit, *,
                              evidence: str, sig: ChannelSig) -> bool:
    """行域穿戴清空写(扳手族/炉 char 分支共用):目标单位 ``equips`` 清空,
    其余成员原样(单字段视图整值替换;一次写)。
    行域值必已观察(单位自行域现读解析而来)。"""
    view = gs.deployed.value
    if view is None:
        return False
    if row == 'front':
        sub = [replace(u, equips=[]) if u == unit else u
               for u in (view.front_slots or [])]
        gs.write_logic(gs.deployed, replace(view, front_slots=sub),
                       produced_by=TOOL_USE_REPORT_PRODUCER,
                       evidence=evidence, sig=sig)
        return True
    sub = [replace(u, equips=[]) if u == unit else u
           for u in (view.back_slots or [])]
    gs.write_logic(gs.deployed, replace(view, back_slots=sub),
                   produced_by=TOOL_USE_REPORT_PRODUCER,
                   evidence=evidence, sig=sig)
    return True


def _defect_zero_write(sig: ChannelSig, kind: str, *,
                       field_name: str, expected: Any, actual: Any,
                       evidence: str, detail: str) -> None:
    """零写分支统一留存证据(留存证据不停机;detail 区分因,消费真值归观察)。"""
    _emit_defect(field_name=field_name, expected=expected, actual=actual,
                 evidence=f'{evidence}:{detail}' if detail else evidence,
                 sig=sig, kind=kind)


def _equips_inv(gs: GameState) -> list[str] | None:
    """装备库存现读快照(None = 未观察,bug 面由调用方留存证据零写)。"""
    inv = gs.equips.value
    return None if inv is None else list(inv)


def _reject(sig: ChannelSig, reason: str, *, field_name: str,
            expected: str, actual: str, evidence: str) -> LogicOutcome:
    """记账拒单统一出口(总契约拒单条款):applied=False 零写 + 留存证据
    ——拒单发生在拖拽之后,处置 = 交还框架决策循环刷新对照表重派,
    禁补拖。"""
    _emit_defect(field_name=field_name, expected=expected, actual=actual,
                 evidence=evidence, sig=sig, kind=reason)
    return LogicOutcome(applied=False, reason=reason)


def _inventory_missing_reject(inv: list[str], name: str, sig: ChannelSig, *,
                              reason: str, evidence: str) -> LogicOutcome | None:
    """名单缺反查产物 = 记账拒单(拒绝理由按传入码:工具 = ``tool_not_in_inventory``,
    equip 目标键 = ``tool_target_slot_unresolved``);在名单 = None(放行,不摘除——
    特权卡全替换口径的存在性前置用)。"""
    if name in inv:
        return None
    return _reject(sig, reason, field_name='equips',
                   expected=f'库存名单含反查产物 {name!r}',
                   actual='名单缺该条目(禁消费窗口;读屏后名单已变)',
                   evidence=evidence)


def _remove_strict(inv_copy: list[str], name: str, sig: ChannelSig, *,
                   reason: str, evidence: str) -> LogicOutcome | None:
    """反查产物严格摘除(拒单化):从名单副本摘掉该名一个实例;名单缺该条目
    = 记账拒单,调用方就地返回、不再往下写(拖拽已发生,禁补拖,交还框架
    决策循环刷新对照表重派);摘成 = None。"""
    blocked = _inventory_missing_reject(inv_copy, name, sig,
                                        reason=reason, evidence=evidence)
    if blocked is not None:
        return blocked
    inv_copy.remove(name)
    return None


def _unknown_target_reject(param: Any, unit: Unit, sig: ChannelSig, *,
                           tool_name: str) -> LogicOutcome | None:
    """未知格记账守卫(拖到角色上的几类共用):目标格是未知格、参数没带 ``force_unknown`` → 拒单;
    带了、或目标不是未知格 → None(放行)。
    [索引定义] 排 / 槽号取自 ``param.row`` / ``param.slot``(排内 1 基画面物理槽位),取值时机 = 记账那一刻。"""
    if not unit_is_unknown(unit) \
            or bool(getattr(param, 'force_unknown', False)):
        return None
    return _reject(sig, f'{REJECT_TARGET_UNKNOWN}:{param.row}{param.slot}',
                   field_name='deployed',
                   expected=f'({param.row},{param.slot}) 是认得出的角色',
                   actual='未知格(有东西但认不出;参数没带 force_unknown)',
                   evidence=f'tool_{tool_name}')


def _resolve_tool_src(gs: GameState, param: Any, sig: ChannelSig, *,
                      evidence: str) -> tuple[str | None, LogicOutcome | None]:
    """源槽位守卫 + 工具名解析(消耗工具的分支共用):(tool, None) = 解析成功;
    (None, blocked) = 守卫交回拒单或整笔不记,调用方就地返回。
    判序(源键先于目标键):源格认不出(带 ``force_unknown`` = 整笔不记,原因
    ``forced_unknown:consume_skipped``——消耗笔辖域,工具名算不出严格摘除没法做,
    消耗与效果同笔禁拆两笔)→ 源槽位读不到(空格/读数旧)。"""
    src_cell = owned_equip_cell_at(gs, param.src_slot)
    if equip_cell_is_unknown(src_cell):
        if bool(getattr(param, 'force_unknown', False)):
            return None, LogicOutcome(applied=True,
                                      reason='forced_unknown:consume_skipped')
        return None, _reject(
            sig, f'{REJECT_TARGET_UNKNOWN}:equip{param.src_slot}',
            field_name='equips',
            expected=f'装备栏第 {param.src_slot} 格认得出',
            actual='未知格(有东西但认不出;参数没带 force_unknown)',
            evidence=evidence)
    if src_cell is None:
        return None, _reject(
            sig, REJECT_TOOL_SRC_SLOT_UNRESOLVED,
            field_name='equips',
            expected=f'owned_equip_cells 含第 {param.src_slot} 格元素',
            actual=f'src_slot={param.src_slot}(读数旧了或那一格是空格)',
            evidence=evidence)
    return str(src_cell.get('name') or ''), None


# ============================================================ 冶金炉

def report_action_furnace_use_param(gs: GameState, param: Any, sig: ChannelSig,
                                    *, rng: random.Random | None = None
                                    ) -> LogicOutcome:
    """冶金炉上报(变异面,双模式):``target_kind='equip'`` = 单笔 rand 合并写 equips(移除工具、目标件同类别采样替换);``'char'`` = equips rand 合并写(移除工具、穿戴件同类别采样替换)+ 角色行域穿戴清空。
    变异面原地替换数量不变,不走获得链、不触发获得回调;采样命中 ``EQUIP_ACQUIRE_CONSEQUENCES`` → 留存证据行(实机采证钩子)。
    ``rng`` = 采样注入(None = 实机缺省未播种,采样是猜测;sim 传流键 = 采样即状态副本真值)。
    """
    _validate_sig(sig, ('logic_action',))
    from sr_od.application.currency_war.kernel.cw_action_report import (
        action_sampling_rng,
    )
    roll_rng = action_sampling_rng('furnace_use', rng, _fallback=_DEFAULT_RNG)
    if param.target_kind == 'equip':
        return _furnace_equip_branch(gs, param, sig, roll_rng)
    if param.target_kind == 'char':
        return _furnace_char_branch(gs, param, sig, roll_rng)
    # 词表外 target_kind = 调用方 bug:零写 + 留存证据禁猜,出口保持 applied=True。
    _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                       field_name='equips',
                       expected="target_kind ∈ {'equip', 'char'}",
                       actual=repr(param.target_kind),
                       evidence='tool_furnace', detail='unknown_target_kind')
    return LogicOutcome(applied=True, reason='furnace_unknown_target_kind')


def _furnace_equip_branch(gs: GameState, param: Any, sig: ChannelSig,
                       rng: random.Random) -> LogicOutcome:
    """炉·拖装备入账分支:源按槽位号取格 + equip 目标按槽位号取格 → 单笔合并
    采样替换写(rand 面)。目标件/工具名 = 反查产物(op 从对局状态自读);
    解析不到 = 记账拒单(applied=False 零写);解析命中后的摘除 = 严格
    摘除(名单缺条目 = 记账拒单 ``tool_not_in_inventory`` /
    ``tool_target_slot_unresolved``,就地返回零写)。
    判的顺序(源目标对称,源键 = 七类通用主键先于目标键):名单观察 →
    源格未知格(带 ``force_unknown`` = 整笔不记)→ 源槽位读不到 → 目标格
    未知格(带 ``force_unknown`` = 整笔不记)→ 目标格缺元素 → 严格摘除。"""
    inv = _equips_inv(gs)
    if inv is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips', expected='equips 已观察',
                           actual='equips 未观察(None)',
                           evidence='tool_furnace_equip',
                           detail='equips_unobserved')
        return LogicOutcome(applied=True, reason='furnace_equips_unobserved')
    tool, blocked = _resolve_tool_src(gs, param, sig,
                                      evidence='tool_furnace_equip')
    if blocked is not None:
        return blocked
    cell = owned_equip_cell_at(gs, param.slot)
    if equip_cell_is_unknown(cell):
        # 目标格认不出:效果要按目标件类别采样,算不出;带强制参数也整笔不记
        # (消耗移除与效果同笔,禁拆两笔;以下一次读屏为准)。
        if bool(getattr(param, 'force_unknown', False)):
            return LogicOutcome(applied=True,
                                reason='forced_unknown:mutate_skipped')
        return _reject(sig, f'{REJECT_TARGET_UNKNOWN}:equip{param.slot}',
                       field_name='equips',
                       expected=f'装备栏第 {param.slot} 格认得出',
                       actual='未知格(有东西但认不出;参数没带 force_unknown)',
                       evidence='tool_furnace_equip')
    if cell is None:
        # equip 目标键没有元素(那一格是空格,或逐格读数没读到)= 记账拒单,
        # 处置 = 交还决策循环刷新对照表重派。
        return _reject(sig, REJECT_TOOL_TARGET_SLOT_UNRESOLVED,
                       field_name='equips',
                       expected=f'owned_equip_cells 含第 {param.slot} 格元素',
                       actual=f'slot={param.slot}(读数旧了或那一格是空格)',
                       evidence='tool_furnace_equip')
    item = str(cell.get('name') or '')
    new_item = furnace_mutate_sample(rng, item)
    if new_item is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips',
                           expected=f'{item!r} 同类别池可采样',
                           actual='目标件不在注册表/池空(禁猜)',
                           evidence='tool_furnace_equip',
                           detail='mutate_pool_unavailable')
        return LogicOutcome(applied=True, reason='furnace_pool_unavailable')
    # 合并单笔:反查产物严格摘除(工具 ∧ 目标件)∧ 追加采样替换(禁拆两笔);
    # 摘不成 = 记账拒单、就地返回(零写)。
    new_inv = list(inv)
    blocked = _remove_strict(new_inv, tool, sig,
                             reason=REJECT_TOOL_NOT_IN_INVENTORY,
                             evidence='tool_furnace_equip')
    if blocked is not None:
        return blocked
    blocked = _remove_strict(new_inv, item, sig,
                             reason=REJECT_TOOL_TARGET_SLOT_UNRESOLVED,
                             evidence='tool_furnace_equip')
    if blocked is not None:
        return blocked
    new_inv.append(new_item)
    gs.write_logic_rand(
        gs.equips, new_inv, produced_by=TOOL_USE_REPORT_PRODUCER,
        evidence=f'tool_furnace_equip:{item}>{new_item}', sig=sig)
    _emit_consequence_candidates(gs, sig, [(item, new_item)],
                                 evidence='tool_furnace_equip')
    return LogicOutcome(
        applied=True,
        reason=f'furnace_mutated({item}>{new_item})')


def _furnace_char_branch(gs: GameState, param: Any, sig: ChannelSig,
                      rng: random.Random) -> LogicOutcome:
    """炉·拖角色入账分支:源工具反查 → ①equips rand 合并写(白名单件采样替换,越白名单穿戴件保留原样 + 聚合留存证据);②行域穿戴清空 logic 写。
    工具端 = 反查产物严格摘除(名单缺 = 拒单 ``tool_not_in_inventory``,就地返回零写);穿戴件名 = 状态推导名(unit.equips),维持 ``_remove_one`` 容错(总契约不辖);槽位解析失败 = 拒单(applied=False)。"""
    unit = _resolve_row_unit(gs, param.row, param.slot)
    if unit is None:
        return _reject(sig, DEFECT_TARGET_UNIT_MISSING,
                       field_name='deployed',
                       expected=f'({param.row},{param.slot}) 有单位',
                       actual='未观察/漂移无单位',
                       evidence='tool_furnace_char')
    blocked = _unknown_target_reject(param, unit, sig, tool_name='furnace_char')
    if blocked is not None:
        return blocked
    tool, blocked = _resolve_tool_src(gs, param, sig,
                                      evidence='tool_furnace_char')
    if blocked is not None:
        return blocked
    worn = list(unit.equips or [])
    replacements: list[str] = []
    mutated_worn: list[str] = []
    kept_out_of_scope: list[str] = []
    for w in worn:
        w_cat = getattr(_CW.get_equip(w), 'category', None)
        if w_cat not in FURNACE_MUTATE_CATEGORIES:
            # 白名单外穿戴件不可变异:v0 保留原样,聚合留存证据不停机。
            kept_out_of_scope.append(w)
            continue
        new_item = furnace_mutate_sample(rng, w)
        if new_item is None:
            _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                               field_name='equips',
                               expected=f'穿戴件 {w!r} 同类别池可采样',
                               actual='不在注册表/池空(禁猜)',
                               evidence='tool_furnace_char',
                               detail='mutate_pool_unavailable')
            return LogicOutcome(applied=True,
                                reason='furnace_pool_unavailable')
        replacements.append(new_item)
        mutated_worn.append(w)
    if kept_out_of_scope:
        _defect_zero_write(sig, DEFECT_MUTATE_OUT_OF_SCOPE_KEPT,
                           field_name='equips',
                           expected='穿戴件均属简易/进阶(白名单内)',
                           actual=f'越白名单保留原样: {kept_out_of_scope}',
                           evidence='tool_furnace_char',
                           detail='out_of_scope_kept')
    inv = _equips_inv(gs)
    if inv is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips', expected='equips 已观察',
                           actual='equips 未观察(None)',
                           evidence='tool_furnace_char',
                           detail='equips_unobserved')
        return LogicOutcome(applied=True, reason='furnace_equips_unobserved')
    # ①合并单笔 rand 写:摘除工具(反查产物,严格摘除拒单化)+ 移除全部
    # 穿戴(状态推导名,_remove_one 容错)+ 追加替换与保留件。
    new_inv = list(inv)
    blocked = _remove_strict(new_inv, tool, sig,
                             reason=REJECT_TOOL_NOT_IN_INVENTORY,
                             evidence='tool_furnace_char')
    if blocked is not None:
        return blocked
    for w in worn:
        _remove_one(new_inv, w)
    new_inv.extend(replacements)
    new_inv.extend(kept_out_of_scope)
    ev = f'tool_furnace_char@{param.row}{param.slot}'
    gs.write_logic_rand(gs.equips, new_inv,
                        produced_by=TOOL_USE_REPORT_PRODUCER,
                        evidence=ev, sig=sig)
    _emit_consequence_candidates(gs, sig,
                                 list(zip(mutated_worn, replacements,
                                          strict=True)),
                                 evidence='tool_furnace_char')
    # ②行域穿戴清空(确定面:清空本身无随机)。
    _write_row_equips_cleared(gs, param.row, unit, evidence=f'{ev}#unequip',
                              sig=sig)
    return LogicOutcome(applied=True,
                        reason=f'furnace_char_mutated({len(worn)} items)')


def _emit_consequence_candidates(gs: GameState, sig: ChannelSig,
                                 pairs: list[tuple[str, str]], *,
                                 evidence: str) -> None:
    """变异后果采证钩子:采样命中 ``EQUIP_ACQUIRE_CONSEQUENCES`` 键集成员
    → 留存证据行,供实机局判读「变异产物是否触发后果」
    (采证点正本 = kernel/cw_gain_chain.py 枚举回调)。"""
    for src, new_item in pairs:
        if new_item in EQUIP_ACQUIRE_CONSEQUENCES:
            _emit_defect(field_name='equips',
                         expected='变异面不触发获得后果(候实机采证)',
                         actual=f'{src} → {new_item}(后果表成员)',
                         evidence=f'{evidence}:{src}>{new_item}',
                         sig=sig, kind=DEFECT_MUTATE_CONSEQUENCE_CANDIDATE)


# ============================================================ 特权赋予卡

def report_action_privilege_card_use_param(gs: GameState, param: Any,
                                           sig: ChannelSig) -> LogicOutcome:
    """特权赋予卡上报:``target_kind='equip'``(库存分支)= 源按槽位号取格 + 目标按槽位号取格 → 单笔 logic 合并写,反查产物件名经 ``privilege_counterpart`` 映射替换;解析不到 = 拒单零写(总契约处置)。
    判的顺序同冶金炉装备分支(名单观察 → 源格未知 → 源槽位读不到 → 目标格未知 → 目标格缺元素 → 严格摘除);目标格未知格带 ``force_unknown`` = 整笔不记(特权名映射要目标件名,算不出)。
    替换口径 = 库存桥 ``transform_equip_to_privilege`` 同款(同名多件全替换,禁第二套);其余(拖角色分支)= fail-closed 零写 + 留存证据 ``tool_privilege_worn_unsupported``(现役只产库存分支,收到 char = bug 面)。
    变异面(数量不变的原地变换)不走获得链、不触发获得回调。
    """
    _validate_sig(sig, ('logic_action',))
    if param.target_kind != 'equip':
        _defect_zero_write(sig, DEFECT_PRIVILEGE_WORN_UNSUPPORTED,
                           field_name='deployed',
                           expected='库存分支(target_kind=equip,判据面现役只产库存分支)',
                           actual=f'target_kind={param.target_kind!r}',
                           evidence='tool_privilege',
                           detail='worn_unsupported')
        return LogicOutcome(applied=True,
                            reason='privilege_worn_unsupported')
    inv = _equips_inv(gs)
    if inv is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips', expected='equips 已观察',
                           actual='equips 未观察(None)',
                           evidence='tool_privilege_equip',
                           detail='equips_unobserved')
        return LogicOutcome(applied=True,
                            reason='privilege_equips_unobserved')
    tool, blocked = _resolve_tool_src(gs, param, sig,
                                      evidence='tool_privilege_equip')
    if blocked is not None:
        return blocked
    cell = owned_equip_cell_at(gs, param.slot)
    if equip_cell_is_unknown(cell):
        # 目标格认不出:特权名映射要目标件名,算不出;带强制参数也整笔不记
        # (变换与消耗同笔,禁拆两笔;以下一次读屏为准)。
        if bool(getattr(param, 'force_unknown', False)):
            return LogicOutcome(applied=True,
                                reason='forced_unknown:transform_skipped')
        return _reject(sig, f'{REJECT_TARGET_UNKNOWN}:equip{param.slot}',
                       field_name='equips',
                       expected=f'装备栏第 {param.slot} 格认得出',
                       actual='未知格(有东西但认不出;参数没带 force_unknown)',
                       evidence='tool_privilege_equip')
    if cell is None:
        # equip 目标键没有元素(那一格是空格,或逐格读数没读到)= 记账拒单。
        return _reject(sig, REJECT_TOOL_TARGET_SLOT_UNRESOLVED,
                       field_name='equips',
                       expected=f'owned_equip_cells 含第 {param.slot} 格元素',
                       actual=f'slot={param.slot}(读数旧了或那一格是空格)',
                       evidence='tool_privilege_equip')
    item = str(cell.get('name') or '')
    target = privilege_counterpart(item)
    # 合并单笔写(禁拆两笔——拆开会有中间态、二次失配)。前置存在性:
    # 目标件不在名单 = 记账拒单,防静默空变换(全替换口径不摘除,同名多件
    # 全替换语义照库存桥 transform_equip_to_privilege)。
    blocked = _inventory_missing_reject(inv, item, sig,
                                        reason=REJECT_TOOL_TARGET_SLOT_UNRESOLVED,
                                        evidence='tool_privilege_equip')
    if blocked is not None:
        return blocked
    new_inv = list(inv)
    blocked = _remove_strict(new_inv, tool, sig,
                             reason=REJECT_TOOL_NOT_IN_INVENTORY,
                             evidence='tool_privilege_equip')
    if blocked is not None:
        return blocked
    new_inv = [target if n == item else n for n in new_inv]
    gs.write_logic(gs.equips, new_inv, produced_by=TOOL_USE_REPORT_PRODUCER,
                   evidence=f'tool_privilege_equip:{item}>{target}',
                   sig=sig)
    return LogicOutcome(applied=True,
                        reason=f'privilege_transformed({target})')


# ============================================================ 扳手族

def _wrench_report(gs: GameState, param: Any, sig: ChannelSig, *,
                   tool_name: str, consume: bool) -> LogicOutcome:
    """扳手族共用实现:两笔 logic 写——①equips 合并写 = 移除工具(``consume``;精密扳手无限次不递减)+ 追加目标角色全部穿戴件;②目标角色行域穿戴清空。归属迁移非获得,不走获得链。
    按 consume 分裂处置:拆装扳手(consume=True)源键解析不到 = 拒单零写,名单缺条目 = 拒单 ``tool_not_in_inventory`` 就地返回(两笔都不写);精密扳手(consume=False)豁免不拒单——无消耗笔可拒,拒单 = 物理卸装无账、语义倒退,equips 追加与行域清空照写,evidence 注记本码形态。
    槽位解析失败 = 拒单(applied=False)。"""
    _validate_sig(sig, ('logic_action',))
    unit = _resolve_row_unit(gs, param.row, param.slot)
    if unit is None:
        return _reject(sig, DEFECT_TARGET_UNIT_MISSING,
                       field_name='deployed',
                       expected=f'({param.row},{param.slot}) 有单位',
                       actual='未观察/漂移无单位',
                       evidence=f'tool_{tool_name}')
    blocked = _unknown_target_reject(param, unit, sig, tool_name=tool_name)
    if blocked is not None:
        return blocked
    src_cell = owned_equip_cell_at(gs, param.src_slot)
    tool: str | None = None
    src_note = ''
    if src_cell is None or equip_cell_is_unknown(src_cell):
        if consume:
            # 拆装扳手:源键解析不到 = 记账拒单(消耗笔辖域;认不出格与读不到
            # 分两道,同 _resolve_tool_src 判序)。
            if equip_cell_is_unknown(src_cell):
                if bool(getattr(param, 'force_unknown', False)):
                    return LogicOutcome(
                        applied=True, reason='forced_unknown:consume_skipped')
                return _reject(
                    sig, f'{REJECT_TARGET_UNKNOWN}:equip{param.src_slot}',
                    field_name='equips',
                    expected=f'装备栏第 {param.src_slot} 格认得出',
                    actual='未知格(有东西但认不出;参数没带 force_unknown)',
                    evidence=f'tool_{tool_name}')
            return _reject(
                sig, REJECT_TOOL_SRC_SLOT_UNRESOLVED,
                field_name='equips',
                expected=f'owned_equip_cells 含第 {param.src_slot} 格元素',
                actual=f'src_slot={param.src_slot}(读数旧了或那一格是空格)',
                evidence=f'tool_{tool_name}')
        # 精密扳手豁免(无消耗笔可拒):evidence 注记本码形态,不拒单。
        src_note = f'|{REJECT_TOOL_SRC_SLOT_UNRESOLVED}'
    else:
        tool = str(src_cell.get('name') or '')
    worn = list(unit.equips or [])
    ev = f'tool_{tool_name}@{param.row}{param.slot}{src_note}'
    inv = _equips_inv(gs)
    if inv is None:
        # 分支① bug 面(库存未观察):零写留存证据;分支②(行域)独立事实照写。
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips', expected='equips 已观察',
                           actual='equips 未观察(None)',
                           evidence=ev, detail='equips_unobserved')
    else:
        new_inv = list(inv)
        if consume:
            # 反查产物严格摘除:名单缺 = 记账拒单、就地返回(第二笔行域
            # 清空不写——不能带着没摘成的账接着写)。
            blocked = _remove_strict(new_inv, tool, sig,
                                     reason=REJECT_TOOL_NOT_IN_INVENTORY,
                                     evidence=ev)
            if blocked is not None:
                return blocked
        new_inv.extend(worn)
        gs.write_logic(gs.equips, new_inv,
                       produced_by=TOOL_USE_REPORT_PRODUCER,
                       evidence=f'{ev}#return', sig=sig)
    _write_row_equips_cleared(gs, param.row, unit, evidence=f'{ev}#unequip',
                              sig=sig)
    return LogicOutcome(applied=True,
                        reason=f'wrench_unequipped({len(worn)} items,'
                               f'consume={consume})')


def report_action_wrench_use_param(gs: GameState, param: Any,
                                   sig: ChannelSig) -> LogicOutcome:
    """拆装扳手上报:目标角色装备全量回区(两笔 logic 合并写:equips =
    移除工具 ∧ 追加穿戴件;行域穿戴清空),工具消耗品 −1(合并同笔)。"""
    return _wrench_report(gs, param, sig, tool_name='拆装扳手', consume=True)


def report_action_precision_wrench_use_param(gs: GameState, param: Any,
                                             sig: ChannelSig) -> LogicOutcome:
    """精密拆装扳手上报:同拆装扳手,**equips 不移除工具**(无限次用
    不递减;重复获得改 +1 金 = 贡献算术获得回执窗,不在本上报覆盖)。"""
    return _wrench_report(gs, param, sig, tool_name='精密拆装扳手',
                          consume=False)


# ============================================================ 投影仪族

def _projector_report(gs: GameState, param: Any, sig: ChannelSig, *,
                      tool_name: str, cost_gate: int) -> LogicOutcome:
    """投影仪族共用实现:源按槽位号取格 → ①equips logic 写,反查产物严格摘除(名单缺 = 拒单 ``tool_not_in_inventory``,复制进席不写);②获得走链 ``gain_character(char, 1★)``(复制进席触发 3 合 1,席满溢出归链语义)。
    费用门(≤3,注册表现读 ``bench_char_cost``)前置查 = 防御纵深(发出点判据面已覆盖),超门 = 留存证据零写(applied=True 保留)。
    源键解析不到 = 记账拒单(消耗笔辖域);槽位解析失败 = 拒单(applied=False)。
    目标格是未知格且带了 ``force_unknown``:复制角色要角色名、算不出,整笔零写(工具也不记消耗),``applied=True``、原因写明。"""
    _validate_sig(sig, ('logic_action',))
    unit = _resolve_row_unit(gs, param.row, param.slot)
    if unit is None:
        return _reject(sig, DEFECT_TARGET_UNIT_MISSING,
                       field_name='deployed',
                       expected=f'({param.row},{param.slot}) 有单位',
                       actual='未观察/漂移无单位',
                       evidence=f'tool_{tool_name}')
    blocked = _unknown_target_reject(param, unit, sig, tool_name=tool_name)
    if blocked is not None:
        return blocked
    if unit_is_unknown(unit):
        return LogicOutcome(applied=True, reason='forced_unknown:copy_skipped')
    char = str(unit.char_id or '')
    if cost_gate > 0:
        cost = bench_char_cost(unit)
        if cost > cost_gate:
            _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                               field_name='equips',
                               expected=f'拖动目标 ≤{cost_gate} 费(官方前置门)',
                               actual=f'{char} 费用 {cost}(注册表现读)',
                               evidence=f'tool_{tool_name}',
                               detail='cost_gate_over')
            return LogicOutcome(applied=True, reason='projector_cost_gate')
    tool, blocked = _resolve_tool_src(gs, param, sig,
                                      evidence=f'tool_{tool_name}')
    if blocked is not None:
        return blocked
    ev = f'tool_{tool_name}@{param.row}{param.slot}'
    inv = _equips_inv(gs)
    if inv is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips', expected='equips 已观察',
                           actual='equips 未观察(None)',
                           evidence=ev, detail='equips_unobserved')
    else:
        new_inv = list(inv)
        # 严格摘除:名单缺 = 记账拒单、就地返回(复制进席不写——不能带着
        # 没摘成的账接着写)。
        blocked = _remove_strict(new_inv, tool, sig,
                                 reason=REJECT_TOOL_NOT_IN_INVENTORY,
                                 evidence=ev)
        if blocked is not None:
            return blocked
        gs.write_logic(gs.equips, new_inv,
                       produced_by=TOOL_USE_REPORT_PRODUCER,
                       evidence=f'{ev}#consume', sig=sig)
    outcome = gain_character(gs, char, 1, rand=False, sig=sig,
                             evidence=f'{ev}:copy', producer=TOOL_USE_REPORT_PRODUCER)
    return LogicOutcome(
        applied=True,
        reason=f'projector_copied({char},landing={outcome.landing},'
               f'merges={outcome.merge_levels})')


def report_action_staff_projector_use_param(gs: GameState, param: Any,
                                            sig: ChannelSig) -> LogicOutcome:
    """员工投影仪上报:复制进席走获得链(费用门 ≤3 前置查,防御纵深)。"""
    return _projector_report(gs, param, sig, tool_name='员工投影仪',
                             cost_gate=3)


def report_action_perfect_projector_use_param(gs: GameState, param: Any,
                                              sig: ChannelSig) -> LogicOutcome:
    """完美投影仪上报:同员工投影仪,无费用门。"""
    return _projector_report(gs, param, sig, tool_name='完美投影仪',
                             cost_gate=0)


# ============================================================ 好运令牌

def report_action_lucky_token_use_param(gs: GameState, param: Any,
                                        sig: ChannelSig) -> LogicOutcome:
    """好运令牌上报:零写 + 留存证据(kind=``tool_token_not_admitted`` 注记)。
    判据面 fail-closed 永不准入(待办:禁无判据发出,写端随判据批补);
    本函数在场 = 命名规约完备测试对象。"""
    _validate_sig(sig, ('logic_action',))
    _ = gs
    _emit_defect(field_name='equips',
                 expected='令牌发射永不准入(判据面 fail-closed,写端随 R9 判据批)',
                 actual=f'收到令牌上报(row={param.row!r},slot={param.slot!r})',
                 evidence='tool_lucky_token', sig=sig,
                 kind=DEFECT_TOKEN_NOT_ADMITTED)
    return LogicOutcome(applied=True, reason='token_not_admitted')
