"""开拓商店(银轨商店)面板读数层:余额 / 四商品槽结构化读卡 / 帕姆王进度,入口 read_trainshop_frame。
结构仿金币商店 read_shop_cards:定长 4 槽 + {kind, card} 元素;「全部刷新」钮轮转占位,
可占 1-4 任一槽或不在场,按名行文本识别槽位;卡身份 SIFT 立绘优先、名行 OCR 兜底。
面板二态:slots(槽带态)/ showcase(中央展示卡态,四信号齐才判,缺一 unknown 不猜)。
showcase = 首开空池软锁或恢复态死锁,读层只报实读,处置语义归调用方。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

import cv2

from one_dragon.utils import str_utils
from sr_od.application.currency_war.kernel.cw_obs_core import (
    PIONEER_SHOP_SCREEN_NAME,
    _area_rect,
    _ocr,
    ocr_magnified,
)
from sr_od.application.currency_war.obs.currency_war_char_id import (
    identify_character,
)
from sr_od.application.currency_war.obs.cw_equipment import (
    equip_icon_dir,
    load_equip_icons_by_category,
)
from sr_od.application.currency_war.obs.cw_identity_obs import (
    ensure_portrait_templates,
    resolve_char_name,
)
from sr_od.application.currency_war.obs.cw_observation import (
    _trial_badge_hit_in_crop,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

# 画面档 area 名(单一真相源 = currency_war_battle_prep_pioneer_shop.yml)
A_TS_CARD_PREFIX: str = '商品卡-'          # 商品卡-1..4(槽带)+ 商品卡-展示(展示卡)
A_TS_NAME_PREFIX: str = '商品名行-'        # 商品名行-1..4(卡底名行 OCR 带)
A_TS_DETAIL_PREFIX: str = '按钮-详情-'      # 按钮-详情-1..4(槽带态锚;showcase 态
#                                           仅展示卡自带「详情」钮落按钮-详情-3)
A_TS_REFRESH_COST: str = '读区-刷新费用'    # 槽 1 刷新钮名行右端的价格数字小窗(只框数字;读法见 _read_refresh_cost)
A_TS_BALANCE: str = '读区-星穹列车币'       # 顶部开拓力余额(area 名沿用建档旧称,货币名 = 开拓力)
A_TS_PAM: str = '读区-帕姆王进度'          # 右侧帕姆王进度环数字
A_TS_SHOWCASE_CARD: str = '商品卡-展示'     # 中央展示卡(showcase 态唯一卡)

#: 「全部刷新」锚文本(刷新钮名行 text;op 守卫与读层共用)
REFRESH_ANCHOR_TEXT: str = '全部刷新'
#: 详情按钮锚文本(槽带态判定;与画面档 area text 同值)
DETAIL_ANCHOR_TEXT: str = '详情'

#: 槽带态判定阈:详情按钮 OCR 命中数 ≥ 2(槽带态每槽卡底一枚「详情」钮恒 4 枚,showcase 态仅展示卡一枚恒 1,阈 2 取间隔中点)。
#: 买/刷 op 的守卫必须消费本常量,禁在 op 侧复刻判据。
PANEL_DETAIL_HIT_MIN: int = 2
#: showcase 态判定的槽 1 亮度阈:showcase 态同区暗底 40.8-40.9,阈 55。
#: 商品卡槽 1 亮度 40.7-50.6 同落暗带——本阈只作 showcase 四信号之一,不可单独作槽带态判定。
_SHOWCASE_SLOT1_BRIGHT_MAX: float = 55.0
_BALANCE_MAX: int = 99999
#: 帕姆王解锁阈值(分母真值;实测 0/500、15/500、60/500、136/500;非 500 = 误读)
PAM_TARGET: int = 500

# OCR 名行误读修复:属性加成卡名的档位后缀罗马数字「Ⅰ」被 OCR 读成「|」/「l」/「I」/「1」,按已知结构改回「Ⅰ」。
# 只在非空 CJK 结尾时改写,不碰英文名。
_ATTR_TAIL_FIX = re.compile(r'^(.+[\u4e00-\u9fff])[|lI1]$')

# ===== 列车改件图标族分型(TM 命中定类型,不按名字清单)=====
# 家族成员 = 注册表里类别为「列车改件」的装备,图取装备图标库,不维护名字清单——注册表新登记一件就自动入族。
_TRAIN_MOD_CATEGORY: str = '列车改件'
#: 卡面 = 官方图标整图等比缩小,渲染尺寸是布局常量:模板统一缩到 79px 再比(图标库原图宽 128,79 ≈ 128 × 0.62)。
#: 标定与证据帧 = fixture panel_slots_{f,g}_trainmod(测试 test_cw_trainshop_obs.py)。
_TRAIN_MOD_TM_SIZE: int = 79
#: 图标在卡内的固定位置:官方图标整图渲染于卡左上区(商品卡 rect 内相对偏移),族内所有卡同布局。
#: 先裁窄带再模板匹配,降低误报面与耗时。
_TRAIN_MOD_ZONE: tuple[int, int, int, int] = (40, 40, 170, 170)
#: 家族命中阈:真值最低 0.769 / 噪声最高 0.408(9 帧 ×4 槽全 fixture 扫描),取间隔近中点 0.60,两侧余量 ≥0.17。
_TRAIN_MOD_TM_THRESH: float = 0.60

_TRAIN_MOD_TMS: list[MatLike] | None = None
"""列车改件图标模板缓存(模块级,首次加载后复用;一张都取不到 → 空表 = 分型静默关闭)。"""


def _get_train_mod_templates() -> list[MatLike]:
    """加载列车改件图标模板族(RGB,79px 缩放后缓存;图标库缺席或一张都取不到 → 空表)。"""
    global _TRAIN_MOD_TMS
    if _TRAIN_MOD_TMS is None:
        icons = load_equip_icons_by_category(equip_icon_dir(), _TRAIN_MOD_CATEGORY)
        _TRAIN_MOD_TMS = [cv2.resize(img, (_TRAIN_MOD_TM_SIZE,) * 2, interpolation=cv2.INTER_AREA)
                          for img in icons.values()]
    return _TRAIN_MOD_TMS


def match_train_mod_icon(card_crop: MatLike) -> bool:
    """商品卡裁片(RGB)→ 列车改件图标族 TM 命中:图标族任一模板在卡上图标区命中即真,与名行文字无关。
    模板族一张都取不到 → False(分型关闭,回落 other 不中断)。
    """
    tms = _get_train_mod_templates()
    if not tms or card_crop is None or card_crop.size == 0:
        return False
    zx1, zy1, zx2, zy2 = _TRAIN_MOD_ZONE
    h, w = card_crop.shape[:2]
    zone = card_crop[zy1:min(zy2, h), zx1:min(zx2, w)]
    if zone.shape[0] < _TRAIN_MOD_TM_SIZE or zone.shape[1] < _TRAIN_MOD_TM_SIZE:
        return False
    for tm in tms:
        if float(cv2.matchTemplate(zone, tm, cv2.TM_CCOEFF_NORMED).max()) \
                >= _TRAIN_MOD_TM_THRESH:
            return True
    return False


#: 属性卡档位是单个罗马数字,整图识别偶尔把末尾档位字符读重(「后台强度ⅢⅢ」),只留一个。
_ATTR_TIER_DUP = re.compile(r'([ⅠⅡⅢⅣⅤ])\1+$')


def normalize_attr_name(name: str) -> str:
    """OCR 名行文本 → 规范商品名(纯函数):档位后缀「|」等误读修复为「Ⅰ」,重复的档位后缀只留一个。"""
    stripped = _ATTR_TIER_DUP.sub(r'\1', name.strip())
    m = _ATTR_TAIL_FIX.match(stripped)
    return f'{m.group(1)}Ⅰ' if m else stripped


def split_name_cost(entries: list[tuple[str, int]]) -> tuple[str, int | None]:
    """名行 OCR 条目 → ``(规范名, 标价 | None)``(纯函数)。``entries`` = (文本, 中心 x) 列表:
    按 x 排序后行尾纯数字条目 = 标价(开拓力数字渲染在名行右端),其余条目拼接 = 名字;
    无数字条目 → cost None(不猜)。
    """
    if not entries:
        return '', None
    ordered = sorted(entries, key=lambda t: t[1])
    cost: int | None = None
    name_parts: list[str] = []
    for text, _x in ordered:
        t = (text or '').replace(' ', '')
        if not t:
            continue
        if t.isdigit():
            cost = int(t)
        else:
            name_parts.append(t)
    return normalize_attr_name(''.join(name_parts)), cost


def is_refresh_anchor(texts: list[str]) -> bool:
    """名行 OCR 文本 → 「全部刷新」锚命中(纯函数;lcs 0.7 与画面档同域)。"""
    return any(str_utils.find_by_lcs(REFRESH_ANCHOR_TEXT, t or '', percent=0.7)
               for t in texts)


def parse_pam_text(texts: list[str]) -> tuple[int, int] | None:
    """帕姆王读区 OCR 文本 → ``(当前进度, 目标)``(纯函数);读不到/形态不符 → None。

    分母恒 ``PAM_TARGET``(500):非 500 = OCR 误读,保守返 None 不猜。
    """
    for t in texts:
        m = re.search(r'(\d+)\s*/\s*(\d+)', t or '')
        if m is None:
            continue
        cur, target = int(m.group(1)), int(m.group(2))
        if target == PAM_TARGET and 0 <= cur <= target:
            return cur, target
    return None


@dataclass
class TrainShopCard:
    """开拓商店单张卡面读数(JSON 经 asdict 展开)。
    ``slot`` = 商品卡区物理槽位 1-4(左→右,= screen_info「商品卡-N」序号,生成期快照);
    ``x`` = 槽卡 rect 中心 x(点击用);``item_type``:char = SIFT 命中角色 / train_mod = 列车改件卡 /
    other = 其余非角色卡;faction = registry 首阵营,'?' = 未识别;``star`` 恒 None(卡面无星级未建模)。
    """

    slot: int
    x: int
    name: str
    faction: str
    cost: int | None
    star: int | None
    trial: bool
    item_type: str


@dataclass
class TrainShopSlot:
    """单槽三态:{kind, card}(仿金币商店 ShopSlot)。
    kind:refresh = 「全部刷新」钮(轮转占位,可在 1-4 任一槽,按名行锚识别)/ content = 商品卡 /
    unknown = 应有内容但识别失败(决策一律跳过);不设 empty 态,出现空槽即 unknown。
    """

    kind: str
    card: TrainShopCard | None


def _slot_name_line_ocr(ctx: SrContext, screen: MatLike, band_rect: Rect) -> list[OcrMatchResult]:
    """槽底名行 OCR:先识别整张图再保留落在名行内的结果,不走先裁剪——裁下来的小图会把
    名字和价格合成一段拆不出价格;整图识别结果按帧缓存,同帧四槽共用一次识别。
    中央展示卡名行不走这里(价格常是单数字「0」,整图漏检,展示卡仍先裁剪再识别)。
    """
    return _ocr(ctx, screen, band_rect, crop_first=False)


def _first_int(results: list[OcrMatchResult]) -> int | None:
    """识别结果里第一条带数字的,取其中第一段数字;都没有 → None。"""
    for r in results:
        m = re.search(r'\d+', r.data or '')
        if m is not None:
            return int(m.group())
    return None


def _read_refresh_cost(ctx: SrContext, screen: MatLike, rect: Rect) -> int | None:
    """刷新钮费用:「读区-刷新费用」小窗裁下来放大后识别,取第一个整数;读不到 → None。"""
    return _first_int(ocr_magnified(ctx, screen, rect))


def read_trainshop_balance(ctx: SrContext, screen: MatLike) -> int | None:
    """开拓力余额(读区-星穹列车币,框只框数字不含货币图标——图标在框里会被读成数字混入)。
    先整图识别(与商品名行同一次),没读到再把框裁下来放大识别一次(单数字「0」整图检不出);
    读不到/越界(> ``_BALANCE_MAX``)→ None(不猜)。
    """
    rect = _area_rect(ctx, A_TS_BALANCE, PIONEER_SHOP_SCREEN_NAME)
    if rect is None:
        return None
    value = _first_int(_ocr(ctx, screen, rect, crop_first=False))
    if value is None:
        value = _first_int(ocr_magnified(ctx, screen, rect))
    return value if value is not None and value <= _BALANCE_MAX else None


def read_pam_progress(ctx: SrContext, screen: MatLike) -> tuple[int, int] | None:
    """帕姆王累计消费进度(N/500;软锁/死锁帧实测帕姆块缺席 → None)。"""
    rect = _area_rect(ctx, A_TS_PAM, PIONEER_SHOP_SCREEN_NAME)
    if rect is None:
        return None
    return parse_pam_text([r.data or '' for r in
                           _ocr(ctx, screen, rect, crop_first=True)])


def _refresh_cost_from_entries(entries: list[tuple[str, int]]) -> int | None:
    """刷新钮名行条目 → 标价(纯函数):按 x 序首个含数字条目取首个数字串。

    「1 力/次」混合条目(OCR 不拆货币字)与纯数字条目同判;纯文字条目跳过。
    无任何数字 → None(不猜)。
    """
    for text, _x in sorted(entries, key=lambda t: t[1]):
        m = re.search(r'\d+', text or '')
        if m is not None:
            return int(m.group())
    return None


def _count_detail_hits(ctx: SrContext, screen: MatLike) -> int:
    """四「按钮-详情-N」area OCR「详情」锚命中数(lcs 0.5 与画面档同域)。

    area 缺失(建档漂移)按未命中计——命中数不足自然落 showcase/unknown
    分支,不猜。
    """
    hits = 0
    for idx in range(1, 5):
        rect = _area_rect(ctx, f'{A_TS_DETAIL_PREFIX}{idx}',
                          PIONEER_SHOP_SCREEN_NAME)
        if rect is None:
            continue
        if any(str_utils.find_by_lcs(DETAIL_ANCHOR_TEXT, r.data or '',
                                     percent=0.5)
               for r in _ocr(ctx, screen, rect, crop_first=True)):
            hits += 1
    return hits


def _read_showcase(ctx: SrContext, screen: MatLike) -> dict | None:
    """中央展示卡读数 → {name, cost, cx, cy} | None(展示卡有名行才产出)。"""
    rect = _area_rect(ctx, A_TS_SHOWCASE_CARD, PIONEER_SHOP_SCREEN_NAME)
    if rect is None:
        return None
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return None
    entries = [(r.data or '', r.center.x)
               for r in _ocr(ctx, screen, rect, crop_first=True)]
    name, cost = split_name_cost(entries)
    if not name:
        return None
    return {'name': name, 'cost': cost,
            'cx': (rect.x1 + rect.x2) // 2, 'cy': (rect.y1 + rect.y2) // 2}


def _read_slot(ctx: SrContext, screen: MatLike, idx: int,
               templates) -> TrainShopSlot:
    """读单槽(idx 1-4):刷新钮/名行/SIFT 三源判 kind,身份 SIFT 优先 OCR 兜底。
    刷新钮按名行「全部刷新」锚识别(轮转占位,任意槽位):费用 = 名行条目数字提取
    (「1 力/次」形态);名行无数字且槽 1 时走「读区-刷新费用」小窗裁剪放大识别。
    """
    rect = _area_rect(ctx, f'{A_TS_CARD_PREFIX}{idx}', PIONEER_SHOP_SCREEN_NAME)
    band_rect = _area_rect(ctx, f'{A_TS_NAME_PREFIX}{idx}', PIONEER_SHOP_SCREEN_NAME)
    if rect is None or band_rect is None:
        return TrainShopSlot(kind='unknown', card=None)   # 建档漂移:不猜留缺口
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    entries = [(r.data or '', r.center.x)
               for r in _slot_name_line_ocr(ctx, screen, band_rect)]
    name_raw, cost = split_name_cost(entries)
    if is_refresh_anchor([t for t, _ in entries]):
        refresh_cost = _refresh_cost_from_entries(entries)
        if refresh_cost is None and idx == 1:
            rc_rect = _area_rect(ctx, A_TS_REFRESH_COST, PIONEER_SHOP_SCREEN_NAME)
            if rc_rect is not None:
                refresh_cost = _read_refresh_cost(ctx, screen, rc_rect)
        return TrainShopSlot(kind='refresh', card=TrainShopCard(
            slot=idx, x=(rect.x1 + rect.x2) // 2, name=REFRESH_ANCHOR_TEXT,
            faction='?', cost=refresh_cost, star=None, trial=False,
            item_type='other'))
    avatar_id, _inliers = (identify_character(crop, templates)
                           if (templates is not None and crop.size > 0)
                           else (None, 0))
    name = resolve_char_name(avatar_id) if avatar_id else ''
    if name:
        ch = ctx.currency_war_service.get_char(name)
        faction = (ch.factions[0] if (ch is not None and ch.factions)
                   else ('' if ch is not None else '?'))
        card_name, item_type = name, 'char'
    elif name_raw:
        # 列车改件分型 = 图标族 TM(名字清单不可靠:注册表外的改件在售);
        # 名行 OCR 照常作读名源,分型只决定 item_type。
        item_type = ('train_mod' if match_train_mod_icon(crop) else 'other')
        card_name, faction = name_raw, '?'
    else:
        return TrainShopSlot(kind='unknown', card=None)
    trial = (_trial_badge_hit_in_crop(crop)
             if crop.size > 0 else False)
    return TrainShopSlot(kind='content', card=TrainShopCard(
        slot=idx, x=(rect.x1 + rect.x2) // 2, name=card_name,
        faction=faction, cost=cost, star=None, trial=trial,
        item_type=item_type))


def _side_name_lines_empty(ctx: SrContext, screen: MatLike) -> bool:
    """名行 1/2/4 全空判定(showcase 第四信号):三 rect 任一 OCR 有内容 → False。
    防槽带 OCR 抖动帧(详情锚偶发低命中)误入 showcase;
    area 缺失 → False(四信号不齐,判 unknown 不猜)。
    """
    for idx in (1, 2, 4):
        band_rect = _area_rect(ctx, f'{A_TS_NAME_PREFIX}{idx}',
                               PIONEER_SHOP_SCREEN_NAME)
        if band_rect is None:
            return False
        if any((r.data or '').strip()
               for r in _slot_name_line_ocr(ctx, screen, band_rect)):
            return False
    return True


def read_trainshop_panel(ctx: SrContext, screen: MatLike) -> dict:
    """面板全量读数 → {mode, shop_cards, refresh_slot, showcase_card}(可直接 JSON 化)。
    mode='slots':shop_cards = 定长 4 槽(下标 0-3 ↔ 物理槽 1-4,刷新钮所在槽 kind='refresh'),
    refresh_slot = 刷新钮物理槽号(不在场 None);mode='showcase':槽带不在场(shop_cards/refresh_slot
    为 None),showcase_card = 中央展示卡读数(解锁点击点 cx/cy);
    四信号不全 → mode='unknown',三键全 None(不猜)。
    """
    if _count_detail_hits(ctx, screen) >= PANEL_DETAIL_HIT_MIN:
        templates = ensure_portrait_templates(ctx)
        slots = [_slot_to_json(_read_slot(ctx, screen, i, templates))
                 for i in range(1, 5)]
        refresh_slot = next((s['card']['slot'] for s in slots
                             if s['kind'] == 'refresh'
                             and s['card'] is not None), None)
        return {'mode': 'slots', 'shop_cards': slots,
                'refresh_slot': refresh_slot, 'showcase_card': None}
    showcase = _read_showcase(ctx, screen)
    slot1_rect = _area_rect(ctx, f'{A_TS_CARD_PREFIX}1', PIONEER_SHOP_SCREEN_NAME)
    slot1_dark = False
    if slot1_rect is not None:
        crop = screen[slot1_rect.y1:slot1_rect.y2, slot1_rect.x1:slot1_rect.x2]
        slot1_dark = (crop.size > 0
                      and float(crop.mean()) < _SHOWCASE_SLOT1_BRIGHT_MAX)
    if (showcase is not None and slot1_dark
            and _side_name_lines_empty(ctx, screen)):
        return {'mode': 'showcase', 'shop_cards': None, 'refresh_slot': None,
                'showcase_card': showcase}
    return {'mode': 'unknown', 'shop_cards': None, 'refresh_slot': None,
            'showcase_card': None}


def find_refresh_slot(ctx: SrContext, screen: MatLike) -> int | None:
    """逐槽名行找「全部刷新」钮 → 物理槽号 1-4;不在场 → None(常态可不在场)。
    供刷新 op 守卫定位用(点击随槽位),禁止在 op 内散写逐槽扫描;
    完整读数(含费用)走 :func:`read_trainshop_panel`。
    """
    for idx in range(1, 5):
        band_rect = _area_rect(ctx, f'{A_TS_NAME_PREFIX}{idx}',
                               PIONEER_SHOP_SCREEN_NAME)
        if band_rect is None:
            continue
        if is_refresh_anchor([r.data or ''
                              for r in _slot_name_line_ocr(ctx, screen, band_rect)]):
            return idx
    return None


def read_trainshop_slot_line(ctx: SrContext, screen: MatLike,
                             idx: int) -> tuple[str, int | None]:
    """单槽名行轻读 → ``(规范名, 标价 | None)``(零 SIFT;op 补位验证用的
    轻量前后对照源,完整读卡走 :func:`read_trainshop_panel`)。
    rect 缺失(建档漂移)→ ``('', None)``。"""
    band_rect = _area_rect(ctx, f'{A_TS_NAME_PREFIX}{idx}', PIONEER_SHOP_SCREEN_NAME)
    if band_rect is None:
        return '', None
    entries = [(r.data or '', r.center.x)
               for r in _slot_name_line_ocr(ctx, screen, band_rect)]
    return split_name_cost(entries)


def _slot_to_json(slot: TrainShopSlot) -> dict:
    """TrainShopSlot → JSON dict(仿金币商店 _shop_slots_to_json)。"""
    return {'kind': slot.kind,
            'card': asdict(slot.card) if slot.card is not None else None}


@dataclass
class TrainShopFrameReading:
    """开拓商店一帧的读数(认一遍的产物)。每一项都是读这一帧时的值;读不到的是空,不伪造。
    给 agent 的那一份读不到时给 ``null``,见 ``architecture.md``「画面观察器」一节。
    """

    #: 面板读数,键 ``mode`` / ``shop_cards`` / ``refresh_slot`` / ``showcase_card``
    #: (各键的内容见 :func:`read_trainshop_panel`;已经是能直接转成 JSON 的形状)。
    panel: dict = field(default_factory=dict)
    #: 开拓力余额。
    balance: int | None = None
    #: 帕姆王累计消费进度 (当前, 目标);画面上没有这一块或读不出是 ``None``。
    pam_progress: tuple[int, int] | None = None


def read_trainshop_frame(ctx: SrContext, screen: MatLike) -> TrainShopFrameReading:
    """认一遍:从一张开拓商店截图读出面板、余额、帕姆王进度。

    不点击、不截图、不写状态——只读;写对局状态由调它的底层函数在上报那一步做
    (operations/cw_screen/cw_screen_train_shop_observer.py)。
    """
    return TrainShopFrameReading(
        panel=read_trainshop_panel(ctx, screen),
        balance=read_trainshop_balance(ctx, screen),
        pam_progress=read_pam_progress(ctx, screen))
