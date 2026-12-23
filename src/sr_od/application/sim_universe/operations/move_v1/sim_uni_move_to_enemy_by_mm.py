import time
from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import cal_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.sim_universe.operations.sim_uni_enter_fight import (
    SimUniEnterFight,
)
from sr_od.config.game_config import RunModeEnum
from sr_od.context.sr_context import SrContext
from sr_od.operations.move.get_rid_of_stuck import GetRidOfStuck
from sr_od.operations.sr_operation import SrOperation
from sr_od.screen_state import battle_screen_state, common_screen_state
from sr_od.sr_map import mini_map_utils
from sr_od.sr_map.mini_map_info import MiniMapInfo


class SimUniMoveToEnemyByMiniMap(SrOperation):
    """按小地图红点(敌人)移动:持续定位最近红点走近,直到贴近、被锁定或
    长时间无位移。
    起点:模拟宇宙楼层移动画面(小地图有红点);终点:贴近敌人/被锁定。

    :param no_attack: 不主动发起攻击
    :param stop_after_arrival: 到达后停止移动(确信到达后会自动触发攻击时可不停)
    :param enemy_must_exist: 调用方确知目标敌人存在。此时起始小地图无红点不算到达:
        先向前找,找到红点再走近;找不到则失败
    """

    STATUS_ARRIVAL: ClassVar[str] = '已到达'
    STATUS_FIGHT: ClassVar[str] = '遭遇战斗'
    STATUS_NO_ENEMY: ClassVar[str] = '未发现敌人'

    REC_POS_INTERVAL: ClassVar[float] = 0.1
    DIS_MAX_LEN: ClassVar[int] = 2 // REC_POS_INTERVAL  # 2秒没移动
    START_WAIT_SECONDS: ClassVar[float] = 5
    """起始画面不在大世界时最多等多久,超过按被袭击处理"""
    SEARCH_SECONDS: ClassVar[float] = 6
    """起始小地图无红点时向前找多久"""
    SEARCH_MOVE_SECONDS: ClassVar[float] = 0.5
    """向前找时每轮走的时长"""

    def __init__(self, ctx: SrContext, no_attack: bool = False, stop_after_arrival: bool = False,
                 enemy_must_exist: bool = False):
        SrOperation.__init__(self, ctx, op_name=gt('向红点移动'))

        self.current_pos: Point = Point(0, 0)
        """当前距离 默认是远点"""

        self.dis: list[float] = []
        """与红点的距离"""

        self.last_rec_time: float = 0
        """上一次记录距离的时间"""

        self.stuck_times: int = 0
        """被困次数"""

        self.no_attack: bool = no_attack
        """不发起主动攻击 适用于精英怪场合"""

        self.stop_after_arrival: bool = stop_after_arrival
        """到达后停止"""

        self.enemy_must_exist: bool = enemy_must_exist
        """起始小地图无红点不算到达,向前找敌人"""

        self.start_time: float = 0
        """首轮执行的时刻,0 为还没执行;用来限起始等待的时长"""

        self.world_seen: bool = False
        """本次运行是否已见到大世界画面"""

        self.seen_enemy: bool = False
        """本次运行是否已见过红点"""

        self.search_start_time: float = 0
        """开始向前找敌人的时刻,0 为还没开始"""

    @operation_node(name='移动', is_start_node=True, timeout_seconds=60)
    def move(self) -> OperationRoundResult:
        stuck = self.move_in_stuck()  # 先尝试脱困 再进行移动
        if stuck is not None:  # 只有脱困失败的时候会有返回结果
            return stuck

        now = time.time()
        screen = self.last_screenshot
        if self.start_time == 0:
            self.start_time = now

        if not common_screen_state.is_normal_in_world(self.ctx, screen):
            # 起始画面可能还在载入:先等就绪,超时仍不在大世界才按被袭击处理
            if not self.world_seen and now - self.start_time < SimUniMoveToEnemyByMiniMap.START_WAIT_SECONDS:
                return self.round_wait(status='等待大世界画面', wait=0.5)
            return self.enter_battle(False)
        self.world_seen = True

        if not self.no_attack:
            self.ctx.yolo_detector.detect_should_attack_in_world_async(screen, now)
            if self.ctx.yolo_detector.should_attack_in_world_last_result(now):
                return self.enter_battle(True)

        mm = mini_map_utils.cut_mini_map(screen, self.ctx.game_config.mini_map_pos)
        mm_info: MiniMapInfo = mini_map_utils.analyse_mini_map(mm)
        enemy_pos_list = mini_map_utils.get_enemy_pos(mm_info)

        if len(enemy_pos_list) == 0:
            if self.enemy_must_exist and not self.seen_enemy:
                return self._search_enemy(now)
            # 没有红点 可能太近被自身箭头覆盖了
            return self._arrive()
        self.seen_enemy = True

        # 最近的红点
        closest_dis: float = 999
        closest_pos: Point = None

        for pos in enemy_pos_list:
            dis = cal_utils.distance_between(self.current_pos, pos)
            if dis < closest_dis:
                closest_dis = dis
                closest_pos = pos

        if closest_dis < 10:
            return self._arrive()

        if len(self.dis) == 0:  # 第一个点 无条件放入
            return self._add_pos(now, closest_pos, closest_dis, mm_info.angle)

        # 只要开始移动了 目标点的角度应该在当前朝向附近
        del_angle = abs(cal_utils.get_angle_by_pts(self.current_pos, closest_pos) - 270)
        if del_angle > 20 and len(self.dis) > 3:
            pass  # 未知怎么处理

        return self._add_pos(now, closest_pos, closest_dis, mm_info.angle)

    def _add_pos(self, now: float, pos: Point, dis: float, angle: float) -> OperationRoundResult:
        """
        记录距离 每0.2秒一次 最多20个
        :param now: 这次运行的时间
        :param pos: 最近的红点位置
        :param dis: 最近的红点距离
        :param angle: 当前朝向
        :return:
        """
        if now - self.last_rec_time <= SimUniMoveToEnemyByMiniMap.REC_POS_INTERVAL:
            return self.round_wait()

        # 新距离比旧距离大 大概率已经到了一个点了 捕捉到的是第二个点
        if len(self.dis) > 0 and dis - self.dis[-1] > 10:
            return self._arrive()

        self.dis.append(dis)
        self.last_rec_time = now

        if len(self.dis) > SimUniMoveToEnemyByMiniMap.DIS_MAX_LEN:
            self.dis.pop(0)

        self.ctx.controller.move_towards(self.current_pos, pos, angle,
                                         run=self.ctx.game_config.run_mode != RunModeEnum.OFF.value.value)
        return self.round_wait()

    def move_in_stuck(self) -> OperationRoundResult | None:
        """
        判断是否被困且进行移动
        :return: 如果被困次数过多就返回失败
        """
        if len(self.dis) == 0:
            return None

        first_dis = self.dis[0]
        last_dis = self.dis[len(self.dis) - 1]

        # 通过第一个坐标和最后一个坐标的距离 判断是否困住了
        if (len(self.dis) >= SimUniMoveToEnemyByMiniMap.DIS_MAX_LEN
                and last_dis >= first_dis):
            self.stuck_times += 1
            if self.stuck_times > 12:
                return self.round_fail('脱困失败')
            get_rid_of_stuck = GetRidOfStuck(self.ctx, self.stuck_times)
            stuck_op_result = get_rid_of_stuck.execute()
            if stuck_op_result.success:
                self.last_rec_time += stuck_op_result.data
        else:
            self.stuck_times = 0

        return None

    def enter_battle(self, in_world: bool) -> OperationRoundResult:
        """
        进入战斗
        :return:
        """
        if in_world:
            state = common_screen_state.ScreenState.NORMAL_IN_WORLD.value
        else:
            state = battle_screen_state.ScreenState.BATTLE.value
        op = SimUniEnterFight(self.ctx, first_state=state)
        op_result = op.execute()
        if op_result.success:
            return self.round_success(SimUniMoveToEnemyByMiniMap.STATUS_FIGHT)
        else:
            return self.round_by_op_result(op_result)

    def _search_enemy(self, now: float) -> OperationRoundResult:
        """
        起始小地图无红点且调用方确知敌人存在:向前找,超时失败并存图
        :param now: 本轮时刻
        :return:
        """
        if self.search_start_time == 0:
            self.search_start_time = now
            log.info('起始小地图无红点 向前找敌人 存图 %s',
                     self.save_screenshot(prefix='SimUniMoveToEnemyByMiniMap_no_red_start'))
        if now - self.search_start_time > SimUniMoveToEnemyByMiniMap.SEARCH_SECONDS:
            log.error('向前找敌人超时 存图 %s',
                      self.save_screenshot(prefix='SimUniMoveToEnemyByMiniMap_no_red_timeout'))
            return self.round_fail(SimUniMoveToEnemyByMiniMap.STATUS_NO_ENEMY)
        # 小地图只显示角色附近,原地没有红点就朝前走一段再看
        self.ctx.controller.move('w', SimUniMoveToEnemyByMiniMap.SEARCH_MOVE_SECONDS)
        return self.round_wait()

    def _arrive(self) -> OperationRoundResult:
        """
        到达红点后处理
        :return:
        """
        if self.stop_after_arrival:
            self.ctx.controller.stop_moving_forward()
        return self.round_success(SimUniMoveToEnemyByMiniMap.STATUS_ARRIVAL)

