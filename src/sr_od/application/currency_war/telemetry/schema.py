"""遥测 schema:序列化纯函数与账本行 dataclass(自 cw_telemetry 拆出)。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_vocab import (
    Action,
    CwActionBuyCardParam,
)
from sr_od.application.currency_war.knowledge.cw_engine_facts import TRANSITION_TRAITS
from sr_od.application.currency_war.knowledge.cw_line_facts import (
    SEELE_SYSTEM,
    bond_members,
)
from sr_od.application.currency_war.knowledge.cw_serialize import _to_jsonable
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

SCHEMA_VERSION: int = 1   # 决策迹 schema 版本(字段名稳定;改 schema 升版本号)



# ===== ρ 实测观测面 =====

RHO_SYSTEM_KEYS: tuple[str, ...] = (
    *(b for b, _t in TRANSITION_TRAITS),
    SEELE_SYSTEM,
)
"""ρ 实测的体系键域(四过渡体系:TRANSITION_TRAITS 三羁绊 + 希儿系;
派生自单一源,不手写名单)。"""

RHO_SHOP_OBS_FIELDS: tuple[str, ...] = ('systems', 'pair', 'n_shop')
"""shop_snapshots 行 ``rho_obs`` 键面单一源(测试面;语义见 rho_shop_obs)。"""


def rho_shop_obs(shop: list, pair: str = '') -> dict[str, Any]:
    """shop 单帧 ρ 实测分子:各体系「当前可买且对 form 有贡献」的在店件数(观测窗占比由读端按帧聚合)。
    成员判定用 bond_members:多标签件在各命中体系各计 1,Σ systems 可超 n_shop;未识别卡不属任何体系(只进 n_shop)。
    pair = 当前方向标签(过渡锁定条目名优先,次过渡候选首位;''=空窗),读端 join decisions 行 sess_p1_pair。
    """
    names = [str(getattr(c, 'name', None)
                 if not isinstance(c, dict) else c.get('name')) or ''
             for c in (shop or [])]
    systems: dict[str, int] = {}
    for key in RHO_SYSTEM_KEYS:
        members = bond_members(key)
        systems[key] = sum(1 for n in names if n in members)
    return {'systems': systems, 'pair': str(pair or ''),
            'n_shop': len(names)}



# ===== F7 / D_ε 判读面观察键 =====

F7_CONTINGENCY_ARMED: str = 'f7_contingency_armed'
"""F7 应急中间姿态独立分键(判前锁 v6 行 7;原行判据载体
ab_core_swap._v6_row_specs 已随自驱动引擎退役,考古归 git)。

- 语义:应急期 F7 恢复需求的行为耦合开关——置位=「验收级门红事件
  [速率门∨有效性门] ∧ 归因批未结案」的机械判据,归因结案自动复位;
  与 `advisor_lambda_shadow_armed` 影子键分键上报,禁复用。
- 行为面载体 = audit/provisional.py 槽位(与开臂判据同槽);判读批只
  产出置位/复位**建议事件**(报告字段),置位/复位由编排器/人工经
  该槽位单点注入——判读器直写生产控制态=跨层耦合,禁。
- sim 判读批与实机生产批共用同一槽位,两侧置位语义不分叉。
"""

DEPSILON_ADVISOR_VIOLATION: str = 'depsilon_advisor_violation'
"""D_ε 顾问违例键 = 实现漂移哨兵(判前锁 v6 行 11;R56-2 已定案)。

- 语义:键 >0 ⇔ 门/检测两路实现漂移(检测侧=对遥测快照独立重评检测域
  的瞬时谓词重算,非共享单条谓词函数)。合法态下非豁免族顾问动作发射
  ⇒ 门 latch off ⇒ 本帧瞬时乘积 >η ⇒ 不落瞬时检测域 ⇒ 键=0;故
  阈=0 即红=完全检出力。键≡0 只证两路一致,不证约束满足(约束满足
  的 1−α 命题由成因④第七通道账承载)。
- 计数对象(现行,R59-1 收窄)= 非豁免族顾问动作发射
  [canonical (a) arm2 延迟/(b) 守息提前;(c) F7 排除] ∧ 瞬时检测域;
  F7 豁免发射帧不计入本键,走 `f7_exempt_emission`。signal-only 帧单
  独分键 `depsilon_signal_only`(观察级),与本键禁合并判读。
