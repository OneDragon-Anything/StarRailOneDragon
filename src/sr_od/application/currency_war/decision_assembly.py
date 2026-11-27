"""货币战争 决策装配边界·生产装配接入点(app 层)。

生产装配接入点两处 = bot 应用的构造函数(``currency_war_app`` 的
``CurrencyWarApp.__init__``)与手动局的开局原语
(``operations/tools/cw_match_context_begin.py`` 的 ``CwMatchContextBegin``),
调的是同一个函数 :func:`install_match_telemetry`:遥测出口钩子、
:func:`install_obs_ports`(decision 层 obs 读口注入、kernel 侧合成特效帧态门注入、
GameState 缺陷台账 sink 的落盘实现(实现住本模块,
kernel 零像素触达;缺省关 = 不落盘),以及策略遥测 sink 接通
(DecisionRecord 落 recorder 根 strategy/ 目录;缺省未装配 = 零写))、状态流水
装配、观察事件板的供给函数,和「现在的对局容器是不是手动局的」读取函数。

为何在 app:本模块 import prep_actions/obs 执行面词汇,且被
cw_screen_prep(备战环)消费——两侧都在 app 层,装配边界归 app 是分包矩阵
(DESIGN 分包 §3.2,app 依一切)的自然落位。
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.context.sr_context import SrContext


def install_match_telemetry(ctx: SrContext) -> None:
    """对局遥测的生产装配(幂等;bot 应用的构造函数与手动局的开局原语都调它)。

    装的是进程级的模块变量,所以每处接入都要调:只在 bot 应用的构造函数里装
    的话,手动局在一个刚重启、还没跑过 bot 的进程里打,它们是空的——合成特效窗
    的判定恒为「不在窗内」(特效动画期间的备战席与场上阵容读数会被写进状态
    容器)、对账差异行只留在内存不落盘、观察冲突的证据行不进对局记录。

    按序装五样:

    1. 遥测出口钩子(``kernel/cw_telemetry_exit``):给各处「当前运行记录号」
       (观察冲突证据行的归属键);
    2. :func:`install_obs_ports`:obs 读口等四件(见该函数说明);
    3. 状态流水装配(``kernel/cw_state_journal``):重入时先把旧实例的缓冲
       落盘、再建新实例,并跑一次滚动清理;
    4. 观察事件板的供给函数:按 ``ctx.cw_match`` 找到当前状态容器(观察冲突
       证据行的宿主;没装 = 证据行不进对局记录);
    5. 「现在的对局容器是不是手动局的」读取函数(经
       ``kernel/cw_game_state.set_match_is_manual_provider`` 注入):读
       「``ctx.cw_match`` 在,且它的 ``manual`` 为真」。

    真失配停机钩子不在这里装:它是 bot 应用的构造函数自己装的;MCP 这条路上的
    真失配永不停机,手动局之后由 bot 接管打的那一局,bot 的应用构造函数会装。
    """
    from sr_od.application.currency_war.kernel import cw_telemetry_exit
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
        set_match_is_manual_provider,
    )
    from sr_od.application.currency_war.kernel.cw_state_journal import (
        install_state_telemetry,
    )
    from sr_od.application.currency_war.telemetry import state

    cw_telemetry_exit.install_exit_hooks(run_id_provider=state.current_run_id)
    install_obs_ports()
    install_state_telemetry(run_id_provider=state.current_run_id)

    def _obs_event_board():
        _sess = getattr(getattr(ctx, 'cw_match', None), 'session', None)
        return game_state_of(_sess) if _sess is not None else None

    cw_telemetry_exit.set_obs_event_board_provider(_obs_event_board)

    def _match_is_manual() -> bool:
        return bool(getattr(getattr(ctx, 'cw_match', None), 'manual', False))

    set_match_is_manual_provider(_match_is_manual)


# ------------------------------------------------------- obs 读口注入

def install_obs_ports() -> None:
    """装配点接通 decision 层的 obs 读口(生产装配经 :func:`install_match_telemetry`
    接通,接入点两处 = ``CurrencyWarApp.__init__`` 与手动局开局原语
    ``CwMatchContextBegin``)。

    分包依赖矩阵禁 decision→obs 直依:决策核只持注入槽
    (``cw_strategy._RESET_PHASE_ROUND_CACHE``),本函数从 obs 层取实现注入。
    未接通(缺省关)= 新局弃置残留状态容器时跳过 obs 模块级缓存清理——
    session 全量重建承担状态隔离,仅 last-known-good 观测缓存延用旧值。

    同点接通 kernel 侧合成特效帧态门(``cw_reconcile`` 注入槽,分包矩阵禁
    kernel→obs 直依;缺省关 = 门放行走既有连续 2 次确认防抖主干)。

    (「期望态保留证据 sink」expected_reconcile.jsonl 不再装配——两态制
    已废除,覆盖点 diff 对账随条目表拆除,无 diff 行可落盘。)
    """
    from sr_od.application.currency_war.kernel.cw_reconcile import (
        set_merge_effect_gate,
    )
    from sr_od.application.currency_war.obs.cw_identity_obs import (
        is_merge_effect_frame,
    )
    from sr_od.application.currency_war.obs.cw_observation import (
        reset_phase_round_cache,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        set_decision_sink,
        set_obs_reset_hook,
    )
    set_obs_reset_hook(reset_phase_round_cache)
    set_merge_effect_gate(is_merge_effect_frame)

    # 策略遥测生产装配接入点(obs 读口同位接通,capture-store §4):决策信封
    # 经 wrapper 装配槽落 recorder 根 strategy/ 目录(run_id 补齐与局外
    # 零写判断都在 sink);缺省未装配 = 零写,本点缺接即纯单测零副作用。
    from sr_od.application.currency_war.telemetry.strategy_telemetry import (
        strategy_telemetry_sink,
    )
    set_decision_sink(strategy_telemetry_sink)

    # 缺陷台账生产装配接入点:GameState 观察覆盖
    # logic 值失配行(kernel/cw_game_state._emit_defect,槽缺省关)
    # 经 sink 落 gs_defect.jsonl(与 expected_reconcile.jsonl 同目录同追加
    # 形态);缺省关 = 只缓冲不落盘,测试零真实 IO。
    from sr_od.application.currency_war.kernel.cw_game_state import (
        set_defect_sink,
    )
    set_defect_sink(_gs_defect_sink_for_test(_reconcile_dir()))


def _reconcile_dir() -> Path:
    """gs_defect.jsonl 目录(项目根锚定绝对路径;P4R4 缺陷②:
    旧相对路径依赖 server cwd,cwd 漂移进程把追加写去别处 = 主文件
    「零新增」假截断)。"""
    from one_dragon.utils.file_utils import get_project_root
    return (get_project_root() / '.debug' / 'temp' / 'currency_war')


def _gs_defect_sink_for_test(base_dir: Path):
    """GameState 缺陷台账 sink 工厂(形态同 expected_reconcile sink;
    单一文件 = gs_defect.jsonl,逐行 JSON,失败静默)。"""
    import json

    def _sink(row: dict) -> None:
        try:
            p = Path(base_dir) / 'gs_defect.jsonl'
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
        except Exception:  # noqa: BLE001  保留证据 best-effort
            pass

    return _sink

