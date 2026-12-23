"""cw4 备战决策入口(十段全扫工序):每帧从第 0 步向下扫描,执行第一个满足
条件的步骤并返回其动作,下一帧重新扫描(单动作循环)。
工序:第 0 步 溢出告警自救 → 前置步 计划游标逐帧消化 → 第 1 步 商店随机态重开 →
第 2 步 点开消耗品 → 第 3 步 晶矿 → 第 4 步 升级检查 → 第 5 步 商店会话 →
第 6 步 部署调整 → 第 7 步 装备与工具 → 第 8 步 节末凑息 → 第 9 步 出战。
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_economy import (
    cap_resolved_of_session,
    in_must_spend_zone,
    next_interest_line,
)
from sr_od.application.currency_war.kernel.cw_exec_state import BENCH_CAPACITY
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_entries_of,
    bench_free_slots,
    clear_shop_randomized_pending,
    deployed_rows_of,
    game_state_of,
    gold_of,
    level_of,
    max_units_of,
    node_kind_of,
    round_num_of,
    shop_randomized_pending_of,
    team_size_used_of,
)
from sr_od.application.currency_war.kernel.cw_prep_actions import (
    ore_click_targets_of,
    select_ore_clicks,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwAction,
    CwActionCollectOreParam,
    CwActionFurnaceUseParam,
    CwActionLevelUpParam,
    CwActionLuckyTokenUseParam,
    CwActionMoveUnitParam,
    CwActionObsParam,
    CwActionOpenBookcardParam,
    CwActionOpenBoxParam,
    CwActionOpenShopParam,
    CwActionOpenTomeParam,
    CwActionPerfectProjectorUseParam,
    CwActionPrecisionWrenchUseParam,
    CwActionPrivilegeCardUseParam,
    CwActionSellBenchParam,
    CwActionSellDeployedParam,
    CwActionStaffProjectorUseParam,
    CwActionStartBattleParam,
    CwActionWearEquipParam,
    CwActionWrenchUseParam,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
    mandate,
    session_scope,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.sell_candidates import (
    SellCandidate,
    evaluate_sell_candidates,
    sell_line_membership,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn import predicates

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_registry import (
        DecisionV2Registry,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
        MandateFrame,
    )

log = logging.getLogger(__name__)


#: ev_arm 值域;备战域 EV pass 不在十段工序内,本常量供商店域 shop.py 校验消费。
EV_ARM_VALUES: tuple[str, ...] = ('skeleton_only', 'full')


def _deployed_units_of(gs: GameState) -> list:
    """上场单位域紧缩序(deployed 两子表的 Unit,前排在前;本模块单一读点)。"""
    front, back = deployed_rows_of(gs)
    return [d for d in (*front, *back) if d is not None]


def _ore_bench_free(gs: GameState) -> int:
    """席自由槽读数(晶矿步「席位未满」判据输入,读口 = ``bench_free_slots``)。
    bench 未观察(free 为 None)→ 返回 BENCH_CAPACITY,宁多收晶矿不误卖;非 None 按物理现读。"""
    _free = bench_free_slots(gs)
    return BENCH_CAPACITY if _free is None else max(0, int(_free))


#: 单帧采晶矿点击预算上界(防线常量,非做/不做闸门):席满时越界点击落空,
#: 批间由晶矿计数自然回补。执行层另有硬帽 kernel ORE_CLICK_HARD_CAP;
#: kernel select_ore_clicks 消费本常量为预算参数,禁再内联字面 3。
ORE_CLICK_BATCH_MAX_K: int = 3

# ===== 帧稳定截断分类(增删条目须同步 skills/sr-od-dev-currency-war/references/flow/action-op.md)=====

#: 截断点:该动作可作序列最后一个动作发出,其后截断。
#: 武装箱选卡 = 画面 op 分发,非动作词表成员;
#: 穿戴/工具原子在列:穿戴即合成/网格 reflow,后续画面不可静态预测。
_TRUNCATION_POINTS: tuple[type, ...] = (
    CwActionOpenBoxParam, CwActionOpenTomeParam, CwActionOpenShopParam,
    CwActionOpenBookcardParam,
    CwActionWearEquipParam, CwActionFurnaceUseParam, CwActionPrivilegeCardUseParam, CwActionWrenchUseParam, CwActionPrecisionWrenchUseParam,
    CwActionStaffProjectorUseParam, CwActionPerfectProjectorUseParam, CwActionLuckyTokenUseParam,
)
#: 终点(只能作序列最后一个动作;CwActionStartBattleParam = 出战环出口)
_TERMINAL: tuple[type, ...] = (CwActionStartBattleParam,)
#: 可续(画面零迁移/坐标不变)
_CONTINUABLE: tuple[type, ...] = (
    CwActionLevelUpParam,
    # 重观察动作(in_place = 当前画面环内重观察):零迁移/零坐标,
    # 满足「可续」;发出面 = 备战决策环无动作可发帧,单一动作级发出。
    CwActionObsParam,
)
#: 条件续:bench 索引结构恒稳 + 名-槽一致性复检,board 空位/星级合成按
#: 前序动作静态推出,推不出即截断(CwActionCollectOreParam 常态可续,
#: 末批可能掉箱后截断)。
_CONDITIONAL: tuple[type, ...] = (
    CwActionSellBenchParam, CwActionSellDeployedParam,
    CwActionMoveUnitParam,                      # 统一拖动(部署统一批;bench 源/目标槽复检同 SellBench 形)
    CwActionCollectOreParam,                          # 条件:常态可续;末批可能掉箱后截断
)


def classify_frame_stability(action: CwAction) -> str:
    """单动作帧稳定分类。
    返回:'continue' / 'conditional' / 'truncation' / 'terminal' / 'unknown'(词表外/无分类 = fail-closed)。
    """
    for t in _TERMINAL:
        if isinstance(action, t):
            return 'terminal'
    for t in _TRUNCATION_POINTS:
        if isinstance(action, t):
            return 'truncation'
    for t in _CONDITIONAL:
        if isinstance(action, t):
            return 'conditional'
    for t in _CONTINUABLE:
        if isinstance(action, t):
            return 'continue'
    return 'unknown'


def truncate_frame_stable(actions: list[CwAction],
                          session: StrategySession | None = None,
                          *, bench_slots: set[int] | None = None,
                          ) -> list[CwAction]:
    """帧稳定截断动作发出器:逐动作判「本动作执行后的画面状态能否静态推出」,
    推不出(截断点/终点/词表外)→ 该动作处截断,丢弃的后续动作逐个计数 emitter_post_truncation_dropped。
    ``bench_slots`` = 备战栏 1 基物理槽号占用集;None = 复检语境缺失,按条件成立续发。
    """
    counters: dict | None = None
    if session is not None:
        got = getattr(state_of(session), 'cw4_counters', None)
        if isinstance(got, dict):
            counters = got

    def _count(key: str, n: int = 1) -> None:
        if counters is not None:
            counters[key] = counters.get(key, 0) + n

    out: list[CwAction] = []
    slots: set[int] | None = set(bench_slots) if bench_slots is not None else None

    def _cut() -> list[CwAction]:
        # 截断收尾:丢弃尾动作逐个计数(零静默披露)
        _count('emitter_post_truncation_dropped', len(actions) - len(out))
        return out

    for i, a in enumerate(actions):
        kind = classify_frame_stability(a)
        if kind == 'unknown':
            _count('emitter_unknown_action_truncated')
            return _cut()       # 词表外:该动作处截断(不猜测分类)
        if kind == 'conditional':
            if isinstance(a, CwActionCollectOreParam):
                has_later_batch = any(
                    isinstance(a2, CwActionCollectOreParam) for a2 in actions[i + 1:])
                out.append(a)
                if not has_later_batch:
                    return _cut()  # 末批可能掉箱 ⇒ 其后截断(判型内语义)
                continue
            if isinstance(a, CwActionSellBenchParam):
                if slots is not None and a.slot not in slots:
                    _count('emitter_conditional_truncated')
                    return _cut()  # 名-槽一致性复检失败:推不出即截断
                out.append(a)
                if slots is not None:
                    slots.discard(a.slot)
                continue
            if isinstance(a, CwActionMoveUnitParam):
                # 统一拖动复检:源 bench 槽与 slots 同为 1 基;源槽发出即保守释放
                # (交换回填/清空的后续引用都按新观察重建,不依赖回填位置),
                # 目标 bench 槽登记占用。
                if slots is not None and a.src_domain == 'bench' \
                        and a.src_slot not in slots:
                    _count('emitter_conditional_truncated')
                    return _cut()
                out.append(a)
                if slots is not None:
                    if a.src_domain == 'bench':
                        slots.discard(a.src_slot)
                    if a.dst_domain == 'bench':
                        slots.add(a.dst_slot)
                continue
            # CwActionSellDeployedParam:deployed 槽表槽位恒稳,序列内成立
            out.append(a)
            continue
        out.append(a)
        if kind in ('truncation', 'terminal'):
            return _cut()
    return out


def _emit_deploy_moves_scoped(out: list, frame: MandateFrame,
                              session: StrategySession, state: GameState,
                              tag: str) -> None:
    """告警帧态 1 上阵安置动作发出点:告警帧跳过部署搜索,bench 真单位直落
    场上空槽腾席(统一拖动);上阵纯为腾槽保命,告警解除后下轮全扫恢复常规部署。
    选人 = bench 扫描序(占位件/板上同名剔除),救援只求确定性腾槽,排序质量无诉求。
    上阵规模前置:占用(含光环额外占用)到上限即停发(读数就绪才拦,判据同
    统一拖动 op 闸)——空格放不进,余下候选交点开消耗品/卖出腾位。
    """
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_entries_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
        _slot_cid,
        deploy_slot_plans,
    )
    bench = bench_entries_of(state)
    on_board = set(frame.deployed_names)
    # 选人:bench 真单位(占位件经解包口剔除)∧ 名不在板上(同名去重);
    # 未识别 char_id='' 不在 on_board,恒可上阵。
    up_idx = [i for i, b in enumerate(bench)
              if bench_slot_unit(b) is not None
              and _slot_cid(b) not in on_board]
    if not up_idx:
        return
    _comp = getattr(state_of(session), 'target_comp', None)
    # 后排格数快照:发出点经 back_capacity_of 取值填 MoveUnit.back_slot_count(生成期快照,与 deploy_diff 发出面同式)。
    from sr_od.application.currency_war.kernel.cw_game_state import (
        back_capacity_of,
        cap_observed_of,
        max_units_of,
        team_size_used_of,
    )
    _bsc = back_capacity_of(state)
    # 余量 = 上限 − 现占用;读数未就绪 = 不拦(None,与统一拖动 op 闸一致)。
    _vacancy: int | None = None
    if state.deployed.value is not None and cap_observed_of(state):
        _vacancy = max_units_of(state) - team_size_used_of(state)
    for _i, (bi, row, slot) in enumerate(
            deploy_slot_plans(bench, up_idx, _comp, state)):
        if _vacancy is not None and _i >= _vacancy:
            break   # 规模占用到上限:再上场放不进,余下候选交腾位路径
        out.append(mandate.Emitted(
            CwActionMoveUnitParam(
                src_domain='bench', src_slot=int(bi) + 1,
                dst_domain=row, dst_slot=int(slot),
                reason='m0_self_rescue_deploy',
                back_slot_count=_bsc),
            True, tag))


# ============================================================ emit(十段全扫)


def emit(session: StrategySession,
         config: object, *,
         registry: DecisionV2Registry | None = None) -> list[Emitted]:
    """备战决策入口十段全扫:每帧从第 0 步向下扫描,首中步返回其动作序列,
    全部不中 → 第 9 步出战;返回 Emitted 列表交 bridge 截断。
    ``config`` = 调用方透传,现行无消费面;``registry`` = 上下文注册表注入(装备计划等级帽等)。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )

    st = state_of(session)
    if getattr(st, 'cw4_counters', None) is None:
        st.cw4_counters = {}

    # 全函数只在此取一次状态容器,禁二次 game_state_of(保证同帧同视图)。
    gs = game_state_of(session)
    _round_num = round_num_of(gs)

    # 入口序:先同步金账面(吸收备战域卖出/买经验的上报差值),
    # 再做合成失效检测(任意 3★ 合成结果帧,按持有 3★ 集合帧差检测)。
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        shop_session as shop_sess,
    )
    shop_sess.sync_gold_ledger(gs)
    shop_sess.detect_merge_result_frame(gs)

    # k_members = 统一线内名单(候选 ∪ 配方 ∪ 锁定线的并集),只经
    # sell_line_membership 取得,禁另搓第二份名单;stop_flag 构造性 False,
    # 成型停买线是买面判据,消费位在商店域 shop.py。
    k_members = tuple(sorted(sell_line_membership(gs)))
    # K 空窗回退:名单真空(未锁定 ∧ 候选/配方全空)时向 cw_intention
    # 取回退名单,与商店域同源,禁复制兜底逻辑;意向容器缺失 = 供给缺帧,
    # 保守不回退。
    if not k_members:
        from sr_od.application.currency_war.kernel import cw_intention
        _ist = getattr(st, 'v3_intention', None)
        if _ist is not None:
            _fb, _band = cw_intention.k_empty_window_fallback(
                gs, _ist, session=session, registry=registry)
            if _fb:
                k_members = tuple(sorted(_fb))
                st.cw4_counters[f'prep_k_fallback_{_band}'] = \
                    st.cw4_counters.get(f'prep_k_fallback_{_band}', 0) + 1
    _bench = bench_entries_of(gs)
    _deployed = _deployed_units_of(gs)
    frame = mandate.MandateFrame(
        gold=gold_of(gs),
        level=level_of(gs),
        bench=list(_bench), deployed=list(_deployed),
        deploy_cap=max_units_of(gs),
        team_size_used=team_size_used_of(gs),
        node_type=node_kind_of(gs),
        stop_flag=False, k_members=k_members,
        round_num=_round_num,
        owned_equips=(list(gs.equips.value)
                      if gs.equips.value is not None else None),
        overflow_warning=bool(gs.overflow_warning.value))

    # —— 第 0 步:溢出告警自救——告警 = 备战席 9 格全满且溢出位有卡,
    # 阻断出战,唯一解除方式是腾出备战席空槽;自救序按损失递增排列,
    # 每帧重评取首个可行,无试错计数;告警帧不执行其余任何步骤。
    if bool(gs.overflow_warning.value):
        _rescue = _step0_overflow_self_rescue(session, gs, frame)
        return _rescue   # 含 [] = 防御分支零动作返回主循环(不出战)

    # —— 前置步:计划游标逐帧消化——商店决策一次定型,备战照单执行
    # 零重验;槽在期间本步优先于第 1-9 全部步(计划未完成不出战);
    # 被第 0 步自救抢占的帧本步不运行,卡死计数不累加也不清零。
    _plan_out = _step_yield_plan(session, gs)
    if _plan_out is not None:
        return _plan_out

    # —— 第 1 步:商店随机态重开——信号在 = 商店有未处理的随机态新牌面
    # (含商业间谍偷入备战席的 3 张);序 = 清 handled 标记 → 开店进店
    # → 清信号。信号由升级值变更回调写入(任意经验来源升级触发)。
    if shop_randomized_pending_of(gs):
        session_scope.clear_shop_handled(gs)
        clear_shop_randomized_pending(gs)
        st.cw4_counters['shop_randomized_reopen'] = \
            st.cw4_counters.get('shop_randomized_reopen', 0) + 1
        return [Emitted(CwActionOpenShopParam(),
                        True, 'step1_shop_randomized_reopen')]

    # —— 第 2 步:点开消耗品(书册卡 → 补给箱 → 星徽秘典)——弹窗由
    # 外循环画面分发接住,处理后回备战重新全扫(弹窗不是工序步骤)。
    _open_act = _consumable_open_action(gs)
    if _open_act is not None:
        return [_open_act]

    # —— 第 3 步:晶矿——
    _ore_out = _step2_ore(session, gs)
    if _ore_out:
        return _ore_out

    # —— 第 4 步:升级检查——判据每帧重评;资格门全链 =
    # criteria/levelup.upgrade_gate_verdict(两屏同参);通过 → 单帧原子整批发射
    # + 清 handled 标记;金不足 → 整批推迟等节点收入(不卖牌凑金),拒因键 levelup_fund_line_defer。
    levelup_actions: list[Emitted] = _step3_level_up(session, gs, registry)
    if levelup_actions:
        return levelup_actions

    # —— 第 5 步:商店会话——入口先做解拦复核(判定本体 =
    # criteria/shop_session),再判已处理标记 ≠ 当前节点号;满足 → 开店
    # (备战侧决策性开店的唯一来源)。
    if _step4_shop_session_pending(session, gs):
        return [Emitted(CwActionOpenShopParam(), True, 'step4_shop_session')]

    # —— 第 6 步:部署调整(排在商店会话之后:先逛店再统一部署)——
    _deploy_out = _step5_deploy(session, gs, frame, levelup_actions)
    if _deploy_out:
        return _deploy_out

    # —— 第 7 步:装备与工具(工具判据 = kernel/cw_equip_env.evaluate_tool_actions,固定在部署之后)——
    _equip_out = _step6_equip_tools(session, gs, registry)
    if _equip_out:
        return _equip_out

    # —— 第 8 步:节末凑息——所有花费决策完成后的最终利息线检查
    # (为买而卖在会话内,为息而卖在本步;息按节末金位结算,
    # 提前卖会被后续购买把金位吃回去)。
    _interest_out = _step7_node_end_interest(session, gs)
    if _interest_out:
        return _interest_out

    # 纯观测零行为:target 空窗 ∧ 濒死带 ∧ 域外 ∧ 持金 ∧ 本帧零金消费
    # 的帧计数,暴露金滞留入败局;仅到达第 8 步之后的帧入键,
    # 消耗品/开店/部署/装备帧提前返回不入键。
    if (gold_of(gs) > 0
            and session_scope.direction_comp_of(session) is None
            and not in_must_spend_zone(gold_of(gs), session)
            and (predicates.p1_blood_floor(gs)
                 or predicates.p2_blood_floor(gs))):
        st.cw4_counters['terminal_targetless_idle'] = \
            st.cw4_counters.get('terminal_targetless_idle', 0) + 1

    # —— 第 9 步:出战——以上全部步骤无动作时到达(备战环唯一完成态);
    # 出战前置动作由 bridge 发出,出战就绪帧会短路本 emit;
    # 受限商店访问帧不受会话标记覆盖(豁免在前置位承载)。
    return [Emitted(CwActionStartBattleParam(), True, 'battle')]


