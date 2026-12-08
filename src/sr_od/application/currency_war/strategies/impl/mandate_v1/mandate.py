"""cw4 骨架义务执行器:每备战期执行一个骨架 pass,骨架动作 mandate=True(遥测可分离统计)。
执行序 = M5 开局板 → M2 线成员买入 → M4 腾席卖出 → M1 同帧部署 → M3 升级整批 → M1′ 新人口位补部署 → M6 富余转压牌库 → M7 装备转移。
四硬约束:①可负担(整批合计) ②席位(槽位、等级 cap、同名同星≤1) ③S 预留(整买目标预留金不被非 S 组成动作吃掉) ④不可逆护栏(卖出线内/骨架/插件件不在骨架动作集)。
HP 不进任何检查点。M2→M4 重试环:买入遇 bench 满触发 M4 腾席,重试上限 ≤B=9(bench 容量注册表直读);M4 本次 0 发出 ⇒ 立即放弃 + 遥测。
部署/买入意图的输入 = 买入结算后 bench/cap/dup 黑板全量现读,每帧重建,不用跨帧快照。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_economy import (
    REFRESH_COST_BASE,
)
from sr_od.application.currency_war.kernel.cw_exec_state import (
    BENCH_CAPACITY,
)
from sr_od.application.currency_war.kernel.cw_intention import (
    locked_buy_cap_hold,
)
from sr_od.application.currency_war.kernel.cw_merge_simulate import (
    count_merge_material_blocked,
    merge_material_reject_reason,
    same_star_count,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwAction,
    CwActionFurnaceUseParam,
    CwActionLuckyTokenUseParam,
    CwActionObsParam,
    CwActionOpenShopParam,
    CwActionPerfectProjectorUseParam,
    CwActionPrecisionWrenchUseParam,
    CwActionPrivilegeCardUseParam,
    CwActionSellBenchParam,
    CwActionStaffProjectorUseParam,
    CwActionWearEquipParam,
    CwActionWrenchUseParam,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
    contracts,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
    sell as crit_sell,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)

# 卖出排除仲裁与动作发出登记的本体都在 sell_gate;本模块只保留兼容再出口(shim,签名不变)。
from sr_od.application.currency_war.strategies.impl.mandate_v1.sell_gate import (
    consume_on_sell,
    dead_pair_exit_release,
    empty_board_sell_blocked,
    register_launch,
    sell_exclusions,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.sell_gate import (
    sell_hold_exclusions as sell_hold_exclusions,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.sell_gate import (
    stall_protect_active as _sell_gate_stall_protect_active,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn import predicates
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.interest import (
    saturation_line,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 装备/工具原子类集(M7 发出序回排适用范围;原子通路,R8 按消耗品各立类)
_EQUIP_ATOM_TYPES: tuple[type, ...] = (
    CwActionWearEquipParam, CwActionFurnaceUseParam, CwActionPrivilegeCardUseParam, CwActionWrenchUseParam, CwActionPrecisionWrenchUseParam,
    CwActionStaffProjectorUseParam, CwActionPerfectProjectorUseParam, CwActionLuckyTokenUseParam,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        GameState,
        Unit,
    )
    from sr_od.application.currency_war.kernel.cw_registry import (
        DecisionV2Registry,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )


# ===== M2 停摆续段缓存:非变异动作白名单(备战域)=====
# 帧间动作全在本集且同段序号 ⇒ 跳过重复推导;白名单外动作一律视为变异,缓存失效全量重推导。
# 加新动作前须验证其执行不动 bench/deployed/k/敌缀/意图集:唯一成员 CwActionLevelUpParam 只动 xp/level/gold。
M2_STALL_NONVARIANT_PREP_ACTIONS: frozenset[str] = frozenset({'CwActionLevelUpParam'})


@dataclass
class Emitted:
    """发出项(动作 + 标记面;mandate=pass 归属,R14-4)。"""

    action: CwAction
    mandate: bool = True
    reason: str = ''
    funding_support: bool = False


@dataclass
class MandateFrame:
    """骨架 pass 输入帧:每帧从黑板全量现读重建,不用跨帧快照。
    bench = 占席条目紧缩序(BenchSlot,kind != 'empty',物理槽序;占位件身份经 cw_exec_state.bench_slot_unit 解包读口取)。
    deployed = 行域单位紧缩序(Unit,前排在前;char_id/star/equips 直读)。
    deploy_cap 真值源 = max_units_of 派生链(level+宝钻,封顶 = 4+back_max 动态真值,与 shop 侧同链);缺读 = None。
    team_size_used = 上阵规模占用数(单位数 + 主角光环持有者额外占用;sim 无光环恒 = len(deployed))。
    """

    gold: int
    level: int
    bench: list[BenchSlot]
    deployed: list[Unit]
    deploy_cap: int | None
    node_type: str | None
    stop_flag: bool
    k_members: tuple[str, ...]
    # 上阵规模占用数(单位数 + 主角光环持有者的额外占用,状态容器现读)。
    # 空位 = 上限 − 本值,不能按单位数算:占用超过上限的超限态按单位数会误判成板满合法。
    # 必填无缺省:缺省 0 会把空位虚算成整个上限。
    team_size_used: int
    round_num: int = 1      # 位面内轮次(M5 开局板适用范围=开局帧;状态容器 node 读口)
    # 装备 owned 件名池快照(entry.emit 从状态容器现读,含工具件)。
    # None = 识别域未就绪或未供给,M7 穿戴判定按空保守关;[] = 真读到空。
    owned_equips: list[str] | None = None
    # True = 备战席满告警在场(有未安置溢出角色,出战点击会被游戏忽略);entry.emit 从状态容器直传。
    # 缺省 False 走常规决策。
    overflow_warning: bool = False

    @property
    def bench_free(self) -> int:
        return max(0, BENCH_CAPACITY - len(self.bench))

    @property
    def deploy_vacancy(self) -> int:
        """板面空位;cap 缺读按 0 保守侧(不虚构空位),占用按 team_size_used(含光环持有者额外占用);超限态下恒 0,不向部署面放行。"""
        if self.deploy_cap is None:
            return 0
        return max(0, self.deploy_cap - self.team_size_used)

    @property
    def team_size_over_cap(self) -> bool:
        """团队规模超限(占用之和 > 上限;cap 缺读 = 不判超限)。消费面 =
        策略侧解限动作的输入位(撤谁 / 卖谁 / 是否升上限归策略面,现役
        无解限动作;出战前流程侧另有规模超限守卫不发点击)。"""
        return self.deploy_cap is not None and self.team_size_used > self.deploy_cap

    @property
    def bench_names(self) -> list[str]:
        from sr_od.application.currency_war.kernel.cw_exec_state import (
            bench_slot_unit,
        )
        return [(u.char_id if (u := bench_slot_unit(b)) is not None else '')
                or '' for b in self.bench]

    @property
    def deployed_names(self) -> list[str]:
        return [d.char_id or '' for d in self.deployed]


# ===== 四硬约束检查点(唯一合法拦截集)=====

def check_affordable(gold: int, cost: int, *, batch_cost: int | None = None,
                     ) -> tuple[bool, str]:
    """①可负担:资源余额 ≥ 动作成本(金域 g≥c;整批成本按 M3 批量合计)。"""
    need = batch_cost if batch_cost is not None else cost
    if gold < need:
        return False, f'gold {gold} < cost {need}'
    return True, ''


def check_seats(bench_free: int, deploy_vacancy: int, needs_bench: bool,
                needs_board: bool, name: str, deployed_names: list[str],
                ) -> tuple[bool, str]:
    """②席位:board/bench 槽位、等级 cap、同名同星≤1(穷举对象:M1/M2/M3/M5/M6)。"""
    if needs_bench and bench_free <= 0:
        return False, 'bench_full'
    if needs_board and deploy_vacancy <= 0:
        return False, 'board_full'
    if name and name in deployed_names:
        return False, 'same_name_on_board'   # 同名上阵禁(游戏拒收;D-dup 面)
    return True, ''


def check_s_reserve(gold: int, cost: int, s_reserve: int,
                    ) -> tuple[bool, str]:
    """③S 预留:待执行整买目标的预留金不被非 S 组成动作吃掉(覆盖 EV 买入面+M6;M2 义务不受限)。"""
    if gold - cost < s_reserve:
        return False, 's_reserve'
    return True, ''


def check_irreversible(name: str, k_members: tuple[str, ...]) -> tuple[bool, str]:
    """④不可逆护栏:M4 候选过滤——卖出线内/骨架/插件件不在骨架动作集
    (留在 EV 层 fail-closed)。线内件(∈K)禁卖。"""
    if name and name in k_members:
        return False, 'line_member'
    return True, ''


# ===== M4 判据(燃料件支配卖出;零参数,mandate 邻位)=====

def _phase_key(state: GameState) -> tuple:
    """(plane, round_num) 相位键,从 GameState 现读。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        plane_of,
        round_num_of,
    )
    return (plane_of(state), round_num_of(state))


