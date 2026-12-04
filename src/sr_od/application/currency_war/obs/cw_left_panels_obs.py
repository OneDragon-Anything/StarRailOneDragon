"""货币战争备战家族画面左侧浮动面板的读法(``rail_shop`` / ``moon_game`` / ``elation_banner``)。

备战画面左侧的上下文入口面板(开拓银轨商店横幅 / 幻月游戏面板 / 欢愉横幅)竖向堆叠,
y 位置随羁绊面板布局浮动,谁压在谁上面、谁在不在场都随局变 → 每块面板以**左段静态图案**
作在场识别锚(带内模板匹配,纯 CV 核心 :func:`find_rail_shop_train` /
:func:`find_moon_game_panel` / :func:`find_elation_banner`;搜索域 = 画面档「标识-银轨商店
列车图案」/「标识-幻月游戏面板图案」/「标识-欢愉横幅图案」带状 pc_rect,带内全搜而非定点),
面板上的文字读数(等级 / 打开商店 / 余额 / 胶囊)**一律按锚相对偏移带**取
(:func:`anchor_relative_rect`,偏移常量住 :data:`_RAIL_BANNER_OFF` 一族):固定绝对带只在
一种堆叠布局下成立,面板被另一块顶到别的 y 就读错位。

三个读法函数(:func:`read_rail_shop` / :func:`read_moon_game` / :func:`read_elation_banner`)
由备战画面的识别链调用,这里只管读、不写对局状态。读法里有文字识别,只在主线程跑。

**银轨商店入口(``rail_shop``)**:「在场性 + 在场定位 + 开店点击点 + 余额 + 胶囊在场性」。
开店点击点 = 横幅「打开商店」文本 OCR 锚中心(:func:`parse_rail_shop_banner`,横幅 = 入口
按钮区,点文本即开面板;菱形徽记锚定羁绊面板行位置浮动,不可当点击锚)—— 用户现场指导
定谳:识别对列车图案做模板匹配、开店点「打开商店」文本,别点菱形徽记。横幅文字带
**先裁后 OCR 且 x 下限排除列车图案**(含图案的宽带全图/先裁路径均漏检余额小字行「×N」、
窄带两行全读出,余额读数的生面前提)。三子状态(备战 /
商店面板开启 / 消费回备战)备战态横幅在场;商店未开张(开拓银轨 <2)不在场。商店
面板开启态横幅被面板盖住 → TM/OCR 无锚 → present=False/None(正确降级)。
胶囊 buyable 只回报胶囊在场性(游戏内触发语义未收敛:
现假设 = 商品池刚刷新出余额可负担的新商品,已实测否定「恒定可负担指示」,
待采样收敛),False 态不产出(「确无胶囊」与「OCR 失读」
不可区分,统一 None)。列车图案纯 CV 核心与横幅/胶囊解析纯函数离线可测;锚相对带的
端到端 OCR 读数在存档帧上回归(两者都在测试仓 ``test_cw_left_panels_obs.py``)。
开拓商店浮层的**收店**点击仍锚
菱形徽记(画面档「标识-银轨商店徽记」,浮层态徽记在场而横幅被盖,唯一稳定锚;
见 ``operations/cw_screen/cw_screen_pioneer_shop_close.py`` 的
``toggle_pioneer_shop_panel``)。

**幻月游戏面板(``moon_game``)**:阵营羁绊「幻月游戏」的左侧面板 —— 面板图案锚命中 →
present + 锚中心 + 「等级 N/M」读数;读不到的字段 None(不伪造)。**只覆盖已采样的
【愿力】规则面板**:该羁绊每局规则有愿力 / 经验 / 唱名三种(玩家 skill
``mechanics/幻月游戏.md``),另两种规则下的面板图形与读数没有样本、未建模板 —— 那两种
规则下面板在场也读成 present=False,不代表面板缺席。

**欢愉横幅(``elation_banner``)**:横幅图案锚命中 → present + 锚中心,没有文字读数;
横幅的点击行为未建档。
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

# 列车图案 TM 匹配阈值(与画面档「标识-银轨商店列车图案」template_match_threshold
# 同口径),配合多尺度扫描(:data:`_BANNER_TM_SCALES`)使用。分离度(带
# (325,250,500,480),多尺度口径,存档帧族 + 欢愉横幅插入局实测):备战态命中
# 0.86-0.99;商店未开张帧(开拓银轨<2)最高 0.26;开拓商店面板开启帧 0.53(面板
# 盖住横幅、仅左缘窄条露出——该画面不产 extras,识别面无消费,阈值仍留 0.17 余量)。
# 标定与回归:测试仓 test_cw_left_panels_obs.py。
_RAIL_TRAIN_TM_THR: float = 0.7

# 左侧横幅/面板图案 TM 多尺度扫描档:图案渲染尺度有局间微变(列车图案跨局曾因
# 约 2% 尺度差掉 0.16 分;欢愉横幅插入局固定尺度实测掉到 0.68 < 阈值、1.04 档恢复
# 0.88),固定单尺度压线不可靠 → 带内全搜 + 多尺度取最高分。扫描序 = 元组序,
# 同分取先到档;当前消费方 = 列车图案 / 欢愉横幅图案(幻月面板仍单尺度,其分离度
# 标定是单尺度口径,切换需重标,见 :data:`_MOON_PANEL_TM_THR` 注释)。
_BANNER_TM_SCALES: tuple[float, ...] = (0.94, 0.96, 0.98, 1.0, 1.02, 1.04, 1.06)

# 幻月面板图案 TM 匹配阈值(与画面档「标识-幻月游戏面板图案」template_match_threshold
# 同口径)。分离度(搜索带 (325,170,530,480) 备战族存档帧实测):面板在场帧命中 1.0;
# 面板不在场的存档帧带内最高 0.412。余量取法同列车图案:图案渲染尺度有局间微变
# (列车图案跨局因约 2% 尺度差掉过 0.16 分),阈值压在 0.7 给尺度差留头。
# 标定与回归:测试仓 test_cw_left_panels_obs.py。
_MOON_PANEL_TM_THR: float = 0.7

# 锚相对偏移带 (dx1, dy1, dx2, dy2):OCR 搜索框 = [ax+dx1, ay+dy1, ax+dx2, ay+dy2],
# (ax, ay) = 面板左段图案的模板匹配中心(1080p 绝对坐标,执行期现读)。
# 标定口径:各文字行外接框相对锚中心的偏移,在「横幅单独在场」(存档帧 rail_badge_*_r4)
# 与「幻月面板压在横幅上方」(存档帧 幻月愿力面板-银轨横幅同屏)两种堆叠布局下一致
# (差 ≤2px),故偏移写死、搜索框跟锚走;两种布局之外的堆叠(如幻月面板在横幅下方)
# 未采样,靠锚相对自然覆盖但无回归帧。

# 横幅「打开商店 ×N」OCR 搜索带,相对**列车图案锚中心**;**先裁后 OCR**(crop_first=
# True:全图识别路径漏检小字行,先裁路径可读——余额读数的生面前提;弃 OCR 缓存,
# 本域每帧恰一次横幅 OCR,可接受)。四界都落在相邻元素之间:dx1 = +80 在列车图案
# 右缘(+64 ~ +73)与「打开商店」行左缘(+89)之间——含图案的宽带实测漏检余额小字行;
# dx2 = +200 在「打开商店」行右缘(+180)之外;dy1 = -32 在上方幻月面板「等级」行底
# (-40)与「打开商店」行顶(-23)之间;dy2 = +35 在「×N」行底(+25)与下方「有商品
# 可购买」胶囊顶(+41)之间。
_RAIL_BANNER_OFF: tuple[int, int, int, int] = (80, -32, 200, 35)

# 「有商品可购买」胶囊条 OCR 搜索带,相对**列车图案锚中心**。胶囊紧贴横幅下方(实测
# 胶囊顶在横幅下沿之下 3~10 像素),横幅浮到哪胶囊跟到哪。dx1 = -45 / dx2 = +140 罩住
# 胶囊文字行 x -35 ~ +122 并留余量;dy1 = +36 让横幅自己的「×N」行(底 +25)不进带;
# dy2 = +80 在胶囊行底(+71)之外。
_RAIL_CAPSULE_OFF: tuple[int, int, int, int] = (-45, 36, 140, 80)

# 幻月面板「等级 N/M」OCR 过滤带,相对**幻月面板图案锚中心**;走全图 OCR 缓存按带过滤
# (crop_first=False,零额外识别),不先裁:先裁路径上该行细笔画的数字会掉(实测紧带先裁
# 把一行拆成「等级」「0/18」、首位数字丢失,读出看似合法的错值),全图路径整行读出。
# 四界只做过滤用:dx1 = +60 在面板图案右缘(+52)与文字行左缘(+70)之间;
# dx2 = +185 在文字行右缘(+169)之外;dy1 = +4 / dy2 = +42 罩住文字行 y +15 ~ +35,
# dy2 同时停在压在其下的横幅上沿(+44)之前,横幅「打开商店」行不进带。
# 只有「幻月面板压在横幅上方」一种布局的单帧样本。
_MOON_LEVEL_OFF: tuple[int, int, int, int] = (60, 4, 185, 42)

# 欢愉横幅图案 TM 匹配阈值(与画面档「标识-欢愉横幅图案」template_match_threshold
# 同口径;多尺度口径同 :data:`_BANNER_TM_SCALES`)。分离度(搜索带 (325,170,530,480),
# RGB 双侧灰,存档帧族 + 欢愉在场帧实测):在场帧命中 1.0;不在场帧最高 0.523
# (含幻月面板 / 列车图案同带的各布局帧)。阈值余量取法同列车图案。
# 标定与回归:测试仓 test_cw_left_panels_obs.py。
_ELATION_BANNER_TM_THR: float = 0.7

_rail_train_gray: MatLike | None = None
_rail_train_loaded: bool = False


def _get_rail_train_gray() -> MatLike | None:
    """加载银轨商店横幅列车图案 TM 模板灰度图(模块级缓存,幂等,缺文件 → None)。

    模板 = 实帧裁片 128×62 列车图案(assets/template/cw_rail_shop_train/
    cw_rail_shop_train/raw.webp,与画面档「标识-银轨商店列车图案」template_id 同源)。加载手法同
    func:`cw_identity_obs._get_bookcard_gray`(并发安全:模块级只读模板缓存)。

    通道口径:模板按 BGR 读入后转灰度,画面帧(RGB 口径)在 :func:`find_rail_shop_train`
    里按同一组通道权重转灰度,两侧一致。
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

    模板 = 实帧裁片 104×52 面板左段小生物图案(assets/template/cw_moon_game_panel/
    cw_moon_game_panel/raw.webp,与画面档「标识-幻月游戏面板图案」template_id 同源)。
    读入走 ``cv2_utils.read_image``(RGB 口径),与传入的画面帧同口径转灰度。
    缓存写法同 :func:`_get_rail_train_gray`(并发安全:模块级只读模板缓存)。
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

    模板 = 实帧裁片 118×54 红面具脸图案(assets/template/cw_elation_banner/
    cw_elation_banner/raw.webp,与画面档「标识-欢愉横幅图案」template_id 同源)。
    读入走 ``cv2_utils.read_image``(RGB 口径),与传入的画面帧同口径转灰度。
    缓存写法同 :func:`_get_moon_panel_gray`(并发安全:模块级只读模板缓存)。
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

    Args:
        ax: 锚中心 x(1080p 绝对坐标;锚 = 面板左段图案的模板匹配中心,执行期现读)。
        ay: 锚中心 y(坐标系同 ax)。
        off: (dx1, dy1, dx2, dy2),搜索框 = [ax+dx1, ay+dy1, ax+dx2, ay+dy2]。

    Returns:
        搜索框;四边夹到 1080p 画面内(搜索框越界时先裁路径会裁出错区域)。
    """
    return Rect(max(0, ax + off[0]), max(0, ay + off[1]),
                min(1920, ax + off[2]), min(1080, ay + off[3]))


def find_tm_multiscale(crop: MatLike, tm: MatLike,
                       scales: tuple[float, ...]) -> tuple[float, int, int] | None:
    """带内裁片 × 模板多尺度 TM 全搜 → ``(score, cx, cy)``(crop 内坐标系)| None。

    通道口径:输入 ``crop`` / ``tm`` 均为单通道灰度图,不产出图像。
    纯函数,离线可测;分数取全档最高,同分取先扫描到档(= ``scales`` 元组序)。
    ``cx/cy`` = 命中档模板中心在 crop 内的坐标;1.0 档直接用原模板(等尺寸
    resize 是恒等变换);全档都裁不下(裁片小于该档模板)→ None。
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

    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像;转灰度用
    ``COLOR_BGR2GRAY`` 的通道权重,模板按同一组权重转灰度(:func:`_get_rail_train_gray`),
    阈值按这一对标定。
    横幅(入口按钮区)左段的列车图案 = 静态渲染图形,作**在场识别锚**;横幅 y 随局
    浮动 → 识别必须带内全搜而非定点(搜索域 = 画面档「标识-银轨商店列车图案」带状
    pc_rect),图案渲染尺度局间微变 → 多尺度扫描(:data:`_BANNER_TM_SCALES`)取
    最高分。命中判定 score ≥ ``_RAIL_TRAIN_TM_THR``(与画面档阈值同口径);
    cx/cy = 匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**——开店点击 =
    「打开商店」文本锚,见 :func:`parse_rail_shop_banner`;菱形徽记锚定羁绊面板行、
    位置浮动,不可当开店锚);同时是横幅文字带 / 胶囊带锚相对偏移的基准点
    (:func:`anchor_relative_rect`)。
    灰度转换与模板加载同 func:`cw_identity_obs.find_bookcards` 手法
    (模板与画面同权重转灰度,相对匹配一致)。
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

    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像。
    面板左段的小生物图案 = 静态渲染图形,作**在场识别锚**;面板 y 随羁绊面板布局
    浮动 → 带内全搜而非定点(搜索域 = 画面档「标识-幻月游戏面板图案」带状 pc_rect)。
    命中判定 score ≥ ``_MOON_PANEL_TM_THR``(与画面档阈值同口径);
    cx/cy = 匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**;面板的点击行为
    未建档),同时是「等级」文字带锚相对偏移的基准点(:func:`anchor_relative_rect`)。
    模板与画面同按 RGB 转灰度(:func:`_get_moon_panel_gray`),两侧权重一致。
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
    """横幅带 OCR 结果 → ``(balance, open_cx, open_cy)``(纯函数,离线可测)。

    ``results`` 元素需有 ``data`` 与 ``center`` 属性(框架 :class:`OcrMatchResult`
    即满足;单测以同属性对象构造)。锚 = 「打开商店」文本条目:

    - ``open_cx/open_cy`` = 锚条目 bbox 中心(1080p 绝对坐标)= **开店点击点**
      (横幅 = 入口按钮区,点文本即开面板);
    - ``balance`` = 锚条目自带数字;两行渲染(「打开商店」/「×N」分行)时取锚后
      第一条数字。

    无锚(横幅不在场;商店面板开启态横幅被面板盖住)→ ``(None, None, None)``
    (正确降级,不伪造);锚在场但数字缺失 → ``(None, open_cx, open_cy)``
    (点击点与余额独立降级)。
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
    """胶囊带 OCR 文本 → 「有商品可购买」胶囊在场性:True = 读到;None = 带内未读到。

    ⚠️ 游戏语义未收敛 —— 本字段只管如实回报胶囊在场性,现假设 = 商品池刚刷新出
    余额可负担的新商品;已实测否定「恒定可负担指示」口径(同局多帧在场/缺席与
    余额-可负担性不相关),待采样收敛,消费方勿当「现在买得起」用。
    False 不产出 —— 「确无胶囊」与「OCR 失读」在带内 OCR 层面不可区分,
    统一返 None 交消费方按「未知」处理(宁缺勿造,同 phase 读不到→None 口径)。
    """
    for t in texts:
        if '有商品可购买' in t:
            return True
    return None


def parse_moon_game_level(texts: list[str]) -> tuple[int, int] | None:
    """幻月面板「等级」文字带 OCR 文本 → ``(N, M)``(纯函数,离线可测);读不到 → None。

    ``texts`` = 锚相对「等级」带过滤出的全图 OCR 文本(带内唯一文本源即「等级N/M」一行)。
    只认「数字/数字」形态的条目,取第一条;没有 → None(不伪造、不拿单个数字顶替)。
    等级不会超过上限:分子比分母大,说明分子前面多读了数字(实测「等级79/80」读成
    「等级379/80」),逐个去掉分子的首位,到不超过分母为止;去到只剩一位仍超过 = 读错,不取。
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

    - 模板 / 画面档缺失 → None(整键,同「templates 未加载→None」惯例);
    - 列车图案未命中(present=False)→ 其余字段恒 None:横幅与胶囊是入口在场态
      的配套指示(商店未开张时一并缺席),入口不在场短路两次 OCR,
      也避免「present=False 但 balance 有值」的矛盾态;
    - 横幅文字带 / 胶囊带按列车图案锚中心取锚相对偏移带
      (:data:`_RAIL_BANNER_OFF` / :data:`_RAIL_CAPSULE_OFF`),横幅浮到哪读到哪;
    - balance/open_cx/open_cy:商店面板开启态横幅被面板盖住 → 带内 OCR 无锚 →
      None(正确降级);
    - 列车图案纯 CV 核心与横幅/胶囊解析纯函数离线可测;锚相对带的端到端 OCR 读数
      在存档帧上回归(测试仓 ``test_cw_left_panels_obs.py``)。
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

    - 模板 / 画面档缺失 → None(整键,同 :func:`read_rail_shop` 惯例);
    - 面板图案未命中(present=False)→ 其余字段恒 None(入口不在场短路 OCR);
    - level:「等级 N/M」文字带按面板图案锚中心取锚相对偏移带
      (:data:`_MOON_LEVEL_OFF`);OCR 读不到 → None —— 锚在场与读数独立降级,
      不拿锚在场顶替读数。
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

    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像。
    横幅左段的红面具脸图案 = 静态渲染图形,作**在场识别锚**;横幅 y 随左栏横幅堆
    浮动(幻月面板 / 银轨横幅在不在场决定它的落点)→ 带内全搜而非定点(搜索域 =
    画面档「标识-欢愉横幅图案」带状 pc_rect,与幻月面板图案同带),图案渲染尺度
    局间微变 → 多尺度扫描(:data:`_BANNER_TM_SCALES`)取最高分。
    命中判定 score ≥ ``_ELATION_BANNER_TM_THR``(与画面档阈值同口径);
    cx/cy = 匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**;横幅的点击行为
    未建档)。模板与画面同按 RGB 转灰度(:func:`_get_elation_banner_gray`),
    两侧权重一致。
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

    - 模板 / 画面档缺失 → None(整键,同 :func:`read_rail_shop` 惯例);
    - 图案未命中(present=False)→ 其余字段恒 None(横幅不在场短路);
    - 出现条件(用户口述,待实机复核):激活羁绊「欢愉」(3 档)后,横幅出现在
      左栏横幅堆中部(幻月面板之下、开拓银轨横幅之上)。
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
