"""卖备战席角色动作 op(CwActionSellBenchOp)——参数面迁移形态:op 机械面
全自持(op 内现读点位表 + 模块级 ``drag_char_guarded`` 原语 + ``sell_point``
出售区单一源,零 executor 点表零 gs 读),拖点 = row_area_centers 裸中心
(角色拖动族权威派生式,拖点权威分域申报见 prep_actions.row_area_centers
docstring)。机械执行后 op 内直调自己的上报函数
``report_action_sell_bench_param``(零分派,op-layer.md §1.2 动作 op 契约),
再写回执(两屏动作:画面名与形态按动作从备战还是商店发出区分,
``cw_action_receipt.note_two_screen_receipt``)。非终结。

双域词表动作(备战域经 ``PrepExecEnv``、商店域经 ``ShopExecEnv`` 执行链):
env 仅消费两处元数据——``executor.screen_name``(域坐标权威画面分派)与
``ledger``(商店访问账卖出计数),其余零消费。``executor=None`` 形态 =
缺省备战档 + ledger 照走(getattr 容缺读):现役装配面恒注入完整 executor,
None = MCP 直调等「无 env 可用」的合法形态,不触发 ShopExecEnv docstring
所述「端口未注入即 AttributeError」(该描述针对旧「op 经 env.executor 消费
_ctx/_op 点表」形态,本 op 已零消费 executor)。

机械执行零判效:拖后不做像素验证,落地事实归观察侧 reconcile 对账;
拖拽静默不生效属执行环境噪声,由下一入口观察对账暴露,重试 = 决策
循环按新观察自然重派。记账拒单帧(越界/陈旧提案 = 账未落但拖拽已
发出)如实进 round detail,直调方按 detail 感知后处置 = 重读板面按
新状态重派,禁补拖(补拖会双卖)。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.sell_bench import (
    report_action_sell_bench_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import CwActionSellBenchParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_two_screen_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.prep_actions import (
    drag_char_guarded,
    row_area_centers,
    sell_point,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
        ShopExecEnv,
    )
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


class CwActionSellBenchOp(CwOperation):
    """卖备战席角色:把备战栏一个槽里的角色拖到出售区卖掉,换金币。
    起点:货币战争-备战 或 货币战争-备战-开商店画面(调用前先调 analyze_screen 认出画面;
    对局状态里当前画面是开商店时按开商店画面档取坐标,否则按备战画面档);终点:拖拽已发出,
    仍在原画面,角色离席与金币由下一帧读屏确认。
    副作用:该槽角色被卖掉,不可逆。拖拽已经发出后即使对局状态没记这笔也不要补拖
    (补拖会卖两次):看运行结果里的状态文案,重新读屏后再决定下一步。
    等待:拖后等 1 秒(卖出动画);``env`` 不传(两参构造)。

    :param param: ``CwActionSellBenchParam``,可传字典 ``{'slot': 3}``;``slot`` = 备战栏物理
        槽位,取值 1 到 9,越界时报错、零拖拽。``expect``(可省)= 提案时该槽的角色名,bot 路径
        的过期提案防线(直接调用不用传);``income`` / ``reason`` / ``convert_reason``(可省)
        只进记录。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionSellBenchParam,
                 env: PrepExecEnv | ShopExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionSellBenchOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='sell_bench', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """卖备战槽角色:drag 槽中心 → 出售区机械拖拽。

        执行坐标边(op 自持):slot = 1 基物理槽位(1-9),索引 ``pts[slot - 1]``
        取备战栏-N area 中心。守卫断言 AssertionError 响亮暴露零拖拽(越界
        fail-closed;零值/负下标回环 = 静默错点同防,下界显式闭合;空点表 =
        建档漂移哨语义同断言)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionSellBenchParam = self.param
        slot = int(action.slot)
        # —— 域坐标权威画面(env 元数据分派;零副作用元数据读)——
        _screen_name = str(getattr(
            getattr(self.env, 'executor', None), 'screen_name', SCREEN_NAME))
        # —— 点位现读(screen_info 静态档;零截图零识别零 gs)——
        pts = row_area_centers(self.ctx, '备战栏', screen_name=_screen_name)
        if not (1 <= slot <= len(pts)):
            # 参数违法由 op 自判(skills/sr-od-dev-currency-war/references/flow/action-op.md §1 决策侧参数现算
            # 契约):越界 = 决策逻辑 bug,守卫断言响亮暴露零拖拽(禁兜底
            # 坐标/禁零值或负下标回环);len(pts)==0 = 画面档缺失/档案损坏
            # (建档漂移哨,同断言响亮暴露)。
            raise AssertionError(
                f'CwActionSellBenchParam slot={slot} 越界'
                f'(1-{len(pts)};画面档={_screen_name})')
        if cw_sim_ports.mechanical_io_allowed():
            # 实机机械段(失焦守卫 + 统一拖拽原语,中心拖 + hold0;
            # 落点 = 出售区单一源,sell_point 的 area 缺失 RuntimeError
            # 上抛 = 建档漂移哨,共享原语既有形态保留)。
            drag_char_guarded(self, self.ctx, pts[slot - 1],
                              sell_point(self.ctx, screen_name=_screen_name))
            # 卖出动画固定等待(用户口述口径:卖出动画 1s;非判效)。
            time.sleep(1.0)
        else:
            # sim:机械拖拽静默跳过(直连旁路 port 检查,sim-design.md
            #);自上报照走(两执行面同源)。
            pass
        # 商店访问账(shop 域 visit 汇总口径;备战 env 无 ledger 字段 =
        # 备战域无访问账概念,跳过——发出即记账,与买/刷 op 同位)。
        _led = getattr(self.env, 'ledger', None)
        if _led is not None:
            _led.total_sell += 1
        # —— 自上报(机械发出后;槽位反查记账,op 零感知)——
        outcome = report_action_sell_bench_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        detail = f'卖备战槽{slot} ✓(发出即记账,落地归观察对账)'
        if not outcome.applied:
            # 记账拒单如实进 round detail(直调方经 round 结果感知拒单;
            # 机械成功语义不变——拖拽确实已发生;禁补拖:拒单 = 账未落,
            # 补拖会双卖,处置 = 重读板面按新状态重派)。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落)'
        log.info(f'[cw][sell_bench] {detail}')
        note_two_screen_receipt(self, action, self.env, gs, detail=detail)
        return self.round_success(detail)
