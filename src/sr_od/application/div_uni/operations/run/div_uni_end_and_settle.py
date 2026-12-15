from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniEndAndSettle(SrOperation):
    """结束当前差分宇宙对局并结算:打开暂停菜单、点「结束并结算」、确认,
    看完结算页点「返回主界面」,停在差分宇宙入口。
    起点:差分宇宙-探索(对局探索)或差分宇宙-暂停菜单;终点:差分宇宙(入口)。
    副作用:不可逆——本局进度清空,按当前进度结算奖励(拟合值、积分、解锁材料)。
    """

    STATUS_AT_PAUSE_MENU: ClassVar[str] = '在暂停菜单'
    STATUS_AT_EXPLORE: ClassVar[str] = '在对局探索'
    STATUS_MENU_OPENED: ClassVar[str] = '已打开暂停菜单'
    STATUS_SETTLE_CLICKED: ClassVar[str] = '已点结束并结算'
    STATUS_CONFIRMED: ClassVar[str] = '已确认结算'
    STATUS_BACK_ENTRY: ClassVar[str] = '已回到差分宇宙入口'

    #: 各跳连等封顶(轮):带 until 的点击锚一直等不到时,框架 round_wait 无界
    MAX_OPEN_MENU_WAITS: ClassVar[int] = 5  # 打开菜单通常 1 秒内
    MAX_SETTLE_WAITS: ClassVar[int] = 5  # 菜单点结算后弹窗通常 1 秒内
    # 点确认后等结算页的连等封顶(轮):单轮 1.5 秒、共约 18 秒;实测加载约 8 秒,
    # 按 15 秒左右留余量,且要大于本节点重试上限(10),连等才能与重试分开算
    MAX_CONFIRM_WAITS: ClassVar[int] = 12
    MAX_BACK_WAITS: ClassVar[int] = 10  # 返回主界面后入口页加载留余量

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 结束并结算')
        # 各点击节点的连等计数,推进到下一节点时由下一节点归零
        self._open_menu_waits: int = 0
        self._settle_waits: int = 0
        self._confirm_waits: int = 0
        self._back_waits: int = 0

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-暂停菜单', '差分宇宙-探索'])
        if screen_name == '差分宇宙-暂停菜单':
            return self.round_success(status=DivUniEndAndSettle.STATUS_AT_PAUSE_MENU)
        if screen_name == '差分宇宙-探索':
            return self.round_success(status=DivUniEndAndSettle.STATUS_AT_EXPLORE)
        return self.round_fail(status='起点不对,只支持对局探索画面或暂停菜单')

    @node_from(from_name='起点判定', status=STATUS_AT_EXPLORE)
    @operation_node(name='打开暂停菜单', node_max_retry_times=5)
    def open_pause_menu(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 框架的 until 等待不计重试预算,锚一直等不到会无限点,连等封顶兜底
        self._open_menu_waits += 1
        if self._open_menu_waits > DivUniEndAndSettle.MAX_OPEN_MENU_WAITS:
            return self.round_fail(
                status=f'点暂停菜单图标后菜单未打开,连续等待 {self._open_menu_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-探索', '按钮-暂停菜单',
            until_find_all=[('差分宇宙-暂停菜单', '菜单-暂离')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            self._open_menu_waits = 0
            return self.round_success(status=DivUniEndAndSettle.STATUS_MENU_OPENED)
        return result

    @node_from(from_name='打开暂停菜单', status=STATUS_MENU_OPENED)
    @node_from(from_name='起点判定', status=STATUS_AT_PAUSE_MENU)
    @operation_node(name='点结束并结算', node_max_retry_times=5)
    def click_settle(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._settle_waits += 1
        if self._settle_waits > DivUniEndAndSettle.MAX_SETTLE_WAITS:
            return self.round_fail(
                status=f'点「结束并结算」后确认弹窗未出现,连续等待 {self._settle_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-暂停菜单', '菜单-结束并结算',
            until_find_all=[('差分宇宙-结束并结算确认', '文本-确定要结束进程吗')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            self._settle_waits = 0
            return self.round_success(status=DivUniEndAndSettle.STATUS_SETTLE_CLICKED)
        return result

    @node_from(from_name='点结束并结算', status=STATUS_SETTLE_CLICKED)
    @operation_node(name='点确认', node_max_retry_times=10)
    def click_confirm(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 已点过确认:按钮随弹窗消失、结算页要数秒才出来,重试必落空——
        # 这里自己数轮数连等(round_wait 不计重试预算),不靠节点重试等加载
        if self.node_clicked:
            if self.round_by_find_area(screen, '差分宇宙-结算', '文本-分析报告').is_success:
                self._confirm_waits = 0
                return self.round_success(status=DivUniEndAndSettle.STATUS_CONFIRMED)
            self._confirm_waits += 1
            if self._confirm_waits > DivUniEndAndSettle.MAX_CONFIRM_WAITS:
                return self.round_fail(
                    status=f'确认后结算页未出现,连续等待 {self._confirm_waits} 轮')
            return self.round_wait(status='结算页加载中', wait=1.5)
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-结束并结算确认', '按钮-确认',
            pre_delay=0.3, success_wait=2, retry_wait=1)
        if result.is_success:
            # until 的成功等待已在点击函数里睡过(success_wait=2),这里不再补等
            return self.round_wait(status='已点确认,等结算页加载')
        return result

    @node_from(from_name='点确认', status=STATUS_CONFIRMED)
    @operation_node(name='点返回主界面', node_max_retry_times=10)
    def click_back(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._back_waits += 1
        if self._back_waits > DivUniEndAndSettle.MAX_BACK_WAITS:
            return self.round_fail(
                status=f'点「返回主界面」后入口页未出现,连续等待 {self._back_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-结算', '按钮-返回主界面',
            until_find_all=[('差分宇宙', '标题-差分宇宙')],
            pre_delay=0.3, success_wait=2, retry_wait=1)
        if result.is_success:
            # until 的成功等待已在点击函数里睡过(success_wait=2),换状态不再补等
            return self.round_success(status=DivUniEndAndSettle.STATUS_BACK_ENTRY)
        return result
