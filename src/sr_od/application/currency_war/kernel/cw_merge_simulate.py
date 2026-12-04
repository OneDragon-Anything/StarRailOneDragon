"""货币战争 合成引擎 merge_simulate(纯函数离线可测)。
1. 同名同星计数 = bench+deployed 全场合计;满 3 → 升星,连锁可多级(2★ 产物再与 2★ 凑 3 → 3★);
2. 落点:三张全在备战栏 → 取最左;含场上 → 落场上那个同星的位置;
3. 满栏例外:能触发合成的牌满栏也买得进;自动多买一次买满缺数 min(店内张数, 3 − 已有 mod 3),金账全款(无折扣);
4. 装备继承:三只身上的装备全部继承到升星产物;星徽(阵营装备)不参与星数合成,装备名单随 Unit.equips 原样继承。
恒成立不变量:合成后「场上同名同星 ≤1」——出参断言,违例即抛。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_exec_state import (
    BENCH_CAPACITY,
    bench_place,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchSlot,
    Unit,
    shop_cards_to_legacy,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ShopCard as _ContainerShopCard,
)

if TYPE_CHECKING:
    # 仅类型注解引用(旧 ShopCard = cw_state 动作域词汇,运行时鸭子类型读取
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )

    # name/star,零运行时依赖)。
    from sr_od.application.currency_war.kernel.cw_vocab import ShopCard


@dataclass
class MergeStep:
    """一级合成的链记录(对账逐级核对的最小单元)。
    landing_kind/landing_slot = 升星产物的落点坐标系:
    'bench' 时 landing_slot = 物理槽位 1-9(最左合成);'deployed' 时 = deployed 槽位表下标 0-9(场上吸收)。
    inherited_equips = 被消耗两只的装备全量。
    """
    name: str
    from_star: int
    to_star: int
    landing_kind: str            # 'bench' | 'deployed'
    landing_slot: int
    inherited_equips: list[str] = field(default_factory=list)


@dataclass
class MergeSimResult:
    """merge_simulate 出参:终态 + 合成链 + 实际购入张数。"""
    bench_after: list[BenchSlot | None]
    deployed_after: list[Unit | None]
    chain: list[MergeStep]
    buy_k: int               # 实际购入张数(含满栏自动多买;0 = 满栏且不可触发 → 拒买)
    multi_buy: bool = False  # 满栏自动多买是否发生(buy_k > 请求张数)
    # : 满栏多买 + 合成腾槽后仍无处安放的散牌(已知建模缺口);对账只评 1-9 槽,本列表供证据落证,不抛。
    overflow: list[BenchSlot] = field(default_factory=list)


def _identity_of(x: Unit) -> tuple[str, int]:
    """条目身份(状态容器 ``Unit``;分组键只读 char_id/star 两语义位)。"""
    return ((str(getattr(x, 'char_id', '') or '')),
            int(getattr(x, 'star', 1) or 1))


def _entry_identity(x: object) -> tuple[str, int] | None:
    """计数族条目身份读协议:bench 侧 BenchSlot(kind='unit' → 内嵌 Unit 身份;占位/empty → None),deployed 侧 Unit 直读。
    非状态容器形状返回 None,调用方按跳过处理,禁猜身份。"""
    if x is None:
        return None
    if isinstance(x, BenchSlot):
        # BenchSlot:unit kind 才有身份(占位件五分类非角色)
        if x.kind == 'unit' and x.unit is not None:
            return _identity_of(x.unit)
        return None
    if isinstance(x, Unit):
        return _identity_of(x)
    return None


def _slots_iter(bench, deployed):
    """全场域占用条目迭代(bench∪deployed;分组键扫描单一遍历)。"""
    for x in (bench or []):
        if x is None:
            continue
        yield x, _entry_identity(x)
    for x in (deployed or []):
        if x is None:
            continue
        yield x, _entry_identity(x)


def _entry_equips(x) -> list[str]:
    """delete"""
    u = x.unit if isinstance(x, BenchSlot) else x
    return list(getattr(u, 'equips', None) or [])


def _dep_sig(deployed) -> list:
    """deployed 下标表值签名(变更检测用;条目 = (char_id, star, equips),None 洞原样)。"""
    return [None if d is None else
            (d.char_id, d.star, tuple(d.equips or ()))
            for d in (deployed or [])]


def _bench_sig(slots) -> list:
    """bench 槽表值签名(变更检测用);占位件 kind 细分参与签名——kind 翻转即需落行。"""
    out = []
    for s in (slots or []):
        if s is None:
            out.append(None)
            continue
        u = s.unit if s.kind == 'unit' else None
        out.append((s.kind, None if u is None else
                    (u.char_id, u.star, tuple(u.equips or ()))))
    return out


def merge_simulate(bench: list[BenchSlot | None],
                   deployed: list[Unit | None] | None,
                   name: str, star: int, k: int = 1,
                   in_shop_count: int | None = None,
                   gs: GameState | None = None) -> MergeSimResult:
    """买牌 (name, star, 请求张数 k) 的合成终态推演(纯函数,不改入参;不动点合并,合成链逐级记录)。
    满栏:仅当本次购买能触发合成(merge_buy_completes)才放行,自动多买 k = min(店内张数, 3 − 已有 mod 3);in_shop_count 缺省按 3-mod 保守取,调用方有店内真值时显式传。
    名称/星级未知(name 空)→ 原样返回零推进;gs 传入时同链端锁域豁免(承继值命中未解锁上场锁 → 弃承继置 None),缺省 None = 零豁免。
    """
    bench_t: list[BenchSlot | None] = list(bench or [])
    while len(bench_t) < BENCH_CAPACITY:
        bench_t.append(None)
    dep_t: list[Unit | None] = list(deployed or [])
    chain: list[MergeStep] = []
    overflow: list[BenchSlot] = []
    if not name:
        return MergeSimResult(bench_after=bench_t, deployed_after=dep_t,
                              chain=chain, buy_k=0)
    star_n = star or 1
    eff_k = 0
    multi_buy = False
    if k > 0:
        # 满栏例外:自动多买张数取 min(店内张数, 3−已有 mod 3),复用 merge_buy_k/merge_buy_completes(禁手搓同式)。
        # 假牌构造 = 状态容器类型 + 映射函数边界转换(双 ShopCard 归一,转换只许在映射函数发生;helper 只消费 name/star,转换体 x 置 0 不消费)。
        eff_k = k
        if sum(1 for b in bench_t if _entry_identity(b) is not None) \
                >= BENCH_CAPACITY:
            shop_cap = in_shop_count if in_shop_count is not None else 3
            _shop = shop_cards_to_legacy(
                [_ContainerShopCard(name=name, star=star_n)
                 for _ in range(max(0, min(shop_cap, 3)))])
            eff_k = merge_buy_k(name, star_n, bench_t, dep_t, shop=_shop)
            if not merge_buy_completes(name, star_n, bench_t, dep_t,
                                       shop=_shop) or eff_k <= 0:
                return MergeSimResult(bench_after=bench_t,
                                      deployed_after=dep_t,
                                      chain=[], buy_k=0)
            multi_buy = eff_k > k
        for _ in range(eff_k):
            slot = BenchSlot(kind='unit', unit=Unit(char_id=name,
                                                    star=star_n))
            if bench_place(bench_t, slot) is None:
                overflow.append(slot)   # 满栏暂溢出(合成腾槽后再归位)
    # 不动点合并(逐级记录链);分组键 = 同名同星,全域 bench∪deployed∪溢出——满栏多买的第 3 张在溢出表里,必须进合成池,否则合成永不触发。
    # frozen 载体(BenchSlot/Unit)以定位符 (域,下标) 推进:素材摘除 = 置 None/删溢出项,载体升星 = replace 新构造写回原定位。
    while True:
        merged = False
        scan: list[tuple[str, int, object, tuple[str, int] | None]] = (
            [('bench', i, b, _entry_identity(b))
             for i, b in enumerate(bench_t) if b is not None]
            + [('dep', i, d, _entry_identity(d))
               for i, d in enumerate(dep_t) if d is not None]
            + [('ovf', j, s, _entry_identity(s))
               for j, s in enumerate(overflow)])
        for _dom, _idx, _item, ident in scan:
            if ident is None or not ident[0]:
                continue
            cid, cstar = ident
            group = [e for e in scan if e[3] == (cid, cstar)]
            if len(group) < 3:
                continue
            take = group[:3]
            # 载体:含场上 → 场上那个同星位置;全备战 → take[0](扫描序 = bench 槽位升序,即最左);
            # 含溢出件时溢出件记入溢出表,落点语义以 bench 槽位归位后为准。
            dep_take = next((e for e in take if e[0] == 'dep'), None)
            carrier_entry = dep_take if dep_take is not None else take[0]
            landing_kind = ('deployed' if dep_take is not None else 'bench')
            if dep_take is not None:
                landing_slot = dep_take[1]
            elif carrier_entry[0] == 'ovf':
                landing_kind, landing_slot = 'bench', 0  # 溢出件归位后的落位:备战 0 号槽
            else:
                landing_slot = carrier_entry[1] + 1   # 物理槽位 1-9
            inherited: list[str] = []
            ovf_remove: list[int] = []
            for e in take:
                if e is carrier_entry:
                    continue
                inherited += _entry_equips(e[2])
                if e[0] == 'ovf':
                    ovf_remove.append(e[1])
                elif e[0] == 'bench':
                    bench_t[e[1]] = None
                else:
                    dep_t[e[1]] = None
            for j in sorted(ovf_remove, reverse=True):
                overflow.pop(j)   # 降序摘除:低索引摘除不位移未摘高索引项
            carrier = carrier_entry[2]
            new_star = ident[1] + 1
            new_equips = _entry_equips(carrier) + inherited
            chain.append(MergeStep(name=cid, from_star=cstar,
                                   to_star=new_star,
                                   landing_kind=landing_kind,
                                   landing_slot=landing_slot,
                                   inherited_equips=inherited))
            new_carrier = _bump_carrier(carrier, new_star, new_equips,
                                        merge_uid=_merge_inherit_uid(
                                            [e[2] for e in take], gs=gs))
            if carrier_entry[0] == 'dep':
                dep_t[carrier_entry[1]] = new_carrier
            elif carrier_entry[0] == 'bench':
                bench_t[carrier_entry[1]] = new_carrier
            else:
                # 溢出表索引可能已被本级摘除位移,按对象身份重定位
                j = next(k for k, s in enumerate(overflow)
                         if s is carrier)
                overflow[j] = new_carrier
            merged = True
            break   # 重扫(结构已变)
        if not merged:
            break
    # 溢出归位:合成腾出的空槽优先(满栏购买先腾后落)
    still_overflow: list[BenchSlot] = []
    for slot in overflow:
        if bench_place(bench_t, slot) is None:
            still_overflow.append(slot)
    # 恒成立不变量:场上同名同星 ≤1
    dep_keys = [ident for _dom, _i, _d, ident in
                [('dep', i, d, _entry_identity(d))
                 for i, d in enumerate(dep_t) if d is not None]
                if ident is not None and ident[0]]
    if len(dep_keys) != len(set(dep_keys)):
        raise AssertionError(
            f'merge_simulate 不变量违例:场上同名同星 >1({dep_keys})')
    return MergeSimResult(bench_after=bench_t, deployed_after=dep_t,
                          chain=chain, buy_k=eff_k, multi_buy=multi_buy,
                          overflow=still_overflow)


def _merge_inherit_uid(entries: list, gs=None) -> int | None:
    """合成承继实例号(推演端实现):产物 uid = 素材中已发号 uid 最小值(最老个体承继);素材全未发号 → None。
    与 cw_gain_chain._merge_inherit_uid 为零 import 独立副本,一致性靠交叉核对测试锁定,禁只改单端。
    gs 传入时同链端锁域豁免(承继值命中未解锁上场锁 → 弃承继置 None)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        effective_node_pos,
    )
    units = []
    for x in entries:
        u = x.unit if isinstance(x, BenchSlot) else x if isinstance(x, Unit) \
            else None
        if u is not None and getattr(u, 'uid', None) is not None:
            units.append(int(u.uid))
    if not units:
        return None
    inherit = min(units)
    if gs is not None:
        eff = effective_node_pos(gs)
        if eff is not None:
            for _char, uid, unlock in tuple(
                    gs.env_grant_deploy_locks.value or ()):
                if uid == inherit and eff < unlock:
                    return None
    return inherit


