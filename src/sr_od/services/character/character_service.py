from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.screen.template_loader import TemplateLoader
from one_dragon.utils.log_utils import log
from sr_od.services import wiki_parser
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
    from sr_od.services.wiki_client import WikiClient

#: 不在输出命途里、但按输出位对待的角色
_SPECIAL_ATTACK_CHARACTER_IDS: tuple[str, ...] = ('kafka', 'acheron')

_CHARACTERS_FILE = ('character', 'characters.json')

MIN_TRACE_COUNT = 8
"""行迹条数的下限：实装角色最少 18 条，少于它视为官方词条还没做完。"""

BWIKI_TITLE_OVERRIDES: dict[str, str] = {
    '开拓者·同谐': '开拓者•同谐',
    '开拓者·欢愉': '开拓者•欢愉',
    '仙舟三月七': '三月七•巡猎',
}
"""名单写法 → BWIKI 页面标题。部分 BWIKI 页面的标题与名单中文名的写法不一致（间隔号、
页面改名），标题对不上时 BWIKI 回 404，按没有行迹材料处理。"""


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


def _strip_separators(name: str) -> str:
    """去掉三种中点间隔号：官方词条标题「·」「•」混用，BWIKI 页面标题两种都出现。"""
    for separator in ('·', '•', '・'):
        name = name.replace(separator, '')
    return name


def _form_name(character: Character) -> str:
    """开拓者的形态名（中文名去掉结尾的「·男」「·女」）；常规角色就是中文名本身。"""
    if character.cn.endswith('·男') or character.cn.endswith('·女'):
        return character.cn[:-2]
    return character.cn


def _raise_if_unfinished(detail: dict) -> None:
    """官方词条还没做完的两条入口级判据：空壳、行迹模块带前瞻。成立就抛 WikiParseError。"""
    title = wiki_parser.detail_title(detail)
    if wiki_parser.detail_is_shell(detail):
        raise wiki_parser.WikiParseError(
            f'米游社官方 wiki 词条解析不了：词条「{title}」还没做完（官方 wiki 上是空壳），稍后再查'
        )
    if wiki_parser.trace_is_forward(detail):
        raise wiki_parser.WikiParseError(
            f'米游社官方 wiki 词条解析不了：词条「{title}」还没做完（官方 wiki 上还标着前瞻），稍后再查'
        )


def _module_missing_error(detail: dict, module_cn: str, component_id: str) -> wiki_parser.WikiParseError:
    """「官方词条里找不到某个模块或组件」的解析异常。"""
    return wiki_parser.WikiParseError(
        f'米游社官方 wiki 词条解析不了：词条「{wiki_parser.detail_title(detail)}」'
        f'里找不到「{module_cn}」模块或 {component_id} 组件'
    )


