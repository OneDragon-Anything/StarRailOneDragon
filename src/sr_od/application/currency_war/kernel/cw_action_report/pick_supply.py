"""货币战争动作上报:补给节点选择(report_action_pick_supply_param)。即时单相上报:确认点击后一口写全部效果逻辑态,无发出/落地两相、无证据标志。
写序:内容全未知(三载荷全空)→ bench/equips 值不变翻来源 + ``pick_supply_content_unresolved`` 留存证据行;角色名分支 → 入备战席 + 合成级联(grant_bench_unit_cascade,与商店购买同语义)。
装备分支 0..n 件,主件 → 附加件(画面 y 序):'' 件逐件禁猜,值不变翻来源 + 留存证据 fail-closed(错名不入账),已解析件照常入账(不整批弃);char-only 列(零装备名)装备域零写 + ``pick_supply_no_equip_column`` 留存证据、不发缺陷。
三个 applied 出口前统一调 ``cw_effect_inventory.check_strategy_take_all_supply``:选择事件即耗 1 格配额(银 1/金 2/彩 recurring 无配额),发放源 = 场字段 ``unchosen_supply``;尾部转报 ``report_node_advance``(trigger = ``pick_supply``)——补给选卡确认即节点收尾,确认后直接进下一节点。
动作上报函数族拆分件(每动作一文件;族规约 = 包 ``cw_action_report.__init__`` docstring)。本包 → 状态容器单向依赖。
"""
from __future__ import annotations

