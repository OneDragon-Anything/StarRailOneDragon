"""统一拖动动作 op:全域移动四元组载荷,机械拖拽源点位 → 目标点位;
拖点 = prep_actions.domain_slot_point(角色卡裸中心)。非终结。
机械执行零判效:拖后零验证,静默不生效由下一入口 heavy 实读对账暴露。
已知坑:占槽换位存在「前排未生效/后排成功」的不一致实机样本(未钉结论)——
本 op 不判断占位、不拒、禁静默换槽,失败治理归计划执行期重观察与决策循环重派。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.move_unit import (
    report_action_move_unit_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_from_ctx,
    max_units_of,
    observed_back_slot_count,
    team_size_used_of,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import CwActionMoveUnitParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_slot,
    slot_int,
)
from sr_od.application.currency_war.prep_actions import (
    domain_slot_point,
    drag_char_guarded,
    row_area_centers,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv

_CW = CurrencyWarService()


def _unit_name_at(gs: GameState, domain: str, slot: int) -> str | None:
    """从当前对局状态按域和 1 基槽位反查角色名，查不到或槽位为空返回 None。"""
    idx = slot - 1
    if domain == 'bench':
        bview = gs.bench.value
        if bview is None or not 0 <= idx < len(bview.slots):
            return None
        b = bview.slots[idx]
        if b.kind == 'unit' and b.unit is not None:
            return b.unit.char_id
        return None
    dview = gs.deployed.value
    if dview is None:
        return None
    slots = dview.front_slots if domain == 'front' else dview.back_slots
    if not 0 <= idx < len(slots):
        return None
    u = slots[idx]
    return u.char_id if u is not None else None


def _check_position_violation(
    gs: GameState,
    action: CwActionMoveUnitParam,
) -> str | None:
    """校验本次拖动是否触发角色前后台站位冲突，冲突时返回违例说明，否则返回 None。"""
    checks: list[tuple[str, str]] = []
    if action.dst_domain in ('front', 'back'):
        src_char = _unit_name_at(gs, action.src_domain, int(action.src_slot))
        if src_char is not None:
            checks.append((src_char, action.dst_domain))
    if action.src_domain in ('front', 'back'):
        dst_char = _unit_name_at(gs, action.dst_domain, int(action.dst_slot))
        if dst_char is not None:
            checks.append((dst_char, action.src_domain))

    row_cn = {'front': '前台', 'back': '后台'}
    for char_id, target_domain in checks:
        ch = _CW.get_char(char_id)
        if ch is None or ch.position not in ('front', 'back'):
            continue
        if ch.position != target_domain:
            return (
                f'站位不匹配：{char_id}只能站{row_cn[ch.position]}，'
                f'不能部署到{row_cn[target_domain]}（如需强制部署请传 force=True）'
            )
    return None


def _cap_read_of(gs: GameState) -> bool:
    """可上阵上限读数就绪与否:deploy_cap 或 level 有观察读数才算;
    开局种子(来源 logic_rand 的猜测值)不算读数,与 observed_back_slot_count 同口径。"""
    cap = gs.deploy_cap
    if cap.source == 'observation' and cap.value is not None:
        return True
    level = gs.level
    return level.source == 'observation' and level.value is not None


def _check_deploy_full_violation(
    gs: GameState,
    action: CwActionMoveUnitParam,
) -> str | None:
    """校验「上阵已满时把备战席角色拖到场上空格」的放不进去拖动(游戏只允许和场上
    角色对调),违例时返回违例说明,否则 None;上限或上阵人数没读到观察值时不判,
    留给运行那一步。"""
    if action.src_domain != 'bench' \
            or action.dst_domain not in ('front', 'back'):
        return None
    if gs.deployed.value is None or not _cap_read_of(gs):
        return None
    used = team_size_used_of(gs)
    cap = max_units_of(gs)
    if used < cap:
        return None
    if _unit_name_at(gs, action.dst_domain, int(action.dst_slot)) is not None:
        return None
    row_cn = {'front': '前台', 'back': '后台'}
    return (f'上阵已满({used}/{cap})：备战席{action.src_slot}格拖到'
            f'{row_cn[action.dst_domain]}{action.dst_slot}格空位放不进去；'
            '要换人拖到场上角色身上对调；确认是读数错了可传 force=True')


def _reject_caller_fixable(ctx: SrContext, action: CwActionMoveUnitParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;参照物没就绪时不报,留给 run。"""
    for domain in (action.src_domain, action.dst_domain):
        if domain not in ('front', 'back', 'bench'):
            raise ValueError(
                f'CwActionMoveUnitParam domain={domain!r} 非法(front/back/bench)')
    from sr_od.application.currency_war.obs.cw_back_layout import _layout_prefixes
    prefixes: dict[str, str] = {'bench': '备战栏', 'front': '前排'}
    back_slot_count: int | None = None
    if 'back' in (action.src_domain, action.dst_domain):
        back_slot_count = action.back_slot_count
        if back_slot_count is None:
            gs = game_state_from_ctx(ctx)
            back_slot_count = observed_back_slot_count(gs) if gs is not None else None
            if back_slot_count is None:
                return
        else:
            back_slot_count = slot_int(back_slot_count, 'back_slot_count')
        if back_slot_count not in _layout_prefixes():
            raise ValueError(
                f'CwActionMoveUnitParam back_slot_count={back_slot_count} '
                f'域外(6-9,布局档键域)')
        prefixes['back'] = _layout_prefixes()[back_slot_count]
    for domain, slot in ((action.src_domain, slot_int(action.src_slot, 'src_slot')),
                         (action.dst_domain, slot_int(action.dst_slot, 'dst_slot'))):
        pts = row_area_centers(ctx, prefixes[domain])
        if pts and not 1 <= slot <= len(pts):
            suffix = f';back_slot_count={back_slot_count}' if domain == 'back' else ''
            raise ValueError(
                f'CwActionMoveUnitParam {domain} slot={slot} 越界(1-{len(pts)}{suffix})')
    gs = game_state_from_ctx(ctx)
    if not action.force and gs is not None:
        # 两道闸门管的是参数合法性,不是许可(许可归策略侧);越限拖动要显式传 force=True。
        for violation in (_check_position_violation(gs, action),
                          _check_deploy_full_violation(gs, action)):
            if violation is not None:
                raise ValueError(f'CwActionMoveUnitParam {violation}')
    force_unknown = bool(getattr(action, 'force_unknown', False))
    for domain, slot in ((action.src_domain, int(action.src_slot)),
                         (action.dst_domain, int(action.dst_slot))):
        reject_unknown_slot(gs, domain, slot, force=force_unknown)


