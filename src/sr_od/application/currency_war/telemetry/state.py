"""telemetry 模块级可变单例态簇(自 cw_telemetry 前置收敛)。

本模块是全部模块级可变单例(run_id/recorder/失配告警 handler)的
唯一拥有者:其他段(schema/recorder/query/cli)一律以
``state.X`` 属性访问读取,赋值只发生在本模块内(含 global 声明的变更器
函数),防 import 绑定快照读到过期值。

旧流写入端直迁收拢后,本模块只剩「run 生命周期 + 落盘根
槽」:旧流的所有暂存槽(supply pick/单元金收尾/
执行事实/简报局间缓冲)与 runs 收尾写行已停用;run 收尾位
保留(close_run——run_id 段归属供给 journal run_id provider,收尾位驱动
跨局重铸,语义见该函数注)。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.utils import log_utils  # 67-P1c 指纹哨兵日志

if TYPE_CHECKING:
    # 惰性构造防模块级环:recorder/hooks 段在模块级依赖本模块(state),
    # 反向只允许函数内延迟 import(原单文件同命名空间直引,语义不变)。
    from sr_od.application.currency_war.telemetry.recorder import TelemetryRecorder


log = log_utils.log

# ===== 模块级单例 + run_id 跟踪(ops 不改签名即可采集)=====
# telemetry 是横切关注点,用模块级 recorder + current_run_id。run_id 铸造
# 单点 = ensure_run_started,生产调用点 = establish_new_match 段1(入口链/
# loop 兜底/商店防御/手动局开局原语四漏斗内,先于状态容器第一行写入——开局
# 种子行与职级吸收行因此落本容器自己的 run;开局原语每调一次都先弃置再新建,
# 新建就铸新的一段);入口链简报/投资环境/投资策略三分支与
# loop __init__ 的 ensure 调用 = 纯认领。run_id 的现役消费方 = journal 行归属
# (kernel run_id provider 注入面)与冲突行/结算行的局归属。
# 默认 enabled=True(用户要数据调优;写 .debug/ 不入 git,I/O <1ms 不影响备战实时)。
_RECORDER: TelemetryRecorder | None = None

_CURRENT_RUN_ID: str = ""

_CURRENT_DIFFICULTY: str = ""

# 铸造时点的对局身份 token(= StrategySession;kernel 局身份:一 session 一
# 状态容器,容器建立前即存在)。ensure_run_started 用「is 比较」判当前 open
# run 是否属于这个物理对局(不用 id——规避对象复活后 id 复用;强引用滞留
# 一个失效 session,内存代价可忽略)。None = 尚未铸造,或铸造时容器缺席
# (loop __init__ 预铸 / 重启后中途进局 ctx.cw_match=None 直达投资屏的形态)。
_RUN_SESSION: object | None = None


# ===== 落盘根装配槽 =====
# 为什么是槽:get_recorder 单例构造不传 replay_dir(缺省 DEFAULT_REPLAY_DIR,
# kernel/cw_observe 根常量块),假局档案要改指档案根原本只能私 poke
# ``_RECORDER``——与 install_obs_ports「模块级槽 + 缺省关 + 装配点显式接通」
# 同构的正规入口(方案 §4-2 落盘根装配槽申报)。缺省 None = 生产路径逐位
# 不变;测试 harness 显式接指假局档案根。换根即重建单例:recorder 单例按根
# 隔离,半途换根复用旧实例会把上一根的累积写进新根。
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

    落盘根 = :func:`set_recorder_replay_dir` 接通的装配槽值;槽缺省 None
    时走生产缺省根(kernel/cw_observe.DEFAULT_REPLAY_DIR)——两者互斥,
    槽只改根不改 enabled 等其余构造面。本单例是档案装配/计数快照的
    replay_dir 供给口(缺陷台账流写入面已随缺陷台账废弃拆除,
    recorder 不再承载任何流写入)。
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

    生产铸造统一经 :func:`ensure_run_started`(入口链在写任何
    开局遥测行前调用;直调本函数仅存在于测试)。

    局起点两件旧流伴生面已停用——①runs 兜底回填
    (sim/ledger_hooks.recover_dangling_run_summaries,写 runs 行);
    ②简报行局间缓冲补写(写 exogenous 行)。run_id 铸造/指纹日志照常
    (journal 行归属 + 构建指纹随局落日志)。
    """
    global _CURRENT_RUN_ID, _CURRENT_DIFFICULTY, _RUN_CLOSED
    _CURRENT_RUN_ID = datetime.now().strftime('run_%Y%m%d_%H%M%S')
    _CURRENT_DIFFICULTY = difficulty
    _RUN_CLOSED = False
    # 构建指纹随局落日志(`w596_equip_guards/`/`w593_equip_wear/` 方案①):局后判读把本局行为对到
    # 「哪个构建的进程」,消灭「整局构建性归零」这类跨局方差(局22 实证)。
    try:
        from sr_od.backend.build_info import get_build_fingerprint
        log.info('[cw][build] run=%s 构建指纹=%s', _CURRENT_RUN_ID,
                 get_build_fingerprint())
    except Exception as e:   # noqa: BLE001  观测件,失败不阻塞开局
        log.warning('[cw][build] 构建指纹读取失败(不阻塞): %s', e)
    return _CURRENT_RUN_ID


