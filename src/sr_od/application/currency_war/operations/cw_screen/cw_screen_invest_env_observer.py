"""投资环境画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。
observe_invest_env_screen 是识别的底层函数,画面 op(CwScreenInvestEnv)与画面观察器(analyze_screen 在本画面写状态的入口)调的都是它,识别只有这一段;
读画面的代码在 obs/cw_invest_env_obs(read_invest_env_frame),本函数负责编排与写状态容器。
选卡、刷新是动作,不在底层函数里:留在画面 op 的决策节点。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    CANDIDATE_UNKNOWN,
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
from sr_od.application.currency_war.kernel.cw_screen_report.invest_env import (
    CwScreenInvestEnvObs,
    report_screen_invest_env_obs,
)
from sr_od.application.currency_war.obs.cw_invest_env_obs import (
    INVEST_ENV_CARD_COUNT,
    INVEST_ENV_SCREEN,
    InvestEnvFrameReading,
    read_invest_env_frame,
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

#: 给 agent 看的字段说明(键集 = ``invest_env_extras_of`` 返回的键集)。
INVEST_ENV_EXTRAS_DOC: dict[str, str] = {
    'envs': '候选环境卡 list(恒三项),按画面从左到右,每项 {slot, name, cx, cy}:slot 从 1 数,'
            'name 为画面上的原样名(对不对得上名单看回执 unknown_slots.options,认不出的格在里面);'
            '整格没读到字的卡不列(一张都没读到时三项都在、name 是 null、没有坐标);'
            '画面档「读区-环境名横带」没建档(配置问题)时和一张都没读到分不开,一样列三项、name 是 null、没有坐标;'
            'cx, cy 是这一张卡的点击坐标(点卡名正下方的描述行才选中)。'
            '名字对应的效果用 MCP cw_invest_lookup 查。',
    'refresh_left': '整组刷新剩余次数 int(画面下方「剩余次数:N」,三张卡共用一个);0 = 用完了;'
                    '读不到是 null。',
}


@dataclass
class InvestEnvObservation:
    """投资环境一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: InvestEnvFrameReading = field(default_factory=InvestEnvFrameReading)
    #: 上报用的载荷(模拟后端的生成器产的也是它)。``options`` 是 (名字, 文字框中心 x) 二元组,名字逐格给:
    #: 认不出的格是 ``CANDIDATE_UNKNOWN``;一张都没读到时是 ``INVEST_ENV_CARD_COUNT`` 个 ``CANDIDATE_UNKNOWN``。
    invest_env: CwScreenInvestEnvObs | None = None
    #: 这一帧的名单写没写进对局状态(实时帧、有对局上下文才写)。
    reported: bool = False

    @property
    def names_unread(self) -> bool:
        """一张卡的名字都没读到。"""
        return self.reading.names_unread

    @property
    def names_written(self) -> tuple[str, ...]:
        """这一帧写进对局状态的名单(认不出的格是标记);没写 = 空元组。"""
        if self.invest_env is None:
            return ()
        return tuple(name for name, _x in self.invest_env.options)

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """写进对局状态的名单里认不出的格位(1 基卡位)。"""
        return candidate_unknown_slots(list(self.names_written))

    @property
    def names_unlisted(self) -> bool:
        """名单里有认不出的格(对不上名单,或整帧没读到字)。
        一条龙的画面 op 据此以失败结束这次访问、交回主循环重新读屏;agent 这边名单照写,看回执的 ``options``。"""
        return bool(self.unknown_slots)


