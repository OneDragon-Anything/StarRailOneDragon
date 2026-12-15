import math
from collections.abc import Callable
from typing import ClassVar

from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.challenge_mission.battle_wait_windows import (
    WAIT_RESULT_CLEANUP_TIMEOUT_SECONDS,
    WAIT_RESULT_TIMEOUT_SECONDS,
)
from sr_od.challenge_mission.choose_challenge_times import ChooseChallengeTimes
from sr_od.challenge_mission.choose_support_in_team import ChooseSupportInTeam
from sr_od.challenge_mission.click_challenge import ClickChallenge
from sr_od.challenge_mission.click_start_challenge import ClickStartChallenge
from sr_od.challenge_mission.resume_from_battle_fail import ResumeFromBattleFail
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import GuideMission
from sr_od.interastral_peace_guide.guide_transport import GuideTransport
from sr_od.operations.back_to_normal_world_plus import BackToNormalWorldPlus
from sr_od.operations.challenge.quick_sweep_by_ticket import QuickSweepByTicket
from sr_od.operations.challenge.restore_trailblaze_power import RestoreTrailblazePower
from sr_od.operations.challenge.set_quick_restore_switch import SetQuickRestoreSwitch
from sr_od.operations.sr_operation import SrOperation
from sr_od.operations.team.choose_team import ChooseTeam
from sr_od.operations.wait.wait_in_world import WaitInWorld
from sr_od.screen_state import battle_screen_state
from sr_od.sr_map.operations.transport_to_recover import TransportToRecover

# 本迭代新加节点的状态字,返回和边共用一份写法
_STATUS_SWITCH_ADJUSTED: str = '已调好'
_STATUS_SWITCH_SKIPPED: str = '不用调'
_STATUS_SWEEP_GO: str = '走券'
_STATUS_SWEEP_SKIP: str = '不走券'
_STATUS_SWEEP_DONE: str = '刷完了'
_STATUS_SWEEP_MORE: str = '还有次数'
_STATUS_NEED_RESTORE: str = '要补充'
_STATUS_CANCEL_NO_POWER: str = '开拓力弹框-取消'
_STATUS_RESTORED_NOT_FIGHTING: str = '已补充-不在战斗'

# 「点击挑战 → 补充开拓力 → 已补充-在面板 → 点击挑战」环的上限:
# 先后备、再燃料、再留一次余量,还弹窗就是游戏反复拦,放弃这次派发
_RESTORE_PANEL_ROUND_LIMIT: int = 3


