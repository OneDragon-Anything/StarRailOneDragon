"""货币战争 羁绊口径单一源:单位羁绊标签、board 羁绊计数、激活计数的唯一算法;调用方一律调本模块对外函数,不自己判。
单位标签 = 出身全集(factions+schools+independent)+装备贡献:星徽 = 额外增加一个羁绊(add-if-absent,已有不重复计数),
卡带 = 计数 +1(无条件,可双计);只数三星的羁绊(千星商会)上星徽成员要穿着者自己 3 星才计入。
激活计数(对照注册表档位)与面板人数(按上场人数数)是两回事。规则依据见 docs/game/currency_war/research/bond_traits.md。
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from sr_od.services.currency_war.currency_war_def import (
    CAT_HACKER_MOD,
    CAT_STAR_BADGE,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from sr_od.services.currency_war.currency_war_def import Trait

# 星徽:「装备者加入【X】羁绊。」——装备注册表星徽 desc 统一句式(数据层 plaza API 溯源)。
_RX_BADGE = re.compile(r'加入【(.+?)】羁绊')
# 骇客卡带:「X羁绊+1。」(欢愉/星核猎手/幻月游戏卡带+,注册表统一句式);
# 排除冒号与换行,防把「幻月游戏卡带+：幻月游戏」整串当羁绊名;羁绊名再对羁绊注册表校验
_RX_TAPE = re.compile(r'([^：\n]+?)羁绊\+1')


def _parse_badge(eq) -> tuple[str, ...]:
    """星徽的羁绊贡献 → (羁绊名) 或 ():星徽 = 给装备者额外增加一个羁绊(add-if-absent),
    装备者已是该羁绊成员时不重复计数(≠ 卡带的「计数+1」)。
    """
    if eq is None or eq.category != CAT_STAR_BADGE:
        return ()
    m = _RX_BADGE.search(eq.effect or '')
    return (m.group(1),) if m else ()


def _parse_tape(eq) -> tuple[str, ...]:
    """骇客卡带的羁绊贡献 → (羁绊名) 或 ():卡带 = 无条件计数 +1(可双计,区别于星徽)。
    效果文字写法为 X羁绊+1(例:欢愉羁绊+1);X 须正好是羁绊注册表里的羁绊名,不是不认。
    「+1」只写在「+」版效果行,基础版按规则不算 +1;画面读数分不出两档(两档图标同图),现在仍整条按 +1 算(已知偏差)。
    """
    if eq is None or eq.category != CAT_HACKER_MOD:
        return ()
    m = _RX_TAPE.search(eq.effect or '')
    if m and m.group(1) in _CW.trait_by_name:
        return (m.group(1),)
    return ()


def _parse_grants(eq) -> tuple[str, ...]:
    """单件装备的羁绊贡献解析(星徽+卡带并集)→ (羁绊名, ...)。仅作查询面兼容(equip_bond_grants 消费);
    计数语义分流(星徽 add-if-absent / 卡带无条件+1)在 :func:`unit_bond_tags` 内按类别表执行。
    """
    return _parse_badge(eq) or _parse_tape(eq)


# 星徽授予表(import 时从注册表派生;unit_bond_tags 按 add-if-absent 消费)
_BADGE_BOND_GRANTS: dict[str, tuple[str, ...]] = {
    eq.name: _parse_badge(eq) for eq in _CW.equipments.values()
}
# 卡带授予表(无条件 +1,可双计)
_TAPE_BOND_GRANTS: dict[str, tuple[str, ...]] = {
    eq.name: _parse_tape(eq) for eq in _CW.equipments.values()
}
# 并集视图(查询面兼容;语义分流见上两表)
_EQUIP_BOND_GRANTS: dict[str, tuple[str, ...]] = {
    eq.name: _parse_grants(eq) for eq in _CW.equipments.values()
}


def equip_bond_grants(equip_name: str) -> tuple[str, ...]:
    """查单件装备的羁绊贡献(羁绊名元组;无贡献=())。"""
    return _EQUIP_BOND_GRANTS.get(equip_name, ())


def unit_bond_tags(bc) -> tuple[str, ...]:
    """一个已上阵单位的羁绊标签**多集**:出身全集(factions+schools+independent)+装备贡献(卡片下面的
    装备位 + 卡片左上角件,``unit_worn_items`` 口径)。
    星徽 = 额外增加一个羁绊(add-if-absent,已有不重复计数);卡带 = 计数 +1(无条件,可双计);
    身份未知(char_id 空/'?'/不在注册表)→ 空元组,该单位对任何羁绊零贡献。duck-typed:带 char_id/equips 属性皆可。
    """
    cid = getattr(bc, 'char_id', '') or ''
    if not cid or cid == '?':
        return ()
    ch = _CW.get_char(cid)
    if ch is None:
        return ()
    tags: list[str] = [*ch.factions, *ch.schools]
    if ch.independent:
        tags.append(ch.independent)
    seen = set(tags)
    from sr_od.application.currency_war.kernel.cw_game_state import (
        unit_worn_items,
    )
    equips = unit_worn_items(bc)
    # 两遍法保证与装备穿戴顺序无关:先收齐全部卡带授予集,星徽的「已有不重复」以终局成员身份判定
    # (「卡带X+星徽X」无论先后均计 1);第二遍星徽判不在出身∪卡带集中才加,卡带无条件 +1(可双计,不查 seen)。
    tape_grants = {b for eq in equips for b in _TAPE_BOND_GRANTS.get(eq, ())}
    for eq in equips:
        for b in _TAPE_BOND_GRANTS.get(eq, ()):
            tags.append(b)                 # 卡带:无条件 +1(可双计)
        for b in _BADGE_BOND_GRANTS.get(eq, ()):
            if b not in seen and b not in tape_grants:
                seen.add(b)                # 星徽:额外增加一个羁绊(已有[自报/卡带/先到星徽]不重复)
                tags.append(b)
    return tuple(tags)


def badge_sole_bonds(bc) -> frozenset[str]:
    """星徽**独占**带来的羁绊:出身没有、卡带也没有、由星徽补进来的成员资格(同一羁绊多件星徽仍算一员)。
    只数三星的羁绊的计数方拿它做星级门:星徽成员要穿着者自己 3 星才计数;出身成员没有这道门(任意星级都算人数)。
    """
    cid = getattr(bc, 'char_id', '') or ''
    if not cid or cid == '?':
        return frozenset()
    ch = _CW.get_char(cid)
    if ch is None:
        return frozenset()
    origin: set[str] = {*ch.factions, *ch.schools}
    if ch.independent:
        origin.add(ch.independent)
    from sr_od.application.currency_war.kernel.cw_game_state import (
        unit_worn_items,
    )
    equips = unit_worn_items(bc)
    tapes = {b for eq in equips for b in _TAPE_BOND_GRANTS.get(eq, ())}
    return frozenset(
        b for eq in equips for b in _BADGE_BOND_GRANTS.get(eq, ())
        if b not in origin and b not in tapes)


def _star3_badge_gate(tags: Sequence[str], badge_sole: frozenset[str],
                      star: object) -> tuple[str, ...]:
    """只数三星的羁绊的星徽星级门(这道门只在这里设):星徽独占带来的成员,
    穿着者星级不够 3 星时该标签不计;出身标签与其他标签原样保留。"""
    if not badge_sole:
        return tuple(tags)
    return tuple(
        t for t in tags
        if not (t in badge_sole and counts_star3_only(t) and not _star_counts(star)))


# ===== 羁绊计数(board)=====


def _recount_board(deployed: list) -> dict[str, int]:
    """上阵单位的羁绊计数(board 的唯一算法,读时现算;按上场人数数,不看星级)。
    输入 = 不截断的平铺列表(前排+后排全子表拼起)——传定长 10 格工作表会把后排第 7–9 格截掉,计数偏少;
    空表/None → {} ,空槽跳过;星徽独占成员过星级门;未知身份单位不计,其余照计。本函数不读 count_mode(那是激活档位口径)。
    """
    out: dict[str, int] = {}
    for d in (deployed or []):
        if d is None:
            continue
        star = getattr(d, 'star', None)
        gated = _star3_badge_gate(unit_bond_tags(d), badge_sole_bonds(d), star)
        for t in gated:
            out[t] = out.get(t, 0) + 1
    return out


# ===== 激活计数 =====

#: 羁绊注册表 ``Trait.count_mode`` 的值:激活计数只数 3 星的单位(千星商会)。
COUNT_MODE_STAR3 = 'STAR3'
#: 羁绊注册表 ``Trait.count_mode`` 的值:档位要激活计数恰好等于档位才亮(少女乐队)。
COUNT_MODE_EXACT = 'EXACT'
#: 只数三星的羁绊过激活门所需的最少上场单位数(带该羁绊标签的单位;星徽带来的成员
#: 要穿着者自己 3 星才计入,见 :func:`badge_sole_bonds`)。
#: 依据 = 官方攻略广场记录:场上只有 1 个千星商会单位(3 星也一样)游戏不算激活(bond_traits.md §3.2)。
STAR3_ACTIVE_HEAD = 2


def counts_star3_only(tag: str) -> bool:
    """这个羁绊的激活计数是否只数 3 星的单位;不在注册表的羁绊按不是处理。"""
    faction = _CW.trait_by_name.get(tag)
    return faction is not None and faction.count_mode == COUNT_MODE_STAR3


def _star_counts(star: object) -> bool:
    """星级够不够 3 星:缺失、不是整数(布尔、小数、字符串都算)一律按不够——
    来历不明的星级不当成 3 星,宁可少算。"""
    return isinstance(star, int) and not isinstance(star, bool) and star >= 3


def _credit_by_star(tags: Sequence[str], star: object) -> dict[str, int]:
    """一份标签过了星级门以后各计几(星级门只在这里设):只数三星的羁绊要星级够 3 星才计,否则不计;
    其余羁绊每标签计 1(卡带的「计数 +1」在标签里多出现一次,自然多计 1)。
    """
    ok = _star_counts(star)
    out: dict[str, int] = {}
    for tag in tags:
        if not ok and counts_star3_only(tag):
            continue
        out[tag] = out.get(tag, 0) + 1
    return out


def _star3_active(tag: str, head: Mapping[str, int]) -> bool:
    """只数三星的羁绊过没过上场人数的门(这道门只在这里设):
    带标签的单位数到了 ``STAR3_ACTIVE_HEAD`` 才算过。过了只是激活的一半,
    另一半(一档亮着)由 :func:`achieved_tiers` 判。"""
    return head.get(tag, 0) >= STAR3_ACTIVE_HEAD


def _gated(level: Mapping[str, int], head: Mapping[str, int]) -> dict[str, int]:
    """过上场人数的门:只数三星的羁绊带标签的单位不够数时记 0(不出现在结果里)。"""
    return {tag: n for tag, n in level.items()
            if not counts_star3_only(tag) or _star3_active(tag, head)}


def recount_activation_tagged(
    tagged: Iterable[tuple[Sequence[str], object]],
) -> dict[str, int]:
    """各羁绊的激活计数:输入一串 (标签, 星级),每个元素是一个单位;计数拿去对照注册表档位(``Trait.tiers``)。
    人数型羁绊 = 带标签的单位数;只数三星的羁绊 = 其中 3 星的单位数,且带标签单位不足 ``STAR3_ACTIVE_HEAD`` 记 0;
    人数按单位数不按标签出现次数(卡带「计数+1」不多算单位)。没有带标签单位的羁绊不出现在结果里(取值按 0)。
    """
    level: dict[str, int] = {}
    head: dict[str, int] = {}
    for tags, star in tagged:
        for tag in set(tags):
            head[tag] = head.get(tag, 0) + 1
        for tag, n in _credit_by_star(tags, star).items():
            level[tag] = level.get(tag, 0) + n
    return _gated(level, head)


def recount_activation(units: Iterable) -> dict[str, int]:
    """各羁绊的激活计数,读时现算:对每个单位取 (``unit_bond_tags``, 星级) 交给 :func:`recount_activation_tagged`。
    输入与 ``_recount_board`` 相同:不截断的平铺列表(前排+后排),空槽跳过;无星级属性按缺失处理(只数三星不计)。
    人数门统计过星徽星级门后的标签——星徽带来的非 3 星成员不算成员,也不进 ``STAR3_ACTIVE_HEAD`` 人数门。
    """

    def _tagged():
        for d in (units or []):
            if d is None:
                continue
            star = getattr(d, 'star', None)
            tags = _star3_badge_gate(unit_bond_tags(d), badge_sole_bonds(d), star)
            yield tags, star

    return recount_activation_tagged(_tagged())


def _tier_lit(faction: Trait, tier: int, count: int) -> bool:
    """一档亮不亮:恰好型的羁绊要激活计数恰好等于档位,其余羁绊到档位就亮。"""
    if faction.count_mode == COUNT_MODE_EXACT:
        return count == tier
    return count >= tier


def achieved_tiers(tag: str, count: int) -> int:
    """激活到第几档:亮着的档里序号最大的一档(从 1 数);一档没亮 = 0,不在注册表 = 0。
    人数型和只数三星的羁绊亮着的档是连着的,这个数 = 亮了几档;恰好型(少女乐队)只有一档亮,这个数 = 那一档序号(4 人 = 第 2 档)。
    """
    faction = _CW.trait_by_name.get(tag)
    if faction is None:
        return 0
    reached = 0
    for ordinal, tier in enumerate(faction.tiers, start=1):
        if _tier_lit(faction, tier, count):
            reached = ordinal
    return reached


def count_activated_bonds(units: Iterable) -> int:
    """已激活的羁绊个数(输入同 :func:`recount_activation`):激活 = 激活到第 1 档以上;不在注册表或无档位不算。
    只数三星的羁绊带标签单位够 ``STAR3_ACTIVE_HEAD``、其中无 3 星时一档不亮,不算激活(实机画面该行档位暗;bond_traits.md §3.2)。
    """
    return sum(1 for tag, n in recount_activation(units).items()
               if achieved_tiers(tag, n) > 0)

