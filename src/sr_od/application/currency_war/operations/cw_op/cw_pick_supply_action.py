"""补给节点 pick 确认链动作 op(:class:`CwActionPickSupplyOp` 单类文件)。

机械语义:按对局状态 ``supply_opts_xy`` 坐标点卡选中 → 按画面档「按钮-确认」
中心机械确认 + 固定等待;机械链发出后先自上报 ``report_action_pick_supply_param``,
再写回执 ``note_receipt``(回执 ``detail`` 沿用 ``slot=N char=... item=...`` 格式,
名字取自对局状态名单)。零读屏、零查找。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.pick_supply import (
    report_action_pick_supply_param,
    resolve_supply_slot_content,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
    supply_unreadable_slots,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickSupplyParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_candidate,
    slot_int,
)
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

SUPPLY_SCREEN: str = '货币战争-补给'


def _reject_caller_fixable(ctx: SrContext,
                           action: CwActionPickSupplyParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;名单没读到时不报,留给 run 入口。"""
    gs = game_state_from_ctx(ctx)
    supply = gs.supply.value if gs is not None else None
    opts = supply.options if supply is not None else ()
    if not opts:
        return
    slot = slot_int(action.slot, 'slot')
    if not (1 <= slot <= len(opts)):
        raise ValueError(
            f'[cw-pick-supply] 补给选卡槽位越界:slot={slot}(可用值 1..{len(opts)})')
    reject_unknown_candidate(supply, '补给', slot,
                             force=bool(getattr(action, 'force_unknown', False)),
                             judge=supply_unreadable_slots)


class CwActionPickSupplyOp(CwOperation):
    """在补给节点领取一列补给并确认,把其中的角色与装备记进对局状态。
    起点:货币战争-补给画面(调用前先调 analyze_screen 认出本画面,候选名单与点击坐标随之写入);
    终点:确认点击已发出,结果由下一帧读屏确认。
    副作用:领取所选一列(角色入备战席、装备入装备栏),其余列放弃,不可逆。
    等待:点卡后 0.6 秒,点确认后 1.5 秒;``env`` 不传(两参构造,自己当宿主)。

    :param param: ``CwActionPickSupplyParam``,可传字典 ``{'slot': 1, 'reason': ''}``;
        ``slot`` = 补给列 1 基列号,取值 1–5。目标列什么内容都没读出(卡名行认不出、
        无角色名、无装备文字)时手动局里构造即拒;自己看过画面、确认那一列是什么的,
        带 ``force_unknown=True`` 放行(照常领卡:读得出的装备照常入账,角色记不了账,
        下一帧读备战席补上)。
    """

    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickSupplyParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickSupplyOp',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_supply', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口校验 → 点卡前读名单与坐标 → 机械执行 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action = self.param
        slot = action.slot
        supply = gs.supply.value
        opts = supply.options if supply is not None else ()
        if not opts:
            log.error('[cw-pick-supply] 补给候选名单未就绪(supply=%r)', supply)
            return self.round_fail('补给候选名单未就绪:先 analyze_screen 再动作', wait=0)
        char_name, equip_items = resolve_supply_slot_content(gs, slot)
        target_pt: Point | None = None
        if cw_sim_ports.mechanical_io_allowed():
            pts = gs.supply_opts_xy.value
            if pts is None:
                log.error('[cw-pick-supply] 补给坐标域未就绪(supply_opts_xy=None)')
                return self.round_fail('坐标未就绪，先 analyze_screen 再动作', wait=0)
            if not (1 <= slot <= len(pts)):
                raise AssertionError(
                    f'[cw-pick-supply] supply_opts_xy 越界:slot={slot} len={len(pts)}')
            xy = pts[slot - 1]
            if not (isinstance(xy, (tuple, list)) and len(xy) == 2
                    and isinstance(xy[0], int) and isinstance(xy[1], int)):
                raise AssertionError(
                    f'[cw-pick-supply] supply_opts_xy 元素非法:slot={slot} xy={xy!r}')
            target_pt = Point(xy[0], xy[1])
        confirm_pt = area_center(self.ctx, '按钮-确认', SUPPLY_SCREEN)
        if confirm_pt is None:
            raise AssertionError(f'[cw-pick-supply] 画面档缺 area:按钮-确认({SUPPLY_SCREEN})')
        if target_pt is not None:
            safe_click(self, target_pt, tag='cw-pick-supply')
        time.sleep(0.6)
        safe_click(self, confirm_pt, tag='cw-pick-supply-confirm')
        time.sleep(1.5)
        pick_outcome = report_action_pick_supply_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        world_decl: WorldDecl | None = pick_outcome.world_decl
        cw_sim_ports.declare_world(world_decl)
        detail = f'slot={slot}'
        if char_name:
            detail += f' char={char_name}'
        if equip_items and equip_items[0]:
            detail += f' item={equip_items[0]}'
        note_receipt(self, action, detail=detail, screen=SUPPLY_SCREEN)
        return self.round_success(forced_unknown_status(
            action, '补给选择确认链已发(结果已即时上报)', pick_outcome.reason,
            repairs_by_read=True),
            data=world_decl, wait=0)
