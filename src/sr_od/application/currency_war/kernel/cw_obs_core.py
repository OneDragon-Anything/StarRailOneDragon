"""货币战争 OCR 观测层共享基础设施:screen_info 区域读取 + OCR helper + 常量,各画面观测模块共用,集中于此避免循环导入。
区域单一真相源 = screen_info:改区域改 yml 即可,不动代码;本模块经 ctx.screen_loader 读 area 的 pc_rect。
例外:本文件唯一坐标常量 CW_BLANK_CLICK_RECT(跨屏空白惰性点击区),理由见该常量注释。
对识别模块的导入放函数内,不写模块头(否则两头互相导入);合成确认浮层识别结果按帧缓存,给 is_prep_like_frame 和 prep_frame_block_reason 用(键、上限与理由见 _SYNTHESIS_OVERLAY_CACHE_MAX)。
"""
from __future__ import annotations

import re
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import cv2
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils.str_utils import (
    find_best_match_by_similarity,
    longest_common_subsequence_length,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    CANDIDATE_UNKNOWN,
)
from sr_od.application.currency_war.kernel.cw_overlay_registry import (
    derive_upper_screens,
)
from sr_od.context.sr_context import SrContext
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

# screen_info「货币战争-备战」(currency_war_battle_prep.yml)area 名
SCREEN_NAME: str = '货币战争-备战'
# 开商店子态画面(currency_war_battle_prep_shop_open.yml):商店牌/刷新/收起等商店态 area 在此档。
SHOP_SCREEN_NAME: str = '货币战争-备战-开商店'
# 开拓银轨商店浮层画面(currency_war_battle_prep_pioneer_shop.yml);收店控件 = 左缘浮动徽记(非面板开关)。
PIONEER_SHOP_SCREEN_NAME: str = '货币战争-备战-开拓商店'

#: 备战家族画面名:四个画面档同布局、同全量可读,只有右下角主按钮文字不同(出战/跳过/选择主角/茶歇预告)。
#: observe_prep_screen 按本名单在四个画面上读同一份备战全量读数并写状态;只收普通备战一个名字的话,其余三种帧上状态就断了。
PREP_FAMILY_SCREENS: tuple[str, ...] = (
    SCREEN_NAME,
    '货币战争-备战-免战',
    '货币战争-备战-选择主角',
    '货币战争-备战-茶歇预告',
)

#: 压在备战界面上的展示型浮层(点空白关闭,无选择分支):出现 = 备战界面已在底下。
#: 只供「到没到备战」「备战就绪没有」这类问法把它算作备战;要操作备战界面的调用方不算(浮层在时点击落不到备战界面上)。
PREP_INTRO_OVERLAY_SCREENS: tuple[str, ...] = ('货币战争-备战-奇遇介绍',)
# 翡翠(独立羁绊「黑市主理人」)在场上时的专属商店面板,压在备战上半部(画面档 cw_prep_black_market.yml)
BLACK_MARKET_SCREEN_NAME: str = '货币战争-备战-黑市商店'
#: 压在备战界面上的商店面板(金币商店展开/开拓商店/黑市商店):面板在时点击落不到备战界面上。
#: 战斗结束回备战时金币商店自动展开、进新节点时黑市商店自动弹出、开拓商店首次开张自动弹出——「已回到备战」这类到达判定要把它们算进去。
#: 「这一帧是不是备战画面」的认领判定不该算(收面板归主循环按画面身份派发各自的处理器)。
PREP_PANEL_SCREENS: tuple[str, ...] = (
    SHOP_SCREEN_NAME, PIONEER_SHOP_SCREEN_NAME, BLACK_MARKET_SCREEN_NAME)

#: 补给锁定画面(在补给里点「返回备战界面」后的备战形态:右上角是「返回补给阶段」钮)。
#: 备战识别标志含右上角「数据银行」「数据统计」两图标,锁定态上被返回钮盖掉,故锁定态不会被认成备战(其余锁定画面同理)。
SUPPLY_LOCK_SCREEN_NAME: str = '货币战争-备战-补给锁定'
#: 补给锁定画面档里的返回钮(识别标志之一;点它回补给画面)。
SUPPLY_LOCK_RETURN_AREA: str = '按钮-返回补给阶段'

