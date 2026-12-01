"""货币战争 开拓商店面板收回 op(主循环按画面身份派发的清理型画面 op)。

开拓商店面板压在备战界面上(场上开拓银轨凑够两人时游戏自动弹出一次):面板在时
遮罩吃点击、锁住出战钮,备战 op 在它上面跑不了——主循环认出本画面就先派本 op 把
面板收回,下一帧回备战分支。

收面板的动作本体 = ``CwToggleShopPanel``(点左缘徽记;agent 经 MCP 收店也是这个 op,
徽记定位单一源)。本 op 在它上面加两样主循环需要的约束:

- 落地复查:面板标题不在才算收完(点了不算);
- 点击次数封顶:点满标题还在 = 关不掉,显式失败交主循环,不在面板上空转。

首开空池锁住态(徽记不渲染、面板无关闭钮,只有消费一发才解锁)点不到徽记 → 本 op
显式失败;bot 不使用开拓商店、不代买解锁,这种形态由主循环的连续失败上限停局。
sim 不建模开拓商店(后端画面身份不会答出本屏),本 op 在 sim 不可达。
"""
from typing import ClassVar

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import PIONEER_SHOP_SCREEN_NAME
from sr_od.application.currency_war.operations.actions.cw_toggle_shop_panel import (
    CwToggleShopPanel,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenPioneerShopClose(CwOperation):
    """开拓商店面板:点左缘徽记收回,面板标题消失即结束本次访问。
    起点:货币战争-备战-开拓商店;终点:面板已收回(停在备战界面)。"""

    SCREEN_NAME: ClassVar[str] = PIONEER_SHOP_SCREEN_NAME
    #: 面板标题(画面档识别标志):面板还在不在的判据
    TITLE_AREA: ClassVar[str] = '标识-开拓商店'
    #: 同一次访问最多点几次徽记:每次点完等面板标题消失,点满还在 = 关不掉
    MAX_CLICKS: ClassVar[int] = 3

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-开拓商店面板收回')
        self._clicks: int = 0

    @operation_node(name='收回面板', is_start_node=True)
    def close(self) -> OperationRoundResult:
        """落地复查 → 点徽记 → 等一下再看(round_wait 重跑本节点,直到标题消失或点满)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, CwScreenPioneerShopClose.SCREEN_NAME,
                CwScreenPioneerShopClose.TITLE_AREA, crop_first=False).is_success:
            # 一次没点标题就不在 = 派发之后画面已切走(误分发),无事可做同样算结束
            return self.round_success(
                '开拓商店面板已收回' if self._clicks else '开拓商店面板不在场(误分发)',
                wait=1.0)
        if self._clicks >= CwScreenPioneerShopClose.MAX_CLICKS:
            return self.round_fail(
                status=f'开拓商店面板点了 {self._clicks} 次徽记仍在(关不掉)')
        self._clicks += 1
        res = CwToggleShopPanel(self.ctx, CwScreenPioneerShopClose.SCREEN_NAME).execute()
        if not res.success:
            return self.round_fail(status=f'开拓商店面板收不回:{res.status}')
        return self.round_wait(wait=1.5)