def _bump_carrier(carrier: object, new_star: int,
                  new_equips: list[str],
                  merge_uid: int | None = None) -> object:
    """合成载体升星 + 装备继承的 frozen 新构造(bench 侧 BenchSlot 包 Unit / 场上裸 Unit 双载体)。
    merge_uid 缺省 None = 新实体,须显式置 None——漏置则环境上场锁的被锁 uid 随 replace 带进产物;非 None = 素材承继实例号。"""
    from dataclasses import replace
    if isinstance(carrier, BenchSlot):
        u = carrier.unit
        if u is None:
            raise TypeError('merge 载体 BenchSlot 无 Unit(占位件不可合成)')
        return replace(carrier, unit=replace(u, star=new_star,
                                             equips=list(new_equips),
                                             uid=merge_uid))
    if isinstance(carrier, Unit):
        return replace(carrier, star=new_star, equips=list(new_equips),
                       uid=merge_uid)
    raise TypeError(
        f'merge 载体形状不支持: {type(carrier).__name__}(状态容器原生 '
        f'BenchSlot/Unit 之外形状,禁复活非状态容器推演)')


# ===== 合成域词汇 =====



def _merge_bench(bench: list[BenchSlot | None],
                 deployed: list[Unit | None] | None = None,
                 on_step: Callable[[], None] | None = None, *,
                 on_merge: Callable[[str, int], None] | None = None,
                 gs=None) -> None:
    """3 合 1 升星:同名同星 ≥3(合并域 = 全场 bench+deployed)→ 合并为 1 个 star+1;场上同名卡升星优先,无场上卡则 bench 首张升星。deployed=None = 只看 bench。
    on_step(可选):每完成一级合并后调用一次(升星/置 None/装备继承全部落定后),回调内看到的列表 = 该级合并完成后的状态;一级合并可同时变更 bench 与行域,调用侧按受影响域各落一行。
    on_merge(可选):每完成一级合并、该级升星落定后调 on_merge(角色名, 新星级),先于 on_step;各回调 None = 缺省不启用。
    素材摘除 = 置 None 腾槽(保洞),合成载体留在原槽位。
    """
    # 不动点循环:两轮上限在级联合并(3×1★→2★→…)不够;while 直到
    # 一轮无合并——游戏语义即如此,且级联有限(星≤5)自然终止
    while True:
        merged_any = False
        scan: list[tuple[str, int, object, tuple[str, int] | None]] = (
            [('bench', i, b, _entry_identity(b))
             for i, b in enumerate(bench) if b is not None]
            + ([('dep', i, d, _entry_identity(d))
                for i, d in enumerate(deployed) if d is not None]
               if deployed is not None else []))
        for _dom, _idx, _item, ident in scan:
            if ident is None or not ident[0]:
                continue
            cid, cstar = ident
            # 全场同名同星组(跨池;对象身份定位符)
            group = [e for e in scan if e[3] == (cid, cstar)]
            if len(group) < 3:
                continue
            take = group[:3]
            # 载体:场上优先
            carrier_entry = (next((e for e in take if e[0] == 'dep'), None)
                             or take[0])
            inherited: list[str] = []
            for e in take:
                if e is carrier_entry:
                    continue
                inherited += _entry_equips(e[2])
                if e[0] == 'bench':
                    bench[e[1]] = None
                else:
                    deployed[e[1]] = None
            carrier = carrier_entry[2]
            new_carrier = _bump_carrier(carrier, cstar + 1,
                                        _entry_equips(carrier) + inherited,
                                        merge_uid=_merge_inherit_uid(
                                            [e[2] for e in take], gs=gs))
            if carrier_entry[0] == 'bench':
                bench[carrier_entry[1]] = new_carrier
            else:
                deployed[carrier_entry[1]] = new_carrier
            merged_any = True
            if on_merge is not None:
                on_merge(cid, cstar + 1)   # 升星事实(该级落定)
            if on_step is not None:
                on_step()   # 该级合并已全部落定(升星/继承/置 None),回调看终态
            break   # 重扫(列表已变)
        if not merged_any:
            break


