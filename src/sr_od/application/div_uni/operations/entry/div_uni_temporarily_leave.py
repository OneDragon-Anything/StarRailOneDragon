from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniTemporarilyLeave(SrOperation):
    """在对局里打开暂停菜单、点「暂离」,回到大世界;对局进度保留。
    起点:差分宇宙-探索(对局探索)或差分宇宙-暂停菜单;终点:大世界-普通。
    战斗中、选卡画面不在本 op 范围;「暂离」当前版本没有确认弹窗。
    落点验证两个条件分别判、都要满足:大世界标志出现,且对局探索的
    「楼层类型」不在(对局探索画面上大世界的标志也在,不能只看一个)。
    """

    STATUS_AT_WORLD: ClassVar[str] = '已回大世界'

    #: 打开暂停菜单节点连等封顶(轮):点图标后菜单通常 1 秒内
    MAX_OPEN_MENU_WAITS: ClassVar[int] = 5
    #: 点暂离节点连等封顶(轮):回大世界过渡通常 2 秒内
    MAX_LEAVE_WAITS: ClassVar[int] = 8

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='暂离差分宇宙')
        self._open_menu_waits: int = 0  # 打开暂停菜单节点的连等轮数
        self._leave_waits: int = 0  # 点暂离节点的连等轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-暂停菜单', '差分宇宙-探索'])
        if screen_name == '差分宇宙-暂停菜单':
            return self.round_success(status='在暂停菜单')
        if screen_name == '差分宇宙-探索':
            return self.round_success(status='在对局探索')
        return self.round_fail(status='起点不对,只支持对局探索画面或暂停菜单')

    @node_from(from_name='起点判定', status='在对局探索')
    @operation_node(name='打开暂停菜单', node_max_retry_times=5)
    def open_pause_menu(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点左上角面板的退出图标开菜单(画面档 pc_alt=true,点击自动带 Alt);
        # 不用键盘 ESC(前向兼容手机模拟器)。连等封顶:until 等待不计重试预算,
        # 锚一直等不到会无限点
        self._open_menu_waits += 1
        if self._open_menu_waits > DivUniTemporarilyLeave.MAX_OPEN_MENU_WAITS:
            return self.round_fail(
                status=f'点暂停菜单图标后菜单未打开,连续等待 {self._open_menu_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-探索', '按钮-暂停菜单',
            until_find_all=[('差分宇宙-暂停菜单', '菜单-暂离')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            self._open_menu_waits = 0
        return result

    @node_from(from_name='打开暂停菜单')
    @node_from(from_name='起点判定', status='在暂停菜单')
    @operation_node(name='点暂离', node_max_retry_times=5)
    def go_leave(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 只带一组消失锚(两条都要消失);出现证据由下一个节点分别判。
        # 消失锚里带「楼层类型」:菜单可能被别的原因关掉回探索,只看暂离消失会假成功
        self._leave_waits += 1
        if self._leave_waits > DivUniTemporarilyLeave.MAX_LEAVE_WAITS:
            return self.round_fail(
                status=f'点暂离后未离开对局,连续等待 {self._leave_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-暂停菜单', '菜单-暂离',
            until_not_find_all=[('差分宇宙-暂停菜单', '菜单-暂离'),
                                ('差分宇宙-探索', '楼层类型')],
            pre_delay=0.3, success_wait=2, retry_wait=1)
        if result.is_success:
            self._leave_waits = 0
        return result

    @node_from(from_name='点暂离')
    @operation_node(name='验落点', node_max_retry_times=10)
    def check_landing(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 两个条件在代码里分别判、都要满足(不靠 until 两组,框架两组是「任一满足」)
        world_flag = self.round_by_find_area(screen, '大世界-普通', '右上图标-背包')
        if not world_flag.is_success:
            return self.round_retry(status='没回到大世界,大世界标志未出现', wait=1)
        floor_gone = self.round_by_find_area(screen, '差分宇宙-探索', '楼层类型')
        if floor_gone.is_success:
            return self.round_retry(status='大世界标志已现,但对局画面元素仍在', wait=1)
        return self.round_success(status=DivUniTemporarilyLeave.STATUS_AT_WORLD)
