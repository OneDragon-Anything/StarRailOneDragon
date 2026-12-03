"""tracking 对账公共层(观察冲突审计 P0 #12)。

tracking 对账的守卫与证据链只在本模块实现一份(空读守卫、截图留存证据、obs_conflict 证据链)。
调用方都调 ``reconcile_tracking``,不各写一套——各写一套时守卫强弱不一,过渡帧的双空读会污染 tracking。
"""
from __future__ import annotations

import weakref
from dataclasses import replace

from cv2.typing import MatLike

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchSlot,
    BenchView,
    ChannelSig,
    game_state_of,
)

# (下行守卫标定常量 HP_REAL_JUMP_CONFLICT/HP_LOSS_CAP_P100_BY_NODE/
#  HP_SUSPECT_*/HP_ZERO_LOSS_NODE_TYPES 随守卫删除——cw_registry 标定面
#  失去消费方,标定段归属复核归 docstring 桶。)
from sr_od.application.currency_war.kernel.cw_opening_hp import opening_hp_prior

# 合成特效帧态门注入槽(分包依赖矩阵禁 kernel→obs 直依):kernel 只持槽位,
# 实现由 app 装配点(decision_assembly.install_obs_ports)从 obs 层注入。
# 缺省关(None)= 门放行,回退直接走「连续 2 次确认采新」——与门函数自身
# 「screen=None → False 不拦」的 best-effort 语义同向,不引入新故障面。
_IS_MERGE_EFFECT_FRAME = None


def set_merge_effect_gate(fn) -> None:
    """注入合成特效帧态门实现(obs 层 ``is_merge_effect_frame``;生产装配接入点接通)。"""
    global _IS_MERGE_EFFECT_FRAME
    _IS_MERGE_EFFECT_FRAME = fn


def is_merge_effect_window(screen: MatLike | None) -> bool:
    """合成特效窗判定读口(P3-10 批次二复审):观察消费前的窗内统一判别口。

    复用 ``_IS_MERGE_EFFECT_FRAME`` 注入槽(生产装配接入点 =
    decision_assembly.install_obs_ports 注入 obs 层 ``is_merge_effect_frame``——
    与 star 回退帧态门是同一特效窗物理事实的两个消费口)。``screen=None`` 或
    槽缺省关(未装配)恒 False = 核对放行,与既有门 best-effort 语义同向,
    不引入新故障面;注入后 True = 窗内星读数物理不可信,消费方顺延核对
    (本帧不写观察、保 logic 逻辑态值,下帧干净帧实读覆盖)。
    """
    if screen is None or _IS_MERGE_EFFECT_FRAME is None:
        return False
    return bool(_IS_MERGE_EFFECT_FRAME(screen))


