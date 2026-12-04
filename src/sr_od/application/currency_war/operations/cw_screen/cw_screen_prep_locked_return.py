"""货币战争 备战暗色锁定返回 op:点右上「返回XX选择」按钮回对应 overlay,无验效(回 overlay 由下轮外循环重判)。
一份 op 类服务整个锁定族(``货币战争-备战-策略锁定``/``遭遇锁定``/``主角锁定``/``茶歇锁定``,分发处传入命中的那对 screen_name/area_name;
补给未确认的 ``货币战争-备战-补给锁定`` 同样经本类点返回钮)。
暗色态的判别识别标志 = 右上按钮;备战画面档的识别标志含右上角「数据银行」「数据统计」两个图标,锁定态上被返回钮盖掉,所以锁定态不会被认成备战。
本类按画面档身份分发:四个暗色锁定画面走主循环阶段一;补给锁定走阶段二,按「要不要回补给画面」分两路(判据 = cw_observation.supply_divert_needed)。
"""
from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_screen_report.prep_locked_return import (
    CwScreenPrepLockedReturnObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenPrepLockedReturn(CwOperation):
    """备战暗色锁定子态:点「返回XX选择」按钮(画面档参数化)。
    起点:货币战争-备战暗色锁定子态;终点:已点返回按钮,回到选择画面(返回主循环)。"""

    def __init__(self, ctx: SrContext, screen_name: str, area_name: str):
        """:param screen_name: 命中的画面档(锁定族之一,或补给未确认的补给锁定)
        :param area_name: 该画面的返回按钮识别标志(入口与点击同识别标志)"""
        CwOperation.__init__(self, ctx, op_name='货币战争-备战暗色锁定')
        # 画面档名/返回按钮识别标志(构造参数化,入口与点击同识别标志)
        self._screen_name: str = screen_name
        self._entry_area: str = area_name
        # 推进已发标志(零验证形态:动作层不做效果验证,判效归下一帧观察):区分「首发识别标志 miss = 误分发,失败结束本次访问」
        # 与「重入识别标志 miss = 已离开本画面,success 结束本次访问」;实例级,单 op 生命周期。
        self._advanced_once: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费;空决策形态无 report)。
        self._obs: CwScreenPrepLockedReturnObs | None = None

    def entry_ok(self, screen: MatLike | None) -> bool:
        """入口观察:返回按钮识别标志校验(area 键原语,与分发判定同源同参)。

        空识别标志构造(免识别标志形态)无观察信号,恒过(缺省缺位语义,与骨架
        缺省 area 键原语逐位同)。"""
        if not self._entry_area:
            return True
        return self.round_by_find_area(
            screen, self._screen_name, self._entry_area,
            crop_first=False).is_success

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口识别标志门 + obs{on_screen} 装载(空决策形态无 report)。

        门 miss = 首发误分发(分发判定帧命中 ∧ op 新帧识别标志 miss 的过渡帧):
        失败结束本次访问,返回主循环重新判定,不在 op 内等待重探。免识别标志形态(空识别标志)门恒过。"""
        screen = self.last_screenshot
        if not self.entry_ok(screen):
            return self.round_fail(
                f'{self.op_name}入口识别标志未命中(交回外循环重判)')
        self._obs = CwScreenPrepLockedReturnObs(on_screen=True, screen=screen)
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=2)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 单次推进 → 出口(预算 = 现役值 2 保留)。"""
        if self._advanced_once and not self.entry_ok(self.last_screenshot):
            self._advanced_once = False
            return self.round_success(
                f'{self.op_name}已推进(重入观察:已离开本画面)', wait=1)
        if not self.progress_once():
            return self.round_fail(f'{self.op_name}推进动作未落地')
        self._advanced_once = True
        # 空识别标志 = 免识别标志出口:无「已离开」观察信号,发出即 success,有界性归外循环重派/分发。
        # 否则循环推进 = round_wait(不烧节点重试预算;不收敛 = 动作 bug,无防御上限)。
        if not self._entry_area:
            return self.round_success(f'{self.op_name}推进已发(免识别标志)')
        return self.round_wait(f'{self.op_name}推进已发,重入观察裁决', wait=1)

    def progress_once(self) -> bool:
        """推进处理:点「返回XX选择」(入口与点击同一按钮识别标志;success_wait=1.5)。"""
        return self.round_by_find_and_click_area(
            self.last_screenshot, self._screen_name, self._entry_area,
            success_wait=1.5).is_success
