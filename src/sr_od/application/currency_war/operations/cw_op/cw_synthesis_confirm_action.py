"""确认合成动作 op:按坐标点一次合成确认浮层上的 ✓。浮层是备战画面的子态(不是独立画面),
按钮中心来自状态容器 ``synthesis_overlay`` 字段,策略器据此发出本动作。
零读屏、零验证、零重试:点击落没落地由下一帧观察判定(没生效时下一帧仍读到浮层,会再进一次本动作)。
机械执行后直调上报(零写:状态容器不写任何字段,库存真值归下一帧观察),再写回执。
终结动作:点完返回主循环重新观察——浮层收起后的备战画面要全量重读。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_synthesis_confirm_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import CwActionSynthesisConfirmParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv

#: op 内等待(秒):浮层收起动画。点完到确认消失实测约 3 秒,另留 1 秒余量——等得太短,
#: 收起动画中段的下一帧会再点一次。也是点击生效所需的光标驻留窗:期间光标必须留在
#: ✓ 上,点完立刻挪走(秒级内)这次点击会被游戏吞掉(实机对照手动点击光标不动)。
COLLAPSE_WAIT_S: float = 3.0

#: 画面尺寸(点击坐标守卫的上界;项目运行基准 1080p)。
_SCREEN_WIDTH: int = 1920
_SCREEN_HEIGHT: int = 1080

_OP_NAME: str = 'CwActionSynthesisConfirmOp'


def _reject_caller_fixable(action: CwActionSynthesisConfirmParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError。"""
    cx, cy = int(action.cx), int(action.cy)
    if not (0 <= cx < _SCREEN_WIDTH and 0 <= cy < _SCREEN_HEIGHT):
        raise ValueError(
            f'CwActionSynthesisConfirmParam 坐标越界({cx},{cy});'
            f'画面 0-{_SCREEN_WIDTH - 1} × 0-{_SCREEN_HEIGHT - 1},零点击')


class CwActionSynthesisConfirmOp(CwOperation):
    """确认一次装备合成:点掉备战画面上的合成确认浮层,合成产物入库。
    起点:货币战争-备战画面,合成确认浮层在场;终点:仍在备战画面,浮层收起。
    副作用:消耗两件合成材料,产物入库,不可逆。
    等待:点击后等 3 秒(浮层收起动画);``env`` 不传(两参构造)。

    :param param: ``CwActionSynthesisConfirmParam``,可传字典 ``{'cx': 1821, 'cy': 325}``;
        ``cx`` / ``cy`` = 浮层上 ✓ 按钮中心的 1080p 画面坐标,取自最近一次读屏回执里的
        ``synthesis_overlay.ok_xy``。"""

    #: 终结动作(浮层收起后的备战画面要全量重读,返回主循环)。
    terminal = True

    #: 终结口等待(秒):访问结束后的余量,加在 op 内等待之后。
    terminal_wait = 1.0

    def __init__(self, ctx: SrContext, param: CwActionSynthesisConfirmParam,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(param)
        CwOperation.__init__(self, ctx, op_name=_OP_NAME,
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='synthesis_confirm', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """确认合成:点 ✓ 一次 → 光标留在按钮上等浮层收起 → 移到装备栏外 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionSynthesisConfirmParam = self.param
        cx, cy = int(action.cx), int(action.cy)
        target = Point(cx, cy)
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(target)  # 防吞点击
            self.ctx.controller.click(target)
            # 先等满收起等待再挪光标:点完立刻挪走(旧 0.1 秒口径)这次点击会被游戏
            # 吞掉(实机对照手动点击光标不动)。park_cursor 仍要挪:✓ 中心正对着装备栏
            # 右列下一行的格子,浮层收起后悬停会弹出装备详情浮窗,框架接不住。
            time.sleep(COLLAPSE_WAIT_S)
            self.park_cursor(before_wait=0.0, after_wait=0.1)
        # else sim:机械分支静默跳过(sim 不呈现这个浮层),自上报照走。
        outcome = report_action_synthesis_confirm_param(
            gs, action,
            ChannelSig(family='logic_action', actor=type(self).__name__,
                       mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        detail = f'确认合成:已点 ✓({cx},{cy})'
        log.info('[cw][synthesis] %s', detail)
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail, data=world_decl)
