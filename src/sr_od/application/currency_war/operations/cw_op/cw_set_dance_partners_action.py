"""梦境交织共舞弹窗选舞伴确认链动作 op(:class:`CwActionSetDancePartnersOp` 单类文件)。

机械语义:按 ``param.slots`` 逐个点选尚未带「已选择」标记的候选(已带标记的
目标跳过不点,全部已带就只点确认)→ 按画面档「按钮-确认选择」中心机械确认 +
固定等待 → 自上报 ``report_action_set_dance_partners`` → 写回执 ``note_receipt``。
零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_set_dance_partners,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionSetDancePartnersParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

DREAM_DANCE_SCREEN: str = '货币战争-备战-梦境交织共舞'
SELECT_SETTLE_WAIT_S: float = 0.6
CONFIRM_SUCCESS_WAIT_S: float = 0.9


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionSetDancePartnersParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时不报,留给 run 入口。"""
    slots = [slot_int(slot, 'slots') for slot in action.slots]
    if len(slots) > 2:
        raise ValueError(
            f'[cw-dream] slots 超过 2 个(弹窗只选 2 名舞伴): slots={slots}')
    if slots != sorted(set(slots)):
        raise ValueError(f'[cw-dream] slots 须严格升序互不重复: slots={slots}')
    gs = game_state_from_ctx(ctx)
    opts = gs.dream_dance_opts.value if gs is not None else None
    if not opts:
        return
    for slot in slots:
        if not (1 <= slot <= len(opts)):
            raise ValueError(
                f'[cw-dream] slot 越界:slot={slot} len={len(opts)}')


class CwActionSetDancePartnersOp(CwOperation):
    """在梦境交织共舞弹窗选定舞伴并确认。
    起点:货币战争-备战-梦境交织共舞画面(调用前先调 analyze_screen 认出本画面);终点:确认
    点击已发出,结果由下一帧读屏确认。
    副作用:定下舞伴,不可逆。目标已带「已选择」标记时不点那张卡(再点可能反选),
    全部已带就只点确认。
    等待:每点一张卡后 0.6 秒,点确认后 0.9 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionSetDancePartnersParam``,可传字典
        ``{'slots': [1, 2], 'reason': ''}``;``slots`` = 要选的候选 1 基卡位列表,
        严格升序、互不重复,长度 0–2(长度 0 = 已选满,只确认)。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionSetDancePartnersParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionSetDancePartnersOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='set_dance_partners', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单 → 机械执行 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        param = self.param
        slots = list(param.slots)
        opts = gs.dream_dance_opts.value
        if not opts:
            log.error('[cw-dream] 梦境共舞候选名单未就绪(dream_dance_opts=%r)', opts)
            return self.round_fail('梦境共舞候选名单未就绪:先 analyze_screen 再动作', wait=0)
        to_click: list[int] = []
        names: list[str] = []
        for slot in slots:
            opt = opts[slot - 1]
            names.append(str(getattr(opt, 'name', '') or f'slot{slot}'))
            if not opt.selected:
                if cw_sim_ports.mechanical_io_allowed() and opt.xy is None:
                    raise AssertionError(
                        f'[cw-dream] 状态容器候选缺 xy:slot={slot} opt={opt!r}')
                to_click.append(slot)
        confirm_pt = area_center(self.ctx, '按钮-确认选择', DREAM_DANCE_SCREEN)
        if confirm_pt is None:
            raise AssertionError(
                f'[cw-dream] 画面档缺 area:按钮-确认选择({DREAM_DANCE_SCREEN})')
        if cw_sim_ports.mechanical_io_allowed():
            for slot in to_click:
                safe_click(self, Point(*opts[slot - 1].xy), tag='cw-dream')
                time.sleep(SELECT_SETTLE_WAIT_S)
        safe_click(self, confirm_pt, tag='cw-dream-confirm')
        time.sleep(CONFIRM_SUCCESS_WAIT_S)
        outcome = report_action_set_dance_partners(
            gs, param,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        detail = f'slots={slots} name={",".join(names)}' if names else 'slots=[]'
        note_receipt(self, param, detail=detail, screen=DREAM_DANCE_SCREEN)
        return self.round_success('舞伴点选确认已发', data=world_decl, wait=0)
