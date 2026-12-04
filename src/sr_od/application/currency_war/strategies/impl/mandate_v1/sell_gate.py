"""卖出通道排除仲裁装配:「不许卖谁」统一收拢为单一入口 ``sell_exclusions``,
通道各自保留「何时卖/卖多少/卖序」。排除集三构件 = 窗口段(press 类硬禁,
垫保类走 ``stall_protect_active`` 视图)∪ L1 同轮硬面 ∪ 种子年龄豁免。
买入登记簿 = {名: (买因,登记轮)},闭集 {obligation, press, stall_protect};
生命周期四出口:卖出销/部署销/合成销/轮界销,分键 close_on_sell/deploy/merge/round/switch。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_card_identity import (
    is_engine_piece,
)
from sr_od.application.currency_war.kernel.cw_deploy_logic import (
    fresh_buys_sell_face,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_of,
)
from sr_od.application.currency_war.kernel.cw_intention import (
    locked_buy_membership,
)
from sr_od.application.currency_war.kernel.cw_merge_simulate import (
    merge_material_stale_names,
    same_star_count,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )

# : 卖出通道闭集:interest = 节末凑息;m4_fuel = 备战域晶矿腾位/告警自救;projection = 投影视图读端。
# : 新通道必须先在此登记再接入调用,枚举外值拒收。
SELL_CHANNELS: frozenset[str] = frozenset({
    'interest', 'm4_fuel', 'projection',
})

# : 买因闭集(买入分支 → 因果类映射的值域):闭集外值拒收,新买入分支必须归入某因果类。
LAUNCH_CAUSES: frozenset[str] = frozenset({
    'obligation', 'press', 'stall_protect',
})

# : 窗口段适用买因:press 与 stall_protect 同轮有效(登记轮==当前轮);obligation 类不轮界过期,由卖出/部署/合成/换线出口闭合,登记仅作账本观测面。
WINDOW_LAUNCH_CAUSES: frozenset[str] = frozenset({'press', 'stall_protect'})

# : 买入分支 → 因果类全映射;新分支必须先入本表再可发出。窗口段两类由 shop 动作发出点 _emit_buy 统一登记。
LAUNCH_CAUSE_BY_ARM: dict[str, str] = {
    'm2_line_member': 'obligation',
    'm2_locked_member': 'obligation',
    'm2_stockpile': 'obligation',
    'm2_merge_completion': 'obligation',
    # 扩展臂 ×3(义务类):货架资格臂 = 单张买入估值的方向投资件(虚拟 top3 资格);过渡资格臂 = 过渡组合计分域成员的虚拟 top3 资格;
    # 冷启动臂 = 双空窗三羁绊 1 费件见即买(1★ 全额退,义务可逆)。均无金线闸、见即买,席位检查走买入管线自带。
    'shelf_qualify_buy': 'obligation',
    'transition_shelf_qualify_buy': 'obligation',
    'cold_start_buy': 'obligation',
    'm6_stockpile': 'press',
    # 泄金阶梯档 1:可上场非定向买,富余金 discretionary 面(press 类,同 M6)。
    'press_buy_deployable': 'press',
    'ev_buy': 'press',
    # 场况插件买:板面羁绊差一人进下一档,获取后即上场的场景性增持(非义务非持有,归 press 类)。
    'scene_plugin_buy': 'press',
    # ②(b) 按 prio 两分(obligation/press),动作发出点显式传因覆写本行。
    'dead_gold_press_buy': 'press',
    'fuel_filler_stall': 'stall_protect',
    't3_unlocked_hemostat': 'stall_protect',
}


def launch_cause_of(reason: str) -> str | None:
    """买入分支名(CwActionBuyCardParam.reason)→ 因果类;未映射分支 = None。
    新分支必须先入 LAUNCH_CAUSE_BY_ARM 再可发出:动作发出点对 None 抛错,静默跳过登记
    会绕过登记与穷举断言。"""
    return LAUNCH_CAUSE_BY_ARM.get(reason)


# : 统一动作发出登记簿的 StrategyState 字段名:执行侧 cw_op_deploy 禁 import 策略模块、按鸭子属性读本名,改名 = 静默断供给(读 None → 部署销恒 0)。
LAUNCH_REGISTRY_ATTR: str = 'cw4_fuel_filler_stall_buys'


def _counters_of(session: StrategySession) -> dict | None:
    """分键状态容器读口(缺状态容器 = 不计数,不静默造桶——计数面自带载体)。"""
    ct = getattr(state_of(session), 'cw4_counters', None)
    return ct if isinstance(ct, dict) else None


def _bump(counters: dict | None, key: str, n: int = 1) -> None:
    """分键累加(counters=None = 观测缺载体,零静默跳过)。"""
    if counters is not None:
        counters[key] = counters.get(key, 0) + n


def _registry_of(session: StrategySession) -> dict:
    """登记簿读口(dict 载体缺省就地建;旧 set 载体容忍在读端逐点处理)。"""
    st = state_of(session)
    reg = getattr(st, LAUNCH_REGISTRY_ATTR, None)
    if not isinstance(reg, dict):
        reg = {}
        setattr(st, LAUNCH_REGISTRY_ATTR, reg)
    return reg


def _entry_norm(value: object) -> tuple[str, int | None]:
    """登记值归一:新形态 (买因,轮);旧 int 轮戳 → ('stall_protect', 轮戳)。
    归一只读不回写,值升级由写端自然完成。"""
    if isinstance(value, tuple) and len(value) == 2:
        return str(value[0]), (int(value[1]) if value[1] is not None else None)
    if isinstance(value, int):
        return 'stall_protect', value
    return 'stall_protect', None


# ===== 动作发出登记 API(写端 + 四出口生命周期)=====


def register_launch(session: StrategySession,
                    name: str, *, cause: str, round_num: int,
                    star: int | None = None, cost: int | None = None,
                    ) -> bool:
    """买入动作发出登记(写端单一源;窗口段载体)。簿形态 = {名: (买因,登记轮)},
    同名重登记覆盖(最新买因胜),``cause`` 闭集外值抛错。
    返回登记是否落账(空名 = False;测试断言用)。
    """
    if not name:
        return False
    if cause not in LAUNCH_CAUSES:
        raise ValueError(
            f'未知买因 {cause!r}:合法闭集 = {sorted(LAUNCH_CAUSES)}'
            ' (新买因先登记 LAUNCH_CAUSES 再接入调用)')
    _registry_of(session)[name] = (cause, int(round_num))
    return True


def consume_on_sell(session: StrategySession, name: str) -> None:
    """出口①卖出销:该名被任一通道实际卖出时销账,防同 visit 内第二次命中。
    分键 close_on_sell。容旧 set 载体(旧形态无因类,不计分键)。"""
    if not name:
        return
    reg = getattr(state_of(session), LAUNCH_REGISTRY_ATTR, None)
    if isinstance(reg, dict):
        if name in reg:
            del reg[name]
            _bump(_counters_of(session), 'close_on_sell')
    elif isinstance(reg, set):
        reg.discard(name)


def prune_on_deploy(session: StrategySession, deployed_names: object) -> int:
    """出口②部署销:上板名登记账移除,漏销 = 后续误保面。分键 close_on_deploy。
    返回销账数(测试断言用)。容旧 set 载体(仅成员摘除,不计分键)。"""
    reg = getattr(state_of(session), LAUNCH_REGISTRY_ATTR, None)
    if isinstance(reg, set):
        hit = {n for n in reg if n in set(deployed_names or ())}
        reg.difference_update(hit)
        return len(hit)
    if not isinstance(reg, dict) or not reg:
        return 0
    hit = [n for n in reg if n in set(deployed_names or ())]
    for n in hit:
        del reg[n]
    if hit:
        _bump(_counters_of(session), 'close_on_deploy', len(hit))
    return len(hit)


def consume_on_merge(session: StrategySession, name: str) -> int:
    """出口②′合成销(件离场闭合):同名 1★ 三张合成 2★ 时登记的 1★ 副本离场——
    不销则同名再买 1★ 被过禁(≤1 轮有界,轮界销兜底)。分键 close_on_merge,
    返回销账数(测试断言用)。"""
    if not name:
        return 0
    reg = getattr(state_of(session), LAUNCH_REGISTRY_ATTR, None)
    if isinstance(reg, dict) and name in reg:
        del reg[name]
        _bump(_counters_of(session), 'close_on_merge')
        return 1
    if isinstance(reg, set) and name in reg:
        reg.discard(name)
        return 1
    return 0


def active_window(session: StrategySession, current_round: int | None, *,
                  counters: dict | None = None) -> frozenset[str]:
    """窗口段读端(出口③轮界销,读端就地销账);排除面 = 仅 press 类硬禁。
    current_round=None ⇒ 窗口段失效(放行向),登记全集按过期销账。
    过期销账与垫保视图共享单点,同帧多读端幂等不重复计数。
    """
    return _expire_and_read(session, current_round,
                            face_causes=frozenset({'press'}),
                            counters=counters)


def stall_protect_active(session: StrategySession, current_round: int | None,
                         *, counters: dict | None = None,
                         ) -> frozenset[str]:
    """T3 垫保单类视图(stall_protect 因果类),defer 通道专用:垫保在凑息是绝对跳过、
    在 M4 是降序放行(通道对价语义,与窗口段排除是两个面)。
    press 类登记名不入本视图;轮界过期与窗口段读端共享单点销账。"""
    return _expire_and_read(session, current_round,
                            face_causes=frozenset({'stall_protect'}),
                            counters=counters)


def _expire_and_read(session: StrategySession, current_round: int | None, *,
                     face_causes: frozenset[str],
                     counters: dict | None) -> frozenset[str]:
    """轮界过期(两类共簿共享)+ 因类过滤读(窗口段与 T3 视图单点)。
    obligation 类登记不轮界过期(τ=∞),由卖出/部署/合成/换线出口闭合;
    旧 set 载体整集失效并升级 dict;``counters=None`` = 读会话状态容器。
    """
    if counters is None:
        counters = _counters_of(session)
    st = state_of(session)
    reg = getattr(st, LAUNCH_REGISTRY_ATTR, None)
    if reg is None:
        return frozenset()
    if not isinstance(reg, dict):
        # 旧 set 载体:整集过期销账后升级 dict(因类不可辨,全部按垫保计数)
        setattr(st, LAUNCH_REGISTRY_ATTR, {})
        _bump(counters, 't3_protect_expired_round', len(reg))
        _bump(counters, 'close_on_round', len(reg))
        return frozenset()
    rn = int(current_round) if current_round is not None else None
    expired = []
    for n, value in list(reg.items()):
        cause, seen = _entry_norm(value)
        if cause not in WINDOW_LAUNCH_CAUSES:
            continue   # obligation/hold 类 τ=∞,不轮界过期
        if rn is None or seen is None or seen != rn:
            del reg[n]
            expired.append(cause)
    if expired:
        _bump(counters, 'close_on_round', len(expired))
        _bump(counters, 't3_protect_expired_round',
              expired.count('stall_protect'))
        _bump(counters, 'press_window_expired_round',
              expired.count('press'))
    active = {n for n, value in reg.items()
              if _entry_norm(value)[0] in face_causes}
    return frozenset(active)


def _close_switched_obligations(session: StrategySession,
                                base: set[str]) -> None:
    """换线闭合读点:义务类登记名已不在义务基座 = 线账已闭合,就地销账 +
    close_on_switch 分键。行为零面:义务类不入窗口段排除,本闭合纯账本观测。"""
    reg = getattr(state_of(session), LAUNCH_REGISTRY_ATTR, None)
    if not isinstance(reg, dict) or not reg:
        return
    closed = 0
    for n in list(reg):
        cause, _seen = _entry_norm(reg[n])
        if cause == 'obligation' and n not in base:
            del reg[n]
            closed += 1
    if closed:
        _bump(_counters_of(session), 'close_on_switch', closed)


# ===== 义务镜像簿与换线孤儿证明 =====
# 换线闭合读点会就地销账义务类登记,同帧更早读点销账后登记面无法再辨「曾义务」;镜像簿与登记账分离、跨销账存活,作换线孤儿证明载体。
# : 义务类买入镜像簿 scratch 键(shop 动作发出点 _emit_buy 写,义务类登记落账同步落);孤儿证明读点必须与本键同源同键,禁第二份键。
_OBLIGATION_BOOK_KEY: str = 'shop_obligation_buy_rounds'


def obligation_book_of(session: StrategySession) -> dict:
    """义务类买入镜像簿读口(scratch 载体,局级生命周期;缺省就地建)。"""
    book = state_of(session).scratch.setdefault(_OBLIGATION_BOOK_KEY, {})
    return book if isinstance(book, dict) else {}


def line_switch_orphans_of(session: StrategySession, base: set[str],
                           round_num: int) -> frozenset[str]:
    """本轮线账闭合孤儿证明集:镜像簿 ∧ 登记轮 == 当前轮 ∧ 已出义务基座
    (合取即登记簿线账闭合事件;base 须传 ``_resolve_base`` 同一解析)。
    bench 在场义务件的轮内账闭合出口唯一 = 换线闭合,合取不误标。"""
    book = obligation_book_of(session)
    for _n in [k for k, v in book.items() if v != round_num]:
        del book[_n]
    return frozenset(n for n, v in book.items()
                     if v == round_num and n not in base)


def _autonomous_round(session: StrategySession) -> int | None:
    """读端自治轮号(读状态容器 node,与登记写端同源)。NodeKey 未定 = None
    (调用方按 fail-closed 处置:硬面不 carve)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        round_num_of,
    )
    node = game_state_of(session).node.value
    if node is None:
        return None
    return int(round_num_of(game_state_of(session)))


