"""货币战争 **节点选项观测**:遭遇/补给/伙伴 overlay 截图 → ``EncounterOption`` 等
(候选经画面 op report 落状态容器 payload;决策消费 = 策略层 ``mandate_v1``
各画面 ``decide`` 与 kernel ``decide_planner`` 等剩余钩子)。

与 ``cw_observation``(备战屏 reads)分模块:本模块只管**节点 overlay 的选项读取**(decide_* 的输入)。
决策接入调用 audit(``.debug/temp/currency_war/decision_wiring_audit.md``):这些 decide_*
策略钩子早已就绪,缺的是 **reader** —— 本模块补 reader,handler 才能调 decide_* 用真数据(非硬编码默认)。

每 reader 纯函数(可单测,喂 fixture OCR);坐标/带状过滤来自实机建档
(``docs/game/screens/currency_war_encounter.md`` 等)。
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
)
from sr_od.context.sr_context import SrContext

# 遭遇卡标题「遭遇其X」→ X 中文数字 → 难度档(其一=1 … 其六=6;
# 难度轴消费 = 策略层 encounter_pick 能力态/经验档层判据)。
# ⚠️ 「一」笔画细,paddle OCR 常**漏读**(左卡=易卡=其一,OCR 成「遭遇其」无数字,实机 baseline 核实)
#→ 数字设**可选**:无数字 → 默认难度 1(即漏了「一」的易卡)。其四(四 笔画清)读得稳。
_CN_NUM: dict[str, int] = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6}
_TITLE_RE = re.compile(r'遭遇其([一二三四五六])?')
# 奖励文本带(「奖励预览」标签 y≈568 下方,y≈600-690;排除标签本身)。实机 baseline 核实。
_REWARD_Y_LO, _REWARD_Y_HI = 600, 695
_REWARD_LABEL = '奖励预览'


def read_encounter_options(ctx: SrContext, screen: MatLike) -> list[EncounterOption]:
    """OCR 遭遇屏两张(或多)卡 → ``EncounterOption`` 列表(difficulty 从标题其X;reward 从奖励带)。

    遭遇**选项 UI 不显词缀**(词缀战后才显;design 08 的 affix 分支对此屏 N/A)→ ``affixes=[]``。
    按 title center-x 左→右排序 → ``idx``。决策消费 = 策略层
    ``mandate_v1/encounter_pick.decide``(能力态直通形:κ_S 三态 + 经验
    档层 + 奖励 tiebreak;不消费阵容成型度——判据语义权威版本 =
    skill strategy/31 号稿)。读不到 title(OCR 漏/非遭遇屏)→ 返 []
    (画面 op act 空候选零点击 round_success
    终结返回主循环重新识别画面,禁盲选派发——选卡确认不可逆消耗本节点;screens/encounter.md §4/§8)。
    """
    ocr_map = ctx.ocr_service.get_ocr_result_map(
        image=screen, rect=None, color_range=None, crop_first=False,
    )
    # 1) 找卡标题「遭遇其X」(X 可选,漏读「一」→ 无数字)→ (center_x, difficulty)
    cards: list[tuple[int, int]] = []
    for text, mrl in ocr_map.items():
        if mrl.max is None:
            continue
        m = _TITLE_RE.search(text)
        if m is None:
            continue
        num_str = m.group(1)
        num = _CN_NUM.get(num_str) if num_str else 1   # 无数字 = 「一」漏读 → 难度 1(易卡)
        cards.append((mrl.max.center.x, num))
    cards.sort(key=lambda c: c[0])
    if not cards:
        return []
    # 2) 奖励文本(奖励带内、≥2 字、非标签)→ 按 x 就近归卡
    rewards: list[tuple[int, str]] = []
    for text, mrl in ocr_map.items():
        if mrl.max is None or text == _REWARD_LABEL or len(text) < 2:
            continue
        cy = mrl.max.center.y
        if _REWARD_Y_LO <= cy <= _REWARD_Y_HI:
            rewards.append((mrl.max.center.x, text))
    opts: list[EncounterOption] = []
    for idx, (cx, diff) in enumerate(cards):
        nearest = min(rewards, key=lambda r: abs(r[0] - cx))[1] if rewards else ''
        opts.append(EncounterOption(
            idx=idx, difficulty=diff, affixes=[],
            rewards=[nearest] if nearest else [],
        ))
    return opts


# 「剩余次数：N」(底行,「选择」按钮左侧;其左的圆箭头图标 = 分支刷新按钮)。分支刷新 =
# 优势布局「分支刷新」授予的能力(每局 1 次,重置两卡难度与奖励;bwiki 优势布局表,
# docs/game/currency_war/data/advantage_layouts.md;competitors.md 节点表同口径)。
# 未激活该布局时此行是否显示未采证 → 读不到按无刷新处理(失败安全)。
_REMAIN_RE = re.compile(r'剩余次数\s*[：:]\s*(\d+)')
# 计数行 OCR 带(归档帧 sr-od-test/screens/货币战争-遭遇节点/default.webp:文本 ≈(730-845,900)。
# x 上界收到 1000:避开「选择」按钮文本区;正则本身已滤非「剩余次数」文本,带只是省 OCR 量)。
_REMAIN_RECT = Rect(300, 840, 1000, 960)


def read_encounter_refresh_count(ctx: SrContext, screen: MatLike) -> tuple[int, tuple[int, int]] | None:
    """OCR「剩余次数:N」→ ``(剩余次数, 文本中心点)``;读不到 → ``None``。

    文本中心供 handler **文本锚定**分支刷新圆钮(圆钮 = 文本左侧固定偏移,与投资策略
    ``_try_click_refresh`` 同模式——单帧证据不足判文本位置漂移形态,固定 area 不可行)。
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
#: 归档帧 sr-od-test/screens/货币战争-遭遇节点/default.webp 上模板匹配与轮廓两种办法量的:
#: 圆钮中心 ≈(671,899)、文字中心 ≈(771,897)。画面 op 的刷新点击和给 agent 的点击点都从这
#: 里取;偏移错 = 刷新点不中,画面 op 结束本次访问后外循环重进重读。
ENCOUNTER_REFRESH_BTN_DX: int = -100


