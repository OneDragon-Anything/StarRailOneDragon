"""开拓商店解锁 op:点面板中央的展示卡,把面板从展示卡形态解锁回四张商品卡的形态(MCP 可直调)。
一条龙主循环遇展示卡形态也派本 op(只有解锁一条路,写死);它不是动作类型,所以不进动作
注册表,不记账、不写回执、不写对局状态。
入口先认面板形态:四槽形态下展示卡的位置上是第 3 槽商品,点了就是买,不是展示卡形态就拒绝。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import PIONEER_SHOP_SCREEN_NAME
from sr_od.application.currency_war.obs.cw_trainshop_obs import read_trainshop_panel
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_pioneer_shop_close import (
    BADGE_AREA,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from cv2.typing import MatLike

_SLOTS_REFUSE: str = ('开拓商店面板已是四张商品卡的形态,不用解锁;本 op 不点'
                      '(展示卡的位置上是第 3 槽商品,点了就是买)')
_UNKNOWN_REFUSE: str = ('认不出开拓商店面板的形态(不是展示卡形态,或者展示卡读数缺席),零点击;'
                        '再读一次屏,mode 是 showcase 再调')
_NO_UNLOCK_FAIL: str = ('点了展示卡,面板没解锁(徽记没出现、面板也不是四张商品卡);'
                        '展示卡买不起时点了不卖,核对 showcase_card 的 cost 和 balance;'
                        '画面已经离开开拓商店的话,先 analyze_screen 看现状')


class CwUnlockTrainShop(CwOperation):
    """点一下开拓商店面板中央的展示卡,把面板解锁回四张商品卡的常规形态。
    起点:货币战争-备战-开拓商店,面板是中央只有一张展示卡的形态(读数 mode 是 "showcase")。
    终点:还在货币战争-备战-开拓商店,面板变成四张商品卡,左缘徽记出现。
    消耗:点的是展示卡这一张,花它自己的标价(见过的展示卡「星穹列车，跃迁！」标价 0 开拓力);
    本 op 不点四张商品卡里的任何一张,也不点别的控件。买下的卡退不回。
    等待:点完至少等 1.5 秒才复查,以后每 1 秒复查一次,最多复查 5 次;看到左缘徽记、
    或者面板变成四张商品卡,就结束。

    调用方两处:MCP agent 经 run_operation 直调;一条龙主循环认出展示卡形态时自动派发
    (只有一种选择的局面直接写死,不解锁时主循环对四槽形态照常收店)。
    花不花这笔开拓力由调用方定:agent 调用前先 analyze_screen,确认 mode 是 "showcase",
    看过 showcase_card 的 cost 和 balance 再调。本 op 不看价格,也不看余额;买不起时
    游戏不卖,本 op 等不到解锁的证据,带原因失败。
    面板已经是四张商品卡的形态时不要调:展示卡的位置上就是第 3 槽的商品。本 op 点之前会先认
    面板形态,不是展示卡形态就拒绝,一次都不点。
    点了以后不重点:面板变成四张商品卡以后,再点那个位置就是买商品。等不到解锁的证据就带原因
    失败,由调用方读屏以后决定下一步。解锁以后收店调 CwScreenPioneerShopClose。
    本 op 不记账、不写回执、不改对局状态;对局状态由调用方之后的读屏同步(agent 下一次
    analyze_screen,一条龙下一帧起照常走分发与备战观察)。

    本 op 没有业务参数,调用时不传 args。
    运行结果 data:cx、cy = 实际点击的画面坐标(1080p);evidence = 看到的是哪一条证据,
    "badge"(左缘徽记)或 "slots"(四张商品卡)。
    """

    #: 点完展示卡到第一次复查的等待(秒):盖住点卡即买的动画
    CLICK_SETTLE_WAIT_S: ClassVar[float] = 1.5
    #: 两次复查之间的等待(秒)
    VERIFY_WAIT_S: ClassVar[float] = 1.0
    #: 复查次数封顶:round_wait 不计重试次数,不封顶就是死循环
    MAX_VERIFY_ROUNDS: ClassVar[int] = 5

    def __init__(self, ctx: SrContext) -> None:
        CwOperation.__init__(self, ctx, op_name='货币战争-开拓商店解锁',
                             need_check_game_win=False)
        self._clicked: bool = False
        self._verify_rounds: int = 0
        self._click_point: Point | None = None

    @operation_node(name='点展示卡解锁', is_start_node=True)
    def unlock(self) -> OperationRoundResult:
        """入口认画面、认面板形态 → 展示卡形态才在读数坐标上点一下 → round_wait 等动画;
        点过以后的轮次只复查不重点(面板变了以后,同一下点击就是买第 3 槽商品)。"""
        screen = self.last_screenshot
        if self._clicked:
            return self._verify_unlocked(screen)
        name = self.check_and_update_current_screen(
            screen, screen_name_list=[PIONEER_SHOP_SCREEN_NAME])
        if name != PIONEER_SHOP_SCREEN_NAME:
            return self.round_fail(status=f'不在开拓商店画面(识别={name!r}),零点击', wait=0)
        panel = read_trainshop_panel(self.ctx, screen)
        card = panel.get('showcase_card')
        if panel.get('mode') == 'slots':
            return self.round_fail(status=_SLOTS_REFUSE, wait=0)
        if panel.get('mode') != 'showcase' or not card:
            return self.round_fail(status=_UNKNOWN_REFUSE, wait=0)
        point = Point(int(card['cx']), int(card['cy']))
        self._clicked, self._click_point = True, point
        safe_click(self, point, tag='cw-unlock-train-shop')
        return self.round_wait(
            status=f'已点展示卡({point.x},{point.y}),等它解锁',
            wait=self.CLICK_SETTLE_WAIT_S)

    def _verify_unlocked(self, screen: MatLike) -> OperationRoundResult:
        """落地复查:左缘徽记出现、或面板变成四槽形态即成功;都没有就等下一轮,复查满封顶失败。
        徽记认得出时不再读面板形态,省掉一次识别。"""
        self._verify_rounds += 1
        found = self.round_by_find_area(
            screen, PIONEER_SHOP_SCREEN_NAME, BADGE_AREA).is_success
        if found or read_trainshop_panel(self.ctx, screen).get('mode') == 'slots':
            evidence = 'badge' if found else 'slots'
            return self.round_success(
                status='开拓商店已解锁(' + ('左缘徽记已出现' if found else '面板已是四张商品卡') + ')',
                data={'cx': self._click_point.x, 'cy': self._click_point.y,
                      'evidence': evidence},
                wait=1.0)   # 让解锁的动画走完再交回
        if self._verify_rounds >= self.MAX_VERIFY_ROUNDS:
            return self.round_fail(status=_NO_UNLOCK_FAIL, wait=0)
        return self.round_wait(status='还没看到解锁的证据,再等一下',
                               wait=self.VERIFY_WAIT_S)
