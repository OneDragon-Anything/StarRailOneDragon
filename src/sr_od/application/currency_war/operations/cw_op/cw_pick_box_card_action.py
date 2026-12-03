"""武装箱四选一选卡链动作 op(:class:`CwActionPickBoxCardOp` 单类
文件,一 op 一文件 = op-layer.md :48;族契约与共享 env 见
``cw_overlay_pick_env``)。

机械语义:点卡选中即确认(单步,无确认钮)+ overlay 动画固定等待;
机械链发出后直调自上报唯一入口 ``report_action_pick_box_card_param``。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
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
from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
    OverlayPickExecEnv,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext


class CwActionPickBoxCardOp(CwOperation):
    """武装箱四选一选卡链(统一 pick-op 分发并入;点卡选中即确认,单步)。
    起点:货币战争-武装箱四选一画面(动作执行时);终点:点选一张卡(选中即确认);动作已发出并上报逻辑态,停留原画面(判效归下一帧观察)。

    点卡(mouse_move+click;点击点 = 状态容器 ``box_card_names_xy[idx]``——
    观察期按避让几何(卡名带下方 y,避「查看详情」按钮)解出上报,
    op-layer.md §1.1 :35,动作 op 自取,缺席/越界 = 守卫断言)→ overlay
    动画固定等待(``_OVERLAY_ANIM_WAIT_S``,与开箱结束本次访问等待同源)。
    选卡即终结 = 画面 op 派发后 round_success 结束本次访问(落地归下一帧观察);
    本 op 零 chosen 写端;机械面零状态容器写,自上报 = 选卡即离席清槽(消费
    box_card 登记取被点开槽 logic 清;溢出告警在场实机口径不写让实读承接、
    sim 口径写 empty)。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickBoxCardParam,
                 env: OverlayPickExecEnv):
        CwOperation.__init__(self, ctx, op_name='CwActionPickBoxCardOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='pick_box_card', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """机械执行(点卡选中即确认 + 动画等待;轮次结果经旁路回传)。"""
        from sr_od.application.currency_war.prep_actions import (
            _OVERLAY_ANIM_WAIT_S,
        )
        action = self.param
        env = self.env
        op = env.op
        # 点击点 = 观察上报状态容器(op-layer.md §1.1 :35 坐标单一真相源);
        # 禁回退 env.target、禁坐标现组装(均 = 第二坐标源)。缺席/越界 =
        # 守卫断言响亮暴露零点击(防 bug 路栏,非控制流;直构动作 op 的
        # 测试语境 = 显式注入坐标域,缺席即炸 = 防线非缺陷)。
        gs = game_state_from_ctx(self.ctx)
        pts = None if gs is None else gs.box_card_names_xy.value
        if pts is None or not (1 <= self.param.slot <= len(pts)):
            raise AssertionError(
                f'box_card_names_xy 坐标域缺席/槽位越界(观察上报欠供,'
                f'禁现算回退): slot={self.param.slot} pts={pts!r}')
        pt = Point(*pts[self.param.slot - 1])
        if cw_sim_ports.mechanical_io_allowed():
            op.ctx.controller.mouse_move(pt)
            op.ctx.controller.click(pt)
        # else sim:机械执行分支静默成功(直连旁路 port 检查,sim-design.md §6.5)
        # 固定动画等待(来源写死 = 现役 overlay 动画等待常量)。
        time.sleep(_OVERLAY_ANIM_WAIT_S)
        # 自上报(机械链发出后;上报选卡即离席清槽——消费登记槽 logic 清
        # 被点开槽,溢出告警在场实机口径不写让实读承接、sim 口径写 empty)。
        # 上报后一行声明喂入(动作后果声明化喂入契约 = design.md §2.2 契约 3;
        # 实机端口未装 = no-op,sim 装配后驱动后端 pick_box_card 入栏+结束
        # 本次访问);round data 携带声明(journal 记账面)。
        world_decl = None
        if gs is not None:
            outcome = report_action_pick_box_card_param(
                gs, action,
                ChannelSig(family='logic_action',
                           actor=type(self).__name__, mode='compute'))
            world_decl = outcome.world_decl
            cw_sim_ports.declare_world(world_decl)
        return self.round_success('武装箱选卡点击已发(结果经旁路回传)',
                                  data=world_decl)
