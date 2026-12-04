"""货币战争 **备战屏 视觉身份观测**(SIFT,非 OCR)。

与 ``cw_observation``(OCR 字段)互补:本模块读 OCR 看不见的**身份** —— 备战栏 / 舞台槽内角色
立绘 → 规范名(``read_deployed_rows`` / ``read_bench_view``),用 ``currency_war_char_id`` 的
SIFT 匹配器对模板库(生产用 ``cw_character_avatar`` 官方立绘库,见 ``currency_war_char_id`` docstring)。

**与状态容器跟踪的关系**(设计):备战席/上场位默认由 bot 跟踪(动作推演 + 观察对账写状态容器,
见 kernel/cw_game_state)—— plan-time 快、无需 SIFT。本模块的视觉 reads 是
**独立旁路**,用途:① 离线从截图重建状态容器形状(测试 / replay,无需跑 bot);② 跟踪漂移时
从画面恢复 / 校验。故**不**接进 ``read_game_state``(避免每帧 SIFT + 双写冲突)。

**产形(P6 观察链直产)**:读链直接产状态容器形状,无中间形 ——
备战席 = ``read_bench_view`` → :class:`BenchView`(占槽物品 kind 识别期按模板细分
supply_box/tome/bookcard,不经「事后拼 kind 映射」);上场位 = ``read_deployed_rows``
→ (前排,后排) Unit 行(排归属由读链行参承载)。

槽位坐标 = screen_info 固定 area(``前排-1..4`` / ``后排-1..6`` / ``备战栏-1..9``),经
``cw_obs_core._area_rect`` 读 —— 改坐标改 yml 即可。空槽位 SIFT 内点低 → 自然落 None
(无需「槽位是否填充」预判)。

**架构:纯 CV 核心 + ctx 薄包装** —— ``identify_slots`` 只吃 (screen, templates, slots, row),
可离线硬编码 rect 测;``read_deployed_rows`` / ``read_bench_view`` 从 ctx screen_info 取 rect
再调核心。与 ``currency_war_char_id`` 同样的「纯 CV + 外部接入」分层。

**可靠性:实测初步可用(D-22)**:r1-8 备战截图 SIFT 立绘库 **6/6 有角色槽命中**(inliers
29-48)+ 空槽不误 → 立绘库可用,推翻脸库旧结论。待补:共脸变体样本 + 角色名 ground truth(见
``currency_war_char_id`` docstring)。
"""
from __future__ import annotations

from typing import NamedTuple

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils import str_utils
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_chars import (
    CHARACTER_ROSTER,
    SYSTEM_UNIT_ROSTER,
    SYSTEM_UNITS,
)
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
from sr_od.application.currency_war.obs.cw_equipment import (
    EquippedLog,
    equip_icon_top_y,
    read_equipped_below,
)
from sr_od.config.character_const import get_character_by_id
from sr_od.context.frame_source import frame_is_live
from sr_od.context.sr_context import SrContext

# 开拓者命途形态模板归一表(模板目录名 → 现役规范名)。模板库的
# ``开拓者·欢愉`` / ``开拓者·记忆`` 是旧季 plaza 独立卡名(烘焙库留存的旧季
# 模板);现役赛季 role_list 收敛为单一 ``开拓者``,实机对应卡 = 开拓商店专属
# 个性化开拓者(卡面显示玩家昵称,立绘 = 开拓者当前命途形态 art,与旧季
# 欢愉/记忆形态模板同源强命中,fixture bench6_momojie_r13 备战栏-6 裁片
# inliers=50 实证)。命中本表键而不过归一 → resolve None → 槽位身份被
# 静默丢弃,备战席把已入席卡读成空槽。
# 放置序 = 在册检查**之后**:未来赛季 role_list 若重新收录该名,注册表
# 语义自动接管,本表自然休眠。
_TRAILBLAZER_FORM_TO_BASE: dict[str, str] = {
    '开拓者·欢愉': '开拓者',
    '开拓者·记忆': '开拓者',
}


def _validate_trailblazer_form_map() -> None:
    """归一表目标名闭集校验(import 期,同 ``_validate_pinned_names_match_bridge``
    先例):目标必须全是现役 roster 成员——换季收缩致目标掉册时启动即炸,
    防归一静默产出注册表外名字。"""
    bad = {v for v in _TRAILBLAZER_FORM_TO_BASE.values()
           if v not in CHARACTER_ROSTER}
    if bad:
        raise ValueError(f'开拓者形态归一表目标名不在现役 roster(换季收缩?):{bad}')


_validate_trailblazer_form_map()


def resolve_char_name(avatar_id: str) -> str | None:
    """SIFT 的 avatar_id(模板目录名)→ 货币战争规范名(注册表成员,双 roster)。

    **半身立绘库(``cw_character_avatar``)key = 中文规范名**(官方 plaza 烘焙,含变体独立模板,如
    ``姬子·启行`` / ``千冶·刃``;系统单位 = 实拍模板,如 ``佩佩``)→ ``identify_character`` 返回的
    avatar_id 已是规范名 → 本函数 ``avatar_id in CHARACTER_ROSTER`` /
    ``in SYSTEM_UNIT_ROSTER`` 直接命中返(角色/系统单位双 roster,识别链
    语义 = registry 详设 2.10)。变体**可被 SIFT 区分**(D-54 验:
    deployed_p1r9 后排-2 姬子·启行 inliers=38,基础姬子 <7 连 top3 未进 —— 共脸对分数拉开,
    非无法区分;旧「脸库归一·SIFT 无法区分变体」结论是脸库时代产物,已废)。

    换季改名归一:旧季独立卡名的留存模板(开拓者命途形态,见
    ``_TRAILBLAZER_FORM_TO_BASE`` 表注)归一到现役规范名后才判
    "不在注册表";归一目标名 import 期闭集校验。

    legacy 脸库路径(``get_character_by_id`` 英文 id→cn + 子串消歧)是
    英文 id 兜底,半身立绘库基本不走;两 roster 都不在 → 走 legacy →
    仍无 → None(SIFT 命中但不在货币战争注册表,如脸库误匹配)。
    """
    if avatar_id in CHARACTER_ROSTER:
        return avatar_id   # CW 立绘库 key 是中文规范名(plaza 烘焙),直接返(非主游英文 id)
    if avatar_id in SYSTEM_UNIT_ROSTER:
        return avatar_id   # 系统单位模板(实拍 key 同为规范名)
    if avatar_id in _TRAILBLAZER_FORM_TO_BASE:
        return _TRAILBLAZER_FORM_TO_BASE[avatar_id]   # 换季改名归一(表注:在册检查优先)
    c = get_character_by_id(avatar_id)
    if c is None:
        return None
    cn = c.cn
    if cn in CHARACTER_ROSTER:
        return cn
    for name in CHARACTER_ROSTER:          # 变体消歧:roster 含此 cn 名的成员
        if cn in name:
            return name
    return None


def ensure_portrait_templates(ctx: SrContext) -> AvatarTemplates | None:
    """确保 ctx 缓存 ``cw_character_avatar`` 立绘 SIFT 模板(根级库);返 templates 或 None(目录缺)。

    首次 load 缓存 ``ctx.cw_portrait_templates``;后续读缓存。**shop SIFT**(D-55,``read_shop_cards``)
    + deployed/bench SIFT 身份识别的模板加载点(deploy_bench 也读写此缓存)。**幂等**:同值重 load 无害。

    **并发安全**:只缓存只读资源(非 session/游戏状态),与运行中 operation 不竞争(同 ensure_equip_tm_templates)。
    buy 在 deploy 之前(BattlePrepCycle: buy→deploy),故 shop 不能依赖 deploy 才加载的模板 → 本函数按需加载。
    """
    templates = getattr(ctx, 'cw_portrait_templates', None)
    if templates is None:
        base = get_project_root() / 'assets' / 'template'
        portrait_dir = base / 'cw_character_avatar'   # 官方立绘库(plaza big_icon 烘焙,含 mask;唯一库,旧手采库已删)
        if not portrait_dir.is_dir():
            return None
        templates = load_avatar_templates(portrait_dir)
        ctx.cw_portrait_templates = templates
    return templates


# 金星(亮金色五角星)HSV 范围(CV 采样 4 样本 star_front_1..4 标定;crop=RGB)。
# 亮金色 ≈ #FFD700:H 黄~橙(OpenCV 0-180),高 S 高 V。立绘金色装饰(衣服/腰带)也命中 → 靠位置(底部)过滤。
# HSV 金色范围;**V>150** 只抓自发光亮金星,滤暗金衣服装饰(实测标定):
# 前排角色立绘底部有大量暗金衣服(V80-150)淹没金星,旧 V>80 把衣服抓成 area1279 大块致检测崩溃。
_STAR_GOLD_LO: tuple[int, int, int] = (10, 40, 150)
_STAR_GOLD_HI: tuple[int, int, int] = (45, 255, 255)
# TM 匹配阈值(0.45)。**根因实测**:第2星 TM val 系统性低于第1星(第1 0.62-0.69 / 第2
# 0.45-0.58)—— 两星**紧贴遮挡**,第2星 mask 不完整 → val 偏低;各排一致(星尺寸 17-19px 跨排相同,**非缩放
# 失配**,多模板 per 排无用,实测推翻)。val 随紧贴程度变(后排-6 最紧 val~0.45 / 后排-3 0.51)。
# thresh 0.45 = **真第2星(≥0.45)与噪声装饰(<0.40)的分界**,非打地鼠补丁。验:立绘库 0/71 + 全 fixture
# 无新 FP + 所有 2★ 槽读 2(0.40 才过数噪声,余量 ~0.05)。迭代史:0.55→0.50(后排-3)→0.45(后排-6)。
_STAR_TM_THRESH: float = 0.45
# peak 轮廓圆度下限(实测标定:0.25)。原 0.35 太紧 —— 真金星 circ 实测 0.34-0.50(随槽位
# 渲染微变),备战-9 边槽把同颗星 circ 压到 0.34<0.35 被误拒 → 2星读 1(假阴)。**立绘库 0/71 误判
# 不靠 circ**(area+aspect+V>150+TM 已挡死,circ>0.0 仍 0/71)+ 全 fixture 无新 FP → 放宽到 0.25 留足余量。
_STAR_CIRC_MIN: float = 0.25
# peak 局部轮廓的形状门槛,两种配色共用面积上限与长宽比下限:大块衣服 area >600、竖长细条长宽比 <0.80。
_STAR_AREA_MAX: int = 320
_STAR_ASPECT_MIN: float = 0.80
# 金星路径:面积下限 80、长宽比上限 1.20、圆度下限 _STAR_CIRC_MIN。真金星轮廓实测 area 90-190、
# 长宽比 0.84-1.19;衣饰碎块 area 15-66,过得了面积门的金色衣饰(领结/饰带)长宽比 1.27+。
_STAR_AREA_MIN: int = 80
_STAR_ASPECT_MAX: float = 1.20
# 光环持有者(身上带着主角光环的角色)卡上的星换了配色:白芯 + 蓝色描边的四角星,颗数与排布和普通卡
# 一样,只是不是金色 → 金色掩码对它恒空,只能兜底读 1(2/3 星的主角全读成 1 星)。识别走同一条模板
# 匹配流水线,只换掩码:蓝(描边与光晕)或 近白(星芯)。近白会把衣服亮色也收进来,所以这套掩码只在
# 金色一颗星都没找到时才启用——普通卡必带金星,对普通卡跑它会把金星的白芯和衣服亮色数成 2。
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
# 星组居中校验(只用于蓝白星路径):卡上的星组水平居中于卡面,搜索区取卡宽中段,所以星组中心离搜索区
# 中点只有几像素(对齐正确的槽位实测 ≤5.5)。蓝白星路径上过得了形状门的衣服亮色 / 浮层白边都在卡的
# 边上(星组中心实测偏 15-37 像素):星组中心偏离超过本值时去掉离中点最远的峰再看,只剩一个仍不居中
# 就整行作废。金星路径不做这项校验(现行行为不动)。
# 失效边界:槽位矩形与卡面错位的帧(实机偶发,金星 2 星行约 0.8% 偏超本值,偏 7~27 像素)上,主角卡的
# 真星组会被整行作废、读成 1。放宽本值补救不了——要挡的假行偏 7~13 像素,与这些帧重叠。
_AURA_CENTER_TOL: float = 6.0


class _StarGate(NamedTuple):
    """一套配色的星在匹配流水线里用的门槛。``center_tol`` 为 None = 不做星组居中校验。"""
    area_min: int
    aspect_max: float
    circ_min: float
    center_tol: float | None


#: 金星路径的门槛。
_GOLD_STAR_GATE = _StarGate(_STAR_AREA_MIN, _STAR_ASPECT_MAX, _STAR_CIRC_MIN, None)
#: 光环持有者白芯蓝边星的门槛。
_AURA_STAR_GATE = _StarGate(_AURA_STAR_AREA_MIN, _AURA_STAR_ASPECT_MAX, _AURA_STAR_CIRC_MIN, _AURA_CENTER_TOL)
# 四角星 TM 模板(单星 mask,19x19 area190,从备战栏-1 单星提取);模块级缓存避免每帧 imread。
_STAR_TMPL_CACHE: MatLike | None = None


