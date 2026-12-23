"""货币战争动作上报:统一拖动(report_action_move_unit_param)。
动作上报函数族拆分件(每动作一文件;族规约与解析入口 = 包 ``cw_action_report.__init__`` docstring);状态容器、写入口与观察写端留在 ``kernel/cw_game_state``,本包 → 状态容器单向依赖。
统一拖动:四元组全域移动,字段写侧按「源域 × 目标域 × 目标槽占用态」写分支:
- bench→场上空槽 = 直落(锁校验 + 银狼变换窗 + 开拓者形态);
- bench→场上被占槽 = 交换(被占者回 bench 源槽,左上角件脱下清空;锁校验辖上场者);
- 场上→场上 = 纯换位(目标被占 = 场上互换;无锁无变换;左上角件跟着角色走);
- 场上→bench 空槽 = 下场(开拓者保守归一;左上角件脱下清空);
- 场上→bench 被占槽 = 交换(被挤出 bench 件上 field——锁校验辖此新上场件;下场件左上角件脱下清空);
- bench→bench = 席内挪位。
锁校验辖「新单位入场上」全形态;变换窗只 bench→上场触发;开拓者按目标排定形态、下场取保守归一(原样保留场上形态名 = 不变换即保守)。
"""

from __future__ import annotations

from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    LogicOutcome,
    _validate_sig,
)

#: 变换窗触发单位(银狼LV.999,3★):拖上场变下一费用档 1★
_TRANSFORM_CHAR_ID: str = '银狼LV.999'
_TRANSFORM_STAR: int = 3
_TRANSFORMED_STAR: int = 1


def _slot_of(bench_slots: list, front_slots: list, back_slots: list,
             domain: str, slot: int) -> tuple[list, int] | None:
    """域/槽(三域统一 1 基)→ (工作列表, 0 基下标) 换算;非法域/越界 → None。

    front/back/bench 一律 1 基(画面物理槽号)——
    单坐标系声明见 ``CwActionMoveUnitParam``。"""
    if domain == 'bench':
        if not 1 <= slot <= len(bench_slots):
            return None
        return bench_slots, slot - 1
    if domain == 'front':
        if not 1 <= slot <= len(front_slots):
            return None
        return front_slots, slot - 1
    if domain == 'back':
        if not 1 <= slot <= len(back_slots):
            return None
        return back_slots, slot - 1
    return None


