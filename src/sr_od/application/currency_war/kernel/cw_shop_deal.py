"""货币战争 商店发牌采样器(kernel 侧纯采样,零字段写):sim ``deal_shop`` 与实机刷新上报随机态分支共用同一发牌代码——实机上采样是猜测(经 ``write_logic_rand`` 写随机态,观察覆盖差异 = 预期内),sim 里采样即状态副本真值。
纯度边界:只采样返回 payload,``gs`` 仅作只读输入(剩余牌库派生 + active_env 直出概率查表),禁在本模块写状态容器(把字段写搬进来会用随机态替换 sim 真值路径)。
数据源 = ``data/cw_shop_odds.py`` 概率注册表(REFRESH_PROB/SHOP_SLOTS)+ ``kernel/cw_pool.py`` 剩余牌库派生(drawable_names)+ ``kernel/cw_investments.ENV_SHOP_TWO_STAR_DEAL_PROB``(2★ 直出概率,环境白名单,表外恒 0)。
逐槽独立:费用档按 ``probs`` 加权掷点 → 档内可进店名集均匀抽名;同帧允许重复同名(无去重记载);直出 3 星概率 = 0(仅建模明确效果触发的变费/升星)。
强制费用档整店发牌(:func:`sample_shop_deal_forced`)= 卡面「开启一个由N个独特M费角色组成的商店」的显式例外通道(费用档定死 + unique 去重均为卡面明文)。
"""
from __future__ import annotations

import random

from sr_od.application.currency_war.data.cw_shop_odds import (
    REFRESH_PROB,
    SHOP_SLOTS,
)
from sr_od.application.currency_war.kernel.cw_economy import effective_refresh_prob
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    ShopCard,
    ShopPayload,
    ShopSlot,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_SHOP_TWO_STAR_DEAL_PROB,
)
from sr_od.application.currency_war.kernel.cw_pool import drawable_names
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()


def sample_shop_deal(gs: GameState, rng: random.Random, *, level: int,
                     probs: dict[int, float] | None = None) -> ShopPayload:
    """整店 5 槽发牌采样(纯函数;返回 payload,零字段写——纯度边界见模块头)。逐槽独立:费用档按 ``probs``(缺省基线表 ``REFRESH_PROB[level]``)加权掷点 → :func:`drawable_names` 名集均匀抽名;名集空(该档池被清空/低等级无该档)→ 槽留 empty。
    2★ 直出分支:``ENV_SHOP_TWO_STAR_DEAL_PROB`` 命中当前 ``active_env`` 时,每个非空槽在抽名后独立掷 ``rng.random() < p``,命中则该卡升 2★(cost = 基准费×3;翻星在名集过滤后,不改名集语义)。
    掷点仅在 p>0 时进行(短路)——表外环境的随机数消耗序列与无本分支实现逐位一致。
    """
    dist = probs if probs is not None else REFRESH_PROB.get(level, {})
    costs = [c for c, p in dist.items() if p > 0]
    two_star_p = ENV_SHOP_TWO_STAR_DEAL_PROB.get(
        str(gs.active_env.value or ''), 0.0)
    slots: list[ShopSlot] = []
    for i in range(SHOP_SLOTS):
        card: ShopCard | None = None
        if costs:
            cost = rng.choices(costs, weights=[dist[c] for c in costs],
                               k=1)[0]
            names = drawable_names(gs, cost)
            if names:
                name = rng.choice(names)
                ch = _CW.get_char(name)
                if ch is None:
                    # 名集可能产未注册名(观测噪声/桩残留):拒绝产卡,槽留空。
                    # 守卫分支先于 2★ 掷点,注册名路径的随机数消耗序列不受影响。
                    continue
                star = 1
                if two_star_p > 0 and rng.random() < two_star_p:
                    star = 2
                    cost = cost * 3
                card = ShopCard(
                    name=name, faction=(ch.factions or ('散',))[0],
                    cost=cost, star=star, cost_source='roster', slot=i + 1)
        slots.append(ShopSlot(kind='content' if card is not None
                              else 'empty', card=card))
    return ShopPayload(cards=slots,
                       refresh_probs={int(k): float(v)
                                      for k, v in (probs or dist).items()
                                      if v > 0})


def state_deal_probs(gs: GameState, level: int) -> dict[int, float]:
    """GameState 感知的发牌概率表(逐档经 :func:`cw_economy.effective_refresh_prob` 取值)。
    观测概率条在场 = 真值直用(轮岗翻倍档含在内);缺读/缺键/≤0 逐档退基线表。"""
    probs = {cost: effective_refresh_prob(gs, level, cost)
             for cost in range(1, 6)}
    return {cost: p for cost, p in probs.items() if p > 0}


def sample_shop_deal_forced(gs: GameState, rng: random.Random, *, cost: int,
                            unique: bool, level: int) -> ShopPayload:
    """强制费用档整店发牌采样(纯函数;零字段写,纯度边界同模块头),对应卡面语「开启一个由5个独特N费角色组成的商店」。与基线 :func:`sample_shop_deal` 两处分叉(均为卡面明文):①费用档定死不掷点;②``unique=True`` 同帧去重。
    名集 = :func:`drawable_names`;unique 分支 = ``rng.sample`` 无放回一次抽 min(SHOP_SLOTS, len(名集)) 名,非 unique 分支 = 逐槽 ``rng.choice``。名集空 → 5 槽全 empty;不足 → 填尽量多、余槽留 empty(短缺由调用方披露计数)。
    2★ 直出翻星与基线共享:``ENV_SHOP_TWO_STAR_DEAL_PROB`` 命中 active_env 时每个非空槽抽名后独立掷,命中升 2★(cost×3,unique 去重以名集为界,翻星不改名);``refresh_probs`` = :func:`state_deal_probs` 现值(刷新概率显示面与本卡无关,维持现值)。
    """
    names = drawable_names(gs, cost)
    two_star_p = ENV_SHOP_TWO_STAR_DEAL_PROB.get(
        str(gs.active_env.value or ''), 0.0)
    slots: list[ShopSlot] = []
    picked = (rng.sample(names, min(SHOP_SLOTS, len(names)))
              if unique and names else [])
    for i in range(SHOP_SLOTS):
        card: ShopCard | None = None
        if i < len(picked):
            name = picked[i]
            card_cost = cost
        elif not unique and names:
            name = rng.choice(names)
            card_cost = cost
        else:
            slots.append(ShopSlot(kind='empty'))
            continue
        ch = _CW.get_char(name)
        if ch is None:
            # 名集可能产未注册名(观测噪声/桩残留):拒绝产卡,槽留空。
            slots.append(ShopSlot(kind='empty'))
            continue
        star = 1
        if two_star_p > 0 and rng.random() < two_star_p:
            star = 2
            card_cost = cost * 3
        card = ShopCard(
            name=name, faction=(ch.factions or ('散',))[0],
            cost=card_cost, star=star, cost_source='roster', slot=i + 1)
        slots.append(ShopSlot(kind='content', card=card))
    return ShopPayload(cards=slots,
                       refresh_probs=state_deal_probs(gs, level))