def _load_star_tmpl() -> MatLike | None:
    """加载四角星 TM 模板(模块级缓存,首次 imread 后复用);缺失返 None(read_star fallback 1)。"""
    global _STAR_TMPL_CACHE
    if _STAR_TMPL_CACHE is None:
        # 模板目录:根级 cw_ 前缀(cw_star/;currency_war 类目已上移退役)
        p = get_project_root() / 'assets' / 'template' / 'cw_star' / 'star_gold_tmpl.png'
        if p.exists():
            _STAR_TMPL_CACHE = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
    return _STAR_TMPL_CACHE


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


def _star_shape_ok(mask: MatLike, py: int, px: int, th: int, tw: int, gate: _StarGate) -> bool:
    """peak 局部形状校验:模板窗 ``mask[py:py+th, px:px+tw]`` 内最大轮廓的 area 在
    ``[gate.area_min, _STAR_AREA_MAX]``、长宽比在 ``[_STAR_ASPECT_MIN, gate.aspect_max]``、
    圆度 > ``gate.circ_min`` 才算一颗星(滤衣饰碎块与细长条)。"""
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
    return (gate.area_min <= la <= _STAR_AREA_MAX
            and _STAR_ASPECT_MIN <= aspect <= gate.aspect_max
            and circ > gate.circ_min)


def _center_star_row(row: list[tuple[int, int]], region_w: int, tw: int, tol: float) -> list[tuple[int, int]]:
    """星组居中校验(蓝白星路径用,``tol`` = ``_AURA_CENTER_TOL``,为什么只给蓝白星路径用见该常量注释)。

    ``row`` = 同一行的峰 ``[(py, px), ...]``;星组中心 = 最左、最右两个模板窗的中点。中心离搜索区
    中点超过 ``tol`` 就去掉离中点最远的峰再看;只剩一个仍不居中 = 那不是星,返回空列表。"""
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


def _count_star_peaks(mask: MatLike, tmpl: MatLike, gate: _StarGate) -> int:
    """在二值 ``mask`` 上数四角星:模板匹配 → 阈值 ``_STAR_TM_THRESH`` → NMS 分离紧贴的星 →
    局部形状校验 → 行对齐取星最多的一行 →(门槛要求时)星组居中校验。没有合格的峰返回 0。

    行对齐:真星 N 颗 = 水平一排(同 y ±4px);衣饰(肩部领结/饰带)形状可能过形状门但 y 偏上、
    不在星行上,所以过形状门的峰按行聚类,只取峰最多的一行(平局取 y 大者——星行在底部)。"""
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
    passed: list[tuple[int, int]] = [
        (py, px) for py, px in peaks if _star_shape_ok(mask, py, px, th, tw, gate)]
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


def read_star(crop: MatLike) -> int:
    """数角色卡底部的星(星级);``crop`` = 槽位 RGB 裁片(含立绘 + 底部星行)。

    星 = 四角星(✦),在立绘底部中央(y > 0.65h);1/2/3 星 = N 颗并排。两套配色走同一条模板匹配
    流水线(``_count_star_peaks``),只换掩码:
    ① 普通卡的金星(自发光亮金黄,掩码见 ``_gold_star_mask``);
    ② 光环持有者的白芯蓝边星(掩码见 ``_aura_star_mask``)——只在金色一颗都没找到时才试(原因见
       ``_AURA_STAR_BLUE_LO`` 注释)。

    为什么用模板匹配而不是数连通域:星紧贴(2 星间隙小)、衣服上又有金色装饰,连通域法会把紧贴的
    星连成一块、把衣服淹没成大块;模板匹配给每颗星独立打分,NMS 分离紧贴,局部形状校验滤衣饰。
    阈值 0.45 是「真第 2 星(紧贴致掩码不完整,分数偏低,实测 ≥0.45)」与「衣饰噪声(实测 <0.40)」的分界。

    :return: 星级(≥1);空图/无匹配/模板缺 → 1(角色必有星,fallback)。
    """
    if crop is None or crop.size == 0:
        return 1
    tmpl = _load_star_tmpl()
    if tmpl is None:
        return 1
    h, w = crop.shape[:2]
    region = crop[int(h * 0.65):, int(w * 0.15):int(w * 0.85)]  # 底部中央带(cy>0.65,盖前排0.72)
    if region.size == 0:
        return 1
    count = _count_star_peaks(_gold_star_mask(region), tmpl, _GOLD_STAR_GATE)
    if count == 0:
        # 蓝白星路径跑在没找到金星的格子上,格子未必是卡(结算数字、面板白边都会进这套掩码):
        # 一张卡最多 3 颗星,数出更多说明数到的不是星,按没找到处理。
        count = _count_star_peaks(_aura_star_mask(region), tmpl, _AURA_STAR_GATE)
        if count > 3:
            count = 0
    return max(count, 1)


# ===== 合成特效帧态门(抽样)=====
# 病灶(§三 star 层,抽样 2/2 采新帧全错):read_star 会采在 3合1 合成
# 星爆动画/拖拽过渡窗内(特效遮挡第 2 星 → 读 1),对账侧「连续 2 次回退才采新」
# 防抖会被**持续 ≥2 帧的动画窗**骗过(第 2 帧仍在窗内 → 假确认采新 1★ 毒化)。
# 修法:回退**采新确认前**先过本帧态门——特效帧在场上 = 读数不可信窗,保旧且
# **不推进**防抖计数(冻结,非清零:动画结束后的干净回退帧仍能确认)。
# 与既有回退防抖(r34 前是逐角色计数)的关系:防抖管「时间维」(单帧疑云
# 下帧确认),本门管「帧态维」(本帧物理上不可信)——正交合并,防抖主干不动。
#
# 两签名均 4 帧正样本(判读)+ 全部可用负样本标定(RGB 约定,生产
# read_image 同约定;离线标定,脚本 .debug/temp/cw_w292_calib5.py):
#
# 1. **合成星爆粒子**(正样本 obs_conflict_star__a61848f0:前排带金色四角星
#    爆点):前排棋盘带内严橙金窗口(自发光取色,窗域 = 下方
#    ``_STARBURST_GOLD_LO/HI``)连通域(≥9px)计数。标定:星爆帧 460px/8 个
#    ≥9px 域;负样本
#    4 帧(稳定×2/8 格局/7 格局)gold_px 0-50 但 **≥9px 域全为 0**(卡面
#    金色装饰被窗口与面积双门滤净)→ 阈 3 = 正样本下限 8 的 0.375×、负样本
#    上限 0 之上,不贴任何一侧。
# 2. **「备战席已满」红色警告横幅**(正样本 obs_conflict_star__46d292eb:
#    拖拽合成过渡帧,拖拽中浮空卡 + 满席红斜纹空槽 + 横幅):横幅带内
#    R−max(G,B)>40 像素占比。标定:拖拽帧 0.138;其余 6 帧全部 ≤0.013
#    (红发角色卡不与横幅带重叠)→ 阈 0.06 居中(正 2.3×/负 4.6× 余量)。
# 边界(如实):两签名各只有 1 个正样本帧,阈值留了倍数余量但属**单正样本
# 标定**;星爆若发生在后排/拖拽过渡无满席横幅的形态未采到 —— 漏检时既有
# 防抖仍兜底(门是加强不是替代),误检代价 = 多保旧一帧(自愈)。复现新形态
# 再扩签名。
#: 星爆粒子严橙金窗口(HSV 上/下界;RGB 约定,生产 read_image 同约定):
#: H=25-30 / S≥60 / V=255 饱和截断(背景 V 163-198 / 金发 V≤243)——
#: 自发光橙金专属独立严窗,不能复用金星 _STAR_GOLD(10-45/V>150,fixture
#: 实测该窗口把亮色立绘背景/金发全部吃进)。
_STARBURST_GOLD_LO: tuple[int, int, int] = (22, 60, 248)
_STARBURST_GOLD_HI: tuple[int, int, int] = (40, 255, 255)
_MERGE_EFFECT_FRONT_BAND: tuple[int, int, int, int] = (400, 420, 1500, 580)
#: 星爆粒子连通域面积下限(px;负样本卡面金装饰最大域 8px,真爆点 12-133)
_MERGE_EFFECT_COMP_MIN_AREA: int = 9
#: ≥9px 粒子域数阈值(星爆帧 8 / 负样本全 0;取 3 居中)
_MERGE_EFFECT_GOLD_MIN_COMPS: int = 3
#: 满席警告横幅带(1080p;x1,y1,x2,y2;46d292eb 实测横幅位置)
_BENCH_FULL_BANNER_RECT: tuple[int, int, int, int] = (470, 515, 1450, 555)
#: 横幅红主导判定:R − max(G,B) > 本值算红主导像素(横幅深红底+红字实测)
_BANNER_RED_DOM_DIFF: int = 40
#: 横幅红主导占比阈值(拖拽帧 0.138 / 负样本 ≤0.013;取 0.06 居中)
_BANNER_RED_DOM_MIN: float = 0.06