# ===== 星级抖动门(槽位锚定 + 两帧一致才采新)=====
# 病灶(run_20260915_054718 §5/§8 候选2):同名多星单元并存(bench 同名
# 1/2/3★ 三副本)时 read_star 星级-槽位映射逐帧抖动(不死途 3★→1★,
# episode ×3 全部「连续 2 帧」形态),「回退即采新」让单帧抖动直进
# 主账 → 3★ 合成判断与 buy_expect 对账被污染(3★ 合成线整局
# 未落地实证)。修法两层正交:
# 1. **槽位锚定**:星级差逐槽判定,对位基准 = (域,物理槽号) + 规范名同名——
#    bench 基准 = 槽位表下标+1;deployed 基准 = (排,排内槽号),排与槽号
#    由视图子表下标派生(比较基线 = 主域席位视图)。
#    基准上身份变换(空槽落新单元/换人)= 单元更替事实,星级随身份直采。
# 2. **两帧一致才采新**:基准上星读 ≠ 主域现值 = 候选(保旧写账 + 抖动
#    台账行 surface='star');连续两帧候选同值才采新(升/降同门,银狼
#    升费形态无豁免)。「连续」以基准每帧在-read 为前提:候选基准在本帧
#    读侧未出现(部分缺读)或整帧双空读(守卫早退)即清除其候选——
#    缺读 = 证据中断,两帧重计;候选跨缺读帧存活会把门击穿成「隔缺读
#    帧两读一致即采新」的同值单帧假确认。合成特效窗内读数物理不可信:
#    保旧且不登记候选、不确认(冻结非清零,帧态维,与时间维
#    两帧门正交)。
# 3. **辖区 = 对 logic_rand 以外的基线保旧**:比较基线取主域 Field 现值,
#    其来源决定门是否行使 —— observation / carried / logic 基线走上述两
#    层;logic_rand 基线(采样落位 / 开局未锚定期链写 / 采晶矿「未变标记」,
#    值 = 可能局面快照,见 cw_game_state.write_logic_rand docstring)门让路:
#    星差不保旧、不登记候选、读星直采并落披露行(verdict 前缀 =
#    STAR_ADOPT_RAND_BASELINE_PREFIX)。依据 = 随机态通道契约「观察覆盖
#    差异 = 随机效果落地,预期内非 bug」(observe 随机态分支):门保旧即
#    截胡该契约 —— 保旧副本经观察写回把猜测星洗成观察态,其后确定写落
#    观察态基座不再升格,第二次实读判真失配停机(run_20261124_030405)。
#    边界:抖动过滤在随机态基线帧暂停,单帧星读抖动 / 合成特效窗漏检帧
#    旧星读 / 星读缺星会直接以观察态入账,后续按观察态两帧门采回;代价
#    量测键 = 上述披露行前缀(journal obs_event field=star 行按前缀计数),
#    判读脚本 = skills/sr-od-dev-currency-war/scripts/cw_star_gate_monitor.py。
# 候选态宿主 = 按局身份 session 的旁表(WeakKeyDictionary 主路,同
# game_state_of 模式;新局新 session = 天然清零,无跨局串染面。GameState
# 本体是 eq-dataclass 不可哈希,故不以其为键;不可弱引用桩面回退 id 键
# 旁表,超限清空只保已登记——同 _DEPLOYED_2SRC_RUN_COUNTS 纪律)。
# 保旧经门后副本承载(frozen 状态容器形状不可就地改写,P6 直产载体:replace
# 新构造),其后的纠漂快照与写回消费门后副本——单帧抖动不进 drift 判定
# (不产「对账纠漂」噪声行),同帧状态容器席位视图观察写端(备战帧 director
# 消费门后副本)同得保旧值。
#: 门披露行 verdict 前缀三键 = 代码 ↔ 监控脚本的契约键(判读脚本
#: skills/sr-od-dev-currency-war/scripts/cw_star_gate_monitor.py 按前缀
#: 筛选 journal obs_event field=star 行,任一侧改措辞即监控静默失配):
#: 随机态基线直采行 / 两帧门保旧行 / 特效窗保旧行。三个 verdict 全文由
#: 前缀 + 括注拼接,保旧两行输出字面量与前缀提常量之前逐字相同。
STAR_ADOPT_RAND_BASELINE_PREFIX: str = '采新-随机态基线'
STAR_HOLD_JITTER_PREFIX: str = '保旧-星级抖动门'
STAR_HOLD_WINDOW_PREFIX: str = '保旧-合成特效窗'

_STAR_GATES: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
#: 桩面兜底第二级:不可弱引用 session 的 id 键旁表(驻留上限见下)。
_STAR_GATES_BY_ID: dict[int, dict] = {}
#: id 键旁表驻留上限(超限清空只保新入——测试桩面数量级,生产不走此路)。
_STAR_GATES_BY_ID_MAX: int = 32


def _star_gate_pending(session) -> dict:
    """星级抖动候选态取口(局身份旁表;缺失惰性建)。"""
    try:
        pending = _STAR_GATES.get(session)
    except TypeError:   # 不可弱引用/不可哈希对象(测试桩面)
        pending = _STAR_GATES_BY_ID.get(id(session))
        if pending is None:
            if len(_STAR_GATES_BY_ID) >= _STAR_GATES_BY_ID_MAX:
                _STAR_GATES_BY_ID.clear()
            pending = {}
            _STAR_GATES_BY_ID[id(session)] = pending
        return pending
    if pending is None:
        pending = {}
        _STAR_GATES[session] = pending
    return pending


