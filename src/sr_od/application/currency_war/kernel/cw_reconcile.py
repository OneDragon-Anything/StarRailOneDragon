"""tracking 对账公共层:守卫与证据链(空读守卫、截图留存证据、obs_conflict 证据链)只在本模块实现一份,
调用方都调 ``reconcile_tracking``,不各写一套——各写一套时守卫强弱不一,过渡帧的双空读会污染 tracking。
"""
from __future__ import annotations

import time
import weakref
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from cv2.typing import MatLike

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchSlot,
    BenchView,
    ChannelSig,
    DeployedView,
    GameState,
    Unit,
    bench_slot_is_unknown,
    game_state_of,
    is_opening_seed,
    unit_is_unknown,
    unknown_unit,
)
from sr_od.application.currency_war.kernel.cw_opening_hp import opening_hp_prior

# 合成特效帧态门注入槽:kernel 禁直依 obs 层,实现由 app 装配点
# (decision_assembly.install_obs_ports)注入;缺省 None = 门放行
_IS_MERGE_EFFECT_FRAME = None


def set_merge_effect_gate(fn) -> None:
    """注入合成特效帧态门实现(obs 层 ``is_merge_effect_frame``;生产装配接入点接通)。"""
    global _IS_MERGE_EFFECT_FRAME
    _IS_MERGE_EFFECT_FRAME = fn


#: 合成特效窗在一局里连续命中的时长上限(秒):门连续命中满了它,这一帧起不算窗内、照判照写。
#: 取值依据:上界要护住真的合成动画(实机量级 6~10 秒,取上端);下界要止住对局状态被门冻死
#: (实机两次读屏多隔 10~20 秒,10 秒意味着一段连续命中里至多丢一帧)。真动画实测更长就上调。
MERGE_EFFECT_FREEZE_MAX_S: float = 10.0

#: 合成特效窗连续命中的计时表,按对局会话存,做法同星级候选表 ``_STAR_GATES`` / ``_STAR_GATES_BY_ID``。
#: [索引定义] 外层键 = 对局会话对象(不可弱引用的走 id 键旁表);内层键 = ``since``(这一段连续命中的起点,
#: ``time.monotonic()`` 的读数)和 ``announced``(这一段打过超限告警),两个键都不在 = 没有起点、没告警过;
#: 取值时机 = 读口 ``is_merge_effect_window`` 被问到的时候现读现写,门判成假时一起清回。
_MERGE_FREEZE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_MERGE_FREEZE_BY_ID: dict[int, dict] = {}


def _session_side_table(session: object,
                        weak_map: weakref.WeakKeyDictionary,
                        by_id_map: dict[int, dict]) -> dict:
    """按对局会话存的旁表取口(缺失惰性建):会话可弱引用走弱引用键字典 ``weak_map``,
    否则走 id 键旁表 ``by_id_map``(驻留上限 ``_STAR_GATES_BY_ID_MAX``,超限清空只保新入)。"""
    try:
        table = weak_map.get(session)
    except TypeError:   # 不可弱引用/不可哈希对象(测试桩面)
        table = by_id_map.get(id(session))
        if table is None:
            if len(by_id_map) >= _STAR_GATES_BY_ID_MAX:
                by_id_map.clear()
            table = {}
            by_id_map[id(session)] = table
        return table
    if table is None:
        table = {}
        weak_map[session] = table
    return table


def _merge_freeze_state(session: object) -> dict:
    """合成特效窗连续命中的计时取口(按对局会话;键的含义见 ``_MERGE_FREEZE``)。"""
    return _session_side_table(session, _MERGE_FREEZE, _MERGE_FREEZE_BY_ID)


def is_merge_effect_window(screen: MatLike | None,
                           session: object | None = None) -> bool:
    """合成特效窗判定的读口:窗内 = 门命中,并且这一局里门连续命中的时长还没到上限
    (:const:`MERGE_EFFECT_FREEZE_MAX_S`)。窗内 = 星读数不可信,本帧不写观察、保 logic 逻辑态值;
    门连续命中到了上限的帧不算窗内,照判照写。``screen=None`` 或门没装配(没调过
    :func:`set_merge_effect_gate`)→ 恒 False,不动计时。``session`` = 对局会话,计时按它存;不给 = 不计时。
    """
    if screen is None or _IS_MERGE_EFFECT_FRAME is None:
        return False
    if not _IS_MERGE_EFFECT_FRAME(screen):
        if session is not None:
            _merge_freeze_state(session).clear()
        return False
    if session is None:
        return True
    state = _merge_freeze_state(session)
    now = time.monotonic()
    since = state.get('since')
    if since is None:
        state['since'] = now
        return True
    if now - since < MERGE_EFFECT_FREEZE_MAX_S:
        return True
    if not state.get('announced'):
        state['announced'] = True
        log.warning(
            f'[cw!][gs] 合成特效窗门连续命中 ≥ {MERGE_EFFECT_FREEZE_MAX_S} 秒 → 超限解冻:'
            '这一帧起照判照写(门疑似误报,或画面上有常驻内容)')
    return False


# ===== 星级抖动门(槽位锚定 + 两帧一致才采新)=====
# 星级差逐槽判定(基准 = (域,物理槽号)+同名),连续两帧候选同值才采新,缺读帧清候选重计;logic_rand 基线直采不保旧。
# 三个 verdict 前缀 = 与监控脚本 cw_star_gate_monitor.py 的契约键,任一侧改措辞 = 监控静默失配
STAR_ADOPT_RAND_BASELINE_PREFIX: str = '采新-随机态基线'
STAR_HOLD_JITTER_PREFIX: str = '保旧-星级抖动门'
STAR_HOLD_WINDOW_PREFIX: str = '保旧-合成特效窗'

_STAR_GATES: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
#: 桩面兜底第二级:不可弱引用 session 的 id 键旁表(驻留上限见下)。
_STAR_GATES_BY_ID: dict[int, dict] = {}
#: id 键旁表驻留上限(超限清空只保新入——测试桩面数量级,生产不走此路);星级候选表和合成特效窗计时表共用。
_STAR_GATES_BY_ID_MAX: int = 32


def _star_gate_pending(session) -> dict:
    """星级抖动候选态取口(局身份旁表;缺失惰性建)。"""
    return _session_side_table(session, _STAR_GATES, _STAR_GATES_BY_ID)


