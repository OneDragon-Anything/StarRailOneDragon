"""备战-奇遇介绍浮层画面的观察函数与画面观察器:从一张截图读出本局奇遇信息,交给 agent。

模块级函数 :func:`observe_adventure_intro_screen` 是识别的底层函数——MCP 的画面观察器
(``analyze_screen`` 在备战-奇遇介绍浮层上的入口)调它一次:认一遍
(``read_adventure_intro_frame``:伙伴名 + 气泡说明 + 具体效果原文)。
它不写对局状态:状态容器里没有奇遇介绍的字段,回执照实说「没写」并带原因。
bot 处理这个浮层时只点空白关掉,不读文字。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.obs.cw_adventure_intro_obs import (
    ADVENTURE_INTRO_SCREEN,
    read_adventure_intro_frame,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.obs.cw_adventure_intro_obs import (
        AdventureIntroFrameReading,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因,一句,由本模块的观察器产生。
NOT_IN_STATE_REASON: str = '奇遇介绍的读数不写进对局状态，看读数就行'

#: 给 agent 看的字段说明(键集 = ``adventure_intro_extras_of`` 返回的键集)。
ADVENTURE_INTRO_EXTRAS_DOC: dict[str, str] = {
    'partner_name': '奇遇伙伴名 str(左下黑底名牌,如「杨叔」「绷带猫」),文字识别的原名;读不到是 null。',
    'bubble': '伙伴说明气泡文字 str(上方白底气泡,如「杨叔准备好了机械支援计划。」);读不到是 null。',
    'description': '「本局奇遇」下方的本局具体效果原文 str(多行按阅读顺序拼成一整段);读不到是 null。',
}


@dataclass
class AdventureIntroObservation:
    """备战-奇遇介绍浮层一帧的观察载体:读数。"""

    #: 这一帧的全部读数。
    reading: AdventureIntroFrameReading


def adventure_intro_extras_of(obs: AdventureIntroObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:伙伴名、气泡说明、具体效果原文。"""
    r = obs.reading
    return {
        'partner_name': r.partner_name,
        'bubble': r.bubble,
        'description': r.description,
    }


def observe_adventure_intro_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> AdventureIntroObservation:
    """从一张备战-奇遇介绍截图读出全部读数。不写对局状态。

    MCP 的画面观察器(``analyze_screen`` 在备战-奇遇介绍浮层上的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。

    它只做一步:认一遍(:func:`read_adventure_intro_frame`)。对局状态里没有奇遇介绍的字段,
    ``session`` 给不给都不写。读区没建档时对应字段留 ``None``,记一条告警。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;这里不用它,留着是为了和其他画面的底层函数同一个样子。

    Returns:
        观察载体:读数。
    """
    reading = read_adventure_intro_frame(ctx, screen)
    if reading.areas_missing:
        log.warning('[cw][adventure-intro] 奇遇介绍的读区没建档,这一帧读不到它们: %s',
                    reading.areas_missing)
    return AdventureIntroObservation(reading=reading)


class AdventureIntroObserver(CwScreenObserverBase[AdventureIntroObservation]):
    """备战-奇遇介绍浮层(``货币战争-备战-奇遇介绍``)的观察器:调底层函数,不写状态。"""

    screen_name: str = ADVENTURE_INTRO_SCREEN
    extras_doc: dict[str, str] = ADVENTURE_INTRO_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> AdventureIntroObservation:
        """调 :func:`observe_adventure_intro_screen` 一次,返回观察载体。"""
        return observe_adventure_intro_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: AdventureIntroObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return NOT_IN_STATE_REASON

    def extras_of(self, obs: AdventureIntroObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return adventure_intro_extras_of(obs)
