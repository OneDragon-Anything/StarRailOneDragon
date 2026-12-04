
"""货币战争 出战确认弹窗(「可出战角色人数未达上限」)处理 op:勾「本局不再提示」+ 确认,解除警告对出战的阻塞。
经阶段一身份分发直派到本 op,接管出战点击后弹出的弹窗帧(弹窗收尾职责归本 op)。
勾选/确认坐标在 screen_info(勾选-本局不再提示 + 按钮-确认),经 area_center 读,area 缺失 = round_fail 显式失败、无兜底常量。
观察 node = 标识门「标识-未达上限警告」+ 占位 report(本屏零状态容器写点,接口为占位,match/gs 缺席跳过);
决策动作 node = 顶部落地复查(确认已发 → 标识不在 = 弹窗已关 → success;标识在场 = 未落地 → 重做)→ 勾选 → 确认 → round_wait。sim 不适用。
"""
import time
from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_screen_report.deploy_not_full import (
    CwScreenDeployNotFullObs,
    report_screen_deploy_not_full_obs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    emit_overlay_confirm,
    safe_click,
)
from sr_od.context.sr_context import SrContext


class CwScreenDeployNotFull(CwOperation):
    """出战人数未达上限弹窗:勾本局不再提示 + 确认。
    起点:货币战争-出战人数未满弹窗出现;终点:已勾选本局不再提示并确认(返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = '货币战争-未达上限警告'   # screen_info 画面(currency_war_deploy_not_full.yml)

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-未达上限确认')
        # 确认已发待落地复查标志:用它区分「首发识别标志 miss = 误分发 fail 返回主循环」与
        # 「重入识别标志 miss = 弹窗已关 success 返回主循环」
        self._confirm_pending: bool = False
        # 观察结果(观察 node 产物;门早退轮不装载)。
        self._obs: CwScreenDeployNotFullObs | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """标识门 + obs{on_screen} → 占位 report 接入调用。

        门 miss = round_fail 早退交编排壳按步分流(现役首闸同 status);
        门 hit → obs 装载 + 占位 report(match/gs 缺席跳过)。"""
        screen = self.last_screenshot
        # 用 id_mark area(标识-未达上限警告)位置区分,不做全屏文本匹配:防「能量上限」与
        # 「未达上限」共享「上限」二字误匹配;area 位置不同则不命中
        if not self.round_by_find_area(
                screen, CwScreenDeployNotFull.SCREEN_NAME,
                '标识-未达上限警告').is_success:
            return self.round_fail('非未达上限弹窗')
        obs = CwScreenDeployNotFullObs(on_screen=True, screen=screen)
        _match = getattr(self.ctx, 'cw_match', None)
        _gs = getattr(_match, 'gs', None) if _match is not None else None
        if _gs is not None:
            report_screen_deploy_not_full_obs(_gs, obs)
        self._obs = obs
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=10)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 勾选 + 确认 → round_wait。
        上轮确认已发而标识不在 = 弹窗已关 → success 返回主循环(success 只认「本画面处理完结」,
        落地与否归下一帧观察侧重分发);标识在场 = 确认未落地 → 重做勾选确认。"""
        if self._confirm_pending:
            self._confirm_pending = False
            if not self.round_by_find_area(
                    self.last_screenshot, CwScreenDeployNotFull.SCREEN_NAME,
                    '标识-未达上限警告').is_success:
                return self.round_success('未达上限弹窗已关(重入观察裁决)', wait=3.0)
        return self._confirm_and_dismiss()

    def _confirm_and_dismiss(self) -> OperationRoundResult:
        """勾选 + 确认体:勾「勾选-本局不再提示」(``safe_click``+0.3s)→ 确认
        (``emit_overlay_confirm``)→ 置位(落地判定归下一轮落地复查)→
        round_wait 循环推进。"""
        _check = area_center(self.ctx, '勾选-本局不再提示', CwScreenDeployNotFull.SCREEN_NAME)
        _confirm = area_center(self.ctx, '按钮-确认', CwScreenDeployNotFull.SCREEN_NAME)
        if _check is None or _confirm is None:
            # area 缺失 = 档案损坏,显式失败;禁静默兜底点旧常量坐标
            return self.round_fail('area 缺失:勾选-本局不再提示/按钮-确认'
                                   '(货币战争-未达上限警告)')
        safe_click(self, _check, tag='cw-deploywarn')
        time.sleep(0.3)
        # 点确认后不读屏判「弹窗关没关」,落地由下一轮重入入口观察裁决;识别标志仍在 = 重做一次勾选确认
        self._confirm_pending = True
        emit_overlay_confirm(self, confirm_point=_confirm, entry_keyword='未达上限',
                             lcs_percent=0.8, success_wait=3.0, tag='cw-deploywarn')
        return self.round_wait(wait=1)
