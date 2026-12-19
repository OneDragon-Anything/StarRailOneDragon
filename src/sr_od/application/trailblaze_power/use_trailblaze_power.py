import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import (
    FindAreaResultEnum,
    find_and_click_area,
    find_area,
)
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.ornamenet_extraction import (
    ChallengeOrnamentExtraction,
)
from sr_od.application.trailblaze_power.quick_extract_ornament import (
    QuickExtractOrnament,
)
from sr_od.challenge_mission.battle_wait_windows import (
    WAIT_RESULT_CLEANUP_TIMEOUT_SECONDS,
    WAIT_RESULT_TIMEOUT_SECONDS,
)
from sr_od.challenge_mission.choose_challenge_times import ChooseChallengeTimes
from sr_od.challenge_mission.choose_support_in_team import ChooseSupportInTeam
from sr_od.challenge_mission.click_challenge import ClickChallenge
from sr_od.challenge_mission.click_start_challenge import ClickStartChallenge
from sr_od.challenge_mission.identify_challenge_mission import (
    ResolvedMission,
    parse_ornament_title,
    resolve_mission_by_panel_title,
    resolve_ornament_by_world,
)
from sr_od.challenge_mission.resume_from_battle_fail import ResumeFromBattleFail
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.cultivation_target_reader import (
    CultivationTargetBand,
    CultivationTargetRow,
)
from sr_od.interastral_peace_guide.guide_def import GuideMission
from sr_od.interastral_peace_guide.guide_enter_cultivation_target_row import (
    GuideEnterCultivationTargetRow,
)
from sr_od.interastral_peace_guide.guide_transport import GuideTransport
from sr_od.operations.back_to_normal_world_plus import BackToNormalWorldPlus
from sr_od.operations.challenge.quick_sweep_by_ticket import QuickSweepByTicket
from sr_od.operations.challenge.set_quick_restore_switch import SetQuickRestoreSwitch
from sr_od.operations.sr_operation import SrOperation
from sr_od.operations.team.choose_team import ChooseTeam
from sr_od.operations.wait.wait_in_world import WaitInWorld
from sr_od.screen_state import battle_screen_state
from sr_od.sr_map.operations.transport_to_recover import TransportToRecover

# 新加节点的状态字,返回和边共用一份写法
_STATUS_SWITCH_ADJUSTED: str = '已调好'
_STATUS_SWEEP_GO: str = '走券'
_STATUS_SWEEP_SKIP: str = '不走券'
_STATUS_SWEEP_DONE: str = '刷完了'
_STATUS_SWEEP_MORE: str = '还有次数'
_STATUS_CANCEL_NO_POWER: str = '开拓力弹框-取消'
_STATUS_ENTRY_TRANSPORTED: str = '入口传送完成'
_STATUS_SWITCH_ROW_UNSUPPORTED: str = '副本不支持，换行'
_STATUS_SWITCH_ROW_WRONG_TYPE: str = '不是本类型，换行'
_STATUS_ORNAMENT_PANEL: str = '位面饰品面板'
_STATUS_ORNAMENT_NO_FILE: str = '位面饰品面板没有存档，换行'
_STATUS_QUICK_EXTRACT: str = '走快速提取'


@dataclass(frozen=True)
class OrnamentRowParams:
    """饰品提取的「按养成目标」走到位面饰品推荐行时要用的参数;应用在派发时填"""

    qty: int = 0  # 现在的沉浸器数量;执行期由应用按指南顶栏读数填
    deep_qty: int = 0  # 现在的深度沉浸器数量;执行期由应用按指南横幅读数填,开关关着或这一次运行里窗口说过不够时传 0
    file_num: int = 0  # 存档编号,0 为游戏里当前存档;取自计划项
    team_name: str = ''  # 预设编队名,空串为默认编队;取自计划项
    # 每打赢一场的记账回调,参数是这一场刷了几次;写入端是应用现有的 on_oe_get_reward,签名和 ChallengeOrnamentExtraction 的取奖励回调相同
    on_reward: Callable[[int], None] | None = None
    # 每出一个快速提取结果画面的记账回调,参数是 (次数, 用的深度沉浸器数);写入端是应用现有的 on_oe_quick_extract
    on_quick_reward: Callable[[int, int], None] | None = None


