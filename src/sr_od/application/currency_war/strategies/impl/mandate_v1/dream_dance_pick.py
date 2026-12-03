"""梦境交织共舞弹窗选舞伴策略(mandate_v1;一画面一策略文件)。

**初版启发式**(依据 = 玩家 skill 机制篇 §4「常规选伤害核心——共舞合击与强度转化跟着舞伴走」;
候选池与实战校准未做,标「初版」):优先输出位候选,其次非输出;同档星级高者优先;注册表查不到
的名字(OCR 异体字如「巻/卷」、表外新角色)落最低档。「已选的舞伴保留」——换人要反选,反选
语义未实证(机制篇 §5 开放项),本线不做。

「已选的卡不再点」:带「已选择」标记的候选不进补选池(设计 §2.6 绕开未实证的反选语义)。

单位星级来源:上场视图 ``gs.deployed``(front_slots + back_slots)里找 ``char_id`` 与候选名
相同的 ``Unit`` 取 ``.star``(Unit.char_id = cw_chars 规范名,与注册表查询键同一词表);
找不到 = 星级 0 且 reason 披露 ``|star-unread``(候选必在场上,找不到 = 上场视图漏读)。

输出契约:纯值 dataclass(:class:`DancePartnersDecision`),不含动作词表——动作包装留 flow。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_chars import get_char

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_events import DreamDanceOption
    from sr_od.application.currency_war.kernel.cw_game_state import GameState

#: 优先档(小 = 优):输出位 / 非输出 / 注册表查不到(含 OCR 异体字,最低)。
_TIER_DAMAGE: int = 0
_TIER_OTHER: int = 1
_TIER_UNKNOWN: int = 3

#: 弹窗要选满的舞伴数(机制篇 §1)。
_PARTNERS_NEEDED: int = 2


@dataclass(frozen=True)
class DancePartnersDecision:
    """选舞伴决策。[索引定义] slots = 候选舞伴物理卡位 1 基元组(左→右 = 调用方传入候选序,
    对应对局状态 ``dream_dance_opts[s - 1]``,与 ``DreamDanceOption.slot`` 同基),
    严格升序互不重复、长度 0–2,语义 = 本帧要新点选的候选(已带「已选择」标记的不在内;
    空 = 已选满只确认);取值时机 = 本帧决策期快照。reason = 归因串(仅观测)。"""

    slots: tuple[int, ...]
    # [索引定义] 坐标系: 候选舞伴物理卡位 1 基升序元组(左→右,与 DreamDanceOption.slot 同基)
    #             取值时机: 本帧决策期快照
    reason: str


def unit_star_of(name: str, gs: GameState) -> int:
    """候选名对应上场单位的星级(纯读):在 ``gs.deployed`` 前后排里找 ``char_id == name`` 的
    ``Unit`` 取 ``.star``;找不到 = 0(候选必在场上,找不到 = 上场视图漏读,调用方披露)。"""
    view = getattr(gs.deployed, 'value', None)
    if view is None:
        return 0
    for unit in (list(view.front_slots or []) + list(view.back_slots or [])):
        if unit is not None and unit.char_id == name:
            return unit.star
    return 0


def decide(options: list[DreamDanceOption], gs: GameState) -> DancePartnersDecision:
    """梦境交织共舞弹窗选舞伴决策(初版启发式;纯值出口,flow 包装动作词表)。

    - ready(确认已可点,红条不在场)→ 空选只确认(reason ``dream|confirm-only``;
      重弹继承的直接确认,机制篇 §1);
    - 否则 keep = 已选候选槽位集(保留),need = 2 − len(keep);从未选候选里按档键
      ``(tier, −star, slot)``(小 = 优)取前 need 个;
    - tier:``get_char(name)`` 注册表精确查——None → 3(认不出/异体字);「输出」∈
      category_tags → 0;否则 1;star = 上场单位星级(找不到 = 0 且披露)。
    """
    if gs.dream_dance_ready.value:
        return DancePartnersDecision(slots=(), reason='dream|confirm-only')
    keep = [o.slot for o in options if o.selected]
    keep_names = [o.name for o in options if o.selected]
    need = _PARTNERS_NEEDED - len(keep)
    star_unread = False
    ranked: list[tuple[int, int, int, DreamDanceOption]] = []
    for o in options:
        if o.selected:
            continue
        ch = get_char(o.name)
        if ch is None:
            tier = _TIER_UNKNOWN
        elif '输出' in ch.category_tags:
            tier = _TIER_DAMAGE
        else:
            tier = _TIER_OTHER
        star = unit_star_of(o.name, gs)
        if star == 0:
            star_unread = True
        ranked.append((tier, -star, o.slot, o))
    ranked.sort(key=lambda r: (r[0], r[1], r[2]))
    picks = ranked[:max(need, 0)]
    slots = tuple(sorted(r[2] for r in picks))
    reason = '|'.join(f'pick:{r[3].name}:{r[0]}★{-r[1]}' for r in picks)
    if keep_names:
        reason += f'|keep:{",".join(keep_names)}'
    if star_unread:
        reason += '|star-unread'
    return DancePartnersDecision(slots=slots, reason=f'dream|{reason}')
