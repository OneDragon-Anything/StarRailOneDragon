"""货币战争 装备合成图谱(2 件基础件 → 1 件进阶)。
单一源 = ``cw_equipment_data.EQUIPMENTS[].recipes``(官方 API compose_list 采集生成);本模块全部配方常量在 import 时从注册表派生,注册表更新(版本更新重拉)后本图谱自动跟上,无手抄双源。
合成机理:2 件「基础件」合成 1 件「进阶」,注册表每件进阶的 recipes 列出组件名组;两组件相同 = 自配(a×2),不同 = 交叉。星徽/宝钻的 recipes(红钻/蓝钻系、三路宝钻)不属基础件两合图谱,按类别排除。
GUANGNENG_* 视图 = 配方中含「光能电池」的子集,仅为兼容既有消费方命名,非独立数据源。
穿着即合成:两件可合成组件穿到同一角色身上时游戏自动合成、无确认无日志——tracking 账面记 2 件组件、画面只余 1 件进阶。后果:①equips 对账须把本图谱纳入预期(账面组件 == 画面进阶为合法态);②穿戴分配给同一人穿两件可合成组件 = 隐性消耗决策;③装备来源遥测链(tracking↔画面)全链需知悉此机制。
基础件登记形态:官方 API ``equipment_list`` 无简易件条目,8 件基础件在注册表以 compose_list 子件派生的「简易装备」条目登记(含以太钻头;派生层分类是派生值非官方类)。
"""
from __future__ import annotations

from sr_od.services.currency_war.currency_war_service import CurrencyWarService

# 数据来源 = 货币战争 service(装备注册表 JSON);本模块全部配方常量仍 import 时派生
_CW = CurrencyWarService()
EQUIPMENTS = _CW.equipments

# 「光能电池系」视图的分组成员名。仅用于把全量配方切成两组常量(兼容旧 API 命名),
# 不参与任何判定逻辑;若未来新增强基础件系,应改为通用分组而非继续加名字。
_GUANGNENG_BASE: str = '光能电池'

# 进阶层的合成配方(名称 → 组件元组的元组),派生自注册表官方 compose_list。
# 排除星徽/宝钻:它们的 recipes 是红钻/蓝钻系或三路合成,不属「两基础件→一进阶」图谱。
# 过滤判据 = 官方分类名直落(注册表 category 值 = plaza category_name 原样)。
_ADVANCE_RECIPES: dict[str, tuple[tuple[str, ...], ...]] = {
    _name: _eq.recipes for _name, _eq in EQUIPMENTS.items()
    if _eq.category == '进阶装备' and _eq.recipes
}

# 全量拆分:自配(a==b)/交叉(a!=b)。当前数据每件进阶恰 1 条配方;若未来出现
# 多条冲突配方的同名进阶,这里会静默取末条——由测试仓 K8 闭合测试兜住该漂移。
_ALL_SELF_RECIPES: dict[str, str] = {}
_ALL_CROSS_RECIPES: dict[str, tuple[str, str]] = {}
for _adv, _recipes in _ADVANCE_RECIPES.items():
    for _r in _recipes:
        if _r[0] == _r[1]:
            _ALL_SELF_RECIPES[_adv] = _r[0]
        else:
            _ALL_CROSS_RECIPES[_adv] = (_r[0], _r[1])

# 全部基础件(任一进阶配方的组件并集)= 7 件标准简易 + 光能电池,共 8 件。
_ALL_BASES: frozenset[str] = frozenset(
    _comp for _recipes in _ADVANCE_RECIPES.values() for _r in _recipes for _comp in _r)

# 7 件标准基础件(全量基础件 − 光能电池的光能电池系切分口径,不含光能电池)。
SYNTHESIS_BASES: frozenset[str] = frozenset(_ALL_BASES - {_GUANGNENG_BASE})

# 交叉配方:进阶名 → (基础件_a,基础件_b),不含光能电池系的 21 个(C(7,2))。
CROSS_RECIPES: dict[str, tuple[str, str]] = {
    _k: _v for _k, _v in _ALL_CROSS_RECIPES.items() if _GUANGNENG_BASE not in _v}

# 自配配方:进阶名 → 基础件(×2 即得),不含光能电池的 7 个。
SELF_RECIPES: dict[str, str] = {
    _k: _v for _k, _v in _ALL_SELF_RECIPES.items() if _v != _GUANGNENG_BASE}

# 光能电池系视图(与标准 7 件分组的兼容切分):交叉 7 件 + 自配(永动机)。
GUANGNENG_CROSS_RECIPES: dict[str, tuple[str, str]] = {
    _k: _v for _k, _v in _ALL_CROSS_RECIPES.items() if _GUANGNENG_BASE in _v}
