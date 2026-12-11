"""点晶矿动作 op:载荷 = kernel ``select_ore_clicks`` 产出的有序点击列,本 op 纯机械逐个点,
机械执行后直调自己的上报函数。非终结。"""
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

#: kernel 判全批席满时的回执受阻码(词表登记 = note_action_receipt docstring):
#: 特殊受阻形态 = 点击已机械发出但预计零开启,区别于分派前拦截的「未发出」。
_RECEIPT_REASON_BENCH_FULL: str = '未执行:备战席无空格(状态容器判席满)'


def _reject_caller_fixable(ctx: SrContext, action: CwActionCollectOreParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;参照物没就绪时不报,留给 run。"""
    if not action.points:
        raise ValueError(
            'CwActionCollectOreParam 载荷为空'
            '(挑选归决策侧 kernel,空载荷 = 无对象)')
    if len(action.points) > ORE_CLICK_HARD_CAP:
        raise ValueError(
            f'CwActionCollectOreParam 载荷 {len(action.points)} '
            f'超硬上限 {ORE_CLICK_HARD_CAP}(挑选越权)')
    # 不读屏的落点检查:晶矿只在奖励区里,有一个点不在 = 参数给错;
    # 全部查完再点,不许点了一半才发现。模拟局晶矿坐标是状态副本合成的身份键,
    # 不在画面坐标系里,不查。
    if not cw_sim_ports.mechanical_io_allowed():
        return
    area = ctx.screen_loader.get_area(SCREEN_NAME, _REWARD_AREA)
    rect = area.pc_rect if area is not None else None
    if rect is None:
        return
    for _x, _y in action.points:
        if not (rect.x1 <= _x <= rect.x2 and rect.y1 <= _y <= rect.y2):
            raise ValueError(
                f'CwActionCollectOreParam 点({_x}, {_y}) 不在'
                f'{_REWARD_AREA} 矩形 {rect} 内,一个都不点')


class CwActionCollectOreOp(CwOperation):
    """点晶矿:按给定坐标逐个点掉备战画面上的晶矿。
    起点:货币战争-备战画面,有晶矿可点(调用前先调 analyze_screen 认出本画面,晶矿坐标随之
    给出);终点:点击已发完,仍在备战画面,晶矿消失与进账由下一帧读屏确认。
    副作用:消耗零 —— 只领奖励,不花任何资源。
    等待:点完后等 2 秒(晶矿飞行动画);``env`` 不传(两参构造)。

    :param param: ``CwActionCollectOreParam``,可传字典
        ``{'points': [[1300, 400], [1350, 420]]}``;``points`` = 按点击顺序排列的晶矿坐标列表,
        至少 1 个、至多 12 个,取自最近一次读屏回执里的晶矿坐标;任何一个点不在备战画面档
        「区域-奖励」矩形内时报错,一个都不点。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionCollectOreParam,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionCollectOreOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='collect_ore', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """逐坐标采晶矿(载荷 = kernel ``select_ore_clicks`` 产出的有序点击列;挑选归决策侧)。
        零读屏零排序零截断,纯机械逐个点;上报返回的 kernel 判定消费进回执
        (全批席满 = 受阻码,部分席满 = detail 注记),晶矿未消由下一帧观察回补。
        掉箱归下一帧观察(CwActionOpenBoxParam 分支)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionCollectOreParam = self.param
        host = self.env.op if self.env is not None else self
        if cw_sim_ports.mechanical_io_allowed():
            area = self.ctx.screen_loader.get_area(SCREEN_NAME, _REWARD_AREA)
            rect = area.pc_rect if area is not None else None
            if rect is None:
                raise AssertionError(
                    f'画面档缺 area:{_REWARD_AREA}({SCREEN_NAME}),零点击')
        for _x, _y in action.points:
            center = Point(_x, _y)
            if cw_sim_ports.mechanical_io_allowed():
                self.ctx.controller.mouse_move(center)   # 防吞点击(截图前移光标)
                self.ctx.controller.click(center)
            host.park_cursor(after_wait=0.1)
        # 晶矿飞行动画最长 ~2s,等满
        time.sleep(2.0)
        # 自上报(机械发出后):摘晶矿 + 收入待吸收窗;kernel 已按状态容器 bench
        # 逐点判席满(零读屏),判定消费进回执 reason/detail,不另设拦截闸
        outcome = report_action_collect_ore_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'),
            session=getattr(getattr(self.ctx, 'cw_match', None),
                            'session', None))
        if outcome.reason == 'bench_full_no_open':
            reason = _RECEIPT_REASON_BENCH_FULL
            detail = (f'采晶矿 {len(action.points)} 个(载荷机械点):'
                      '点击已全部机械发出,状态容器判备战席满预计 0 颗开启,'
                      '腾出空格后由下一帧观察回补')
        elif outcome.reason == 'ore_partial_open_skipped':
            reason = ''
            detail = (f'采晶矿 {len(action.points)} 个(载荷机械点):'
                      '部分点位因备战席满被跳过,已开与未开由下一帧观察对账')
        else:
            reason = ''
            detail = (f'采晶矿 {len(action.points)} 个(载荷机械点;'
                      f'动画等待 2s,晶矿未消由下一帧观察回补)')
        log.info(f'[cw][ore] {detail}')
        note_receipt(self, action, reason=reason, detail=detail,
                     screen=SCREEN_NAME)
        return self.round_success(detail)
