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
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    AREA_FLOOR_TYPE,
    EXPLORE_SCREEN,
    DivUniRegionResult,
    find_pink_door,
    is_in_explore,
    read_area_text,
    read_region_type,
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation


class DivUniRunCombatRegion(SrOperation):
    """清完一个战斗类区域(普通战斗 / 精英 / 首领通用):从出生点往前走,
    往前走的整段路每一步都认攻击框(识别模型认出的「界面提示可攻击 /
    界面提示被锁定」,也就是敌人身上的红色圆圈准星),看到就调
    DivUniEnterFight 打完并收尾、从原地接着走——出生点先认一次,自己
    往前走的每一步回看一次,看到门板交给 DivUniApproachDoor 走的每一步
    也带着同样的检查(构造传回调)。走到随意门前按交互键,按过键以后
    「楼层类型」消失(进入下一站的加载动画)就收场;还没按键时这一帧
    漏认不算到终点,照按键那一段按一次。结算页(通关、中途被结算)不在
    本 op,归 DivUniRunGame 认。
    攻击框只在敌人离人物约 1.5~2 米、敌人全身在画面里时出现;贴到 1 米
    以内、离 8 米以上都不出,这时本 op 当这片没有敌人、照常往前走——
    所以要从出生点发起,发起时人别贴着敌人(出生朝向正对本站的门,敌人
    在出生点到门这条路上,往前走自然走进 1.5~2 米)。
    往前走的步数上限 12 步、每步按住方向键 1 秒;打完仗人物的朝向不一定
    对着门,所以没出交互提示时每步顺手找一次门板,看到门板就调
    DivUniApproachDoor 对准门走过去;走满 12 步还没看到门板,门就不在走的
    这一条路上,直接失败(层操作单元规范 G32:失败直接返回,不自己回出生
    点重试;暂离重进归外层)。
    门前提示是别的字(实机见过「调查」「事件」)不当失败,继续往前走。
    进门以后的弹窗链(面具升级、愿力满盈、站点卡)不在本 op,由下一个
    op 接手。
    起点:差分宇宙-探索(人在一个战斗类区域的出生点);终点:按过交互键
    以后「楼层类型」消失(进入下一站)。
    副作用:不可逆——战斗打了,战后的祝福、奇物按规则挑了、方程按位置
    选了,门按了就离开这一站。
    成功和失败都交三样(规范 G36):运行结果的 data 里是 DivUniRegionResult
    (层的类型、做成了哪些、没做成的事);层的类型是起点节点用画面档读数
    区现读的,读不出为空串。
    失败状态写规范 G33 的三样:人停在哪一步、哪件事没做成、这一层做成了
    哪些——每条失败状态的后半句拼做成了的(有做成写「;这一层做成了:…」,
    各条用「、」连,与 data 里 done 一致;一件没做成写「;这一层还没做成
    别的事」),失败出口各存一张截图。失败状态(人停在哪):
    - 「起点不对或画面未认出,应在差分宇宙-探索画面(认出的是「X」)」:
      开始时不在对局探索,再看几轮仍认不出;
    - 「战斗或战后收尾失败:X」:X 是 DivUniEnterFight 的失败状态;
    - 「往前走满步数上限也没看到随意门」:门不在往前走的这条路上,没走到
      门前;
    - 「没走到随意门前:(X)」:X 是 DivUniApproachDoor 的失败状态;
    - 「右下角有交互提示,文字连续几轮没读到」:键帽认出但随意门文字连几
      轮读不出;
    - 「按了 3 次随意门没反应」:门前提示在了但「楼层类型」一直不消失。
    耗时约 1~3 分钟,经 MCP 跑要用不等待结果的方式发起(block=false),
    再用 get_run_status 取结果。

    :param technique_first: 开战先试秘技,原样传给 DivUniEnterFight;精英、
        首领按能不能补秘技点决定,默认 True。
    :param equation_slot: 「选择方程」页每页选左起第几张,1~3;其它值构造时
        抛 ValueError。默认 1。
    """

    STATUS_ON_EXPLORE: ClassVar[str] = '在对局探索'
    STATUS_NOT_EXPLORE: ClassVar[str] = '不在对局探索(战斗或战后页面)'
    STATUS_ENEMY_FOUND: ClassVar[str] = '认到攻击框'
    STATUS_NO_ENEMY: ClassVar[str] = '没有攻击框'
    STATUS_WALK_STEP: ClassVar[str] = '已往前走一步'
    STATUS_NO_HINT: ClassVar[str] = '门前没有交互提示'
    #: 看到门板但还没到门前:不等走满步数,改找入口对准走过去
    STATUS_DOOR_SEEN: ClassVar[str] = '看到门板了,改找入口'
    #: 已站在随意门正前方(右下角有 F 随意门提示)
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'
    #: 已按一次交互键,自环再验一次「楼层类型」是否消失
    STATUS_REPRESS: ClassVar[str] = '已按交互键,再验一次'
    #: 成功收场状态:按过交互键、「楼层类型」消失(已进入下一站)
    STATUS_ENTERED_NEXT: ClassVar[str] = '已进入下一站'

    #: 起点节点连对局探索都认不出时的连等轮数
    #: (这张画面的标志线上有过连续几帧漏认的记录)
    START_MAX_WAITS: ClassVar[int] = 3
    #: 键帽认出、提示文字连续几轮读不到就失败的连等轮数封顶
    HINT_TEXT_MAX_WAITS: ClassVar[int] = 3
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

    def __init__(self, ctx: SrContext, technique_first: bool = True,
                 equation_slot: int = 1):
        """
        :param ctx: 上下文
        :param technique_first: 开战先试秘技,传给 DivUniEnterFight
        :param equation_slot: 选择方程页每页选左起第几张,1~3
        """
        if equation_slot not in (1, 2, 3):
            raise ValueError(f'equation_slot 只支持 1~3,收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 清完一个战斗区域')
        self.technique_first: bool = technique_first  # 开战先试秘技(传给战斗 op)
        self.equation_slot: int = equation_slot  # 选择方程页每页选左起第几张(1 起)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点
        # 函数);「往前走」的步数只在战后处理节点里清零(战斗挪了人物位置)
        self._level_type: str = ''  # 本层类型(起点节点现读;读不出为空串)
        self._fights_won: int = 0  # 打赢的场数(「进入战斗」子 op 成功返回一次记一场)
        self._reached_door: bool = False  # 走到随意门前了吗(提示认出「随意门」或子 op 走到都算)
        self._door_pressed: bool = False  # 按过随意门吗(进门节点按过交互键就算)
        self._walk_steps: int = 0  # 已往前走的步数
        self._press_count: int = 0  # 进门节点已按交互键的次数
        self._start_waits: int = 0  # 区域开始前连等未认出的轮数
        self._hint_miss_waits: int = 0  # 识别入口键帽在但随意门文字没读到的连等轮数
        self._model_loaded: bool = False  # 识别模型是否已在本 op 里加载过

    @operation_node(name='区域开始前', is_start_node=True)
    def before_region(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if not self._model_loaded:
            # 经 MCP 单跑时没有别的代码加载识别模型,起点这里加载一次
            self.ctx.init_for_sim_uni()
            self._model_loaded = True
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name == EXPLORE_SCREEN:
            # 层的类型现读一次交进结果(读不出为空串,不挡这一层接着走)
            self._level_type = read_region_type(self.ctx, screen) or ''
            return self.round_success(status='在对局探索')
        self._start_waits += 1
        if self._start_waits > DivUniRunCombatRegion.START_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self._fail_with_evidence(
                f'起点不对或画面未认出,应在差分宇宙-探索画面'
                f'(认出的是「{full_name if full_name else "未认出"}」)',
                '起点不对或画面未认出', '区域开始前失败')
        # 这张画面的标志线上有过连续几帧漏认的记录,再看几轮
        return self.round_wait(status='起点不对或画面未认出,应在差分宇宙-探索画面,再看一轮',
                               wait=1)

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
                                  equation_slot=self.equation_slot)
        op_result = sub_op.execute()
        if op_result.success:
            self._fights_won += 1
            return self.round_success(status=op_result.status)
        return self._fail_with_evidence(
            f'战斗或战后收尾失败:{op_result.status}',
            f'战斗或战后收尾失败({op_result.status})', '进入战斗失败')

    @node_from(from_name='进入战斗')
    @operation_node(name='战后处理')
    def after_fight(self) -> OperationRoundResult:
        # 战斗可能挪了人物的位置:清零「往前走」的步数,重新从这一步数起;
        # 没有小地图,不用转回原朝向
        self._walk_steps = 0
        return self.round_success(status='战后已处理,重新识别画面')

    @node_from(from_name='识别敌人', status=STATUS_NO_ENEMY)
    @operation_node(name='识别入口')
    def check_entrance(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 在不在门前两条任一:键帽模板命中;或「文本-交互对象」读出
        # 「随意门」——键帽后面是深色景物时模板认不出(同 DivUniApproachDoor)
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, '提示-交互键').is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, '文本-交互对象')
        if text != '':
            self._hint_miss_waits = 0
        if hint_found or str_utils.find_by_lcs(text, '随意门', percent=0.7):
            if str_utils.find_by_lcs(text, '随意门', percent=0.7):
                log.info('%s 右下角出现随意门交互提示,到位', self.display_name)
                self._reached_door = True
                return self.round_success(status=DivUniRunCombatRegion.STATUS_AT_DOOR)
            if text != '':
                # 走在路上踩到别的交互点是常事(实机见过「调查」「事件」):
                # 不当失败,当作门前没有可用提示继续往前走;看到的字带在状态里
                log.info('%s 门前提示是「%s」,继续往前走', self.display_name, text)
                return self.round_success(
                    status=f'门前提示是「{text}」,继续往前走')
            # 键帽在但文字没读到(识别偶发):自己数连看的轮数,超了统一失败收尾
            self._hint_miss_waits += 1
            if self._hint_miss_waits > DivUniRunCombatRegion.HINT_TEXT_MAX_WAITS:
                return self._fail_with_evidence(
                    '右下角有交互提示,文字连续几轮没读到',
                    '交互提示的文字没读到', '识别入口失败')
            return self.round_wait(status='键帽在但随意门文字未读到', wait=0.5)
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
            # 走满步数门不在这一条路上:规范 G32 直接失败,不回出生点重试
            return self._fail_with_evidence('往前走满步数上限也没看到随意门',
                                            '往前走满步数上限也没看到随意门',
                                            '往前走失败')
        return self.round_success(status=DivUniRunCombatRegion.STATUS_WALK_STEP,
                                  wait=DivUniRunCombatRegion.WALK_SETTLE_WAIT)

    @node_from(from_name='识别入口', status=STATUS_DOOR_SEEN)
    @operation_node(name='找入口')
    def find_entrance(self) -> OperationRoundResult:
        sub_op = DivUniApproachDoor(self.ctx, stop_check=self._stop_at_enemy)
        op_result = sub_op.execute()
        if op_result.success:
            if op_result.status == DivUniRunCombatRegion.STATUS_ENEMY_FOUND:
                # 走到门前的路上认到攻击框(子 op 原地停下):先打完再回来找门
                return self.round_success(status=DivUniRunCombatRegion.STATUS_ENEMY_FOUND)
            self._reached_door = True
            return self.round_success(status=DivUniRunCombatRegion.STATUS_AT_DOOR)
        # 规范 G32:子 op 失败直接报失败,不回出生点重试
        return self._fail_with_evidence(
            f'没走到随意门前:({op_result.status})',
            f'没走到随意门前({op_result.status})', '找入口失败')

    @node_from(from_name='识别入口', status=STATUS_AT_DOOR)
    @node_from(from_name='找入口', status=STATUS_AT_DOOR)
    @node_from(from_name='进门', status=STATUS_REPRESS)
    @operation_node(name='进门')
    def enter_doorway(self) -> OperationRoundResult:
        screen = self.last_screenshot
        floor_gone = not self.round_by_find_area(
            screen, EXPLORE_SCREEN, AREA_FLOOR_TYPE).is_success
        if floor_gone and self._press_count > 0:
            # 「楼层类型」消失 = 进入下一站的加载动画已开始,这一站完结;
            # 没按过交互键时这一帧漏认不算到终点,照按键那一段按一次
            return self.round_success(status=DivUniRunCombatRegion.STATUS_ENTERED_NEXT,
                                      data=self._region_result())
        self._press_count += 1
        if self._press_count > DivUniRunCombatRegion.MAX_ENTER_PRESSES:
            return self._fail_with_evidence(
                f'按了 {DivUniRunCombatRegion.MAX_ENTER_PRESSES} 次随意门没反应',
                '随意门没按动', '进门失败')
        # 随意门立在 3D 场景里,不是屏上的按钮,入口只有交互键
        # (同 DivUniEnterDoor 按交互键的先例)
        self._door_pressed = True
        self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
        return self.round_success(status=DivUniRunCombatRegion.STATUS_REPRESS,
                                  wait=DivUniRunCombatRegion.ENTER_SETTLE_WAIT)

    def _done_list(self) -> list[str]:
        """这一层做成了的各条(规范 G33 的第三样),data 与失败状态后半句共用。"""
        done: list[str] = []
        if self._fights_won > 0:
            done.append(f'打了 {self._fights_won} 场战斗')
        if self._reached_door:
            done.append('走到了随意门前')
        if self._door_pressed:
            done.append('按了随意门')
        return done

    def _done_suffix(self) -> str:
        """失败状态的后半句(G33 三样的第三样):拼上做成了的各条;一件
        都没做成写还没做成别的事。"""
        done = self._done_list()
        if not done:
            return ';这一层还没做成别的事'
        return ';这一层做成了:' + '、'.join(done)

    def _region_result(self, failed_text: str | None = None) -> DivUniRegionResult:
        """汇总这一层的三样结果(规范 G36):成功时没做成的事为空,失败时
        由调用方传入失败那一刻没做成的那个动作(failed 不带状态后半句)。"""
        return DivUniRegionResult(
            level_type=self._level_type,
            done=self._done_list(),
            failed=[failed_text] if failed_text else [],
        )

    def _fail_with_evidence(self, fail_status: str, failed_text: str,
                            prefix: str) -> OperationRoundResult:
        """失败出口的统一收尾(规范 G33):状态文字拼已做成后半句、存一张
        截图、文件名进日志、data 带三样(failed 不带后半句)。"""
        status = fail_status + self._done_suffix()
        file_name = self.save_screenshot(prefix=prefix)
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(status=status,
                               data=self._region_result(failed_text))
