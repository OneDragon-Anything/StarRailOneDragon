"""货币战争动作上报:穿装备(report_action_wear_equip_param)。动作上报函数族拆分件(每动作一文件;族规约与解析入口 = 包 ``cw_action_report.__init__`` docstring)。
游戏规则出处 = docs/game/currency_war/research/equipment_mechanics.md「穿着即合成」。穿戴落位与合成同一写序完成:owned 摘件 → worn 集合成 → 目标域整表重建写(合成产物落 worn 集尾)。
骇客改件:穿在身上显示在卡片左上角,不占卡片下面的 3 个装备位 → 写目标的 ``corner_equip``(已有就顶替),
不进 ``_wear_synthesis``、不数 ``WEAR_LIMIT``;库存减一照旧。
融合召唤:穿戴时同进阶对合成对应特权件(净减 1 件),与基础档边同入 ``_wear_synthesis`` 循环逐轮求值;锻冶专家:刃:刃栏内合成进阶装备变为特权装备,变换折叠进 worn 单笔、次数扣减独立成笔。
拒绝 = 零写 + 留存证据:坐标反查不到 → ``wear_item_xy_unresolved``;槽位解析失败(越界/空槽 = 陈旧提案)→ ``wear_target_unit_missing``;
合成后仍超 ``WEAR_LIMIT`` → ``wear_over_cap_rejected``(上限按合成后计:穿着即合成可能净减件数);
反查命中但库存名单缺条目 → ``wear_not_in_inventory``(拒单回执代替抛异常——拖拽之后抛异常,框架会把节点从头重跑、每遍重新拖)。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from sr_od.application.currency_war.data.cw_synthesis import synthesize_target
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchView,
    ChannelSig,
    GameState,
    LogicOutcome,
    Unit,
    _emit_defect,
    _validate_sig,
    resolve_item_by_xy,
    unit_is_unknown,
)
from sr_od.services.currency_war.currency_war_def import (
    CAT_ADVANCED_EQUIP,
    CAT_HACKER_MOD,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 角色穿戴上限(equipment_mechanics.md「角色上限 3 件」定案)。
WEAR_LIMIT: int = 3


def is_hacker_mod(name: str) -> bool:
    """这件算不算骇客改件:在装备注册表里、类别 = ``CAT_HACKER_MOD``。不在注册表里的名字不算。
    骇客改件的判据全仓只留这一份:穿戴上报写卡片左上角、穿戴分配拦第二件都查它。"""
    eq = _CW.equipments.get(name)
    return eq is not None and eq.category == CAT_HACKER_MOD

_PRODUCER = 'CwActionWearEquipParam'


def _wear_synthesis(equips: list[str],
                    convert: Callable[[str], str] | None = None,
                    fuse_privilege: Callable[[str], str | None] | None = None,
                    ) -> tuple[list[str], bool]:
    """穿着即合成(worn 集内两两配方,循环至无可合成;基础件对数有限、每次合成件数 −1,保证终止)。
    convert = 合成产物获得转换注入(None = 零转换感知),产物以替换名入 worn 集、不再参与后续配方,只辖基础档边;fuse_privilege = 融合召唤特权档边注入(None = 零特权感知),特权件 recipes 空不属配方组件域。
    Returns:``(合成后 worn 集, 是否发生特权档合成)``——第二元 = evidence 后缀标记的判定输入。
    """
    items = list(equips)
    fused_privilege = False
    changed = True
    while changed:
        changed = False
        for i in range(len(items)):
            merged = False
            for j in range(i + 1, len(items)):
                target: str | None = synthesize_target(items[i], items[j])
                base_edge = target is not None
                if target is None and fuse_privilege is not None \
                        and items[i] == items[j]:
                    target = fuse_privilege(items[i])
                    fused_privilege = fused_privilege or target is not None
                if target is not None:
                    if convert is not None and base_edge:
                        target = convert(target)
                    items = [t for k, t in enumerate(items)
                             if k not in (i, j)]
                    items.append(target)
                    merged = True
                    changed = True
                    break
            if merged:
                break
    return items, fused_privilege


def _synthesis_convert(gs: GameState) -> Callable[[str], str] | None:
    """持转换卡局返回合成产物替换回调;不持卡 = None,不 import 链模块(零开销)。
    判定惰性转调 cw_gain_chain 转换预测面——穿着即合成的产物 = 游戏侧
    「合成获得进阶装备」,须与获得链同判定。"""
    if not gs.active_strategies.value:
        return None
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        equip_gain_conversion_target,
    )
    return lambda item: equip_gain_conversion_target(gs, item) or item


_FUSE_CARD: str = '融合召唤'


def _synthesis_fuse_privilege(
        gs: GameState) -> Callable[[str], str | None] | None:
    """持融合召唤卡局返回「同进阶对 → 对应特权件」回调,None = 零特权感知
    (不持卡不 import cw_effect_inventory)。持卡判定在本构建前置;回调内
    逐轮校验进阶类别 + 特权件已登记(映射为后缀拼接非查表)。"""
    if _FUSE_CARD not in (gs.active_strategies.value or []):
        return None
    from sr_od.application.currency_war.kernel.cw_effect_inventory import (
        privilege_counterpart,
    )

    def _fuse(name: str) -> str | None:
        eq = _CW.equipments.get(name)
        if eq is None or eq.category != CAT_ADVANCED_EQUIP:
            return None
        target = privilege_counterpart(name)
        return target if target in _CW.equipments else None

    return _fuse


def _apply_forge_privilege(gs: GameState, unit: Unit, worn: list[str],
                           inputs: list[str], sig: ChannelSig) -> bool:
    """刃锻特权化支(锻冶专家:刃效果条目2):原位变换 ``worn`` 并独立扣减次数笔,返回是否发生特权化(evidence 后缀段判定输入)。门①持卡 ∧ 门②刃栏辖域由调用侧前置。
    门③产物判定 = 名字计数差分(禁名字集差分——重名产物场景刃栏已有同名进阶件时名字集差恒空而计数差非零),逐产物过进阶类别门 + 特权件已登记校验;特权产物与融合召唤净减件不在门③键域,两卡分支零重入。
    门④次数:``charges_left`` 现值 > 0 才逐件变换(缺省 1),多产物 × 次数不足按 worn 序最左优先;次数扣减 = 独立 evidence 笔(与变换写不同字段)。"""
    from sr_od.application.currency_war.kernel.cw_effect_inventory import (
        FORGE_PRIVILEGE_CARD,
        FORGE_PRIVILEGE_CHAR,
        privilege_counterpart,
    )
    if unit.char_id != FORGE_PRIVILEGE_CHAR:
        return False
    if FORGE_PRIVILEGE_CARD not in (gs.active_strategies.value or []):
        return False
    charges = int(gs.forge_privilege_charges_left.value or 0)
    in_count = Counter(inputs)
    budget = {n: c - in_count[n]
              for n, c in Counter(worn).items() if c - in_count[n] > 0}
    converted = False
    out: list[str] = []
    for name in worn:
        eq = _CW.equipments.get(name)
        if (charges > 0 and budget.get(name, 0) > 0 and eq is not None
                and eq.category == CAT_ADVANCED_EQUIP
                and privilege_counterpart(name) in _CW.equipments):
            out.append(privilege_counterpart(name))
            budget[name] -= 1
            charges -= 1
            converted = True
        else:
            out.append(name)
    if not converted:
        return False
    worn[:] = out
    gs.write_logic(gs.forge_privilege_charges_left, charges,
                   produced_by=_PRODUCER,
                   evidence='forge_privilege_consume', sig=sig)
    return True


def _locate_unit(gs: GameState, row: str, slot: int) -> tuple[str, int, Unit] | None:
    """按物理槽位定位穿戴目标单位:机械拖拽的真实落点 = 该槽位 avatar;槽位解析失败(越界/空槽)= 拒单,禁静默改目标。
    [索引定义] row ∈ 'front'|'back',slot = 画面物理槽位 1 基(= DeployedView 子表下标 + 1);取值时机 = 执行期现读。
    Returns:``(域键, 下标, 单位)``;未命中 = None。
    """
    view = gs.deployed.value
    if view is None or row not in ('front', 'back') or slot < 1:
        return None
    sub = (view.front_slots if row == 'front' else view.back_slots) or []
    if not (1 <= slot <= len(sub)):
        return None
    u = sub[slot - 1]
    if u is None:
        return None
    return (('front_row' if row == 'front' else 'back_row'), slot - 1, u)


def _write_mutated_domain(gs: GameState, domain: str, idx: int,
                          unit: Unit, sig: ChannelSig,
                          evidence: str = 'wear_worn') -> None:
    """目标域整表重建写(状态容器视图 frozen 链)。evidence 默认 = 基础档形态;
    持融合召唤局发生特权档合成时调用侧传 ``wear_worn|fuse_privilege`` 后缀形。"""
    if domain == 'bench':
        view = gs.bench.value
        slots = list(view.slots)
        slots[idx] = replace(slots[idx], unit=unit)
        gs.write_logic(gs.bench,
                       BenchView(slots=slots, capacity=view.capacity),
                       produced_by=_PRODUCER, evidence=evidence, sig=sig)
        return
    view = gs.deployed.value
    sub = list(view.front_slots if domain == 'front_row'
               else view.back_slots)
    sub[idx] = unit
    new_view = (replace(view, front_slots=sub) if domain == 'front_row'
                else replace(view, back_slots=sub))
    gs.write_logic(gs.deployed, new_view,
                   produced_by=_PRODUCER,
                   evidence=evidence, sig=sig)


def report_action_wear_equip_param(gs: GameState, param: Any,
                                   sig: ChannelSig) -> LogicOutcome:
    """穿装备上报(穿戴原子,发出即记账):坐标伴随域反查件名(param.src_cx/src_cy = 动作 op 实际拖过的坐标)→
    骇客改件写目标 ``corner_equip``(已有就顶替),其余 worn 集穿着即合成 → 目标单位所在域整表重建单写。
    row/slot = 画面物理槽位(计划步恒戳,机械拖拽落点),目标定位 = ``_locate_unit`` 纯槽位反查;拒绝分支(零写 + 留存证据):坐标反查不到 / 目标槽位解析失败 / 合成后超上限。
    目标格是未知格(有东西但认不出):参数没带 ``force_unknown`` = 拒单 ``target_unknown:<排><槽号>``;带了照常,那件穿到未知条目名下(对空名字照样成立)。
    反查产物摘除前做存在性前置(反查表与名单同源产出,不一致态 = 读屏后名单已变):名单缺条目 = 拒单 ``wear_not_in_inventory`` 零写就地返回——检查在域账之前,骇客改件的 corner 写与普通分支的穿戴域写、次数笔、摘除都不落;抛异常会让框架把节点从头重跑、每遍重新拖。
    """
    _validate_sig(sig, ('logic_action',))
    from dataclasses import replace as _dc_replace

    _grp_sig = (sig if sig.group_id is not None else _dc_replace(
        sig, group_id=f'act:{sig.actor}@{gs.write_seq + 1}'))

    def _reject(reason: str, expected: str, actual: str) -> LogicOutcome:
        _emit_defect(field_name='equips', expected=expected, actual=actual,
                     evidence='wear_equip_report', sig=_grp_sig, kind=reason)
        return LogicOutcome(applied=False, reason=reason)

    item = resolve_item_by_xy(gs, param.src_cx, param.src_cy)
    if item is None:
        # 拒单发生在拖拽之后:交还决策循环,观察链刷新对照表后自然重派,禁止补拖
        return _reject('wear_item_xy_unresolved',
                       'owned_equip_xy 含 (src_cx, src_cy) 条目',
                       f'xy=({param.src_cx},{param.src_cy})')
    located = _locate_unit(gs, param.row, param.slot)
    if located is None:
        return _reject('wear_target_unit_missing',
                       'row/slot 解析到在任单位(deployed)',
                       f'row={param.row!r} slot={param.slot!r}')
    domain, idx, unit = located
    if unit_is_unknown(unit) \
            and not bool(getattr(param, 'force_unknown', False)):
        return _reject(f'target_unknown:{param.row}{param.slot}',
                       f'({param.row},{param.slot}) 是认得出的角色',
                       '未知格(有东西但认不出;参数没带 force_unknown)')
    if item not in (gs.equips.value or []):
        # 拒单发生在拖拽之后:抛异常会让框架把节点从头重跑、每遍重新拖。
        return _reject('wear_not_in_inventory',
                       f'库存名单含反查产物 {item!r}',
                       '名单缺该条目(禁消费窗口;读屏后名单已变)')
    if is_hacker_mod(item):
        # 骇客改件穿到卡片左上角:不占下面的装备位,不进穿着即合成、不数上限;已有件按顶替记
        new_unit = replace(unit, corner_equip=item)
        _write_mutated_domain(gs, domain, idx, new_unit, _grp_sig,
                              evidence='wear_worn')
        owned = list(gs.equips.value or [])
        owned.remove(item)
        gs.write_logic(gs.equips, owned, produced_by=_PRODUCER,
                       evidence=f'owned[{item}] -1(穿戴)', sig=_grp_sig)
        return LogicOutcome(applied=True)
    worn, fused_privilege = _wear_synthesis(
        list(unit.equips) + [item],
        convert=_synthesis_convert(gs),
        fuse_privilege=_synthesis_fuse_privilege(gs))
    if len(worn) > WEAR_LIMIT:
        return _reject('wear_over_cap_rejected',
                       f'合成后 ≤{WEAR_LIMIT} 件',
                       f'合成后 {len(worn)} 件:{worn}')
    # 刃锻特权化(锻冶专家:刃):变换折叠进 worn 单笔(变换与合成写同一字段,
    # 次数扣减是不同字段的独立笔)。
    forge_converted = _apply_forge_privilege(
        gs, unit, worn, list(unit.equips) + [item], _grp_sig)
    new_unit = replace(unit, equips=worn)
    evidence = 'wear_worn'
    if fused_privilege:
        evidence += '|fuse_privilege'
    if forge_converted:
        evidence += '|forge_privilege'
    _write_mutated_domain(gs, domain, idx, new_unit, _grp_sig,
                          evidence=evidence)
    # 反查产物摘除(存在性前置已在域账前拒单兜住,见 docstring)。
    owned = list(gs.equips.value or [])
    owned.remove(item)
    gs.write_logic(gs.equips, owned, produced_by=_PRODUCER,
                   evidence=f'owned[{item}] -1(穿戴)', sig=_grp_sig)
    # 「合成装备时获得2次刷新」卡效果:合成次数 = 输入件数 − 输出件数,>0 才发放
    # 基础档与特权档合成都计入(特权档净减 1 件也算一次);惰性 import 防反向成环。
    merged = (len(unit.equips) + 1) - len(worn)
    if merged > 0:
        from sr_od.application.currency_war.kernel.cw_effect_inventory import (
            apply_on_merge_refresh_grant,
        )
        apply_on_merge_refresh_grant(gs, merges=merged, frame='wear')
    return LogicOutcome(applied=True)