class CharacterService:
    """角色名单、养成详情查询与识别模板。

    名单与头像模板来自仓库文件；行迹、星魂、晋阶与行迹材料按需向米游社官方 wiki 与
    BWIKI 取数，两层缓存在取数客户端里。构造时不读文件、不发请求：名单与模板视图在
    第一次访问时才读。不传 wiki_client 时名单与模板照常能用，查养成详情的方法抛
    ValueError；template_loader 传 None 时模板视图不可用。
    """

    def __init__(
        self,
        template_loader: TemplateLoader | None = None,
        data_dir: Path | None = None,
        wiki_client: 'WikiClient | None' = None,
    ) -> None:
        self.template_loader: TemplateLoader | None = template_loader
        self.data_dir: Path | None = data_dir
        self.wiki_client: WikiClient | None = wiki_client
        """官方 wiki 取数客户端；None = 没传入，查养成详情的方法抛 ValueError。"""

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
                wiki_content_id=item.get('wiki_content_id', 0),
            )
            for item in items
        ]

    @cached_property
    def by_id(self) -> dict[str, Character]:
        """角色英文代号 → 角色。"""
        return {character.id: character for character in self.characters}

    @cached_property
    def by_avatar_id(self) -> dict[int, Character]:
        """角色数字编号 → 角色。"""
        return {character.avatar_id: character for character in self.characters}

    @cached_property
    def _form_characters(self) -> dict[str, list[Character]]:
        """去掉间隔号的开拓者形态名 → 该形态的全部角色（男女各一条，按数字编号升序）。"""
        index: dict[str, list[Character]] = {}
        for character in self.characters:
            form = _form_name(character)
            if form == character.cn:
                continue
            index.setdefault(_strip_separators(form), []).append(character)
        return {
            name: sorted(members, key=lambda item: item.avatar_id)
            for name, members in index.items()
        }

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

    def _require_wiki_client(self) -> 'WikiClient':
        if self.wiki_client is None:
            raise ValueError('查养成详情需要取数客户端：构造 CharacterService（或 LightConeService）时传入 wiki_client')
        return self.wiki_client

    def _forget_detail(self, character: Character) -> None:
        """解析失败的详情不留在缓存里：词条修好之后，下一次查询要能取到新数据。"""
        self._require_wiki_client().forget(f'detail_{character.wiki_content_id}')

    def _find_by_cn_name(self, character_cn: str) -> Character | None:
        """按中文名找角色，两步命中即停：名单中文名精确相等；再去掉间隔号对开拓者
        形态名（裸「开拓者」、子串等对不上的返回 None）。"""
        for character in self.characters:
            if character.cn == character_cn:
                return character
        members = self._form_characters.get(_strip_separators(character_cn))
        return members[0] if members else None

    def _fetch_checked_detail(self, character: Character) -> dict:
        """取官方详情并做两道核对：词条里的角色编号等于名单登记的数字编号；词条标题
        去掉间隔号后等于角色中文名（开拓者用形态名）。角色编号没法核对（官方词条里
        是空或「0」）时靠标题把关。对不上抛 ValueError。"""
        if character.wiki_content_id <= 0:
            raise ValueError(
                f'角色「{character.cn}」的名单里没有登记官方词条编号（wiki_content_id），查不了行迹、星魂和晋阶'
            )
        detail = self._require_wiki_client().get_character_detail(character.wiki_content_id)
        avatar_id = wiki_parser.detail_avatar_id(detail)
        title = wiki_parser.detail_title(detail)
        if avatar_id is not None and avatar_id != character.avatar_id:
            raise ValueError(
                f'角色「{character.cn}」的官方词条对不上：名单登记的词条编号是 {character.wiki_content_id}，'
                f'取到的词条里角色编号是 {avatar_id}。'
                f'请检查 assets/game_data/character/characters.json 里这个角色的 wiki_content_id'
            )
        if _strip_separators(title) != _strip_separators(_form_name(character)):
            if avatar_id is None:
                raise ValueError(
                    f'角色「{character.cn}」的官方词条对不上：名单登记的词条编号是 {character.wiki_content_id}，'
                    f'取到的词条标题是「{title}」，词条里没有可核对的角色编号。'
                    f'请检查 assets/game_data/character/characters.json 里这个角色的 wiki_content_id；'
                    f'编号没错，就是官方词条改了标题，要等一条龙更新后才能查询，请把这句话转给维护者'
                )
            log.warning(
                f'官方词条「{title}」的标题和名单里「{character.cn}」对不上（词条编号 {character.wiki_content_id}）。'
                f'角色编号核对过了，按取对了处理；名单登记错了或官方改了标题，都会出现这句话'
            )
        return detail

    def resolve_traces(self, avatar_id: int) -> tuple[CharacterTraceDef, ...]:
        """角色数字 id → 行迹定义（满级）。名单里没有这个编号返回空元组。
        词条没做完（空壳、前瞻、行迹少于 8 条）或解析不了时抛 WikiParseError，并删掉这条详情的缓存。"""
        character = self.by_avatar_id.get(avatar_id)
        if character is None:
            return ()
        try:
            detail = self._fetch_checked_detail(character)
            _raise_if_unfinished(detail)
            traces = wiki_parser.find_traces(detail)
            if traces is None:
                raise _module_missing_error(detail, '角色行迹', 'trace_graph')
            if len(traces) < MIN_TRACE_COUNT:
                raise wiki_parser.WikiParseError(
                    f'米游社官方 wiki 词条解析不了：词条「{wiki_parser.detail_title(detail)}」'
                    f'还没做完（行迹少于 {MIN_TRACE_COUNT} 条），稍后再查'
                )
        except wiki_parser.WikiParseError:
            self._forget_detail(character)
            raise
        return tuple(
            CharacterTraceDef(
                tag=trace['tag'],
                name=trace['name'],
                max_level=trace['max_level'],
                max_values=tuple(trace['max_values']),
                desc=trace['desc'],
            )
            for trace in traces
        )

    def resolve_eidolons(self, avatar_id: int) -> tuple[CharacterEidolonDef, ...]:
        """角色数字 id → 星魂定义（全部层）。名单里没有这个编号返回空元组。
        词条没做完（空壳、前瞻、星魂不是 6 层）或解析不了时抛 WikiParseError，并删掉这条详情的缓存。"""
        character = self.by_avatar_id.get(avatar_id)
        if character is None:
            return ()
        try:
            detail = self._fetch_checked_detail(character)
            _raise_if_unfinished(detail)
            eidolons = wiki_parser.find_eidolons(detail)
            if eidolons is None:
                raise _module_missing_error(detail, '角色星魂', 'character_rich')
            if [eidolon['pos'] for eidolon in eidolons] != [1, 2, 3, 4, 5, 6]:
                raise wiki_parser.WikiParseError(
                    f'米游社官方 wiki 词条解析不了：词条「{wiki_parser.detail_title(detail)}」'
                    f'还没做完（星魂不是 6 层），稍后再查'
                )
        except wiki_parser.WikiParseError:
            self._forget_detail(character)
            raise
        return tuple(CharacterEidolonDef(**eidolon) for eidolon in eidolons)

    def get_ascension(self, cn_name: str) -> CharacterAscension | None:
        """与 find_ascension 相同。"""
        return self.find_ascension(cn_name)

    def find_ascension(self, character_cn: str) -> CharacterAscension | None:
        """角色定义中文名 → 晋阶材料表。名单里没有这个角色返回 None；官方词条的
        晋阶数据里没有带材料的段时返回 None 并打一条告警。"""
        character = self._find_by_cn_name(character_cn)
        if character is None:
            return None
        detail = self._fetch_checked_detail(character)
        stages = wiki_parser.find_ascension(detail)
        if stages is None:
            log.warning(f'官方词条「{wiki_parser.detail_title(detail)}」的晋阶数据里没有带材料的段，晋阶按没有处理')
            return None
        return CharacterAscension(character.cn, [AscensionStage(name, mats) for name, mats in stages.items()])

    def find_trace_materials(self, character_cn: str) -> list[str] | None:
        """角色定义中文名 → 行迹材料名列表。名单里没有这个角色返回 None；BWIKI 上
        没有这一页、或页面里找不到「技能晋阶材料」的表时返回 None 并打一条告警。"""
        from sr_od.services.wiki_client import WikiPageNotFoundError

        character = self._find_by_cn_name(character_cn)
        if character is None:
            return None
        form = _form_name(character)
        title = BWIKI_TITLE_OVERRIDES.get(form, form)
        try:
            page = self._require_wiki_client().get_bwiki_page(title)
        except WikiPageNotFoundError:
            log.warning(
                f'BWIKI 上没有「{title}」这个页面，行迹材料按没有处理。'
                f'页面标题和名单里的中文名不一样时，在 character_service.py 的 BWIKI_TITLE_OVERRIDES 加一条'
            )
            return None
        materials = wiki_parser.parse_bwiki_trace_materials(page)
        if not materials:
            log.warning(f'BWIKI 页面「{title}」里找不到「技能晋阶材料」的表，行迹材料按没有处理')
            return None
        return materials

    @cached_property
    def avatar_templates(self) -> list['AvatarTemplate']:
        """角色头像模板库全量模板（默认衣装和皮肤）。"""
        from sr_od.services.character.character_templates import build_avatar_templates
        return build_avatar_templates(self._require_template_loader(), self.characters)

    def _require_template_loader(self) -> TemplateLoader:
        if self.template_loader is None:
            raise ValueError('角色头像模板视图需要模板加载器：构造 CharacterService 时传入 template_loader')
        return self.template_loader
