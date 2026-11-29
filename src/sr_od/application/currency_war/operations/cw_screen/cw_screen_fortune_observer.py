"""命运卜者强化画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_fortune_screen` 是识别的底层函数——画面 op(``CwScreenFortune``,同目录
cw_screen_fortune.py)与画面观察器(``analyze_screen`` 在命运卜者强化画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_fortune_obs``(``read_fortune_frame``);
本函数负责编排,和把读数写进状态容器。

选卡、确认是动作,留在画面 op 的决策节点。这个画面没有观察失败态:三张卡恒在,哪张卡的字没读到就是空字符串,
照样上报(选哪张由策略器定)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.fortune import (
    CwScreenFortuneObs,
    report_screen_fortune_obs,
)
from sr_od.application.currency_war.obs.cw_fortune_obs import (
    FORTUNE_SCREEN,
    FortuneFrameReading,
    read_fortune_frame,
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

#: 给 agent 看的字段说明(键集 = ``fortune_extras_of`` 返回的键集)。
FORTUNE_EXTRAS_DOC: dict[str, str] = {
    'options': '三张卡的文字,画面从左到右;卡上的字没读到 = 空字符串。',
    'option_points': '三张卡的点击坐标 (x, y),与 options 同序等长(1080p 像素);'
                     '点卡身下半部 = 选中,再点「确认选择」才生效。',
}


@dataclass
class FortuneObservation:
    """命运卜者强化一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: FortuneFrameReading
    #: 上报用的载荷。
    fortune: CwScreenFortuneObs


def fortune_extras_of(obs: FortuneObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    return {
        'options': list(obs.reading.options),
        'option_points': list(obs.reading.option_points),
    }


def observe_fortune_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> FortuneObservation:
    """从一张命运卜者强化截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在命运卜者强化画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在命运卜者强化画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_fortune_frame` 读三张卡的文字和点击点。
    2. 上报:交回载荷——``session`` 不为空时调 ``report_screen_fortune_obs``:卡上文字写 ``fortune_opts``、
       点击点写 ``fortune_opts_xy``(同门同写;选卡动作从这里取坐标)。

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
    reading = read_fortune_frame(ctx, screen)
    fortune = CwScreenFortuneObs(
        on_screen=True, options=list(reading.options),
        option_points=list(reading.option_points), screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_fortune_obs(gs_of_ctx(ctx, session), fortune)
    return FortuneObservation(reading=reading, fortune=fortune)


class FortuneObserver(CwScreenObserverBase[FortuneObservation]):
    """命运卜者强化(``货币战争-命运卜者强化``)的观察器:调同一个底层函数。"""

    screen_name: str = FORTUNE_SCREEN
    extras_doc: dict[str, str] = FORTUNE_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> FortuneObservation:
        """调 :func:`observe_fortune_screen` 一次,返回观察载体。"""
        return observe_fortune_screen(ctx, image, session=session)

    def extras_of(self, obs: FortuneObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return fortune_extras_of(obs)
