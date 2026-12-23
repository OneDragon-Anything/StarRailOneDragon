"""货币战争 商店卡牌详情弹窗 op:点 X 关闭后交回主循环全分支重判(不点购买——买不买的决策
归商店域,关闭动作不得代替购买决策)。入口门 = 双识别标志「按钮-购买」∧「按钮-角色详情」
全中才接管(单识别标志形态不放行);miss = round_fail 交回主循环重判。
分发序位必须先于开商店与备战分支:弹窗暗色衬底会遮蔽底层全部识别标志,不先分流只剩关键词
兜底接住。落地复查:点 X 零效果时识别标志仍在 → 重入再做一次。
"""
from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_screen_report.shop_card_detail import (
    CwScreenShopCardDetailPopupObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenShopCardDetailPopup(CwOperation):
    """商店卡牌详情弹窗:双 id_mark 识别标志入口,点 X → 落地复查结束本次访问(零验证)。
    起点:货币战争-商店卡牌详情弹窗出现;终点:弹窗已关闭(返回主循环)。"""

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-商店卡牌详情')
        # 画面档名(双识别标志与 × 所在建档;实例属性)
        self._screen_name: str = '货币战争-商店卡牌详情'
        # 推进已发标志:区分「首发识别标志 miss = 误分发,失败结束本次访问」
        # 与「重入识别标志 miss = 已离开本画面,成功结束本次访问」(实例级,单 op 生命周期)。
        self._advanced_once: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费;空决策形态无 report)。
        self._obs: CwScreenShopCardDetailPopupObs | None = None

    def entry_ok(self, screen: MatLike | None) -> bool:
        """入口观察:双识别标志(「按钮-购买」∧「按钮-角色详情」)全中才接管;单识别标志形态不放行(理由见模块 docstring)。"""
        return (self.round_by_find_area(screen, self._screen_name, '按钮-购买',
                                        crop_first=False).is_success
                and self.round_by_find_area(screen, self._screen_name,
                                            '按钮-角色详情',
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
        self._obs = CwScreenShopCardDetailPopupObs(
            on_screen=True, screen=screen)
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
        """推进处理:点「按钮-关闭」(success_wait=1.5:点 X 后等关闭动画再进裁决)。"""
        return self.round_by_find_and_click_area(
            self.last_screenshot, self._screen_name, '按钮-关闭',
            success_wait=1.5).is_success
