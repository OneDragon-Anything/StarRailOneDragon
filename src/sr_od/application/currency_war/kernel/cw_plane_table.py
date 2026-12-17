"""节点日程与标定表模块(纯常量/纯函数;零 DP、零 session 写端)。"""
from __future__ import annotations


def _probe_books(session):
    """探针簿记宿主解析:GameState 本体直读 node_books;session/裸对象经 game_state_of 桥;
    None → 一次性空载体。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
        NodeBooks,
        game_state_of,
    )
    if session is None:
        return NodeBooks()
    if isinstance(session, GameState):
        return session.node_books
    return game_state_of(session).node_books


# ===== 经济先验 =====
GOLD_CAP_INTEREST: int = 50   # 息封顶(10 金 1 息、5 档封顶)

#: nodes_of_plane 表缺回退告警的一次性指纹,防每帧刷屏
_NODES_OF_PLANE_WARNED: set[str] = set()


def nodes_of_plane(session) -> int:
    """本位面轮数真值:真值源 = gs.node_books.plane_node_table(开局帧实读,位面内恒定),P1=9、P2=7,
    P3 进表自适应。表缺 → 回退节点序列表按**当前位面**取长(场字段在就用它,否则用默认表;
    当前位面从状态容器节点读口取,当前位面取不到或序列表缺该位面,才退第 1 位面长),
    并记一次性 [cw!][plane_table] 告警,写明答的是哪一位面、用的是哪一位面的长度。
    """
    table = _probe_books(session).plane_node_table
    if table:
        return len(table)
    from one_dragon.utils.log_utils import log as _log
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
        game_state_of,
    )
    from sr_od.application.currency_war.kernel.cw_node_schedule import (
        PlaneSeqMissingError,
        node_sequence_of,
    )
    if session is None:
        seqs = None
        plane = None
    elif isinstance(session, GameState):
        seqs = session.node_seq_by_plane.value or None
        plane = (session.node.value.plane if session.node.value is not None else None)
    else:
        _gs = game_state_of(session)
        seqs = _gs.node_seq_by_plane.value or None
        plane = (_gs.node.value.plane if _gs.node.value is not None else None)
    fallback_plane: int | None = None
    fallback: int | None = None
    if plane is not None:
        try:
            fallback = len(node_sequence_of(plane, seqs))
            fallback_plane = plane
        except PlaneSeqMissingError:
            fallback = None
    if fallback is None:
        fallback_plane = 1
        fallback = len(node_sequence_of(1, seqs))
    global _NODES_OF_PLANE_WARNED
    key = repr(type(session).__name__)
    if key not in _NODES_OF_PLANE_WARNED:
        _NODES_OF_PLANE_WARNED.add(key)
        _log.warning('[cw!][plane_table] plane_node_table 缺(%s)→ 位面 %s 轮数'
                     '回退节点序列表长度 p%s=%d(场字段在用它,否则默认表;表回填后自适应)',
                     key, plane if plane is not None else '未知',
                     fallback_plane, fallback)
    return fallback


# ===== 标定表/纯函数 =====

# 板强档 → 每战斗节点期望掉血先验基准表,键 = 板强档 0-3
HP_LOSS_MU: dict[int, float] = {0: 14.0, 1: 7.0, 2: 2.5, 3: 0.8}


def p_win_p2(b: float) -> float:
    """板强 b → P2 战斗条件胜率(registry.p_win_p2_by_rung 分段线性;
    两态投影与阈值层共用的板强→胜率映射单一源)。"""
    from sr_od.application.currency_war.kernel.cw_registry import (
        DEFAULT_REGISTRY,
    )
    tbl = DEFAULT_REGISTRY.p_win_p2_by_rung
    x = min(2.0, max(0.0, float(b)))
    i = int(x)
    frac = x - i
    lo = tbl.get(i, 0.0)
    hi = tbl.get(min(2, i + 1), lo)
    return lo + (hi - lo) * frac


def peak_refresh_level(cost: int) -> int:
    """目标费用档 → 刷新概率峰值级(REFRESH_PROB 表 Lv1-9 段 argmax;cost 越界(非 1-5)夹到边界档)。
    并列取高档:峰值平手时提前一级到位 = 多一轮峰值窗口。
    峰值搜索域 = 1-9,lv10 不参与:满级终端态的停手与否由 lv9→10 特档单独覆盖,计入会绕过该门。
    """
    from sr_od.application.currency_war.data.cw_shop_odds import refresh_prob
    c = min(5, max(1, int(cost)))
    best_l, best_p = 1, -1.0
    for lv in range(1, 10):
        p = refresh_prob(lv, c)
        if p >= best_p:
            best_p, best_l = p, lv
    return best_l
