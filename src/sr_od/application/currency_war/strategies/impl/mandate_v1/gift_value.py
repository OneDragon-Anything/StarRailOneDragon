"""赠卡价值(mandate_v1 共用模块)。
具名赠卡(登记表 ENV_GIFTS):档位由 kernel cw_comps.gift_hit_tier 判定,本模块只做「档→分」映射(GIFT_TIER_SCORE);advisor(付费顾问期权)再乘 ADVISOR_DISCOUNT。白得卡全员集外 → 赠卡分自然为 0,不把整环境清零(环境其余成分照常计分)。
随机阵营赠卡(概念股「获得【某阵营】角色」):该阵营注册成员在候选名单(core∪shared)中出现者的档位分算术平均(随机发放取无偏期望,具名发放取最高档);无成员已登记 → 0。
策略卡具名发放不走本文件的具名/随机口径:走 kernel STRATEGY_GRANTS + grant_gift_value(GiftGrant 直驱,登记表差异在调用方)。
两屏共用面 = 档→分映射(GIFT_TIER_SCORE)与 advisor 折减。
"""
from __future__ import annotations

from sr_od.application.currency_war.kernel.cw_comps import gift_hit_tier
from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_GIFTS,
    GiftGrant,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 赠卡档分,键 = cw_comps.gift_hit_tier 返回档('core'|'shared'|'off')。
#: core=50(白得一条 A 线核心 ≈ 半条 A 线方向分量级);shared=20(常用成员);off=0(无消费方)。
#: 三档任一缺键由 invest_env 构建期校验拦下。
GIFT_TIER_SCORE: dict[str, float] = {
    'core': 50.0,
    'shared': 20.0,
    'off': 0.0,
}

#: advisor 折减系数:同档分 × 0.5。付费顾问还要再花店价并占购买预算,
#: 同档价值严格低于白得,故打折。
ADVISOR_DISCOUNT: float = 0.5


def grant_gift_value(grant: GiftGrant,
                     evicted: frozenset[str] | set[str]) -> float:
    """GiftGrant 直驱赠卡分:档位 = kernel gift_hit_tier(即时集取最高档、条件集降一档;evicted 名单传导免费获得),按 GIFT_TIER_SCORE 映射,advisor 再乘 ADVISOR_DISCOUNT。"""
    score = GIFT_TIER_SCORE[gift_hit_tier(grant, evicted)]
    if grant.advisor:
        score *= ADVISOR_DISCOUNT
    return score


def named_gift_value(env_name: str,
                     evicted: frozenset[str] | set[str]) -> float:
    """具名赠卡分:查 ENV_GIFTS 后委托 grant_gift_value;未登记环境 → 0。"""
    grant = ENV_GIFTS.get(env_name)
    if grant is None:
        return 0.0
    return grant_gift_value(grant, evicted)


def random_faction_gift_value(faction: str,
                              evicted: frozenset[str] | set[str]) -> float:
    """随机阵营赠卡分(概念股「获得【某阵营】角色」):成员档位 = 对单角色合成 GiftGrant(chars_immediate=(名,)) 调 gift_hit_tier——单角色即时发放的命中档即其最高身份档,复用 kernel 档位机器、勿二次推导。
    tier='off'(core∪shared 两名单皆不在)的成员不入平均分母;全员集外 → 0(防除零)。
    """
    if not faction:
        return 0.0
    evicted = frozenset(evicted)
    scores: list[float] = []
    for member in _CW.chars_by_faction(faction):
        grant = GiftGrant(chars_immediate=(member.name,))
        tier = gift_hit_tier(grant, evicted)
        if tier != 'off':
            scores.append(GIFT_TIER_SCORE[tier])
    if not scores:
        return 0.0
    return sum(scores) / len(scores)
