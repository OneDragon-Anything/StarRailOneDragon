"""遗器替换列表画面识别器:分层定位 + 分层识别。定位层用每卡底部「+N」等级文本
锚点 + 轮廓补充 + 网格吸附过滤;身份层用 masked 模板匹配(模板集取
relic_service.card_faces);占用者用角标区角色头像 SIFT 匹配。
滚动裁切卡信息不全,不识别;卡片上无装备名称文本,定位与选中某件走
EquipRelicOp / SelectBagRelicOp。网格定位与角标匹配为本模块内副本,两域零 import。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.mys.sr_codes import RELIC_POS_CN
from sr_od.services.character.character_service import CharacterService
from sr_od.services.relic.relic_templates import (
    _SIFT,
    _UPSAMPLE_SCALES,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

_CHARACTER_SERVICE = CharacterService()

_LEVEL_VALUE_RE = re.compile(r'(\d{1,3})')

# masked TM 身份层参数(实机六部位帧验证:真值卡彩色 NCC 0.93-0.99 全部判对)
_TM_CASCADE_GATE = 0.95   # 级联门槛:主档 NCC 低于此的卡再跑选中档(选中卡通常 0-2 张,增量成本可忽略)
_TM_SEARCH_PAD = 22       # 卡矩形外扩(吸收定位偏差与版本间网格漂移)
_TM_GATE = 0.85           # 拒答门槛:低于此视为无有效图案(重掷中遮挡卡 0.86 级),诚实返回 None
# 轮廓补充卡的完整高度下限:低于视为滚动裁切的部分卡(完整卡 160 高;部分卡实测 111)
_CONTOUR_MIN_CARD_H = 140
# 网格插行的标准行距(遗器卡行距实机恒定,diag 帧行带 180/328/477/626/775 间距 148-149)
_GRID_ROW_GAP_PX: int = 149
# 插行判定的间距容差(锚点行带 cy 有个位数噪声)
_GRID_ROW_GAP_TOL_PX: int = 40

# 与锚点卡去重的 IoU 门槛(轮廓矩形与锚点矩形重叠过半视为同一卡)
_DEDUPE_IOU = 0.5

# 轮廓补充卡的网格吸附半径:中心 x 距列中心 / 中心 y 距锚点行带的最大偏差。
# 依据:网格间隙伪矩形中心与网格交点偏差 ≥31px,真卡(含 OCR 漏锚卡)≤17px。
_CONTOUR_COL_SNAP_PX = 28
_CONTOUR_ROW_SNAP_PX = 70

# 部位筛选 tab(遗器-替换顶部):area 名 → 部位号。tab 为纯图标位无文字,
# 选中态 = 图标提亮 + 底部白色横线指示器(与 SrRelicPieceDef.pos 同坐标系)
_POS_TAB_AREAS: tuple[tuple[str, int], ...] = (
    ('部位TAB-头部', 1), ('部位TAB-手部', 2), ('部位TAB-躯干', 3),
    ('部位TAB-腿部', 4), ('部位TAB-位面球', 5), ('部位TAB-连结绳', 6),
)
# 白条判据阈值:横线像素(区域底部 8 行内灰度>180)实机选中格 28px、未选中
# 全 0 —— ≥10px 判选中,低于则判不出退全库(不劣于无先验路径)
_TAB_BAR_MIN_PX: int = 10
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
        'total_cards': '定位到的卡总数(锚点 + 轮廓补充)',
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
        """定位层:等级文本锚点 + 轮廓补充,去重合并后按网格吸附过滤。装饰底纹会形成恰好
        落进卡尺寸窗的轮廓误检,靠「真卡中心必落在列中心 × 锚点行带交点」过滤,滚动
        裁切卡丢弃。:return: (卡矩形清单, OCR 结果),OCR = 整图识别 + 放大补读的等级文字,坐标都是原图的。
        """
        ocr_results = ctx.ocr_service.get_ocr_result_list(image=image, crop_first=False)
        # 整张图识别会漏掉一部分等级文字,补一份列表区放大后的识别结果(见 _read_level_texts_magnified)
        ocr_results = [*ocr_results, *_read_level_texts_magnified(ctx, image, list_area.rect)]
        anchor_rects = detect_card_anchors(ocr_results, list_area.rect, self._col_centers(list_area.rect))
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        contour_rects = detect_card_rects_contours(gray, list_area.rect)
        merged = list(anchor_rects)
        for c_rect in contour_rects:
            if all(_iou(c_rect, a) < _DEDUPE_IOU for a in anchor_rects):
                merged.append(c_rect)
        merged = self._filter_contour_offgrid(merged, anchor_rects, list_area.rect)
        merged.sort(key=lambda r: (r.y1 // 100, r.x1))
        return merged, ocr_results

    def _filter_contour_offgrid(self, merged: list[Rect],
                                anchor_rects: list[Rect], list_rect: Rect) -> list[Rect]:
        """丢弃不吸附锚点网格的轮廓误检矩形与滚动裁切卡。裁切卡等级文本已滚出、图案只露
        部分,识别无消费价值;完整卡滚动后必以完整形态出现,不损失召回。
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
                # 列吸附是硬条件:真卡(含滚动裁切卡)x 方向必在列上;网格间隙纹理矩形
                # 即使顶到列表上边缘也不在列上
                continue
            # 裁切判据 = 可见高度不足(轮廓只包住卡的一部分),而非「贴列表边缘」
            # ——行1 卡 y1 会略超列表区上界(area 标定偏大/版本网格漂移),
            # 完整卡按贴边误杀会整行丢失
            if (rect.y2 - rect.y1) < _CONTOUR_MIN_CARD_H:
                continue  # 部分可见卡:图案不全,识别无消费价值,丢弃
            if not anchor_rects:
                # 无锚点(OCR 全空极端位)时轮廓是唯一信息源:行检查豁免,
                # 列吸附与贴边裁切卡检查照走(裁切卡丢弃语义与有锚一致)
                kept.append(rect)
                continue
            row_ok = min(abs(cy - (a.y1 + a.y2) / 2) for a in anchor_rects) <= _CONTOUR_ROW_SNAP_PX
            if row_ok:
                kept.append(rect)
        return kept

