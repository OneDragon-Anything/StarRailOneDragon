"""投资策略画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。
模块级函数 :func:`observe_invest_strategy_screen` 是识别的底层函数——画面 op(同目录 cw_screen_invest_strategy.py)与画面观察器(``analyze_screen`` 在投资策略画面上写状态的入口)调的都是它:识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_invest_strategy_obs``(``read_invest_strategy_frame``),本函数负责编排和把读数写进状态容器。
调用方给进来的必须是已经确认在投资策略画面上的那一帧(画面刚淡入时标志重找是画面 op 的事);选卡、刷新是动作,留在画面 op 的决策节点。
名单每帧都写:认不出的格写标记;整格没读到字的格按卡区对位写标记,点击点横向取卡区中心。
历史图(调用方传图片路径读的图)按「没有对局上下文」处理:读数照出,一步都不写。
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
from sr_od.application.currency_war.kernel.cw_screen_report.invest_strategy import (
    CwScreenInvestStrategyObs,
    report_screen_invest_strategy_obs,
)
from sr_od.application.currency_war.obs.cw_invest_strategy_obs import (
    A_STRATEGY_NAMES_BAND,
    A_STRATEGY_NAMES_BAND_GROUPED,
    INVEST_STRATEGY_SCREEN,
    InvestStrategyFrameReading,
    read_invest_strategy_frame,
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

#: 回执原因:画面档缺卡名带或卡区(配置问题),名单没有格可写。
STRATEGY_AREAS_MISSING_REASON: str = '投资策略画面档缺卡名带或卡区区域，本帧的名单没写'

#: 给 agent 看的字段说明(键集 = ``invest_strategy_extras_of`` 返回的键集)。
INVEST_STRATEGY_EXTRAS_DOC: dict[str, str] = {
    'strategies': '候选策略卡 list(恒三项),按画面从左到右,每项 {slot, name, refresh_count, cx, cy}:'
                  'slot 从 1 数(选卡动作 op 的 param.slot 直接用它);'
                  'name 为画面上的原样名(对不上名单的格在里面,看回执 unknown_slots.options;'
                  '整格没读到字的格 name 是 null、坐标取卡区中心);'
                  'refresh_count 为该卡剩余刷新次数(读不到是 null;分组形态下一次刷新刷整组,同组各卡是同一个数);'
                  'cx, cy 是这一张卡的点击坐标(点卡名才选中)。'
                  '画面档缺卡名带或卡区(配置问题)时 strategies 和 strategy_groups 都是空表,不是三项都在。'
                  '名字对应的效果用 MCP cw_invest_lookup 查。',
    'strategy_groups': '分组形态的分组 list(左组「选择一个」一张卡、右组「两个都带走」两张卡),按画面从左到右,'
                       '每项 {slot, title, card_slots}:slot 是组的序号(从 1 数);title 是组标题;'
                       'card_slots 是组里各张卡的卡位(和 strategies 每项的 slot 是同一个编号,按画面物理卡位恒定)。'
                       '选「两个都带走」组里任意一张,两张一起生效。不是分组形态是 []。',
}


@dataclass
class InvestStrategyObservation:
    """投资策略一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: InvestStrategyFrameReading = field(
        default_factory=InvestStrategyFrameReading)
    #: 上报用的载荷(模拟后端的生成器产的也是它)。``options`` 是 (名字, 文字框中心 x, 名字带中心 y)
    #: 三元组,名字逐格给:认不出的格(对不上名单,或整格没读到字)是 ``CANDIDATE_UNKNOWN``。
    #: 画面档缺卡名带或卡区(配置问题)时是 ``None``:名单没有格可写,交回失败原因。
    invest_strategy: CwScreenInvestStrategyObs | None = None
    #: 这一帧的名单写没写进对局状态(实时帧、有对局上下文才写)。
    reported: bool = False

    @property
    def areas_missing(self) -> bool:
        """画面档缺卡名带或卡区(配置问题):读数为空,名单没有格可写。"""
        return not self.reading.resolved

    @property
    def names_written(self) -> tuple[str, ...]:
        """这一帧写进对局状态的名单(认不出的格是标记);没写 = 空元组。"""
        if self.invest_strategy is None:
            return ()
        return tuple(name for name, _x, _y in self.invest_strategy.options)

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """写进对局状态的名单里认不出的格位(1 基卡位,恒等于画面物理卡位)。"""
        return candidate_unknown_slots(list(self.names_written))

    @property
    def names_unlisted(self) -> bool:
        """名单里有认不出的格(对不上名单,或整格没读到字)。
        一条龙的画面 op 据此以失败结束这次访问、交回主循环重新读屏;agent 这边名单照写,看回执的 ``options``。"""
        return bool(self.unknown_slots)


