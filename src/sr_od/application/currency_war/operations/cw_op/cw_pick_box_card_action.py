"""武装箱四选一选卡链动作 op(:class:`CwActionPickBoxCardOp` 单类文件)。

机械语义:按对局状态 ``box_card_names_xy`` 点卡即选(无确认钮)+ 动画固定等待 →
自上报 ``report_action_pick_box_card_param`` → 写回执 ``note_receipt``。
零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_pick_box_card_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickBoxCardParam,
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

BOX_CARD_SCREEN: str = '货币战争-备战-武装箱选择'   # = cw_screen_box_pick.CwScreenBoxPick.SCREEN_NAME(本层不依画面 op,字面量同值)


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionPickBoxCardParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    opts = gs.box_card_names.value if gs is not None else None
    if not opts:
        return
    slot = slot_int(action.slot, 'slot')
    if not (1 <= slot <= len(opts)):
        raise ValueError(
            f'[cw-pick-box] 槽位越界:slot={slot}(可用值 1..{len(opts)})')
    reject_unknown_candidate(opts, '武装箱', slot,
                             force=bool(getattr(action, 'force_unknown', False)))


class CwActionPickBoxCardOp(CwOperation):
    """在武装箱选择弹窗点选一张卡(点卡即选,弹窗自己关闭)。
    起点:货币战争-备战-武装箱选择画面(调用前先调 analyze_screen 认出本画面);终点:点卡
    已发出,结果由下一帧读屏确认。
    副作用:消耗被点开的武装箱、选定一张卡,不可逆。
    等待:点卡后 1.8 秒(等弹窗动画走完);``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionPickBoxCardParam``,可传字典 ``{'slot': 1, 'reason': ''}``;
        ``slot`` = 候选卡 1 基卡位,取值 1 到候选张数。目标格认不出时手动局里构造即拒;
        自己看过画面、确认那张卡是什么的,带 ``force_unknown=True`` 放行(照常点卡,
        选了什么本来就不记账,回执里名字写 ``unknown``)。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickBoxCardParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickBoxCardOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_box_card', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单与坐标 → 机械执行 → 上报 → 写回执。"""
        from sr_od.application.currency_war.prep_actions import (
            OVERLAY_ANIM_WAIT_S,
        )
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        slot = action.slot
        opts = gs.box_card_names.value
        if not opts:
            log.error('[cw-pick-box] 武装箱候选名单未就绪(box_card_names=%r)', opts)
            return self.round_fail('武装箱候选名单未就绪:先 analyze_screen 再动作', wait=0)
        opt_name = str(opts[slot - 1])
        target_pt: Point | None = None
        if cw_sim_ports.mechanical_io_allowed():
            pts = gs.box_card_names_xy.value
            if pts is None:
                log.error('[cw-pick-box] box_card_names_xy 坐标域未就绪')
                return self.round_fail('坐标未就绪，先 analyze_screen 再动作', wait=0)
            if not (1 <= slot <= len(pts)):
                raise AssertionError(
                    f'[cw-pick-box] box_card_names_xy 越界:slot={slot} len={len(pts)}')
            xy = pts[slot - 1]
            if not (isinstance(xy, (tuple, list)) and len(xy) == 2
                    and isinstance(xy[0], int) and isinstance(xy[1], int)):
                raise AssertionError(
                    f'[cw-pick-box] box_card_names_xy 元素非法:slot={slot} xy={xy!r}')
            target_pt = Point(xy[0], xy[1])
        if target_pt is not None:
            safe_click(self, target_pt, tag='cw-pick-box')
        time.sleep(OVERLAY_ANIM_WAIT_S)
        outcome = report_action_pick_box_card_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        detail = forced_unknown_status(action, '武装箱选卡点击已发',
                                       repairs_by_read=False)
        note_receipt(self, action, detail=f'slot={slot} name={opt_name}',
                     screen=BOX_CARD_SCREEN)
        return self.round_success(detail, data=world_decl, wait=0)
