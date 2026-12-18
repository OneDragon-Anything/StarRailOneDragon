"""聘用书选择选卡动作 op(:class:`CwActionPickHireLetter` 单类文件)。

机械语义:入口先按画面档识别标志判定画面(不在聘用书选择画面就带原因失败,零点击——
点选不可逆,选错一张就当场消耗掉,不冒错画面点击的险);通过后点画面档
「候选卡-N」中心 + 固定等待 → 自上报 ``report_action_pick_hire_letter_param``
(零字段写)→ 写回执 ``note_receipt``。点击坐标按画面档直算;判定之外零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_pick_hire_letter_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickHireLetterParam,
)
from sr_od.application.currency_war.obs.cw_hire_letter_obs import (
    HIRE_LETTER_SCREEN,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.context.sr_context import SrContext

#: 点击后的固定等待(角色入席、弹窗关闭回备战动画;零判效,选没选成看下一帧读屏)。
HIRE_SETTLE_WAIT_S: float = 1.5


def _reject_caller_fixable(action: CwActionPickHireLetterParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError。"""
    slot = slot_int(action.slot, 'slot')
    if not 1 <= slot <= 4:
        raise ValueError(
            f'[cw-pick-hire-letter] 卡位越界:slot={slot}(可用值 1-4,画面从左到右)')


class CwActionPickHireLetter(CwOperation):
    """在聘用书选择弹窗点选一张候选角色卡(点选即定,角色入备战席,弹窗自己关闭)。
    起点:货币战争-备战-聘用书选择画面(调用前先调 analyze_screen 看四张候选的
    名字 / 羁绊 / 试用标,从 extras.cards 里挑好 slot);终点:点选已发出,结果由
    下一帧读屏确认。
    副作用:聘用书当场消耗、角色入席,点选不可逆——本弹窗没有关闭按钮,必须选一张。
    等待:点击后 1.5 秒;``env`` 不传(两参构造)。
    画面判定:本 op 与动作 op 族「入口不做画面级判定」的通用规范不同,入口先截图按
    画面档识别标志判定画面,不在聘用书选择画面就带原因失败、零点击——点选不可逆,
    错画面点击没有回头路,特此登记例外。

    :param param: ``CwActionPickHireLetterParam``,可传字典 ``{'slot': 2, 'reason': ''}``;
        ``slot`` = 第几张候选卡,1 基取值 1-4(画面从左到右,= extras.cards 里的
        ``slot``);越界或不是整数在构造 op 时报错拒绝,零点击。
    """

    #: 选卡即终结(发出去就结束本次访问,回主循环重观察);等待已在 op 内睡完。
    terminal = True
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickHireLetterParam):
        _reject_caller_fixable(param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickHireLetter',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_hire_letter', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 画面判定 → 机械点击 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        slot = int(action.slot)
        if not self.at_screen(self.screenshot(), HIRE_LETTER_SCREEN):
            log.error('[cw-pick-hire-letter] 当前不在聘用书选择画面,零点击')
            return self.round_fail(
                '不在聘用书选择画面:先 analyze_screen 认出本画面(点选不可逆,'
                '不在这一画面不点击)', wait=0)
        pt = area_center(self.ctx, f'候选卡-{slot}', HIRE_LETTER_SCREEN)
        if pt is None:
            raise AssertionError(
                f'画面档缺 area:候选卡-{slot}({HIRE_LETTER_SCREEN}),零点击')
        # —— 机械执行 ——
        safe_click(self, pt, tag='cw-pick-hire-letter')
        time.sleep(HIRE_SETTLE_WAIT_S)
        outcome = report_action_pick_hire_letter_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        detail = f'聘用书选卡(第 {slot} 张)'
        log.info('[cw-pick-hire-letter] %s reason=%s', detail, action.reason)
        note_receipt(self, action, detail=detail, screen=HIRE_LETTER_SCREEN)
        return self.round_success(detail, data=outcome.world_decl, wait=0)
