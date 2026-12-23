"""货币战争 备战决策环 统一观察视图 + 采晶矿挑选 kernel(纯 dataclass + 纯函数,零副作用)。
「执行一个动作」在 app/prep_actions.py 的 PrepActionExecutor,「产出动作」在策略层
CwStrategy.decide_prep_screen。契约:``ore_rewards`` 附着值禁入任何决策读面——实机为随机猜测值。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point

if TYPE_CHECKING:
    from sr_od.application.currency_war.obs.cw_observe_full import (
        PrepFrameReading,
    )

#: 采晶矿单批硬上限(挑选上界归挑选函数,执行器只机械点;防识别抖动死循环)
ORE_CLICK_HARD_CAP: int = 12


def ore_click_targets_of(gs) -> list[tuple[str, Point, int]]:
    """晶矿点击目标读口:状态容器 gs.spheres 域还原为 [(color, Point, r)](select_ore_clicks 消费形态)。
    域未观察(None)= 空列——未观察 ≠ 有晶矿,宁可不点。
    """
    from one_dragon.base.geometry.point import Point

    view = gs.spheres.value if gs is not None else None
    if view is None or not view.points:
        return []
    return [(color, Point(x, y), r)
            for color, x, y, r in view.points]


def select_ore_clicks(spheres: list, cap: int,
                      ) -> tuple[tuple[int, int], ...]:
    """晶矿挑选纯函数:输入 [(color, Point, r)](色/半径仅排序消费,不进载荷),输出有序 (x, y) 点击列
    ——大晶矿优先(r 降序,稳定排序保持观察序),上界 = min(cap, ORE_CLICK_HARD_CAP)。
    ore_rewards 附着值禁读(实机为随机猜测);席满让路门归动作发出点,本函数不覆盖。
    """
    budget = max(0, min(int(cap), ORE_CLICK_HARD_CAP))
    ordered = sorted(spheres, key=lambda t: t[2], reverse=True)[:budget]
    return tuple((int(p.x), int(p.y)) for _c, p, _r in ordered)


@dataclass
class PrepObservation:
    """备战决策环观察载体:仅承载控制信号与识别元信息(观察链/op 内部消费,不进 gs、不进 session);
    策略器输入走状态容器域,本类已不是策略器输入。
    - shop_open:商店开着(观察链门参数);substate:认一遍的可读性标注(日志判读);
    - event_overlay:挡操作弹窗信号(返回主循环分发);reading:这一帧的全部读数(只做轻段时为空);
    - front_occupied/back_occupied:deployed_count 交叉核对轻字段,方法内即弃,不进 gs/session/report;back_occupied 在后排格数没认出来的帧是 None(没算,交叉核对不做),不是空集合。
    """
    substate: dict = field(default_factory=dict)  # 认一遍的可读性标注(日志判读用)
    shop_open: bool = False             # 商店开着(框架认出「货币战争-备战-开商店」画面;观察链门参数)
    # 挡操作的弹窗画面;检测到即交回主循环分支处理
    # (弹窗在场时部署动作会落空,空场出战直接掉血)
    event_overlay: str | None = None
    reading: PrepFrameReading | None = None   # 这一帧的全部读数(只做轻段时为空)
    #: 这一帧哪些域经观察写进了状态容器。[索引定义] 键 = 域,取 bench / front / back(前后排一起写,两个键同值);
    #: 取值时机 = 本帧写入口。没写进去的域(被门挡住、读成全空、合成特效窗内、没有对局上下文)是 False,状态里留着上一次的值。
    slots_written: dict[str, bool] = field(
        default_factory=lambda: {'bench': False, 'front': False, 'back': False})