- 本键退出验收门三面合取的红判据分支;三面合取结构=「速率面+有效性面+
  漂移哨兵(健康性)」。
"""

F7_EXEMPT_EMISSION: str = 'f7_exempt_emission'
"""F7 豁免发射计量观察键(判前锁 v6 行 13;R59-1)。

- 计数对象 = 真濒死帧[R40-1 三支完备式,含其与 D_ε 交]上 F7 越过
  D_ε 门的动作发射,分键含真濒死∧D_ε 子态。= R58-1 授权账已追认
  (2026-09-02,用户裁定)条目的观测载体(R41-2 确认条件内容可辨的
  计量面)。
- 观察级不进门;禁复用 `depsilon_advisor_violation`/
  `f7_uncovered_interest_sell`/`f7_contingency_armed`——三者分别系
  恒 0 实现漂移哨兵/默认姿态未覆盖帧凑息卖出计数/应急中间姿态开关,
  均非豁免发射计数(R59-1 分键纪律)。
- 行为识别标志:豁免发射帧 `depsilon_advisor_violation` 不计而本键 +1
  (原设计件测试位⑱(e),原文已删档,考古走 git 历史);授权账追认判读报告含其频度/量级字段。
"""

F7_DEPSILON_OBS_KEYS: tuple[str, ...] = (
    F7_CONTINGENCY_ARMED,
    DEPSILON_ADVISOR_VIOLATION,
    F7_EXEMPT_EMISSION,
)
"""F7/D_ε 判读面观察键域(v6 登记成待办的行 7/11/13 的 text 识别标志对象)。"""

F7_CONTINGENCY_ARMED_EVENT_FIELDS: tuple[str, ...] = (
    'gate_red_event_id',
    'attribution_batch_id',
    'ts',
)
"""f7_contingency_armed 置位/复位事件判前锁记录格式字段单一源
(判前锁 v6 行 7「置位/复位事件进判前锁记录格式(门红事件 id+归因批
id+时间戳)」;键节原文已删档,考古走 git 历史)。

- 置位事件 = {gate_red_event_id[速率门∨有效性门],
  attribution_batch_id, ts};复位事件 = {结案结论, (a)-(d) 处置分支}
  (字段名异于置位三件,复位不带本元组)。判读批报告须含置位/复位
  事件字段(行 7 落地判据)。
