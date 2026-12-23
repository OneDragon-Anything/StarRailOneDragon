"""mandate_v1 决策载荷(decision_payload 钩子的 v1 实现;纯读投影):决策帧出口后组装 7 键 = 现读键 5 + 产物透传键 2。
现读键来自状态容器 + 策略器状态现读;透传键(pick_margin/deploy_margin)= 决策帧出口时点快照。纯读纪律:本模块零写。
K 空窗回退分支重推导 = 与备战帧(``entry.emit`` 顶段)同函数同参再算,重算链只读、同帧同输入结论一致,不构成第二算法源(回退单一源在 cw_intention,禁复制兜底逻辑)。
调用契约:``bridge.MandateV1Strategy.decision_payload`` 薄委托本模块,wrapper 于决策入口返回后调用(入参 result = 入口返回值)。
异常由 wrapper 降级 ``{}``(捕获缝约定,本模块不自行吞异常)。
"""
from __future__ import annotations

import random
from typing import TYPE_CHECKING

from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
    session_scope,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.priority import (
    assemble_priority_context,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.sell_candidates import (
    sell_line_membership,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.kernel.cw_registry import (
        DecisionV2Registry,
    )


def _direction_key(gs: GameState) -> dict:
    """direction 键:方向状态现值三元组。
    ``locked`` = 锁定线槽非空;``comp`` = 现行方向阵容名(锁定线优先,未锁回落过渡配方;两键都空 = None);``candidates`` = 候选快照(线名元组现读,锁定后恒空集)。
    """
    view = session_scope.line_members_view(gs)
    comp = session_scope.direction_comp_of(gs)
    return {
        'locked': view.locked,
        'comp': comp.name if comp is not None else None,
        'candidates': list(state_of(gs).line_candidates),
    }


def _k_members_key(gs: GameState,
                   registry: DecisionV2Registry | None) -> tuple[list[str], dict]:
    """k_members + k_fallback 键:现行 K 名单与其供给来源标注;算法与备战帧(``entry.emit`` 顶段)同源同参。
    k_members = 统一线内名单(``sell_line_membership``)为空且意向载体在场时,走 ``cw_intention.k_empty_window_fallback`` 回退取成员集。
    ``k_fallback``:``hit`` = 回退是否产出成员;``band`` 非空 ⟺ 分支已运行、空串 ⟺ 未运行(带值 = cw_intention 分带 token);hit=False 且 band 非空 = 恒违例形态。
    """
    k_members = sorted(sell_line_membership(gs))
    fallback = {'hit': False, 'band': ''}
    if not k_members:
        ist = getattr(state_of(gs), 'v3_intention', None)
        if ist is not None:
            from sr_od.application.currency_war.kernel import cw_intention
            members, band = cw_intention.k_empty_window_fallback(
                gs, ist, session=gs, registry=registry)
            fallback = {'hit': bool(members), 'band': band}
            if members:
                k_members = sorted(members)
    return k_members, fallback


def _transition_candidates_key(gs: GameState) -> list[str]:
    """transition_candidates 键:过渡候选槽现值(条目名照录为 list;过渡锁定后随锁定条目域收窄,终局锁定清空)。"""
    return list(state_of(gs).transition_candidates)


def _member_rank_key(gs: GameState) -> dict[str, tuple[int, int]]:
    """member_rank 键:统一优先级档内序数表((层, 位次) 二元组)现值;与卖出评估器同一装配函数(``assemble_priority_context``)现算,禁复制装配逻辑。
    层取值:终局成员 = (0, 线内序数),过渡成员 = (1, 候选位次),重叠归终局;表外成员的判定端缺省 ``RANK_TRANSITION_BOTTOM`` 不在本表。
    ``deployed_names`` 空集与固定种子 rng = 占位参数(装配只读方向状态与知识卡,不消费部署名集与随机流);rng 传占位为绕开缺省读口 ``priority_rng_of`` 的写面。"""
    ctx = assemble_priority_context(
        gs, gs, deployed_names=frozenset(), rng=random.Random(0))
    return dict(ctx.member_rank)


def _pick_margin_key(result: object | None) -> dict | None:
    """pick_margin 键:投资两面选卡帧的次名分量(产物透传键);值源 = 决策入口返回动作实例的 ``margin`` 字段。
    非选卡帧(动作无该字段)与刷新建议帧/空候选帧 → None。"""
    return getattr(result, 'margin', None)


def _deploy_margin_key(gs: GameState) -> dict | None:
    """deploy_margin 键:部署定型次名分量(私有槽透传键);值源 = ``StrategyState.deploy_margin`` 槽现读。
    帧定界 = bridge 入口清 + 读后清 → 非部署帧读到恒空/None。"""
    return state_of(gs).deploy_margin


def build_decision_payload(gs: GameState,
                           registry: DecisionV2Registry | None,
                           result: object | None = None) -> dict:
    """mandate_v1 v1 决策载荷(调用契约见模块 docstring)。
    ``registry`` = 策略器实例注册表(K 空窗回退分支同参透传);``result`` = 决策入口返回值(pick_margin 载体,直调缺省 None = 该键恒 None)。
    """
    k_members, k_fallback = _k_members_key(gs, registry)
    return {
        'direction': _direction_key(gs),
        'k_members': k_members,
        'k_fallback': k_fallback,
        'transition_candidates': _transition_candidates_key(gs),
        'member_rank': _member_rank_key(gs),
        'pick_margin': _pick_margin_key(result),
        'deploy_margin': _deploy_margin_key(gs),
    }
