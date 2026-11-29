"""开拓商店(银轨商店)面板读数层:余额 / 四商品槽结构化读卡 / 帕姆王进度。

入口是 :func:`read_trainshop_frame`(认一遍:面板 + 余额 + 帕姆王进度)。读这个画面的两处用的都是本模块:
MCP 的画面观察器读整个面板(经 ``observe_train_shop_screen``,operations/cw_screen/
cw_screen_train_shop_observer.py);另外读它的只有 agent 经 MCP 调的买卡、全部刷新两个动作 op,
它们点之前和点之后只读自己要用的那一小块(某一槽的名字行、「全部刷新」在第几槽、余额、帕姆王进度)。
结构仿金币商店
``read_shop_cards`` 同构:定长槽数组 + {kind, card} 元素,差异面:

- 槽带 = 定长 4 槽商品混合池;「全部刷新」钮**轮转占位**——可占 1-4 任一槽
  (槽 1 = 第十一局实测;槽 4 = 第二十四局 2-4 实拍「1 力/次」),也可不在场
  (1-6 实拍四槽全商品;金币商店 5 牌无此形态);刷新钮按名行文本识别其槽位,
  不按固定槽位锚定;
- 身份双源:SIFT 立绘识别(角色卡)优先,名行文字 OCR 兜底(属性加成卡无立绘,
  只走 OCR——金币商店纯 SIFT,本面板卡面有属性文字卡故双源);列车改件卡在
  OCR 兜底层再按图标模板族匹配分型(:func:`match_train_mod_icon`,家族成员 =
  模板目录全集,未注册成员天然分对);
- 费用 = 名行行尾数字 OCR(开拓力标价;金币商店的费用徽章两级管线不适用,
  本面板标价渲染在卡底名行,无独立徽章);
- 星级恒 None:卡面无星级徽标,入场星级规则未建模(字段与金币商店 ShopCard
  对齐预留);试用标记沿用金币商店「试用」标签统一判别(实测 4 槽 5 帧
  零命中——列车商店未见试用形态,字段保留)。

**模式二态**(面板有两种呈现形态,fixture = sr-od-test/screens/货币战争-备战-开拓商店/
panel_slots_{a,b,c}_r13、panel_slots_{d,e}_r15、panel_slots_{f,g}_trainmod、
panel_showcase_r13、panel_showcase_deadlock_r13):

- ``slots``(常规槽带态):详情按钮锚命中 ≥ 2(每槽卡底「详情」钮,实测恒 4/4);
  槽 1-4 逐槽读,刷新钮所在槽(名行「全部刷新」锚)kind=refresh,其余商品;
- ``showcase``(中央展示卡态):**四信号齐才判**——详情命中 ≤ 1(展示卡自带
  「详情」钮落「按钮-详情-3」区,实测恒 1)+ 展示卡有名行 + 槽 1 亮度落暗带
  + 名行 1/2/4 全空,缺一 unknown 不猜。实测两帧(第十一局首开帧 013105 与
  第十三局恢复态死锁帧 122630)画面同构——本态 = 玩家卡「首开空池软锁态」
  (银轨首次开张自动弹面板)或恢复态死锁(游戏侧缺陷已登记),读层无法也不必
  区分二者,如实产出展示卡读数与点击坐标,处置语义归调用方(玩家卡操作节:
  解锁 = 点中央展示卡)。
  旧判定(「槽 1 名行 = 全部刷新」单锚 + 展示卡有名行 + 槽 1 暗三信号)对
  四槽全商品形态失效,已实测双重误触发:商品卡槽 1 亮度 50.6/40.7 落暗带
  (< 55),展示卡 rect(940-1150)与商品卡-3 rect(933-1153)近同位读到商品
  文字——单锚架构整体退役,详情按钮锚与槽位无关,是两态间唯一实测稳定的
  区分信号(证据帧 = cw-live-r15 game24-r15b_railshop_*.png,第二十四局)。

帕姆王进度 = 「读区-帕姆王进度」OCR「N/500」(N = 本局累计消费,满 500 送帕姆王,
每局从 0 重起);分母恒 500 实测,非 500 判误读返 None(保守不猜)。注意:首开
空池帧(013105)实测帕姆块整体未渲染读 None,与玩家卡「软锁态全程可读」(另局
2026-11-20 口径)两样本并存——读层只报实读,不裁口径。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

import cv2

from one_dragon.utils import cv2_utils, str_utils
from one_dragon.utils.file_utils import get_project_root
from sr_od.application.currency_war.data.cw_chars import get_char
from sr_od.application.currency_war.kernel.cw_obs_core import (
    PIONEER_SHOP_SCREEN_NAME,
    _area_rect,
    _ocr,
)
from sr_od.application.currency_war.obs.currency_war_char_id import (
    identify_character,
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

#: 槽带态判定阈:详情按钮 OCR 命中数 ≥ 2。槽带态每槽卡底一枚「详情」钮,
#: 实测恒 4/4(1-6 两帧 + r13 三 slots 帧);showcase 态仅展示卡自带一枚落
#: 「按钮-详情-3」,实测恒 1——阈 2 取两组样本间隔中点(fixture 见模块 docstring)。
#: 公开常量:买/刷 op 守卫同源消费(判据单一源,禁 op 侧复刻)。
PANEL_DETAIL_HIT_MIN: int = 2
#: showcase 态判定的槽 1 亮度阈(showcase 态同区暗底 40.8-40.9;阈 55。
#: 注意:商品卡槽 1 亮度 40.7-50.6 同落暗带——本阈只作 showcase 四信号之一,
#: 不可单独作槽带态判定)
_SHOWCASE_SLOT1_BRIGHT_MAX: float = 55.0
_BALANCE_MAX: int = 99999
#: 帕姆王解锁阈值(分母真值;实测 0/500、15/500、60/500、136/500;非 500 = 误读)
PAM_TARGET: int = 500

# OCR 名行读音修复:属性加成卡名的档位后缀罗马数字「Ⅰ」被 OCR 读成
# 「|」/「l」/「I」/「1」(实测「后台强度Ⅰ」→「后台强度|」),按已知结构修复
# (AGENTS §8 识别结构已知文本应用规则修复);非空 CJK 结尾才改写,不碰英文名。
_ATTR_TAIL_FIX = re.compile(r'^(.+[\u4e00-\u9fff])[|lI1]$')

# ===== 列车改件图标族分型(TM 命中定类型,不按名字清单)=====
# 家族成员单一真相源 = 模板目录全集(assets/template/cw_official_icons/train_mod/,
# 官方图标原尺寸 128px 入库):目录里有几张,家族就按几张匹配,新成员入库即
# 自动入族,代码不维护名字清单——未注册进商店的成员(如超载能源模块)天然分对。
_TRAIN_MOD_TMPL_SUBDIR: str = 'cw_official_icons/train_mod'
#: 卡面渲染 = 官方图标整图等比缩小,渲染尺寸是布局常量:128px 模板 ×79px,
#: 两真值帧多尺度扫描同峰(0.62 倍;领航旗帜 0.848 / 超载能源模块 0.769,
#: 峰两侧 ±0.02 显著回落)——证据帧 2026-11-28 3-6 备战两帧(fixture
#: panel_slots_{f,g}_trainmod),标定法同遗器/光锥域(私有仓 icon-template-boundaries)。
_TRAIN_MOD_TM_SIZE: int = 79
#: 图标在卡内的固定位置:官方图标整图渲染于卡左上区(商品卡 rect 内相对偏移),
#: 两真值帧实测同位(族内所有卡同布局),先裁窄带再 TM(降误报面与耗时)。
_TRAIN_MOD_ZONE: tuple[int, int, int, int] = (40, 40, 170, 170)
#: 家族命中阈:真值最低 0.769(超载能源模块)/ 噪声最高 0.408(9 帧 ×4 槽
#: 全 fixture 扫描:角色/属性/刷新钮槽),取间隔近中点 0.60,两侧余量 ≥0.17。
_TRAIN_MOD_TM_THRESH: float = 0.60

_TRAIN_MOD_TMS: list[MatLike] | None = None
"""列车改件图标模板缓存(模块级,首次加载后复用;空目录 → 空表 = 分型静默关闭)。"""


def _get_train_mod_templates() -> list[MatLike]:
    """加载列车改件图标模板族(RGB,79px 缩放后缓存;目录缺席/空 → 空表)。"""
    global _TRAIN_MOD_TMS
    if _TRAIN_MOD_TMS is None:
        d = get_project_root() / 'assets' / 'template' / _TRAIN_MOD_TMPL_SUBDIR
        tms: list[MatLike] = []
        if d.is_dir():
            for p in sorted(d.glob('*.png')):
                img = cv2_utils.read_image(str(p))   # RGB 口径(中文路径兼容)
                if img is None:
                    continue
                tms.append(cv2.resize(img, (_TRAIN_MOD_TM_SIZE,) * 2,
                                      interpolation=cv2.INTER_AREA))
        _TRAIN_MOD_TMS = tms
    return _TRAIN_MOD_TMS


def match_train_mod_icon(card_crop: MatLike) -> bool:
    """商品卡裁片(RGB)→ 列车改件图标族 TM 命中(纯 CV 离线可测)。

    分型判据 = 「图标族任一模板在卡上图标区命中」,与名行文字无关——
    注册表外的改件(未登记成员)同样分对;模板族缺席(目录空)→ False
    (分型关闭,回落 other 不中断)。试用暗化渲染可能压低命中分(未采样),
    误落 other 时名行 OCR 读名不受影响。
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


