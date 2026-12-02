"""开拓商店画面的观察函数与画面观察器:从一张截图读出全部读数,交给 agent。

模块级函数 :func:`observe_train_shop_screen` 是识别的底层函数——MCP 的画面观察器(``analyze_screen`` 在
开拓商店画面上的入口)调它一次:认一遍(``read_trainshop_frame``:面板 + 余额 + 帕姆王进度)。它不写对局
状态:状态容器里没有开拓商店的字段,agent 每次看这个画面都重新读;回执照实说「没写」并带原因。
另外读这个画面的只有 agent 经 MCP 调的买卡、全部刷新两个动作 op,它们点之前和点之后只读自己要用的那一小块,
读法和认一遍住在同一个模块 ``obs/cw_trainshop_obs``,本来就是同一份代码。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_obs_core import PIONEER_SHOP_SCREEN_NAME
from sr_od.application.currency_war.obs.cw_trainshop_obs import (
    TrainShopFrameReading,
    read_trainshop_frame,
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
NOT_IN_STATE_REASON: str = '开拓商店的读数不写进对局状态，看读数就行'

#: 给 agent 看的字段说明(键集 = ``train_shop_extras_of`` 返回的键集)。
TRAIN_SHOP_EXTRAS_DOC: dict[str, str] = {
    'balance': '开拓力余额 int;读不到是 null。',
    'mode': '"slots" = 常规的四张商品卡; "showcase" = 中间只有一张展示卡(刚开张或者卡住了,'
            '点那张卡解锁,坐标见 showcase_card); "unknown" = 两种都不像,面板那三个键'
            '(shop_cards、refresh_slot、showcase_card)都是 null,余额和帕姆王进度照样读。',
    'refresh_slot': '「全部刷新」在第几槽 int(1 到 4);画面上没有它时是 null。'
                    '它是商品池里的一张卡,买下它 = 刷新整个商品池;'
                    '买商品前先对照这一槽避开它,刷新走 op CwRefreshTrainShop',
    'shop_cards': '四槽的卡 list(定长 4,slot 1..4;mode 不是 "slots" 时是 null)。'
                  '每槽 {slot: 1..4, kind: "content" 商品 / "refresh" 「全部刷新」/ "unknown" 认不出, '
                  'card: 这张卡的读数或 null}。card 里:slot 第几槽(从 1 数), '
                  'cx 这一槽中心的横坐标(点击用), name 名字, faction 阵营("?" = 不知道;'
                  '名单里没记阵营的是空字符串), '
                  'cost 开拓力标价(读不到是 null), star 恒为 null(卡面没有星级), '
                  'trial 是不是试用, item_type "char" 角色 / "train_mod" 列车改件 / "other" 别的。'
                  '角色卡的名字认的是立绘;卡面显示玩家自己昵称的那张开拓者读成「开拓者」。'
                  '认不出的槽(kind = "unknown")跳过,别买',
    'showcase_card': '中间那张展示卡 {name, cost, cx, cy};mode 是 "showcase" 时才有,否则 null。'
                     'cx、cy 是卡片中心点的坐标,点它解锁',
    'pam_progress': '帕姆王进度 [当前, 目标](本局累计消费,满 500 送帕姆王);'
                    '画面上没有这一块或读不出是 null。',
}


@dataclass
class TrainShopObservation:
    """开拓商店一帧的观察载体:读数。"""

    #: 这一帧的全部读数。
    reading: TrainShopFrameReading


def train_shop_extras_of(obs: TrainShopObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(shop_cards 外层补 1 基 slot,内层 x→cx)。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_item

    data = dict(obs.reading.panel)
    raw_cards = data.get('shop_cards')
    if isinstance(raw_cards, list):
        converted: list[dict] = []
        for slot_no, entry in enumerate(raw_cards, 1):
            card = entry.get('card')
            if isinstance(card, dict):
                card = dict(card)
                if 'x' in card:
                    card['cx'] = card.pop('x')
            converted.append(indexed_item(slot_no, kind=entry.get('kind'), card=card))
        data['shop_cards'] = converted
    data['balance'] = obs.reading.balance
    pam = obs.reading.pam_progress
    data['pam_progress'] = [pam[0], pam[1]] if pam is not None else None
    return data


def observe_train_shop_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> TrainShopObservation:
    """从一张开拓商店截图读出全部读数。不写对局状态。

    MCP 的画面观察器(``analyze_screen`` 在开拓商店画面上的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。

    它只做一步:认一遍(:func:`read_trainshop_frame`)。对局状态里没有开拓商店的字段,
    ``session`` 给不给都不写。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;这里不用它,留着是为了和其他画面的底层函数同一个样子。

    Returns:
        观察载体:读数。
    """
    return TrainShopObservation(reading=read_trainshop_frame(ctx, screen))


class TrainShopObserver(CwScreenObserverBase[TrainShopObservation]):
    """开拓商店画面(``货币战争-备战-开拓商店``)的观察器:调底层函数,不写状态。"""

    screen_name: str = PIONEER_SHOP_SCREEN_NAME
    extras_doc: dict[str, str] = TRAIN_SHOP_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> TrainShopObservation:
        """调 :func:`observe_train_shop_screen` 一次,返回观察载体。"""
        return observe_train_shop_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: TrainShopObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return NOT_IN_STATE_REASON

    def extras_of(self, obs: TrainShopObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return train_shop_extras_of(obs)