def _deployed_units_of(state: GameState) -> list:
    """上场单位域读(行域紧缩序)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        deployed_rows_of,
    )
    front, back = deployed_rows_of(state)
    return [d for d in (*front, *back) if d is not None]


def _slot_cid(b) -> str:
    """占席条目 → 身份名(单位 = 内嵌 Unit.char_id;占位件 = '')。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    u = bench_slot_unit(b)
    return (getattr(u, 'char_id', '') or '') if u is not None else ''


def _slot_unit(b):
    """占席条目 → 内嵌 Unit;占位件/None 洞返回 None。跨模块消费经本名(shop.py 合成对计数等身份+星级双读位共用)。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    return bench_slot_unit(b)


def _slot_star(b) -> int:
    """占席条目 → 星级(占位件缺省 1,资格门先拒,值不被消费)。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    u = bench_slot_unit(b)
    return int(getattr(u, 'star', 1) or 1) if u is not None else 1


def _bench_container_idx(state: GameState, victim: BenchSlot) -> int | None:
    """bench 域:占席条目 → 状态容器下标。对位 = 同帧同对象身份相等,测试/合成链可能等值重建,按值相等兜底;失配返回 None(陈旧帧禁猜位)。"""
    view = state.bench.value
    if view is None or victim is None:
        return None
    for i, s in enumerate(view.slots):
        if s is victim or s == victim:
            return i
    return None


