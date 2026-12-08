"""货币战争 备战屏 视觉身份观测(SIFT,非 OCR),与 ``cw_observation``(OCR 字段)互补:读备战栏 / 舞台槽内角色立绘 → 规范名。
本模块的视觉读数是独立旁路,不接进 ``read_game_state``(避免每帧 SIFT + 双写冲突);用途:离线从截图重建状态、跟踪漂移时恢复 / 校验。
读链直接产状态容器形状,无中间形:备战席 = ``read_bench_view`` → :class:`BenchView`,上场位 = ``read_deployed_rows`` → (前排, 后排) Unit 行。
槽位坐标 = screen_info 固定 area(``前排-1..4`` / ``后排-1..6`` / ``备战栏-1..9``),改坐标改 yml 即可;纯 CV 核心 ``identify_slots`` 可离线硬编码 rect 测。
"""
from __future__ import annotations

import time
import weakref
from collections.abc import Callable, Container, Iterable, Mapping
from functools import partial
from typing import NamedTuple

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils import str_utils
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    BENCH_CAPACITY_DEFAULT,
    BenchSlot,
    BenchView,
    Unit,
    active_capacity_limit,
    gs_of_ctx,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    BENCH_ITEM_KINDS,
)
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect, _ocr
from sr_od.application.currency_war.obs.currency_war_char_id import (
    AvatarTemplates,
    identify_character,
    load_avatar_templates,
    sift_detect,
)
from sr_od.application.currency_war.obs.currency_war_cv import slot_occupied
from sr_od.application.currency_war.obs.cw_equipment import (
    EquippedLog,
    equip_icon_top_y,
    read_equipped_below,
)
from sr_od.context.frame_source import frame_is_live
from sr_od.context.sr_context import SrContext
from sr_od.services.character.character_service import CharacterService
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CHARACTER_SERVICE = CharacterService()
_CW = CurrencyWarService()

# 模板目录名 → 现役规范名:模板库的 开拓者·欢愉/开拓者·记忆 是旧季 plaza 独立卡名,现役赛季收敛为单一「开拓者」。
# 命中本表键而不过归一 → resolve None → 槽位身份被静默丢弃,备战席把已入席卡读成空槽。
# 放在在册检查之后:未来赛季若重新收录该名,注册表语义自动接管,本表自然休眠。
_TRAILBLAZER_FORM_TO_BASE: dict[str, str] = {
    '开拓者·欢愉': '开拓者',
    '开拓者·记忆': '开拓者',
}


def _validate_trailblazer_form_map() -> None:
    """import 期校验:归一表目标名必须全是现役 roster 成员。
    换季收缩致目标掉册时启动即炸,防归一静默产出注册表外名字。"""
    bad = {v for v in _TRAILBLAZER_FORM_TO_BASE.values()
           if v not in _CW.character_roster}
    if bad:
        raise ValueError(f'开拓者形态归一表目标名不在现役 roster(换季收缩?):{bad}')


_validate_trailblazer_form_map()


def resolve_char_name(avatar_id: str) -> str | None:
    """SIFT 的 avatar_id(模板目录名)→ 货币战争规范名。立绘库 key = 中文规范名,avatar_id 命中 ``CHARACTER_ROSTER`` / ``SYSTEM_UNIT_ROSTER`` 直接返回。
    旧季卡名(开拓者命途形态,见 ``_TRAILBLAZER_FORM_TO_BASE``)先归一成现役规范名再判注册表。
    两 roster 都不在 → 走 legacy 脸库路径(``CharacterService.get_by_id`` 英文 id 兜底)→ 仍无 → None(SIFT 命中但不在货币战争注册表,如脸库误匹配)。
    """
    if avatar_id in _CW.character_roster:
        return avatar_id   # CW 立绘库 key 是中文规范名(plaza 烘焙),直接返(非主游英文 id)
    if avatar_id in _CW.system_unit_roster:
        return avatar_id   # 系统单位模板(实拍 key 同为规范名)
    if avatar_id in _TRAILBLAZER_FORM_TO_BASE:
        return _TRAILBLAZER_FORM_TO_BASE[avatar_id]   # 换季改名归一(表注:在册检查优先)
    c = _CHARACTER_SERVICE.get_by_id(avatar_id)
    if c is None:
        return None
    cn = c.cn
    if cn in _CW.character_roster:
        return cn
    for name in _CW.character_roster:          # 变体消歧:roster 含此 cn 名的成员
        if cn in name:
            return name
    return None


def ensure_portrait_templates(ctx: SrContext) -> AvatarTemplates | None:
    """确保 ctx 缓存 ``cw_character_avatar`` 立绘 SIFT 模板(根级库);返 templates 或 None(目录缺)。首次 load 缓存 ``ctx.cw_portrait_templates``,后续读缓存;shop SIFT 与 deployed/bench 身份识别共用此加载点。
    buy 在 deploy 之前(BattlePrepCycle: buy→deploy),shop 不能依赖 deploy 才加载的模板 → 本函数按需加载。
    """
    templates = getattr(ctx, 'cw_portrait_templates', None)
    if templates is None:
        base = get_project_root() / 'assets' / 'template'
        portrait_dir = base / 'cw_character_avatar'  # 官方立绘库(plaza big_icon 烘焙,含 mask)
        if not portrait_dir.is_dir():
            return None
        templates = load_avatar_templates(portrait_dir)
        ctx.cw_portrait_templates = templates
    return templates


# 金星(亮金色五角星)HSV 范围(CV 采样 4 样本 star_front_1..4 标定;crop=RGB):亮金色 ≈ #FFD700,H 黄~橙、高 S 高 V。
# V>150 只抓自发光亮金星,滤暗金衣服装饰(实测标定):前排立绘底部有大量暗金衣服(V80-150),旧 V>80 会把衣服抓成大块致检测崩溃。
# 立绘金色装饰(衣服/腰带)也命中本范围 → 靠位置(底部)过滤。
_STAR_GOLD_LO: tuple[int, int, int] = (10, 40, 150)
_STAR_GOLD_HI: tuple[int, int, int] = (45, 255, 255)
# TM 匹配阈值 0.45:第 2 星与第 1 星紧贴遮挡、mask 不完整,分数系统性偏低(实测 0.45-0.58),不能按第 1 星的分数定阈值。
# 0.45 = 真第 2 星(≥0.45)与噪声装饰(<0.40)的分界。
_STAR_TM_THRESH: float = 0.45
# peak 轮廓圆度下限 0.25:真金星圆度实测 0.34-0.50(随槽位渲染微变),0.35 会在边槽误拒真星(2 星读 1)。
# 误判防线不靠圆度(area/aspect/V>150/TM 已挡死),放宽到 0.25 只为留余量。
_STAR_CIRC_MIN: float = 0.25
# peak 局部轮廓的形状门槛,两种配色共用面积上限与长宽比下限:大块衣服 area >600、竖长细条长宽比 <0.80。
_STAR_AREA_MAX: int = 320
_STAR_ASPECT_MIN: float = 0.80
# 金星路径:面积下限 80、长宽比上限 1.20、圆度下限 _STAR_CIRC_MIN。真星有两种渲染:旧门槛已收的星
# 轮廓面积 80-209;瘦星(细十字)54.5-79.5,整段落在下限以下——面积下限只管没过外观判据的峰,
# 面积不足的峰改看短边 + 外观分(见 _STAR_EXTENT_MIN / _STAR_LOOK_MIN)。
_STAR_AREA_MIN: int = 80
_STAR_ASPECT_MAX: float = 1.20
# 面积不到下限的峰按「外接框短边 + 外观分」收(瘦星判据):短边下限 12 是必需的第二道门——画面上
# 别处的小星形图标外观分 0.645-0.653 过得了外观下线,短边都只有 9px,真星短边实测最小 13。
_STAR_EXTENT_MIN: int = 12
# 外观分下线:瘦星实测最低 0.780、金色饰物最高 0.448,0.60 取两侧中点附近(余量 0.15/0.18)。
_STAR_LOOK_MIN: float = 0.60
# 星外观模板:货币战争杂项模板目录 assets/template/cw_others/star_look/。
_STAR_LOOK_TMPL_DIR: str = 'cw_others'
_STAR_LOOK_TMPL_ID: str = 'star_look'
# 光环持有者卡上的星是白芯 + 蓝色描边的四角星,金色掩码对它恒空 → 只换掩码走同一条模板匹配流水线(蓝 = 描边与光晕,近白 = 星芯)。
# 近白会把衣服亮色也收进来,所以这套掩码只在金色一颗星都没找到时才启用——普通卡必带金星,对普通卡跑它会把金星白芯和衣服亮色数成 2。
_AURA_STAR_BLUE_LO: tuple[int, int, int] = (85, 60, 150)
_AURA_STAR_BLUE_HI: tuple[int, int, int] = (135, 255, 255)
_AURA_STAR_WHITE_LO: tuple[int, int, int] = (0, 0, 220)
_AURA_STAR_WHITE_HI: tuple[int, int, int] = (180, 60, 255)
# 蓝白星掩码里「整行覆盖率」达到本值的行整行清零:那是卡框底边的亮线(横贯卡宽,覆盖率实测 ≥0.86;
# 三颗星的裙边最宽只到 0.73),它贴在星的正下方会把模板分拖到阈值以下(实测 0.42-0.43)。
_AURA_ROW_FULL_COVERAGE: float = 0.80
# 蓝白星路径的形状门槛比金星路径宽——这套掩码带光晕、相邻星的裙边相连,真星轮廓更扁(长宽比实测
# 1.00-1.27)、更不圆(圆度实测 0.21-0.64),金星路径的 1.20 / 0.25 会误拒 3 星的左星和贴着卡框的单星。
# 面积下限 100:真星轮廓 area 实测 126-196,衣服亮色 / 浮层白边形成的误判 44-81。
_AURA_STAR_AREA_MIN: int = 100
_AURA_STAR_ASPECT_MAX: float = 1.35
_AURA_STAR_CIRC_MIN: float = 0.15
# 星组居中校验(只用于蓝白星路径):对齐正确的槽位星组中心离搜索区中点实测 ≤5.5,过形状门的衣服亮色/浮层白边实测偏 15-37。
# 中心偏离超过本值时去掉离中点最远的峰再看,只剩一个仍不居中就整行作废;金星路径不做这项校验。
# 失效边界:槽位矩形与卡面错位的帧(实机偶发,偏 7~27 像素)上真星组会被整行作废、读成 1;放宽本值救不了——要挡的假行偏 7~13 像素,与这些帧重叠。
_AURA_CENTER_TOL: float = 6.0


class _StarGate(NamedTuple):
    """一套配色的星在匹配流水线里用的门槛。``center_tol`` 为 None = 不做星组居中校验;
    ``look_min`` 为 None = 不按外观收峰(面积不到下限的峰一律不收)。"""
    area_min: int
    aspect_max: float
    circ_min: float
    center_tol: float | None
    look_min: float | None


#: 金星路径的门槛。
_GOLD_STAR_GATE = _StarGate(_STAR_AREA_MIN, _STAR_ASPECT_MAX, _STAR_CIRC_MIN, None, _STAR_LOOK_MIN)
#: 光环持有者白芯蓝边星的门槛。
_AURA_STAR_GATE = _StarGate(_AURA_STAR_AREA_MIN, _AURA_STAR_ASPECT_MAX, _AURA_STAR_CIRC_MIN, _AURA_CENTER_TOL, None)
# 四角星 TM 模板(单星 mask,19x19 area190,从备战栏-1 单星提取);模块级缓存避免每帧 imread。
_STAR_TMPL_CACHE: MatLike | None = None


def _load_star_tmpl() -> MatLike | None:
    """加载四角星 TM 模板(模块级缓存,首次加载后复用);读不到返 None(read_star_opt 无模板 → None)。
    经框架 TemplateLoader 取 ``cw_others/star_gold_tmpl`` 灰度(入库时已转三通道,gray 与原二值图同值)。
    """
    global _STAR_TMPL_CACHE
    if _STAR_TMPL_CACHE is None:
        from one_dragon.base.screen.template_loader import TemplateLoader

        ti = TemplateLoader().get_template(_STAR_LOOK_TMPL_DIR, 'star_gold_tmpl')
        _STAR_TMPL_CACHE = ti.gray if ti is not None else None
    return _STAR_TMPL_CACHE


#: 星外观模板缓存:(灰度小图, 单通道掩码);读不到不缓存,下次再试。
_STAR_LOOK_TMPL_CACHE: tuple[MatLike, MatLike] | None = None
_star_look_warn_reasons: set[str] = set()


def _load_star_look_tmpl() -> tuple[MatLike, MatLike] | None:
    """加载星外观模板,返回 (灰度小图, 单通道掩码);读不到返 None(面积不到下限的峰一律不收,行为同旧门槛)。"""
    global _STAR_LOOK_TMPL_CACHE
    if _STAR_LOOK_TMPL_CACHE is not None:
        return _STAR_LOOK_TMPL_CACHE
    from one_dragon.base.screen.template_loader import TemplateLoader

    tmpl = _load_star_tmpl()
    ti = TemplateLoader().get_template(_STAR_LOOK_TMPL_DIR, _STAR_LOOK_TMPL_ID)
    gray: MatLike | None = None
    mask: MatLike | None = None
    reason: str | None = None
    if tmpl is None or ti is None or ti.raw is None or ti.mask is None:
        reason = '模板文件缺失'
    else:
        gray = ti.gray
        mask = ti.mask if ti.mask.ndim == 2 else cv2.cvtColor(ti.mask, cv2.COLOR_RGB2GRAY)
        if gray is None or mask is None or gray.shape[:2] != tmpl.shape[:2]:
            reason = '与二值模板尺寸不一致'
            gray = None
            mask = None
    if reason is not None:
        if reason not in _star_look_warn_reasons:
            _star_look_warn_reasons.add(reason)
            log.warning(f'星外观模板读不到({reason}):面积不到下限的峰一律不收,胖星照读')
        return None
    _STAR_LOOK_TMPL_CACHE = (gray, mask)
    return _STAR_LOOK_TMPL_CACHE


def _star_look_map(region: MatLike) -> MatLike | None:
    """星外观模板在搜索带上的带掩码匹配结果图。输入 region = 槽位裁片的底部中央带(RGB),输出单通道浮点图;模板读不到返 None。"""
    loaded = _load_star_look_tmpl()
    if loaded is None:
        return None
    gray_tmpl, mask = loaded
    return cv2.matchTemplate(cv2.cvtColor(region, cv2.COLOR_RGB2GRAY), gray_tmpl,
                             cv2.TM_CCOEFF_NORMED, mask=mask)


def _star_look_score(res: MatLike, py: int, px: int) -> float | None:
    """峰 (py, px) 的外观分:结果图上该位置上下左右各 1 像素内的最高分(边界截断);范围内没有有限数返 None。
    取邻域最高是因为峰在金色掩码上的位置和灰度上对得最齐的位置常差 1 像素。"""
    window = res[max(0, py - 1):py + 2, max(0, px - 1):px + 2]
    finite = window[np.isfinite(window)]
    if finite.size == 0:
        return None
    return float(finite.max())


