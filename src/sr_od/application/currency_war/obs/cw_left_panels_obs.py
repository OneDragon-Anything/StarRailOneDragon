"""货币战争备战画面左侧浮动面板(银轨商店横幅 / 幻月游戏面板 / 欢愉横幅)的读法。
面板竖向堆叠、y 随羁绊面板布局浮动 → 每块面板以左段静态图案作在场识别锚(带内模板匹配),
文字读数一律按锚相对偏移带取:固定绝对带只在一种堆叠布局下成立,面板被顶到别的 y 就读错位。
只读不写状态;有文字识别,只在主线程跑。幻月面板只建了【愿力】规则的模板,另两种规则(经验 / 唱名)面板在场也读 present=False,
不代表缺席。胶囊 buyable 只回报胶囊在场性(False 不产出、统一 None),别当「现在买得起」用。
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils import cv2_utils
from one_dragon.utils.file_utils import get_project_root
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext


# ===== 左侧上下文入口浮动面板:锚相对读数(rail_shop / moon_game)=====

# 列车图案 TM 匹配阈值(与画面档「标识-银轨商店列车图案」阈值同口径,配合多尺度扫描使用)。
# 分离度:备战态在场帧命中 0.86-0.99,不在场帧最高 0.53,取 0.7 留余量。
_RAIL_TRAIN_TM_THR: float = 0.7

# 左侧横幅/面板图案 TM 多尺度扫描档:图案渲染尺度局间微变(约 2% 尺度差曾掉 0.16 分),固定单尺度不可靠。
# 扫描序 = 元组序,同分取先到档;幻月面板仍是单尺度标定(_MOON_PANEL_TM_THR),切多尺度需重标。
_BANNER_TM_SCALES: tuple[float, ...] = (0.94, 0.96, 0.98, 1.0, 1.02, 1.04, 1.06)

# 幻月面板图案 TM 匹配阈值(与画面档「标识-幻月游戏面板图案」阈值同口径,单尺度标定)。
# 分离度:面板在场帧命中 1.0,不在场帧带内最高 0.412。
_MOON_PANEL_TM_THR: float = 0.7

# 锚相对偏移带 (dx1, dy1, dx2, dy2):OCR 搜索框 = [ax+dx1, ay+dy1, ax+dx2, ay+dy2],
# (ax, ay) = 面板左段图案的模板匹配中心(1080p 绝对坐标,执行期现读)。
# 偏移在「横幅单独在场」与「幻月面板压横幅上方」两种堆叠布局下实测一致(差 ≤2px),其余布局未采样。

# 横幅「打开商店 ×N」OCR 搜索带,相对列车图案锚中心;必须先裁后 OCR 且 dx1 排除列车图案——
# 含图案的宽带(全图或先裁路径)都漏检「×N」小字行,余额读数靠它。
_RAIL_BANNER_OFF: tuple[int, int, int, int] = (80, -32, 200, 35)

# 「有商品可购买」胶囊条 OCR 搜索带,相对列车图案锚中心:胶囊紧贴横幅下方、跟着横幅浮动,
# 上界避开横幅自己的「×N」行。
_RAIL_CAPSULE_OFF: tuple[int, int, int, int] = (-45, 36, 140, 80)

# 幻月面板「等级 N/M」OCR 过滤带,相对幻月面板图案锚中心;走全图 OCR 按带过滤、不先裁——
# 先裁会掉细笔画数字,读出看似合法的错值。四界只做过滤用,样本只有「面板压横幅上方」一种布局。
_MOON_LEVEL_OFF: tuple[int, int, int, int] = (60, 4, 185, 42)

# 欢愉横幅图案 TM 匹配阈值(与画面档「标识-欢愉横幅图案」阈值同口径,多尺度口径同 _BANNER_TM_SCALES)。
# 分离度:在场帧命中 1.0,不在场帧最高 0.523(同带的幻月面板 / 列车图案各布局帧在内)。
_ELATION_BANNER_TM_THR: float = 0.7

_rail_train_gray: MatLike | None = None
_rail_train_loaded: bool = False


def _get_rail_train_gray() -> MatLike | None:
    """加载银轨商店横幅列车图案 TM 模板灰度图(模块级缓存,幂等,缺文件 → None)。
    模板 = 实帧裁片 128×62 列车图案(assets/template/cw_rail_shop_train/cw_rail_shop_train/raw.webp,
    与画面档「标识-银轨商店列车图案」template_id 同源)。
    通道口径:模板按 BGR 读入后转灰度,画面帧(RGB 口径)在 :func:`find_rail_shop_train` 里按同一组通道权重转灰度,两侧一致。
    """
    global _rail_train_gray, _rail_train_loaded
    if not _rail_train_loaded:
        _rail_train_loaded = True
        p = (get_project_root() / 'assets' / 'template'
             / 'cw_rail_shop_train' / 'cw_rail_shop_train' / 'raw.webp')
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _rail_train_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _rail_train_gray


_moon_panel_gray: MatLike | None = None
_moon_panel_loaded: bool = False


def _get_moon_panel_gray() -> MatLike | None:
    """加载幻月面板图案 TM 模板灰度图(模块级缓存,幂等,缺文件 → None)。
    模板 = 实帧裁片 104×52 面板左段小生物图案(assets/template/cw_moon_game_panel/cw_moon_game_panel/raw.webp,
    与画面档「标识-幻月游戏面板图案」template_id 同源)。
    读入走 ``cv2_utils.read_image``(RGB 口径),与传入的画面帧同口径转灰度。
    """
    global _moon_panel_gray, _moon_panel_loaded
    if not _moon_panel_loaded:
        _moon_panel_loaded = True
        p = (get_project_root() / 'assets' / 'template'
             / 'cw_moon_game_panel' / 'cw_moon_game_panel' / 'raw.webp')
        img = cv2_utils.read_image(str(p))
        _moon_panel_gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img is not None else None
    return _moon_panel_gray


_elation_banner_gray: MatLike | None = None
_elation_banner_loaded: bool = False


def _get_elation_banner_gray() -> MatLike | None:
    """加载欢愉横幅图案 TM 模板灰度图(模块级缓存,幂等,缺文件 → None)。
    模板 = 实帧裁片 118×54 红面具脸图案(assets/template/cw_elation_banner/cw_elation_banner/raw.webp,
    与画面档「标识-欢愉横幅图案」template_id 同源)。
    读入走 ``cv2_utils.read_image``(RGB 口径),与传入的画面帧同口径转灰度。
    """
    global _elation_banner_gray, _elation_banner_loaded
    if not _elation_banner_loaded:
        _elation_banner_loaded = True
        p = (get_project_root() / 'assets' / 'template'
             / 'cw_elation_banner' / 'cw_elation_banner' / 'raw.webp')
        img = cv2_utils.read_image(str(p))
        _elation_banner_gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img is not None else None
    return _elation_banner_gray


def anchor_relative_rect(ax: int, ay: int,
                         off: tuple[int, int, int, int]) -> Rect:
    """锚中心 + 相对偏移 → OCR 搜索框(1080p 绝对坐标;纯函数,离线可测)。
    off = (dx1, dy1, dx2, dy2),搜索框 = [ax+dx1, ay+dy1, ax+dx2, ay+dy2],四边夹到 1080p 画面内(越界框走先裁路径会裁出错区域)。
    """
    return Rect(max(0, ax + off[0]), max(0, ay + off[1]),
                min(1920, ax + off[2]), min(1080, ay + off[3]))


def find_tm_multiscale(crop: MatLike, tm: MatLike,
                       scales: tuple[float, ...]) -> tuple[float, int, int] | None:
    """带内裁片 × 模板多尺度 TM 全搜 → ``(score, cx, cy)``(crop 内坐标系)| None;纯函数,离线可测。
    输入 crop / tm 均为单通道灰度图,不产出图像。分数取全档最高,同分取先扫描到的档(= scales 元组序);
    cx/cy = 命中档模板中心在 crop 内的坐标;裁片小于某档模板时跳过该档,全档都裁不下 → None。
    """
    best: tuple[float, int, int] | None = None
    for s in scales:
        if s == 1.0:
            t = tm
        else:
            t = cv2.resize(tm, (max(8, int(tm.shape[1] * s)),
                                max(8, int(tm.shape[0] * s))),
                           interpolation=cv2.INTER_AREA)
        if crop.shape[0] < t.shape[0] or crop.shape[1] < t.shape[1]:
            continue
        _, max_val, _, max_loc = cv2.minMaxLoc(
            cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED))
        if best is None or max_val > best[0]:
            best = (max_val, max_loc[0] + t.shape[1] // 2, max_loc[1] + t.shape[0] // 2)
    return best


def find_rail_shop_train(screen: MatLike, rect: Rect) -> tuple[float, int, int] | None:
    """纯 CV 核心:列车图案带内多尺度 TM 匹配 → ``(score, cx, cy)`` | None(离线可测,无 ctx 依赖)。
    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像;转灰度用 ``COLOR_BGR2GRAY`` 的通道权重,
    模板按同一组权重转灰度(:func:`_get_rail_train_gray`),阈值按这一对标定。
    cx/cy = 匹配中心(1080p 绝对坐标),只作在场定位与锚相对偏移基准,不是开店点击点(开店点「打开商店」文本锚,别点菱形徽记)。
    """
    tm = _get_rail_train_gray()
    if tm is None:
        return None
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    best = find_tm_multiscale(crop, tm, _BANNER_TM_SCALES)
    if best is None or best[0] < _RAIL_TRAIN_TM_THR:
        return None
    return (best[0], rect.x1 + best[1], rect.y1 + best[2])


def find_moon_game_panel(screen: MatLike, rect: Rect) -> tuple[float, int, int] | None:
    """纯 CV 核心:幻月面板图案带内 TM 匹配 → ``(score, cx, cy)`` | None(离线可测,无 ctx 依赖)。
    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像;与模板(:func:`_get_moon_panel_gray`)同按 RGB 转灰度,两侧权重一致。
    cx/cy = 匹配中心(1080p 绝对坐标),只作在场定位与「等级」带锚偏移基准,不是点击点(面板点击行为未建档)。
    """
    tm = _get_moon_panel_gray()
    if tm is None:
        return None
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)
    crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.shape[0] < tm.shape[0] or crop.shape[1] < tm.shape[1]:
        return None
    _, max_val, _, max_loc = cv2.minMaxLoc(
        cv2.matchTemplate(crop, tm, cv2.TM_CCOEFF_NORMED))
    if max_val < _MOON_PANEL_TM_THR:
        return None
    return (max_val, rect.x1 + max_loc[0] + tm.shape[1] // 2,
            rect.y1 + max_loc[1] + tm.shape[0] // 2)


def parse_rail_shop_banner(results: list) -> tuple[int | None, int | None, int | None]:
    """横幅带 OCR 结果 → ``(balance, open_cx, open_cy)``(纯函数,离线可测);锚 = 「打开商店」文本条目。
    open_cx/open_cy = 锚条目 bbox 中心(1080p 绝对坐标)= 开店点击点(点文本即开面板);balance = 锚条目自带数字,两行渲染时取锚后第一条。
    无锚 → ``(None, None, None)``;锚在场但数字缺失 → ``(None, open_cx, open_cy)``,点击点与余额独立降级。
    """
    for i, r in enumerate(results):
        if '打开商店' not in (r.data or ''):
            continue
        c = r.center
        m = re.search(r'\d+', r.data)
        if m is not None:
            return int(m.group()), c.x, c.y
        for r2 in results[i + 1:]:
            m = re.search(r'\d+', r2.data or '')
            if m is not None:
                return int(m.group()), c.x, c.y
        return None, c.x, c.y
    return None, None, None


def _parse_rail_shop_buyable(texts: list[str]) -> bool | None:
    """胶囊带 OCR 文本 → 「有商品可购买」胶囊在场性:True = 读到;无 False ——「确无胶囊」与「OCR 失读」不可区分,统一 None。
    游戏内触发语义未收敛(现假设 = 商品池刚刷新出余额可负担的新商品),消费方勿当「现在买得起」用。
    """
    for t in texts:
        if '有商品可购买' in t:
            return True
    return None


def parse_moon_game_level(texts: list[str]) -> tuple[int, int] | None:
    """幻月面板「等级」文字带 OCR 文本 → ``(N, M)``(纯函数,离线可测);读不到 → None。
    只认「数字/数字」形态的条目,取第一条;没有 → None(不伪造、不拿单个数字顶替)。
    分子比分母大 = 分子前面多读了数字(如 79/80 读成 379/80),逐个去掉分子首位到不超过分母;只剩一位仍超过 = 读错,不取。
    """
    for t in texts:
        m = re.search(r'(\d+)\s*/\s*(\d+)', t or '')
        if m is None:
            continue
        digits, cap = m.group(1), int(m.group(2))
        while len(digits) > 1 and int(digits) > cap:
            digits = digits[1:]
        if int(digits) <= cap:
            return int(digits), cap
    return None


def read_rail_shop(ctx: SrContext, screen: MatLike) -> dict | None:
    """银轨商店入口域(纯读)→ dict {present, cx, cy, open_cx, open_cy, balance, buyable} | None。
    模板 / 画面档缺失 → None;present=False → 其余字段恒 None(入口不在场,横幅与胶囊一并缺席,短路两次 OCR)。
    横幅文字带 / 胶囊带按列车图案锚中心取锚相对偏移带;商店面板开启态横幅被面板盖住 → balance/open_cx/open_cy 为 None。
    """
    if _get_rail_train_gray() is None:
        return None
    train_rect = _area_rect(ctx, '标识-银轨商店列车图案')
    if train_rect is None:
        return None
    hit = find_rail_shop_train(screen, train_rect)
    if hit is None:
        return {'present': False, 'cx': None, 'cy': None,
                'open_cx': None, 'open_cy': None,
                'balance': None, 'buyable': None}
    _, cx, cy = hit
    balance, open_cx, open_cy = parse_rail_shop_banner(
        _ocr(ctx, screen, anchor_relative_rect(cx, cy, _RAIL_BANNER_OFF), crop_first=True))
    buyable = _parse_rail_shop_buyable(
        [r.data or '' for r in _ocr(ctx, screen, anchor_relative_rect(cx, cy, _RAIL_CAPSULE_OFF))])
    return {'present': True, 'cx': cx, 'cy': cy,
            'open_cx': open_cx, 'open_cy': open_cy,
            'balance': balance, 'buyable': buyable}


def read_moon_game(ctx: SrContext, screen: MatLike) -> dict | None:
    """幻月游戏面板域(纯读)→ dict {present, cx, cy, level} | None。
    模板 / 画面档缺失 → None;present=False → 其余字段恒 None;OCR 读不到 level → None(锚在场与读数独立降级,不拿锚在场顶替读数)。
    """
    if _get_moon_panel_gray() is None:
        return None
    panel_rect = _area_rect(ctx, '标识-幻月游戏面板图案')
    if panel_rect is None:
        return None
    hit = find_moon_game_panel(screen, panel_rect)
    if hit is None:
        return {'present': False, 'cx': None, 'cy': None, 'level': None}
    _, cx, cy = hit
    level = parse_moon_game_level(
        [r.data or '' for r in _ocr(ctx, screen, anchor_relative_rect(cx, cy, _MOON_LEVEL_OFF))])
    return {'present': True, 'cx': cx, 'cy': cy, 'level': level}


def find_elation_banner(screen: MatLike, rect: Rect) -> tuple[float, int, int] | None:
    """纯 CV 核心:欢愉横幅图案带内多尺度 TM 匹配 → ``(score, cx, cy)`` | None(离线可测,无 ctx 依赖)。
    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像;与模板(:func:`_get_elation_banner_gray`)同按 RGB 转灰度,两侧权重一致。
    cx/cy = 匹配中心(1080p 绝对坐标),只作在场定位,不是点击点(横幅点击行为未建档)。
    """
    tm = _get_elation_banner_gray()
    if tm is None:
        return None
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)
    crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    best = find_tm_multiscale(crop, tm, _BANNER_TM_SCALES)
    if best is None or best[0] < _ELATION_BANNER_TM_THR:
        return None
    return (best[0], rect.x1 + best[1], rect.y1 + best[2])


def read_elation_banner(ctx: SrContext, screen: MatLike) -> dict | None:
    """欢愉横幅域(纯读)→ dict {present, cx, cy} | None。
    模板 / 画面档缺失 → None;present=False → 其余字段恒 None。
    出现条件(待实机复核):激活羁绊「欢愉」(3 档)后,横幅出现在左栏横幅堆中部(幻月面板之下、开拓银轨横幅之上)。
    """
    if _get_elation_banner_gray() is None:
        return None
    rect = _area_rect(ctx, '标识-欢愉横幅图案')
    if rect is None:
        return None
    hit = find_elation_banner(screen, rect)
    if hit is None:
        return {'present': False, 'cx': None, 'cy': None}
    _, cx, cy = hit
    return {'present': True, 'cx': cx, 'cy': cy}
