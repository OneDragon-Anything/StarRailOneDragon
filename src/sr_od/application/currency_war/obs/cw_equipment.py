"""cw_equipment 装备视觉识别(**手维护,非生成**)。

数据模型(Equipment / EQUIPMENTS / get_equip)在 ``cw_equipment_data``
(生成器 = ``skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py``;该生成文件为单一源)。
本文件含:装备区**逐格分类**(``read_equips_cached`` 先认「装备追踪中」标签选网格、再调 ``read_equip_grid``;
``read_equips`` / ``read_equip_count``)与穿戴装备 TM 识别(``read_equipped_below``:头像下方小图标,第一读 + 挡法补读,读不清报 ``EQUIP_UNKNOWN``)。
**拆分目的(R16 P0-1)**:生成器只写 ``cw_equipment_data``,永不覆盖本文件。

装备区识别演进:全域 SIFT(单应变换天然单实例,同模板多格重复只锁一格 → 占用召回 62%)
→ **网格几何 + 逐格 TM 分类**(格几何按 28 帧真值实测标定;同模板多实例问题随逐格独立消失)。
标定与交叉核对基线:``.debug/temp/currency_war/w540_equip_grid/REPORT.md``(171 真值格)。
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
from sr_od.application.currency_war.data.cw_equipment_basic_names_data import (
    EQUIP_BASIC_NAMES,
)
from sr_od.application.currency_war.data.cw_equipment_data import (
    EQUIPMENT_ROSTER,
    EQUIPMENTS,
    Equipment,
    get_equip,
)
from sr_od.application.currency_war.kernel.cw_observe import cw_log, cw_shot

if TYPE_CHECKING:
    from one_dragon.base.geometry.rectangle import Rect
    from sr_od.context.sr_context import SrContext

# 公开 API:re-export 数据(Equipment/EQUIPMENTS/get_equip 来自 cw_equipment_data)+ 装备区逐格识别
# + 穿戴装备 TM 识别(read_equipped_below)
# __all__ 告知 ruff 这些 re-export 非 unused(F401)
__all__ = ['Equipment', 'EQUIPMENTS', 'EQUIPMENT_ROSTER', 'get_equip', 'load_equip_templates', 'read_equips',
           'read_equip_grid', 'read_equip_count', 'EquipCell', 'EquipGrid', 'EquipHit', 'equip_grid_of',
           'read_equips_cached', 'clear_equip_grid_cache', 'is_advanced_equip',
           'EQUIP_UNKNOWN', 'equip_icon_top_y', 'EquippedLog', 'write_equipped_logs',
           'load_equip_tm_grays', 'read_equipped_below', 'ensure_equip_tm_templates', 'ensure_equip_sift_templates',
           'equip_icon_dir', 'load_equip_icons_by_category']

_EQUIP_SIFT = cv2.SIFT_create()  # type: ignore[attr-defined]  # cv2 stubs 不含 SIFT(实际存在)
_EQUIP_MATCHER = cv2.BFMatcher()

# ①-a 全程 VLM 误判「装饰球体」的教训:VLM 不懂游戏,装备 icon 识别易误判。
# 装备身份以模板匹配为准;别依赖 VLM 推断游戏事实,游戏知识以用户/图鉴为准。


def _template_name(stem: str) -> str:
    """图标文件名 → 装备名。图标文件名可以是装备名,也可以是它的别名(装备名带符号时用别名当文件名);
    认装备、报读数一律用装备名,所以加载模板时就把键换成装备名。文件名不在装备表里(测试里故意放的)照原样用。"""
    eq = get_equip(stem)
    return eq.name if eq is not None else stem


#: 读装备图标时,透明的地方压平在这个颜色上(RGB)。= 游戏里装备图标底下那块深色(装备栏格子、角色卡片底部)。
#: 图标库里简易装备这类图的透明部分占画布两到五成:压在这个颜色上,实机装备栏的格子对得上(名字分 0.98–0.99);
#: 压在中性灰上对不上(0.43–0.96,过不了名字可信线)。值取自早期从游戏画面里裁下来的简易装备图标。
_EQUIP_ICON_BACKGROUND: tuple[int, int, int] = (26, 23, 43)


def read_equip_icon(path: Path) -> MatLike | None:
    """读一张装备图标 → RGB,原尺寸不缩放;读不出 → None。

    图标库里放的是原图,带透明通道的原样存。透明的地方在这里压平在 ``_EQUIP_ICON_BACKGROUND`` 上
    (直接丢掉透明通道,露出的是文件里透明处碰巧存的底色,和实机格子对不上)。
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
    """加载装备模板库(``<名>.png`` → SIFT 关键点/描述子)。

    模板库是单 png(非 ``<id>/raw.png`` 结构),读图(见 ``read_equip_icon``)→ gray → SIFT。
    返回 ``{name: (gray, keypoints, descriptors)}``(同 ``load_avatar_templates`` 结构);``name`` 是装备名
    (文件名是别名时已换成装备名,见 ``_template_name``)。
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
    """装备图标库目录(``assets/template/cw_equip``)。一张 ``<模板名>.png`` 对一条装备,或者对共用这一张的几条
    (模板名 = 其中类别不带角标那一条的装备名或别名,哪几条共用见注册表的 ``template``);原图,原尺寸入库,原样存。

    装备的图标只住这一处:认装备栏、认穿戴装备、开拓商店认「是不是列车改件」都从这里取图,别处不另存一份。
    共用一张图的几条,认出这张图的名字以后再按角标分是哪一条(``_resolve_shared_template``)。
    """
    return get_project_root() / 'assets' / 'template' / 'cw_equip'


# ===== 装备区固定网格(格心 = 1080p 绝对坐标;事前算好写成常量,读的时候只选一套,不推算位置)=====
# 格距与行距都是 75(28 帧真值实测标定;plaza 模板素材的 ~98px 是素材尺寸,非格距)。
# 每格 = (行, 列, 格心 x, 格心 y):行 0 = 材料带,三列(列号 0/1/2 左→右,x 1693/1768/1843),
# 格心 y 160;行 1–6 = 其下的装备行,两列(列号 1/2,x 1768/1843),首个装备行格心 y 247。
# 两套网格只差上下位置:右上「装备追踪中」标签在场时整栏下移 24——下移量取自两帧实测量
# (标签后带头像的、不带头像的各一帧,两帧下移量相同)。
EquipSlots = tuple[tuple[int, int, int, int], ...]
#: 一套网格 = (材料带的格子, 装备区的格子),两段都按栏内填充顺序排好。
EquipGrid = tuple[EquipSlots, EquipSlots]
#: 原位网格(右上没有「装备追踪中」标签)。填充顺序(用户口述·权威;知识档 equipment_mechanics.md §5):
#: 材料带右→左;装备区右列自上而下、再左列自上而下。栏内无空洞,所以读的时候每段遇首空即停。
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
#: 「装备追踪中」标签的建档区域(画面档里的 OCR 区域)。标签后的头像个数不同,文字的横向位置
#: 跟着变(实测不带头像时文字在 x 1727–1826,三个头像时在 x 1647–1748),区域按头像 0–5 个的范围建。
_EQUIP_TRACKING_SCREEN: str = '货币战争-备战'
_EQUIP_TRACKING_AREA: str = '标识-装备追踪中'
_EQUIP_PATCH: int = 56                                 # 逐格裁片半宽(TM 搜索窗;容纳 ±~20px 格心抖动)
#: 尺度档的标定基准:模板宽 98 像素时的缩放比。模板按原尺寸入库、宽度不保证统一,
#: 缩放时按每张模板自己的宽度折算(模板宽 128 的乘 98/128),见 ``_scaled_template_cache``、``_resized_templates``
#: 和合成浮层的 ``_best_template_score``。
_EQUIP_TM_BASE_WIDTH: float = 98.0
# TM 尺度档:icon 实际 ~70px / 基准宽 98px → 基准 ~0.71;快档覆盖常规,慢档兜异常渲染
_EQUIP_SCALES_FAST: tuple[float, ...] = (0.66, 0.70, 0.74)
_EQUIP_SCALES_FULL: tuple[float, ...] = tuple(round(0.60 + 0.02 * i, 2) for i in range(10))
# 占用阈值:28 帧真值实测占用格最低 0.659 / 空格最高 0.584,0.62 取中留双向余量
_EQUIP_OCC_THR: float = 0.62


#: 装备区一件的读数 ``(名字, 格心坐标, 分数, 角标, 候选)``,给消费方用的形态(:func:`read_equips` / :func:`read_equips_cached`
#: 的返回元素)。分数 = 模板匹配响应乘 100 取整;角标 = 图标右下角认出的角标名,见 :class:`EquipCell` 的 ``badge``;
#: 候选 = 分不出是共用同一张图的哪一条时,可能是哪几条,见 ``may_be``。
#: 材料带的格子和旧路径(``_read_equips_sift``)不认角标也不选名字,角标恒为空字符串、候选恒为空元组。
EquipHit = tuple[str, tuple[int, int], int, str, tuple[str, ...]]


@dataclass
class EquipCell:
    """装备区一格的识别结果(15 槽全量返回;占用/空两态)。

    坐标系:``row`` = 物理行,0 = row1 材料堆叠带(带数量数字),1-6 = 其下装备行(自上而下);
    ``col`` = 物理列 0-2(左→右);row1 合法列 = 0/1/2,装备行合法列 = 1/2(左列无格)。
    ``cx/cy`` = 格心 1080p 绝对坐标(TM 峰心,非名义格点)。

    前置契约:输入必须是干净备战画面(调用方经建档画面判定保证,面板遮挡态各有
    独立建档、不会命中备战)——读数链不做画面状态判断,遮挡帧不进本管线。
    """
    row: int
    col: int
    cx: int
    cy: int
    #: 占用 = 模板规范名;空 = None;认不出名字、只认出角标的占用格 = ``EQUIP_UNKNOWN``(它的 ``score`` 是不到占用线的
    #: 最高响应,没有参考价值)。
    name: str | None
    score: float          # TM 最高响应(TM_CCOEFF_NORMED);占用判定阈 = _EQUIP_OCC_THR
    count: str | None = None  # row1 堆叠数量('1'-'5'/'∞');仅 read_equip_count 填充
    #: 图标右下角认出的角标名(``_EQUIP_CORNER_BADGES`` 的键);没认出 = 空字符串。只认角标、不看名字,
    #: 给看读数的一方参考;材料带不认,恒为空字符串。
    badge: str = ''
    #: 这件装备和别的装备共用一张图、按角标分不出是哪一条的时候(``name`` 是 ``EQUIP_UNKNOWN``):可能是哪几条,按名字排序;
    #: 分得出、或者不共用图 = 空元组。只有装备行的格子会有;材料带恒为空元组。
    may_be: tuple[str, ...] = ()
    #: 1 基槽位号(按栏内填充顺序:1..3 材料带右→左,4..15 装备区右列上→下再左列上→下;0 表示未填)。
    slot: int = 0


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
# 有的装备图标右下角压着一个白色小角标:阿哈装备带一张白色笑脸面具,星核猎手羁绊发的剧本装备带一个白色方块(和官方攻略广场上
# 星核猎手羁绊的图标是同一张图),列车改件带一个白色三瓣形,骇客改件带一个白色月牙。
# 这里只管两件事:认出角标、按角标名报出去。角标是哪个基础名称的记号,单一源 = 基础名称名录
# (data/cw_equipment_basic_names_data 的 EquipBasicName.badge),别在这里写「带某个角标 = 能穿 / 是哪个类别」的判断。
# 角标压住图标的一角,带着它认名字分数会掉(以太钻头带着面具 0.66,贴着占用线;盖掉 0.88),所以认出角标的格子
# 先把角标盖掉再认名字。认不出名字的装备,认出角标就知道这一格有东西,照样报出来。
# 认法:图标右下角一带取白色像素(三个通道都不低于 ``_EQUIP_CORNER_WHITE``)成二值图;拿角标图的形状(透明通道)缩到
# 几种宽度,在这一带上做归一化相关,最高分过 ``_EQUIP_CORNER_MIN`` 才算认出;几种角标里取分最高的那种。
#: 角标图所在的目录(白色图形 + 透明底,只用透明通道当形状)。
_EQUIP_CORNER_DIR: Path = Path('assets') / 'template' / 'cw_equip_corner'
#: 认的几种角标:键 = 报出去的角标名(基础名称名录按这个名字对上基础名称),值 = 角标图的文件名。每种都有实机样本:欢愉 = 武装箱弹窗的
#: 候选装备和装备栏里的格子;星核猎手 = 装备栏里的斩首行动、流星飞翼、天基轨道炮、虫洞掘进钻头、很硬的甲、反重力皮靴;
#: 三瓣形(圆脑袋、头顶三叉、两边各伸一只手)= 装备栏里的领航旗帜;月牙(月牙加三个小方块)= 装备栏里的数据拷贝仪、
#: 病毒防火墙、破解芯片(存档里带它的格子都是骇客改件);白勾(一个 V 形,顶上一个小方块)= 角色卡片下「后排7槽-佩佩」
#: 前排 1 中间那件装备,它是选名专用的(见 ``_EQUIP_SELECTOR_BADGES``)。
#: 三瓣形和官方攻略广场上全部羁绊的图标逐个比过形状,和哪个都不像(开拓银轨的图标是另一张图):它是列车改件的记号,不是羁绊图标。
#: 黄金大饭店的角标图(文件「未实证角标-3」)还没有实机样本,没放进来看。
_EQUIP_CORNER_BADGES: dict[str, str] = {
    '欢愉': '阿哈.png',
    '星核猎手': '星核猎手.png',
    '三瓣形': '三瓣形.png',
    '月牙': '月牙.png',
    '白勾': '白勾.png',
}
#: 选名专用的角标:不在装备栏第一遍找角标的范围里,只在认出一件装备的名字以后、要在共用同一张图的几条装备之间
#: 分出是哪一条时才找。白勾的形状只是一条折线,每一格都找误认面大;它的图取自角色卡片下一件装备的实机格子,原尺寸 12x11 像素。
#: 角标和类别的对应不在这里,在基础名称名录。
_EQUIP_SELECTOR_BADGES: frozenset[str] = frozenset({'白勾'})
#: 试的角标宽度(像素)。实机量到的角标宽 19–25 像素,两头各多试几像素。
_EQUIP_CORNER_WIDTHS: tuple[int, ...] = tuple(range(16, 30))
#: 白勾在角色卡片下的图标上试的宽度(像素)。角色卡片下的图标约 34 像素宽,实机量到勾宽 12,两头各多试几像素。
#: 装备栏里白勾用 ``_EQUIP_CORNER_WIDTHS``(装备栏里别的角标实机量到宽 19–25;白勾在装备栏没有样本,按同一套)。
_EQUIP_CHECK_WIDTHS: tuple[int, ...] = tuple(range(8, 19))
_EQUIP_CORNER_WHITE: int = 190
#: 认出的最低分(归一化相关)。实机备战画面普查(回归样本见 sr-od-test ``test_cw_equipment.py`` 的 ``_BAR_EXPECT``):
#: 四种角标在带它的格子上最低 0.79,在别的格子(读出东西的和空格)里最高 0.56,0.75 取在两堆中间。
#: 每种角标的实机样本都很少(一到六件装备):同一种角标在别的装备上是不是同一个大小,样本不多。
_EQUIP_CORNER_MIN: float = 0.75
#: 白勾认出的最低分(归一化相关),和别的角标分开定:别的角标在带它的格子上最低 0.79,白勾贴在装备上以后被底图的亮处挤着,
#: 最低只有 0.75。标定只用本赛季存档的备战画面。没有白勾的地方:装备栏两套网格全部格子的窗口 9570 个最高 0.531,
#: 角色卡片下读出图标的位置里进阶装备(选名只在这类装备上跑)680 个最高 0.561(全部装备 1051 个位置最高 0.624)。
#: 带白勾的地方:角色卡片下的实机格子 0.939;把白勾贴到进阶装备上,装备栏大小 36 件里右下角不发白的 33 件最低 0.752,
#: 角色卡片下大小(模拟)不发白的 34 件最低 0.671。0.65 取在两堆中间。回归样本见 sr-od-test ``test_cw_equipment.py``。
_EQUIP_CHECK_MIN: float = 0.65
#: 找角标的范围,相对给定中心的 ``(左, 上, 右, 下)``,右、下不含(和切片的写法一致)。角标在图标右下角,图标约 70 像素宽。
#: 右、下留到 +48 / +54 而不是刚好盖住角标:网格里写的格心比图标真正的中心偏上 1–10 像素(越靠下的行偏得越多),
#: 认不出名字的格子只能按网格格心找,最下面一行的角标下沿到 +54 才落得进来(存档里第 6 行的三个角标,范围到 +40 时
#: 分数只有 0.61–0.64,到 +54 是 0.88–0.91)。左、上和右、下的余量都够不着邻格的角标:下一行在 75 像素以外,
#: 左邻格的角标在它自己的右下角。存档备战画面里(读出东西的格子和空格都算)这个范围内不到线的最高分 0.56。
_EQUIP_CORNER_ROI: tuple[int, int, int, int] = (-4, -4, 48, 54)
#: 盖角标时涂的颜色(灰度,= 装备栏格子的底色)和框外再放宽的像素数。
_EQUIP_CORNER_FILL: int = 22
_EQUIP_CORNER_COVER_PAD: int = 2
#: 靠角标才知道有东西的格子,盖掉角标后认出的名字至少要比第二名高多少(归一化相关分之差)。存档的备战画面里(逐格看图
#: 核对过):靠角标认出的真名字只有一件(反重力皮靴,0.72,领先 0.38);模板库里没有的装备盖掉角标后碰上的名字领先
#: 都不到 0.07(一面盾牌被认成光能盾牌 0.65,领先 0.01–0.06;一件卡带 0.61,领先 0.02)。0.20 取在两堆中间。
_EQUIP_BADGE_NAME_LEAD: float = 0.20
#: 角标形状模板的缓存,每个宽度档一份(键 = 宽度档)。
_CORNER_BADGE_SHAPES: dict[tuple[int, ...], dict[str, list[tuple[int, np.ndarray]]]] = {}


def _corner_badge_shapes(widths: tuple[int, ...] = _EQUIP_CORNER_WIDTHS) -> dict[str, list[tuple[int, np.ndarray]]]:
    """各种角标在给定宽度档上的形状模板 ``{角标名: [(宽度, 0 到 1 的浮点形状图), ...]}``:第一次用的时候加载,
    以后复用(每个宽度档各缓存一份);某张角标图缺失或读不出透明通道 → 这一种不认(不在返回的字典里)。

    角标图按原样读(保留透明通道;这里只取透明通道当形状,颜色通道不往外传),裁到图形的外接框,再按 ``widths`` 各缩一份。
    重复加载结果相同,多线程同时调也无害。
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

    取这一带的白色像素(三个通道都不低于 ``_EQUIP_CORNER_WHITE``)成二值图,拿每种角标的形状缩到 ``widths`` 里的各种宽度,
    在这一带上做归一化相关,每种角标取最高分,过线(``_badge_min``)的才返回。

    :param screen: 备战画面截图(RGB,1080p)。
    :param cx, cy: 图标中心的全图坐标。
    :param roi: 找的范围,相对中心的 ``(左, 上, 右, 下)``,右、下不含(和切片的写法一致);靠画面边缘时按画面裁。
    :param widths: 试的角标宽度(像素),和 ``roi`` 所在的位置配套:装备栏的格子用 ``_EQUIP_CORNER_WIDTHS``,
        角色卡片下的小图标用 ``_EQUIP_CHECK_WIDTHS``。
    :param names: 找哪几种角标;没登记角标图、角标图读不出的种类找不到。
    :return: 每项 ``(角标名, 分数, 角标的框 (x1, y1, x2, y2))``,框含端点、全图坐标。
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
    """装备栏一格的图标右下角有没有认得的角标(选名专用的角标不在这里找,见 ``_EQUIP_SELECTOR_BADGES``)。

    :param screen: 备战画面截图(RGB,1080p)。
    :param cx, cy: 图标中心的全图坐标。
    :return: 有 → ``(角标名, 角标的框 (x1, y1, x2, y2))``,框含端点、全图坐标;没有 → None。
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
        for equip in EQUIPMENTS.values():
            if equip.template:
                by_template.setdefault(equip.template, []).append(equip.name)
        _TEMPLATE_PEERS = {n: tuple(sorted(names)) for names in by_template.values() for n in names}
    return _TEMPLATE_PEERS.get(name, (name,))


#: 角色卡片下找角标的范围,相对图标中心的 ``(左, 上, 右, 下)``,右、下不含。图标约 34 像素宽;实机量到勾相对图标中心在
#: 横向 +2 到 +13、纵向 +3 到 +13:右、下各留约 9 像素,左、上各留 4 像素。
_EQUIP_WORN_CORNER_ROI: tuple[int, int, int, int] = (-4, -4, 22, 22)


def _check_visible(screen: MatLike, cx: int, cy: int, roi: tuple[int, int, int, int],
                   blocked_boxes: tuple[tuple[int, int, int, int], ...]) -> bool:
    """图标的一角看得清不清:窗口整个落在画面里,并且「角标可能落在的那一块」没被别的框压住。

    角标可能落在的那一块 = 窗口里横向从中心起、纵向从中心下方 2 像素起到窗口右下角(实机量到勾相对图标中心在横向 +2 到 +13、
    纵向 +3 到 +13)。不拿整个窗口去比:数量数字贴在图标左下角,一位数的数字框右缘最多到中心左 6 像素(框的左缘在图标左缘
    左 1 像素、一位数字最宽 13 像素),外扩 2 像素以后离中心还有 4 像素;拿整个窗口比的话,窗口左缘在中心左 4 像素,
    图标位置稍偏就把好格子判成看不清。两位数、∞ 的数字框宽得多,才压得到那一块。

    :param blocked_boxes: 不许压到那一块的框的全图坐标 ``(x1, y1, x2, y2)``,含端点。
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
    """一件装备和别的装备共用同一个模板时,按图标角上的角标定这一格是哪一条。

    只在 ``_template_peers(name)`` 多于一个时调用。同组各条的类别角标从基础名称名录读,这里不写「带某个角标 = 是哪个类别」。

    :param screen: 备战画面截图(RGB,1080p)。
    :param cx, cy: 图标中心的全图坐标。
    :param roi: 找角标的范围,相对中心的 ``(左, 上, 右, 下)``,右、下不含。
    :param widths: 试的角标宽度(像素),和 ``roi`` 所在的位置配套(见 ``_find_badges_in``)。
    :param name: 认出的装备名,同组里哪一条的名字都行。
    :param blocked_boxes: 不许压到角标的框的全图坐标,压到了就当看不清(见 ``_check_visible``)。
    :return: ``(装备名, 角标名, 定没定)``。看不清 → ``(EQUIP_UNKNOWN, '', False)``,看不清就不找(压上来的东西里白色的部分
        可能凑出角标的样子);看得清时:认出同组某一条的角标 → 那一条;一种都没认出 → 类别不带角标的那一条;
        认出不止一种、或者组里没有不带角标的条 → ``(EQUIP_UNKNOWN, '', False)``。
    """
    badge_owner: dict[str, str] = {}
    base = ''
    for peer in _template_peers(name):
        equip = EQUIPMENTS.get(peer)
        basic_name = EQUIP_BASIC_NAMES.get(equip.category) if equip is not None else None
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
    """把角标在格子的灰度裁片上涂成格子底色(原地改 ``crop``),后面认名字时就不受角标影响。

    :param screen: 备战画面截图,只用来取画面大小(裁片靠画面边缘时会被截,左上角要按截过的算)。
    :param crop: 格子的灰度裁片(``_gray_crop(screen, cx, cy)`` 的结果)。
    :param box: 角标的框(全图坐标,含端点),四周再放宽 ``_EQUIP_CORNER_COVER_PAD`` 像素。
    :param cx, cy: 裁这一片时用的格心(全图坐标)。
    """
    h, w = screen.shape[:2]
    ox, oy = max(0, cx - _EQUIP_PATCH), max(0, cy - _EQUIP_PATCH)
    pad = _EQUIP_CORNER_COVER_PAD
    x1, y1 = max(0, box[0] - pad - ox), max(0, box[1] - pad - oy)
    x2, y2 = min(w - ox, box[2] + pad - ox), min(h - oy, box[3] + pad - oy)
    crop[y1:y2 + 1, x1:x2 + 1] = _EQUIP_CORNER_FILL


