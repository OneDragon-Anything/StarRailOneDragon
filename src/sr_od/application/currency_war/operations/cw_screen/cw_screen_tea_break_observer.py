"""幕后茶歇画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_tea_break_screen` 是识别的底层函数——画面 op(``CwScreenTeaBreak``,同目录
cw_screen_tea_break.py)与画面观察器(``analyze_screen`` 在幕后茶歇画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_tea_break_obs``(``read_tea_break_frame``);
本函数负责编排,和把读数写进状态容器。

选卡、点按钮、确认是动作,留在画面 op 的节点。画面有两态(首页双卡 / 分支选项),态由读数给出,
调用方按态路由。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.tea_break import (
    CwScreenTeaBreakObs,
    report_screen_tea_break_obs,
)
from sr_od.application.currency_war.obs.cw_tea_break_obs import (
    KIND_UNKNOWN,
    TeaBreakFrameReading,
    read_tea_break_frame,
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
TITLE_UNREAD_REASON: str = '没读到茶歇标题，分不清是首页还是分支，本帧的状态不可用'
OPTIONS_UNREAD_REASON: str = '没读到茶歇的选项，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``tea_break_extras_of`` 返回的键集)。
TEA_BREAK_EXTRAS_DOC: dict[str, str] = {
    'kind': '画面态:home = 首页双卡(点卡上按钮进分支)/ branch = 分支选项(选项三选一后点确认);'
            '标题读缺是 null(分不清是首页还是分支)。',
    'options': '选项 list,画面从上到下(分支态)或从左到右(首页态),每项 {slot, text, cx, cy}:'
               'slot 从 1 数;text = 选项文字(游戏原文,没有标准名单);'
               'cx/cy = 点击坐标(1080p 像素;分支态 = 选项卡中心,首页态 = 卡上按钮中心)。'
               '没读到是 null,不是空列表(标题读缺、态没判出来时也是 null)。',
}


@dataclass
class TeaBreakObservation:
    """幕后茶歇一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: TeaBreakFrameReading
    #: 上报用的载荷。标题读缺 / 选项读缺时是 ``None``。
    tea_break: CwScreenTeaBreakObs | None

    @property
    def title_unread(self) -> bool:
        """标题词面读缺,分不清态。"""
        return self.reading.kind == KIND_UNKNOWN

    @property
    def options_unread(self) -> bool:
        """态判出来了,但选项一个都没读到。"""
        return self.reading.kind != KIND_UNKNOWN and not self.reading.units


def tea_break_extras_of(reading: TeaBreakFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 options=[{slot, text, cx, cy}])。
    空值两态:标题读缺 kind 是 null;选项没读到(标题读缺、态没判出来时选项不读,也是没读到)是 null。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

    return {
        'kind': (reading.kind or None),
        'options': ([
            indexed_point_item(slot_no, (r[0] + r[2]) // 2, (r[1] + r[3]) // 2, text=t)
            for slot_no, (t, r) in enumerate(reading.units, 1)] or None),
    }


def observe_tea_break_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> TeaBreakObservation:
    """从一张幕后茶歇截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在幕后茶歇画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在幕后茶歇画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_tea_break_frame` 读这一帧的全部读数(标题态 + 按态读选项)。
    2. 上报:标题读缺 / 选项读缺 → 什么都不写,交回失败(错态或空选项写进状态会让决策盲点;
       bot 的画面 op 收到以后这一轮失败,回主循环重新观察)。读到态与选项 → 交回载荷——
       ``session`` 不为空时调 ``report_screen_tea_break_obs``:选项文字写 ``tea_break_opts``、
       点击点(点击框中心)写 ``tea_break_opts_xy``(同门同写;选卡动作从这里取坐标)。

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
        观察载体:读数、上报用的载荷。标题读缺看 ``title_unread``,选项读缺看 ``options_unread``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_tea_break_frame(ctx, screen)
    obs = TeaBreakObservation(reading=reading, tea_break=None)
    if obs.title_unread or obs.options_unread:
        log.warning('[cw-tea] 茶歇观察失败,本帧不写状态: kind=%r units=%d',
                    reading.kind, len(reading.units))
        return obs
    obs.tea_break = CwScreenTeaBreakObs(on_screen=True, options=list(reading.units),
                                        screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_tea_break_obs(gs_of_ctx(ctx, session), obs.tea_break)
    return obs


class TeaBreakObserver(CwScreenObserverBase[TeaBreakObservation]):
    """幕后茶歇(``货币战争-幕后茶歇``)的观察器:调同一个底层函数。"""

    screen_name: str = '货币战争-幕后茶歇'
    extras_doc: dict[str, str] = TEA_BREAK_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> TeaBreakObservation:
        """调 :func:`observe_tea_break_screen` 一次,返回观察载体。"""
        return observe_tea_break_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: TeaBreakObservation) -> str | None:
        """标题读缺、选项读缺的那一帧没写;读数照样给 agent。"""
        if obs.title_unread:
            return TITLE_UNREAD_REASON
        if obs.options_unread:
            return OPTIONS_UNREAD_REASON
        return None

    def extras_of(self, obs: TeaBreakObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return tea_break_extras_of(obs.reading)
