"""按局存档:终局旁路把一局装配成单局档案,只读 live 流根的 jsonl、写
telemetry/matches,对运行时零侵入(触发点失败不阻塞局终收尾)。触发双路:
局终钩子调 assemble_pending、CLI --game 离线补装配;旧数据不回填,首次装配
落水位线。game_id = 首段 run_id 时间戳派生;段首帧非 (p1,r1) = 续局,继承
上一段所在局。档案与 index 均 tmp 写入 + os.replace 原子改名,读者不会读到半截 JSON。
档案生命周期(装配流程/清理规则/摘要缓存/台账)的正本说明:
docs/develop/sr_od/application/currency_war/telemetry/match-archive.md。
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from one_dragon.utils import log_utils
from sr_od.application.currency_war.kernel.cw_exec_state import (
    DEPLOYED_FRONT_CAPACITY,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    MATCH_FINAL_FIELD,
)
from sr_od.application.currency_war.kernel.cw_observe import (
    LIVE_DIR,
    MATCHES_ROOT,
)
from sr_od.application.currency_war.telemetry.journal_query import (
    JOURNAL_REL,
    ROW_WRITE,
    node_key_of,
    read_journal_stats,
    row_kind,
)
from sr_od.application.currency_war.telemetry.query import (
    HP_CONF_TRUSTED,
    _outcome_hp_trusted,
    read_jsonl,
)
from sr_od.application.currency_war.telemetry.schema import (
    terminal_state_summary,
)

log = log_utils.log

#: 档案 schema 版本(字段变更时递增;消费端按版本分支)。升版后果:装配扫描会把
#: 版本更低的存量档案按 stale_schema 清掉记台账(源流还在的局 assemble --game
#: 补装);存量档案内嵌的 op_journal 切片重装配会整批摘除,升版前必须先导出归档。
SCHEMA_VERSION: int = 12

#: 档案目录名(telemetry/matches;生产布局见 matches_dir)
MATCHES_DIRNAME: str = 'matches'

#: 水位线文件名(旧数据不回填的记账基准)
_WATERMARK_NAME: str = '.watermark.json'

#: 清理台账文件名:被本机制删掉的档案逐份一行(追加写)
_RETIREMENT_LEDGER_NAME: str = 'archive.retirement.jsonl'

#: 摘要缓存文件名(只是缓存,删掉最多让下一次扫描多解析一遍)
_SUMMARY_CACHE_NAME: str = '.summary_cache.json'

#: 摘要缓存格式版本
_SUMMARY_CACHE_VERSION: int = 1

#: 残留临时文件的清理时限(小时)
_TMP_LEFTOVER_MAX_AGE_HOURS: float = 1.0


#: 入切片的 jsonl 流(按 run_id 过滤);单键 = 统一 state 新账,文件缺 = 空切片。
_SLICE_FILES: tuple[str, ...] = (
    'state/journal.jsonl',
)

#: 派生列输入消费的旧流文件,v12 切片契约外——切片缺键回源流按段补读
#: (语义见 _load_derived_inputs);journal 新账键恒在切片内,不入本集。
_DERIVED_INPUT_FILES: tuple[str, ...] = (
    'decisions.jsonl', 'outcomes.jsonl', 'shop_snapshots.jsonl',
    'exogenous.jsonl', 'invest_cards.jsonl',
)

#: journal 段归局的 run_id 实机形态;journal 单文件多写者,sim/测试段
#: (fake_/sim_ 前缀与 harness 短 id)不采信,只采实机形态段。
_JOURNAL_RUN_ID_RE = re.compile(r'^run_[0-9]{8}_[0-9]{6}$')

#: 终局结果的完结值域;非此值(如 'stopped')= abandoned(口径:
#: 中断局也装配,标 abandoned 供判读分型)
_TERMINAL_RESULTS: frozenset[str] = frozenset({'win', 'loss'})


def matches_dir(replay_dir: Path | str) -> Path:
    """档案目录:生产 live 流根 → 兄弟目录 telemetry/matches;其余目录
    (测试合成流/sim 批目录)保持子目录语义 <replay_dir>/matches。"""
    rd = Path(replay_dir)
    if rd == LIVE_DIR:
        return MATCHES_ROOT
    return rd / MATCHES_DIRNAME


def game_id_from_run(run_id: str) -> str:
    """run_id(``run_YYYYMMDD_HHMMSS``)→ game_id(``g_YYYYMMDD_HHMMSS``)。

    非标准 run_id 原样加 ``g_`` 前缀兜底(容错,不抛)。
    """
    ts = run_id[len('run_'):] if run_id.startswith('run_') else run_id
    return f'g_{ts}'


def _row_ts(r: dict[str, Any]) -> str:
    """行时间戳统一读取(排序键;缺失回空串保序)。"""
    return str(r.get('ts') or '')


def _settlement_gap(dec_rows: list[dict[str, Any]],
                    outcome_rows: list[dict[str, Any]],
                    run_id: str,
                    summary: dict[str, Any] | None) -> dict[str, Any]:
    """零结算段自标识:有决策帧但无战斗结算行的段返回非空 dict,否则空 dict
    = 键缺省。段摘要 rounds_survived 取自收尾时点、可带非零冻结值,本字段在场
    即「零结算是事实而非丢数据」。收尾终局行不算结算行,计入会让本标识失效。
    """
    has_decisions = any(r.get('run_id') == run_id for r in dec_rows)
    if not has_decisions:
        return {}
    if any(r.get('run_id') == run_id
           and r.get('source') != 'terminal_closure'
           for r in outcome_rows):
        return {}
    n_dec = sum(1 for r in dec_rows if r.get('run_id') == run_id)
    return {'settlement_gap': {'decision_frames': n_dec,
                               'claimed_rounds_survived':
                                   (summary or {}).get('rounds_survived')}}


# ===== 局终行识别(局终域 match_final)=====


def extract_match_final_rows(
        journal_rows: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """从统一 state 账本行识别局终行:row=='write' ∧ field=='match_final' ∧ run_id
    非空。返回 {run_id: 行},同 run_id 多行取 v 最大行;空 dict = 无局终行
    (段未收尾/旧产物无账本)。
    """
    out: dict[str, dict[str, Any]] = {}
    for r in journal_rows or []:
        if row_kind(r) != ROW_WRITE:
            continue
        if str(r.get('field') or '') != MATCH_FINAL_FIELD:
            continue
        rid = str(r.get('run_id') or '')
        if not rid:
            continue
        cur = out.get(rid)
        if cur is None or (r.get('v') or 0) >= (cur.get('v') or 0):
            out[rid] = r
    return out


def match_final_view(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """局终行 → 档案视图(载荷 + 归属;None 透传)。final = MatchFinal 序列化
    形态(final_type/at_version/终局快照/duration_s/backfilled)。"""
    if row is None:
        return None
    after = row.get('after')
    return {
        'run_id': row.get('run_id'),
        'v': row.get('v'),
        'ts': row.get('ts') or '',
        'note': str(row.get('note') or ''),
        'final': after if isinstance(after, dict) else {},
    }


def _first_frame_key(rows: list[dict[str, Any]], run_id: str) -> tuple[int, int] | None:
    """段首帧的 (plane, round_num)(decisions 优先,outcomes 兜底)。

    判「续局」的依据:一局正常从 (p1,r1) 起;server 重启续打的段首帧
    落在局中某轮 → 该段是上一局的延续。
    """
    best: tuple[int, int] | None = None
    best_ts = ''
    for src in (rows, ):   # 单遍:decisions/outcomes 已由调用方合并传入
        for r in src:
            if r.get('run_id') != run_id:
                continue
            try:
                k = (int(r.get('plane') or 1), int(r.get('round_num') or 0))
            except (TypeError, ValueError):
                continue
            ts = _row_ts(r)
            if best is None or k < best or (k == best and ts < best_ts):
                best, best_ts = k, ts
    return best


def assign_games(replay_dir: Path | str) -> list[dict[str, Any]]:
    """按局分组全量段 → 有序列表,元素 {game_id, segments, start_ts, end_ts}。
    分组判据:段首帧 = (p1,r1) → 新局,否则续局并入上一局;孤立续局(上一局
    不在库)自成一体。段按段首 ts 时序插位,缺 ts 段保持补尾,同 ts 按 run_id 字典序。
    """
    outcomes = read_jsonl(Path(replay_dir) / 'outcomes.jsonl')
    decisions = read_jsonl(Path(replay_dir) / 'decisions.jsonl')
    runs = read_jsonl(Path(replay_dir) / 'runs.jsonl')
    # journal 新账段 = 唯一活账,只采实机形态段(见 _JOURNAL_RUN_ID_RE 注)
    jrows, _jstats = read_journal_stats(replay_dir)
    j_seg_order = [rid for rid in _journal_run_order(jrows)
                   if _JOURNAL_RUN_ID_RE.match(rid)]
    j_first_ts: dict[str, str] = {}
    j_first_frame: dict[str, tuple[int, int] | None] = {}
    for rid in j_seg_order:
        seg_rows = [r for r in jrows if r.get('run_id') == rid]
        ts_list = sorted(_row_ts(r) for r in seg_rows if _row_ts(r))
        j_first_ts[rid] = ts_list[0] if ts_list else ''
        j_first_frame[rid] = _journal_first_frame(seg_rows)
    # 段出现序骨架:outcomes 首现序
    seg_order: list[str] = []
    for o in outcomes:
        rid = o.get('run_id')
        if rid and (not seg_order or seg_order[-1] != rid) and rid not in seg_order:
            seg_order.append(rid)
    # 段首 ts 单遍账(run_id → 最小行 ts;跨 decisions/outcomes/journal,
    # 排序与插位共用;journal 段 ts 预先入账)
    _first_ts: dict[str, str] = dict(j_first_ts)
    for r in (*decisions, *outcomes):
        _rid = r.get('run_id')
        _ts = _row_ts(r)
        if not _rid or not _ts:
            continue
        _cur = _first_ts.get(_rid)
        if _cur is None or _ts < _cur:
            _first_ts[_rid] = _ts
    known = set(seg_order)
    extra = sorted(({r for r in {d.get('run_id') for d in decisions}
                     if r and r not in known}
                    | {r for r in j_seg_order if r not in known}),
                   key=lambda r: (_first_ts.get(r, ''), r))
    for rid in extra:
        _rid_ts = _first_ts.get(rid, '')
        _pos = len(seg_order)
        if _rid_ts:
            for _i, _cur in enumerate(seg_order):
                _cur_ts = _first_ts.get(_cur, '')
                if _cur_ts and _rid_ts < _cur_ts:
                    _pos = _i
                    break
        seg_order.insert(_pos, rid)
    games: list[dict[str, Any]] = []
    for rid in seg_order:
        fk = (_first_frame_key(decisions, rid)
              or _first_frame_key(outcomes, rid)
              or j_first_frame.get(rid))
        is_continuation = (fk is not None and fk != (1, 1)) and bool(games)
        if is_continuation:
            games[-1]['segments'].append(rid)
        else:
            games.append({'game_id': game_id_from_run(rid), 'segments': [rid]})
    for g in games:
        segs = set(g['segments'])
        all_ts = sorted(_row_ts(r) for src in (decisions, outcomes, runs)
                        for r in src if r.get('run_id') in segs and _row_ts(r))
        # journal 段行 ts 并入起止窗(旧流停写后新局的段窗唯一来源)
        all_ts += [j_first_ts[rid] for rid in sorted(segs)
                   if j_first_ts.get(rid, '')]
        all_ts.sort()
        g['start_ts'] = all_ts[0] if all_ts else ''
        g['end_ts'] = all_ts[-1] if all_ts else ''
    return games


def _journal_run_order(jrows: list[dict[str, Any]]) -> list[str]:
    """journal 行流内的段首现序(段 = run_id 变化处开新段;保序去重)。"""
    order: list[str] = []
    for r in jrows:
        rid = r.get('run_id')
        if rid and rid not in order:
            order.append(rid)
    return order


def _journal_first_frame(seg_rows: list[dict[str, Any]],
                         ) -> tuple[int, int] | None:
    """journal 段首帧键(段内最早带节点派生的行的 node 键;与旧流首帧判据
    同型——(p1,r1) = 新局)。行 ts 升序取首;无节点行(纯 receipts/事件段)
    = None(判新局,保守——续局段恒带备战帧节点)。"""
    best: tuple[str, tuple[int, int]] | None = None
    for r in seg_rows:
        ts = _row_ts(r)
        if not ts:
            continue
        if best is not None and ts >= best[0]:
            continue
        key = node_key_of(r)
        if key is not None:
            best = (ts, key)
    return best[1] if best else None


def _load_slice(replay_dir: Path, segments: set[str]) -> dict[str, list[dict[str, Any]]]:
    """按段集合过滤各 jsonl 流(只读;文件缺 = 空列表)。state/journal 键走宽容读
    read_journal_stats:坏行逐行跳过 + 计数,非零才告警;其余键走严格 read_jsonl
    ——框架自写行,坏行 = 事故,静默跳过会藏事故。
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for name in _SLICE_FILES:
        if name == JOURNAL_REL:
            rows, stats = read_journal_stats(replay_dir)
            if stats.total_skipped or stats.byte_repair_lines:
                log.warning(
                    '[cw][archive] %s(根 %s)宽容读取:跳过坏行 %d'
                    '(JSON 层 %d + 非对象 %d),字节层替换修复 %d 行'
                    '(设计 §3.3 撕裂行契约:截断尾 = 崩溃丢失窗合法形态,'
                    '跳过不解析)', name, replay_dir, stats.total_skipped,
                    stats.bad_json_lines, stats.non_dict_lines,
                    stats.byte_repair_lines)
        else:
            rows = read_jsonl(replay_dir / name)
        out[name] = [r for r in rows if r.get('run_id') in segments]
    return out