def _classify_grid(screen: MatLike, scaled: dict[float, list[tuple[str, np.ndarray]]],
                   grid: EquipGrid, tmpl_names: set[str]) -> list[EquipCell]:
    """按网格逐格分类,两段各自遇首空即停(填充顺序与剪枝理由见 ``_EQUIP_GRID_NORMAL``)。

    材料带只匹配**工具模板子集**(注册表 category='工具';全库分类与穿戴
    决策都不涉及消耗品,子集 ~10 模板 vs 全库 157)——owned 全量快照仍含工具
    (采集写端契约不变,快照消费 cells 的 name 集合)。装备行的格子每格都认一遍角标
    (``_find_corner_badge``):认出的格子盖掉角标再认名字、留分高的那份,``EquipCell.badge`` 记角标名。
    认不出名字、但认出角标的格子说明里面有装备:记成 ``EQUIP_UNKNOWN``、接着往后读(不然它后面的格子都读不到);
    名字和角标两样都没有的格子才算空。靠角标才知道有东西的格子,名字要领先第二名 ``_EQUIP_BADGE_NAME_LEAD``
    才算认出来,不然同样记成 ``EQUIP_UNKNOWN``。
    认出名字、并且这件装备和别的装备共用一张图时,再按角标分出是哪一条(``_resolve_shared_template``);分不出记成
    ``EQUIP_UNKNOWN``,``may_be`` 放同组的全部装备名。
    """
    tool_names = {n for n in tmpl_names if _registry_category(n) == '工具'}
    tool_scaled = {s: [tg for tg in scaled[s] if tg[0] in tool_names] for s in scaled}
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
            badge = ''
            if row > 0:
                # 没过占用线的格子也找角标:角标可能把分数压到占用线以下,盖掉以后才认得出这一格有装备。
                # 这种格子的名字分数不可信,位移也不可信(能偏出去几十像素),按网格给的格心找角标。
                ax, ay = (cx + dx, cy + dy) if by_name else (cx, cy)
                found = _find_corner_badge(screen, ax, ay)
                if found is not None:
                    badge, box = found
                    _cover_corner_badge(screen, crop, box, cx, cy)
                    covered = _classify(crop, pool)
                    if covered[1] > score:
                        name, score, dx, dy = covered
            if not by_name:
                # 这一格有东西是靠角标才知道的。盖掉角标以后名字分数过了占用线还不够:模板库里没有的装备,盖掉角标后
                # 也能碰上一件分数刚过线的模板(实机:带月牙角标的一面盾牌 0.65,只比第二名高 0.06;靠角标认出的真名字
                # 最低 0.72、比第二名高 0.38)。名字要领先第二名 ``_EQUIP_BADGE_NAME_LEAD`` 才算认出来,不然报 unknown——
                # 报错名字会让对局状态里多出一件没有的装备,比读不出名字更糟。
                if not badge:
                    break   # 填充序首空 → 其后必空(剪枝;异常由装备期望态对账暴露)
                if score < _EQUIP_OCC_THR or score - _best_of_others(crop, pool, name) < _EQUIP_BADGE_NAME_LEAD:
                    # 模板库里没有它。名字分数不可信,位移也不可信:格心按网格给的算。
                    name, dx, dy = EQUIP_UNKNOWN, 0, 0
            may_be: tuple[str, ...] = ()
            if name != EQUIP_UNKNOWN and len(_template_peers(name)) > 1:
                # 这一件和别的装备共用一张图(认出的名字只是其中一条):按图标右下角的角标分出是哪一条。
                # 中心用认出名字时的图标中心(格心加名字的位移),白勾没有被盖掉,直接在画面上找。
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
            ))

    tool_slots, equip_slots = grid
    _scan(tool_slots, tool_scaled, 1)
    _scan(equip_slots, scaled, 4)
    return cells


