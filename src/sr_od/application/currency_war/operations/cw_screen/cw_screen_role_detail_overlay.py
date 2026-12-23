"""货币战争 详情弹窗(可合成列表/角色详情)op:点面板外空白关闭,落地复查确认后结束本次访问。
入口 = 双识别标志其一:「按钮-装备推荐」∨「装备详情-合成公式」(全屏 OCR「角色详情」与商店
卡牌详情弹窗底部的「角色详情」按钮全等共享,已停用)。不用 ESC 关闭:浮窗已自关时 ESC 落在
备战会误弹「中断挑战」,空白点在弹窗未开时是无害空点。门 miss = round_fail 交回主循环重判;
点「区域-空白关闭」(success_wait=1.5)后 round_wait 循环至双识别标志消失。
"""
from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_screen_report.role_detail_overlay import (
    CwScreenRoleDetailOverlayObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenRoleDetailOverlay(CwOperation):
    """详情弹窗:双识别标志其一(装备推荐/合成公式)命中,点面板外空白关+落地复查结束本次访问。
    起点:货币战争-详情弹窗(装备推荐/合成公式)出现;终点:弹窗已关闭(返回主循环)。"""

    #: 关闭点击位:备战前后排之间的真空白(面板外,两 overlay 家族共用)
    BLANK_SCREEN = '货币战争-备战'
    BLANK_AREA = '区域-空白关闭'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-详情弹窗')
        # 画面档名(双识别标志所在建档,与外循环身份分发同画面档;实例属性)
        self._screen_name: str = '货币战争-备战-角色详情'
        # 推进已发标志:区分「首发识别标志 miss = 误分发,失败结束本次访问」
        # 与「重入识别标志 miss = 已离开本画面,成功结束本次访问」(实例级,单 op 生命周期)。
        self._advanced_once: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费;空决策形态无 report)。
        self._obs: CwScreenRoleDetailOverlayObs | None = None

    def entry_ok(self, screen: MatLike | None) -> bool:
        """入口观察:双识别标志其一命中(装备推荐 ∨ 合成公式,与外循环分发同画面档)。"""
        return (self.round_by_find_area(screen, self._screen_name,
                                        '按钮-装备推荐',
                                        crop_first=False).is_success
                or self.round_by_find_area(screen, self._screen_name,
                                           '装备详情-合成公式',
                                           crop_first=False).is_success)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门 + obs{on_screen} 装载(本屏零状态容器写点,无 report)。
        门 miss = 首发误分发(分发判定帧命中、op 新帧门已 miss 的过渡帧):失败结束本次访问,
        交回主循环重判,不在 op 内等待重探。"""
        screen = self.last_screenshot
        if not self.entry_ok(screen):
            return self.round_fail(
                f'{self.op_name}入口识别标志未命中(交回外循环重判)')
        self._obs = CwScreenRoleDetailOverlayObs(on_screen=True, screen=screen)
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
        # 循环推进 = round_wait,不设防御上限:不收敛 = 动作 bug,靠响亮暴露。
        return self.round_wait(f'{self.op_name}推进已发,重入观察裁决', wait=1)

    def progress_once(self) -> bool:
        """推进处理:点「区域-空白关闭」(success_wait=1.5:等关闭动画后再进裁决;裸 click 无等待时
        截图落在动画窗口 → 假失败自愈循环)。"""
        return self.round_by_find_and_click_area(
            self.last_screenshot, self.BLANK_SCREEN, self.BLANK_AREA,
            success_wait=1.5).is_success
