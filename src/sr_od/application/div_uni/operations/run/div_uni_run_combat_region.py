import time
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_approach_door import (
    DivUniApproachDoor,
)
from sr_od.application.div_uni.operations.run.div_uni_enter_fight import (
    DivUniEnterFight,
)
from sr_od.application.div_uni.operations.run.div_uni_return_to_spawn import (
    DivUniReturnToSpawn,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    find_pink_door,
    is_in_explore,
    read_area_text,
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation

#: 通关结算页(第 13 站按完最后一扇门出来的画面)与它的标志区
#: (右上的「分析报告」页签)
SETTLE_SCREEN: str = '差分宇宙-结算'
AREA_SETTLE_REPORT: str = '文本-分析报告'


class DivUniRunCombatRegion(SrOperation):
    """清完一个战斗类区域(普通战斗 / 精英 / 首领通用):从出生点往前走,
    往前走的整段路每一步都认攻击框(识别模型认出的「界面提示可攻击 /
    界面提示被锁定」,也就是敌人身上的红色圆圈准星),看到就调
    DivUniEnterFight 打完并收尾、从原地接着走——出生点先认一次,自己
    往前走的每一步回看一次,看到门板交给 DivUniApproachDoor 走的每一步
    也带着同样的检查(构造传回调)。走到随意门前按交互键,直到「楼层
    类型」消失;消失后先认通关结算页——认出「分析报告」页签就以
    「已通关,停在结算页」成功收场(结算页上的按钮一律不点,回入口页归
    DivUniEndAndSettle 或人),认不出照旧报「已进入下一站」。
    攻击框只在敌人离人物约 1.5~2 米、敌人全身在画面里时出现;贴到 1 米
    以内、离 8 米以上都不出,这时本 op 当这片没有敌人、照常往前走——
    所以要从出生点发起,发起时人别贴着敌人(出生朝向正对本站的门,敌人
    在出生点到门这条路上,往前走自然走进 1.5~2 米)。
    往前走的步数上限 12 步、每步按住方向键 1 秒;打完仗人物的朝向不一定
    对着门,所以没出交互提示时每步顺手找一次门板,看到门板就调
    DivUniApproachDoor 对准门走过去;走满 12 步还没看到门板,门就不在走的
    这一条路上,直接调 DivUniReturnToSpawn 回出生点再找一遍(每站最多多花
    约 40 秒);走到门前没走到也回出生点重试一次。
    门前提示是别的字(实机见过「调查」「事件」)不当失败,继续往前走。
    进门以后的弹窗链(面具升级、愿力满盈、站点卡)不在本 op,由下一个
    op 接手;通关的结算页也停着不点。
    起点:差分宇宙-探索(人在一个战斗类区域的出生点);终点:通关结算页
    (「分析报告」页签认出)或「楼层类型」消失(进入下一站)。
    副作用:不可逆——战斗打了,战后的祝福、方程、奇物按位置选了,门按了;
    没走到门前时回过一次出生点(暂离再继续,不清对局进度)。
    失败状态:
    - 「起点不对或画面未认出…」:开始时不在对局探索,重试几轮仍认不出;
    - 战斗或战后收尾失败:状态是 DivUniEnterFight 的;
    - 「按了 3 次随意门没反应」:门前提示在了但「楼层类型」一直不消失;
    - 回出生点失败:状态是 DivUniReturnToSpawn 的(没有进行中的对局等);
    - 「已回过一次出生点,走满步数仍没看到随意门」:回出生点以后走满步数
      还是没看到门板;
    - 「回出生点重试过一次仍没走到门前:…」:回出生点后又找了一遍,仍没
      走到门前,后面接 DivUniApproachDoor 的失败状态。
    耗时约 1~3 分钟,经 MCP 跑要用不等待结果的方式发起(block=false),
    再用 get_run_status 取结果。

    :param technique_first: 开战先试秘技,原样传给 DivUniEnterFight;精英、
        首领按能不能补秘技点决定,默认 True。
    :param bless_slot: 战后每一页「选择祝福」选左起第几张卡,1~3,原样交给
        DivUniEnterFight;其它值构造时抛 ValueError。默认 1。
    :param curio_slot: 「选择奇物」页选左起第几张,1~3;其它值构造时抛
        ValueError。默认 1。
    :param equation_slot: 「选择方程」页每页选左起第几张,1~3;其它值构造时
        抛 ValueError。默认 1。
    """

    STATUS_ON_EXPLORE: ClassVar[str] = '在对局探索'
    STATUS_NOT_EXPLORE: ClassVar[str] = '不在对局探索(战斗或战后页面)'
    STATUS_ENEMY_FOUND: ClassVar[str] = '认到攻击框'
    STATUS_NO_ENEMY: ClassVar[str] = '没有攻击框'
    STATUS_WALK_STEP: ClassVar[str] = '已往前走一步'
    STATUS_WALK_CAP: ClassVar[str] = '已走满步数上限,回出生点再找'
    STATUS_NO_HINT: ClassVar[str] = '门前没有交互提示'
    #: 看到门板但还没到门前:不等走满步数,改找入口对准走过去
    STATUS_DOOR_SEEN: ClassVar[str] = '看到门板了,改找入口'
    #: 没走到随意门前:回出生点重试一次(状态里带上找入口子 op 的失败状态)
    STATUS_DOOR_NOT_FOUND: ClassVar[str] = '没走到随意门前,回出生点重试'
    #: 已回到出生点(回出生点节点成功)
    STATUS_RETURNED_SPAWN: ClassVar[str] = '已回出生点'
    #: 已站在随意门正前方(右下角有 F 随意门提示)
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'
    #: 已按一次交互键,自环再验一次「楼层类型」是否消失
    STATUS_REPRESS: ClassVar[str] = '已按交互键,再验一次'
    #: 成功收场状态:按了随意门、「楼层类型」消失,认不出结算页(已进入下一站)
    STATUS_ENTERED_NEXT: ClassVar[str] = '已进入下一站'
    #: 成功收场状态:按了最后一扇门,认出通关结算页(停在结算页,不点任何按钮)
    STATUS_SETTLED: ClassVar[str] = '已通关,停在结算页'

    #: 起点节点连对局探索都认不出时的重试轮数
    #: (这张画面的标志线上有过连续几帧漏认的记录)
    START_MAX_RETRY: ClassVar[int] = 3
    #: 往前走的步数封顶:出生点到门最远实测约 5 秒路程,12 步留足余量
    MAX_WALK_STEPS: ClassVar[int] = 12
    #: 往前走一步按住方向键的时长(秒)
    WALK_STEP_SECONDS: ClassVar[float] = 1.0
    #: 走完一步等画面稳定的时间(秒)
    WALK_SETTLE_WAIT: ClassVar[float] = 0.5
    #: 按交互键后等「楼层类型」消失的时间(秒)
    ENTER_SETTLE_WAIT: ClassVar[float] = 1.0
    #: 交互键重按封顶(次):按满还没反应判失败
    MAX_ENTER_PRESSES: ClassVar[int] = 3
    #: 「楼层类型」消失后认结算页的连等封顶(轮):结算页要等开场
    #: 「探索成功」动画放完(实机约 4 秒)才出「分析报告」页签
    SETTLE_WAIT_MAX_ROUNDS: ClassVar[int] = 6
    #: 认结算页每一轮的间隔(秒)
    SETTLE_POLL_WAIT: ClassVar[float] = 1.0

    def __init__(self, ctx: SrContext, technique_first: bool = True,
                 bless_slot: int = 1, curio_slot: int = 1, equation_slot: int = 1):
        """
        :param ctx: 上下文
        :param technique_first: 开战先试秘技,传给 DivUniEnterFight
        :param bless_slot: 每页选左起第几张祝福卡,1~3
        :param curio_slot: 选择奇物页选左起第几张,1~3
        :param equation_slot: 选择方程页每页选左起第几张,1~3
        """
        if bless_slot not in (1, 2, 3):
            raise ValueError(f'bless_slot 只支持 1~3,收到 {bless_slot}')
        if curio_slot not in (1, 2, 3):
            raise ValueError(f'curio_slot 只支持 1~3,收到 {curio_slot}')
        if equation_slot not in (1, 2, 3):
            raise ValueError(f'equation_slot 只支持 1~3,收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 清完一个战斗区域')
        self.technique_first: bool = technique_first  # 开战先试秘技(传给战斗 op)
        self.bless_slot: int = bless_slot  # 战后祝福选左起第几张卡(1 起)
        self.curio_slot: int = curio_slot  # 选择奇物页选左起第几张(1 起)
        self.equation_slot: int = equation_slot  # 选择方程页每页选左起第几张(1 起)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点
        # 函数);「往前走」的步数只在战后处理节点里清零(战斗挪了人物位置)
        self._walk_steps: int = 0  # 已往前走的步数
        self._press_count: int = 0  # 进门节点已按交互键的次数
        self._floor_gone: bool = False  # 「楼层类型」消失过吗(消失后又回来 = 已到下一站)
        self._settle_waits: int = 0  # 「楼层类型」消失后认结算页的连等轮数
        self._model_loaded: bool = False  # 识别模型是否已在本 op 里加载过
        self._returned_to_spawn: bool = False  # 是否已经回过一次出生点(每站只重试一次)

    @operation_node(name='区域开始前', is_start_node=True, node_max_retry_times=START_MAX_RETRY)
    def before_region(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if not self._model_loaded:
            # 经 MCP 单跑时没有别的代码加载识别模型,起点这里加载一次
            self.ctx.init_for_sim_uni()
            self._model_loaded = True
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name == EXPLORE_SCREEN:
            return self.round_success(status='在对局探索')
        # 这张画面的标志线上有过连续几帧漏认的记录,用节点重试预算再看几轮
        return self.round_retry(status='起点不对或画面未认出,应在差分宇宙-探索画面,再看一轮', wait=1)

    @node_from(from_name='区域开始前')
    @node_from(from_name='战后处理')
    @node_from(from_name='往前走', status=STATUS_WALK_STEP)
    @operation_node(name='画面识别')
    def check_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if is_in_explore(self.ctx, screen):
            return self.round_success(status=DivUniRunCombatRegion.STATUS_ON_EXPLORE)
        # 奖励页面、战斗中、过场:交给战斗 op 等打完、处理页面;
        # 本 op 不设「认不出画面就失败」
        return self.round_success(status=DivUniRunCombatRegion.STATUS_NOT_EXPLORE)

    @node_from(from_name='画面识别', status=STATUS_ON_EXPLORE)
    @operation_node(name='识别敌人', screenshot_before_round=False)
    def detect_enemy(self) -> OperationRoundResult:
        screen: MatLike = self.screenshot()
        enemy_status = self._stop_at_enemy(screen)
        if enemy_status is not None:
            return self.round_success(status=enemy_status)
        return self.round_success(status=DivUniRunCombatRegion.STATUS_NO_ENEMY)

    def _stop_at_enemy(self, screen: MatLike) -> str | None:
        """认攻击框(「识别敌人」节点与走到门前路上每步检查共用):认到返回
        STATUS_ENEMY_FOUND,没有返回 None。"""
        frame_result = self.ctx.yolo_detector.sim_uni_combat_detect(screen, time.time())
        for detect_result in frame_result.results:
            if detect_result.detect_class.class_category in ('界面提示被锁定', '界面提示可攻击'):
                log.info('%s 认到攻击框', self.display_name)
                return DivUniRunCombatRegion.STATUS_ENEMY_FOUND
        return None

    @node_from(from_name='画面识别', status=STATUS_NOT_EXPLORE)
    @node_from(from_name='识别敌人', status=STATUS_ENEMY_FOUND)
    @node_from(from_name='找入口', status=STATUS_ENEMY_FOUND)
    @operation_node(name='进入战斗')
    def enter_fight(self) -> OperationRoundResult:
        sub_op = DivUniEnterFight(self.ctx, technique_first=self.technique_first,
                                  bless_slot=self.bless_slot,
                                  curio_slot=self.curio_slot,
                                  equation_slot=self.equation_slot)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=op_result.status)
        return self.round_fail(status=op_result.status)

    @node_from(from_name='进入战斗')
    @operation_node(name='战后处理')
    def after_fight(self) -> OperationRoundResult:
        # 战斗可能挪了人物的位置:清零「往前走」的步数,重新从这一步数起;
        # 没有小地图,不用转回原朝向
        self._walk_steps = 0
        return self.round_success(status='战后已处理,重新识别画面')

    @node_from(from_name='识别敌人', status=STATUS_NO_ENEMY)
    @operation_node(name='识别入口', node_max_retry_times=START_MAX_RETRY)
    def check_entrance(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 在不在门前两条任一:键帽模板命中;或「文本-交互对象」读出
        # 「随意门」——键帽后面是深色景物时模板认不出(同 DivUniApproachDoor)
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, '提示-交互键').is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, '文本-交互对象')
        if hint_found or str_utils.find_by_lcs(text, '随意门', percent=0.7):
            if str_utils.find_by_lcs(text, '随意门', percent=0.7):
                log.info('%s 右下角出现随意门交互提示,到位', self.display_name)
                return self.round_success(status=DivUniRunCombatRegion.STATUS_AT_DOOR)
            if text != '':
                # 走在路上踩到别的交互点是常事(实机见过「调查」「事件」):
                # 不当失败,当作门前没有可用提示继续往前走;看到的字带在状态里
                log.info('%s 门前提示是「%s」,继续往前走', self.display_name, text)
                return self.round_success(
                    status=f'门前提示是「{text}」,继续往前走')
            # 键帽在但文字没读到(识别偶发):用节点重试预算再看几轮
            return self.round_retry(status='键帽在但随意门文字未读到,再看一轮', wait=0.5)
        # 没出提示:顺手找一下门板;看到就改找入口,不等走满步数(门在侧面时)
        if find_pink_door(self.ctx, screen) is not None:
            log.info('%s 看到门板,不等走满步数,改找入口', self.display_name)
            return self.round_success(status=DivUniRunCombatRegion.STATUS_DOOR_SEEN)
        return self.round_success(status=DivUniRunCombatRegion.STATUS_NO_HINT)

    @node_from(from_name='识别入口')  # 兜底:门前提示是别的字(状态带看到的字)也接着往前走
    @node_from(from_name='识别入口', status=STATUS_NO_HINT)
    @operation_node(name='往前走')
    def walk_forward(self) -> OperationRoundResult:
        # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move('w', DivUniRunCombatRegion.WALK_STEP_SECONDS)
        self._walk_steps += 1
        if self._walk_steps >= DivUniRunCombatRegion.MAX_WALK_STEPS:
            log.info('%s 往前走满 %d 步,回出生点再找', self.display_name,
                     DivUniRunCombatRegion.MAX_WALK_STEPS)
            return self.round_success(status=DivUniRunCombatRegion.STATUS_WALK_CAP,
                                      wait=DivUniRunCombatRegion.WALK_SETTLE_WAIT)
        return self.round_success(status=DivUniRunCombatRegion.STATUS_WALK_STEP,
                                  wait=DivUniRunCombatRegion.WALK_SETTLE_WAIT)

    @node_from(from_name='识别入口', status=STATUS_DOOR_SEEN)
    @node_from(from_name='回出生点', status=STATUS_RETURNED_SPAWN)
    @operation_node(name='找入口')
    def find_entrance(self) -> OperationRoundResult:
        sub_op = DivUniApproachDoor(self.ctx, stop_check=self._stop_at_enemy)
        op_result = sub_op.execute()
        if op_result.success:
            if op_result.status == DivUniRunCombatRegion.STATUS_ENEMY_FOUND:
                # 走到门前的路上认到攻击框(子 op 原地停下):先打完再回来找门
                return self.round_success(status=DivUniRunCombatRegion.STATUS_ENEMY_FOUND)
            return self.round_success(status=DivUniRunCombatRegion.STATUS_AT_DOOR)
        # 失败分两种:还没回过出生点先回出生点重试一次;回过还失败才判本 op 失败
        if self._returned_to_spawn:
            return self.round_fail(
                status=f'回出生点重试过一次仍没走到门前:{op_result.status}')
        log.info('%s 没走到随意门前(%s),回出生点重试',
                 self.display_name, op_result.status)
        return self.round_success(
            status=f'{DivUniRunCombatRegion.STATUS_DOOR_NOT_FOUND}'
                   f'({op_result.status})')

    @node_from(from_name='往前走', status=STATUS_WALK_CAP)
    @node_from(from_name='找入口')  # 兜底:「没走到随意门前(子 op 失败状态)」动态状态也进回出生点
    @operation_node(name='回出生点')
    def return_to_spawn(self) -> OperationRoundResult:
        # 走满步数也没出「随意门」提示:门不在走的这一条路上,从出生点重新走
        if self._returned_to_spawn:
            return self.round_fail(status='已回过一次出生点,走满步数仍没看到随意门')
        sub_op = DivUniReturnToSpawn(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            # 每站只回一次出生点:记下重试过,找入口再失败就判本 op 失败
            self._returned_to_spawn = True
            return self.round_success(status=DivUniRunCombatRegion.STATUS_RETURNED_SPAWN)
        return self.round_fail(status=op_result.status)

    @node_from(from_name='识别入口', status=STATUS_AT_DOOR)
    @node_from(from_name='找入口', status=STATUS_AT_DOOR)
    @node_from(from_name='进门', status=STATUS_REPRESS)
    @operation_node(name='进门')
    def enter_doorway(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if not self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            return self._handle_floor_gone(screen)
        if self._floor_gone:
            # 「楼层类型」消失过又回来 = 已经站在下一站的探索画面,这一站完结
            return self.round_success(status=DivUniRunCombatRegion.STATUS_ENTERED_NEXT)
        self._press_count += 1
        if self._press_count > DivUniRunCombatRegion.MAX_ENTER_PRESSES:
            return self.round_fail(
                status=f'按了 {DivUniRunCombatRegion.MAX_ENTER_PRESSES} 次随意门没反应')
        # 随意门立在 3D 场景里,不是屏上的按钮,入口只有交互键
        # (同 DivUniEnterDoor 按交互键的先例)
        self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
        return self.round_success(status=DivUniRunCombatRegion.STATUS_REPRESS,
                                  wait=DivUniRunCombatRegion.ENTER_SETTLE_WAIT)

    def _handle_floor_gone(self, screen: MatLike) -> OperationRoundResult:
        """「楼层类型」消失(过门动画开始):先认通关结算页——最后一扇门
        出来的是结算页,「分析报告」页签要等开场动画放完才出现,连看几轮;
        等满没出、或「楼层类型」回来(已到下一站),都照旧报「已进入下一站」。
        结算页上的按钮一律不点,回入口页归 DivUniEndAndSettle 或人。"""
        self._floor_gone = True
        if self.round_by_find_area(screen, SETTLE_SCREEN, AREA_SETTLE_REPORT).is_success:
            log.info('%s 认出通关结算页,停在结算页', self.display_name)
            return self.round_success(status=DivUniRunCombatRegion.STATUS_SETTLED)
        self._settle_waits += 1
        if self._settle_waits > DivUniRunCombatRegion.SETTLE_WAIT_MAX_ROUNDS:
            return self.round_success(status=DivUniRunCombatRegion.STATUS_ENTERED_NEXT)
        return self.round_wait(
            status='「楼层类型」已消失,认一下是不是通关结算页,再等一轮',
            wait=DivUniRunCombatRegion.SETTLE_POLL_WAIT)
