"""机心巧匠改装弹窗画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_machinist_module_screen` 是识别的底层函数——画面 op
(``CwScreenMachinistModuleSelect``,同目录 cw_screen_machinist_module_select.py)与
画面观察器(``analyze_screen`` 在本画面上写状态的入口)调的都是它:识别只有这一段,
两边只是调用方不同。读画面的代码在 ``obs/cw_machinist_module_obs``
(``read_machinist_module_frame``);本函数负责编排,和把读数写进状态容器。

调用方给进来的必须是已经确认在本画面上的那一帧(双 id_mark「标题文本 ∧ 副标题文本」
已命中)。选模组、确认是动作,留在画面 op 的决策节点。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_events import MachinistModuleOption
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.machinist_module import (
    CwScreenMachinistModuleObs,
    report_screen_machinist_module_obs,
)
from sr_od.application.currency_war.obs.cw_machinist_module_obs import (
    MACHINIST_MODULE_SCREEN,
    MachinistModuleFrameReading,
    read_machinist_module_frame,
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
CANDIDATES_UNREAD_REASON: str = '没读到候选模组的名字，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``machinist_module_extras_of`` 返回的键集)。
MACHINIST_MODULE_EXTRAS_DOC: dict[str, str] = {
    'candidates': '[{slot, name, desc, cost, cx, cy}] 候选模组,按画面从左到右(slot 从 1 数);'
                  'name = 画面原文;desc = 卡面效果文字原文,没读到是 null;'
                  'cost = 价格角标数字或 null(角标漏读,确认按角标扣金币);'
                  'cx/cy = 该候选的点击点,读完即用;一张都没读到是 null,不是空列表。',
    'ready': '确认钮是否可点(红提示条「请选择强化」不在场);false = 还没选;'
             'true = 红提示条不在场;红提示条没读到时也是 true,拿不准看图。',
    'selected_slot': '已选候选槽位号(1 基,卡底白描边判定);null = 没选或描边漏检。',
    'detail_count': '读到的「详情」钮数(应等于候选数;多于候选数 = 有卡名字漏读)。',
    'border_orphan': '卡底描边找到了但归属不到恰一个候选(正常 false;'
                     'true = 卡纵向范围漂移或 OCR 漏读的线索);一个候选都没读到时是 null(检查没跑)。',
}


@dataclass
class MachinistModuleObservation:
    """机心巧匠改装弹窗一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: MachinistModuleFrameReading
    #: 上报用的载荷。
    payload: CwScreenMachinistModuleObs

    @property
    def candidates_unread(self) -> bool:
        """一个候选模组的名字都没读到。"""
        return not self.reading.candidates


def machinist_module_extras_of(reading: MachinistModuleFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(1 基 slot)。
    空值两态:候选一张都没读到是 null;border_orphan 的检查没跑(一个候选都没读到)也是 null;
    候选卡的效果文字没读到是 null。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_item

    return {
        'candidates': ([
            indexed_item(
                slot_no,
                name=c.name,
                desc=(c.desc or None),
                cost=c.cost,
                cx=c.cx,
                cy=c.cy,
            )
            for slot_no, c in enumerate(reading.candidates, 1)
        ] or None),
        'ready': reading.ready,
        'selected_slot': reading.selected_slot,
        'detail_count': reading.detail_count,
        'border_orphan': (None if not reading.candidates else reading.border_orphan),
    }


def observe_machinist_module_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> MachinistModuleObservation:
    """从一张机心巧匠改装弹窗画面截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在本画面上写状态的入口)调的都是这一个
    函数:识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在本画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_machinist_module_frame` 读这一帧的全部读数;
    2. 上报:``session`` 不为空时调 ``report_screen_machinist_module_obs`` 写候选 /
       已选槽位号 / 可点性;候选空时上报函数自己不写 ``machinist_module_opts`` 与
       ``machinist_module_selected_slot``。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:
    读数照出,一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、上报用的载荷。没读到候选看 ``candidates_unread``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_machinist_module_frame(ctx, screen)
    payload = CwScreenMachinistModuleObs(
        options=[MachinistModuleOption(slot=slot_no, name=c.name, desc=c.desc,
                                       cost=c.cost, xy=c.xy)
                 for slot_no, c in enumerate(reading.candidates, 1)],
        selected_slot=reading.selected_slot,
        ready=reading.ready,
        screen=screen)
    obs = MachinistModuleObservation(reading=reading, payload=payload)
    if obs.candidates_unread:
        log.warning('[cw-machinist] 未读到候选模组,本帧不写候选: ready=%s '
                    'detail_count=%s border_orphan=%s', reading.ready,
                    reading.detail_count, reading.border_orphan)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_machinist_module_obs(gs_of_ctx(ctx, session), payload)
    return obs


class MachinistModuleObserver(CwScreenObserverBase[MachinistModuleObservation]):
    """机心巧匠改装弹窗画面(``货币战争-备战-机心巧匠改装``)的观察器:调同一个底层函数。"""

    screen_name: str = MACHINIST_MODULE_SCREEN
    extras_doc: dict[str, str] = MACHINIST_MODULE_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> MachinistModuleObservation:
        """调 :func:`observe_machinist_module_screen` 一次,返回观察载体。"""
        return observe_machinist_module_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: MachinistModuleObservation) -> str | None:
        """没读到候选的那一帧候选没写;读数照样给 agent。"""
        return CANDIDATES_UNREAD_REASON if obs.candidates_unread else None

    def extras_of(self, obs: MachinistModuleObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return machinist_module_extras_of(obs.reading)