def is_merge_effect_frame(screen: MatLike | None) -> bool:
    """合成特效帧态判定:当前帧是否处于 3合1 星爆动画/拖拽
    合成过渡窗内 → True(read_star 读数不可信,消费方保旧)。

    判据 = 两签名任一命中(标定数字与边界见上方常量块注释):
    ① 前排棋盘带严橙金窗口连通域(≥``_MERGE_EFFECT_COMP_MIN_AREA``)计数
      ≥ ``_MERGE_EFFECT_GOLD_MIN_COMPS``(星爆粒子);
    ② 满席警告横幅带红主导占比 ≥ ``_BANNER_RED_DOM_MIN``(拖拽合成过渡)。

    ``screen`` = 全帧 RGB(None → False,离线/读失败不拦);非 1080p 帧越界
    裁切自动收缩为空 → False。best-effort:任何异常 → False(不拦,防抖
    主干仍兜底——门失效的代价回到既有回退行为,不引入新故障面)。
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
) -> list[tuple[int, Unit]]:
    """纯 CV:按槽位裁切 → SIFT 识别 → 命中列表(离线可测,无 ctx 依赖)。

    :param slots: ``[(slot_idx, rect), ...]``;rect = 1080p 槽位矩形(来自 screen_info 或硬编码)。
    :param row: ``"front"`` / ``"back"``(已上阵排,开拓者形态归一依据);``""``(备战栏,
        无形态归一)。排归属不入命中形状(状态容器 Unit 无排位,由调用方行参/行域承载)。
    :param min_inliers: 识别门槛(identify_character 透传)。部署排(有场景背景)传更高
        (``_DEPLOYED_MIN_INLIERS``);备战栏卡槽背景干净,保持默认。
    :param live_only: 部署排专用(定策):
        plaza 官方 art(插画)对棋盘 3D 站立小人是**跨域匹配**,分数不稳
        (错位窗口时代曾出 0-26 弱命中/假阳带,真窗口下空槽已零假阳但跨域
        弱命中风险仍在,run20 商店卡同型);**现场采集 art(raw_board 变体/
        纯现场主档)才是同域信号**(真窗口实测强命中,空槽 0 假阳)。True 时:
        命中主档且该角色存在现场变体 → 拒(漏读走「未知」对账可见,好过跨域
        弱命中毒板面);命中变体键或纯现场主档角色(佩佩/狸猫对)→ 收。
        例外:主档内点 ≥ :data:`_LIVE_ONLY_PLAZA_STRONG` 时收 ——
        跨域弱命中带实测上限 29(33 帧板面基准,空槽全库最高内点),强主档
        (如开拓者·欢愉 73 内点)远超弱带,按「有变体即拒」误杀。
        ⚠️ 变体必须真窗口采(旧错位残片变体会在正位帧上输给 plaza 主档 →
        live_only 假阴丢读,万敌@s2 实证后已全量重采)。
    :param center_gate: 部署排专用(**位置感知识别**)。角色卡宽
        (~170px) > 槽窗宽(~142px),槽裁片必然渗入邻卡边缘;同名邻窗双命中
        由既有幽灵去重吸收,**异名**渗漏(邻卡残条命中邻卡同款饰品)会以弱
        内点压过本窗真身。True 时改走中心归属门:每槽在**横向扩展窗**
        (data:`_DEPLOYED_EXPAND_PAD`)内取全库假设列表
        (func:`identify_hypotheses`),homography 投影模板中心落在**本槽核**
        (原 rect)内才认领,再过同一套阈值/歧义语义
        (func:`currency_war_char_id._resolve_best`)—— 渗漏假设的中心在邻槽,
        几何直接出局,与内点数无关。 False(默认)= 旧逐槽裁片路径
        (备战栏/商店卡窗与卡同宽无渗漏,保持不变)。
    :return: 命中列表 ``[(slot_idx, Unit), ...]``(槽位对直产——Unit 无槽位
        信息位,位置只在本读链局部存在;空槽 / 低内点 / 歧义 / 非 roster →
        跳过,不进列表;equips 恒空表 —— 身份链不读装备,装备在
        read_row_equipped 独立通道)。

    每槽:裁 ``screen[y1:y2, x1:x2]`` → ``identify_character``(SIFT 对脸库)→ ``resolve_char_name``
    → 规范名。阵营/位置偏好不入形状(消费点经注册表按 char_id 派生);star =
    ``read_star``(立绘底部金星计数)。

    **相邻幽灵去重**:部署位的角色卡牌比槽窗宽(实测约 170 vs 142px,VLM
    量测),单张卡的立绘可能渗进相邻窗口 → 同名角色相邻两窗双命中(真身
    高分 + 渗出残影低分)。规则:同名相邻双命中且低分 < 高分×0.5 → 判低分
    为残影剔除;其余(分数相近 = 真双副本 / 不相邻)保留。真窗口帧(佩佩局
    双帧)暂未复现幽灵——规则作廉价保险存在,标定数字见 :data:`_GHOST_RATIO`。
    """
    hits: list[tuple[int, Unit, int]] = []   # (slot_idx, unit, inliers) 去重用
    _has_variant: set[str] | None = None
    if live_only:
        # P4R4 漏斗批:变体主档集可由调用方注入(全库口径)——漏斗传的是
        # 缩小子集模板字典,子集内推导会漏「主档在子集、变体不在」的拒收
        # 判定 → live_only 语义必须恒基于全库(默认 None = 从传入 templates
        # 推导,旧调用零变化)。系统单位变体全为同域棋盘头像,不进拒收集。
        _has_variant = variant_keys if variant_keys is not None else \
            _full_variant_keys(templates)
    for slot_idx, rect in slots:
        if center_gate:
            crop, avatar_id, inliers = _identify_center_gated(
                screen, rect, templates, min_inliers, live_only, _has_variant)
        else:
            crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
            avatar_id, inliers = identify_character(
                crop, templates, min_inliers=min_inliers, return_key=live_only)
            if avatar_id is not None and live_only:
                # 主档命中但该角色有现场变体(变体没赢)→ 跨域弱命中拒(见 live_only 参数说明)
                if '#' not in avatar_id and avatar_id in _has_variant:
                    avatar_id = None
                else:
                    avatar_id = avatar_id.split('#')[0]
        if avatar_id is None:
            # 三态判定面增态(裁定①):亮度≥50 的 miss =
            # 应有内容但识别失败 → unknown 显态(豁免
            # 延后:写端仍沿用不写,本判定只解除「失读与真空」沉默二义);
            # <50 = 确证空位,良性 miss 不留痕(与 shop 亮度判定表同源)。
            continue
        name = resolve_char_name(avatar_id)
        if name is None:
            continue
        hits.append((slot_idx, Unit(
            char_id=name,
            star=read_star(crop),            # 立绘底部金星计数(1/2/3 星;见 read_star)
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
    return [(_s, c) for k, (_s, c, _n) in enumerate(hits) if k not in drop]


#: 相邻幽灵判定比(同名相邻双命中,低分 < 高分×本值 → 剔低分)。机制依据:
#: 角色卡比槽窗宽(约 170 vs 142px),立绘渗入邻窗只会是残片 → 分数远低于
#: 真身;真双副本两窗各自完整、分数相近,不受影响。0.5 取「同角色两完整
#: 视图分数比」与「残片比」之间的保守值(真窗口帧暂未复现幽灵,规则为
#: 防御性保险,非实测标定——错位时代的 86/19 数字随伪象作废)。
_GHOST_RATIO: float = 0.5

#: 部署排识别门槛(identify_character min_inliers 覆盖值)。真窗口实测:空槽
#: 全库最高 0 分(错位时代的 11-26 假阳带是窗口切到邻卡残影的伪影),
#: 占用位命中 ≥30(变体强命中/plaza 主档跨域也能到 33)。15 取两者之间的
#: 防御值(拦裁边残影/跨域弱命中),非紧标定;备战栏卡槽背景同样干净
#: (真命中 35-57),保持默认 10 不抬高。
_DEPLOYED_MIN_INLIERS: int = 15

#: 部署排只认现场 art(live_only;佩佩局定策):plaza 官方 art 跨域
#: 弱命中(插画 vs 3D 站立小人,run20 商店卡同型问题)不做部署排身份依据;
#: 现场变体(真窗口 raw_board)同域强命中,空槽零假阳。漏读代价(未知位,
#: 对账可见)< 跨域弱命中毒化代价。**变体必须真窗口采**(旧错位
#: 残片变体致 live_only 假阴,万敌@s2 丢读实证;已全量重采)。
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
    """部署排单槽中心归属识别:扩展窗全库假设 → 槽核内认领 → 统一决策。

    ① 横向扩展窗(``_DEPLOYED_EXPAND_PAD``,y 不扩 —— 渗漏只在 x 向;上下邻带
       是 HUD/场景,拉入徒增噪声);② :func:`identify_hypotheses` 全库假设;
    ③ 双重位置门:homography 投影模板中心 x 落在本槽核(原 rect)
       内**且**裁决计**核内内点**(证据落点须在本槽)—— 邻卡渗漏假设的中心在
       邻槽核,几何出局;跨域噪声假设中心可能贴核边缘蹭进(佩佩局空槽
       忘归人 21 内点案),其证据大多在核外,核内计数不过阈值;
    ④ 认领后的假设表走 :func:`currency_war_char_id._resolve_best`(阈值/歧义比/
       色相仲裁与旧路径同一语义;色相仲裁喂**原槽窗**裁片 —— 扩展窗含邻卡
       会带偏同型异色对的色相符号,狸猫对实测翻案);
    ⑤ live_only 强主档例外(≥``_LIVE_ONLY_PLAZA_STRONG``)。

    :return: ``(crop, 模板键 or None, 内点)``;crop = **原槽窗**裁片
        (star 读取等后续消费与旧路径同几何,不吃扩展窗);内点 = 胜出假设核内数。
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
    """状态容器 level 读口(终态契约 §A:last_level_obs 单调链停用,单一源 =
    gs.level 覆盖/carried)→ 无 session/无值 → None。

    布局选档的 level 源(后排槽数由 level 驱动)。离线/无
    session 场景返 None(调用方退 6 槽基线)。**单一源可信门**(15 号稿
    启发式兜底帧的 level 值不参与——状态容器侧该门由喂入结构性
    满足(``read_game_state`` 仅 authoritative 帧观察写 level,兜底帧走
    carry 沿用),取状态容器值直取即可信域。
    """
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
    """level authoritative 位单一读口(15 号稿 §2.3/§3.2①)→ 三态:

    ``True`` = 状态容器 level 当前值来自真读观察(Field.source='observation');
    ``False`` = 沿用态(source='carried',启发式兜底帧不写状态容器,沿用值非
    新证);无 session / level 从未观察 → ``None`` = 未声明(布局公式通道
    维持现行为,零行为变更)。last_state 链停用换源:旧帧显式位
    ``level_readable`` 的 observed/兜底两态由状态容器 source 镜像(喂入口
    ``read_game_state`` 观察写=真读/carry=兜底帧),布局公式与 14 号稿
    level 消费门共用本定义,不得各写一份「什么算可信 level」。"""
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
) -> list[tuple[int, Unit]]:
    """只认人:前排 4 格 → ``[(排内 1 基槽号, Unit)]``。

    空槽、认不出 → 不进命中列表(宁缺勿造)。纯计算:没有文字识别、不写日志和证据、
    不看帧标记,可以放进工作线程。备战识别入口在主线程调它——认完前排才能算后排格数
    (「多一格」的角色信号要从认前排的结果算,见 :func:`cw_back_layout.front_summon_extra`;
    另一个信号——画面上多出的那一格在不在——由 :func:`cw_back_layout.resolve_back_slots`
    自己看),算完才轮到 :func:`identify_back_row`。

    :param session: 局会话。传了认角色走三层漏斗(:func:`identify_slots_tiered`,漏斗状态挂在
        会话上,读和写都在这一次调用里),不传走全库(:func:`identify_slots`)。
    """
    if session is None:
        return identify_slots(screen, templates, _ctx_slots(ctx, '前排', 4), 'front',
                              min_inliers=_DEPLOYED_MIN_INLIERS,
                              live_only=_DEPLOYED_LIVE_ONLY,
                              center_gate=_DEPLOYED_CENTER_GATE)
    return identify_slots_tiered(session, screen, templates, _ctx_slots(ctx, '前排', 4),
                                 'front',
                                 min_inliers=_DEPLOYED_MIN_INLIERS,
                                 live_only=_DEPLOYED_LIVE_ONLY,
                                 center_gate=_DEPLOYED_CENTER_GATE)


def identify_back_row(
    ctx: SrContext, screen: MatLike, templates: AvatarTemplates, layout: dict, session=None,
) -> tuple[list[tuple[int, Unit]], list[tuple[int, Rect]] | None]:
    """只认人:后排角色 → ``(后排命中对, 后排读的时候用的槽位表)``。

    命中对 = ``(排内 1 基槽号, Unit)``(Unit 无槽位信息位,位置随读链槽位对承载,状态容器写端经
    ``cw_game_state.deployed_view_of_hits`` 合一落视图);空槽、认不出 → 不进命中列表(宁缺勿造)。
    纯计算:没有文字识别、不写日志和证据、不看帧标记,可以放进工作线程。认完以后的处理
    (后排格数没建档时留证、系统单位布局自检)在 :func:`after_deployed_row_read`,只回主线程跑。

    :param layout: :func:`cw_back_layout.resolve_back_slots` 的返回,由调用方认完前排、在主线程
        算好传进来(这里不调它——它带文字识别、会留证、会写状态,不能进工作线程)。后排读不读、
        按哪个档位读全看它:单帧未知(``unknown`` 真、``frozen`` 假)→ 后排命中恒空表、槽位表
        为 None;冻结(连续未知达到上限)→ 退 6 格基线继续认(读面可重读可纠正,下一帧覆盖;写类
        冻结在消费面 cw_op_deploy 侧);已知 → 按档位前缀取槽位表,画面档缺档退 6 格基线。
    :param session: 局会话。传了认角色走三层漏斗(:func:`identify_slots_tiered`),不传走全库。
    :return: ``(后排命中对, 后排槽位表)``;槽位表为 None = 后排没读。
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
        return [], None   # 单帧未知:跳过后排身份读(宁缺勿造,同 paddle None 对齐跳过先例)
    if session is None:
        back = identify_slots(screen, templates, back_slots, 'back',
                              min_inliers=_DEPLOYED_MIN_INLIERS,
                              live_only=_DEPLOYED_LIVE_ONLY,
                              center_gate=_DEPLOYED_CENTER_GATE)
    else:
        back = identify_slots_tiered(session, screen, templates, back_slots, 'back',
                                     min_inliers=_DEPLOYED_MIN_INLIERS,
                                     live_only=_DEPLOYED_LIVE_ONLY,
                                     center_gate=_DEPLOYED_CENTER_GATE)
    return back, back_slots


def identify_deployed_row(
    ctx: SrContext, screen: MatLike, templates: AvatarTemplates, session=None,
) -> tuple[list[tuple[int, Unit]], list[tuple[int, Unit]], list[tuple[int, Rect]] | None, dict]:
    """认前排 → 算后排格数 → 认后排,连着做 → ``(前排命中对, 后排命中对, 后排槽位表, 选档结果)``。

    给不能自己分步的调用方用(对局采集器经 :func:`read_deployed_rows`);备战识别入口
    自己分步调这三步(入口的并行段要把认前排、算后排格数放在主线程、认后排放进工作线程)。
    **只能在主线程调**:中间那步算后排格数带文字识别、会留证、会写状态。

    算后排格数时带上「多一格」的两个信号(见 :mod:`cw_back_layout` 模块 docstring「召唤物占格」):
    丹恒·饮月在后排召唤的腾荒占一格、不进团队规模数字,不带的话公式会少算一格、后排每格偏
    半张卡。角色信号(:func:`cw_back_layout.front_summon_extra`,从认前排的结果算)在这里算好
    传进去;画面信号(画面上多出的那一格在不在)由 :func:`cw_back_layout.resolve_back_slots`
    自己看。等级走 :func:`cw_back_layout.resolve_back_slots` 内部的会话等级链,可信位走
    :func:`_level_trusted`。选档结果作为第四项返回——外层的 :func:`after_deployed_row_read`
    要拿它判档、留证。认完以后的处理不在这里做。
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
    """认完前排、后排角色以后的处理,只回主线程跑(两段都会留证):

    - 后排格数没建档时留证(带去重截图,不停机;依据见下方块注释);
    - 系统单位恒最右布局自检(:func:`check_system_unit_layout`)。

    :param layout: 认后排时用的那一份后排格数解析结果(:func:`cw_back_layout.resolve_back_slots` 的返回)。
    :param back: 后排命中对(只消费 char_id)。
    :param back_slots: 后排读的时候用的槽位表;None = 单帧布局未知、后排没读,这时两段都不做。
    :param source: 留证里记的来源名。
    """
    if back_slots is None:
        return
    # 布局保留证据采集钩子(降级:原停机钩子废弃;
    # 佩佩局 7 格坐标档已建档 → 钩子对 7 静默,只对未来**未建档**
    # 新档位(diff≥3 域外/CV 新观察)保留证据):
    # 触发 = 对账原始格数 n_raw 未建档(∉ _LAYOUT_PREFIX)→ **obs_conflict 保留证据
    # + 去重截图,不停机**。
    # 降级依据(run 27 停机事故实证):货币战争备战阶段是**实时倒计时**,
    # 战斗自动开打——停 bot ≠ 停游戏,run 27 hook 停机后画面自行推进到
    # 首领战败结算(14:09 停 → 14:16 结算,截图 20260826_141613),「停机
    # 保画面待采集」对实时制游戏是虚假承诺;误停代价(烧一局 + 实机状态
    # 不可控)>> 采集收益。7 格坐标经 MCP 交互已实测确认采集完成
    # (后排7槽-1..7 upsert + _LAYOUT_PREFIX 登记),本钩子自然静默。
    # 帧态门(is_prep_like_frame)覆盖**保留证据**触发(过渡/动画帧不保留证据,
    # 判定素材 = 本函数入参 screen = 当前处理帧,非缓存——run 27 复盘:
    # 触发帧确为备战态,门本身有效,失效的是「停机能保画面」的假设)。
    # 帧态门 + obs_conflict 自带 300s 节流;升级路径 = 框架原生 PAUSE
    # (方案 C,未暴露;真需要现场采集时人工经 MCP 驱动)。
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
    """舞台已上阵角色(前排 4 + 后排 N)→ (前排命中对,后排命中对):认一遍 + 认完以后的处理。

    顺序 = :func:`identify_deployed_row`(认前排 → 算后排格数 → 认后排),然后
    :func:`after_deployed_row_read`(后排格数没建档时留证、系统单位布局自检)。
    **只能在主线程调**(中间算后排格数带文字识别、会留证、会写状态)。

    空槽 / 未识别 → 不进该排命中列表(双行全空 = 失读,调用方走 carried,
    宁缺勿造)。排归属 = 本函数行参直接承载。
    用途:对局采集器的结构化提取、离线重建 / 漂移恢复(**不进 read_game_state**;见模块 docstring)。
    布局选档 = cap 差公式(含「多一格」的两个信号)+ CV 双通道;等级走会话等级链,
    可信位取状态容器 level 的来源(``_level_trusted``,推算来的帧公式通道弃权)。
    **布局未知态**:单帧未知 → 只返前排(跳过后排读,后排命中恒空表);冻结帧(连续 3 未知)
    → 读类退 6 档基线继续读;每帧 JSONL 保留证据在选档那一步。
    """
    front, back, back_slots, layout = identify_deployed_row(ctx, screen, templates)
    after_deployed_row_read(ctx, screen, templates, layout, back, back_slots)
    return front, back


