"""货币战争 主角光环选择画面的读法:左右两张光环卡的名字 + 光环卡中心 + 预览槽拖拽源点。

入口是 :func:`read_aura_select_frame`(认一遍):左右两卡名各读一次、各归一一次,光环卡中心与
预览槽拖拽源点从画面档取(槽位 area「前排-N/后排-N」,备战部署同款命名)。全项目只有
``observe_aura_select_screen``
(operations/cw_screen/cw_screen_aura_select_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

光环名要归一成名单(``SPOT_LIGHTS``)里的规范名(规范 = screens/op-layer.md §1.1 观察标准化门):
读错一个字的名字归回原名,下游按名字查效果才查得到;对不上名单 = 该槽归一失败,调用方据此判
这一帧观察失败、什么都不写。左右两槽独立解析,重复名合法(两个独立展示槽,不是互斥候选集)。

卡名从哪读、怎么归一、拖拽源点怎么产,只在这里有一份(画面档的区域「卡-左光环」「卡-右光环」)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from cv2.typing import MatLike

from sr_od.application.currency_war.data.cw_spot_lights import SPOT_LIGHTS
from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_from_ctx,
)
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

# —— 预览槽拖拽源点(排表;坐标来源 = 画面档槽位 area「前排-N/后排-N」,
#    备战部署同款命名;当前已建档 = 基线布局后排 6 槽,矩形 = 归档帧标尺
#    标定入档;后台布局档〔7/8/9 槽〕素材建档后即为四档齐,同备战)——
#: 预览排键。
ROW_FRONT: str = 'front'
ROW_BACK: str = 'back'
#: 前排槽位档 area 前缀(恒四格)。
_FRONT_AREA_PREFIX: str = '前排-'
#: 前排格数(部署布局固定结构:前排恒 4;空骨架槽上的候选点 = 拖拽被吞
#: 形态,由画面 op 的换抓点重试自然跳过)。
FRONT_SLOT_COUNT: int = 4
#: 后台格数 → 槽位档 area 前缀(备战同款四档命名;格数取 game state
#: ``back_layout``)。
_BACK_PREFIX_BY_COUNT: dict[int, str] = {
    6: '后排-', 7: '后排7槽-', 8: '后排8槽-', 9: '后排9槽-',
}
#: 右半部抓取偏移(读法定义的一部分,产点即含——抓预览卡中心 3 试 2 败、
#: 抓右半部成功,玩家卡四局实证;动作零现算)。
#: 抓点 y 取槽位档 area 中心(卡高 112,中心在卡的中下部):9 格档排两端卡的
#: 顶部被左右光环卡面板盖住(面板下沿约 y=730),中心行不受遮挡;实机从被盖
#: 的顶部行(y=712)也能抓起(面板只画在卡上面,点击判定区仍是整卡),中心行
#: 是稳妥取法,不是唯一可行行。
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
    #: 预览卡拖拽源点排表(键 'front'/'back',各键 = 排内槽位表,产点含
    #: 右半部抓取偏移);槽位档缺失 = None。
    preview_points: dict[str, list[tuple[int, int]]] | None = None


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


def back_slot_count(ctx: SrContext) -> int:
    """后台格数(game state ``back_layout``,备战三信号裁决随时更新):
    无对局上下文 / 未写 → 6 基线(开局种子同值);>9 → 8 格超集,
    同 back_layout 域口径。"""
    gs = game_state_from_ctx(ctx)
    count = gs.back_layout.value if gs is not None else None
    if count is None or count < 6:
        return 6
    if count > 9:
        return 8
    return count


def read_preview_slot_points(ctx: SrContext,
                             back_count: int | None = None
                             ) -> dict[str, list[tuple[int, int]]] | None:
    """预览卡拖拽源点产点(排表):槽位档 area 中心 + 右半部抓取偏移。

    排键 'front'/'back',各键 = 排内槽位表(画面物理序从左到右;拖拽决策
    按「前后台下标」寻址,同备战部署口径)。后台格数 = ``back_count``
    (调用方取自 :func:`back_slot_count`;缺省 6 基线,>9 → 8 格超集),
    据此选后台布局档前缀(备战同款「后排/后排7槽/后排8槽/后排9槽」)——
    该格数档没建档 = 读不出,不回退别的档(错档坐标会骑真实槽边界,
    备战基线骑界事故同款)。前排读「前排-1..4」须全在(恒四格);后台读
    「<前缀>1..N」逐格读到缺档为止。前排缺任一格 ∨ 后台一格都没有
    = None(调用方观察失败早退)。给 agent 的坐标走 analyze_screen
    extras(同源同帧),不进对局状态。"""
    if back_count is None or back_count < 6:
        back_count = 6
    elif back_count > 9:
        back_count = 8
    back_prefix = _BACK_PREFIX_BY_COUNT[back_count]
    out: dict[str, list[tuple[int, int]]] = {}
    for row, area_prefix in ((ROW_FRONT, _FRONT_AREA_PREFIX),
                             (ROW_BACK, back_prefix)):
        pts: list[tuple[int, int]] = []
        for i in range(1, 10):
            rect = _area_rect(ctx, f'{area_prefix}{i}', AURA_SELECT_SCREEN)
            if rect is None:
                break
            c = rect.center
            pts.append((int(c.x) + GRAB_RIGHT_OFFSET, int(c.y)))
            if row == ROW_FRONT and i == FRONT_SLOT_COUNT:
                break
        if (row == ROW_FRONT and len(pts) != FRONT_SLOT_COUNT) or not pts:
            return None
        out[row] = pts
    return out


def read_aura_select_frame(ctx: SrContext, screen: MatLike) -> AuraSelectFrameReading:
    """认一遍:从一张主角光环选择截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_aura_select_screen``。
    左右两卡名在同一帧上读、各自过标准化门;光环卡中心与预览槽拖拽源点
    从画面档取。
    """
    raw_left, raw_right = read_aura_card_names(ctx, screen)
    return AuraSelectFrameReading(
        raw_left=raw_left, raw_right=raw_right,
        aura_left=standardize_aura_name(raw_left),
        aura_right=standardize_aura_name(raw_right),
        aura_centers=read_aura_centers(ctx),
        preview_points=read_preview_slot_points(ctx, back_slot_count(ctx)))
