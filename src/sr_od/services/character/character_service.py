from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.screen.template_loader import TemplateLoader
from sr_od.services.character import character_def
from sr_od.services.character.character_def import (
    ATTACK_PATH_LIST,
    SUPPORT_PATH_LIST,
    SURVIVAL_PATH_LIST,
    AscensionStage,
    Character,
    CharacterAscension,
    CharacterCombatType,
    CharacterEidolonDef,
    CharacterPath,
    CharacterTechniqueType,
    CharacterTraceDef,
)
from sr_od.services.game_data_loader import load_game_data

if TYPE_CHECKING:
    from sr_od.services.character.character_templates import AvatarTemplate

#: 不在输出命途里、但按输出位对待的角色
_SPECIAL_ATTACK_CHARACTER_IDS: tuple[str, ...] = ('kafka', 'acheron')

_CHARACTERS_FILE = ('character', 'characters.json')
_ASCENSION_FILE = ('character', 'character_ascension.json')
_DETAILS_FILE = ('character', 'character_details.json')
_TRACE_MATERIALS_FILE = ('character', 'character_trace_materials.json')
_TRACE_LEVELUP_FILE = ('character', 'character_trace_levelup_costs.json')

# 晋阶表键内出现过的中点分隔符(官方 wiki 快照「·」「•」混用,如
# 「开拓者·毁灭」与「开拓者•欢愉」并存)
_ASCENSION_KEY_SEPARATORS: tuple[str, ...] = ('·', '•', '・')
_TRACE_MATERIAL_KEY_SEPARATORS: tuple[str, ...] = ('·', '•')


def _enum_constants() -> dict[str, object]:
    """character_def 里的枚举常量：常量名 → 对象。数据文件里写的是常量名，读取时靠这张表找回对象。"""
    enum_types = (CharacterPath, CharacterCombatType, CharacterTechniqueType)
    return {
        name: value
        for name, value in vars(character_def).items()
        if name.isupper() and isinstance(value, enum_types)
    }


_ENUM_CONSTANTS: dict[str, object] = _enum_constants()


def _resolve_enum(field_name: str, constant_name: object, character_name: object) -> object:
    """按常量名取回枚举对象。秘技类型里有两个常量的编号相同，代码按对象本身区分，所以只能按名字找。"""
    if not isinstance(constant_name, str) or constant_name not in _ENUM_CONSTANTS:
        raise ValueError(f'角色「{character_name}」的 {field_name} 写了不认识的常量名: {constant_name!r}')
    return _ENUM_CONSTANTS[constant_name]


