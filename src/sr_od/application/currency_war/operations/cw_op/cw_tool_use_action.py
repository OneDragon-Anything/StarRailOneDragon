"""工具消耗动作 op:坐标参数化机械动作,一个 op 类覆盖工具原子七类(注册表七行同指本 op)。
拖拽起点 = 参数 tool_cx/tool_cy;目标 = equip 模式 tgt_cx/tgt_cy 显式坐标,或 char 模式
槽位参数 + back_slot_count 静态解析。机械执行后 op 内直调自己的上报函数(七工具参数共用
机械半,按 param 类型一行解析);记账 = 坐标反查,字段写在 kernel/cw_action_report/tool_use。
非终结。"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.controller.drag_timing import DragTiming
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.tool_use import (
    report_action_furnace_use_param,
    report_action_lucky_token_use_param,
    report_action_perfect_projector_use_param,
    report_action_precision_wrench_use_param,
    report_action_privilege_card_use_param,
    report_action_staff_projector_use_param,
    report_action_wrench_use_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
    observed_back_slot_count,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import (
    EQUIP_TGT_LEFT_COLUMN_X_MAX,
    CwActionFurnaceUseParam,
    CwActionLuckyTokenUseParam,
    CwActionPerfectProjectorUseParam,
    CwActionPrecisionWrenchUseParam,
    CwActionPrivilegeCardUseParam,
    CwActionStaffProjectorUseParam,
    CwActionWrenchUseParam,
    CwToolUseAction,
)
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
    PREP_DRAG_SETTLE_WAIT_S,
    TOOL_DRAG_MOVE_DURATION_S,
    TOOL_DRAG_POST_WAIT_S,
    TOOL_DRAG_PRESS_WAIT_S,
    row_drag_points,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.prep_actions import PrepExecEnv


def _reject_caller_fixable(ctx: SrContext, action: CwToolUseAction) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;参照物没就绪时不报,留给 run。"""
    from sr_od.application.currency_war.obs.cw_back_layout import (
        _layout_prefixes,
    )
    dual_mode = isinstance(action, (CwActionFurnaceUseParam,
                                    CwActionPrivilegeCardUseParam))
    if dual_mode:
        if action.target_kind not in ('equip', 'char'):
            raise ValueError(
                f'{type(action).__name__} target_kind='
                f'{action.target_kind!r} 非法(equip/char)')
    is_equip = dual_mode and action.target_kind == 'equip'
    if is_equip:
        if action.tgt_cx == 0 or action.tgt_cy == 0:
            raise ValueError(
                f'{type(action).__name__} equip 分支缺目标件坐标'
                '(tgt_cx/tgt_cy=0 为未传哨兵,1080p 真实坐标恒非零)')
        if (action.tgt_cx, action.tgt_cy) == \
                (action.tool_cx, action.tool_cy):
            raise ValueError(
                f'{type(action).__name__} 源与目标同格'
                '((tool_cx,tool_cy)==(tgt_cx,tgt_cy),同格自拖非法)')
        if cw_sim_ports.mechanical_io_allowed() and \
                action.tgt_cx < EQUIP_TGT_LEFT_COLUMN_X_MAX:
            raise ValueError(
                f'{type(action).__name__} equip 落点 tgt_cx='
                f'{action.tgt_cx} 在装备栏左列(x<'
                f'{EQUIP_TGT_LEFT_COLUMN_X_MAX}):机器拖拽放到左列格会被游戏'
                '认成同一行右列的装备(原因在查),暂时拒绝;改传同行右列槽'
                '(格心 x≈1843)坐标当落点,或把左列那件当拖拽源')
        return
    if action.row not in ('front', 'back'):
        raise ValueError(
            f'{type(action).__name__} row={action.row!r} '
            '非法(front/back)')
    back_slot_count = action.back_slot_count
    if action.row == 'back':
        if back_slot_count is None:
            gs = game_state_from_ctx(ctx)
            back_slot_count = observed_back_slot_count(gs) if gs is not None else None
            if back_slot_count is None:
                return
        else:
            back_slot_count = slot_int(back_slot_count, 'back_slot_count')
        if back_slot_count not in _layout_prefixes():
            raise ValueError(
                f'{type(action).__name__} back_slot_count='
                f'{back_slot_count} 域外(6-9,布局档键域)')
    prefix = ('前排' if action.row == 'front'
              else _layout_prefixes()[back_slot_count])
    pts = row_drag_points(ctx, prefix)
    slot = slot_int(action.slot, 'slot')
    if pts and not 1 <= slot <= len(pts):
        raise ValueError(
            f'{type(action).__name__} slot={slot} '
            f'越界(1-{len(pts)};row={action.row} '
            f'back_slot_count={back_slot_count})')
    reject_unknown_slot(game_state_from_ctx(ctx), action.row, slot,
                        force=bool(getattr(action, 'force_unknown', False)))


