"""BOSS 简报画面的观察函数与画面观察器:认下这一帧,并写进状态容器。

模块级函数 :func:`observe_boss_briefing_screen` 是识别的底层函数——画面 op(``CwScreenBossBriefing``,同目录
cw_screen_boss_briefing.py)的实机读链与画面观察器(``analyze_screen`` 在 BOSS 简报画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。

这个画面不读内容:横幅在画面上这件事本身就是要上报的全部。上报做两件事——把这个节点直定成首领节点
(简报画面是首领类型的权威来源),再顺带跑一次首领节点的环境条件发放检查。
点空白推进是动作,留在画面 op 的决策节点。模拟后端下的读屏改道(``sim_or_live_observation``)也留在画面 op。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_env_grants import (
    check_env_boss_grants,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    SCREEN_BOSS_BRIEFING,
    ChannelSig,
    gs_of_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect
from sr_od.application.currency_war.kernel.cw_screen_report.boss_briefing import (
    CwScreenBossBriefingObs,
    report_screen_boss_briefing_obs,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)
from sr_od.context.frame_source import frame_is_live

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: BOSS 简报画面名(取状态容器模块的常量;画面档 = assets/game_data/screen_info/currency_war_boss_briefing.yml)。
BOSS_BRIEFING_SCREEN: str = SCREEN_BOSS_BRIEFING
#: 点一下就能推进横幅的空白区域。
A_BLANK: str = '区域-空白点击'

#: 给 agent 看的字段说明(键集 = ``boss_briefing_extras_of`` 返回的键集)。
BOSS_BRIEFING_EXTRAS_DOC: dict[str, str] = {
    'continue_point': '点一下就能推进横幅的空白处坐标 (x, y)(1080p 像素);区域没建档 = null。',
}


@dataclass
class BossBriefingObservation:
    """BOSS 简报一帧的观察载体:上报用的载荷,和推进点。"""

    #: 上报用的载荷。
    briefing: CwScreenBossBriefingObs
    #: 「区域-空白点击」的中心;区域没建档 = None。
    continue_point: tuple[int, int] | None


def boss_briefing_extras_of(obs: BossBriefingObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    return {'continue_point': obs.continue_point}


def _trigger_boss_grants(gs: GameState) -> None:
    """首领节点条件发放的触发(条件单一源 = kernel ``check_env_boss_grants``)。

    「进入首领节点」的真值生产点就是这一屏(节点位置已被结算确认推进到首领节点,和上面的类型直定同一个目标);
    模拟后端那一半在它自己的节点窗收尾里做,两边互斥、不会重复发。观测面不阻塞对局:发放检查出错只记告警。
    ``rng=None`` = 由被调方自己掷随机数。
    """
    try:
        check_env_boss_grants(
            gs, node_pos=gs.node_hist_pos, rng=None,
            sig=ChannelSig(family='logic_hook',
                           actor='CwScreenBossBriefing',
                           group_id='boss-briefing:env-grant'))
    except Exception as e:  # noqa: BLE001  观测面不阻塞对局
        log.warning('[cw-flow-boss] 首领节点环境发放触发失败(不阻塞): %s', e)


def observe_boss_briefing_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> BossBriefingObservation:
    """认下一张 BOSS 简报截图,并写进状态容器。

    画面 op 的实机读链与画面观察器(``analyze_screen`` 在 BOSS 简报画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在 BOSS 简报画面上的那一帧:本函数不判画面、不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:这个画面没有要读的内容,只记下推进点(「区域-空白点击」的中心)。
    2. 上报:``session`` 不为空时调 ``report_screen_boss_briefing_obs``(把这个节点直定成首领节点),
       再调 :func:`_trigger_boss_grants` 跑首领节点的环境条件发放检查。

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
        观察载体:上报用的载荷、推进点。
    """
    if session is not None and not frame_is_live():
        session = None
    briefing = CwScreenBossBriefingObs(on_screen=True, screen=screen)
    if session is not None:
        gs = gs_of_ctx(ctx, session)
        # ===== 上报:写语句只在这里 =====
        report_screen_boss_briefing_obs(gs, briefing)
        _trigger_boss_grants(gs)
    rect = _area_rect(ctx, A_BLANK, BOSS_BRIEFING_SCREEN)
    return BossBriefingObservation(
        briefing=briefing,
        continue_point=None if rect is None else (rect.center.x, rect.center.y))


class BossBriefingObserver(CwScreenObserverBase[BossBriefingObservation]):
    """BOSS 简报(``货币战争-BOSS简报``)的观察器:调同一个底层函数。"""

    screen_name: str = BOSS_BRIEFING_SCREEN
    extras_doc: dict[str, str] = BOSS_BRIEFING_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> BossBriefingObservation:
        """调 :func:`observe_boss_briefing_screen` 一次,返回观察载体。"""
        return observe_boss_briefing_screen(ctx, image, session=session)

    def extras_of(self, obs: BossBriefingObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return boss_briefing_extras_of(obs)
