"""货币战争 简报屏的读法:敌人词缀 + 位面首领 + 敌人难度 + 本局奇遇伙伴,入口 read_briefing_frame(认一遍)。
全项目只有 observe_briefing_screen(operations/cw_screen/cw_screen_briefing_observer.py)调它,识别只有这一段。
词缀读链带禁用态过滤:词缀章叠红斜杠 = 被吸星魔王禁用,不上报(判别见 find_disabled_affix_x_intervals)。
词缀效果原文不在这里读:要点击词缀等浮层弹出才能读,是动作不是认图(read_affix_effect 与落盘函数给画面 op 用)。
共享 helper(_area_rect/_ocr/BRIEFING_SCREEN)在 cw_obs_core。
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils.cv2_utils import save_image
from one_dragon.utils.file_utils import get_project_root

# 别换回 logging.getLogger(__name__):它是无 handler 裸 logger(框架日志走命名 logger 'OneDragon',propagate=False 不经 root),写了也不落地。
from one_dragon.utils.log_utils import log as _log
from sr_od.application.currency_war.kernel.cw_obs_core import (
    BRIEFING_SCREEN,
    _area_rect,
    _ocr,
    lcs_resolve_strict,
)
from sr_od.context.sr_context import SrContext

# ---- 禁用态词缀判别(被禁词缀不上报) ----
# 【吸星魔王】(词缀行最右)禁用其左侧所有词缀,效果原文注册 affix_effects_data;被禁词缀章文字上叠红色圆圈斜杠禁止符 = 禁用的唯一画面证据。
# 斜杠盖字恰致该字 OCR 丢失,判别必须走颜色 + 几何、不依赖名字完整性。
_RED_SLASH_R_MIN: int = 130
#: 禁止符红色(RGB)实测均值 R≈171;词缀条紫底 R 中位 ≈82 不入选。
_RED_SLASH_GB_MAX: int = 100
#: G/B 通道上限:白字 / 紫底 / 深徽章底均不入选。
_RED_SLASH_MIN_PIXELS: int = 20
#: 连通域像素数下限,滤孤立噪点(禁止符实测 231/237 px)。
_RED_SLASH_MAX_SIDE: int = 50
#: bbox 单边上限:禁止符实测 ~26x26;词缀行红底徽章(负面词缀「侵蚀·」系红底渲染,
#: 整块 200+ px 宽)超窗剔除。
_RED_SLASH_ASPECT_MIN: float = 0.7
_RED_SLASH_ASPECT_MAX: float = 1.4
#: bbox 宽高比窗口:禁止符近正方形(实测 1.00/1.04);红底徽章的红菱形图标
#: (~1.7)与横向红条碎片(远超)不入选。
_RED_SLASH_SURROUND_PAD: int = 3
_RED_SLASH_SURROUND_DARK_MIN: float = 0.9
# : 禁止符判定的环带纯暗门:bbox 外扩 3px 的环带内暗像素(max(RGB)<120)占比下限。
# : 禁止符叠深色徽章底,外扩环带全为深底(实测占比 1.00);红底徽章亮红碎片环带含亮像素(实测 0.59/0.76)不入选。
# : 门的方向 = 失败放行:斜杠叠红底徽章时漏判 → 被禁词缀照旧上报;反向误判(把有效词缀删出读数)丢策略输入,代价更高,故不放宽。


def find_disabled_affix_x_intervals(screen: MatLike, rect: Rect) -> list[tuple[int, int]]:
    """词缀行区域内检测红色禁止符 → 被禁用词缀的 x 区间列表(全图坐标,升序,x2 为排他端;无禁用词缀 → [])。
    纯函数(输入 RGB 帧 + 词缀行 area 矩形);判别口径 = 五道门(取值依据见各常量注释)。
    仅简报链消费:位面详情/敌人信息浮层的词缀横条红底是常态且无禁用态样本,套用会误杀。
    """
    x1, y1, x2, y2 = rect.x1, rect.y1, rect.x2, rect.y2
    region = screen[y1:y2, x1:x2]
    if region.size == 0:
        return []
    mask = ((region[:, :, 0] >= _RED_SLASH_R_MIN)
            & (region[:, :, 1] <= _RED_SLASH_GB_MAX)
            & (region[:, :, 2] <= _RED_SLASH_GB_MAX)).astype(np.uint8)
    num, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    intervals: list[tuple[int, int]] = []
    for i in range(1, num):
        bx, by, bw, bh, area = (int(v) for v in stats[i])
        if area < _RED_SLASH_MIN_PIXELS:
            continue
        if bw > _RED_SLASH_MAX_SIDE or bh > _RED_SLASH_MAX_SIDE:
            continue
        aspect = bw / bh
        if not (_RED_SLASH_ASPECT_MIN <= aspect <= _RED_SLASH_ASPECT_MAX):
            continue
        if _surround_dark_ratio(region, bx, by, bw, bh) < _RED_SLASH_SURROUND_DARK_MIN:
            continue
        intervals.append((x1 + bx, x1 + bx + bw))
    intervals.sort()
    return intervals


def _surround_dark_ratio(region: np.ndarray, bx: int, by: int, bw: int, bh: int,
                         pad: int = _RED_SLASH_SURROUND_PAD) -> float:
    """区域内 bbox 外扩 ``pad`` 的环带中暗像素(max(RGB)<120)占比(判别口径见常量注释)。

    环带越出区域边界时按裁剪后的环带算(区域本就取自 area 矩形,越出即画面边)。
    """
    h, w = region.shape[:2]
    x1, y1 = max(0, bx - pad), max(0, by - pad)
    x2, y2 = min(w, bx + bw + pad), min(h, by + bh + pad)
    ring = region[y1:y2, x1:x2]
    dark = ring.max(axis=2) < 120
    iy1, ix1 = by - y1, bx - x1
    inner_dark = int(dark[iy1:iy1 + bh, ix1:ix1 + bw].sum())
    band_count = int(dark.size) - bw * bh   # 环带面积 = 外扩框 - 内部 bbox(面积,非暗数)
    if band_count <= 0:
        return 0.0
    return (int(dark.sum()) - inner_dark) / band_count


#: 文字框和禁止符区间判相交时两边各放宽的像素数。禁止符盖住字,文字识别会在符的边缘把同一枚
#: 词缀章的字拆成左右两块(实测「第二」「面强化」),其中一块紧贴符的沿、并不进入区间;
#: 颜色阈值也可能漏掉符边缘的几个像素。相邻两枚词缀章之间隔着几十像素,不会被放宽误并。
_DISABLED_SIGN_MARGIN = 6


def is_disabled_affix_box(box_x1: float, box_x2: float,
                          disabled_intervals: list[tuple[int, int]]) -> bool:
    """OCR 词缀框 x 区间与任一禁止符区间相交 → 该词缀被禁用(纯函数)。
    用相交不用中心点:禁止符环径略大于被盖字,斜杠骑跨 token 边界时中心点判法会漏判;区间两边各放宽 _DISABLED_SIGN_MARGIN。
    """
    m = _DISABLED_SIGN_MARGIN
    return any(ix1 - m < box_x2 and box_x1 < ix2 + m for ix1, ix2 in disabled_intervals)


# : 词缀章最左的图标会被 OCR 认成符号或数字粘在名字前(带数字的会被后面的筛整条丢掉);名字本身是汉字、中间可有「·」,所以只去掉开头不是汉字、也不是「·」的字符。
# : 简报词缀行和位面详情词缀横条共用(位面详情的读法在 cw_plane_detail_obs)。
AFFIX_NAME_PREFIX = re.compile(r'^[^一-鿿·]+')


def read_affixes_with_pos(ctx: SrContext, screen: MatLike) -> list[tuple[str, Point]]:
    """简报词缀行 → (词缀名, center) 列表(center 用于 click 弹 tooltip 采效果);读不到 / area 缺 → []。
    被禁用词缀不上报(单点过滤:给 agent 看的结果/状态容器/词缀效果点采都经本函数,禁用词缀一并退出点采)。
    返回序 = center.x 升序(画面左→右,消费方「取列表尾 = 画面最右」依赖它;OCR 返回序无排序保证,必须排序,等值 x 稳定排序保持 OCR 序)。
    OCR 名与注册数据名可能差(如 OCR「后台熄火」= 数据「前后台熄火」):透传原名,匹配在下游注册表。
    """
    rect = _area_rect(ctx, '区域-词缀行', BRIEFING_SCREEN)
    if rect is None:
        return []
    disabled_intervals = find_disabled_affix_x_intervals(screen, rect)
    out: list[tuple[str, Point]] = []
    for r in _ocr(ctx, screen, rect):
        name = AFFIX_NAME_PREFIX.sub('', r.data.strip())
        # 词缀名:中文为主,2-7 字(第二位面强化6/前后台熄火5/火之熄火4/同步行动4);滤数字/符号/短噪声
        if 2 <= len(name) <= 7 and re.search(r'[一-鿿]', name) and not re.search(r'\d', name):
            if is_disabled_affix_box(r.x, r.x + r.w, disabled_intervals):
                continue    # 禁用态词缀不上报
            out.append((name, r.center))
    out.sort(key=lambda item: item[1].x)
    return out


def parse_enemy_difficulty(texts: list[str]) -> int | None:
    """简报「敌人难度N」OCR → int(N;如 敌人难度108 → 108;纯函数可单测)。
    整局基础敌人难度(影响 boss 血量 base×1.052^难度);正则「敌人难度\\s*(\\d+)」过滤词缀/首领等同屏文字;越界(>300)/无匹配 → None。
    """
    for t in texts:
        m = re.search(r'敌人难度\s*(\d+)', t)
        if m:
            v = int(m.group(1))
            if 0 <= v <= 300:
                return v
    return None


def read_briefing_enemy_difficulty(ctx: SrContext, screen: MatLike) -> int | None:
    """简报「标识-敌人难度」area OCR → parse_enemy_difficulty → int(3.5.2)。

    读不到 / area 缺 → None(状态容器 ``enemy_difficulty`` 读缺跳写,保持现值)。
    """
    rect = _area_rect(ctx, '标识-敌人难度', BRIEFING_SCREEN)
    texts = [r.data for r in _ocr(ctx, screen, rect)]
    return parse_enemy_difficulty(texts)


def read_bosses(ctx: SrContext, screen: MatLike) -> list[str]:
    """简报首领行 → 3 个 boss 名(画面 x 序 = 位面序真值;经 clean_boss_names_by_lcs 清洗)。
    3 个位面是玩法结构,所有难度(A5/A8/A850)都 3 个,不随难度变;读不到 / area 缺 → []。
    boss 阵营标签暂不读(红底 OCR 干扰);boss×线克制知识层 = cw_affinity_table.BOSS_AFFINITY。
    """
    rect = _area_rect(ctx, '区域-首领行', BRIEFING_SCREEN)
    if rect is None:
        return []
    bosses: list[tuple[str, float]] = []
    for r in _ocr(ctx, screen, rect):
        name = r.data.strip()
        # boss 名:6 字中文为主(增熵能源集团/火线动力机甲/银甲武装公司);滤「阵营」label(2字)/数字/符号
        if 4 <= len(name) <= 8 and re.search(r'[一-鿿]', name) and not re.search(r'\d', name):
            bosses.append((name, r.center.x))
    # 返回序 = 画面从左到右(位面序):文字识别引擎不保证返回顺序,按 center.x 排序
    # (等值 x 保持识别顺序,同 read_affixes_with_pos)。
    bosses.sort(key=lambda item: item[1])
    return [name for name, _ in bosses]


def read_oddity_partner_name(ctx: SrContext, screen: MatLike) -> str:
    """简报「本局奇遇」名牌 → 奇遇伙伴名(如「周天鸽」);读不到 / area 缺 → ''。
    说明行斜体字 OCR 丢字读不稳,本读法只读名牌(读区只含名牌行,上避开标签行、下避开说明行)。
    纯读(不 click/不写全局);状态容器不接(奇遇伙伴读数现无策略消费位)。
    """
    rect = _area_rect(ctx, '读区-奇遇名', BRIEFING_SCREEN)
    if rect is None:
        return ''
    for r in _ocr(ctx, screen, rect):
        name = r.data.strip()
        # 奇遇伙伴名:中文为主 2-6 字(周天鸽3/杨叔2);滤数字/符号/短噪声
        if 2 <= len(name) <= 6 and re.search(r'[一-鿿]', name) and not re.search(r'\d', name):
            return name
    return ''


# : boss 名两段转换参考表 = cw_enemy_data.BOSS_MECHANICS 的规范公司名 key(state.plane_bosses 的下游按这套名字匹配)。
# : 简报卡 boss 名可能是俗称/简称或 OCR 形变:①normalize_boss_name 精确命中;②LCS 相似归一;两段皆不中或歧义 = 失败返回 None,禁原名透传。
# : 取 0.75 而非通用 0.5:名单内名字读错/漏读一字都能归回原名;0.5 时名单外名字与名单内共用两字(如「金筹博弈资本」对「猎星资本」)即被错归。
_LCS_CLEAN_THRESHOLD: float = 0.75
# : LCS 歧义拒判分差(与阈值同量纲;过阈值的最高分与次高分之差低于本值 = 注册表内歧义不可分辨 → 转换失败,禁直接取最高分)。
# : 注册表含共享词素族(造梦兄弟影业/造梦互动娱乐),近分必有误读禁猜。
_LCS_CLEAN_AMBIGUITY_MARGIN: float = 0.15


def clean_boss_names_by_lcs(names: list[str]) -> list[str] | None:
    """简报 boss 读数逐个两段纠名到规范公司名(顺序原样保留 = 位面序):①俗称/简称经 normalize_boss_name 精确命中(已是规范名原样返回),②不中再 LCS 相似(lcs_resolve_strict,阈值过滤 + 次高分差拒判)。
    参考表 = cw_enemy_data.BOSS_MECHANICS key。
    任一读数两段皆不中或近分歧义 → 返回 None:调用方判本帧观察失败、什么都不写,禁原名透传(错名会直接进 boss 线分)。
    """
    from sr_od.application.currency_war.data.cw_enemy_data import (
        BOSS_MECHANICS,
        normalize_boss_name,
    )
    refs: list[str] = list(BOSS_MECHANICS.keys())
    out: list[str] = []
    for name in names:
        canon = normalize_boss_name(name)
        if canon in BOSS_MECHANICS:
            out.append(canon)   # ①段:俗称/简称/已规范名精确命中,不进失败分支
            continue
        canon = lcs_resolve_strict(
            name, refs,
            threshold=_LCS_CLEAN_THRESHOLD,
            ambiguity_margin=_LCS_CLEAN_AMBIGUITY_MARGIN)
        if not canon:           # ②段:LCS 未过阈值 ∨ 近分歧义
            _log.warning('[cw!][briefing] boss 读数「%s」两段转换未中'
                         '(①精确未中/②LCS %.2f 未过阈或近分歧义),转换失败',
                         name, _LCS_CLEAN_THRESHOLD)
            return None
        out.append(canon)
    return out


def clean_affix_names_by_lcs(names: list[str]) -> list[str] | None:
    """词缀读数逐个两段纠名到词缀名单(AFFIX_EFFECTS)规范名(顺序原样保留 = 画面位置序;阈值/分差 0.75/0.15 同首领名)。
    参考表用 load_affix_effects_from_file 读文件最新那份:同一局刚采进名单的新词缀要能立刻精确命中,内存 import 那份要下轮启动才更新。
    任一读数两段皆不中或近分歧义 → 返回 None:状态容器 enemy_affixes 不写(半截名单会把随机猜出来的那份顶掉,「最右侧」也会取错尾),画面 op 本轮失败回主循环重读;效果点采照跑(新词缀靠它进名单,下一轮精确命中)。
    """
    registry = load_affix_effects_from_file()
    refs = list(registry)
    out: list[str] = []
    for name in names:
        if name in registry:    # ①段:精确命中,不进失败分支
            out.append(name)
            continue
        canon = lcs_resolve_strict(
            name, refs,
            threshold=_LCS_CLEAN_THRESHOLD,
            ambiguity_margin=_LCS_CLEAN_AMBIGUITY_MARGIN)
        if not canon:           # ②段:LCS 未过阈值 ∨ 近分歧义
            _log.warning('[cw!][briefing] 词缀读数「%s」两段纠名未中'
                         '(①精确未中/②LCS %.2f 未过阈或近分歧义),纠名失败',
                         name, _LCS_CLEAN_THRESHOLD)
            return None
        out.append(canon)
    return out


@dataclass
class BriefingFrameReading:
    """简报一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值:列表给空、名字给空字符串、数字给 ``None``,不伪造。
    """

    #: 敌人词缀:(名字, 文字框中心),按画面从左到右。
    affixes_pos: list[tuple[str, Point]] = field(default_factory=list)
    #: 词缀名纠到词缀名单规范名后的列表,序同 ``affixes_pos``。``None`` = 没读到词缀,
    #: 或者读到了但有对不上名单的(哪种情况看 ``affixes_pos`` 空不空)。
    affixes_canonical: list[str] | None = None
    #: 三位面的首领名,画面上的原名,按位面顺序(画面从左到右)。
    bosses: list[str] = field(default_factory=list)
    #: 首领名归一到名单里的规范名。``None`` = 没读到首领名,或者读到了但有对不上名单的
    #: (哪种情况看 ``bosses`` 空不空)。
    bosses_canonical: list[str] | None = None
    #: 敌人难度(画面左下「敌人难度N」)。
    enemy_difficulty: int | None = None
    #: 本局奇遇伙伴名(右下「本局奇遇」名牌),文字识别的原名。
    oddity_partner_name: str = ''


def read_briefing_frame(ctx: SrContext, screen: MatLike) -> BriefingFrameReading:
    """认一遍:从一张简报截图读出全部读数。

    四个读法各读一次,再给词缀名和首领名各做一次纠名(两段:精确 / LCS 相似)。不点击、
    不截图、不写状态——写状态在 ``observe_briefing_screen``。
    """
    affixes_pos = read_affixes_with_pos(ctx, screen)
    bosses = read_bosses(ctx, screen)
    return BriefingFrameReading(
        affixes_pos=affixes_pos,
        affixes_canonical=(clean_affix_names_by_lcs([n for n, _ in affixes_pos])
                           if affixes_pos else None),
        bosses=bosses,
        bosses_canonical=clean_boss_names_by_lcs(bosses) if bosses else None,
        enemy_difficulty=read_briefing_enemy_difficulty(ctx, screen),
        oddity_partner_name=read_oddity_partner_name(ctx, screen),
    )


def read_affix_effect(ctx: SrContext, screen: MatLike, affix_name: str) -> str:
    """点词缀后的 tooltip 截图 → 该词缀效果原文(纯 OCR 解析,不 click;调用前已点击词缀 center + sleep + 截图弹出 tooltip)。
    找 tooltip 标题取同名文本中最上方一个(词缀行 y965 也有同名,标题在其上方);效果 = 标题下方紧邻连续的行(dy ≤ 45 纳入,遇大 gap 停;不靠固定 y 上界,布局微变鲁棒)。
    找不到标题 / 无下行 → ''。
    """
    ocr = ctx.ocr_service.get_ocr_result_list(image=screen, rect=None, crop_first=False)
    same_name = [r for r in ocr if affix_name in (r.data or '')]
    if not same_name:
        return ''
    y0 = min(r.center.y for r in same_name)            # tooltip 标题 = 同名最上方(词缀行同名在下方)
    below = sorted((r for r in ocr if r.data and r.center.y > y0), key=lambda r: r.center.y)
    lines: list[str] = []
    last_y = y0
    for r in below:
        if r.center.y - last_y > 45:                    # 大 gap = 效果文本结束(下一组是词缀行/难度等)
            break
        lines.append(r.data)
        last_y = r.center.y
    return ''.join(lines)


# 词缀效果采集落盘(.debug/ 不入 git):tooltip 截图存 affix_shots/;注册表写入见 _AFFIX_EFFECTS_PATH 注。
_CW_DEBUG_DIR: Path = get_project_root() / '.debug' / 'temp' / 'currency_war'
_AFFIX_SHOTS_DIR: Path = _CW_DEBUG_DIR / 'affix_shots'   # 词缀效果 tooltip 截图(对账用)
# 词缀效果注册表 py 文件;本文件在 obs/ 子包,parents[1] = currency_war 包根;运行时 write_affix_effects 写入
_AFFIX_EFFECTS_PATH: Path = Path(__file__).resolve().parents[1] / 'data' / 'affix_effects_data.py'


def load_affix_effects_from_file() -> dict[str, str]:
    """读 affix_effects_data.py → AFFIX_EFFECTS dict(文件最新,采集对比用;内存 import 那份是本轮启动旧值,下轮重新 import 才生效)。
    解析用 ast 静态提取:定位 AFFIX_EFFECTS 赋值节点后 ast.literal_eval 只取字面量,不执行文件内任何代码;人工手编的注释/空行/引号风格不影响;非字面量或语法损坏 → {}。
    """
    if not _AFFIX_EFFECTS_PATH.exists():
        return {}
    try:
        tree = ast.parse(_AFFIX_EFFECTS_PATH.read_text(encoding='utf-8'),
                         filename=str(_AFFIX_EFFECTS_PATH))
    except (SyntaxError, ValueError):
        return {}
    for node in ast.walk(tree):
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == 'AFFIX_EFFECTS':
                value = node.value
        elif isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == 'AFFIX_EFFECTS' for t in node.targets):
                value = node.value
        if value is None:
            continue
        try:
            result = ast.literal_eval(value)
        except (ValueError, TypeError):
            return {}
        return result if isinstance(result, dict) else {}
    return {}


def save_affix_screenshot(screen: MatLike, name: str) -> str:
    """存词缀效果 tooltip 截图到 ``affix_shots/<name>.png``(对账用:回查确认 OCR 采的效果对不对)。

    命名 = 词缀名(重采覆盖留最新)。返回文件名(对账回查)。
    """
    _AFFIX_SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    filename = f'{name}.png'
    save_image(screen, str(_AFFIX_SHOTS_DIR / filename))
    return filename


def _is_garbage_affix(name: str, effect: str) -> bool:
    """OCR 采的词缀效果是否明显 garbage(拒写 ground truth)。

    OCR 采「效果」时可能混入同屏非效果文本(如简报「下一步」按钮文字)。判据:
    **真效果文案绝不会只含 / 含「下一步」**(「下一步」= 简报按钮文字)。空效果同理。
    """
    if '下一步' in name or '下一步' in effect:
        return True
    return not effect.strip()


def write_affix_effects(updates: dict[str, str]) -> bool:
    """把 updates 的合格词缀效果 merge 进 affix_effects_data.py 注册表,返回是否实际写入(有合格新 key)。
    garbage 守卫(含/只含「下一步」按钮文字、空效果)不写;已有 key 不覆盖——词缀效果是静态游戏数据,注册表已有值更可信,OCR 重读分歧比真变更常见,仅 log + tooltip 截图已存 affix_shots/ 待人工查;新 key 正常新增。
    读文件最新 → merge → 写回(json.dumps 生成合法 py dict literal,中文保留);写入不影响已加载内存,下轮启动重新 import 生效。
    """
    if not updates:
        return False
    current = load_affix_effects_from_file()
    accepted: dict[str, str] = {}
    rejected_garbage: list[str] = []
    divergent: list[str] = []
    for name, effect in updates.items():
        if _is_garbage_affix(name, effect):
            rejected_garbage.append(name)
            continue
        if name in current:
            if current[name] != effect:
                # existing divergent → 不覆盖(静态数据,现有值更可信;tooltip 截图已存待人工 review)
                divergent.append(f'{name}: 注册表「{current[name]}」≠ OCR「{effect}」(不覆盖,待 review)')
            continue
        accepted[name] = effect
    if rejected_garbage:
        _log.warning('[cw!][briefing] 词缀效果 garbage 拒写(OCR 含「下一步」/空): %s',
                     rejected_garbage)
    if divergent:
        _log.warning('[cw!][briefing] 词缀效果 divergent 不覆盖(静态数据,现有值更可信;截图待 review): %s',
                     divergent)
    if not accepted:
        return False
    current.update(accepted)
    content = (
        '"""敌人词缀 → 游戏原文效果注册表(数据层 ground truth)。\n'
        '\n'
        '**本文件由 ``write_affix_effects``(``obs/cw_briefing_obs.py``)运行时自动维护**,\n'
        '生产调用方 = ``CwScreenBriefing._collect_affix_effects``(采到**新**词缀 → 写入);\n'
        '**已存在词缀不再被 OCR 覆盖**——词缀效果是静态数据,现有值更可信,divergent 仅 log +\n'
        '截图待人工 review。运行时写入**不影响已加载内存**(线分词缀分量用 import 时的旧值)\n'
        '→ **下轮启动重新 import 生效**。人工也可直接编辑本文件(校准/补全)。\n'
        '人工补全的条目(文字抄自社区 wiki 对游戏原文的转录,如 BWIKI「竞争对手一览」的敌人词缀表)和运行时采到的\n'
        '同表存放,不逐条标来源;运行时读到和已有值不一样时照上面的规矩不覆盖。\n'
        '\n'
        '格式 = ``AFFIX_EFFECTS: dict[str, str] = {...}``(json 兼容,双引号)。词缀分类见 competitors.md。\n'
        '词缀×线克/利方向单一源 = ``kernel/cw_affinity_table`` 吃怕表(本文件名空间 = 其键空间);\n'
        '选卡克制减分 = 策略层 pick_common.AFFIX_COUNTERS_FACTIONS(词缀→克制羁绊名直写表)。\n'
        '本文件只采 effect 原文(ground truth,不参策略)。\n'
        '"""\n'
        'from __future__ import annotations\n\n'
        'AFFIX_EFFECTS: dict[str, str] = ' + json.dumps(current, ensure_ascii=False, indent=4) + '\n'
    )
    _AFFIX_EFFECTS_PATH.write_text(content, encoding='utf-8')
    _log.info('[cw][briefing] 词缀效果注册表新增 %d 个: %s', len(accepted), list(accepted))
    return True
