"""买经验动作 op(CwActionLevelUpOp):动作参数携带授权批击数(clicks),单次执行内连点该击数,缺省 clicks=1。非终结。
点之前先查金币,不满足不点击:对局状态里的金币不够这一批的总价(单价 × 击数),构造 op 时抛 ``ValueError``;金币读数没读到,入口带原因失败。血本位局购经验花血非花金,不查金币。
"""
from __future__ import annotations

import time
from dataclasses import replace as _dc_replace
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.level_up import (
    report_action_level_up_param,
)
from sr_od.application.currency_war.kernel.cw_economy import (
    level_cap_of,
    xp_apply_clicks,
    xp_click_cost,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    ShopActionExecuted,
    game_state_from_ctx,
    level_of,
)
from sr_od.application.currency_war.kernel.cw_investments import blood_xp_mode
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionLevelUpParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_two_screen_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
        ShopExecEnv,
    )
    from sr_od.application.currency_war.prep_actions import PrepExecEnv

#: 画面档里的购买经验钮 area 名(备战与开商店两档同一矩形,点击点恒取备战档)。
_LEVEL_BTN_AREA: str = '备战标识-购买经验'

#: 直调(不传执行环境)时停光标以后补等的秒数:等经验条 / 升级动画落地。
_DIRECT_SETTLE_WAIT_S: float = 1.0

#: 连买时两击之间的等待(秒):按钮松开后要隔一小段才接受下一次按下,紧挨着连点约一半被游戏吞掉。
_LEVEL_UP_CLICK_GAP_S: float = 0.4

#: 升级那一击之后要多等的秒数:升级动画期间按钮不响应,比两击之间的常规等待长。
_LEVEL_UP_ANIM_WAIT_S: float = 1.5

#: 买经验要对局状态里的金币做检查,金币读数没读到时的失败文案。
_GOLD_UNREAD_FAIL: str = '金币读数没读到:先 analyze_screen 读一次当前画面再调'


def _gold_gate_applies(gs: GameState) -> bool:
    """这道金闸管不管这一帧:血本位局购经验花血非花金(奋斗协议等购经验耗血策略在场),
    金闸不适用;金本位局 True。判定源 = blood_xp_mode(与策略侧经验批支付门同一来源)。"""
    return blood_xp_mode(gs) is None


