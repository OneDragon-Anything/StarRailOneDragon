"""开拓商店画面的观察函数与画面观察器:从一张截图读出全部读数,写进对局状态,并交给 agent。

模块级函数 :func:`observe_train_shop_screen` 是识别的底层函数——MCP 的画面观察器(``analyze_screen`` 在
开拓商店画面上的入口)调它一次:认一遍(``read_trainshop_frame``:面板 + 余额 + 帕姆王进度),再上报
(开拓力余额、商品池、本局累计消费进度写进对局状态)。bot 不用开拓商店(主循环只收起面板),写这个
画面的读数进对局状态的只有这一处。给 agent 看的商品池与写进对局状态的是同一个形状。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_of,
)
from sr_od.application.currency_war.kernel.cw_obs_core import PIONEER_SHOP_SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_screen_report.train_shop import (
    report_screen_train_shop_obs,
    train_shop_cards_of,
)
from sr_od.application.currency_war.obs.cw_trainshop_obs import (
    TrainShopFrameReading,
    read_trainshop_frame,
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

#: 上报用的渠道签名(定死值):这一帧是画面观察器亲眼看出来的。
_REPORT_SIG: ChannelSig = ChannelSig(family='obs', actor='TrainShopObserver',
                                     screen=PIONEER_SHOP_SCREEN_NAME, mode='read')

#: 给 agent 看的字段说明(键集 = ``train_shop_extras_of`` 返回的键集)。
TRAIN_SHOP_EXTRAS_DOC: dict[str, str] = {
    'balance': '开拓力余额 int;读不到是 null。',
    'mode': '"slots" = 常规的四张商品卡; "showcase" = 中间只有一张展示卡(刚开张或者卡住了,'
            '点那张卡解锁,坐标见 showcase_card); "unknown" = 两种都不像,面板那三个键'
            '(shop_cards、refresh_slot、showcase_card)都是 null,余额和帕姆王进度照样读。',
    'refresh_slot': '「全部刷新」在第几槽 int(1 到 4);画面上没有它时是 null。'
                    '它是商品池里的一张卡,买下它 = 刷新整个商品池;'
                    '买商品前先对照这一槽避开它,刷新走 op CwActionRefreshTrainShop'
                    '(slot 传这个槽号)',
    'shop_cards': '四槽的卡 list(定长 4,slot 1..4;mode 不是 "slots" 时是 null)。'
                  '每槽 {slot: 1..4, kind: "content" 商品 / "refresh" 「全部刷新」/ "unknown" 认不出, '
                  'card: 这张卡的读数或 null}。card 里:name 名字, faction 阵营("?" = 不知道;'
                  '名单里没记阵营的是空字符串), '
                  'cost 开拓力标价(读不到是 null), star 恒为 null(卡面没有星级), '
                  'trial 是不是试用(试用标签没认出来时也是 false,拿不准看图), '
                  'item_type "char" 角色 / "train_mod" 列车改件 / "other" 别的。'
                  '角色卡的名字认的是立绘;卡面显示玩家自己昵称的那张开拓者读成「开拓者」。'
                  '认不出的槽(kind = "unknown")跳过,别买。'
                  '买商品走 op CwActionBuyTrainShopCard、刷新走 op CwActionRefreshTrainShop,'
                  '都传 slot,点击点由 op 按画面档取,读数里不带坐标',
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
    """把这一帧的读数拼成给 agent 看的结果(shop_cards 与写进对局状态的商品池同一个形状)。"""
    data = dict(obs.reading.panel)
    data['shop_cards'] = train_shop_cards_of(obs.reading.panel)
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
    """从一张开拓商店截图读出全部读数,并写进对局状态。

    MCP 的画面观察器(``analyze_screen`` 在开拓商店画面上的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。

    它做两步:

    1. 认一遍:调 :func:`read_trainshop_frame` 读这一帧的全部读数。
    2. 上报:``session`` 不为空时调 :func:`report_screen_train_shop_obs`——开拓力余额、商品池、
       本局累计消费进度写进对局状态;余额和进度读不到时不写那一个,面板不是四张商品卡的形态时
       商品池置空。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数。
    """
    obs = TrainShopObservation(reading=read_trainshop_frame(ctx, screen))
    if session is not None and not frame_is_live():
        session = None
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_train_shop_obs(game_state_of(session), obs.reading, sig=_REPORT_SIG)
    return obs


class TrainShopObserver(CwScreenObserverBase[TrainShopObservation]):
    """开拓商店画面(``货币战争-备战-开拓商店``)的观察器:调底层函数,写状态。"""

    screen_name: str = PIONEER_SHOP_SCREEN_NAME
    extras_doc: dict[str, str] = TRAIN_SHOP_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> TrainShopObservation:
        """调 :func:`observe_train_shop_screen` 一次,返回观察载体。"""
        return observe_train_shop_screen(ctx, image, session=session)

    def extras_of(self, obs: TrainShopObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return train_shop_extras_of(obs)
