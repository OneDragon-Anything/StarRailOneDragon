"""出战动作 op:按画面档固定坐标点一次右下主按钮 → 自上报 → 写回执,零读屏零验证,
点击后的画面转移 / 弹窗交给主循环下一帧重新识别。
点的是画面档「按钮-出战」中心——出战 / 免战「跳过」/「幕后茶歇」三种文案是同一个整钮;
商店面板开着时点它只会收起面板、不进战斗,所以出战只在备战画面发。
免战「跳过」子态:``env`` 在场读 ``env.skip_substate``;``env`` 为空读对局状态里免战牌
余量与当前节点(辖域 = sim.cw_sim_backend.CW_SKIP_NODE_KINDS)。成功态 = 点击已执行,恒成功;
画面档缺 area → AssertionError(零点击)。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.start_battle import (
    report_action_start_battle_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_from_ctx,
    node_kind_of,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    SHOP_SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionStartBattleParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl
    from sr_od.application.currency_war.prep_actions import PrepExecEnv

#: 画面档里的出战钮 area 名(出战 / 跳过 / 幕后茶歇三种文案同一个整钮)。
_BATTLE_BTN_AREA: str = '按钮-出战'


#: 直接调用入口检查的失败文案(对局状态没就绪:调用方先关店、重新读屏)。
_SHOP_OPEN_FAIL: str = '商店面板开着:先调关店 op 收店,重读一次屏再出战'


def _skip_substate_from_state(gs: GameState) -> tuple[bool, str]:
    """直调路径(env 为空)的免战「跳过」子态判定:免战牌条目在账、余量大于 0、当前节点在
    免战辖域内,三条同时满足(辖域词表 = sim.cw_sim_backend.CW_SKIP_NODE_KINDS)。
    条目不在账里 → 按常规出战记账,文案注明「免战状态未读到」。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        STRATEGY_EFFECTS,
    )
    spec = STRATEGY_EFFECTS.get('免战牌')
    entry = gs.effects.first(spec.id) if spec is not None else None
    if entry is None:
        return False, '出战已点击(免战状态未读到)'
    from sr_od.application.currency_war.sim.cw_sim_backend import (
        CW_SKIP_NODE_KINDS,
    )
    if node_kind_of(gs) not in CW_SKIP_NODE_KINDS:
        return False, '出战已点击'
    return (entry.remaining_uses or 0) > 0, '出战已点击'


class CwActionStartBattleOp(CwOperation):
    """出战:点一下右下主按钮,进入本节点的战斗。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:点击已发出,画面
    转到战斗(由下一帧读屏确认)。
    副作用:进入战斗,不可逆。对局状态里免战牌在场且本节点可跳过时,点的是「跳过」,免战牌
    次数减 1。
    等待:点击后等 3 秒(弹窗与转场动画);``env`` 不传(两参构造)。
    两种画面不要调:对局状态里当前画面是「货币战争-备战-开商店」时本 op 带原因失败、零点击
    (商店面板开着时点这个按钮只会收起面板,要先关店、重新读屏再出战);下一节点是茶歇
    (右下按钮写着「幕后茶歇」)时点了会进茶歇。

    :param param: ``CwActionStartBattleParam``,可传字典 ``{}``(没有业务字段)。"""

    #: 终结动作(发出即本备战访问终结)。
    terminal = True

    #: 终结返回等待秒数(覆盖出战点击后的弹窗渲染窗;消费点经注册表读
    #: 类属性;直接调用时 op 自己等)。
    terminal_wait = 3

    def __init__(self, ctx: SrContext, param: CwActionStartBattleParam,
                 env: PrepExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionStartBattleOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='start_battle', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """出战单击序列(成功态契约 = 点击已执行,见模块头);免战次数递减语义发生在上报时,op 零验证。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        if self.env is None and gs.current_screen.value == SHOP_SCREEN_NAME:
            # bot 不在商店开着的帧上分派出战,走到这里 = 流程 bug。
            log.error('[cw][battle] 直接调用出战时对局状态当前画面是开商店,'
                      '零点击失败:%s', _SHOP_OPEN_FAIL)
            return self.round_fail(_SHOP_OPEN_FAIL, wait=0)
        action = self.param
        btn = area_center(self.ctx, _BATTLE_BTN_AREA, SCREEN_NAME)
        if btn is None:
            raise AssertionError(
                f'画面档缺 area:{_BATTLE_BTN_AREA}({SCREEN_NAME}),零点击')
        if self.env is not None:
            skip_substate = bool(self.env.skip_substate)
            status = '出战已点击'
        else:
            skip_substate, status = _skip_substate_from_state(gs)
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(btn)
            self.ctx.controller.click(btn)
        # sim 装配时走这条:机械分支静默跳过,状态反应由紧随的自上报承接
        if self.env is None:
            # 直接调用没有宿主接手终结等待:点完自己等满再返回,调用方拿回
            # 控制权时弹窗渲染 / 画面转移已经落地。
            time.sleep(self.terminal_wait)
        # 自上报(机械发出后):免战次数递减语义发生在上报时,不是验证落地后
        # (实机端口未装 = no-op;sim 装配后驱动后端 battle_resolve / battle_skip)。
        outcome = report_action_start_battle_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'),
            session=getattr(getattr(self.ctx, 'cw_match', None),
                            'session', None),
            skip_substate=skip_substate)
        world_decl: WorldDecl | None = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        note_receipt(self, action, detail=status, screen=SCREEN_NAME,
                     extra={'skip_substate': True} if skip_substate else None)
        log.info('[cw][battle] %s → 交回外循环',
                 status + ('(跳过子态)' if skip_substate else ''))
        return self.round_success(status, data=world_decl)
