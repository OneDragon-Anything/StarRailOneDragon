from enum import Enum

from one_dragon.base.config.config_item import ConfigItem
from one_dragon.base.config.yaml_config import YamlConfig
from one_dragon_qt.widgets.setting_card.yaml_config_adapter import YamlConfigAdapter
from sr_od.interastral_peace_guide.guide_data import SrGuideData
from sr_od.interastral_peace_guide.guide_def import GuideCategory, GuideMission


class RestorePowerEnum(Enum):
    NONE = ConfigItem('不使用')
    RESERVE_ONLY = ConfigItem('使用后备开拓力')
    RESERVE_AND_FUEL = ConfigItem('同时使用后备开拓力和燃料')


class FastTicketEnum(Enum):
    OFF = ConfigItem('不使用')
    ON = ConfigItem('有券就用')


FUEL_POWER: int = 60  # 一份燃料换的开拓力；「开拓力补充」窗口里燃料卡的说明写着「兑换60开拓力」


def compute_power_budget(power: int, reserve_power: int, fuel_count: int, restore_option: str) -> int:
    """
    按配置的补充开拓力选项算本次运行可用的总开拓力(燃料按整份折算)
    :param power: 当前开拓力
    :param reserve_power: 当前后备开拓力
    :param fuel_count: 当前燃料份数
    :param restore_option: 配置的补充开拓力选项(RestorePowerEnum 成员的值)
    :return: 可用总开拓力
    """
    budget = power
    if restore_option in (RestorePowerEnum.RESERVE_ONLY.value.value, RestorePowerEnum.RESERVE_AND_FUEL.value.value):
        budget += reserve_power
    if restore_option == RestorePowerEnum.RESERVE_AND_FUEL.value.value:
        budget += fuel_count * FUEL_POWER
    return budget


class TrailblazePowerPlanItem:

    def __init__(self, mission_id: str, team_num: int, support: str, plan_times: int,
                 run_times: int = 0, diff: int = 0, file_num: int = 0, team_name: str = ''):
        self.mission_id: str = mission_id  # 关卡id - 新
        self.team_num: int = team_num  # 使用配队 0代表游戏内当前配队
        self.file_num: int = file_num  # 饰品提取 存档编号 0代表游戏内当前编号
        self.team_name: str = team_name  # 用于饰品提取选择配队
        self.support: str = support  # 支援角色 'none'或者None就是没有
        self.plan_times: int = plan_times  # 计划通关次数
        self.run_times: int = run_times  # 已经通关次数
        self.diff: int = diff  # 难度 0代表自动最高

        self.mission: GuideMission | None = None