def invest_strategy_extras_of(reading: InvestStrategyFrameReading,
                              points: list[tuple[int, int]] | None = None) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 strategies=[{slot, name, refresh_count, cx, cy}]
    和 strategy_groups=[{slot, title, card_slots}])。

    ``name`` = 画面上的原样名;整格没读到字的格照列、名字给空(画面档建了逐卡区,格号与坐标都有依据)。
    画面档缺卡名带或卡区(配置问题)时 ``strategies`` 是空表。
    ``points`` = 上报载荷里的点击点(与 ``reading.resolved`` 同长同序);给了就随每张卡输出
    ``cx`` / ``cy``。没给(画面档缺区域、或调用方只有读数)就没有这两个键。
    """
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    refresh_slots = reading.refresh_slots
    strategies: list[dict] = []
    for slot_no, r in enumerate(reading.resolved, 1):
        r_slot = refresh_slots[slot_no - 1] if slot_no - 1 < len(refresh_slots) else None
        refresh_count = r_slot[0] if r_slot is not None else None
        if points is not None and slot_no <= len(points):
            cx, cy = points[slot_no - 1]
            strategies.append(indexed_point_item(
                slot_no, cx, cy, name=r.raw or None, refresh_count=refresh_count))
        else:
            strategies.append(indexed_item(
                slot_no, name=r.raw or None, refresh_count=refresh_count))
    return {
        'strategies': strategies,
        'strategy_groups': [
            indexed_item(no, title=title, card_slots=list(cards))
            for no, (title, cards) in enumerate(reading.groups, 1)],
    }


#: 选卡时点的是卡名行:点卡名才选中(点图标、点卡底都不选中,确认钮会灰着)。
#: 常规形态和分组形态的卡名不在同一高度,按形态用读数模块的两个卡名带常量。


def _card_points(ctx: SrContext, click_x: list[int],
                 grouped: bool = False) -> list[tuple[int, int]] | None:
    """每张卡的点击点:x = 各卡位的横向坐标(认一遍给的:读到字的格是卡名文字框中心,
    没读到字的格是卡区中心),y = 当前形态卡名带的中心(常规形态「区域-卡名行」,
    分组形态「区域-卡名行-带走形态」)。这个画面点卡名才选中、点图标不选中,
    所以没读到字的格纵向也不能取卡区中心。
    卡名带没建档 → None:这一帧不给坐标,动作 op 走「坐标未就绪」的失败。
    """
    band = A_STRATEGY_NAMES_BAND_GROUPED if grouped else A_STRATEGY_NAMES_BAND
    row = area_center(ctx, band, INVEST_STRATEGY_SCREEN)
    if row is None:
        return None
    return [(int(x), int(row.y)) for x in click_x]


def observe_invest_strategy_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> InvestStrategyObservation:
    """从一张投资策略画面截图读出全部读数,并写进状态容器;画面 op 与画面观察器(``analyze_screen``)调的都是它,识别的底层只有它。调用方必须给已经确认在投资策略画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。
    名单每帧都写:认不出的格写标记(对不上名单,或整格没读到字按卡区对位);分组不再因为「没读全」不写,分组照写;逐卡刷新次数按卡名记账,认不出的格挂不上名字跳过不写。画面档缺卡名带或卡区 = 配置问题,名单没有格可写,载荷为 ``None``、交回失败原因。
    ``session`` 为 ``None`` = 没有对局上下文,不为空且读到了读数 → 调 ``report_screen_invest_strategy_obs``:逐格名字写 ``invest_strategy_opts``(认不出的格是标记),点击点写 ``invest_strategy_opts_xy``,逐卡次数写 ``strategy_refresh_left``(认不出的格与读缺的格不写),分组写 ``invest_strategy_groups``。
    历史图(调用方传图片路径读的图)按「没有对局上下文」处理:读数照出,一步都不写——一张旧图的读数不属于正在跑的那一局。
    """
    if session is not None and not frame_is_live():
        session = None
    obs = InvestStrategyObservation()
    obs.reading = read_invest_strategy_frame(ctx, screen)
    reading = obs.reading
    if not reading.resolved:
        return obs
    grouped = bool(reading.groups)
    points = _card_points(ctx, reading.click_x, grouped=grouped)
    row_y: int = 0
    if points is not None:
        row_y = points[0][1]
    # 上报载体的 options 是 (名字, 文字框中心 x, 名字带中心 y) 三元组;名字逐格给,认不出的格是标记;
    # 整格没读到字的格 x 取卡区中心(点击有依据),y 恒取卡名带中心(点卡名才选中)。
    options = [(r.canon, x, row_y)
               for r, x in zip(reading.resolved, reading.click_x, strict=True)]
    obs.invest_strategy = CwScreenInvestStrategyObs(
        entry_ok=True,
        options=options,
        refresh_slots=list(reading.refresh_slots),
        groups=tuple(reading.groups),
        points=points,
        screen=screen)
    if session is not None:
        gs = gs_of_ctx(ctx, session)
        previous = gs.invest_strategy_opts.value
        written = [name for name, _x, _y in options]
        replaced_known = candidate_replaced_known(previous, written, by_slot=True)
        # ===== 上报:写语句只在这里 =====
        report_screen_invest_strategy_obs(gs, obs.invest_strategy)
        obs.reported = True
        note_unknown_candidates(
            'invest_strategy_opts',
            ';'.join(f'第{i}格' + (f'(原文「{r.raw}」)' if r.raw else '(没读到字)')
                     for i, r in enumerate(reading.resolved, 1)
                     if r.tier == SLOT_UNKNOWN),
            unknown_slots=obs.unknown_slots, previous=previous,
            replaced_known=replaced_known, screen=screen)
    return obs


class InvestStrategyObserver(CwScreenObserverBase[InvestStrategyObservation]):
    """投资策略画面(``货币战争-投资策略``)的观察器:调同一个底层函数。"""

    screen_name: str = INVEST_STRATEGY_SCREEN
    extras_doc: dict[str, str] = INVEST_STRATEGY_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> InvestStrategyObservation:
        """调 :func:`observe_invest_strategy_screen` 一次,返回观察载体。"""
        return observe_invest_strategy_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: InvestStrategyObservation) -> str | None:
        """名单每帧都写(认不出的格写标记);画面档缺卡名带或卡区(配置问题)时名单没写,回执带原因。"""
        if obs.areas_missing:
            return STRATEGY_AREAS_MISSING_REASON
        return None

    def unknown_slots_of(
        self, obs: InvestStrategyObservation,
    ) -> dict[str, list[int] | None] | None:
        """这一帧写进对局状态的名单里认不出的格位(1 基卡位);这一帧没写 = None。"""
        if not obs.reported:
            return None
        return {'options': list(obs.unknown_slots)}

    def extras_of(self, obs: InvestStrategyObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        points = (obs.invest_strategy.points
                  if obs.invest_strategy is not None else None)
        return invest_strategy_extras_of(obs.reading, points)
