"""专家邀请函选卡链动作 op(:class:`CwActionPickExpertInviteOp` 单类
文件,一 op 一文件 = op-layer.md :48;族契约与共享 env 见
``cw_overlay_pick_env``)。

机械语义:点选(点击点 = 状态容器 ``expert_invite.card_points[slot - 1]`` ∨
``cash_point``(slot=0;词表特形显式分支),op-layer.md §1.1 :35 坐标
单一真相源 = 观察上报)+ 弹窗关闭动画固定等待,无确认钮;机械链发出后
直调自上报唯一入口 ``report_action_pick_expert_invite_param``。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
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
from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
    OverlayPickExecEnv,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext


class CwActionPickExpertInviteOp(CwOperation):
    """专家邀请函选卡链(统一 pick-op 分发并入;点卡即选,无确认钮)。
    起点:货币战争-专家邀请函画面(动作执行时);终点:点选一张卡(即选即定);动作已发出并上报逻辑态,停留原画面(判效归下一帧观察)。

    点选(点击点 = 状态容器 ``expert_invite.card_points[slot - 1]`` ∨ ``cash_point``
    (slot=0;观察上报写入,op-layer.md §1.1 :35),动作 op 按 1 基槽位自取,
    缺席/越界 = 守卫断言)→ 弹窗关闭动画固定等待。``chosen_expert``/
    ConfirmExpertCash 到账登记留在画面 op 落地复查出口(动作事实边界),
    本 op 零状态容器写。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickExpertInviteParam,
                 env: OverlayPickExecEnv):
        CwOperation.__init__(self, ctx, op_name='CwActionPickExpertInviteOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='pick_expert_invite', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """机械执行(点选 + 弹窗关闭动画等待;轮次结果经旁路回传)。"""
        action = self.param
        env = self.env
        op = env.op
        # 点击点 = 观察上报状态容器(op-layer.md §1.1 :35 坐标单一真相源);
        # 禁回退 env.target、禁 area_center 二次现取(均 = 第二坐标源)。
        # 缺席/越界 = 守卫断言 AssertionError 响亮暴露零点击(防 bug 路栏,
        # 非控制流;直构动作 op 的测试语境 = 显式注入坐标域,缺席即炸 =
        # 防线非缺陷)。
        gs = game_state_from_ctx(self.ctx)
        payload = None if gs is None else gs.expert_invite.value
        if payload is None:
            raise AssertionError(
                'expert_invite 坐标域缺席(观察上报欠供,禁现算回退)')
        # slot=0 = 词表特形(现金为王):显式分支 = 词表语义消费,非值域改写。
        if action.slot == 0:
            if payload.cash_point is None:
                raise AssertionError(
                    'cash_point 缺席(观察上报欠供,禁现算回退)')
            pt = Point(*payload.cash_point)
        else:
            if payload.card_points is None or len(payload.card_points) != 4 \
                    or not (1 <= action.slot <= len(payload.card_points)):
                raise AssertionError(
                    f'card_points 缺席/槽位越界(观察上报欠供,禁现算回退): '
                    f'slot={action.slot} pts={payload.card_points!r}')
            pt = Point(*payload.card_points[action.slot - 1])
        if cw_sim_ports.mechanical_io_allowed():
            op.ctx.controller.mouse_move(pt)
            op.ctx.controller.click(pt)
        # else sim:机械执行分支静默成功(直连旁路 port 检查,sim-design.md §6.5)
        time.sleep(1.2)   # 选卡 → 弹窗关闭动画窗
        # 自上报(机械链发出后;零写,契约面统一)。上报后一行声明喂入
        # (动作后果声明化喂入契约 = design.md §2.2 契约 3;实机端口未装
        # = no-op,sim 装配后驱动后端纯转移分支结束本次访问);round data 携带
        # 声明(journal 记账面)。
        world_decl = None
        if gs is not None:
            outcome = report_action_pick_expert_invite_param(
                gs, action,
                ChannelSig(family='logic_action',
                           actor=type(self).__name__, mode='compute'))
            world_decl = outcome.world_decl
            cw_sim_ports.declare_world(world_decl)
        return self.round_success('邀请函选卡点击已发(结果经旁路回传)',
                                  data=world_decl)
