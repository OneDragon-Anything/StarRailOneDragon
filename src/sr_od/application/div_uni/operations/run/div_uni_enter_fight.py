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
    MISSED_BOX_PX,
    find_attack_boxes,
    is_in_battle,
    is_in_explore,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation
from sr_od.operations.technique import (
    FastRecover,
    UseTechniqueResult,
    get_technique_point,
)


class DivUniEnterFight(SrOperation):
    """打完眼前的一场战斗:对识别模型认出的攻击框(「可攻击 / 被锁定」提示,
    find_attack_boxes 认)发起攻击(可选先按秘技);按过键以后楼层画面上没有
    攻击框也接着点攻击——原地、只点攻击不按秘技、不横移不转镜头——直到
    这一场打完才交回:回到对局探索(楼层画面)、一个攻击框都没有、连续
    NO_ALERT_EXIT_SECONDS 秒都这样才算完。中间战斗画面和认不出的画面只等,
    战后的说明弹窗、选择祝福、选择方程、选择奇物各页照旧处理;回到对局
    探索以后又出攻击框就接着打(标记换到另一只身上、盲打后框出来,都算
    这一场没完)。
    三个节点:「进入战斗」是判定节点,每一轮看一次画面决定去向,按过键、
    盲打过、处理完一个战后页面都交回它;「攻击」按框打(technique_first
    开着且秘技点大于 0 先按秘技)或盲打(直接点画面中心),认到秘技点不足
    的补点窗口按「只用奇巧零食」开关吃零食补点或点「取消」;「战后处理」
    按画面逐个处理战后页面,认不出的画面只等。
    打空怎么判:按过秘技或攻击 RESULT_DECIDE_SECONDS 秒以后,攻击框还在
    按键时的位置(中心相距 MISSED_BOX_PX 以内)就是没打中——秘技打空退回
    攻击(下一击不按秘技),攻击打空失败 STATUS_MISSED;框挪了位置不算
    没打中(敌人自己动了、标记换了目标,回攻击接着打);盲打没有框,不进
    这个判定。
    成功状态两个:STATUS_FINISHED「这一场打完了」(按过键,后来在楼层画面
    连续 2 秒没有攻击框,中间可能进过战斗、选过战后页面、盲打过);
    STATUS_NO_ENEMY「附近没有敌人了」(起点在对局探索、没按过键、连续
    2 秒没有攻击框)。失败状态:STATUS_MISSED「按了秘技和攻击都没打中
    (提示框还在原处)」;STATUS_BATTLE_LOST「这场战斗打输了」(战斗失败页);
    「等战斗结束超时,…」(战后处理轮数封顶,带最后认出的画面名);
    「起点画面不是战斗或战后页面(…)」;三个选页子 op 的失败状态原样上抛。
    等待上限:战斗画面和认不出的画面只等,由「战后处理」的轮数封顶
    (MAX_WAIT_ROUNDS)和节点超时(WAIT_NODE_TIMEOUT)兜底;连等封顶只在
    第一次进起点、不在对局探索、又认不出任何战斗或战后标志、且调用方
    没带 caller_saw_battle 时生效(连等 MAX_START_WAITS 轮、每轮 1 秒)。
    场数记在属性 fights_started:头一回看到战斗画面或战后页面记一场(一场
    出多页也只记一场);秘技把怪直接打死、没进战斗画面也没弹战后页面的
    那一场不记;运行失败时不可用。
    调用方三个:层操作单元 DivUniRunCombatRegion(认到攻击框就调,不传
    caller_saw_battle)、一局的「收回对局探索」DivUniRunGame(不传
    caller_saw_battle)、做完事件页的 DivUniDoEventPage(它已用 is_in_battle
    认出战斗画面才调,传 caller_saw_battle=True 跳过起点连等封顶)。
    副作用:不可逆——这场战斗打了就是打了,战后的祝福、奇物按规则选定、
    方程按位置选定,选定即生效;technique_first 开着时先按秘技,可能用掉
    秘技点,秘技点不足弹的补点窗口按「只用奇巧零食」开关吃零食补点
    (一次开战最多 MAX_SNACK_CNT 个)或只点「取消」。
    耗时约 1 分钟,经 MCP 跑要用不等待结果的方式发起(block=false),
    再用 get_run_status 取结果。

    :param technique_first: 先试秘技开战:认到攻击框且读到的秘技点大于 0
        (读不到、或读出比上限还大的数,都按 0)就按秘技,否则直接攻击。
        默认 False。
    :param equation_slot: 「选择方程」页每页选左起第几张,1~3,原样交给
        DivUniChooseEquation;其它值构造时抛 ValueError。默认 1。
    :param caller_saw_battle: 调用方已经看到战斗画面时传 True,本 op 跳过
        第一次进起点的连等封顶(不在对局探索时直接交战后处理只等)。
        默认 False。
    """

    #: 判定 → 战后处理:不在对局探索(战斗画面、战后页面、过场)
    STATUS_NOT_EXPLORE: ClassVar[str] = '不在对局探索(战斗或战后页面)'
    #: 攻击 → 判定:已按秘技或攻击
    STATUS_ATTACKED: ClassVar[str] = '已按秘技或攻击'
    #: 成功收场:起点在对局探索、没按过键、连续 2 秒没有攻击框
    STATUS_NO_ENEMY: ClassVar[str] = '附近没有敌人了'
    #: 成功收场:按过键,后来在楼层画面连续 2 秒没有攻击框
    STATUS_FINISHED: ClassVar[str] = '这一场打完了'
    #: 失败:按过 RESULT_DECIDE_SECONDS 秒提示框还在按键时的位置
    STATUS_MISSED: ClassVar[str] = '按了秘技和攻击都没打中(提示框还在原处)'
    STATUS_BATTLE_LOST: ClassVar[str] = '这场战斗打输了'

    # 以下是本 op 内部的节点间状态,不交给调用方
    #: 判定 → 攻击:在对局探索、认到攻击框(含标记换目标、盲打后框出来)
    STATUS_ENEMY_FOUND: ClassVar[str] = '认到攻击框,开打'
    #: 判定 → 攻击:秘技打空(框还在按键时的位置),下一击强制用攻击
    STATUS_RETRY_ATTACK: ClassVar[str] = '秘技没打中,改用攻击'
    #: 判定 → 攻击:在对局探索、按过键、没有框、离上次算有敌人不到 2 秒,盲打
    STATUS_BLIND_ATTACK: ClassVar[str] = '附近没有攻击框,盲打'
    #: 攻击 → 判定:进攻击节点时框没了(判定和攻击之间画面变了)
    STATUS_BOX_GONE: ClassVar[str] = '攻击发起时框没了,回判定'
    #: 战后处理 → 判定:战后页面处理完、回到对局探索(选完一页祝福 / 方程 /
    #: 奇物的成功状态也回判定重新认画面,由战后处理的兜底边接住)
    STATUS_BACK_TO_EXPLORE: ClassVar[str] = '已回到对局探索'

    #: 结束条件:在楼层画面(对局探索)连续这么久一个攻击框都没有,这一场
    #: 就算打完(秒);按过键以后「刚按过、等画面变化」的 2 秒不算在内
    NO_ALERT_EXIT_SECONDS: ClassVar[float] = 2
    #: 没有攻击框时判定节点每轮的等待(秒)
    NO_ALERT_ROUND_WAIT: ClassVar[float] = 0.5
    #: 两次盲打之间的等待(秒)
    BLIND_ATTACK_WAIT: ClassVar[float] = 0.5
    #: 按过秘技或攻击多久以后才看攻击框还在不在原处(秒):秘技演出约
    #: 1.4~1.6 秒,演出期间标记不画,这期间不下结论、不盲打
    RESULT_DECIDE_SECONDS: ClassVar[float] = 2.0
    #: 刚按过键、等画面变化时每轮的等待(秒)
    RESULT_ROUND_WAIT: ClassVar[float] = 0.5
    #: 攻击后等转场的时间(秒):进战斗要播一段过场
    ATTACK_SETTLE_WAIT: ClassVar[float] = 1.5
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
    #: 一次开战最多吃几个零食补秘技点(奇巧零食,每个回 2 点);开关
    #: use_quirky_snacks 关着时不吃。模拟宇宙的同名限制是配置项、默认 0
    #: (不吃),这里吃零食是固定行为,取 2 够把秘技点从 1 补满(上限 5)
    MAX_SNACK_CNT: ClassVar[int] = 2
    #: 第一次进起点、不在对局探索时的连等封顶(轮,每轮 1 秒):等画面
    #: 从过场里稳定出来;带了 caller_saw_battle 的调用不受它封顶
    MAX_START_WAITS: ClassVar[int] = 10
    #: 「战斗或战后页面」的标志清单(画面,区域):战后各选择页、说明弹窗、
    #: 战斗失败页;不在对局探索时逐个认,战斗画面另用
    #: div_uni_run_utils.is_in_battle 判(任一全程图标命中),认出任意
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
                 equation_slot: int = 1, caller_saw_battle: bool = False):
        """
        :param ctx: 上下文
        :param technique_first: 先试秘技开战
        :param equation_slot: 选择方程页每页选左起第几张,1~3
        :param caller_saw_battle: 调用方已经看到战斗画面(跳过第一次进起点的连等封顶)
        """
        if equation_slot not in (1, 2, 3):
            raise ValueError(f'equation_slot 只支持 1~3,收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 打完眼前的战斗')
        self.technique_first: bool = technique_first  # 先试秘技开战
        self.equation_slot: int = equation_slot  # 选择方程页每页选左起第几张(1 起)
        # 调用方已看到战斗画面时跳过起点连等封顶:做完事件页的操作单元用
        # is_in_battle 认出战斗画面才调本 op,本 op 再靠同一对图标在封顶
        # 轮数里命中一次的概率很低
        self.caller_saw_battle: bool = caller_saw_battle
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._wait_rounds: int = 0  # 战后处理节点的累计轮数
        #: 本次运行看到的战斗场数:头一回看到战斗画面或战后页面记一场;运行
        #: 失败时不可用
        self.fights_started: int = 0
        #: 这一场记过账了没:回到对局探索时归零,下一次看到战斗或战后页面再记
        self._battle_counted: bool = False
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniEnterFight.MAX_POPUP_CLICKS)
        # 运行期状态在 handle_init 里按当下重置
        self._last_alert_time: float = 0  # 最近一次「算有敌人」的时刻(秒)
        self._was_in_explore: bool = False  # 上一轮判定在不在对局探索
        self._started: bool = False  # 是否已确认在对局探索或战斗/战后流程里
        self._start_waits: int = 0  # 第一次进起点时等「战斗或战后页面」标志的连等轮数
        self._pressed_any: bool = False  # 本次运行按没按过秘技或攻击(含盲打)
        self._pressed_kind: str | None = None  # 上一次按键:「秘技」「攻击」「盲打」
        self._pressed_box: tuple[int, int] | None = None  # 按框打时框的中心(盲打不记)
        self._pressed_at: float = 0  # 上一次按键的时刻(秒)
        self._force_attack: bool = False  # 秘技打空后下一击强制用攻击
        self._blind_pending: bool = False  # 判定刚交出盲打,攻击节点这轮走盲打分支
        # 快速恢复弹窗吃零食的记账:同一个弹窗的几轮要共用同一个对象
        self._snack_result: UseTechniqueResult = UseTechniqueResult()

    def _now(self) -> float:
        """本 op 的运行时长(秒,不含暂停):「按过键多久」「连续多久没有框」
        都按它算,暂停多久计时就停多久。"""
        return self.operation_usage_time

    def handle_init(self) -> None:
        """每次 execute 前把运行期状态按当下重置。"""
        now = self._now()
        self._last_alert_time = now
        self._was_in_explore = False
        self._started = False
        self._start_waits = 0
        self._pressed_any = False
        self._pressed_kind = None
        self._pressed_box = None
        self._pressed_at = 0
        self._force_attack = False
        self._blind_pending = False
        self._snack_result = UseTechniqueResult()
        self.fights_started = 0
        self._battle_counted = False

    @node_from(from_name='攻击', status=STATUS_ATTACKED)
    @node_from(from_name='攻击', status=STATUS_BOX_GONE)
    @node_from(from_name='战后处理', status=STATUS_BACK_TO_EXPLORE)
    @node_from(from_name='战后处理')
    @operation_node(name='进入战斗', is_start_node=True)
    def check_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot
        now = self._now()
        in_explore = is_in_explore(self.ctx, screen)
        if in_explore:
            result = self._decide_in_explore(screen, now)
        else:
            result = self._decide_not_in_explore(screen)
        # 记「上一轮在不在对局探索」,给「刚回到对局探索」的计时重置用
        self._was_in_explore = in_explore
        return result

    def _decide_in_explore(self, screen: MatLike, now: float) -> OperationRoundResult:
        """在对局探索(楼层画面)的判定;结束条件只在这一支判。"""
        if not self._was_in_explore:
            # 刚回到对局探索:提示框可能晚一两秒才消失,计时从回来这一刻起算
            self._last_alert_time = now
        self._started = True
        self._battle_counted = False
        boxes = find_attack_boxes(self.ctx, screen, self.last_screenshot_time)
        if (self._pressed_kind in ('秘技', '攻击')
                and now - self._pressed_at < DivUniEnterFight.RESULT_DECIDE_SECONDS):
            # 秘技演出约 1.4~1.6 秒,演出期间标记不画:这 2 秒不下结论、不盲打
            self._last_alert_time = now
            return self.round_wait(status='刚按过,等画面变化',
                                   wait=DivUniEnterFight.RESULT_ROUND_WAIT)
        if boxes:
            pressed = self._pressed_box
            if (pressed is not None
                    and any((box.cx - pressed[0]) ** 2 + (box.cy - pressed[1]) ** 2
                            <= MISSED_BOX_PX ** 2 for box in boxes)):
                # 框还在按键时的位置:按了没打中。秘技打空退回攻击,攻击打空失败
                if self._pressed_kind == '秘技':
                    self._pressed_box = None
                    self._pressed_kind = None
                    self._force_attack = True
                    return self.round_success(
                        status=DivUniEnterFight.STATUS_RETRY_ATTACK)
                return self.round_fail(status=DivUniEnterFight.STATUS_MISSED)
            # 别的情形(没按过键、上一次是盲打、框换了位置或目标):这一场
            # 没结束,接着打
            self._pressed_box = None
            self._pressed_kind = None
            self._force_attack = False
            self._last_alert_time = now
            return self.round_success(status=DivUniEnterFight.STATUS_ENEMY_FOUND)
        if now - self._last_alert_time > DivUniEnterFight.NO_ALERT_EXIT_SECONDS:
            # 在楼层画面连续 2 秒没有框:这一场打完了(按过键)/附近没有敌人(没按过)
            log.info('%s 连续 %.1f 秒没有攻击框,收场',
                     self.display_name, now - self._last_alert_time)
            if self._pressed_any:
                return self.round_success(status=DivUniEnterFight.STATUS_FINISHED)
            return self.round_success(status=DivUniEnterFight.STATUS_NO_ENEMY)
        if not self._pressed_any:
            # 没按过键的不盲打:没见过真攻击框就打,可能打坏跟前带准星
            # 图标的可破坏物
            return self.round_wait(status='附近没有提示框,再确认一轮',
                                   wait=DivUniEnterFight.NO_ALERT_ROUND_WAIT)
        # 按过键、离上次算有敌人不到 2 秒:没有框也接着点攻击(盲打)
        self._blind_pending = True
        return self.round_success(status=DivUniEnterFight.STATUS_BLIND_ATTACK)

    def _decide_not_in_explore(self, screen: MatLike) -> OperationRoundResult:
        """不在对局探索(战斗、战后页面、过场)的判定。"""
        if self._in_battle_or_post_page(screen):
            self._started = True
            self._count_fight()
            return self.round_success(status=DivUniEnterFight.STATUS_NOT_EXPLORE)
        if not self._started and not self.caller_saw_battle:
            # 第一次进起点、又认不出战斗或战后标志:防在无关画面(如实机的
            # 事件对话页)上把干等当战斗,连等封顶后失败
            self._start_waits += 1
            if self._start_waits > DivUniEnterFight.MAX_START_WAITS:
                screen_name = self.check_and_update_current_screen(screen)
                return self.round_fail(status=(
                    '起点画面不是战斗或战后页面'
                    f'(认出的是「{screen_name if screen_name else "未认出"}」)'))
            return self.round_wait(status='起点画面未认出战斗或战后标志,再等一轮',
                                   wait=1)
        # 带了 caller_saw_battle 的调用(调用方已认出战斗画面)不封顶;第二次
        # 以后进起点(攻击后、战后处理回来)也不封顶:战斗结束只看「回到对局
        # 探索且连续 2 秒没有框」,中间认不出的画面交战后处理只等
        return self.round_success(status=DivUniEnterFight.STATUS_NOT_EXPLORE)

    def _in_battle_or_post_page(self, screen: MatLike) -> bool:
        """认不认得出「战斗画面或战后页面」:战斗画面任一全程图标命中
        (都认不出不等于不在战斗,终结技全屏动画时整个界面都不在),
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

    @node_from(from_name='进入战斗', status=STATUS_ENEMY_FOUND)
    @node_from(from_name='进入战斗', status=STATUS_RETRY_ATTACK)
    @node_from(from_name='进入战斗', status=STATUS_BLIND_ATTACK)
    @operation_node(name='攻击', node_max_retry_times=5, screenshot_before_round=False)
    def attack(self) -> OperationRoundResult:
        screenshot_time = time.time()
        screen: MatLike = self.screenshot()
        dialog_open = self.technique_first and self.round_by_find_area(
                screen, '快速恢复对话框', '快速恢复标题').is_success
        if dialog_open:
            # 秘技点不足弹出的补点窗口:开关开着吃奇巧零食补点,关着只点取消
            result = FastRecover.handle_consumable_dialog(
                self, self.ctx, screen, self._snack_result,
                max_consumable_cnt=(DivUniEnterFight.MAX_SNACK_CNT
                                    if self.ctx.game_config.use_quirky_snacks else 0),
                quirky_snacks=True)
            if result.is_success:
                # 弹窗已关(吃了零食或没得吃):留在本节点,下一轮认不到弹窗
                # 就走原攻击流程
                if self._snack_result.use_consumable_times > 0:
                    return self.round_wait(status='秘技点不足,已吃零食补点', wait=1)
                return self.round_wait(status='秘技点不足,没吃零食,已关闭补点窗口', wait=1)
            return result
        # 弹窗不在时复位,下一扇窗口重新选零食;已吃个数接着算
        self._snack_result.consumable_chosen = False
        self._snack_result.no_target_consumable_times = 0
        if self._blind_pending:
            # 盲打:没有框也接着打,不用这张截图认框,直接点画面中心;
            # 不按秘技、不横移、不转镜头
            self._blind_pending = False
            self._pressed_box = None
            self._pressed_at = self._now()
            self._pressed_kind = '盲打'
            # 3D 场景攻击没有屏上控件,对画面中心的点击就是发起攻击
            self.ctx.controller.initiate_attack()
            log.info('%s 楼层画面没有攻击框,盲打', self.display_name)
            return self.round_success(status=DivUniEnterFight.STATUS_ATTACKED,
                                      wait=DivUniEnterFight.BLIND_ATTACK_WAIT)
        boxes = find_attack_boxes(self.ctx, screen, screenshot_time)
        if not boxes:
            # 判定和攻击之间画面变了(框没了):回判定重新决定去向
            return self.round_success(status=DivUniEnterFight.STATUS_BOX_GONE)
        box = boxes[0]
        self._pressed_box = (box.cx, box.cy)
        self._pressed_at = self._now()
        self._pressed_any = True
        if self.technique_first and not self._force_attack:
            points = self._read_technique_points(screen)
            if points > 0:
                # 3D 场景秘技是按键触发,没有屏上控件
                self.ctx.controller.use_technique()
                self._pressed_kind = '秘技'
                log.info('%s 攻击框中心(%d,%d),秘技点 %d,先按秘技开战',
                         self.display_name, box.cx, box.cy, points)
                return self.round_success(status=DivUniEnterFight.STATUS_ATTACKED,
                                          wait=DivUniEnterFight.ATTACK_SETTLE_WAIT)
        self._force_attack = False
        # 3D 场景攻击没有屏上控件,对画面中心的点击就是发起攻击(打空无副作用)
        self.ctx.controller.initiate_attack()
        self._pressed_kind = '攻击'
        log.info('%s 攻击框中心(%d,%d),发起攻击', self.display_name, box.cx, box.cy)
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
            screen_name = self.check_and_update_current_screen(screen)
            file_name = self.save_screenshot(prefix='战后处理失败')
            log.info('%s 等战斗结束超时(连续等待 %d 轮,最后认出的是「%s」),存图 %s',
                     self.display_name, self._wait_rounds - 1,
                     screen_name if screen_name else '未认出', file_name)
            return self.round_fail(status=(
                f'等战斗结束超时,连续等待 {self._wait_rounds - 1} 轮'
                f'(最后认出的是「{screen_name if screen_name else "未认出"}」)'))
        # 起点那一轮没认出战斗或战后页面、这一轮认出了(过场走完):补记这一场
        if not self._battle_counted and self._in_battle_or_post_page(screen):
            self._count_fight()
        if self.round_by_find_area(screen, '大世界-战斗失败', '标题-战斗失败').is_success:
            # 战斗失败页的「点击空白区域继续」与说明弹窗关闭文字同位,
            # 先判它,防止把失败页当成弹窗去点空白
            return self.round_fail(status=DivUniEnterFight.STATUS_BATTLE_LOST)
        # 说明弹窗排在战斗画面前先看(不假设它在哪一步弹):战斗中弹一层
        # 弹窗、底下战斗界面的图标还在时,先点掉才不会一直判成战斗进行中
        if find_notice_screen(self, screen) is not None:
            return close_notice_popup(self, screen, self._popup_state)
        # 三个选页各有标题标志,排在 is_in_battle 前面先认不亏
        if self.round_by_find_area(screen, '差分宇宙-选择祝福', '标题-选择祝福').is_success:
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
            sub_op = DivUniChooseEquation(self.ctx, equation_slot=self.equation_slot)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(status='已选完一页选择方程,继续判战后去向')
            return self.round_fail(status=op_result.status)
        if self.round_by_find_area(screen, '差分宇宙-选择奇物', '标题-选择奇物').is_success:
            sub_op = DivUniChooseCurio(self.ctx)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(status='奇物已选,继续判战后去向')
            if op_result.status == DivUniChooseCurio.STATUS_WRONG_START:
                return self.round_wait(
                    status='子 op 没认出选择页,画面可能在切换,再看一轮', wait=1)
            return self.round_fail(status=op_result.status)
        if is_in_explore(self.ctx, screen):
            # 回到对局探索:这场战斗的页面处理完了,回判定节点重新判去向
            # (回来以后还要连续 2 秒没有框才算完,有框就接着打)
            self._popup_state.reset()
            return self.round_success(status=DivUniEnterFight.STATUS_BACK_TO_EXPLORE)
        # 战斗还在打:只等,总等待由本节点的轮数封顶和时间兜底管
        if is_in_battle(self.ctx, screen):
            return self.round_wait(status='战斗进行中,继续等',
                                   wait=DivUniEnterFight.WAIT_ROUND_WAIT)
        # 其余是过场(终结技全屏动画、位面首领战后的像素过场):认不出的
        # 画面只等,轮数封顶和时间兜底管
        screen_name = self.check_and_update_current_screen(screen)
        return self.round_wait(
            status=f'画面还在过渡(认出的是「{screen_name if screen_name else "未认出"}」),继续等',
            wait=DivUniEnterFight.WAIT_ROUND_WAIT)
