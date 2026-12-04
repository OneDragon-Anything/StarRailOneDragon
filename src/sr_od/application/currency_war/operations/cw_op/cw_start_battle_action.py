"""出战动作 op(CwActionStartBattleOp)——单击原子形态:按画面档固定坐标点一次
右下主按钮 → 自上报 → 写回执,零读屏零收尾零验证——点击后世界什么样(弹窗渲染/
画面转移)op 不管,交回主循环下一帧重新识别(点击后弹窗归独立弹窗 op,经主循环
阶段一身份分发接管)。

点击点 = 画面档「按钮-出战」中心,画面档固定取备战、不取开商店:右下主按钮的
三种文案(出战 / 免战「跳过」/ 下一节点茶歇的「幕后茶歇」)是同一个整钮,字区
中心落在整钮内;开商店画面档里这个按钮同位,但商店面板开着时点它只会收起
面板、不进战斗,所以出战只在备战画面发。画面由调用方在调用前认出(bot = 主循环
按画面身份派发备战画面 op;agent = analyze_screen),op 不截图找按钮。

免战「跳过」子态不靠找钮判断,来源分两条路径:
- bot 路径(``env`` 在场):备战执行器分派前认画面形态,把结论写进
  ``env.skip_substate``,本 op 只读;
- 直调路径(``env`` 为空):读对局状态效果库存里「免战牌」在场且余量大于 0,
  且当前节点在免战辖域内(辖域词表与模拟后端同一个常量
  ``sim.cw_sim_backend.CW_SKIP_NODE_KINDS``)。

直接调用(``env`` 为空)的入口检查:对局状态当前画面是「货币战争-备战-开商店」
→ 带原因失败、零点击不上报不写回执——商店面板开着时点出战按钮只会收起面板、
不进战斗,调用方要先关店、重新读一次屏再调。bot 不在商店开着的帧上分派出战,
这一查只挡直接调用。

备战环 / 达标分支动作发出核 / 恢复局锁定直出战三路径经同一注册表分派到达本
op,禁各写一套点击段。执行序(单一语义):
  1. ``mechanical_io_allowed()`` 门下 mouse_move + click 单击一次(sim
     装配后机械分支静默跳过,状态副本反应由自上报承接);直接调用时点完等
     ``terminal_wait`` 再往下走(没有宿主接手这段等待);
  2. 自上报(跳过子态事实携带;上报后一行声明喂入,实机端口未装 = no-op,
     sim 装配后驱动后端 battle_resolve / battle_skip);
  3. 写回执(``detail`` = round status,``screen`` = 备战,免战跳过带
     ``extra={'skip_substate': True}``);
  4. round_success 返回主循环(备战画面 op 正常终结,终结等待 = ``terminal_wait``)。

**round 结果契约**:成功态 = 点击已执行,恒成功——没有「找不到按钮」出口;画面档
缺 area → AssertionError(零点击不产行)。消费面 = runner 包络 ``last_launch_ok``
旁路(round 结果映射;分派前被拦下的形态不经本 op)。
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
    """直调路径(``env`` 为空)的免战「跳过」子态:读对局状态效果库存里「免战牌」。

    跳过子态成立要三条同时满足:免战牌条目在账、余量大于 0、当前节点在免战辖域
    内(免战牌只在普通战斗节点把出战钮换成跳过;辖域词表 = 模拟后端的
    ``CW_SKIP_NODE_KINDS``,实机出现面要校准时那一个常量改值、两条路径一起跟)。
    节点类型没读到按不在辖域算。

    Returns:
        (是不是跳过子态, round 状态文案)。条目不在账里 → 按常规出战记账,文案
        注明「免战状态未读到」——条目不在,可能是这一局没拿到免战牌,也可能是
        账里缺这一条,回执如实说。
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
    """出战单击(点右下主按钮 → 上报 → 写回执,返回主循环;语义见模块头)。
    起点:货币战争-备战画面(调用方先认出);终点:点击已执行并上报逻辑态,
    停留原画面(弹窗渲染/画面转移归下一帧观察,判效零内建)。

    参数(``CwActionStartBattleParam``)没有必填字段。``env`` 不传 = 直接调用:
    入口先查对局状态当前画面——是「货币战争-备战-开商店」就带原因失败(零点击、
    不上报、不写回执);免战「跳过」子态按对局状态判(模块头);点完等 3 秒。
    bot 路径传执行环境 ``PrepExecEnv``。

    终结动作:发出即本备战访问终结(返回主循环战斗分支);终结等待 =
    ``terminal_wait``(消费点经注册表读类属性;出战点击后的弹窗渲染窗由
    本等待覆盖,弹窗处理归独立弹窗 op)。
    """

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
        """出战单击序列(成功态契约 = 点击已执行,见模块头)。

        免战「跳过」子态:``env`` 在场读 ``env.skip_substate``(执行器分派前写);
        ``env`` 为空读对局状态里免战牌的余量与当前节点类型。子态事实随自上报
        携带(免战次数递减语义 = 上报时,非「验证落地后」——op 零验证)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        if self.env is None and gs.current_screen.value == SHOP_SCREEN_NAME:
            # 对局状态没就绪的两类失败出口之一:原因是调用方下一步做得到的事
            # (先关店、重新读屏),所以带原因回给调用方、首轮即返回。bot 路径
            # 不会走到这里(不在商店开着的帧上分派出战),命中 = 流程 bug。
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
        # else sim:机械执行分支静默成功(直连旁路 port 检查,状态副本反应
        # 由紧随的自上报承接)
        if self.env is None:
            # 直接调用没有宿主接手终结等待:点完自己等满再返回,调用方拿回
            # 控制权时弹窗渲染 / 画面转移已经落地。
            time.sleep(self.terminal_wait)
        # —— 自上报(机械发出后;跳过子态事实携带,免战递减 = 上报时)——
        # 上报后一行声明喂入(动作后果声明化喂入契约;实机端口未装 = no-op,
        # sim 装配后驱动后端 battle_resolve / battle_skip)。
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