def _registry_category(name: str) -> str:
    """模板名 → 注册表 category(未登记 = 空串)。"""
    from sr_od.application.currency_war.data.cw_equipment_data import get_equip
    eq = get_equip(name)
    return eq.category if eq is not None else ''


#: 算「进阶」的装备类别:进阶装备,和由进阶装备升级成的特权装备(特权赋予卡、融合召唤的卡面原文:
#: 「使进阶装备变为对应的特权装备」「2 件相同进阶装备合成为对应的特权装备」)。简易装备、星徽、改件、宝钻都不算。
_ADVANCED_CATEGORIES: frozenset[str] = frozenset({'进阶装备', '特权装备'})


def is_advanced_equip(equip: Equipment | None) -> bool:
    """这件装备算不算进阶:类别是进阶装备或特权装备。名字没登记(传 None)不算。"""
    return equip is not None and equip.category in _ADVANCED_CATEGORIES


def read_equip_grid(screen: MatLike,
                    templates: dict[str, tuple[MatLike, tuple, np.ndarray]],
                    grid: EquipGrid) -> list[EquipCell]:
    """装备区**逐格分类**:按给定网格逐格 TM 全库 → 占用格集(各段至首空格)。

    **前置契约(外层判干净)**:输入必须是干净备战画面——无任何面板/浮窗/overlay
    遮挡,由调用方经建档画面判定保证(``货币战争-备战`` id_mark 含右下「出战」按钮,
    恰被角色详情面板覆盖,面板态天然识别不成备战;角色详情/装备详情/装备浮窗/
    开商店各有独立建档)。读数链内不做任何画面状态判断。

    网格是固定常量,由调用方按右上角有没有「装备追踪中」标签选好(``equip_grid_of``);
    本函数只按给定网格读,不推算网格位置。装备栏空着时两段的首格都不占用,返回空列表。

    同模板多实例问题随逐格独立消失(全域 SIFT 单应只锁一格,是旧实现 62% 召回的根因)。
    扫描按栏内填充序、首空格即停(填充规律见 ``_EQUIP_GRID_NORMAL``)。
    占用格低分时全尺度回扫一次(个别渲染态快档 < 阈、慢档过阈;实测 精密拆装扳手 依赖此兜底)。

    :param screen: 干净备战画面截图(RGB,1080p;``cv2_utils.read_image`` 约定)。
    :param templates: ``load_equip_templates`` 结果(只用其 gray,复用同一份缓存)。
    :param grid: 用哪套网格(``_EQUIP_GRID_NORMAL`` 或 ``_EQUIP_GRID_TRACKING``)。
    :return: 占用格 ``EquipCell`` 列表(按填充序,至首空格;空格不返回——
        消费方按 name 计数/遍历,无需空格槽位)。

    纯读(不写 session/全局;``_SCALED_CACHE`` 是只读资源缓存),可进认一遍 / op。
    """
    scaled = _scaled_template_cache(templates)
    return _classify_grid(screen, scaled, grid, set(templates))