# 系统单位布局自检:实测 x 与所选档右格中心的容差(px;用户口述模型:
# 系统单位恒最右,差 >40 = 选错档)。40 < 半格宽 71,一个格位错(142)必超。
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
    """系统单位恒最右布局自检(常设判别器)。

    模型(用户口述权威):狸猫(狸小虎/狸小龙)/佩佩类系统召唤单位恒占布局**最右
    槽位(们)**,布局格数变 → 其 x 跟着最右格移动。判别:后排读到系统单位
    (char_id 判定 = SYSTEM_UNIT_ROSTER 注册段)时,SIFT 实测其 x,与所选档最右 k 格中心
    (k=系统单位数)交叉核对;任一差 > ``_SYSTEM_UNIT_LAYOUT_TOL_PX`` →
    ``obs_conflict('layout_mismatch_by_system_unit')``(节流 300s)。

    与空槽签名法交叉实证过(三触发帧狸猫@1329/1467 只与 8 格自洽)。纯读
    best-effort,失败不抛。姵姵外观与佩佩相同,识别走佩佩条目。恒最右假定只对
    ``SystemUnit.rightmost`` 为 True 的成员成立(奇遇伙伴不恒最右,右邻格可留空)→
    非 rightmost 成员不进本自检,防对伙伴误报布局冲突。
    ``back_hits`` = 后排命中对(``(槽号, Unit)``;只消费 char_id,槽位不覆盖)。
    """
    import time as _time

    try:
        sys_units = []
        for _s, c in (back_hits or []):
            if not c.char_id or c.char_id not in SYSTEM_UNIT_ROSTER:
                continue
            if not SYSTEM_UNITS[c.char_id].rightmost:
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
) -> list[tuple[int, Unit]]:
    """只认人:备战席 9 个槽里的角色 → ``(物理槽号, Unit)`` 命中对(纯计算,可以放进工作线程)。

    空槽、认不出、槽里放的是物品(武装箱、秘典这类,不是角色)→ 不进命中列表;物品由
    :func:`after_bench_row_read` 另认。``session`` 的语义同 :func:`identify_front_row`。
    """
    slots = _ctx_slots(ctx, '备战栏', 9)
    if session is None:
        return identify_slots(screen, templates, slots, '')
    return identify_slots_tiered(session, screen, templates, slots, '', min_inliers=10)


def after_bench_row_read(
    ctx: SrContext, screen: MatLike, hits: list[tuple[int, Unit]], session=None,
) -> BenchView | None:
    """认完备战席角色以后的处理,只回主线程跑 → :class:`BenchView` | None。

    占用却认不出的槽交给停机钩子(:func:`_summon_unknown_hook`,不静默丢弃);再把角色命中和
    占槽物品(箱 / 秘典 / 书册卡,kind 识别期细分)合成槽位视图。表长 = 活跃备战席容量
    (容量时限效果激活期随 kernel ``active_capacity_limit``,缺省 9——观察构造器容量感知,
    防 9 槽视图覆盖 logic 容量值;识别槽面仍按画面建档 9 位采,容量外命中丢弃留证)。
    **零占用 = 失读非全空**(P2-1 纪律,空集守卫驻本读链):overlay 残留 / 动画帧 /
    识别退化都会产空读 → 返 None,调用方走 carried(宁缺勿造),禁把「全槽空」当观察入记录。

    :param session: 局会话;视图容量从它对应的状态容器取(不传 = 当前局)。
    """
    _summon_unknown_hook(ctx, screen, hits)
    gs = gs_of_ctx(ctx, session)
    return _bench_view_of(hits, _bench_item_kind_by_slot(ctx, screen),
                          capacity=active_capacity_limit(gs))


def read_bench_view(ctx: SrContext, screen: MatLike, templates: AvatarTemplates) -> BenchView | None:
    """备战栏角色读链直产状态容器视图(P6)→ :class:`BenchView` | None(全库路径;
    漏斗版 = :func:`read_bench_view_tiered`)。只认人 / 认完以后的处理两半见
    :func:`identify_bench_row` / :func:`after_bench_row_read`。用途:离线重建 /
    漂移恢复 / 备战 heavy 观察。
    """
    return after_bench_row_read(ctx, screen, identify_bench_row(ctx, screen, templates))


# 模板钉名对照(观察写政策:模板钉得住名字的写名,用户裁定 2026-10-24)。
# 识别器命中即钉名:武装箱四模板分型(银灰=简易 / 金=进阶 / 彩镀钛=特权 / 红白=阿哈·简易)、
# 星徽秘典双渲染注册表、专家邀请函。品名随 kind 一并产出,消费 =
# _bench_view_of 带名构造(BenchSlot.item 身份轴)。tome = 观察专属来源,
# cw_investments.BENCH_ITEM_KINDS 不含(豁免),名字一致性由上方双渲染
# 注册表承载;supply_box 四组/bookcard 为映射表成员,import 期互检见下。
_PINNED_SUPPLY_BOX: tuple[str, str] = ('supply_box', '简易武装箱')
_PINNED_ADV_SUPPLY_BOX: tuple[str, str] = ('supply_box', '进阶武装箱')
_PINNED_PRIV_SUPPLY_BOX: tuple[str, str] = ('supply_box', '特权武装箱')
_PINNED_AHA_SUPPLY_BOX: tuple[str, str] = ('supply_box', '阿哈·简易武装箱')
_PINNED_STAR_TOME: tuple[str, str] = ('tome', '星徽秘典')
_PINNED_BOOKCARD: tuple[str, str] = ('bookcard', '专家邀请函')
_PINNED_HIRE_LETTER: tuple[str, str] = ('bookcard', '5费聘用书')


def _validate_pinned_names_match_bridge() -> None:
    """观察端钉名对照 ↔ 映射桥 import 期互检(T-39 设计 §2.7 一致性防线;
    沿 kernel _validate_* 先例):武装箱四组/邀请函/聘用书 (kind, 品名) 对照须与
    ``cw_investments.BENCH_ITEM_KINDS`` 逐位一致——两表独立维护,漂移启动
    即炸(tome 豁免不在检域)。本模块 → kernel 依赖方向已登记,无环。"""
    for _pinned in (_PINNED_SUPPLY_BOX, _PINNED_ADV_SUPPLY_BOX, _PINNED_PRIV_SUPPLY_BOX,
                    _PINNED_AHA_SUPPLY_BOX, _PINNED_BOOKCARD, _PINNED_HIRE_LETTER):
        if BENCH_ITEM_KINDS.get(_pinned[1]) != _pinned[0]:
            raise ValueError(
                f'观察端钉名对照与 BENCH_ITEM_KINDS 漂移:{_pinned!r} '
                f'(映射表值 = {BENCH_ITEM_KINDS.get(_pinned[1])!r})')


_validate_pinned_names_match_bridge()


def _bench_item_kind_by_slot(
        ctx: SrContext, screen: MatLike) -> dict[int, tuple[str, str]]:
    """备战栏占槽物品「(kind, 品名)」细分映射(识别期定 kind+item 单一源;
    P6 直产)→ ``{物理槽号: ('supply_box', '简易武装箱'|'进阶武装箱'
    |'特权武装箱'|'阿哈·简易武装箱') | ('tome', '星徽秘典')
    | ('bookcard', '专家邀请函'|'5费聘用书')}``。

    为什么读链必须自含:占位物品同样占备战席 1 槽(补给晶矿掉箱实机语义),
    漏记 = 席满帧被当成有空位,策略照幻影空位发买牌、游戏侧全部拒买且金
    不动(实机局:采晶矿奖励「开启」箱补满末槽后 3 张连发全拒)。识别面 =
    精确识别族(find_armory_boxes_typed 武装箱四模板分型 ∪ find_tomes
    星徽秘典 ∪ find_bookcards 书册卡 ∪ find_hire_letters 聘用书,与旧
    ``bench_item_slots`` 精确档同族同档);泛扫描档不入账,留召唤物停机
    钩子兜未建档变体。

    品名钉名 = 模板钉得住名字的写名(对照单一源 = 上方 _PINNED_* 常量,
    supply_box 四组/bookcard 含聘用书 import 期与 BENCH_ITEM_KINDS 互检);发放内核
    写端(live/sim 同链)写全名 = 身份权威源,本识别钉名 = 观察域覆盖面。

    [索引定义] 键 = 备战栏物理槽 1..9(1 基,与 BenchView.slots 下标+1 同系);
    取值时机 = 调用帧现读快照(与 SIFT 命中同帧,跨帧失效)。
    构造序沿用旧观察链 ``_item_kind``(黑板帧停用 阶段
    3.5):boxes → tomes 覆盖 → bookcards 覆盖 → hire_letters 覆盖(同槽
    多命中后写者胜;三识别器已互斥,后写者仅为顺序兜底)。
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
                   capacity: int = BENCH_CAPACITY_DEFAULT) -> BenchView | None:
    """SIFT 命中 + 占槽物品 (kind, 品名) → 备战席状态容器视图(观察写端值构造
    单一源,道具槽带名构造 = BenchSlot.item 身份轴)。

    - hits = ``(物理槽号, Unit)`` 命中对(Unit 无槽位信息位,位置随读链
      槽位对承载);SIFT 命中先落槽(unit,item 恒 None),占槽物品只填
      **空槽**(身份胜出——与旧 ``_merge_item_occupied_slots``「已识别
      角色位跳过」同序),槽件 = ``BenchSlot(kind, item=品名)``;
      **例外 = 聘用书槽身份胜过 SIFT**(2026-11-28):5费聘用书金色卡 SIFT
      立绘误命中假角色(实机帧 slot7 读成「不死途」,两张连发实拍),模板
      命中槽先从 hits 剔除再落槽——模板 TM ≥0.6 且三方交叉核对(见
      ``find_hire_letters``),身份置信高于 SIFT 立绘弱匹配;
    - ``capacity`` = 活跃备战席容量(缺省默认 9,缺省路径行为逐位不变;
      活跃值单一源 = kernel ``active_capacity_limit``,与容量逻辑态桥同源
      ——容量时限效果激活期直产 capacity=N 槽表,防观察按 9 槽覆盖
      logic 值刷缺陷台账);槽表按 capacity 建;
    - 槽位越界命中(> capacity)丢弃并 log 保留证据(物理槽 1..capacity 外
      = 读链漂移信号,静默丢弃 = 身份静默丢失);
    - 零占用 → None(失读非全空,见 :func:`read_bench_view`)。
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
    if all(sl.kind == 'empty' for sl in slots):
        return None
    return BenchView(slots=slots, capacity=capacity)


