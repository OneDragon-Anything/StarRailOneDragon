"""货币战争 可观测框架(统一日志 + 截图,CW 各模块共用)。
CW 任何模块直接调 ``cw_log`` / ``cw_shot``,不需透传 logger/shot_dir 参数。
日志格式:``[cw]/[cw!]`` + ``[op][step][target]``(step/target 可空)+ fields + ``| shot=``;
logger 只读并发安全;``cw_shot`` 同名覆盖最新,并发竞争可接受。
"""
from __future__ import annotations

import contextlib
import hashlib
from pathlib import Path

from cv2.typing import MatLike

from one_dragon.utils import cv2_utils, log_utils
from one_dragon.utils.file_utils import get_project_root
from sr_od.application.currency_war.kernel import cw_telemetry_exit
from sr_od.context.frame_source import frame_is_live

_log = log_utils.log
# 仓库根经 one_dragon.utils.file_utils.get_project_root 统一定位(包内禁文件相对层级硬基准)
_SHOT_DIR = get_project_root() / '.debug' / 'temp' / 'currency_war' / 'shots'

# ===== CW 遥测固定落盘根 =====
# telemetry/{live,matches,sim}:live = 跨局追加的实时流,matches = 按局装配档案,sim = sim 批账本(每批一目录)
# 深评报告根独立:.debug/currency_war/deep_review/;路径经 get_project_root 仓根锚定,相对 Path 形态 cwd 敏感(非仓根启动指错目录)
TELEMETRY_ROOT: Path = (get_project_root() / '.debug' / 'currency_war'
                        / 'telemetry')
LIVE_DIR: Path = TELEMETRY_ROOT / 'live'
MATCHES_ROOT: Path = TELEMETRY_ROOT / 'matches'
SIM_ROOT: Path = TELEMETRY_ROOT / 'sim'

#: 实时流根:遥测 recorder/query/match_archive 的「replay_dir」参数语义 = 本目录。
DEFAULT_REPLAY_DIR: Path = LIVE_DIR

# ===== 停用旧根 =====
# 升为常量是为了让禁写守卫一并覆盖:停用根必须与生产根同级受守卫,直到旧根目录物理清除。
# 字面量按段拼装,免被停用声明扫描命中:本声明是停用声明本身,不是回流写点。
RETIRED_STREAMS_ROOT: Path = (get_project_root() / '.debug' / 'temp'
                              / 'currency_war' / 'replay')
RETIRED_SIM_ROOT: Path = (get_project_root() / '.debug' / 'temp'
                          / 'currency_war' / 'sim_runs')


def cw_log(
    op: str,
    step: str = '',
    target: str = '',
    *,
    attn: bool = False,
    shot: str | None = None,
    **fields,
) -> None:
    """记 CW 结构化日志。``[cw]/[cw!]`` + ``[op][step][target]`` + fields + ``| shot=``;op = 模块名,step/target = 节点步骤与对象(可空)。
    attn=True → ``[cw!]`` 需关注(漏检/异常/未知画面),False → ``[cw]`` 普通;shot = ``cw_shot`` 返的截图名,grep MISS 后看图定位根因。
    fields = 任意 key=value(如 equips / MISS / UNKNOWN_screen)。
    """
    prefix = '[cw!]' if attn else '[cw]'
    tags = f'[{op}]' + (f'[{step}]' if step else '') + (f'[{target}]' if target else '')
    body = ' '.join(f'{k}={v}' for k, v in fields.items())
    tail = f' | shot={shot}' if shot else ''
    _log.info(f'{prefix}{tags} {body}{tail}'.strip())


def cw_shot(image: MatLike, name: str) -> str | None:
    """存截图(crop / 整图,RGB)到 ``shots/<name>.png``,返截图名(供 ``cw_log shot=``);同名覆盖(最新)。
    当前帧非实时帧(``frame_is_live()`` 为假)时不建目录、不写文件,返 None——判定统一拦在这里,
    调用点分散在多个文件,逐点加判定会漏。``cw_log`` 对 ``shot=None`` 省略尾段,调用方零改动。
    """
    if not frame_is_live():
        return None
    _SHOT_DIR.mkdir(parents=True, exist_ok=True)
    cv2_utils.save_image(image, str(_SHOT_DIR / f'{name}.png'))
    return f'{name}.png'


def cw_shot_unique(image: MatLike, label: str) -> str | None:
    """存截图(内容哈希去重,采集钩子用;best-effort 不抛):视觉相同只存一次,返文件名 / None(去重跳过或失败)。
    采集钩子 = 标定尚无 reader 的字段(星级 / 结算总伤害 / difficulty / streak),reader 设计好后直接删各调用处钩子。
    当前帧非实时帧时不落盘,返 None(与「已采过 / 失败」同形,调用方据此不发停机)。
    """
    if not frame_is_live():
        return None
    try:
        _h = hashlib.md5(image.tobytes()).hexdigest()[:8]
        fp = _SHOT_DIR / f'{label}__{_h}.png'
        if fp.exists():
            return None
        _SHOT_DIR.mkdir(parents=True, exist_ok=True)
        cv2_utils.save_image(image, str(fp))
        return fp.name
    except Exception:  # noqa: BLE001  采集 best-effort,失败不阻塞识别/对局
        return None


# 观测阶段键:read_game_state 按阶段置位(prep_clean/prep_shop_open/battle_or_transit),
# obs_conflict 落证据行时带上(键 obs_phase)。异常路径漏复位只影响阶段标注不影响行为,
# 每次入口重新置位自愈。
_OBS_PHASE: str | None = None


def set_obs_phase(phase: str | None) -> None:
    """置/清当前观测阶段键(见 _OBS_PHASE 注)。"""
    global _OBS_PHASE
    _OBS_PHASE = phase