GUANGNENG_SELF_RECIPES: dict[str, str] = {
    _k: _v for _k, _v in _ALL_SELF_RECIPES.items() if _v == _GUANGNENG_BASE}

# 合成保留组件集:全部 8 件基础件。P1(plane==1)阶段这些组件不入穿戴池
# (cw_comps.equip_allocation 消费本常量,勿在装备层复制清单),留在 owned 待合成,合成路线不被过渡穿着锁死。
RESERVED_COMPONENTS: frozenset[str] = _ALL_BASES


def cross_components(advance: str) -> tuple[str, str] | None:
    """交叉配方进阶的两件基础件组件;非交叉进阶或未知 → None。

    覆盖标准 K7 与光能电池系(全量派生自注册表)。
    """
    return CROSS_RECIPES.get(advance) or GUANGNENG_CROSS_RECIPES.get(advance)


def self_base(advance: str) -> str | None:
    """自配进阶的基础件(×2 即得);非自配 → None。

    覆盖标准 7 件自配与永动机(光能电池×2)。
    """
    return SELF_RECIPES.get(advance) or GUANGNENG_SELF_RECIPES.get(advance)


def synthesize_target(a: str, b: str) -> str | None:
    """给定两件基础件,返回能合成的交叉进阶;无交叉配方 → None。

    不含自配(自配 a==b,见 ``self_advance``)。覆盖标准+光能电池系。
    """
    pair = {a, b}
    for adv, (x, y) in {**CROSS_RECIPES, **GUANGNENG_CROSS_RECIPES}.items():
        if {x, y} == pair:
            return adv
    return None


def self_advance(base: str) -> str | None:
    """基础件 ×2 合成的进阶(其「进阶版」);无 → None。

    覆盖标准 7 件与光能电池(→永动机)。
    """
    merged = {**SELF_RECIPES, **GUANGNENG_SELF_RECIPES}
    for adv, b in merged.items():
        if b == base:
            return adv
    return None


def expand_worn_products(worn: list[str]) -> list[str]:
    """穿着即合成产物展开。「穿着即合成」下,已穿名单中构成图谱对的两基础件已被游戏自动合成(无确认无日志);画面现读/跟踪账面在该时点附近可能仍见原始组件对。本视图把可合成的组件对补入其产物,使「身上已有 X」的同名判定可见(例:光能电池×2 已游戏侧合成永动机,现读仍见原始对——同名第二件永动机的判定输入须含永动机)。
    集合语义:每件可达成产物至多补一次(消费方只做成员资格判定,不消费件数);输入列表不 mutate;组件按多重集计数(自配对需同件 ×2)。
    """
    from collections import Counter
    have = Counter(worn)
    out = list(worn)
    for _adv, _recipes in _ADVANCE_RECIPES.items():
        for _r in _recipes:
            need: dict[str, int] = {}
            for _c in _r:
                need[_c] = need.get(_c, 0) + 1
            if all(have.get(c, 0) >= k for c, k in need.items()):
                if _adv not in out:
                    out.append(_adv)
                break
    return out


# ===== 装备策略接入(期望模型的生产化)=====


def component_demand(key_equips: list[str]) -> dict[str, int]:
    """目标装备多重集 K 的基础件需求向量:每件 K 展开为配方组件(交叉件 = 两件不同基础件,自配件 = 同基础 ×2)。
    K 中无配方件(白昼/特权类,无常规获取通道)跳过——不产生可规划需求。
    例:K=[反重力皮靴×2,火力风暴潮] → {轮滑鞋: 5, 折叠小刀: 1}。
    """
    demand: dict[str, int] = {}
    for adv in key_equips:
        cross = cross_components(adv)
        if cross is not None:
            for b in cross:
                demand[b] = demand.get(b, 0) + 1
            continue
        base = self_base(adv)
        if base is not None:
            demand[base] = demand.get(base, 0) + 2
    return demand


# 合成隶属度门槛:成品对需求线的隶属度 ≥ 本阈值才允许执行合成
# (目标件=1.0,共享件=0.5,无关=0)。默认 1.0 = 只合目标件(保守侧),调低 = 显式放宽。
SYNTHESIS_MEMBERSHIP_THRESHOLD: float = 1.0


def synthesis_membership(advance: str, key_equips: list[str]) -> float:
    """成品 advance 对需求线 key_equips 的隶属度:目标件(advance 在 key_equips,计重复的多份同件仍 1.0)= 1.0;共享件(不在 key 但其配方组件与需求向量 ``component_demand`` 相交——合成它不直接兑现需求线,但组件在需求线上,换线时残值更高)= 0.5;其余 = 0(合成它 = 纯压注未定方向)。
    key_equips 为空(无方向)→ 恒 0:无方向即无合成。
    """
    if not key_equips:
        return 0.0
    if advance in set(key_equips):
        return 1.0
    cross = cross_components(advance)
    comps: tuple[str, ...]
    if cross is not None:
        comps = cross
    else:
        base = self_base(advance)
        if base is None:
            return 0.0
        comps = (base, base)
    demand = set(component_demand(key_equips))
    return 0.5 if any(c in demand for c in comps) else 0.0


