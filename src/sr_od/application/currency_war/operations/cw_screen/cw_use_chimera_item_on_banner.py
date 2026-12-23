"""拖道具到奇兽花园横幅 op(agent 经 MCP 直调;bot 没有对应动作,对局状态里也没有
横幅的账,所以不写回执)。
"""
from __future__ import annotations

import time

from one_dragon.base.controller.drag_timing import DragTiming
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.prep_actions import (
    PREP_DRAG_SETTLE_WAIT_S,
    TOOL_DRAG_MOVE_DURATION_S,
    TOOL_DRAG_POST_WAIT_S,
    TOOL_DRAG_PRESS_WAIT_S,
)
from sr_od.context.sr_context import SrContext

_PREP_SCREEN: str = '货币战争-备战'
#: 备战画面档里奇兽花园横幅的区域(横幅识别线建;本原语只消费它的中心)。
_BANNER_AREA: str = '区域-奇兽花园横幅'
#: 落点相对横幅中心的偏移(x, y)。现值 (0, 0) = 横幅中心;拖道具判别实验证实「落点是因」时在此回填。
BANNER_DROP_OFFSET: tuple[int, int] = (0, 0)


class CwUseChimeraItemOnBanner(CwOperation):
    """拖道具到奇兽花园横幅:从右上道具行拖一个奇美拉道具到横幅上(单次拖拽 + 固定等待,零判效)。
    起点/终点:货币战争-备战(拖拽已发出;道具使用面板是否弹出归调用方下一帧 analyze_screen 对账)。
    消耗:不消耗(道具在选奇美拉确认后才消失;拖拽无效时道具留在道具行)。

    为什么做成原语、不给 ``CwActionToolUseOp`` 加第三目标:那个 op 的源 = 装备栏槽位号
    (``src_slot``,按装备栏逐格读数取格记账),道具行不在装备栏里、没有槽位号可传,
    走它必拒单 ``tool_src_slot_unresolved``(等于每次都写一条假缺陷)。

    注意事项:
    - 道具不在道具行 / 拖到横幅外 = 面板不弹,不消耗,可以重试;
    - 面板弹出后调选卡动作 op ``CwActionPickChimeraOp`` 选奇美拉确认。

    :param tool_cx: 道具图标中心 x(1080p;agent 当帧看图取右上道具行该图标中心,**读完即用**——
        道具行图标位置会漂,坐标旧了会拖到别的道具)。
    :param tool_cy: 道具图标中心 y(1080p)。
    :param item_name: 道具名(可选,纯日志,不参与定位与校验)。
    """

    def __init__(self, ctx: SrContext, tool_cx: int, tool_cy: int,
                 item_name: str = ''):
        CwOperation.__init__(self, ctx, op_name='拖道具到奇兽花园横幅',
                             need_check_game_win=False)
        if not (0 <= tool_cx <= 1919 and 0 <= tool_cy <= 1079):
            raise ValueError(
                f'tool_cx/tool_cy 须在 1080p 画面内(0-1919 / 0-1079),得到 '
                f'({tool_cx}, {tool_cy})')
        self.tool_cx: int = tool_cx
        self.tool_cy: int = tool_cy
        self.item_name: str = item_name

    @operation_node(name='拖道具到横幅', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口画面锚(防 bug 守卫)→ 拖拽链(工具族权威链)→ 固定等待。

        拖拽链 = ``mouse_move`` → 拖前等待 → ``drag_to(press/move 常量, release 框架常量)`` → 拖后等待;
        常量住 ``prep_actions.py``(与穿装备、使用工具同一组)。终点 = 横幅 area 中心 + 落点偏移。
        """
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(screen, screen_name_list=[_PREP_SCREEN])
        if name != _PREP_SCREEN:
            return self.round_fail(
                status=f'不在备战画面(识别={name!r}),零拖拽')
        rect = _area_rect(self.ctx, _BANNER_AREA, _PREP_SCREEN)
        if rect is None:
            return self.round_fail(
                status=f'area 缺失:{_PREP_SCREEN}/{_BANNER_AREA}(横幅识别线未建档)')
        center = rect.center
        end = Point(center.x + BANNER_DROP_OFFSET[0], center.y + BANNER_DROP_OFFSET[1])
        start = Point(self.tool_cx, self.tool_cy)
        self.ctx.controller.mouse_move(start)   # 防吞点击(截图前移光标)
        time.sleep(PREP_DRAG_SETTLE_WAIT_S)   # 拖前固定等待(非判效)
        self.ctx.controller.drag_to(
            start=start, end=end,
            timing=DragTiming(press_wait=TOOL_DRAG_PRESS_WAIT_S,
                              move_duration=TOOL_DRAG_MOVE_DURATION_S,
                              release_wait=PcControllerBase.SLEEP_BEFORE_DRAG_END))
        time.sleep(TOOL_DRAG_POST_WAIT_S)   # MCP drag 异步落地(memory mcp-click-async-sleep-rule)
        return self.round_success(
            status='已拖道具到奇兽花园横幅(机械发出,零判效;面板是否弹出归下一帧 analyze_screen)'
                    + (f' item={self.item_name}' if self.item_name else ''),
            data={'start': (start.x, start.y), 'end': (end.x, end.y),
                  'press_wait': TOOL_DRAG_PRESS_WAIT_S,
                  'move_duration': TOOL_DRAG_MOVE_DURATION_S,
                  'post_wait': TOOL_DRAG_POST_WAIT_S},
            wait=0)
