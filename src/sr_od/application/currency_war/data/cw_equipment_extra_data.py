"""官方装备表里没有的装备,从哪里来。

生成器 ``gen_equip_registry.py`` 合成装备表时,这一类装备有两个来处,都在这个文件里定:

1. **BWIKI**(玩家编辑站 wiki.biligame.com/sr):``BWIKI_PULL_TYPES`` 里的类型,由生成器抓本季页面,
   类别、效果原文、基础属性都照页面写的落,来处记 ``bwiki:<页面名>``。BWIKI 不是官方数据,
   效果原文可能和游戏里有出入——条目带着来处,用的人自己判断。页面名和装备名对不上的,
   在 ``BWIKI_NAME_ALIASES`` 里改。它和官方表重名的装备不取(官方表优先,生成器遇到重名直接报错)。
2. **手工登记** ``EXTRA_EQUIPS``:BWIKI 上也没有条目、或者来源还没确认的装备。只写名字、类别和一行出处,
   效果留空——手工登记的条目没有可核对的原文。

登记条件见开发 skill 的 ``references/equipment-definition.md``。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExtraEquip:
    """手工登记的一件装备。"""

    name: str
    """装备名,写法和官方条目一致。"""
    category: str
    """类别。官方类别表里没有的类别(如骇客改件)只在这里和基础名称名录里出现。"""
    evidence: str
    """出处,一句话。"""


#: 从 BWIKI 取哪些类型的装备(官方装备表里没有的类型)。类型名写 BWIKI 页面「类型」一栏的原样;
#: 生成器只抓「类型」在这里、「实装版本」等于官方配置版本的页面。
#: 骇客改件:银狼LV.999 上场后出现的专属改件,官方装备表和官方类别表里都没有。数据拷贝仪、病毒防火墙、
#: 破解芯片在存档备战画面的装备栏里见过,其余六件实机没见过。
BWIKI_PULL_TYPES: tuple[str, ...] = ('骇客改件',)

#: BWIKI 页面名(去掉档位后缀) → 装备表里的名字。页面名里有图标文件名放不了的符号时才写。
BWIKI_NAME_ALIASES: dict[str, str] = {
    '管理员手⬛？！': '管理员手',  # 游戏里的名字没见过实物,先按去掉符号的写法(图标文件名也是它)
}

EXTRA_EQUIPS: tuple[ExtraEquip, ...] = (
    # 列车改件里的两件:开拓银轨 6 人档进开拓商店池的专属改件,官方装备表里的列车改件只有另外 4 件。
    # 这两件是不是装备还没确认(负责人判断可能是开拓羁绊里的组件),确认前照装备登记。
    ExtraEquip('超载能源模块', '列车改件', '实机:开拓商店卡面的名字行(样本 panel_slots_trainmod)'),
    ExtraEquip('进化改装模块', '列车改件', '官方攻略帖正文「列车改件换成进化改装模块」;图标按资料站同名条目对上'),
)