def plan_syntheses(
        key_equips: list[str], owned: list[str],
        membership_floor: float = SYNTHESIS_MEMBERSHIP_THRESHOLD,
        candidates: list[str] | None = None,
) -> list[tuple[str, tuple[str, ...]]]:
    """合成执行清单:持有组件凑齐配方且成品属当前目标需求线 → 合成;不为目标需求线的成品不合成(不为过渡特意合成)。
    需求 = key_equips(计重复),先被 owned 中已持有的同名进阶 1:1 抵扣(持有成品不再需要组件);剩余需求逐个检查组件库存(交叉 = 两件不同基础件,自配 = 同件 ×2),凑齐即消耗组件、产出成品。
    本函数不 mutate 输入;消费在返回值中显式列出,由调用方记账;返回 [(成品名, (消耗组件...)), ...],无可执行合成 → 空列表。
    调用限制:必须在意向已锁定终局阵容(或等价高置信状态)后才调用——target_comp 易变期对着它合成 = 压注未定方向;候选成品逐个过隶属度门(``synthesis_membership`` ≥ ``membership_floor``,默认只合目标件);``candidates`` 非空时在 key_equips 之外扩扫候选(共享件等,受同一隶属度门约束),不存在「凡配方凑齐即合」的无方向路径。
    合成产物是进阶成品,不是组件,不在 RESERVED_COMPONENTS,自然进入可穿池;耗金按免费建模(文档与注册表均无合成耗金记载),若实测确认耗金,经济侧在本函数的调用方补记账。
    """
    from collections import Counter
    if not key_equips or not owned:
        return []
    stock = Counter(owned)
    actions: list[tuple[str, tuple[str, ...]]] = []
    # 候选按出现次数聚合(key 计重复,扩扫候选同判);逐成品过隶属度门
    for adv, need in Counter([*key_equips, *(candidates or [])]).items():
        if synthesis_membership(adv, key_equips) < membership_floor:
            continue
        cross = cross_components(adv)
        if cross is not None:
            comps: tuple[str, ...] = cross
        else:
            base = self_base(adv)
            if base is None:
                continue    # 无常规配方件(白昼/特权类)不产生可规划需求
            comps = (base, base)
        # 已持有同名成品先抵扣,剩余份数才合成;组件可用性按去重计数判
        # (自配 comps=(b,b) 需要库存 2 件,不能按「出现即有」)
        remain = need - stock.get(adv, 0)
        for _ in range(max(0, remain)):
            if any(stock.get(c, 0) < list(comps).count(c)
                   for c in set(comps)):
                break
            for c in comps:
                stock[c] -= 1
            stock[adv] += 1
            actions.append((adv, comps))
    return actions


def recycle_qualified(key_equips: list[str] | None) -> frozenset[str]:
    """回收合格基础件集:判据 = 基础件 b 不是任何目标进阶的组件——能合成出想要的进阶的件,回收(销毁换 1/36 抽卡机会)严格劣于留着合成;只有「连合成原料都当不上」的件才允许进回收流水线。
    key_equips=None(无目标)→ 空集(有用性无从判定,保守侧)。
    """
    if not key_equips:
        return frozenset()
    useful = set(component_demand(key_equips))
    return frozenset(b for b in RESERVED_COMPONENTS if b not in useful)


def hoard_gaps(key_equips: list[str], owned: list[str]) -> dict[str, int]:
    """「缺什么囤什么」差集:基础件需求 − 库存。
    抵扣序:owned 已持有的进阶件 1:1 抵 K 同名需求(持有成品不再需要组件);剩余需求展开组件向量后减 owned 基础件库存,取正差。
    输出 = 「现在缺、发放流来了该囤住」的基础件及件数(遥测按组件需求向量 − 库存向量报)。
    """
    from collections import Counter
    if not key_equips:
        return {}
    owned_ct = Counter(owned)
    remaining_k: list[str] = []
    for adv, need in Counter(key_equips).items():
        remain = max(0, need - owned_ct.get(adv, 0))
        remaining_k.extend([adv] * remain)
    demand = component_demand(remaining_k)
    gaps: dict[str, int] = {}
    for b, need in demand.items():
        lack = need - owned_ct.get(b, 0)
        if lack > 0:
            gaps[b] = lack
    return gaps
