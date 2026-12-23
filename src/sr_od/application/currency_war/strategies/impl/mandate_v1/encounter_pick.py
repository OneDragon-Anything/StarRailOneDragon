"""遭遇画面策略:选难度档二选一 + 每个遭遇节点一次分支刷新。决策 = κ_S
三态(足量/边缘/不足)+ 边缘态难度天花板 + 经验档层(t ≥ 5 需本局该档
killed=True 正证据)+ 奖励档序 tiebreak + 刷新阀。窗口 = 最近 2 个
普通战斗行;刷新闸内嵌读 ``gs.encounter_refresh_left``(None = 未观察
→ 不可刷,fail-closed)∧ 本节点未建议过(节点键集 =
StrategyState.encounter_refreshed_nodes,机制同 chimera_refreshed_nodes)。
输出 = 纯值 dataclass,动作包装留 flow。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.services.currency_war.currency_war_service import CurrencyWarService

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_events import (
        EncounterOption,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
        StrategyState,
    )

_CW = CurrencyWarService()

# ===== 立场常量区(两闸门值集中一处)=====
# 任一常量置 None = 立场未过目 → :func:`decide` 走回退态:
# 恒最低档零刷新,reason = 'e3-simple|dark-fallback:stance-unconfirmed'。

#: 边缘态可及难度天花板:κ_S = 边缘时难度档 t ≤ 本值才可及(保守向取值)。
EDGE_CAP: int | None = 2

#: 奖励偏好序闸:True = 下方 reward_tier 档序(钻 0 < 装备 1 < 金币 2 < 末档 3)已确认;
#: None = 未确认 → decide 走回退态。
REWARD_ORDER_APPROVED: bool | None = True

# ===== fill 双定案槽 + 策略层注入面 =====

#: 进度条填充方向定案:'forward'(红=已推进)/'inverted'(红=未完成,判据量
#: 改 1−fill)/None = 未定案 → fill 分支不激活(照旧 fail-closed)。
PROGRESS_BAR_DIRECTION: str | None = None
#: 进度条语义定案:'node'(节点内归一,1/2 阈值论证前提)/'plane'(位面
#: 累计,败局 fill 分级证据不采信)/None = 未定案 → fill 分支不激活。
BAR_SEMANTICS: str | None = None

#: 败局侧 fill 判「不足」的阈值(节点内归一语义的对称中点);
#: 条语义/方向未定案前 fill 分支不激活,删失分支独立成立。
_FILL_EDGE_THRESHOLD = 0.5

#: 注入口合法键 = fill 双键(与 kernel 侧 D_ENC_VARIANT 注入口互不相通)。
_CALIBRATABLE = ('PROGRESS_BAR_DIRECTION', 'BAR_SEMANTICS')


def apply_calibration(**kw: object) -> None:
    """fill 双槽定案值注入(只填 None 槽,幂等)。
    非 None 现值不覆盖(重放安全);未知键名抛错(防拼写错静默丢注入,
    也防误注入 kernel 侧 D_ENC_VARIANT 键——两注入口互不可见)。
    测试清场经 :func:`reset_calibration`。
    """
    mod = sys.modules[__name__]
    for k, v in kw.items():
        if k not in _CALIBRATABLE:
            raise KeyError(f'encounter_pick.apply_calibration: '
                           f'未知标定键 {k!r}(合法键 = {_CALIBRATABLE})')
        if getattr(mod, k) is None:
            setattr(mod, k, v)


def reset_calibration() -> None:
    """fill 双槽清 None(测试 fixture 清场用;生产禁调)。"""
    mod = sys.modules[__name__]
    for k in _CALIBRATABLE:
        setattr(mod, k, None)


# ===== κ_S 能力态三态表(窗口两场 killed → 足量/边缘/不足)=====

def _kappa_state(w1: bool | None, w2: bool | None,
                 fill_old: float | None, fill_new: float | None) -> str:
    """窗口两场 → 能力态('足量'/'边缘'/'不足')。
    w1/w2 = 两场 killed(None = 删失);fill 分支 = 恰一胜时败局侧按
    进度填充率降档(进度条语义/方向定案前不激活)。删失优先于
    fill 分支(整场按删失计)。
    """
    if w1 is None and w2 is None:
        return '不足'
    if w1 is True and w2 is True:
        return '足量'
    wins = (w1 is True) + (w2 is True)
    if wins == 1:
        other = w2 if w1 is True else w1
        if other is None:
            return '边缘'
        # other is False(败局):fill 分支仅在 (a)+forward 定案后激活
        fill_defeat = fill_old if other is w1 else fill_new
        if (BAR_SEMANTICS == 'node' and PROGRESS_BAR_DIRECTION == 'forward'
                and fill_defeat is not None
                and fill_defeat < _FILL_EDGE_THRESHOLD):
            return '不足'
        return '边缘'
    return '不足'   # 两场全败(wins == 0 且非全删失)


# ===== 奖励 tiebreak 映射(E-1;词表 → 偏好档,预注册映射无价值数值)=====

#: 奖励偏好档序(小 = 优):钻 > 装备(装备档只含装备注册表的条目) > 金币 >
#: 未映射(末档)。序的过目登记 = 立场常量区 REWARD_ORDER_APPROVED。
_REWARD_TIER_DIAMOND = 0
_REWARD_TIER_EQUIP = 1
_REWARD_TIER_GOLD = 2
_REWARD_TIER_UNMAPPED = 3


def reward_tier(text: str) -> int:
    """奖励预览文本 → tiebreak 偏好档(纯函数)。
    序:命中钻石注册表 → 钻档;命中装备注册表 → 装备档;含「金币」
    字面 → 金币档;映射不到(含空文本/奖励预览缺失/消耗品与占席
    道具名)→ 末档。钻石检测集 = kernel/cw_obs_core.DIAMOND_EQUIP_NAMES。
    """
    from sr_od.application.currency_war.kernel.cw_obs_core import (
        DIAMOND_EQUIP_NAMES,
    )
    t = (text or '').strip()
    if not t:
        return _REWARD_TIER_UNMAPPED
    if any(d in t for d in DIAMOND_EQUIP_NAMES):
        return _REWARD_TIER_DIAMOND
    if t in _CW.equipment_roster:
        return _REWARD_TIER_EQUIP
    if '金币' in t:
        return _REWARD_TIER_GOLD
    return _REWARD_TIER_UNMAPPED


# ===== 输出契约(纯值 dataclass,不含动作词表)=====

@dataclass(frozen=True)
class EncounterPickDecision:
    """选档决策。
    [索引定义] slot = 遭遇候选物理槽位 1 基(左→右 = 画面卡列序,对应
    ``options[slot - 1]``,与选项 ``EncounterOption.slot`` 同一坐标系;
    取值时机 = 本帧决策期快照,恒稳);reason = 归因串(仅观测)。
    """
    slot: int
    # [索引定义] 坐标系: 遭遇候选物理槽位 1 基(左→右,与 EncounterOption.slot 同基)
    #             取值时机: 本帧决策期快照
    reason: str


@dataclass(frozen=True)
class EncounterRefreshSuggestion:
    """分支刷新建议(每个遭遇节点 ≤1 次,发建议帧加节点键,键集 =
    ``StrategyState.encounter_refreshed_nodes``;动作包装
    CwActionRefreshNodeOptionsParam 留 flow,次数闸已内嵌 :func:`decide`)。"""
    reason: str


# ===== 决策本体 =====

def _lowest_slot(options: list[EncounterOption]) -> int:
    """最低档 1 基槽位号(fail 向/重拍回退态的机械执行目标;并列取输入序先)。"""
    if not options:
        return 1
    return min(options, key=lambda o: o.difficulty).slot


def _empty_reachable_frame(options: list[EncounterOption], gs: GameState,
                           state: StrategyState, why: str,
                           ) -> EncounterPickDecision | EncounterRefreshSuggestion:
    """可及集空帧的刷新阀(fail-closed):剩余 ≥1 ∧ 本节点未建议过 → 建议刷
    (发建议帧加节点键);None(未观察)/0(本节点刷尽)/键已在 → 落最低档。
    读 ``gs.encounter_refresh_left``。"""
    left = gs.encounter_refresh_left.value
    node = getattr(gs.node_pos, 'value', None)
    key = (node[0], node[1]) if node is not None else (None, None)
    if (left is not None and left >= 1
            and key not in state.encounter_refreshed_nodes):
        state.encounter_refreshed_nodes.add(key)
        return EncounterRefreshSuggestion(
            reason=f'e3-simple|refresh-valve:{why}')
    return EncounterPickDecision(
        slot=_lowest_slot(options),
        reason=f'e3-simple|dark-fallback:{why}')


def decide(options: list[EncounterOption], gs: GameState,
           state: StrategyState,
           ) -> EncounterPickDecision | EncounterRefreshSuggestion:
    """遭遇选档决策(能力态直通形;纯值出口,flow 包装动作词表)。
    决策序:立场过目门 → 窗口提取(最近 2 普战行,<2 = 窗口不足独立态)
    → κ_S 三态(不足 → 阀)→ 可及集(cap 过滤在前;t ≤ 4 直判,
    t ≥ 5 经验档层交集)→ 空集 → 阀 → 选档(difficulty 最高主序,
    同档 tiebreak 档序小 = 优,仍并列输入序先)。
    - options = 屏上候选(左→右 = 画面卡列序);
    - state = 策略器一局状态,刷新阀经 ``encounter_refreshed_nodes`` 键集
      保证每个遭遇节点至多建议一次(节点推进落账后节点键换新,可再建议);
    - 空候选帧 → slot=1 no-options(现役观察层守卫下不可达);
    - 刷新次数闸内嵌:读剩余语义 + 节点键集(机制同 chimera_pick)。
    """
    if not options:
        return EncounterPickDecision(slot=1, reason='no-options')
    if EDGE_CAP is None or REWARD_ORDER_APPROVED is None:
        # 立场未过目 → 重拍回退态:恒最低档零刷新(窗口/κ_S 不评估)
        return EncounterPickDecision(
            slot=_lowest_slot(options),
            reason='e3-simple|dark-fallback:stance-unconfirmed')
    ring = gs.settlement_ring
    log = gs.encounter_log
    window = ring.last_normal_battles(2)
    if len(window) < 2:
        # 窗口不足独立态(数据不足 ≠ 能力不足,与 κ_S「不足」分因可判读)
        return _empty_reachable_frame(options, gs, state, 'window-insufficient')
    w_new, w_old = window[1], window[0]
    kappa = _kappa_state(w_old.killed, w_new.killed,
                         w_old.progress_fill_ratio, w_new.progress_fill_ratio)
    if kappa == '不足':
        return _empty_reachable_frame(options, gs, state, 'kappa-不足')
    # 可及集:cap 过滤在前——边缘态 t ≥ 3 全排除;足量态 cap = 6(档位值域上界)。
    cap = EDGE_CAP if kappa == '边缘' else 6
    reachable: list[EncounterOption] = []
    for opt in options:
        t = opt.difficulty
        if t > cap:
            continue
        if t <= 4:
            # t ≤ 4:按能力态直接判(零标定可及)。
            reachable.append(opt)
        elif log.tier_cleared(t):
            # 其五/六(无静态判据档):经验证据 = 本局该档存在 killed=True
            # 遭遇行——遭遇奖励按伤害进度达标制,killed=True 蕴含达标。
            reachable.append(opt)
    if not reachable:
        return _empty_reachable_frame(options, gs, state, 'empty-reachable')
    # 选档主序:difficulty 最高;同档并列 → tiebreak 档序(小 = 优);
    # 仍并列 → 输入序先(EncounterOption.slot = 画面卡列序 1 基)
    best_t = max(o.difficulty for o in reachable)
    cands = [(o, reward_tier('/'.join(o.rewards)))
             for o in reachable if o.difficulty == best_t]
    pick_opt = min(cands, key=lambda p: (p[1], p[0].slot))[0]
    return EncounterPickDecision(
        slot=pick_opt.slot,
        reason=f'e3-simple|pick:t{best_t}|kappa={kappa}')
