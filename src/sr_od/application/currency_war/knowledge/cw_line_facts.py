"""货币战争 线注册事实(知识层)。
符号是攻略/实盘数据依据(出处逐条随行注明),不是决策拍值。
依赖方向:本模块只读 CurrencyWarService(数据注册表),不 import 任何 kernel 判据/决策符号。
新增消费一律 import 本模块,禁重建数据副本。
"""
from __future__ import annotations

from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CHARACTERS = CurrencyWarService().characters

# —— 过渡配方阵营/基础档 ——
# 过渡配方渐进:3仙舟+2DOT 基础 → +2列车2护盾。
RECIPE_FACTIONS: frozenset[str] = frozenset(
    {'仙舟', '持续伤害', '列车同行', '护盾'})
# 配方基础线:3 仙舟 + 2 DOT = 5 档(基础未满时散件不上板/找件刷)
RECIPE_BASE: int = 5


# —— 核心三人组 ——
#: 核心三人组功能链不可拆;数据来自桥池 xianzhou_dot 的 fixed+core 交集。
_CORE_TRIO: frozenset[str] = frozenset({'爻光', '藿藿', '丹恒·饮月'})

# —— 过渡框架键 ——
# 框架 → 目标羁绊(Early 期 form 判定用)。
FRAMEWORK_FACTIONS: dict[str, tuple[str, ...]] = {
    '仙舟': ('仙舟', '持续伤害'),       # 3仙舟+2DOT(guide 口径)
    '列车': ('列车同行',),               # 4 列车
    '量子': ('量子同频', '贝洛伯格'),    # 3量子+2贝(希儿线主流构成)
    # 量子键含贝洛伯格:那是希儿线主流构成(希儿系判据内)。
}

# —— 体系键 ——
#: 希儿系体系键:单卡二元判定用,不占羁绊键(与 cw_battle_calib._engines_count 的希儿系哨兵同口径)。
#: 本键被 telemetry/schema.py 收进 RHO_SYSTEM_KEYS 经 rho_shop_obs 每帧消费——勿按孤儿清理。
SEELE_SYSTEM: str = '希儿系'


def bond_members(bond: str) -> set[str]:
    """单羁绊成员名集(阵营∪流派全成员口径;希儿系 = 希儿∪两放大器阵营成员)。
    跨层成员枚举一律用本函数,禁各层自建副本。"""
    if bond == SEELE_SYSTEM:
        bonds: set[str] = {'量子同频', '贝洛伯格'}
        out: set[str] = {'希儿'}
    else:
        bonds = {bond}
        out = set()
    for c in _CHARACTERS:
        if (set(c.factions) | set(c.schools)) & bonds:
            out.add(c.name)
    return out


def framework_members(framework: str) -> list[str]:
    """过渡框架成员名单(注册表现算):成员 = FRAMEWORK_FACTIONS 各羁绊 bond_members 的并集;未注册框架返回空表。
    返回序 = CHARACTERS 声明序——消费面(配方 core_chars)对序敏感,禁无序集合直出。"""
    bonds = FRAMEWORK_FACTIONS.get(framework, ())
    if not bonds:
        return []
    members: set[str] = set()
    for bond in bonds:
        members |= bond_members(bond)
    # 同名多档(阿哈 4/5/7)按首档位归并,保注册表声明序
    return list(dict.fromkeys(c.name for c in _CHARACTERS
                              if c.name in members))