def _bench_read_entries(view: BenchView | None) -> list[tuple]:
    """观察视图 → 门/签名用的读条目 ``[(anchor, char_id, star, unit|None)]``。
    [索引定义] anchor = ('bench', 物理槽号 1 基,表下标+1);占用槽按视图下标升序;
    占位件槽(kind ≠ unit/empty)char_id='';星级列 0 = 未知格、1 = 占位件,只用于签名
    (门内同走「无身份 → 清候选」分支)。"""
    if view is None:
        return []
    out: list[tuple] = []
    for i, s in enumerate(view.slots):
        if s.kind == 'empty':
            continue
        u = s.unit if s.kind == 'unit' else None
        out.append((('bench', i + 1),
                    str(getattr(u, 'char_id', '') or '') if u else '',
                    int(getattr(u, 'star', 1) or 1) if u
                    else (0 if bench_slot_is_unknown(s) else 1),
                    u))
    return out


def _deployed_read_entries(view) -> list[tuple]:
    """观察视图 → 门/签名用的读条目(形态同 :func:`_bench_read_entries`)。
    [索引定义] anchor = (排 'front'|'back',排内 1 基槽号 = 子表下标+1);条目序 = 前排子表序 + 后排子表序(与观察读链拼接读序一致)。"""
    if view is None:
        return []
    out: list[tuple] = []
    for row, sub in (('front', getattr(view, 'front_slots', None)),
                     ('back', getattr(view, 'back_slots', None))):
        for i, u in enumerate(sub or []):
            if u is None:
                continue
            out.append(((row, i + 1),
                        str(getattr(u, 'char_id', '') or ''),
                        int(getattr(u, 'star', 1) or 1),
                        u))
    return out


def _apply_star_holds(reads, holds: dict[int, int]):
    """星级保旧副本(frozen 状态容器形状不可就地改写 → replace 新构造)。

    ``holds`` 键 = id(Unit 读对象),值 = 保旧星;命中读对象逐一换星,
    其余槽/行原样(同引用)。无保旧项原样返回(零拷贝快路径)。"""
    if not holds:
        return reads
    if isinstance(reads, BenchView):
        slots = [BenchSlot(kind='unit', unit=replace(s.unit, star=holds[id(s.unit)]))
                 if (s.kind == 'unit' and s.unit is not None
                     and id(s.unit) in holds) else s
                 for s in reads.slots]
        return BenchView(slots=slots, capacity=reads.capacity)
    from sr_od.application.currency_war.kernel.cw_game_state import (
        DeployedView,
    )
    front = [replace(u, star=holds[id(u)]) if id(u) in holds else u
             for u in (reads.front_slots or [])]
    back = [replace(u, star=holds[id(u)]) if id(u) in holds else u
            for u in (reads.back_slots or [])]
    return DeployedView(front_slots=front, back_slots=back)


def _gate_star_jitter(session, bench, deployed, screen, *,
                      source: str) -> tuple:
    """星级抖动门本体(语义与出处见上方门注释块):辖区 = logic_rand 以外的基线保旧;基线来源为 logic_rand 时门让路——读星直采并落披露行(verdict 前缀 = STAR_ADOPT_RAND_BASELINE_PREFIX)。
    保旧写账经 replace 副本承载,返回门后副本;单帧抖动不进 drift 判定与写回;基准侧身份未锚定(空槽/换人/占位件)或读失败侧 None 不覆盖,候选随基准作废防陈旧假确认。
    读侧已取得但基准未出现(部分缺读)= 证据中断,该基准候选清除重计;返回 (门后 bench 视图, 门后 deployed 视图)。
    """
    gs = game_state_of(session)
    pending = _star_gate_pending(session)
    frozen = is_merge_effect_window(screen, session=session)
    out: dict[str, object] = {}
    # 比较基线 = 主域席位视图现读;对账时点在 director 观察写之前,
    # 主域现值即上一帧账面
    for domain, reads, acct_field in (
            ('bench', bench, gs.bench),
            ('deployed', deployed, gs.deployed)):
        if reads is None:
            out[domain] = reads
            continue   # 读失败侧无读数无证据:候选态保持,不覆盖
        # acct_is_rand = 主域账面来源为 logic_rand,门对该基线让路(直采不保旧)
        account = acct_field.value
        acct_is_rand = acct_field.source == 'logic_rand'
        entries = (_bench_read_entries(reads) if domain == 'bench'
                   else _deployed_read_entries(reads))
        # 基线条目同构(anchor 由下标派生,身份取内嵌 Unit)。
        tracked_at: dict[tuple[str, int], object] = {
            e[0]: e[3] for e in
            (_bench_read_entries(account) if domain == 'bench'
             else _deployed_read_entries(account))}
        # 缺读 = 证据中断:本帧读侧未出现的基准清除其星级候选(两帧重计)。
        # 只清本域候选(候选键首元分域)——他域可能本帧整体读失败(None 照旧不覆盖)。
        # 不清的话候选跨缺读帧存活,同值复现帧会单帧假确认。
        _in_bench = domain == 'bench'
        _seen = {e[0] for e in entries}
        for k in [k for k in pending
                  if (k[0] == 'bench') == _in_bench
                  and (k[0], k[1]) not in _seen]:
            del pending[k]
        holds: dict[int, int] = {}   # id(读 Unit) → 保旧星
        for anchor, cid, star, unit in entries:
            # 基线条目内嵌 Unit(bench 占位件 = unit None,deployed 空槽跳过):
            # 基准上无身份走下方单元更替分支
            _acct_unit = tracked_at.get(anchor)
            if _acct_unit is None or not cid \
                    or cid != str(getattr(_acct_unit, 'char_id', '') or ''):
                # 基准上身份未锚定 = 单元更替,星级随身份直采;该基准旧候选
                # 作废(防陈旧候选对后续同名单元假确认)。
                for k in [k for k in pending
                          if k[0] == anchor[0] and k[1] == anchor[1]]:
                    del pending[k]
                continue
            _old_star = int(getattr(_acct_unit, 'star', 1) or 1)
            if star == _old_star:
                pending.pop(anchor + (cid,), None)
                continue
            key = anchor + (cid,)
            if acct_is_rand and not frozen:
                # 随机态基线门让路:读星直采不保旧、清该基准候选(陈旧候选日后会单帧假确认)、
                # 落披露行、不走两帧确认。
                # 特效窗 frozen 优先于本判定(窗内读数物理不可信,仍走保旧)。
                pending.pop(key, None)
                _conflict('star', _old_star, star, screen,
                          verdict=(f'{STAR_ADOPT_RAND_BASELINE_PREFIX}'
                                   f'(门不保旧:字段来源 logic_rand,星差按读采;'
                                   f'source={source})'),
                          source=source, char=cid,
                          slot=anchor[1], domain=anchor[0])
                continue
            if not frozen and pending.get(key) == star:
                pending.pop(key, None)   # 连续两帧同值 → 采新(读星保持)
                continue
            if not frozen:
                pending[key] = star   # 首帧差:登记候选,下帧同值才采新
            if unit is not None:
                holds[id(unit)] = _old_star   # 保旧写账:门后副本换星
            _conflict('star', _old_star, star, screen,
                      verdict=(f'{STAR_HOLD_WINDOW_PREFIX}(窗内星读不可信,不计两帧;'
                               f'source={source})' if frozen else
                               f'{STAR_HOLD_JITTER_PREFIX}(单帧差弃读,两帧一致才采新;'
                               f'source={source})'),
                      source=source, char=cid,
                      slot=anchor[1], domain=anchor[0])
        out[domain] = _apply_star_holds(reads, holds)
    return out['bench'], out['deployed']


