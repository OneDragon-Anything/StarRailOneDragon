"""货币战争节点选项观测:遭遇/补给/伙伴 overlay 截图 → EncounterOption 等读数,候选经画面 op report 落状态容器。
与 cw_observation(备战屏读取)分模块:本模块只管节点 overlay 的选项读取,是策略层 decide_* 的输入。
每 reader 纯函数(可单测,喂 fixture OCR);坐标/带状过滤来自实机建档(docs/game/screens/currency_war_encounter.md 等)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from sr_od.application.currency_war.kernel.cw_events import (
    EncounterOption,
    SupplyOption,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    NodePos,
    node_round_cap,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    DIAMOND_EQUIP_NAMES,
    _area_rect,
    canonical_char_name,
)
from sr_od.context.sr_context import SrContext

# 遭遇卡标题「遭遇其X」的中文数字 → 难度档(其一=1 … 其六=6)。
# 「一」笔画细,OCR 常漏读(易卡读成「遭遇其」无数字)→ 数字可选,无数字按难度 1(即漏了「一」的易卡)。
# 按 1 是给 bot 用的;给 agent 的读数给 None,见 `read_encounter_options_detailed`。
_CN_NUM: dict[str, int] = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6}
_TITLE_RE = re.compile(r'遭遇其([一二三四五六])?')
# 奖励文本带(「奖励预览」标签 y≈568 下方,y≈600-690;排除标签本身)。实机 baseline 核实。
_REWARD_Y_LO, _REWARD_Y_HI = 600, 695
_REWARD_LABEL = '奖励预览'


def read_encounter_options_detailed(
        ctx: SrContext, screen: MatLike,
) -> tuple[list[EncounterOption], frozenset[int]]:
    """OCR 遭遇屏两张(或多)卡 → (EncounterOption 列表, 标题里没读出数字的卡的序号集合)。
    difficulty 从标题其X;reward 从奖励带。遭遇选项 UI 不显词缀(词缀战后才显),affixes 恒为 []。
    按标题 x 左→右排序,slot 1 基。读不到 title(OCR 漏/非遭遇屏)→ 返 ([], 空集)。
    无数字的卡 difficulty 按 1(易卡,给 bot 用的保守值),序号进集合——给 agent 的那一面按集合给 None。
    """
    ocr_map = ctx.ocr_service.get_ocr_result_map(
        image=screen, rect=None, color_range=None, crop_first=False,
    )
    # 1) 找卡标题「遭遇其X」(X 可选,漏读「一」→ 无数字)→ (center_x, difficulty, 读到了数字)
    cards: list[tuple[int, int, bool]] = []
    for text, mrl in ocr_map.items():
        if mrl.max is None:
            continue
        m = _TITLE_RE.search(text)
        if m is None:
            continue
        num_str = m.group(1)
        num = _CN_NUM.get(num_str) if num_str else 1   # 无数字 = 「一」漏读 → 难度 1(易卡)
        cards.append((mrl.max.center.x, num, bool(num_str)))
    cards.sort(key=lambda c: c[0])
    if not cards:
        return [], frozenset()
    difficulty_unread = frozenset(
        slot for slot, (_cx, _diff, has_num) in enumerate(cards, 1) if not has_num)
    # 2) 奖励文本(奖励带内、≥2 字、非标签)→ 按 x 就近归卡
    rewards: list[tuple[int, str]] = []
    for text, mrl in ocr_map.items():
        if mrl.max is None or text == _REWARD_LABEL or len(text) < 2:
            continue
        cy = mrl.max.center.y
        if _REWARD_Y_LO <= cy <= _REWARD_Y_HI:
            rewards.append((mrl.max.center.x, text))
    opts: list[EncounterOption] = []
    for slot, (cx, diff, _has_num) in enumerate(cards, 1):
        nearest = min(rewards, key=lambda r: abs(r[0] - cx))[1] if rewards else ''
        opts.append(EncounterOption(
            slot=slot, difficulty=diff, affixes=[],
            rewards=[nearest] if nearest else [],
        ))
    return opts, difficulty_unread


def read_encounter_options(ctx: SrContext, screen: MatLike) -> list[EncounterOption]:
    """OCR 遭遇屏两张(或多)卡 → EncounterOption 列表(difficulty 从标题其X;reward 从奖励带)。
    给 bot 用的那份:标题没读出数字的卡 difficulty 按 1;哪张没读出见 ``read_encounter_options_detailed``。
    """
    return read_encounter_options_detailed(ctx, screen)[0]


# 遭遇节点底行「剩余次数:N」;其左的圆箭头图标 = 分支刷新按钮(优势布局「分支刷新」授予,每个遭遇节点 1 次,重置两卡难度与奖励)。
# 未激活该布局时此行是否显示未采证 → 读不到按无刷新处理(失败安全)。
_REMAIN_RE = re.compile(r'剩余次数\s*[：:]\s*(\d+)')
# 计数行 OCR 带:x 上界收到 1000 避开「选择」按钮文本区;正则本身已滤非「剩余次数」文本,带只为省 OCR 量。
_REMAIN_RECT = Rect(300, 840, 1000, 960)


def read_encounter_refresh_count(ctx: SrContext, screen: MatLike) -> tuple[int, tuple[int, int]] | None:
    """OCR「剩余次数:N」→ (剩余次数, 文本中心点);读不到 → None。
    文本中心供调用方定位左侧固定偏移的刷新圆钮(文本位置会漂移,固定 area 不可行)。
    全角/半角冒号都认(OCR 渲染不一)。纯读。
    """
    ocr_map = ctx.ocr_service.get_ocr_result_map(
        image=screen, rect=_REMAIN_RECT, color_range=None, crop_first=False,
    )
    for text, mrl in ocr_map.items():
        if mrl.max is None:
            continue
        m = _REMAIN_RE.search(text)
        if m is None:
            continue
        return int(m.group(1)), (int(mrl.max.center.x), int(mrl.max.center.y))
    return None


#: 分支刷新圆钮相对「剩余次数:N」文字中心的横向偏移(像素;圆钮在文字左边)。
#: 画面 op 的刷新点击和给 agent 的点击点都从这里取;偏移错 = 刷新点不中,外循环重进重读兜底。
ENCOUNTER_REFRESH_BTN_DX: int = -100


@dataclass
class EncounterFrameReading:
    """遭遇节点一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。
    给 agent 的那一份读不到时给 ``null``,见 ``architecture.md``「画面观察器」一节。
    options: 候选卡(难度档 + 奖励),画面从左到右;一张都没读到 = 空表。
    refresh_left: 「剩余次数:N」里的 N;读缺 = None。
    refresh_point: 「剩余次数:N」文字的中心;读缺 = None。
    """

    options: list[EncounterOption] = field(default_factory=list)
    #: [索引定义] 标题里没读出数字的卡的序号,= options 里的 slot(排内从 1 数的物理槽号,画面从左到右);
    #: 取值时机 = 本帧认一遍、排好序以后。给 agent 的 difficulty 按它给 None,options.difficulty 照旧给 bot 用的 1。
    difficulty_unread: frozenset[int] = frozenset()
    refresh_left: int | None = None
    refresh_point: tuple[int, int] | None = None


def read_encounter_frame(ctx: SrContext, screen: MatLike) -> EncounterFrameReading:
    """认一遍:从一张遭遇节点截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_encounter_screen``。
    候选与剩余次数在同一帧上各读一次。
    """
    rd = read_encounter_refresh_count(ctx, screen)
    options, difficulty_unread = read_encounter_options_detailed(ctx, screen)
    return EncounterFrameReading(
        options=options,
        difficulty_unread=difficulty_unread,
        refresh_left=(rd[0] if rd is not None else None),
        refresh_point=(rd[1] if rd is not None else None),
    )


# ===== 投资策略/投资环境 刷新计数 reader(观察通道)=====
# 两屏交互模型不同构:策略屏逐卡刷新(每卡一组「刷新圆钮 + 刷新次数N」,N 独立扣减),
# 环境屏整组重掷(单个全局钮 + 「剩余次数:N」);正则两支对应两屏冒号形态(策略屏无冒号、环境屏全角冒号)。
_INVEST_REMAIN_RE = re.compile(r'剩余次数\s*[：:]\s*(\d+)')
_INVEST_REFRESH_COUNT_RE = re.compile(r'刷新次数\s*(\d+)')
# 计数行 OCR 带:优先读 screen_info 建档区域(策略屏「区域-刷新次数行」/环境屏「区域-剩余次数行」),
# 缺失/读失败回退下方同值兜底常量;带只裁 OCR 量,点击坐标走文本锚定偏移、非本带。环境屏 x 上界 1000 避开「确认」按钮。
_INVEST_STRATEGY_COUNT_RECT = Rect(300, 830, 1560, 880)
_INVEST_ENV_COUNT_RECT = Rect(300, 955, 1000, 1010)
# kind → (画面名, area 名,兜底 rect);未知 kind 沿 env 支(与原三元选择同语义)。
_COUNT_RECT_SPECS: dict[str, tuple[str, str, Rect]] = {
    'strategy': ('货币战争-投资策略', '区域-刷新次数行',
                 _INVEST_STRATEGY_COUNT_RECT),
    'env': ('货币战争-投资环境', '区域-剩余次数行', _INVEST_ENV_COUNT_RECT),
}


def read_invest_refresh_counts(
        ctx: SrContext, screen: MatLike,
        kind: str) -> list[tuple[int, int, int]]:
    """OCR 投资屏刷新计数 → [(count, 文本中心x, 文本中心y), ...](纯读);读不到 → [](有无授予由调用方判定)。
    kind = 'strategy'(逐卡计数,可多条)/ 'env'(全局计数,至多一条);文本中心供文本锚定刷新圆钮。
    走 list 形态 OCR API 非 map:多卡计数常态同文,map 按文本为键会丢位;条数不足时先裁剪再识别补读一次取多者。
    """
    _screen_name, _area_name, _fallback = _COUNT_RECT_SPECS.get(
        kind, _COUNT_RECT_SPECS['env'])
    try:
        rect = _area_rect(ctx, _area_name, _screen_name) or _fallback
    except Exception:   # noqa: BLE001  画面档读取失败安全,回退兜底带
        rect = _fallback
    pattern = (_INVEST_REFRESH_COUNT_RE if kind == 'strategy'
               else _INVEST_REMAIN_RE)

    def _read(crop_first: bool) -> list[tuple[int, int, int]]:
        out: list[tuple[int, int, int]] = []
        for r in ctx.ocr_service.get_ocr_result_list(
                image=screen, rect=rect, color_range=None, crop_first=crop_first):
            m = pattern.search(r.data or '')
            if m is None:
                continue
            c = r.center
            out.append((int(m.group(1)), int(c.x), int(c.y)))
        return out

    out = _read(False)
    expected = 3 if kind == 'strategy' else 1
    if len(out) < expected:
        reread = _read(True)
        if len(reread) > len(out):
            out = reread
    out.sort(key=lambda t: t[1])
    return out


# x 就近配对容差 = 半槽距(槽距 ~500px;计数文本实测距槽标志 ≤ ~20px)。
# 超界落 None 按读缺处理,防邻槽计数被误配颠覆「计数>0 才点」的门(fail-closed:误配最坏多试一次点击)。
_PAIR_X_TOL = 250


def pair_refresh_counts_to_slots(
        counts: list[tuple[int, int, int]],
        slot_xs: list[int]) -> list[tuple[int, int, int] | None]:
    """把逐卡计数文本按 x 就近配对到画面槽(策略屏三槽;纯函数可单测):每槽取最近一条,一条只配一槽,超半槽距 → 该槽 None = 读缺。
    槽序 = slot_xs 下标(画面左→右 0 基;CwActionRefreshInvestCardsParam.slots 为 1 基槽号,按下标 = 槽号 − 1 取本列表)。
    缺口落 None,调用方按无授予处理。
    """
    remaining = list(range(len(counts)))
    out: list[tuple[int, int, int] | None] = []
    for sx in slot_xs:
        if not remaining:
            out.append(None)
            continue
        best = min(remaining, key=lambda k: abs(counts[k][1] - sx))
        if abs(counts[best][1] - sx) > _PAIR_X_TOL:
            out.append(None)
            continue
        remaining.remove(best)
        out.append(counts[best])
    return out


# 补给选项 y 带,覆盖两种布局:① 单装备行(角色名 cy513-567 / 装备名 cy~648-716);
# ② 双装备行(每列 角色+2 装备,第一行 y≈648、第二行 y≈748-749)——上界必须盖住第二行,735 会整行漏读,放宽到 780。
# 箱卡组合帧行位同①,两带不分档。
_SUPPLY_CHAR_Y: tuple[int, int] = (500, 600)
_SUPPLY_EQUIP_Y: tuple[int, int] = (640, 780)
_SUPPLY_CARD_CLICK_Y: int = 550   # 卡身选中 y(实机卡身选中行实测值;点卡身不开对话直接选中)
# x 链式聚簇阈值(同列互距;装备文本与卡名行识别标志共用):列距 ~352,同列内装备文本中心互距 ≤~60、
# 识别标志中心互距 ≤~76,邻列识别标志间距 ≥~277,取 200 双侧留余量;超阈值 = 邻列(防裂簇)。
_SUPPLY_COL_GAP: int = 200
_SUPPLY_COL_X_TOL: int = 150      # 簇心归识别标志/孤儿判差与 SIFT 命中归簇共用容差
# 150 容差依据:簇心(装备名 OCR 文本中心均值,非图标中心)距本列卡名行识别标志最差 ~127、距邻列识别标志 ≥~268,双侧留余量。
# 钻装备名检测集 = kernel/cw_obs_core.DIAMOND_EQUIP_NAMES(游戏装备真值,读数域共用,勿在本模块另抄一份)。

# ===== 卡名行类型判别(文本优先,不靠卡面图形)=====
# 类型值域以 kernel/cw_events.SupplyOption.kind docstring 为准,本模块只产三值封闭集。
SUPPLY_ANCHOR_KIND_CHAR: str = 'char'
SUPPLY_ANCHOR_KIND_BOX: str = 'supply_box'
SUPPLY_ANCHOR_KIND_UNKNOWN: str = 'unknown'
#: 同一行里并列时的取舍序:角色名单命中 > 武装箱 > 未知。
_SUPPLY_ANCHOR_KIND_RANK: dict[str, int] = {
    SUPPLY_ANCHOR_KIND_CHAR: 0, SUPPLY_ANCHOR_KIND_BOX: 1, SUPPLY_ANCHOR_KIND_UNKNOWN: 2,
}

# 武装箱名真值表,数据源 = BWIKI 武装箱道具词条(cw_item_lookup 武装箱分类口径);箱是道具非装备、不在装备注册表。
# 判别走「武装箱」子串(抗 OCR 噪声与 •/· 分隔符变体;角色注册表无含「武装箱」的名字,零误判)。
# 教学关「武装箱 5 选 1」形态是否带装备行未采证,读链按可选装备行兼容;进阶/特权/阿哈变体同收防漏。
SUPPLY_ANCHOR_BOX_NAMES: frozenset[str] = frozenset({
    '简易武装箱', '进阶武装箱', '特权武装箱', '阿哈•简易武装箱',
})
_BOX_NAME_MARK: str = '武装箱'


def _classify_anchor_text(text: str) -> tuple[str, str]:
    """卡名行文本三分类(纯函数,判别序 = 角色 → 武装箱 → 未知)。
    角色名单命中 → (char, 注册表规范名——消费方按它查注册表);含「武装箱」子串 → (supply_box, OCR 原文)。
    其余 → (unknown, OCR 原文):未知不丢、保留原文,禁猜类型。
    """
    name = canonical_char_name(text)
    if name is not None:
        return SUPPLY_ANCHOR_KIND_CHAR, name
    if _BOX_NAME_MARK in text:
        return SUPPLY_ANCHOR_KIND_BOX, text
    return SUPPLY_ANCHOR_KIND_UNKNOWN, text


def _dedupe_supply_anchors(
        anchors_in: list[tuple[int, int, str, str]]) -> list[tuple[int, str, str]]:
    """卡名行识别标志按列去重(纯函数,可单测):同一列只留一条,交回 ``_group_supply_columns`` 用的三元组。
    ``anchors_in`` = (文本中心 x, 文本中心 y, 类型, 文本)。卡名行 y 带里会连卡名行上方的羁结名行一起读到,
    两条都当识别标志时一列会拆成两条选项:x 序链式聚簇(相邻间距 ≤ ``_SUPPLY_COL_GAP`` 同列),每簇留最靠下的一条;
    同一行并列按 ``_SUPPLY_ANCHOR_KIND_RANK``,再并列取最靠左。返回按 x 升序。
    """
    clusters: list[list[tuple[int, int, str, str]]] = []
    for a in sorted(anchors_in, key=lambda a: a[0]):
        if clusters and a[0] - clusters[-1][-1][0] <= _SUPPLY_COL_GAP:
            clusters[-1].append(a)
        else:
            clusters.append([a])
    kept = [min(c, key=lambda a: (-a[1], _SUPPLY_ANCHOR_KIND_RANK[a[2]], a[0]))
            for c in clusters]
    return [(a[0], a[2], a[3]) for a in kept]


def _sift_detect_diamonds(ctx: SrContext, screen: MatLike,
                          equip_xs: list[int]) -> list[tuple[int, int]]:
    """SIFT 主通道:补给卡装备 icon 区扫三钻模板 → 命中点 (x, y) 列表;命中→列的归簇在 _group_supply_columns。
    扫描区 = 装备文本 x 范围外扩 × 装备区 y 带 580-780(覆盖双排第二行 748-749);右界由 screen 实宽派生(不假定 1920)。
    模板库缺/零命中 → [](调用方落文本兜底)。纯读。
    """
    if not equip_xs:
        return []
    from sr_od.application.currency_war.obs.cw_equipment import (
        ensure_equip_sift_templates,
        read_equips,
    )
    templates = ensure_equip_sift_templates(ctx)
    if not templates:
        return []
    diamond_tms = {n: t for n, t in templates.items() if n in DIAMOND_EQUIP_NAMES}
    if not diamond_tms:
        return []
    x1 = max(0, min(equip_xs) - 160)
    x2 = min(screen.shape[1] - 1, max(equip_xs) + 160)
    hits = read_equips(screen, diamond_tms, equip_rect=(x1, 580, x2, 780))
    return [(hx, hy) for _name, (hx, hy), _inl, _badge, _may_be in hits]


def _group_supply_columns(
        anchors_in: list[tuple[int, str, str]],
        equips: list[tuple[int, int, str]],
        sift_hits: list[tuple[int, int]] | None = None,
) -> list[tuple[SupplyOption, int]]:
    """补给选项归并纯函数(离线单测入口,OCR 读链只喂坐标与文本):卡名行文本定列骨架,装备簇按 x 就近归列;
    识别标志入参每列一条,由 :func:`_dedupe_supply_anchors` 去重后交入;
    输出按画面物理列序左→右 (SupplyOption, 点击 x),slot 1 基;点击 x = 有装备列簇首件(y 序)文本中心 x,无装备列 = 卡名行 x;
    未被认领的装备簇(超容差/零识别标志兜底)自成孤儿列(char/kind 空缺省),不并入邻列;无簇识别标志 = 无装备列(equip='')。
    """
    sift_hits = list(sift_hits or ())
    # 1) 装备 x 链式聚簇:相邻间距 ≤ 阈值即同簇;列距远大于阈值,不会裂簇或并簇。
    clusters: list[list[tuple[int, int, str]]] = []
    for ex, ey, ename in sorted(equips, key=lambda e: e[0]):
        if clusters and ex - clusters[-1][-1][0] <= _SUPPLY_COL_GAP:
            clusters[-1].append((ex, ey, ename))
        else:
            clusters.append([(ex, ey, ename)])
    # 簇心 = 簇内装备名 OCR 文本中心 x 均值(非图标中心)
    centers = [sum(e[0] for e in c) // len(c) for c in clusters]
    # 2) 列骨架 = 卡名行识别标志
    anchors = sorted(anchors_in, key=lambda a: a[0])
    # 3) 簇归识别标志:每簇取最近识别标志,≤容差且未被占 → 归入;否则孤儿簇
    cluster_to_anchor: dict[int, int] = {}
    taken: set[int] = set()
    if anchors:
        for ci, center in enumerate(centers):
            ai = min(range(len(anchors)),
                     key=lambda k: abs(anchors[k][0] - center))
            if abs(anchors[ai][0] - center) <= _SUPPLY_COL_X_TOL \
                    and ai not in taken:
                cluster_to_anchor[ci] = ai
                taken.add(ai)
    # 4/5) 列装配:识别标志列(有簇 = 装备列,无簇 = 无装备列)+ 孤儿簇列;排序 x 键 = 识别标志列取识别标志 x、孤儿簇取簇首件 x。
    # 列距远大于簇心-识别标志最差距离,两键混排不翻转相邻列序。
    anchor_to_cluster = {ai: ci for ci, ai in cluster_to_anchor.items()}
    # 元素 = (排序 x,类型,识别标志文本,簇成员(y 序)|[],簇下标|None)
    columns: list[tuple[int, str, str, list[tuple[int, int, str]], int | None]] = []
    for ai, (ax, akind, aname) in enumerate(anchors):
        ci = anchor_to_cluster.get(ai)
        if ci is None:
            columns.append((ax, akind, aname, [], None))    # 无装备列
        else:
            members = sorted(clusters[ci], key=lambda e: e[1])
            columns.append((ax, akind, aname, members, ci))
    for ci, _members in enumerate(clusters):
        if ci not in cluster_to_anchor:
            members = sorted(clusters[ci], key=lambda e: e[1])
            columns.append((members[0][0], '', '', members, ci))   # 孤儿簇列
    columns.sort(key=lambda col: col[0])
    # SIFT 命中归簇(最近簇心 ≤ 容差)→ 簇下标集,再映射到排序后列位
    sift_clusters: set[int] = set()
    for hx, _hy in sift_hits:
        if not centers:
            break
        ci = min(range(len(centers)), key=lambda k: abs(centers[k] - hx))
        if abs(centers[ci] - hx) <= _SUPPLY_COL_X_TOL:
            sift_clusters.add(ci)
    out: list[tuple[SupplyOption, int]] = []
    for slot, (_col_x, kind, anchor_name, members, ci) in enumerate(columns, 1):
        names = [m[2] for m in members] if members else ['']
        click_x = members[0][0] if members else _col_x
        has_d = (ci in sift_clusters if ci is not None else False) or any(
            n in DIAMOND_EQUIP_NAMES for n in names)
        out.append((SupplyOption(slot=slot,
                                 char=anchor_name if kind == SUPPLY_ANCHOR_KIND_CHAR else '',
                                 equip=names[0],
                                 has_diamond=has_d,
                                 extra_equips=tuple(names[1:]),
                                 kind=kind or SUPPLY_ANCHOR_KIND_CHAR,
                                 anchor_text=anchor_name),
                    click_x))
    return out


def read_supply_options(ctx: SrContext, screen: MatLike) -> list[tuple[SupplyOption, Point]]:
    """OCR 补给选项(列 = 选项 = 卡 + 装备组,非穿戴语义)→ [(SupplyOption, 卡身点击点)],按列 x 左→右;读不到 → [](调用方禁盲选派发)。
    卡名行 y 带里会连卡名行上方的羁结名行一起读到；识别标志先经 :func:`_dedupe_supply_anchors` 按列去重(每列留最靠下的一条)，再归并。
    列数动态探测勿写死(效果可增减列、每列装备 1→2 件);箱卡 = 一个选项两物体,箱本体是道具非装备,箱名经 SupplyOption.anchor_text 保留。
    走 list 形态 OCR API 非 map:同名卡常态多张(箱卡局五卡同名),map 按文本为键会丢位。
    """
    results = ctx.ocr_service.get_ocr_result_list(
        image=screen, rect=None, color_range=None, crop_first=False,
    )
    equips: list[tuple[int, int, str]] = []   # (cx, cy, name)
    anchors: list[tuple[int, int, str, str]] = []  # (cx, cy, kind, 卡名行原文)三分类产物
    for r in results:
        text = r.data or ''
        if not text or len(text) < 2:
            continue
        cx, cy = r.center.x, r.center.y
        if _SUPPLY_EQUIP_Y[0] <= cy <= _SUPPLY_EQUIP_Y[1]:
            equips.append((cx, cy, text))
        elif _SUPPLY_CHAR_Y[0] <= cy <= _SUPPLY_CHAR_Y[1]:
            kind, anchor_name = _classify_anchor_text(text)
            anchors.append((cx, cy, kind, anchor_name))
    # 钻识别双通道:主 = SIFT 扫装备 icon 区三钻模板(命中点在归并纯函数内按最近簇心承接);
    # 兜底 = 装备名精确匹配(纯函数内 any;OCR 艺术字形变风险);两通道任一命中即钻。
    sift_hits = _sift_detect_diamonds(ctx, screen,
                                      [ex for ex, _ey, _n in equips])
    return [(opt, Point(click_x, _SUPPLY_CARD_CLICK_Y))
            for opt, click_x in _group_supply_columns(
                _dedupe_supply_anchors(anchors), equips, sift_hits)]


# ===== 补给节点 刷新计数 / 顶部节点条 reader(观察通道)=====
#: 补给节点画面名(assets/game_data/screen_info/currency_war_supply.yml)。
SUPPLY_SCREEN: str = '货币战争-补给'
#: 「剩余次数:N」文字的建档区域;刷新圆钮在它左边固定偏移处。
A_SUPPLY_REFRESH_TEXT: str = '文本-剩余次数'
#: 顶部节点条「备战阶段 X-Y」的建档区域。
A_SUPPLY_NODE_BAR: str = '标识-备战阶段'
#: 刷新圆钮相对「剩余次数:N」文字中心的横向偏移(像素;圆钮在文字左边)。
#: 画面 op 的刷新点击和给 agent 的点击点都从这里取。
SUPPLY_REFRESH_BTN_DX: int = -100
#: 建档区域的识别带外扩余量(像素):文字框和建档矩形边缘相切时会漏配。
_OCR_BAND_PAD_X: int = 30
_OCR_BAND_PAD_Y: int = 15

_SUPPLY_REMAIN_RE = re.compile(r'剩余次数\s*[：:]\s*(\d+)')
#: 顶部节点条「备战阶段 X-Y」的读数形态(两位数 "1-3" / 修饰局 "1-10")。
_NODE_BAR_RE = re.compile(r'(\d{1,2})\s*-\s*(\d{1,2})')


def _ocr_band(ctx: SrContext, area_name: str) -> Rect | None:
    """补给画面一个建档区域的识别带(矩形四边外扩余量);区域没建档 = None。"""
    r = _area_rect(ctx, area_name, SUPPLY_SCREEN)
    if r is None:
        return None
    return Rect(max(0, r.x1 - _OCR_BAND_PAD_X), max(0, r.y1 - _OCR_BAND_PAD_Y),
                r.x2 + _OCR_BAND_PAD_X, r.y2 + _OCR_BAND_PAD_Y)


def read_supply_refresh_count(ctx: SrContext, screen: MatLike) -> tuple[int, tuple[int, int]] | None:
    """OCR 补给屏「剩余次数:N」→ ``(剩余次数, 文字中心)``;读不到 / 区域没建档 → None。

    识别带 = 建档「文本-剩余次数」矩形外扩余量;整帧识别后按带过滤(小框裁剪会漏检)。
    全角/半角冒号都认(OCR 渲染不一)。纯读。
    """
    band = _ocr_band(ctx, A_SUPPLY_REFRESH_TEXT)
    if band is None:
        return None
    ocr_map = ctx.ocr_service.get_ocr_result_map(
        image=screen, rect=band, color_range=None, crop_first=False,
    )
    for text, mrl in ocr_map.items():
        if mrl.max is None:
            continue
        m = _SUPPLY_REMAIN_RE.search(text)
        if m:
            return int(m.group(1)), (int(mrl.max.center.x), int(mrl.max.center.y))
    return None


def read_supply_node_bar(ctx: SrContext, screen: MatLike,
                         node_seqs: dict[int, tuple[str, ...]] | None) -> NodePos | None:
    """顶部节点条「备战阶段 X-Y」→ (位面, 轮次);读不到 / 值域外 / 区域没建档 → None,调用方跳过不猜。
    值域守卫:位面 1-3、轮次不超过该位面的轮次上限(node_round_cap)——OCR 抓错别的文字当没读到。
    node_seqs = 状态容器里各位面的节点序列;没有对局上下文给 None,上限按默认表。
    """
    band = _ocr_band(ctx, A_SUPPLY_NODE_BAR)
    if band is None:
        return None
    ocr_map = ctx.ocr_service.get_ocr_result_map(
        image=screen, rect=band, color_range=None, crop_first=False,
    )
    for text, mrl in ocr_map.items():
        if mrl.max is None:
            continue
        m = _NODE_BAR_RE.search(text)
        if m:
            plane, rnd = int(m.group(1)), int(m.group(2))
            if 1 <= plane <= 3 and 1 <= rnd <= node_round_cap(plane, node_seqs):
                return plane, rnd
    return None


@dataclass
class SupplyFrameReading:
    """补给节点一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。
    给 agent 的那一份读不到时给 ``null``,见 ``architecture.md``「画面观察器」一节。
    options: 各列选项和点卡身的点击点,画面从左到右;一列都没读到 = 空表。
    refresh_left: 「剩余次数:N」里的 N;读缺 = None。
    refresh_point: 「剩余次数:N」文字的中心;读缺 = None。
    node_pos: 顶部节点条读出的 (位面, 轮次);读不到 = None。
    """

    options: list[tuple[SupplyOption, Point]] = field(default_factory=list)
    refresh_left: int | None = None
    refresh_point: tuple[int, int] | None = None
    node_pos: NodePos | None = None


def read_supply_frame(ctx: SrContext, screen: MatLike,
                      node_seqs: dict[int, tuple[str, ...]] | None) -> SupplyFrameReading:
    """认一遍:从一张补给节点截图读出全部读数(选项 + 刷新剩余 + 顶部节点条)。

    不点击、不截图、不写状态——写状态在 ``observe_supply_node_screen``。
    """
    options = read_supply_options(ctx, screen)
    rd = read_supply_refresh_count(ctx, screen)
    return SupplyFrameReading(
        options=options,
        refresh_left=(rd[0] if rd is not None else None),
        refresh_point=(rd[1] if rd is not None else None),
        node_pos=read_supply_node_bar(ctx, screen, node_seqs),
    )
