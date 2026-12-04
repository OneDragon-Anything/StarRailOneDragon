"""环内重观察动作 op(CwActionObsOp):策略发出 :class:`CwActionObsParam`
→ 宿主画面 op 观察链重跑 + 漏斗直写状态容器(= 重新观察上报),决策环原地
续跑(不返回主循环)。

与观察 node 的分界:观察 node = 访问入口全段(清场/开商店收起/中断恢复补采/
纯观察审计族);本 op = 访问内最小重观察(仅 heavy 漏斗直写),入口专属
段不在适用范围。帧代次 'full' 标注归决策循环写点(与逐动作 'none' 标注同点
分派,帧代次写点单处)。

事件 overlay 在场 = 抛 :class:`CwObsOverlayBail` 返回主循环重新分发
(画面识别与路由归外循环,环内不消化 overlay;捕获点 =
``cw_screen_prep.act``,控制流异常先例 = StopBrakeShortCircuit)。

⚠️ 读屏点规范的已登记例外:op-layer §1.1「显式读屏只在观察 node」自本 op
起增设动作通道例外——决策环内仅策略显式发出 CwActionObs 才触发读屏,
其余路径仍零读屏(循环内零读屏不变量改述见 skills/sr-od-dev-currency-war/references/flow/action-op.md §1)。
非终结。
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
        """重观察执行体:宿主重观察(漏斗直写状态容器)→ 自上报(零写占位,
        动作回执统一形态)→ overlay 在场 = bail 返回主循环。

        宿主能力解析:``env.op`` 必须提供 ``reobserve_in_visit``(现役唯一
        宿主 = 备战画面 op CwScreenPrep);缺席 = 决策域未接入调用重观察通道
        (策略器在无能力域发出 CwActionObs = 策略器 bug)响亮暴露。
        """
        if self.param.scope not in OBS_SCOPES:
            # scope 值域闭集校验(单一源 = cw_vocab.OBS_SCOPES;outer_loop
            # 口径在决策循环入口分支拦截,到不了本 op——此处拦派发路径的
            # 拼错值),守卫断言响亮暴露(skills/sr-od-dev-currency-war/references/flow/action-op.md §1 决策侧参数
            # 现算契约)。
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