def equip_grid_of(ctx: SrContext, screen: MatLike) -> EquipGrid:
    """按右上角有没有「装备追踪中」标签选装备区网格:有 → 下移网格;没有 → 原位网格。

    标签文字走全图 OCR 后按建档区域过滤(不先裁剪:紧裁会让文字检测器漏字),同帧的
    OCR 结果框架有缓存。建档区域没配置时框架会告警,这里按「没有标签」处理。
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


#: 装备区读数缓存:同一张图只读一次。同一次读屏里,认一遍备战画面和装备库存刷新原语读的
#: 可能是同一张图——认标签和逐格分类各做一次就够。键 = (帧内容指纹, 模板指纹),
#: 值 = 占用格列表;条目只存结果、不存帧;超过上限时最旧的先淘汰。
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
                            ) -> list[EquipCell]:
    """装备区占用格 ``list[EquipCell]``(按填充序,每格带 1 基 ``slot`` 1..15;同一张图+同一份模板只读一次)。"""
    key = (hashlib.md5(np.ascontiguousarray(screen).tobytes()).hexdigest(),
           _templates_fingerprint(templates))
    with _EQUIP_GRID_CACHE_LOCK:
        cached = _EQUIP_GRID_CACHE.get(key)
        if cached is not None:
            _EQUIP_GRID_CACHE.move_to_end(key)
            return list(cached)
    cells = read_equip_grid(screen, templates, equip_grid_of(ctx, screen))
    with _EQUIP_GRID_CACHE_LOCK:
        _EQUIP_GRID_CACHE[key] = cells
        _EQUIP_GRID_CACHE.move_to_end(key)
        while len(_EQUIP_GRID_CACHE) > _EQUIP_GRID_CACHE_MAX:
            _EQUIP_GRID_CACHE.popitem(last=False)
    return list(cells)


def read_equips_cached(ctx: SrContext, screen: MatLike,
                       templates: dict[str, tuple[MatLike, tuple, np.ndarray]],
                       ) -> list[EquipHit]:
    """装备区 owned 件 ``[(名字, 格心坐标, 分数, 角标, 候选)]``(:class:`EquipHit`;按置信降序;口径同 ``read_equips``)。

    认「装备追踪中」标签选网格(``equip_grid_of``)、按网格读一遍(``read_equip_grid``)。
    这两步只取决于帧内容和模板(都是纯读),所以按这两样做键缓存:同一张图、同一份模板只读一次。
    """
    return _hits(read_equip_cells_cached(ctx, screen, templates))


# ===== row1 数量数字 OCR(两级管线;手法同源 cw_observation._ocr_upscaled / cw_faction_obs._read_badge_digit)=====
# row1 材料(扳手/炉/投影仪/骰子)同格堆叠,右下角白字数量(1-5 或 ∞)。
# 两级 = ① 紧裁白字 + 灰度反相(黑字白底,paddle rec 习惯)+ 6x 放大白边填充;② 失读 → 低阈掩码形状变体重试。
# 数量合法域 1-5 与 ∞(28 帧实测);越域读数 = 误读,按失读处理。
_EQUIP_COUNT_REGIONS: tuple[tuple[int, int, int, int], ...] = (
    (16, 48, 12, 44),   # 基准档:数字在格心右下(+16..+48, +12..+44)
    (2, 42, 2, 42),     # 左挂档:∞ 等宽字形左挂时(实测 shop_closed 精密拆装扳手 ∞)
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

    数量合法域 1-5 均不满足(4 单孔但 w/h<1;1-5 无双孔)→ 无误判源;
    兜 OCR det 对独字 ∞ 的系统性失读(实测 shop_closed ∞ 两种裁片 OCR 均空)。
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
    """读 row1 一格的堆叠数量数字(``'1'-'5' | '∞'``;失读返 None,不硬判)。

    :param ctx: 提供 ``ctx.ocr_service.get_ocr_result_list``(真 OCR 引擎;测试可注入 mock)。
    :param cx, cy: 占用格心(``EquipCell.cx/cy``,TM 峰心)。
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
    """装备区 owned icon ``[(名字, 格心坐标, 分数, 角标, 候选)]``(:class:`EquipHit`;按置信降序)。

    默认区域(= 装备区标准格 ``(1620,90,1918,710)``)走**逐格分类**(``read_equip_grid``):
    网格由调用方给(``grid``),没给就报错——网格该选哪套取决于右上角有没有「装备追踪中」
    标签,本函数不认标签;要先认标签再读、并且同一张图只读一次,用 ``read_equips_cached``。
    逐格分类的召回经 28 帧真值交叉核对(171/171、零误检);第三元素语义由 SIFT inliers
    改为 ``int(score*100)``(同为置信度量,消费方仅用于排序)。row1 材料格与装备格一并列出。
    模板库里没有的装备认不出名字,但认出角标的照样列出来,名字是 ``EQUIP_UNKNOWN``、第四个元素是角标。
    认出名字、但这件装备和别的装备共用一张图而分不出是哪一条的,名字是 ``EQUIP_UNKNOWN``、第五个元素是候选。

    **非默认 equip_rect 走全域 SIFT 旧路径**(``_read_equips_sift``,行为不变)——
    任意区域/任意模板子集的调用方(如 cw_node_obs 奖励区三钻)依赖 SIFT 语义,网格几何不适用;
    旧路径不认角标也不选名字,第四个元素恒为空字符串、第五个恒为空元组。

    :param min_inliers: 仅旧路径生效(SIFT RANSAC inlier 阈)。
    :param cluster_radius: 仅旧路径生效(同坐标簇聚合半径)。
    :param grid: 逐格分类用哪套网格(``_EQUIP_GRID_NORMAL`` / ``_EQUIP_GRID_TRACKING``);旧路径不用。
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
    """全域 SIFT 旧路径(逐格分类落地前的原实现;任意区域/模板子集调用方专用)。

    三处健全性:centroid 用 RANSAC inlier 子集;``cluster_radius`` 簇聚合;``min_inliers=7``。
    已知结构局限:单应变换天然单实例,同模板多格重复至多识别一格(装备区已改走逐格分类)。
    """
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
    """owned 栏**行内**跳格检测(纯函数;仅 SIFT 旧路径诊断用)。

    布局:多列网格,行内从右到左连续填充。**跳格只在行内有意义**:某行相邻 icon 的
    x 间距 > 1.8×行内中位步距 = 该行有漏检槽位。
    换行跳变(x 从左列跳回右列)不是跳格 —— 旧欧氏全局中位实现每逢跨行必误报,已废。
    ⚠️ 已知盲区(纯遥测灵敏度限制):行内恰 3 icon 且漏 1 槽时中位不稳检不出;接受现状。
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