@dataclass
class EncounterFrameReading:
    """遭遇节点一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        options: 候选卡(难度档 + 奖励),画面从左到右;一张都没读到 = 空表。
        refresh_left: 「剩余次数:N」里的 N;读缺 = None。
        refresh_point: 「剩余次数:N」文字的中心;读缺 = None。
    """

    options: list[EncounterOption] = field(default_factory=list)
    refresh_left: int | None = None
    refresh_point: tuple[int, int] | None = None


def read_encounter_frame(ctx: SrContext, screen: MatLike) -> EncounterFrameReading:
    """认一遍:从一张遭遇节点截图读出全部读数。

    不点击、不截图、不写状态——写状态在 ``observe_encounter_screen``。
    候选与剩余次数在同一帧上各读一次。
    """
    rd = read_encounter_refresh_count(ctx, screen)
    return EncounterFrameReading(
        options=read_encounter_options(ctx, screen),
        refresh_left=(rd[0] if rd is not None else None),
        refresh_point=(rd[1] if rd is not None else None),
    )


# ===== 投资策略/投资环境 刷新计数 reader(观察通道)=====
# 两屏交互模型不同构(归档帧实证,三张):策略屏逐卡刷新(每卡一组
# 「刷新圆钮 icon + 刷新次数N」,N 独立扣减)/ 环境屏整组重掷(单个全局钮 +
# 剩余次数:N)。正则族两支 = 两屏冒号/无冒号形态(策略屏「刷新次数1」无冒号、
# 环境屏「剩余次数：1」全角冒号,均为已登记 OCR 实证)。
_INVEST_REMAIN_RE = re.compile(r'剩余次数\s*[：:]\s*(\d+)')
_INVEST_REFRESH_COUNT_RE = re.compile(r'刷新次数\s*(\d+)')
# 计数行 OCR 带:单一真相源 = screen_info(策略屏「区域-刷新次数行」/环境屏
# 「区域-剩余次数行」,读经 ``_area_rect``;缺失/读失败回退下方同值兜底常量,
# 失败安全)。带只裁 OCR 量,不承点击坐标真相——点击走文本锚定偏移,非本带。
# - 策略屏:三组「刷新次数N」文本 y≈841-869、x≈421-1530(归档帧 CV/OCR 实测;
#   旧 docstring 记 y≈841 与归档帧一致)。
# - 环境屏:「剩余次数：N」文本 x≈703-842、y≈969-997;x 上界 1000 避开「确认」
#   (x≥1054)文本区。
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
    """OCR 投资屏刷新计数 → ``[(count, 文本中心x, 文本中心y), ...]``(纯读)。

    kind = 'strategy'(逐卡计数,可多条)/ 'env'(全局计数,至多一条;正则同
    支兼容「剩余次数:0」等形态)。读不到 → [](无授予/读缺的判定归调用方,
    失败安全)。OCR 裁剪带取 screen_info 对应 area(缺失回退同值兜底常量)。
    文本中心供 handler 文本锚定刷新圆钮(单帧证据不足判文本漂移
    形态,固定 area 不可行——遭遇屏先例同款)。计数 0 的灰置态可读(归档帧
    card3_refreshed 实证:灰置但清晰,对比度 ~150 仍在 OCR 可读域)。
    **走 list 形态 API**(get_ocr_result_list 非 map):策略屏三卡计数常态同文
    (「刷新次数1」×3),map 按文本为键会收敛成一_entry 丢位(ocr_service.
    convert_list_to_map),list 按检测逐条保留位置——三槽计数齐读的前提。

    整图识别路径会漏掉计数末尾那个细长的数字(实机见过同一帧整图路径读成「剩余次数：」、
    先裁剪再识别读出「剩余次数：1」)。读到的条数不足(环境屏 1 条、策略屏 3 条)时,
    对同一块区域先裁剪再识别补读一次,取条数多的那次;读够了不补,平时不多花时间。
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


# x 就近配对容差(执行层几何常量,非策略数值):三卡槽识别标志 x ≈{460,960,1460}
# (槽距 ~500px),计数文本实测距槽识别标志 ≤ ~20px(归档帧 V7)——取半槽距 250 为
# 「这条计数属于这槽」的布局推导上界;超界 = 读缺形态(如中槽文本漏读时其右
# 邻文本相距 514px)→ 落 None,防邻槽计数被误配颠覆「计数>0 才点」的权威闸
# (fail-closed 方向:误配最坏多试一次点击)。
_PAIR_X_TOL = 250


def pair_refresh_counts_to_slots(
        counts: list[tuple[int, int, int]],
        slot_xs: list[int]) -> list[tuple[int, int, int] | None]:
    """把逐卡计数文本按 x 就近配对到画面槽(策略屏三槽;纯函数可单测)。

    每槽取 x 距离最近的一条计数文本,一条只配一槽(防同文本重复消费);
    距离超 ``_PAIR_X_TOL``(半槽距)→ 该槽落 None = 读缺。槽序 = slot_xs 下标
    (画面左→右,与 CwActionRefreshInvestCardsParam.slots 同坐标系——画面
    选项序 0 基)。计数条数 ≠ 槽数
    (读缺/碎片)时缺口落 None,调用方按无授予处理(失败安全)。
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


