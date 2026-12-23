"""货币战争 中断挑战 dialog op:ESC 误按/误点左上角弹出的「是否中断挑战」真模态,点右上 X 关回备战。
刻意不用 ESC(禁在 op 内「顺手统一」成 ESC):面板已关时 ESC 落备战弹「中断挑战」;X 是弹窗内坐标永远安全。
语义红线:点遮罩无效;不点「暂时离开」免中断对局,绝不点「放弃并结算」(不可逆放弃进度)。
弹窗内「小队生命值」为 HP 真值快照,暂不消费。单尝试合同:点 X 不在(旧帧)不在 op 内重试,由外循环重派承载(重派即新帧)。
两段式:观察 node = 入口识别标志门(miss = 误分发,fail 返回主循环重判)→ 决策动作 node = 落地复查 + 点 X + round_wait 循环。
"""
from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_screen_report.interrupt_dialog import (
    CwScreenInterruptDialogObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenInterruptDialog(CwOperation):
    """中断挑战 dialog:点右上 X 关闭(失败新帧重试),绝不点放弃并结算。
    起点:货币战争-中断挑战弹窗出现;终点:已点 X 关闭(保留挑战,返回主循环)。"""

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-中断挑战弹窗')
        # 画面档名/入口识别标志(与阶段一身份分发判定同源同参;实例属性)
        self._screen_name: str = '货币战争-中断挑战弹窗'
        self._entry_area: str = '标识-中断挑战'
        # 推进已发标志:未推进时识别标志 miss = 首发误分发(失败结束本次访问);
        # 已推进时 miss = 已离开本画面(成功结束本次访问)。
        self._advanced_once: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费;空决策形态无 report)。
        self._obs: CwScreenInterruptDialogObs | None = None

    def entry_ok(self, screen: MatLike | None) -> bool:
        """入口观察:本画面识别标志校验(area 键原语,与分发判定同源同参)。"""
        return self.round_by_find_area(
            screen, self._screen_name, self._entry_area,
            crop_first=False).is_success

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口识别标志门 + obs{on_screen} 装载。
        门 miss = 首发误分发(分发判定帧命中、op 新帧识别标志 miss 的过渡帧):
        失败结束本次访问,返回主循环重新判定,不在 op 内等待重探。"""
        screen = self.last_screenshot
        if not self.entry_ok(screen):
            return self.round_fail(
                f'{self.op_name}入口识别标志未命中(交回外循环重判)')
        self._obs = CwScreenInterruptDialogObs(on_screen=True, screen=screen)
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
        # 空识别标志的参数化屏没有「已离开」观察信号,发出即 success;
        # 本屏识别标志非空,此分支不可达,为共享骨架保留。否则 round_wait 循环推进,不烧节点重试预算。
        if not self._entry_area:
            return self.round_success(f'{self.op_name}推进已发(免识别标志)')
        return self.round_wait(f'{self.op_name}推进已发,重入观察裁决', wait=1)

    def progress_once(self) -> bool:
        """推进处理:点「按钮-关闭」,单尝试合同:只一次 find+click,按钮不在(旧帧/已自关)不在原地重找——
        返回 False 交 fail,外循环重派即新帧重试。"""
        _btn = self.round_by_find_and_click_area(
            self.last_screenshot, self._screen_name, '按钮-关闭')
        if _btn.is_success:
            self.park_cursor(after_wait=0.1)
        return _btn.is_success