# ===== 上阵新增未知格漂移门(旧空格锚 + 两帧同形才采新)=====
# 上阵两排的漂移若纯粹是「旧的空格上新增了未知格」(其余格子和旧值一致、没有已知格变成
# 未知或换成别人),首帧保旧、连续两帧读到同形才采;混有任何真差照旧当帧采;开局种子
# 基线不保旧直采(同星级门的让路纪律)。真来了认不出的角色、站在空槽上,与假未知读数
# 同形,所以只能延迟一帧,不能不采。候选表按对局会话存,做法同星级候选表 ``_STAR_GATES``。
#: 上阵新增未知格漂移的候选表:键 = 对局会话,值 = {'adds': 上一帧登记的、旧空格上新增
#: 未知格的锚集合}。
_DEPLOY_NEW_UNKNOWN_PENDING: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_DEPLOY_NEW_UNKNOWN_PENDING_BY_ID: dict[int, dict] = {}

#: 保旧行 verdict 前缀 = 证据行的筛选键。
DEPLOY_NEW_UNKNOWN_HOLD_PREFIX: str = '保旧-上阵新增未知格'

#: 上阵未知格入漂移签名的条目值(unknown_unit 的 (char_id, star))。
_UNKNOWN_DEPLOY_ENTRY: tuple[str, int] = ('', 1)


def _deploy_new_unknown_pending(session) -> dict:
    """上阵新增未知格漂移的候选态取口(按对局会话;缺失惰性建)。"""
    return _session_side_table(session, _DEPLOY_NEW_UNKNOWN_PENDING,
                               _DEPLOY_NEW_UNKNOWN_PENDING_BY_ID)


def _new_unknown_drift_anchors(old_kept: list[tuple],
                               new_kept: list[tuple]) -> frozenset | None:
    """上阵两排漂移的形态判定(身份旁表剔除后的两侧条目,元素 = (锚, 角色, 星, Unit)):
    漂移纯粹是「旧的空格上新增了未知格」→ 新增未知格的锚集合;没漂、或混有任何真差
    (条目值变动、条目消失、新增的不是未知格)→ None。
    [索引定义] 锚 = (排 'front'|'back', 排内 1 基物理槽号 = 子表下标 + 1)。"""
    old_by = {e[0]: (e[1], e[2]) for e in old_kept}
    new_by = {e[0]: (e[1], e[2]) for e in new_kept}
    if old_by == new_by:
        return None
    added: set = set()
    for anchor, value in new_by.items():
        old = old_by.get(anchor)
        if old == value:
            continue
        if old is not None or value != _UNKNOWN_DEPLOY_ENTRY:
            return None
        added.add(anchor)
    if set(old_by) - set(new_by):
        return None
    return frozenset(added)


def _apply_deploy_unknown_holds(view: DeployedView, anchors: frozenset) -> DeployedView:
    """保旧副本:新增未知格锚上的读数条目换回空槽(frozen 形状 → 新构造,做法同
    :func:`_apply_star_holds`)。"""

    def _row(units, row):
        return [None if (row, i + 1) in anchors and u is not None else u
                for i, u in enumerate(units or [])]

    return DeployedView(front_slots=_row(view.front_slots, 'front'),
                        back_slots=_row(view.back_slots, 'back'))


def _gate_deploy_new_unknowns(session: object, old_kept: list[tuple],
                              new_kept: list[tuple], *, seed: bool,
                              screen: MatLike | None, source: str) -> frozenset:
    """上阵新增未知格漂移门本体(语义见上方门注释块):返回本帧要保旧的锚集合
    (空集合 = 不保旧,照旧采)。首帧登记候选并落保旧披露行;第二帧同形采新并清候选;
    没漂、混有真差、或开局种子基线,候选清空照旧采。"""
    pending = _deploy_new_unknown_pending(session)
    added = _new_unknown_drift_anchors(old_kept, new_kept)
    if seed or added is None:
        pending.clear()
        return frozenset()
    if pending.get('adds') == added:
        pending.clear()
        return frozenset()
    pending['adds'] = added
    _conflict('tracking', [(e[1], e[2]) for e in old_kept],
              [(e[1], e[2]) for e in new_kept], screen,
              verdict=(f'{DEPLOY_NEW_UNKNOWN_HOLD_PREFIX}'
                       f'(单帧漂移弃读,连续两帧同形才采新;source={source})'),
              source=source)
    return added


def _old_equips_pools(account_view) -> dict[str, list[list[str]]]:
    """主域席位视图的装备池(char_id → 按表序的 equips 队列)。
    对账续接用:观察写若整批替换主域,动作链写入的装备会被新读的空 equips 冲掉,
    现账按 char_id 组池、新读按序续接(同名多副本逐个配对消耗,次序无关)。"""
    if account_view is None:
        return {}
    if hasattr(account_view, 'slots'):   # BenchView
        items = [s.unit if getattr(s, 'kind', None) == 'unit' else None
                 for s in account_view.slots]
    else:                                 # DeployedView(子表拼接序)
        items = list(account_view.front_slots or []) \
            + list(account_view.back_slots or [])
    pools: dict[str, list[list[str]]] = {}
    for u in items:
        if u is None:
            continue
        cid = str(getattr(u, 'char_id', '') or '')
        if cid:
            pools.setdefault(cid, []).append(list(u.equips or []))
    return pools


