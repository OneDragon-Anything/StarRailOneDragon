"""遭遇节点 pick 确认链动作 op(:class:`CwActionPickEncounterOp` 单类文件)。

机械语义:按画面档「遭遇卡-其一/其二」中心点卡选中 → 按画面档「按钮-选择」
中心机械确认 + 固定等待;机械链发出后立即自上报 ``report_action_pick_encounter_param``
并写回执 ``note_receipt``。零读屏、零查找。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.pick_encounter import (
    report_action_pick_encounter_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickEncounterParam,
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
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

ENCOUNTER_SCREEN: str = '货币战争-遭遇节点'   # = cw_screen_encounter_observer.ENCOUNTER_SCREEN(本层不依画面 op,字面量同值)


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionPickEncounterParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时只查槽位是不是 1 或 2,其余留给 run 入口。"""
    slot = slot_int(action.slot, 'slot')
    gs = game_state_from_ctx(ctx)
    enc = gs.encounter.value if gs is not None else None
    opts = enc.options if enc is not None else ()
    if slot not in (1, 2) or (opts and not (1 <= slot <= len(opts))):
        raise ValueError(
            f'[cw][guard] 遭遇选卡槽位越界:slot={slot}(可用值 1..{len(opts)})')


class CwActionPickEncounterOp(CwOperation):
    """在遭遇节点选一张卡并确认,把所选分支记进对局状态。
    起点:货币战争-遭遇节点画面(调用前先调 analyze_screen 认出本画面);终点:确认点击已发出,
    结果由下一帧读屏确认。
    副作用:选定遭遇分支(难度档与奖励随之定下),不可逆。
    等待:点卡后 0.8 秒,点确认后 1.0 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionPickEncounterParam``,可传字典 ``{'slot': 1, 'reason': ''}``;
        ``slot`` = 遭遇卡 1 基卡位,取值 1–2(1 = 遭遇卡-其一,2 = 遭遇卡-其二)。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickEncounterParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickEncounterOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_encounter', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单 → 机械执行 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        slot = action.slot
        enc = gs.encounter.value
        opts = enc.options if enc is not None else ()
        if not opts:
            log.error('[cw-pick-encounter] 遭遇候选名单未就绪(encounter=%r)', enc)
            return self.round_fail('遭遇候选名单未就绪:先 analyze_screen 再动作', wait=0)
        opt = opts[slot - 1]
        # 遭遇卡没有规范名(候选 = 难度档 + 奖励),回执里用难度档标识选了哪张卡。
        opt_name = f'难度{opt.difficulty}'
        card_area = '遭遇卡-其一' if slot == 1 else '遭遇卡-其二'
        card = area_center(self.ctx, card_area, ENCOUNTER_SCREEN)
        if card is None:
            raise AssertionError(f'[cw-pick-encounter] 画面档缺 area:{card_area}({ENCOUNTER_SCREEN})')
        confirm_pt = area_center(self.ctx, '按钮-选择', ENCOUNTER_SCREEN)
        if confirm_pt is None:
            raise AssertionError(f'[cw-pick-encounter] 画面档缺 area:按钮-选择({ENCOUNTER_SCREEN})')
        safe_click(self, card, tag='cw-encounter')
        time.sleep(0.8)
        safe_click(self, confirm_pt, tag='cw-encounter-confirm')
        time.sleep(1.0)
        outcome = report_action_pick_encounter_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl = outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        note_receipt(self, action, detail=f'slot={slot} name={opt_name}',
                     screen=ENCOUNTER_SCREEN)
        return self.round_success('遭遇选择确认链已发(结果已即时上报)',
                                  data=world_decl, wait=0)
