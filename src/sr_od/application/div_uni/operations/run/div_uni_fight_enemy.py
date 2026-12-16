from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.entry.div_uni_choose_equation import (
    DivUniChooseEquation,
)
from sr_od.application.div_uni.operations.run.div_uni_claim_bless import (
    DivUniClaimBless,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    AREA_CLOSE_TEXT,
    GENERAL_NOTICE_SCREEN,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    scan_turn_angle,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


def _div_uni_screen_names(ctx: SrContext) -> list[str]:
    """已建档的、以「差分宇宙」开头的画面名(运行时 screen_info 全集过滤,
    新建档的画面自动进名单)。"""
    return [info.screen_name for info in ctx.screen_loader.screen_info_list
            if info.screen_name.startswith(DivUniFightEnemy.DIV_UNI_SCREEN_PREFIX)]


class DivUniFightEnemy(SrOperation):
    """从对局探索出发,走到敌人跟前攻击开打,等自动战斗打完,把战后的页面
    各页选完,停在对局探索画面。
    起点:差分宇宙-探索(人在一个战斗类区域里;已在选择祝福页的应直接调
    DivUniClaimBless);终点:差分宇宙-探索。
    两种都算成功,用状态文字区分:一场打完、附近没有敌人了 / 一场打完、
    附近还有敌人(后者已自动再打,到封顶才失败)。
    打完以后会弹什么,按战斗类型分三种:
    - 普通战:「选择祝福」连弹几页 → 回对局探索;
    - 精英战:「选择祝福」各页 → 「选择奇物」一页 → 回对局探索;
    - 位面首领战:「选择方程」连弹两页 → 「选择祝福」→ 一层说明弹窗 →
      「选择奇物」→ 回对局探索——这条只见过一次(2026-12-16 实机)。
    选择方程、祝福、奇物各页都由子 op 按 slot 参数选完。认出已建档的意外
    画面(差分宇宙开头、又不是差分宇宙-战斗)连续 3 轮就失败,状态写明停在
    哪一页(战斗过场里一闪而过的画面,一轮认出不算)。
    仍不处理的情况:战斗失败的画面、自动战斗被手动关掉、未建档的窗口
    (认不出画面名,落进「等战斗结束超时」失败)。
    副作用:不可逆——这场战斗打了就是打了,战后的祝福选定就吃了;
    不消耗资源。耗时 1 分钟上下(两次实测单场 64 秒和不到 32 秒,加领祝福
    约 20 秒),经 MCP 跑要用不等待结果的方式发起(block=false),再用
    get_run_status 取结果。
    打中进战斗的判定主要靠连续 2 轮认不出对局探索的「楼层类型」:实机 39 帧
    战斗画面里「敌方/我方行动中」字样只在 4 帧出现、「敌方行动中」一次没出现。
    代码里另有四个正面信号(两个行动中字样、祝福页标题、选择方程页标题),
    偶尔能提前认出时提前判进战斗,不是可靠依据。

    :param bless_slot: 战后每一页「选择祝福」选左起第几张卡,1~3,原样交给
        DivUniClaimBless;其它值构造时抛 ValueError。初版不挑祝福,固定按
        位置选,选哪张是以后的策略。
    :param curio_slot: 祝福领完弹出「选择奇物」页时选左起第几张,1~3,原样
        交给 DivUniClaimBless 再交给 DivUniChooseCurio;其它值构造时抛
        ValueError。没弹这一页时用不到。
    :param equation_slot: 战后弹出「选择方程」页时每页选左起第几张,1~3,
        原样交给 DivUniChooseEquation;其它值构造时抛 ValueError。位面首领
        战连弹两页,两页都按它选;普通战、精英战没弹这页时用不到。
    """

    STATUS_IN_BATTLE: ClassVar[str] = '已进入战斗'
    STATUS_BLESS_DONE: ClassVar[str] = '祝福领完'
    STATUS_BACK_EXPLORE: ClassVar[str] = '战斗结束回到对局探索'
    STATUS_MORE_ENEMY: ClassVar[str] = '附近还有敌人,再打一场'
    #: 成功收场状态:一场打完、附近没有敌人了
    STATUS_NO_ENEMY: ClassVar[str] = '一场战斗打完,附近没有敌人了'

    #: 「离开探索」连续这么多轮认不出楼层类型才算进了战斗:
    #: 这张画面的标志线上时好时坏,单帧漏认不能当成进了战斗(设计书 14)
    LEFT_EXPLORE_ROUNDS: ClassVar[int] = 2
    #: 靠近并开打的总轮数封顶(每轮约 2 秒,合计约 2 分钟;出生点到敌人跟前
    #: 实测 1.5 秒路程、10 轮以内就打中)
    MAX_ATTACK_ROUNDS: ClassVar[int] = 60
    #: 连续走这么多步没打中就按扫描序列转一下镜头再走
    MAX_WALK_NO_HIT_STEPS: ClassVar[int] = 8
    #: 扫描累计封顶(步):转满一圈还没打中判失败
    MAX_SCAN_STEPS: ClassVar[int] = 12
    #: 等打完的连等封顶(轮):单场两次实测 64 秒和不到 32 秒,差别很大,
    #: 按「可能更久」留余量(每轮约 2.5 秒,合计约 5 分钟)
    MAX_WAIT_ROUNDS: ClassVar[int] = 120
    #: 等打完节点超时兜底(秒):框架的等待轮不计重试预算,节点超时兜底
    WAIT_NODE_TIMEOUT: ClassVar[float] = 360
    #: 再打的场数封顶:旅行指南写战斗区域出现 3~4 名敌人,可能分几场打
    MAX_FIGHTS: ClassVar[int] = 3
    #: 战后意外画面连续认出这么多轮(同一画面)才判失败:战斗过场里可能有
    #: 一闪而过的画面,一轮认出不能算
    UNEXPECTED_SCREEN_ROUNDS: ClassVar[int] = 3
    #: 意外画面候选的画面名前缀:只认差分宇宙的已建档画面
    DIV_UNI_SCREEN_PREFIX: ClassVar[str] = '差分宇宙'

    #: 每轮动作的数值(设计书 14:往前走一步 0.4 秒;攻击后等 1.5 秒再看,
    #: 进战斗要播一段过场;扫描转完等 0.5 秒)
    WALK_STEP_SECONDS: ClassVar[float] = 0.4
    ATTACK_SETTLE_WAIT: ClassVar[float] = 1.5
    SCAN_SETTLE_WAIT: ClassVar[float] = 0.5
    #: 等打完每轮的等待(秒)
    WAIT_ROUND_WAIT: ClassVar[float] = 2

    def __init__(self, ctx: SrContext, bless_slot: int = 1, curio_slot: int = 1,
                 equation_slot: int = 1):
        """
        :param ctx: 上下文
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
        SrOperation.__init__(self, ctx, op_name='差分宇宙 找敌人打一场战斗')
        self.bless_slot: int = bless_slot  # 战后祝福选左起第几张卡(1 起)
        self.curio_slot: int = curio_slot  # 选择奇物页选左起第几张(1 起)
        self.equation_slot: int = equation_slot  # 选择方程页每页选左起第几张(1 起)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点
        # 函数);「收尾判定」决定再打一场时清零,见 _reset_fight_counters
        self._left_rounds: int = 0  # 连续认不出对局探索楼层类型的轮数
        self._attack_rounds: int = 0  # 靠近并开打的总轮数
        self._walk_no_hit_steps: int = 0  # 连续「走一步+攻击」没打中的步数
        self._scan_steps: int = 0  # 扫描转镜的累计步数
        self._wait_rounds: int = 0  # 等打完节点的连续轮数
        self._fights_done: int = 0  # 已打完的场数
        self._unexpected_screen: str | None = None  # 等打完里连续认出的意外画面名
        self._unexpected_rounds: int = 0  # 同一意外画面的连续认出轮数

    def _reset_fight_counters(self) -> None:
        """再打一场前清零「靠近并开打」「等打完」两个节点的轮数(设计书 14)。"""
        self._left_rounds = 0
        self._attack_rounds = 0
        self._walk_no_hit_steps = 0
        self._scan_steps = 0
        self._wait_rounds = 0
        self._unexpected_screen = None
        self._unexpected_rounds = 0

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
    @node_from(from_name='收尾判定', status=STATUS_MORE_ENEMY)
    @operation_node(name='靠近并开打')
    def approach_and_fight(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._attack_rounds += 1
        if self._attack_rounds > DivUniFightEnemy.MAX_ATTACK_ROUNDS:
            return self.round_fail(
                status=f'靠近敌人超时,共 {DivUniFightEnemy.MAX_ATTACK_ROUNDS} 轮没打中')
        # 攻击后等 1.5 秒截图,可能已过转场落在战斗/祝福页上,只靠「楼层类型
        # 认不出=进战斗」会在战斗画面里接着走、转镜头、攻击;四个正面信号
        # 任一在就直接判进战斗,一轮里各查一次不重复查
        if self.round_by_find_area(screen, '差分宇宙-战斗', '标识-敌方行动中').is_success:
            return self.round_success(status=DivUniFightEnemy.STATUS_IN_BATTLE)
        if self.round_by_find_area(screen, '差分宇宙-战斗', '标识-我方行动中').is_success:
            return self.round_success(status=DivUniFightEnemy.STATUS_IN_BATTLE)
        if self.round_by_find_area(
                screen, '差分宇宙-选择祝福', '标题-选择祝福').is_success:
            # 战斗已打完、祝福页出来了:判进战斗,交给等打完节点去领
            return self.round_success(status=DivUniFightEnemy.STATUS_IN_BATTLE)
        if self.round_by_find_area(
                screen, '差分宇宙-选择方程', '标题-选择方程').is_success:
            # 位面首领战打完先弹选择方程页:判进战斗,交给等打完节点去选
            return self.round_success(status=DivUniFightEnemy.STATUS_IN_BATTLE)
        if not self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            # 攻击打中了游戏会离开对局探索画面(先进战斗过场);连续多轮认不出
            # 才算离开,单帧漏认继续等
            self._left_rounds += 1
            if self._left_rounds >= DivUniFightEnemy.LEFT_EXPLORE_ROUNDS:
                return self.round_success(status=DivUniFightEnemy.STATUS_IN_BATTLE)
            return self.round_wait(status='画面离开对局探索,再确认一轮', wait=0.5)
        self._left_rounds = 0

        has_enemy = self.round_by_find_area(screen, EXPLORE_SCREEN, '怪物上方等级')
        if has_enemy.is_success:
            # 附近有敌人:进站出生点镜头多半正对本站目标,径直往前走一步、
            # 打一下;打中了画面会离开对局探索,打不中画面不变接着走再打
            # (攻击打空没有副作用)
            self._scan_steps = 0  # 有进展:扫描序列由近及远重来
            self._walk_no_hit_steps += 1
            if self._walk_no_hit_steps > DivUniFightEnemy.MAX_WALK_NO_HIT_STEPS:
                # 连续多步没打中:多半没对着敌人,按扫描序列转一下镜头再走
                self._walk_no_hit_steps = 0
                return self._scan_once('连续走步没打中,按扫描序列转镜头')
            # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
            self.ctx.controller.move('w', DivUniFightEnemy.WALK_STEP_SECONDS)
            # 3D 场景攻击没有屏上控件,对画面中心的点击就是发起攻击(打空无副作用)
            self.ctx.controller.initiate_attack()
            return self.round_wait(
                status=f'往前走一步并攻击,第 {self._attack_rounds} 轮',
                wait=DivUniFightEnemy.ATTACK_SETTLE_WAIT)
        return self._scan_once('附近没有敌人,按扫描序列转镜头找')

    def _scan_once(self, reason: str) -> OperationRoundResult:
        """按扫描序列转一步镜头(左右交替、由近及远),转满一圈判失败。"""
        self._scan_steps += 1
        if self._scan_steps > DivUniFightEnemy.MAX_SCAN_STEPS:
            return self.round_fail(status='转了一圈没发现敌人')
        angle = scan_turn_angle(self._scan_steps)
        # 3D 场景找目标没有屏上控件,只能鼠标相对移动转镜头(同模拟宇宙)
        self.ctx.controller.turn_by_angle(angle)
        log.info('%s 扫描第 %d 步 转 %.0f 度:%s',
                 self.display_name, self._scan_steps, angle, reason)
        return self.round_wait(
            status=f'{reason},第 {self._scan_steps} 步转 {angle:.0f} 度',
            wait=DivUniFightEnemy.SCAN_SETTLE_WAIT)

    @node_from(from_name='靠近并开打', status=STATUS_IN_BATTLE)
    @operation_node(name='等打完', node_max_retry_times=5, timeout_seconds=WAIT_NODE_TIMEOUT)
    def wait_battle_end(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._wait_rounds += 1
        if self._wait_rounds > DivUniFightEnemy.MAX_WAIT_ROUNDS:
            return self.round_fail(
                status=f'等战斗结束超时,连续等待 {self._wait_rounds - 1} 轮')
        # 说明弹窗(战后「获得物品」这类)最先看:每轮先看一眼,有就点掉,
        # 不假设它在哪一步弹;点掉回到本循环重新判去向,不带 until
        if self.round_by_find_area(
                screen, GENERAL_NOTICE_SCREEN, AREA_CLOSE_TEXT).is_success:
            result = self.round_by_find_and_click_area(
                screen, GENERAL_NOTICE_SCREEN, AREA_CLOSE_TEXT,
                pre_delay=0.3, success_wait=1, retry_wait=0.5)
            if result.is_success:
                return self.round_wait(status='已点空白关闭一层说明弹窗', wait=1)
            return result
        if self.round_by_find_area(
                screen, '差分宇宙-选择祝福', '标题-选择祝福').is_success:
            sub_op = DivUniClaimBless(
                self.ctx, slot=self.bless_slot, curio_slot=self.curio_slot)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(status=DivUniFightEnemy.STATUS_BLESS_DONE)
            return self.round_fail(status=op_result.status)
        if self.round_by_find_area(
                screen, '差分宇宙-选择方程', '标题-选择方程').is_success:
            # 位面首领战后先弹「选择方程」页(实测连弹两页):交给子 op 每页
            # 选一张,选完回本节点重新判去向(下一页方程/祝福页/对局探索)
            sub_op = DivUniChooseEquation(self.ctx, equation_slot=self.equation_slot)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_wait(status='已选完一页选择方程,继续判战后去向',
                                       wait=DivUniFightEnemy.WAIT_ROUND_WAIT)
            return self.round_fail(status=op_result.status)
        if self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            return self.round_success(status=DivUniFightEnemy.STATUS_BACK_EXPLORE)
        # 上面的分支都没命中,先认一次画面再决定等不等:认出差分宇宙开头、
        # 又不是战斗画面的已建档画面时,连续 UNEXPECTED_SCREEN_ROUNDS 轮
        # (同一画面)就失败,写明停在哪一页;没到轮数或画面名变了照旧继续等
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=_div_uni_screen_names(self.ctx))
        if screen_name is not None and screen_name != '差分宇宙-战斗':
            if screen_name == self._unexpected_screen:
                self._unexpected_rounds += 1
            else:
                self._unexpected_screen = screen_name
                self._unexpected_rounds = 1
            if self._unexpected_rounds >= DivUniFightEnemy.UNEXPECTED_SCREEN_ROUNDS:
                return self.round_fail(status=f'战后停在了「{screen_name}」页')
        else:
            self._unexpected_screen = None
            self._unexpected_rounds = 0
        # 战斗过场、战斗中:不操作只看;连续等待到封顶失败
        return self.round_wait(status='战斗进行中,继续等', wait=DivUniFightEnemy.WAIT_ROUND_WAIT)

    @node_from(from_name='等打完', status=STATUS_BLESS_DONE)
    @node_from(from_name='等打完', status=STATUS_BACK_EXPLORE)
    @operation_node(name='收尾判定', node_max_retry_times=3)
    def check_after_fight(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if not self.round_by_find_area(screen, EXPLORE_SCREEN, '楼层类型').is_success:
            # 祝福领完到回到探索之间有加载:走节点重试预算,预算用完即失败
            return self.round_retry(status='未回到对局探索画面,再看一轮', wait=1)
        if not self.round_by_find_area(screen, EXPLORE_SCREEN, '怪物上方等级').is_success:
            self._fights_done += 1
            return self.round_success(status=DivUniFightEnemy.STATUS_NO_ENEMY)
        self._fights_done += 1
        if self._fights_done >= DivUniFightEnemy.MAX_FIGHTS:
            return self.round_fail(
                status=f'打了 {self._fights_done} 场附近还有敌人')
        # 再打一场:清零两个循环节点的轮数(设计书 14),回到靠近并开打
        self._reset_fight_counters()
        return self.round_success(status=DivUniFightEnemy.STATUS_MORE_ENEMY)
