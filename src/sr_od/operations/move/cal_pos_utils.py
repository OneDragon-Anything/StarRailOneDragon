import concurrent.futures
import cv2
import numpy as np
import os
from cv2.typing import MatLike
from typing import List, Optional, Tuple

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.matcher.match_result import MatchResult, MatchResultList
from one_dragon.utils import cal_utils, cv2_utils, os_utils
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.sr_map import mini_map_utils
from sr_od.sr_map.large_map_info import LargeMapInfo
from sr_od.sr_map.mini_map_info import MiniMapInfo
from sr_od.sr_map.sr_map_def import Region

cal_pos_executor = concurrent.futures.ThreadPoolExecutor(thread_name_prefix='sr_od_cal_pos')

# 小地图缩放 = 小地图模板放大多少倍后能与大地图重合。角色静止时小地图显示最近、缩放最小；
# 疾跑稳定后显示变远、缩放最大。
MINI_MAP_SCALE_MIN: float = 1.00
MINI_MAP_SCALE_MAX: float = 1.35
# 步长 0.025:站着不动的 1.00 和疾跑稳定的 1.25 都正好落在档上;相邻 0.01 的两档选出的位置相同,再细没有收益
MINI_MAP_SCALE_STEP: float = 0.025


def get_mini_map_scale_list_full() -> list[float]:
    """
    小地图缩放的全部搜索档,从小到大。每一帧都要能搜到全范围:转向、变速会让缩放停在中途的任意一档上,
    不能按「已经跑了多久」推断它到了哪一档。
    """
    return [round(MINI_MAP_SCALE_MIN + MINI_MAP_SCALE_STEP * i, 3)
            for i in range(int(round((MINI_MAP_SCALE_MAX - MINI_MAP_SCALE_MIN) / MINI_MAP_SCALE_STEP)) + 1)]


# 掩码内大地图取值几乎不变的位移,归一化的除数趋近 0,分数不可信
MIN_VALID_SOURCE_VAR: float = 4 * 255 * 255
# 道路掩码法的各档结果里,置信度与最高的相差不到这个值的算并列,并列时优先取通过位置校验的
NEAR_TIE_CONFIDENCE_MARGIN: float = 0.01


class VerifyPosInfo:

    def __init__(self,
                 last_pos: Optional[Point] = None,
                 max_distance: Optional[float] = None,
                 line_p1: Optional[Point] = None,
                 line_p2: Optional[Point] = None,
                 max_line_distance: float = 20):
        """
        校验位置需要用的信息
        """
        self.last_pos: Point = last_pos  # 上一个点的位置
        self.max_distance: float = max_distance  # 可以接受的最大距离

        self.line_p1: Point = line_p1  # 当前移动直线的点1
        self.line_p2: Point = line_p2  # 当前移动直线的点2
        self.max_line_distance: float = max_line_distance  # 距离直线允许的最大的距离

    @property
    def yml_str(self) -> str:
        yml = ''

        if self.last_pos is not None:
            yml += f'last_pos: {self.last_pos}\n'

        if self.max_distance is not None:
            yml += f'max_distance: {self.max_distance}\n'

        if self.line_p1 is not None:
            yml += f'line_p1: {self.line_p1}\n'

        if self.line_p2 is not None:
            yml += f'line_p2: {self.line_p2}\n'

        return yml


def similar_result(result_list: List[MatchResult], least_result_cnt: int = 2) -> Optional[MatchResult]:
    """
    使用不同的匹配方法时只有较小几率会出现多个相同的错误结果,判断结果列表中是否有相似的结果,有的话就采用。
    least_result_cnt: 需要多少个结果相似,自己也算一个。
    """
    for r1 in result_list:
        if r1 is None:
            continue
        similar_cnt: int = 0
        for r2 in result_list:
            if r2 is None:
                continue
            if cal_utils.distance_between(r1.center, r2.center) < 5:
                similar_cnt += 1

        if similar_cnt >= least_result_cnt:
            return r1

    return None