def _summon_unknown_hook(ctx: SrContext, screen: MatLike,
                         hits: list[tuple[int, Unit]]) -> None:
    """召唤物/物品停机钩子(偏常驻兜底,hook审计 S3):占用但全部识别路径
    不认识的备战席槽 → 停机保画面留现场建档。

    为什么读链双路径都必须挂:身份读链有旧路径(func:`read_bench_view`)
    与漏斗路径(func:`read_bench_view_tiered`,P4R4 heavy 起的生产主路径)
    两条,钩子段原本只内联在旧路径——漏斗路径「占用未识别」的槽被静默
    丢弃,跟踪席数少 1 → 席满被当有空位,策略照幻影空位发买牌、游戏全拒
    且金不动(实机局:黄泉槽整槽丢读后 2 张连发全拒
    run_20260914_210200 停机钩子 exec_fail_mismatch)。本函数即原旧路径
    内联段原样抽出,双路径共用单一源。

    离线帧(``frame_is_live()`` 为假,即 ``SrBackendContext.analyze`` 读图路径传进来的
    历史图):**只记一行日志、不停机不留证**。判定放在面板守卫之前——离线帧下后面
    每一步(面板守卫 OCR、物品槽识别、留证存图)要么白花时间要么会写盘,没有一步该跑。
    跳过日志 ``[cw-hook][summon] 离线帧`` 每帧一行(不要求先命中候选槽),是验证「钩子
    确实走到了离线早退」的取证锚点,不是噪声。停机只在实时帧发生。

    确认「槽位占用且认不出」时另记一笔停机钩子触发账
    (``cw_obs_core.note_stop_hook_fired``),记不记与停不停机无关:没有任务在跑的
    路径上(手动局的画面观察器)停机停不了任何东西,靠这本账把这一帧报成不可用。
    """
    if not frame_is_live():
        log.info('[cw-hook][summon] 离线帧:占用未识别判定跳过(不停机、不留证)')
        return
    # [触发=「占用且全部识别路径不认识」= 兜一切未知物品变体,比临时建档
    # 面宽——真删了,下个新物品变体会被当空槽乱操作,比停机贵;保留,识别
    # 覆盖新变体时自然不再触发]
    # 召唤物/特殊形态建档(用户定调):
    # 槽位占用(slot_occupied CV)真 + SIFT 认不出 = 未建档单位现身 → **停机保画面**,
    # AI 现场点该槽 → 右侧详情面板出角色名(身份 ground truth 源)+ 外观对照 → 定名建档
    # (character_avatar/<名>/raw.png 白框法裁剪 + roster 核条目)→ 处理完删 flag
    # (钩子段在识别覆盖该物品变体前保留)。
    # ⚠️ r78 新误触模式守卫:**角色详情面板开着时跳过** —— 详情面板(x1400+)盖住 bench
    # 右端(slot7-9),被遮槽 SIFT 看到的是面板 UI(已实测确认:summon_unknown__e1fb06c8 帧
    # slot9 裁出的是搜索图标,详情面板上还明晃晃写着「藿藿」本尊)→ 假「占用未识别」
    # 反复停机。详情面板 OCR 识别标志(装备推荐/出售按钮区)在场 → 本帧不判。
    # ⚠️ 防抖(r17-r31 教训):同内容哈希只停一次(cw_shot_unique 返 None = 已采过 → 不再停),
    # 防同一单位整局反复停机;哨兵文件自描述。
    try:
        from sr_od.application.currency_war.kernel.cw_obs_core import _ocr
        from sr_od.application.currency_war.kernel.cw_observe import cw_shot_unique
        # r82 守卫修正:「按钮-装备推荐」area 在「货币战争-备战-角色详情」子屏,
        # _area_rect 默认查备战屏恒 None → 旧守卫形同虚设(r82 已实测确认:停机帧上面板
        # 开着仍停机)。枚举两屏查,任一命中即面板开 → 本帧不判。
        _panel_open = False
        for _scr_name in ('货币战争-备战-角色详情', '货币战争-备战'):
            _r = _area_rect(ctx, '按钮-装备推荐', _scr_name)
            if _r is not None and _ocr(ctx, screen, _r):
                _panel_open = True
                break
        if _panel_open:
            return
        # r100j 修正(用户纠偏:商店开态**不**挤压备战席;slot1「开启」=占槽物品的
        # 开启按钮,非购买经验 UI)。撤掉昨天的商店开态静默跳过(它掩盖真问题:
        # 真召唤物在商店开时占槽也永远发现不了)。真根因 = 该占槽物品是箱/卡包的
        # **变体渲染**,find_armory_boxes/find_tomes/宽松互斥全没认出 → 漏到本钩子。
        # r100k:书册卡已建档(find_bookcards)进 _obj_slots → 本钩子不再拦它。
        # 书册卡开启语义已确认(实机:点槽 → 「专家邀请函」五选一),
        # 原确认停机钩子停用,自动处理链见 operations/cw_screen/cw_screen_expert_invite.py
        # (开卡动作发出点 = 策略器 entry ① 卡片分支 + 外循环阶段一身份行「货币战争-备战-专家邀请函」弹窗分发接入调用)。
        # 排除集单一源(部署伪槽修复):原内联段(find_* 族 ∪ 泛 TM 低阈
        # 扫描)整体迁入 bench_item_slots,本钩子消费模糊档(精确 ∪ 泛扫描,
        # 行为与原内联段等价);停机钩子其余段(面板守卫/帧态门/识别标志
        # 排除/防抖)是停机判定语义,不进该函数、留在钩子内。
        _bench_slots9 = _ctx_slots(ctx, '备战栏', 9)
        _obj_slots = bench_item_slots(ctx, screen, fuzzy=True)
        _named = {s for s, _u in (hits or [])} if hits else set()
        for _slot, _rect in _bench_slots9:
            if _slot in _named or _slot in _obj_slots:
                continue
            from sr_od.application.currency_war.obs.currency_war_cv import slot_occupied
            if slot_occupied(screen, _rect.x1 + (_rect.x2 - _rect.x1) // 2,
                             _rect.y1 + (_rect.y2 - _rect.y1) // 2):
                # 记停机钩子触发账:位置在「槽位占用且认不出」确认之后、下面三道门之前。
                # 三道门(帧态门 / 金币说明 / 按内容去重)只管 bot 停不停;画面观察器
                # 要写状态的帧里有过不了帧态门的(帧态门只认普通备战与开商店两个画面
                # 名),记在门后这些帧上账是空的——认不出的槽位已被丢弃,回执却报成可用。
                from sr_od.application.currency_war.kernel.cw_obs_core import (
                    note_stop_hook_fired,
                )
                note_stop_hook_fired(screen, 'summon_unknown')
                # r330 帧态门(同 layout/bookcard:停机只在备战类
                # 精准帧;过渡帧跳过防误采)
                from sr_od.application.currency_war.kernel.cw_obs_core import (
                    is_prep_like_frame,
                )
                if not is_prep_like_frame(ctx, screen):
                    from one_dragon.utils.log_utils import log as _lg0
                    _lg0.info('[cw-hook][summon] slot%s 占用未识别但帧非备战态'
                              '→ 跳过(过渡帧防误触)', _slot)
                    break
                # Revision 第三段(金币说明识别标志):右侧奖励/金币说明
                # overlay 是 C 类无档案 overlay(无独立 screen 档案,进不了
                # is_prep_like_frame 两段式的 UPPER_SCREENS)→ 停机前以识别标志 OCR
                # 判定补充排除:overlay 开着时盖住备战栏右端,固定 slot rect
                # 裁到 overlay 内容 → SIFT 零匹配 → 假「占用未识别」停机
                # (局69 实证)。识别标志命中 → 本帧跳过识别判定(不 flag 不停机),
                # 等下一帧 overlay 关了再判。其余 overlay(阿哈大悦等全屏类)
                # 由两段式第一段天然覆盖:全屏 UI 盖 id_mark → 备战屏不命中。
                from sr_od.application.currency_war.kernel.cw_obs_core import (
                    gold_info_overlay_open,
                )
                if gold_info_overlay_open(ctx, screen):
                    from one_dragon.utils.log_utils import log as _lg1
                    _lg1.info('[cw-hook][summon] slot%s 占用未识别但金币说明'
                              'overlay 开着 → 跳过(rev 识别标志段)', _slot)
                    break
                _shot = cw_shot_unique(screen, 'summon_unknown')
                if _shot is not None and ctx.run_context is not None:
                    from one_dragon.utils.log_utils import log as _log
                    _log.warning('[cw!][summon] 备战 slot%s 占用未识别'
                                 '(物品变体或召唤物)→ 停机留证待建档'
                                 ' shot=%s(处理流程归 guards.md;用户'
                                 ' 2026-08-20 裁决:未建档物品被当空槽/'
                                 '普通占用乱操作比停机贵)', _slot, _shot)
                    # 框架化:截图归 stop_running 参数,
                    # flag 文件停用——[stop] 日志行 + shot 即现场事实。
                    ctx.run_context.stop_running(
                        reason='hook:summon_unknown', save_screenshot=True)
                break
    except Exception:   # noqa: BLE001  采集 best-effort,绝不阻塞身份读取
        pass


# ===== SIFT 三层漏斗(session 优先匹配;P4R4 heavy 性能批) =====
#
# cProfile 实证(离线 shop_open 帧,10 槽 deployed):findHomography(RANSAC)
# 284ms(48%)+ ratio/knnMatch 239ms(40%)——center_gate 路径每槽对全库
# ~36 个候选假设全量跑 RANSAC,其中注定不命中的候选占绝大多数。漏斗 =
# 按局内先验缩搜索空间,**每层门槛不降**(min_inliers/live_only/中心门/
# 歧义比全部原样,只缩候选集):
#   L1 位置连续性:该槽上帧识别结果(棋盘角色位置连续性强先验);
#   L2 本局已见集:本局出现过的角色(小候选集,覆盖槽位换位/换人);
#   L3 全库兜底:新角色首次上场(= 旧全库路径)。
# 状态读取与写回均挂 session(``cw_idfunnel_last``/``cw_idfunnel_seen``),
# 不引入模块级全局;无 session(离线/测试)→ 直接 L3 全库,行为等价。
# 实现手法 = **传缩小后的 templates 子字典**;裁决代码零改动。
# ⚠️ 子集仲裁的固有缺陷(实机实证,run_20260914_210200
# 停机钩子 exec_fail_mismatch):歧义比在子集里失真——真身不在子集时,
# 基准线上的跨身份弱命中即可称王(黄泉卡全库 27 内点为冠军,子集里被
# 10~18 内点的忘归人/不死途弱命中顶替),毒化 last/seen 后整槽丢读 →
# 席满被当有空位,策略发幻影买牌被游戏全拒。故 L1/L2 子集命中须清
# 加严线(data:`_FUNNEL_SUBSET_MIN_INLIERS_FACTOR`),弱命中一律下探
# L3 全库仲裁兜底——子集只做「强信号快配」,不做裁决。

#: 漏斗 session 状态字段名(session 上动态挂;对象由本层独占读写)。
_FUNNEL_LAST: str = 'cw_idfunnel_last'
_FUNNEL_SEEN: str = 'cw_idfunnel_seen'

#: L1/L2 子集命中的加严倍数(子集命中门槛 = 调用方 min_inliers × 本值;
#: 基准档 10 → 20,部署排 15 → 30)。为什么存在:子集仲裁无法复现全局
#: 歧义比(缺席的高分真身不进比较),基准线上的弱命中在子集内恒称王;
#: 实测跨身份弱命中带 10~18 内点、同帧干净真身 ≥27(黄泉 27/其余槽
#: 29~61,离线交叉核对停机帧)→ 2× 线把弱命中全部压到 L3 仲裁,真身快配
#: 通路不受影响。代价:内点在 [基准线, 2× 线) 窗的真命中多付一次全库
#: 扫描(性能面,非正确性)。边界:①真身内点本帧跌破加严线时也下探 L3,
#: L3 同阈值再败则该槽丢读——单帧丢读的防线在召唤物停机钩子
#: (``_summon_unknown_hook``,占用未识别 → 停机保画面),不在本参数;
#: ②跨身份第二名内点在加严线之上时,子集仍可能误收(全局歧义比无法在
#: 子集复现,属本机制残余风险),由对账保留证据(obs_conflict)与钩子兜底。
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
            if '#' in k and k.split('#')[0] not in SYSTEM_UNIT_ROSTER}


def identify_slots_tiered(
    session,
    screen: MatLike,
    templates: AvatarTemplates,
    slots: list[tuple[int, Rect]],
    row: str,
    min_inliers: int = 10,
    live_only: bool = False,
    center_gate: bool = False,
) -> list[tuple[int, Unit]]:
    """三层漏斗识别(L1/L2 子集命中走加严线,弱命中下探 L3;见模块漏斗注释)。

    :param session: 局 session(漏斗状态挂载点);None = 直接全库(行为等价旧路径)。
    :return: 同 :func:`identify_slots`(``(slot_idx, Unit)`` 命中对);命中结果同步写回漏斗状态。
    """
    if session is None:
        return identify_slots(screen, templates, slots, row,
                              min_inliers=min_inliers, live_only=live_only,
                              center_gate=center_gate)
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
                                    variant_keys=variant_keys)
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
                                    variant_keys=variant_keys)
                if us:
                    u = us[0][1]
        # L3:全库兜底(新角色首次上场;= 旧路径原样)
        if u is None:
            us = identify_slots(screen, templates, [(slot_idx, rect)], row,
                                min_inliers=min_inliers, live_only=live_only,
                                center_gate=center_gate)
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
    """:func:`read_deployed_rows` 的带会话版(认角色走三层漏斗,其余与它相同:
    算后排格数、认完以后的处理)。**只能在主线程调**(同它)。

    主仓库里没有调用方。两条生产路径都不走它:备战识别入口带着会话分步调
    :func:`identify_front_row` / :func:`identify_back_row`;对局采集器不带会话,调
    :func:`read_deployed_rows`。它留给要「带会话、整段调」的离线脚本和测试。

    布局未知态语义与 :func:`read_deployed_rows` 同款:单帧未知只返前排(后排命中恒空);
    冻结帧读类退 6 档基线。"""
    front, back, back_slots, layout = identify_deployed_row(ctx, screen, templates, session=session)
    after_deployed_row_read(ctx, screen, templates, layout, back, back_slots)
    return front, back


