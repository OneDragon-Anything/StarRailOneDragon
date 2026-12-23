"""养成查询的匹配与装配：角色与光锥两个查询的实现，供收敛层 ``SrBackendContext`` 调用。

先例是 ``screen_match.py``：收敛层不装下查询的匹配这类事，也不导入 MCP 适配器目录，
实现放 backend 下的独立模块。服务的来源由调用方传入（ctx 上惰性构造的实例）；
角色的英文代号索引用服务上建好复用的那一份，中文名索引每次调用现建，光锥查询不建索引。
"""

from sr_od.application.currency_war.knowledge.cw_char_base_skills import (
    CharBaseSkill,
    get_char_base_skills,
)
from sr_od.services.character.character_def import Character
from sr_od.services.character.character_service import CharacterService
from sr_od.services.light_cone.light_cone_def import LightConeDef
from sr_od.services.light_cone.light_cone_service import LightConeService
from sr_od.services.material.material_service import MaterialService

_PATH_ID_CN: dict[str, str] = {
    'destruction': '毁灭', 'preservation': '存护', 'hunt': '巡猎', 'abundance': '丰饶',
    'nihility': '虚无', 'erudition': '智识', 'harmony': '同谐', 'remembrance': '记忆',
    'elation': '欢愉',
}


def _char_base_data(char: Character, match: str) -> dict:
    """角色定义 → 基础信息 dict（不含行迹/星魂详情）。"""
    return {
        'avatar_id': char.avatar_id,
        'id': char.id,
        'cn': char.cn,
        'path_cn': char.path.cn,
        'element_cn': char.combat_type.cn,
        'rarity': char.level,
        'technique_type': char.technique_type.id,
        'icon': f'assets/template/character_avatar/{char.id}/raw.webp',
        'match': match,
    }


def _char_full_data(character_service: CharacterService, char: Character, match: str) -> dict:
    """基础信息 + 行迹满级 + 星魂全 6 层（单角色精确查询用）。"""
    data = _char_base_data(char, match)
    data['traces'] = [
        {'tag': t.tag, 'name': t.name, 'max_level': t.max_level,
         'max_values': list(t.max_values), 'desc': t.desc}
        for t in character_service.resolve_traces(char.avatar_id)
    ]
    data['eidolons'] = [
        {'pos': e.pos, 'name': e.name, 'desc': e.desc}
        for e in character_service.resolve_eidolons(char.avatar_id)
    ]
    return data


def _char_ascension_block(character_service: CharacterService, material_service: MaterialService,
                          char: Character) -> dict | None:
    """角色 → 晋阶（突破）材料 + 刷取副本反查 dict；官方词条的晋阶数据里没有带材料的段时返回 None。

    dungeon_by_material 是材料名到指南分类名的映射，分类名（拟造花萼金/赤、凝滞虚影等）
    与 assets/game_data/interastral_peace_guide_data.yml 的 category_name 同名，可经指南
    数据路由导航刷本；missions_by_material 为实例级映射（具体关卡，每项含
    category/mission/region，拟造花萼金/赤、凝滞虚影、历战余响的关卡都有，与指南的
    category_name/mission_name/region_name 同名对齐，可直接规划开拓力刷本）；
    extra_sources_by_material 为副本外途径（合成/置换/商店/任务等）。
    """
    ascension = character_service.find_ascension(char.cn)
    if ascension is None:
        return None
    dungeon_by_material: dict[str, list[str]] = {}
    missions_by_material: dict[str, list[dict[str, str]]] = {}
    extra_by_material: dict[str, list[str]] = {}
    for material in ascension.total:
        dungeons = material_service.find_dungeon_by_material(material)
        if dungeons:
            dungeon_by_material[material] = dungeons
        missions = material_service.find_missions_by_material(material)
        if missions:
            missions_by_material[material] = missions
        extra = material_service.extra_sources.get(material)
        if extra:
            extra_by_material[material] = list(extra)
    return {
        'stages': [{'name': s.name, 'materials': dict(s.materials)} for s in ascension.stages],
        'total': dict(ascension.total),
        'dungeon_by_material': dungeon_by_material,
        'missions_by_material': missions_by_material,
        'extra_sources_by_material': extra_by_material,
    }


