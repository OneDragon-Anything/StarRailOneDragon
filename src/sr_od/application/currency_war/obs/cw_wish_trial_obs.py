"""货币战争 祈愿试炼画面的读法:各卡的目标文字 + 各卡的点击点。

入口是 :func:`read_wish_trial_frame`(认一遍):全屏 OCR,文字按 x 近邻分到各卡的「桶」、同一桶按读出顺序
用空格拼成该卡的目标文字;点击点是固定几何(卡位不建画面档区域)。
全项目只有 ``observe_wish_trial_screen``
(operations/cw_screen/cw_screen_wish_trial_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

目标文字没有标准名单(随节点变),不做纠名;空桶 = 该卡没读到文字,照样给空串(「读到空」与「没这张卡」
同判,调用方决策侧按候选空处理)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 祈愿试炼画面名。
WISH_TRIAL_SCREEN: str = '货币战争-祈愿试炼'
#: 入口门 / 落地复查共用的画面识别标志。
WISH_TRIAL_MARK: str = '标识-祈愿试炼'

#: 卡身点击 y(实测)。
CARD_Y: int = 340
#: 各卡 x 中心(实测左卡 660 命中;多卡间距约 300;读到文字后按 x 近邻分流)。
CARD_XS: tuple[int, ...] = (660, 960, 1260)
#: 文字归到最近卡的 x 距离上限:超出 = 不属于任何卡,不收。
CARD_X_NEAREST_MAX: int = 160
#: 纵向取数范围只盖「名称行 + 说明行」(名称中心 y≈325、说明 y≈397)。
#: 上沿不能高过卡面图标右下角的数量角标(中心 y≈280):角标是奖励数量,不是选项文字;
#: 文字识别模型会把它读成一个独立结果,落进范围就拼到选项文字前面。
#: 这几个纵向位置只在一张存档截图上量过(三张卡同一种卡面形态),别的卡面形态没有样本
#: (存档 = sr-od-test/screens/货币战争-祈愿试炼/祈愿试炼.webp,复核走 obs/test_cw_wish_trial_obs.py
#: 的 test_archive_frame_reads_three_buckets);
#: 说明行中心离 400 那条边只有 3 到 4 个像素,卡面布局往下挪几个像素、或者说明行换了一种排法,
#: 说明行就可能落到范围外。
TEXT_Y_LO: int = 300
TEXT_Y_HI: int = 400


@dataclass
class WishTrialFrameReading:
    """祈愿试炼一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        options: 各卡的目标文字,画面物理序(左 → 右);该卡没读到文字 = 空串。
        points: 各卡的点击点 ``(x, CARD_Y)``,与 ``options`` 同序等长(固定几何,恒在)。
    """

    options: list[str] = field(default_factory=list)
    points: list[tuple[int, int]] = field(
        default_factory=lambda: [(x, CARD_Y) for x in CARD_XS])


def read_objectives(ctx: SrContext, screen: MatLike) -> list[str]:
    """全屏 OCR → 各卡的目标文字(按 x 近邻分桶,桶内按读出顺序空格拼接)。

    只收纵向中心落在 [:data:`TEXT_Y_LO`, :data:`TEXT_Y_HI`] 内的文字;离最近卡 x 中心
    ≥ :data:`CARD_X_NEAREST_MAX` 的不收。
    """
    ocr = ctx.ocr_service.get_ocr_result_list(screen, crop_first=False)
    buckets: dict[int, list[str]] = {x: [] for x in CARD_XS}
    for o in ocr:
        t = (o.data or '').strip()
        if not t or not (TEXT_Y_LO <= o.y + o.h // 2 <= TEXT_Y_HI):
            continue
        cx = o.x + o.w // 2
        nearest = min(CARD_XS, key=lambda x: abs(x - cx))
        if abs(nearest - cx) < CARD_X_NEAREST_MAX:
            buckets[nearest].append(t)
    return [' '.join(buckets[x]) for x in CARD_XS]


def read_wish_trial_frame(ctx: SrContext, screen: MatLike) -> WishTrialFrameReading:
    """认一遍:从一张祈愿试炼截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_wish_trial_screen``。
    目标文字读一次;点击点是固定几何,与文字同序等长。
    """
    return WishTrialFrameReading(
        options=read_objectives(ctx, screen),
        points=[(x, CARD_Y) for x in CARD_XS])
