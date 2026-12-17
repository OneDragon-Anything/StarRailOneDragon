import contextlib
import time
from collections.abc import Callable
from typing import Any, ClassVar

from one_dragon.base.operation.operation_base import OperationResult as _OperationResult
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import (
    OperationRoundResult,
    OperationRoundResultEnum,
)

# OperationResult 必须运行期可导入:after_operation_done 的注解在类定义期求值,TYPE_CHECKING 不够。
# 用 _ 别名避与参数名冲突。
from one_dragon.base.screen.screen_utils import (
    get_match_screen_name,
    is_target_screen,
)
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.cw_screen_state import (
    is_exit_safe_prep_frame,
)
from sr_od.application.currency_war.kernel import cw_dispatch_tables
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    clear_stale_payloads,
    game_state_of,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    BLACK_MARKET_SCREEN_NAME,
    PIONEER_SHOP_SCREEN_NAME,
    SUPPLY_LOCK_RETURN_AREA,
    SUPPLY_LOCK_SCREEN_NAME,
)
from sr_od.application.currency_war.kernel.cw_overlay_register import (
    clear_screen_changes,
)
from sr_od.application.currency_war.kernel.cw_run_allocator import MatchOutcome
from sr_od.application.currency_war.kernel.cw_strategy_session import strategy_state_of
from sr_od.application.currency_war.obs.cw_observation import (
    read_game_state,
    reset_phase_round_cache,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_adventure_dialog import (
    CwScreenAdventureDialog,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_aha_equip_pick import (
    CwScreenAhaEquipPick,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_armory_box import (
    CwScreenArmoryBox,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_aura_replace_confirm import (
    CwScreenAuraReplaceConfirm,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_aura_select import (
    CwScreenAuraSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_battle_wait import (
    CwScreenBattleWait,
    SettlementState,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_black_market_close import (
    CwScreenBlackMarketClose,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_bookcard import (
    CwScreenBookcard,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing import (
    CwScreenBossBriefing,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_box_pick import (
    CwScreenBoxPick,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_briefing import (
    CwScreenBriefing,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_chimera_select import (
    CwScreenChimeraSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_deploy_not_full import (
    CwScreenDeployNotFull,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_dream_dance_select import (
    CwScreenDreamInterweaveSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_emblem_detail_popup import (
    CwScreenEmblemDetailPopup,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_encounter import (
    CwScreenEncounter,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_enemy_info import (
    CwScreenEnemyInfo,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_expert_invite import (
    CwScreenExpertInvite,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_interrupt_dialog import (
    CwScreenInterruptDialog,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_strategy import (
    CwScreenInvestStrategy,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_machinist_module_select import (
    CwScreenMachinistModuleSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_next_button import (
    CwScreenNextButton,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_no_front_hint import (
    CwScreenNoFrontHint,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_pioneer_shop_close import (
    CwScreenPioneerShopClose,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_plane_detail import (
    CwScreenPlaneDetail,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_plane_transition import (
    CwScreenPlaneTransition,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_prep import (
    CwScreenPrep,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_prep_locked_return import (
    CwScreenPrepLockedReturn,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_refresh_odds_popup import (
    CwScreenRefreshOddsPopup,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_role_detail_overlay import (
    CwScreenRoleDetailOverlay,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_shop_card_detail import (
    CwScreenShopCardDetailPopup,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_supply_node import (
    CwScreenSupplyNode,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_tea_break import (
    CwScreenTeaBreak,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_tea_break_reward import (
    CwScreenTeaBreakReward,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_wait_one_one import (
    CwScreenWaitOneOne,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_yinlang import (
    CwScreenYinLang,
)
from sr_od.application.currency_war.operations.cw_screen.cw_unlock_train_shop import (
    CwUnlockTrainShop,
)
from sr_od.application.currency_war.operations.decision_frame_hooks import (
    save_decision_frame,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.application.currency_war.strategies.impl.cw_strategy import StrategySession
from sr_od.application.currency_war.telemetry import state
from sr_od.context.sr_context import SrContext

# 大厅完成形态:终局结算回大厅、收尾簿记完成的出口文本。
STATUS_LOBBY_DONE: str = '对局结束,回大厅'
#: 异常交接出口文本前缀:完整文本 = 前缀 + 触发计数键,带动态后缀
#: 不能走节点边的文本全等匹配,判定方按 startswith 消费。
STATUS_HANDOFF_PREFIX: str = '异常退出交接:'

#: 备战锁定族「屏名 → 返回按钮识别标志」对照表:一份 op 类服务多个画面档,
#: 分发处传命中的那对带参构造;新增锁定族画面档在此加一行,分发分支不改。
_LOCK_RETURN_AREAS: dict[str, str] = {
    '货币战争-备战-策略锁定': '按钮-返回投资策略选择',
    '货币战争-备战-遭遇锁定': '按钮-返回遭遇选择',
    '货币战争-备战-主角锁定': '按钮-返回主角选择',
    '货币战争-备战-茶歇锁定': '按钮-返回幕后茶歇',
}


def _dispatch_pos(ctx: Any) -> tuple[int, int]:
    """[cw-op] 日志行的位置键(位面, 轮次),从状态容器现读;无对局/session(局外/测试桩)退 (0, 0)。"""
    sess = getattr(getattr(ctx, 'cw_match', None), 'session', None)
    if sess is None:
        return (0, 0)
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
        plane_of,
        round_num_of,
    )
    _gs = game_state_of(sess)
    return (int(plane_of(_gs) or 0), int(round_num_of(_gs) or 0))


def _log_cw_op(op_name: str, pos: tuple[int, int], dur_s: float,
               outcome: str, detail: str = '') -> None:
    """落一行 [cw-op] 主日志(只落 exit 行,不落 enter 行);dur = 分派进入→出口的单调钟差。"""
    msg = (f'[cw-op] op={op_name} plane={pos[0]} round={pos[1]} '
           f'dur={dur_s:.2f}s outcome={outcome}')
    if detail:
        msg += f' detail={detail}'
    log.info(msg)


def op_fail_redispatch_tick(prev_key: str | None, prev_n: int,
                            key: str, ok: bool,
                            ok_clears: bool = True) -> tuple[str | None, int]:
    """外环 op 连续 fail 计数纯函数:计数键 = chain_key or journal_name,窗口 = 连续 fail 运行。
    推进型 op 的 ok = 画面证实推进 → 计数窗归零;清理型 op(ok_clears=False)的 ok = 画面恢复
    但不解除粘滞根因 → 计数窗原样保留。同键 fail 累加,异键 fail = 粘滞对象已换,从 1 起算。
    """
    if ok:
        return (None, 0) if ok_clears else (prev_key, prev_n)
    return key, (prev_n + 1 if key == prev_key else 1)


class _FnResult:
    """零参可调用步骤的结果轻壳:把 ``(ok, detail)`` 元组返回包成带 .success/.status 的读面,
    供 ``_dispatch_screen_op`` 与画面 op 的 OperationResult 统一判定 outcome。
    """

    def __init__(self, success: bool, status: str) -> None:
        self.success: bool = success
        self.status: str = status


class CwLoop(CwOperation):
    """货币战争对局内主循环:反复「备战单轮 + 轮间过渡」直到对局结束 / 超时。
    起点:货币战争-备战画面(对局已开始);终点:对局结束(结算完成回大厅/大厅入口)。
    每轮分发:阶段一画面身份分发(按各画面建档 id_mark 判定)→ _dispatch_identity_screen;
    阶段二备战分支(备战家族画面与压在备战上的奇遇介绍浮层,框架认画面)→ CwScreenPrep;
    阶段三特殊规则(阿哈装备/BOSS 误读兜底/位面过渡误读兜底)→ 战斗窗 →「下一步」→ 未知兜底。
    """

    # 未知画面常驻兜底:连续 N 轮未识别画面 → round_fail 交框架失败。
    # 常驻安全网兜一切未知态,移除条件 = 该类未知态全部建档实际不可达;
    # 过渡帧 1-2 轮内被上面分支接走,不累计。
    UNKNOWN_FAIL_THRESHOLD: ClassVar[int] = 15
    UNKNOWN_RETRY_WAIT_S: ClassVar[float] = 1.0
    #: 同一分发 op 连续 fail 达本值 → 显式停机交上层(出口按 cleanup_delegate 分流,
    #: 双出口契约见 _dispatch_screen_op docstring);链形透传分支(3c)不经本网。
    #: 清零只由推进型成功触发,清理型 op(cw_dispatch_tables.FAIL_STREAK_NON_CLEARING_JOURNALS)的成功保留计数窗。
    OP_FAIL_REDISPATCH_LIMIT: ClassVar[int] = 5
    #: 战斗窗口 watch 宽限:出战后合法静止上限;实测战斗 4-5.5min,600s 留余量后仍可由哨兵兜真挂死。
    BATTLE_WATCH_GRACE_S: ClassVar[float] = 600.0

    #: 主循环全部分支判定的识别标志清单(画面名.area 名),阶段一身份分发画面集与预检枚举源。
    #: 运行时画面加载只读 _od_merged.yml,分文件改名后 merged 漏再生会让清单过期。
    #: 清单不含备战家族/补给锁定(阶段二处理)、阿哈装备(阶段三处理)。
    CW_DISPATCH_SCREENS: ClassVar[tuple[str, ...]] = \
        cw_dispatch_tables.CW_DISPATCH_SCREENS

    def _dispatch_anchor_precheck(self) -> None:
        """分发画面预检:清单内任一画面档不存在或无 id_mark 识别标志 → log.error 逐条点名,不中止运行
        (缺画面只退化为该画面不识别,中止会造成无对局可跑)。"""
        try:
            problems: list[str] = []
            for _screen_name in self.CW_DISPATCH_SCREENS:
                _si = self.ctx.screen_loader.get_screen(_screen_name)
                if _si is None:
                    problems.append(f'{_screen_name}: 画面档不存在')
                elif not any(_a.id_mark for _a in _si.area_list):
                    problems.append(f'{_screen_name}: 无 id_mark 识别标志')
            if problems:
                log.error('[cw!][loop] 分发画面预检:%d 个画面异常 → 对应画面'
                          '每帧静默跳过(历史事故形态):%s',
                          len(problems), '; '.join(problems))
        except Exception as e:   # noqa: BLE001  预检失败不阻塞对局
            log.debug('[cw-loop] 分发画面预检失败(不阻塞): %s', e)

    def _resolve_frame_identity(self, screen) -> tuple[str | None, list]:
        """阶段一身份解析:模态弹窗先判(同帧与底屏共命中时弹窗物理在上层)→ pending 预测逐屏两段式 →
        全扫描(get_match_screen_name 的清单只过滤不承序,提速必须两段式);pending 只取 screen_name ∈
        CW_DISPATCH_SCREENS 的条目(aha 类挂备战底屏名,两段式命中会死循环)。返回(识别名, pending 子集)。
        """
        match_name: str | None = None
        pending_pred: list = []
        if match_name is None:
            modal_names = tuple(sorted(cw_dispatch_tables.CW_MODAL_FIRST_SCREENS))
            match_name = cw_sim_ports.sim_or_live_identity(
                modal_names,
                lambda: get_match_screen_name(
                    self.ctx, screen,
                    screen_name_list=modal_names, crop_first=False))
        if cw_sim_ports.mechanical_io_allowed():
            with contextlib.suppress(Exception):
                pending_pred = [
                    p for p in game_state_of(
                        self.ctx.cw_match.session).screen_changes.pending
                    if p.screen_name in self.CW_DISPATCH_SCREENS]
            for _pe in pending_pred:
                if match_name is not None:
                    break
                if is_target_screen(self.ctx, screen,
                                    screen_name=_pe.screen_name):
                    match_name = _pe.screen_name
                    break
        if match_name is None:
            match_name = cw_sim_ports.sim_or_live_identity(
                self.CW_DISPATCH_SCREENS,
                lambda: get_match_screen_name(
                    self.ctx, screen,
                    screen_name_list=self.CW_DISPATCH_SCREENS, crop_first=False))
        if pending_pred and match_name is not None \
                and match_name not in {p.screen_name for p in pending_pred}:
            with contextlib.suppress(Exception):
                _gs_pa = game_state_of(self.ctx.cw_match.session)
                _gs_pa.note_obs_event(
                    'arbitrate', 'screen_changes',
                    {'predicted': [(p.kind, p.screen_name)
                                   for p in pending_pred],
                     'observed': match_name},
                    sig=ChannelSig(family='obs', actor='CwLoop',
                                   mode='read',
                                   group_id=f'gate:CwLoop@'
                                            f'{_gs_pa.write_seq + 1}'),
                    verdict='pending 预测未中(判据假阳或延迟呈现;兜底清收尾)')
        return match_name, pending_pred

    def _fallback_clear_pending(self) -> None:
        """认出备战家族画面 = 本轮分发没接住任何 pending 预测 → 整列清空(清掉的只是预测优先权,
        反应式兜底不变);识别到弹窗屏不清,条目继续存活到进备战弹出被接住。
        sim 不走本清;pending 空 = 直跳零开销。
        """
        if not cw_sim_ports.mechanical_io_allowed():
            return
        try:
            _gs = game_state_of(self.ctx.cw_match.session)
        except Exception:   # noqa: BLE001  无局/状态容器缺席 = 无可清
            return
        if _gs.screen_changes.pending:
            clear_screen_changes(_gs)

    def __init__(self, ctx: SrContext, max_rounds: int | None = None,
                 stop_at_prep: bool = False, cleanup_delegate: bool = False):
        CwOperation.__init__(self, ctx, op_name='货币战争-对局循环')
        self._iter: int = 0
        # 中止/卡死/停机局不走回大厅收尾,由 after_operation_done 钩子补收尾(全路径必达,查未收尾才补)。
        self._summary_written: bool = False
        # 可控轮数:打赢 1 轮 rounds_done +1,备战分支判 rounds_done ≥ max_rounds 即停点。
        # None = 跑到对局结束/超时;app 从 config.max_rounds 透传,run_operation 可直传。
        self._max_rounds: int | None = max_rounds
        # 退出调度专用:True = 识别屏名 ∈ PREP_DIRECT_EXIT_SCREENS 即停,不执行备战策略。
        # 退出侧判定引用同一常量,两侧同源才不会「loop 停↔退出重派」互踢死循环。
        self._stop_at_prep: bool = stop_at_prep
        # False = app 主路径:连续 fail 耗尽出口为交接 success(status 带 STATUS_HANDOFF_PREFIX),由 app 退出收尾清场退局。
        # True = 委托清理模式:耗尽维持 round_fail 由 exit 节点重试——出口若也是交接 success,exit 会误判清理完成(静默失败)。
        self._cleanup_delegate: bool = cleanup_delegate
        # 战斗窗口宽限计时起点(monotonic;出战/战斗帧双入口赋值)。中断恢复的对局
        # 可在出战前直接落战斗窗口,不在此初始化会让 loop 战斗窗口分支读未初始化属性。
        self._battle_ts: float | None = None
        # B4:跨局分配器实例(进程级单例——后验跨局累积;失败安全:任何异常静默禁用)
        self._allocator = _get_or_init_allocator(self.ctx)
        # 本局遥测 run_id:此处是「认领」——同 session 已有 open run 不重铸(一段一 id)。
        # difficulty 实参认领路径不消费(铸造在 establish_new_match 内已带难度),传值仅为签名兼容。
        _diff_for_telemetry = self.ctx.cw_selected_difficulty or ''
        state.ensure_run_started(owner=self.ctx.cw_match,
                                 difficulty=_diff_for_telemetry)
        # match 建立/重建与每局缓存清空放 handle_init:execute() 每次开头都调它,
        # __init__ 不随 execute 重跑。

    def handle_init(self) -> None:
        """run 级状态初始化(框架钩子:每次 execute() 开头由 ``_init_before_execute`` 调用)。"""
        # run 启动时刻/接管局标记在下方注入;首见结算屏标记归 CwScreenBattleWait(SettlementState)。
        # 每局清空 plane/round last-known-good,防跨局复用上局值。
        reset_phase_round_cache()
        # 此时还没 last_screenshot(截图由节点 runner 进入时才有),不能 read_game_state。
        # 容器是 run 级生命周期:上一运行残留的容器在本 run 首个 execute 判旧弃置重建;
        # cw_match 为 None(停 app/手停/重启 server 后)→ 兜底建(takeover)。
        was_new: bool = self.ctx.cw_match is None
        # 战斗窗口驻留标志:出战成功置位 → 后续帧委托 CwScreenBattleWait 直到其
        # 完成(白名单/终局/bail);帧识别标志激活(中断恢复的对局/残留屏)为第二入口。
        self._battle_wait_active: bool = False
        self._cw_config: CurrencyWarConfig = CurrencyWarConfig(self.ctx.current_instance_idx)
        # 惰性 import 在分支前统一落位(兜底建与重建两分支共用;函数内第二处
        # import 会把名字绑定为局部,未走首分支时 UnboundLocalError)。
        from sr_od.application.currency_war.strategies.impl.cw_strategy import (
            discard_stale_match_container,
        )
        from sr_od.application.currency_war.strategies.impl.cw_strategy_manager import (
            establish_new_match,
        )
        if was_new:
            # 兜底建:正常路径已在进对局时由 CwEntryStart 建好;这里覆盖绕过入口链直跑 loop
            # 的场景(run_operation 单跑等),兜底建 = 接管开局方式。
            establish_new_match(self.ctx, self._cw_config, 'takeover')
        # 每次运行重建判据:created_run_id ≠ 当前 run(上次运行残留)或容器是手动局的
        # → 先 discard 再 establish(establish 幂等直过不弃旧,须显式前置);
        # created_run_id 为 None(sim/测试直构)或 = 当前 run 的保留。手动局一律重建(账没记全)。
        match = self.ctx.cw_match
        if match is not None and (
                (match.created_run_id is not None
                 and match.created_run_id != state.current_run_id())
                or match.manual):
            reason = ('手动局的容器(bot 接管时弃置重建,不沿用)'
                      if match.manual else '跨 run 残留容器(每次运行重建)')
            discard_stale_match_container(self.ctx, reason)
            establish_new_match(self.ctx, self._cw_config, 'takeover')
            match = self.ctx.cw_match
        # 恢复局检测状态宿主 = CurrencyWarMatch 流程态字段(字段定义见其声明处);
        # opened_via/created_run_id/probed 建立时定值,重建即换新容器,不在此重置。
        match.locked_resume = False            # 锁定确认(探针零响应)→ 直接出战;per-run 重置
        match.locked_round = 0                 # 锁定确认时的轮次(遥测/日志对照用);per-run 重置
        # locked_sync_done 不在此重置:置 False 与锁定确认同帧、置 True 与核发后写同帧(配对不变量);
        # 出战段仅经 locked_resume=True 可达,未经锁定确认的 Match 依赖初值 True。
        # 本 loop 只持战斗/结算链引用,run 启动时刻/接管局标记随每次 handle_init 刷新。
        self._settle = SettlementState(
            run_start_ts=time.monotonic(),
            is_new_match=match.opened_via == 'takeover')
        self._battle_wait = CwScreenBattleWait(self.ctx, self._settle, self._cw_config)
        # establish 漏斗已就地吸收并取走清空,本段只兜不经漏斗的残留形态(幂等空转)。
        self._absorb_selected_difficulty(self.ctx.cw_match.session)

    def _absorb_selected_difficulty(self, session: StrategySession) -> None:
        """入口链职级难度 ctx 中转 → 状态容器(GameState)(终态契约:直写 gs.selected_difficulty)。
        """
        if self.ctx.cw_selected_difficulty:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
                gs_of_ctx,
            )
            gs_of_ctx(getattr(self, "ctx", None), session).write_logic(
                gs_of_ctx(getattr(self, "ctx", None), session).selected_difficulty,
                self.ctx.cw_selected_difficulty,
                produced_by='CwLoop',
                sig=ChannelSig(family='logic_action', actor='CwLoop',
                               screen='', mode='compute'))
            self.ctx.cw_selected_difficulty = None  # 取走清空(防跨局复用)

    def _cw4_counters_snapshot(self, session: Any) -> dict[str, int] | None:
        """局终聚合的策略行为观测计数快照:取 strategy_state_of(session).cw4_counters 的浅拷贝
        (防收尾后策略侧续写串账);session 缺 / 存储未初始化 → None,与零计数的空 dict 可辨。
        """
        if session is None:
            return None
        counters = getattr(strategy_state_of(session), 'cw4_counters', None)
        return dict(counters) if isinstance(counters, dict) else None

    def _invalidate_tracked_on_takeover(self) -> None:
        """接管检测确认点 → 状态容器观察态失效(tracked_account_observed 写 False)。
        best-effort 不阻塞分派;session 缺(局外/桩)静默跳过。
        """
        try:
            match = getattr(self.ctx, 'cw_match', None)
            session = getattr(match, 'session', None) if match is not None \
                else None
            if session is None:
                return
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
                gs_of_ctx,
            )
            _gs = gs_of_ctx(getattr(self, "ctx", None), session)
            # 接管后写 False:tracked 主账值自此不可消费,商店策略门据此关店回主循环;
            # 备战环 heavy 观察(reconcile_tracking 写回屏幕真值)置 True 再进店,店内不原地重建。重置/账失效类事件同口写 False。
            _gs.write_logic(
                _gs.tracked_account_observed, False,
                produced_by='CwLoop', evidence='takeover_invalidation',
                sig=ChannelSig(family='logic_action', actor='CwLoop',
                               mode='compute'))
        except Exception as e:  # noqa: BLE001  失效写入不阻塞分派
            log.debug(f'[cw-loop] 接管观察态失效写入跳过: {e}')

    def _dispatch_screen_op(
        self,
        op: Any,
        *,
        journal_name: str,
        frame_tag: str | None,
        wait: float,
        on_fail_retry: bool = False,
        on_result: Callable[[bool, Any], OperationRoundResult | None] | None = None,
        chain_key: str | None = None,
    ) -> OperationRoundResult:
        """画面分支统一 dispatch 包装:留存证据帧、落 [cw-op] 日志行、按 wait/retry 映射结果。
        fail 重派防线:同键连续 fail 达 OP_FAIL_REDISPATCH_LIMIT 停机,出口按 cleanup_delegate 分流
        (主路径 = 带前缀 STATUS_HANDOFF_PREFIX 的交接 success,委托清理 = round_fail);
        链形分支必须传同一 chain_key 归组计数,链首按双条件透传早退(交接前缀 success ∨ 连续 fail 达上限)。
        """
        if frame_tag is not None:
            save_decision_frame(self, frame_tag, self.last_screenshot)
        _op_t0 = time.monotonic()
        _op_pos = _dispatch_pos(getattr(self, 'ctx', None))
        try:
            if hasattr(op, 'execute'):
                res = op.execute()
            else:
                raw = op()
                res = (_FnResult(bool(raw[0]), str(raw[1] if len(raw) > 1 else ''))
                       if isinstance(raw, tuple) else raw)
            # ok 判定:round-result 型只有 result 枚举,其余走 OperationResult.success;
            # 禁合并成单一 getattr(res, 'success')——round-result 型成功会恒记 fail。
            if isinstance(res, OperationRoundResult):
                ok = res.result not in (OperationRoundResultEnum.FAIL,
                                        OperationRoundResultEnum.RETRY)
            else:
                ok = res is not None and getattr(res, 'success', False)
            if ok:
                # 推进型 ok 归零连续 fail 窗;清理型 ok(登记表成员)保留窗口——画面恢复
                # 不解除粘滞根因,活锁交替形态的计数要能累到上限出口。
                (self._op_fail_streak_key,
                 self._op_fail_streak_n) = op_fail_redispatch_tick(
                    getattr(self, '_op_fail_streak_key', None),
                    getattr(self, '_op_fail_streak_n', 0),
                    chain_key or journal_name, True,
                    ok_clears=(journal_name not in
                               cw_dispatch_tables.
                               FAIL_STREAK_NON_CLEARING_JOURNALS))
            hook_ret = on_result(ok, res) if on_result is not None else None
            _log_cw_op(journal_name, _op_pos, time.monotonic() - _op_t0,
                       'ok' if ok else 'fail')
        except Exception as e:   # noqa: BLE001  出口行补发后原样上抛(异常
        # 处理归节点级重试链,包装保 [cw-op] 行闭合)。
            _log_cw_op(journal_name, _op_pos, time.monotonic() - _op_t0,
                       'error', str(e)[:120])
            raise
        if isinstance(res, OperationRoundResult):
            return res if hook_ret is None else hook_ret
        if hook_ret is not None:
            return hook_ret
        if not ok:
            (self._op_fail_streak_key,
             self._op_fail_streak_n) = op_fail_redispatch_tick(
                getattr(self, '_op_fail_streak_key', None),
                getattr(self, '_op_fail_streak_n', 0),
                chain_key or journal_name, False)
            if self._op_fail_streak_n >= self.OP_FAIL_REDISPATCH_LIMIT:
                try:
                    _cap_shot = self.save_screenshot(prefix='op_fail_cap')
                except Exception:   # noqa: BLE001  留存证据失败不阻塞停机
                    _cap_shot = ''
                if self._cleanup_delegate:
                    # 委托清理模式:耗尽维持 fail(现状文案),exit 节点重试
                    # 承接(交接 success 会让 exit 误判清理完成 → 残局遗留)。
                    log.error('[cw!][loop] %s 连续 %d 次 fail(末次 status=%s)'
                              '→ round_fail 交上层处置(外环无界重派防线,'
                              'shot=%s)', journal_name, self._op_fail_streak_n,
                              getattr(res, 'status', ''), _cap_shot)
                    return self.round_fail(
                        status=f'{journal_name} 连续 fail 超上限(交上层处置)')
                # app 主路径:耗尽出口 = 交接 success(异常退出 = 预期内处置),
                # 后缀 = 触发计数键,app 退出收尾节点按前缀判定后调 exit 清场。
                _handoff_key = chain_key or journal_name
                log.error('[cw!][loop] %s 连续 %d 次 fail(末次 status=%s)'
                          '→ 交接上层处置(exit 清场退局;外环无界重派防线,'
                          'shot=%s)', _handoff_key, self._op_fail_streak_n,
                          getattr(res, 'status', ''), _cap_shot)
                return self.round_success(
                    status=f'{STATUS_HANDOFF_PREFIX}{_handoff_key}')
        if on_fail_retry and not ok:
            return self.round_retry(wait=wait)
        return self.round_wait(wait=wait)


    def _last_true_hp(self, fallback_hp: int | None) -> int | None:
        """收尾 final_hp 真值源:结算链内存轨迹的末条真 hp(SettlementState.last_outcome_hp);
        fallback 兜底常为 100(hp_readable=False 污染的读面值),只在无真值时退回。
        """
        hp = self._settle.last_outcome_hp
        return hp if hp is not None else fallback_hp

    def after_operation_done(self, result: '_OperationResult') -> None:
        """局终 runs summary 收尾:挂本钩子而非 loop 顶——stop 到达后 loop() 不再被调,loop 顶检查不可达;
        本钩子对成功/失败/停止全路径必达。未写 summary 的对局在此补写,hp 走 _last_true_hp 防兜底值毒化,
        result='stopped'(停止) / 'abandoned'(超时/异常退出)。
        """
        super().after_operation_done(result)
        self._write_terminal_summary_if_needed()

    def _write_terminal_summary_if_needed(self) -> None:
        """局终/中止收尾(幂等:_summary_written 守卫);正常终局已收尾则跳过。
        假局判定:从未观察到对局态(状态容器节点未观察)且零结算行才算假局不写;
        只要观察过对局态或有任一结算行就是真局,必取最后已知值补收尾。
        """
        if self._summary_written:
            return
        _m = self.ctx.cw_match
        _sess = getattr(_m, 'session', None) if _m is not None else None
        from sr_od.application.currency_war.kernel.cw_game_state import (
            gs_of_ctx,
            plane_of,
            round_num_of,
            write_match_final,
        )
        _gs = gs_of_ctx(getattr(self, "ctx", None), _sess) if _sess is not None else None
        _observed = _gs is not None and _gs.node.value is not None
        _has_outcome = not (self._settle.last_outcome_hp is None
                            and self._settle.rounds_done == 0)
        if not _observed and not _has_outcome:
            return   # 真假局:从未观察到对局态也无结算痕迹(开局即失败)
        try:
            _stopped = bool(getattr(self.ctx.run_context, 'is_context_stop', False))
            _gs_hp = (_gs.hp.value if _gs is not None else None)
            _final_hp = self._last_true_hp(_gs_hp if _gs_hp is not None else 0)
            # 非正常终局的 match_final 收尾行:final_type 判定序(停止>败局>plane==3>abnormal)与 close_run result 同源,
            # 写口 best-effort,先于 close_run 落局时间窗。
            try:
                from sr_od.application.currency_war.obs.cw_observation import (
                    resolve_final_type,
                )
                _mf_type = resolve_final_type(
                    stop_requested=_stopped,
                    saw_defeat=self._settle.saw_defeat_settlement,
                    plane_reached=(plane_of(_gs) if _observed else 1),
                    rounds_played=_has_outcome)
                if _gs is not None and _mf_type is not None:
                    write_match_final(
                        _gs, final_type=_mf_type,
                        plane=(plane_of(_gs) if _observed else 1),
                        round_num=(round_num_of(_gs) if _observed else 1),
                        hp=(int(_final_hp) if _final_hp else None),
                        gold=(_gs.gold.value if _observed else None),
                        streak=(_gs.streak.value if _observed else None),
                        backfilled=(_mf_type == 'abnormal'),
                        # 策略行为观测计数局终聚合:收尾时点现读快照,先于 close_run。
                        cw4_counters=self._cw4_counters_snapshot(_sess),
                        note=('online:w75_stopped' if _stopped
                              else 'online:w75_abandoned'))
            except Exception as e:   # noqa: BLE001  观测旁路,不阻塞收尾
                log.warning('[cw][loop] match_final 收尾行写入失败(不阻塞): %s', e)
            state.close_run(
                result='stopped' if _stopped else 'abandoned',
                plane_reached=plane_of(_gs) if _observed else 1,
                rounds_survived=round_num_of(_gs) if _observed else 1,
                final_hp=int(_final_hp or 0),
                notes=('stopped:operation 收尾(W75)' if _stopped
                       else 'abandoned:operation 异常收尾(W75)'))
            self._summary_written = True
            log.info('[cw][loop] 局终 summary 收尾:%s p%s-r%s hp=%s',
                     'stopped' if _stopped else 'abandoned',
                     plane_of(_gs) if _observed else 1,
                     round_num_of(_gs) if _observed else 1, _final_hp)
            # 补写收尾也装配按局存档,失败不阻塞(否则非正常终局的对局档案缺该局)。
            try:
                from sr_od.application.currency_war.telemetry import match_archive
                match_archive.assemble_pending(
                    state.get_recorder().replay_dir)
            except Exception as e:   # noqa: BLE001  观测旁路,best-effort
                log.warning('[cw][loop] 局终装配失败(不阻塞): %s', e)
        except Exception as e:   # noqa: BLE001  遥测 best-effort,不阻塞退出
            log.warning('[cw][loop] 局终 summary 收尾失败(不阻塞): %s', e)


    # 补给节点完成事实的现役归宿 = 快照行自带域(journal)。

    def _route_clear_stale_payloads(self, match_name: str | None) -> None:
        """路由点陈旧清点,插入位置钉在「识别产出后、身份分发前」(复用当轮识别结果零二次识别)。
        命中映射内屏 = 只清属屏 ≠ 它的槽;映射外屏 / 非身份分支 / 未识别 = 清全部可清的槽;
        shop 在此插入位置跳过(route_clearable=False);清点体住 kernel clear_stale_payloads,无状态容器静默跳过。
        """
        _match = getattr(self.ctx, 'cw_match', None)
        _gs = getattr(_match, 'gs', None)
        if _gs is None:
            return
        clear_stale_payloads(_gs, match_name, actor='cw_loop_route_clear')

    def _dispatch_identity_screen(self, name: str, screen) -> OperationRoundResult:
        """阶段一身份命中的画面处理器(键 = 建档屏名,精确匹配,分支间无顺序语义)。
        新增画面 = 建档 + 本方法加分支 + CW_DISPATCH_SCREENS 登记,三处缺一不可。
        """
        if name == '货币战争-银狼升星':
            # 失败 round_retry(消费 retry 池,原选择装备重试分支同语义)
            return self._dispatch_screen_op(
                CwScreenYinLang(self.ctx), journal_name='策划事件',
                frame_tag='overlay_planner', wait=2,
                on_fail_retry=True)

        if name == '货币战争-位面详情':
            # 验消失迁入 op(单尝试);关不掉 → on_fail_retry 映射 round_retry
            return self._dispatch_screen_op(
                CwScreenPlaneDetail(self.ctx), journal_name='位面详情',
                frame_tag='overlay_plane_detail', wait=1.0,
                on_fail_retry=True)

        if name == '货币战争-备战-奇兽花园选择':
            # 选卡 = 推进型(成功改变对局内容),不进 FAIL_STREAK_NON_CLEARING_JOURNALS。
            return self._dispatch_screen_op(
                CwScreenChimeraSelect(self.ctx), journal_name='奇兽花园选择',
                frame_tag='overlay_chimera_select', wait=2)

        if name == '货币战争-备战-梦境交织共舞':
            # 确认 = 推进型(选满舞伴即推进),不进 FAIL_STREAK_NON_CLEARING_JOURNALS。
            return self._dispatch_screen_op(
                CwScreenDreamInterweaveSelect(self.ctx), journal_name='梦境交织共舞',
                frame_tag='overlay_dream_dance', wait=2)

        if name == '货币战争-备战-机心巧匠改装':
            # 确认 = 推进型(选定模组即推进),不进 FAIL_STREAK_NON_CLEARING_JOURNALS。
            return self._dispatch_screen_op(
                CwScreenMachinistModuleSelect(self.ctx), journal_name='机心巧匠改装',
                frame_tag='overlay_machinist_module', wait=2)

        if name == '货币战争-遭遇节点':
            return self._dispatch_screen_op(
                CwScreenEncounter(self.ctx), journal_name='遭遇节点',
                frame_tag='overlay_encounter', wait=2)

        if name in ('货币战争-敌人信息浮层', '货币战争-遭遇敌人信息'):
            # 情报查看浮层关闭,零恢复动作;关不掉 → on_fail_retry 映射 round_retry。
            return self._dispatch_screen_op(
                CwScreenEnemyInfo(self.ctx, screen_name=name),
                journal_name='敌人信息浮层',
                frame_tag='overlay_enemy_info', wait=1.0,
                on_fail_retry=True)

        if name == '货币战争-未达上限警告':
            return self._dispatch_screen_op(
                CwScreenDeployNotFull(self.ctx), journal_name='未达上限确认',
                frame_tag='overlay_deploy_not_full', wait=3)

        if name == '货币战争-投资策略':
            # 横幅中间态(展开动画)帧身份天然 miss,不会进入本分支,由阶段二守卫等待。
            return self._dispatch_screen_op(
                CwScreenInvestStrategy(self.ctx), journal_name='投资策略',
                frame_tag='overlay_invest_strategy', wait=2)

        if name == '货币战争-补给':
            return self._dispatch_screen_op(
                CwScreenSupplyNode(self.ctx), journal_name='补给节点',
                frame_tag='overlay_supply', wait=2)

        if name == '货币战争-武装箱弹窗':
            return self._dispatch_screen_op(
                CwScreenArmoryBox(self.ctx), journal_name='武装箱',
                frame_tag='overlay_armory_box', wait=2)

        if name == '货币战争-备战-武装箱选择':
            return self._dispatch_screen_op(
                CwScreenBoxPick(self.ctx), journal_name='武装箱选择',
                frame_tag='overlay_box_pick', wait=1.5)

        if name == '货币战争-商店刷新概率表':

            def _on_refresh_odds(ok: bool, _res: Any) -> None:
                log.info('[cw-loop] 概率表弹窗 → 点× 关闭(ok=%s)', ok)

            return self._dispatch_screen_op(
                CwScreenRefreshOddsPopup(self.ctx), journal_name='商店刷新概率表',
                frame_tag='overlay_refresh_odds', wait=1.5,
                on_result=_on_refresh_odds)

        if name == '货币战争-星徽秘典弹窗':
            return self._dispatch_screen_op(
                CwScreenBookcard(self.ctx), journal_name='星徽秘典',
                frame_tag='overlay_bookcard', wait=2)

        if name == '货币战争-备战-专家邀请函':
            return self._dispatch_screen_op(
                CwScreenExpertInvite(self.ctx), journal_name='专家邀请函',
                frame_tag='overlay_expert_invite', wait=2)

        if name == '货币战争-商店卡牌详情':

            def _on_shop_card_detail(ok: bool, _res: Any) -> None:
                log.info('[cw-loop] 商店卡牌详情弹窗 → 点X关闭(ok=%s)', ok)

            # 关不掉 → on_fail_retry 映射 round_retry;动作层不做效果验证,判效归下一帧观察。
            return self._dispatch_screen_op(
                CwScreenShopCardDetailPopup(self.ctx), journal_name='商店卡牌详情',
                frame_tag='overlay_shop_card_detail', wait=1.5,
                on_result=_on_shop_card_detail, on_fail_retry=True)

        if name in _LOCK_RETURN_AREAS:
            _lock_screen = name
            _lock_area = _LOCK_RETURN_AREAS[name]

            def _on_prep_locked(ok: bool, _res: Any,
                                _ls: str = _lock_screen) -> None:
                log.info('[cw-loop] 暗色锁定态(%s)→ 点返回按钮(success=%s)',
                         _ls, ok)

            return self._dispatch_screen_op(
                CwScreenPrepLockedReturn(self.ctx, _lock_screen, _lock_area),
                journal_name='备战暗色锁定', frame_tag='overlay_lock',
                wait=1.5, on_result=_on_prep_locked)

        if name == '货币战争-备战-开商店':
            # 开商店态转交商店访问路径:策略器逐动作决策,CwActionCloseShopParam 终结收店。
            _so_counters = getattr(strategy_state_of(
                self.ctx.cw_match.session), 'cw4_counters', None)
            if isinstance(_so_counters, dict):
                _so_counters['branch_shop_open_hit'] = \
                    _so_counters.get('branch_shop_open_hit', 0) + 1
            _prep = CwScreenPrep(self.ctx)

            def _on_shop_visit(ok: bool, res: Any) -> OperationRoundResult | None:
                if isinstance(_so_counters, dict):
                    _k = 'branch_shop_open_visit_ok' if ok \
                        else 'branch_shop_open_visit_fail'
                    _so_counters[_k] = _so_counters.get(_k, 0) + 1
                log.info('[cw-loop] 开商店态(备战子态族)→ 商店访问路径'
                         '(策略器决策+关店终结)(ok=%s detail=%s)',
                         ok, getattr(res, 'status', ''))
                return None   # 默认映射 round_wait(1.5)

            # visit_open_shop 返回 (ok, detail) 元组 → 包装可调用形经 _FnResult 适配
            return self._dispatch_screen_op(
                _prep.visit_open_shop, journal_name='商店访问',
                frame_tag='overlay_shop_open', wait=1.5, on_result=_on_shop_visit)

        if name == PIONEER_SHOP_SCREEN_NAME:
            # 链形分支(先解锁、拒绝即收店):展示卡形态只有解锁一条路,只有一种选择,写死;
            # 解锁 op 自认面板形态,非展示卡形态带原因拒绝,拒绝或未解开的帧接派收店,
            # 解开后面板回四槽形态下一帧照常收店;解锁连续点不开(认不出形态、点击没生效)
            # 与收店连续失败达上限才停局。展示卡免费,点它就解锁。
            _unlock_ok = [True]

            def _on_unlock(ok: bool, res: Any) -> None:
                # 画面 op 的 execute 回 OperationResult,包装把普通 fail 映射成 round_wait,
                # 返回值上读不到 fail;分岔按这里捕获的 ok 判。
                _unlock_ok[0] = ok
                log.info('[cw-loop] 开拓商店解锁 → %s', getattr(res, 'status', ''))

            _unlock = self._dispatch_screen_op(
                CwUnlockTrainShop(self.ctx), journal_name='开拓商店解锁',
                frame_tag='overlay_pioneer_shop', wait=1.5,
                on_result=_on_unlock, chain_key='开拓商店链')
            if ((_unlock.status or '').startswith(STATUS_HANDOFF_PREFIX)
                    or getattr(self, '_op_fail_streak_n', 0)
                    >= self.OP_FAIL_REDISPATCH_LIMIT):
                return _unlock   # 防线触发出口透传(主路径交接 / 委托模式停交上层)
            if not _unlock_ok[0]:
                return self._dispatch_screen_op(
                    CwScreenPioneerShopClose(self.ctx), journal_name='开拓商店收起',
                    frame_tag='overlay_pioneer_shop', wait=1.5, on_fail_retry=True,
                    chain_key='开拓商店链')
            return _unlock

        if name == BLACK_MARKET_SCREEN_NAME:
            # 翡翠在场上时每进一个新节点自动弹出,盖住棋盘上半部 → 点面板外空白收回,
            # 下一帧回备战分支(关闭无损失,想看时从徽记随时再开)。
            return self._dispatch_screen_op(
                CwScreenBlackMarketClose(self.ctx), journal_name='黑市商店关闭',
                frame_tag='overlay_black_market', wait=1.5, on_fail_retry=True)

        if name == '货币战争-提示-前台无角色':
            # 确认关弹窗即结束本次访问,不重部署不补发出;「前台无角色」根因处置归部署面决策。
            # 弹窗残留会再进本分支派发,天然幂等。
            return self._dispatch_screen_op(
                CwScreenNoFrontHint(self.ctx), journal_name='前台无角色确认',
                frame_tag='overlay_frontless', wait=1.0)

        if name == '货币战争-BOSS简报':

            def _on_boss_briefing(ok: bool, res: Any) -> None:
                log.info('[cw-loop] BOSS 简报 → CwScreenBossBriefing → %s',
                         getattr(res, 'status', ''))

            return self._dispatch_screen_op(
                CwScreenBossBriefing(self.ctx), journal_name='BOSS简报',
                frame_tag='flow_boss_briefing', wait=1.0,
                on_result=_on_boss_briefing)

        if name == '货币战争-位面过渡':
            # boss 排他:boss 帧标题「强敌来袭」被 OCR 误读而底图位面识别标志可读时,
            # 阶段一会命中本分支误派过渡 op 空 fail;命中 boss 判别片段即接管派发 boss op。
            # 两屏共享的「点击空白处继续」位置不同,不作判据。
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing import (
                is_boss_briefing_texts as _boss_frame,
            )
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing import (
                read_ocr_texts as _frame_texts,
            )
            if _boss_frame(_frame_texts(self.ctx, screen)):
                log.info('[cw-loop] 位面过渡身份帧含 boss 判别片段 → 接管派发'
                          ' BOSS 简报(标题误读/位面识别标志可读的 boss 帧)')

                def _on_boss_takeover(ok: bool, res: Any) -> None:
                    log.info('[cw-loop] BOSS 简报(位面过渡身份排他接管) → %s',
                             getattr(res, 'status', ''))

                return self._dispatch_screen_op(
                    CwScreenBossBriefing(self.ctx), journal_name='BOSS简报',
                    frame_tag='flow_boss_briefing', wait=1.0,
                    on_result=_on_boss_takeover)

            def _on_plane_transition_identity(ok: bool, res: Any) -> None:
                log.info('[cw-loop] 位面过渡 → CwScreenPlaneTransition → %s',
                         getattr(res, 'status', ''))

            return self._dispatch_screen_op(
                CwScreenPlaneTransition(self.ctx), journal_name='位面过渡',
                frame_tag='flow_plane_transition', wait=1.0,
                on_result=_on_plane_transition_identity)

        if name == '货币战争-简报':

            def _on_briefing(ok: bool, res: Any) -> None:
                log.info('[cw-loop] 位面简报 → CwScreenBriefing → %s',
                         getattr(res, 'status', ''))

            return self._dispatch_screen_op(
                CwScreenBriefing(self.ctx), journal_name='位面简报',
                frame_tag='flow_briefing', wait=1.0, on_result=_on_briefing)

        if name == '货币战争-投资环境':
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_env import (
                CwScreenInvestEnv,
            )

            _env_ok = [True]

            def _on_invest_env(ok: bool, res: Any) -> None:
                # 画面 op 的 execute 回 OperationResult,包装把普通 fail 映射成 round_wait,
                # 返回值上读不到 fail;分岔按这里捕获的 ok 判。
                _env_ok[0] = ok
                log.info('[cw-loop] 投资环境 → CwScreenInvestEnv → %s',
                         getattr(res, 'status', ''))

            def _on_wait_one_one(ok: bool, res: Any) -> None:
                log.info('[cw-loop] 等待1-1 → CwScreenWaitOneOne → %s',
                         getattr(res, 'status', ''))

            # 链形分支:环境 op → 等 1-1 备战画面 op,两 dispatch 传同一 chain_key 归组 fail 计数。
            # 防线触发(交接前缀 success ∨ 连续 fail 达上限)透传早退;环境 op 普通 fail 时
            # 等 1-1 超时无意义,本帧不派链尾、交回下帧重派;双出口契约见包装 docstring。
            _first = self._dispatch_screen_op(
                CwScreenInvestEnv(self.ctx), journal_name='投资环境',
                frame_tag='flow_invest_env', wait=0,
                on_result=_on_invest_env, chain_key='投资环境链')
            if ((_first.status or '').startswith(STATUS_HANDOFF_PREFIX)
                    or getattr(self, '_op_fail_streak_n', 0)
                    >= self.OP_FAIL_REDISPATCH_LIMIT):
                return _first   # 防线触发出口透传(主路径交接 / 委托模式停交上层)
            if not _env_ok[0]:
                return _first   # 环境 op 普通 fail:本帧不派链尾
            return self._dispatch_screen_op(
                CwScreenWaitOneOne(self.ctx), journal_name='等待1-1',
                frame_tag='flow_wait_one_one', wait=1.0,
                on_result=_on_wait_one_one, chain_key='投资环境链')

        if name == '货币战争-备战-角色详情':
            # 右侧面板识别标志区与大面板帧独占(与商店卡牌详情两识别标志同帧命中天然互斥);空白关+验效迁 op。
            return self._dispatch_screen_op(
                CwScreenRoleDetailOverlay(self.ctx), journal_name='详情弹窗',
                frame_tag='overlay_role_detail', wait=1.5,
                on_fail_retry=True)

        if name == '货币战争-星徽详情':
            # 两识别标志同帧命中判定已由建档组合承载;点X 关迁入 op(「不用 ESC」理由随迁 op)
            return self._dispatch_screen_op(
                CwScreenEmblemDetailPopup(self.ctx), journal_name='星徽详情',
                frame_tag='overlay_emblem_detail', wait=1.5)

        if name == '货币战争-中断挑战弹窗':
            # 真 modal:绝不点「放弃并结算」(语义红线随迁 CwScreenInterruptDialog)
            return self._dispatch_screen_op(
                CwScreenInterruptDialog(self.ctx), journal_name='中断挑战弹窗',
                frame_tag='overlay_interrupt_dialog', wait=1.5)

        if name == '货币战争-幕后茶歇':
            # 茶歇交互页(首页双卡态/分支选项态两态,态判别与处置在 op 内;
            # 完成后画面切茶歇奖励页 → 下帧分发派奖励 op)。
            return self._dispatch_screen_op(
                CwScreenTeaBreak(self.ctx), journal_name='幕后茶歇',
                frame_tag='flow_tea_break', wait=2)

        if name == '货币战争-茶歇奖励':
            # 茶歇奖励页(点「开启」= 节点完成触发器;落地复查后交回)。
            return self._dispatch_screen_op(
                CwScreenTeaBreakReward(self.ctx), journal_name='茶歇奖励',
                frame_tag='flow_tea_break_reward', wait=2)

        if name in ('货币战争-茶歇对话', '货币战争-茶歇对话-选项'):
            # 茶歇对话(幕后茶歇节点里「聊一聊」那一支:推进循环 + 选项卡两段式)。
            # 两名一处理器:选项步是同一对话屏的选项卡子态独立画面档(身份锚与
            # 对话页箭头互斥),op 入口认双锚分流入推进/两段式;对话完成触发
            # 茶歇后由主循环分发自然衔接,派茶歇页 op。
            return self._dispatch_screen_op(
                CwScreenAdventureDialog(self.ctx), journal_name='茶歇对话',
                frame_tag='flow_adventure_dialog', wait=2)

        if name == '货币战争-主角光环选择':
            # 位面末 BOSS 战前强制主角选择(选光环+拖主角+微距确认,判效回备战);
            # 光环屏点「返回备战界面」后的锁定帧由上方暗色锁定分支点「返回主角选择」回本屏。
            return self._dispatch_screen_op(
                CwScreenAuraSelect(self.ctx), journal_name='主角光环',
                frame_tag='flow_aura_select', wait=2.0)

        if name == '货币战争-主角光环选择-替换确认':
            # 选主角光环后目标角色已有光环时的替换确认弹窗,固定点「确认」:
            # bot 光环决策固定为「左卡 + 前排 1」,换光环是该决策的自然后果;状态已在动作 op 记新值。
            return self._dispatch_screen_op(
                CwScreenAuraReplaceConfirm(self.ctx, decision='confirm'),
                journal_name='主角光环替换确认',
                frame_tag='flow_aura_replace_confirm', wait=1.5)

        if name == '货币战争-大厅':
            return self._lobby_return_collect(screen)

        # 已登记画面暂无处理器(建档先于接入调用的过渡态)→ 等待,不落备战默认
        log.warning('[cw-loop] 身份命中但无处理器(建档/接入调用过渡态): %s → 等待', name)
        return self.round_wait(wait=1.0)

    def _lobby_return_collect(self, screen) -> OperationRoundResult:
        """回到大厅(对局结束)→ 对局收尾;runs summary/分配器/存档写端保留在本 loop,不随分发形态迁移。"""
        def _lobby_return_step() -> OperationRoundResult:
            # 假局守卫:未打过任何一回合却见大厅 = 开局失败/中断,
            # 不记 summary、不喂分配器,仅清理 match。
            if self._settle.last_outcome_hp is None and self._settle.rounds_done == 0:
                log.warning('[cw][loop] 开局阶段即回大厅(无任何 round_outcome)→ 判开局失败,不记假 summary')
                self.ctx.cw_match = None
                return self.round_success('开局失败/中断(未产生对局数据,不记 summary)')
            if self.ctx.cw_match is not None:
                from sr_od.application.currency_war.kernel.cw_game_state import (
                    game_state_of,
                    plane_of,
                    round_num_of,
                    write_match_final,
                )
                _gs = game_state_of(self.ctx.cw_match.session)
                _observed = _gs.node.value is not None
                _died_this_run = self._settle.saw_defeat_settlement
                _final_plane = plane_of(_gs) if _observed else 1
                _final_round = round_num_of(_gs) if _observed else 1
                _gs_hp = _gs.hp.value
                _outcome = MatchOutcome(
                    won=(_final_plane == 3 and not _died_this_run),
                    final_plane=_final_plane,
                    final_round=_final_round,
                    final_hp=(_gs_hp if _gs_hp is not None else 0),
                )
                self._allocator_update(_outcome)
                try:
                    from sr_od.application.currency_war.obs.cw_observation import (
                        resolve_final_type,
                    )
                    _mf_type = resolve_final_type(
                        stop_requested=bool(getattr(
                            self.ctx.run_context, 'is_context_stop',
                            False)),
                        saw_defeat=_died_this_run,
                        plane_reached=_outcome.final_plane,
                        rounds_played=True)
                    if _mf_type is not None:
                        write_match_final(
                            _gs, final_type=_mf_type,
                            plane=_outcome.final_plane,
                            round_num=_outcome.final_round,
                            hp=(_outcome.final_hp
                                if _outcome.final_hp else None),
                            gold=(_gs.gold.value if _observed else None),
                            streak=(_gs.streak.value if _observed else None),
                            cw4_counters=self._cw4_counters_snapshot(
                                self.ctx.cw_match.session),
                            note='online:lobby_return')
                except Exception as e:   # noqa: BLE001  观测旁路
                    log.warning('[cw][loop] match_final 收尾行写入失败'
                                '(不阻塞): %s', e)
                state.close_run(
                    result='win' if _outcome.won else 'loss',
                    plane_reached=_outcome.final_plane,
                    rounds_survived=_outcome.final_round,
                    final_hp=self._last_true_hp(_outcome.final_hp),
                    notes='auto')
                self._summary_written = True
                try:
                    from sr_od.application.currency_war.telemetry import (
                        match_archive,
                    )
                    match_archive.assemble_pending(
                        state.get_recorder().replay_dir)
                except Exception as e:   # noqa: BLE001  观测旁路,best-effort
                    log.warning('[cw][archive] 局终装配失败(不阻塞): %s', e)
                self.ctx.cw_match = None
            return self.round_success(STATUS_LOBBY_DONE)

        return self._dispatch_screen_op(
            _lobby_return_step, journal_name='回大厅收尾',
            frame_tag='flow_lobby_return', wait=1.0)


    @operation_node(name='对局循环', is_start_node=True, node_max_retry_times=400)
    def loop(self) -> OperationRoundResult:
        self._iter += 1
        screen = self.last_screenshot

        # 退出调度停机位:识别屏名 ∈ PREP_DIRECT_EXIT_SCREENS 且合成确认浮层不在场,才是可安全
        # 点门形退出的备战态;判定与退出路由是同一个函数,两侧同源防「loop 停↔退出重派」互踢死循环。
        # 浮层帧/备战子态帧判否交下方分支处置;与阶段二备战认领是两种语义。
        if self._stop_at_prep and is_exit_safe_prep_frame(self.ctx, screen):
            return self.round_success('已到可交还退出调度的备战态(含免战)')

        # 第一轮做分发识别标志可解析预检:配置缺失当场报进日志,不等卡死再排障。
        if self._iter == 1:
            self._dispatch_anchor_precheck()


        # 每 10 迭代验窗口焦点,失焦即激活(best-effort):窗口后台化时输入静默丢而截图正常,
        # 单操作的点击守卫护不全,这里在环级兜住整类。
        if self._iter % 10 == 0:
            with contextlib.suppress(Exception):
                _gw = self.ctx.controller.game_win
                if not _gw.is_win_active:
                    log.warning('[cw!][loop] 窗口失焦(输入静默丢风险)→ 主动激活')
                    _gw.active()

        # 尽力而为 read_game_state(默认实现不读);不做 hp 覆盖,hp 归观察终饰/策略器内化刷新。
        # 接管局容器对本局面无知:门开 → 观察态失效写 → 关店 → heavy 重锚。
        if self._iter == 1 and self.ctx.cw_match.opened_via == 'takeover':
            # 这里只消费 plane/round(恢复对局检测);battle/过渡帧其余字段无备战可读,用最小读。
            _st0 = read_game_state(self.ctx, screen, phase='battle_or_transit')
            # 恢复对局标记:接管容器但游戏已在中局(首读 round>1 = 上局残局),只标不改行为;
            # 日志携带本帧原始读数——经状态容器读口会吃 kind 继承写,不用。
            if _st0.round_num > 1 or _st0.plane > 1:
                # A18:数据归属标记,只标不改行为 → [cw] 非 [cw!]
                log.warning('[cw][loop] 恢复对局检测:接管容器但游戏在 P%s-r%s(上局残局,'
                            '本 run_id 数据含残局段)', _st0.plane, _st0.round_num)
                self._invalidate_tracked_on_takeover()   # D2:接管置观察态失效

        # 停机钩子只给偶发画面用:对应画面建档完成后立即删除,别留到「下次遇到」。

        # ===== 阶段一:画面身份分发 =====
        # 判据 = 各画面建档 id_mark 组合;清单是过滤器非优先级,遍历顺序不影响结论。
        # 清单不含备战家族/补给锁定(阶段二处理)与阿哈装备(阶段三处理)。
        _match_name, _pending_pred = self._resolve_frame_identity(screen)
        # 路由点陈旧清点:复用当轮识别结果,语义见 _route_clear_stale_payloads。
        self._route_clear_stale_payloads(_match_name)
        if _match_name is not None:
            return self._dispatch_identity_screen(_match_name, screen)

        # ===== 阶段三:特殊规则(无独立画面档/身份不可表达;互相锚定互斥,顺序不影响结论) =====

        # 投资策略「阿哈大悦」装备选择 overlay:无独立画面档,识别标志挂备战档「标识-简易装备」。
        if self.round_by_find_area(screen, '货币战争-备战', '标识-简易装备', crop_first=False).is_success:
            return self._dispatch_screen_op(
                CwScreenAhaEquipPick(self.ctx), journal_name='阿哈装备选择',
                frame_tag='overlay_aha_equip', wait=1.5)

        # ===== 阶段二:备战分支(框架认画面) =====
        # 认领判据 = 备战家族四画面(同布局,右下主按钮文字不同)或压着奇遇介绍浮层的备战,走 current_prep_screen。
        # 满级时「购买经验」变「满级」,不按区域文字判;商店面板/锁定态不算备战,补给锁定按 supply_divert_needed 分两路。
        if self.round_by_ocr(screen, '请选择投资策略', lcs_percent=0.8).is_success:
            return self.round_wait(wait=1.0)

        _supply_locked = self.at_screen(screen, SUPPLY_LOCK_SCREEN_NAME)
        # 附加清单取自共用方法:备战执行器分派出战前认画面形态用的是同一份。
        _prep_extra = self.prep_claim_extra_screens(screen)

        # 备战阶段 → CwScreenPrep 单轮 op(观察→对账→决策→期望态→执行,结束本次访问本循环);
        # 遭遇/武装箱选择等 event overlay 已在阶段一处理。茶歇预告形态同备战布局照常认领,
        # 这种帧的出战由备战执行器分派前拦下(写受阻回执),以失败交回本循环。
        if self.current_prep_screen(screen, extra_screens=_prep_extra) is not None:
            self._fallback_clear_pending()
            # 停点先于派发,三类子态不再处置(候选挂起/锁定不确认/返回按钮不点,直接停屏)。
            # 可控轮数停点分模式:debug 停备战屏采样;非 debug 以 STATUS_HANDOFF_PREFIX 前缀交接,
            # 由 app 退出收尾清场退局回大厅(重开由下一次 app 运行承载)。
            if self._max_rounds is not None and self._settle.rounds_done >= self._max_rounds:
                if self.ctx.env_config.is_debug:
                    log.info('[cw-loop] max_rounds=%s 已跑 %s 轮 → 停备战屏(单/多轮验证)',
                             self._max_rounds, self._settle.rounds_done)
                    return self.round_success(
                        f'已跑 {self._settle.rounds_done} 轮停备战(达 max_rounds={self._max_rounds})')
                log.info('[cw-loop] max_rounds=%s 已跑 %s 轮 → 非调试停点,交接弃局回大厅',
                         self._max_rounds, self._settle.rounds_done)
                return self.round_success(
                    f'{STATUS_HANDOFF_PREFIX}停点重开:max_rounds={self._max_rounds}')
            # 「试用角色揭示卡」是动画帧误判出的幻影机制(cw_identity_obs 有证伪标记),勿再为它接入调用。
            def _on_prep_round(ok: bool, res: Any) -> None:
                if ok:   # success 才是判据(OperationResult 无 __bool__,
                    # 裸 bool(fail) 为 True;出战出口 → 战斗窗口开(watch 宽限计时起点)
                    self._battle_ts = time.monotonic()
                    # 战斗窗口驻留标志置位 = 「出战已发出」,下轮委托 CwScreenBattleWait;非战斗帧由其
                    # 宽限等待与完成判据(回到备战系画面)兜住,误置位无风险。
                    self._battle_wait_active = True
                # 环让位重入契约:备战环返回后必经下轮 loop 顶全分支重判,不在同一迭代内直接回备战分支。
                # 日志留痕让重入可观测(区分「没重判」和「判了没接住」)。
                log.info('[cw-loop] 备战环返回(success=%s status=%s)→ 交回顶层分发'
                         '(下轮全分支重判)', ok, getattr(res, 'status', '') or '')
                return None   # 默认映射 round_wait(1.0) = 下轮重新识别分发

            return self._dispatch_screen_op(
                CwScreenPrep(self.ctx), journal_name='备战',
                frame_tag='flow_prep_entry', wait=1.0, on_result=_on_prep_round)

        # 补给锁定、要回补给画面(当前节点是补给 ∧ 补给没选过)→ 点「返回补给阶段」回补给画面
        # (下轮阶段一分发补给屏)。不用回的带钮帧上面已当备战认领,走不到这里。
        if _supply_locked:
            def _on_supply_locked(ok: bool, _res: Any) -> None:
                log.info('[cw-loop] 补给锁定(补给未确认)→ 点返回补给阶段(success=%s)', ok)

            return self._dispatch_screen_op(
                CwScreenPrepLockedReturn(self.ctx, SUPPLY_LOCK_SCREEN_NAME,
                                         SUPPLY_LOCK_RETURN_AREA),
                journal_name='备战暗色锁定', frame_tag='overlay_lock', wait=1.5,
                on_result=_on_supply_locked)

        # 战斗/结算窗口 → CwScreenBattleWait 三段式(等结算画面/结算处理/完成判据白名单);
        # 团灭终局分叉结束本次访问交本循环收尾(runs summary/分配器/存档写端留在本 loop)。
        # 双入口:出战驻留标志 + 帧识别标志(中断恢复对局/残留结算屏);返回后下轮 loop 顶全分支重判。
        if (self._battle_wait_active
                or self._frame_in_battle_window(screen)):
            self._settle.battle_ts = self._battle_ts

            def _on_battle_wait(ok: bool, res: Any) -> None:
                # op 内已见结算屏 → 关战斗窗口(watch 恢复);白名单命中/终局/bail 都清标志,
                # bail 帧交未知画面兜底链,裁决权留外循环。
                if self._settle.saw_settlement:
                    self._battle_ts = None
                self._battle_wait_active = False
                log.info('[cw-loop] 战斗等待返回(success=%s status=%s)→ 交回顶层分发'
                         '(下轮全分支重判)', ok,
                         getattr(res, 'status', '') or '')

            # settle 注入/窗口关/标志清除 = 战斗宽限守卫域,留外循环回调
            return self._dispatch_screen_op(
                self._battle_wait, journal_name='战斗等待',
                frame_tag='flow_battle_wait', wait=1.0, on_result=_on_battle_wait)
        # 前进按钮(简报等)分支居序尾(身份/战斗窗/备战全 miss 才轮到)= 未知帧末位兜底;
        # lcs 0.8 收紧为「确为下一步」,防含同词形的未知/过渡帧被盲点击。
        if self.round_by_ocr(screen, '下一步', lcs_percent=0.8).is_success:
            return self._dispatch_screen_op(
                CwScreenNextButton(self.ctx), journal_name='前进按钮',
                frame_tag='flow_next_button', wait=1.5)

        return self._handle_unknown_fallback()

    # ===== B4:终局喂分配器(影子期:只记后验不改选分支;分级奖励+adherence) =====
    def _allocator_update(self, outcome: MatchOutcome) -> None:
        """终局 update:分支 = 终局 target_comp 名(adherence 近似 1;开局分支双列待 v1)。"""
        if self._allocator is None or self.ctx.cw_match is None:
            return
        try:
            arm_obj = getattr(strategy_state_of(self.ctx.cw_match.session), 'target_comp', None)
            comp_name = getattr(arm_obj, 'name', '') if arm_obj is not None else ''
            # 分支表键 = plaza carry 角色名,update 侧拿的是阵容名:必须经
            # cw_run_allocator.arm_key_of 换算,否则恒 no-op。
            arm_id = ''
            if comp_name:
                from sr_od.application.currency_war.kernel.cw_comps import get_comp
                from sr_od.application.currency_war.kernel.cw_run_allocator import (
                    arm_key_of,
                )
                _c = get_comp(comp_name)
                arm_id = arm_key_of(_c) if _c is not None else ''
            if not arm_id or arm_id not in self._allocator.arms:
                return
            reward = self._allocator.reward_graded(
                outcome.won, outcome.final_plane, rounds=outcome.final_round)
            self._allocator.update(arm_id, reward, adherence=1.0)
            log.info('[cw-alloc] 终局 update: arm=%s won=%s plane=%s reward=%.2f → mean=%.3f',
                     arm_id, outcome.won, outcome.final_plane, reward,
                     self._allocator.arms[arm_id].mean)
        except Exception as e:   # noqa: BLE001  影子期失败安全
            log.info(f'[cw-alloc] update 失败(跳过): {e}')

    def _frame_in_battle_window(self, screen) -> bool:
        """帧识别标志:当前帧是否战斗/结算窗口画面(CwScreenBattleWait 第二入口),
        覆盖中断恢复的对局 / relaunch 残留结算屏(战斗标志未置位但画面已在窗口)。
        识别标志集只收战斗/结算独有信号;简报「下一步」不列——与终局链共享词形,误激活 = 白跑一窗口。
        """
        return (
            self.round_by_find_area(screen, '货币战争-结算', '按钮-继续挑战',
                                    crop_first=False).is_success
            or self.round_by_find_area(screen, '货币战争-结算-终局', '标识-挑战结束',
                                       crop_first=False).is_success
            or self.round_by_find_area(screen, '货币战争-结算', '标识-数据统计',
                                       crop_first=False).is_success
            # 点击空白加速:lcs 0.8 拒「点击空白处继续」互串(4/6≈0.67 过
            # 默认阈值),容忍 1 字误读(5/6≈0.83)
            or self.round_by_ocr(screen, '点击空白加速',
                                 lcs_percent=0.8).is_success
            # 总伤害:3 字词 lcs 0.8 全等语义,拒他屏「伤害」词形误命中
            # (误入代价 = 白点空白/白跑一窗)
            or self.round_by_ocr(screen, '总伤害', lcs_percent=0.8).is_success
            or self.round_by_ocr(screen, '前往结算', lcs_percent=0.9).is_success
            or self.round_by_ocr(screen, '返回货币战争', lcs_percent=0.9).is_success
        )

    def _handle_unknown_fallback(self) -> OperationRoundResult:
        """loop 尾未知画面常驻安全网(兜一切未知,非临时钩子):每轮 1s 重试,
        连续 UNKNOWN_FAIL_THRESHOLD 轮未识别 → round_fail 交框架失败收尾。
        """
        if getattr(self, '_unknown_last_iter', -1) == self._iter - 1:
            self._unknown_streak = getattr(self, '_unknown_streak', 0) + 1
        else:
            self._unknown_streak = 1
        self._unknown_last_iter = self._iter
        if self._unknown_streak >= CwLoop.UNKNOWN_FAIL_THRESHOLD:
            log.warning('[cw!] [loop] 连续%d帧未识别画面(1s 重试耗尽)→ '
                        'round_fail 交框架失败待建档 iter=%s',
                        self._unknown_streak, self._iter)
            return self.round_fail(
                status=f'连续{self._unknown_streak}帧未识别画面,重试耗尽待建档')
        # 画面被任何分支接走 → 本方法不再被调,streak 计数自然复位。
        return self.round_retry(wait=CwLoop.UNKNOWN_RETRY_WAIT_S)


# ===== B4:跨局分配器进程级单例 + 终局 update =====
_ALLOCATOR = None          # 进程级(后验跨局累积;server 不重启跨局延续)


def _get_or_init_allocator(ctx: SrContext):
    """惰性建分配器(失败安全:建不出来 → None,update no-op)。plaza 份额先验。"""
    global _ALLOCATOR
    if _ALLOCATOR is not None:
        return _ALLOCATOR
    try:
        from sr_od.application.currency_war.kernel.cw_run_allocator import (
            ThompsonAllocator,
        )
        clusters = ctx.currency_war_service.plaza_carry_clusters
        total = sum(max(c.n_posts, 0) for c in clusters) or 1
        share = {c.carry: c.n_posts / total for c in clusters if c.n_posts >= 15}
        _ALLOCATOR = ThompsonAllocator.from_plaza(share)
    except Exception as e:   # noqa: BLE001  影子期失败安全
        log.info(f'[cw-alloc] 分配器初始化失败(禁用): {e}')
        _ALLOCATOR = None
    return _ALLOCATOR

