"""货币战争动作上报:工具原子七类字段写(report_action_*_use_param 七函数)。

**机械执行直接上报**(用户裁定 2026-09-21,权威版本 =
skills/sr-od-dev-currency-war/references/flow/action-op.md §1 增补 2):动作 op = 机械执行
不判成败,机械成功即按成功写状态容器——确定面
:meth:`GameState.write_logic`、随机面(效果含采样):
:meth:`GameState.write_logic_rand` 采样链;状态容器与实机出入归观察
对账机制按其契约处置。本模块自 ``zero_writes`` 零写占位升格
(七函数自零写族移至本模块,包级 ``__getattr__`` 命名规约解析具名模块先于零写族,
op 侧调用形态不变)。

**记账路径总契约(第二适用者;契约正文 = action-op.md「记账路径总契约」
条款)**:记账 = 坐标反查——动作 op 上报它实际动过的坐标(源 = 工具
icon 格心七类通用;equip 模式目标 = 目标装备 icon 格心,第二反查键),
kernel 记账层用坐标伴随域 ``gs.owned_equip_xy`` 反查出具体内容再记账,
反查函数 = kernel :func:`cw_game_state.resolve_item_by_xy` 公共口;
名称字段(item_name/char_name)机械面与记账面均零消费(纯日志)。
出参语义申报(applied):反查/槽位解析失败 = **applied=False 拒单零写**
(处置 = 交还框架决策循环刷新对照表重派,禁补拖;精密扳手
consume=False 例外 = 不拒单、evidence 注记 tool_xy_unresolved 形态),
其余分支维持 applied=True。反查产物移除 = **严格移除**(list.remove /
前置 index,反查命中但名单缺条目 = 禁消费窗口违反,自然 ValueError
响亮暴露,零防御);状态推导名(冶金炉 char 分支穿戴件)维持
``_remove_one`` 容错(非反查产物,总契约不辖)。

记账载体 = ``gs.equips``(工具件住装备库存,观察/策略同口径):**工具
消耗移除与效果分支同域合并单笔写,禁拆两笔**(拆两笔 = 中间态 + 二次失配
面);``gs.consumables`` 为独立死字段不入本面。

- **获得走链**:投影仪复制进席 = 标准「获得角色」,经
  :func:`cw_gain_chain.gain_character` 统一时序(落位 → 回调 → 3 合 1
  升星判断 → 产物递归;复制触发三合一 = 口述·权威 2026-09-21);
- **变异面不走链**:冶金炉/特权卡 = 原地替换数量不变,非获得——直写、
  不触发获得回调(采证钩子 = 变异产物命中 ``EQUIP_ACQUIRE_CONSEQUENCES``
  键集落 ``furnace_mutate_consequence_candidate`` 留存证据行;冶金炉作用域
  白名单(:data:`FURNACE_MUTATE_CATEGORIES`)与后果表成员不相交,
  该钩子对冶金炉为结构性不触发的哨兵);
- **冶金炉采样池 v0** = ``cw_sim_equips.furnace_reroll`` 同源(同类别池
  均匀、排除被变异件自身;两实现等价由交叉核对锁钉死,禁第二套口径)。
  **作用域白名单**(:data:`FURNACE_MUTATE_CATEGORIES`,依据写在它的注释里):
  名单外的类别不可作用、亦不可产出;披露键
  :data:`FURNACE_MUTATE_POOL_ASSUMPTION_KEYS`;rng = pick_invest 关键字
  带缺省形态(缺省未播种 = 采样是猜测);
- **失败安全**(沿链定时发放原语同款):库存未观察/费用门超门/桥零写
  分支 = bug 面零写 + 留存证据不停机(applied=True 保留);rand 写吸收
  工具消失的成败差异 = 预期自愈形态,不落缺陷。

动作上报函数族拆分件(每动作一文件;族规约 = 包
``cw_action_report.__init__`` docstring;工具七类机械半同构,同住一文件
= pick_equip 族先例「一族一文件」)。本包 → 状态容器单向依赖。
"""
from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

