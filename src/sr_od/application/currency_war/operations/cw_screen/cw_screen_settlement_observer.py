"""结算画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_settlement_screen` 是识别的底层函数——MCP 的画面观察器(``analyze_screen`` 在
结算画面上写状态的入口)调它一次:认一遍(``read_settlement_frame``)、读一次右上角金币、上报
(:func:`report_settlement_frame`)。bot 这边读结算画面的是战斗等待状态机
(``CwScreenBattleWait._record_round_outcome``):它调的是同两个零件——认一遍、上报——中间夹着只有
bot 才有的事(拼遥测行、把第一页暂存的进度并进去、用带稳定门的读法读金币),所以它不调底层函数、
自己把两个零件连起来。读画面的代码在 ``obs/cw_settlement_obs``;本模块负责上报,和把读数拼成给
agent 看的结果。

结算有三类画面:「货币战争-结算」(带「继续挑战」的那一页)、「货币战争-结算-失败」(败局页)、
「货币战争-挑战失败」(团灭页),三类画面登记的是同一个读法。推进结算页(点「继续挑战」
「前往结算」)是动作,不在底层函数里。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    apply_settlement_cover,
    gs_of_ctx,
)
from sr_od.application.currency_war.obs.cw_settlement_obs import (
    CHALLENGE_FAILED_SCREEN,
    SETTLE_VERDICT_FAILED,
    SETTLEMENT_FAIL_SCREEN,
    SETTLEMENT_SCREEN,
    SettlementFrameReading,
    read_settle_gold,
    read_settlement_frame,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)
from sr_od.context.frame_source import frame_is_live

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.kernel.cw_performance import RoundOutcome
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因,一句,由本模块的观察器产生。
NOTHING_READ_REASON: str = '结算画面上什么都没读到，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``settlement_extras_of`` 返回的键集)。
SETTLEMENT_EXTRAS_DOC: dict[str, str] = {
    'hp_after': '战后小队生命值 int;「挑战失败」(团灭)是 0;这一页没有这个数时是 null。',
    'verdict': '"win" = 挑战成功(把敌人杀光了)/ "ended" = 挑战结束(没杀光,对局继续;'
               '可能掉了血,看 hp_after)/ "failed" = 挑战失败(团灭,对局结束)/ null = 标题没读到。',
    'is_failed': '是不是「挑战失败」(团灭)bool;由 verdict 推出来。',
    'streak': '连胜连败 int,带正负号(连胜是正数,连败是负数);这一页没有这一行时是 null。',
    'progress_delta': '挑战进度变了多少 int(只有败局页有,输了是负数);没有是 null。',
    'plane': '结算画面标题下面「X-Y」里的位面 int;没读到是 null。',
    'round': '结算画面标题下面「X-Y」里的轮次 int;没读到是 null。',
    'gold': '右上角金币数 int;读不到是 null。',
    'level': '等级 int(「Lv.5」的 5);这一页没有是 null。',
    'xp': '经验 [当前, 升级需要] 两个 int;这一页没有是 null。',
}


@dataclass
class SettlementObservation:
    """结算画面一帧的观察载体:读数,和右上角金币。"""

    #: 这一帧的全部读数。
    reading: SettlementFrameReading
    #: 右上角金币数(读一次,不带稳定门;读不到是 ``None``)。
    gold: int | None = None

    @property
    def nothing_read(self) -> bool:
        """这一帧连标题、生命值、连胜、进度都没读到,金币也没读到(上报时什么都没得写,按「没写」报)。

        等级和经验不算:它们的样子(「Lv.5」「4/20」)在别的画面上也有,单读到它们说明不了这是结算画面。
        """
        r = self.reading
        return (r.verdict is None and r.hp_after is None and r.streak is None
                and r.progress_delta is None and self.gold is None)


def settlement_extras_of(obs: SettlementObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    r = obs.reading
    return {
        'hp_after': r.hp_after,
        'verdict': r.verdict,
        'is_failed': r.verdict == SETTLE_VERDICT_FAILED,
        'streak': r.streak,
        'progress_delta': r.progress_delta,
        'plane': r.plane_round[0] if r.plane_round is not None else None,
        'round': r.plane_round[1] if r.plane_round is not None else None,
        'gold': obs.gold,
        'level': r.level,
        'xp': list(r.xp) if r.xp is not None else None,
    }


def report_settlement_frame(gs: GameState, reading: SettlementFrameReading, *,
                            gold: int | None = None,
                            outcome: RoundOutcome | None = None,
                            note: str = '') -> None:
    """上报:把一帧的结算读数写进状态容器。结算真值(生命值、连胜、胜负、进度、金币、等级、经验)
    只从这里写进去,bot 和 MCP 两条路都调它。

    生命值要过置信度门才写(读不到的不写,不拿 0 冒充);其余读数读不到的不写。
    ``outcome`` 是 bot 拼出来的遥测行:bot 跨两页记账,胜负和进度可能在那一行上被补过
    (第一页的进度并进来、按进度符号定胜负),给了就用那一行上的这两样,不给就用读数里的。
    ``note`` 是结算记录行的注记,缺省写 ``battle_done:<节点类型>``(节点类型读不到时写「未知」)。
    写进台账的来源名沿用自动流程里读这个画面的类名(``apply_settlement_cover`` 里定死的),
    MCP 这条路写的行靠来源名后面的 ``@mcp`` 后缀区分。
    """
    from sr_od.application.currency_war.kernel.cw_performance import (
        HP_CONFIDENCE_THRESHOLD,
    )
    killed = reading.killed if outcome is None else outcome.killed
    progress_delta = (reading.progress_delta if outcome is None
                      else outcome.progress_delta)
    apply_settlement_cover(
        gs,
        hp_after=(reading.hp_after
                  if reading.hp_confidence >= HP_CONFIDENCE_THRESHOLD else None),
        streak_after=reading.streak,
        killed=killed,
        progress_delta=progress_delta,
        gold=gold,
        level=reading.level,
        xp=reading.xp,
        note=note or f'battle_done:{reading.node_type or "未知"}')


def observe_settlement_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> SettlementObservation:
    """从一张结算画面截图读出全部读数,并写进状态容器。

    MCP 的画面观察器(``analyze_screen`` 在结算画面上写状态的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。

    它做三步:

    1. 认一遍:调 :func:`read_settlement_frame` 读这一帧的全部读数。
    2. 读右上角金币:调 :func:`read_settle_gold` 一次。
    3. 上报:``session`` 不为空、并且这一帧读到了东西时调 :func:`report_settlement_frame`——
       生命值过置信度门写 ``hp``,连胜(带正负号)写 ``streak``,胜负和进度写进结算记录,金币、等级、经验
       读到了才写。什么都没读到的那一帧不写。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、右上角金币。什么都没读到看 ``nothing_read``。
    """
    if session is not None and not frame_is_live():
        session = None
    round_caps = None
    if session is not None:
        round_caps = gs_of_ctx(ctx, session).node_seq_by_plane.value
    reading = read_settlement_frame(ctx, screen, round_caps=round_caps)
    gold = read_settle_gold(ctx, screen)
    obs = SettlementObservation(reading=reading, gold=gold)
    if session is not None and not obs.nothing_read:
        # ===== 上报:写语句只在这里 =====
        report_settlement_frame(gs_of_ctx(ctx, session), reading, gold=gold)
    return obs


class SettlementObserver(CwScreenObserverBase[SettlementObservation]):
    """结算画面(``货币战争-结算``,带「继续挑战」的那一页)的观察器:调底层函数。"""

    screen_name: str = SETTLEMENT_SCREEN
    extras_doc: dict[str, str] = SETTLEMENT_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> SettlementObservation:
        """调 :func:`observe_settlement_screen` 一次,返回观察载体。"""
        return observe_settlement_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: SettlementObservation) -> str | None:
        """什么都没读到的那一帧没写;读数(都是空)照样给 agent。"""
        return NOTHING_READ_REASON if obs.nothing_read else None

    def extras_of(self, obs: SettlementObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return settlement_extras_of(obs)


class SettlementFailObserver(SettlementObserver):
    """败局页(``货币战争-结算-失败``)的观察器:读法、上报和上一页是同一套。"""

    screen_name: str = SETTLEMENT_FAIL_SCREEN


class ChallengeFailedObserver(SettlementObserver):
    """团灭页(``货币战争-挑战失败``)的观察器:读法、上报和上一页是同一套。"""

    screen_name: str = CHALLENGE_FAILED_SCREEN