from typing import Any

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    apply_equip_acquire_consequence,
    check_strategy_take_all_supply,
    grant_bench_unit_cascade,
)
from sr_od.application.currency_war.kernel.cw_events import (
    normalize_registry_equip_name,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    SCREEN_SHOP_PANEL,
    ChannelSig,
    GameState,
    LogicOutcome,
    _emit_defect,
    _validate_sig,
    effective_node_pos,
    report_node_advance,
    successor_window_stable_screen,
    window_stable_screen_now,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

_PRODUCER: str = 'CwActionPickSupplyParam'

#: 补给单位入账分支入席星级:获取面单位恒 1★,升星只经合成;先验错了会以失配响停暴露。
_SUPPLY_GRANT_STAR: int = 1

#: 补给声明的推进分派类别:取值必须沿用 sim 后端 advance 分派表现役动作名,不自造新词。
_DECL_TRIGGER: str = 'pick_supply'


def _advance_decl(gs: GameState, outcome: LogicOutcome) -> WorldDecl:
    """补给声明的 next_screen 三态现算(构造时点 = 节点推进上报返回后):
    局终 → 空串;推进落账 → 当前生效节点窗稳态屏;被观察态门挡且生效序位
    类型是补给(指针仍停补给节点)→ 生效序位后继的窗稳态屏;其余被挡 →
    同落账式;生效序位缺位 → 商店档(补给选完自动弹店的落点)。
    """
    if outcome.reason == 'match_end':
        return WorldDecl(next_screen='', trigger=_DECL_TRIGGER)
    if outcome.applied:
        return WorldDecl(next_screen=window_stable_screen_now(gs),
                         trigger=_DECL_TRIGGER)
    node = gs.node.value
    if (outcome.reason == 'observation_gate_blocked'
            and node is not None and node.kind == 'supply'):
        return WorldDecl(next_screen=successor_window_stable_screen(gs),
                         trigger=_DECL_TRIGGER)
    if effective_node_pos(gs) is None:
        return WorldDecl(next_screen=SCREEN_SHOP_PANEL, trigger=_DECL_TRIGGER)
    return WorldDecl(next_screen=window_stable_screen_now(gs),
                     trigger=_DECL_TRIGGER)


def resolve_supply_slot_content(
        gs: GameState, slot: int) -> tuple[str, tuple[str, ...]]:
    """按 1 基槽位从对局状态 ``gs.supply`` 取出 (角色名, 归一件名元组)。
    ``slot`` = 补给候选列 1 基物理槽位(1..len(options));取值时机: 上报/回执执行期现读。
    装备件名经 ``normalize_registry_equip_name`` 归一(主件在前,附加件按画面 y 序;未解析件为 ``''``);名单缺席或槽位越界 → AssertionError。
    """
    supply = gs.supply.value
    opts = supply.options if supply is not None else ()
    if not opts or not (1 <= slot <= len(opts)):
        raise AssertionError(
            f'[cw-pick-supply] 补给候选名单缺席或槽位越界: '
            f'slot={slot}, 可用槽位=1..{len(opts)}, supply={supply!r}')
    opt = opts[slot - 1]
    char_name = str(opt.char or '')
    norm_item = normalize_registry_equip_name(opt.equip)
    extra_norm = tuple(
        normalize_registry_equip_name(e) for e in opt.extra_equips)
    return char_name, (norm_item, *extra_norm)


def report_action_pick_supply_param(gs: GameState, param: Any,
                                    sig: ChannelSig) -> LogicOutcome:
    """补给节点选择上报(即时单相:确认点击后一口写全部效果逻辑态)。
    按 1 基 ``param.slot`` 经 :func:`resolve_supply_slot_content` 从 ``gs.supply`` 现读角色与归一件名(名单缺席或越界 → AssertionError)。
    写序 = 模块头;出参 applied=True = 动作受理,出口构造后果声明
    (:func:`_advance_decl` 三态现算);三个落账出口尾部转报
    ``report_node_advance``(trigger = ``pick_supply``,先记完选卡内容再推进,
    效果尾段随推进执行)。内容全未知出口的 reason:带 ``force_unknown`` =
    ``forced_unknown:char_not_recorded``(认不出的角色不入账,下一帧读备战席补上),
    没带 = ``content_unresolved``。
    """
    _validate_sig(sig, ('logic_action',))
    char_name, equip_items = resolve_supply_slot_content(gs, param.slot)
    steps: list[str] = []
    if not char_name and not any(equip_items):
        # 内容全未知(兜底点卡路径):禁猜,受影响域值不变翻来源 + 留存证据。
        for dom, fld in (('bench', gs.bench), ('equips', gs.equips)):
            if fld.value is not None:
                gs.write_logic_rand(fld, fld.value, produced_by=_PRODUCER,
                                    evidence='pick_supply_content_flip',
                                    sig=sig)
                steps.append(f'flip:{dom}')
        _emit_defect(field_name='supply', expected='picked_content',
                     actual='unresolved', evidence='pick_supply_landing',
                     sig=sig, kind='pick_supply_content_unresolved')
        log.info('[cw-pick-supply] 上报(内容未知): %s', '; '.join(steps))
        # 全都要策略的选卡时点检查:三个出口统一调;选一次补给就耗 1 格配额,
        # 本兜底出口也一样——发放源记录不了时只耗格、零发放。
        check_strategy_take_all_supply(gs, sig)
        _advance = report_node_advance(gs, trigger='pick_supply')
        # 带强制参数 = agent 自己看过画面的列:认不出的角色不入账,这笔没记的账由动作 op
        # 穿进状态文案(下一帧读备战席补上);自动局策略兜底选这样的列不带强制参数。
        return LogicOutcome(
            applied=True,
            reason=('forced_unknown:char_not_recorded'
                    if bool(getattr(param, 'force_unknown', False))
                    else 'content_unresolved'),
            world_decl=_advance_decl(gs, _advance))
    if char_name:
        r = grant_bench_unit_cascade(gs, char_name, _SUPPLY_GRANT_STAR,
                                     rand=False, evidence='pick_supply_char',
                                     producer=_PRODUCER, sig=sig)
        steps.append(f'char:{char_name}(placed={r.placed},'
                     f'merge={r.merge_steps})')
    if not any(equip_items):
        # 零装备名分支:本列无装备名读数(char-only 列 / 件名全失读,两形态读链不可分)。
        # 装备域零写、不发缺陷(合法 char-only 列按未解析归因会误发伪缺陷);证据走日志行 + reason。
        # 件名失读的失配由 equips 观察整表覆盖下一帧暴露。
        log.info('[cw-pick-supply] 上报(char=%s 无装备名读数): %s',
                 char_name, '; '.join(steps) or 'no-branch')
        check_strategy_take_all_supply(gs, sig)
        _advance = report_node_advance(gs, trigger='pick_supply')
        return LogicOutcome(applied=True, reason='no_equip_column',
                            world_decl=_advance_decl(gs, _advance))
    # 装备入账分支 0..n 件:主件 → 附加件(画面 y 序),同一确认动作同窗相邻。
    # 非空件入账 + 后果链,'' 件禁猜翻来源 + 留存证据,已解析件照常入账(不整批弃)。
    for _item in equip_items:
        if _item:
            # 装备入账:owned 账面恒标准名(观察摄取 read_equips 产的就是规范名,两边一致)。
            owned = list(gs.equips.value or [])
            owned.append(_item)
            gs.write_logic(gs.equips, owned, produced_by=_PRODUCER,
                           evidence=f'owned[{_item}] +1', sig=sig)
            steps.append(f'owned:{_item}')
            c = apply_equip_acquire_consequence(gs, _item, frame='pick_supply',
                                                rand=False, sig=sig)
            if c.performed:
                steps.append(f'consequence:{c.granted}x{c.star}')
        else:
            # 装备名未解析(归一多/零命中 = 件名不可辨):禁猜,equips 值不变翻来源 + 留存证据。
            if gs.equips.value is not None:
                gs.write_logic_rand(gs.equips, gs.equips.value,
                                    produced_by=_PRODUCER,
                                    evidence='pick_supply_name_unresolved',
                                    sig=sig)
                steps.append('equips_flip')
            _emit_defect(field_name='equips',
                         expected='pick_supply_equip_name',
                         actual='unresolved', evidence='pick_supply_landing',
                         sig=sig, kind='pick_supply_name_unresolved')
    log.info('[cw-pick-supply] 上报(char=%s equips=%s): %s', char_name,
             list(equip_items), '; '.join(steps) or 'no-branch')
    check_strategy_take_all_supply(gs, sig)
    _advance = report_node_advance(gs, trigger='pick_supply')
    return LogicOutcome(applied=True, reason='landing_applied',
                        world_decl=_advance_decl(gs, _advance))