class RelicReplaceRecognizer(_EquipListRecognizerBase):
    """「遗器-替换」画面:分层定位 + 每件 = 件名/套装/部位/强化等级/占用者。"""

    screen_name = '遗器-替换'

    # TODO: items 没读到时给 agent null,要另开只给 MCP 用的出口(返回值被 EquipRelicOp/ScanRelicCandidatesOp 直接读);
    # 记入 .temp/tracking/currency-war/待跟进事项.md
    extras_doc: dict[str, str] = {
        'items': '遗器件清单 [{cell:[x1,y1,x2,y2] 卡片矩形, piece:单件名, '
                 'set:套装名, pos_cn:部位, level:强化等级(0-15), '
                 'owner:占用角色(中文名), identity: tm(NCC)/masked'
                 '(重掷动画遮罩卡,身份不判)/none}],按卡位置排序;'
                 '空列表 = 没有列出任何一张卡:total_cards 大于 0 = 定位到了卡但都没认出,'
                 '不是没有卡;total_cards 等于 0 = 一张卡都没定位到(视口里有没有卡分不开),'
                 '拿不准看图',
        'total_cards': '定位到的卡总数(锚点 + 网格吸附过滤后的轮廓补充)',
    }

    def _badge_rect(self, card_rect: Rect) -> Rect:
        # 角标区(遗器卡):头像圆心 ≈ (x2-19, y1+34)、直径 ≈40px,圆右缘可超出
        # 卡右缘 ~1px,检测窗右缘外扩 6px 保证完整圆(否则圆被裁缺角,匹配降分)。
        # 角标 = 当前穿着者。
        return Rect(card_rect.x2 - 55, card_rect.y1 + 10,
                    card_rect.x2 + 6, card_rect.y1 + 62)

    def _list_area_name(self) -> str:
        return '区域-遗器列表'

    def _col_centers(self, list_rect: Rect) -> list[float]:
        """4 列中心:列表区 x1+66 起步、列距 123px(实机亮度剖面实测
        列中心 99/224/346/469;与 EquipRelicOp 同源)。"""
        return [list_rect.x1 + 66 + 123 * i for i in range(4)]

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,
    ) -> dict | None:
        """遗器列表完整绑定:每件 {件名, 套装, 部位, 强化等级, 占用者}。
        部位先验自读顶部筛选 tab 的选中态白条指示器,判得出则候选收缩到单部位,判不出退全库。"""
        pos = self._detect_pos_from_tabs(ctx, image)
        if pos is not None:
            return self._recognize(ctx, image, *_tm_templates_for_pos(ctx, pos))
        return self._recognize(ctx, image, *_tm_templates_all_lists(ctx))

    def _detect_pos_from_tabs(self, ctx: SrContext, image: MatLike) -> int | None:
        """读顶部部位筛选 tab 的选中态 → 部位号;判不出返回 None(退全库)。
        选中态判据:tab 为纯图标位,选中 = 图标提亮 + 底部白色横线指示器(区域底部
        8 行内灰度>180,白条 ≥10px 判选中),取白条最多的 tab;全 0 时返回 None。"""
        best_pos, best_bar = None, 0
        for area_name, pos in _POS_TAB_AREAS:
            area = ctx.screen_loader.get_area(self.screen_name, area_name)
            rect = area.rect
            roi = cv2.cvtColor(image[rect.y1:rect.y2, rect.x1:rect.x2],
                               cv2.COLOR_RGB2GRAY)
            bar = int((roi[-8:, :] > 180).sum())
            if bar > best_bar:
                best_pos, best_bar = pos, bar
        if best_bar >= _TAB_BAR_MIN_PX:
            return best_pos
        return None

    def recognize_for_pos(self, ctx: SrContext, image: MatLike, pos: int) -> dict | None:
        """带部位先验的遗器列表识别(替换 op 用,列表已被所选部位筛选锁定)。
        :param pos: 装备部位号(1=头部 2=手部 3=躯干 4=脚部 5=位面球 6=连结绳,
        与 SrRelicPieceDef.pos 同坐标系)。
        """
        return self._recognize(ctx, image, *_tm_templates_for_pos(ctx, pos))

    def _recognize(self, ctx: SrContext, image: MatLike,
                   main_templates: list[tuple[str, np.ndarray, np.ndarray]],
                   sel_templates: list[tuple[str, np.ndarray, np.ndarray]]) -> dict | None:
        """遗器列表识别主体;TM 模板集可替换(全库 / 部位子集)。"""
        list_area = ctx.screen_loader.get_area(self.screen_name, self._list_area_name())
        card_rects, ocr_results = self._locate_cards(ctx, image, list_area)

        identity_by_card = _tm_identify_cells(image, main_templates, sel_templates, card_rects)

        items: list[dict] = []
        for idx, card_rect in enumerate(card_rects):
            owner, _score = match_owner(image, self._badge_rect(card_rect),
                                        min_inliers=self._owner_min_inliers(), ctx=ctx)
            level = self._read_level(ocr_results, card_rect)
            if self._is_masked_card(ocr_results, card_rect):
                # 重掷动画帧:卡面被遮罩持续污染,身份不可信——标记 masked 不猜
                piece_name, identity_src = None, 'masked'
            else:
                ident = identity_by_card.get(idx)
                piece_name, identity_src = ((ident[1], f'tm({ident[0]:.3f})')
                                            if ident else (None, 'none'))
            if piece_name is None and owner is None and level is None:
                continue  # 全部识别失败的卡,不猜测
            item = {'cell': [card_rect.x1, card_rect.y1,
                             card_rect.x2, card_rect.y2],
                    'piece': piece_name, 'level': level, 'owner': owner,
                    'identity': identity_src}
            if piece_name is not None:
                set_def = ctx.relic_service.piece_to_set[piece_name]
                pos = next(p.pos for p in set_def.pieces if p.name == piece_name)
                item['set'] = set_def.set_name
                item['pos_cn'] = RELIC_POS_CN[pos]
            items.append(item)
        items.sort(key=lambda item: (item['cell'][1], item['cell'][0]))
        return {'items': items, 'total_cards': len(card_rects)}

    def _is_masked_card(self, ocr_results: list, card_rect: Rect) -> bool:
        """卡面被「重掷中」动画遮罩覆盖的检测(该卡身份不可识别,不猜测):重掷动画用
        黄色横幅与特效持续污染卡面,靠检测卡矩形内是否出现「重掷」类文本判定;
        右下角重掷按钮在列表区外,不会被误命中。
        """
        for r in ocr_results:
            text = str(r.data).strip()
            if not text.startswith('重'):
                continue
            rect = r.rect
            if (card_rect.x1 + 10 <= (rect.x1 + rect.x2) / 2 <= card_rect.x2 - 10
                    and card_rect.y1 <= (rect.y1 + rect.y2) / 2 <= card_rect.y2):
                return True
        return False

    def _read_level(self, ocr_results: list, card_rect: Rect) -> int | None:
        """从锚点 OCR 结果解析本卡的强化等级「+N」(0-15)。"""
        for r in ocr_results:
            text = str(r.data).strip()
            if not text.startswith('+'):
                continue
            rect = r.rect
            if rect.center.y > card_rect.y2 or rect.center.y < card_rect.y2 - 40:
                continue
            if abs(rect.center.x - card_rect.center.x) > 45:
                continue
            m = _LEVEL_VALUE_RE.search(text)
            if m:
                level = int(m.group(1))
                if 0 <= level <= 15:
                    return level
        return None
