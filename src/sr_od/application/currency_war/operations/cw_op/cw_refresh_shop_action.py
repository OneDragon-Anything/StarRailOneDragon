"""刷新商店动作 op(CwActionRefreshShopOp):上报后自己写一条回执(店内形态 = 无 detail、载荷带动作)。
金账扣费 = 上报函数按状态容器当次刷价(gs.shop_refresh_cost)直写;刷后牌面 = 随机态推算,真值 = 下一入口观察。
刷新计数由本 op 自上报统一触发:免费分支按 gs.free_refresh_left 判定与扣减,未观察保守按付费,本 op 零读屏。
env(商店执行环境)可省:bot 商店循环派发时传入(带进店时取好的刷新钮与访问账);agent 直调不传,刷新钮按画面档「按钮-刷新」现取、访问账不记。
点之前先查两样,不满足都不点击:要花金币刷新而对局状态里的金币不够刷价,构造 op 时抛 ``ValueError``;金币读数没读到,入口带原因失败。有免费刷新次数时不查金币。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.refresh_shop import (
    report_action_refresh_shop_param,
)
from sr_od.application.currency_war.kernel.cw_economy import REFRESH_COST_BASE
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SHOP_SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionRefreshShopParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
    ShopExecEnv,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

# 刷新点击后固定等待(重掷动画收敛),与买牌点击后固定 sleep 同风格。
# 等待不是判效:牌面/金真值不在动作内自证,交下一入口观察。
REFRESH_CLICK_SETTLE_WAIT_S: float = 1.0


#: 要花金币刷新时要对局状态里的金币做检查,金币读数没读到时的失败文案。
_GOLD_UNREAD_FAIL: str = '金币读数没读到:先 analyze_screen 读一次开商店画面再调'


def _frame_of(gs: GameState) -> tuple[bool, int]:
    """这一帧刷新免不免费、当次刷价:免费帧(免费余量 > 0)刷价记 0;
    非免费帧刷价取对局状态里的现值,没读到回基价。"""
    # 免费与否按 free_refresh_left 值判定,与上报函数同源;读数走 .value 读口(Field 对象直接进算术会报错)。
    left = gs.free_refresh_left.value
    free = left is not None and int(left) > 0
    return free, 0 if free else (gs.shop_refresh_cost.value or REFRESH_COST_BASE)


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionRefreshShopParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;免费帧不查金币,金币读数没读到时留给入口。"""
    gs = game_state_from_ctx(ctx)
    if gs is None:
        return
    free, fee = _frame_of(gs)
    gold = gs.gold.value
    if free or gold is None:
        return
    if gold < fee:
        raise ValueError(
            f'[cw-refresh-shop] 金币 {gold} 不足以支付刷新价 {fee}:'
            '先卖牌凑金币,或换一个动作(刷新价按最近一次读屏的结果算,'
            '重新读屏再调)')


class CwActionRefreshShopOp(CwOperation):
    """刷新商店:点一下刷新钮,商店牌行换一批新牌。
    起点:货币战争-备战-开商店画面(调用前先调 analyze_screen 认出本画面);终点:刷新点击已
    发出,仍在开商店画面,新牌面由下一帧读屏确认。
    副作用:有免费刷新次数时用掉 1 次、不花金币;没有时花金币(金额 = 读屏读到的当前刷价,
    没读到按基础价 2 记),不可逆。刷新后对局状态里的牌面只是推算值,买牌前要重新读屏。
    等待:点击后 1 秒;``env`` 不传(两参构造,刷新钮按画面档「按钮-刷新」现取)。

    :param param: ``CwActionRefreshShopParam``,可传字典 ``{'reason': '找核心牌'}``;
        ``reason``(可省)只进记录。要花金币刷新而对局状态里的金币不够刷价时,本 op 报错、
        零点击(有免费刷新次数时不查金币);金币读数没读到时带原因失败、零点击。"""

    #: 终结动作(执行即本画面访问结束,返回主循环)。
    terminal = True
    #: 结束本次访问等待秒数(无转移动画等待语义)。
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionRefreshShopParam,
                 env: ShopExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionRefreshShopOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='refresh_shop', is_start_node=True)
    def run(self) -> OperationRoundResult:
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        # 点击之前先定这一帧的刷价:访问账和金币读数的检查共用同一次读数。
        _free_frame, _refresh_fee = _frame_of(gs)
        if not _free_frame and gs.gold.value is None:
            # 付费帧要扣金币,金币读数没就绪;免费帧不花金币,不查。
            log.error('[cw-refresh-shop] 金币读数未就绪(gold=None)')
            return self.round_fail(_GOLD_UNREAD_FAIL, wait=0)
        env = self.env
        # 宿主:经商店循环派发时 = 商店画面 op(经它拿控制器、记访问账)。
        # 直调没有宿主,自己当宿主:刷新钮按画面档现取、访问账不记。
        host = env.op if env is not None else self
        if env is not None:
            btn = env.refresh_btn
        else:
            btn = area_center(self.ctx, '按钮-刷新', SHOP_SCREEN_NAME)
            if btn is None:
                raise AssertionError(
                    f'画面档缺 area:按钮-刷新({SHOP_SCREEN_NAME}),零点击')
        if cw_sim_ports.mechanical_io_allowed():
            host.ctx.controller.mouse_move(btn)   # 防吞点击(同开箱/采晶矿口径)
            host.ctx.controller.click(btn)
        log.info(f'[cw-shop] Refresh click @({btn.x},{btn.y})')
        time.sleep(REFRESH_CLICK_SETTLE_WAIT_S)
        # 当次刷价进访问账(刷价在点击以前算好)。
        if env is not None:
            env.ledger.spend_executed += _refresh_fee
            env.ledger.total_refresh += 1
        # 自上报 = 刷新计数统一触发 + Field 免费分支扣减 + payload 随机态采样(见上报函数 docstring)。
        # free 传 None 由上报函数按 Field 值判定;金账不喂(生产观察覆盖)。
        report_action_refresh_shop_param(
            gs, self.param,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))

        def _payload() -> dict:
            from sr_od.application.currency_war.telemetry.schema import (
                serialize_action,
            )
            return {'action': serialize_action(self.param)}

        # 写回执(店内形态:无 detail,载荷带动作;载荷构造在保护圈里求值)。
        note_receipt(self, self.param, screen=SHOP_SCREEN_NAME,
                     extra_factory=_payload)
        # 结束本次访问:真值不写(观察覆盖),期望态下段入口重建。
        return self.round_success(
            f'刷新已发(刷价 {_refresh_fee};终结交回,期望态下段入口重建)')
