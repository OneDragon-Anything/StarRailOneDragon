"""梦境交织共舞弹窗选舞伴确认链动作 op(:class:`CwActionSetDancePartnersOp` 单类文件,一 op 一文件;
域共享 env 见 ``cw_overlay_pick_env``;形态直译奇兽花园 ``cw_pick_chimera_action.py``)。

机械语义:逐个点选 ``param.slots`` 的候选(点击坐标 = 状态容器 ``dream_dance_opts[s - 1].xy``,
观察上报,按 1 基槽号取;段间固定等待,无识别无分支)→ 确认钮单发;机械链发出后直调自上报唯一入口
``report_action_set_dance_partners``。多段点击合法(单击原子条款:判段间内容非段数——段间
只有动作本体,零判效)。

守卫断言(防 bug,非决策):slots ≤ 2 个、严格升序;每个 slot 在 ``1..len(_opts)`` 界内、xy 非空、
该项未带「已选择」标记(已选的卡不点——反选语义未实证,设计 §2.6)。不满足 = AssertionError
零点击,禁坐标现算回退。

起点:货币战争-备战-梦境交织共舞画面(调用方保证);终点:确认已发出,停留原画面
(弹窗关否归下一帧观察)。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_set_dance_partners,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionSetDancePartnersParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
    OverlayPickExecEnv,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

#: 画面名(= obs/cw_dream_dance_obs.DREAM_DANCE_SCREEN;本层不依 obs,字面量同值)。
DREAM_DANCE_SCREEN: str = '货币战争-备战-梦境交织共舞'

#: 两次点选之间与点选到确认之间的固定等待(选中描边动画窗;零判效)。
SELECT_SETTLE_WAIT_S: float = 0.6
#: 确认点击后的固定等待。
CONFIRM_SUCCESS_WAIT_S: float = 0.9


class CwActionSetDancePartnersOp(CwOperation):
    """梦境交织共舞弹窗选舞伴确认链(逐个点选 → 确认)。
    起点:货币战争-备战-梦境交织共舞画面(动作执行时);终点:点选并确认已发出,停留原画面
    (判效归下一帧观察)。

    本动作不消费 ``env.need_select``(选中半 = ``param.slots`` 逐个点选,传 False 仅为满足签名)。
    """

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionSetDancePartnersParam,
                 env: OverlayPickExecEnv):
        CwOperation.__init__(self, ctx, op_name='CwActionSetDancePartnersOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='set_dance_partners', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """机械执行(逐个点选 slots → 确认钮单发 + 固定等待;零判效零重试)。

        点击坐标 = 状态容器 ``dream_dance_opts[s - 1].xy``(观察上报,按 1 基槽号取;
        状态容器缺席/越界/缺坐标/目标已选 = 守卫断言 AssertionError,禁坐标现算回退)。
        确认 = 画面档「按钮-确认选择」查找点击(不带 until = 动作 op 禁验证;area 缺失 = 显式失败)。
        """
        param = self.param
        env = self.env
        op = env.op
        slots = list(param.slots)
        assert len(slots) <= 2, (
            f'[cw-dream] slots 超过 2 个(弹窗只选 2 名舞伴,策略器 bug): slots={slots}')
        assert slots == sorted(set(slots)), (
            f'[cw-dream] slots 须严格升序互不重复(策略器 bug): slots={slots}')
        _gs = game_state_from_ctx(self.ctx)
        _opts = (_gs.dream_dance_opts.value if _gs is not None else None) or []
        assert _opts, (
            '[cw-dream] 状态容器 dream_dance_opts 缺席/空(观察上报'
            f'缺失,禁坐标现算回退): slots={slots}')
        for slot in slots:
            assert 1 <= slot <= len(_opts), (
                f'[cw-dream] slot 越界状态容器候选槽(策略器 bug): '
                f'slot={slot} len={len(_opts)}')
            _opt = _opts[slot - 1]
            assert _opt.xy is not None, (
                '[cw-dream] 状态容器候选缺 xy(观察上报未产坐标,禁'
                f'二次取点): slot={slot} opt={_opt!r}')
            assert not _opt.selected, (
                '[cw-dream] 目标候选已带「已选择」标记(已选的卡不点,反选语义未实证): '
                f'slot={slot} opt={_opt!r}')
        if cw_sim_ports.mechanical_io_allowed():
            for slot in slots:
                pt = Point(*_opts[slot - 1].xy)
                op.ctx.controller.mouse_move(pt)
                op.ctx.controller.click(pt)
                # 段间只有动作本体,无识别无分支(单击原子条款合法形态);零判效。
                time.sleep(SELECT_SETTLE_WAIT_S)
        # else sim:机械执行分支静默成功(直连旁路 port 检查,sim-design.md §6.5)
        env.round_result = op.round_by_find_and_click_area(
            op.screenshot(), DREAM_DANCE_SCREEN, '按钮-确认选择',
            success_wait=CONFIRM_SUCCESS_WAIT_S)
        # 自上报(机械链发出后;零写,契约面统一)。上报后一行声明喂入(实机端口未装 = no-op;
        # sim 装配后驱动后端);round data 携带声明(journal 记账面)。
        world_decl = None
        gs = game_state_from_ctx(self.ctx)
        if gs is not None:
            outcome = report_action_set_dance_partners(
                gs, param,
                ChannelSig(family='logic_action',
                           actor=type(self).__name__, mode='compute'))
            world_decl = outcome.world_decl
            cw_sim_ports.declare_world(world_decl)
        return self.round_success('舞伴点选确认已发', data=world_decl)