def _bench_read_entries(view: BenchView | None) -> list[tuple]:
    """观察视图 → 门/签名用的读条目 ``[(anchor, char_id, star, unit|None)]``。

    [索引定义] anchor = ('bench',物理槽号 1 基)(星级门基准 = 物理槽,
    权威槽位 = 表下标、信息位为派生,下标+1 即槽号);占用槽按视图序
    (下标升序)排列;占位件槽(kind ≠ unit/empty)char_id=''
    (门内走「无身份 → 清候选」分支)。"""
    if view is None:
        return []
    out: list[tuple] = []
    for i, s in enumerate(view.slots):
        if s.kind == 'empty':
            continue
        u = s.unit if s.kind == 'unit' else None
        out.append((('bench', i + 1),
                    str(getattr(u, 'char_id', '') or '') if u else '',
                    int(getattr(u, 'star', 1) or 1) if u else 1,
                    u))
    return out


def _deployed_read_entries(view) -> list[tuple]:
    """观察视图 → 门/签名用的读条目(形态同 :func:`_bench_read_entries`)。

    [索引定义] anchor = (排 'front'|'back',排内 1 基槽号)——槽号 =
    DeployedView 子表下标 + 1(位置 = 子表下标派生,
    Unit 无槽位信息位);条目序 = 前排子表序 + 后排子表序(与观察读链
    front+back 拼接读序一致,漂移签名按序比较不受载体影响)。"""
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
    """星级抖动门本体(语义与出处见上方门注释块)。

    辖区 = logic_rand 以外的基线(observation / carried / logic)保旧;基线
    来源为 logic_rand 时门让路 —— 星差不保旧、不登记候选,读星直采并落
    披露行(verdict 前缀 = :data:`STAR_ADOPT_RAND_BASELINE_PREFIX`),星差
    交 observe 随机态分支收尾(门注释块第 3 层)。

    P6 载体适配:读对象为 frozen 状态容器形状(BenchView/Unit 行),不可就地
    改写 star —— 保旧写账改经 **replace 副本** 承载(返回门后副本),语义
    与旧「就地改写读对象 star」等价:单帧抖动不进 drift 判定与写回,同帧
    状态容器席位视图观察写端(director 消费门后副本)同得保旧值。候选态
    按局身份旁表存(键 = (域,槽号,规范名))。基准上身份未锚定
    (空槽/换人/占位件)与读失败侧(None)不覆盖,候选随基准作废防陈旧假确认;
    读侧已取得但基准未出现(部分缺读)= 证据中断,该基准候选清除重计
    (整帧双空读的候选清除在对账守卫分支,本函数不可达)。

    Returns:
        (门后 bench 视图,门后 deployed 视图)。
    """
    gs = game_state_of(session)
    pending = _star_gate_pending(session)
    frozen = is_merge_effect_window(screen)
    out: dict[str, object] = {}
    # 比较基线 = 主域席位视图现读(tracked 第二账
    # 停用,基线从 tracked 表改主域派生视图,基准 = (子表,下标);对账时点
    # 在 director 观察写之前,主域现值即上一帧账面,与旧 tracked 基线
    # 同源同时点)。
    for domain, reads, acct_field in (
            ('bench', bench, gs.bench),
            ('deployed', deployed, gs.deployed)):
        if reads is None:
            out[domain] = reads
            continue   # 读失败侧无读数无证据:候选态保持,不覆盖
        # 基线取主域 Field(值 + 来源):acct_is_rand = 对账时点(observe 之前)
        # 主域账面来源为 logic_rand,门对该基线让路(门注释块第 3 层)。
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
        # 候选键首元分域(bench = 'bench';deployed = 排名 front/back),
        # 只清本域候选——他域可能本帧整体读失败(None,照旧不覆盖)。
        # 缺读帧不清会让候选原样存活,同值复现帧单帧假确认(击穿
        # 「连续两帧一致」契约)。
        _in_bench = domain == 'bench'
        _seen = {e[0] for e in entries}
        for k in [k for k in pending
                  if (k[0] == 'bench') == _in_bench
                  and (k[0], k[1]) not in _seen]:
            del pending[k]
        holds: dict[int, int] = {}   # id(读 Unit) → 保旧星
        for anchor, cid, star, unit in entries:
            # 基线条目即 Unit(两域读条目构造同构:bench 占位件 = unit None
            # / deployed 空槽跳过——基准上无身份走下方更替分支,无解包层)。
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
                # 随机态基线门让路:读星保持(不进 holds,门后副本该槽 = 本帧
                # 读星)、清该基准候选(候选只在两帧追踪中存活,陈旧候选会在
                # 基座日后回到已验证态时造成单帧假确认)、披露行、不登记不
                # 保旧不走两帧确认;特效窗 frozen 优先于本判定(窗内读数物理
                # 不可信,仍走下方保旧)。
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


