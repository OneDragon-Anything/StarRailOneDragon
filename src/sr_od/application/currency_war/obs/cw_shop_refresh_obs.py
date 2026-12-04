"""货币战争 商店开态刷新钮标价/按钮态的现场 OCR 读取。

字段级规格:刷新费 shop_refresh_cost 必须来自刷新钮标价的现场读数(识别失败 = None,禁兜底改值;免费帧不写,None ≠ 标价 0)。
与旁证 reader 的名字区分:price = 标价(本模块,写端权威),cost = 徽标(cw_observation,旁证——徽标 OCR 读的是利息数值非刷价)。
刷新钮按钮态读数见 :func:`read_shop_refresh_button`:单帧三态 = 免费态(「免费刷新」识别标志+剩余次数)/付费耗尽态(「刷新」+金币图标+标价)/不可用灰态(同付费渲染,按钮变暗,金<标价)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from cv2.typing import MatLike

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SHOP_SCREEN_NAME,
    _area_rect,
)
from sr_od.application.currency_war.obs.cw_observation import (
    _ocr_upscaled,
    _ocr_upscaled_binarized,
)
from sr_od.context.sr_context import SrContext

# : 标价 OCR area(screen「货币战争-备战-开商店」的「文本-刷新价格」;bbox 依据见该 area 建档)。
_PRICE_AREA_NAME: str = '文本-刷新价格'

# : 标价可信域。下界 1:付费刷新无 0 金价(0 金即免费),OCR 产出 0 一律拒信(免费帧读不到 ≠ 标价 0)。
# : 上界 9:钮内标价为一位数字渲染,两位数无已登记改价效果;越界按失读(None),不猜测截位。
_PRICE_MIN: int = 1
_PRICE_MAX: int = 9


def _parse_price_digit(texts: list[str]) -> int | None:
    """标价 rect OCR 文本 → int | None(纯函数可单测)。rect 内恒为金币图标+一位标价数字,金币图标被 OCR 系统性并入数字前缀('GO' 形,G=图标)→ 归一大写后把字母 O 映射为 0(图标旁数字 0 的形变)。
    逐条扫描而非首条定生死:图标与数字常被拆成两条('GO' + '2'),首条产出 0 落可信域外时须继续扫;全部不可信 → None。
    """
    for t in texts:
        m = re.search(r'\d+', (t or '').upper().replace('O', '0'))
        if m is None:
            continue
        v = int(m.group())
        if _PRICE_MIN <= v <= _PRICE_MAX:
            return v
    return None


def read_shop_refresh_price(ctx: SrContext, screen: MatLike) -> int | None:
    """商店开态「刷新」圆钮标价现场读数(纯读):标价(1-9),读不到/不可信 → None;调用方拿 None 按失读处理,禁兜底回退基价常量(本 reader 对 0 一律拒信,见 ``_PRICE_MIN`` 注)。
    ⚠️ 免费帧同 rect 渲染的是剩余次数,直接调用会把次数误读作标价——调用方必须先过 :func:`read_shop_refresh_button` 的按钮态闸再消费本读数。
    :param screen: 商店开态整帧(RGB);None = 测试注入态。
    """
    rect = _area_rect(ctx, _PRICE_AREA_NAME, SHOP_SCREEN_NAME)
    texts = [r.data for r in _ocr_upscaled(ctx, screen, rect)]
    if not texts:
        texts = [r.data for r in _ocr_upscaled_binarized(ctx, screen, rect)]
    return _parse_price_digit(texts)


# ===== 刷新钮按钮态读数 =====

# : 免费态文本识别标志(screen「货币战争-备战-开商店」「标识-免费刷新」)。
# : lcs_percent=0.7 的依据:付费帧「刷新」两字与「免费刷新」的相似度 2/4=0.5,不会误中。
_FREE_ANCHOR_AREA: str = '标识-免费刷新'

# : 免费态次数可信域。下界 1:次数为 0 不渲染免费钮(免费钮在场即余额>0)。
# : 上界 = 注册表最大一次性额度(高效决策 9999);越界按失读(None),不猜测截位。
_COUNT_MIN: int = 1
_COUNT_MAX: int = 9999


def _parse_free_count(texts: list[str]) -> int | None:
    """免费态次数 rect OCR 文本 → int | None(纯函数可单测)。

    识别结构 = 纯数字渲染(免费帧钮内无金币图标,历史帧实证:
    「免费刷新」+次数上下两行)——无付费帧的图标并入前缀问题,逐条取首个
    落可信域的整数;全部不可信 → None。
    """
    for t in texts:
        m = re.search(r'\d+', (t or '').upper().replace('O', '0'))
        if m is None:
            continue
        v = int(m.group())
        if _COUNT_MIN <= v <= _COUNT_MAX:
            return v
    return None


def _free_anchor_hit(ctx: SrContext, screen: MatLike) -> bool | None:
    """「免费刷新」文本识别标志在场判定:True = 免费态渲染在场(免费余额>0);False = 识别标志未命中(付费帧/灰态帧渲染「刷新」,lcs 0.7 不中);
    None = area 缺失/识别层异常(失读,消费方回退逻辑账,禁当 False——免费帧 OCR 漏检被误判付费会把免费刷混进付费计数)。
    crop_first=False(全图 OCR 按 rect 过滤):小而紧的裁剪会让文字检测器漏检。
    """
    try:
        r = screen_utils.find_area(ctx, screen, SHOP_SCREEN_NAME,
                                   _FREE_ANCHOR_AREA, crop_first=False)
    except Exception:   # noqa: BLE001  识别层故障 = 失读,不判 False
        return None
    if r == FindAreaResultEnum.AREA_NO_CONFIG:
        return None
    return r == FindAreaResultEnum.TRUE


@dataclass(frozen=True)
class ShopRefreshButton:
    """刷新钮单帧三态读数(纯读,无行为)。三态:免费态(免费余额>0,金色圆钮,「免费刷新」+剩余次数)/付费耗尽态(余额 0 可负担,白亮圆钮,「刷新」+金币图标+标价)/不可用灰态(金<标价,渲染与耗尽态逐字相同仅变暗,文本面无法表达)。
    灰态判别 = 逻辑面金价对比(金现读 vs 标价,置灰 ⟺ 金<标价)。
    字段:``free`` True=免费态(识别标志命中)/ False=付费域(识别标志未中∧标价读出)/ None=判不出(回退逻辑账,禁当 False)。
    ``free_remaining`` = 免费态钮内剩余次数,非免费态/失读 = None;``price`` = 付费态标价,免费态恒 None。
    ``affordable`` = 付费态金现读 ≥ 标价,免费态恒 True,金或价失读 = None。
    """

    free: bool | None
    free_remaining: int | None
    price: int | None
    affordable: bool | None


def read_shop_refresh_button(ctx: SrContext, screen: MatLike,
                             gold: int | None = None) -> ShopRefreshButton:
    """刷新钮三态现场读数(单帧,纯读)。:param screen: 商店开态整帧(RGB);None = 测试注入态。
    :param gold: 同帧金币现读(调用方已读则传入复用,本函数不重复读金);只用于灰态判别,失读传 None(→ ``affordable``=None)。
    判定序:识别标志命中 → 免费态(次数从「文本-刷新价格」rect 同位读,免费帧该区渲染次数非标价);识别标志未中∧标价读出 → 付费域;其余 → 判不出(``free``=None 禁兜底;识别标志未中∧标价 None 不判 False——真免费帧双漏误判付费会毒化付费计数)。
    """
    hit = _free_anchor_hit(ctx, screen)
    price_rect = _area_rect(ctx, _PRICE_AREA_NAME, SHOP_SCREEN_NAME)
    if hit is True:
        texts = [r.data for r in _ocr_upscaled(ctx, screen, price_rect)]
        if not texts:
            texts = [r.data for r in _ocr_upscaled_binarized(ctx, screen, price_rect)]
        return ShopRefreshButton(free=True,
                                 free_remaining=_parse_free_count(texts),
                                 price=None, affordable=True)
    price = read_shop_refresh_price(ctx, screen)
    if hit is False and price is not None:
        return ShopRefreshButton(
            free=False, free_remaining=None, price=price,
            affordable=None if gold is None else gold >= price)
    return ShopRefreshButton(free=None, free_remaining=None,
                             price=price, affordable=None)

