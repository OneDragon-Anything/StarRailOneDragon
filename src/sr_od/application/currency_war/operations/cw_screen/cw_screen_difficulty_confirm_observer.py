"""难度确认画面的观察函数与画面观察器:从一张截图读出职级、档位与敌人难度,交给 agent。

模块级函数 :func:`observe_difficulty_confirm_screen` 是识别的底层函数——MCP 的画面观察器
(``analyze_screen`` 在难度确认画面上的入口)调它一次:认一遍
(``read_difficulty_confirm_frame``:当前职级代号 + 焦点带档位序号 + 底部敌人难度)。
它不写对局状态:这个画面在开局前切换和确认难度,尚未开始对局,回执照实说「没写」并带原因。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.obs.cw_difficulty_confirm_obs import (
    DIFFICULTY_CONFIRM_SCREEN,
    read_difficulty_confirm_frame,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.obs.cw_difficulty_confirm_obs import (
        DifficultyConfirmFrameReading,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因,一句,由本模块的观察器产生。
NOT_IN_STATE_REASON: str = '难度确认的读数不写进对局状态，看读数就行'

#: 给 agent 看的字段说明(键集 = ``difficulty_confirm_extras_of`` 返回的键集)。
DIFFICULTY_CONFIRM_EXTRAS_DOC: dict[str, str] = {
    'rank': '当前职级代号 str(画面左上,如「A5」「A6」「A8」);读不到是 null。',
    'tier': '焦点带当前选中档位的序号 int(如 3、4、5、40);停在晋升赛等非数字档或读不到是 null。',
    'enemy_difficulty': '底部「敌人难度」数值 int(随当前选中档变化,如 35、36);读不到是 null。',
}


@dataclass
class DifficultyConfirmObservation:
    """难度确认画面一帧的观察载体:读数。"""

    #: 这一帧的全部读数。
    reading: DifficultyConfirmFrameReading


def difficulty_confirm_extras_of(obs: DifficultyConfirmObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:职级、档位序号、敌人难度。"""
    r = obs.reading
    return {
        'rank': r.rank,
        'tier': r.tier,
        'enemy_difficulty': r.enemy_difficulty,
    }


def observe_difficulty_confirm_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> DifficultyConfirmObservation:
    """从一张难度确认截图读出全部读数。不写对局状态。

    MCP 的画面观察器(``analyze_screen`` 在难度确认画面上的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。

    它只做一步:认一遍(:func:`read_difficulty_confirm_frame`)。读区没建档时对应字段留 ``None``,
    记一条告警。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;这里不用它,留着是为了和其他画面的底层函数同一个样子。

    Returns:
        观察载体:读数。
    """
    reading = read_difficulty_confirm_frame(ctx, screen)
    if reading.areas_missing:
        log.warning('[cw][difficulty-confirm] 难度确认的读区没建档,这一帧读不到它们: %s',
                    reading.areas_missing)
    return DifficultyConfirmObservation(reading=reading)


class DifficultyConfirmObserver(CwScreenObserverBase[DifficultyConfirmObservation]):
    """难度确认画面(``货币战争-难度确认``)的观察器:调底层函数,不写状态。"""

    screen_name: str = DIFFICULTY_CONFIRM_SCREEN
    extras_doc: dict[str, str] = DIFFICULTY_CONFIRM_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> DifficultyConfirmObservation:
        """调 :func:`observe_difficulty_confirm_screen` 一次,返回观察载体。"""
        return observe_difficulty_confirm_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: DifficultyConfirmObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return NOT_IN_STATE_REASON

    def extras_of(self, obs: DifficultyConfirmObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return difficulty_confirm_extras_of(obs)
