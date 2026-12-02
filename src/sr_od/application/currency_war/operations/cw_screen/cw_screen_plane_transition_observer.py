"""位面过渡画面的观察函数与画面观察器:从一张截图读出底部节点行,拼成节点序列,写进状态容器。

模块级函数 :func:`observe_plane_transition_screen` 是识别的底层函数——画面 op(``CwScreenPlaneTransition``,同目录
cw_screen_plane_transition.py)的实机读链与画面观察器(``analyze_screen`` 在位面过渡画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_plane_transition_obs``(``read_plane_transition_frame``
+ ``build_transition_chain``);本函数负责编排,和把节点序列写进状态容器。

点空白推进是动作,留在画面 op 的决策节点。模拟后端下的读屏改道(``sim_or_live_observation``)也留在画面 op。
"""
from __future__ import annotations

import time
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

    from sr_od.application.currency_war.kernel.cw_game_state import NodeChain
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因,由本模块的观察器产生。
CHAIN_UNREAD_REASON: str = '没读出底部节点行(或看不出金色圆盘是哪个位面)，本帧没写'

#: 节点台账里这一处的来源名(和备战顶部的 'prep_row'、位面详情的 'plane_detail' 并列)。
LEDGER_SOURCE: str = 'transition_row'

#: 给 agent 看的字段说明(键集 = ``plane_transition_extras_of`` 返回的键集)。
PLANE_TRANSITION_EXTRAS_DOC: dict[str, str] = {
    'plane': '金色圆盘是哪个位面(1 / 2 / 3),底部那一行就是它的节点;看不出 = null。',
    'nodes': '底部节点行 list,从左到右,每格 {slot, cx, cy, passed, icon, score, boss}:slot 从 1 数,'
             '= 该位面第 slot 轮;cx, cy = 圆心坐标 (1080p);passed = 走过了(图标变灰);icon = 没走过的格子'
             '认出的图标名(battle 战斗 / supply 补给 / encounter 遭遇 / reward 奖励 / tea_break 幕后茶歇;'
             'diamond 等四种的游戏内名字没有核实,按图标的样子叫),走过或没认出 = null;score = 图标匹配分'
             '(0 到 1);boss = 最右一格首领头像比对命中的首领名,没命中 = null。一行都没读出 = []。',
    'chain': '写进对局状态的节点序列 {plane, seq}:plane = 位面号;seq 从左到右,每格 {token, channel, icon_dist, boss_good}——'
             'token = 节点类型(battle / supply / encounter / reward / boss,null = 走过了、没认出来,'
             '或者认出的是这五种以外的图标,比如幕后茶歇、菱形),'
             'channel = 怎么认出来的(icon = 图标匹配 / sift = 首领头像匹配 / dim = 走过了 / none = 没认出来),'
             'icon_dist = 图标匹配距离(1 − 匹配分,0 到 1,越小越像;图标认出来的格子才有,其余 null);'
             'boss_good = 首领头像比对时对上的特征点个数(首领头像认出来的那一格才有,其余 null)。没写 = null。',
    'continue_point': '点一下就能推进的空白处坐标 (x, y)(1080p 像素);区域没建档 = null。',
}


@dataclass
class PlaneTransitionObservation:
    """位面过渡一帧的观察载体:读数、上报用的载荷。"""

    #: 这一帧的读数(位面号 + 节点行 + 推进点)。
    reading: PlaneTransitionFrameReading
    #: 上报用的载荷。节点序列读不出时也在(链为空)——画面 op 靠它拿链值。
    transition: CwScreenPlaneTransitionObs

    @property
    def chain_unread(self) -> bool:
        """节点序列缺位:一行都没读到,或看不出金色圆盘是哪个位面。"""
        return self.transition.chain is None


def plane_transition_extras_of(obs: PlaneTransitionObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(nodes 出口 1 基 slot)。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

    chain = obs.transition.chain
    return {
        'plane': obs.reading.plane,
        'nodes': [
            indexed_point_item(
                n.idx + 1, n.cx, n.cy,
                passed=n.passed,
                icon=n.icon,
                score=None if n.score is None else round(n.score, 3),
                boss=n.boss,
            )
            for n in obs.reading.nodes],
        'chain': None if chain is None else {
            'plane': chain.plane,
            'seq': [{'token': c.token, 'channel': c.channel,
                     'icon_dist': c.icon_dist, 'boss_good': c.boss_good}
                    for c in chain.seq],
        },
        'continue_point': obs.reading.continue_point,
    }


def _write_ledger(session: StrategySession, chain: NodeChain) -> None:
    """节点序列按位合并进节点台账(来源 transition_row)。

    和备战顶部那一处的台账写入同一个守卫:投资环境变异窗内不写(选完环境到节点行重读之间,节点行
    正在合法变化)。走过的格子、没认出的格子是 None,合并时不动旧值。
    """
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        get_node_ledger,
        ledger_update_plane,
    )
    ledger = get_node_ledger(session)
    if ledger is None or ledger.env_grace_until > time.monotonic():
        return
    ledger_update_plane(session, chain.plane, [c.token for c in chain.seq], LEDGER_SOURCE)


def observe_plane_transition_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> PlaneTransitionObservation:
    """从一张位面过渡截图读出底部节点行,拼成节点序列,写进状态容器。

    画面 op 的实机读链与画面观察器(``analyze_screen`` 在位面过渡画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在位面过渡画面上的那一帧:本函数不判画面、不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_plane_transition_frame` 读位面号、节点行、推进点。
    2. 节点序列 + 上报(有对局上下文才做):调 :func:`build_transition_chain` 把读数拼成节点序列;
       序列在 → 调 ``report_screen_plane_transition_obs`` 写 ``node_path``(开局的第一次另写
       ``node_path_baseline``,防御逐位在 report 内),再按位合并进节点台账。
       一行都没读到 / 看不出是哪个位面 → 序列缺位,什么都不写,载荷照样交回(链为空)。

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
        观察载体:读数、上报用的载荷。节点序列缺位看 ``chain_unread``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_plane_transition_frame(ctx, screen)
    gs = gs_of_ctx(ctx, session) if session is not None else None
    chain = build_transition_chain(reading) if gs is not None else None
    transition = CwScreenPlaneTransitionObs(on_screen=True, chain=chain, screen=screen)
    if gs is not None and chain is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_plane_transition_obs(gs, transition)
        _write_ledger(session, chain)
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
        """节点序列缺位的那一帧没写;读数照样给 agent。"""
        return CHAIN_UNREAD_REASON if obs.chain_unread else None

    def extras_of(self, obs: PlaneTransitionObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return plane_transition_extras_of(obs)
