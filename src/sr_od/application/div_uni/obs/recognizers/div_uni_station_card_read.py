"""「差分宇宙-选择下一站」站点卡卡面读取(纯读,并发安全)。

找卡复用 run_utils 的 ``find_station_cards``,每张卡拿横向中心 ``center_x``
现算文字窗口的横向范围,竖向范围取画面档的纯定位区(等级行、类型条、
卡顶选中带、信标格行两种、数描边用的站点卡带),见
:mod:`sr_od.application.div_uni.obs.recognizers.div_uni_choose_next_station_recognizer`。

图像通道口径:输入截图一律是框架 RGB 口径;内部只做通道比较与 cv2.resize
(不改变通道序),不产 BGR。

颜色条件、段宽、行跨度、计数阈值等数值是离线在实机帧 1100+ 张卡上核对的
量级(未选中 / 选中的量值之间留有间隔),改动前先按同样量法复核。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils import cv2_utils
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    NEXT_STATION_SCREEN,
    StationCard,
    require_area_rect,
)
from sr_od.context.sr_context import SrContext

#: 区域类型名单(卡面右下角的类型名)。13 个词首字互不相同、尾字也互不相同,
#: match_region_type 靠这一点用单字定位;加词前要复核这条性质
REGION_TYPES: list[str] = [
    '战斗', '精英', '首领', '事件', '奖励', '异常',
    '财富', '商店', '冒险', '铸造', '休整', '空白', '储蓄间',
]

#: 画面档区域名(五个纯定位区 + 数描边用的现有站点卡带)
AREA_LEVEL_ROW: str = '区域-卡等级行'
AREA_TYPE_STRIP: str = '区域-卡类型条'
AREA_SELECT_BAND: str = '区域-卡顶选中带'
AREA_CARD_BAND: str = '区域-站点卡带'
AREA_BEACON_ROW: str = '区域-信标格行'
AREA_BEACON_ROW_SELECTED: str = '区域-信标格行-选中'

#: 深灰近黑像素的条件(类型名 RGB(92,92,92) 左右符合;黄色小条 / 虚线 / 彩色
#: 边框极差大,不符合)。类型名带用更严的 max_v 排掉卡面浅色
GRAY_MAX_LEVEL: int = 160
GRAY_CHROMA: int = 30
GRAY_MAX_TYPE: int = 140
#: 数字段门槛:一列至少 2 个深色行连段;段宽 >= 5(数字「1」深色部分只有 8 列,
#: 「等级」两个小字高只有 20、卡边框轮廓线是 2~3 列细线或贯穿整带,都拦掉);
#: 段内行跨度 40~66(数字高约 50)
LEVEL_COL_MIN_ROWS: int = 2
LEVEL_SEG_MIN_WIDTH: int = 5
LEVEL_SEG_SPAN: tuple[int, int] = (40, 66)
#: 选中判据之一(主证据):卡顶白面板上移。取样块 [cx+70,cx+125]×选中带,
#: 白 = min(RGB)>225;量到 未选中最大 279 / 选中最小 777(块共 1100 像素)
PANEL_WHITE_MIN: int = 225
PANEL_RAISED_MIN: int = 700
#: 选中判据之二(补充,卡顶被动画盖住时兜底):卡带里左右两缘各 45 列的亮黄绿
#: 描边像素(约 RGB(74,255,184));必须左右都有(紧邻选中卡的卡只有朝向它那侧
#: 会数到描边),各 >= 40 且合计 >= 300。量到 未选中总有一侧为 0
LIME_GREEN_MIN: int = 235
LIME_RED_MAX: int = 120
LIME_BLUE_RANGE: tuple[int, int] = (140, 215)
LIME_EDGE_COLS: int = 45
LIME_SIDE_MIN: int = 40
LIME_SUM_MIN: int = 300
#: 信标判据:卡顶装饰条第一个方块的粉色像素(约 RGB(247,160,185));数到
#: >= 100 是默认粉色方块(无信标),少于 100 是被信标图标替换(有信标)。
#: 量到 默认方块 517~566 / 有图标 0~18;选中的卡只罩住方块一部分,量值 153~198
PINK_RED_MIN: int = 220
PINK_GREEN_RANGE: tuple[int, int] = (130, 195)
PINK_BLUE_RANGE: tuple[int, int] = (160, 220)
PINK_NO_BEACON_MIN: int = 100
#: 加成「+N」的蓝色像素条件(约 RGB(1,148,203);卡的蓝色边框贯穿整带、
#: 行跨度大,被行跨度门槛排除)。段宽 >= 12(装饰零星蓝像素不够宽),
#: 行跨度 <= 50;相邻字块(加号与数字)横向空隙 <= 8 列并进同一段
BONUS_BLUE_MIN: int = 160
BONUS_RED_MAX: int = 110
BONUS_GREEN_RANGE: tuple[int, int] = (110, 200)
BONUS_BLUE_RED_GAP: int = 80
BONUS_COL_MIN_ROWS: int = 2
BONUS_SEG_MIN_WIDTH: int = 12
BONUS_SEG_SPAN_MAX: int = 50
BONUS_MERGE_GAP: int = 8

#: 类型名紧框交给文字识别前的边距(像素)与放大倍数
TYPE_OCR_PAD: int = 6
TYPE_OCR_SCALE: float = 2.0
#: 基础数字紧框的上下边距与识别参数
LEVEL_PAD: int = 6
LEVEL_OCR_PAD: int = 8
LEVEL_OCR_SCALE: float = 2.0
#: 加成数字的边距与识别参数(字更小,放大更多)
BONUS_OCR_PAD: int = 6
BONUS_OCR_SCALE: float = 3.0


@dataclass
class StationCardAreas:
    """读卡面要用的画面档行范围(1920×1080 画面坐标系,只用到竖向)。"""

    level_row: tuple[int, int]  # 「区域-卡等级行」的 y 范围:基础等级数字与蓝色加成所在行
    type_strip: tuple[int, int]  # 「区域-卡类型条」的 y 范围:类型名所在行
    select_band: tuple[int, int]  # 「区域-卡顶选中带」的 y 范围:判选中的白面板取样行
    card_band: tuple[int, int]  # 「区域-站点卡带」的 y 范围:数描边用的行
    beacon_row: tuple[int, int]  # 「区域-信标格行」的 y 范围:未选中卡的信标方块行
    beacon_row_selected: tuple[int, int]  # 「区域-信标格行-选中」的 y 范围:选中卡(放大)的方块行


def load_station_card_areas(ctx: SrContext) -> StationCardAreas:
    """从画面档取读卡面要用的各纯定位区行范围;缺区域直接报错(坐标单一真相源)。"""
    def row_range(area_name: str) -> tuple[int, int]:
        rect = require_area_rect(ctx, NEXT_STATION_SCREEN, area_name)
        return rect[1], rect[3]

    return StationCardAreas(
        level_row=row_range(AREA_LEVEL_ROW),
        type_strip=row_range(AREA_TYPE_STRIP),
        select_band=row_range(AREA_SELECT_BAND),
        card_band=row_range(AREA_CARD_BAND),
        beacon_row=row_range(AREA_BEACON_ROW),
        beacon_row_selected=row_range(AREA_BEACON_ROW_SELECTED),
    )


def gray_dark_mask(region: np.ndarray, max_v: int = GRAY_MAX_LEVEL,
                   chroma: int = GRAY_CHROMA) -> np.ndarray:
    """深灰近黑像素掩膜(RGB 输入):三通道都低于 max_v 且通道极差小于 chroma。"""
    mx = np.maximum(np.maximum(region[..., 0], region[..., 1]), region[..., 2])
    mn = np.minimum(np.minimum(region[..., 0], region[..., 1]), region[..., 2])
    return (mx < max_v) & ((mx - mn) < chroma)


def _column_segments(mask: np.ndarray, min_rows: int) -> list[tuple[int, int]]:
    """掩膜按列投影切段(列内为真行数 >= min_rows 的列连成段),[(起, 止), ...]。"""
    on = mask.sum(axis=0) >= min_rows
    segments: list[tuple[int, int]] = []
    start: int | None = None
    for i, is_on in enumerate(on):
        if is_on and start is None:
            start = i
        elif not is_on and start is not None:
            segments.append((start, i))
            start = None
    if start is not None:
        segments.append((start, len(on)))
    return segments


def _segment_row_span(mask: np.ndarray, x1: int, x2: int) -> tuple[int, int] | None:
    """掩膜在 [x1,x2) 列范围内的行跨度 (首行, 末行+1);没有为真的行返回 None。"""
    rows = np.where(mask[:, x1:x2].sum(axis=1) > 0)[0]
    if len(rows) == 0:
        return None
    return int(rows.min()), int(rows.max()) + 1


def _tight_box(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    """掩膜为真像素的外接框(掩膜局部坐标);空返回 None。"""
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def locate_base_level_box(image: MatLike, center_x: int,
                          level_row: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """找一张卡的基础等级数字的裁片框:在等级行带里按深灰像素分列段,合格段
    (宽 >= LEVEL_SEG_MIN_WIDTH、行跨度在 LEVEL_SEG_SPAN 内)取最宽的一段。

    等级写成「1+2」时带里有前后两个数字段(加号不在段里),最宽的即基础数字。
    横向窗口 [cx-125, cx+160] 的左端不能再靠左:4 张排法时左邻卡数字离本卡
    中心只有约 145 像素,取到 cx-150 会抓到左邻卡的数字。
    返回画面坐标 (x1, y1, x2, y2),上下各加 LEVEL_PAD 边距;找不到返回 None。
    """
    y1, y2 = level_row
    x1 = max(0, center_x - 125)
    x2 = center_x + 160
    mask = gray_dark_mask(np.ascontiguousarray(image[y1:y2, x1:x2]))
    best: tuple[int, int, int, int] | None = None
    for seg_x1, seg_x2 in _column_segments(mask, LEVEL_COL_MIN_ROWS):
        if seg_x2 - seg_x1 < LEVEL_SEG_MIN_WIDTH:
            continue
        span = _segment_row_span(mask, seg_x1, seg_x2)
        if span is None:
            continue
        if not LEVEL_SEG_SPAN[0] <= span[1] - span[0] <= LEVEL_SEG_SPAN[1]:
            continue
        if best is None or seg_x2 - seg_x1 > best[2] - best[0]:
            best = (x1 + seg_x1, y1 + span[0], x1 + seg_x2, y1 + span[1])
    if best is None:
        return None
    return best[0], max(0, best[1] - LEVEL_PAD), best[2], best[3] + LEVEL_PAD


def locate_level_bonus_box(image: MatLike, center_x: int, base_x2: int,
                           level_row: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """找基础数字右边的蓝色加成「+N」的裁片框,返回画面坐标;没有返回 None。

    深灰条件抓不到蓝字,单独按蓝色像素在 [base_x2+1, cx+150] 范围里分列段;
    卡自己的蓝色边框是贯穿整带的竖线(行跨度大),装饰零星蓝像素不够宽,都排除;
    合格段里取最靠右的(相邻字块空隙小则并进同一段)。
    """
    y1, y2 = level_row
    x1 = base_x2 + 1
    x2 = center_x + 150
    reg = np.ascontiguousarray(image[y1:y2, x1:x2]).astype(np.int16)
    mask = (
        (reg[..., 2] > BONUS_BLUE_MIN) & (reg[..., 0] < BONUS_RED_MAX)
        & (reg[..., 1] > BONUS_GREEN_RANGE[0]) & (reg[..., 1] < BONUS_GREEN_RANGE[1])
        & (reg[..., 2] > reg[..., 0] + BONUS_BLUE_RED_GAP)
    )
    best: tuple[int, int, int, int] | None = None
    for seg_x1, seg_x2 in _column_segments(mask, BONUS_COL_MIN_ROWS):
        span = _segment_row_span(mask, seg_x1, seg_x2)
        if span is None:
            continue
        if seg_x2 - seg_x1 < BONUS_SEG_MIN_WIDTH or span[1] - span[0] > BONUS_SEG_SPAN_MAX:
            continue
        if best is not None and seg_x1 - (best[2] - x1) <= BONUS_MERGE_GAP:
            best = (best[0], min(best[1], y1 + span[0]), x1 + seg_x2, max(best[3], y1 + span[1]))
        else:
            best = (x1 + seg_x1, y1 + span[0], x1 + seg_x2, y1 + span[1])
    return best


def locate_type_name_box(image: MatLike, center_x: int,
                         type_strip: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """找卡下部类型名的紧框(深灰近黑像素的外接框),返回画面坐标;没有返回 None。

    横向窗口 [cx-20, cx+148];搜索带里只有类型名,边框轮廓线不在带内。
    """
    y1, y2 = type_strip
    x1 = max(0, center_x - 20)
    x2 = center_x + 148
    mask = gray_dark_mask(np.ascontiguousarray(image[y1:y2, x1:x2]), max_v=GRAY_MAX_TYPE)
    box = _tight_box(mask)
    return None if box is None else (x1 + box[0], y1 + box[1], x1 + box[2], y1 + box[3])


def count_panel_white(image: MatLike, center_x: int,
                      select_band: tuple[int, int]) -> int:
    """选中判据主证据:卡中心右侧 [cx+70, cx+125] 的取样块里数白像素
    (min(RGB) > PANEL_WHITE_MIN)。选中放大后卡顶白面板上移落进取样块;
    没选中时这块全是背景。取样靠右是为避开卡顶左边的三个彩色方块。"""
    y1, y2 = select_band
    reg = image[y1:y2, center_x + 70:center_x + 125]
    return int((reg.min(axis=2) > PANEL_WHITE_MIN).sum())


def count_lime_edges(image: MatLike, center_x: int,
                     card_band: tuple[int, int]) -> tuple[int, int]:
    """选中判据补充证据:卡带行范围里 [cx-145, cx+145] 左缘、右缘各 45 列的
    亮黄绿描边像素数,返回 (左, 右)。未选中的卡这里一圈是淡青色,数出 0。"""
    y1, y2 = card_band
    reg = np.ascontiguousarray(
        image[y1:y2, max(0, center_x - 145):center_x + 145]).astype(np.int16)
    mask = (
        (reg[..., 1] >= LIME_GREEN_MIN) & (reg[..., 0] <= LIME_RED_MAX)
        & (reg[..., 2] >= LIME_BLUE_RANGE[0]) & (reg[..., 2] <= LIME_BLUE_RANGE[1])
    )
    cols = mask.sum(axis=0)
    return int(cols[:LIME_EDGE_COLS].sum()), int(cols[-LIME_EDGE_COLS:].sum())


def is_selected(panel_white: int, lime_left: int, lime_right: int) -> bool:
    """判一张卡是不是已选中:白面板上移够多,或左右两缘都有亮黄绿描边
    (各 >= LIME_SIDE_MIN 且合计 >= LIME_SUM_MIN)。"""
    if panel_white >= PANEL_RAISED_MIN:
        return True
    return min(lime_left, lime_right) >= LIME_SIDE_MIN and lime_left + lime_right >= LIME_SUM_MIN


def count_pink(image: MatLike, x1: int, x2: int, row_range: tuple[int, int]) -> int:
    """一个横范围 × 行范围里数粉色像素(卡顶装饰条第一个方块的默认颜色)。"""
    y1, y2 = row_range
    reg = image[y1:y2, max(0, x1):x2]
    return int((
        (reg[..., 0] > PINK_RED_MIN)
        & (reg[..., 1] > PINK_GREEN_RANGE[0]) & (reg[..., 1] < PINK_GREEN_RANGE[1])
        & (reg[..., 2] > PINK_BLUE_RANGE[0]) & (reg[..., 2] < PINK_BLUE_RANGE[1])
    ).sum())


def match_region_type(text: str | None) -> str | None:
    """识别原文与类型名单比对(纯函数):去空格后等于名单词直接返回;
    不等时看文字里含有哪个词的首字或尾字,只对得上一个词才算它,
    同时指向两个词(错字各占一边)或一个都对不上返回 None,不猜。

    名单 13 个词首字互不相同、尾字也互不相同,单字即可唯一定位
    (两字词错一个字通用相似度只剩一半,不敢认;这里靠唯一性兜住)。
    """
    if not text:
        return None
    fixed = text.replace(' ', '').strip()
    if fixed in REGION_TYPES:
        return fixed
    candidates = [w for w in REGION_TYPES if w[0] in fixed or w[-1] in fixed]
    return candidates[0] if len(candidates) == 1 else None


def _ocr_text(ctx: SrContext, image: MatLike, box: tuple[int, int, int, int],
              pad: int, scale: float) -> str:
    """一个紧框加边距、放大 scale 倍后交文字识别,按识别序拼接结果。"""
    x1, y1, x2, y2 = box
    crop = cv2_utils.crop_image_only(image, Rect(x1 - pad, y1 - pad, x2 + pad, y2 + pad))
    if scale != 1.0:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    results = ctx.ocr_service.get_ocr_result_list(image=crop, crop_first=False)
    return ''.join(r.data for r in results).strip()


def _read_base_level(ctx: SrContext, image: MatLike,
                     base_box: tuple[int, int, int, int] | None) -> int | None:
    """读基础等级数字:裁基础数字紧框识别,结果不是纯数字给 None。"""
    if base_box is None:
        return None
    text = _ocr_text(ctx, image, base_box, LEVEL_OCR_PAD, LEVEL_OCR_SCALE)
    return int(text) if text.isdigit() else None


def _read_level_bonus(ctx: SrContext, image: MatLike, center_x: int,
                      base_box: tuple[int, int, int, int] | None,
                      areas: StationCardAreas) -> int | None:
    """读加成等级(蓝色「+N」):裁紧框识别,从结果里取数字;取不到给 None。
    卡面没有加成与有但读不出,调用方分不开,都给 None。基础数字没找到时
    跟着没有(加成跟在基础数字右边)。"""
    if base_box is None:
        return None
    box = locate_level_bonus_box(image, center_x, base_box[2], areas.level_row)
    if box is None:
        return None
    text = _ocr_text(ctx, image, box, BONUS_OCR_PAD, BONUS_OCR_SCALE)
    digits = re.sub(r'\D', '', text)
    return int(digits) if digits else None


def _read_region_type(ctx: SrContext, image: MatLike, center_x: int,
                      areas: StationCardAreas) -> str | None:
    """读区域类型:裁类型名紧框识别,原文与名单比对;找不到紧框或对不上给 None。"""
    box = locate_type_name_box(image, center_x, areas.type_strip)
    if box is None:
        return None
    text = _ocr_text(ctx, image, box, TYPE_OCR_PAD, TYPE_OCR_SCALE)
    return match_region_type(text)


def read_station_card(ctx: SrContext, image: MatLike, slot: int, card: StationCard,
                      areas: StationCardAreas) -> dict:
    """读一张站点卡,返回识别器 ``extras['options']`` 里的一项(纯读)。

    :param slot: 左起第几张,从 1 起(调用方按找卡结果现定)
    :param card: 找卡得到的卡位置(用横向中心与左端)
    :param areas: 画面档各纯定位区的行范围
    :return: ``{slot, type, level, level_bonus, selected, has_beacon}``;
    type / level / level_bonus 读不出是 None,selected / has_beacon 恒为布尔
    """
    center_x = card.center_x
    base_box = locate_base_level_box(image, center_x, areas.level_row)
    level = _read_base_level(ctx, image, base_box)
    bonus = _read_level_bonus(ctx, image, center_x, base_box, areas)
    region_type = _read_region_type(ctx, image, center_x, areas)
    panel_white = count_panel_white(image, center_x, areas.select_band)
    lime_left, lime_right = count_lime_edges(image, center_x, areas.card_band)
    selected = is_selected(panel_white, lime_left, lime_right)
    if selected:
        pink = count_pink(image, center_x - 110, center_x - 60, areas.beacon_row_selected)
    else:
        pink = count_pink(image, card.x1 - 16, card.x1 + 32, areas.beacon_row)
    return {
        'slot': slot,
        'type': region_type,
        'level': level,
        'level_bonus': bonus,
        'selected': selected,
        'has_beacon': pink < PINK_NO_BEACON_MIN,
    }
