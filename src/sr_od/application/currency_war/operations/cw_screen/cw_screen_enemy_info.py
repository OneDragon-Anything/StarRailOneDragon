"""货币战争 敌人信息浮层处理 op:点右上「按钮-关闭」关闭浮层交回主循环。
零恢复动作:关闭即结束本次访问,不推进不采集(浮层是情报查看层);词缀/波次读数归遭遇域词缀读数通道,不归本 op;
浮层残留由主循环下帧重判再入本 op,天然幂等。
两段式:观察 node = 画面门 + obs 装载 + 占位 report(本屏零状态容器写点,match/gs 缺席跳过)
→ 关闭 node = 落地复查 + 点关闭 + round_wait 循环。sim 不建模本浮层,浮层帧不会派发到本 op。
"""
from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_screen_report.enemy_info import (
    CwScreenEnemyInfoObs,
    report_screen_enemy_info_obs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenEnemyInfo(CwOperation):
    """敌人信息浮层与遭遇敌人信息关闭 op:点右上关闭钮交回主循环(零恢复动作)。

    起点:``screen_name`` 指定的浮层画面在场(支持 ``货币战争-敌人信息浮层`` 与
    ``货币战争-遭遇敌人信息``);终点:已点关闭(浮层是否落地由下一帧观察裁决,
    本 op 只认「本画面处理完结」)。

    Args:
        ctx: 运行上下文。
        screen_name: 目标画面名,默认 ``货币战争-敌人信息浮层``;遭遇入口传
            ``货币战争-遭遇敌人信息``。
    """

    SCREEN_NAME: ClassVar[str] = '货币战争-敌人信息浮层'   # 默认非遭遇浮层(遭遇入口传 货币战争-遭遇敌人信息)

    def __init__(self, ctx: SrContext, screen_name: str = '货币战争-敌人信息浮层'):
        CwOperation.__init__(self, ctx, op_name=f'{screen_name}关闭')
        self._screen_name: str = screen_name
        # 关闭已发标志:未发时识别标志 miss = 误分发(fail 返回主循环);
        # 已发时 miss = 浮层已关(success 返回主循环)。
        self._close_pending: bool = False
        # 观察结果(观察 node 产物;门早退轮不装载)。
        self._obs: CwScreenEnemyInfoObs | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """标识门 + obs{on_screen} 装载 + 占位 report(match/gs 缺席跳过)。
        门 miss = round_fail 交回编排壳按步分流。"""
        screen = self.last_screenshot
        # 分发与执行之间画面可能已切换,重验防在已切换画面上盲点关闭。
        if not self.at_screen(screen, self._screen_name):
            return self.round_fail('非敌人信息浮层')
        obs = CwScreenEnemyInfoObs(on_screen=True, screen=screen)
        _match = getattr(self.ctx, 'cw_match', None)
        _gs = getattr(_match, 'gs', None) if _match is not None else None
        if _gs is not None:
            report_screen_enemy_info_obs(_gs, obs)
        self._obs = obs
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='关闭浮层', node_max_retry_times=2)
    def close_overlay(self) -> OperationRoundResult:
        """落地复查(顶部)→ 点关闭 → round_wait 循环。
        上轮关闭已发 ∧ 不再是本浮层画面 = 浮层已关 → success 返回主循环(此处只认「本画面处理完结」,
        落地与否归下一帧观察);仍在场 = 关闭未落地 → 重做关闭。"""
        if self._close_pending:
            self._close_pending = False
            if not self.at_screen(self.last_screenshot, self._screen_name):
                return self.round_success('敌人信息浮层已关(重入观察裁决)',
                                          wait=1.5)
        return self._click_close()

    def _click_close(self) -> OperationRoundResult:
        """关闭体:点「按钮-关闭」→ 置位(落地判定归下一轮落地复查)→
        round_wait 循环推进。点击落空/失败 = 透传 round_retry(计节点预算,
        有界终止单;按钮永久不可点 = 动作 bug 响亮暴露)。"""
        click_res = self.round_by_find_and_click_area(
            self.last_screenshot, self._screen_name,
            '按钮-关闭', pre_delay=0.3, success_wait=1, retry_wait=1)
        if not click_res.is_success:
            return click_res
        self._close_pending = True
        return self.round_wait(wait=1)
