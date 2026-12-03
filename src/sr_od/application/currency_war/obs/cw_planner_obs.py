"""货币战争 银狼「我来当策划」策划事件 overlay 画面的读法:左右两卡各自的文字 + 点卡身的点。

入口是 :func:`read_planner_frame`(认一遍):整帧文字识别一次,文字按中心点落在哪张卡的建档矩形里归到那张卡,
同一张卡的文字按读出顺序用空格接起来;两张卡恒在,哪张卡没读到字就是空字符串。点卡身的点由建档矩形按比例推出来
(:func:`planner_card_point`),画面 op 点卡和给 agent 的点击点都从它取。
全项目只有 ``observe_planner_screen``
(operations/cw_screen/cw_screen_yinlang_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from sr_od.application.currency_war.kernel.cw_events import PlannerOption
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from sr_od.context.sr_context import SrContext

#: 策划事件画面名(assets/game_data/screen_info/cw_yinlang_star_up.yml);两卡矩形和确认钮都建档在它下面。
PLANNER_SCREEN: str = '货币战争-银狼升星'
#: 左右两卡的建档区域,1 基槽位 slot 1 = 左卡、2 = 右卡(对应 CARD_AREAS[slot - 1])。
CARD_AREAS: tuple[str, str] = ('骇入选项-左卡', '骇入选项-右卡')
#: 点卡身的纵向位置 = 卡矩形顶部往下这个比例处。卡的上半部点下去弹「属性详情」面板,下半部才是选中;
#: 比例来自一次实测(卡矩形 y 280–560 时点 y=480 选中),样本只有一个。
SELECT_Y_RATIO: float = 0.71
#: 点卡身还要避开贴着卡底的「详情」按钮:点击点不高于「卡矩形底部上移这个比例」的位置
#:(按钮带高约卡高的 8 到 10%,留余量取 11%)。用比例不用绝对像素,弹窗整体上下移动时仍然成立。
DETAIL_MARGIN_RATIO: float = 0.11


@dataclass
class PlannerFrameReading:
    """策划事件一帧的读数(认一遍的产物)。

    Attributes:
        options: 左右两卡的文字,槽位 slot 1 = 左卡、2 = 右卡;哪张卡没读到字 = 空字符串。卡区域没建档时是空表。
        missing_area: 没建档的那个卡区域名;都建档 = None。
    """

    options: list[PlannerOption] = field(default_factory=list)
    missing_area: str | None = None


def _card_rect(ctx: SrContext, area_name: str) -> Rect | None:
    """一张卡的建档矩形;区域没建档 = None(不兜底,调用方显式失败)。"""
    return _area_rect(ctx, area_name, PLANNER_SCREEN)


def read_planner_frame(ctx: SrContext, screen: MatLike) -> PlannerFrameReading:
    """认一遍:从一张策划事件截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_planner_screen``。
    两张卡的区域都建档才读文字;任一张没建档 → ``missing_area`` 记下它、不读文字(不拿兜底矩形静默降级)。
    """
    rects: list[Rect] = []
    for area_name in CARD_AREAS:
        rect = _card_rect(ctx, area_name)
        if rect is None:
            return PlannerFrameReading(missing_area=area_name)
        rects.append(rect)
    ocr_map = ctx.ocr_service.get_ocr_result_map(
        image=screen, rect=None, color_range=None, crop_first=False,
    )
    texts: list[list[str]] = [[], []]
    for text, mrl in ocr_map.items():
        if mrl.max is None:
            continue
        cx = mrl.max.center.x
        cy = mrl.max.center.y
        for i, rect in enumerate(rects):
            if rect.x1 <= cx <= rect.x2 and rect.y1 <= cy <= rect.y2:
                texts[i].append(text)
                break
    return PlannerFrameReading(
        options=[PlannerOption(slot=i, text=' '.join(ts)) for i, ts in enumerate(texts, 1)])


def planner_card_point(ctx: SrContext, slot: int) -> Point | None:
    """点卡身的点:中心 x,纵向按 :data:`SELECT_Y_RATIO` 取、再被「详情」按钮避让线(:data:`DETAIL_MARGIN_RATIO`)压住。

    两处都是卡矩形的相对几何,布局再漂移时只改画面档里的矩形。卡区域没建档 = None(调用方显式失败,不兜底坐标)。
    ``slot``:[索引定义] 坐标系 = 策划选项物理卡位 1 基(1 = 左卡、2 = 右卡,对应 ``CARD_AREAS[slot - 1]``);
    取值时机 = 本帧观察/执行期现算。
    """
    if not (1 <= slot <= len(CARD_AREAS)):
        raise IndexError(f'planner slot 越界(须 1..{len(CARD_AREAS)}): slot={slot}')
    rect = _card_rect(ctx, CARD_AREAS[slot - 1])
    if rect is None:
        return None
    y = min(rect.y1 + int(rect.height * SELECT_Y_RATIO),
            rect.y2 - int(rect.height * DETAIL_MARGIN_RATIO))
    return Point(rect.center.x, y)
