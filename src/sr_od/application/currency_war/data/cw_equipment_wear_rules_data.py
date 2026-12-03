"""装备穿戴规则:谁能穿、什么条件下才能穿。手工维护,不是生成器产物。

机器人分配装备、认装备的读数、查询工具都只查这里,别处不另写名单。

两张表,别混:

1. ``WEAR_ONLY_BY``:只能给谁穿。键是这件装备叫得出的任何一个名字——装备名、类别名、形态名(类别和形态的
   名字见 ``cw_equipment_basic_names_data`` 的基础名称名录);值是能穿的范围:角色名或羁绊名,**空集合 = 谁都不能穿**。
   一件装备叫得出几个名字就查几条,登记了的限制**每条都要满足**:超载能源模块既是「列车改件」又是它自己,
   两条都满足的只有帕姆王;带面具的以太钻头多了「阿哈装备」这个名字,谁都不能穿,不带面具的照旧。
   查法一律走本文件的 ``wear_check``(读数用)和 ``char_wears``(判定用)。
2. ``EQUIP_WEAR_PREREQUISITES``:穿戴前置。不是「谁能穿」,是「什么条件下才能穿」(随便骰子要空装备栏)。

另有 ``WEAR_BY_ANYONE``:核实过「谁都能穿」的名字,只给 ``wear_check`` 用——没查到限制时,靠它把「谁都能穿」
和「没查到」分开。登记了「只能给谁穿」的以限制为准。

登记条件:有效果原文,或者负责人裁定。没登记不等于谁都能穿——这些表是「查到了才写」。
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sr_od.application.currency_war.data.cw_chars import (
    CHARACTER_ROSTER,
    SYSTEM_UNIT_ROSTER,
    get_char,
)
from sr_od.application.currency_war.data.cw_equipment_basic_names_data import (
    EQUIP_BASIC_NAMES,
    basic_names_of,
)
from sr_od.application.currency_war.data.cw_equipment_data import (
    EQUIP_ALIASES,
    EQUIPMENTS,
    get_equip,
)
from sr_od.application.currency_war.data.cw_traits_data import TRAITS

#: 前置类型:「需要空装备栏才能装备」族(注册表 随便骰子/随便骰子·特权 effect
#: 原文,v4.7 注册表恰 2 处)。判定读法空间 =「全空 vs ≥2 空槽」(「≥1 空槽」读法
#: 已被实机实证排除:2 件在身 + 1 空槽拖骰子被拒);两读法已定案前消费端取
#: 最保守「身上有任意件即拒」——两读法下有件均拒,保守缺省无需先行定案;
#: 已定案义务 = 实机被动采集(区分样本:1 件在身 = 2 空槽被拒 →「全空」;
#: 可穿 →「≥2 空槽」)。
WEAR_PREREQ_EMPTY_SLOTS: str = 'empty_slots_only'


@dataclass(frozen=True)
class EquipmentWearRule:
    """单件装备的结构化穿戴规则(值全部游戏定义,零自由参数)。"""

    name: str
    """装备规范名(= ``EQUIPMENTS`` 键)。"""
    predicate: str
    """穿戴前置类型(现役单一值 = ``WEAR_PREREQ_EMPTY_SLOTS``)。"""
    prose_ref: str
    """名字作对拍键 → ``EQUIPMENTS`` 同名键(effect 原文含前置措辞,对拍义务载体)。"""


#: 件专属前置已登记条目(首件锚定 = 注册表 随便骰子/随便骰子·特权 两行 effect
#: 原文「需要空装备栏才能装备…」;新件出现由互检显警兜,禁解析散文)。
EQUIP_WEAR_PREREQUISITES: dict[str, EquipmentWearRule] = {
    '随便骰子': EquipmentWearRule(
        name='随便骰子', predicate=WEAR_PREREQ_EMPTY_SLOTS, prose_ref='随便骰子'),
    '随便骰子·特权': EquipmentWearRule(
        name='随便骰子·特权', predicate=WEAR_PREREQ_EMPTY_SLOTS, prose_ref='随便骰子·特权'),
}

#: 只能给谁穿:名字 → 能穿的范围(角色名或羁绊名);空集合 = 谁都不能穿。
#: 键可以是装备名、类别名、形态名;每条写明依据。
WEAR_ONLY_BY: dict[str, frozenset[str]] = {
    # —— 按类别 ——
    # 官方羁绊档位原文叫它「羁绊专属改件」,只说出现条件、没写谁能穿;「只能给开拓银轨的角色装备」是负责人说的。
    '列车改件': frozenset({'开拓银轨'}),
    # 官方羁绊简介原文:「获得仅供【黄金大饭店】角色穿戴的招牌菜改件」。
    '餐品改件': frozenset({'黄金大饭店'}),
    # 负责人说的是「类似的还有银狼的」,没点名是哪一个;资料站「适配角色」一栏写银狼LV.999,没有「仅限」字样。
    # 上赛季负责人口述过银狼和银狼LV.999 都能穿(docs/game/currency_war/research/equipment_mechanics.md 第 8 节);
    # 普通银狼本赛季不在角色名单里,它回来时要把「银狼」补进名单。
    '骇客改件': frozenset({'银狼LV.999'}),
    # —— 按装备名 ——
    # 官方数据里登记的赛飞儿固有装备。
    '翻飞之币': frozenset({'赛飞儿'}),
    # 超载能源模块:负责人实机确认是装备、仅限帕姆王穿戴(2026-12-04;与 BWIKI 描述原文第一句一致)。
    # 进化改装模块:BWIKI 描述原文第一句「仅限帕姆王穿戴」;是不是装备待实机确认。
    '超载能源模块': frozenset({'帕姆王'}),
    '进化改装模块': frozenset({'帕姆王'}),
    # —— 按形态 ——
    # 负责人说的:阿哈装备不能穿在角色身上(只能拖给阿哈,或者卖掉)。
    '阿哈装备': frozenset(),
}

#: 谁都能穿:核实过「没有穿戴限制」的名字。键可以是装备名、类别名、形态名;每条写明依据。
#: 一件装备叫得出的名字里有它、又没有「只能给谁穿」的限制 → 谁都能穿;两边都查得到时以限制为准
#: (带面具的进阶装备多了「阿哈装备 → 谁都不能穿」这一条,照样谁都不能穿)。
WEAR_BY_ANYONE: frozenset[str] = frozenset({
    # 负责人说的:进阶装备、特权装备谁都能穿,简易装备也是;星徽、宝钻、钻石也没有限制。
    '简易装备',
    '进阶装备',
    '特权装备',
    '星徽',
    '宝钻',
    '钻石',
    # 负责人说的:垃圾袋谁都能穿。它的类别名是官方数据里填的「?」,按装备名登记,不按那个类别名。
    '垃圾袋',
})


def equip_names(name: str, badge: str = '') -> list[str]:
    """一件装备叫得出的全部名字,去掉重复:装备名(写别名也对回装备名)、它的类别、认出角标时带的形态。

    名字认不出(``name`` 空)就只有角标带来的那个名字;什么都没有 → 空列表。
    """
    eq = get_equip(name) if name else None
    names = [eq.name] if eq is not None else []
    return names + [n for n in basic_names_of(eq.name if eq is not None else '', badge) if n not in names]


def restrictions_of(names: Iterable[str]) -> tuple[frozenset[str], ...]:
    """这些名字里登记了的「只能给谁穿」,一条一份(按名字先后);没登记的名字不产生限制。"""
    return tuple(WEAR_ONLY_BY[n] for n in names if n in WEAR_ONLY_BY)


def wear_check(name: str, badge: str = '') -> tuple[list[str], bool | None]:
    """这件装备「只能给谁穿」和「能不能穿」,给读数和查询工具用。

    返回 ``(名单, 能不能穿)``。名单 = 各条限制的并集(羁绊名或角色名),没有限制时是空列表。
    能不能穿:登记了「只能给谁穿」→ 没有「谁都不能穿」那一条是 True,有是 False;没登记限制、名字里有
    登记了「谁都能穿」的(``WEAR_BY_ANYONE``)→ True;都没登记 → None。
    None 的意思是没查到,不表示谁都能穿——「谁都不能穿」「谁都能穿」「没查到」的名单都是空的,靠这个值区分。
    """
    names = equip_names(name, badge)
    rules = restrictions_of(names)
    who: list[str] = []
    for rule in rules:
        who += [x for x in sorted(rule) if x not in who]
    if rules:
        return who, all(len(rule) > 0 for rule in rules)
    return who, (True if any(n in WEAR_BY_ANYONE for n in names) else None)


def char_bonds(char: str) -> frozenset[str]:
    """角色的羁绊名(阵营、流派、独立羁绊);查不到这个角色(含系统单位、空名字)→ 空集合。"""
    c = get_char(char) if char else None
    if c is None:
        return frozenset()
    return frozenset(c.factions) | frozenset(c.schools) | ({c.independent} if c.independent else set())


def char_wears(char: str, names: Iterable[str]) -> bool:
    """这个角色能不能穿这件装备:登记了的每条限制都要满足。

    一条限制的满足 = 角色在名单里,或者角色的某个羁绊在名单里;「谁都不能穿」那一条谁都不满足。
    ``names`` 用 :func:`equip_names` 算出来的那份。
    """
    bonds = char_bonds(char)
    return all(char in rule or bool(bonds & rule) for rule in restrictions_of(names))


def restricted_equipment_names() -> frozenset[str]:
    """至少有一条「只能给谁穿」限制的装备名(按装备名或按类别登记的都算)。

    形态不算——它不是一件装备。事件卡文认装备名字的名单用它(同一份名单的第二个用处)。
    """
    return frozenset(eq.name for eq in EQUIPMENTS.values() if restrictions_of(equip_names(eq.name)))


#: 前置措辞检测关键词(取窄防噪声:「需要空装备栏」完整短语)。
_COVERAGE_KEYWORD: str = '需要空装备栏'


def check_equipment_wear_rule_coverage() -> list[str]:
    """装备注册表 ↔ 本文件互检(纯函数;返回警告文案列表,空 = 无缺口)。

    显警不拦截,消费点 = ``equip_allocation`` 每次调用头部评估一次:
    - 正向:effect 命中前置关键词 ∧ 无同名前置条目 → 疑似新件漏建模;
    - 反向:前置条目在注册表无同名行 → 孤儿条目;条目锚定的 effect 不再含关键词 → 措辞漂移;
    - 「只能给谁穿」表:键必须是装备名(注册表里的写法)、类别名或形态名;名单里必须是角色名(含系统单位)或羁绊名——
      键写错了这条限制永远查不到,名单里的名字写错了那个角色永远被拒。
      别名不能当键:查表之前名字已经换成装备名(``equip_names``),别名键永远对不上。
    - 「谁都能穿」表:键的规矩同上;同一个名字不能两边都登记(登记了限制的以限制为准,再登记「谁都能穿」是写重了)。
    """
    warnings: list[str] = []
    for name, eq in EQUIPMENTS.items():
        if name in EQUIP_WEAR_PREREQUISITES:
            continue
        if _COVERAGE_KEYWORD in (eq.effect or ''):
            warnings.append(
                f'装备[{name}]effect 命中「{_COVERAGE_KEYWORD}」但无结构化前置条目'
                f'(疑似漏建模): {eq.effect}')
    for name, entry in EQUIP_WEAR_PREREQUISITES.items():
        eq = EQUIPMENTS.get(name)
        if eq is None:
            warnings.append(f'结构化前置条目[{name}]在装备注册表无同名行(孤儿条目)')
            continue
        if _COVERAGE_KEYWORD not in (eq.effect or ''):
            warnings.append(
                f'结构化前置条目[{name}]的散文参照键已失效(effect 不再含'
                f'「{_COVERAGE_KEYWORD}」,前置措辞漂移,须对拍后更新)')
        if entry.prose_ref != name:
            warnings.append(f'结构化前置条目[{name}]名参照键错位(prose_ref={entry.prose_ref})')
    valid_keys = set(EQUIPMENTS) | set(EQUIP_BASIC_NAMES)
    valid_who = CHARACTER_ROSTER | SYSTEM_UNIT_ROSTER | {t.trait_name for t in TRAITS.values()}
    for key, allowed in WEAR_ONLY_BY.items():
        if key in EQUIP_ALIASES:
            warnings.append(
                f'「只能给谁穿」条目[{key}]是别名,查表时名字先换成装备名,这条限制永远查不到'
                f'(改写成装备名「{EQUIP_ALIASES[key]}」)')
        elif key not in valid_keys:
            warnings.append(f'「只能给谁穿」条目[{key}]不是装备名、类别名或形态名(这条限制永远查不到)')
        for who in allowed:
            if who not in valid_who:
                warnings.append(f'「只能给谁穿」条目[{key}]名单里的[{who}]不是角色名也不是羁绊名(错字或改名)')
    for key in sorted(WEAR_BY_ANYONE):
        if key in EQUIP_ALIASES:
            warnings.append(
                f'「谁都能穿」条目[{key}]是别名,查表时名字先换成装备名,这条永远查不到'
                f'(改写成装备名「{EQUIP_ALIASES[key]}」)')
        elif key not in valid_keys:
            warnings.append(f'「谁都能穿」条目[{key}]不是装备名、类别名或形态名(这条永远查不到)')
        if key in WEAR_ONLY_BY:
            warnings.append(f'「谁都能穿」条目[{key}]同时登记了「只能给谁穿」(写重了,留「只能给谁穿」那条)')
    return warnings
