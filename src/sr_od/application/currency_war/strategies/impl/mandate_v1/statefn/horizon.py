"""视界层:R_全局/R_剩余/R_截(场字段自算)+ Δ利息流̂ 增量算子。位面长度唯一真值源 =
GameState 场字段 node_seq_by_plane(修饰局 P1=10/P2=8、默认局 9/7;None = 未注册态,
读侧回退默认表 cw_node_schedule.PLANE_NODE_TABLES)——本层禁新建任何长度常量。
位面 ∉ 序列表键集(≥4)契约:返回 0(表外位面无剩余轮),禁 KeyError。全量 Φ/W_floor/
W_flow 数值模块私有,对外输出列不含 Φ 数值(Φ 只在增量算子与区间敞口比较内部使用)。
"""
from __future__ import annotations

from sr_od.application.currency_war.kernel.cw_node_schedule import (
    PLANE_NODE_TABLES,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.audit import proof_consts
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.interest import (
    INTEREST_CAP_SUP,
)


def _probe_seqs(session) -> dict[int, tuple[str, ...]] | None:
    """场字段现值读出(裸 session/None 的 duck-typed 读出门面内部自备;
    cw_plane_table._probe_books 同款模式):GameState 本体直读;其余经
    game_state_of 桥;None → 未注册态(读侧回退默认表)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
        game_state_of,
    )
    if session is None:
        return None
    gs = session if isinstance(session, GameState) else game_state_of(session)
    return gs.node_seq_by_plane.value or None


def r_remaining_in_plane(node_in_plane: int, plane_length: int) -> int:
    """本位面剩余节点数(含当前节点;node_in_plane 为 1 基槽序)。"""
    return max(0, plane_length - (node_in_plane - 1))


def r_global(session: object, plane: int, node_in_plane: int) -> int:
    """R_全局 = 当前节点 + 后续位面按场字段实际长度求和(含当前节点,到局终);长度全部来自
    gs.node_seq_by_plane 场字段(None 回退默认表),禁任何路径引用位面长度字面量替代。
    位面 ∉ 序列表键集(≥4)契约:返回 0 = 表外位面无剩余轮,禁 KeyError。
    """
    seqs = _probe_seqs(session)
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    seq = tables.get(int(plane))
    if seq is None:
        return 0
    return r_remaining_in_plane(node_in_plane, len(seq)) \
        + sum(len(t) for k, t in tables.items() if k > plane)


def r_remaining(session: object, plane: int, node_in_plane: int) -> int:
    """R_剩余(到局终的总剩余轮数;Φ̂=Ī×R_剩余 的组成因子)。"""
    return r_global(session, plane, node_in_plane)


def r_trunc() -> int:
    """R_截 = λ₃ 视界(3 轮窗累积危险率的截断口径),值取 proof_consts.LAMBDA3_WINDOW
    (常数白名单);本层禁新建长度常量,该常数归白名单模块。
    """
    return proof_consts.LAMBDA3_WINDOW


def delta_interest_flow(refund: int, cap_sup: int = INTEREST_CAP_SUP,
                        trunc: int | None = None) -> int:
    """Δ利息流̂ 生产式(上界形态;cap 消费 cap_sup 而非现值)。方向保证:生产式 ≥ 轨迹真值
    Σ_t Δ息_t 且 ≤ cap_sup×R_截;第二项若按现值 cap 组装,保证即破——卖出抬高 g,
    后续利息流严格增加。
    """
    if trunc is None:
        trunc = r_trunc()
    first = min(-(-refund // 10), cap_sup)  # ⌈r/10⌉
    return first + cap_sup * max(0, trunc - 1)


def delta_w_increment(lambda_upper: float, refund: int,
                      cap_sup: int = INTEREST_CAP_SUP) -> int:
    """V_power 增量敞口第一项系数通道:λ_U × (refund + Δ利息流̂)。不改用全量 W_floor = λ×(g+Φ):
    Φ 取下界时卖出门槛系统性下偏(fail-open),故卖面消费增量敞口。λ 端点由 lambda_death
    层供给,判据侧禁自持端点。
    """
    return int(lambda_upper * (refund + delta_interest_flow(refund, cap_sup)))


__all__ = [
    'delta_interest_flow', 'delta_w_increment', 'r_global', 'r_remaining',
    'r_remaining_in_plane', 'r_trunc',
]
