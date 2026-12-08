"""部署计划策略层(mandate_v1):谁上场、去哪一排、落哪个槽全部由本模块决定,框架(执行链/写侧)在落位上零决定。
选人 = 统一部署搜索 deploy_search.search_deploy_target(target_board = 角色名 → (排, 选定星));
排路由 = deploy_row_pref(三级),槽位选择 = deploy_slot_plans(后排上限 = back_layout 现值);
出战链计划 = battle_chain_deploy_params(恢复局同步步/达标分支共用);
发射准入部署在途谓词 = launch_deploy_pending 族(diff 非空语义),单件预检 = can_deploy_single_unified。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_comps import parse_char_position
from sr_od.application.currency_war.kernel.cw_exec_state import (
    DEPLOYED_FRONT_CAPACITY,
    bench_slot_unit,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        GameState,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )

_CW = CurrencyWarService()


def _slot_cid(b) -> str:
    """占席条目 → 身份名(单位 = 内嵌 Unit.char_id;占位件/None = '')。"""
    u = bench_slot_unit(b)
    return (getattr(u, 'char_id', '') or '') if u is not None else ''


def deploy_row_pref(char_id: str, comp: object | None) -> str:
    """落位排路由三级:① Comp.char_positions 阵容站位覆盖(角色→front/back,覆盖注册表 position_pref 默认)
    > ② 注册表 get_char(char_id).position_pref > ③ back 兜底(未识别名)。
    返回 'front' | 'back'。
    """
    cp = getattr(comp, 'char_positions', None) or {}
    hit = cp.get(char_id)
    if hit is not None:
        # 槽位级值('front@0' 类)经 parse 取排——排路由只消费排维
        row, _slot = parse_char_position(hit)
        return row
    ch = _CW.get_char(char_id) if char_id else None
    if ch is not None:
        return ch.position_pref()
    return 'back'


def deploy_slot_plans(bench: list[BenchSlot], up_idx: list[int],
                      comp: object | None, state: GameState,
                      ) -> list[tuple[int, str, int]]:
    """落位计划:排 = deploy_row_pref 三级路由;前排保证 = pref=back ∧ 前排全空(出战硬要求前排有角色)时,
    队列后方真 front 候选提到当前位,无 front 候选才强转当前件;槽位 = 首选排取最低空槽,首选排满 fallback 另一排,
    两排全满截断(后排上限 = back_layout 现值,值域 6-9,扩展局才指到扩展槽)。返回 [(bench 下标, row, 排内 1 基槽号)],发出序 = 执行序。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        back_capacity_of,
    )
    _view = state.deployed.value
    front_occ = {i + 1 for i, u in enumerate(
        getattr(_view, 'front_slots', None) or []) if u is not None}
    back_occ = {i + 1 for i, u in enumerate(
        getattr(_view, 'back_slots', None) or []) if u is not None}
    back_total = back_capacity_of(state)
    fe = [s for s in range(1, DEPLOYED_FRONT_CAPACITY + 1)
          if s not in front_occ]
    be = [s for s in range(1, back_total + 1) if s not in back_occ]
    pending = list(up_idx)
    out: list[tuple[int, str, int]] = []
    oi = 0
    while oi < len(pending):
        bi = pending[oi]
        pref = deploy_row_pref(_slot_cid(bench[bi]), comp)
        if pref == 'back' and len(fe) == DEPLOYED_FRONT_CAPACITY and fe:
            # 前排保证(重排):队列后方有真 front 候选提到当前位
            _later = next(
                (j for j in pending[oi + 1:]
                 if deploy_row_pref(
                     _slot_cid(bench[j]),
                     comp) == 'front'), None)
            if _later is not None:
                pending.remove(_later)
                pending.insert(oi, _later)
                continue   # 原地重处理当前位(现为真 front)
            pref = 'front'   # 无 front 候选 → 强转前排
        if pref == 'front':
            row, chosen, fallback = 'front', fe, be
        else:
            row, chosen, fallback = 'back', be, fe
        if chosen:
            # 槽位级登记优先:该件在 char_positions 带槽位值且指定槽
            # 在本排空槽集内 → 优先占(软约束:被占/超容回退最低空槽)
            slot = None
            _cp = getattr(comp, 'char_positions', None) or {}
            _hit = _cp.get(_slot_cid(bench[bi]))
            if _hit is not None:
                _row_p, _slot_p = parse_char_position(_hit)
                if _slot_p is not None and _row_p == row and _slot_p in chosen:
                    chosen.remove(_slot_p)
                    slot = _slot_p
            if slot is None:
                slot = chosen.pop(0)
        elif fallback:
            row = 'front' if row == 'back' else 'back'
            slot = fallback.pop(0)
        else:
            break   # 两排全满(防御停;cap 门先行时不可达)
        out.append((bi, row, slot))
        oi += 1
    return out


