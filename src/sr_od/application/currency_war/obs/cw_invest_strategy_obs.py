"""货币战争 投资策略画面的读法:三张候选卡的名字 + 逐卡刷新剩余次数。

入口是 :func:`read_invest_strategy_frame`(认一遍):卡名读一次、刷新次数读一次,再把次数按横坐标
配到三张卡上,最后给卡名做一次归一。全项目只有 ``observe_invest_strategy_screen``
(operations/cw_screen/cw_screen_invest_strategy_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

卡名要归一成名单(``INVESTMENT_STRATEGIES``)里的规范名(规范 = screens/op-layer.md §1.1 观察标准化门):
读错一个字的名字归回原名,下游按名字查效果才查得到;对不上名单、或者两张卡对上同一个名字 = 归一失败,
调用方据此判这一帧观察失败、什么都不写(和投资环境同一套规矩)。

卡名从哪读、怎么筛、怎么归一,只在这里有一份(画面档的区域「区域-卡名行」)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from sr_od.application.currency_war.kernel.cw_investments import (
    INVESTMENT_STRATEGIES,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    lcs_resolve_strict,
)
from sr_od.application.currency_war.obs.cw_node_obs import (
    pair_refresh_counts_to_slots,
    read_invest_refresh_counts,
)
from sr_od.context.sr_context import SrContext

#: 投资策略画面名(currency_war_invest_strategy.yml 的 screen_name)。
INVEST_STRATEGY_SCREEN: str = '货币战争-投资策略'
#: 三张候选卡卡名行的横带(与画面档的 area 名一致)。
A_STRATEGY_NAMES_BAND: str = '区域-卡名行'

#: 卡名筛选:中文为主、长度合理,滤纯数字/符号噪声(策略名带「·金」「·银」这类符号,但必有汉字)。
#: 上限 10:样本上最长的名字 7 字,留出余量给以后的新卡。
_NAME_MIN, _NAME_MAX = 2, 10

#: 归一里最长公共子序列匹配的下限(坐标系 = 归一候选与名单名的最长公共子序列长度 / 名单名长度)。
#: 和投资环境同一套取值:0.75 = 4 字名字容 1 字文字识别误读,更长的名字更宽;2 字名字读错一个字救不回
#:(1/2 = 0.5),归一失败,交回重新观察。
STRATEGY_LCS_THRESHOLD: float = 0.75
#: 歧义拒判的分差(和下限同一量纲;判据 = 过了下限的最高分与次高分之差)。名单里「连击邀请」
#: 「击破邀请」「追击邀请」这类只差一个字的名字很多,读错那一个字时几个名字同分——卡面和名单
#: 一一对应,同分或近分一定是读错了,不猜。
STRATEGY_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class InvestStrategyFrameReading:
    """投资策略一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值:列表给空、次数给 ``None``,不伪造。
    """

    #: 三张候选卡:(画面上的原名, 名字框中心 x, 名字框中心 y),按画面从左到右。
    options: list[tuple[str, int, int]] = field(default_factory=list)
    #: 归一成名单里的规范名以后的三张卡(和 ``options`` 同下标)。``None`` = 没读到卡名,或者读到了但归一失败。
    options_canonical: list[tuple[str, int, int]] | None = None
    #: 画面上读到的每一条「刷新次数N」:(次数, 文字中心 x, 文字中心 y),按画面从左到右。
    refresh_counts: list[tuple[int, int, int]] = field(default_factory=list)
    #: 配到三张卡上的刷新次数,和 ``options`` 同下标是同一张卡;那张卡没读到是 ``None``。
    refresh_slots: list[tuple[int, int, int] | None] = field(default_factory=list)


def read_invest_strategy_card_names(
        ctx: SrContext, screen: MatLike) -> list[tuple[str, int, int]]:
    """读「区域-卡名行」→ ``(名字, 名字框中心 x, 名字框中心 y)``,按画面从左到右;区域没建档 → []。

    文字识别引擎不保证返回顺序,按横坐标排(等值保持识别顺序)。
    """
    rect = _area_rect(ctx, A_STRATEGY_NAMES_BAND, INVEST_STRATEGY_SCREEN)
    if rect is None:
        return []
    names: list[tuple[str, int, int]] = []
    for r in _ocr(ctx, screen, rect):
        name = (r.data or '').strip()
        if _NAME_MIN <= len(name) <= _NAME_MAX and re.search(r'[一-鿿]', name):
            names.append((name, int(r.center.x), int(r.center.y)))
    names.sort(key=lambda t: t[1])
    return names


def standardize_invest_strategy_options(
        options: list[tuple[str, int, int]]) -> list[tuple[str, int, int]] | None:
    """把读到的卡名归一成名单里的规范名(观察标准化门,op-layer.md §1.1)。

    逐个候选两段转换:①形变归一(``normalize_invest_name``,分隔符、全半角)后精确命中名单;
    ②不中再做最长公共子序列匹配(下限 ``STRATEGY_LCS_THRESHOLD``,并且最高分和次高分的差不能小于
    ``STRATEGY_LCS_AMBIGUITY_MARGIN``)。任一个候选两段都不中、或者两个候选对上了同一个名字
    (三张卡互不相同,重名一定是读错了)= 归一失败,返回 ``None``;调用方据此判这一帧观察失败,
    什么都不写(错名写进状态会一路传到选卡决策)。
    """
    registry = list(INVESTMENT_STRATEGIES)
    resolved: list[tuple[str, int, int]] = []
    seen: set[str] = set()
    for name, x, y in options:
        canon = normalize_invest_name(name)
        if canon not in INVESTMENT_STRATEGIES:
            canon = lcs_resolve_strict(
                canon, registry,
                threshold=STRATEGY_LCS_THRESHOLD,
                ambiguity_margin=STRATEGY_LCS_AMBIGUITY_MARGIN)
        if not canon or canon in seen:
            return None
        seen.add(canon)
        resolved.append((canon, x, y))
    return resolved


def read_invest_strategy_frame(ctx: SrContext, screen: MatLike) -> InvestStrategyFrameReading:
    """认一遍:从一张投资策略截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_invest_strategy_screen``。
    卡名和刷新次数在同一帧上读;次数按横坐标就近配到卡上,配不上的卡是 ``None``。
    """
    options = read_invest_strategy_card_names(ctx, screen)
    counts = read_invest_refresh_counts(ctx, screen, 'strategy')
    refresh_slots = (pair_refresh_counts_to_slots(counts, [x for _n, x, _y in options])
                     if counts and options else [None] * len(options))
    return InvestStrategyFrameReading(
        options=options,
        options_canonical=standardize_invest_strategy_options(options),
        refresh_counts=counts, refresh_slots=refresh_slots)
