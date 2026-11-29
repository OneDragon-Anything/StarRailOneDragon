"""货币战争 备战-专家邀请函弹窗画面的读法:四张卡的羁绊 + 各卡的点击点 + 现金为王点。

入口是 :func:`read_expert_invite_frame`(认一遍):四张卡区各取落在区内的 OCR 文本解析羁绊名,点击点从画面档取。
全项目只有 ``observe_expert_invite_screen``
(operations/cw_screen/cw_screen_expert_invite_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

上阵阵容的羁绊计数(``board``)不是画面读数——它取自状态容器,由底层函数读;本模块只读画面。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_chars import get_char
from sr_od.application.currency_war.data.cw_traits_data import trait_by_name
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

#: 专家邀请函弹窗画面名(assets/game_data/screen_info/currency_war_expert_invitation.yml)。
EXPERT_INVITE_SCREEN: str = '货币战争-备战-专家邀请函'
#: 四张角色卡 area(OCR 分区与点击目标同源);现金为王单独一个 area。
CARD_AREAS: tuple[str, ...] = ('卡-1', '卡-2', '卡-3', '卡-4')
CASH_AREA: str = '卡-现金为王'


@dataclass
class ExpertInviteFrameReading:
    """专家邀请函弹窗一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        card_bonds: 四张卡各自的羁绊名,画面物理序(「卡-1」→「卡-4」);该卡没有依据 / 卡区没建档 = None。
        card_points: 四张卡的点击点 ``(x, y)``,与 ``card_bonds`` 同序等长;任一卡区没建档 = None。
        cash_point: 「现金为王」的点击点;区域没建档 = None。
    """

    card_bonds: list[str | None] = field(default_factory=list)
    card_points: list[tuple[int, int]] | None = None
    cash_point: tuple[int, int] | None = None

    @property
    def areas_missing(self) -> bool:
        """卡区或现金区没建档,点击点产不出来。"""
        return self.card_points is None or self.cash_point is None


def _texts_in_rect(ocr: list[OcrMatchResult], rect: Rect) -> list[str]:
    """全屏 OCR 结果里中心落在 ``rect`` 内的文本(非空、剥离空白)。"""
    texts: list[str] = []
    for o in ocr:
        t = (o.data or '').strip()
        if not t:
            continue
        cx, cy = o.x + o.w // 2, o.y + o.h // 2
        if rect.x1 <= cx <= rect.x2 and rect.y1 <= cy <= rect.y2:
            texts.append(t)
    return texts


def resolve_bond_from_texts(texts: list[str]) -> str | None:
    """一段文本 → 一个羁绊名(没有依据 = None)。

    解析优先级:①文本命中羁绊注册表键(阵营 / 流派标签,如「能量」「追击」);②文本含注册表键
    (OCR 噪声容错);③文本 = 角色注册表名 → 取其首个羁绊(factions 优先,空则 schools)。
    """
    for t in texts:
        if t in trait_by_name:
            return t
    for t in texts:
        hit = next((f for f in trait_by_name if f in t), None)
        if hit is not None:
            return hit
    for t in texts:
        ch = get_char(t)
        if ch is not None:
            if ch.factions:
                return ch.factions[0]
            if ch.schools:
                return ch.schools[0]
    return None


def read_expert_invite_frame(ctx: SrContext, screen: MatLike) -> ExpertInviteFrameReading:
    """认一遍:从一张专家邀请函弹窗截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_expert_invite_screen``。
    全屏 OCR 只做一次,四张卡各取落在自己区域内的文本解析羁绊;点击点(四卡中心 + 现金为王点)
    在这一帧一次解出,任一区域没建档 = 对应项 None(卡区坐标整域 None,不半截收敛——部分列表会
    错位下标坐标系)。
    """
    ocr = ctx.ocr_service.get_ocr_result_list(screen, crop_first=False)
    card_bonds: list[str | None] = []
    card_points: list[tuple[int, int]] | None = []
    for area in CARD_AREAS:
        rect = _area_rect(ctx, area, EXPERT_INVITE_SCREEN)
        if rect is None:
            card_bonds.append(None)
            card_points = None
            continue
        card_bonds.append(resolve_bond_from_texts(_texts_in_rect(ocr, rect)))
        if card_points is not None:
            card_points.append((rect.center.x, rect.center.y))
    cash_rect = _area_rect(ctx, CASH_AREA, EXPERT_INVITE_SCREEN)
    cash_point = (None if cash_rect is None
                  else (cash_rect.center.x, cash_rect.center.y))
    return ExpertInviteFrameReading(
        card_bonds=card_bonds, card_points=card_points, cash_point=cash_point)
