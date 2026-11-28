"""criteria/buy——EV 买面(支配族 dominance_buy 已随通道退役删除
——富余买入并入 M6 一星兜底带,comp-structure-unification 3.4)。

动作发出面 = ``ev_buy_candidates`` + ``ev_buy_veto`` 一体(R7-1):候选生成
与否决门不可拆开旁路。**商店线适用范围申报**:EV 买候选的对象(店面牌)在
prep 黑板 ``shop_cards`` 恒 None(PrepObservation 契约,仅买牌阶段刷新)
——本面生产消费点在商店线(``decide_shop_screen``);本批 mandate_v1
商店线=冻结基线透传(见 bridge.py 解释性裁量),EV 买面的商店线接入调用
随判读批(步6)前的接入调用批落位,本模块提供判据本体与 fail-closed 语义。
"""
from __future__ import annotations

from dataclasses import dataclass

from sr_od.application.currency_war.strategies.impl.mandate_v1.audit import provisional
from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.vopt import (
    refund_full_star_ok,
    tier_match,
)


@dataclass
class BuyCandidate:
    """EV 买候选(序 3-5 追加支出域;字段坐标系:shop 槽位 0-based)。"""

    card_name: str
    cost: int
    star: int
    slot_idx: int          # 定长槽数组下标(0 基)= 物理槽-1(三态定长模型)
    reason: str = 'ev_buy'


def ev_buy_candidates(gold: int, s_reserve: int, shop_cards: list | None,
                      k_members: tuple[str, ...],
                      level: int = 1,
                      *,
                      window: frozenset[int] | None = None,
                      counters: dict | None = None,
                      ) -> tuple[list[BuyCandidate], str]:
    """EV 买候选生成(动作发出面前半)。

    fail 方向(R3-4 显式判据 fail-closed 常开):
    - ``shop_cards`` 无(商店线覆盖外/pick 帧域)⇒ 空候选 + 'shop_domain';
    - u/U_X 未标定(None)⇒ 序 3-5 消费无载 ⇒ 空候选 + 'u_unavailable'
      (对称 fail-closed:买面缺输入 = 不放行,E_rev 镜像);
    - 金 < cost + S 预留(检查点③覆盖 EV 买面;s_reserve =
      可变现利息线下界 g* − Σ活期退金投影,语义单一源 = shop.py 预算投影段)
      ⇒ 过滤 + 'ev_buy_s_reserve_reject' 分键计数(R3-R5 分键遥测)。
    候选第三类(R8-6 收窄):活跃窗口档内 ∧ 1★(refund_full)——
    2★+ 档内单无 EV 背书不发出。**单卡消费位窗口**(IMPL_ADV_R200 症5①:
    硬编码 {1,2,3} 占位删除)= 确定性查表(
    ``statefn/odds.card_search_window`` 整合带基准)。T_SEARCH_A
    布尔门已停用出本消费位(T1 短路径):
    生产消费位传帧级现算 ``window``(空集=真无窗口帧,非门控);
    ``window=None`` 保留旧调用面(V_MS 门缺读空集——T_SEARCH_A 注入态
    契约路径,生产不再经此)。
    """
    if not shop_cards:
        return [], 'shop_domain'
    if provisional.is_none('U_X'):
        return [], 'u_unavailable'
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.odds import (
        card_search_window,
    )
    out: list[BuyCandidate] = []
    if window is not None:
        t_search: frozenset[int] = window
    elif not provisional.is_none('T_SEARCH_A'):
        t_search = card_search_window(level)  # 单卡消费位:读法乙(旧调用面)
    else:
        t_search = frozenset()   # T_SEARCH_A None ⇒ 活跃窗口空(fail-closed)
    # slot_idx = 定长槽数组下标(0 基)= 物理槽-1(三态定长模型同源,
    # 用户三态裁定 2026-09-13):非 content 槽(empty/unknown)不产候选;
    # 禁再按紧缩 content 序取下标(定长数组含 empty 后两序分叉)。
    for i, slot in enumerate(shop_cards):
        card = getattr(slot, 'card', None)
        if getattr(slot, 'kind', '') != 'content' or card is None:
            continue
        if getattr(card, 'card_type', 'character') != 'character':
            continue    # 非角色卡(aha_equip 阿哈装备 / aha_special 特殊效果卡)
                        # 不进 EV 候选——非角色买法未建模,入列会被按角色卡评估
                        # 误买(与 shop_payload_content_cards 同一防线;读数本身
                        # 走 MCP extras 可见)
        name = getattr(card, 'char_id', '') or ''
        cost = int(getattr(card, 'cost', 0) or 0)
        star = int(getattr(card, 'star', 1) or 1)
        if name in k_members:
            continue            # 线内件走 M2 义务,非 EV 域
        if not tier_match(cost, t_search):
            continue
        if not refund_full_star_ok(star, cost):
            continue            # R11-2:发出背书仅 1★
        if gold - cost < s_reserve:
            # 检查点③(可变现下界):拒因分键计数(R3-R5)
            if counters is not None:
                counters['ev_buy_s_reserve_reject'] = \
                    counters.get('ev_buy_s_reserve_reject', 0) + 1
            continue
        out.append(BuyCandidate(name, cost, star, i))
    return out, ''


def ev_buy_veto(candidate: BuyCandidate, gold: int) -> tuple[bool, str]:
    """EV 买否决门(动作发出面后半;D 否决域先于放行,R20-7)。

    2★+ 不发出(L-R3-4 命题 3:无 EV 正性证明 ⇒ fail-closed);
    金不足(检查点①)⇒ 拒。
    """
    if candidate.star >= 2:
        return True, 'star2p_no_ev_backing'
    if gold < candidate.cost:
        return True, 'unaffordable'
    return False, ''
