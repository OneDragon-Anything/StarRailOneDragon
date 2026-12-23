"""货币战争动作上报:卖备战席角色(report_action_sell_bench_param)。
动作上报函数族拆分件(每动作一文件;族规约与解析入口 = 包
``cw_action_report.__init__`` docstring)。状态容器、写入口与观察
写端留在 ``kernel/cw_game_state``,本包 → 状态容器单向依赖。
语义权威版本 = 函数 docstring。
"""

from __future__ import annotations

from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    BENCH_CAPACITY_DEFAULT,
    BenchSlot,
    BenchView,
    ChannelSig,
    Field,
    GameState,
    LogicOutcome,
    Unit,
    _validate_sig,
    bench_slot_is_unknown,
)


def report_action_sell_bench_param(gs: GameState, param: Any,
                                   sig: ChannelSig) -> LogicOutcome:
    """卖备战席上报:bench 该槽置 empty + gold +退款 + 装备回收(C6 守恒)
    + 溢出分支(overflow_warning 在场时腾出槽当帧记溢出件入位,状态容器
    状态条件域无关;身份两分 = 角色入 unit 槽件 / 占席道具入带名槽件——
    ``BenchSlot(kind=BENCH_ITEM_KINDS[名], item=名)`` 查映射编译类别,
    判据 = ``cw_investments.BENCH_ITEM_NAMES`` 词表守卫 +
    ``BENCH_ITEM_KINDS`` 映射查表)。
    入位对象身份缺读(overflow_card 空)= 跳过入位(槽留空等观察),
    卖出语义本体不受阻;有溢出时席必满、自由槽恒唯一,腾出槽落位无歧义。

    槽位空/占位件非 unit/越界 = 陈旧提案,applied=False 零写(等观察
    覆盖);expect 非空且名不符 = stale_proposal 拒绝(live 提案恒 ''
    零行为)。退款基准 = sell_refund(star, bench_char_cost),与 simulate
    卖出分支同一公式。
    目标格是未知格(有东西但认不出):参数没带 ``force_unknown`` = 拒单 ``target_unknown:bench<槽号>``;
    带了照常记账——那一格置空,溢出件入位照旧,卖出收入和装备回收不记(算不出,以下一次读屏为准)。
    """
    _validate_sig(sig, ('logic_action',))
    from dataclasses import replace as _dc_replace

    from sr_od.application.currency_war.kernel.cw_economy import (
        bench_char_cost,
        sell_refund,
    )
    from sr_od.application.currency_war.kernel.cw_reconcile import (
        drop_identity_sidecar,
    )

    _grp_sig = (sig if sig.group_id is not None else _dc_replace(
        sig, group_id=f'act:{sig.actor}@{gs.write_seq + 1}'))

    def _w(target: Field, value: Any, evidence: str) -> None:
        gs.write_logic(target, value, produced_by='CwActionSellBenchParam',
                       evidence=evidence, sig=_grp_sig)

    _bview = gs.bench.value
    bench_slots = list(_bview.slots) if _bview is not None else []
    slot = int(param.slot)   # 备战栏 1 基物理槽位(1-9 → BenchView.slots[slot - 1])
    idx = slot - 1
    if not (1 <= slot <= len(bench_slots)) or bench_slots[idx] is None:
        return LogicOutcome(
            applied=False, reason=f'bench_slot_out_of_range:{slot}')
    target = bench_slots[idx]
    if bench_slot_is_unknown(target):
        if not bool(getattr(param, 'force_unknown', False)):
            return LogicOutcome(
                applied=False, reason=f'target_unknown:bench{slot}')
    elif target.kind != 'unit' or target.unit is None:
        return LogicOutcome(
            applied=False, reason=f'bench_slot_out_of_range:{slot}')
    sold = target.unit   # 未知格没有身份:None
    sold_name = sold.char_id if sold is not None else ''
    if getattr(param, 'expect', '') \
            and sold_name != param.expect:
        return LogicOutcome(
            applied=False,
            reason=(f'stale_proposal:{param.expect}'
                    f'!={sold_name}'))
    bench_slots[idx] = BenchSlot(kind='empty')
    # 溢出分支:席满溢出态(overflow_warning 在场)下卖牌,腾出槽当帧记溢出件入位
    # (游戏侧行为,prep.md 告警节实机建档);占席道具与角色同款语义,道具身份
    # 落带名槽件、禁造假角色;入位角色星级缺读按 1 兜底,下帧实读覆盖修正。
    _ov_warn = gs.overflow_warning.value
    _ov_id = gs.overflow_card.value
    if _ov_warn and _ov_id:
        from sr_od.application.currency_war.kernel.cw_investments import (
            BENCH_ITEM_KINDS,
            BENCH_ITEM_NAMES,
        )
        if _ov_id in BENCH_ITEM_NAMES:
            # 词表外 = 角色入账分支照旧(溢出身份串含观察域来源,须守卫);
            # 词表内直查映射带名构造:发放带名落席 → 溢出串(名字本身)→ 入位槽带名,kind/item 不漂。
            _absorb: BenchSlot = BenchSlot(kind=BENCH_ITEM_KINDS[_ov_id],
                                           item=_ov_id)
        else:
            _absorb = BenchSlot(
                kind='unit', unit=Unit(char_id=_ov_id, star=1, equips=[]))
        bench_slots[idx] = _absorb
        _w(gs.overflow_card, '', 'proj_overflow_absorbed')
        _w(gs.overflow_warning, False, 'proj_overflow_cleared')
    _w(gs.bench, BenchView(slots=bench_slots,
                           capacity=(_bview.capacity
                                     if _bview is not None
                                     else BENCH_CAPACITY_DEFAULT)),
       'proj_sell_bench')
    if sold is None:
        # 未知格卖出:收入按星级和费用算、装备回收按名下的装备算,不知道是谁就记不上;以下一次读屏为准。
        drop_identity_sidecar(gs, ('bench', slot))
        return LogicOutcome(
            applied=True,
            reason=';'.join(p for p in (
                str(getattr(param, 'reason', '') or ''),
                'forced_unknown:income_skipped') if p))
    refund = sell_refund(int(getattr(sold, 'star', 1) or 1),
                         bench_char_cost(sold, gs))
    g = gs.gold.value
    if g is not None:
        _w(gs.gold, int(g) + int(refund), 'proj_sell_refund')
    # 装备回收进 owned 池(C6 装备守恒;原商店分支有/备战域缺口,统一补齐)。
    if sold.equips:
        _w(gs.equips, list(gs.equips.value or []) + list(sold.equips),
           'proj_sell_equips_recover')
    return LogicOutcome(applied=True,
                        reason=str(getattr(param, 'reason', '') or ''),
                        income=int(refund))