# 补给选项 y 带。多样本核对(66 帧存档离线 OCR 交叉核对)两种布局:
# ① 单装备行:角色名 cy513-567 / 装备名 cy~648-716;② 双装备行(每列 角色+2 装备,
# 「过剩经费」类修饰局):第一行 y≈648、**第二行 y≈748-749** —— 旧上界 735 使②
# 整行漏读(10 选只读出 4,补给选卡输入读残)。上界放宽到 780:实测各帧 750-780
# 无任何文本中心(最近下方元素「已选择/确认」在 y≥920,余量充足);①布局帧放宽
# 前后结果逐一相同。箱卡组合帧(武装箱+装备)行位同①:箱名 cy≈565(卡名行
# 即原角色名行位)、装备名 cy≈700,两带不额外分档。
_SUPPLY_CHAR_Y: tuple[int, int] = (500, 600)
_SUPPLY_EQUIP_Y: tuple[int, int] = (640, 780)
_SUPPLY_CARD_CLICK_Y: int = 550   # 卡身选中 y(实机卡身选中行实测值;点卡身不开对话直接选中)
# 装备文本 x 聚簇阈值(同列互距):归档帧实证列距 ~352、列内双排装备名
# 文本中心 x 漂移 ≤~60(图标 x 列内稳定、名 x 因名长漂移),200 双侧余量在案;
# 超阈值 = 邻列装备(裂簇防线)。
_SUPPLY_COL_GAP: int = 200
_SUPPLY_COL_X_TOL: int = 150      # 簇心归识别标志/孤儿判差与 SIFT 命中归簇共用容差
# (实证:簇心 = 装备名 OCR 文本中心均值,非图标中心——名长右移显著;
#  簇心-自身识别标志最差 ~112(5 字件名 × 2 字角色名,单排帧)、-邻识别标志 ≥~240,
#  150 容差双侧余量 ~38/~90;样本属弱证据,超宽卡面理论形态可破,实机首遇补帧)
# 钻装备名检测集单一源 = kernel/cw_obs_core.DIAMOND_EQUIP_NAMES(游戏装备
# 真值,读数域共用)。本模块消费 = SIFT 模板筛(_sift_detect_diamonds)+
# 归并纯函数内文本兜底(装备名精确匹配,any 遍历全列件名)。