A_GOLD: str = '文本-金币数'
A_GOLD_ICON: str = '标识-金币图案'
A_PHASE: str = '区域-阶段'
A_SHOP_CARD_PREFIX: str = '商店牌-'        # 商店牌-1..5(点击中心;商店态,读 SHOP_SCREEN_NAME)

# sanity bounds(越界 → 丢弃用默认,防误读级联:gold 读成 500 → 狂买)
GOLD_MIN, GOLD_MAX = 0, 400
HP_MIN, HP_MAX = 0, 200
LEVEL_MIN, LEVEL_MAX = 1, 10

# 跨屏空白惰性点击区(右下角,避开中央内容):入口链弹窗(「点击空白处关闭/继续」类)与战斗窗点空白加速共用。
# 全文件唯一不建档的坐标常量:弹窗可盖任意帧、空白点击横跨多屏,screen_info 的 (screen, area) 键控与该跨屏消费形态失配。
CW_BLANK_CLICK_RECT: Rect = Rect(1450, 920, 1560, 980)

# 简报屏(对局开始,词缀/首领读取;非备战)
BRIEFING_SCREEN: str = '货币战争-简报'

# 钻装备名集合(游戏装备真值,obs 补给钻识别与策略层奖励 tiebreak 同源消费)。
# 手维护非生成,勿迁 equipments.json——该文件由 skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py 整文件覆写。
# 手加常量重跑即蒸发;注册表内三钻无标志字段可派生。
DIAMOND_EQUIP_NAMES: frozenset[str] = frozenset({'红钻', '蓝钻', '财富宝钻'})


def _area_rect(ctx: SrContext, name: str, screen_name: str = SCREEN_NAME) -> Rect | None:
    """从 screen_info 取 area 的 pc_rect(Rect);画面或区域缺失 → None。
    screen_name: 画面名(默认备战);事件态画面(投资环境/投资策略等)传其画面名。
    """
    loader = ctx.screen_loader
    # get_screen 对未建档画面直接抛异常,先查画面表把「没建档」当缺失返 None;加载器本身坏了照样抛。
    if screen_name not in loader.screen_info_map:
        return None
    si = loader.get_screen(screen_name)
    if si is None:
        return None
    area = next((a for a in si.area_list if a.area_name == name), None)
    return area.pc_rect if (area is not None and area.pc_rect is not None) else None


def area_center(ctx: SrContext, name: str, screen_name: str = SCREEN_NAME) -> Point | None:
    """从 screen_info 取 area 中心 Point(点击用);缺失 → None。
    screen_name: 画面名(默认备战);事件态画面(投资环境/投资策略等)传其画面名。
    """
    rect = _area_rect(ctx, name, screen_name)
    return rect.center if rect is not None else None


def lcs_resolve_strict(word: str, registry: list[str], threshold: float,
                       ambiguity_margin: float) -> str:
    """LCS 相似解析:逐注册表名算分(LCS 长度 / 注册表名长度),过阈值入榜;最高分与次高分差不足 ambiguity_margin = 注册表内歧义不可分辨,返回 ''。
    无过阈值命中同样返回 ''(转换失败)。同分保注册表序(稳定排序);阈值与分差常量住各屏,本函数只承载判法。
    不用 find_best_match_by_lcs:其单返回值表达不了「最高/次高分差」判据,歧义时会静默取最高分。
    另判「读到的比归到的名字长」:读数多出来的字不扣分,名单里有「特战资金」与「特战资金+」这类长名时,多出的字分不清是噪声还是长名一部分,同判歧义返回 '';无更长名包含时照常归回。
    """
    scored: list[tuple[float, str]] = []
    for reg_name in registry:
        pct = (longest_common_subsequence_length(word, reg_name)
               / len(reg_name))
        if pct >= threshold:
            scored.append((pct, reg_name))
    if not scored:
        return ''
    scored.sort(key=lambda t: t[0], reverse=True)   # 稳定排序:同分保注册表序
    if (len(scored) > 1 and scored[0][0] - scored[1][0]
            < ambiguity_margin):
        return ''
    best = scored[0][1]
    if len(word) > len(best) and _contained_in_longer_name(best, registry):
        return ''
    return best


