"""主角光环选择画面 op:选光环 + 拖角色入主角槽 + 确认 + 点掉替换弹窗。
归包判据 = 画面 op(对某画面的观察-执行-收工全程),见包 ``__init__`` docstring;
带逐步判效与重试预算是画面 op 的本职,不受 ``actions/`` 动作原语零判效契约约束。
"""
from __future__ import annotations

import time

from cv2.typing import MatLike

from one_dragon.base.controller.drag_timing import DragTiming
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import FindAreaResultEnum, find_area
from sr_od.application.currency_war.obs.cw_aura_select_obs import (
    ROW_BACK,
    ROW_FRONT,
    back_slot_count,
    center_slot_occupied,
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
_SELECT_HERO_SCREEN: str = '货币战争-备战-选择主角'
_SLOT_AREA: str = '槽-中央主角槽'
_CONFIRM_AREA: str = '按钮-确认'
_TITLE_AREA: str = '标识-主角光环标题'
#: 选卡/拖角色的判效证据区:确认钮上方的状态提示条。文案三态
#: (画面 doc《货币战争-主角光环选择》§2.4):
#: 双缺态 = 「尚未选择主角角色和光环」(含「光环」字样);卡选中后 =
#: 「尚未选择角色作为主角」(无「光环」);拖角色入槽后整条消失。
_BANNER_AREA: str = '读区-选择状态'
#: 替换确认弹窗(目标角色身上已带光环时,点确认后弹出)的画面与它的「确认」键 area。
_REPLACE_POPUP_SCREEN: str = '货币战争-主角光环选择-替换确认'
_REPLACE_POPUP_CONFIRM_AREA: str = '按钮-确认'
_REPLACE_POPUP_MARK_AREA: str = '标识-替换确认文案'
_CARD_AREA: dict[str, str] = {'left': '卡-左光环', 'right': '卡-右光环'}
_ROWS: tuple[str, ...] = (ROW_FRONT, ROW_BACK)
#: 变体态「按钮-选择主角」连等封顶(含首发点击;until 等待在框架里 round_wait
#: 无界,节点自设封顶——cw_screen_prep SELECT_HERO_CLICK_MAX 同款口径)。
_VARIANT_CLICK_MAX: int = 3
#: 替换弹窗确认连等封顶(同上口径)。
_REPLACE_CLICK_MAX: int = 3
#: 点确认后的转场等待(弹窗出现 / 回备战动画;画面 doc §3:确认后约 3 秒动画)。
_CONFIRM_TRANSITION_WAIT_S: float = 3.0


class CwSelectProtagonist(CwOperation):
    """主角光环选择画面:选光环卡 → 拖角色入中央主角槽 → 确认 →(可选)点掉替换弹窗。
    起点:「货币战争-主角光环选择」(或其备战变体态入口「货币战争-备战-选择主角」,
    本 op 自动点「选择主角」钮进入);终点:确认生效离开本画面(回备战,或替换弹窗
    被点掉后回备战)。
    消耗:确认后本位面主角绑定生效(不可逆;光环随位面重选)。

    入口锚定(AGENTS §3,fail-closed):首节点 ``check_and_update_current_screen``
    限定 {光环选择, 备战-选择主角} 集合;集合外(含过渡动画帧)显式失败带识别结果,
    过渡动画帧按轮次重判(预算内等动画结束)。

    交互手法(缺一不可):
    - 光环卡选中 = **静态点击卡面**(白框亮起即选中;先选卡才能拖角色)
    - 放主角 = **拖拽**:角色预览卡 → 中央主角槽;点角色/点槽位/点适配头像
      均无效;拖拽源按前后台槽位下标寻址(坐标从画面档槽位 area 现读,
      后台格数按对局状态 ``back_layout`` 选布局档——备战部署同口径)。
      拖拽时序用货币战争拖拽的统一口径(按下先停再移、到点定住再松,
      ``prep_actions`` 常量):不传 timing 时框架是按下即移,游戏还没把角色
      拾起来,拖拽落空。
    - 确认 = **微距拖拽**(按下→横移→抬起):胶囊按钮,静态点击免疫

    判效 = 画面证据(过不了如实重试/失败):
    - 选卡步:横幅「读区-选择状态」离开含「光环」的双缺文案(=「尚未选择
      角色作为主角」,或横幅已消失)——重复点已选卡可能反选,判效先查后点;
    - 拖角色步:中央主角槽占用(灰度标准差过校准阈值,``center_slot_occupied``)。
      边界:槽内已有上一轮主角时,占用证据不区分新旧角色,换主角场景由调用方
      下一帧 ``extras.protagonist`` 对账身份;
    - 确认步:光环标题消失才算生效,重发有预算;随后认替换弹窗在场与否分流。
    - 替换弹窗步:弹窗标记文案消失才算点掉(until_not,带连等封顶)。

    :param aura_side: 选哪张光环卡,'left' 或 'right'(光环池随机,内容调用方读图决策)。
    :param source_row: 目标角色所在行,``'front'``(前排)/ ``'back'``(后台)。
    :param source_slot: 目标角色的槽位号,1 基画面物理槽位(前排 1-4 / 后台 1-N,
        N = 当前后台格数;直接取自 extras.slot_points[row] 元素的 slot)。
        取值时机 = 本 op 执行期现读画面档。
    :param confirm_replace: 确认后弹出替换弹窗时,要不要由本 op 点掉它的确认键。
        True(缺省)= 点;调用方要自己处置弹窗时传 False(弹窗在场时本 op 如实
        报「弹窗交调用方」后结束,不碰弹窗)。

    使用示例(开发 / 测试用):``run_operation`` 传
    ``args={'aura_side': 'left', 'source_row': 'front', 'source_slot': 1}``
    = 选左卡光环、把光环给前排槽 1 的角色,带光环则替换。
    """

    def __init__(self, ctx: SrContext, aura_side: str, source_row: str, source_slot: int,
                 confirm_replace: bool = True):
        CwOperation.__init__(self, ctx, op_name='CW选择主角光环',
                             need_check_game_win=False)
        if aura_side not in _CARD_AREA:
            raise ValueError(f"aura_side 只能是 'left'/'right',得到: {aura_side}")
        if source_row not in _ROWS:
            raise ValueError(
                f'source_row 只能是 {"/".join(_ROWS)},得到: {source_row}')
        if source_slot < 1:
            raise ValueError(f'source_slot 必须 ≥ 1,得到: {source_slot}')
        self.aura_side: str = aura_side
        self.source_row: str = source_row
        self.source_slot: int = source_slot
        self.confirm_replace: bool = confirm_replace
        # 连等封顶计数(until 轮询重入累计;容器实例随 op 生命周期,无跨局残留)
        self._variant_clicks: int = 0
        self._replace_clicks: int = 0

    @operation_node(name='入口锚定', is_start_node=True)
    def anchor_entry(self) -> OperationRoundResult:
        """入口画面锚(fail-closed):限定 {光环选择, 备战-选择主角变体} 集合。
        变体态 = 点「选择主角」钮进光环屏,until 光环屏标题出现才算成功
        (点了≠成了;连等封顶);集合外 = 重判等过渡动画(预算内),耗尽如实失败。"""
        screen = self.last_screenshot
        if screen is None:
            screen = self.screenshot()
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_AURA_SCREEN, _SELECT_HERO_SCREEN])
        if current == _SELECT_HERO_SCREEN:
            self._variant_clicks += 1
            if self._variant_clicks > _VARIANT_CLICK_MAX:
                return self.round_fail(
                    status=f'选择主角钮连等超限(>{_VARIANT_CLICK_MAX}轮,标题未出现)')
            rr = self.round_by_find_and_click_area(
                screen, _SELECT_HERO_SCREEN, '按钮-选择主角',
                pre_delay=0.3, success_wait=2.0, retry_wait=1.0,
                until_find_all=[(_AURA_SCREEN, _TITLE_AREA)])
            if rr.is_success:
                return self.round_success('已从备战变体态进入光环选择画面', wait=0.5)
            return rr
        if current != _AURA_SCREEN:
            # 过渡动画帧认不出画面:按轮重判等动画结束(预算耗尽由框架转 FAIL)
            return self.round_retry(
                status=f'不在选择主角画面(识别={current!r}),等过渡动画后重判',
                wait=1.5)
        return self.round_success('在主角光环选择画面', wait=0.5)

    @node_from(from_name='入口锚定')
    @operation_node(name='点选光环卡')
    def select_aura(self) -> OperationRoundResult:
        """选卡判效 = 横幅离开含「光环」的双缺文案。判效先查后点:已选中
        (含横幅因主角已在槽而消失的「重选光环」形态)就不再点——重复点
        已选卡可能反选;点了不生效(横幅仍是双缺文案)按预算重试。"""
        screen = self.screenshot()
        text = self._banner_text(screen)
        if text is None:
            return self.round_fail(status=f'area 缺失:{_BANNER_AREA}')
        if '光环' not in text:
            return self.round_success(
                status=f'光环卡选中态成立(横幅={text or "消失"})', wait=0.5)
        result = self.round_by_find_and_click_area(
            screen, _AURA_SCREEN, _CARD_AREA[self.aura_side],
            pre_delay=0.5, success_wait=1.0, retry_wait=1.0)
        if not result.is_success:
            return result
        text = self._banner_text(self.screenshot())
        if text is not None and '光环' not in text:
            return self.round_success(
                status=f'已点选光环卡(横幅证据:{text or "消失"})', wait=0.8)
        return self.round_retry(
            status='点卡未生效(横幅仍提示选择光环),重试', wait=1.0)

    @node_from(from_name='点选光环卡')
    @operation_node(name='拖角色入主角槽')
    def drag_protagonist(self) -> OperationRoundResult:
        """拖角色判效 = 中央主角槽占用(拖后现读;槽内仍空 = 拖拽被吞,按预算
        重发)。槽内已有上一轮主角的换人场景占用恒真,身份对账归调用方(类
        docstring 边界行)。"""
        # 抓点 = 画面档槽位 area 中心 + 右半部抓取偏移(读法定义的一部分);
        # 槽位档读不出 / 下标越界 = 显式失败,禁回退到别的槽(抓错角色)。
        rows = read_preview_slot_points(self.ctx, back_slot_count(self.ctx))
        if rows is None:
            return self.round_fail(status='预览槽位档读不出(缺档,禁回退)')
        pts = rows[self.source_row]
        if self.source_slot > len(pts):
            return self.round_fail(
                status=f'{self.source_row} 槽 {self.source_slot} 越界(该排 {len(pts)} 格)')
        source = Point(*pts[self.source_slot - 1])
        slot_rect = self._area_rect(_AURA_SCREEN, _SLOT_AREA)
        if slot_rect is None:
            return self.round_fail(status=f'area 缺失:{_SLOT_AREA}')
        target = slot_rect.center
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
        if center_slot_occupied(self.screenshot(), slot_rect):
            return self.round_success(
                status='已拖入主角槽(中央槽占用画面证据)', wait=0.8)
        return self.round_retry(
            status='拖拽未生效(中央主角槽仍空),重试', wait=1.0)

    @node_from(from_name='拖角色入主角槽')
    @operation_node(name='确认')
    def confirm(self) -> OperationRoundResult:
        """确认判效 = 替换弹窗在场 或 光环标题消失,二者居一才算生效(弹窗态下
        光环标题仍在场——弹窗盖在本画面上,故先查弹窗再查标题)。未生效重发
        有预算;重入时已生效就不再重发,防转场后误发。生效后认弹窗在场与否
        分流:在场走弹窗节点(confirm_replace=False 则如实交调用方),不在场
        = 已回备战。"""
        screen = self.screenshot()
        if self.check_and_update_current_screen(
                screen, screen_name_list=[_REPLACE_POPUP_SCREEN]) \
                != _REPLACE_POPUP_SCREEN:
            if find_area(self.ctx, screen, _AURA_SCREEN, _TITLE_AREA) \
                    == FindAreaResultEnum.TRUE:
                target = self._area_center(_AURA_SCREEN, _CONFIRM_AREA)
                if target is None:
                    return self.round_fail(status=f'area 缺失:{_CONFIRM_AREA}')
                # 胶囊按钮微距拖拽:按下→横移4px→抬起(静态点击免疫)
                self.ctx.controller.drag_to(
                    end=Point(target.x + 4, target.y), start=target, duration=0.35)
                # 等转场:弹窗出来 / 回备战动画都在这段里(画面 doc §3 约 3 秒)
                time.sleep(_CONFIRM_TRANSITION_WAIT_S)
                screen = self.screenshot()
            if find_area(self.ctx, screen, _AURA_SCREEN, _TITLE_AREA) \
                    == FindAreaResultEnum.TRUE:
                return self.round_retry(
                    status='确认未生效(光环标题仍在),重发确认', wait=1.5)
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_REPLACE_POPUP_SCREEN])
        if current == _REPLACE_POPUP_SCREEN:
            if not self.confirm_replace:
                return self.round_success(
                    status='替换弹窗已弹出(confirm_replace=False,交调用方处置)',
                    wait=0)
            return self.round_success('确认生效,弹出替换确认弹窗', wait=0.5)
        return self.round_success('确认生效,已离开光环选择画面(回备战)', wait=1.0)

    @node_from(from_name='确认', status='确认生效,弹出替换确认弹窗')
    @operation_node(name='点替换弹窗确认')
    def click_replace_confirm(self) -> OperationRoundResult:
        """点掉替换弹窗的确认键,判效 = 弹窗标记文案消失(until_not,点了≠成了;
        连等封顶防无界等待)。"""
        self._replace_clicks += 1
        if self._replace_clicks > _REPLACE_CLICK_MAX:
            return self.round_fail(
                status=f'替换弹窗确认连等超限(>{_REPLACE_CLICK_MAX}轮,弹窗未消失)')
        rr = self.round_by_find_and_click_area(
            self.screenshot(), _REPLACE_POPUP_SCREEN, _REPLACE_POPUP_CONFIRM_AREA,
            pre_delay=0.5, success_wait=2.0, retry_wait=1.0,
            until_not_find_all=[(_REPLACE_POPUP_SCREEN, _REPLACE_POPUP_MARK_AREA)])
        if rr.is_success:
            return self.round_success('替换弹窗已点掉(弹窗消失证据),回备战', wait=1.0)
        return rr

    def _banner_text(self, screen: MatLike) -> str | None:
        """读选卡判效横幅(「读区-选择状态」整条拼接);area 缺失 = None
        (调用方显式失败,不把档缺口误判成「横幅消失」)。"""
        rect = self._area_rect(_AURA_SCREEN, _BANNER_AREA)
        if rect is None:
            return None
        items = self.ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=rect)
        return ''.join((it.data or '') for it in items)

    def _area_rect(self, screen_name: str, area_name: str) -> Rect | None:
        screen_info = self.ctx.screen_loader.get_screen(screen_name)
        if screen_info is None:
            return None
        area = next((a for a in screen_info.area_list
                     if a.area_name == area_name), None)
        if area is None or area.pc_rect is None:
            return None
        return area.pc_rect

    def _area_center(self, screen_name: str, area_name: str) -> Point | None:
        rect = self._area_rect(screen_name, area_name)
        if rect is None:
            return None
        return rect.center