def _gold_star_mask(region: MatLike) -> MatLike:
    """普通卡的金星掩码:HSV 金色范围 + 3x3 闭运算。输入 ``region`` = 槽位裁片的底部中央带(RGB),输出二值图。"""
    hsv = cv2.cvtColor(region, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, _STAR_GOLD_LO, _STAR_GOLD_HI)
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))


def _aura_star_mask(region: MatLike) -> MatLike:
    """光环持有者卡的白芯蓝边星掩码(颜色范围见 ``_AURA_STAR_BLUE_*`` / ``_AURA_STAR_WHITE_*``),
    再把卡框底边亮线所在的整行清零(判据见 ``_AURA_ROW_FULL_COVERAGE``)。
    输入 ``region`` = 槽位裁片的底部中央带(RGB),输出二值图。"""
    hsv = cv2.cvtColor(region, cv2.COLOR_RGB2HSV)
    mask = (cv2.inRange(hsv, _AURA_STAR_BLUE_LO, _AURA_STAR_BLUE_HI)
            | cv2.inRange(hsv, _AURA_STAR_WHITE_LO, _AURA_STAR_WHITE_HI))
    mask[(mask > 0).mean(axis=1) >= _AURA_ROW_FULL_COVERAGE, :] = 0
    return mask


def _star_shape_ok(mask: MatLike, py: int, px: int, th: int, tw: int, gate: _StarGate,
                   look_res: MatLike | None = None) -> bool:
    """peak 局部形状校验:模板窗 ``mask[py:py+th, px:px+tw]`` 内最大轮廓的 area 在
    ``[gate.area_min, _STAR_AREA_MAX]``、长宽比在 ``[_STAR_ASPECT_MIN, gate.aspect_max]``、
    圆度 > ``gate.circ_min`` 才算一颗星(滤衣饰碎块与细长条);面积够下限直接过,面积不足的峰
    (瘦星)改看外接框短边 ≥ ``_STAR_EXTENT_MIN`` 且外观分 ≥ ``gate.look_min``。"""
    local = mask[py:py + th, px:px + tw]
    if local.size < th * tw:
        return False
    lc, _ = cv2.findContours(local, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cc = max(lc, key=cv2.contourArea) if lc else None
    if cc is None:
        return False
    la = cv2.contourArea(cc)
    perim = cv2.arcLength(cc, True)
    _, _, bw, bh = cv2.boundingRect(cc)
    aspect = bw / bh if bh > 0 else 0
    circ = 4 * np.pi * la / perim / perim if perim > 0 else 0
    if not (la <= _STAR_AREA_MAX
            and _STAR_ASPECT_MIN <= aspect <= gate.aspect_max
            and circ > gate.circ_min):
        return False
    if la >= gate.area_min:
        return True
    # 面积不足的峰(瘦星):短边 + 外观分两条都过才算星;外观分只在这里才取。
    if gate.look_min is None or look_res is None or min(bw, bh) < _STAR_EXTENT_MIN:
        return False
    score = _star_look_score(look_res, py, px)
    return score is not None and score >= gate.look_min


def _center_star_row(row: list[tuple[int, int]], region_w: int, tw: int, tol: float) -> list[tuple[int, int]]:
    """星组居中校验(蓝白星路径用,``tol`` = ``_AURA_CENTER_TOL``,为什么只给蓝白星路径用见该常量注释)。
    ``row`` = 同一行的峰 ``[(py, px), ...]``;星组中心 = 最左、最右两个模板窗的中点。
    中心离搜索区中点超过 ``tol`` 就去掉离中点最远的峰再看;只剩一个仍不居中 = 那不是星,返回空列表。"""
    cx = region_w / 2
    kept = sorted(row, key=lambda p: p[1])
    while kept:
        center = (kept[0][1] + kept[-1][1]) / 2 + tw / 2
        if abs(center - cx) <= tol:
            break
        if len(kept) == 1:
            return []
        kept.remove(max(kept, key=lambda p: abs(p[1] + tw / 2 - cx)))
    return kept


def _count_star_peaks(mask: MatLike, tmpl: MatLike, gate: _StarGate,
                      region: MatLike | None = None) -> int:
    """在二值 ``mask`` 上数四角星:模板匹配 → 阈值 ``_STAR_TM_THRESH`` → NMS 分离紧贴的星 → 局部形状校验 → 行对齐取星最多的一行 →(门槛要求时)星组居中校验;没有合格的峰返回 0。
    行对齐:衣饰可能过形状门但 y 偏上不在星行上(真星 N 颗 = 水平一排,同 y ±4px),过形状门的峰按行聚类,只取峰最多的一行(平局取 y 大者——星行在底部)。
    ``region`` = 搜索带 RGB,门槛要求外观分时用它算外观结果图(峰去重后、形状校验前,整次调用只算一次)。"""
    th, tw = tmpl.shape[:2]
    if mask.shape[0] < th or mask.shape[1] < tw:
        return 0
    res = cv2.matchTemplate(mask, tmpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, _ = cv2.minMaxLoc(res)
    if max_val < _STAR_TM_THRESH:
        return 0
    # NMS:互距 > tw*0.6(分离紧贴的 2 星)
    min_dist = tw * 0.6
    ys, xs = np.where(res >= _STAR_TM_THRESH)
    pts = sorted(zip(ys, xs, strict=True), key=lambda p: res[p[0], p[1]], reverse=True)
    peaks: list[tuple[int, int]] = []
    for y, x in pts:
        if all((y - py) ** 2 + (x - px) ** 2 > min_dist ** 2 for py, px in peaks):
            peaks.append((int(y), int(x)))
    look_res = _star_look_map(region) if (gate.look_min is not None and region is not None) else None
    passed: list[tuple[int, int]] = [
        (py, px) for py, px in peaks if _star_shape_ok(mask, py, px, th, tw, gate, look_res)]
    if not passed:
        return 0
    rows: list[list[tuple[int, int]]] = []
    for py, px in sorted(passed, key=lambda p: p[0]):
        if rows and abs(py - rows[-1][0][0]) <= 4:
            rows[-1].append((py, px))
        else:
            rows.append([(py, px)])
    best = max(rows, key=lambda r: (len(r), r[0][0]))
    if gate.center_tol is not None:
        return len(_center_star_row(best, mask.shape[1], tw, gate.center_tol))
    return len(best)


def read_star_opt(crop: MatLike) -> int | None:
    """数角色卡底部的星(星级);``crop`` = 槽位 RGB 裁片(含立绘 + 底部星行)。两套配色走同一条模板匹配流水线(``_count_star_peaks``),只换掩码:普通卡金星 / 光环持有者白芯蓝边星(金色一颗都没找到才试,原因见 ``_AURA_STAR_BLUE_LO`` 注释)。
    不用数连通域:星紧贴、衣服又有金色装饰,连通域法会把紧贴的星连成一块;模板匹配逐星打分,NMS 分离紧贴,形状校验滤衣饰。面积不到下限的峰按外接框短边和外观分判(瘦星;星外观模板读不到时退回旧门槛)。
    :return: 星级(≥1);没数到星(空图 / 无匹配 / 模板缺 / 数出的不像星)→ None。给 bot 用的保守值 1 由 identify_slots 记进 Unit.star(那个字段是整数)。
    """
    if crop is None or crop.size == 0:
        return None
    tmpl = _load_star_tmpl()
    if tmpl is None:
        return None
    h, w = crop.shape[:2]
    region = crop[int(h * 0.65):, int(w * 0.15):int(w * 0.85)]  # 底部中央带(cy>0.65,盖前排0.72)
    if region.size == 0:
        return None
    count = _count_star_peaks(_gold_star_mask(region), tmpl, _GOLD_STAR_GATE, region=region)
    if count == 0:
        # 蓝白星路径跑在没找到金星的格子上,格子未必是卡(结算数字、面板白边都会进这套掩码):
        # 一张卡最多 3 颗星,数出更多说明数到的不是星,按没找到处理。
        count = _count_star_peaks(_aura_star_mask(region), tmpl, _AURA_STAR_GATE)
        if count > 3:
            count = 0
    return count if count > 0 else None


# ===== 合成特效帧态门 =====
# 判定本帧是否处于 3合1 星爆动画/拖拽合成过渡窗:特效帧 read_star_opt 读数不可信,消费方保旧并冻结防抖计数(冻结非清零,动画后的干净回退帧仍能确认)。
# 两签名任一命中即特效帧:①前排带严橙金连通域(≥9px)计数达阈;②满席红横幅带红主导占比达阈。单正样本标定,漏检由既有防抖兜底;星爆严窗不能复用金星 _STAR_GOLD(会吃进亮色立绘背景/金发)。
_STARBURST_GOLD_LO: tuple[int, int, int] = (22, 60, 248)
_STARBURST_GOLD_HI: tuple[int, int, int] = (40, 255, 255)
_MERGE_EFFECT_FRONT_BAND: tuple[int, int, int, int] = (400, 420, 1500, 580)
#: 星爆粒子连通域面积下限(px;负样本卡面金装饰最大域 8px,真爆点 12-133)
_MERGE_EFFECT_COMP_MIN_AREA: int = 9
#: ≥9px 粒子域数阈值(星爆帧 8 / 负样本全 0;取 3 居中)
_MERGE_EFFECT_GOLD_MIN_COMPS: int = 3
#: 满席警告横幅带(1080p;x1,y1,x2,y2 实测横幅位置)
_BENCH_FULL_BANNER_RECT: tuple[int, int, int, int] = (470, 515, 1450, 555)
#: 横幅红主导判定:R − max(G,B) > 本值算红主导像素(横幅深红底+红字实测)
_BANNER_RED_DOM_DIFF: int = 40
#: 横幅红主导占比阈值(拖拽帧 0.138 / 负样本 ≤0.013;取 0.06 居中)
_BANNER_RED_DOM_MIN: float = 0.06


def is_merge_effect_frame(screen: MatLike | None) -> bool:
    """合成特效帧态判定:当前帧处于 3合1 星爆动画 / 拖拽合成过渡窗内 → True(read_star_opt 读数不可信,消费方保旧)。
    判据 = 两签名任一命中(标定数字与边界见上方常量块注释):前排带星爆粒子连通域计数 / 满席警告横幅红主导占比。
    ``screen`` = 全帧 RGB;None / 非 1080p 越界 / 任何异常 → False(不拦,防抖主干仍兜底)。
    """
    if screen is None:
        return False
    try:
        h, w = screen.shape[:2]
        # ① 星爆粒子:前排带严橙金连通域计数
        x1, y1, x2, y2 = _MERGE_EFFECT_FRONT_BAND
        if y2 <= h and x2 <= w:
            band = screen[y1:y2, x1:x2]
            hsv = cv2.cvtColor(band, cv2.COLOR_RGB2HSV)
            mask = cv2.inRange(hsv, _STARBURST_GOLD_LO, _STARBURST_GOLD_HI)
            nlab, lab = cv2.connectedComponents(mask)
            big = sum(1 for i in range(1, nlab)
                      if int((lab == i).sum()) >= _MERGE_EFFECT_COMP_MIN_AREA)
            if big >= _MERGE_EFFECT_GOLD_MIN_COMPS:
                return True
        # ② 满席警告横幅:红主导像素占比
        bx1, by1, bx2, by2 = _BENCH_FULL_BANNER_RECT
        if by2 <= h and bx2 <= w:
            reg = screen[by1:by2, bx1:bx2].astype(np.int32)
            r, g, b = reg[:, :, 0], reg[:, :, 1], reg[:, :, 2]
            if float(((r - np.maximum(g, b)) > _BANNER_RED_DOM_DIFF).mean()) \
                    >= _BANNER_RED_DOM_MIN:
                return True
        return False
    except Exception:   # noqa: BLE001  判据 best-effort;异常=不拦
        return False


def identify_slots(
    screen: MatLike,
    templates: AvatarTemplates,
    slots: list[tuple[int, Rect]],
    row: str,
    min_inliers: int = 10,
    live_only: bool = False,
    center_gate: bool = False,
    variant_keys: set[str] | None = None,
    skip_upscale_slots: Container[int] | None = None,
    *,
    star_unread: set[int] | None = None,
) -> list[tuple[int, Unit]]:
    """纯 CV:按槽位裁切 → SIFT 识别 → 命中列表(离线可测,无 ctx 依赖);空槽 / 低内点 / 歧义 / 非 roster 跳过不进列表,equips 恒空表(身份链不读装备,装备在 ``read_row_equipped`` 独立通道)。``row`` = ``"front"`` / ``"back"``(已上阵排,开拓者形态归一依据)或 ``""``(备战栏,无归一)。
    ``live_only``(部署排):命中主档且该角色有现场变体 → 拒——plaza 官方插画对棋盘 3D 站立小人是跨域匹配、分数不稳,漏读走「未知」可见,好过跨域弱命中毒板面;主档内点 ≥ ``_LIVE_ONLY_PLAZA_STRONG`` 例外放行,变体必须真窗口采。
    ``center_gate``(部署排):卡宽(~170px)大于槽窗(~142px),槽裁片必然渗入邻卡边缘,True 时走中心归属门(扩展窗假设的投影中心落在本槽核内才认领);False = 旧逐槽裁片路径(备战栏 / 商店无渗漏)。
    ``skip_upscale_slots`` = 不做放大重比的槽位号集合(与 ``slots`` 的槽位号同一套编号;None = 都做),到原尺寸认不出、要放大重比时才问成员,见 identify_character 的 ``allow_upscale``。
    ``star_unread`` = 调用方给的集合,认出了角色、但没数到星(:func:`read_star_opt` 给 None)的格子号由被调方放进去;
    [索引定义] 格子号 = ``slots`` 里的槽号(排内从 1 数的画面物理格子号),取值时机 = 函数返回的时候(被当成残影剔掉的格子不在内)。
    不给(None)= 不记,行为和以前完全一样;``Unit.star`` 的值不受它影响(没数到星照旧记 1)。
    """
    hits: list[tuple[int, Unit, int]] = []   # (slot_idx, unit, inliers) 去重用
    _has_variant: set[str] | None = None
    if live_only:
        # 变体主档集可由调用方注入(全库口径):漏斗传的是缩小子集模板字典,子集内推导会漏「主档在子集、变体不在」的拒收判定 → live_only 语义必须恒基于全库。
        # 默认 None = 从传入 templates 推导,旧调用零变化;系统单位变体全为同域棋盘头像,不进拒收集。
        _has_variant = variant_keys if variant_keys is not None else \
            _full_variant_keys(templates)
    for slot_idx, rect in slots:
        if center_gate:
            crop, avatar_id, inliers = _identify_center_gated(
                screen, rect, templates, min_inliers, live_only, _has_variant)
        else:
            crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
            avatar_id, inliers = identify_character(
                crop, templates, min_inliers=min_inliers, return_key=live_only,
                allow_upscale=partial(_upscale_allowed, skip_upscale_slots, slot_idx))
            if avatar_id is not None and live_only:
                # 主档命中但该角色有现场变体(变体没赢)→ 跨域弱命中拒(见 live_only 参数说明)
                if '#' not in avatar_id and avatar_id in _has_variant:
                    avatar_id = None
                else:
                    avatar_id = avatar_id.split('#')[0]
        if avatar_id is None:
            # 认不出的格子不进命中列表;它是空还是有东西认不出,由读链后面的占用判断定(未知格候选)。
            continue
        name = resolve_char_name(avatar_id)
        if name is None:
            continue
        star_opt = read_star_opt(crop)
        if star_unread is not None and star_opt is None:
            star_unread.add(slot_idx)
        hits.append((slot_idx, Unit(
            char_id=name,
            star=(1 if star_opt is None else star_opt),   # 没数到星记 1,给 bot 用的保守值
            equips=[],
        ), inliers))
    # 相邻幽灵去重(见 docstring):同名相邻双命中,低分 < 高分×0.5 → 剔低分
    drop: set[int] = set()
    for i, (s1, c1, n1) in enumerate(hits):
        for j, (s2, c2, n2) in enumerate(hits):
            if i >= j or c1.char_id != c2.char_id or abs(s1 - s2) != 1:
                continue
            lo, hi = (i, j) if n1 < n2 else (j, i)
            if hits[lo][2] < _GHOST_RATIO * hits[hi][2]:
                drop.add(lo)
    if star_unread is not None and drop:
        star_unread.difference_update(hits[k][0] for k in drop)   # 被当成残影剔掉的那一格不算
    return [(_s, c) for k, (_s, c, _n) in enumerate(hits) if k not in drop]


def _upscale_allowed(skip_upscale_slots: Container[int] | None, slot_idx: int) -> bool:
    """这一格能不能放大重比;identify_character 原尺寸认不出时才调。"""
    return skip_upscale_slots is None or slot_idx not in skip_upscale_slots


#: 相邻幽灵判定比:同名相邻双命中,低分 < 高分×本值 → 剔低分为残影。
#: 依据:角色卡比槽窗宽(约 170 vs 142px),渗入邻窗的只是残片、分数远低于真身;真双副本两窗各自完整、分数相近,不受影响。
_GHOST_RATIO: float = 0.5

#: 部署排识别门槛(identify_character min_inliers 覆盖值):真窗口实测空槽最高 0 分、占用位命中 ≥30,15 取中间防御值(拦裁边残影/跨域弱命中),非紧标定。
#: 备战栏卡槽背景同样干净(真命中 35-57),保持默认 10 不抬高。
_DEPLOYED_MIN_INLIERS: int = 15

#: 部署排只认现场 art:plaza 官方 art(插画)对棋盘 3D 站立小人是跨域匹配、弱命中,不做部署排身份依据;现场变体(真窗口 raw_board)同域强命中,空槽零假阳。
#: 漏读代价(未知位,对账可见)< 跨域弱命中毒化代价。变体必须真窗口采——错位残片变体会致 live_only 假阴丢读。
_DEPLOYED_LIVE_ONLY: bool = True

#: 部署排中心归属门开关(前置 = 卡宽>槽窗的渗漏几何事实,见
#: identify_slots center_gate 参数说明)。生产部署排恒开;备战栏/商店走旧路径。
_DEPLOYED_CENTER_GATE: bool = True

#: 中心归属门的横向扩展量(px)。卡宽~170 − 槽窗宽~142 ≈ 28px 渗漏 → 35 覆盖
#: 整卡渗漏带并留余量;过大把隔壁邻卡整卡拉进窗徒增假设数,不改判别。
_DEPLOYED_EXPAND_PAD: int = 35

#: live_only 强主档例外门槛(内点)。跨域弱命中带实测上限 29(33 帧板面基准,
#: 空槽全库最高内点),真命中中位数 ~45 → 40 居中:高于弱带上限
#: 11px,低于中位数;真命中 30-39 的变体角色仍被拒(漏读方向,对账可见)。
_LIVE_ONLY_PLAZA_STRONG: int = 40


def _identify_center_gated(
    screen: MatLike,
    rect: Rect,
    templates: AvatarTemplates,
    min_inliers: int,
    live_only: bool,
    has_variant: set[str] | None,
) -> tuple[MatLike, str | None, int]:
    """部署排单槽中心归属识别:横向扩展窗(``_DEPLOYED_EXPAND_PAD``,y 不扩——渗漏只在 x 向)取全库假设,双重位置门(homography 投影中心 x 落在本槽核内且裁决计核内内点——邻卡渗漏假设的中心在邻槽,几何出局),认领后走 ``currency_war_char_id._resolve_best`` 统一裁决。
    色相仲裁喂原槽窗裁片——扩展窗含邻卡会带偏同型异色对的色相符号。
    :return: ``(crop, 模板键 or None, 内点)``;crop = 原槽窗裁片(star 读取等后续消费与旧路径同几何),内点 = 胜出假设核内数。
    """
    from sr_od.application.currency_war.obs.currency_war_char_id import (
        _resolve_best,
        identify_hypotheses,
    )
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    pad = _DEPLOYED_EXPAND_PAD
    ex1 = max(0, rect.x1 - pad)
    ex2 = min(int(screen.shape[1]), rect.x2 + pad)
    exp = screen[rect.y1:rect.y2, ex1:ex2]
    hyps = identify_hypotheses(
        exp, templates,
        core_range=(rect.x1 - ex1, rect.x2 - ex1))
    # 中心归属:投影中心(扩展窗坐标)→ 全图 x ∈ 本槽核才认领;计分=核内内点
    owned = [(cid, inl_core) for cid, _inl, cx, inl_core in hyps
             if rect.x1 <= ex1 + cx <= rect.x2]
    key, inliers = _resolve_best(owned, crop, min_inliers, 1.5, True)
    if key is not None and live_only:
        if '#' not in key and has_variant and key in has_variant \
                and inliers < _LIVE_ONLY_PLAZA_STRONG:
            return crop, None, inliers
        key = key.split('#')[0]
    return crop, key, inliers


def _ctx_slots(ctx: SrContext, prefix: str, count: int) -> list[tuple[int, Rect]]:
    """从 ctx screen_info 取 ``{prefix}-1..{count}`` 的 (slot_idx, rect);area 缺失 → 跳过。"""
    out: list[tuple[int, Rect]] = []
    for i in range(1, count + 1):
        rect = _area_rect(ctx, f'{prefix}-{i}')
        if rect is not None:
            out.append((i, rect))
    return out


def _session_level(ctx: SrContext) -> int | None:
    """状态容器 level 读口(布局选档用,后排槽数由 level 驱动);无 session / 无值(含离线)→ None,调用方退 6 槽基线。"""
    try:
        m = ctx.cw_match
        if m is None or m.session is None:
            return None
        from sr_od.application.currency_war.kernel.cw_game_state import (
            game_state_of,
        )
        st_lv = game_state_of(m.session).level.value
        return int(st_lv) if st_lv else None
    except Exception:   # noqa: BLE001
        return None


def _level_trusted(ctx: SrContext) -> bool | None:
    """level 可信位读口 → 三态:``True`` = 状态容器 level 当前值来自真读观察(Field.source='observation');``False`` = 沿用态(source='carried',兜底帧不写状态容器,沿用值非新证);无 session / level 从未观察 → ``None`` = 未声明。
    布局公式等 level 消费方共用本定义,不各写一份「什么算可信 level」。"""
    try:
        m = ctx.cw_match
        if m is None or m.session is None:
            return None
        from sr_od.application.currency_war.kernel.cw_game_state import (
            game_state_of,
        )
        _lv = game_state_of(m.session).level
        if _lv.value is None:
            return None
        return _lv.source == 'observation'
    except Exception:   # noqa: BLE001
        return None


def identify_front_row(
    ctx: SrContext, screen: MatLike, templates: AvatarTemplates, session=None,
    *, star_unread: set[int] | None = None,
) -> list[tuple[int, Unit]]:
    """只认人:前排 4 格 → ``[(排内 1 基槽号, Unit)]``;空槽、认不出 → 不进命中列表(宁缺勿造)。
    纯计算(无文字识别、不写日志和证据、不看帧标记),可放进工作线程;备战识别入口在主线程调它——认完前排才能算后排格数(见 :func:`cw_back_layout.front_summon_extra`)。
    :param session: 局会话;传了认角色走三层漏斗(:func:`identify_slots_tiered`,漏斗状态挂会话上,读写都在这一次调用里),不传走全库(:func:`identify_slots`)。
    :param star_unread: 没数到星的格子号集合,原样转交底层(口径见 :func:`identify_slots`);None = 不记。
    """
    if session is None:
        return identify_slots(screen, templates, _ctx_slots(ctx, '前排', 4), 'front',
                              min_inliers=_DEPLOYED_MIN_INLIERS,
                              live_only=_DEPLOYED_LIVE_ONLY,
                              center_gate=_DEPLOYED_CENTER_GATE,
                              star_unread=star_unread)
    return identify_slots_tiered(session, screen, templates, _ctx_slots(ctx, '前排', 4),
                                 'front',
                                 min_inliers=_DEPLOYED_MIN_INLIERS,
                                 live_only=_DEPLOYED_LIVE_ONLY,
                                 center_gate=_DEPLOYED_CENTER_GATE,
                                 star_unread=star_unread)


def identify_back_row(
    ctx: SrContext, screen: MatLike, templates: AvatarTemplates, layout: dict, session=None,
    *, star_unread: set[int] | None = None,
) -> tuple[list[tuple[int, Unit]], list[tuple[int, Rect]] | None]:
    """只认人:后排角色 → ``(后排命中对, 后排读的时候用的槽位表)``;空槽、认不出 → 不进命中列表(宁缺勿造)。纯计算,可放进工作线程。
    :param layout: :func:`cw_back_layout.resolve_back_slots` 的返回,由调用方认完前排后在主线程算好传入(它带文字识别、会留证、会写状态,不能进工作线程)。单帧未知 → 后排命中恒空表、槽位表 None;冻结 → 退 6 格基线继续认;已知 → 按档位前缀取槽位表(画面档缺档退 6 格基线)。
    :param star_unread: 没数到星的格子号集合,原样转交底层(口径见 :func:`identify_slots`);None = 不记。
    :return: 槽位表为 None = 后排没读。
    """
    from sr_od.application.currency_war.obs.cw_back_layout import (
        back_row_slot_rects_ctx,
        fallback_back_slots,
    )
    if layout.get('unknown'):
        back_slots = fallback_back_slots() if layout.get('frozen') else None
    else:
        back_slots = back_row_slot_rects_ctx(ctx, layout['prefix']) or fallback_back_slots()
    if back_slots is None:
        return [], None  # 单帧未知:跳过后排身份读(宁缺勿造)
    if session is None:
        back = identify_slots(screen, templates, back_slots, 'back',
                              min_inliers=_DEPLOYED_MIN_INLIERS,
                              live_only=_DEPLOYED_LIVE_ONLY,
                              center_gate=_DEPLOYED_CENTER_GATE,
                              star_unread=star_unread)
    else:
        back = identify_slots_tiered(session, screen, templates, back_slots, 'back',
                                     min_inliers=_DEPLOYED_MIN_INLIERS,
                                     live_only=_DEPLOYED_LIVE_ONLY,
                                     center_gate=_DEPLOYED_CENTER_GATE,
                                     star_unread=star_unread)
    return back, back_slots


def identify_deployed_row(
    ctx: SrContext, screen: MatLike, templates: AvatarTemplates, session=None,
) -> tuple[list[tuple[int, Unit]], list[tuple[int, Unit]], list[tuple[int, Rect]] | None, dict]:
    """认前排 → 算后排格数 → 认后排,连着做 → ``(前排命中对, 后排命中对, 后排槽位表, 选档结果)``。
    **只能在主线程调**:中间算后排格数带文字识别、会留证、会写状态;备战识别入口自己分步调(并行段把认前排、算后排格数放主线程,认后排放工作线程)。
    算后排格数带上「多一格」的两个信号(见 :mod:`cw_back_layout` 模块 docstring「召唤物占格」,缺了公式会少算一格);选档结果作第四项返回,外层 :func:`after_deployed_row_read` 拿它判档、留证。
    """
    from sr_od.application.currency_war.obs.cw_back_layout import (
        front_summon_extra,
        resolve_back_slots,
    )
    front = identify_front_row(ctx, screen, templates, session=session)
    layout = resolve_back_slots(ctx, screen, level=None, level_trusted=_level_trusted(ctx),
                                extra_slots=front_summon_extra(front))
    back, back_slots = identify_back_row(ctx, screen, templates, layout, session=session)
    return front, back, back_slots, layout


def after_deployed_row_read(
    ctx: SrContext, screen: MatLike, templates: AvatarTemplates, layout: dict,
    back: list[tuple[int, Unit]], back_slots: list[tuple[int, Rect]] | None,
    source: str = 'read_deployed_rows',
) -> None:
    """认完前排、后排角色以后的处理,只回主线程跑(两段都会留证):后排格数没建档时留证(带去重截图,不停机)、系统单位恒最右布局自检(:func:`check_system_unit_layout`)。
    :param back_slots: 后排读的时候用的槽位表;None = 单帧布局未知、后排没读,这时两段都不做。
    """
    if back_slots is None:
        return
    # 布局保留证据采集钩子:触发 = 对账原始格数 n_raw 未建档(∉ _LAYOUT_PREFIX)→ obs_conflict 留证 + 去重截图,不停机。
    # 不停机的原因:备战阶段是实时倒计时、战斗自动开打——停 bot ≠ 停游戏,画面会自行推进到结算,「停机保画面待采集」对实时制游戏是虚假承诺。
    # 帧态门(is_prep_like_frame)覆盖留证触发(过渡/动画帧不留证),另有 300s 节流。
    try:
        from sr_od.application.currency_war.obs.cw_back_layout import _LAYOUT_PREFIX
        # 未知帧 n_raw=None 不覆盖本钩子(未知态保留证据已在 resolve 侧另落)
        if layout['n_raw'] is not None and layout['n_raw'] not in _LAYOUT_PREFIX:
            from sr_od.application.currency_war.kernel.cw_obs_core import (
                is_prep_like_frame,
            )
            if not is_prep_like_frame(ctx, screen):
                from one_dragon.utils.log_utils import log as _log0
                _log0.info('[cw-hook][layout] 后排 %s 格无档但帧非备战态'
                           '→ 跳过(过渡帧防误触)', layout['n_raw'])
            else:
                from sr_od.application.currency_war.kernel.cw_observe import (
                    obs_conflict,
                )
                obs_conflict(
                    'back_layout_unarchived_grid', layout['n_raw'], layout['cv_n'], screen,
                    verdict=('留证采集-后排档未建档(W209i 降级不停机:实时制'
                             '游戏停 bot 不停游戏,run 27 停机画面自行推进到'
                             '结算实证);本行含去重截图,坐标采集需人工在场'
                             '经 MCP 交互(拖角色逐位实锤),画面可能已推进'
                             '——以截图为准;流程:暗框初测槽位 x → 拖角色'
                             '逐位验证 → upsert 对应档 area → _LAYOUT_PREFIX'
                             ' 登记档位 → 本留证自然停发(2026-08-26 佩佩局'
                             ' 7 格即按此流程闭合)'),
                    source=source, cap=layout['cap'],
                    level=layout['level'], formula=layout['formula_raw'],
                    cv_readings=layout.get('cv_readings'))
    except Exception:   # noqa: BLE001  钩子 best-effort,绝不阻塞身份读取
        pass
    # 系统单位恒最右布局自检:便宜的常设布局判别器,best-effort
    check_system_unit_layout(screen, back, back_slots, templates, source=source)


def read_deployed_rows(ctx: SrContext, screen: MatLike, templates: AvatarTemplates,
                       ) -> tuple[list[tuple[int, Unit]], list[tuple[int, Unit]]]:
    """舞台已上阵角色(前排 4 + 后排 N)→ (前排命中对, 后排命中对):认一遍 + 认完以后的处理。**只能在主线程调**(中间算后排格数带文字识别、会留证、会写状态)。
    空槽 / 未识别 → 不进该排命中列表;双行全空 = 失读,调用方走 carried(宁缺勿造)。
    布局未知态:单帧未知 → 只返前排(跳过后排读,后排命中恒空表);冻结帧(连续 3 未知)→ 读类退 6 档基线继续读。不进 ``read_game_state``(见模块 docstring)。
    """
    front, back, back_slots, layout = identify_deployed_row(ctx, screen, templates)
    after_deployed_row_read(ctx, screen, templates, layout, back, back_slots)
    return front, back


# 系统单位布局自检容差(px):模型 = 系统单位恒最右,实测 x 与所选档右格中心差 >40 = 选错档;40 < 半格宽 71,错一个格位(142)必超。
_SYSTEM_UNIT_LAYOUT_TOL_PX: int = 40
# 自检扫描带(x 带:覆盖 6/8 格全部布局 + 幻影时代的假想范围;y = 后排槽带)
_SYS_CHECK_X1, _SYS_CHECK_X2 = 250, 1700
_SYS_CHECK_Y1, _SYS_CHECK_Y2 = 600, 740
_sysunit_conflict_ts: dict[str, float] = {}


def _sift_locate_x(band: MatLike, templates: AvatarTemplates, char_id: str,
                   x_off: int) -> float | None:
    """SIFT 单点定位:在 band(后排带灰度)里定位 ``char_id`` 模板 → 画面 x 坐标。

    同 ``identify_character`` 的 SIFT 机制,但用 homography 投影模板中心(部分
    可见也能定位,优于 TM——TM 要求模板 ≤ band 且狸猫兄弟灰度互撞)。定位失败 → None。
    """
    from sr_od.application.currency_war.obs.currency_war_char_id import (
        _ratio_good,
        ransac_locate_x,
    )
    entry = templates.get(char_id)
    if entry is None:
        return None
    _g, tkp, tdesc = entry
    skp, sdesc = sift_detect(band)
    if sdesc is None or tdesc is None or len(skp) < 4 or len(tkp) < 4:
        return None
    good = _ratio_good(tdesc, sdesc)
    if len(good) < 8:
        return None
    return ransac_locate_x(tkp, skp, good, _g, x_off)


def check_system_unit_layout(
    screen: MatLike,
    back_hits: list[tuple[int, Unit]],
    back_slots: list[tuple[int, Rect]],
    templates: AvatarTemplates,
    source: str = 'read_deployed_rows',
) -> None:
    """系统单位恒最右布局自检(常设判别器):后排读到系统单位时 SIFT 实测其 x,与所选档最右 k 格中心(k = 系统单位数)交叉核对,任一差 > ``_SYSTEM_UNIT_LAYOUT_TOL_PX`` → ``obs_conflict('layout_mismatch_by_system_unit')``(节流 300s)。纯读 best-effort,失败不抛。
    恒最右假定只对 ``SystemUnit.rightmost`` 为 True 的成员成立(奇遇伙伴右邻格可留空),非 rightmost 成员不进本自检,防误报;姵姵外观与佩佩相同,识别走佩佩条目。
    """
    import time as _time

    try:
        sys_units = []
        for _s, c in (back_hits or []):
            if not c.char_id or c.char_id not in _CW.system_unit_roster:
                continue
            if not _CW.system_units[c.char_id].rightmost:
                continue   # 非 rightmost 成员(奇遇伙伴族)免恒最右自检
            sys_units.append(c.char_id)
        if not sys_units:
            return
        band = cv2.cvtColor(screen[_SYS_CHECK_Y1:_SYS_CHECK_Y2,
                                   _SYS_CHECK_X1:_SYS_CHECK_X2],
                            cv2.COLOR_RGB2GRAY)
        located = []
        for cid in sys_units:
            x = _sift_locate_x(band, templates, cid, _SYS_CHECK_X1)
            if x is not None:
                located.append((cid, x))
        if not located:
            return
        located.sort(key=lambda t: t[1])
        centers = sorted((r.x1 + r.x2) / 2 for _i, r in back_slots)
        k = min(len(located), len(centers))
        for (cid, x), exp in zip(located[-k:], centers[-k:], strict=True):
            if abs(x - exp) > _SYSTEM_UNIT_LAYOUT_TOL_PX:
                now = _time.monotonic()
                if now - _sysunit_conflict_ts.get(source, -1e9) < 300.0:
                    return
                _sysunit_conflict_ts[source] = now
                from sr_od.application.currency_war.kernel.cw_observe import (
                    obs_conflict,
                )
                obs_conflict(
                    'layout_mismatch_by_system_unit', exp, round(x, 1), screen,
                    verdict=(f'留证-系统单位({cid})实测 x={x:.0f} 与所选档右格中心 '
                             f'{exp:.0f} 差>{_SYSTEM_UNIT_LAYOUT_TOL_PX}px → 布局选错档'
                             f'(恒最右模型);处理:核该局 level 与所用档,'
                             f'交互实锤(拖角色/详情面板)后校正 screen_info 布局'),
                    source=source, char_id=cid)
                return
    except Exception:   # noqa: BLE001  自检 best-effort,绝不阻塞身份读取
        pass


def identify_bench_row(
    ctx: SrContext, screen: MatLike, templates: AvatarTemplates, session=None,
    *, star_unread: set[int] | None = None,
) -> list[tuple[int, Unit]]:
    """只认人:备战席 9 个槽里的角色 → ``(物理槽号, Unit)`` 命中对(纯计算,可以放进工作线程)。

    空槽、认不出、槽里放的是物品(武装箱、秘典这类,不是角色)→ 不进命中列表;物品由
    :func:`after_bench_row_read` 另认,占用却认不出的格子也由它记成未知格。``session`` 的语义同 :func:`identify_front_row`。
    ``star_unread`` = 没数到星的格子号集合,原样转交底层(口径见 :func:`identify_slots`,格子号 = 备战栏物理槽号);None = 不记。
    物品模板精确档认出的槽位不做放大重比(原尺寸认不出时才对那一格跑物品模板):那一格的身份由模板定,
    放大后也认不出角色;模板没认出的物品变体不在其中,照旧走放大重比、照旧认不出,记成未知格。
    """
    slots = _ctx_slots(ctx, '备战栏', 9)
    item_slots = _BenchItemSlots(screen, slots)
    if session is None:
        return identify_slots(screen, templates, slots, '', skip_upscale_slots=item_slots,
                              star_unread=star_unread)
    return identify_slots_tiered(session, screen, templates, slots, '', min_inliers=10,
                                 skip_upscale_slots=item_slots,
                                 star_unread=star_unread)


def active_bench_capacity(ctx: SrContext, session: object = None) -> int:
    """备战席视图该有几格(活跃容量)。实时帧 = 对局状态里登记的效果定的活跃容量(active_capacity_limit);
    历史图不是正在跑的那一局,不看对局状态,给默认容量。"""
    if not frame_is_live():
        return BENCH_CAPACITY_DEFAULT
    return active_capacity_limit(gs_of_ctx(ctx, session))


def after_bench_row_read(
    ctx: SrContext, screen: MatLike, hits: list[tuple[int, Unit]], session=None,
    *, confirmed: Mapping[int, tuple[str, Unit | None]] | None = None,
    item_by_slot: Mapping[int, tuple[str, str]] | None = None,
    judge_unknown: bool = True,
) -> BenchView | None:
    """认完备战席角色以后的处理,只回主线程跑 → :class:`BenchView` | None:角色命中、占槽物品(kind 识别期细分)
    和未知格(占用却认不出,候选见 :func:`bench_unknown_candidates`)合成槽位视图。
    ``confirmed`` = 确认门给备战席的结果(格号 → ``('unit', 角色)`` / ``('empty', None)`` / ``('unknown', None)``):
    判成角色的并进命中,判成空的留空格,判成未知的和不在结果里的候选格记成未知格;
    不传 = 没有复核,候选格直接是未知格。
    ``item_by_slot`` = :func:`_bench_item_kind_by_slot` 的结果,调用方已经算过的就不重算。
    ``judge_unknown`` 为假 = 这一帧不判未知格(合成特效窗内读数不可信),占用却认不出的格子不记。
    表长 = 活跃备战席容量(kernel ``active_capacity_limit``,缺省 9)——防容量时限效果激活期观察按 9 槽覆盖 logic 容量值;零占用 → None(失读非全空):overlay 残留 / 动画帧 / 识别退化都会产空读,禁把「全槽空」当观察,调用方走 carried。
    :param session: 局会话;视图容量从它对应的状态容器取(不传 = 当前局),历史图给默认容量(:func:`active_bench_capacity`)。
    """
    capacity = active_bench_capacity(ctx, session)
    items = (_bench_item_kind_by_slot(ctx, screen) if item_by_slot is None
             else item_by_slot)
    if not judge_unknown:
        return _bench_view_of(hits or [], items, capacity=capacity)
    candidates = bench_unknown_candidates(ctx, screen, hits, capacity=capacity,
                                          item_by_slot=items)
    verdicts = dict(confirmed or {})
    merged = list(hits or [])
    named = {int(s) for s, _u in merged}
    merged += [(s, u) for s, (verdict, u) in verdicts.items()
               if verdict == 'unit' and u is not None and s not in named]
    unknown = {s for s in set(candidates) | set(verdicts)
               if verdicts.get(s, ('unknown', None))[0] == 'unknown'}
    return _bench_view_of(merged, items, capacity=capacity, unknown_slots=unknown)


def read_bench_view(ctx: SrContext, screen: MatLike, templates: AvatarTemplates) -> BenchView | None:
    """备战栏角色读链直产状态容器视图 → :class:`BenchView` | None(全库路径;漏斗版 = :func:`read_bench_view_tiered`)。用途:离线重建 / 漂移恢复 / 备战 heavy 观察。"""
    return after_bench_row_read(ctx, screen, identify_bench_row(ctx, screen, templates))


# 模板钉名对照:识别器命中即钉名——武装箱四模板分型(银灰=简易 / 金=进阶 / 彩镀钛=特权 / 红白=阿哈·简易)、星徽秘典双渲染注册表、专家邀请函。
# 品名随 kind 一并产出,消费 = _bench_view_of 带名构造(BenchSlot.item 身份轴)。tome = 观察专属来源,cw_investments.BENCH_ITEM_KINDS 不含(豁免);
# supply_box 四组/bookcard 为映射表成员,import 期互检见下。
_PINNED_SUPPLY_BOX: tuple[str, str] = ('supply_box', '简易武装箱')
_PINNED_ADV_SUPPLY_BOX: tuple[str, str] = ('supply_box', '进阶武装箱')
_PINNED_PRIV_SUPPLY_BOX: tuple[str, str] = ('supply_box', '特权武装箱')
_PINNED_AHA_SUPPLY_BOX: tuple[str, str] = ('supply_box', '阿哈·简易武装箱')
_PINNED_STAR_TOME: tuple[str, str] = ('tome', '星徽秘典')
_PINNED_BOOKCARD: tuple[str, str] = ('bookcard', '专家邀请函')
_PINNED_HIRE_LETTER: tuple[str, str] = ('bookcard', '5费聘用书')


def _validate_pinned_names_match_bridge() -> None:
    """import 期互检:武装箱四组 / 邀请函 / 聘用书的 (kind, 品名) 对照须与 ``cw_investments.BENCH_ITEM_KINDS`` 逐位一致——两表独立维护,漂移启动即炸(tome 豁免不在检域)。"""
    for _pinned in (_PINNED_SUPPLY_BOX, _PINNED_ADV_SUPPLY_BOX, _PINNED_PRIV_SUPPLY_BOX,
                    _PINNED_AHA_SUPPLY_BOX, _PINNED_BOOKCARD, _PINNED_HIRE_LETTER):
        if BENCH_ITEM_KINDS.get(_pinned[1]) != _pinned[0]:
            raise ValueError(
                f'观察端钉名对照与 BENCH_ITEM_KINDS 漂移:{_pinned!r} '
                f'(映射表值 = {BENCH_ITEM_KINDS.get(_pinned[1])!r})')


_validate_pinned_names_match_bridge()


def _bench_item_kind_by_slot(
        ctx: SrContext, screen: MatLike) -> dict[int, tuple[str, str]]:
    """备战栏占槽物品「(kind, 品名)」细分映射 → ``{物理槽号: (kind, 品名)}``(品名 ∈ 简易武装箱 / 进阶武装箱 / 特权武装箱 / 阿哈·简易武装箱 / 星徽秘典 / 专家邀请函 / 5费聘用书)。
    占位物品同样占备战席 1 槽,漏记 = 席满帧被当有空位,策略照幻影空位发买牌、游戏侧全部拒买;识别面 = 精确识别族,泛扫描档不入账(未建档变体记成未知格);构造序 boxes → tomes → bookcards → hire_letters,同槽多命中后写者胜。
    [索引定义] 键 = 备战栏物理槽 1..9(1 基,与 BenchView.slots 下标+1 同系);取值时机 = 调用帧现读快照(与 SIFT 命中同帧,跨帧失效)。
    """
    slots9 = _ctx_slots(ctx, '备战栏', 9)
    box_kinds = {'简易武装箱': _PINNED_SUPPLY_BOX, '进阶武装箱': _PINNED_ADV_SUPPLY_BOX,
                 '特权武装箱': _PINNED_PRIV_SUPPLY_BOX,
                 '阿哈·简易武装箱': _PINNED_AHA_SUPPLY_BOX}
    item: dict[int, tuple[str, str]] = {
        int(s): box_kinds[name]
        for s, _p, name in find_armory_boxes_typed(screen, slots9)}
    item.update({int(s): _PINNED_STAR_TOME
                 for s, _p in find_tomes(screen, slots9)})
    item.update({int(s): _PINNED_BOOKCARD
                 for s, _p in find_bookcards(screen, slots9)})
    item.update({int(s): _PINNED_HIRE_LETTER
                 for s, _p in find_hire_letters(screen, slots9)})
    return item


def _bench_view_of(hits: list[tuple[int, Unit]],
                   kind_by_slot: dict[int, tuple[str, str]],
                   capacity: int = BENCH_CAPACITY_DEFAULT, *,
                   unknown_slots: Iterable[int] = ()) -> BenchView | None:
    """SIFT 命中 + 占槽物品 (kind, 品名) + 未知格 → 备战席状态容器视图:slot 件 = ``BenchSlot(kind, item=品名)``;SIFT 命中先落槽,占槽物品只填空槽(身份胜出),未知格最后填剩下的空槽。
    例外:5费聘用书槽身份胜过 SIFT——金色聘用书卡 SIFT 立绘会误命中假角色,模板命中槽(经三方交叉核对)先从 hits 剔除再落槽。
    ``unknown_slots`` = 占用却认不出的格子号(1 基),落 ``BenchSlot(kind='unknown')``;只填空槽——角色和物品都认不出的格子才是未知格。
    ``capacity`` = 活跃备战席容量(kernel ``active_capacity_limit``,缺省 9);槽位越界(> capacity)命中丢弃并 log 保留证据(读链漂移信号);零占用 → None(失读非全空),有未知格就不算零占用。
    """
    hire_slots = {s for s, (k, item_name) in (kind_by_slot or {}).items()
                  if k == 'bookcard' and item_name == '5费聘用书'}
    slots: list[BenchSlot] = [BenchSlot(kind='empty')] * capacity
    for s, u in (hits or []):
        if s in hire_slots:
            continue   # 聘用书模板命中槽:SIFT 立绘误命中(假角色),模板身份胜出
        if 1 <= s <= capacity:
            slots[s - 1] = BenchSlot(kind='unit', unit=u)
        else:
            log.warning('[cw!][identity] 备战席读链槽位越界丢弃:'
                        'slot=%s char=%s(SIFT/星级读链漂移信号)',
                        s, u.char_id)
    for s, (k, item_name) in kind_by_slot.items():
        if 1 <= s <= capacity and slots[s - 1].kind == 'empty':
            slots[s - 1] = BenchSlot(kind=k, item=item_name)
    for s in unknown_slots:
        if 1 <= s <= capacity and slots[s - 1].kind == 'empty':
            slots[s - 1] = BenchSlot(kind='unknown')
    if all(sl.kind == 'empty' for sl in slots):
        return None
    return BenchView(slots=slots, capacity=capacity)


# ===== 未知格:候选格、双帧确认门、复核窗口与留证间隔 =====

#: 未知格复核前等待的秒数。取值依据:要等过卡片到账、合成那类一瞬间的动画(实机标定),
#: 上限和商店牌面的稳定门一致(0.8 秒)。规则出处 flow/guards.md「认不出的格子如实上报」。
UNKNOWN_SLOT_RECHECK_WAIT: float = 0.4
#: 同一格两次复核之间至少隔的秒数。取值依据:复核一次(等待加重认)约 1 到 2 秒,取它的 5 到 10 倍,
#: 整局认不出的卡最多每 10 秒慢一次;初值实机标定。
UNKNOWN_SLOT_RECHECK_INTERVAL: float = 10.0
#: 同一格两次留证之间至少隔的秒数。取值依据同未识别节点图标的采集(时间窗 300 秒)。
UNKNOWN_SLOT_EVIDENCE_INTERVAL: float = 300.0

#: 已确认是未知格的格子(按对局会话存,存法照 kernel/cw_reconcile.py 的 _STAR_GATES)。
#: [索引定义] 键 = (域, 1 基物理槽号),域取 'bench' / 'front' / 'back';值 = [最近一次确认是未知的时刻,
#: 最近一次留证的候选时刻],都取 time.monotonic(),没发生过的是 None;取值时机 = 读链确认门判定的那一帧。
#: 那一格认出来或空了就删。
_UNKNOWN_SLOT_CONFIRMED: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
#: 桩面兜底第二级:不可弱引用 session 的 id 键旁表(驻留上限见下)。
_UNKNOWN_SLOT_CONFIRMED_BY_ID: dict[int, dict] = {}
#: id 键旁表驻留上限(超限清空只保新入——测试桩面数量级,生产不走此路)。
_UNKNOWN_SLOT_CONFIRMED_BY_ID_MAX: int = 32


def _unknown_slot_confirmed(session) -> dict[tuple[str, int], list[float | None]]:
    """某一局的未知格小表取口(缺失惰性建);不可弱引用的 session 走 id 键旁表。"""
    try:
        table = _UNKNOWN_SLOT_CONFIRMED.get(session)
    except TypeError:   # 不可弱引用/不可哈希对象(测试桩面)
        table = _UNKNOWN_SLOT_CONFIRMED_BY_ID.get(id(session))
        if table is None:
            if len(_UNKNOWN_SLOT_CONFIRMED_BY_ID) >= _UNKNOWN_SLOT_CONFIRMED_BY_ID_MAX:
                _UNKNOWN_SLOT_CONFIRMED_BY_ID.clear()
            table = {}
            _UNKNOWN_SLOT_CONFIRMED_BY_ID[id(session)] = table
        return table
    if table is None:
        table = {}
        _UNKNOWN_SLOT_CONFIRMED[session] = table
    return table


def reread_frame_after_wait(ctx: SrContext) -> MatLike | None:
    """未知格复核取第二帧(RGB,和首读同一口径):实时帧等 UNKNOWN_SLOT_RECHECK_WAIT 秒后走 _reread_frame
    再截一帧;历史帧不睡不截,返 None。全项目只有这一处为未知格复核取帧。"""
    if not frame_is_live():
        return None
    time.sleep(UNKNOWN_SLOT_RECHECK_WAIT)
    from sr_od.application.currency_war.obs.cw_observation import _reread_frame

    return _reread_frame(ctx)


def plan_unknown_recheck(session, domain: str, candidates: frozenset[int],
                         now_empty: frozenset[int]) -> frozenset[int]:
    """查 _UNKNOWN_SLOT_CONFIRMED,返回这一帧要复核的格子(规则见 flow/guards.md「认不出的格子如实上报」):
    不在表里的候选格、表里读成空的格子、表里复核间隔已到的候选格;表里这一帧认出了的格子顺手删掉。
    [索引定义] 格号 = 所在域的 1 基物理槽号(前排 1..4、后排 1..当帧格数、备战席 1..容量),取值时机 = 本帧首读。"""
    table = _unknown_slot_confirmed(session)
    now = time.monotonic()
    recheck: set[int] = set()
    for key in [k for k in table if k[0] == domain]:
        slot = key[1]
        if slot in now_empty:
            recheck.add(slot)
        elif slot not in candidates:
            del table[key]   # 这一帧认出了
        elif now - (table[key][0] or 0.0) >= UNKNOWN_SLOT_RECHECK_INTERVAL:
            recheck.add(slot)
    recheck.update(s for s in candidates if (domain, s) not in table)
    return frozenset(recheck)


def confirm_unknown_slots(candidates: frozenset[int], now_empty: frozenset[int],
                          recheck: Callable[[MatLike], dict[int, tuple[str, Unit | None]]],
                          frame2: MatLike | None) -> dict[int, tuple[str, Unit | None]]:
    """未知格双帧确认门(纯计算):用第二帧的结果定这些格子怎么写,不新增候选格。
    返回 {格号: ('unit', 认出的角色) | ('empty', None) | ('unknown', None)};frame2 为 None(历史帧、截图失败)= 没有复核,
    候选格全是 unknown、读成空的格子是 empty(照首读写空格)。规则出处同常量处。"""
    out: dict[int, tuple[str, Unit | None]] = dict.fromkeys(
        candidates, ('unknown', None))
    out.update(dict.fromkeys(now_empty, ('empty', None)))
    if frame2 is None:
        return out
    second = recheck(frame2) or {}
    for slot in out:
        if slot in second:
            out[slot] = second[slot]
    return out


def settle_unknown_slots(session, domain: str,
                         confirmed: Mapping[int, tuple[str, Unit | None]]) -> None:
    """确认门以后更新 _UNKNOWN_SLOT_CONFIRMED:判成未知的格子刷新确认时刻,认出来和判成空的格子删掉。"""
    table = _unknown_slot_confirmed(session)
    now = time.monotonic()
    for slot, (verdict, _unit) in confirmed.items():
        key = (domain, slot)
        if verdict == 'unknown':
            table[key] = [now, table[key][1] if key in table else None]
        else:
            table.pop(key, None)


def confirmed_unknown_slots(session, domain: str) -> frozenset[int]:
    """小表里这一局、这一域还记着的格子号(最近一次确认是未知格,之后既没认出来、也没读成空的)。
    [索引定义] 格号 = 所在域的 1 基物理槽号,同 plan_unknown_recheck;取值时机 = 调用那一刻的小表。"""
    return frozenset(slot for known, slot in _unknown_slot_confirmed(session)
                     if known == domain)


def unknown_evidence_due(session, domain: str, unknown_slots: Iterable[int]) -> frozenset[int]:
    """这一帧要留证的未知格:留证间隔已到的那些;同时把它们的留证时刻写上。"""
    table = _unknown_slot_confirmed(session)
    now = time.monotonic()
    due: set[int] = set()
    for slot in unknown_slots:
        entry = table.get((domain, slot))
        last = entry[1] if entry is not None else None
        if last is not None and now - last < UNKNOWN_SLOT_EVIDENCE_INTERVAL:
            continue
        if entry is None:
            table[(domain, slot)] = [now, now]
        else:
            entry[1] = now
        due.add(slot)
    return frozenset(due)


def bench_unknown_candidates(
    ctx: SrContext, screen: MatLike, hits: list[tuple[int, Unit]], *,
    capacity: int,
    item_by_slot: Mapping[int, tuple[str, str]] | None = None,
) -> frozenset[int]:
    """备战席的未知格候选:占用判断说有人,角色和物品模板精确档都没认出的格子(物理槽号 1 基)。
    item_by_slot 用 _bench_item_kind_by_slot 的结果,调用方已算过的不重算。
    [索引定义] 返回的槽号 = 备战栏物理槽号(1 基),只收 1..capacity;取值时机 = 本帧首读。"""
    items = (_bench_item_kind_by_slot(ctx, screen) if item_by_slot is None
             else item_by_slot)
    named = {int(s) for s, _u in (hits or [])}
    out: set[int] = set()
    for slot, rect in _ctx_slots(ctx, '备战栏', 9):
        if slot > capacity or slot in named or slot in items:
            continue
        if slot_occupied(screen, rect.x1 + (rect.x2 - rect.x1) // 2,
                         rect.y1 + (rect.y2 - rect.y1) // 2):
            out.add(slot)
    return frozenset(out)


# ===== SIFT 三层漏斗(session 优先匹配)=====
# 按局内先验缩搜索空间提速(瓶颈 = 每槽对全库全量跑 RANSAC):L1 该槽上帧结果 / L2 本局已见集 / L3 全库兜底,每层门槛不降;无 session(离线/测试)直接 L3,行为等价。
# 子集仲裁缺陷:真身不在子集时歧义比失真、基准线上的弱命中即可称王,毒化 last/seen 后整槽丢读 → L1/L2 命中须过加严线(_FUNNEL_SUBSET_MIN_INLIERS_FACTOR),弱命中一律下探 L3 全库仲裁。

#: 漏斗 session 状态字段名(session 上动态挂;对象由本层独占读写)。
_FUNNEL_LAST: str = 'cw_idfunnel_last'
_FUNNEL_SEEN: str = 'cw_idfunnel_seen'

#: L1/L2 子集命中的加严倍数(子集命中门槛 = 调用方 min_inliers × 本值;基准档 10 → 20,部署排 15 → 30)。
#: 为什么存在:子集仲裁无法复现全局歧义比,真身缺席时基准线上的弱命中恒称王(实测弱命中带 10~18 内点、同帧干净真身 ≥27)→ 2× 线把弱命中全部压到 L3 仲裁,真身快配不受影响。
#: 代价:内点在 [基准线, 2× 线) 窗的真命中多付一次全库扫描(性能面,非正确性);真身本帧跌破加严线致 L3 再败丢读时,这一格按未知格上报(可见),不靠本参数兜。
_FUNNEL_SUBSET_MIN_INLIERS_FACTOR: int = 2


def _funnel_state(session) -> tuple[dict, set]:
    """读漏斗状态(缺状态容器惰性建);返回 (last 映射, seen 集合)。"""
    last = getattr(session, _FUNNEL_LAST, None)
    if last is None:
        last = {}
        setattr(session, _FUNNEL_LAST, last)
    seen = getattr(session, _FUNNEL_SEEN, None)
    if seen is None:
        seen = set()
        setattr(session, _FUNNEL_SEEN, seen)
    return last, seen


def _sub_templates(templates: AvatarTemplates,
                   names: set[str] | list[str]) -> AvatarTemplates:
    """全库 → 子集字典(主档名 + 其全部 '#' 现场变体键;live_only 语义由
    identify_slots 的 variant_keys 全库注入保障,不靠子集推导)。"""
    names = set(names)
    return {k: v for k, v in templates.items() if k.split('#')[0] in names}


def _full_variant_keys(templates: AvatarTemplates) -> set[str]:
    """全库有现场变体的正式角色主档集(子集模板下 live_only 判定的正确口径)。

    系统单位(SYSTEM_UNIT_ROSTER)的多变体(如狸职狸狸同族多形态)全部是同域棋盘头像,
    不存在主档跨域问题,排除在外以免命中主档时被 live_only 误拒。
    """
    return {k.split('#')[0] for k in templates
            if '#' in k and k.split('#')[0] not in _CW.system_unit_roster}


def identify_slots_tiered(
    session,
    screen: MatLike,
    templates: AvatarTemplates,
    slots: list[tuple[int, Rect]],
    row: str,
    min_inliers: int = 10,
    live_only: bool = False,
    center_gate: bool = False,
    skip_upscale_slots: Container[int] | None = None,
    *,
    star_unread: set[int] | None = None,
) -> list[tuple[int, Unit]]:
    """三层漏斗识别(L1/L2 子集命中走加严线,弱命中下探 L3;见模块漏斗注释)。

    :param session: 局 session(漏斗状态挂载点);None = 直接全库(行为等价旧路径)。
    :param skip_upscale_slots: 三层都不做放大重比的槽位号集合,语义同 :func:`identify_slots`。
    :param star_unread: 没数到星的格子号集合,原样传给四处 :func:`identify_slots` 调用(口径见它);
    哪一层认出来就记在哪一层,没认出来的那一层不往集合里加东西;None = 不记。
    :return: 同 :func:`identify_slots`(``(slot_idx, Unit)`` 命中对);命中结果同步写回漏斗状态。
    """
    if session is None:
        return identify_slots(screen, templates, slots, row,
                              min_inliers=min_inliers, live_only=live_only,
                              center_gate=center_gate, skip_upscale_slots=skip_upscale_slots,
                              star_unread=star_unread)
    last, seen = _funnel_state(session)
    variant_keys = _full_variant_keys(templates) if live_only else None
    # 子集命中的加严线(见 _FUNNEL_SUBSET_MIN_INLIERS_FACTOR 注):子集
    # 冠军 ≠ 全局冠军,弱命中必须下探 L3 仲裁。
    _subset_min = min_inliers * _FUNNEL_SUBSET_MIN_INLIERS_FACTOR
    out: list[tuple[int, Unit]] = []
    for slot_idx, rect in slots:
        u: Unit | None = None
        row_key = (row or '', slot_idx)
        # L1:该槽上帧识别结果(单模板快配)
        prev = last.get(row_key)
        if prev:
            sub = _sub_templates(templates, [prev])
            if sub:
                us = identify_slots(screen, sub, [(slot_idx, rect)], row,
                                    min_inliers=_subset_min,
                                    live_only=live_only, center_gate=center_gate,
                                    variant_keys=variant_keys,
                                    skip_upscale_slots=skip_upscale_slots,
                                    star_unread=star_unread)
                if us:
                    u = us[0][1]
        # L2:本局已见集(排除 L1 已试候选)
        if u is None and seen:
            l2 = sorted(seen - ({prev} if prev else set()))
            sub = _sub_templates(templates, l2)
            if sub:
                us = identify_slots(screen, sub, [(slot_idx, rect)], row,
                                    min_inliers=_subset_min,
                                    live_only=live_only, center_gate=center_gate,
                                    variant_keys=variant_keys,
                                    skip_upscale_slots=skip_upscale_slots,
                                    star_unread=star_unread)
                if us:
                    u = us[0][1]
        # L3:全库兜底(新角色首次上场;= 旧路径原样)
        if u is None:
            us = identify_slots(screen, templates, [(slot_idx, rect)], row,
                                min_inliers=min_inliers, live_only=live_only,
                                center_gate=center_gate,
                                skip_upscale_slots=skip_upscale_slots,
                                star_unread=star_unread)
            if us:
                u = us[0][1]
        if u is not None:
            out.append((slot_idx, u))
            last[row_key] = u.char_id
            seen.add(u.char_id)
        else:
            last.pop(row_key, None)   # 上帧占用本帧消失(卖出/合成)→ 失效
    return out


def read_deployed_rows_tiered(session, ctx: SrContext, screen: MatLike,
                              templates: AvatarTemplates,
                              ) -> tuple[list[tuple[int, Unit]],
                                         list[tuple[int, Unit]]]:
    """:func:`read_deployed_rows` 的带会话版(认角色走三层漏斗,其余与它相同:算后排格数、认完以后的处理)。**只能在主线程调**。
    两条生产路径都不走它(备战识别入口带会话分步调,采集器走无会话版),留给要「带会话、整段调」的离线脚本和测试。
    布局未知态语义与 :func:`read_deployed_rows` 同款:单帧未知只返前排(后排命中恒空);冻结帧读类退 6 档基线。"""
    front, back, back_slots, layout = identify_deployed_row(ctx, screen, templates, session=session)
    after_deployed_row_read(ctx, screen, templates, layout, back, back_slots)
    return front, back


def read_bench_view_tiered(session, ctx: SrContext, screen: MatLike,
                           templates: AvatarTemplates) -> BenchView | None:
    """:func:`read_bench_view` 的漏斗版(识别走三层漏斗),heavy 生产主路径;占用却认不出的槽记成未知格(跟踪席数才不失真),这一条路不复核,见 :func:`after_bench_row_read`。
    空读语义(零占用 → None)与全库路径同款。"""
    hits = identify_bench_row(ctx, screen, templates, session=session)
    return after_bench_row_read(ctx, screen, hits, session=session)


# ===== 武装箱识别(备战栏槽位;四模板分型:银灰=简易 / 金=进阶 / 彩镀钛=特权 / 红白=阿哈·简易)=====
# 品名权威 = 各自开启 overlay 标题「<品名>·请选择1个」;模板 = 实机帧箱体本体裁片,不含「开启」钮字(钮字为所有槽位通用 UI,入模即噪声)。
# 同形同徽记、跨模板灰度互撞皆过 0.6 阈 → 同槽多模板交叉核对高分者赢;拖动后选中态(蓝光效环)降 TM 至 ~0.65-0.69 → 阈值 0.6 覆盖选中态。
_SUPPLY_BOX_TM_THR: float = 0.6
_armory_box_gray: MatLike | None = None
_armory_box_loaded: bool = False
_priv_box_gray: MatLike | None = None
_priv_box_loaded: bool = False
_aha_box_gray: MatLike | None = None
_aha_box_loaded: bool = False
_adv_box_gray: MatLike | None = None
_adv_box_loaded: bool = False
# 星徽秘典:投资策略「秘密典籍」所给道具,占备战席 1 槽;点两次(选中→开启)→ 星徽四选一。品名权威 = 开启后 overlay(星徽四选一弹窗)。
# 双渲染注册表:星徽秘典_金(金色票券卡)/ 星徽秘典_红(红金封面书)同链不同外观,槽位层都须认出;模板为本体裁片、尺寸小于全部槽裁片(最小 111x131),防 shape 守卫判盲。
# 互斥判定:秘典命中需秘典分 > 箱分(防箱被认成秘典)。
_star_tome_grays: list[MatLike] | None = None
_star_tome_loaded: bool = False
# 专家邀请函:青蓝卡片 + 白色书册 icon,占备战席 1 槽;真名权威 = 开启后 overlay 标题。代码代号 find_bookcards/kind='bookcard' 保留(旧称「书册卡」系外观绰号)。
# 点槽 → 邀请函五选一,选后专家入商店;处理链 = operations/cw_screen/cw_screen_expert_invite.py。模板裁片不含「开启」钮字(通用 UI,入模即噪声)。
_bookcard_gray: MatLike | None = None
_bookcard_loaded: bool = False
_BOOKCARD_TM_THR: float = 0.75   # 自身帧 0.975+,留选中态余量;vs 秘典 0.505 分离充足

# 5费聘用书:金色文件卡,占备战席 1 槽;真名权威 = 开启 overlay 标题「5费聘用书·请选择1个」。点「开启」即消耗并弹必选弹窗(不能关,与武装箱/秘典的两拍不同)。
# 模板 = 实拍帧卡片本体裁片(88x88,不含「开启」钮字);阈值 0.6 同箱族,覆盖选中态压分。灰度色盲互撞:秘典_金模板对本槽 0.925、本模板对金聘用书槽 0.946/0.967
# → find_hire_letters / find_tomes / find_bookcards 三方同槽交叉核对高分者赢。1-4 费聘用书变体无实机帧,模板与钉名待实机扩族。
_hire_letter_gray: MatLike | None = None
_hire_letter_loaded: bool = False
_HIRE_LETTER_TM_THR: float = 0.6


def _get_hire_letter_gray() -> MatLike | None:
    """加载 5费聘用书模板灰度图(``assets/template/cw_supply/5费聘用书.png`` 缺 → None)。
    模板 = 实拍帧(备战帧 slot7,弹窗压屏态)卡片本体裁片(88x88,槽内对齐偏移与箱族模板同构,无「开启」钮字)。⚠️ 换模板文件需重启 server(module 级缓存;与节点模板 / yml 同型坑)。
    """
    global _hire_letter_gray, _hire_letter_loaded
    if not _hire_letter_loaded:
        _hire_letter_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '5费聘用书.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _hire_letter_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _hire_letter_gray

# shape 守卫:槽裁片小于模板尺寸时 matchTemplate 无法进行,守卫跳过该槽——模板必须收进槽内(尺寸约定见 assets/template/cw_supply/)。
# 本计数器只做记数+日志(可见性),不改跳过语义——静默跳过曾让漏检无从排查。
_shape_guard_skip_count: int = 0


def _note_shape_skip(where: str, idx: int, crop_h: int, crop_w: int,
                     tm_h: int, tm_w: int) -> None:
    """记一次 shape 守卫跳过(debug 日志;判盲可见,不影响任何判定结果)。"""
    global _shape_guard_skip_count
    _shape_guard_skip_count += 1
    from one_dragon.utils import log_utils
    log_utils.log.debug(
        f'[cw!][{where}] 槽{idx} 裁片{crop_h}x{crop_w}小于模板{tm_h}x{tm_w},'
        f'跳过匹配(累计{_shape_guard_skip_count}次;模板尺寸应小于全部槽裁片)')


def _get_star_tome_grays() -> list[MatLike]:
    """加载星徽秘典双渲染模板灰度图(模块级缓存;缺文件的渲染跳过,全缺 → 空表)。

    ⚠️ 换模板文件需重启 server(module 级缓存;与节点模板/yml 同型坑)。
    """
    global _star_tome_grays, _star_tome_loaded
    if not _star_tome_loaded:
        _star_tome_loaded = True
        grays: list[MatLike] = []
        for name in ('星徽秘典_金.png', '星徽秘典_红.png'):
            p = get_project_root() / 'assets' / 'template' / 'cw_supply' / name
            img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
            if img is not None:
                grays.append(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        _star_tome_grays = grays
    return _star_tome_grays


def _get_bookcard_gray() -> MatLike | None:
    """加载专家邀请函模板灰度图(``assets/template/cw_supply/专家邀请函.png``)。
    模板 = 停机帧 slot1 真值内窗裁去底部「开启」钮字后的卡片本体(86x97,< 全部槽裁片,防 shape 守卫判盲)。无实机重放帧,阈值 0.75 的自身命中维持建档时实测(0.975+)。
    """
    global _bookcard_gray, _bookcard_loaded
    if not _bookcard_loaded:
        _bookcard_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '专家邀请函.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _bookcard_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _bookcard_gray


def find_bookcards(screen: MatLike, slots: list[tuple[int, Rect]]) -> list[tuple[int, Point]]:
    """纯 CV 核心:槽位内 TM 匹配专家邀请函(代码代号 bookcard 沿用旧称「书册卡」)→ ``[(slot_idx, center)]``。
    自身帧 0.975+,阈值 0.75(选中态余量);秘典 / 箱互撞 ≤0.505 不需互斥。
    聘用书互斥:邀请函模板对 5费聘用书槽实测 0.657-0.679,阈下余量薄、选中态光效可抬分过阈 → 命中需邀请函分 > 聘用书分(同槽交叉核对)。
    """
    tm = _get_bookcard_gray()
    if tm is None:
        return []
    hire_tm = _get_hire_letter_gray()
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)   # screen RGB,同 find_armory_boxes_typed 真灰度统一
    out: list[tuple[int, Point]] = []
    for idx, rect in slots:
        crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
        if crop.shape[0] < tm.shape[0] or crop.shape[1] < tm.shape[1]:
            _note_shape_skip('find_bookcards', idx, crop.shape[0], crop.shape[1],
                             tm.shape[0], tm.shape[1])
            continue
        score = cv2.minMaxLoc(cv2.matchTemplate(crop, tm, cv2.TM_CCOEFF_NORMED))[1]
        if score < _BOOKCARD_TM_THR:
            continue
        if hire_tm is not None:
            hire_score = cv2.minMaxLoc(cv2.matchTemplate(crop, hire_tm, cv2.TM_CCOEFF_NORMED))[1]
            if hire_score >= score:   # 聘用书分更高 = 这是聘用书不是邀请函
                continue
        out.append((idx, Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2)))
    return out


def find_hire_letters(screen: MatLike, slots: list[tuple[int, Rect]]) -> list[tuple[int, Point]]:
    """纯 CV 核心:槽位内 TM 匹配 5费聘用书 → ``[(slot_idx, center)]``;``slot_idx``/center 坐标系同 :func:`find_tomes`(备战栏物理槽 1 基 + 槽 rect 几何中心)。
    命中三重核对(灰度色盲互撞防线,同槽交叉核对高分者赢):①聘用书分 ≥ 0.6;②聘用书分 > 秘典双模板最高分(秘典_金模板对本槽 0.925);③聘用书分 > 邀请函分(邀请函模板对本槽 0.657-0.679)——不互斥即双向误命中。
    """
    tm = _get_hire_letter_gray()
    if tm is None:
        return []
    tome_tms = _get_star_tome_grays()
    bookcard_tm = _get_bookcard_gray()
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)   # screen RGB,同 find_armory_boxes_typed 真灰度统一
    out: list[tuple[int, Point]] = []
    for idx, rect in slots:
        crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
        if crop.shape[0] < tm.shape[0] or crop.shape[1] < tm.shape[1]:
            _note_shape_skip('find_hire_letters', idx, crop.shape[0], crop.shape[1],
                             tm.shape[0], tm.shape[1])
            continue
        score = cv2.minMaxLoc(cv2.matchTemplate(crop, tm, cv2.TM_CCOEFF_NORMED))[1]
        if score < _HIRE_LETTER_TM_THR:
            continue
        tome_score = 0.0
        for t in tome_tms:
            if crop.shape[0] >= t.shape[0] and crop.shape[1] >= t.shape[1]:
                tome_score = max(tome_score, cv2.minMaxLoc(
                    cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED))[1])
        if tome_score >= score:   # 秘典分更高 = 这是秘典不是聘用书
            continue
        if bookcard_tm is not None:
            bc_score = cv2.minMaxLoc(cv2.matchTemplate(crop, bookcard_tm, cv2.TM_CCOEFF_NORMED))[1]
            if bc_score >= score:   # 邀请函分更高 = 这是邀请函不是聘用书
                continue
        out.append((idx, Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2)))
    return out