def _contained_in_longer_name(name: str, registry: list[str]) -> bool:
    """名单里有没有另一个名字比 ``name`` 长、并且把 ``name`` 的每个字按顺序都包含在内。"""
    return any(other != name and len(other) > len(name)
               and longest_common_subsequence_length(name, other) == len(name)
               for other in registry)


#: 一格卡名过归一门的三档结果:形变归一后精确命中名单 / 相似匹配命中名单 / 认不出。
SLOT_EXACT: str = 'exact'
SLOT_APPROX: str = 'approx'
SLOT_UNKNOWN: str = 'unknown'


@dataclass(frozen=True)
class SlotResolve:
    """一格卡名过归一门的结果。
    canon:名单里的规范名;认不出 = ``CANDIDATE_UNKNOWN``。
    tier:三档之一(:data:`SLOT_EXACT` / :data:`SLOT_APPROX` / :data:`SLOT_UNKNOWN`)。
    raw:画面上读到的原文;这一格没读到字 = 空串。"""

    canon: str
    tier: str
    raw: str = ''


def resolve_slot_texts(texts: list[str],
                       resolve_one: Callable[[str], SlotResolve]) -> SlotResolve:
    """一个卡位分到几条文字时怎么定名字(纯函数)。
    ``texts`` = 这个卡位分到的文字,按画面从上到下;``resolve_one`` = 这个画面对一条文字的归一。
    逐条归一,取第一条过得去的;都过不去、而拼起来能归一,才算拼出来的名字;
    仍不中 = 认不出,原文留最靠上的一条。一条文字都没有 = 认不出、原文空串(整格没读到字)。"""
    if not texts:
        return SlotResolve(canon=CANDIDATE_UNKNOWN, tier=SLOT_UNKNOWN)
    for text in texts:
        r = resolve_one(text)
        if r.tier != SLOT_UNKNOWN:
            return r
    if len(texts) > 1:
        joined = ''.join(texts)
        r = resolve_one(joined)
        if r.tier != SLOT_UNKNOWN:
            return SlotResolve(canon=r.canon, tier=r.tier, raw=joined)
    return SlotResolve(canon=CANDIDATE_UNKNOWN, tier=SLOT_UNKNOWN,
                       raw=texts[0])


def place_by_area(raws: list[tuple[str, int]],
                  centers_x: list[int]) -> list[list[tuple[str, int]]]:
    """按建档卡区对位(纯函数):把读到的 (原文, 文字框中心 x) 分给各个卡位,每条归中心 x 离它最近的卡位。
    返回每个卡位分到的文字条(同卡位保持读入顺序),与 ``centers_x`` 同长;下标 = 卡位 - 1。
    [索引定义] centers_x 的下标 = 画面物理卡位 - 1,取值时机 = 调用时由画面档现取;
    没分到文字的卡位就是「整格没读到字」。"""
    out: list[list[tuple[str, int]]] = [[] for _ in centers_x]
    for raw in sorted(raws, key=lambda t: t[1]):
        i = min(range(len(centers_x)), key=lambda k: abs(centers_x[k] - raw[1]))
        out[i].append(raw)
    return out


def demote_duplicate_slots(resolved: list[SlotResolve]) -> list[SlotResolve]:
    """互斥屏的同名冲突降级(纯函数),输入输出同长同序。
    多格归到名单里同一个名字 = 其中至少一格读错了:靠相似匹配命中的格降成认不出;
    降完仍有多格精确命中(分不出哪格读错)→ 这些格一起降成认不出。
    重复名合法的画面(武装箱、主角光环)不调本函数。"""
    out = list(resolved)
    by_name: dict[str, list[int]] = {}
    for i, r in enumerate(out):
        if r.tier != SLOT_UNKNOWN:
            by_name.setdefault(r.canon, []).append(i)
    for idxs in by_name.values():
        if len(idxs) < 2:
            continue
        approx = [i for i in idxs if out[i].tier == SLOT_APPROX]
        exact = [i for i in idxs if out[i].tier == SLOT_EXACT]
        demote = idxs if len(exact) > 1 else approx
        for i in demote:
            out[i] = SlotResolve(canon=CANDIDATE_UNKNOWN, tier=SLOT_UNKNOWN,
                                 raw=out[i].raw)
    return out


