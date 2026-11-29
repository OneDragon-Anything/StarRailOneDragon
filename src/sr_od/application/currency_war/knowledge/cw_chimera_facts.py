"""奇美拉名字事实表(知识层;奇兽花园选择面板的候选分类用)。

游戏机制(玩家 skill 机制篇「奇兽花园」):招聘面板的候选分三类——角色专属奇美拉(与【奇兽花园】角色绑定,
持有后再选同名 = 二合一升星)、经济型奇美拉、道具候选(选了只进右上道具行)。一条龙不使用道具,道具候选
对 bot 是死值;经济型是真收益;角色专属的升星收益最高。

本表只存两个布尔,按名字**精确**查表:``exclusive`` = 角色专属,``economic`` = 经济型;两键都不中的名字
(含道具候选)按「其余非经济型」档处理以外的道具候选由 ``chimera_pick`` 按名字另判。名字正名以横幅识别线
``obs/cw_chimera_banner_obs.py::_AVATAR_NAMES`` 为准(写游戏内真名),它改名时本表跟着核。

依赖方向:零 import(纯事实常量),不 import 任何决策符号。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ChimeraFacts:
    """一个奇美拉的两个分类布尔。"""

    #: 角色专属奇美拉(与【奇兽花园】角色绑定,可二合一升星)。
    exclusive: bool = False
    #: 经济型奇美拉(效果是产金币)。
    economic: bool = False


#: 角色专属 7 种 / 经济型 3 种(名字 = 画面上的写法)。
CHIMERA_FACTS: dict[str, ChimeraFacts] = {
    '努努斯': ChimeraFacts(exclusive=True),
    '胶糖卷': ChimeraFacts(exclusive=True),
    '咕噜鱼儿': ChimeraFacts(exclusive=True),
    '蜜果羹': ChimeraFacts(exclusive=True),
    '猫咪神偷': ChimeraFacts(exclusive=True),
    '燕麦粥': ChimeraFacts(exclusive=True),
    '车厘比斯': ChimeraFacts(exclusive=True),
    '画饼王': ChimeraFacts(economic=True),
    '工作狂': ChimeraFacts(economic=True),
    '金币': ChimeraFacts(economic=True),
}

#: 道具候选(选了只进右上道具行):招聘面板会出道具名,内序 = 投影仪 > 零食。
CHIMERA_ITEM_CANDIDATES: tuple[str, ...] = ('奇美拉投影仪', '奇巧零食')