def invest_env_extras_of(reading: InvestEnvFrameReading,
                         points: list[tuple[int, int]] | None = None) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(envs=[{slot, name, cx, cy}], 1 基 slot)。
    ``name``:画面上的原样名(本画面一直给原样名,对不对得上名单看回执的 ``unknown_slots.options``);
    整格没读到字的卡没有格号,不列。一张都没读到时列 ``INVEST_ENV_CARD_COUNT`` 项,
    名字都是空、没有坐标,和写进对局状态的名单、回执对得上。
    """
    from sr_od.application.currency_war.obs.cw_slot_schema import (
        indexed_item,
        indexed_point_item,
    )

    envs: list[dict] = []
    if not reading.options:
        envs = [indexed_item(slot_no, name=None)
                for slot_no in range(1, INVEST_ENV_CARD_COUNT + 1)]
    for slot_no, r in enumerate(reading.resolved, 1):
        name = r.raw or None
        if points is not None and slot_no <= len(points):
            cx, cy = points[slot_no - 1]
            envs.append(indexed_point_item(slot_no, cx, cy, name=name))
        else:
            envs.append(indexed_item(slot_no, name=name))
    return {
        'envs': envs,
        'refresh_left': reading.refresh[0] if reading.refresh is not None else None,
    }


#: 选卡时点的那一行在画面档里的区域:点卡名正下方的描述行才选中(点立绘会打开角色详情、不选中)。
_CARD_CLICK_ROW_AREA: str = '区域-卡牌描述行'


def _card_points(ctx: SrContext,
                 options: list[tuple[str, int]]) -> list[tuple[int, int]] | None:
    """每张卡的点击点:x = 卡名文字框中心横坐标(读数给的),y = 画面档「区域-卡牌描述行」
    中心——与画面 op 选卡用的点是同一个算法,动作 op 和 agent 点的都是它。

    区域没建档(档案损坏)→ None:这一帧不给坐标,动作 op 走「坐标未就绪」的失败。
    """
    row = area_center(ctx, _CARD_CLICK_ROW_AREA, INVEST_ENV_SCREEN)
    if row is None:
        return None
    return [(int(x), int(row.y)) for _name, x in options]


def observe_invest_env_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> InvestEnvObservation:
    """从一张投资环境画面截图读出全部读数,并写进状态容器(识别底层,画面 op 与画面观察器共用)。
    调用方必须给已经稳定的那一帧:本函数不停光标、不截图、不点击。
    名单每帧都写:认不出的格写标记;一张都没读到时写全部认不出,坐标伴随域写空。
    历史图(调用方传图片路径读的图)按「没有对局上下文」处理:读数照出,一步都不写。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;None = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、上报用的载荷。名单里有没有认不出的格看 names_unlisted,
        写没写看 reported。
    """
    if session is not None and not frame_is_live():
        session = None
    obs = InvestEnvObservation()
    obs.reading = read_invest_env_frame(ctx, screen)
    reading = obs.reading
    # 上报载体的 options 是 (名字, 文字框中心 x) 二元组,和模拟后端的生成器同一个形状;
    # 一张都没读到时没有 x,按 0 占位(上报函数只取名字,x 不进对局状态)。
    # 这个画面没有逐卡区,全部认不出时点不了任何一张:坐标整份给空,动作 op 走「坐标未就绪」。
    all_unknown = not reading.options
    pairs = ([(r.canon, x) for r, (_raw, x)
              in zip(reading.resolved, reading.options, strict=True)]
             or [(CANDIDATE_UNKNOWN, 0)] * INVEST_ENV_CARD_COUNT)
    obs.invest_env = CwScreenInvestEnvObs(
        hit=True, options=pairs, refresh=reading.refresh,
        points=None if all_unknown else _card_points(ctx, reading.options),
        screen=screen)
    if session is not None:
        gs = gs_of_ctx(ctx, session)
        previous = gs.invest_env_opts.value
        written = [name for name, _x in pairs]
        replaced_known = candidate_replaced_known(
            previous, written, by_slot=False)
        # ===== 上报:写语句只在这里 =====
        report_screen_invest_env_obs(gs, obs.invest_env)
        obs.reported = True
        note_unknown_candidates(
            'invest_env_opts',
            ';'.join(f'第{i}格' + (f'(原文「{r.raw}」)' if r.raw else '(没读到字)')
                     for i, r in enumerate(reading.resolved, 1)
                     if r.tier == SLOT_UNKNOWN),
            unknown_slots=obs.unknown_slots, previous=previous,
            replaced_known=replaced_known, screen=screen)
    return obs


class InvestEnvObserver(CwScreenObserverBase[InvestEnvObservation]):
    """投资环境画面(``货币战争-投资环境``)的观察器:调同一个底层函数。"""

    screen_name: str = INVEST_ENV_SCREEN
    extras_doc: dict[str, str] = INVEST_ENV_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> InvestEnvObservation:
        """调 :func:`observe_invest_env_screen` 一次,返回观察载体。"""
        return observe_invest_env_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: InvestEnvObservation) -> str | None:
        """名单每帧都写(认不出的格写标记),本画面没有自己的「没写」原因。"""
        return None

    def unknown_slots_of(
        self, obs: InvestEnvObservation,
    ) -> dict[str, list[int] | None] | None:
        """这一帧写进对局状态的名单里认不出的格位(1 基卡位);这一帧没写 = None。"""
        if not obs.reported:
            return None
        return {'options': list(obs.unknown_slots)}

    def extras_of(self, obs: InvestEnvObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        points = obs.invest_env.points if obs.invest_env is not None else None
        return invest_env_extras_of(obs.reading, points)
