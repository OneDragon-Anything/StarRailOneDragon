"""武装箱选择画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_box_pick_screen` 是识别的底层函数——画面 op(``CwScreenBoxPick``,同目录
cw_screen_box_pick.py)的实机读链与画面观察器(``analyze_screen`` 在武装箱选择画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_box_pick_obs``(``read_box_pick_frame``);
本函数负责编排,和把读数写进状态容器。

名单每帧都写:认不出的格(对不上名单,或整格没读到字)写标记;名单里有认不出的格的那一帧
点击坐标整份不给(认不出的格点击点待实机验证),动作 op 走「坐标未就绪」。
选卡是动作,留在画面 op 的决策节点。模拟后端下的读屏改道(``sim_or_live_observation``)也留在画面 op:
那是 op 观察分支的接点,不是实机读链的一部分。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    candidate_replaced_known,
    candidate_unknown_slots,
    gs_of_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SLOT_UNKNOWN
from sr_od.application.currency_war.kernel.cw_observe import (
    note_unknown_candidates,
)
from sr_od.application.currency_war.kernel.cw_screen_report.box_pick import (
    CwScreenBoxPickObs,
    report_screen_box_pick_obs,
)
from sr_od.application.currency_war.obs.cw_box_pick_obs import (
    BOX_PICK_SCREEN,
    CARD_Y,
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

#: 回执原因:画面档缺卡名行或装备卡区(配置问题),名单没有格可写。
BOX_AREAS_MISSING_REASON: str = '武装箱选择画面档缺卡名行或装备卡区域，本帧的名单没写'

#: 给 agent 看的字段说明(键集 = ``box_pick_extras_of`` 返回的键集)。
BOX_PICK_EXTRAS_DOC: dict[str, str] = {
    'cards': '四张候选装备卡 list(恒四项),按画面从左到右,每项 {slot, name, cx, cy}:'
             'slot 从 1 数(选卡动作 op 的 param.slot 直接用它,恒等于画面物理卡位);'
             'name 为名单规范名(对得上名单的格),认不出的格给画面上的原样名'
             '(认不出的格号看回执 unknown_slots.options;整格没读到字的格 name 是 null);'
             'cx/cy 是这一张卡的点击坐标(1080p 像素,点卡名带下方避「查看详情」按钮);'
             '名单里有认不出的格的那一帧整份不给坐标(认不出的格点击点待实机验证)。'
             '画面档缺卡名行或装备卡区(配置问题)时 cards 是空表,不是四项都在。'
             '可能同名(同装备多张)。对应装备效果用 MCP cw_equip_lookup 查。',
}


@dataclass
class BoxPickObservation:
    """武装箱选择一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: BoxPickFrameReading = field(default_factory=BoxPickFrameReading)
    #: 上报用的载荷(模拟后端的生成器产的也是它)。``card_names`` 逐格给:认不出的格是
    #: ``CANDIDATE_UNKNOWN``。画面档缺卡名行或装备卡区(配置问题)时是 ``None``:
    #: 名单没有格可写,交回失败原因。
    box_pick: CwScreenBoxPickObs | None = None
    #: 这一帧的名单写没写进对局状态(实时帧、有对局上下文才写)。
    reported: bool = False

    @property
    def areas_missing(self) -> bool:
        """画面档缺卡名行或装备卡区(配置问题):读数为空,名单没有格可写。"""
        return not self.reading.resolved

    @property
    def cards_unread(self) -> bool:
        """一张卡的名字都没读到(变体字型 / 动画帧)。"""
        return self.reading.cards_unread

    @property
    def names_written(self) -> tuple[str, ...]:
        """这一帧写进对局状态的名单(认不出的格是标记);没写 = 空元组。"""
        if self.box_pick is None:
            return ()
        return tuple(self.box_pick.card_names)

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """写进对局状态的名单里认不出的格位(1 基卡位,恒等于画面物理卡位)。"""
        return candidate_unknown_slots(list(self.names_written))

    @property
    def names_unlisted(self) -> bool:
        """名单里有认不出的格(对不上名单,或整帧没读到字)。
        一条龙的画面 op 据此以失败结束这次访问、交回主循环重新读屏;agent 这边名单照写,看回执的 ``options``。"""
        return bool(self.unknown_slots)


