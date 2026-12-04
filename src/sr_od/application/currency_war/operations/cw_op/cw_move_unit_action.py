"""统一拖动动作 op(CwActionMoveUnitOp)——部署统一批(用户指令
2026-10-30「统一拖动角色 Op」):全域移动四元组载荷,机械拖拽源点位 →
目标点位。坐标参数面迁移形态:机械半自持(op 内静态解析点位表,零
executor 点表;对局状态只读两处——没传后排格数时取它的观察值、站位闸门),拖点 = row_area_centers 裸中心(角色拖动族权威
派生式,拖点权威分域申报见 prep_actions.row_area_centers docstring)。
非终结。

机械执行零判效:拖后不做像素验证,落地事实归观察侧 reconcile 对账;
拖拽静默不生效属执行环境噪声,由下一入口 heavy 实读对账暴露,重试 =
决策循环按新观察自然重派。换位交互提示(单局实机样本申报):占槽换位
存在「前排未生效/后排成功」的不一致样本(未钉结论)——本 op 不判断
占位、不拒、禁静默换槽(拖拽语义 = 游戏规则),失败治理归计划执行期
拖动与重观察交替 + 级联卡死出口 + 决策循环重派,零动作层补丁。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_chars import get_char
from sr_od.application.currency_war.kernel.cw_action_report.move_unit import (
    report_action_move_unit_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_from_ctx,
    observed_back_slot_count,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import CwActionMoveUnitParam
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.prep_actions import (
    drag_char_guarded,
    row_area_centers,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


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
        ch = get_char(char_id)
        if ch is None or ch.position not in ('front', 'back'):
            continue
        if ch.position != target_domain:
            return (
                f'站位不匹配：{char_id}只能站{row_cn[ch.position]}，'
                f'不能部署到{row_cn[target_domain]}（如需强制部署请传 force=True）'
            )
    return None


class CwActionMoveUnitOp(CwOperation):
    """统一拖动(front/back/bench 任意源 → 任意目标)。非终结。
    起点:货币战争-备战画面(动作执行时);终点:拖动一个角色到目标位;动作已发出并上报逻辑态,停留原画面(判效归下一帧观察)。

    参数面(词表 CwActionMoveUnitParam 为单一源):四元组载荷
    (src_domain/src_slot/dst_domain/dst_slot,三域一律 1 基画面物理
    槽号:front 1-4 / back 1-N / bench 1-9)+ back_slot_count(后排槽位
    画面物理总数 6-9,src/dst 域均非 back 时忽略,可省——不传时动作 op 取对局
    状态里后排格数的观察值,没有观察值带原因失败)+ reason/expect(归因记录与代际
    防线,词表 docstring 申报)+ force(是否允许强制部署,默认 False:按
    当前对局状态反查角色前后台站位限制,将仅前台角色放到后台或仅后台
    角色放到前台时守卫断言 AssertionError 零拖拽——这道闸门管的是参数契约,
    要跨排拖动必须显式传 True;传 True 跳过校验强制拖拽)。记账 =
    槽位反查产物形态(记账路径总契约第三适用者,词表 docstring 申报)。

    与 DragCwChar(operations/actions 域,通用拖拽原语)坐标系一致:三域
    slot 均恒为 1 基画面物理槽位(与 extras 的 front_line/back_line/
    bench.slots 同基零换算)。

    :param param: 统一拖动动作参数(字段语义与取值时机见词表类 docstring)。
    :param env: 备战域执行环境(代码内组装传入;可省 = 缺省 None,本 op
        机械半自持后零 env 消费,形参保留 = 注册表构造签名兼容)。
    """

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionMoveUnitParam,
                 env: PrepExecEnv | None = None):
        CwOperation.__init__(self, ctx, op_name='CwActionMoveUnitOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='move_unit', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """统一拖动:源点位 → 目标点位机械拖拽。

        执行坐标边(op 自持):三域一律 1 基物理槽位,索引 ``pts[slot - 1]``——
        bench = 备战栏 area 序(1-9)/ front = 前排 area 序(1-4)/
        back = back_slot_count 布局档 area 序(1-N,扩格 7-9 槽按档位表解析)。
        静态合法域(bench 1-9 / front 1-4 / back 1-画面后排槽数;域枚举
        外)守卫断言 AssertionError 响亮暴露零拖拽(越界 fail-closed;
        零值/负下标回环 = 静默错点同防,下界显式闭合)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionMoveUnitParam = self.param
        from sr_od.application.currency_war.obs.cw_back_layout import (
            _layout_prefixes,
        )
        # —— 守卫断言(参数语义唯一所有者 = op;违法响亮暴露零拖拽,
        # 禁兜底坐标/禁零值或负下标回环静默错点)——
        back_needed = 'back' in (action.src_domain, action.dst_domain)
        back_slot_count = action.back_slot_count
        if back_needed and back_slot_count is None:
            # 没传格数:取对局状态里的观察值;没有观察值 = 对局状态没就绪,带原因
            # 失败(先读屏是调用方下一步做得到的事),零拖拽。
            back_slot_count = observed_back_slot_count(gs)
            if back_slot_count is None:
                return self.round_fail_back_layout_unready('CwActionMoveUnitParam')
        if back_needed and back_slot_count not in _layout_prefixes():
            raise AssertionError(
                f'CwActionMoveUnitParam back_slot_count='
                f'{back_slot_count} 域外(6-9,布局档键域)')

        def _pt(domain: str, slot: int):
            if domain == 'bench':
                pts = row_area_centers(self.ctx, '备战栏')
                if not 1 <= slot <= len(pts):
                    raise AssertionError(
                        f'CwActionMoveUnitParam bench slot={slot} 越界'
                        f'(1-{len(pts)})')
                return pts[slot - 1]
            if domain == 'front':
                pts = row_area_centers(self.ctx, '前排')
                if not 1 <= slot <= len(pts):
                    raise AssertionError(
                        f'CwActionMoveUnitParam front slot={slot} 越界'
                        f'(1-{len(pts)})')
                return pts[slot - 1]
            if domain == 'back':
                pts = row_area_centers(
                    self.ctx, _layout_prefixes()[back_slot_count])
                if not 1 <= slot <= len(pts):
                    raise AssertionError(
                        f'CwActionMoveUnitParam back slot={slot} 越界'
                        f'(1-{len(pts)};back_slot_count='
                        f'{back_slot_count})')
                return pts[slot - 1]
            raise AssertionError(
                f'CwActionMoveUnitParam domain={domain!r} 非法'
                '(front/back/bench)')

        src = _pt(action.src_domain, int(action.src_slot))
        dst = _pt(action.dst_domain, int(action.dst_slot))
        if not action.force:
            # 站位闸门 = 参数契约守卫:要把只能站一排的角色拖到另一排,必须显式传
            # force=True。它管的是参数合不合法,不是「该不该放这个动作过」的许可
            # 判断(许可归策略侧);bot 策略发出越限拖动 = 策略器 bug,守卫断言
            # 响亮暴露、零拖拽、不产行。
            violation = _check_position_violation(gs, action)
            if violation is not None:
                raise AssertionError(f'CwActionMoveUnitParam {violation}')
        if cw_sim_ports.mechanical_io_allowed():
            # 实机机械段(失焦守卫 + 统一拖拽原语,中心拖 + hold0)。
            drag_char_guarded(self, self.ctx, src, dst)
            # 拖动触发的羁绊徽章动画口径(用户口述「都等 2s」
            # 简单方案;固定时长等待,非判效)。
            time.sleep(2.0)
        else:
            # sim:机械拖拽静默跳过(直连旁路 port 检查,sim-design.md
            # );自上报照走(两执行面同源)。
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
            # 记账拒单如实进 round detail(直调方经 round 结果感知拒单;
            # 机械成功语义不变——拖拽确实已发生;不分支重试、不读屏验证,
            # 零判效/零重试纪律不受触及)。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落)'
        log.info(f'[cw][move] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