def _unknown_entry_equips_by_slot(account_view) -> dict[tuple[str, int], list[str]]:
    """现值里未知条目名下的装备,按格子归集。这些装备是带强制参数穿到这一格的,跟着格子走、不认角色名。
    [索引定义] 键 = ('front'|'back', 排内 1 基物理槽号 = 子表下标 + 1);值 = 该格未知条目的 equips;
    取值时机 = 对账续接那一刻的现值。"""
    out: dict[tuple[str, int], list[str]] = {}
    for row, sub in (('front', getattr(account_view, 'front_slots', None)),
                     ('back', getattr(account_view, 'back_slots', None))):
        for i, u in enumerate(sub or []):
            if unit_is_unknown(u) and (u.equips or []):
                out[(row, i + 1)] = list(u.equips)
    return out


def _unknown_entry_corner_by_slot(account_view) -> dict[tuple[str, int], str]:
    """现值里未知条目名下的左上角件,按格子归集(:func:`_unknown_entry_equips_by_slot`
    的左上角件伴生;带强制参数把骇客改件穿到未知格时它同样跟着格子走、不认角色名)。
    [索引定义] 键 = ('front'|'back', 排内 1 基物理槽号 = 子表下标 + 1);值 = 该格未知条目的 corner_equip;
    取值时机 = 对账续接那一刻的现值。"""
    out: dict[tuple[str, int], str] = {}
    for row, sub in (('front', getattr(account_view, 'front_slots', None)),
                     ('back', getattr(account_view, 'back_slots', None))):
        for i, u in enumerate(sub or []):
            if unit_is_unknown(u) and getattr(u, 'corner_equip', None):
                out[(row, i + 1)] = u.corner_equip
    return out


def _old_corner_pools(account_view) -> dict[str, list[str]]:
    """主域席位视图的左上角件池(char_id → 按表序的件名队列);纪律 = :func:`_old_equips_pools`
    同族:观察写若整批替换主域,现账按 char_id 组池、新读按序续接(同名多副本逐个配对消耗)。"""
    if account_view is None:
        return {}
    if hasattr(account_view, 'slots'):   # BenchView
        items = [s.unit if getattr(s, 'kind', None) == 'unit' else None
                 for s in account_view.slots]
    else:                                 # DeployedView(子表拼接序)
        items = list(account_view.front_slots or []) \
            + list(account_view.back_slots or [])
    pools: dict[str, list[str]] = {}
    for u in items:
        if u is None:
            continue
        cid = str(getattr(u, 'char_id', '') or '')
        corner = getattr(u, 'corner_equip', None)
        if cid and corner:
            pools.setdefault(cid, []).append(corner)
    return pools


def _continue_equips_bench(account_view, view: BenchView | None, *,
                          restore: Mapping | None = None) -> BenchView | None:
    """对账合并语义·bench 侧:主域现账 equips 按 char_id 续接到新读视图的 unit 槽
    (frozen 形状 → replace 新构造)。新读自带的非空 equips(画面真值)优先保留
    不覆盖;旧有新无(角色离场)自然丢弃。续接副本随返回值返回,同帧状态容器
    观察写端消费同一副本。restore = 这一格认不出之前名下的装备,按格子续接,先于按名字的装备池。"""
    if view is None:
        return None
    pools = _old_equips_pools(account_view)
    slots = []
    for i, s in enumerate(view.slots):
        if (s.kind == 'unit' and s.unit is not None
                and not (s.unit.equips or [])):
            eq = (restore or {}).get(('bench', i + 1))
            if eq:
                s = BenchSlot(kind='unit',
                              unit=replace(s.unit, equips=list(eq)))
            else:
                eq = pools.get(s.unit.char_id)
                if eq:
                    s = BenchSlot(kind='unit',
                                  unit=replace(s.unit, equips=eq.pop(0)))
        slots.append(s)
    return BenchView(slots=slots, capacity=view.capacity)


def _continue_equips_deployed(account_view, view, *,
                             restore: Mapping | None = None,
                             corner_restore: Mapping | None = None):
    """对账合并语义·deployed 侧:主域现账 equips 与左上角件(``corner_equip``)续接到新读视图
    (frozen replace,槽位 = 子表下标原位);续接副本随返回值交 director
    同帧观察写主域(读链 deployed 装备恒空读,不造假值)。
    未知条目名下的装备按格子续接:新读同一格还是未知 → 照抄,认出了角色 → 接到它名下,空了 → 丢掉;
    restore(身份旁表给的、按格子接的装备)排在它前面,两者都先于按名字的装备池。
    左上角件同一纪律、同样三个来源(身份旁表按格子给的 → 未知条目名下按格子接的 → 按角色名的池),
    只在上场位续接;新读那一格已认出左上角件(有值)就不接,备战席不接(左上角件不进备战席)。"""
    if view is None:
        return None
    from sr_od.application.currency_war.kernel.cw_game_state import (
        DeployedView,
    )
    pools = _old_equips_pools(account_view)
    by_slot = _unknown_entry_equips_by_slot(account_view)
    corner_pools = _old_corner_pools(account_view)
    corner_by_slot = _unknown_entry_corner_by_slot(account_view)

    def _row(units, row):
        out = []
        for i, u in enumerate(units or []):
            if u is not None and not (getattr(u, 'equips', None) or []):
                anchor = (row, i + 1)
                eq = [*(restore or {}).get(anchor, ()),
                      *by_slot.get(anchor, ())]
                if not eq:
                    pool = pools.get(str(getattr(u, 'char_id', '') or ''))
                    if pool:
                        eq = pool.pop(0)
                if eq:
                    u = replace(u, equips=list(eq))
            if u is not None and not getattr(u, 'corner_equip', None):
                anchor = (row, i + 1)
                corner = ((corner_restore or {}).get(anchor)
                          or corner_by_slot.get(anchor))
                if not corner:
                    pool = corner_pools.get(
                        str(getattr(u, 'char_id', '') or ''))
                    if pool:
                        corner = pool.pop(0)
                if corner:
                    u = replace(u, corner_equip=corner)
            out.append(u)
        return out

    return DeployedView(front_slots=_row(view.front_slots, 'front'),
                        back_slots=_row(view.back_slots, 'back'))