class UseTrailblazePower(SrOperation):

    STATUS_WITH_DEAD: ClassVar[str] = '有阵亡角色'
    STATUS_CHALLENGE_EXIT_AGAIN: ClassVar[str] = '退出关卡后再来一次'
    SWEEP_ERROR_UNKNOWN: ClassVar[str] = '快速刷取出错：未知'
    """券刷出错原因的缺省值:快速刷取节点自己抛异常、来不及写明原因时就是它"""

    def __init__(self, ctx: SrContext, mission: GuideMission,
                 team_num: int, plan_times: int, support: str | None = None,
                 on_battle_success: Callable[[int, int], None] | None = None,
                 skip_transport: bool = False,
                 use_fast_ticket: bool = False, allow_reserve: bool = False,
                 allow_fuel: bool = False, quick_restore: bool = True):
        """
        使用开拓力刷本
        :param ctx: 上下文
        :param mission: 挑战关卡
        :param team_num: 使用配队编号
        :param support: 使用支援 传入角色ID
        :param plan_times: 计划挑战次数
        :param on_battle_success: 战斗成功的回调 用于记录、扣体力等
        :param skip_transport: 跳过指南传送——起点已在挑战副本画面时用
            (如材料弹窗跳转直达副本的路径),其余节点不变
        :param use_fast_ticket: 进面板后是否先用快速刷取券刷(培养目标不走券刷);
            缺省不刷,不改这个参数的调用方保持原做法
        :param allow_reserve: 允许用后备开拓力,券刷的次数算式和补充弹窗选卡都跟着它
        :param allow_fuel: 允许用燃料,补充弹窗选卡用
        :param quick_restore: 进副本面板把游戏的「快捷补充开拓力」开关调成开还是关;
            缺省开——不改这个参数的调用方保持靠游戏自动扣后备、再扣燃料的现状
        """
        self.skip_transport: bool = skip_transport
        self.use_fast_ticket: bool = use_fast_ticket
        self.allow_reserve: bool = allow_reserve
        self.allow_fuel: bool = allow_fuel
        self.quick_restore: bool = quick_restore

        SrOperation.__init__(
            self, ctx, op_name=f'{gt(mission.unique_id)} {gt("次数")} {plan_times}'
        )

        self.mission: GuideMission = mission
        self.team_num: int = team_num
        self.support: str | None = support
        self.plan_times: int = plan_times  # 计划挑战次数
        self.on_battle_success: Callable[[int, int], None] | None = on_battle_success
        self.current_challenge_times: int = 1  # 当前挑战的次数
        self.finish_times: int = 0  # 已经完成的次数
        self.battle_fail_times: int = 0  # 战斗失败次数
        # 培养目标识别单次体力和关卡连续运行上限
        self.mission_power_ocr: int = 0
        self.mission_challenge_times: int = 6
        # 券刷失败的原因,给外壳(UseTrailblazePowerByName)读;
        # 缺省值防快速刷取节点自己抛异常时带着空状态失败
        self.sweep_error: str | None = self.SWEEP_ERROR_UNKNOWN
        self.tickets_used: int = 0  # 券刷用掉的券,记账回调里累加
        self._restore_panel_rounds: int = 0  # 补充后回到面板的次数,到上限放弃,每次派发清零

    def handle_init(self) -> None:
        """每次派发清零「补充后回面板」环的计数。"""
        self._restore_panel_rounds = 0

    @node_from(from_name='阵亡传送恢复')
    @operation_node(name='传送', is_start_node=True)
    def transport(self) -> OperationRoundResult:
        """
        传送
        :return:
        """
        if self.skip_transport:
            # 跳转路径(如材料弹窗直达副本)已把画面送到挑战副本,免传送
            return self.round_success('跳过传送')
        op = GuideTransport(self.ctx, self.mission)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='传送')
    @operation_node(name='调快捷补充开关')
    def _adjust_quick_restore_switch(self) -> OperationRoundResult:
        """进副本面板先把游戏的「快捷补充开拓力」开关按配置调好,调不成本轮不打。"""
        if self.mission.cate.cn == '培养目标' and self.quick_restore:
            # 培养目标面板上有没有这个开关没核实过:要调成开时跳过(游戏自动扣的都是
            # 允许的资源);要调成关时照样调,不关会花没允许的后备和燃料
            return self.round_success(status=_STATUS_SWITCH_SKIPPED)
        op = SetQuickRestoreSwitch(self.ctx, turn_on=self.quick_restore)
        op_result = op.execute()
        if op_result.success:
            return self.round_success(status=_STATUS_SWITCH_ADJUSTED)
        return self.round_fail(f'游戏开关调不成：{op_result.status}')

    @node_from(from_name='调快捷补充开关', status=_STATUS_SWITCH_ADJUSTED)
    @node_from(from_name='调快捷补充开关', status=_STATUS_SWITCH_SKIPPED)
    @operation_node(name='判断走不走券')
    def _decide_use_fast_ticket(self) -> OperationRoundResult:
        """面板上有没有快速刷取按钮交给券刷单元的入口判定,这里只按配置和计划分流。"""
        if self.use_fast_ticket and self.finish_times < self.plan_times \
                and self.mission.cate.cn != '培养目标':
            return self.round_success(status=_STATUS_SWEEP_GO)
        return self.round_success(status=_STATUS_SWEEP_SKIP)

    @node_from(from_name='判断走不走券', status=_STATUS_SWEEP_GO)
    @operation_node(name='快速刷取')
    def _quick_sweep(self) -> OperationRoundResult:
        op = QuickSweepByTicket(self.ctx, unit_power=self.mission.power,
                                max_times=self.plan_times - self.finish_times,
                                allow_reserve=self.allow_reserve,
                                on_sweep_success=self._on_sweep_success)
        op_result = op.execute()
        if op_result.success:
            # 点确认以前出毛病的七种状态也在成功里:没花资源,照常改走打战斗的路
            return self.round_success()
        self.sweep_error = f'快速刷取出错：{op_result.status}'
        return self.round_fail(self.sweep_error)

    def _on_sweep_success(self, times: int, power_used: int, tickets_used: int) -> None:
        """券刷记账:和打完一场用同一个回调,应用层不用区分是券刷还是战斗。"""
        self.finish_times += times
        self.tickets_used += tickets_used
        log.info('快速刷取 %d 次，用开拓力 %d、券 %d', times, power_used, tickets_used)
        if self.on_battle_success is not None:
            self.on_battle_success(times, power_used)

    @node_from(from_name='快速刷取')
    @operation_node(name='刷完分流')
    def _dispatch_after_sweep(self) -> OperationRoundResult:
        """券刷没刷够(券不够、这个副本没有快速刷取等)也从这里接回战斗路。"""
        if self.finish_times >= self.plan_times:
            return self.round_success(status=_STATUS_SWEEP_DONE)
        return self.round_success(status=_STATUS_SWEEP_MORE)

    @node_from(from_name='失败画面继续', status='失败重发')
    @node_from(from_name='刷完分流', status=_STATUS_SWEEP_MORE)
    @node_from(from_name='判断走不走券', status=_STATUS_SWEEP_SKIP)
    @operation_node(name='选择次数')
    def _before_click_challenge(self) -> OperationRoundResult:
        """
        点击挑战之前的初始化 由不同副本自行实现
        :return:
        """
        self.current_challenge_times = self._get_current_challenge_times()
        log.info('本次挑战次数 %d', self.current_challenge_times)
        # 面板上的数可能留着上次的值:开关调成关后数大于够打的次数会被弹窗拦下,每次都和面板对数
        op = ChooseChallengeTimes(self.ctx, self.current_challenge_times, mission_type='其他')
        return self.round_by_op_result(op.execute())

    def _get_current_challenge_times(self) -> int:
        """
        获取当前的挑战次数
        :return:
        """
        current_challenge_times = self.plan_times - self.finish_times
        if self.mission.cate.cn in ['拟造花萼（金）', '拟造花萼（赤）']:
            return min(24, current_challenge_times)
        elif self.mission.cate.cn == '凝滞虚影':
            return min(8, current_challenge_times)
        elif self.mission.cate.cn in ['侵蚀隧洞']:
            return min(6, current_challenge_times)
        elif self.mission.cate.cn == '培养目标':
            if self.mission_power_ocr == 0:
                # 识别单次体力消耗
                area1 = self.ctx.screen_loader.get_area('挑战副本', '预计消耗体力-其他')
                ocr_result_list = self.ctx.ocr_service.get_ocr_result_list(
                self.last_screenshot, rect=area1.rect, crop_first=False)
                if len(ocr_result_list) > 0:
                    power_unit_str = ocr_result_list[0].data
                    if power_unit_str[0] in ['×', 'x']:
                        power_unit_str = power_unit_str[1:]
                    mission_power_ocr = str_utils.get_positive_digits(power_unit_str, err=None)
                    if mission_power_ocr is None:
                        log.error('识别体力单位失败:' + power_unit_str)
                    elif self.mission.power < mission_power_ocr:
                        log.error('哪个本体力消耗>40? 识别的体力为: ' + power_unit_str)
                        return 1
                    else:
                        self.mission_power_ocr = mission_power_ocr
                        # 根据单次体力消耗计算真实一次可以打的次数 (替换掉默认的40体力一次)
                        self.mission_challenge_times = math.floor(self.mission_challenge_times * self.mission.power / self.mission_power_ocr)
                        self.plan_times = math.floor(self.plan_times * self.mission.power / self.mission_power_ocr)
                        current_challenge_times = math.floor(current_challenge_times * self.mission.power / self.mission_power_ocr)
                        self.mission.power = self.mission_power_ocr
            return min(self.mission_challenge_times, current_challenge_times)
        return 1

    @node_from(from_name='选择次数')
    @node_from(from_name='补充开拓力', status=RestoreTrailblazePower.STATUS_RESTORED_PANEL)
    @operation_node(name='点击挑战')
    def click_challenge(self) -> OperationRoundResult:
        op = ClickChallenge(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='点击挑战')
    @operation_node(name='点击挑战后确认')
    def confirm_after_click_challenge(self) -> OperationRoundResult:
        """
        点击挑战后 判断当前有没有对话框 需保证点击挑战1秒后再触发
        :return:
        """
        screen = self.last_screenshot

        result1 = self.round_by_find_area(screen, '挑战副本', '开拓力弹框-标题')
        if result1.is_success:
            if self.allow_reserve or self.allow_fuel:
                # 开关关着时游戏用弹窗拦下,允许的资源由补充单元在弹窗里选卡补足
                return self.round_success(status=_STATUS_NEED_RESTORE)
            if self.on_battle_success is not None:
                self.on_battle_success(0, 200)  # 清空开拓力
            return self.round_by_find_and_click_area(screen, '挑战副本', '开拓力弹框-取消', success_wait=1, retry_wait=1)

        result1 = self.round_by_find_area(screen, '挑战副本', '提示弹框-次数用完')
        if result1.is_success:
            # 培养目标-周本 挑战次数用完
            if self.on_battle_success is not None:
                self.on_battle_success(0, 200)  # 清空开拓力
            return self.round_by_find_and_click_area(screen, '挑战副本', '开拓力弹框-取消', success_wait=1, retry_wait=1)

        result2 = self.round_by_find_area(screen, '挑战副本', '阵亡弹框-标题')
        if result2.is_success:
            return self.round_by_find_and_click_area(screen, '挑战副本', '阵亡弹框-取消', retry_wait=1)

        return self.round_retry('无对话框', wait=0.3)

    @node_from(from_name='点击挑战后确认', status=_STATUS_NEED_RESTORE)
    @operation_node(name='补充开拓力')
    def _restore_power(self) -> OperationRoundResult:
        """在游戏的「开拓力补充」弹窗里按配置选卡补足,结果原样转出。"""
        op = RestoreTrailblazePower(self.ctx,
                                    cost=self.mission.power * self.current_challenge_times,
                                    allow_reserve=self.allow_reserve, allow_fuel=self.allow_fuel)
        op_result = op.execute()
        if op_result.success:
            if op_result.status == RestoreTrailblazePower.STATUS_RESTORED_PANEL:
                self._restore_panel_rounds += 1
                if self._restore_panel_rounds < _RESTORE_PANEL_ROUND_LIMIT:
                    return self.round_success(status=op_result.status)
                # 环走满还弹窗:游戏反复拦,按弹窗取消的既有口径收尾
                return self._cancel_for_restore()
            if op_result.status == RestoreTrailblazePower.STATUS_CANNOT_RESTORE:
                return self._cancel_for_restore()
            return self.round_success(status=op_result.status)
        return self._cancel_for_restore()

    def _cancel_for_restore(self) -> OperationRoundResult:
        """补充没成:清零记账按「开拓力弹框-取消」收尾,不去点弹窗上的取消——
        补不了时单元已把窗关掉,别的失败时画面在哪不确定。"""
        if self.on_battle_success is not None:
            self.on_battle_success(0, 200)  # 清空开拓力
        return self.round_success(status=_STATUS_CANCEL_NO_POWER)

    @node_from(from_name='点击挑战后确认', success=False, status='无对话框')
    @node_from(from_name='补充开拓力', status=RestoreTrailblazePower.STATUS_RESTORED_TEAM)
    @operation_node(name='选择配队')
    def choose_team(self) -> OperationRoundResult:
        op = ChooseTeam(self.ctx, self.team_num)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择配队')
    @operation_node(name='选择支援')
    def _choose_support(self):
        """
        选择支援
        :return:
        """
        if self.support is None:
            return self.round_success()
        op = ChooseSupportInTeam(self.ctx, self.support)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择支援')
    @operation_node(name='点击开始挑战')
    def click_start_challenge(self) -> OperationRoundResult:
        op = ClickStartChallenge(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='点击开始挑战')
    @operation_node(name='开始挑战后')
    def _after_start_challenge(self) -> OperationRoundResult:
        """
        点击开始挑战后 进入战斗前
        :return:
        """
        screen = self.last_screenshot
        # 有阵亡角色
        result2 = self.round_by_find_area(screen, '挑战副本', '阵亡弹框-标题')
        if result2.is_success:
            return self.round_by_find_and_click_area(screen, '挑战副本', '阵亡弹框-取消', success_wait=1, retry_wait=1)


        if self.mission.cate.cn == '凝滞虚影':
            op = WaitInWorld(self.ctx, wait=5, wait_after_success=1)  # 等待怪物苏醒
            op_result = op.execute()
            if not op_result.success:
                # 使用指南传送后 凝滞虚影会直接进入战斗 不需要平A
                return self.round_success('未在大世界画面')
            self.ctx.controller.move('w', press_time=1)
            self.ctx.controller.initiate_attack()
            return self.round_success(wait=1)
        else:
            return self.round_success()

    @node_from(from_name='开始挑战后')
    @node_from(from_name='再来一次后确认')
    @node_from(from_name='再来一次后确认', success=False, status='无对话框')
    @node_from(from_name='补充开拓力', status=RestoreTrailblazePower.STATUS_RESTORED_FIGHTING)
    @node_from(from_name='补充开拓力-再来一次', status=RestoreTrailblazePower.STATUS_RESTORED_FIGHTING)
    # 超时上限仅为防真死锁的兜底:正常战斗按结算画面信号识别结束,超时到点转「战斗超时收尾」节点继续处理,不直接放弃
    @operation_node(name='等待战斗结果', timeout_seconds=WAIT_RESULT_TIMEOUT_SECONDS)
    def _wait_battle_result(self) -> OperationRoundResult:
        """
        等待战斗结果
        :return:
        """
        screen = self.screenshot()

        state = battle_screen_state.get_tp_battle_screen_state(
            self.ctx, screen,
            battle_success=True, battle_fail=True)

        if state == battle_screen_state.ScreenState.BATTLE_FAIL.value:
            self.battle_fail_times += 1
            return self.round_success(state, wait=1)  # 稍微等待 让按键可按
        elif state == battle_screen_state.ScreenState.BATTLE_SUCCESS.value:
            self.finish_times += self.current_challenge_times
            log.info('挑战成功，当前完成次数 %d', self.finish_times)
            if self.on_battle_success is not None:
                self.on_battle_success(self.current_challenge_times, self.mission.power * self.current_challenge_times)
            return self.round_success(state, wait=1)  # 稍微等待 让按键可按
        else:
            return self.round_wait('等待战斗结束', wait=1)

    @node_from(from_name='等待战斗结果', success=False, status=Operation.STATUS_TIMEOUT)
    @operation_node(name='战斗超时收尾', timeout_seconds=WAIT_RESULT_CLEANUP_TIMEOUT_SECONDS)
    def _wait_battle_result_timeout(self) -> OperationRoundResult:
        """
        等待战斗结果超时的收尾(孤 battle 防残留)。
        op 放弃后战斗仍在游戏内自打、战场残留会让下一个 app 的入口导航误判——因此超时后不清场不放弃:本节点继续观察至出现结算画面,主动点退出关卡,把画面交还给后续流程;二次观察窗内仍未结算才是真死锁,按失败交上层处理。
        """
        screen = self.screenshot()

        state = battle_screen_state.get_tp_battle_screen_state(
            self.ctx, screen,
            battle_success=True, battle_fail=True)

        if state == battle_screen_state.ScreenState.BATTLE_SUCCESS.value:
            # 主等待窗被打断导致记账缺失:战斗实际胜利且奖励已发,补记保证体力统计一致
            self.finish_times += self.current_challenge_times
            log.info('超时后战斗结束 挑战成功 补记完成次数 %d', self.finish_times)
            if self.on_battle_success is not None:
                self.on_battle_success(self.current_challenge_times,
                                       self.mission.power * self.current_challenge_times)
            return self._click_exit_after_result(screen)
        elif state == battle_screen_state.ScreenState.BATTLE_FAIL.value:
            log.info('超时后战斗结束 战斗失败')
            # 失败画面无「退出关卡」按钮可点:委托共享失败继续件回挑战画面后关副本收尾;超时语境不重试(连败阈值不适用)
            op = ResumeFromBattleFail(self.ctx)
            op_result = op.execute()
            if not op_result.success:
                return self.round_by_op_result(op_result)
            return self.round_success('超时判负关副本')
        else:
            # 游戏内战斗仍在自打:继续观察(wait 长轮询即可,结算信号由上面分支识别)
            return self.round_wait('超时后继续等待战斗结束', wait=5)

    def _click_exit_after_result(self, screen) -> OperationRoundResult:
        """
        结算画面点击退出关卡 成功(status='退出关卡按钮')沿边去完成后退出
        :param screen: 游戏截图
        :return:
        """
        return self.round_by_find_and_click_area(screen, '战斗画面', '退出关卡按钮',
                                                 success_wait=2, retry_wait=1)

    @node_from(from_name='等待战斗结果',
               status=battle_screen_state.ScreenState.BATTLE_FAIL.value)
    @operation_node(name='失败画面继续')
    def after_battle_fail(self) -> OperationRoundResult:
        """
        战斗失败 → 委托共享失败继续件(ResumeFromBattleFail)回挑战画面,按连败阈值分流重发/关副本退出。
        失败场不计完成次数、不触发回调;重发回「选择次数」节点,滑条按 plan_times-finish_times 重算本轮次数。
        """
        op = ResumeFromBattleFail(self.ctx)
        op_result = op.execute()
        if not op_result.success:
            return self.round_by_op_result(op_result)
        if self.battle_fail_times >= 5:
            # 连败止损:回挑战画面后交既有收尾(BackToNormalWorldPlus 幂等回家)
            return self.round_success('连败关副本')
        return self.round_success('失败重发')

    @node_from(from_name='等待战斗结果',
               status=battle_screen_state.ScreenState.BATTLE_SUCCESS.value)
    @operation_node(name='战斗结果处理')
    def _after_battle_result(self) -> OperationRoundResult:
        """
        战斗胜利后 点击再来一次或退出(只接胜利——失败走失败画面继续节点)。
        :return:
        """
        screen = self.last_screenshot
        if self.finish_times >= self.plan_times:  # 完成指定次数了 退出
            return self.round_by_find_and_click_area(screen, '战斗画面', '退出关卡按钮',
                                                     success_wait=2, retry_wait=1)
        else:  # 还需要继续挑战
            next_challenge_times = self._get_current_challenge_times()  # 看下一次挑战轮数是否跟当前一致
            if next_challenge_times != self.current_challenge_times:  # 需要退出再来一次
                return self.round_by_find_and_click_area(screen, '战斗画面', '退出关卡按钮',
                                                         success_wait=2, retry_wait=1)
            else:
                return self.round_by_find_and_click_area(screen, '战斗画面', '再来一次按钮',
                                                         success_wait=2, retry_wait=1)

    @node_from(from_name='战斗结果处理', status='再来一次按钮')
    @operation_node(name='再来一次后确认')
    def confirm_after_challenge_again(self) -> OperationRoundResult:
        screen = self.last_screenshot

        result1 = self.round_by_find_area(screen, '挑战副本', '开拓力弹框-标题')
        if result1.is_success:
            if self.allow_reserve or self.allow_fuel:
                return self.round_success(status=_STATUS_NEED_RESTORE)
            if self.on_battle_success is not None:
                self.on_battle_success(0, 200)  # 清空开拓力
            return self.round_by_find_and_click_area(screen, '挑战副本', '开拓力弹框-取消',
                                                     success_wait=1, retry_wait=1)

        result2 = self.round_by_find_area(screen, '挑战副本', '阵亡弹框-标题')
        if result2.is_success:
            return self.round_by_find_and_click_area(screen, '挑战副本', '阵亡弹框-取消', retry_wait=1)

        return self.round_retry('无对话框', wait=0.5)

    @node_from(from_name='再来一次后确认', status=_STATUS_NEED_RESTORE)
    @operation_node(name='补充开拓力-再来一次')
    def _restore_power_after_again(self) -> OperationRoundResult:
        op = RestoreTrailblazePower(self.ctx,
                                    cost=self.mission.power * self.current_challenge_times,
                                    allow_reserve=self.allow_reserve, allow_fuel=self.allow_fuel)
        op_result = op.execute()
        if op_result.success:
            if op_result.status == RestoreTrailblazePower.STATUS_RESTORED_FIGHTING:
                return self.round_success(status=op_result.status)
            if op_result.status in (RestoreTrailblazePower.STATUS_RESTORED_PANEL,
                                    RestoreTrailblazePower.STATUS_RESTORED_TEAM):
                # 这次派发已经打了一部分,不从面板重新开打
                return self.round_success(status=_STATUS_RESTORED_NOT_FIGHTING)
        return self._cancel_for_restore()

    @node_from(from_name='快速刷取', success=False)
    @operation_node(name='券刷出错退出')
    def _exit_on_sweep_error(self) -> OperationRoundResult:
        """券刷点了确认以后出错:先回大世界再按失败结束,应用层不会回头重派这个计划。"""
        BackToNormalWorldPlus(self.ctx).execute()
        return self.round_fail(self.sweep_error)

    @node_from(from_name='开始挑战后', status='阵亡弹框-取消')
    @node_from(from_name='再来一次后确认', status='阵亡弹框-取消')
    @operation_node(name='阵亡传送恢复')
    def tp_to_recover(self) -> OperationRoundResult:
        """
        退出先恢复
        :return:
        """
        op = TransportToRecover(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from('点击挑战后确认', success=False)
    @node_from('点击挑战后确认', status=_STATUS_CANCEL_NO_POWER)
    @node_from(from_name='失败画面继续', status='连败关副本')
    @node_from(from_name='战斗超时收尾', status='超时判负关副本')
    @node_from(from_name='战斗超时收尾', status='退出关卡按钮')
    @node_from(from_name='刷完分流', status=_STATUS_SWEEP_DONE)
    @node_from(from_name='再来一次后确认', status=_STATUS_CANCEL_NO_POWER)
    @node_from(from_name='补充开拓力', status=_STATUS_CANCEL_NO_POWER)
    @node_from(from_name='补充开拓力-再来一次', status=_STATUS_RESTORED_NOT_FIGHTING)
    @node_from(from_name='补充开拓力-再来一次', status=_STATUS_CANCEL_NO_POWER)
    @operation_node(name='完成后退出')
    def back_at_last(self) -> OperationRoundResult:
        op = BackToNormalWorldPlus(self.ctx)
        return self.round_by_op_result(op.execute())


def __debug_op():
    ctx = SrContext()
    ctx.init_by_config()
    ctx.init_ocr()
    ctx.run_context.start_running()

    tab = ctx.guide_data.best_match_tab_by_name('生存索引')
    category = ctx.guide_data.best_match_category_by_name('拟造花萼（赤）', tab)
    mission = ctx.guide_data.best_match_mission_by_name('存护之蕾', category, '克劳克影视乐园')

    op = UseTrailblazePower(ctx, mission, 2, 2, support='hyacine')

    op.execute()


if __name__ == '__main__':
    __debug_op()