# ============================================================ 第 0 步:溢出告警自救


def _consumable_open_action(gs: GameState) -> Emitted | None:
    """备战席消耗品点开动作(第 1 步主体;第 0 步态 2 复用):bench 槽位
    kind ∈ bookcard/supply_box/tome,点开顺序 = 书册卡 → 补给箱 → 星徽秘典。
    动作参数 slot = 物理槽号(下标 + 1,执行器按槽号现算点击坐标)。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )
    _slots = (gs.bench.value.slots if gs.bench.value is not None else [])
    for kind, atom_cls, tag in (
            ('bookcard', CwActionOpenBookcardParam, 'prep_bookcard'),
            ('supply_box', CwActionOpenBoxParam, 'prep_box'),
            ('tome', CwActionOpenTomeParam, 'prep_tome')):
        idx = next((i for i, s in enumerate(_slots)
                    if s is not None and s.kind == kind), None)
        if idx is not None:
            return Emitted(atom_cls(slot=idx + 1), True, tag)
    return None


def _step0_overflow_self_rescue(session: StrategySession, gs: GameState,
                                frame: MandateFrame) -> list[Emitted]:
    """第 0 步溢出告警自救序:① 上阵安置(免费)→ ② 点开消耗品(免费;
    占席道具不可卖但可点开)→ ③ 卖出(有损)→ ④ 防御分支零动作返回主循环。
    按损失递增每帧重评取首个可行,无试错计数;deployed = 0 帧卖出哑火,主路径是态 1。
    """
    # 态 1:上阵安置(免费腾位;选人 = bench 扫描序,发射器内自带空候选短路)。
    if frame.deploy_vacancy > 0:
        _out: list[Emitted] = []
        _emit_deploy_moves_scoped(_out, frame, session, gs,
                                  'm0_self_rescue_deploy')
        if _out:
            return _out
    # 态 2:点开消耗品(免费;占席道具腾槽)。
    _open_act = _consumable_open_action(gs)
    if _open_act is not None:
        return [_open_act]
    # 态 3:卖出(有损;评估器 'self_rescue' 场景 = 自救扩展面)。
    _cands, _why = evaluate_sell_candidates(gs, 'self_rescue')
    if _cands:
        return _emit_sell_candidate(
            session, gs, _cands[0], reason='self_rescue_sell',
            tag='m0_self_rescue_sell', counter='self_rescue_sell')
    # 态 4:防御性分支(结构不可达;识别异常形态零动作返回主循环)。
    st = state_of(session)
    st.cw4_counters['self_rescue_no_exit'] = \
        st.cw4_counters.get('self_rescue_no_exit', 0) + 1
    log.warning('[cw!][self-rescue] 溢出告警帧自救序全不可行'
                '(态 4 防御分支;拒因键 = %s)', _why)
    return []


# ============================================================ 前置步:计划游标


def _yield_plan_fail(st, counters: dict, plan) -> None:
    """计划失败出口:清计划槽 + 置 x_path_failed 失败标记(下轮商店让位评估
    据此排除场上件)+ 恢复扫描。计数键按计划语境分键:
    席位 → yield_plan_failed_priority_insufficient,纯金 → yield_plan_failed_priority_insufficient_gold。
    """
    st.yield_plan = None
    st.x_path_failed = True
    _key = ('yield_plan_failed_priority_insufficient'
            if plan.context == 'seat'
            else 'yield_plan_failed_priority_insufficient_gold')
    counters[_key] = counters.get(_key, 0) + 1


def _step_yield_plan(session: StrategySession,
                     gs: GameState) -> list[Emitted] | None:
    """前置步:逐帧消化计划步骤序列(零重验零搜索——商店决策一次定型,备战
    只做执行:卖步骤按名现读落位,驱板步骤按名集覆盖比对);执行失败或
    级联卡死 → _yield_plan_fail;无动作帧发 in_place 重观察,卡死计数照常累加。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        back_capacity_of,
        bench_units_of,
        effective_node_pos,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
        YieldPlan,
    )
    st = state_of(gs)
    plan: YieldPlan | None = st.yield_plan
    if plan is None:
        return None
    # 节点戳双保险(与 shop_handled 同形态):戳缺失或不等 = 跨节点残留,失效清槽。
    if plan.node_stamp is None or plan.node_stamp != effective_node_pos(gs):
        st.yield_plan = None
        st.cw4_counters['yield_plan_stamp_mismatch'] = \
            st.cw4_counters.get('yield_plan_stamp_mismatch', 0) + 1
        return None
    counters: dict = st.cw4_counters
    front, back = deployed_rows_of(gs)
    _board_names = {str(d.char_id or '') for d in (*front, *back)
                    if d is not None and d.char_id}
    _bench_names = {str(u.char_id or '') for u in bench_units_of(gs)
                    if u is not None and u.char_id}
    while plan.cursor < len(plan.steps):
        step = plan.steps[plan.cursor]
        if step.kind == 'sell':
            _on_board = step.name in _board_names
            _on_bench = (not _on_board) and step.name in _bench_names
            if _on_board or _on_bench:
                if step.issued:
                    # 上帧已发出 ∧ 目标仍在原域 = 卖出执行层失败 → ③。
                    _yield_plan_fail(st, counters, plan)
                    return None
                step.issued = True
                counters['yield_plan_step'] = \
                    counters.get('yield_plan_step', 0) + 1
                mandate.record_round_sold(session, gs, step.name)
                if _on_board:
                    _dpos = _deployed_idx_by_name(gs, step.name)
                    if _dpos is None:
                        # 名在场但槽位对位失配(陈旧帧)→ fail-closed 走③。
                        _yield_plan_fail(st, counters, plan)
                        return None
                    _drow, _dslot = _dpos
                    return [Emitted(
                        CwActionSellDeployedParam(
                            row=_drow,
                            slot=_dslot,
                            back_slot_count=back_capacity_of(gs)),
                        True, 'yield_plan_sell')]
                _bidx = mandate._bench_container_idx_by_compact(
                    gs, _bench_compact_idx(gs, step.name))
                if _bidx is None:
                    _yield_plan_fail(st, counters, plan)
                    return None
                return [Emitted(
                    CwActionSellBenchParam(slot=_bidx + 1,
                                           reason='yield_plan_sell'),
                    True, 'yield_plan_sell')]
            # 目标已不在场/席:未发出 = 计划失效(V 不在场)→ 走失败出口;已发出 = 卖出生效,推进。
            if step.issued:
                plan.cursor += 1
                continue
            _yield_plan_fail(st, counters, plan)
            return None
        # deploy 步骤:拖动与重观察交替;进展 = 已就位名字数(名+排+星全对),
        # 连续 2 次重观察不增(含无动作帧)→ 级联卡死走失败出口;
        # 无动作可发帧发 in_place 重观察,扫描不前进,卡死计数照常累加。
        from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
            deploy_diff,
        )
        _t = plan.target_board or {}
        if plan.pending_reobserve:
            plan.pending_reobserve = False
            return [Emitted(CwActionObsParam(scope='in_place'),
                            True, 'yield_plan_reobserve')]
        _settled = deploy_diff.settled_count(gs, _t)
        if _settled > plan.progress_mark:
            plan.progress_mark = _settled
            plan.stall_frames = 0
        else:
            plan.stall_frames += 1
            if plan.stall_frames >= 2:
                # 连续 2 次重观察后 diff 无进展 → 级联卡死 → ③。
                _yield_plan_fail(st, counters, plan)
                return None
        if deploy_diff.diff_settled(gs, _t):
            plan.cursor += 1
            continue   # T 已就位 → 步骤完成(序列尽则下方清槽)
        _actions = deploy_diff.deploy_diff_actions(gs, _t)
        if not _actions:
            # 无动作帧:in_place 重观察,扫描不前进,卡死计数已累加。
            return [Emitted(CwActionObsParam(scope='in_place'),
                            True, 'yield_plan_hold')]
        plan.pending_reobserve = True
        counters['yield_plan_step'] = \
            counters.get('yield_plan_step', 0) + 1
        return [Emitted(_actions[0], True, 'yield_plan_deploy')]
    # ② 序列空 → 清槽 → 扫描继续(开店由第 5 步常规机制发,SF-10)。
    st.yield_plan = None
    counters['yield_plan_completed'] = \
        counters.get('yield_plan_completed', 0) + 1
    return None


