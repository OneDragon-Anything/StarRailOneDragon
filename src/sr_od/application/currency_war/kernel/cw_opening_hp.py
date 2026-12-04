"""开局血量(hp)初值表——遥测实证的先验,替代「开局 hp=None 诚实未知」的实证过档。
本表只填实证过的档:A8/难度 108 基础值 82(109 局零方差),词缀「开局不利」恒 −20 → 62(7/7 局);
其他难度无数据保持 None(诚实未知),禁外推。数据出处 = hp0_survey 普查(133 局,settlement 源 hp_confidence=1.0)。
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

# : 确定性词缀修正:键 = 简报 OCR 原名(与 affix_effects_data 注册表同名键)。
# : 「开局不利」按效果原文「游戏开始时,小队生命值减少20点」定值,7/7 局实测 82−20。
_AFFIX_HP_DELTA: dict[str, int] = {
    '开局不利': -20,
}


def opening_hp_prior(briefing_affixes: list[str] | None,
                     selected_difficulty: str | None,
                     enemy_difficulty: int | None) -> int | None:
    """开局 hp 初值 = f(词缀集),限实证过的难度档。

    Args:
        briefing_affixes: 简报敌人词缀 OCR 原名(session.briefing_affixes;
            None/空 = 未采到,按无修正词缀处理——词缀读链失败时初值仍可给,
            与「无词缀局」同值 82,实证上无修正词缀档占 109/116)。
        selected_difficulty: 本局职级(session.selected_difficulty;'' = 未检测)。
        enemy_difficulty: 数值难度(session.enemy_difficulty;None = 未读到)。

    Returns:
        实证档内的初值(82/62);难度档无实证(A8/108 之外,含未读到)→ None。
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

# : 消失词缀触发的重算先验 evidence 标识(write_prior 强制 ``prior:`` 前缀);
# : 公开常量供测试断言,防散写字面量。
AFFIX_HP_RESYNC_EVIDENCE: str = 'prior:affix_disable_hp'


def on_enemy_affixes_logic_write(gs: GameState, old_names: list[str] | None,
                                 new_names: list[str] | None,
                                 source: str) -> None:
    """词缀域逻辑写尾的 HP 先验跟随回调(词缀失效删除分支):按名单 diff 出消失词缀 → 命中
    :data:`_AFFIX_HP_DELTA` → 以删除后词缀表经 :func:`opening_hp_prior` 现算 → 经
    ``GameState.write_prior`` 重算 HP 先验。插入位置 = ``cw_game_state._write_logic_frame``
    enemy_affixes 分支尾(logic/logic_rand 两逻辑通道同经;observe 覆盖不经该宿主 = 零回调,
    observe 触发会把开局先验覆写到新鲜真值上)。不采 logic/logic_rand 来源继承:HP 域来源
    三叉会造成真值覆盖行为分裂(真读覆盖 prior = 静默采新零告警,先验永不过可信位
    ``hp_decision_trusted_of`` fail-closed 底线)。

    跳写边界(任一命中即零写):
    - ``old_names`` None(种子写/字段首写):diff 语义 = 全量消失候选,防种子误触发;
    - mid-run 节点窗在动(``gs.node.value`` 非 None):已过开局窗,先验重算只会静默踩踏
      当期 hp(真读/沿用/效果支付),开局先验通道 mid-run 停用;开局窗(node 未锚定)照旧重算;
    - 消失词缀不命中 :data:`_AFFIX_HP_DELTA`(含空 diff):零 HP 写;
    - 现算返回 None(非实证难度档):先验表只填实证档禁外推。

    sim hp_trail 伪影:本回调重算后,``cw_sim_backend._hp_trail_append`` 轨迹呈开局双值
    (先验值 → 重算值跳变,如 62 → 82),不做回溯补行;A/B 遥测读开局 HP 按
    「词缀失效局开局双值」判读。

    Args:
        gs: 局状态容器(写目标 = ``gs.hp``,先验输入 = 职级/数值难度现值)。
        old_names: 写前词缀名单(种子态 None)。
        new_names: 写后词缀名单(删除分支 = 剩余列表)。
        source: 宿主写 produced_by(契约对称形参,归因走写台账 evidence,零消费面)。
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
