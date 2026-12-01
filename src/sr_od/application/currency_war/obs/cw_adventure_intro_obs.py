"""货币战争 备战-奇遇介绍浮层的读法:伙伴名、伙伴说明气泡、本局具体效果原文。

入口是 :func:`read_adventure_intro_frame`(认一遍)。全项目只有
``observe_adventure_intro_screen``(operations/cw_screen/cw_screen_adventure_intro_observer.py)
调它——MCP 的画面观察器(``analyze_screen`` 在这个画面上的入口)。bot 处理这个浮层时只点空白关掉,
不读浮层里的文字。

开局简报只给伙伴名和气泡说明句,同一位伙伴、同一句气泡下面都对应多条不同效果;本浮层是局内第一次把
具体效果原文显示出来的地方。全屏 OCR 只做一次(与画面匹配复用缓存),按识别框中心落在哪个读区
(``读区-伙伴名`` / ``读区-奇遇气泡`` / ``读区-奇遇说明``)分别归集,多行文字按从上到下、同行从左到右
拼接。奇遇伙伴在代码里没有静态名单,文字识别结果原样保留、不做名单归一。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

#: 备战-奇遇介绍浮层画面名(assets/game_data/screen_info/currency_war_battle_prep_adventure_intro.yml)。
ADVENTURE_INTRO_SCREEN: str = '货币战争-备战-奇遇介绍'
#: 伙伴名牌读区(左下立绘旁黑底名牌,如「杨叔」「绷带猫」)。
PARTNER_NAME_AREA: str = '读区-伙伴名'
#: 伙伴说明气泡读区(上方白底气泡,如「杨叔准备好了机械支援计划。」)。
BUBBLE_AREA: str = '读区-奇遇气泡'
#: 本局奇遇具体效果说明读区(「本局奇遇」标题下方 1~多行说明文)。
DESC_AREA: str = '读区-奇遇说明'

#: 同一行两个文字框中心纵坐标允许的最大偏差(像素,1080p);本浮层正文字高约 27px、行距约 29px。
_SAME_LINE_Y_TOLERANCE: int = 15


@dataclass
class AdventureIntroFrameReading:
    """备战-奇遇介绍浮层一帧的读数(认一遍的产物)。读不到的项为 ``None``,不伪造。"""

    #: 伙伴名牌文字(如「杨叔」「绷带猫」);读不到 = ``None``。
    partner_name: str | None = None
    #: 伙伴说明气泡文字(如「杨叔准备好了机械支援计划。」);读不到 = ``None``。
    bubble: str | None = None
    #: 「本局奇遇」下方的效果说明原文(多行拼成一整段);读不到 = ``None``。
    description: str | None = None
    #: 画面档里没建档的读区名;正常是空表。
    areas_missing: list[str] = field(default_factory=list)


def _center_in(o: OcrMatchResult, rect: Rect) -> bool:
    """这段识别文字的中心点落在 ``rect`` 里。"""
    cx, cy = o.x + o.w // 2, o.y + o.h // 2
    return rect.x1 <= cx <= rect.x2 and rect.y1 <= cy <= rect.y2


def join_ocr_reading_order(items: list[OcrMatchResult]) -> str | None:
    """把多段文字框按中文阅读顺序(从上到下、同行从左到右)拼成一整段;空列表返回 ``None``。

    同一行若被文字识别切成多段,各段纵坐标可能差几像素,因此先按中心纵坐标聚行,
    行内再按左边界 ``x`` 升序拼接。
    """
    valid = [o for o in items if (o.data or '').strip()]
    if not valid:
        return None
    by_y = sorted(valid, key=lambda o: (o.y + o.h // 2, o.x))
    lines: list[list[OcrMatchResult]] = []
    line_y: int | None = None
    for item in by_y:
        cy = item.y + item.h // 2
        if line_y is None or abs(cy - line_y) > _SAME_LINE_Y_TOLERANCE:
            lines.append([item])
            line_y = cy
        else:
            lines[-1].append(item)
    parts: list[str] = []
    for line in lines:
        line.sort(key=lambda o: o.x)
        parts.extend(o.data.strip() for o in line)
    joined = ''.join(parts)
    return joined or None


def read_adventure_intro_frame(
    ctx: SrContext,
    screen: MatLike,
) -> AdventureIntroFrameReading:
    """认一遍:从一张备战-奇遇介绍截图读出伙伴名、气泡说明与具体效果原文。

    不点击、不截图、不写状态——对局状态里没有奇遇介绍的字段,没有东西可写。
    某个读区在画面档里缺失时对应字段留 ``None``,区域名记进 ``areas_missing``。
    """
    ocr = ctx.ocr_service.get_ocr_result_list(screen, crop_first=False)
    reading = AdventureIntroFrameReading()
    field_areas: tuple[tuple[str, str], ...] = (
        ('partner_name', PARTNER_NAME_AREA),
        ('bubble', BUBBLE_AREA),
        ('description', DESC_AREA),
    )
    for attr, area_name in field_areas:
        rect = _area_rect(ctx, area_name, ADVENTURE_INTRO_SCREEN)
        if rect is None:
            reading.areas_missing.append(area_name)
            continue
        setattr(reading, attr, join_ocr_reading_order([o for o in ocr if _center_in(o, rect)]))
    return reading
