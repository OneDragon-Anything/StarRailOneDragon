from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.sim_universe.operations.move_v1.move_directly_in_sim_uni import (
    MoveDirectlyInSimUni,
)
from sr_od.application.sim_universe.sim_uni_challenge_config import (
    SimUniChallengeConfig,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.move.move_directly import MoveDirectly
from sr_od.sr_map.large_map_info import LargeMapInfo


class CalibratePosInSimUni(MoveDirectlyInSimUni):
    """模拟宇宙 原地量位置:站住重新计算人物坐标,量到就算完成,不朝任何方向走;
    没有可用的战后交接登记时以「无法识别坐标」失败。非 MCP 传参单元:参数为
    运行时地图/坐标对象,仅限代码内调用。
    起点:模拟宇宙楼层移动画面,人物站着;终点:模拟宇宙楼层移动画面,人物站着。
    """

    def __init__(self, ctx: SrContext, lm_info: LargeMapInfo, pos: Point,
                 config: SimUniChallengeConfig | None = None):
        """
        :param pos: 量位置时以它为中心找(调用方记下的人物位置,如巡逻前的位置)
        :param config: 挑战配置 量的时候被袭击按它打
        """
        MoveDirectlyInSimUni.__init__(self, ctx, lm_info, start=pos, target=pos,
                                      no_run=True, config=config)
        self.op_name = f'{gt("模拟宇宙", "game")} {gt("原地量位置", "game")}'

    def check_arrive(self, next_pos: Point) -> OperationRoundResult:
        if not self.after_fight_confirmed_round:
            # 不是放宽期确认出来的位置(没有登记时父类第一轮直接把起点当成量到的):不拿旧位置冒充,失败
            log.info('%s 没有有效的交接登记 以无法识别坐标结束', self.display_name)
            return self.round_fail(MoveDirectly.STATUS_NO_POS, wait=0)
        # 原地量位置没有要走到的地方:量到位置就算到达,不往回走
        return self.round_success(data=next_pos)