"""


# ===== 统一让位优先级观测键(载体 = 策略器状态 cw4_counters 计数容器,均为事件计数;停产键族勿当在役键)=====
# 在役键:<take>_tier_<1..10>/<take>_rng_tail_hit(take ∈ acquire_swap_sell/self_rescue_sell/
# ore_pad_sell/node_end_interest_sell)、acquire_swap_declined、acquire_yield_*、yield_plan_*。


# ===== 序列化(dataclass → JSON-safe dict)=====


def terminal_state_summary(st: dict[str, Any] | None) -> dict[str, Any]:
    """轮「战后终态」板面计数(档案逐轮 terminal 列的单一源;纯函数):输入 = 该轮决策迹流内最晚 ts 帧的 state(该轮备战执行后、战斗前;战斗不改板面,故该帧板面 = 该轮战后终态)。
    坐标系:deployed_count = state.deployed 定长槽位表占用数(None 剔除);bench_count = state.bench 槽位表占用数;
    equips_worn = Σ deployed[].equips 件数(卡片下面装备位的件数;卡片左上角件 ``corner_equip`` 不计);equips_owned = state.equips 件数(list/dict 均按元素数)。
    缺键/非 dict 安全退化 0/空;异常出口收尾的轮最晚帧可能滞后一个动作,本函数不判收尾(可信度看档案逐轮 terminal_closure)。
    """
    out: dict[str, Any] = {'deployed_count': 0, 'bench_count': 0,
                           'equips_worn': 0, 'equips_owned': 0}
    if not isinstance(st, dict):
        return out
    dep = st.get('deployed')
    if isinstance(dep, list):
        out['deployed_count'] = sum(1 for d in dep if d is not None)
        # 残缺帧的 equips 可能是标量;非 list/dict 计 0,str 不按字符数计
        for d in dep:
            if d is None or not isinstance(d, dict):
                continue
            eq = d.get('equips')
            if isinstance(eq, (list, dict)):
                out['equips_worn'] += len(eq)
    bench = st.get('bench')
    if isinstance(bench, list):
        out['bench_count'] = sum(1 for b in bench if b is not None)
    owned = st.get('equips')
    if isinstance(owned, (list, dict)):
        out['equips_owned'] = len(owned)
    return out


def serialize_action(action: Action, *, card: Any = None) -> dict[str, Any]:
    """单 Action → JSON-safe dict(带 __type__ 标签,便于复盘识别)。
    买牌参数顶层平铺 char_id(注册表规范名,未命中='')与 cost(OCR 真值,0=OCR 失读);slot/expect 不进输出。
    card = 调用方给的牌快照,须在上报前取(上报会清掉被买的槽);没给则 card={}/cost=0/char_id=''。
    """
    d = _to_jsonable(action)
    d["__type__"] = type(action).__name__
    if isinstance(action, CwActionBuyCardParam):
        for _k in ('slot', 'expect'):
            d.pop(_k, None)
        d['card'] = _to_jsonable(card) if card is not None else {}
        d['cost'] = int(getattr(card, 'cost', 0) or 0)
        d['char_id'] = ''
        try:
            _ch = _CW.get_char(str(getattr(card, 'name', '') or ''))
            if _ch is not None:
                d['char_id'] = str(_ch.name)
        except Exception:   # noqa: BLE001  观测 best-effort,不阻断落盘
            pass
    return apply_action_reason(d)



# ===== 动作计划理由溯源 =====

ACTION_REASON_SOURCE_KEYS: tuple[str, ...] = (
    'reason', 'route_tag', 'auth_basis', 'convert_reason',
)
"""动作项理由溯源提取键序单一源(提取语义见下;原过程件测试已随
09-13 清理删除,已定案不恢复)。

- 语义:序列化动作项统一附 ``reason`` 键(判据命中 id 持久索引),取值 =
  按本键序从**现役决策构建链已有字段**提取首个非空值——纯提取禁新算
  (理由事实是决策时点记录,代码演进后重跑不可靠;留事实,不重算过程值)。
- 键序依据:动作自带归因字段优先(reason = 买入臂/卖出通道/刷新触发源/
  控制流原因),发射臂标签次之(route_tag = mandate_v1 Emitted.reason 经
  bridge.decide_prep_frame 透传),授权/豁免记录兜底(CwActionLevelUpParam.auth_basis /
  CwActionSellBenchParam.convert_reason,「记录非指令」形态)。
- 买入 reason 的臂级分键纪律:序 1 扩展臂——货架资格臂
  (``shelf_qualify_buy``)、过渡资格臂(``transition_shelf_qualify_buy``,
  or-reqs-retirement 3.4)与冷启动臂(``cold_start_buy``)各自独立
  成键(因果类均为 obligation,注册闭集 = sell_gate.
  LAUNCH_CAUSE_BY_ARM),禁合并为笼统买入键:三臂触发场景不同
  (终局资格臂 = CARRY 级货架牌虚拟 top3 资格;过渡资格臂 =
  过渡组合计分域成员的虚拟 top3 资格;冷启动臂 = 双空窗
  三羁绊 1 费件见即买),分键保判读面按臂分账触发频率,合并即丢失
  分臂观测。
- 键集扩条只改本元组;各键的值域闭集归其定义模块(sell_gate/
  cw_vocab.SELL_BENCH_REASONS 等),本元组不做第二登记。