#: 角色名里间隔号的文字识别变体:注册表规范名用「·」(U+00B7),画面上同一位置两种读法都出现过。
#: 按名查注册表之前先把这一族换成间隔号。
CHAR_NAME_SEP_CANON: str = '·'
CHAR_NAME_SEP_RE: re.Pattern[str] = re.compile('[•‧∙・]')   # U+2022 圆点 / U+2027 / U+2219 / U+30FB


#: 形近兜底的相似阈值 = str_utils.find_best_match_by_similarity 现行惯例 0.5(两字名单名差一字恰
#: 0.5,「爻光」误读「交光」可归位);并列拒判分差 0.05(等长单字替换的分只落在 1-1/len,并列即拒)。
CHAR_SIMILAR_THRESHOLD: float = 0.5
CHAR_SIMILAR_AMBIGUITY_MARGIN: float = 0.05


def _similar_char_name(text: str) -> str | None:
    """角色名形近兜底(纯函数):OCR 形近误读的典型形态 = 等长单字替换(「爻光」读成「交光」),
    故只在等长名单候选里做 Levenshtein 相似匹配(str_utils,过 :data:`CHAR_SIMILAR_THRESHOLD`
    才收);放开等长限制会误收名字带里的非名字文本(实测「开拓银轨」距「开拓者」恰 0.5 被误收)。
    最佳与次高分差不足(:data:`CHAR_SIMILAR_AMBIGUITY_MARGIN`)= 名单内歧义不可分辨,不猜返 None。
    """
    roster = sorted(n for n in _CW.character_roster if len(n) == len(text))
    best, top = find_best_match_by_similarity(
        text, roster, threshold=CHAR_SIMILAR_THRESHOLD)
    if best is None:
        return None
    _second, second = find_best_match_by_similarity(
        text, [n for n in roster if n != best], threshold=0.0)
    if top - second < CHAR_SIMILAR_AMBIGUITY_MARGIN:
        return None
    return best


def canonical_char_name(text: str) -> str | None:
    """画面上读到的角色名 → 角色名单里的规范名;不是角色名单里的名字 → None。

    先按原文查;查不到把间隔号的识别变体(:data:`CHAR_NAME_SEP_RE`)换成规范间隔号再查;
    仍查不到走形近兜底(:func:`_similar_char_name`,等长单字替换 + 阈值 + 并列歧义拒判)。
    """
    hit = _CW.get_char(text)
    if hit is None:
        canon = CHAR_NAME_SEP_RE.sub(CHAR_NAME_SEP_CANON, text)
        hit = _CW.get_char(canon) if canon != text else None
    if hit is not None:
        return hit.name
    return _similar_char_name(text)


def shop_card_click_points(ctx: SrContext) -> list[Point]:
    """商店 5 牌位点击中心(按 商店牌-1..5 顺序,screen_info);screen 缺失 → []。

    商店牌 area 在开商店子态画面(``SHOP_SCREEN_NAME``)。
    """
    si = ctx.screen_loader.get_screen(SHOP_SCREEN_NAME)
    if si is None:
        return []
    pts: list[Point] = []
    for i in range(1, 6):
        area = next((a for a in si.area_list if a.area_name == f'{A_SHOP_CARD_PREFIX}{i}'), None)
        if area is not None and area.pc_rect is not None:
            pts.append(area.pc_rect.center)
    return pts


def _ocr(ctx: SrContext, screen: MatLike, rect: Rect | None,
         crop_first: bool = False) -> list:
    """对 screen 的 rect 区域 OCR(rect None → [])。
    crop_first=True = 先裁剪再识别:小字行全图识别路径漏检、先裁路径可读时用;弃 OCR 缓存,调用方按每帧调用次数取舍。
    """
    if rect is None:
        return []
    return ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect,
                                               crop_first=crop_first)


