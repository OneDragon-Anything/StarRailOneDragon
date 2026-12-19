"""选择祝福页 / 选择奇物页 / 选择方程页识别器的共用读取逻辑(纯读,并发安全)。

按「区域-卡名条」竖向条 + 每张卡的横向范围裁片 OCR 读卡名,与
``assets/game_data/div_uni/`` 数据表比对(先精确、再相似兜底)。
错字修正只收有证据的:间隔号「•」会被 OCR 认成「·」或「*」
(样本《甘草披萨•薄荷刨冰》实读「·」,2026-12-18 核对)。
"""
import difflib
from collections.abc import Callable
from dataclasses import dataclass

from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils import cv2_utils
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    BLESS_SCREEN,
    CURIO_SCREEN,
    EQUATION_SCREEN,
    StationCard,
    find_bless_cards,
    find_curio_cards,
    find_equation_cards,
    require_area_rect,
)
from sr_od.context.sr_context import SrContext

#: 卡名所在的竖向条(画面档纯定位区,只提供 y 范围;x 按每张卡自己的横向范围)
AREA_NAME_STRIP: str = '区域-卡名条'
#: 方程页的卡名条(画面档纯定位区,用法同「区域-卡名条」)
AREA_EQUATION_NAME_STRIP: str = '区域-方程名条'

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


@dataclass
class CardRead:
    """读到的一张卡:位置、序号、卡名与数据表对上的原始条目(op 挑卡用)。"""

    card: StationCard  # 卡的位置和点击坐标(1920×1080 画面坐标系,读卡时现定)
    slot: int  # 左起第几张,从 1 起(读卡时按从左到右的顺序现定)
    name: str | None  # 卡名;没读出是 None
    entries: list[dict] | None  # 卡名在数据表里对上的原始条目(跨期同名时多条);没读出或对不上是 None


def read_cards(
        ctx: SrContext,
        image: MatLike,
        screen_name: str,
        find_cards: Callable[[SrContext, MatLike], list[StationCard]],
        entries: list[dict],
        strip_area: str = AREA_NAME_STRIP,
) -> list[CardRead] | None:
    """读本页各卡:找卡 → 逐卡读名 → 和数据表比对,每张卡连位置带原始
    条目一起交回来(选项字典与挑卡规则共用的组装层)。

    一张卡都没找到时返回 None 不是空列表(空列表与「没读到」分不开)。

    :param find_cards: 本页找卡函数(祝福页现找 / 奇物页、方程页固定卡位)
    :param entries: 数据表条目
    :param strip_area: 卡名条的画面档区域名(纯定位区,只提供 y 范围)
    :return: 各张卡,从左往右排;一张卡都没找到返回 None
    """
    cards = find_cards(ctx, image)
    if not cards:
        return None
    reads: list[CardRead] = []
    for slot, card in enumerate(cards, start=1):
        name = read_option_name(ctx, image, screen_name, card, strip_area)
        reads.append(CardRead(
            card=card, slot=slot, name=name,
            entries=match_entries(entries, name)))
    return reads


def card_option(read: CardRead, category_key: str, match_key: str) -> dict:
    """一张卡的选项字典(与识别器返回的同一形态):

    ``{slot, name, <match_key>: [紧凑条目……]}``,紧凑条目由 entry_brief 生成。
    """
    return {
        'slot': read.slot,
        'name': read.name,
        match_key: None if read.entries is None else [
            entry_brief(e, category_key) for e in read.entries],
    }


def read_option_name(ctx: SrContext, image: MatLike,
                     screen_name: str, card: StationCard,
                     strip_area: str = AREA_NAME_STRIP) -> str | None:
    """读一张卡的卡名:名字条 y 范围 × 卡横向范围裁片 OCR,取全部文本拼接。

    拼接后按错字修正规则规范化(「·」「*」→「•」、去空格)。
    裁片是新数组,触发独立 OCR(结果正确,探针核对);没读到文本返回 None。
    """
    strip = require_area_rect(ctx, screen_name, strip_area)
    crop = cv2_utils.crop_image_only(
        image, Rect(card.x1, strip[1], card.x2, strip[3]))
    results = ctx.ocr_service.get_ocr_result_list(image=crop, crop_first=False)
    name = ''.join(r.data for r in results).strip()
    return normalize_card_name(name) or None


def read_options(
        ctx: SrContext,
        image: MatLike,
        screen_name: str,
        find_cards: Callable[[SrContext, MatLike], list[StationCard]],
        entries: list[dict],
        category_key: str,
        match_key: str,
        strip_area: str = AREA_NAME_STRIP,
) -> dict:
    """识别器的共用入口:调 read_cards 读出各卡,每张经 card_option 转成
    选项字典。

    一张卡都没找到时 options 是 None 不是空列表(空列表与「没读到」分不开)。

    :param find_cards: 本页找卡函数(祝福页现找 / 奇物页、方程页固定卡位)
    :param entries: 数据表条目
    :param category_key: 数据条目里命途或类别的字段名(path / category / path1)
    :param match_key: 返回项里对上条目的键名(blessing / curio / equation)
    :param strip_area: 卡名条的画面档区域名(纯定位区,只提供 y 范围)
    :return: {'options': [...]} 或 {'options': None}
    """
    reads = read_cards(ctx, image, screen_name, find_cards, entries, strip_area)
    if reads is None:
        return {'options': None}
    return {'options': [card_option(r, category_key, match_key) for r in reads]}


def read_bless_cards(ctx: SrContext, image: MatLike) -> list[CardRead] | None:
    """读「差分宇宙-选择祝福」页各卡(op 挑卡用):找卡用祝福页现找,
    条目用数据表 blessings。一张卡都没找到返回 None。"""
    return read_cards(ctx, image, BLESS_SCREEN, find_bless_cards,
                      ctx.div_uni_service.blessings)


def read_curio_cards(ctx: SrContext, image: MatLike) -> list[CardRead] | None:
    """读「差分宇宙-选择奇物」页各卡(op 挑卡用):找卡用固定卡位,
    条目用数据表 curios。一张卡都没找到返回 None。"""
    return read_cards(ctx, image, CURIO_SCREEN, find_curio_cards,
                      ctx.div_uni_service.curios)


def read_equation_cards(ctx: SrContext, image: MatLike) -> list[CardRead] | None:
    """读「差分宇宙-选择方程」页各卡(op 挑卡用):找卡用固定卡位,条目用
    数据表 equations,卡名条是「区域-方程名条」。一张卡都没找到返回 None。"""
    return read_cards(ctx, image, EQUATION_SCREEN, find_equation_cards,
                      ctx.div_uni_service.equations, AREA_EQUATION_NAME_STRIP)
