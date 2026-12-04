"""穿装备动作 op(CwActionWearEquipOp)——坐标参数化机械动作(显式起点,
坐标兼记账反查键;op 机械面零读屏零定位:拖拽起点 = 参数 src_cx/src_cy,
目标拖点 = 槽位参数 + back_slot_count 静态解析,零截图选档)。机械执行后
**op 内直调自己的上报函数** ``report_action_wear_equip_param``(零分派;
上报侧按坐标伴随域反查记账,op 零感知)。非终结。

机械执行零判效(用户裁定「动作 op = 机械执行」,落地判定归观察侧
reconcile 对账):发出即记账,拖后零读屏零落地判定。拖拽静默不生效属
执行环境噪声,由下一入口 heavy 实读对账暴露,重派 = 决策循环按新观察
自然承接。装备域状态容器分支 = 上报函数单点(owned −1 + 目标域整表重建)。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.controller.drag_timing import DragTiming
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.wear_equip import (
    report_action_wear_equip_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
    observed_back_slot_count,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import CwActionWearEquipParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.prep_actions import (
    PREP_DRAG_SETTLE_WAIT_S,
    TOOL_DRAG_MOVE_DURATION_S,
    TOOL_DRAG_POST_WAIT_S,
    TOOL_DRAG_PRESS_WAIT_S,
    row_drag_points,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


class CwActionWearEquipOp(CwOperation):
    """穿装备:把装备栏里的一件装备拖到前排或后排的角色身上穿上。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:拖拽已发出,仍在
    备战画面,穿戴结果由下一帧读屏确认。
    副作用:装备离开装备栏、穿到目标角色身上(以后可用拆装扳手取回)。
    等待:拖前 0.5 秒,拖后 1.5 秒;``env`` 不传(两参构造)。

    :param param: ``CwActionWearEquipParam``,可传字典
        ``{'src_cx': 1740, 'src_cy': 210, 'row': 'front', 'slot': 2}``;
        ``src_cx`` / ``src_cy`` = 装备在装备栏里的格子中心(1080p 画面坐标),取自最近一次读屏
        回执里装备栏清单(``owned_equips`` 元素的 cx/cy),读完立刻用;``row`` = 'front' /
        'back';``slot`` = 排内物理槽位(前排 1 到 4,后排 1 到后排格数),越界时报错、零拖拽;
        ``back_slot_count``(可省)= 后排格数 6 到 9,穿给后排角色时才用,不传时取对局状态里
        后排格数的读数,没有读数时带原因失败;``item_name`` / ``char_name``(可省)只进日志。
        拖一次装备栏会重排,旧坐标随之失效:连穿多件时每穿一件前重新读屏取新坐标。
    :param env: 备战域执行环境(代码内组装传入;直接调用时不传)。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionWearEquipParam,
                 env: PrepExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionWearEquipOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='wear_equip', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """穿装备单步。

        流程 = 守卫断言三形 → 拖点静态解析(row/slot/back_slot_count,
        零截图)→ 实机机械段(mouse_move 防吞点击 → 拖前固定等待 → 单次
        拖拽 → 拖后固定等待)→ park_cursor → 自上报。机械执行零判效:
        发出即记账,拖后零读屏零落地判定;拖拽静默不生效由下一入口观察
        对账暴露,重派 = 决策循环按新观察自然承接。

        [索引定义] 拖拽坐标 = src_cx/src_cy(参数显式传入,owned 装备
        条目格心 1080p)→ 目标排 avatar 拖点(screen_info 建档派生,
        slot = 排内画面物理槽位 1 基)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionWearEquipParam = self.param
        # —— 守卫断言三形(参数语义唯一所有者 = op;违法响亮暴露零拖拽,
        # 禁兜底坐标/禁负下标回环静默错点)——
        if action.row not in ('front', 'back'):
            raise AssertionError(
                f'CwActionWearEquipParam row={action.row!r} 非法(front/back)')
        # 后排布局档前缀静态解析(back_slot_count → 布局档键域;键域外 =
        # 无 area 档可解析,禁静默按 6 兜底)。现役 6-9 档全量已建档,
        # 后排 slot 7-9 自本形态起可用(旧守卫表长只匹配基线 6 的潜在
        # bug 随静态解析一并消灭)。没传格数时取对局状态里的观察值;没有
        # 观察值 = 对局状态没就绪,带原因失败(先读屏是调用方下一步做得到的
        # 事),零拖拽。
        from sr_od.application.currency_war.obs.cw_back_layout import (
            _layout_prefixes,
        )
        back_slot_count = action.back_slot_count
        if action.row == 'back' and back_slot_count is None:
            back_slot_count = observed_back_slot_count(gs)
            if back_slot_count is None:
                return self.round_fail_back_layout_unready('CwActionWearEquipParam')
        if action.row == 'back' \
                and back_slot_count not in _layout_prefixes():
            raise AssertionError(
                f'CwActionWearEquipParam back_slot_count='
                f'{back_slot_count} 域外(6-9,布局档键域)')
        prefix = ('前排' if action.row == 'front'
                  else _layout_prefixes()[back_slot_count])
        pts = row_drag_points(self.ctx, prefix)
        if not (1 <= action.slot <= len(pts)):
            raise AssertionError(
                f'CwActionWearEquipParam slot={action.slot} '
                f'越界(1-{len(pts)};row={action.row} '
                f'back_slot_count={back_slot_count})')
        target = pts[action.slot - 1]
        start = Point(int(action.src_cx), int(action.src_cy))
        if cw_sim_ports.mechanical_io_allowed():
            # 实机机械段(等待全部固定时长常量,非判效;拖拽时序与等待
            # 沿用既有口径)。
            self.ctx.controller.mouse_move(start)   # 防吞点击(截图前移光标)
            time.sleep(PREP_DRAG_SETTLE_WAIT_S)   # 拖前固定等待(非判效)
            # 传 timing 是为了按下后先停 0.5 秒再移(不传时按下即移);松开前的
            # 定住取框架常量,和其它拖拽用同一份防惯性等待。
            self.ctx.controller.drag_to(
                start=start, end=target,
                timing=DragTiming(press_wait=TOOL_DRAG_PRESS_WAIT_S,
                                  move_duration=TOOL_DRAG_MOVE_DURATION_S,
                                  release_wait=PcControllerBase.SLEEP_BEFORE_DRAG_END))
            time.sleep(TOOL_DRAG_POST_WAIT_S)   # MCP drag 异步落地(memory mcp-click-async-sleep-rule)
        else:
            # sim:占位坐标不被机械消费(环境快照通道),机械拖拽静默
            # 跳过(直连旁路 port 检查,sim-design.md §6.5);自上报照走。
            pass
        self.park_cursor(after_wait=0.1)
        # —— 自上报(机械发出后;上报侧坐标反查记账,op 零感知)——
        outcome = report_action_wear_equip_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        detail = (f'穿戴 {action.item_name}/{action.char_name}'
                  f' → ({action.row}-{action.slot}) 已发(发出即记账,'
                  '落地归观察对账)')
        if not outcome.applied:
            # 记账拒单如实进 round detail(直调方经 round 结果感知拒单;
            # 机械成功语义不变——拖拽确实已发生;不分支重试、不读屏验证,
            # 零判效/零重试纪律不受触及)。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落)'
        log.info(f'[cw][wear] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