def _bench_container_idx_by_compact(state: GameState, pos: int) -> int | None:
    """紧缩位键 → bench 状态容器下标:状态容器下标 = 第 pos+1 个占用槽的下标;越界/视图漂移返回 None(陈旧帧禁猜位)。
    [索引定义] pos = 紧缩占席序 0 基下标(消费方 = criteria/sell 三通道的候选位键);占用判定 = slot_occupies(kind 口)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        slot_occupies,
    )
    if pos < 0:
        return None
    view = state.bench.value
    if view is None:
        return None
    k = 0
    for i, s in enumerate(view.slots):
        if s is None or not slot_occupies(s.kind):
            continue
        if k == pos:
            return i
        k += 1
    return None


def _deployed_container_idx(state: GameState,
                            victim: Unit) -> tuple[str, int] | None:
    """deployed 域:单位 → 状态容器槽位 (row, slot);row ∈ {'front', 'back'},slot = 排内 1 基画面槽号。
    槽号范围:front 1-4 / back 1-N,N 随 back_capacity_of 动态 6-9。
    条目对位 = 同帧同对象身份相等(测试/合成链等值重建兜底);失配返回 None(fail-closed 跳过)。"""
    view = state.deployed.value
    if view is None or victim is None:
        return None
    for i, u in enumerate(view.front_slots or []):
        if u is victim or (u is not None and u == victim):
            return ('front', i + 1)
    for j, u in enumerate(view.back_slots or []):
        if u is victim or (u is not None and u == victim):
            return ('back', j + 1)
    return None


def fuel_sell_candidates(bench: list[BenchSlot],
                         k_members: tuple[str, ...],
                         state: GameState,
                         *,
                         exclude_names: frozenset[str] | set[str] = frozenset(),
                         defer_names: frozenset[str] | set[str] = frozenset(),
                         merge_guard_release: frozenset[str] | set[str] = frozenset(),
                         counters: dict | None = None,
                         dedup_names: set[str] | None = None,
                         ) -> list[BenchSlot]:
    """备战席可腾位候选集;输入 = BenchSlot 紧缩序(占位件恒拒、空板帧返空);exclude_names 由 sell_gate.sell_exclusions 装配,禁自建第二份。
    候选 1★ 与场上另有同名同星副本 = 合成素材,拒因键 merge_material_guard,防唯一升级路径被卖断;counters 同键计数(同帧同名只计 1,去重 dedup_names)。
    merge_guard_release 集内名跳过拒入不计数;defer_names 集内名降为候选末位,仅剩被保件时照常卖出(销账调 stall_buys_consume);候选按 slot 升序。
    """
    _deployed = _deployed_units_of(state)
    if empty_board_sell_blocked(_deployed, counters=counters):
        return []
    out = []
    for b in bench:
        if predicates.item_slot_unsellable(b):
            continue
        name = _slot_cid(b)
        star = _slot_star(b)
        if name in exclude_names:
            continue
        if merge_material_reject_reason(name, star, bench, _deployed) \
                and name not in merge_guard_release:
            if counters is not None:
                count_merge_material_blocked(counters, name, dedup_names)
            continue
        out.append(b)
    # T3 末位牺牲序:被保件稳定移尾(非绝对禁卖——唯一燃料帧照常放行)
    out.sort(key=lambda b: _slot_cid(b) in defer_names)
    return out


# ===== T3 同轮保留集(本轮垫保名集的卖侧读端;防买后同轮即卖的净零自旋)=====


def stall_buys_register(session, name: str, round_num: int) -> None:
    """买入登记兼容 shim,本体 = sell_gate.register_launch。"""
    register_launch(session, name, cause='stall_protect',
                    round_num=round_num)


def stall_protect_active(session, current_round: int | None, *,
                         counters: dict | None = None) -> frozenset[str]:
    """垫保视图兼容 shim,本体 = sell_gate.stall_protect_active;轮界过期与 close_on_round/t3_protect_expired_round 分键不变。"""
    return _sell_gate_stall_protect_active(session, current_round,
                                           counters=counters)


def stall_buys_consume(session, name: str) -> None:
    """卖出即销兼容 shim,本体 = sell_gate.consume_on_sell;容旧 set 载体(兼容未升级会话)。"""
    consume_on_sell(session, name)


# ===== 轮内卖出登记(泄金阶梯档 2 候选集新鲜度排除)=====
# 防同轮「卖X→买回X→再卖X」净零自旋;载体键式 {'phase': (plane, round_num), 'names': set[str]},位面/轮次推进自动过期。
# 只登记凑息/M4 腾席/wanted 分支2/entry 晶矿路径的卖出;funding 兜底与 line_switch 卖出豁免(换线/筹资语境的买回属线账语义)。

ROUND_SOLD_ATTR: str = 'cw4_round_sold_names'


def record_round_sold(session, state: GameState, name: str) -> None:
    """轮内卖出登记(卖出动作发出点逐名调用);state 仅取 (plane, round_num) 键维(经 _phase_key 读),缺维按 None 键。
    name 空串跳过;漏记 = 买回环切不断、防抖失效静默。
    """
    if not name:
        return
    reg = getattr(session, ROUND_SOLD_ATTR, None)
    phase = _phase_key(state)
    if not isinstance(reg, dict) or reg.get('phase') != phase:
        reg = {'phase': phase, 'names': set()}
        setattr(session, ROUND_SOLD_ATTR, reg)
    reg['names'].add(name)


def round_sold_names(session, state: GameState) -> frozenset[str]:
    """读当前位面轮内有效卖出名集(跨轮 = 空集自动失效);读端不销账。"""
    reg = getattr(session, ROUND_SOLD_ATTR, None)
    if not isinstance(reg, dict):
        return frozenset()
    phase = _phase_key(state)
    if reg.get('phase') != phase:
        return frozenset()
    names = reg.get('names')
    return frozenset(names) if isinstance(names, set) else frozenset()


def sold_this_round(session, state: GameState, name: str) -> bool:
    """本轮已卖名判定(薄封装 round_sold_names);全买入分支候选过滤统一经本 helper,禁手搓第二读法。"""
    return bool(name) and name in round_sold_names(session, state)


# ===== 买入死库存防线(G-S1 买侧对偶)=====

def dead_stock_pair_buy_reject_reason(name: str, star: int,
                                      bench: list[BenchSlot | None],
                                      deployed: list[Unit] | None = None,
                                      k_members: tuple[str, ...] = (),
                                      ) -> str:
    """非定向 1★ 买入资格子谓词:买入将制造同名 1★ 第二张死库存对时拒,返回拒因键 dead_stock_pair,'' = 可买。
    判据:拒 ⟺ star=1 ∧ name∉K ∧ C==1,C = bench∪deployed 同名同 1★ 计数;C=2 买即满三合成放行;bench 可含 None 槽。
    K 成员恒放行(线内同名对 = 合法合成素材);买侧断新生对 = 防死库存对锁席(G-S1 对非线内名拒卖成对)。
    """
    if (star or 1) != 1:
        return ''
    if not name or name in k_members:
        return ''
    if same_star_count(name, 1, bench, deployed) == 1:
        return 'dead_stock_pair'
    return ''


# ===== executor 本体 =====

def run_mandate(frame: MandateFrame,
                session: StrategySession,
                state: GameState,
                registry: DecisionV2Registry | None = None,
                ) -> list[Emitted]:
    """骨架 pass:返回发出动作列表,执行序 = 列表序。registry 注入注册表(M3 读 level_max);None 回读 DEFAULT_REGISTRY(直调/测试面兼容)。
    计数键挂 cw4_counters,键清单见各键写点注释;bench_full_buy_abandon 与 m2_retry_exhausted 分键(前者量事件帧,后者量重试环耗竭)。
    """
    counters = getattr(state_of(session), 'cw4_counters', None)
    if not isinstance(counters, dict):
        counters = {}
        state_of(session).cw4_counters = counters

    _reg = registry
    if _reg is None:
        from sr_od.application.currency_war.kernel.cw_registry import (
            DEFAULT_REGISTRY,
        )
        _reg = DEFAULT_REGISTRY

    # 续段 token 读清协议:读取后立即清除,token 供下方 M2 停摆块命中判定;未命中(槽空/型外/序号不等)默认全量重推导。
    _st = state_of(session)
    _frame_token = _st.cw4_frame_action_record
    _st.cw4_frame_action_record = None

    def _count(key: str) -> None:
        counters[key] = counters.get(key, 0) + 1

    def _emit_open_shop(tag: str) -> None:
        """开店意图动作发出点;防活锁由会话标记 shop_handled 承接,本位恒发出。"""
        out.append(Emitted(CwActionOpenShopParam(), True, tag))

    out: list[Emitted] = []
    k = frame.k_members

    # T3 同轮保留集卖侧读端,单点计算:溢出告警门先消费 defer_names,凑息块复用本变量。
    # 禁同帧双算——会致轮界过期名重复销账计数。
    _t3_protect = stall_protect_active(session, frame.round_num,
                                       counters=counters)

    # ---- 溢出告警门 ----
    # 告警在场 = 存在未安置溢出角色,出战点击被游戏忽略:本帧强收窄为单动作卖备战件腾位(腾位后溢出卡自动入自由槽,下帧恢复常规决策)。
    # 候选空集 = 空批返回主循环(禁乱卖被守卫件),由环级无进展守卫兜底。
    if frame.overflow_warning:
        _ov_excl = sell_exclusions(session, k, channel='m4_fuel',
                                   cap_hold=locked_buy_cap_hold(state),
                                   current_round=frame.round_num)
        # 释放集同参同源(N3;与腾席分支同一装配单点)。
        _ov_release = dead_pair_exit_release(
            session, k, frame.bench, frame.deployed, frame.round_num,
            cap_hold=locked_buy_cap_hold(state), counters=counters)
        _ov_cands = fuel_sell_candidates(frame.bench, k, state=state,
                                         exclude_names=_ov_excl,
                                         defer_names=_t3_protect,
                                         merge_guard_release=_ov_release,
                                         counters=counters)
        if _ov_cands:
            # 轮内卖出登记(档 2 新鲜度排除写端,与 M4/凑息分支同口径)。
            _ov_c0 = _slot_cid(_ov_cands[0])
            record_round_sold(session, state, _ov_c0)
            if _ov_c0 in _ov_release:
                _count('dead_pair_exit_sold_m4_fuel')
            _vidx = _bench_container_idx(state, _ov_cands[0])
            if _vidx is None:
                _count('overflow_clear_sell_stale_idx')
                return []
            _count('overflow_clear_sell')
            return [Emitted(CwActionSellBenchParam(slot=_vidx + 1,
                                      reason='m4_fuel_sell'), True,
                            'm4_fuel_sell')]
        _count('overflow_no_fuel')
        return []

    # M5 开局板
    deploy_intent_emitted = False
    if frame.round_num <= 1 and not frame.deployed and frame.bench:
        deploy_intent_emitted = _emit_unified_deploy(
            out, session, 'm5_opening_board')

    # ---- ②(a) 凑息卖 prep 接入调用(触发 = gold < g*,买断制局 g*=0 自然全关)----
    # 判据本体 = criteria/sell.sell_for_interest;state 必传(血线地板判据输入),漏传会被首闸 fail-closed 挡回 blood_floor,凑息整支哑火。
    # 接入位必须在首个开店发出之前——开店是帧稳定截断点,其后发出的卖出会被截断;垫保件在凑息是绝对跳过,与窗口段排除不同。
    _cap_resolved = _cap_of(session)
    # 帧级去重集:凑息资格评估与 M4 腾席环共享,同一素材本帧只计一次拦截。
    _mm_dedup: set[str] = set()
    _dp_release: frozenset[str] = frozenset()
    if frame.gold < saturation_line(_cap_resolved):
        if contracts.ensure_contract(
                ('sell', 'sell_for_interest'),
                contracts.ContractCtx(gold=frame.gold), counters):
            _dp_release = dead_pair_exit_release(
                session, k, frame.bench, frame.deployed, frame.round_num,
                cap_hold=locked_buy_cap_hold(state), counters=counters)
            _t1_slots, _t1_key = crit_sell.sell_for_interest(
                frame.gold, list(frame.bench), _cap_resolved, k,
                state=state,
                exclude_names=sell_exclusions(session, k,
                                              channel='interest',
                                              cap_hold=locked_buy_cap_hold(
                                                  state),
                                              current_round=frame.round_num),
                defer_names=_t3_protect,
                merge_guard_release=_dp_release,
                counters=counters,
                dedup_names=_mm_dedup)
        else:
            # 契约核验失败 = 弃权零发出(计数分键);契约键必须复用 ('sell','sell_for_interest'),禁新键。
            _t1_slots, _t1_key = [], 'contract_abstain'
            _count('t1_interest_prep_contract_abstain')
        if not _t1_key and _t1_slots:
            _t1_name_of = {i: _slot_cid(b)
                           for i, b in enumerate(frame.bench)}
            for _s in _t1_slots:
                # 紧缩位换算状态容器下标;失配 = 陈旧/carry 帧,跳过该候选(fail-closed)。
                _vidx = _bench_container_idx_by_compact(state, _s)
                if _vidx is None:
                    continue
                # Emitted.reason = route_tag,随动作带到执行侧:interest_prep 只作 S1 清键路由,是内部路由键,非归因遥测。
                # 轮内卖出登记(档 2 写端):防凑息卖出抬高金位后同轮被压牌库买回。
                record_round_sold(session, state, _t1_name_of.get(_s, ''))
                if _t1_name_of.get(_s, '') in _dp_release:
                    _count('dead_pair_exit_sold_interest')
                out.append(Emitted(CwActionSellBenchParam(slot=_vidx + 1,
                                             reason='interest_prep'), True,
                                   'interest_prep'))
            _count('t1_interest_prep_emit')

    # M2 线成员买入(+M2→M4 重试环 R8-8)
    missing = [m for m in k
               if m not in set(frame.bench_names) | set(frame.deployed_names)]
    if missing and not frame.stop_flag:
        ok, _why = check_seats(frame.bench_free, frame.deploy_vacancy,
                               needs_bench=True, needs_board=False,
                               name='', deployed_names=frame.deployed_names)
        if not ok:
            # 现场腾席:M4 fuel_sell(腾位服务于线内件(序 1/2)买入);拦截计数用帧级去重集,while 重试环对同一滞留素材只计 1。
            # 续段缓存:上帧动作在备战域白名单 ∧ token/标志序号均等于当前段序号 ∧ 标志结论=腾席无候选 ⇒ 输入未变、重放必再失败,跳过环。
            # 命中帧改计 m2_stall_cache_hit / m2_stall_repeat_frame。
            _seg = _st.cw4_segment_serial
            _latch = _st.cw4_m2_stall_latch
            if (_frame_token is not None
                    and _frame_token[0] in M2_STALL_NONVARIANT_PREP_ACTIONS
                    and _frame_token[1] == _seg
                    and _latch is not None and _latch[0]
                    and _latch[1] == _seg):
                _count('m2_stall_cache_hit')
                _count('m2_stall_repeat_frame')
            else:
                _m4_excl = sell_exclusions(session, k, channel='m4_fuel',
                                           cap_hold=locked_buy_cap_hold(
                                               state),
                                           current_round=frame.round_num)
                _m4_release = dead_pair_exit_release(
                    session, k, frame.bench, frame.deployed, frame.round_num,
                    cap_hold=locked_buy_cap_hold(state), counters=counters)
                retries = 0
                freed = False
                no_fuel = False    # 标志写条件承载:环以「候选空集」退出(
                                   # 不可逆拒/正常腾出 ≠ 本结论,不写标志)
                bench = list(frame.bench)
                while retries < BENCH_CAPACITY:
                    cands = fuel_sell_candidates(bench, k, state=state,
                                                 exclude_names=_m4_excl,
                                                 counters=counters,
                                                 defer_names=_t3_protect,
                                                 dedup_names=_mm_dedup,
                                                 merge_guard_release=_m4_release)
                    if not cands:
                        no_fuel = True
                        break       # 0 发出 ⇒ 立即放弃(状态未变,重放必再失败)
                    victim = cands[0]
                    _vname = _slot_cid(victim)
                    ok4, _ = check_irreversible(_vname, k)
                    if not ok4:
                        # 硬约束④护栏(防御位):线内件禁卖,命中则跳过该件继续找可腾件。
                        bench = [b for b in bench if b is not victim]
                        continue
                    # T3 末位牺牲序命中:被保件是唯一燃料时放行卖出(转化),并销账(stall_buys_consume)。
                    # reason='m4_fuel_sell' 是内部路由键(白名单内,落地清 S1 开店标志),非归因遥测;CwActionSellBenchParam.reason 只是卖出通道记录字段,记录非指令。
                    if _vname in _t3_protect:
                        stall_buys_consume(session, _vname)
                    # 轮内卖出登记(档 2 写端):防腾席卖出后同轮被压牌库买回(净零席面自旋)。
                    record_round_sold(session, state, _vname)
                    if _vname in _m4_release:
                        _count('dead_pair_exit_sold_m4_fuel')
                    _vidx = _bench_container_idx(state, victim)
                    if _vidx is None:
                        # 状态容器下标失配 = 陈旧/carry 帧,fail-closed 终止环(重放必再失败)。
                        no_fuel = True
                        break
                    out.append(Emitted(CwActionSellBenchParam(slot=_vidx + 1,
                                                 reason='m4_fuel_sell'), True,
                                       'm4_fuel_sell'))
                    bench = [b for b in bench if b is not victim]
                    freed = True
                    retries += 1
                    # 腾席后席位复检(静态:卖 1 件 ⇒ bench_free+1)
                    if BENCH_CAPACITY - len(bench) > 0:
                        break
                if not freed or BENCH_CAPACITY - len(bench) <= 0:
                    _count('m2_retry_exhausted')
                    _count('bench_full_buy_abandon')   # 环终止仍满 ⇒ 事件帧
                    if no_fuel:
                        _count('m2_stall_cache_rederive')
                        _st.cw4_m2_stall_latch = (True, _seg)
                else:
                    _emit_open_shop('m2_buy')
        else:
            ok1, _ = check_affordable(frame.gold, cheapest_member_cost(frame))
            if ok1:
                _emit_open_shop('m2_buy')
            # 金不足侧:funding_support 变现通道在 EV pass(criteria/sell)

    # M1 同帧部署:买入完成后立即评估上阵;板满帧由差分执行器交换交互承载。
    if not deploy_intent_emitted and frame.deploy_vacancy > 0:
        _emit_unified_deploy(out, session, 'm1_deploy')

    # 升级整批(M3)与升级后补部署(M1′)不在本执行器:动作发出点收拢在 entry.py 备战第 4 步升级检查。
    # 升级帧到不了部署步(第 4 步命中即返回),升级后的空槽由下帧 M1 补位收敛。

    # M6 富余转压牌库:存在性 = 金 > g*;档匹配 fail-closed ⇒ 不买(计富余滞留遥测);席位失败单帧单评,不入重试环。
    # 不看 stop_flag:线未齐的转化期帧压牌库买合法,停手线由候选集判据本体(stockpile_buy 档匹配 + s_reserve 下界 + 线内副本排除)承载。
    # 本位只发开店意图,转店后窗口语义由 shop 侧重过。
    if frame.gold > saturation_line(_cap_of(session)):
        ok, _ = check_seats(frame.bench_free, frame.deploy_vacancy,
                            needs_bench=True, needs_board=False,
                            name='', deployed_names=frame.deployed_names)
        if not ok:
            _count('m6_bench_full')
        else:
            from sr_od.application.currency_war.strategies.impl.mandate_v1.audit import (
                provisional,
            )
            if provisional.is_none('T_SEARCH_A'):
                _count('m6_overflow_strand')
            else:
                _emit_open_shop('m6_stock')

    # M7 装备转移:关键装备穿上场单位;计划本体 = kernel/cw_equip_wear_plan,动作 = CwActionWearEquipParam 原子逐件发。
    # 放行判定①可穿存在性(m7_wearable_exists):owned 快照里有注册表已登记且非工具类的件,快照源 = 决策帧 owned_equips。
    if frame.owned_equips \
            and m7_wearable_exists(frame.owned_equips):
        from sr_od.application.currency_war.kernel.cw_equip_wear_plan import (
            _build_equip_wear_plan,
            wear_param_steps_of,
        )
        _build = _build_equip_wear_plan(session, registry)
        if _build.fail_reason:
            # 计划构造资源前置缺失 = 本帧零发出、标志不置,下帧重派。
            _count('equip_plan_resource_missing')
        elif _st.cw4_equip_xy_pending:
            # 上帧发过穿装/工具原子 → 本帧先环内重观察(刷新 owned_equip_xy)再续穿,读后清。
            # 本帧丢弃计划、不发穿装:记账后到重观察前的伴随域坐标条目是陈旧的,禁消费。
            _st.cw4_equip_xy_pending = False
            out.append(Emitted(CwActionObsParam(scope='in_place'),
                               True, 'm7_equip_reobserve'))
        else:
            params, _xy_pending = wear_param_steps_of(_build, state)
            for _p in params:
                out.append(Emitted(_p, True, 'm7_equip_transfer'))
            if params:
                _st.cw4_equip_xy_pending = True
            if not _build.steps:
                # 空计划具名 NOOP(合法稳态)。
                _count('equip_plan_empty_noop')
            if _xy_pending:
                # 计数口径:值 = 本帧被跳过的计划步数(按量累加,非布尔发生过)。
                counters['m7_equip_xy_pending'] = (
                    counters.get('m7_equip_xy_pending', 0) + _xy_pending)
            if _build.steps and not params:
                # 坐标全缺席:本帧零穿装动作,经帧稳定截断 → Obs 重观察后重派(自愈)。
                _count('equip_plan_xy_all_pending')

    # M7.5 工具消费动作不在此发出:发出点在 entry.emit(②证明 pass 与③升档器求值位之间)。
    # 判据 = kernel/cw_equip_env.evaluate_tool_actions。

    # M7 发出序回排:装备/工具原子是截断类动作,若排在同帧其他截断点/终点(如开店)之后会被截断器静默丢弃。
    # 修法 = 把原子插到其他截断点/终点之前,保证执行序先穿后开店。
    # 截断分类 = entry.classify_frame_stability(函数内延迟 import,防模块环)。
    if any(isinstance(e.action, _EQUIP_ATOM_TYPES) for e in out):
        from sr_od.application.currency_war.strategies.impl.mandate_v1.entry import (
            classify_frame_stability,
        )
        equips = [e for e in out if isinstance(e.action, _EQUIP_ATOM_TYPES)]
        rest = [e for e in out if not isinstance(e.action, _EQUIP_ATOM_TYPES)]
        cut = next((i for i, e in enumerate(rest)
                    if classify_frame_stability(e.action)
                    in ('truncation', 'terminal')), len(rest))
        # 组内序:穿戴先行、工具随后(炉烧死库存与穿戴互不依赖,但
        # 先穿后烧与 M7.5 原组内序等价)
        equips.sort(key=lambda e: 0 if isinstance(e.action, CwActionWearEquipParam) else 1)
        out = rest[:cut] + equips + rest[cut:]

    return out


# ===== 部署选人纯函数接口 =====


@dataclass(frozen=True)
class PrepContext:
    """部署定型上下文装配(select_deployment 的只读输入面):消费面 = 状态容器现读(session_ref/gs_ref 两引用)。
    生产装配 = assemble_prep_context;虚拟重算 = select_deployment 的 virtual_bench/virtual_field 传参。
    """

    session_ref: object | None = None
    """搜索面板装配引用(统一部署搜索:select_deployment 面板装配的
    session 入参;虚拟重算 = 面板替换承载,本字段仅供生产路径)。"""
    gs_ref: object | None = None
    """搜索面板装配引用(同上;gs = 决策状态容器)。"""


def assemble_prep_context(session: StrategySession, gs: GameState,
                          frame: MandateFrame) -> PrepContext:
    """PrepContext 生产装配(session/gs 两引用;状态容器读口过滤归搜索
    段 0,本装配零散读)。"""
    return PrepContext(session_ref=session, gs_ref=gs)


def select_deployment(frame: MandateFrame,
                      prep: PrepContext,
                      *,
                      virtual_bench: list | None = None,
                      virtual_field: list | None = None,
                      margin_out: dict | None = None,
                      ) -> dict[str, tuple[str, int]]:
    """部署定型(统一部署搜索内核):target_board = 角色名 → (排, 选定星)。评分纯函数禁 IO;rng 局面哈希播种,同一状态 → 同一 target(跨帧稳定)。
    margin_out = 可选出参,收集挑边差距遥测,不传即零写入;virtual_bench/virtual_field = 升星连锁模拟产物(SimAcquisition),供虚拟重算。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        deploy_search,
    )
    if virtual_bench is not None or virtual_field is not None:
        panel = deploy_search.panel_from_virtual(
            prep.session_ref, prep.gs_ref,
            virtual_bench, virtual_field or [])
    else:
        panel = deploy_search.build_deploy_panel(
            prep.session_ref, prep.gs_ref, frame)
    return deploy_search.search_deploy_target(panel, margin_out=margin_out)


