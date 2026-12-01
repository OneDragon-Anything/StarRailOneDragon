"""货币战争 备战-聘用书选择弹窗画面的读法:标题里的费用档、四张候选角色卡的名字 / 羁绊 / 试用标 / 点击点。

入口是 :func:`read_hire_letter_frame`(认一遍)。全项目只有 ``observe_hire_letter_screen``
(operations/cw_screen/cw_screen_hire_letter_observer.py)调它——MCP 的画面观察器(``analyze_screen`` 在这个
画面上的入口)。这个弹窗不在 bot 的分发清单里,bot 没有读它的地方。

弹窗横排四张角色卡:立绘、几行羁绊名、底部的名字条;带「试用」标的是试用卡。全屏 OCR 只做一次,
按文字中心落在哪张卡的区域里分给那张卡:落在「区域-卡名行」里的 = 名字,名字行以上、卡区域以内的 = 羁绊。
名字归一到角色名单(间隔号的识别变体一并归一,:func:`canonical_char_name`);羁绊名归一到羁绊名单,
查不到的保留原文——两样都不丢识别原文的依据,查不到时不猜。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

from one_dragon.utils import str_utils
from sr_od.application.currency_war.data.cw_traits_data import trait_by_name
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    canonical_char_name,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

#: 聘用书选择弹窗画面名(assets/game_data/screen_info/currency_war_battle_prep_hire_letter.yml)。
HIRE_LETTER_SCREEN: str = '货币战争-备战-聘用书选择'
#: 标题区(「<费用>费聘用书」)。
TITLE_AREA: str = '标识-聘用书'
#: 四张候选卡区域(画面从左到右;OCR 分区与点击目标同源)。
CARD_AREAS: tuple[str, ...] = ('候选卡-1', '候选卡-2', '候选卡-3', '候选卡-4')
#: 底部名字条(四张卡共用一条)。
NAME_ROW_AREA: str = '区域-卡名行'
#: 试用卡标签文字。
TRIAL_TEXT: str = '试用'

_COST_TIER_RE = re.compile(r'(\d+)\s*费')


@dataclass
class HireLetterCard:
    """一张候选卡的读数(给 agent 看的结果里的一张卡,能直接转成 JSON)。

    ``idx`` = 画面从左到右第几张(从 1 数,= 画面档「候选卡-N」的 N),生成期快照。
    ``name`` = 角色名:名单里的规范名,对不上名单 = 识别原文,没读到 = ``None``。
    ``traits`` = 卡上写的羁绊名,画面从上到下;名单里的规范名,对不上名单 = 原文。
    ``trial`` = 是不是试用卡(卡上读得到「试用」)。``(x, y)`` = 卡中心(点它 = 选中),1920×1080 像素。
    """

    idx: int
    name: str | None
    traits: list[str]
    trial: bool
    x: int
    y: int


@dataclass
class HireLetterFrameReading:
    """聘用书选择弹窗一帧的读数(认一遍的产物)。每一项都是读这一帧时的值;读不到的是空,不伪造。"""

    #: 标题里的费用档(「5费聘用书」→ 5);读不到 = ``None``。
    cost_tier: int | None = None
    #: 候选卡,按 ``idx`` 升序;候选卡区域没建档的那些位不出现在表里。
    cards: list[HireLetterCard] = field(default_factory=list)
    #: 候选卡区域没建档的序号(1 到 4);正常情况是空表。
    areas_missing: list[int] = field(default_factory=list)


def canonical_trait_name(text: str) -> str:
    """画面上的一行羁绊文字 → 羁绊名单里的规范名(纯函数);对不上名单 = 原文照给。

    先按整段文字精确查;查不到再按「名单里的名字是这段文字的一部分」查(文字识别噪声容错)。
    """
    t = (text or '').strip()
    if not t:
        return ''
    if t in trait_by_name:
        return t
    return next((name for name in trait_by_name if name in t), t)


def parse_cost_tier(texts: list[str]) -> int | None:
    """标题文字 → 费用档(「5费聘用书」→ 5);形态不符 → ``None``(不猜)。"""
    for t in texts:
        m = _COST_TIER_RE.search(t or '')
        if m is not None:
            return int(m.group(1))
    return None


def _is_trial_text(text: str) -> bool:
    """这段文字是不是「试用」标签(相似度 0.5,两字对上一字以上)。"""
    return bool(str_utils.find_by_lcs(TRIAL_TEXT, text or '', percent=0.5))


def _center_in(o: OcrMatchResult, rect) -> bool:
    """这段识别文字的中心点落在 ``rect`` 里。"""
    cx, cy = o.x + o.w // 2, o.y + o.h // 2
    return rect.x1 <= cx <= rect.x2 and rect.y1 <= cy <= rect.y2


def _read_card(idx: int, card_rect, name_rect, ocr: list[OcrMatchResult]) -> HireLetterCard:
    """把中心落在这张卡区域里的识别文字分给这张卡:名字(名字条内)、羁绊(名字条以上)、试用标。"""
    in_card = [o for o in ocr if _center_in(o, card_rect) and (o.data or '').strip()]
    name: str | None = None
    if name_rect is not None:
        # 几段文字都落在名字条里时取最长的;归一到角色名单,对不上名单保留原文
        name_hits = [o.data.strip() for o in in_card if _center_in(o, name_rect)]
        raw_name = max(name_hits, key=len) if name_hits else None
        if raw_name is not None:
            name = canonical_char_name(raw_name) or raw_name
    traits: list[str] = []
    for o in in_card:
        if name_rect is not None and _center_in(o, name_rect):
            continue
        t = (o.data or '').strip()
        if not t or _is_trial_text(t):
            continue
        canon = canonical_trait_name(t)
        if canon and canon not in traits:
            traits.append(canon)
    return HireLetterCard(
        idx=idx, name=name, traits=traits, trial=any(_is_trial_text(o.data) for o in in_card),
        x=(card_rect.x1 + card_rect.x2) // 2, y=(card_rect.y1 + card_rect.y2) // 2)


def read_hire_letter_frame(ctx: SrContext, screen: MatLike) -> HireLetterFrameReading:
    """认一遍:从一张聘用书选择截图读出费用档和四张候选卡。

    不点击、不截图、不写状态——对局状态里没有聘用书选择的字段,没有东西可写。
    候选卡区域没建档的位不产卡(序号记进 ``areas_missing``),其他位照读。
    """
    ocr = ctx.ocr_service.get_ocr_result_list(screen, crop_first=False)
    title_rect = _area_rect(ctx, TITLE_AREA, HIRE_LETTER_SCREEN)
    cost_tier = (parse_cost_tier([o.data for o in ocr if _center_in(o, title_rect)])
                 if title_rect is not None else None)
    name_rect = _area_rect(ctx, NAME_ROW_AREA, HIRE_LETTER_SCREEN)
    reading = HireLetterFrameReading(cost_tier=cost_tier)
    for idx, area in enumerate(CARD_AREAS, start=1):
        card_rect = _area_rect(ctx, area, HIRE_LETTER_SCREEN)
        if card_rect is None:
            reading.areas_missing.append(idx)
            continue
        reading.cards.append(_read_card(idx, card_rect, name_rect, ocr))
    return reading


def cards_to_json(cards: list[HireLetterCard]) -> list[dict]:
    """候选卡列表 → 能直接转成 JSON 的列表。"""
    return [asdict(c) for c in cards]