#: 名字末尾连着重复的档位后缀(「后台强度ⅢⅢ」):同一个档位字符被读了两遍,只留一个。
#: 属性卡的档位是单个罗马数字,整张图识别时偶尔把末尾的档位字符读重。
_ATTR_TIER_DUP = re.compile(r'([ⅠⅡⅢⅣⅤ])\1+$')


def normalize_attr_name(name: str) -> str:
    """OCR 名行文本 → 规范商品名(纯函数):档位后缀「|」等误读修复为「Ⅰ」,重复的档位后缀只留一个。"""
    stripped = _ATTR_TIER_DUP.sub(r'\1', name.strip())
    m = _ATTR_TAIL_FIX.match(stripped)
    return f'{m.group(1)}Ⅰ' if m else stripped


def split_name_cost(entries: list[tuple[str, int]]) -> tuple[str, int | None]:
    """名行 OCR 条目 → ``(规范名, 标价 | None)``(纯函数)。

    ``entries`` = (文本, 中心 x) 列表;按 x 排序后行尾纯数字条目 = 标价
    (开拓力数字渲染在名行右端,货币图标在名字与数字之间,OCR 不产出),
    其余条目拼接 = 名字。无数字条目 → cost None(不猜)。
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
    """开拓商店单张卡面读数(JSON 经 asdict 展开;字段对齐金币商店 ShopCard 差异面)。

    ``slot`` 坐标系 = 商品卡区物理槽位 1-4(左→右,= screen_info「商品卡-N」序号,
    生成期快照);``x`` = 槽卡 rect 中心 x(点击用,坐标新鲜度归调用方)。
    ``item_type``:char = SIFT 命中注册表角色;train_mod = 列车改件卡(图标族
    TM 分型,:func:`match_train_mod_icon`,名字仍来自名行 OCR);other = 其余
    非角色卡(属性加成/刷新钮,身份来自名行 OCR);faction:registry 首阵营 /
    '?'=未识别(非注册角色,与金币商店同语义)。``star`` 恒 None(卡面无星级,
    未建模)。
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

    kind:refresh = 「全部刷新」钮(轮转占位,可在 1-4 任一槽,按名行锚识别)/
    content = 商品卡 / unknown = 应有内容但识别失败(决策一律跳过);槽带态
    槽位常满(买一补一),未观测到空槽形态,不设 empty 态(出现即 unknown 留证)。
    """

    kind: str
    card: TrainShopCard | None


def _slot_name_line_ocr(ctx: SrContext, screen: MatLike, band_rect: Rect) -> list[OcrMatchResult]:
    """槽底名行的 OCR 结果:先识别整张图,再保留落在名行里的结果(不走先裁剪)。

    先裁剪下来的名行小图上,文字识别会把名字和紧挨在右边的价格合成一段
    (如「幸运一击率 15」),拆不出价格;整张图上这两段是分开的。整张图的识别
    结果按帧缓存,同一帧的四个槽共用一次识别。中央展示卡的名行不走这里:
    它的价格常是单个数字「0」,整张图上会漏检,展示卡仍先裁剪再识别。
    """
    return _ocr(ctx, screen, band_rect, crop_first=False)


#: 小窗裁下来后放大的倍数:只含几个字符的小图(单个数字、两三位数),文字识别原尺寸
#: 检不出或者不稳,放大到这个倍数才读得出。
_MAGNIFIED_OCR_SCALE: float = 3.0


def _ocr_magnified(ctx: SrContext, screen: MatLike, rect: Rect) -> list[OcrMatchResult]:
    """把建档的小窗裁下来放大后识别;小窗是空的 → []。

    识别结果的坐标是放大后小图上的,只用文字、不用坐标。入参 screen 是 RGB 通道口径。
    悬浮窗的调试模式开着时,这份结果在调试画面里的框画在放大后的位置上,不在原图位置。
    """
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return []
    big = cv2.resize(crop, None, fx=_MAGNIFIED_OCR_SCALE, fy=_MAGNIFIED_OCR_SCALE,
                     interpolation=cv2.INTER_CUBIC)
    return ctx.ocr_service.ocr_matcher.ocr(big, 0, -1)


def _first_int(results: list[OcrMatchResult]) -> int | None:
    """识别结果里第一条带数字的,取其中第一段数字;都没有 → None。"""
    for r in results:
        m = re.search(r'\d+', r.data or '')
        if m is not None:
            return int(m.group())
    return None


def _read_refresh_cost(ctx: SrContext, screen: MatLike, rect: Rect) -> int | None:
    """刷新钮费用:「读区-刷新费用」小窗裁下来放大后识别,取第一个整数;读不到 → None。"""
    return _first_int(_ocr_magnified(ctx, screen, rect))


def read_trainshop_balance(ctx: SrContext, screen: MatLike) -> int | None:
    """开拓力余额(读区-星穹列车币;框只框数字,不含左边的货币图标)。

    先取整张图识别的结果(和商品名行同一次识别);没读到数字,再把框裁下来放大后识别
    一次——旧模型在整张图上检不出单个「0」,放大后的小图上两种模型都读得出。
    框不含货币图标:图标留在框里时,文字识别会把它读成一个数字,和真余额混在一起。

    读不到/越界(> ``_BALANCE_MAX``)→ None(不猜;软锁态两帧实测同样可读)。
    """
    rect = _area_rect(ctx, A_TS_BALANCE, PIONEER_SHOP_SCREEN_NAME)
    if rect is None:
        return None
    value = _first_int(_ocr(ctx, screen, rect, crop_first=False))
    if value is None:
        value = _first_int(_ocr_magnified(ctx, screen, rect))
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

    刷新钮按名行「全部刷新」锚识别(轮转占位,任意槽位):费用 = 名行条目
    数字提取(「1 力/次」形态);名行无数字且槽 1 时走「读区-刷新费用」小窗
    (只框价格数字,裁下来放大后识别,见 :func:`_read_refresh_cost`)。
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
        ch = get_char(name)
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

    槽带态名行实测恒可读(黑底白字稳),showcase 态 1/2/4 实测全空(仅名行-3
    落展示卡名)——防槽带 OCR 抖动帧(详情锚偶发低命中)误入 showcase。
    area 缺失(建档漂移)→ False(四信号不齐,判 unknown 不猜)。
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
    """面板全量读数 → {mode, shop_cards, refresh_slot, showcase_card}
    (给 agent 看的结果里面板那四个键,已经是能直接转成 JSON 的形状)。

    - mode='slots':shop_cards = 定长 4 槽(下标 0-3 ↔ 物理槽 1-4,刷新钮
      所在槽 kind='refresh');refresh_slot = 刷新钮物理槽号(不在场 None);
      showcase_card=None;
    - mode='showcase':槽带不在场(shop_cards/refresh_slot=None),showcase_card
      = 中央展示卡读数(解锁点击点 cx/cy);
    - mode='unknown':三键 None(四信号不全,不猜)。
    立绘模板经 ``ensure_portrait_templates`` 幂等加载(缺失 → 槽身份只走
    OCR 名行,角色卡降级 item_type=other,不中断)。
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
    # 详情锚 ≤1:showcase 四信号判定(展示卡有名行 + 槽 1 暗带 + 名行 1/2/4
    # 全空),缺一 unknown。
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

    单一消费源 = 刷新 op 守卫定位(轮转占位,点击随槽位)——禁止在 op 内散写
    逐槽扫描。刷新钮费用等完整读数走 :func:`read_trainshop_panel` 的
    shop_cards refresh 槽。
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
    """开拓商店一帧的读数(认一遍的产物)。每一项都是读这一帧时的值;读不到的是空,不伪造。"""

    #: 面板读数,键 ``mode`` / ``shop_cards`` / ``refresh_slot`` / ``showcase_card``
    #: (各键的内容见 :func:`read_trainshop_panel`;已经是能直接转成 JSON 的形状)。
    panel: dict = field(default_factory=dict)
    #: 开拓力余额。
    balance: int | None = None
    #: 帕姆王累计消费进度 (当前, 目标);画面上没有这一块或读不出是 ``None``。
    pam_progress: tuple[int, int] | None = None


def read_trainshop_frame(ctx: SrContext, screen: MatLike) -> TrainShopFrameReading:
    """认一遍:从一张开拓商店截图读出面板、余额、帕姆王进度。

    不点击、不截图、不写状态——对局状态里没有开拓商店的字段,没有东西可写(买卡、全部刷新
    两个动作 op 也不往状态容器里写东西)。
    """
    return TrainShopFrameReading(
        panel=read_trainshop_panel(ctx, screen),
        balance=read_trainshop_balance(ctx, screen),
        pam_progress=read_pam_progress(ctx, screen))
