"""开简易武装箱动作 op(CwActionOpenBoxOp):点完「开启」即返回主循环,武装箱选择画面由外循环分发独立画面 op 选卡。
slot 必填 = 备战栏物理槽 1 基,MCP 直调传 {"slot": N},N 双口径任一:当帧 extras bench.slots 中 kind='supply_box' 槽的下标 + 1,或当帧 extras armory_boxes 元素的 slot 字段直接传(无需 +1);env 缺省 None = 缺省备战画面档,op 体零 env 消费;显式传 null = 构造 op 时抛 `ValueError`。
零拒单出口(无 slot 校验):直调错传 slot 的后果 = 点错槽开启失败,外循环按实读重派,非静默错账。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_open_box_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionOpenBoxParam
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


def _reject_caller_fixable(ctx: SrContext, action: CwActionOpenBoxParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;点表为空时不报,留给 run 里的哨兵。"""
    if action.slot is None:
        raise ValueError(
            'CwActionOpenBoxParam slot 必填(备战栏物理槽 1-9 基 1;'
            '直调按当帧 extras bench.slots kind=supply_box 槽的 slot 字段 或 '
            'extras.armory_boxes 元素 slot 字段直传;slot=None 现算语义'
            '已随参数面迁移批废除,现算归发出点 '
            'entry._consumable_open_action),零点击')
    slot = slot_int(action.slot, 'slot')
    pts = row_area_centers(ctx, '备战栏')
    if pts and not 1 <= slot <= len(pts):
        raise ValueError(
            f'CwActionOpenBoxParam slot={slot} 越界'
            f'(1-{len(pts)};画面档={SCREEN_NAME})')
    reject_unknown_slot(game_state_from_ctx(ctx), 'bench', slot,
                        force=bool(getattr(action, 'force_unknown', False)))


class CwActionOpenBoxOp(CwOperation):
    """开简易武装箱:点一下备战栏里简易武装箱的开启钮,弹出武装箱选择画面。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:点击已发出,武装箱
    选择画面出现,由下一帧读屏确认。
    副作用:简易武装箱在选完卡后离席,不可逆。
    等待:点击后等 1.8 秒(选择画面弹出动画);``env`` 不传(两参构造)。
    选卡另调 ``CwActionPickBoxCardOp``。

    :param param: ``CwActionOpenBoxParam``,可传字典 ``{'slot': 1}``;``slot`` = 简易武装箱所在
        的备战栏物理槽位,取值 1 到 9,越界时报错、零点击;取自最近一次读屏回执里备战栏清单
        (``bench.slots`` 中 kind='supply_box' 槽的 ``slot`` 字段),传错槽时点了不会开箱。
        目标格是未知格(对局状态里 ``kind='unknown'``)时,构造 op 就被拒绝,报错里写着
        「是未知格」;换一个格子,或等下一帧认出来再调。自己看过画面、确定这一格是什么的,
        参数里带 ``force_unknown=True`` 就照常执行、照常记账;卖出收入这类要知道角色是谁才记得上
        的账不记,以之后一次读屏为准,哪几笔没记写在运行结果的状态文案里。"""

    #: 终结动作(开箱即引入新事实,返回主循环分发选卡)。
    terminal = True

    #: 返回等待 = 开箱动画等待,与 prep_actions.OVERLAY_ANIM_WAIT_S 保持一致。
    terminal_wait = 1.8

    def __init__(self, ctx: SrContext, param: CwActionOpenBoxParam,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionOpenBoxOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='open_box', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """开简易武装箱:点表为空的哨兵 → 点开启钮 → 固定动画等待。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionOpenBoxParam = self.param
        slot = int(action.slot)
        pts = row_area_centers(self.ctx, '备战栏')
        if not pts:
            raise AssertionError(
                f'画面档缺 area:备战栏-*({SCREEN_NAME}),零点击')
        # 点击点 = 「武装箱开启位-{slot}」开启按钮区,与备战栏-{slot} 槽位是两族 area
        # (箱体占槽、开启钮独立布局);area 缺档让它自然报错,不推算兜底。
        open_point = area_center(self.ctx, f'武装箱开启位-{slot}')
        if cw_sim_ports.mechanical_io_allowed():
            # 实机才做机械点击与动画等待;sim 局跳过,不白睡。
            self.ctx.controller.mouse_move(open_point)   # 防吞点击
            self.ctx.controller.click(open_point)
            from sr_od.application.currency_war.prep_actions import (
                OVERLAY_ANIM_WAIT_S,
            )
            time.sleep(OVERLAY_ANIM_WAIT_S)
        detail = (f'开箱槽{slot} ✓(发出即上报:零写族+登记携槽+声明携槽,'
                  '落地归观察对账)')
        # 机械发出后自上报:box_card 登记携被点开槽 + 底层屏声明 open_box;状态容器零写
        # (弹窗期箱在席,离席归选卡上报清槽)。实机端口未装 = no-op;零拒单段(恒 applied=True)。
        outcome = report_action_open_box_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        detail = forced_unknown_status(action, detail, outcome.reason)
        log.info(f'[cw][box] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail, data=world_decl)
