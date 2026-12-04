"""统一 state 账本(journal.jsonl)的判读读面,判读 CLI query 唯一读入口。
机制与行模型权威说明见 skills/sr-od-dev-currency-war/references/journal.md。
行型两种:row='write'(状态写入行)/ row='obs_event'(观察事件行,零状态变更)。
宽容读取:核心字段 = v/ts/run_id/row/sig/state;细节字段缺位不炸,取值口
回退行内快照或显式缺失形态;坏行/半行逐行跳过并计数,字节层 errors='replace' 解码。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# : 新账相对 replay 根的路径(布局根常量在 kernel/cw_observe;写端缺省落点 kernel/cw_state_journal)。
JOURNAL_REL: str = 'state/journal.jsonl'

#: 行型 1 的 row 值(状态写入行)。
ROW_WRITE: str = 'write'

#: 行型 2 的 row 值(观察事件行,零状态变更)。
ROW_OBS_EVENT: str = 'obs_event'


def journal_path(replay_dir: Path | str) -> Path:
    """replay 根 → 新账文件路径(单一路径拼装点,切片物化/CLI 共用)。"""
    return Path(replay_dir) / JOURNAL_REL


# ============================================================ 宽容读取


@dataclass(frozen=True)
class JournalReadStats:
    """宽容读取的逐层跳过计数:bad_json_lines = JSON 解析失败行;
    non_dict_lines = JSON 合法但非对象行;byte_repair_lines = 含 U+FFFD 的
    字节层替换修复行(该行仍走 JSON 判定,坏则同时计入 bad_json_lines)。
    """

    bad_json_lines: int = 0
    non_dict_lines: int = 0
    byte_repair_lines: int = 0

    @property
    def total_skipped(self) -> int:
        """被跳过的行总数(JSON 层两层之和;修复后照读的行不在内)。"""
        return self.bad_json_lines + self.non_dict_lines


def read_journal_stats(
        replay_dir: Path | str) -> tuple[list[dict[str, Any]], JournalReadStats]:
    """读新账 → (行 dict 列表, 宽容读取计数),宽容读的统一入口。
    不走 query.read_jsonl:那边遇坏行直接抛,新账按设计就有合法截断尾
    (批量 flush 崩溃丢失窗),读面必须容忍并计数;字节层 errors='replace' 解码。
    """
    p = journal_path(replay_dir)
    if not p.exists():
        return [], JournalReadStats()
    out: list[dict[str, Any]] = []
    bad = non_dict = repaired = 0
    with p.open('r', encoding='utf-8', errors='replace') as f:
        for line in f:
            if '\ufffd' in line:
                repaired += 1
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            if isinstance(row, dict):
                out.append(row)
            else:
                non_dict += 1
    return out, JournalReadStats(bad_json_lines=bad, non_dict_lines=non_dict,
                                 byte_repair_lines=repaired)


def read_journal(replay_dir: Path | str) -> list[dict[str, Any]]:
    """读新账 → 行 dict 列表(宽容:文件缺 = [];坏行/非 dict 行跳过)。
    read_journal_stats 的丢计数包装;要坏行计数走 read_journal_stats。
    """
    rows, _ = read_journal_stats(replay_dir)
    return rows


def rows_of(rows: list[dict[str, Any]], run_id: str = '') -> list[dict[str, Any]]:
    """按 run_id 过滤(空 = 不过滤,跨段聚合;行序保持文件序 = 版本序)。"""
    if not run_id:
        return list(rows)
    return [r for r in rows if r.get('run_id') == run_id]


def journal_runs(rows: list[dict[str, Any]]) -> list[str]:
    """首现序 run 列表(新账没有 runs.jsonl 摘要流,run 清单 = 行扫描)。"""
    ids: list[str] = []
    seen: set[str] = set()
    for r in rows:
        rid = str(r.get('run_id') or '')
        if rid and rid not in seen:
            seen.add(rid)
            ids.append(rid)
    return ids


def row_v(row: dict[str, Any]) -> int | None:
    """版本 id(核心字段;缺失/非整数 = None,不猜)。"""
    v = row.get('v')
    return v if isinstance(v, int) else None


def row_ts(row: dict[str, Any]) -> str:
    """行时间戳(核心字段;缺失回空串)。"""
    return str(row.get('ts') or '')


def row_kind(row: dict[str, Any]) -> str:
    """行型('write'/'obs_event';缺失/未知 = 空串)。"""
    return str(row.get('row') or '')


def row_sig(row: dict[str, Any]) -> dict[str, Any]:
    """渠道签名(核心字段;缺位 = 空 dict——签名恒写入必填,
    缺位只在旧期历史行/手工构造出现,读面不设门槛)。"""
    sig = row.get('sig')
    return sig if isinstance(sig, dict) else {}


def state_values(row: dict[str, Any]) -> dict[str, Any]:
    """行内快照的 values 面(核心字段;state 缺失/畸形 = 空 dict)。"""
    st = row.get('state')
    if isinstance(st, dict) and isinstance(st.get('values'), dict):
        return st['values']
    return {}


def field_value(row: dict[str, Any], name: str) -> tuple[bool, Any]:
    """字段现值读取:优先行内快照 values[name];快照缺时回退 write 行的
    after;两处皆缺 = (False, None)。快照优先是因为 obs_event 行无 after
    键且其 field 指观察对象,统一走快照可免行型分支。
    """
    vals = state_values(row)
    if name in vals:
        return True, vals[name]
    if str(row.get('field') or '') == name and 'after' in row:
        return True, row['after']
    return False, None


def node_key_of(row: dict[str, Any]) -> tuple[int, int] | None:
    """(plane, round_num) 节点键(宽容):读快照 values['node']——NodeKey
    序列化形态 {plane, round_num, kind};缺/畸形 = None(不猜)。"""
    node = state_values(row).get('node')
    if not isinstance(node, dict):
        return None
    try:
        return int(node['plane']), int(node['round_num'])
    except (KeyError, TypeError, ValueError):
        return None


def round_state_snapshots(
        rows: list[dict[str, Any]], run_id: str = '') -> dict[
        tuple[str, int, int], dict[str, Any]]:
    """按 (run_id, plane, round_num) 取每轮最后一次写入的行内 state 快照。
    轮键读快照 values['node'],无 node 的行(引导窗)不入结果;
    同轮多行取文件序最后一行(= 版本序最新)。"""
    out: dict[tuple[str, int, int], dict[str, Any]] = {}
    for row in rows_of(rows, run_id):
        st = row.get('state')
        if not isinstance(st, dict):
            continue
        node = state_values(row).get('node')
        if not isinstance(node, dict):
            continue
        try:
            key = (str(row.get('run_id') or ''),
                   int(node['plane']), int(node['round_num']))
        except (KeyError, TypeError, ValueError):
            continue
        out[key] = st
    return out


# ============================================================ 视图族
# 视图族约定:输入 = 行列表(纯函数),返回 list[str] 判读行,与 query.py 视图同构。


def _v_s(row: dict[str, Any]) -> str:
    v = row_v(row)
    return str(v) if v is not None else '?'


def _actor_s(row: dict[str, Any]) -> str:
    actor = row_sig(row).get('actor')
    return str(actor) if actor else '-'


def _int_or_none(v: Any) -> int | None:
    """快照值 → int(bool 不是数;None/畸形 = None)。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v)


