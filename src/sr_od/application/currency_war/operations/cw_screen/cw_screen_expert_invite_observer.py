"""专家邀请函弹窗画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_expert_invite_screen` 是识别的底层函数——画面 op(``CwScreenExpertInvite``,同目录
cw_screen_expert_invite.py)与画面观察器(``analyze_screen`` 在专家邀请函弹窗上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_expert_invite_obs``(``read_expert_invite_frame``);
本函数负责编排,和把读数写进状态容器。

选卡是动作,留在画面 op 的决策节点;弹窗关没关的落地复查也留在画面 op(动作事实边界)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.expert_invite import (
    CwScreenExpertInviteObs,
    report_screen_expert_invite_obs,
)
from sr_od.application.currency_war.obs.cw_expert_invite_obs import (
    ExpertInviteFrameReading,
    read_expert_invite_frame,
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

#: 回执原因,一句,由本模块的观察器产生。
AREAS_UNARCHIVED_REASON: str = '专家邀请函的卡区域没建档，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``expert_invite_extras_of`` 返回的键集)。
EXPERT_INVITE_EXTRAS_DOC: dict[str, str] = {
    'cards': '四张卡 list(画面从左到右),每项 {slot, bond, cx, cy}:slot 为 1..4,'
             'bond = 羁绊名(名单里的规范名,无依据 = null),cx/cy = 点击坐标(1080p 像素,卡区域没建档 = null)。'
             '对应羁绊效果用 MCP cw_trait_lookup 查。',
    'cash_point': '「现金为王」的点击坐标 (x, y);区域没建档 = null。',
    'board': '上阵阵容的羁绊计数(羁绊名 → 人数),取自对局状态里的上阵行;没有对局 = 空表。',
}


@dataclass
class ExpertInviteObservation:
    """专家邀请函弹窗一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: ExpertInviteFrameReading
    #: 上报用的载荷。卡区或现金区没建档时是 ``None``。
    expert_invite: CwScreenExpertInviteObs | None
    #: 上阵阵容的羁绊计数(取自状态容器;没有对局上下文 = 空表)。
    board: dict[str, int]

    @property
    def areas_missing(self) -> bool:
        """卡区或现金区没建档,点击点产不出来。"""
        return self.reading.areas_missing


def expert_invite_extras_of(obs: ExpertInviteObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:四卡合并为 cards=[{slot, bond, cx, cy}]。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    r = obs.reading
    pts = r.card_points
    cards: list[dict] = []
    for slot_no, bond in enumerate(r.card_bonds, 1):
        pt = pts[slot_no - 1] if pts is not None and slot_no - 1 < len(pts) else None
        if pt is not None:
            cards.append(indexed_point_item(slot_no, pt[0], pt[1], bond=bond))
        else:
            cards.append(indexed_item(slot_no, bond=bond, cx=None, cy=None))
    return {
        'cards': cards,
        'cash_point': r.cash_point,
        'board': dict(obs.board),
    }


def observe_expert_invite_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> ExpertInviteObservation:
    """从一张专家邀请函弹窗截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在专家邀请函弹窗上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在专家邀请函弹窗上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_expert_invite_frame` 读这一帧的全部读数(四卡羁绊 + 点击点 + 现金点)。
       上阵阵容的羁绊计数不读画面,取自状态容器(按上阵行读时现算);没有对局上下文 = 空表
       (选卡走「现金为王」兜底,语义由调用方原样携带)。
    2. 上报:卡区或现金区没建档 → 什么都不写,交回失败(坐标缺失会让选卡点空)。区域齐全 →
       交回载荷——``session`` 不为空时调 ``report_screen_expert_invite_obs``:四字段
       (card_bonds / board / card_points / cash_point)同门一并写 ``expert_invite``。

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
        观察载体:读数、上报用的载荷、阵容羁绊计数。区域没建档看 ``areas_missing``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_expert_invite_frame(ctx, screen)
    board: dict[str, int] = {}
    if session is not None:
        board = dict(gs_of_ctx(ctx, session).board.value)
    obs = ExpertInviteObservation(reading=reading, expert_invite=None, board=board)
    if obs.areas_missing:
        log.warning('[cw][expert-invite] 专家邀请函观察失败,本帧不写状态: '
                    'card_points=%s cash_point=%s', reading.card_points, reading.cash_point)
        return obs
    obs.expert_invite = CwScreenExpertInviteObs(
        on_screen=True, card_bonds=list(reading.card_bonds), board=board,
        card_points=list(reading.card_points or []),
        cash_point=reading.cash_point, screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_expert_invite_obs(gs_of_ctx(ctx, session), obs.expert_invite)
    return obs


class ExpertInviteObserver(CwScreenObserverBase[ExpertInviteObservation]):
    """专家邀请函弹窗(``货币战争-备战-专家邀请函``)的观察器:调同一个底层函数。"""

    screen_name: str = '货币战争-备战-专家邀请函'
    extras_doc: dict[str, str] = EXPERT_INVITE_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> ExpertInviteObservation:
        """调 :func:`observe_expert_invite_screen` 一次,返回观察载体。"""
        return observe_expert_invite_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: ExpertInviteObservation) -> str | None:
        """卡区或现金区没建档的那一帧没写;读数照样给 agent。"""
        if obs.areas_missing:
            return AREAS_UNARCHIVED_REASON
        return None

    def extras_of(self, obs: ExpertInviteObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return expert_invite_extras_of(obs)
