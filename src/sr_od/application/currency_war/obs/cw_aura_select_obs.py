"""货币战争 主角光环选择画面的读法:左右两张光环卡的名字 + 光环卡中心 + 预览卡拖拽源点。

入口是 :func:`read_aura_select_frame`(认一遍):左右两卡名各读一次、各归一一次,光环卡中心从画面档取,
预览卡拖拽源点按几何公式产。全项目只有 ``observe_aura_select_screen``
(operations/cw_screen/cw_screen_aura_select_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

光环名要归一成名单(``SPOT_LIGHTS``)里的规范名(规范 = screens/op-layer.md §1.1 观察标准化门):
读错一个字的名字归回原名,下游按名字查效果才查得到;对不上名单 = 该槽归一失败,调用方据此判
这一帧观察失败、什么都不写。左右两槽独立解析,重复名合法(两个独立展示槽,不是互斥候选集)。

卡名从哪读、怎么归一、拖拽源点怎么产,只在这里有一份(画面档的区域「卡-左光环」「卡-右光环」)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from cv2.typing import MatLike

from sr_od.application.currency_war.data.cw_spot_lights import SPOT_LIGHTS
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    lcs_resolve_strict,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from one_dragon.base.geometry.rectangle import Rect

#: 主角光环选择画面名(cw_aura_select.yml 的 screen_name)。
AURA_SELECT_SCREEN: str = '货币战争-主角光环选择'
#: 入口门/判效双锚共用的标题识别标志(判效另一锚「备战标识-购买经验」在备战档,归画面 op 用)。
A_TITLE: str = '标识-主角光环标题'
#: 左右两张光环卡的卡面区(名字 = 卡内最靠上的文本条)。
A_CARD_L: str = '卡-左光环'
A_CARD_R: str = '卡-右光环'

#: 光环域标准注册表名(82 条 SpotLight.name,plaza 官方口径镜像;
#: 观察标准化门适用,design §2.8)。
_AURA_NAMES: list[str] = [x.name for x in SPOT_LIGHTS]
#: LCS 相似解析阈值/歧义分差(值沿 cw_screen_bookcard 同款先例 0.75/0.15;
#: 注册表 4-6 字名为主,1 字误读 4 字名恰过阈)。
AURA_LCS_THRESHOLD: float = 0.75
AURA_LCS_AMBIGUITY_MARGIN: float = 0.15

# —— 预览卡几何产点常量(单帧标定 = 归档帧 screenshot_20261119_205441_649975 裁剪回读:
#    前排 4 卡实测中心 789/890/990/1090 vs 公式 795/895/995/1095、后排 6 槽实测
#    694..1194 vs 公式 695..1195,全 ≤5px;OCR 名牌不可行〔预览卡无文本,同帧 OCR
#    只读得角标数字〕、模板匹配不可行〔头像各异无通用模板〕,落几何公式)——
#: 布局带中点 x(= 槽-中央主角槽 area 中心 x,布局以中央槽对称)。
PREVIEW_MID_X: int = 945
#: 相邻槽中心距(前/后排同距)。
PREVIEW_SLOT_GAP: int = 100
#: 前排/后排行中心 y(帧证标定)。
FRONT_ROW_Y: int = 620
BACK_ROW_Y: int = 762
#: 前排/后排槽位容量(部署布局固定结构:前排 4 + 后排 6;空骨架槽上的
#: 候选点 = 拖拽被吞形态,由画面 op 的换抓点重试自然跳过)。
FRONT_SLOTS: int = 4
BACK_SLOTS: int = 6
#: 右半部抓取偏移(读法定义的一部分,产点即含——抓预览卡中心 3 试 2 败、
#: 抓右半部成功,玩家卡四局实证;动作零现算)。
GRAB_RIGHT_OFFSET: int = 20


@dataclass
class AuraSelectFrameReading:
    """主角光环选择一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素;每一项都是读这一帧时的值。

    读不到的名字给空串;光环卡中心取不出(档 area 缺失)是 ``None``,不伪造。
    """

    #: 左右两卡名字带读到的原文(空白剥离;读不到 = '')。给失败帧的 agent 结果用。
    raw_left: str = ''
    raw_right: str = ''
    #: 归一成名单规范名以后的左右两卡名;'' = 该槽两段皆不中。两槽独立解析,重复名合法。
    aura_left: str = ''
    aura_right: str = ''
    #: 光环卡中心 (x, y),画面物理序(左, 右);档 area 缺失 = None。
    aura_centers: list[tuple[int, int]] | None = None
    #: 预览卡拖拽源点,行主序(前排从左到右,随后后排),产点含右半部抓取偏移。
    preview_points: list[tuple[int, int]] = field(default_factory=list)


def standardize_aura_name(raw: str) -> str:
    """观察标准化门两段转换:①形变归一(空白剥离)后注册表精确匹配;
    ②不中 ``lcs_resolve_strict`` 相似匹配(次高分差拒判);两段皆不中 ∨ 歧义 =
    转换失败返回 ''(调用方观察失败早退,禁带病上报)。"""
    word = ''.join((raw or '').split())
    if not word:
        return ''
    if word in _AURA_NAMES:
        return word
    return lcs_resolve_strict(
        word, _AURA_NAMES,
        threshold=AURA_LCS_THRESHOLD,
        ambiguity_margin=AURA_LCS_AMBIGUITY_MARGIN)


def read_aura_card_names(ctx: SrContext, screen: MatLike) -> tuple[str, str]:
    """左右两卡名字带 OCR → (左卡原文, 右卡原文)(空白剥离;读不到 = '')。

    卡 area 内取 y 最小 item(图标无文本,名字 = 卡内首个文本 item;效果全文在
    名字带之下,帧证 205441);区域没建档 = ''。
    """
    out: list[str] = []
    for area_name in (A_CARD_L, A_CARD_R):
        rect: Rect | None = _area_rect(ctx, area_name, AURA_SELECT_SCREEN)
        items = [it for it in _ocr(ctx, screen, rect)
                 if (it.data or '').strip()]
        top = min(items, key=lambda t: t.y + t.h // 2) if items else None
        out.append('' if top is None else (top.data or '').strip())
    return out[0], out[1]


def read_aura_centers(ctx: SrContext) -> list[tuple[int, int]] | None:
    """光环卡中心(档 area 中心,左 = idx 0;位置固定仍须上报,商店五槽位先例);
    任一 area 缺失 = None(调用方观察失败早退)。"""
    si = ctx.screen_loader.get_screen(AURA_SELECT_SCREEN)
    if si is None:
        return None
    centers: list[tuple[int, int]] = []
    for name in (A_CARD_L, A_CARD_R):
        area = next((a for a in si.area_list
                     if a.area_name == name), None)
        if area is None or area.pc_rect is None:
            return None
        c = area.pc_rect.center
        centers.append((int(c.x), int(c.y)))
    return centers


def preview_drag_points() -> list[tuple[int, int]]:
    """预览卡拖拽源点产点(几何公式,行主序:前排从左到右,随后后排;
    产点含右半部抓取偏移)。``aura_select_preview_xy`` 的写端产点规则,
    坐标系申报住 cw_game_state 字段注释,零第二定义处。"""
    pts: list[tuple[int, int]] = []
    for count, row_y in ((FRONT_SLOTS, FRONT_ROW_Y), (BACK_SLOTS, BACK_ROW_Y)):
        for i in range(count):
            cx = PREVIEW_MID_X + (i - (count - 1) / 2) * PREVIEW_SLOT_GAP
            pts.append((int(cx) + GRAB_RIGHT_OFFSET, row_y))
    return pts


def read_aura_select_frame(ctx: SrContext, screen: MatLike) -> AuraSelectFrameReading:
    """认一遍:从一张主角光环选择截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_aura_select_screen``。
    左右两卡名在同一帧上读、各自过标准化门;光环卡中心从画面档取,
    预览卡拖拽源点按几何公式产。
    """
    raw_left, raw_right = read_aura_card_names(ctx, screen)
    return AuraSelectFrameReading(
        raw_left=raw_left, raw_right=raw_right,
        aura_left=standardize_aura_name(raw_left),
        aura_right=standardize_aura_name(raw_right),
        aura_centers=read_aura_centers(ctx),
        preview_points=preview_drag_points())