#: 星级稳定性口径 = 「槽位锚定 + 两帧一致才采新」(
#: 门本体 = :func:`_gate_star_jitter`,与本门特效窗判别正交合并:
#: 时间维两帧一致 + 帧态维窗内冻结;辖区 = 对 logic_rand 以外的基线,
#: 随机态基线直采 —— 门注释块第 3 层)。口径依据 = 2026-09-15 局深检
#: .debug/currency_war/deep_review/run_20260915_054718.md §5 三次 episode
#: 实证(「连续 2 帧」防抖被抖动 episode 骗过)。


def _old_equips_pools(account_view) -> dict[str, list[list[str]]]:
    """主域席位视图的装备池(char_id → 按表序的 equips 队列)。

    对账覆盖装备的历史病灶:观察写若整批替换主域(新读 equips=[] 默认),
    动作链写入的装备在下次对账即被冲(希儿装备闪烁实证)。修法 =
    现账 equips 按 char_id 组池,新读按序续接(同名多副本逐个配对消耗,
    次序无关)。基线 = 主域视图(bench = BenchView / deployed =
    DeployedView,tracked 第二账停用后对账续接
    基线从 tracked 表改主域派生)。"""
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


def _continue_equips_bench(account_view, view: BenchView | None) -> BenchView | None:
    """对账合并语义·bench 侧:主域现账 equips 按 char_id 续接
    到新读视图的 unit 槽(frozen 形状 → replace 新构造)。

    新读自带的非空 equips(画面真值)优先保留不覆盖;旧有新无(角色离场)
    自然丢弃。装备续接结果随门后副本返回 —— 同帧状态容器观察写端消费同一副本,
    与旧「就地改写读对象 equips」的同帧共享语义等价。"""
    if view is None:
        return None
    pools = _old_equips_pools(account_view)
    slots = []
    for s in view.slots:
        if (s.kind == 'unit' and s.unit is not None
                and not (s.unit.equips or [])):
            eq = pools.get(s.unit.char_id)
            if eq:
                s = BenchSlot(kind='unit',
                              unit=replace(s.unit, equips=eq.pop(0)))
        slots.append(s)
    return BenchView(slots=slots, capacity=view.capacity)


def _continue_equips_deployed(account_view, view):
    """对账合并语义·deployed 侧:主域现账 equips 续接到新读视图
    (frozen replace,槽位 = 子表下标原位)。续接副本随返回值交
    director 同帧观察写主域(读链 deployed 装备恒空读,不造假值
    ——空读守卫边界申报)。"""
    if view is None:
        return None
    from sr_od.application.currency_war.kernel.cw_game_state import (
        DeployedView,
    )
    pools = _old_equips_pools(account_view)

    def _row(units):
        out = []
        for u in (units or []):
            if u is not None and not (getattr(u, 'equips', None) or []):
                eq = pools.get(str(getattr(u, 'char_id', '') or ''))
                if eq:
                    u = replace(u, equips=eq.pop(0))
            out.append(u)
        return out

    return DeployedView(front_slots=_row(view.front_slots),
                        back_slots=_row(view.back_slots))