def _value_chain(rows: list[dict[str, Any]], run_id: str,
                 name: str) -> list[str]:
    """单字段值链(行间差分,零重放):逐行读快照值,只显「变化行」;
    跨 run 段界链重开(跨段 Δ 是两局账,混算 = 判读毒化)。"""
    out = [f'[{name} 链] run={run_id or "(全部段)"} '
           f'(来源={JOURNAL_REL} 行间差分;只列变化行)']
    prev: int | None = None
    prev_run: str | None = None
    seen = 0
    for r in rows_of(rows, run_id):
        rid = str(r.get('run_id') or '')
        if prev_run is not None and rid != prev_run:
            prev = None
        prev_run = rid
        ok, val = field_value(r, name)
        cur = _int_or_none(val) if ok else None
        if cur is None:
            continue
        seen += 1
        if prev is None:
            out.append(f'  v={_v_s(r)} {row_ts(r)} {name}={cur} (首值)')
        elif cur != prev:
            out.append(f'  v={_v_s(r)} {row_ts(r)} {name} {prev}→{cur}'
                       f' (Δ{cur - prev:+d}) field={r.get("field") or "-"}'
                       f' actor={_actor_s(r)}')
        prev = cur
    if seen == 0:
        out.append(f'  (无 {name} 读数行——字段未写入或行被裁剪)')
    return out