def will_merge_on_buy(card: ShopCard, bench: list[BenchSlot | None],
                      deployed: list[Unit | None] | None = None) -> bool:
    """买第 3 份同名同 1★ 即合成:同名同 1★ 计数(全场 bench∪deployed)==2 且待买为 1★,买后恰达 3 份触发合并。
    不用星级加权(1 个 2★ 加权 2 但同星计数=1,不会合成)。
    只覆盖 k=1 特例(生成侧标记);满栏/多张购买走 merge_buy_completes/merge_buy_k。
    """
    if (card.star or 1) != 1:
        return False
    n = 0
    for _x, ident in _slots_iter(bench, deployed):
        if ident == (card.name, 1):
            n += 1
    return n == 2


def same_star_count(name: str, star: int,
                    bench: list[BenchSlot | None],
                    deployed: list[Unit | None] | None = None) -> int:
    """全场域(bench∪deployed)同名同星计数,与 _merge_bench 分组键同口径。"""
    n = 0
    for _x, ident in _slots_iter(bench, deployed):
        if ident == (name, star):
            n += 1
    return n


def star_base_copies(star: int) -> int:
    """星级 → 同名 1★ 基础副本数折算(3**(star-1);每升一星由 3 份低星合成,1★=1/2★=3/3★=9)。
    折算消费一律经本函数,禁内联第二表达;star 缺效(非 1-3)→ 保守折 1 份。"""
    s = int(star or 1)
    if s < 1 or s > 3:
        return 1
    return 3 ** (s - 1)