def _load_derived_inputs(rd: Path, segments: set[str],
                         slice_rows: dict[str, list[dict[str, Any]]],
                         ) -> dict[str, list[dict[str, Any]]]:
    """派生列输入行集:v12 切片只有 state 新账单键,派生函数吃的旧流键不回源流,
    任何重装配都会把派生列全量清空。切片在档且非空的键原样透传,缺键回源流按
    段补读;源流已清 = 空列表。产物只作派生输入,不进档案 slices 载荷。
    """
    out = dict(slice_rows)
    refilled: list[str] = []
    for name in _DERIVED_INPUT_FILES:
        if out.get(name):
            continue
        out[name] = [r for r in read_jsonl(rd / name)
                     if r.get('run_id') in segments]
        if out[name]:
            refilled.append(name)
    if refilled:
        log.info('[cw][archive] 派生列输入切片缺键,回源流补读 %s'
                 '(重装配保真路径)', refilled)
    return out


def _best_decision_frame(dec_rows: list[dict[str, Any]],
                         key: tuple[int, int]) -> dict[str, Any] | None:
    """同轮取 actions 最多、并列取 ts 最晚的决策帧(档案装配自持一份,
    不与判读读面共享私有函数)。"""
    best: dict[str, Any] | None = None
    for d in dec_rows:
        try:
            k = (int(d.get('plane') or 0), int(d.get('round_num') or 0))
        except (TypeError, ValueError):
            continue
        if k != key:
            continue
        if (best is None
                or len(d.get('actions') or []) > len(best.get('actions') or [])
                or (len(d.get('actions') or []) == len(best.get('actions') or [])
                    and _row_ts(d) >= _row_ts(best))):
            # 同 ts 取流内后行(追加写序即时钟;前提 = decisions.jsonl 单调追加)
            best = d
    return best


