from collections.abc import Callable
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    AREA_SEARCH_REGION,
    EXPLORE_SCREEN,
    SCAN_STEP_ANGLE,
    DoorTarget,
    find_pink_door,
    is_door_bottom_shrinking,
    is_in_explore,
    read_area_text,
    require_area_rect,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniApproachDoor(SrOperation):
    """在对局探索画面走到粉色门「随意门」正前方,直到右下角出现
    「F 随意门」交互提示;做完停在对局探索画面、人站在门正前方。
    做法:没有交互提示时先按当前朝向直走(不看门板,每走一步都看 F 提示;
    从出生点出发时朝向正对门,走到被门挡住提示就出),直走若干步仍看不到
    门板才往一个方向转镜头找(每步 30 度,转满一圈);看到门板就对准它
    一步步走过去。
    起点:差分宇宙-探索;终点:差分宇宙-探索(右下角有「F 随意门」提示)。
    要从这一站的出生点发起(出生朝向正对门);打完仗人站在别处时先调
    DivUniReturnToSpawn 回出生点,再调本 op——从别处发起时看不到门板就会
    顺着当前朝向走到底,越走越远离门。人已经贴着门、或站在门边上时也
    不要调本 op:这时认出的门板框只是门的一部分,按框中心对准会转过头、
    找不到门;这时直接看右下角有没有「F 随意门」。
    「F 随意门」只在人物贴着门板正面时出现:离门 1.5~2 米、站在侧面或
    背面都不出。门的背面没有眼睛、把手在右,贴着背面提示永远不出。
    :param stop_check: 每轮动身(转向、往前走、扫描)前的检查回调,仅限
        代码内传入(MCP 传不了函数;编排方用,如 DivUniRunCombatRegion
        传认攻击框的检查)。参数是这一轮的截图,返回非空字符串 = 本 op
        立即以该字符串为状态成功收场(人停在原地、朝向不变,不转回出发
        朝向,不再做任何动作),返回 None = 照常走;不传时行为同没有回调。
        右下角有 F 提示的那一轮先判提示(是「随意门」就到位;是别的字就
        后退让开),不调回调,下一轮动身前再调。
    失败状态:
    - 「走到门前超时…」:总轮数封顶(画面被别的窗口盖上、原地打转等);
    - 「不在对局探索画面…」:对局外的窗口盖了上来;
    - 「转了一圈没看到随意门」:直走加往一个方向转满一圈都没认出门板,
      可能这张图的光照下颜色不对,或门被挡住;
    - 「贴着门板走满 15 步也不出「随意门」提示,可能在门的背面」:一路
      对准门板走到贴住仍无提示,多半在门的背面;
    - 「贴到门板上,往前走满 5 步也不出「随意门」提示:门还睡着,或站在门
      的背面」:门板框高到占满搜索区(上下被边界截断)时不转向、只往前走,
      走满 5 步仍无提示报这一条——人在门跟前,门多半还睡着(这一站该做的
      事没做完),或站在门的背面;
    - 「站到了别的交互点上(「X」),让不开」:后退横移让开 3 次仍踩在别的
      交互点上(门边常挨着「调查」这类交互点)。让开 = 后退 0.6 秒 + 横移,
      让开以后不前进也不再直走,直接扫描找门板;横移时长随次数加大
      (0.7、1.4、1.4 秒),前两次同一个方向、第三次才换方向防一侧是墙——
      左右交替会互相抵消,人还在原来的直线上,下次对准门走又踩进同一个
      交互点。
    消耗:零——只是走过去,不进门,人物位置变了。耗时约 1 分钟
    (封顶 80 轮、每轮约 1 秒)。
    找门靠门板的粉色加形状(颜色函数 + 只认竖长的块):别的地图、别的
    光照下颜色可能不对,失败时看状态与存图,把截图交给建档的人调颜色范围。
    到位只认「文本-交互对象」读到「随意门」;键帽后面是深色景物时模板
    认不出,文字读到也算到位。
    """

    #: 成功收场状态:已站在随意门正前方(出现 F 随意门提示)
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'

    #: 「离开探索」连续这么多轮认不出对局探索(楼层文字与左面板两行都
    #: 认不出)才判画面被盖(对局外的窗口盖上来时它们都认不出,循环要停)
    LEFT_EXPLORE_ROUNDS: ClassVar[int] = 2
    #: 走到门前的总轮数封顶(每轮约 1 秒;直走 10 步 + 扫描一圈 11 轮 +
    #: 对准门连走 15 步都远走不满它,留足余量)
    MAX_WALK_ROUNDS: ClassVar[int] = 80
    #: 扫描累计封顶(步):出发朝向在扫描前已经看过,再往一个方向每步 30 度
    #: 转 11 步就把一圈看完;都看不到门板判失败
    MAX_SCAN_STEPS: ClassVar[int] = 11
    #: 看不到门板时先按当前朝向直走的步数封顶:从出生点出发朝向正对门,
    #: 走到被门挡住提示就出;走满还没出才转扫描
    MAX_BLIND_STEPS: ClassVar[int] = 10
    #: 对准门板后连续往前走这么多步还没出提示:判可能在门的背面
    MAX_FORWARD_STEPS: ClassVar[int] = 15
    #: 站到别的交互点上,后退横移让开的封顶(次)
    MAX_SIDESTEPS: ClassVar[int] = 3
    #: 放弃过的朝向的屏蔽角(度):扫描停在与某次放弃朝向相差不足它的位置
    #: 时,认出的门板一律不算
    ABANDON_FACING_TOLERANCE_DEG: ClassVar[float] = 20.0
    #: 防镜头摆动:连续这么多次修正转向与上次方向相反,就不再转、直接往前走
    #: 一步(离门近时门板被窗框竖切两半,取最大块会在两半间来回摆)
    OPPOSITE_TURN_LIMIT: ClassVar[int] = 3
    #: 门板框高占搜索区高度的比例到它算贴到门板上(框被上下边界截断,中心
    #: 不能信;搜索区高 675 × 0.85 ≈ 574 像素,按实机占满高度的框定)
    AGAINST_DOOR_HEIGHT_RATIO: ClassVar[float] = 0.85
    #: 贴到门板上以后往前走的步数封顶(5 步约 5~6 米,足够撞到门上)
    MAX_AGAINST_DOOR_STEPS: ClassVar[int] = 5

    #: 每轮动作的数值(往前走一步 0.5 秒;转完镜头等 0.5 秒;
    #: 让开别的交互点 = 后退 0.6 秒 + 横移,时长按下取)
    FORWARD_STEP_SECONDS: ClassVar[float] = 0.5
    TURN_SETTLE_WAIT: ClassVar[float] = 0.5
    SIDESTEP_BACK_SECONDS: ClassVar[float] = 0.6
    #: 让开的横移时长(秒),按让开的次数取下标 0/1/2:第 1 次 0.7、
    #: 第 2 次 1.4(方向同第 1 次)、第 3 次 1.4(换方向,防一侧是墙)
    SIDESTEP_SIDE_SECONDS: ClassVar[tuple[float, float, float]] = (0.7, 1.4, 1.4)

    def __init__(self, ctx: SrContext,
                 stop_check: Callable[[MatLike], str | None] | None = None):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 走到随意门前')
        self._stop_check = stop_check  # 编排方注入的每轮动身前检查(类说明)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._walk_rounds: int = 0  # 走到门前的总轮数
        self._miss_rounds: int = 0  # 连续认不出对局探索楼层类型的轮数
        self._scan_steps: int = 0  # 扫描转镜的累计步数
        self._blind_steps: int = 0  # 看不到门板时按当前朝向直走的累计步数
        self._forward_steps: int = 0  # 对准门后连续往前走的步数
        self._sidestep_steps: int = 0  # 已后退横移让开的次数(前两次同方向,第三次换方向)
        self._against_door_steps: int = 0  # 贴到门板上以后已往前走的步数(离开贴门状态清零)
        self._facing: float = 0.0  # 当前累计朝向(度,相对起点,右正左负)
        self._last_turn: float | None = None  # 上一次修正转向的角度(带符号)
        self._opposite_turns: int = 0  # 连续与上次方向相反的修正转向次数
        self._seen_door: DoorTarget | None = None  # 上一轮看到的门板,写日志用
        self._door_bottoms: list[int] = []  # 当前目标往前走时依次观测的门板下沿
        self._abandoned_facings: list[float] = []  # 判非门放弃过的朝向(度)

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
    @operation_node(name='走到门前')
    def walk_to_door(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._walk_rounds += 1
        if self._walk_rounds > DivUniApproachDoor.MAX_WALK_ROUNDS:
            return self._fail_with_screenshot(
                f'走到门前超时,共 {DivUniApproachDoor.MAX_WALK_ROUNDS} 轮')
        # 每轮先确认还在对局探索:对局外的窗口盖上来时楼层文字与左面板两行
        # 都认不出,循环停下来失败,不会对着别的窗口一直转镜头
        if not is_in_explore(self.ctx, screen):
            self._miss_rounds += 1
            if self._miss_rounds >= DivUniApproachDoor.LEFT_EXPLORE_ROUNDS:
                return self._fail_with_screenshot('不在对局探索画面,可能弹出了别的窗口')
            return self.round_wait(status='画面离开对局探索,再确认一轮', wait=0.5)
        self._miss_rounds = 0

        # 在不在门前两条任一:键帽模板命中;或「文本-
        # 交互对象」读出「随意门」——键帽后面是深色景物时模板认不出。
        # 文字每轮只读一次,两个分支共用
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, '提示-交互键').is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, '文本-交互对象')
        if hint_found or str_utils.find_by_lcs(text, '随意门', percent=0.7):
            return self._handle_interact_hint(screen, text)
        if self._stop_check is not None:
            stop_status = self._stop_check(screen)
            if stop_status:
                log.info('%s 动身前检查回调拦下(%s),原地收场',
                         self.display_name, stop_status)
                return self.round_success(status=stop_status)
        return self._walk_towards_door(screen)

    def _handle_interact_hint(self, screen, text: str) -> OperationRoundResult:
        """有交互提示(键帽或文字认出):是随意门就到了,别的交互点后退横移让开。"""
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            self._forward_steps = 0
            log.info('%s 出现随意门交互提示,到位', self.display_name)
            return self.round_success(status=DivUniApproachDoor.STATUS_AT_DOOR)
        if text == '':
            # 提示键帽在但文字没读到(识别偶发):再看一轮,总轮数封顶兜底
            return self.round_wait(status='交互提示文字未读到,再看一轮', wait=0.5)
        self._sidestep_steps += 1
        if self._sidestep_steps > DivUniApproachDoor.MAX_SIDESTEPS:
            return self._fail_with_screenshot(
                f'站到了别的交互点上(「{text}」),让不开')
        direction = 'a' if self._sidestep_steps <= 2 else 'd'
        side_seconds = DivUniApproachDoor.SIDESTEP_SIDE_SECONDS[self._sidestep_steps - 1]
        # 3D 场景后退、横移没有屏上控件,只能按方向键(模拟宇宙楼层移动同一做法);
        # 先退开当前交互点再横移,不再前进;让开后人退到门侧面,原「朝向正对
        # 门」的直走前提不成立,直走步数记满,下一轮看不到门板直接扫描
        self.ctx.controller.move('s', DivUniApproachDoor.SIDESTEP_BACK_SECONDS)
        self.ctx.controller.move(direction, side_seconds)
        self._blind_steps = DivUniApproachDoor.MAX_BLIND_STEPS
        log.info('%s 交互提示是「%s」,后退横移让开第 %d 次(后退+横移%s %.1f 秒),接下来直接扫描找门',
                 self.display_name, text, self._sidestep_steps, direction, side_seconds)
        return self.round_wait(
            status=f'站到了别的交互点(「{text}」),后退横移让开第 {self._sidestep_steps} 次',
            wait=0.5)

    def _walk_towards_door(self, screen) -> OperationRoundResult:
        """没有交互提示:看不到门板先直走,看到了对准走过去,直走够多才扫描。"""
        door = find_pink_door(self.ctx, screen)
        self._seen_door = door
        if door is None:
            # 没看到门板 = 已离开贴门状态:计数清零,人离开门又回来时步数从头数
            self._against_door_steps = 0
            return self._walk_blind_then_scan('没看到门板')
        # 门板框高到占满搜索区(上下被边界截断)时,框的中心不能信,不按它
        # 转向,只往前走:门醒着,往前一两步提示就出;门睡着或站在门的背面,
        # 人被门挡住走不动,走满步数报清楚原因
        _, sy1, _, sy2 = require_area_rect(self.ctx, EXPLORE_SCREEN, AREA_SEARCH_REGION)
        if door.y2 - door.y1 >= int((sy2 - sy1) * DivUniApproachDoor.AGAINST_DOOR_HEIGHT_RATIO):
            self._against_door_steps += 1
            if self._against_door_steps > DivUniApproachDoor.MAX_AGAINST_DOOR_STEPS:
                return self._fail_with_screenshot(
                    f'贴到门板上,往前走满 {DivUniApproachDoor.MAX_AGAINST_DOOR_STEPS} 步'
                    f'也不出「随意门」提示:门还睡着,或站在门的背面')
            log.info('%s 门板框已占满高度,不转向,直接往前走第 %d 步',
                     self.display_name, self._against_door_steps)
            return self._step_forward(door)
        self._against_door_steps = 0
        if self._is_facings_abandoned(self._facing):
            # 当前朝向刚判成不是门:不朝它直走,直接接着扫描
            return self._scan_next_step('门板在放弃过的朝向')
        # 有进展:扫描与直走计数清零,扫描序列由近及远重来
        self._scan_steps = 0
        self._blind_steps = 0
        if not door.is_aligned:
            if self._should_skip_sway_turn(door.turn_angle):
                # 镜头在两块门板间来回摆:不再转,直接往前走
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

    def _walk_blind_then_scan(self, reason: str) -> OperationRoundResult:
        """看不到门板:还没开始扫描时先按当前朝向直走(从出生点出发时朝向
        正对门,走到被门挡住 F 就出);直走满步或扫描已经开始就接着扫描。"""
        if self._scan_steps == 0 and self._blind_steps < DivUniApproachDoor.MAX_BLIND_STEPS:
            self._blind_steps += 1
            # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
            self.ctx.controller.move('w', DivUniApproachDoor.FORWARD_STEP_SECONDS)
            log.info('%s %s,先直走第 %d 步', self.display_name, reason,
                     self._blind_steps)
            return self.round_wait(
                status=f'{reason},先直走第 {self._blind_steps} 步', wait=0.3)
        return self._scan_next_step(reason)

    def _scan_next_step(self, reason: str) -> OperationRoundResult:
        """往一个方向转 30 度看下一步(直走满步仍没看到门板)。"""
        self._scan_steps += 1
        if self._scan_steps > DivUniApproachDoor.MAX_SCAN_STEPS:
            return self._fail_with_screenshot('转了一圈没看到随意门')
        # 每步只转 30 度:转镜头是开环的一次鼠标位移,一次转的角度太大实际转不满
        target = SCAN_STEP_ANGLE * self._scan_steps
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
        """这个朝向是否落在某次放弃过的朝向的屏蔽角内。"""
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
        """门板已对准(或镜头摆动不再转):往前走一步,走满没出提示判门的背面。"""
        self._door_bottoms.append(door.y2)
        if is_door_bottom_shrinking(self._door_bottoms):
            # 走近时门板下沿一路往上缩:对准的是高处的东西(实机:粉紫色广告牌
            # 把人物带到位面边界),不是地上的门;不朝它走,放弃这个朝向接着扫描
            self._abandoned_facings.append(self._facing)
            self._door_bottoms = []
            self._forward_steps = 0
            log.info('%s 门板下沿连续上缩,放弃朝向 %.0f 度,接着扫描',
                     self.display_name, self._facing)
            return self._scan_next_step('目标下沿上缩,放弃')
        self._forward_steps += 1
        if self._forward_steps >= DivUniApproachDoor.MAX_FORWARD_STEPS:
            return self._fail_with_screenshot(
                f'贴着门板走满 {DivUniApproachDoor.MAX_FORWARD_STEPS} 步也不出「随意门」提示,'
                f'可能在门的背面')
        # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move('w', DivUniApproachDoor.FORWARD_STEP_SECONDS)
        log.info('%s 门板%s,往前走第 %d 步',
                 self.display_name, door, self._forward_steps)
        return self.round_wait(
            status=f'看到门板{door},往前走第 {self._forward_steps} 步',
            wait=0.3)

    def _fail_with_screenshot(self, status: str) -> OperationRoundResult:
        """失败出口:存图写日志,把镜头转回出发时的朝向再收场失败
        (找门靠颜色,出问题要能回看画面;接手的 op 或人从已知朝向开始)。"""
        file_name = self.save_screenshot(prefix='随意门失败')
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        # 就近转回出发朝向(不超过 180 度):转镜头是开环的一次鼠标位移,
        # 一次转的角度太大实际转不满
        turn_back = -((self._facing + 180.0) % 360.0 - 180.0)
        self._facing = 0.0
        if turn_back == 0:
            return self.round_fail(status=status)
        # 3D 场景转镜头没有屏上控件:按累计朝向的差值转回出发朝向(同 DivUniTurnView)
        self.ctx.controller.turn_by_angle(turn_back)
        log.info('%s 镜头转回出发朝向(转 %.1f 度)', self.display_name, turn_back)
        return self.round_fail(status=status, wait=DivUniApproachDoor.TURN_SETTLE_WAIT)
