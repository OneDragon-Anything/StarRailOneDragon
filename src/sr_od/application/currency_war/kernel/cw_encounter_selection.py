"""货币战争 遭遇结算观测基建(环 + 经验表 + 兑现回调)+ 装填拨盘槽。
- 结算观测环 SettlementRing 与遭遇经验表 EncounterLog(GameState 平级结构,生命周期 = 局);
- 结算行入环单一写端 record_settlement_row;遭遇奖励兑现回调 claim_encounter_reward(记账语义,非选档策略)。
遭遇选档判据在策略层 strategies/impl/mandate_v1/encounter_pick.py,本模块不含选档打分。
D_ENC_VARIANT 装填拨盘(本模块唯一标定槽):遭遇结算行 difficulty_node 装填分支,None = 未定案(普战行 observation 直装、遭遇行恒 None)、'i' = 装遭遇自身备战帧敌方难度读数、'ii' = 装前一普战写入值;定案批/测试经 apply_calibration 注入(只填 None 槽,幂等)。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.obs.cw_settlement_obs import (
        RoundOutcome,
    )

# ===== 装填拨盘槽(唯一标定槽;选档判据面已迁策略层,本槽仅剩装填语义)=====

#: D_enc 读点归属:'i' = 装遭遇自身备战帧敌方难度读数;'ii' = 装前一普战写入值;
#: None = 未定案(普战行 observation 直装、遭遇行恒 None)。拨动的是 D_enc 的记账口径,
#: 选档判据已不读它。
D_ENC_VARIANT: str | None = None

# ===== 注入面(只填 None 槽,幂等)=====

_CALIBRATABLE = ('D_ENC_VARIANT',)


def apply_calibration(**kw: object) -> None:
    """标定值注入:只填 None 槽,幂等,非 None 现值不覆盖(重放/重跑安全),未知键名抛错(防拼写错静默丢注入)。测试注入也走本口。"""
    import sys
    mod = sys.modules[__name__]
    for k, v in kw.items():
        if k not in _CALIBRATABLE:
            raise KeyError(f'cw_encounter_selection.apply_calibration: '
                           f'未知标定键 {k!r}(合法键 = {_CALIBRATABLE})')
        if getattr(mod, k) is None:
            setattr(mod, k, v)


def reset_calibration() -> None:
    """全槽清 None(测试 fixture 清场用;生产禁调)。"""
    import sys
    mod = sys.modules[__name__]
    for k in _CALIBRATABLE:
        setattr(mod, k, None)


# ===== 结算观测环 + 遭遇经验表(GameState 平级新结构;生命周期 = 局)=====

#: 环深 10 = 窗口 2 行 + 同位面极端夹行 7 + 工程余量;跨位面叠加形态需求可达 12 > 10,
#: 窗口不足两行 = 不足态,fail-closed 安全降级。
SETTLEMENT_RING_DEPTH: int = 10


@dataclass
class _RingRow:
    """环行 = RoundOutcome 的判据消费子集(浅拷贝语义;不回写观测半)。"""
    plane: int
    round_num: int
    node_type: str
    killed: bool | None
    progress_fill_ratio: float | None
    difficulty_node: float | None
    encounter_tier: int | None
    #: 战后小队 HP(RoundOutcome.hp_after 透传;None = 读缺/删失)。消费面 = 完胜判定的
    #: 「相邻两结算帧 hp 差分」基准(hp 只在结算与卡面效果处变化,相邻结算帧间 hp 差 =
    #: 本场损血);宁缺勿造:None 不参与判定。
    hp_after: int | None = None


class SettlementRing:
    """结算观测环:只收产结算屏节点行(普通战斗/遭遇/boss/巨星/精英/奖励;补给零行);
    同场去重合并,键 = (plane, round_num),后到行缺字段不覆盖先行行已有值;深度旋转淘汰最旧行;
    生命周期 = 局,开局 reset 清空。
    """

    def __init__(self) -> None:
        self._rows: deque[_RingRow] = deque(maxlen=SETTLEMENT_RING_DEPTH)

    def reset(self) -> None:
        """开局清空(生命周期 = 局)。"""
        self._rows.clear()

    def offer(self, row: _RingRow) -> str:
        """入环(去重合并)→ 归因:'ring'(新行)/'merged'(同键合并)。"""
        for i, old in enumerate(reversed(self._rows)):
            if old.plane == row.plane and old.round_num == row.round_num:
                j = len(self._rows) - 1 - i
                kept = self._rows[j]
                self._rows[j] = _RingRow(
                    plane=kept.plane, round_num=kept.round_num,
                    node_type=kept.node_type,
                    killed=kept.killed if kept.killed is not None else row.killed,
                    progress_fill_ratio=(kept.progress_fill_ratio
                                         if kept.progress_fill_ratio is not None
                                         else row.progress_fill_ratio),
                    difficulty_node=(kept.difficulty_node
                                     if kept.difficulty_node is not None
                                     else row.difficulty_node),
                    encounter_tier=(kept.encounter_tier
                                    if kept.encounter_tier is not None
                                    else row.encounter_tier),
                    hp_after=(kept.hp_after if kept.hp_after is not None
                              else row.hp_after))
                return 'merged'
        self._rows.append(row)
        return 'ring'

    def last_normal_battles(self, n: int = 2) -> list[_RingRow]:
        """最近 n 个普通战斗行(窗口提取;不足 n = 返回实有行)。"""
        return [r for r in self._rows if r.node_type == '普通战斗'][-n:]

    def last_row(self) -> _RingRow | None:
        """尾行(最近结算行;空环 None)。"""
        return self._rows[-1] if self._rows else None

    def last_two_rows(self) -> list[_RingRow]:
        """最近至多两行(时序旧→新,[-1] = 尾行;不足返回实有行)。"""
        return list(self._rows)[-2:]

    def __len__(self) -> int:
        return len(self._rows)


class EncounterLog:
    """遭遇经验表(本局全量遭遇行,环旋转不丢经验行)。其五/其六经验档的唯一可及通道:该档存在 killed=True 的历史遭遇行 → 可及。生命周期 = 局。"""

    def __init__(self) -> None:
        self._rows: list[_RingRow] = []

    def reset(self) -> None:
        """开局清空。"""
        self._rows.clear()

    def append(self, row: _RingRow) -> None:
        if row.node_type == '遭遇':
            self._rows.append(row)

    def tier_cleared(self, tier: int) -> bool:
        """该难度档本局是否存在 killed=True 遭遇行(经验正证据)。"""
        return any(r.encounter_tier == tier and r.killed is True
                   for r in self._rows)


def game_start_reset(gs: GameState) -> None:
    """开局清空(生命周期 = 局)。全仓零调用——环/经验表每局由 GameState 平级字段 default_factory 全新创建承担生命周期;本钩子 = 显式复位保留口。"""
    gs.settlement_ring.reset()
    gs.encounter_log.reset()


def record_settlement_row(gs: GameState, outcome: RoundOutcome, *,
                          plane: int, round_num: int, node_type: str,
                          difficulty_node: float | None,
                          encounter_tier: int | None,
                          residual: bool = False,
                          suppressed: bool = False) -> str:
    """结算行入环单一写端(守卫两分支汇合后调用):suppressed=True(killed 非 False 的遥测行)与 residual=True(relaunch 残留结算屏行)均不入环;其余去重合并入环,遭遇行同步入经验表。
    residual 判定值来自结算处理入口一次判定后落存的标志,禁二次调用判定(_mark_relaunch_residual 带首见副作用,重复调用恒 False)。
    Returns: 归因串('suppressed'/'residual-dropped'/'ring'/'merged')。
    """
    if suppressed:
        return 'suppressed'
    if residual:
        return 'residual-dropped'
    row = _RingRow(plane=plane, round_num=round_num, node_type=node_type,
                   killed=outcome.killed,
                   progress_fill_ratio=outcome.progress_fill_ratio,
                   difficulty_node=difficulty_node,
                   encounter_tier=encounter_tier,
                   hp_after=outcome.hp_after)
    verdict = gs.settlement_ring.offer(row)
    gs.encounter_log.append(row)
    return verdict


# ===== 遭遇奖励兑现回调(结算确认链插入位置)=====

def claim_encounter_reward(gs: GameState) -> str:
    """遭遇奖励兑现(纯状态容器读零读屏;CwOpSettleConfirm 确认点击后、推进上报前调——先记账后推进)。
    判据 = 双证:gs.node 镜像 node_kind_of == 'encounter' ∧ settlement_ring 尾行 node_type == '遭遇'(双证同源,镜像缺失的遭遇局会漏兑现——漏记非误记);达标 = settlement.progress_delta > 0 单判(遭遇奖励 = 伤害进度达标制,非清场制),None = 删失不兑现;chosen_encounter 在场 = 消费票。
    兑现 = 写 encounter_reward_claimed(所选 (难度档,奖励文本))并随即清 chosen_encounter(单次消费,防重入重复兑现)。数值不直写(防双源):金币真值 = settle_truth 结算读数、随机 4费角色 = bench 观察,本记录只是语义账面。
    Returns: 归因串('not-encounter'/'ring-mismatch'/'not-qualified'/'no-chosen'/'claimed')。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        ChannelSig,
        node_kind_of,
    )
    if node_kind_of(gs) != 'encounter':
        return 'not-encounter'
    _tail = gs.settlement_ring.last_row()
    if _tail is None or _tail.node_type != '遭遇':
        return 'ring-mismatch'
    _st = gs.settlement.value
    if _st is None or _st.progress_delta is None \
            or int(_st.progress_delta) <= 0:
        return 'not-qualified'
    _chosen = gs.chosen_encounter.value
    if not isinstance(_chosen, tuple) or not _chosen:
        return 'no-chosen'
    _sig = ChannelSig(family='logic_action',
                      actor='CwOpSettleConfirm', mode='compute')
    gs.write_logic(gs.encounter_reward_claimed,
                   (int(_chosen[0]), str(_chosen[1])),
                   produced_by='CwOpSettleConfirm', sig=_sig)
    gs.write_logic(gs.chosen_encounter, None,
                   produced_by='CwOpSettleConfirm', sig=_sig)
    return 'claimed'
