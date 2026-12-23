"""星徽秘典弹窗画面的观察函数与画面观察器。
observe_bookcard_screen 是识别的底层函数:画面 op(CwScreenBookcard)与画面观察器(analyze_screen 写状态的入口)调的都是它,
读画面的代码在 obs/cw_bookcard_obs(read_bookcard_frame),本函数只负责编排与写状态容器。
名单每帧都写:认不出的格(对不上名单,或整格没读到字)写标记;名单里有认不出的格的那一帧
点击坐标整份不给(认不出的格点击点待实机验证),动作 op 走「坐标未就绪」。
选卡动作与弹窗关没关的落地复查留在画面 op 的决策节点,不在这里。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    candidate_replaced_known,
    candidate_unknown_slots,
    gs_of_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SLOT_UNKNOWN,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_observe import (
    note_unknown_candidates,
)
from sr_od.application.currency_war.kernel.cw_screen_report.bookcard import (
    CwScreenBookcardObs,
    report_screen_bookcard_obs,
)
from sr_od.application.currency_war.obs.cw_bookcard_obs import (
    BOOKCARD_SCREEN,
    CARD_AREAS,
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

#: 回执原因:「星徽卡-N」区没建档(配置问题),名单没有格可写。
CARDS_UNARCHIVED_REASON: str = '星徽卡的区域没建档，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``bookcard_extras_of`` 返回的键集)。
BOOKCARD_EXTRAS_DOC: dict[str, str] = {
    'options': '四张星徽卡 list(恒四项),按画面从左到右,每项 {slot, text, cx, cy}:'
               'slot 从 1 数(选卡动作 op 的 param.slot 直接用它,恒等于画面物理卡位);'
               'text 为名单规范名(对得上名单的格),认不出的格给画面上的原样名'
               '(认不出的格号看回执 unknown_slots.options;整格没读到字的格 text 是 null);'
               'cx/cy 是这一张卡的点击坐标(1080p 像素);'
               '名单里有认不出的格的那一帧整份不给坐标(认不出的格点击点待实机验证)。'
               '「星徽卡-N」区没建档(配置问题)时 options 是空表,不是四项都在。'
               '对应羁绊效果用 MCP cw_trait_lookup 查。',
}


@dataclass
class BookcardObservation:
    """星徽秘典弹窗一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: BookcardFrameReading = field(default_factory=BookcardFrameReading)
    #: 上报用的载荷(模拟后端的生成器产的也是它)。``options`` 逐格给:认不出的格是
    #: ``CANDIDATE_UNKNOWN``。「星徽卡-N」区没建档(配置问题)时是 ``None``:
    #: 名单没有格可写,交回失败原因。
    bookcard: CwScreenBookcardObs | None = None
    #: 这一帧的名单写没写进对局状态(实时帧、有对局上下文才写)。
    reported: bool = False

    @property
    def cards_missing(self) -> bool:
        """「星徽卡-N」区域没建档(配置问题):读数为空,名单没有格可写。"""
        return not self.reading.resolved

    @property
    def cards_unread(self) -> bool:
        """一张卡的名字都没读到(全屏 OCR 没找到任何「X星徽」)。"""
        return self.reading.cards_unread

    @property
    def names_written(self) -> tuple[str, ...]:
        """这一帧写进对局状态的名单(认不出的格是标记);没写 = 空元组。"""
        if self.bookcard is None:
            return ()
        return tuple(self.bookcard.options)

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """写进对局状态的名单里认不出的格位(1 基卡位,恒等于画面物理卡位)。"""
        return candidate_unknown_slots(list(self.names_written))

    @property
    def factions_unlisted(self) -> bool:
        """名单里有认不出的格(对不上名单,或整帧没读到字;一张都没读到时全部认不出,也成立)。
        一条龙的画面 op 据此以失败结束这次访问、交回主循环重新读屏;agent 这边名单照写,看回执的 ``options``。"""
        return bool(self.unknown_slots)