def read_bench_view_tiered(session, ctx: SrContext, screen: MatLike,
                           templates: AvatarTemplates) -> BenchView | None:
    """:func:`read_bench_view` 的漏斗版(识别走三层漏斗;召唤物停机钩子
    双路径共用单一源——本路径是 heavy 生产主路径,占用未识别的槽若只静默
    丢弃,跟踪席数失真会直通策略决策,见 :func:`_summon_unknown_hook`)。
    空读语义(零占用 → None)与全库路径同款。"""
    hits = identify_bench_row(ctx, screen, templates, session=session)
    return after_bench_row_read(ctx, screen, hits, session=session)


# ===== 武装箱识别(备战栏槽位;银灰=简易 / 金=进阶 / 彩镀钛=特权 / 红白=阿哈·简易 四模板分型;模板治本) =====
# 奖励节点清关后右侧面板出「奖励球」(=晶矿,factions 晶矿条目:开启后可能获金币/角色/装备/稀有物品)。采晶矿开启:
# 内容即时入账(金币/装备),或掉箱**落备战席占 1 槽**,点它开箱 → 腾槽 + 得内容。
# 备战席满时晶矿点不动(晶矿可能给角色/箱,都要占席)→ **开箱优先于采晶矿**。
# 道具真名 = **简易武装箱**,名称权威 = 开启后 overlay 标题「简易武装箱·请选择1个」(四件简易装备四选一;
# 实机帧 .debug/currency_war/evidence/20260912_t15_t13_t18/t18_box_face_armory_choice_4equips.png)。
# 旧名「补给箱」系早期无视觉建档误定,用户已定案废弃:银灰箱只有一种,晶矿掉落与
# 投资策略(军火贸易/火药味等)所给同渲染同链,槽位识别层不分来源;占席 kind='supply_box' 为历史代号保留。
# 命中即钉名(观察写政策,用户裁定 2026-10-24):四箱异渲染(银灰/金/彩镀钛/红白),
# 银灰=简易 / 金=进阶 / 彩镀钛=特权 / 红白=阿哈·简易 四模板分型(见下)。
# 金箱(进阶武装箱)分型依据:开启 overlay 标题「进阶武装箱·请选择1个」(名称最强证据,
# 四候选行星钻地弹/生命之环/电磁弹射器/很硬的甲)+ 实拍帧箱槽金色渲染与银灰箱同构
# (2026-11-28 备战帧 slot3 + 弹窗帧实锤,模板 = 该帧箱体本体裁片)。
# 特权箱分型依据:开启 overlay 标题「特权武装箱·请选择1个」(名称最强证据,四候选全特权装备)
# + 实拍帧箱槽彩镀钛渲染与银灰箱同构(同形同徽记仅色差)。
# 箱子是固定 UI icon → 灰度 TM 足够(SIFT 无必要);分离度(实测):箱槽 1.0 vs 角色槽 ≤0.242。
# 模板 = 实机真值帧箱体本体裁片(90x80,槽内对齐偏移同构,**不含「开启」钮字**——按钮为所有
# 槽位通用 UI,入模即噪声;旧模板含钮字被同批评掉)。TM 自检:银灰源帧 1.0 / 相邻时刻帧 0.997 /
# 空槽 0.258 / 旧「补给箱」模板区域 0.955(同渲染已实测确认);特权模板同法裁片,源帧箱槽 1.0。
# ⚠️ 拖动后选中态(蓝光效环)降 TM 至 ~0.65-0.69(拖动实测;点空白取消选中 → 0.931 恢复,跨槽位稳)
# → 阈值取 0.6:覆盖选中态,噪声槽 0.242 仍有 ~2.4× 分离。bench 满判定:箱占席但非角色,read_bench_view 角色位读不到
# → 硬信号以「备战席已满」OCR 为准。
#
# 箱族分型(2026-11-28 特权帧/阿哈帧/进阶帧接入):灰度 TM 部分可分箱族——同形同徽记,
# 色差灰度可见但弱(银灰模板×特权箱槽 0.883/特权模板×银灰箱槽 0.885/银灰模板×阿哈箱槽
# 0.775/特权模板×阿哈箱槽 0.685/银灰模板×进阶箱槽 0.929/进阶模板×银灰箱槽 0.947,
# 互撞皆过 0.6 阈)→ 同槽多模板交叉核对高分者赢(星徽秘典双模板先例)。
# 实测(离线 1920x1080 帧,槽内四模板全矩阵,箱槽行):
# 金帧槽3 银灰 0.929/特权 0.876/阿哈 0.723/进阶 1.000;银灰帧槽3 银灰 0.986/特权 0.885/
# 阿哈 0.786/进阶 0.947;特权帧槽8 银灰 0.883/特权 1.000/阿哈 0.686/进阶 0.879;
# 阿哈帧槽9 银灰 0.775/特权 0.685/阿哈 1.000/进阶 0.728;噪声槽(角色/空槽)四模板 ≤0.505;
# 赢面余量 ~0.039-0.225(金帧/银灰帧对银灰模板的赢面最薄 0.071/0.039,同形同徽记灰度
# 互撞结构性偏高,高分者赢仍稳分)。历史误命中三例同模式:银灰单模板期特权箱槽被 0.883
# 钉名简易武装箱(分型修复);银灰单模板期阿哈箱槽被 0.775 钉名简易武装箱(阿哈扩族修复);
# 银灰单模板期进阶箱槽被 0.929 钉名简易武装箱(进阶扩族修复)。
# 阿哈·简易武装箱(4.7 阿哈装备族)分型依据:开启 overlay 标题「阿哈·简易武装箱·请选择1个」
# (名称最强证据,四候选幸运星/量产型装甲/以太钻头/光能电池全带阿哈面具角标)+
# 实拍帧箱槽红白渲染与银灰箱同构。官方平面道具图标缺位、无独立图标,与惊喜盒同口径,
# 模板取实机裁片。钉名用「·」(overlay 实读);BWIKI 文本管道条目为「阿哈•」(bullet),
# 两字符轴现状不 join(发放源零建模),见 kernel BENCH_ITEM_KINDS 同款注释。
# 选中态只实测过银灰模板自降;金帧弹窗压屏下箱槽四模板分值与备战帧逐位一致(暗化不影响);
# 特权/阿哈/进阶箱选中态无样本,若光效把多模板分压进 0.6 阈下 → 该槽落召唤物停机钩子
# (响亮非静默),不静默漏读。
_SUPPLY_BOX_TM_THR: float = 0.6
_armory_box_gray: MatLike | None = None
_armory_box_loaded: bool = False
_priv_box_gray: MatLike | None = None
_priv_box_loaded: bool = False
_aha_box_gray: MatLike | None = None
_aha_box_loaded: bool = False
_adv_box_gray: MatLike | None = None
_adv_box_loaded: bool = False
# 星徽秘典(M45 建档,用户指导):投资策略「秘密典籍」所给道具,
# 占备战席 1 槽;点两次(选中→开启)→ 星徽四选一(CwScreenBookcard 接管)。
# 名称权威 = 开启后 overlay(星徽四选一弹窗);真名「星徽秘典」,旧称「秘密典籍/典籍」系以策略卡代称,已正名。
# 双渲染注册表(同链不同外观,TM 互斥 0.125,槽位层都须认出):
# - 星徽秘典_金.png = 金色票券卡(票面星纹),源帧 sr-od-test/screens/货币战争-备战/shop_closed_lowhp.webp slot7 内窗;
# - 星徽秘典_红.png = 红金封面星徽书,源帧 = 实机备战画面备战席第 3 格的裁片(用户已定案星徽秘典;
#   曾被早期建档误标「简易武装箱」,看图更正——简易武装箱实为银灰箱,见上节)。
# 模板均为箱体/书体本体裁片,无「开启」钮字;尺寸 < 全部槽裁片(最小 111x131),防 shape 守卫判盲。
# 互斥判定:秘典命中需秘典分 > 箱分(同槽多模板交叉核对,防箱被认成秘典)。
_star_tome_grays: list[MatLike] | None = None
_star_tome_loaded: bool = False
# 专家邀请函(r100k 建档;正名+重裁):青蓝卡片+白色书册 icon,
# 占备战席 1 槽。真名 = **专家邀请函**,名称权威 = 开启后 overlay 标题「专家邀请函·请选择1个
# 专家顾问,该角色在选择后同步加入商店」(sr-od-test/screens/货币战争-备战-专家邀请函/弹窗.webp;
# 官方效果文本旁证:「专家研讨会:获得1个【专家邀请函】和1个【简易武装箱】」);旧称「书册卡」
# 系外观绰号,代码代号(find_bookcards/kind='bookcard')保留。点槽 → 邀请函五选一,选后专家
# 入商店;处理链 = cw_screen_expert_invite.py。模板重裁 = 旧真值内窗去底部「开启」
# 钮字(86x97;钮字为占槽道具通用 UI,入模即噪声)。TM 自检:源内窗 1.0 / shop 帧全槽最高
# 0.656(金票券槽,阈值 0.75 下余量 0.094)/ t18 帧全槽 ≤0.486。原「书册卡_未知」名废。
_bookcard_gray: MatLike | None = None
_bookcard_loaded: bool = False
_BOOKCARD_TM_THR: float = 0.75   # 自身帧 0.975+,留选中态余量;vs 秘典 0.505 分离充足

# 5费聘用书(2026-11-28 建档;费用档确证证据链 = 开启 overlay 标题「5费聘用书·
# 请选择1个」(名称最强证据,四候选卡芙卡/白厄·试用/丹恒•饮月/帕姆王) + 槽内裁片
# ↔ 官方图标全 108 张多尺度交叉核对金色变体唯一命中(三窗口 0.679/0.739/0.602 全部
# 第一,领先族内次优 ≥0.18))。金色文件卡,占备战席 1 槽;点「开启」即消耗弹必选
# 弹窗(不能关,与武装箱/秘典的两拍契约不同,与邀请函「点开即离席」同族)。
# 模板 = 实拍帧卡片本体裁片(88x88,不含底部「开启」钮字——钮字为占槽道具通用
# UI,入模即噪声;裁片规格镜像箱族/邀请函先例)。TM 自检:源帧槽内 1.000 /
# 同槽另帧 0.976(星光特效渲染差)/ 弹窗压屏暗化帧 0.976(暗化不压分,箱族同款
# 实测);真值命中最低 0.946(双聘用书帧 slot1),噪声槽(角色/空槽/箱)全帧全槽
# ≤0.553。阈值取 0.6(与箱族同值,覆盖选中态压分——聘用书选中态无样本,压进阈下
# = 落召唤物停机钩子响亮非静默,箱族同款处置)。
# ⚠️ 灰度色盲互撞:秘典_金模板(青蓝卡)对本聘用书槽灰度 TM 0.925、本模板对
# shop_closed_lowhp 帧金聘用书槽 0.946/0.967——「槽内物品卡」同构图家族灰度互撞
# 结构性偏高(箱族分型同款教训),find_hire_letters / find_tomes / find_bookcards
# 三方同槽交叉核对高分者赢(见各函数 docstring)。1-4 费聘用书(银灰/绿/蓝/紫
# 变体)无实机帧,模板与钉名待实机扩族。
_hire_letter_gray: MatLike | None = None
_hire_letter_loaded: bool = False
_HIRE_LETTER_TM_THR: float = 0.6


def _get_hire_letter_gray() -> MatLike | None:
    """加载 5费聘用书模板灰度图(2026-11-28 建档;
    ``assets/template/cw_supply/5费聘用书.png`` 缺 → None)。

    模板 = 实拍帧(2026-11-28 备战帧 slot7,弹窗压屏态)卡片本体裁片(88x88,
    槽内对齐偏移与箱族模板同构,无「开启」钮字)。⚠️ 换模板文件需重启 server
    (module 级缓存;与节点模板/yml 同型坑)。
    """
    global _hire_letter_gray, _hire_letter_loaded
    if not _hire_letter_loaded:
        _hire_letter_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '5费聘用书.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _hire_letter_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _hire_letter_gray

# shape 守卫观测器:槽裁片小于模板尺寸时 matchTemplate 无法进行,守卫跳过该槽。
# 历史:113x134 整槽尺寸模板在 111x131 的小槽上被守卫静默跳过 = 该槽对此物品判盲
# (证据链与修复=模板收进槽内,见 assets/template/cw_supply/ 模板尺寸约定)。
# 这里只做记数+日志(可见性),不改跳过语义——静默跳过曾让漏检无从排查。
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
    """加载专家邀请函模板灰度图(r100k;``assets/template/cw_supply/专家邀请函.png``)。

    模板 = 旧真值内窗(停机帧 slot1)裁去底部「开启」钮字后的卡片本体(86x97,
    < 全部槽裁片,防 shape 守卫判盲;渲染同源)。无实机重放帧,阈值 0.75 的自身
    命中维持建档时实测(0.975+)背书。
    """
    global _bookcard_gray, _bookcard_loaded
    if not _bookcard_loaded:
        _bookcard_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '专家邀请函.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _bookcard_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _bookcard_gray