class CwActionToolUseOp(CwOperation):
    """用一件工具:把装备栏里的工具拖到一件装备或一个角色身上,工具生效一次。
    起点:货币战争-备战画面(调用前先调 analyze_screen 认出本画面);终点:拖拽已发出,仍在
    备战画面,效果由下一帧读屏确认。
    副作用:多数工具用掉一件(精密拆装扳手不消耗);各工具的效果见参数段。
    等待:拖前 0.5 秒,拖后 1.5 秒;``env`` 不传(两参构造)。

    画面上有弹窗或浮层挡着时不要调:挡着时点击拖拽被吞掉,本 op 不拦、照样回执成功;先处置弹窗、读一次屏再调。

    :param param: 七个工具参数类之一,传字典时必须带 ``__type__`` 写明是哪个工具(七类的必填
        字段只有两种组合,光看字段分不出工具):
        - ``CwActionFurnaceUseParam``(冶金炉):``target_kind='equip'`` 拖到一件装备上,把它
          变成同类随机的一件;``target_kind='char'`` 拖到角色上,卸下它的全部装备并把每件变异。
        - ``CwActionPrivilegeCardUseParam``(特权赋予卡):``target_kind='equip'`` 拖到一件装备
          上,把它变成对应的特权装备;``target_kind='char'`` 现不支持。
        - ``CwActionWrenchUseParam``(拆装扳手):拖到角色上,卸下它的全部装备,工具少一件。
        - ``CwActionPrecisionWrenchUseParam``(精密拆装扳手):同拆装扳手,工具不减少。
        - ``CwActionStaffProjectorUseParam``(员工投影仪):拖到角色上,在备战席生成该角色的
          1 星复制(只对 3 费及以下的角色生效)。
        - ``CwActionPerfectProjectorUseParam``(完美投影仪):同员工投影仪,没有费用限制。
        - ``CwActionLuckyTokenUseParam``(好运令牌):拖到角色上,获得它的一件推荐进阶装备;
          对局状态里暂不记这笔效果。
        坐标字段:``tool_cx`` / ``tool_cy`` = 工具在装备栏里的格子中心(1080p 画面坐标),取自
        最近一次读屏回执里装备栏清单(``owned_equips`` 元素的 cx/cy),读完立刻用;拖到装备上
        时另带目标装备的格子中心 ``tgt_cx`` / ``tgt_cy``;拖到角色上时带 ``row``('front' /
        'back')与 ``slot``(排内物理槽位,前排 1 到 4,后排 1 到后排格数),后排另可带
        ``back_slot_count``(6 到 9;不传时取对局状态里后排格数的读数,没有读数时带原因
        失败)。``item_name`` / ``char_name``(可省)只进日志。
        拖到装备上的落点禁入装备栏左列(slot 10..15,x 小于 1800):游戏里拖到哪一格都行,
        是机器拖拽放到左列格会被游戏认成同一行右列的装备(原因在查),查清以前构造 op 即拒;
        左列件要参与合成/工具时把它当拖拽源,落点改传同行右列槽(格心 x≈1843)坐标。
        拖一次装备栏会重排,旧坐标随之失效:连用多件时每用一件前重新读屏取新坐标。
        拖到角色上时,目标格是未知格(对局状态里 ``unit`` 的 ``char_id`` 是空字符串)的话,
        构造 op 就被拒绝,报错里写着「是未知格」;换一个格子,或等下一帧认出来再调。自己看过
        画面、确定这一格是什么的,参数里带 ``force_unknown=True`` 就照常执行、照常记账;卖出
        收入这类要知道角色是谁才记得上的账不记(投影仪的复制角色算不出,整笔不记),以之后
        一次读屏为准,哪几笔没记写在运行结果的状态文案里。
        ``run_operation`` 传字典示例(冶金炉拖到装备)::

            args={"param": {"__type__": "CwActionFurnaceUseParam",
                            "target_kind": "equip", "tool_cx": 1660, "tool_cy": 120,
                            "tgt_cx": 1843, "tgt_cy": 247, "item_name": "量产型装甲"}}
    :param env: 备战域执行环境(代码内组装传入;直接调用时不传)。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    #: 工具词表类 → 注册名,只作 round detail 日志前缀,不参与定位。
    _TOOL_NAME_BY_CLASS: ClassVar[dict[type, str]] = {
        CwActionFurnaceUseParam: '冶金炉',
        CwActionPrivilegeCardUseParam: '特权赋予卡',
        CwActionWrenchUseParam: '拆装扳手',
        CwActionPrecisionWrenchUseParam: '精密拆装扳手',
        CwActionStaffProjectorUseParam: '员工投影仪',
        CwActionPerfectProjectorUseParam: '完美投影仪',
        CwActionLuckyTokenUseParam: '好运令牌',
    }

    #: 工具词表类 → 对应的上报函数,按 param 类型直调,不做分支分派。
    _REPORT_BY_CLASS: ClassVar[dict[type, Callable]] = {
        CwActionFurnaceUseParam: report_action_furnace_use_param,
        CwActionPrivilegeCardUseParam: report_action_privilege_card_use_param,
        CwActionWrenchUseParam: report_action_wrench_use_param,
        CwActionPrecisionWrenchUseParam: report_action_precision_wrench_use_param,
        CwActionStaffProjectorUseParam: report_action_staff_projector_use_param,
        CwActionPerfectProjectorUseParam: report_action_perfect_projector_use_param,
        CwActionLuckyTokenUseParam: report_action_lucky_token_use_param,
    }

    def __init__(self, ctx: SrContext, param: CwToolUseAction,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionToolUseOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    @operation_node(name='tool_use', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """工具消耗单步:拖点解析(含点表为空的哨兵) → 机械段(mouse_move 防吞点击 → 拖前等待 → 单次拖拽 → 拖后等待)
        → park_cursor → 自上报(记账侧坐标反查,反查不到 = 拒单进 round detail)。
        机械执行零判效:发出即记账,拖后零读屏;拖拽静默不生效由下一入口观察对账暴露。
        [索引定义] 拖拽坐标 = tool_cx/tool_cy(参数显式传入,owned 工具条目格心 1080p)→ 目标 =
        equip 模式 tgt 显式坐标 / char 模式 screen_info 建档派生拖点(slot = 排内画面物理槽位 1 基)。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwToolUseAction = self.param
        tool_name = self._TOOL_NAME_BY_CLASS[type(action)]
        from sr_od.application.currency_war.obs.cw_back_layout import (
            _layout_prefixes,
        )
        dual_mode = isinstance(action, (CwActionFurnaceUseParam,
                                        CwActionPrivilegeCardUseParam))
        is_equip = dual_mode and action.target_kind == 'equip'
        if is_equip:
            end = Point(int(action.tgt_cx), int(action.tgt_cy))
            tgt_desc = f'equip({action.tgt_cx},{action.tgt_cy})'
        else:
            # 没传格数时取对局状态里的观察值;没有观察值 = 对局状态没就绪,带原因失败,零拖拽。
            back_slot_count = action.back_slot_count
            if action.row == 'back' and back_slot_count is None:
                back_slot_count = observed_back_slot_count(gs)
                if back_slot_count is None:
                    return self.round_fail_back_layout_unready(
                        type(action).__name__)
            prefix = ('前排' if action.row == 'front'
                      else _layout_prefixes()[back_slot_count])
            pts = row_drag_points(self.ctx, prefix)
            if not pts:
                raise AssertionError(
                    f'画面档缺 area:{prefix}-*({SCREEN_NAME}),零拖拽')
            end = pts[action.slot - 1]
            tgt_desc = f'{action.row}-{action.slot}'
        start = Point(int(action.tool_cx), int(action.tool_cy))
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(start)   # 防吞点击(截图前移光标)
            time.sleep(PREP_DRAG_SETTLE_WAIT_S)   # 拖前固定等待(非判效)
            # 传 timing 是为了按下后先停 0.5 秒再移(不传时按下即移);松开前的定住
            # 用框架常量,与其它拖拽同一份防惯性等待。
            self.ctx.controller.drag_to(
                start=start, end=end,
                timing=DragTiming(press_wait=TOOL_DRAG_PRESS_WAIT_S,
                                  move_duration=TOOL_DRAG_MOVE_DURATION_S,
                                  release_wait=PcControllerBase.SLEEP_BEFORE_DRAG_END))
            time.sleep(TOOL_DRAG_POST_WAIT_S)   # MCP drag 异步落地(memory mcp-click-async-sleep-rule)
        else:
            # sim:机械拖拽静默跳过(显式坐标不被机械消费),自上报照走(占位坐标反查记账)。
            pass
        self.park_cursor(after_wait=0.1)
        # —— 自上报(机械发出后;记账侧坐标反查,op 零感知)——
        outcome = self._REPORT_BY_CLASS[type(action)](
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        # 名称唯一机械面消费 = 日志(语义参数;记账面零消费)。
        names = '/'.join(n for n in (getattr(action, 'item_name', ''),
                                     getattr(action, 'char_name', '')) if n)
        detail = f'{tool_name}' + (f'({names})' if names else '') + \
            f' → {tgt_desc} 拖曳已发(发出即记账,落地归观察对账)'
        if not outcome.applied:
            # 记账拒单如实进 round detail;机械成功语义不变(拖拽确实已发生),
            # 不分支重试、不读屏验证;处置提示告诉 agent 重新读屏,禁补拖。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落;重新读屏后再动作)'
        detail = forced_unknown_status(action, detail, outcome.reason)
        log.info(f'[cw][tool] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
