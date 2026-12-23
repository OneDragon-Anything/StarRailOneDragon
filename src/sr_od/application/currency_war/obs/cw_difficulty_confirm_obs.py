"""货币战争 难度确认画面的读法:当前职级代号、焦点带选中档位序号、底部敌人难度数值。入口 read_difficulty_confirm_frame(认一遍);全项目只有 observe_difficulty_confirm_screen(operations/cw_screen/cw_screen_difficulty_confirm_observer.py)调它——MCP 的画面观察器(analyze_screen 在这个画面上的入口)。
开局入口 CwEntryStart 经 read_selected_difficulty 读当前职级代号,共用同一套职级读法与解析纯函数。
三块读区先走全屏文字识别缓存,全屏漏检时再对单块读区裁剪重读(焦点带的大字档位号在全屏识别下偶发漏检);档位号的两遍都排除中心落在「标识-当前档位锁定」内的识别框(锁图标可能被误读成小号数字),锁图标在场时再排除与这块区域相交的识别框(裁剪重读会把锁图标和档位号熔成一个框),排除后没有候选就从这块区域右侧起重读一遍。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils import cal_utils
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect, _ocr

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

#: 难度确认画面名(assets/game_data/screen_info/currency_war_difficulty_confirm.yml)。
DIFFICULTY_CONFIRM_SCREEN: str = '货币战争-难度确认'
#: 左上职级代号读区(如「A5 紫金」「A6 投资大师」「A8 财富造物主」)。
RANK_AREA: str = '标识-当前难度职级'
#: 焦点带大数字档位读区(当前选中档序号,如 3、4、5、40)。
TIER_AREA: str = '文本-当前档位'
#: 底部「敌人难度」数值读区(随选中档变化,如 35、36、108)。
ENEMY_DIFFICULTY_AREA: str = '文本-敌人难度'
#: 焦点带锁图标区域(用于读档位号时排除锁图标误读成的识别框)。
CURRENT_LOCK_AREA: str = '标识-当前档位锁定'
#: 锁图标在场时,识别框与锁图标区域的相交面积达到框面积的这个比例,就当框里裹了锁图标,拒掉。
#: 依据:熔合框实测 11.9%,带锁时档位号自己的框最大 4.5%。
LOCK_OVERLAP_RATIO: float = 0.05
#: 档位号恢复重读的裁剪左缘 = 锁图标区域右缘再往右这几个像素。
#: 左缘不小于区域右缘,裁片整个在锁区右边:锁图标进不来,识别框也落不进锁区,两道排除对这一遍不起作用。
#: 往右只留这一点:两位数档的「4」从 x≈227 起,左缘越往右削掉越多(左缘 252 时置信就往下掉)。
TIER_REREAD_GAP_PX: int = 2

_RANK_EXACT_RE = re.compile(r'A(\d+)(?:-(\d+))?')
_RANK_EMBEDDED_RE = re.compile(r'(?<![A-Za-z0-9])(A\d+(?:-\d+)?)(?![A-Za-z0-9-])')
_DIGITS_RE = re.compile(r'\d+')


@dataclass
class DifficultyConfirmFrameReading:
    """难度确认画面一帧的读数(认一遍的产物)。读不到的项为 ``None``,不伪造。"""

    #: 当前职级代号(如 ``'A5'`` / ``'A6'`` / ``'A8'``);读不到 = ``None``。
    rank: str | None = None
    #: 焦点带当前选中档位的序号(如 ``3`` / ``4`` / ``5`` / ``40``);晋升赛等非数字档或读不到 = ``None``。
    tier: int | None = None
    #: 底部「敌人难度」数值(如 ``35`` / ``36`` / ``108``);读不到 = ``None``。
    enemy_difficulty: int | None = None
    #: 画面档里没建档的读区名;正常是空表。
    areas_missing: list[str] = field(default_factory=list)


def parse_selected_difficulty(texts: list[str]) -> str:
    """难度确认屏文字 → 职级代号(``A\\d+(-\\d+)?``,如 ``A5`` / ``A8`` / ``A8-5``)。

    先按整段精确匹配(过滤非职级文字);若裁剪识别把职级代号与右侧称号拼在同一段
    (如 ``A5紫金`` / ``A6投资`` / ``A8财富``),再按边界匹配提取前缀代号。无匹配返回 ``''``。
    """
    for t in texts:
        s = (t or '').strip()
        if _RANK_EXACT_RE.fullmatch(s):
            return s
    for t in texts:
        m = _RANK_EMBEDDED_RE.search((t or '').strip())
        if m is not None:
            return m.group(1)
    return ''


def parse_positive_int(texts: list[str]) -> int | None:
    """从纯数字文字段中取首个正整数(> 0);无有效正整数返回 ``None``(不从杂字里硬抠数字,也拒收 0)。"""
    for t in texts:
        s = (t or '').strip()
        if _DIGITS_RE.fullmatch(s):
            val = int(s)
            if val > 0:
                return val
    return None


def _center_in(o: OcrMatchResult, rect: Rect) -> bool:
    """这段识别文字的中心点落在 ``rect`` 里。"""
    cx, cy = o.x + o.w // 2, o.y + o.h // 2
    return rect.x1 <= cx <= rect.x2 and rect.y1 <= cy <= rect.y2


def pick_tier_number(
    hits: list[OcrMatchResult],
    lock_rect: Rect | None = None,
    *,
    lock_present: bool = False,
) -> int | None:
    """从焦点带读区的识别框里挑出档位序号。

    只接受纯数字框。传了 ``lock_rect``:中心落在锁图标区域里的框排除(锁图标可能被误读成小号数字);
    ``lock_present`` 为真(锁图标在场)时,与锁图标区域的相交面积达到框面积 :data:`LOCK_OVERLAP_RATIO`
    的框也排除(锁图标和档位号会被认成一个框,读出一个错的数)。剩多块时取字高最高的一块。
    无有效框返回 ``None``。
    """
    candidates: list[OcrMatchResult] = []
    for h in hits:
        s = (h.data or '').strip()
        if not _DIGITS_RE.fullmatch(s) or int(s) <= 0:
            continue
        if lock_rect is not None and (
            _center_in(h, lock_rect)
            or (lock_present and cal_utils.cal_overlap_percent(
                h.rect, lock_rect, base=h.rect) >= LOCK_OVERLAP_RATIO)
        ):
            continue
        candidates.append(h)
    if not candidates:
        return None
    best = max(candidates, key=lambda h: (h.h, h.confidence))
    return int(best.data.strip())


def _read_rank_in_rect(ctx: SrContext, screen: MatLike, rect: Rect) -> str:
    """在职级读区里先走全屏识别缓存,未命中再裁剪重读。"""
    rank = parse_selected_difficulty([r.data for r in _ocr(ctx, screen, rect, crop_first=False)])
    if rank:
        return rank
    return parse_selected_difficulty([r.data for r in _ocr(ctx, screen, rect, crop_first=True)])


def _focus_lock_present(ctx: SrContext, screen: MatLike) -> bool:
    """焦点带左侧的锁图标在不在场:画面档「标识-当前档位锁定」的模板过线才算在。"""
    return screen_utils.find_area(
        ctx, screen, DIFFICULTY_CONFIRM_SCREEN, CURRENT_LOCK_AREA,
    ) == FindAreaResultEnum.TRUE


def _read_tier_in_rect(ctx: SrContext, screen: MatLike, tier_rect: Rect,
                       lock_rect: Rect | None) -> int | None:
    """读焦点带档位序号:先走全屏识别缓存,未命中再裁剪重读;锁图标在场且两遍都没有有效框时,
    从锁图标区域右侧起重读一遍(主读区里锁图标和档位号会认成一个框,排除以后没有候选)。"""
    lock_present = lock_rect is not None and _focus_lock_present(ctx, screen)

    def pick(rect: Rect, crop_first: bool) -> int | None:
        return pick_tier_number(_ocr(ctx, screen, rect, crop_first), lock_rect,
                                lock_present=lock_present)

    tier = pick(tier_rect, False)
    if tier is None:
        tier = pick(tier_rect, True)
    if tier is None and lock_present and lock_rect is not None:
        reread_rect = Rect(lock_rect.x2 + TIER_REREAD_GAP_PX, tier_rect.y1,
                           tier_rect.x2, tier_rect.y2)
        tier = pick(reread_rect, True)
    return tier


def read_selected_difficulty(ctx: SrContext, screen: MatLike) -> str:
    """难度确认屏 → 本局职级代号(如 ``'A5'`` / ``'A8'``);读不到返回 ``''``。

    开局入口 ``CwEntryStart`` 与难度确认画面观察器共用本读法。
    """
    rect = _area_rect(ctx, RANK_AREA, DIFFICULTY_CONFIRM_SCREEN)
    if rect is None:
        return ''
    return _read_rank_in_rect(ctx, screen, rect)


def read_difficulty_confirm_frame(
    ctx: SrContext,
    screen: MatLike,
) -> DifficultyConfirmFrameReading:
    """认一遍:从一张难度确认截图读出职级代号、当前选中档位序号与敌人难度数值。

    不点击、不截图、不写状态——浏览/切换档位阶段尚未开局,不往对局状态里写。
    某个读区在画面档里缺失时对应字段留 ``None``,区域名记进 ``areas_missing``。
    """
    reading = DifficultyConfirmFrameReading()

    rank_rect = _area_rect(ctx, RANK_AREA, DIFFICULTY_CONFIRM_SCREEN)
    if rank_rect is None:
        reading.areas_missing.append(RANK_AREA)
    else:
        rank = _read_rank_in_rect(ctx, screen, rank_rect)
        reading.rank = rank or None

    tier_rect = _area_rect(ctx, TIER_AREA, DIFFICULTY_CONFIRM_SCREEN)
    if tier_rect is None:
        reading.areas_missing.append(TIER_AREA)
    else:
        reading.tier = _read_tier_in_rect(
            ctx, screen, tier_rect,
            _area_rect(ctx, CURRENT_LOCK_AREA, DIFFICULTY_CONFIRM_SCREEN))

    enemy_rect = _area_rect(ctx, ENEMY_DIFFICULTY_AREA, DIFFICULTY_CONFIRM_SCREEN)
    if enemy_rect is None:
        reading.areas_missing.append(ENEMY_DIFFICULTY_AREA)
    else:
        enemy = parse_positive_int([r.data for r in _ocr(ctx, screen, enemy_rect, crop_first=False)])
        if enemy is None:
            enemy = parse_positive_int([r.data for r in _ocr(ctx, screen, enemy_rect, crop_first=True)])
        reading.enemy_difficulty = enemy

    return reading
