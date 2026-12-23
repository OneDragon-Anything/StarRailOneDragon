"""telemetry 模块级可变单例态簇:全部模块级可变单例(run_id/recorder/失配告警 handler)的唯一拥有者。
其他模块一律以 ``state.X`` 属性访问读取,赋值只发生在本模块内;
import 绑定快照会读到过期值。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.utils import log_utils

if TYPE_CHECKING:
    # 防模块级 import 环:recorder/hooks 段依赖本模块,反向只允许函数内延迟 import。
    from sr_od.application.currency_war.telemetry.recorder import TelemetryRecorder


log = log_utils.log

# ===== 模块级单例 + run_id 跟踪 =====
# telemetry 是横切关注点,用模块级 recorder + current_run_id;run_id 铸造单点 = ensure_run_started,
# 铸造先于状态容器第一行写入;开局原语每调一次先弃置再新建,新建即铸新段。enabled 默认 True。
_RECORDER: TelemetryRecorder | None = None

_CURRENT_RUN_ID: str = ""

_CURRENT_DIFFICULTY: str = ""

# 铸造时点的对局身份 token(= StrategySession)。ensure_run_started 用 is 比较判当前 open run
# 是否属于这个物理对局(不用 id,规避对象复活后 id 复用);None = 尚未铸造,或铸造时容器缺席。
_RUN_SESSION: object | None = None


# ===== 落盘根装配槽(缺省 None = 生产缺省根;测试 harness 显式接指假局档案根)=====
# 换根即重建单例:recorder 单例按根隔离,半途换根复用旧实例会把上一根的累积写进新根。
_REPLAY_DIR_OVERRIDE: Path | None = None


def set_recorder_replay_dir(path: Path | None) -> None:
    """接通/复位 recorder 落盘根装配槽。

    ``path=None`` = 复位生产缺省(DEFAULT_REPLAY_DIR);已构造的 recorder
    单例随之丢弃,下次 :func:`get_recorder` 按新根惰性重建。测试 teardown
    必调复位——模块槽是进程全局,残留会把后续测试的遥测写进假局根。
    """
    global _REPLAY_DIR_OVERRIDE, _RECORDER
    _REPLAY_DIR_OVERRIDE = Path(path) if path is not None else None
    _RECORDER = None


def get_recorder() -> TelemetryRecorder:
    """模块级 recorder 单例(默认 enabled,写 .debug/currency_war/telemetry/live/)。
    落盘根 = :func:`set_recorder_replay_dir` 接通的槽值,槽为 None 时走生产缺省根;
    槽只改根,不改 enabled 等其余构造面。
    """
    global _RECORDER
    if _RECORDER is None:
        from sr_od.application.currency_war.telemetry import recorder as _rec_mod
        if _REPLAY_DIR_OVERRIDE is not None:
            _RECORDER = _rec_mod.TelemetryRecorder(enabled=True,
                                                   replay_dir=_REPLAY_DIR_OVERRIDE)
        else:
            _RECORDER = _rec_mod.TelemetryRecorder(enabled=True)
    return _RECORDER


def start_run(difficulty: str = "") -> str:
    """开始一次 run:生成 run_id(时间戳)。返回 run_id。
    生产铸造统一经 :func:`ensure_run_started`;直调本函数仅存在于测试。
    """
    global _CURRENT_RUN_ID, _CURRENT_DIFFICULTY, _RUN_CLOSED
    _CURRENT_RUN_ID = datetime.now().strftime('run_%Y%m%d_%H%M%S')
    _CURRENT_DIFFICULTY = difficulty
    _RUN_CLOSED = False
    # 构建指纹随局落日志:局后判读把本局行为对到「哪个构建的进程」。
    try:
        from sr_od.backend.build_info import get_build_fingerprint
        log.info('[cw][build] run=%s 构建指纹=%s', _CURRENT_RUN_ID,
                 get_build_fingerprint())
    except Exception as e:   # noqa: BLE001  观测件,失败不阻塞开局
        log.warning('[cw][build] 构建指纹读取失败(不阻塞): %s', e)
    return _CURRENT_RUN_ID


def ensure_run_started(owner: object, difficulty: str) -> str:
    """幂等开局:写任何本局遥测行前确保有归属本局的 open run,返回 open run_id(同一物理对局一段一 id)。
    铸新条件:_CURRENT_RUN_ID 空 / _RUN_CLOSED(上局已收尾) / _RUN_SESSION 不是本局 session token(防悬空 run 混入新局行)。
    owner 传 CurrencyWarMatch 取其 session,传 session 本身原样,None = 容器缺席的预铸。
    """
    global _RUN_SESSION
    token = getattr(owner, 'session', None)
    if token is None:
        token = owner
    if (not _CURRENT_RUN_ID) or _RUN_CLOSED or (_RUN_SESSION is not token):
        run_id = start_run(difficulty)
        _RUN_SESSION = token
        return run_id
    return _CURRENT_RUN_ID


def current_run_id() -> str:
    return _CURRENT_RUN_ID


def reset_run_state() -> None:
    """run 态簇的测试复位正规入口:清 _CURRENT_RUN_ID/_RUN_SESSION/_RUN_CLOSED
    /_CURRENT_DIFFICULTY 四件。只属于测试 teardown,禁入任何生产调用链;
    _RECORDER 与落盘根槽不复位,各有各自正规入口(:func:`set_recorder_replay_dir`)。
    """
    global _CURRENT_RUN_ID, _RUN_SESSION, _RUN_CLOSED
    global _CURRENT_DIFFICULTY
    _CURRENT_RUN_ID = ''
    _RUN_SESSION = None
    _RUN_CLOSED = False
    _CURRENT_DIFFICULTY = ''


#: run 关闭位:局终收尾后、下一局 start_run 前,_CURRENT_RUN_ID 指向已收尾的局,
#: ensure_run_started 据此在下一局铸造新段。
_RUN_CLOSED: bool = False


def close_run(result: str = "", plane_reached: int = 0,
              rounds_survived: int = 0, final_hp: int = 0,
              notes: str = "") -> None:
    """run 收尾位(局终调;零落盘):置 run 关闭位,此后 ensure_run_started 为下一局铸新段。
    形参保留只为调用点传值面不变,值只进日志不进任何流;局终元数据走 journal match_final 行。
    收尾前先 flush 流水缓冲(kernel.cw_state_journal.flush_pending),否则缓冲中的行未落盘、紧随的档案装配读盘会漏行。
    """
    global _RUN_CLOSED
    if not _CURRENT_RUN_ID:
        return
    try:
        from sr_od.application.currency_war.kernel.cw_state_journal import (
            flush_pending,
        )
        flush_pending()
    except Exception as e:  # noqa: BLE001  观测件,失败不阻塞收尾
        log.warning('[cw][telemetry] 收尾流水落盘失败(不阻塞): %s', e)
    _RUN_CLOSED = True
    log.info('[cw][telemetry] run 收尾:%s p%s-r%s hp=%s (%s)',
             result or '-', plane_reached, rounds_survived, final_hp,
             notes or '-')


def close_open_run(result: str, notes: str) -> bool:
    """给开了还没收尾的当前运行记录收尾,返回是否收尾了。开新段前必调:
    close_run 会把内存缓冲里的流水行落盘,不先收尾,上一段的缓冲行在新段开后补不回来。
    没有运行记录或已收尾 = 什么都不做返回 False,重复调用安全。
    """
    if not _CURRENT_RUN_ID or _RUN_CLOSED:
        return False
    close_run(result=result, notes=notes)
    return True


def run_closed() -> bool:
    """当前运行记录是否已经收尾(只读;没有运行记录 = 假)。
    已收尾(True)时不能提示再调开局原语——会建出只有种子行的空段。
    """
    return bool(_CURRENT_RUN_ID) and _RUN_CLOSED