# ===== 种子年龄豁免登记簿 =====


# : 种子获取名集的 StrategyState 载体属性名({名: (位面,获取轮)});duck-typed 属性契约,改名 = 静默断供给。
SEED_ACQUISITIONS_ATTR: str = 'cw4_seed_acquisitions'

# : 种子保护窗(轮)。设计定值非拟合(与判据表「种子 ≥2 轮不回卖 0 容忍」同值),禁调参。
SEED_WINDOW_ROUNDS: int = 2


def seed_acquisition_eligible(name: str, star: int | None,
                              bench: object, deployed: object) -> bool:
    """种子获取资格谓词单一源(shop 动作发出点与测试同消费,禁调用侧手搓第二份)。
    = 1★(1★ 全额退是「往返净金 0」的前提)∧ 引擎件 ∧ 购买时未持有
    (bench∪deployed 无同名)。
    """
    if star is None or int(star) != 1:
        return False
    if not is_engine_piece(name):
        return False
    held = {getattr(b, 'char_id', '') or '' for b in (bench or [])
            if b is not None}
    held |= {getattr(d, 'char_id', '') or '' for d in (deployed or [])
             if d is not None}
    return name not in held


def _seed_registry_of(session: StrategySession) -> dict:
    """种子簿读口(dict 载体缺省就地建;与动作发出登记簿同载体纪律)。"""
    st = state_of(session)
    reg = getattr(st, SEED_ACQUISITIONS_ATTR, None)
    if not isinstance(reg, dict):
        reg = {}
        setattr(st, SEED_ACQUISITIONS_ATTR, reg)
    return reg