def _char_trace_materials_block(character_service: CharacterService, material_service: MaterialService,
                                char: Character) -> dict | None:
    """角色 → 行迹升级材料名 + 刷取副本反查 dict；BWIKI 上没有这个角色的页面、
    或页面里没有这张表时返回 None。

    行迹材料名随「命途线(花萼赤三档)+实装年代(历战余响 boss 材料)+版本特殊项」
    变化,非全角色统一;信用点为通用项也含在 materials 内。副本反查语义与 ascension 块一致:
    dungeon_by_material 分类级、missions_by_material 实例级、extra_sources_by_material 副本外途径。
    """
    materials = character_service.find_trace_materials(char.cn)
    if not materials:
        return None
    dungeon_by_material: dict[str, list[str]] = {}
    missions_by_material: dict[str, list[dict[str, str]]] = {}
    extra_by_material: dict[str, list[str]] = {}
    for material in materials:
        dungeons = material_service.find_dungeon_by_material(material)
        if dungeons:
            dungeon_by_material[material] = dungeons
        missions = material_service.find_missions_by_material(material)
        if missions:
            missions_by_material[material] = missions
        extra = material_service.extra_sources.get(material)
        if extra:
            extra_by_material[material] = list(extra)
    return {
        'materials': materials,
        'dungeon_by_material': dungeon_by_material,
        'missions_by_material': missions_by_material,
        'extra_sources_by_material': extra_by_material,
    }


def lookup_character(
    character_service: CharacterService,
    material_service: MaterialService,
    query: str,
    rarity: int | None = None,
    path_cn: str | None = None,
    element_cn: str | None = None,
    list_all: bool = False,
    with_ascension: bool = False,
) -> dict:
    """按名称/数字 id 查角色静态基础信息（统一信封）。

    返回的信封与字段见 src/sr_od/backend/mcp/character_tools.py 里 character_lookup 的说明。
    """
    def _filter(char: Character) -> bool:
        return ((rarity is None or char.level == rarity)
                and (path_cn is None or char.path.cn == path_cn)
                and (element_cn is None or char.combat_type.cn == element_cn))

    def _single_hit(char: Character, match: str) -> dict:
        """单命中统一出口：详情 + 行迹材料块 + 可选晋阶材料块。"""
        data = _char_full_data(character_service, char, match)
        data['trace_materials'] = _char_trace_materials_block(character_service, material_service, char)
        if with_ascension:
            data['ascension'] = _char_ascension_block(character_service, material_service, char)
        return {'status': 'success', 'message': None, 'data': data}

    index = character_service.by_id
    cn_index: dict[str, Character] = {}
    for char in index.values():
        cn_index.setdefault(char.cn, char)

    # list_all 全量模式
    if list_all:
        if rarity is None and path_cn is None and element_cn is None:
            return {'status': 'not_found',
                    'message': 'list_all=true 时需提供 rarity/path_cn/element_cn 至少一个过滤', 'data': None}
        picked = [c for c in index.values() if _filter(c)]
        picked.sort(key=lambda c: (-c.level, c.id))
        return {'status': 'success', 'message': None,
                'data': {'list': [_char_base_data(c, 'list_all') for c in picked],
                         'count': len(picked)}}

    text = query.strip()
    if not text:
        return {'status': 'not_found', 'message': '查询词为空', 'data': None}

    # 1. 纯数字 = avatar_id 精确反查
    if text.isdigit():
        hit = next((c for c in index.values() if c.avatar_id == int(text)), None)
        if hit is not None and _filter(hit):
            return _single_hit(hit, 'avatar_id')
        return {'status': 'not_found', 'message': f'数字 id {text} 查无角色', 'data': None}

    # 2. 英文代号精确 / 中文名精确
    hit = index.get(text) or cn_index.get(text)
    if hit is not None and _filter(hit):
        return _single_hit(hit, 'name_exact')

    # 3. 子串模糊（中文名/英文代号双向包含）
    candidates = [c for c in index.values()
                  if _filter(c) and (text in c.cn or c.cn in text
                                     or text in c.id or c.id in text)]
    if len(candidates) == 1:
        return _single_hit(candidates[0], 'fuzzy')
    if len(candidates) > 1:
        return {'status': 'ambiguous', 'message': f'「{text}」匹配到 {len(candidates)} 个角色，请用官方名精确查询',
                'data': {'candidates': sorted(c.cn for c in candidates)}}
    return {'status': 'not_found', 'message': f'「{text}」查无角色（可用名称子串模糊查询）', 'data': None}


