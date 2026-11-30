"""货币战争 命运卜者「强化效果三选一」 overlay 画面的读法:三张卡的文字 + 三张卡的点击点。

**当前版本没有这块画面。**「命运卜者」是上个版本里黑天鹅的独立羁绊,强化三选一是那个羁绊的弹窗;当前
版本的羁绊名单里已经没有「命运卜者」(查询工具 ``cw_trait_lookup`` 查不到)。读法原样保留,没在真实截图
上跑过(测试喂的是合成的文字识别结果);画面再出现时,先拿真帧核对高度带和三张卡的位置。

入口是 :func:`read_fortune_frame`(认一遍):整帧文字识别按高度带筛出卡上的文字,再按横向离哪张卡最近分到三张卡上、
同一张卡的文字按读出顺序用空格接起来;三张卡的点击点取画面档「卡-强化1/2/3」的中心,区域没建档时回落到固定坐标。
全项目只有 ``observe_fortune_screen``
(operations/cw_screen/cw_screen_fortune_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import area_center

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 命运卜者强化画面名(assets/game_data/screen_info/cw_fortune_picker.yml)。
FORTUNE_SCREEN: str = '货币战争-命运卜者强化'
#: 三张卡的点击区域,画面从左到右。
CARD_AREAS: tuple[str, ...] = ('卡-强化1', '卡-强化2', '卡-强化3')
#: 三张卡中心的 x(区域没建档时点击点的回落值,也是文字分卡用的基准)。
CARD_XS: tuple[int, ...] = (510, 900, 1290)
#: 点击点的回落 y:卡身下半部(避开卡中部的「详情」按钮)。
CARD_Y: int = 480
#: 卡上文字的高度带。
TEXT_Y_LO: int = 290
TEXT_Y_HI: int = 410
#: 文字归到最近一张卡的横向距离上限:超出 = 不属于任何一张卡,不收。
CARD_X_NEAREST_MAX: int = 190


@dataclass
class FortuneFrameReading:
    """命运卜者强化一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        options: 三张卡的文字,画面从左到右;一张卡上什么都没读到 = 空字符串(三张卡恒在)。
        option_points: 三张卡的点击点,与 ``options`` 同序等长。
    """

    options: list[str] = field(default_factory=list)
    option_points: list[tuple[int, int]] = field(default_factory=list)


def read_fortune_cards(ctx: SrContext, screen: MatLike) -> list[str]:
    """整帧文字识别 → 三张卡各自的文字(高度带内、离某张卡横向够近的文字,按卡归桶、桶内按读出顺序空格连接)。"""
    ocr_map = ctx.ocr_service.get_ocr_result_map(
        image=screen, rect=None, color_range=None, crop_first=False,
    )
    buckets: dict[int, list[str]] = {x: [] for x in CARD_XS}
    for text, mrl in ocr_map.items():
        if mrl.max is None:
            continue
        cy = mrl.max.center.y
        cx = mrl.max.center.x
        if not (TEXT_Y_LO <= cy <= TEXT_Y_HI):
            continue
        nearest = min(CARD_XS, key=lambda x: abs(x - cx))
        if abs(nearest - cx) < CARD_X_NEAREST_MAX:
            buckets[nearest].append(text)
    return [' '.join(buckets[x]) for x in CARD_XS]


def fortune_card_points(ctx: SrContext) -> list[tuple[int, int]]:
    """三张卡的点击点 = 建档区域中心;某个区域没建档 → 回落 ``(CARD_XS[i], CARD_Y)`` 并记一条告警。

    回落值和建档坐标是同一组数(建档就是把实测的卡位写进了画面档),留着它是为了画面档被误删时观察不断裂。
    """
    points: list[tuple[int, int]] = []
    for i, area in enumerate(CARD_AREAS):
        pt = area_center(ctx, area, FORTUNE_SCREEN)
        if pt is None:
            log.warning('[cw][fortune] 建档「%s」读缺,坐标回退兜底常量', area)
            points.append((CARD_XS[i], CARD_Y))
        else:
            points.append((pt.x, pt.y))
    return points


def read_fortune_frame(ctx: SrContext, screen: MatLike) -> FortuneFrameReading:
    """认一遍:从一张命运卜者强化截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_fortune_screen``。
    """
    return FortuneFrameReading(options=read_fortune_cards(ctx, screen),
                               option_points=fortune_card_points(ctx))
