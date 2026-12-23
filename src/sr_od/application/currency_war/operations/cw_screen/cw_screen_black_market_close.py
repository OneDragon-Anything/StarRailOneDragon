"""货币战争 黑市商店面板关闭 op(主循环按画面身份派发的清理型画面 op)。

翡翠(独立羁绊「黑市主理人」)在场上时,每进一个新节点游戏自动弹出黑市商店面板,
压在备战界面上半部(盖住前排)。主循环认出本画面就先派本 op 点面板外空白把面板
收掉,下一帧回备战分支;关闭无损失(想看时从左侧羁绊列表的徽记随时再开)。

关闭点击 = 画面档「区域-空白关闭」(纯定位区,点区域中心);本 op 加两样主循环需要
的约束:落地复查(面板标题不在才算关完,点了不算)和点击次数封顶(点满标题还在 =
关不掉,显式失败交主循环,不在面板上空转)。
sim 不建模黑市商店(后端画面身份不会答出本屏),本 op 在 sim 不可达。
"""
from typing import ClassVar

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import BLACK_MARKET_SCREEN_NAME
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenBlackMarketClose(CwOperation):
    """黑市商店面板:点面板外空白关闭,面板标题消失即结束本次访问。
    起点:货币战争-备战-黑市商店;终点:面板已关闭(停在备战界面)。"""

    SCREEN_NAME: ClassVar[str] = BLACK_MARKET_SCREEN_NAME
    #: 面板标题(画面档识别标志之一):面板还在不在的判据
    TITLE_AREA: ClassVar[str] = '标识-黑市主理人标题'
    #: 面板右侧外的空白区(画面档纯定位区):点中心 = 关面板
    CLOSE_AREA: ClassVar[str] = '区域-空白关闭'
    #: 同一次访问最多点几次空白:每次点完等面板标题消失,点满还在 = 关不掉
    MAX_CLICKS: ClassVar[int] = 3

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-黑市商店面板关闭')
        self._clicks: int = 0

    @operation_node(name='关闭黑市', is_start_node=True)
    def close(self) -> OperationRoundResult:
        """落地复查 → 点空白 → 等一下再看(round_wait 重跑本节点,直到标题消失或点满)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, CwScreenBlackMarketClose.SCREEN_NAME,
                CwScreenBlackMarketClose.TITLE_AREA, crop_first=False).is_success:
            # 一次没点标题就不在 = 派发之后画面已切走(误分发),无事可做同样算结束
            return self.round_success(
                '黑市商店面板已关闭' if self._clicks else '黑市商店面板不在场(误分发)',
                wait=1.0)
        if self._clicks >= CwScreenBlackMarketClose.MAX_CLICKS:
            return self.round_fail(
                status=f'黑市商店面板点了 {self._clicks} 次空白仍在(关不掉)')
        self._clicks += 1
        click = self.round_by_find_and_click_area(
            screen, CwScreenBlackMarketClose.SCREEN_NAME,
            CwScreenBlackMarketClose.CLOSE_AREA, pre_delay=0.3, retry_wait=1.0)
        if not click.is_success:
            return self.round_fail(
                status=f'黑市商店面板关闭点击未发出:{click.status}')
        return self.round_wait(wait=1.5)
