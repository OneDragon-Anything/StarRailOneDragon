"""梦境交织共舞弹窗:点选舞伴并确认(公用底层动作原语;MCP agent 直调)。
与 ``cw_op/`` 域耦合动作 op 的分界见包 ``__init__`` docstring;bot 侧同形态 = ``CwActionSetDancePartnersOp``。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

_SCREEN: str = '货币战争-备战-梦境交织共舞'
_CONFIRM_AREA: str = '按钮-确认选择'

#: 两次点选之间与点选到确认之间的固定等待(零判效)。
_SELECT_SETTLE_WAIT_S: float = 0.6
#: 确认点击后的固定等待。
_CONFIRM_WAIT_S: float = 0.9


class CwDreamDanceSelect(CwOperation):
    """梦境交织共舞弹窗:点 1~2 个候选舞伴 → 点「确认选择」(多段固定等待,零判效)。
    起点:货币战争-备战-梦境交织共舞画面;终点:本画面(确认已发出;弹窗关闭与否归调用方
    下一帧 analyze_screen 对账)。
    消耗:确认 = 局内不可逆的本备战阶段舞伴选择。

    参数 = 当帧 ``analyze_screen`` extras ``candidates[i]`` 的 cx/cy——**读完即用**,
    坐标旧了会点到别的卡。

    注意事项:
    - 已带「已选择」标记的卡别再点(点它是否反选未实证);调用前先看 extras
      ``selected_slots`` / ``ready``——``ready=true`` 说明已选满,不需要点卡,直接用
      ``click_game`` 点「按钮-确认选择」中心即可(给本原语传已选卡坐标有反选风险);
    - 开着「详情」浮层时别调:浮层盖住候选卡,画面仍会被认成本画面,点击会落在浮层下;
    - 调用后 ``analyze_screen`` 看弹窗是否消失,没消失再调。

    :param cx1: 第一个候选点击点 x(1080p,0-1919)。
    :param cy1: 第一个候选点击点 y(1080p,0-1079)。
    :param cx2: 第二个候选点击点 x(可选,与 ``cy2`` 成对;同时为 0 = 只点一个)。
    :param cy2: 第二个候选点击点 y(可选)。
    """

    def __init__(self, ctx: SrContext, cx1: int, cy1: int, cx2: int = 0,
                 cy2: int = 0):
        CwOperation.__init__(self, ctx, op_name='梦境交织共舞选舞伴确认',
                             need_check_game_win=False)
        if cx1 < 0 or cy1 < 0 or cx1 > 1919 or cy1 > 1079:
            raise ValueError(
                f'cx1/cy1 须在 1080p 画面内(0-1919 / 0-1079),得到 ({cx1}, {cy1})')
        if (cx2 == 0) != (cy2 == 0):
            raise ValueError(
                f'cx2/cy2 须成对(同时为 0 = 只点一个候选),得到 cx2={cx2} cy2={cy2}')
        if not (cx2 == 0 and cy2 == 0) and \
                (cx2 < 0 or cy2 < 0 or cx2 > 1919 or cy2 > 1079):
            raise ValueError(
                f'cx2/cy2 须在 1080p 画面内(0-1919 / 0-1079),得到 ({cx2}, {cy2})')
        self.cx1: int = cx1
        self.cy1: int = cy1
        self.cx2: int = cx2
        self.cy2: int = cy2

    @operation_node(name='select_and_confirm', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口画面锚(防 bug 守卫:本画面是模态,误在他屏调用会点到别的东西)→
        逐个点候选 → 固定等待 → 点「确认选择」(无 until、无重试)。"""
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(screen, screen_name_list=[_SCREEN])
        if name != _SCREEN:
            return self.round_fail(
                status=f'不在梦境交织共舞画面(识别={name!r}),零点击')
        points = [Point(self.cx1, self.cy1)]
        if not (self.cx2 == 0 and self.cy2 == 0):
            points.append(Point(self.cx2, self.cy2))
        for pt in points:
            # mouse_move 防吞点击(click 前框架可能移光标)。
            self.ctx.controller.mouse_move(pt)
            self.ctx.controller.click(pt)
            time.sleep(_SELECT_SETTLE_WAIT_S)
        # 段间只有确认钮的本体定位(动作本体定位豁免);零判效,不带 until。
        result = self.round_by_find_and_click_area(
            self.screenshot(), _SCREEN, _CONFIRM_AREA, success_wait=_CONFIRM_WAIT_S)
        if result.is_success:
            data = {'cx1': self.cx1, 'cy1': self.cy1}
            if not (self.cx2 == 0 and self.cy2 == 0):
                data |= {'cx2': self.cx2, 'cy2': self.cy2}
            return self.round_success(
                status='已点候选并确认(机械发出,零判效;弹窗关否归下一帧 analyze_screen)',
                data=data, wait=0)
        return result