def _get_armory_box_gray() -> MatLike | None:
    """加载简易武装箱模板灰度图(模块级缓存;``assets/template/cw_supply/简易武装箱.png`` 缺 → None)。"""
    global _armory_box_gray, _armory_box_loaded
    if not _armory_box_loaded:
        _armory_box_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '简易武装箱.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _armory_box_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _armory_box_gray


def _get_priv_box_gray() -> MatLike | None:
    """加载特权武装箱模板灰度图(模块级缓存;``assets/template/cw_supply/特权武装箱.png`` 缺 → None)。

    模板 = 特权箱实拍帧箱体本体裁片(90x80,槽内对齐偏移与银灰模板同构,无「开启」钮字),
    裁片规格与加载方式均镜像银灰箱(分型档案见区块注释「箱族分型」节)。
    """
    global _priv_box_gray, _priv_box_loaded
    if not _priv_box_loaded:
        _priv_box_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '特权武装箱.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _priv_box_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _priv_box_gray


def _get_adv_box_gray() -> MatLike | None:
    """加载进阶武装箱模板灰度图(模块级缓存;``assets/template/cw_supply/进阶武装箱.png`` 缺 → None)。
    模板 = 进阶箱实拍帧箱体本体裁片(90x80,槽内对齐偏移与银灰 / 特权模板同构,无「开启」钮字),裁片规格与加载方式均镜像银灰箱(分型档案见区块注释「箱族分型」节)。
    """
    global _adv_box_gray, _adv_box_loaded
    if not _adv_box_loaded:
        _adv_box_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '进阶武装箱.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _adv_box_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _adv_box_gray