# ===== 卡名行类型判别(文本优先,不靠卡面图形)=====
# 类型值域(单一源 = kernel/cw_events.SupplyOption.kind docstring;本模块
# 只产三值封闭集,消费方按 SupplyOption 契约读)。
SUPPLY_ANCHOR_KIND_CHAR: str = 'char'
SUPPLY_ANCHOR_KIND_BOX: str = 'supply_box'
SUPPLY_ANCHOR_KIND_UNKNOWN: str = 'unknown'

# 武装箱名真值表(BWIKI 武装箱道具词条,cw_item_lookup 武装箱分类口径,
# 2026-11-28 拉取;效果 = 点击开启从对应品质装备四选一,道具本体非装备,
# 不在装备注册表)。表 = 真值登记面,判别走「武装箱」子串(:func:
# _classify_anchor_text)——子串判别抗 OCR 噪声与「阿哈•简易武装箱」类
# 分隔符变体(•/· 渲染不一),且角色注册表(cw_chars.CHARACTERS)无含
# 「武装箱」的名字,零误判面。补给屏出现箱卡的已知途径:
# ① 奇遇「绷带猫把所有补给阶段角色改造成了装备箱」(本局奇遇.md §2.10;
#    实机帧 20261128_210838:五列全为「简易武装箱+装备」组合卡);
# ② 教学关形态「武装箱 5 选 1」(补给画面卡简介在案,无帧存档——是否
#    带装备行未采证,读链按可选装备行兼容);
# ③ 进阶/特权/阿哈变体 = 同族道具,补给屏未见实帧,表全收防漏。
SUPPLY_ANCHOR_BOX_NAMES: frozenset[str] = frozenset({
    '简易武装箱', '进阶武装箱', '特权武装箱', '阿哈•简易武装箱',
})
_BOX_NAME_MARK: str = '武装箱'
#: 角色名里间隔号的文字识别变体。注册表的规范名用间隔号「·」(U+00B7);画面上同一个位置两种读法都
#: 出现过(同一张帧上相邻两列,一列读成间隔号、一列读成圆点),所以按名查注册表之前先把这一族换成间隔号。
_CHAR_NAME_SEP_CANON: str = '·'
_CHAR_NAME_SEP_RE: re.Pattern[str] = re.compile('[•‧∙・]')   # U+2022 圆点 / U+2027 / U+2219 / U+30FB


