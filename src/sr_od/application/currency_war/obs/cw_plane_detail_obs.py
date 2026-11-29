"""位面详情画面的读法:节点条、位面卡上的环、详情条、词缀横条。

入口是 :func:`read_plane_detail_frame`(认一遍:一张截图上的全部读数)。画面 op(``CwScreenPlaneIntel``,
接管时补采三位面情报)和画面观察器(``analyze_screen`` 在这个画面上的入口)读的都是它;bot 的画面 op
在点位面卡以后另外单独调 :func:`read_viewing_plane`,复查有没有切到位面卡上。

节点条用官方的节点图标做模板匹配,不用备战画面顶部节点条那一套(找圆 + 形状特征):那一套靠的是图标
的形状特征,放到位面详情这条上,存档帧里同一个位面、不同的帧会读出不同的类型;官方图标模板匹配在
存档帧里每个位面的读数都一致。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils import cv2_utils
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect, _ocr
from sr_od.application.currency_war.obs.cw_briefing_obs import (
    AFFIX_NAME_PREFIX,
    clean_affix_names_by_lcs,
)
from sr_od.application.currency_war.obs.cw_node_reader import (
    load_boss_templates,
    match_boss_sift,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

#: 位面详情画面名(currency_war_plane_detail.yml 的 screen_name)。
PLANE_DETAIL_SCREEN_NAME: str = '货币战争-位面详情'

#: 画面档里的 area 名。坐标只从画面档取,读不到 area 就是这一样读不到。
A_NODE_BAR: str = '区域-节点条'
A_NODE_TYPE_LABEL: str = '文本-节点类型名'
A_NODE_NUMBER: str = '文本-节点编号'
A_AFFIX_BAR: str = '区域-词缀横条'
A_BOSS_BIG_ICON: str = '区域-boss大图标'

#: 三张位面卡上「查看态白环」的 area(模板 plane_card_viewed_ring):没在进行的位面卡被点开查看时,
#: 卡上出现的白色细环,数字区不在模板里。下标 i 对应位面 i+1。
_PLANE_CARD_VIEWED_AREAS: tuple[str, ...] = (
    '标识-位面卡1查看态白环', '标识-位面卡2查看态白环', '标识-位面卡3查看态白环')
#: 三张位面卡上「当前位面环」的 area(模板 plane_card_current_ring):金环加光晕,标着对局进行到
#: 的那个位面,一直亮着,点了别的卡也不动。下标 i 对应位面 i+1。
_PLANE_CARD_CURRENT_AREAS: tuple[str, ...] = (
    '标识-位面卡1当前位面环', '标识-位面卡2当前位面环', '标识-位面卡3当前位面环')

#: 词缀横条上不是词缀的固定文字。最左边是本局模式的名字:存档帧上只见过「标准博弈」;「超频博弈」是
#: 模式选择画面上另一个模式页签的名字,那个模式的横条没有样本,按同一个位置收进来。
#: 「敌人难度」平时和后面的数字连成一个识别结果、被「不带数字」那条滤掉;分成两个结果时数字那半被滤、
#: 这一半会被当成词缀,所以也按名字收进来。职级那一格(如「财富造物主40」)没有按名字收:存档帧上它
#: 都带着数字被整条滤掉,数字被漏读时剩下的字会被当成词缀,还没碰到过。
_AFFIX_BAR_LABELS: frozenset[str] = frozenset({'标准博弈', '超频博弈', '敌人难度'})

# ---- 节点条(官方图标模板匹配) -----------------------------------------------

#: 节点图标 TM 匹配阈值。分离度(灰度多尺度口径,存档帧族 + 实机帧实测):
#: 真节点 0.84-0.95(最低 = 当前节点的金环高亮态 0.842);
#: 噪声(当前节点的位置标记、伙伴贴纸碎片、连接线端点)全部 ≤0.75 且
#: 中心 y 都落在节点行中线之外 → 阈值 0.80 + y 过滤双保险,两侧余量 ≥0.05。
#: 标定与回归:测试仓 test_cw_plane_detail_obs.py。
_NODE_TM_THR: float = 0.80

#: 节点行 y 过滤带(1080p 绝对坐标):节点圆心恒在 y≈585 一行(实测帧族 583-588),
#: 带外命中(如当前节点上方的位置标记 y≈537)丢弃。以匹配中心 cy 判。
_NODE_CY_LO: int = 565
_NODE_CY_HI: int = 605

#: 节点图标多尺度扫描档:官方图标原尺寸 128px,实机渲染整徽约 32-36px(比例 ≈0.25-0.28);
#: 跨帧渲染尺度微变(当前节点金环放大渲染实测掉到 0.28 档以下会丢分)→ 0.20-0.32 七档取最高分,
#: 步长 0.02 覆盖 ±10% 尺度漂移(先例 = cw_left_panels_obs._BANNER_TM_SCALES 的多尺度纪律)。
_NODE_TM_SCALES: tuple[float, ...] = (0.20, 0.22, 0.24, 0.26, 0.28, 0.30, 0.32)

#: 相邻节点圆心最小间距(实测 135.6(九节点) ~ 181.2(七节点)),去重容差取其半。
_NODE_MERGE_TOL: int = 60

#: 末位槽位 x 锚(1080p;实测帧族恒 ≈1529-1532,与首锚 445 同为节点条的固定端点):
#: 末位恒首领(游戏规则),按网格外推得到末位位置,匹配失败时按位置定 boss。
_LAST_SLOT_X: int = 1530

_node_tmpl_cache: dict[str, MatLike] | None = None
_node_tmpl_loaded: bool = False


def _get_node_tmpls() -> dict[str, MatLike] | None:
    """加载节点图标模板(灰度;module 级缓存,幂等;缺文件 → 该枚跳过,全缺 → None 整键降级)。

    模板 = 官方图标原尺寸 webp,``assets/template/cw_plane_node_icons/``
    (入库口径与正名证据见该目录 README.md)。识别时与画面同侧转灰度
    (模板已黑底合成,灰度 = 白形暗底,与实机圆徽的渲染同构)。
    """
    global _node_tmpl_cache, _node_tmpl_loaded
    if not _node_tmpl_loaded:
        _node_tmpl_loaded = True
        cache: dict[str, MatLike] = {}
        base = get_project_root() / 'assets' / 'template' / 'cw_plane_node_icons'
        for name in ('battle', 'encounter', 'supply', 'reward', 'tea_break',
                     'boss', 'diamond', 'main_star', 'planet', 'skip'):
            p = base / f'{name}.webp'
            if not p.is_file():
                log.warning(f'[cw] 节点图标模板缺失:{p}(该类型本帧不检出)')
                continue
            img = cv2_utils.read_image(str(p))
            if img is None:
                log.warning(f'[cw] 节点图标模板解码失败:{p}')
                continue
            cache[name] = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        _node_tmpl_cache = cache or None
    return _node_tmpl_cache


def _collect_tm_peaks(band_gray: MatLike, x1: int, y1: int,
                      thr: float = _NODE_TM_THR) -> list[tuple[float, str, int, int]]:
    """节点条裁片 × 全模板全尺度 TM → 峰值候选列表(纯函数)。

    返回元素 ``(score, type, cx, cy)``,cx/cy = 1080p 绝对坐标;
    峰值提取 = 3x3 邻域最大化(先例 = cw_identity_obs._ore_local_peaks 同手法)。
    含 y 带外候选,过滤在调用方(离线标定要看带外噪声)。
    """
    cands: list[tuple[float, str, int, int]] = []
    for name, tm in _get_node_tmpls().items():   # type: ignore[union-attr]
        for s in _NODE_TM_SCALES:
            t2 = cv2.resize(tm, (max(8, int(tm.shape[1] * s)),
                                 max(8, int(tm.shape[0] * s))),
                            interpolation=cv2.INTER_AREA)
            if band_gray.shape[0] < t2.shape[0] or band_gray.shape[1] < t2.shape[1]:
                continue
            res = cv2.matchTemplate(band_gray, t2, cv2.TM_CCOEFF_NORMED)
            dil = cv2.dilate(res, np.ones((3, 3), np.uint8))
            mask = (res >= dil - 1e-6) & (res >= thr)
            ys, xs = np.nonzero(mask)
            for yy, xx in zip(ys.tolist(), xs.tolist(), strict=True):
                cands.append((float(res[yy, xx]), name,
                              x1 + xx + t2.shape[1] // 2,
                              y1 + yy + t2.shape[0] // 2))
    return cands


def _nms_merge(cands: list[tuple[float, str, int, int]],
               tol: int = _NODE_MERGE_TOL) -> list[tuple[float, str, int, int]]:
    """跨模板贪心去重(纯函数):分数优先,中心曼哈顿距 ≤ ``tol`` 判同节点。

    同一节点被多模板/多尺度命中时各响应中心重合,而相邻节点圆心距实测 ≥135
    (帧族),容差 60 两侧余量充足。
    """
    kept: list[tuple[float, str, int, int]] = []
    for c in sorted(cands, key=lambda t: -t[0]):
        if all(abs(c[2] - k[2]) + abs(c[3] - k[3]) > tol for k in kept):
            kept.append(c)
    kept.sort(key=lambda t: t[2])
    return kept


def _slot_spacing(matched_xs: list[int]) -> float | None:
    """匹配节点 x 序列 → 网格间距(纯函数);少于 2 个命中 → None。

    节点条为均匀网格(首锚 ≈445、末锚 ≈1530,帧族实测),间距随节点数变
    (九节点 135.6 / 七节点 181.2)→ 取相邻命中差的**中位数**抗个别错漏。
    """
    if len(matched_xs) < 2:
        return None
    diffs = [b - a for a, b in zip(matched_xs, matched_xs[1:], strict=False)]
    return float(np.median(diffs))


def classify_node_bar(image: MatLike, rect: Rect) -> list[dict] | None:
    """节点条识别纯 CV 核心:image(RGB 帧)的 ``rect`` 区域 → 节点读数列表 | None。

    流程:裁带 → 全模板多尺度 TM 收峰 → y 带过滤 → 去重 → 网格补槽(含末位首领)
    → 按 x 升序编 1 基槽号。返回元素 ``{slot, type, cx, cy}``:
    - ``slot`` = 条内 1 基序号(左→右;写入端 = 本函数,槽号按网格位置定,与图标匹配成败无关);
    - ``type`` = 图标类型名(口径见 :func:`read_plane_node_bar`);匹配失败槽 = ``unknown``,
      末位恒 ``boss``(按位置,理由同上);
    - ``cx`` / ``cy`` = 该节点圆心 1080p 绝对坐标(点该坐标 = 在位面详情里选中该节点)。

    模板库缺失 / 带内一个节点都没匹配到 → None(整键降级,不伪造空表)。
    """
    tmpls = _get_node_tmpls()
    if not tmpls:
        return None
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    band = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    cands = [c for c in _collect_tm_peaks(band, rect.x1, rect.y1)
             if _NODE_CY_LO <= c[3] <= _NODE_CY_HI]
    hits = _nms_merge(cands)
    if not hits:
        return None
    spacing = _slot_spacing([h[2] for h in hits])
    if spacing is None:
        # 只认出 1 个节点:无法外推网格,照实返回单槽读数(不猜总槽数)
        return [{'slot': 1, 'type': hits[0][1], 'cx': hits[0][2], 'cy': hits[0][3]}]
    # 网格补槽:以最高分命中为锚,按间距向两侧铺满条带(边界 = 条带矩形本身;
    # 首锚 ≈445 距带左缘仅 ~58px < 间距的一半,边界收紧会把首节点挤出网格)
    anchor = max(hits, key=lambda h: h[0])
    grid_xs: list[int] = []
    x = float(anchor[2])
    while x - spacing >= rect.x1:
        x -= spacing
    while x <= rect.x2:
        grid_xs.append(int(round(x)))
        x += spacing
    # 命中归槽:每个命中归最近格点(容差 = 间距/3,帧族实测命中偏差 ≤3px)
    slot_types: dict[int, str] = {}
    slot_pos: dict[int, tuple[int, int]] = {}
    tol = spacing / 3
    for _score, name, cx, cy in hits:
        best_k = min(range(len(grid_xs)), key=lambda k: abs(grid_xs[k] - cx))
        if abs(grid_xs[best_k] - cx) <= tol:
            slot_types[best_k] = name
            slot_pos[best_k] = (cx, cy)
    out: list[dict] = []
    for k, gx in enumerate(grid_xs):
        is_last = k == len(grid_xs) - 1 and abs(gx - _LAST_SLOT_X) <= spacing / 3
        if k in slot_types:
            node_type = slot_types[k]
            cx, cy = slot_pos[k]
        elif is_last:
            # 末位恒首领(按位置;实机首领节点=头像+星芒框,图标族模板匹配不到,理由见 read_plane_node_bar)
            node_type = 'boss'
            cx, cy = gx, (rect.y1 + rect.y2) // 2
        else:
            node_type = 'unknown'
            cx, cy = gx, (rect.y1 + rect.y2) // 2
        out.append({'slot': k + 1, 'type': node_type, 'cx': int(cx), 'cy': int(cy)})
    return out


# ---- 读画面 -------------------------------------------------------------------

#: 详情条首领大图标的 SIFT 模板库(``assets/template/cw_boss_avatar``,模板名 = 首领名);模块级缓存。
_boss_icon_templates: dict[str, tuple] | None = None


def _get_boss_icon_templates() -> dict[str, tuple]:
    """首领大图标的 SIFT 模板(只加载一次;目录不存在 = 空库,大图标一律认不出)。"""
    global _boss_icon_templates
    if _boss_icon_templates is None:
        d = get_project_root() / 'assets' / 'template' / 'cw_boss_avatar'
        _boss_icon_templates = load_boss_templates(d) if d.is_dir() else {}
    return _boss_icon_templates


def read_plane_node_bar(ctx: SrContext, screen: MatLike) -> list[dict] | None:
    """位面详情底部的节点条(正在看的那个位面的全部节点)→ 每格 ``{slot, type, cx, cy}`` | None。

    每格:``slot`` 从 1 数、从左到右;``type`` 是官方图标名——``battle`` 战斗 / ``encounter`` 遭遇 /
    ``supply`` 补给 / ``reward`` 奖励 / ``boss`` 首领 / ``tea_break`` 幕后茶歇;另外四种图标
    (``diamond`` / ``main_star`` / ``planet`` / ``skip``)游戏里叫什么没有核实,先按图标的样子叫;
    认不出是 ``unknown``。最后一格按位置恒为首领:首领节点在画面上是头像加星芒框,图标模板对不上。
    ``cx``、``cy`` 是节点圆心的 1080p 坐标,点它就是选中这个节点。
    只认出 1 个节点时没法外推格子,照实只返回这一格:这时 ``slot`` 是 1,不代表它在条上的位置。
    画面档里没有这个 area、模板库缺失、或者一格都没认出来 → None。
    """
    rect = _area_rect(ctx, A_NODE_BAR, PLANE_DETAIL_SCREEN_NAME)
    if rect is None:
        return None
    return classify_node_bar(screen, rect)


def read_viewing_plane(ctx: SrContext, screen: MatLike) -> int | None:
    """正在看第几个位面(1 到 3)| None(两种环都没认出来)。

    位面卡上有两种环。金环带光晕 = 对局进行到的位面,一直亮着,点了别的卡也不动,所以它不是「选中」
    的信号;白色细环跟着点击走,只在查看的不是当前位面时出现,查看当前位面时卡上只有金环。
    判法:哪张卡上有白环就是在看哪个位面;都没有白环时,哪张卡上有金环就是在看那个位面(= 当前位面);
    两种环都没认出来 = 画面还在过渡。
    不拿详情条上的节点编号当判据:那是小字,整图文字识别经常整行漏掉。编号只在认一遍里单独读一次
    (:func:`_plane_of_node_number`),用来交叉核对这里的读数。
    """
    for idx, area_name in enumerate(_PLANE_CARD_VIEWED_AREAS, start=1):
        if screen_utils.find_area(
                ctx, screen, PLANE_DETAIL_SCREEN_NAME, area_name,
                crop_first=False) == FindAreaResultEnum.TRUE:
            return idx
    for idx, area_name in enumerate(_PLANE_CARD_CURRENT_AREAS, start=1):
        if screen_utils.find_area(
                ctx, screen, PLANE_DETAIL_SCREEN_NAME, area_name,
                crop_first=False) == FindAreaResultEnum.TRUE:
            return idx
    return None


def read_plane_boss_icon(ctx: SrContext, screen: MatLike) -> str | None:
    """详情条上选中节点的首领大图标 → 首领名 | None(认不出)。

    大图标约 107 像素,特征比节点条上的小图多得多;节点条上的头像小图用 SIFT 时认时不认,所以认首领
    用这里。调用方先确认选中的是首领节点(详情条类型名带「首领」)再调:选中的不是首领时,这个位置上
    是别的图标,低分撞上别的首领的可能不是零。
    """
    templates = _get_boss_icon_templates()
    if not templates:
        return None
    rect = _area_rect(ctx, A_BOSS_BIG_ICON, PLANE_DETAIL_SCREEN_NAME)
    if rect is None:
        return None
    patch = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    hit = match_boss_sift(gray, templates)
    if hit is None:
        log.info('[cw-plane-detail] 首领大图标没认出来(模板库里没有这个首领,或者画面没稳住)')
        return None
    name, good = hit
    log.info('[cw-plane-detail] 首领大图标认出:%s(SIFT 好匹配 %d)', name, good)
    return name


def _affix_names_in(results: list) -> list[str]:
    """词缀横条的文字识别结果 → 词缀名,按画面从左到右。

    横条上从左到右是:模式名、职级、敌人难度、各个词缀。职级和难度都带数字,按「不带数字、2 到 7 个字、
    含汉字」滤掉;模式名和「敌人难度」这几个固定文字按名字滤(:data:`_AFFIX_BAR_LABELS`)。词缀名左边的图标
    有时会被认成汉字以外的符号粘在名字前面,去掉的办法和简报词缀行是同一个(``cw_briefing_obs.AFFIX_NAME_PREFIX``)。
    读错字的词缀名原样交回,纠名在 :func:`read_plane_detail_frame`(与简报同一套两段纠名)。

    排序不能省:这份名单写进对局状态以后的顺序就是画面上的顺序,下游「最右侧」取的是列表最后一个。
    这里不做简报那套「被禁用的词缀不报」的过滤:位面详情横条上「侵蚀·」这类负面词缀本来就是红底徽章,
    和禁用斜杠的红色碎片分不开,横条上也还没有禁用态的样本,套用会误杀。
    """
    out: list[tuple[str, float]] = []
    for r in results:
        name = AFFIX_NAME_PREFIX.sub('', r.data.strip()).strip()
        if (2 <= len(name) <= 7 and re.search(r'[一-鿿]', name)
                and not re.search(r'\d', name) and name not in _AFFIX_BAR_LABELS):
            out.append((name, r.center.x))
    out.sort(key=lambda item: item[1])
    return [name for name, _ in out]


def _difficulty_in(texts: list[str]) -> int | None:
    """整帧文字里「敌人难度 N」的 N;没有、或者超出 1 到 999 → None。

    画面上有时写成两段相加(「敌人难度 45+4」),这里只取加号前面的数。
    """
    for t in texts:
        m = re.search(r'敌人难度\s*(\d+)', t)
        if m:
            v = int(m.group(1))
            if 1 <= v <= 999:
                return v
    return None


#: 详情条节点编号(如「2-7」= 位面 2 第 7 轮)里,位面数字的识别框左缘所在的范围(1080p 横坐标上限)。
#: 存档帧上位面数字的识别框左缘在 152 到 158,轮次数字在 177 到 181——只认出轮次数字的那段落在
#: 这个上限右边,不能当位面号。
_NODE_NUMBER_PLANE_X_MAX: int = 170


def _plane_of_node_number(results: list) -> int | None:
    """详情条节点编号的文字识别结果 → 位面号(1 到 3)| None(没读出位面数字)。

    编号形如「2-7」。文字识别常把它拆成两段(「2」「7」),或者只读出后一段(「1」「7」)、带着个点
    (「1.」):只认出轮次数字时不能拿它当位面号,所以只认横坐标落在编号左段(位面数字的位置)、
    并且以数字开头的那一段。这个读数单独不用来判「正在看第几个位面」(会整段漏读),只当交叉核对的
    第二样证据。
    """
    for r in sorted(results, key=lambda item: item.x):
        if r.x > _NODE_NUMBER_PLANE_X_MAX:
            continue
        m = re.match(r'\s*([1-3])', r.data or '')
        if m:
            return int(m.group(1))
    return None


@dataclass
class PlaneDetailFrameReading:
    """位面详情画面一帧的读数。读不到的那一样是空。"""

    #: 正在看第几个位面(1 到 3);两种环都没认出来是 ``None``。
    viewing_plane: int | None = None
    #: 详情条节点编号里的位面号(1 到 3),交叉核对 ``viewing_plane`` 用;编号没读出位面数字是 ``None``
    #: (很常见:小字经常整行漏读),读出了就和 ``viewing_plane`` 一定是同一个位面。
    detail_plane: int | None = None
    #: 节点条,每格 ``{slot, type, cx, cy}``(口径见 :func:`read_plane_node_bar`);一格都没认出来是 ``None``。
    nodes: list[dict] | None = None
    #: 详情条上选中节点的类型名,画面原文(如「首领节点」);读不到是 ``None``。
    node_type_label: str | None = None
    #: 选中的是首领节点时,详情条首领大图标认出的首领名;选中的不是首领、或者认不出,是 ``None``。
    boss_icon_name: str | None = None
    #: 词缀横条上的词缀名,按画面从左到右(文字识别的原名)。
    affixes: list[str] = field(default_factory=list)
    #: 词缀名纠到词缀名单规范名后的列表,序同 ``affixes``。``None`` = 没读到词缀,
    #: 或者读到了但有纠不回名单的(哪种情况看 ``affixes`` 空不空)。纠名与简报同一套
    #: (``cw_briefing_obs.clean_affix_names_by_lcs``)。
    affixes_canonical: list[str] | None = None
    #: 敌人难度,只当参考(bot 用的敌人难度另外从备战画面读);读不到是 ``None``。
    difficulty_ref: int | None = None


def read_plane_detail_frame(ctx: SrContext, screen: MatLike) -> PlaneDetailFrameReading:
    """认一遍:位面详情画面一张截图上的全部读数。

    文字类的四样(详情条类型名、详情条节点编号、词缀、敌人难度)共用同一次整图文字识别:文字识别服务按图缓存
    整图结果,同一张图先按一个区域查、再按另一个区域查,算的只有一次。
    首领大图标只在类型名读到「首领」时才认:选中的不是首领节点时,大图标的位置上是别的图标,认了
    没有意义,低分撞上别的首领的可能也不是零。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。

    Returns:
        这一帧的读数。
    """
    label_rect = _area_rect(ctx, A_NODE_TYPE_LABEL, PLANE_DETAIL_SCREEN_NAME)
    label = ''.join(r.data for r in _ocr(ctx, screen, label_rect)).strip() or None
    number_rect = _area_rect(ctx, A_NODE_NUMBER, PLANE_DETAIL_SCREEN_NAME)
    detail_plane = (_plane_of_node_number(_ocr(ctx, screen, number_rect))
                    if number_rect is not None else None)
    affix_rect = _area_rect(ctx, A_AFFIX_BAR, PLANE_DETAIL_SCREEN_NAME)
    affixes = _affix_names_in(_ocr(ctx, screen, affix_rect)) if affix_rect is not None else []
    all_results = ctx.ocr_service.get_ocr_result_list(
        image=screen, color_range=None, rect=None, crop_first=False)
    return PlaneDetailFrameReading(
        viewing_plane=read_viewing_plane(ctx, screen),
        detail_plane=detail_plane,
        nodes=read_plane_node_bar(ctx, screen),
        node_type_label=label,
        boss_icon_name=(read_plane_boss_icon(ctx, screen)
                        if label is not None and '首领' in label.replace(' ', '') else None),
        affixes=affixes,
        affixes_canonical=clean_affix_names_by_lcs(affixes) if affixes else None,
        difficulty_ref=_difficulty_in([r.data or '' for r in all_results]),
    )
