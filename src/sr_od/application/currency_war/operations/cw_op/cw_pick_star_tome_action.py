"""星徽秘典四选一选卡链动作 op(:class:`CwActionPickStarTomeOp` 单类文件)。

机械语义:按对局状态 ``star_tome_opts_xy`` 点卡即选(无确认钮)+ 固定等待 →
自上报 ``report_action_pick_star_tome_param`` → 写回执 ``note_receipt``。
零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_pick_star_tome_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickStarTomeParam,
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

STAR_TOME_SCREEN: str = '货币战争-星徽秘典弹窗'   # = cw_screen_bookcard.CwScreenBookcard.SCREEN_NAME(本层不依画面 op,字面量同值)


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionPickStarTomeParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    opts = gs.star_tome_opts.value if gs is not None else None
    if not opts:
        return
    slot = slot_int(action.slot, 'slot')
    if not (1 <= slot <= len(opts)):
        raise ValueError(
            f'[cw-pick-tome] 槽位越界:slot={slot}(可用值 1..{len(opts)})')
    reject_unknown_candidate(opts, '星徽秘典', slot,
                             force=bool(getattr(action, 'force_unknown', False)))


class CwActionPickStarTomeOp(CwOperation):
    """在星徽秘典弹窗点选一枚星徽(点卡即选,弹窗自己关闭)。
    起点:货币战争-星徽秘典弹窗画面(调用前先调 analyze_screen 认出本画面);终点:点卡
    已发出,结果由下一帧读屏确认。
    副作用:消耗被点开的典籍、选定一枚星徽,不可逆。
    等待:点卡后 1.0 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionPickStarTomeParam``,可传字典 ``{'slot': 1, 'reason': ''}``;
        ``slot`` = 候选卡 1 基卡位,取值 1 到候选张数。目标格认不出时手动局里构造即拒;
        自己看过画面、确认那张卡是什么的,带 ``force_unknown=True`` 放行(照常点卡,
        选了什么本来就不记账,回执里名字写 ``unknown``)。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickStarTomeParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickStarTomeOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_star_tome', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单与坐标 → 机械执行 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        slot = action.slot
        opts = gs.star_tome_opts.value
        if not opts:
            log.error('[cw-pick-tome] 星徽秘典候选名单未就绪(star_tome_opts=%r)', opts)
            return self.round_fail('星徽秘典候选名单未就绪:先 analyze_screen 再动作', wait=0)
        opt_name = str(opts[slot - 1])
        target_pt: Point | None = None
        if cw_sim_ports.mechanical_io_allowed():
            pts = gs.star_tome_opts_xy.value
            if pts is None:
                log.error('[cw-pick-tome] star_tome_opts_xy 坐标域未就绪')
                return self.round_fail('坐标未就绪，先 analyze_screen 再动作', wait=0)
            if not (1 <= slot <= len(pts)):
                raise AssertionError(
                    f'[cw-pick-tome] star_tome_opts_xy 越界:slot={slot} len={len(pts)}')
            xy = pts[slot - 1]
            if not (isinstance(xy, (tuple, list)) and len(xy) == 2
                    and isinstance(xy[0], int) and isinstance(xy[1], int)):
                raise AssertionError(
                    f'[cw-pick-tome] star_tome_opts_xy 元素非法:slot={slot} xy={xy!r}')
            target_pt = Point(xy[0], xy[1])
        if target_pt is not None:
            safe_click(self, target_pt, tag='cw-pick-tome')
        time.sleep(1.0)
        outcome = report_action_pick_star_tome_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        detail = forced_unknown_status(action, '星徽秘典选卡点击已发',
                                       repairs_by_read=False)
        note_receipt(self, action, detail=f'slot={slot} name={opt_name}',
                     screen=STAR_TOME_SCREEN)
        return self.round_success(detail, data=world_decl, wait=0)