# ===== 身份旁表(某一格认不出之前的样子)=====
# 对账层的识别过渡记录,和星级抖动门的候选表同一族,不是对局事实的第二个载体:只记对局状态里
# 没有位置的两样——某一格认不出之前是谁、备战席未知格名下挂着的装备;每一条只有两个去处,
# 那一格认出来时写回对局状态,或者删掉。规则出处 game-state.md「读不到就不写」的例外(格子的身份)。


@dataclass(frozen=True)
class _IdentitySidecar:
    """某一格认不出之前的样子。prev = 认不出之前的 Unit(从开局就没认出过 = None);
    extra_equips = 备战席未知格名下挂着的装备(带强制参数把带装备的未知条目拖回备战席时转存进来的)。"""

    prev: Unit | None
    extra_equips: tuple[str, ...] = ()


#: 身份旁表,按对局状态对象存。GameState 不可哈希,进不了弱引用键字典:外层用 id 当键,
#: 另挂一条弱引用,对局状态对象回收时清掉它那一张。
#: [索引定义] 外层键 = id(GameState);内层键 = 格子 ('bench', 备战席 1 基物理槽号) /
#: ('front'|'back', 排内 1 基物理槽号);取值时机 = 对账逐格比与带强制参数的记账写入那一刻。
_IDENTITY_SIDECAR: dict[int, dict[tuple[str, int], _IdentitySidecar]] = {}
_IDENTITY_SIDECAR_REFS: dict[int, weakref.ref] = {}


def identity_sidecar_of(gs: GameState) -> dict[tuple[str, int], _IdentitySidecar]:
    """身份旁表取口(按对局状态对象;缺失惰性建,对局状态对象回收时随它清掉)。"""
    key = id(gs)
    side = _IDENTITY_SIDECAR.get(key)
    if side is None:
        side = {}
        _IDENTITY_SIDECAR[key] = side
        # 回调抱着两个字典对象本身,不经过模块全局(解释器退出时模块全局先被清空)
        _IDENTITY_SIDECAR_REFS[key] = weakref.ref(
            gs, lambda _ref, k=key, table=_IDENTITY_SIDECAR,
            refs=_IDENTITY_SIDECAR_REFS: (table.pop(k, None), refs.pop(k, None)))
    return side


def move_identity_sidecar(gs: GameState, src: tuple[str, int],
                          dst: tuple[str, int], *,
                          carry_equips: Sequence[str] = ()) -> None:
    """带强制参数拖动未知条目以后搬身份旁表的条目:起点和终点两条互换(没有的当空)。
    carry_equips = 随条目转存进终点那一条 extra_equips 的装备(上场未知条目带着装备回到备战席时传
    它的 equips:备战席未知格的形状里没有放装备的地方);这一局还没有旁表、又没有要转存的装备 = 不动。
    [索引定义] src / dst = 格子 (域, 槽号),域取 'bench' / 'front' / 'back',槽号 = 该域 1 基物理槽号,
    取值时机 = 记账那一刻参数里的槽位号。"""
    side = _IDENTITY_SIDECAR.get(id(gs))
    if side is None:
        if not carry_equips:
            return
        side = identity_sidecar_of(gs)
    moved = side.pop(src, None)
    swapped = side.pop(dst, None)
    if carry_equips:
        moved = _IdentitySidecar(
            prev=moved.prev if moved is not None else None,
            extra_equips=(*(moved.extra_equips if moved is not None else ()),
                           *carry_equips))
    if moved is not None:
        side[dst] = moved
    if swapped is not None:
        side[src] = swapped


def drop_identity_sidecar(gs: GameState, *anchors: tuple[str, int]) -> None:
    """带强制参数卖出未知条目、开件以后删身份旁表的条目(东西离席)。
    [索引定义] anchors = 格子 (域, 槽号),域取 'bench' / 'front' / 'back',槽号 = 该域 1 基物理槽号,
    取值时机 = 记账那一刻参数里的槽位号。"""
    side = _IDENTITY_SIDECAR.get(id(gs))
    if side is None:
        return
    for anchor in anchors:
        side.pop(anchor, None)


# ===== 逐格比(身份读不出 / 身份恢复)与一帧保守未知 =====

#: 逐格比证据判词前缀。
IDENTITY_UNREADABLE_PREFIX: str = '身份读不出'
IDENTITY_RESTORED_PREFIX: str = '身份恢复'

_ROW_CN: dict[str, str] = {'bench': '备战席', 'front': '前排', 'back': '后排'}

#: 逐格状态里「这一格没有东西」:空槽,或视图短到够不着这一格。
_ABSENT: tuple = ('empty', None, '')


def _bench_slot_states(view: BenchView | None) -> dict[tuple[str, int], tuple]:
    """备战席视图逐格状态,空格不入表(缺键 = 空格)。
    [索引定义] 键 = ('bench', 备战席 1 基物理槽号 = 表下标 + 1);
    值 = (状态, 角色 | None, 物品名),状态 ∈ unknown / unit / item。"""
    out: dict[tuple[str, int], tuple] = {}
    for i, s in enumerate(view.slots if view is not None else []):
        if bench_slot_is_unknown(s):
            out[('bench', i + 1)] = ('unknown', None, '')
        elif s.kind == 'unit':
            out[('bench', i + 1)] = ('unit', s.unit, '')
        elif s.kind != 'empty':
            out[('bench', i + 1)] = ('item', None, str(s.item or ''))
    return out


def _deployed_slot_states(view) -> dict[tuple[str, int], tuple]:
    """上阵视图逐格状态,空槽不入表(形态同 :func:`_bench_slot_states`)。
    [索引定义] 键 = (排 'front'|'back', 排内 1 基物理槽号 = 子表下标 + 1)。"""
    out: dict[tuple[str, int], tuple] = {}
    for row, sub in (('front', getattr(view, 'front_slots', None)),
                     ('back', getattr(view, 'back_slots', None))):
        for i, u in enumerate(sub or []):
            if u is not None:
                out[(row, i + 1)] = ('unknown' if unit_is_unknown(u)
                                     else 'unit', u, '')
    return out


def _unit_desc(u: Unit) -> str:
    """证据判词里的角色写法:名字★星级[装备:件名,件名][左上角:件名](两处为空各不带对应方括号)。"""
    corner = getattr(u, 'corner_equip', None)
    return (f'{u.char_id}★{u.star}'
            + (f'[装备:{",".join(u.equips)}]' if u.equips else '')
            + (f'[左上角:{corner}]' if corner else ''))