def _get_aha_box_gray() -> MatLike | None:
    """加载阿哈·简易武装箱模板灰度图(模块级缓存;assets/template/cw_supply/阿哈·简易武装箱.png 缺 → None)。
    模板 = 阿哈箱实拍帧箱体本体裁片(90x80,无「开启」钮字),裁片规格与加载方式均镜像银灰箱;官方平面图标缺位故取实机裁片。
    """
    global _aha_box_gray, _aha_box_loaded
    if not _aha_box_loaded:
        _aha_box_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '阿哈·简易武装箱.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _aha_box_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _aha_box_gray


def find_armory_boxes_typed(screen: MatLike,
                            slots: list[tuple[int, Rect]]) -> list[tuple[int, Point, str]]:
    """纯 CV 核心:槽位 rect 列表内 TM 匹配武装箱(四模板分型)→ ``[(slot_idx, 槽 center, item 名)]``。
    ``slot_idx`` = 备战栏物理槽位 1 基(调用方 slots 元素原样透传,缺失档跳过不压缩——与 ``row_area_centers`` 的按序压缩不同构);item 名 ∈ ``'简易武装箱' | '进阶武装箱' | '特权武装箱' | '阿哈·简易武装箱'``(品名权威 = 各自开启 overlay 标题),分型 = 同槽多模板交叉核对高分者赢(见区块注释「箱族分型」节,家族命中阈 = ``_SUPPLY_BOX_TM_THR``)。
    进阶 / 阿哈 / 特权模板缺文件 → 退少模板行为:缺进阶模板时进阶箱槽会被银灰模板 ~0.929 过阈误钉名简易武装箱(已知误命中形态,模板在库即治本);分差 <0.03 的近平局记日志(选中态光效 / 新渲染致多模板难分的异常信号)。
    """
    tm_silver = _get_armory_box_gray()
    tm_adv = _get_adv_box_gray()
    tm_priv = _get_priv_box_gray()
    tm_aha = _get_aha_box_gray()
    if tm_silver is None:
        return []
    # screen 是 RGB:必须 RGB2GRAY,与模板加载器(imdecode→BGR→BGR2GRAY 真灰度)同语义——混用 BGR2GRAY 两侧权重不对称,金箱(高R低B)失配放大,进阶箱被银灰模板反超误钉名。
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)
    out: list[tuple[int, Point, str]] = []
    for idx, rect in slots:
        crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
        # (品名, 模板灰度)对组:品名即命中钉名值,缺文件的模板不进组
        pairs = [(name, tm) for name, tm in
                 (('简易武装箱', tm_silver), ('进阶武装箱', tm_adv),
                  ('特权武装箱', tm_priv), ('阿哈·简易武装箱', tm_aha))
                 if tm is not None and crop.shape[0] >= tm.shape[0]
                 and crop.shape[1] >= tm.shape[1]]
        if not pairs:
            _note_shape_skip('find_armory_boxes_typed', idx, crop.shape[0], crop.shape[1],
                             tm_silver.shape[0], tm_silver.shape[1])
            continue
        scores = {name: cv2.minMaxLoc(cv2.matchTemplate(crop, tm, cv2.TM_CCOEFF_NORMED))[1]
                  for name, tm in pairs}
        best = max(scores, key=lambda k: scores[k])
        if scores[best] < _SUPPLY_BOX_TM_THR:
            continue
        if len(scores) >= 2 and scores[best] - min(scores.values()) < 0.03:
            from one_dragon.utils import log_utils
            log_utils.log.info(
                f'[cw!][find_armory_boxes_typed] 槽{idx} 分型近平局: '
                f'{scores}(选中态光效/新渲染疑?采到即修)')
        out.append((idx, Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2), best))
    return out


