"""出战链前排补位(策略层部署计划的收尾步;落位决策权归策略层,见 deploy_plan 模块头)。

出战硬要求前排至少一个角色:前排全空时点「出战」被游戏拒绝(提示「前台区域无角色,
无法出战」)。本步接在统一部署搜索的差分动作之后,计划执行完前排仍全空就追加一步补位;
不选人,按槽位顺序取第一个能站前排的角色。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_exec_state import bench_slot_unit
from sr_od.application.currency_war.kernel.cw_vocab import CwActionMoveUnitParam
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState

_CW = CurrencyWarService()

#: 前排补位动作的 reason 标记(回执与对局状态里区分补位与常规部署)。
FRONT_FILLER_REASON: str = 'front_filler'


def _can_stand_front(unit) -> bool:
    """角色注册站位不是「只能站后排」(front / common 都能站前排);未登记名按不能处理。"""
    ch = _CW.get_char(getattr(unit, 'char_id', '') or '')
    return ch is not None and ch.position != 'back'


def front_filler_moves(gs: GameState, moves: list[CwActionMoveUnitParam],
                       ) -> list[CwActionMoveUnitParam]:
    """``moves`` 执行完以后前排仍全空 → 返回一步补位动作;否则返回空列表。

    补位来源按顺序:备战席里第一个能站前排的角色(团队规模没满时);规模已满或备战席
    没有 → 后排里第一个能站前排的角色。两边都没有 → 空列表(出战会被拒,交外循环治理)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        back_capacity_of,
        bench_view_slots_of,
        deployed_count_of,
        max_units_of,
        team_size_used_of,
    )
    view = gs.deployed.value
    front: list = list(view.front_slots or []) if view is not None else []
    back: list = list(view.back_slots or []) if view is not None else []
    bench: list = list(bench_view_slots_of(gs))
    rows = {'front': front, 'back': back, 'bench': bench}
    for mv in moves:
        src, dst = rows[mv.src_domain], rows[mv.dst_domain]
        if mv.src_slot - 1 >= len(src) or mv.dst_slot - 1 >= len(dst):
            continue
        src[mv.src_slot - 1], dst[mv.dst_slot - 1] = dst[mv.dst_slot - 1], src[mv.src_slot - 1]
    if any(u is not None for u in front):
        return []
    # 光环持有者的额外占用 = 现值占用数 − 现值单位数,计划执行后照算
    used_after = (team_size_used_of(gs) - deployed_count_of(gs)
                  + sum(u is not None for u in front) + sum(u is not None for u in back))
    back_n = back_capacity_of(gs)
    bench_pick = next((i + 1 for i, s in enumerate(bench)
                       if (u := bench_slot_unit(s)) is not None and _can_stand_front(u)), None)
    if bench_pick is not None and used_after < max_units_of(gs):
        return [CwActionMoveUnitParam(src_domain='bench', src_slot=bench_pick,
                                      dst_domain='front', dst_slot=1,
                                      reason=FRONT_FILLER_REASON, back_slot_count=back_n)]
    back_pick = next((i + 1 for i, u in enumerate(back)
                      if u is not None and _can_stand_front(u)), None)
    if back_pick is not None:
        return [CwActionMoveUnitParam(src_domain='back', src_slot=back_pick,
                                      dst_domain='front', dst_slot=1,
                                      reason=FRONT_FILLER_REASON, back_slot_count=back_n)]
    log.warning('[cw!][deploy] 前排全空且没有能站前排的角色可补位'
                '(备战席 %d 件、后排 %d 件、规模占用 %d/%d)→ 出战会被游戏拒绝',
                sum(bench_slot_unit(s) is not None for s in bench),
                sum(u is not None for u in back), used_after, max_units_of(gs))
    return []
