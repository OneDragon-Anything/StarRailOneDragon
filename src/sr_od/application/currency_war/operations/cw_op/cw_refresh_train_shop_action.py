"""刷新开拓商店商品池动作 op(:class:`CwActionRefreshTrainShop` 单类文件)。

机械语义:按画面档「商品卡-N」中心点一下(N = ``param.slot``,刷新卡轮转占位在
哪个商品槽就点哪个)→ 固定等待 → 自上报 ``report_action_refresh_train_shop_param``
(零字段写)→ 写回执 ``note_receipt``。点击坐标按画面档直算;零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_refresh_train_shop_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    PIONEER_SHOP_SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionRefreshTrainShopParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_op.cw_buy_train_shop_card_action import (
    _CARD_AREA_PREFIX,
    _CARDS_UNREADY_FAIL,
    _CLICK_SETTLE_WAIT_S,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.context.sr_context import SrContext

#: 回执 detail(刷新后的商品池看下一帧读屏)。
_DETAIL: str = '刷新开拓商店商品池'


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionRefreshTrainShopParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;商品池没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    cards = gs.train_shop_cards.value if gs is not None else None
    if not cards:
        return
    slot = slot_int(action.slot, 'slot')
    if not 1 <= slot <= len(cards):
        raise ValueError(f'开拓商店商品槽越界:slot={slot}(可用值 1..{len(cards)})')
    entry = cards[slot - 1]
    if entry.get('kind') != 'refresh':
        raise ValueError(
            f'开拓商店第 {slot} 槽不是「全部刷新」卡'
            f'(kind={entry.get("kind")!r};刷新卡所在的槽取自读屏回执的 refresh_slot)')


class CwActionRefreshTrainShop(CwOperation):
    """刷新开拓商店商品池:点一下「全部刷新」卡,消耗 1 开拓力。
    起点:货币战争-备战-开拓商店画面(调用前先调 analyze_screen 认出本画面,商品池随之写入
    对局状态);终点:点击已发出,结果由下一帧读屏确认。
    副作用:花 1 开拓力重摇四个商品槽,不可逆。
    等待:点击后 1.2 秒;``env`` 不传(两参构造)。

    :param param: ``CwActionRefreshTrainShopParam``,可传字典 ``{'slot': 4}``;
        ``slot`` = 「全部刷新」卡所在的商品槽 1 到 4(取自读屏回执的 ``refresh_slot``)。
        该槽不是刷新卡时本 op 报错、零点击;面板是中央展示卡形态时商品池没写进对局
        状态,本 op 带原因失败。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionRefreshTrainShopParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionRefreshTrainShop',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='refresh_train_shop', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前查商品池 → 机械点击 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        if not gs.train_shop_cards.value:
            # 对局状态没就绪:面板是展示卡形态,或还没读过这一屏。
            log.error('[cw-refresh-train-shop] 开拓商店商品池未就绪')
            return self.round_fail(_CARDS_UNREADY_FAIL, wait=0)
        slot = int(action.slot)
        card_area = f'{_CARD_AREA_PREFIX}{slot}'
        card = area_center(self.ctx, card_area, PIONEER_SHOP_SCREEN_NAME)
        if card is None:
            raise AssertionError(
                f'画面档缺 area:{card_area}({PIONEER_SHOP_SCREEN_NAME}),零点击')
        safe_click(self, card, tag='cw-refresh-train-shop')
        time.sleep(_CLICK_SETTLE_WAIT_S)
        outcome = report_action_refresh_train_shop_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        log.info('[cw-refresh-train-shop] %s(slot=%d)', _DETAIL, slot)
        note_receipt(self, action, detail=_DETAIL, screen=PIONEER_SHOP_SCREEN_NAME)
        return self.round_success(_DETAIL, data=outcome.world_decl, wait=0)