def report_action_move_unit_param(gs: GameState, param: Any,
                                  sig: ChannelSig) -> LogicOutcome:
    """统一拖动上报:四元组载荷按推演矩阵写 bench/deployed 两状态容器(一次写 = 一次完整语义变更,两域各单字段整值替换)。
    拖拽语义 = 游戏规则:目标槽空 = 放置,有角色 = 交换——执行层零判效,本函数按同一规则推演字段写;源槽空/域外/槽越界/expect 失配 = applied=False 零写(陈旧提案)。
    上场分支(scr=bench ∧ dst=场上,含交换挤出形态)带三守卫:唯一性键(``board_unique_key``)/ 上场锁(``deploy_lock_block_reason``)/ 银狼变换窗(落场写下一费用档 1★ + 档行 + 级联)。场上→场上纯换位与下场/席内挪位无锁无变换。
    带左上角件(``corner_equip``)的角色下场或被换下到备战席时,那一件脱下清空(备战席卡片左上角没有图标;写回装备库存的记账不在此处)。
    起点或终点是未知格(有东西但认不出):参数没带 ``force_unknown`` = 拒单 ``target_unknown:<域><槽号>``(场上拖到场上、终点是未知格的也拒);
    带了未知条目当没有身份的条目跟着动作走(上场和备战席之间换形状),身份旁表的条目跟着搬。
    bench/deployed 写后不必写羁绊计数:``GameState.board`` 读时按上阵行现算(禁手写)。
    """
    _validate_sig(sig, ('logic_action',))
    from dataclasses import replace as _dc_replace

    from sr_od.application.currency_war.kernel.cw_deploy_logic import (
        board_unique_key,
    )
    from sr_od.application.currency_war.kernel.cw_economy import (
        effective_cost,
    )
    from sr_od.application.currency_war.kernel.cw_effect_inventory import (
        merge_cascade_write,
    )
    from sr_od.application.currency_war.kernel.cw_env_grants import (
        deploy_lock_block_reason,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BENCH_CAPACITY_DEFAULT,
        BenchSlot,
        BenchView,
        DeployedView,
        Field,
        bench_slot_is_unknown,
        unit_is_unknown,
        unknown_unit,
    )
    from sr_od.application.currency_war.kernel.cw_reconcile import (
        move_identity_sidecar,
    )

    _grp_sig = (sig if sig.group_id is not None else _dc_replace(
        sig, group_id=f'act:{sig.actor}@{gs.write_seq + 1}'))

    def _w(target: Field, value: Any, evidence: str) -> None:
        gs.write_logic(target, value, produced_by='CwActionMoveUnitParam',
                       evidence=evidence, sig=_grp_sig)

    src_domain = str(getattr(param, 'src_domain', '') or '')
    dst_domain = str(getattr(param, 'dst_domain', '') or '')
    _bview = gs.bench.value
    bench_slots = list(_bview.slots) if _bview is not None else []
    view = gs.deployed.value
    front_slots = list(view.front_slots) if view is not None else []
    back_slots = list(view.back_slots) if view is not None else []

    src_ref = _slot_of(bench_slots, front_slots, back_slots,
                       src_domain, int(param.src_slot))
    dst_ref = _slot_of(bench_slots, front_slots, back_slots,
                       dst_domain, int(param.dst_slot))
    if src_ref is None or dst_ref is None:
        return LogicOutcome(
            applied=False,
            reason=(f'move_slot_invalid:{src_domain}{param.src_slot}'
                    f'->{dst_domain}{param.dst_slot}'))
    src_list, src_i = src_ref
    dst_list, dst_i = dst_ref
    raw_src = src_list[src_i]
    # 未知格(有东西但认不出):参数带 force_unknown 才放行,未知条目当没有身份的条目跟着动作走
    force_unknown = bool(getattr(param, 'force_unknown', False))
    if src_domain == 'bench':
        if raw_src is None:
            return LogicOutcome(
                applied=False,
                reason=f'src_empty:{src_domain}{param.src_slot}')
        src_unknown = bench_slot_is_unknown(raw_src)
        if raw_src.kind != 'unit' and not src_unknown:
            return LogicOutcome(
                applied=False,
                reason=f'src_empty:{src_domain}{param.src_slot}')
        unit = unknown_unit() if src_unknown else raw_src.unit
    else:
        if raw_src is None:
            return LogicOutcome(
                applied=False,
                reason=f'src_empty:{src_domain}{param.src_slot}')
        src_unknown = unit_is_unknown(raw_src)
        unit = raw_src
    if src_unknown and not force_unknown:
        return LogicOutcome(
            applied=False,
            reason=f'target_unknown:{src_domain}{param.src_slot}')
    if not src_unknown and (unit is None
                            or not (getattr(unit, 'char_id', '') or '')):
        return LogicOutcome(
            applied=False, reason=f'src_no_identity:{src_domain}{param.src_slot}')
    if getattr(param, 'expect', '') \
            and unit.char_id != param.expect:
        return LogicOutcome(
            applied=False,
            reason=f'stale_proposal:{param.expect}!={unit.char_id}')

    # bench 域槽值 = BenchSlot(空槽 = kind 'empty' 对象,非 None);
    # 场上域槽值 = Unit | None。归一提取:bench 空/占位件 → None(占位
    # 件不可交互,fail-closed 拒);bench unit → 内嵌 Unit;场上直取。

    def _bench_entry(slot_val):
        if slot_val is None or getattr(slot_val, 'kind', 'unit') != 'unit':
            return None, (getattr(slot_val, 'kind', 'empty') != 'empty'
                          and slot_val is not None)
        return slot_val.unit, False

    raw_dst = dst_list[dst_i]
    if dst_domain == 'bench':
        occupier_unit, dst_blocked = _bench_entry(raw_dst)
        dst_unknown = raw_dst is not None and bench_slot_is_unknown(raw_dst)
        if dst_unknown and not force_unknown:
            return LogicOutcome(
                applied=False,
                reason=f'target_unknown:{dst_domain}{param.dst_slot}')
        if dst_blocked and not dst_unknown:
            return LogicOutcome(
                applied=False,
                reason=f'dst_not_unit_slot:{dst_domain}{param.dst_slot}')
        occupier = occupier_unit   # bench 域:occupier 即 Unit|None
        dst_empty = occupier is None and not dst_unknown
    else:
        occupier = raw_dst
        occupier_unit = raw_dst
        dst_unknown = unit_is_unknown(raw_dst)
        dst_empty = raw_dst is None
        # 目的格是未知件:守卫只看这一格,起点在备战席还是场上都拒(带了强制参数照换位记)
        if dst_unknown and not force_unknown:
            return LogicOutcome(
                applied=False,
                reason=f'target_unknown:{dst_domain}{param.dst_slot}')
    # 同槽直拖(源 == 目标)= 幂等零写成功(执行层噪声形态,零行为)。
    if src_ref == dst_ref:
        return LogicOutcome(applied=True)

    def _bench_slot(u) -> BenchSlot:
        return BenchSlot(kind='unit', unit=u)

    def _empty() -> BenchSlot:
        return BenchSlot(kind='empty')

    def _unknown_slot() -> BenchSlot:
        return BenchSlot(kind='unknown')

    # —— 上场分支守卫(bench→场上 与 场上→bench 被占挤出形态)——
    to_field = dst_domain in ('front', 'back') and src_domain == 'bench'
    swap_to_field = (dst_domain == 'bench' and src_domain in ('front', 'back')
                     and occupier_unit is not None)
    if to_field or swap_to_field:
        # 上场者 = bench 侧单位(to_field = 源;swap_to_field = 目标占者)。
        up_unit = unit if to_field else occupier_unit
        # 未知条目没有角色名:同名唯一、上场锁这两道按角色名触发的检查对它跳过
        if not unit_is_unknown(up_unit):
            _k = board_unique_key(up_unit)
            _others = [d for d in (*front_slots, *back_slots) if d is not None]
            if src_domain in ('front', 'back'):
                _others = [d for d in _others if d is not unit]
            if _k is not None and any(board_unique_key(d) == _k
                                      for d in _others):
                return LogicOutcome(applied=False,
                                    reason=f'duplicate_on_board:{_k}')
            _lock_reason = deploy_lock_block_reason(gs, up_unit)
            if _lock_reason is not None:
                return LogicOutcome(applied=False, reason=_lock_reason)

    # —— 字段写推演(按源域 × 目标域全分支)——
    transform = False
    _tier_before = 0
    if src_domain == 'bench' and dst_domain in ('front', 'back'):
        # bench → 场上:直落(dst 空)或被占者回 bench 源槽(交换)。备战席未知条目换成上场的未知形状。
        moved = unit
        _tier_before = effective_cost(gs, _TRANSFORM_CHAR_ID)
        transform = (moved.char_id == _TRANSFORM_CHAR_ID
                     and moved.star == _TRANSFORM_STAR
                     and _tier_before < 5)
        if transform:
            moved = _dc_replace(moved, star=_TRANSFORMED_STAR)
        dst_list[dst_i] = moved
        # 交换形:被挤下场的场上角色写回备战席源槽,左上角件脱下清空(同下场形态;
        # 与上面的上场变换写的是两个单位,互不覆盖)
        down = (_dc_replace(occupier_unit, corner_equip=None)
                if getattr(occupier_unit, 'corner_equip', None)
                else occupier_unit)
        src_list[src_i] = _empty() if dst_empty \
            else _unknown_slot() if dst_unknown \
            else _bench_slot(down)
    elif src_domain in ('front', 'back') and dst_domain == 'bench':
        # 场上 → bench:下场(dst 空)或交换(被挤出 bench 件上 field)。上场未知条目换成备战席的未知形状。
        # 带左上角件的角色离开上场位:左上角件脱下(清空,备战席卡片左上角没有图标;进装备库存那一笔随段 5)。
        moved_down = (_dc_replace(unit, corner_equip=None)
                      if not src_unknown and getattr(unit, 'corner_equip', None)
                      else unit)
        dst_list[dst_i] = _unknown_slot() if src_unknown else _bench_slot(moved_down)
        if dst_unknown:
            # 被挤上场的备战席条目是未知格:换成上场的未知形状
            src_list[src_i] = unknown_unit()
        elif dst_empty:
            src_list[src_i] = None   # 下场保守归一 = 原样
        else:
            up_unit = occupier_unit
            moved = up_unit
            _tier_before = effective_cost(gs, _TRANSFORM_CHAR_ID)
            transform = (moved.char_id == _TRANSFORM_CHAR_ID
                         and moved.star == _TRANSFORM_STAR
                         and _tier_before < 5)
            if transform:
                moved = _dc_replace(moved, star=_TRANSFORMED_STAR)
            src_list[src_i] = moved
    elif src_domain in ('front', 'back') and dst_domain in ('front', 'back'):
        # 场上 → 场上:纯换位(dst 空 = 挪排;被占 = 场上互换)。终点是未知件时未知条目搬到起点那一格。
        moved = unit
        src_list[src_i] = (occupier_unit
                           if occupier is not None else None)
        dst_list[dst_i] = moved
    else:
        # bench → bench:席内挪位(两槽互换或移入空槽)。
        dst_list[dst_i] = src_list[src_i]
        src_list[src_i] = raw_dst if dst_unknown \
            else _bench_slot(occupier_unit) if occupier is not None \
            else _empty()
    if src_unknown or dst_unknown:
        # 身份旁表的条目跟着未知条目搬;上场未知条目带着装备回到备战席时,装备转存进终点那一条
        move_identity_sidecar(
            gs, (src_domain, int(param.src_slot)),
            (dst_domain, int(param.dst_slot)),
            carry_equips=(unit.equips
                          if src_unknown and src_domain != 'bench'
                          and dst_domain == 'bench' else ()))

    _new_view = DeployedView(front_slots=front_slots,
                             back_slots=back_slots)
    _w(gs.bench, BenchView(slots=bench_slots,
                           capacity=(_bview.capacity if _bview is not None
                                     else BENCH_CAPACITY_DEFAULT)),
       'proj_move_unit_bench')
    _w(gs.deployed, _new_view, 'proj_move_unit_deployed')
    if transform:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            deployed_indexed_of_view,
        )
        _w(gs.lv999_cost_tier, _tier_before + 1, 'deploy_upgrade_tier')
        merge_cascade_write(
            gs, bench_slots, deployed_indexed_of_view(_new_view),
            rand=False, evidence='proj_move_lv999_merge',
            producer='CwActionMoveUnitParam', sig=_grp_sig,
            orig_view=_bview)
    return LogicOutcome(
        applied=True,
        reason=str(getattr(param, 'reason', '') or ''))

