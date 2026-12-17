"""货币战争 开拓商店面板收回 op:开拓商店面板压在备战界面上(场上开拓银轨凑够两人时游戏自动弹出一次),面板在时遮罩吃点击、锁住出战钮,备战 op 在它上面跑不了——主循环认出本画面就先派本 op 把面板收回,下一帧回备战分支。
收面板的点击段 = 模块级函数 :func:`toggle_pioneer_shop_panel`(在左缘徽记上做一次微距拖拽:徽记在部分局面下不认静态点击,带移动的手势可靠,手势同 ``CwCapsuleDragClick``);本 op 在它上面加两样主循环需要的约束:落地复查(面板标题不在才算收完,拖了不算)与点击次数封顶(拖满标题还在 = 关不掉,显式失败交主循环,不在面板上空转)。
首开空池锁住态(徽记不渲染、面板无关闭钮,只有消费一发才解锁)点不到徽记 → 本 op 显式失败;这种形态先解锁再收(主循环先派 CwUnlockTrainShop,agent 手动局先调同一个 op),面板回四槽形态后本 op 照常收店;解锁连续点不开(认不出形态、点击没生效)与收店连续失败达上限由主循环停局。展示卡免费,点它就解锁。
sim 不建模开拓商店(后端画面身份不会答出本屏),本 op 在 sim 不可达。
"""
from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import PIONEER_SHOP_SCREEN_NAME
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

#: 开拓商店收店徽记 area(仅开拓画面档所有:带状搜索域 + 模板 cw_others/rail_shop_badge)。
#: 收店态面板盖住横幅,徽记是唯一完整在场的入口锚,故以徽记为收店锚;开店入口识别与点击走横幅 + 「打开商店」文本(obs/cw_left_panels_obs 的 rail_shop 读法),与这里分域不共用。
BADGE_AREA: str = '标识-银轨商店徽记'

#: 徽记微距拖拽:按下后向右横移的像素数(1080p 画面坐标)。取值 = ``CwCapsuleDragClick`` 的缺省手势(同族微距拖拽点击的通用数值)
BADGE_DRAG_MOVE_PX: int = 4

#: 徽记微距拖拽:按下到抬起的总时长(秒)。取值 = ``CwCapsuleDragClick`` 的缺省手势;走框架缺省时序,不传 ``timing``(显式时序是移物拖拽的口径,微距拖拽点击族一律用缺省)
BADGE_DRAG_DURATION_S: float = 0.35


def toggle_pioneer_shop_panel(ctx: SrContext, screen_name: str) -> tuple[bool, str]:
    """在开拓商店面板的左缘徽记上做一次微距拖拽(收回面板的点击段),交回「发出去了没有」和原因。
    徽记的纵向位置随羁绊面板布局浮动,按固定坐标点会点空 → 在画面档徽记搜索带里做模板匹配,在命中位置上做微距拖拽;没命中就不动,交回失败,重试与否由调用方决定。
    这里直接调控制器、不走 ``round_by_find_and_click_area``:后者在模拟局会被改道到模拟端口,而模拟局没有建模开拓商店。
    """
    _, screen = ctx.controller.screenshot()
    area = ctx.screen_loader.get_area(screen_name, BADGE_AREA)
    if area is None:
        return False, f'area 缺失:{BADGE_AREA}({screen_name})'
    if not area.can_match:
        return False, '开拓商店徽记未识别(徽记区没配模板)'
    mrl = ctx.tm.crop_and_match_template(
        screen, area.rect, area.template_sub_dir, area.template_id,
        threshold=area.template_match_threshold)
    if mrl.max is None:
        return False, '开拓商店徽记未识别(带内模板未命中;先核对开拓银轨≥2 开张)'
    start = mrl.max.center + area.rect.left_top
    end = Point(start.x + BADGE_DRAG_MOVE_PX, start.y)
    ctx.controller.drag_to(end=end, start=start, duration=BADGE_DRAG_DURATION_S)
    log.info('[cw-pioneer-shop] 微距拖拽徽记 (%d,%d)→(%d,%d)',
             start.x, start.y, end.x, end.y)
    return True, (f'已微距拖拽开拓商店徽记({start.x},{start.y}→+{BADGE_DRAG_MOVE_PX}px;'
                  '机械发出,零判效)')


class CwScreenPioneerShopClose(CwOperation):
    """开拓商店面板:微距拖拽左缘徽记收回,面板标题消失即结束本次访问。
    起点:货币战争-备战-开拓商店;终点:面板已收回(停在备战界面)。
    消耗:零 —— 只收回面板,不买任何东西。
    面板是展示卡形态时(中央只有一张展示卡,左缘徽记不显示)本 op 收不了,会带原因失败;
    先解锁(调 CwUnlockTrainShop 点展示卡)再收:一条龙主循环遇展示卡形态自动先派解锁,
    agent 手动局同样先调它。"""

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
