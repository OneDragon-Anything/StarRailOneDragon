"""criteria/levelup——升级面判据(最优概率带单判据 + 单帧原子发射;权威基准 = skill strategy/11_shop_decisions.md §2)。
升级触发单判据三分派:带下界 > 当前等级 → 升级(键 ``stay_gate``);等级在带内或已过带上界 → 停留刷新;
无未完成星级目标 → 自然升级(键 ``natural``);辖域 = 锁定后 ∧ plane2_started(P1 与未锁定期零主动升级)。
资金门:现金口径,花后金 = 现金 − 整批 ≥ ``saturation_line(cap_resolved)``,破线恒整批推迟等钱
(拒因键 ``levelup_fund_line_defer``);买断制 cap=0 门恒过。支出单帧原子,授权不跨帧;拦截层 = 资金线门 + 等级帽闸。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    gold_of,
    level_of,
    plane_of,
    round_num_of,
)
from sr_od.application.currency_war.kernel.cw_reward_node import (
    reward_node_suppressed,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.kernel.cw_registry import (
        DecisionV2Registry,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )


def lv9_stop(level: int, level_max: int) -> bool:
    """等级上限停(义务侧消费):等级达注册表 level_max 即拒发。键名 'lv9_stop' 是历史命名,保留不改
    (改键牵连判读脚本)。``level_max`` 必填,传上下文注册表的 ``.level_max``(禁裸常数);
    与同文件 ``cap_resolved``(利息上限)毫无关联,禁接错源。
    """
    return level >= level_max


def xp_ledger_stop(xp_progress: tuple[int, int] | None,
                   level_max: int) -> bool:
    """XP 期望账本升级停判据(lv9_stop 轮内盲区补位,同位合取):商店逻辑态直写只写 xp 元组不写 level 域,
    升档观察覆盖期间 lv9_stop 恒 False;本判据读 need 槽,``need >= XP_TO_NEXT_LEVEL[level_max]`` 即账本
    真等级达上限,拒发。``xp_progress`` = ``gs.xp.value`` 原样透传缺读恒放行;表 = ``cw_economy.XP_TO_NEXT_LEVEL``,无表项不覆盖(live=10)。
    """
    if not xp_progress or len(xp_progress) < 2:
        return False
    from sr_od.application.currency_war.kernel.cw_economy import (
        XP_TO_NEXT_LEVEL,
    )
    threshold = XP_TO_NEXT_LEVEL.get(int(level_max))
    if threshold is None:
        return False   # level_max 无门槛表项(live=10):判据不覆盖
    return int(xp_progress[1]) >= threshold


def spend_unified(clicks_to_next: int, gold: int, click_cost: int) -> bool:
    """整批 XP 放行判据(整买纪律):仅当一次买齐到下一级的金够付(clicks×click_cost ≤ gold)才放行;
    散买 XP(买不够升级)零收益,拦截。
    """
    if clicks_to_next <= 0:
        return False
    return gold >= clicks_to_next * click_cost


def _plane_round_of(state: GameState) -> tuple[int, int]:
    """(plane, round_num) 状态容器读。"""
    return plane_of(state), round_num_of(state)


# ============================================================ 最优概率带(停留门)


def prob_band_of_cost(cost: int) -> tuple[int, int]:
    """费用档 → 最优概率带 (下界,上界):带 = 搜索域 1..9 内 REFRESH_PROB 峰值的等级区间,平顶整段取
    全部峰值等级(如 1 费带 [1,3])。禁写成「全域最高值区间 ∩ ≤9」:4/5 费全域峰在 lv10,截掉得空集,
    域内峰口径下 4/5 费带 = [9,9];lv10 出域依据 = 停手窗 lv9→10 恒负,``peak_refresh_level`` 仅作域上限校验。
    """
    from sr_od.application.currency_war.data.cw_shop_odds import refresh_prob
    c = min(5, max(1, int(cost)))
    probs = [refresh_prob(lv, c) for lv in range(1, 10)]
    peak = max(probs)
    return probs.index(peak) + 1, 9 - probs[::-1].index(peak)


def _held_max_star(state: GameState, name: str) -> int:
    """同名持有最高星(bench ∪ 场上全场域;未持有 = 0)。星级目标完成判定 = 持有最高星 ≥ 必要星级
    (need_star 以「追到底」语义登记,合成路径中间拷贝由最高星天然承载)。"""
    best = 0
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_units_of,
        deployed_rows_of,
    )
    front, back = deployed_rows_of(state)
    for u in (*bench_units_of(state), *front, *back):
        if u is not None and (u.char_id or '') == name:
            best = max(best, int(u.star or 1))
    return best


def unfinished_star_targets(state: GameState) -> list[tuple[str, int, int]]:
    """未完成星级目标集:锁定线 need_star 表中持有最高星 < 必要星级的成员,返回 (角色名,必要星级,当前实费档)。
    完成口径:目标 3★ 追到底无降档、2★ 即完成;辅助 1★ 持有即完成,未持有者入集(首张即目标)。
    费用档 = ``effective_cost`` 当前实费口径(银狼系变费后实档,档漂移时带随之重取);未锁定期 = 空集。
    """
    from sr_od.application.currency_war.kernel.cw_comps import get_comp
    from sr_od.application.currency_war.kernel.cw_economy import (
        effective_cost,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.session_scope import (
        line_members_view,
    )
    view = line_members_view(state)
    if not view.locked:
        return []
    comp = get_comp(view.comp_name) if view.comp_name else None
    if comp is None:
        return []
    out: list[tuple[str, int, int]] = []
    for name, need in (comp.need_star or {}).items():
        need_i = int(need)
        if _held_max_star(state, name) < need_i:
            out.append((name, need_i, effective_cost(state, name)))
    return out


def stay_target_of(state: GameState) -> tuple[str, int, int] | None:
    """当前停留目标 = 未完成星级目标中费用档最低者(先低费后高费,与搜牌等级节奏一致;
    并列取注册表名序保证确定性)。"""
    targets = unfinished_star_targets(state)
    if not targets:
        return None
    return min(targets, key=lambda t: (t[2], t[0]))


def _locked_and_plane2(state: GameState,
                       session: StrategySession) -> bool:
    """升级触发单判据的共同适用范围门:锁定后 ∧ plane2_started 双条件。P1 零主动升级(阶段保护);
    P2 未锁定窗口同样零升级——窗口靠候选缺件刷新,锁定后带驱动接管。"""
    from sr_od.application.currency_war.strategies.impl.mandate_v1.session_scope import (
        line_members_view,
        plane2_started_of,
    )
    return line_members_view(state).locked and plane2_started_of(state)


# ============================================================ 升级触发(单判据三分派)

# : 触发键值域(发出 auth_basis 记录与命中计数键 ``levelup_trigger_<键>`` 共用;分派②停留刷新无键)
TRIGGER_STAY_GATE: str = 'stay_gate'
TRIGGER_NATURAL: str = 'natural'


def upgrade_trigger(gs: GameState, session: StrategySession,
                    registry: DecisionV2Registry | None = None,
                    ) -> tuple[bool, str]:
    """升级触发单判据三分派(互斥完备):存在未完成星级目标 ∧ 最优带下界 > 当前等级 → (True, ``stay_gate``);
    等级在带内或已推过带上界 → 停留刷新 (False, '');无未完成星级目标 → 自然升级 (True, ``natural``)。
    辖域 = 锁定后 ∧ plane2_started;奖励帧抑制由调用方前置覆盖;``registry`` 形参仅为统一传参形态,判据本体不消费。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        level_of,
    )
    if not _locked_and_plane2(gs, session):
        return False, ''
    target = stay_target_of(gs)
    if target is None:
        return True, TRIGGER_NATURAL
    lo, _hi = prob_band_of_cost(target[2])
    if lo > level_of(gs):
        return True, TRIGGER_STAY_GATE
    return False, ''


