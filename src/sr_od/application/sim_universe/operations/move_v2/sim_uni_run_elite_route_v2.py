from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.sim_universe.operations.battle.sim_uni_fight_elite import (
    SimUniFightElite,
)
from sr_od.application.sim_universe.operations.move_v1.sim_uni_move_to_enemy_by_mm import (
    SimUniMoveToEnemyByMiniMap,
)
from sr_od.application.sim_universe.operations.move_v2.sim_uni_run_route_base_v2 import (
    SimUniRunRouteBaseV2,
)
from sr_od.application.sim_universe.operations.sim_uni_exit import SimUniExit
from sr_od.application.sim_universe.sim_uni_data import (
    SimUniLevelType,
    SimUniLevelTypeEnum,
)
from sr_od.context.sr_context import SrContext
from sr_od.sr_map import mini_map_utils


class SimUniRunEliteRouteV2(SimUniRunRouteBaseV2):
    """通关精英层:向红点(精英)移动→开怪→找下层入口→进下层。
    非 MCP 传参单元:参数为运行时楼层类型对象,仅限代码内调用。
    起点:模拟宇宙精英层移动画面;终点:进入下一层(战斗已完成)。
    """

    def __init__(self, ctx: SrContext, level_type: SimUniLevelType = SimUniLevelTypeEnum.ELITE.value):
        """区域-精英"""
        SimUniRunRouteBaseV2.__init__(self, ctx, level_type=level_type)

        self.had_fight: bool = False  # 已经进行过战斗了

    @operation_node(name='区域开始前', is_start_node=True)
    def before_route(self) -> OperationRoundResult:
        """路线开始前:按照小地图识别初始的朝向"""
        screen = self.last_screenshot
        self.check_angle(screen)
        return self.round_success()

    @node_from(from_name='区域开始前')
    @node_from(from_name='转动找目标')  # 转动后 重新开始识别
    @operation_node(name='识别小地图红点')
    def _check_red(self) -> OperationRoundResult:
        """
        检查小地图是否有红点
        :return:
        """
        if self.had_fight:
            return self.round_success(status=SimUniRunRouteBaseV2.STATUS_HAD_FIGHT)
        screen = self.last_screenshot
        mm = mini_map_utils.cut_mini_map(screen, self.ctx.game_config.mini_map_pos)
        mm_info = mini_map_utils.analyse_mini_map(mm)
        pos_list = mini_map_utils.get_enemy_pos(mm_info)
        if len(pos_list) == 0:
            return self.round_success(status=SimUniRunRouteBaseV2.STATUS_NO_RED)
        else:
            return self.round_success(status=SimUniRunRouteBaseV2.STATUS_WITH_RED)

    @node_from(from_name='识别小地图红点', status=SimUniRunRouteBaseV2.STATUS_NO_RED)
    @operation_node(name='无红点处理')
    def _move_forward_if_no_red(self) -> OperationRoundResult:
        """
        没红点时 又是没有战斗的情况:重试进来没有精英怪 或 精英怪太远了
        先尝试往前走一段距离 再进行后续识别,否则YOLO识别到入口 但老方法识别不到
        """
        if not self.had_fight:
            self.ctx.controller.move('w', 2)

        return self.round_success()

    @node_from(from_name='识别小地图红点', status=SimUniRunRouteBaseV2.STATUS_WITH_RED)
    @operation_node(name='向红点移动')
    def _move_by_red(self) -> OperationRoundResult:
        """
        往小地图红点移动
        :return:
        """
        self.nothing_times = 0
        self.moved_to_target = True
        op = SimUniMoveToEnemyByMiniMap(self.ctx, no_attack=True, stop_after_arrival=True)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='向红点移动', status=SimUniMoveToEnemyByMiniMap.STATUS_ARRIVAL)
    @operation_node(name='进入战斗')
    def _enter_fight(self) -> OperationRoundResult:
        """
        移动到精英怪旁边之后 发起攻击
        :return:
        """
        op = SimUniFightElite(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='进入战斗')
    @operation_node(name='战斗后处理')
    def _after_fight(self) -> OperationRoundResult:
        """
        精英怪战斗后
        :return:
        """
        self.had_fight = True
        self.ctx.sim_uni_record.add_elite_times()
        self._turn_to_previous_angle()
        self.moved_to_target = True  # 与精英战斗后 该识别的目标都在附近了 就算识别不到也不需要往前走了

        return self.round_success()

    @node_from(from_name='识别小地图红点', status=SimUniRunRouteBaseV2.STATUS_HAD_FIGHT)
    @node_from(from_name='战斗后处理')
    @node_from(from_name='无红点处理')  # 没红点时 找下层入口
    @operation_node(name='识别下层入口')
    def check_next_entry(self) -> OperationRoundResult:
        return SimUniRunRouteBaseV2.check_next_entry(self)

    @node_from(from_name='识别下层入口', status=SimUniRunRouteBaseV2.STATUS_WITH_ENTRY)
    @operation_node(name='向下层移动')
    def move_to_next(self) -> OperationRoundResult:
        return SimUniRunRouteBaseV2.move_to_next(self)

    @node_from(from_name='识别下层入口', status=SimUniRunRouteBaseV2.STATUS_NO_ENTRY)  # 识别不到下层入口
    @operation_node(name='转动找目标')
    def turn_when_nothing(self) -> OperationRoundResult:
        return SimUniRunRouteBaseV2.turn_when_nothing(self)

    @node_from(from_name='识别下层入口', status=SimUniRunRouteBaseV2.STATUS_BOSS_EXIT)
    @operation_node(name='首领后退出')
    def _boss_exit(self) -> OperationRoundResult:
        """
        战胜首领后退出
        :return:
        """
        op = SimUniExit(self.ctx)
        return self.round_by_op_result(op.execute())


