"""货币战争 P1 体系卡+组合规则(判断层手编)。
v4.7「入画奇航」S2 换赛季后现役仅 dot2:仙舟/列车同行/量子同频/贝洛伯格羁绊消失、希儿掉出角色注册表,xianzhou3/train2/seele 三卡判据机制已不存在;dot2 判据羁绊「持续伤害」为沿用档,tier 阈值单一源 = ``cw_traits_data.trait_by_name``(取 ``tiers[0]``,不在本文件重复硬编码);禁凭空登记新卡。
判「激活了没」读激活计数 = ``cw_bond_equips.recount_activation``(全仓激活计数单一源),拿它对照注册表档位。
消费方:体系判定(board_rung 口径)/引擎完备度(cw_engine_facts/ab_judge 判据工具链)。
词条吃怕表(``affix_likes``/``affix_fears``):词缀名与 ``affix_effects_data``/竞品 data 对齐(DOT 吃敌方频动 = 忍无可忍/同步行动/应激反应,怕净化身心);消费面 = 过渡候选机器的词缀软排除判据(cw_intention.TRANSIT_AFFIX_PENALTY 的数据参照)。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sr_od.application.currency_war.data.cw_chars import get_char
from sr_od.application.currency_war.data.cw_traits_data import trait_by_name
from sr_od.application.currency_war.kernel.cw_bond_equips import recount_activation
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_units_of,
    deployed_rows_of,
)

# ===== 判据常量 =====
_DOT_TIER: int = trait_by_name['持续伤害'].tiers[0]          # v4.7 = 3


@dataclass(frozen=True)
class SystemCard:
    """一张 P1 体系卡(乐高块)。
    - ``card_id``:现役仅 'dot2';
    - ``judge``:判据描述(文档性;函数 ``card_active`` 才是权威);``engine_required``/``star_goal``:引擎件与星级目标(现役卡为空/不追);
    - ``judge_factions``:判据羁绊元组——卡→羁绊映射的单一数据源(字段化防多处手抄漂移,加卡零改动);
    - ``affix_likes``/``affix_fears``:词条吃怕表(消费面 = 过渡候选机器词缀软排除判据的表参照)。
    """
    card_id: str
    display_name: str
    judge: str
    engine_required: list[str]
    star_goal: dict[str, int]
    judge_factions: tuple[str, ...] = ()
    affix_likes: list[str] = field(default_factory=list)
    affix_fears: list[str] = field(default_factory=list)


SYSTEM_CARDS: dict[str, SystemCard] = {
    'dot2': SystemCard(
        card_id='dot2', display_name='DOT2',
        judge='持续伤害≥首档(3 人档激活,v4.7);无引擎要求',
        engine_required=[],
        star_goal={},                            # 星级不追
        judge_factions=('持续伤害',),
        affix_likes=['忍无可忍', '同步行动', '应激反应'],   # 吃敌方频动→DOT 多结算
        affix_fears=['净化身心'],                # 敌解负面+回血(羁绊注册表注记:该环境别玩 DOT)
    ),
}


# ===== 体系判定(冻结的判据语义;p1_definition 一)=====

def _char_traits(ch) -> tuple[str, ...]:
    """角色的全部羁绊 tag(阵营 factions + 流派 schools)。
    持续伤害等是**流派**羁绊(``cw_chars.Character.schools``),阵营类羁绊在 factions——判据消费「该角色算不算某羁绊的件」必须双看(单看 factions 会漏流派件)。
    """
    return (ch.factions or ()) + (ch.schools or ())


def _owned_units(gs: GameState) -> list:
    """在场∪bench 的单位域现读(状态容器原生:行域 ``Unit`` + 备战席 unit 槽
    ``Unit``;占位件/空槽不计——身份域读口,槽位 kind 面不进本口)。"""
    front, back = deployed_rows_of(gs)
    return [*front, *back, *bench_units_of(gs)]


def _faction_count(gs: GameState, faction: str) -> int:
    """板上某羁绊的激活计数(判「激活了没」用它;单一源 = ``cw_bond_equips.recount_activation``)。
    激活计数是拿去对照注册表档位的数:人数型羁绊就是上场人数(含装备授予的羁绊);只数三星的千星商会按 3 星的单位数算,带标签的单位不到 2 个记 0;上阵行没观察过时返回 0(宁缺勿造)。"""
    front, back = deployed_rows_of(gs)
    return recount_activation([*front, *back]).get(faction, 0)


def card_active(card: SystemCard, gs: GameState) -> bool:
    """体系判定(v4.7 现役面 = DOT 卡单卡):DOT2 = 持续伤害 ≥ 首档(v4.7 = 3)。"""
    if card.card_id == 'dot2':
        return _faction_count(gs, '持续伤害') >= _DOT_TIER
    raise ValueError(f'未知体系卡: {card.card_id}')


def card_engine_complete(card: SystemCard, owned: set[str]) -> bool:
    """引擎完备度:``engine_required`` 名单角色全部拥有才算齐,无引擎卡恒 True。
    ``owned`` = 拥有角色名集合(在场∪bench 口径,由调用方给;判据只看「有没有」,bench 里的引擎件算到齐——上场时机归演进引擎/围栏,不归本判定)。
    """
    if not card.engine_required:
        return True
    return all(n in owned for n in card.engine_required)


# ===== 件数/组合选择(组合规则 1-3;权重草案级)=====

def _card_factions(card: SystemCard) -> tuple[str, ...]:
    """该体系卡的判据羁绊:映射本体 = ``SystemCard.judge_factions`` 字段(本函数是兼容视图,行为 = 原样返回字段)。"""
    return card.judge_factions


def card_pieces(card: SystemCard, gs: GameState) -> int:
    """该体系当前件数(来牌主判据):在场+bench 的该系件数(含引擎件),按羁绊成员身份计(deployed∪bench)。"""
    fac = _card_factions(card)[0]
    n = 0
    for c in _owned_units(gs):
        if not getattr(c, 'char_id', ''):
            continue
        ch = get_char(c.char_id)
        if ch is not None and fac in _char_traits(ch):
            n += 1
    return n

