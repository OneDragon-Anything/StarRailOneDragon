"""机心巧匠改装弹窗选模组策略(mandate_v1;一画面一策略文件)。

**初版启发式**(依据 = 机制篇 §1「每次改装收益固定 +6%,模组内容决定战斗形态」——
收益与选哪张无关,价格是唯一区分维度;候选池与实战校准未做,标「初版」):
排序键 ``(cost_key, slot)``,小 = 优;``cost_key = cost if cost is not None else 0``
(价格角标 OCR 单字符不稳,漏读视同 0 价:实机价格只有 0/1 两档,价差 ≤ 1 金,
误判代价可忽略);同价取最左(slot 升序,确定性)。「目标卡是否已是选中卡」是画面
事实(``machinist_module_selected_slot``,观察上报),由画面 op 按 need_select 比,
不进策略——策略只答「哪张最好」。

输出契约:纯值 dataclass(:class:`ModulePickDecision`),不含动作词表——动作包装留 flow。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_events import MachinistModuleOption
    from sr_od.application.currency_war.kernel.cw_game_state import GameState


@dataclass(frozen=True)
class ModulePickDecision:
    """选模组决策。[索引定义] slot = 候选模组物理卡位 1 基(左→右 = 调用方传入候选序,
    对应对局状态 ``machinist_module_opts[slot - 1]``,与 ``MachinistModuleOption.slot`` 同基);
    取值时机 = 本帧决策期快照。reason = 归因串(仅观测)。"""

    slot: int
    # [索引定义] 坐标系: 候选模组物理卡位 1 基(左→右,与 MachinistModuleOption.slot 同基)
    #             取值时机: 本帧决策期快照
    reason: str


def decide(options: list[MachinistModuleOption], gs: GameState) -> ModulePickDecision:
    """机心巧匠改装弹窗选模组决策(初版启发式;纯值出口,flow 包装动作词表)。

    - 候选非空不可达(画面 op 守卫 fail 零盲发);仍以 ``slot=1`` 作空表兜底出口
      (纯防崩,reason 披露);
    - 排序键 ``(cost_key, slot)`` 小 = 优:角标漏读视同 0 价(价差 ≤ 1 金,误判代价
      可忽略);同价取最左;
    - reason:目标已是选中卡(ready ∧ selected == best)→ ``confirm-only``;
      否则 ``pick:{name}:cost={cost|unread}``,若已选的是另一张加 ``|switch-from:{slot}``
      (只披露;换选动作由流程侧按 need_select 落)。
    """
    if not options:
        return ModulePickDecision(slot=1, reason='machinist|empty-fallback')
    best = min(options, key=lambda o: (o.cost if o.cost is not None else 0, o.slot))
    cost_part = str(best.cost) if best.cost is not None else 'unread'
    selected = gs.machinist_module_selected_slot.value
    ready = gs.machinist_module_ready.value
    if ready and selected == best.slot:
        reason = f'machinist|confirm-only:{best.name}'
    else:
        reason = f'machinist|pick:{best.name}:cost={cost_part}'
        if ready and selected is not None and selected != best.slot:
            reason += f'|switch-from:{selected}'
    return ModulePickDecision(slot=best.slot, reason=reason)
