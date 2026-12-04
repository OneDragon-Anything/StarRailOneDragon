"""点晶矿动作 op(CwActionCollectOreOp)——动作 op 重组换壳
(原 ``CollectOreOp``,ActionOp ABC → 框架 SrOperation;机械执行后
**op 内直调自己的上报函数** ``report_action_collect_ore_param``,零分派,
op-layer.md §1.2 动作 op 契约)。载荷 = kernel ``select_ore_clicks``
产出的有序点击列,本 op 纯机械逐个点。非终结。"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.collect_ore import (
    report_action_collect_ore_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_prep_actions import (
    ORE_CLICK_HARD_CAP,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionCollectOreParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv

#: 备战画面档里的奖励区 area 名:晶矿只出现在这个矩形里,点击点必须落在其中。
_REWARD_AREA: str = '区域-奖励'


class CwActionCollectOreOp(CwOperation):
    """点晶矿:按参数给的坐标逐个点,零读屏零排序零截断(挑选归决策侧 kernel 单一源)。
    起点:货币战争-备战画面(调用方先认出);终点:点完参数里的每个晶矿,动作已
    发出并上报逻辑态,停留原画面(判效归下一帧观察)。非终结。

    参数(``CwActionCollectOreParam``):``points`` = 按点击顺序排列的晶矿
    坐标 ``(x, y)`` 列表(1080p 画面坐标,取自最近一次读屏回执里的晶矿坐标),
    至少 1 个、至多 ``ORE_CLICK_HARD_CAP`` 个;每个点必须落在备战画面档
    「区域-奖励」矩形内——有任何一个不落在里面就报错,一个都不点(只管要真点
    的那一面;模拟局的坐标是合成的身份键,不查)。

    ``env`` 不传 = 直接调用,行为与 bot 路径相同。席满时部分晶矿可能没点开,
    由后续观察回补。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionCollectOreParam,
                 env: PrepExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionCollectOreOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='collect_ore', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """逐坐标采晶矿(R4 机械执行半;载荷 = kernel ``select_ore_clicks``
        产出的有序点击列)。

        大晶矿优先/上界挑选归决策侧 kernel 单一源(动作发出点构造载荷),本方法
        纯机械逐个点(用户指导:晶矿
        飞行动画最长 ~2s → 点完等满动画;去向 = 备战/商店/装备栏)。零读屏
        零排序零截断;席满时部分晶矿可能没点开——由后续 heavy 观察自然回补。
        掉箱感知随之删除(掉箱归下一帧观察 → CwActionOpenBoxParam 分支)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionCollectOreParam = self.param
        host = self.env.op if self.env is not None else self
        if not action.points:
            # 参数违法由 op 自判(skills/sr-od-dev-currency-war/references/flow/action-op.md §1 决策侧参数现算
            # 契约):空载荷 = 挑选面无对象(挑选归决策侧 kernel 单一源),
            # 守卫断言响亮暴露零点击。
            raise AssertionError(
                'CwActionCollectOreParam 载荷为空'
                '(挑选归决策侧 kernel,空载荷 = 无对象)')
        if len(action.points) > ORE_CLICK_HARD_CAP:
            raise AssertionError(
                f'CwActionCollectOreParam 载荷 {len(action.points)} '
                f'超硬上限 {ORE_CLICK_HARD_CAP}(挑选越权)')
        if cw_sim_ports.mechanical_io_allowed():
            # 不读屏的落点检查:坐标是调用方给的,晶矿只在奖励区里;有一个点不在
            # 奖励区 = 参数给错,全部查完再点(不许点了一半才发现)。只挡要真点
            # 的那一面——模拟局的晶矿坐标是状态副本合成的身份键,不在画面坐标系
            # 里,也没有机械点击可挡,不查。
            area = self.ctx.screen_loader.get_area(SCREEN_NAME, _REWARD_AREA)
            rect = area.pc_rect if area is not None else None
            if rect is None:
                raise AssertionError(
                    f'画面档缺 area:{_REWARD_AREA}({SCREEN_NAME}),零点击')
            for _x, _y in action.points:
                if not (rect.x1 <= _x <= rect.x2 and rect.y1 <= _y <= rect.y2):
                    raise AssertionError(
                        f'CwActionCollectOreParam 点({_x}, {_y}) 不在'
                        f'{_REWARD_AREA} 矩形 {rect} 内,一个都不点')
        for _x, _y in action.points:
            center = Point(_x, _y)
            if cw_sim_ports.mechanical_io_allowed():
                self.ctx.controller.mouse_move(center)   # 防吞点击(截图前移光标)
                self.ctx.controller.click(center)
            host.park_cursor(after_wait=0.1)
        # 用户口径:飞行动画最长 ~2s → 等满(固定等待归产生动画的操作)
        time.sleep(2.0)
        # —— 自上报(机械发出后;op-layer.md §1.2):摘晶矿 + 收入待吸收窗 ——
        report_action_collect_ore_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'),
            session=getattr(getattr(self.ctx, 'cw_match', None),
                            'session', None))
        detail = (f'采晶矿 {len(action.points)} 个(载荷机械点;'
                  f'动画等待 2s,晶矿未消由下一帧观察回补)')
        log.info(f'[cw][ore] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