def reconcile_tracking(session, bench: BenchView | None,
                       deployed, screen=None, *,
                       source: str = 'reconcile', ctx=None,
                       ) -> tuple[bool, BenchView | None, object]:
    """tracking 对账统一入口:新 SIFT 读 vs 旧 session tracking,守卫后写回。

    P6 观察链直产:入参即状态容器形状 —— bench = :class:`BenchView`(占位件
    kind 识别期细分,写回不再经 orig_view 回查/降级);deployed =
    :class:`DeployedView`(读侧分排读屏、对账载体 =
    合一视图,位置 = 子表下标派生)。None = 该侧失读(不写该侧、星级门
    不覆盖、候选态保持);空视图 = 空读(可触发双空读守卫/清账,与旧紧缩
    空表语义一致)。

    守卫(审计 #11/#12):
    - **双空读守卫**(M14 已实测确认):新读 bench/deployed 双空 + 前值非空 = 疑 SIFT 过渡帧
      → 保旧不写(空读是读失败,不是「板真没了」);
    - **漂移留存证据**:新旧不一致 → obs_conflict(裁决=采新-对账纠漂)+ [cw!] 日志;
      一致 → 静默(常态无噪声)。

    (star 回退停机钩子已停用,2026-09-16:
    merge 预估星被实读证伪 → observe-vs-logic 对账承接,不再单设钩子。)

    Args:
        session: StrategySession(主域 bench/deployed 由调用方 director 观察)
        bench/deployed: 新读状态容器形状(None = 该侧失读,不写)
        screen: 冲突帧(传则 obs_conflict 存去重截图)
        source: 证据行来源标记(deploy_bench/director)
        ctx: SrContext(兼容形参;star 回退停机钩子已停用,不再消费)
        星级抖动门(槽位锚定 + 两帧一致才采新,单帧差保旧写账 + surface=
        'star' 台账行;辖区 = logic_rand 以外的基线,随机态基线星差直采
        并落披露行 —— 门注释块第 3 层);合成特效窗内星读不可信(冻结,
        不计两帧)——窗判别
        实现经模块级 ``set_merge_effect_gate`` 注入(分包矩阵禁 kernel→obs
        直依),缺省关 = 无窗(纯两帧时间维门)。

    Returns:
        ``(是否写回, 门后 bench 视图, 门后 deployed 视图)``。门后副本 =
        星级抖动门保旧写账 + 装备续接后的读副本(frozen 形状以 replace
        承载与旧「就地改写读对象」等价的同帧共享语义),director 同帧
        状态容器观察写端消费门后值。是否写回:False 仅双空读守卫与 session
        为 None 两处早退产生(门保旧仍属写回,计数 True)。
    """
    if session is None:
        return False, bench, deployed
    # 现账基准 = 主域席位视图(宿主 = GameState.bench/deployed,本函数 =
    # game state 层内部实现,就地处置;tracked 第二账
    # 停用,对账基准与续接基线全部改主域派生)。bench 视图条目:unit 才有
    # 身份,占位件以 ('',1) 入漂移基准;deployed 条目 = Unit。
    _gs = game_state_of(session)

    def _tracked_sig(entries) -> list:
        return [((e[1], e[2]) if e[3] is not None else ('', 1))
                for e in (entries or [])]

    old_b = _tracked_sig(_bench_read_entries(_gs.bench.value))
    old_d = _tracked_sig(_deployed_read_entries(_gs.deployed.value))
    _bench_entries = _bench_read_entries(bench)
    _dep_entries = _deployed_read_entries(deployed)
    # 仅两侧均已采样(均非 None)时才判「双空读」:一侧为 None 表示该侧未读(例如商店开着时不读上场位),
    # 不能和另一侧空读合并当成过渡帧。
    if (bench is not None and deployed is not None
            and not _bench_entries and not _dep_entries and (old_b or old_d)):
        log.warning(f'[cw!][{source}] 对账跳过:SIFT 双空读(疑过渡帧)+前值非空 → 保旧主域')
        _conflict('tracking', f'{old_b}|{old_d}', '[]|[]', screen,
                  verdict='保旧-双空读守卫(疑SIFT过渡帧)', source=source)
        # 双空读 = 全帧无读证据,星级候选一并清除(缺读 = 证据中断,两帧
        # 重计):守卫早退绕过星级门,候选若原样存活,缺读后同值复现帧
        # 会单帧假确认(击穿「连续两帧一致」契约)。
        _star_gate_pending(session).clear()
        return False, bench, deployed
    # 星级抖动门(槽位锚定 + 两帧一致才采新):门后副本供纠漂判定与
    # 同帧状态容器观察写端 —— 保旧基准读账一致,不产「对账纠漂」噪声行
    #(出处见 _gate_star_jitter 上方门注释块)。
    bench, deployed = _gate_star_jitter(session, bench, deployed, screen,
                                        source=source)
    new_b = [((e[1], e[2]) if e[3] is not None else ('', 1))
             for e in _bench_read_entries(bench)]
    new_d = [(e[1], e[2]) for e in _deployed_read_entries(deployed)]
    drifted = (
        (bench is not None and old_b != new_b)
        or (deployed is not None and old_d != new_d)
    )
    if bench is not None:
        # 装备续接(bench 侧):主域现账 equips 池按 char_id 续接到新读
        # 视图(frozen replace 承载),续接副本随返回值交 director 同帧
        # 观察写主域(3.2:tracked 表写回分支删除,主域即唯一账)。
        bench = _continue_equips_bench(_gs.bench.value, bench)
        try:
            # 锚定写点 = 观察态退出点:屏幕真值对账成功(守卫全过 + bench
            # 侧有读)即「已观察」——状态容器观察态字段置 True(策略商店门
            # 放行;bench 读失败/双空读守卫不走此处 = 保持未观察)。
            # best-effort:状态容器缺席/写失败不阻断对账主链。
            game_state_of(session).write_logic(
                game_state_of(session).tracked_account_observed, True,
                produced_by=f'reconcile_tracking:{source}',
                evidence='observation_anchor',
                sig=ChannelSig(family='logic_action',
                               actor='CwReconcile', mode='compute'))
            # 锚定标志同点置位(两标志同一成功条件,不新增判断分支):对账成功
            # = 本局首次成功的备战 heavy 锚定已完成,未锚定期「状态容器逻辑写
            # 走随机态」通道规则自此解除;失败走 except = 两标志同不置位。
            # 测试/直构域置标志 = 直赋专口,生产唯一置位写点 = 此处。
            game_state_of(session).prep_anchored = True
        except Exception as _e:  # noqa: BLE001  观察态置位不阻断对账
            log.warning(f'[cw!][{source}] 观察态置位失败(不阻断): {_e}')
    if deployed is not None:
        # 装备续接(deployed 侧):续接副本随返回值交 director 同帧观察写
        # 主域(3.2:tracked 表写回分支删除)。
        deployed = _continue_equips_deployed(_gs.deployed.value, deployed)
    if drifted:
        log.warning(f'[cw!][{source}] 对账纠漂(read≠主域):bench {old_b}→{new_b} |'
                    f' deployed {old_d}→{new_d}')
        _conflict('tracking', f'{old_b}|{old_d}', f'{new_b}|{new_d}', screen,
                  verdict='采新-对账纠漂(SIFT 实读)', source=source)
    return True, bench, deployed


