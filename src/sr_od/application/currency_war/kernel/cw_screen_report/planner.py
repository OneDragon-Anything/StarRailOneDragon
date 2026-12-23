"""骇入策划屏观察契约与上报(kernel 纯数据;权威版本 =
docs/develop/sr_od/application/currency_war/screens/op-layer.md)。

观察面 = 左右两卡 OCR 桶 join(一帧一次读)。
report 摄入点 = operations/cw_screen/cw_screen_yinlang_observer.py 的 ``observe_planner_screen``
(画面 op 与画面观察器都调它);适用范围边界:本屏无 chosen 写端,
零动作事实面。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_events import PlannerOption
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _validate_sig,
)


@dataclass
class CwScreenPlannerObs:
    """骇入策划屏观察结果(摄入口 = :func:`report_screen_planner_obs`)。

    [索引定义] ``options`` 恒两元素;列表序对应 1 基 ``PlannerOption.slot`` = 画面
    物理卡位(1 = 左卡 / 2 = 右卡,对应 ``options[slot - 1]``,与点卡 area 同坐标系,恒稳);
    取值时机 = 入口帧 OCR 桶 join 快照。
    """

    on_screen: bool = False
    options: list[PlannerOption] = field(default_factory=list)
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_planner_obs(gs: GameState, obs: CwScreenPlannerObs, *,
                              sig: ChannelSig | None = None) -> None:
    """骇入策划屏观察上报:两卡选项写 ``planner_opts``。

    写点定位 = cw_screen_yinlang_observer.py 的 ``observe_planner_screen``
    (画面 op 与画面观察器都调它;卡区域没建档的那一帧底层函数不调本口。
    恒写两卡 OCR 桶,无空门直写——空桶照写)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenYinLang', mode='compute')
    _validate_sig(sig, ('logic_action',))
    gs.write_logic(gs.planner_opts, list(obs.options),
                   produced_by='CwScreenYinLang', sig=sig)