from sr_od.application.currency_war.data.cw_equipment_categories import (
    CAT_ADVANCED_EQUIP,
    CAT_DIAMOND,
    CAT_PRIVILEGE_EQUIP,
    CAT_SIMPLE_EQUIP,
    CAT_STAR_BADGE,
)
from sr_od.application.currency_war.data.cw_equipment_data import (
    EQUIPMENTS,
    get_equip,
)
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
    resolve_item_by_xy,
)

#: 链内写端署名(获得链同纪律:新写端新名,不沿用旧名伪装连续;
#: 投影仪 ``gain_character`` 调用与各直写分支 produced_by 同值)。
TOOL_USE_REPORT_PRODUCER: str = 'CwActionToolUseReport'

#: 缺陷留存证据 kind 词表(_emit_defect 台账行分键;留存证据不停机)。
DEFECT_PRIVILEGE_WORN_UNSUPPORTED: str = 'tool_privilege_worn_unsupported'
#: 槽位解析失败(总契约「保留升格」:原 applied=True + 缺陷留存 → 现役
#: applied=False 拒单,与穿装 wear_target_unit_missing 同形统一)。
DEFECT_TARGET_UNIT_MISSING: str = 'tool_target_unit_missing'
DEFECT_BRIDGE_ZERO_WRITE: str = 'tool_bridge_zero_write'
DEFECT_TOKEN_NOT_ADMITTED: str = 'tool_token_not_admitted'
DEFECT_MUTATE_CONSEQUENCE_CANDIDATE: str = 'furnace_mutate_consequence_candidate'
DEFECT_MUTATE_OUT_OF_SCOPE_KEPT: str = 'furnace_mutate_out_of_scope_kept'

#: 拒单码(记账路径总契约「新码先登记再使用」;登记面 = 本常量节,回执
#: 契约 = cw_game_state.note_action_receipt docstring;
#: 拒单 = applied=False 零写 + 留存证据,处置 =
#: 交还框架决策循环刷新对照表重派,禁补拖)。⚠️ tool_xy_unresolved 同时
#: 是精密扳手 consume=False 豁免行的 evidence 注记形态(非拒单)——
#: 判读按 applied/reason 列区分两类行,勿按码单值断言拒单。
REJECT_TOOL_XY_UNRESOLVED: str = 'tool_xy_unresolved'
REJECT_TOOL_TARGET_XY_UNRESOLVED: str = 'tool_target_xy_unresolved'
# (退役拒因码:furnace_target_missing / privilege_target_missing——名称
#  在库检查随坐标反查路径退役,反查产物取代;tool_xy_unresolved /
#  tool_target_xy_unresolved 承接其拒单面。)

#: 冶金炉采样池 v0 建模假设档披露键(pick_invest 先例形态):池语义 =
#: 同类别均匀、排除自身,成员资格轴 = 注册表 category(作用域白名单 =
#: :data:`FURNACE_MUTATE_CATEGORIES`,属定案非假设)。已知边角:简易池 8 件 vs 实机
#: 7 件(光能电池归属)在 game 侧待实测,已登记待校准批。
FURNACE_MUTATE_POOL_ASSUMPTION_KEYS: tuple[str, ...] = (
    'furnace_mutate_pool_v0_same_category',
)

#: 冶金炉作用域类别白名单 = 玩家文档 ``05-装备与道具.md``「冶金炉」一节记下的用法:拖到一件装备上变成
#: 同类的随机装备,星徽、特权装备上也能用(变的还是特权装备),红钻会变成蓝钻(钻石类里随机)。
#: 没有记下能用的类别(餐品改件、列车改件、骇客改件、宝钻、固有装备、垃圾袋)不在名单里:
#: 对它们用冶金炉不记账(池不可用 → fail-closed),记下来反而是猜。
FURNACE_MUTATE_CATEGORIES: frozenset[str] = frozenset({
    CAT_SIMPLE_EQUIP, CAT_ADVANCED_EQUIP, CAT_PRIVILEGE_EQUIP, CAT_STAR_BADGE, CAT_DIAMOND,
})

