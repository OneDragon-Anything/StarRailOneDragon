"""选主角光环动作 op(CwActionPickAura):点光环卡 → 拖角色进中央主角槽 → 微距拖拽点确认,然后上报、写回执。
不截图、不找钮,点击坐标全部来自画面档固定坐标;要不要点卡看对局状态里「被选中的卡位」(观察上报的 aura_selected_slot);画面由调用方在调用前认出(agent 用 analyze_screen)。
点卡之前的检查全放在点卡之前:光环名单缺席 → round_fail 带原因首轮返回,参数越界 → 构造 op 时抛 `ValueError`,两种失败点击计数恒为 0。
目标光环卡认不出:手动局构造 op 时拒绝(带 force_card_unknown=True 放行);实机里它的点击点(卡区中心)未实机验证,run 入口按「坐标未就绪」失败零点击,强制参数也不点(实机验证通过后放宽);模拟局点击段跳过,上报期最后一道守卫对所有调用方拒单,强制时 chosen_aura 写空。
交互手法:先点目标卡选中才能拖角色(读数 None 时照点;点已选中的那张会取消选中,重调一次即选中);拖角色预览卡进中央主角槽,时序按下先停再移、到点定住再松(不传 timing 时按下即移,拖拽落空);确认钮胶囊按钮静态点击免疫,用微距拖拽。
点完即写:确认点击没生效时 chosen_aura 停在没生效的新值直到重调;上报前的旧值随运行结果 data['prev'] 回传,替换确认弹窗点「取消」时由 CwScreenAuraReplaceConfirm 拿旧值回滚。
"""
from __future__ import annotations

import time