def view_gold(rows: list[dict[str, Any]], run_id: str = '') -> list[str]:
    """金账:gold 字段值链(行间差分,只列变化行)。"""
    return _value_chain(rows, run_id, 'gold')


def view_hp(rows: list[dict[str, Any]], run_id: str = '') -> list[str]:
    """hp 链(同上;写入闸语义下快照 hp 均为真读值,备帧假值防线在写端)。"""
    return _value_chain(rows, run_id, 'hp')


def view_rounds(rows: list[dict[str, Any]], run_id: str = '') -> list[str]:
    """逐轮表:按行内快照 node 键分段,段内 hp/gold 取该段首末快照读数;
    尚无 node 读数的开局链段标「未定节点段」,不猜节点身份。"""
    out = [f'[逐轮表] run={run_id or "(全部段)"} '
           f'(来源={JOURNAL_REL} 按节点分段;段内 hp/gold=首→末快照)']
    segs: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    cur_key: tuple[int, int] | None | str = 'unset'
    for r in rows_of(rows, run_id):
        key = node_key_of(r)
        if key != cur_key or cur is None:
            cur = {'key': key, 'n': 0, 'first_ts': row_ts(r), 'last_ts': '',
                   'hp_first': None, 'hp_last': None,
                   'gold_first': None, 'gold_last': None, 'kinds': set()}
            segs.append(cur)
            cur_key = key
        cur['n'] += 1
        cur['last_ts'] = row_ts(r)
        vals = state_values(r)
        node = vals.get('node')
        if isinstance(node, dict) and node.get('kind'):
            cur['kinds'].add(str(node['kind']))
        for name in ('hp', 'gold'):
            v = _int_or_none(vals.get(name))
            if v is not None:
                fk, lk = f'{name}_first', f'{name}_last'
                if cur[fk] is None:
                    cur[fk] = v
                cur[lk] = v
    if not segs:
        out.append('  (无行)')
        return out
    for s in segs:
        key = s['key']
        seg_id = (f'P{key[0]}r{key[1]}' if key is not None
                  else 'P?r?(未定节点段·开局链)')
        kind_s = ('/'.join(sorted(s['kinds'])) if s['kinds'] else '?')
        hp_s = _pair_s(s['hp_first'], s['hp_last'])
        gold_s = _pair_s(s['gold_first'], s['gold_last'])
        ts_s = f"{s['first_ts']}→{s['last_ts']}" if s['last_ts'] else s['first_ts']
        out.append(f'  {seg_id} kind={kind_s} | 行={s["n"]} | {ts_s}'
                   f' | hp {hp_s} | gold {gold_s}')
    return out


def _pair_s(first: int | None, last: int | None) -> str:
    """首末读数显示(缺失 = ?;首末同值只显示一个)。"""
    f_s = str(first) if first is not None else '?'
    l_s = str(last) if last is not None else '?'
    return f_s if first == last else f'{f_s}→{l_s}'


def view_events(rows: list[dict[str, Any]], run_id: str = '') -> list[str]:
    """观察事件行暴露(行型 2;obs_conflicts 并入后的证据面在账内直读)。"""
    out = [f'[obs_event] run={run_id or "(全部段)"} (行型 2,零状态变更证据)']
    evs = [r for r in rows_of(rows, run_id) if row_kind(r) == ROW_OBS_EVENT]
    if not evs:
        out.append('  (无 obs_event 行)')
        return out
    for r in evs:
        observed = ('(缺)' if 'observed' not in r
                    else json.dumps(r.get('observed'), ensure_ascii=False))
        out.append(f'  v={_v_s(r)} {row_ts(r)} event={r.get("event") or "?"}'
                   f' field={r.get("field") or "?"} observed={observed}'
                   f' verdict={r.get("verdict") or "-"}'
                   f' actor={_actor_s(r)}')
    return out


