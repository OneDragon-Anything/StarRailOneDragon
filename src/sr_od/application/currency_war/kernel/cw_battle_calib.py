"""货币战争战斗校准与板面聚合函数族:
- 结算成型度键(:func:`_settle_rung` 四体系达成数 / :func:`deployed_star_depth` 净星深),sim power_model 特征面消费;
- 板面聚合族(:func:`_board_factions_of` 阵营/流派计数,与 board 非同一口径;:func:`_engines_count` 薄委托 knowledge/cw_engine_facts);
- 商店轮岗概率表(:func:`roll_rotation_per_stage` sim 抽店;:func:`_roll_rotation` 旧树 replay 交叉核对保留)。
桩点契约:消费方函数内懒 import 本模块符号(属性动态解析),monkeypatch 钉本模块符号,禁 shim。
"""
from __future__ import annotations

import random

from sr_od.application.currency_war.data.cw_shop_odds import (
    REFRESH_PROB,
    ROTATION_CHANCE,
    rotation_probs,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    deployed_rows_of,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()


def deployed_star_depth(gs: GameState) -> int:
    """净星深 = 上场件 Σ(star−1)(全量口径,纯 state 可算;消费点 = sim power_model 星级深度特征)。
    已知边界:2★→3★ 合并键 −1(3 副本 Σ(star−1)=3 → 载体 2),仅当键恰为 3 的倍数时跨桶。
    """
    front, back = deployed_rows_of(gs)
    return sum(int(getattr(d, 'star', 1) or 1) - 1
               for d in (*front, *back) if d is not None)


def _settle_rung(gs: GameState) -> int:
    """结算时点成型度 rung(四体系达成数;sim power_model 特征面消费)。
    口径 = _engines_count(仙舟3/列车2/DOT2/希儿系);输入 = board 全集(_recount_board,星徽贡献并计)+上场名单(希儿系单卡判据)。
    """
    from sr_od.application.currency_war.kernel.cw_bond_equips import _recount_board
    front, back = deployed_rows_of(gs)
    _bf = _recount_board([*front, *back])
    _names = frozenset(d.char_id for d in (*front, *back)
                       if d is not None and getattr(d, 'char_id', ''))
    return _engines_count(_bf, _names)


def _board_factions_of(deployed) -> dict[str, int]:
    """上场角色的阵营与流派计数:按角色注册表另算的近似实现,只数阵营与流派,
    不含独立羁绊与装备授予的羁绊;与 board(``_recount_board``)不是同一口径。消费点 = cw_win_features。
    """
    out: dict[str, int] = {}
    for d in (deployed or []):
        if d is None:
            continue
        cid = str(getattr(d, 'char_id', '') or '')
        ch = _CW.get_char(cid) if cid else None
        if ch is None:
            continue
        tags = (ch.factions or ()) + (ch.schools or ())
        for f in tags:
            out[f] = out.get(f, 0) + 1
    return out


#: 公开别名(成型/镜像类消费一律经此名;私有名仅供本模块历史调用点)。
board_factions_of = _board_factions_of


def _engines_count(board_factions: dict[str, int],
                   deployed_names: frozenset[str] | set[str] = frozenset()
                   ) -> int:
    """过渡体系达成数(三选几+希儿系;两两组合=过渡成型);本体 = knowledge/cw_engine_facts.engines_count。
    希儿系 = 希儿在场 AND(量子同频≥2 OR 贝洛伯格≥2),与三羁绊同级可组合。
    """
    from sr_od.application.currency_war.knowledge.cw_engine_facts import (
        engines_count as _impl,
    )
    return _impl(board_factions, deployed_names)


def _roll_rotation(rng: random.Random, level: int) -> dict[int, float] | None:
    """本备战期轮岗事件(旧树 replay 交叉核对口径保留,勿在新消费点使用——运行时用 :func:`roll_rotation_per_stage`)。
    概率 ROTATION_CHANCE 掷中 → 随机一档(基线 0<p<0.5)翻倍 → 完整概率表;未掷中/无翻倍档 → None(基线表)。
    """
    if rng.random() >= ROTATION_CHANCE:
        return None
    base = REFRESH_PROB.get(level, {})
    tiers = [c for c, p in base.items() if 0 < p < 0.5]
    if not tiers:
        return None
    return rotation_probs(level, rng.choice(tiers))


def roll_rotation_per_stage(rng: random.Random, level: int) -> dict[int, float] | None:
    """已选轮岗环境的本备战期概率表(机制 = _CW.plaza_portals id=114「每个备战阶段重新随机」,每阶段 100% 生效、重掷翻倍档)。
    翻倍档分布 = 费用档 1/5 均匀系为建模假设(实机待核);不可行档(基线 p=0 或 2p≥1)从可行档内均匀重掷,全不可行 → None 退基线。
    生产真值仍是读屏概率条(parse_prob_bar),本函数只服务 sim 抽店。
    """
    base = REFRESH_PROB.get(level, {})
    tiers = [c for c, p in base.items() if 0 < p < 0.5]
    if not tiers:
        return None
    return rotation_probs(level, rng.choice(tiers))
