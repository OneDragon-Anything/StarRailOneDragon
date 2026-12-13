from dataclasses import dataclass


class CharacterPath:

    def __init__(self, id: str, cn: str):
        """
        角色命途
        :param id: 唯一标识
        :param cn: 中文名称
        """

        self.id: str = id
        """命途唯一标识"""
        self.cn: str = cn
        """命途中文名称"""


CHARACTER_PATH_DESTRUCTION = CharacterPath(id='destruction', cn='毁灭')
CHARACTER_PATH_PRESERVATION = CharacterPath(id='preservation', cn='存护')
CHARACTER_PATH_HUNT = CharacterPath(id='hunt', cn='巡猎')
CHARACTER_PATH_ABUNDANCE = CharacterPath(id='abundance', cn='丰饶')
CHARACTER_PATH_NIHILITY = CharacterPath(id='nihility', cn='虚无')
CHARACTER_PATH_ERUDITION = CharacterPath(id='erudition', cn='智识')
CHARACTER_PATH_HARMONY = CharacterPath(id='harmony', cn='同谐')
CHARACTER_PATH_REMEMBRANCE = CharacterPath(id='remembrance', cn='记忆')
CHARACTER_PATH_ELATION = CharacterPath(id='elation', cn='欢愉')

CHARACTER_PATH_LIST: list[CharacterPath] = [
    CHARACTER_PATH_DESTRUCTION,
    CHARACTER_PATH_PRESERVATION,
    CHARACTER_PATH_HUNT,
    CHARACTER_PATH_ABUNDANCE,
    CHARACTER_PATH_NIHILITY,
    CHARACTER_PATH_ERUDITION,
    CHARACTER_PATH_HARMONY,
    CHARACTER_PATH_REMEMBRANCE,
    CHARACTER_PATH_ELATION,
]

ATTACK_PATH_LIST: list[CharacterPath] = [CHARACTER_PATH_DESTRUCTION, CHARACTER_PATH_HUNT, CHARACTER_PATH_ERUDITION,
                                         CHARACTER_PATH_REMEMBRANCE, CHARACTER_PATH_ELATION]
"""输出命途"""

SURVIVAL_PATH_LIST: list[CharacterPath] = [CHARACTER_PATH_PRESERVATION, CHARACTER_PATH_ABUNDANCE]
"""生存命途"""

SUPPORT_PATH_LIST: list[CharacterPath] = [CHARACTER_PATH_NIHILITY, CHARACTER_PATH_HARMONY]
"""辅助命途"""


class CharacterCombatType:

    def __init__(self, id: str, cn: str):
        """
        角色属性
        :param id: 唯一标识
        :param cn: 中文名称
        """

        self.id: str = id
        """属性唯一标识"""
        self.cn: str = cn
        """属性中文名称"""

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other) -> bool:
        return self.id == other.id


QUANTUM = CharacterCombatType(id='quantum', cn='量子')
PHYSICAL = CharacterCombatType(id='physical', cn='物理')
IMAGINARY = CharacterCombatType(id='imaginary', cn='虚数')
FIRE = CharacterCombatType(id='fire', cn='火')
LIGHTNING = CharacterCombatType(id='lightning', cn='雷')
ICE = CharacterCombatType(id='ice', cn='冰')
WIND = CharacterCombatType(id='wind', cn='风')

CHARACTER_COMBAT_TYPE_LIST = [
    QUANTUM,
    PHYSICAL,
    IMAGINARY,
    FIRE,
    LIGHTNING,
    ICE,
    WIND,
]


class CharacterTechniqueType:

    def __init__(self, id: str, remark: str):
        """
        角色秘技类型
        :param id: 唯一标识
        :param remark: 备注
        """

        self.id: str = id
        """唯一标识"""
        self.remark: str = remark
        """备注"""


TECHNIQUE_BUFF = CharacterTechniqueType(id='buff', remark='BUFF类')
TECHNIQUE_AREA = CharacterTechniqueType(id='buff_area', remark='领域')
TECHNIQUE_BUFF_ATTACK = CharacterTechniqueType(id='buff_attack', remark='需攻击触发BUFF类')
TECHNIQUE_ATTACK = CharacterTechniqueType(id='attack', remark='攻击类')
TECHNIQUE_BUFF_ATTACK_DISAPPEAR = CharacterTechniqueType(id='buff_attack', remark='需攻击触发BUFF类 攻击后消失')