def merge_material_reject_reason(name: str, star: int,
                                 bench: list[BenchSlot | None],
                                 deployed: list[Unit | None] | None = None,
                                 ) -> str:
    """bench 侧卖出通道的合成素材拒入守卫:同名同星全场计数(含自身)− 1 ≥ 1 → 拒入,拒因键 'merge_material_guard','' = 可卖。
    拒的依据:该名处于 2/3 合成进度、差最后一张,卖出即销毁升星进度,保守不卖。
    覆盖星 = 1(2★ 成件全场唯一恒放行);计数统一走 same_star_count,禁消费方手搓同式。
    """
    if (star or 1) != 1:
        return ''
    return ('merge_material_guard'
            if same_star_count(name, 1, bench, deployed) - 1 >= 1 else '')


def merge_material_stale_names(bench: list[BenchSlot | None],
                               deployed: list[Unit | None] | None = None,
                               ) -> tuple[str, ...]:
    """滞留素材名集:全场域同名同 1★ 计数 ≥2 的名(存在 2/3 合成进度素材对);覆盖星 = 1(2★ 成件全场唯一)。
    返回字母序去重(确定性);「滞留」只答当前帧哪些名滞留,轮级时长由消费端按轮差分判读。
    """
    names = {ident[0] for _x, ident in _slots_iter(bench, deployed)
             if ident is not None and ident[1] == 1}
    return tuple(sorted(n for n in names if n
                        and same_star_count(n, 1, bench, deployed) >= 2))