def ensure_run_started(owner: object, difficulty: str) -> str:
    """幂等开局:写任何本局遥测行前确保有归属本局的 open run。

    门控三分支任一成立 → 经 start_run 铸新 run(本体零改动),并在其返回后
    自赋 _RUN_SESSION token(token 赋值在 ensure 内不进 start_run——保
    start_run 签名/函数体原样,直调锁零波及);否则认领现有 open run
    原样返回(同一物理对局一段一 id)。三分支语义:

    - ``_CURRENT_RUN_ID`` 空:进程首局/重启后首铸造(治冷启动首局零行);
    - ``_RUN_CLOSED``:上局已收尾,正常开新局(跨 loop 执行必然已收尾,
      after_operation_done 全路径必达写 summary);
    - ``_RUN_SESSION is not token``:悬空 open run 防护——入口铸造后入口链
      FAIL 的 run 不收尾;新局确凿信号处状态容器被弃置重建(cw_entry_start
      ``_discard_stale_once`` + establish),新状态容器 ≠ 铸造时状态容器 → 强制
      重铸,防新局开局行盖进上次失败会话的悬空 run。

    对局身份 token(owner 归一):传 ``CurrencyWarMatch`` 取其 ``session``,
    传 session 本身原样,``None`` = 容器缺席的预铸。token 取 session 而非
    容器 / match 包装:kernel 的局身份就是 session(一 session 一状态容器),
    且它在容器建立**之前**就存在——铸号要先于容器首行(种子行在容器构造时
    即写),token 就必须是建立前即有的身份;建立前铸、建立后各认领点
    (入口链三分支 / loop __init__ 传 ctx.cw_match)归一到同一 session =
    恒等认领,created_run_id 与 loop 时点的 run 不错位。

    「继续进度」恢复路径:入口不经 establish 漏斗 → loop __init__ ensure
    见 _RUN_CLOSED 铸新段,handle_init 兜底 establish 漏斗内 ensure 再铸
    正段 = 续段语义(预铸段零 journal 行,双段代价见 skill
    sr-od-dev-currency-war references/journal.md §10)。

    生产铸造唯一调用点 = 本函数,生产调用位置 = establish_new_match 段1
    (入口链/loop 兜底/商店防御/手动局开局原语四漏斗内,先于状态容器第一行
    写入;开局原语每调一次都先弃置再新建,新建就铸新的一段);
    cw_entry_start 简报/投资环境/投资策略三分支与 cw_loop __init__ 的
    ensure 调用 = 纯认领(同 session 的 open run 已在,幂等直过不重铸)。
    返回 open run_id。

    职责边界(用户裁定):本函数只覆盖 run 领取(铸造/认领);
    遥测数据的保存 = game state 职责,state 流水装配入口 =
    kernel/cw_game_state :func:`game_state_of` 局状态容器单例建立路径(触发只钉
    该建立点;生产注入漏斗 =
    ``establish_new_match`` 状态容器建立点),run 领取层不覆盖装配。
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
    /_CURRENT_DIFFICULTY 四件。

    为什么收尾成单点(ensure 门消费簇 × 测试复位链缺口):三件套
    分散在三处生产写点(start_run 铸造 / ensure_run_started 赋 token /
    close_run 置收尾位),测试侧逐件 monkeypatch 清单漏一件即留
    跨测试残留——实证:假局 harness 局终经生产收尾位裸写
    _RUN_CLOSED=True,teardown 复位链不覆盖,后续未全簇桩化就直调
    ensure_run_started 的测试把「上局已收尾」误判为真走重铸假分支(出处:
    .debug/temp/currency_war/attacks/three_review_20260908/三审报告-第二波.md
    F1,**临时产物**待回填)。

    难度列入簇(出处:.debug/temp/currency_war/attacks/
    three_review_20260908/三审报告-第三波.md F3,**临时产物**待 ADR 回填;
    单一入口判据承本函数既有先例):_CURRENT_DIFFICULTY 由 start_run 与
    _CURRENT_RUN_ID 同语句铸造。残留病理 = 遥测内容污染,无分支翻转;
    入簇而非散点补桩 = 簇成员随写点扩员自动进复位链,防逐件补桩清单再漏。

    生产路径零调用申报:生产 run 态由 ensure_run_started → start_run →
    close_run 自洽推进(收尾位由下一局 start_run 复位),复位
    语义只属于测试 teardown,本函数禁入任何生产调用链。

    边界:只复位 run 态簇四件;_RECORDER 与落盘根槽有各自正规入口
    (func:`set_recorder_replay_dir`;decision_frame_hooks 落盘根装配槽
    零消费已停用,现役写根恒生产公式),
    teardown 按槽分立调用,职责不混。
    """
    global _CURRENT_RUN_ID, _RUN_SESSION, _RUN_CLOSED
    global _CURRENT_DIFFICULTY
    _CURRENT_RUN_ID = ''
    _RUN_SESSION = None
    _RUN_CLOSED = False
    _CURRENT_DIFFICULTY = ''


