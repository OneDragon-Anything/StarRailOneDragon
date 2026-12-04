"""刷新商店动作 op(CwActionRefreshShopOp)——动作 op 重组换壳
(ActionOp ABC → 框架 SrOperation;op-layer.md §1.2 动作 op 契约)。一 op 一文件。

**终结跳写申报**:金账扣费 = 上报函数状态容器直读当次刷价(费用单一源 =
``gs.shop_refresh_cost`` 状态容器;2026-10-16 用户裁决:刷新与买牌/升级/
卖牌同款,上报即按当次价扣金,实机和模拟器两边逻辑态——推翻 2026-09-21「金仍不写」
旧裁定;环境刷新触发器的发放金 = 环境通道,见 kernel/cw_env_grants);
刷后牌面 = ``write_logic_rand`` 随机态
(用户裁定,以实际观察为准;真值 = 下一入口观察)。**刷新计数由本
op 自上报统一触发**(``report_action_refresh_shop_param``:付费/全量
计数经 ``gs.effects.record_refresh`` 唯一入口;免费分支 = 状态容器字段
``gs.free_refresh_left`` Field 值判定与扣减,未观察保守按付费——次数
是记账面非决策闸,判定职能收尾观察边界,本 op 零读屏)。sim 与生产
同一段 op 代码同口自上报同一上报函数(驱动器不执行刷新——终结动作
截停序列后由消费侧 op 执行,刷新事实唯一生产点 = 本 op 的自上报);
上报后自己写一条回执 ``note_receipt``(店内形态 = 无 detail、载荷带动作)。

``env``(商店执行环境)可省:bot 的商店循环派发时传入(宿主 = 商店画面 op,带进店时
按画面档取好的刷新钮与访问账);agent 直调不传,刷新钮按画面档「按钮-刷新」现取、
访问账不记。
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

# 刷新点击后固定等待(重掷动画收敛):固定时长即收的时长常量,与买牌
# 点击后固定 sleep 同风格。等待不是判效——牌面/金真值判读不在动作内
# 自证,交下一入口观察对账。
REFRESH_CLICK_SETTLE_WAIT_S: float = 1.0


class CwActionRefreshShopOp(CwOperation):
    """刷新商店:点一下刷新钮,商店牌行换一批新牌。
    起点:货币战争-备战-开商店画面(调用前先调 analyze_screen 认出本画面);终点:刷新点击已
    发出,仍在开商店画面,新牌面由下一帧读屏确认。
    副作用:有免费刷新次数时用掉 1 次、不花金币;没有时花金币(金额 = 读屏读到的当前刷价,
    没读到按基础价 2 记),不可逆。刷新后对局状态里的牌面只是推算值,买牌前要重新读屏。
    等待:点击后 1 秒;``env`` 不传(两参构造,刷新钮按画面档「按钮-刷新」现取)。

    :param param: ``CwActionRefreshShopParam``,可传字典 ``{'reason': '找核心牌'}``;
        ``reason``(可省)只进记录。"""

    #: 终结动作(执行即本画面访问结束,返回主循环)。
    terminal = True
    #: 结束本次访问等待秒数(无转移动画等待语义)。
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionRefreshShopParam,
                 env: ShopExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionRefreshShopOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='refresh_shop', is_start_node=True)
    def run(self) -> OperationRoundResult:
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        env = self.env
        # 宿主:经商店循环派发时是商店画面 op(经它拿控制器、记访问账);直调没有宿主,
        # 自己当宿主,刷新钮按画面档现取、访问账不记。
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
        # 当次刷价进访问账:免费帧记 0(免费刷新真路径实扣 0;免费与否与上报函数
        # 同源同式 = free_refresh_left 值判定);非免费帧刷价在场用现值,未观察 / 0
        # 回基价。读数走 .value 读口(Field 对象直接进算术会报错)。
        _left = gs.free_refresh_left.value
        _free_frame = _left is not None and int(_left) > 0
        _refresh_fee = 0 if _free_frame else (
            gs.shop_refresh_cost.value or REFRESH_COST_BASE)
        if env is not None:
            env.ledger.spend_executed += _refresh_fee
            env.ledger.total_refresh += 1
        # 自上报 = 刷新计数统一触发 + Field 免费分支扣减 + payload 随机态
        # 采样(见模块头与上报函数 docstring)。free 传 None = 上报函数
        # Field 值判定;金账不喂(生产观察覆盖)。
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
