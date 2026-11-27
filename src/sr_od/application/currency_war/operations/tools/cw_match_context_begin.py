"""货币战争 手动局开局原语:为手动局建立对局上下文(MCP 可运行单元)。

手动局 = 不经 bot 的应用流程、由 agent 经 MCP 逐步调 op 打的局。对局上下文
(状态容器、运行记录、策略器)挂在 ``ctx.cw_match`` 上,只由 ``establish_new_match``
建立;bot 在自己的流程里调它,手动局没有这个入口。本原语补上:每调一次都新建
一个 game state,已有的丢掉。

- 为什么入口要判画面:本原语做的事不能撤回(丢掉已有的 game state)。在别的画面上
  误调,会把正在打的那一局的账清掉,所以只在货币战争的对局画面上受理。
- 为什么每次都新建、不沿用:bot 每次运行都新建一个,手动局照同一条办。要不要丢掉
  重来,只有 agent 自己知道(它调没调过、上一局打完没有),程序不替它判断。
- 为什么每次都先做生产接线:接线装的是进程级的模块变量,手动局可能在一个刚重启、
  还没跑过 bot 的进程里打,那时它们是空的(见
  ``decision_assembly.install_match_telemetry``)。
- 为什么不装真失配停机钩子:MCP 这条路上的真失配永不停机。
"""
from __future__ import annotations

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war import cw_screen_state, decision_assembly
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.kernel.cw_game_state import mcp_write_path
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.strategies.impl.cw_strategy import (
    discard_stale_match_container,
)
from sr_od.application.currency_war.strategies.impl.cw_strategy_manager import (
    establish_new_match,
)
from sr_od.application.currency_war.telemetry import state
from sr_od.context.sr_context import SrContext

#: 开新局才经过的三张画面。难度确认、模式选择两张在大厅态白名单里(对局中态
#: 画面名单不含它们),所以要单独列出来;带存档的「模式选择-进行中」不在其中,
#: 所以被拒绝。简报本来就在对局中态画面名单里,列在这里是让「新局路径」自足。
_NEW_MATCH_SCREENS: tuple[str, ...] = (
    '货币战争-难度确认', '货币战争-模式选择', '货币战争-简报')


def _accepted_screen_names(ctx: SrContext) -> list[str]:
    """本原语受理的画面名:三张新局画面加全部对局中态画面(去重,保持登记序)。"""
    accepted = list(_NEW_MATCH_SCREENS)
    accepted += [
        name for name in cw_screen_state.in_match_screen_names(
            ctx.screen_loader.screen_info_list)
        if name not in accepted]
    return accepted


class CwMatchContextBegin(CwOperation):
    """为手动局建立对局上下文:新建 game state,已有的丢掉;运行记录号经运行结果 data 返回。
    起点:货币战争的对局画面(难度确认、模式选择、简报三张新局画面之一,或任何
    对局中态画面);终点:停留原画面(不点击)。
    副作用:已有的 game state 被丢掉,不可撤回——这一局靠记账攒下的字段回到开局的
    样子。消耗:零,不碰任何游戏控件。

    没有参数。每调一次都新建一个 game state,一局只调一次。确实要在对局中途重建
    时,回到备战画面再调;调完先在备战画面读一次屏(analyze_screen),回执可用再做
    动作——新建的 game state 里没有场上阵容,记账要在它里面找目标单位。

    运行结果 data 里的 run_id = 这一局的运行记录号。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='建立对局上下文',
                             need_check_game_win=False)

    @operation_node(name='建立对局上下文', is_start_node=True)
    def begin(self) -> OperationRoundResult:
        """入口判画面 → 生产接线 → 收尾上一段运行记录 → 弃置已有容器 → 新建(手动局)。"""
        ctx = self.ctx
        accepted = _accepted_screen_names(ctx)
        screen_name = self.check_and_update_current_screen(
            None, screen_name_list=accepted)
        if not screen_name:
            # 受理画面里认不出当前画面:再按全部画面认一次,只为把「人在哪」写进
            # 失败文案(调用方看得到该往哪走);仍认不出就如实说认不出。
            where = self.check_and_update_current_screen(None) or '认不出画面'
            return self.round_fail(
                f'未执行:当前画面「{where}」不能建立对局上下文'
                '——到货币战争的对局画面(难度确认 / 模式选择 / 简报之一,'
                '或对局中的画面)再调本原语', wait=0)

        decision_assembly.install_match_telemetry(ctx)
        # 先给开了还没收尾的运行记录收尾(缓冲里的流水行写盘):下一段开了以后,
        # 上一段留在缓冲里的行就补不回来了。有容器时弃置函数还会再调一次收尾,
        # 已收尾的自然落空。
        state.close_open_run('abandoned', '开局原语:建新 game state 之前收尾上一段')
        discard_stale_match_container(ctx, 'manual_begin')
        # 容器建立时写下的开局种子行、职级吸收行发生在 manual 置真之前,包在
        # MCP 写路径里它们才带来源标记。opened_via 传 takeover:手动局没经 bot 的
        # 入口链、直接进到对局里;bot 接管这个容器之前会弃置重建,不读它的值。
        with mcp_write_path():
            establish_new_match(
                ctx, CurrencyWarConfig(ctx.current_instance_idx), 'takeover')
        match = ctx.cw_match
        assert match is not None, 'establish_new_match 建完容器后 ctx.cw_match 不该为空'
        match.manual = True
        run_id = match.created_run_id
        return self.round_success(
            f'已建立手动局对局上下文(画面={screen_name},运行记录={run_id})',
            data={'run_id': run_id}, wait=0)