def cal_character_pos(ctx: SrContext,
                      lm_info: LargeMapInfo, mm_info: MiniMapInfo,
                      lm_rect: Rect = None, show: bool = False,
                      retry_without_rect: bool = False,
                      verify: Optional[VerifyPosInfo] = None) -> Optional[MatchResult]:
    """
    根据小地图匹配大地图,判断当前的坐标。lm_rect: 大地图特定区域;retry_without_rect: 失败时是否去除特定区域
    进行全图搜索;show: 是否显示结果;verify: 校验结果需要的信息。
    """
    # 匹配结果 是缩放后的 offset 和宽高
    result: Optional[MatchResult] = None

    scale_list = get_mini_map_scale_list_full()
    r1 = None
    r2 = None
    r3 = None
    r4 = None

    if result is None:  # 使用模板匹配 用道路掩码的
        r1 = cal_character_pos_by_road_mask(ctx, lm_info, mm_info, lm_rect=lm_rect, scale_list=scale_list,
                                           show=show, verify=verify)
        if is_valid_result(r1, verify):
            result = r1

    if result is None:  # 看看有没有特殊点 使用特殊点倒推位置
        r2 = cal_character_pos_by_sp_result(ctx, lm_info, mm_info, lm_rect=lm_rect)
        if r2 is not None and (r2.template_scale > 1.3 or r2.template_scale < 0.9):  # 不应该有这样的缩放 放弃这个结果
            log.debug('特殊点定位使用的缩放比例不符合预期')
            pass
        else:
            result = r2

    if result is None:  # 使用模板匹配 用灰度图的
        r3 = cal_character_pos_by_gray(ctx, lm_info, mm_info, lm_rect=lm_rect, scale_list=scale_list, show=show)
        if is_valid_result(r3, verify):
            result = r3

    if result is None:  # 使用模板匹配 用原图的
        r4 = cal_character_pos_by_raw(ctx, lm_info, mm_info, lm_rect=lm_rect, scale_list=scale_list, show=show)
        if is_valid_result(r4, verify):
            result = r4

    if result is None:
        result = similar_result([r1, r2, r3, r4])

    if result is None:
        if lm_rect is not None and retry_without_rect:  # 整张大地图试试
            return cal_character_pos(ctx, lm_info, mm_info, show=show)
        else:
            return None

    if show:
        # result中是缩放后的宽和高
        cv2_utils.show_overlap(lm_info.raw, mm_info.raw,
                               result.x, result.y,
                               template_scale=result.template_scale,
                               win_name='overlap')

    log.debug('计算当前坐标为 %s 使用缩放 %.2f 置信度 %.2f', result.center, result.template_scale, result.confidence)

    return result


def cal_character_pos_by_gray(ctx: SrContext,
                              lm_info: LargeMapInfo, mm_info: MiniMapInfo,
                              lm_rect: Rect = None,
                              scale_list: List[float] = None,
                              show: bool = False) -> Optional[MatchResult]:
    """
    使用模板匹配在大地图上匹配小地图的位置,会对小地图进行缩放尝试,使用灰度图进行匹配。
    lm_rect: 圈定的大地图区域,传入后更准确;scale_list: 缩放比例;show: 是否显示调试结果。
    """
    source, lm_rect = cv2_utils.crop_image(lm_info.raw, lm_rect)
    source = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
    # 使用道路掩码
    mm_del_radio = mm_info.raw_del_radio
    template = cv2.cvtColor(mm_del_radio, cv2.COLOR_BGR2GRAY)

    mini_map_utils.init_road_mask_for_world_patrol(mm_info, another_floor=lm_info.region.another_floor)
    template_mask = mm_info.road_mask_with_edge

    target: MatchResult = template_match_with_scale_list(source, template, template_mask, scale_list, 0.3)

    if show:
        scale = target.template_scale if target is not None else 1
        template_usage = cv2_utils.scale_image(template, scale, copy=False)
        template_mask_usage = cv2_utils.scale_image(template_mask, scale, copy=False)
        cv2_utils.show_image(mm_del_radio, win_name='mini_map')
        cv2_utils.show_image(source, win_name='template_match_source')
        cv2_utils.show_image(cv2.bitwise_and(template_usage, template_usage, mask=template_mask_usage),
                             win_name='template_match_template')
        cv2_utils.show_image(template_mask, win_name='template_match_template_mask')

    if target is not None:
        offset_x = target.x + (lm_rect.x1 if lm_rect is not None else 0)
        offset_y = target.y + (lm_rect.y1 if lm_rect is not None else 0)
        return MatchResult(target.confidence, offset_x, offset_y, target.w, target.h, target.template_scale)
    else:
        return None


