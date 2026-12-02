"""星徽秘典弹窗画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_bookcard_screen` 是识别的底层函数——画面 op(``CwScreenBookcard``,同目录
cw_screen_bookcard.py)与画面观察器(``analyze_screen`` 在星徽秘典弹窗上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_bookcard_obs``(``read_bookcard_frame``);
本函数负责编排,和把读数写进状态容器。

选卡是动作,留在画面 op 的决策节点;弹窗关没关的落地复查也留在画面 op(动作事实边界)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.bookcard import (
    CwScreenBookcardObs,
    report_screen_bookcard_obs,
)
from sr_od.application.currency_war.obs.cw_bookcard_obs import (
    BookcardFrameReading,
    read_bookcard_frame,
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

#: 回执原因,三句,都由本模块的观察器产生。
CARDS_UNREAD_REASON: str = '没读到星徽卡的阵营名，本帧的状态不可用'
FACTIONS_UNLISTED_REASON: str = '卡上的阵营名对不上羁绊名单，本帧的状态不可用'
CARDS_UNARCHIVED_REASON: str = '星徽卡的区域没建档，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``bookcard_extras_of`` 返回的键集)。
BOOKCARD_EXTRAS_DOC: dict[str, str] = {
    'options': '四张星徽卡 list,画面从左到右,每项 {slot, text, cx, cy}:slot 从 1 数,'
               'text = 阵营名(羁绊名单里的规范名),cx/cy = 点击坐标(1080p 像素;星徽卡区域没建档时为 null)。'
               '纠不回名单 / 一张都没读到 = []。对应羁绊效果用 MCP cw_trait_lookup 查。',
}


@dataclass
class BookcardObservation:
    """星徽秘典弹窗一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: BookcardFrameReading
    #: 上报用的载荷。一张卡都没读到 / 纠不回名单 / 星徽卡区域没建档时是 ``None``。
    bookcard: CwScreenBookcardObs | None

    @property
    def cards_unread(self) -> bool:
        """一张卡都没读到(全屏 OCR 没找到任何「X星徽」)。"""
        return not self.reading.raw_cards

    @property
    def factions_unlisted(self) -> bool:
        """读到了卡,但有一张纠不回名单 / 多张归到同一个名字。"""
        return self.reading.standardize_failed

    @property
    def cards_missing(self) -> bool:
        """星徽卡区域没建档,点击点产不出来。"""
        return self.reading.cards_missing


def bookcard_extras_of(reading: BookcardFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:合并为 options=[{slot, text, cx, cy}]。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    pts = reading.points
    options: list[dict] = []
    for slot_no, c in enumerate(reading.cards, 1):
        pt = pts[slot_no - 1] if pts is not None and slot_no - 1 < len(pts) else None
        if pt is not None:
            options.append(indexed_point_item(slot_no, pt[0], pt[1], text=c[0]))
        else:
            options.append(indexed_item(slot_no, text=c[0], cx=None, cy=None))
    return {'options': options}


def observe_bookcard_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> BookcardObservation:
    """从一张星徽秘典弹窗截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在星徽秘典弹窗上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在星徽秘典弹窗上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_bookcard_frame` 读这一帧的全部读数(四张卡的阵营名 + 归一 + 点击点)。
    2. 上报:一张卡都没读到 / 纠不回名单 / 星徽卡区域没建档 → 什么都不写,交回失败(错名写进状态会
       一路传到选卡;bot 的画面 op 收到以后这一轮失败,回主循环重新观察)。读到卡且全部纠回 →
       交回载荷——``session`` 不为空时调 ``report_screen_bookcard_obs``:阵营名写 ``star_tome_opts``、
       点击点写 ``star_tome_opts_xy``(同门同写;选卡动作从这里取坐标,是坐标单一真相源)。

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
        观察载体:读数、上报用的载荷。没读到卡看 ``cards_unread``,纠不回看 ``factions_unlisted``,
        星徽卡区域没建档看 ``cards_missing``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_bookcard_frame(ctx, screen)
    obs = BookcardObservation(reading=reading, bookcard=None)
    if obs.cards_unread or obs.factions_unlisted or obs.cards_missing:
        log.warning('[cw-bookcard] 星徽秘典观察失败,本帧不写状态: cards=%r points=%s',
                    reading.raw_cards,
                    '缺档' if obs.cards_missing else '有')
        return obs
    obs.bookcard = CwScreenBookcardObs(
        on_screen=True, options=[c[0] for c in reading.cards],
        option_points=list(reading.points or []),
        screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_bookcard_obs(gs_of_ctx(ctx, session), obs.bookcard)
    return obs


class BookcardObserver(CwScreenObserverBase[BookcardObservation]):
    """星徽秘典弹窗(``货币战争-星徽秘典弹窗``)的观察器:调同一个底层函数。"""

    screen_name: str = '货币战争-星徽秘典弹窗'
    extras_doc: dict[str, str] = BOOKCARD_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> BookcardObservation:
        """调 :func:`observe_bookcard_screen` 一次,返回观察载体。"""
        return observe_bookcard_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: BookcardObservation) -> str | None:
        """没读到卡、纠不回名单、星徽卡区域没建档的那一帧没写;读数照样给 agent。
        缺档排最前:它是持久配置态(每帧都缺),比这一帧恰好没读到卡更该先暴露。"""
        if obs.cards_missing:
            return CARDS_UNARCHIVED_REASON
        if obs.cards_unread:
            return CARDS_UNREAD_REASON
        if obs.factions_unlisted:
            return FACTIONS_UNLISTED_REASON
        return None

    def extras_of(self, obs: BookcardObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return bookcard_extras_of(obs.reading)
