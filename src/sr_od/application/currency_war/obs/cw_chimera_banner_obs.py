"""奇兽花园横幅的读法(纯读,不写对局状态;形态照 ``cw_left_panels_obs.py``)。

备战画面左上角的奇兽花园横幅(羁绊「奇兽花园」到 3 档并完成首次招聘后出现)是奇美拉
玩法的决策核心面板:已招哪些奇美拉、各几星、奇美能量 N/M、能量条亮段。横幅**位置固定**
(同一局内多帧差分外接一致),全部读数在画面档的固定区域上实测,代码里没有坐标常量——
区域坐标单一真相源 = 画面档「货币战争-备战」的 ``区域-奇兽花园横幅`` / ``区域-奇兽花园
槽位-1..4`` / ``区域-奇兽花园能量文字`` / ``区域-奇兽花园能量条``。

按线程规矩拆成两半(``cw_observe_full.py`` 模块说明:读文字的留主线程,工作线程只放纯计算):

- 纯 CV 半 :func:`read_chimera_banner_cv`:板色、槽位逐格证据、已招/空、名字、星级、
  能量条。零文字识别,挂进 ``read_prep_frame`` 并行段的「认图标和图案」那一路。
- 文字半 :func:`read_chimera_energy_text`:右下角「N/M」带先裁后 OCR。在
  ``read_prep_frame`` 收尾、主线程调,以 CV 半的 ``board_ok`` 为门(横幅不在场的帧零
  OCR 付出);不进 ``read_text_signals``(它拿不到 CV 半结果)。

两源由合成纯函数 :func:`merge_chimera_garden` 合成 ``chimera_garden`` 字典——``present`` /
``layout`` / ``slots`` 的**唯一判定点**在这里,调用方(``read_prep_frame`` 收尾)只调它。

识别机制的取舍(design §2.7,这里只留结论与边界):

- **在场性 = 合取**:板色占比单独用会被别的青绿色面板命中(星徽秘典浮层 0.44、商店开帧
  0.27 都过线);N/M 单独用会被约 1/13 的斜杠失读误判缺席;槽位证据单独用在「2 格以上
  是库里没有的暗色物种」时会缺席。三者取「板色 且(槽位证据≥3 或 N/M 读到)」,每条
  失效路径都有另一条兜住。
- **槽位用固定几何逐位证据,不用圆检测数数**:横幅左下的吉祥物装饰与紧贴第 4 格的
  N/M 白字是稳定的假圆源,Hough 只有一组参数能数出 4。圆心 = 槽位区域左缘 +26、
  顶 +23(画面档区域 = 圆 ±23 与星带的并集,建档时的实测口径)。
- **星级用小模板峰计数,不用色块连通域**:两颗星连体是一块、第 4 格星在圆心正下方
  (不在左下象限)、橙棕头像自身的橙黄域比星大 4 倍,各自否定色块法。
- **能量两源不仲裁**:N/M 文字与能量条亮段都是一帧内直接读数,对不上时照实各报各的,
  「信谁」的判断归消费方。
- **只见过选择卡图标的物种不入库**(画饼王/工作狂/金币):跨显示尺寸(112px→46px)
  匹配在现有素材上得不到可用分,入库等于把未验证的模板当可信读数,宁可 ``name=None``。

通道口径:画面帧(RGB 三通道,框架截图口径)与模板(``cv2_utils.read_image`` 读入的 RGB)
各自转灰度/HSV 后进 OpenCV;本模块不产出图像文件。标定集与阈值出处 = 测试仓归档帧
(注释只引测试仓文件名,见各常量注释与 ``sr-od-test/test/sr_od/application/currency_war/
obs/test_cw_chimera_banner_obs.py``)。
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.utils import cv2_utils
from one_dragon.utils.file_utils import get_project_root
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
)
from sr_od.application.currency_war.obs.cw_left_panels_obs import (
    _BANNER_TM_SCALES,
    find_tm_multiscale,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 头像模板 id → 游戏内真名(名字表的规范形;已实机确证的横幅位物种只这 4 种)。
#: 注意「胶糖卷」是规范写法——OCR 在别处会把它读成「胶糖巻」(巻 = 日文汉字),
#: 本表的名字来自模板 id 映射、不经 OCR,消费侧拿本表名字与 OCR 文本比对时自己做
#: 巻/卷 变体容错。候实机补的物种(猫咪神偷/燕麦粥/车厘比斯/画饼王/工作狂/金币)
#: 不入库不进映射,横幅位实机遇到后裁片入库 + 加一行。
_AVATAR_NAMES: dict[str, str] = {
    'cw_chimera_nunus': '努努斯',
    'cw_chimera_gulu_yuer': '咕噜鱼儿',
    'cw_chimera_jiao_tang_juan': '胶糖卷',
    'cw_chimera_mi_guo_geng': '蜜果羹',
}

#: 备战画面档里本线 7 个区域的 area 名(缺任一 = 识别域未就绪,整键 None)。
_AREA_BANNER: str = '区域-奇兽花园横幅'
_AREA_SLOT_PREFIX: str = '区域-奇兽花园槽位-'
_AREA_ENERGY_TEXT: str = '区域-奇兽花园能量文字'
_AREA_ENERGY_BAR: str = '区域-奇兽花园能量条'

#: 圆心相对槽位区域的偏移:圆心 = 区域左缘 +26、顶 +23(建档口径:区域 = 圆 ±23
#: 与星带 x∈[圆心−26, 圆心+14] 的并集,y 到圆心+22)。
_SLOT_CIRCLE_DX: int = 26
_SLOT_CIRCLE_DY: int = 23

# 板色:横幅青绿色底的 HSV 区间与占比阈值。分离度(测试仓归档帧,同阈值口径):
# 在场 6 帧 0.25~0.26,不在场备战帧 0.05;星徽秘典浮层帧 bench_star_tome_slot6_selected
# 0.44、商店开帧 0.27 也会过线——板色只是合取的一路,单独不特异。
# 标定与回归:测试仓 test_cw_chimera_banner_obs.py。
_BOARD_HSV_RANGE: tuple[tuple[int, int, int], tuple[int, int, int]] = ((70, 80, 80), (100, 255, 255))
_BOARD_RATIO_THR: float = 0.2

# 爪印(空位)模板匹配阈值,多尺度 {0.9, 1.0, 1.1} 无掩码灰度匹配取最高分。分离度
# (局 51 在场帧 × 4 槽位,横幅内):空位格 0.95~1.00,已招格 0.44~0.49;不在场帧
# 同位置最高 0.56(均在阈值一侧留 0.19 以上余量)。
_PAW_TM_THR: float = 0.75
_PAW_TM_SCALES: tuple[float, ...] = (0.9, 1.0, 1.1)

# 头像模板匹配阈值与次高分差,多尺度档沿用左栏面板的 :data:`cw_left_panels_obs.
# _BANNER_TM_SCALES`(同一套匹配函数 ``find_tm_multiscale``)。分离度(横幅位原生
# 裁片 r=20 交叉实测):同种跨帧 0.956~0.999,异种最高 0.73~0.83;阈值 0.9 + 差
# 0.08 = 同种留 0.056 余量、异种距 0.07;过线但差不足 = 分不开 → name=None。
_AVATAR_TM_THR: float = 0.9
_AVATAR_MARGIN: float = 0.08

# 有色兜底:空位圆内(r=16)饱和度均值阈值。分离度(测试仓归档帧):横幅内空位
# 25~35,已招格 55~128;星徽秘典浮层帧同位置 46~186——阈值取 50,浮层帧的 46/47
#: 落到阈值之下(它板色过线,若第三路放行会凑足 4 格证据误判在场;185/186 两格
#: 只贡献 2 格证据 <3,N/M 也读不到 → 该帧 present=False,见不在场帧族断言)。
#: 饱和度只能配合板色门用,不能单独当在场证据(合取规则已保证)。
_OCCUPIED_SAT_THR: float = 50
_OCCUPIED_SAT_R: int = 16

# 星标小模板匹配阈值,单尺度(模板原生尺寸)。设计初值的多尺度 {0.95,1.0,1.05}
#: 在归档帧上复测被否:0.95 档把空位爪印圆环打出 0.66~0.76 的假峰(高于真峰下界),
#: 单尺度分离度反而最好——真峰 0.66~1.00(「2星2颗」两峰 x 相距 11,NMS 分峰),
#: 干扰峰 ≤0.59(已招格内与空位格同测);阈值取区间 (0.59, 0.66) 中点偏下。
#: 星带 = 圆下缘 y∈[圆心+8, 圆心+24)、x∈[圆心−26, 圆心+14]:下界收到 +24(含)
#: 是复测修正——设计初值圆心+22 把星块底行切出带外,咕噜鱼儿格真峰从 0.66 掉到
#: 0.62(低于阈值);多出的 y=315 一行是亮黄段顶行,归档帧(含「第 2 格已招 ∧ 段 1
#: 亮」形态=「2星2颗」)未见假峰,实机验证 4.2 按设计 §2.5 专测一次。第 4 格星在
#: 圆心正下方,带不设象限限制。3 星及以上排布无样本,峰计数可能少数(已知边界)。
_STAR_TM_THR: float = 0.63
_STAR_NMS_RADIUS: int = 8
_STAR_MIN_GAP: int = 10
_STAR_BAND_TOP: int = 8     # 星带顶 = 圆心 y + 8
_STAR_BAND_BOTTOM: int = 24  # 星带底(不含)= 圆心 y + 24

# 能量条亮段(亮黄)HSV 区间。分离度(测试仓归档帧,亮段连通域数逐帧与 N/M 的 n
# 一致:「1只3of4」3、「1只2of4斜杠失读」2、「2星2颗」1、全暗帧 0)。
_LIT_SEG_HSV_RANGE: tuple[tuple[int, int, int], tuple[int, int, int]] = ((18, 150, 200), (35, 255, 255))
# 能量条段数读法 = 列灰度剖面的「段台地游程」计数(不用深灰 HSV 连通域:暗段核的
# 亮度随条状态变——全暗条台地 V≈43、半亮条的未充能段 V≈92,单一 HSV 区间在两种
# 条态下连通域数都不等于段数)。段与段之间是 V<20 的黑色缺口,段台地 V≥25:
# 取条核心行(区域顶 +5..+14)的列均值,<20 切分、≥25 成段、游程宽 ≥12 才算段
#: (滤掉边缘过渡噪声);分析窗 x 收到区域左缘 +144——右缘再往右是「N/M」白字
#: (能量文字区从 x546 起,字的像素会混进条区域右端),实测窗收 here 后 5 张在场帧
#: 段数全对(4/4/4/3;「2星2颗」=3 为当帧实况,设计 §2.6 对该帧无 bar 断言)。
# 标定与回归:测试仓 test_cw_chimera_banner_obs.py 的 7 帧端到端断言。
_BAR_PROFILE_TOP: int = 5      # 剖面行:区域顶 +5
_BAR_PROFILE_BOTTOM: int = 14  # 剖面行:区域顶 +14(不含)
_BAR_RUN_MIN_WIDTH: int = 12   # 段游程最小宽度(px)
_BAR_RUN_HI: int = 25          # 列均值 ≥ 此值 = 台地内
_BAR_RUN_LO: int = 20          # 列均值 < 此值 = 缺口(切分)
_BAR_WINDOW_W: int = 144       # 分析窗宽(px,从区域左缘起;避开右端 N/M 白字)

_paw_gray: MatLike | None = None
_paw_loaded: bool = False
_star_gray: MatLike | None = None
_star_loaded: bool = False
_avatar_grays: dict[str, MatLike] = {}
_avatar_loaded: bool = False


def _load_template_gray(tid: str) -> MatLike | None:
    """按模板 id 读 raw.webp 并转灰度(缺文件 → None)。RGB 读入,RGB 转灰度。"""
    p = (get_project_root() / 'assets' / 'template' / tid / tid / 'raw.webp')
    if not p.is_file():
        return None
    img = cv2_utils.read_image(str(p))
    return None if img is None else cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)


def _get_paw_gray() -> MatLike | None:
    """爪印模板灰度(模块级缓存,幂等;并发安全写法同 ``cw_left_panels_obs`` 的模板缓存)。"""
    global _paw_gray, _paw_loaded
    if not _paw_loaded:
        _paw_loaded = True
        _paw_gray = _load_template_gray('cw_chimera_paw')
    return _paw_gray


def _get_star_gray() -> MatLike | None:
    """星标模板灰度(模块级缓存,同 :func:`_get_paw_gray` 手法)。"""
    global _star_gray, _star_loaded
    if not _star_loaded:
        _star_loaded = True
        _star_gray = _load_template_gray('cw_chimera_star')
    return _star_gray


def _get_avatar_grays() -> dict[str, MatLike]:
    """头像模板库灰度 {模板 id: 灰度}(模块级缓存,幂等;缺文件的模板跳过)。"""
    global _avatar_grays, _avatar_loaded
    if not _avatar_loaded:
        _avatar_loaded = True
        for tid in _AVATAR_NAMES:
            g = _load_template_gray(tid)
            if g is not None:
                _avatar_grays[tid] = g
    return _avatar_grays


def _hsv_ratio(screen: MatLike, rect, rng: tuple[tuple[int, int, int], tuple[int, int, int]]) -> float:
    """区域内的 HSV 区间命中占比(纯计算)。输入 screen 为 RGB 三通道帧。"""
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    lo, hi = np.array(rng[0], np.uint8), np.array(rng[1], np.uint8)
    mask = cv2.inRange(hsv, lo, hi)
    return float(np.count_nonzero(mask)) / float(mask.size) if mask.size else 0.0


def _circle_sat_mean(hsv: MatLike, cx: int, cy: int, r: int) -> float:
    """圆内饱和度均值(纯计算;``hsv`` 为整帧 HSV,先裁圆外接方再取圆内,不整帧建掩码)。"""
    half = r + 1
    crop = hsv[max(0, cy - half):cy + half, max(0, cx - half):cx + half]
    if crop.size == 0:
        return 0.0
    h, w = crop.shape[:2]
    ccx = cx - max(0, cx - half)   # 裁到画面边缘时圆心在裁片内平移
    ccy = cy - max(0, cy - half)
    yy, xx = np.ogrid[:h, :w]
    m = (xx - ccx) ** 2 + (yy - ccy) ** 2 <= r * r
    vals = crop[..., 1][m]
    return float(vals.mean()) if vals.size else 0.0


def _count_star_peaks(band_gray: MatLike, tm: MatLike) -> int:
    """星带灰度图 × 星模板 → 过阈峰数(NMS 半径 8px,保留峰中心 x 间距 ≥ 10px)。

    通道口径:输入 band 与 tm 均为单通道灰度图。纯函数,离线可测。
    先按分取峰(NMS:取当前最高分峰,把它周围 8px 半径抹掉,重复),再按
    ``_STAR_TM_THR`` 过线 + 两两 x 间距 ≥ ``_STAR_MIN_GAP`` 收尾(低分峰让位)。
    """
    kept: list[tuple[float, int]] = []   # (score, 峰中心 x)
    rr = band_gray.copy()
    tw, th = tm.shape[1], tm.shape[0]
    if rr.shape[0] < th or rr.shape[1] < tw:
        return 0
    res = cv2.matchTemplate(rr, tm, cv2.TM_CCOEFF_NORMED)
    while True:
        _, v, _, loc = cv2.minMaxLoc(res)
        if v < _STAR_TM_THR:
            break
        kept.append((float(v), loc[0] + tw // 2))
        x0 = max(0, loc[0] - _STAR_NMS_RADIUS)
        x1 = min(res.shape[1], loc[0] + _STAR_NMS_RADIUS + 1)
        y0 = max(0, loc[1] - _STAR_NMS_RADIUS)
        y1 = min(res.shape[0], loc[1] + _STAR_NMS_RADIUS + 1)
        res[y0:y1, x0:x1] = -1.0
        if len(kept) >= 6:   # 单格星数上限护栏:4 格形态最多 2 颗,防噪声死循环
            break
    kept.sort(key=lambda t: -t[0])
    final: list[int] = []
    for _s, x in kept:
        if all(abs(x - px) >= _STAR_MIN_GAP for px in final):
            final.append(x)
    return len(final)


def _judge_slot(gray: MatLike, hsv: MatLike, cx: int, cy: int) -> dict:
    """一个槽位的逐格判定 → ``{slot, occupied, name, star}``(纯计算)。

    判定序(先特异后兜底):爪印高分 → 空位;头像库最高分过线 → 已招
    (次高分差足 = 认出名字,差不足 = 分不开 name=None);圆内饱和度过线 →
    已招但库里没有(或没入库的物种);都不中 = 本格判不出(occupied=None)。
    星级只在已招格做:星带内峰计数,0 个或判不出格 → None。

    ``gray`` / ``hsv`` = 整帧的单次颜色空间转换(调用方 ``read_chimera_banner_cv``
    每帧各转一次,本函数先裁后用,热路径零重复转换);
    ``slot`` = 槽号(横幅内从左到右 1 基,画面档「区域-奇兽花园槽位-N」的 N,
    由调用方按下标 +1 填);``occupied`` 取值时机 = 本帧现读。
    """
    occupied: bool | None = None
    name: str | None = None
    # 爪印:槽位圆外扩 4px 的方形裁片内多尺度匹配(模板 26×26,裁片 54×54,
    # 有搜索余量;与爪印分离度实测同口径)。
    paw = _get_paw_gray()
    if paw is not None:
        r = paw.shape[0] // 2 + 14
        crop = gray[max(0, cy - r):cy + r, max(0, cx - r):cx + r]
        best = find_tm_multiscale(crop, paw, _PAW_TM_SCALES)
        if best is not None and best[0] >= _PAW_TM_THR:
            occupied = False
    if occupied is None:
        # 头像库:圆内 r=20 方形裁片对模板(入库裁片就是 r=20,同尺寸),
        # 无掩码灰度多尺度,取最高与次高分(最高分模板 id 就地记下,判名
        # 直接复用,不重跑匹配套)。
        half = 20
        crop = gray[max(0, cy - half):cy + half, max(0, cx - half):cx + half]
        best_tid: str | None = None
        best_v = -1.0
        second_v = -1.0
        for tid, g in _get_avatar_grays().items():
            hit = find_tm_multiscale(crop, g, _BANNER_TM_SCALES)
            if hit is None:
                continue
            if hit[0] > best_v:
                second_v = best_v
                best_v, best_tid = hit[0], tid
            elif hit[0] > second_v:
                second_v = hit[0]
        if best_v >= _AVATAR_TM_THR:
            occupied = True
            if second_v < 0 or best_v - second_v >= _AVATAR_MARGIN:
                name = _AVATAR_NAMES.get(best_tid)
            # 最高过线但与次高分差不足 = 分不开 → name 保持 None
        elif _circle_sat_mean(hsv, cx, cy, _OCCUPIED_SAT_R) >= _OCCUPIED_SAT_THR:
            # 有色兜底:库里没有(或没入库)的有色物种。
            occupied = True
    star: int | None = None
    if occupied is True:
        stm = _get_star_gray()
        if stm is not None:
            band = gray[cy + _STAR_BAND_TOP:cy + _STAR_BAND_BOTTOM,
                        max(0, cx - 26):cx + 14]
            n = _count_star_peaks(band, stm)
            star = n if n > 0 else None
    return {'slot': 0, 'occupied': occupied, 'name': name, 'star': star}


def _count_bar_runs_bar_lit(screen: MatLike, rect) -> int:
    """能量条亮段(亮黄)连通域数(纯计算;screen 为 RGB 三通道帧)。"""
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x1 + _BAR_WINDOW_W]
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    lo, hi = np.array(_LIT_SEG_HSV_RANGE[0], np.uint8), np.array(_LIT_SEG_HSV_RANGE[1], np.uint8)
    mask = cv2.inRange(hsv, lo, hi)
    n, _ = cv2.connectedComponents(mask)
    return n - 1   # 下标 0 是背景


def _count_bar_runs(screen: MatLike, rect) -> int:
    """能量条段数 = 列灰度剖面的段台地游程数(纯计算;口径见 ``_BAR_PROFILE_*`` 注释)。

    通道口径:输入 screen 为 RGB 三通道帧。
    """
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x1 + _BAR_WINDOW_W]
    g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    col = g[_BAR_PROFILE_TOP:_BAR_PROFILE_BOTTOM, :].mean(axis=0)
    runs = 0
    start: int | None = None
    for i, v in enumerate(col):
        if v >= _BAR_RUN_HI and start is None:
            start = i
        elif v < _BAR_RUN_LO and start is not None:
            if i - start >= _BAR_RUN_MIN_WIDTH:
                runs += 1
            start = None
    if start is not None and len(col) - start >= _BAR_RUN_MIN_WIDTH:
        runs += 1
    return runs


def read_chimera_banner_cv(ctx: SrContext, screen: MatLike) -> dict | None:
    """奇兽花园横幅的纯 CV 半(纯读,零文字识别)→ dict | None。

    画面档缺本线任一区域(横幅/4 槽位/能量条)→ None(识别域未就绪,整键 None,
    同 ``rail_shop`` 惯例)。返回::

        {'board_ok': bool,       # 板色占比过线(在场性合取的一路)
         'slot_evidence_n': int, # occupied 非 None 的格数(爪印/头像/有色三路都算)
         'slots': [逐格 dict] | None,   # board_ok 为假 → None
         'bar': {'segments': int, 'lit': int} | None}   # 一段都没有 → None

    纯计算,可在工作线程跑(``cw_observe_full`` 线程规矩:工作线程只放纯计算)。
    """
    rects: list = []
    banner_rect = _area_rect(ctx, _AREA_BANNER)
    if banner_rect is None:
        return None
    for i in range(1, 5):
        r = _area_rect(ctx, f'{_AREA_SLOT_PREFIX}{i}')
        if r is None:
            return None
        rects.append(r)
    bar_rect = _area_rect(ctx, _AREA_ENERGY_BAR)
    if bar_rect is None:
        return None
    board_ok = _hsv_ratio(screen, banner_rect, _BOARD_HSV_RANGE) >= _BOARD_RATIO_THR
    slots: list[dict] | None = None
    slot_evidence_n = 0
    bar: dict | None = None
    if board_ok:
        # 整帧颜色空间各转一次(gray / HSV),槽位判定先裁后用——热路径零重复转换。
        gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)
        hsv = cv2.cvtColor(screen, cv2.COLOR_RGB2HSV)
        slots = []
        for i, r in enumerate(rects, start=1):
            d = _judge_slot(gray, hsv, r.x1 + _SLOT_CIRCLE_DX, r.y1 + _SLOT_CIRCLE_DY)
            d['slot'] = i
            if d['occupied'] is not None:
                slot_evidence_n += 1
            slots.append(d)
        lit = _count_bar_runs_bar_lit(screen, bar_rect)
        segs = _count_bar_runs(screen, bar_rect)
        if lit + segs > 0:
            bar = {'segments': segs, 'lit': lit}
    return {'board_ok': board_ok, 'slot_evidence_n': slot_evidence_n,
            'slots': slots, 'bar': bar}


def parse_energy_texts(texts: list[str]) -> dict | None:
    """「N/M」带 OCR 文本 → ``{'n': int, 'm': int}`` | None(纯函数,离线可测)。

    只认「数字/数字」形态,取第一条;其余形态(含「2/4」被读成「214」这类斜杠
    失读,约 1/13 帧)一律 None——**不做规则修复**:把三位数拆成 a/1b 会把别的
    错读修成假值。
    """
    for t in texts:
        m = re.search(r'(\d+)\s*/\s*(\d+)', t or '')
        if m is not None:
            return {'n': int(m.group(1)), 'm': int(m.group(2))}
    return None


def read_chimera_energy_text(ctx: SrContext, screen: MatLike) -> dict | None:
    """横幅右下角「N/M」带 → ``{'n': int, 'm': int}`` | None(纯读;要 OCR,只在主线程调)。

    画面档「区域-奇兽花园能量文字」先裁后 OCR(小字带,全图识别路径漏检,先例 =
    银轨商店余额行);解析 = :func:`parse_energy_texts`。
    """
    rect = _area_rect(ctx, _AREA_ENERGY_TEXT)
    if rect is None:
        return None
    return parse_energy_texts([r.data or '' for r in _ocr(ctx, screen, rect, crop_first=True)])


def merge_chimera_garden(cv: dict | None, text: dict | None) -> dict | None:
    """合成 ``chimera_garden`` 字典(纯函数;``present`` / ``layout`` / ``slots`` 的唯一判定点)。

    - ``cv is None``(画面档缺区域)→ None(键值为 None,不是键不出现——键集恒定,
      同屏 ``rail_shop`` 先例);
    - ``present = cv.board_ok and (cv.slot_evidence_n >= 3 or text is not None)``;
    - ``present=False`` → ``slots`` / ``energy`` / ``bar`` 恒 None(横幅不在场没有
      槽位读数;``layout='known'`` / ``capacity=4`` 恒已知——几何由画面档给出);
    - ``present=True`` → ``slots`` 原样(``occupied=None`` 留在格上,不回退整份)、
      ``energy = text``、``bar = cv.bar``。能量两源对不上时照实各报各的,不取舍。

    :param cv: :func:`read_chimera_banner_cv` 的返回。
    :param text: :func:`read_chimera_energy_text` 的返回。
    """
    if cv is None:
        return None
    present = bool(cv.get('board_ok')) and (cv.get('slot_evidence_n', 0) >= 3
                                            or text is not None)
    if not present:
        return {'present': False, 'layout': 'known', 'capacity': 4,
                'slots': None, 'energy': None, 'bar': None}
    return {'present': True, 'layout': 'known', 'capacity': 4,
            'slots': cv.get('slots'), 'energy': text, 'bar': cv.get('bar')}
