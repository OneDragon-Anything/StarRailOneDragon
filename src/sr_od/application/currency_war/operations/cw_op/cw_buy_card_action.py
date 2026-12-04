"""买牌动作 op(CwActionBuyCardOp)——动作 op 重组换壳
(ActionOp ABC → 框架 SrOperation,构造 = (ctx, param, env=None);机械执行后
**op 内直调自己的上报函数** `report_action_buy_card_param`,零分派,
op-layer.md §1.2 动作 op 契约;上报后自己写一条回执 ``note_receipt``,
店内形态 = 无 detail、载荷带整张牌)。一 op 一文件。

``env``(商店执行环境)可省:bot 的商店循环派发时传入(宿主 = 商店画面 op,带进店时
按画面档取好的点击点表与访问账);agent 直调不传,点击点按画面档「商店牌-N」现取、
访问账不记。

机械执行零判效(用户裁定「动作 op = 机械执行」,落地判定归观察侧
reconcile 对账):点击后零像素验证零读屏,发出即记账。点击静默不生效属
执行环境噪声,由下一入口 heavy 实读对账暴露(shop+gold 失配 → 失配告警停 →
按真 bug 修),重试 = 决策循环按新观察自然重派。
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
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext


class CwActionBuyCardOp(CwOperation):
    """买一张 = 一个动作 op(满栏例外下一击多张仍一个 op,张数由游戏
    起点:货币战争-商店画面(动作执行时);终点:点击买入一张卡(满栏例外下一击多张);动作已发出并上报逻辑态,停留原画面(判效归下一帧观察)。
    规则定、上报按 merge_buy_k 计——方案 A 补裁)。

    自上报(op-layer.md §1.2):机械发出后直调
    ``report_action_buy_card_param``,executed.bought_count = 本次买的张数
    (满栏例外按 merge_buy_k 算,单一源;有访问账时同值记进账本);出参
    LogicOutcome 忽略(live 调用点忽略出参 = 行为零变化)。
    """

    #: 非终结动作(每类显式声明,无基类缺省;op-layer.md §1.2)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionBuyCardParam,
                 env: ShopExecEnv | None = None):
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
        # 认不出 = 断言,零点击)。上报会清掉这一槽,这份引用同时是回执载荷的快照。
        card = action.card_of(gs)
        _slot_no = int(action.slot)
        if env is not None:
            # 点击坐标 = 宿主进店时按画面档「商店牌-N」取好的点表里的第 slot 槽;
            # 槽号越界 / 点位缺失 = 槽号-点表不一致,守卫断言(坐标单一真相源,
            # 禁兜底坐标静默点击)。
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
                # 满栏例外(merge_mechanics §2.5 方案 A):一击多张,张数
                # 单一源 = merge_buy_k(禁执行侧重算);金账无折扣 = 总价
                # k×单价,执行账补差 (k−1)×单价。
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