def _tm_templates_all(ctx: SrContext) -> dict[str, list[tuple[np.ndarray, np.ndarray]]]:
    """遗器件名 → [(RGB 模板, 前景 mask), ...] 按档位,已缩放到目标像素(ctx 级 service 懒构建)。
    256 系模板按 90/96 双档、512 连结绳按 92/96 双档缩放,覆盖未选中与选中卡(白框放大)两种渲染。
    """
    return ctx.relic_service.tm_prep_tpls


def _tm_templates_all_lists(ctx: SrContext) -> tuple[list, list]:
    """全库 TM 模板,分 (主档 list, 选中档 list) 两组(全库识别用)。"""
    all_tmpl = _tm_templates_all(ctx)
    main = [(name, *entries[0]) for name, entries in all_tmpl.items()]
    sel = [(name, tpl, mask)
           for name, entries in all_tmpl.items() for tpl, mask in entries[1:]]
    return main, sel


def _tm_templates_for_pos(ctx: SrContext, pos: int) -> tuple[list, list]:
    """部位过滤的 TM 模板子集,分 (主档 list, 选中档 list) 两组(pos 见 SrRelicPieceDef 坐标系)。
    替换界面列表恒按顶部部位筛选 tab 锁定为单部位,调用方从着装页点部位进来,部位恒已知。
    """
    all_tmpl = _tm_templates_all(ctx)
    main: list[tuple[str, np.ndarray, np.ndarray]] = []
    sel: list[tuple[str, np.ndarray, np.ndarray]] = []
    for name in all_tmpl:
        if next(p for p in ctx.relic_service.piece_to_set[name].pieces if p.name == name).pos != pos:
            continue
        entries = all_tmpl[name]
        main.append((name, *entries[0]))
        for tpl, mask in entries[1:]:
            sel.append((name, tpl, mask))
    return main, sel


