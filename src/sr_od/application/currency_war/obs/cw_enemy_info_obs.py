"""货币战争 遭遇敌人信息与敌人信息浮层的读法:顶部遭遇页签、底部敌人难度与加成、词缀列表、右侧选中敌人名。

入口是 :func:`read_enemy_info_frame`(认一遍),按画面名区分「货币战争-遭遇敌人信息」(有顶部
「遭遇其X」切换页签)与「货币战争-敌人信息浮层」(备战普通战与逐光捡金共用,无顶部遭遇页签)。
全项目只有 ``observe_enemy_info_screen``(operations/cw_screen/cw_screen_enemy_info_observer.py)
调它——MCP 的画面观察器(``analyze_screen`` 在这两个画面上的入口)。bot 的关闭 op
``CwScreenEnemyInfo`` 只点右上关闭钮,不读内容。

全屏文字识别只做一次(与画面匹配复用缓存)。遭遇页签靠文字框周边局部亮度判断激活态
(白底高亮页签亮度约 200,暗底未选中页签亮度约 55);词缀复用简报的图标前缀清洗、红斜杠禁用过滤
与词缀名单两段纠名(单条纠不回时保留原文,不丢整条列表)。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_obs_core import (
    _area_rect,
    _ocr,
    lcs_resolve_strict,
)
from sr_od.application.currency_war.obs.cw_briefing_obs import (
    AFFIX_NAME_PREFIX,
    find_disabled_affix_x_intervals,
    is_disabled_affix_box,
    load_affix_effects_from_file,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.matcher.ocr.ocr_match_result import OcrMatchResult
    from sr_od.context.sr_context import SrContext

#: 遭遇敌人信息画面名(assets/game_data/screen_info/currency_war_encounter_enemy_info.yml)。
ENCOUNTER_ENEMY_INFO_SCREEN: str = '货币战争-遭遇敌人信息'
#: 非遭遇敌人信息浮层画面名(assets/game_data/screen_info/currency_war_enemy_info.yml)。
ENEMY_INFO_SCREEN: str = '货币战争-敌人信息浮层'

#: 顶部遭遇页签区(仅遭遇敌人信息画面有)。
ENCOUNTER_TAB_AREA: str = '标识-遭遇页签'
#: 右侧详情卡选中敌人名读区。
ENEMY_NAME_AREA: str = '文本-敌人名'
#: 底部「敌人难度 N」或「敌人难度 N+M」读区。
DIFFICULTY_AREA: str = '文本-敌人难度值'
#: 底部词缀读数带。
AFFIX_BAND_AREA: str = '文本-词缀读数带'

#: 遭遇页签高亮底与暗底的局部平均亮度分界(白底高亮实测约 202-205,暗底实测约 52-55)。
_ACTIVE_TAB_BRIGHTNESS_THRESHOLD: float = 120.0
#: 词缀两段纠名参数(与 cw_briefing_obs 一致)。
_AFFIX_LCS_THRESHOLD: float = 0.75
_AFFIX_LCS_AMBIGUITY_MARGIN: float = 0.15

_DIFFICULTY_RE = re.compile(r'敌人难度\s*(\d+)(?:\s*\+\s*(\d+))?')
_LEVEL_SUFFIX_RE = re.compile(r'\s*[/／]\s*等级.*$')
_MIDDLE_DOT_VARIANTS_RE = re.compile(r'[•‧∙・]')


@dataclass
class EncounterTab:
    """遭遇敌人信息顶部的一枚遭遇页签(能直接转成 JSON)。

    ``label`` = 页签文字(如「遭遇其一」「遭遇其二」「遭遇其三」)。
    ``active`` = 当前是否处于高亮选中态。
    ``(x, y)`` = 页签中心坐标(1920×1080 像素,点击可切换到该遭遇组)。
    """

    label: str
    active: bool
    x: int
    y: int


@dataclass
class EnemyInfoFrameReading:
    """敌人信息浮层一帧的读数(认一遍的产物)。读不到的项给空或 ``None``,不伪造。"""

    #: 顶部遭遇页签列表(按画面从左到右;非遭遇画面为空表)。
    tabs: list[EncounterTab] = field(default_factory=list)
    #: 底部基础敌人难度(如 38 / 108;无底部栏或读不到 = ``None``)。
    enemy_difficulty: int | None = None
    #: 遭遇额外难度加成(如「38+19」中的 19;无加成或读不到 = ``None``)。
    enemy_difficulty_bonus: int | None = None
    #: 底部词缀横条词缀名(按画面从左到右;已跳过带红斜杠的禁用词缀,逐条纠名到词缀名单,
    #: 纠不回保留原文;无底部栏或读不到为空表)。
    affixes: list[str] = field(default_factory=list)
    #: 右侧当前选中敌人名(去掉「/ 等级 N」后缀);读不到 = ``None``。
    selected_enemy: str | None = None
    #: 画面档里没建档的读区名;正常是空表。
    areas_missing: list[str] = field(default_factory=list)


def parse_enemy_difficulty_pair(texts: list[str]) -> tuple[int | None, int | None]:
    """底部「敌人难度 N」或「敌人难度 N+M」文字 → ``(基础难度, 额外加成)``。

    两项均要求严格大于 0 且在合理上限(300)内;无「敌人难度」匹配返回 ``(None, None)``。
    """
    for t in texts:
        m = _DIFFICULTY_RE.search(t or '')
        if m is None:
            continue
        base = int(m.group(1))
        if not (0 < base <= 300):
            continue
        bonus: int | None = None
        if m.group(2) is not None:
            b = int(m.group(2))
            if 0 < b <= 300:
                bonus = b
        return base, bonus
    return None, None


def parse_selected_enemy_name(hits: list[OcrMatchResult]) -> str | None:
    """右侧敌人名读区识别框 → 当前选中敌人名(纯函数)。

    按左边界 ``x`` 升序扫描(避开右侧弱点图标被误读的杂字),去掉「/ 等级 N」后缀,
    间隔号变体统一为 ``·``;跳过纯等级段(如单独切出来的「/ 等级 90」)。
    """
    for h in sorted(hits, key=lambda item: item.x):
        raw = (h.data or '').strip()
        if not raw:
            continue
        cleaned = _LEVEL_SUFFIX_RE.sub('', raw).strip()
        if not cleaned or cleaned.startswith('等级'):
            continue
        cleaned = _MIDDLE_DOT_VARIANTS_RE.sub('·', cleaned)
        if re.search(r'[一-鿿A-Za-z]', cleaned):
            return cleaned
    return None


def canonicalize_affix_per_item(raw_names: list[str]) -> list[str]:
    """逐条把词缀原文归一到词缀名单(精确优先 → LCS 纠名 → 单条保留原文)。

    带「侵蚀·」前缀的变体词缀(如「侵蚀·第三位面强化」)不向无前缀普通词缀折叠,
    防止名单暂缺某个侵蚀变体时丢失侵蚀标记。
    """
    if not raw_names:
        return []
    registry = load_affix_effects_from_file()
    refs = list(registry)
    out: list[str] = []
    for name in raw_names:
        if name in registry:
            out.append(name)
            continue
        canon = lcs_resolve_strict(
            name, refs,
            threshold=_AFFIX_LCS_THRESHOLD,
            ambiguity_margin=_AFFIX_LCS_AMBIGUITY_MARGIN,
        )
        if canon and (name.startswith('侵蚀·') == canon.startswith('侵蚀·')):
            out.append(canon)
        else:
            out.append(name)
    return out


def _read_encounter_tabs(
    ctx: SrContext,
    screen: MatLike,
    screen_name: str,
) -> tuple[list[EncounterTab], bool]:
    """读顶部遭遇页签(仅遭遇敌人信息画面);返回 ``(页签列表, 区域是否缺失)``。"""
    rect = _area_rect(ctx, ENCOUNTER_TAB_AREA, screen_name)
    if rect is None:
        return [], True
    h_img, w_img = screen.shape[:2]
    tabs: list[EncounterTab] = []
    for r in sorted(_ocr(ctx, screen, rect, crop_first=False), key=lambda item: item.x):
        label = (r.data or '').strip()
        if '遭遇' not in label:
            continue
        y1 = max(0, r.y - 5)
        y2 = min(h_img, r.y + r.h + 5)
        x1 = max(0, r.x - 30)
        x2 = min(w_img, r.x + r.w + 30)
        patch = screen[y1:y2, x1:x2]
        active = bool(patch.size > 0 and float(patch.mean()) >= _ACTIVE_TAB_BRIGHTNESS_THRESHOLD)
        tabs.append(EncounterTab(
            label=label,
            active=active,
            x=int(r.x + r.w // 2),
            y=int(r.y + r.h // 2),
        ))
    return tabs, False


def read_enemy_info_frame(
    ctx: SrContext,
    screen: MatLike,
    screen_name: str = ENCOUNTER_ENEMY_INFO_SCREEN,
) -> EnemyInfoFrameReading:
    """认一遍:从一张遭遇敌人信息或敌人信息浮层截图读出页签、难度、词缀与选中敌人名。

    不点击、不截图、不写状态——对局状态里没有敌人信息浮层的写入项。
    """
    reading = EnemyInfoFrameReading()

    if screen_name == ENCOUNTER_ENEMY_INFO_SCREEN:
        tabs, missing = _read_encounter_tabs(ctx, screen, screen_name)
        if missing:
            reading.areas_missing.append(ENCOUNTER_TAB_AREA)
        else:
            reading.tabs = tabs

    name_rect = _area_rect(ctx, ENEMY_NAME_AREA, screen_name)
    if name_rect is None:
        reading.areas_missing.append(ENEMY_NAME_AREA)
    else:
        reading.selected_enemy = parse_selected_enemy_name(
            _ocr(ctx, screen, name_rect, crop_first=False),
        )

    diff_rect = _area_rect(ctx, DIFFICULTY_AREA, screen_name)
    if diff_rect is None:
        reading.areas_missing.append(DIFFICULTY_AREA)
    else:
        base, bonus = parse_enemy_difficulty_pair(
            [r.data for r in _ocr(ctx, screen, diff_rect, crop_first=False)],
        )
        reading.enemy_difficulty = base
        reading.enemy_difficulty_bonus = bonus

    affix_rect = _area_rect(ctx, AFFIX_BAND_AREA, screen_name)
    if affix_rect is None:
        reading.areas_missing.append(AFFIX_BAND_AREA)
    else:
        disabled_intervals = find_disabled_affix_x_intervals(screen, affix_rect)
        raw_affixes: list[tuple[int, str]] = []
        for r in _ocr(ctx, screen, affix_rect, crop_first=False):
            name = AFFIX_NAME_PREFIX.sub('', (r.data or '').strip()).strip()
            name = _MIDDLE_DOT_VARIANTS_RE.sub('·', name)
            if 2 <= len(name) <= 14 and re.search(r'[一-鿿]', name) and not re.search(r'\d', name):
                if is_disabled_affix_box(r.x, r.x + r.w, disabled_intervals):
                    continue
                raw_affixes.append((r.x, name))
        raw_affixes.sort(key=lambda item: item[0])
        reading.affixes = canonicalize_affix_per_item([name for _, name in raw_affixes])

    return reading


def tabs_to_json(tabs: list[EncounterTab]) -> list[dict]:
    """遭遇页签列表 → 能直接转成 JSON 的列表。"""
    return [asdict(t) for t in tabs]
