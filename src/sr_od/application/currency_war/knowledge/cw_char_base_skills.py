"""货币战争角色 → 常规玩法技能原文。

货币战争角色的 ``skills``(``cw_chars`` 注册表)是「角色赋能」。官方口径是「使角色本体
技能得到强化,或者获得全新的战斗技能」——它加在角色本体技能上,不是角色的全部技能。
角色站前台时照常用本体技能(普攻 / 战技 / 终结技 / 天赋,加会改动这些技能的额外能力),本体技能的原文住
``sr_character_details.CHARACTER_TRACES``(官方 wiki 镜像,按角色数字 id 索引)。

本模块只做对接,不复制数据:货币战争角色名 → 常规角色 → 行迹里的技能条。零 IO、零状态;
两个数据源各自随版本更新(常规角色走角色数据管道,货币战争角色走赛季适配),新角色
对不上由测试报出,不在 import 期校验。
"""
from __future__ import annotations

from dataclasses import dataclass

from sr_od.config.character_const import CHARACTER_LIST, Character
from sr_od.mys.sr_character_details import CHARACTER_TRACES

# 行迹类型里收的:四个基础技能,命途专属技能(欢愉命途的欢愉技、记忆命途的忆灵技与
# 忆灵天赋、星神★阿哈的星神权能),和额外能力。额外能力会改动基础技能怎么结算(例:
# 卡芙卡的「折磨」让终结技结算敌人身上所有持续伤害,不只触电),站前台的角色用得到。
# 不收的:秘技只在优势布局「战前动员」下于战斗开始时触发;属性加成只是数值。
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

# 常规角色表里有他、官方 wiki 词条的行迹数据空缺的:登记在这里给不出;词条补齐并重跑
# 角色数据管道后从本集合删掉。当前没有登记角色。
_BASE_DATA_MISSING: frozenset[str] = frozenset()

# 间隔号在各数据源里写法不一(「丹恒·饮月」/「丹恒•饮月」),对名时去掉
_NAME_SEP_CHARS: str = '·•・'


def _normalize_name(name: str) -> str:
    """去掉间隔号和首尾空白,用来跨数据源对名。"""
    return name.translate({ord(c): None for c in _NAME_SEP_CHARS}).strip()


def _build_avatar_id_by_name() -> dict[str, int]:
    """常规角色的「归一化中文名 → 角色 avatarId」;同名多形态时取先出现的(另有写死的覆盖)。"""
    index: dict[str, int] = {}
    for char in CHARACTER_LIST:
        index.setdefault(_normalize_name(char.cn), char.avatar_id)
    return index


_AVATAR_ID_BY_NAME: dict[str, int] = _build_avatar_id_by_name()


@dataclass(frozen=True)
class CharBaseSkill:
    """角色在常规玩法里的一条技能(官方 wiki 原文透传)。

    Attributes:
        tag: 技能类型(普攻/战技/终结技/天赋,欢愉技/忆灵技这类命途专属技能,或额外能力)。
        name: 技能名;官方没给名字的为空字符串。
        desc: 效果原文;带【低级/满级】数值梯度,未清洗。
    """

    tag: str
    name: str
    desc: str


def chars_declared_without_base_skills() -> frozenset[str]:
    """登记过的、给不出本体技能的货币战争角色名(常规玩法里没有的 + 官方数据缺的)。"""
    return _NO_BASE_CHARS | _BASE_DATA_MISSING


def get_char_base_skills(cw_name: str) -> tuple[CharBaseSkill, ...]:
    """取货币战争角色在常规玩法里的技能(官方顺序);给不出的(见 chars_declared_without_base_skills)返回空元组。"""
    if cw_name in _NO_BASE_CHARS or cw_name in _BASE_DATA_MISSING:
        return ()
    if cw_name in _FORM_OVERRIDES:
        override = _FORM_OVERRIDES[cw_name]
        char: Character | None = next((c for c in CHARACTER_LIST if c.id == override), None)
        avatar_id = char.avatar_id if char is not None else None
    else:
        avatar_id = _AVATAR_ID_BY_NAME.get(_normalize_name(cw_name))
    if avatar_id is None:
        return ()
    return tuple(
        CharBaseSkill(tag=t.tag.strip(), name=t.name, desc=t.desc)
        for t in CHARACTER_TRACES.get(avatar_id, ())
        if t.tag.strip() in _BASE_SKILL_TAGS and t.desc
    )


__all__ = ['CharBaseSkill', 'chars_declared_without_base_skills', 'get_char_base_skills']