def _conservative_unknown_bench(account_view: BenchView | None,
                                view: BenchView | None) -> BenchView | None:
    """一帧保守未知·bench 侧:新读有未知格、却一个认出的角色都没有,而现值里有认出的角色落在
    新读是空格的格子上 → 那些格子这一帧写未知,不写空格。这种帧多半是过渡帧,卡片还没画出来,
    写空格正是要把认得出的角色记丢。最多持续一帧:下一帧那一格现值已是未知,本条不再触发。"""
    if view is None or account_view is None:
        return view
    slots = view.slots
    if not any(bench_slot_is_unknown(s) for s in slots):
        return view
    if any(s.kind == 'unit' and s.unit is not None and s.unit.char_id
           for s in slots):
        return view
    out = []
    for i, s in enumerate(slots):
        cur = account_view.slots[i] if i < len(account_view.slots) else None
        if s.kind == 'empty' and cur is not None and cur.kind == 'unit' \
                and cur.unit is not None and cur.unit.char_id:
            s = BenchSlot(kind='unknown')
        out.append(s)
    return BenchView(slots=out, capacity=view.capacity)


def _conservative_unknown_deployed(account_view, view):
    """一帧保守未知·deployed 侧(规则同 :func:`_conservative_unknown_bench`,上阵两排算一侧)。"""
    if view is None or account_view is None:
        return view
    new_rows = (('front', view.front_slots), ('back', view.back_slots))
    if not any(unit_is_unknown(u) for _row, sub in new_rows for u in (sub or [])):
        return view
    if any(u is not None and u.char_id
           for _row, sub in new_rows for u in (sub or [])):
        return view

    def _row(cur_sub, new_sub):
        out = []
        for i, u in enumerate(new_sub or []):
            cur = (cur_sub or [])[i] if i < len(cur_sub or []) else None
            if u is None and cur is not None and cur.char_id:
                u = unknown_unit()
            out.append(u)
        return out

    return DeployedView(
        front_slots=_row(account_view.front_slots, view.front_slots),
        back_slots=_row(account_view.back_slots, view.back_slots))


def _settle_identity(sidecar: dict, domain: str, account_view, view, screen,
                     source: str) -> tuple[frozenset, dict, dict]:
    """对账逐格比(现值和新读按格子对齐),返回 (不算差异的格子, 要接到新读同一格的装备, 要接到
    新读同一格的左上角件)。
    现值已知、新读未知 → 不算「对账纠漂」,旁表记下现值,判词「身份读不出」(告警级日志);
    现值未知、新读认出角色 → 不算差异,旁表条目按名字定接不接旧装备与左上角件后删掉,判词「身份恢复」
    (装备与左上角件同判:新读那一格已带着就不接,名字对不上才丢);
    现值未知、新读也未知 → 不算差异,条目留着;现值未知、新读是空格或物品 → 东西离席,不算差异,条目删掉;
    其余格子两侧都不是未知 → 条目已陈旧,顺手清掉。新读是 None(这一域这一帧没读)= 不动。
    [索引定义] 格子 = (域, 槽号),域取 'bench' / 'front' / 'back',槽号 = 该域 1 基物理槽号;
    装备表的键同上,值 = 接到新读那一格角色名下的件名;左上角件表的值 = 件名(每格至多一件)。"""
    if view is None:
        return frozenset(), {}, {}
    states_of = _bench_slot_states if domain == 'bench' else _deployed_slot_states
    cur = states_of(account_view)
    new = states_of(view)
    excluded: set[tuple[str, int]] = set()
    restore: dict[tuple[str, int], list[str]] = {}
    corner_restore: dict[tuple[str, int], str] = {}
    for anchor in list(new) + [a for a in cur if a not in new]:
        c_state, c_unit, c_item = cur.get(anchor, _ABSENT)
        n_state, n_unit, _ = new.get(anchor, _ABSENT)
        where = f'{_ROW_CN[anchor[0]]}{anchor[1]}'
        if c_state == 'unknown':
            if n_state == 'unknown':
                excluded.add(anchor)   # 不算差异,旁表条目留着
                continue
            excluded.add(anchor)
            entry = sidecar.pop(anchor, None)
            if n_state == 'unit' and n_unit is not None:
                equips: list[str] = []
                corner: str | None = None
                note = ''
                if entry is not None:
                    prev_matched = (entry.prev is not None
                                    and entry.prev.char_id == n_unit.char_id)
                    if not (n_unit.equips or []):
                        if entry.prev is None:
                            equips = list(entry.extra_equips)
                        elif prev_matched:
                            equips = [*entry.prev.equips, *entry.extra_equips]
                        else:
                            # 认不出期间游戏可能在一排里自己重排过,这一格换了人
                            note = ';旧装备未接续'
                    # 左上角件与装备同判:新读那一格已认出(有值)就不接;名字对得上才接
                    if not getattr(n_unit, 'corner_equip', None) and prev_matched \
                            and getattr(entry.prev, 'corner_equip', None):
                        corner = entry.prev.corner_equip
                if equips:
                    restore[anchor] = equips
                if corner:
                    corner_restore[anchor] = corner
                verdict = (f'{IDENTITY_RESTORED_PREFIX}:{where} 未知 → '
                           f'{_unit_desc(n_unit)}{note}')
                log.info(f'[cw][{source}] {verdict}')
                _conflict('identity', '未知', _unit_desc(n_unit), screen,
                          verdict=verdict, source=source,
                          slot=anchor[1], domain=anchor[0])
            elif entry is not None:
                log.info(f'[cw][{source}] 未知格离席:{where}')
            continue
        if n_state == 'unknown':
            if c_state == 'unit' and c_unit is not None and c_unit.char_id:
                excluded.add(anchor)
                sidecar[anchor] = _IdentitySidecar(prev=c_unit)
                old_desc = _unit_desc(c_unit)
            elif c_state == 'item':
                excluded.add(anchor)
                old_desc = c_item
            else:
                continue
            verdict = (f'{IDENTITY_UNREADABLE_PREFIX}:{where} {old_desc} → 未知')
            log.warning(f'[cw!][{source}] {verdict}')
            _conflict('identity', old_desc, '未知', screen, verdict=verdict,
                      source=source, slot=anchor[1], domain=anchor[0])
            continue
        sidecar.pop(anchor, None)   # 两侧都不是未知:这一格的条目已陈旧
    return frozenset(excluded), restore, corner_restore


