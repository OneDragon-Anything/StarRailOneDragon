"""货币战争数据域 service:读 ``assets/game_data/cw_*/`` 下的 JSON,构建便于查询的对象。

按业务对象统一,不按来源拆:角色域一个入口整合官方注册表与 BWIKI 数值,来源对消费方不可见。
构造不读文件;视图全部 ``cached_property`` 懒加载,构建后只读。
"""
from __future__ import annotations

import functools
from pathlib import Path

from sr_od.services.currency_war.currency_war_def import (
    ITEM_CATEGORY_CONSUMABLE,
    AffixWearSemantics,
    BwikiChar,
    BwikiSide,
    BwikiSkill,
    Character,
    CharacterSkill,
    EquipBasicName,
    Equipment,
    EquipmentWearRule,
    ExtraEquip,
    Item,
    PlazaAugment,
    PlazaCarryCluster,
    PlazaPortal,
    SpotLight,
    SystemUnit,
    Trait,
    TraitLayer,
    TraitVariant,
)
from sr_od.services.game_data_loader import load_game_data

# ===== 注册表名字比对键 =====

#: 圆点变体:间隔号「·」,加文字识别会把它读成的另外四种圆点(和认角色名用的那组字符相同)。
_NAME_DOT_CHARS: tuple[str, ...] = ('·', '•', '‧', '∙', '・')


def registry_name_key(name: str) -> str:
    """名字比对键:去掉圆点变体和空格(半角、全角)。两本表(装备注册表/道具注册表)的名字和别名都用它比。

    不是字符串、或去掉以后是空串 → 空串(空串查不到任何条目)。
    """
    if not isinstance(name, str):
        return ''
    for ch in (*_NAME_DOT_CHARS, ' ', '\u3000'):
        name = name.replace(ch, '')
    return name


# ===== JSON → 数据类 重建(JSON 数组读回是 list,重建元组) =====

def _character(raw: dict) -> Character:
    return Character(
        name=raw['name'], cost=raw['cost'], position=raw['position'],
        category_tags=tuple(raw['category_tags']), factions=tuple(raw['factions']),
        schools=tuple(raw['schools']), independent=raw['independent'],
        source=raw['source'], is_expert=raw['is_expert'], is_hide=raw['is_hide'],
        skills=tuple(CharacterSkill(
            name=s['name'], front_back=s['front_back'],
            category_tags=tuple(s['category_tags']), desc=s['desc'],
        ) for s in raw['skills']),
    )


def _system_unit(raw: dict) -> SystemUnit:
    return SystemUnit(name=raw['name'], source=raw['source'], rightmost=raw['rightmost'])


def _bwiki_char(raw: dict) -> BwikiChar:
    return BwikiChar(
        name=raw['name'], cost=raw['cost'],
        sides=tuple(BwikiSide(
            title=s['title'],
            skills=tuple(BwikiSkill(
                name=k['name'], tag=k['tag'], situation=k['situation'], desc=k['desc'],
            ) for k in s['skills']),
        ) for s in raw['sides']),
        eidolons=tuple(raw['eidolons']),
        light_cone_name=raw['light_cone_name'], light_cone_desc=raw['light_cone_desc'],
        stats=tuple((n, v) for n, v in raw['stats']), page=raw['page'],
    )


def _equipment(raw: dict) -> Equipment:
    return Equipment(
        name=raw['name'], category=raw['category'], effect=raw['effect'],
        stacking=raw['stacking'], source=raw['source'],
        recipes=tuple(tuple(r) for r in raw['recipes']),
        props=tuple((n, v) for n, v in raw['props']),
        basic_names=tuple(raw['basic_names']), aliases=tuple(raw['aliases']),
        template=raw['template'],
    )


def _extra_equip(raw: dict) -> ExtraEquip:
    return ExtraEquip(name=raw['name'], category=raw['category'], evidence=raw['evidence'])


def _equip_basic_name(raw: dict) -> EquipBasicName:
    return EquipBasicName(name=raw['name'], kind=raw['kind'], badge=raw['badge'], how=raw['how'])


def _wear_rule(raw: dict) -> EquipmentWearRule:
    return EquipmentWearRule(name=raw['name'], predicate=raw['predicate'], prose_ref=raw['prose_ref'])


