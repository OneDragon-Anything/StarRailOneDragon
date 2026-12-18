"""货币战争 装备环境信号包(决策层读取口):环境信号构造、装备分配入口、
穿戴释放判据、词缀条件优先层求序与工具件消费判据。
``apply_equip_env_variants`` = EquipAll 唯一分配入口,现恒返回基分配直通;
hold 触发权归策略侧,执行层只消费 ``WearReleaseDecision.hold``,禁加第二套时机判断;
工具判据现只落冷启动分支(炉准入+扳手闸),其余 fail-closed 带拒因分键。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.services.currency_war.currency_war_def import EQUIP_TOOL_CATEGORY
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import Comp

# 环境词缀识别名(画面 OCR 原名;_CW.affix_effects 注册表同名)
EQUIP_ENV_FILL3_AFFIXES: tuple[str, str] = ('软弱无力', '额外打击')


@dataclass(frozen=True)
class EquipEnvSignals:
    """装备环境信号包(equip_all 决策调用处构造一次,门变体共享)。
    ``enemy_affixes`` = state.enemy_affixes(state 缺失 = 空集);
    ``plane``/``round_num`` = 预留字段。
    """
    enemy_affixes: frozenset[str]
    plane: int | None
    round_num: int | None


def build_equip_env_signals(state) -> EquipEnvSignals:
    """state → 信号包(state 缺失/字段未观察 = 安全默认,不抛错)。
    ``state`` = session 状态容器单例,None 与状态容器两态都宽容读。
    """
    if state is None:
        return EquipEnvSignals(enemy_affixes=frozenset(),
                               plane=None, round_num=None)
    _aff = getattr(state, 'enemy_affixes', None)
    _aff_val = getattr(_aff, 'value', _aff)   # Field 包装→.value;帧 list→自身
    affixes = list(_aff_val or [])
    node = getattr(state, 'node', None)
    node = getattr(node, 'value', None) if node is not None else None
    return EquipEnvSignals(
        enemy_affixes=frozenset(affixes),
        plane=int(node.plane) if node is not None else None,
        round_num=int(node.round_num) if node is not None else None,
    )


def apply_equip_env_variants(signals: EquipEnvSignals,
                             registry,
                             session,
                             comp: Comp | None,
                             view,
                             owned: list[str],
                             occupied: dict[tuple[str, int], list[str]] | None,
                             hold_active: bool,
                             priority_order: list[str] | None = None,
                             ) -> tuple[list[tuple[str, str]], list[str]]:
    """装备分配入口(EquipAll 唯一调用点,现恒返回基分配直通)。
    ``registry``/``session``/``signals``/``hold_active`` 为占位参数,已不参与取值;
    ``priority_order`` 直通 ``equip_allocation`` 同名参数(缺省 None 即不重排),禁内嵌评分。
    """
    from sr_od.application.currency_war.kernel.cw_comps import equip_allocation
    base = equip_allocation(comp, view, owned, occupied,
                            priority_order=priority_order)
    return base, []


# ===== 穿戴释放判据面 =====

@dataclass(frozen=True)
class WearReleaseDecision:
    """释放判据表评估产物;执行层只消费 ``hold`` 布尔释放位,禁加第二套时机判断。
    合并规则:扣留行任一命中即扣留,豁免行命中即解除对应扣留域——生锈豁免
    覆盖一切扣留(opening ∨ committed 都解);输出侧词缀豁免只覆盖 committed 扣留域,
    不覆盖 opening(生锈按 owned 滞留计罚,罚则词缀只在战斗结算时点施罚,r≤2 无罚结算点)。
    ``hold`` 现只覆盖 row2 域;opening 域消费一律走逐件判定 ``classify_item_hold``。
    """

    opening_hold: bool
    """row1:P1 r≤2 ∧ 当前节点非战斗类(R3 + 收窄;
    node_type 缺失维持 hold,观察缺失不改既有行为)。21 号稿收窄后本字段
    只表示「row1 帧域活跃」(逐件判定走 classify_item_hold),不再直接
    等于帧级扣留。"""
    committed_hold: bool
    """row2:已定型扣留(r70 过渡持有语义;激活 = committed 权威
    (cw_intention.committed_from)∧ 0<form<COMMIT_FRAC ∧ 非双轨;
    未定型(双轨)帧扣留不激活,18 号稿 §2.1 方向声明)。"""
    rust_release: bool
    """row4:库藏生锈在场豁免一切扣留(registry
    rust_wear_release_enabled 门)。"""
    output_penalty_release: bool
    """row5:输出侧罚则词缀在场豁免已定型扣留(18 号稿 §2.1 新裁行;
    载体 = data/affix_wear_semantics_data 结构化条目,行为无条件化——
    行为输入已就绪,按开关生命周期门不悬置默认关)。"""
    battle_precede_release: bool = False
    """O1(21 号稿 §2.3):后随节点为战斗类时,备战帧释放自由件+key 命中件
    (保留域④唯一件除外,有意行为变化)。"""
    node_type_unknown: bool = False
    """保留域⑤判据输入(21 号稿 §2.3):row1 帧域内 node_type 缺失
    (既有 None 回查);仅 row1 帧域内有意义。"""

    @property
    def hold(self) -> bool:
        """帧级释放位,True = 扣留,现只覆盖 row2 域。
        row1 域消费禁读本属性(同帧混合态不可表达),一律走 ``classify_item_hold``。
        """
        if self.rust_release:
            return False
        if self.committed_hold:
            return not self.output_penalty_release
        return False


def battle_precede_release_active(round_num: int | None,
                                  next_node_type: str | None,
                                  battle_gate: bool,
                                  battle_nodes: frozenset[str]) -> bool:
    """O1 战斗前置释放门,只覆盖 row1 帧域(P1 ∧ r≤2),后随节点为战斗类时释放。
    ``next_node_type`` = 本备战帧之后第一个节点的台账类型(执行层经
    ``ledger_node_type`` 读 r+1);缺失 → 门不中。
    """
    if round_num is None or round_num > 2:
        return False
    if not battle_gate or next_node_type is None:
        return False
    return next_node_type in battle_nodes


def is_unique_equipment(name: str) -> bool:
    """唯一件谓词:注册表 effect 正文含「唯一装备」即 True(取子串,兼容全角/半角括号)。
    唯一件的「全场唯一/一人一件」解读未实测,现按最强解读保守扣留。
    """
    e = _CW.equipments.get(name)
    return e is not None and '唯一装备' in e.effect


def is_free_item(name: str, comp) -> bool:
    """自由件 = 非 key_equips 候选 ∧ 非 RESERVED_COMPONENT ∧ 装备注册表登记 ∧ 非唯一件。
    ``comp`` 为 None 时 key 集为空,其余三条件照判。
    """
    from sr_od.application.currency_war.data.cw_synthesis import (
        RESERVED_COMPONENTS,
    )
    if _CW.get_equip(name) is None:
        return False
    keys = set(getattr(comp, 'key_equips', None) or []) if comp is not None \
        else set()
    if name in keys:
        return False
    if name in RESERVED_COMPONENTS:
        return False
    return not is_unique_equipment(name)


def classify_item_hold(decision: WearReleaseDecision, item_name: str,
                       comp, free_slot_available: bool) -> bool:
    """逐件扣留判定,True = 扣留,消费位唯一判据。求值序:生锈豁免(压倒保留域全体)
    → O1/O2 释放门(唯一件不适用)→ 保留域(RESERVED_COMPONENT/唯一件/非 key 已定型)
    → 清单外一律释放;row2 域 key 命中随时穿、其余扣;装备注册表未登记名(含消耗品)防御性返回 True。
    """
    from sr_od.application.currency_war.data.cw_synthesis import (
        RESERVED_COMPONENTS,
    )
    if _CW.get_equip(item_name) is None:
        return True
    if decision.rust_release:   # 求值序第 1 级:O3 压倒一切
        return False
    keys = set(getattr(comp, 'key_equips', None) or []) if comp is not None \
        else set()
    key_hit = item_name in keys
    unique = is_unique_equipment(item_name)
    if decision.opening_hold:
        # 第 2 级:O1/O2 释放门(逐件;唯一件除外)
        free = is_free_item(item_name, comp)
        if not unique and (decision.battle_precede_release
                           and (free or key_hit)):
            return False
        if free and free_slot_available:   # O2
            return False
        # 第 3 级:保留域①-⑤
        if item_name in RESERVED_COMPONENTS and not key_hit:
            return True   # ②
        if unique:
            return True   # ④(含唯一 key 件)
        if (not key_hit) and decision.committed_hold:
            return True   # ①(两行共现帧承接,叠加关系)
        # ⑤:node_type 缺失对剩余非 key 件维持 hold,其余清单外一律释放
        return (not key_hit) and decision.node_type_unknown
    if decision.committed_hold:  # row2 域
        return not (key_hit or decision.output_penalty_release)
    return False


def opening_hold_active(round_num: int | None, node_type: str | None,
                        battle_gate: bool, battle_nodes: frozenset[str]) -> bool:
    """row1:opening hold,开局轮(P1 r≤2)生效;仅当当前节点非战斗类才扣留
    (战斗类名单 = registry.opening_hold_battle_nodes)。
    降级:``round_num`` 缺失 → False;``node_type`` 缺失 → 维持 hold。
    """
    if round_num is None or round_num > 2:
        return False
    if not battle_gate:
        return True
    if node_type is None:
        return True
    return node_type not in battle_nodes


def committed_hold_active(comp, form: float, committed: bool) -> bool:
    """row2:已定型扣留。激活 = 阵容非 None ∧ 0<form<COMMIT_FRAC ∧ committed。
    ``committed`` 即「非双轨」,权威派生 = ``cw_intention.committed_from``;
    未定型(双轨)帧扣留不激活——「攒给成型核心」只在目标核心已定时保留。
    """
    from sr_od.application.currency_war.kernel.cw_comps import COMMIT_FRAC
    return comp is not None and 0.0 < form < COMMIT_FRAC and committed


def rust_release_active(enemy_affixes: list[str] | None, gate: bool) -> bool:
    """row4:库藏生锈豁免。滞留边际代价在计件封顶(registry cap=10)内单调上升,
    压倒「攒给成型核心」的机会成本。"""
    if not gate:
        return False
    from sr_od.application.currency_war.kernel.cw_comps import RUST_AFFIX_NAME
    return RUST_AFFIX_NAME in set(enemy_affixes or [])


def output_penalty_release_active(enemy_affixes: list[str] | None) -> bool:
    """row5:输出侧罚则词缀在场。判据源 = data/affix_wear_semantics_data:
    条目存在 ∧ ``wear_predicate`` 非空 ∧ ``penalty_side == 'output'`` 才算已登记,
    缺结构化条目的散文词缀不进。互检显警只 log 不拦截。
    """
    from sr_od.application.currency_war.data.affix_wear_semantics_data import (
        WEAR_AFFIX_SEMANTICS,
        check_wear_semantics_coverage,
    )
    for w in check_wear_semantics_coverage():
        log.warning('[cw-equip-rel] 词缀穿戴语义互检显警: %s', w)
    for a in set(enemy_affixes or []):
        e = WEAR_AFFIX_SEMANTICS.get(a)
        if e is not None and e.wear_predicate is not None \
                and e.penalty_side == 'output':
            return True
    return False


def resolve_wear_release(round_num: int | None, node_type: str | None,
                         battle_gate: bool, battle_nodes: frozenset[str],
                         comp, form: float, committed: bool,
                         enemy_affixes: list[str] | None,
                         rust_gate: bool,
                         next_node_type: str | None = None,
                         ) -> WearReleaseDecision:
    """释放判据表评估,策略侧唯一入口;row1 帧域扣留走逐件判定 ``classify_item_hold``。
    行 3(战斗类节点释放)不单独出字段——它是 row1 的否定支
    (opening_hold=False 即释放)。多行命中合并规则见 ``WearReleaseDecision`` 注。
    """
    opening = opening_hold_active(round_num, node_type, battle_gate, battle_nodes)
    committed_h = committed_hold_active(comp, form, committed)
    rust = rust_release_active(enemy_affixes, rust_gate)
    penalty = output_penalty_release_active(enemy_affixes)
    return WearReleaseDecision(
        opening_hold=opening,
        committed_hold=committed_h,
        rust_release=rust,
        output_penalty_release=penalty,
        battle_precede_release=battle_precede_release_active(
            round_num, next_node_type, battle_gate, battle_nodes),
        node_type_unknown=(opening and node_type is None),
    )


def resolve_affix_priority_order(comp, view,
                                 enemy_affixes: list[str] | None,
                                 occupied: dict[tuple[str, int], list[str]] | None = None,
                                 ) -> list[str] | None:
    """词缀条件优先层求序,限输出侧罚则族;返回 ``equip_allocation(priority_order=...)``
    的重排输入序,None = 词缀层不启用,回落基分配序。返回序成员在分配侧都会被吃满至容量,
    故只放「谓词未满足成员 ∪ core」;纯函数,执行层禁内嵌评分。
    """
    if comp is None:
        return None   #:未定型帧词缀谓词集合退化,零重排
    from sr_od.application.currency_war.data.affix_wear_semantics_data import (
        WEAR_AFFIX_SEMANTICS,
    )
    entries = []
    for a in set(enemy_affixes or []):
        e = WEAR_AFFIX_SEMANTICS.get(a)
        if e is not None and e.wear_predicate is not None \
                and e.penalty_side == 'output':
            entries.append(e)
    if not entries:
        return None
    from sr_od.application.currency_war.kernel.cw_comps import (
        _iter_deployed_rows,
        carry_anchor,
    )
    _units = _iter_deployed_rows(view)
    present = [getattr(d, 'char_id', '') for _rn, _sn, d in _units
               if getattr(d, 'char_id', '')]
    if not present:
        return None
    occ = occupied or {}
    worn: dict[str, int] = {}
    for _rn, _sn, d in _units:
        n = getattr(d, 'char_id', None)
        if not n:
            continue
        cnt = len(occ.get((_rn, _sn), []))
        worn[n] = worn.get(n, 0) + cnt
    # 基序:carry_anchor → core_chars → 其余在场(deployed 序)
    base: list[str] = []
    _anchor = carry_anchor(comp)
    if _anchor and _anchor in present:
        base.append(_anchor)
    for c in comp.core_chars:
        if c in present and c not in base:
            base.append(c)
    for c in present:
        if c not in base:
            base.append(c)
    # 谓词未满足 = 任一已登记输出侧条目的 N 未达(多词缀各谓词都须满足)
    unsatisfied = [c for c in base
                   if any(worn.get(c, 0) < e.wear_predicate[1] for e in entries)]
    if not unsatisfied:
        return None   # 谓词满足 → 回落基分配序(零重排)
    core_set = set(comp.core_chars)
    rest_cores = [c for c in base if c not in unsatisfied and c in core_set]
    return unsatisfied + rest_cores


# ===== 工具件消费判据面 =====

#: G1 动作发出点准入标志(开分支判据):工具动作是新的执行动作类,不走穿戴通道。
#: 拒因分键:判据拒原样透传,准入拒(TOOL_REJECT_G1_NOT_ADMITTED)仅在通道未开时出现。
#: 对照测试 sr-od-test/test_cw_tools_exec_channel.py。
TOOL_EXEC_CHANNEL_READY: bool = True

TOOL_REJECT_G1_NOT_ADMITTED: str = 'g1_not_admitted(执行通道未建档)'
TOOL_REJECT_NO_TARGET: str = 'key_equips 空(recycle_qualified 空集,fail-closed)'
TOOL_REJECT_IN_DEMAND: str = '件在需求向量内(留合成)'
TOOL_REJECT_M1_GAP: str = 'm=1 缺件专留(不值得喂炉)'
TOOL_REJECT_DEST_UNREADY: str = '去向登记制未落地(10 号稿 §2.1.2)'
TOOL_REJECT_RC_MISSING: str = 'R(c) 缺档 fail-closed(21 号稿 §3.4)'
TOOL_REJECT_COLD_START_LATER: str = '冷启动分支外(10 号稿 §2.1.7 准入顺序)'


@dataclass(frozen=True)
class ToolAction:
    """单件工具的判据评估产物(到货拍评估一次,不进跨轮计划)。
    ``tool`` = 工具注册名;``action`` = 拟执行动作;``usable`` = 判据是否放行;
    ``reason`` = usable=False 时的拒因分键(usable=True 时为 '')。
    """
    tool: str
    action: str
    usable: bool
    reason: str = ''


def _privilege_base_name(priv_name: str) -> str | None:
    """特权件名 → 对应进阶成品名('X·特权' → 'X';非特权名 → None)。
    特权件无合成/炉/令牌通道,特权卡是唯一获取通道,映射按注册表命名规则。
    """
    suffix = '·特权'
    if not priv_name.endswith(suffix):
        return None
    return priv_name[: -len(suffix)]


def evaluate_tool_actions(owned: list[str], comp) -> list[ToolAction]:
    """工具件消费判据(纯函数)。门 A:备战期 owned 快照到达时评估一次,不进跨轮计划;
    门 B:工具动作零金币,经济审只查「被操作装备在不在目标需求向量里」;
    门 C:一次性工具不可逆,证据要求更高——现只落冷启动两件(炉准入+扳手闸),其余 fail-closed 带拒因分键。
    """
    from sr_od.application.currency_war.data.cw_synthesis import (
        hoard_gaps,
        recycle_qualified,
    )
    keys = list(getattr(comp, 'key_equips', None) or []) if comp is not None \
        else []
    owned_set = list(owned or [])
    tools = sorted({n for n in owned_set
                    if _CW.equipments.get(n) is not None
                    and _CW.equipments[n].category == EQUIP_TOOL_CATEGORY})
    actions: list[ToolAction] = []
    for t in tools:
        if t == '冶金炉':
            if not keys:
                actions.append(ToolAction(t, 'furnace_single', False,
                                          TOOL_REJECT_NO_TARGET))
                continue
            rq = recycle_qualified(keys)
            burnable = [b for b in owned_set if b in rq]
            if not burnable:
                continue   # 无死库存可烧,不产条目(非拒因,是无操作面)
            gaps = hoard_gaps(keys, owned_set)
            positive = [g for g, v in gaps.items() if v > 0]
            if len(positive) == 1:
                actions.append(ToolAction(t, 'furnace_single', False,
                                          TOOL_REJECT_M1_GAP))
            else:
                actions.append(ToolAction(t, 'furnace_single', True))
        elif t in ('拆装扳手', '精密拆装扳手'):
            actions.append(ToolAction(t, 'wrench_detach', False,
                                      TOOL_REJECT_DEST_UNREADY))
        elif t in ('员工投影仪', '完美投影仪'):
            actions.append(ToolAction(t, 'projector_copy', False,
                                      TOOL_REJECT_COLD_START_LATER))
        elif t == '好运令牌':
            actions.append(ToolAction(t, 'lucky_token_pick', False,
                                      TOOL_REJECT_RC_MISSING))
        elif t == '特权赋予卡':
            hit = any(_privilege_base_name(k) in owned_set
                      for k in keys if _privilege_base_name(k) is not None)
            if hit:
                actions.append(ToolAction(t, 'privilege_upgrade', True))
            else:
                actions.append(ToolAction(t, 'privilege_upgrade', False,
                                          TOOL_REJECT_IN_DEMAND))
        else:
            # 未逐件建模的工具新条目(注册表扩容)一律 fail-closed,
            # 拒因复用冷启动分键;扩容批回本函数补行。
            actions.append(ToolAction(t, 'unknown_tool_action', False,
                                      TOOL_REJECT_COLD_START_LATER))
    return actions


def admitted_tool_actions(actions: list[ToolAction]) -> list[ToolAction]:
    """G1 动作发出点准入过滤:usable ∧ 执行通道就绪(TOOL_EXEC_CHANNEL_READY)才可发出。
    通道未就绪时全部拒(g1_not_admitted 分键),原判据拒因保留在先,两类拒因分开可见。
    """
    if TOOL_EXEC_CHANNEL_READY:
        return list(actions)
    out: list[ToolAction] = []
    for a in actions:
        out.append(a if not a.usable else ToolAction(
            a.tool, a.action, False, TOOL_REJECT_G1_NOT_ADMITTED))
    return out


def tool_use_params_of(gs, atoms: list[tuple[str, str, str]]
                       ) -> tuple[list, int]:
    """工具原子判据条 → equip 模式动作参数列表 + 缺席原子数。
    ``atoms`` = (tool_name, action_kind, target_name),``action_kind`` 词表外直接报错。
    源坐标从 ``gs.owned_equip_xy``、目标槽位号从 ``gs.owned_equip_cells`` 按名游标序贯消费,
    源坐标与目标槽位号齐备才产原子;任一缺席本帧不产(计数返回值)。
    落点守卫(实机):目标候选槽位号在装备栏左列(≥ ``EQUIP_TGT_LEFT_COLUMN_SLOT_MIN``)或
    顶部材料带(≤ ``EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX``)不可当落点(见两常量的注释),
    推进目标游标换下一候选(左列件只当拖拽源),候选全不可当落点 = 本帧不产计数;
    工具源候选不判;sim 装配 = 机械拖拽不发生,占位槽位号没有几何意义,不判。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        owned_equip_slots_of,
    )
    from sr_od.application.currency_war.kernel.cw_vocab import (
        EQUIP_TGT_LEFT_COLUMN_SLOT_MIN,
        EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX,
        CwActionFurnaceUseParam,
        CwActionPrivilegeCardUseParam,
    )

    # kernel → sim 判据经 cw_sim_ports 函数内惰性 import(模块级反向即环)
    from sr_od.application.currency_war.sim import cw_sim_ports
    xy_map = gs.owned_equip_xy.value or {}   # None 守卫:未就绪 → 全跳过
    cells_unobserved = gs.owned_equip_cells.value is None
    cursor: dict[str, int] = {}
    params: list = []
    skipped = 0
    guard_live = cw_sim_ports.mechanical_io_allowed()

    def _peek_xy(name: str):
        """按名窥视当前游标坐标候选(不推进;缺席 = None)。"""
        cands = xy_map.get(name) or []
        k = cursor.get(name, 0)
        return cands[k] if k < len(cands) else None

    def _peek_slot(name: str):
        """按名窥视当前游标槽位号候选(不推进;缺席 = None)。"""
        if cells_unobserved:
            return None   # 格子读数没读到:候选恒缺席(全跳过)
        cands = owned_equip_slots_of(gs, name)
        k = cursor.get(name, 0)
        return cands[k] if k < len(cands) else None

    for tool_name, action_kind, target_name in atoms:
        if action_kind == 'furnace_single':
            param_cls = CwActionFurnaceUseParam
        elif action_kind == 'privilege_upgrade':
            param_cls = CwActionPrivilegeCardUseParam
        else:
            raise AssertionError(
                f'tool_use_params_of action_kind={action_kind!r} 词表外'
                '(值域 = furnace_single/privilege_upgrade)')
        tool_c = _peek_xy(tool_name)
        tgt_slot = _peek_slot(target_name)
        while guard_live and tgt_slot is not None \
                and (tgt_slot >= EQUIP_TGT_LEFT_COLUMN_SLOT_MIN
                     or tgt_slot <= EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX):
            # 不可当落点的候选(左列/材料带):推进目标游标换下一候选,防
            # 不可落点候选白占游标卡死同帧可落点候选。
            cursor[target_name] = cursor.get(target_name, 0) + 1
            tgt_slot = _peek_slot(target_name)
        if tool_c is None or tgt_slot is None:
            skipped += 1
            continue
        cursor[tool_name] = cursor.get(tool_name, 0) + 1
        cursor[target_name] = cursor.get(target_name, 0) + 1
        params.append(param_cls(
            target_kind='equip',
            tool_cx=int(tool_c[0]), tool_cy=int(tool_c[1]),
            slot=int(tgt_slot)))
    return params, skipped
