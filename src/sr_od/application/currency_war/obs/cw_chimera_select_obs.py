"""货币战争 奇兽花园选择画面的读法:面板类型 + 标题 + 候选奇美拉 + 选中态 + 刷新剩余次数。

入口是 :func:`read_chimera_select_frame`(认一遍)。全项目只有 ``observe_chimera_select_screen``
(operations/cw_screen/cw_screen_chimera_select_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

一个画面承载两种面板,身份锚是两面板共有的第二行「选择奇美拉」;面板类型靠标题区分——招聘面板标题恒为
「奇兽花园」,道具使用面板标题是道具名(随道具变,做不成锚)。

候选名不归一:奇美拉没有代码注册表(``data/`` 无此域),观察标准化规则只在「存在标准注册数据」时适用,
原文直报。

候选定位两套(依据 = 面板几何事实):
- 招聘面板:三张大卡位置固定 → 点击点 = 画面档「选项卡-N」area 中心,名字在卡内下方名字带;
- 道具面板:卡更小、居中、数量随已入住奇美拉数变 → 属「布局随局变化的动态元素」,只在「区域-候选卡带」
  内做文字识别取名字子带(名字在带的上部、详情钮在下部),按 x 并簇(同一个名字被拆成多段),一簇一候选,
  点击点 = (簇中心 x, 卡带中心 y)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    area_center,
)
from sr_od.context.sr_context import SrContext

#: 画面名(currency_war_battle_prep_chimera_select.yml 的 screen_name)。
CHIMERA_SELECT_SCREEN: str = '货币战争-备战-奇兽花园选择'

#: area 名(与画面档一致)。
A_TITLE: str = '标识-面板标题'
A_RECRUIT_TITLE: str = '标识-奇兽花园标题'
A_UNSELECTED_HINT: str = '标识-请选择奇美拉'
A_CANDIDATE_BAND: str = '区域-候选卡带'
A_REFRESH_LEFT: str = '标识-刷新剩余次数'
A_OPTION_CARD_PREFIX: str = '选项卡-'

#: 招聘面板固定候选卡数(画面档建了三张「选项卡-N」)。
RECRUIT_CARD_COUNT: int = 3

#: 候选名字子带(相对「区域-候选卡带」顶边的纵带,像素):招聘面板名字带 / 道具面板名字带。
#: 标定依据 = 局 51 静帧全帧文字识别:招聘面板名字 y≈386-418、详情钮 y≈441-471;道具面板名字 y≈335-364、
#: 详情钮 y≈389-417。带留上下余量;两带互不覆盖。
RECRUIT_NAME_BAND: tuple[int, int] = (215, 262)
ITEM_NAME_BAND: tuple[int, int] = (165, 212)

#: 名字最短汉字数:卡面金色装饰星会被读成单字符/符号,不足两个汉字的结果不当作名字。
_NAME_MIN_CJK: int = 2
#: 同一名字被拆成多段时并簇的横距上限(像素):同一张卡内名字分段相距远小于相邻卡间距(≥300 像素)。
_CLUSTER_GAP_PX: int = 60
#: 刷新剩余次数行的数字(「剩余次数:N」),取行内第一段数字。
_REFRESH_NUM_RE = re.compile(r'(\d+)')


@dataclass
class ChimeraCandidate:
    """一个候选奇美拉(画面上的写法,原文直报)。

    name:名字原文;effect:效果文字原文(卡面效果行按阅读序拼接;道具面板卡无效果文字 = 空串);
    xy:点击点(1080p 画面像素),来源见模块头「候选定位两套」。
    """

    name: str
    effect: str = ''
    xy: tuple[int, int] | None = None


@dataclass
class ChimeraSelectFrameReading:
    """奇兽花园选择一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的值:候选给空、次数给 ``None``,不伪造。
    """

    #: 标题原文(招聘面板 = 「奇兽花园」;道具面板 = 道具名)。
    title: str = ''
    #: 是不是招聘面板(标题区命中「奇兽花园」)。
    is_recruit: bool = False
    #: 候选,按画面从左到右。
    candidates: list[ChimeraCandidate] = field(default_factory=list)
    #: 已有选中卡(未选中提示「请选择奇美拉」不在场)。
    selected: bool = False
    #: 刷新剩余次数;画面上没有刷新区(3 档面板)或数字读不出 = ``None``。
    refresh_left: int | None = None


def _cjk_count(text: str) -> int:
    return sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')


def read_chimera_candidates_recruit(ctx: SrContext, screen: MatLike) -> list[ChimeraCandidate]:
    """招聘面板候选:逐张「选项卡-N」读卡内名字带的名字 + 名字带以上的效果行;点击点 = 卡中心。"""
    out: list[ChimeraCandidate] = []
    for i in range(1, RECRUIT_CARD_COUNT + 1):
        rect = _area_rect(ctx, f'{A_OPTION_CARD_PREFIX}{i}', CHIMERA_SELECT_SCREEN)
        if rect is None:
            continue
        texts = [((r.data or '').strip(), int(r.center.y), int(r.center.x))
                 for r in _ocr(ctx, screen, rect) if (r.data or '').strip()]
        y_band = (rect.y1 + RECRUIT_NAME_BAND[0], rect.y1 + RECRUIT_NAME_BAND[1])
        names = [t for t, y, _x in texts if y_band[0] <= y <= y_band[1] and _cjk_count(t) >= _NAME_MIN_CJK]
        # 效果行只留有汉字的文本:卡面装饰星/角标会被读成「x」「十」「3」这类短记号,不是效果文字。
        effects = [t for t, y, _x in texts
                   if y < y_band[0] and t != '详情' and _cjk_count(t) >= _NAME_MIN_CJK]
        if not names:
            continue
        c = area_center(ctx, f'{A_OPTION_CARD_PREFIX}{i}', CHIMERA_SELECT_SCREEN)
        out.append(ChimeraCandidate(
            name=names[0],
            effect=' '.join(effects),
            xy=(c.x, c.y) if c is not None else None))
    return out


def cluster_item_names(
        names: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """道具面板名字并簇(纯函数):输入 ``(名字片段, 片段中心 x)`` 已按 x 升序,相邻 x 差 < ``_CLUSTER_GAP_PX``
    并为一簇,一簇一候选;簇名 = 片段按 x 序拼接,簇中心 = 各片段中心 x 的平均值(取整)。"""
    clusters: list[list[tuple[str, int]]] = []
    for name, x in names:
        if clusters and x - clusters[-1][-1][1] < _CLUSTER_GAP_PX:
            clusters[-1].append((name, x))
        else:
            clusters.append([(name, x)])
    return [(''.join(n for n, _x in cl), round(sum(x for _n, x in cl) / len(cl)))
            for cl in clusters]


def filter_item_name_rows(rows: list[tuple[str, int, int]], y_lo: int,
                          y_hi: int) -> list[tuple[str, int]]:
    """道具面板名字筛选(纯函数):输入 ``(文本, 中心 x, 中心 y)``,只留名字子带 y∈[y_lo, y_hi] 内、
    不是「详情」、汉字数达 ``_NAME_MIN_CJK`` 的结果,输出 ``(文本, 中心 x)`` 按 x 升序。"""
    out = []
    for text, x, y in rows:
        text = text.strip()
        if not (y_lo <= y <= y_hi) or text == '详情' or _cjk_count(text) < _NAME_MIN_CJK:
            continue
        out.append((text, x))
    out.sort(key=lambda t: t[1])
    return out


def read_chimera_candidates_item(ctx: SrContext, screen: MatLike) -> list[ChimeraCandidate]:
    """道具面板候选:在「区域-候选卡带」内做文字识别,取名字子带的结果(筛除规则 =
    :func:`filter_item_name_rows`),按 x 并簇;点击点 = (簇中心 x, 卡带中心 y)。"""
    rect = _area_rect(ctx, A_CANDIDATE_BAND, CHIMERA_SELECT_SCREEN)
    if rect is None:
        return []
    rows = [(r.data or '', int(r.center.x), int(r.center.y)) for r in _ocr(ctx, screen, rect)]
    names = filter_item_name_rows(rows, rect.y1 + ITEM_NAME_BAND[0], rect.y1 + ITEM_NAME_BAND[1])
    band_cy = rect.center.y
    return [ChimeraCandidate(name=name, effect='', xy=(x, band_cy))
            for name, x in cluster_item_names(names)]


def read_chimera_refresh_left(ctx: SrContext, screen: MatLike) -> int | None:
    """读「标识-刷新剩余次数」里的数字;区域没建档、读不到文字或没有数字 = ``None``。"""
    rect = _area_rect(ctx, A_REFRESH_LEFT, CHIMERA_SELECT_SCREEN)
    if rect is None:
        return None
    for r in _ocr(ctx, screen, rect):
        m = _REFRESH_NUM_RE.search(r.data or '')
        if m:
            return int(m.group(1))
    return None


def read_chimera_select_frame(ctx: SrContext, screen: MatLike) -> ChimeraSelectFrameReading:
    """认一遍:从一张奇兽花园选择截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_chimera_select_screen``。
    调用方必须给已确认在本画面上的那一帧(身份锚「选择奇美拉」已命中),本函数不判画面身份。
    """
    def hit(area_name: str) -> bool:
        """文本区域命中判定(与画面 op 的 ``round_by_find_area(...).is_success`` 同义)。"""
        return screen_utils.find_area(
            ctx, screen, CHIMERA_SELECT_SCREEN, area_name,
            crop_first=False) == FindAreaResultEnum.TRUE

    title = ''
    rect = _area_rect(ctx, A_TITLE, CHIMERA_SELECT_SCREEN)
    if rect is not None:
        parts = [(r.center.y, r.center.x, (r.data or '').strip()) for r in _ocr(ctx, screen, rect)]
        title = ' '.join(t for _y, _x, t in sorted(parts) if t)

    reading = ChimeraSelectFrameReading(title=title, is_recruit=hit(A_RECRUIT_TITLE))
    reading.candidates = (read_chimera_candidates_recruit(ctx, screen) if reading.is_recruit
                          else read_chimera_candidates_item(ctx, screen))
    reading.selected = not hit(A_UNSELECTED_HINT)
    reading.refresh_left = read_chimera_refresh_left(ctx, screen)
    return reading
