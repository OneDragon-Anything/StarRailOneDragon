
from typing import ClassVar

from one_dragon.base.operation.application_run_record import AppRunRecord
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_notify import NotifyTiming, node_notify
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.echo_of_war import echo_of_war_const
from sr_od.application.echo_of_war.challenge_ehco_of_war import ChallengeEchoOfWar
from sr_od.application.echo_of_war.echo_of_war_run_record import EchoOfWarRunRecord
from sr_od.application.sr_application import SrApplication
from sr_od.application.trailblaze_power.trailblaze_power_app import TrailblazePowerApp
from sr_od.application.trailblaze_power.trailblaze_power_config import (
    TrailblazePowerPlanItem,
)
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.echo_of_war_target_reader import (
    EchoOfWarTargetReading,
)
from sr_od.interastral_peace_guide.guide_check_power import (
    GuideCheckPower,
    GuidePowerResult,
)
from sr_od.interastral_peace_guide.guide_def import GuideMission
from sr_od.interastral_peace_guide.guide_read_echo_of_war_target import (
    GuideReadEchoOfWarTarget,
)


class EchoOfWarApp(SrApplication):

    STATUS_NO_TIMES: ClassVar[str] = '本周次数用完'
    STATUS_READ_SKIPPED: ClassVar[str] = '开关关着不读'

    def __init__(self, ctx: SrContext):
        SrApplication.__init__(self, ctx, echo_of_war_const.APP_ID, op_name=gt('历战余响', 'game'),
                       run_record=ctx.echo_of_war_run_record)
        self.power: int = 0
        self.target_reading: EchoOfWarTargetReading | None = None  # 「读培养目标」的读取结果;「挑战目标首领」从它取关卡和首领名字

    @operation_node(name='检查当前需要挑战的关卡', is_start_node=True)
    def check_task(self) -> OperationRoundResult:
        """
        判断下一个是什么副本
        :return:
        """
        self.ctx.power_config.check_plan_run_times(self.run_record.get_current_dt())
        record: EchoOfWarRunRecord = self.ctx.echo_of_war_run_record

        if self.ctx.echo_of_war_config.prefer_cultivation_target:
            if record.left_times <= 0:
                return self.round_success(status=self.STATUS_NO_TIMES)
            # 目标首领不打计划列表也能打,计划列表有没有没打满的行都往下走
            return self.round_success(status=TrailblazePowerApp.STATUS_WITH_PLAN)

        plan: TrailblazePowerPlanItem | None = self.ctx.echo_of_war_config.next_plan_item

        if plan is None:
            return self.round_success(status=TrailblazePowerApp.STATUS_NO_PLAN)

        if record.left_times <= 0:
            return self.round_success(status=TrailblazePowerApp.STATUS_NO_PLAN)

        return self.round_success(status=TrailblazePowerApp.STATUS_WITH_PLAN)

    @node_from(from_name='检查当前需要挑战的关卡', status=TrailblazePowerApp.STATUS_NO_PLAN)
    @node_from(from_name='检查当前需要挑战的关卡', status=TrailblazePowerApp.STATUS_WITH_PLAN)
    @operation_node(name='检查体力')
    def check_power(self) -> OperationRoundResult:
        op = GuideCheckPower(self.ctx)
        op_result = op.execute()
        if op_result.success:
            power: GuidePowerResult = op_result.data
            self.power = power.power
        return self.round_by_op_result(op_result)

    @node_from(from_name='检查体力')
    @operation_node(name='读培养目标')
    def read_target(self) -> OperationRoundResult:
        if not self.ctx.echo_of_war_config.prefer_cultivation_target:
            return self.round_success(status=self.STATUS_READ_SKIPPED)

        op = GuideReadEchoOfWarTarget(self.ctx)
        op_result = op.execute()
        if not op_result.success:  # 导航失败当场应用失败,不重试(和「检查体力」同一档)
            return self.round_by_op_result(op_result)
        self.target_reading = op.reading
        return self.round_success(status=op_result.status, data=op_result.data)

    @node_from(from_name='读培养目标', status=GuideReadEchoOfWarTarget.STATUS_NEEDED)
    @node_notify(when=NotifyTiming.CURRENT_SUCCESS, detail=True)
    @operation_node(name='挑战目标首领')
    def challenge_target(self) -> OperationRoundResult:
        config = self.ctx.echo_of_war_config
        record: EchoOfWarRunRecord = self.ctx.echo_of_war_run_record

        reading: EchoOfWarTargetReading | None = self.target_reading
        mission: GuideMission | None = reading.mission if reading is not None else None

        plan: TrailblazePowerPlanItem | None = None
        if mission is not None:
            plan = next((i for i in config.plan_list if i.mission_id == mission.unique_id), None)
            if plan is None:
                log.info('目标首领不在计划列表里')

        power: int = mission.power if mission is not None else echo_of_war_const.POWER_PER_RUN
        times: int = min(self.power // power, record.left_times)
        team_num: int = plan.team_num if plan is not None else 0
        support: str | None = plan.support if plan is not None and plan.support != 'none' else None
        boss_name: str = reading.boss_name if reading is not None else ''

        log.info('培养目标需要的周本[%s] 在指南数据:%s 本周剩余奖励次数:%d 开拓力:%d 这次打:%d 配队:%d 支援:%s',
                 boss_name, mission is not None, record.left_times, self.power, times,
                 team_num, support)

        if times <= 0:
            log.info('开拓力不够打目标首领')
            return self.round_success('开拓力不够打目标首领')

        target_success_times: int = 0

        def on_battle_success(run_times: int, use_power: int) -> None:
            nonlocal target_success_times
            self.power -= use_power
            if run_times > 0:
                log.info('目标首领运行次数 %d, 消耗体力: %d, 剩余体力: %d',
                         run_times, use_power, self.power)
                record.left_times = record.left_times - run_times
                target_success_times += run_times
                if plan is not None:
                    plan.run_times = min(plan.run_times + run_times, plan.plan_times)
                    log.info('目标首领完成次数: %d, 计划次数: %d', plan.run_times, plan.plan_times)
                    config.save()
                else:
                    log.info('目标首领不在指南数据里,次数只记到本周的账上')
                log.info('本周历战余响剩余次数: %d', record.left_times)
            record.update_status(AppRunRecord.STATUS_RUNNING)

        op = ChallengeEchoOfWar(
            self.ctx,
            mission=mission,
            team_num=team_num,
            plan_times=times,
            support=support,
            on_battle_success=on_battle_success,
            enter_by_first_row=True,
        )
        op_result = op.execute()
        if op_result.success:
            return self.round_success(f'培养目标需要的周本 {boss_name} 打了 {target_success_times} 次')
        else:  # 进不了面板、打到一半失败:跳过自己,照计划列表打
            log.info('目标首领这次没打成: %s, 照计划列表打', op_result.status)
            return self.round_success(f'目标首领这次没打成: {op_result.status}, 照计划列表打')

    @node_from(from_name='读培养目标')
    @node_from(from_name='挑战目标首领')
    @node_notify(when=NotifyTiming.CURRENT_SUCCESS)
    @operation_node(name='挑战计划')
    def _use_power(self) -> OperationRoundResult:
        config = self.ctx.echo_of_war_config
        config.check_plan_finished()
        plan: TrailblazePowerPlanItem | None = config.next_plan_item
        if plan is None:
            return self.round_success('无挑战计划')
        mission: GuideMission | None = self.ctx.guide_data.get_mission_by_unique_id(plan.mission_id)

        run_times: int = self.power // mission.power

        record: EchoOfWarRunRecord = self.ctx.echo_of_war_run_record
        if record.left_times < run_times:
            run_times = record.left_times

        if run_times == 0:
            return self.round_success('无足够体力 或 无挑战次数')

        if run_times + plan.run_times > plan.plan_times:
            run_times = plan.plan_times - plan.run_times

        def on_battle_success(run_times: int, use_power: int):
            self.power -= use_power
            log.info('运行次数 %d, 消耗体力: %d, 剩余体力: %d', run_times, use_power, self.power)
            plan.run_times += run_times
            log.info('副本完成次数: %d, 计划次数: %d', plan.run_times, plan.plan_times)
            record.left_times = record.left_times - run_times
            log.info('本周历战余响剩余次数: %d', record.left_times)
            config.save()
            record.update_status(AppRunRecord.STATUS_RUNNING)

        op = ChallengeEchoOfWar(
            self.ctx,
            mission=mission,
            team_num=plan.team_num,
            plan_times=run_times,
            support=plan.support if plan.support != 'none' else None,
            on_battle_success=on_battle_success
        )
        if op.execute().success:
            return self.round_wait()
        else:  # 挑战
            return self.round_retry('挑战失败')

def __debug():
    ctx = SrContext()
    ctx.init_by_config()
    ctx.init_for_sim_uni()
    ctx.run_context.start_running()
    op = EchoOfWarApp(ctx)
    op.execute()


if __name__ == '__main__':
    __debug()