#: 模块级缺省 rng(rng=None 时取用;缺省未播种 = 实机采样是猜测,
#: sim/live 同语义,真实度归观察对账;注入槽模式测试同种子可复现)。
_DEFAULT_RNG: random.Random = random.Random()


# ============================================================ 采样池(sim 同源)

def furnace_mutate_pool(item_name: str) -> list[str] | None:
    """冶金炉同类别变异池(采样池单一源对齐 sim
    ``cw_sim_equips.furnace_reroll``:同 category 池升序、排除被变异件
    自身)。**作用域白名单**(口述·权威 2026-09-21):目标与产物类别均须
    ∈ ``FURNACE_MUTATE_CATEGORIES``(简易/进阶;特殊/骇客——含银狼升星
    奖励专属 10 件——不可作用、亦不可产出)。目标件不在注册表或类别越
    白名单 → None(调用侧 fail-closed 禁猜);空池 → [](无同类别可
    替换件)。"""
    src = get_equip(item_name)
    if src is None or src.category not in FURNACE_MUTATE_CATEGORIES:
        return None
    return sorted(name for name, e in EQUIPMENTS.items()
                  if e.category == src.category and name != item_name)


def furnace_mutate_sample(rng: random.Random, item_name: str) -> str | None:
    """冶金炉单次变异采样(:func:`furnace_mutate_pool` 均匀取一;
    采样算子与 sim furnace_reroll 同形 ``pool[rng.randrange(len(pool))]``,
    同种子同输入逐次等值由交叉核对锁钉死)。池不可用 → None。"""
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
    禁补拖(与穿装批 _reject 同形)。"""
    _emit_defect(field_name=field_name, expected=expected, actual=actual,
                 evidence=evidence, sig=sig, kind=reason)
    return LogicOutcome(applied=False, reason=reason)


# ============================================================ 冶金炉

def report_action_furnace_use_param(gs: GameState, param: Any, sig: ChannelSig,
                                    *, rng: random.Random | None = None
                                    ) -> LogicOutcome:
    """冶金炉上报(变异面,双模式;字段写形态):
    - ``target_kind='equip'``(拖装备):**单笔 write_logic_rand 合并写**
      equips = 移除工具 ∧ 目标件 → 同类别采样替换;
    - ``target_kind='char'``(拖角色):①equips 单笔 write_logic_rand
      合并写 = 移除工具 ∧ 移除穿戴件 ∧ 追加各穿戴件同类别采样替换;
      ②目标角色行域 write_logic(穿戴清空)。
    变异面不走获得链、不触发获得回调(原地替换数量不变,待实机采证);
    采样命中 ``EQUIP_ACQUIRE_CONSEQUENCES`` 键集 → 留存证据行
    (kind=``furnace_mutate_consequence_candidate``,变异产物是否触发后果
    的实机采证钩子)。
    ``rng`` = 采样注入(pick_invest 先例关键字带缺省;None = 模块级缺省
    rng,实机缺省未播种 = 采样是猜测,sim 传流键 = 采样即状态副本真值)。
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
    # 词表外 target_kind = bug 面:零写留存证据禁猜(禁猜出口保持受理,
    # 消费真值归观察)。
    _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                       field_name='equips',
                       expected="target_kind ∈ {'equip', 'char'}",
                       actual=repr(param.target_kind),
                       evidence='tool_furnace', detail='unknown_target_kind')
    return LogicOutcome(applied=True, reason='furnace_unknown_target_kind')