def _latest_ts_frame(dec_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """全集取 ts 最晚一帧,零行 → None。ts 并列取流内后行(追加写序即时钟,
    前提 = decisions.jsonl 单调追加);键过滤版(同轮)由调用方先滤后传。
    """
    best: dict[str, Any] | None = None
    for d in dec_rows:
        if best is None or _row_ts(d) >= _row_ts(best):
            best = d
    return best


def _last_decision_frame(dec_rows: list[dict[str, Any]],
                         key: tuple[int, int]) -> dict[str, Any] | None:
    """同轮取 ts 最晚的决策迹帧(含执行步进帧)= 「执行后、战斗前」的终态帧
    (战斗不改板面);不用 _best_decision_frame——那选计划动作最全的决策时点,
    终态要的是执行后。ts 并列取流内后行,依赖 decisions.jsonl 单调追加。
    """
    rows: list[dict[str, Any]] = []
    for d in dec_rows:
        try:
            k = (int(d.get('plane') or 0), int(d.get('round_num') or 0))
        except (TypeError, ValueError):
            continue
        if k == key:
            rows.append(d)
    return _latest_ts_frame(rows)


def _terminal_closure(last_frame: dict[str, Any] | None) -> str | None:
    """终态收尾类型:末帧动作含 CwActionStartBattleParam = 'start_battle'
    (帧观察在全部备战动作执行后,terminal 可信);否则 'mid_prep'(异常出口,
    terminal 滞后一个动作须降权)。None = 无末帧(仅结算行轮)。
    """
    if last_frame is None:
        return None
    for a in last_frame.get('actions') or []:
        if isinstance(a, dict) and a.get('__type__') == 'CwActionStartBattleParam':
            return 'start_battle'
    return 'mid_prep'


def _hp_entry(dec_frame: dict[str, Any] | None,
              outcome: dict[str, Any] | None) -> dict[str, Any]:
    """逐轮 hp 真值链:结算屏 hp_after 优先,决策备帧兜底;两源皆缺 → hp=None、
    trusted=False。trusted 判据:settlement = hp_confidence ≥ 0.9;
    frame = hp_readable 且 state.hp_trusted 非 False(readable=False 是读失败沿用值)。
    """
    if outcome is not None and outcome.get('hp_after') is not None:
        conf = outcome.get('hp_confidence')
        return {'hp': outcome['hp_after'], 'source': 'settlement',
                'trusted': isinstance(conf, (int, float))
                and conf >= HP_CONF_TRUSTED}
    if dec_frame is not None and dec_frame.get('hp') is not None:
        st = dec_frame.get('state') or {}
        trusted = (dec_frame.get('hp_readable') is True
                   and st.get('hp_trusted') is not False)
        return {'hp': dec_frame['hp'], 'source': 'frame', 'trusted': trusted}
    return {'hp': None, 'source': 'none', 'trusted': False}


def _settlement_hp_usable(row: dict[str, Any]) -> bool:
    """结算行 hp 可否作步进链基准:合成行(synthetic_supply)一律退出——hp 是
    快照不是事件,按陈旧处理;其余走 _outcome_hp_trusted 可信门,OCR miss 兜底行
    不入链(伪值会毒化后续全部分支)。退出只及步进链,rounds 槽/query_hp 显示不变。
    """
    if row.get('source') == 'synthetic_supply':
        return False
    return _outcome_hp_trusted(row)


def _action_counts(actions: list[dict[str, Any]]) -> dict[str, int]:
    """序列化动作清单 → 类型计数(键 = __type__)。"""
    counts: dict[str, int] = {}
    for a in actions or []:
        if isinstance(a, dict) and a.get('__type__'):
            counts[a['__type__']] = counts.get(a['__type__'], 0) + 1
    return counts


def _evidence_links(replay_dir: Path, key: tuple[int, int]) -> list[str]:
    """buy_expect 保留证据 webp 按轮索引(cw_screen_prep 只在对账不一致时落盘,
    文件名 tag=p{plane}-r{round},落 live 流根;可选证据,缺 = 空列表)。"""
    tag = f'p{key[0]}-r{key[1]}_'
    base = Path(replay_dir)
    if not base.exists():
        return []
    return sorted(p.name for p in base.glob(f'buy_expect_{tag}*'))


def _segment_resume_frame(dec: list[dict[str, Any]],
                          outs: list[dict[str, Any]],
                          rid: str) -> dict[str, Any] | None:
    """段恢复帧单一源:该段最早 ts 决策迹帧;零决策帧段 → 最早结算行兜底
    (hp_after/hp_confidence 归一为帧 hp/hp_readable 口径)。对账列与段界重新
    校准两处消费必须同源,分叉则判读对不上。
    """
    rows = [d for d in dec if d.get('run_id') == rid]
    resume = min(rows, key=_row_ts) if rows else None
    if resume is None:
        o_rows = sorted((o for o in outs if o.get('run_id') == rid),
                        key=_row_ts)
        if o_rows:
            o = o_rows[0]
            conf = o.get('hp_confidence')
            resume = {'run_id': rid, 'plane': o.get('plane'),
                      'round_num': o.get('round_num'), 'ts': o.get('ts'),
                      'hp': o.get('hp_after'),
                      'hp_readable': (isinstance(conf, (int, float))
                                      and conf >= HP_CONF_TRUSTED)}
    return resume


def _resume_hp_anchorable(resume: dict[str, Any] | None) -> int | None:
    """恢复帧 hp 可否作重新校准基准:帧在 ∧ hp 非 None ∧ hp_readable 非 False
    才可校准,返回 int hp;不可校准 → None(游标维持跨段携带)。"""
    if resume is None:
        return None
    hp = resume.get('hp')
    if hp is None or resume.get('hp_readable') is False:
        return None
    try:
        return int(hp)
    except (TypeError, ValueError):
        return None


def _hp_pay_events(exo_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """顶层 hp_events 派生列:kind='hp_pay' 事件行(非结算血变,如血购支付)。
    行字段从 choice 载荷平铺(顶层 plane 恒 None,plane/round 在 choice 里);
    旧档案恒空列表——装配端救不回没写入的数据。"""
    out: list[dict[str, Any]] = []
    for r in exo_rows:
        if (r.get('kind') or '') != 'hp_pay':
            continue
        ch = r.get('choice') or {}
        out.append({'run_id': r.get('run_id'), 'ts': r.get('ts'),
                    'plane': ch.get('plane'), 'round': ch.get('round_num'),
                    'currency': ch.get('currency'),
                    'hp_delta': ch.get('hp_delta'), 'mode': ch.get('mode'),
                    'clicks': ch.get('clicks'), 'basis': ch.get('basis')})
    out.sort(key=_row_ts)   # 稳定:同秒保文件追加序
    return out


# ===== 离场事件派生列(v10;装配端纯读) =====


def _deployed_multiset(frame: dict[str, Any]) -> Counter | None:
    """帧 → 场上身份多重集 {(char_id, star): n};deployed 缺席/非列表 → None
    (身份不可知,差分跳过);空列表是合法帧(开局板空)。
    """
    dep = (frame.get('state') or {}).get('deployed')
    if not isinstance(dep, list):
        return None
    ms: Counter = Counter()
    for e in dep:
        if isinstance(e, dict) and e.get('char_id'):
            try:
                star = int(e.get('star') or 1)
            except (TypeError, ValueError):
                star = 1
            ms[(str(e['char_id']), star)] += 1
    return ms


def _sell_deployed_target_names(frame: dict[str, Any]) -> set[str]:
    """帧动作里 CwActionSellDeployedParam 的卖出目标名集合,按同帧 deployed 以
    (row='front'/'back', 排内 1 基槽号:前排 1-4/后排 1-9)解析;deployed 落盘
    是紧缩占用序,列表下标 ≠ 槽位。解析不出不入集合;CwActionSellBenchParam 不入。
    """
    names: set[str] = set()
    dep = (frame.get('state') or {}).get('deployed') or []
    for a in frame.get('actions') or []:
        if not isinstance(a, dict) or a.get('__type__') != 'CwActionSellDeployedParam':
            continue
        row = a.get('row')
        slot_no = a.get('slot')
        if row not in ('front', 'back'):
            continue
        max_slot = DEPLOYED_FRONT_CAPACITY if row == 'front' else 9
        if isinstance(slot_no, bool) or not isinstance(slot_no, int) \
                or not 1 <= slot_no <= max_slot:
            # 后排上界 = 布局上界 9(back_capacity_of 动态 6-9;取布局上界宽收,语义不变)
            continue
        for e in dep:
            if (isinstance(e, dict) and e.get('char_id')
                    and e.get('position_pref') == row
                    and e.get('slot') == slot_no):
                names.add(str(e['char_id']))
    return names


def _derive_departures(dec: list[dict[str, Any]],
                       segments: list[str]) -> list[dict[str, Any]]:
    """顶层 departures 派生列:段内相邻决策帧的 deployed 身份多重集差(战斗不改场上,差分即备战净效果;任一侧身份不可知整对跳过)。
    通道分键 = sell_recorded(帧动作解析命中)/ merge_promoted(同名更高星在场=买牌合成)/ unexplained(首义=换人卖出,感知纠噪也可能落入)。
    行按 ts 全局升序;末帧无后继,终局前最后一段备战窗的离场不可见。
    """
    out: list[dict[str, Any]] = []
    for rid in segments:
        frames = sorted((d for d in dec if d.get('run_id') == rid),
                        key=_row_ts)   # 稳定排序:同秒保文件追加序
        # strict=False:相邻对滑动窗口,两序列长度有意差一
        for fr_a, fr_b in zip(frames, frames[1:], strict=False):
            ms_a = _deployed_multiset(fr_a)
            ms_b = _deployed_multiset(fr_b)
            if ms_a is None or ms_b is None:
                continue   # 身份不可知帧对:宁缺勿造
            departed = ms_a - ms_b
            if not departed:
                continue
            arrived = ms_b - ms_a
            arr_names = sorted({name for (name, _s) in arrived})
            sell_names = _sell_deployed_target_names(fr_a)
            next_top_star: dict[str, int] = {}
            for (name, star) in ms_b:
                next_top_star[name] = max(next_top_star.get(name, 0), star)
            for (name, star), cnt in sorted(departed.items()):
                if name in sell_names:
                    channel = 'sell_recorded'
                elif next_top_star.get(name, 0) > star:
                    channel = 'merge_promoted'
                else:
                    channel = 'unexplained'
                out.append({
                    'run_id': rid, 'plane': fr_a.get('plane'),
                    'round': fr_a.get('round_num'), 'ts': _row_ts(fr_a),
                    'char': name, 'star': star, 'count': cnt,
                    'channel': channel, 'same_window_arrivals': arr_names})
    out.sort(key=_row_ts)
    return out


def _build_rounds(replay_dir: Path, slice_rows: dict[str, list[dict[str, Any]]],
                  segments: list[str] | None = None,
                  endgame_result: str = '',
                  ) -> tuple[list[dict[str, Any]], list[dict[str, Any]],
                             dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """装配逐轮表 + 败场节点列表,返回 (rounds, loss_nodes, boundaries, hp_pay_defects);逐轮表键 = (plane, round_num)。
    loss_nodes = 掉血结算行逐行一条目(战斗分支口径)∪ 终局兜底条目(hp_source='endgame_final',runs.final_hp 结构保证死亡真值)。
    旧不变量「loss_nodes 条目集 ≡ rounds.hp_delta<0 的轮」已解除,判读勿按旧直觉假设 loss_nodes ⊆ rounds 掉血轮。
    """
    dec = slice_rows.get('decisions.jsonl') or []
    outs = slice_rows.get('outcomes.jsonl') or []
    snaps = slice_rows.get('shop_snapshots.jsonl') or []
    keys: set[tuple[int, int]] = set()
    for r in dec + outs:
        try:
            keys.add((int(r.get('plane') or 1), int(r.get('round_num') or 0)))
        except (TypeError, ValueError):
            continue
    # 同轮多结算行全保留,按 ts 升序逐行 append,轮槽取末行([-1]);
    # append 必须留在本排序遍历内,步进链也天然得 ts 序
    outs_by_key: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for o in sorted(outs, key=_row_ts):
        try:
            outs_by_key.setdefault(
                (int(o.get('plane') or 1), int(o.get('round_num') or 0)),
                []).append(o)
        except (TypeError, ValueError):
            continue
    snap_by_key: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for s in snaps:
        try:
            snap_by_key.setdefault(
                (int(s.get('plane') or 1), int(s.get('round_num') or 0)), []).append(s)
        except (TypeError, ValueError):
            continue
    # 每轮决策迹帧计数;已知形态:非首补给轮恒 0(只有首补给 detour 一次性快照)
    dec_count: dict[tuple[int, int], int] = {}
    for d in dec:
        try:
            k = (int(d.get('plane') or 1), int(d.get('round_num') or 0))
        except (TypeError, ValueError):
            continue
        dec_count[k] = dec_count.get(k, 0) + 1
    # 续局段首 key(该段最早 ts 行的 (plane, round))→ 段 run_id;
    # per-key 循环到达该 key 即切换 rounds 链 hp 基准
    anchor_seg_by_key: dict[tuple[int, int], str] = {}
    if segments and len(segments) > 1:
        for rid in segments[1:]:
            seg_rows = [r for r in dec + outs if r.get('run_id') == rid]
            if not seg_rows:
                continue
            first = min(seg_rows, key=_row_ts)
            try:
                anchor_seg_by_key[(int(first.get('plane') or 1),
                                    int(first.get('round_num') or 0))] = rid
            except (TypeError, ValueError):
                continue
    resume_cache: dict[str, dict[str, Any] | None] = {}
    boundaries: dict[str, dict[str, Any]] = {}
    rounds: list[dict[str, Any]] = []
    prev_hp: int | None = None
    loss_nodes: list[dict[str, Any]] = []
    # 步进链物料:按 key 升序、key 内 ts 稳定收集,循环后与事件物料合并
    # 做全局 ts 稳定排序走行
    walk_items: list[dict[str, Any]] = []
    node_type_by_key: dict[tuple[int, int], str | None] = {}
    for key in sorted(keys):
        frame = _best_decision_frame(dec, key)
        # 同轮全帧动作合并(流内序):代表帧只承载字段展示,动作计数不能只看
        # 代表帧——并列取末帧可能让载体帧胜出,只看它会把该轮买/升/刷全计 0
        round_actions: list[dict[str, Any]] = []
        for d in dec:
            try:
                if (int(d.get('plane') or 1), int(d.get('round_num') or 0)) == key:
                    round_actions.extend(d.get('actions') or [])
            except (TypeError, ValueError):
                continue
        outs_k = outs_by_key.get(key) or []
        outcome = outs_k[-1] if outs_k else None
        st = (frame or {}).get('state') or {}
        hp_e = _hp_entry(frame, outcome)
        # 段界重新校准(rounds 链):到达续局段首 key → prev_hp 换为该段恢复帧 hp;
        # 恢复帧不可校准则不校准维持携带;重新校准差在走行段界处统一落账
        _aid = anchor_seg_by_key.get(key)
        if _aid is not None:
            if _aid not in resume_cache:
                resume_cache[_aid] = _segment_resume_frame(dec, outs, _aid)
            _rhp = _resume_hp_anchorable(resume_cache[_aid])
            if _rhp is not None:
                prev_hp = _rhp
        delta = None
        if hp_e['hp'] is not None and prev_hp is not None:
            delta = int(hp_e['hp']) - int(prev_hp)
        if hp_e['hp'] is not None:
            prev_hp = int(hp_e['hp'])
        # 该轮 decision_v2 决策帧的 dp_posture 标签集(载体帧是 str(dict) 形态天然不命中)
        dp_tags: list[str] = []
        for d in dec:
            try:
                if ((int(d.get('plane') or 0), int(d.get('round_num') or 0)) == key
                        and (d.get('strategy_id') or '') == 'decision_v2'
                        and isinstance(d.get('dp_posture'), str)
                        and d.get('dp_posture')):
                    dp_tags.append(d['dp_posture'])
            except (TypeError, ValueError):
                continue
        # b_t:同轮末帧时点值(无决策帧 → outcome 无此字段 → None)
        nt_out = (outcome or {}).get('node_type')
        nt_state = st.get('node_type')
        # 该轮最优决策帧的意向/打分/分解/姿态;全量决策帧仍在切片里,这里只提
        # 判读高频字段进逐轮表。None = 该轮无决策帧
        detail = None
        if frame is not None:
            detail = {'v3_intention': frame.get('v3_intention'),
                      'candidate_scores': frame.get('candidate_scores'),
                      'eval_breakdown': frame.get('eval_breakdown'),
                      'dp_posture': frame.get('dp_posture') or None,
                      'shop_rejects': frame.get('shop_rejects') or None}
        # 战后终态取帧:该轮最晚 ts 决策迹帧(执行后;口径见函数注)
        last_frame = _last_decision_frame(dec, key)
        _terminal = (terminal_state_summary(last_frame.get('state'))
                     if last_frame is not None else None)
        rounds.append({
            'plane': key[0], 'round': key[1],
            'node_type': nt_out or nt_state,
            'node_type_source': 'settlement' if nt_out else (
                'frame' if nt_state else 'none'),
            'hp': hp_e['hp'], 'hp_source': hp_e['source'],
            'hp_trusted': hp_e['trusted'], 'hp_delta': delta,
            'gold': (frame or {}).get('gold'),
            'gold_readable': (frame or {}).get('gold_readable'),
            'level': st.get('level'),
            'xp_progress': st.get('xp_progress'),
            'actions': round_actions,
            'action_counts': _action_counts(round_actions),
            'shop_snapshots': snap_by_key.get(key, []),
            'sess_p1_pair': (frame or {}).get('sess_p1_pair'),
            'dp_postures': sorted(set(dp_tags)),
            # b_t:同轮末帧时点值(form_score 的替代披露口径)
            # form_score 已停用:新帧无该键恒 None,旧行仍透传
            'b_t': (frame or {}).get('b_t'),
            'form_score': (frame or {}).get('form_score'),
            'form_ok': (frame or {}).get('form_ok'),
            'target_comp': (frame or {}).get('target_comp'),
            'board': st.get('board'),
            # 以下 deployed/bench/equips/board 列 = 决策帧快照(决策时点,先于备战期
            # 动作执行);判读「执行后板面」必须并读 terminal 列,勿把本列当战后实况
            'deployed': st.get('deployed'),
            # bench/equips 取自帧 state 全量快照,与 board/deployed 并读;
            # None = 无决策帧/字段缺(旧数据)
            'bench': st.get('bench'),
            'equips': st.get('equips'),
            'decision_detail': detail,
            # 决策迹帧数:0 = 该轮采集缺口(非首补给轮常态)
            'n_decision_frames': dec_count.get(key, 0),
            # 战后终态:该轮最晚帧板面计数(执行后、战斗前,战斗不改板面);
            # None = 该轮无决策迹帧(仅结算行轮)
            'terminal': _terminal,
            'terminal_ts': _row_ts(last_frame) if last_frame else None,
            'terminal_source': ('last_decision_frame' if last_frame
                                else 'none'),
            # 收尾类型(v4):start_battle=执行后定型帧可信 / mid_prep=
            # 异常出口,terminal 滞后一个动作须降权(语义见函数注)。
            'terminal_closure': _terminal_closure(last_frame),
            'outcome': outcome,
            'evidence': _evidence_links(replay_dir, key),
        })
        # 步进链物料收集(走行在循环后):key 升序、key 内 ts 稳定;缺 ts 行
        # 不进步进链(空串排序键会错位到全局最前),该行步进资格让位回落
        node_type_by_key[key] = nt_out or nt_state
        key_step_rows = [o for o in outs_k
                         if o.get('hp_after') is not None
                         and _row_ts(o)
                         and _settlement_hp_usable(o)]
        for o in key_step_rows:
            walk_items.append({'_kind': 'settle', 'row': o, 'key': key,
                               'node_type': o.get('node_type') or (nt_out or nt_state),
                               'run_id': o.get('run_id') or '',
                               'row_ts': _row_ts(o)})
        if not key_step_rows and hp_e['hp'] is not None:
            # 单步回落:该轮无入链可信结算行 → 轮槽 hp_e 成一步,游标凡非 None 即推进;
            # 来源行缺 ts 或不可信(合成行/conf 门)不进链,条目缺失是缺数据的代价
            # ——loss 局死亡真值由终局分支兜底,不因本守卫丢失。
            from_outcome = hp_e['source'] == 'settlement'
            _fb_row = outcome if from_outcome else frame
            _fb_ts = (_row_ts(outcome) if from_outcome
                      else (_row_ts(frame) if frame is not None else ''))
            _fb_trusted = (_settlement_hp_usable(outcome) if from_outcome
                           else bool(hp_e['trusted']))
            if _fb_ts and _fb_trusted:
                walk_items.append({
                    '_kind': 'fallback', 'hp': int(hp_e['hp']),
                    'hp_source': hp_e['source'],
                    'outcome_source': (outcome.get('source') or ''
                                       if from_outcome else None),
                    'entry_ts': (outcome.get('ts') if from_outcome else None),
                    'key': key, 'node_type': nt_out or nt_state,
                    'run_id': (_fb_row or {}).get('run_id') or '',
                    'row_ts': _fb_ts})

    # 全局 ts 事件走行:事件物料前置拼接 + 稳定排序,同秒并列时事件(备战)
    # 先于结算(战斗);结算/回落保持收集序,单段局行为不变
    event_items: list[dict[str, Any]] = []
    for r in slice_rows.get('exogenous.jsonl') or []:
        if (r.get('kind') or '') != 'hp_pay':
            continue
        ch = r.get('choice') or {}
        try:
            delta_ev = int(ch.get('hp_delta'))
        except (TypeError, ValueError):
            continue   # F5② 守卫:畸形事件不进链(hp_events 列仍暴露)
        if not _row_ts(r):
            continue   # F5② 守卫:缺 ts 行错位防御
        event_items.append({'_kind': 'event', 'hp_delta': delta_ev,
                            'key': None, 'node_type': None,
                            'run_id': r.get('run_id') or '',
                            'row_ts': _row_ts(r)})
    step_prev: int | None = None
    # 步进链当前段(v9 段界重新校准判据;None = 走行首行,不重新校准)
    walk_seg: str | None = None
    pending_pay = 0        # 上一可信结算以来 modeled 支付累计(hp_delta 和)
    pending_pay_n = 0      # 未决事件笔数(0 = 无待对账)
    hp_pay_defects: list[dict[str, Any]] = []
    for it in sorted(event_items + walk_items, key=lambda x: x['row_ts']):
        rid = it.get('run_id') or ''
        if walk_seg is None:
            walk_seg = rid
        elif rid and rid != walk_seg:
            # 段界重新校准(步进链):换段 → 游标换为该段恢复帧 hp;差 ≠0 落
            # boundaries(步进链游标含事件推进,只有这里能算出事件已解释后的差);
            # 跨段未决对账随重新校准清零,不追溯
            walk_seg = rid
            if rid not in resume_cache:
                resume_cache[rid] = _segment_resume_frame(dec, outs, rid)
            _rhp = _resume_hp_anchorable(resume_cache[rid])
            if _rhp is not None:
                if step_prev is not None and _rhp != step_prev:
                    boundaries[rid] = {'unexplained_delta': _rhp - step_prev,
                                       'consumed_by_chain': True}
                step_prev = _rhp
                pending_pay, pending_pay_n = 0, 0
        if it['_kind'] == 'event':
            # 事件步:只推进游标不出条目(「一条目=掉血结算行」
            # 纯度);游标未校准(None)时事件无基准不可推进也不进对账。
            if step_prev is not None:
                step_prev += it['hp_delta']
                pending_pay += it['hp_delta']
                pending_pay_n += 1
            continue
        if it['_kind'] == 'settle':
            o = it['row']
            step_hp = int(o['hp_after'])
            # 真值对账(v9):modeled 期望账(游标已含事件推进)vs 结算
            # 真值,偏差≠0 落 defect 行(保留证据不阻塞);游标照取结算值自愈。
            if pending_pay_n and step_prev is not None:
                _gap = step_hp - step_prev
                if _gap != 0:
                    hp_pay_defects.append({
                        'plane': it['key'][0], 'round': it['key'][1],
                        'expected_hp': step_prev, 'actual_hp': step_hp,
                        'gap': _gap, 'modeled_paid': pending_pay,
                        'ts': o.get('ts')})
                pending_pay, pending_pay_n = 0, 0
            step_delta = step_hp - step_prev \
                if step_prev is not None else None
            step_prev = step_hp
            if step_delta is not None and step_delta < 0:
                loss_nodes.append({
                    'plane': it['key'][0], 'round': it['key'][1],
                    'node_type': it['node_type'],
                    'hp': step_hp, 'delta': step_delta,
                    'hp_source': 'settlement',
                    'outcome_source': o.get('source') or '',
                    'ts': o.get('ts')})
        else:
            # 单步回落步(v8 语义原样:凡非 None 即推进;掉血出条目)
            fb_hp = it['hp']
            fb_delta = fb_hp - step_prev if step_prev is not None else None
            if fb_delta is not None and fb_delta < 0:
                loss_nodes.append({
                    'plane': it['key'][0], 'round': it['key'][1],
                    'node_type': it['node_type'],
                    'hp': it['hp'], 'delta': fb_delta,
                    'hp_source': it['hp_source'],
                    'outcome_source': it['outcome_source'],
                    'ts': it['entry_ts']})
            step_prev = fb_hp
    # 终局分支:result='loss' 且游标未到 0 → 以 runs.final_hp=0 兜底出死亡
    # 条目;游标已到 0 不重复出,win/abandoned 局不进,游标 None 跳过
    if (endgame_result == 'loss' and step_prev is not None
            and step_prev != 0 and keys):
        lk = max(keys)
        loss_nodes.append({
            'plane': lk[0], 'round': lk[1],
            'node_type': node_type_by_key.get(lk),
            'hp': 0, 'delta': -step_prev,
            'hp_source': 'endgame_final',
            'outcome_source': 'runs.final_hp', 'ts': None})
    return rounds, loss_nodes, boundaries, hp_pay_defects


def _resume_reconciliation(segments: list[str],
                           slice_rows: dict[str, list[dict[str, Any]]]
                           ) -> list[dict[str, Any]]:
    """恢复态对账列:每个续局段「恢复帧读数 vs 前段末帧账面」逐字段对账。aligned
    语义:两侧都有值 → 是否相等;任一侧缺值或不可信(readable 明确 False)→
    None(不可判,不猜);装配器不裁真值,不符只暴露交判读。单段局 → 空列表。
    """
    dec = slice_rows.get('decisions.jsonl') or []
    outs = slice_rows.get('outcomes.jsonl') or []
    by_seg: dict[str, list[dict[str, Any]]] = {}
    for d in dec:
        rid = d.get('run_id')
        if rid in segments:
            by_seg.setdefault(rid, []).append(d)
    out: list[dict[str, Any]] = []
    for i, rid in enumerate(segments):
        if i == 0:
            continue
        # 恢复帧必须走 _segment_resume_frame:与段界重新校准同帧定义,分叉则判读对不上
        resume = _segment_resume_frame(dec, outs, rid)
        prev_rows = [r for seg in segments[:i] for r in by_seg.get(seg, [])]
        prev = _latest_ts_frame(prev_rows) if prev_rows else None
        if resume is None and prev is None:
            continue
        resume_st = (resume or {}).get('state') or {}
        prev_st = (prev or {}).get('state') or {}

        def _pair(key: str, resume_row: dict[str, Any] | None,
                  prev_row: dict[str, Any] | None,
                  readable_key: str | None = None) -> dict[str, Any]:
            rv = (resume_row or {}).get(key)
            pv = (prev_row or {}).get(key)
            aligned: bool | None
            if (readable_key is not None
                    and (resume_row or {}).get(readable_key) is False):
                aligned = None   # 恢复帧该字段不可信,不判
            elif rv is None or pv is None:
                aligned = None
            else:
                aligned = rv == pv
            return {'resume': rv, 'prev_final': pv, 'aligned': aligned}

        out.append({
            'run_id': rid,
            'resume_ts': _row_ts(resume) if resume else None,
            'prev_final_ts': _row_ts(prev) if prev else None,
            'resume_frame': {'plane': (resume or {}).get('plane'),
                             'round_num': (resume or {}).get('round_num')},
            'hp': _pair('hp', resume, prev, 'hp_readable'),
            'gold': _pair('gold', resume, prev, 'gold_readable'),
            'level': _pair('level', resume_st, prev_st),
        })
    return out


def _merge_boundary_records(
        recon: list[dict[str, Any]],
        boundaries: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """段界重新校准差并入恢复态对账行(v9):unexplained_delta =
    resume − 重新校准前游标(负 = 停机间隙真掉血),consumed_by_chain=True =
    该差已被重新校准消费、不进 loss_nodes。无重新校准差的续段行零新增键。"""
    for row in recon:
        b = boundaries.get(row.get('run_id'))
        if b is not None:
            row['unexplained_delta'] = b['unexplained_delta']
            row['consumed_by_chain'] = True
    return recon


def build_archive(replay_dir: Path | str, game: dict[str, Any]) -> dict[str, Any]:
    """装配单局档案 dict(纯读 + 内存组装;不落盘)。

    ``game`` = ``assign_games`` 的元素(game_id/segments/start_ts/end_ts)。
    """
    rd = Path(replay_dir)
    segments: list[str] = list(game['segments'])
    seg_set = set(segments)
    slice_rows = _load_slice(rd, seg_set)
    # 派生列输入供给(重装配保真):v12 切片无旧流键,缺键回源流补读,
    # 消除「重装配派生列全空」(语义见 _load_derived_inputs)
    derived_rows = _load_derived_inputs(rd, seg_set, slice_rows)
    runs_rows = [r for r in read_jsonl(rd / 'runs.jsonl')
                 if r.get('run_id') in seg_set]
    runs_by_seg = {r.get('run_id'): r for r in runs_rows}
    last_summary = runs_by_seg.get(segments[-1]) if segments else {}
    result = str((last_summary or {}).get('result') or '')
    # abandoned 判定:末段无 runs 摘要(收尾路径没走)或 result 非完结值域
    abandoned = (not result) or (result not in _TERMINAL_RESULTS)
    rounds, loss_nodes, boundaries, hp_pay_defects = _build_rounds(
        rd, derived_rows, segments, result)
    seg_summaries = [
        {'run_id': rid,
         'first_frame': _first_frame_key(derived_rows.get('decisions.jsonl') or [], rid)
         or _first_frame_key(derived_rows.get('outcomes.jsonl') or [], rid),
         'summary': runs_by_seg.get(rid),
         # 零结算段自标识(v11 加法,见 _settlement_gap;非零结算段键缺省)
         **_settlement_gap(derived_rows.get('decisions.jsonl') or [],
                           derived_rows.get('outcomes.jsonl') or [], rid,
                           runs_by_seg.get(rid))}
        for rid in segments]
    # 孤立续局(本段是续局但上一局不在库)留痕:首段首帧非 (p1,r1)
    first_fk = seg_summaries[0]['first_frame'] if seg_summaries else None
    continuity_note = ('孤立续局段(上一段不在库,game_id 取本段)'
                       if first_fk is not None and first_fk != (1, 1) else '')
    # 策略版本戳:段序倒查取首个非空(末段 = 终局时点版本);各段各自版本
    # 在 segments[].summary 里可查。None = 旧数据无戳(版本未知)
    strategy_version: dict[str, str] | None = None
    for s in reversed(seg_summaries):
        row = s.get('summary') or {}
        if row.get('code_commit') or row.get('registry_fingerprint'):
            strategy_version = {'code_commit': row.get('code_commit') or '',
                                'registry_fingerprint':
                                    row.get('registry_fingerprint') or ''}
            break
    # game 终局 = 段序末段的局终行(恢复局跨段多行,聚合取末行);
    # 末段无局终行 = None(旧档案常态,判读按「新账无终局行」对待)
    _final_rows = extract_match_final_rows(slice_rows.get(JOURNAL_REL))
    return {
        'schema_version': SCHEMA_VERSION,
        'game_id': game['game_id'],
        # 顶层 cw4_counters 已停用不再写出;局终级聚合在
        # endgame.match_final.final.cw4_counters;存量档案旧字段保留,读侧宽容缺键
        'strategy_version': strategy_version,
        'segments': seg_summaries,
        'start_ts': game.get('start_ts') or '',
        'end_ts': game.get('end_ts') or '',
        'archived_at': datetime.now().isoformat(timespec='seconds'),
        'continuity_note': continuity_note,
        # 恢复态对账列;段界重新校准差按 run_id 并入对应续段行
        # (unexplained_delta/consumed_by_chain),不进 loss_nodes
        'resume_reconciliation': _merge_boundary_records(
            _resume_reconciliation(segments, derived_rows), boundaries),
        'rounds': rounds,
        'loss_nodes': loss_nodes,
        # hp_events:hp 变化事件暴露列(旧档案恒空,采集修复只及新局);
        # hp_pay_defects:modeled 期望账与结算真值的偏差行(保留证据不阻塞)
        'hp_events': _hp_pay_events(derived_rows.get('exogenous.jsonl') or []),
        'hp_pay_defects': hp_pay_defects,
        # 离场事件派生列:执行期换人卖出无遥测行,由相邻决策帧差分逐件落账
        # (口径见 _derive_departures)
        'departures': _derive_departures(derived_rows.get('decisions.jsonl') or [],
                                         segments),
        'opening': _build_opening(derived_rows, runs_by_seg),
        'endgame': {'result': result or 'abandoned',
                    'abandoned': abandoned,
                    'plane_reached': (last_summary or {}).get('plane_reached'),
                    'rounds_survived': (last_summary or {}).get('rounds_survived'),
                    'final_hp': (last_summary or {}).get('final_hp'),
                    'difficulty': (last_summary or {}).get('difficulty'),
                    # 局级终局快照(M2 增强;None=零决策迹局):
                    # 终局阵容/金/等级,取值口径见 _final_snapshot。
                    'final_snapshot': _final_snapshot(
                        derived_rows.get('decisions.jsonl') or []),
                    # 局终行(局终域识别;None=末段无局终行):
                    # runs 并入载体的档案暴露位,局边界判定读此键。
                    'match_final': match_final_view(
                        _final_rows.get(segments[-1]) if segments else None),
                    'segment_summaries': seg_summaries},
        'slices': slice_rows,
    }


def _build_opening(slice_rows: dict[str, list[dict[str, Any]]],
                   runs_by_seg: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """开局面:词缀/难度/投资卡简报(invest_cards 全行带 chosen 位)。"""
    briefing = [r for r in slice_rows.get('exogenous.jsonl') or []
                if (r.get('kind') or '') == 'briefing']
    invest = slice_rows.get('invest_cards.jsonl') or []
    return {
        'difficulty': next((r.get('difficulty') for r in runs_by_seg.values()
                            if r.get('difficulty')), ''),
        'briefing_rows': briefing,
        'invest_cards': invest,
        'chosen_env': [r.get('name') for r in invest
                       if r.get('kind') == 'env' and r.get('chosen')],
        'chosen_strategies': [r.get('name') for r in invest
                              if r.get('kind') == 'strategy' and r.get('chosen')],
    }


def _final_snapshot(dec_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """局级终局快照:本局全部决策迹行中 ts 最晚一帧的 state(终局阵容/金/等级),
    判读终局板面以此列为准、勿再上翻逐轮表。最晚帧若是普通备战动作(mid_prep
    收尾)快照滞后一个动作,可信度随附 closure。None = 本局零决策迹行(旧数据容忍)。
    """
    best = _latest_ts_frame(dec_rows)
    if best is None:
        return None
    st = best.get('state') or {}
    return {
        'ts': _row_ts(best),
        'source': 'last_decision_frame',
        'closure': _terminal_closure(best),
        'deployed': st.get('deployed'),
        'bench': st.get('bench'),
        'board': st.get('board'),
        'gold': best.get('gold'),
        'gold_readable': best.get('gold_readable'),
        'level': st.get('level'),
        'level_readable': best.get('level_readable'),
        'terminal': terminal_state_summary(st),
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """原子写 JSON:tmp 同目录写入 + ``os.replace`` 改名(防半截读)。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def archive_path(replay_dir: Path | str, game_id: str) -> Path:
    return matches_dir(replay_dir) / f'match_{game_id}.json'


def load_archive(replay_dir: Path | str, game_id: str,
                 *, auto_rebuild: bool = True) -> dict[str, Any] | None:
    """读单局档案;不存在 → None。档案 schema_version < 当前 SCHEMA_VERSION 时默认
    就地重装配一次(assemble_game,从源流重派生后原子写回);重装配失败(源流已清)
    → 退回旧档案并告警。auto_rebuild=False 关闭自动迁移(纯只读场景)。
    """
    rd = Path(replay_dir)
    p = archive_path(rd, game_id)
    if not p.exists():
        return None
    with p.open('r', encoding='utf-8') as f:
        archive = json.load(f)
    try:
        stale = int(archive.get('schema_version') or 0) < SCHEMA_VERSION
    except (TypeError, ValueError):
        stale = True
    if stale and auto_rebuild:
        rebuilt = assemble_game(rd, game_id)
        if rebuilt is not None:
            return rebuilt
        log.warning(
            '[cw][archive] 档案 %s schema_version=%s < %s 且源流缺失无法'
            '重装配——terminal 族键可能缺列,判读按旧 schema 口径',
            game_id, archive.get('schema_version'), SCHEMA_VERSION)
    return archive


#: 档案摘要的进程内缓存:档案路径 → (修改时间纳秒, 字节数, 摘要)。档案只被原子覆盖,
#: 改过必变前两项;全量解析一遍档案目录要十几秒,同一次装配里三处收尾共用这一份。
#: 之下再垫一层磁盘缓存(.summary_cache.json,见 _load_summary_cache),服务重启后
#: 没改动的档案也不必重新解析。
_ARCHIVE_SUMMARY_CACHE: dict[Path, tuple[int, int, dict[str, Any]]] = {}

#: 版本更高的档案不删不改不重装;每进程每份档案只告警一次
_NEWER_SCHEMA_WARNED: set[str] = set()


def _archive_summary(a: dict[str, Any]) -> dict[str, Any]:
    """档案 → ``index.jsonl`` 的一行摘要(身份、段集、终局、轮数、策略版本戳)。"""
    endgame = a.get('endgame') or {}
    sv = a.get('strategy_version') or {}
    return {
        'schema_version': a.get('schema_version'),
        'game_id': a.get('game_id'),
        'segments': [s.get('run_id') for s in (a.get('segments') or [])],
        'start_ts': a.get('start_ts'), 'end_ts': a.get('end_ts'),
        'result': endgame.get('result'),
        'abandoned': endgame.get('abandoned'),
        'plane_reached': endgame.get('plane_reached'),
        'rounds_survived': endgame.get('rounds_survived'),
        'final_hp': endgame.get('final_hp'),
        'n_rounds': len(a.get('rounds') or []),
        'n_loss_nodes': len(a.get('loss_nodes') or []),
        # 策略版本戳(二期②):''=旧档案/未采 = 版本未知
        'code_commit': sv.get('code_commit') or '',
        'registry_fingerprint': sv.get('registry_fingerprint') or '',
    }


def _schema_version_of(a: dict[str, Any]) -> int | None:
    """档案的版本号;不是整数(缺失/非数/bool)→ None(按「没有版本号」算)。"""
    v = a.get('schema_version')
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return v


def _archive_verdict(a: Any) -> str:
    """清理表逐行判(正本 §清理规则),返回 'corrupt' / 'missing_keys' /
    'stale_schema' / 'keep_newer' / 'ok'。"""
    if not isinstance(a, dict):
        return 'corrupt'
    v = _schema_version_of(a)
    if v is None:
        return 'missing_keys'
    if v > SCHEMA_VERSION:
        return 'keep_newer'
    if (not isinstance(a.get('game_id'), str) or not a['game_id']
            or not isinstance(a.get('segments'), list)
            or not all(isinstance(s, dict) for s in a['segments'])
            or not isinstance(a.get('slices'), dict)):
        return 'missing_keys'
    if v < SCHEMA_VERSION:
        return 'stale_schema'
    return 'ok'


def _game_id_of(a: Any, p: Path) -> str:
    """档案的局号:内容里读得出的用内容,读不出的从文件名(match_<局号>.json)取。"""
    gid = a.get('game_id') if isinstance(a, dict) else None
    if isinstance(gid, str) and gid:
        return gid
    name = p.name
    if name.startswith('match_') and name.endswith('.json'):
        return name[len('match_'):-len('.json')]
    return p.stem


def _warn_newer_schema_once(key: str, ver: Any) -> None:
    if key in _NEWER_SCHEMA_WARNED:
        return
    _NEWER_SCHEMA_WARNED.add(key)
    log.warning('[cw][archive] 档案 %s schema_version=%s 高于当前 %s——'
                '不删不改不重装,交更高版本的处理端', key, ver, SCHEMA_VERSION)


def _cleanup_tmp_leftovers(md: Path) -> None:
    """写档案/索引/摘要缓存中途被杀残留的 *.tmp:超 _TMP_LEFTOVER_MAX_AGE_HOURS
    的清掉(它不是档案,不进台账)。"""
    now = time.time()
    for pattern in ('match_*.json.*.tmp', 'index.jsonl.*.tmp',
                    '.summary_cache.json.*.tmp'):
        for p in md.glob(pattern):
            try:
                if not p.is_file() or (now - p.stat().st_mtime
                                       ) <= _TMP_LEFTOVER_MAX_AGE_HOURS * 3600.0:
                    continue
                p.unlink()
            except OSError:
                continue
            log.info('[cw][archive] 清掉残留临时文件 %s(超 %.0f 小时)',
                     p.name, _TMP_LEFTOVER_MAX_AGE_HOURS)


def _retire_archive_file(md: Path, p: Path, *, game_id: str,
                         schema_version: Any, reason: str,
                         size: Any) -> bool:
    """清理一份档案:先往台账追加一行,再删文件,最后 WARNING 写明原因与补装办法
    (先记账再删,与状态流水的寿命清理同序——不可发生「删了没记账」)。
    台账写不进 = 这一份这次不删;文件删不掉 = 台账已记,下次再试。"""
    line = {'game_id': game_id, 'file': p.name,
            'schema_version': schema_version, 'reason': reason,
            'bytes': size,
            'retired_at': datetime.now().isoformat(timespec='seconds')}
    try:
        with (md / _RETIREMENT_LEDGER_NAME).open('a', encoding='utf-8') as f:
            f.write(json.dumps(line, ensure_ascii=False,
                               separators=(',', ':')) + '\n')
    except OSError as e:
        log.warning('[cw][archive] 台账写入失败,本次不删 %s: %s', p.name, e)
        return False
    try:
        p.unlink()
    except OSError as e:
        log.warning('[cw][archive] 档案 %s 删不掉(台账已记,下次再试): %s',
                    p.name, e)
        return False
    _ARCHIVE_SUMMARY_CACHE.pop(p, None)
    log.warning('[cw][archive] 档案 %s 已清(原因 %s,schema_version=%s)——'
                '源流还在的局可以用 assemble --game %s 补装',
                p.name, reason, schema_version, game_id)
    return True


def _retired_game_ids(md: Path) -> set[str]:
    """台账里记过的局号(装配收尾免假告警用)。坏行跳过;schema_version/bytes
    为空或缺失照常收。"""
    out: set[str] = set()
    try:
        with (md / _RETIREMENT_LEDGER_NAME).open('r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    gid = json.loads(line).get('game_id')
                except (json.JSONDecodeError, AttributeError):
                    continue
                if gid:
                    out.add(str(gid))
    except OSError:
        return set()
    return out


def _load_summary_cache(md: Path) -> dict[str, dict[str, Any]]:
    """读磁盘摘要缓存:文件名 → 条目。文件缺失/坏/cache_version 不对 → 当它不存在
    (空 dict);单条字段不全、summary 里没有版本号、file 带路径分隔符 → 只丢这一条。"""
    try:
        with (md / _SUMMARY_CACHE_NAME).open('r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if (not isinstance(data, dict)
            or data.get('cache_version') != _SUMMARY_CACHE_VERSION):
        return {}
    entries = data.get('entries')
    if not isinstance(entries, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        name = e.get('file')
        summ = e.get('summary')
        if (not isinstance(name, str) or '/' in name or '\\' in name
                or not isinstance(e.get('mtime_ns'), int)
                or not isinstance(e.get('size'), int)
                or not isinstance(summ, dict)
                or _schema_version_of(summ) is None):
            continue
        out[name] = e
    return out


def _save_summary_cache(md: Path, out: dict[Path, dict[str, Any]]) -> None:
    """把本目录现存档案的缓存条目写回磁盘;和盘上内容一样就不写。"""
    new: dict[str, dict[str, Any]] = {}
    for p, summ in out.items():
        c = _ARCHIVE_SUMMARY_CACHE.get(p)
        if c is not None:
            new[p.name] = {'file': p.name, 'mtime_ns': c[0], 'size': c[1],
                           'summary': summ}
    try:
        with (md / _SUMMARY_CACHE_NAME).open('r', encoding='utf-8') as f:
            disk = json.load(f)
    except (OSError, ValueError):
        disk = None
    if isinstance(disk, dict) and disk.get('cache_version') == \
            _SUMMARY_CACHE_VERSION and isinstance(disk.get('entries'), list):
        disk_map = {e.get('file'): e for e in disk['entries']
                    if isinstance(e, dict)}
        if disk_map == new:
            return
    payload = {'cache_version': _SUMMARY_CACHE_VERSION,
               'entries': [new[name] for name in sorted(new)]}
    try:
        _atomic_write_json(md / _SUMMARY_CACHE_NAME, payload)
    except OSError as e:
        log.warning('[cw][archive] 摘要缓存写盘失败(下次扫描多解析一遍): %s', e)


def _cache_entry_from_memory(p: Path, archive: dict[str, Any]) -> None:
    """刚写出的档案不回读:直接拿内存里的档案更新摘要缓存条目(mtime/size 取 stat)。"""
    try:
        st = p.stat()
        summ = _archive_summary(archive)
    except Exception:  # noqa: BLE001  stat/摘要失败让下次扫描解析兜底
        return
    _ARCHIVE_SUMMARY_CACHE[p] = (st.st_mtime_ns, st.st_size, summ)


def _scan_archive_summaries(rd: Path) -> dict[Path, dict[str, Any]]:
    """全部档案的摘要(档案路径 → 摘要),顺带做装配收尾清理(正本
    ``docs/develop/sr_od/application/currency_war/telemetry/match-archive.md``):
    残留 *.tmp 超 _TMP_LEFTOVER_MAX_AGE_HOURS 清掉;逐份档案按清理表判,不合格的
    记台账后删除,清掉过档案就重建 index.jsonl;摘要缓存进程内优先、磁盘垫底,
    没改动的档案不重新解析;版本更高的档案不删不改、每进程首次遇到告警一次。
    """
    md = matches_dir(rd)
    _cleanup_tmp_leftovers(md)
    for name, e in _load_summary_cache(md).items():
        p = md / name
        if p not in _ARCHIVE_SUMMARY_CACHE:
            _ARCHIVE_SUMMARY_CACHE[p] = (e['mtime_ns'], e['size'], e['summary'])
    out: dict[Path, dict[str, Any]] = {}
    retired = False
    for p in sorted(md.glob('match_*.json')):
        try:
            st = p.stat()
        except OSError:
            continue   # 打不开:这次跳过,不删
        cached = _ARCHIVE_SUMMARY_CACHE.get(p)
        if (cached is not None and cached[0] == st.st_mtime_ns
                and cached[1] == st.st_size and isinstance(cached[2], dict)
                and _schema_version_of(cached[2]) is not None):
            # 命中缓存不用解析,也要判版本(清理表第 3、5 行);版本低的不读文件直接删
            v = _schema_version_of(cached[2])
            if v > SCHEMA_VERSION:
                _warn_newer_schema_once(str(cached[2].get('game_id') or p.name), v)
                continue
            if v < SCHEMA_VERSION:
                if _retire_archive_file(
                        md, p, game_id=_game_id_of(cached[2], p),
                        schema_version=v, reason='stale_schema',
                        size=st.st_size):
                    retired = True
                continue
            out[p] = cached[2]
            continue
        try:
            with p.open('r', encoding='utf-8') as f:
                a = json.load(f)
        except OSError:
            continue   # 打不开:这次跳过,不删
        except ValueError:
            a = None   # 非法 JSON / 非 UTF-8(UnicodeDecodeError 属 ValueError)
        verdict = _archive_verdict(a)
        if verdict == 'keep_newer':
            _warn_newer_schema_once(_game_id_of(a, p), a.get('schema_version'))
            continue
        if verdict != 'ok':
            if _retire_archive_file(
                    md, p, game_id=_game_id_of(a, p),
                    schema_version=(a.get('schema_version')
                                    if isinstance(a, dict) else None),
                    reason=verdict, size=st.st_size):
                retired = True
            continue
        try:
            entry = _archive_summary(a)
        except Exception:  # noqa: BLE001  摘要函数对怪形态抛异常 = 缺必需键形态
            if _retire_archive_file(md, p, game_id=_game_id_of(a, p),
                                    schema_version=a.get('schema_version'),
                                    reason='missing_keys', size=st.st_size):
                retired = True
            continue
        _ARCHIVE_SUMMARY_CACHE[p] = (st.st_mtime_ns, st.st_size, entry)
        out[p] = entry
    for stale in set(_ARCHIVE_SUMMARY_CACHE) - set(out):
        del _ARCHIVE_SUMMARY_CACHE[stale]
    if retired:
        rebuild_index(rd, out)
    _save_summary_cache(md, out)
    return out


def rebuild_index(replay_dir: Path | str,
                  summaries: dict[Path, dict[str, Any]] | None = None) -> None:
    """从全部档案重建 index.jsonl(一行一局摘要;原子写)。

    摘要字段刻意最小(游戏面身份 + 终局 + 轮数),细节回档案。``summaries`` =
    :func:`_scan_archive_summaries` 的结果,装配收尾几处共用;不传 = 现扫。
    """
    md = matches_dir(replay_dir)
    entries: list[dict[str, Any]] = list(
        (summaries if summaries is not None
         else _scan_archive_summaries(Path(replay_dir))).values())
    entries.sort(key=lambda e: e.get('start_ts') or '')
    md.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(md), prefix='index.jsonl.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False,
                                   separators=(',', ':')) + '\n')
        os.replace(tmp, md / 'index.jsonl')
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# 装配主体,不带跨档守卫:公开入口收尾统一走 _converge_cross_archive_ownership,
# 守卫内部重装配也走本函数,防递归套娃


def _assemble_game_once(replay_dir: Path | str,
                        game_id: str) -> dict[str, Any] | None:
    """装配指定局主体(不问水位线;游戏不存在 → None)。"""
    rd = Path(replay_dir)
    game = next((g for g in assign_games(rd) if g['game_id'] == game_id), None)
    if game is None:
        return None
    archive = build_archive(rd, game)
    p = archive_path(rd, game_id)
    _atomic_write_json(p, archive)
    _cache_entry_from_memory(p, archive)
    rebuild_index(rd)
    return archive


def find_cross_archive_segment_dups(
        replay_dir: Path | str,
        summaries: dict[Path, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """跨档案段归属核验(纯读):同段 run_id 出现在多个档案的段集即违例
    (同一 journal 行集被两个档案各自内嵌切片,跨档对照会双计)。返回
    [{run_id, archives: [game_id...]}],空 = 通过。summaries 不传 = 现扫。
    """
    entries = (summaries if summaries is not None
               else _scan_archive_summaries(Path(replay_dir))).values()
    owners: dict[str, list[str]] = {}
    for e in entries:
        gid = str(e.get('game_id') or '')
        if not gid:
            continue
        for rid in e.get('segments') or []:
            rid = str(rid or '')
            if not rid:
                continue
            owners.setdefault(rid, [])
            if gid not in owners[rid]:
                owners[rid].append(gid)
    return [{'run_id': rid, 'archives': gids}
            for rid, gids in sorted(owners.items()) if len(gids) > 1]


def _warn_cross_archive_dups(rd: Path,
                             summaries: dict[Path, dict[str, Any]] | None = None,
                             ) -> list[dict[str, Any]]:
    """装配收尾核验:违例逐条 WARNING 暴露(判读可见,不阻塞装配)。"""
    dups = find_cross_archive_segment_dups(rd, summaries)
    for d in dups:
        log.warning('[cw][archive] 段 %s 同时存在于 %d 个档案 %s——'
                    '跨档段重复入账,跨档对照会双计(装配守卫未能收敛,'
                    '常见于双档源流均已清理、归属无法重派生的孤立形态)',
                    d['run_id'], len(d['archives']), d['archives'])
    return dups


#: 剪枝记录的成因常量;只有源流失档案的定向剪枝产生本记录,
#: 被剪段仍在 live 流时走整体重装配,不产生本记录
_PRUNE_REASON = 'foreign_segment_owned_elsewhere'


def _prune_foreign_segments(path: Path, archive: dict[str, Any],
                            foreign: list[str],
                            owner: dict[str, str]) -> list[str]:
    """源流失档案的定向剪枝:摘除归属他局的段条目与全部切片行。剪枝不重装配,因为
    源流行已清、build_archive 无从重派生。剪枝只动段集与切片,rounds/loss_nodes
    等派生列保留不动(局限经 pruned_segments 暴露);schema_version 不动。
    """
    foreign_set = set(foreign)
    archive['segments'] = [s for s in archive.get('segments') or []
                           if str(s.get('run_id') or '') not in foreign_set]
    slices = archive.get('slices')
    if isinstance(slices, dict):
        for k, rows in slices.items():
            if isinstance(rows, list):
                slices[k] = [r for r in rows
                             if r.get('run_id') not in foreign_set]
    record = [{'run_id': rid, 'owned_by': owner.get(rid, ''),
               'reason': _PRUNE_REASON} for rid in foreign]
    # 追加式:多次剪枝的记录共存,不覆盖前记录
    archive['pruned_segments'] = list(archive.get('pruned_segments') or []) \
        + record
    archive['archived_at'] = datetime.now().isoformat(timespec='seconds')
    _atomic_write_json(path, archive)
    _cache_entry_from_memory(path, archive)
    return foreign


def _converge_cross_archive_ownership(
        rd: Path, games: list[dict[str, Any]],
        summaries: dict[Path, dict[str, Any]] | None = None) -> list[str]:
    """跨档案归属收敛守卫:档案段集中「当前分组归他局」的段全部摘除(存量档案常落
    水位线以下、判读直读 JSON,本守卫是错误归属的唯一收敛路径)。本局在分组
    (源流在)→ 整体重装配;源流失 → 定向剪枝;孤本(唯一存档)禁动。返回收敛的 game_id 列表。
    """
    owner: dict[str, str] = {}
    for g in games:
        for rid in g['segments']:
            owner[rid] = g['game_id']
    known_games = {g['game_id'] for g in games}
    scanned = (summaries if summaries is not None
               else _scan_archive_summaries(rd))
    touched: list[str] = []
    for p, entry in sorted(scanned.items()):
        gid = str(entry.get('game_id') or '')
        if not gid:
            continue
        foreign = [rid for rid in (str(rid or '')
                                   for rid in entry.get('segments') or [])
                   if rid and owner.get(rid, gid) != gid]
        if not foreign:
            continue
        if gid in known_games:
            rebuilt = _assemble_game_once(rd, gid)
            if rebuilt is not None:
                touched.append(gid)
                log.info('[cw][archive] 档案 %s 段集与当前归属口径不符'
                         '(多余段 %s)——按当前口径整体重装配收敛',
                         gid, foreign)
                continue
            log.warning('[cw][archive] 档案 %s 有多余段 %s 且本局在分组'
                        '但重装配失败——保持原样交核验暴露', gid, foreign)
            continue
        try:
            with p.open('r', encoding='utf-8') as f:
                a = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue   # 半截/损坏档案跳过(与 rebuild_index 同契约)
        pruned = _prune_foreign_segments(p, a, foreign, owner)
        touched.append(gid)
        log.info('[cw][archive] 档案 %s(源流已清)定向剪枝多余段 %s'
                 '(归属见档案内 pruned_segments 记录)', gid, pruned)
    if touched:
        rebuild_index(rd)
    return touched


def assemble_game(replay_dir: Path | str, game_id: str) -> dict[str, Any] | None:
    """装配指定局(补装配入口:不问水位线;游戏不存在 → None)。收尾走跨档归属
    收敛守卫 + 核验,保证同一 journal 段只归属一个档案。
    """
    rd = Path(replay_dir)
    archive = _assemble_game_once(rd, game_id)
    if archive is None:
        return None
    _converge_cross_archive_ownership(rd, assign_games(rd),
                                      _scan_archive_summaries(rd))
    _warn_cross_archive_dups(rd, _scan_archive_summaries(rd))
    return archive


def _read_watermark(replay_dir: Path) -> str:
    p = matches_dir(replay_dir) / _WATERMARK_NAME
    try:
        with p.open('r', encoding='utf-8') as f:
            return str(json.load(f).get('archived_through') or '')
    except (OSError, json.JSONDecodeError, AttributeError):
        return ''


def _write_watermark(replay_dir: Path, through_ts: str) -> None:
    p = matches_dir(replay_dir) / _WATERMARK_NAME
    _atomic_write_json(p, {'archived_through': through_ts})


def _latest_end_ts(games: list[dict[str, Any]]) -> str:
    """全量局的最晚 end_ts(水位线推进的唯一依据)。不能取 games[-1]:孤立段
    被追加在列表尾部,末元素不是时间序最晚局,取它会把水位线冻结在旧孤立段。
    """
    return max((g.get('end_ts') or '' for g in games), default='')


def _archive_covers_segments(archive: dict[str, Any],
                             segments: list[str]) -> bool:
    """已落盘档案的段集合是否与当前分组一致(续段归并检测)。档案存在且 schema
    最新 ≠ 内容最新:活局续段并入不会改 schema,只按版本跳过会让续段永远进不了档案。
    """
    archived = [s.get('run_id') for s in archive.get('segments') or []]
    return archived == list(segments)


#: 落后水位线且未入档的告警窗(小时):时钟回拨局的 end_ts < wm 会永久跳过,
#: 但必落在 wm 附近;存量局落后几天/几周属设计态——用时间窗区分两者,
#: 防告警被存量局刷屏
_BEHIND_WARN_WINDOW_HOURS: float = 48.0


def _ts_hours_between(later: str, earlier: str) -> float | None:
    """两个 ISO 秒级本地时间戳的小时差(later−earlier);解析失败 → None。"""
    try:
        return (datetime.fromisoformat(later)
                - datetime.fromisoformat(earlier)).total_seconds() / 3600.0
    except (TypeError, ValueError):
        return None


def assemble_pending(replay_dir: Path | str) -> list[str]:
    """装配「水位线之后结束、尚未入档」的局,返回本次装配的 game_id 列表。旧数据
    不回填:首次调用只落水位线,更早漏网局用 assemble_game 点名补装;活局续段
    并入的局一并重装。end_ts < 水位线的局永不自动装配,落后告警窗内落 WARNING;
    清理台账里记过的局不告警(有意删掉的局,不是漏装)。
    """
    rd = Path(replay_dir)
    games = assign_games(rd)
    if not games:
        return []
    wm = _read_watermark(rd)
    retired_ids = _retired_game_ids(matches_dir(rd))
    done: list[str] = []
    if not wm:
        # 首次启用:只记账不回填(边界:旧段 shop 刷新波已丢,回填也残缺)
        _write_watermark(rd, _latest_end_ts(games))
        # 首跑目录也可能有手工放置的存量档案,跨档守卫不因早退缺席
        summaries = _scan_archive_summaries(rd)
        _converge_cross_archive_ownership(rd, games, summaries)
        _warn_cross_archive_dups(rd, _scan_archive_summaries(rd))
        return done
    for g in games:
        if (g['end_ts'] or '') <= wm:
            behind_hours = _ts_hours_between(wm, g['end_ts'] or '')
            if ((g['end_ts'] or '') < wm
                    and not archive_path(rd, g['game_id']).exists()
                    and g['game_id'] not in retired_ids
                    and (behind_hours is None
                         or behind_hours <= _BEHIND_WARN_WINDOW_HOURS)):
                log.warning(
                    '[cw][archive] 局 %s end_ts=%s 落后水位线 %s 且未入档'
                    '(时钟回拨/DST/漏装形态)——水位线为历史最大值参照,该局'
                    '不会被自动装配,需 CLI assemble --game 点名补装',
                    g['game_id'], g['end_ts'], wm)
            continue
        p = archive_path(rd, g['game_id'])
        if p.exists():
            try:
                with p.open('r', encoding='utf-8') as f:
                    old = json.load(f)
                # schema 过期也重装:直读 JSON 的离线消费端不经 load_archive 迁移,
                # 只靠读端补列的话永远吃到欠列档案——在此随水位线推进自愈
                ver = _schema_version_of(old) if isinstance(old, dict) else None
            except (OSError, ValueError):
                # 损坏档案 → 段集视为未知(_archive_covers_segments 对空档案恒
                # False)→ 落入重装自愈;仅源流也不可读时才向上抛
                ver = None
                old = None
            if ver is not None and ver > SCHEMA_VERSION:
                _warn_newer_schema_once(g['game_id'], ver)
                continue   # 版本更高:不删不改不重装,交更高版本的处理端
            stale = ver is not None and ver < SCHEMA_VERSION
            if not stale and _archive_covers_segments(old or {},
                                                      g['segments']):
                continue   # 已入档、版本最新、段集无增长——不重复写
        archive = build_archive(rd, g)
        _atomic_write_json(p, archive)
        _cache_entry_from_memory(p, archive)
        done.append(g['game_id'])
    # 新写出的档案要进摘要;没改动的存量档案走缓存不重新解析
    summaries = _scan_archive_summaries(rd)
    if done:
        rebuild_index(rd, summaries)
        _write_watermark(rd, _latest_end_ts(games))
    # 跨档归属收敛 + 核验:新装配的局可能并入存量档案(常落水位线以下,
    # 只随本守卫收敛)错误持有的续段;守卫会重写档案,核验须之后再扫摘要
    _converge_cross_archive_ownership(rd, games, summaries)
    _warn_cross_archive_dups(rd, _scan_archive_summaries(rd))
    return done


def materialize_slice(archive: dict[str, Any], tmp_root: Path) -> Path:
    """档案切片 → 临时 replay 目录,目录可直接传给 query 视图函数(与 --run
    同一套实现)。相对路径切片按同名相对路径落盘。
    """
    tmp_root.mkdir(parents=True, exist_ok=True)
    for name, rows in (archive.get('slices') or {}).items():
        out_p = tmp_root / name
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with out_p.open('w', encoding='utf-8') as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False,
                                   separators=(',', ':')) + '\n')
    return tmp_root