def find_armory_boxes(screen: MatLike, slots: list[tuple[int, Rect]]) -> list[tuple[int, Point]]:
    """纯 CV 核心:槽位 rect 列表内 TM 匹配武装箱(不分型)→ ``[(slot_idx, 槽 center)]``。

    :func:`find_armory_boxes_typed` 的去名投影(点「开启」/占槽排除等不消费
    品名的调用面用本形,读数与分型形逐位一致)。
    """
    return [(idx, p) for idx, p, _n in find_armory_boxes_typed(screen, slots)]


def read_armory_boxes(ctx: SrContext, screen: MatLike) -> list[tuple[int, Point, str]]:
    """备战栏武装箱(``备战栏-1..9``,四模板分型)→ ``[(slot_idx, 槽 center, item 名)]``。
    ``slot_idx`` = 备战栏物理槽位 1 基(``_ctx_slots`` ``range(1, count+1)`` 产,缺失档跳过不压缩);center = 槽 rect 几何中心——点开箱动作的点击坐标不走本读数,恒走建档「武装箱开启位-N」直查;item 名分型语义见 :func:`find_armory_boxes_typed`。"""
    return find_armory_boxes_typed(screen, _ctx_slots(ctx, '备战栏', 9))


def find_tomes(screen: MatLike, slots: list[tuple[int, Rect]]) -> list[tuple[int, Point]]:
    """纯 CV 核心:槽位 rect 内 TM 匹配星徽秘典(双渲染取最高分)→ ``[(slot_idx, 槽 center)]``(点开启用);``slot_idx`` = 备战栏物理槽位 1 基(调用方 slots 元素原样透传,缺失档跳过不压缩),center = 槽 rect 几何中心。
    互斥判定:秘典 TM ≥ 0.6 且秘典分 > 箱族四模板最高分且 > 聘用书分(同槽交叉核对;光照 / 选中态可抬分,三条件保证箱 / 聘用书不被认成秘典)。
    秘典点两次(选中→开启)→ 星徽四选一弹窗(CwScreenBookcard 接管选卡);双渲染注册表见区块注释(金票券 / 红星书)。
    """
    tms = _get_star_tome_grays()
    box_tms = [t for t in (_get_armory_box_gray(), _get_adv_box_gray(),
                           _get_priv_box_gray(), _get_aha_box_gray())
               if t is not None]
    hire_tm = _get_hire_letter_gray()
    if not tms:
        return []
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)   # screen RGB,同 find_armory_boxes_typed 真灰度统一
    out: list[tuple[int, Point]] = []
    for idx, rect in slots:
        crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
        usable = [t for t in tms
                  if crop.shape[0] >= t.shape[0] and crop.shape[1] >= t.shape[1]]
        if not usable:
            _note_shape_skip('find_tomes', idx, crop.shape[0], crop.shape[1],
                             tms[0].shape[0], tms[0].shape[1])
            continue
        tome_score = 0.0
        for t in usable:
            tome_score = max(tome_score, cv2.minMaxLoc(
                cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED))[1])
        if tome_score < _SUPPLY_BOX_TM_THR:
            continue
        box_score = 0.0
        for bt in box_tms:
            if bt.shape[0] <= crop.shape[0] and bt.shape[1] <= crop.shape[1]:
                box_score = max(box_score, cv2.minMaxLoc(
                    cv2.matchTemplate(crop, bt, cv2.TM_CCOEFF_NORMED))[1])
        if box_score >= tome_score:   # 箱族分更高 = 这是箱不是秘典
            # 选中态真秘典余量薄(0.06-0.14):选中态光效会不对称抬升箱分误拒真秘典,余量 <0.15 的拒绝记双分数日志以便排查。
            if tome_score - box_score < 0.15:
                from one_dragon.utils import log_utils
                log_utils.log.info(
                    f'[cw!][find_tomes] 槽{idx} 互斥拒绝(余量薄): '
                    f'tome={tome_score:.3f} box={box_score:.3f}(选中态真秘典疑?采到即修)')
            continue
        if hire_tm is not None:
            hire_score = cv2.minMaxLoc(cv2.matchTemplate(crop, hire_tm, cv2.TM_CCOEFF_NORMED))[1]
            if hire_score >= tome_score:   # 聘用书分更高 = 这是聘用书不是秘典
                continue
        out.append((idx, Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2)))
    return out


