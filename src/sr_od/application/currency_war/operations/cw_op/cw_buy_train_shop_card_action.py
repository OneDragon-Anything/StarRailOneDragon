"""买开拓商店商品动作 op:按画面档「商品卡-N」中心点一下(N = ``param.slot``;点卡即买,没有确认步)
→ 固定等待 → 自上报(零字段写)→ 写回执。点击坐标按画面档直算不存坐标(四槽是固定矩形),
零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_buy_train_shop_card_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    PIONEER_SHOP_SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionBuyTrainShopCardParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.context.sr_context import SrContext

#: 画面档里商品卡 area 的名字前缀(后接槽号 1–4)。
_CARD_AREA_PREFIX: str = '商品卡-'

#: 点击后等购买与补位动画落地的秒数。
_CLICK_SETTLE_WAIT_S: float = 1.2

#: 商品池没写进对局状态时的失败文案(对局状态没就绪的一类)。
_CARDS_UNREADY_FAIL: str = '开拓商店商品池没读到:先调一次 analyze_screen 再动作'


def _train_shop_entry(gs: GameState, slot: int) -> dict:
    """按 1 基商品槽号取对局状态商品池里的一格(越界由调用它的动作 op 在构造时查)。"""
    cards = gs.train_shop_cards.value
    if not cards:
        raise AssertionError('开拓商店商品池为空(动作 op 入口已查过,这里不该到)')
    return cards[slot - 1]


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionBuyTrainShopCardParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;商品池没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    cards = gs.train_shop_cards.value if gs is not None else None
    if not cards:
        return
    slot = slot_int(action.slot, 'slot')
    if not 1 <= slot <= len(cards):
        raise ValueError(f'开拓商店商品槽越界:slot={slot}(可用值 1..{len(cards)})')
    entry = cards[slot - 1]
    kind = entry.get('kind')
    if kind == 'unknown' and bool(getattr(action, 'force_unknown', False)):
        # 认不出槽的拒绝对所有调用方生效,强制参数是唯一出口(「全部刷新」卡不在放行之列)。
        return
    if kind != 'content' or not entry.get('card'):
        raise ValueError(
            f'开拓商店第 {slot} 槽不是可买的商品(kind={kind!r};'
            '「全部刷新」卡走刷新动作 op)')


class CwActionBuyTrainShopCard(CwOperation):
    """买一张开拓商店商品:点一下商品池里第 N 张商品卡,点卡即买。
    起点:货币战争-备战-开拓商店画面(调用前先调 analyze_screen 认出本画面,商品池随之写入
    对局状态);终点:点击已发出,结果由下一帧读屏确认。
    副作用:花开拓力买下该槽的角色(进备战席),该槽随机补位,不可逆。
    等待:点击后 1.2 秒;``env`` 不传(两参构造)。

    :param param: ``CwActionBuyTrainShopCardParam``,可传字典 ``{'slot': 2}``;
        ``slot`` = 商品槽 1 到 4(左→右,取自读屏回执里开拓商店商品池的 ``slot``)。
        该槽是「全部刷新」卡或认不出时本 op 报错、零点击(这道拒绝对所有调用方生效;
        自己看过画面、确定认不出的那一槽是什么的,带 ``force_unknown=True`` 放行);
        面板是中央展示卡形态时商品池没写进对局状态,本 op 带原因失败(先点一下展示卡
        解锁再读屏)。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionBuyTrainShopCardParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionBuyTrainShopCard',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='buy_train_shop_card', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前查商品池 → 机械点击 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        if not gs.train_shop_cards.value:
            # 对局状态没就绪:面板是展示卡形态,或还没读过这一屏。
            log.error('[cw-buy-train-shop-card] 开拓商店商品池未就绪')
            return self.round_fail(_CARDS_UNREADY_FAIL, wait=0)
        slot = int(action.slot)
        entry = _train_shop_entry(gs, slot)
        card_area = f'{_CARD_AREA_PREFIX}{slot}'
        card = area_center(self.ctx, card_area, PIONEER_SHOP_SCREEN_NAME)
        if card is None:
            raise AssertionError(
                f'画面档缺 area:{card_area}({PIONEER_SHOP_SCREEN_NAME}),零点击')
        safe_click(self, card, tag='cw-buy-train-shop-card')
        time.sleep(_CLICK_SETTLE_WAIT_S)
        outcome = report_action_buy_train_shop_card_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        name = (entry.get('card') or {}).get('name', '')
        if entry.get('kind') == 'unknown':
            name = 'unknown'
        detail = f'买开拓商店商品 slot={slot} name={name}'
        status = forced_unknown_status(action, detail, repairs_by_read=True)
        log.info('[cw-buy-train-shop-card] %s', status)
        note_receipt(self, action, detail=detail, screen=PIONEER_SHOP_SCREEN_NAME)
        return self.round_success(status, data=outcome.world_decl, wait=0)
