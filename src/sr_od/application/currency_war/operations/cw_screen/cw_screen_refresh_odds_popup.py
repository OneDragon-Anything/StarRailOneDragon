"""货币战争 商店刷新概率表弹窗 op:点 × 关闭概率表弹窗,不做效果验证(关闭确认归下一帧外循环重判)。
两段式:观察 node = 入口识别标志门(「标识-刷新概率表」miss = round_fail 交回主循环重判);
决策动作 node = 落地复查后点「按钮-关闭概率表」,round_wait 循环至识别标志 miss(已离开本画面)。
click 前的 mouse_move 必须保留:同坐标裸 click 曾被吞、点击落空。
"""
from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_screen_report.refresh_odds_popup import (
    CwScreenRefreshOddsPopupObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenRefreshOddsPopup(CwOperation):
    """商店刷新概率表弹窗:点 × 关闭(mouse_move 防吞点击保留)。
    起点:货币战争-商店刷新概率表弹窗出现;终点:弹窗已关闭(返回主循环)。"""

    CLOSE_AREA = '按钮-关闭概率表'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-商店刷新概率表')
        # 画面档名/入口识别标志(与阶段一身份分发判定同源同参;实例属性)
        self._screen_name: str = '货币战争-商店刷新概率表'
        self._entry_area: str = '标识-刷新概率表'
        # 推进已发标志:区分「首发识别标志 miss = 误分发,失败结束本次访问」
        # 与「重入识别标志 miss = 已离开本画面,成功结束本次访问」(实例级,单 op 生命周期)。
        self._advanced_once: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费;空决策形态无 report)。
        self._obs: CwScreenRefreshOddsPopupObs | None = None

    def entry_ok(self, screen: MatLike | None) -> bool:
        """入口观察:本画面识别标志校验(area 键原语,与分发判定同源同参)。"""
        return self.round_by_find_area(
            screen, self._screen_name, self._entry_area,
            crop_first=False).is_success

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口识别标志门 + obs{on_screen} 装载(本屏零状态容器写点,无 report)。
        门 miss = 首发误分发(分发判定帧命中、op 新帧识别标志已 miss 的过渡帧):失败结束本次访问,
        交回主循环重判,不在 op 内等待重探。"""
        screen = self.last_screenshot
        if not self.entry_ok(screen):
            return self.round_fail(
                f'{self.op_name}入口识别标志未命中(交回外循环重判)')
        self._obs = CwScreenRefreshOddsPopupObs(on_screen=True, screen=screen)
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=2)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 单次推进 → round_wait(预算 = 现役值 2 保留)。"""
        if self._advanced_once and not self.entry_ok(self.last_screenshot):
            self._advanced_once = False
            return self.round_success(
                f'{self.op_name}已推进(重入观察:已离开本画面)', wait=1)
        if not self.progress_once():
            return self.round_fail(f'{self.op_name}推进动作未落地')
        self._advanced_once = True
        # 空识别标志 = 免识别出口(无「已离开」观察信号,发出即 success);本屏识别标志非空,该分支
        # 结构性不可达,保留供参数化屏形态。否则 round_wait 循环推进,无防御上限(不收敛 = 动作 bug)。
        if not self._entry_area:
            return self.round_success(f'{self.op_name}推进已发(免识别标志)')
        return self.round_wait(f'{self.op_name}推进已发,重入观察裁决', wait=1)

    def progress_once(self) -> bool:
        """推进处理:读「按钮-关闭概率表」center → mouse_move+click
        (缺失 = False 结束本次访问,建档缺失场景分发识别标志预检会先炸;mouse_move 防吞点击)。"""
        close = area_center(self.ctx, self.CLOSE_AREA, self._screen_name)
        if close is None:
            return False
        self.ctx.controller.mouse_move(close)
        self.ctx.controller.click(close)
        return True
