"""祈愿试炼画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_wish_trial_screen` 是识别的底层函数——画面 op(``CwScreenWishTrial``,同目录
cw_screen_wish_trial.py)与画面观察器(``analyze_screen`` 在祈愿试炼画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_wish_trial_obs``(``read_wish_trial_frame``);
本函数负责编排,和把读数写进状态容器。

选卡是动作,留在画面 op 的决策节点;浮层关没关的落地复查也留在画面 op(动作事实边界)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.wish_trial import (
    CwScreenWishTrialObs,
    report_screen_wish_trial_obs,
)
from sr_od.application.currency_war.obs.cw_wish_trial_obs import (
    WishTrialFrameReading,
    read_wish_trial_frame,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)
from sr_od.context.frame_source import frame_is_live

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 给 agent 看的字段说明(键集 = ``wish_trial_extras_of`` 返回的键集)。
WISH_TRIAL_EXTRAS_DOC: dict[str, str] = {
    'options': '各卡的目标文字(游戏原文,随节点变、没有标准名单),画面从左到右;固定三槽,'
               '该槽没卡 / 没读到文字 = 空串。',
    'option_points': '各卡的点击坐标 (x, y),与 options 同序等长(1080p 像素;固定几何)。',
}


@dataclass
class WishTrialObservation:
    """祈愿试炼一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: WishTrialFrameReading
    #: 上报用的载荷。恒在——这个画面没有观察失败态(空桶照样上报,「读到空」由决策侧处理)。
    wish_trial: CwScreenWishTrialObs


def wish_trial_extras_of(reading: WishTrialFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:目标文字原样给(不纠名),点击点与文字同源同帧。"""
    return {
        'options': list(reading.options),
        'option_points': list(reading.points),
    }


def observe_wish_trial_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> WishTrialObservation:
    """从一张祈愿试炼截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在祈愿试炼画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在祈愿试炼画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_wish_trial_frame` 读这一帧的全部读数(各卡目标文字 + 点击点)。
    2. 上报:没有观察失败态——空桶照样上报(「读到空」与「没这张卡」同判,由决策侧按候选空处理)。
       ``session`` 不为空时调 ``report_screen_wish_trial_obs``:目标文字写 ``wish_trial_opts``、
       点击点写 ``wish_trial_opts_xy``(同门同写;选卡动作从这里取坐标,是坐标单一真相源)。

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
        观察载体:读数、上报用的载荷。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_wish_trial_frame(ctx, screen)
    payload = CwScreenWishTrialObs(
        on_screen=True, options=list(reading.options),
        option_points=list(reading.points), screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_wish_trial_obs(gs_of_ctx(ctx, session), payload)
    return WishTrialObservation(reading=reading, wish_trial=payload)


class WishTrialObserver(CwScreenObserverBase[WishTrialObservation]):
    """祈愿试炼(``货币战争-祈愿试炼``)的观察器:调同一个底层函数。"""

    screen_name: str = '货币战争-祈愿试炼'
    extras_doc: dict[str, str] = WISH_TRIAL_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> WishTrialObservation:
        """调 :func:`observe_wish_trial_screen` 一次,返回观察载体。"""
        return observe_wish_trial_screen(ctx, image, session=session)

    def extras_of(self, obs: WishTrialObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return wish_trial_extras_of(obs.reading)
