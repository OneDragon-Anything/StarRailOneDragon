"""关店动作 op(CwActionCloseShopOp)。一 op 一文件。

机械语义:点画面档「按钮-商店开关」中心(开关金币商店面板的可点击面是面板主体,
不点「收起」文字区)+ 固定等待 → 自上报 ``report_action_close_shop_param``
(leave_screen 结构离屏清场)→ 写回执 ``note_receipt``。零读屏、零查找:画面由
调用方在调用前认出(bot 商店环只在开商店画面发关店;agent ``analyze_screen`` 认出
开商店再调);零转移验证,落地归下一帧观察侧对账。``env`` 可省(体内不读)。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.close_shop import (
    report_action_close_shop_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SHOP_SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionCloseShopParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
    ShopExecEnv,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.prep_actions import SHOP_CLOSE_ANIM_S
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

#: 开关金币商店面板的 area(开商店画面档;矩形罩住整个面板主体,中心点即实锤可点处)。
_SHOP_TOGGLE_AREA: str = '按钮-商店开关'


class CwActionCloseShopOp(CwOperation):
    """关店:点一下商店开关,收起金币商店面板,回到备战画面。
    起点:货币战争-备战-开商店画面(调用前先调 analyze_screen 认出本画面);终点:收起点击已
    发出,画面回到货币战争-备战,由下一帧读屏确认。
    副作用:消耗零 —— 只收起面板,不花任何资源。对局状态里的商店牌面随之清掉,再开店后
    重新读屏才有牌面。
    等待:点击后 1 秒(面板收起动画);``env`` 不传(两参构造,体内不读)。

    :param param: ``CwActionCloseShopParam``,可传字典 ``{'reason': ''}``;``reason``(可省)
        只进记录。"""

    #: 终结动作(执行即本画面访问结束,返回主循环)。
    terminal = True
    #: 结束本次访问等待秒数(无转移动画等待语义)。
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionCloseShopParam,
                 env: ShopExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionCloseShopOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='close_shop', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点画面档「按钮-商店开关」中心 → 固定等待 → 清场上报 → 写回执。

        没有对局上下文 → 首轮即返回失败,零点击、不上报、不写回执。画面档缺
        area → 守卫断言,零点击不产行。收起与否归下一帧观察;点击未生效 = 外循环
        下一帧重认开商店画面重派。

        清场上报后一行声明喂入(动作后果声明化喂入契约 = design.md §2.2 契约 3;
        实机端口未装 = no-op,sim 装配后驱动后端纯转移分支结束本次访问备战);
        round data 携带声明(journal 记账面)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        pt = area_center(self.ctx, _SHOP_TOGGLE_AREA, SHOP_SCREEN_NAME)
        if pt is None:
            raise AssertionError(
                f'画面档缺 area:{_SHOP_TOGGLE_AREA}({SHOP_SCREEN_NAME}),零点击')
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(pt)   # 防吞点击(同买牌/刷新口径)
            self.ctx.controller.click(pt)
        log.info(f'[cw-shop] Close click @({pt.x},{pt.y})')
        time.sleep(SHOP_CLOSE_ANIM_S)
        world_decl = self._report_leave_screen(gs)
        note_receipt(self, self.param, screen=SHOP_SCREEN_NAME)
        return self.round_success('关店点击已发(机械交回,零转移验证)',
                                  data=world_decl)

    def _report_leave_screen(self, gs: GameState) -> WorldDecl | None:
        """清场上报(``report_action_close_shop_param`` = leave_screen 结构
        离屏写):已关残留同样陈旧故同清;失败不阻塞动作链。返回声明并经端口
        喂入(上报后一行喂入,动作后果声明化喂入契约)。

        :param gs: 对局状态(入口取到的那个;没有对局状态的分派在入口已失败)。
        """
        try:
            outcome = report_action_close_shop_param(
                gs, self.param,
                ChannelSig(family='logic_action',
                           actor=type(self).__name__, mode='compute'))
            cw_sim_ports.declare_world(outcome.world_decl)
            return outcome.world_decl
        except Exception as e:  # noqa: BLE001  清场失败不阻塞动作链
            log.warning('[cw][shop] 关店清场写入失败(不阻塞): %s', e)
            return None
