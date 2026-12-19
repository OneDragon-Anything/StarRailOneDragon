"""策划事件画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_planner_screen` 是识别的底层函数——画面 op(``CwScreenYinLang``,同目录
cw_screen_yinlang.py)的实机读链与画面观察器(``analyze_screen`` 在策划事件画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_planner_obs``(``read_planner_frame``);
本函数负责编排,和把读数写进状态容器。

选卡、确认是动作,留在画面 op 的决策节点。模拟后端下的读屏改道(``sim_or_live_observation``)也留在画面 op。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.planner import (
    CwScreenPlannerObs,
    report_screen_planner_obs,
)
from sr_od.application.currency_war.obs.cw_planner_obs import (
    CARD_AREAS,
    PLANNER_SCREEN,
    PlannerFrameReading,
    planner_card_point,
    read_planner_frame,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)
from sr_od.context.frame_source import frame_is_live

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.point import Point
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因,由本模块的观察器产生。
CARDS_UNARCHIVED_REASON: str = '策划事件的两张卡区域没建档，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``planner_extras_of`` 返回的键集)。
PLANNER_EXTRAS_DOC: dict[str, str] = {
    'options': '左右两张卡 list(slot 1 = 左卡,2 = 右卡),每项 {slot, text, cx, cy}:'
               'text = 卡上文字(卡上恒有字,没读到是 null);cx/cy = 点卡身下半部的坐标(1080p 像素,'
               '选中后再点「确认」生效;卡区域没建档时为 null)。一张卡都没读到是 null,不是空列表。',
}


@dataclass
class PlannerObservation:
    """策划事件一帧的观察载体:读数、点击点,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: PlannerFrameReading
    #: 上报用的载荷。卡区域没建档时是 ``None``。
    planner: CwScreenPlannerObs | None
    #: 两张卡点卡身的点,先左后右;某张卡区域没建档 = 对应位置 None。
    points: list[Point | None]

    @property
    def cards_missing(self) -> bool:
        """有卡区域没建档,这一帧读不了。"""
        return self.reading.missing_area is not None


def planner_extras_of(obs: PlannerObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 options=[{slot, text, cx, cy}])。
    空值两态:卡上文字没读到是 null;一张卡都没读到(卡区域没建档、文字没读出)options 是 null。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    options: list[dict] = []
    for slot_no, o in enumerate(obs.reading.options, 1):
        pt = obs.points[slot_no - 1] if slot_no - 1 < len(obs.points) else None
        if pt is not None:
            options.append(indexed_point_item(slot_no, pt.x, pt.y, text=(o.text or None)))
        else:
            options.append(indexed_item(slot_no, text=(o.text or None), cx=None, cy=None))
    return {'options': (options or None)}


def observe_planner_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> PlannerObservation:
    """从一张策划事件截图读出全部读数,并写进状态容器。

    画面 op 的实机读链与画面观察器(``analyze_screen`` 在策划事件画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在策划事件画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_planner_frame` 读左右两卡的文字;顺带解出两张卡点卡身的点。
    2. 上报:两张卡的区域都建档 → 交回载荷——``session`` 不为空时调 ``report_screen_planner_obs``:两卡文字写
       ``planner_opts``(恒写两卡,空桶照写)。任一张卡区域没建档 → 什么都不写,载荷为 None
       (画面 op 收到以后这一轮失败,交回主循环重新认画面——不拿兜底矩形静默降级)。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    写门 = 「有 session 就写」,容器取口 :func:`gs_of_ctx`(优先 ``ctx.cw_match.gs``,缺省时按 session
    惰性建旁表容器)。有 session 但 ``gs`` 没填的直构场景也会写(旁表容器);生产漏斗在装配口
    绑好 ``gs``,同一实例。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、点击点、上报用的载荷。卡区域没建档看 ``cards_missing``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_planner_frame(ctx, screen)
    planner: CwScreenPlannerObs | None = None
    if not reading.missing_area:
        planner = CwScreenPlannerObs(
            on_screen=True, options=list(reading.options), screen=screen)
        if session is not None:
            # ===== 上报:写语句只在这里 =====
            report_screen_planner_obs(gs_of_ctx(ctx, session), planner)
    return PlannerObservation(
        reading=reading, planner=planner,
        points=[planner_card_point(ctx, slot) for slot in range(1, len(CARD_AREAS) + 1)])


class PlannerObserver(CwScreenObserverBase[PlannerObservation]):
    """策划事件(``货币战争-银狼升星``)的观察器:调同一个底层函数。"""

    screen_name: str = PLANNER_SCREEN
    extras_doc: dict[str, str] = PLANNER_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> PlannerObservation:
        """调 :func:`observe_planner_screen` 一次,返回观察载体。"""
        return observe_planner_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: PlannerObservation) -> str | None:
        """卡区域没建档的那一帧没写;读数照样给 agent。"""
        return CARDS_UNARCHIVED_REASON if obs.cards_missing else None

    def extras_of(self, obs: PlannerObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return planner_extras_of(obs)
