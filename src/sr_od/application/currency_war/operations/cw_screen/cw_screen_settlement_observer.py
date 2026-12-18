"""结算画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。
``observe_settlement_screen`` 是 MCP 画面观察器调用的底层入口(认一遍、读右上角金币、上报);
bot 侧(战斗等待状态机)复用「认一遍 + 上报」两个零件但自己连接——中间夹着 bot 专属步骤
(拼遥测行、并第一页进度、带稳定门读金币)。读画面代码住 ``obs/cw_settlement_obs``。
三类结算画面(「货币战争-结算」「货币战争-结算-终局」「货币战争-挑战失败」)登记同一读法,
推进结算页是动作,不在底层函数里;演出页(「货币战争-结算-演出」,按钮还没出来的开场动画页)
是第四个登记的画面,只读不写、只交 ``progress_delta`` 一个键(见本文件末尾)。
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
    SETTLEMENT_ANIM_SCREEN,
    SETTLEMENT_FINAL_SCREEN,
    SETTLEMENT_SCREEN,
    SettlementFrameReading,
    read_settle_anim_progress_delta,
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
#: 本说明给两个画面共用:普通结算页(``货币战争-结算``,两种形态:标题「挑战成功」或「挑战结束」,
#: 布局一致)和挑战失败页(``货币战争-挑战失败``);哪个键在哪一形态的画面上没有,按形态写在各键里。
SETTLEMENT_EXTRAS_DOC: dict[str, str] = {
    'hp_after': '战后小队生命值 int;普通结算页两种形态都带这个数,「挑战失败」(团灭)是 0;null = 没读到。',
    'verdict': '"win" = 挑战成功(把敌人杀光了)/ "ended" = 挑战结束(没杀光,对局继续;'
               '可能掉了血,看 hp_after)/ "failed" = 挑战失败(团灭,对局结束)/ null = 标题没读到。',
    'is_failed': '是不是「挑战失败」(团灭)bool;由 verdict 推出来,verdict 是 null(标题没读到)时它也是 null。',
    'streak': '连胜连败 int,带正负号(连胜是正数,连败是负数);普通结算页两种形态都带这一行,挑战失败页没有这一行,是 null。',
    'progress_delta': '挑战进度变了多少 int(输了是负数;这一行只有终局页的败局形态有);'
                      '普通结算页和挑战失败页的画面上都没有这一行,是 null。',
    'plane': '结算画面标题下面「X-Y」里的位面 int;普通结算页两种形态都带,挑战失败页没有这个数,是 null。',
    'round': '结算画面标题下面「X-Y」里的轮次 int;普通结算页两种形态都带,挑战失败页没有这个数,是 null。',
    'gold': '右上角金币数 int;普通结算页两种形态都带,挑战失败页没有,是 null。',
    'level': '等级 int(「Lv.5」的 5);从等级六边形定点读(定点读不到时取整图文字识别的结果);'
             '普通结算页两种形态都带六边形,挑战失败页没有六边形,是 null;没读到也是 null。',
    'xp': '经验 [当前, 升级需要] 两个 int;从等级六边形定点读(定点读不到时取整图文字识别的结果);'
          '普通结算页两种形态都带六边形,挑战失败页没有六边形,是 null;没读到也是 null。',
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
        'is_failed': None if r.verdict is None else r.verdict == SETTLE_VERDICT_FAILED,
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
    """上报:把一帧结算读数写进状态容器,结算真值的唯一写入口(bot 与 MCP 两路都调)。生命值过
    置信度门才写(读不到不写,不拿 0 冒充),其余读数读不到不写。``outcome`` = bot 跨两页记账的
    遥测行(胜负/进度可能在行上被补过,给了优先用行上的);``note`` 缺省写 ``battle_done:<节点类型>``。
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
    """从一张结算画面截图读出全部读数,并写进状态容器;MCP 画面观察器调的就是这个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。``session`` 给 ``None`` =
    没有对局上下文;历史图(调用方传图片路径读的)同此处理——读数照出,一步都不写,旧图读数
    不属于正在跑的那一局。``screen`` = 画面(RGB,1920×1080)。返回观察载体:读数、右上角金币,
    什么都没读到看 ``nothing_read``。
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


#: 局终页给 agent 看的字段说明(键集 = ``SettlementFinalObserver.extras_of`` 返回的键集)。
#: 这一页不分输赢,读数也不带输赢;生命值、等级、经验不在本页识别范围。
SETTLEMENT_FINAL_EXTRAS_DOC: dict[str, str] = {
    'verdict': '"win" = 挑战成功(首领杀光的通关首屏)/ "ended" = 挑战结束(首领没杀光的通关首屏,或战败的败局页;'
               '不说明这一局是通关还是战败)/ null = 标题没读到。',
    'streak': '标题下面那一行的连胜数 int(「火热连胜×N」的 N,可以是 0);这一页没有这一行时是 null(败局页没有这一行)。',
    'progress_delta': '「挑战进度」那一带带正负号的数 int(战败的败局页上是负数,例:-22);没有是 null(通关首屏没有)。',
    'plane': '标题下面「X-Y」里的位面 int;没读到是 null。',
    'round': '标题下面「X-Y」里的轮次 int;没读到是 null。',
    'gold': '右上角金币数 int;读不到是 null。',
}


class SettlementFinalObserver(SettlementObserver):
    """局终页(``货币战争-结算-终局``,通关首屏和败局页是同一个画面)的观察器:
    读法、上报和普通结算页是同一套,给 agent 的读数只留本页识别范围内的六个键。"""

    screen_name: str = SETTLEMENT_FINAL_SCREEN
    extras_doc: dict[str, str] = SETTLEMENT_FINAL_EXTRAS_DOC

    def extras_of(self, obs: SettlementObservation) -> dict:
        """父类拼出十个键,只留本页识别范围内的六个。"""
        full = settlement_extras_of(obs)
        return {key: full[key] for key in SETTLEMENT_FINAL_EXTRAS_DOC}


class ChallengeFailedObserver(SettlementObserver):
    """团灭页(``货币战争-挑战失败``)的观察器:读法、上报和上一页是同一套。"""

    screen_name: str = CHALLENGE_FAILED_SCREEN


#: 回执原因,一句,由本模块的观察器产生(结算演出页)。
ANIM_NOT_IN_STATE_REASON: str = '结算演出的读数不写进对局状态，看读数就行'

#: 给 agent 看的字段说明(键集 = ``anim_extras_of`` 返回的键集,只有这一个键)。
SETTLE_ANIM_EXTRAS_DOC: dict[str, str] = {
    'progress_delta': '心形宝石右边带正负号的数 int(绿字是正数、红字是负数,例:2、-18;'
                      '右边没有时取心形宝石下面的)。这是屏幕上显示的「挑战进度」变化值,'
                      '不是这一场掉的生命值:动画没放完时它会变,不一定是这一场最后的数。'
                      '这一帧没有带正负号的数是 null。要知道这一场掉了多少生命值,不要用这个数,'
                      '看按钮是哪一个分两路。按钮是「继续挑战」的:等按钮出来,在结算页上拿 '
                      'hp_after 和打之前的生命值相减。按钮是「前往结算」的:终局页不读生命值,'
                      '照「货币战争-结算-终局」画面卡写的,到它的下一页看。',
}


@dataclass
class SettlementAnimObservation:
    """结算演出页一帧的观察载体:「挑战进度」旁带正负号的数(读不到是 ``None``)。"""

    #: 这一帧读到的变化值。
    progress_delta: int | None


def anim_extras_of(obs: SettlementAnimObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    return {'progress_delta': obs.progress_delta}


def observe_settlement_anim_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> SettlementAnimObservation:
    """从一张结算演出页截图读出「挑战进度」变化值。不写对局状态:MCP 画面观察器调的就是
    这个函数,回执照实说「没写」并带这个画面的原因(读法见
    :func:`read_settle_anim_progress_delta`,理由是演出页的数是动画进行中的值,不是结算真值)。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。
    ``session`` 不用它,留着是为了和其他画面的底层函数同一个样子。
    ``screen`` = 画面(RGB,1920×1080)。
    """
    return SettlementAnimObservation(
        progress_delta=read_settle_anim_progress_delta(ctx, screen))


class SettlementAnimObserver(CwScreenObserverBase[SettlementAnimObservation]):
    """结算演出页(``货币战争-结算-演出``,按钮还没出来的开场动画页)的观察器:
    调底层函数一次,不写状态。"""

    screen_name: str = SETTLEMENT_ANIM_SCREEN
    extras_doc: dict[str, str] = SETTLE_ANIM_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> SettlementAnimObservation:
        """调 :func:`observe_settlement_anim_screen` 一次,返回观察载体。"""
        return observe_settlement_anim_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: SettlementAnimObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return ANIM_NOT_IN_STATE_REASON

    def extras_of(self, obs: SettlementAnimObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return anim_extras_of(obs)
