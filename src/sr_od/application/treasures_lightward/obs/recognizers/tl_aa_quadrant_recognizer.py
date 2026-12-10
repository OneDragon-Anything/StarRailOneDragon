"""异相仲裁-裁决象限画面额外识别器(per-screen recognizer)。

``analyze_screen`` 精准命中「异相仲裁-裁决象限」后按 ``screen_name`` 查表调用本识别器,
把三选一增益弹窗的结构化事实(每张卡的标题与描述)塞进 ``extras``。
增益名称与卡片矩形从画面档读区域,不写死在代码里(与末日幻影/虚构叙事两个
同类识别器把矩形写死不同,画面档改了这里自动跟上)。增益名称随期变,按卡片
位置实读。读数口径:读不出给 None,不给空字符串
(2026-12-06-cw-empty-vs-unread 定的统一做法)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.treasures_lightward.obs.tl_team_common import get_area_rect

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = '异相仲裁-裁决象限'

_CARD_SLOTS: tuple[int, ...] = (1, 2, 3)  #: 增益卡片序号,1 基,画面从上到下(装配点击按此序)


class TlAaQuadrantRecognizer(ScreenRecognizer):
    """异相仲裁-裁决象限画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'buffs': '三个增益,按从上到下的顺序,每个元素有 slot、name、desc',
        'buffs[].name': '「名称-增益N」里读到的标题;读不出是 None',
        'buffs[].desc': '卡片里除标题以外的文字合起来;读不出是 None,不是空字符串',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  本识别器经 screen_loader 读 area,未直接用入参
    ) -> dict | None:
        """读三选一增益弹窗结构化事实 → dict;字段含义见 ``extras_doc``。"""
        results = ctx.ocr_service.get_ocr_result_list(image=image, crop_first=False)
        return {
            'buffs': [
                _read_buff(ctx, results, slot) for slot in _CARD_SLOTS
            ],
        }


def _read_buff(ctx: SrContext, results: list, slot: int) -> dict:
    """单张增益卡:名称 = 「名称-增益N」读区内的行;描述 = 卡片矩形内、名称读区外的行按 y 合并。"""
    card_rect = get_area_rect(ctx, f'卡片-增益{slot}', SCREEN_NAME)
    name_rect = get_area_rect(ctx, f'名称-增益{slot}', SCREEN_NAME)
    name_lines = _lines_in(results, name_rect) if name_rect is not None else []
    desc_lines: list[tuple[int, str]] = []
    if card_rect is not None:
        for text, center in _line_centers(results):
            if not _center_in(center, card_rect):
                continue
            if name_rect is not None and _center_in(center, name_rect):
                continue
            desc_lines.append((int(center[1]), text))
    return {
        'slot': slot,
        'name': _merge(name_lines) or None,
        'desc': _merge(desc_lines) or None,
    }


def _line_centers(results: list) -> list[tuple[str, tuple[float, float]]]:
    """OCR 结果 → (文本, 行中心点) 列表,过滤空文本。"""
    out: list[tuple[str, tuple[float, float]]] = []
    for r in results:
        text = (r.data or '').strip()
        if not text:
            continue
        out.append((text, (r.x + r.w / 2, r.y + r.h / 2)))
    return out


def _lines_in(results: list, rect: Rect) -> list[tuple[int, str]]:
    """中心点落在矩形内的 OCR 行,(y, 文本) 列表。"""
    out: list[tuple[int, str]] = []
    for text, (cx, cy) in _line_centers(results):
        if rect.x1 <= cx <= rect.x2 and rect.y1 <= cy <= rect.y2:
            out.append((int(cy), text))
    return out


def _center_in(center: tuple[float, float], rect: Rect) -> bool:
    """中心点是否落在矩形内。"""
    cx, cy = center
    return rect.x1 <= cx <= rect.x2 and rect.y1 <= cy <= rect.y2


def _merge(lines: list[tuple[int, str]]) -> str:
    """按 y 序合并多行文本(空列表 → 空串,由调用方转 None)。"""
    ordered = sorted(lines, key=lambda item: item[0])
    return ' '.join(text for _, text in ordered)