def cal_character_pos_by_raw(ctx: SrContext,
                             lm_info: LargeMapInfo, mm_info: MiniMapInfo,
                             lm_rect: Rect = None,
                             show: bool = False,
                             scale_list: List[float] = None,
                             match_threshold: float = 0.3) -> Optional[MatchResult]:
    """
    使用模板匹配在大地图上匹配小地图的位置,会对小地图进行缩放尝试。使用小地图原图——需要到这一步说明
    背景比较杂乱,因此道路掩码只使用中心点包含的连通块。lm_rect: 圈定的大地图区域,传入后更准确;
    scale_list: 缩放比例;match_threshold: 模板匹配的阈值;show: 是否显示调试结果。
    """
    source, lm_rect = cv2_utils.crop_image(lm_info.raw, lm_rect)
    # 使用道路掩码
    template = mm_info.raw_del_radio
    mini_map_utils.init_road_mask_for_world_patrol(mm_info, another_floor=lm_info.region.another_floor)
    template_mask = mm_info.road_mask_with_edge

    target: MatchResult = template_match_with_scale_list(source, template, template_mask,
                                                         scale_list, match_threshold)

    if show:
        scale = target.template_scale if target is not None else 1
        template_usage = cv2_utils.scale_image(template, scale, copy=False)
        template_mask_usage = cv2_utils.scale_image(template_mask, scale, copy=False)
        cv2_utils.show_image(mm_info.raw, win_name='mini_map')
        cv2_utils.show_image(source, win_name='template_match_source')
        cv2_utils.show_image(cv2.bitwise_and(template_usage, template_usage, mask=template_mask_usage),
                             win_name='template_match_template')
        cv2_utils.show_image(template_mask, win_name='template_match_template_mask')

    if target is not None:
        offset_x = target.x + (lm_rect.x1 if lm_rect is not None else 0)
        offset_y = target.y + (lm_rect.y1 if lm_rect is not None else 0)
        return MatchResult(target.confidence, offset_x, offset_y, target.w, target.h, target.template_scale)
    else:
        return None


