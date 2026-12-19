from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_notify import NotifyTiming, node_notify
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.ornamenet_extraction import (
    ChallengeOrnamentExtraction,
)
from sr_od.application.sr_application import SrApplication
from sr_od.application.trailblaze_power import trailblaze_power_const
from sr_od.application.trailblaze_power.quick_extract_ornament import (
    QuickExtractOrnament,
)
from sr_od.application.trailblaze_power.trailblaze_power_config import (
    TrailblazePowerPlanItem,
    compute_ornament_capacity,
    compute_power_budget,
)
from sr_od.application.trailblaze_power.use_trailblaze_power import (
    OrnamentRowParams,
    UseTrailblazePower,
)
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_check_power import (
    GuideCheckPower,
    GuidePowerResult,
)
from sr_od.interastral_peace_guide.guide_def import CultivationTargetBand, GuideMission
from sr_od.operations.back_to_normal_world_plus import BackToNormalWorldPlus


class TrailblazePowerApp(SrApplication):

    STATUS_NORMAL_TASK: ClassVar[str] = '普通副本'
    STATUS_OE_TASK: ClassVar[str] = '饰品提取'
    STATUS_NO_ENOUGH_POWER: ClassVar[str] = '体力不足'
    STATUS_NO_PLAN: ClassVar[str] = '没有开拓力计划'
    STATUS_WITH_PLAN: ClassVar[str] = '有开拓力计划'
    STATUS_PLAN_FINISHED: ClassVar[str] = '完成计划'

    def __init__(self, ctx: SrContext):
        SrApplication.__init__(self, ctx, trailblaze_power_const.APP_ID,
                               op_name=gt('开拓力'),
                               run_record=ctx.power_record)

        self.last_mission: GuideMission | None = None  # 上一个挑战副本
        self.power: int = 0  # 剩余开拓力
        self.qty: int = 0  # 沉浸器数量
        self.deep_qty: int = 0  # 深度沉浸器数量 指南「饰品提取」分类页横幅读数
        self.reserve_power: int = 0  # 后备开拓力 指南/补充弹窗读数
        self.fuel_count: int = 0  # 燃料份数 补充弹窗读数
        self.quick_extract_unavailable: set[str] = set()  # 这一次运行里发现快速提取窗口里没有的世界 指南数据里有但窗口里没有=数据过期
        self.quick_extract_stopped: bool = False  # 这一次运行里快速提取窗口说过深度沉浸器不够,以窗口为准,不再走快速提取
        self.last_dispatched_plan: TrailblazePowerPlanItem | None = None  # 上一次派发的计划
        self.dispatch_has_progress: bool = False  # 上一次派发后记账回调有没有带来完成
        self.no_progress_count: int = 0  # 同一个计划连续派发无进展的次数 到 3 应用失败

    @operation_node(name='检查当前需要挑战的关卡', is_start_node=True)
    def check_task(self) -> OperationRoundResult:
        """
        判断下一个是什么副本
        :return:
        """
        for item in self.ctx.power_config.plan_list:  # 跳过标记只管一次运行,每次运行起点清掉
            item.skipped = False
        self.ctx.power_config.check_plan_run_times(self.run_record.get_current_dt())
        plan: TrailblazePowerPlanItem | None = self.ctx.power_config.get_next_plan()

        if plan is None:
            return self.round_success(status=TrailblazePowerApp.STATUS_NO_PLAN)

        return self.round_success(status=TrailblazePowerApp.STATUS_WITH_PLAN)

    @node_from(from_name='检查当前需要挑战的关卡', status=STATUS_WITH_PLAN)
    @node_from(from_name='执行开拓力计划')
    @operation_node(name='打开指南检查体力')
    def open_guide(self) -> OperationRoundResult:
        # 每轮读数前都选到「饰品提取」分类:三个数(开拓力、沉浸器、深度沉浸器)一起读,
        # 沉浸器读数的两格排布盲区一并没了
        op = GuideCheckPower(self.ctx, read_supplement=self.ctx.power_config.quick_restore,
                             read_deep_immersifier=True)
        op_result = op.execute()
        if op_result.success:
            power_result: GuidePowerResult = op_result.data
            self.power = power_result.power
            self.qty = power_result.qty
            self.deep_qty = power_result.deep_qty
            self.reserve_power = power_result.reserve_power
            self.fuel_count = power_result.fuel_count
        return self.round_by_op_result(op_result)

    @node_from(from_name='打开指南检查体力')
    @operation_node(name='执行开拓力计划')
    def execute_plan(self) -> OperationRoundResult:
        was_reset: bool = self.ctx.power_config.check_plan_run_times(
            self.run_record.get_current_dt())
        if was_reset and not self.ctx.power_config.loop:
            # 循环关着时清零只会发生在一轮跑满回到循环开头:本轮已完整,就此完成本次运行
            return self.round_success(TrailblazePowerApp.STATUS_PLAN_FINISHED, wait=0)
        plan: TrailblazePowerPlanItem | None = self.ctx.power_config.get_next_plan()
        for _ in range(100):
            if plan is None:
                return self.round_success(TrailblazePowerApp.STATUS_NO_PLAN)

            mission: GuideMission | None = self.ctx.guide_data.get_mission_by_unique_id(plan.mission_id)
            if mission is None:
                return self.round_success(TrailblazePowerApp.STATUS_NO_PLAN)

            budget: int = compute_power_budget(
                self.power, self.reserve_power, self.fuel_count,
                self.ctx.power_config.quick_restore,
            )
            can_run_times: int = budget // mission.power
            if mission.cate.cn == '饰品提取':  # 饰品提取可以用沉浸器和深度沉浸器 可跑次数三样相加
                deep = self.deep_qty
                if not self.ctx.power_config.use_deep_immersifier:
                    deep = 0
                elif mission.mission_name in self.quick_extract_unavailable:
                    deep = 0  # 这一次运行里发现快速提取窗口里没有它
                elif self.quick_extract_stopped:
                    deep = 0  # 这一次运行里窗口说过深度沉浸器不够,以窗口为准
                can_run_times = compute_ornament_capacity(budget, mission.power, self.qty, deep)

            if can_run_times > 0:
                break
            plan = self.ctx.power_config.get_next_plan(plan)
            if plan is None:
                break

        # noinspection PyUnboundLocalVariable
        if can_run_times == 0:
            return self.round_success(TrailblazePowerApp.STATUS_NO_ENOUGH_POWER)

        if can_run_times + plan.run_times > plan.plan_times:
            run_times = plan.plan_times - plan.run_times
        else:
            run_times = can_run_times

        log.info(f'准备挑战 {mission.mission_name} 次数 {run_times}')
        if run_times == 0:
            return self.round_success(TrailblazePowerApp.STATUS_PLAN_FINISHED)

        if self.last_dispatched_plan is plan and not self.dispatch_has_progress:
            self.no_progress_count += 1
        else:
            self.no_progress_count = 0
        if self.no_progress_count >= 3:
            return self.round_fail('同一个计划连续 3 次没有进展')
        self.last_dispatched_plan = plan
        self.dispatch_has_progress = False

        self.last_mission = mission

        quick = (mission.cate.cn == '饰品提取' and not mission.target_entry
                 and self.ctx.power_config.use_deep_immersifier
                 and not self.quick_extract_stopped
                 and mission.mission_name not in self.quick_extract_unavailable
                 and self.deep_qty >= 1)
        if quick:
            op = QuickExtractOrnament(
                self.ctx, world=mission.mission_name,
                max_times=min(run_times, self.deep_qty),
                on_extract_success=self.on_oe_quick_extract)
        elif mission.target_entry:
            # 入口型分派必须排在「饰品提取」前面:「饰品提取」的「按养成目标」两个条件都满足,
            # 排反了会被派去指南的饰品提取页,落在游戏记住的那个世界上
            # 面板上的快速提取分流只看数量与面板读到的世界名,开关关着或窗口说过不够时在这里折成 0
            row_deep_qty = self.deep_qty
            if not self.ctx.power_config.use_deep_immersifier or self.quick_extract_stopped:
                row_deep_qty = 0
            ornament = OrnamentRowParams(
                qty=self.qty, deep_qty=row_deep_qty, file_num=plan.file_num,
                team_name=plan.team_name, on_reward=self.on_oe_get_reward,
                on_quick_reward=self.on_oe_quick_extract,
            ) if CultivationTargetBand.ORNAMENT in mission.target_bands else None
            op = UseTrailblazePower(self.ctx, mission, plan.team_num, run_times,
                                    support=plan.support if plan.support != 'none' else None,
                                    on_battle_success=self._on_normal_task_success,
                                    use_fast_ticket=self.ctx.power_config.use_fast_ticket_enabled,
                                    quick_restore=self.ctx.power_config.quick_restore,
                                    max_power=budget,
                                    ornament=ornament)
        elif mission.cate.cn == '饰品提取':
            op = ChallengeOrnamentExtraction(self.ctx, mission,
                                             run_times=run_times,
                                             diff=0,
                                             file_num=plan.file_num,
                                             team_name=plan.team_name,
                                             support_character=plan.support if plan.support != 'none' else None,
                                             get_reward_callback=self.on_oe_get_reward,
                                             quick_restore=self.ctx.power_config.quick_restore)
        else:
            op = UseTrailblazePower(self.ctx, mission, plan.team_num, run_times,
                                    support=plan.support if plan.support != 'none' else None,
                                    on_battle_success=self._on_normal_task_success,
                                    use_fast_ticket=self.ctx.power_config.use_fast_ticket_enabled,
                                    quick_restore=self.ctx.power_config.quick_restore)

        op_result = op.execute()
        if op_result.success \
                and op_result.status == ChallengeOrnamentExtraction.STATUS_POWER_INSUFFICIENT:
            # 和标准副本弹窗取消时的清零记账同一个意思:估算记 0,回到循环开头在指南重读
            self.power = 0
            self.qty = 0
        if op_result.success \
                and op_result.status == QuickExtractOrnament.STATUS_WORLD_NOT_LISTED:
            log.error('指南数据过期：窗口里没有 %s；这一次运行不再对它快速提取',
                      mission.mission_name)
            self.quick_extract_unavailable.add(mission.mission_name)
        if op_result.success \
                and op_result.status == QuickExtractOrnament.STATUS_DEEP_SHORT:
            log.info('窗口里的深度沉浸器不够，这一次运行不再快速提取')
            # 和「开拓力不足」清零估算同一个意思:回到循环开头在指南重读
            self.deep_qty = 0
            self.quick_extract_stopped = True
        if mission.target_entry and op_result.success \
                and op_result.status == UseTrailblazePower.STATUS_TARGET_SKIPPED:
            plan.skipped = True
            log.info(f'{mission.cate.cn} 的入口型计划项本次跳过，下次运行再试：{op_result.data}')
        return self.round_by_op_result(op_result)

    def _on_normal_task_success(self, finished_times: int, use_power: int):
        """
        普通副本获取一次奖励时候的回调
        :param finished_times: 完成次数
        :param use_power: 使用的体力
        :return:
        """
        log.info('挑战成功 完成次数 %d 使用体力 %d', finished_times, use_power)
        self.power -= use_power
        if self.power < 0:
            self.power = 0
        self.ctx.power_config.add_run_times(self.last_mission.unique_id, finished_times)
        if finished_times >= 1:  # 清零记账（0 次）不算有进展
            self.dispatch_has_progress = True

    def on_oe_get_reward(self, qty: int):
        """
        饰品提取 获取奖励后的回调
        :return:
        """
        log.info('饰品提取获取奖励 次数 %d', qty)
        for _ in range(qty):
            if self.qty > 0:  # 优先使用沉浸器
                self.qty -= 1
            elif self.power >= self.last_mission.power:
                self.power -= self.last_mission.power

            self.ctx.power_config.add_run_times(self.last_mission.unique_id, 1)

        if qty >= 1:  # 清零记账（0 次）不算有进展
            self.dispatch_has_progress = True

    def on_oe_quick_extract(self, times: int, deep_used: int) -> None:
        """
        饰品提取快速提取的记账回调:每出一个「获得物品」结果画面调一次
        :param times: 完成次数
        :param deep_used: 用的深度沉浸器数
        :return:
        """
        log.info('饰品提取快速提取 次数 %d 用深度沉浸器 %d', times, deep_used)
        for _ in range(deep_used):
            if self.deep_qty > 0:  # 减到 0 为止
                self.deep_qty -= 1
        self.ctx.power_config.add_run_times(self.last_mission.unique_id, times)
        if times >= 1:  # 清零记账（0 次）不算有进展
            self.dispatch_has_progress = True

    @node_from(from_name='检查当前需要挑战的关卡')
    @node_from(from_name='执行开拓力计划', status=STATUS_NO_PLAN)
    @node_from(from_name='执行开拓力计划', status=STATUS_NO_ENOUGH_POWER)
    @node_from(from_name='执行开拓力计划', status=STATUS_PLAN_FINISHED)
    @node_notify(when=NotifyTiming.CURRENT_DONE)
    @operation_node(name='完成后返回')
    def back_at_last(self) -> OperationRoundResult:
        op = BackToNormalWorldPlus(self.ctx)
        return self.round_by_op_result(op.execute())


def debug():
    ctx = SrContext()
    ctx.init_by_config()
    ctx.init_ocr()
    ctx.run_context.start_running()
    op = TrailblazePowerApp(ctx)

    op.execute()


if __name__ == '__main__':
    debug()


