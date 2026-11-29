"""货币战争 备战-武装箱选择画面的读法:四张卡的装备名 + 各卡的点击点。

入口是 :func:`read_box_pick_frame`(认一遍):在「区域-卡名行」做 OCR 找卡名,每个名字过标准化门纠成装备注册表
(``EQUIPMENT_ROSTER``)里的规范名,点击点 = (卡名 x 中心, 卡名带下方固定 y)。
全项目只有 ``observe_box_pick_screen``
(operations/cw_screen/cw_screen_box_pick_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

卡名要归一成装备注册表里的规范名(规范 = screens/op-layer.md §1.1 观察标准化门):读错一个字的名字
归回原名,下游按名字查装备才查得到;对不上名单 / 分不清 = 这一张转换失败,调用方据此判这一帧观察失败、
什么都不写(选卡即终结不可逆,禁猜)。四张卡可能同名(同一件装备出多张),重复名合法、逐张独立归一。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_equipment_data import EQUIPMENT_ROSTER
from sr_od.application.currency_war.kernel.cw_events import (
    normalize_registry_equip_name,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    lcs_resolve_strict,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 武装箱选择画面名。
BOX_PICK_SCREEN: str = '货币战争-备战-武装箱选择'
#: 入口识别标志。
BOX_PICK_MARK: str = '标识-请选择'
#: 卡名行 OCR 区域。
CARD_NAME_ROW: str = '区域-卡名行'
#: 卡身点击 y(点卡名下方一点避「查看详情」按钮;实测)。
CARD_Y: int = 290

#: 装备注册表键集定序列表(观察标准化门第二段 LCS 兜底的遍历域;
#: sorted 定序保证同分取注册表序首个,确定性不随 frozenset 迭代序漂移)。
EQUIP_ROSTER_LIST: list[str] = sorted(EQUIPMENT_ROSTER)

#: OCR 卡名行读数闸上限(坐标系 = 装备注册表最长名长度,派生式禁手抄常数——新更长注册名自动跟上;
#: 下限 2 滤 OCR 单字噪声):读数闸先于归一化,手抄上限会把更长的注册名确定性静默丢弃 =
#: 四选一缩三选一,策略在残缺候选集上照常选卡(非响亮暴露)。
CARD_NAME_LEN_MAX: int = max(len(n) for n in EQUIP_ROSTER_LIST)
#: OCR 卡名行读数闸下限(字数)。
CARD_NAME_LEN_MIN: int = 2

#: 观察标准化门第二段 LCS 相似阈值(LCS 占比,相对注册表名长度;取值同装备名归一相似层门槛 =
#: kernel/cw_events ``_EQUIP_NORM_LCS_FLOOR``,段一唯一命中与段二最高分同门槛——降阈值 =
#: 放行低质错配,选错不可逆)。
EQUIP_LCS_THRESHOLD: float = 0.75
#: 观察标准化门第二段歧义拒判分差(与阈值同量纲;判据 = 过阈值的最高分与次高分之差,低于本差 =
#: 注册表内歧义不可分辨 → 转换失败,禁直接取最高分):共享词素族阈值挡不住跨名借分,近分必有误读;
#: 取值同投资环境屏先例 0.15。
EQUIP_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class BoxPickFrameReading:
    """武装箱选择一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        raw_cards: 区域 OCR 读到的卡 ``[(画面上的原样名, x 中心)]``,左 → 右;一张都没读到 = 空表。
        cards: 过完标准化门的卡 ``[(装备规范名, x 中心)]``,与 ``raw_cards`` 同序(重复名合法)。
            任一张纠不回 = 空表(整帧观察失败,看 ``standardize_failed``)。
        points: 各卡的点击点 ``(x, CARD_Y)``,与 ``cards`` 同序等长。
    """

    raw_cards: list[tuple[str, int]] = field(default_factory=list)
    cards: list[tuple[str, int]] = field(default_factory=list)
    points: list[tuple[int, int]] = field(default_factory=list)

    @property
    def cards_unread(self) -> bool:
        """区域 OCR 一张卡名都没读到(变体字型 / 动画帧)。"""
        return not self.raw_cards

    @property
    def standardize_failed(self) -> bool:
        """读到了卡,但有一张纠不回注册表。"""
        return bool(self.raw_cards) and not self.cards


def read_card_names(ctx: SrContext, screen: MatLike) -> list[tuple[str, int]]:
    """「区域-卡名行」OCR → ``[(卡名, x 中心)]`` 左 → 右。

    读数闸:字数在 [:data:`CARD_NAME_LEN_MIN`, :data:`CARD_NAME_LEN_MAX`] 内才收。名字此时还是
    画面上的原样(没过标准化门)。区域没建档 = 空表。
    """
    rect = _area_rect(ctx, CARD_NAME_ROW, BOX_PICK_SCREEN)
    names: list[tuple[str, int]] = []
    if rect is not None:
        for r in _ocr(ctx, screen, rect):
            if CARD_NAME_LEN_MIN <= len(r.data) <= CARD_NAME_LEN_MAX:
                names.append((r.data, r.center.x))
    names.sort(key=lambda t: t[1])
    return names


def standardize_equip_name(name: str) -> str:
    """观察标准化门:画面上的装备名 → 装备注册表规范名。

    两段转换:①``normalize_registry_equip_name``(注册表分层归一单一源)精确命中;②不中再 LCS 相似
    (阈值 :data:`EQUIP_LCS_THRESHOLD` ∧ 最高分与次高分差 ≥ :data:`EQUIP_LCS_AMBIGUITY_MARGIN`
    ——分差过近 = 注册表内歧义不可分辨,禁直接取最高分)。两段皆不中或歧义 = 转换失败,返回 ''。
    """
    canon = normalize_registry_equip_name(name)
    if canon in EQUIPMENT_ROSTER:
        return canon
    return lcs_resolve_strict(
        name, EQUIP_ROSTER_LIST,
        threshold=EQUIP_LCS_THRESHOLD,
        ambiguity_margin=EQUIP_LCS_AMBIGUITY_MARGIN)


def read_box_pick_frame(ctx: SrContext, screen: MatLike) -> BoxPickFrameReading:
    """认一遍:从一张武装箱选择截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_box_pick_screen``。
    区域 OCR 读卡名,每张过标准化门;任一张转换失败 = ``cards`` 置空表(``standardize_failed``;
    调用方据此零写零上报)。点击点在这一帧一次解出。
    """
    raw = read_card_names(ctx, screen)
    resolved: list[tuple[str, int]] = []
    for name, x in raw:
        canon = standardize_equip_name(name)
        if not canon:
            return BoxPickFrameReading(raw_cards=raw)
        resolved.append((canon, x))
    return BoxPickFrameReading(raw_cards=raw, cards=resolved,
                               points=[(x, CARD_Y) for _, x in resolved])
