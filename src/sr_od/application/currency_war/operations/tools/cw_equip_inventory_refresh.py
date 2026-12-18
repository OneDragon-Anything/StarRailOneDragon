"""货币战争 装备读帧刷新原语(MCP 直调会话专用观察写端):读帧 → 读数可信性判定(不可信拒写)→ read_owned_equips_keys → gs.observe 三键整表覆盖。
装备名单与两份伴随域(坐标 / 逐格)必须是最近一帧的,否则穿装按坐标反查、工具按槽位号取格恒拒单;连穿多件、连用工具之间用它刷新比整帧观察便宜。
手动局 analyze_screen 命中备战家族画面时已写装备名单与布局,备战画面不必先调本原语;框架决策环禁消费本原语。
直调刷新不清框架侧 cw4_equip_xy_pending 交替位 → 框架侧按自身节拍多发一帧无害 Obs 重观察;本原语不置位不清位任何交替位。
浮层期会把产物预览框误读为已入库装备,角色详情面板盖住装备栏同族误读,商店面板展开时不识别右侧装备——任一在场即拒写保现值,宁拒写不毒化。
"""
from __future__ import annotations

from cv2.typing import MatLike

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen import screen_utils
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.obs import cw_synthesis_overlay_obs as overlay_obs
from sr_od.application.currency_war.obs.cw_observe_full import (
    read_owned_equips_keys,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext

#: 按画面判定挡住的状态:(画面名, 读数不可信的原因);画面各有识别标志组合,全中才算命中
_SCREEN_BLOCKS: tuple[tuple[str, str], ...] = (
    ('货币战争-备战-角色详情', '角色详情面板在场'),
    ('货币战争-备战-开商店', '商店面板展开'),
)


def untrusted_reading_reason(ctx: SrContext, screen: MatLike) -> str | None:
    """本帧装备栏读数不可信的原因;None = 可信,可以读。
    三样判定都用入参这一帧:先画面判定挡角色详情面板与商店开着,再调合成确认浮层识别函数。
    按钮模板或装备栏搜索矩形取不到时抛 SynthesisOverlayInputError——照常上抛,读不准就不读、不判「可信」。
    """
    for screen_name, reason in _SCREEN_BLOCKS:
        if screen_utils.is_target_screen(ctx, screen, screen_name=screen_name):
            return reason
    result = overlay_obs.read_synthesis_overlay_of(ctx, screen)
    if result.state == overlay_obs.STATE_PRESENT:
        return '合成确认浮层在场'
    if result.state in (overlay_obs.STATE_AMBIGUOUS, overlay_obs.STATE_UNPAIRED):
        # 候选明细只进日志:失败文案要短,排查时看日志。
        log.info('[cw][equip-refresh] 合成确认浮层按钮候选读不准(%s):%s',
                 result.state, result.candidates_detail())
        return '合成确认浮层的按钮候选读不准'
    return None


class CwEquipInventoryRefresh(CwOperation):
    """读当前帧装备栏,刷新装备库存与两份伴随域(观察写端,直调会话专用)。
    起点:货币战争-备战画面(装备栏可见,商店面板收起);终点:gs.equips 与
    gs.owned_equip_xy / gs.owned_equip_cells 已按本帧实读整表覆盖,读数经运行结果
    data 返回,停留原画面。
    消耗:零——只读识别 + 状态容器观察写,永不触碰任何扣费控件。

    读数不可信的帧拒写(保现值),三种情况:合成确认浮层在场、角色详情面板在场、
    商店面板展开——这时会把浮层的产物预览格读成已入库,写进去就是毒化伴随域。
    处置浮层 / 关面板 / 收起商店之后再调本原语。

    直调口径:穿装备、用工具之前,状态容器里的装备名单与布局必须是最近一帧的
    ——穿着后装备栏 reflow,旧坐标失效,所以连穿多件时每件之间重新读一次屏:
    调 analyze_screen(命中备战家族画面就写了装备名单与布局;回执
    state_sync.written 为真才可用)。只想便宜地刷新装备栏时,才在每件之间
    重调本原语:穿装备从本 op 的 round data 取 owned_equip_xy 坐标发调用,
    用工具从 owned_equip_cells 里取那件装备元素的 slot 发调用
    ——「读帧→记账反查」天然同快照。没有对局上下文时(没开一局)本 op 在
    入口就失败、零读零写:先调开局原语 CwMatchContextBegin。

    本原语不清框架侧 cw4_equip_xy_pending 交替位 → 框架侧按自身节拍多发一帧
    无害 Obs 重观察;框架决策环禁消费本原语(已有重观察原语,双环混用 = 多余第二源)。
    本 op 无业务参数(构造仅 ctx)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='装备读帧刷新',
                             need_check_game_win=False)

    @operation_node(name='刷新装备读数', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口查对局状态 → 截图 → 读数可信性判定(不可信则拒写)→ 共享读 → observe 三键。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            # 没有对局状态就没处写:在动手之前失败(不截图、不读、不写)。
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        from sr_od.application.currency_war.sim import cw_sim_ports
        if cw_sim_ports.sim_backend_installed():
            # sim 装配:哨兵帧读 None 本就不写;显式门提前跳过,不触及机械面
            return self.round_success('sim 装配:零读零写跳过')
        screen = self.screenshot()
        reason = untrusted_reading_reason(self.ctx, screen)
        if reason is not None:
            log.info('[cw][equip-refresh] 读数不可信(%s)→ 拒写保现值', reason)
            return self.round_fail(
                f'未执行:读数不可信({reason};装备读拒写)'
                '——先处置浮层 / 关面板 / 收起商店,再调本原语')
        keys = read_owned_equips_keys(self.ctx, screen)
        if keys is None:
            return self.round_fail('识别域未就绪(模板库未加载/建档缺),保现值不写')
        names, xy, cells = keys
        data = {'owned_equips': names, 'owned_equip_xy': xy, 'owned_equip_cells': cells}
        sig = ChannelSig(family='obs', actor='CwEquipInventoryRefresh',
                         mode='read')
        # 同 sig 三键整表覆盖(观察写);动作逻辑禁借道本原语写猜值
        gs.observe(gs.equips, names, sig=sig)
        gs.observe(gs.owned_equip_xy, xy, sig=sig)
        gs.observe(gs.owned_equip_cells, cells, sig=sig)
        log.info('[cw][equip-refresh] 三键已刷新:owned=%d 伴随键=%d 格子=%d',
                 len(names), len(xy), len(cells))
        return self.round_success('已刷新(三键整表覆盖)', data=data, wait=0)
