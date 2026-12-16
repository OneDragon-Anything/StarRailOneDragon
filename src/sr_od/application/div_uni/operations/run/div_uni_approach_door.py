from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    DoorTarget,
    find_pink_door,
    is_door_bottom_shrinking,
    read_area_text,
    scan_turn_angle,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniApproachDoor(SrOperation):
    """在对局探索画面找到粉色门「随意门」,把镜头对准它走过去,一直走到
    右下角出现「F 随意门」交互提示;做完停在对局探索画面、人站在门正前方。
    起点:差分宇宙-探索;终点:差分宇宙-探索(右下角有「F 随意门」提示)。
    消耗:零——只是走过去,不进门,人物位置变了。
    找门靠门板的粉色加形状(颜色函数 + 只认竖长的块):别的地图、别的
    光照下颜色可能不对,失败时看状态与存图,把截图交给建档的人调颜色范围。
    到位只认「文本-交互对象」读到「随意门」(实机验证后修改 S3/S6);
    键帽命中、文字是别的(门边有「调查」这类别的交互点)是站错了位置,
    横移让开,让不开失败。
    贴着门(门板框宽不小于 400 像素)还不出「随意门」提示:门板中心估不准,
    不按中心算偏差,直接换站位;换满还不出提示失败「贴着随意门了但不出
    交互提示」。已知两种原因(实机验证后修改 S6):一是站位——这扇门站在
    门板正中不出提示、站到门的右侧出(只见过一扇,没做对照);二是这一站
    的目标没做完——事件站的门在事件做完以前提示是「事件」,不是随意门。
    失败时看状态里带的提示文字,别先猜门没醒。
    """

    #: 成功收场状态:已站在随意门正前方(出现 F 随意门提示)
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'
    #: 连续走了这么多步还没到门口:去换站位(设计书 15)
    STATUS_NEED_REPOSITION: ClassVar[str] = '走近了但没到门口,换站位'

    #: 「离开探索」连续这么多轮认不出楼层类型才判画面被盖(设计书 15:
    #: 对局外的窗口盖上来时左上角的「位面」认不出,循环要停)
    LEFT_EXPLORE_ROUNDS: ClassVar[int] = 2
    #: 走到门前的总轮数封顶(每轮约 1 秒;从开战位置走到门口实测约 3.5 秒
    #: 路程、约 7 步,扫描一圈 12 轮,连续走 15 步没到就换站位、最多换 3 次)
    MAX_WALK_ROUNDS: ClassVar[int] = 80
    #: 扫描累计封顶(步):转满一圈没有够大的粉色块判失败
    MAX_SCAN_STEPS: ClassVar[int] = 12
    #: 对准后连续往前走这么多步还没出提示:换站位
    MAX_FORWARD_STEPS: ClassVar[int] = 15
    #: 站到别的交互点上,横移让开的封顶(次)
    MAX_SIDESTEPS: ClassVar[int] = 3
    #: 换站位的封顶(次):换满还不出提示判「贴着随意门了但不出交互提示」
    MAX_REPOSITIONS: ClassVar[int] = 3
    #: 贴着门的判据(像素):认出的门板框宽到这个数还不出「随意门」提示,
    #: 门板中心估不准(实机宽 500~650 时偏差 ±250 以上横跳),不按中心算
    #: 偏差,直接换站位(实机验证后修改 S6)
    PRESSED_DOOR_MIN_WIDTH: ClassVar[int] = 400
    #: 放弃过的朝向的屏蔽角(度):扫描停在与某次放弃朝向相差不足它的位置
    #: 时,认出的门板一律不算(实机验证后修改 S6)
    ABANDON_FACING_TOLERANCE_DEG: ClassVar[float] = 20.0
    #: 防镜头摆动:连续这么多次修正转向与上次方向相反,就不再转、直接往前走
    #: 一步(离门近时门板被窗框竖切两半,取最大块会在两半间来回摆;
    #: 实机验证后修改 R2)
    OPPOSITE_TURN_LIMIT: ClassVar[int] = 3

    #: 每轮动作的数值(设计书 15:往前走一步 0.5 秒;转完镜头等 0.5 秒;
    #: 换站位 = 后退 0.6 秒 + 横移 0.3 秒)
    FORWARD_STEP_SECONDS: ClassVar[float] = 0.5
    TURN_SETTLE_WAIT: ClassVar[float] = 0.5
    REPOSITION_BACK_SECONDS: ClassVar[float] = 0.6
    REPOSITION_SIDE_SECONDS: ClassVar[float] = 0.3

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 走到随意门前')
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._walk_rounds: int = 0  # 走到门前的总轮数
        self._miss_rounds: int = 0  # 连续认不出对局探索楼层类型的轮数
        self._scan_steps: int = 0  # 扫描转镜的累计步数
        self._forward_steps: int = 0  # 对准门后连续往前走的步数
        self._sidestep_steps: int = 0  # 已横移让开的次数(左右交替)
        self._repositions: int = 0  # 已换站位的次数
        self._facing: float = 0.0  # 当前累计朝向(度,相对起点,右正左负)
        self._last_turn: float | None = None  # 上一次修正转向的角度(带符号)
        self._opposite_turns: int = 0  # 连续与上次方向相反的修正转向次数
        self._seen_door: DoorTarget | None = None  # 上一轮看到的门板,写日志用
        self._door_bottoms: list[int] = []  # 当前目标往前走时依次观测的门板下沿
        self._abandoned_facings: list[float] = []  # 判非门放弃过的朝向(度)
        self._last_hint_text: str = ''  # 最后看到的、不是随意门的交互提示文字

    @operation_node(name='起点判定', is_start_node=True, node_max_retry_times=3)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name == EXPLORE_SCREEN:
            return self.round_success(status='在对局探索')
        # 这张画面的标志线上有过连续几帧漏认的记录,用节点重试预算再看 3 轮
        return self.round_retry(status='起点不对或画面未认出,应在差分宇宙-探索画面,再看一轮', wait=1)

    @node_from(from_name='起点判定')
    @node_from(from_name='换站位')
    @operation_node(name='走到门前')
    def walk_to_door(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._walk_rounds += 1
        if self._walk_rounds > DivUniApproachDoor.MAX_WALK_ROUNDS:
            return self._fail_with_screenshot(
                f'走到门前超时,共 {DivUniApproachDoor.MAX_WALK_ROUNDS} 轮')
        # 每轮先确认还在对局探索:对局外的窗口盖上来时左上角的「位面」认不出,
        # 循环停下来失败,不会对着别的窗口一直转镜头(设计书 15)
        if not self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            self._miss_rounds += 1
            if self._miss_rounds >= DivUniApproachDoor.LEFT_EXPLORE_ROUNDS:
                return self._fail_with_screenshot('不在对局探索画面,可能弹出了别的窗口')
            return self.round_wait(status='画面离开对局探索,再确认一轮', wait=0.5)
        self._miss_rounds = 0

        # 在不在门前两条任一(实机验证后修改 S3):键帽模板命中;或「文本-
        # 交互对象」读出「随意门」——键帽后面是深色景物时模板认不出。
        # 文字每轮只读一次,两个分支共用
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, '提示-交互键').is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, '文本-交互对象')
        if hint_found or str_utils.find_by_lcs(text, '随意门', percent=0.7):
            return self._handle_interact_hint(screen, text)
        return self._walk_towards_door(screen)

    def _handle_interact_hint(self, screen, text: str) -> OperationRoundResult:
        """有交互提示(键帽或文字认出):是随意门就到了,别的交互点横移让开。"""
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            self._forward_steps = 0
            log.info('%s 出现随意门交互提示,到位', self.display_name)
            return self.round_success(status=DivUniApproachDoor.STATUS_AT_DOOR)
        if text == '':
            # 提示键帽在但文字没读到(识别偶发):再看一轮,总轮数封顶兜底
            return self.round_wait(status='交互提示文字未读到,再看一轮', wait=0.5)
        self._last_hint_text = text  # 失败状态要带上,别让下一环猜门没醒
        self._sidestep_steps += 1
        if self._sidestep_steps > DivUniApproachDoor.MAX_SIDESTEPS:
            return self._fail_with_screenshot(
                f'站到了别的交互点上(提示「{text}」),横移让不开')
        direction = 'a' if self._sidestep_steps % 2 == 1 else 'd'
        # 3D 场景横移没有屏上控件,只能按方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move(direction, DivUniApproachDoor.REPOSITION_SIDE_SECONDS)
        log.info('%s 交互提示是「%s」,横移 %s 让开(第 %d 次)',
                 self.display_name, text, direction, self._sidestep_steps)
        return self.round_wait(
            status=f'站到了别的交互点(「{text}」),横移让开第 {self._sidestep_steps} 次',
            wait=0.5)

    def _walk_towards_door(self, screen) -> OperationRoundResult:
        """没有交互提示:找粉色门板,没对准只转镜头,对准了往前走,找不到扫描。"""
        door = find_pink_door(self.ctx, screen)
        self._seen_door = door
        if door is not None and (door.x2 - door.x1) >= DivUniApproachDoor.PRESSED_DOOR_MIN_WIDTH:
            # 贴着门:门板占满画面中心估不准(实机偏差 ±250 横跳,收敛不了),
            # 不按中心算偏差,直接换站位(实机验证后修改 S6)
            log.info('%s 门板 %s 宽 %d 像素,贴着门了,换站位',
                     self.display_name, door, door.x2 - door.x1)
            return self.round_success(status=DivUniApproachDoor.STATUS_NEED_REPOSITION)
        if door is None or self._is_facings_abandoned(self._facing):
            return self._scan_next_step(
                '门板在放弃过的朝向' if door is not None else '没看到门板')
        self._scan_steps = 0  # 有进展:扫描序列由近及远重来
        if not door.is_aligned:
            if self._should_skip_sway_turn(door.turn_angle):
                # 镜头在两块门板间来回摆(实机验证后修改 R2):不再转,直接往前走
                self._opposite_turns = 0
                log.info('%s 修正转向连摆 %d 次,不再转,直接往前走',
                         self.display_name, DivUniApproachDoor.OPPOSITE_TURN_LIMIT)
                return self._step_forward(door)
            self._remember_turn(door.turn_angle)
            self._facing += door.turn_angle
            # 3D 场景对准没有屏上控件,按门板偏差换算的角度转镜头(同 DivUniTurnView)
            self.ctx.controller.turn_by_angle(door.turn_angle)
            log.info('%s 看到门板 %s 没对准,转 %.1f 度',
                     self.display_name, door, door.turn_angle)
            return self.round_wait(
                status=f'看到门板{door},偏差 {door.deviation_x:+d} 像素,转 {door.turn_angle:.1f} 度',
                wait=DivUniApproachDoor.TURN_SETTLE_WAIT)
        return self._step_forward(door)

    def _scan_next_step(self, reason: str) -> OperationRoundResult:
        """按扫描序列转下一步(没看到门板,或当前朝向已放弃)。"""
        self._scan_steps += 1
        if self._scan_steps > DivUniApproachDoor.MAX_SCAN_STEPS:
            return self._fail_with_screenshot('转了一圈没看到随意门')
        # scan_turn_angle 是「相对起点的目标方向」不是「再转多少度」:
        # 记累计朝向、每次只转差值,序列走完左右各看 180 度(实机验证后修改 R1)
        target = scan_turn_angle(self._scan_steps)
        turn = target - self._facing
        self._facing = target
        # 3D 场景找目标没有屏上控件,只能鼠标相对移动转镜头(同模拟宇宙)
        self.ctx.controller.turn_by_angle(turn)
        log.info('%s %s,扫描第 %d 步转到 %.0f 度(转 %.0f)',
                 self.display_name, reason, self._scan_steps, target, turn)
        return self.round_wait(
            status=f'{reason},扫描第 {self._scan_steps} 步转到 {target:.0f} 度',
            wait=DivUniApproachDoor.TURN_SETTLE_WAIT)

    def _is_facings_abandoned(self, facing: float) -> bool:
        """这个朝向是否落在某次放弃过的朝向的屏蔽角内(实机验证后修改 S6)。"""
        return any(abs(facing - abandoned) < DivUniApproachDoor.ABANDON_FACING_TOLERANCE_DEG
                   for abandoned in self._abandoned_facings)

    def _remember_turn(self, turn: float) -> None:
        """记一次修正转向:与上次方向相反则连摆计数 +1,同向重新数。"""
        if self._last_turn is not None and turn * self._last_turn < 0:
            self._opposite_turns += 1
        else:
            self._opposite_turns = 1
        self._last_turn = turn

    def _should_skip_sway_turn(self, turn: float) -> bool:
        """连摆计数已满、这次又是反向:不再转(防摆动保护)。"""
        return (self._opposite_turns >= DivUniApproachDoor.OPPOSITE_TURN_LIMIT
                and self._last_turn is not None and turn * self._last_turn < 0)

    def _step_forward(self, door: DoorTarget) -> OperationRoundResult:
        """门板已对准(或镜头摆动不再转):往前走一步,走满没到门口换站位。"""
        self._door_bottoms.append(door.y2)
        if is_door_bottom_shrinking(self._door_bottoms):
            # 走近时门板下沿一路往上缩:对准的是高处的东西(实机:粉紫色广告牌
            # 把人物带到位面边界),不是地上的门;放弃这个朝向接着扫描
            # (实机验证后修改 S6)
            self._abandoned_facings.append(self._facing)
            self._door_bottoms = []
            self._forward_steps = 0
            log.info('%s 门板下沿连续上缩,放弃朝向 %.0f 度,接着扫描',
                     self.display_name, self._facing)
            return self._scan_next_step('目标下沿上缩,放弃')
        self._forward_steps += 1
        if self._forward_steps >= DivUniApproachDoor.MAX_FORWARD_STEPS:
            self._forward_steps = 0
            log.info('%s 连续 %d 步没到门口,换站位',
                     self.display_name, DivUniApproachDoor.MAX_FORWARD_STEPS)
            return self.round_success(status=DivUniApproachDoor.STATUS_NEED_REPOSITION)
        # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move('w', DivUniApproachDoor.FORWARD_STEP_SECONDS)
        log.info('%s 门板%s,往前走第 %d 步',
                 self.display_name, door, self._forward_steps)
        return self.round_wait(
            status=f'看到门板{door},往前走第 {self._forward_steps} 步',
            wait=0.3)

    @node_from(from_name='走到门前', status=STATUS_NEED_REPOSITION)
    @operation_node(name='换站位')
    def reposition(self) -> OperationRoundResult:
        self._repositions += 1
        self._forward_steps = 0
        self._door_bottoms = []
        if self._repositions > DivUniApproachDoor.MAX_REPOSITIONS:
            # 只写事实,不猜原因(实机验证后修改 S6):可能是站位(门板正中
            # 触发不了交互),也可能是这一站的目标没做完(事件站的门提示
            # 是「事件」);最后看到的别的提示文字带在状态里供分辨
            status = '贴着随意门了但不出交互提示'
            if self._last_hint_text:
                status += f'(最后看到的提示是「{self._last_hint_text}」)'
            return self._fail_with_screenshot(status)
        # 3D 场景后退、横移没有屏上控件,只能按方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move('s', DivUniApproachDoor.REPOSITION_BACK_SECONDS)
        direction = 'a' if self._repositions % 2 == 1 else 'd'
        self.ctx.controller.move(direction, DivUniApproachDoor.REPOSITION_SIDE_SECONDS)
        log.info('%s 换站位第 %d 次:后退 %.1f 秒、横移 %s',
                 self.display_name, self._repositions,
                 DivUniApproachDoor.REPOSITION_BACK_SECONDS, direction)
        # 回「走到门前」由它每轮验证画面,这里不带证据
        return self.round_success(status='已换站位', wait=0.5)

    def _fail_with_screenshot(self, status: str) -> OperationRoundResult:
        """失败出口:存图并把文件名写进日志(找门靠颜色,出问题要能回看画面)。"""
        file_name = self.save_screenshot(prefix='随意门失败')
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(status=status)