# (hp 同域上行留存证据阈值/下行守卫三助手(_battle_facts_between/
#  _outcome_is_no_loss/_reject_down)已停用——
#  行为变化登记:实机失准走识别优化批。)


def reconcile_hp(session, new_hp: int | None, screen=None, *,
                 source: str = 'read_game_state') -> tuple[int | None, bool]:
    """hp 对账统一入口(简化形态)。

    旧三层(保旧不写沿用/下行守卫/复现确认/帧龄门)随 session 防御基准
    (last_hp_real/last_hp_real_node/hp_suspect)停用删除——「上一真值」
    职责由 gs.hp 结算覆盖写端 + carried 语义承载(该三层 hp
    三层设计「读不到保旧沿用 last_hp_real」;ADR 档案目录已删,原文 =
    git 历史 docs/develop/currency_war/decisions/0282-hp-three-layers.md。
    定案:结算观测 hp_after 与沿用基准的先后语义随停用消解——结算覆盖是
    hp 唯一真值入口,本读侧无基准可遮蔽之;行为变化登记:
    失读窗不再有基准补,实机识别失准走识别优化批)。

    保留两支:
    - 开局初值表先验:读不到 → 实证档先验(readable=False,
      真值帧到达即被覆盖);先验输入 briefing_*/enemy_difficulty 换源 gs 权威版本;
    - 真值帧直传(真值帧是物理读数,判读侧消费证据)。

    Args:
        session: StrategySession(开局先验输入面;None=离线/测试,只透传)
        new_hp: read_hp_opt 现读(None=读不到,shop 开态血量区空)
        screen/source: 留存证据兼容形参

    Returns:
        (决策用 hp,是否真读):真值帧=(新读, True);读不到=(先验或
        None, False)——诚实未知(不再 100 兜底)。
    """
    if new_hp is None:
        # 开局全无真值 → 遥测实证的初值表先验(实证档 A8/108:
        # 基础 82、「开局不利」62;无实证档 → None 诚实未知)。
        # 先验非真读,readable=False;真值帧到达即被观察覆盖。
        # (三先验输入全读状态容器——briefing 写端直入
        #  gs.enemy_affixes/selected_difficulty/enemy_difficulty。)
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
