"""武装箱选择画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_box_pick_screen` 是识别的底层函数——画面 op(``CwScreenBoxPick``,同目录
cw_screen_box_pick.py)的实机读链与画面观察器(``analyze_screen`` 在武装箱选择画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_box_pick_obs``(``read_box_pick_frame``);
本函数负责编排,和把读数写进状态容器。

选卡是动作,留在画面 op 的决策节点。模拟后端下的读屏改道(``sim_or_live_observation``)也留在画面 op:
那是 op 观察分支的接点,不是实机读链的一部分。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.box_pick import (
    CwScreenBoxPickObs,
    report_screen_box_pick_obs,
)
from sr_od.application.currency_war.obs.cw_box_pick_obs import (
    BoxPickFrameReading,
    read_box_pick_frame,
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

#: 回执原因,两句,都由本模块的观察器产生。
CARDS_UNREAD_REASON: str = '没读到武装箱的卡名，本帧的状态不可用'
NAMES_UNLISTED_REASON: str = '武装箱的卡名对不上装备名单，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``box_pick_extras_of`` 返回的键集)。
BOX_PICK_EXTRAS_DOC: dict[str, str] = {
    'cards': '四张候选装备卡 list,画面从左到右,每项 {slot, name, cx, cy}:slot 从 1 数,'
             'name = 装备名(装备名单里的规范名;可能同名),cx/cy = 点击坐标(1080p 像素,避开「查看详情」按钮)。'
             '没读到 / 纠不回名单 = []。对应装备效果用 MCP cw_equip_lookup 查。',
}


@dataclass
class BoxPickObservation:
    """武装箱选择一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: BoxPickFrameReading
    #: 上报用的载荷。一张卡都没读到 / 纠不回名单时是 ``None``。
    box_pick: CwScreenBoxPickObs | None

    @property
    def cards_unread(self) -> bool:
        """一张卡都没读到(变体字型 / 动画帧)。"""
        return self.reading.cards_unread

    @property
    def names_unlisted(self) -> bool:
        """读到了卡,但有一张纠不回装备名单。"""
        return self.reading.standardize_failed


def box_pick_extras_of(reading: BoxPickFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:合并为 cards=[{slot, name, cx, cy}]。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    pts = list(reading.points)
    cards: list[dict] = []
    for slot_no, c in enumerate(reading.cards, 1):
        pt = pts[slot_no - 1] if slot_no - 1 < len(pts) else None
        if pt is not None:
            cards.append(indexed_point_item(slot_no, pt[0], pt[1], name=c[0]))
        else:
            cards.append(indexed_item(slot_no, name=c[0], cx=None, cy=None))
    return {'cards': cards}


def observe_box_pick_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> BoxPickObservation:
    """从一张武装箱选择截图读出全部读数,并写进状态容器。

    画面 op 的实机读链与画面观察器(``analyze_screen`` 在武装箱选择画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在武装箱选择画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_box_pick_frame` 读这一帧的全部读数(四张卡的装备名 + 归一 + 点击点)。
    2. 上报:一张卡都没读到 / 纠不回名单 → 什么都不写,交回失败(错名写进状态会一路传到选卡;
       选卡即终结不可逆;bot 的画面 op 收到以后这一轮失败,回主循环重新观察)。读到且全部纠回 →
       交回载荷——``session`` 不为空时调 ``report_screen_box_pick_obs``:装备名写 ``box_card_names``、
       点击点写 ``box_card_names_xy``(同门同写;选卡动作从这里取坐标,是坐标单一真相源)。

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
        观察载体:读数、上报用的载荷。没读到卡看 ``cards_unread``,纠不回看 ``names_unlisted``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_box_pick_frame(ctx, screen)
    obs = BoxPickObservation(reading=reading, box_pick=None)
    if obs.cards_unread or obs.names_unlisted:
        log.warning('[cw][boxpick] 武装箱观察失败,本帧不写状态: cards=%r', reading.raw_cards)
        return obs
    obs.box_pick = CwScreenBoxPickObs(
        on_screen=True, card_names=[c[0] for c in reading.cards],
        points=list(reading.points), screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_box_pick_obs(gs_of_ctx(ctx, session), obs.box_pick)
    return obs


class BoxPickObserver(CwScreenObserverBase[BoxPickObservation]):
    """武装箱选择(``货币战争-备战-武装箱选择``)的观察器:调同一个底层函数。"""

    screen_name: str = '货币战争-备战-武装箱选择'
    extras_doc: dict[str, str] = BOX_PICK_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> BoxPickObservation:
        """调 :func:`observe_box_pick_screen` 一次,返回观察载体。"""
        return observe_box_pick_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: BoxPickObservation) -> str | None:
        """没读到卡、纠不回名单的那一帧没写;读数照样给 agent。"""
        if obs.cards_unread:
            return CARDS_UNREAD_REASON
        if obs.names_unlisted:
            return NAMES_UNLISTED_REASON
        return None

    def extras_of(self, obs: BoxPickObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return box_pick_extras_of(obs.reading)