from one_dragon.base.controller.drag_timing import DragTiming
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.pick_aura import (
    AURA_SELECT_SCREEN,
    PICK_AURA_ACTOR,
    report_action_pick_aura_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    candidate_is_unknown,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import CwActionPickAuraParam
from sr_od.application.currency_war.obs.cw_aura_select_obs import (
    A_CENTER_SLOT,
    ROW_BACK,
    ROW_FRONT,
    back_slot_count,
    read_aura_centers,
    read_preview_slot_points,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_candidate,
    reject_unknown_slot,
    slot_int,
)
from sr_od.application.currency_war.prep_actions import (
    PREP_DRAG_SETTLE_WAIT_S,
    TOOL_DRAG_MOVE_DURATION_S,
    TOOL_DRAG_POST_WAIT_S,
    TOOL_DRAG_PRESS_WAIT_S,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

#: 画面档确认钮 area 名:胶囊按钮,两种形态(首次选择 / 带「放弃」钮的重选)位置不同,矩形取两者都罩得住的范围。
_CONFIRM_AREA: str = '按钮-确认'
#: 点卡后的固定等待(选中白框亮起)。
_CARD_CLICK_WAIT_S: float = 1.0
#: 确认钮微距拖拽的横移像素与耗时(胶囊按钮静态点击免疫)。
_CONFIRM_DRAG_PX: int = 4
_CONFIRM_DRAG_DURATION_S: float = 0.35
#: 点确认后的转场等待(替换确认弹窗出现 / 回备战动画)。
_CONFIRM_TRANSITION_WAIT_S: float = 3.0
_ROWS: tuple[str, ...] = (ROW_FRONT, ROW_BACK)


def _reject_caller_fixable(ctx: SrContext, action: CwActionPickAuraParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;参照物没就绪时不报,留给 run。"""
    if action.row not in _ROWS:
        raise ValueError(f'CwActionPickAuraParam row 只能是 front/back,得到 {action.row!r}')
    slot = slot_int(action.slot, 'slot')
    if slot < 1:
        raise ValueError(f'CwActionPickAuraParam slot 必须 ≥ 1,得到 {action.slot}')
    gs = game_state_from_ctx(ctx)
    opts = list(gs.aura_select_opts.value or []) if gs is not None else []
    aura_card_slot = slot_int(action.aura_card_slot, 'aura_card_slot')
    if opts and not 1 <= aura_card_slot <= len(opts):
        raise ValueError(
            f'CwActionPickAuraParam aura_card_slot={action.aura_card_slot} 越界'
            f'(光环名单 {len(opts)} 张)')
    reject_unknown_candidate(opts, '主角光环', aura_card_slot,
                             force=bool(action.force_card_unknown),
                             force_attr='force_card_unknown')
    rows = read_preview_slot_points(ctx, back_slot_count(ctx))
    if rows is None:
        return
    pts = rows[action.row]
    if slot > len(pts):
        raise ValueError(
            f'CwActionPickAuraParam {action.row} 槽 {action.slot} 越界(该排 {len(pts)} 格)')
    reject_unknown_slot(gs, action.row, slot,
                        force=bool(getattr(action, 'force_unknown', False)))


class CwActionPickAura(CwOperation):
    """选主角光环:点光环卡,把目标角色拖进中央主角槽,点确认;对局状态里记下选了哪张光环、给了谁。
    起点:货币战争-主角光环选择画面(调用方先认出);终点:确认点击已发出,画面在转场
    (回备战,或先弹替换确认弹窗——弹窗由 CwScreenAuraReplaceConfirm 处理)。
    副作用:确认后本位面的主角绑定生效,不可逆;目标角色已有光环时旧光环被替换。
    等待:需要点光环卡时点卡后 1 秒;拖角色前光标先停稳 0.5 秒、拖后 1.5 秒;点确认后等
    3 秒(转场动画)。``env`` 不传(两参构造)。

    运行结果 ``data`` = ``{'choice': [光环卡位, 排, 槽位], 'prev': 上报前的旧值}``;
    ``prev`` 里 ``chosen_aura`` 必有,``aura_slot`` 只在这次给了前排角色时才有。要拿 ``data``
    须以 ``block=True`` 调用:缺省立刻返回的运行状态里没有它。

    :param ctx: 框架上下文(MCP 反射协议字段)。
    :param param: 选哪张光环卡、给哪个角色(字段见 CwActionPickAuraParam)。光环名单缺席时
        失败并带原因(先 analyze_screen 读一次本画面再调);卡位 / 排 / 槽位越界时报错并带原因,
        零点击。目标格是未知格(对局状态里 ``unit`` 的 ``char_id`` 是空字符串)时,构造 op 就被
        拒绝,报错里写着「是未知格」;换一个格子,或等下一帧认出来再调。自己看过画面、确定这一格
        是什么的,参数里带 ``force_unknown=True`` 就照常执行、照常记账;卖出收入这类要知道角色是
        谁才记得上的账不记,以之后一次读屏为准,哪几笔没记写在运行结果的状态文案里。目标光环卡的
        名字认不出(对局状态名单里是未知)时同理用 ``force_card_unknown=True``;认不出那张卡的
        点击点未实机验证,实机里带它也以「坐标未就绪」失败、零点击(模拟局走强制,chosen_aura
        写空、光环归属照记)。"""

    #: 非终结动作(本 op 由画面 op 或 agent 直接调,不经备战决策环)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionPickAuraParam):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionPickAura',
                             need_check_game_win=False)
        self.param = param

    @operation_node(name='pick_aura', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """点卡前检查 →(需要时)点光环卡 → 拖角色进中央主角槽 → 微距拖拽点确认 → 上报 → 写回执。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionPickAuraParam = self.param
        # —— 点卡之前的检查(只依赖参数、画面档、对局状态;失败都在零点击时停下)——
        opts = list(gs.aura_select_opts.value or [])
        if not opts:
            log.error('[cw-aura] 选主角光环:光环名单缺席(还没读过主角光环选择画面,'
                      '或离屏清场已清),零点击返回失败')
            return self.round_fail(
                '光环名单没读到:先 analyze_screen 读一次主角光环选择画面再调', wait=0)
        centers = read_aura_centers(self.ctx)
        if centers is None:
            raise AssertionError(f'画面档缺 area:光环卡区({AURA_SELECT_SCREEN}),零点击')
        card = Point(*centers[int(action.aura_card_slot) - 1])
        rows = read_preview_slot_points(self.ctx, back_slot_count(self.ctx))
        if rows is None:
            raise AssertionError(f'画面档缺 area:预览槽位档({AURA_SELECT_SCREEN}),零点击')
        pts = rows[action.row]
        source = Point(*pts[int(action.slot) - 1])
        slot_area = self.ctx.screen_loader.get_area(AURA_SELECT_SCREEN, A_CENTER_SLOT)
        if slot_area is None or slot_area.pc_rect is None:
            raise AssertionError(f'画面档缺 area:{A_CENTER_SLOT}({AURA_SELECT_SCREEN}),零点击')
        slot_center = slot_area.pc_rect.center
        confirm = area_center(self.ctx, _CONFIRM_AREA, AURA_SELECT_SCREEN)
        if confirm is None:
            raise AssertionError(
                f'画面档缺 area:{_CONFIRM_AREA}({AURA_SELECT_SCREEN}),零点击')
        aura_name = str(opts[int(action.aura_card_slot) - 1])
        choice = [int(action.aura_card_slot), action.row, int(action.slot)]
        # 上报前的旧值:aura_slot 只在这笔会写它时才带(光环给前排角色)。
        # 回滚方按「键在不在」区分「这次没写 aura_slot」和「旧值本来就是空」。
        prev: dict = {'chosen_aura': gs.chosen_aura.value}
        if action.row == ROW_FRONT:
            prev['aura_slot'] = gs.aura_slot.value
        # 点目标卡,除非确知目标卡就是已选中那张(读数只认得出左卡)。
        need_select = gs.aura_selected_slot.value != int(action.aura_card_slot)
        # —— 机械执行(模拟局没有这一屏,点击段跳过)——
        if cw_sim_ports.mechanical_io_allowed():
            # 目标卡认不出时,它的点击点(卡区中心)还没实机验证过,按「拿不到坐标」处理:
            # 强制参数只放开「目标是认不出的卡」,不放开坐标,零点击失败(实机验证通过后放宽)。
            if candidate_is_unknown(aura_name):
                log.error('[cw-aura] 光环卡名认不出,其点击点未实机验证,坐标未就绪')
                return self.round_fail('坐标未就绪，先 analyze_screen 再动作', wait=0)
            if need_select:
                self.ctx.controller.mouse_move(card)
                self.ctx.controller.click(card)
                time.sleep(_CARD_CLICK_WAIT_S)
            # 光标先到起点停稳再按下:从上一处滑过来的途中按下会被吞。
            # 拖拽时序 = 按下先停再移、到点定住再松(框架常量口径)。
            self.ctx.controller.mouse_move(source)
            time.sleep(PREP_DRAG_SETTLE_WAIT_S)
            self.ctx.controller.drag_to(
                start=source, end=slot_center,
                timing=DragTiming(press_wait=TOOL_DRAG_PRESS_WAIT_S,
                                  move_duration=TOOL_DRAG_MOVE_DURATION_S,
                                  release_wait=PcControllerBase.SLEEP_BEFORE_DRAG_END))
            time.sleep(TOOL_DRAG_POST_WAIT_S)
            self.ctx.controller.drag_to(
                end=Point(confirm.x + _CONFIRM_DRAG_PX, confirm.y), start=confirm,
                duration=_CONFIRM_DRAG_DURATION_S)
            time.sleep(_CONFIRM_TRANSITION_WAIT_S)
        # —— 自上报(确认点击已发出;选择落地记录「点完即写」)——
        outcome = report_action_pick_aura_param(
            gs, action,
            sig=ChannelSig(family='logic_action', actor=PICK_AURA_ACTOR,
                           screen=AURA_SELECT_SCREEN, mode='compute'))
        if not outcome.applied:
            # 最后一道守卫拒单:点击已发生、账未落;禁补点,带拒单码交回调用方重新读屏。
            return self.round_fail(
                f'记账拒单:{outcome.reason}(点击已发生,账未落;重新读屏后再动作)', wait=0)
        side = '左卡' if choice[0] == 1 else '右卡'
        detail = (f'{side}光环「{aura_name}」给{"前排" if action.row == ROW_FRONT else "后台"}'
                  f'槽 {choice[2]}(确认已点,发出即记账)')
        # 连带后果只在强制的是认不出的卡时有:只放开目标角色格(force_unknown)的强制,
        # chosen_aura 照记,没有没记的账。
        detail = forced_unknown_status(
            action, detail, outcome.reason,
            attrs=('force_unknown', 'force_card_unknown'),
            repairs_by_read=False,
            consequence=('选了哪张光环没有记;上阵规模按「没有光环」算,光环占用超过 1 时'
                         '会多算空位,排多了出战会被游戏拒绝,到下次重选主角光环为止'
                         if candidate_is_unknown(aura_name) else ''))
        log.info('[cw-aura] %s', detail)
        note_receipt(self, action, detail=detail, screen=AURA_SELECT_SCREEN,
                     extra={'choice': choice, 'prev': prev})
        return self.round_success(detail, data={'choice': choice, 'prev': prev})
