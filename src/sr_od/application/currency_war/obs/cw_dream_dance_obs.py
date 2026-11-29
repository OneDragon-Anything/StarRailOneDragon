"""货币战争 梦境交织共舞弹窗画面的读法:候选舞伴 + 选中归属 + 确认可点性。

入口是 :func:`read_dream_dance_frame`(认一遍)。全项目只有
``observe_dream_dance_screen``(operations/cw_screen/cw_screen_dream_dance_observer.py)调它:
画面 op 和画面观察器调的都是那一个函数,识别只有这一段。

双词根对应(检索提示):画面建档名「货币战争-备战-梦境交织共舞」↔ 机制口径名
「梦境交织」(玩家 skill 机制篇)——代码族词根 = ``dream_dance``,画面 op 类名 =
``CwScreenDreamInterweaveSelect``。

候选定位依据(标定 = 探索报告 explore.md §3 四帧实测,证据帧目录
``.debug/autonomous/2026-11-19-cw-exit-insurance/manual-onboarding/dream-interweave/``):
候选卡数 2/3 随局变、卡位随候选数重排,固定卡位 area 只对两卡形态成立——识别依据放
「候选卡带」内的纵向子带文字,不放固定矩形:名字行 y 340–375、详情行 y 397–424、
「已选择」行 y 177–206 三带互不覆盖(两卡/三卡形态一致)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils.str_utils import longest_common_subsequence_length
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 画面名(cw_dream_interweave_dance.yml 的 screen_name)。
DREAM_DANCE_SCREEN: str = '货币战争-备战-梦境交织共舞'

#: area 名(与画面档一致)。
A_CANDIDATE_BAND: str = '候选卡带'
A_RED_BAR: str = '红提示条'

#: 子带(相对「候选卡带」顶边 y=150 的纵带,像素):名字 / 详情 / 已选择。
#: 标定依据 = explore.md §3:名字行画面 y 325–390、详情行 390–430、已选择行 165–225,
#: 三带互不覆盖且两卡/三卡形态一致;带留上下余量。
NAME_BAND: tuple[int, int] = (175, 240)
DETAIL_BAND: tuple[int, int] = (240, 280)
SELECTED_BAND: tuple[int, int] = (15, 75)

#: 名字最短汉字数:卡右上角对勾被读成「J」/「V」单字符,不足两个汉字不当作名字。
_NAME_MIN_CJK: int = 2
#: 同一名字被拆成多段时并簇的横距上限(像素):同一卡内名字分段相距远小于相邻卡间距(实测 238)。
_CLUSTER_GAP_PX: int = 60
#: 「已选择」标记归属门(像素):标记中心 x = 卡名字中心 x − 48(四帧一致),卡距一半 119 > 110
#: → 门内唯一归属;四/五卡形态若卡距收缩须实机复验(orphan_marks=0 且归属正确为过)。
_ASSOCIATE_MAX_DX_PX: int = 110
#: 「已选择」标记中心 x 与卡名字中心 x 的固定偏移(explore.md §3 四帧实测)。
SELECTED_MARK_OFFSET_PX: int = 48

#: 选中标记判定:文本与「已选择」(3 字)的最长公共子序列 ≥ 2 字(≈0.67),低于即杂散文本。
_SELECTED_MARK_LCS_MIN: int = 2
_SELECTED_MARK_TEXT: str = '已选择'
#: 详情钮文本(详情带内 == 本文本的结果计数 = detail_count)。
_DETAIL_TEXT: str = '详情'


@dataclass
class DreamDanceCandidate:
    """一个候选舞伴(画面上的写法,名字原文不归一——策略层按角色注册表精确查,查不到落最低档)。

    name:名字原文;xy:点击点(1080p 画面像素,点在卡面名字行中心,必然在卡内);selected:
    本帧是否已带「已选择」标记。
    """

    name: str
    xy: tuple[int, int] | None = None
    selected: bool = False


@dataclass
class DreamDanceFrameReading:
    """梦境交织共舞弹窗一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    读不到的值不伪造:候选空 = 观察层失约,上报函数不写候选字段。
    """

    #: 候选,按画面从左到右。
    candidates: list[DreamDanceCandidate] = field(default_factory=list)
    #: 确认钮是否可点 = 红提示条「请选择2名共舞的角色」不在场(红条在场 = 还没选满)。
    ready: bool = False
    #: 读到的「详情」钮数(应等于候选数;多于候选数 = 有卡名字漏读)。
    detail_count: int = 0
    #: 没能归属到任何候选的「已选择」标记数(正常 0;>0 = 标记与候选 x 对不上,
    #: 四/五卡形态卡距收缩或 OCR 漂移的线索)。
    orphan_marks: int = 0

    @property
    def selected_count(self) -> int:
        """带「已选择」标记的候选数。"""
        return sum(1 for c in self.candidates if c.selected)

    @property
    def consistent(self) -> bool:
        """详情钮每卡一个:读到的卡不该少于钮数,钮数多 = 有卡的名字漏读、候选表不完整。"""
        return self.detail_count <= len(self.candidates)

    @property
    def contradiction(self) -> str:
        """帧内自相矛盾码('' = 无矛盾):
        - ``''``(红条为准):红条消失但选满标记少于 2——标记漏读是已知形态,以红条为准;
        - ``marks-without-ready``:标记说选满、红条说没满——两边不可信,调用方禁下点击
          (盲点可能反选,零点击交回重观察);
        - ``detail-count-exceeds-candidates``:详情钮多于候选——有卡名字漏读。
        """
        if self.ready and self.selected_count < 2:
            return ''
        if (not self.ready) and self.selected_count >= 2:
            return 'marks-without-ready'
        if not self.consistent:
            return 'detail-count-exceeds-candidates'
        return ''


def _cjk_count(text: str) -> int:
    return sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')


def cluster_dream_names(
        names: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """名字并簇(纯函数):输入 ``(名字片段, 片段中心 x, 片段中心 y)`` 已按 x 升序,
    相邻 x 差 < ``_CLUSTER_GAP_PX`` 并为一簇,一簇一候选;簇名 = 片段按 x 序拼接,
    簇中心 x = 各片段中心 x 均值取整,簇中心 y = 各片段中心 y 均值取整。
    与奇兽花园道具面板 ``cluster_item_names`` 同构,本文件自带一份不跨模块 import。"""
    clusters: list[list[tuple[str, int, int]]] = []
    for name, x, y in names:
        if clusters and x - clusters[-1][-1][1] < _CLUSTER_GAP_PX:
            clusters[-1].append((name, x, y))
        else:
            clusters.append([(name, x, y)])
    return [(''.join(n for n, _x, _y in cl),
             round(sum(x for _n, x, _y in cl) / len(cl)),
             round(sum(y for _n, _x, y in cl) / len(cl)))
            for cl in clusters]


def read_dream_dance_frame(ctx: SrContext, screen: MatLike) -> DreamDanceFrameReading:
    """认一遍:从一张梦境交织共舞弹窗截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_dream_dance_screen``。
    调用方必须给已确认在本画面上的那一帧(双 id_mark「标题文本 ∧ 副标题文本」已命中),
    本函数不判画面身份。
    """
    ready = screen_utils.find_area(
        ctx, screen, DREAM_DANCE_SCREEN, A_RED_BAR,
        crop_first=False) != FindAreaResultEnum.TRUE
    reading = DreamDanceFrameReading(ready=ready)
    rect = _area_rect(ctx, A_CANDIDATE_BAND, DREAM_DANCE_SCREEN)
    if rect is None:
        return reading
    rows = [(r.data or '', int(r.center.x), int(r.center.y))
            for r in _ocr(ctx, screen, rect)]

    # 1. 候选:名字带内、非「详情」、汉字数达门槛的结果,按 x 升序并簇;一簇一候选,
    #    点击点 = (簇中心 x, 名字行簇内均值 y)。
    name_rows = [(t.strip(), x, y) for t, x, y in rows
                 if NAME_BAND[0] <= y - rect.y1 <= NAME_BAND[1]
                 and t.strip() != _DETAIL_TEXT and _cjk_count(t.strip()) >= _NAME_MIN_CJK]
    name_rows.sort(key=lambda r: r[1])
    clusters = cluster_dream_names(name_rows)
    reading.candidates = [DreamDanceCandidate(name=name, xy=(x, y))
                          for name, x, y in clusters]

    # 2. 选中归属:已选择带内、与「已选择」LCS 达门槛的结果,按「标记 x + 固定偏移」
    #    与候选中心 x 就近归属(门内唯一);无归属的标记计入 orphan_marks。
    for t, x, _y in rows:
        t = t.strip()
        if not (SELECTED_BAND[0] <= _y - rect.y1 <= SELECTED_BAND[1]):
            continue
        if longest_common_subsequence_length(t, _SELECTED_MARK_TEXT) < _SELECTED_MARK_LCS_MIN:
            continue
        best = min(reading.candidates,
                   key=lambda c: abs(x + SELECTED_MARK_OFFSET_PX - (c.xy or (0, 0))[0]),
                   default=None)
        if best is not None and best.xy is not None and \
                abs(x + SELECTED_MARK_OFFSET_PX - best.xy[0]) <= _ASSOCIATE_MAX_DX_PX:
            best.selected = True
        else:
            reading.orphan_marks += 1

    # 3. 详情钮计数(只用来数卡):详情带内文本 == 「详情」的结果数。
    reading.detail_count = sum(
        1 for t, _x, y in rows
        if t.strip() == _DETAIL_TEXT and DETAIL_BAND[0] <= y - rect.y1 <= DETAIL_BAND[1])
    return reading