def _bench_compact_idx(gs: GameState, name: str) -> int | None:
    """bench 紧缩占席序下标 → 名对位(现读定位);陈旧帧名不在席 = None。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    for _compact, slot in enumerate(bench_entries_of(gs)):
        _u = bench_slot_unit(slot)
        if _u is not None and str(_u.char_id or '') == name:
            return _compact
    return None


def _deployed_idx_by_name(gs: GameState, name: str) -> tuple[str, int] | None:
    """场上名 → deployed (row, 排内 1 基槽号);场上同名唯一性不变量下
    首中即真;不在场 = None。"""
    _d = mandate._deployed_container_idx(
        gs, next((u for u in _deployed_units_of(gs)
                  if str(u.char_id or '') == name), None))
    return _d


def _plan_slot_for(gs: GameState, session: StrategySession,
                   compact_idx: int, name: str) -> tuple[str | None, int]:
    """驱板步骤落位算术(复用 ``deploy_slot_plans``:排路由 + 前排保证 + 空槽选择)。
    返回 (row, slot);排容量不可得(两排满)→ (None, 0) = 无动作帧,交卡死计数。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
        deploy_slot_plans,
    )
    _comp = getattr(state_of(gs), 'target_comp', None)
    _plans = deploy_slot_plans(bench_entries_of(gs), [compact_idx],
                               _comp, gs)
    if not _plans:
        return None, 0
    _bi, _row, _slot = _plans[0]
    return _row, int(_slot)


