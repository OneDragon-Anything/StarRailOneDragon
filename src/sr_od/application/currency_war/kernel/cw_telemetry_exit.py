"""货币战争 telemetry 上行出口钩子位(kernel):kernel/obs/decision 三桶对 telemetry 的全部上行出口收敛为本模块的钩子位,三桶零直依 telemetry。
- run_id 归属键:``current_run_id`` provider(冲突行/结算行/影子文件名的局归属);obs_event 并入制 provider:``obs_event_board``(观察冲突证据归宿 = 统一 state 账本行型 2;GameState 单例供给由装配段注入,kernel 禁自寻会话)。
- 观察冲突证据行的现役归宿 = journal obs_event 行(经 ``obs_event_board`` 供给的账本写点,见 kernel/cw_observe 汇点)。
- 生产装配接入点两处 = bot 应用的构造函数 ``CurrencyWarApp.__init__`` 与手动局的开局原语 ``CwMatchContextBegin``,都经 ``decision_assembly.install_match_telemetry`` 调 :func:`install_exit_hooks`(幂等)注入 run_id provider。
- 缺省(未注入)= run_id 返空串;测试需要真实归属键时显式调 :func:`install_exit_hooks`(或 monkeypatch 本模块槽位)。
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

# ===== 钩子槽(注入式; None=缺省关) =====

_run_id_provider: Callable[[], str] | None = None
_obs_event_board_provider: Callable[[], Any] | None = None


def install_exit_hooks(*, run_id_provider: Callable[[], str]) -> None:
    """注入出口实现(显式逐槽,幂等;生产调用方 = ``decision_assembly.install_match_telemetry``,接入点两处 = bot 应用的构造函数与手动局的开局原语)。"""
    global _run_id_provider
    _run_id_provider = run_id_provider


# ===== 出口访问器(缺省 no-op / 空串) =====

def current_run_id() -> str:
    """run_id 归属键(空串=局外/未注入;消费端按真值判断,不写假键)。"""
    provider = _run_id_provider
    return provider() if provider is not None else ''


def set_obs_event_board_provider(fn: Callable[[], Any] | None) -> None:
    """注入/清除 obs_event 并入制 GameState 供给槽(生产装配经 ``decision_assembly.install_match_telemetry`` 显式接通;None = 缺省关,观察冲突证据不进账本)。"""
    global _obs_event_board_provider
    _obs_event_board_provider = fn


def obs_event_board() -> Any:
    """现役 GameState 单例供给(未注入/无会话 = None,调用方据此跳过)。"""
    fn = _obs_event_board_provider
    if fn is None:
        return None
    try:
        return fn()
    except Exception:  # noqa: BLE001  供给 best-effort,不毒化观察链
        return None


def record_exogenous(round_num: int, kind: str, detail: str = '',
                     state: Any = None,
                     choice: dict[str, Any] | None = None) -> None:
    """旧 exogenous 流出口,恒 no-op 桩:调用方(kernel/cw_anchor.py 观测登记机制)仍 import 本符号,保留以免断在飞调用,零旧流产出。"""
    return
