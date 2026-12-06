"""开书册卡动作 op(CwActionOpenBookcardOp):点完即弹出专家邀请函,本动作终结返回主循环,弹窗由外循环分发 CwScreenExpertInvite 选卡。
slot 必填 = 备战栏物理槽 1 基,MCP 直调传 {"slot": N},N = 当帧 extras bench.slots 中 kind='bookcard' 槽的下标 + 1;env 缺省 None = 缺省备战画面档,op 体零 env 消费;显式传 null = 构造 op 时抛 `ValueError`。
记账拒单(bookcard_slot_missing = 目标槽非 bookcard kind)如实进 round detail:拒单 = 点击已发生但腾位账未落,禁补点(补点会重复开卡),处置 = 重读板面按新状态重派。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.open_bookcard import (
    report_action_open_bookcard_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionOpenBookcardParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_slot,
    slot_int,
)
from sr_od.application.currency_war.prep_actions import row_area_centers
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


def _reject_caller_fixable(ctx: SrContext, action: CwActionOpenBookcardParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;点表为空时不报,留给 run 里的哨兵。"""
    if action.slot is None:
        raise ValueError(
            'CwActionOpenBookcardParam slot 必填(备战栏物理槽 1-9 基 1;'
            '直调按当帧 extras bench.slots kind=bookcard 槽的 slot 字段传;'
            'slot=None 现算语义已随参数面迁移批废除,现算归发出点 '
            'entry._consumable_open_action),零点击')
    slot = slot_int(action.slot, 'slot')
    pts = row_area_centers(ctx, '备战栏')
    if pts and not 1 <= slot <= len(pts):
        raise ValueError(
            f'CwActionOpenBookcardParam slot={slot} 越界'
            f'(1-{len(pts)};画面档={SCREEN_NAME})')
    reject_unknown_slot(game_state_from_ctx(ctx), 'bench', slot,
                        force=bool(getattr(action, 'force_unknown', False)))


class CwActionOpenBookcardOp(CwOperation):
    """开书册卡:点一下备战栏里的书册卡,弹出专家邀请函。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:点击已发出,专家
    邀请函弹窗出现,由下一帧读屏确认。
    副作用:用掉这张书册卡(点开即离席),不可逆。
    等待:点击后等 1.8 秒(弹窗动画);``env`` 不传(两参构造)。
    选专家另调 ``CwActionPickExpertInviteOp``。

    :param param: ``CwActionOpenBookcardParam``,可传字典 ``{'slot': 1}``;``slot`` = 书册卡所在
        的备战栏物理槽位,取值 1 到 9,越界时报错、零点击;取自最近一次读屏回执里备战栏清单
        (``bench.slots`` 中 kind='bookcard' 槽的 ``slot`` 字段),传错槽时点了不会开卡。
        目标格是未知格(对局状态里 ``kind='unknown'``)时,构造 op 就被拒绝,报错里写着
        「是未知格」;换一个格子,或等下一帧认出来再调。自己看过画面、确定这一格是什么的,
        参数里带 ``force_unknown=True`` 就照常执行、照常记账;卖出收入这类要知道角色是谁才记得上
        的账不记,以之后一次读屏为准,哪几笔没记写在运行结果的状态文案里。"""

    #: 终结动作(专家邀请函弹窗在场 = 新事实,返回主循环重新分发选卡)。
    terminal = True

    #: 终结等待 = 开卡动画等待,与 prep_actions.OVERLAY_ANIM_WAIT_S 保持一致。
    terminal_wait = 1.8

    def __init__(self, ctx: SrContext, param: CwActionOpenBookcardParam,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionOpenBookcardOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='open_bookcard', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """开书册卡:点表为空的哨兵 → 点槽中心 → 固定动画等待。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionOpenBookcardParam = self.param
        slot = int(action.slot)
        pts = row_area_centers(self.ctx, '备战栏')
        if not pts:
            raise AssertionError(
                f'画面档缺 area:备战栏-*({SCREEN_NAME}),零点击')
        # 点击点按名直查建档坐标(备战栏-{slot});area 缺档让它自然报错,不推算兜底。
        center = area_center(self.ctx, f'备战栏-{slot}')
        if cw_sim_ports.mechanical_io_allowed():
            # 实机才做机械点击与动画等待;sim 局跳过,不白睡。
            self.ctx.controller.mouse_move(center)   # 防吞点击(同开箱/采晶矿口径)
            self.ctx.controller.click(center)
            from sr_od.application.currency_war.prep_actions import (
                OVERLAY_ANIM_WAIT_S,
            )
            time.sleep(OVERLAY_ANIM_WAIT_S)
        detail = f'开书册卡槽{slot} ✓(发出即记账,落地归观察对账)'
        # 机械发出后自上报开卡腾位;实机端口未装时上报是 no-op。
        # 上报声明进 round data(journal 记账用)。
        outcome = report_action_open_bookcard_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        if not outcome.applied:
            # 拒单 = 点击已发生但腾位账未落;禁补点(补点会重复开卡)。
            # 处置:重读板面按新状态重派。
            detail += f'；记账拒单:{outcome.reason}(点击已发生,账未落)'
        detail = forced_unknown_status(action, detail, outcome.reason)
        log.info(f'[cw][bookcard] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail, data=world_decl)
