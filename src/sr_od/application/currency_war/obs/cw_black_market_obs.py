"""货币战争 备战-黑市商店面板画面的读法:轮换商品 / 招牌商品各商品卡的名字、金币价、点击点,加金币余额。

入口是 :func:`read_black_market_frame`(认一遍)。全项目只有 ``observe_black_market_screen``
(operations/cw_screen/cw_screen_black_market_observer.py)调它——MCP 的画面观察器(``analyze_screen``
在这个画面上的入口)。bot 的画面 op ``CwScreenBlackMarketClose`` 只关面板,不读商品。

面板两块:「轮换商品」(每个节点刷新)与「招牌商品」(同一局不变)。每张商品卡 = 图标 + 名字 + 金币价,
卡下面一个「详情」钮。读法按画面档里建了的商品位读(现在每个区建了第 1 位);没建档的位不出现在读数里。

价格的文字有两种颜色:存档帧上 15 金币的是红字、6 金币的是白字(见过的两帧:金币 3 时两件都红、
金币 10 时 6 金币的那件白)。颜色和什么有关没有核实,读法不区分颜色。整帧识别漏掉白字价格的那一帧
(量产型装甲),先裁剪再识别读对了,所以价格按「整帧识别 → 先裁剪 → 裁下来放大」三级读。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_equipment_data import EQUIPMENT_ROSTER
from sr_od.application.currency_war.data.cw_item_data import ITEMS
from sr_od.application.currency_war.kernel.cw_events import (
    normalize_registry_equip_name,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    BLACK_MARKET_SCREEN_NAME,
    _area_rect,
    _first_int,
    _ocr,
    lcs_resolve_strict,
    ocr_magnified,
)
from sr_od.application.currency_war.obs.cw_observation import read_gold_opt

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 商品卡分区(与给 agent 看的结果里的键同名)。
ZONE_ROTATION: str = 'rotation'
ZONE_SIGNATURE: str = 'signature'

#: 每个建档的商品位一个条目:(分区, 画面档里的区域名后缀, 商品位, 名字, 价格, 「详情」钮)。
#: 后缀 = 画面从左到右的序号(画面档「区域-黑市商品位-轮换1」的 1)。二星 / 三星翡翠多出来的轮换位
#: 画面档还没建,建了就在这里加条目。
SLOT_SPECS: tuple[tuple[str, str, str, str, str, str], ...] = (
    (ZONE_ROTATION, '轮换1', '区域-黑市商品位-轮换1', '文本-黑市轮换商品名-1',
     '文本-黑市轮换商品价-1', '按钮-黑市详情-轮换1'),
    (ZONE_SIGNATURE, '招牌1', '区域-黑市商品位-招牌1', '文本-黑市招牌商品名-1',
     '文本-黑市招牌商品价-1', '按钮-黑市详情-招牌1'),
)

#: 商品名归一的相似门与歧义门(与武装箱选择的装备名归一同门槛:降阈值 = 放行错配)。
_GOODS_LCS_THRESHOLD: float = 0.75
_GOODS_LCS_AMBIGUITY_MARGIN: float = 0.15
#: 价格上限(读数合理性门;超过 = 误读,按读不到处理)。
_COST_MAX: int = 999


@dataclass
class BlackMarketCard:
    """一张商品卡的读数(给 agent 看的结果里的一张卡,能直接转成 JSON)。

    ``slot`` = 画面档里的区域名后缀(「轮换1」的 1;画面从左到右的序号),生成期快照。
    ``name`` = 商品名:名单里的规范名(道具名单或装备名单),对不上名单 = 识别原文,没读到 = ``None``。
    ``cost`` = 金币价;三级读都没读到 = ``None``(不猜)。坐标是 1920×1080 画面上的像素:
    ``(x, y)`` = 商品位中心(点它 = 购买),``(detail_x, detail_y)`` = 「详情」钮中心(点它 = 看效果)。
    """

    zone: str
    slot: int
    name: str | None
    cost: int | None
    x: int
    y: int
    detail_x: int | None
    detail_y: int | None


@dataclass
class BlackMarketFrameReading:
    """黑市商店一帧的读数(认一遍的产物)。每一项都是读这一帧时的值;读不到的是空,不伪造。"""

    #: 金币余额(读的是备战画面档里金币那一块;这个画面上它在同一位置);读不到 = ``None``。
    gold: int | None = None
    #: 轮换商品卡,按 ``slot`` 升序;画面档里没建商品位 = 空表。
    rotation: list[BlackMarketCard] = field(default_factory=list)
    #: 招牌商品卡,同上。
    signature: list[BlackMarketCard] = field(default_factory=list)
    #: 商品位没建档的区域名(商品位本身,不是名字 / 价格 / 详情钮);正常情况是空表。
    areas_missing: list[str] = field(default_factory=list)


def _norm_dots(text: str) -> str:
    """名字比对前去掉空格、把间隔号统一成道具名单用的圆点(名单比对忽略这两种写法差)。"""
    return text.replace(' ', '').replace('·', '•')


def canonical_goods_name(text: str) -> str:
    """画面上的商品名 → 名单里的规范名(纯函数);对不上名单 = 原文照给(不丢、不猜)。

    三段:①道具名单(名字或别名,忽略空格和间隔号写法)精确命中;②装备名单精确命中
    (:func:`normalize_registry_equip_name`);③装备名单 LCS 相似(阈值与歧义门见模块常量)。
    """
    t = (text or '').strip()
    if not t:
        return ''
    key = _norm_dots(t)
    item = next((i.name for i in ITEMS
                 if key in {_norm_dots(i.name), *(_norm_dots(a) for a in i.aliases)}), None)
    if item is not None:
        return item
    canon = normalize_registry_equip_name(t)
    if canon in EQUIPMENT_ROSTER:
        return canon
    hit = lcs_resolve_strict(t, sorted(EQUIPMENT_ROSTER),
                             threshold=_GOODS_LCS_THRESHOLD,
                             ambiguity_margin=_GOODS_LCS_AMBIGUITY_MARGIN)
    return hit or t


def parse_cost(texts: list[str]) -> int | None:
    """价格识别文本 → 金币价:第一段数字;没有数字、或超过 ``_COST_MAX``(误读)→ ``None``(不猜)。"""
    value = _first_int([t or '' for t in texts])
    return value if value is not None and value <= _COST_MAX else None


def _read_cost(ctx: SrContext, screen: MatLike, rect) -> int | None:
    """价格三级读:整帧识别(按帧缓存)→ 先裁剪再识别 → 裁下来放大后识别;都没读到 = ``None``。"""
    value = parse_cost([r.data for r in _ocr(ctx, screen, rect, crop_first=False)])
    if value is None:
        value = parse_cost([r.data for r in _ocr(ctx, screen, rect, crop_first=True)])
    if value is None:
        value = parse_cost([r.data for r in ocr_magnified(ctx, screen, rect)])
    return value


def _read_name(ctx: SrContext, screen: MatLike, rect) -> str | None:
    """商品名:整帧识别 → 先裁剪再识别;都读不到 = ``None``。读到几个片段时取最长的那个。"""
    for crop_first in (False, True):
        texts = [(r.data or '').strip() for r in _ocr(ctx, screen, rect, crop_first=crop_first)]
        texts = [t for t in texts if t]
        if texts:
            return max(texts, key=len)
    return None


def _read_card(ctx: SrContext, screen: MatLike,
               spec: tuple[str, str, str, str, str, str]) -> BlackMarketCard | None:
    """读一个商品位;商品位没建档 → ``None``(调用方记进 ``areas_missing``)。

    名字 / 价格 / 详情钮的区域各自没建档时对应读数是 ``None``,卡照样产出(点击点来自商品位)。
    """
    zone, suffix, card_area, name_area, price_area, detail_area = spec
    card_rect = _area_rect(ctx, card_area, BLACK_MARKET_SCREEN_NAME)
    if card_rect is None:
        return None
    name: str | None = None
    name_rect = _area_rect(ctx, name_area, BLACK_MARKET_SCREEN_NAME)
    if name_rect is not None:
        raw = _read_name(ctx, screen, name_rect)
        name = canonical_goods_name(raw) if raw else None
    price: int | None = None
    price_rect = _area_rect(ctx, price_area, BLACK_MARKET_SCREEN_NAME)
    if price_rect is not None:
        price = _read_cost(ctx, screen, price_rect)
    detail_rect = _area_rect(ctx, detail_area, BLACK_MARKET_SCREEN_NAME)
    return BlackMarketCard(
        zone=zone, slot=int(suffix[-1]), name=name, cost=price,
        x=(card_rect.x1 + card_rect.x2) // 2, y=(card_rect.y1 + card_rect.y2) // 2,
        detail_x=(None if detail_rect is None else (detail_rect.x1 + detail_rect.x2) // 2),
        detail_y=(None if detail_rect is None else (detail_rect.y1 + detail_rect.y2) // 2),
    )


def read_black_market_frame(ctx: SrContext, screen: MatLike) -> BlackMarketFrameReading:
    """认一遍:从一张黑市商店截图读出金币余额和各商品卡。

    不点击、不截图、不写状态——对局状态里没有黑市商店的字段,没有东西可写。
    商品位没建档的那一位不产卡(区域名记进 ``areas_missing``),其他位照读。
    """
    reading = BlackMarketFrameReading(gold=read_gold_opt(ctx, screen))
    for spec in SLOT_SPECS:
        card = _read_card(ctx, screen, spec)
        if card is None:
            reading.areas_missing.append(spec[2])
            continue
        (reading.rotation if card.zone == ZONE_ROTATION else reading.signature).append(card)
    return reading


def cards_to_json(cards: list[BlackMarketCard]) -> list[dict]:
    """商品卡列表 → 能直接转成 JSON 的列表。"""
    return [asdict(c) for c in cards]