class Character:

    def __init__(self, id: str, cn: str, path: CharacterPath, combat_type: CharacterCombatType, level: int, technique_type: CharacterTechniqueType,
                 buff_lasting_seconds: float = 20, avatar_id: int = 0, wiki_content_id: int = 0):
        """角色。id: 角色唯一标识;cn: 角色中文名称;path: 命途;combat_type: 属性。"""

        self.id: str = id
        """角色唯一标识"""
        self.cn: str = cn
        """角色中文名称"""
        self.path: CharacterPath = path
        """命途"""
        self.combat_type: CharacterCombatType = combat_type
        """属性"""
        self.level: int = level
        """星级"""
        self.technique_type: CharacterTechniqueType = technique_type
        """秘技类型"""
        self.buff_lasting_seconds: float = buff_lasting_seconds  # BUFF持续时间
        self.avatar_id: int = avatar_id
        """游戏内部角色数字 id（米游社官方 wiki 详情 `data.content.rpg_new_tmp_content.base.userInfo.avatarId`；录入时人工从词条抄录）"""
        self.wiki_content_id: int = wiki_content_id
        """官方 wiki 词条编号;0 = 没登记"""

    def __lt__(self, other):
        return self.level > other.level \
            or (self.level == other.level and self.id < other.id)

    def __eq__(self, other):
        return self.level == other.level and self.id == other.id

    def __gt__(self, other):
        return self.level > other.level or (self.level == other.level and self.id < other.id)


class AscensionStage:
    """单次晋阶(一段)的材料需求。"""

    def __init__(self, name: str, materials: dict[str, int]):
        self.name: str = name
        """段名,与游戏内晋阶界面一致(如「30级晋阶」)"""
        self.materials: dict[str, int] = materials
        """该段材料需求 {材料名: 数量}"""

    def __repr__(self) -> str:
        return f'AscensionStage({self.name!r}, {self.materials!r})'


class CharacterAscension:
    """一名角色的完整晋阶材料表。"""

    def __init__(self, cn_name: str, stages: list[AscensionStage]):
        self.cn_name: str = cn_name
        """角色中文名"""
        self.stages: list[AscensionStage] = stages
        """晋阶段列表(按游戏内顺序,「20级晋阶」在前)"""

    @property
    def total(self) -> dict[str, int]:
        """满晋阶总量(各段合并)——判材料缺口用"""
        result: dict[str, int] = {}
        for stage in self.stages:
            for name, amount in stage.materials.items():
                result[name] = result.get(name, 0) + amount
        return result

    def total_to(self, stage_name: str) -> dict[str, int]:
        """升到指定段(含)的累计材料。

        :param stage_name: 目标段名(如「70级晋阶」);段名不存在 = 返回全量
        """
        result: dict[str, int] = {}
        for stage in self.stages:
            for name, amount in stage.materials.items():
                result[name] = result.get(name, 0) + amount
            if stage.name == stage_name:
                break
        return result


@dataclass(frozen=True)
class CharacterTraceDef:
    """行迹节点（满级口径）。tag: 官方词条里的行迹类别，原文透传（普攻/战技/终结技/天赋/秘技/额外能力/属性加成/
    欢愉技/忆灵技/忆灵天赋/星神权能；官方词条没按类别填时原样保留，可能为空或别的文字，
    有的开拓者词条里是技能名）；name: 行迹名；max_level: 满级等级文本（如「等级12」）；
    max_values: 满级行数值（tableData 末行，顺序对齐
    headers 数值列）；desc: 效果描述（官方原文剥 HTML 透传，含【】梯度标记）。
    """

    tag: str
    name: str
    max_level: str
    max_values: tuple[str, ...]
    desc: str


@dataclass(frozen=True)
class CharacterEidolonDef:
    """星魂层（官方原文透传）。pos: 星魂序号 1-6（坐标系：星魂第 N 层，恒稳）；name: 星魂名；
    desc: 效果描述（官方原文剥 HTML 透传）。
    """

    pos: int
    name: str
    desc: str