def cal_character_pos_by_sp_result(ctx: SrContext,
                                   lm_info: LargeMapInfo, mm_info: MiniMapInfo,
                                   lm_rect: Rect = None) -> Optional[MatchResult]:
    """根据特殊点计算小地图在大地图上的位置。lm_rect: 圈定的大地图区域,传入后更准确。"""
    lm_sp_map = ctx.map_data.get_sp_type_in_rect(lm_info.region, lm_rect)
    if len(lm_sp_map) == 0:
        return None
    mini_map_utils.init_sp_mask_by_feature_match(ctx, mm_info, set(lm_sp_map.keys()))

    mm_height, mm_width = mm_info.raw.shape[:2]

    cal_pos_list = []

    for template_id, v in mm_info.sp_result.items():
        lm_sp = lm_sp_map.get(template_id) if template_id in lm_sp_map else []
        if len(lm_sp) == 0:
            continue
        for r in v:
            # 特殊点是按照大地图缩放比例获取的 因为可以反向将小地图缩放回人物静止时的大小
            mm_scale = 1 / r.template_scale
            x = r.x / r.template_scale
            y = r.y / r.template_scale
            # 特殊点中心在小地图上的位置
            cx = int(x + r.w // 2)
            cy = int(y + r.h // 2)
            scaled_width = int(mm_width / r.template_scale)
            scaled_height = int(mm_height / r.template_scale)

            # 通过大地图上相同的特殊点 反推小地图在大地图上的偏移量
            for sp in lm_sp:
                cal_x = sp.lm_pos.x - cx
                cal_y = sp.lm_pos.y - cy
                cal_pos_list.append(MatchResult(1, cal_x, cal_y, scaled_width, scaled_height, template_scale=mm_scale))

    if len(cal_pos_list) == 0:
        return None

    # 如果小地图上有个多个特殊点 则合并临近的结果 越多相同结果代表置信度越高
    merge_pos_list = []
    for pos_1 in cal_pos_list:
        merge = False
        for pos_2 in merge_pos_list:
            if cal_utils.distance_between(Point(pos_1.x, pos_1.y), Point(pos_2.x, pos_2.y)) < 10:
                merge = True
                pos_2.confidence += 1

        if not merge:
            merge_pos_list.append(pos_1)

    # 找出合并个数最多的 如果有合并个数一样的 则放弃本次结果
    target_pos = None
    same_confidence = False
    for pos in merge_pos_list:
        if target_pos is None:
            target_pos = pos
        elif pos.confidence > target_pos.confidence:
            target_pos = pos
            same_confidence = False
        elif pos.confidence == target_pos.confidence:
            same_confidence = True

    return None if same_confidence else target_pos


def cal_character_pos_by_road_mask(ctx: SrContext,
                                   lm_info: LargeMapInfo, mm_info: MiniMapInfo,
                                   lm_rect: Rect = None,
                                   show: bool = False,
                                   scale_list: List[float] = None,
                                   verify: VerifyPosInfo | None = None) -> Optional[MatchResult]:
    """
    使用模板匹配在大地图上匹配小地图的位置,会对小地图进行缩放尝试,使用处理过后的道路掩码图。
    不同缩放档常有两个得分几乎一样的位置,只差小数点后三位,哪个更高取决于数值误差;
    verify: 校验结果需要的信息,传入后这几个并列的位置里优先取通过校验的。
    lm_rect: 圈定的大地图区域,传入后更准确;scale_list: 缩放比例;show: 是否显示调试结果。
    """
    source, lm_rect = cv2_utils.crop_image(lm_info.mask, lm_rect)
    # 使用道路掩码
    mini_map_utils.init_road_mask_for_world_patrol(mm_info, another_floor=lm_info.region.another_floor)
    template = cv2.bitwise_or(mm_info.road_mask, mm_info.arrow_mask)  # 需要把中心补上
    template_mask = mm_info.circle_mask

    targets = road_mask_match_with_scale_list(source, template, template_mask, scale_list, 0.4)

    target: Optional[MatchResult] = None
    for item in targets:
        item.x += lm_rect.x1 if lm_rect is not None else 0
        item.y += lm_rect.y1 if lm_rect is not None else 0
        if target is None:
            target = item
        elif item.confidence < target.confidence - NEAR_TIE_CONFIDENCE_MARGIN:
            break
        if is_valid_result(item, verify):
            target = item
            break

    if show:
        scale = target.template_scale if target is not None else 1
        template_usage = cv2_utils.scale_image(template, scale, copy=False)
        template_mask_usage = cv2_utils.scale_image(template_mask, scale, copy=False)
        cv2_utils.show_image(mm_info.raw, win_name='mini_map')
        cv2_utils.show_image(source, win_name='template_match_source')
        cv2_utils.show_image(cv2.bitwise_and(template_usage, template_usage, mask=template_mask_usage),
                             win_name='template_match_template')
        cv2_utils.show_image(template_mask, win_name='template_match_template_mask')

    return target


def merge_road_mask(road_mask, edge_mask):
    mask = np.full(road_mask.shape, fill_value=127, dtype=np.uint8)
    mask[np.where(road_mask > 0)] = 0
    mask[np.where(edge_mask > 0)] = 255
    return mask


def _crop_center(image: MatLike, width: int, height: int) -> tuple[MatLike, int, int]:
    """
    取图片正中心 width×height 的一块,返回 (这一块, 这一块左上角在 image 里的 x, y)。
    小地图放大后超出原范围的边缘不参与匹配。
    """
    cx, cy = image.shape[1] // 2, image.shape[0] // 2
    sx, sy = cx - width // 2, cy - width // 2
    return image[sy:sy + height, sx:sx + width], sx, sy


class RoadMaskScaleMatcher:
    """
    道路掩码法专用的带掩码匹配:同一张大地图可走区域图,按缩放档给放大后的小地图打分。
    每一档的结果与 cv2.matchTemplate(TM_CCOEFF_NORMED, mask=...) 一致,但快得多:
    图像库的带掩码匹配每档要做多次相关,这里拆成每档两次无掩码的相关。

    分数是掩码内去均值的相关系数:
    sum(M·(S-μs)·(T-μt)) / sqrt(sum(M·(S-μs)²) · sum(M·(T-μt)²)),μs、μt 是大地图、模板各自在掩码内的均值。
    分子 = 255 * sum((T·M/255)·S) - μt·sum(M·S);大地图只有 0 和 255 两种取值,
    所以 sum(M·S²) = 255 * sum(M·S),大地图一侧只要一次与掩码的相关。

    只适用于单通道、取值只有 0 和 255 的大地图。灰度或彩色模板下与图像库的结果不同,不能用。

    :param source: 大地图可走区域图的裁剪,uint8 (H,W)
    :param template: 小地图的道路掩码,uint8 (h,w)
    :param template_mask: 小地图模板的掩码,uint8 (h,w),随 template 一起放大
    """

    def __init__(self, source: MatLike, template: MatLike, template_mask: MatLike):
        self._source: MatLike = source
        self._template: MatLike = template
        self._template_mask: MatLike = template_mask
        self._binary_source: bool = set(np.unique(source)) <= {0, 255}

    def match(self, scale: float, threshold: float) -> MatchResult | None:
        """
        一个缩放档上的最佳匹配,最高分不到 threshold 时返回 None。
        结果的 x,y 是放大后的小地图左上角在 source 里的位置,w,h 是放大后小地图的宽高。
        """
        width, height = self._template.shape[1], self._template.shape[0]
        t_scale = cv2_utils.scale_image(self._template, scale, copy=False)
        t, sx, sy = _crop_center(t_scale, width, height)
        m, _, _ = _crop_center(cv2_utils.scale_image(self._template_mask, scale, copy=False), width, height)

        # 模板乘掩码后缩到 uint8 能放下的范围
        weighted = ((t.astype(np.uint32) * m) + 127) // 255
        corr = cv2.matchTemplate(self._source, weighted.astype(np.uint8), cv2.TM_CCORR)

        m_f = m.astype(np.float64)
        t_f = t.astype(np.float64)
        n = m_f.sum()
        sum_mt = float((m_f * t_f).sum())
        mu_t = sum_mt / n
        var_t = float((m_f * t_f * t_f).sum()) - sum_mt * mu_t

        s1 = cv2.matchTemplate(self._source, m, cv2.TM_CCORR).astype(np.float64)
        square_sum = 255.0 * s1 if self._binary_source else \
            cv2.matchTemplate(self._source.astype(np.float32) ** 2, m.astype(np.float32),
                              cv2.TM_CCORR).astype(np.float64)
        num = 255.0 * corr - mu_t * s1
        var_s = square_sum - s1 * s1 / n

        den = np.sqrt(np.maximum(var_s, 0.0) * max(var_t, 0.0))
        score = np.full(corr.shape, -np.inf)
        valid = var_s > MIN_VALID_SOURCE_VAR
        np.divide(num, den, out=score, where=valid)
        flat = int(np.argmax(score))
        confidence = float(score.flat[flat])
        if confidence < threshold:
            return None
        y, x = divmod(flat, score.shape[1])
        return MatchResult(confidence, x - sx, y - sy, t_scale.shape[1], t_scale.shape[0], scale)


def road_mask_match_with_scale_list(source: MatLike, template: MatLike, template_mask: MatLike,
                                    scale_list: list[float], threshold: float) -> list[MatchResult]:
    """道路掩码法专用:按缩放档逐档匹配,返回各档过门槛的最佳结果,置信度从高到低。"""
    matcher = RoadMaskScaleMatcher(source, template, template_mask)
    results: list[MatchResult] = []
    for scale in scale_list:
        result = matcher.match(scale, threshold)
        if result is not None:
            results.append(result)
    results.sort(key=lambda item: item.confidence, reverse=True)
    return results


def template_match_with_scale_list(source: MatLike, template: MatLike, template_mask: MatLike,
                                   scale_list: list[float], threshold: float) -> MatchResult | None:
    """
    按缩放档逐档做图像库的带掩码匹配,返回过门槛的置信度最高的结果。
    灰度、彩色模板只能用这个:拆成无掩码相关的快速算法在非黑白模板上会选出别的位置。
    scale_list: 模板的缩放比例;threshold: 匹配阈值。
    """
    target: Optional[MatchResult] = None
    for scale in scale_list:
        result = template_match_with_scale(source, template, template_mask, scale, threshold)
        if result is not None and (target is None or result.confidence > target.confidence):
            target = result
    return target


def template_match_with_scale(source: MatLike, template: MatLike, template_mask: MatLike, scale: float,
                              threshold: float) -> MatchResult | None:
    """按一个缩放比例做图像库的带掩码匹配。scale: 模板的缩放比例;threshold: 匹配阈值。"""
    template_scale = cv2_utils.scale_image(template, scale, copy=False)
    template_mask_scale = cv2_utils.scale_image(template_mask, scale, copy=False)
    template_usage, sx, sy = _crop_center(template_scale, template.shape[1], template.shape[0])
    template_mask_usage, _, _ = _crop_center(template_mask_scale, template.shape[1], template.shape[0])

    result: MatchResultList = cv2_utils.match_template(source, template_usage,
                                                       mask=template_mask_usage, threshold=threshold,
                                                       only_best=True, ignore_inf=True)
    if result.max is not None:
        result.max.x -= sx
        result.max.y -= sy
        result.max.w = template_scale.shape[1]
        result.max.h = template_scale.shape[0]
        result.max.template_scale = scale

    return result.max


def sim_uni_cal_pos(
        ctx: SrContext,
        lm_info: LargeMapInfo, mm_info: MiniMapInfo,
        lm_rect: Rect = None, show: bool = False,
        verify: Optional[VerifyPosInfo] = None) -> Optional[MatchResult]:
    """
    根据小地图匹配大地图,判断当前的坐标,模拟宇宙中使用。lm_rect: 大地图特定区域;show: 是否显示结果;
    verify: 校验结果需要的信息。
    """
    # 匹配结果 是缩放后的 offset 和宽高
    result: Optional[MatchResult] = None

    scale_list = get_mini_map_scale_list_full()
    r1 = None
    r2 = None

    # 模拟宇宙中 不需要考虑特殊点
    # 模拟宇宙中 由于地图都是裁剪的 小地图缺块 不能直接使用道路掩码匹配（误报率非常高）

    if result is None:  # 使用模板匹配 灰度图
        r1 = sim_uni_cal_pos_by_gray(ctx, lm_info, mm_info, lm_rect=lm_rect, scale_list=scale_list, show=show)
        if is_valid_result(r1, verify):
            result = r1

    if result is None:  # 使用模板匹配 原图
        r2 = sim_uni_cal_pos_by_raw(ctx, lm_info, mm_info, lm_rect=lm_rect, scale_list=scale_list, show=show)
        if is_valid_result(r2, verify):
            result = r2

    if result is None:  # 如果两个结果相似 直接采纳
        result = similar_result([r1, r2])

    if result is None:
        return None

    scale = result.template_scale
    # 小地图缩放后中心点在大地图的位置 即人物坐标
    target = result.center

    if show:
        cv2_utils.show_overlap(lm_info.raw, mm_info.raw, result.x, result.y, template_scale=scale,
                               win_name='overlap')
        cv2_utils.show_image(lm_info.raw, MatchResult(1, result.center.x - 2, result.center.y - 2, 4, 4),
                             win_name='sim_uni_cal_pos_point')

    log.debug('计算当前坐标为 %s 使用缩放 %.2f 置信度 %.2f', target, scale, result.confidence)

    return result


def sim_uni_cal_pos_by_gray(ctx: SrContext,
                            lm_info: LargeMapInfo, mm_info: MiniMapInfo,
                            lm_rect: Rect = None,
                            show: bool = False,
                            scale_list: List[float] = None,
                            match_threshold: float = 0.3) -> Optional[MatchResult]:
    """
    使用模板匹配在大地图上匹配小地图的位置,会对小地图进行缩放尝试;使用模拟宇宙专用的道路掩码图 + 灰度图。
    lm_rect: 圈定的大地图区域,传入后更准确;scale_list: 缩放比例;match_threshold: 模板匹配的阈值;show: 是否显示调试结果。
    """
    source, lm_rect = cv2_utils.crop_image(lm_info.raw, lm_rect)
    source = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
    # 使用道路掩码
    template = cv2.cvtColor(mm_info.raw_del_radio, cv2.COLOR_BGR2GRAY)
    mini_map_utils.init_road_mask_for_sim_uni(mm_info)
    template_mask = mm_info.road_mask_with_edge  # 把白色边缘包括进来

    target: MatchResult = template_match_with_scale_list(source, template, template_mask, scale_list, match_threshold)

    if show:
        scale = target.template_scale if target is not None else 1
        template_usage = cv2_utils.scale_image(template, scale, copy=False)
        template_mask_usage = cv2_utils.scale_image(template_mask, scale, copy=False)
        cv2_utils.show_image(mm_info.raw_del_radio, win_name='mini_map')
        cv2_utils.show_image(mm_info.road_mask_with_edge, win_name='road_mask')
        cv2_utils.show_image(source, win_name='template_match_source')
        cv2_utils.show_image(cv2.bitwise_and(template_usage, template_usage, mask=template_mask_usage),
                             win_name='template_match_template')
        cv2_utils.show_image(template_mask, win_name='template_match_template_mask')

    if target is not None:
        offset_x = target.x + (lm_rect.x1 if lm_rect is not None else 0)
        offset_y = target.y + (lm_rect.y1 if lm_rect is not None else 0)
        return MatchResult(target.confidence, offset_x, offset_y, target.w, target.h, target.template_scale)
    else:
        return None


def sim_uni_cal_pos_by_raw(ctx: SrContext,
                           lm_info: LargeMapInfo, mm_info: MiniMapInfo,
                           lm_rect: Rect = None,
                           show: bool = False,
                           scale_list: List[float] = None,
                           match_threshold: float = 0.3) -> Optional[MatchResult]:
    """
    使用模板匹配在大地图上匹配小地图的位置,会对小地图进行缩放尝试;使用模拟宇宙专用的道路掩码图 + 原图。
    lm_rect: 圈定的大地图区域,传入后更准确;scale_list: 缩放比例;show: 是否显示调试结果。
    """
    source, lm_rect = cv2_utils.crop_image(lm_info.raw, lm_rect)
    # 使用道路掩码
    template = mm_info.raw_del_radio
    mini_map_utils.init_road_mask_for_sim_uni(mm_info)
    template_mask = mm_info.road_mask_with_edge

    target: MatchResult = template_match_with_scale_list(source, template, template_mask, scale_list, match_threshold)

    if show:
        scale = target.template_scale if target is not None else 1
        template_usage = cv2_utils.scale_image(template, scale, copy=False)
        template_mask_usage = cv2_utils.scale_image(template_mask, scale, copy=False)
        cv2_utils.show_image(mm_info.raw_del_radio, win_name='mini_map')
        cv2_utils.show_image(source, win_name='template_match_source')
        cv2_utils.show_image(cv2.bitwise_and(template_usage, template_usage, mask=template_mask_usage),
                             win_name='template_match_template')
        cv2_utils.show_image(template_mask, win_name='template_match_template_mask')

    if target is not None:
        offset_x = target.x + (lm_rect.x1 if lm_rect is not None else 0)
        offset_y = target.y + (lm_rect.y1 if lm_rect is not None else 0)
        return MatchResult(target.confidence, offset_x, offset_y, target.w, target.h, target.template_scale)
    else:
        return None


def is_valid_result_with_possible_pos(result: Optional[MatchResult],
                                      possible_pos: Optional[Tuple[int, int, float]],
                                      current_angle: Optional[float],
                                      pos_to_cal_angle: Optional[Point] = None) -> bool:
    """
    判断当前计算坐标是否合理。possible_pos: 可能位置,前两个为上一次的坐标,第三个为预估移动距离;
    current_angle: 当前人物朝向;pos_to_cal_angle: 用于计算朝向的位置,通常用移动的开始点比较好——
    可防止惯性撞怪导致的偏移(会产生横向移动、路程又短,计算的角度很可能大于 30)。
    """
    if result is None:
        return False
    if possible_pos is None:  # 无传入时不判断
        return True

    last_pos = Point(possible_pos[0], possible_pos[1])
    move_distance = possible_pos[2]
    next_pos = result.center

    dis = cal_utils.distance_between(last_pos, next_pos)
    if dis > move_distance * 1.1:
        log.debug('计算坐标 %s 与 当前坐标 %s 距离较远 %.2f 舍弃', next_pos, last_pos, dis)
        return False

    if current_angle is None:
        return True

    if pos_to_cal_angle is None:
        next_angle = cal_utils.get_angle_by_pts(last_pos, next_pos)
    else:
        next_angle = cal_utils.get_angle_by_pts(pos_to_cal_angle, next_pos)
    angle_delta = cal_utils.angle_delta(current_angle, next_angle)
    if dis > 5 and abs(angle_delta) > 40:
        log.debug('计算坐标 %s 的角度 %.2f 与 当前朝向 %.2f 相差较大 %.2f 舍弃',
                  next_pos, next_angle, current_angle, angle_delta)
        return False

    return True


def is_valid_result(result: MatchResult, verify: VerifyPosInfo) -> bool:
    """判断当前计算坐标是否合理。verify: 验证结果需要的信息。"""
    if result is None:
        return False
    if verify is None:
        return True

    last_pos = verify.last_pos
    next_pos = result.center
    dis = cal_utils.distance_between(last_pos, next_pos)
    if dis > verify.max_distance * 1.1:
        log.debug('计算坐标 %s 与 当前坐标 %s 距离较远 %.2f 舍弃', next_pos, last_pos, dis)
        return False

    if verify.line_p1 is not None and verify.line_p2 is not None:
        dis = cal_utils.distance_to_line(next_pos, verify.line_p1, verify.line_p2)
        if dis > 20:
            log.debug('计算坐标 %s 与 移动直线 ( %s %s )距离较远 %.2f 舍弃',
                      next_pos, verify.line_p1, verify.line_p2, dis)
            return False

    return True


def save_as_test_case_async(mm: MatLike, region: Region, verify: VerifyPosInfo):
    cal_pos_executor.submit(save_as_test_case, mm, region, verify)


def save_as_test_case(mm: MatLike, region: Region, verify: VerifyPosInfo):
    """保存成测试样例。mm: 小地图图片;region: 所属区域;verify: 验证信息。"""
    now = os_utils.now_timestamp_str()
    log.info('保存样例 %s %s', region.prl_id, now)
    base = os_utils.get_path_under_work_dir('.debug', 'cal_pos_fail',
                                            region.prl_id, now)

    cv2_utils.save_image(mm, os.path.join(base, 'mm.png'))

    with open(os.path.join(base, 'verify.yml'), 'w', encoding='utf-8') as file:
        file.write(verify.yml_str)

