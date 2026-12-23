from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_approach_door import (
    DivUniApproachDoor,
)
from sr_od.application.div_uni.operations.run.div_uni_enter_door import (
    DivUniEnterDoor,
    DivUniEnterDoorAfter,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    DivUniRegionResult,
    read_region_type,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniRunPassThroughRegion(SrOperation):
    """跑一层门一进层就醒的区域(财富、商店、休整、空白四种通用):从出生点
    走到随意门前,按门进下一站。路上什么都不交互、不开箱、不买东西——这四种
    层的门不用做事就醒,走到门前按门就是这一层的完整做法。
    做法:调 DivUniApproachDoor 走到门前(层场景是立体的,走路没有画面上的
    按钮,它按方向键走、按门板偏差转镜头,允许转向是走到门前按门的统一
    做法),再调 DivUniEnterDoor(after_door='floor_type_gone')按门——画面
    左上角的「楼层类型」消失(进下一站的加载开始)就返回;门后还有什么
    页面归调用方接手,本 op 不管。
    起点:差分宇宙-探索,人物在这一层的出生点;终点:「楼层类型」消失。
    失败直接返回失败,自己不重试、不回出生点、不暂离(层操作单元规范 G32:
    暂离重试还是退出由外层 DivUniRunGame 决定)。
    副作用:不可逆——按了随意门就是离开这一站了(只在按门那步成功后发生)。
    失败时人停在哪一步、哪件事没做成、这一层做成了哪些,写进失败状态
    (规范 G33 的三样)与运行结果的 data:
    - 「起点不对或画面未认出,应在差分宇宙-探索画面(认出的是「X」);这一层
      还没做成别的事」:开始时不在对局探索,连等几轮仍认不出;人停在认出的
      那一页,认不出时就是那个认不出的页面;
    - 「走到随意门前那一步失败(…)」:DivUniApproachDoor 没走到门前,人停在
      走散的位置(它失败时自己把镜头转回出发朝向),这一层还没做成别的事;
      括号里是它的失败状态;
    - 「按随意门那一步失败(…)」:已走到随意门前,DivUniEnterDoor 按门失败,
      人停在门前;括号里是它的失败状态。
    成功和失败的运行结果 data 里都有 DivUniRegionResult(层的类型、做成了
    哪些、没做成的事);层的类型是起点节点用画面档读数区现读的,读不出为
    空串。失败出口各存一张截图。
    耗时约 0.5~1.5 分钟(走到门前约 5~26 秒,门前找不到时封顶约 1 分钟;
    按门约 5 秒),经 MCP 跑要用不等待结果的方式发起(block=false),
    再用 get_run_status 取结果。
    """

    #: 已站在随意门正前方(找入口子 op 成功,交接给按门节点)
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'
    #: 成功收场状态:按了门、「楼层类型」已消失(过门弹窗链归调用方)
    STATUS_DOOR_PRESSED: ClassVar[str] = '已按门,「楼层类型」已消失'

    #: 起点判定连对局探索都认不出时的连等轮数
    #: (这张画面的标志线上有过连续几帧漏认的记录)
    START_MAX_WAITS: ClassVar[int] = 3

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 走到门前按门')
        self._level_type: str = ''  # 本层类型(起点节点现读;读不出为空串)
        self._start_waits: int = 0  # 起点判定连等未认出的轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name != EXPLORE_SCREEN:
            self._start_waits += 1
            if self._start_waits > DivUniRunPassThroughRegion.START_MAX_WAITS:
                full_name = self.check_and_update_current_screen(screen)
                status = (f'起点不对或画面未认出,应在差分宇宙-探索画面'
                          f'(认出的是「{full_name if full_name else "未认出"}」);'
                          f'这一层还没做成别的事')
                file_name = self.save_screenshot(prefix='起点判定')
                log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
                return self.round_fail(
                    status=status,
                    data=DivUniRegionResult(level_type='', done=[],
                                            failed=['起点不对或画面未认出']),
                )
            # 这张画面的标志线上有过连续几帧漏认的记录,再看几轮
            return self.round_wait(
                status='起点不对或画面未认出,应在差分宇宙-探索画面,再看一轮', wait=1)
        # 层的类型现读一次交进结果(读不出为空串,不挡这一层接着走)
        self._level_type = read_region_type(self.ctx, screen) or ''
        log.info('%s 认层类型:%s', self.display_name, self._level_type or '读不出')
        return self.round_success(status='在对局探索')

    @node_from(from_name='起点判定')
    @operation_node(name='走到门前')
    def approach_door(self) -> OperationRoundResult:
        sub_op = DivUniApproachDoor(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=DivUniRunPassThroughRegion.STATUS_AT_DOOR)
        file_name = self.save_screenshot(prefix='走到门前按门失败')
        status = (f'走到随意门前那一步失败({op_result.status});'
                  f'这一层还没做成别的事')
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(
            status=status,
            data=DivUniRegionResult(
                level_type=self._level_type,
                done=[],
                failed=[f'没走到随意门前({op_result.status})'],
            ),
        )

    @node_from(from_name='走到门前')
    @operation_node(name='按随意门')
    def enter_door(self) -> OperationRoundResult:
        sub_op = DivUniEnterDoor(
            self.ctx, after_door=DivUniEnterDoorAfter.FLOOR_TYPE_GONE.value)
        op_result = sub_op.execute()
        if not op_result.success:
            file_name = self.save_screenshot(prefix='走到门前按门失败')
            status = f'按随意门那一步失败({op_result.status});这一层做成了:走到随意门前'
            log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
            return self.round_fail(
                status=status,
                data=DivUniRegionResult(
                    level_type=self._level_type,
                    done=['走到了随意门前'],
                    failed=[f'按门失败({op_result.status})'],
                ),
            )
        return self.round_success(
            status=DivUniRunPassThroughRegion.STATUS_DOOR_PRESSED,
            data=DivUniRegionResult(
                level_type=self._level_type,
                done=['走到了随意门前', '按了随意门'],
                failed=[],
            ),
        )