# ============================================================ 发射资格门全链判定


# : :func:`upgrade_gate_verdict` 的判定结论值域;商店会话升级意图出口与备战升级执行两屏同参消费
GATE_MISS: str = 'miss'              # 判据未命中(单判据不触发;非门拒)
GATE_DEFER: str = 'defer'            # 资格门拦(拒因计数已写入 counters)
GATE_EMIT: str = 'emit'              # 全链通过,可发射


def upgrade_gate_verdict(gs: GameState,
                         session: StrategySession,
                         registry: DecisionV2Registry | None = None,
                         counters: dict | None = None,
                         ) -> tuple[str, str, int, int]:
    """升级发射资格门全链;商店会话升级意图出口与备战升级执行两屏同参消费,禁任一侧子集化或第二实现。
    返回 (verdict, arm_key, clicks, click_cost):miss = 判据未触发,不计数;defer = 门拦,拒因计数键已写
    ``counters``;emit = 可发射,arm_key 与 clicks/click_cost 仅 emit 语境有效;``counters`` = None 时静默。
    """
    from sr_od.application.currency_war.kernel.cw_economy import (
        clicks_to_next_level,
        xp_batch_payment_gate_for,
        xp_click_cost,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        blood_xp_mode,
    )
    from sr_od.application.currency_war.kernel.cw_registry import (
        DEFAULT_REGISTRY,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        contracts,
    )

    def _count(key: str) -> None:
        if counters is not None:
            counters[key] = counters.get(key, 0) + 1

    # ===== 资格门①②③(奖励帧抑制 → 等级帽 → 升级判据)=====
    if reward_node_suppressed(gs):
        _count('levelup_reward_node_defer')
        return GATE_DEFER, '', 0, 0
    reg = registry if registry is not None else DEFAULT_REGISTRY
    if not contracts.ensure_contract(('levelup', 'lv9_stop'),
                                     contracts.ContractCtx(), counters):
        return GATE_DEFER, '', 0, 0
    if lv9_stop(level_of(gs), reg.level_max):
        _count('levelup_reject_level_cap')
        return GATE_DEFER, '', 0, 0
    if not contracts.ensure_contract(
            ('levelup', 'upgrade_trigger'),
            contracts.ContractCtx(), counters):
        return GATE_DEFER, '', 0, 0
    trig, arm_key = upgrade_trigger(gs, session, reg)
    if not trig:
        return GATE_MISS, '', 0, 0
    _count(f'levelup_trigger_{arm_key}')
    # ===== 资格门④:击数 > 0(整级批参数推导前置)=====
    clicks = clicks_to_next_level(gs)
    if clicks <= 0:
        _count('levelup_zero_clicks_defer')
        return GATE_DEFER, '', 0, 0
    click_cost = xp_click_cost(gs)
    # ===== 资格门⑤:经验批支付门(币种通式,金本位局直通)=====
    if not xp_batch_payment_gate_for(gs, session):
        _count('xp_batch_payment_defer')
        return GATE_DEFER, '', 0, 0
    if blood_xp_mode(session) is not None:
        # 血本位局:无金变现步,资金门无对象(花血非花金),支付门已过即可发射
        return GATE_EMIT, arm_key, clicks, click_cost
    # ===== 资格门⑥:资金线门(现金口径单门;花后破线恒 defer)=====
    from sr_od.application.currency_war.strategies.impl.mandate_v1.entry import (
        _levelup_fund_line_ok,
    )
    gold = gold_of(gs)
    if not _levelup_fund_line_ok(gs, session, gold, clicks, click_cost):
        # 花后破线 → 整批推迟等钱:不存在升级卖牌凑金,保持最大压牌库,钱够了再升
        # (拒因键 levelup_fund_line_defer)
        _count('levelup_fund_line_defer')
        return GATE_DEFER, '', 0, 0
    # 花后守线 ⇒ 现金 ≥ 整批成本(线 ≥ 0),结构性蕴含整买纪律;
    # 契约核验与判据保留为防御面,不命中时返回 defer 且零计数
    if contracts.ensure_contract(
            ('levelup', 'spend_unified'),
            contracts.ContractCtx(gold=gold), counters) \
            and spend_unified(clicks, gold, click_cost):
        return GATE_EMIT, arm_key, clicks, click_cost
    # 防御分支:与花后守线同式,结构性不可达,不写计数
    return GATE_DEFER, '', 0, 0


