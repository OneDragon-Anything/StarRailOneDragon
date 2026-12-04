"""货币战争动作上报:补给节点选择(report_action_pick_supply_param)。

**即时单相上报**(行为权威版本 = `skills/sr-od-dev-currency-war/references/flow/action-op.md` §5 PickSupply 行;
用户裁定 2026-09-21 = skills/sr-od-dev-currency-war/references/flow/action-op.md §1 增补 2:动作 op
点完立即上报完整结果):``CwActionPickSupplyOp`` 确认点击后一口写全部
效果逻辑态,无发出/落地两相、无证据标志。写序:

1. **内容全未知**(兜底点卡路径,char_name/norm_item/extra_norm_items
   三载荷全空):bench/equips 值不变翻来源 + ``pick_supply_content_unresolved``
   留存证据行(内容不可辨禁猜,观察覆盖差异收束自愈)——分支逐位保持旧落地补写形态形态;
2. **单位入账分支**(param.char_name):角色入备战席 + 合成级联(:func:
   `grant_bench_unit_cascade`,与商店购买同语义;入席星级 1★ = 获取面
   单位恒 1★、升星仅经合成的先验口径,先验错 = 确定面响停修因非随机);
3. **装备入账分支 0..n 件**(列 = 角色+装备组):集合 = ``(norm_item,
   *extra_norm_items)``,写序 = 主件 → 附加件(画面 y 序),同 sig 同窗
   相邻(同一确认动作的原子面,/ 同 sig 相邻先例)。非空件逐件走
   同形写入:owned += 归一规范名(账面恒标准名——owned 权威写端
   ``read_equips`` 观察摄取本产规范名)+ 获得后果链(:func:
   `cw_effect_inventory.apply_equip_acquire_consequence`,命中后果表则
   送角色入账分支 → bench + 级联);'' 件(归一未解析)逐件禁猜 → equips 值
   不变翻来源 + 留存证据行 fail-closed(错名不入账,观察覆盖自愈),已解析
   件照常入账(不整批弃)。
   **零装备名分支**(char_name 非空 ∧ 装备入账分支集合无非空件):装备域零写
   + 留存证据 ``pick_supply_no_equip_column``(日志行 + 返回 reason 载体;
   装备域无写帧,evidence 参数无处挂)、**不发缺陷**。语义 = 该列零
   装备名读数,覆盖两形态:①char-only 列(人才储备类,合法无装备);
   ②列有装备行但件名全失读——读链层面①②不可分(件名失读即无文本
   条目);失配仍由 equips 观察整表覆盖下一帧暴露(fail-visible)。

装备入栏/后果分支的写语义单点 = 本函数(补给确认无第二写边)。

**后果声明**(动作后果声明化详设 world-decl.md §2 表 #12):applied 出口
构造 ``WorldDecl``(trigger = ``pick_supply``;``next_screen`` = 商店档
——2026-10-29 流程模型对齐:补给选完 overlay 关闭回备战,游戏自动弹出
商店,出战即完成节点(流程模型单一源 =
``skills/sr-od-currency-war/references/01-玩法基础.md`` §2.4「每个节点都按
同一套顺序走」);旧「选卡后画面停留补给屏,随后到的 node_advance 声明才切走」
语义随「确认即推节点」废止),转移事件
广播随本动作单轨切换摘除。

**选卡时点检查插入位置(R-choice)**:三个 applied 出口前统一调
``cw_effect_inventory.check_strategy_take_all_supply``(全都要族发放
条目:银配额 1/金配额 2/彩 recurring 无配额)——选择确认动作的
kernel 唯一入口,live 真选/兜底两态均经此;选择事件即耗 1 格配额(int
配额卡,事件消耗制,含内容全未知兜底轮;彩恒放行零配额格),发放源 = 场
字段 ``unchosen_supply``(检查函数内读,真选分支确认窗已同窗写入本阶段
快照)。未持卡局该检查零写零一次性标志位,全链零变化。

动作上报函数族拆分件(每动作一文件;族规约 = 包 ``cw_action_report.
__init__`` docstring)。本包 → 状态容器单向依赖。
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
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

_PRODUCER: str = 'CwActionPickSupplyParam'

#: 补给单位入账分支入席星级(获取面单位恒 1★,升星仅经合成——先验口径,
#: 声明见模块头;错 = 确定面失配响停修因)。
_SUPPLY_GRANT_STAR: int = 1

#: 补给声明的推进分派类别(封闭集单一源 = sim 后端
#: advance 分派表键集,值零新词沿用现役动作名)。
_DECL_TRIGGER: str = 'pick_supply'

#: 补给声明(宝钻写归 backend ``_on_supply_picked`` 读状态容器现值,本上报
#: 零写;next_screen 权威 = 流程模型(用户口述:补给选完属于自动开店的
#: 触发情形)——选完关闭 overlay 回备战并
#: 自动弹店,稳态 = 商店档)。
_DECL: WorldDecl = WorldDecl(next_screen=SCREEN_SHOP_PANEL,
                             trigger=_DECL_TRIGGER)


def resolve_supply_slot_content(
        gs: GameState, slot: int) -> tuple[str, tuple[str, ...]]:
    """按 1 基槽位从对局状态 ``gs.supply`` 取出 (角色名, 归一件名元组)。

    坐标系: ``slot`` 为补给候选列 1 基物理槽位(1..len(options)),对应
    ``gs.supply.value.options[slot - 1]``;取值时机: 上报/回执执行期现读。
    装备件名统一经 ``normalize_registry_equip_name`` 归一(主件在前,附加件按
    画面 y 序随后;未解析件为 ``''``)。名单缺席或槽位越界 → AssertionError。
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

    按 1 基 ``param.slot`` 经 :func:`resolve_supply_slot_content` 从
    ``gs.supply`` 现读角色与归一件名(名单缺席或越界 → AssertionError)。
    写序 = 模块头 ①内容全未知翻来源留存证据 / ②单位入账分支 / ③装备入账分支 0..n 件
    (主件 → 附加件画面 y 序;'' 件逐件 fail-closed;零装备名列 = 装备域零写 +
    ``pick_supply_no_equip_column`` 留存证据、不发缺陷)。出参 applied=True =
    动作受理,出口构造后果声明(:data:`_DECL`)。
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
        # 全都要族 R-choice 插入位置(三出口统一,选择事件即耗 1 格——本兜底
        # 出口亦然,源不可记录时零发放仅耗格)。
        check_strategy_take_all_supply(gs, sig)
        return LogicOutcome(applied=True, reason='content_unresolved',
                            world_decl=_DECL)
    if char_name:
        r = grant_bench_unit_cascade(gs, char_name, _SUPPLY_GRANT_STAR,
                                     rand=False, evidence='pick_supply_char',
                                     producer=_PRODUCER, sig=sig)
        steps.append(f'char:{char_name}(placed={r.placed},'
                     f'merge={r.merge_steps})')
    if not any(equip_items):
        # 零装备名分支(char-only 列 / 件名全失读,两形态读链不可分):
        # 本列无装备名读数,装备域零写(无预测无期望,零翻来源)+ 留存证据
        # (日志行 + reason;装备域无写帧,evidence 参数无处挂)、不发
        # 缺陷——现役 else 分支按 item='' 归因会把合法 char-only 列误发
        # 「装备名未解析」缺陷,本分支消除该伪缺陷;件名失读子况的失配
        # 仍由 equips 观察整表覆盖下一帧暴露(fail-visible)。
        log.info('[cw-pick-supply] 上报(char=%s 无装备名读数): %s',
                 char_name, '; '.join(steps) or 'no-branch')
        check_strategy_take_all_supply(gs, sig)
        return LogicOutcome(applied=True, reason='no_equip_column',
                            world_decl=_DECL)
    # 装备入账分支 0..n 件:主件 → 附加件(画面 y 序),同 sig 同窗相邻(同一
    # 确认动作的原子面);非空件 = owned += 规范名 + 获得后果链(获得即
    # 送),'' 件逐件禁猜翻来源留存证据 fail-closed(已解析件照常入账)。
    for _item in equip_items:
        if _item:
            # 装备入账分支:owned += 规范名(账面恒标准名;单一源 = gs.equips
            # 现读-改写-回写,与 cw_exec_state 确认族同形)。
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
            # 装备名未解析:禁猜,equips 值不变翻来源 + 留存证据(分层归一
            # 多/零命中 = 件名不可辨,错名不入账由观察覆盖自愈)。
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
    return LogicOutcome(applied=True, reason='landing_applied',
                        world_decl=_DECL)
