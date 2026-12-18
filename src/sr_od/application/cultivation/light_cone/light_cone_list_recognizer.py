"""光锥替换列表画面识别器:分层定位 + 分层识别(自含实现,不跨域共用),在 analyze_screen 精准命中「光锥-替换」后调用。
定位层 = 每卡「等级N」锚点+轮廓补充+网格补全;身份层 = masked 模板匹配(模板正源 light_cone_service.card_faces);占用者 = 角标区头像 SIFT 匹配。
卡片上无装备名称文本,定位与装备某件走 EquipLightConeOp。
并发安全:recognize 纯读,模板预处理缓存只读懒加载(幂等)。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.services.character.character_def import CHARACTER_PATH_LIST
from sr_od.services.character.character_service import CharacterService
from sr_od.services.light_cone.light_cone_templates import (
    _SIFT,
    _UPSAMPLE_SCALES,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

_CHARACTER_SERVICE = CharacterService()

_LEVEL_VALUE_RE = re.compile(r'(\d{1,3})')

# masked TM 身份层参数(实机 27 卡标定:真卡 NCC 0.981-0.995,错误模板天花板 0.961)
_TM_CASCADE_GATE = 0.97    # 级联门槛:主档 NCC 低于此的卡再跑选中档(选中卡主档 ~0.97,
                           # 正常卡 ≥0.981 不触发,增量成本可忽略)
_TM_SEARCH_PAD = 22        # 卡矩形外扩(吸收定位偏差与版本间网格漂移)
_TM_GATE = 0.85            # 拒答门槛:低于此视为无有效图案,诚实返回 None 不硬猜
# 轮廓补充卡的完整高度下限:低于视为滚动裁切的部分卡(完整卡 155 高)
_CONTOUR_MIN_CARD_H = 135
# 网格插行的标准行距(光锥卡行距实机恒定,标定帧行带 cy 597/770/942 间距 172-173)
_GRID_ROW_GAP_PX: int = 172
# 插行判定的间距容差(锚点行带 cy 有个位数噪声)
_GRID_ROW_GAP_TOL_PX: int = 40

# 插值补全位的语义证据窗:卡底 = 行带 cy+12,文本 cy 容差 [卡底-60, 卡底+10]、横向半径 60
_LEVEL_TEXT_ZONE_DY = (60, 10)
_LEVEL_TEXT_ZONE_DX = 60

# 与锚点卡去重的 IoU 门槛(轮廓矩形与锚点矩形重叠过半视为同一卡)
_DEDUPE_IOU = 0.5

# 轮廓补充卡的网格吸附半径:x 距列中心 / y 距锚点行带中心的最大偏差;真卡中心必落在
# 「列中心 × 锚点行带」交点上,网格间隙纹理的伪矩形落在列间,以此区分
_CONTOUR_COL_SNAP_PX = 28
_CONTOUR_ROW_SNAP_PX = 70


def _iou(a: Rect, b: Rect) -> float:
    ix = max(0, min(a.x2, b.x2) - max(a.x1, b.x1))
    iy = max(0, min(a.y2, b.y2) - max(a.y1, b.y1))
    inter = ix * iy
    union = (a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - inter
    return inter / union if union > 0 else 0.0


class _EquipListRecognizerBase(ScreenRecognizer):
    """分层定位 + 分层识别的公共实现;子类声明画面名 / 区域 / 阈值。"""

    extras_doc: dict[str, str] = {
        'items': '装备件清单 [{cell:[x1,y1,x2,y2] 卡片矩形, owner:占用角色(中文名)}],'
                 '按卡位置排序;全部识别失败的卡不列',
        'total_cards': '定位到的卡总数(锚点 + 网格吸附过滤后的轮廓补充)',
        'hint': '卡片上不印装备名称(名字只在选中后右侧详情出现)——身份与占用者'
                '均靠图像匹配识别;定位与装备某件走 EquipLightConeOp/EquipRelicOp',
    }

    def _list_area_name(self) -> str:
        """本画面列表区 area 名(坐标单一真相源)。"""
        raise NotImplementedError

    def _col_centers(self, list_rect: Rect) -> list[float]:
        """固定列中心 x 列表(行列解耦定位的列先验,列距按实机标定)。"""
        raise NotImplementedError

    def _owner_min_inliers(self) -> int:
        """角标 SIFT 匹配的 RANSAC 内点数判定阈(光锥/遗器同阈,标定见本模块
        OWNER_MATCH_MIN_INLIERS 上面的注释;界面有独立标定需求时覆写)。"""
        return OWNER_MATCH_MIN_INLIERS

    def _badge_rect(self, card_rect: Rect) -> Rect:
        """角标检测区(卡片矩形内右上角,偏移实测)。"""
        raise NotImplementedError

    def _locate_cards(self, ctx: SrContext, image: MatLike,
                      list_area) -> tuple[list[Rect], list]:
        """定位层:等级文本锚点 + 轮廓补充,去重合并后按网格吸附过滤(规则见
        _filter_contour_offgrid):与锚点卡同列同行保留;可见高度不足丢弃(滚动裁切卡,
        信息不全不识别);其余丢弃。
        :return: (卡矩形清单, 全图 OCR 结果)
        """
        ocr_results = ctx.ocr_service.get_ocr_result_list(image=image, crop_first=False)
        anchor_rects, interp_rects = detect_card_anchors(
            ocr_results, list_area.rect, self._col_centers(list_area.rect))
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        contour_rects = detect_card_rects_contours(gray, list_area.rect)
        merged = list(anchor_rects)
        for c_rect in contour_rects:
            if all(_iou(c_rect, a) < _DEDUPE_IOU for a in anchor_rects):
                merged.append(c_rect)
        merged = self._filter_contour_offgrid(merged, anchor_rects, list_area.rect)
        merged.extend(self._keep_evidenced_interps(merged, interp_rects,
                                                   contour_rects, ocr_results))
        merged.sort(key=lambda r: (r.y1 // 100, r.x1))
        return merged, ocr_results

    def _keep_evidenced_interps(self, merged: list[Rect], interp_rects: list[Rect],
                                contour_rects: list[Rect],
                                ocr_results: list) -> list[Rect]:
        """网格插值补全位的证据门槛:有轮廓证据或等级文本证据的才出卡——列表按命途分组,
        组末行常不满,无条件补位会把空格(纯星空背景)也补成卡,且空格 TM 可达 0.90-0.95
        (高于拒答门槛)。判定:与已出卡重叠不重复出;轮廓证据 = 卡尺寸窗闭合卡形被 Canny
        检出;语义证据 = 卡底「等级」文本在场。都不满足丢弃(滚动后完整卡会以锚点形态
        重现,不损失召回)。"""
        kept: list[Rect] = []
        for rect in interp_rects:
            if any(_iou(rect, m) >= _DEDUPE_IOU for m in merged):
                continue
            if any(_iou(rect, c) >= _DEDUPE_IOU for c in contour_rects):
                kept.append(rect)
                continue
            if self._has_level_text(rect, ocr_results):
                kept.append(rect)
        return kept

    @staticmethod
    def _has_level_text(rect: Rect, ocr_results: list) -> bool:
        """卡底语义证据:该卡矩形底部区域内存在「等级」开头文本。"""
        cx = (rect.x1 + rect.x2) / 2
        dy_up, dy_down = _LEVEL_TEXT_ZONE_DY
        for r in ocr_results:
            text = str(r.data).strip()
            if not text.startswith('等级'):
                continue
            rc = r.rect
            if (rect.y2 - dy_up <= rc.center.y <= rect.y2 + dy_down
                    and abs(rc.center.x - cx) <= _LEVEL_TEXT_ZONE_DX):
                return True
        return False

    def _filter_contour_offgrid(self, merged: list[Rect],
                                anchor_rects: list[Rect], list_rect: Rect) -> list[Rect]:
        """丢弃不吸附锚点网格的轮廓误检矩形与滚动裁切卡。锚点卡原样保留;轮廓补充卡要求
        中心 x 吸附列中心且中心 y 与某锚点卡同行带(真卡必在网格交点上);可见高度不足
        是滚动裁切卡,直接丢弃——完整卡滚动后会以完整形态出现,不损失召回。
        """
        col_centers = self._col_centers(list_rect)
        kept: list[Rect] = []
        anchor_set = {id(a) for a in anchor_rects}
        for rect in merged:
            if id(rect) in anchor_set:
                kept.append(rect)
                continue
            cx, cy = (rect.x1 + rect.x2) / 2, (rect.y1 + rect.y2) / 2
            col_ok = min(abs(cx - c) for c in col_centers) <= _CONTOUR_COL_SNAP_PX
            if not col_ok:
                # 列吸附是硬条件:真卡(含滚动裁切卡)x 方向必在列上;网格间隙
                # 纹理矩形顶到列表上边缘也不在列上
                continue
            # 裁切判据 = 可见高度不足,不是「贴列表边缘」:行1 卡 y1 会略超列表区上界,按贴边误杀会整行丢失
            if (rect.y2 - rect.y1) < _CONTOUR_MIN_CARD_H:
                continue  # 部分可见卡:图案不全,识别无消费价值,丢弃
            if not anchor_rects:
                # 无锚点(OCR 全空)时轮廓是唯一信息源:豁免行检查,列吸附与裁切检查照走
                kept.append(rect)
                continue
            row_ok = min(abs(cy - (a.y1 + a.y2) / 2) for a in anchor_rects) <= _CONTOUR_ROW_SNAP_PX
            if row_ok:
                kept.append(rect)
        return kept


class LightConeReplaceRecognizer(_EquipListRecognizerBase):
    """「光锥-替换」画面:分层定位 + 每件 = 光锥名/命途/等级/占用者/叠影。"""

    screen_name = '光锥-替换'

    # TODO: items 没读到时给 agent null,要另开只给 MCP 用的出口(返回值被 EquipLightConeOp 直接读);
    # 记入 .temp/tracking/currency-war/待跟进事项.md
    extras_doc: dict[str, str] = {
        'items': '光锥件清单 [{cell:[x1,y1,x2,y2] 卡片矩形, cone:光锥名, '
                 'path_cn:命途, level:光锥等级(1-80), owner:占用角色(中文名), '
                 'rank:叠影数(1-5,罗马数字标识别,判不出为 null), '
                 'identity: tm(NCC=masked 模板匹配置信)/none}],按卡位置排序;'
                 '空列表 = 没有列出任何一张卡:total_cards 大于 0 = 定位到了卡但都没认出,'
                 '不是没有卡;total_cards 等于 0 = 一张卡都没定位到(视口里有没有卡分不开),'
                 '拿不准看图',
        'total_cards': '定位到的卡总数(锚点 + 网格吸附过滤后的轮廓补充)',
    }

    def _badge_rect(self, card_rect: Rect) -> Rect:
        # 角标区 = 角标整圆(含白描边)外接正方形 44×44,圆心 ≈ 卡内 (x1+117, y1+31)
        return Rect(card_rect.x1 + 95, card_rect.y1 + 9,
                    card_rect.x1 + 139, card_rect.y1 + 53)

    def _list_area_name(self) -> str:
        return '区域-光锥列表'

    def _col_centers(self, list_rect: Rect) -> list[float]:
        """9 列中心:首卡中心 x1+72.5 起步、列距恒 139px(锚点卡实测)。"""
        return [list_rect.x1 + 72.5 + 139 * i for i in range(9)]

    def _read_superimpose(self, ctx: SrContext, image: MatLike,
                          card_rect: Rect) -> int | None:
        """卡左缘叠影圆标 → 叠影数(1-5);无法判定返回 None。
        探针 = 卡左缘放大窗 (x+2,y+42) 起 40×40(左界收 x+2 吸收卡 rect 右偏漂移,避免圆
        左缘被窗缘切掉),与分档紧圆模板(assets/template/light_cone_superimpose/<叠影数>/
        raw.webp)滑动匹配 ≥0.6 判定。模板 id 带 -dark 后缀 = 暗底金字态(同档异态相关系数
        为负,必须分模板)。III/IV 档尚未采样补档,当前判 None。"""
        templates = _superimpose_templates(ctx)
        if not templates:
            return None
        probe = cv2.cvtColor(
            image[card_rect.y1 + 42:card_rect.y1 + 82,
                  card_rect.x1 + 2:card_rect.x1 + 42], cv2.COLOR_RGB2GRAY)
        best_id, best_score = None, 0.0
        for tid, tpl in templates.items():
            res = cv2.matchTemplate(probe, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_score, _, _ = cv2.minMaxLoc(res)
            if max_score > best_score:
                best_id, best_score = tid, max_score
        if best_score < _SUPERIMPOSE_MATCH_MIN:
            return None
        return _superimpose_rank_of(best_id)

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,
    ) -> dict | None:
        """光锥列表完整绑定:每件 {光锥名, 命途, 等级, 占用者, 叠影}。"""
        list_area = ctx.screen_loader.get_area(self.screen_name, self._list_area_name())
        card_rects, ocr_results = self._locate_cards(ctx, image, list_area)

        identity_by_card = _tm_identify_cells(image, *_tm_template_lists(ctx), card_rects)

        items: list[dict] = []
        for idx, card_rect in enumerate(card_rects):
            owner, _score = match_owner(image, self._badge_rect(card_rect),
                                        min_inliers=self._owner_min_inliers(), ctx=ctx)
            level = self._read_level(ocr_results, card_rect)
            rank = self._read_superimpose(ctx, image, card_rect)
            ident = identity_by_card.get(idx)
            cone_name, identity_src = ((ident[1], f'tm({ident[0]:.3f})')
                                       if ident else (None, 'none'))
            if cone_name is None and owner is None and level is None:
                continue  # 全部识别失败的卡,不猜测
            item = {'cell': [card_rect.x1, card_rect.y1,
                             card_rect.x2, card_rect.y2],
                    'cone': cone_name, 'level': level, 'owner': owner,
                    'rank': rank, 'identity': identity_src}
            if cone_name is not None:
                cone_def = ctx.light_cone_service.by_name[cone_name]
                item['path_cn'] = next((p.cn for p in CHARACTER_PATH_LIST
                                        if p.id == cone_def.path_id), None)
            items.append(item)
        items.sort(key=lambda item: (item['cell'][1], item['cell'][0]))
        return {'items': items, 'total_cards': len(card_rects)}

    def _read_level(self, ocr_results: list, card_rect: Rect) -> int | None:
        """从锚点 OCR 结果解析本卡的等级「等级N」(1-80)。"""
        for r in ocr_results:
            text = str(r.data).strip()
            if not text.startswith('等级'):
                continue
            rect = r.rect
            if rect.center.y > card_rect.y2 or rect.center.y < card_rect.y2 - 60:
                continue
            if abs(rect.center.x - card_rect.center.x) > 70:
                continue
            m = _LEVEL_VALUE_RE.search(text)
            if m:
                level = int(m.group(1))
                if 1 <= level <= 80:
                    return level
        return None


#------------------- masked TM 身份层(域内副本) -------------------#

def _tm_templates_all(ctx: SrContext) -> dict[str, list[tuple[np.ndarray, np.ndarray]]]:
    """光锥名 → [(RGB 模板, 前景 mask), ...] 按档位,已缩放到目标像素(ctx 级 service 懒构建)。
    模板经卡面库 ctx.light_cone_service.card_faces 取(空 id 锥暂缺不入库,补 id 后自动生效);
    缩放按模板原始尺寸归一(256 正源 → 主档 100px / 选中档 106px),卡面渲染像素才是常量。
    """
    return ctx.light_cone_service.tm_prep_tpls


def _tm_template_lists(ctx: SrContext) -> tuple[list, list]:
    """全库 TM 模板,分 (主档 list, 选中档 list) 两组。"""
    all_tmpl = _tm_templates_all(ctx)
    main = [(name, *entries[0]) for name, entries in all_tmpl.items()]
    sel = [(name, *entries[1]) for name, entries in all_tmpl.items()]
    return main, sel


def _tm_identify_cells(image: MatLike, main_templates: list[tuple[str, np.ndarray, np.ndarray]],
                       sel_templates: list[tuple[str, np.ndarray, np.ndarray]],
                       card_rects: list[Rect]) -> dict[int, tuple[float, str]]:
    """逐卡 masked TM 身份匹配,返回 {卡序号: (NCC, 光锥名)};低于 _TM_GATE 不返回(不硬猜)。
    搜索区 = 卡矩形外扩 _TM_SEARCH_PAD(吸收定位偏差与网格漂移)。级联:先跑主档,低于
    _TM_CASCADE_GATE 的卡再跑选中档(选中卡白框放大渲染,相似件分数接近时主档会被次优件
    反超)取两档最高。
    """

    def _run(templates: list[tuple[str, np.ndarray, np.ndarray]],
             region: np.ndarray) -> tuple[float, str | None]:
        best_name, best_ncc = None, -1.0
        for name, tpl, mask in templates:
            th, tw = tpl.shape[:2]
            if th >= region.shape[0] or tw >= region.shape[1] or not mask.any():
                continue
            res = cv2.matchTemplate(region, tpl, cv2.TM_CCORR_NORMED, mask=mask)
            res = np.nan_to_num(res, nan=-1.0, posinf=-1.0, neginf=-1.0)
            _, mx, _, _ = cv2.minMaxLoc(res)
            if mx > best_ncc:
                best_name, best_ncc = name, float(mx)
        return best_ncc, best_name

    img_f = image.astype(np.float32)
    results: dict[int, tuple[float, str]] = {}
    for idx, rect in enumerate(card_rects):
        rx1 = max(0, rect.x1 - _TM_SEARCH_PAD)
        ry1 = max(0, rect.y1 - _TM_SEARCH_PAD)
        rx2 = rect.x2 + _TM_SEARCH_PAD
        ry2 = rect.y2 + _TM_SEARCH_PAD
        region = img_f[ry1:ry2, rx1:rx2]
        ncc, name = _run(main_templates, region)
        if ncc < _TM_CASCADE_GATE and sel_templates:
            ncc2, name2 = _run(sel_templates, region)
            if ncc2 > ncc:
                ncc, name = ncc2, name2
        if name is not None and ncc >= _TM_GATE:
            results[idx] = (ncc, name)
    return results


#------------------- 光锥叠影模板(卡左缘罗马数字标) -------------------#

_SUPERIMPOSE_MATCH_MIN: float = 0.6


def _superimpose_templates(ctx: SrContext) -> dict[str, np.ndarray]:
    """模板 id → 归一灰度圆盘(盘上已归一 26×26 紧圆裁片;ctx 级 service 懒构建)。"""
    return ctx.light_cone_service.superimpose_tpls


def _superimpose_rank_of(template_id: str) -> int | None:
    rank = template_id.split('_')[0]  # id 形如 '5' / '1_dark'——前缀数字 = 叠影数
    return int(rank) if rank.isdigit() else None


# --------------- 装备替换列表卡位:等级文本锚点(识别器用) ---------------
# 每张卡底部都有等级徽章文本(光锥「等级N」),OCR 命中位置即卡位锚点

_LEVEL_TEXT_RE = re.compile(r'^等级\d+$')


def detect_card_rects_contours(screen_gray: np.ndarray, list_rect: Rect) -> list[Rect]:
    """轮廓检测定位列表卡(等级文本锚点的补充锚):Canny+外轮廓,按卡尺寸窗过滤。
    价值在裁切卡:滚动到边缘的卡没有等级文本锚,但可见部分的轮廓仍可检出,检出矩形
    可能只是卡的一部分(不完整),与锚点卡去重(IoU 重叠)后合并使用。
    """
    roi = screen_gray[list_rect.y1:list_rect.y2, list_rect.x1:list_rect.x2]
    edges = cv2.Canny(roi, 40, 120)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rects: list[Rect] = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        # 卡尺寸窗(光锥 139×155,部分可见卡允许缩小)
        if not (60 < w < 200 and 70 < h < 220):
            continue
        if cv2.contourArea(c) / (w * h) < 0.5:
            continue
        rects.append(Rect(x + list_rect.x1, y + list_rect.y1,
                          x + w + list_rect.x1, y + h + list_rect.y1))
    rects.sort(key=lambda r: (r.y1 // 100, r.x1))
    return rects


def detect_card_anchors(ocr_results: list, list_rect: Rect,
                        col_centers: list[float]) -> list[Rect]:
    """从全图 OCR 结果(元素 OcrMatchResult,含 .data/.rect)提取光锥卡「等级N」文本锚点换算卡矩形;锚点 cx 随文本长度漂移不可信,列位置吸附固定列中心先验,行取同行锚点 cy 聚类众数。
    网格插补只在证实行带之间补、不外推;补位 ≠ 出卡(组末行常不满),补位候选单列返回,由调用方按轮廓/内容证据取舍(见 _keep_evidenced_interps)。
    :param list_rect: 列表区(锚点须落在其内);col_centers: 固定列中心 x(9 列)。:return: (证据卡矩形, 补位候选)各自按 (行, 列) 排序;光锥卡 139×155、卡底 = 锚点行带 cy+12
    """
    # 1. 收集锚点 (cx, cy)
    anchors = []
    for r in ocr_results:
        text = str(r.data).strip()
        if not _LEVEL_TEXT_RE.match(text):
            continue
        rect = r.rect
        cx = (rect.x1 + rect.x2) / 2
        cy = (rect.y1 + rect.y2) / 2
        if not (list_rect.x1 <= cx <= list_rect.x2 and list_rect.y1 <= cy <= list_rect.y2):
            continue
        anchors.append((cx, cy, text))
    if not anchors:
        return []

    # 2. 行带聚类:锚点 cy 按间隔分簇,每簇取 cy 整数众数——均值会被离群锚点拉偏
    anchors.sort(key=lambda a: a[1])
    row_bands: list[float] = []
    cluster_cys: list[float] = []
    prev_cy = None
    for _, cy, _text in anchors:
        if prev_cy is not None and cy - prev_cy <= 100:
            cluster_cys.append(cy)
        else:
            if cluster_cys:
                int_cys = [int(round(c)) for c in cluster_cys]
                row_bands.append(Counter(int_cys).most_common(1)[0][0])
            cluster_cys = [cy]
        prev_cy = cy
    if cluster_cys:
        int_cys = [int(round(c)) for c in cluster_cys]
        row_bands.append(Counter(int_cys).most_common(1)[0][0])

    # 2.5 网格插行:相邻行带间距为标准行距整数倍时,中间按网格插值补出漏锚行带;
    # 最高行带之上/最低行带之下不外推
    grid_rows: list[int] = []
    for i, band in enumerate(row_bands):
        if i > 0:
            gap = band - row_bands[i - 1]
            k = round(gap / _GRID_ROW_GAP_PX)
            if k >= 2 and abs(gap - k * _GRID_ROW_GAP_PX) <= _GRID_ROW_GAP_TOL_PX:
                for j in range(1, k):
                    grid_rows.append(row_bands[i - 1] + round(j * gap / k))
        grid_rows.append(band)

    # 3. 锚点吸附的 (行带, 列) 为证据卡,其余(缺列补位 + 插值行)为补位候选,由调用方按证据取舍;光锥卡 139×155
    anchor_cells: set[tuple[int, int]] = set()
    for cx, cy, _text in anchors:
        col = min(range(len(col_centers)), key=lambda i: abs(cx - col_centers[i]))
        band = min(grid_rows, key=lambda b: abs(b - cy))
        anchor_cells.add((band, col))
    evidenced: list[Rect] = []
    interpolated: list[Rect] = []
    for band in grid_rows:
        for col_idx, col_cx in enumerate(col_centers):
            rect_card = Rect(col_cx - 70, band - 143, col_cx + 69, band + 12)
            if rect_card.x2 < list_rect.x1 or rect_card.x1 > list_rect.x2:
                continue
            if rect_card.y2 < list_rect.y1 or rect_card.y1 > list_rect.y2:
                continue
            if (band, col_idx) in anchor_cells:
                evidenced.append(rect_card)
            else:
                interpolated.append(rect_card)
    evidenced.sort(key=lambda r: (r.y1 // 100, r.x1))
    interpolated.sort(key=lambda r: (r.y1 // 100, r.x1))
    return evidenced, interpolated


# 角标窗边长与匹配扩边:扩边吸收调用方定位偏差与选中卡放大溢出
_TEMPLATE_SIZE: int = 44
_ZONE_PAD: int = 16
# Lowe 比值阈值(见模块 docstring 第 2 条:0.75+ 会让假一致内点过阈)
_LOWES_RATIO: float = 0.7
# 内点判定阈:光锥真角标 18-61 / 无角标卡面 ≤11,遗器真 16-30 / 无角标 4-8,两界面共用
OWNER_MATCH_MIN_INLIERS: int = 15
# 颜色验证闸:最高内点模板的直方图距离全库排名须小于此值
_HIST_RANK_MAX: int = 5
# 歧义降级:次高(不同角色)内点 ≥ 最高×此比例且 ≥ 内点阈 → None
_AMBIG_RATIO: float = 0.75
# 场景侧直方图采样圆半径(zone 76×76 内的角标内圆)
_ZONE_HIST_RADIUS: int = 19

# 角标头像模板库及其 SIFT 特征 / HSV 直方图读 ctx 级 service(light_cone_service);
# 上采样倍率与 SIFT 实例自模板构建模块 import,与构建侧同参
_MATCHER = cv2.BFMatcher()


def _inliers_at_scale(kp_z: list, des_z: np.ndarray | None,
                      tkp: list, tdesc: np.ndarray | None) -> int:
    """单尺度匹配:knnMatch(Lowe ratio)+ RANSAC,返回内点数。"""
    if des_z is None or tdesc is None or len(kp_z) < 4 or len(tkp) < 4 or len(des_z) < 4:
        return 0
    matches = _MATCHER.knnMatch(tdesc, des_z, k=2)
    good = [m[0] for m in matches
            if len(m) == 2 and m[0].distance < _LOWES_RATIO * m[1].distance]
    if len(good) < 4:
        return 0
    src = np.float32([tkp[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([kp_z[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    _, ransac_mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    return int(ransac_mask.sum()) if ransac_mask is not None else 0


def match_owner(screen_rgb: np.ndarray, badge_rect: Rect,
                min_inliers: int = OWNER_MATCH_MIN_INLIERS,
                *, ctx: SrContext) -> tuple[str | None, int]:
    """识别角标区的占用角色,返回 (中文角色名, 最高内点数);screen_rgb 整屏截图(RGB),badge_rect 角标检测区(调用方按所在界面角标偏移换算)。
    badge_rect 窗须完整含角标圆,内部自动扩边吸收定位偏差;任一道判定不过返回 (None, 最高内点数)——未装备 / 角标角色不在模板库 / 证据歧义,不猜测。
    中文映射缺失的角色兜底返回模板英文 id。
    """
    x1 = max(0, badge_rect.x1 - _ZONE_PAD)
    y1 = max(0, badge_rect.y1 - _ZONE_PAD)
    x2 = min(screen_rgb.shape[1], badge_rect.x2 + _ZONE_PAD)
    y2 = min(screen_rgb.shape[0], badge_rect.y2 + _ZONE_PAD)
    zone = screen_rgb[y1:y2, x1:x2]
    if zone.size == 0:
        return None, 0
    if zone.ndim == 3 and zone.shape[2] == 4:
        zone = zone[:, :, :3]
    gray_zone = cv2.cvtColor(zone, cv2.COLOR_RGB2GRAY)

    zone_feats: dict[int, tuple[list, np.ndarray | None]] = {}
    for k in _UPSAMPLE_SCALES:
        g_up = cv2.resize(gray_zone, (gray_zone.shape[1] * k, gray_zone.shape[0] * k),
                          interpolation=cv2.INTER_CUBIC)
        zone_feats[k] = _SIFT.detectAndCompute(g_up, None)

    per: dict[str, int] = {}
    for name, by_scale in ctx.light_cone_service.icon_feats.items():
        per[name] = max(_inliers_at_scale(*zone_feats[k], *by_scale[k])
                        for k in _UPSAMPLE_SCALES)
    order = sorted(per.items(), key=lambda kv: -kv[1])
    best_name, best_inliers = order[0]
    if best_inliers < min_inliers:
        return None, best_inliers

    dists = {n: cv2.compareHist(h, _zone_hist(zone), cv2.HISTCMP_BHATTACHARYYA)
             for n, h in ctx.light_cone_service.icon_hists.items()}
    hist_rank = sorted(dists, key=dists.get).index(best_name)
    if hist_rank >= _HIST_RANK_MAX:
        return None, best_inliers

    if len(order) > 1:
        second_name, second_inliers = order[1]
        if (_owner_cn(second_name) != _owner_cn(best_name)
                and second_inliers >= _AMBIG_RATIO * best_inliers
                and second_inliers >= min_inliers):
            return None, best_inliers

    return _owner_cn(best_name), best_inliers


def _zone_hist(zone_rgb: np.ndarray) -> np.ndarray:
    """场景侧直方图:角标窗中心内圆采样(与模板圆同口径)。"""
    hsv = cv2.cvtColor(zone_rgb, cv2.COLOR_RGB2HSV)
    mask = np.zeros(zone_rgb.shape[:2], np.uint8)
    cv2.circle(mask, (zone_rgb.shape[1] // 2, zone_rgb.shape[0] // 2),
               _ZONE_HIST_RADIUS, 255, -1)
    hist = cv2.calcHist([hsv], [0, 1], mask, [32, 32], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    return hist


def _owner_cn(template_name: str) -> str:
    """模板名 → 中文角色名;皮肤模板(`<角色id>_skin<衣装号>`)剥后缀归一。
    模板文件名 = Character.id;未收录的角色兜底返回模板名原串,不猜测。"""
    character = _CHARACTER_SERVICE.get_by_id(template_name)
    if character is not None:
        return character.cn
    base = re.sub(r'_skin\d+$', '', template_name)
    if base != template_name:
        character = _CHARACTER_SERVICE.get_by_id(base)
        if character is not None:
            return character.cn
    return template_name
