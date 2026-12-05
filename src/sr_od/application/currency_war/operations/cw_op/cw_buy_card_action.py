"""买牌动作 op(CwActionBuyCardOp):机械点击买下商店牌,op 内直调自己的上报函数
report_action_buy_card_param 并写回执 note_receipt(店内形态 = 无 detail、载荷带整张牌)。
``env`` 可省:商店循环派发时传入(宿主 = 商店画面 op,带进店点击点表与访问账);agent 直调不传,
点击点按画面档「商店牌-N」现取、访问账不记。备战席已满时一击买进多张,张数 = merge_buy_k。
机械执行零判效:点击后零验证零读屏;静默不生效由下一入口 heavy 实读对账暴露,重试归决策循环重派。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.buy_card import (
    report_action_buy_card_param,
)
from sr_od.application.currency_war.kernel.cw_exec_state import (
    BENCH_CAPACITY,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    ShopActionExecuted,
    deployed_indexed_of_view,
    game_state_from_ctx,
    shop_payload_content_cards,
)
from sr_od.application.currency_war.kernel.cw_merge_simulate import merge_buy_k
from sr_od.application.currency_war.kernel.cw_obs_core import (
    A_SHOP_CARD_PREFIX,
    SHOP_SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionBuyCardParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
    ShopExecEnv,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    slot_int,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext


def _reject_caller_fixable(ctx: SrContext, action: CwActionBuyCardParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;牌面没读进对局状态时不报。"""
    gs = game_state_from_ctx(ctx)
    if gs is None or gs.shop.value is None:
        return
    slot = slot_int(action.slot, 'slot')
    if action.card_of_or_none(gs) is None:
        raise ValueError(f'商店牌槽 {slot} 没有可买的牌(空槽 / 认不出 / 越界)')


class CwActionBuyCardOp(CwOperation):
    """买商店里的一张牌:点一下商店牌行里的牌,花金币买下它(角色进备战席)。
    起点:货币战争-备战-开商店画面(调用前先调 analyze_screen 认出本画面,商店牌面随之写入
    对局状态);终点:购买点击已发出,仍在开商店画面,结果由下一帧读屏确认。
    副作用:花金币(牌面费用的金币数;备战席已满时这一下会买进多张,总价按张数算),不可逆。
    等待:点击后 0.4 秒;``env`` 不传(两参构造,点击点按画面档「商店牌-N」现取)。

    :param param: ``CwActionBuyCardParam``,可传字典 ``{'slot': 2}``;``slot`` = 商店牌行物理
        槽位,取值 1 到 5,取自最近一次读屏回执里的商店牌面。该槽是空槽或认不出的牌时本 op
        报错、零点击。``expect`` 与 ``reason`` 可省:``expect`` 是 bot 路径的过期提案防线
        (策略器填,直接调用不用传),``reason`` 只进记录。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionBuyCardParam,
                 env: ShopExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionBuyCardOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='buy_card', is_start_node=True)
    def run(self) -> OperationRoundResult:
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionBuyCardParam = self.param
        env = self.env
        # 宿主:经商店循环派发时是商店画面 op(经它拿控制器、记访问账);直调没有宿主,
        # 自己当宿主,点击点按画面档现取、访问账不记。
        host = env.op if env is not None else self
        ledger = env.ledger if env is not None else None
        # 被买的牌 = 对局状态商店牌面里第 slot 槽的那张(参数只带槽号;空槽 /
        # 认不出 = 构造买牌 op 时抛 `ValueError`,零点击)。上报会清掉这一槽,这份引用同时是回执载荷的快照。
        # bot 的商店循环不读非终结动作的成败,带原因失败会被循环吞掉:只在直接调用时补这一句。
        if env is None and gs.shop.value is None:
            return self.round_fail('商店牌面没读到:先 analyze_screen 读一次开商店画面再动作', wait=0)
        card = action.card_of(gs)
        _slot_no = int(action.slot)
        if env is not None:
            # 点击坐标 = 宿主进店时按画面档「商店牌-N」取好的点表里的第 slot 槽;
            # 槽号越界/点位缺失 = 槽号与点表不一致,守卫断言(禁兜底坐标静默点击)
            if not (1 <= _slot_no <= len(env.click_pts)):
                raise AssertionError(
                    f'商店牌槽号越界/点位缺失:{A_SHOP_CARD_PREFIX}'
                    f'{_slot_no}({SHOP_SCREEN_NAME}),slot={_slot_no} '
                    f'click_pts={len(env.click_pts)}(槽号-点表不一致),'
                    f'禁兜底点击')
            pt = env.click_pts[_slot_no - 1]
        else:
            # 直调:按画面档「商店牌-N」现取中心(区域没建档 = 断言,零点击)。
            pt = area_center(self.ctx, f'{A_SHOP_CARD_PREFIX}{_slot_no}',
                             SHOP_SCREEN_NAME)
            if pt is None:
                raise AssertionError(
                    f'画面档缺 area:{A_SHOP_CARD_PREFIX}{_slot_no}'
                    f'({SHOP_SCREEN_NAME}),零点击')
        if cw_sim_ports.mechanical_io_allowed():
            host.ctx.controller.mouse_move(pt)   # 防吞点击(同开箱/采晶矿口径)
            host.ctx.controller.click(pt)
        log.info(f'[cw-shop] Buy click slot={_slot_no} @({pt.x},{pt.y}) '
                 f'{card.faction}/{card.name}/{card.cost}')
        time.sleep(0.4)
        if ledger is not None:
            ledger.total_buy += 1
            ledger.spend_executed += card.cost
            if card.name:
                ledger.bought_names.append(card.name)
        _payload_cards = (shop_payload_content_cards(gs.shop.value)
                          if gs.shop.value is not None else [])
        _cnt = 1
        if card.name:
            # 满栏判定(状态容器原生读):席占用 = BenchView 槽 kind ≠ empty
            # (unit+占位件均占席)。
            _view = gs.bench.value
            _bench_occ = (sum(1 for s in _view.slots if s.kind != 'empty')
                          if _view is not None else 0)
            if _bench_occ >= BENCH_CAPACITY:
                # 满栏例外:一击多张,张数 = merge_buy_k(禁执行侧重算);
                # 金账无折扣 = 总价 k×单价,执行账补差 (k−1)×单价
                _cnt = max(1, merge_buy_k(
                    card.name, card.star or 1,
                    (list(_view.slots) if _view is not None else []),
                    deployed_indexed_of_view(gs.deployed.value),
                    _payload_cards))
            if ledger is not None:
                from sr_od.application.currency_war.kernel.cw_prep_expect import (
                    BuyPurchase,
                )
                ledger.spend_executed += (card.cost or 0) * (_cnt - 1)
                ledger.buy_purchases.append(BuyPurchase(
                    name=card.name, star=card.star,
                    count=_cnt, unit_cost=card.cost or 0))
        # —— 自上报(机械发出后):k 取执行落地事实 ——
        _k = _cnt
        report_action_buy_card_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'),
            executed=ShopActionExecuted(bought_count=_k))

        def _payload() -> dict:
            from sr_od.application.currency_war.telemetry.schema import (
                serialize_action,
            )
            # 载荷带被买的牌:上报已清掉这一槽,card 是上报前取的快照。
            return {'action': serialize_action(action, card=card)}

        # 写回执(店内形态:无 detail,载荷带动作;载荷构造在保护圈里求值)。
        note_receipt(self, action, screen=SHOP_SCREEN_NAME,
                     extra_factory=_payload)
        return self.round_success(
            f'买牌 slot={_slot_no} {card.name or "?"}×{_k}')
