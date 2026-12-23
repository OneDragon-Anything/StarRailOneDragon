"""奇兽花园选择画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_chimera_select_screen` 是识别的底层函数——画面 op(``CwScreenChimeraSelect``,同目录
cw_screen_chimera_select.py)与画面观察器(``analyze_screen`` 在奇兽花园选择画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_chimera_select_obs``(``read_chimera_select_frame``);
本函数负责编排,和把读数写进状态容器。

调用方给进来的必须是已经确认在奇兽花园选择画面上的那一帧(身份锚「选择奇美拉」已命中)。选卡、刷新是动作,
留在画面 op 的决策节点。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_events import ChimeraOption
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.chimera_select import (
    CwScreenChimeraSelectObs,
    report_screen_chimera_select_obs,
)
from sr_od.application.currency_war.obs.cw_chimera_select_obs import (
    CHIMERA_SELECT_SCREEN,
    ChimeraSelectFrameReading,
    read_chimera_select_frame,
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
CANDIDATES_UNREAD_REASON: str = '没读到候选奇美拉的名字，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``chimera_select_extras_of`` 返回的键集)。
CHIMERA_SELECT_EXTRAS_DOC: dict[str, str] = {
    'panel_kind': "'recruit' = 招聘面板(三张候选卡,可刷新) / 'item' = 道具使用面板(候选 = 已入住奇美拉,确认 = 消耗一个道具);"
                  "两种面板都认不出时是 null。",
    'title': '标题原文(招聘面板 = 「奇兽花园」,道具面板 = 道具名);没读到是 null。',
    'candidates': '[{slot, name, effect, cx, cy}] 候选奇美拉,按画面从左到右(slot 从 1 数);name/effect 是画面上的写法(奇美拉没有查询表);'
                  'cx/cy = 该候选的点击点,读完即用;一张都没读到是 null,不是空列表。'
                  "招聘卡的效果没读到是 null;道具卡的 effect 恒是空字符串(卡上没有效果文字,规则值)。",
    'selected': '是否已有选中卡(未选中时确认钮上方有红字「请选择奇美拉」)。'
                'true = 提示「请选择奇美拉」不在场;提示没读到时也是 true,拿不准看图。',
    'refresh_left': '刷新剩余次数;画面上没有刷新区(3 档面板)是 null,刷新用完是 0。',
}


@dataclass
class ChimeraSelectObservation:
    """奇兽花园选择一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: ChimeraSelectFrameReading
    #: 上报用的载荷。
    payload: CwScreenChimeraSelectObs

    @property
    def candidates_unread(self) -> bool:
        """一张候选卡的名字都没读到。"""
        return not self.reading.candidates


def chimera_select_extras_of(reading: ChimeraSelectFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(1 基 slot)。
    空值两态:标题、候选没读到是 null;panel_kind 两种面板都认不出(标题和候选一样都没读到)时是 null;
    招聘卡的效果没读到是 null,道具卡的空串是规则值。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_item

    if reading.is_recruit:
        panel_kind: str | None = 'recruit'
    elif reading.title or reading.candidates:
        panel_kind = 'item'
    else:
        panel_kind = None
    return {
        'panel_kind': panel_kind,
        'title': (reading.title or None),
        'candidates': ([
            indexed_item(
                slot_no,
                name=c.name,
                effect=(c.effect or None) if reading.is_recruit else c.effect,
                cx=c.xy[0] if c.xy is not None else None,
                cy=c.xy[1] if c.xy is not None else None,
            )
            for slot_no, c in enumerate(reading.candidates, 1)
        ] or None),
        'selected': reading.selected,
        'refresh_left': reading.refresh_left,
    }


def observe_chimera_select_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> ChimeraSelectObservation:
    """从一张奇兽花园选择画面截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在奇兽花园选择画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在奇兽花园选择画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_chimera_select_frame` 读这一帧的全部读数;
    2. 上报:``session`` 不为空时调 ``report_screen_chimera_select_obs`` 写面板类型 / 候选 / 选中态 /
       刷新剩余次数;候选空时上报函数自己不写 ``chimera_opts``。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、上报用的载荷。没读到候选看 ``candidates_unread``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_chimera_select_frame(ctx, screen)
    payload = CwScreenChimeraSelectObs(
        panel_kind='recruit' if reading.is_recruit else 'item',
        options=[ChimeraOption(slot=slot_no, name=c.name, effect=c.effect, xy=c.xy)
                 for slot_no, c in enumerate(reading.candidates, 1)],
        selected=reading.selected,
        refresh_left=reading.refresh_left,
        screen=screen)
    obs = ChimeraSelectObservation(reading=reading, payload=payload)
    if obs.candidates_unread:
        log.warning('[cw-chimera] 未读到候选奇美拉,本帧不写候选: panel_kind=%s title=%s',
                    payload.panel_kind, reading.title)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_chimera_select_obs(gs_of_ctx(ctx, session), payload)
    return obs


class ChimeraSelectObserver(CwScreenObserverBase[ChimeraSelectObservation]):
    """奇兽花园选择画面(``货币战争-备战-奇兽花园选择``)的观察器:调同一个底层函数。"""

    screen_name: str = CHIMERA_SELECT_SCREEN
    extras_doc: dict[str, str] = CHIMERA_SELECT_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> ChimeraSelectObservation:
        """调 :func:`observe_chimera_select_screen` 一次,返回观察载体。"""
        return observe_chimera_select_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: ChimeraSelectObservation) -> str | None:
        """没读到候选的那一帧候选没写;读数照样给 agent。"""
        return CANDIDATES_UNREAD_REASON if obs.candidates_unread else None

    def extras_of(self, obs: ChimeraSelectObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return chimera_select_extras_of(obs.reading)