# 新旧观察冲突时持久化结构化证据,供离线调研(哪个字段在哪个画面毒化频次最高):
# 证据行落统一 state 账本 obs_event 行(GameState.note_obs_event);历史冲突行仍可经判读 CLI 旧视图读(不迁移)。

#: 冲突截图节流窗(秒):同 (field, verdict) 在窗内只存一张——慢性状态冲突画面每帧微变,
#: 内容哈希去重不命中,不节流会每帧存图。罕见新 verdict 不受影响照存;证据行不受节流。
_CONFLICT_SHOT_THROTTLE_S: float = 300.0
_conflict_shot_ts: dict[tuple[str, str], float] = {}


#: gold_delta 告警门:|gap|>10 → warning 级告警行(可 grep),≤10 只留证据行不告警。
#: 门取 10 的依据:OCR 单帧噪声实测 ≤3,>10 已是账面与实读系统性错位的量级。
GOLD_DELTA_ALARM_GAP: int = 10


def obs_conflict(field: str, old, new, screen: MatLike | None = None, *,
                 verdict: str = '', **ctx) -> None:
    """观察冲突 hook:证据行进统一 state 账本(obs_event)+ 去重截图(同 (field,verdict) 300s 内只存一张)。best-effort,失败不抛不阻塞。
    离线帧(``frame_is_live()`` 为假):screen 当 None 不存图、跳过写证据行(旧图冲突不属本局),日志照打但 ``attn`` 降 False 带 ``offline=1``。
    field/old/new = 冲突字段与新旧值;verdict = 仲裁结果描述(如 '保旧-单调守卫');ctx = 附加上下文(plane/round/source/note...);实时帧逐位不变。
    """
    import datetime
    import time as _time
    try:
        live = frame_is_live()
        if not live:
            screen = None
        shot = None
        if screen is not None:
            _key = (field, verdict)
            _now = _time.monotonic()
            if _now - _conflict_shot_ts.get(_key, -1e9) >= _CONFLICT_SHOT_THROTTLE_S:
                _conflict_shot_ts[_key] = _now
                shot = cw_shot_unique(screen, f'obs_conflict_{field}')
        rec = {'ts': datetime.datetime.now().isoformat(timespec='seconds'),
               'field': field, 'old': old, 'new': new, 'verdict': verdict, **ctx}
        if _OBS_PHASE:
            rec['obs_phase'] = _OBS_PHASE   # 噪声判定位:冲突行按阶段分类
        # run_id 由汇点内部自取,调用方零改动;读取端按「有键才过滤」容忍历史行。
        # 空串 = 局外冲突(进程首局前),不写假键;经 cw_telemetry_exit 读取,不直依 telemetry。
        _rid = cw_telemetry_exit.current_run_id()
        if _rid:
            rec['run_id'] = _rid
        if shot:
            rec['shot'] = shot
        # 证据行落对局账本 obs_event;供给槽缺省关(未装配/无会话)= 行不落。
        # 渠道签名 actor = 本仲裁汇点。
        if live:
            _gs = cw_telemetry_exit.obs_event_board()
            if _gs is not None:
                with contextlib.suppress(Exception):
                    from sr_od.application.currency_war.kernel.cw_game_state import (
                        ChannelSig,
                    )
                    _gs.note_obs_event(
                        'arbitrate', str(field),
                        {'old': old, 'new': new, **ctx},
                        verdict=str(verdict or ''),
                        obs_phase=str(_OBS_PHASE or ''),
                        sig=ChannelSig(family='obs', actor='obs_conflict',
                                       mode='read'),
                        evidence_refs=([{'shot': str(shot)}] if shot else []))
        cw_log('obs', 'conflict', field, attn=live, old=old, new=new,
               verdict=verdict, shot=shot, **({} if live else {'offline': 1}))
        # gold_delta 大额错位当场告警:金模型已系统性漂移,等局后统计才发现会喂错整局的利息线/花金判断。
        if field == 'gold_delta':
            try:
                _gap = abs(int(new) - int(old))
            except (TypeError, ValueError):
                _gap = None
            if _gap is not None and _gap > GOLD_DELTA_ALARM_GAP:
                _log.warning('[cw!][alarm][gold_delta] gap=%s old=%s new=%s '
                             'verdict=%s %s', _gap, old, new, verdict, ctx)
    except Exception:  # noqa: BLE001  hook best-effort
        pass


def note_unknown_candidates(domain: str, detail: str, *,
                            unknown_slots: tuple[int, ...],
                            previous: list[str] | None,
                            replaced_known: bool,
                            screen: MatLike | None = None) -> None:
    """候选名单里出现认不出的格时留一行日志;调在名单写进对局状态之后。
    ``detail`` = 哪几格、原文是什么,例「第2格(原文「连击避请」);第3格(没读到字)」。
    ``previous`` = 写之前的名单;``replaced_known`` = 写之前比好的结果
    (:func:`candidate_replaced_known`,cw_game_state)。
    盖掉了上一帧已知的名字 = 告警级,另落一行证据(走 ``obs_conflict``,同「身份读不出」);
    持续认不出(上一帧也是认不出)= 普通级,不逐帧告警、不逐帧落证据。"""
    if not unknown_slots:
        return
    if replaced_known:
        _log.warning('[cw!][candidate] 候选认不出:%s %s;盖掉了上一帧已知的名字',
                     domain, detail)
        obs_conflict(domain, previous, list(unknown_slots), screen,
                     verdict=f'候选认不出:{domain} {detail}',
                     source='candidate_unknown')
    else:
        _log.info('[cw][candidate] 候选认不出:%s %s', domain, detail)

