import time
from collections.abc import Callable

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.base.screen.screen_utils import (
    FindAreaResultEnum,
    find_and_click_area,
    find_area,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.enter_game.open_and_enter_game import OpenAndEnterGame


class SrOperation(Operation):

    # 光标中立区(SR 通用):UID 黑块 —— 各屏截图管线(fill_uid_black)无条件涂灰区,
    # 光标停此恒不可见、不遮任何识别区域(审计 2026-08-16)。
    PARK_POINT: Point = Point(115, 1055)

    def __init__(self, ctx: SrContext,
                 node_max_retry_times: int = 3,
                 op_name: str = '',
                 timeout_seconds: float = -1,
                 op_callback: Callable[[OperationResult], None] | None = None,
                 need_check_game_win: bool = True
                 ):
        self.ctx: SrContext = ctx
        op_to_enter_game = OpenAndEnterGame(ctx)
        Operation.__init__(self,
                           ctx=ctx,
                           node_max_retry_times=node_max_retry_times,
                           op_name=op_name,
                           timeout_seconds=timeout_seconds,
                           op_callback=op_callback,
                           need_check_game_win=need_check_game_win,
                           op_to_enter_game=op_to_enter_game)

    def park_cursor(self, before_wait: float = 0.1, after_wait: float = 0.2) -> None:
        """光标停到 SR 中立区(UID 黑块):动作后、识别截图前调用,防停靠光标污染识别区。

        场景:点击/拖拽目标与后续识别区域重叠(如购买经验按钮紧邻等级显示区,M38 level
        毒化根因链)。通用动作见 ``PcControllerBase.park_cursor``;此处封装 SR 默认停车点。
        """
        self.ctx.controller.park_cursor(self.PARK_POINT,
                                         before_wait=before_wait, after_wait=after_wait)

    def close_popup(self, screen_name: str, title_area: str, cancel_area: str) -> bool:
        """关掉挡在画面上的一个弹窗：弹窗不在就直接算关掉；在就点它的取消，最多点 3 次。

        这是对写操作单元规范的有意偏离：规范要求画面流转走 round_by_*、一个节点只做一次画面流转。
        理由：带「等它消失」验证的点击，点完会让整个节点从头重跑，节点从第一行重新判断画面会掉进别的分支，
        返回的状态也固定是区名、不是调用方要的那个状态。所以关窗、取消这类动作收在这个方法里直接用点击原语，
        每点一次只等 0.5 秒、不等画面流转；关没关掉看返回值。

        :param screen_name: 弹窗的画面名(建档里要有它)
        :param title_area: 弹窗的标题区名,用它判断弹窗在不在
        :param cancel_area: 同一画面下要点掉的取消按钮的区名
        :return: 弹窗已经不在画面上返回真;点满 3 次取消它还在返回假
        """
        popup_gone = False
        for _ in range(3):
            screen = self.screenshot()
            found = find_area(ctx=self.ctx, screen=screen,
                              screen_name=screen_name, area_name=title_area)
            if found != FindAreaResultEnum.TRUE:
                popup_gone = True
                break
            find_and_click_area(ctx=self.ctx, screen=screen,
                                screen_name=screen_name, area_name=cancel_area)
            time.sleep(0.5)
        if popup_gone:
            return True
        screen = self.screenshot()
        found = find_area(ctx=self.ctx, screen=screen,
                          screen_name=screen_name, area_name=title_area)
        return found != FindAreaResultEnum.TRUE