# 备战栏偶现的发光金卡 = 合成/到账类瞬态动画帧,不是可点道具——不得再按道具建模(「试用角色揭示卡」检测链已整链删除,勿以任何形态复活)。
# 正确处置 = 等动画播完的下一帧自然可读;这类帧若反复被记成未知格,复现频次足够时再给 is_merge_effect_frame 补 bench 带签名(现签名只覆盖前排带)。

# ===== 物品模板精确档认出的槽位(认备战席角色时,这些格子不做放大重比,身份由物品模板定)=====


def _precise_item_slots(screen: MatLike, slots: list[tuple[int, Rect]]) -> set[int]:
    """物品模板精确档在给定槽位里的命中槽号;槽位号 = ``slots`` 元素原样透传,逐槽独立判定(只查一格与整排查同一个答案)。"""
    return ({i for i, _p in find_armory_boxes(screen, slots)}
            | {i for i, _p in find_tomes(screen, slots)}
            | {i for i, _p in find_bookcards(screen, slots)}
            | {i for i, _p in find_hire_letters(screen, slots)})


class _BenchItemSlots:
    """备战席里「物品模板精确档认出的槽」的惰性集合,当 ``Container[int]`` 用:问到哪一格才对哪一格跑物品模板,问过的记住答案。
    没有任何一格走到放大重比的帧,一次物品匹配都不做。
    [索引定义] 槽位号 = 构造时传入 ``slots`` 的槽位号(备战栏物理槽 1 基);取值时机 = 构造时那一帧的现读快照,跨帧失效。
    """

    def __init__(self, screen: MatLike, slots: list[tuple[int, Rect]]) -> None:
        self._screen = screen
        self._rects = dict(slots)
        self._is_item: dict[int, bool] = {}

    def __contains__(self, slot_idx: int) -> bool:
        if slot_idx not in self._is_item:
            self._is_item[slot_idx] = slot_idx in _precise_item_slots(
                self._screen, [(slot_idx, self._rects[slot_idx])])
        return self._is_item[slot_idx]