def _classify_anchor_text(text: str) -> tuple[str, str]:
    """卡名行文本三分类(纯函数,判别序 = 角色 → 武装箱 → 未知)。

    1. 角色名 roster 命中(``get_char``;查之前先把间隔号的识别变体换成规范间隔号)→
       (kind='char', 注册表规范名)——消费方按这个名字查注册表,所以给规范名而不是识别原文;
    2. 含「武装箱」子串 → (kind='supply_box', OCR 原文);
    3. 其余 → (kind='unknown', OCR 原文)——未知文本不丢、保留原文
       (改卡构成的效果全集未穷尽,原文供观察覆盖与排查,禁猜类型)。
    """
    from sr_od.application.currency_war.data.cw_chars import get_char
    hit = get_char(text)
    if hit is None:
        canon = _CHAR_NAME_SEP_RE.sub(_CHAR_NAME_SEP_CANON, text)
        hit = get_char(canon) if canon != text else None
    if hit is not None:
        return SUPPLY_ANCHOR_KIND_CHAR, hit.name
    if _BOX_NAME_MARK in text:
        return SUPPLY_ANCHOR_KIND_BOX, text
    return SUPPLY_ANCHOR_KIND_UNKNOWN, text
# 装备文本 x 聚簇阈值(同列互距):归档帧实证列距 ~352、列内双排装备名
# 文本中心 x 漂移 ≤~60(图标 x 列内稳定、名 x 因名长漂移),200 双侧余量在案;
# 超阈值 = 邻列装备(裂簇防线)。
_SUPPLY_COL_GAP: int = 200
_SUPPLY_COL_X_TOL: int = 150      # 簇心归识别标志/孤儿判差与 SIFT 命中归簇共用容差
# (实证:簇心 = 装备名 OCR 文本中心均值,非图标中心——名长右移显著;
#  簇心-自身识别标志最差 ~112(5 字件名 × 2 字角色名,单排帧)、-邻识别标志 ≥~240,
#  150 容差双侧余量 ~38/~90;样本属弱证据,超宽卡面理论形态可破,实机首遇补帧)
# 钻装备名检测集单一源 = kernel/cw_obs_core.DIAMOND_EQUIP_NAMES(游戏装备
# 真值,读数域共用)。本模块消费 = SIFT 模板筛(_sift_detect_diamonds)+
# 归并纯函数内文本兜底(装备名精确匹配,any 遍历全列件名)。


