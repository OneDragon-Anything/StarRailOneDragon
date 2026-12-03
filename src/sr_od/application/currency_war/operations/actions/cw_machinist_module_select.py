"""机心巧匠改装弹窗:点选模组并确认(公用底层动作原语;MCP agent 直调)。
与 ``cw_op/`` 域耦合动作 op 的分界见包 ``__init__`` docstring;bot 侧同形态 =
``CwActionPickModuleOp``(need_select 按观察事实比)。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

_SCREEN: str = '货币战争-备战-机心巧匠改装'
_CONFIRM_AREA: str = '按钮-确认选择'

#: 点选到确认之间的固定等待(卡底白描边动画窗;零判效)。初版拍定值,待实机复核。
_SELECT_SETTLE_WAIT_S: float = 0.6
#: 确认点击后的固定等待。初版拍定值,待实机复核。
_CONFIRM_WAIT_S: float = 0.9


class CwMachinistModuleSelect(CwOperation):
    """机心巧匠改装弹窗:点 1 个候选模组 → 点「确认选择」(固定等待,零判效)。
    起点:货币战争-备战-机心巧匠改装画面;终点:本画面(确认已发出;弹窗关闭与否归调用方
    下一帧 analyze_screen 对账)。
    消耗:确认 = 局内不可逆的改装选择,且**按角标价格扣金币**(角标 0 = 免费)。

    参数 = 当帧 ``analyze_screen`` extras ``candidates[i]`` 的 cx/cy——**读完即用**,
    坐标旧了会点到别的卡。

    注意事项:
    - 调用前先看 extras ``ready`` / ``selected_slot``——``ready=true`` 且 ``selected_slot``
      就是想要的卡时**不要调本原语**(点已选卡是否取消未实证),用 ``click_game`` 点
      「按钮-确认选择」中心即可;想换选时给新卡坐标(单选换选语义按标准成立、未实证);
    - 角标非 0 的卡确认会扣金币(角标 = 选购价格);
    - 开着「详情」浮层时别调:浮层盖住候选卡,画面仍会被认成本画面,点击会落在浮层下;
    - 调用后 ``analyze_screen`` 看弹窗是否消失,没消失再调。

    :param cx: 候选点击点 x(1080p,0-1919)。
    :param cy: 候选点击点 y(1080p,0-1079)。
    """

    def __init__(self, ctx: SrContext, cx: int, cy: int):
        CwOperation.__init__(self, ctx, op_name='机心巧匠改装选模组确认',
                             need_check_game_win=False)
        if cx < 0 or cy < 0 or cx > 1919 or cy > 1079:
            raise ValueError(
                f'cx/cy 须在 1080p 画面内(0-1919 / 0-1079),得到 ({cx}, {cy})')
        self.cx: int = cx
        self.cy: int = cy

    @operation_node(name='select_and_confirm', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口画面锚(防 bug 守卫:本画面是模态,误在他屏调用会点到别的东西)→
        点候选 → 固定等待 → 点「确认选择」(无 until、无重试)。"""
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(screen, screen_name_list=[_SCREEN])
        if name != _SCREEN:
            return self.round_fail(
                status=f'不在机心巧匠改装画面(识别={name!r}),零点击')
        pt = Point(self.cx, self.cy)
        # mouse_move 防吞点击(click 前框架可能移光标)。
        self.ctx.controller.mouse_move(pt)
        self.ctx.controller.click(pt)
        time.sleep(_SELECT_SETTLE_WAIT_S)
        # 段间只有确认钮的本体定位(动作本体定位豁免);零判效,不带 until。
        result = self.round_by_find_and_click_area(
            self.screenshot(), _SCREEN, _CONFIRM_AREA, success_wait=_CONFIRM_WAIT_S)
        if result.is_success:
            return self.round_success(
                status='已点候选并确认(机械发出,零判效;弹窗关否归下一帧 analyze_screen)',
                data={'cx': self.cx, 'cy': self.cy}, wait=0)
        return result
