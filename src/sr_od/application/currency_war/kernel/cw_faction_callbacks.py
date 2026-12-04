"""货币战争 值域回调级联:回调挂 deployed 值变更(凡改场上名单或装备的写都触发;观察写零回调),
插入位置 = GameState._write_logic_frame 的 deployed 分支尾。
回调族:on_units_changed(成员增/减)/on_equips_changed(equips 有差的存活对)/
on_qualification_changed(资格集旧/新 → S1a 跨档)/on_star_changed(银狼星级 → S3)/
check_env_bond_tier_grants(羁绊档位条件发放,挂写尾门外必查)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        Unit,
    )

# : 盯的羁绊 → 跨档弹窗 kind(羁绊与弹窗 kind 映射,档线读羁绊注册表,不硬编码)。
# : 当前版本没有按羁绊档位弹的画面,表为空;新画面出现时在此登记,S1a 循环即生效。
_FACTION_POPUP_KINDS: dict[str, str] = {}

# : S3 planner 的星级跟踪角色,必须与 deploy_move 升费分支 / lv999_cost_tier 保持同名同源。
_PLANNER_CHAR: str = '银狼LV.999'


def _iter_field_units(view) -> list[Unit]:
    """视图 → 上场单位清单(空槽跳过)。"""
    if view is None:
        return []
    out: list[Unit] = []
    for sub in (view.front_slots or [], view.back_slots or []):
        for u in sub:
            if u is not None:
                out.append(u)
    return out


def _qualification_sets(view) -> dict[str, set[str]]:
    """视图 → 盯的资格名集(派生存值;watched = 弹窗羁绊表 + ENV_BOND_TIER_GRANTS 羁绊)。
    资格 = 出身 ∨ 持该羁绊星徽(贡献读 cw_bond_equips.unit_bond_tags 出身/卡带/星徽全量口径);
    名不在注册表/未知 → 零标签,该名对所有羁绊无资格。
    """
    from sr_od.application.currency_war.kernel.cw_bond_equips import (
        unit_bond_tags,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_BOND_TIER_GRANTS,
    )
    watched = [*_FACTION_POPUP_KINDS]
    for _bond, _equip in ENV_BOND_TIER_GRANTS.values():
        if _bond not in watched:
            watched.append(_bond)
    sets: dict[str, set[str]] = {f: set() for f in watched}
    for u in _iter_field_units(view):
        tags = unit_bond_tags(u)
        for f in watched:
            if f in tags:
                sets[f].add(str(u.char_id))
    return sets


def _planner_star(view) -> int | None:
    """场上银狼 LV.999 星级(派生存值;不在场 = None)。场上同名唯一 ⇒ 至多一值,防御性取首见。"""
    for u in _iter_field_units(view):
        if str(u.char_id) == _PLANNER_CHAR:
            return int(u.star)
    return None


def _diff_by_name(old_view, new_view
                  ) -> tuple[list, list, list]:
    """一次 deployed 写按名分解三类事件:成员增(名新现)/ 成员减(名消失)/ 存活对(同名且 (星, equips) 有差的 (旧,新) 对)。"""
    old_by_name: dict[str, Unit] = {
        str(u.char_id): u for u in _iter_field_units(old_view)}
    new_by_name: dict[str, Unit] = {
        str(u.char_id): u for u in _iter_field_units(new_view)}
    added = [u for n, u in new_by_name.items() if n not in old_by_name]
    removed = [u for n, u in old_by_name.items() if n not in new_by_name]
    changed: list[tuple[Unit, Unit]] = [
        (old_by_name[n], u) for n, u in new_by_name.items()
        if n in old_by_name and old_by_name[n] != u]
    return added, removed, changed


def on_units_changed(gs, added_units, removed_units, source: str) -> None:
    """角色变动回调(事件通知层,判据不住此层):资格集在派生维护入口按视图总量对算;本层留作未来成员类消费面的插入位置。"""
    # 通知层无独立判据(回调表口径:overlay 判据不住此)。
    return


def on_equips_changed(gs, changed_pairs, source: str) -> None:
    """装备变更回调(事件通知层:喂资格集;其他装备消费面留位)。"""
    return


def on_qualification_changed(gs, old_sets, new_sets, source: str) -> None:
    """资格集变更回调 → S1a 跨档判据。"""
    # 档位跨越:有弹窗的羁绊资格集大小上穿任一档线,单写至多一次。
    # 无来源排除:合成继承星徽导致的跨档同弹也发(经典合成名单集合不变,天然不进本回调)。
    from sr_od.application.currency_war.data.cw_traits_data import (
        trait_by_name,
    )
    from sr_od.application.currency_war.kernel.cw_overlay_register import (
        KIND_SCREEN_NAMES,
        register_screen_change,
    )
    for faction, kind in _FACTION_POPUP_KINDS.items():
        old_n = len(old_sets.get(faction, ()))
        new_n = len(new_sets.get(faction, ()))
        crossed = [t for t in trait_by_name[faction].tiers
                   if old_n < t <= new_n]
        if not crossed:
            continue
        register_screen_change(
            gs, kind, KIND_SCREEN_NAMES[kind],
            source=f's1a_upcross:{faction}@{source}')


def on_star_changed(gs, old_star, new_star, source: str) -> None:
    """星级回调 → S3 planner 判据:新值 ≥ 2 ∧ 该费用档未弹过(旧值无关;2→3 不弹——档已弹)。
    费用档读 gs.lv999_cost_tier,未观察 None = 语义起始档 3(与 cw_economy.effective_cost 同缺省口径)。"""
    if new_star is None or new_star < 2:
        return
    tier = int(gs.lv999_cost_tier.value or 3)
    if tier in gs.screen_changes.planner_tiers_fired:
        return  # 每费用档首 2★ 一次,错过不补
    gs.screen_changes.planner_tiers_fired.add(tier)
    from sr_od.application.currency_war.kernel.cw_overlay_register import (
        KIND_SCREEN_NAMES,
        register_screen_change,
    )
    register_screen_change(
        gs, 'planner', KIND_SCREEN_NAMES['planner'],
        source=f's3_star{new_star}@tier{tier}@{source}')


def check_env_bond_tier_grants(gs, new_sets, source: str) -> None:
    """羁绊档位条件发放判据(调用点 = on_deployed_logic_write 尾部门外——sets-changed 门辖不到的板面写也要必查;done 封账保幂等)。
    判定 = 电平 + 每档一次性:资格计数 ≥ 档位 ∧ (env, bond_tier_{档位}) 未封账 → 发 1 件,降档再回不重发;
    equips 未观察跳过不标 done,下一次任意板面写自动重试。资格集 = 按名去重(出身 ∨ 持星徽)。
    """
    env = gs.active_env.value
    if not env:
        return
    from sr_od.application.currency_war.data.cw_traits_data import (
        trait_by_name,
    )
    from sr_od.application.currency_war.kernel.cw_env_grants import (
        BOND_TIER_KEY_PREFIX,
        grant_env_bond_tier,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_BOND_TIER_GRANTS,
    )
    grant = ENV_BOND_TIER_GRANTS.get(env)
    if grant is None:
        return
    bond, equip_name = grant
    count = len(new_sets.get(bond, ()))
    done = tuple(gs.env_grants_done.value or ())
    for tier in trait_by_name[bond].tiers:
        if count < tier:
            continue
        if (env, f'{BOND_TIER_KEY_PREFIX}{tier}') in done:
            continue   # 每档一次性:档已发放封账(降档再回不重发)
        grant_env_bond_tier(gs, env, bond, tier, equip_name)


def on_deployed_logic_write(gs, old_view, new_view, source: str) -> None:
    """deployed 逻辑写尾的派生维护单一入口(插入位置 = cw_game_state._write_logic_frame 的 deployed 分支;观察写不经此)。
    数据流:按名分解 diff → 事件回调 → 资格集提交回调;银狼星级回调;值等(两视图占用全等)零回调;羁绊档位发放判据挂尾部门外必查。
    on_equips_changed 只收 equips 有差的存活对:纯星变/形态变对不进该口(星级归 on_star_changed,资格集按视图总量对算,不受此过滤影响)。
    """
    added, removed, changed = _diff_by_name(old_view, new_view)
    if added or removed:
        on_units_changed(gs, added, removed, source)
    equip_pairs = [(old_u, new_u) for old_u, new_u in changed
                   if list(old_u.equips or []) != list(new_u.equips or [])]
    if equip_pairs:
        on_equips_changed(gs, equip_pairs, source)
    old_sets = _qualification_sets(old_view)
    new_sets = _qualification_sets(new_view)
    if old_sets != new_sets:
        on_qualification_changed(gs, old_sets, new_sets, source)
    old_star = _planner_star(old_view)
    new_star = _planner_star(new_view)
    if old_star != new_star:
        on_star_changed(gs, old_star, new_star, source)
    # 羁绊档位条件发放:挂在 sets-changed 门外的必查分支——不改 watched 资格集的板面写
    # (卖非登记阵营场上件/穿非羁绊装备等)也要重查悬置补发;done 封账保幂等。
    check_env_bond_tier_grants(gs, new_sets, source)
