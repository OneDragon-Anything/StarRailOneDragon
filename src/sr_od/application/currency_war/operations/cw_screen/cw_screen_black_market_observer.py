"""黑市商店面板画面的观察函数与画面观察器:从一张截图读出全部读数,交给 agent。

模块级函数 :func:`observe_black_market_screen` 是识别的底层函数——MCP 的画面观察器(``analyze_screen`` 在
黑市商店面板上的入口)调它一次:认一遍(``read_black_market_frame``:金币余额 + 轮换商品 / 招牌商品的卡)。
它不写对局状态:状态容器里没有黑市商店的字段,agent 每次看这个画面都重新读;回执照实说「没写」并带原因。
bot 这边碰这个画面的只有收回面板的画面 op ``CwScreenBlackMarketClose``,它只点面板外的空白、不读商品。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import BLACK_MARKET_SCREEN_NAME
from sr_od.application.currency_war.obs.cw_black_market_obs import (
    BlackMarketFrameReading,
    cards_to_json,
    read_black_market_frame,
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
NOT_IN_STATE_REASON: str = '黑市商店的读数不写进对局状态，看读数就行'

#: 给 agent 看的字段说明(键集 = ``black_market_extras_of`` 返回的键集)。
BLACK_MARKET_EXTRAS_DOC: dict[str, str] = {
    'gold': '金币余额 int;读不到是 null。',
    'rotation': '「轮换商品」的商品卡 list(每个节点刷新;按画面从左到右)。每张 '
                '{slot 第几位 int(从 1 数), zone 所属分区("rotation"/"signature"), '
                'name 商品名(名单里的规范名;对不上名单 = 识别原文;读不到是 null), '
                'cost 金币价(读不到是 null), cx, cy 商品位中心(点它 = 购买), '
                'detail_cx, detail_cy 「详情」钮中心(点它 = 看效果;区域没建档是 null)}。'
                '轮换商品至少 1 格,一张都没读到是 null,不是空列表;'
                '现在画面档只建了第 1 位,二星 / 三星翡翠多出来的轮换位读不到,以画面为准',
    'signature': '「招牌商品」的商品卡 list(同一局不变),每张的结构同 rotation;现在最多 1 张;'
                 '没读到是 null,不是空列表',
}


@dataclass
class BlackMarketObservation:
    """黑市商店一帧的观察载体:读数。"""

    #: 这一帧的全部读数。
    reading: BlackMarketFrameReading


def _convert_black_market_cards(cards: list[dict]) -> list[dict]:
    """出口坐标键名统一:x/y → cx/cy, detail_x/detail_y → detail_cx/detail_cy。"""
    out: list[dict] = []
    for c in cards:
        item = dict(c)
        if 'x' in item:
            item['cx'] = item.pop('x')
        if 'y' in item:
            item['cy'] = item.pop('y')
        if 'detail_x' in item:
            item['detail_cx'] = item.pop('detail_x')
        if 'detail_y' in item:
            item['detail_cy'] = item.pop('detail_y')
        out.append(item)
    return out


def black_market_extras_of(obs: BlackMarketObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:金币余额、轮换商品卡、招牌商品卡(都取自同一帧读数)。
    空值两态:轮换商品至少 1 格、招牌商品恒 1 格,一张都没读到是 null,不是空列表。"""
    r = obs.reading
    return {
        'gold': r.gold,
        'rotation': (_convert_black_market_cards(cards_to_json(r.rotation)) or None),
        'signature': (_convert_black_market_cards(cards_to_json(r.signature)) or None),
    }


def observe_black_market_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> BlackMarketObservation:
    """从一张黑市商店截图读出全部读数。不写对局状态。

    MCP 的画面观察器(``analyze_screen`` 在黑市商店面板上的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。

    它只做一步:认一遍(:func:`read_black_market_frame`)。对局状态里没有黑市商店的字段,
    ``session`` 给不给都不写。商品位没建档时读数里少那一张卡,记一条告警。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;这里不用它,留着是为了和其他画面的底层函数同一个样子。

    Returns:
        观察载体:读数。
    """
    reading = read_black_market_frame(ctx, screen)
    if reading.areas_missing:
        log.warning('[cw][black-market] 黑市商店的商品位没建档,这一帧读不到它们: %s',
                    reading.areas_missing)
    return BlackMarketObservation(reading=reading)


class BlackMarketObserver(CwScreenObserverBase[BlackMarketObservation]):
    """黑市商店面板画面(``货币战争-备战-黑市商店``)的观察器:调底层函数,不写状态。"""

    screen_name: str = BLACK_MARKET_SCREEN_NAME
    extras_doc: dict[str, str] = BLACK_MARKET_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> BlackMarketObservation:
        """调 :func:`observe_black_market_screen` 一次,返回观察载体。"""
        return observe_black_market_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: BlackMarketObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return NOT_IN_STATE_REASON

    def extras_of(self, obs: BlackMarketObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return black_market_extras_of(obs)