# ===== 局面快照与虚拟置牌(局面快照纯计算,禁状态容器深拷贝)=====


@dataclass(frozen=True)
class SimAcquisition:
    """虚拟置牌 + 升星连锁模拟的产物(simulate_acquired_units)。
    [索引定义] bench 每项 = (原紧缩占席序下标, 虚拟 BenchSlot):下标 = 调用方传入 bench 的 0 基下标,生成期快照;合成素材项消失、存活项与合成载体保持原下标。
    置入新牌 origin = len(bench) 哨兵(不映射状态容器);field = 虚拟场上单位(传入 deployed 紧缩行序,升星载体原位 replace)。
    """

    bench: list[tuple[int, BenchSlot]]
    field: list[Unit]


def snapshot_frame(gs: GameState) -> MandateFrame:
    """局面只读快照(状态容器一次只读取 → MandateFrame);消费面 = 获取角色流程与卖出触发的部署重排。
    与 entry.emit 装配两处刻意差:K 空窗回退不展开(回退命中会写 prep_k_fallback_* 计数);owned_equips 不读(None 缺省,部署定型零消费)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_entries_of,
        deployed_rows_of,
        gold_of,
        level_of,
        max_units_of,
        node_kind_of,
        round_num_of,
        team_size_used_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.sell_candidates import (
        sell_line_membership,
    )
    front, back = deployed_rows_of(gs)
    return MandateFrame(
        gold=gold_of(gs),
        level=level_of(gs),
        bench=list(bench_entries_of(gs)),
        deployed=[d for d in (*front, *back) if d is not None],
        deploy_cap=max_units_of(gs),
        team_size_used=team_size_used_of(gs),
        node_type=node_kind_of(gs),
        stop_flag=False,
        # k_members = 统一线内名单(候选 ∪ 配方 ∪ 锁定线并集,经 sell_line_membership 现读)。
        # 禁手搓第二份名单,一律复用该成员判定函数。
        k_members=tuple(sorted(sell_line_membership(gs))),
        round_num=int(round_num_of(gs) or 1),
        overflow_warning=bool(gs.overflow_warning.value))


def simulate_acquired_units(bench: list[BenchSlot],
                            deployed: list[Unit],
                            name: str, star: int) -> SimAcquisition:
    """虚拟置牌 + 升星连锁模拟(纯函数零副作用):同名同星计数 = 场上+备战混合,达 3 合成向高一级推进,连锁到不再触发;合成组含场上件则场上副本承载升星。
    装备继承/效果/羁绊重算不模拟——虚拟产物零 equips,仅承载「谁在场、几星」;新牌恒追加于备战位尾部(席满 = 溢出置入,由升星净释放或末位让路消解)。
    合成释放量由调用方以 len(产物 bench) < len(传入 bench) 判读。
    """
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        Unit,
    )
    # 工作副本 = (原下标, 裸 Unit);场上侧 = (排位下标, 裸 Unit)。
    v_bench: list[tuple[int, Unit]] = []
    for i, b in enumerate(bench):
        u = bench_slot_unit(b)
        if u is not None and u.char_id:
            v_bench.append((i, Unit(char_id=str(u.char_id),
                                    star=int(u.star or 1))))
    v_field: list[tuple[int, Unit]] = [
        (i, Unit(char_id=str(d.char_id), star=int(d.star or 1)))
        for i, d in enumerate(deployed)
        if d is not None and d.char_id]
    if name:
        v_bench.append((len(bench), Unit(char_id=name,
                                         star=int(star or 1))))
    # 不动点连锁:分组键 = 同名同星,合成后重扫直到不再触发。
    # 分组/摘除按当前列表位次(origin 只是出处记录,不参与位次)——列表收缩后按位次降序摘除才对得上下标。
    while True:
        groups: dict[tuple[str, int], list[tuple[int, int]]] = {}
        for dom, pool in ((0, v_field), (1, v_bench)):
            for pos, (_origin, u) in enumerate(pool):
                groups.setdefault((str(u.char_id), int(u.star or 1)),
                                  []).append((dom, pos))
        merged = False
        for (cname, cstar), locs in groups.items():
            if cstar >= 3 or len(locs) < 3:
                continue
            take = locs[:3]
            carrier_dom, carrier_pos = take[0]
            for dom, pos in sorted(take[1:], reverse=True):
                (v_field if dom == 0 else v_bench).pop(pos)
            pool = v_field if carrier_dom == 0 else v_bench
            pool[carrier_pos] = (pool[carrier_pos][0],
                                 Unit(char_id=cname, star=cstar + 1))
            merged = True
            break   # 结构已变,重扫
        if not merged:
            break
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
    )
    return SimAcquisition(
        bench=[(i, BenchSlot(kind='unit', unit=u)) for i, u in v_bench],
        field=[u for _i, u in v_field])


def m7_wearable_exists(owned: list[str]) -> bool:
    """M7 装备穿戴放行判定①:owned 存在穿戴类件(注册表已登记 ∧ 非工具类);持有面含工具件,「owned 非空」≠ 存在可穿件。
    未登记名按不可穿保守侧处理(与执行侧 wearable 过滤同口径);工具类名单一源 = currency_war_def.EQUIP_TOOL_CATEGORY。
    """
    from sr_od.services.currency_war.currency_war_def import EQUIP_TOOL_CATEGORY
    return any(
        (eq := _CW.equipments.get(n)) is not None
        and eq.category != EQUIP_TOOL_CATEGORY
        for n in owned)


def _cap_of(session: StrategySession) -> int:
    """cap_resolved 现读,本体 = kernel.cw_economy.cap_resolved_of_session;商店线/升级资金线/富余线多消费位共用同一 resolved 链。"""
    from sr_od.application.currency_war.kernel.cw_economy import (
        cap_resolved_of_session,
    )
    return cap_resolved_of_session(session)


def _s_reserve(frame: MandateFrame, session: StrategySession) -> int:
    """S 预留下界 = s_line 组装值:S = B(整买目标批成本) + 息饱和线分量 saturation_line(cap_resolved) + Σ_w 窗口预留卡价 + E[刷费]×2。
    B 构造性 0:prep 帧 xp 未观测(frame 无 xp 快照,xp_progress 是 heavy 读字段未载)⇒ 整买目标未立;窗口预留槽未标定 ⇒ 空列表不计(保守下界)。
    E[刷费]×2 = 双刷预算,按 shop_refresh_cost 建模基价(REFRESH_COST_BASE = 2);默认局 = 0+50+0+4 = 54。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.s_line import (
        s_line,
    )
    return s_line(0, _cap_of(session), [], REFRESH_COST_BASE)


def cheapest_member_cost(frame: MandateFrame) -> int:
    """线成员最廉成本 = K 成员在角色注册表的最低 cost(get_char 起始费口径);成员全部未注册 ⇒ 保守估 3(未知名中费估)。"""
    costs = [ch.cost for m in frame.k_members
             if (ch := _CW.get_char(m)) is not None and ch.cost]
    if costs:
        return min(costs)
    return 3


def _emit_unified_deploy(out: list, session: StrategySession,
                        tag: str) -> bool:
    """统一部署链动作发出,返回是否产出动作;与 entry 第 6 步/出战链同链(deploy_plan.battle_chain_deploy_params)。"""
    from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
        battle_chain_deploy_params,
    )
    for _a in battle_chain_deploy_params(session):
        out.append(Emitted(_a, True, tag))
    return bool(out)


