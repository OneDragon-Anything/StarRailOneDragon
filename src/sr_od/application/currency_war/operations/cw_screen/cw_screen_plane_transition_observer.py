"""位面过渡画面的观察函数与画面观察器:从一张截图读出节点行,拼成链值,写进状态容器。

模块级函数 :func:`observe_plane_transition_screen` 是识别的底层函数——画面 op(``CwScreenPlaneTransition``,同目录
cw_screen_plane_transition.py)的实机读链与画面观察器(``analyze_screen`` 在位面过渡画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_plane_transition_obs``(``read_plane_transition_frame``
+ ``build_transition_chain``);本函数负责编排,和把链值写进状态容器。

点空白推进是动作,留在画面 op 的决策节点。模拟后端下的读屏改道(``sim_or_live_observation``)也留在画面 op。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.plane_transition import (
    CwScreenPlaneTransitionObs,
    report_screen_plane_transition_obs,
)
from sr_od.application.currency_war.obs.cw_plane_transition_obs import (
    PLANE_TRANSITION_SCREEN,
    PlaneTransitionFrameReading,
    build_transition_chain,
    read_plane_transition_frame,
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

#: 回执原因,由本模块的观察器产生。
CHAIN_UNREAD_REASON: str = '没读出底部节点行(或判不出它属于哪个位面)，本帧没写'

#: 给 agent 看的字段说明(键集 = ``plane_transition_extras_of`` 返回的键集)。
PLANE_TRANSITION_EXTRAS_DOC: dict[str, str] = {
    'chain': '底部节点行读出的节点类型链 {plane, seq}:plane = 这条链属于哪个位面;seq 按轮次从左到右,'
             '每格 {token, channel, hu_dist}——token = 节点类型(battle / supply / encounter / reward / boss,'
             'null = 这一格没认出来),channel = 怎么认出来的(hu = 形状匹配 / sift = 首领头像匹配 / '
             'none = 没认出来),hu_dist = 匹配距离。没读出来 = null。',
    'continue_point': '点一下就能推进的空白处坐标 (x, y)(1080p 像素);区域没建档 = null。',
}


@dataclass
class PlaneTransitionObservation:
    """位面过渡一帧的观察载体:读数、上报用的载荷。"""

    #: 这一帧的读数(节点行 + 推进点)。
    reading: PlaneTransitionFrameReading
    #: 上报用的载荷。链值读不出时也在(链为空)——画面 op 靠它拿链值。
    transition: CwScreenPlaneTransitionObs

    @property
    def chain_unread(self) -> bool:
        """链值缺位:节点行没读出来,或读出来了但判不出属于哪个位面。"""
        return self.transition.chain is None


def plane_transition_extras_of(obs: PlaneTransitionObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    chain = obs.transition.chain
    return {
        'chain': None if chain is None else {
            'plane': chain.plane,
            'seq': [{'token': c.token, 'channel': c.channel, 'hu_dist': c.hu_dist}
                    for c in chain.seq],
        },
        'continue_point': obs.reading.continue_point,
    }


def observe_plane_transition_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> PlaneTransitionObservation:
    """从一张位面过渡截图读出节点行,拼成链值,写进状态容器。

    画面 op 的实机读链与画面观察器(``analyze_screen`` 在位面过渡画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在位面过渡画面上的那一帧:本函数不判画面、不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_plane_transition_frame` 读节点行、取推进点。
    2. 链值 + 上报(有对局上下文才做):调 :func:`build_transition_chain` 按状态容器里的位面归属把节点行
       拼成链值;读到链值 → 调 ``report_screen_plane_transition_obs`` 写 ``node_path``(开局过渡屏另写
       ``node_path_baseline``,防御逐位在 report 内)。节点行读不出 / 位面归属判不出 → 链值缺位,
       什么都不写,载荷照样交回(链为空)。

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
        观察载体:读数、上报用的载荷。链值缺位看 ``chain_unread``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_plane_transition_frame(ctx, screen)
    gs = gs_of_ctx(ctx, session) if session is not None else None
    chain = build_transition_chain(gs, reading.node_slots)
    transition = CwScreenPlaneTransitionObs(on_screen=True, chain=chain, screen=screen)
    if gs is not None and chain is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_plane_transition_obs(gs, transition)
    return PlaneTransitionObservation(reading=reading, transition=transition)


class PlaneTransitionObserver(CwScreenObserverBase[PlaneTransitionObservation]):
    """位面过渡(``货币战争-位面过渡``)的观察器:调同一个底层函数。"""

    screen_name: str = PLANE_TRANSITION_SCREEN
    extras_doc: dict[str, str] = PLANE_TRANSITION_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> PlaneTransitionObservation:
        """调 :func:`observe_plane_transition_screen` 一次,返回观察载体。"""
        return observe_plane_transition_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: PlaneTransitionObservation) -> str | None:
        """链值缺位的那一帧没写;读数照样给 agent。"""
        return CHAIN_UNREAD_REASON if obs.chain_unread else None

    def extras_of(self, obs: PlaneTransitionObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return plane_transition_extras_of(obs)
