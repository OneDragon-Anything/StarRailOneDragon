from collections.abc import Callable
from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.matcher.match_result import MatchResultList
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import cv2_utils, str_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.choose_oe_file import ChooseOeFile
from sr_od.application.div_uni.operations.choose_oe_support import ChooseOeSupport
from sr_od.application.sim_universe.operations.move_v1.sim_uni_move_to_enemy_by_mm import (
    SimUniMoveToEnemyByMiniMap,
)
from sr_od.challenge_mission.choose_challenge_times import ChooseChallengeTimes
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import GuideMission
from sr_od.interastral_peace_guide.guide_transport import GuideTransport
from sr_od.interastral_peace_guide.power_resource_reader import read_resource_bar
from sr_od.operations.battle.start_fight_for_elite import StartFightForElite
from sr_od.operations.battle.wait_battle_result import WaitBattleResult
from sr_od.operations.challenge.restore_trailblaze_power import RestoreTrailblazePower
from sr_od.operations.challenge.set_quick_restore_switch import SetQuickRestoreSwitch
from sr_od.operations.sr_operation import SrOperation
from sr_od.screen_state import battle_screen_state


class ChallengeOrnamentExtraction(SrOperation):
    """位面饰品提取完整流程:选存档/难度/次数/配队/支援 → 挑战指定次数 →
    领取奖励。非 MCP 传参单元:mission 参数为运行时副本对象,仅限代码内调用。
    起点:任意可控画面(自行导航);终点:位面饰品提取画面(全部次数完成)。
    副作用:消耗开拓力(次数 × 副本单次消耗);allow_reserve / allow_fuel 为真时还会消耗后备开拓力 / 燃料,
    并会按 quick_restore 调游戏里的「快捷补充开拓力」开关(调完不恢复)。
    """

    STATUS_POWER_INSUFFICIENT: ClassVar[str] = '开拓力不足'

    def __init__(self, ctx: SrContext, mission: GuideMission, run_times: int,
                 diff: int, file_num: int, team_name: str, support_character: str,
                 get_reward_callback: Callable[[int], None] | None = None,
                 allow_reserve: bool = False, allow_fuel: bool = False,
                 quick_restore: bool = True):
        SrOperation.__init__(self, ctx, op_name=gt('饰品提取', 'game'))

        self.mission: GuideMission = mission
        """需要挑战的副本"""

        self.run_times: int = run_times
        """需要挑战的次数"""

        self.choose_times: int = 1
        """单次挑战选择的次数"""

        self.file_num: int = file_num
        """需要使用的存档 0为不选择"""

        self.team_name: str = team_name
        """预设编队名称"""

        self.diff: int = diff
        """需要挑战的难度 0为不选择"""

        self.support_character: str = support_character
        """需要使用的支援角色 None为不是用"""

        self.get_reward_callback: Callable[[int], None] = get_reward_callback
        """挑战成功后 获取奖励的回调"""

        self.allow_reserve: bool = allow_reserve
        """允许补充时用不用后备开拓力"""

        self.allow_fuel: bool = allow_fuel
        """允许补充时用不用燃料"""

        self.quick_restore: bool = quick_restore
        """进副本面板时把游戏的「快捷补充开拓力」开关调成开还是关"""

    def handle_init(self) -> OperationRoundResult | None:
        """
        执行前的初始化(本 op 覆写):返回成功则跳过本指令,失败则立刻返回失败,
        不返回则正常运行本指令。
        """

        self.battle_fail_times: int = 0
        """战斗失败次数"""

        self.battle_success_times: int = 0
        """战斗胜利的次数"""

        self.fight_retry_times: int = 0
        """开战失败(攻击未命中进战)的重试次数"""

        return None

    @node_from(from_name='等待退出', status='重新选择次数')
    @operation_node(name='传送', is_start_node=True, screenshot_before_round=False)
    def tp(self) -> OperationRoundResult:
        """
        TODO 未加入难度选择
        识别当前画面
        :return:
        """
        op = GuideTransport(self.ctx, self.mission)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='传送')
    @operation_node(name='调快捷补充开关', screenshot_before_round=False)
    def adjust_quick_restore(self) -> OperationRoundResult:
        """
        进面板先把游戏的「快捷补充开拓力」开关按调用方配置调好,调不成就不打
        (配置不让用的资源,开关没调成关的话游戏会自己去扣)。
        :return:
        """
        op = SetQuickRestoreSwitch(self.ctx, turn_on=self.quick_restore)
        op_result = op.execute()
        if not op_result.success:
            return self.round_fail('游戏开关调不成：' + op_result.status)
        return self.round_success(status='已调好')

    @node_from(from_name='调快捷补充开关', status='已调好')
    @operation_node(name='选择存档', screenshot_before_round=False)
    def choose_file(self) -> OperationRoundResult:
        op = ChooseOeFile(self.ctx, self.file_num)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择存档')
    @operation_node(name='点击预设编队按钮', screenshot_before_round=False)
    def click_predefined_team(self) -> OperationRoundResult:
        if len(self.team_name) == 0:
            return self.round_success('使用默认编队')
        result = self.round_by_click_area('饰品提取', '支援入队踢4号位角色')
        if result.is_success:
            return self.round_by_find_and_click_area(self.screenshot(), '饰品提取', '按钮-预设编队',
                                                     success_wait=1, retry_wait=1)
        return result

    @node_from(from_name='点击预设编队按钮')
    @operation_node(name='选择预设编队')
    def choose_predefined_team(self) -> OperationRoundResult:
        area = self.ctx.screen_loader.get_area('饰品提取', '区域-预设编队名称')
        part = cv2_utils.crop_image_only(self.last_screenshot, area.rect)
        ocr_result_map = self.ctx.ocr.run_ocr(part)

        name_list = []
        mrl_list: list[MatchResultList] = []
        for ocr_word, mrl in ocr_result_map.items():
            name_list.append(ocr_word)
            mrl_list.append(mrl)

        # 找队伍
        team_idx = str_utils.find_best_match_by_difflib(gt(self.team_name), name_list, cutoff=0.5)
        if team_idx is not None:
            self.ctx.controller.click(area.left_top + mrl_list[team_idx][0].center)
            return self.round_success(wait=0.5)

        # 没找到, 向上滑动翻页
        drag_start = Point(area.rect.x1 + 100, area.rect.y2 - 300)
        drag_end = Point(area.rect.x1 + 100, area.rect.y1 + 100)
        self.ctx.controller.drag_to(start=drag_start, end=drag_end)
        # 拖动之后列表会有惯性, 鼠标点一下消除惯性, 防止拖过头
        self.ctx.controller.click()
        return self.round_retry('未找到编队: ' + self.team_name, wait=1)

    @node_from(from_name='点击预设编队按钮', status='使用默认编队')
    @node_from(from_name='选择预设编队')
    @operation_node(name='选择支援')
    def choose_support(self) -> OperationRoundResult:
        op = ChooseOeSupport(self.ctx, self.support_character)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择支援')
    @node_from(from_name='选择支援', success=False)
    @operation_node(name='选择挑战次数')
    def click_challenge_times(self) -> OperationRoundResult:
        log.info('本次挑战次数 %d', self.run_times)
        # 每次都和面板对数:开关调成关时面板上的数大于够打的次数,点挑战会被弹窗拦下
        self.choose_times = min(6, self.run_times)
        op = ChooseChallengeTimes(self.ctx, total_times=self.choose_times, mission_type='饰品提取')
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择挑战次数')
    @node_from(from_name='补充开拓力', status='要重新开始挑战')
    @operation_node(name='点击挑战')
    def click_challenge(self) -> OperationRoundResult:
        """
        点击挑战
        :return:
        """
        screen = self.last_screenshot
        return self.round_by_find_and_click_area(screen, '饰品提取', '按钮-开始挑战',
                                                 success_wait=2, retry_wait=1)

    @node_from(from_name='点击挑战')
    @operation_node(name='等待副本加载', node_max_retry_times=20)
    def wait_mission_loaded(self) -> OperationRoundResult:
        """
        等待副本加载。途中可能弹对话框(如编队角色位空缺),只认「角色图标」会盲等
        超时——默认选「确认」继续出战:点取消 + FAIL 会死循环重进同一弹窗,继续出战
        让战斗进行,打不过(battle_fail_times ≥ 5)反而是可靠的中断器。
        弹窗点完确认副本还在载入,本节点只有一个完成判据:「大世界」的「角色图标」出现。
        开拓力不足弹窗例外:允许补充交给「补充开拓力」选卡;不允许点取消后
        按「开拓力不足」就地结束(应用层换下一个计划),不再在没有副本的画面上接着跑。
        """
        screen = self.last_screenshot

        result = self.round_by_find_area(screen, '挑战副本', '开拓力弹框-标题')
        if result.is_success:
            if self.allow_reserve or self.allow_fuel:
                return self.round_success('要补充')
            result = self.round_by_find_and_click_area(
                screen, '挑战副本', '开拓力弹框-取消',
                success_wait=1, retry_wait=1,
            )
            if result.is_success:
                return self.round_success(self.STATUS_POWER_INSUFFICIENT)
            return result

        # 其余提示类弹窗(编队空缺/次数用完/阵亡)→ 点确认继续出战
        for title_area in ('提示弹框-标题', '阵亡弹框-标题'):
            result = self.round_by_find_area(screen, '挑战副本', title_area)
            if result.is_success:
                confirm_area = title_area.replace('标题', '确认')
                return self.round_by_find_and_click_area(
                    screen, '挑战副本', confirm_area,
                    success_wait=2, retry_wait=1,
                    until_find_all=[('大世界', '角色图标')],
                )

        return self.round_by_find_area(screen, '大世界', '角色图标', retry_wait=1)

    @node_from(from_name='等待副本加载', status='要补充')
    @operation_node(name='补充开拓力')
    def restore_power(self) -> OperationRoundResult:
        """
        在开拓力补充弹窗里补足开拓力(饰品提取先用沉浸器、不够才扣开拓力)。
        按落点分流:已开打直接进副本;在面板回「点击挑战」;补不了、单元失败按
        「开拓力不足」就地结束;落到编队画面是没预料到的走向,不猜着往下走。
        :return:
        """
        readings = read_resource_bar(self.ctx, self.last_screenshot, '挑战副本')
        # 沉浸器读不到按 0,缺口只会估大(多补的算在允许的资源里,不会少补)
        immersifier: int = readings.immersifier \
            if readings is not None and readings.immersifier is not None else 0
        op = RestoreTrailblazePower(
            self.ctx,
            cost=self.mission.power * max(0, self.choose_times - immersifier),
            allow_reserve=self.allow_reserve,
            allow_fuel=self.allow_fuel,
        )
        op_result = op.execute()
        if op_result.status == RestoreTrailblazePower.STATUS_RESTORED_TEAM:
            return self.round_fail('饰品提取补充后落到了编队画面')
        if op_result.status == RestoreTrailblazePower.STATUS_RESTORED_PANEL:
            return self.round_success('要重新开始挑战')
        if op_result.status == RestoreTrailblazePower.STATUS_RESTORED_FIGHTING:
            return self.round_by_op_result(op_result)
        return self.round_success(self.STATUS_POWER_INSUFFICIENT)

    @node_from(from_name='等待副本加载', status='角色图标')
    @node_from(from_name='等待副本加载', status='提示弹框-确认')
    @node_from(from_name='等待副本加载', status='阵亡弹框-确认')
    @node_from(from_name='补充开拓力', status=RestoreTrailblazePower.STATUS_RESTORED_FIGHTING)
    @node_from(from_name='进入战斗', status='开战失败 重新走位')
    @operation_node(name='向红点移动')
    def move_by_red(self) -> OperationRoundResult:
        """
        沿小地图红点索敌走位 到位即停 不主动攻击(开怪归下一节点)。
        副本内敌人一定存在:起始小地图无红点时向前找,找不到则本 op 失败并存图。
        """
        op = SimUniMoveToEnemyByMiniMap(self.ctx, no_attack=True, stop_after_arrival=True,
                                        enemy_must_exist=True)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='向红点移动')
    @operation_node(name='进入战斗')
    def start_fight(self) -> OperationRoundResult:
        """
        开战(上秘技后攻击进战)。攻击落空(仍在大世界)时不原地连按(大概率继续
        落空),而是重新索敌走位一次再开战——停点与敌人实际站位有偏差时,重走位即可
        命中。限重试 1 次(共 2 次开战机会),超过仍有界失败交上层。
        """
        op = StartFightForElite(self.ctx, skip_point_check=True, skip_resurrection_check=True)
        op_result = op.execute()
        if not op_result.success:
            self.fight_retry_times += 1
            if self.fight_retry_times <= 1:
                return self.round_success('开战失败 重新走位')
        return self.round_by_op_result(op_result)

    @node_from(from_name='进入战斗')
    @node_from(from_name='处理战斗结果', status='再来一次按钮')
    @operation_node(name='等待战斗结果')
    def wait_battle_result(self) -> OperationRoundResult:
        """
        等待战斗结果。副本载入后不会自动开战,由前置节点索敌开怪,本节点只等结果并
        兜底补一次攻击(try_attack);载入期弹窗与战败退出分别由前序节点处理。
        """
        op = WaitBattleResult(self.ctx, try_attack=True)
        op_result = op.execute()
        if not op_result.success:
            return self.round_by_op_result(op_result)

        if op_result.status == battle_screen_state.ScreenState.BATTLE_FAIL.value:
            self.battle_fail_times += 1
            return self.round_by_op_result(op_result)
        elif op_result.status == battle_screen_state.ScreenState.BATTLE_SUCCESS.value:
            self.battle_success_times += self.choose_times
            if self.get_reward_callback is not None:
                self.get_reward_callback(self.choose_times)
            return self.round_by_op_result(op_result)
        else:
            return self.round_fail('未知状态')

    @node_from(from_name='等待战斗结果')
    @operation_node(name='处理战斗结果')
    def after_battle_result(self) -> OperationRoundResult:
        """
        战斗结果出来后 点击再来一次或退出
        :return:
        """
        screen = self.last_screenshot

        # 饰品提取战败结算 = 「大世界-战斗失败」屏:没有 再来一次/退出关卡 按钮,
        # 唯一交互是「点击空白区域继续」回模式首页。点空白后按已退出路由交 wait_back;
        # 等不到大世界则 FAIL,由外层开拓力计划的重试语义整体重进。
        if self.round_by_find_area(screen, '大世界-战斗失败', '标题-战斗失败').is_success:
            result = self.round_by_find_and_click_area(
                screen, '大世界-战斗失败', '点击空白区域继续',
                success_wait=2, retry_wait=1,
            )
            if result.is_success:
                return self.round_success('退出关卡按钮')
            return result

        if self.battle_fail_times >= 5 or self.battle_success_times + self.choose_times > self.run_times:  # 失败过多或者再来一次就会超出指定次数 退出
            area_name = '退出关卡按钮'
        else:  # 还需要继续挑战
            area_name = '再来一次按钮'

        return self.round_by_find_and_click_area(screen, '战斗画面', area_name,
                                                 success_wait=2, retry_wait_round=0.5)

    @node_from(from_name='处理战斗结果', status='退出关卡按钮')
    @operation_node(name='等待退出', node_max_retry_times=20)
    def wait_back(self) -> OperationRoundResult:
        """
        等待退出到大世界
        :return:
        """
        screen = self.last_screenshot

        # 战败点空白后落到 位面饰品提取 boss 选择页(全屏 UI,无大世界角色图标)
        # → 先点右上 X 关页回大世界,下一轮重判(点击可能不落地,同 round_retry 先例)
        if self.round_by_find_area(screen, '饰品提取', '左上角标题-饰品提取').is_success:
            self.round_by_click_area('饰品提取', '按钮-关闭')
            return self.round_retry('关闭模式页', wait=1)

        result = self.round_by_find_area(screen, '大世界', '角色图标', retry_wait=1)

        if not result.is_success:
            return result

        # 失败过多 → op FAIL(有界退出)。饰品提取战败不耗体力,若无此出口,
        # 打不过的组合会无限「重进→败→回大世界」循环(战败路径的体力门控失效)。
        # FAIL 后由外层开拓力计划的重试语义接手,最终有界中止。
        if self.battle_fail_times >= 5:
            return self.round_fail('战斗失败过多')

        # 如果未完成指定次数, 则继续打
        if self.battle_success_times < self.run_times:
            return self.round_success('重新选择次数')

        # 次数已完成 → 正常成功结束
        return result

