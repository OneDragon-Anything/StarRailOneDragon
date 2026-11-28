"""货币战争 投资策略画面的读法:三张候选卡的名字 + 逐卡刷新剩余次数。

入口是 :func:`read_invest_strategy_frame`(认一遍):卡名读一次、刷新次数读一次,再把次数按横坐标
配到三张卡上。全项目只有 ``observe_invest_strategy_screen``(operations/cw_screen/
cw_screen_invest_strategy_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,识别只有这一段。

卡名不做归一,读到什么名字就交回什么名字(和投资环境不同)。原因:策略的名单只收了一部分卡
(``INVESTMENT_STRATEGIES``),照投资环境那样「对不上名单就算观察失败」,bot 会卡在这个画面。
这是规范里登记在册的待修问题(screens/op-layer.md §1.1);要治本得先有一份完整的策略名单。

卡名从哪读、怎么筛,只在这里有一份(画面档的区域「区域-卡名行」)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect, _ocr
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
#: 上限 10 是原来识别器的值;样本上最长的名字 7 字(「战术专家：佩拉」),留出余量给以后的新卡。
_NAME_MIN, _NAME_MAX = 2, 10


@dataclass
class InvestStrategyFrameReading:
    """投资策略一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值:列表给空、次数给 ``None``,不伪造。
    """

    #: 三张候选卡:(画面上的原名, 名字框中心 x, 名字框中心 y),按画面从左到右。
    options: list[tuple[str, int, int]] = field(default_factory=list)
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
        options=options, refresh_counts=counts, refresh_slots=refresh_slots)
