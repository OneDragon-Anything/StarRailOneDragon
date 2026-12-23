import math
import time

from cv2.typing import MatLike
from typing import ClassVar, Optional, Callable, List, Tuple

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.matcher.match_result import MatchResult
from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import cal_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.world_patrol.world_patrol_enter_fight import WorldPatrolEnterFight
from sr_od.config.game_config import RunModeEnum
from sr_od.context.sr_context import SrContext
from sr_od.operations.move import cal_pos_utils, record_pos_utils
from sr_od.operations.move.cal_pos_utils import VerifyPosInfo
from sr_od.operations.move.get_rid_of_stuck import GetRidOfStuck
from sr_od.operations.sr_operation import SrOperation
from sr_od.operations.technique import UseTechnique
from sr_od.screen_state import common_screen_state, battle_screen_state
from sr_od.sr_map import mini_map_utils, large_map_utils
from sr_od.sr_map.large_map_info import LargeMapInfo
from sr_od.sr_map.mini_map_info import MiniMapInfo
from sr_od.sr_map.sr_map_def import Region


class MoveDirectly(SrOperation):
    """从起始坐标朝目标点直线移动(小地图定位 + 脱困),途中可处理怪物锁定进入战斗(秘技/普通开怪可选)。
    非 MCP 传参单元:参数为运行时地图/坐标对象,仅限代码内调用。起点:大世界(起始坐标附近);
    终点:目标点附近(或战斗胜利后继续走完)。移动机制:开始用传入坐标直接移动;途中实时计算新坐标
    (限定距离与朝向一致才采用),因此途中不应有移动外的转向;被怪物锁定会停下进战斗。
    战斗结束(读到「进入战斗」指令的战后交接,或本指令内部的打斗打完)后进入放宽期:人物站住,
    以锚点为中心按放宽的范围找位置,连续两轮相近才确认再继续走,满 5 秒未确认以「无法识别坐标」结束。
    判定被困时先重找位置(只在模拟宇宙打开):范围逐级扩大到整张大地图,离原以为的位置远且把握够高
    就改用新位置并进放宽期,否则照旧脱困。
    """

    max_len: int = 6  # 最多存储多少个走过的坐标
    rec_pos_interval: float = 0.5  # 间隔多少秒记录一次坐标
    stuck_distance: float = 20  # 移动距离多少以内认为是被困
    arrival_distance: float = 10  # 多少距离内认为是到达目的地
    fail_after_no_battle: float = 120  # 多少秒无战斗后退出 通常不会有路线这么久都遇不到怪 只能是卡死了 然后脱困算法又让角色产生些位移

    STATUS_NO_POS: ClassVar[str] = '无法识别坐标'

    # 放宽期的四个数。交接有效时长:三天日志里该生效的巡逻间隔最大 0.04 秒,不该生效的跨层最近 5.8 秒
    after_fight_handoff_valid_seconds: ClassVar[float] = 2
    # 放宽半径的额外时长:基准 1 秒兜打斗前最后记点后的正常走路,余量 1 秒兜秘技自带位移(量过最多超出折合 24 格)
    after_fight_extra_seconds: ClassVar[float] = 2
    # 连续两轮算出的位置相差不到此数才确认(用户定的数)
    after_fight_confirm_distance: ClassVar[float] = 20
    # 确认超时:不严于现有做法(算不出要连 10 次、至少 4.5 秒才以同一状态结束)
    after_fight_timeout_seconds: ClassVar[float] = 5

    # 被困重找:判定被困时先在更大范围重新找位置。默认关闭,只在模拟宇宙打开:
    # 阈值按模拟宇宙的匹配方法量出,大世界匹配方法的把握是另一个水平,0.85 这条线在那边没量过
    refind_on_stuck: ClassVar[bool] = False
    # 逐级扩大的范围(后面固定再加一级整张大地图)。第 1 级取战后放宽的范围,位置丢失的样本在这一级全部找回;
    # 更近的 35 格是被困前刚用过的范围,再算一遍结果一样
    refind_radii: ClassVar[tuple[int, ...]] = (65, 100, 200)
    # 找到的位置离原来以为的位置不到此数属正常跟踪误差,判「确实被挡住」照旧脱困
    refind_near_distance: ClassVar[float] = 20
    # 20 格以外的位置把握达到此数才认「位置错了」;实测位置丢失时真位置把握 0.879~0.970,错位置周围 0.55~0.69
    refind_min_confidence: ClassVar[float] = 0.85
    # 一段移动改用重找位置的上限:改用后要重新攒困住的点数,不设上限会一直认错一直循环到移动超时
    refind_max_adopt_times: ClassVar[int] = 3

    def __init__(self, ctx: SrContext,
                 lm_info: LargeMapInfo,
                 start: Point,
                 target: Point,
                 next_lm_info: Optional[LargeMapInfo] = None,
                 stop_afterwards: bool = True,
                 no_run: bool = False,
                 no_battle: bool = False,
                 technique_fight: bool = False,
                 technique_only: bool = False,
                 op_callback: Optional[Callable[[OperationResult], None]] = None):
        """
        lm_info: 起始点所在大地图信息;start: 起始坐标(大地图像素系);target: 目标坐标(与 start 同系);
        next_lm_info: 目标点所属大地图信息(跨图移动时传,None=同图);stop_afterwards: 到达后是否停止移动(接续移动传 False);
        no_run: 强制步行;no_battle: 本段路保证无战斗(跳过战斗判断);technique_fight/technique_only: 遇怪用秘技进战斗/只用秘技(不普攻开怪)。
        """
        SrOperation.__init__(self, ctx, op_name=gt('移动 %s -> %s') % (start, target), op_callback=op_callback)
        self.lm_info: LargeMapInfo = lm_info
        self.next_lm_info: LargeMapInfo = next_lm_info
        self.region: Region = lm_info.region
        self.target: Point = target
        self.start_pos: Point = start
        self.pos: List[Point] = []
        self.stuck_times = 0  # 被困次数
        self.last_rec_time = 0  # 上一次记录坐标的时间
        self.no_pos_times = 0  # 累计算不到坐标的次数
        self.stop_afterwards = stop_afterwards  # 最后是否停止前进
        self.last_no_pos_time = 0  # 上一次算不到坐标的时间 目前算坐标太快了 可能地图还在缩放中途就已经失败 所以稍微隔点时间再记录算不到坐标
        self.stop_move_time: Optional[float] = None  # 停止移动的时间
        self.last_move_stuck_time: float = 0  # 上一次脱困结束的时间

        self.after_fight_anchor: Point | None = None  # 放宽期锚点;None 表示不在放宽期
        self.after_fight_walk_seconds: float = 0.0  # 放宽期累计的走路秒数
        self.after_fight_move_distance: int = 0  # 放宽期的移动距离,向上取整;0 表示还没算
        self.after_fight_pending: Point | None = None  # 放宽期里存着的上一个结果
        self.after_fight_first_cal_time: float = 0.0  # 放宽期第一次算位置的时刻;0 表示还没算过
        self.after_fight_rounds: int = 0  # 放宽期已经算了几轮
        self.after_fight_confirmed_round: bool = False  # 这一轮是不是确认的那一轮;每轮算位置一开始先置 False
        self.line_start: Point = start  # 直线检查的起点;放宽期确认后换成确认的位置
        self.refind_unverified: bool = False  # 改用重找到的位置以后、核实以前为 True
        self.refind_adopt_times: int = 0  # 本段移动改用重找到的位置的次数

        self.run_mode = RunModeEnum.OFF.value.value if no_run else self.ctx.game_config.run_mode
        self.no_battle: bool = no_battle  # 本次移动是否保证没有战斗
        self.technique_fight: bool = technique_fight  # 是否使用秘技进入战斗
        self.technique_only: bool = technique_only  # 是否只使用秘技进入战斗

    def handle_init(self):
        """
        执行前的初始化 由子类实现
        可以返回判断结果:成功时跳过本指令 失败时立刻返回失败 不返回则正常运行本指令
        """
        now = time.time()
        self.last_rec_time = now - 1
        self.last_battle_time = now  # 上一次在战斗的时间 用于判断是否长时间没有进入战斗 然后退出
        self.last_battle_exit_with_alert: bool = False  # 上一次战斗指令退出时 仍然有告警。说明人物卡住了，后续要先忽略攻击告警进行移动。
        self.pos = []
        if self.ctx.controller.is_moving:  # 连续移动的时候 使用开始点作为一个起始点
            self.pos.append(self.start_pos)
        self.stop_move_time = None
        self.after_fight_anchor = None
        self.after_fight_walk_seconds = 0.0
        self.after_fight_move_distance = 0
        self.after_fight_pending = None
        self.after_fight_first_cal_time = 0.0
        self.after_fight_rounds = 0
        self.after_fight_confirmed_round = False
        self.line_start = self.start_pos
        self.refind_unverified = False
        self.refind_adopt_times = 0

        handoff = self.ctx.pos_info.take_after_fight_handoff()
        if handoff is not None and now - handoff[1] <= MoveDirectly.after_fight_handoff_valid_seconds:
            self._enter_after_fight(handoff[0], '巡逻后')
        elif handoff is not None:
            log.info('%s 战后交接作废 距打斗结束 %.1f 秒', self.display_name, now - handoff[1])

        return None

    @operation_node(name='画面识别', is_start_node=True)
    def check_screen(self) -> OperationRoundResult:
        now_time = time.time()

        if not self.no_battle and now_time - self.last_battle_time > MoveDirectly.fail_after_no_battle:
            return self.round_fail('移动超时')

        stuck = self.move_in_stuck()  # 先尝试脱困 再进行移动
        if stuck is not None:  # 只有脱困失败的情况会返回 round_fail
            return stuck

        # todo 这一句是否有必要
        screen = self.screenshot()

        if common_screen_state.is_normal_in_world(self.ctx, screen):
            return self.handle_in_world(screen, now_time)
        else:
            return self.handle_not_in_world(screen, now_time)

    def handle_not_in_world(self, screen: MatLike, now_time: float) -> OperationRoundResult:
        """
        不在大世界中 进行处理
        目前就只会进入了战斗
        :return:
        """
        self.ctx.controller.stop_moving_forward()
        self.ctx.last_use_tech_time = 0  # 不在大世界的情况 都认为是秘技生效了 所以重置时间
        log.info('移动中被袭击')
        return self.do_attack(False)

    def get_fight_op(self, in_world: bool = True) -> SrOperation:
        """
        移动过程中被袭击时候处理的指令
        :return:
        """
        if in_world:
            first_state = common_screen_state.ScreenState.NORMAL_IN_WORLD.value
        else:
            first_state = battle_screen_state.ScreenState.BATTLE.value
        return WorldPatrolEnterFight(self.ctx,
                                     technique_fight=self.technique_fight,
                                     technique_only=self.technique_only,
                                     first_state=first_state)

    def handle_in_world(self, screen: MatLike, now_time: float) -> OperationRoundResult:
        """
        在大世界中 进行处理
        :return:
        """
        if self.ctx.world_patrol_fx_should_use_tech:
            # 特殊处理飞霄逻辑 使用秘技
            op = UseTechnique(
                self.ctx,
                max_consumable_cnt=self.ctx.world_patrol_config.max_consumable_cnt,
                need_check_point=True,  # 检查秘技点是否足够 可以在没有或者不能用药的情况加快判断
                trick_snack=self.ctx.game_config.use_quirky_snacks,
            )
            op.execute()
            return self.round_wait('飞霄使用秘技')

        # 先异步识别是否需要攻击
        if (not self.no_battle  # 如果外层调用保证没有战斗 跳过识别
            and not self.last_battle_exit_with_alert  # 如果上一次的战斗指令是有告警地退出，说明人物卡住了，先移动，不识别攻击
        ):
            submit, attack_future = self.ctx.yolo_detector.detect_should_attack_in_world_async(screen, now_time)
            log.debug('提交攻击检测 %s', submit)

        mm = mini_map_utils.cut_mini_map(screen, self.ctx.game_config.mini_map_pos)

        next_pos, mm_info = self.cal_pos(mm, now_time)  # 计算当前坐标

        if self.after_fight_anchor is not None:  # 放宽期还没确认 站着等两轮一致
            # 被敌人锁定的时候 小地图会被染红 坐标匹配能力大减
            # 因此 就算识别不到坐标 也要判断是否被怪锁定 以免一直站着被袭
            check_enemy = self.check_enemy_and_attack(screen, mm_info.raw_del_radio, now_time)
            if check_enemy is not None:
                return check_enemy
            if now_time - self.after_fight_first_cal_time > MoveDirectly.after_fight_timeout_seconds:
                log.error('%s 放宽期 超过 %.1f 秒还没确认位置 以无法识别坐标结束',
                          self.display_name, now_time - self.after_fight_first_cal_time)
                return self.round_fail(MoveDirectly.STATUS_NO_POS, wait=0)
            return self.round_wait(wait=0)

        check_no_pos = self.check_no_pos(next_pos, now_time)  # 坐标计算失败处理
        if check_no_pos is None:
            # 能识别到坐标的时候 先判断是否到达 就算被怪锁定 也交给下一个patrol指令攻击
            check_arrive = self.check_arrive(next_pos)
            if check_arrive is not None:
                return check_arrive

        # 被敌人锁定的时候 小地图会被染红 坐标匹配能力大减
        # 因此 就算识别不到坐标 也要判断是否被怪锁定 以免一直识别坐标失败站在原地被袭
        check_enemy = self.check_enemy_and_attack(screen, mm_info.raw_del_radio, now_time)
        if check_enemy is not None:
            return check_enemy

        if check_no_pos is not None:
            return check_no_pos

        self.move(next_pos, now_time, mm_info, force=self.after_fight_confirmed_round)

        return self.round_wait()

    def move_in_stuck(self) -> Optional[OperationRoundResult]:
        """
        判断是否被困且进行移动
        :return: 如果被困次数过多就返回失败
        """
        if self.after_fight_anchor is not None:  # 放宽期里不判被困 人物站着等位置确认
            return None
        if time.time() - self.last_move_stuck_time < 1:  # 上一次尝试脱困后 过一会再尝试下一次脱困
            return None
        if len(self.pos) == 0 or self.no_pos_times > 0:  # 识别不到坐标的时候也不要乱走了
            return None

        first_pos = self.pos[0]
        last_pos = self.pos[len(self.pos) - 1]

        # 通过第一个坐标和最后一个坐标的距离 判断是否困住了
        if len(self.pos) >= MoveDirectly.max_len and \
                cal_utils.distance_between(first_pos, last_pos) < MoveDirectly.stuck_distance:
            self.stuck_times += 1
            if self.stuck_times > 12:
                return self.round_fail('脱困失败')
            if self.refind_on_stuck and self._refind_position():
                return None  # 已经改用新找到的位置 这一次不脱困
            get_rid_of_stuck = GetRidOfStuck(self.ctx, self.stuck_times)
            stuck_op_result = get_rid_of_stuck.execute()
            if stuck_op_result.success:
                self.last_rec_time += stuck_op_result.data
            self.last_move_stuck_time = time.time()
        else:
            self.stuck_times = 0

        return None

    def check_enemy_and_attack(self, screen: MatLike, mm: MatLike, now_time: float) -> Optional[OperationRoundResult]:
        """从小地图检测敌人,有的话进入索敌;返回是否有敌人。"""
        if self.no_battle:  # 外层调用保证没有战斗 跳过后续检测
            return None
        if self.ctx.is_fx_world_patrol_tech:  # 飞霄情况下 只会在特定条件下攻击 跳过这个检测
            return None
        if not self.ctx.yolo_detector.should_attack_in_world_last_result(now_time):
            return None

        return self.do_attack(True)

    def do_attack(self, in_world: bool) -> OperationRoundResult:
        """
        实施攻击
        :return:
        """
        # 停止移动的指令交给了 WorldPatrolEnterFight 这样可以通过攻击或者十方秘技来取消停止移动造成的后摇
        if self.stop_move_time is None:
            self.stop_move_time = time.time() + (1 if self.run_mode != RunModeEnum.OFF.value.value else 0)

        fight = self.get_fight_op(in_world=in_world)
        fight_start_time = time.time()
        op_result = fight.execute()
        if not op_result.success:
            return self.round_fail(status=op_result.status, data=op_result.data)
        else:
            self.last_battle_exit_with_alert = op_result.status == WorldPatrolEnterFight.STATUS_EXIT_WITH_ALERT

        fight_end_time = time.time()

        self.last_battle_time = fight_end_time
        self.last_rec_time += fight_end_time - fight_start_time  # 战斗可能很久 更改记录时间
        handoff = self.ctx.pos_info.take_after_fight_handoff()
        self._enter_after_fight(0.0 if handoff is None else handoff[0], '内部打斗')

        return self.round_wait()

    def _enter_after_fight(self, walk_seconds: float, source: str) -> None:
        """进入(或已在)放宽期。source 只是日志用:巡逻后 / 内部打斗 / 被困重找。"""
        if self.after_fight_anchor is None:  # 第一次进放宽期 锚点取最近记下的点
            self.after_fight_anchor = self.pos[-1] if len(self.pos) > 0 else self.start_pos
            self.after_fight_walk_seconds = 0.0
            self.ctx.controller.stop_moving_forward()
        self.after_fight_walk_seconds += walk_seconds  # 已在放宽期时锚点不变 秒数相加
        self.after_fight_pending = None  # 每进一次都从头数:打完一场要重新连着两轮
        self.after_fight_first_cal_time = 0.0  # 超时从下一次算位置起算
        self.after_fight_rounds = 0
        self.after_fight_move_distance = math.ceil(round(self.ctx.controller.cal_move_distance_by_time(
            self.after_fight_walk_seconds + MoveDirectly.after_fight_extra_seconds), 6))  # 先按6位小数去掉浮点误差再向上取整 直接取整会把偏大的误差多算1格
        log.info('%s 放宽期开始 半径 %d 格 锚点 %s 走路 %.2f 秒 来源 %s',
                 self.display_name, self.after_fight_move_distance + 5, self.after_fight_anchor,
                 self.after_fight_walk_seconds, source)

    def _cal_pos_after_fight(self, mm: MatLike, now_time: float) -> tuple[Point | None, MiniMapInfo]:
        """放宽期的一轮:以锚点为中心按放宽范围找位置,连续两轮相近才确认。

        只在确认的那一轮返回算出的位置,其余轮次返回 None(人物站着,未确认的结果不用于移动)。
        """
        if self.after_fight_first_cal_time == 0:  # 放宽期(或打完一场后)第一次算位置 超时从这里起算
            self.after_fight_first_cal_time = now_time
        self.after_fight_rounds += 1

        anchor = self.after_fight_anchor
        move_distance = self.after_fight_move_distance
        possible_pos = (anchor.x, anchor.y, move_distance)
        log.debug('放宽期计算 使用锚点为 %s 移动距离 %.0f', possible_pos, move_distance)
        lm_rect = large_map_utils.get_large_map_rect_by_pos(self.lm_info.gray.shape, mm.shape[:2], possible_pos)
        mm_info = mini_map_utils.analyse_mini_map(mm)
        # 不查直线:打完架人物可能横着挪了几十格,真实位置会被直线检查丢掉;防线换成连续两轮一致
        verify = VerifyPosInfo(last_pos=anchor, max_distance=move_distance)

        next_pos = self.do_cal_pos(mm_info, lm_rect, verify)

        if next_pos is None:
            log.error('无法判断当前人物坐标')
            if self.ctx.env_config.is_debug and self.no_pos_times == 0:  # 只记录第一次识别坐标失败的
                cal_pos_utils.save_as_test_case_async(mm, self.region, verify)
                self.no_pos_times += 1
            log.info('%s 放宽期 未确认 本轮没算出位置', self.display_name)
            return None, mm_info

        if self.ctx.record_coordinate:  # 放宽期每一轮都存样本 不受记录间隔限制 算错的那一帧要留得住
            record_pos_utils.save_sample(self.region, mm, next_pos)

        if self.after_fight_pending is None:
            self.after_fight_pending = next_pos.center
            log.info('%s 放宽期 未确认 位置 %s 这是第 1 个结果', self.display_name, next_pos.center)
            return None, mm_info

        distance = cal_utils.distance_between(self.after_fight_pending, next_pos.center)
        if distance < MoveDirectly.after_fight_confirm_distance:
            self._confirm_after_fight_pos(next_pos, now_time)
            return next_pos.center, mm_info
        log.info('%s 放宽期 未确认 位置 %s 离上一个结果 %s %.0f 格',
                 self.display_name, next_pos.center, self.after_fight_pending, distance)
        self.after_fight_pending = next_pos.center
        return None, mm_info

    def _confirm_after_fight_pos(self, result: MatchResult, now_time: float) -> None:
        """确认放宽期的位置:记为上一个点,直线检查起点换成它,清掉放宽期状态。"""
        confirmed = result.center
        self.pos.append(confirmed)
        if len(self.pos) > MoveDirectly.max_len:
            del self.pos[0]
        self.last_rec_time = now_time
        self.line_start = confirmed
        self.after_fight_anchor = None
        self.after_fight_pending = None
        self.after_fight_confirmed_round = True
        log.info('%s 放宽期已确认 位置 %s 一共算了 %d 轮', self.display_name, confirmed, self.after_fight_rounds)

    def _refind_position(self) -> bool:
        """被困重找:在逐级扩大的范围里重新找位置。

        找到的位置离原以为的位置远且把握够高,就改用它并进放宽期,返回 True(这一次不脱困);
        其余情况返回 False,照旧脱困。重找花的时间不算进移动时长。
        """
        start_time = time.time()
        if self.refind_adopt_times >= MoveDirectly.refind_max_adopt_times:
            log.info('%s 被困重找 本段移动已改用 %d 次 不再重找', self.display_name, self.refind_adopt_times)
            return False
        screen = self.screenshot()
        mm = mini_map_utils.cut_mini_map(screen, self.ctx.game_config.mini_map_pos)
        mm_info = mini_map_utils.analyse_mini_map(mm)
        believed = self.pos[len(self.pos) - 1]

        if self.refind_unverified:  # 核实:改用过的位置只看整张大地图
            log.info('%s 被困重找 上一次改用的位置还没核实 先在整张图上核实', self.display_name)
            result = self.do_cal_pos(mm_info, None, None)
            verdict = self._judge_refind(result, believed, '核实 范围 整张图', is_last=True)
            self.refind_unverified = False
        else:
            verdict = '继续扩大'
            for level_no, radius in enumerate(self.refind_radii, start=1):
                lm_rect = large_map_utils.get_large_map_rect_by_pos(
                    self.lm_info.gray.shape, mm.shape[:2], (believed.x, believed.y, radius))
                result = self.do_cal_pos(mm_info, lm_rect, None)
                verdict = self._judge_refind(result, believed, f'第 {level_no} 级 范围 {radius} 格', is_last=False)
                if verdict != '继续扩大':
                    break
            if verdict == '继续扩大':
                result = self.do_cal_pos(mm_info, None, None)
                verdict = self._judge_refind(result, believed, '第 4 级 范围 整张图', is_last=True)

        if self.ctx.record_coordinate and result is not None:  # 存做结论那一级的结果 没找到不存
            record_pos_utils.save_sample(self.region, mm, result)
        self.last_rec_time += time.time() - start_time

        if verdict == '位置错了':
            self.refind_adopt_times += 1
            self.refind_unverified = True
            self.pos = [result.center]
            self.last_rec_time = time.time()
            log.info('%s 被困重找 结论 位置错了 改用 %s', self.display_name, result.center)
            self._enter_after_fight(0.0, '被困重找')
            return True
        log.info('%s 被困重找 结论 确实被挡住 保留 %s', self.display_name, believed)
        return False

    def _judge_refind(self, result: MatchResult | None, believed: Point, scope_text: str, is_last: bool) -> str:
        """按一级重找的结果下结论,返回「确实被挡住」/「位置错了」/「继续扩大」。

        is_last 是最后一级(整张大地图)或核实时,本来不下结论的情况一律判「确实被挡住」。
        """
        if result is None:
            log.info('%s 被困重找 %s 没找到', self.display_name, scope_text)
            return '确实被挡住' if is_last else '继续扩大'
        log.info('%s 被困重找 %s 找到 %s 把握 %.2f 离原来以为的位置 %.0f 格',
                 self.display_name, scope_text, result.center, result.confidence,
                 cal_utils.distance_between(result.center, believed))
        if cal_utils.distance_between(result.center, believed) < MoveDirectly.refind_near_distance:
            return '确实被挡住'
        if result.confidence >= MoveDirectly.refind_min_confidence:
            return '位置错了'
        return '确实被挡住' if is_last else '继续扩大'

    def cal_pos(self, mm: MatLike, now_time: float) -> Tuple[Optional[Point], MiniMapInfo]:
        """根据上一次的坐标和行进时间,计算当前位置坐标;放宽期走站桩确认的那条路。"""
        self.after_fight_confirmed_round = False  # 只对这一轮有效 确认发生在本轮算位置时
        if self.after_fight_anchor is not None:
            return self._cal_pos_after_fight(mm, now_time)

        # 根据上一次的坐标和行进距离 计算当前位置
        if self.last_rec_time > 0:
            if self.stop_move_time is not None:
                move_time = self.stop_move_time - self.last_rec_time  # 停止移动后的时间不应该纳入计算
            else:
                move_time = now_time - self.last_rec_time
            if move_time < 1:
                move_time = 1
        else:
            move_time = 1

        log.debug('上次记录时间 %.2f 停止移动时间 %.2f 当前时间 %.2f',
                  self.last_rec_time,
                  0 if self.stop_move_time is None else self.stop_move_time,
                  now_time)

        move_distance = self.ctx.controller.cal_move_distance_by_time(move_time)
        last_pos = self.pos[len(self.pos) - 1] if len(self.pos) > 0 else self.start_pos
        possible_pos = (last_pos.x, last_pos.y, move_distance)
        log.debug('准备计算人物坐标 使用上一个坐标为 %s 移动时间 %.2f 是否在移动 %s', possible_pos,
                  move_time, self.ctx.controller.is_moving)
        lm_rect = large_map_utils.get_large_map_rect_by_pos(self.lm_info.gray.shape, mm.shape[:2], possible_pos)

        mm_info = mini_map_utils.analyse_mini_map(mm)

        if len(self.pos) == 0 and self.after_fight_anchor is None:  # 第一个可以直接使用开始点 不进行计算
            return self.start_pos, mm_info

        verify = VerifyPosInfo(last_pos=last_pos, max_distance=move_distance,
                               line_p1=self.line_start, line_p2=self.target)

        next_pos = self.do_cal_pos(mm_info, lm_rect, verify)

        if next_pos is None:
            log.error('无法判断当前人物坐标')
            if self.ctx.env_config.is_debug and self.no_pos_times == 0:  # 只记录第一次识别坐标失败的
                cal_pos_utils.save_as_test_case_async(mm, self.region, verify)
        else:
            if self.ctx.record_coordinate and now_time - self.last_rec_time > 0.5:
                record_pos_utils.save_sample(self.region, mm, next_pos)
                pass
        return next_pos.center if next_pos is not None else None, mm_info

    def do_cal_pos(self, mm_info: MiniMapInfo,
                   lm_rect: Rect | None, verify: VerifyPosInfo | None) -> Optional[MatchResult]:
        """真正的计算坐标。mm_info: 当前的小地图信息;lm_rect: 使用的大地图范围(None=整张大地图);
        verify: 用于验证坐标的信息(None=不做任何位置检查)。"""
        try:
            next_pos = cal_pos_utils.cal_character_pos(
                self.ctx, self.lm_info, mm_info,
                lm_rect=lm_rect, retry_without_rect=False,
                verify=verify)
            if next_pos is None and self.next_lm_info is not None:
                next_pos = cal_pos_utils.cal_character_pos(
                    self.ctx, self.next_lm_info, mm_info,
                    lm_rect=lm_rect, retry_without_rect=False,
                    verify=verify)
        except Exception:
            next_pos = None
            log.error('识别坐标失败', exc_info=True)

        return next_pos

    def check_no_pos(self, next_pos: Point, now_time: float) -> Optional[OperationRoundResult]:
        """判断是否识别不到坐标:过长时间无法识别需要停止角色移动,甚至错误退出。"""
        if next_pos is None:
            if now_time - self.last_no_pos_time > 0.5:
                self.ctx.controller.enter_running(False)  # 不疾跑避免跑远了
                self.no_pos_times += 1
                self.last_no_pos_time = now_time
                if self.no_pos_times >= 3:  # 不要再乱走了
                    self.ctx.controller.stop_moving_forward()
                    if self.stop_move_time is None:
                        self.stop_move_time = now_time + 1  # 加1秒代表惯性
                if self.no_pos_times >= 10:
                    return self.round_fail(MoveDirectly.STATUS_NO_POS)
            return self.round_wait()
        else:
            self.no_pos_times = 0

    def check_arrive(self, next_pos: Point) -> Optional[OperationRoundResult]:
        """
        检查是否已经到达目标点
        :param next_pos:
        :return:
        """
        if cal_utils.distance_between(next_pos, self.target) < MoveDirectly.arrival_distance:
            if self.stop_afterwards:
                self.ctx.controller.stop_moving_forward()
            self.ctx.pos_info.update_pos_after_move(next_pos, region=None if self.next_lm_info is None else self.next_lm_info.region)
            return self.round_success(data=next_pos)
        return None

    def move(self, next_pos: Point, now_time: float, mm_info: MiniMapInfo, force: bool = False):
        """移动。force: 放宽期确认的那一轮传 True,直接记点并转向前进,不等记录间隔。"""
        self.stop_move_time = None
        self.ctx.pos_info.update_pos_after_move(next_pos)
        if force or now_time - self.last_rec_time > self.rec_pos_interval:  # 隔一段时间才记录一个点
            self.ctx.controller.move_towards(next_pos, self.target, mm_info.angle,
                                             run=self.run_mode == RunModeEnum.BTN.value.value)
            # time.sleep(0.5)  # 如果使用小箭头计算方向 则需要等待人物转过来再进行下一轮
            self.pos.append(next_pos)
            log.debug('记录坐标 %s', next_pos)
            if len(self.pos) > MoveDirectly.max_len:
                del self.pos[0]
            self.last_rec_time = now_time

    def handle_pause(self, e=None):
        """
        暂停后的处理 由子类实现
        :return:
        """
        self.ctx.controller.stop_moving_forward()

    def handle_resume(self) -> None:
        """
        恢复运行后的处理 由子类实现
        :return:
        """
        self.last_rec_time += self.current_pause_time
        self.last_battle_time += self.current_pause_time
        if self.after_fight_first_cal_time > 0:  # 放宽期已在计时 暂停的时长不算进确认超时
            self.after_fight_first_cal_time += self.current_pause_time

    def after_operation_done(self, result: OperationResult):
        SrOperation.after_operation_done(self, result)
        if not result.success:
            self.ctx.controller.stop_moving_forward()
