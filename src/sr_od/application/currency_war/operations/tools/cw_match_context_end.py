"""货币战争 手动局结束原语:给手动局收尾(MCP 可运行单元)。手动局没有主循环,没有自动局的局终收尾点,本原语补上,四步都走自动局收尾用的同一批函数。
不收尾的后果:内存缓冲里的流水行要等下一次调开局原语才写盘,期间进程重启就丢;没有局终行,监控脚本分不清打完了没有;不装配就没有对局档案。
结果由调用方传:调用方看过结算画面自己知道结果,程序只告诉它看不到的事实,不拿画面名核对它传的值。
win、loss 限画面、stopped 不限:胜负只在局终以后成立,受理画面只取局终以后才会到的六张(终局结算、通关战果、对局详情、战报、挑战失败、大厅);局中的普通结算页(货币战争-结算)局中每打完一场就会到,不在名单里——还没打完的局不能收。中途停下可能停在任何货币战争画面。
不装生产接线:受理前提是手动局容器在场,即本进程调过开局原语 CwMatchContextBegin,接线已装好。
"""
from __future__ import annotations

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import log_utils
from sr_od.application.currency_war import cw_screen_state
from sr_od.application.currency_war.kernel.cw_game_state import (
    FINAL_LOSS,
    FINAL_STOPPED,
    FINAL_WIN,
    game_state_of,
    plane_of,
    round_num_of,
    write_match_final,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.strategies.impl.cw_strategy import (
    discard_stale_match_container,
)
from sr_od.application.currency_war.telemetry import state
from sr_od.context.sr_context import SrContext

log = log_utils.log

#: win、loss 的受理画面:局终以后才会到的六张,画面名与画面档一致。局中的普通结算页
#: 「货币战争-结算」不在内——局中每打完一场都会到它,还没打完的局不能收。
_WIN_LOSS_SCREENS: tuple[str, ...] = (
    '货币战争-结算-终局',
    '货币战争-结算-通关-战果',
    '货币战争-结算-对局详情',
    '货币战争-结算-战报',
    '货币战争-挑战失败',
    '货币战争-大厅',
)

#: 局终行的行注记,按结局分两种(判读按注记分型;同自动局 online: 前缀的注记)。
_FINAL_NOTE_END: str = 'manual:match_end'
_FINAL_NOTE_STOPPED: str = 'manual:stopped'


def _accepted_screen_names(ctx: SrContext, result: str) -> list[str]:
    """本原语受理的画面名。

    ``win`` / ``loss`` = 写明的局终画面名单;``stopped`` = 全部货币战争画面,从画面档
    按对局中前缀现算,保持登记序。
    """
    if result != FINAL_STOPPED:
        return list(_WIN_LOSS_SCREENS)
    return [si.screen_name for si in ctx.screen_loader.screen_info_list
            if si.screen_name.startswith(cw_screen_state.CW_IN_MATCH_PREFIX)]


class CwMatchContextEnd(CwOperation):
    """结束手动局的对局上下文:写局终行、把这一段的流水行全部写盘、装配对局档案、丢掉对局上下文。
    起点:局终以后才会到的画面——终局结算、通关战果、对局详情、战报、挑战失败、大厅
    (result 为 win、loss 时),或任何一张货币战争画面(result 为 stopped 时);局中的
    普通结算页(货币战争-结算)上 win、loss 不受理,一局里每打完一场都会到它、这时还没打完。
    终点:停留原画面(不点击)。
    副作用:这一段运行记录被收尾、对局上下文被丢掉,不可撤回。消耗:零,不碰任何游戏控件。

    一局打完时调一次,result 填 win 或 loss。局没打完就要停下时(中途停下、等人修、要重启
    MCP server)先调一次,result 填 stopped;不点「放弃对局」,局留在游戏里。之后接着打:回到
    备战画面调 CwMatchContextBegin 开新的一段,读一次屏(analyze_screen)再做事;打完再调本原语。
    两段并进同一个对局档案,结果取最后一段。

    耗时与发起方式:收尾一次要跑几十秒,时间几乎全花在装配对局档案上,MCP server 重启后的
    第一次最慢。所以用不阻塞方式发起(run_operation 不传 block,或传 block=false),发起后
    用 get_run_status 等它结束;阻塞发起(block=true)会超出 MCP 工具 30 秒的调用超时。
    超时不等于没执行:发起之后调用超时了,先查 get_run_status,不要直接重调——收尾还在跑时
    重调会被单跑道拒绝(同一时间只跑一个运行),已经收尾时重调是重复收尾。

    :param result: 这一局的结局。win = 通关;loss = 战败;stopped = 没打完就停下。三选一,必填。

    运行结果 data:run_id = 这一段的运行记录号;final_type = 传的 result;archived = 这次装配
    出来的对局档案号(不只含本局:上次装配以后结束的局都会装出来)。
    """

    def __init__(self, ctx: SrContext, result: str):
        if result not in (FINAL_WIN, FINAL_LOSS, FINAL_STOPPED):
            raise ValueError(
                f'result={result!r} 不在可取的值里(可用:win、loss、stopped)')
        CwOperation.__init__(self, ctx, op_name='结束对局上下文',
                             need_check_game_win=False)
        self._result = result

    @operation_node(name='结束对局上下文', is_start_node=True)
    def end(self) -> OperationRoundResult:
        """入口判画面 → 判有没有手动局对局上下文 → 写局终行 → 收尾写盘 → 装配档案 → 弃置容器。"""
        ctx = self.ctx
        accepted = _accepted_screen_names(ctx, self._result)
        screen_name = self.check_and_update_current_screen(
            None, screen_name_list=accepted, crop_first=False)
        if not screen_name:
            # 第二次按全部画面认一次,只为把「人在哪」写进失败文案;认不出就如实说
            where = self.check_and_update_current_screen(None, crop_first=False) or '认不出画面'
            return self.round_fail(
                f'未执行:当前画面「{where}」不能结束对局上下文'
                '——result 为 win / loss 时在终局结算、通关战果、对局详情、战报、'
                '挑战失败画面或大厅调,为 stopped 时在货币战争的画面上调', wait=0)

        match = getattr(ctx, 'cw_match', None)
        if match is None:
            # 两种情形文案不同:已收尾时不能再提示去调开局原语——结算画面在开局原语受理名单里,
            # 照做会建出只有种子行的空段,再收尾就成了空档案
            reason = ('最近一段运行记录已经收过尾,不需要再收'
                      if state.run_closed()
                      else '没有手动局的对局上下文,先调 CwMatchContextBegin')
            return self.round_fail(f'未执行:{reason}', wait=0)
        if not getattr(match, 'manual', False):
            return self.round_fail(
                '未执行:对局上下文不是手动局的,不归本原语收尾', wait=0)

        gs = game_state_of(match.session)
        run_id = state.current_run_id()
        hp = gs.hp.value
        plane = plane_of(gs)
        round_num = round_num_of(gs)
        write_match_final(
            gs, final_type=self._result, plane=plane, round_num=round_num,
            hp=hp, gold=gs.gold.value, streak=gs.streak.value,
            note=(_FINAL_NOTE_STOPPED if self._result == FINAL_STOPPED
                  else _FINAL_NOTE_END))
        # 先收尾写盘再装配:收尾把缓冲里的行落盘,紧随的装配才读得到局终行。
        state.close_run(
            result=self._result, plane_reached=plane, rounds_survived=round_num,
            final_hp=int(hp) if hp is not None else 0,
            notes='手动局结束原语 CwMatchContextEnd')
        archived: list[str] = []
        archive_failed = False
        try:
            from sr_od.application.currency_war.telemetry import match_archive
            archived = list(match_archive.assemble_pending(
                state.get_recorder().replay_dir))
        except Exception as e:  # noqa: BLE001  观测旁路,不阻塞收尾(同自动局)
            archive_failed = True
            log.warning('[cw][archive] 手动局收尾装配失败(不阻塞): %s', e)
        discard_stale_match_container(ctx, '手动局结束原语')
        text = (f'已结束手动局对局上下文(画面={screen_name},运行记录={run_id},'
                f'结果={self._result},装配档案={archived or "无"})')
        if archive_failed:
            text += ';档案装配失败,见日志'
        return self.round_success(
            text, data={'run_id': run_id, 'final_type': self._result,
                        'archived': archived}, wait=0)
