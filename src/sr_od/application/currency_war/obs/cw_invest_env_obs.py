"""货币战争 投资环境画面的读法:三张候选卡的名字 + 整组刷新剩余次数。

入口是 :func:`read_invest_env_frame`(认一遍):卡名读一次、刷新次数读一次,再给卡名做一次归一。
全项目只有 ``observe_invest_env_screen``(operations/cw_screen/cw_screen_invest_env_observer.py)
调它:画面 op 和画面观察器调的都是那一个函数,识别只有这一段。

卡名从哪读、怎么筛,只在这里有一份(画面档的区域「读区-环境名横带」)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from sr_od.application.currency_war.kernel.cw_investments import (
    INVESTMENT_ENVS,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    lcs_resolve_strict,
)
from sr_od.application.currency_war.obs.cw_node_obs import read_invest_refresh_counts
from sr_od.context.sr_context import SrContext

#: 投资环境画面名(currency_war_invest_env.yml 的 screen_name)。
INVEST_ENV_SCREEN: str = '货币战争-投资环境'
#: 三张候选卡卡名行的横带(与画面档的 area 名一致)。
A_ENV_NAMES_BAND: str = '读区-环境名横带'

#: 卡名筛选:中文为主、长度合理(名单里最长的名字 7 字,上限留到 8);滤纯数字/符号噪声。
_NAME_MIN, _NAME_MAX = 2, 8

#: 观察标准化门里最长公共子序列匹配的下限(op-layer.md §1.1 第二段;坐标系 = 归一候选
#: 与注册表名的最长公共子序列长度 / 注册表名长度)。0.75 = 4 字卡名容 1 字文字识别误读
#: (3/4),更长的名字更宽。这是识别质量的下限,不是唯一的防线:0.75 挡不住共用词素的
#: 名字互相借分(如「XX概念股」一族,一个字误读可以对两个名字同得 0.8),那一类靠
#: 次高分差拒判(下一个常量)。
ENV_LCS_THRESHOLD: float = 0.75
#: 歧义拒判的分差(和下限同一量纲;判据 = 过了下限的最高分与次高分之差)。低于本差 =
#: 名单里有两个名字分不出来 → 转换失败。一个字误读可以让两个名字同分(「击口概念股」对
#: 「击破概念股」「追击概念股」都是 0.8)——卡面和名单一一对应,同分或近分一定是读错了,不猜。
#: 0.15 = 真命中时最小分差(5 字共用词素的名字 1 字误读 0.8,和只借到后缀的 3/5 = 0.6,差 0.2)
#: 再留一点余量。
ENV_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class InvestEnvFrameReading:
    """投资环境一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值:列表给空、次数给 ``None``,不伪造。
    """

    #: 三张候选卡:(画面上的原名, 名字框中心 x),按画面从左到右。
    options: list[tuple[str, int]] = field(default_factory=list)
    #: 归一到名单里的规范名以后的三张卡。``None`` = 没读到卡名,或者读到了但归一失败
    #: (哪种情况看 ``options`` 空不空)。
    options_canonical: list[tuple[str, int]] | None = None
    #: 整组刷新剩余次数:(次数, 文字中心 x, 文字中心 y)。画面下方一枚圆钮、一个计数,三张卡共用。
    #: 刷新圆钮的位置由调用方按文字中心加固定偏移算。
    refresh: tuple[int, int, int] | None = None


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


def standardize_invest_env_options(
        options: list[tuple[str, int]]) -> list[tuple[str, int]] | None:
    """把读到的卡名归一成名单里的规范名(观察标准化门,op-layer.md §1.1)。

    逐个候选两段转换:①形变归一(``normalize_invest_name``,分隔符、全半角)后精确命中名单;
    ②不中再做最长公共子序列匹配(下限 ``ENV_LCS_THRESHOLD``,并且最高分和次高分的差不能小于
    ``ENV_LCS_AMBIGUITY_MARGIN``)。任一个候选两段都不中、或者两个候选对上了同一个名字
    (三张卡互不相同,重名一定是读错了)= 归一失败,返回 ``None``;调用方据此判这一帧观察失败,
    什么都不写(错名写进状态会一路传到选卡决策)。
    """
    registry = list(INVESTMENT_ENVS)
    resolved: list[tuple[str, int]] = []
    seen: set[str] = set()
    for name, x in options:
        canon = normalize_invest_name(name)
        if canon not in INVESTMENT_ENVS:
            canon = lcs_resolve_strict(
                canon, registry,
                threshold=ENV_LCS_THRESHOLD,
                ambiguity_margin=ENV_LCS_AMBIGUITY_MARGIN)
        if not canon or canon in seen:
            return None
        seen.add(canon)
        resolved.append((canon, x))
    return resolved


def read_invest_env_frame(ctx: SrContext, screen: MatLike) -> InvestEnvFrameReading:
    """认一遍:从一张投资环境截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_invest_env_screen``。
    """
    options = read_invest_env_card_names(ctx, screen)
    counts = read_invest_refresh_counts(ctx, screen, 'env')
    return InvestEnvFrameReading(
        options=options,
        options_canonical=standardize_invest_env_options(options),
        refresh=counts[0] if counts else None,
    )
