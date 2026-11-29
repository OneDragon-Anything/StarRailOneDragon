"""选择伙伴画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_partner_screen` 是识别的底层函数——画面 op(``CwScreenPartner``,同目录
cw_screen_partner.py)与画面观察器(``analyze_screen`` 在选择伙伴画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_partner_obs``(``read_partner_frame``);
本函数负责编排,和把读数写进状态容器。

点卡、确认是动作,留在画面 op 的决策节点。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.application.currency_war.kernel.cw_events import PartnerOption
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.partner import (
    CwScreenPartnerObs,
    report_screen_partner_obs,
)
from sr_od.application.currency_war.obs.cw_partner_obs import (
    PARTNER_SCREEN,
    PartnerFrameReading,
    candidate_click_point,
    read_partner_frame,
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

#: 「请选择强化角色」提示的建档区域;它在场 = 还没有选中任何卡(确认钮是灰的)。
A_UNSELECTED_HINT: str = '提示-请选择强化角色'

#: 回执原因,由本模块的观察器产生。
OPTIONS_UNREAD_REASON: str = '没读到选择伙伴的候选卡，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``partner_extras_of`` 返回的键集)。
PARTNER_EXTRAS_DOC: dict[str, str] = {
    'options': '候选卡,画面从左到右,每张 {idx, char_id, label}:label = 卡上标签的文字(流派名,如「护盾」);'
               'char_id = 卡上角色认出来的名字,没认出来时就是 label。没读到 = 空表。',
    'option_points': '各卡的点击坐标 (x, y),与 options 同序等长(1080p 像素);点卡身 = 选中,再点「确认选择」'
                     '才生效。卡区没建档时对应位置是 null。',
    'unselected_hint': '画面上有「请选择强化角色」提示 = true,即还没有选中任何卡(确认钮是灰的)。',
}


@dataclass
class PartnerObservation:
    """选择伙伴一帧的观察载体:读数、点击点,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: PartnerFrameReading
    #: 上报用的载荷。候选读缺时也在(选项为空)——画面 op 靠「选项为空」显式失败、不盲点。
    partner: CwScreenPartnerObs
    #: 各候选卡身的点击点,与候选同序等长;卡区没建档 = 每项 None。
    points: list[Point | None]
    #: 「请选择强化角色」提示在不在场。
    unselected_hint: bool

    @property
    def options_unread(self) -> bool:
        """一张候选卡都没读到。"""
        return not self.reading.candidates


def partner_extras_of(obs: PartnerObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    return {
        'options': [{'idx': i, 'char_id': cid, 'label': name}
                    for i, (cid, (name, _cx, _cy)) in enumerate(
                        zip(obs.reading.char_ids, obs.reading.candidates, strict=True))],
        'option_points': [None if pt is None else (pt.x, pt.y) for pt in obs.points],
        'unselected_hint': obs.unselected_hint,
    }


def observe_partner_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> PartnerObservation:
    """从一张选择伙伴截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen` 在选择伙伴画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在选择伙伴画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_partner_frame` 读候选和各候选的角色名;顺带解出各卡身的点击点、
       看「请选择强化角色」提示在不在。
    2. 上报:读到候选 → 交回载荷——``session`` 不为空时调 ``report_screen_partner_obs``:候选写
       ``partner_opts``。一张都没读到 → 什么都不写,载荷照样交回但选项为空(画面 op 收到以后
       这一轮失败,交回主循环重新认画面——不盲点)。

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
        观察载体:读数、点击点、上报用的载荷。候选读缺看 ``options_unread``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_partner_frame(ctx, screen)
    partner = CwScreenPartnerObs(
        on_screen=True,
        options=[PartnerOption(idx=i, char_id=n) for i, n in enumerate(reading.char_ids)],
        screen=screen)
    if session is not None and partner.options:
        # ===== 上报:写语句只在这里 =====
        report_screen_partner_obs(gs_of_ctx(ctx, session), partner)
    return PartnerObservation(
        reading=reading, partner=partner,
        points=[candidate_click_point(ctx, cand) for cand in reading.candidates],
        unselected_hint=screen_utils.find_area(
            ctx, screen, PARTNER_SCREEN, A_UNSELECTED_HINT,
            crop_first=False) == FindAreaResultEnum.TRUE,
    )


class PartnerObserver(CwScreenObserverBase[PartnerObservation]):
    """选择伙伴(``货币战争-列车同行``)的观察器:调同一个底层函数。"""

    screen_name: str = PARTNER_SCREEN
    extras_doc: dict[str, str] = PARTNER_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> PartnerObservation:
        """调 :func:`observe_partner_screen` 一次,返回观察载体。"""
        return observe_partner_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: PartnerObservation) -> str | None:
        """候选读缺的那一帧没写;读数照样给 agent。"""
        return OPTIONS_UNREAD_REASON if obs.options_unread else None

    def extras_of(self, obs: PartnerObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return partner_extras_of(obs)
