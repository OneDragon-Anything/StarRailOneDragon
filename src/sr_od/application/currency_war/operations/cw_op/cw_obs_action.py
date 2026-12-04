"""环内重观察动作 op:宿主画面 op 观察链重跑 + 漏斗直写状态容器,决策环原地续跑(不返回主循环)。
与观察 node 的分界:观察 node = 访问入口全段;本 op = 访问内最小重观察(仅 heavy 漏斗直写)。
事件 overlay 在场 = 抛 CwObsOverlayBail 返回主循环重新分发(捕获点 = cw_screen_prep.act)。
决策环内仅策略显式发出 CwActionObs 才触发读屏,其余路径仍零读屏。非终结。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_obs_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    OBS_SCOPES,
    CwActionObsParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


class CwObsOverlayBail(RuntimeError):
    """环内重观察发现事件 overlay → 返回主循环重新分发的控制流异常。

    抛出点 = :class:`CwActionObsOp` 执行体(重观察回执 event_overlay
    非空);捕获点 = ``cw_screen_prep.act`` 决策循环(结束本次访问语义与观察 node
    的 overlay 早退一致:无计数,round_success 交外环)。"""
    def __init__(self, overlay_tag: str) -> None:
        RuntimeError.__init__(self, f'重观察见事件overlay({overlay_tag})')
        self.overlay_tag = overlay_tag


class CwActionObsOp(CwOperation):
    """环内重观察:让宿主画面 op 把当前画面重新读一遍,对局状态按新读数更新。
    起点:货币战争对局内任意画面(bot 的备战决策环里由策略器发出);终点:仍在原画面,对局
    状态已按新读数更新。重新读屏时发现事件浮层在场,就中断决策环、交回主循环重新识别画面。
    等待:无固定等待(读屏本身的耗时)。
    非 MCP 传参单元,仅限代码内调用:``env`` 必须带宿主画面 op(现役唯一宿主 = 备战画面
    op),直接调用时没有宿主可读屏。

    :param param: ``CwActionObsParam``,``scope`` = 'in_place'(环内重观察)或 'outer_loop'
        (返回主循环重新观察;由备战画面 op 的决策环在执行之前拦下,不到本 op);``reason``
        (可省)只进记录。
    :param env: 备战域执行环境(必传;``env.op`` 提供重观察链)。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionObsParam,
                 env: PrepExecEnv):
        CwOperation.__init__(self, ctx, op_name='CwActionObsOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='reobserve', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """重观察执行体:宿主重观察(漏斗直写状态容器)→ 自上报 → overlay 在场 = bail 返回主循环。
        env.op 必须提供 reobserve_in_visit(现役唯一宿主 = CwScreenPrep);缺席 = 无能力域发出,断言响亮暴露。
        """
        if self.param.scope not in OBS_SCOPES:
            # scope 闭集校验(值域 = cw_vocab.OBS_SCOPES);outer_loop 在决策循环入口已拦截,到不了本 op
            # ——此处拦的是派发路径的拼错值
            raise AssertionError(
                f'CwActionObsParam scope={self.param.scope!r} 非法'
                f'(值域闭集 OBS_SCOPES)')
        host = self.env.op
        reobserve = getattr(host, 'reobserve_in_visit', None)
        if not callable(reobserve):
            raise AssertionError(
                f'[cw-action][obs] 发射域无重观察能力:env.op='
                f'{type(host).__name__} 未接入调用 reobserve_in_visit'
                '(CwActionObs 现役只在备战决策环可用;非法发射 = 策略器 '
                'bug,响亮暴露)')
        obs = reobserve()
        # —— 自上报(机械执行后;零写族:状态容器更新通道 = 观察漏斗本体)——
        gs = game_state_from_ctx(self.ctx)
        if gs is not None:
            report_action_obs_param(
                gs, self.param,
                ChannelSig(family='logic_action',
                           actor=type(self).__name__, mode='compute'))
        if obs.event_overlay is not None:
            # 画面路由归外循环:overlay 在场环内不消化,返回主循环重新分发
            #(观察 node 同语义早退;不计数)。
            raise CwObsOverlayBail(obs.event_overlay)
        detail = ('环内重观察完成(漏斗直写状态容器;决策环原地续跑,'
                  f'shop_open={obs.shop_open})')
        log.info(f'[cw][obs] {detail}')
        return self.round_success(detail)
