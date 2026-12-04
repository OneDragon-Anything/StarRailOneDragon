"""投资策略画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_invest_strategy_screen` 是识别的底层函数——画面 op(``CwScreenInvestStrategy``,同目录
cw_screen_invest_strategy.py)与画面观察器(``analyze_screen`` 在投资策略画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_invest_strategy_obs``(``read_invest_strategy_frame``);
本函数负责编排,和把读数写进状态容器。

画面刚淡入时标志还找不到、要等一下重找的那一段是画面 op 的事,不在底层函数里:调用方给进来的必须是
已经确认在投资策略画面上的那一帧。选卡、刷新是动作,也留在画面 op 的决策节点。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_screen_report.invest_strategy import (
    CwScreenInvestStrategyObs,
    report_screen_invest_strategy_obs,
)
from sr_od.application.currency_war.obs.cw_invest_strategy_obs import (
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

#: 回执原因,两句,都由本模块的观察器产生。
STRATEGY_NAMES_UNREAD_REASON: str = '没读到策略卡的名字，本帧的状态不可用'
STRATEGY_NAMES_UNLISTED_REASON: str = '策略卡的名字对不上名单，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``invest_strategy_extras_of`` 返回的键集)。
INVEST_STRATEGY_EXTRAS_DOC: dict[str, str] = {
    'strategies': '候选策略卡 list(最多三张),按画面从左到右,每项 {slot, name, refresh_count, cx, cy}:'
                  'slot 从 1 数(选卡动作 op 的 param.slot 直接用它);name 为画面上的写法;'
                  'refresh_count 为该卡剩余刷新次数(读不到是 null);cx, cy 是这一张卡的点击坐标'
                  '(点卡名才选中)。一张都没读到是 []。名字对应的效果用 MCP cw_invest_lookup 查。',
}


@dataclass
class InvestStrategyObservation:
    """投资策略一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: InvestStrategyFrameReading
    #: 上报用的载荷(模拟后端的生成器产的也是它)。没读到卡名时是空候选的载荷;读到了但对不上名单时是 ``None``。
    invest_strategy: CwScreenInvestStrategyObs | None

    @property
    def names_unread(self) -> bool:
        """一张卡的名字都没读到。"""
        return not self.reading.options

    @property
    def names_unlisted(self) -> bool:
        """读到了卡名,但归一失败(有的对不上名单,或者两张对上了同一个名字):这一帧观察失败。"""
        return bool(self.reading.options) and self.reading.options_canonical is None


def invest_strategy_extras_of(reading: InvestStrategyFrameReading,
                              points: list[tuple[int, int]] | None = None) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 strategies=[{slot, name, refresh_count, cx, cy}])。

    ``points`` = 上报载荷里的点击点(与 ``reading.options`` 同长同序);给了就随每张卡输出
    ``cx`` / ``cy``。没给(画面档缺区域、或调用方只有读数)就没有这两个键。
    """
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    refresh_slots = reading.refresh_slots
    strategies: list[dict] = []
    for slot_no, (name, _x, _y) in enumerate(reading.options, 1):
        r_slot = refresh_slots[slot_no - 1] if slot_no - 1 < len(refresh_slots) else None
        refresh_count = r_slot[0] if r_slot is not None else None
        if points is not None and slot_no <= len(points):
            cx, cy = points[slot_no - 1]
            strategies.append(indexed_point_item(
                slot_no, cx, cy, name=name, refresh_count=refresh_count))
        else:
            strategies.append(indexed_item(slot_no, name=name, refresh_count=refresh_count))
    return {'strategies': strategies}


#: 选卡时点的那一行在画面档里的区域:点卡名才选中(点卡底、描述区不选中,确认钮会灰着)。
_CARD_CLICK_ROW_AREA: str = '区域-卡名行'


def _card_points(ctx: SrContext,
                 options: list[tuple[str, int, int]]) -> list[tuple[int, int]] | None:
    """每张卡的点击点:x = 卡名文字框中心横坐标(读数给的),y = 画面档「区域-卡名行」中心
    ——与画面 op 选卡用的点是同一个算法,动作 op 和 agent 点的都是它。

    区域没建档(档案损坏)→ None:这一帧不给坐标,动作 op 走「坐标未就绪」的失败。
    """
    row = area_center(ctx, _CARD_CLICK_ROW_AREA, INVEST_STRATEGY_SCREEN)
    if row is None:
        return None
    return [(int(x), int(row.y)) for _name, x, _y in options]


def observe_invest_strategy_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> InvestStrategyObservation:
    """从一张投资策略画面截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在投资策略画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在投资策略画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_invest_strategy_frame` 读这一帧的全部读数(卡名 + 归一 + 逐卡刷新次数)。
    2. 上报:读到了卡名但归一失败 → 什么都不写,交回失败(错名写进状态会一路传到选卡决策;bot 的画面 op
       收到以后这一轮失败,回主循环重新观察)。其余情况交回载荷——没读到卡名时是空候选的载荷,画面 op 的
       决策节点据此显式失败;``session`` 不为空且读到了卡名时调 ``report_screen_invest_strategy_obs``:
       卡名(名单里的规范名)写 ``invest_strategy_opts``,每张卡的点击点写 ``invest_strategy_opts_xy``,逐卡次数写 ``strategy_refresh_left``,某张卡的次数
       读不到时那一张不写。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、上报用的载荷。没读到卡名看 ``names_unread``,归一失败看 ``names_unlisted``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_invest_strategy_frame(ctx, screen)
    obs = InvestStrategyObservation(reading=reading, invest_strategy=None)
    if obs.names_unlisted:
        log.warning('[cw-strat] 卡名归一失败,本帧不写状态: %s', [n for n, _x, _y in reading.options])
        return obs
    canonical = reading.options_canonical or []
    obs.invest_strategy = CwScreenInvestStrategyObs(
        entry_ok=True,
        options=[(name, x, y) for name, x, y in canonical],
        refresh_slots=list(reading.refresh_slots),
        points=_card_points(ctx, [(name, x, y) for name, x, y in canonical]),
        screen=screen)
    if session is not None and not obs.names_unread:
        # ===== 上报:写语句只在这里 =====
        report_screen_invest_strategy_obs(gs_of_ctx(ctx, session), obs.invest_strategy)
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
        """没读到卡名、或者卡名对不上名单的那一帧没写;读数照样给 agent。"""
        if obs.names_unread:
            return STRATEGY_NAMES_UNREAD_REASON
        if obs.names_unlisted:
            return STRATEGY_NAMES_UNLISTED_REASON
        return None

    def extras_of(self, obs: InvestStrategyObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        points = (obs.invest_strategy.points
                  if obs.invest_strategy is not None else None)
        return invest_strategy_extras_of(obs.reading, points)
