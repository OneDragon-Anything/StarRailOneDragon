"""开店动作 op(CwActionOpenShopOp)。一 op 一文件。

机械语义:点画面档「按钮-商店开关」中心(开关金币商店面板的可点击面是面板主体,
不点「商店」文字区)+ 固定等待 → 自上报 ``report_action_open_shop_param``(零写)
→ 写回执 ``note_receipt``。零读屏、零查找:画面由调用方在调用前认出(bot = 备战
画面 op 的开店流程段;agent ``analyze_screen`` 认出备战画面再调);面板开没开归
下一帧观察侧对账。``env`` 可省(体内不读)。

模拟局(机械执行不可达)不点,改向端口报一次点击源:模拟后端靠点击源推进商店态,
本 op 不找钮以后这是模拟局开店唯一的入口。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_open_shop_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionOpenShopParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.prep_actions import SHOP_OPEN_ANIM_S
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv

#: 开关金币商店面板的 area(备战画面档;矩形罩住整个面板主体,中心点即实锤可点处)。
_SHOP_TOGGLE_AREA: str = '按钮-商店开关'

#: 模拟局向端口报的点击源键:沿用模拟后端登记的「按钮-商店」——它与实机点的
#: 「按钮-商店开关」是同一个按钮,后端按键分派状态机转移。
_SIM_CLICK_SOURCE: str = '按钮-商店'


class CwActionOpenShopOp(CwOperation):
    """开店:点一下商店开关,打开金币商店面板。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面;面板已经开着时点同一个
    开关是收起,所以调之前先确认画面);终点:商店面板展开(货币战争-备战-开商店画面),牌面
    由下一帧读屏写入对局状态。
    副作用:消耗零 —— 只打开面板,不花任何资源。
    等待:点击后 1 秒(面板展开动画);``env`` 不传(两参构造,体内不读)。

    :param param: ``CwActionOpenShopParam``,可传字典 ``{}``(没有业务字段)。"""

    #: 终结动作(面板展开后本次备战访问结束,返回主循环重新识别)。
    terminal = True

    #: 终结返回等待秒数。
    terminal_wait = 1.0

    def __init__(self, ctx: SrContext, param: CwActionOpenShopParam,
                 env: PrepExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionOpenShopOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='open_shop', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口检查 → 点画面档「按钮-商店开关」中心 → 光标停靠 → 固定等待 → 上报 → 写回执。

        没有对局上下文 → 首轮即返回失败,零点击、不上报、不写回执。画面档缺
        area → 守卫断言,零点击不产行。

        点击后把光标停到中立区:商店开关紧邻备战画面的识别区,光标停在上面会污染
        下一帧读屏。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        pt = area_center(self.ctx, _SHOP_TOGGLE_AREA, SCREEN_NAME)
        if pt is None:
            raise AssertionError(
                f'画面档缺 area:{_SHOP_TOGGLE_AREA}({SCREEN_NAME}),零点击')
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(pt)   # 防吞点击(同关店口径)
            self.ctx.controller.click(pt)
            log.info(f'[cw-shop] Open click @({pt.x},{pt.y})')
            self.park_cursor()
            time.sleep(SHOP_OPEN_ANIM_S)
        else:
            # 模拟局:不点,向端口报一次点击源,后端按它推进商店态。端口交回的
            # round 结果不作发出判读——点击经端口受理即已发出。
            cw_sim_ports.click_answer(self, SCREEN_NAME, _SIM_CLICK_SOURCE, None, None)
        report_action_open_shop_param(
            gs, self.param,
            ChannelSig(family='logic_action', actor=type(self).__name__, mode='compute'))
        note_receipt(self, self.param, screen=SCREEN_NAME)
        return self.round_success('开商店已发')
