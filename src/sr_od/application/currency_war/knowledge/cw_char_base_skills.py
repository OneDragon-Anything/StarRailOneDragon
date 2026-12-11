"""货币战争角色 → 常规玩法技能原文。
货币战争注册表的 ``skills`` 是「角色赋能」,加在角色本体技能上,不是角色的全部技能;站前台时照常用本体技能,
本体技能原文由官方词条的行迹解析而来,经 ``CharacterService`` 按需向米游社官方 wiki 取(角色服务要传入取数客户端)。
本模块只做对接不复制数据;官方词条随版本更新,对不上由测试报出,不在 import 期校验。
"""
from __future__ import annotations

from dataclasses import dataclass

from one_dragon.utils.log_utils import log
from sr_od.services import wiki_parser
from sr_od.services.character.character_def import Character
from sr_od.services.character.character_service import CharacterService

# 不收秘技(只在优势布局「战前动员」下战斗开始时触发)和属性加成(只是数值);
# 额外能力要收——它改动基础技能怎么结算,站前台的角色用得到。
_BASE_SKILL_TAGS: frozenset[str] = frozenset({
    '普攻', '战技', '终结技', '天赋', '欢愉技', '忆灵技', '忆灵天赋', '星神权能', '额外能力',
})

# 货币战争里一个名字、常规玩法里不止一个形态的,写死取哪个形态(值 = Character.id)。
# 依据是货币战争自己的角色赋能原文。
_FORM_OVERRIDES: dict[str, str] = {
    # 角色赋能写「行动时施放强化普攻……使前台单体成为【师父】」,【师父】是巡猎形态的机制
    '三月七': 'march7th_hunt',
    # 角色赋能写「「欢愉」命途队员欢愉度提高」,对应欢愉形态;男女两形态技能原文相同,取男
    '开拓者': 'caelum_elation',
}

# 货币战争专属、常规玩法里没有这个角色的:没有本体技能可给。
_NO_BASE_CHARS: frozenset[str] = frozenset({'帕姆王'})

# 角色名单里有他、官方 wiki 词条的行迹数据空缺的:登记在这里给不出;词条补齐后从本集合删掉。
_BASE_DATA_MISSING: frozenset[str] = frozenset()

# 间隔号在各数据源里写法不一(「丹恒·饮月」/「丹恒•饮月」),对名时去掉
_NAME_SEP_CHARS: str = '·•・'


def _normalize_name(name: str) -> str:
    """去掉间隔号和首尾空白,用来跨数据源对名。"""
    return name.translate({ord(c): None for c in _NAME_SEP_CHARS}).strip()


def _build_avatar_id_by_name(character_service: CharacterService) -> dict[str, int]:
    """常规角色的「归一化中文名 → 角色 avatarId」;同名多形态时取先出现的(另有写死的覆盖)。"""
    index: dict[str, int] = {}
    for char in character_service.characters:
        index.setdefault(_normalize_name(char.cn), char.avatar_id)
    return index


@dataclass(frozen=True)
class CharBaseSkill:
    """角色在常规玩法里的一条技能(官方 wiki 原文透传)。
    tag: 技能类型(普攻/战技/终结技/天赋,欢愉技/忆灵技这类命途专属技能,或额外能力);
    name: 技能名,官方没给名字的为空字符串;desc: 效果原文,带【低级/满级】数值梯度,未清洗。
    """

    tag: str
    name: str
    desc: str


def chars_declared_without_base_skills() -> frozenset[str]:
    """登记过的、给不出本体技能的货币战争角色名(常规玩法里没有的 + 官方数据缺的)。"""
    return _NO_BASE_CHARS | _BASE_DATA_MISSING


def get_char_base_skills(cw_name: str, character_service: CharacterService) -> tuple[CharBaseSkill, ...]:
    """取货币战争角色在常规玩法里的技能(官方顺序)。
    给不出的(见 chars_declared_without_base_skills)返回空元组;取行迹失败的(官方词条没做完、
    接口不通、名单没登记对词条编号、没传取数客户端)也返回空元组并打一条告警,不让这一块
    的失败连累费用、羁绊、角色赋能这些仓库里就有的信息。"""
    if cw_name in _NO_BASE_CHARS or cw_name in _BASE_DATA_MISSING:
        return ()
    if cw_name in _FORM_OVERRIDES:
        override = _FORM_OVERRIDES[cw_name]
        char: Character | None = next((c for c in character_service.characters if c.id == override), None)
        avatar_id = char.avatar_id if char is not None else None
    else:
        avatar_id = _build_avatar_id_by_name(character_service).get(_normalize_name(cw_name))
    if avatar_id is None:
        return ()
    from sr_od.services.wiki_client import WikiRequestError, WikiStructureError

    try:
        traces = character_service.resolve_traces(avatar_id)
    except (WikiRequestError, WikiStructureError, wiki_parser.WikiParseError, ValueError) as e:
        log.warning(f'取角色「{cw_name}」的常规技能失败，本次给空列表：{e}')
        return ()
    return tuple(
        CharBaseSkill(tag=t.tag.strip(), name=t.name, desc=t.desc)
        for t in traces
        if t.tag.strip() in _BASE_SKILL_TAGS and t.desc
    )


__all__ = ['CharBaseSkill', 'chars_declared_without_base_skills', 'get_char_base_skills']