# ============================================================ 资金线门(拦截层保留件)


def _plane_last_battle(gs: GameState,
                       session: StrategySession) -> bool:
    """位面末最后一战判定:委托 ``cw_discipline_rules.plane_last_battle``,禁第二实现;
    模块私有,非判据面函数,不入契约/旁路枚举表。"""
    from sr_od.application.currency_war.kernel.cw_discipline_rules import (
        plane_last_battle as _plb,
    )
    return _plb(gs, session)


def terminal_all_in(gs: GameState, session: StrategySession) -> bool:
    """终局域末战 ALL IN 判定:位面末战 ∧ R_全局 ≤ 1;供 ``levelup_fund_gate`` 豁免支消费
    (末位面末战后金已无消费场景,ALL IN 维持花光)。``r_remaining`` 含当前节点,禁自推位面数。
    """
    if not _plane_last_battle(gs, session):
        return False
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.horizon import (
        r_remaining,
    )
    return r_remaining(session, *_plane_round_of(gs)) <= 1


def levelup_fund_gate(gs: GameState, session: StrategySession,
                      gold: int, clicks: int, click_cost: int,
                      cap_resolved: int) -> bool:
    """升级资金线门:现金口径单门,真 = 放行——花后金 = 现金 − 整批成本 ≥ ``saturation_line(cap_resolved)``
    (当前局最高利息线;活期退金不进放行算术,破线恒整批推迟等钱,拒因键 ``levelup_fund_line_defer``)。
    出辖两支:终局域 ``terminal_all_in``(ALL IN 花光)与买断制(cap_resolved = 0 ⇒ 下界 0 ⇒ 门恒过)。
    """
    if terminal_all_in(gs, session):
        return True          # 终局域:末位面末战,守线前提失效
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.interest import (
        saturation_line,
    )
    return gold - clicks * click_cost >= saturation_line(cap_resolved)
