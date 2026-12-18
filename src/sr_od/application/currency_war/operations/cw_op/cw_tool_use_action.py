"""工具消耗动作 op:槽位参数化机械动作,一个 op 类覆盖工具原子七类(注册表七行同指本 op)。
拖拽起点 = 源槽位号 src_slot(对局状态逐格读数 ``owned_equip_cells`` 那一格的名义格心);目标 =
equip 模式装备栏槽位号 slot(拖拽终点 = 同一读数的名义格心),或 char 模式槽位参数 +
back_slot_count 静态解析。机械执行后 op 内直调自己的上报函数(七工具参数共用机械半,按
param 类型一行解析);记账 = 源与目标按槽位号取格,字段写在 kernel/cw_action_report/tool_use。
日志里的名字 op 从对局状态自读(参数面无名字字段),与记账同源。非终结。"""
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
    equip_cells_observed,
    game_state_from_ctx,
    observed_back_slot_count,
    owned_equip_cell_at,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_vocab import (
    EQUIP_BAR_SLOT_MAX,
    EQUIP_TGT_LEFT_COLUMN_SLOT_MIN,
    EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX,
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
    EQUIP_READING_UNREADY_FAIL,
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
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;参照物没就绪时不报,留给 run。
    判序(与记账侧同构,源键 = 七类通用主键先于目标键):参数面(源 → 目标)→
    读数面(源格 → 目标格)。"""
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
    live = cw_sim_ports.mechanical_io_allowed()
    src_slot = slot_int(action.src_slot, 'src_slot')
    if src_slot < 1 or (live and src_slot > EQUIP_BAR_SLOT_MAX):
        raise ValueError(
            f'{type(action).__name__} src_slot={src_slot} '
            f'越界(1-{EQUIP_BAR_SLOT_MAX};装备栏 1 基槽位号,取最近一次'
            '读屏回执 owned_equips 里这件工具元素的 slot)')
    is_equip = dual_mode and action.target_kind == 'equip'
    if is_equip:
        if action.slot == 0:
            raise ValueError(
                f'{type(action).__name__} equip 分支缺目标槽位 slot'
                '(装备栏 1 基槽位号 1..15,取最近一次读屏回执 owned_equips '
                '里那件装备元素的 slot)')
        slot = slot_int(action.slot, 'slot')
        if slot < 1 or (live and slot > EQUIP_BAR_SLOT_MAX):
            raise ValueError(
                f'{type(action).__name__} slot={slot} '
                f'越界(1-{EQUIP_BAR_SLOT_MAX};装备栏 1 基槽位号)')
        if action.row:
            raise ValueError(
                f'{type(action).__name__} equip 分支不收 row({action.row!r})'
                '(角色目标才用 row 加 slot,检查 target_kind 传对了没有)')
        # 左列、材料带:落点守卫只在实机判(模拟局占位槽位号没有几何意义)。
        if live and slot >= EQUIP_TGT_LEFT_COLUMN_SLOT_MIN:
            raise ValueError(
                f'{type(action).__name__} equip 落点 slot={slot} '
                f'在装备栏左列({EQUIP_TGT_LEFT_COLUMN_SLOT_MIN}-'
                f'{EQUIP_BAR_SLOT_MAX}):机器拖拽放到左列格会被游戏认成'
                '同一行右列的装备(原因在查),查清以前拒绝,左列的装备暂时'
                '不能用工具;左列件可以当拖拽源')
        if live and slot <= EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX:
            raise ValueError(
                f'{type(action).__name__} equip 落点 slot={slot} '
                f'在顶部材料带(1-{EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX}):'
                '那一行放的是消耗品,不是工具的装备目标;拖过去游戏怎么处理'
                '还没有实机样本,查清以前拒绝')
    else:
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
    gs = game_state_from_ctx(ctx)
    if gs is None:
        return
    if not equip_cells_observed(gs):
        return   # 读数没就绪不判,留给 run
    src_cell = owned_equip_cell_at(gs, src_slot)
    if src_cell is None:
        raise ValueError(
            f'{type(action).__name__} 对局状态里源那一格是空格'
            f'(装备栏读数里没有第 {src_slot} 格);换最近一次读屏里 '
            'owned_equips 有元素的槽位号')
    force = bool(getattr(action, 'force_unknown', False))
    reject_unknown_slot(gs, 'equip', src_slot, force=force)
    if is_equip:
        slot = int(action.slot)
        cell = owned_equip_cell_at(gs, slot)
        if cell is None:
            raise ValueError(
                f'{type(action).__name__} 对局状态里目标那一格是空格'
                f'(装备栏读数里没有第 {slot} 格);换最近一次读屏里 '
                'owned_equips 有元素的槽位号')
        reject_unknown_slot(gs, 'equip', slot, force=force)
        # 同格判只在实机(模拟局占位槽位号没有几何意义)。
        if live and src_slot == slot:
            raise ValueError(
                f'{type(action).__name__} 源与目标同格'
                f'(src_slot={src_slot},同格自拖非法)')
        return
    reject_unknown_slot(gs, action.row, int(action.slot), force=force)


class CwActionToolUseOp(CwOperation):
    """用一件工具:把装备栏里的一件工具拖到一件装备或一个角色身上,工具生效一次。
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
        源:``src_slot`` = 工具在装备栏里的 1 基槽位号,取自最近一次读屏回执里装备栏清单
        (``owned_equips`` 里这件工具那个元素的 ``slot``),原样传、不换算;工具和装备在同一张
        装备栏,同一个坐标系。
        目标是装备(冶金炉、特权赋予卡,``target_kind='equip'``):带 ``slot`` = 那件装备在装备栏里的
        1 基槽位号,取自同一份读屏里那件装备元素的 ``slot``,原样传、不换算;不带 ``row``。
        槽位号怎么数:1 到 3 是顶部材料带、从右往左;4 到 9 是右列、从上到下;10 到 15 是左列、从上到下。
        目标是角色(其余五件不用带 ``target_kind``;冶金炉带 ``target_kind='char'``):带 ``row``('front' /
        'back')与 ``slot``(排内物理槽位,前排 1 到 4,后排 1 到后排格数),后排另可带
        ``back_slot_count``(6 到 9;不传时取对局状态里后排格数的读数,没有读数时带原因失败)。
        本 op 不收名字参数,日志和记账里的名字都从对局状态里取。
        下面这些情况构造 op 时就拒绝、不拖拽(agent 经 MCP 看到的状态以「执行异常: 」开头),照原因改参数再调:
        - ``src_slot`` 不是整数,或不在 1 到 15;
        - 目标是装备而 ``slot`` 没传、不是整数,或不在 1 到 15;
        - 目标是装备而 ``slot`` 在 10 到 15(装备栏左列):机器拖拽放到左列格会被游戏认成同一行右列的
          装备(原因在查),查清以前拒绝,左列的装备暂时不能用工具(左列的工具可以当拖拽源);
        - 目标是装备而 ``slot`` 在 1 到 3(顶部材料带):那一行放的是消耗品,不是工具的装备目标;拖过去
          游戏怎么处理还没有实机样本,查清以前拒绝;
        - 目标是装备而 ``row`` 不是空:角色目标才用 ``row`` 加 ``slot``,检查 ``target_kind`` 传对了没有;
        - 源或目标是装备栏而对局状态里那一格是空格:换最近一次读屏里 ``owned_equips`` 有元素的槽位号;
        - 源和目标是同一格;
        - ``target_kind`` 不在 equip / char,``row`` 不在 front / back,后排格数或排内槽位越界。
        左列、材料带、同格这三条只在实机判(模拟局不拖拽,不判)。
        对局状态里还没有装备栏读数(没读屏,或装备模板没加载)时不在构造时报:运行时带原因失败、不拖拽。
        装备栏每拖一次会重排、槽位号跟着变:连用多件时每用一件前重新读屏,按新读数取源和目标的槽位号。
        源格或目标格是未知格(有东西但认不出:装备栏读数里那格的 ``name`` 是 ``unknown``,上阵那格的
        ``unit`` 是空的)时,构造 op 就被拒绝,报错里写着「是未知格」;换一个格子,或等下一帧认出来再调。
        自己看过画面、确定这一格是什么的,参数里带 ``force_unknown=True`` 就照常执行;源格是未知格、
        或目标是装备的未知格时,这一整笔不记账(以下一次读屏为准),运行结果的状态文案以
        「强制执行(目标是未知格);」开头,并写明没记的账。
        运行结果:拖拽发出后以成功返回,状态文案形如
        ``拆装扳手(拆装扳手) → front-2(罗刹) 拖曳已发(发出即记账,落地归观察对账)``,
        括号里是源那件的名字和目标的名字,认不出写 ``unknown``。
        记账取不到要的东西时(读数旧了)拖拽照发、这一笔不记账,状态文案后面接
        「;记账拒单:<拒单码>(拖拽已发生,账未落;重新读屏后再动作)」:不要补拖,重新读屏按实际状态
        决定下一步。拒单码:``tool_src_slot_unresolved`` 源槽位那格不在读数里;``tool_not_in_inventory``
        源那件已经不在库存名单里;``tool_target_slot_unresolved`` 目标那格不在读数里,或那件已经不在
        库存名单里;``tool_target_unit_missing`` 目标那一位没有角色;``target_unknown:<域><格号>``
        源格或目标格认不出而没带强制参数。
        ``run_operation`` 传字典示例(冶金炉拖到一件装备上)::

            args={"param": {"__type__": "CwActionFurnaceUseParam",
                            "target_kind": "equip", "src_slot": 4, "slot": 7}}

        拆装扳手拖到前排第 2 个角色上::

            args={"param": {"__type__": "CwActionWrenchUseParam",
                            "src_slot": 4, "row": "front", "slot": 2}}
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
        """工具消耗单步:拖点解析(源与目标格子读数没就绪带原因失败) → 机械段(mouse_move 防吞点击 → 拖前等待 → 单次拖拽 → 拖后等待)
        → park_cursor → 自上报(记账侧源与目标按槽位号取格,解析不到 = 拒单进 round detail)。
        机械执行零判效:发出即记账,拖后零读屏;拖拽静默不生效由下一入口观察对账暴露。
        [索引定义] 拖拽起点 = src_slot(装备栏 1 基槽位号 1..15,对局状态逐格读数那一格的名义格心)→ 目标 =
        equip 模式同一读数的名义格心(slot 同坐标系)/ char 模式
        screen_info 建档派生拖点(slot = 排内画面物理槽位 1 基)。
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
        # 源 = 对局状态逐格读数的名义格心;读数没就绪带原因失败,不拖拽(七类通用)。
        if not equip_cells_observed(gs):
            return self.round_fail(EQUIP_READING_UNREADY_FAIL, wait=0)
        src_cell = owned_equip_cell_at(gs, action.src_slot)
        if src_cell is None:
            return self.round_fail(
                f'装备栏读数里没有第 {action.src_slot} 格(读数旧了);'
                '先调一次 analyze_screen 再动作', wait=0)
        start = Point(int(src_cell.get('cx') or 0), int(src_cell.get('cy') or 0))
        equip_cell: dict | None = None
        if is_equip:
            equip_cell = owned_equip_cell_at(gs, action.slot)
            if equip_cell is None:
                return self.round_fail(
                    f'装备栏读数里没有第 {action.slot} 格(读数旧了);'
                    '先调一次 analyze_screen 再动作', wait=0)
            end = Point(int(equip_cell.get('cx') or 0),
                        int(equip_cell.get('cy') or 0))
            tgt_desc = (f'装备栏第{action.slot}格'
                        f'({equip_cell.get("name") or "unknown"})')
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
            # 日志目标名 = 上阵视图那一排那一位的 char_id(空串 = 未知格写 unknown;视图没读到写 ?)。
            view = gs.deployed.value
            sub = ((view.front_slots if action.row == 'front'
                    else view.back_slots) or []) if view is not None else []
            char_id = str(sub[action.slot - 1].char_id or '') \
                if 1 <= action.slot <= len(sub) and sub[action.slot - 1] else None
            tgt_desc = f'{action.row}-{action.slot}' \
                + (f'({char_id or "unknown"})' if char_id is not None else '(?)')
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
            # sim:机械拖拽静默跳过(显式坐标不被机械消费),自上报照走(占位槽位号取格记账)。
            pass
        self.park_cursor(after_wait=0.1)
        # —— 自上报(机械发出后;记账侧源与目标按槽位号取格,op 零感知)——
        outcome = self._REPORT_BY_CLASS[type(action)](
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        # 日志名字从对局状态自读(与记账同源;参数面无名字字段):认不出写 unknown。
        src_name = str(src_cell.get('name') or 'unknown')
        detail = f'{tool_name}({src_name}) → {tgt_desc} ' \
                 '拖曳已发(发出即记账,落地归观察对账)'
        if not outcome.applied:
            # 记账拒单如实进 round detail;机械成功语义不变(拖拽确实已发生),
            # 不分支重试、不读屏验证;处置提示告诉 agent 重新读屏,禁补拖。
            detail += f'；记账拒单:{outcome.reason}(拖拽已发生,账未落;重新读屏后再动作)'
        detail = forced_unknown_status(action, detail, outcome.reason)
        log.info(f'[cw][tool] {detail}')
        note_receipt(self, action, detail=detail, screen=SCREEN_NAME)
        return self.round_success(detail)
