import time
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_base import OperationResult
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
    DOOR_STATE_ASLEEP,
    DOOR_STATE_AWAKE,
    EXPLORE_SCREEN,
    AttackBox,
    DivUniRegionResult,
    find_attack_boxes,
    find_pink_door,
    is_against_door,
    is_in_explore,
    read_area_text,
    read_door_state,
    read_region_type,
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation


class DivUniRunCombatRegion(SrOperation):
    """清完一个战斗类区域(普通战斗 / 精英 / 首领通用):从出生点出发,认到
    攻击框(敌人身上的红色圆圈准星,统一走 div_uni_run_utils.find_attack_boxes)
    就调 DivUniEnterFight 打完并收尾。往前走是按住前进键边走边认:每一轮只做
    一轮的事(截图、认攻击框、认楼层类型)就交回框架,停机、暂停、节点超时由
    框架在两轮之间管;认到先松键、停稳以后连认几次,连认都没了(闪烁,移动中
    看到框、停下以后没了)先后退一小步再认一次;一轮耗时连着超预算就改小步子
    (走一小步、停下认)。一场打完先读门:读出醒着(这一站的怪打完了)或往前
    走到了门跟前(门板框宽到门槛、贴到门板上、键帽出现),都调 DivUniApproachDoor
    走到门前,并传认攻击框的检查(路上认到框先打完再找门)。打过以后(战斗
    交回「这一场打完了」或打空,都按过键)读不到门板、或门板在画面里但状态
    读不出,不再按当前朝向直走,也交给 DivUniApproachDoor 去找门;门读出睡着
    照旧接着往前走(还有敌人就往前走认攻击框)。一场都没打过时一切照旧:
    出生朝向正对门,读不到门板就从出生点直走(首领挡门的站靠它走通)。走到
    随意门前按交互键,按过键以后「楼层类型」消失(进入下一站的加载动画)就
    收场;还没按键时这一帧漏认不算到终点,照按键那一段按一次。门前提示是
    别的字(实机见过「调查」「事件」)不当失败,接着往前走。进门以后的弹窗链
    (面具升级、愿力满盈、站点卡)不在本 op,由下一个 op 接手。结算页(通关、
    中途被结算)不在本 op,归 DivUniRunGame 认。
    攻击框离敌人约 1.5~2 米才出现、贴到 1 米以内不出(G19);一步 1 秒走 2 米
    多,比这个范围还长,所以边走边认。打空的框(按了秘技和攻击都没打中)按
    位置记住、这一层里不再信,累计 2 次失败:第一次多半是认错,第二次说明
    这一路的目标都够不着。走到门前没出「随意门」提示按 G30 失败,按读到的
    门状态把「门还睡着」和「站在门的背面」分开写。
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
    - 「认到的攻击框按了秘技和攻击都没打中,累计 2 次」:打空的框累计到
      封顶;
    - 「往前走满 12 秒也没走到门跟前(最后门板框宽 N 像素)」:按着前进键
      的时间走满,最后一次读门还看得到门板、只是框宽没到门槛;墙钟走满
      90 秒时「满 12 秒」写成「走满 90 秒(含停下确认的时间)」;提示框出现
      过又没了的次数大于 0 时再带「(提示框出现过又没了 N 次)」;
    - 「往前走满 12 秒也没看到门板、也没认到攻击框」:走满时连门板都读
      不到;打空过的次数大于 0 时带「(认到过 N 个提示框,按了都没打中)」,
      闪烁次数大于 0 时再带闪烁那句;
    - 「走到随意门前,右下角没有「随意门」提示:门还睡着(依据),这一层
      还有敌人没打」/「…门是醒着的(依据),人没停在门板正面上」/「…门
      还睡着,或站在门的背面(门的状态读不出:原因)」:贴到门板上没出提示,
      DivUniApproachDoor 报「贴到门板上…」时按读到的门状态分开写;
    - 「没走到随意门前:(X)」:X 是 DivUniApproachDoor 的其它失败状态;
    - 「打过以后读不到门板,走到随意门前没走到:(X)」:同上,但这路找门是
      打过以后读不到门板来的(按过键人可能被带偏);X 是 DivUniApproachDoor
      的失败状态原样,「贴到门板上…」那一条仍按读到的门状态分开写;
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
    #: 站着或往前走途中认到攻击框:交给战斗 op
    STATUS_ENEMY_FOUND: ClassVar[str] = '认到攻击框'
    #: 门读不出醒着、也没认到攻击框:开始新的一段往前走(边走边认)
    STATUS_WALK_ON: ClassVar[str] = '接着往前走'
    #: 门读出醒着:这一站的怪打完了,交给走到随意门前的 op 找入口
    STATUS_DOOR_AWAKE: ClassVar[str] = '门是醒着的,改找入口'
    #: 打过以后(按过键,人可能被秘技带走或盲打挪过)读不到门板、或门板在
    #: 画面里但状态读不出:交给走到随意门前的 op 去找门。一场都没打过不交:
    #: 出生朝向正对门,照旧直走
    STATUS_DOOR_LOST: ClassVar[str] = '打过以后,读不到门板,改找入口'
    #: 往前走时到了门跟前(门板框宽到门槛、贴到门板上,或键帽出现)
    STATUS_DOOR_NEAR: ClassVar[str] = '到了门跟前'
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
    #: 按着前进键的时间上限(秒):实机匀速段 3.5~4.7 米/秒(按下后约 0.17 秒才起步);出生点到门 15~25 米
    MAX_WALK_SECONDS: ClassVar[float] = 12.0
    #: 这段往前走的墙钟上限(秒,含停下确认的时间):小步子慢,防一路走到超时
    MAX_WALK_WALL_SECONDS: ClassVar[float] = 90.0
    #: 一轮(截图 + 认攻击框 + 认楼层类型)的耗时预算(秒):超了记一笔,
    #: 连着超就切小步子
    POLL_BUDGET_SECONDS: ClassVar[float] = 0.15
    #: 一轮耗时连续超预算这么多轮就切小步子
    SLOW_POLLS_TO_SWITCH: ClassVar[int] = 3
    #: 往前走时每隔这么多轮读一次门板(读门板要连块,不用每轮都读)
    DOOR_POLL_EVERY: ClassVar[int] = 4
    #: 小步子一步按住方向键的时长(秒):实机 0.2 秒一步含松键后的滑行约 0.4~0.6 米(两次样本),贴着一步 0.5 米的验收线
    SMALL_STEP_SECONDS: ClassVar[float] = 0.2
    #: 松开前进键(或小步走完)后等停稳的时间(秒)
    SMALL_STEP_SETTLE_WAIT: ClassVar[float] = 0.3
    #: 小步子停下后连认攻击框的次数
    SMALL_STEP_POLLS: ClassVar[int] = 3
    #: 按住走停稳后连认攻击框的次数
    CONFIRM_POLLS: ClassVar[int] = 3
    #: 停稳后连认每认之间的等待(秒)
    CONFIRM_POLL_WAIT: ClassVar[float] = 0.1
    #: 识别入口站着连认攻击框的次数(贴边半个准星不是每帧都给得出框)
    IDLE_POLLS: ClassVar[int] = 5
    #: 门板框宽到这个像素数算到了门跟前(出生点读到的门板框宽 88~117)
    NEAR_DOOR_WIDTH_PX: ClassVar[int] = 400
    #: 攻击框打空的失败封顶(次):第一次多半是认错,第二次说明这一路的
    #: 目标都够不着,再走也是白花秘技点
    MAX_MISSES: ClassVar[int] = 2
    #: 门板框宽超过这个像素数不读门的状态(人贴到门前时框会被并宽)
    DOOR_STATE_TRUST_MAX_WIDTH: ClassVar[int] = 600
    #: 按交互键后等「楼层类型」消失的时间(秒)
    ENTER_SETTLE_WAIT: ClassVar[float] = 1.0
    #: 交互键重按封顶(次):按满还没反应判失败
    MAX_ENTER_PRESSES: ClassVar[int] = 3

    #: 往前走的走法:hold 按住前进键边走边认 / step 小步子(走一步停下认)
    _WALK_MODE_HOLD: ClassVar[str] = 'hold'
    _WALK_MODE_STEP: ClassVar[str] = 'step'
    #: 往前走的阶段:walk 走 / confirm 停稳后的连认 / backstep 闪烁以后后退一步
    _PHASE_WALK: ClassVar[str] = 'walk'
    _PHASE_CONFIRM: ClassVar[str] = 'confirm'
    _PHASE_BACKSTEP: ClassVar[str] = 'backstep'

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
        # 函数);「往前走」的时间只在战后处理节点里清零(一场打完从头数,规范
        # G20),走法与阶段在识别入口交「接着往前走」时按新的一段重置
        self._level_type: str = ''  # 本层类型(起点节点现读;读不出为空串)
        self._fights_won: int = 0  # 看到的战斗场数(每次调 DivUniEnterFight,把它的 fights_started 加进来)
        # 这一层打完过至少一场没有(「战后处理」按上一场的按键记录置真):
        # STATUS_FINISHED(按过键)与 STATUS_MISSED(打空,按了秘技和攻击)置真,
        # STATUS_NO_ENEMY(没按过键)不置——没按过键人没动,出生直走的前提还在
        self._fought: bool = False
        self._last_fight_pressed: bool = False  # 上一场战斗按没按过秘技或攻击(含盲打),战后处理按它置 _fought
        self._find_reason_door_lost: bool = False  # 这次找入口是不是「打过以后读不到门板」来的(失败文字按它拼前半句)
        self._reached_door: bool = False  # 走到随意门前了吗(提示认出「随意门」或子 op 走到都算)
        self._door_pressed: bool = False  # 按过随意门吗(进门节点按过交互键就算)
        self._press_count: int = 0  # 进门节点已按交互键的次数
        self._start_waits: int = 0  # 区域开始前连等未认出的轮数
        self._hint_miss_waits: int = 0  # 识别入口键帽在但随意门文字没读到的连等轮数
        # 「往前走」跨轮保留的状态(节点每轮重进;暂停恢复、异常重进都不丢)
        self._holding: bool = False  # 现在按住着前进键
        self._walk_mode: str = DivUniRunCombatRegion._WALK_MODE_HOLD  # 走法(hold / step)
        self._phase: str = DivUniRunCombatRegion._PHASE_WALK  # 阶段(walk / confirm / backstep)
        self._walk_seconds: float = 0.0  # 按着前进键的时间(秒;按住走每轮加本轮按键时长,小步子每步加 SMALL_STEP_SECONDS)
        self._walk_wall_started_at: float | None = None  # 这段往前走第一次按下前进键的时刻(秒;None=还没按下过)
        self._slow_polls: int = 0  # 一轮耗时连续超预算的轮数
        self._poll_count: int = 0  # 这段往前走已走的轮数(读门每 DOOR_POLL_EVERY 轮一次按它数)
        self._confirm_rounds: int = 0  # 停稳后连认已做的次数
        self._confirm_backstepped: bool = False  # 这次停稳的连认里后退过没有(后退后再认还没框就接着走,不再闪烁)
        self._flickers: int = 0  # 闪烁次数(移动中看到框、停下以后没了;写进失败文字)
        self._misses: int = 0  # 攻击框打空的次数(累计到 MAX_MISSES 失败)
        self._missed_boxes: list[tuple[int, int]] = []  # 打空以后不再信的框中心列表(这一层里有效)
        self._last_box: AttackBox | None = None  # 最近认到的攻击框(打空时按它记位置)
        self._door_width_before_fight: int | None = None  # 打以前最后一次读到的门板框宽(像素;没读到为 None)
        self._last_door_width: int | None = None  # 最后一次读门板的结果(宽,像素;没找到门板记 None)

    def _now(self) -> float:
        """本 op 的运行时长(秒,不含暂停):走的时间与墙钟上限都按它算,
        暂停多久计时就停多久。"""
        return self.operation_usage_time

    def handle_pause(self) -> None:
        """暂停时松开前进键:恢复后「往前走」下一轮重新按下。"""
        self._release_forward()

    def after_operation_done(self, result: OperationResult) -> None:
        """收尾松开前进键(成功、失败、停机各条路都经这里)。"""
        SrOperation.after_operation_done(self, result)
        self._release_forward()

    def _release_forward(self) -> None:
        """松开前进键:每个出口、暂停、收尾都先松,不让键挂着。"""
        if not self._holding:
            return
        self.ctx.controller.stop_moving_forward()
        self._holding = False

    def _begin_walk_segment(self) -> None:
        """开始新的一段往前走:从按住走起,轮数与超预算计数清零。一段 =
        从识别入口交「接着往前走」起,到下一次进战斗、到门跟前或走满为止。"""
        self._release_forward()
        self._walk_mode = DivUniRunCombatRegion._WALK_MODE_HOLD
        self._phase = DivUniRunCombatRegion._PHASE_WALK
        self._confirm_backstepped = False
        self._slow_polls = 0
        self._poll_count = 0

    @operation_node(name='区域开始前', is_start_node=True)
    def before_region(self) -> OperationRoundResult:
        screen = self.last_screenshot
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
    @operation_node(name='画面识别')
    def check_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if is_in_explore(self.ctx, screen):
            return self.round_success(status=DivUniRunCombatRegion.STATUS_ON_EXPLORE)
        # 奖励页面、战斗中、过场:交给战斗 op 等打完、处理页面;
        # 本 op 不设「认不出画面就失败」
        return self.round_success(status=DivUniRunCombatRegion.STATUS_NOT_EXPLORE)

    @node_from(from_name='画面识别', status=STATUS_ON_EXPLORE)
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
                # 不当失败,接着往前走(边走边认);看到的字带在日志里
                log.info('%s 门前提示是「%s」,继续往前走', self.display_name, text)
                return self._walk_on()
            # 键帽在但文字没读到(识别偶发):自己数连看的轮数,超了统一失败收尾
            self._hint_miss_waits += 1
            if self._hint_miss_waits > DivUniRunCombatRegion.HINT_TEXT_MAX_WAITS:
                return self._fail_with_evidence(
                    '右下角有交互提示,文字连续几轮没读到',
                    '交互提示的文字没读到', '识别入口失败')
            return self.round_wait(status='键帽在但随意门文字未读到', wait=0.5)
        # 读门:醒着就是这一站的怪打完了,直接找入口,省掉连认;睡着或读不到
        # 才需要认框。门板框宽超过信任上限不读状态(人贴到门前时框会被并宽)
        door = find_pink_door(self.ctx, screen)
        door_asleep = False
        if door is not None:
            self._door_width_before_fight = door.x2 - door.x1
            if self._door_width_before_fight <= DivUniRunCombatRegion.DOOR_STATE_TRUST_MAX_WIDTH:
                state, evidence = read_door_state(screen, door)
                if state == DOOR_STATE_AWAKE:
                    log.info('%s 门是醒着的(%s),这一层打完了,改找入口',
                             self.display_name, evidence)
                    self._find_reason_door_lost = False
                    return self.round_success(
                        status=DivUniRunCombatRegion.STATUS_DOOR_AWAKE)
                door_asleep = state == DOOR_STATE_ASLEEP
        else:
            self._door_width_before_fight = None
        # 站着连认攻击框:贴边半个准星不是每帧都给得出框,多认几次
        for _ in range(DivUniRunCombatRegion.IDLE_POLLS):
            screen = self.screenshot()
            boxes = find_attack_boxes(self.ctx, screen, self.last_screenshot_time,
                                      ignore=tuple(self._missed_boxes))
            if boxes:
                self._last_box = boxes[0]
                log.info('%s 认到攻击框 %s', self.display_name, self._last_box)
                return self.round_success(
                    status=DivUniRunCombatRegion.STATUS_ENEMY_FOUND)
        if self._fought and not door_asleep:
            # 打过以后(按过键,人可能被秘技带走或盲打挪过)门不在画面里、或
            # 门板在画面里但状态读不出(斜着看的窄条、门的背面):按当前朝向
            # 直走没有保证,交给走到随意门前的 op 去找门。G19 的「接着往前走」
            # 只管门睡着——还有敌人就往前走认攻击框;一场都没打过照旧直走
            # (出生朝向正对门)
            self._find_reason_door_lost = True
            log.info('%s 打过以后%s,改找入口', self.display_name,
                     '没看到门板' if door is None else f'门板状态读不出 {door}')
            return self.round_success(
                status=DivUniRunCombatRegion.STATUS_DOOR_LOST)
        self._find_reason_door_lost = False
        return self._walk_on()

    def _walk_on(self) -> OperationRoundResult:
        """开始新的一段往前走:状态按新的一段重置后交给「往前走」节点。"""
        self._begin_walk_segment()
        return self.round_success(status=DivUniRunCombatRegion.STATUS_WALK_ON)

    def _stop_at_enemy(self, screen: MatLike) -> str | None:
        """认攻击框(「识别入口」站着认框、走到随意门前路上每步检查共用):
        认到返回 STATUS_ENEMY_FOUND,没有返回 None。打空过的位置不再信。"""
        boxes = find_attack_boxes(self.ctx, screen, time.time(),
                                  ignore=tuple(self._missed_boxes))
        if boxes:
            self._last_box = boxes[0]
            log.info('%s 认到攻击框 %s', self.display_name, self._last_box)
            return DivUniRunCombatRegion.STATUS_ENEMY_FOUND
        return None

    @node_from(from_name='画面识别', status=STATUS_NOT_EXPLORE)
    @node_from(from_name='识别入口', status=STATUS_ENEMY_FOUND)
    @node_from(from_name='往前走', status=STATUS_ENEMY_FOUND)
    @node_from(from_name='往前走', status=STATUS_NOT_EXPLORE)
    @node_from(from_name='找入口', status=STATUS_ENEMY_FOUND)
    @operation_node(name='进入战斗')
    def enter_fight(self) -> OperationRoundResult:
        sub_op = DivUniEnterFight(self.ctx, technique_first=self.technique_first,
                                  equation_slot=self.equation_slot)
        op_result = sub_op.execute()
        if op_result.success:
            self._fights_won += sub_op.fights_started
            # 「这一场打完了」本身就要求按过键;「附近没有敌人了」没按过键
            # (人没动,出生直走的前提还在),战后处理按它置 _fought
            self._last_fight_pressed = (
                op_result.status == DivUniEnterFight.STATUS_FINISHED)
            return self.round_success(status=op_result.status)
        if op_result.status == DivUniEnterFight.STATUS_MISSED:
            # 打空:这一层里这个位置的框不再信(按位置记,防止同一个认错的
            # 东西每轮都触发);累计两次说明这一路的目标都够不着
            if self._last_box is not None:
                self._missed_boxes.append((self._last_box.cx, self._last_box.cy))
            self._misses += 1
            # 打空按了秘技和攻击键,人可能被演出带走,和打完一样算「打过」
            self._last_fight_pressed = True
            log.info('%s 攻击框打空第 %d 次(%s)', self.display_name,
                     self._misses, self._last_box)
            if self._misses >= DivUniRunCombatRegion.MAX_MISSES:
                return self._fail_with_evidence(
                    f'认到的攻击框按了秘技和攻击都没打中,累计 '
                    f'{DivUniRunCombatRegion.MAX_MISSES} 次',
                    '攻击框打空', '进入战斗失败')
            # 没满:多半是认错的东西,战后接着往前走,走的时间从头数
            return self.round_success(status='打空一次,战后接着往前走')
        return self._fail_with_evidence(
            f'战斗或战后收尾失败:{op_result.status}',
            f'战斗或战后收尾失败({op_result.status})', '进入战斗失败')

    @node_from(from_name='进入战斗')
    @operation_node(name='战后处理')
    def after_fight(self) -> OperationRoundResult:
        # 上一场按过键(打完或打空)就记「打过」:此后读不到门板交给找入口
        self._fought = self._fought or self._last_fight_pressed
        # 一场打完,往前走的时间从头数(规范 G20):按住走的秒数清零,墙钟
        # 起点也重记;走法与阶段由识别入口交「接着往前走」时按新的一段重置
        self._walk_seconds = 0.0
        self._walk_wall_started_at = None
        return self.round_success(status='战后已处理,先读门再动身')

    @node_from(from_name='识别入口', status=STATUS_DOOR_AWAKE)
    @node_from(from_name='识别入口', status=STATUS_DOOR_LOST)
    @node_from(from_name='往前走', status=STATUS_DOOR_NEAR)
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
        if op_result.status.startswith(DivUniApproachDoor.STATUS_AGAINST_NO_PROMPT):
            # 贴到门板上没出提示:读一次门,把「门还睡着」和「站在门的背面」
            # 分开写(规范 G30:状态文字照实区分)
            return self._fail_against_door_text()
        # 规范 G32:子 op 失败直接报失败,不回出生点重试。「打过以后读不到
        # 门板」来的这次找门失败,前半句带上它(G33:写清哪件事没做成)
        if self._find_reason_door_lost:
            return self._fail_with_evidence(
                f'打过以后读不到门板,走到随意门前没走到:({op_result.status})',
                '打过以后没走到随意门前', '找入口失败')
        return self._fail_with_evidence(
            f'没走到随意门前:({op_result.status})',
            f'没走到随意门前({op_result.status})', '找入口失败')

    def _fail_against_door_text(self) -> OperationRoundResult:
        """贴门没出提示的失败文字:再截一张图读门,睡着 / 醒着 / 读不到
        各写各的(门的背面没有样本,「站在门的背面」只在读不到时出现)。"""
        screen: MatLike = self.screenshot()
        door = find_pink_door(self.ctx, screen)
        if door is None:
            return self._fail_with_evidence(
                '走到随意门前,右下角没有「随意门」提示:门还睡着,或站在门的背面'
                '(门的状态读不出:没找到门板)',
                '走到随意门前没出提示', '找入口失败')
        state, note = read_door_state(screen, door)
        if state == DOOR_STATE_ASLEEP:
            status = (f'走到随意门前,右下角没有「随意门」提示:门还睡着({note}),'
                      f'这一层还有敌人没打')
            failed = '走到随意门前门还睡着'
        elif state == DOOR_STATE_AWAKE:
            status = (f'走到随意门前,右下角没有「随意门」提示:门是醒着的({note}),'
                      f'人没停在门板正面上')
            failed = '走到随意门前门醒着但人没停在正面'
        else:
            status = ('走到随意门前,右下角没有「随意门」提示:门还睡着,或站在门的'
                      f'背面(门的状态读不出:{note})')
            failed = '走到随意门前没出提示'
        return self._fail_with_evidence(status, failed, '找入口失败')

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

    @node_from(from_name='识别入口', status=STATUS_WALK_ON)
    @operation_node(name='往前走', screenshot_before_round=False)
    def walk_forward(self) -> OperationRoundResult:
        """往前走:每一轮只做一轮的事就交回框架(停机、暂停、节点超时由
        框架在两轮之间管,同模拟宇宙按住前进边走边认的先例),按住走与
        小步子两路,停稳后连认与闪烁后退也按阶段走。"""
        if self._phase == DivUniRunCombatRegion._PHASE_CONFIRM:
            return self._confirm_round()
        if self._phase == DivUniRunCombatRegion._PHASE_BACKSTEP:
            return self._backstep_round()
        if self._walk_mode == DivUniRunCombatRegion._WALK_MODE_STEP:
            return self._small_step_round()
        return self._hold_walk_round()

    def _hold_walk_round(self) -> OperationRoundResult:
        """按住前进键边走边认的一轮:按下、截图、认框;认到先松键,交给
        停稳后的连认。"""
        if not self._holding:
            # 3D 场景走路没有屏上控件,按住前进键(模拟宇宙楼层移动同一做法)
            self.ctx.controller.start_moving_forward()
            self._holding = True
            if self._walk_wall_started_at is None:
                self._walk_wall_started_at = self._now()
        t0 = self._now()
        screen: MatLike = self.screenshot()
        boxes = find_attack_boxes(self.ctx, screen, self.last_screenshot_time,
                                  ignore=tuple(self._missed_boxes))
        if boxes:
            self._release_forward()
            self._last_box = boxes[0]
            self._phase = DivUniRunCombatRegion._PHASE_CONFIRM
            self._confirm_rounds = 0
            self._confirm_backstepped = False
            log.info('%s 认到攻击框 %s,松开前进键,停稳后连认',
                     self.display_name, self._last_box)
            return self.round_wait(status='认到提示框,松开前进键,等停稳',
                                   wait=DivUniRunCombatRegion.SMALL_STEP_SETTLE_WAIT)
        # 门板每隔几轮读一次:宽到门槛或贴到门板上就是到了门跟前
        if self._poll_count % DivUniRunCombatRegion.DOOR_POLL_EVERY == 0:
            near_result = self._poll_door(screen)
            if near_result is not None:
                return near_result
        if self.round_by_find_area(
                screen, EXPLORE_SCREEN, '提示-交互键').is_success:
            # 键帽出现:人已贴到某个交互点跟前,交给走到随意门前的 op 认字
            self._release_forward()
            return self.round_success(status=DivUniRunCombatRegion.STATUS_DOOR_NEAR)
        if not is_in_explore(self.ctx, screen):
            # 战后页面、战斗画面弹了上来:交给战斗 op 收完再回来
            self._release_forward()
            return self.round_success(status=DivUniRunCombatRegion.STATUS_NOT_EXPLORE)
        # 键从本轮开始到交回框架一直按着,走的时间按本轮耗时加
        elapsed = self._now() - t0
        self._walk_seconds += elapsed
        self._poll_count += 1
        if elapsed > DivUniRunCombatRegion.POLL_BUDGET_SECONDS:
            self._slow_polls += 1
        else:
            self._slow_polls = 0
        if self._slow_polls >= DivUniRunCombatRegion.SLOW_POLLS_TO_SWITCH:
            # 一轮耗时连着超预算:改小步子,停下认,不再按住跑
            self._release_forward()
            self._walk_mode = DivUniRunCombatRegion._WALK_MODE_STEP
            log.info('%s 一轮耗时连续 %d 轮超预算(%.2f 秒),改小步子',
                     self.display_name, self._slow_polls, elapsed)
            return self.round_wait(status='一轮耗时连续 '
                                   f'{DivUniRunCombatRegion.SLOW_POLLS_TO_SWITCH} '
                                   f'轮超预算,改小步子', wait=0)
        if (self._walk_seconds >= DivUniRunCombatRegion.MAX_WALK_SECONDS
                or self._walk_wall_started_at is not None
                and self._now() - self._walk_wall_started_at
                > DivUniRunCombatRegion.MAX_WALK_WALL_SECONDS):
            return self._walk_cap_exit(screen)
        return self.round_wait(status='按住前进键往前走,边走边认', wait=0)

    def _small_step_round(self) -> OperationRoundResult:
        """小步子的一轮:走一小步(停下认;含松键后的滑行一步约 0.4~0.6 米),交给
        停稳后的连认。出口与按住走相同(认到框、到了门跟前、键帽、不在
        对局探索、走满时间),认框与门板、键帽、楼层类型的检查在连认的
        第一认里做。"""
        # 3D 场景走路没有屏上控件,按一下方向键走一小步
        self.ctx.controller.move('w', DivUniRunCombatRegion.SMALL_STEP_SECONDS)
        self._walk_seconds += DivUniRunCombatRegion.SMALL_STEP_SECONDS
        self._poll_count += 1
        if self._walk_wall_started_at is None:
            self._walk_wall_started_at = self._now()
        if (self._walk_seconds >= DivUniRunCombatRegion.MAX_WALK_SECONDS
                or self._now() - self._walk_wall_started_at
                > DivUniRunCombatRegion.MAX_WALK_WALL_SECONDS):
            return self._walk_cap_exit(self.screenshot())
        self._phase = DivUniRunCombatRegion._PHASE_CONFIRM
        self._confirm_rounds = 0
        self._confirm_backstepped = False
        return self.round_wait(status='小步往前走一步,停下认攻击框',
                               wait=DivUniRunCombatRegion.SMALL_STEP_SETTLE_WAIT)

    def _confirm_round(self) -> OperationRoundResult:
        """停稳后的连认:小步子的第一认顺带读门板、键帽、楼层类型;按住
        走的连认只认框。连认满还没框:按住走是「闪烁」(移动中看到框、
        停下以后没了),先后退一小步再认一次;小步子人本来是停着的,直接
        接着走。"""
        screen: MatLike = self.screenshot()
        first_of_step = (self._walk_mode == DivUniRunCombatRegion._WALK_MODE_STEP
                         and self._confirm_rounds == 0)
        if first_of_step:
            near_result = self._poll_door(screen)
            if near_result is not None:
                return near_result
            if self.round_by_find_area(
                    screen, EXPLORE_SCREEN, '提示-交互键').is_success:
                return self.round_success(
                    status=DivUniRunCombatRegion.STATUS_DOOR_NEAR)
            if not is_in_explore(self.ctx, screen):
                return self.round_success(
                    status=DivUniRunCombatRegion.STATUS_NOT_EXPLORE)
        boxes = find_attack_boxes(self.ctx, screen, self.last_screenshot_time,
                                  ignore=tuple(self._missed_boxes))
        if boxes:
            self._last_box = boxes[0]
            log.info('%s 停稳后认到攻击框 %s', self.display_name, self._last_box)
            return self.round_success(
                status=DivUniRunCombatRegion.STATUS_ENEMY_FOUND)
        self._confirm_rounds += 1
        # 小步子人本来是停着的,连认次数另算;按住走连认满才是闪烁
        polls = (DivUniRunCombatRegion.SMALL_STEP_POLLS
                 if self._walk_mode == DivUniRunCombatRegion._WALK_MODE_STEP
                 else DivUniRunCombatRegion.CONFIRM_POLLS)
        if self._confirm_rounds < polls:
            return self.round_wait(status='停稳后连认攻击框',
                                   wait=DivUniRunCombatRegion.CONFIRM_POLL_WAIT)
        if (self._walk_mode == DivUniRunCombatRegion._WALK_MODE_HOLD
                and not self._confirm_backstepped):
            # 闪烁:先后退一小步(G4 允许后退)再认一次,只再认这一次
            self._flickers += 1
            self._phase = DivUniRunCombatRegion._PHASE_BACKSTEP
            self._confirm_backstepped = True
            log.info('%s 提示框停稳后没了(第 %d 次),先后退一小步再认',
                     self.display_name, self._flickers)
            return self.round_wait(status='提示框没了,先后退一小步再认', wait=0)
        # 后退后再认还没有,或小步子的连认认满:接着往前走
        self._phase = DivUniRunCombatRegion._PHASE_WALK
        return self.round_wait(status='停下没认到攻击框,接着往前走', wait=0)

    def _backstep_round(self) -> OperationRoundResult:
        """闪烁后的后退:退一小步、等停稳,再认一次(连认计数按只剩一认
        预置),认到就进战斗,还没有就接着往前走。"""
        self.ctx.controller.move('s', DivUniRunCombatRegion.SMALL_STEP_SECONDS)
        self._phase = DivUniRunCombatRegion._PHASE_CONFIRM
        self._confirm_rounds = DivUniRunCombatRegion.CONFIRM_POLLS - 1
        return self.round_wait(status='后退一小步,再认一次攻击框',
                               wait=DivUniRunCombatRegion.SMALL_STEP_SETTLE_WAIT)

    def _poll_door(self, screen: MatLike) -> OperationRoundResult | None:
        """往前走途中读一次门板:宽到门槛或贴到门板上算到了门跟前,松键
        交给找入口;这次没读到门板时「最后一次读门的结果」记 None。"""
        door = find_pink_door(self.ctx, screen)
        if door is None:
            self._last_door_width = None
            return None
        width = door.x2 - door.x1
        self._last_door_width = width
        self._door_width_before_fight = width
        if (width >= DivUniRunCombatRegion.NEAR_DOOR_WIDTH_PX
                or is_against_door(self.ctx, door)):
            self._release_forward()
            log.info('%s 门板框宽 %d,到了门跟前', self.display_name, width)
            return self.round_success(status=DivUniRunCombatRegion.STATUS_DOOR_NEAR)
        return None

    def _walk_cap_exit(self, screen: MatLike) -> OperationRoundResult:
        """走满时间上限:先松键,门前提示是「随意门」就当到了门前,否则按
        最后一次读门的结果拼失败文字(G33 三样)。"""
        self._release_forward()
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, '文本-交互对象')
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            log.info('%s 走满时间,右下角是随意门提示,到位', self.display_name)
            self._reached_door = True
            return self.round_success(status=DivUniRunCombatRegion.STATUS_AT_DOOR)
        return self._walk_cap_fail()

    def _walk_cap_fail(self) -> OperationRoundResult:
        """走满时间的失败文字,按最后一次读门的结果分:看得到门板说明没走
        到门跟前(人被挡住),看不到说明门不在走的这条路上;墙钟走满按墙钟
        写,打空与闪烁的次数带上。"""
        if (self._walk_wall_started_at is not None
                and self._now() - self._walk_wall_started_at
                > DivUniRunCombatRegion.MAX_WALK_WALL_SECONDS):
            seconds_text = (f'{DivUniRunCombatRegion.MAX_WALK_WALL_SECONDS:.0f} '
                            f'秒(含停下确认的时间)')
        else:
            seconds_text = f'{DivUniRunCombatRegion.MAX_WALK_SECONDS:.0f} 秒'
        flicker_text = (f'(提示框出现过又没了 {self._flickers} 次)'
                        if self._flickers > 0 else '')
        if self._last_door_width is not None:
            return self._fail_with_evidence(
                f'往前走满 {seconds_text}也没走到门跟前'
                f'(最后门板框宽 {self._last_door_width} 像素){flicker_text}',
                '往前走没走到门跟前', '往前走失败')
        miss_text = (f'(认到过 {self._misses} 个提示框,按了都没打中)'
                     if self._misses > 0 else '')
        return self._fail_with_evidence(
            f'往前走满 {seconds_text}也没看到门板、也没认到攻击框'
            f'{miss_text}{flicker_text}',
            '往前走没看到门板', '往前走失败')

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
