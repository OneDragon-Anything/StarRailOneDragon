"""刷新奇兽花园候选动作 op(:class:`CwActionRefreshChimera` 单类文件)。

机械语义:点之前先读对局状态里的刷新剩余次数——没读到(画面上没有刷新区,或者还没读过
这一屏)→ 带原因失败;读到了但已经没有剩余 → 构造 op 时抛 `ValueError`;两种都零点击、不写回执。通过后
点画面档「按钮-刷新」中心 + 固定等待 → 自上报 ``report_action_refresh_chimera_param``
(零字段写)→ 写回执 ``note_receipt``。点击坐标按画面档直算;零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_refresh_chimera_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionRefreshChimeraParam,
)
from sr_od.application.currency_war.obs.cw_chimera_select_obs import (
    CHIMERA_SELECT_SCREEN,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.context.sr_context import SrContext

#: 画面档里的刷新钮 area 名。
_REFRESH_AREA: str = '按钮-刷新'
#: 点击后的固定等待(候选卡换牌动画;零判效,换没换成看下一帧读屏)。
REFRESH_SETTLE_WAIT_S: float = 1.5
#: 对局状态里没有刷新剩余次数时的失败文案(画面上没有刷新区,或者还没读过这一屏)。
_REFRESH_LEFT_UNREAD_FAIL: str = (
    '刷新余量没读到:画面上没有刷新区,或者还没读屏(先 analyze_screen 再调)')


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionRefreshChimeraParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;刷新余量没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    left = gs.chimera_refresh_left.value if gs is not None else None
    if left is None:
        return
    if left <= 0:
        raise ValueError(
            f'[cw-refresh-chimera] 刷新次数已用完还调刷新(调用方 bug):left={left}')


class CwActionRefreshChimera(CwOperation):
    """刷新奇兽花园候选:点一下刷新钮,换一批候选奇美拉。
    起点:货币战争-备战-奇兽花园选择画面(调用前先调 analyze_screen 认出本画面,刷新剩余次数
    随之写入对局状态);终点:点击已发出,结果由下一帧读屏确认。
    副作用:消耗 1 次刷新机会,不可逆。
    等待:点击后 1.5 秒;``env`` 不传(两参构造)。

    :param param: ``CwActionRefreshChimeraParam``,可传字典 ``{'reason': '候选都不合适'}``
        (``reason`` 只进日志)。画面上没有刷新区、或还没读过这一屏时带原因失败;刷新次数
        已用完还调时报错并带原因。两种都零点击。
    """

    #: 刷新即终结(发出去就结束本次访问,回主循环重观察);等待已在 op 内睡完。
    terminal = True
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionRefreshChimeraParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionRefreshChimera',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='refresh_chimera', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点之前查刷新剩余次数 → 机械点击 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        # —— 点击之前的检查(只依赖对局状态与画面档;失败都在零点击时停下)——
        left = gs.chimera_refresh_left.value
        if left is None:
            # 对局状态没就绪:画面上没有刷新区(3 档面板),或者还没读过这一屏。
            log.error('[cw-refresh-chimera] 刷新剩余次数未就绪(refresh_left=None)')
            return self.round_fail(_REFRESH_LEFT_UNREAD_FAIL, wait=0)
        pt = area_center(self.ctx, _REFRESH_AREA, CHIMERA_SELECT_SCREEN)
        if pt is None:
            raise AssertionError(
                f'画面档缺 area:{_REFRESH_AREA}({CHIMERA_SELECT_SCREEN}),零点击')
        # —— 机械执行(模拟局没有这一屏,点击段跳过)——
        safe_click(self, pt, tag='cw-refresh-chimera')
        time.sleep(REFRESH_SETTLE_WAIT_S)
        outcome = report_action_refresh_chimera_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        # 回执写刷新前的剩余次数(刷新后的次数看下一帧读屏)。
        detail = f'刷新奇美拉候选(刷新前剩余 {left} 次)'
        log.info('[cw-refresh-chimera] %s reason=%s', detail, action.reason)
        note_receipt(self, action, detail=detail, screen=CHIMERA_SELECT_SCREEN)
        return self.round_success(detail, data=outcome.world_decl, wait=0)