def _furnace_equip_branch(gs: GameState, param: Any, sig: ChannelSig,
                       rng: random.Random) -> LogicOutcome:
    """炉·拖装备入账分支:双键反查(源工具 + equip 目标件)→ 单笔合并
    采样替换写(rand 面)。目标件/工具名 = 反查产物(名称字段零消费);
    反查不到 = 记账拒单(applied=False 零写);反查命中后的移除 = 严格
    移除(名单缺条目 = 禁消费窗口违反,自然 ValueError 响亮暴露)。"""
    inv = _equips_inv(gs)
    if inv is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips', expected='equips 已观察',
                           actual='equips 未观察(None)',
                           evidence='tool_furnace_equip',
                           detail='equips_unobserved')
        return LogicOutcome(applied=True, reason='furnace_equips_unobserved')
    item = resolve_item_by_xy(gs, param.tgt_cx, param.tgt_cy)
    tool = resolve_item_by_xy(gs, param.tool_cx, param.tool_cy)
    if tool is None:
        # 源键反查不到 = 记账拒单(工具消耗笔辖域,总契约拒单条款;
        # 源键 = 七类通用主键,先于 equip 目标键判定)。
        return _reject(sig, REJECT_TOOL_XY_UNRESOLVED,
                       field_name='equips',
                       expected='owned_equip_xy 含 (tool_cx, tool_cy) 条目',
                       actual=f'xy=({param.tool_cx},{param.tool_cy})',
                       evidence='tool_furnace_equip')
    if item is None:
        # equip 目标键反查不到 = 记账拒单(替换原名称在库检查
        # furnace_target_missing;处置 = 交还决策循环刷新对照表重派)。
        return _reject(sig, REJECT_TOOL_TARGET_XY_UNRESOLVED,
                       field_name='equips',
                       expected='owned_equip_xy 含 (tgt_cx, tgt_cy) 条目',
                       actual=f'xy=({param.tgt_cx},{param.tgt_cy})',
                       evidence='tool_furnace_equip')
    new_item = furnace_mutate_sample(rng, item)
    if new_item is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips',
                           expected=f'{item!r} 同类别池可采样',
                           actual='目标件不在注册表/池空(禁猜)',
                           evidence='tool_furnace_equip',
                           detail='mutate_pool_unavailable')
        return LogicOutcome(applied=True, reason='furnace_pool_unavailable')
    # 合并单笔:反查产物严格移除(工具 ∧ 目标件)∧ 追加采样替换(禁拆两笔)。
    new_inv = list(inv)
    new_inv.remove(tool)
    new_inv.remove(item)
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
    """炉·拖角色入账分支:源工具反查 → ①equips 采样链 rand 合并写(白名单
    件采样替换,越白名单穿戴件保留原样 + 聚合留存证据——其是否随动作消失
    未采证,v0 保留);②行域穿戴清空 logic 写(全拆,清空本身无随机)。
    工具端 = 反查产物严格移除;穿戴件名 = 状态推导名(unit.equips),维持
    ``_remove_one`` 容错(总契约不辖);槽位解析失败 = 拒单
    (tool_target_unit_missing 升格 applied=False)。"""
    unit = _resolve_row_unit(gs, param.row, param.slot)
    if unit is None:
        return _reject(sig, DEFECT_TARGET_UNIT_MISSING,
                       field_name='deployed',
                       expected=f'({param.row},{param.slot}) 有单位',
                       actual='未观察/漂移无单位',
                       evidence='tool_furnace_char')
    tool = resolve_item_by_xy(gs, param.tool_cx, param.tool_cy)
    if tool is None:
        # 源键反查不到 = 记账拒单(工具消耗笔辖域)。
        return _reject(sig, REJECT_TOOL_XY_UNRESOLVED,
                       field_name='equips',
                       expected='owned_equip_xy 含 (tool_cx, tool_cy) 条目',
                       actual=f'xy=({param.tool_cx},{param.tool_cy})',
                       evidence='tool_furnace_char')
    worn = list(unit.equips or [])
    replacements: list[str] = []
    mutated_worn: list[str] = []
    kept_out_of_scope: list[str] = []
    for w in worn:
        w_cat = getattr(get_equip(w), 'category', None)
        if w_cat not in FURNACE_MUTATE_CATEGORIES:
            # 作用域白名单名单外的穿戴件不可变异 → v0 保留原样(未采证),
            # 聚合留存证据不停机。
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
    # ①合并单笔 rand:反查产物严格移除工具 ∧ 移除全部穿戴(状态推导名
    #   _remove_one 容错,总契约不辖)∧ 追加(白名单件采样替换 +
    #   越白名单件原样保留)。
    new_inv = list(inv)
    new_inv.remove(tool)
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
    → 留存证据行,供实机局判读比对「变异产物是否触发后果」(推翻「变异不
    触发」即升格 ``on_equipment_gained``;采证点正本 = kernel/cw_gain_chain.py 枚举回调)。"""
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
    """特权赋予卡上报(两条分支):
    - ``target_kind='equip'``(库存分支):双键反查(源工具 + 目标件)→
      **单笔 write_logic 合并写** equips = 严格移除工具 ∧ 反查产物件名 →
      ``privilege_counterpart`` 替换(映射桥;同名多件全替换与库存桥
      ``transform_equip_to_privilege`` 同口径,禁第二套;前置 index 自然
      ValueError 防静默空变换);反查不到 = 记账拒单零写(tool_xy_
      unresolved / tool_target_xy_unresolved,总契约处置);
    - 其余(拖角色入账分支):**fail-closed 零写** + 留存证据
      (kind=``tool_privilege_worn_unsupported``;用户裁定 2026-09-21 按
      不能拖角色处理待实机测试,判据面现役只产库存分支,收到 char 分支 =
      bug 面留存证据)。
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
    item = resolve_item_by_xy(gs, param.tgt_cx, param.tgt_cy)
    tool = resolve_item_by_xy(gs, param.tool_cx, param.tool_cy)
    if tool is None:
        # 源键反查不到 = 记账拒单(工具消耗笔辖域;源键 = 主键先判定)。
        return _reject(sig, REJECT_TOOL_XY_UNRESOLVED,
                       field_name='equips',
                       expected='owned_equip_xy 含 (tool_cx, tool_cy) 条目',
                       actual=f'xy=({param.tool_cx},{param.tool_cy})',
                       evidence='tool_privilege_equip')
    if item is None:
        # equip 目标键反查不到 = 记账拒单(替换原名称在库检查
        # privilege_target_missing)。
        return _reject(sig, REJECT_TOOL_TARGET_XY_UNRESOLVED,
                       field_name='equips',
                       expected='owned_equip_xy 含 (tgt_cx, tgt_cy) 条目',
                       actual=f'xy=({param.tgt_cx},{param.tgt_cy})',
                       evidence='tool_privilege_equip')
    target = privilege_counterpart(item)
    # 合并单笔:反查产物严格移除工具 ∧ 变换同笔(映射桥 privilege_counterpart;
    # 禁拆两笔——拆两笔 = 中间态 + 二次失配面)。前置 index 自然 ValueError
    # 防静默空变换(反查命中但名单缺条目 = 禁消费窗口违反响亮暴露)。
    inv.index(item)
    new_inv = list(inv)
    new_inv.remove(tool)
    new_inv = [target if n == item else n for n in new_inv]
    gs.write_logic(gs.equips, new_inv, produced_by=TOOL_USE_REPORT_PRODUCER,
                   evidence=f'tool_privilege_equip:{item}>{target}',
                   sig=sig)
    return LogicOutcome(applied=True,
                        reason=f'privilege_transformed({target})')


