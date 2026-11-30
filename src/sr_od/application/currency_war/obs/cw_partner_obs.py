"""货币战争 选择伙伴 overlay 画面的读法:候选卡(标签文字定位 + 立绘识别真身)。

入口是 :func:`read_partner_frame`(认一遍):整帧文字识别按「候选标签行」筛出候选——标签是 2 到 4 个字的
流派名(护盾 / 能量 / 仙舟 / 列车同行…),落在固定的高度带和横向带里;再对每个候选的立绘区做特征匹配认
角色,认不出回落标签名。全项目只有 ``observe_partner_screen``
(operations/cw_screen/cw_screen_partner_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

候选名字不做名单纠名(识别结果是特征匹配的直接产物,回落值是标签原文)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.utils import os_utils
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 选择伙伴画面名(assets/game_data/screen_info/currency_war_partner.yml)。
PARTNER_SCREEN: str = '货币战争-列车同行'
#: 候选卡区的建档区域;点卡身的纵坐标取它的中心,横坐标用候选标签读出来的位置。
A_CANDIDATE_STRIP: str = '候选-卡区'
#: 候选标签行的高度带(标签在 y≈362;上下各放宽约 40 像素容布局微动)。
LABEL_CY_LO: int = 340
LABEL_CY_HI: int = 400
#: 候选标签的横向带(候选卡在画面中央的浮层里)。必须限横向:左侧备战面板的流派标签(列车同行 / 能量 /
#: 仙舟… 在 x≈106)和候选标签落在同一行,不限就会把面板标签当成候选、点错位置。
LABEL_CX_LO: int = 450
LABEL_CX_HI: int = 1550
#: 标签字数范围(标签是 2 到 4 个字的流派名)。
LABEL_LEN_MIN: int = 2
LABEL_LEN_MAX: int = 4
#: 同一行上不是标签的文字(标题 / 指令 / 按钮)。
LABEL_EXCLUDE: frozenset[str] = frozenset({'选择伙伴', '攻略', '确认选择', '详情', '角色', '装备'})
#: 立绘识别区 = 标签中心上方这一段(立绘主体在标签上方约 40 到 260 像素的带里),横向以标签中心为准两边各取一半宽。
PORTRAIT_TOP_UP: int = 260
PORTRAIT_BOTTOM_UP: int = 30
PORTRAIT_MIN_HEIGHT: int = 40
PORTRAIT_HALF_WIDTH: int = 110
#: 角色头像模板目录(工作目录下的相对路径;立绘特征匹配的模板库)。
AVATAR_TEMPLATE_DIR: tuple[str, ...] = ('assets', 'template', 'cw_character_avatar')

#: 候选 = (标签文字, 标签中心 x, 标签中心 y)。
Candidate = tuple[str, int, int]


@dataclass
class PartnerFrameReading:
    """选择伙伴一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        candidates: 候选标签及其中心,画面从左到右;一个都没读到 = 空表。
        char_ids: 各候选的角色名(立绘特征匹配的结果;没认出来时 = 标签文字),与 ``candidates`` 同序等长。
    """

    candidates: list[Candidate] = field(default_factory=list)
    char_ids: list[str] = field(default_factory=list)


def read_partner_candidates(ctx: SrContext, screen: MatLike) -> list[Candidate]:
    """整帧文字识别 → 落在标签高度带和横向带里、字数 2 到 4、不在排除表里的文字 = 候选;按中心 x 从左到右。

    逐条看识别结果,不走按文字做对照表的接口:同一个词在一帧里可能出现多次——左侧备战面板的
    流派标签和候选标签同名(选的伙伴属于场上已有的流派时就会出现)、两张候选卡流派名相同——
    对照表每个词只留一条,留的不一定是候选卡上那条,候选会丢。

    读不到 = 空表(调用方显式失败,不盲点)。
    """
    results = ctx.ocr_service.get_ocr_result_list(
        image=screen, rect=None, color_range=None, crop_first=False,
    )
    cands: list[Candidate] = []
    for r in results:
        text = r.data or ''
        if not (LABEL_LEN_MIN <= len(text) <= LABEL_LEN_MAX) or text in LABEL_EXCLUDE:
            continue
        if (LABEL_CY_LO <= r.center.y <= LABEL_CY_HI
                and LABEL_CX_LO <= r.center.x <= LABEL_CX_HI):
            cands.append((text, r.center.x, r.center.y))
    cands.sort(key=lambda c: c[1])
    return cands


def identify_partner_portraits(ctx: SrContext, screen: MatLike,
                               cands: list[Candidate]) -> list[str]:
    """各候选的角色名:在候选立绘区(标签中心上方的带)做特征匹配;没认出来或匹配链出错 → 回落标签文字。

    特征匹配让策略层按核心角色名匹配真正生效(只拿标签名时永远匹配不上)。
    模板目录不存在 = 全部回落标签文字。
    """
    try:
        from sr_od.application.currency_war.obs.currency_war_char_id import (
            identify_character,
            load_avatar_templates,
        )

        portrait_dir = Path(os_utils.get_path_under_work_dir(*AVATAR_TEMPLATE_DIR))
        if not portrait_dir.is_dir():
            return [name for name, _cx, _cy in cands]
        templates = load_avatar_templates(portrait_dir)
        out: list[str] = []
        for name, cx, cy in cands:
            y1 = max(0, cy - PORTRAIT_TOP_UP)
            y2 = max(y1 + PORTRAIT_MIN_HEIGHT, cy - PORTRAIT_BOTTOM_UP)
            x1 = max(0, cx - PORTRAIT_HALF_WIDTH)
            x2 = min(screen.shape[1], cx + PORTRAIT_HALF_WIDTH)
            crop = screen[y1:y2, x1:x2]
            if crop.size == 0:
                out.append(name)
                continue
            cid, _inl = identify_character(crop, templates)
            out.append(cid if cid else name)
        return out
    except Exception:   # noqa: BLE001  特征匹配出错回落标签名
        return [name for name, _cx, _cy in cands]


def candidate_click_point(ctx: SrContext, cand: Candidate) -> Point | None:
    """候选卡身的点击点:x = 候选标签中心(随候选分布变),y = 建档「候选-卡区」带的中心;区域没建档 = None。

    y 由建档带锚定:标签上方约 60 像素处曾在实测里落到立绘底边下方的卡体空白区(点了没反应),
    带中心落在立绘区内。调用方拿到 None 显式失败,不用写死的坐标兜底。
    """
    rect = _area_rect(ctx, A_CANDIDATE_STRIP, PARTNER_SCREEN)
    if rect is None:
        return None
    _name, cx, _cy = cand
    return Point(cx, (rect.y1 + rect.y2) // 2)


def read_partner_frame(ctx: SrContext, screen: MatLike) -> PartnerFrameReading:
    """认一遍:从一张选择伙伴截图读出全部读数(候选 + 各候选的角色名)。

    不点击、不截图、不写状态——写状态在 ``observe_partner_screen``。
    """
    candidates = read_partner_candidates(ctx, screen)
    char_ids = identify_partner_portraits(ctx, screen, candidates) if candidates else []
    return PartnerFrameReading(candidates=candidates, char_ids=char_ids)
