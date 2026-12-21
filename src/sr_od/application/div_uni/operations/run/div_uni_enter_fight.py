import time
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.entry.div_uni_choose_equation import (
    DivUniChooseEquation,
)
from sr_od.application.div_uni.operations.run.div_uni_choose_bless import (
    DivUniChooseBless,
)
from sr_od.application.div_uni.operations.run.div_uni_choose_curio import (
    DivUniChooseCurio,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
    find_notice_screen,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    is_in_battle,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation
from sr_od.operations.technique import get_technique_point


class DivUniEnterFight(SrOperation):
    """打完眼前的一场战斗:对识别模型认出的「可攻击 / 被锁定」提示框发起
    攻击(可选先按秘技),等自动战斗打完,把战后的说明弹窗、选择祝福、
    选择方程、选择奇物各页处理掉,直到回到对局探索且连续 2 秒认不出
    提示框。战后每轮按画面判,先后是:战斗失败页就按战斗失败收场;说明
    弹窗点空白关掉;战斗画面(用 is_in_battle 判,两个全程图标都命中)只等;
    回到对局探索算完;选择祝福、选择方程、选择奇物各页照常选;都不是就按
    「停在不认识的页面」连等,连等 UNKNOWN_PAGE_MAX_WAITS 轮(容画面过渡)
    失败并写明认出的画面名、存图;战斗进行中的等待另由本节点的轮数封顶
    兜底。
    起点:差分宇宙-探索(敌人在跟前,调用方已认到提示框),或战斗中、
    战后页面上(上一场还没收尾)。第一次进起点、又不在对局探索时,认一遍
    「战斗或战后页面」的标志(战斗画面用 is_in_battle 判,战后各选择页按
    标题、说明弹窗按关闭文字、战斗失败页按标题),认出任意一个才交给
    战后处理;
    一个都认不出等 1 秒再看,连等 10 轮仍认不出失败「起点画面不是战斗或
    战后页面(认出的是「X」)」(防在无关画面上把干等当战斗)。第二次以后
    进起点(攻击后、战后处理回来)行为不变:什么都认不出也只等、不失败
    ——战斗结束只看「进了奖励页面」或「回到了对局探索」两个信号,中间
    状态一律只等。
    终点:差分宇宙-探索(附近没有敌人)。打过和没打过收场都是这一个状态,
    打进战斗的场数看属性 fights_started:头一回看到战斗画面或战后页面记一场
    (按过攻击或秘技以后画面还没离开对局探索就收场的,那一场记在下一次运行的
    账上),回到对局探索以后再看到,再记一场;运行失败时不可用。
    副作用:不可逆——这场战斗打了就是打了,战后的祝福、奇物按规则选定、
    方程按位置选定,选定即生效;technique_first 开着时先按秘技,可能用掉
    秘技点;秘技点不足时游戏弹的补点窗口只点「取消」,不吃零食。
    等待上限:「战斗还在打」的等待不变(「战后处理」最多等 MAX_WAIT_ROUNDS
    轮、每轮等 2 秒(加识别约 2.5 秒),约 4~5 分钟;那个节点另有 480 秒的
    时间兜底);停在不认识的页面另有连等封顶。
    耗时约 1 分钟,经 MCP 跑要用不等待结果的方式发起(block=false),
    再用 get_run_status 取结果。

    :param technique_first: 先试秘技开战:认到提示框且读到的秘技点大于 0
        (读不到、或读出比上限还大的数,都按 0)就按秘技,否则直接攻击。默认 False。
    :param equation_slot: 「选择方程」页每页选左起第几张,1~3,原样交给
        DivUniChooseEquation;其它值构造时抛 ValueError。默认 1。
    """

    STATUS_ON_EXPLORE: ClassVar[str] = '在对局探索'
    STATUS_NOT_EXPLORE: ClassVar[str] = '不在对局探索(战斗或战后页面)'
    #: 有提示框、已按秘技或攻击
    STATUS_ATTACKED: ClassVar[str] = '已按秘技或攻击'
    #: 成功收场状态:连续 2 秒认不出提示框
    STATUS_NO_ENEMY: ClassVar[str] = '附近没有敌人了'
    STATUS_BATTLE_LOST: ClassVar[str] = '这场战斗打输了'

    #: 连续这么久认不出提示框就收场(秒):打完回到对局探索后提示框可能
    #: 晚一两秒才消失,从回到对局探索重新起算
    NO_ALERT_EXIT_SECONDS: ClassVar[float] = 2
    #: 认到提示框却连续这么久没进过战斗就判攻击没打中(秒):秘技只有敌人
    #: 在正前方约 3~4 米内才打得中,更远会打空、不扣点,打空就退回攻击,
    #: 这个封顶管「一直打不中」的循环
    NO_BATTLE_SECONDS: ClassVar[float] = 20
    #: 攻击后等转场的时间(秒):进战斗要播一段过场
    ATTACK_SETTLE_WAIT: ClassVar[float] = 1.5
    #: 没有提示框时两次识别之间的间隔(秒)
    NO_ALERT_ROUND_WAIT: ClassVar[float] = 0.5
    #: 等战斗结束的总轮数封顶:位面首领战后有 10 多秒的像素过场,要把它
    #: 和战斗本身都留够
    MAX_WAIT_ROUNDS: ClassVar[int] = 120
    #: 战后处理节点的时间兜底(秒):轮数封顶之外再兜一层(子 op 的耗时也算)
    WAIT_NODE_TIMEOUT: ClassVar[float] = 480
    #: 等战斗结束每轮的等待(秒)
    WAIT_ROUND_WAIT: ClassVar[float] = 2
    #: 关说明弹窗连点封顶(次):实机见过连弹 3 层,留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 10
    #: 秘技点读数的上限:读出比它大的数是读错了(实机把 4 读成过 7)
    MAX_TECHNIQUE_POINTS: ClassVar[int] = 5
    #: 第一次进起点、不在对局探索时的连等封顶(轮,每轮 1 秒):等画面
    #: 从过场里稳定出来
    MAX_START_WAITS: ClassVar[int] = 10
    #: 战后停在不认识的页面的连等封顶(轮,每轮等 WAIT_ROUND_WAIT 合计约
    #: 19 秒):位面首领战后的像素过场 10 多秒,容得下它再留余量
    UNKNOWN_PAGE_MAX_WAITS: ClassVar[int] = 8
    #: 「战斗或战后页面」的标志清单(画面,区域):战后各选择页、说明弹窗、
    #: 战斗失败页;第一次进起点、不在对局探索时逐个认,战斗画面另用
    #: div_uni_run_utils.is_in_battle 判(两个全程图标都命中),认出任意
    #: 一个才算真的在战斗 / 战后流程里
    BATTLE_PAGE_MARKS: ClassVar[list[tuple[str, str]]] = [
        ('差分宇宙-选择祝福', '标题-选择祝福'),
        ('差分宇宙-选择方程', '标题-选择方程'),
        ('差分宇宙-选择奇物', '标题-选择奇物'),
        ('差分宇宙-说明弹窗', '文本-点击空白处关闭'),
        ('差分宇宙-挑战说明弹窗', '文本-点击空白处关闭'),
        ('差分宇宙-面具升级', '文本-点击空白处关闭'),
        ('大世界-战斗失败', '标题-战斗失败'),
    ]

    def __init__(self, ctx: SrContext, technique_first: bool = False,
                 equation_slot: int = 1):
        """
        :param ctx: 上下文
        :param technique_first: 先试秘技开战
        :param equation_slot: 选择方程页每页选左起第几张,1~3
        """
        if equation_slot not in (1, 2, 3):
            raise ValueError(f'equation_slot 只支持 1~3,收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 打完眼前的战斗')
        self.technique_first: bool = technique_first  # 先试秘技开战
        self.equation_slot: int = equation_slot  # 选择方程页每页选左起第几张(1 起)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._wait_rounds: int = 0  # 战后处理节点的累计轮数
        #: 本次运行看到的战斗场数:头一回看到战斗画面或战后页面记一场;运行
        #: 失败时不可用
        self.fights_started: int = 0
        #: 这一场记过账了没:回到对局探索时归零,下一次看到战斗或战后页面再记
        self._battle_counted: bool = False
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniEnterFight.MAX_POPUP_CLICKS)
        # 三个计时(参照模拟宇宙进战斗的用法)在 handle_init 里按当下重置
        self.last_alert_time: float = 0  # 上次认到提示框的时间
        self.last_no_alert_time: float = 0  # 上次没认到提示框的时间
        self.last_not_in_world_time: float = 0  # 上次不在对局探索(战斗/奖励页/过场)的时间
        self._started: bool = False  # 本次运行是否已进过一次起点节点
        self._start_waits: int = 0  # 第一次进起点时等「战斗或战后页面」标志的连等轮数
        self._unknown_waits: int = 0  # 战后处理停在不认识的页面的连等轮数

    def handle_init(self) -> None:
        """每次 execute 前把三个计时按当下重置,起点加固状态和场数归零。"""
        now = time.time()
        self.last_alert_time = now
        self.last_no_alert_time = now
        self.last_not_in_world_time = now
        self._started = False
        self._start_waits = 0
        self.fights_started = 0
        self._battle_counted = False

    @node_from(from_name='攻击', status=STATUS_ATTACKED)
    @node_from(from_name='战后处理')
    @operation_node(name='进入战斗', is_start_node=True)
    def check_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot
        now = time.time()
        if self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            # 回到对局探索:没有提示框的计时从现在重新起算
            # (打完回到探索后提示框可能晚一两秒才消失)
            self._started = True
            self._battle_counted = False
            self.last_alert_time = now
            self.last_no_alert_time = now
            return self.round_success(status=DivUniEnterFight.STATUS_ON_EXPLORE)
        if not self._started or not self._battle_counted:
            # 不在对局探索时认「战斗或战后页面」的标志(战斗画面用 is_in_battle
            # 判,其余按各自标题 / 关闭文字):第一次进起点靠它判是不是真的在
            # 战斗 / 战后流程里,防在无关画面(如实机的事件对话页)上把干等当
            # 战斗;这一场还没记过账时,认出来就记一场
            if self._in_battle_or_post_page(screen):
                self._started = True
                self._count_fight()
            elif not self._started:
                self._start_waits += 1
                if self._start_waits > DivUniEnterFight.MAX_START_WAITS:
                    screen_name = self.check_and_update_current_screen(screen)
                    return self.round_fail(status=(
                        '起点画面不是战斗或战后页面'
                        f'(认出的是「{screen_name if screen_name else "未认出"}」)'))
                return self.round_wait(status='起点画面未认出战斗或战后标志,再等一轮', wait=1)
        # 奖励页面、战斗中、过场:刷新「进过战斗」计时,交给战后处理
        # (起点判定走完以后再进本节点,什么都不认出也只等不失败)
        self.last_not_in_world_time = now
        return self.round_success(status=DivUniEnterFight.STATUS_NOT_EXPLORE)

    def _in_battle_or_post_page(self, screen: MatLike) -> bool:
        """认不认得出「战斗画面或战后页面」:战斗画面两个全程图标都命中,
        或战后各页的标志区域命中任一个。输入 RGB 口径的整帧。"""
        if is_in_battle(self.ctx, screen):
            return True
        return any(self.round_by_find_area(screen, mark_screen, mark_area).is_success
                   for mark_screen, mark_area in DivUniEnterFight.BATTLE_PAGE_MARKS)

    def _count_fight(self) -> None:
        """这一场还没记过账就记一场(同一场的后续帧不重复记)。"""
        if not self._battle_counted:
            self.fights_started += 1
            self._battle_counted = True

    @node_from(from_name='进入战斗', status=STATUS_ON_EXPLORE)
    @operation_node(name='攻击', node_max_retry_times=5, screenshot_before_round=False)
    def attack(self) -> OperationRoundResult:
        screenshot_time = time.time()
        screen: MatLike = self.screenshot()
        if self.technique_first and self.round_by_find_area(
                screen, '快速恢复对话框', '快速恢复标题').is_success:
            # 秘技点不足弹出的补点窗口只点取消,不吃零食(补点以后再说)
            result = self.round_by_find_and_click_area(
                screen, '快速恢复对话框', '取消',
                pre_delay=0.3, success_wait=1, retry_wait=0.5)
            if result.is_success:
                return self.round_wait(status='秘技点不足,已取消补点窗口', wait=1)
            return result
        frame_result = self.ctx.yolo_detector.sim_uni_combat_detect(screen, screenshot_time)
        with_alert = False
        for detect_result in frame_result.results:
            if detect_result.detect_class.class_category in ('界面提示被锁定', '界面提示可攻击'):
                with_alert = True
                break
        now = time.time()
        if not with_alert:
            self.last_no_alert_time = now
            if now - self.last_alert_time > DivUniEnterFight.NO_ALERT_EXIT_SECONDS:
                log.info('%s 连续 %.1f 秒没有提示框,收场',
                         self.display_name, now - self.last_alert_time)
                return self.round_success(status=DivUniEnterFight.STATUS_NO_ENEMY)
            return self.round_wait(status='附近没有提示框,再确认一轮',
                                   wait=DivUniEnterFight.NO_ALERT_ROUND_WAIT)
        self.last_alert_time = now
        if now - self.last_not_in_world_time > DivUniEnterFight.NO_BATTLE_SECONDS:
            return self.round_fail(
                status=f'攻击没打中,连续 {int(DivUniEnterFight.NO_BATTLE_SECONDS)} 秒没进过战斗')
        if self.technique_first:
            points = self._read_technique_points(screen)
            if points > 0:
                # 3D 场景秘技是按键触发,没有屏上控件
                self.ctx.controller.use_technique()
                log.info('%s 秘技点 %d,先按秘技开战', self.display_name, points)
                return self.round_success(status=DivUniEnterFight.STATUS_ATTACKED,
                                          wait=DivUniEnterFight.ATTACK_SETTLE_WAIT)
        # 3D 场景攻击没有屏上控件,对画面中心的点击就是发起攻击(打空无副作用)
        self.ctx.controller.initiate_attack()
        return self.round_success(status=DivUniEnterFight.STATUS_ATTACKED,
                                  wait=DivUniEnterFight.ATTACK_SETTLE_WAIT)

    def _read_technique_points(self, screen: MatLike) -> int:
        """读秘技点;读不到或超出上限的按 0(退回攻击)。

        对局里单次读数出过错(把 4 读成 7),读数只拿来做「有没有点」的判断。
        """
        points = get_technique_point(self.ctx, screen)
        if points is None or points > DivUniEnterFight.MAX_TECHNIQUE_POINTS:
            return 0
        return points

    @node_from(from_name='进入战斗', status=STATUS_NOT_EXPLORE)
    @operation_node(name='战后处理', node_max_retry_times=5,
                    timeout_seconds=WAIT_NODE_TIMEOUT)
    def after_battle(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._wait_rounds += 1
        if self._wait_rounds > DivUniEnterFight.MAX_WAIT_ROUNDS:
            return self.round_fail(
                status=f'等战斗结束超时,连续等待 {self._wait_rounds - 1} 轮')
        # 起点那一轮没认出战斗或战后页面、这一轮认出了(过场走完):补记这一场
        if not self._battle_counted and self._in_battle_or_post_page(screen):
            self._count_fight()
        if self.round_by_find_area(screen, '大世界-战斗失败', '标题-战斗失败').is_success:
            # 战斗失败页的「点击空白区域继续」与说明弹窗关闭文字同位,
            # 先判它,防止把失败页当成弹窗去点空白
            return self.round_fail(status=DivUniEnterFight.STATUS_BATTLE_LOST)
        # 说明弹窗排在战斗画面前先看(不假设它在哪一步弹):战斗中弹一层
        # 弹窗、底下战斗界面的两个图标还在时,先点掉才不会一直判成战斗进行中
        if find_notice_screen(self, screen) is not None:
            self._unknown_waits = 0
            self.last_not_in_world_time = time.time()
            return close_notice_popup(self, screen, self._popup_state)
        # 战斗还在打(is_in_battle 两个全程图标都命中):只等,总等待由本
        # 节点的轮数封顶和时间兜底管
        if is_in_battle(self.ctx, screen):
            self._unknown_waits = 0
            self.last_not_in_world_time = time.time()
            return self.round_wait(status='战斗进行中,继续等',
                                   wait=DivUniEnterFight.WAIT_ROUND_WAIT)
        if self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            # 回到对局探索:这场战斗的页面处理完了,回起点节点重新判去向
            self._popup_state.reset()
            return self.round_success(status='已回到对局探索')
        if self.round_by_find_area(screen, '差分宇宙-选择祝福', '标题-选择祝福').is_success:
            # 认出战后选择页 = 有进展:连等计数归零
            self._unknown_waits = 0
            self.last_not_in_world_time = time.time()
            sub_op = DivUniChooseBless(self.ctx)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(status='已选完一页祝福,继续判战后去向')
            if op_result.status == DivUniChooseBless.STATUS_WRONG_START:
                # 派早了(画面还在切换):本节点每轮重新认画面,原节点重入即可,
                # 本节点自己的轮数封顶和时间兜底管得住
                return self.round_wait(
                    status='子 op 没认出选择页,画面可能在切换,再看一轮', wait=1)
            return self.round_fail(status=op_result.status)
        if self.round_by_find_area(screen, '差分宇宙-选择方程', '标题-选择方程').is_success:
            self._unknown_waits = 0
            self.last_not_in_world_time = time.time()
            sub_op = DivUniChooseEquation(self.ctx, equation_slot=self.equation_slot)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(status='已选完一页选择方程,继续判战后去向')
            return self.round_fail(status=op_result.status)
        if self.round_by_find_area(screen, '差分宇宙-选择奇物', '标题-选择奇物').is_success:
            self._unknown_waits = 0
            self.last_not_in_world_time = time.time()
            sub_op = DivUniChooseCurio(self.ctx)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(status='奇物已选,继续判战后去向')
            if op_result.status == DivUniChooseCurio.STATUS_WRONG_START:
                return self.round_wait(
                    status='子 op 没认出选择页,画面可能在切换,再看一轮', wait=1)
            return self.round_fail(status=op_result.status)
        # 不是战斗画面、不是弹窗、不在对局探索、不是战后选择页:停在不认识
        # 的页面,连等封顶(容画面过渡),到顶失败并写明停在哪页
        self._unknown_waits += 1
        if self._unknown_waits > DivUniEnterFight.UNKNOWN_PAGE_MAX_WAITS:
            screen_name = self.check_and_update_current_screen(screen)
            file_name = self.save_screenshot(prefix='战后处理失败')
            log.info('%s 停在不认识的页面(认出的是「%s」),存图 %s',
                     self.display_name, screen_name if screen_name else '未认出',
                     file_name)
            return self.round_fail(status=(
                f'战后停在不认识的页面'
                f'(认出的是「{screen_name if screen_name else "未认出"}」)'))
        self.last_not_in_world_time = time.time()
        return self.round_wait(status='停在不认识的页面,再看一轮',
                               wait=DivUniEnterFight.WAIT_ROUND_WAIT)
