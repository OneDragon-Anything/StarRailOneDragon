"""货币战争 装备价值共享机器(选装入口单一源)。
四件:EQUIP_GENERIC_VALUE 通用输出先验表、equip_material_generality 配方引用条数、
key_recipe_pairs/key_fit_names 阵容契合全集、equip_tier/pick_equipment 选装入口
(候选全为装备的多选一场景禁第二套打分)。档位:3 = key 直击且需求未满足;
2 = 近兑现(选卡解锁首对);1 = key 材料;0 = 其余。owned_spare = 备用库存账,owned_total = 总持有账。
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

# 通用装备价值 meta 先验,实玩校准;设计原则:带钻 > 鞋(速度阵容命脉)> 电池 > 花/通用。
# 值只在代码维护不进 strategy doc;键必须 ⊆ EQUIPMENT_ROSTER,死名不入表(超级电池/能量饮料/翁瓦克均非注册表装备)。
EQUIP_GENERIC_VALUE: dict[str, int] = {
    "反重力皮靴": 5, "轮滑鞋": 4,
    "永动机": 4, "光能电池": 3,
    "物质分解液": 3, "绝对热量": 2, "蓄能帆": 4,
    # 核心输出装段:缺失 = 全 0 分 → 决策系统性低估 core 装备(火力风暴潮 = 伤害征服核心乘区)。
    "火力风暴潮": 6, "高周波电锯": 5, "冷笑话引擎": 4,
    # 补值方法 = 对位基准:值取现表档位序 + 注册表 props/effect 数值对位,禁凭空定值(出处 = equipment_mechanics.md §2/§5)。
    # 白昼/特权变体与同名基础件同值——变体只强化数值不改定位,无实测量化依据禁拍差异化值。
    "光速螺旋桨": 5, "动能激发剑": 4,
    "虫洞掘进钻头": 5, "电光履": 4, "以牙还牙甲": 4, "碎星斩舰刀": 4,
    "热血沸腾拳": 3, "自适应外骨骼": 3, "斩首行动": 3,
    "战场进化手册": 3, "电磁弹射器": 3,
    "反卫星狙击枪": 2,
    "白昼·光速螺旋桨": 5, "光速螺旋桨·特权": 5, "火力风暴潮·特权": 6,
    "以牙还牙甲·特权": 4,
}


def equip_generic_value(name: str) -> int:
    """装备名 → 通用输出先验(表外 0)。"""
    return EQUIP_GENERIC_VALUE.get(name, 0)


def equip_material_generality(name: str) -> int:
    """装备名 → 注册表配方引用条数(自对配方双槽只计 1 条;缺名/非材料 = 0)。
    简易 8 件各 10 条恒值无序,箱打分不消费本函数。
    """
    count = 0
    for eq in _CW.equipments.values():
        for recipe in getattr(eq, 'recipes', ()) or ():
            if name in recipe:
                count += 1
    return count


def key_recipe_pairs(key_equips) -> dict[str, tuple[tuple[str, str], ...]]:
    """key_equip 成品名(可含重复)→ 其全部合成材料对(注册表 recipes 平移);缺名/无配方 → 空对。
    recipes 每条 = (材料a,材料b);自对配方形如 (X, X)。
    """
    result: dict[str, tuple[tuple[str, str], ...]] = {}
    for k in key_equips:
        if not k or k in result:
            continue
        eq = _CW.equipments.get(k)
        result[k] = tuple(tuple(r) for r in (getattr(eq, 'recipes', ()) or ()))
    return result


def _near_redeem(name: str, pairs_by_key: dict[str, tuple[tuple[str, str], ...]],
                 unmet_keys: list[str], spare_counts: Counter) -> bool:
    """近兑现判定:∃ 未满足 K 的材料对 (A, B),选 name 使该对从 0 对变为 ≥1 对。
    交叉对 = name 为零侧且另一侧 ≥1;自对 = 持 1 补第 2 只(持 0 不成对、持 ≥2 已可合,均不升档)。
    对数净增加的宽定义(第 2+ 件 K)不进序数档。"""
    for k in unmet_keys:
        for a, b in pairs_by_key.get(k, ()):
            if name != a and name != b:
                continue
            if a == b:
                if spare_counts.get(name, 0) == 1:
                    return True
            elif name == a:
                if spare_counts.get(a, 0) == 0 and spare_counts.get(b, 0) >= 1:
                    return True
            else:   # name == b
                if spare_counts.get(b, 0) == 0 and spare_counts.get(a, 0) >= 1:
                    return True
    return False


def equip_tier(name: str, *, key_equips: Sequence[str] = (),
               owned_spare: Sequence[str] = (),
               owned_total: Sequence[str] | None = None) -> int:
    """装备名 → 档位 3/2/1/0。``key_equips`` 可含重复序列(需求件数 = 原序列 count),
    禁 frozenset——去重会丢「需 2 件」类重复需求;空序列 = 未锁态。
    ``owned_spare`` = 备用库存账;``owned_total`` = 总持有账,None → 取 owned_spare。"""
    keys = list(key_equips)
    if not keys:
        return 0
    spare_counts: Counter = Counter(owned_spare)
    total_counts = Counter(owned_total if owned_total is not None else owned_spare)
    key_set = set(keys)
    if name in key_set and total_counts.get(name, 0) < keys.count(name):
        return 3
    pairs_by_key = key_recipe_pairs(keys)
    unmet_keys = [k for k in pairs_by_key
                  if total_counts.get(k, 0) < keys.count(k)]
    if unmet_keys and _near_redeem(name, pairs_by_key, unmet_keys, spare_counts):
        return 2
    for k in unmet_keys:
        for pair in pairs_by_key.get(k, ()):
            if name in pair:
                return 1
    return 0


def pick_equipment(names: list[str], *, key_equips: Sequence[str] = (),
                   owned_spare: Sequence[str] = (),
                   owned_total: Sequence[str] | None = None) -> int:
    """装备名列表 → 选中索引((tier, base) 字典序 argmax,并列取输入序先者);names 空 → 0。
    key_equips 空 = 未锁态(全体 tier 0,纯 base 排序);base = 通用输出先验。
    材料通用性不进 base(简易域恒值无序)。"""
    if not names:
        return 0
    best_i = 0
    best_key: tuple[int, int] | None = None
    for i, name in enumerate(names):
        tier = equip_tier(name, key_equips=key_equips,
                          owned_spare=owned_spare, owned_total=owned_total)
        key = (tier, equip_generic_value(name))
        if best_key is None or key > best_key:
            best_i, best_key = i, key
    return best_i
