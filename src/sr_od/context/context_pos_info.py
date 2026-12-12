import time
from typing import Optional

from one_dragon.base.geometry.point import Point
from sr_od.sr_map.sr_map_def import Planet, Region, SpecialPoint


class ContextPosInfo:

    def __init__(self):
        """
        运行上下文中的位置信息
        注释统一使用 pos_ 前缀
        """
        self.pos_planet: Optional[Planet] = None
        self.pos_region: Optional[Region] = None
        self.pos_point: Optional[Point] = None

        self.pos_lm_scale: int = 5  # 当前大地图缩放比例
        self.pos_cancel_mission_trace: bool = False  # 是否已经取消了任务追踪
        self.pos_first_cal_pos_after_fight: bool = False  # 战斗后第一次计算坐标 由于部分攻击会产生位移 这次的坐标识别允许更大范围
        self.pos_after_fight_walk_seconds: float = 0  # 最近一场「进入战斗」里按住方向键的秒数,等着交给下一条「移动」指令
        self.pos_after_fight_end_time: float = 0  # 那场「进入战斗」结束的时刻;0 表示手上没有登记

    def hand_over_after_fight(self, walk_seconds: float) -> None:
        """
        「进入战斗」指令结束时登记交接 把秒数和结束时刻交给下一条「移动」指令取用
        :param walk_seconds: 这场指令里按住方向键的总秒数
        :return:
        """
        self.pos_after_fight_walk_seconds = walk_seconds
        self.pos_after_fight_end_time = time.time()

    def take_after_fight_handoff(self) -> tuple[float, float] | None:
        """
        「移动」指令开始时取走交接 返回 (走路秒数, 结束时刻) 取走即清
        有没有登记只看结束时刻 因此登记过 0 秒也取得到 第二次取是 None
        :return: 手上没有登记时返回 None
        """
        if self.pos_after_fight_end_time == 0:
            return None
        handoff = (self.pos_after_fight_walk_seconds, self.pos_after_fight_end_time)
        self.pos_after_fight_end_time = 0
        return handoff

    def update_pos_after_tp(self, tp: SpecialPoint):
        """
        传送后 更新坐标
        :param tp: 传送点
        :return:
        """
        self.pos_planet = tp.planet
        self.pos_region = tp.region
        self.pos_point = tp.tp_pos

    def update_pos_after_move(self, pos: Point, region: Optional[Region] = None):
        """
        移动到达后更新位置
        :param pos:
        :param region:
        :return:
        """
        self.pos_point = pos
        if region is not None:
            self.pos_region = region