class CharacterService:
    """角色域的数据与识别模板。

    数据视图来自 assets/game_data/character 下的五份文件；模板视图由盘上的角色头像模板和数据视图派生。
    构造时不读文件，每个视图在第一次访问时才读、构建后只读。template_loader 传 None 时模板视图不可用。
    """

    def __init__(self, template_loader: TemplateLoader | None = None, data_dir: Path | None = None) -> None:
        self.template_loader: TemplateLoader | None = template_loader
        self.data_dir: Path | None = data_dir

    @cached_property
    def characters(self) -> list[Character]:
        items = load_game_data(*_CHARACTERS_FILE, data_dir=self.data_dir)
        return [
            Character(
                id=item['id'],
                cn=item['cn'],
                path=_resolve_enum('path', item.get('path'), item.get('cn', item.get('id'))),
                combat_type=_resolve_enum('combat_type', item.get('combat_type'), item.get('cn', item.get('id'))),
                level=item['level'],
                technique_type=_resolve_enum('technique_type', item.get('technique_type'), item.get('cn', item.get('id'))),
                buff_lasting_seconds=item['buff_lasting_seconds'],
                avatar_id=item['avatar_id'],
            )
            for item in items
        ]

    @cached_property
    def by_id(self) -> dict[str, Character]:
        """角色英文代号 → 角色。"""
        return {character.id: character for character in self.characters}

    @cached_property
    def ascension_data(self) -> dict[str, dict[str, dict[str, int]]]:
        """角色中文名 → 段名 → 材料名 → 数量。"""
        return load_game_data(*_ASCENSION_FILE, data_dir=self.data_dir)

    @cached_property
    def _details_raw(self) -> list[dict]:
        return load_game_data(*_DETAILS_FILE, data_dir=self.data_dir)

    @cached_property
    def traces(self) -> dict[int, tuple[CharacterTraceDef, ...]]:
        """角色数字编号 → 行迹（满级）。"""
        return {
            item['avatar_id']: tuple(
                CharacterTraceDef(
                    tag=trace['tag'], name=trace['name'], max_level=trace['max_level'],
                    max_values=tuple(trace['max_values']), desc=trace['desc'],
                )
                for trace in item['traces']
            )
            for item in self._details_raw
        }

    @cached_property
    def eidolons(self) -> dict[int, tuple[CharacterEidolonDef, ...]]:
        """角色数字编号 → 星魂（全部层）。"""
        return {
            item['avatar_id']: tuple(CharacterEidolonDef(**eidolon) for eidolon in item['eidolons'])
            for item in self._details_raw
        }

    @cached_property
    def trace_materials(self) -> dict[str, list[str]]:
        """角色中文名 → 行迹材料名列表。"""
        return load_game_data(*_TRACE_MATERIALS_FILE, data_dir=self.data_dir)

    @cached_property
    def trace_levelup_costs(self) -> dict[str, dict[str, int]]:
        """段名（如「1→2」）→ 材料名 → 数量。"""
        return load_game_data(*_TRACE_LEVELUP_FILE, data_dir=self.data_dir)

    @cached_property
    def _normalized_ascension_key_index(self) -> dict[str, str]:
        """晋阶表：归一化键(去分隔符) → 原始表键。"""
        index: dict[str, str] = {}
        for name in self.ascension_data:
            normalized = name
            for sep in _ASCENSION_KEY_SEPARATORS:
                normalized = normalized.replace(sep, '')
            index[normalized] = name
        return index

    @cached_property
    def _normalized_trace_material_key_index(self) -> dict[str, str]:
        """行迹材料表：归一化键(去分隔符) → 原始表键。"""
        index: dict[str, str] = {}
        for name in self.trace_materials:
            normalized = name
            for sep in _TRACE_MATERIAL_KEY_SEPARATORS:
                normalized = normalized.replace(sep, '')
            index[normalized] = name
        return index

    def get_by_id(self, c_id: str) -> Character | None:
        for character in self.characters:
            if character.id == c_id:
                return character
        return None

    def is_attack_character(self, character_id: str) -> bool:
        """是否输出位角色:巡猎、毁灭、智识 命途,或其它命途的特殊角色。"""
        character = self.get_by_id(character_id)
        if character is None:
            return False
        if character.path in ATTACK_PATH_LIST:
            return True
        return character.id in _SPECIAL_ATTACK_CHARACTER_IDS

    def is_survival_character(self, character_id: str) -> bool:
        """是否生存位角色:存护、丰饶 命途。"""
        character = self.get_by_id(character_id)
        if character is None:
            return False
        return character.path in SURVIVAL_PATH_LIST

    def is_support_character(self, character_id: str) -> bool:
        """是否辅助位角色:同谐、虚无 命途。"""
        character = self.get_by_id(character_id)
        if character is None:
            return False
        return character.path in SUPPORT_PATH_LIST

    def get_ascension(self, cn_name: str) -> CharacterAscension | None:
        """角色中文名 → 晋阶材料表;表内无该角色返回 None。"""
        stages = self.ascension_data.get(cn_name)
        if stages is None:
            return None
        return CharacterAscension(cn_name, [AscensionStage(name, mats) for name, mats in stages.items()])

    def find_ascension(self, character_cn: str) -> CharacterAscension | None:
        """角色定义中文名 → 晋阶材料表；比 get_ascension 多一层归一化匹配。
        角色定义的中文名带性别后缀（如「开拓者·毁灭·男」），与晋阶表键（如「开拓者·毁灭」）不完全一致：归一化去分隔符后按前缀匹配——性别后缀不改变晋阶表（男/女同表），常规角色名精确等同。
        返回 None = 表内无该角色；裸「开拓者」不带命途也无法唯一定位，同返回 None，由调用方提示用全名。
        """
        if character_cn in self.ascension_data:
            return self.get_ascension(character_cn)
        normalized = character_cn
        for sep in _ASCENSION_KEY_SEPARATORS:
            normalized = normalized.replace(sep, '')
        hits = [key for key in self._normalized_ascension_key_index if normalized.startswith(key)]
        if len(hits) != 1:
            return None
        return self.get_ascension(self._normalized_ascension_key_index[hits[0]])

    def find_trace_materials(self, character_cn: str) -> list[str] | None:
        """角色定义中文名 → 行迹材料名列表;归一化去分隔符后按前缀匹配(同
        find_ascension 口径:性别后缀向后兼容,裸「开拓者」无法唯一定位
        返回 None 由调用方提示用全名)。表未收录返回 None。"""
        normalized = character_cn
        for sep in _TRACE_MATERIAL_KEY_SEPARATORS:
            normalized = normalized.replace(sep, '')
        index = self._normalized_trace_material_key_index
        hits = [key for key in index if normalized.startswith(key)]
        if len(hits) != 1:
            return None
        return list(self.trace_materials[index[hits[0]]])

    def total_trace_cost(self, from_level: int, to_level: int) -> dict[str, int]:
        """技能从 from_level 升到 to_level 的材料合计(半开区间,不含 from_level
        所在行,含 to_level 行;如 total_trace_cost(1, 8) = 1→2 至 7→8 各段之和)。"""
        result: dict[str, int] = {}
        for seg_name, mats in self.trace_levelup_costs.items():
            a = int(seg_name.split('→')[0])
            if from_level < a + 1 <= to_level:
                for name, amount in mats.items():
                    result[name] = result.get(name, 0) + amount
        return result

    def resolve_traces(self, avatar_id: int) -> tuple[CharacterTraceDef, ...]:
        """角色数字 id → 行迹定义（miss 返回空元组，不抛异常）。"""
        return self.traces.get(avatar_id, ())

    def resolve_eidolons(self, avatar_id: int) -> tuple[CharacterEidolonDef, ...]:
        """角色数字 id → 星魂定义（miss 返回空元组，不抛异常）。"""
        return self.eidolons.get(avatar_id, ())

    @cached_property
    def avatar_templates(self) -> list['AvatarTemplate']:
        """角色头像模板库全量模板（默认衣装和皮肤）。"""
        from sr_od.services.character.character_templates import build_avatar_templates
        return build_avatar_templates(self._require_template_loader(), self.characters)

    def _require_template_loader(self) -> TemplateLoader:
        if self.template_loader is None:
            raise ValueError('角色头像模板视图需要模板加载器：构造 CharacterService 时传入 template_loader')
        return self.template_loader
