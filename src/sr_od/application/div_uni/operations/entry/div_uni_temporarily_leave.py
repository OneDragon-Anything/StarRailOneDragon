from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniTemporarilyLeave(SrOperation):
    """在对局探索画面打开暂停菜单、点「暂离」,回到大世界;对局进度保留。
    起点:差分宇宙-探索(对局探索)或差分宇宙-暂停菜单;终点:大世界-普通。
    战斗中、选站点卡等画面不在本 op 范围;「暂离」当前版本没有确认弹窗。
    """

    STATUS_AT_WORLD: ClassVar[str] = '已回大世界'

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='暂离差分宇宙')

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
        if self.round_by_find_area(screen, '差分宇宙-暂停菜单', '菜单-暂离').is_success:
            return self.round_success()
        # 对局探索是 3D 画面,打开手机暂停菜单没有屏上控件,只能按键 ESC
        # (理由同大世界 OpenPhoneMenu);打开后一律点屏上的控件
        self.ctx.controller.esc()
        return self.round_retry('已按 ESC,等待暂停菜单', wait=2)

    @node_from(from_name='打开暂停菜单')
    @node_from(from_name='起点判定', status='在暂停菜单')
    @operation_node(name='点暂离', node_max_retry_times=5)
    def go_leave(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 终点验证必须同时带两条消失证据:对局探索画面上大世界-普通的标志(右上
        # 背包图标)也在、且菜单可能被别的原因关掉——「暂离」消失 + 对局独有的
        # 「楼层类型」消失,两条都满足才算回大世界(防误判成功)
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-暂停菜单', '菜单-暂离',
            until_find_all=[('大世界-普通', '右上图标-背包')],
            until_not_find_all=[('差分宇宙-暂停菜单', '菜单-暂离'),
                                ('差分宇宙-探索', '楼层类型')],
            pre_delay=0.3, success_wait=3, retry_wait=1)