def battle_chain_deploy_params(session: StrategySession) -> list:
    """出战链部署计划(统一拖动/换星直卖序;恢复局同步步/达标分支共用):要不要换/换谁下 = 统一部署搜索定型(target_board),
    板满帧经交换交互上场(被换下者回 bench 源槽,由卖出场景按统一让位序处置);空板面/定型收敛 = 空 move 序
    (CwActionStartBattleParam 照发);计划执行完前排仍全空 → 追加一步前排补位(deploy_front_filler)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        deploy_diff,
        deploy_search,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_front_filler import (
        front_filler_moves,
    )
    gs = game_state_of(session)
    panel = deploy_search.build_deploy_panel(session, gs)
    target = deploy_search.search_deploy_target(panel)
    if not target:
        return front_filler_moves(gs, [])   # 候选全不可排 fail-closed(容量矛盾,结构不可达防御)
    moves = deploy_diff.deploy_diff_target_actions(session, gs, target)
    return moves + front_filler_moves(gs, moves)


# ============================================================ 发射准入/预检新面


def _diff_pending_of_panel(session: StrategySession, gs: GameState,
                           panel, diff_gs: GameState) -> bool:
    """面板 → 定型 → diff 非空判定(发射准入部署在途谓词核;搜索与差分
    两段共享,生产/虚拟两路径仅面板与 diff 状态容器来源不同)。"""
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        deploy_diff,
        deploy_search,
    )
    target = deploy_search.search_deploy_target(panel)
    if not target:
        return False   # 候选全不可排 fail-closed = 不在途(无动作可发)
    return not deploy_diff.diff_settled(diff_gs, target)


def launch_deploy_pending(session: StrategySession, gs: GameState) -> bool:
    """发射准入的部署在途谓词(diff 非空;生产路径),由 bridge 注入 kernel readiness_launch_decision/
    launch_board_quality_report 的 deploy_pending_fn——语义 = 统一部署搜索定型后差分执行器仍有动作在途,
    「还有部署可做」→ 质量推迟帧让部署先收敛。"""
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        deploy_search,
    )
    panel = deploy_search.build_deploy_panel(session, gs)
    return _diff_pending_of_panel(session, gs, panel, gs)


def launch_deploy_pending_virtual(session: StrategySession, gs: GameState,
                                  bench_slots: list, field_units: list,
                                  ) -> bool:
    """发射在途谓词·虚拟面板路径(商店受限态推判重放的注入形态;与生产路径同一谓词族,仅替换虚拟 bench/场上单位)。
    bench_slots/field_units 语义与 mandate.select_deployment 的 virtual_bench/virtual_field 同
    (升星连锁模拟产物 SimAcquisition 两半);diff 判定载体 = 虚拟 deployed/bench 视图 duck 面板。"""
    from types import SimpleNamespace

    from sr_od.application.currency_war.kernel.cw_exec_state import (
        DEPLOYED_FRONT_CAPACITY,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BENCH_CAPACITY_DEFAULT,
        BenchView,
        DeployedView,
        Field,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
        deploy_search,
    )
    panel = deploy_search.panel_from_virtual(
        session, gs, bench_slots, field_units)
    _diff_gs = SimpleNamespace(
        deployed=Field(value=DeployedView(
            front_slots=list(field_units)[:DEPLOYED_FRONT_CAPACITY],
            back_slots=list(field_units)[DEPLOYED_FRONT_CAPACITY:])),
        bench=Field(value=BenchView(slots=list(bench_slots),
                                    capacity=BENCH_CAPACITY_DEFAULT)))
    return _diff_pending_of_panel(session, gs, panel, _diff_gs)


def can_deploy_single_unified(session: StrategySession, gs: GameState,
                              name: str, star: int) -> tuple[bool, str]:
    """单件可上场预检:候选 bench 追加(快照+X)跑统一搜索,判 X ∈ target(序有关——组合效应使可买性依赖其余手牌;
    每张店内牌一次全搜索,≈ 0.1s 级/次)。拒因 = '' 可入 / 'not_in_target' 搜索定型未含 X /
    'dead_stock_pair' 同名 1★ 第二张死库存对;查询不可得(装配异常)→ 'precheck_unavailable',由调用方分键处理。"""
    try:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            BenchSlot,
            Unit,
            bench_entries_of,
            deployed_rows_of,
        )
        from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
            deploy_search,
            mandate,
        )
        from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria.sell_candidates import (
            sell_line_membership,
        )
        bench = bench_entries_of(gs)
        _front, _back = deployed_rows_of(gs)
        deployed = [u for u in (*_front, *_back) if u is not None]
        if mandate.dead_stock_pair_buy_reject_reason(
                name, star, bench, deployed,
                k_members=tuple(sorted(sell_line_membership(gs)))):
            return False, 'dead_stock_pair'
        bench2 = [*bench,
                  BenchSlot(kind='unit', unit=Unit(char_id=name, star=star))]
        panel = deploy_search.panel_from_virtual(session, gs, bench2, deployed)
        target = deploy_search.search_deploy_target(panel)
    except Exception:   # noqa: BLE001  查询不可得 fail 向(调用方分键)
        return False, 'precheck_unavailable'
    return (True, '') if name in target else (False, 'not_in_target')
