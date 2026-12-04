"""推导量计算器注册表:登记全部推导量的入口函数与依赖注册表清单,
审计按此表核对「数值随注册表重算,无自由参数」。
子形态·语料拟合:系数是对实机语料回归的拟合量(残差中位 0,随语料分布漂移),
不是可从注册表重算的推导量——审计须按「系数随重算物版本重算 + 漂移哨兵(对账持续偏差)在线监督」
单独核,禁与机制推导量混列放行。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class DerivedEntry:
    """推导量登记:入口函数 + 依赖注册表清单 + 子形态标记。"""

    name: str
    entry: str                    # 模块.函数(符号索引,懒解析防 import 环)
    registry_deps: tuple[str, ...]
    subtag: str = ''              # '语料拟合' = 语料拟合子形态


# : 推导量登记表(审计按此表核对;数值实现本体在 statefn 各模块)
ENTRIES: tuple[DerivedEntry, ...] = (
    DerivedEntry(
        'L_loss_exact', 'statefn.interest.loss_exact',
        ('cw_plane_table.GOLD_CAP_INTEREST',),
        # 双轨迹递推;cap 按 resolved 参数化
    ),
    DerivedEntry(
        'E_refreshes', 'statefn.odds.expected_refreshes',
        ('cw_shop_odds.REFRESH_PROB', 'cw_shop_odds.POOL_COPIES_PER_CARD',
         'cw_shop_odds.DISTINCT_CARDS_PER_COST'),
        # 超几何 DP(E 全走 taken 参数精确 DP)
    ),
    DerivedEntry(
        'p_bar_exact', 'statefn.odds.p_bar_exact',
        ('cw_shop_odds.REFRESH_PROB', 'cw_shop_odds.POOL_COPIES_PER_CARD',
         'cw_shop_odds.DISTINCT_CARDS_PER_COST',
         'cw_chars.CHARACTERS'),
        # 多项×超几何精确式(旧 union bound 高估 +8.1% 已勘误)
    ),
    DerivedEntry(
        'v_comp_table', 'statefn.vopt.v_comp_table',
        ('cw_shop_odds.expected_refreshes', 'cw_shop_odds.refresh_prob'),
        # 压缩表;线性律在非目标池近耗尽处失效,带外禁外推
    ),
    DerivedEntry(
        'delta_v_streak', 'statefn.vopt.delta_v_streak',
        ('cw_economy.STREAK_GOLD_TABLE', 'cw_economy.LOSS_GOLD_BY_NODE'),
        # 引擎口径 DP 两次求值相减
    ),
    DerivedEntry(
        'delta_interest_flow', 'statefn.horizon.delta_interest_flow',
        ('statefn.interest.INTEREST_CAP_SUP',
         'audit.proof_consts.LAMBDA3_WINDOW'),
        # Δ利息流̂ 生产式(上界形态;cap_sup 口径)
    ),
    DerivedEntry(
        'r_global', 'statefn.horizon.r_global',
        ('cw_game_state.node_seq_by_plane',),
        # R_全局:长度唯一真值源 = 场字段 node_seq_by_plane,None 回退默认表;
        # 长度由策略侧自算,禁另建长度常量。
    ),
    DerivedEntry(
        'difficulty_interim', 'statefn.lambda_death.difficulty_band',
        ('cw_investments.INVESTMENT_STRATEGIES',),
        # interim 兜底公式未实现(品质/遭遇/特殊三分量缺可观测载体):
        # 公式 = 难度 108基础 + 品质加成[银0/金3/棱彩6,远见豁免] + 遭遇等级[缺位置0]
        # + 特殊[伟大征服+当前连胜];现行 difficulty_band 只做真值优先半边,缺读 None 直返 None 落域外。
        subtag='语料拟合',
    ),
)


def entry_points() -> dict[str, Callable[..., object]]:
    """懒解析全部入口函数(审计钩子;import 失败即报=登记漂移信号)。"""
    import importlib
    pkg = 'sr_od.application.currency_war.strategies.impl.mandate_v1.'
    out: dict[str, Callable[..., object]] = {}
    for e in ENTRIES:
        mod_name, func_name = e.entry.rsplit('.', 1)
        mod = importlib.import_module(pkg + mod_name)
        out[e.name] = getattr(mod, func_name)
    return out


def subtag_of(name: str) -> str:
    """子形态查询('' = 机制推导量;'语料拟合' = 【推·语料拟合】)。"""
    for e in ENTRIES:
        if e.name == name:
            return e.subtag
    raise KeyError(f'unknown derived entry: {name}')


__all__ = ['ENTRIES', 'DerivedEntry', 'entry_points', 'subtag_of']