#: run 关闭位:局终收尾后,直到下一局 start_run 前,_CURRENT_RUN_ID
#: 指向已收尾的局 —— ensure_run_started 据此在下一局铸造新段
#(journal 行 run 归属的生命周期承接口)。
_RUN_CLOSED: bool = False


def close_run(result: str = "", plane_reached: int = 0,
              rounds_survived: int = 0, final_hp: int = 0,
              notes: str = "") -> None:
    """run 收尾位(局终调;**零落盘**)。

    `w603_telemetry_wiring/`:收尾置 run 关闭位 —— 此后到下一局
    start_run 前 ensure_run_started 铸新段(journal 行归属新 run_id)。
    旧局终 summary 写行已停用;形参保留
    (调用点传值面不变),值只进日志不进任何流。局终元数据的 journal
    归宿 = 局终域 match_final 行(在线接入调用,写点 = kernel
    write_match_final,收尾点 = cw_loop 3c 回大厅 / 停机兜底)。
    收尾时点先落盘流水缓冲(func:`kernel.cw_state_journal.flush_pending`):
    批量 flush 阈值之间收尾时局终行与段尾行还在内存,紧随的档案装配
    读盘会漏行(g_20260915_070645 档案缺 endgame.match_final 实证)——
    与 StateJournal.close「局终收尾 flush」设计意图对齐,丢失窗上界
    收敛到本时点。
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
    """给开了还没收尾的当前运行记录收尾,返回是否收尾了。

    消费方 = 没有主循环局终收尾点的两条路:弃置手动局容器的时候
    (``cw_strategy.discard_stale_match_container``)、手动局开局原语建新状态
    容器之前。为什么要先收尾再放下一段:``close_run`` 会把还在内存缓冲里的
    流水行写盘;不先做这一步,上一段还在缓冲里的行要等下一次写盘才落,新的一段
    开了以后就补不回来了。

    没有当前运行记录(进程里还没开过局)、或者当前运行记录已经收尾过,什么都
    不做,返回 False——两条路先后各调一次时,第二次自然落空,不重复收尾。
    """
    if not _CURRENT_RUN_ID or _RUN_CLOSED:
        return False
    close_run(result=result, notes=notes)
    return True


def run_closed() -> bool:
    """当前运行记录是否已经收尾(只读;没有运行记录 = 假)。

    消费方 = 手动局结束原语的拒绝文案:没有对局容器时要分清「还没建过对局上下文」
    和「这一段已经收过尾」。后一种不能再提示去调开局原语——结算画面在开局原语的
    受理名单里,照做会建出一个只有种子行的空段,再收一次尾就成了一个空档案。
    """
    return bool(_CURRENT_RUN_ID) and _RUN_CLOSED
