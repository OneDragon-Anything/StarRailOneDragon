from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.trailblaze_power.use_trailblaze_power import UseTrailblazePower
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import GuideMission
from sr_od.operations.back_to_normal_world_plus import BackToNormalWorldPlus
from sr_od.operations.sr_operation import SrOperation

SUPPORTED_CATEGORIES: tuple[str, ...] = ('拟造花萼（金）', '拟造花萼（赤）', '凝滞虚影', '侵蚀隧洞')
# 内层碰到开拓力弹框时调记账回调用的固定参数(UseTrailblazePower「点击挑战后确认」「再来一次后确认」)
POWER_INSUFFICIENT_CALLBACK: tuple[int, int] = (0, 200)
# 与 UseTrailblazePower「失败画面继续」节点放弃连败的场次一致
GIVE_UP_FAIL_TIMES: int = 5
# 内层券刷没跑或没出错时 sweep_error 就是这个缺省值,带进失败文字是误导
_INNER_SWEEP_ERROR_DEFAULT: str = UseTrailblazePower.SWEEP_ERROR_UNKNOWN


class UseTrailblazePowerByName(SrOperation):
    """按名字指定一个副本,用开拓力刷若干次(指南传送、选次数、配队、战斗),刷完回大世界。
    起点:任意可控画面;终点:大世界。
    副作用:真实消耗开拓力(拟造花萼每次 10,凝滞虚影每次 30,侵蚀隧洞每次 40),不可退。发起前须向用户说明并获同意。体力计划里开了「快速刷取」或「补充开拓力」时，还会消耗快速刷取券 / 后备开拓力 / 燃料；会把游戏里的「快捷补充开拓力」开关按体力计划的配置调好（调完不恢复）。
    开拓力不够时按「开拓力不足」结束。
    返回成功时状态有三种:「刷完」「开拓力不足」(刷成次数是 0 表示开场就不够,次数看运行日志)「连败放弃」,调用方要分清。
    返回失败有三种:刷本那一步(UseTrailblazePower)没跑完、回不了大世界、没刷满又不是开拓力不足也不是连败放弃。
    刷本那一步没跑完、没刷满这两种,收尾已经做过,画面在大世界;回不了大世界的那一种停在原地。
    实际消耗的开拓力按「单次开拓力 ×(刷成次数 + 失败场次)」算:刷成次数数的是次数,失败场次数的是场数,
    计划次数大于 1 时只是估算,计划次数是 1 时是准的。

    :param ctx: 上下文;刷本跟随体力计划配置的「快速刷取」「补充开拓力」两个开关(见副作用),本操作单元不另收这两个开关的参数
    :param category: 指南「生存索引」下的分类名:拟造花萼（金）/ 拟造花萼（赤）/ 凝滞虚影 / 侵蚀隧洞
    :param mission: 关卡名,如「丰饶之蕾」
    :param region: 关卡所在的区域名,如「边缘通路」
    :param plan_times: 计划挑战次数,>=1
    :param team_num: 挑战画面里选第几号配队;0 = 沿用游戏里当前的编队,可能是别的玩法留下的队,尽量别传 0
    """

    STATUS_FINISHED: ClassVar[str] = '刷完'
    STATUS_POWER_INSUFFICIENT: ClassVar[str] = '开拓力不足'
    STATUS_GIVE_UP_ON_LOSING_STREAK: ClassVar[str] = '连败放弃'

    def __init__(self, ctx: SrContext, category: str, mission: str, region: str,
                 plan_times: int, team_num: int):
        if category not in SUPPORTED_CATEGORIES:
            raise ValueError(
                f'分类 {category!r} 不在支持范围内({" / ".join(SUPPORTED_CATEGORIES)});'
                f'周本请用 ChallengeEchoOfWarByName,饰品提取请走自己的应用')
        if plan_times < 1:
            raise ValueError(f'计划挑战次数须 >=1,得到 {plan_times}')

        mission_obj = self._resolve_mission(ctx, category, mission, region)

        self.mission_obj: GuideMission = mission_obj
        self.plan_times: int = plan_times
        # 挑战画面上的预备编队号,从 1 数;0 = 沿用游戏里当前的编队(构造期定值)
        self.team_num: int = team_num

        if self.team_num == 0:
            log.warning('配队编号=0,将沿用游戏里当前的编队(可能是别的玩法留下的队,败场照扣开拓力)')
        log.info('计划配队 %d;预估消耗 开拓力 %d×%d 次',
                 self.team_num, mission_obj.power, plan_times)

        SrOperation.__init__(
            self, ctx,
            op_name=f'{gt("开拓力")} {mission_obj.display_name} {gt("次数")} {plan_times}',
        )

    @staticmethod
    def _resolve_mission(ctx: SrContext, category: str, mission: str,
                         region: str) -> GuideMission:
        """按「分类、关卡、区域」三项精确找关卡;对不上时抛 ValueError,并列出该分类下全部的关卡和区域"""
        mission_obj = ctx.guide_data.get_mission_by_guide_info(category, mission, region)
        if mission_obj is not None:
            return mission_obj
        pairs = list(dict.fromkeys(
            (m.mission_name, m.region_name)
            for m in ctx.guide_data.mission_list if m.cate.cn == category))
        options = '、'.join(f'{name}({area})' for name, area in pairs)
        raise ValueError(
            f'指南的分类 {category} 下没有关卡 {mission!r} 区域 {region!r} 对应的副本;'
            f'该分类下可选的关卡(区域):{options}')

    def handle_init(self) -> None:
        """每次执行前清空记账,同一个实例可以重复执行"""
        self._callback_records: list[tuple[int, int]] = []
        self._inner_success: bool = False
        self._inner_status: str | None = None
        self._finish_times: int = 0
        self._battle_fail_times: int = 0
        self._tickets_used: int = 0
        self._sweep_error: str | None = None

    def _on_battle_success(self, times: int, power: int) -> None:
        """内层的记账回调:每一笔记下来,「汇报」节点据里面有没有开拓力不足那一笔认结局"""
        self._callback_records.append((times, power))

    @operation_node(name='刷本', is_start_node=True, screenshot_before_round=False)
    def run_farm(self) -> OperationRoundResult:
        """
        委托内层刷本;内层成功失败都转去收尾回大世界,结局由「汇报」节点判定
        :return:
        """
        inner = UseTrailblazePower(
            self.ctx, self.mission_obj, team_num=self.team_num,
            plan_times=self.plan_times,
            on_battle_success=self._on_battle_success,
            use_fast_ticket=self.ctx.power_config.use_fast_ticket_enabled,
            allow_reserve=self.ctx.power_config.allow_reserve_power,
            allow_fuel=self.ctx.power_config.allow_fuel,
            quick_restore=self.ctx.power_config.quick_restore_on,
        )
        inner_result = inner.execute()
        self._inner_success = inner_result.success
        self._inner_status = inner_result.status
        self._finish_times = inner.finish_times
        self._battle_fail_times = inner.battle_fail_times
        self._tickets_used = inner.tickets_used
        self._sweep_error = inner.sweep_error
        return self.round_by_op_result(inner_result)

    @node_from(from_name='刷本')
    @node_from(from_name='刷本', success=False)
    @operation_node(name='收尾回大世界', screenshot_before_round=False)
    def back_to_world_last(self) -> OperationRoundResult:
        """
        统一收尾;回不了大世界就原样失败,画面停原地交调用方处置
        :return:
        """
        op = BackToNormalWorldPlus(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_success('已返回大世界')
        return self.round_by_op_result(op_result)

    @node_from(from_name='收尾回大世界')
    @operation_node(name='汇报', screenshot_before_round=False)
    def report(self) -> OperationRoundResult:
        """
        按刷成次数、失败场次、记账回调定这个操作单元的最终状态
        :return:
        """
        finish_times = self._finish_times
        fail_times = self._battle_fail_times
        power_used = self.mission_obj.power * (finish_times + fail_times)
        log.info('刷成 %d 次 失败 %d 场 实际消耗 开拓力 %d 记账回调 %s',
                 finish_times, fail_times, power_used, self._callback_records)

        if not self._inner_success:
            return self.round_fail(self._failure_message(
                f'内层未跑完:内层状态「{self._inner_status}」,已刷 {finish_times} 次'))
        data = {
            'finish_times': finish_times,
            'battle_fail_times': fail_times,
            'power_used': power_used,
            'tickets_used': self._tickets_used,
        }
        if finish_times >= self.plan_times:
            return self.round_success(self.STATUS_FINISHED, data)
        if POWER_INSUFFICIENT_CALLBACK in self._callback_records:
            return self.round_success(self.STATUS_POWER_INSUFFICIENT, data)
        if fail_times >= GIVE_UP_FAIL_TIMES:
            return self.round_success(self.STATUS_GIVE_UP_ON_LOSING_STREAK, data)
        return self.round_fail(self._failure_message(
            f'内层返回成功但未刷满:内层状态「{self._inner_status}」,'
            f'已刷 {finish_times}/{self.plan_times} 次,既不是开拓力不足也不是连败放弃'))

    def _failure_message(self, message: str) -> str:
        """失败文字带上内层的券刷出错原因;券刷没出错、或内层状态里已经带着时不重复加"""
        if (self._sweep_error is None
                or self._sweep_error == _INNER_SWEEP_ERROR_DEFAULT
                or self._sweep_error in message):
            return message
        return f'{message};{self._sweep_error}'
