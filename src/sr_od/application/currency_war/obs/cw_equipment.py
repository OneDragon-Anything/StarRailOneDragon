"""cw_equipment 装备视觉识别(手维护,非生成)。数据模型(Equipment / get_equip)在 CurrencyWarService(_CW,存储 = equipments.json)
(生成器 = skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py,只写 equipments.json、永不覆盖本文件)。
本文件含:装备区逐格分类(read_equips_cached / read_equips / read_equip_count)与穿戴装备 TM 识别(read_equipped_below,
头像下方小图标,读不清报 EQUIP_UNKNOWN);材料带道具与穿着状态骇客改件的模板识别(两族的图标无官方平面图,
模板 = 实机裁片住杂项库 cw_others,不走装备注册表)。
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_observe import cw_log, cw_shot
from sr_od.services.currency_war.currency_war_def import Equipment
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

if TYPE_CHECKING:
    from one_dragon.base.geometry.rectangle import Rect
    from sr_od.context.sr_context import SrContext

# __all__:告知 ruff 这些 re-export 非 unused(F401)
__all__ = ['Equipment', 'load_equip_templates', 'read_equips',
           'read_equip_grid', 'read_equip_count', 'EquipCell', 'EquipGrid', 'EquipHit', 'equip_grid_of',
           'read_equips_cached', 'clear_equip_grid_cache', 'is_advanced_equip',
           'EQUIP_UNKNOWN', 'equip_icon_top_y', 'EquippedLog', 'write_equipped_logs',
           'load_equip_tm_grays', 'read_equipped_below', 'ensure_equip_tm_templates', 'ensure_equip_sift_templates',
           'equip_icon_dir', 'load_equip_icons_by_category',
           'ensure_tool_band_templates', 'ensure_worn_hack_templates', 'read_worn_hack_mods',
           'ensure_below_icon_tmpl', 'merge_below_icon_tmpl']

_EQUIP_SIFT = cv2.SIFT_create()  # type: ignore[attr-defined]  # cv2 stubs 不含 SIFT(实际存在)
_EQUIP_MATCHER = cv2.BFMatcher()
_CW = CurrencyWarService()

# 装备身份以模板匹配为准,不用 VLM:VLM 不懂游戏,装备图标容易误判,别靠 VLM 推断游戏事实。


def _template_name(stem: str) -> str:
    """图标文件名 → 装备名。文件名可以是装备名或它的别名(装备名带符号时用别名当文件名);
    认装备、报读数一律用装备名,所以加载模板时就把键换成装备名;不在装备表里的文件名(测试里故意放的)照原样用。"""
    eq = _CW.get_equip(stem)
    return eq.name if eq is not None else stem


#: 读装备图标时透明处压平的颜色(RGB)= 游戏里装备图标底下的深色。压这个颜色实机装备栏格子才对得上(名字分 0.98-0.99),
#: 压中性灰对不上(0.43-0.96);值取自游戏画面裁下来的简易装备图标。
_EQUIP_ICON_BACKGROUND: tuple[int, int, int] = (26, 23, 43)


def read_equip_icon(path: Path) -> MatLike | None:
    """读一张装备图标 → RGB,原尺寸不缩放;读不出 → None。
    透明处压平在 ``_EQUIP_ICON_BACKGROUND`` 上(直接丢透明通道露出的是文件里存的底色,和实机格子对不上)。
    """
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    if img.shape[2] == 4:
        if img[:, :, 3].min() == 255:
            img = img[:, :, :3]
        else:
            a = img[:, :, 3:4].astype(np.float32) / 255.0
            back = np.array(_EQUIP_ICON_BACKGROUND[::-1], np.float32)
            img = (img[:, :, :3].astype(np.float32) * a + back * (1 - a)).round().astype(np.uint8)
    return cv2.cvtColor(img[:, :, :3], cv2.COLOR_BGR2RGB)


def load_equip_templates(equip_dir: Path) -> dict[str, tuple[MatLike, tuple, np.ndarray]]:
    """加载装备模板库(``<名>.png`` → SIFT 关键点/描述子):读图(见 ``read_equip_icon``)→ gray → SIFT。
    返回 ``{name: (gray, keypoints, descriptors)}``(同 ``load_avatar_templates`` 结构);``name`` 是装备名(文件名是别名时已换成装备名,见 ``_template_name``)。
    """
    templates: dict[str, tuple[MatLike, tuple, np.ndarray]] = {}
    for png in sorted(equip_dir.glob('*.png')):
        img = read_equip_icon(png)
        if img is None:
            continue
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        kp, desc = _EQUIP_SIFT.detectAndCompute(gray, None)
        if desc is not None and len(kp) >= 4:
            templates[_template_name(png.stem)] = (gray, kp, desc)
    return templates


def equip_icon_dir() -> Path:
    """装备图标库目录(``assets/template/cw_equip``):一张 ``<模板名>.png`` 对一条装备,或共用这一张的几条
    (哪几条共用见注册表 ``template``);原图、原尺寸入库。装备的图标只住这一处,别处不另存一份;
    共用一张图的几条,认出这张图后再按角标分是哪一条(``_resolve_shared_template``)。
    """
    return get_project_root() / 'assets' / 'template' / 'cw_equip'


# ===== 装备区固定网格 =====
# 每格 = (行, 列, 格心 x, 格心 y),格心为 1080p 绝对坐标、事前标定成常量(格距与行距都是 75),读取只选一套、不推算位置。
# 行 0 = 材料带(三列),行 1-6 = 其下装备行(两列);右上「装备追踪中」标签在场时整栏下移 24(两套网格只差上下位置)。
EquipSlots = tuple[tuple[int, int, int, int], ...]
#: 一套网格 = (材料带的格子, 装备区的格子),两段都按栏内填充顺序排好。
EquipGrid = tuple[EquipSlots, EquipSlots]
#: 原位网格(右上没有「装备追踪中」标签)。填充顺序:材料带右→左;装备区右列自上而下、再左列自上而下
#: (栏内无空洞,读时每段遇首空即停)。
_EQUIP_GRID_NORMAL: EquipGrid = (
    ((0, 2, 1843, 160), (0, 1, 1768, 160), (0, 0, 1693, 160)),
    ((1, 2, 1843, 247), (2, 2, 1843, 322), (3, 2, 1843, 397),
     (4, 2, 1843, 472), (5, 2, 1843, 547), (6, 2, 1843, 622),
     (1, 1, 1768, 247), (2, 1, 1768, 322), (3, 1, 1768, 397),
     (4, 1, 1768, 472), (5, 1, 1768, 547), (6, 1, 1768, 622)),
)
#: 下移网格(右上「装备追踪中」标签在场):格心 y 各加 24。
_EQUIP_GRID_TRACKING: EquipGrid = (
    ((0, 2, 1843, 184), (0, 1, 1768, 184), (0, 0, 1693, 184)),
    ((1, 2, 1843, 271), (2, 2, 1843, 346), (3, 2, 1843, 421),
     (4, 2, 1843, 496), (5, 2, 1843, 571), (6, 2, 1843, 646),
     (1, 1, 1768, 271), (2, 1, 1768, 346), (3, 1, 1768, 421),
     (4, 1, 1768, 496), (5, 1, 1768, 571), (6, 1, 1768, 646)),
)
#: 「装备追踪中」标签的建档 OCR 区域:标签后头像个数不同、文字横向位置跟着变,区域按头像 0-5 个的范围建。
_EQUIP_TRACKING_SCREEN: str = '货币战争-备战'
_EQUIP_TRACKING_AREA: str = '标识-装备追踪中'
_EQUIP_PATCH: int = 56                                 # 逐格裁片半宽(TM 搜索窗;容纳 ±~20px 格心抖动)
#: 尺度基准宽 98:模板按原尺寸入库、宽度不统一,缩放按每张模板自己的宽度折算(宽 128 的乘 98/128)。
_EQUIP_TM_BASE_WIDTH: float = 98.0
# TM 尺度档:icon 实际 ~70px / 基准宽 98px → 基准 ~0.71;快档覆盖常规,慢档兜异常渲染
_EQUIP_SCALES_FAST: tuple[float, ...] = (0.66, 0.70, 0.74)
_EQUIP_SCALES_FULL: tuple[float, ...] = tuple(round(0.60 + 0.02 * i, 2) for i in range(10))
# 占用阈值:28 帧真值实测占用格最低 0.659 / 空格最高 0.584,0.62 取中留双向余量
_EQUIP_OCC_THR: float = 0.62


# ===== 材料带道具(道具注册表类别「消耗品」;工具不是装备,不进装备注册表与图标库)=====
# 模板住杂项库 cw_others(实机裁片:图标上半部、横向取满八边形框、不含数量数字/∞ 符号;
# 宽度必须落在 59-76 像素——逐格匹配的尺度档按基准宽 98 折算,窄过 59 的裁片在哪个档都放不到原大)。
_MISC_TMPL_DIR: str = 'cw_others'
#: 材料带道具模板:模板 id(cw_others 下的子目录名)→ 道具注册表里的规范名。特权赋予卡、好运令牌
#: 还没有实机帧,见到了再补。标定(probes/p26 全量扫描,追踪目录 127 帧 + 测试仓 75 样本共 606 格):
#: 真命中 0.717-0.973(冶金炉最低 0.717 那格被合成预览压着,干净画面最低 0.835)、没过线的格最高 0.579,
#: 对占用线 0.62 双向余量 ≥0.041;各模板在同一格的次高分最高 0.514。换了模板必须重做标定。
_TOOL_BAND_TMPL: dict[str, str] = {
    'tool_projector': '员工投影仪',
    'tool_furnace': '冶金炉',
    'tool_wrench': '拆装扳手',
    'tool_precision_wrench': '精密拆装扳手',
}

#: 投影仪两种只有一张模板(员工投影仪的):认出以后按颜色定名,色温不低于门槛的是完美投影仪。
#: 标定(p26,取样窗内 R−B 均值):蓝框(员工投影仪)−147.7..−131.8,金框(完美投影仪)129.9..145.8;
#: 门槛 40 离金框侧 90、离蓝框侧(取 −40)92;发白闪一下、被详情面板压暗的两格 −12.1..−8.5,
#: 按员工投影仪报,下一帧自己纠正。
_PROJECTOR_TMPL_NAME: str = '员工投影仪'
_PROJECTOR_GOLD_NAME: str = '完美投影仪'
_BAND_TINT_GOLD: float = 40.0
#: 色温取样窗 = 相对材料带格名义格心的 (x1, y1, x2, y2),不含右、下;全息圆圈那一块。
_BAND_TINT_RECT: tuple[int, int, int, int] = (-31, -29, 3, -7)


#: 装备区一件的读数 ``(名字, 格心坐标, 分数, 角标, 候选)``(:func:`read_equips` / :func:`read_equips_cached` 的返回元素)。
#: 分数 = 模板匹配响应乘 100 取整;角标 = 图标右下角认出的角标名;候选 = 共用同一张图分不出是哪条时可能是哪几条。
#: 材料带与旧路径(``_read_equips_sift``)不认角标也不选名字:角标恒空字符串、候选恒空元组。
EquipHit = tuple[str, tuple[int, int], int, str, tuple[str, ...]]


@dataclass
class EquipCell:
    """装备区一格的识别结果(15 槽全量返回;占用/空两态)。
    坐标系:``row`` = 物理行,0 = row1 材料堆叠带(带数量数字),1-6 = 其下装备行(自上而下);
    ``col`` = 物理列 0-2(左→右),row1 合法列 0/1/2,装备行合法列 1/2(左列无格);
    ``cx/cy`` = 格心 1080p 绝对坐标(TM 峰心,非名义格点),给 agent 的读数用它;
    ``grid_cx/grid_cy`` = 网格常量给这一格定的名义格心(1080p,未加模板匹配位移),
    对局状态的逐格伴随读数(owned_equip_cells)用它当坐标。
    前置契约:输入必须是干净备战画面(调用方经建档画面判定保证);读数链不做画面状态判断,遮挡帧不进本管线。
    """
    row: int
    col: int
    cx: int
    cy: int
    #: 占用 = 模板规范名;空 = None;认不出名字只认出角标 = ``EQUIP_UNKNOWN``(score 是不到占用线的最高响应,没有参考价值)。
    name: str | None
    score: float          # TM 最高响应(TM_CCOEFF_NORMED);占用判定阈 = _EQUIP_OCC_THR
    count: str | None = None  # row1 堆叠数量('1'-'5'/'∞');仅 read_equip_count 填充
    #: 图标右下角认出的角标名(``_EQUIP_CORNER_BADGES`` 的键);没认出 = 空字符串;材料带不认,恒空字符串。
    badge: str = ''
    #: 共用一张图、按角标分不出是哪条时(name = ``EQUIP_UNKNOWN``):可能是哪几条,按名字排序;
    #: 分得出或不共用图 = 空元组;材料带恒空元组。
    may_be: tuple[str, ...] = ()
    #: 1 基槽位号(按栏内填充顺序:1..3 材料带右→左,4..15 装备区右列上→下再左列上→下;0 表示未填)。
    slot: int = 0
    #: 网格常量的名义格心(1080p,见类说明);0 = 未填。
    grid_cx: int = 0
    grid_cy: int = 0


def _scaled_template_cache(templates: dict) -> dict[float, list[tuple[str, np.ndarray]]]:
    """模板多尺度预缩放缓存(键 = templates dict 身份;持强引用保 id 稳定,~8MB)。"""
    cached = _SCALED_CACHE.get(id(templates))
    if cached is not None:
        return cached[1]
    names = sorted(templates)
    scaled: dict[float, list[tuple[str, np.ndarray]]] = {}
    for s in _EQUIP_SCALES_FULL:
        lst = []
        for n in names:
            g = templates[n][0] if isinstance(templates[n], tuple) else templates[n]
            k = _EQUIP_TM_BASE_WIDTH / g.shape[1]   # 尺度按基准宽标定,按这张模板的实际宽度折算
            nw = max(8, int(round(g.shape[1] * s * k)))
            nh = max(8, int(round(g.shape[0] * s * k)))
            lst.append((n, cv2.resize(g, (nw, nh), interpolation=cv2.INTER_AREA)))
        scaled[s] = lst
    _SCALED_CACHE[id(templates)] = (templates, scaled)  # 强引用 templates 防 id 复用
    return scaled


_SCALED_CACHE: dict[int, tuple] = {}


def _gray_crop(screen: MatLike, cx: int, cy: int) -> np.ndarray:
    """格心 ±``_EQUIP_PATCH`` 裁片 → 灰度(sr_od screen 为 RGB)。"""
    h, w = screen.shape[:2]
    x1, y1 = max(0, cx - _EQUIP_PATCH), max(0, cy - _EQUIP_PATCH)
    x2, y2 = min(w, cx + _EQUIP_PATCH), min(h, cy + _EQUIP_PATCH)
    return cv2.cvtColor(screen[y1:y2, x1:x2], cv2.COLOR_RGB2GRAY)


def _classify_cell(crop: np.ndarray, scaled: dict[float, list[tuple[str, np.ndarray]]],
                   scales: tuple[float, ...]) -> tuple[str | None, float, int, int]:
    """单格 TM 全库分类 → ``(name, score, 命中中心相对格心偏移 dx, dy)``;全库低于阈 → name=None。"""
    best: tuple[str | None, float, int, int] = (None, -1.0, 0, 0)
    for s in scales:
        for n, tg in scaled[s]:
            th, tw = tg.shape
            if th >= crop.shape[0] or tw >= crop.shape[1]:
                continue
            r = cv2.matchTemplate(crop, tg, cv2.TM_CCOEFF_NORMED)
            _, mx, _, mloc = cv2.minMaxLoc(r)
            if mx > best[1]:
                best = (n, float(mx), mloc[0] + tw // 2 - crop.shape[1] // 2,
                        mloc[1] + th // 2 - crop.shape[0] // 2)
    return best


def _best_of_others(crop: np.ndarray, scaled: dict[float, list[tuple[str, np.ndarray]]],
                    name: str | None) -> float:
    """同一块裁片里,除 ``name`` 以外的模板在全部尺度上的最高分(第二名)。"""
    best = -1.0
    for pool in scaled.values():
        for n, tg in pool:
            if n == name:
                continue
            th, tw = tg.shape
            if th >= crop.shape[0] or tw >= crop.shape[1]:
                continue
            r = cv2.matchTemplate(crop, tg, cv2.TM_CCOEFF_NORMED)
            best = max(best, float(r.max()))
    return best


# ===== 装备栏图标右下角的角标 =====
# 这里只认角标、报角标名;角标对应哪个基础名称记在基础名称名录(_CW.equip_basic_names 的 EquipBasicName.badge),
# 不在这里写「带某角标 = 能穿 / 是哪个类别」。角标压住图标会拉低认名分数,认出角标的格子先盖掉角标再认名字。
_EQUIP_CORNER_DIR: Path = Path('assets') / 'template' / 'cw_equip_corner'
#: 键 = 报出去的角标名(基础名称名录按它对上),值 = 角标图文件名;每种都有实机样本。
#: 三瓣形和官方攻略广场上全部羁绊图标比过形状、哪个都不像:它是列车改件的记号,不是羁绊图标。
#: 黄金大饭店的角标图(文件「未实证角标-3」)还没有实机样本,没收录。
_EQUIP_CORNER_BADGES: dict[str, str] = {
    '欢愉': '阿哈.png',
    '星核猎手': '星核猎手.png',
    '三瓣形': '三瓣形.png',
    '月牙': '月牙.png',
    '白勾': '白勾.png',
}
#: 选名专用角标:不在第一遍找角标的范围里,只在认出名字后、共用图的几条之间分是哪条时才找
#: (白勾形状只是一条折线,每格都找误认面大);角标和类别的对应在基础名称名录,不在这里。
_EQUIP_SELECTOR_BADGES: frozenset[str] = frozenset({'白勾'})
#: 试的角标宽度(像素)。实机量到的角标宽 19–25 像素,两头各多试几像素。
_EQUIP_CORNER_WIDTHS: tuple[int, ...] = tuple(range(16, 30))
#: 白勾在角色卡片下小图标(约 34px)上试的宽度:实机量到勾宽 12,两头各多试几像素。
_EQUIP_CHECK_WIDTHS: tuple[int, ...] = tuple(range(8, 19))
_EQUIP_CORNER_WHITE: int = 190
#: 认出角标的最低分(归一化相关):实机备战画面普查带角标格子最低 0.79、别的格子最高 0.56,0.75 取在两堆中间
#: (回归样本见 sr-od-test ``test_cw_equipment.py`` 的 ``_BAR_EXPECT``)。
_EQUIP_CORNER_MIN: float = 0.75
#: 白勾认出的最低分(归一化相关),和别的角标分开定:白勾贴在装备上被底图亮处挤着,带它的格子最低 0.752,
#: 没白勾的格子最高 0.624;0.65 取在两堆中间(回归样本见 sr-od-test ``test_cw_equipment.py``)。
_EQUIP_CHECK_MIN: float = 0.65
#: 找角标的范围,相对给定中心的 ``(左, 上, 右, 下)``,右、下不含(和切片写法一致)。
#: 右、下放到 +48 / +54:网格格心比图标真实中心偏上 1-10 像素(越靠下的行偏得多),最下行角标下沿到 +54 才落得进来;
#: 左、上与右、下的余量都够不着邻格角标(下一行在 75 像素以外,左邻格的角标在它自己的右下角)。
_EQUIP_CORNER_ROI: tuple[int, int, int, int] = (-4, -4, 48, 54)
#: 盖角标时涂的颜色(灰度,= 装备栏格子的底色)和框外再放宽的像素数。
_EQUIP_CORNER_FILL: int = 22
_EQUIP_CORNER_COVER_PAD: int = 2
#: 靠角标认名字的最低领先分(比第二名高多少):实机靠角标认出的真名领先 0.38,模板库没有的装备盖掉角标后碰上的名字
#: 领先都不到 0.07;0.20 取在两堆中间。
_EQUIP_BADGE_NAME_LEAD: float = 0.20
#: 角标形状模板的缓存,每个宽度档一份(键 = 宽度档)。
_CORNER_BADGE_SHAPES: dict[tuple[int, ...], dict[str, list[tuple[int, np.ndarray]]]] = {}


def _corner_badge_shapes(widths: tuple[int, ...] = _EQUIP_CORNER_WIDTHS) -> dict[str, list[tuple[int, np.ndarray]]]:
    """各种角标在给定宽度档上的形状模板 ``{角标名: [(宽度, 0 到 1 的浮点形状图), ...]}``;第一次用时加载、以后复用(每个宽度档各缓存一份)。
    角标图缺失或读不出透明通道 → 这一种不认(不在返回字典里);重复加载结果相同,多线程同时调也无害。
    """
    cached = _CORNER_BADGE_SHAPES.get(widths)
    if cached is not None:
        return cached
    out: dict[str, list[tuple[int, np.ndarray]]] = {}
    for owner, filename in _EQUIP_CORNER_BADGES.items():
        path = get_project_root() / _EQUIP_CORNER_DIR / filename
        img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED) if path.is_file() else None
        shapes: list[tuple[int, np.ndarray]] = []
        if img is not None and img.ndim == 3 and img.shape[2] == 4:
            alpha = img[..., 3].astype(np.float32)
            ys, xs = np.nonzero(alpha >= 128)
            if len(xs) > 0:
                shape = alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1] / 255.0
                sh, sw = shape.shape
                for w in widths:
                    h = max(1, int(round(sh * w / sw)))
                    shapes.append((w, cv2.resize(shape, (w, h), interpolation=cv2.INTER_AREA)))
        if shapes:
            out[owner] = shapes
    _CORNER_BADGE_SHAPES[widths] = out
    return out


def _badge_min(badge: str) -> float:
    """一种角标的过线分数:选名专用的角标用 ``_EQUIP_CHECK_MIN``,其余用 ``_EQUIP_CORNER_MIN``。"""
    return _EQUIP_CHECK_MIN if badge in _EQUIP_SELECTOR_BADGES else _EQUIP_CORNER_MIN


def _find_badges_in(screen: MatLike, cx: int, cy: int, roi: tuple[int, int, int, int], widths: tuple[int, ...],
                    names: tuple[str, ...]) -> list[tuple[str, float, tuple[int, int, int, int]]]:
    """在图标的一角找几种角标,返回过了线的 ``[(角标名, 分数, 框), ...]``,分数高的在前;一种都没有 → 空列表。
    ``roi`` = 相对图标中心的 ``(左, 上, 右, 下)``,右、下不含;``widths`` 要和 ``roi`` 所在位置配套
    (装备栏格子用 ``_EQUIP_CORNER_WIDTHS``,角色卡片下小图标用 ``_EQUIP_CHECK_WIDTHS``)。框含端点、全图坐标。
    """
    shapes_by = _corner_badge_shapes(widths)
    h, w = screen.shape[:2]
    left, top, right, bottom = roi
    x1, y1 = max(0, cx + left), max(0, cy + top)
    x2, y2 = min(w, cx + right), min(h, cy + bottom)
    crop = screen[y1:y2, x1:x2]
    if crop.size == 0:
        return []
    white = (crop.min(axis=2) >= _EQUIP_CORNER_WHITE).astype(np.float32)
    found: list[tuple[str, float, tuple[int, int, int, int]]] = []
    for owner in names:
        best: tuple[float, tuple[int, int, int, int]] = (-1.0, (0, 0, 0, 0))
        for _w, shape in shapes_by.get(owner, ()):
            th, tw = shape.shape
            if th >= white.shape[0] or tw >= white.shape[1]:
                continue
            r = cv2.matchTemplate(white, shape, cv2.TM_CCOEFF_NORMED)
            r = np.where(np.isfinite(r), r, -1.0)
            iy, ix = np.unravel_index(int(r.argmax()), r.shape)
            if float(r[iy, ix]) > best[0]:
                best = (float(r[iy, ix]),
                        (x1 + int(ix), y1 + int(iy), x1 + int(ix) + tw - 1, y1 + int(iy) + th - 1))
        if best[0] >= _badge_min(owner):
            found.append((owner, best[0], best[1]))
    found.sort(key=lambda f: -f[1])
    return found


def _find_corner_badge(screen: MatLike, cx: int, cy: int) -> tuple[str, tuple[int, int, int, int]] | None:
    """装备栏一格的图标右下角有没有认得的角标(选名专用角标不在这里找,见 ``_EQUIP_SELECTOR_BADGES``)。
    有 → ``(角标名, 角标的框 (x1, y1, x2, y2))``,框含端点、全图坐标;没有 → None。
    """
    names = tuple(owner for owner in _EQUIP_CORNER_BADGES if owner not in _EQUIP_SELECTOR_BADGES)
    found = _find_badges_in(screen, cx, cy, _EQUIP_CORNER_ROI, _EQUIP_CORNER_WIDTHS, names)
    return (found[0][0], found[0][2]) if found else None


#: 同模板分组 ``{装备名: (同组的全部装备名, ...)}``,按名字排序;第一次用的时候从注册表算,以后复用(注册表在运行中不变)。
_TEMPLATE_PEERS: dict[str, tuple[str, ...]] | None = None


def _template_peers(name: str) -> tuple[str, ...]:
    """和这件装备用同一个模板的全部装备名(含自己),按名字排序。

    从注册表每条的 ``template`` 算。只被一条装备用的模板 → 只有它自己;模板为空的条目不参与分组,同样只有它自己。
    """
    global _TEMPLATE_PEERS
    if _TEMPLATE_PEERS is None:
        by_template: dict[str, list[str]] = {}
        for equip in _CW.equipments.values():
            if equip.template:
                by_template.setdefault(equip.template, []).append(equip.name)
        _TEMPLATE_PEERS = {n: tuple(sorted(names)) for names in by_template.values() for n in names}
    return _TEMPLATE_PEERS.get(name, (name,))


#: 角色卡片下找角标的范围,相对图标中心的 ``(左, 上, 右, 下)``,右、下不含;图标约 34px,实机勾在中心横向 +2..+13、纵向 +3..+13。
_EQUIP_WORN_CORNER_ROI: tuple[int, int, int, int] = (-4, -4, 22, 22)


def _check_visible(screen: MatLike, cx: int, cy: int, roi: tuple[int, int, int, int],
                   blocked_boxes: tuple[tuple[int, int, int, int], ...]) -> bool:
    """图标的一角看得清不清:窗口整个落在画面里,并且「角标可能落在的那一块」没被 ``blocked_boxes`` 压住。
    那一块 = 窗口里横向从中心起、纵向从中心下方 2 像素起到窗口右下角。不拿整个窗口比:数量数字贴在图标左下角,
    窗口左缘离中心仅 4 像素,图标位置稍偏就把好格子判成看不清;两位数、∞ 的数字框宽得多,才压得到那一块。
    """
    h, w = screen.shape[:2]
    if cx + roi[0] < 0 or cy + roi[1] < 0 or cx + roi[2] > w or cy + roi[3] > h:
        return False
    bx1, by1, bx2, by2 = cx, cy + 2, cx + roi[2], cy + roi[3]
    for x1, y1, x2, y2 in blocked_boxes:
        if x1 < bx2 and bx1 < x2 + 1 and y1 < by2 and by1 < y2 + 1:
            return False
    return True


def _resolve_shared_template(screen: MatLike, cx: int, cy: int, roi: tuple[int, int, int, int],
                             widths: tuple[int, ...], name: str,
                             blocked_boxes: tuple[tuple[int, int, int, int], ...] = (),
                             ) -> tuple[str, str, bool]:
    """一件装备和别的装备共用同一个模板时,按图标角上的角标定这一格是哪一条;只在 ``_template_peers(name)`` 多于一个时调用。
    同组各条的类别角标从基础名称名录读,这里不写「带某个角标 = 是哪个类别」;看不清就不找(压上来的白色部分可能凑出角标样子)。
    返回 ``(装备名, 角标名, 定没定)``:认出同组某条的角标 → 那一条;一种都没认出 → 类别不带角标的那条;认出不止一种、或组里没有不带角标的条 → ``(EQUIP_UNKNOWN, '', False)``。
    """
    badge_owner: dict[str, str] = {}
    base = ''
    for peer in _template_peers(name):
        equip = _CW.equipments.get(peer)
        basic_name = _CW.equip_basic_names.get(equip.category) if equip is not None else None
        if basic_name is None:
            continue
        if basic_name.badge and basic_name.badge in _EQUIP_CORNER_BADGES:
            badge_owner.setdefault(basic_name.badge, peer)
        elif not basic_name.badge:
            base = peer
    if not base or not _check_visible(screen, cx, cy, roi, blocked_boxes):
        return EQUIP_UNKNOWN, '', False
    found = _find_badges_in(screen, cx, cy, roi, widths, tuple(badge_owner))
    if len(found) > 1:
        return EQUIP_UNKNOWN, '', False
    if found:
        return badge_owner[found[0][0]], found[0][0], True
    return base, '', True


def _cover_corner_badge(screen: MatLike, crop: np.ndarray, box: tuple[int, int, int, int],
                        cx: int, cy: int) -> None:
    """把角标在格子的灰度裁片上涂成格子底色(原地改 ``crop``),后面认名字时不受角标影响。
    ``screen`` 只用来取画面大小(裁片靠画面边缘被截时,左上角按截过的算);``box`` = 角标的框(全图坐标,含端点)。
    """
    h, w = screen.shape[:2]
    ox, oy = max(0, cx - _EQUIP_PATCH), max(0, cy - _EQUIP_PATCH)
    pad = _EQUIP_CORNER_COVER_PAD
    x1, y1 = max(0, box[0] - pad - ox), max(0, box[1] - pad - oy)
    x2, y2 = min(w - ox, box[2] + pad - ox), min(h - oy, box[3] + pad - oy)
    crop[y1:y2 + 1, x1:x2 + 1] = _EQUIP_CORNER_FILL


def _classify_grid(screen: MatLike, scaled: dict[float, list[tuple[str, np.ndarray]]],
                   grid: EquipGrid, tool_scaled: dict[float, list[tuple[str, np.ndarray]]] | None = None,
                   ) -> list[EquipCell]:
    """按网格逐格分类,两段各自遇首空即停(填充顺序与剪枝理由见 ``_EQUIP_GRID_NORMAL``);
    材料带只匹配道具模板池 ``tool_scaled``(None = 没有道具模板,材料带读成空),装备行只匹配装备模板,两个池互不混。
    认出「员工投影仪」且分数过占用线的材料带格,按色温定名:偏金的是「完美投影仪」(取样窗按名义格心,不跟匹配位移)。
    装备行每格认角标:认出的盖掉角标再认名字、记 ``badge``;认不出名字但认出角标 = 格里有装备,记 ``EQUIP_UNKNOWN``、接着往后读(不然后面的格子都读不到)。
    靠角标认名字要领先 ``_EQUIP_BADGE_NAME_LEAD``,不然同样记 ``EQUIP_UNKNOWN``;共用一张图的再按角标分是哪条,分不出记 ``EQUIP_UNKNOWN``、``may_be`` 放同组全部名字。
    """
    if tool_scaled is None:
        # 空池:第一格就判空、遇首空即停,材料带读成空,和不带道具模板时一样。
        tool_scaled = {s: [] for s in scaled}
    cells: list[EquipCell] = []

    def _classify(crop: np.ndarray, pool: dict) -> tuple[str | None, float, int, int]:
        """一格分类:快档不过占用线时全尺度再扫一遍,取两者较高的。"""
        name, score, dx, dy = _classify_cell(crop, pool, _EQUIP_SCALES_FAST)
        if score < _EQUIP_OCC_THR:
            name2, score2, dx2, dy2 = _classify_cell(crop, pool, _EQUIP_SCALES_FULL)
            if score2 > score:
                name, score, dx, dy = name2, score2, dx2, dy2
        return name, score, dx, dy

    def _scan(slots: EquipSlots, pool: dict, start_slot: int) -> None:
        """一段填充序扫描:遇首空停(本段后续格不扫,另段不受影响)。"""
        for offset, (row, col, cx, cy) in enumerate(slots):
            crop = _gray_crop(screen, cx, cy)
            name, score, dx, dy = _classify(crop, pool)
            # 名字自己的分数过没过占用线(没靠角标)。
            by_name = score >= _EQUIP_OCC_THR
            if (row == 0 and name == _PROJECTOR_TMPL_NAME and by_name
                    and _band_tint(screen, cx, cy) >= _BAND_TINT_GOLD):
                name = _PROJECTOR_GOLD_NAME
            badge = ''
            if row > 0:
                # 没过占用线的格子也找角标:角标可能把分数压到占用线以下,盖掉后才认得出这一格有装备。
                # 这种格子的名字分数与位移都不可信(能偏出去几十像素),按网格给的格心找角标。
                ax, ay = (cx + dx, cy + dy) if by_name else (cx, cy)
                found = _find_corner_badge(screen, ax, ay)
                if found is not None:
                    badge, box = found
                    _cover_corner_badge(screen, crop, box, cx, cy)
                    covered = _classify(crop, pool)
                    if covered[1] > score:
                        name, score, dx, dy = covered
            if not by_name:
                # 靠角标才知道有东西的格子:盖掉角标后名字要领先第二名 ``_EQUIP_BADGE_NAME_LEAD`` 才算认出,不然报 EQUIP_UNKNOWN
                # (报错名字会让对局状态里多出一件没有的装备,比读不出名字更糟)。
                if not badge:
                    break  # 填充序首空 → 其后必空,剪枝
                if score < _EQUIP_OCC_THR or score - _best_of_others(crop, pool, name) < _EQUIP_BADGE_NAME_LEAD:
                    # 模板库里没有它。名字分数不可信,位移也不可信:格心按网格给的算。
                    name, dx, dy = EQUIP_UNKNOWN, 0, 0
            may_be: tuple[str, ...] = ()
            if name != EQUIP_UNKNOWN and len(_template_peers(name)) > 1:
                # 这件和别的装备共用一张图(认出的名字只是其中一条):按图标右下角的角标分是哪条;中心用认出名字时的图标中心(格心加名字位移)。
                peers = _template_peers(name)
                resolved, sel_badge, decided = _resolve_shared_template(
                    screen, cx + dx, cy + dy, _EQUIP_CORNER_ROI, _EQUIP_CORNER_WIDTHS, name)
                if decided:
                    name = resolved
                    badge = sel_badge or badge
                else:
                    name, may_be = EQUIP_UNKNOWN, peers
            cells.append(EquipCell(
                row=row, col=col,
                cx=cx + dx, cy=cy + dy,
                name=name, score=float(score),
                badge=badge, may_be=may_be,
                slot=start_slot + offset,
                grid_cx=cx, grid_cy=cy,
            ))

    tool_slots, equip_slots = grid
    _scan(tool_slots, tool_scaled, 1)
    _scan(equip_slots, scaled, 4)
    return cells


def _band_tint(screen: MatLike, cx: int, cy: int) -> float:
    """材料带一格图标左上那块的红蓝差均值(通道口径:输入是 RGB 画面;传 BGR 进来正负号会反过来)。
    ``cx`` / ``cy`` = 这一格的名义格心,取样窗见 ``_BAND_TINT_RECT``。"""
    h, w = screen.shape[:2]
    x1, y1, x2, y2 = _BAND_TINT_RECT
    px1, py1 = max(0, cx + x1), max(0, cy + y1)
    px2, py2 = min(w, cx + x2), min(h, cy + y2)
    if px2 <= px1 or py2 <= py1:
        return 0.0
    patch = screen[py1:py2, px1:px2].astype(np.int16)
    return float((patch[..., 0] - patch[..., 2]).mean())


def _registry_category(name: str) -> str:
    """模板名 → 注册表 category(未登记 = 空串)。"""
    eq = _CW.get_equip(name)
    return eq.category if eq is not None else ''


#: 「进阶」= 进阶装备 + 由进阶升级成的特权装备(卡面原文「使进阶装备变为对应的特权装备」「2 件相同进阶装备合成为对应的特权装备」);
#: 简易装备、星徽、改件、宝钻都不算。
_ADVANCED_CATEGORIES: frozenset[str] = frozenset({'进阶装备', '特权装备'})


def is_advanced_equip(equip: Equipment | None) -> bool:
    """这件装备算不算进阶:类别是进阶装备或特权装备。名字没登记(传 None)不算。"""
    return equip is not None and equip.category in _ADVANCED_CATEGORIES


def read_equip_grid(screen: MatLike,
                    templates: dict[str, tuple[MatLike, tuple, np.ndarray]],
                    grid: EquipGrid,
                    tool_templates: dict[str, MatLike] | None = None) -> list[EquipCell]:
    """装备区逐格分类:按给定网格逐格 TM 全库 → 占用格集(各段至首空格,填充序见 ``_EQUIP_GRID_NORMAL``);纯读,可进认一遍 / op。
    ``tool_templates`` = 材料带道具模板 ``{道具名: 灰度图}``(None = 不带,材料带读成空);它只进材料带,
    永远不进装备行的匹配池。前置契约:输入必须是干净备战画面(无面板/浮窗遮挡),由调用方经建档画面判定保证;读数链内不做画面状态判断。
    网格由调用方按「装备追踪中」标签选好传入,本函数只按给定网格读、不推算位置;装备栏全空返回空列表。
    """
    scaled = _scaled_template_cache(templates)
    tool_scaled = None if tool_templates is None else _scaled_template_cache(tool_templates)
    return _classify_grid(screen, scaled, grid, tool_scaled)


def equip_grid_of(ctx: SrContext, screen: MatLike) -> EquipGrid:
    """按右上角有没有「装备追踪中」标签选装备区网格:有 → 下移网格;没有 → 原位网格。
    标签文字走全图 OCR 后按建档区域过滤(先紧裁会让文字检测器漏字);建档区域没配置时按「没有标签」处理。
    """
    found = screen_utils.find_area(ctx, screen, _EQUIP_TRACKING_SCREEN, _EQUIP_TRACKING_AREA,
                                   crop_first=False)
    return _EQUIP_GRID_TRACKING if found == FindAreaResultEnum.TRUE else _EQUIP_GRID_NORMAL


def _hits(cells: list[EquipCell]) -> list[EquipHit]:
    """占用格 → ``[(名字, 格心坐标, 分数, 角标, 候选)]``(:class:`EquipHit`),按置信降序。"""
    hits = [(c.name, (c.cx, c.cy), int(round(c.score * 100)), c.badge, c.may_be)
            for c in cells if c.name is not None]
    hits.sort(key=lambda h: -h[2])
    return hits


#: 装备区读数缓存:同一次读屏里认标签和逐格分类读的可能是同一张图,各做一次就够;
#: 键 = (帧内容指纹, 模板指纹),值 = 占用格列表(只存结果不存帧),超上限最旧先淘汰。
_EQUIP_GRID_CACHE: OrderedDict[tuple[str, str], list[EquipCell]] = OrderedDict()
_EQUIP_GRID_CACHE_MAX: int = 4
_EQUIP_GRID_CACHE_LOCK: threading.Lock = threading.Lock()


def clear_equip_grid_cache() -> None:
    """清空装备区读数缓存(测试之间隔离用;生产路径不调)。"""
    with _EQUIP_GRID_CACHE_LOCK:
        _EQUIP_GRID_CACHE.clear()


def _templates_fingerprint(templates: dict[str, tuple[MatLike, tuple, np.ndarray]]) -> str:
    """模板的指纹:名字和每块模板灰度图的内容,按名字排序后一起算。只认名字不够——重裁模板不换名字时,
    内容变了,按旧模板读出来的结果不能再用。"""
    h = hashlib.md5()
    for name in sorted(templates):
        gray = templates[name][0] if isinstance(templates[name], tuple) else templates[name]
        h.update(name.encode('utf-8'))
        h.update(np.ascontiguousarray(gray).tobytes())
    return h.hexdigest()


def read_equip_cells_cached(ctx: SrContext, screen: MatLike,
                            templates: dict[str, tuple[MatLike, tuple, np.ndarray]],
                            tool_templates: dict[str, MatLike] | None = None,
                            ) -> list[EquipCell]:
    """装备区占用格 ``list[EquipCell]``(按填充序,每格带 1 基 ``slot`` 1..15;同一张图+同一份模板只读一次)。
    ``tool_templates`` 同 :func:`read_equip_grid`;读数缓存键带它的指纹——同一张图不带道具模板读过的结果,
    不能被带着道具模板的调用拿去用。"""
    key = (hashlib.md5(np.ascontiguousarray(screen).tobytes()).hexdigest(),
           _templates_fingerprint(templates),
           '' if tool_templates is None else _templates_fingerprint(tool_templates))
    with _EQUIP_GRID_CACHE_LOCK:
        cached = _EQUIP_GRID_CACHE.get(key)
        if cached is not None:
            _EQUIP_GRID_CACHE.move_to_end(key)
            return list(cached)
    cells = read_equip_grid(screen, templates, equip_grid_of(ctx, screen), tool_templates)
    with _EQUIP_GRID_CACHE_LOCK:
        _EQUIP_GRID_CACHE[key] = cells
        _EQUIP_GRID_CACHE.move_to_end(key)
        while len(_EQUIP_GRID_CACHE) > _EQUIP_GRID_CACHE_MAX:
            _EQUIP_GRID_CACHE.popitem(last=False)
    return list(cells)


def read_equips_cached(ctx: SrContext, screen: MatLike,
                       templates: dict[str, tuple[MatLike, tuple, np.ndarray]],
                       tool_templates: dict[str, MatLike] | None = None,
                       ) -> list[EquipHit]:
    """装备区 owned 件 ``[(名字, 格心坐标, 分数, 角标, 候选)]``(:class:`EquipHit`,按置信降序;口径同 ``read_equips``)。
    认「装备追踪中」标签选网格、按网格读一遍;两步只取决于帧内容和模板(都是纯读),按这两样做键缓存:同一张图、同一份模板只读一次。
    ``tool_templates`` 同 :func:`read_equip_grid`。
    """
    return _hits(read_equip_cells_cached(ctx, screen, templates, tool_templates))


# ===== row1 数量数字 OCR =====
# row1 材料(扳手/炉/投影仪/骰子)同格堆叠,右下角白字数量;两级管线 = ① 紧裁白字灰度反相 + 放大,② 失读时低阈掩码重试。
# 数量合法域 1-5 与 ∞(28 帧实测);越域读数 = 误读,按失读处理。
_EQUIP_COUNT_REGIONS: tuple[tuple[int, int, int, int], ...] = (
    (16, 48, 12, 44),   # 基准档:数字在格心右下(+16..+48, +12..+44)
    (2, 42, 2, 42),  # ∞ 等宽字形左挂时用(实测 shop_closed 精密拆装扳手 ∞)
)
_EQUIP_COUNT_UPSCALE: int = 6
_EQUIP_COUNT_PAD: int = 40
_EQUIP_COUNT_WHITE_THR: int = 170   # 白字 min(RGB) 阈;数字纯白 ≥200,灰框 ~180-210 靠紧裁 + 组件尺寸过滤排除


def _parse_equip_count(text: str | None) -> str | None:
    """数量 OCR 文本 → ``'1'-'5' | '∞' | None``(纯函数可单测;越域/杂讯 = 失读)。"""
    t = (text or '').strip()
    if not t:
        return None
    if '∞' in t:
        return '∞'
    low = t.lower()
    if low in ('oo', '0o', 'o0', 'co', 'oc', '8', 'ao', 'oa'):  # ∞ 常见误读形(双环)
        return '∞'
    digits = ''.join(ch for ch in t if ch.isdigit())
    if len(digits) == 1 and '1' <= digits <= '5':
        return digits
    if len(t) == 1 and t in 'lIi|!':   # 独字符 l/I/i/| 是数字 1 的常见误读(合法域内无歧义)
        return '1'
    return None


def _tight_count_crop(crop_rgb: MatLike) -> MatLike | None:
    """搜索区内白字最大连通域紧裁(留 2px 余量);过小/无 → None。"""
    mask = (crop_rgb.min(axis=2) > _EQUIP_COUNT_WHITE_THR).astype(np.uint8)
    n, _lab, stats, _cent = cv2.connectedComponentsWithStats(mask, 8)
    if n < 2:
        return None
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, w, h, _a = stats[i]
    if w < 3 or h < 5:
        return None
    hh, ww = crop_rgb.shape[:2]
    return crop_rgb[max(0, y - 2):min(hh, y + h + 2), max(0, x - 2):min(ww, x + w + 2)]


def _count_ocr_variants(crop_rgb: MatLike) -> list[MatLike]:
    """紧裁数字 → OCR 输入变体列表(① 反相灰度;② 低阈掩码形状,作二级重试)。"""
    tight = _tight_count_crop(crop_rgb)
    if tight is None:
        return []
    out: list[MatLike] = []
    for src in (tight, None):
        if src is None:
            sub = ((crop_rgb.min(axis=2) > 150).astype(np.uint8)) * 255
        else:
            sub = cv2.cvtColor(src, cv2.COLOR_RGB2GRAY)
        inv = 255 - sub
        up = cv2.resize(inv, (inv.shape[1] * _EQUIP_COUNT_UPSCALE, inv.shape[0] * _EQUIP_COUNT_UPSCALE),
                        interpolation=cv2.INTER_CUBIC)
        up = cv2.copyMakeBorder(up, _EQUIP_COUNT_PAD, _EQUIP_COUNT_PAD, _EQUIP_COUNT_PAD, _EQUIP_COUNT_PAD,
                                cv2.BORDER_CONSTANT, value=255)
        out.append(cv2.cvtColor(up, cv2.COLOR_GRAY2RGB))
    return out


def _looks_infinity(crop_rgb: MatLike) -> bool:
    """紧裁白字是否 ∞ 形(结构预判,纯 CV):双孔,或单孔且宽扁(w/h>1.15)。
    数量合法域 1-5 均不满足(4 单孔但 w/h<1;1-5 无双孔)→ 无误判源;兜 OCR det 对独字 ∞ 的系统性失读。
    """
    mask = (crop_rgb.min(axis=2) > _EQUIP_COUNT_WHITE_THR).astype(np.uint8)
    cnts, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return False
    holes = sum(1 for i, hh in enumerate(hier[0])
                if hh[3] >= 0 and cv2.contourArea(cnts[i]) > 4)
    h, w = mask.shape
    return holes >= 2 or (holes >= 1 and w / max(h, 1) > 1.15)


def read_equip_count(ctx: SrContext, screen: MatLike, cx: int, cy: int) -> str | None:
    """读 row1 一格的堆叠数量数字(``'1'-'5' | '∞'``);失读返 None,不硬判。
    ``cx, cy`` = 占用格心(``EquipCell.cx/cy``,TM 峰心);``ctx`` 提供 OCR 引擎(测试可注入 mock)。
    """
    ocr = ctx.ocr_service.get_ocr_result_list
    h, w = screen.shape[:2]
    for x1, x2, y1, y2 in _EQUIP_COUNT_REGIONS:
        rx1, ry1 = max(0, cx + x1), max(0, cy + y1)
        rx2, ry2 = min(w, cx + x2), min(h, cy + y2)
        crop = screen[ry1:ry2, rx1:rx2]
        if crop.size == 0:
            continue
        tight = _tight_count_crop(crop)
        if tight is not None and _looks_infinity(tight):
            return '∞'
        for img in _count_ocr_variants(crop):
            try:
                results = ocr(image=img)
            except Exception:   # noqa: BLE001  OCR 异常按失读,继续下一级
                continue
            for r in results or []:
                v = _parse_equip_count(getattr(r, 'data', None))
                if v is not None:
                    return v
    return None


_EQUIP_ZONE_DEFAULT: tuple[int, int, int, int] = (1620, 90, 1918, 710)  # 「区域-道具装备」screen_info 同值


def read_equips(
    screen: MatLike,
    templates: dict[str, tuple[MatLike, tuple, np.ndarray]],
    equip_rect: tuple[int, int, int, int] = _EQUIP_ZONE_DEFAULT,
    min_inliers: int = 7,
    cluster_radius: int = 20,
    grid: EquipGrid | None = None,
) -> list[EquipHit]:
    """装备区 owned icon ``[(名字, 格心坐标, 分数, 角标, 候选)]``(:class:`EquipHit`,按置信降序),row1 材料格一并列出。
    默认区域走逐格分类,``grid`` 必须由调用方选好传入、没给就报错(不认标签;认标签 + 同图只读一次用 ``read_equips_cached``);
    模板库没有的装备认不出名字,认出角标的照样列出(``EQUIP_UNKNOWN`` + 角标;共用图分不出 + 候选);非默认 ``equip_rect`` 走全域 SIFT 旧路径(``_read_equips_sift``):不认角标也不选名字,第四、五元素恒空。
    """
    if tuple(equip_rect) != _EQUIP_ZONE_DEFAULT:
        return [(name, xy, score, '', ()) for name, xy, score in
                _read_equips_sift(screen, templates, equip_rect, min_inliers, cluster_radius)]
    if grid is None:
        raise ValueError('装备区默认区域的网格没给:先按右上角有没有「装备追踪中」标签选网格'
                         '(equip_grid_of),或直接调 read_equips_cached')
    return _hits(read_equip_grid(screen, templates, grid))


def _read_equips_sift(
    screen: MatLike,
    templates: dict[str, tuple[MatLike, tuple, np.ndarray]],
    equip_rect: tuple[int, int, int, int],
    min_inliers: int,
    cluster_radius: int,
) -> list[tuple[str, tuple[int, int], int]]:
    """全域 SIFT 读装备(任意区域/模板子集的调用方专用)。已知局限:单应变换天然单实例,同模板多格重复至多识别一格。"""
    x1, y1, x2, y2 = equip_rect
    zone = screen[y1:y2, x1:x2]
    gray = cv2.cvtColor(zone, cv2.COLOR_RGB2GRAY)  # sr_od screen RGB
    kp_z, desc_z = _EQUIP_SIFT.detectAndCompute(gray, None)
    raw_hits: list[tuple[str, tuple[int, int], int]] = []
    if desc_z is None or len(kp_z) < 4:
        return raw_hits
    for name, (_tgray, tkp, tdesc) in templates.items():
        matches = _EQUIP_MATCHER.knnMatch(tdesc, desc_z, k=2)
        good = [mm[0] for mm in matches if len(mm) >= 2 and mm[0].distance < 0.75 * mm[1].distance]
        if len(good) >= 8:
            src = np.float32([tkp[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
            dst = np.float32([kp_z[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
            _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
            if mask is None:
                continue
            inliers = int(mask.sum())
            if inliers < min_inliers:
                continue
            # centroid 用 RANSAC inlier(非全部 good —— outlier 偏移中心)
            inlier_pts = [kp_z[good[i].trainIdx].pt for i in range(len(good)) if mask[i]]
            cx = int(np.median([p[0] for p in inlier_pts])) + x1
            cy = int(np.median([p[1] for p in inlier_pts])) + y1
            raw_hits.append((name, (cx, cy), inliers))
    # 簇聚合:同坐标 cluster_radius 内多命中归一到 inliers 最高
    raw_hits.sort(key=lambda h: -h[2])  # inliers 降序,高者优先保留
    clustered: list[tuple[str, tuple[int, int], int]] = []
    for name, (cx, cy), inliers in raw_hits:
        if any(abs(cx - ocx) <= cluster_radius and abs(cy - ocy) <= cluster_radius
               for _, (ocx, ocy), _ in clustered):
            continue  # 已被更高 inliers 命中吞并(去重)
        clustered.append((name, (cx, cy), inliers))
    _check_owned_order(clustered, screen, equip_rect)
    return clustered


#: owned 栏同一行的 cy 容差(行内抖动实测 ~10px;仅 SIFT 旧路径的跳格检测用)
_OWNED_ROW_DY: int = 45


def _owned_order_anomaly(pts: list[tuple[int, int]]) -> str | None:
    """owned 栏行内跳格检测(纯函数;仅 SIFT 旧路径诊断用):某行相邻 icon 的 x 间距 > 1.8×行内中位步距 = 该行有漏检槽位。
    换行跳变(x 从左列跳回右列)不是跳格;已知盲区:行内恰 3 icon 且漏 1 槽时中位不稳检不出(遥测灵敏度限制,接受现状)。
    """
    if len(pts) < 4:
        return None   # 太少无法判连续性
    srt = sorted(pts, key=lambda p: (p[1], -p[0]))
    # 行聚类:cy 与当前行末点差 ≤ _OWNED_ROW_DY → 同行;否则新行
    rows: list[list[tuple[int, int]]] = []
    for p in srt:
        if rows and abs(p[1] - rows[-1][-1][1]) <= _OWNED_ROW_DY:
            rows[-1].append(p)
        else:
            rows.append([p])
    for row in rows:
        if len(row) < 3:
            continue   # 两点无中位可判(首行独立布局常见,直接放行)
        xs = sorted(p[0] for p in row)
        gaps = [b - a for a, b in zip(xs, xs[1:], strict=False)]
        med = sorted(gaps)[len(gaps) // 2]
        if med <= 0:
            continue
        for i, g in enumerate(gaps):
            if g > 1.8 * med:
                return (f'跳格 行内x[{xs[i]}]->[{xs[i + 1]}] 间距{g}>1.8×中位{med}'
                        f'(该行可能漏检)')
    return None


def _check_owned_order(
    equips: list[tuple[str, tuple[int, int], int]],
    screen: MatLike,
    equip_rect: tuple[int, int, int, int],
) -> None:
    """owned 栏顺序异常检测(诊断保留证据,无行为影响;仅 SIFT 旧路径):行内跳格记 ``[cw!]`` + 存图。"""
    pts = [(e[1][0], e[1][1]) for e in equips]
    anomaly = _owned_order_anomaly(pts)
    if anomaly is None:
        return
    x1, y1, x2, y2 = equip_rect
    cw_log('read_equips', step='order', target='owned', attn=True,
           anomaly=anomaly, count=len(equips),
           shot=cw_shot(screen[y1:y2, x1:x2], 'owned_anomaly'))


# ===== 穿戴装备识别(头像下方小图标;multi-scale TM + 挡法补读)=====
# icon 固定 ~32px 不随装备数变,SIFT 对这个尺寸失效 → 98px 模板 multi-scale TM + NMS。图标常被数量数字、角标、卡片火光叠住:
# 真峰能掉到 0.40-0.57,空槽底板假峰能到 0.64,单看分数分不开 → 读链分「第一读 → 挡法补读 → 合并」。
_EQUIP_TM_SCALES: tuple[float, ...] = (0.30, 0.33, 0.35, 0.37)  # 98px→29-36px;icon 32-34px 随位置变(梯形视角:前排~32px/后排最右~34px)
_EQUIP_CANDIDATES: tuple[int, ...] = (-43, -21, 0, 21, 43)
_EQUIP_LAYOUTS: tuple[tuple[int, ...], ...] = ((-43, 0, 43), (-21, 21), (0,))  # 3件/2件/1件,大到小(完整布局优先)
#: 读不清的占位名,不是装备名:有装备但名字没认出,或有装备线索(候选位置读到峰 / 认出数量数字)却读不全;消费方按「看不清」处理。
EQUIP_UNKNOWN: str = 'unknown'
#: 第一读的峰分下限(TM_CCOEFF_NORMED):被叠住的真图标峰最低 0.40 一带;低分放进来的空槽假峰由后面两道门挡。
_EQUIP_TM_ACCEPT: float = 0.40
#: 名字可信线:第一读峰分不到这条线的名字不报(报 ``EQUIP_UNKNOWN``),挡法补读只收过线的峰;
#: 依据 = 已入库模板能命名的干净真图标最低峰 0.59,0.40-0.58 一段里读过对的名字、也读错过。
_EQUIP_TM_TRUST: float = 0.58
#: 峰尖锐度门槛(第一读与挡法补读同用):实机普查(328 帧、空槽 3107 个)配 0.20 空槽零误读,放 0.15 出 7 个误读。
_EQUIP_TM_PEAK_SHARP: float = 0.20
#: 尖锐度环带的内、外半径(像素,相关图坐标系);越界按存在部分取。必须全向环:纵向环 / 十字环分不开空槽假峰。
_EQUIP_TM_PEAK_RING: tuple[int, int] = (5, 14)
#: 矩形判空:命中矩形内棋盘底色像素占比的上限。底色 = 搜索区底边左右各 30 像素的中位色,各通道差都不超 ``_EQUIP_BG_TOL`` 的算底色;
#: 空槽假峰整个矩形落在底板上(占比接近 1),真图标不超过 0.09。
_EQUIP_BG_TOL: int = 25
_EQUIP_BG_MAX: float = 0.05
#: 图标中心离最近候选点不超过这么多像素才归到该候选点上;更远的算孤立误检,不取。
_EQUIP_LAYOUT_TOL: int = 11

# ----- 数量数字(贴在图标左下角的白字黑边数字)-----
#: 白字 = 三通道都不低于 ``_EQUIP_BADGE_WHITE``;黑边 = 三通道都不高于 ``_EQUIP_BADGE_BLACK``。
_EQUIP_BADGE_WHITE: int = 225
_EQUIP_BADGE_BLACK: int = 40
#: 一个数字白块的高、宽(像素)和最少像素数。
_EQUIP_DIGIT_H: tuple[int, int] = (16, 20)
_EQUIP_DIGIT_W: tuple[int, int] = (3, 13)
_EQUIP_DIGIT_AREA: int = 25
#: 数字白块顶边所在的行不小于这个值(上面还放得下一个图标);数字的纵向位置随前后排变,所以不限固定行。
_EQUIP_BADGE_MIN_Y: int = 12
#: 数字白块外扩 2 像素的一圈里,黑像素数达到白字像素数的这个倍数才算数量数字(图标自带的白色块接近 0)。
_EQUIP_BADGE_RING_BLACK: float = 0.25
#: 一个数量数字(几位数字合起来)的总宽范围(像素);同一个数字里相邻两位之间的空隙上限(像素)。
_EQUIP_BADGE_W: tuple[int, int] = (9, 42)
_EQUIP_BADGE_GAP: int = 8
#: 图标左上角相对数字框左上角的偏移(像素):数字贴在图标左下角。
_EQUIP_BADGE_ICON_DX: int = 1
_EQUIP_BADGE_ICON_DY: int = -19
#: 判数量数字的框压没压到角标时,框往外放这么多像素:框是白色字形的范围,字形边缘发虚的像素不在里面。
_EQUIP_BADGE_BLOCK_PAD: int = 2

# ----- 挡法补读:只拿模板上固定一小块匹配(等于把模板其余部分挡掉),在期望位置附近找峰 -----
#: 图标左上角在期望位置周围 ``_EQUIP_EXTRA_SEARCH`` 像素内找峰。
_EQUIP_EXTRA_SEARCH: int = 7
#: 挡法 = 模板上留下比对的一块 ``(起始行, 结束行〔不含〕, 起始列, 列宽;None = 到右边)``,行从图标顶边、列从左边数,坐标在缩放后模板上。
#: 三种留法按压住图标的东西选:左上块 / 中条(让开火光与数字角标)/ 顶部一条(两位数大数字只比它读得出)。
#: 留的块越小模板间越分不开、空格越易凑假布局(只留中间一小块时 143 个空槽被读成两件高周波电锯),上面三种留法实测没读出。
_EQUIP_MASKS: tuple[tuple[int, int, int, int | None], ...] = ((0, 19, 0, 19), (5, 19, 0, None), (0, 15, 0, None))
#: 图标顶边在搜索区里的行号,按排取(前排卡片更靠下,图标也更靠下)。
_EQUIP_ICON_TOP_Y_FRONT: int = 19
_EQUIP_ICON_TOP_Y_BACK: int = 10
#: 典型图标(34 像素)的半宽:把「图标中心在某个候选位置」换算成「模板左上角的期望横坐标」时用。
_EQUIP_ICON_HALF: int = 17
#: 局部峰枚举:相关图与该核的最大值滤波结果逐点相等 = 11×11 邻域内的局部极大值。
_EQUIP_PEAK_MAX_FILTER_KERNEL: np.ndarray = np.ones((11, 11), np.uint8)
#: 局部峰枚举:彼此欧氏距离小于此像素数的峰只留最高,每模板每尺度最多 ``_EQUIP_PEAK_MAX`` 个;
#: 枚举多个是因为宽泛假峰可能高于真图标峰,只看最高会把真图标挡在尖锐度评估之外。
_EQUIP_PEAK_MIN_DIST: int = 5
_EQUIP_PEAK_MAX: int = 5


def load_equip_tm_grays(equip_dir: Path) -> dict[str, MatLike]:
    """加载装备模板库为 gray dict(``{name: gray}``;TM matchTemplate 用),与 ``load_equip_templates``(SIFT 预计算)互补:
    装备区 icon 大(~70px)、below-avatar mini icon 小(~35px,SIFT 失效用 TM),两套各取所长。
    键是装备名(文件名是别名时已换成装备名,见 ``_template_name``)。
    """
    grays: dict[str, MatLike] = {}
    for png in sorted(equip_dir.glob('*.png')):
        img = read_equip_icon(png)
        if img is None:
            continue
        grays[_template_name(png.stem)] = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    return grays


def load_equip_icons_by_category(equip_dir: Path, category: str) -> dict[str, MatLike]:
    """从装备图标库取某一类装备的原图 → ``{装备名: 原图}``(RGB,原尺寸,不缩放;透明处已按 ``read_equip_icon`` 压平)。
    按注册表类别筛(文件名是别名时先换成装备名,见 ``_template_name``);注册表没登记的图标不算,库里没图的装备不出现。
    """
    icons: dict[str, MatLike] = {}
    for png in sorted(equip_dir.glob('*.png')):
        name = _template_name(png.stem)
        if _registry_category(name) != category:
            continue
        img = read_equip_icon(png)
        if img is None:
            continue
        icons[name] = img
    return icons


def _peak_sharpness(corr: np.ndarray, peak_xy: tuple[int, int]) -> float:
    """单个相关峰的尖锐度 = 峰值 − 距峰 ``_EQUIP_TM_PEAK_RING`` 环带内(全向、越界按存在部分取)的最大值。

    非有限值按 −1 处理(环带内有非有限值时整体返回 −1)。供实现与回归测试复算共用。
    """
    lx, ly = peak_xy
    peak = corr[ly, lx]
    if not np.isfinite(peak):
        return -1.0
    h, w = corr.shape
    yy, xx = np.ogrid[:h, :w]
    d2 = (yy - ly) ** 2 + (xx - lx) ** 2
    r_in, r_out = _EQUIP_TM_PEAK_RING
    ring = corr[(d2 >= r_in * r_in) & (d2 <= r_out * r_out)]
    if ring.size == 0 or not np.all(np.isfinite(ring)):
        return -1.0
    return float(peak - ring.max())


def _local_peaks(corr: np.ndarray) -> list[tuple[int, int, float]]:
    """相关图里 ≥ ``_EQUIP_TM_ACCEPT`` 的局部极大值(11×11 最大值滤波平台点),按分降序。

    彼此欧氏距离 < ``_EQUIP_PEAK_MIN_DIST`` 的只留最高者,最多 ``_EQUIP_PEAK_MAX`` 个。
    返回 ``[(x, y, 分), ...]``,坐标为相关图坐标(模板左上角)。
    """
    plateau = (corr >= _EQUIP_TM_ACCEPT) & (corr == cv2.dilate(corr, _EQUIP_PEAK_MAX_FILTER_KERNEL))
    ys, xs = np.nonzero(plateau)
    if len(ys) == 0:
        return []
    kept: list[tuple[int, int, float]] = []
    for j in np.argsort(-corr[ys, xs], kind='stable'):
        x, y = int(xs[j]), int(ys[j])
        if any((x - kx) ** 2 + (y - ky) ** 2 < _EQUIP_PEAK_MIN_DIST ** 2 for kx, ky, _ in kept):
            continue
        kept.append((x, y, float(corr[y, x])))
        if len(kept) >= _EQUIP_PEAK_MAX:
            break
    return kept


def _board_mask_integral(crop_rgb: MatLike) -> np.ndarray:
    """矩形判空用的积分图:棋盘底色像素记 1,其余记 0(判据与棋盘底色的取法见 _EQUIP_BG_MAX 注释);crop_rgb = below-avatar 搜索区(RGB)。
    :return: cv2.integral 的结果;矩形 (x, y, w, h) 内的底色像素数 =
    ii[y + h, x + w] - ii[y, x + w] - ii[y + h, x] + ii[y, x]。
    """
    bottom = np.vstack([crop_rgb[-1, :30], crop_rgb[-1, -30:]]).astype(np.int16)
    board = (np.abs(crop_rgb.astype(np.int16) - np.median(bottom, axis=0)[None, None, :]).max(axis=2) <= _EQUIP_BG_TOL)
    return cv2.integral(board.astype(np.uint8))


def _find_count_badges(crop_rgb: MatLike) -> list[tuple[int, int, int, int]]:
    """搜索区里的数量数字,返回每个数字的框 [(x1, y1, x2, y2), ...](含端点);crop_rgb = below-avatar 搜索区(RGB)。
    一位数字 = 白字连通块,高、宽、像素数在 _EQUIP_DIGIT_* 范围内,且外扩 2 像素的一圈里黑像素够多(见 _EQUIP_BADGE_RING_BLACK);
    同一数字的几位是一行里相邻的白块,按行合并后总宽要在 _EQUIP_BADGE_W 内。
    """
    white = (crop_rgb.min(axis=2) >= _EQUIP_BADGE_WHITE).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
    black = (crop_rgb.max(axis=2) <= _EQUIP_BADGE_BLACK)
    digits: list[list[int]] = []
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (_EQUIP_DIGIT_H[0] <= h <= _EQUIP_DIGIT_H[1] and _EQUIP_DIGIT_W[0] <= w <= _EQUIP_DIGIT_W[1]
                and area >= _EQUIP_DIGIT_AREA and y >= _EQUIP_BADGE_MIN_Y):
            continue
        comp = (labels == i)
        ring = (cv2.dilate(comp.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & ~comp
        if int((black & ring).sum()) < _EQUIP_BADGE_RING_BLACK * area:
            continue
        digits.append([x, y, x + w - 1, y + h - 1])
    digits.sort()
    merged: list[list[int]] = []
    for digit in digits:
        if (merged and 0 <= digit[0] - merged[-1][2] - 1 <= _EQUIP_BADGE_GAP
                and abs(digit[1] - merged[-1][1]) <= 3):
            merged[-1][0] = min(merged[-1][0], digit[0])
            merged[-1][2] = max(merged[-1][2], digit[2])
        else:
            merged.append(list(digit))
    return [tuple(b) for b in merged if _EQUIP_BADGE_W[0] <= b[2] - b[0] + 1 <= _EQUIP_BADGE_W[1]]


def equip_icon_top_y(row_prefix: str) -> int:
    """这一排的装备图标顶边在 below-avatar 搜索区里的行号(挡法补读按它定 5 个候选位置在哪一带找)。

    :param row_prefix: 画面建档里的排前缀(前排 / 后排 / 后排 N 槽 / 备战栏);前排取 ``_EQUIP_ICON_TOP_Y_FRONT``,
        其余取 ``_EQUIP_ICON_TOP_Y_BACK``。
    """
    return _EQUIP_ICON_TOP_Y_FRONT if row_prefix == '前排' else _EQUIP_ICON_TOP_Y_BACK


def _resized_templates(
    tmpl_grays: dict[str, MatLike],
    scales: tuple[float, ...],
) -> dict[tuple[int, int], list[tuple[str, MatLike]]]:
    """模板按各尺度缩好,按缩放后的 (高, 宽) 分组:``{(高, 宽): [(名字, 灰度图), ...]}``。一次读链只缩一遍,第一读与补读共用。"""
    out: dict[tuple[int, int], list[tuple[str, MatLike]]] = {}
    for name, tgray in tmpl_grays.items():
        th, tw = tgray.shape
        k = _EQUIP_TM_BASE_WIDTH / max(tw, th)   # 尺度按基准宽标定,按这张模板的实际宽度折算
        for s in scales:
            nw, nh = int(tw * s * k), int(th * s * k)
            if nw < 12 or nh < 12:
                continue
            out.setdefault((nh, nw), []).append((name, cv2.resize(tgray, (nw, nh), interpolation=cv2.INTER_AREA)))
    return out


def _dedupe_peaks(
    raw: list[tuple[str, float, int, bool]],
    nms_radius: int,
) -> list[tuple[str, float, int, bool]]:
    """同位置去重:按峰分降序,图标中心横向相距不超过 ``nms_radius`` 的只留最高(同一图标被多块模板 / 多个尺度 / 两读命中)。"""
    kept: list[tuple[str, float, int, bool]] = []
    for name, val, icon_cx, trusted in sorted(raw, key=lambda t: -t[1]):
        if any(abs(icon_cx - k[2]) <= nms_radius for k in kept):
            continue
        kept.append((name, val, icon_cx, trusted))
    return kept


def _resolve_shared_peaks(screen: MatLike, rect: Rect, kept: list[tuple[str, float, int, bool]], icon_top_y: int,
                          blocked_boxes: tuple[tuple[int, int, int, int], ...]) -> list[tuple[str, float, int, bool]]:
    """角色卡片下:名字和别的装备共用一张图的峰,换成按图标右下角角标分出的那一条;分不出记 ``EQUIP_UNKNOWN``;不共用图的峰原样留。
    ``kept`` = 同位置去重后的峰 ``(名字, 峰分, 图标中心 x, 名字是否可信)``,图标中心 x 是搜索区坐标;
    图标中心的全图坐标 = (搜索区左缘 + 峰的图标中心横坐标, 搜索区上缘 + 图标顶边行 + ``_EQUIP_ICON_HALF``)。
    """
    out: list[tuple[str, float, int, bool]] = []
    for name, val, icon_cx, trusted in kept:
        if len(_template_peers(name)) > 1:
            name = _resolve_shared_template(
                screen, rect.x1 + icon_cx, rect.y1 + icon_top_y + _EQUIP_ICON_HALF,
                _EQUIP_WORN_CORNER_ROI, _EQUIP_CHECK_WIDTHS, name, blocked_boxes)[0]
        out.append((name, val, icon_cx, trusted))
    return out


def _equip_sub_templates(
    resized: dict[tuple[int, int], list[tuple[str, MatLike]]],
) -> list[tuple[int, int, dict[tuple[int, int], tuple[list[str], np.ndarray]]]]:
    """每种挡法在各个尺度上留下的小块模板,与 ``_EQUIP_MASKS`` 同序:
    ``[(块的起始行, 块的起始列, {(模板高, 模板宽): (名字列表, (模板数, 块高, 块宽) 的灰度堆叠)})]``。
    起始行、起始列是缩放后模板上的坐标,把「小块左上角在哪」换算回「图标中心在哪」时用。一次读链只裁一遍。
    """
    subs: list[tuple[int, int, dict[tuple[int, int], tuple[list[str], np.ndarray]]]] = []
    for r0, r1, c0, width in _EQUIP_MASKS:
        by_shape: dict[tuple[int, int], tuple[list[str], np.ndarray]] = {}
        for (h, w), items in resized.items():
            c1 = w if width is None else min(c0 + width, w)
            by_shape[(h, w)] = ([name for name, _t in items], np.stack([t[r0:min(r1, h), c0:c1] for _name, t in items]))
        subs.append((r0, c0, by_shape))
    return subs


def _mask_peaks(
    gray: MatLike,
    anchors: list[tuple[int, int]],
    subs: list[tuple[int, int, dict[tuple[int, int], tuple[list[str], np.ndarray]]]],
    nms_radius: int,
) -> list[tuple[str, float, int]]:
    """挡法补读:每种挡法在每个期望位置周围 ``_EQUIP_EXTRA_SEARCH`` 像素内取分数最高的一处,分数到 ``_EQUIP_TM_TRUST`` 才算峰。
    一种挡法内先按位置去重、再过尖锐度门 ``_EQUIP_TM_PEAK_SHARP``——普查标定按这个顺序做的,换顺序要重新普查。
    ``anchors`` = ``[(图标中心 x, 图标顶边 y)]``,搜索区坐标;``subs`` = ``_equip_sub_templates`` 的结果。
    """
    out: list[tuple[str, float, int]] = []
    search = _EQUIP_EXTRA_SEARCH
    for r0, c0, by_shape in subs:
        found: list[tuple[str, float, int, float]] = []  # (名字, 峰分, 图标中心 x, 尖锐度)
        for (_h, w), (names, stack) in by_shape.items():
            if stack.shape[1] >= gray.shape[0] or stack.shape[2] >= gray.shape[1]:
                continue
            for j in range(len(names)):
                r = cv2.matchTemplate(gray, stack[j], cv2.TM_CCOEFF_NORMED)
                r = np.where(np.isfinite(r), r, -1.0)
                for cx, top in anchors:
                    ex_x, ex_y = cx - w // 2 + c0, top + r0
                    y0, y1 = max(0, ex_y - search), min(r.shape[0], ex_y + search + 1)
                    x0, x1 = max(0, ex_x - search), min(r.shape[1], ex_x + search + 1)
                    if y1 <= y0 or x1 <= x0:
                        continue
                    iy, ix = np.unravel_index(int(r[y0:y1, x0:x1].argmax()), (y1 - y0, x1 - x0))
                    px, py = x0 + int(ix), y0 + int(iy)
                    val = float(r[py, px])
                    if val >= _EQUIP_TM_TRUST:
                        found.append((names[j], val, px - c0 + w // 2, _peak_sharpness(r, (px, py))))
        kept: list[tuple[str, float, int, float]] = []
        for peak in sorted(found, key=lambda t: -t[1]):
            if any(abs(peak[2] - k[2]) <= nms_radius for k in kept):
                continue
            kept.append(peak)
        out.extend((name, val, icon_cx) for name, val, icon_cx, sharp in kept if sharp >= _EQUIP_TM_PEAK_SHARP)
    return out


@dataclass(frozen=True)
class EquippedLog:
    """``read_equipped_below`` 读到要关注的格子时记的一条日志,连同证据图原料。
    读可在工作线程跑,而日志和证据图只能回主线程写:读时先攒成本记录,主线程按攒的顺序(= 传入槽位顺序)用 ``write_equipped_logs`` 写出。
    ``crop`` = 搜索区裁片(RGB,证据图原料;取值时机 = 读的那一帧);``shot_name`` = 证据图名;``fields`` = ``cw_log`` 关键字参数(不含 ``shot``)。
    """

    crop: MatLike
    shot_name: str
    fields: dict[str, Any]


def write_equipped_logs(logs: list[EquippedLog]) -> None:
    """把攒下的穿戴装备关注日志按攒的顺序写出去,并存各自的证据图(主线程调)。"""
    for rec in logs:
        cw_log('read_equipped', **rec.fields, shot=cw_shot(rec.crop, rec.shot_name))


def _report_equipped(logs: list[EquippedLog] | None, crop_rgb: MatLike, shot_name: str,
                     **fields: Any) -> None:
    """记一条 ``read_equipped`` 关注日志:``logs`` 为空就当场写(调用方在主线程);传了列表就只攒记录,
    由调用方回主线程后用 ``write_equipped_logs`` 写。``crop_rgb`` = 搜索区裁片(RGB,证据图原料);``shot_name`` = 证据图名。
    """
    if logs is None:
        cw_log('read_equipped', **fields, shot=cw_shot(crop_rgb, shot_name))
    else:
        logs.append(EquippedLog(crop=np.ascontiguousarray(crop_rgb), shot_name=shot_name, fields=fields))


def read_equipped_below(
    screen: MatLike,
    tmpl_grays: dict[str, MatLike],
    below_rects: list[tuple[int, Rect]],
    icon_top_y: int,
    scales: tuple[float, ...] = _EQUIP_TM_SCALES,
    nms_radius: int = 18,
    deferred_logs: list[EquippedLog] | None = None,
) -> dict[int, list[str]]:
    """识别角色已穿装备(头像下方 icon):第一读 + 挡法补读 → 同位置去重 → 同模板选名 → 布局约束 → ``{slot_idx: [装备名]}``(纯 CV,可离线测)。
    ``below_rects`` = ``[(slot_idx, Rect)]`` 每槽 below-avatar 搜索区,同次调用的槽位应同属一排;``deferred_logs`` 传了则读时不写日志只攒记录、由调用方回主线程用 ``write_equipped_logs`` 写(工作线程必传),不传当场写。
    空槽不在返回 dict;名字不可信、或有装备线索却凑不出完整布局的位置 = ``EQUIP_UNKNOWN``;图标底板在而两读读不出又无数量数字的格子按底板占用兜底同样报 ``EQUIP_UNKNOWN``(失读防线,只报 unknown 不报名字);
    图标全被火光盖住又无数量数字的格子读空(火光不算线索)。日志:``anomaly``(图标数 >3)在前、``unknown`` 在后(底板兜底触发的带 ``occ_plate``)。
    """
    out: dict[int, list[str]] = {}
    resized = _resized_templates(tmpl_grays, scales)
    subs = _equip_sub_templates(resized)
    for slot_idx, rect in below_rects:
        crop_rgb = screen[rect.y1:rect.y2, rect.x1:rect.x2]  # sr_od screen 是 RGB(cv2_utils.read_image),非 BGR
        gray = cv2.cvtColor(crop_rgb, cv2.COLOR_RGB2GRAY)
        below_cx = gray.shape[1] // 2
        badges = _find_count_badges(crop_rgb)
        # 数量数字的框换成全图坐标、往外放几像素:角标可能落在的那一块被它压到,就当看不清(见 ``_check_visible``)。
        blocked = tuple((rect.x1 + x1 - _EQUIP_BADGE_BLOCK_PAD, rect.y1 + y1 - _EQUIP_BADGE_BLOCK_PAD,
                         rect.x1 + x2 + _EQUIP_BADGE_BLOCK_PAD, rect.y1 + y2 + _EQUIP_BADGE_BLOCK_PAD)
                        for x1, y1, x2, y2 in badges)
        # (名字, 峰分, 图标中心 x, 名字是否可信);图标中心 x = 模板左上角 x + 半宽
        raw: list[tuple[str, float, int, bool]] = []
        rejected: list[tuple[str, float, float]] = []  # (名字, 峰分, 尖锐度) 过了矩形判空、被尖锐度门拒掉的峰,日志用
        board_ii = _board_mask_integral(crop_rgb)
        # 第一读:先判空再算尖锐度——空槽上的峰绝大多数整个落在底板上,判空只要四次取值。
        for (h, w), items in resized.items():
            if h >= gray.shape[0] or w >= gray.shape[1]:
                continue
            for name, resized_t in items:
                r = cv2.matchTemplate(gray, resized_t, cv2.TM_CCOEFF_NORMED)
                r = np.where(np.isfinite(r), r, -1.0)
                for lx, ly, val in _local_peaks(r):
                    board_n = board_ii[ly + h, lx + w] - board_ii[ly, lx + w] - board_ii[ly + h, lx] + board_ii[ly, lx]
                    if board_n / (h * w) > _EQUIP_BG_MAX:
                        continue
                    sharp = _peak_sharpness(r, (lx, ly))
                    if sharp >= _EQUIP_TM_PEAK_SHARP:
                        raw.append((name, val, lx + w // 2, val >= _EQUIP_TM_TRUST))
                    else:
                        rejected.append((name, val, sharp))
        kept = _resolve_shared_peaks(screen, rect, _dedupe_peaks(raw, nms_radius), icon_top_y, blocked)
        equipped = _select_equipped_layout(kept, below_cx, has_evidence=bool(badges))
        # 挡法补读的期望位置 = 5 个候选位置 + 每个数量数字贴着的图标位置;带数字就补读、不看第一读结果:
        # 第一读看着完整也可能漏掉被数字压住的那一件。
        if badges or EQUIP_UNKNOWN in equipped:
            anchors = [(below_cx + off, icon_top_y) for off in _EQUIP_CANDIDATES]
            anchors += [(x1 - _EQUIP_BADGE_ICON_DX + _EQUIP_ICON_HALF, y1 + _EQUIP_BADGE_ICON_DY) for x1, y1, _x2, _y2 in badges]
            raw.extend((name, val, icon_cx, True) for name, val, icon_cx in _mask_peaks(gray, anchors, subs, nms_radius))
            kept = _resolve_shared_peaks(screen, rect, _dedupe_peaks(raw, nms_radius), icon_top_y, blocked)
            equipped = _select_equipped_layout(kept, below_cx, has_evidence=bool(badges))
        # 底板占用兜底:两读都没读出、又没有数量数字,但底板还在(无火光)→ 报 unknown 不读空。
        occ_plate = False
        if not equipped:
            occ_plate = (not _strip_has_fire(crop_rgb)) and _strip_icon_occupied(board_ii, gray.shape, icon_top_y)
            if occ_plate:
                equipped = [EQUIP_UNKNOWN]
        if equipped:
            out[slot_idx] = equipped
        # icon 数守卫:角色 below 最多3件,>3 = 误检/邻槽串入
        if len(kept) > 3:
            _report_equipped(deferred_logs, crop_rgb, f'over3_slot{slot_idx}',
                             target=f'slot={slot_idx}', attn=True,
                             anomaly=f'icon数{len(kept)}>3(误检/邻槽串入)', equips=str([n for n, _, _, _ in kept]))
        # unknown 日志:记下没认出来的低分名字、被尖锐度门拒掉的最高几个峰,以及这一格带几个数量数字;
        # 底板兜底触发的格加 occ_plate 标记,和「有数量徽/有不可信峰」两种 unknown 分开。
        if EQUIP_UNKNOWN in equipped:
            low = [(n, v) for n, v, _c, trusted in kept if not trusted]
            flat = sorted(((v, n, sh) for n, v, sh in rejected), reverse=True)[:3]
            fields: dict[str, Any] = {'step': 'unknown', 'target': f'slot={slot_idx}', 'attn': True,
                                      'equips': str(equipped), 'badges': len(badges),
                                      'low_score': f'[{",".join(f"{n}({v:.2f})" for n, v in low[:3])}]',
                                      'sharp_rejected': f'[{",".join(f"{n}({v:.2f}/{sh:.2f})" for v, n, sh in flat)}]'}
            if occ_plate:
                fields['occ_plate'] = True
            _report_equipped(deferred_logs, crop_rgb, f'unknown_slot{slot_idx}', **fields)
    return out


# ----- 底板占用兜底:底板在、名字读不出、又没有数量数字的格子,报 EQUIP_UNKNOWN 不读空 -----
# 口径与「有数量徽报 unknown」同向,只作失读防线:只把读空改报 unknown,不产生装备名。
#: 火光守卫:搜索区内「亮且暖」(R−B ≥ _OCC_FIRE_WARM、R−G ≥ _OCC_FIRE_WARM2、R ≥ _OCC_FIRE_BRIGHT)
#: 像素占比 ≥ _OCC_FIRE_FRAC = 火光在场,本格不作占用判定——带火光的卡片可能一件没穿,火光不算线索
#: (``test_covered_without_digit_reads_empty`` 守)。标定(2026-12 离线 probes,几何已核实的 40+ 槽位):
#: 火光槽 0.149-0.202,暖色图标(火力风暴潮)最重 0.115,干净槽 ≤0.052;0.10 取火光侧下方——漏火比漏救糟。
_OCC_FIRE_WARM: int = 60
_OCC_FIRE_WARM2: int = 40
_OCC_FIRE_BRIGHT: int = 150
_OCC_FIRE_FRAC: float = 0.10
#: 底板占用:候选位置 34px 图标框外圈 4 像素环的非底色占比(底色口径同 _board_mask_integral)取槽内最大值,
#: ≥ _OCC_RING_FRAC = 有底板。标定同批 probes:读空的真图标 0.846(信心注入器官方模板下)、读出名格 0.95-1.000,
#: 空槽全部 ≤0.309(火光邻格)/干净空槽 ≤0.191;0.60 取两堆中间。换了口径必须重做标定。
_OCC_RING_FRAC: float = 0.60
#: 占用检测的图标框边长与环宽(像素):icon 32-34px,环取外圈 4 像素正好是底板边(图标芯是圆角方块)。
_OCC_BOX: int = 34
_OCC_RING_W: int = 4


def _strip_has_fire(crop_rgb: MatLike) -> bool:
    """below-avatar 搜索区里有没有火光(纯 CV,判据与标定见 _OCC_FIRE_* 注释;crop_rgb = 搜索区,RGB)。"""
    r = crop_rgb[..., 0].astype(np.int16)
    g = crop_rgb[..., 1].astype(np.int16)
    warm = (r - crop_rgb[..., 2].astype(np.int16) >= _OCC_FIRE_WARM) & \
           (r - g >= _OCC_FIRE_WARM2) & (r >= _OCC_FIRE_BRIGHT)
    return bool(warm.mean() >= _OCC_FIRE_FRAC)


def _strip_icon_occupied(board_ii: np.ndarray, strip_wh: tuple[int, int], icon_top_y: int) -> bool:
    """below-avatar 搜索区里有没有一块装备图标底板(纯 CV):任一候选位置的图标框外圈环非底色占比到线
    (判据与标定见 _OCC_RING_* 注释)。``board_ii`` = ``_board_mask_integral`` 的积分图(第一读已算,复用);
    ``strip_wh`` = 搜索区 (高, 宽)。"""
    h, w = strip_wh
    inner = _OCC_BOX - 2 * _OCC_RING_W
    ring_area = _OCC_BOX * _OCC_BOX - inner * inner
    cx = w // 2
    for c in _EQUIP_CANDIDATES:
        x1, y1 = cx + c - _OCC_BOX // 2, icon_top_y
        x2, y2 = x1 + _OCC_BOX, y1 + _OCC_BOX
        if x1 < 0 or y1 < 0 or x2 > w or y2 > h:
            continue
        box_board = (board_ii[y2, x2] - board_ii[y1, x2] - board_ii[y2, x1] + board_ii[y1, x1])
        ix1, iy1 = x1 + _OCC_RING_W, y1 + _OCC_RING_W
        ix2, iy2 = x2 - _OCC_RING_W, y2 - _OCC_RING_W
        inner_board = (board_ii[iy2, ix2] - board_ii[iy1, ix2] - board_ii[iy2, ix1] + board_ii[iy1, ix1])
        ring_board = box_board - inner_board
        if 1.0 - ring_board / ring_area >= _OCC_RING_FRAC:
            return True
    return False


def _select_equipped_layout(
    kept: list[tuple[str, float, int, bool]],
    below_cx: int,
    has_evidence: bool,
) -> list[str]:
    """布局约束选装备:图标中心归候选点(中线 ±43 / ±21 / 0),取最大完整的一套布局。
    返回各位置的名字,名字不可信的位置 = ``EQUIP_UNKNOWN``;凑不出完整布局时,有候选命中或装备线索 → ``[EQUIP_UNKNOWN]``,都没有 → ``[]``(读空)。
    """
    cand: dict[int, tuple[str, bool]] = {}
    for name, _val, icon_cx, trusted in kept:
        off = icon_cx - below_cx
        nearest = min(_EQUIP_CANDIDATES, key=lambda c: abs(c - off))
        if abs(nearest - off) <= _EQUIP_LAYOUT_TOL:
            cand.setdefault(nearest, (name, trusted))  # kept 已按峰分降序,首个 = 最高
    hit = set(cand)
    chosen = next((lay for lay in _EQUIP_LAYOUTS if set(lay) <= hit), None)
    if chosen is not None:
        return [cand[o][0] if cand[o][1] else EQUIP_UNKNOWN for o in chosen]
    # 每角色最多 3 件,1 / 2 / 3 件布局覆盖全部合法排法;凑不出完整布局时,读到的名字不可靠,一个都不报。
    return [EQUIP_UNKNOWN] if hit or has_evidence else []


def ensure_equip_tm_templates(ctx: SrContext) -> dict[str, MatLike] | None:
    """确保 ctx 缓存装备模板库 TM 模板(98px grays);返 ``grays`` 或 None(目录缺)。首次 load 缓存 ``ctx.cw_equip_tm_grays``、后续读缓存。
    幂等(同值重 load 无害),只缓存只读资源(非 session/游戏状态),并发安全。
    """
    grays = getattr(ctx, 'cw_equip_tm_grays', None)
    if grays is None:
        equip_dir = equip_icon_dir()
        if not equip_dir.is_dir():
            return None
        grays = load_equip_tm_grays(equip_dir)
        ctx.cw_equip_tm_grays = grays
    return grays


def ensure_equip_sift_templates(ctx: SrContext) -> dict[str, tuple[MatLike, tuple, np.ndarray]] | None:
    """确保 ctx 缓存装备模板库模板(``read_equips`` / ``read_equip_grid`` 用);返 ``templates`` 或 None(目录缺)。
    首次 ``load_equip_templates`` 缓存 ``ctx.cw_equip_sift_templates``、后续读缓存;幂等、只缓存只读资源,并发安全。
    """
    templates = getattr(ctx, 'cw_equip_sift_templates', None)
    if templates is None:
        equip_dir = equip_icon_dir()
        if not equip_dir.is_dir():
            return None
        templates = load_equip_templates(equip_dir)
        ctx.cw_equip_sift_templates = templates
    return templates


# ===== 杂项模板(材料带道具、穿着状态的骇客改件;都在 cw_others,经模板加载器读)=====
# 两个 ensure 函数的缓存口径相同:模板只在第一次调用时加载、结果缓存在 ctx;读不到的模板不进表并告警
# (缓存住了,以后各帧不再重复告警);一张都读不到时缓存空表、每次都返回 None。模块级缓存(含 ctx 缓存)
# 意味着换模板文件要重启 MCP server 才生效。


def ensure_tool_band_templates(ctx: SrContext) -> dict[str, MatLike] | None:
    """材料带道具模板 → {道具名: 灰度图,原尺寸}。一张都读不到 → None。
    结果缓存在 ctx.cw_tool_band_grays。"""
    grays = getattr(ctx, 'cw_tool_band_grays', None)
    if grays is None:
        grays: dict[str, MatLike] = {}
        for tmpl_id, name in _TOOL_BAND_TMPL.items():
            ti = ctx.template_loader.get_template(_MISC_TMPL_DIR, tmpl_id)
            gray = ti.gray if ti is not None else None
            if gray is None:
                log.warning(f'[cw] 材料带道具模板读不到(cw_others/{tmpl_id}):{name} 不进匹配池')
                continue
            grays[name] = gray
        ctx.cw_tool_band_grays = grays
    return grays or None


#: 穿着状态的骇客改件模板:模板 id(cw_others 下的子目录名)→ 装备注册表里的规范名。
_WORN_HACK_TMPL: dict[str, str] = {
    'hack_mod_data_copier': '数据拷贝仪',
    'hack_mod_cool_shades': '炫酷墨镜',
}
#: 左上角骇客改件认出的最低分(TM_CCOEFF_NORMED):标定 = 同一批备战帧 29 个真命中 0.995-1.000
#: (数据拷贝仪 19 帧 0.995-1.000、炫酷墨镜 10 帧 1.000),约两千个无骇客改件的卡片角/空槽/带另一件的角
#: 最高 0.535;0.80 取两堆中间,真命中离它 ≥0.19、其余离它 ≥0.26。换了模板必须重做标定。
_WORN_HACK_MIN: float = 0.80
#: 左上角图标试的尺度档:图标约 31×28,模板原尺寸入库,±6% 覆盖渲染抖动。
_WORN_HACK_SCALES: tuple[float, ...] = (0.94, 0.97, 1.0, 1.03, 1.06)


def ensure_worn_hack_templates(ctx: SrContext) -> dict[str, MatLike] | None:
    """穿着状态的骇客改件模板 → {装备名: 灰度图,原尺寸}。一张都读不到 → None。
    结果缓存在 ctx.cw_worn_hack_grays。"""
    grays = getattr(ctx, 'cw_worn_hack_grays', None)
    if grays is None:
        grays: dict[str, MatLike] = {}
        for tmpl_id, name in _WORN_HACK_TMPL.items():
            ti = ctx.template_loader.get_template(_MISC_TMPL_DIR, tmpl_id)
            gray = ti.gray if ti is not None else None
            if gray is None:
                log.warning(f'[cw] 穿着状态骇客改件模板读不到(cw_others/{tmpl_id}):{name} 不进匹配池')
                continue
            grays[name] = gray
        ctx.cw_worn_hack_grays = grays
    return grays or None


#: below-avatar 小图标实机裁片替换表:模板 id(cw_others 子目录)→ 装备注册表规范名。
#: 官方平面图满底无透明边距的装备,below ~32px 小图标 TM 结构性错配(峰分与尖锐度进不了第一读,
#: 格子读空,例证 2026-12 信心注入器:全库最高 0.49/尖锐度 0.17,过不了 0.58/0.20 双门),
#: below 读链对这类装备改用实机裁片;装备栏(~70px)与合成浮层仍用官方图。只收实机确认读空的装备。
_BELOW_ICON_TMPL: dict[str, str] = {
    'equip_below_confidence_injector': '信心注入器',
}
#: 判别力(34px 实机裁片当模板,probes 离线实测):同件异帧 1.000、跨排 0.801、异件格最高 0.518;
#: 官方平面图在故障格上全体低分(中位 0.383),降信任线只会误名,不改线。换了模板必须重做标定。


def ensure_below_icon_tmpl(ctx: SrContext) -> dict[str, MatLike]:
    """below-avatar 小图标实机裁片 → {装备名: 灰度图,原尺寸}(模板 id 见 ``_BELOW_ICON_TMPL``)。
    一张都读不到 → 空表。结果缓存在 ctx.cw_below_icon_grays。"""
    grays = getattr(ctx, 'cw_below_icon_grays', None)
    if grays is None:
        grays: dict[str, MatLike] = {}
        for tmpl_id, name in _BELOW_ICON_TMPL.items():
            ti = ctx.template_loader.get_template(_MISC_TMPL_DIR, tmpl_id)
            gray = ti.gray if ti is not None else None
            if gray is None:
                log.warning(f'[cw] below 图标实机模板读不到(cw_others/{tmpl_id}):{name} 沿用官方平面图')
                continue
            grays[name] = gray
        ctx.cw_below_icon_grays = grays
    return grays


def merge_below_icon_tmpl(ctx: SrContext, tmpl_grays: dict[str, MatLike]) -> dict[str, MatLike]:
    """below 模板库叠上实机裁片替换:同键覆盖、库中没有的键不新加(调用方缩窄模板库时维持缩窄口径)。
    返回新字典,不改传入的库(它是 ctx 缓存对象,合成浮层等别的消费方共用同一份)。"""
    overrides = ensure_below_icon_tmpl(ctx)
    if not overrides:
        return tmpl_grays
    merged = dict(tmpl_grays)
    for name, gray in overrides.items():
        if name in merged:
            merged[name] = gray
    return merged


def read_worn_hack_mods(screen: MatLike, tmpl_grays: dict[str, MatLike],
                        corner_rects: list[tuple[int, Rect]]) -> dict[int, str]:
    """卡片左上角的骇客改件 → {槽号: 装备名}。没认出的槽不在返回里。
    每个搜索矩形里,对每张模板按 ``_WORN_HACK_SCALES`` 各比一次取最高分;不低于 ``_WORN_HACK_MIN``
    的槽报那件装备,几张模板都过线时取分最高的(通道口径:输入是 RGB 画面)。
    ``corner_rects`` = ``[(槽号, 卡片矩形)]``,搜索矩形由调用方经 ``cw_identity_obs.avatar_to_hacker_corner``
    从卡片矩形推出。"""
    scaled: list[tuple[str, MatLike]] = []
    for name, tg in tmpl_grays.items():
        th, tw = tg.shape
        for s in _WORN_HACK_SCALES:
            nw, nh = max(8, int(round(tw * s))), max(8, int(round(th * s)))
            scaled.append((name, cv2.resize(tg, (nw, nh), interpolation=cv2.INTER_AREA)))
    h, w = screen.shape[:2]
    out: dict[int, str] = {}
    for slot, rect in corner_rects:
        x1, y1, x2, y2 = rect.x1, rect.y1, rect.x2, rect.y2
        cx1, cy1, cx2, cy2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
        if cx2 <= cx1 or cy2 <= cy1:
            continue
        crop = cv2.cvtColor(screen[cy1:cy2, cx1:cx2], cv2.COLOR_RGB2GRAY)
        best_name, best_score = '', -1.0
        for name, tg in scaled:
            th, tw = tg.shape
            if th >= crop.shape[0] or tw >= crop.shape[1]:
                continue
            score = float(np.nan_to_num(cv2.matchTemplate(crop, tg, cv2.TM_CCOEFF_NORMED), nan=-1.0).max())
            if score > best_score:
                best_name, best_score = name, score
        if best_score >= _WORN_HACK_MIN:
            out[slot] = best_name
    return out