class UseTrailblazePower(SrOperation):

    STATUS_WITH_DEAD: ClassVar[str] = '有阵亡角色'
    STATUS_CHALLENGE_EXIT_AGAIN: ClassVar[str] = '退出关卡后再来一次'
    SWEEP_ERROR_UNKNOWN: ClassVar[str] = '快速刷取出错：未知'
    """券刷出错原因的缺省值:快速刷取节点自己抛异常、来不及写明原因时就是它"""
    STATUS_TARGET_SKIPPED: ClassVar[str] = '培养目标本次不刷'
    """「这一项本次不刷」的专门状态,返回数据 data 是原因句"""

    def __init__(self, ctx: SrContext, mission: GuideMission,
                 team_num: int, plan_times: int, support: str | None = None,
                 on_battle_success: Callable[[int, int], None] | None = None,
                 skip_transport: bool = False,
                 use_fast_ticket: bool = False, quick_restore: bool = True,
                 max_power: int = 0, ornament: OrnamentRowParams | None = None):
        """
        使用开拓力刷本
        :param ctx: 上下文
        :param mission: 挑战关卡
        :param team_num: 使用配队编号
        :param support: 使用支援 传入角色ID
        :param plan_times: 计划挑战次数;入口型条目传这一次最多打几次(「可用开拓力
            除以本类型单次开拓力」和剩余计划次数里小的那个),进了面板还要再和缺口取小
        :param on_battle_success: 战斗成功的回调 用于记录、扣体力等
        :param skip_transport: 跳过指南传送——起点已在挑战副本画面时用
            (如材料弹窗跳转直达副本的路径),其余节点不变;入口型条目从体力计划
            派发时必须是假,它的「传送」节点要跑选行,才有「选中的行」
        :param use_fast_ticket: 进面板后是否先用快速刷取券刷;
            缺省不刷,不改这个参数的调用方保持原做法
        :param quick_restore: 进副本面板把游戏的「快捷补充开拓力」开关调成开还是关;
            缺省开——开着时开拓力不够游戏自己扣,先后备开拓力、不够再扣燃料
        :param max_power: 入口型条目专用,本次派发最多花多少开拓力,用来算这一次刷几次;
            其余条目传 0,不参与计算
        :param ornament: 只给饰品提取的「按养成目标」传;其余条目不传
        """
        self.skip_transport: bool = skip_transport
        self.use_fast_ticket: bool = use_fast_ticket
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
        # 券刷失败的原因,给外壳(UseTrailblazePowerByName)读;
        # 缺省值防快速刷取节点自己抛异常时带着空状态失败
        self.sweep_error: str | None = self.SWEEP_ERROR_UNKNOWN
        self.tickets_used: int = 0  # 券刷用掉的券,记账回调里累加

        self.max_power: int = max_power
        self.ornament: OrnamentRowParams | None = ornament
        # 入口型条目传送段选中的行;执行期在「传送」节点和「换行再进」节点填
        self.target_row: CultivationTargetRow | None = None
        # 入口型条目认出的真实副本;执行期在「认出真实副本」「认出位面饰品面板」节点填;其余条目恒为 None
        self.resolved: ResolvedMission | None = None
        # 位面饰品面板上读到的难度;只用来打日志;难度读不出时是空串
        self.ornament_diff: str = ''
        self.ornament_world_text: str = ''
        # 入口型条目没刷成的结局(状态字, 原因句);执行期填,给收尾节点透传
        self._target_exit: tuple[str, str] | None = None
        # 换行时从哪一行往下接着看(「进入」的纵坐标,1920×1080 画面坐标,执行期现读);-1 表示不换行
        self._after_y: int = -1
        # 换行再进时传回去的「上面那一截是哪个段」;执行期在「传送」节点取传送段的 target_band_above
        self._band_above: CultivationTargetBand = CultivationTargetBand.MATERIAL
        # 这次执行里已经换行几次;执行期累加,到换行次数上限为止
        self._row_switch_count: int = 0
        # 这次执行里最多换几回行;执行期在「传送」节点取传送段读到的、属于本条目要看的段的行数(至少 1)
        self._row_switch_limit: int = 1
        # 传送段读到的本条目要看的段的全量行(生成期快照);「认出以后」打行序号用,行序号按 enter_point.y 升序现算
        self._target_rows: tuple[CultivationTargetRow, ...] = ()

    def _cate_cn(self) -> str:
        """当前生效的副本分类:入口型条目认出真实副本以后读认出的那个"""
        if self.resolved is None:
            return self.mission.cate.cn
        return self.resolved.mission.cate.cn

    def _unit_power(self) -> int:
        """当前生效的单次开拓力:入口型条目认出真实副本以后读认出的那个"""
        if self.resolved is None:
            return self.mission.power
        return self.resolved.unit_power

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
        if self.mission.target_entry:
            op = GuideTransport(self.ctx, self.mission,
                                max_power=self.max_power,
                                ornament_qty=self.ornament.qty if self.ornament else 0,
                                deep_qty=self.ornament.deep_qty if self.ornament else 0)
            op_result = op.execute()
            self.target_row = op.target_row
            self._band_above = op.target_band_above
            self._row_switch_limit = max(1, len(op.target_rows))
            self._target_rows = op.target_rows
            if not op_result.success:
                return self.round_by_op_result(op_result)
            if op_result.status == GuideEnterCultivationTargetRow.STATUS_IDLE:
                self._target_exit = (self.STATUS_TARGET_SKIPPED, op_result.data or '')
                return self.round_success(status=self.STATUS_TARGET_SKIPPED)
            return self.round_success(status=_STATUS_ENTRY_TRANSPORTED)
        op = GuideTransport(self.ctx, self.mission)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='传送', status=_STATUS_ENTRY_TRANSPORTED)
    @node_from(from_name='换行再进')
    @operation_node(name='认出真实副本', node_max_retry_times=5)
    def _identify_mission(self) -> OperationRoundResult:
        """读面板标题认出真实副本;不是本类型、认不出就退出面板换下一行"""
        screen = self.last_screenshot

        if CultivationTargetBand.ORNAMENT in self.mission.target_bands:
            # 只看位面饰品推荐段的条目,进去的就是位面饰品提取面板,另一套布局
            return self.round_success(status=_STATUS_ORNAMENT_PANEL)

        ornament_panel_found = self.round_by_find_area(
            screen, '挑战副本', '标题-位面饰品提取', retry_wait=0).is_success
        title = self._read_panel_title()

        if title:
            resolved = resolve_mission_by_panel_title(self.ctx, title)
            if resolved is not None and resolved.mission.cate.cn == self.mission.target_cate.cn:
                self.resolved = resolved
                return self._start_run_after_identify(title)
            if resolved is not None:
                return self._switch_row(_STATUS_SWITCH_ROW_WRONG_TYPE,
                                        f'这一行进的不是本类型的副本：{title}')
            return self._switch_row(_STATUS_SWITCH_ROW_UNSUPPORTED,
                                    f'这一行进的是程序不支持刷的副本：{title}')

        if ornament_panel_found:
            return self._switch_row(_STATUS_SWITCH_ROW_WRONG_TYPE,
                                    f'这一行进的不是本类型的副本：{title}')

        if self.node_retry_times >= self.node_max_retry_times:
            return self._switch_row(_STATUS_SWITCH_ROW_UNSUPPORTED,
                                    '这一行进的是程序不支持刷的副本：')
        return self.round_retry('面板标题没读出来', wait=1)

    def _read_panel_title(self) -> str:
        """读普通副本面板右侧标题行的文字,取识别结果里面积最大的一条;没读到字返回空串"""
        area = self.ctx.screen_loader.get_area('挑战副本', '标题行-关卡名')
        ocr_list = self.ctx.ocr_service.get_ocr_result_list(
            self.last_screenshot, rect=area.rect, crop_first=False)
        if len(ocr_list) == 0:
            return ''
        best = max(ocr_list, key=lambda item: item.rect.area)
        return best.data or ''

    def _start_run_after_identify(self, panel_title: str) -> OperationRoundResult:
        """认出本类型副本后算这一次的次数上限,算出 0 就退出面板按本次不刷收尾"""
        limit = min(self.plan_times, self.max_power // self.resolved.unit_power)
        if (self.target_row is not None
                and self.target_row.band == CultivationTargetBand.MATERIAL
                and self.target_row.gap is not None):
            limit = min(limit, self.target_row.gap)
        if limit <= 0:
            self._exit_challenge_panel()
            self._target_exit = (self.STATUS_TARGET_SKIPPED, '开拓力不够刷这一行')
            return self.round_success(status=self.STATUS_TARGET_SKIPPED)
        self.plan_times = limit
        gap_text = str(self.target_row.gap) if self.target_row is not None else '-'
        row_text = self._target_row_position_text()
        log.info('认出 %s 面板标题「%s」认作 %s 单次开拓力 %d 缺口 %s 可用开拓力 %d 本次 %d 次',
                 row_text, panel_title, self.resolved.mission.display_name, self.resolved.unit_power,
                 gap_text, self.max_power, limit)
        return self.round_success()

    def _target_row_position_text(self) -> str:
        """选中行的「段 第几行」文字,日志用;不在传送段读到的行里时只给段名"""
        if self.target_row is None:
            return ''
        rows = sorted(self._target_rows, key=lambda row: row.enter_point.y)
        idx = rows.index(self.target_row) + 1 if self.target_row in rows else 0
        segment = self.target_row.band.value
        return f'{segment}第{idx}行' if idx > 0 else segment

    @node_from(from_name='认出真实副本', status=_STATUS_ORNAMENT_PANEL)
    @operation_node(name='认出位面饰品面板', node_max_retry_times=5)
    def _identify_ornament_panel(self) -> OperationRoundResult:
        """读世界和难度认出关卡;能走快速提取就转快速提取(不查存档),
        否则再看有没有存档;认不出、没存档都退出面板换下一行"""
        screen = self.last_screenshot

        world_text = self._read_ornament_world_line()
        if not world_text:
            if self.node_retry_times >= self.node_max_retry_times:
                return self._switch_row(_STATUS_SWITCH_ROW_UNSUPPORTED,
                                        '认不出位面饰品提取面板的世界：')
            return self.round_retry('世界与难度没读出来', wait=1)

        parsed = parse_ornament_title(world_text)
        resolved = resolve_ornament_by_world(self.ctx, parsed[0]) if parsed is not None else None
        if parsed is None or resolved is None:
            return self._switch_row(_STATUS_SWITCH_ROW_UNSUPPORTED,
                                    f'认不出位面饰品提取面板的世界：{world_text}')

        self.resolved = resolved
        self.ornament_diff = parsed[1]
        self.ornament_world_text = world_text

        # 快速提取不需要存档,排在存档检查前面;认错世界走快速提取会真花深度沉浸器,
        # 面板读到的世界名要和数据里的名字一字不差,差一个字走原来的存档检查
        if (self.ornament is not None and self.ornament.deep_qty >= 1
                and resolved.mission.quick_extract):
            if parsed[0] == resolved.mission.mission_name:
                return self.round_success(status=_STATUS_QUICK_EXTRACT)
            log.info('面板世界名读成「%s」，和数据里的「%s」不完全一样，不走快速提取',
                     parsed[0], resolved.mission.mission_name)

        no_file_found = self.round_by_find_area(
            screen, '挑战副本', '提示-请先获得存档', retry_wait=0).is_success
        switch_btn_found = self.round_by_find_area(
            screen, '饰品提取', '按钮-切换存档入口', retry_wait=0).is_success
        if no_file_found:
            return self._switch_row(_STATUS_ORNAMENT_NO_FILE,
                                    f'位面饰品推荐行没有存档：{parsed[0]}')
        if not switch_btn_found:
            if self.node_retry_times >= self.node_max_retry_times:
                return self._switch_row(_STATUS_ORNAMENT_NO_FILE,
                                        f'位面饰品推荐行没有存档：{parsed[0]}')
            return self.round_retry('存档栏没读出来', wait=1)

        return self.round_success()

    def _read_ornament_world_line(self) -> str:
        """读位面饰品提取面板右栏第一行的文字,全部识别结果按从左到右拼成一行"""
        area = self.ctx.screen_loader.get_area('挑战副本', '标题行-世界与难度')
        ocr_list = self.ctx.ocr_service.get_ocr_result_list(
            self.last_screenshot, rect=area.rect, crop_first=False)
        if len(ocr_list) == 0:
            return ''
        items = sorted(ocr_list, key=lambda item: item.rect.left_top.x)
        return ''.join(item.data or '' for item in items)

    @node_from(from_name='认出位面饰品面板', status=_STATUS_QUICK_EXTRACT)
    @operation_node(name='快速提取')
    def _quick_extract(self) -> OperationRoundResult:
        """认出的世界能走快速提取:退掉挑战面板后交给快速提取单元,一次派发只走这一段"""
        self._exit_challenge_panel()
        op = QuickExtractOrnament(
            self.ctx, world=self.resolved.mission.mission_name,
            max_times=min(self.plan_times, self.ornament.deep_qty),
            on_extract_success=self._on_ornament_quick_reward)
        op_result = op.execute()
        if not op_result.success:
            return self.round_fail(f'快速提取出错：{op_result.status}')
        if op_result.status == QuickExtractOrnament.STATUS_WORLD_NOT_LISTED:
            log.error('指南数据过期：%s 标了能快速提取，窗口里没有这个世界',
                      self.resolved.mission.mission_name)
            self._target_exit = (self.STATUS_TARGET_SKIPPED,
                                 f'指南数据过期：{self.resolved.mission.mission_name} 标了能快速提取，窗口里没有这个世界')
            return self.round_success(status=self.STATUS_TARGET_SKIPPED)
        return self.round_by_op_result(op_result)

    def _on_ornament_quick_reward(self, times: int, deep_used: int) -> None:
        """快速提取每出一个结果画面的记账,转给应用传进来的回调"""
        if self.ornament is not None and self.ornament.on_quick_reward is not None:
            self.ornament.on_quick_reward(times, deep_used)

    @node_from(from_name='认出位面饰品面板')
    @operation_node(name='位面饰品推荐行刷本')
    def _run_ornament_extraction(self) -> OperationRoundResult:
        """位面饰品推荐行交给位面饰品提取的执行链,从当前面板接着打"""
        limit = min(self.plan_times,
                    self.max_power // self.resolved.unit_power + self.ornament.qty)
        if limit <= 0:
            self._exit_challenge_panel()
            self._target_exit = (self.STATUS_TARGET_SKIPPED, '开拓力和沉浸器不够刷位面饰品推荐行')
            return self.round_success(status=self.STATUS_TARGET_SKIPPED)
        log.info('位面饰品推荐行 %s 世界与难度「%s」难度 %s 单次开拓力 %d 沉浸器 %d 可用开拓力 %d 本次 %d 次',
                 self.resolved.mission.display_name, self.ornament_world_text, self.ornament_diff,
                 self.resolved.unit_power, self.ornament.qty, self.max_power, limit)
        op = ChallengeOrnamentExtraction(
            self.ctx, self.resolved.mission, run_times=limit, diff=0,
            file_num=self.ornament.file_num, team_name=self.ornament.team_name,
            support_character=self.support, get_reward_callback=self._on_ornament_reward,
            quick_restore=self.quick_restore, skip_transport=True)
        return self.round_by_op_result(op.execute())

    def _on_ornament_reward(self, qty: int) -> None:
        """位面饰品推荐行每打赢一场的记账,转给应用传进来的回调"""
        if self.ornament is not None and self.ornament.on_reward is not None:
            self.ornament.on_reward(qty)

    @node_from(from_name='认出真实副本', status=_STATUS_SWITCH_ROW_UNSUPPORTED)
    @node_from(from_name='认出真实副本', status=_STATUS_SWITCH_ROW_WRONG_TYPE)
    @node_from(from_name='认出位面饰品面板', status=_STATUS_SWITCH_ROW_UNSUPPORTED)
    @node_from(from_name='认出位面饰品面板', status=_STATUS_ORNAMENT_NO_FILE)
    @operation_node(name='换行再进')
    def _switch_and_reenter(self) -> OperationRoundResult:
        """回培养目标页从刚试过的那一行往下接着选;失败按本次不刷收尾,不当传送故障"""
        op = GuideEnterCultivationTargetRow(
            self.ctx, self.mission,
            max_power=self.max_power,
            ornament_qty=self.ornament.qty if self.ornament else 0,
            deep_qty=self.ornament.deep_qty if self.ornament else 0,
            after_y=self._after_y, band_above=self._band_above)
        op_result = op.execute()
        if not op_result.success:
            self._target_exit = (self.STATUS_TARGET_SKIPPED, f'换行再进没有成功：{op_result.status}')
            return self.round_success(status=self.STATUS_TARGET_SKIPPED)
        if op_result.status == GuideEnterCultivationTargetRow.STATUS_IDLE:
            self._target_exit = (self.STATUS_TARGET_SKIPPED, f'换行以后没有可刷的行：{op_result.data or ""}')
            return self.round_success(status=self.STATUS_TARGET_SKIPPED)
        self.target_row = op.selected_row
        return self.round_success()

    @node_from(from_name='传送', status=STATUS_TARGET_SKIPPED)
    @node_from(from_name='认出真实副本', status=STATUS_TARGET_SKIPPED)
    @node_from(from_name='认出位面饰品面板', status=STATUS_TARGET_SKIPPED)
    @node_from(from_name='位面饰品推荐行刷本', status=STATUS_TARGET_SKIPPED)
    @node_from(from_name='换行再进', status=STATUS_TARGET_SKIPPED)
    @node_from(from_name='快速提取', status=STATUS_TARGET_SKIPPED)
    @operation_node(name='目标未刷成收尾')
    def _finish_target_skipped(self) -> OperationRoundResult:
        """入口型条目本次不刷的收尾:回大世界,按挂起的状态和原因成功结束"""
        op = BackToNormalWorldPlus(self.ctx)
        op_result = op.execute()
        if not op_result.success:
            return self.round_by_op_result(op_result)
        status, reason = self._target_exit
        return self.round_success(status=status, data=reason)

    def _switch_row(self, status: str, reason: str) -> OperationRoundResult:
        """退出面板换下一行;换行次数到上限时按「本次不刷」收尾"""
        if self._row_switch_count >= self._row_switch_limit:
            log.info('换行次数已到上限 %s', reason)
            self._exit_challenge_panel()
            self._target_exit = (self.STATUS_TARGET_SKIPPED, reason)
            return self.round_success(status=self.STATUS_TARGET_SKIPPED)
        self._exit_challenge_panel()
        self._after_y = self.target_row.enter_point.y
        self._row_switch_count += 1
        log.info('第 %d/%d 次换行 %s', self._row_switch_count, self._row_switch_limit, reason)
        return self.round_success(status=status)

    def _exit_challenge_panel(self) -> bool:
        """关闭副本面板:面板已经不在就算关掉;在就点右上关闭,最多点 3 次,关没掉打日志交收尾兜底。

        收在方法里不用带 until 的点击:调用方要按退出后的走向返回状态,
        点完让节点重跑会掉进别的分支(close_popup 同款偏离理由)。
        """
        for _ in range(3):
            screen = self.screenshot()
            found = find_area(ctx=self.ctx, screen=screen,
                              screen_name='挑战副本', area_name='挑战按钮')
            if found != FindAreaResultEnum.TRUE:
                return True
            find_and_click_area(ctx=self.ctx, screen=screen,
                                screen_name='挑战副本', area_name='按钮-关闭副本')
            time.sleep(1)
        screen = self.screenshot()
        found = find_area(ctx=self.ctx, screen=screen,
                          screen_name='挑战副本', area_name='挑战按钮')
        if found != FindAreaResultEnum.TRUE:
            return True
        log.info('副本面板关不掉,交收尾回大世界兜底')
        return False

    @node_from(from_name='传送')
    @node_from(from_name='认出真实副本')
    @operation_node(name='调快捷补充开关')
    def _adjust_quick_restore_switch(self) -> OperationRoundResult:
        """进副本面板先把游戏的「快捷补充开拓力」开关按配置调好,调不成本轮不打。"""
        op = SetQuickRestoreSwitch(self.ctx, turn_on=self.quick_restore)
        op_result = op.execute()
        if op_result.success:
            return self.round_success(status=_STATUS_SWITCH_ADJUSTED)
        return self.round_fail(f'游戏开关调不成：{op_result.status}')

    @node_from(from_name='调快捷补充开关', status=_STATUS_SWITCH_ADJUSTED)
    @operation_node(name='判断走不走券')
    def _decide_use_fast_ticket(self) -> OperationRoundResult:
        """面板上有没有快速刷取按钮交给券刷单元的入口判定,这里只按配置和计划分流。"""
        if self.use_fast_ticket and self.finish_times < self.plan_times:
            return self.round_success(status=_STATUS_SWEEP_GO)
        return self.round_success(status=_STATUS_SWEEP_SKIP)

    @node_from(from_name='判断走不走券', status=_STATUS_SWEEP_GO)
    @operation_node(name='快速刷取')
    def _quick_sweep(self) -> OperationRoundResult:
        op = QuickSweepByTicket(self.ctx, unit_power=self._unit_power(),
                                max_times=self.plan_times - self.finish_times,
                                quick_restore=self.quick_restore,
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
        if self._cate_cn() in ['拟造花萼（金）', '拟造花萼（赤）']:
            return min(24, current_challenge_times)
        elif self._cate_cn() == '凝滞虚影':
            return min(8, current_challenge_times)
        elif self._cate_cn() in ['侵蚀隧洞']:
            return min(6, current_challenge_times)
        return 1

    @node_from(from_name='选择次数')
    @operation_node(name='点击挑战')
    def click_challenge(self) -> OperationRoundResult:
        op = ClickChallenge(self.ctx)
        return self.round_by_op_result(op.execute())

    def _cancel_power_popup(self) -> OperationRoundResult:
        """点掉「开拓力补充」弹窗的取消；窗口真的消失了才算关掉。"""
        if self.close_popup('挑战副本', '开拓力弹框-标题', '开拓力弹框-取消'):
            return self.round_success(status=_STATUS_CANCEL_NO_POWER)
        return self.round_fail('开拓力补充弹窗关不掉')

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
            if self.on_battle_success is not None:
                self.on_battle_success(0, 200)  # 清空开拓力
            return self._cancel_power_popup()

        result1 = self.round_by_find_area(screen, '挑战副本', '提示弹框-次数用完')
        if result1.is_success:
            # 历战余响本周奖励次数用完时的提示
            if self.on_battle_success is not None:
                self.on_battle_success(0, 200)  # 清空开拓力
            return self._cancel_power_popup()

        result2 = self.round_by_find_area(screen, '挑战副本', '阵亡弹框-标题')
        if result2.is_success:
            return self.round_by_find_and_click_area(screen, '挑战副本', '阵亡弹框-取消', retry_wait=1)

        return self.round_retry('无对话框', wait=0.3)

    @node_from(from_name='点击挑战后确认', success=False, status='无对话框')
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


        if self._cate_cn() == '凝滞虚影':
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
                self.on_battle_success(self.current_challenge_times, self._unit_power() * self.current_challenge_times)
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
                                       self._unit_power() * self.current_challenge_times)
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
            if self.on_battle_success is not None:
                self.on_battle_success(0, 200)  # 清空开拓力
            return self._cancel_power_popup()

        result2 = self.round_by_find_area(screen, '挑战副本', '阵亡弹框-标题')
        if result2.is_success:
            return self.round_by_find_and_click_area(screen, '挑战副本', '阵亡弹框-取消', retry_wait=1)

        return self.round_retry('无对话框', wait=0.5)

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