# ===== 晶矿识别(奖励节点清关后「区域-奖励」面板)=====
# 采晶矿即开启:金币/装备即时入账,角色/简易武装箱落备战席占槽;备战席满时晶矿点不动 → 先开箱腾位再采晶矿。
# 检测 = 多尺度圆形掩码模板匹配(实机为 3D 渲染风 UI,官方平面图标峰值仅 0.40~0.49 不可用);模板阈 0.68(真球 ≥0.682、负例帧最高 0.657);堆叠只认顶层,拾取后下一帧重读。
_ORE_TMPL_SUB_DIR: str = 'cw_reward_ore'
_ORE_TMPL_SCALES: tuple[tuple[str, tuple[int, ...]], ...] = (
    ('gold', (82, 86, 90, 94)),
    ('blue', (56, 60, 64, 68, 72)),
    ('gray', (36, 38, 40, 44)),
)
_ORE_MATCH_DOWNSCALE: float = 0.5
_ORE_TMPL_THR: float = 0.68
_ORE_NMS_TOL_MIN: int = 14
# 两帧持存圆心/半径容差(px;匹配定位亚像素抖动 + 发光呼吸效应)。
# POS_TOL 公开(无下划线):kernel/cw_ore_channel.py lazy import 引用同一常量,配对门与观察链持存门必须同值同源;R_TOL 仅观察链自用,保持私有。
SPHERE_PERSIST_POS_TOL: int = 12
_SPHERE_PERSIST_R_TOL: int = 6
#: 点击后幻晶矿黑名单命中容差(px;点击坐标 → 复现检测圆心的匹配带宽)。
_ORE_PHANTOM_MATCH_TOL: int = 18


#: 预缩放晶矿模板缓存:``[(tid, orig_d, scaled_d, raw_rgb_s, mask_3ch_s)]``。
_ore_tmpl_cache: list[tuple[str, int, int, MatLike, MatLike | None]] | None = None
_ore_tmpl_loaded: bool = False


def _get_ore_tmpls(
    template_loader=None,
) -> list[tuple[str, int, int, MatLike, MatLike | None]]:
    """通过框架 ``TemplateLoader`` 加载晶矿标准圆形模板并预缩放缓存(RGB + 3 通道圆形 mask);模板目录 ``assets/template/cw_reward_ore/{gold,blue,gray}/``,来源与标定见该目录 README.md,缺模板目录时跳过该档位(全缺 → 空表)。
    ``template_loader`` = 调用方传入的读取器(须是框架 ``TemplateLoader``,有 ``get_template(sub_dir, template_id)``);``None`` = 自建。
    ⚠️ 换模板文件需重启 server(module 级缓存)。
    """
    global _ore_tmpl_cache, _ore_tmpl_loaded
    if not _ore_tmpl_loaded:
        from one_dragon.base.screen.template_loader import TemplateLoader

        loader = template_loader if template_loader is not None else TemplateLoader()
        cache: list[tuple[str, int, int, MatLike, MatLike | None]] = []
        ds_factor = _ORE_MATCH_DOWNSCALE
        for tid, diameters in _ORE_TMPL_SCALES:
            ti = loader.get_template(_ORE_TMPL_SUB_DIR, tid)
            if ti is None or ti.raw is None:
                log.warning(f'晶矿模板缺失:{_ORE_TMPL_SUB_DIR}/{tid}(该档位本帧不检出)')
                continue
            raw = ti.raw
            mask = ti.mask
            for d in diameters:
                sd = max(8, int(round(d * ds_factor)))
                t2 = cv2.resize(raw, (sd, sd), interpolation=cv2.INTER_AREA)
                m3: MatLike | None = None
                if mask is not None:
                    m2 = cv2.resize(mask, (sd, sd), interpolation=cv2.INTER_NEAREST)
                    m3 = np.repeat(m2[:, :, None], 3, axis=2) if m2.ndim == 2 else m2
                cache.append((tid, d, sd, t2, m3))
        _ore_tmpl_cache = cache
        # 加载成功才置「已加载」:中途抛异常时缓存不留空钉死,下一次调用重新加载
        _ore_tmpl_loaded = True
    return _ore_tmpl_cache or []


def _ore_local_peaks(res: MatLike, thr: float) -> list[tuple[float, int, int]]:
    """响应图局部极大提取(纯函数):3x3 邻域最大且 ≥ thr 的点。

    用 dilate 做邻域最大化(向量化),避免逐像素 Python 循环(23 尺度 ×
    405x353 响应图,逐像素循环慢数量级)。"""
    dil = cv2.dilate(res, np.ones((3, 3), np.uint8))
    mask = (res >= dil - 1e-6) & (res >= thr)
    ys, xs = np.nonzero(mask)
    return [(float(res[y, x]), int(x), int(y))
            for y, x in zip(ys.tolist(), xs.tolist(), strict=True)]


