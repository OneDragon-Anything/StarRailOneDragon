"""奇兽花园选择面板:点「刷新」换一批候选(公用底层动作原语;MCP agent 直调)。
与 ``cw_op/`` 域耦合动作 op 的分界见包 ``__init__`` docstring;bot 侧刷新链内置于画面 op(刷新即终结)。
"""
from __future__ import annotations

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

_SCREEN: str = '货币战争-备战-奇兽花园选择'
_REFRESH_AREA: str = '按钮-刷新'

#: 刷新点击后的固定等待(候选换牌动画;零判效)。
_REFRESH_WAIT_S: float = 1.5


class CwChimeraPanelRefresh(CwOperation):
    """奇兽花园选择面板:单击「刷新」一次 + 固定等待(零判效、零重试)。
    起点/终点:货币战争-备战-奇兽花园选择(招聘面板;道具使用面板没有刷新钮)。
    消耗:用掉一次刷新剩余次数。

    注意事项:
    - 刷新钮只在 5 档起出现(3 档面板整块没有刷新区);不在场时本 op 显式失败,零点击;
    - 刷新用完时钮置灰、文字不变,点了没反应——调用方先看 extras ``refresh_left``,为 0 或 null 别调;
    - 调用后 ``analyze_screen`` 看 ``candidates`` 是否变化、``refresh_left`` 是否减一。
    开着「详情」浮层时别调(点击会落在浮层下)。

    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='奇兽花园面板刷新',
                             need_check_game_win=False)

    @operation_node(name='刷新', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口画面锚(防 bug 守卫)→ 点「刷新」(area 不在场 = round_fail 带画面名与 area 名)。"""
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(screen, screen_name_list=[_SCREEN])
        if name != _SCREEN:
            return self.round_fail(
                status=f'不在奇兽花园选择画面(识别={name!r}),零点击')
        result = self.round_by_find_and_click_area(
            self.screenshot(), _SCREEN, _REFRESH_AREA, success_wait=_REFRESH_WAIT_S)
        if result.is_success:
            return self.round_success(
                status='已点刷新(机械发出,零判效;候选是否换牌归下一帧 analyze_screen)', wait=0)
        return result
