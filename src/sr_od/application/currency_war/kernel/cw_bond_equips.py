"""货币战争 羁绊口径单一源(判断层,手维护)。

**board 口径的 per-unit 标签函数**——各消费方共用本函数,规则同源(一个函数):

- 羁绊计数:``_recount_board``(本模块;board 的唯一算法);
- 同一标签函数套在状态容器行上的入口:``cw_game_state._row_unit_tags``(只服务模拟器后端的盛会之星判定,不参与羁绊计数);
- 资格判定与部署搜索:``cw_faction_callbacks``、``strategies/impl/mandate_v1/deploy_search.py``。

口径分层(sim-wiring.md「羁绊口径分层」节):

- **L1 纯羁绊全集**:factions + schools + independent(三类都从角色注册表直取);
- **L2 装备羁绊贡献(雏形,本模块落地)**:**星徽 = 额外增加一个羁绊**
  (add-if-absent;装备者已拥有该羁绊时不重复计数,用户口述裁定)/
  欢愉卡带与星核猎手卡带 = **计数 +1**
  (无条件,可双计)——装备授予的羁绊计入羁绊计数(缺计会让带星徽的
  对局档位系统性低估);
- L3 全战力(装备 props 强度/投资环境/档位效果数值)**不在本模块**,
  归 win_model 迭代(分层裁决)。

**激活计数**——判「激活到第几档」的唯一算法,和面板人数是两件事:面板人数按上场
人数数(本模块 ``_recount_board``);激活计数拿去对照羁绊注册表的档位
(``Trait.tiers``)。只数三星的羁绊(注册表 ``count_mode`` = STAR3,千星商会)另有两道
门:星级门在 ``_credit_by_star``(``unit_activation_contribution`` 是它带单位入参的入口),
上场人数的门在 ``_star3_active``(由 ``_gated`` 和 ``count_activated_bonds`` 调);恰好型的
羁绊(``count_mode`` = EXACT,少女乐队)档位要计数等于档位才亮,判在 ``achieved_tiers``
调的 ``_tier_lit``。调用方一律调对外的这几个函数,不自己判。
规则的依据(官方攻略广场记录里游戏自己写的逐层激活标记)见
``docs/game/currency_war/research/bond_traits.md``。
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_chars import (
    get_char,
)
from sr_od.application.currency_war.data.cw_equipment_data import EQUIPMENTS
from sr_od.application.currency_war.data.cw_traits_data import trait_by_name

if TYPE_CHECKING:
    from sr_od.application.currency_war.data.cw_traits_data import Trait

# 星徽:「装备者加入【X】羁绊。」(装备注册表 22 张星徽 desc 统一句式,
# cw_equipment_data.py:102-123;数据层 plaza API 溯源)
_RX_BADGE = re.compile(r'加入【(.+?)】羁绊')
# 骇客卡带:「装备者加入「X」羁绊,若…已是…成员,则…计数+1」(欢愉卡带系)
_RX_TAPE = re.compile(r'加入「(.+?)」羁绊')
# 骇客卡带:「「X」羁绊计数+1。」(星核猎手卡带系,无条件 +1)
_RX_TAPE_COUNT = re.compile(r'「(.+?)」羁绊计数\+1')


def _parse_badge(eq) -> tuple[str, ...]:
    """星徽的羁绊贡献 → (羁绊名) 或 ()。

    **语义(用户口述裁定,最高权威)**:星徽 = 给装备者**额外增加一个羁绊**
    ——只把没有该羁绊的单位变成成员;装备者已是该羁绊成员时**不重复计数**
    (≠ 卡带的「计数+1」)。unit_bond_tags 按 add-if-absent 消费本表。
    """
    if eq is None or eq.category != '星徽':
        return ()
    m = _RX_BADGE.search(eq.effect or '')
    return (m.group(1),) if m else ()


def _parse_tape(eq) -> tuple[str, ...]:
    """骇客卡带的羁绊贡献 → (羁绊名) 或 ()。

    两系卡带都是**无条件计数 +1**(可双计,区别于星徽):
    - 欢愉卡带系「加入…若已是成员,则计数+1」——净效果无条件 +1
      (非成员:加入即 +1;已是成员:条款保证仍 +1);
    - 星核猎手卡带系「计数+1」直接无条件。
    """
    if eq is None or eq.category != '骇客':
        return ()
    m = _RX_TAPE.search(eq.effect or '')
    if m:
        return (m.group(1),)
    m2 = _RX_TAPE_COUNT.search(eq.effect or '')
    if m2:
        return (m2.group(1),)
    return ()


def _parse_grants(eq) -> tuple[str, ...]:
    """单件装备的羁绊贡献解析(星徽+卡带并集)→ (羁绊名, ...)。

    仅作查询面兼容(equip_bond_grants 消费);计数语义的分流
    (星徽 add-if-absent / 卡带无条件+1)在 unit_bond_tags 内按类别表执行。
    """
    return _parse_badge(eq) or _parse_tape(eq)


# 星徽授予表(import 时从注册表派生;unit_bond_tags 按 add-if-absent 消费)
_BADGE_BOND_GRANTS: dict[str, tuple[str, ...]] = {
    eq.name: _parse_badge(eq) for eq in EQUIPMENTS.values()
}
# 卡带授予表(无条件 +1,可双计)
_TAPE_BOND_GRANTS: dict[str, tuple[str, ...]] = {
    eq.name: _parse_tape(eq) for eq in EQUIPMENTS.values()
}
# 并集视图(查询面兼容;语义分流见上两表)
_EQUIP_BOND_GRANTS: dict[str, tuple[str, ...]] = {
    eq.name: _parse_grants(eq) for eq in EQUIPMENTS.values()
}


def equip_bond_grants(equip_name: str) -> tuple[str, ...]:
    """查单件装备的羁绊贡献(羁绊名元组;无贡献=())。"""
    return _EQUIP_BOND_GRANTS.get(equip_name, ())


def unit_bond_tags(bc) -> tuple[str, ...]:
    """一个已上阵单位的羁绊标签**多集**(L1 全集 + L2 装备贡献)。

    - 角色:CHARACTERS 注册表 factions + schools + independent 全集;
    - 装备分两类语义(用户口述裁定,最高权威):
      * **星徽 = 额外增加一个羁绊**(add-if-absent):只把没有该羁绊的
        单位变成成员;装备者已拥有该羁绊(自报或其他装备已授)时**不重复计数**;
      * **卡带(欢愉/星核猎手系)= 计数 +1**(无条件,可双计:成员佩戴者
        对该羁绊贡献 2 = 自身 1 + 卡 1);
    - 身份未知(char_id 空/'?'/不在注册表)→ **空元组**:该单位对任何羁绊
      零贡献(``_recount_board`` 不计它,也不回退别的字段;状态容器行上的入口
      ``cw_game_state._row_unit_tags`` 调的是本函数,结果同样是空元组——Unit 无 faction 位)。

    duck-typed:凡带 char_id/equips 属性(Unit 或
    SimpleNamespace shim)皆可——实机/sim/检查三侧同函数。
    """
    cid = getattr(bc, 'char_id', '') or ''
    if not cid or cid == '?':
        return ()
    ch = get_char(cid)
    if ch is None:
        return ()
    tags: list[str] = [*ch.factions, *ch.schools]
    if ch.independent:
        tags.append(ch.independent)
    seen = set(tags)
    equips = list(getattr(bc, 'equips', None) or [])
    # 两遍法(幂等性):第一遍收齐全部门卡带授予集 T̄——星徽的「已有不重复」
    # 以终局成员身份为准,与装备穿戴顺序无关(「卡带X+星徽X」无论先后均计 1);
    # 第二遍星徽判 x∉seen∪T̄、卡带无条件 +1(可双计,不查 seen)。
    tape_grants = {b for eq in equips for b in _TAPE_BOND_GRANTS.get(eq, ())}
    for eq in equips:
        for b in _TAPE_BOND_GRANTS.get(eq, ()):
            tags.append(b)                 # 卡带:无条件 +1(可双计)
        for b in _BADGE_BOND_GRANTS.get(eq, ()):
            if b not in seen and b not in tape_grants:
                seen.add(b)                # 星徽:额外增加一个羁绊(已有[自报/卡带/先到星徽]不重复)
                tags.append(b)
    return tuple(tags)


# ============================================================
# 羁绊计数(board)
# _recount_board:构建于本模块 unit_bond_tags 之上,board 的唯一算法。
# ============================================================


def _recount_board(deployed: list) -> dict[str, int]:
    """上阵单位的羁绊计数(board 的唯一算法,读时现算)。

    输入 = **不截断的平铺列表**:前排单位 + 后排单位的全子表
    (``cw_game_state.deployed_rows_of_view`` 返回的两段拼起来)。后排第 7–9
    格的单位必须在表里——传定长 10 格工作表(``deployed_indexed_of_view``)
    会把它们截掉,计数随之偏少。空表或 None → ``{}``,表内的空槽(None)跳过。

    口径:

    - 单位标签 = :func:`unit_bond_tags`(出身羁绊 + 装备授予的羁绊);
    - **按上场人数数,不看星级**:单位身上有一个标签就为它计 1。计数是画面
      面板上的数字——实测 1 星的千星商会成员在场,面板写「千星商会 1」。
      羁绊注册表的 ``count_mode`` 讲的是激活几档(千星商会每位 3 星成员激活
      一档),不是面板上的数字,本函数不读它;激活到第几档见本模块的激活计数;
    - **未知身份的单位不计**(char_id 空 / '?' / 不在注册表 → 零贡献),
      同表其余单位照计。
    """
    out: dict[str, int] = {}
    for d in (deployed or []):
        if d is None:
            continue
        for t in unit_bond_tags(d):
            out[t] = out.get(t, 0) + 1
    return out


# ============================================================
# 激活计数
# 「激活到第几档」的唯一算法,与面板人数(_recount_board)分开:面板人数按上场
# 人数数;激活计数拿去对照羁绊注册表的档位。规则都收在本段,调用方不自己判。
# 依据见 docs/game/currency_war/research/bond_traits.md。
# ============================================================

#: 羁绊注册表 ``Trait.count_mode`` 的值:激活计数只数 3 星的单位(千星商会)。
COUNT_MODE_STAR3 = 'STAR3'
#: 羁绊注册表 ``Trait.count_mode`` 的值:档位要激活计数恰好等于档位才亮(少女乐队)。
COUNT_MODE_EXACT = 'EXACT'
#: 只数三星的羁绊算激活所需的最少上场单位数(带该羁绊标签的单位,戴星徽的算在内)。
#: 官方攻略广场记录里,场上只有 1 个千星商会单位的阵容阶段游戏都没有把它算作
#: 激活,3 星的也不例外(bond_traits.md §3.2)。
STAR3_ACTIVE_HEAD = 2


def counts_star3_only(tag: str) -> bool:
    """这个羁绊的激活计数是否只数 3 星的单位;不在注册表的羁绊按不是处理。"""
    faction = trait_by_name.get(tag)
    return faction is not None and faction.count_mode == COUNT_MODE_STAR3


def _star_counts(star: object) -> bool:
    """星级够不够 3 星:缺失、不是整数(布尔、小数、字符串都算)一律按不够——
    来历不明的星级不当成 3 星,宁可少算。"""
    return isinstance(star, int) and not isinstance(star, bool) and star >= 3


def _credit_by_star(tags: Sequence[str], star: object) -> dict[str, int]:
    """一份标签过了星级门以后各计几(星级门只在这里设)。

    标签属于只数三星的羁绊时,星级够 3 星才计,否则不计;其余羁绊每个标签计 1
    (卡带的「计数 +1」在标签里多出现一次,自然多计 1)。
    """
    ok = _star_counts(star)
    out: dict[str, int] = {}
    for tag in tags:
        if not ok and counts_star3_only(tag):
            continue
        out[tag] = out.get(tag, 0) + 1
    return out


def unit_activation_contribution(unit, tags: Sequence[str] | None = None,
                                star: object = None) -> dict[str, int]:
    """一个单位给各个羁绊的激活计数加几(过星级门之后)。

    ``tags`` 给了就用给的(调用方手里已有缓存的标签),不给就从单位上取
    ``unit_bond_tags``;``star`` 同理,不给就从单位上取 ``unit.star``。
    """
    use_tags = unit_bond_tags(unit) if tags is None else tags
    use_star = getattr(unit, 'star', None) if star is None else star
    return _credit_by_star(use_tags, use_star)


def _star3_active(tag: str, head: Mapping[str, int]) -> bool:
    """只数三星的羁绊此刻算不算激活(上场人数的门只在这里设):
    带标签的单位数到了 ``STAR3_ACTIVE_HEAD`` 才算。"""
    return head.get(tag, 0) >= STAR3_ACTIVE_HEAD


def _activation_sums(
    tagged: Iterable[tuple[Sequence[str], object]],
) -> tuple[dict[str, int], dict[str, int]]:
    """逐个单位累加两样:各羁绊过了星级门的计数、各羁绊带标签的单位数。

    带标签的单位数按单位数,不按标签出现次数(卡带的「计数 +1」不多算一个单位)。
    不对外:``recount_activation_tagged`` 和 ``count_activated_bonds`` 共用这一次累加,
    免得两处各数一遍走出差别。
    """
    level: dict[str, int] = {}
    head: dict[str, int] = {}
    for tags, star in tagged:
        for tag in set(tags):
            head[tag] = head.get(tag, 0) + 1
        for tag, n in _credit_by_star(tags, star).items():
            level[tag] = level.get(tag, 0) + n
    return level, head


def _gated(level: Mapping[str, int], head: Mapping[str, int]) -> dict[str, int]:
    """过上场人数的门:只数三星的羁绊带标签的单位不够数时记 0(不出现在结果里)。"""
    return {tag: n for tag, n in level.items()
            if not counts_star3_only(tag) or _star3_active(tag, head)}


def recount_activation_tagged(
    tagged: Iterable[tuple[Sequence[str], object]],
) -> dict[str, int]:
    """各羁绊的激活计数:输入一串 (标签, 星级),每个元素是一个单位。

    激活计数是拿去对照注册表档位(``Trait.tiers``)的数。人数型羁绊 = 带标签的单位数
    (与面板人数相同);只数三星的羁绊 = 其中 3 星的单位数,且带标签的单位不到
    ``STAR3_ACTIVE_HEAD`` 个时不算激活、记 0。没有带标签单位的羁绊不出现在结果里
    (取值按 0)。
    """
    level, head = _activation_sums(tagged)
    return _gated(level, head)


def recount_activation(units: Iterable) -> dict[str, int]:
    """各羁绊的激活计数,读时现算:对每个单位取 (``unit_bond_tags``, 星级) 交给
    :func:`recount_activation_tagged`。

    输入与 ``_recount_board`` 相同:不截断的平铺列表(前排单位 + 后排单位),空槽
    (None)跳过;单位没有星级属性时按星级缺失处理(对只数三星的羁绊不计)。
    """
    return recount_activation_tagged(
        (unit_bond_tags(d), getattr(d, 'star', None))
        for d in (units or []) if d is not None)


def _tier_lit(faction: Trait, tier: int, count: int) -> bool:
    """一档亮不亮:恰好型的羁绊要激活计数恰好等于档位,其余羁绊到档位就亮。"""
    if faction.count_mode == COUNT_MODE_EXACT:
        return count == tier
    return count >= tier


def achieved_tiers(tag: str, count: int) -> int:
    """激活到第几档:亮着的档里序号最大的一档是第几档(从 1 数);一档没亮 = 0,
    不在注册表的羁绊 = 0。

    人数型和只数三星的羁绊亮着的档是连着的,这个数也就是亮了几档;恰好型的羁绊
    (少女乐队)只有一档亮,这个数是那一档的序号(4 个人 = 第 2 档)。
    """
    faction = trait_by_name.get(tag)
    if faction is None:
        return 0
    reached = 0
    for ordinal, tier in enumerate(faction.tiers, start=1):
        if _tier_lit(faction, tier, count):
            reached = ordinal
    return reached


def count_activated_bonds(units: Iterable) -> int:
    """已激活的羁绊个数(输入同 :func:`recount_activation`)。

    激活 = 激活到第 1 档以上;只数三星的羁绊另有基础状态——带标签的单位够了
    ``STAR3_ACTIVE_HEAD``、却一个 3 星都没有,官方攻略广场记录把这种场面标成已激活
    (bond_traits.md §3.2),也算。基础状态的激活计数是 0,所以这里另看带标签的单位数,
    累加和 :func:`recount_activation_tagged` 共用。不在注册表、或没有档位的羁绊不算。
    """
    level, head = _activation_sums(
        (unit_bond_tags(d), getattr(d, 'star', None))
        for d in (units or []) if d is not None)
    activation = _gated(level, head)
    n = 0
    for tag in set(level) | set(head):
        if (achieved_tiers(tag, activation.get(tag, 0)) > 0
                or (counts_star3_only(tag) and _star3_active(tag, head))):
            n += 1
    return n

