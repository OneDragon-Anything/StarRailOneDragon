"""装备类别名:注册表 ``Equipment.category`` 的全部取值。代码里按类别取装备时引这里的常量,不写字面量。

类别名从哪来、谁能定,见开发 skill ``references/equipment-definition.md`` §3.4:官方类别表里有的用官方的名字;
官方表里没有的由负责人定。换赛季类别名变了,先改这里——测试守住「这里的常量 = 注册表里出现过的全部类别」
(``test_cw_equipment_categories.py``),漏改、多改都会红。

类别也是基础名称的一种(看图标就能叫出的名字),名录在 ``cw_equipment_basic_names_data``;名录里的类别名
和这里同名,两处是否一致同样由测试守。
"""
from __future__ import annotations

CAT_SIMPLE_EQUIP: str = '简易装备'
"""合成材料(官方写在材料条目上的类别名)。"""
CAT_ADVANCED_EQUIP: str = '进阶装备'
CAT_PRIVILEGE_EQUIP: str = '特权装备'
CAT_STAR_BADGE: str = '星徽'
CAT_DISH_MOD: str = '餐品改件'
CAT_TRAIN_MOD: str = '列车改件'
CAT_HACKER_MOD: str = '骇客改件'
"""官方类别表里没有的类别,名字由负责人定。"""
CAT_DIAMOND: str = '钻石'
"""红钻、蓝钻;合成材料(官方写在材料条目上的类别名)。"""
CAT_TREASURE: str = '宝钻'
CAT_INHERENT_EQUIP: str = '固有装备'
CAT_UNKNOWN: str = '?'
"""只有垃圾袋一件;「?」是官方数据里原样填的类别名。"""

EQUIP_CATEGORIES: frozenset[str] = frozenset({
    CAT_SIMPLE_EQUIP, CAT_ADVANCED_EQUIP, CAT_PRIVILEGE_EQUIP, CAT_STAR_BADGE,
    CAT_DISH_MOD, CAT_TRAIN_MOD, CAT_HACKER_MOD, CAT_DIAMOND, CAT_TREASURE,
    CAT_INHERENT_EQUIP, CAT_UNKNOWN,
})
"""全部类别名(= 注册表里出现过的 ``Equipment.category``)。"""
