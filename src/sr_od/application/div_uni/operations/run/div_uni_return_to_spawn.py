from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.div_uni.operations.entry.div_uni_continue_run import (
    DivUniContinueRun,
)
from sr_od.application.div_uni.operations.entry.div_uni_enter import DivUniEnter
from sr_od.application.div_uni.operations.entry.div_uni_temporarily_leave import (
    DivUniTemporarilyLeave,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import EXPLORE_SCREEN
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniReturnToSpawn(SrOperation):
    """在对局里用「暂离 → 进入 → 继续进度」回到这一站的出生点,对局进度保留。
    做法:暂离回大世界,从星际和平指南重新进入差分宇宙,继续当前对局;
    继续进度后人物回到出生点、朝向重置成正对随意门。
    起点:差分宇宙-探索(对局探索)或差分宇宙-暂停菜单;别的画面失败。
    终点:差分宇宙-探索(人在出生点)。
    副作用:不消耗任何东西——对局进度、秘技点、宇宙碎片都保留,暂离再继续
    不清进度;人物位置和朝向重置。耗时约 40 秒(暂离、进入、继续进度三次
    画面跳转,加出生动画等待)。
    只支持常规演算的对局:「继续进度」只支持常规演算(周期演算不支持)。
    经 MCP 跑要用不等待结果的方式发起(block=false),再用 get_run_status
    取结果。
    """

    STATUS_IN_EXPLORE: ClassVar[str] = '在对局探索'
    STATUS_IN_PAUSE_MENU: ClassVar[str] = '在暂停菜单'
    STATUS_LEFT_WORLD: ClassVar[str] = '已暂离回大世界'
    STATUS_AT_ENTRY: ClassVar[str] = '已到差分宇宙入口'
    #: 成功收场状态:继续进度完成,人在出生点
    STATUS_RETURNED: ClassVar[str] = '已回出生点'

    #: 继续进度完成后等出生动画的时间(秒)
    SPAWN_SETTLE_WAIT: ClassVar[float] = 2.0

    #: 起点判定连对局探索都认不出时的重试轮数
    #: (这张画面的标志线上有过连续几帧漏认的记录)
    START_MAX_RETRY: ClassVar[int] = 3

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 回到出生点')

    @operation_node(name='起点判定', is_start_node=True, node_max_retry_times=START_MAX_RETRY)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN, '差分宇宙-暂停菜单'])
        if screen_name == EXPLORE_SCREEN:
            return self.round_success(status=DivUniReturnToSpawn.STATUS_IN_EXPLORE)
        if screen_name == '差分宇宙-暂停菜单':
            return self.round_success(status=DivUniReturnToSpawn.STATUS_IN_PAUSE_MENU)
        # 这张画面的标志线上有过连续几帧漏认的记录,用节点重试预算再看几轮
        return self.round_retry(
            status='起点不对或画面未认出,应在差分宇宙-探索或暂停菜单,再看一轮', wait=1)

    @node_from(from_name='起点判定', status=STATUS_IN_EXPLORE)
    @node_from(from_name='起点判定', status=STATUS_IN_PAUSE_MENU)
    @operation_node(name='暂离')
    def temporarily_leave(self) -> OperationRoundResult:
        sub_op = DivUniTemporarilyLeave(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=DivUniReturnToSpawn.STATUS_LEFT_WORLD)
        return self.round_fail(status=op_result.status)

    @node_from(from_name='暂离')
    @operation_node(name='进入')
    def enter_div_uni(self) -> OperationRoundResult:
        sub_op = DivUniEnter(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=DivUniReturnToSpawn.STATUS_AT_ENTRY)
        return self.round_fail(status=op_result.status)

    @node_from(from_name='进入')
    @operation_node(name='继续进度')
    def continue_run(self) -> OperationRoundResult:
        sub_op = DivUniContinueRun(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            # 出生动画还没播完,等它结束再收场(人在出生点、朝向正对门)
            return self.round_success(status=DivUniReturnToSpawn.STATUS_RETURNED,
                                      wait=DivUniReturnToSpawn.SPAWN_SETTLE_WAIT)
        return self.round_fail(status=op_result.status)