def _trait(raw: dict) -> Trait:
    def _layer(entry: dict) -> TraitLayer:
        return TraitLayer(layer=entry['layer'], quality=entry['quality'], trait_desc=entry['trait_desc'])

    return Trait(
        trait_id=raw['trait_id'], trait_name=raw['trait_name'], trait_type=raw['trait_type'],
        layers=tuple(_layer(entry) for entry in raw['layers']), members=tuple(raw['members']),
        simple_desc=raw['simple_desc'], trait_icon=raw['trait_icon'],
        count_mode=raw['count_mode'], remarks=tuple(raw['remarks']),
        variants=tuple(TraitVariant(
            name=v['name'], simple_desc=v['simple_desc'],
            layers=tuple(_layer(entry) for entry in v['layers']), remarks=tuple(v['remarks']),
        ) for v in raw['variants']),
        desc_source=raw['desc_source'],
    )


def _plaza_augment(raw: dict) -> PlazaAugment:
    return PlazaAugment(id=raw['id'], name=raw['name'], rarity=raw['rarity'], effect=raw['effect'])


def _plaza_portal(raw: dict) -> PlazaPortal:
    return PlazaPortal(id=raw['id'], name=raw['name'], effect=raw['effect'])


def _item(raw: dict) -> Item:
    return Item(
        name=raw['name'], aliases=tuple(raw['aliases']), category=raw['category'],
        effect=raw['effect'], scope=raw['scope'], sources=tuple(raw['sources']),
        version_added=raw['version_added'],
    )


def _spot_light(raw: dict) -> SpotLight:
    return SpotLight(
        id=raw['id'], name=raw['name'], desc=raw['desc'],
        tags=tuple(raw['tags']), suitable_roles=tuple(raw['suitable_roles']),
    )


def _wear_semantics(raw: dict) -> AffixWearSemantics:
    predicate = raw['wear_predicate']
    return AffixWearSemantics(
        name=raw['name'],
        wear_predicate=(predicate[0], predicate[1]) if predicate is not None else None,
        penalty_side=raw['penalty_side'], penalty_value=raw['penalty_value'],
        prose_ref=raw['prose_ref'],
    )


def _carry_cluster(raw: dict) -> PlazaCarryCluster:
    freq = lambda rows: tuple((n, c) for n, c in rows)  # noqa: E731
    return PlazaCarryCluster(
        carry=raw['carry'], n_posts=raw['n_posts'], total_use=raw['total_use'],
        carry_star3_rate=raw['carry_star3_rate'],
        traits=freq(raw['traits']), units=freq(raw['units']),
        carry_equips=freq(raw['carry_equips']), augs=freq(raw['augs']),
        labels=freq(raw['labels']), portals=freq(raw['portals']),
    )


