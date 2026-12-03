"""货币战争 机心巧匠改装弹窗画面的读法:候选模组卡 + 价格 + 选中归属 + 确认可点性。

入口是 :func:`read_machinist_module_frame`(认一遍)。全项目只有
``observe_machinist_module_screen``(operations/cw_screen/cw_screen_machinist_module_observer.py)
调它:画面 op 和画面观察器调的都是那一个函数,识别只有这一段。

双词根对应(检索提示):画面建档名「货币战争-备战-机心巧匠改装」↔ 机制口径名
「机心巧匠」(玩家 skill 机制篇)——代码族词根 = ``machinist_module``,画面 op 类名 =
``CwScreenMachinistModuleSelect``。

候选定位依据(标定 = 三帧实机证据帧的 OCR 行位置实测与像素试探,证据帧 =
测试仓 fixture ``sr-od-test/screens/货币战争-备战-机心巧匠改装/``):
候选卡数 3/4 随局变、卡位随候选数重排(三卡间距 397 / 四卡间距 298),固定卡位 area 只对
三卡形态成立——识别依据放「候选卡带」内的纵向子带文字 + 卡底白描边几何,不放固定矩形:
效果行 y 258–335、卡名行 y 361–389、详情钮 y 410–440、卡底描边 y 396–398 四带互不覆盖
(两形态一致)。选中态无文字徽标(OCR 不可见),选中判定 = 卡底近白描边连续段,不用 OCR。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 画面名(cw_machinist_module_select.yml 的 screen_name)。
MACHINIST_MODULE_SCREEN: str = '货币战争-备战-机心巧匠改装'

#: area 名(与画面档一致)。
A_CANDIDATE_BAND: str = '候选卡带'
A_RED_BAR: str = '红提示条'

#: 子带(相对「候选卡带」顶边 y=150 的纵带,像素):卡名 / 效果 / 详情 / 卡底描边。
#: 标定依据 = 证据帧实测:卡名行画面 y 361–389、效果行 258–335、详情钮 410–440、
#: 卡底描边 396–398;带留上下余量。
NAME_BAND: tuple[int, int] = (205, 245)
DESC_BAND: tuple[int, int] = (95, 195)
DETAIL_BAND: tuple[int, int] = (255, 295)
#: 描边带下沿从 391 起而非卡名行末(389–391 之间):**带内禁含任何文字行**——卡名是
#: OCR 可读的白字,带内混入文字行时未选卡的卡名列可能拼出假描边段;描边本体
#: y 396–398 在带内仍完整覆盖(证据帧像素试探:已选帧描边段 284 px,
#: 两张未选帧该带零近白)。
BORDER_BAND: tuple[int, int] = (241, 256)

#: 名字最短汉字数:价格角标单字符与「Q」类噪声不足两个汉字不当作卡名。
_NAME_MIN_CJK: int = 2
#: 同一卡名被拆成多段时并簇的横距上限(像素):同一卡内分段相距远小于相邻卡间距
#: (四卡 298 / 三卡 397,均 ≫ 60)。
_CLUSTER_GAP_PX: int = 60
#: 描边判定:近白 = 三通道全部 > 本值(证据帧像素试探:描边 BGR > 225,
#: 两张未选帧零近白)。
_BORDER_WHITE_MIN: int = 225
#: 描边段最短连续宽度(像素):实测描边 284 px,短于卡宽的杂散亮段不计。
_BORDER_RUN_MIN_PX: int = 150
#: 描边段 x 范围向外扩的容差(像素):卡名中心对入段区间用。
_BORDER_PAD_PX: int = 10
#: 价格角标单字符的 OCR 异体容错:O/o/D 圆形字读作 0(角标只可能是 0/1 两价)。
_COST_DIGIT_ALIASES: dict[str, str] = {'O': '0', 'o': '0', 'D': '0'}

#: 详情钮文本(详情带内 == 本文本的结果计数 = detail_count)。
_DETAIL_TEXT: str = '详情'


@dataclass
class MachinistModuleCandidate:
    """一个候选模组卡(画面上的写法,名字原文不归一——初版策略不查注册表)。

    name:名字原文;cx/cy:点击点(1080p 画面像素,点在卡面名字行中心,必在卡内);
    desc:卡面效果文字原文(按行序拼接);cost:价格角标数字(角标漏读 = None,不伪造 0)。
    """

    name: str
    cx: int
    cy: int
    desc: str = ''
    cost: int | None = None

    @property
    def xy(self) -> tuple[int, int]:
        """点击坐标(观察期快照,动作执行期恒稳)。"""
        return (self.cx, self.cy)


@dataclass
class MachinistModuleFrameReading:
    """机心巧匠改装弹窗一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    读不到的值不伪造:候选空 = 观察层失约,上报函数不写候选字段;
    价格漏读 = None(不伪造 0)。
    """

    #: 候选,按画面从左到右。
    candidates: list[MachinistModuleCandidate] = field(default_factory=list)
    #: 确认钮是否可点 = 红提示条「请选择强化」不在场(机制:选中后红条消失)。
    ready: bool = False
    #: [索引定义] 坐标系: 已选候选物理卡位 1 基(左→右,卡底白描边几何判定,对应 candidates[slot - 1]);
    #: 取值时机: 本帧观察快照;None = 没选或描边漏检。
    selected_slot: int | None = None
    #: 卡底描边找到了但归属不到恰一个候选(正常 False;True = 卡纵向范围漂移
    #: 或 OCR 漏读的线索)。
    border_orphan: bool = False
    #: 读到的「详情」钮数(应等于候选数;多于候选数 = 有卡名漏读)。
    detail_count: int = 0

    @property
    def consistent(self) -> bool:
        """详情钮每卡一个:读到的卡不该少于钮数,钮数多 = 有卡的名字漏读、候选表不完整。

        漏读 fail-loud 不自愈的理由:详情钮多出的那枚虽给出漏读卡位置,但补一个无名候选
        等于让策略对一张名字/价格/效果都可能没读到的卡下点击,而弹窗确认不可逆;
        重派间隔内 OCR 复读是主要自愈面,持续漏读 = 停机留证,比盲选便宜。
        """
        return self.detail_count <= len(self.candidates)

    @property
    def contradiction(self) -> str:
        """帧内自相矛盾码('' = 无矛盾):

        - ``''``(红条为准):红条消失但描边没找到——描边漏检是已知形态,以红条为准;
        - ``border-without-ready``:描边说选了、红条说没选——两边都不可信,调用方禁下点击;
        - ``detail-count-exceeds-candidates``:详情钮多于候选——有卡名字漏读。
        """
        if (not self.ready) and self.selected_slot is not None:
            return 'border-without-ready'
        if not self.consistent:
            return 'detail-count-exceeds-candidates'
        return ''


def _cjk_count(text: str) -> int:
    return sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')


def cluster_machinist_names(
        names: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """卡名并簇(纯函数):输入 ``(名字片段, 片段中心 x, 片段中心 y)`` 已按 x 升序,
    相邻 x 差 < ``_CLUSTER_GAP_PX`` 并为一簇,一簇一候选;簇名 = 片段按 x 序拼接,
    簇中心 x = 各片段中心 x 均值取整,簇中心 y = 各片段中心 y 均值取整。
    与梦境线 ``cluster_dream_names`` 同构,本文件自带一份不跨 obs 模块 import。"""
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


def _cost_int_of(text: str) -> int | None:
    """价格角标文本 → 整数:归一(O/o/D → 0)后恰是 1 个数字字符才算数;否则 None。"""
    t = text.strip()
    t = ''.join(_COST_DIGIT_ALIASES.get(ch, ch) for ch in t)
    if len(t) == 1 and t.isdigit():
        return int(t)
    return None


def _owner_right(cxs: list[int], x: int) -> int | None:
    """右侧元素(价格角标、详情钮)归属:卡名中心 x ≤ x 的候选里最靠右的那个下标;
    比第一个候选还靠左 → None。

    依据:卡名左对齐(行首 = 卡左 + 6~8),角标右对齐在卡右缘、详情钮在卡中心——
    两者的中心 x 都落在「本卡卡名中心 ≤ x < 下一卡卡名中心」区间(证据帧实测:
    三卡卡 1 名心 513 < 详情 657 < 角标 814 < 下一卡名心 910;四卡同款)。
    """
    owner: int | None = None
    for i, cx in enumerate(cxs):
        if cx <= x:
            owner = i
    return owner


def _owner_nearest(cxs: list[int], x: int) -> int:
    """效果行归属:卡名中心 x 与 x 最近的候选下标(并列取左)。

    为什么不用右侧规则:效果行行首 = 卡左 + 5 < 卡名中心,读法消费的是 OCR 结果
    **中心 x**——短行(行宽 ≲ 卡名宽)的中心会落到本卡卡名中心左侧,右侧规则会归给
    左邻或丢弃;最近规则只要求行文本不越出本卡横向范围(等价于以相邻卡名中心的中点
    作分界),三卡/四卡两形态的全部效果行实测都满足(证据帧实测:行首 ≈ 卡左 + 5,
    行尾 ≤ 卡右 − 20)。
    """
    best = 0
    best_d = abs(cxs[0] - x)
    for i in range(1, len(cxs)):
        d = abs(cxs[i] - x)
        if d < best_d:
            best, best_d = i, d
    return best


def _selected_slot_of(ctx: SrContext, screen: MatLike,
                      rect, candidates: list[MachinistModuleCandidate],
                      reading: MachinistModuleFrameReading) -> None:
    """卡底白描边几何判定,回填 ``reading.selected_slot``(1 基或 None)/ ``reading.border_orphan``。

    在卡带裁片的 :data:`BORDER_BAND` 行里取近白掩码,按列取「任一行为白」得列向量,
    找最长的连续段;长度达 :data:`_BORDER_RUN_MIN_PX` → 选中卡 x 范围,卡名中心落入
    (扩 ``_BORDER_PAD_PX``)的候选即已选卡(恰一个;多于一个取离段中心最近者并记
    orphan;无候选落入记 orphan)。只扫卡底带——卡顶带另有非描边亮元素,不用。
    """
    reading.border_orphan = False
    reading.selected_slot = None
    y1 = rect.y1 + BORDER_BAND[0]
    y2 = rect.y1 + BORDER_BAND[1]
    band = screen[y1:y2, rect.x1:rect.x2]
    if band.size == 0:
        return
    white = (band > _BORDER_WHITE_MIN).all(axis=2)   # (H, W) 近白掩码
    col_white = white.any(axis=0)                    # 列向量:该列任一行近白
    # 最长连续 True 段 [xa, xb](裁片内坐标)。
    best_len = 0
    best = (0, -1)
    run_start = None
    for i, v in enumerate(col_white):
        if v and run_start is None:
            run_start = i
        elif not v and run_start is not None:
            if i - run_start > best_len:
                best_len = i - run_start
                best = (run_start, i - 1)
            run_start = None
    if run_start is not None and len(col_white) - run_start > best_len:
        best_len = len(col_white) - run_start
        best = (run_start, len(col_white) - 1)
    if best_len < _BORDER_RUN_MIN_PX:
        return
    xa = rect.x1 + best[0]
    xb = rect.x1 + best[1]
    inside = [slot_no for slot_no, c in enumerate(candidates, 1)
              if xa - _BORDER_PAD_PX <= c.cx <= xb + _BORDER_PAD_PX]
    if len(inside) == 1:
        reading.selected_slot = inside[0]
        return
    reading.border_orphan = True
    if len(inside) > 1:
        center = (xa + xb) / 2
        reading.selected_slot = min(
            inside, key=lambda s: abs(candidates[s - 1].cx - center))


def read_machinist_module_frame(ctx: SrContext, screen: MatLike
                                ) -> MachinistModuleFrameReading:
    """认一遍:从一张机心巧匠改装弹窗截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_machinist_module_screen``。
    调用方必须给已确认在本画面上的那一帧(双 id_mark「标题文本 ∧ 副标题文本」已命中),
    本函数不判画面身份。
    """
    ready = screen_utils.find_area(
        ctx, screen, MACHINIST_MODULE_SCREEN, A_RED_BAR,
        crop_first=False) != FindAreaResultEnum.TRUE
    reading = MachinistModuleFrameReading(ready=ready)
    rect = _area_rect(ctx, A_CANDIDATE_BAND, MACHINIST_MODULE_SCREEN)
    if rect is None:
        return reading
    rows = [(r.data or '', int(r.center.x), int(r.center.y))
            for r in _ocr(ctx, screen, rect)]

    # 1. 候选:卡名带内、汉字数达门槛的结果,按 x 升序并簇;一簇一候选,
    #    点击点 = (簇中心 x, 簇内均值 y)(在卡名行上,必在卡内)。
    name_rows = [(t.strip(), x, y) for t, x, y in rows
                 if NAME_BAND[0] <= y - rect.y1 <= NAME_BAND[1]
                 and _cjk_count(t.strip()) >= _NAME_MIN_CJK]
    name_rows.sort(key=lambda r: r[1])
    clusters = cluster_machinist_names(name_rows)
    reading.candidates = [MachinistModuleCandidate(name=name, cx=x, cy=y)
                          for name, x, y in clusters]
    if not reading.candidates:
        return reading
    cxs = [c.cx for c in reading.candidates]

    # 2. 价格:卡名带内、归一后恰是 1 个数字字符的结果,按右侧规则归属;
    #    同候选多条取 x 最大者;没读到 = None(不伪造 0)。
    cost_x_of: dict[int, int] = {}   # 候选下标 → 已挂价格行的中心 x(同候选多条比 x 用)
    for t, x, y in rows:
        t = t.strip()
        if not (NAME_BAND[0] <= y - rect.y1 <= NAME_BAND[1]):
            continue
        cost = _cost_int_of(t)
        if cost is None:
            continue
        owner = _owner_right(cxs, x)
        if owner is None:
            continue
        if owner not in cost_x_of or x > cost_x_of[owner]:
            cost_x_of[owner] = x
            reading.candidates[owner].cost = cost

    # 3. 效果原文:效果带内结果按最近规则归属,按 (cy, cx) 排序拼接为 desc
    #    (画面原文,不归一)。
    desc_rows = sorted(
        ((t.strip(), x, y) for t, x, y in rows
         if DESC_BAND[0] <= y - rect.y1 <= DESC_BAND[1] and t.strip()),
        key=lambda r: (r[2], r[1]))
    for t, x, _y in desc_rows:
        owner = _owner_nearest(cxs, x)
        reading.candidates[owner].desc = (
            (reading.candidates[owner].desc + ' ' + t).strip()
            if reading.candidates[owner].desc else t)

    # 4. 详情钮计数(只数不归属;应等于候选数,多于 = 有卡名漏读)。
    reading.detail_count = sum(
        1 for t, _x, y in rows
        if t.strip() == _DETAIL_TEXT
        and DETAIL_BAND[0] <= y - rect.y1 <= DETAIL_BAND[1])

    # 5. 选中卡:卡底白描边几何判定(不靠 OCR;1 基换算唯一落点)。
    _selected_slot_of(ctx, screen, rect, reading.candidates, reading)
    return reading
