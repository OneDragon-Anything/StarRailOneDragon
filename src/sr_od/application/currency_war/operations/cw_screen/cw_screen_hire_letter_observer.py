"""聘用书选择弹窗画面的观察函数与画面观察器:从一张截图读出全部读数,交给 agent。

模块级函数 :func:`observe_hire_letter_screen` 是识别的底层函数——MCP 的画面观察器(``analyze_screen`` 在
聘用书选择弹窗上的入口)调它一次:认一遍(``read_hire_letter_frame``:费用档 + 四张候选卡)。
它不写对局状态:状态容器里没有聘用书选择的字段,agent 每次看这个画面都重新读;回执照实说「没写」并带原因。
这个弹窗不在 bot 的分发清单里,bot 没有读它的地方。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.obs.cw_hire_letter_obs import (
    HIRE_LETTER_SCREEN,
    HireLetterFrameReading,
    cards_to_json,
    read_hire_letter_frame,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因,一句,由本模块的观察器产生。
NOT_IN_STATE_REASON: str = '聘用书选择的读数不写进对局状态，看读数就行'

#: 给 agent 看的字段说明(键集 = ``hire_letter_extras_of`` 返回的键集)。
HIRE_LETTER_EXTRAS_DOC: dict[str, str] = {
    'cost_tier': '标题里的费用档 int(「5费聘用书」→ 5);读不到是 null。',
    'cards': '候选卡 list,按画面从左到右。每张 {slot 第几张 int(从 1 数), '
             'name 角色名(名单里的规范名;对不上名单 = 识别原文;读不到是 null), '
             'traits 卡上写的羁绊名 list(名单里的规范名,对不上名单 = 原文;画面从上到下;'
             '没读到是 null,不是空列表), '
             'trial 是不是试用卡(试用标签没认出来时也是 false,拿不准看图), '
             'cx, cy 卡中心(点它 = 选中)}。候选卡区域没建档的位不出现在表里',
}


@dataclass
class HireLetterObservation:
    """聘用书选择弹窗一帧的观察载体:读数。"""

    #: 这一帧的全部读数。
    reading: HireLetterFrameReading


def hire_letter_extras_of(obs: HireLetterObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:费用档、候选卡(idx→slot, x/y→cx/cy)。
    空值两态:一张卡的羁绊标签没读到(卡上恒有羁绊)是 null,不是空列表。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

    r = obs.reading
    cards: list[dict] = []
    for c in cards_to_json(r.cards):
        cards.append(indexed_point_item(
            c['idx'], c['x'], c['y'],
            name=c['name'],
            traits=(c['traits'] or None),
            trial=c['trial'],
        ))
    return {
        'cost_tier': r.cost_tier,
        'cards': cards,
    }


def observe_hire_letter_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> HireLetterObservation:
    """从一张聘用书选择截图读出全部读数。不写对局状态。

    MCP 的画面观察器(``analyze_screen`` 在聘用书选择弹窗上的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。

    它只做一步:认一遍(:func:`read_hire_letter_frame`)。对局状态里没有聘用书选择的字段,
    ``session`` 给不给都不写。候选卡区域没建档时读数里少那一张卡,记一条告警。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;这里不用它,留着是为了和其他画面的底层函数同一个样子。

    Returns:
        观察载体:读数。
    """
    reading = read_hire_letter_frame(ctx, screen)
    if reading.areas_missing:
        log.warning('[cw][hire-letter] 聘用书选择的候选卡区域没建档,这一帧读不到它们: %s',
                    reading.areas_missing)
    return HireLetterObservation(reading=reading)


class HireLetterObserver(CwScreenObserverBase[HireLetterObservation]):
    """聘用书选择弹窗画面(``货币战争-备战-聘用书选择``)的观察器:调底层函数,不写状态。"""

    screen_name: str = HIRE_LETTER_SCREEN
    extras_doc: dict[str, str] = HIRE_LETTER_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> HireLetterObservation:
        """调 :func:`observe_hire_letter_screen` 一次,返回观察载体。"""
        return observe_hire_letter_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: HireLetterObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return NOT_IN_STATE_REASON

    def extras_of(self, obs: HireLetterObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return hire_letter_extras_of(obs)