#: 小窗裁下来后放大的倍数:只含几个字符的小图原尺寸识别检不出或不稳,放大到此倍数才读得出。
MAGNIFIED_OCR_SCALE: float = 3.0


def ocr_magnified(ctx: SrContext, screen: MatLike, rect: Rect) -> list:
    """把建档的小窗裁下来放大后识别;小窗是空的 → []。识别结果的坐标是放大后小图上的,只用文字、不用坐标。入参 screen 是 RGB 通道口径。
    悬浮窗的调试模式开着时,这份结果在调试画面里的框画在放大后的位置上,不在原图位置。
    """
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return []
    big = cv2.resize(crop, None, fx=MAGNIFIED_OCR_SCALE, fy=MAGNIFIED_OCR_SCALE,
                     interpolation=cv2.INTER_CUBIC)
    return ctx.ocr_service.ocr_matcher.ocr(big, 0, -1)


#: 非 overlay 上层屏残余段(UPPER_SCREENS 第二段):会盖备战底层 UI 但不是 overlay 生命周期对象的画面——无 handler、无退场动作,overlay 注册表覆盖不到,在此显式列出。
UPPER_SCREENS_NON_OVERLAY: tuple[str, ...] = (
    # 位面过渡:过渡帧(无交互对象),钩子/帧态门需排除
    '货币战争-位面过渡',
    # 攻略码输入弹窗:工具域弹窗,非对局 overlay 生命周期对象
    '货币战争-攻略码输入弹窗',
    # 备战-角色详情:检视浮窗(无 handler/无退场动作)
    '货币战争-备战-角色详情',
    # 装备详情浮窗(点右侧装备弹)与角色信息提示(悬停角色 tooltip):is_prep_like_frame 逐屏判时命中各自识别标志,判为不干净帧。
    # 识别标志认不出的浮层帧会回落成备战、被放行,那一种没有判据能挡。
    # 注意:analyze_screen 拿全部画面一次判时这两种帧报普通备战(按注册序返首个命中,备战在前),与逐屏判定结果不同,别拿前者推断后者。
    '货币战争-备战-装备详情浮窗',
    '货币战争-备战-角色信息提示',
    # 赛前画面(对局外),非对局 overlay
    '货币战争-阵容编辑',
    '货币战争-模式选择',
)

#: 上层屏名单 = overlay 注册表派生段 + 非 overlay 残余段(防回归断言「常量 = 派生值」在测试仓 test_cw_overlay_registry.py)。
#: **逐个**判定,不能把名单与备战屏合并成一次 get_match_screen_name 调用——框架按注册序返首个命中,备战在前则上层帧照样先中备战。
UPPER_SCREENS: tuple[str, ...] = (
    derive_upper_screens() + UPPER_SCREENS_NON_OVERLAY
)

# 金币说明 overlay 识别标志:C 类无档案 overlay(无独立 screen 档案,进不了 UPPER_SCREENS)。
# 保留识别标志 OCR 判定(gold_info_overlay_open):判未知格时过门的结果之外单独看它,开着的帧备战席不判未知、不写观察。
_GOLD_INFO_ANCHOR_AREA: str = '标识-金币说明'
_GOLD_INFO_ANCHOR_TEXT: str = '金币说明'

#: 合成确认浮层识别的按帧缓存上限(条):缓存只为同帧只算一次,不同帧之间不复用,不设上限会随对局帧数一直长。
#: 每条持一整张 1080p 帧(约 6 MB),只需盖住在飞的帧(对局线程 + analyze_screen 线程,至多两三张),取 8 条留足余量。
_SYNTHESIS_OVERLAY_CACHE_MAX: int = 8

