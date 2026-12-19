"""遭遇节点画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_encounter_screen` 是识别的底层函数——画面 op(``CwScreenEncounter``,同目录
cw_screen_encounter.py)的实机读链与画面观察器(``analyze_screen`` 在遭遇节点画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_node_obs``(``read_encounter_frame``);
本函数负责编排,和把读数写进状态容器。

选卡、刷新是动作,留在画面 op 的决策节点。模拟后端下的读屏改道(``sim_or_live_observation``)也留在画面 op:
那是 op 观察分支的接点,不是实机读链的一部分。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect
from sr_od.application.currency_war.kernel.cw_screen_report.encounter import (
    CwScreenEncounterObs,
    report_screen_encounter_obs,
)
from sr_od.application.currency_war.obs.cw_node_obs import (
    ENCOUNTER_REFRESH_BTN_DX,
    EncounterFrameReading,
    read_encounter_frame,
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

#: 遭遇节点画面名(assets/game_data/screen_info/currency_war_encounter.yml)。
ENCOUNTER_SCREEN: str = '货币战争-遭遇节点'
#: 两张候选卡的点击区域,画面从左到右(动作 op 点卡身用的也是这两个区域)。
CARD_AREAS: tuple[str, ...] = ('遭遇卡-其一', '遭遇卡-其二')

#: 回执原因,由本模块的观察器产生。
OPTIONS_UNREAD_REASON: str = '没读到遭遇节点的候选卡，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``encounter_extras_of`` 返回的键集)。
ENCOUNTER_EXTRAS_DOC: dict[str, str] = {
    'options': '两张候选卡,画面从左到右,每张 {slot, difficulty, rewards, cx, cy}:slot 从 1 数;'
               'difficulty = 难度档(标题「遭遇其一」到「遭遇其六」对应 1 到 6);标题里的数字没读出时是 None;'
               'rewards = 「奖励预览」里读到的文字,这一张卡没读到是 null,不是空列表;'
               'cx/cy = 点击坐标(点卡身 = 选中,再点「选择」才生效;'
               '卡片区域没建档时为 null)。一张卡都没读到时 options 是 null,不是空列表。',
    'refresh_left': '底行「剩余次数:N」里的 N(分支刷新还能用几次);没读到 = null。',
    'refresh_point': '刷新圆钮的点击坐标 (x, y);没读到「剩余次数」= null。'
                     '刷新会重置两张卡的难度和奖励。',
}


@dataclass
class EncounterObservation:
    """遭遇节点一帧的观察载体:读数、点击点,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: EncounterFrameReading
    #: 上报用的载荷。候选读缺时也在(选项为空)——画面 op 靠「选项为空」走零点击结束那条路。
    encounter: CwScreenEncounterObs
    #: 两张候选卡的点击点(建档区域中心);任一区域没建档 = None。
    card_points: list[tuple[int, int]] | None

    @property
    def options_unread(self) -> bool:
        """一张候选卡都没读到。"""
        return not self.reading.options


def _card_points(ctx: SrContext) -> list[tuple[int, int]] | None:
    """两张候选卡的点击点 = 建档区域中心;任一区域没建档 = None(不半截给)。"""
    points: list[tuple[int, int]] = []
    for area in CARD_AREAS:
        rect = _area_rect(ctx, area, ENCOUNTER_SCREEN)
        if rect is None:
            return None
        points.append((rect.center.x, rect.center.y))
    return points


def encounter_extras_of(obs: EncounterObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 options=[{slot, difficulty, rewards, cx, cy}])。
    空值两态:一张卡都没读到 options 是 null;一张卡的奖励文字没读到(奖励预览恒在)rewards 是 null。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    reading = obs.reading
    n = len(reading.options)
    points = obs.card_points
    valid_pts = None if points is None or n > len(points) else points[:n]
    options: list[dict] = []
    for slot_no, o in enumerate(reading.options, 1):
        pt = valid_pts[slot_no - 1] if valid_pts is not None else None
        _diff = None if slot_no in reading.difficulty_unread else o.difficulty
        rewards = (list(o.rewards) or None)
        if pt is not None:
            options.append(indexed_point_item(
                slot_no, pt[0], pt[1],
                difficulty=_diff, rewards=rewards,
            ))
        else:
            options.append(indexed_item(
                slot_no, difficulty=_diff, rewards=rewards, cx=None, cy=None,
            ))
    return {
        'options': (None if obs.options_unread else options),
        'refresh_left': reading.refresh_left,
        'refresh_point': (None if reading.refresh_point is None
                          else (reading.refresh_point[0] + ENCOUNTER_REFRESH_BTN_DX,
                                reading.refresh_point[1])),
    }


def observe_encounter_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> EncounterObservation:
    """从一张遭遇节点截图读出全部读数,并写进状态容器。

    画面 op 的实机读链与画面观察器(``analyze_screen`` 在遭遇节点画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在遭遇节点画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_encounter_frame` 读候选卡和「剩余次数」。
    2. 上报:读到候选 → 交回载荷——``session`` 不为空时调 ``report_screen_encounter_obs``:候选写
       ``encounter``、剩余次数写 ``encounter_refresh_left``。一张候选都没读到 → 什么都不写,载荷照样交回
       但选项为空(画面 op 收到以后零点击结束这次访问,交回主循环重新认画面——选卡确认不可逆,不盲选)。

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
    reading = read_encounter_frame(ctx, screen)
    encounter = CwScreenEncounterObs(
        options=list(reading.options), refresh_left=reading.refresh_left, screen=screen)
    if session is not None and encounter.options:
        # ===== 上报:写语句只在这里 =====
        report_screen_encounter_obs(gs_of_ctx(ctx, session), encounter)
    return EncounterObservation(reading=reading, encounter=encounter,
                                card_points=_card_points(ctx))


class EncounterObserver(CwScreenObserverBase[EncounterObservation]):
    """遭遇节点(``货币战争-遭遇节点``)的观察器:调同一个底层函数。"""

    screen_name: str = ENCOUNTER_SCREEN
    extras_doc: dict[str, str] = ENCOUNTER_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> EncounterObservation:
        """调 :func:`observe_encounter_screen` 一次,返回观察载体。"""
        return observe_encounter_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: EncounterObservation) -> str | None:
        """候选读缺的那一帧没写;读数照样给 agent。"""
        return OPTIONS_UNREAD_REASON if obs.options_unread else None

    def extras_of(self, obs: EncounterObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return encounter_extras_of(obs)