def box_pick_extras_of(reading: BoxPickFrameReading,
                       points: list[tuple[int, int]] | None = None) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 cards=[{slot, name, cx, cy}])。

    ``name`` = 名单规范名(对得上名单的格,近似纠回的格也给规范名);认不出的格给画面上的原样名,
    整格没读到字的格照列、名字给空(画面档建了逐卡区,格号有依据)。
    画面档缺卡名行或装备卡区(配置问题)时 ``cards`` 是空表。
    ``points`` = 这一帧可用的点击点(与 ``reading.resolved`` 同长同序);给了就随每张卡输出
    ``cx`` / ``cy``。没给(名单里有认不出的格、或调用方只有读数)就没有这两个键。
    """
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    cards: list[dict] = []
    for slot_no, r in enumerate(reading.resolved, 1):
        name = r.canon if r.tier != SLOT_UNKNOWN else (r.raw or None)
        if points is not None and slot_no <= len(points):
            cx, cy = points[slot_no - 1]
            cards.append(indexed_point_item(slot_no, cx, cy, name=name))
        else:
            cards.append(indexed_item(slot_no, name=name))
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

    1. 认一遍:调 :func:`read_box_pick_frame` 读这一帧的全部读数(四张卡的装备名按卡区对位逐格归一)。
    2. 上报:名单每帧都写——认不出的格写标记;一张卡都没读到时写全部认不出。名单里有认不出的格的那一帧
       点击坐标整份不给(认不出的格点击点待实机验证,坐标伴随域缺一格整份给空),动作 op 走
       「坐标未就绪」、强制参数也不放开坐标。``session`` 不为空时调 ``report_screen_box_pick_obs``:
       装备名写 ``box_card_names``、点击点写 ``box_card_names_xy``(选卡动作从这里取坐标,是坐标单一真相源)。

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
        观察载体:读数、上报用的载荷。缺档看 ``areas_missing``,没读到卡看 ``cards_unread``,
        名单里有认不出的格看 ``names_unlisted``。
    """
    if session is not None and not frame_is_live():
        session = None
    obs = BoxPickObservation()
    obs.reading = read_box_pick_frame(ctx, screen)
    reading = obs.reading
    if not reading.resolved:
        return obs
    # 名单里有认不出的格:坐标伴随域整份给空(认不出的格点击点待实机验证;
    # 坐标域只收整份等长的点表,缺一格就整份给空,动作 op 走「坐标未就绪」)。
    points = None if reading.unknown_slots else [(x, CARD_Y) for x in reading.click_x]
    obs.box_pick = CwScreenBoxPickObs(
        on_screen=True, card_names=[r.canon for r in reading.resolved],
        points=points, screen=screen)
    if session is not None:
        gs = gs_of_ctx(ctx, session)
        previous = gs.box_card_names.value
        written = [r.canon for r in reading.resolved]
        replaced_known = candidate_replaced_known(previous, written, by_slot=True)
        # ===== 上报:写语句只在这里 =====
        report_screen_box_pick_obs(gs, obs.box_pick)
        obs.reported = True
        note_unknown_candidates(
            'box_card_names',
            ';'.join(f'第{i}格' + (f'(原文「{r.raw}」)' if r.raw else '(没读到字)')
                     for i, r in enumerate(reading.resolved, 1)
                     if r.tier == SLOT_UNKNOWN),
            unknown_slots=obs.unknown_slots, previous=previous,
            replaced_known=replaced_known, screen=screen)
    return obs


class BoxPickObserver(CwScreenObserverBase[BoxPickObservation]):
    """武装箱选择(``货币战争-备战-武装箱选择``)的观察器:调同一个底层函数。"""

    screen_name: str = BOX_PICK_SCREEN
    extras_doc: dict[str, str] = BOX_PICK_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> BoxPickObservation:
        """调 :func:`observe_box_pick_screen` 一次,返回观察载体。"""
        return observe_box_pick_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: BoxPickObservation) -> str | None:
        """名单每帧都写(认不出的格写标记);画面档缺卡名行或装备卡区(配置问题)时名单没写,回执带原因。"""
        if obs.areas_missing:
            return BOX_AREAS_MISSING_REASON
        return None

    def unknown_slots_of(
            self, obs: BoxPickObservation) -> dict[str, list[int] | None] | None:
        """这一帧写进对局状态的名单里认不出的格位(1 基卡位);这一帧没写 = None。"""
        if not obs.reported:
            return None
        return {'options': list(obs.unknown_slots)}

    def extras_of(self, obs: BoxPickObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        points = obs.box_pick.points if obs.box_pick is not None else None
        return box_pick_extras_of(obs.reading, points)