def register_seed_acquisition(session: StrategySession, name: str, *,
                              plane: int | None, round_num: int) -> bool:
    """种子获取登记(写端单一源)。簿形态 = {名: (位面,获取轮)},同名重登记覆盖。
    空名/位面缺读拒登记(fail-closed:轮号是位面本地号,缺位面使窗界算术跨位面失真)。
    登记即计数键 ``seed_acquired``。
    """
    if not name or plane is None:
        return False
    _seed_registry_of(session)[name] = (
        int(plane),
        int(round_num),
    )
    _bump(_counters_of(session), 'seed_acquired')
    return True


def _seed_frame_axes(session: StrategySession) -> tuple[
        int | None, int | None, frozenset[str]]:
    """种子读端轴 (位面,轮号, bench 名集):plane/round 轴 = gs.node,
    bench 轴 = gs.bench。NodeKey 未定帧 plane/round = None;
    bench 未观察 = 空集,消费侧 fail-closed。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_entries_of,
    )
    _gs = game_state_of(session)
    node = _gs.node.value
    cur_plane = int(node.plane) if node is not None else None
    cur_round = int(node.round_num) if node is not None else None
    bench_names = {(u.char_id if (u := bench_slot_unit(b)) is not None
                    else '') or ''
                   for b in bench_entries_of(_gs)}
    return (cur_plane, cur_round, frozenset(bench_names))


def seed_exclusions(session: StrategySession,
                    current_round: int | None = None) -> frozenset[str]:
    """种子年龄豁免读端(全通道生效)。三重闭合就地销账:位面闭合(仅取当前位面账)、
    窗界闭合(当前轮 − 获取轮 > SEED_WINDOW_ROUNDS)、活性闭合(名不在 bench 名集)。
    位面或轮不可得帧 = fail-closed 保持保护面。"""
    reg = getattr(state_of(session), SEED_ACQUISITIONS_ATTR, None)
    if not isinstance(reg, dict) or not reg:
        return frozenset()
    cur_plane, frame_round, bench_names = _seed_frame_axes(session)
    cur_round: int | None = (int(current_round)
                             if current_round is not None else frame_round)
    for n, value in list(reg.items()):
        seen_plane, seen_round = value if isinstance(value, tuple) \
            else (None, value)
        # 位面闭合:账位面非当前位面即出集;任一侧位面不可得帧保留账
        # (fail-closed),由窗界/活性闭合兜底。
        if cur_plane is not None and seen_plane is not None \
                and seen_plane != cur_plane:
            del reg[n]
            continue
        if cur_round is not None and seen_round is not None \
                and cur_round - int(seen_round) > SEED_WINDOW_ROUNDS:
            del reg[n]
            continue
        # 活性闭合:bench 现读无此名 = 件离场(卖出/部署/合成)。
        if bench_names and n not in bench_names:
            del reg[n]
    # loop 后剩余账 = 位面匹配(或位面不可得保守保留)∧ 窗内 ∧ 名在席。
    return frozenset(reg)


# ===== 持久获取账与死库存对退出判据(G-S1 退出通道)=====


# : 持久获取账的 StrategyState 载体属性名({名: (位面,最新获取轮)});duck-typed 属性契约,改名 = 静默断供给。
# : 与统一动作发出登记簿(临时账,出口销账)生命周期解耦:本账是素材对退出判据的唯一轮读源,按动作发出登记簿读会恒 no-op(临时账轮界即销)。
ACQUISITION_LEDGER_ATTR: str = 'cw4_acquisition_ledger'

# : 素材对退出判据的年龄下界 N = SEED_WINDOW_ROUNDS + 1:再小会卖掉种子窗仍开的对,再大保护无载体的意图;时钟起点 = 较晚成员的获取账登记轮(非种子获取轮)。
DEAD_PAIR_EXIT_MIN_AGE: int = SEED_WINDOW_ROUNDS + 1

# : 死库存对退出遥测键族(事件口径,名×轮去重;键以本清单与写点为准,禁消费位裸写):
# : - dead_pair_exit_released = 进入释放集的名数(释放评估量);
# : - dead_pair_exit_guard_kept_* = 在位未释放,分子键 _k 义务基座 / _no_entry 账缺口 / _young 真窗内 / _chain 3★链1★。
DEAD_PAIR_EXIT_RELEASED_KEY: str = 'dead_pair_exit_released'
DEAD_PAIR_EXIT_KEPT_PREFIX: str = 'dead_pair_exit_guard_kept'


def _acq_ledger_of(session: StrategySession) -> dict:
    """持久获取账读口(dict 载体缺省就地建;与种子簿同载体纪律)。"""
    st = state_of(session)
    reg = getattr(st, ACQUISITION_LEDGER_ATTR, None)
    if not isinstance(reg, dict):
        reg = {}
        setattr(st, ACQUISITION_LEDGER_ATTR, reg)
    return reg


def register_acquisition(session: StrategySession, name: str, *,
                         plane: int | None, round_num: int,
                         star: int | None = None) -> bool:
    """获取账登记(写端单一源)。簿形态 = {名: (位面,最新获取轮)},同名重获取覆盖为
    最新轮(素材对自「较晚成员获取」那刻才成立,覆盖写即取 max)。全因类逐笔落账;
    star≠1/空名/位面缺读拒登记;位面本地轮号,条目恒同位面。
    """
    if not name or plane is None:
        return False
    if star is not None and int(star) != 1:
        return False
    _acq_ledger_of(session)[name] = (int(plane), int(round_num))
    return True


def dead_pair_exit_release(session: StrategySession,
                           k_members: tuple[str, ...],
                           bench: object, deployed: object,
                           current_round: int | None, *,
                           cap_hold: int | None = None,
                           counters: dict | None = None,
                           ) -> frozenset[str]:
    """死库存素材对释放集单点函数(三合取判据,通道禁自算第二份):素材对在位
    (same_star_count≥2)∧ ∉ 义务基座 ∧ 同位面 ∧ 距登记轮 ≥ DEAD_PAIR_EXIT_MIN_AGE;
    cap_hold 与 sell_exclusions 同帧现读,缺登记/位面失配/轮号缺读不入集(fail-closed)。
    """
    st = state_of(session)
    ct = counters if counters is not None else _counters_of(session)
    _bench = [b for b in (bench or ()) if b is not None]
    _deployed = [d for d in (deployed or ()) if d is not None]
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )

    def _cid_of(x: object) -> str:
        u = bench_slot_unit(x) if getattr(x, 'kind', None) is not None else x
        return (getattr(u, 'char_id', '') or '') if u is not None else ''

    bench_names = {_cid_of(b) for b in _bench}
    deployed_names = {_cid_of(d) for d in _deployed}
    node = game_state_of(session).node.value
    cur_plane = int(node.plane) if node is not None else None
    cur_round = int(current_round) if current_round is not None else None

    # C1 相位去重簿(名×轮;跨轮/跨位面推进自动失效)
    phase = (cur_plane, cur_round)
    seen = getattr(st, 'cw4_dead_pair_exit_frame', None)
    if not isinstance(seen, dict) or seen.get('phase') != phase:
        seen = {'phase': phase, 'names': set()}
        st.cw4_dead_pair_exit_frame = seen
    counted: set[str] = seen['names']

    # 持久获取账惰性闭合(位面 + 全场域活性;与动作发出登记簿四出口解耦)
    reg = getattr(st, ACQUISITION_LEDGER_ATTR, None)
    if isinstance(reg, dict) and reg:
        held = bench_names | deployed_names
        for n, value in list(reg.items()):
            seen_plane, _seen_round = value if isinstance(value, tuple) \
                else (None, value)
            if cur_plane is not None and seen_plane is not None \
                    and seen_plane != cur_plane:
                del reg[n]      # 位面闭合:账随位面终结
                continue
            if held and n not in held:
                del reg[n]      # 活性闭合:卖出/部署/合成件离场机械判
    entries = reg if isinstance(reg, dict) else {}

    def _kept(key: str, name: str) -> None:
        """保留原因计数(名×轮去重只覆盖计数面;每次调用完整复算释放集,多通道重复评估拿到同一集)。"""
        if name in counted:
            return
        counted.add(name)
        _bump(ct, f'{DEAD_PAIR_EXIT_KEPT_PREFIX}_{key}')

    _locked, base = _resolve_base(session, k_members, cap_hold=cap_hold)
    out: set[str] = set()
    for name in merge_material_stale_names(_bench, _deployed):
        if not name:
            continue
        if name in base:
            _kept('k', name)        # 义务基座成员:买家空集论证不成立面
            continue
        entry = entries.get(name)
        seen_plane, seen_round = entry if isinstance(entry, tuple) \
            else (None, None)
        if (cur_plane is None or cur_round is None
                or seen_plane is None or seen_round is None
                or seen_plane != cur_plane):
            _kept('no_entry', name)     # 账覆盖缺口(含缺读 fail-closed)
            continue
        if cur_round - int(seen_round) < DEAD_PAIR_EXIT_MIN_AGE:
            _kept('young', name)        # 真窗内:N 下界保护(测试②)
            continue
        if same_star_count(name, 2, _bench, _deployed) >= 1:
            _kept('chain', name)        # 3★ 链 1★ 分支保守保留(N4 全场域)
            continue
        out.add(name)
        if name not in counted:
            counted.add(name)
            _bump(ct, DEAD_PAIR_EXIT_RELEASED_KEY)
    return frozenset(out)


# ===== 装配 A(循环防线段:窗口段 + L1 同轮硬面 + 种子年龄豁免)=====


def _resolve_base(session: StrategySession,
                  k_members: tuple[str, ...],
                  cap_hold: int | None = None,
                  ) -> tuple[frozenset[str] | None, set[str]]:
    """义务基座解析单点:终局阵容锁定态 = ``locked_buy_membership`` 截断义务集,
    未锁态 = ``k_members``;返回 (锁定解析结果, 基座集),禁调用侧自选基座。
    ``cap_hold`` = 调用方从决策帧现读(禁加镜像读),None = 保宽(fail-closed)。
    """
    st = state_of(session)
    locked = locked_buy_membership(
        getattr(st, 'v3_intention', None), cap_hold=cap_hold)
    base = set(locked) if locked is not None else set(k_members)
    return locked, base


def sell_exclusions(session: StrategySession,
                    k_members: tuple[str, ...], *, channel: str,
                    current_round: int | None = None,
                    cap_hold: int | None = None) -> frozenset[str]:
    """统一装配单一入口:所有卖出通道的资格排除必须经此装配,消费位禁手搓排除集。
    形态 = 窗口段 ∪ L1 同轮硬面 ∪ 种子年龄豁免(projection 再并 T3 活跃集);
    channel 枚举外值抛错,current_round=None ⇒ 窗口段失效(放行向),cap_hold=None = 保宽。
    """
    if channel not in SELL_CHANNELS:
        raise ValueError(
            f'未知卖出通道 {channel!r}:合法闭集 = {sorted(SELL_CHANNELS)}'
            ' (11 号稿 §4.0 通道重映射行;新通道先登记 SELL_CHANNELS 再接入调用)')
    # 基座单次解析:换线闭合读点与换线孤儿证明集两处消费共用
    _locked0, _base0 = _resolve_base(session, k_members, cap_hold=cap_hold)
    _close_switched_obligations(session, _base0)
    # 换线孤儿证明集读点:证据载体 = 义务镜像簿(轮戳跨销账存活),禁读登记簿——登记簿可能已被同帧更早读点销账,不可再辨「曾义务」;base 用 _resolve_base 同一解析,禁调用侧自选。
    # 轮号自治:漏传轮号时从黑板帧解析;全缺 = 不 carve(fail-closed,硬面保持全集)。
    _carve_round = (int(current_round) if current_round is not None
                    else _autonomous_round(session))
    _sw_orphans: frozenset[str] = frozenset()
    if _carve_round is not None:
        _sw_orphans = line_switch_orphans_of(session, _base0, _carve_round)
    excl: set[str] = set()
    if current_round is not None:
        excl |= active_window(session, current_round)
    # 同轮硬面「买后禁卖」:读源 = kernel fresh_buys 轮键事实集;减两个 carve-out——
    # ① 垫保:stall_protect 活跃名从硬面剔除,走既有 defer 通道(凑息绝对跳过/M4 降序放行);轮号不可得帧不剔除(fail-closed)。
    # ② 换线孤儿:孤儿清算 = 账闭合豁免语境,不经硬面。
    _t3 = (stall_protect_active(session, current_round)
           if current_round is not None else frozenset())
    _fresh = fresh_buys_sell_face(session)
    if _fresh:
        excl |= _fresh - _t3 - _sw_orphans
    # 种子年龄豁免:全通道硬禁,无对价豁免;相邻轮种子回卖封口(同轮已由硬面覆盖),三重闭合语义见 seed_exclusions docstring。carve 按账闭合事件分界:
    # ① 换线孤儿 carve 保留 = 线账闭合清算语境,整合清算卖照常发出并带 line_switch_collapse 证明标记;
    # ② 垫保 carve 不适用于种子面:种子账活跃时同轮买种卖种 = 定义性抵消(净金 0,不达成任何账)。
    excl |= seed_exclusions(session, current_round) - _sw_orphans
    if channel == 'projection':
        # 垫保活跃集并入投影视图(资格级 defer 读端同源);通道侧 defer 参数不进本装配,判据本体零改。
        excl |= stall_protect_active(session, current_round)
    return frozenset(excl)


def sell_hold_exclusions(session: StrategySession,
                         k_members: tuple[str, ...]) -> frozenset[str]:
    """凑息通道排除集兼容再出口:生产消费位已全量迁移
    ``sell_exclusions(channel='interest', current_round=...)``,
    本名保留仅为测试/外部引用零断链。
    """
    return sell_exclusions(session, k_members, channel='interest')


# ===== 空板止损守卫(后态单条件判定,零自由参数)=====


# : 空板止损守卫拒因分键:判据函数拒帧计数与测试同消费,禁裸写。
EMPTY_BOARD_SELL_GUARD_KEY: str = 'empty_board_sell_guard'


def empty_board_sell_blocked(deployed: object, *,
                             counters: dict | None = None) -> bool:
    """空板止损守卫:待卖后 deployed 占用数为 0 ⇒ 拒卖(返回 True);None 或占用数
    0 均判拒(fail-closed),counters=None = 不计数(测试用)。输入 = 卖出执行后的
    占用数(前置形态对「逐个卖穿到空」最后一卖恒放行),消费位传「现占用数 − 待卖件」。
    """
    occupied = sum(1 for d in (deployed or ()) if d is not None)
    if occupied > 0:
        return False
    if counters is not None:
        counters[EMPTY_BOARD_SELL_GUARD_KEY] = \
            counters.get(EMPTY_BOARD_SELL_GUARD_KEY, 0) + 1
    return True
