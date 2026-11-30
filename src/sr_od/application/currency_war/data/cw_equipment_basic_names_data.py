"""装备的基础名称:看图标就能叫出来的名字。规范 = 开发 skill 的 ``references/equipment-definition.md``。

基础名称只有两种:

- **类别**(``BASIC_NAME_CATEGORY``):这件装备是哪一类,由它是什么装备决定,写在装备定义的 ``basic_names`` 里。
  本文件按「类别 → 基础名称」的对应给出生成器要填的值。
- **形态**(``BASIC_NAME_FORM``):画面上这一件是什么状态,由图标右下角的角标决定。同一件装备可能是普通形态,
  也可能带角标,所以形态不写进装备定义,读画面时认出角标才带上。

基础名称只说「看图能叫它什么」,不带穿戴限制——谁能穿只住 ``cw_equipment_wear_rules_data``,两件事分开,
用的时候可以只要其中一个(比如开拓商店只认「这张卡是不是列车改件」,不用知道谁能穿)。
本文件手工维护,不是生成器产物。
"""
from __future__ import annotations

from dataclasses import dataclass

from sr_od.application.currency_war.data.cw_equipment_data import EQUIPMENTS

BASIC_NAME_CATEGORY: str = 'category'
BASIC_NAME_FORM: str = 'form'


@dataclass(frozen=True)
class EquipBasicName:
    """一个基础名称(名录里的一条)。"""

    name: str
    """基础名称。类别就是游戏里的类别名;形态用游戏里的叫法。"""
    kind: str
    """``BASIC_NAME_CATEGORY`` = 类别;``BASIC_NAME_FORM`` = 形态。"""
    badge: str = ''
    """图标右下角标出它的角标名(= 识别层报的角标名,角标图在 ``assets/template/cw_equip_corner/``);图标上没有角标 = 空。"""
    how: str = ''
    """图标上怎么认出来(一句话,给人看)。"""


#: 基础名称名录。名字、种类、角标名只在这里写;哪些装备带,类别看 ``CATEGORY_BASIC_NAMES`` / ``ITEM_BASIC_NAMES``,
#: 形态看角标。每个基础名称在图标上都要和别的分得开,否则不立。
#: 类别名给代码用的常量写法在 ``cw_equipment_categories``(一个类别一个 ``CAT_*``),和这里同名,两处对不上时测试会红。
EQUIP_BASIC_NAMES: dict[str, EquipBasicName] = {
    '简易装备': EquipBasicName('简易装备', BASIC_NAME_CATEGORY, how='单个物件，没有底图'),
    '进阶装备': EquipBasicName('进阶装备', BASIC_NAME_CATEGORY, how='整块彩底'),
    '特权装备': EquipBasicName('特权装备', BASIC_NAME_CATEGORY, badge='白勾', how='图标和同名进阶装备是同一张图（官方数据里两条的图标地址相同），右下角压一个白色的勾'),
    '星徽': EquipBasicName('星徽', BASIC_NAME_CATEGORY, how='同一个金色方框，中间一个圆环，环里白色图案'),
    '餐品改件': EquipBasicName('餐品改件', BASIC_NAME_CATEGORY, how='食物图案，底色斜着分成两色'),
    '列车改件': EquipBasicName('列车改件', BASIC_NAME_CATEGORY, badge='三瓣形', how='没有统一图案，靠这一类的全部图标'),
    '宝钻': EquipBasicName('宝钻', BASIC_NAME_CATEGORY, how='只有一件'),
    '固有装备': EquipBasicName('固有装备', BASIC_NAME_CATEGORY, how='只有一件'),
    '骇客改件': EquipBasicName('骇客改件', BASIC_NAME_CATEGORY, badge='月牙', how='紫色像素方块底'),
    '钻石': EquipBasicName('钻石', BASIC_NAME_CATEGORY, how='单个宝石，没有底图'),
    '?': EquipBasicName('?', BASIC_NAME_CATEGORY, how='只有一件（垃圾袋）；类别名是官方数据里填的「?」'),
    '阿哈装备': EquipBasicName('阿哈装备', BASIC_NAME_FORM, badge='欢愉', how='图标同某件普通装备，外框粉色'),
    '剧本装备': EquipBasicName('剧本装备', BASIC_NAME_FORM, badge='星核猎手', how='图标同原来的进阶装备'),
}

#: 装备类别 → 这一类装备的基础名称(生成器据此填装备定义的 ``basic_names``)。
#: 「骇客改件」不在官方类别表里,类别来自表外装备清单,这个名字是负责人定的(规范 §3.4:官方没有的类别名由负责人定,
#: 不照来源抄);「?」是垃圾袋的类别名(官方数据原样)。
CATEGORY_BASIC_NAMES: dict[str, tuple[str, ...]] = {
    '简易装备': ('简易装备',),
    '进阶装备': ('进阶装备',),
    '特权装备': ('特权装备',),
    '星徽': ('星徽',),
    '餐品改件': ('餐品改件',),
    '列车改件': ('列车改件',),
    '宝钻': ('宝钻',),
    '固有装备': ('固有装备',),
    '骇客改件': ('骇客改件',),
    '钻石': ('钻石',),
    '?': ('?',),
}

#: 单件装备 → 它的基础名称(类别规则给不了的才写在这里)。现在没有这样的装备。
ITEM_BASIC_NAMES: dict[str, tuple[str, ...]] = {}


def basic_name_of_badge(badge: str) -> EquipBasicName | None:
    """角标名 → 它标出的基础名称。

    没认出角标(空字符串),或者这个角标不标任何基础名称(名录里没有条目登记这个角标名)→ ``None``。
    """
    if not badge:
        return None
    for basic_name in EQUIP_BASIC_NAMES.values():
        if basic_name.badge == badge:
            return basic_name
    return None


def basic_names_of(name: str, badge: str = '') -> list[str]:
    """一件装备带的基础名称,按先后去重。

    :param name: 注册表里的装备名;认不出名字传空字符串。
    :param badge: 识别层认出的角标名;没认出传空字符串。
    :return: 装备定义里的 ``basic_names``,加上认出的角标标出的基础名称。名字和角标都没有 → 空列表。
    """
    out: list[str] = []
    eq = EQUIPMENTS.get(name) if name else None
    if eq is not None:
        out.extend(eq.basic_names)
    basic_name = basic_name_of_badge(badge)
    if basic_name is not None and basic_name.name not in out:
        out.append(basic_name.name)
    return out