def _ore_nms_merge(
        cands: list[tuple[float, int, int, int, str]],
) -> list[tuple[float, int, int, int, str]]:
    """跨模板贪心 NMS(纯函数):分数优先,中心距 ≤ max(14, d/2) 判同物。
    中心距容差随直径缩放:同一球被多模板 / 多尺度命中时各响应中心重合,而相邻真球最小圆心间距由面板布局保证 ≥ 球半径量级(全 fixture 最紧真球对圆心距 38px,tol 18,余量 20px)。"""
    kept: list[tuple[float, int, int, int, str]] = []
    for c in sorted(cands, key=lambda t: -t[0]):
        ccx, ccy = c[1] + c[3] // 2, c[2] + c[3] // 2
        if all(abs(ccx - (k[1] + k[3] // 2)) + abs(ccy - (k[2] + k[3] // 2))
               > max(_ORE_NMS_TOL_MIN, k[3] // 2) for k in kept):
            kept.append(c)
    return kept


def filter_persistent_ores(
        cur: list[tuple[str, Point, int]],
        prev: list[tuple[str, Point, int]] | None,
        pos_tol: int = SPHERE_PERSIST_POS_TOL,
        r_tol: int = _SPHERE_PERSIST_R_TOL,
) -> list[tuple[str, Point, int]]:
    """两帧持存交叉验证(纯函数):cur 中与 prev 某晶矿同位置同半径的才采信。
    依据:真晶矿逐帧稳定(位置/半径仅检测抖动级浮动),瞬态特效/动画帧的偶发假圆下一帧即消失;
    prev=None(首帧/无历史)→ 原样返回(首帧采信由纹理门 + 点击后零消失检测兜底,不因缺历史而漏晶矿)。"""
    if not prev:
        return list(cur)
    out: list[tuple[str, Point, int]] = []
    for c in cur:
        _color, pt, r = c
        if any(abs(pt.x - p.x) <= pos_tol and abs(pt.y - p.y) <= pos_tol
               and abs(r - pr) <= r_tol for _pc, p, pr in prev):
            out.append(c)
    return out


def _session_phantom_points(ctx: SrContext) -> list[Point]:
    """会话幻晶矿黑名单(局级生命周期;读侧过滤用)。无 session(离线/局外)→ 空。"""
    try:
        m = ctx.cw_match
        s = m.session if m is not None else None
        return getattr(s, 'ore_phantom_points', None) or []
    except Exception:   # noqa: BLE001  黑名单读侧 best-effort,缺失 = 不过滤
        return []


def find_ore_sights(
    screen: MatLike,
    panel_rect: Rect,
    template_loader=None,
) -> list[tuple[str, Point, int]]:
    """纯 CV 核心:奖励面板内带圆形掩码的多尺度模板匹配检晶矿 → [(颜色, center, radius)]。
    颜色 = 'gold' | 'blue' | 'gray'(原图圆心 HSV 分类;gold=高价值晶矿)。可离线硬编码 rect 测。
    区域缺档时上层 read_ore_sights 落空读数,本函数不假设 rect 有效性(空裁片 → 空表)。"""
    x1, y1, x2, y2 = panel_rect.x1, panel_rect.y1, panel_rect.x2, panel_rect.y2
    panel = screen[y1:y2, x1:x2]
    if panel.size == 0:
        return []
    tmpls = _get_ore_tmpls(template_loader)
    if not tmpls:
        return []
    ph, pw = panel.shape[:2]
    ds_factor = _ORE_MATCH_DOWNSCALE
    panel_s = cv2.resize(
        panel,
        (max(1, int(round(pw * ds_factor))), max(1, int(round(ph * ds_factor)))),
        interpolation=cv2.INTER_AREA,
    )
    psh, psw = panel_s.shape[:2]
    # 框架 screen 与 TemplateInfo.raw 均为 RGB 口径;带圆形 mask 消除四角背景噪声。
    cands: list[tuple[float, int, int, int, str]] = []
    for name, d, sd, t2, m3 in tmpls:
        if sd >= psh or sd >= psw:
            continue   # 裁片小于模板:面板边缘大球留待其他档位/其他帧
        res = cv2.matchTemplate(panel_s, t2, cv2.TM_CCOEFF_NORMED, mask=m3)
        if m3 is not None:
            res = np.where(np.isfinite(res), res, -1.0)
        for score, px, py in _ore_local_peaks(res, _ORE_TMPL_THR):
            cands.append((
                score,
                int(round(px / ds_factor)),
                int(round(py / ds_factor)),
                d,
                name,
            ))
    hsv = cv2.cvtColor(panel, cv2.COLOR_RGB2HSV)  # RGB 输入必须 RGB2HSV(BGR2HSV 红/蓝 H 错位 → gold 分类失败,webp fixture 实测)
    out: list[tuple[str, Point, int]] = []
    for _score, px, py, d, _name in _ore_nms_merge(cands):
        ix, iy = px + d // 2, py + d // 2   # 模板左上角 → 圆心(方裁片中心 = 球心)
        if not (0 <= ix < pw and 0 <= iy < ph):
            continue
        h, s, _v = hsv[iy, ix]
        # 实测 232 颗真球饱和度:灰球 44~84(含被邻蓝球映蓝)、蓝球 128~223、金球 128~207(H 22~28)
        if 15 <= h <= 35 and s > 80:
            color = 'gold'
        elif s < 105:
            color = 'gray'
        else:
            color = 'blue'
        out.append((color, Point(ix + x1, iy + y1), d // 2))
    out.sort(key=lambda t: (t[1].x, t[1].y))
    return out


def read_ore_sights(ctx: SrContext, screen: MatLike,
                    prev: list[tuple[str, Point, int]] | None = None,
                    ) -> list[tuple[str, Point, int]]:
    """奖励面板晶矿(screen_info「区域-奖励」)→ [(颜色, center, radius)](采晶矿 op 用)。
    prev = 上一帧原始读数(两帧持存交叉验证;None = 首帧单帧采信,语义见 filter_persistent_ores)。
    会话幻晶矿黑名单(会话属性 ore_phantom_points)坐标在此读侧过滤,不再进返回值,采晶矿环由此获得「放弃该目标」的出口。"""
    rect = _area_rect(ctx, '区域-奖励')
    if rect is None:
        # 区域缺档(建档漂移/档案损坏)→ 空读数(不抛不猜,采晶矿环自然无目标);禁回退硬编码 rect 对陈旧区域做检测。
        return []
    # 必须传框架 TemplateLoader(有 get_template);ctx.tm 是 TemplateMatcher 只做匹配、不读模板。属性缺失时传 None = 函数内自建(离线测试的最小上下文用)。
    spheres = find_ore_sights(screen, rect,
                             template_loader=getattr(ctx, 'template_loader', None))
    if prev is not None:
        spheres = filter_persistent_ores(spheres, prev)
    phantom = _session_phantom_points(ctx)
    if phantom:
        spheres = [s for s in spheres
                   if not any(abs(s[1].x - q.x) <= _ORE_PHANTOM_MATCH_TOL
                              and abs(s[1].y - q.y) <= _ORE_PHANTOM_MATCH_TOL
                              for q in phantom)]
    return spheres


# ===== 惊喜盒板件观察(战利品区 ⏳N 读数;纯旁路证据观察域,字段登记 = cw_game_state giftbox_sight 字段注释)=====
# 检测两段式:段1 盒体模板在「区域-奖励」内区域匹配(浮动件不定固定位)→ 段2 命中位 + 徽章相对偏移 OCR 数字。模板 = 实机裁片(惊喜盒无官方平面图标)。
# 模板裁盒体上部、避开徽章数字区——徽章数字随读数变化(⏳12→⏳9),含数字的模板跨读数结构性必败;裁片顶贴区域 rect 顶,盒体上浮超过源帧相位会漏检(接受)。
_GIFTBOX_TM_THR: float = 0.5
# 徽章 OCR rect 相对模板命中左上角的偏移 (dx1, dy1, dx2, dy2),含 ±6px 浮动余量。与模板文件像素锁定:重裁模板必须同步重标本偏移。
_GIFTBOX_BADGE_OFFSET: tuple[int, int, int, int] = (18, 82, 88, 119)
# 读数 sanity 界:越界 = OCR 误读 → 该件作废。倒计时件卡面初始 ≤12(命运礼物 12、火花礼盒 10)。
_GIFTBOX_READ_MIN: int = 1
_GIFTBOX_READ_MAX: int = 12
_giftbox_tmpl_gray: MatLike | None = None
_giftbox_tmpl_loaded: bool = False


def _get_giftbox_gray() -> MatLike | None:
    """加载惊喜盒板件模板灰度图(模块级缓存;读不到 → None,本帧不检出)。

    ``assets/template/cw_others/loot/``(实机裁片 129x86),经框架 TemplateLoader 读。
    ⚠️ 换模板文件需重启 server(module 级缓存;与星徽秘典/邀请函同型坑)。
    """
    global _giftbox_tmpl_gray, _giftbox_tmpl_loaded
    if not _giftbox_tmpl_loaded:
        from one_dragon.base.screen.template_loader import TemplateLoader

        _giftbox_tmpl_loaded = True
        ti = TemplateLoader().get_template(_STAR_LOOK_TMPL_DIR, 'loot')
        _giftbox_tmpl_gray = ti.gray if ti is not None else None
    return _giftbox_tmpl_gray


def _giftbox_badge_reading(text: str) -> int | None:
    """徽章 OCR 文本 → ⏳N 读数(已知结构规则修复);读不出/越界 → None。
    已知结构 = 沙漏徽记 + 1-2 位数字:徽记在首且可被 OCR 误读成形近字符(字母/汉字/数字皆可),真数字恒在尾部
    → 修复 = 取尾 2 字符做 l/I/i/| → 1 形近修复后取数字;越界(徽记误读成数字并位)= 误读,作废不上报。
    """
    s = str_utils.remove_whitespace(text)
    if len(s) > 2:
        s = s[-2:]
    s = s.translate(str.maketrans({'l': '1', 'I': '1', 'i': '1', '|': '1'}))
    digits = str_utils.get_positive_digits(s)
    if digits is None or not (_GIFTBOX_READ_MIN <= digits
                              <= _GIFTBOX_READ_MAX):
        return None
    return digits


def find_giftbox_sight(ctx: SrContext, screen: MatLike) -> tuple[int, ...]:
    """战利品区惊喜盒板件 ⏳N 读数观察 → ``(N, ...)``(按命中 (x,y) 序)。
    两段式:段1 盒体模板在「区域-奖励」rect 内区域搜索(区域 rect 经 ctx screen_info 现役通道取,禁硬编码坐标;多命中 NMS 分离,互距 > 模板宽 0.6);段2 命中位 + ``_GIFTBOX_BADGE_OFFSET`` rect OCR 徽章数字(全图 OCR 缓存复用)。
    读不出 / 非数字 / 越界 → 该件作废(不留半条);全未检出 → 空元组(空 = 零样本,非「无盒」存在性断言——空读由写入口零写承接);纯读零副作用,可离线 fixtures 直测。
    """
    tmpl = _get_giftbox_gray()
    panel_rect = _area_rect(ctx, '区域-奖励')
    if tmpl is None or panel_rect is None:
        return ()
    x1, y1 = panel_rect.x1, panel_rect.y1
    panel = screen[y1:panel_rect.y2, x1:panel_rect.x2]
    if panel.size == 0:
        return ()
    gray = cv2.cvtColor(panel, cv2.COLOR_RGB2GRAY)  # 框架 screen RGB(同 find_ore_sights)
    th, tw = tmpl.shape[:2]
    if panel.shape[0] < th or panel.shape[1] < tw:
        return ()
    res = cv2.matchTemplate(gray, tmpl, cv2.TM_CCOEFF_NORMED)
    if float(res.max()) < _GIFTBOX_TM_THR:
        return ()
    # 双盒物理间距远超模板宽,互距阈取 0.6 倍模板宽即可分离。
    min_dist = tw * 0.6
    ys, xs = np.where(res >= _GIFTBOX_TM_THR)
    ranked = sorted(zip(ys, xs, strict=True),
                    key=lambda p: res[p[0], p[1]], reverse=True)
    peaks: list[tuple[int, int]] = []   # panel 相对 (x, y),防互距比较跨坐标系
    for py, px in ranked:
        if all((int(px) - qx) ** 2 + (int(py) - qy) ** 2 > min_dist ** 2
               for qx, qy in peaks):
            peaks.append((int(px), int(py)))
    # 元素序 = 命中 (x,y) 坐标排序(先例 find_ore_sights 惯例,非游戏语义序)
    anchors = sorted((Point(x1 + qx, y1 + qy) for qx, qy in peaks),
                     key=lambda p: (p.x, p.y))
    dx1, dy1, dx2, dy2 = _GIFTBOX_BADGE_OFFSET
    out: list[int] = []
    for a in anchors:
        badge_rect = Rect(a.x + dx1, a.y + dy1, a.x + dx2, a.y + dy2)
        for t in _ocr(ctx, screen, badge_rect):
            n = _giftbox_badge_reading(t.data or '')
            if n is not None:
                out.append(n)
                break
    return tuple(out)


# ===== 穿戴装备识别(below-avatar mini icon)=====
#: 棋盘左右对称的中轴 x(1080p 画面宽度的一半)。各排卡片实测都以它为中心左右对称。
_BOARD_AXIS_X: int = 960

#: 装备图标行相对头像框中线的推开系数,按排前缀开头匹配;不在表里的排(备战栏)= 1.0 不推。后排槽数不固定(画面档 后排 / 后排 N 槽 各一套前缀),新增一种槽数不用补表。
#: 为什么推:棋盘是斜面、卡片上窄下宽,装备图标在卡片最底下——离中轴越远的槽位,图标整组离头像框中线越远,每过一位差 2 到 3 像素。
#: 取值:按卡片底边深色描边量各槽底部中心、对中轴作过原点直线拟合(后排 6/7/8/9 槽与前排共 32 个位置,残差 ≤2.4 像素);回归见 sr-od-test test_cw_equipment.py。
_ICON_ROW_SPREAD: dict[str, float] = {
    '前排': 1.010,
    '后排': 1.019,
}


def icon_row_spread(row_prefix: str) -> float:
    """这一排的装备图标相对头像框中线的推开系数(见 :data:`_ICON_ROW_SPREAD`)。

    :param row_prefix: 画面建档里的排前缀(前排 / 后排 / 后排 N 槽 / 备战栏)。
    """
    for key, spread in _ICON_ROW_SPREAD.items():
        if row_prefix.startswith(key):
            return spread
    return 1.0


def avatar_to_below(rect: Rect, row_prefix: str, half_w: int = 70, dy: int = 14, half_h: int = 33) -> Rect:
    """槽位 avatar rect → below-avatar icon 搜索 rect(avatar 底部下方,穿戴装备 icon 显示处);``dy`` 相对 avatar 底部,后排 / 备战席自动跟随。
    ``half_w=70``:3 件 icon 横排跨度 ~86px(cx±43),55 会切边缘 icon;70 覆盖 3 件且不含邻槽(front-2 在 cx+~144 外)。
    水平中心取图标整组的中心,不是头像框中线(按 :func:`icon_row_spread` 把头像框中心推离中轴)——搜索区的水平中线必须落在图标整组中心上,``read_equipped_below`` 按它排布件候选位置。
    """
    cx = (rect.x1 + rect.x2) // 2
    spread = icon_row_spread(row_prefix)
    if spread != 1.0:
        cx += round((cx - _BOARD_AXIS_X) * (spread - 1.0))
    cy = rect.y2 + dy
    return Rect(cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def read_row_equipped(
    ctx: SrContext,
    screen: MatLike,
    tmpl_grays: dict[str, MatLike],
    prefix: str,
    count: int,
    deferred_logs: list[EquippedLog] | None = None,
) -> dict[int, list[str]]:
    """某排(前排/后排/备战栏)每槽 below-avatar 已穿装备 → {slot_idx: [装备名]}(纯读)。
    空槽 → 该 slot 不在 dict;读不清的名字 / 格子是 cw_equipment.EQUIP_UNKNOWN。与 read_deployed_rows(角色身份)互补。
    纯读可进认一遍的工作线程(并发安全);deferred_logs 原样交给 read_equipped_below,工作线程里跑时要传。
    """
    below_rects = [(idx, avatar_to_below(r, prefix)) for idx, r in _ctx_slots(ctx, prefix, count)]
    return read_equipped_below(screen, tmpl_grays, below_rects, icon_top_y=equip_icon_top_y(prefix),
                               deferred_logs=deferred_logs)
