from dataclasses import dataclass


@dataclass(frozen=True)
class LightConeDef:
    """光锥定义（官方 wiki 快照固化）。

    Attributes:
        id: 英文代号 = 官方英文名归一化；国际版 HoYoWiki 未同步时为空串，
            补齐前勿以 id 寻址（规则见 sr-od-dev-cone-data skill 附录）.
        name: 官方光锥全名（社区简称不入表；基准：「于夜色中」/「银河铁道之夜」）。
        rarity: 星级 3/4/5。
        path_id: 命途 id（对齐 ``sr_od.services.character.character_def`` 里九个命途常量的 id 风格：
            destruction/preservation/hunt/abundance/nihility/erudition/
            harmony/remembrance/elation）。
        obtain: 获取途径（官方 wiki 原文，去掉了网页标记；如卡池/商店渠道；纯展示）。
        skill: 光锥特效文本（官方 wiki 原文，去掉了网页标记；含五档叠影梯度的【】数值
            标记不清洗——展示原样；S1-S5 数值即括号序列自左至右）。【】里不全是
            叠影数值：也会包效果里提到的名字（如【淘气值】【攻陷】），原样展示。
    """

    id: str
    name: str
    rarity: int
    path_id: str
    obtain: str = ''
    skill: str = ''


class LightConeStage:
    """单次晋阶(一段)的材料需求。"""

    def __init__(self, name: str, materials: dict[str, int]):
        self.name: str = name
        """段名(BWIKI 口径:「30级」=突破段,「20～30级」=经验段)"""
        self.materials: dict[str, int] = materials
        """该段材料需求 {材料名: 数量}"""


class LightConeAscension:
    """一把光锥的完整晋阶材料表(含经验段与突破段)。"""

    def __init__(self, cn_name: str, stages: list[LightConeStage]):
        self.cn_name: str = cn_name
        """光锥中文名"""
        self.stages: list[LightConeStage] = stages
        """段列表(按游戏内顺序)"""

    @property
    def total(self) -> dict[str, int]:
        """满晋阶总量(各段合并)——判材料缺口用"""
        result: dict[str, int] = {}
        for stage in self.stages:
            for name, amount in stage.materials.items():
                result[name] = result.get(name, 0) + amount
        return result

    def total_between(self, stage_names: list[str]) -> dict[str, int]:
        """指定段名集合的累计材料(段名与 stages[].name 精确匹配)。"""
        result: dict[str, int] = {}
        for stage in self.stages:
            if stage.name in stage_names:
                for name, amount in stage.materials.items():
                    result[name] = result.get(name, 0) + amount
        return result