def view_snapshot(rows: list[dict[str, Any]], run_id: str = '') -> list[str]:
    """末行快照摘要(局内最新账面;行行自足,最末行即当前 state)。"""
    seg = rows_of(rows, run_id)
    out = [f'[快照] run={run_id or "(全部段)"} (最末行内嵌 state)']
    if not seg:
        out.append('  (无行)')
        return out
    last = seg[-1]
    vals = state_values(last)
    node = vals.get('node')
    node_s = (f"P{node.get('plane')}r{node.get('round_num')}({node.get('kind')})"
              if isinstance(node, dict) else '?')

    def _n(field: str) -> str:
        v = vals.get(field)
        return str(len(v)) if isinstance(v, list) else '?'

    bench = vals.get('bench')
    bench_n = ('?' if not isinstance(bench, dict)
               else str(sum(1 for s in (bench.get('slots') or [])
                            if isinstance(s, dict) and s.get('kind') == 'unit')))
    xp = vals.get('xp')
    xp_s = (f'{xp[0]}/{xp[1]}' if isinstance(xp, (list, tuple)) and len(xp) == 2
            else '?')
    effects = vals.get('effects')
    eff_n = str(len(effects)) if isinstance(effects, list) else '?'
    st = last.get('state')
    pend = (st.get('pending_expected') if isinstance(st, dict) else None)
    pend_n = str(len(pend)) if isinstance(pend, list) else '?'
    out.append(f'  v={_v_s(last)} {row_ts(last)} '
               f"hp={vals.get('hp', '?')} gold={vals.get('gold', '?')}"
               f" level={vals.get('level', '?')} xp={xp_s}"
               f" node={node_s}")
    deployed = vals.get('deployed')
    if isinstance(deployed, dict):
        front_n = sum(1 for u in (deployed.get('front_slots') or [])
                      if u is not None)
        back_n = sum(1 for u in (deployed.get('back_slots') or [])
                     if u is not None)
    elif isinstance(vals.get('front_row'), list) \
            or isinstance(vals.get('back_row'), list):
        # 旧档回退:schema 1 行域两键之前的 journal 走 front_row/back_row 计数,
        # 历史判读不降级为 '?'。
        front_n = sum(1 for u in (vals.get('front_row') or [])
                      if u is not None)
        back_n = sum(1 for u in (vals.get('back_row') or [])
                     if u is not None)
    else:
        front_n = back_n = '?'
    out.append(f'  front={front_n} back={back_n}'
               f' bench={bench_n} equips={_n("equips")}'
               f' effects={eff_n} pending_expected={pend_n}')
    return out


# ============================================================ 局终行读取视图

def match_final_rows(rows: list[dict[str, Any]],
                     run_id: str = '') -> list[dict[str, Any]]:
    """局终行清单:判据 = write 行 ∧ field=MATCH_FINAL_FIELD(kernel 常量),行序 = 版本序。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        MATCH_FINAL_FIELD,
    )
    return [r for r in rows_of(rows, run_id)
            if row_kind(r) == ROW_WRITE
            and str(r.get('field') or '') == MATCH_FINAL_FIELD]


def view_match_final(rows: list[dict[str, Any]], run_id: str = '') -> list[str]:
    """局终行视图:一行 = 一段的终局载荷(final_type/终局快照/段级时长/补写位)。
    无局终行 = 「段未收尾」与「旧产物无账本」不可分,行缺位本身即判读事实。
    """
    out = [f'[局终行] run={run_id or "(全部段)"} '
           f'(局终域 match_final;一段一行,恢复局跨段多行)']
    finals = match_final_rows(rows, run_id)
    if not finals:
        out.append('  (无局终行——段未收尾或旧产物无账本)')
        return out
    for r in finals:
        after = r.get('after') if isinstance(r.get('after'), dict) else {}
        dur = after.get('duration_s')
        dur_s = f'{float(dur):.0f}s' if isinstance(dur, (int, float)) else '?'
        bf = '补写' if after.get('backfilled') else '-'
        # 版本两戳:runs 停用后是策略版本戳的唯一在档载体,判读 CLI 直接可见,
        # 免翻 jsonl 载荷;旧产物无戳显 '?'。
        commit = after.get('code_commit') or '?'
        reg_fp = after.get('registry_fingerprint') or '?'
        out.append(
            f'  v={_v_s(r)} {row_ts(r)} type={after.get("final_type") or "?"}'
            f' plane={after.get("plane", "?")} round={after.get("round_num", "?")}'
            f' hp={after.get("hp", "?")} 时长={dur_s} {bf}'
            f' commit={commit} reg={reg_fp}'
            f' note={r.get("note") or "-"} actor={_actor_s(r)}')
    return out
