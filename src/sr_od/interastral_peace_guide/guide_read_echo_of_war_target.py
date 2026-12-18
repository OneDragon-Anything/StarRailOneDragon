import time
from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.echo_of_war_target_reader import (
    EchoOfWarTargetReading,
    EchoOfWarTargetState,
    read_echo_of_war_target,
)
from sr_od.interastral_peace_guide.guid_choose_tab import GuideChooseTab
from sr_od.interastral_peace_guide.guide_choose_category import GuideChooseCategory
from sr_od.interastral_peace_guide.guide_enter_cultivation_target_row import (
    BACK_TO_TOP_DRAG_INSET,
    BACK_TO_TOP_DRAG_TIMES,
)
from sr_od.interastral_peace_guide.open_guide import GuideOpen
from sr_od.operations.sr_operation import SrOperation


def _reading_data(reading: EchoOfWarTargetReading) -> dict[str, str]:
    """读取结果转运行结果 data:mission_id 是指南关卡的 ID,对不上是空串"""
    return {
        'boss_name': reading.boss_name,
        'mission_id': reading.mission.unique_id if reading.mission is not None else '',
        'detail': reading.detail,
    }


class GuideReadEchoOfWarTarget(SrOperation):
    """读星际和平指南「生存索引」里「历战余响」分类页的页顶,报告游戏里有没有设培养目标、设了的话页签第一行是哪个周本。
    起点:任意可控画面(指南没开就先打开);终点:指南-生存索引(左列选中「历战余响」、右栏在页顶),指南开着。
    副作用:无——只导航、拖动列表、读屏,不点任何「进入」,不消耗开拓力和本周奖励次数。
    认法:只看右栏在不在页顶、左下角是「添加培养目标」还是「更换培养目标」。设了培养目标时页签第一行就是培养目标的周本(一个目标只有一个周本),
        这时读第一行的名字对到指南数据,只用来取配队支援和记数,对不上也照打;本操作单元不认首行名字右边的小圆图标。
    成功结束时 status 是三个之一:没有培养目标 / 培养目标需要周本(首行名字对不上指南数据时也是这一种,这时关卡是空) /
        页签没读出来(不在页顶、左下角的培养目标按钮没认出,重试以后仍然如此)。
    返回数据 data 是一个字典:boss_name 首行名字识别出的文字(没读是空串);mission_id 对上的指南关卡 ID(对不上是空串);detail 一句说明。

    :param ctx: 上下文。没有业务参数,构造函数只有 ctx。
    """

    STATUS_NO_TARGET: ClassVar[str] = '没有培养目标'
    STATUS_NEEDED: ClassVar[str] = '培养目标需要周本'
    STATUS_UNREADABLE: ClassVar[str] = '页签没读出来'

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name=gt('指南历战余响读培养目标'))

        self.reading: EchoOfWarTargetReading | None = None  # 读取结果;页签没读出来时保持 None

    @operation_node(name='打开指南', is_start_node=True)
    def open_guide(self) -> OperationRoundResult:
        op = GuideOpen(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开指南')
    @operation_node(name='选择TAB')
    def choose_tab(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        op = GuideChooseTab(self.ctx, tab)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择TAB')
    @operation_node(name='选择分类')
    def choose_category(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name(gt('生存索引', 'game'))
        category = self.ctx.guide_data.best_match_category_by_name(gt('历战余响', 'game'), tab)
        op = GuideChooseCategory(self.ctx, category)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择分类')
    @operation_node(name='回到页顶')
    def back_to_top(self) -> OperationRoundResult:
        # 列表有惯性,最后一次拖完多等一秒再进下一节点
        list_area = self.ctx.screen_loader.get_area('星际和平指南', '副本列表')
        x: int = list_area.rect.center.x
        point_from = Point(x, list_area.rect.y1 + BACK_TO_TOP_DRAG_INSET)
        point_to = Point(x, list_area.rect.y2 - BACK_TO_TOP_DRAG_INSET)
        for _ in range(BACK_TO_TOP_DRAG_TIMES):
            self.ctx.controller.drag_to(point_to, point_from, duration=0.3)
            time.sleep(0.3)
        return self.round_success(wait=1)

    @node_from(from_name='回到页顶')
    @operation_node(name='读取并判定', node_max_retry_times=5)
    def read_and_judge(self) -> OperationRoundResult:
        screen = self.last_screenshot

        reading: EchoOfWarTargetReading = read_echo_of_war_target(self.ctx, screen)
        log.info('历战余响页签读取 %s 首行名字[%s] 重试 %s/%s',
                 reading.detail, reading.boss_name,
                 self.node_retry_times + 1, self.node_max_retry_times)

        if reading.state == EchoOfWarTargetState.UNREADABLE:
            if self.node_retry_times >= self.node_max_retry_times:
                self.save_screenshot(prefix='读取并判定')
                return self.round_success(status=self.STATUS_UNREADABLE, data=_reading_data(reading))
            return self.round_retry(wait=1)

        self.reading = reading
        status: str = self.STATUS_NEEDED if reading.state == EchoOfWarTargetState.NEEDED else self.STATUS_NO_TARGET
        return self.round_success(status=status, data=_reading_data(reading))