def _sift_detect_diamonds(ctx: SrContext, screen: MatLike,
                          equip_xs: list[int]) -> list[tuple[int, int]]:
    """SIFT 主通道:补给卡装备 icon 区扫三钻模板 → 命中点 (x, y) 列表
    (命中→列的归簇语义在 :func:`_group_supply_columns` 按最近簇心承接,
    本函数零配对语义)。复用 read_equips 的模板匹配(ensure_equip_sift_
    templates 全量装备库,含三钻);扫描区 = 装备文本 x 范围外扩 × 装备区
    y 带(r1 review#5:y 带 580-780 加宽覆盖实测命中 705-716 + 布局微变
    余量,已覆盖双排第二行 748-749;右界由 screen 实宽派生,不假定 1920)。
    模板库缺/零命中 → [](调用方落文本兜底)。纯读。

    ✅ 实测交叉核对(31 张存档补给画面):4 张命中(3 蓝钻 1 红钻,
    y≈705-716 icon 带,x 归列正确),27 张零误报;红钻样本三方交叉核对一致
    (SIFT@x506y716 inliers9 = VLM「第2列红宝石」= OCR 装备名「红钻」)。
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
    """补给选项归并纯函数(卡名行识别标志定列骨架 + 装备簇归识别标志 + 孤儿簇/
    无装备列优雅降级;离线单测入口,OCR 读链只喂坐标与文本)。

    [输入坐标系] ``anchors_in`` = (卡名行文本中心 x, 类型 kind, 文本)——
    类型 = :func:`_classify_anchor_text` 三分类产物(char/supply_box/
    unknown;识别标志 = 卡名行文本,与卡面图形无关);``equips`` =
    (装备名文本中心 x,中心 y, OCR 原文名);``sift_hits`` = SIFT 钻命中
    点 (x, y) 列表(实机主通道产物,可选);坐标 = 1080p 游戏空间像素。
    [输出] 列序(左→右 = 画面物理列序,与 ``SupplyOption.idx`` 及观察
    上报契约「列表序 = 画面物理列序」精确一致)的 (SupplyOption,点击 x)
    列表;点击 x = 有装备列簇首件(y 序)文本中心 x(单排布局与旧逐装备
    点击点逐值一致)/ 无装备列卡名行识别标志 x(卡身点击 y 恒
    ``_SUPPLY_CARD_CLICK_Y``,由调用方补 Point)。

    归并规则(设计 §2.2,归档帧几何依据见常量注):
    1. 装备按 x 链式聚簇(x 序相邻互距 ≤ ``_SUPPLY_COL_GAP``);
    2. 列骨架 = 卡名行识别标志(x 序)——每列恰一卡是画面稳定结构,列数
       由此确定;识别标志类型三态都算列骨架(char/supply_box/unknown,
       「构成可被效果改写」口径:类型不写死,箱卡/未知卡与角色卡同层
       定列);零识别标志(卡名行极端 OCR 全失读)兜底 = 装备 x 簇作骨架,
       各簇自成 char='' 孤儿列;
    3. 簇按簇心 x 归入最近识别标志,容差 ``_SUPPLY_COL_X_TOL``;超差(该列
       卡名行失读不并入邻列)或识别标志已被先到簇占用 = 孤儿簇自成列;
    4. 无簇识别标志 = 无装备列(equip=''、extra_equips=——char-only
       〔人才储备类〕/ 箱-only〔教学关形态〕天然同构承接);
    5. 列序 = 识别标志列(按识别标志 x)与孤儿簇(按簇首件 x)按 x 合并排序;
    6. 簇内按 y 排序 → ``equip`` 首件 + ``extra_equips`` 其余;
    7. ``has_diamond`` = SIFT 命中归簇(最近簇心 ≤ 容差)+ 文本兜底
       any(名 ∈ DIAMOND_EQUIP_NAMES)双通道任一(兜底遍历全列件名,
       「虫洞掘进钻头」类带钻字非钻名不误判)。
    8. kind/anchor_text = 识别标志自带(char 列 char=anchor_text=注册表规范名;
       箱/未知列 char=''、anchor_text=原文——char 非空恒 = 可入席角色,
       消费方布尔门天然安全);孤儿簇列 = 三值全空(kind='char' 缺省形
       ——卡名行失读的降级列,与既有 char='' 语义同形)。
    """
    sift_hits = list(sift_hits or ())
    # 1) 装备 x 链式聚簇(相邻间距 ≤ 阈值即同簇;列距 >> 阈值,裂簇/并簇
    # 双向余量在案)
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
    # 4/5) 列装配:识别标志列(有簇 = 装备列,无簇 = 无装备列)+ 孤儿簇
    # 列;排序 x 键 = 识别标志列取识别标志 x、孤儿簇取簇首件 x(列距 >> 簇心-识别标志
    # 最差距离,两键混排不翻转相邻列序)。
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
    for idx, (_col_x, kind, anchor_name, members, ci) in enumerate(columns):
        names = [m[2] for m in members] if members else ['']
        click_x = members[0][0] if members else _col_x
        has_d = (ci in sift_clusters if ci is not None else False) or any(
            n in DIAMOND_EQUIP_NAMES for n in names)
        out.append((SupplyOption(idx=idx,
                                 char=anchor_name if kind == SUPPLY_ANCHOR_KIND_CHAR else '',
                                 equip=names[0],
                                 has_diamond=has_d,
                                 extra_equips=tuple(names[1:]),
                                 kind=kind or SUPPLY_ANCHOR_KIND_CHAR,
                                 anchor_text=anchor_name),
                    click_x))
    return out


def read_supply_options(ctx: SrContext, screen: MatLike) -> list[tuple[SupplyOption, Point]]:
    """OCR 补给选项(卡名行识别标志定列,列 = 选项 = 卡 + 装备组,非穿戴语义)
    → ``[(SupplyOption, 卡身点击点)]``,按列 x 左→右。

    布局:**列数动态探测**(通常 4 选 1;「全都要」类效果减 2 列、「人身意外险」
    类加补给阶段可增列、「过剩经费」类每列装备 1→2 件,augment 改写下实测见
    3-5 不等——历史 docstring 的「3 选 1」「实测 5」均为特例表述,勿写死),
    每列 = 卡名行(y≈545)+ 装备名(y≈680 单排 / 648+748 双排),点卡身
    (y≈550)选中 + 右下「确认」。**刷新圆钮实存**(「剩余次数」文字识别标志左侧
    固定偏移点击;剩余次数和文字中心的读法在 :func:`read_supply_refresh_count`,
    点钮是画面 op 的动作;剩余读数闸 = 状态容器 ``supply_refresh_left`` 剩余
    语义观察真值,经 report 摄入,全域规范 = ``screens/op-layer.md`` §1.4)。
    钻识别双通道 ✅:主 = SIFT(装备 icon 区扫三钻模板 → 命中点,
    装备图已采集);兜底 = 装备名精确匹配(遍历全列件名)。

    **卡名行类型文本优先判别**(不靠卡面图形):卡名行 y 带内文本经
    :func:`_classify_anchor_text` 三分类——角色名 roster 命中 = 角色卡 /
    含「武装箱」子串 = 武装箱组合卡(奇遇「绷带猫把所有补给阶段角色改造成
    了装备箱」〔实机帧 20261128_210838:五列全为「简易武装箱+装备」组合卡,
    箱名行位与角色名同带〕/ 教学关「武装箱 5 选 1」两来源)/ 其余 = unknown
    保留原文(改卡构成的效果全集未穷尽,禁丢禁猜)。箱卡组合语义 = 一个
    选项两物体(箱 + 装备),不是两个独立选项;箱本体为道具(武装箱类,
    开箱四选一),非装备注册表成员,选中上报面项目前只入账装备件
    (道具域未建模,``gs.consumables`` 为死字段——箱本体信息经
    ``SupplyOption.anchor_text`` 观察载荷保留,入账缺口在案披露)。

    归并 = :func:`_group_supply_columns` 纯函数(卡名行识别标志定列骨架 + 装备
    簇归识别标志;孤儿簇自成列不并入邻列,无装备列〔char-only/箱-only〕
    一等成立)——本读链只喂 OCR 坐标与文本 + SIFT 命中点。读不到(零识别
    标志零装备簇)→ [](画面 op 空候选分支 = 零点击终结交回重读,禁盲选
    派发)。
    **走 list 形态 API**(get_ocr_result_list 非 map,投资计数 reader 同款
    先例):箱卡局五卡同名(「简易武装箱」×5),map 按文本为键收敛成一
    entry 丢位(实机帧 20261128_210838 实证:5 卡只剩 1 条识别标志,列骨架
    塌缩、四列退孤儿簇),list 按检测逐条保留位置——同名卡齐读的前提。
    单字符文本滤噪(卡面装饰符号「。」落装备带实帧在案;装备/角色名最短
    2 字,零误杀面)。
    """
    results = ctx.ocr_service.get_ocr_result_list(
        image=screen, rect=None, color_range=None, crop_first=False,
    )
    equips: list[tuple[int, int, str]] = []   # (cx, cy, name)
    anchors: list[tuple[int, str, str]] = []  # (cx, kind, 卡名行原文)三分类产物
    for r in results:
        text = r.data or ''
        if not text or len(text) < 2:
            continue
        cx, cy = r.center.x, r.center.y
        if _SUPPLY_EQUIP_Y[0] <= cy <= _SUPPLY_EQUIP_Y[1]:
            equips.append((cx, cy, text))
        elif _SUPPLY_CHAR_Y[0] <= cy <= _SUPPLY_CHAR_Y[1]:
            kind, anchor_name = _classify_anchor_text(text)
            anchors.append((cx, kind, anchor_name))
    # 钻识别双通道:主 = SIFT(装备 icon 区扫三钻模板 → 命中点,归簇在
    # 纯函数内按最近簇心承接);兜底 = 装备名精确匹配(纯函数内 any,
    # OCR 艺术字形变风险;两通道任一命中即钻)。
    sift_hits = _sift_detect_diamonds(ctx, screen,
                                      [ex for ex, _ey, _n in equips])
    return [(opt, Point(click_x, _SUPPLY_CARD_CLICK_Y))
            for opt, click_x in _group_supply_columns(anchors, equips,
                                                      sift_hits)]


# ===== 补给节点 刷新计数 / 顶部节点条 reader(观察通道)=====
#: 补给节点画面名(assets/game_data/screen_info/currency_war_supply.yml)。
SUPPLY_SCREEN: str = '货币战争-补给'
#: 「剩余次数:N」文字的建档区域;刷新圆钮在它左边固定偏移处。
A_SUPPLY_REFRESH_TEXT: str = '文本-剩余次数'
#: 顶部节点条「备战阶段 X-Y」的建档区域。
A_SUPPLY_NODE_BAR: str = '标识-备战阶段'
#: 刷新圆钮相对「剩余次数:N」文字中心的横向偏移(像素;圆钮在文字左边)。归档帧
#: sr-od-test/screens/货币战争-补给/ 的 default / 双排装备 / col3_selected 三张上圆检测量的:
#: 圆钮中心 x≈1315、y≈983.5,文字框中心 (1414,982.5)。画面 op 的刷新点击和给 agent 的
#: 点击点都从这里取。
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
    """顶部节点条「备战阶段 X-Y」→ ``(位面, 轮次)``;读不到 / 值域外 / 区域没建档 → None。

    读不到就返回 None,调用方跳过、不猜(备战屏那个读法带「上次读到的值」兜底和单调守卫,
    这里的读数不经它)。值域守卫:位面 1-3、轮次不超过该位面的轮次上限
    (:func:`node_round_cap`,与备战屏同源)——OCR 抓错别的文字当没读到。
    ``node_seqs`` = 状态容器里各位面的节点序列(没有对局上下文给 None,上限按默认表)。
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

    Attributes:
        options: 各列选项和点卡身的点击点,画面从左到右;一列都没读到 = 空表。
        refresh_left: 「剩余次数:N」里的 N;读缺 = None。
        refresh_point: 「剩余次数:N」文字的中心;读缺 = None。
        node_pos: 顶部节点条读出的 ``(位面, 轮次)``;读不到 = None。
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
