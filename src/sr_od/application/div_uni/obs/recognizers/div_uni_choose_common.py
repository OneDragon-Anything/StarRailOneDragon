"""选择祝福页 / 选择奇物页识别器的共用读取逻辑(纯读,并发安全)。

按「区域-卡名条」竖向条 + 每张卡的横向范围裁片 OCR 读卡名,与
``assets/game_data/div_uni/`` 数据表比对(先精确、再相似兜底)。
错字修正只收有证据的:间隔号「•」会被 OCR 认成「·」或「*」
(样本《甘草披萨•薄荷刨冰》实读「·」,2026-12-18 核对)。
"""
import difflib
from collections.abc import Callable

from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils import cv2_utils
from sr_od.application.div_uni.operations.run.div_uni_run_utils import StationCard
from sr_od.context.sr_context import SrContext

#: 卡名所在的竖向条(画面档纯定位区,只提供 y 范围;x 按每张卡自己的横向范围)
AREA_NAME_STRIP: str = '区域-卡名条'

#: 相似兜底阈值:与 DivUniService._FUZZY_CUTOFF 同口径。样本量化余量:
#: 5 字名差 1 字 0.80(全表最近干扰 0.22)在阈上,2 字名差 1 字 0.50 在阈下
#: (短名差一字等于换了一半,保守不匹配、返回 None,不误配)
FUZZY_CUTOFF: float = 0.6


def normalize_card_name(ocr_name: str) -> str:
    """OCR 读出的卡名规范化:间隔号族统一成数据表的「•」,去空格。"""
    return (ocr_name.replace('·', '•').replace('*', '•')
            .replace(' ', '').strip())


def match_entries(entries: list[dict], ocr_name: str | None) -> list[dict] | None:
    """卡名与数据表比对:精确命中(规范化后)全收;否则相似兜底单条。

    :param entries: 数据表条目(blessings 或 curios)
    :param ocr_name: OCR 读出的卡名;None(名字没读出)直接返回 None
    :return: 对上的条目列表(通常 1 项,跨期同名多项);对不上或名字缺失返回 None
    """
    if not ocr_name:
        return None
    fixed = normalize_card_name(ocr_name)
    exact = [e for e in entries if e['name'].replace(' ', '') == fixed]
    if exact:
        return exact
    idx = difflib.get_close_matches(fixed, [e['name'] for e in entries],
                                    n=1, cutoff=FUZZY_CUTOFF)
    if idx:
        return [next(e for e in entries if e['name'] == idx[0])]
    return None


def entry_brief(entry: dict, category_key: str) -> dict:
    """数据表条目 → 返回给调用方的紧凑形态(编号/星级/命途或类别/所属期/描述原文)。"""
    brief = {
        'id': entry['id'],
        'rarity': entry['rarity'],
        'seasons': list(entry.get('seasons') or []),
        'desc': entry['desc'],
    }
    brief[category_key] = entry[category_key]
    return brief


def read_option_name(ctx: SrContext, image: MatLike,
                     screen_name: str, card: StationCard) -> str | None:
    """读一张卡的卡名:名字条 y 范围 × 卡横向范围裁片 OCR,取全部文本拼接。

    拼接后按错字修正规则规范化(「·」「*」→「•」、去空格)。
    裁片是新数组,触发独立 OCR(结果正确,探针核对);没读到文本返回 None。
    """
    x1, y1, x2, y2 = _require_strip_rect(ctx, screen_name)
    crop = cv2_utils.crop_image_only(
        image, Rect(card.x1, y1, card.x2, y2))
    results = ctx.ocr_service.get_ocr_result_list(image=crop, crop_first=False)
    name = ''.join(r.data for r in results).strip()
    return normalize_card_name(name) or None


def _require_strip_rect(ctx: SrContext, screen_name: str) -> tuple[int, int, int, int]:
    """取画面档「区域-卡名条」的位置框;缺区域直接报错(坐标单一真相源)。"""
    area = ctx.screen_loader.get_area(screen_name, AREA_NAME_STRIP)
    if area is None:
        raise ValueError(f'画面档缺少区域 ({screen_name}, {AREA_NAME_STRIP}),无法读卡名')
    return area.rect.x1, area.rect.y1, area.rect.x2, area.rect.y2


def read_options(
        ctx: SrContext,
        image: MatLike,
        screen_name: str,
        find_cards: Callable[[SrContext, MatLike], list[StationCard]],
        entries: list[dict],
        category_key: str,
        match_key: str,
) -> dict:
    """识别器的共用主体:找卡 → 逐卡读名 → 与数据表比对。

    一张卡都没找到时 options 是 None 不是空列表(空列表与「没读到」分不开)。

    :param find_cards: 本页找卡函数(祝福页现找 / 奇物页固定卡位)
    :param entries: 数据表条目
    :param category_key: 数据条目里命途或类别的字段名(path / category)
    :param match_key: 返回项里对上条目的键名(blessing / curio)
    :return: {'options': [...]} 或 {'options': None}
    """
    cards = find_cards(ctx, image)
    if not cards:
        return {'options': None}
    options: list[dict] = []
    for slot, card in enumerate(cards, start=1):
        name = read_option_name(ctx, image, screen_name, card)
        matched = match_entries(entries, name)
        options.append({
            'slot': slot,
            'name': name,
            match_key: None if matched is None else [
                entry_brief(e, category_key) for e in matched],
        })
    return {'options': options}