class CurrencyWarService:
    """货币战争全部表数据的读取与查询。不持有上下文;构造时不读文件。"""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = data_dir

    def _load(self, *relative_parts: str) -> object:
        return load_game_data(*relative_parts, data_dir=self._data_dir)

    # ===== 角色域 =====

    @functools.cached_property
    def characters(self) -> tuple[Character, ...]:
        """全部纯角色(官方镜像,含隐藏态;63 条,多档角色每档一条)。"""
        return tuple(_character(raw) for raw in self._load('cw_character', 'characters.json'))

    @functools.cached_property
    def system_units(self) -> dict[str, SystemUnit]:
        """系统单位(键 = 规范名;手工登记)。"""
        raw: dict = self._load('cw_character', 'system_units.json')
        return {name: _system_unit(entry) for name, entry in raw.items()}

    @functools.cached_property
    def character_roster(self) -> frozenset[str]:
        """纯角色规范名集合(名字侧去重;系统单位不在内)。"""
        return frozenset(c.name for c in self.characters)

    @functools.cached_property
    def system_unit_roster(self) -> frozenset[str]:
        return frozenset(self.system_units)

    @functools.cached_property
    def all_unit_names(self) -> frozenset[str]:
        """全部单位名字词表(= character_roster ∪ system_unit_roster)。"""
        return self.character_roster | self.system_unit_roster

    @functools.cached_property
    def all_units(self) -> tuple[Character | SystemUnit, ...]:
        """全部单位实例虚拟并集(角色在前、系统单位在后,顺序无语义)。"""
        return (*self.characters, *self.system_units.values())

    @functools.cached_property
    def expert_chars(self) -> frozenset[str]:
        """专家顾问名单(注册表 is_expert 派生;v4.7 全 False = 空集)。"""
        return frozenset(c.name for c in self.characters if c.is_expert)

    def get_char(self, name: str, cost: int | None = None) -> Character | None:
        """按规范名取 Character;无则 None。

        cost=None:身份查询——唯一档角色返该档,多档角色返起始档(cost 最小);
        cost 给定:档位查询——未命中(名字不存在或该档不存在)返 None。
        """
        if cost is None:
            chars = [c for c in self.characters if c.name == name]
            return min(chars, key=lambda c: c.cost) if chars else None
        for c in self.characters:
            if c.name == name and c.cost == cost:
                return c
        return None

    def assert_expert_names(self, names: frozenset[str] | set[str] | tuple[str, ...]) -> None:
        """成员闭集校验:传入名集必须 ⊆ 专家名单(防御调用方拼写漂移造状态)。

        越界名 raise ValueError(unlocked_experts 写端与池派生的构建/写入期闸)。
        """
        unknown = sorted(set(names) - self.expert_chars)
        if unknown:
            raise ValueError(f'非专家顾问名混入解锁状态(注册表 is_expert 无此人,'
                             f'版本改名/拼写漂移?):{unknown}')

    def char_first_faction(self, char_id: str) -> str:
        """主阵营派生单一源:注册表命中 → factions[0](无阵营登记 = '');未注册名/空名 = '?'。"""
        if not char_id:
            return '?'
        ch = self.get_char(char_id)
        if ch is None:
            return '?'
        return ch.factions[0] if ch.factions else ''

    def chars_by_cost(self, cost: int) -> list[Character]:
        """某费用的全部角色(全档口径,含同名多档各档;不滤 is_hide)。"""
        return [c for c in self.characters if c.cost == cost]

    def chars_by_faction(self, faction: str, include_schools: bool = True) -> list[Character]:
        """属某阵营的角色(include_schools=True 则也匹配流派羁绊)。"""
        out = [c for c in self.characters if faction in c.factions]
        if include_schools:
            out += [c for c in self.characters if faction in c.schools and c not in out]
        return out

    # ===== BWIKI 数值层 =====

    @functools.cached_property
    def _bwiki_raw(self) -> dict:
        return self._load('cw_character', 'bwiki_chars.json')

    @functools.cached_property
    def bwiki_chars(self) -> dict[tuple[str, int], BwikiChar]:
        """BWIKI 角色数值块(键 = (规范名, 费用);玩家编辑站,可能滞后)。"""
        chars = (_bwiki_char(entry) for entry in self._bwiki_raw['chars'])
        return {(c.name, c.cost): c for c in chars}

    @functools.cached_property
    def bwiki_gaps(self) -> tuple[tuple[str, int], ...]:
        """BWIKI 未填的 (规范名, 费用) 列表。"""
        return tuple((n, c) for n, c in self._bwiki_raw['gaps'])

    @functools.cached_property
    def bwiki_fetched_at(self) -> str:
        """BWIKI 快照抓取日期(溯源)。"""
        return self._bwiki_raw['fetched_at']

    # ===== 装备域 =====

    @functools.cached_property
    def equipments(self) -> dict[str, Equipment]:
        """装备注册表(键 = 规范名;生成器产)。"""
        raw: dict = self._load('cw_equipment', 'equipments.json')
        return {name: _equipment(entry) for name, entry in raw.items()}

    @functools.cached_property
    def equipment_roster(self) -> frozenset[str]:
        return frozenset(self.equipments.keys())

    @functools.cached_property
    def equip_aliases(self) -> dict[str, str]:
        """别名 → 装备名(派生自注册表条目的 aliases 字段)。"""
        return {alias: e.name for e in self.equipments.values() for alias in e.aliases}

    @functools.cached_property
    def equip_extra(self) -> tuple[ExtraEquip, ...]:
        """手工登记装备(官方/BWIKI 表外;生成器输入)。"""
        raw: dict = self._load('cw_equipment', 'equip_extra.json')
        return tuple(_extra_equip(entry) for entry in raw['extra_equips'])

    @functools.cached_property
    def equip_manual_aliases(self) -> dict[str, tuple[str, ...]]:
        """手工别名登记:装备名 → 别名组(与派生版 equip_aliases 不同源;生成器输入)。"""
        raw: dict = self._load('cw_equipment', 'equip_extra.json')
        return {name: tuple(aliases) for name, aliases in raw['aliases'].items()}

    @functools.cached_property
    def bwiki_pull_types(self) -> tuple[str, ...]:
        """从 BWIKI 取哪些类型的装备(BWIKI 页面「类型」一栏原样)。"""
        return tuple(self._load('cw_equipment', 'equip_extra.json')['bwiki_pull_types'])

    @functools.cached_property
    def equip_basic_names(self) -> dict[str, EquipBasicName]:
        """基础名称名录(键 = 基础名称)。"""
        raw: dict = self._load('cw_equipment', 'equip_basic_names.json')
        return {name: _equip_basic_name(entry) for name, entry in raw['basic_names'].items()}

    @functools.cached_property
    def category_basic_names(self) -> dict[str, tuple[str, ...]]:
        """类别 → 它的基础名称组。"""
        raw: dict = self._load('cw_equipment', 'equip_basic_names.json')
        return {name: tuple(names) for name, names in raw['category_basic_names'].items()}

    @functools.cached_property
    def item_basic_names(self) -> dict[str, tuple[str, ...]]:
        """道具 → 它的基础名称组(现役为空表)。"""
        raw: dict = self._load('cw_equipment', 'equip_basic_names.json')
        return {name: tuple(names) for name, names in raw['item_basic_names'].items()}

    def basic_name_of_badge(self, badge: str) -> EquipBasicName | None:
        """角标名 → 它标出的基础名称;空串/未登记角标 → None。"""
        if not badge:
            return None
        for basic_name in self.equip_basic_names.values():
            if basic_name.badge == badge:
                return basic_name
        return None

    def basic_names_of(self, name: str, badge: str = '') -> list[str]:
        """一件装备带的基础名称,按先后去重(注册表 basic_names + 角标标出的)。"""
        out: list[str] = []
        eq = self.equipments.get(name) if name else None
        if eq is not None:
            out.extend(eq.basic_names)
        basic_name = self.basic_name_of_badge(badge)
        if basic_name is not None and basic_name.name not in out:
            out.append(basic_name.name)
        return out

    @functools.cached_property
    def wear_only_by(self) -> dict[str, frozenset[str]]:
        """只能给谁穿:装备可叫出的名字 → 能穿范围(角色名或羁绊名);空集合 = 谁都不能穿。"""
        raw: dict = self._load('cw_equipment', 'equip_wear_rules.json')
        return {name: frozenset(names) for name, names in raw['wear_only_by'].items()}

    @functools.cached_property
    def wear_prerequisites(self) -> dict[str, EquipmentWearRule]:
        """穿戴前置(不是「谁能穿」,是「什么条件下才能穿」)。"""
        raw: dict = self._load('cw_equipment', 'equip_wear_rules.json')
        return {name: _wear_rule(entry) for name, entry in raw['wear_prerequisites'].items()}

    @functools.cached_property
    def wear_by_anyone(self) -> frozenset[str]:
        """核实过「谁都能穿」的名字。"""
        return frozenset(self._load('cw_equipment', 'equip_wear_rules.json')['wear_by_anyone'])

    # ===== 羁绊域 =====

    @functools.cached_property
    def traits(self) -> dict[str, Trait]:
        """全部羁绊(键 = trait_id;生成器产)。"""
        raw: dict = self._load('cw_trait', 'traits.json')
        return {trait_id: _trait(entry) for trait_id, entry in raw.items()}

    @functools.cached_property
    def trait_by_name(self) -> dict[str, Trait]:
        """羁绊名 → 条目(消费侧标签键型)。"""
        return {t.trait_name: t for t in self.traits.values()}

    # ===== 投资域 =====

    @functools.cached_property
    def plaza_augments(self) -> tuple[PlazaAugment, ...]:
        """投资策略 base 条目(官方口径镜像;生成器产)。"""
        raw: dict = self._load('cw_invest', 'invests.json')
        return tuple(_plaza_augment(entry) for entry in raw['augments'])

    @functools.cached_property
    def plaza_portals(self) -> tuple[PlazaPortal, ...]:
        """投资环境 base 条目。"""
        raw: dict = self._load('cw_invest', 'invests.json')
        return tuple(_plaza_portal(entry) for entry in raw['portals'])

    def augments_by_id(self) -> dict[str, PlazaAugment]:
        """id → 条目。"""
        return {a.id: a for a in self.plaza_augments}

    def portals_by_id(self) -> dict[str, PlazaPortal]:
        """id → 条目。"""
        return {p.id: p for p in self.plaza_portals}

    # ===== 主角光环域 =====

    @functools.cached_property
    def spot_lights(self) -> tuple[SpotLight, ...]:
        """主角光环 base 条目(官方口径镜像;生成器产)。"""
        return tuple(_spot_light(entry) for entry in self._load('cw_spot_light', 'spot_lights.json'))

    def spot_light_by_id(self) -> dict[str, SpotLight]:
        """id → 条目。"""
        return {x.id: x for x in self.spot_lights}

    # ===== 道具域 =====

    @functools.cached_property
    def items(self) -> tuple[Item, ...]:
        """全部道具(顺序照 BWIKI「装备一览」页)。"""
        return tuple(_item(entry) for entry in self._load('cw_item', 'items.json'))

    # ===== 装备/道具统一名字查询口 =====

    @functools.cached_property
    def _registry_name_index(self) -> dict[str, Equipment | Item]:
        """比对键 → 条目。装备先放,道具后放;同一个键只留先到的那条
        (两本表撞名由测试拦,这里只保证结果确定)。"""
        index: dict[str, Equipment | Item] = {}
        for equipment in self.equipments.values():
            index.setdefault(registry_name_key(equipment.name), equipment)
            for alias in equipment.aliases:
                index.setdefault(registry_name_key(alias), equipment)
        for item in self.items:
            index.setdefault(registry_name_key(item.name), item)
            for alias in item.aliases:
                index.setdefault(registry_name_key(alias), item)
        return index

    def get_equip_or_item(self, name: str) -> Equipment | Item | None:
        """按名字或别名查装备注册表和道具注册表;两本表都没有 → None。"""
        return self._registry_name_index.get(registry_name_key(name))

    def is_consumable(self, name: str) -> bool:
        """是不是消耗品:道具注册表里类别为 ``ITEM_CATEGORY_CONSUMABLE`` 的才是。

        装备、别的类别的道具、两本表都没登记的名字都不算。
        """
        entry = self.get_equip_or_item(name)
        return isinstance(entry, Item) and entry.category == ITEM_CATEGORY_CONSUMABLE

    def get_equip(self, name: str) -> Equipment | None:
        """按装备名或别名取 Equipment;查到的不是装备、或两本表都没有 → None。"""
        entry = self.get_equip_or_item(name)
        return entry if isinstance(entry, Equipment) else None

    # ===== 敌情域 =====

    @functools.cached_property
    def boss_nicknames(self) -> dict[str, str]:
        """俗称 → 规范公司名(简报 boss 读数归一)。"""
        return dict(self._load('cw_enemy', 'enemies.json')['boss_nicknames'])

    @functools.cached_property
    def boss_mechanics(self) -> dict[str, tuple[str, ...]]:
        """boss 机制 tag 注册表(tag 只作观察分组)。"""
        raw: dict = self._load('cw_enemy', 'enemies.json')['boss_mechanics']
        return {name: tuple(tags) for name, tags in raw.items()}

    @functools.cached_property
    def boss_mechanic_nicks(self) -> dict[str, str]:
        """俗称 → 机制 tag 挂钩(非 boss 词缀类)。"""
        return dict(self._load('cw_enemy', 'enemies.json')['boss_mechanic_nicks'])

    def normalize_boss_name(self, name: str) -> str:
        """俗称/简称 → 规范公司名;已规范原样返。"""
        return self.boss_nicknames.get(name, name)

    def boss_tags(self, bosses: list[str]) -> tuple[str, str]:
        """本局 boss 列表(可含俗称)→ (规范名列表 joined,机制 tag 集 joined)。"""
        canon = [self.normalize_boss_name(b) for b in bosses]
        tags: set[str] = set()
        for b in canon:
            tags.update(self.boss_mechanics.get(b, ()))
            t = self.boss_mechanic_nicks.get(b)
            if t:
                tags.add(t)
        return ','.join(canon), ','.join(sorted(tags))

    @functools.cached_property
    def affix_effects(self) -> dict[str, str]:
        """敌人词缀 → 游戏原文效果(obs 运行时采新词缀写回 JSON 文件,已加载视图不受影响)。"""
        return dict(self._load('cw_enemy', 'affix_effects.json'))

    @functools.cached_property
    def wear_affix_semantics(self) -> dict[str, AffixWearSemantics]:
        """词缀的结构化穿戴语义。"""
        raw: dict = self._load('cw_enemy', 'affix_wear_semantics.json')
        return {name: _wear_semantics(entry) for name, entry in raw.items()}

    # ===== plaza 语料域 =====

    @functools.cached_property
    def plaza_carry_clusters(self) -> tuple[PlazaCarryCluster, ...]:
        """carry 主C 实战聚类(生成器产)。"""
        return tuple(_carry_cluster(entry) for entry in self._load('cw_plaza', 'plaza_comps.json')['carry_clusters'])

    @functools.cached_property
    def plaza_global(self) -> dict:
        """plaza 全局统计(early_units 等)。"""
        return dict(self._load('cw_plaza', 'plaza_comps.json')['global'])

    def cluster_by_carry(self) -> dict:
        """carry 名 → 聚类(n≥5)。"""
        return {c.carry: c for c in self.plaza_carry_clusters}

    def early_transition_pool(self) -> dict[str, int]:
        """Early(位面1)阶段单位频次 —— 全局过渡池先验。"""
        return dict(self.plaza_global['early_units'])