# ===== 穿戴装备识别(below-avatar icon;multi-scale TM + 挡法补读)=====
# below-avatar icon = 角色已穿装备的小图标(头像下方)。**icon 固定 ~32px,不随装备数变**;
# SIFT patch 天花板对 32px 小 icon 失效 → multi-scale TM(98px 模板缩到 ~32px)+ NMS(同位置取最高,
# 防合成材料误匹配:滑轮鞋/折叠小刀同 icon 位置)。
# 小图标上常叠着别的东西——数量数字贴在左下角、右下角压着角标(特权装备的白勾、羁绊发的装备的角标)、卡片上的火光横穿
# 图标上沿(火光 = 千冶·刃强化「装备最多的队员」时的卡片光效)。叠住时真图标的峰分掉到 0.40–0.57,而空槽底板上的假峰
# 能到 0.64(空槽底板偏蓝时「碎星斩舰刀」的背景假峰),单看分数分不开。
# 读链因此分「第一读 → 挡法补读 → 合并」:
# ① 第一读:整张图标比一遍,峰过「矩形判空」「峰尖锐度」两道门;
# ② 挡法补读(这一格认出数量数字、或第一读的结果里有读不清的位置时才做):只拿模板上固定的一小块重比(留哪一块见
#    ``_EQUIP_MASKS``),在 5 个候选位置和每个数量数字贴着的图标位置附近找峰;
# ③ 合并去重,按布局取最大完整的一套。分数不到可信线的名字、有装备线索却读不全的格子,报 EQUIP_UNKNOWN。
# 尖锐度 = 峰值减去相关图上距峰 _EQUIP_TM_PEAK_RING 环带内的最大值——真图标是定位到 32px 小方图上的尖峰,
# 背景花纹与模板的相关是宽泛的,平移几像素分数几乎不掉。标定依据与回归样本见 sr-od-test/test/sr_od/application/currency_war/obs/test_cw_equipment.py。
_EQUIP_TM_SCALES: tuple[float, ...] = (0.30, 0.33, 0.35, 0.37)  # 98px→29-36px;icon 32-34px 随位置变(梯形视角:前排~32px/后排最右~34px)
# below-avatar icon 横排布局:icon 相对 below cx 的 offset,件数决定。
# 1件{0} / 2件{-21,+21} / 3件{-43,0,+43};候选点(5个)覆盖所有可能。
_EQUIP_CANDIDATES: tuple[int, ...] = (-43, -21, 0, 21, 43)
_EQUIP_LAYOUTS: tuple[tuple[int, ...], ...] = ((-43, 0, 43), (-21, 21), (0,))  # 3件/2件/1件,大到小(完整布局优先)
#: 读不清的占位名,不是装备名:某位置有装备但名字没认出来,或该格子有装备线索(候选位置读到峰 / 认出数量数字)却读不全。
#: 消费方按「看不清」处理。
EQUIP_UNKNOWN: str = 'unknown'
#: 第一读的峰分下限(TM_CCOEFF_NORMED)。被叠住的真图标峰分最低量到 0.40 一带,所以下限放这里;
#: 低分放进来的空槽假峰由下面两道门挡。
_EQUIP_TM_ACCEPT: float = 0.40
#: 名字可信线:第一读里峰分不到这条线的名字不报,该位置报 ``EQUIP_UNKNOWN``;挡法补读只收过线的峰。
#: 依据:已入库模板能命名的干净真图标最低峰 0.59;0.40–0.58 一段里读过对的名字,也读错过名字。
_EQUIP_TM_TRUST: float = 0.58
#: 峰尖锐度门槛(第一读与挡法补读同用)。标定(328 帧实机备战画面普查,空槽 3107 个):第一读配 0.20 时空槽零误读,
#: 放到 0.15 出 7 个空槽误读。
_EQUIP_TM_PEAK_SHARP: float = 0.20
#: 尖锐度环带的内、外半径(像素,相关图坐标系);越界处按存在部分取。全向环——纵向环 / 十字远环都把
#: 空槽假峰抬到与真图标同量级,分不开。
_EQUIP_TM_PEAK_RING: tuple[int, int] = (5, 14)
#: 矩形判空:命中矩形内「棋盘底色」像素占比的上限。棋盘底色 = 搜索区底边左右各 30 像素合起来的中位色,与它
#: 各通道差都不超过 ``_EQUIP_BG_TOL`` 的像素算底色。空槽上的假峰整个矩形落在底板上(占比接近 1),真图标不超过 0.09。
_EQUIP_BG_TOL: int = 25
_EQUIP_BG_MAX: float = 0.05
#: 图标中心离最近候选点不超过这么多像素才归到该候选点上;更远的算孤立误检,不取。
_EQUIP_LAYOUT_TOL: int = 11

