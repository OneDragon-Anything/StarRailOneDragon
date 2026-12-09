"""异相仲裁王棋的裁决象限装配:打开弹窗 → 按位置选增益卡 → 确认装配效果。

起点 = 异相仲裁-王棋编队屏(裁决象限弹窗已打开时也能起跑);
终点 = 异相仲裁-王棋编队屏(增益已装配)。增益名称随期变,只能按位置选。
「按钮-装配效果」与王棋编队屏的「按钮-前往挑战」同位重叠,确认点击设
观察冷却防弹窗延迟关闭时误点发起不可逆战斗。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.context.sr_context import SrContext

_KING_TEAM_SCREEN: str = '异相仲裁-王棋编队'
_QUADRANT_SCREEN: str = '异相仲裁-裁决象限'


class TlAaEquipQuadrant(SrOperation):
    """给异相仲裁王棋的队伍装配一个裁决象限增益(三选一,按位置选)。
    起点:异相仲裁-王棋编队屏(裁决象限弹窗已经打开时也能起跑);终点:异相仲裁-王棋编队屏,增益已装配。
    不消耗游戏资源。

    :param ctx: 上下文
    :param buff_slot: 增益序号,从上往下数,取 1 到 3;增益名称随期变,只能按位置选
    """

    #: 带到达验证的点击连点上限(三步统一写法,`docs/develop/sr_od/application/treasures_lightward/design.md` §3)
    _CLICK_LIMIT: ClassVar[int] = 6

    def __init__(self, ctx: SrContext, buff_slot: int = 1):
        SrOperation.__init__(self, ctx, op_name='异相仲裁 裁决象限装配')
        if not 1 <= buff_slot <= 3:
            raise ValueError(f'buff_slot 须为 1-3(三选一按位置选): {buff_slot}')
        self._buff_slot: int = buff_slot
        # 三个点击计数 op 级跨节点回环保留不清零:弹窗在选卡/确认后反复关闭时
        # 防跨节点无限重开重选,仅 handle_init 重置
        self._open_clicks: int = 0     #: 「按钮-裁决象限加号」已点次数(弹窗认出后清不了,op 级)
        self._select_clicks: int = 0   #: 「卡片-增益N」已选次数(选卡后弹窗消失防无限重选)
        self._confirm_clicks: int = 0  #: 「按钮-装配效果」已点次数(>0 且回到王棋编队屏才算装配完成)
        self._confirm_cooldown: bool = False  #: 确认观察冷却:刚点完装配效果,下一轮认出弹窗只看不点

    def handle_init(self) -> None:
        """每次 execute 前重置跨轮状态(操作可重复使用)。"""
        self._open_clicks = 0
        self._select_clicks = 0
        self._confirm_clicks = 0
        self._confirm_cooldown = False

    @node_from(from_name='选择增益卡片', status='POPUP_CLOSED')
    @node_from(from_name='确认装配效果', status='POPUP_CLOSED')
    @operation_node(name='打开裁决象限', is_start_node=True, node_max_retry_times=6)
    def _open_quadrant(self) -> OperationRoundResult:
        """弹窗已开直接放行;否则点王棋编队屏的加号开弹窗(连点上限 6 次)。

        三步统一写法:先验到达证据(框架认出裁决象限弹窗,在王棋编队屏上恒为假),
        再查上限,最后才点(不传 until,到达验证由下一轮本节点开头完成)。"""
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_QUADRANT_SCREEN, _KING_TEAM_SCREEN])
        if current == _QUADRANT_SCREEN:
            return self.round_success('POPUP_OPEN', wait=0.5)
        if current == _KING_TEAM_SCREEN:
            if self._open_clicks >= self._CLICK_LIMIT:
                return self.round_fail(
                    f'点了 {self._open_clicks} 次「按钮-裁决象限加号」，裁决象限弹窗未打开')
            result = self.round_by_find_and_click_area(
                screen, _KING_TEAM_SCREEN, '按钮-裁决象限加号',
                pre_delay=0.3, retry_wait=1.5)
            if result.is_success:
                self._open_clicks += 1
                return self.round_wait(
                    f'已点裁决象限加号({self._open_clicks})', wait=1.5)
            return result
        return self.round_retry('不在王棋编队屏也非裁决象限弹窗', wait=1.5)

    @node_from(from_name='打开裁决象限', status='POPUP_OPEN')
    @operation_node(name='选择增益卡片', node_max_retry_times=6)
    def _select_card(self) -> OperationRoundResult:
        """弹窗开着就点指定位置的三选一增益卡(连点上限 6 次,防弹窗反复关闭无限重选)。"""
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_QUADRANT_SCREEN, _KING_TEAM_SCREEN])
        if current == _QUADRANT_SCREEN:
            if self._select_clicks >= self._CLICK_LIMIT:
                return self.round_fail(
                    f'已选增益卡片 {self._select_clicks} 次，弹窗在确认装配前反复关闭')
            result = self.round_by_find_and_click_area(
                screen, _QUADRANT_SCREEN, f'卡片-增益{self._buff_slot}',
                pre_delay=0.3, retry_wait=1.5)
            if result.is_success:
                self._select_clicks += 1
                return self.round_success('CARD_SELECTED', wait=0.8)
            return result
        if current == _KING_TEAM_SCREEN:
            # 弹窗在选卡前意外关闭:退回打开节点重开(_open_clicks 保留,吃上限)
            return self.round_success('POPUP_CLOSED', wait=1.2)
        return self.round_retry('选卡时既非裁决象限弹窗也非王棋编队屏', wait=1.2)

    @node_from(from_name='选择增益卡片', status='CARD_SELECTED')
    @operation_node(name='确认装配效果', node_max_retry_times=6)
    def _confirm_equip(self) -> OperationRoundResult:
        """点「按钮-装配效果」并等弹窗自动关闭回到王棋编队屏。

        未点过确认就见到王棋编队屏绝不判成功(弹窗在选卡后异常消失 = 白选),
        退回打开节点重开重选;「按钮-装配效果」与王棋「按钮-前往挑战」同位重叠,
        点完一次后下一轮认出弹窗先只观察(冷却),保证两次确认点击至少隔 3 秒。"""
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_KING_TEAM_SCREEN, _QUADRANT_SCREEN])
        if current == _KING_TEAM_SCREEN:
            if self._confirm_clicks > 0:
                return self.round_success('装配完成', wait=1)
            return self.round_success('POPUP_CLOSED', wait=1.2)
        if current == _QUADRANT_SCREEN:
            if self._confirm_cooldown:
                # 只观察不再点击(不加计数):两次确认点击间隔至少 3 秒
                self._confirm_cooldown = False
                return self.round_wait('装配后弹窗未关,观察一轮', wait=1.5)
            if self._confirm_clicks >= self._CLICK_LIMIT:
                return self.round_fail(
                    f'点了 {self._confirm_clicks} 次「按钮-装配效果」，裁决象限弹窗未关闭')
            result = self.round_by_find_and_click_area(
                screen, _QUADRANT_SCREEN, '按钮-装配效果',
                pre_delay=0.3, retry_wait=1)
            if result.is_success:
                self._confirm_clicks += 1
                self._confirm_cooldown = True
                return self.round_wait(
                    f'已点装配效果({self._confirm_clicks})', wait=1.5)
            return result
        return self.round_retry('确认装配时既非王棋编队屏也非裁决象限弹窗', wait=1.2)
