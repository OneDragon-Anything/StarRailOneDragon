"""货币战争**位面详情画面**额外识别器(per-screen recognizer)。

``analyze_screen`` 精准命中「货币战争-位面详情」后,框架按 ``screen_name`` 查表调用本识别器,
把节点条(本位面全部节点图标横排)的结构化读数 ``node_types`` 塞进返回的 ``extras``:
每个节点一元 ``{slot, type, cx, cy}``,按条内从左到右 1 基编槽。供智能体读本位面节点序,
不必逐个点开节点读详情条 OCR。

**识别原理**:节点图标为官方节点类型图标族的白形暗底圆徽(每种节点类型一枚固定图标),
与实机渲染存在约 4 倍缩放差 → 灰度多尺度模板匹配(尺度档见 :data:`_NODE_TM_SCALES`)。
模板库 = ``assets/template/cw_plane_node_icons/``(官方图标原尺寸入库,黑底合成;
来源与正名证据见该目录 README.md)。

**类型口径**(与详情条「文本-节点类型名」的游戏内名一致):
- ``battle``=战斗节点 / ``encounter``=遭遇节点 / ``supply``=补给节点 /
  ``reward``=奖励节点 / ``boss``=首领节点 / ``tea_break``=幕后茶歇(奇遇伙伴带来的特殊奖励节点);
- ``diamond`` / ``main_star`` / ``planet`` / ``skip`` = 库内另有其图的四种图标,
  游戏内名未获实机直证,以视觉名占位(见 README.md 待证清单);
- ``unknown`` = 该槽位没匹配到任何模板(遮挡/新图标),不伪造类型。

**首领按位面末位定**(仓库既有惯例,先例 = ``cw_node_reader``):实机首领节点渲染为
**首领头像 + 星芒装饰框**(头像随首领变),图标族的翼徽模板在节点条上匹配不到头像,
故末位槽位匹配失败时按位置定 ``boss``——首领恒在位面最后一位(游戏规则,先例同)。
末位之外的未匹配槽位照实 ``unknown``。

**并发安全**:本 ``recognize`` 纯读——不写 ``self.``、不写模块全局(模板缓存为幂等只读加载,
同 ``cw_identity_obs._get_ore_tmpls`` 手法)、不读写 ``cw_match.session``。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from one_dragon.utils import cv2_utils
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

#: 位面详情画面名(currency_war_plane_detail.yml 的 screen_name)
PLANE_DETAIL_SCREEN_NAME: str = '货币战争-位面详情'

#: 节点条 area 名(screen_info 单一真相源;读不到 → 整键 None)
A_NODE_BAR: str = '区域-节点条'

#: 节点图标 TM 匹配阈值。分离度(灰度多尺度口径,存档帧族 + 实机帧实测):
#: 真节点 0.84-0.95(最低 = 当前节点的金环高亮态 0.842);
#: 噪声(当前节点的位置标记、伙伴贴纸碎片、连接线端点)全部 ≤0.75 且
#: 中心 y 都落在节点行中线之外 → 阈值 0.80 + y 过滤双保险,两侧余量 ≥0.05。
#: 标定与回归:测试仓 test_plane_detail_recognizer.py。
_NODE_TM_THR: float = 0.80

#: 节点行 y 过滤带(1080p 绝对坐标):节点圆心恒在 y≈585 一行(实测帧族 583-588),
#: 带外命中(如当前节点上方的位置标记 y≈537)丢弃。以匹配中心 cy 判。
_NODE_CY_LO: int = 565
_NODE_CY_HI: int = 605

#: 节点图标多尺度扫描档:官方图标原尺寸 128px,实机渲染整徽约 32-36px(比例 ≈0.25-0.28);
#: 跨帧渲染尺度微变(当前节点金环放大渲染实测掉到 0.28 档以下会丢分)→ 0.20-0.32 七档取最高分,
#: 步长 0.02 覆盖 ±10% 尺度漂移(先例 = battle_prep_recognizer._BANNER_TM_SCALES 的多尺度纪律)。
_NODE_TM_SCALES: tuple[float, ...] = (0.20, 0.22, 0.24, 0.26, 0.28, 0.30, 0.32)

#: 相邻节点圆心最小间距(实测 135.6(九节点) ~ 181.2(七节点)),去重容差取其半。
_NODE_MERGE_TOL: int = 60

#: 末位槽位 x 锚(1080p;实测帧族恒 ≈1529-1532,与首锚 445 同为节点条的固定端点):
#: 末位恒首领(游戏规则),按网格外推得到末位位置,匹配失败时按位置定 boss。
_LAST_SLOT_X: int = 1530

_node_tmpl_cache: dict[str, MatLike] | None = None
_node_tmpl_loaded: bool = False


def _get_node_tmpls() -> dict[str, MatLike] | None:
    """加载节点图标模板(灰度;module 级缓存,幂等;缺文件 → 该枚跳过,全缺 → None 整键降级)。

    模板 = 官方图标原尺寸 webp,``assets/template/cw_plane_node_icons/``
    (入库口径与正名证据见该目录 README.md)。识别时与画面同侧转灰度
    (模板已黑底合成,灰度 = 白形暗底,与实机圆徽的渲染同构)。
    """
    global _node_tmpl_cache, _node_tmpl_loaded
    if not _node_tmpl_loaded:
        _node_tmpl_loaded = True
        cache: dict[str, MatLike] = {}
        base = get_project_root() / 'assets' / 'template' / 'cw_plane_node_icons'
        for name in ('battle', 'encounter', 'supply', 'reward', 'tea_break',
                     'boss', 'diamond', 'main_star', 'planet', 'skip'):
            p = base / f'{name}.webp'
            if not p.is_file():
                log.warning(f'[cw] 节点图标模板缺失:{p}(该类型本帧不检出)')
                continue
            img = cv2_utils.read_image(str(p))
            if img is None:
                log.warning(f'[cw] 节点图标模板解码失败:{p}')
                continue
            cache[name] = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        _node_tmpl_cache = cache or None
    return _node_tmpl_cache


def _collect_tm_peaks(band_gray: MatLike, x1: int, y1: int,
                      thr: float = _NODE_TM_THR) -> list[tuple[float, str, int, int]]:
    """节点条裁片 × 全模板全尺度 TM → 峰值候选列表(纯函数)。

    返回元素 ``(score, type, cx, cy)``,cx/cy = 1080p 绝对坐标;
    峰值提取 = 3x3 邻域最大化(先例 = cw_identity_obs._ore_local_peaks 同手法)。
    含 y 带外候选,过滤在调用方(离线标定要看带外噪声)。
    """
    cands: list[tuple[float, str, int, int]] = []
    for name, tm in _get_node_tmpls().items():   # type: ignore[union-attr]
        for s in _NODE_TM_SCALES:
            t2 = cv2.resize(tm, (max(8, int(tm.shape[1] * s)),
                                 max(8, int(tm.shape[0] * s))),
                            interpolation=cv2.INTER_AREA)
            if band_gray.shape[0] < t2.shape[0] or band_gray.shape[1] < t2.shape[1]:
                continue
            res = cv2.matchTemplate(band_gray, t2, cv2.TM_CCOEFF_NORMED)
            dil = cv2.dilate(res, np.ones((3, 3), np.uint8))
            mask = (res >= dil - 1e-6) & (res >= thr)
            ys, xs = np.nonzero(mask)
            for yy, xx in zip(ys.tolist(), xs.tolist(), strict=True):
                cands.append((float(res[yy, xx]), name,
                              x1 + xx + t2.shape[1] // 2,
                              y1 + yy + t2.shape[0] // 2))
    return cands


def _nms_merge(cands: list[tuple[float, str, int, int]],
               tol: int = _NODE_MERGE_TOL) -> list[tuple[float, str, int, int]]:
    """跨模板贪心去重(纯函数):分数优先,中心曼哈顿距 ≤ ``tol`` 判同节点。

    同一节点被多模板/多尺度命中时各响应中心重合,而相邻节点圆心距实测 ≥135
    (帧族),容差 60 两侧余量充足。
    """
    kept: list[tuple[float, str, int, int]] = []
    for c in sorted(cands, key=lambda t: -t[0]):
        if all(abs(c[2] - k[2]) + abs(c[3] - k[3]) > tol for k in kept):
            kept.append(c)
    kept.sort(key=lambda t: t[2])
    return kept


def _slot_spacing(matched_xs: list[int]) -> float | None:
    """匹配节点 x 序列 → 网格间距(纯函数);少于 2 个命中 → None。

    节点条为均匀网格(首锚 ≈445、末锚 ≈1530,帧族实测),间距随节点数变
    (九节点 135.6 / 七节点 181.2)→ 取相邻命中差的**中位数**抗个别错漏。
    """
    if len(matched_xs) < 2:
        return None
    diffs = [b - a for a, b in zip(matched_xs, matched_xs[1:], strict=False)]
    return float(np.median(diffs))


def classify_node_bar(image: MatLike, rect: Rect) -> list[dict] | None:
    """节点条识别纯 CV 核心:image(RGB 帧)的 ``rect`` 区域 → 节点读数列表 | None。

    流程:裁带 → 全模板多尺度 TM 收峰 → y 带过滤 → 去重 → 网格补槽(含末位首领)
    → 按 x 升序编 1 基槽号。返回元素 ``{slot, type, cx, cy}``:
    - ``slot`` = 条内 1 基序号(左→右;写入端 = 本函数,槽号按网格位置定,与图标匹配成败无关);
    - ``type`` = 图标类型名(口径见模块 docstring);匹配失败槽 = ``unknown``,
      末位恒 ``boss``(按位置,见模块 docstring);
    - ``cx`` / ``cy`` = 该节点圆心 1080p 绝对坐标(点该坐标 = 在位面详情里选中该节点)。

    模板库缺失 / 带内一个节点都没匹配到 → None(整键降级,不伪造空表)。
    """
    tmpls = _get_node_tmpls()
    if not tmpls:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    band = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    cands = [c for c in _collect_tm_peaks(band, rect.x1, rect.y1)
             if _NODE_CY_LO <= c[3] <= _NODE_CY_HI]
    hits = _nms_merge(cands)
    if not hits:
        return None
    spacing = _slot_spacing([h[2] for h in hits])
    if spacing is None:
        # 只认出 1 个节点:无法外推网格,照实返回单槽读数(不猜总槽数)
        return [{'slot': 1, 'type': hits[0][1], 'cx': hits[0][2], 'cy': hits[0][3]}]
    # 网格补槽:以最高分命中为锚,按间距向两侧铺满条带(边界 = 条带矩形本身;
    # 首锚 ≈445 距带左缘仅 ~58px < 间距的一半,边界收紧会把首节点挤出网格)
    anchor = max(hits, key=lambda h: h[0])
    grid_xs: list[int] = []
    x = float(anchor[2])
    while x - spacing >= rect.x1:
        x -= spacing
    while x <= rect.x2:
        grid_xs.append(int(round(x)))
        x += spacing
    # 命中归槽:每个命中归最近格点(容差 = 间距/3,帧族实测命中偏差 ≤3px)
    slot_types: dict[int, str] = {}
    slot_pos: dict[int, tuple[int, int]] = {}
    tol = spacing / 3
    for _score, name, cx, cy in hits:
        best_k = min(range(len(grid_xs)), key=lambda k: abs(grid_xs[k] - cx))
        if abs(grid_xs[best_k] - cx) <= tol:
            slot_types[best_k] = name
            slot_pos[best_k] = (cx, cy)
    out: list[dict] = []
    for k, gx in enumerate(grid_xs):
        is_last = k == len(grid_xs) - 1 and abs(gx - _LAST_SLOT_X) <= spacing / 3
        if k in slot_types:
            node_type = slot_types[k]
            cx, cy = slot_pos[k]
        elif is_last:
            # 末位恒首领(按位置;实机首领节点=头像+星芒框,图标族模板匹配不到,见模块 docstring)
            node_type = 'boss'
            cx, cy = gx, (rect.y1 + rect.y2) // 2
        else:
            node_type = 'unknown'
            cx, cy = gx, (rect.y1 + rect.y2) // 2
        out.append({'slot': k + 1, 'type': node_type, 'cx': int(cx), 'cy': int(cy)})
    return out


class PlaneDetailRecognizer(ScreenRecognizer):
    """货币战争位面详情画面额外识别器(节点条读数)。"""

    screen_name: str = PLANE_DETAIL_SCREEN_NAME

    # extras 字段说明(与 analyze 响应平级返回)
    extras_doc: dict[str, str] = {
        'node_types': '节点条读数 list(本位面全部节点,按 x 升序 1 基编槽);元素 {slot, type, cx, cy}。'
                      'slot=条内 1 基序号;type=节点类型图标名:battle=战斗节点/encounter=遭遇节点/'
                      'supply=补给节点/reward=奖励节点/boss=首领节点/tea_break=幕后茶歇(奇遇伙伴带来的特殊奖励节点)——'
                      '以上与详情条「文本-节点类型名」游戏内名同口径;'
                      'diamond/main_star/planet/skip=四种游戏内名未实证的图标(视觉名占位,见模板库 README 待证清单);'
                      'unknown=该槽没匹配到任何模板(遮挡/新图标),不伪造。'
                      '末位槽恒 boss(按位置定:首领恒在位面最后一位,实机首领节点=头像+星芒框,图标模板匹配不到)。'
                      'cx/cy=节点圆心 1080p 绝对坐标(点该坐标=选中该节点)。'
                      '模板库缺失或一个节点都没匹配到→整键 None',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  命中画面 ScreenInfo;读 area 经 _area_rect
    ) -> dict | None:
        """读节点条 → ``{'node_types': [...]}``(纯读,见模块 docstring 并发安全说明)。

        节点条 area 缺失 / 识别降级 → None(整键,不伪造)。
        """
        rect = _area_rect(ctx, A_NODE_BAR, PLANE_DETAIL_SCREEN_NAME)
        if rect is None:
            return None
        node_types = classify_node_bar(image, rect)
        if node_types is None:
            return None
        return {'node_types': node_types}
