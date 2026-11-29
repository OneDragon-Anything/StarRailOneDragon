"""货币战争 星徽秘典弹窗画面的读法:四张卡的阵营名 + 各卡的点击点。

入口是 :func:`read_bookcard_frame`(认一遍):全屏 OCR 找「X星徽」卡名、去后缀、每个名字过标准化门
纠成羁绊注册表(``trait_by_name``)里的规范名,点击点 = OCR x 中心 + x 最近那张卡的建档中心 y。
全项目只有 ``observe_bookcard_screen``
(operations/cw_screen/cw_screen_bookcard_observer.py)调它:画面 op 和画面观察器调的都是那一个函数,
识别只有这一段。

卡名要归一成羁绊注册表里的规范名(规范 = screens/op-layer.md §1.1 观察标准化门):读错一个字的名字
归回原名,下游按名字查羁绊才查得到;对不上名单 / 分不清 / 多张卡归到同一个名字 = 这一张转换失败,
调用方据此判这一帧观察失败、什么都不写(四选一是互斥屏,点卡即选不可逆,禁猜)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_traits_data import trait_by_name
from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    lcs_resolve_strict,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 星徽秘典弹窗画面名。
BOOKCARD_SCREEN: str = '货币战争-星徽秘典弹窗'
#: 入口门 / 落地复查共用的画面识别标志。
BOOKCARD_MARK: str = '标识-星徽秘典'
#: 四张卡的建档 area(画面物理序,左 → 右)。
CARD_AREAS: tuple[str, ...] = ('星徽卡-1', '星徽卡-2', '星徽卡-3', '星徽卡-4')

#: trait_by_name 注册表键集定序列表(观察标准化门第二段 LCS 兜底的遍历域;
#: sorted 定序保证同分取注册表序首个,确定性不随 dict 迭代序漂移)。
FACTION_NAMES: list[str] = sorted(trait_by_name)
#: 观察标准化门第二段 LCS 相似阈值(LCS 占比,相对注册表名长度;取值同装备名收敛批
#: 门槛 = 0.75——注册表里一字之差的共享词素族,降阈值 = 放行邻项错配,点卡即选不可逆)。
FACTION_LCS_THRESHOLD: float = 0.75
#: 观察标准化门第二段歧义拒判分差(与阈值同量纲;判据 = 过阈值的最高分与次高分之差,
#: 低于本差 = 注册表内歧义不可分辨 → 转换失败,禁直接取最高分):共享词素族单字误读可对
#: 两名同分(阈值为横杆),近分必有误读禁猜;取值同投资环境屏先例 0.15。
FACTION_LCS_AMBIGUITY_MARGIN: float = 0.15


@dataclass
class BookcardFrameReading:
    """星徽秘典弹窗一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        raw_cards: 全屏 OCR 读到的卡 ``[(画面上的原样名, x 中心)]``,左 → 右;一张都没读到 = 空表。
        cards: 过完标准化门的卡 ``[(阵营规范名, x 中心)]``,与 ``raw_cards`` 同序。
            任一张纠不回 / 多张归到同一个名字 = 空表(整帧观察失败,看 ``standardize_failed``)。
        points: 各卡的点击点 ``(x, y)``,与 ``cards`` 同序等长;x = OCR 读到的卡名中心,
            y = x 最近那张「星徽卡-N」的建档中心。任一「星徽卡-N」区域没建档 = None(看
            ``cards_missing``,一张卡都没读到时也报);标准化失败时是空表(不与缺档混淆)。
    """

    raw_cards: list[tuple[str, int]] = field(default_factory=list)
    cards: list[tuple[str, int]] = field(default_factory=list)
    points: list[tuple[int, int]] | None = None

    @property
    def standardize_failed(self) -> bool:
        """读到了卡,但有一张纠不回注册表 / 多张归到同一个名字(互斥屏,禁猜)。"""
        return bool(self.raw_cards) and not self.cards

    @property
    def cards_missing(self) -> bool:
        """「星徽卡-N」区域没建档,点击点产不出来。一张卡都没读到时同样报缺档——缺档是
        持久配置态,不该因为这一帧恰好没读到卡就把诊断信号吞掉(空读另有 ``cards_unread``)。"""
        return self.points is None


def read_card_factions(ctx: SrContext, screen: MatLike) -> list[tuple[str, int]]:
    """全屏 OCR 找「X星徽」卡名 → ``[(去掉「星徽」后缀的名字, x 中心)]`` 左 → 右。

    名字此时还是画面上的原样(没过标准化门)。
    """
    ocr = ctx.ocr_service.get_ocr_result_list(screen, crop_first=False)
    cards: list[tuple[str, int]] = []
    for o in ocr:
        t = (o.data or '').strip()
        if t.endswith('星徽') and len(t) > 2:
            cards.append((t[:-2], o.x + o.w // 2))
    cards.sort(key=lambda c: c[1])
    return cards


def standardize_faction(name: str) -> str:
    """观察标准化门:画面上的阵营名 → 羁绊注册表规范名。

    两段转换:①精确命中 ``trait_by_name``;②不中再 LCS 相似
    (阈值 :data:`FACTION_LCS_THRESHOLD` ∧ 最高分与次高分差 ≥ :data:`FACTION_LCS_AMBIGUITY_MARGIN`
    ——分差过近 = 注册表内歧义不可分辨,禁直接取最高分)。两段皆不中或歧义 = 转换失败,返回 ''。
    只剥首尾空白(读链已做),内部空白不剥:注册表名无空格,带内部空格的读数走 LCS 按分数判。
    """
    word = (name or '').strip()
    if not word:
        return ''
    if word in trait_by_name:
        return word
    return lcs_resolve_strict(
        word, FACTION_NAMES,
        threshold=FACTION_LCS_THRESHOLD,
        ambiguity_margin=FACTION_LCS_AMBIGUITY_MARGIN)


def resolve_option_points(ctx: SrContext, cards: list[tuple[str, int]]
                          ) -> list[tuple[int, int]] | None:
    """各卡的点击点:``(OCR x 中心, x 最近那张「星徽卡-N」的建档中心 y)``。

    用 x 近邻对卡,不用 OCR 序对 area 序——防识别序与画面序错位。任一「星徽卡-N」
    区域没建档 = None(调用方判观察失败,名字与坐标同进退)。
    """
    centers_x: list[int] = []
    centers_y: list[int] = []
    for area in CARD_AREAS:
        rect = _area_rect(ctx, area, BOOKCARD_SCREEN)
        if rect is None:
            return None
        centers_x.append(rect.center.x)
        centers_y.append(rect.center.y)
    out: list[tuple[int, int]] = []
    for _, x in cards:
        i = min(range(len(centers_x)), key=lambda k: abs(centers_x[k] - x))
        out.append((x, centers_y[i]))
    return out


def read_bookcard_frame(ctx: SrContext, screen: MatLike) -> BookcardFrameReading:
    """认一遍:从一张星徽秘典弹窗截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_bookcard_screen``。
    全屏 OCR 读卡名,每张过标准化门;任一张转换失败 / 多张归到同一个名字 = ``cards`` 置空表
    (``standardize_failed``;调用方据此零写零上报)。点击点在这一帧一次解出。
    """
    raw = read_card_factions(ctx, screen)
    resolved: list[tuple[str, int]] = []
    for name, x in raw:
        canon = standardize_faction(name)
        if not canon:
            return BookcardFrameReading(raw_cards=raw, points=[])
        resolved.append((canon, x))
    if len({n for n, _ in resolved}) != len(resolved):
        return BookcardFrameReading(raw_cards=raw, points=[])
    return BookcardFrameReading(raw_cards=raw, cards=resolved,
                                points=resolve_option_points(ctx, resolved))
