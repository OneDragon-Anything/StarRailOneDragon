"""买经验动作 op(CwActionLevelUpOp)——动作 op 重组换壳(原
``PrepLevelUpOp``,ActionOp ABC → 框架 SrOperation;机械执行后 **op 内
直调自己的上报函数** ``report_action_level_up_param``,零分派,op-layer.md
动作 op 契约)。

**整批连点形态**(迭代-prep-shop-workflow-redesign;
line_and_upgrade §2.2「一次买齐」):动作参数携带授权批击数
(``CwActionLevelUpParam.clicks``),本 op 单次执行内连点该击数——
决策帧零介入 = 授权后不再逐帧重闸,「买一半」缺陷(逐帧单击 × 静态
阈值逐帧重闸,血支付中血量跌回阈值之下即停止发出)的机制级修复。
缺省 clicks=1 兼容历史单击调用面。非终结。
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
from sr_od.application.currency_war.kernel.cw_economy import xp_click_cost
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    ShopActionExecuted,
    game_state_from_ctx,
)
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
    from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
        ShopExecEnv,
    )
    from sr_od.application.currency_war.prep_actions import PrepExecEnv

#: 画面档里的购买经验钮 area 名(备战与开商店两档同一矩形,点击点恒取备战档)。
_LEVEL_BTN_AREA: str = '备战标识-购买经验'

#: 直调(不传执行环境)时停光标以后补等的秒数:等经验条 / 升级动画落地。
_DIRECT_SETTLE_WAIT_S: float = 1.0


class CwActionLevelUpOp(CwOperation):
    """买经验(整批连点形态:连点授权击数 → 停光标 → 上报。
    起点:货币战争-备战或货币战争-备战-开商店画面(调用方先认出);
    终点:连点买经验按钮授权击数,动作已发出并上报逻辑态,停留原画面
    (判效归下一帧观察)。非终结。

    参数(``CwActionLevelUpParam``,字段语义见词表类说明):
    - ``clicks``:连点击数,至少 1(小于 1 报错,零点击);
    - ``cost``:可省。单击花金,0 或正整数(负数报错,零点击);不传时动作 op
      取对局状态现算的单击价;
    - ``auth_basis``:授权依据,记录字段,可省。

    ``env`` 不传 = 直接调用:停光标后补等 1 秒等动画落地。bot 路径传执行环境
    (备战域 ``PrepExecEnv`` / 商店域 ``ShopExecEnv``),停光标的等待沿用宿主
    时序、不补等。点击点恒取备战画面档「备战标识-购买经验」中心——开商店
    画面档里这个按钮是同一个矩形;不读屏找钮,画面档缺该 area →
    AssertionError(零点击)。
    """

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionLevelUpParam,
                 env: PrepExecEnv | ShopExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionLevelUpOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='level_up', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """买经验整批(line_and_upgrade §2.2 一次买齐:授权批击数在
        决策侧预授权帧算定,执行帧不再重闸——实付上界 = 授权值)。

        执行 = 单次 op 内连点 ``clicks`` 击(决策循环零介入,防「逐帧
        单击 × 静态阈值逐帧重闸」的部分级复发);击数缺省 1 = 历史单击
        调用面兼容。经验/等级/金真值 = 上报函数单点直写(击数 =
        ``executed.levelup_clicks`` 喂实际连点数;金分支 = ``action.cost``
        ×clicks 直写,cost 没传时先补成对局状态现算的单击价再上报)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionLevelUpParam = self.param
        env = self.env
        host = env.op if env is not None else self
        clicks = int(action.clicks)
        if clicks < 1:
            raise AssertionError(
                f'CwActionLevelUpParam clicks={clicks} 不合法(至少 1 击)')
        if action.cost is not None and int(action.cost) < 0:
            raise AssertionError(
                f'CwActionLevelUpParam cost={action.cost} 不合法(单击价不能为负)')
        btn = area_center(self.ctx, _LEVEL_BTN_AREA)
        if btn is None:
            raise AssertionError(
                f'画面档缺 area:{_LEVEL_BTN_AREA}({SCREEN_NAME}),零点击')
        # 单击价:调用方传了照用;没传取对局状态现算值(观察优先、逻辑兜底,
        # kernel 单一源)。上报写进对局状态的金币数按 cost × clicks 直写,
        # 所以先补进参数再上报;回执 detail 里的单价恒用现算值。
        _price = xp_click_cost(gs)
        if action.cost is None:
            action = _dc_replace(action, cost=_price)
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(btn)   # 防吞点击(review M-5)
            for _ in range(clicks):
                self.ctx.controller.click(btn)
        # else sim:机械执行分支静默成功(直连旁路 port 检查,sim-design.md §6.5)
        # 商店访问账(shop 域 visit 汇总口径;备战 env 无 ledger 字段 =
        # 备战域无访问账概念,跳过——发出即记账,与买/刷 op 同位)。
        _led = getattr(env, 'ledger', None)
        if _led is not None:
            _led.total_xp_buy += clicks
        # 光标 parking(审计 P0 = M38 level 毒化注入点):按钮距等级显示区 18px,
        # 点击后光标压住 Lv.N 区 → 下帧 OCR 读错(4 毒化 3 位面的链头)。park 后再继续。
        host.park_cursor(before_wait=0.3, after_wait=0.15)
        if env is None:
            # 直调没有宿主画面 op 接手等待:补等经验条 / 升级动画落地。
            time.sleep(_DIRECT_SETTLE_WAIT_S)
        #  插入位置A(升级事件;发出即登记,观测 best-effort,零决策语义)。
        try:
            gs.effects.on_level_up()
        except Exception as e:   # noqa: BLE001  观测失败不阻塞对局
            log.warning('[cw][levelup] effect inventory 插入位置失败(不阻塞): %s', e)
        # —— 自上报(机械发出后;op-layer.md §1.2):击数 = 本批实际连点数 ——
        out = report_action_level_up_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'),
            executed=ShopActionExecuted(levelup_clicks=clicks))
        # 动作后果声明喂入(声明化单轨,op「上报后一行喂入」同形;
        # 商业间谍升级回调状态副本侧分支 = spy_shop_refresh 触发,实机端口
        # 未装 = no-op)。其余触发面无声明(world_decl None 本层直返)。
        cw_sim_ports.declare_world(out.world_decl)
        detail = (f'买经验整批 {clicks} 击花金{_price * clicks}'
                  f'(单价{_price};级真值=下一帧观察 reconcile)')
        log.info(f'[cw][levelup] {detail}')
        note_two_screen_receipt(self, action, env, gs, detail=detail)
        return self.round_success(detail)