def count_merge_material_blocked(counters: dict, name: str,
                                 dedup_names: set[str] | None = None,
                                 ) -> None:
    """拒因分键 'merge_material_guard_blocked' 的计数入口:拦截事件计数,非评估次数——同一决策帧内同一素材名只计 1,跨帧每次新触达仍计。
    dedup_names = 调用方按帧创建并传入的去重集;None = 无去重的单评语境(测试/离线直调)。
    """
    if dedup_names is not None:
        if name in dedup_names:
            return
        dedup_names.add(name)
    counters['merge_material_guard_blocked'] = \
        counters.get('merge_material_guard_blocked', 0) + 1


def merge_buy_k(name: str, star: int,
                bench: list[BenchSlot | None],
                deployed: list[Unit | None] | None,
                shop: list[ShopCard] | None = None) -> int:
    """满栏合成买的一次点击购买张数 k = min(店内同名同星张数, 3 − 已有数 mod 3),只买到触发一次合成所需的量(绝不多买)。
    不含「是否真触发合成」判断(由 merge_buy_completes 判);店内外身份计数共用 same_star_count,禁消费方各自手搓。
    """
    star_n = star or 1
    own = same_star_count(name, star_n, bench, deployed) % 3
    in_shop = sum(1 for c in shop or []
                  if getattr(c, 'name', '') == name
                  and (getattr(c, 'star', 1) or 1) == star_n)
    return min(in_shop, 3 - own)


