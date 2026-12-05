"""货币战争动作上报:卖上阵角色(report_action_sell_deployed_param)。

动作上报函数族拆分件(每动作一文件;族规约与解析入口 = 包
``cw_action_report.__init__`` docstring)。状态容器、写入口与观察写
端留在 ``kernel/cw_game_state``,本包 → 状态容器单向依赖。
语义权威版本 = 函数 docstring(自 cw_game_state 逐字迁移)。
"""

from __future__ import annotations

from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    Field,
    GameState,
    LogicOutcome,
    _validate_sig,
    unit_is_unknown,
)


def report_action_sell_deployed_param(gs: GameState, param: Any, sig: ChannelSig,
                                      session: object = None) -> LogicOutcome:
    """卖场上单位上报:deployed 视图摘槽(置 None 不移位)→ 单字段整值
    替换写(羁绊计数不随写,``GameState.board`` 读时按上阵行现算;一次写 =
    一次完整语义变更)+ gold +退款 + 装备回收。
    row 非法 / slot 越界 / 空槽或 expect 失配 = applied=False 零写。
    目标格是未知件(有东西但认不出):参数没带 ``force_unknown`` = 拒单 ``target_unknown:<排><槽号>``;
    带了照常记账——那一格置空,条目名下记着的装备退回装备栏,卖出收入不记(算不出,以下一次读屏为准)。

    (row, slot) = 排别('front'/'back') + 排内 1 基画面槽号(front 1-4 /
    back 1-N,N 随 ``back_capacity_of`` 动态 6-9 扩格;读侧直读 deployed
    视图子表,不经定长 10 截断桥)。"""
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
        gs.write_logic(target, value, produced_by='CwActionSellDeployedParam',
                       evidence=evidence, sig=_grp_sig)

    view = gs.deployed.value
    # 定长截断桥(deployed_indexed_of_view 后排 [:6])不适用:扩格帧
    # 后排 7-9 直卖消费位切直读动态视图(桥本体与其余消费方零改动)。
    front: list = list(view.front_slots or []) if view is not None else []
    back: list = list(view.back_slots or []) if view is not None else []
    row = str(getattr(param, 'row', '') or '')
    slot = int(param.slot)
    if row == 'front':
        arr = front
    elif row == 'back':
        arr = back
    else:
        return LogicOutcome(
            applied=False,
            reason=f'deployed_slot_out_of_range:{row}{slot}')
    if not (1 <= slot <= len(arr)) or arr[slot - 1] is None:
        return LogicOutcome(
            applied=False,
            reason=f'deployed_slot_out_of_range:{row}{slot}')
    _sold = arr[slot - 1]
    if unit_is_unknown(_sold) \
            and not bool(getattr(param, 'force_unknown', False)):
        return LogicOutcome(
            applied=False, reason=f'target_unknown:{row}{slot}')
    if getattr(param, 'expect', '') \
            and _sold.char_id != param.expect:
        return LogicOutcome(
            applied=False,
            reason=(f'stale_proposal:{param.expect}'
                    f'!={_sold.char_id}'))
    sold = arr[slot - 1]
    arr[slot - 1] = None
    from sr_od.application.currency_war.kernel.cw_game_state import (
        DeployedView,
    )
    _w(gs.deployed, DeployedView(front_slots=front, back_slots=back),
       'proj_sell_deployed')
    if unit_is_unknown(sold):
        # 未知件卖出:收入按星级和费用算,不知道是谁就记不上;以下一次读屏为准。
        drop_identity_sidecar(gs, (row, slot))
        if sold.equips:
            _w(gs.equips, list(gs.equips.value or []) + list(sold.equips),
               'proj_sell_deployed_equips')
        return LogicOutcome(
            applied=True,
            reason=';'.join(p for p in (
                str(getattr(param, 'reason', '') or ''),
                'forced_unknown:income_skipped') if p))
    refund = sell_refund(int(getattr(sold, 'star', 1) or 1),
                         bench_char_cost(sold, gs))
    g = gs.gold.value
    if g is not None:
        _w(gs.gold, int(g) + int(refund), 'proj_sell_deployed_gold')
    if sold.equips:
        _w(gs.equips, list(gs.equips.value or []) + list(sold.equips),
           'proj_sell_deployed_equips')
    # 事实事件:板面组成变化(sell 落地;overlay 触发层消费,缺省关零开销)
    # (事实事件广播已停用。)
    return LogicOutcome(applied=True,
                        reason=str(getattr(param, 'reason', '') or ''),
                        income=int(refund))