# ============================================================ 扳手族

def _wrench_report(gs: GameState, param: Any, sig: ChannelSig, *,
                   tool_name: str, consume: bool) -> LogicOutcome:
    """扳手族共用实现:**两笔 write_logic**——①equips 合并写 = 移除工具
    (``consume``;精密扳手无限次不递减)+ 追加目标角色全部穿戴件;
    ②目标角色行域穿戴清空。归属迁移非获得,不走获得链。
    工具名 = 源坐标反查产物,按 consume 分支分裂处置(总契约):拆装扳手
    (consume=True)反查不到 = ``tool_xy_unresolved`` 拒单零写(工具消耗笔
    是反查产物辖域);精密扳手(consume=False)**豁免不拒单**——无消耗笔
    可拒,拒单 = 物理卸装无账(行域清空写不落、账实分裂靠 reconcile 兜底,
    对照表未刷新前恒拒 = 语义倒退),equips 追加穿戴件与行域清空照写,
    evidence 注记本码形态。槽位解析失败 = 拒单
    (tool_target_unit_missing 升格 applied=False)。"""
    _validate_sig(sig, ('logic_action',))
    unit = _resolve_row_unit(gs, param.row, param.slot)
    if unit is None:
        return _reject(sig, DEFECT_TARGET_UNIT_MISSING,
                       field_name='deployed',
                       expected=f'({param.row},{param.slot}) 有单位',
                       actual='未观察/漂移无单位',
                       evidence=f'tool_{tool_name}')
    tool = resolve_item_by_xy(gs, param.tool_cx, param.tool_cy)
    xy_note = ''
    if tool is None:
        if consume:
            # 拆装扳手:源键反查不到 = 记账拒单(消耗笔辖域)。
            return _reject(sig, REJECT_TOOL_XY_UNRESOLVED,
                           field_name='equips',
                           expected='owned_equip_xy 含 (tool_cx, tool_cy) 条目',
                           actual=f'xy=({param.tool_cx},{param.tool_cy})',
                           evidence=f'tool_{tool_name}')
        # 精密扳手豁免(无消耗笔可拒):evidence 注记本码形态,不拒单。
        xy_note = f'|{REJECT_TOOL_XY_UNRESOLVED}'
    worn = list(unit.equips or [])
    ev = f'tool_{tool_name}@{param.row}{param.slot}{xy_note}'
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
            # 反查产物严格移除(命中但名单缺条目 = 禁消费窗口违反)。
            new_inv.remove(tool)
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
    """投影仪族共用实现:源工具反查 → ①equips ``write_logic`` 反查产物
    严格移除;②获得走链 ``gain_character(char, 1★)``(复制进席触发
    3 合 1 = 口述·权威 2026-09-21;席满溢出/落点 = 链语义承接)。
    费用门(≤3,注册表现读 ``bench_char_cost``)前置查 = 防御纵深(动作
    发出点判据面已覆盖),超门 = 留存证据零写(applied=True 保留);
    源键反查不到 = 记账拒单(tool_xy_unresolved,消耗笔辖域);槽位解析
    失败 = 拒单(tool_target_unit_missing 升格 applied=False)。"""
    _validate_sig(sig, ('logic_action',))
    unit = _resolve_row_unit(gs, param.row, param.slot)
    if unit is None:
        return _reject(sig, DEFECT_TARGET_UNIT_MISSING,
                       field_name='deployed',
                       expected=f'({param.row},{param.slot}) 有单位',
                       actual='未观察/漂移无单位',
                       evidence=f'tool_{tool_name}')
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
    tool = resolve_item_by_xy(gs, param.tool_cx, param.tool_cy)
    if tool is None:
        # 源键反查不到 = 记账拒单(工具消耗笔辖域;费用门在先 = 门内分支
        # 先拦,反查拒单不改变门语义)。
        return _reject(sig, REJECT_TOOL_XY_UNRESOLVED,
                       field_name='equips',
                       expected='owned_equip_xy 含 (tool_cx, tool_cy) 条目',
                       actual=f'xy=({param.tool_cx},{param.tool_cy})',
                       evidence=f'tool_{tool_name}')
    ev = f'tool_{tool_name}@{param.row}{param.slot}'
    inv = _equips_inv(gs)
    if inv is None:
        _defect_zero_write(sig, DEFECT_BRIDGE_ZERO_WRITE,
                           field_name='equips', expected='equips 已观察',
                           actual='equips 未观察(None)',
                           evidence=ev, detail='equips_unobserved')
    else:
        new_inv = list(inv)
        new_inv.remove(tool)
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
    """好运令牌上报:**零写 + 留存证据**(kind=``tool_token_not_admitted``
    注记)。动作发出点判据面 fail-closed 永不准入(R9 判据批待办,禁无判据
    发出),写端随 R9 判据批;本函数在场 = 命名规约完备测试对象。"""
    _validate_sig(sig, ('logic_action',))
    _ = gs
    _emit_defect(field_name='equips',
                 expected='令牌发射永不准入(判据面 fail-closed,写端随 R9 判据批)',
                 actual=f'收到令牌上报(row={param.row!r},slot={param.slot!r})',
                 evidence='tool_lucky_token', sig=sig,
                 kind=DEFECT_TOKEN_NOT_ADMITTED)
    return LogicOutcome(applied=True, reason='token_not_admitted')