def _tm_identify_cells(image: MatLike, main_templates: list[tuple[str, np.ndarray, np.ndarray]],
                       sel_templates: list[tuple[str, np.ndarray, np.ndarray]],
                       card_rects: list[Rect]) -> dict[int, tuple[float, str]]:
    """逐卡 masked TM 身份匹配,返回 {卡序号: (NCC, 件名)};低于门槛不返回(重掷中
    遮挡卡等无有效身份,不硬猜)。级联:先跑主档,低于 _TM_CASCADE_GATE 的卡再跑
    选中档(选中卡白框放大,相似件分数接近时主档会被次优件反超),取两档最高。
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


# ------------------- 装备替换列表卡位:等级文本锚点(识别器用) -------------------#
# 替换列表每张卡底部都有等级徽章文本(光锥「等级N」/ 遗器「+N」),OCR 命中
# 位置即卡位锚点,滚动/命途分组头/空格天然免疫

_LEVEL_TEXT_RE = re.compile(r'^(等级\d+|\+\d+)$')

#: 列表区放大后再识别的倍数。卡底等级文字很小(「+0」约 30×22 像素),原尺寸
#: 整张图识别会漏掉一部分;放大后默认文字识别模型可全部读出
_LEVEL_TEXT_SCALE: float = 2.0


def _read_level_texts_magnified(ctx: SrContext, image: MatLike,
                                list_rect: Rect) -> list[OcrMatchResult]:
    """列表区裁出来放大后识别,只留等级文字「+N」,坐标换算回原图;入参 image 是 RGB
    通道口径。整张图识别会漏掉一部分等级文字,须与整张图识别结果合用——最后一行
    漏了该卡就不会被列出;两份读得不一样时读等级取整张图那份,调试模式框画在放大后位置。
    """
    crop = image[list_rect.y1:list_rect.y2, list_rect.x1:list_rect.x2]
    big = cv2.resize(crop, None, fx=_LEVEL_TEXT_SCALE, fy=_LEVEL_TEXT_SCALE,
                     interpolation=cv2.INTER_CUBIC)
    results: list[OcrMatchResult] = []
    for r in ctx.ocr_service.ocr_matcher.ocr(big, 0, -1):
        if not _LEVEL_TEXT_RE.match(str(r.data).strip()):
            continue
        results.append(OcrMatchResult(
            r.confidence,
            list_rect.x1 + r.x / _LEVEL_TEXT_SCALE,
            list_rect.y1 + r.y / _LEVEL_TEXT_SCALE,
            r.w / _LEVEL_TEXT_SCALE,
            r.h / _LEVEL_TEXT_SCALE,
            data=r.data,
        ))
    return results


def detect_card_rects_contours(screen_gray: np.ndarray, list_rect: Rect) -> list[Rect]:
    """轮廓检测定位列表卡(等级文本锚点的补充锚):Canny + 外轮廓,按卡尺寸窗过滤。
    价值在检出滚动裁切卡——被裁切的卡没有等级文本锚,但可见部分的轮廓仍可检出,
    矩形可能只是卡的一部分。:return: 卡矩形(可见部分),按 (行, 列) 排序。
    """
    roi = screen_gray[list_rect.y1:list_rect.y2, list_rect.x1:list_rect.x2]
    edges = cv2.Canny(roi, 40, 120)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rects: list[Rect] = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        # 卡尺寸窗(光锥 139×155 / 遗器 120×160,部分可见卡允许缩小)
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
    """从全图 OCR 结果提取装备卡的等级文本锚点,按网格刚性拓扑换算卡矩形:锚点 cx
    随文本长度漂移不可信,列用固定列中心、行用锚点 cy 聚类众数;网格插值补漏锚卡,
    只在内插不外推,末行带只出锚点位(缺列分不清空格与漏锚,不猜)。
    """
    # 1. 收集锚点 (cy, text)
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

    # 2. 行带聚类:锚点 cy 排序后按间隔分簇(行距 183~200px,簇内间隔阈值 100px),
    #    每簇行带取 cy 整数**众数**(出现频次最高的值)——均值会被离群锚点拉偏,
    #    众数反映最多锚点的共识位置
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

    # 2.5 网格插行:相邻行带间距为标准行距整数倍时,中间必夹整行漏锚卡,
    #     按网格插值补出中间行带(间距容差内才插,异常间距不乱补);
    #     最高行带之上/最低行带之下不外推(边缘不确定性,见 docstring)
    grid_rows: list[int] = []
    for i, band in enumerate(row_bands):
        if i > 0:
            gap = band - row_bands[i - 1]
            k = round(gap / _GRID_ROW_GAP_PX)
            if k >= 2 and abs(gap - k * _GRID_ROW_GAP_PX) <= _GRID_ROW_GAP_TOL_PX:
                for j in range(1, k):
                    grid_rows.append(row_bands[i - 1] + round(j * gap / k))
        grid_rows.append(band)

    # 3. 出卡:列表连续无分组(部位筛选后的持有清单),非末行带恒满,缺列
    #    补出;最后一个行带只出锚点位(该行可能不满,空格与漏锚卡不可分,
    #    宁缺不猜——滚动后该行成为中间行,按恒满规则自然补全)。卡样式按
    #    锚点文本判定(整张列表同款,同一画面不会混样式)
    cone_style = any(text.startswith('等级') for _, _, text in anchors)
    top_off, bot_off = (143, 12) if cone_style else (138, 22)
    x2_off = 69 if cone_style else 60
    anchor_cells: set[tuple[int, int]] = set()
    for cx, cy, _text in anchors:
        col = min(range(len(col_centers)), key=lambda i: abs(cx - col_centers[i]))
        band = min(grid_rows, key=lambda b: abs(b - cy))
        anchor_cells.add((band, col))
    last_band = grid_rows[-1]
    rects: list[Rect] = []
    for band in grid_rows:
        for col_idx, col_cx in enumerate(col_centers):
            if band == last_band and (band, col_idx) not in anchor_cells:
                continue  # 末行带只出锚点位
            rect_card = (Rect(col_cx - 70, band - top_off, col_cx + x2_off, band + bot_off)
                         if cone_style else
                         Rect(col_cx - 60, band - top_off, col_cx + 60, band + bot_off))
            if rect_card.x2 < list_rect.x1 or rect_card.x1 > list_rect.x2:
                continue
            if rect_card.y2 < list_rect.y1 or rect_card.y1 > list_rect.y2:
                continue
            rects.append(rect_card)
    rects.sort(key=lambda r: (r.y1 // 100, r.x1))
    return rects
# 角标窗边长与匹配扩边:扩边吸收调用方定位偏差与选中卡放大溢出
_TEMPLATE_SIZE: int = 44
_ZONE_PAD: int = 16
# Lowe 比值阈值(见模块 docstring 第 2 条:0.75+ 会让假一致内点过阈)
_LOWES_RATIO: float = 0.7
# 内点判定阈(光锥真角标 18-61 / 无角标卡面 ≤11;遗器真 16-30 / 无角标 4-8
# —— 两界面共用,偏真侧留漏报余量)
OWNER_MATCH_MIN_INLIERS: int = 15
# 颜色验证闸:最高内点模板的直方图距离全库排名须小于此值
_HIST_RANK_MAX: int = 5
# 歧义降级:次高(不同角色)内点 ≥ 最高×此比例且 ≥ 内点阈 → None
_AMBIG_RATIO: float = 0.75
# 场景侧直方图采样圆半径(zone 76×76 内的角标内圆)
_ZONE_HIST_RADIUS: int = 19

# 角标头像模板库及其 SIFT 特征 / HSV 直方图 = ctx 级 service 视图
# (relic_service.icon_tpls / icon_feats / icon_hists);上采样倍率
# 与 SIFT 实例自模板构建模块 import,与构建侧同参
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
    """识别角标区的占用角色。:param screen_rgb: 整屏截图(RGB)。角标窗须完整含角标圆,内部自动扩边。
    :return: (中文角色名, 最高内点数);任一道判定不过返回 (None, 最高内点数) ——
    未装备 / 角标角色不在模板库 / 证据歧义,不猜测。中文映射缺失的角色兜底返回模板英文 id。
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
    for name, by_scale in ctx.relic_service.icon_feats.items():
        per[name] = max(_inliers_at_scale(*zone_feats[k], *by_scale[k])
                        for k in _UPSAMPLE_SCALES)
    order = sorted(per.items(), key=lambda kv: -kv[1])
    best_name, best_inliers = order[0]
    if best_inliers < min_inliers:
        return None, best_inliers

    dists = {n: cv2.compareHist(h, _zone_hist(zone), cv2.HISTCMP_BHATTACHARYYA)
             for n, h in ctx.relic_service.icon_hists.items()}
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
    未收录的角色(模板库先于角色录入更新)兜底返回模板名原串,不猜测。"""
    character = _CHARACTER_SERVICE.get_by_id(template_name)
    if character is not None:
        return character.cn
    base = re.sub(r'_skin\d+$', '', template_name)
    if base != template_name:
        character = _CHARACTER_SERVICE.get_by_id(base)
        if character is not None:
            return character.cn
    return template_name