def _fmt_drift_entry(domain: str, entry: tuple[str, int]) -> str:
    """纠漂行条目的打印形态:无身份条目译成可读词(bench:``('',0)`` = 未知格、
    ``('',1)`` = 占位件;上阵:``('',1)`` = 上场未知格),有身份条目照
    ``(char_id, star)`` 原样。只改日志呈现,漂移基准的比较结构(元组)不动。"""
    cid, star = entry
    if cid:
        return repr(entry)
    if star == 0:
        return '未知格'
    if star == 1:
        return '占位件' if domain == 'bench' else '未知格'
    return repr(entry)


def _fmt_drift_entries(domain: str, entries: list[tuple[str, int]]) -> str:
    """纠漂行条目列表的打印形态(逐条过 :func:`_fmt_drift_entry`;空表照旧打 ``[]``)。"""
    return '[' + ', '.join(_fmt_drift_entry(domain, e) for e in entries) + ']'


def reconcile_tracking(session, bench: BenchView | None,
                       deployed, screen=None, *,
                       source: str = 'reconcile', ctx=None,
                       ) -> tuple[bool, BenchView | None, object]:
    """tracking 对账统一入口:新 SIFT 读 vs 旧 session tracking,守卫后写回;空视图 = 空读,可触发双空读守卫/清账。
    双空读守卫 = 新读双空 + 前值非空 → 保旧不写(空读是读失败不是「板真没了」);新旧不一致 → obs_conflict + [cw!] 日志,一致 → 静默;写回前过星级抖动门与特效窗冻结(经 ``set_merge_effect_gate`` 注入,缺省关)。
    两域按现账来源各看各的:某域现账还是开局种子(:func:`is_opening_seed`,对局中途重建上下文后的猜测基线),该域差异按随机态规范(game-state.md §4)算预期内覆盖——采新、装备续接、锚定照常,但不落「对账纠漂」告警行、不产冲突证据,改落一行 info 披露;非种子域照旧告警。
    带未知格的三条(规则出处 game-state.md §6):某一格一边已知一边未知不算纠漂,另记「身份读不出」/「身份恢复」;
    新读有未知格却一个认出的角色都没有时,现值里认出的角色所在的空格这一帧写未知;未知条目名下的装备按格子续接。
    上阵两排的漂移若纯粹是「旧的空格上新增了未知格」(其余格子和旧值一致、没有已知格变成未知或换成别人),
    首帧保旧(:const:`DEPLOY_NEW_UNKNOWN_HOLD_PREFIX` 披露行)、连续两帧读到同形才采;混有任何真差照旧当帧采;
    开局种子基线不保旧直采。真来了认不出的角色、站在空槽上,与假未知读数同形,只能延迟一帧,不能不采。
    返回 ``(是否写回, 门后 bench 视图, 门后 deployed 视图)``,门后副本供同帧观察写端消费;False 仅双空读守卫与 session None 两处早退,门保旧仍属写回。
    """
    if session is None:
        return False, bench, deployed
    # 现账基准 = 主域席位视图(GameState.bench/deployed)。bench 视图条目:
    # unit 才有身份,未知格以 ('',0)、占位件以 ('',1) 入漂移基准;deployed 条目 = Unit
    _gs = game_state_of(session)
    # 种子基线位(按域各看各的):现账还是开局种子 = 对局中途重建上下文后的猜测基线
    b_seed = is_opening_seed(_gs.bench)
    d_seed = is_opening_seed(_gs.deployed)
    old_b_entries = _bench_read_entries(_gs.bench.value)
    old_d_entries = _deployed_read_entries(_gs.deployed.value)
    old_b = [(e[1], e[2]) for e in old_b_entries]
    old_d = [(e[1], e[2]) for e in old_d_entries]
    _bench_entries = _bench_read_entries(bench)
    _dep_entries = _deployed_read_entries(deployed)
    # 仅两侧均已采样(均非 None)时才判「双空读」:一侧为 None 表示该侧未读(例如商店开着时不读上场位),
    # 不能和另一侧空读合并当成过渡帧。
    if (bench is not None and deployed is not None
            and not _bench_entries and not _dep_entries and (old_b or old_d)):
        _old_desc = (f'{_fmt_drift_entries("bench", old_b)}|'
                     f'{_fmt_drift_entries("deployed", old_d)}')
        log.warning(f'[cw!][{source}] 对账跳过:SIFT 双空读(疑过渡帧)+前值非空'
                    f'({_old_desc}) → 保旧主域')
        _conflict('tracking', f'{old_b}|{old_d}', '[]|[]', screen,
                  verdict='保旧-双空读守卫(疑SIFT过渡帧)', source=source)
        # 双空读 = 全帧无读证据,星级候选与上阵新增未知格候选一并清除(守卫早退绕过两道门,
        # 候选若存活,缺读后同值复现帧会单帧假确认)
        _star_gate_pending(session).clear()
        _deploy_new_unknown_pending(session).clear()
        return False, bench, deployed
    # 星级抖动门:门后副本供纠漂判定与同帧观察写端——保旧值与账面一致,
    # 单帧抖动不产「对账纠漂」噪声行
    bench, deployed = _gate_star_jitter(session, bench, deployed, screen,
                                        source=source)
    # 一帧保守未知 → 逐格比(身份旁表) → 剔除不算差异的格子再比签名
    bench = _conservative_unknown_bench(_gs.bench.value, bench)
    deployed = _conservative_unknown_deployed(_gs.deployed.value, deployed)
    sidecar = identity_sidecar_of(_gs)
    excl_b, restore_b, corner_restore_b = _settle_identity(
        sidecar, 'bench', _gs.bench.value, bench, screen, source)
    excl_d, restore_d, corner_restore_d = _settle_identity(
        sidecar, 'deployed', _gs.deployed.value, deployed, screen, source)
    _d_old_kept = [e for e in old_d_entries if e[0] not in excl_d]
    _d_new_kept = [e for e in _deployed_read_entries(deployed)
                   if e[0] not in excl_d]
    new_b = [(e[1], e[2]) for e in _bench_read_entries(bench)
             if e[0] not in excl_b]
    new_d = [(e[1], e[2]) for e in _d_new_kept]
    old_b = [(e[1], e[2]) for e in old_b_entries if e[0] not in excl_b]
    old_d = [(e[1], e[2]) for e in _d_old_kept]
    b_drifted = bench is not None and old_b != new_b
    d_drifted = deployed is not None and old_d != new_d
    if deployed is not None:
        # 门在上阵域每张有读的帧都问(不只在漂移帧):干净读走门内「没漂 → 清候选」,
        # 洗掉过期候选——候选只在漂移帧登记时,幻影 → 干净读 → 幻影复现会被旧候选
        # 当成连续第二帧采新,「连续两帧」退化成「见过两帧即采」
        _hold = _gate_deploy_new_unknowns(session, _d_old_kept, _d_new_kept,
                                          seed=d_seed, screen=screen,
                                          source=source)
        if _hold:
            deployed = _apply_deploy_unknown_holds(deployed, _hold)
            new_d = [(e[1], e[2]) for e in _deployed_read_entries(deployed)
                     if e[0] not in excl_d]
            d_drifted = old_d != new_d
    drifted = b_drifted or d_drifted
    if bench is not None:
        # 装备续接(bench 侧):主域现账 equips 池按 char_id 续接到新读视图,
        # 续接副本随返回值交 director 同帧观察写主域
        bench = _continue_equips_bench(_gs.bench.value, bench,
                                       restore=restore_b)
        try:
            # 锚定写点:屏幕真值对账成功(守卫全过 + bench 侧有读)即置「已观察」
            # (策略商店门放行;bench 读失败/双空读守卫不走此处 = 保持未观察)。
            # best-effort:置位失败不阻断对账主链。
            game_state_of(session).write_logic(
                game_state_of(session).tracked_account_observed, True,
                produced_by=f'reconcile_tracking:{source}',
                evidence='observation_anchor',
                sig=ChannelSig(family='logic_action',
                               actor='CwReconcile', mode='compute'))
            # 锚定标志同点置位(两标志同一成功条件,不新增判断分支):对账成功 = 本局首次备战锚定完成,
            # 未锚定期「状态容器逻辑写走随机态」通道规则自此解除;失败走 except = 两标志同不置位。
            # 生产唯一置位写点 = 此处(测试/直构域走直赋专口)。
            game_state_of(session).prep_anchored = True
        except Exception as _e:  # noqa: BLE001  观察态置位不阻断对账
            log.warning(f'[cw!][{source}] 观察态置位失败(不阻断): {_e}')
    if deployed is not None:
        # 装备续接(deployed 侧):续接副本随返回值交 director 同帧观察写主域
        deployed = _continue_equips_deployed(_gs.deployed.value, deployed,
                                             restore=restore_d,
                                             corner_restore=corner_restore_d)
    if drifted:
        # 纠漂行按域判漂呈现:只打真漂的域(没漂的域整行打出 = 让人对着相同两串找差异);
        # 未读域(None,商店开着不读上阵位)打「未读」不打空读——空读与「上阵名单真丢」不可分辨
        # (match-8-1 第 6 节第 9 条误导形态)。
        # 种子基线域单独分流:开局种子被读屏覆盖 = 随机态规范 §4 的预期内覆盖,降级
        # info 披露行,不进告警行、不产冲突证据;非种子域照旧告警。
        warn_parts: list[str] = []
        seed_parts: list[str] = []
        unread_notes: list[str] = []
        if b_drifted:
            (seed_parts if b_seed else warn_parts).append(
                f'bench {_fmt_drift_entries("bench", old_b)}→'
                f'{_fmt_drift_entries("bench", new_b)}')
        elif bench is None:
            unread_notes.append('bench 未读')
        if d_drifted:
            (seed_parts if d_seed else warn_parts).append(
                f'deployed {_fmt_drift_entries("deployed", old_d)}→'
                f'{_fmt_drift_entries("deployed", new_d)}')
        elif deployed is None:
            unread_notes.append('deployed 未读')
        # 未读注记跟随实际有漂的那一行:只有种子域漂 → 跟 info 行;有非种子域漂 → 跟告警行
        if unread_notes:
            (warn_parts if warn_parts else seed_parts).extend(unread_notes)
        if seed_parts:
            log.info(f'[cw][{source}] 开局种子基线被读屏覆盖,对账采新不告警:'
                     f'{" |".join(seed_parts)}')
        if warn_parts:
            log.warning(f'[cw!][{source}] 对账纠漂(read≠主域):{" |".join(warn_parts)}')
            _conflict('tracking', f'{old_b}|{old_d}', f'{new_b}|{new_d}', screen,
                      verdict='采新-对账纠漂(SIFT 实读)', source=source)
    return True, bench, deployed


