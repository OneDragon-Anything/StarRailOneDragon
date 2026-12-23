"""梦境交织共舞弹窗画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_dream_dance_screen` 是识别的底层函数——画面 op
(``CwScreenDreamInterweaveSelect``,同目录 cw_screen_dream_dance_select.py)与画面观察器
(``analyze_screen`` 在本画面上写状态的入口)调的都是它:识别只有这一段,两边只是调用方不同。
读画面的代码在 ``obs/cw_dream_dance_obs``(``read_dream_dance_frame``);本函数负责编排,
和把读数写进状态容器。

调用方给进来的必须是已经确认在本画面上的那一帧(双 id_mark「标题文本 ∧ 副标题文本」已命中)。
选舞伴、确认是动作,留在画面 op 的决策节点。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_events import DreamDanceOption
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.dream_dance import (
    CwScreenDreamDanceObs,
    report_screen_dream_dance_obs,
)
from sr_od.application.currency_war.obs.cw_dream_dance_obs import (
    DREAM_DANCE_SCREEN,
    DreamDanceFrameReading,
    read_dream_dance_frame,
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
CANDIDATES_UNREAD_REASON: str = '没读到候选舞伴的名字，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``dream_dance_extras_of`` 返回的键集)。
DREAM_DANCE_EXTRAS_DOC: dict[str, str] = {
    'candidates': '[{slot, name, selected, cx, cy}] 候选舞伴,按画面从左到右(slot 从 1 数);name = 画面原文;'
                  'cx/cy = 该候选的点击点,读完即用;一张都没读到是 null,不是空列表;'
                  'selected 漏读「已选择」标记时会读成 false。',
    'ready': '确认钮是否可点(红提示条「请选择2名共舞的角色」不在场);false = 还没选满 2 名;'
             'true = 红提示条不在场;红提示条没读到时也是 true,拿不准看图。',
    'selected_slots': '带「已选择」标记的候选槽位号列表(1 基,按 x 就近归属);'
                      '空列表 = 还没选舞伴,或「已选择」标记漏读,分不开。',
    'detail_count': '读到的「详情」钮数(应等于候选数;多于候选数 = 有卡名字漏读,'
                    '少于候选数 = 名字带混入杂散文本成了幻影候选)。',
    'orphan_marks': '没能归属到任何候选的「已选择」标记数(正常 0;>0 = 标记与候选的 x 对不上,'
                    '四/五卡形态或 OCR 漂移的线索)。',
}


@dataclass
class DreamDanceObservation:
    """梦境交织共舞弹窗一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: DreamDanceFrameReading
    #: 上报用的载荷。
    payload: CwScreenDreamDanceObs

    @property
    def candidates_unread(self) -> bool:
        """一个候选舞伴的名字都没读到。"""
        return not self.reading.candidates


def dream_dance_extras_of(reading: DreamDanceFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(1 基 slot)。
    空值两态:候选一张都没读到是 null;selected_slots 的空列表可能是真的还没选,照给(契约见 DREAM_DANCE_EXTRAS_DOC)。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_item

    return {
        'candidates': ([
            indexed_item(
                slot_no,
                name=c.name,
                selected=c.selected,
                cx=c.xy[0] if c.xy is not None else None,
                cy=c.xy[1] if c.xy is not None else None,
            )
            for slot_no, c in enumerate(reading.candidates, 1)
        ] or None),
        'ready': reading.ready,
        'selected_slots': [slot_no for slot_no, c in enumerate(reading.candidates, 1) if c.selected],
        'detail_count': reading.detail_count,
        'orphan_marks': reading.orphan_marks,
    }


def observe_dream_dance_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> DreamDanceObservation:
    """从一张梦境交织共舞弹窗画面截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在本画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在本画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_dream_dance_frame` 读这一帧的全部读数;
    2. 上报:``session`` 不为空时调 ``report_screen_dream_dance_obs`` 写候选 / 选中槽位集 /
       可点性;候选空时上报函数自己不写 ``dream_dance_opts`` 与 ``dream_dance_selected_slots``。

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
    reading = read_dream_dance_frame(ctx, screen)
    payload = CwScreenDreamDanceObs(
        options=[DreamDanceOption(slot=slot_no, name=c.name, xy=c.xy, selected=c.selected)
                 for slot_no, c in enumerate(reading.candidates, 1)],
        selected_slots=tuple(slot_no for slot_no, c in enumerate(reading.candidates, 1) if c.selected),
        ready=reading.ready,
        screen=screen)
    obs = DreamDanceObservation(reading=reading, payload=payload)
    if obs.candidates_unread:
        log.warning('[cw-dream] 未读到候选舞伴,本帧不写候选: ready=%s detail_count=%s '
                    'orphan_marks=%s', reading.ready, reading.detail_count,
                    reading.orphan_marks)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_dream_dance_obs(gs_of_ctx(ctx, session), payload)
    return obs


class DreamDanceObserver(CwScreenObserverBase[DreamDanceObservation]):
    """梦境交织共舞弹窗画面(``货币战争-备战-梦境交织共舞``)的观察器:调同一个底层函数。"""

    screen_name: str = DREAM_DANCE_SCREEN
    extras_doc: dict[str, str] = DREAM_DANCE_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> DreamDanceObservation:
        """调 :func:`observe_dream_dance_screen` 一次,返回观察载体。"""
        return observe_dream_dance_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: DreamDanceObservation) -> str | None:
        """没读到候选的那一帧候选没写;读数照样给 agent。"""
        return CANDIDATES_UNREAD_REASON if obs.candidates_unread else None

    def extras_of(self, obs: DreamDanceObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return dream_dance_extras_of(obs.reading)