# ----- 数量数字(贴在图标左下角的白字黑边数字)-----
#: 白字:三个通道都不低于 ``_EQUIP_BADGE_WHITE``;黑边:三个通道都不高于 ``_EQUIP_BADGE_BLACK``。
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

# ----- 挡法补读:只拿模板上固定的一小块做普通模板匹配(等于把模板其余部分挡掉),在期望位置附近找峰 -----
#: 图标左上角在期望位置周围 ``_EQUIP_EXTRA_SEARCH`` 像素内找峰。
_EQUIP_EXTRA_SEARCH: int = 7
#: 挡法 = 模板上留下来比对的那一块 ``(起始行, 结束行〔不含〕, 起始列, 列宽;None = 到右边)``。行从图标顶边往下数、
#: 列从图标左边往右数,坐标都在缩放后的模板上。留哪一块看什么东西压在图标上、压在哪:
#: - ``(0, 19, 0, 19)`` 左上块:数量数字(左下角)和右下角的角标都盖不到;火光横穿图标上沿时这一块被盖住,读不出。
#: - ``(5, 19, 0, None)`` 中条:让开火光盖住的最上面几行,数量数字和角标也在它下面。
#: - ``(0, 15, 0, None)`` 顶部一条:数量数字是两位数时数字更大,盖到图标下半部分,只比最上面这一条才读得出;
#:   火光横穿图标上沿时这一条被盖住,读不出。
#: 留的块越小,模板之间越分不开,空格子上越容易凑出假布局:同一批实机备战画面普查(空槽 3107 个)里,把挡法对每个格子
#: 都做一遍,只留 ``(5, 19, 0, 19)``(中间偏左的一小块)时有 143 个空槽被读成两件「高周波电锯」;上面三种留法一个都没读出。
_EQUIP_MASKS: tuple[tuple[int, int, int, int | None], ...] = ((0, 19, 0, 19), (5, 19, 0, None), (0, 15, 0, None))
#: 图标顶边在搜索区里的行号,按排取(前排卡片更靠下,图标也更靠下)。
_EQUIP_ICON_TOP_Y_FRONT: int = 19
_EQUIP_ICON_TOP_Y_BACK: int = 10
#: 典型图标(34 像素)的半宽:把「图标中心在某个候选位置」换算成「模板左上角的期望横坐标」时用。
_EQUIP_ICON_HALF: int = 17
#: 局部峰枚举:相关图与该核的最大值滤波结果逐点相等 = 11×11 邻域内的局部极大值。
_EQUIP_PEAK_MAX_FILTER_KERNEL: np.ndarray = np.ones((11, 11), np.uint8)
#: 局部峰枚举:彼此欧氏距离小于该像素数的峰只留最高者;每模板每尺度最多取 _EQUIP_PEAK_MAX 个。
#: 同一裁片里某模板的宽泛假峰可能高于它的真图标峰,只看最高峰会把真图标挡在尖锐度评估之外,故枚举多个。
_EQUIP_PEAK_MIN_DIST: int = 5
_EQUIP_PEAK_MAX: int = 5


