"""买牌动作 op(CwActionBuyCardOp):机械点击买下商店牌,op 内直调自己的上报函数
report_action_buy_card_param 并写回执 note_receipt(店内形态 = 无 detail、载荷带整张牌)。
``env`` 可省:商店循环派发时传入(宿主 = 商店画面 op,带进店点击点表与访问账);agent 直调不传,
点击点按画面档「商店牌-N」现取、访问账不记。备战席已满时一击买进多张,张数 = merge_buy_k。
机械执行零判效:点击后零验证零读屏;静默不生效由下一入口 heavy 实读对账暴露,重试归决策循环重派。
点之前先查两样,不满足都不点击:对局状态里的金币不够买下这一下要买的牌,构造 op 时抛 ``ValueError``;金币或牌价没读到,入口带原因失败。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.buy_card import (
    report_action_buy_card_param,
)
from sr_od.application.currency_war.kernel.cw_economy import card_cost
from sr_od.application.currency_war.kernel.cw_exec_state import (
    BENCH_CAPACITY,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    ShopActionExecuted,
    ShopCard,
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

#: 费用信源位里「徽章没读出来、退回角色表基准价」这一档的标记值,与读链里的同名常量同值
#: (obs/cw_observation.py::COST_SOURCE_ROSTER_FALLBACK)。
_COST_SOURCE_FALLBACK: str = 'roster_fallback'
#: 买牌要对局状态里的金币和牌价做检查,金币或牌价没读到时的失败文案。
_GOLD_UNREAD_FAIL: str = '金币读数没读到:先 analyze_screen 读一次开商店画面再调'
_COST_UNREAD_FAIL: str = '牌价没读到:先 analyze_screen 读一次开商店画面再调'


def _cost_unread(card: ShopCard) -> bool:
    """这张牌的牌价没读到:费用记 0,或者费用徽章没读出来、记的是角色表基准价。"""
    # 模拟局发的牌信源是 roster(查表值在那里是真值),不算没读到。
    return int(card.cost or 0) <= 0 or card.cost_source == _COST_SOURCE_FALLBACK


def _buy_count_of(gs: GameState, card: ShopCard) -> int:
    """这一下买几张:备战席没满买 1 张;满了买凑成一次合成还差的张数(至少 1 张)。"""
    if not card.name:
        return 1
    # 席占用 = BenchView 槽 kind ≠ empty(角色和占位件都占席);备战席没读到按不满。
    view = gs.bench.value
    occupied = (sum(1 for s in view.slots if s.kind != 'empty')
                if view is not None else 0)
    if occupied < BENCH_CAPACITY:
        return 1
    # 满栏例外:一击多张,张数 = merge_buy_k(禁执行侧重算)。
    return max(1, merge_buy_k(
        card.name, card.star or 1,
        list(view.slots),
        deployed_indexed_of_view(gs.deployed.value),
        shop_payload_content_cards(gs.shop.value)))


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionBuyCardParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;牌面没读进对局状态时不报,
    金币或牌价没读到时留给入口。"""
    gs = game_state_from_ctx(ctx)
    payload = gs.shop.value if gs is not None else None
    if payload is None:
        return
    slot = slot_int(action.slot, 'slot')
    slots = payload.cards
    target = slots[slot - 1] if 1 <= slot <= len(slots) else None
    if target is None:
        raise ValueError(f'商店牌槽位越界:slot={slot}(可用值 1..{len(slots)})')
    if target.kind == 'empty':
        raise ValueError(f'商店牌槽 {slot} 是空槽,没有可买的牌')
    if target.kind != 'content' or target.card is None:
        raise ValueError(
            f'商店牌槽 {slot} 的牌认不出(对局状态里记的是未知),不能买它;'
            '等下一帧认出来再试(买牌没有强制参数)')
    card = target.card
    gold = gs.gold.value
    if gold is None or _cost_unread(card):
        return
    unit = card_cost(card)
    count = _buy_count_of(gs, card)
    if gold < unit * count:
        raise ValueError(
            f'[cw-buy-card] 金币 {gold} 不足以支付牌价 {unit * count}'
            f'(商店牌槽 {slot} {card.name or "?"},单价 {unit} × {count} 张):'
            '先卖牌凑金币,或换一个动作(牌价和要买的张数按最近一次读屏的结果算,'
            '重新读屏再调)')


class CwActionBuyCardOp(CwOperation):
    """买商店里的一张牌:点一下商店牌行里的牌,花金币买下它(角色进备战席)。
    起点:货币战争-备战-开商店画面(调用前先调 analyze_screen 认出本画面,商店牌面随之写入
    对局状态);终点:购买点击已发出,仍在开商店画面,结果由下一帧读屏确认。
    副作用:花金币(牌面费用的金币数;备战席已满时这一下会买进多张,总价按张数算),不可逆。
    等待:点击后 0.4 秒;``env`` 不传(两参构造,点击点按画面档「商店牌-N」现取)。

    :param param: ``CwActionBuyCardParam``,可传字典 ``{'slot': 2}``;``slot`` = 商店牌行物理
        槽位,取值 1 到 5,取自最近一次读屏回执里的商店牌面。该槽是空槽或认不出的牌时本 op
        报错、零点击。对局状态里的金币不够买下这一下要买的牌时(备战席已满会一次买进几张),
        本 op 同样报错、零点击;金币或牌价没读到时带原因失败、零点击。
        ``expect`` 与 ``reason`` 可省:``expect`` 是 bot 路径的过期提案防线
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
        # 点击之前先定这一下买几张:金币和牌价的检查、访问账、上报共用同一次读数。
        _cnt = _buy_count_of(gs, card)
        if gs.gold.value is None:
            # 买牌要花金币,金币读数没就绪。
            log.error('[cw-buy-card] 金币读数未就绪(gold=None)')
            return self.round_fail(_GOLD_UNREAD_FAIL, wait=0)
        if _cost_unread(card):
            # 牌价没读到时对局状态里记的不是实付价,按它判不了够不够。
            log.error('[cw-buy-card] 牌价未就绪(slot=%s cost=%s cost_source=%s)',
                      _slot_no, card.cost, card.cost_source)
            return self.round_fail(_COST_UNREAD_FAIL, wait=0)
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
        if card.name and ledger is not None:
            # 金账无折扣 = 总价 k×单价,执行账补差 (k−1)×单价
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