def _cone_to_data(cone: LightConeDef, match: str) -> dict:
    """光锥定义 → 工具返回的 data dict(含特效文本与图标模板项目相对路径)。"""
    return {
        'name': cone.name,
        'rarity': cone.rarity,
        'path_id': cone.path_id,
        'path_cn': _PATH_ID_CN.get(cone.path_id, cone.path_id),
        'obtain': cone.obtain,
        'skill': cone.skill,
        'icon': (f'assets/template/light_cone_icon/{cone.id}/raw.webp'
                 if cone.id else None),
        'match': match,
    }


def _cone_ascension_block(light_cone_service: LightConeService, material_service: MaterialService,
                          cone: LightConeDef) -> dict | None:
    """光锥 → 晋阶材料 + 刷取副本反查 dict；BWIKI 上没有这把光锥的页面、
    或页面里没有晋阶表时返回 None。

    段名口径：「Y级」= 突破段，「X～Y级」= 经验段（稀薄以太计，界面按
    所持书籍折算显示）。dungeon_by_material / missions_by_material 与
    character_lookup 同口径（分类级反查 / 实例级具体关卡）。"""
    ascension = light_cone_service.get_ascension(cone.name)
    if ascension is None:
        return None
    dungeon_by_material: dict[str, list[str]] = {}
    missions_by_material: dict[str, list[dict[str, str]]] = {}
    extra_by_material: dict[str, list[str]] = {}
    for material in ascension.total:
        dungeons = material_service.find_dungeon_by_material(material)
        if dungeons:
            dungeon_by_material[material] = dungeons
        missions = material_service.find_missions_by_material(material)
        if missions:
            missions_by_material[material] = missions
        extra = material_service.extra_sources.get(material)
        if extra:
            extra_by_material[material] = list(extra)
    return {
        'stages': [{'name': s.name, 'materials': dict(s.materials)} for s in ascension.stages],
        'total': dict(ascension.total),
        'dungeon_by_material': dungeon_by_material,
        'missions_by_material': missions_by_material,
        'extra_sources_by_material': extra_by_material,
    }


def lookup_light_cone(
    light_cone_service: LightConeService,
    material_service: MaterialService,
    query: str,
    rarity: int | None = None,
    path_id: str | None = None,
    list_all: bool = False,
    with_ascension: bool = False,
) -> dict:
    """按名称查光锥定义（统一信封）。

    返回的信封与字段见 src/sr_od/backend/mcp/light_cone_tools.py 里 cone_lookup 的说明。
    """
    def _single_hit(cone: LightConeDef, match: str) -> dict:
        data = _cone_to_data(cone, match)
        if with_ascension:
            data['ascension'] = _cone_ascension_block(light_cone_service, material_service, cone)
        return {'status': 'success', 'message': None, 'data': data}

    # list_all 全量模式：按过滤条件列全量
    if list_all:
        if rarity is None and path_id is None:
            return {'status': 'not_found', 'message': 'list_all=true 时需提供 rarity 或 path_id 过滤', 'data': None}
        picked = [c for c in light_cone_service.light_cones
                  if (rarity is None or c.rarity == rarity)
                  and (path_id is None or c.path_id == path_id)]
        return {'status': 'success', 'message': None,
                'data': {'list': [_cone_to_data(c, 'list_all') for c in picked],
                         'count': len(picked)}}

    text = query.strip()
    if not text:
        return {'status': 'not_found', 'message': '查询词为空', 'data': None}

    def _filter(cone: LightConeDef) -> bool:
        return ((rarity is None or cone.rarity == rarity)
                and (path_id is None or cone.path_id == path_id))

    # 1. 名称精确
    hit = light_cone_service.resolve_light_cone(text)
    if hit is not None and _filter(hit):
        return _single_hit(hit, 'name_exact')

    # 2. 名称子串模糊（过滤条件内）
    candidates = [c for c in light_cone_service.light_cones
                  if _filter(c) and (text in c.name or c.name in text)]
    if len(candidates) == 1:
        return _single_hit(candidates[0], 'fuzzy')
    if len(candidates) > 1:
        return {'status': 'ambiguous', 'message': f'「{text}」匹配到 {len(candidates)} 把光锥，请用官方全名精确查询',
                'data': {'candidates': sorted(c.name for c in candidates)}}
    return {'status': 'not_found', 'message': f'「{text}」查无光锥（可用名称子串模糊查询）', 'data': None}


def char_base_skills(character_service: CharacterService, cw_name: str) -> tuple[CharBaseSkill, ...]:
    """货币战争角色在常规玩法里的技能原文，转给 ``cw_char_base_skills.get_char_base_skills``；
    取不到时返回空元组（那边打告警），入参与返回值的完整说明见它的 docstring。"""
    return get_char_base_skills(cw_name, character_service)
