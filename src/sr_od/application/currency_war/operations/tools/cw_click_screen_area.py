"""货币战争 通用机械操作:按画面名加区域名静态点画面档区域的中心(MCP 可运行单元)。
给「点一下把流程往前推」的推进类步骤当执行体:不截图、不找按钮、不认画面、不记账不写回执;
一条龙自己的流程不调它(画面 op 各自的点击链照旧)。
"""
from __future__ import annotations

from typing import ClassVar

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwClickScreenArea(CwOperation):
    """点一下指定画面档区域的中心,把流程往前推一步。不截图、不找按钮、不认画面。
    起点:任何画面(本 op 只做一次点击,不负责认画面,也不负责导航);
    终点:点完留在原来的画面,游戏转不转走由调用方下一帧读屏确认。
    副作用:只有这一次点击,消耗随被点的按钮而定;不记账、不写回执,调用方自己读屏对账。
    等待:点击后固定等 1 秒。

    用在「点一下把流程往前推」的步骤上:翻页、点空白处继续、开新局、确认开局、勾选框、
    刷新圆钮、结算链每页的按钮,这类点了以后流程自己往前走、不带选择的步骤。
    点击位置 = 画面档里这个区域的中心;调用方只给画面名和区域名,不传坐标。
    画面锁着鼠标光标时(画面档 pc_alt 为真,例:货币战争-结算-对局详情),点击时自动先按住
    Alt 把光标放出来,调用方不用另外处理。
    不归本 op 的两类:位置会变的候选卡和要按槽位号换算的格子,用各画面自己的选卡动作 op;
    对静态点击免疫的胶囊按钮(出战、投资确认、补给确认、放弃并结算),用 CwCapsuleDragClick
    (前两个参数和本 op 相同,第三参不用传,手势是微距拖拽)。

    调用前先用 analyze_screen 确认当前画面就是 screen_name 这个画面:本 op 不认画面,
    在别的画面调,会照常在那个坐标点一下。

    :param screen_name: 按钮所在画面档里的画面名(如 货币战争-简报)。
        不是已建档的画面名时,构造 op 时抛 ValueError,不点击。
    :param area_name: 要点的区域名(如 按钮-下一步)。这个画面里没有这个区域名时,
        构造 op 时抛 ValueError,不点击。
    :param press_time: 按住多少秒再松开,缺省 0.1 秒。普通按钮不用传;某个按钮点了没反应时
        可以试 0.5。可用值:大于 0、不超过 2 秒,超出时构造 op 时抛 ValueError,不点击。

    运行结果 data:x、y = 实际点击的画面坐标(1080p);pc_alt = 这一下有没有带按住 Alt。
    """

    #: 缺省按住时长(秒),同 MCP click_game 的缺省值
    DEFAULT_PRESS_TIME_S: ClassVar[float] = 0.1
    #: 按住时长上限(秒)
    MAX_PRESS_TIME_S: ClassVar[float] = 2.0
    #: 点击后的固定等待(秒),不做效果验证
    CLICK_SETTLE_WAIT_S: ClassVar[int] = 1

    def __init__(self, ctx: SrContext, screen_name: str, area_name: str,
                 press_time: float = DEFAULT_PRESS_TIME_S) -> None:
        try:
            ctx.screen_loader.get_screen(screen_name)
        except Exception as e:
            # 画面不存在时框架直接抛异常;换成带原因的拒绝,调用方看得出该改什么
            raise ValueError(
                f'画面名不对: {screen_name!r}(要填画面档里的画面名,如 货币战争-简报)') from e
        if ctx.screen_loader.get_area(screen_name, area_name) is None:
            raise ValueError(f'区域名不对: {area_name!r}(画面 {screen_name} 里没有这个区域)')
        if not 0 < press_time <= self.MAX_PRESS_TIME_S:
            raise ValueError(f'press_time 越界: {press_time}(可用值:大于 0、不超过 {self.MAX_PRESS_TIME_S} 秒)')
        CwOperation.__init__(self, ctx, op_name='货币战争-按画面档区域点击',
                             need_check_game_win=False)
        self.screen_name: str = screen_name
        self.area_name: str = area_name
        self.press_time: float = press_time

    @operation_node(name='按画面档区域点击', is_start_node=True)
    def click(self) -> OperationRoundResult:
        area = self.ctx.screen_loader.get_area(self.screen_name, self.area_name)
        if area is None:
            # 构造时校验过区域存在,走到这里说明画面档在构造和运行之间被改了
            raise AssertionError(f'画面档缺 area:{self.screen_name}/{self.area_name}')
        # 直连控制器、不查模拟局机械 IO 闸(同先例 CwCapsuleDragClick):本 op 只由 agent
        # 经 run_operation 调,模拟局装配占住单跑道时受理被拒,闸开的窗口与它能跑的窗口不相交
        clicked = self.ctx.controller.click(
            pos=area.center, press_time=self.press_time,
            pc_alt=area.pc_alt, gamepad_key=area.gamepad_key)
        if not clicked:
            return self.round_fail(status=f'点击未发出 {self.screen_name}/{self.area_name}')
        return self.round_success(
            status=f'已点击 {self.screen_name}/{self.area_name} 中心({area.center.x},{area.center.y})',
            data={'x': area.center.x, 'y': area.center.y, 'pc_alt': area.pc_alt},
            wait=self.CLICK_SETTLE_WAIT_S)
