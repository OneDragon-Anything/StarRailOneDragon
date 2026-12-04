"""统一 state 状态流水落盘(无条件常开,无开关):流程侧唯一落盘流 ``state/journal.jsonl``,每次 state 写入一行,行 = 改了什么 + 渠道签名 + 版本 id + **写入后完整 state 快照**——行行自足,查询直接读行。
落盘形态:内存追加 + 规范化序列化,磁盘批量 flush(缓冲满阈值落盘)——同步关键路径零逐行 open/write;崩溃丢失窗 = 未 flush 尾部,该窗内时点无行 = 诚实缺失,无补建机制。
写路径(字段写入/版本分配)不因本模块存在与否分支,行落盘以 sink 在场与 run_id 在场为准——缺实例(单元测试/工具环境)= 行不落,诚实缺失;局外写入拒绝(run_id 空 = 不写假行)。行的组装与版本分配在写入口(kernel/cw_game_state ``GameState._swap``)。
寿命契约(装配端):滚动清理以 **run 段**为整体单元(整段淘汰禁切半段),三道闸 = 实机段龄窗/非实机段龄窗/体积兜底窗;清理时点 = 装配前置(单进程写端未启动,零并发窗);活跃段(最新 run_id)永不清理;淘汰逐段写 manifest(``journal.retirement.jsonl``,journal 同目录)暴露。
本模块只管「行进了内存之后」的事(缓冲/序列化/落盘/装配/寿命)。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from one_dragon.utils.log_utils import log

# : 缺省批量 flush 阈值(行数;崩溃丢失窗上限 = 未 flush 的尾部行)。
DEFAULT_FLUSH_EVERY: int = 64

# : 实机形态 run_id 正则(实机段分型判据;telemetry/state.start_run 铸造口径 ``run_%Y%m%d_%H%M%S``)。
# : 各消费方各自持字面量(kernel 禁依 telemetry,哨兵是跨仓独立脚本),一致性由测试钉住。
REAL_RUN_ID_RE: re.Pattern[str] = re.compile(r'^run_[0-9]{8}_[0-9]{6}$')

# : journal 段保留窗(天;只对实机段,跨期语料窗,30 天 = 跨月对照语料窗的保守值)。
JOURNAL_RETENTION_DAYS: int = 30

# : 非实机段保留窗(天;sim 批 fake_/sim_ 段与 harness 段)。
# : 全消费面均不采信非实机段,保留只为批后隔日复查判读,3 天保守足额。
JOURNAL_NONLIVE_RETENTION_DAYS: int = 3

# : 现役账面体积兜底上界(字节):天窗清完后仍超 → 从最老段继续淘汰(不分型,实机段也在淘汰序内),
# : 直到 ≤ 上限或只剩不可清段(活跃段/无 ts 段);整段淘汰禁切半段。容量失控可击穿实机段 30 天窗(正常积累下承诺成立,容量约束优先)。
# : 取值依据:非实机段正常积累 ~60MB/日,压测日单段可达 ~145MB,192MB ≈ 一个压测段 + 余量;被清段经 manifest 逐段暴露保考古。
JOURNAL_MAX_BYTES: int = 192 * 1024 * 1024

# : 段淘汰 manifest 文件名(journal 同目录;逐段一行 archived_out,判读者 state_ref 钉解析失败时辨「清理 vs 丢数据」)。
RETIREMENT_MANIFEST_NAME: str = 'journal.retirement.jsonl'

#: manifest 行 ``reason`` 键值域(哪道闸清的;判读考古辨归因)。
RETIRE_REASONS: dict[str, str] = {
    'age_real': '实机段超跨期语料窗',
    'age_non_real': '非实机段超短窗',
    'size_budget': '体积兜底窗容量回收',
}


class StateJournal:
    """状态流水单文件追加器(内存缓冲 + 批量 flush):缓冲满 :attr:`flush_every` 行自动落盘;:meth:`append` 接收写入口组装好的完整行 dict(自足快照行);局外行(run_id 空)写入口已拒,此处再门一道(防御性);全链 best-effort,落盘失败不毒化业务流(log.warning 留痕)。
    """

    def __init__(self, path: Path | str, *, flush_every: int = DEFAULT_FLUSH_EVERY) -> None:
        self._path = Path(path)
        self._flush_every = max(int(flush_every), 1)
        self._buffer: list[dict] = []

    @property
    def path(self) -> Path:
        """落盘文件路径。"""
        return self._path

    @property
    def rows(self) -> list[dict]:
        """当前内存缓冲的行(测试/诊断读口;已 flush 的行不在此列)。"""
        return list(self._buffer)

    def append(self, row: dict[str, Any]) -> None:
        """追加一行(完整自足行 dict;局外行拒写)。"""
        if not str(row.get('run_id', '') or ''):
            return   # 局外写入拒绝(写入口已门,防御性再门)
        self._buffer.append(row)
        if len(self._buffer) >= self._flush_every:
            self.flush()

    def flush(self) -> int:
        """把缓冲行批量落盘(追加 JSONL;返回本次落盘行数)。"""
        if not self._buffer:
            return 0
        pending = self._buffer
        self._buffer = []
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open('a', encoding='utf-8') as f:
                for row in pending:
                    f.write(json.dumps(row, ensure_ascii=False) + '\n')
            return len(pending)
        except Exception as e:  # noqa: BLE001  记录层 best-effort
            log.warning('[cw!][state-journal] flush 失败(丢 %d 行,业务流不受阻): %s',
                        len(pending), e)
            return 0

    def close(self) -> int:
        """收束 flush(局终/复位时点;丢失窗上界收敛到本时点)。"""
        return self.flush()


def enforce_journal_retention(journal_path: Path | str, *,
                              now: datetime | None = None,
                              retention_days: int = JOURNAL_RETENTION_DAYS,
                              nonlive_retention_days: int = JOURNAL_NONLIVE_RETENTION_DAYS,
                              max_bytes: int = JOURNAL_MAX_BYTES,
                              ) -> dict[str, Any]:
    """run 段粒度滚动清理(装配前置时点调,单进程写端未启动,零并发窗)。清理单元 = run 段整体(行内 run_id 归属,禁切半段);**活跃段(最新段)永不清理**,无 ts 段不判龄不清理(宁保留不误删);坏行/无 ts 行/无 run_id 行原样保留(禁把半行当合法行删)。
    三道闸按序判定(测试可传参覆写常量):①实机段龄窗 ``retention_days``(只覆盖 :data:`REAL_RUN_ID_RE` 实机形态段);②非实机段龄窗 ``nonlive_retention_days``(sim/harness 段短窗);③体积兜底窗 ``max_bytes``(前两道清完后仍超 → 按段末时间从最老段继续淘汰,不分型)。
    被淘汰段逐段写 manifest(``journal.retirement.jsonl``,journal 同目录)——钉解析失败时查 manifest 辨「清理 vs 丢数据」,reason 辨哪道闸;文件重写 = 临时文件 + ``os.replace`` 原子改名;返回 ``{'checked', 'retired', 'rows_dropped', 'segments', 'reasons'}``(``reasons`` = 本趟实际淘汰归因,与 ``retired`` 同生死,失败路径恒空)。
    """
    path = Path(journal_path)
    summary: dict[str, Any] = {'checked': 0, 'retired': [],
                               'rows_dropped': 0,
                               'segments': [], 'reasons': {}}
    if not path.exists():
        return summary
    # epoch 归一基准:naive 串按本地时区解释(生产写端写本地 naive ISO 串),aware 串自带时区正确转,两端同走 epoch 比较。
    now_epoch = (now or datetime.now()).timestamp()
    rows: list[dict[str, Any]] = []
    with path.open('r', encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                rows.append(line)   # 坏行原样保留(宽容契约,清理面不判定)
                continue
            rows.append(parsed if isinstance(parsed, dict) else parsed)
    # 段账:run_id → 行下标集 + 段内最大 ts + 段字节量(体积窗判据;行字节含换行,与逐行读出的文件内容一致)。
    seg_rows: dict[str, list[int]] = {}
    seg_last_ts: dict[str, str] = {}
    seg_bytes: dict[str, int] = {}
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        rid = str(row.get('run_id') or '')
        if not rid:
            continue
        seg_rows.setdefault(rid, []).append(i)
        ts = str(row.get('ts') or '')
        if ts and ts > seg_last_ts.get(rid, ''):
            seg_last_ts[rid] = ts
        seg_bytes[rid] = seg_bytes.get(rid, 0) + len(json.dumps(
            row, ensure_ascii=False)) + 1
    summary['checked'] = len(seg_rows)
    summary['segments'] = list(seg_rows)   # 段名册(首现序;联动跟随者判共享/孤儿)
    if not seg_rows:
        return summary
    # 活跃段 = 段末行 ts 最大的段(流内行序 = 版本序,段末行最新)
    active_seg = max(seg_rows, key=lambda r: (seg_last_ts.get(r, ''), r))
    cutoff = now_epoch - retention_days * 86400.0
    cutoff_nonlive = now_epoch - nonlive_retention_days * 86400.0

    def _ts_epoch(rid: str) -> float | None:
        ts = seg_last_ts.get(rid, '')
        if not ts:
            return None   # 无 ts 段不可判龄,不清理(宁保留不误删)
        try:
            return datetime.fromisoformat(ts).timestamp()
        except ValueError:
            return None

    # 闸①②分型天窗:实机段按跨期语料窗,非实机段按短窗
    retire_reason: dict[str, str] = {}
    for rid in seg_rows:
        if rid == active_seg:
            continue
        age = _ts_epoch(rid)
        if age is None:
            continue
        if REAL_RUN_ID_RE.match(rid):
            if age <= cutoff:
                retire_reason[rid] = 'age_real'
        elif age <= cutoff_nonlive:
            retire_reason[rid] = 'age_non_real'
    # 闸③体积兜底窗:天窗清完后按段末时间从最老段继续淘汰(不分型)
    keep_bytes = sum(seg_bytes.values()) - sum(
        seg_bytes.get(rid, 0) for rid in retire_reason)
    if keep_bytes > max_bytes:
        for rid in sorted(seg_rows, key=lambda r: (seg_last_ts.get(r, ''), r)):
            if keep_bytes <= max_bytes:
                break
            if rid == active_seg or rid in retire_reason:
                continue
            if _ts_epoch(rid) is None:
                continue   # 无 ts 段不清理(宁保留不误删)
            retire_reason[rid] = 'size_budget'
            keep_bytes -= seg_bytes.get(rid, 0)
    retired_ids = list(retire_reason)
    if not retired_ids:
        return summary
    retired_idx: set[int] = set()
    for rid in retired_ids:
        retired_idx.update(seg_rows[rid])
    # manifest 暴露(逐段一行;追加,历次淘汰记录累积)
    manifest_path = path.parent / RETIREMENT_MANIFEST_NAME
    retired_at = datetime.fromtimestamp(now_epoch).isoformat(timespec='seconds')
    try:
        with manifest_path.open('a', encoding='utf-8') as mf:
            for rid in retired_ids:
                idxs = seg_rows[rid]
                ts_list = sorted(str(rows[i].get('ts') or '')
                                 for i in idxs if isinstance(rows[i], dict))
                mf.write(json.dumps({
                    'run_id': rid, 'archived_out': True,
                    'reason': retire_reason[rid],
                    'rows': len(idxs),
                    'first_ts': ts_list[0] if ts_list else '',
                    'last_ts': ts_list[-1] if ts_list else '',
                    'retired_at': retired_at,
                }, ensure_ascii=False) + '\n')
    except Exception as e:  # noqa: BLE001  暴露失败 = 放弃本轮清理(宁不删
        # 不可发生「删了没记账」——manifest 是段存续的唯一判别面)
        log.warning('[cw!][state-journal] 淘汰 manifest 写入失败(本轮不清理): %s', e)
        return summary
    # 原子重写(保留行 = 非淘汰段行 + 原样保留的坏行)
    keep = [row for i, row in enumerate(rows) if i not in retired_idx]
    summary['retired'] = retired_ids
    summary['rows_dropped'] = len(retired_idx)
    summary['reasons'] = dict(retire_reason)   # 与 retired 同生死(见返回契约)
    tmp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent),
                                        suffix='.jsonl.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            for row in keep:
                if isinstance(row, str):
                    f.write(row + '\n')
                else:
                    f.write(json.dumps(row, ensure_ascii=False) + '\n')
        # Windows 上读端(哨兵尾读/判读 CLI)持共享读短句柄时 os.replace(MoveFileEx)报 WinError 5(共享冲突):
        # 读端读完即关,0.5s 退避重试即可过;耗尽则顺延下一轮装配重试。
        last_err: Exception | None = None
        for _ in range(3):
            try:
                os.replace(tmp_name, path)
                last_err = None
                break
            except OSError as e:
                last_err = e
                time.sleep(0.5)
        if last_err is not None:
            raise last_err
    except Exception as e:  # noqa: BLE001  重写失败不阻塞装配(原文件未损,
        # 下一轮装配重试即可;manifest 已记账,判别面仍一致——记录了的段可能尚在,
        # 消费方以文件实况为准(manifest 只增不改)。失败清除 tmp 残留,防占盘。
        log.warning('[cw!][state-journal] journal 重写失败(段清理顺延): %s', e)
        if tmp_name is not None:
            Path(tmp_name).unlink(missing_ok=True)   # 失败 tmp 残留即占盘
        summary['retired'] = []
        summary['rows_dropped'] = 0
        summary['reasons'] = {}   # 与 retired 同生死:行仍在账,禁联动跟随淘汰
        return summary
    by_reason: dict[str, list[str]] = {}
    for rid in retired_ids:
        by_reason.setdefault(retire_reason[rid], []).append(rid)
    log.info('[cw][state-journal] 寿命契约清理:淘汰 %d 段 %d 行'
             '(清后 ~%.1fMB/上限 %dMB): %s',
             len(retired_ids), summary['rows_dropped'],
             keep_bytes / 1048576.0, max_bytes // 1048576,
             '; '.join(f'{reason}={ids}' for reason, ids in by_reason.items()))
    return summary


#: 进程内单槽(装配口;缺省 None = 无落盘实例——写路径照常,仅行不落)。
_ACTIVE_JOURNAL: StateJournal | None = None


def state_journal_instance() -> StateJournal | None:
    """现役流水实例(无实例 = None)。"""
    return _ACTIVE_JOURNAL


def default_journal_path() -> Path:
    """生产缺省落盘路径(``<live 根>/state/journal.jsonl``)。
    单独成函数 = 测试隔离缝:conftest autouse 把本口重定向到 tmp 根,兜底装配在测试进程里永远落 tmp,零真实账面写入。
    """
    from sr_od.application.currency_war.kernel.cw_observe import LIVE_DIR
    return LIVE_DIR / 'state' / 'journal.jsonl'


def install_state_telemetry(path: Path | str | None = None, *,
                            flush_every: int = DEFAULT_FLUSH_EVERY,
                            run_id_provider: Callable[[], str] | None = None) -> StateJournal:
    """装配状态流水(幂等:重入先复位再装,防双槽叠加);生产经 ``decision_assembly.install_match_telemetry`` 无条件调用。
    path = 流水落盘路径,None = 生产缺省 ``<live 根>/state/journal.jsonl``;run_id_provider = run 归属读取函数(必传;kernel 禁依 telemetry,依赖倒置经本参数注入),None = 行全视为局外拒写(装配只启半,生产勿用)。
    装配 = StateJournal 实例 + 注册为 GameState 写入口的行外送钩子与 run 归属供给槽;写路径不因本槽分支,sink 缺席 = 行不落。
    """
    global _ACTIVE_JOURNAL
    reset_state_telemetry()
    if path is None:
        path = default_journal_path()
    # 寿命契约清理(装配端):写端未启动的零并发窗,每次生产装配触发一次段粒度滚动清理;失败不阻塞装配。
    try:
        enforce_journal_retention(path)
    except Exception as e:  # noqa: BLE001  装配主路径不受清理面故障波及
        log.warning('[cw!][state-journal] 段清理失败(不阻塞装配): %s', e)
    journal = StateJournal(path, flush_every=flush_every)

    from sr_od.application.currency_war.kernel.cw_game_state import (
        set_run_id_provider,
        set_state_journal_sink,
    )
    set_state_journal_sink(journal.append)
    if run_id_provider is not None:
        set_run_id_provider(run_id_provider)
    _ACTIVE_JOURNAL = journal
    log.info('[cw][state-journal] journal 装配(常开):path=%s flush_every=%d',
             journal.path, journal._flush_every)
    return journal


def ensure_journal_assembly(
        run_id_provider: Callable[[], str] | None) -> None:
    """流水装配兜底(幂等,已装配 = 零成本直过):绕过 app 直跑 op 的生产入口(MCP ``run_operation`` 直调 CwLoop)没有显式装配接通,sink 缺席会让整局行静默不落——由本口兜底。
    生产调用方 = kernel/cw_game_state :func:`game_state_of` 局状态容器单例建立路径;仍走 :func:`install_state_telemetry` 同一显式装配口(幂等)。
    「未装配即自动装真实现」只允许发生在生产进程——测试侧由 conftest autouse 把 :func:`default_journal_path` 重定向到 tmp 根,兜底装配永远落 tmp。
    """
    if _ACTIVE_JOURNAL is not None:
        return
    install_state_telemetry(run_id_provider=run_id_provider)


def flush_pending() -> int:
    """现役流水缓冲批量落盘(返回本次落盘行数;无实例 = 0)。
    消费方 = run 收束单点(telemetry.state.close_run):批量 flush 阈值之间收束时,局终行与段尾行还在内存缓冲,收束后紧随的档案装配读盘会漏行;收束时点落盘把崩溃丢失窗上界收敛到收束后残段。
    """
    journal = _ACTIVE_JOURNAL
    return journal.flush() if journal is not None else 0


def reset_state_telemetry() -> None:
    """复位流水实例(收束 flush + 摘钩子与 run 归属供给槽;测试 teardown 与重装前调)。
    槽 = 进程级全局,残留会把后续局的流水行带进旧句柄,收束成单点防残留;生产重装经 install 的幂等口,本函数亦为其前置。
    """
    global _ACTIVE_JOURNAL
    journal = _ACTIVE_JOURNAL
    if journal is not None:
        journal.close()
        _ACTIVE_JOURNAL = None
    from sr_od.application.currency_war.kernel.cw_game_state import (
        set_run_id_provider,
        set_state_journal_sink,
    )
    set_state_journal_sink(None)
    set_run_id_provider(None)
