"""流程转点观测·登记机制(kernel):在流程确定性转点上触发一次结构化观测,
承载登记表(``ANCHOR_REGISTRY`` 封闭集)、事件行封装(``AnchorEvent``)与接入调用(``emit_anchor``)。
在役面 = 登记/校验/幂等,零落行:ExogenousEvent 载体出口已停用为恒 no-op 桩,受理后行不落盘。
观测-only 边界:只做数据采集与计数登记,不写状态、不施加效果;payload 的 ``effect_ref`` 槽位恒空(非空 = 红),
API 不收 ctx/session/op 宿主对象。封闭集纪律:新条目先入登记表再接入调用,集外条目 = 红。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sr_od.application.currency_war.kernel import cw_telemetry_exit

# ===== 触发时点轴 =====

ANCHOR_TRIGGER_LANDED: str = 'landed'
#: 发出型(点击发出即置位不等验效)——已登记成员为实机-only 条目,现闭集无。
ANCHOR_TRIGGER_EMITTED: str = 'emitted'
ANCHOR_TRIGGER_BOUNDARY: str = 'boundary'

#: 触发时点轴封闭值域(申报校验用;轴外型 = 红)。
TRIGGER_AXIS: frozenset[str] = frozenset({
    ANCHOR_TRIGGER_LANDED, ANCHOR_TRIGGER_EMITTED, ANCHOR_TRIGGER_BOUNDARY,
})

#: 口径域封闭值域(scope:消费侧跨批对读计数前必核,防口径混用的登记侧预防)。
ANCHOR_SCOPES: frozenset[str] = frozenset({'global', 'plane', 'unit'})


# ===== 登记表行(末段声明八字段)=====

@dataclass(frozen=True)
class AnchorSpec:
    """登记表行(每个观测定义一行)。
    - ``carrier_kind=None``:申报载体为既有多写点面(非单一 ExogenousEvent kind)。
    - ``evidence_required=True``:发出必须带 evidence_refs(留存证据在条目定义内,非事后补采)。
    """

    anchor_id: str
    trigger_type: str
    host: str
    carrier_kind: str | None
    sim_domain: str
    evidence_required: bool
    prerequisite: str
    source: str


# ===== 事件行(七字段封装,全部登记条目共用)=====

@dataclass
class AnchorEvent:
    """一次观测触发的记录行(事件行封装):anchor_id/trigger_type/时点键(ts/run_id/plane/round_num/unit_seq)/
    payload/scope/evidence_refs/produced_by。
    unit_seq 仅商店域动作事件:坐标系 = run 内 (plane, round) 键下的购买单元序(与 spend_ledger.unit_seq
    同坐标系),1 起;取值时机 = 登记期快照,不随执行期重排回写。
    payload 的 ``effect_ref`` 槽位预留恒空(非空 = 红)。
    """

    anchor_id: str
    trigger_type: str
    ts: str
    run_id: str
    plane: int
    round_num: int
    unit_seq: int | None
    payload: dict[str, Any]
    scope: str
    evidence_refs: list[dict[str, str]] = field(default_factory=list)
    produced_by: str = ''

    def to_row(self) -> dict[str, Any]:
        """落载体行的扁平序列;行键用 ``round``(与数据类字段 round_num 同义)。"""
        return {
            'anchor_id': self.anchor_id,
            'trigger_type': self.trigger_type,
            'ts': self.ts,
            'run_id': self.run_id,
            'plane': self.plane,
            'round': self.round_num,
            'unit_seq': self.unit_seq,
            'payload': dict(self.payload),
            'scope': self.scope,
            'evidence_refs': list(self.evidence_refs),
            'produced_by': self.produced_by,
        }


# ===== 登记表(封闭集;新登记条目 = 先改本表再接入调用,集外条目 = 红)=====

ANCHOR_REGISTRY: dict[str, AnchorSpec] = {
    'buy_landed': AnchorSpec(
        anchor_id='buy_landed',
        trigger_type=ANCHOR_TRIGGER_LANDED,
        host='on_outcome(CwActionBuyCardParam) 注册表件(现役登记件在 '
             'cw_buy_card_action.py 执行上报链)',
        carrier_kind='buy_landed',
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='触发口 on_outcome(CwActionBuyCardParam) 随 §6.4 执行器纳入统一结构批成立'
                     '(R-J 已登记待办在案),禁绕纳入统一结构的入口私接触发;payload 类型化槽位'
                     '(含买因槽候裁)随 H2',
        source='统一观察架构 §12.2 buy_landed 行'),
    'sell_landed': AnchorSpec(
        anchor_id='sell_landed',
        trigger_type=ANCHOR_TRIGGER_LANDED,
        host='原宿主=卖牌执行点 sell_income 行写点(recorder.record_sell_income,'
             '已退役)',
        carrier_kind='sell_income',
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='channel 字段补登 + reason→channel 归一映射宿主与封闭'
                     '性守卫随 H2 钉死(发射侧 reason 自由串非闭集本身)',
        source='统一观察架构 §12.2 sell_landed 行'),
    'refresh_landed': AnchorSpec(
        anchor_id='refresh_landed',
        trigger_type=ANCHOR_TRIGGER_LANDED,
        host='原宿主=三写点面(spend_ledger 刷新字段 + shop_snapshots refresh'
             ' 行 + record_refresh_execution/REFRESH bump,均已退役)',
        carrier_kind=None,
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='触发口随 §6.4 执行器纳入统一结构批成立(R-J);试验边界键在日志里暴露'
                     '挂 H2;非单一 kind 载体的锚行落盘面候 H2 申报',
        source='统一观察架构 §12.2 refresh_landed 行'),
    'levelup_landed': AnchorSpec(
        anchor_id='levelup_landed',
        trigger_type=ANCHOR_TRIGGER_LANDED,
        host='prep_actions._level_up 成功路径写点(现役 kind=level_up 行,'
             '同点调 on_level_up 升级标记插入位置)',
        carrier_kind='level_up',
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='击数/扣金扩字段随 H2;禁双行(另立 kind=levelup_landed'
                     ' 与现役行构成同事件两行 = 违指标 3,申报否决)',
        source='统一观察架构 §12.2 levelup_landed 行'),
    'battle_start': AnchorSpec(
        anchor_id='battle_start',
        trigger_type=ANCHOR_TRIGGER_LANDED,
        host='出战验真锚时点(备战标识消失,§6.2)',
        carrier_kind='battle_start',
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='deployed 摘要复用既有观测漏斗(§12.5-5,零新读屏);'
                     '羁绊档位不入锚行(判读离线派生);kind 生产者 = 锚钩子'
                     '体候触发批',
        source='统一观察架构 §12.2 battle_start 行'),
    'node_enter': AnchorSpec(
        anchor_id='node_enter',
        trigger_type=ANCHOR_TRIGGER_BOUNDARY,
        host='画面分派点(cw_loop 外循环分派,进节点分派时点;现役 '
             'node_enter 写点 = 战斗结算后仅辖战斗节点,待纳入统一结构)',
        carrier_kind='node_enter',
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='boundary 触发口与注册表触达机制候 H6 终裁(禁静默选型;'
                     '申报面 = 本表触发时点型列,H1 已裁决);choice 载荷扩 '
                     'tick 回执随 H2',
        source='统一观察架构 §12.2 node_enter 行'),
    'plane_enter': AnchorSpec(
        anchor_id='plane_enter',
        trigger_type=ANCHOR_TRIGGER_BOUNDARY,
        host='过渡相位处理(位面专属过渡屏,§3.4)',
        carrier_kind='plane_enter',
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='boundary 触发口候 H6;过渡相位表并入统一结构(§3.4)为宿主'
                     '接入调用前提',
        source='统一观察架构 §12.2 plane_enter 行'),
    'settlement': AnchorSpec(
        anchor_id='settlement',
        trigger_type=ANCHOR_TRIGGER_BOUNDARY,
        host='结算写端(CwScreenBattleWait 结算观察写端;宿主是 op = '
             'boundary 三锚例外)',
        carrier_kind='settlement',
        sim_domain='实机先行',
        evidence_required=False,
        prerequisite='boundary 触发口候 H6(H6 候选①的例外样本);候选值随 '
                     'H2;效果账本结算插入位置(on_battle_end)接入调用 = 本锚组成'
                     '部分(记录模型设计 §5.1 待办收敛)',
        source='统一观察架构 §12.2 settlement 行'),
}

# ===== payload 值域申报面 =====

#: payload 字段 → 值域闭集的「符号名引用」:键 = anchor_id,内层 = payload 字段名 → '模块.符号' 引用串。
#: kernel 禁上层依赖(如 sell_gate 住 strategies 层),只存引用不抄值;值由装配点经
#: :func:`register_payload_domain_values` 显式注入(缺省关,启动点显式接通)。
PAYLOAD_DOMAIN_REFS: dict[str, dict[str, str]] = {
    'sell_landed': {'channel': 'sell_gate.SELL_CHANNELS'},
}

_ARMED_DOMAIN_VALUES: dict[str, frozenset[str]] = {}


def register_payload_domain_values(ref: str, values: frozenset[str]) -> None:
    """装配点显式注入值域闭集;未申报的引用串拒收(防绕申报面私注值域)。"""
    declared = {r for fields in PAYLOAD_DOMAIN_REFS.values() for r in
                fields.values()}
    if ref not in declared:
        raise ValueError(
            f'值域引用 {ref!r} 未在 PAYLOAD_DOMAIN_REFS 申报(先申报再武装;'
            f'已申报 = {sorted(declared)})')
    _ARMED_DOMAIN_VALUES[ref] = frozenset(values)


# ===== 登记表完整性校验 =====

def validate_registry(
        registry: dict[str, AnchorSpec] | None = None) -> None:
    """登记表逐行校验(模块导入时自检 + 测试消费):触发时点型轴内、
    宿主/sim 适用域非空、载体 kind 形态合法。违规 = 红(炸错不静默收下)。"""
    reg = ANCHOR_REGISTRY if registry is None else registry
    for key, spec in reg.items():
        if spec.trigger_type not in TRIGGER_AXIS:
            raise ValueError(
                f'锚 {key!r} 触发时点型 {spec.trigger_type!r} 不在轴内'
                f'(合法值 = {sorted(TRIGGER_AXIS)},§6.4 轴三型;'
                f'逐锚显式申报禁静默选型)')
        if not spec.host or not spec.sim_domain:
            raise ValueError(f'锚 {key!r} 宿主/sim 适用域申报为空')
        if spec.carrier_kind is not None and not spec.carrier_kind:
            raise ValueError(f'锚 {key!r} carrier_kind 形态非法(空串;'
                             f'多写点面载体请申报 None)')
        if spec.anchor_id != key:
            raise ValueError(f'锚行 anchor_id 与登记键不一致:{key!r}')


validate_registry()


# ===== 幂等键:每真值事件恰一行 =====

_DedupeKey = tuple[str, str, int, int, int | None, str]

_EMITTED_KEYS: set[_DedupeKey] = set()


def reset_anchor_dedupe() -> None:
    """幂等键集复位(测试隔离/局间复位用;键含 run_id,生产跨局不串)。"""
    _EMITTED_KEYS.clear()


# ===== 载体接入调用(事件行 = ExogenousEvent kind 词表,结构化载荷住 choice)=====

def emit_anchor(anchor_id: str, *, plane: int, round_num: int,
                payload: dict[str, Any], scope: str,
                produced_by: str = '',
                unit_seq: int | None = None,
                evidence_refs: list[dict[str, str]] | None = None,
                event_key: str = '', summary: str = '') -> bool:
    """登记一次观测触发;观测-only(不触 run 状态、不施加效果)。返回 True = 已受理≠落盘(载体出口停用恒 no-op);
    run_id 为空(局外)= 返 False 不登记。幂等键 = (anchor_id, run_id, plane, round, unit_seq, event_key),
    重复触发第二发丢弃返 False;event_key = 同一时点键域内多次同名事件的区分词,天然单发条目留空。
    """
    spec = ANCHOR_REGISTRY.get(anchor_id)
    if spec is None:
        raise ValueError(
            f'锚 {anchor_id!r} 未入 ANCHOR_REGISTRY(集外锚 = 红,§12.2 '
            f'封闭集:新锚先登记再接入调用;已登记 = {sorted(ANCHOR_REGISTRY)})')
    if scope not in ANCHOR_SCOPES:
        raise ValueError(
            f'scope {scope!r} 不在口径域封闭值域内(合法 = '
            f'{sorted(ANCHOR_SCOPES)},§12.3:消费侧防口径混用)')
    if payload.get('effect_ref') is not None:
        _bad_ref = payload.get('effect_ref')
        raise ValueError(
            f'effect_ref 槽位恒空(§12.0:效果施加出栈,取值 {_bad_ref!r} '
            f'非空 = 红;消费须先过用户裁决并改守卫)')
    if spec.evidence_required and not evidence_refs:
        raise ValueError(
            f'锚 {anchor_id!r} 申报 evidence_required(判定事实型,指标 5)'
            f':evidence_refs 必填(留证在锚点定义内,非事后补采)')
    for field_name, ref in PAYLOAD_DOMAIN_REFS.get(anchor_id, {}).items():
        value = payload.get(field_name)
        if value is None:
            continue
        values = _ARMED_DOMAIN_VALUES.get(ref)
        if values is not None and value not in values:
            raise ValueError(
                f'payload.{field_name}={value!r} 不在 {ref} 闭集值域内'
                f'(合法 = {sorted(values)};§12.5-4 禁第二套枚举)')
    if spec.carrier_kind is None:
        raise ValueError(
            f'锚 {anchor_id!r} 载体 = 非单一 kind 多写点面(carrier_kind='
            f'None),锚行落盘路由候 H2 申报(§12.2 如实申报,不假装有单'
            f'一载体)')
    run_id = cw_telemetry_exit.current_run_id()
    if not run_id:
        return False
    key: _DedupeKey = (anchor_id, run_id, int(plane), int(round_num),
                       None if unit_seq is None else int(unit_seq),
                       event_key)
    if key in _EMITTED_KEYS:
        return False
    _EMITTED_KEYS.add(key)
    event = AnchorEvent(
        anchor_id=anchor_id, trigger_type=spec.trigger_type,
        ts=datetime.now().isoformat(timespec='seconds'), run_id=run_id,
        plane=int(plane), round_num=int(round_num),
        unit_seq=unit_seq, payload={**payload, 'effect_ref': None},
        scope=scope, evidence_refs=list(evidence_refs or []),
        produced_by=produced_by)
    cw_telemetry_exit.record_exogenous(
        round_num=event.round_num, kind=spec.carrier_kind,
        detail=f'anchor:{anchor_id} {summary}'.rstrip(),
        choice={'anchor': event.to_row()})
    return True
