"""专家邀请函选卡链动作 op(:class:`CwActionPickExpertInviteOp` 单类文件)。

机械语义:按对局状态 ``expert_invite`` 点选(``slot=0`` 读 ``cash_point``,
``slot=1..4`` 读 ``card_points[slot - 1]``)+ 弹窗关闭动画固定等待,无确认钮 →
自上报 ``report_action_pick_expert_invite_param`` → 写回执 ``note_receipt``。
零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_pick_expert_invite_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickExpertInviteParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_candidate,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

EXPERT_INVITE_SCREEN: str = '货币战争-备战-专家邀请函'   # = cw_screen_expert_invite.INVITE_SCREEN(本层不依画面 op,字面量同值)


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionPickExpertInviteParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;弹窗名单没读到时不报,留给 run 入口。"""
    slot = slot_int(action.slot, 'slot')
    if slot != 0 and not (1 <= slot <= 4):
        raise ValueError(f'[cw-pick-expert] 槽位越界:slot={slot}(可用值 0 或 1..4)')
    if slot == 0:
        return
    gs = game_state_from_ctx(ctx)
    payload = gs.expert_invite.value if gs is not None else None
    if payload is None:
        return
    reject_unknown_candidate(payload, '专家邀请函', slot,
                             force=bool(getattr(action, 'force_unknown', False)))


class CwActionPickExpertInviteOp(CwOperation):
    """在专家邀请函弹窗点选一张卡或现金为王(点选即定,弹窗自己关闭)。
    起点:货币战争-备战-专家邀请函画面(调用前先调 analyze_screen 认出本画面);终点:点选
    已发出,结果由下一帧读屏确认。
    副作用:用掉这封专家邀请函,不可逆——选卡 = 邀请该羁绊的专家,选现金为王 = 不邀请
    专家、改拿金币。
    等待:点选后 1.2 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionPickExpertInviteParam``,可传字典 ``{'slot': 1, 'reason': ''}``;
        ``slot`` 取值 0 或 1–4(0 = 现金为王,1–4 = 候选卡 1 基卡位)。目标卡的羁绊没读出
        (认不出)时手动局里构造即拒;自己看过画面、确认那张卡是什么的,带
        ``force_unknown=True`` 放行(照常点卡)。``slot=0``(现金为王)不涉及。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickExpertInviteParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickExpertInviteOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_expert_invite', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单与坐标 → 机械执行 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        slot = action.slot
        payload = gs.expert_invite.value
        if payload is None:
            log.error('[cw-pick-expert] 专家邀请函候选未就绪(expert_invite=None)')
            return self.round_fail('专家邀请函候选未就绪:先 analyze_screen 再动作', wait=0)
        if slot == 0:
            opt_name = '现金为王'
        else:
            # 卡的羁绊原文是回执里的名字;羁绊漏读(None)时卡位仍可点,名字退成槽号。
            bonds = payload.card_bonds
            bond = bonds[slot - 1] if slot <= len(bonds) else None
            opt_name = str(bond) if bond else f'slot{slot}'
        target_pt: Point | None = None
        if cw_sim_ports.mechanical_io_allowed():
            if slot == 0:
                xy = payload.cash_point
                if xy is None:
                    log.error('[cw-pick-expert] cash_point 坐标未就绪')
                    return self.round_fail('坐标未就绪，先 analyze_screen 再动作', wait=0)
            else:
                pts = payload.card_points
                if pts is None:
                    log.error('[cw-pick-expert] card_points 坐标未就绪')
                    return self.round_fail('坐标未就绪，先 analyze_screen 再动作', wait=0)
                if len(pts) != 4 or not (1 <= slot <= len(pts)):
                    raise AssertionError(
                        f'[cw-pick-expert] card_points 越界:slot={slot} pts={pts!r}')
                xy = pts[slot - 1]
            if not (isinstance(xy, (tuple, list)) and len(xy) == 2
                    and isinstance(xy[0], int) and isinstance(xy[1], int)):
                raise AssertionError(
                    f'[cw-pick-expert] 坐标元素非法:slot={slot} xy={xy!r}')
            target_pt = Point(xy[0], xy[1])
        if target_pt is not None:
            safe_click(self, target_pt, tag='cw-pick-expert')
        time.sleep(1.2)
        outcome = report_action_pick_expert_invite_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        note_receipt(self, action, detail=f'slot={slot} name={opt_name}',
                     screen=EXPERT_INVITE_SCREEN)
        return self.round_success(forced_unknown_status(
            action, '邀请函选卡点击已发', repairs_by_read=False),
            data=world_decl, wait=0)