def _emit_sell_candidate(session: StrategySession, gs: GameState,
                         cand: SellCandidate, *, reason: str, tag: str,
                         counter: str) -> list[Emitted]:
    """卖出候选动作发出点(第 0/2/7 步共用):候选 idx = 紧缩占席序下标 →
    状态容器槽位/行序下标(动作参数坐标系),失配 = 陈旧帧 fail-closed 零动作。
    record_round_sold = 轮内新鲜度排除账本(非试错计数);观测键 <counter>_tier_<n>/<counter>_rng_tail_hit 随发出落账。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        back_capacity_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )
    st = state_of(session)
    if cand.zone == 'bench':
        vidx = mandate._bench_container_idx_by_compact(gs, cand.idx)
        if vidx is None:
            st.cw4_counters[f'{counter}_stale_idx'] = \
                st.cw4_counters.get(f'{counter}_stale_idx', 0) + 1
            return []
        mandate.record_round_sold(session, gs, cand.char_id)
        st.cw4_counters[counter] = st.cw4_counters.get(counter, 0) + 1
        if cand.tier is not None:
            _tk = f'{counter}_tier_{int(cand.tier)}'
            st.cw4_counters[_tk] = st.cw4_counters.get(_tk, 0) + 1
        if cand.rng_tail_hit:
            _rk = f'{counter}_rng_tail_hit'
            st.cw4_counters[_rk] = st.cw4_counters.get(_rk, 0) + 1
        return [Emitted(CwActionSellBenchParam(slot=vidx + 1,
                                               reason=reason),
                        True, tag)]
    dpos = mandate._deployed_container_idx(gs, cand.unit)
    if dpos is None:
        st.cw4_counters[f'{counter}_stale_idx'] = \
            st.cw4_counters.get(f'{counter}_stale_idx', 0) + 1
        return []
    drow, dslot = dpos
    mandate.record_round_sold(session, gs, cand.char_id)
    st.cw4_counters[counter] = st.cw4_counters.get(counter, 0) + 1
    if cand.tier is not None:
        _tk = f'{counter}_tier_{int(cand.tier)}'
        st.cw4_counters[_tk] = st.cw4_counters.get(_tk, 0) + 1
    if cand.rng_tail_hit:
        _rk = f'{counter}_rng_tail_hit'
        st.cw4_counters[_rk] = st.cw4_counters.get(_rk, 0) + 1
    return [Emitted(CwActionSellDeployedParam(
                        row=drow,
                        slot=dslot,
                        back_slot_count=back_capacity_of(gs)),
                    True, tag)]


# ============================================================ 第 2 步:晶矿


def _step2_ore(session: StrategySession, gs: GameState) -> list[Emitted]:
    """第 3 步晶矿:席位未满 → 点全部晶矿;席位满 → 无试错计数,候选经垫件
    谓词过滤后取价值最小卖 1 个腾位,下轮全扫回来点晶矿(价值函数无垫件
    身份维,禁按全池排序首位判断);无垫件 → 本节点放弃晶矿(确定的高价值持有不换随机产出)。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        shop_session as shop_sess,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )
    st = state_of(session)
    targets = ore_click_targets_of(gs)
    if not targets:
        return []
    if _ore_bench_free(gs) > 0:
        # 点晶矿即触发金账面失效:随机金无法精确记账,失效交下次实读锚定收敛。
        shop_sess.note_ore_click(gs)
        return [Emitted(CwActionCollectOreParam(
            points=select_ore_clicks(targets, ORE_CLICK_BATCH_MAX_K)),
            True, 'prep_spheres')]
    # 席满:从统一让位序列末位取卖件腾位(部署重排后的全局面序列);
    # 无可卖件 → 放弃晶矿:确定的高价值持有不换随机产出。
    _cands, _why = evaluate_sell_candidates(gs, 'ore_make_room')
    if _cands:
        return _emit_sell_candidate(
            session, gs, _cands[0], reason='ore_make_room',
            tag='ore_make_room_sell', counter='ore_pad_sell')
    st.cw4_counters['ore_yield_no_pad'] = \
        st.cw4_counters.get('ore_yield_no_pad', 0) + 1
    return []


