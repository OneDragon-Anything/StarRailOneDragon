"""货币战争 手动局结束原语:给手动局收尾(MCP 可运行单元)。

手动局没有主循环,也就没有自动局的局终收尾点。不收尾的后果:留在内存缓冲里的
流水行要等下一次调开局原语才写盘,期间进程一重启就丢;这一段没有局终行,监控
脚本分不清它是打完了还是还在打;数据只住在有体积上限的状态流水文件里,不装配
就没有对局档案。本原语补上这一步,四步都走自动局收尾用的同一批函数。

- 为什么结果由调用方传:调用方看过结算画面,自己知道结果;程序只告诉它它看不到
  的事实,不拿画面名去核对它传的值。
- 为什么 win、loss 限画面、stopped 不限:胜、负只在局终以后成立,局终以后只会停在
  结算画面或大厅;中途停下可能停在任何一张货币战争画面。
- 为什么不装生产接线:受理的前提是手动局容器在场,也就是本进程调过开局原语
  ``CwMatchContextBegin``,接线已经装好。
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

#: 结算家族画面的名字前缀:局终以后才会到的画面,受理名单运行时按它从画面档现算。
_SETTLEMENT_SCREEN_PREFIX: str = '货币战争-结算'

#: 大厅:局终回大厅以后也能收尾。它不在结算前缀里,单列一个字面名(同开局原语
#: 写三张新局画面名的先例)。
_LOBBY_SCREEN: str = '货币战争-大厅'

#: 局终行的行注记,按结局分两种(判读按注记分型;同自动局 online: 前缀的注记)。
_FINAL_NOTE_END: str = 'manual:match_end'
_FINAL_NOTE_STOPPED: str = 'manual:stopped'


def _accepted_screen_names(ctx: SrContext, result: str) -> list[str]:
    """本原语受理的画面名:从画面档按前缀现算,保持登记序。

    ``stopped`` = 全部货币战争画面;``win`` / ``loss`` = 结算家族加大厅。
    """
    prefix = (cw_screen_state.CW_IN_MATCH_PREFIX if result == FINAL_STOPPED
              else _SETTLEMENT_SCREEN_PREFIX)
    accepted = [si.screen_name for si in ctx.screen_loader.screen_info_list
                if si.screen_name.startswith(prefix)]
    if _LOBBY_SCREEN not in accepted:
        accepted.append(_LOBBY_SCREEN)
    return accepted


class CwMatchContextEnd(CwOperation):
    """结束手动局的对局上下文:写局终行、把这一段的流水行全部写盘、装配对局档案、丢掉对局上下文。
    起点:结算画面或大厅(result 为 win、loss 时),或任何一张货币战争画面(result 为 stopped 时);
    终点:停留原画面(不点击)。
    副作用:这一段运行记录被收尾、对局上下文被丢掉,不可撤回。消耗:零,不碰任何游戏控件。

    一局打完时调一次,result 填 win 或 loss。局没打完就要停下时(中途停下、等人修、要重启
    MCP server)先调一次,result 填 stopped;不点「放弃对局」,局留在游戏里。之后接着打:回到
    备战画面调 CwMatchContextBegin 开新的一段,读一次屏(analyze_screen)再做事;打完再调本原语。
    两段并进同一个对局档案,结果取最后一段。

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
            None, screen_name_list=accepted)
        if not screen_name:
            # 受理画面里认不出当前画面:再按全部画面认一次,只为把「人在哪」写进
            # 失败文案;仍认不出就如实说认不出。
            where = self.check_and_update_current_screen(None) or '认不出画面'
            return self.round_fail(
                f'未执行:当前画面「{where}」不能结束对局上下文'
                '——result 为 win / loss 时在结算画面或大厅调,'
                '为 stopped 时在货币战争的画面上调', wait=0)

        match = getattr(ctx, 'cw_match', None)
        if match is None:
            # 两种情形文案不同:运行记录已收尾 = 这一段收过了,不能再提示去调开局
            # 原语——结算画面在开局原语的受理名单里,照做会建出一个只有种子行的
            # 空段,再收一次尾就成了一个空档案。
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
