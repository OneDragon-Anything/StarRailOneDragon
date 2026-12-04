"""开局血量(hp)初值表——遥测实证的先验,只填实证过的档:A8/难度 108 基础值 82(109 局零方差),词缀「开局不利」恒 −20 → 62(7/7 局);
其他难度无数据保持 None,禁外推;数据出处 = hp0_survey 普查(133 局,settlement 源 hp_confidence=1.0)。
初值是先验不是真读:消费端 cw_reconcile.reconcile_hp 开局分支返回 readable=False,禁覆盖真读;
「时间刺客」不另设值(初值仍 82),它局内周期扣血污染 1-1 读数,由 hp 下行既有防线兜住。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import ChannelSig

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )

#: 基础初值(A8/数值难度 108,无修正词缀;109 局零方差)。
OPENING_HP_BASE: int = 82

#: 数值难度实证档(唯一有数据的档;其他数值难度无数据不查表)。
_KNOWN_ENEMY_DIFFICULTY: int = 108

#: 职级实证档(133 局全 A8;其他职级无数据不查表)。
_KNOWN_SELECTED_DIFFICULTY: str = 'A8'

#: 确定性词缀修正:键 = 简报 OCR 原名(与 affix_effects_data 注册表同名键)。
#: 「开局不利」按效果原文「游戏开始时,小队生命值减少20点」定值,7/7 局实测 82−20。
_AFFIX_HP_DELTA: dict[str, int] = {
    '开局不利': -20,
}


def opening_hp_prior(briefing_affixes: list[str] | None,
                     selected_difficulty: str | None,
                     enemy_difficulty: int | None) -> int | None:
    """开局 hp 初值 = f(词缀集),限实证过的难度档。
    briefing_affixes = 简报敌人词缀 OCR 原名,None/空 = 未采到按无修正词缀处理(与「无词缀局」同值 82);
    selected_difficulty = 本局职级('' = 未检测),enemy_difficulty = 数值难度(None = 未读到);非实证档(含未读到)返回 None,实证档初值 82/62。
    """
    if (selected_difficulty or '').strip() != _KNOWN_SELECTED_DIFFICULTY:
        return None
    if enemy_difficulty != _KNOWN_ENEMY_DIFFICULTY:
        return None
    affixes = set(briefing_affixes or [])
    hp = OPENING_HP_BASE
    for name, delta in _AFFIX_HP_DELTA.items():
        if name in affixes:
            hp += delta
    return hp


_HP_RESYNC_SIG: ChannelSig = ChannelSig(family='obs', actor='CwOpeningHp',
                                        mode='prior',
                                        quality={'hp': 'prior'})

#: 消失词缀触发的重算先验 evidence 标识(write_prior 强制 ``prior:`` 前缀);
#: 公开常量供测试断言,防散写字面量。
AFFIX_HP_RESYNC_EVIDENCE: str = 'prior:affix_disable_hp'


def on_enemy_affixes_logic_write(gs: GameState, old_names: list[str] | None,
                                 new_names: list[str] | None,
                                 source: str) -> None:
    """词缀失效删除分支的 HP 先验跟随回调:按名单 diff 出消失词缀,命中 _AFFIX_HP_DELTA 才经 opening_hp_prior 现算、GameState.write_prior 重写先验。
    跳写边界(任一命中即零写):old_names None(种子写);节点窗已在动(已过开局窗,重算会踩踏当期 hp);消失词缀不命中 _AFFIX_HP_DELTA;现算返回 None(非实证档)。
    挂接点 = cw_game_state._write_logic_frame enemy_affixes 分支尾(logic/logic_rand 同经,observe 覆盖不经本宿主);sim hp_trail 由此呈开局双值(如 62 → 82),不回溯补行。
    """
    if old_names is None:
        return  # 种子写防误触发:None 档 diff = 全量消失候选,不判
    if gs.node.value is not None:
        # mid-run 跳写守卫:节点窗在动 = 已过开局窗,重算先验只会静默踩踏当期 hp(真读/沿用/效果支付),禁。
        return
    vanished = set(old_names or []) - set(new_names or [])
    if not vanished & set(_AFFIX_HP_DELTA):
        return   # 消失词缀不命中 HP 档(含空 diff)→ 零 HP 写
    prior = opening_hp_prior(list(new_names or []),
                             gs.selected_difficulty.value,
                             gs.enemy_difficulty.value)
    if prior is None:
        return   # 非实证档先验返 None → 跳写(禁外推,查表口径)
    gs.write_prior(gs.hp, prior, evidence=AFFIX_HP_RESYNC_EVIDENCE,
                   sig=_HP_RESYNC_SIG)