# ============================================================ 升级检查(工序第 4 步)


def _levelup_fund_line_ok(gs: GameState, session: StrategySession,
                          gold: int, clicks: int, click_cost: int) -> bool:
    """升级资金线门装配口:花后金 = 现金 − 整批成本,下界 = saturation_line
    (cap_resolved);活期退金不进放行算术(发射分支不消费活期资产)。
    豁免(终局 ALL IN / 买断制 cap=0)由 levelup_fund_gate 体内自判;契约核验失败 = 保守拒。
    """
    from sr_od.application.currency_war.kernel.cw_economy import (
        cap_resolved_of_session,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        contracts,
        levelup,
    )
    if not contracts.ensure_contract(
            ('levelup', 'fund_line_gate'),
            contracts.ContractCtx(), state_of(session).cw4_counters):
        return False
    return levelup.levelup_fund_gate(gs, session, gold, clicks, click_cost,
                                     cap_resolved=cap_resolved_of_session(session))


def _step3_level_up(session: StrategySession, gs: GameState,
                    registry: DecisionV2Registry | None) -> list[Emitted]:
    """升级检查步(工序第 4 步;函数名沿用旧序号):判据每帧重评,资格门全链 =
    criteria.levelup.upgrade_gate_verdict(两屏同参);通过 → 单帧原子整批发射
    + 清 handled 标记(升级后概率档已变);金不足 → 整批推迟等节点收入(不卖牌凑金)。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        levelup,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        shop_session as shop_sess,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )
    st = state_of(session)
    counters = st.cw4_counters

    # 金位读数门:备战域金位唯一供给 = 账面;账面失效帧无法评估资金线 → 开店锚定,标记不动。
    if state_of(gs).gold_ledger is None:
        return _open_shop_for_gold_read(session, gs)

    # ===== 资格门全链判定 =====
    verdict, arm_key, clicks, click_cost = levelup.upgrade_gate_verdict(
        gs, session, registry=registry, counters=counters)

    if verdict == levelup.GATE_EMIT:
        # 发射 = 单帧原子整批(实付上界 = 发射时授权值,授权不跨帧),
        # 并清 handled 标记:升级后概率档已变,本节点找牌与刷新判据需重评。
        counters['levelup_batch_emitted'] = \
            counters.get('levelup_batch_emitted', 0) + 1
        # 升级发出失效/伴生钩子:升 9 级成长基金独立失效;节节高升任意升级 +1 伴生入金。
        shop_sess.note_levelup_emission(gs, level_of(gs) + 1)
        session_scope.clear_shop_handled(gs)
        return [Emitted(CwActionLevelUpParam(
            cost=int(click_cost), clicks=max(1, clicks),
            auth_basis=arm_key), True, f'step3_levelup_batch:{arm_key}')]
    # 未命中/资格门拦 = 零动作;金不足恒 defer,拒因计数已由判定函数写入 levelup_fund_line_defer。
    return []


# ============================================================ 第 5 步:商店会话入口


def _open_shop_for_gold_read(session: StrategySession,
                             gs: GameState) -> list[Emitted]:
    """金位读数开商店(第 4/8 步账面失效帧的金位供给):开店 → 入口观察锚定
    账面 → 会话决策;置意图标记 ``shop_read_intent``(收工位消费),零处理需求时不置已处理标记。"""
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )
    st = state_of(gs)
    st.shop_read_intent = True
    st.cw4_counters['shop_gold_read_open'] = \
        st.cw4_counters.get('shop_gold_read_open', 0) + 1
    return [Emitted(CwActionOpenShopParam(), True, 'shop_gold_read')]


def _step4_shop_unblock_recheck(session: StrategySession,
                                gs: GameState):
    """解拦复核接入位(判定本体 = criteria/shop_session.shop_unblock_recheck,
    备战第 4 步与商店入口两画面共用):unblock = 拦因解除,调用方清已处理标记;
    need_gold_read = 读数形态开店,标记不动。复核唯一触发点 = 本步入口,不在部署/卖出后挂钩。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
        shop_session as shop_sess,
    )
    return shop_sess.shop_unblock_recheck(gs)