#: 合成确认浮层识别的按帧缓存(给 is_prep_like_frame 和 prep_frame_block_reason 用):键 = 帧对象 id,值 = (帧引用, 识别状态);末位插入,从最旧一条起淘汰。
#: 条目必须持帧引用——帧被回收后其 id 可能被新帧复用,只按 id 查会把上一帧的结果回给新帧;持有帧则 id 不会被复用。
#: OrderedDict 单方法调用在解释器锁下原子,账自身不加锁(对局线程和 analyze_screen 线程都可能调到)。
_SYNTHESIS_OVERLAY_CACHE: OrderedDict[int, tuple[MatLike, str]] = OrderedDict()


def _synthesis_overlay_state_of(ctx: SrContext, screen: MatLike) -> str:
    """这一帧上合成确认浮层的识别状态(四态之一),按帧缓存;对识别模块的导入放函数内(理由见模块头)。
    按钮模板或搜索矩形取不到时识别函数抛的异常照常上抛,由调用方 is_prep_like_frame 接住(异常 = 非备战帧)。
    """
    key = id(screen)
    cached = _SYNTHESIS_OVERLAY_CACHE.get(key)
    if cached is not None:
        return cached[1]
    from sr_od.application.currency_war.obs import cw_synthesis_overlay_obs
    state = cw_synthesis_overlay_obs.read_synthesis_overlay_of(ctx, screen).state
    _SYNTHESIS_OVERLAY_CACHE[key] = (screen, state)
    while len(_SYNTHESIS_OVERLAY_CACHE) > _SYNTHESIS_OVERLAY_CACHE_MAX:
        _SYNTHESIS_OVERLAY_CACHE.popitem(last=False)
    return state


def is_prep_like_frame(ctx: SrContext, screen: MatLike, *,
                       prep_names: Sequence[str] = (SCREEN_NAME,),
                       shop_names: Sequence[str] = (SHOP_SCREEN_NAME,)) -> bool:
    """帧态判据(三段式):先遍历 UPPER_SCREENS 逐屏判定,任一命中 → False;再判画面名在给定名单里,不在 → False;过渡帧/结算/事件/动画帧 → False。
    名字在 prep_names 里再判合成确认浮层(在场/成对配对有歧义/有按钮候选但配不成对,任一即 False,只有不在场才 True);名字在 shop_names 里不识别浮层,直接 True。
    第三段理由:合成确认浮层是备战画面的子态,在场时备战识别标志照样全中;该帧装备栏读数已知失真(产物预览格会被读成已入库),不能当干净帧放行。
    缺省名单只收普通备战与开商店两个画面名;现役调用方(后排布局未建档的留证采集,见 after_deployed_row_read)用的就是缺省名单,改缺省名单 = 那一处留证跟着换帧判。
    要在备战家族全部画面上判的调用方传 prep_names=PREP_FAMILY_SCREENS, shop_names=();判浮层条件与第二段用同一份名单,只认一个名字的话其余画面会被直接放行。
    用途:给读数链里的留证采集当帧态门(现役 = 后排布局未建档的留证;过渡帧、有上层画面或浮层在场的帧不留证);best-effort:识别异常 → False。
    Args: ctx 运行上下文;screen 待判的帧(RGB);prep_names 算备战的画面名;shop_names 算「商店开着」的画面名。
    """
    try:
        from one_dragon.base.screen import screen_utils
        from sr_od.application.currency_war.obs import cw_synthesis_overlay_obs
        for _upper in UPPER_SCREENS:
            if screen_utils.get_match_screen_name(
                    ctx=ctx, screen=screen,
                    screen_name_list=[_upper],
                    crop_first=False) is not None:
                return False
        name = screen_utils.get_match_screen_name(
            ctx=ctx, screen=screen,
            screen_name_list=[*prep_names, *shop_names],
            crop_first=False)
        if name is None:
            return False
        # 靠「或」的短路:屏名在 shop_names 时后半句不求值、不识别浮层;屏名在 prep_names 里时才识别,且只有浮层不在场才算备战帧。
        return name not in prep_names or _synthesis_overlay_state_of(
            ctx, screen) == cw_synthesis_overlay_obs.STATE_ABSENT
    except Exception:   # noqa: BLE001  判据 best-effort;异常=不触发
        return False


