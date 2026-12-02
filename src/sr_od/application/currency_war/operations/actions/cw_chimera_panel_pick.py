"""奇兽花园选择面板:选一个奇美拉并确认(公用底层动作原语;MCP agent 直调)。
与 ``cw_op/`` 域耦合动作 op 的分界见包 ``__init__`` docstring;bot 侧同形态 = ``CwActionPickChimeraOp``。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

_SCREEN: str = '货币战争-备战-奇兽花园选择'
_CONFIRM_AREA: str = '按钮-确认选择'
_OPTION_CARD_PREFIX: str = '选项卡-'

#: 选中后到点确认之间的固定等待(零判效)。
_SELECT_SETTLE_WAIT_S: float = 0.6
#: 确认点击后的固定等待。
_CONFIRM_WAIT_S: float = 0.9


class CwChimeraPanelPick(CwOperation):
    """奇兽花园选择面板:点候选奇美拉选中 → 点「确认选择」(两段,固定等待,零判效)。
    起点:货币战争-备战-奇兽花园选择(招聘面板或道具使用面板);终点:本画面(确认已发出;
    面板关闭与否归调用方下一帧 analyze_screen 对账)。
    消耗:招聘面板确认 = 局内不可逆的选择;道具面板确认 = 消耗一个道具。

    定位二选一(都给或都不给 = ValueError):
    - ``slot``:招聘面板固定卡,1 基从左到右(直接取自 extras.candidates 元素的 slot),
      点击点 = 画面档「选项卡-{slot}」中心;
    - ``card_cx/card_cy``:道具面板(卡数与位置随局变),取当帧 ``analyze_screen`` extras
      ``candidates`` 元素的 cx/cy——**读完即用**,坐标旧了会点到别的卡。

    注意事项:
    - 已选中态再调会重选(再点已选卡可能反选);要先看 extras ``selected``,已选中就别调;
    - 开着「详情」浮层时别调:浮层盖住右侧卡,画面仍会被认成本画面,点击会落在浮层下;
    - 调用后 ``analyze_screen`` 看面板是否消失,没消失再调。

    :param slot: 候选槽位号(1 基,从左到右;招聘面板固定卡用这个;缺省 0 = 未传)。
    :param card_cx: 候选点击点 x(1080p;道具面板用这个,与 ``card_cy`` 成对)。
    :param card_cy: 候选点击点 y(1080p)。
    """

    def __init__(self, ctx: SrContext, slot: int = 0, card_cx: int = 0,
                 card_cy: int = 0):
        CwOperation.__init__(self, ctx, op_name='奇兽花园面板选卡确认',
                             need_check_game_win=False)
        by_slot = slot >= 1
        by_xy = not (card_cx == 0 and card_cy == 0)
        if by_slot == by_xy:
            raise ValueError(
                '定位二选一:传 slot(招聘面板固定卡,1 基从左到右)或传 card_cx+card_cy'
                f'(道具面板,取当帧 extras.candidates 的 cx/cy);得到 slot={slot} '
                f'card_cx={card_cx} card_cy={card_cy}')
        if by_xy and (card_cx < 0 or card_cy < 0 or card_cx > 1919 or card_cy > 1079):
            raise ValueError(
                f'card_cx/card_cy 须在 1080p 画面内(0-1919 / 0-1079),得到 '
                f'({card_cx}, {card_cy})')
        self.slot: int = slot
        self.card_cx: int = card_cx
        self.card_cy: int = card_cy

    @operation_node(name='选卡确认', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口画面锚(防 bug 守卫)→ 点候选 → 固定等待 → 点「确认选择」(无 until、无重试)。"""
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(screen, screen_name_list=[_SCREEN])
        if name != _SCREEN:
            return self.round_fail(
                status=f'不在奇兽花园选择画面(识别={name!r}),零点击')
        if self.slot >= 1:
            pt = area_center(self.ctx, f'{_OPTION_CARD_PREFIX}{self.slot}', _SCREEN)
            if pt is None:
                return self.round_fail(
                    status=f'area 缺失:{_SCREEN}/{_OPTION_CARD_PREFIX}{self.slot}')
        else:
            pt = Point(self.card_cx, self.card_cy)
        # mouse_move 防吞点击(click 前框架可能移光标)。
        self.ctx.controller.mouse_move(pt)
        self.ctx.controller.click(pt)
        time.sleep(_SELECT_SETTLE_WAIT_S)
        # 段间只有确认钮的本体定位(动作本体定位豁免);零判效,不带 until。
        result = self.round_by_find_and_click_area(
            self.screenshot(), _SCREEN, _CONFIRM_AREA, success_wait=_CONFIRM_WAIT_S)
        if result.is_success:
            return self.round_success(
                status='已点候选并确认(机械发出,零判效;面板关否归下一帧 analyze_screen)',
                data={'cx': pt.x, 'cy': pt.y}, wait=0)
        return result