def find_bookcards(screen: MatLike, slots: list[tuple[int, Rect]]) -> list[tuple[int, Point]]:
    """纯 CV 核心:槽位内 TM 匹配专家邀请函(旧称书册卡,r100k 建档)→ ``[(slot_idx, center)]``。

    自身帧 0.975+,阈值 0.75(选中态余量);秘典/箱互撞 ≤0.505 不需互斥。
    聘用书互斥(2026-11-28 接入):邀请函模板对 5费聘用书槽实测 0.657-0.679
    (阈下 0.07 余量薄,选中态光效可抬分过阈),命中需邀请函分 > 聘用书分
    (同槽交叉核对,箱族/秘典互斥同构;真邀请函槽上聘用书模板分无样本,
    交叉核对只收窄不放宽,零误伤面)。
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
    """纯 CV 核心:槽位内 TM 匹配 5费聘用书(2026-11-28 建档)→ ``[(slot_idx, center)]``。

    ``slot_idx``/center 坐标系同 :func:`find_tomes`(备战栏物理槽 1 基 + 槽
    rect 几何中心)。命中三重核对(灰度色盲互撞防线,同槽交叉核对高分者赢,
    箱族分型先例):①聘用书分 ≥ 0.6;②聘用书分 > 秘典双模板最高分
    (秘典_金模板对本聘用书槽 0.925,不互斥即双向误命中);③聘用书分 >
    邀请函分(邀请函模板对本槽 0.657-0.679)。真值分离:命中最低 0.946
    (双聘用书帧 slot1)vs 噪声槽全帧全槽 ≤0.553。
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
    """加载进阶武装箱模板灰度图(模块级缓存;
    ``assets/template/cw_supply/进阶武装箱.png`` 缺 → None)。

    模板 = 进阶箱实拍帧(2026-11-28 备战帧 slot3)箱体本体裁片(90x80,槽内
    对齐偏移与银灰/特权模板同构,无「开启」钮字),裁片规格与加载方式均镜像
    银灰箱(分型档案见区块注释「箱族分型」节)。
    """
    global _adv_box_gray, _adv_box_loaded
    if not _adv_box_loaded:
        _adv_box_loaded = True
        p = get_project_root() / 'assets' / 'template' / 'cw_supply' / '进阶武装箱.png'
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _adv_box_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _adv_box_gray


def _get_aha_box_gray() -> MatLike | None:
    """加载阿哈·简易武装箱模板灰度图(模块级缓存;
    ``assets/template/cw_supply/阿哈·简易武装箱.png`` 缺 → None)。

    模板 = 阿哈箱实拍帧箱体本体裁片(90x80,槽内对齐偏移与银灰/特权模板同构,
    无「开启」钮字),裁片规格与加载方式均镜像银灰箱(分型档案见区块注释
    「箱族分型」节;官方平面图标缺位故取实机裁片)。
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
    """纯 CV 核心:槽位 rect 列表内 TM 匹配武装箱(**四模板分型**)→
    ``[(slot_idx, 槽 center, item 名)]``。

    ``slot_idx`` = 备战栏物理槽位 1 基(调用方 slots 元素原样透传,
    ``_ctx_slots`` ``range(1, count+1)`` 产,缺失档跳过不压缩——与
    ``row_area_centers`` 的按序压缩不同构);center = 槽 rect 几何中心;
    item 名 ∈ ``'简易武装箱' | '进阶武装箱' | '特权武装箱' | '阿哈·简易武装箱'``
    (品名权威 = 各自开启 overlay 标题,分型判定见区块注释「箱族分型」节:
    同槽多模板交叉核对高分者赢,家族命中阈 = :data:`_SUPPLY_BOX_TM_THR`)。
    进阶/阿哈/特权模板缺文件 → 退少模板行为(命中钉名剩余变体,回归底线:
    缺进阶模板时进阶箱槽会被银灰模板以 ~0.929 过阈钉名简易武装箱——已知
    误命中形态,模板在库即治本)。常态赢面余量 ~0.039-0.225(金帧/银灰帧
    对银灰模板最薄),分差 <0.03 的近平局记日志
    (选中态光效/新渲染致多模板难分的异常信号,同 :func:`find_tomes` 手法)。
    可离线硬编码 rect 测(同 ``identify_slots`` 分层约定)。
    """
    tm_silver = _get_armory_box_gray()
    tm_adv = _get_adv_box_gray()
    tm_priv = _get_priv_box_gray()
    tm_aha = _get_aha_box_gray()
    if tm_silver is None:
        return []
    # screen 是 RGB(screencapper BGRA2RGB,D-52 先例):须 RGB2GRAY 与模板加载器
    # (imdecode→BGR→BGR2GRAY 真灰度)同语义;旧 BGR2GRAY 混口径两侧权重不对称,
    # 银灰/彩镀钛/红白箱色不极端未翻车,金箱(高R低B)失配放大致进阶 0.9104 被
    # 银灰 0.9153 反超误钉名,翻车实证后三处统一真灰度。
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

    ``slot_idx`` = 备战栏物理槽位 1 基(``_ctx_slots`` ``range(1, count+1)``
    产,缺失档跳过不压缩——与 ``row_area_centers`` 的按序压缩不同构);
    center = 槽 rect 几何中心(历史表述「开启 center」已勘误——点开箱
    动作的点击坐标恒走建档「武装箱开启位-N」直查,非本读数);
    item 名分型语义见 :func:`find_armory_boxes_typed`。"""
    return find_armory_boxes_typed(screen, _ctx_slots(ctx, '备战栏', 9))


def find_tomes(screen: MatLike, slots: list[tuple[int, Rect]]) -> list[tuple[int, Point]]:
    """纯 CV 核心:槽位 rect 内 TM 匹配星徽秘典(双渲染取最高分)→ ``[(slot_idx, 槽 center)]``(点开启用)。

    ``slot_idx`` = 备战栏物理槽位 1 基(调用方 slots 元素原样透传,
    ``_ctx_slots`` ``range(1, count+1)`` 产,缺失档跳过不压缩——与
    ``row_area_centers`` 的按序压缩不同构);center = 槽 rect 几何中心。
    与 ``find_armory_boxes`` 同法,外加**互斥判定**(r11 修,M55 P2 活锁根因):秘典命中需
    同时 ①秘典 TM ≥ 0.6 且 ②秘典分 > 箱族分(同槽交叉核对;箱族 = 武装箱四模板
    取最高,特权箱接入后互斥面同步扩族,防箱被认成秘典的保证对双箱变体都完整)
    且 ③秘典分 > 聘用书分(2026-11-28 接入:秘典_金模板对 5费聘用书槽灰度
    TM 0.925 过阈,金色聘用书三帧实证误命中——灰度色盲互撞,同槽交叉核对拦)。
    实测误检帧(武装箱槽):秘典 0.558/箱 0.926 —— 旧版 0.558<0.6 本就该拦,但光照/选中态
    可抬分,双条件保证箱永远不被认成秘典(0.926>0.558 互斥性强)。秘典点两次(选中→开启)
    → 星徽四选一弹窗(CwScreenBookcard 接管选卡)。双渲染注册表见区块注释(金票券/红星书)。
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
            # r15 review 保留证据(选中态真秘典余量薄 0.06-0.14):拒绝时记双分数——若真秘典被
            # 选中态光效不对称抬升箱分误拒(delta<0.15 时),日志可见即可闭环(margin/取消选中复读)。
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


# ===== [幻影机制已证伪标记] 「试用角色揭示卡」=====
# 历史定性更正(用户已定案):备战栏偶现的发光金卡 = **动画帧**(合成/
# 到账类瞬态特效),不是可点道具。旧判定曾据单帧把它建模成「试用角色揭示卡」
# (find_trial_reveal_cards 双通道检测 + 模板 + 试用揭示动作),整链已撤销删除,
# 模板 png 同批删除;禁再以任何形态复活。备战栏发光帧的正确处置 = 等
# 动画播完的下一帧自然可读;若动画帧再次触发 summon 停机钩子,按现场截图
# 人工确认后直接续跑,复现频次足以采样时再按「复现新形态再扩签名」纪律
# 给 is_merge_effect_frame 补 bench 带签名(现签名只覆盖前排带,勿单帧草标)。

# ===== 占槽物品排除集·单一源(部署伪槽修复)=====
# 双源缺口(方案 .debug/temp/currency_war/deploy_pseudo_slot/方案.md §0):
# 已知物品(find_* 族)的排除集此前只内联在 read_bench_view 前身的 summon 停机
# 钩子里,部署扫描(cw_op_deploy bench_occ 纯像素占用)完全没消费 → 物件槽
# 被装配成 char_id='' 伪槽进部署计划 → 游戏「无法移动该目标至场上」白耗
# (局34 实证)。抽本函数后钩子与部署共用同一份名单,禁再各写一份。


def bench_item_slots(ctx: SrContext, screen: MatLike, *, fuzzy: bool) -> set[int]:
    """备战栏占槽物品槽位集(单一源,双置信档)→ **1-based** 槽号集合。

    **坐标系与取值时机(注释规范硬门)**:返回值 = 备战栏物理槽号(1 基,
    与 :class:`BenchView` slots 下标+1 同系);消费方转 0-based 须显式 −1
    (部署面 ``bench_occ`` 为 0-based,勿混)。取值时机 = 生成期现读快照
    (调用方持帧自洽,跨帧失效)。

    **双置信档**(方案 A1:两处消费的置信要求不同,禁止一个全集合两处共用):
    - 精确档(``fuzzy=False``)= find_armory_boxes(武装箱四模板)
      ∪ find_tomes(星徽秘典)∪ find_bookcards(书册卡)
      ∪ find_hire_letters(5费聘用书)。部署面**只许**
      消费本档:泛扫描是模糊判据,真角色
      立绘在极端帧可能弱匹配过阈 → 部署面误排真角色 = 战力真空(贵方向,
      r60 同型),比伪槽白拖更贵。
    - 模糊档(``fuzzy=True``)= 精确档 ∪ 泛 TM 低阈扫描(0.45 阈,箱/典籍
      互斥交叉核对)。仅 summon 停机钩子消费:best-effort 包在 try/except,误排
      最多少停机一次(下帧重判,便宜方向)。

    :param fuzzy: True = 精确 ∪ 泛扫描(钩子档);False = 仅精确识别族(部署档)。
    """
    slots9 = _ctx_slots(ctx, '备战栏', 9)
    out: set[int] = {i for i, _p in find_armory_boxes(screen, slots9)}
    out |= {i for i, _p in find_tomes(screen, slots9)}
    out |= {i for i, _p in find_bookcards(screen, slots9)}
    out |= {i for i, _p in find_hire_letters(screen, slots9)}
    if fuzzy:
        # 泛 TM 低阈扫描(原 read_bench_view 前身内联段逐行搬移,判定零变化):
        # 兜已知形态全部漏认的低分渲染物品变体(r100j:卡包变体 TM 0.54 漏检型)。
        # 模板集随武装箱模板分型扩族(四渲染都是已知箱形态)。
        _item_tms = [t for t in (_get_armory_box_gray(), _get_adv_box_gray(),
                                 _get_priv_box_gray(), _get_aha_box_gray())
                     if t is not None]
        _tm_gs = _get_star_tome_grays()
        if _item_tms:
            _gray_full = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)
            for _i, _rect in slots9:
                if _i in out:
                    continue
                _c = _gray_full[_rect.y1:_rect.y2, _rect.x1:_rect.x2]
                _gs = 0.0
                for _it in _item_tms:
                    if _c.shape[0] < _it.shape[0] or _c.shape[1] < _it.shape[1]:
                        continue
                    _gs = max(_gs, cv2.minMaxLoc(
                        cv2.matchTemplate(_c, _it, cv2.TM_CCOEFF_NORMED))[1])
                if _gs <= 0.45:
                    continue
                _ts = 0.0
                for _t in _tm_gs:
                    if _c.shape[0] >= _t.shape[0] and _c.shape[1] >= _t.shape[1]:
                        _ts = max(_ts, cv2.minMaxLoc(
                            cv2.matchTemplate(_c, _t, cv2.TM_CCOEFF_NORMED))[1])
                if _gs >= _ts:
                    out.add(_i)   # 箱/卡包/武装箱类物件(低分渲染),排除
    return out


# ===== 晶矿识别(奖励节点清关后 区域-奖励 面板;live 建档) =====
# 球 = 晶矿(factions 球条目:开启后可能获金币/角色/装备/稀有物品)。通关奖励节点后备战右侧
# 面板出现晶矿形奖励(实测 1-8 清关:1 大金晶矿[r~44] + 5 蓝晶矿[r~32] + 2 灰晶矿[r~18])。采晶矿即开启:
# 金币/装备即时入账;角色/简易武装箱落备战席占槽;**备战席满时晶矿点不动**(先开箱腾位再采晶矿)。
#
# 检测 = 多尺度模板匹配(弃 HoughCircles+纹理门 的几何+启发式管线)。动机:
# - Hough+门的参数按 v4.4 晶矿纹理标定,球面样式/尺寸带随后续版本放宽(r 17~52)
#   后,几何带与启发式门存在误杀风险;
# - Hough 对半透明/重叠球不稳,实帧幻检实证:邀请函 overlay 帧检出 2 圆(其一 r47
#   大圆落卡面上,点击零消失 = 同签名死循环风险)、列表遮挡帧误检 7 圆——模板匹配
#   在两帧均 0 检出(检测即免疫,无需事后门)。
#
# 为什么不用官方平面图标做模板:晶矿在实机是 3D 渲染风 UI,官方四色球图标与实机
# 渲染球做多尺度 matchTemplate 峰值仅 0.40~0.49(远低于真球),像素级不可用
# → 模板采用框架标准圆形模板(``assets/template/cw_reward_ore/{gold,blue,gray}/``,
# 含 ``raw.png`` + 圆形 ``mask.png`` + ``config.yml``,由 ``TemplateLoader`` 加载)。
#
# 管线:金/蓝/灰 3 个标准圆形模板在 0.5x 降采样下按标定直径档带圆形 mask 做
# ``TM_CCOEFF_NORMED`` 滑扫(``np.isfinite`` 防平坦区除零 inf)→ 响应图 3x3 局部极大
# → 跨模板合并 NMS(分数优先,中心距 > max(14, d/2) 才双保留)→ 原图圆心 HSV 颜色分类。
# 单帧耗时 ~82ms(彩色三通道 + 圆形掩码,预缩放模板与掩码随加载缓存)。
# 游戏内晶矿仅金/蓝/灰三种,同色球在面板上的直径差异来自 3D 透视(蓝球约 56~72px)。
#
# 标定(全量 71 张备战存档图,sr-od-test/screens/货币战争-备战/):
# - 34 张正例帧顶层晶矿全命中(含 reward_spheres_8 全 8 颗、reward_spheres_15 顶层 13 颗、
#   shop_closed_lowhp 20 颗、干净双蓝/灰与双金帧),真球匹配分 ≥0.682;
# - 37 张负例帧全部零误报(非开商店负例最高响应 0.645,开商店帧最高 0.657);
# - 堆叠约定:互相叠压时仅要求识别顶层晶矿,拾取顶层后下层晶矿露出,下一帧重读继续拾取。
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
# POS_TOL 公开化(无下划线):kernel 侧晶矿身份容差配对
# (kernel/cw_ore_channel.py)函数体内 lazy import 引用同一常量——配对门
# 必须与观察链两帧持存门同值同源(禁复制数值,双源漂移 = 身份判定与
# 防幻检判定用两把尺);R_TOL 仅观察链自用,保持私有。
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
    """通过框架 ``TemplateLoader`` 加载晶矿标准圆形模板并预缩放缓存(RGB + 3 通道圆形 mask)。

    模板目录 ``assets/template/cw_reward_ore/{gold,blue,gray}/``(``raw.png`` + ``mask.png`` +
    ``config.yml``,来源与标定见该目录 README.md)。缺模板目录时跳过该档位(全缺 → 空表)。
    ⚠️ 换模板文件需重启 server(module 级缓存)。
    ``template_loader`` = 调用方传入的读取器,须是框架 ``TemplateLoader``(有
    ``get_template(sub_dir, template_id)``);``None`` = 自建。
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

    中心距容差随直径缩放:同一球被多模板/多尺度命中时各响应中心重合,
    而相邻两颗真球的最小圆心间距由面板布局保证 ≥ 球半径量级 —— 布局
    实证:全 fixture 最紧真球对圆心距 38px(d36 检出 → tol 18,余量 20px)。"""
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

    依据:真晶矿在面板停留期间逐帧稳定(位置/半径仅检测抖动级浮动);
    瞬态特效/动画帧的偶发假圆下一帧即消失。``prev=None``(首帧/无历史)
    → 原样返回(宁缺勿造的反向:首帧采信由纹理门 + 点击后零消失检测兜底,
    不因缺历史而漏晶矿)。"""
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
    """纯 CV 核心:奖励面板内带圆形掩码的多尺度模板匹配检晶矿 → ``[(颜色, center, radius)]``。

    颜色 = 'gold' | 'blue' | 'gray'(原图圆心 HSV 分类;gold=高价值晶矿)。radius 可辅助优先级
    (金晶矿大)。可离线硬编码 rect 测(同 ``find_armory_boxes`` 分层约定)。

    检测口径与标定见常量块注释;模板清单见 ``_get_ore_tmpls``。区域缺档时上层
    ``read_ore_sights`` 落空读数,本函数不假设 rect 有效性(空裁片 → 空表)。"""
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
    """奖励面板晶矿(screen_info「区域-奖励」)→ ``[(颜色, center, radius)]``(采晶矿 op 用)。

    ``prev`` = 上一帧原始读数(两帧持存交叉验证;None = 首帧单帧采信,
    语义见 ``filter_persistent_ores``)。另:会话幻晶矿黑名单
    (会话属性 ``ore_phantom_points``,当前零写端恒空)在此读侧过滤 ——
    黑名单坐标不再进返回值,采晶矿环由此获得「放弃该目标」的出口。"""
    rect = _area_rect(ctx, '区域-奖励')
    if rect is None:
        # 区域缺档(建档漂移/档案损坏)→ 空读数:reader 既有 no-read 语义
        # (不抛不猜,采晶矿环自然无目标),禁回退硬编码 rect 对陈旧区域
        # 做检测(坐标单一真相源)。
        return []
    # 读取器取 ctx.template_loader(框架 TemplateLoader,才有 get_template);ctx.tm 是
    # TemplateMatcher,只做匹配、不读模板。上下文对象没有这个属性时传 None =
    # 函数内自建读取器(离线硬编码 rect 的测试用最小上下文对象)。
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


