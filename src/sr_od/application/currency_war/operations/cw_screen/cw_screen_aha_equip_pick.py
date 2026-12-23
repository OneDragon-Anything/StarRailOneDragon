"""货币战争 阿哈装备选择 overlay op:投资策略「阿哈大悦」弹出的选装备浮层,固定点第 1 件简易装备,点击后浮层自动关闭,不做效果验证。bot 不点的话浮层会一直挡着备战画面。
观察 node = 入口门(「标识-简易装备」,miss = round_fail 交回主循环重判)+ 装载 obs{on_screen}(本屏零状态容器写点)。
obs 类住 kernel/cw_screen_report/aha_equip_pick.py,import 构造即可。
决策动作 node = 落地复查(点过首件后重入,识别标志 miss = 已离开本画面 → success)→ 点首件(area ``货币战争-备战``/``按钮-简易装备首件``)→ round_wait 循环。
点击前不做 mouse_move(刻意保持)。
"""
from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_screen_report.aha_equip_pick import (
    CwScreenAhaEquipPickObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenAhaEquipPick(CwOperation):
    """阿哈装备选择:固定点第 1 件简易装备(机制与流程见模块头)。
    起点:货币战争-阿哈装备选择画面;终点:已点第 1 装备,画面离开(返回主循环)。"""

    FIRST_EQUIP_AREA = '按钮-简易装备首件'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-阿哈装备选择')
        # 画面档名/入口识别标志(与外循环 0g 分发判定同源同参;实例属性)
        self._screen_name: str = '货币战争-备战'
        self._entry_area: str = '标识-简易装备'
        # 推进已发标志:区分首发识别标志 miss(误分发,失败结束)与重入 miss(已离开本画面,
        # 成功结束);实例级,单 op 生命周期。
        self._advanced_once: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费;空决策形态无 report)。
        self._obs: CwScreenAhaEquipPickObs | None = None

    def entry_ok(self, screen: MatLike | None) -> bool:
        """入口观察:本画面识别标志校验(area 键原语,与分发判定同源同参)。"""
        return self.round_by_find_area(
            screen, self._screen_name, self._entry_area,
            crop_first=False).is_success

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口识别标志门 + 装载 obs{on_screen}(本屏零状态容器写点)。
        门 miss(分发帧命中、op 新帧 miss 的过渡帧)= 失败结束本次访问交回主循环重判,不在 op 内等待重探。"""
        screen = self.last_screenshot
        if not self.entry_ok(screen):
            return self.round_fail(
                f'{self.op_name}入口识别标志未命中(交回外循环重判)')
        self._obs = CwScreenAhaEquipPickObs(on_screen=True, screen=screen)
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
        # 空识别标志 = 免识别标志出口(无「已离开」观察信号,发出即 success);本屏识别标志非空,
        # 分支结构性不可达,保留是给参数化屏用。否则循环推进 = round_wait(不烧节点重试预算,
        # 不收敛 = 动作 bug 响亮暴露)。
        if not self._entry_area:
            return self.round_success(f'{self.op_name}推进已发(免识别标志)')
        return self.round_wait(f'{self.op_name}推进已发,重入观察裁决', wait=1)

    def progress_once(self) -> bool:
        """推进处理:读「按钮-简易装备首件」center → click;area 缺失 = 返回 False,由调用方失败结束本次访问。
        点击前不做 mouse_move(刻意保持)。"""
        first = area_center(self.ctx, self.FIRST_EQUIP_AREA, self._screen_name)
        if first is None:
            return False
        self.ctx.controller.click(first)
        return True