"""


def action_reason_of(item: dict[str, Any]) -> str:
    """序列化动作项 dict → 理由溯源串(纯函数;键序单一源见上)。"""
    for k in ACTION_REASON_SOURCE_KEYS:
        v = item.get(k)
        if v:
            return str(v)
    return ''


def apply_action_reason(item: dict[str, Any]) -> dict[str, Any]:
    """给序列化动作项归一附 ``reason`` 键(只加键不改既有键;原地返回)。"""
    item['reason'] = action_reason_of(item)
    return item



# ===== trace 数据结构(schema 稳定)=====

@dataclass
class DecisionTrace:
    """单回合决策迹(decisions.jsonl 一行)。schema 稳定,新字段末尾追加且可选。"""
    schema_version: int = SCHEMA_VERSION
    ts: str = ""                                  # ISO 时间戳(record 时填)
    run_id: str = ""                              # 一次 run 的 id(调用方传;join key)
    difficulty: str = ""                          # A1..A8(调用方传)
    round_num: int = 0                            # 位面内轮次
    plane: int = 0
    state: dict[str, Any] = field(default_factory=dict)  # 决策时点 state 快照(serialize_state 产物,full_state_snapshot 形状;历史行 = 旧帧形状,读端按 dict 宽容分型)
    target_comp: str = ""                         # 选中的 target 阵容名
    candidate_scores: dict[str, float] = field(default_factory=dict)  # {comp_name: comp_score}
    eval_breakdown: dict[str, float] = field(default_factory=dict)    # target 阵容的特征分解
    actions: list[dict[str, Any]] = field(default_factory=list)       # action plan(每项带 __type__)
    hp: int | None = 0  # 决策时 HP(r1 备战帧读失败=None;r1 血量不恒 100,拿 100 兜底是错的,写入口径见 recorder.record_decision)
    hp_readable: bool = True  # False=读不到(hp=None 即无真值帧,100 兜底已废止);True=真读(OCR 备战 HP 区/结算屏新鲜度门)
    gold: int = 0                                 # 决策时 gold(冗余,便于 gold 轨迹)
    gold_readable: bool = True                    # gold 真读到?(cw_screen_prep「gold 不可信」日志升级为字段,对齐 hp_readable)
    level_readable: bool = True  # False=纯 _expected_level 启发式兜底帧(与真读可分);旧档案缺省 True
    # —— live 观测扩容(strategy/05_observation;全部可选,回放/影子对齐)——
    active_strategies: list[str] = field(default_factory=list)   # 持卡(台账/效果解回放)
    # 商店波未买牌拒因串({牌名: 拒因};旧行缺省空 dict)。
    # protection_member_rejected/hub_option/core_candidate_rejected 已停写,历史行按退役语义读。
    shop_rejects: dict[str, str] = field(default_factory=dict)
    refresh_trigger: dict[str, int] = field(default_factory=dict)  # 刷新触发源分键({reason: 次数};'' 归 other 桶,旧行缺省空 dict)
    dp_posture: dict[str, Any] = field(default_factory=dict)     # 影子 DP 姿态(tag/level_up/refresh_budget/v)
    # —— session 态快照(回放/快照回归需要完整决策输入)——
    sess_dual_track: bool | None = None           # 双轨期(定型与否)
    sess_drought: int | None = None  # 写端已停用,恒缺键;旧语料兼容读
    sess_commit_scores: dict[str, float] = field(default_factory=dict)  # CommitSignals 累积分
    sess_active_env: str = ""                     # 已选投资环境(portal 偏置源)
    # —— 策略 v2(LineStrategy)字段 ——
    strategy_id: str = ""                          # 本局策略 id(B2:分组键)
    ev_arm: str = ""  # 分支位 skeleton_only/full;仅 mandate_v1 写,legacy 恒空(判栈 (strategy_id, ev_arm) 第二维)
    v2_mode: str = ""                             # economy/war(滞回当前模式)
    v2_locked_line: str = ""                      # 锁定线 id(""=未锁)
    v2_bridge: str = ""                           # 当前桥线 id(""=无)
    # phase 已无写端恒缺省;form_ok 写端 = write_shop_mirrors 接 readiness_form_ok 板面现读,
    # 旧记录恒 False。
    phase: str = ""
    form_ok: bool = False
    # form_score 已停用不再写(由 b_t 替代披露);读历史账本仍取到原值。
    form_score: float = 0.0
    # B_t 板面目标线支撑计数(form_score 的替代披露);纯遥测观测面,不进判据。
    b_t: int = 0
    # 成型停手态(层 2 写;检查器豁免/判读基准点)。
    formed_stop: bool = False
    # dp_posture = 当轮 DP 日程表姿态 tag(存息/升级/D 预算;""=查询失败/default 栈)。
    # EV 放行值在 decisions 行 log 的 ev_auth 键。
    dp_posture: str = ""
    # 扑满节点识别(过热局 reward 帧;识别 ≠ 深花授权)。
    piggy_reward: bool = False
    # v3 意向状态(IntentionState 全量序列化);v2_locked_line/v2_mode 恒空,锁定真值在此。
    # None=无意向状态机;phase='locked' 时 locked_comp=锁定目标(COMP_LIBRARY 套名)。
    v3_intention: dict[str, Any] | None = None
    # P2 承接快照:plane>=2 本位面首帧 decide_prep 入口算一次(HandoffSnapshot.as_dict)。
    # None=未进 P2/旧记录;仅 P2 首轮行非空。
    handoff: dict[str, Any] | None = None
    # 过渡方向平铺观测:取值 = 本 record 调用时点的过渡层方向(过渡锁定条目名,次选候选首位条目名);
    # ''=空窗/未锁/无意向状态机。平铺让 decisions 行不用解析嵌套 v3_intention 就能读方向。
    sess_p1_pair: str = ""

    # 血预算停手·终止分支决策位(读实机豁免位读本字段);⚠️ 与旧 sim 账本行键 terminal_release
    # 同名不同体。None/缺省 = 无 match 注册(离线/测试)或取值失败。
    sess_terminal_release: bool | None = None
    # P1-a 末窗支出降格触发面:本 record 调用时点现算;sim A/B 注入行不带此语义保证,判读按
    # strategy_id 分栈。None=现算失败/依赖缺失。
    p1_downgrade_active: bool | None = None
    # 储备/义务披露。None/缺省 = 无 match 注册或 decide_prep 未跑(离线/测试/default 栈)。
    # 储备线 R* = 保利利息线 saturation_line(strategy_state_of(session).v3_reserve_cap 透传)。
    sess_reserve_cap: int | None = None
    # 富余 (g−R*)+(义务压力原料;闲置金判据=本字段的帧均值)。
    sess_reserve_overflow: int | None = None
    # 当轮 release 义务预算(金;0=无 release 帧或零预算结转帧)。
    sess_release_budget: int | None = None
    # 义务来源:''/'flip'/'third_path'/'reserve_admission'/'must_spend'。
    # 现役 mandate_v1 只产 ''/'must_spend',其余值为历史来源。
    sess_release_reason: str | None = None
    # 当轮 release 实际消费(金):只计刷新实花,买牌/升级不计;每轮入口清零,
    # 决策帧值 = 轮内截至采样时点累计。
    sess_release_spent: int | None = None
    # 授权未兑现帧的显式归档:{auth_id, channel, reason, channels, action};
    # reason ∈ no_premise/no_channel/no_candidate/no_budget,action ∈ allocator/
    # crisis_release/downgrade。None=无未兑现帧/开关关/无 match 注册。
    posture_unfulfilled: dict[str, Any] | None = None
    # 补给节点选卡确认后的合成决策帧(extra.phase='supply_pick')携带的选定快照:
    # {char, equip, has_diamond, refresh_left, options:[{char,equip,has_diamond}...], n_options}。
    # refresh_left 可 None=未观察;字段 None=非补给帧/兜底点卡路径。
    supply_pick: dict[str, Any] | None = None
    # 写入端已停用,新数据恒 None。历史语义 = 未确认期望条目摘要
    # [{path, value, produced_by, at_round, kind}];旧行无键=迁移前数据,[]=无挂起期望,
    # 非空=决策基于含期望推进值的画面。
    expected_paths: list[dict[str, Any]] | None = None
    # state 版本钉:state_ref = '{run_id}#{v}',v = 决策读取完成时点的 game_state_of(session).current_version;
    # 观察与落盘之间段内动作回执会推进版本,钉值不得漂移到落盘时点(经 record_decision(state_ref_version=) 传入)。
    # ''=无 match 注册(离线/测试)或读取失败;行缺失 = unverified,不猜。
    state_ref: str = ""



@dataclass
class OutcomeRecord:
    """单回合观测结果(outcomes.jsonl 一行)。对应 cw_performance.RoundOutcome + join key。"""
    schema_version: int = SCHEMA_VERSION
    ts: str = ""
    run_id: str = ""
    round_num: int = 0
    plane: int = 0
    node_type: str = ""
    comp_tag: str = ""
    intentional_fold: bool = False
    hp_after: int | None = 0   # None 仅收尾终局行携带(见 match_result 注);缺省 0=旧记录字段缺位
    hp_confidence: float = 1.0
    enemy_hp_after: int | None = None
    damage_dealt: int | None = None
    killed: bool | None = None
    progress_delta: int | None = None   # 结算屏「挑战进度 ±N」(胜负+扣血真值,输轮也记)
    streak: int | None = None           # 连胜/连败带符号(r68:RoundOutcome 有此字段但序列化丢弃 → 补)
    # 结算 OCR 遥测:progress_fill_ratio = 进度条填充率 [0,1](±N 在 progress_delta);
    # damage_base/damage_unfinished_progress = 掉血 tooltip 两分量,None=删失;
    # damage_breakdown_visible = tooltip 在场与否(区分不在场 vs 在场解析失败)。
    progress_fill_ratio: float | None = None
    damage_base: int | None = None
    damage_unfinished_progress: int | None = None
    damage_breakdown_visible: bool = False
    # tooltip 第三行「长线作战」回血分量(恒 ≥0,实机常量 +2/场)。
    # 链差(净变化)= 掉血两分量 + heal_longline。
    heal_longline: int | None = None
    # 遭遇选档观测扩字段(与 cw_performance.RoundOutcome 同 schema)。
    difficulty_node: float | None = None
    encounter_tier: int | None = None
    # 战前板面+上阵深度(board_before 是 {阵营: 人次} 口径,不是板深):
    # 多标签角色在每个命中阵营各计 1,Σ人数 ≥ 实际在场数;板深粗代理 = Σ人数(下界),
    # 精确在场数 = decisions 帧 state.deployed 占用数。
    board_before: dict[str, int] = field(default_factory=dict)   # 战前 {阵营:人数}
    bench_count: int = 0               # 战前 bench 数(板深第二维;占用数口径)
    # 行来源标记:''=结算屏真值行;'recovered'=relaunch 残留结算屏(round_num 已按屏面「X-Y」尽力校正,
    # 训练侧可剔);'synthetic_supply'=补给节点合成行(hp 用 last_state 快照,非屏面真值)。
    source: str = ""
    # 位面序 boss 快照(3 元素保位;None=简报源未读得)。保位勿滤:滤掉会让后续位面名字左移错位。
    # 旧记录无此字段(读取端 .get 容忍)。
    boss_names: list[str | None] | None = None
    # 本局职级(A1..A8;session.selected_difficulty 快照)。''=未采/旧记录缺字段。
    selected_difficulty: str = ""
    # 简报词缀(session.briefing_affixes 快照)。空=未采。
    enemy_affixes: list[str] = field(default_factory=list)
    # 补给选择快照(仅 source='synthetic_supply' 行携带):
    # {char, equip, has_diamond, refresh_left, gold, options, n_options=实际识别列数}。
    # refresh_left 可 None=未观察;gold_readable=False 时不写 gold;None=非补给行/旧记录。
    supply_pick: dict[str, Any] | None = None
    # 收尾终局行标记:''=普通结算行;'stopped'/'abandoned'=对局收尾终局行(对局循环中止收尾时补写)。
    # 终局行 killed 为对局级语义:False=对局终了时通关击杀未达成,不是该轮战斗结算;
    # 且 hp_after 恒 None、hp_confidence 恒 0.0。
    match_result: str = ""



@dataclass
class RunSummary:
    """单局 summary(runs.jsonl 一行)。"""
    schema_version: int = SCHEMA_VERSION
    ts: str = ""
    run_id: str = ""
    difficulty: str = ""
    result: str = ""  # "win" / "loss" / "abandoned" / "stopped"
    plane_reached: int = 0          # 到达的最高位面
    rounds_survived: int = 0
    final_hp: int = 0
    comps_committed: list[str] = field(default_factory=list)   # commit 过的阵容名序列(含 pivot)
    pivot_count: int = 0
    gold_trajectory: list[int] = field(default_factory=list)   # 每回合 gold(经济复盘)
    notes: str = ""
    # —— live 观测扩容(strategy/05_observation)——
    death_window: str = ""          # 39 号免费窗口登记:""=竞争局 / "must_die" / "free"(局终判定)
    strategies_held: list[str] = field(default_factory=list)   # 终局持卡(台账回放)
    # 行来源标记:''=正常终局/stop 路径写;'recovered'=兜底回填(从 outcomes/decisions 重算)。
    source: str = ""
    # 策略版本戳:本段 run 实际跑的代码版本,record_run_summary 写入时点打戳。
    # ''=未采/旧记录,读空 = 版本未知,不猜。
    code_commit: str = ""
    registry_fingerprint: str = ""



@dataclass
class ExecEvent:
    """执行事件 schema。exec_events 流写入端已停用(动作失败可见性归 journal),现役零生产者;
    字段表保留供后续恢复写入端时复用。
    """
    ts: str = ""
    run_id: str = ""
    round_num: int = 0
    action_family: str = ""         # 动作族(buy/deploy/equip/sell/levelup/refresh/...)
    screen: str = ""                # 画面/时相桶(battle_prep/supply/encounter/...)
    event: str = ""                 # "fail" / "blocked" / "bail" / "success_uncharged"
    reason: str = ""                # 原因码(识别 MISS/点击无效/状态不符/…)
    retry_count: int = 0



@dataclass
class ExogenousEvent:
    """外生事件(exogenous.jsonl):节点类型转换/弹窗/简报/高利害条件触发。"""
    ts: str = ""
    run_id: str = ""
    round_num: int = 0
    kind: str = ""                  # node_enter/popup/briefing/event_choice/level_up(收敛到
    # 有生产者的值,其余见 git 历史):event_choice=overlay 选项选择族(遭遇/策划/武装箱选卡等);
    # sell_income=卖牌执行点实收回金(执行前后 gold 差;decisions 行 actions 是执行前快照);
    # hp_pay=血购执行回执(粒度=击数),载荷均在 choice。遥测禁入决策输入。
    detail: str = ""
    state_snapshot: dict[str, Any] = field(default_factory=dict)   # 触发时的关键字段(hp/gold/bench…)
    choice: dict[str, Any] | None = None  # 结构化载荷:event_choice={event/options/n_options/pick_idx/reason};sell_income={slot/char/gold_delta}

    # 旧记录与其它 kind 恒 None(缺省兼容)。


@dataclass
class SpendUnitRecord:
    """购买单元账框架行(spend_ledger.jsonl;纯观测)。一个购买单元 = 开店→买牌/升级/刷新→关店;
    本行只记 director 执行边界的单元框架事实(边界/耗时/执行结果),plan 动作清单与金真值不在此复制
    ——它们已在 decisions.jsonl(shop plan 行)与 obs_conflicts.jsonl(gold_delta 冲突行),读端 query_spend_ledger join 三流成账。
    """
    schema_version: int = SCHEMA_VERSION
    ts: str = ""
    run_id: str = ""
    plane: int = 0
    round_num: int = 0
    unit_seq: int = 0               # 轮内单元序(1 起;按 (plane,round) 键重计,run 重入不清——同轮多单元恒递增)
    boundary: str = "closed"        # closed=执行返回 / failed=执行返回但未进展 / aborted=执行抛异常
    progressed: bool = False        # executor.execute 的进展判定
    duration_s: float = 0.0         # execute 耗时(秒)
    detail: str = ""                # execute detail(截断;执行失败原因的下钻入口)
    # gold_before = 单元开时点 director 观察 gold;该时点店已关,金恒不可信,只作辅助交叉核对,
    # trusted 恒 False 是常态而非异常。
    gold_before: int | None = None
    gold_before_trusted: bool = False
    # gold_close = 关店实读金,经 set_unit_gold_close 暂存、单元关闭落账时消费填充;
    # 读失败=None,读端分类器记 unknown 不猜。
    gold_close: int | None = None
    gold_close_trusted: bool = False
    # 现无生产写入端,恒缺省 False。
    plan_truncated: bool = False     # True=plan 里有动作未尝试(至终结动作截断丢弃)——口径差非执行失败
    refresh_skipped: str | None = None  # 刷新被跳过的原因(数据行已登记取值含 'max_cap',读端兼容;现无生产写入端);None=未跳过
    refresh_attempted: bool = False  # 本单元内至少点击过一次刷新
    # 刷新点击后牌面是否已变(两帧一致门+牌名集交叉核对);None=未尝试/不可判。
    # 现无生产写入端,字段保留读存量行。
    refresh_board_changed: bool | None = None