def bookcard_extras_of(reading: BookcardFrameReading,
                       points: list[tuple[int, int]] | None = None) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 options=[{slot, text, cx, cy}])。

    ``text`` = 名单规范名(对得上名单的格,近似纠回的格也给规范名);认不出的格给画面上的原样名,
    整格没读到字的格照列、名字给空(画面档建了逐卡区,格号有依据)。
    「星徽卡-N」区没建档(配置问题)时 ``options`` 是空表。
    ``points`` = 这一帧可用的点击点(与 ``reading.resolved`` 同长同序);给了就随每张卡输出
    ``cx`` / ``cy``。没给(名单里有认不出的格、或调用方只有读数)就没有这两个键。
    """
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    options: list[dict] = []
    for slot_no, r in enumerate(reading.resolved, 1):
        text = r.canon if r.tier != SLOT_UNKNOWN else (r.raw or None)
        if points is not None and slot_no <= len(points):
            cx, cy = points[slot_no - 1]
            options.append(indexed_point_item(slot_no, cx, cy, text=text))
        else:
            options.append(indexed_item(slot_no, text=text))
    return {'options': options}


def _card_points(ctx: SrContext,
                 click_x: list[int]) -> list[tuple[int, int]] | None:
    """每张卡的点击点:x = 各卡位的横向坐标(认一遍给的:读到字的格是卡名文字框中心,
    没读到字的格是卡区中心),y = 本卡位「星徽卡-N」建档中心 y(现役算法:x 近邻对卡取
    建档 y;逐卡区对位后卡位恒定,直接按位取)。
    任一「星徽卡-N」没建档 → None:这一帧不给坐标,动作 op 走「坐标未就绪」的失败。
    """
    ys: list[int] = []
    for area in CARD_AREAS:
        c = area_center(ctx, area, BOOKCARD_SCREEN)
        if c is None:
            return None
        ys.append(int(c.y))
    return [(int(x), y) for x, y in zip(click_x, ys, strict=True)]


def observe_bookcard_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> BookcardObservation:
    """从一张星徽秘典弹窗截图读出全部读数,并写进状态容器;画面 op 与画面观察器(``analyze_screen``)调的都是它,识别的底层只有它。
    调用方必须给已经确认在弹窗上的那一帧:本函数不等画面、不停光标、不截图、不点击。
    名单每帧都写:认不出的格写标记(对不上名单,或整格没读到字按卡区对位);一张都没读到时写全部认不出。
    名单里有认不出的格的那一帧点击坐标整份不给(认不出的格点击点待实机验证),动作 op 走「坐标未就绪」。
    「星徽卡-N」区没建档 = 配置问题,名单没有格可写,载荷为 ``None``、交回失败原因。
    ``session`` 为 ``None`` = 没有对局上下文,不为空且读到了读数 → 调 ``report_screen_bookcard_obs``:
    逐格阵营名写 ``star_tome_opts``(认不出的格是标记),点击点写 ``star_tome_opts_xy``。
    历史图(调用方传图片路径读的图)按「没有对局上下文」处理:读数照出,一步都不写——一张旧图的读数不属于正在跑的那一局。
    """
    if session is not None and not frame_is_live():
        session = None
    obs = BookcardObservation()
    obs.reading = read_bookcard_frame(ctx, screen)
    reading = obs.reading
    if not reading.resolved:
        return obs
    # 名单里有认不出的格:坐标伴随域整份给空(认不出的格点击点待实机验证;
    # 坐标域只收整份等长的点表,缺一格就整份给空,动作 op 走「坐标未就绪」)。
    points = (None if reading.unknown_slots
              else _card_points(ctx, reading.click_x))
    obs.bookcard = CwScreenBookcardObs(
        on_screen=True, options=[r.canon for r in reading.resolved],
        option_points=points, screen=screen)
    if session is not None:
        gs = gs_of_ctx(ctx, session)
        previous = gs.star_tome_opts.value
        written = [r.canon for r in reading.resolved]
        replaced_known = candidate_replaced_known(previous, written, by_slot=True)
        # ===== 上报:写语句只在这里 =====
        report_screen_bookcard_obs(gs, obs.bookcard)
        obs.reported = True
        note_unknown_candidates(
            'star_tome_opts',
            ';'.join(f'第{i}格' + (f'(原文「{r.raw}」)' if r.raw else '(没读到字)')
                     for i, r in enumerate(reading.resolved, 1)
                     if r.tier == SLOT_UNKNOWN),
            unknown_slots=obs.unknown_slots, previous=previous,
            replaced_known=replaced_known, screen=screen)
    return obs


class BookcardObserver(CwScreenObserverBase[BookcardObservation]):
    """星徽秘典弹窗(``货币战争-星徽秘典弹窗``)的观察器:调同一个底层函数。"""

    screen_name: str = BOOKCARD_SCREEN
    extras_doc: dict[str, str] = BOOKCARD_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> BookcardObservation:
        """调 :func:`observe_bookcard_screen` 一次,返回观察载体。"""
        return observe_bookcard_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: BookcardObservation) -> str | None:
        """名单每帧都写(认不出的格写标记);「星徽卡-N」区没建档(配置问题)时名单没写,回执带原因。"""
        if obs.cards_missing:
            return CARDS_UNARCHIVED_REASON
        return None

    def unknown_slots_of(
            self, obs: BookcardObservation) -> dict[str, list[int] | None] | None:
        """这一帧写进对局状态的名单里认不出的格位(1 基卡位);这一帧没写 = None。"""
        if not obs.reported:
            return None
        return {'options': list(obs.unknown_slots)}

    def extras_of(self, obs: BookcardObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        points = obs.bookcard.option_points if obs.bookcard is not None else None
        return bookcard_extras_of(obs.reading, points)
