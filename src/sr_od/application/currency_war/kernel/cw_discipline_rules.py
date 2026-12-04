"""决策纪律判据族:位面末战判定 plane_last_battle(ALL IN 豁免窗与终局 ALL IN 判定共用)+ 决策 hp 可信位委托 hp_decision_trusted。"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )

# ===== 位面末战判定与 hp 政策层读口委托 =====
# hp 可信位统一走 cw_hp_policy.hp_decision_trusted_of,决策分支禁旁路直读 gs.hp/state.hp。

from sr_od.application.currency_war.kernel.cw_hp_policy import (  # noqa: E402
    hp_decision_trusted_of,
)
from sr_od.application.currency_war.kernel.cw_plane_table import (  # noqa: E402
    nodes_of_plane,
)


def hp_decision_trusted(frame: GameState) -> bool:
    """hp 决策可信位:委托 cw_hp_policy.hp_decision_trusted_of,gs.hp.source ∈ ('observation', 'carried') 为可信。
    prior/logic 支两位皆 False 不评估,carried 沿用帧放行;禁再手写双位判定,新增 hp 守卫消费点一律走本 helper 或政策层读口。
    """
    return hp_decision_trusted_of(frame)


# p1_crisis_band(P1 ≈22 血危局带判据)不设:发展为主,不做低血补救。
# 濒死带观测谓词 = statefn/predicates.p1_blood_floor,不在本模块设第二份。
def plane_last_battle(gs: GameState,
                      session: StrategySession | None) -> bool:
    """位面末最后一战:当前节点 = boss 且轮次 = 位面节点数(真值源 nodes_of_plane)。
    节点类型/轮次经状态容器读口(node_kind_of/round_num_of),kind 空串 = 未识别忠实镜像。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        node_kind_of,
        round_num_of,
    )
    node = node_kind_of(gs) or ''
    return node in ('boss',) and round_num_of(gs) >= nodes_of_plane(session)

