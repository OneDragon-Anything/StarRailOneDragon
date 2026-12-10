"""逐光捡金编队识别:弱点属性(建议属性)+ 节点队伍槽(右侧)。

弱点:OCR 锚「建议属性」→ 搜索区 → 与搜索区底色比出前景 → 按元素分道找图标,
元素名 = 图标所在的道;boss 名查静态弱点表命中时以表值覆盖。每节点绑定该节点弱点 +
该节点当前编队成员(槽位裁片识别,槽位坐标的取法见 ``read_team_nodes``)。
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.base.config.yaml_operator import YamlOperator
from one_dragon.base.geometry.point import Point
from one_dragon.utils import os_utils
from sr_od.application.treasures_lightward.obs.tl_team_common import (
    MemberGuess,
    NodeInfo,
    get_area_rect,
    identify_crop,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

# 弱点属性(建议属性)识别:OCR 锚「建议属性」→ 搜索区 → 与搜索区底色比出前景 → 按元素分道找连通块,元素名 = 所在的道;锚定位使识别对布局平移不敏感(环境描述行数变化会推移内容,固定 rect 会错位)
# 图块带相对锚行两种布局(weakness_layout):'below'=锚行正下方(忘却之庭/虚构叙事编队屏);'inline'=与锚文字同行、紧贴其右(末日幻影编队屏 boss 卡)
# 色相域标定(实机帧物竞天择其一/其十,6 blob 全对):量子 H≈122 / 雷 H≈144 / 冰 H≈95 / 虚数 H≈26 / 火 H≈1 / 物理=白色纹样(S<30,V>150)
_WEAKNESS_ANCHOR_TEXT: str = '建议属性'
_WEAKNESS_LAYOUT_BELOW: str = 'below'    #: 图块带在锚行正下方
_WEAKNESS_LAYOUT_INLINE: str = 'inline'  #: 图块带与锚文字同行、紧贴其右
_WEAKNESS_INLINE_X_OFF: int = 75     #: inline 图标带起点相对锚行左缘偏移
                                     # (存档帧上图标带左缘离锚行左缘 86 到 101 像素,
                                     #  起点取在最小值的左边,不切掉第一个图标)
_WEAKNESS_INLINE_ZONE_W: int = 140   #: inline 图标带搜索区宽(盖住一行最多的四个图标;
                                     #  右侧带进来的卡片侧边色条贴着边线,按贴边丢掉)
_WEAKNESS_INLINE_ZONE_H_EXTRA: int = 20  #: inline 搜索区高 = 锚行框高 + 它(上扩 8、下扩 12)。
                                         # 下扩曾为 8:王棋编队帧火图标膨胀后底边离下边线只 2px、
                                         # 不足贴边门槛被丢;加深到 16 后真图标离边够了,但星启
                                         # boss 卡底色纵向渐变,多出的 8 行把搜索区底色中位数
                                         # 拉走、量子图标跌破前景门槛丢读,故取折中 12
_WEAKNESS_INLINE_BLOB_MIN_W: int = 10    #: inline 图标外接框宽下限(px,膨胀后)
_WEAKNESS_INLINE_BLOB_MIN_H: int = 12    #: inline 图标外接框高下限(px,膨胀后)
_WEAKNESS_INLINE_BLOB_MAX: int = 40  #: inline 图标外接框上限(两图标粘连拦截)
_WEAKNESS_EDGE_MARGIN: int = 3   #: 外接框离搜索区任一边线不足它的丢掉(px)。真图标离边线
                                 # ≥6(同行布局标定帧上顶边最近);从边线上或内侧 1-2px 进来的
                                 # 是卡片侧色条、行间分隔线、上方立绘、同行布局第一个队员头像的左缘
_WEAKNESS_WHITE_V_MIN: int = 95  #: 白色道(物理)亮度门槛。选人列表展开时整屏被压暗,物理图标
                                 # V 中位从 168 掉到 101,门槛取 95 以下才读得出;
                                 # 95 在 26 行全量帧(含展开态)上无假阳性
_WEAKNESS_ZONE_W: int = 200          #: below 图块带搜索区宽(锚点左对齐)
_WEAKNESS_ZONE_H: int = 60           #: 图块带搜索区高(below:标签底缘起;inline:锚行框扩)
_WEAKNESS_HUE_BUCKETS: tuple[tuple[str, int, int], ...] = (
    ('火', 0, 12), ('火', 168, 179), ('虚数', 15, 35), ('风', 40, 80),
    ('冰', 84, 110), ('量子', 112, 132), ('雷', 136, 158),
)
_WEAKNESS_BLOB_MIN: int = 16         #: 图标色块外接框下限(px,膨胀后)
_WEAKNESS_BLOB_MAX: int = 64         #: 图标色块外接框上限
_WEAKNESS_BG_DIFF: int = 80          #: 像素与所在搜索区底色的欧氏距离超过它 = 图标前景
_WEAKNESS_MAX_ROWS: int = 4          #: 节点锚行上限(防 OCR 误检炸量;当前模式最多 2-3)
_BOSS_WEAKNESS_FILE: str = 'tl_boss_weaknesses.yml'  #: boss 弱点表(assets/game_data 下)

_WEAKNESS_BOSS_MAX_DY: int = 300      #: boss 名行与其节点锚行的最大纵向距离
                                     # (同 boss 卡内;超出视为跨卡,不覆盖)

# 末日幻影星启(难度04,三节点)行内槽位裁片标定:04 行位整体上移且槽位 x 区间不同,静态 area 与「锚 y+固定 x」均错位——锚行数 >2 且画面档里没建「行N槽位头像-i」区域时,全行按本组常量裁片
# 裁片以头像中心为基准,56px 诚实命中、64px 会引入跨槽假阳性;置信普遍低于忘却之庭(特写变体差异,个别角色零命中)
_ARC_ROW_SLOT_CYS: tuple[int, ...] = (337, 548, 763)  #: 三行槽位头像中心 y(行序)
_ARC_SLOT_CXS: tuple[int, ...] = (1494, 1547, 1600, 1653)  #: 4 槽头像中心 x
_ARC_SLOT_SIZE: int = 56                #: 槽位裁片边长(方)
# ⚠️ 星启空槽判定未解决:空槽底板亮度(V≈182)与有角色无法按 V 区分,SIFT 特征数亦不可分(实测空槽 33/36 vs 有人 20/35——空槽剪影本身高纹理)
# 候选方案 = 空槽剪影模板匹配(空编 fixture 裁模板),标定后再实装

# 槽位区域名格式,占位依次填行序号、槽位序号(都从 1 数:行 = 画面从上到下第几行,槽位 = 画面从左到右第几个)
_SLOT_AREA_FMT_BY_NODE: str = '槽位{}头像-{}'    #: 锚行 ≤2 的编队屏
_SLOT_AREA_FMT_BY_ROW: str = '行{}槽位头像-{}'    #: 锚行 >2 且画面档建了按行槽位区域的编队屏(异相仲裁-编队)


def ensure_boss_weakness_map(ctx: SrContext) -> dict[str, list[str]]:
    """boss 名 → 弱点表(全玩法扁平;assets/game_data/tl_boss_weaknesses.yml)。末日幻影编队屏以名查表为弱点主路径,
    图标检测只作表未收录 boss 的降级。表未命中 = 空 dict(纯降级,不报错)。缓存 ctx(只读资源,幂等,并发安全)。
    """
    cached = getattr(ctx, 'tl_boss_weakness_map', None)
    if cached is not None:
        return cached
    path = os.path.join(os_utils.get_path_under_work_dir('assets', 'game_data'), _BOSS_WEAKNESS_FILE)
    data = YamlOperator(path).data or {}
    out: dict[str, list[str]] = {}
    for mode_bosses in data.values():
        if isinstance(mode_bosses, dict):
            out.update(mode_bosses)
    ctx.tl_boss_weakness_map = out
    return out


def _detect_weakness_blobs(zone: MatLike,
                           inline: bool = False) -> list[tuple[int, int, int, int, str]]:
    """图块带搜索区(RGB)→ 图标外接框和元素名的列表,按 x 序;外接框四项 = 搜索区内的 x、y、宽、高。

    前景按元素分道(物理一道白色纹样,其余每个元素一道色相档)各找各的连通块:贴得很近的两个
    不同颜色的图标不在同一道里,膨胀以后也不会连成一块。离搜索区边线不足
    ``_WEAKNESS_EDGE_MARGIN`` 的外接框丢掉——从边线上或内侧 1-2px 进来的是卡片侧边色条、
    行间分隔线、上方的立绘、同行布局第一个队员头像的左缘。
    """
    zh, zw = zone.shape[:2]
    bg = np.median(zone, axis=(0, 1))
    fg = np.sqrt(((zone - bg) ** 2).sum(axis=2)) > _WEAKNESS_BG_DIFF
    hsv = cv2.cvtColor(zone, cv2.COLOR_RGB2HSV)
    s, v, hue = hsv[:, :, 1].astype(int), hsv[:, :, 2].astype(int), hsv[:, :, 0].astype(int)
    colored = fg & (s > 60) & (v > 80)
    # 同一个元素的几段色相档并成一道(火的色相跨 0 的两侧)
    lane_masks: dict[str, np.ndarray] = {}
    for name, lo, hi in _WEAKNESS_HUE_BUCKETS:
        in_lane = colored & (lo <= hue) & (hue <= hi)
        lane_masks[name] = in_lane if name not in lane_masks else lane_masks[name] | in_lane
    lanes: list[tuple[str, np.ndarray]] = [
        ('物理', fg & (s < 60) & (v > _WEAKNESS_WHITE_V_MIN)), *lane_masks.items()]
    min_w = _WEAKNESS_INLINE_BLOB_MIN_W if inline else _WEAKNESS_BLOB_MIN
    min_h = _WEAKNESS_INLINE_BLOB_MIN_H if inline else _WEAKNESS_BLOB_MIN
    blob_max = _WEAKNESS_INLINE_BLOB_MAX if inline else _WEAKNESS_BLOB_MAX
    kernel = np.ones((3, 3), np.uint8)
    # 末项 = 外接框内落在自己道里的像素数(去重时多的优先)
    candidates: list[tuple[int, int, int, int, str, int]] = []
    for name, lane in lanes:
        mask = cv2.dilate(lane.astype(np.uint8) * 255, kernel, iterations=1)
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            x, y, bw, bh = cv2.boundingRect(c)
            if not (min_w <= bw <= blob_max and min_h <= bh <= blob_max):
                continue
            if any(m < _WEAKNESS_EDGE_MARGIN for m in
                   (x, y, zw - (x + bw), zh - (y + bh))):
                continue
            candidates.append((x, y, bw, bh, name, int(lane[y:y + bh, x:x + bw].sum())))
    kept: list[tuple[int, int, int, int, str]] = []
    seen: list[tuple[int, int]] = []
    for x, y, bw, bh, name, _ in sorted(candidates, key=lambda b: -b[5]):
        if any(abs(x - sx) < 12 and abs(y - sy) < 12 for sx, sy in seen):
            continue
        seen.append((x, y))
        kept.append((x, y, bw, bh, name))
    kept.sort(key=lambda b: b[0])
    return kept


def _match_boss_weaknesses(ocr_results: list,
                           anchor_y: int,
                           mapping: dict[str, list[str]]) -> list[str] | None:
    """锚行上方的 boss 名 OCR 文本 → 弱点表值;未命中返回 None。OCR 可能将「节点一」与 boss 名粘为一条,
    故按「文本含表名」匹配,多命中取距锚最近者(同一卡内唯一,跨卡由距离上限拦截)。
    """
    best_name: str | None = None
    best_dy: int | None = None
    for r in ocr_results:
        text = (r.data or '').strip()
        if not text or r.y >= anchor_y:
            continue
        dy = anchor_y - r.y
        if dy > _WEAKNESS_BOSS_MAX_DY:
            continue
        for boss_name in mapping:
            if boss_name in text and (best_dy is None or dy < best_dy):
                best_name, best_dy = boss_name, dy
                break
    if best_name is None:
        return None
    return list(mapping[best_name])


def read_team_nodes(ctx: SrContext, image: MatLike,
                    screen_name: str = '忘却之庭-编队',
                    weakness_layout: str = _WEAKNESS_LAYOUT_BELOW,
                    boss_weakness_map: dict[str, list[str]] | None = None) -> list[NodeInfo]:
    """按「建议属性」锚行装配节点列表(每锚 = 一节点;锚未读到 = 空列表降级)。

    槽位坐标三种取法:锚行 ≤2 按本屏的「槽位<锚行号>头像-<槽位号>」;锚行 >2 且本屏建了
    「行1槽位头像-1」按「行<锚行号>槽位头像-<槽位号>」;锚行 >2 且没建,按末日幻影星启的标定常量
    (``_ARC_*``)裁片。按区域取时某一行的四个区域没建全,该行 members = [](不返回不完整列表)。
    screen_name:槽位 area 归属屏(各编队屏槽位坐标独立建档);weakness_layout:'below'=锚行正下方,
    'inline'=同行紧贴其右(错配则弱点恒为空);boss_weakness_map:命中时覆盖图标检测(距离上限 300px 防跨卡)。"""
    templates = ctx.character_service.avatar_templates
    results = ctx.ocr_service.get_ocr_result_list(image=image)
    anchors = sorted(
        (r for r in results if _WEAKNESS_ANCHOR_TEXT in (r.data or '')),
        key=lambda r: r.y,
    )
    # 槽位区域名格式;None = 锚行 >2 而画面档里没建按行的槽位区域,改按末日幻影星启的标定常量裁片
    slot_area_fmt: str | None = _SLOT_AREA_FMT_BY_NODE
    if len(anchors) > 2:
        has_row_slot_areas = get_area_rect(ctx, _SLOT_AREA_FMT_BY_ROW.format(1, 1), screen_name) is not None
        slot_area_fmt = _SLOT_AREA_FMT_BY_ROW if has_row_slot_areas else None
    nodes: list[NodeInfo] = []
    for idx, a in enumerate(anchors[:_WEAKNESS_MAX_ROWS], start=1):
        if weakness_layout == _WEAKNESS_LAYOUT_INLINE:
            x1 = a.x + _WEAKNESS_INLINE_X_OFF
            y1 = max(0, a.y - 8)
            zone_w, zone_h = _WEAKNESS_INLINE_ZONE_W, a.h + _WEAKNESS_INLINE_ZONE_H_EXTRA
        else:
            x1 = max(0, a.x - 15)
            y1 = a.y + a.h + 2
            zone_w, zone_h = _WEAKNESS_ZONE_W, _WEAKNESS_ZONE_H
        blobs = _detect_weakness_blobs(image[y1:y1 + zone_h, x1:x1 + zone_w],
                                       inline=weakness_layout == _WEAKNESS_LAYOUT_INLINE)
        weaknesses: list[str] = [name for *_, name in blobs]
        if boss_weakness_map:
            mapped = _match_boss_weaknesses(results, a.y, boss_weakness_map)
            if mapped is not None:
                weaknesses = mapped
        members: list[MemberGuess] = []
        if slot_area_fmt is None:
            # 锚行序号 ↔ 槽位行 y 一一对应(行循环外初始化会把三行累积进同一列表)
            cy = _ARC_ROW_SLOT_CYS[idx - 1]
            half = _ARC_SLOT_SIZE // 2
            for cx in _ARC_SLOT_CXS:
                crop = image[cy - half:cy + half, cx - half:cx + half]
                members.append(identify_crop(crop, templates))
        else:
            area_missing = False
            for i in range(1, 5):
                rect = get_area_rect(ctx, slot_area_fmt.format(idx, i), screen_name)
                if rect is None:
                    area_missing = True
                    continue
                crop = image[rect.y1:rect.y2, rect.x1:rect.x2]
                members.append(identify_crop(crop, templates))
            if area_missing:
                members = []   # 该行槽位未建档 → 不返回不完整列表
        nodes.append(NodeInfo(node_idx=idx, weaknesses=weaknesses, members=members))
    return nodes


def node_row_select_point(ctx: SrContext, node_idx: int) -> Point | None:
    """节点行选中点击点(该行敌人预览区中心,非交互控件;1 基 node_idx;缺失 None)。

    点击该行任意非控件区即选中该行(白框态),后续点角色卡填入本行 —— 交互实测
    点预设套用前点行选中生效。
    """
    rect = get_area_rect(ctx, f'槽位{node_idx}头像-1')
    if rect is None:
        return None
    return Point(rect.x1 - 180, rect.y1 + 46)