def gold_info_overlay_open(ctx: SrContext, screen: MatLike) -> bool:
    """金币说明 overlay 在场判定(识别标志 OCR,复用全图 OCR 缓存)。C 类无档案 overlay:无独立 screen 档案进不了 UPPER_SCREENS,两段式天然看不见;判未知格时过门的结果之外单独看它,开着的帧备战席不判未知、不写观察。
    best-effort:识别标志 area 缺失/异常 → False(不拦,回落两段式)。
    """
    try:
        r = _area_rect(ctx, _GOLD_INFO_ANCHOR_AREA, SCREEN_NAME)
        if r is None:
            return False
        return any(_GOLD_INFO_ANCHOR_TEXT in (t.data or '')
                   for t in _ocr(ctx, screen, r))
    except Exception:   # noqa: BLE001  best-effort;异常=不拦
        return False


def prep_frame_block_reason(ctx: SrContext, screen: MatLike, *,
                            overlay_state: str | None = None) -> str | None:
    """这一帧的备战席、上阵两排该不该判未知、写观察:有上层画面盖着返回 'upper:<画面名>',
    合成确认浮层在场返回 'synthesis_overlay',都不在返回 None。screen 为 RGB。
    画面名不在备战家族和开商店名单里的帧也返回 None(是不是备战画面由调用方判);开商店画面不识别浮层。
    overlay_state = 调用方已经读到的浮层状态(cw_synthesis_overlay_obs 的四个状态常量之一),传了就不自己识别;
    识别异常向上抛,调用方按「不挡」处理并留告警(挡住写入会让备战席停在旧值上,比写错一帧更糟)。"""
    from one_dragon.base.screen import screen_utils
    from sr_od.application.currency_war.obs import cw_synthesis_overlay_obs
    for upper in UPPER_SCREENS:
        if screen_utils.get_match_screen_name(
                ctx=ctx, screen=screen, screen_name_list=[upper],
                crop_first=False) is not None:
            return f'upper:{upper}'
    if overlay_state is not None:
        return (None if overlay_state == cw_synthesis_overlay_obs.STATE_ABSENT
                else 'synthesis_overlay')
    name = screen_utils.get_match_screen_name(
        ctx=ctx, screen=screen,
        screen_name_list=[*PREP_FAMILY_SCREENS, SHOP_SCREEN_NAME],
        crop_first=False)
    if name in PREP_FAMILY_SCREENS and _synthesis_overlay_state_of(
            ctx, screen) != cw_synthesis_overlay_obs.STATE_ABSENT:
        return 'synthesis_overlay'
    return None


def false_candidates_by_count(recognized_size: int, candidate_count: int,
                              paddle_x: int | None) -> bool:
    """前后排的候选格是不是全被占用判断骗了:画面上的上阵规模等于已认出角色的规模合计,
    场上没有留给未知的位置。paddle_x 没读到或两侧任一被门挡 → False(分不清,照写未知)。
    两边的口径要一样(recognized_size 含主角光环持有者的额外占用),见 team_size_of_units。"""
    if paddle_x is None or candidate_count <= 0:
        return False
    return recognized_size == paddle_x


def candidates_over_deploy_count(recognized_size: int, candidate_count: int,
                                 paddle_x: int | None) -> bool:
    """认出的加候选的人数是不是超过了画面上阵人数:候选格比留给未知的位置多,读数当不了真
    (疑遮挡假未知,上阵两排本帧不采)。paddle_x 没读到 → False(这道证据不启用,照写未知)。
    调用方先问 :func:`false_candidates_by_count`(候选全假的严格相等判据),两问互斥:
    相等分支命中时不会走到这里。两边的口径要一样(recognized_size 含主角光环持有者的
    额外占用),见 team_size_of_units。"""
    if paddle_x is None or candidate_count <= 0:
        return False
    return recognized_size + candidate_count > paddle_x


def _first_int(texts: list[str]) -> int | None:
    """从文本列表提取第一个整数(逐文本正则);无则 None。"""
    for t in texts:
        m = re.search(r'\d+', t)
        if m:
            return int(m.group())
    return None
