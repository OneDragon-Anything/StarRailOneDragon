"""货币战争 手动局开局原语:为手动局建立对局上下文(MCP 可运行单元)。手动局 = 不经 bot 的应用流程、由 agent 经 MCP 逐步调 op 打的局;
对局上下文(状态容器、运行记录、策略器)挂在 ctx.cw_match,只由 establish_new_match 建立,bot 有入口而手动局没有,本原语补上:每调一次新建一个 game state,已有的丢掉。
入口判画面:本原语不可撤回,在别的画面误调会把正在打的那一局的账清掉,故只在货币战争对局画面受理。
每次都新建不沿用:要不要丢掉重来只有 agent 自己知道,程序不替它判断。
每次先做生产接线:接线装的是进程级模块变量,刚重启还没跑过 bot 的进程里它们是空的。不装真失配停机钩子:MCP 这条路上的真失配永不停机。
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

#: 开新局才经过的三张画面。难度确认、模式选择不在对局中态画面名单里,要单列;
#: 带存档的「模式选择-进行中」不在其中,故被拒绝;简报本来就在名单里,列出是为让新局路径自足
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
            None, screen_name_list=accepted, crop_first=False)
        if not screen_name:
            # 第二次按全部画面认一次,只为把「人在哪」写进失败文案,给调用方指路;认不出就如实说
            where = self.check_and_update_current_screen(None, crop_first=False) or '认不出画面'
            return self.round_fail(
                f'未执行:当前画面「{where}」不能建立对局上下文'
                '——到货币战争的对局画面(难度确认 / 模式选择 / 简报之一,'
                '或对局中的画面)再调本原语', wait=0)

        decision_assembly.install_match_telemetry(ctx)
        # 先收尾上一段运行记录(缓冲里的流水行写盘)——下一段开了以后,上一段缓冲里的行就补不回来了
        # 有容器时弃置函数还会再收尾一次,已收尾的自然落空
        state.close_open_run('abandoned', '开局原语:建新 game state 之前收尾上一段')
        discard_stale_match_container(ctx, 'manual_begin')
        # 容器建立时的开局种子行发生在 manual 置真之前,包在 MCP 写路径里才带来源标记
        # opened_via=takeover:手动局没经 bot 入口链;bot 接管前会弃置重建,不读它的值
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