class TrailblazePowerConfig(YamlConfig):

    def __init__(self,
                 guide_data: SrGuideData,
                 instance_idx: int | None = None):
        YamlConfig.__init__(self,'trailblaze_power', instance_idx=instance_idx)

        self.guide_data: SrGuideData = guide_data
        self.plan_list: list[TrailblazePowerPlanItem] = []

        self.init_plan_list()

    def init_plan_list(self) -> None:
        """
        体力规划配置
        :return:
        """
        self.plan_list = []
        for i in self.get('plan_list', []):
            mission_id = i.get('mission_id', '')
            mission = self.guide_data.get_mission_by_unique_id(mission_id)
            if mission is None:  # 过滤旧数据
                continue

            item = TrailblazePowerPlanItem(**i)
            item.mission = mission

            self.plan_list.append(item)

    def add_plan(self) -> None:
        """
        增加一个计划
        """
        category_config_list = self.guide_data.get_category_list_in_power_plan()
        category: GuideCategory = category_config_list[0].value
        mission_config_list = self.guide_data.get_mission_list_in_power_plan(category)
        mission: GuideMission = mission_config_list[0].value
        history: TrailblazePowerPlanItem = self.get_history_by_uid(mission.unique_id)
        item = TrailblazePowerPlanItem(
            mission.unique_id,
            team_num=0 if history is None else history.team_num,
            file_num=0 if history is None else history.file_num,
            team_name='' if history is None else history.team_name,
            support='none' if history is None else history.support,
            plan_times=1 if history is None else history.plan_times,
            run_times=0,
            diff=0 if history is None else history.diff,
        )
        item.mission = mission

        self.plan_list.append(item)

    def add_plan_item(self, item: TrailblazePowerPlanItem, idx: int | None = None) -> None:
        """
        新增一条计划并落盘(MCP 通用配置路由 ``add_config_item`` 的领域方法)。
        一条龙按 plan_list 顺序执行(get_next_plan 顺序取第一个未完成计划),插入位置即执行顺位:idx=None 尾部追加;指定 idx 插到现有第 idx 项之前。
        :param idx: 插入下标(0 基,合法域 0~当前列表长度)
        :raises ValueError: mission_id 不在指南数据中,或 idx 越界
        """
        mission = self.guide_data.get_mission_by_unique_id(item.mission_id)
        if mission is None:
            raise ValueError(
                f'关卡 {item.mission_id} 不在指南数据中。'
                f'mission_id 格式:「生存索引 {{分类}} {{关卡}} {{区域}}」,'
                f'材料对应关卡可用 MaterialService.find_missions_by_material 查得'
            )
        item.mission = mission

        if idx is None:
            self.plan_list.append(item)
        else:
            if idx < 0 or idx > len(self.plan_list):
                raise ValueError(f'插入位置 idx 越界:合法 0~{len(self.plan_list)},实际 {idx}')
            self.plan_list.insert(idx, item)
        self.save()

    def update_plan(self, idx: int, new_plan: TrailblazePowerPlanItem):
        if idx >= len(self.plan_list):
            return

        self.plan_list[idx] = new_plan

        self.save()

    def delete_plan(self, idx: int) -> None:
        """
        删除一个计划
        """
        if idx >= len(self.plan_list):
            return

        self.plan_list.pop(idx)
        self.save()

    def move_up(self, idx: int) -> None:
        """
        将一个计划往上移动
        """
        if idx >= len(self.plan_list) or idx <= 0:
            return

        tmp = self.plan_list[idx]
        self.plan_list[idx] = self.plan_list[idx - 1]
        self.plan_list[idx - 1] = tmp

        self.save()

    def move_top(self, idx: int) -> None:
        """
        将一个计划移动到顶部
        """
        if idx >= len(self.plan_list) or idx <= 0:
            return

        tmp = self.plan_list[idx]
        self.plan_list.pop(idx)
        self.plan_list.insert(0, tmp)

        self.save()

    def add_run_times(self, mission_id: str, run_times: int) -> None:
        """
        增加运行次数
        """
        plan_list: list[TrailblazePowerPlanItem] = self.plan_list
        for item in plan_list:
            if item.mission_id == mission_id and item.run_times < item.plan_times:
                item.run_times += run_times
                self.save()
                return

    def save(self) -> None:
        """
        保存
        """
        data = {}

        data['plan_list'] = [
            {
                'mission_id': i.mission_id,
                'team_num': i.team_num,
                'file_num': i.file_num,
                'team_name': i.team_name,
                'support': i.support,
                'plan_times': i.plan_times,
                'run_times': i.run_times,
                'diff': i.diff
            }
            for i in self.plan_list
        ]

        # 当前内容存入历史
        history_teams = self.get('history_teams', [])
        for i in self.plan_list:
            in_history = False
            for history_data in history_teams:
                if history_data.get('mission_id', '') != i.mission_id:
                    continue

                history_data['team_num'] = i.team_num
                history_data['file_num'] = i.file_num
                history_data['team_name'] = i.team_name
                history_data['support'] = i.support
                history_data['plan_times'] = i.plan_times
                history_data['diff'] = i.diff

                in_history = True

            if not in_history:
                history_teams.append({
                    'mission_id': i.mission_id,
                    'team_num': i.team_num,
                    'file_num': i.file_num,
                    'team_name': i.team_name,
                    'support': i.support,
                    'plan_times': i.plan_times,
                    'diff': i.diff
                })

        data['history_teams'] = history_teams
        data['loop'] = self.loop
        data['restore_power'] = self.restore_power
        data['use_fast_ticket'] = self.use_fast_ticket
        data['plan_reset_dt'] = self.plan_reset_dt

        self.data = data
        YamlConfig.save(self)

    @property
    def history_teams(self) -> list[TrailblazePowerPlanItem]:
        """
        历史配置
        :return:
        """
        return [TrailblazePowerPlanItem(**i) for i in self.get('history_teams', [])]

    def get_history_by_uid(self, mission_id: str) -> TrailblazePowerPlanItem | None:
        old_history_teams = self.history_teams
        for item in old_history_teams:
            if item.mission_id == mission_id:
                return item
        return None

    @property
    def loop(self) -> bool:
        """
        是否循环执行
        """
        return self.get('loop', True)

    @loop.setter
    def loop(self, new_value: bool):
        self.update('loop', new_value)

    @property
    def loop_adapter(self) -> YamlConfigAdapter:
        return YamlConfigAdapter(self, 'loop', True)

    @property
    def restore_power(self) -> str:
        """
        开拓力不够时用什么补(RestorePowerEnum 成员的值)
        """
        return self.get('restore_power', RestorePowerEnum.RESERVE_AND_FUEL.value.value)

    @restore_power.setter
    def restore_power(self, new_value: str) -> None:
        self.update('restore_power', new_value)

    @property
    def use_fast_ticket(self) -> str:
        """
        有快速刷取券时用不用券刷(FastTicketEnum 成员的值)
        """
        return self.get('use_fast_ticket', FastTicketEnum.OFF.value.value)

    @use_fast_ticket.setter
    def use_fast_ticket(self, new_value: str) -> None:
        self.update('use_fast_ticket', new_value)

    @property
    def plan_reset_dt(self) -> str:
        """
        上次清零计划已运行次数的游戏刷新日;空串表示还没记过,当成「和今天不同的日子」
        """
        return self.get('plan_reset_dt', '')

    @plan_reset_dt.setter
    def plan_reset_dt(self, new_value: str) -> None:
        self.update('plan_reset_dt', new_value)

    @property
    def allow_reserve_power(self) -> bool:
        """
        允许用后备开拓力补足缺口
        """
        return self.restore_power in (
            RestorePowerEnum.RESERVE_ONLY.value.value,
            RestorePowerEnum.RESERVE_AND_FUEL.value.value,
        )

    @property
    def allow_fuel(self) -> bool:
        """
        允许用燃料补足缺口
        """
        return self.restore_power == RestorePowerEnum.RESERVE_AND_FUEL.value.value

    @property
    def quick_restore_on(self) -> bool:
        """
        游戏里的「快捷补充开拓力」开关要不要调成开(只有「同时使用」一档要开)
        """
        return self.restore_power == RestorePowerEnum.RESERVE_AND_FUEL.value.value

    @property
    def use_fast_ticket_enabled(self) -> bool:
        """
        有快速刷取券就用券刷
        """
        return self.use_fast_ticket == FastTicketEnum.ON.value.value

    @property
    def restore_power_adapter(self) -> YamlConfigAdapter:
        return YamlConfigAdapter(self, 'restore_power', RestorePowerEnum.RESERVE_AND_FUEL.value.value)

    @property
    def use_fast_ticket_adapter(self) -> YamlConfigAdapter:
        return YamlConfigAdapter(self, 'use_fast_ticket', FastTicketEnum.OFF.value.value)

    def _is_same_plan(self, x: TrailblazePowerPlanItem, y: TrailblazePowerPlanItem) -> bool:
        if x is None or y is None:
            return False

        # 比较ID, 运行次数, 计划次数
        return (x.mission_id == y.mission_id) and (x.plan_times == y.plan_times) and (x.run_times == y.run_times)

    def get_next_plan(self, last_tried_plan: TrailblazePowerPlanItem | None = None) -> TrailblazePowerPlanItem | None:
        """
        获取下一个未完成的计划任务。
        如果提供了 last_tried_plan，则从该任务之后开始查找。
        如果未提供，则从列表的开头查找第一个未完成任务。
        计划重置不由本方法负责，由调用方管理。
        """
        len_plan_list = len(self.plan_list)
        if len_plan_list == 0:
            return None

        start_index = 0
        if last_tried_plan is not None:
            # 倒序查找上次尝试的计划(取其下标):用户配置两个相同关卡时,正序会匹配到前一个重复关卡,start_index 永远到不了计划末尾
            last_tried_index = -1
            for j in range(len_plan_list):
                i = len_plan_list - 1 - j
                plan = self.plan_list[i]
                if self._is_same_plan(plan, last_tried_plan):
                    last_tried_index = i
                    break

            if last_tried_index != -1:
                start_index = last_tried_index + 1
                # 如果已到达列表末尾，返回 None
                if start_index >= len(self.plan_list):
                    return None
            else:
                # 2. 找不到上次计划则从头开始
                start_index = 0

        # 3. 从指定位置开始遍历查找符合条件的计划
        for i in range(start_index, len(self.plan_list)):
            plan = self.plan_list[i]
            if plan.run_times < plan.plan_times:
                return plan

        # 4. 检查完一轮都没找到合适的计划
        return None

    def check_plan_run_times(self, current_dt: str) -> None:
        """
        检查计划的运行次数。全部跑满时,「循环执行」开着、或者到了新的游戏刷新日才清零。
        :param current_dt: 当前的游戏刷新日(调用方现取 run_record.get_current_dt(),不用应用启动那天的,
        一次运行跨过刷新点时,之后的那次检查按新的一天算)
        """
        plan_list: list[TrailblazePowerPlanItem] = self.plan_list
        if not plan_list:  # 规则1:没有计划,无东西可清
            return
        for item in plan_list:
            if item.run_times < item.plan_times:  # 规则2:没全跑满,保留进度,分几天刷完一个计划不受影响
                return
        if not self.loop and current_dt == self.plan_reset_dt:  # 规则4:开关关着且这一天已经清过,不动
            return

        # 规则3:清零 = 每个计划减去计划次数;run_times 可能是计划次数的整数倍以上,要多减几轮;
        # plan_times=0 的计划不排产、永远算跑满,全列表都是它时无可减,防死循环
        while any(item.plan_times > 0 for item in plan_list):
            for item in plan_list:
                item.run_times -= item.plan_times
            if any(item.run_times < item.plan_times for item in plan_list):
                break

        self.update('plan_reset_dt', current_dt, save=False)
        self.save()
