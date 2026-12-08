"""货币战争 装备穿戴计划构造(kernel 层):计划构造唯一入口 = ``_build_equip_wear_plan``,
机械执行宿主 = ``cw_wear_equip_action.CwActionWearEquipOp``(op 只做定位/拖拽/报告,禁二次求值判据);``EquipWearStep`` 及排序 helper 同住本模块。
kernel 不得依 operations/app/context(依赖方向),形参 duck 类型 Any;坐标伴随域 = gs.owned_equip_xy,:func:`wear_param_steps_of` 为发出面唯一消费口。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_strategy_session import (
    strategy_state_of,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionWearEquipParam,
)
from sr_od.services.currency_war.currency_war_def import EQUIP_TOOL_CATEGORY
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 前排槽位数(= screen_info 前排-1..4;deploy 侧同容量;自
#: 计划面消费)。
FRONT_SLOT_COUNT: int = 4


def _empty_slots(occupied: dict[int, list[str]], count: int) -> list[int]:
    """已穿槽位 dict → 空槽位序号列表(1-based)。
    ``occupied`` = ``{slot_idx: [装备名]}``(slot_idx 1-based);槽不在 dict = 空。只往空槽 drag,避免覆盖已穿装备。
    """
    return [i for i in range(1, count + 1) if i not in occupied]


def _prioritize_wearable(
    wearable: list[tuple[str, tuple[int, int]]],
    key_equips: list[str] | None,
) -> list[tuple[str, tuple[int, int]]]:
    """穿戴候选按 target_comp.key_equips 优先排序(命脉件在前,其余原序);无 target / 无 key_equips → 原序。
    ``key_equips`` 可含重复,按 multiplicity 消费(重复件也优先,但不超额)。
    """
    if not key_equips:
        return wearable
    remaining = list(key_equips)
    prioritized: list[tuple[str, tuple[int, int]]] = []
    rest: list[tuple[str, tuple[int, int]]] = []
    for name, pos in wearable:
        if name in remaining:
            prioritized.append((name, pos))
            remaining.remove(name)   # 消费一个 multiplicity(重复件不超额优先)
        else:
            rest.append((name, pos))
    return prioritized + rest


@dataclass(frozen=True)
class EquipWearStep:
    """单件穿戴计划步(计划随指令下发的契约载体),产出位 = ``_build_equip_wear_plan``;op 对计划只做机械执行(定位/拖拽/报告),禁二次求值。
    本步不带坐标,坐标 = 发出点经 :func:`wear_param_steps_of` 从状态容器取。
    字段坐标系:``row`` = 'front'|'back';``slot`` = 物理槽位 1-based(前排 1-4 / 后排 1-选档 N,非列表下标),产出期快照;``char_name`` = '' 表示 front-only 回退步。
    """
    item_name: str
    char_name: str
    row: str
    slot: int


@dataclass(frozen=True)
class EquipPlanBuild:
    """装备穿戴计划产出(``_build_equip_wear_plan`` 返回载体)。``steps`` = EquipWearStep 列表(产出期快照);``branch`` = 'm7'(角色级分配)| 'front_only'(身份读失败回退)。
    ``empty_reason`` = 计划空时的具名原因(遥测分键消费),非空计划时 '';``fail_reason`` = 资源前置缺失原因(ok 标志不置位,下帧重派),非空时 steps=[] 且不与 empty_reason 并用;
    ``owned_wearable_names`` = 本帧可穿名单快照,测试消费。
    """
    steps: list = field(default_factory=list)
    empty_reason: str = ''
    fail_reason: str = ''
    branch: str = 'm7'
    owned_wearable_names: list[str] = field(default_factory=list)


def wear_param_steps_of(build: EquipPlanBuild, gs: Any
                        ) -> tuple[list[CwActionWearEquipParam], int]:
    """计划步 → 穿装动作参数列表 + 坐标缺席步数。坐标从 ``gs.owned_equip_xy`` 按名游标序贯消费,
    同名多条逐件分帧消费;坐标候选缺席 = 该步本帧不产(计数返回值),经重观察后自然重派。
    ``back_slot_count`` = int(gs.back_layout.value or 6),与计划面 ``_bk_n or 6`` 同口径。
    """
    xy_map = gs.owned_equip_xy.value or {}   # None 守卫:未就绪 → 全跳过
    cursor: dict[str, int] = {}
    params: list[CwActionWearEquipParam] = []
    skipped = 0
    for step in build.steps:
        cands = xy_map.get(step.item_name) or []
        k = cursor.get(step.item_name, 0)
        if k >= len(cands):
            skipped += 1
            continue
        cx, cy = cands[k]
        cursor[step.item_name] = k + 1
        params.append(CwActionWearEquipParam(
            src_cx=int(cx), src_cy=int(cy),
            row=step.row, slot=step.slot,
            back_slot_count=int(gs.back_layout.value or 6),
            item_name=step.item_name, char_name=step.char_name))
    return params, skipped


def _build_equip_wear_plan(session: Any,
                           registry: Any = None) -> EquipPlanBuild:
    """装备穿戴计划产出位:事实源 = 状态容器读口,零读屏;occupied 自 deployed
    ``unit.equips`` 逻辑推导,不读 ``gs.occupied_equips``(动机见函数体注)。
    计划 = 入口观察期快照,执行前板面漂移 → 定位 miss → round_fail 下帧重派;owned 缺失走 fail_reason 通道。
    """
    from sr_od.application.currency_war.kernel.cw_comps import (
        EQUIP_CAPACITY,
        _wearable_gate_ok,
    )
    from sr_od.application.currency_war.kernel.cw_equip_env import (
        classify_item_hold,
        resolve_affix_priority_order,
        resolve_wear_release,
    )

    # ===== 事实源前置(状态容器现读,零读屏;fail_reason 通道)=====
    # Field None = 未观察 = 识别域未就绪 → 走 fail_reason 通道保守关。
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
    )
    _gs_c = game_state_of(session)
    _owned_v = _gs_c.equips.value
    if _owned_v is None:
        return EquipPlanBuild(
            fail_reason='装备观察域未就绪:owned'
                        '(装备模板库未加载/区域-道具装备 缺失)')
    owned_names = list(_owned_v)
    # 上阵视图现读(deployed 单字段完整槽位表,
    # 行内槽号 = 子表下标派生)
    deployed_view = _gs_c.deployed.value
    # 已穿槽位 = 逻辑态推导,不读 gs.occupied_equips 观察面——该面无穿戴写端,
    # 恒为入口快照,按它派发会与 kernel 穿戴上限判据(随每笔穿戴上报更新)脱节 → 无限重建计划自旋。
    # 键坐标系 (row, 物理槽位 1-based);空装槽位不入表;防御拷贝,禁反向污染状态容器。
    occupied_all: dict = {}
    if deployed_view is not None:
        for _rn, _sub in (('front', deployed_view.front_slots),
                          ('back', deployed_view.back_slots)):
            for _i, _u in enumerate(_sub or []):
                if _u is not None and _u.equips:
                    occupied_all[(_rn, _i + 1)] = list(_u.equips)
    # back_layout 读 Field 原值:None(未观察) = 布局未知双弃权帧,有值 = 槽数。
    # 禁 back_capacity_of——其 None→6 缺省会翻转弃权语义。
    _bk_raw = _gs_c.back_layout.value
    _bk_n = int(_bk_raw) if _bk_raw is not None else None
    _has_deployed = deployed_view is not None and any(
        u is not None
        for u in list(getattr(deployed_view, 'front_slots', None) or [])
        + list(getattr(deployed_view, 'back_slots', None) or []))
    _tgt_comp = strategy_state_of(session).target_comp
    # 过渡期持有:穿给当前上场的 5 人——key 命中件照穿,非 key 散件给当前板面
    # 高战力者(carry 优先);「攒给成型核心」只在已定型且 form 低时保留。
    _form = 0.0
    if _tgt_comp is not None and _has_deployed:
        from sr_od.application.currency_war.kernel.cw_comps import (
            form_progress,
        )
        _form = form_progress(_tgt_comp, _gs_c)
    # committed 一律读 cw_intention.committed_from(权威派生),勿另起推导。
    from sr_od.application.currency_war.kernel.cw_intention import (
        committed_from as _committed_from,
    )
    _committed = (_committed_from(session, _gs_c)
                  if (_gs_c is not None
                      and _gs_c.node.value is not None) else False)   # 缺供给 = 双轨保守侧(D2)
    # 开局轮(r≤2)无战斗,穿装备零战斗变现:非 key 散件攒到 r3 战斗轮再穿,
    # key_equips 命中件照穿;开局 hold 不依赖 target 存在,node 未观察镜像回 None。
    _hold_node = (_gs_c.node.value if _gs_c is not None else None)
    _round_now = (_hold_node.round_num
                  if (_hold_node is not None
                      and _hold_node.plane == 1) else None)
    # hold 收窄与生锈豁免的开关取自策略 registry;无 registry 属性时缺省全关。
    from sr_od.application.currency_war.kernel.cw_exec_state import ledger_node_type
    from sr_od.application.currency_war.kernel.cw_registry import (
        DEFAULT_REGISTRY,
    )
    _reg_eq = (registry or DEFAULT_REGISTRY)
    _node_type = ((_hold_node.kind or None)
                  if _hold_node is not None else None)
    if _node_type is None and _hold_node is not None and _round_now is not None:
        _node_type = ledger_node_type(session,
                                      _hold_node.plane,
                                      _round_now)
    # O1 门输入:后随节点 = 本备战帧之后第一个节点的台账类型(r+1);缺档 None → 门不中。
    _next_node_type = (
        ledger_node_type(session, _hold_node.plane,
                         _round_now + 1)
        if (_hold_node is not None
            and _round_now is not None) else None)
    # 环境信号只在本函数构造一次、整包传递;state 缺失(离线/旧栈)→ 空集,判据安全默认不启用。
    from sr_od.application.currency_war.kernel.cw_equip_env import (
        apply_equip_env_variants as _apply_env_variants,
    )
    from sr_od.application.currency_war.kernel.cw_equip_env import (
        build_equip_env_signals,
    )
    _equip_signals = build_equip_env_signals(_gs_c)
    # row1(opening) 域扣留走逐件判定(classify_item_hold),帧级 ``.hold`` 只覆盖 row2 域。
    _release = resolve_wear_release(
        _round_now, _node_type,
        _reg_eq.opening_hold_battle_gate_enabled,
        _reg_eq.opening_hold_battle_nodes,
        _tgt_comp, _form, _committed,
        sorted(_equip_signals.enemy_affixes),
        _reg_eq.rust_wear_release_enabled,
        next_node_type=_next_node_type)
    _hold = _release.hold
    # row2 帧级扣留不激活 fill——hold(攒给成型核心)优先,防两套意图打架。
    _fill_hold = _hold
    if _release.rust_release and (_release.opening_hold
                                  or _release.committed_hold):
        log.info('[cw-equip] 库藏生锈在场 → hold 豁免(owned 滞留喂敌),全量穿戴')
    elif _release.opening_hold or _hold:
        log.info('[cw-equip] hold 域活跃(row1=%s O1战斗前置=%s row2=%s '
                 'node=%s next_node=%s rust=%s penalty=%s form=%.2f):'
                 'opening 扣留收窄为逐件判定(21 号稿 §2.3)',
                 _release.opening_hold, _release.battle_precede_release,
                 _release.committed_hold, _node_type, _next_node_type,
                 _release.rust_release, _release.output_penalty_release,
                 _form)
    if _has_deployed:
        occupied_m7: dict[tuple[str, int], list[str]] = occupied_all
        deployed_by_name: dict[str, list] = {}
        _row_units: list[tuple[str, int, object]] = (
            [('front', i + 1, u)
             for i, u in enumerate(deployed_view.front_slots or [])
             if u is not None]
            + [('back', i + 1, u)
               for i, u in enumerate(deployed_view.back_slots or [])
               if u is not None])
        for _rn, _sn, d in _row_units:
            if d.char_id:
                deployed_by_name.setdefault(d.char_id, []).append(
                    (_rn, _sn, d))
        log.info('[cw-equip] M7 角色级分配:deployed=%s occupied=%s',
                 [(rn, sn, d.char_id) for rn, sn, d in _row_units],
                 {f'{r}{s}': '+'.join(v) for (r, s), v in occupied_m7.items() if v})
        # 计划面只消费件名(owned_names);坐标定位归执行位现读,不在计划面。
        wearable = [n for n in owned_names
                    if _CW.equipments.get(n) is not None
                    and _CW.equipments[n].category != EQUIP_TOOL_CATEGORY]
        # [cw!][grant] 遥测:每次派发记 owned 全量快照(含工具),离线 diff 相邻轮快照
        # = 各节点发放件数;plane/round 未观察显 '?'。
        _ref_node = (_gs_c.node.value
                     if _gs_c is not None else None)
        _own_ct: dict[str, int] = {}
        for n in owned_names:
            _own_ct[n] = _own_ct.get(n, 0) + 1
        log.info('[cw!][grant] plane=%s round=%s owned=%s',
                 _ref_node.plane if _ref_node is not None else '?',
                 _ref_node.round_num if _ref_node is not None else '?',
                 _own_ct)
        # 判读基准:「缺什么囤什么」——目标 K 的
        # 组件需求 − 当前库存正差,判读/值守按此报装备面。
        if _tgt_comp is not None and _tgt_comp.key_equips:
            from sr_od.application.currency_war.data.cw_synthesis import (
                hoard_gaps,
            )
            gaps = hoard_gaps(list(_tgt_comp.key_equips), list(owned_names))
            log.info('[cw!][hoard] gaps=%s', gaps or '库存已覆盖需求')
        if not wearable:
            log.info('[cw-equip] 无穿戴候选(count=%d,全工具/空)→ 计划空',
                     len(owned_names))
            return EquipPlanBuild(
                empty_reason='pool_empty(无穿戴候选)',
                branch='m7',
                owned_wearable_names=wearable)
        # free_slot = O2 门输入:存在有空装备槽的在场角色(源 = 已穿槽位逻辑推导面);
        # row1 域扣留按件级判定,同帧可「自由件穿+key 扣」并存。
        _free_slot_any = any(len(v) < EQUIP_CAPACITY
                             for v in occupied_m7.values())
        _releasable = [n for n in wearable
                       if not classify_item_hold(
                           _release, n, _tgt_comp, _free_slot_any)]
        if not _releasable:
            if _release.opening_hold:
                log.info('[cw-equip] opening(row1) 三门全不中'
                         '(保留域扣留)→ 计划空')
                _reason = ('opening_hold(row1):三门全不中'
                           '(保留域扣留)')
            else:
                log.info('[cw-equip] 扣留帧无 key_equips 命中(全攒着)→ 计划空')
                _reason = '过渡期hold:无 key_equips 命中(全攒着)'
            return EquipPlanBuild(
                empty_reason=_reason, branch='m7',
                owned_wearable_names=wearable)
        # 词缀条件优先层在**释放帧**重排(释放动作的次序)。
        _priority_order = resolve_affix_priority_order(
            _tgt_comp, deployed_view,
            sorted(_equip_signals.enemy_affixes), occupied_m7)
        #  装备分配入口(kernel/cw_equip_env.apply_equip_env_variants)。
        alloc, _env_actions = _apply_env_variants(
            _equip_signals, _reg_eq, session, _tgt_comp,
            deployed_view, _releasable, occupied_m7,
            hold_active=_fill_hold,
            priority_order=_priority_order)
        if not alloc:
            # 分配空做结构化归因(pool_empty/capacity_full/pairing_guard/no_deployed/unknown)。
            from sr_od.application.currency_war.kernel.cw_comps import (
                equip_alloc_empty_reason,
            )
            _empty_reason = equip_alloc_empty_reason(
                _tgt_comp, deployed_view, _releasable,
                occupied_m7)
            log.info('[cw-equip] 分配方案空 原因=%s(owned=%s)→ 计划空',
                     _empty_reason, _releasable)
            return EquipPlanBuild(
                empty_reason=f'分配方案空:{_empty_reason}', branch='m7',
                owned_wearable_names=wearable)
        steps: list = []
        for char_name, want in alloc:
            _picked: tuple[str, int] | None = None
            for _row, _slot, _d in deployed_by_name.get(char_name) or []:
                if (_row == 'front' and 1 <= _slot <= 4) \
                        or (_row != 'front' and 1 <= _slot <= (_bk_n or 6)):
                    _picked = (_row, _slot)
                    break
            if _picked is None:
                log.info('[cw-equip] %s 槽位坐标缺失 → 跳过该分配项(计划面)',
                         char_name)
                continue
            steps.append(EquipWearStep(item_name=want, char_name=char_name,
                                       row=_picked[0], slot=_picked[1]))
        return EquipPlanBuild(steps=steps, branch='m7',
                              owned_wearable_names=wearable)
    # ===== front-only 回退分支(身份读失败 fallback;key_equips 优先)=====
    # 前排已穿槽 = 已穿槽位逻辑推导面的前排切片(键 = 物理槽位,同采集层形态)。
    occupied = {slot: names for (row, slot), names in occupied_all.items()
                if row == 'front'}
    if occupied:
        log.info('[cw-equip] 前排已穿槽(跳过不覆盖): %s',
                 {k: '+'.join(v) for k, v in sorted(occupied.items())})
    slots = _empty_slots(occupied, FRONT_SLOT_COUNT)
    unknown = [n for n in owned_names if _CW.equipments.get(n) is None]
    if unknown:
        log.warning('[cw-equip] owned 观察命中但不在 EQUIPMENTS registry(名对齐缺失?R18 P1): %s',
                    sorted(set(unknown)))
    # 过滤工具类(拆装扳手/冶金炉等非拖拽穿戴);只过滤穿戴决策。
    # 元组里的 (0, 0) 位置分量无消费,仅保 _prioritize_wearable 的元组形状。
    _wearable_all = [n for n in owned_names
                     if _CW.equipments.get(n) is not None
                     and _CW.equipments[n].category != EQUIP_TOOL_CATEGORY]
    # 回退帧穿戴门(fail-closed):走单源 ``_wearable_gate_ok``——登记了「只能给谁穿」
    # 限制的件,空角色名查不出能穿 → 拒,只放没登记限制的件
    # (错杀 = 件滞留 owned,漏放 = 拖错白拖)。禁在此内联白名单。
    wearable = []
    _gate_held: list[str] = []
    for _n in _wearable_all:
        if _wearable_gate_ok([], '', _n):
            wearable.append((_n, (0, 0)))
        else:
            _gate_held.append(_n)
    if _gate_held:
        log.info('[cw-equip] 回退帧专属门拒穿(fail-closed,滞留 owned): %s',
                 sorted(set(_gate_held)))
    if not slots:
        # 「前排 avatar 全已穿」→ 空计划具名 NOOP(回退分支不挂哨兵)。
        log.info('[cw-equip] 前排 avatar 全已穿 → 计划空(回退分支)')
        return EquipPlanBuild(empty_reason='前排 avatar 全已穿',
                              branch='front_only',
                              owned_wearable_names=[n for n, _p in wearable])
    if not wearable:
        log.info('[cw-equip] 无穿戴候选(count=%d,全工具/空)→ 计划空(回退分支)',
                 len(owned_names))
        return EquipPlanBuild(empty_reason='pool_empty(无穿戴候选)',
                              branch='front_only',
                              owned_wearable_names=[])
    # 阵容驱动穿戴:优先穿 target_comp.key_equips 命脉件。
    _key_equips = (_tgt_comp.key_equips if _tgt_comp is not None else None)
    wearable = _prioritize_wearable(wearable, _key_equips)
    # 产出期快照:执行前中途合成耗件 → 计划步定位 miss → 计划失效,与 M7 主路径同一失效通道。
    steps_fb: list = []
    for (name, _pos), slot_idx in zip(wearable, slots, strict=False):
        steps_fb.append(EquipWearStep(item_name=name, char_name='',
                                      row='front', slot=int(slot_idx)))
    return EquipPlanBuild(steps=steps_fb, branch='front_only',
                          owned_wearable_names=[n for n, _p in wearable])
