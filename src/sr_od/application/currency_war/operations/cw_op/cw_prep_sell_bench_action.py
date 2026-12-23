"""卖备战席角色动作 op(CwActionSellBenchOp),两屏动作(从备战或商店发出时按动作取对应画面档写回执),非终结。
env 仅消费 executor.screen_name 与 ledger(商店访问账卖出计数);env=None = 缺省备战档 + ledger 照走,是 MCP 直调的合法形态。
拖后不做判效,落地事实归观察;记账拒单(越界/陈旧提案 = 账未落但拖拽已发出)如实进 round detail,禁补拖(补拖会双卖)。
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
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_slot,
    slot_int,
)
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


def _reject_caller_fixable(ctx: SrContext, action: CwActionSellBenchParam,
                           env: PrepExecEnv | ShopExecEnv | None) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;点表为空时不报,留给 run 里的哨兵。"""
    screen_name = str(getattr(getattr(env, 'executor', None), 'screen_name', SCREEN_NAME))
    pts = row_area_centers(ctx, '备战栏', screen_name=screen_name)
    slot = slot_int(action.slot, 'slot')
    if pts and not 1 <= slot <= len(pts):
        raise ValueError(
            f'CwActionSellBenchParam slot={slot} 越界'
            f'(1-{len(pts)};画面档={screen_name})')
    reject_unknown_slot(game_state_from_ctx(ctx), 'bench', slot,
                        force=bool(getattr(action, 'force_unknown', False)))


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
        只进记录。目标格是未知格(对局状态里 ``kind='unknown'``)时,构造 op 就被拒绝,报错里
        写着「是未知格」;换一个格子,或等下一帧认出来再调。自己看过画面、确定这一格是什么的,
        参数里带 ``force_unknown=True`` 就照常执行、照常记账;卖出收入这类要知道角色是谁才记得上
        的账不记,以之后一次读屏为准,哪几笔没记写在运行结果的状态文案里。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionSellBenchParam,
                 env: PrepExecEnv | ShopExecEnv | None = None):
        _reject_caller_fixable(ctx, param, env)
        CwOperation.__init__(self, ctx, op_name='CwActionSellBenchOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='sell_bench', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """卖备战槽角色:drag 槽中心 → 出售区机械拖拽。
        slot = 1 基物理槽位(1-9),索引 pts[slot - 1] 取备战栏-N area 中心;空点表守卫断言,零拖拽。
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
        # 空点表(len(pts)==0)= 画面档缺失/损坏,哨兵暴露(槽位越界在构造 op 时拒绝)。
        if not pts:
            raise AssertionError(
                f'画面档缺 area:备战栏-*({_screen_name}),零拖拽')
        if cw_sim_ports.mechanical_io_allowed():
            # 实机机械段:统一拖拽原语从槽中心拖到出售区。
            # sell_point 的 area 缺失时 RuntimeError 直接上抛(不兜底)。
            drag_char_guarded(self, self.ctx, pts[slot - 1],
                              sell_point(self.ctx, screen_name=_screen_name))
            time.sleep(1.0)
        else:
            # sim 局机械拖拽跳过;自上报照走(两执行面同源)。
            pass
        # 备战 env 无 ledger 字段 = 备战域无商店访问账概念,跳过;
        # 记账 = 发出即记,与买/刷 op 同位。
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
            # 拒单 = 拖拽已发生但账未落;禁补拖(补拖会双卖)。
            # 处置:重读板面按新状态重派。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落)'
        detail = forced_unknown_status(action, detail, outcome.reason)
        log.info(f'[cw][sell_bench] {detail}')
        note_two_screen_receipt(self, action, self.env, gs, detail=detail)
        return self.round_success(detail)