def _level_up_clicks(gs: GameState, clicks: int) -> set[int]:
    """算出本批第几击(1 基)会让等级变化;等级或经验没读到时按不会升级处理。"""
    lvl = level_of(gs)
    xp_v = gs.xp.value
    if lvl is None or not xp_v:
        return set()
    cap = level_cap_of(gs)
    out: set[int] = set()
    cur = int(xp_v[0])
    for i in range(1, clicks + 1):
        new_lvl, cur = xp_apply_clicks(int(lvl), cur, 1, level_cap=cap)
        if new_lvl != int(lvl):
            out.add(i)
        lvl = new_lvl
    return out


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionLevelUpParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;血帧不查金币,金币读数没读到时留给入口。"""
    clicks = int(action.clicks)
    if clicks < 1:
        raise ValueError(
            f'CwActionLevelUpParam clicks={clicks} 不合法(至少 1 击)')
    if action.cost is not None and int(action.cost) < 0:
        raise ValueError(
            f'CwActionLevelUpParam cost={action.cost} 不合法(单击价不能为负)')
    gs = game_state_from_ctx(ctx)
    if gs is None or not _gold_gate_applies(gs):
        return
    gold = gs.gold.value
    if gold is None:
        return
    # 单价与上报扣金同一口径:传了 cost 照传的(上报按 cost × clicks 直写),没传取对局状态现算价。
    unit = int(action.cost) if action.cost is not None else xp_click_cost(gs)
    total = unit * clicks
    if gold < total:
        raise ValueError(
            f'[cw][levelup] 金币 {gold} 不足以支付买经验总价 {total}'
            f'(单价 {unit} × {clicks} 击):先卖牌凑金币,或换一个动作'
            '(单价按最近一次读屏的结果算,重新读屏再调)')


class CwActionLevelUpOp(CwOperation):
    """买经验:连点「购买经验」按钮,花金币换经验(经验够了会升级)。
    起点:货币战争-备战 或 货币战争-备战-开商店画面(调用前先调 analyze_screen 认出画面);
    终点:点击已发完,仍在原画面,等级、经验与金币由下一帧读屏确认。
    副作用:金本位帧花金币(= 击数 × 单击价),血本位局花血不花金(每击血价 = 注册表
    每击血价),不可逆。
    等待:连买时每击之间等 0.4 秒,升级那一击之后等 1.5 秒;直接调用时点完把光标停到中立区,再等 1 秒;
    ``env`` 不传(两参构造)。

    :param param: ``CwActionLevelUpParam``,可传字典 ``{'clicks': 4}``;``clicks`` = 连点击数,
        至少 1(小于 1 报错、零点击),缺省 1;``cost``(可省)= 单击花的金币,0 或正整数
        (负数报错、零点击),不传时取对局状态里现算的单击价;对局状态里的金币不够这一批的
        总价(单价 × 击数)时本 op 报错、零点击(血本位局购经验花血非花金,不查金币),
        金币读数没读到时带原因失败、零点击;``auth_basis``(可省)只进记录。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionLevelUpParam,
                 env: PrepExecEnv | ShopExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionLevelUpOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='level_up', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """单次执行内连点 clicks 击(缺省 1,实付上界 = 授权值);cost 没传时先补成对局状态现算的单击价再上报。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        if _gold_gate_applies(gs) and gs.gold.value is None:
            # 买经验要花金币(血本位帧花血,金闸不适用),金币读数没就绪;排在画面档守卫前,
            # 读数没读到的帧先报「没读到」,不会先撞上断言。
            log.error('[cw][levelup] 金币读数未就绪(gold=None)')
            return self.round_fail(_GOLD_UNREAD_FAIL, wait=0)
        action: CwActionLevelUpParam = self.param
        env = self.env
        host = env.op if env is not None else self
        clicks = int(action.clicks)
        btn = area_center(self.ctx, _LEVEL_BTN_AREA)
        if btn is None:
            raise AssertionError(
                f'画面档缺 area:{_LEVEL_BTN_AREA}({SCREEN_NAME}),零点击')
        # 单击价:调用方传了照用,没传取对局状态现算值。
        # 金帧上报按 cost × clicks 直写金币,所以没传时先补进参数再上报;
        # 回执 detail 金帧单价恒用现算值,血帧单价用注册表每击血价。
        _price = xp_click_cost(gs)
        if action.cost is None:
            action = _dc_replace(action, cost=_price)
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(btn)   # 防吞点击(review M-5)
            level_up_at = _level_up_clicks(gs, clicks)
            for i in range(clicks):
                if i > 0:
                    time.sleep(_LEVEL_UP_ANIM_WAIT_S if i in level_up_at
                               else _LEVEL_UP_CLICK_GAP_S)
                self.ctx.controller.click(btn)
        # 备战 env 无 ledger 字段 = 备战域无商店访问账概念,跳过;
        # 记账 = 发出即记,与买/刷 op 同位。
        _led = getattr(env, 'ledger', None)
        if _led is not None:
            _led.total_xp_buy += clicks
        # 光标 park:按钮距等级显示区仅 18px,点击后光标压住 Lv.N 区会让下一帧 OCR 读错。
        host.park_cursor(before_wait=0.3, after_wait=0.15)
        if env is None:
            # 直调没有宿主画面 op 接手等待:补等经验条 / 升级动画落地。
            time.sleep(_DIRECT_SETTLE_WAIT_S)
        #  插入位置A(升级事件;发出即登记,观测 best-effort,零决策语义)。
        try:
            gs.effects.on_level_up()
        except Exception as e:   # noqa: BLE001  观测失败不阻塞对局
            log.warning('[cw][levelup] effect inventory 插入位置失败(不阻塞): %s', e)
        # 机械发出后自上报:击数 = 本批实际连点数。
        out = report_action_level_up_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'),
            executed=ShopActionExecuted(levelup_clicks=clicks))
        # 上报后一行喂入后果声明:商业间谍升级回调走状态副本侧分支(spy_shop_refresh 触发);实机端口未装 = no-op。
        # 其余触发面无声明(world_decl 为 None,本层直返)。
        cw_sim_ports.declare_world(out.world_decl)
        _blood = blood_xp_mode(gs)
        if _blood is None:
            detail = (f'买经验整批 {clicks} 击花金{_price * clicks}'
                      f'(单价{_price};级真值=下一帧观察 reconcile)')
        else:
            _hp = int(_blood[1])
            detail = (f'买经验整批 {clicks} 击花血{_hp * clicks}'
                      f'(单价{_hp};花血不花金;级真值=下一帧观察 reconcile)')
        log.info(f'[cw][levelup] {detail}')
        note_two_screen_receipt(self, action, env, gs, detail=detail)
        return self.round_success(detail)