def reconcile_hp(session, new_hp: int | None, screen=None, *,
                 source: str = 'read_game_state') -> tuple[int | None, bool]:
    """hp 对账统一入口(简化形态):读不到走开局初值表先验,真值帧直传;session None = 离线/测试只透传。
    返回 (决策用 hp, 是否真读):真值帧 = (新读, True);读不到 = (先验或 None, False)——诚实未知。
    """
    if new_hp is None:
        # 开局全无真值 → 初值表先验:基础 82、「开局不利」62,无实证档 → None。
        # 先验非真读(readable=False),真值帧到达即被观察覆盖。
        # 三先验输入全读状态容器(briefing 写端直入 gs.enemy_affixes/selected_difficulty/enemy_difficulty)
        prior = (opening_hp_prior(
            game_state_of(session).enemy_affixes.value,
            (game_state_of(session).selected_difficulty.value or '')
            if session is not None else '',
            game_state_of(session).enemy_difficulty.value)
            if session is not None else None)
        if prior is not None:
            log.info(f'[cw][{source}] hp 开局无真值 → 初值表先验 {prior}'
                     f'(词缀={sorted(set(game_state_of(session).enemy_affixes.value or []))};'
                     f',readable=False,真值帧到达即被覆盖)')
            return prior, False
        return None, False   # 无实证档(其他难度/未读到难度)→ None 诚实未知
    return new_hp, True


def _conflict(field: str, old, new, screen, *, verdict: str, source: str,
              **ctx) -> None:
    """obs_conflict 封装(best-effort,导入失败/异常不阻塞)。**ctx 透传(如 char=)。"""
    try:
        from sr_od.application.currency_war.kernel.cw_observe import obs_conflict
        obs_conflict(field, old, new, screen, verdict=verdict, source=source, **ctx)
    except Exception:  # noqa: BLE001  留存证据 best-effort
        pass