def merge_buy_completes(name: str, star: int,
                        bench: list[BenchSlot | None],
                        deployed: list[Unit | None] | None,
                        shop: list[ShopCard] | None = None) -> bool:
    """本次点击(买 k = merge_buy_k 张)是否恰好完成一次合成:同名同星计数(备战栏+场上)+ 本次购买 ≥ 3。
    own=0(全场无同名同星)→ False:满栏例外以「已有素材在场、买入可完成合成」为前提,own=0 时游戏侧拒买(金不扣、牌不下架),按满栏非合成买拒收。
    边界:栏满连买 3 张连升(own=0)未实证,本门按拒买语义实现。
    """
    own = same_star_count(name, star or 1, bench, deployed) % 3
    if own == 0:
        return False
    k = merge_buy_k(name, star, bench, deployed, shop)
    return own + k >= 3


def _apply_full_bench_merge_buy(bench: list[BenchSlot | None],
                                deployed: list[Unit | None] | None,
                                card: ShopCard,
                                shop: list[ShopCard] | None, *,
                                on_merge: Callable[[str, int], None]
                                | None = None,
                                gs=None) -> int | None:
    """满栏(bench_place 失败、无空槽)合成买分支:前置 = merge_buy_completes,不满足返回 None(调用方据此 no-op)。
    应用 = k = merge_buy_k 张临时挂槽位表尾参与 _merge_bench,截回定长 9;own≥1 时合成组含场内张,载体落在 idx<9 或场上,截断不伤(own=0 由前置排除)。
    游戏行为依据:满栏时游戏对完成合成的买入接受并合成(金照扣、bench 素材被消费腾槽、场上载体升星)。
    """
    _name = card.name
    _star = card.star or 1
    if not merge_buy_completes(_name, _star, bench, deployed, shop):
        return None
    _k = max(1, merge_buy_k(_name, _star, bench, deployed, shop))
    for _ in range(_k):
        bench.append(BenchSlot(kind='unit', unit=Unit(
            char_id=_name, star=_star)))
    _merge_bench(bench, deployed, on_merge=on_merge, gs=gs)   # 全场域(3合1 是全场)
    del bench[BENCH_CAPACITY:]
    return _k
