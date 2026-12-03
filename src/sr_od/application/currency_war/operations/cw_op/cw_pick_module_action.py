"""机心巧匠改装弹窗 pick 确认链动作 op(:class:`CwActionPickModuleOp` 单类文件,
一 op 一文件;族契约与共享 env 见 ``cw_overlay_pick_env``;形态直译奇兽花园
``cw_pick_chimera_action.py`` 含 ``need_select``)。

机械语义:``env.need_select`` 驱动的选中半(点候选——点击坐标 = 状态容器
``machinist_module_opts[slot - 1].xy``,观察上报,按 1 基槽号取)→ 确认钮单发;机械链发出后
直调自上报唯一入口 ``report_action_pick_module``。已是选中卡时流程侧只发确认
(need_select=False,点已选卡是否取消未实证,不赌)。

起点:货币战争-备战-机心巧匠改装画面(调用方保证);终点:确认已发出,停留原画面
(弹窗关否归下一帧观察)。
"""
from __future__ import annotations

import time

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_pick_module,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickModuleParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
    OverlayPickExecEnv,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

#: 画面名(= obs/cw_machinist_module_obs.MACHINIST_MODULE_SCREEN;本层不依 obs,字面量同值)。
MACHINIST_MODULE_SELECT_SCREEN: str = '货币战争-备战-机心巧匠改装'

#: 选中后到点确认之间的固定等待(卡底白描边动画窗;零判效)。
#: 初版拍定值,待实机复核(弹窗关闭时点 vs 选中+确认等待预算)。
SELECT_SETTLE_WAIT_S: float = 0.6
#: 确认点击后的固定等待。初版拍定值,待实机复核。
CONFIRM_SUCCESS_WAIT_S: float = 0.9


class CwActionPickModuleOp(CwOperation):
    """机心巧匠改装弹窗 pick 确认链(选中[need_select] → 确认)。
    起点:货币战争-备战-机心巧匠改装画面(动作执行时);终点:点选模组并确认;动作已发出,
    停留原画面(判效归下一帧观察)。确认 = 局内不可逆的改装选择,且按角标价格扣金币。

    为什么带 ``need_select``:弹窗是游戏的强制模态,在场即读得到选中态
    (``gs.machinist_module_selected_slot``,观察上报);目标卡是否已是选中卡是画面事实
    (观察上报,不是决策),已是选中卡就只确认——点已选卡是否取消未实证,不赌。
    """

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickModuleParam,
                 env: OverlayPickExecEnv):
        CwOperation.__init__(self, ctx, op_name='CwActionPickModuleOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='pick_module', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """机械执行(选中半[need_select] → 确认钮单发 + 固定等待;零判效零重试)。

        选中半:点击坐标 = 状态容器 ``machinist_module_opts[param.slot - 1].xy``(观察上报,
        按 1 基槽号取;状态容器缺席/越界/缺坐标 = 守卫断言 AssertionError,禁坐标现算回退)。
        确认 = 画面档「按钮-确认选择」查找点击(不带 until = 动作 op 禁验证;area 缺失 =
        显式失败)。
        """
        param = self.param
        env = self.env
        op = env.op
        if env.need_select:
            _gs = game_state_from_ctx(self.ctx)
            _opts = (_gs.machinist_module_opts.value if _gs is not None else None) or []
            assert _opts, (
                '[cw-pick-module] 状态容器 machinist_module_opts 缺席/空(观察上报'
                f'缺失,禁坐标现算回退): slot={param.slot}')
            assert 1 <= param.slot <= len(_opts), (
                f'[cw-pick-module] param.slot 越界状态容器选项槽(策略器 bug): '
                f'slot={param.slot} len={len(_opts)}')
            _opt = _opts[param.slot - 1]
            assert _opt.xy is not None, (
                '[cw-pick-module] 状态容器选项缺 xy(观察上报未产坐标,禁'
                f'二次取点): slot={param.slot} opt={_opt!r}')
            pt = Point(*_opt.xy)
            if cw_sim_ports.mechanical_io_allowed():
                op.ctx.controller.mouse_move(pt)
                op.ctx.controller.click(pt)
            # else sim:机械执行分支静默成功(直连旁路 port 检查,sim-design.md §6.5)
            time.sleep(SELECT_SETTLE_WAIT_S)
        env.round_result = op.round_by_find_and_click_area(
            op.screenshot(), MACHINIST_MODULE_SELECT_SCREEN, '按钮-确认选择',
            success_wait=CONFIRM_SUCCESS_WAIT_S)
        # 自上报(机械链发出后;零写,契约面统一)。上报后一行声明喂入(实机端口未装 = no-op;
        # sim 装配后驱动后端);round data 携带声明(journal 记账面)。
        world_decl = None
        gs = game_state_from_ctx(self.ctx)
        if gs is not None:
            outcome = report_action_pick_module(
                gs, param,
                ChannelSig(family='logic_action',
                           actor=type(self).__name__, mode='compute'))
            world_decl = outcome.world_decl
            cw_sim_ports.declare_world(world_decl)
        return self.round_success('机心巧匠改装确认已发', data=world_decl)
