"""主角光环选择 op(选光环 + 拖角色入主角槽 + 确认;公用底层动作原语)。
与 ``cw_op/`` 域耦合动作 op 的分界见包 ``__init__`` docstring。
"""
from __future__ import annotations

import time

from one_dragon.base.controller.drag_timing import DragTiming
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.obs.cw_aura_select_obs import (
    ROW_BACK,
    ROW_FRONT,
    back_slot_count,
    read_preview_slot_points,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.prep_actions import (
    PREP_DRAG_SETTLE_WAIT_S,
    TOOL_DRAG_MOVE_DURATION_S,
    TOOL_DRAG_POST_WAIT_S,
    TOOL_DRAG_PRESS_WAIT_S,
)
from sr_od.context.sr_context import SrContext

_AURA_SCREEN: str = '货币战争-主角光环选择'
_SLOT_AREA: str = '槽-中央主角槽'
_CONFIRM_AREA: str = '按钮-确认'
#: 替换确认弹窗(目标角色身上已带光环时,点确认后弹出)的画面与它的「确认」键 area。
_REPLACE_POPUP_SCREEN: str = '货币战争-主角光环选择-替换确认'
_REPLACE_POPUP_CONFIRM_AREA: str = '按钮-确认'
_CARD_AREA: dict[str, str] = {'left': '卡-左光环', 'right': '卡-右光环'}
_ROWS: tuple[str, ...] = (ROW_FRONT, ROW_BACK)


class CwSelectProtagonist(CwOperation):
    """主角光环选择画面:选光环卡 → 拖角色入中央主角槽 → 确认 →(可选)点替换弹窗的确认。
    起点/终点:货币战争-主角光环选择(画面自身;确认后回备战画面,由调用方观察)。
    消耗:确认后本位面主角绑定生效(不可逆;光环随位面重选)。

    交互手法(双局实机沉淀,缺一不可):
    - 光环卡选中 = **静态点击卡面**(白框亮起即选中;先选卡才能拖角色)
    - 放主角 = **拖拽**:角色预览卡 → 中央主角槽;点角色/点槽位/点适配头像
      均无效;拖拽源按前后台槽位下标寻址(坐标从画面档槽位 area 现读,
      后台格数按对局状态 ``back_layout`` 选布局档——备战部署同口径)。
      拖拽时序用货币战争拖拽的统一口径(按下先停再移、到点定住再松,
      ``prep_actions`` 常量):不传 timing 时框架是按下即移,游戏还没把角色
      拾起来,拖拽落空。
    - 确认 = **微距拖拽**(按下→横移→抬起):胶囊按钮,静态点击免疫
    - 非适配角色也可放置(无阻拦);三样缺一确认键置灰
    - 目标角色身上已带光环时,点确认后弹「是否替换该角色原有光环?」确认
      弹窗(画面「货币战争-主角光环选择-替换确认」):确认 = 替换并完成;
      取消 = 留在本画面。

    第四步「点替换弹窗的确认」不做识别、固定位置普通点击——它只在「无论弹窗
    出没出来这一下都无害」时才合进本 op:弹窗出来 = 点中它的确认键(替换);
    弹窗没出来 = 确认已生效、画面已回备战,该位置是备战后排的一张角色卡,
    普通点击只打开角色详情浮层(流程框架本来就处理这类浮层),不改变局面。
    用普通点击不用微距拖拽:微距拖拽落在备战角色卡上会被当成拖角色。

    :param aura_side: 选哪张光环卡,'left' 或 'right'(光环池随机,内容调用方读图决策)。
    :param source_row: 目标角色所在行,``'front'``(前排)/ ``'back'``(后台)。
    :param source_idx: 目标角色的槽位号,1 基画面物理槽位(前排 1-4 / 后台 1-N,
        N = 当前后台格数;排内从左到右)。取值时机 = 本 op 执行期现读画面档。
    :param confirm_replace: 确认后要不要再点一下替换弹窗的确认键位置。True(缺省)
        = 点——目标角色带光环时替换;调用方要自己处置弹窗时传 False。

    使用示例(开发 / 测试用):``run_operation`` 传
    ``args={'aura_side': 'left', 'source_row': 'front', 'source_idx': 1}``
    = 选左卡光环、把光环给前排槽 1 的角色,带光环则替换。
    """

    def __init__(self, ctx: SrContext, aura_side: str, source_row: str, source_idx: int,
                 confirm_replace: bool = True):
        CwOperation.__init__(self, ctx, op_name='CW选择主角光环',
                             need_check_game_win=False)
        if aura_side not in _CARD_AREA:
            raise ValueError(f"aura_side 只能是 'left'/'right',得到: {aura_side}")
        if source_row not in _ROWS:
            raise ValueError(
                f"source_row 只能是 {'/'.join(_ROWS)},得到: {source_row}")
        if source_idx < 1:
            raise ValueError(f'source_idx 必须 ≥ 1,得到: {source_idx}')
        self.aura_side: str = aura_side
        self.source_row: str = source_row
        self.source_idx: int = source_idx
        self.confirm_replace: bool = confirm_replace

    @operation_node(name='点选光环卡', is_start_node=True)
    def select_aura(self) -> OperationRoundResult:
        return self.round_by_find_and_click_area(
            self.last_screenshot, _AURA_SCREEN, _CARD_AREA[self.aura_side],
            success_wait=1)

    @node_from(from_name='点选光环卡')
    @operation_node(name='拖角色入主角槽')
    def drag_protagonist(self) -> OperationRoundResult:
        # 抓点 = 画面档槽位 area 中心 + 右半部抓取偏移(读法定义的一部分);
        # 槽位档读不出 / 下标越界 = 显式失败,禁回退到别的槽(抓错角色)。
        rows = read_preview_slot_points(self.ctx, back_slot_count(self.ctx))
        if rows is None:
            return self.round_fail(status='预览槽位档读不出(缺档,禁回退)')
        pts = rows[self.source_row]
        if self.source_idx > len(pts):
            return self.round_fail(
                status=f'{self.source_row} 槽 {self.source_idx} 越界(该排 {len(pts)} 格)')
        source = Point(*pts[self.source_idx - 1])
        target = self._area_center(_AURA_SCREEN, _SLOT_AREA)
        if target is None:
            return self.round_fail(status=f'area 缺失:{_SLOT_AREA}')
        # 光标先到起点停稳再按下(从上一处滑过来的途中按下会被吞);
        # 时序 = 按下先停 TOOL_DRAG_PRESS_WAIT_S 再移,到点定住再松(框架常量)。
        self.ctx.controller.mouse_move(source)
        time.sleep(PREP_DRAG_SETTLE_WAIT_S)
        self.ctx.controller.drag_to(
            start=source, end=target,
            timing=DragTiming(press_wait=TOOL_DRAG_PRESS_WAIT_S,
                              move_duration=TOOL_DRAG_MOVE_DURATION_S,
                              release_wait=PcControllerBase.SLEEP_BEFORE_DRAG_END))
        time.sleep(TOOL_DRAG_POST_WAIT_S)
        return self.round_success(status='已拖入主角槽(机械发出,零判效)', wait=0)

    @node_from(from_name='拖角色入主角槽')
    @operation_node(name='确认')
    def confirm(self) -> OperationRoundResult:
        target = self._area_center(_AURA_SCREEN, _CONFIRM_AREA)
        if target is None:
            return self.round_fail(status=f'area 缺失:{_CONFIRM_AREA}')
        # 胶囊按钮微距拖拽:按下→横移4px→抬起(静态点击免疫,双机实机实证)
        self.ctx.controller.drag_to(
            end=Point(target.x + 4, target.y), start=target, duration=0.35)
        # 等转场:弹窗出来 / 回备战动画都在这段里
        return self.round_success(
            status='已微距拖拽确认(机械发出,零判效;落位归下一帧观察)', wait=2)

    @node_from(from_name='确认')
    @operation_node(name='点替换弹窗确认')
    def click_replace_confirm(self) -> OperationRoundResult:
        """固定位置普通点击(不识别弹窗在不在):弹窗在 = 替换;弹窗不在 = 已回备战,
        该位置是后排角色卡,普通点击只开详情浮层。参数 ``confirm_replace`` 为假时跳过。
        方法名不与参数同名:实例属性会盖住同名节点方法,框架找不到节点、op 在上一步就结束。"""
        if not self.confirm_replace:
            return self.round_success('不点替换弹窗确认(参数关闭)', wait=0)
        target = self._area_center(_REPLACE_POPUP_SCREEN, _REPLACE_POPUP_CONFIRM_AREA)
        if target is None:
            return self.round_fail(
                status=f'area 缺失:{_REPLACE_POPUP_SCREEN}.{_REPLACE_POPUP_CONFIRM_AREA}')
        self.ctx.controller.click(target)
        return self.round_success('已点替换弹窗确认位(固定位置,零判效)', wait=2)

    def _area_center(self, screen_name: str, area_name: str) -> Point | None:
        screen_info = self.ctx.screen_loader.get_screen(screen_name)
        if screen_info is None:
            return None
        target = next((a for a in screen_info.area_list
                       if a.area_name == area_name), None)
        if target is None or target.pc_rect is None:
            return None
        return target.pc_rect.center