def _step4_shop_session_pending(session: StrategySession,
                                gs: GameState) -> bool:
    """商店会话步(工序第 5 步)触发判定:入口序 = 解拦复核(读数分支开店
    不清标记)→ 解拦清标记 → 已处理标记 ≠ 当前节点号;True 时调用方发
    CwActionOpenShopParam。
    """
    outcome = _step4_shop_unblock_recheck(session, gs)
    if outcome.need_gold_read:
        state_of(gs).shop_read_intent = True
        return True
    if outcome.unblock:
        session_scope.clear_shop_handled(gs)
    return not session_scope.shop_handled_for_current_node(gs)


# ============================================================ 第 6 步:部署调整


def _step5_deploy(session: StrategySession, gs: GameState,
                  frame: MandateFrame,
                  levelup_actions: list[Emitted]) -> list[Emitted]:
    """部署调整步(工序第 6 步,与前置步共用同一差分执行器):动作 = 统一拖动/换星直卖序列
    (帧稳定 conditional 续发,同序列 bench 槽位复检);每帧重算幂等,进度由状态容器逻辑态自上报。
    无卡死判定:常规纯移动可逆,收敛由下一入口对账兜底。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        deploy_diff,
    )
    prep = mandate.assemble_prep_context(session, gs, frame)
    # 次名分量收集出参:仅真实出口传入,虚拟调用点不传(分流由调用侧承载)。
    _margin: dict = {}
    target = mandate.select_deployment(frame, prep, margin_out=_margin)
    actions = deploy_diff.deploy_diff_target_actions(session, gs, target)
    # 遥测槽写入:diff 空 → diff_empty 形态,非空 → top-2 键形;_margin 空(搜索无产出)不落值。
    if _margin:
        state_of(session).deploy_margin = (
            {'diff_empty': True} if not actions else _margin)
    if not actions:
        # 定型收敛帧:零动作正常返回(扫描推进)。
        return []
    st = state_of(session)
    st.cw4_counters['deploy_diff_actions'] = \
        st.cw4_counters.get('deploy_diff_actions', 0) + len(actions)
    return [mandate.Emitted(a, True, 'step6_deploy_diff') for a in actions]


# ============================================================ 第 7 步:装备与工具


def _step6_equip_tools(session: StrategySession, gs: GameState,
                       registry: DecisionV2Registry | None) -> list[Emitted]:
    """装备与工具步(工序第 7 步):伴随域置位帧产 Obs(in_place) 后提前 return,
    穿装与工具全跳过;穿戴计划 = cw_equip_wear_plan,工具判据 =
    cw_equip_env.evaluate_tool_actions;穿戴先行、工具随后,原子均系截断点逐帧单件收敛。
    """
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate import (
        Emitted,
    )
    st = state_of(session)
    counters = st.cw4_counters
    out: list[Emitted] = []
    owned = list(gs.equips.value or [])
    if not owned:
        return out
    # 上帧已发穿装/工具原子(两段 aftermath 均重排 owned 装备网格)→ 本帧
    # 清标志、发 Obs(in_place) 环内重观察后提前 return,穿装与工具两段全跳过
    # (本帧即使有可用工具也不产原子,防陈旧伴随域盲拖)。
    if st.cw4_equip_xy_pending:
        st.cw4_equip_xy_pending = False
        out.append(Emitted(CwActionObsParam(scope='in_place'),
                           True, 'm7_equip_reobserve'))
        return out
    # —— 装备穿戴:与 mandate 的穿戴发出面同构编排,两发出点计数语义不得分叉——
    if mandate.m7_wearable_exists(owned):
        from sr_od.application.currency_war.kernel.cw_equip_wear_plan import (
            _build_equip_wear_plan,
            wear_param_steps_of,
        )
        build = _build_equip_wear_plan(session, registry)
        if build.fail_reason:
            # 资源前置缺失(装备观察域未就绪)= 未发出通道,下帧重派。
            counters['equip_plan_resource_missing'] = \
                counters.get('equip_plan_resource_missing', 0) + 1
        else:
            params, xy_pending = wear_param_steps_of(build, gs)
            for p in params:
                out.append(Emitted(p, True, 'm7_equip_transfer'))
            if params:
                st.cw4_equip_xy_pending = True
            if not build.steps:
                counters['equip_plan_empty_noop'] = \
                    counters.get('equip_plan_empty_noop', 0) + 1
            if xy_pending:
                # 计数口径:值 = 本帧被跳过的计划步数,按量累加(与 mandate 同键同义,两发出点不分叉)。
                counters['m7_equip_xy_pending'] = \
                    counters.get('m7_equip_xy_pending', 0) + xy_pending
            if build.steps and not params:
                # 坐标全缺席帧:经帧稳定截断 → Obs outer_loop 重观察后重派(自愈通道)。
                counters['equip_plan_xy_all_pending'] = \
                    counters.get('equip_plan_xy_all_pending', 0) + 1
    from sr_od.application.currency_war.kernel.cw_equip_env import (
        admitted_tool_actions as _admit_tools,
    )
    from sr_od.application.currency_war.kernel.cw_equip_env import (
        evaluate_tool_actions as _eval_tools,
    )
    from sr_od.application.currency_war.kernel.cw_equip_env import (
        tool_use_params_of as _tool_params,
    )
    counters['m7_5_evaluated'] = counters.get('m7_5_evaluated', 0) + 1
    _tool_actions = _eval_tools(
        owned, session_scope.direction_comp_of(session))
    _tool_admitted = _admit_tools(_tool_actions)
    if not any(a.usable for a in _tool_admitted):
        if any(a.usable for a in _tool_actions):
            # 判据放行但准入拒(执行通道未就绪形态)——禁混入判据拒桶
            counters['m7_5_reject_g1_not_admitted'] = \
                counters.get('m7_5_reject_g1_not_admitted', 0) + 1
        else:
            _m75_rejs = sorted({a.action for a in _tool_actions
                                if not a.usable})
            for _r in _m75_rejs:
                counters[f'm7_5_reject_{_r}'] = \
                    counters.get(f'm7_5_reject_{_r}', 0) + 1
            if not _m75_rejs:
                counters['m7_5_reject_none'] = \
                    counters.get('m7_5_reject_none', 0) + 1
    for _ta in _tool_admitted:
        log.info('[cw!][tools] tool=%s action=%s usable=%s reason=%s',
                 _ta.tool, _ta.action, _ta.usable, _ta.reason or '-')
    if any(a.usable for a in _tool_admitted):
        # 目标选择逻辑留在本模块(判据属决策侧,helper 只管坐标):
        # 原子按 (tool, action, target) 三元组收集,词表外动作计 unmapped。
        from sr_od.application.currency_war.data.cw_synthesis import (
            recycle_qualified as _rq,
        )
        from sr_od.application.currency_war.kernel.cw_equip_env import (
            _privilege_base_name as _pbn,
        )
        _keys = list(getattr(session_scope.direction_comp_of(session),
                             'key_equips', None) or [])
        _rq_set = _rq(_keys)
        _priv_targets = {_pbn(k) for k in _keys if _pbn(k) is not None}
        _triples: list[tuple[str, str, str]] = []
        for _ta in _tool_admitted:
            if not _ta.usable:
                continue
            if _ta.action not in ('furnace_single', 'privilege_upgrade'):
                counters['m7_5_atomic_unmapped'] = \
                    counters.get('m7_5_atomic_unmapped', 0) + 1
                continue
            _tgt = ''
            if _ta.action == 'furnace_single':
                _tgt = next((n for n in owned
                             if n != _ta.tool and n in _rq_set), '')
            else:
                _tgt = next((n for n in owned if n in _priv_targets), '')
            if not _tgt:
                continue
            _triples.append((_ta.tool, _ta.action, _tgt))
        # 双坐标齐备才产原子;缺席原子计数 + 置位重派(工具 aftermath 亦重排装备网格,与穿装段同形)。
        _tool_params_list, _tool_xy_pending = _tool_params(gs, _triples)
        for _p in _tool_params_list:
            out.append(Emitted(_p, True, 'm7_5_tool_consume'))
        if _tool_xy_pending:
            # 计数口径:值 = 本帧被跳过的工具原子数,按量累加。
            counters['m7_5_tool_xy_pending'] = \
                counters.get('m7_5_tool_xy_pending', 0) + _tool_xy_pending
        if _triples and not _tool_params_list:
            # 坐标全缺席帧:经帧稳定截断 → Obs outer_loop 重观察后重派(自愈通道)。
            counters['m7_5_tool_xy_all_pending'] = \
                counters.get('m7_5_tool_xy_all_pending', 0) + 1
        if _tool_params_list:
            st.cw4_equip_xy_pending = True
    return out


# ============================================================ 第 8 步:节末凑息


def _step7_node_end_interest(session: StrategySession,
                             gs: GameState,
                             ) -> list[Emitted]:
    """节末凑息步(工序第 8 步):触发 = 存在「单件退金 ≥ 到下一利息档缺口」的候选
    (缺口 = kernel ``next_interest_line``;跨不了档的卖出零利息收益,一件不卖);
    凑息豁免 = 线内未达标成员绝对不可卖,评估器池过滤,池空 → 零动作。
    """
    if state_of(gs).gold_ledger is None:
        return _open_shop_for_gold_read(session, gs)
    _gold = gold_of(gs)
    _line = next_interest_line(_gold, cap_resolved_of_session(session))
    if _line is None:
        return []
    # 统一让位序列消费:仅「单件退金 ≥ 缺口」者入序列,按实际星级退金判,
    # 取让位序首位;无可行件 → 零动作。凑息豁免:线内未达标成员绝对不可卖
    # (评估器池过滤),剔光帧由评估器落键 sell_candidates.INTEREST_EXEMPT_DEPLETED_KEY。
    _cands, _why = evaluate_sell_candidates(
        gs, 'node_end_interest',
        counters=state_of(gs).cw4_counters)
    if not _cands:
        return []
    return _emit_sell_candidate(
        session, gs, _cands[0], reason='interest_prep',
        tag='interest_prep', counter='node_end_interest_sell')



