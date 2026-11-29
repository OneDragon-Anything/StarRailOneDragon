"""装备标识名录:靠图标就能认出来的一类装备。规范 = 开发 skill 的 ``references/equipment-definition.md``。

标识只说「这件装备靠图标认得出是哪一族、哪一种变体」,不带穿戴限制——谁能穿只住
``cw_equipment_wear_rules_data``,两件事分开,用的时候可以只要其中一个。
本文件手工维护,不是生成器产物;注册表每条装备的 ``tags`` 由 ``gen_equip_registry.py`` 按
``CATEGORY_TAGS`` / ``ITEM_TAGS`` 填。

种类两种:

- 一族(``EQUIP_TAG_FAMILY``):一整类装备,图标上有共同的样子。生成器按类别把它填进注册表条目的 ``tags``。
- 变体(``EQUIP_TAG_VARIANT``):和别的装备共用同一张图标,靠图标右下角的角标区分。同一件装备可带可不带,
  是画面上的状态,不填进注册表;读画面时认出角标才带上。
"""
from __future__ import annotations

from dataclasses import dataclass

from sr_od.application.currency_war.data.cw_equipment_data import EQUIPMENTS

EQUIP_TAG_FAMILY: str = 'family'
EQUIP_TAG_VARIANT: str = 'variant'


@dataclass(frozen=True)
class EquipTag:
    """一个装备标识。"""

    name: str
    """标识名,用游戏里的叫法。"""
    kind: str
    """``EQUIP_TAG_FAMILY`` = 一族(按类别整类);``EQUIP_TAG_VARIANT`` = 变体(按角标)。"""
    badge: str = ''
    """图标右下角标出它的角标名(= 识别层报的角标名,角标图在 ``assets/template/cw_equip_corner/``);图标上没有角标 = 空。"""
    how: str = ''
    """图标上怎么认出来(一句话,给人看)。"""


#: 标识名录。名字、种类、角标名只在这里写;哪些装备带,一族看 ``CATEGORY_TAGS`` / ``ITEM_TAGS``,
#: 变体看角标。每个标识在图标上都要和别的分得开,否则不立。
EQUIP_TAGS: dict[str, EquipTag] = {
    '简易装备': EquipTag('简易装备', EQUIP_TAG_FAMILY, how='单个物件,没有底图'),
    '进阶装备': EquipTag('进阶装备', EQUIP_TAG_FAMILY, how='整块彩底'),
    '特权装备': EquipTag('特权装备', EQUIP_TAG_FAMILY, how='图标同进阶装备,右下角一个白色的勾(认角标的代码还没接入)'),
    '星徽': EquipTag('星徽', EQUIP_TAG_FAMILY, how='同一个金色方框,中间一个圆环,环里白色图案'),
    '餐品改件': EquipTag('餐品改件', EQUIP_TAG_FAMILY, how='食物图案,底色斜着分成两色'),
    '列车专件': EquipTag('列车专件', EQUIP_TAG_FAMILY, badge='三瓣形', how='没有统一图案,靠这一族的全部图标'),
    '宝钻': EquipTag('宝钻', EQUIP_TAG_FAMILY, how='只有一件'),
    '固有装备': EquipTag('固有装备', EQUIP_TAG_FAMILY, how='只有一件'),
    '骇客改件': EquipTag('骇客改件', EQUIP_TAG_FAMILY, badge='月牙', how='紫色像素方块底'),
    '阿哈装备': EquipTag('阿哈装备', EQUIP_TAG_VARIANT, badge='欢愉', how='图标同某件普通装备,外框粉色'),
    '剧本装备': EquipTag('剧本装备', EQUIP_TAG_VARIANT, badge='星核猎手', how='图标同原来的进阶装备'),
}

#: 装备类别 → 这一类的装备都带的标识(生成器据此填注册表条目的 ``tags``)。
#: 「列车改件」这一族的标识叫「列车专件」;「骇客改件」不在官方类别表里,类别来自表外装备清单。
CATEGORY_TAGS: dict[str, tuple[str, ...]] = {
    '简易装备': ('简易装备',),
    '进阶装备': ('进阶装备',),
    '特权装备': ('特权装备',),
    '星徽': ('星徽',),
    '餐品改件': ('餐品改件',),
    '列车改件': ('列车专件',),
    '宝钻': ('宝钻',),
    '固有装备': ('固有装备',),
    '骇客改件': ('骇客改件',),
}

#: 单件装备 → 它带的标识(类别规则管不到的才写在这里)。现在没有这样的装备。
ITEM_TAGS: dict[str, tuple[str, ...]] = {}


def tag_of_badge(badge: str) -> EquipTag | None:
    """角标名 → 它标出的标识。

    没认出角标(空字符串),或者这个角标不标任何标识(名录里没有标识登记这个角标名)→ ``None``。
    """
    if not badge:
        return None
    for tag in EQUIP_TAGS.values():
        if tag.badge == badge:
            return tag
    return None


def tags_of(name: str, badge: str = '') -> list[str]:
    """一件装备带的标识,按先后去重。

    :param name: 注册表里的装备名;认不出名字传空字符串。
    :param badge: 识别层认出的角标名;没认出传空字符串。
    :return: 注册表条目的 ``tags``,加上认出的角标标出的标识。名字和角标都没有 → 空列表。
    """
    out: list[str] = []
    eq = EQUIPMENTS.get(name) if name else None
    if eq is not None:
        out.extend(eq.tags)
    tag = tag_of_badge(badge)
    if tag is not None and tag.name not in out:
        out.append(tag.name)
    return out