def load_equip_tm_grays(equip_dir: Path) -> dict[str, MatLike]:
    """加载装备模板库为 gray dict(``{name: gray}``;TM 用)。

    与 ``load_equip_templates`` 互补:本函数返简单 gray(TM matchTemplate 用),后者返 SIFT 预计算
    (keypoints/descriptors)。两套并存 —— 装备区 icon 大(~70px)与 below-avatar mini icon 小
    (~35px,SIFT 失效用 TM)各取所长。键是装备名(文件名是别名时已换成装备名,见 ``_template_name``)。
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

    按注册表里这件装备的类别筛(文件名是别名时先换成装备名,见 ``_template_name``);注册表里没登记的图标不算,
    库里没有图的装备不出现在结果里。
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
    """矩形判空用的积分图:棋盘底色像素记 1,其余记 0(判据与棋盘底色的取法见 ``_EQUIP_BG_MAX`` 注释)。

    :param crop_rgb: below-avatar 搜索区(RGB)。
    :return: ``cv2.integral`` 的结果;矩形 (x, y, w, h) 内的底色像素数 =
        ``ii[y + h, x + w] - ii[y, x + w] - ii[y + h, x] + ii[y, x]``。
    """
    bottom = np.vstack([crop_rgb[-1, :30], crop_rgb[-1, -30:]]).astype(np.int16)
    board = (np.abs(crop_rgb.astype(np.int16) - np.median(bottom, axis=0)[None, None, :]).max(axis=2) <= _EQUIP_BG_TOL)
    return cv2.integral(board.astype(np.uint8))


def _find_count_badges(crop_rgb: MatLike) -> list[tuple[int, int, int, int]]:
    """搜索区里的数量数字,返回每个数字的框 ``[(x1, y1, x2, y2), ...]``(含端点)。

    一位数字 = 白字连通块,高、宽、像素数在 ``_EQUIP_DIGIT_*`` 范围内,且外扩 2 像素的一圈里黑像素够多
    (见 ``_EQUIP_BADGE_RING_BLACK``);同一个数字的几位是一行里相邻的白块,按行合并后总宽要在 ``_EQUIP_BADGE_W`` 内。

    :param crop_rgb: below-avatar 搜索区(RGB)。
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
    """角色卡片下:名字和别的装备共用一张图的峰,换成按图标右下角的角标分出来的那一条;分不出的名字记 ``EQUIP_UNKNOWN``。

    图标中心的全图坐标 = (搜索区左缘 + 峰的图标中心横坐标, 搜索区上缘 + 图标顶边行 + ``_EQUIP_ICON_HALF``)。
    不共用图的峰原样留着。

    :param rect: 这一格搜索区的全图坐标。
    :param kept: 同位置去重以后的峰 ``(名字, 峰分, 图标中心 x, 名字是否可信)``,图标中心 x 是搜索区坐标。
    :param icon_top_y: 这一排图标顶边在搜索区里的行号。
    :param blocked_boxes: 不许压到角标的框的全图坐标,压到了就当看不清(``_check_visible``)。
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
    """挡法补读:每种挡法在每个期望位置附近找峰,返回过线的 ``[(名字, 峰分, 图标中心 x)]``。

    每块小模板只在期望位置周围 ``_EQUIP_EXTRA_SEARCH`` 像素内取分数最高的一处,分数到 ``_EQUIP_TM_TRUST`` 才算峰。
    一种挡法内先按位置去重、再过尖锐度门 ``_EQUIP_TM_PEAK_SHARP``——普查标定是按这个顺序做的,换顺序要重新普查。

    :param gray: 搜索区灰度图。
    :param anchors: 期望位置 ``[(图标中心 x, 图标顶边 y)]``,搜索区坐标。
    :param subs: ``_equip_sub_templates`` 的结果。
    :param nms_radius: 同位置去重半径(图标间距 ~35px → 18)。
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
    """``read_equipped_below`` 读到要关注的格子时记的一条日志,连同它的证据图原料。

    ``read_equipped_below`` 可以在工作线程里跑(备战画面的并行读法),而日志和证据图只能回主线程写:
    读的时候先攒成本记录,主线程再按攒的顺序(= 传入的槽位顺序)用 :func:`write_equipped_logs` 写出去。

    Attributes:
        crop: 这一格搜索区的裁片(RGB 三通道,证据图原料;取值时机 = 读的那一帧,攒的时候留了副本)。
        shot_name: 证据图名,传给 ``cw_shot``。
        fields: ``cw_log`` 的关键字参数,不含 ``shot``。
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
    """记一条 ``read_equipped`` 关注日志:``logs`` 为空就当场写(调用方在主线程);
    传了列表就只攒记录,由调用方回主线程后用 :func:`write_equipped_logs` 写。

    :param logs: 攒记录的列表,或 None(当场写)。
    :param crop_rgb: 这一格搜索区的裁片(RGB 三通道),证据图原料。
    :param shot_name: 证据图名。
    :param fields: ``cw_log`` 的关键字参数,不含 ``shot``。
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
    """每槽 below-avatar 区:第一读 + 挡法补读 → 去重 → 布局约束 → ``{slot_idx: [装备名]}``(纯 CV,可离线测)。

    识别**角色已穿装备**(头像下方 icon),与 ``read_equips``(装备区 owned)互补。流程与标定依据见本函数上方
    「穿戴装备识别」块注释,这里只列契约:

    - **第一读**:每模板每尺度枚举相关图的局部极大值(``_local_peaks``,峰分 ≥ ``_EQUIP_TM_ACCEPT``),逐个峰过
      ① 矩形判空(``_EQUIP_BG_MAX``)② 尖锐度 ≥ ``_EQUIP_TM_PEAK_SHARP``;峰分不到 ``_EQUIP_TM_TRUST`` 的名字不可信。
    - **挡法补读**(这一格认出数量数字、或第一读的结果里有 ``EQUIP_UNKNOWN`` 时才做):只拿模板上固定的一小块重比
      (``_EQUIP_MASKS``),在 5 个候选位置和每个数量数字贴着的图标位置附近各找一遍;只收峰分 ≥ ``_EQUIP_TM_TRUST``、
      尖锐度 ≥ ``_EQUIP_TM_PEAK_SHARP`` 的峰。
    - **合并**:两读的峰按峰分降序做同位置去重(图标中心横向相距 ≤ ``nms_radius`` 留最高),再取最大完整布局。
    - **同模板选名**(每次去重以后、选布局以前):名字和别的装备共用一张图的峰(进阶装备和它的特权版是同一张图),
      按图标右下角的角标换成是哪一条;分不出的名字记 ``EQUIP_UNKNOWN``。数量数字的框压到角标可能落在的那一块时算分不出。

    :param screen: 备战画面截图(RGB,1080p;sr_od ``cv2_utils.read_image`` 约定,非 BGR)。
    :param tmpl_grays: ``load_equip_tm_grays`` 结果(``{name: gray}``,98px 大图模板)。
    :param below_rects: ``[(slot_idx, Rect), ...]`` —— 每槽 below-avatar 搜索区(调用方从 screen_info
        槽 rect 算:avatar 底部下方,icon y 中心 ≈ avatar_y2 + 14,见 ``cw_identity_obs.avatar_to_below``)。
        同一次调用里的槽位应当同属一排(见 ``icon_top_y``)。
    :param icon_top_y: 这一排图标顶边在搜索区里的行号(``equip_icon_top_y``);挡法补读按它定 5 个候选位置在哪一带找。
    :param scales: 98px 模板缩放档(覆盖 ~32-34px icon)。
    :param nms_radius: 同位置去重半径(icon 间距 ~35px → 18)。
    :param deferred_logs: 攒关注日志的列表。传了:读的时候不写日志、不存证据图,只往列表里追加
        :class:`EquippedLog`(给工作线程用),由调用方回主线程后用 :func:`write_equipped_logs` 按攒的顺序写;
        不传:每读完一格当场写。
    :return: ``{slot_idx: [装备名]}``;空槽 → 该 slot 不在 dict。名字不可信的位置、有装备线索(候选位置命中 /
        认出数量数字)却凑不出完整布局的格子,对应位置是 ``EQUIP_UNKNOWN``(后者整格只报一个)。图标全被盖住、又没有
        数量数字的格子没有线索可报,读空——带火光的卡片下角色可能一件装备都没穿,火光本身不能当线索。

    日志(经 ``cw_observe.cw_log``):``unknown``(读清的格子里有 ``EQUIP_UNKNOWN``,需关注,带搜索区截图)、
    ``anomaly``(图标数 >3,需关注)。同一格里两条的先后固定:``anomaly`` 在前、``unknown`` 在后。

    纯读(只 TM screen + templates,不写 session/全局),可进认一遍的工作线程 / op(并发安全);
    在工作线程里跑时要传 ``deferred_logs``(日志和证据图只能在主线程写)。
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
        # 挡法补读:期望位置 = 5 个候选位置 + 每个数量数字贴着的图标位置。带数字的格子第一读的结果看着完整,也可能漏了
        # 被数字压住的那一件,所以带数字就补读,不看第一读的结果。
        if badges or EQUIP_UNKNOWN in equipped:
            anchors = [(below_cx + off, icon_top_y) for off in _EQUIP_CANDIDATES]
            anchors += [(x1 - _EQUIP_BADGE_ICON_DX + _EQUIP_ICON_HALF, y1 + _EQUIP_BADGE_ICON_DY) for x1, y1, _x2, _y2 in badges]
            raw.extend((name, val, icon_cx, True) for name, val, icon_cx in _mask_peaks(gray, anchors, subs, nms_radius))
            kept = _resolve_shared_peaks(screen, rect, _dedupe_peaks(raw, nms_radius), icon_top_y, blocked)
            equipped = _select_equipped_layout(kept, below_cx, has_evidence=bool(badges))
        if equipped:
            out[slot_idx] = equipped
        # icon 数守卫:角色 below 最多3件,>3 = 误检/邻槽串入
        if len(kept) > 3:
            _report_equipped(deferred_logs, crop_rgb, f'over3_slot{slot_idx}',
                             target=f'slot={slot_idx}', attn=True,
                             anomaly=f'icon数{len(kept)}>3(误检/邻槽串入)', equips=str([n for n, _, _, _ in kept]))
        # unknown 日志:记下没认出来的低分名字、被尖锐度门拒掉的最高几个峰,以及这一格带几个数量数字。
        if EQUIP_UNKNOWN in equipped:
            low = [(n, v) for n, v, _c, trusted in kept if not trusted]
            flat = sorted(((v, n, sh) for n, v, sh in rejected), reverse=True)[:3]
            _report_equipped(deferred_logs, crop_rgb, f'unknown_slot{slot_idx}',
                             step='unknown', target=f'slot={slot_idx}', attn=True,
                             equips=str(equipped), badges=len(badges),
                             low_score=f'[{",".join(f"{n}({v:.2f})" for n, v in low[:3])}]',
                             sharp_rejected=f'[{",".join(f"{n}({v:.2f}/{sh:.2f})" for v, n, sh in flat)}]')
    return out


def _select_equipped_layout(
    kept: list[tuple[str, float, int, bool]],
    below_cx: int,
    has_evidence: bool,
) -> list[str]:
    """布局约束选装备:图标中心归候选点(中线 ±43 / ±21 / 0),取最大完整的一套布局。

    :param kept: 同位置去重后的命中 ``(名字, 峰分, 图标中心 x, 名字是否可信)``,已按峰分降序。
    :param below_cx: 搜索区中线横坐标。
    :param has_evidence: 这一格有没有装备线索(认出数量数字;火光不算,见 ``read_equipped_below``)。
    :return: 最大完整布局各位置的名字,名字不可信的位置是 ``EQUIP_UNKNOWN``;凑不出完整布局时,
        有候选位置命中或有装备线索 → ``[EQUIP_UNKNOWN]``,都没有 → ``[]``(读空)。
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
    """确保 ctx 缓存装备模板库 TM 模板(98px grays);返 ``grays`` 或 None(目录缺)。

    首次 load 缓存 ``ctx.cw_equip_tm_grays``;后续读缓存。认穿戴装备的 templates 加载点。

    **并发安全**:幂等(同值重 load 无害);只缓存只读资源(非 session/游戏状态),与运行中 operation 不竞争。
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

    首次 ``load_equip_templates`` 缓存 ``ctx.cw_equip_sift_templates``;后续读缓存。

    **并发安全**:幂等(同值重 load 无害);只缓存只读资源(非 session/游戏状态),与运行中 operation 不竞争。
    """
    templates = getattr(ctx, 'cw_equip_sift_templates', None)
    if templates is None:
        equip_dir = equip_icon_dir()
        if not equip_dir.is_dir():
            return None
        templates = load_equip_templates(equip_dir)
        ctx.cw_equip_sift_templates = templates
    return templates
