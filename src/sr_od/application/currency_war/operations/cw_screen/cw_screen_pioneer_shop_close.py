"""货币战争 开拓商店面板收回 op(主循环按画面身份派发的清理型画面 op)。

开拓商店面板压在备战界面上(场上开拓银轨凑够两人时游戏自动弹出一次):面板在时
遮罩吃点击、锁住出战钮,备战 op 在它上面跑不了——主循环认出本画面就先派本 op 把
面板收回,下一帧回备战分支。

收面板的点击段 = 模块级函数 :func:`toggle_pioneer_shop_panel`(点左缘徽记);本 op 在它
上面加两样主循环需要的约束:

- 落地复查:面板标题不在才算收完(点了不算);
- 点击次数封顶:点满标题还在 = 关不掉,显式失败交主循环,不在面板上空转。

首开空池锁住态(徽记不渲染、面板无关闭钮,只有消费一发才解锁)点不到徽记 → 本 op
显式失败;bot 不使用开拓商店、不代买解锁,这种形态由主循环的连续失败上限停局。
sim 不建模开拓商店(后端画面身份不会答出本屏),本 op 在 sim 不可达。
"""
from typing import ClassVar

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import OcrClickResultEnum
from sr_od.application.currency_war.kernel.cw_obs_core import PIONEER_SHOP_SCREEN_NAME
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

#: 开拓商店收店徽记 area(仅开拓画面档所有:带状搜索域 + 模板 cw_rail_shop_badge)。
#: 收店态(浮层开启)面板盖住横幅、徽记是唯一完整在场的入口锚,所以收店锚徽记——
#: 开店入口的识别与点击走横幅列车图案 +「打开商店」文本(obs/cw_left_panels_obs 的
#: rail_shop 读法),与这里分域不共用。
_BADGE_AREA: str = '标识-银轨商店徽记'


def toggle_pioneer_shop_panel(ctx: SrContext, screen_name: str) -> tuple[bool, str]:
    """点一次开拓商店面板的左缘徽记(收回面板的点击段),交回「点击发出去了没有」和原因。

    徽记的纵向位置随羁绊面板布局浮动,按固定坐标点会点空 → 在画面档徽记搜索带里做
    模板匹配,点命中位置的中心;没命中就不点,交回失败,重试与否由调用方决定。
    这里直接调框架底层 ``screen_utils.find_and_click_area``、不走
    ``round_by_find_and_click_area``:后者在模拟局会被改道到模拟端口,而模拟局没有
    建模开拓商店。

    Args:
        ctx: 运行上下文(截图与点击)。
        screen_name: 徽记所在的画面档名。

    Returns:
        (点击是否发出, 说明文案)。
    """
    _, screen = ctx.controller.screenshot()
    result = screen_utils.find_and_click_area(ctx, screen, screen_name, _BADGE_AREA)
    if result == OcrClickResultEnum.OCR_CLICK_SUCCESS:
        return True, '已点击开拓商店徽记(带内模板命中位,机械发出,零判效)'
    if result == OcrClickResultEnum.AREA_NO_CONFIG:
        return False, f'area 缺失:{_BADGE_AREA}({screen_name})'
    if result == OcrClickResultEnum.OCR_CLICK_FAIL:
        return False, '开拓商店徽记点击未生效(点击发出失败)'
    # 徽记没命中就交回失败、不在函数里重试:搜索带里没有徽记时再截几次也是没有
    return False, '开拓商店徽记未识别(带内模板未命中;先核对开拓银轨≥2 开张)'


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
        clicked, detail = toggle_pioneer_shop_panel(
            self.ctx, CwScreenPioneerShopClose.SCREEN_NAME)
        if not clicked:
            return self.round_fail(status=f'开拓商店面板收不回:{detail}')
        return self.round_wait(wait=1.5)