class CwActionMoveUnitOp(CwOperation):
    """拖动一个角色:把前排、后排或备战栏一个槽里的角色拖到另一个槽(目标槽空着就是放过去,
    目标槽有角色就是两人对调)。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:拖拽已发出,仍在
    备战画面,位置变化由下一帧读屏确认。
    等待:拖后等 2 秒(羁绊徽章动画);``env`` 不传(两参构造)。

    画面上有弹窗或浮层挡着时不要调:挡着时点击拖拽被吞掉,本 op 不拦、照样回执成功;先处置弹窗、读一次屏再调。

    :param param: ``CwActionMoveUnitParam``,可传字典
        ``{'src_domain': 'bench', 'src_slot': 1, 'dst_domain': 'front', 'dst_slot': 2}``;
        ``src_domain`` / ``dst_domain`` = 'front'(前排)/ 'back'(后排)/ 'bench'(备战栏);
        ``src_slot`` / ``dst_slot`` = 该域的物理槽位,前排 1 到 4、后排 1 到后排格数、备战栏
        1 到 9,越界时报错、零拖拽。``back_slot_count``(可省)= 后排格数 6 到 9,起点或终点在
        后排时才用,不传时取对局状态里后排格数的读数,没有读数时带原因失败。``force``
        (可省,缺省 False):两道构造期校验都要它放行——①角色有只能站前排或只能站后排的
        站位限制,拖到另一排时报错、零拖拽;②对局状态里上阵人数已达上限时,把备战席的角色
        拖到场上空着的格子,游戏放不进去,构造 op 就报错、零拖拽(上限或上阵人数没有观察
        读数时不拦,留给运行那一步);上阵没满、或终点本来就有角色(对调)不受影响。
        要强行跨排拖动、或确认「已满」是对局状态读数错了(画面上其实没满),传 True。
        ``expect``(可省)= 提案时源槽的角色名,bot 路径的
        过期提案防线(直接调用不用传);``reason`` 只进记录。起点或终点是未知格(对局状态里
        ``kind='unknown'``,或 ``unit`` 的 ``char_id`` 是空字符串;从场上拖到场上、终点是未知格
        的也算)时,构造 op 就被拒绝,报错里写着「是未知格」;换一个格子,或等下一帧认出来再调。
        自己看过画面、确定这一格是什么的,参数里带 ``force_unknown=True`` 就照常执行、照常记账;
        卖出收入这类要知道角色是谁才记得上的账不记,以之后一次读屏为准,哪几笔没记写在运行结果
        的状态文案里。
    :param env: 备战域执行环境(代码内组装传入;直接调用时不传)。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionMoveUnitParam,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionMoveUnitOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='move_unit', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """统一拖动:源点位 → 目标点位机械拖拽。三域一律 1 基物理槽位,索引 ``pts[slot - 1]``:
        bench = 备战栏序(1-9)/ front = 前排序(1-4)/ back = 布局档序(1-N,扩格 7-9 按档位表解析)。
        参数不合法在构造 op 时拒绝;画面档缺 area(点表为空)时,取点函数 ``domain_slot_point``
        在节点里抛「越界」的 AssertionError,零拖拽。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionMoveUnitParam = self.param
        back_needed = 'back' in (action.src_domain, action.dst_domain)
        back_slot_count = action.back_slot_count
        if back_needed and back_slot_count is None:
            # back_slot_count 没传:取对局状态观察值;没有观察值 = 对局状态没就绪,带原因失败零拖拽
            back_slot_count = observed_back_slot_count(gs)
            if back_slot_count is None:
                return self.round_fail_back_layout_unready('CwActionMoveUnitParam')

        src = domain_slot_point(self.ctx, action.src_domain, int(action.src_slot),
                                back_slot_count, 'CwActionMoveUnitParam')
        dst = domain_slot_point(self.ctx, action.dst_domain, int(action.dst_slot),
                                back_slot_count, 'CwActionMoveUnitParam')
        if cw_sim_ports.mechanical_io_allowed():
            # 实机机械段(失焦守卫 + 统一拖拽原语,中心拖;hold 缺省 = 框架缺省的防惯性等待)。
            drag_char_guarded(self, self.ctx, src, dst)
            # 等羁绊徽章动画(固定 2s 等待,非判效)
            time.sleep(2.0)
        else:
            # sim:机械拖拽静默跳过,自上报照走(两执行面同源)
            pass
        # —— 自上报(机械发出后;槽位反查记账,op 零感知)——
        outcome = report_action_move_unit_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        detail = (f'拖动{action.src_domain}{action.src_slot}'
                  f'->{action.dst_domain}{action.dst_slot} ✓'
                  '(发出即记账,落地归观察对账)')
        if not outcome.applied:
            # 记账拒单如实进 round detail(拖拽确实已发生,机械成功语义不变);不分支重试、不读屏验证
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落)'
        detail = forced_unknown_status(action, detail, outcome.reason)
        log.info(f'[cw][move] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
