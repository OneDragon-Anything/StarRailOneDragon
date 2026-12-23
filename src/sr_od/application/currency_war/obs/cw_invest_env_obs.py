"""货币战争 投资环境画面的读法:三张候选卡的名字 + 整组刷新剩余次数。
入口是 :func:`read_invest_env_frame`(认一遍):卡名读一次、刷新次数读一次,再给卡名做一次归一。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from sr_od.application.currency_war.kernel.cw_game_state import (
    CANDIDATE_UNKNOWN,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    INVESTMENT_ENVS,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SLOT_APPROX,
    SLOT_EXACT,
    SLOT_UNKNOWN,
    SlotResolve,
    _area_rect,
    _ocr,
    demote_duplicate_slots,
    lcs_resolve_strict,
)
from sr_od.application.currency_war.obs.cw_node_obs import read_invest_refresh_counts
from sr_od.context.sr_context import SrContext

#: 投资环境画面名(currency_war_invest_env.yml 的 screen_name)。
INVEST_ENV_SCREEN: str = '货币战争-投资环境'
#: 投资环境的候选卡张数是定数。一张都没读到字时按这个张数写「全部认不出」。
INVEST_ENV_CARD_COUNT: int = 3
#: 三张候选卡卡名行的横带(与画面档的 area 名一致)。
A_ENV_NAMES_BAND: str = '读区-环境名横带'

#: 卡名筛选:中文为主、长度合理(名单里最长的名字 7 字,上限留到 8);滤纯数字/符号噪声。
_NAME_MIN, _NAME_MAX = 2, 8

#: 最长公共子序列匹配的下限(得分 = 归一候选与注册表名的最长公共子序列长度 / 注册表名长度)。
#: 0.75 = 4 字卡名容 1 字识别误读(3/4),更长的名字更宽;它挡不住共用词素的名字互相借分(一个字误读可对两个名字同得 0.8),那一类靠次高分差拒判(下一个常量)。
ENV_LCS_THRESHOLD: float = 0.75
#: 歧义拒判的分差(和下限同一量纲):过了下限的最高分与次高分之差低于本值 = 名单里有两个名字分不出来,转换失败。
#: 一个字误读可以让两个共用词素的名字同分——卡面和名单一一对应,同分或近分一定是读错了,不猜;0.15 = 真命中时最小分差(0.2)再留一点余量。
ENV_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class InvestEnvFrameReading:
    """投资环境一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值不伪造:一张卡名都没读到时两个名单都是空表,「全部认不出」由观察函数按
    ``INVEST_ENV_CARD_COUNT`` 补。
    给 agent 的那一份读不到时给 ``null``,见 ``architecture.md``「画面观察器」一节。
    """
    #: 三张候选卡:(画面上的原名, 名字框中心 x),按画面从左到右。整格没读到字的卡不在表里。
    options: list[tuple[str, int]] = field(default_factory=list)
    #: 逐格归一结果,与 ``options`` 同长同序;认不出的格 ``canon`` 是 ``CANDIDATE_UNKNOWN``。
    resolved: list[SlotResolve] = field(default_factory=list)
    #: 整组刷新剩余次数:(次数, 文字中心 x, 文字中心 y)。画面下方一枚圆钮、一个计数,三张卡共用。
    #: 刷新圆钮的位置在画面档区域 按钮-整组刷新。
    refresh: tuple[int, int, int] | None = None

    @property
    def names_unread(self) -> bool:
        """一张卡的名字都没读到。"""
        return not self.options

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """读到了字、但认不出的格位(1 基卡位 = ``options`` 下标 + 1)。"""
        return tuple(i for i, r in enumerate(self.resolved, 1)
                     if r.tier == SLOT_UNKNOWN)


def read_invest_env_card_names(ctx: SrContext, screen: MatLike) -> list[tuple[str, int]]:
    """读「读区-环境名横带」→ ``(名字, 名字框中心 x)``,按画面从左到右;区域没建档 → []。

    文字识别引擎不保证返回顺序,按横坐标排(等值保持识别顺序)。
    """
    rect = _area_rect(ctx, A_ENV_NAMES_BAND, INVEST_ENV_SCREEN)
    if rect is None:
        return []
    hits: list[tuple[str, float]] = []
    for r in _ocr(ctx, screen, rect):
        name = (r.data or '').strip()
        if _NAME_MIN <= len(name) <= _NAME_MAX and re.search(r'[一-鿿]', name):
            hits.append((name, r.center.x))
    hits.sort(key=lambda t: t[1])
    return hits


def resolve_invest_env_name(name: str) -> SlotResolve:
    """一条环境卡名过归一门的逐格结果:
    ①形变归一(``normalize_invest_name``,分隔符、全半角)后精确命中名单(``INVESTMENT_ENVS``)= ``exact``;
    ②不中再做最长公共子序列匹配(下限 ``ENV_LCS_THRESHOLD``,且最高分与次高分之差 ≥
    ``ENV_LCS_AMBIGUITY_MARGIN``)= ``approx``;两段都不中或歧义 = 认不出。"""
    canon = normalize_invest_name(name)
    if canon in INVESTMENT_ENVS:
        return SlotResolve(canon=canon, tier=SLOT_EXACT, raw=name)
    approx = lcs_resolve_strict(
        canon, list(INVESTMENT_ENVS),
        threshold=ENV_LCS_THRESHOLD,
        ambiguity_margin=ENV_LCS_AMBIGUITY_MARGIN)
    return SlotResolve(canon=approx or CANDIDATE_UNKNOWN,
                       tier=SLOT_APPROX if approx else SLOT_UNKNOWN, raw=name)


def standardize_invest_env_options(
        options: list[tuple[str, int]]) -> list[SlotResolve]:
    """把读到的卡名逐格归一成名单里的规范名,每格一个结果(与 ``options`` 同长同序)。
    多格对上同一个名字(三张卡互不相同,重名一定是读错了)按 ``demote_duplicate_slots`` 降级。
    """
    return demote_duplicate_slots(
        [resolve_invest_env_name(name) for name, _x in options])


def read_invest_env_frame(ctx: SrContext, screen: MatLike) -> InvestEnvFrameReading:
    """认一遍:从一张投资环境截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_invest_env_screen``。
    """
    options = read_invest_env_card_names(ctx, screen)
    counts = read_invest_refresh_counts(ctx, screen, 'env')
    return InvestEnvFrameReading(
        options=options,
        resolved=standardize_invest_env_options(options),
        refresh=counts[0] if counts else None,
    )
