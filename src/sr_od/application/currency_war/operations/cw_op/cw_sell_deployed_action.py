"""卖上阵角色动作 op(CwActionSellDeployedOp)——动作 op 重组换壳
(原 ``SellDeployedOp``)。参数面迁移形态:机械半自持(op 内现读点位表
+ 模块级 ``drag_char_guarded`` 原语 + ``sell_point`` 出售区单一源,零
executor 点表;对局状态只在没传后排格数时读一次观察值——cap 守卫按
格数静态闭合,决策侧参数现算契约),拖点 = row_area_centers 裸中心(角色拖动族权威
派生式,拖点权威分域申报见 prep_actions.row_area_centers docstring)。
机械执行后 op 内直调自己的上报函数 ``report_action_sell_deployed_param``
(零分派,op-layer.md §1.2 动作 op 契约)。非终结。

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
from sr_od.application.currency_war.kernel.cw_action_report.sell_deployed import (
    report_action_sell_deployed_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
    observed_back_slot_count,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import CwActionSellDeployedParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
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
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


class CwActionSellDeployedOp(CwOperation):
    """卖上阵角色:把前排或后排一个槽里的角色拖到出售区卖掉,换金币。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:拖拽已发出,仍在
    备战画面,角色离席与金币由下一帧读屏确认。
    副作用:该槽角色被卖掉(带着的装备退回装备栏),不可逆。拖拽已经发出后即使对局状态没记
    这笔也不要补拖(补拖会卖两次):看运行结果里的状态文案,重新读屏后再决定下一步。
    等待:拖后等 1 秒(卖出动画);``env`` 不传(两参构造)。

    :param param: ``CwActionSellDeployedParam``,可传字典 ``{'row': 'front', 'slot': 2}``;
        ``row`` = 'front'(前排)或 'back'(后排);``slot`` = 排内物理槽位,前排 1 到 4,后排 1 到
        后排格数,越界时报错、零拖拽;``back_slot_count``(可省)= 后排格数 6 到 9,卖后排角色
        时才用,不传时取对局状态里后排格数的读数,没有读数时带原因失败。``income`` /
        ``reason`` / ``expect``(可省)只进记录。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionSellDeployedParam,
                 env: PrepExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionSellDeployedOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='sell_deployed', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """卖上阵角色:排槽中心 → 出售区机械拖拽。

        执行坐标边(op 自持):(row, slot) 直接定排与排内 1 基物理槽号
        (front 1-4 / back 1-N,后排拖点按 back_slot_count 布局档静态解析——
        扩格帧后排 7-9 可直卖)。静态合法域(row ∈ {'front','back'};
        前排 1 ≤ slot ≤ 前排容量 / 后排 1 ≤ slot ≤ back_slot_count;
        slot ≤ 画面该排点位表)守卫断言 AssertionError 响亮暴露零拖拽
        (越界 fail-closed;零值/负下标回环 = 静默错点同防,下界显式闭合)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionSellDeployedParam = self.param
        from sr_od.application.currency_war.kernel.cw_exec_state import (
            DEPLOYED_FRONT_CAPACITY,
        )
        from sr_od.application.currency_war.obs.cw_back_layout import (
            _layout_prefixes,
        )
        # —— 守卫断言(参数语义唯一所有者 = op;违法响亮暴露零拖拽,
        # 禁兜底坐标/禁零值或负下标回环静默错点)——
        row = str(action.row)
        slot = int(action.slot)
        if row not in ('front', 'back'):
            raise AssertionError(
                f'CwActionSellDeployedParam row={row!r} 非法(front/back)')
        back_slot_count = action.back_slot_count
        if row == 'front':
            cap_row = DEPLOYED_FRONT_CAPACITY
        else:
            # 没传格数:取对局状态里的观察值;没有观察值 = 对局状态没就绪,带原因
            # 失败(先读屏是调用方下一步做得到的事),零拖拽。
            if back_slot_count is None:
                back_slot_count = observed_back_slot_count(gs)
                if back_slot_count is None:
                    return self.round_fail_back_layout_unready(
                        'CwActionSellDeployedParam')
            if back_slot_count not in _layout_prefixes():
                # 布局档键域外禁静默按 6 兜底(前排域不查——域不涉则忽略,
                # MoveUnit 同式)。
                raise AssertionError(
                    f'CwActionSellDeployedParam back_slot_count='
                    f'{back_slot_count} 域外(6-9,布局档键域)')
            cap_row = back_slot_count
        if not (1 <= slot <= cap_row):
            # cap 上界 = 参数静态闭合(原 gs 现读 back_capacity_of 中途
            # 读数已拔除,机械路径零 gs 依赖)。
            raise AssertionError(
                f'CwActionSellDeployedParam {row} slot={slot} '
                f'越界(1-{cap_row};back_slot_count={back_slot_count})')
        prefix = ('前排' if row == 'front' else _layout_prefixes()[cap_row])
        pts = row_area_centers(self.ctx, prefix)
        if not (1 <= slot <= len(pts)):
            raise AssertionError(
                f'CwActionSellDeployedParam {row}槽号 {slot} 超出画面'
                f'点位表({len(pts)} 槽——扩格帧需 screen_info 补建档)')
        src = pts[slot - 1]
        if cw_sim_ports.mechanical_io_allowed():
            # 实机机械段(失焦守卫 + 统一拖拽原语,中心拖 + hold0;
            # 落点 = 出售区单一源,sell_point 的 area 缺失 RuntimeError
            # 上抛 = 建档漂移哨,共享原语既有形态保留)。
            drag_char_guarded(self, self.ctx, src, sell_point(self.ctx))
            # 卖出动画固定等待(用户口述口径:卖出动画 1s;非判效)。
            time.sleep(1.0)
        else:
            # sim:机械拖拽静默跳过(直连旁路 port 检查,sim-design.md
            #);自上报照走(两执行面同源)。
            pass
        # —— 自上报(机械发出后;槽位反查记账,op 零感知)——
        outcome = report_action_sell_deployed_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        detail = f'卖{row}排{slot} ✓(发出即记账,落地归观察对账)'
        if not outcome.applied:
            # 记账拒单如实进 round detail(直调方经 round 结果感知拒单;
            # 机械成功语义不变——拖拽确实已发生;禁补拖:拒单 = 账未落,
            # 补拖会双卖,处置 = 重读板面按新状态重派)。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落)'
        log.info(f'[cw][sell_deployed] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