# ===== 惊喜盒板件观察(战利品区 ⏳N 读数;纯旁路证据观察域,字段登记 =
# cw_game_state giftbox_sight 字段注释)=====
# 战利品区浮动板件(红盒金边+深蓝缎带+中央金徽+盒身白花,左下「⏳N」金色
# 沙漏徽章),与晶矿球同区(screen_info「区域-奖励」)。检测两段式:段1 盒体
# 模板区域匹配(浮动件不定位,禁固定位坐标)→ 段2 命中位 + 徽章相对偏移
# OCR 数字。模板 = 实机裁片 webp(惊喜盒无官方平面图标,实机为 3D 渲染风
# UI,识别模板必须取实机;考察报告 .debug/temp/cw_consumable_icons_report.md
# :123),源帧 sr-od-test/screens/货币战争-备战/reward_giftbox_phantom.webp
# (⏳12 唯一取证帧),裁盒体上部 129x86 @源帧 (1358,140)——**避开徽章数字
# 区**(⏳12→⏳9 位数变化,含数字模板跨读数结构性必败)与盒外围虚线框
# (浮动选中框恒定性未取证,入模即噪声)。裁片顶贴「区域-奖励」rect 顶:
# 盒体上浮超过源帧相位时模板顶行被搜索区裁掉、分值骤降(实测上浮 2px
# 0.59 / 3px 0.50)→ 该相位漏检 = 丢校准样本(不上报形态,设计披露 1 接受);
# 下沉/原位恒 1.0。TM 自检:源帧 1.0;球帧×3/空面板/部署帧/商店帧/补给帧
# 等 9 帧负例 ≤0.246(≥2 倍分离)。
_GIFTBOX_TM_THR: float = 0.5
# 徽章 OCR rect 相对**模板命中左上角**的偏移 (dx1, dy1, dx2, dy2),含
# ±6px 浮动余量:标定 = 源帧徽章 rect (1382,228,1440,253) − 模板源裁片
# 原点 (1358,140)。⚠️ 与模板文件像素锁定——重裁模板(边界变化)必须
# 同步重标本偏移(设计披露 2:徽章随盒浮动,偏移恒定性待补采验证)。
_GIFTBOX_BADGE_OFFSET: tuple[int, int, int, int] = (18, 82, 88, 119)
# 读数 sanity 界(越界 = OCR 误读 → 该件作废;惯例先例 = cw_obs_core
# GOLD_MIN/GOLD_MAX 防误读级联):倒计时件卡面初始 ≤12(命运礼物 12 =
# cw_invest_data 命运礼物效果文本「倒计时12个节点」;火花礼盒 10)。
_GIFTBOX_READ_MIN: int = 1
_GIFTBOX_READ_MAX: int = 12
_giftbox_tmpl_gray: MatLike | None = None
_giftbox_tmpl_loaded: bool = False


def _get_giftbox_gray() -> MatLike | None:
    """加载惊喜盒板件模板灰度图(模块级缓存;缺文件 → None,本帧不检出)。

    ``assets/template/cw_loot/惊喜盒板件.webp``(实机裁片 129x86)。
    ⚠️ 换模板文件需重启 server(module 级缓存;与星徽秘典/邀请函同型坑)。
    """
    global _giftbox_tmpl_gray, _giftbox_tmpl_loaded
    if not _giftbox_tmpl_loaded:
        _giftbox_tmpl_loaded = True
        p = (get_project_root() / 'assets' / 'template' / 'cw_loot'
             / '惊喜盒板件.webp')
        img = (cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
               if p.is_file() else None)
        _giftbox_tmpl_gray = (cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                              if img is not None else None)
    return _giftbox_tmpl_gray


def _giftbox_badge_reading(text: str) -> int | None:
    """徽章 OCR 文本 → ⏳N 读数(已知结构规则修复);读不出/越界 → None。

    已知结构 = 沙漏徽记 + 1-2 位数字:徽记在首且可被 OCR 误读成形近字符
    (字母/汉字/数字皆可),真数字恒在尾部 → 修复 = 取尾 2 字符(位数
    上界 2,见 :data:`_GIFTBOX_READ_MAX`)做 l/I/i/| → 1 形近修复后取
    数字;越界(徽记误读成数字并位的典型形态)= 误读,作废不上报。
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

    两段式(设计 §2.1):段1 盒体模板在「区域-奖励」rect 内区域搜索
    (区域 rect 经 ctx screen_info 现役通道取,禁硬编码坐标;多命中
    NMS 分离,互距 > 模板宽 0.6,先例 = ``read_star`` 星形 NMS 同式);
    段2 命中位 + :data:`_GIFTBOX_BADGE_OFFSET` rect OCR 徽章数字(全图
    OCR 缓存复用,同帧多徽章零额外全图成本)。读不出/非数字/越界 →
    该件作废(不留半条);全未检出 → 空元组(空 = 零样本,非「无盒」
    存在性断言——本域滞留语义,空读由写入口零写承接)。纯读零副作用,
    可离线 fixtures 直测(同 ``find_armory_boxes`` 分层约定)。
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
    # NMS:≥阈值 peak 按分降序收集,互距 > 模板宽 0.6(双盒物理间距
    # 远超模板宽;同区晶矿模板匹配的中心距 NMS 同理念)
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


# ===== 穿戴装备识别(below-avatar mini icon;D-45/D-46)=====
#: 棋盘左右对称的中轴 x(1080p 画面宽度的一半)。各排卡片实测都以它为中心左右对称。
_BOARD_AXIS_X: int = 960

#: 装备图标那一行相对头像框中线的推开系数,按排前缀的开头匹配;不在表里的排(备战栏)= 1.0,不推。
#: 为什么推:棋盘画成斜面,卡片上窄下宽。同一排槽位的间距,顶部约 140 像素、卡片底部约 145;头像框按卡片中部登记
#: (间距约 142),装备图标却在卡片最底下——所以离中轴越远的槽位,图标整组离头像框中线越远,每过一位差 2 到 3 像素。
#: 取值:按卡片底边那道横贯卡片的深色描边量各槽卡片底部的中心,对中轴作过原点直线拟合;后排 6 / 7 / 8 / 9 槽四种排法
#: 和前排共量到 32 个位置,残差 2.4 像素以内。备战栏实测偏差 2 像素以内,不推。回归见 sr-od-test ``test_cw_equipment.py``。
#: 后排槽数不固定(画面档里 后排 / 后排 N 槽 各一套前缀),所以只按前缀开头匹配:新增一种槽数不用补这张表。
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
    """槽位 avatar rect → below-avatar icon 搜索 rect(avatar 底部下方;穿戴装备 icon 显示处)。

    前排 avatar ``[.,329,.,467]`` → below center cy=481(=y2+14;D-49 CV 实测 icon y 中心);后排/备战席
    avatar 底部 y2 不同,below 自动跟随(dy 相对 avatar 底部)。搜索区 ±half_w/half_h 覆盖固定 ~32px icon
    (D-49:icon 不随装备数变)。**half_w=70**:3件 icon 横排跨度 ~86px(cx±43),55 会切边缘 icon(D-49 修);
    70 覆盖3件且不含邻槽(front-2 在 cx+~144 外)。

    水平中心取图标整组的中心,不是头像框的中线:按 :func:`icon_row_spread` 把头像框中心推离中轴
    (:data:`_BOARD_AXIS_X`),见 :data:`_ICON_ROW_SPREAD`。搜索区的水平中线必须落在图标整组的中心上——
    ``read_equipped_below`` 按它排布件的候选位置。

    :param row_prefix: 画面建档里的排前缀(前排 / 后排 / 后排 N 槽 / 备战栏),决定推开系数。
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
    """某排(前排/后排/备战栏)每槽 below-avatar 已穿装备 → ``{slot_idx: [装备名]}``(纯读)。

    从 ctx screen_info 取 ``{prefix}-1..{count}`` avatar rect → ``avatar_to_below`` → ``read_equipped_below``。
    空槽 → 该 slot 不在 dict;读不清的名字 / 格子是 ``cw_equipment.EQUIP_UNKNOWN``。与 ``read_deployed_rows``(角色身份)
    互补:角色 + 装备 = 完整槽位态。

    纯读(只 TM screen + templates,不写 session/全局),可进认一遍的工作线程(并发安全)。
    ``deferred_logs`` 原样交给 ``read_equipped_below``:工作线程里跑时要传,见该函数说明。
    """
    below_rects = [(idx, avatar_to_below(r, prefix)) for idx, r in _ctx_slots(ctx, prefix, count)]
    return read_equipped_below(screen, tmpl_grays, below_rects, icon_top_y=equip_icon_top_y(prefix),
                               deferred_logs=deferred_logs)
