"""货币战争 OCR 观测层共享基础设施:screen_info 区域读取 + OCR helper + 常量。

各画面观测模块(``cw_briefing_obs`` 简报 / ``cw_settlement_obs`` 结算 / ``cw_observation`` 备战)
共用的 helper 与 screen_info area 名 / 坐标系常量集中于此,**避免循环导入**(本模块只依赖
底层 geometry/ctx 与 kernel 兄弟模块)。

**对识别模块的函数内导入**(首例 = :func:`is_prep_like_frame` 的合成确认浮层段):
合成确认浮层的识别函数备料时要取本模块的 ``_area_rect``,那个识别模块已经导入本模块;
本模块反过来要用它时只在函数体内导入、不写进模块头,否则两头互相导入。该段的识别
结果按帧缓存在本模块级(缓存的键、上限与理由见 :data:`_SYNTHESIS_OVERLAY_CACHE_MAX`)——
只给 :func:`is_prep_like_frame` 这条路径用;其余消费面(底层函数 ``observe_prep_screen``
里的认一遍、备战画面 op、退出链判定、装备读帧刷新原语)直接调识别函数、不经过它。

**区域单一真相源 = screen_info**(用户 2026-08-03):备战 ``currency_war_battle_prep.yml``
(screen「货币战争-备战」)、简报 ``currency_war_briefing.yml``。改区域改 yml 即可,不动代码。
本模块经 ``ctx.screen_loader`` 读 area 的 pc_rect。
例外申报:本文件存有唯一一个坐标常量 ``CW_BLANK_CLICK_RECT``(跨屏空白惰性
点击区),入住理由与不建档依据见该常量注释——其余区域坐标一律以
screen_info 为真相源。
"""
from __future__ import annotations

import re
from collections import OrderedDict
from collections.abc import Sequence

import cv2
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils.str_utils import longest_common_subsequence_length
from sr_od.application.currency_war.data.cw_chars import get_char
from sr_od.application.currency_war.kernel.cw_overlay_registry import (
    derive_upper_screens,
)
from sr_od.context.sr_context import SrContext

# screen_info「货币战争-备战」(currency_war_battle_prep.yml)area 名
SCREEN_NAME: str = '货币战争-备战'
# 开商店子态画面(currency_war_battle_prep_shop_open.yml):商店牌/刷新/收起 等商店态 area 迁此
SHOP_SCREEN_NAME: str = '货币战争-备战-开商店'
# 开拓银轨商店浮层画面(currency_war_battle_prep_pioneer_shop.yml):备战画面上的
# 浮层,收店控件 = 左缘浮动徽记(非面板开关)
PIONEER_SHOP_SCREEN_NAME: str = '货币战争-备战-开拓商店'

#: 备战家族画面名:四个画面档同布局、同全量可读,只有右下角主按钮的文字不同
#: (出战 / 跳过 / 选择主角 / 茶歇预告)。底层函数 ``observe_prep_screen`` 按本名单在这
#: 四个画面上读同一份备战全量读数并写状态——bot 的画面 op 和 MCP 的画面观察器覆盖的
#: 画面集合一致。只收普通备战一个画面名的话,其余三种帧上状态就断了。
PREP_FAMILY_SCREENS: tuple[str, ...] = (
    SCREEN_NAME,
    '货币战争-备战-免战',
    '货币战争-备战-选择主角',
    '货币战争-备战-茶歇预告',
)

#: 压在备战界面上的展示型浮层(点空白关闭,无选择分支):出现 = 备战界面已经在底下
#: (画面档的识别标志含备战底屏的「备战阶段」,只认压在备战上的浮层)。
#: 只供「到没到备战」「备战就绪没有」这类问法把它算作备战;要操作备战界面的调用方
#: 不该算(浮层在时点击落不到备战界面上)。
PREP_INTRO_OVERLAY_SCREENS: tuple[str, ...] = ('货币战争-备战-奇遇介绍',)
# 翡翠(独立羁绊「黑市主理人」)在场上时的专属商店面板,压在备战上半部(画面档 cw_prep_black_market.yml)
BLACK_MARKET_SCREEN_NAME: str = '货币战争-备战-黑市商店'
#: 压在备战界面上的商店面板(金币商店展开 / 开拓商店 / 黑市商店):面板在时备战界面
#: 已经在底下,点击落不到备战界面上。战斗结束回到备战时金币商店自动展开、进新节点时
#: 黑市商店自动弹出、开拓商店首次开张自动弹出——「已回到备战」这类到达判定要把它们
#: 算进去(收面板归主循环按画面身份派发各自的处理器);「这一帧是不是备战画面」的
#: 认领判定不该算。
PREP_PANEL_SCREENS: tuple[str, ...] = (
    SHOP_SCREEN_NAME, PIONEER_SHOP_SCREEN_NAME, BLACK_MARKET_SCREEN_NAME)

#: 补给锁定画面(在补给里点「返回备战界面」后的备战形态:右上角是「返回补给阶段」钮)。
#: 备战画面档的识别标志含右上角的「数据银行」「数据统计」两个图标,锁定态上这两个图标
#: 被返回钮盖掉,所以锁定态不会被认成备战(遭遇 / 策略 / 主角 / 茶歇四个锁定画面同理)。
SUPPLY_LOCK_SCREEN_NAME: str = '货币战争-备战-补给锁定'
#: 补给锁定画面档里的返回钮(识别标志之一;点它回补给画面)。
SUPPLY_LOCK_RETURN_AREA: str = '按钮-返回补给阶段'

A_GOLD: str = '文本-金币数'
A_PHASE: str = '区域-阶段'
A_SHOP_CARD_PREFIX: str = '商店牌-'        # 商店牌-1..5(点击中心;商店态,读 SHOP_SCREEN_NAME)

# sanity bounds(越界 → 丢弃用默认,防误读级联:gold 读成 500 → 狂买)
GOLD_MIN, GOLD_MAX = 0, 400
HP_MIN, HP_MAX = 0, 200
LEVEL_MIN, LEVEL_MAX = 1, 10

# 跨屏空白惰性点击区(右下角,避开中央内容):入口链弹窗(「点击空白处关闭/
# 继续」类)与战斗窗点空白加速共用。不建档的唯一主理由 = **消费端跨屏**——
# 弹窗可盖入口流程任意帧、空白点击横跨战斗/结算多屏,screen_info 的
# (screen, area) 键控与该消费形态失配(跨屏正交元素消费端禁锁死单一屏查);
# 空白区建档本身可行(currency_war_battle_prep.yml::区域-空白关闭 等裸 rect
# area 在档先例),只是对本消费集不适用。
CW_BLANK_CLICK_RECT: Rect = Rect(1450, 920, 1560, 980)

# 简报屏(对局开始,词缀/首领读取;非备战)
BRIEFING_SCREEN: str = '货币战争-简报'

# 钻装备名集合(游戏装备真值,读数域共用):obs 补给钻识别(obs/cw_node_obs
# 文本兜底 + SIFT 模板筛)与策略层奖励 tiebreak 同源消费。手维护非生成,
# 勿迁 data/cw_equipment_data——该文件由 skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py
# 整文件覆写,手加常量重跑即蒸发;注册表内三钻无标志字段可派生。
DIAMOND_EQUIP_NAMES: frozenset[str] = frozenset({'红钻', '蓝钻', '财富宝钻'})


def _area_rect(ctx: SrContext, name: str, screen_name: str = SCREEN_NAME) -> Rect | None:
    """从 screen_info 取 area 的 pc_rect(Rect);画面或区域缺失 → None。

    Args:
        screen_name: 画面名(默认备战);事件态画面(投资环境/投资策略等)传其画面名。
    """
    loader = ctx.screen_loader
    # 画面没建档时加载器的 get_screen 直接抛异常,先查它在不在加载器的画面表里;
    # 只把「画面没建档」当缺失,加载器本身坏了照样报错。
    if screen_name not in loader.screen_info_map:
        return None
    si = loader.get_screen(screen_name)
    if si is None:
        return None
    area = next((a for a in si.area_list if a.area_name == name), None)
    return area.pc_rect if (area is not None and area.pc_rect is not None) else None


def area_center(ctx: SrContext, name: str, screen_name: str = SCREEN_NAME) -> Point | None:
    """从 screen_info 取 area 中心 Point(点击用);缺失 → None。

    Args:
        screen_name: 画面名(默认备战);事件态画面(投资环境/投资策略等)传其画面名。
    """
    rect = _area_rect(ctx, name, screen_name)
    return rect.center if rect is not None else None


def lcs_resolve_strict(word: str, registry: list[str], threshold: float,
                       ambiguity_margin: float) -> str:
    """LCS 相似解析(观察标准化门第二段域级单一实现;规范 =
    ``screens/op-layer.md`` §1.1 观察标准化门):逐注册表名算分
    (LCS 长度 / 注册表名长度,与 ``find_best_match_by_lcs`` 同式)→
    过阈值入榜 → **次高分差拒判**——最高分与次高分差值不足
    ``ambiguity_margin`` = 注册表内歧义不可分辨 = 转换失败(禁直接取
    最高分;先例 = 投资环境屏实机「击口概念股」对击破/追击概念股同分
    0.8,卡面与注册表一一对应,近分必有误读);否则返回最高分标准名。
    无过阈值命中同样返回 ''(转换失败)。

    稳定排序:同分保注册表序(确定性不随遍历序漂移)。阈值与分差
    常量住各屏(取值随注册表名长/误读形态校准),本函数只承载判法。

    为什么不用 ``find_best_match_by_lcs``:其单返回值表达不了「最高 /
    次高分差」判据,歧义时会静默取最高分(用户裁定 2026-09-22 全族
    统一拒判)。

    另判「读到的比归到的名单名长」:分数按名单名长度算,读数多出来的字不扣分。
    名单里有「特战资金」和「特战资金+」这种一个名字加长就是另一个名字的时候,
    「特战资金口」(加号读错)对「特战资金」是满分。多出来的那个字分不清是噪声
    还是更长那个名字的一部分,同判歧义、转换失败(归过去会把带加号的策略记成
    不带加号的)。名单里没有更长的名字包含它时,多一个噪声字照常归回。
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


#: 角色名里间隔号的文字识别变体。注册表的规范名用间隔号「·」(U+00B7);画面上同一个位置两种读法都
#: 出现过(同一张帧上相邻两列,一列读成间隔号、一列读成圆点),所以按名查注册表之前先把这一族换成间隔号。
CHAR_NAME_SEP_CANON: str = '·'
CHAR_NAME_SEP_RE: re.Pattern[str] = re.compile('[•‧∙・]')   # U+2022 圆点 / U+2027 / U+2219 / U+30FB


def canonical_char_name(text: str) -> str | None:
    """画面上读到的角色名 → 角色名单里的规范名;不是角色名单里的名字 → None。

    先按原文查;查不到把间隔号的识别变体(:data:`CHAR_NAME_SEP_RE`)换成规范间隔号再查。
    """
    hit = get_char(text)
    if hit is None:
        canon = CHAR_NAME_SEP_RE.sub(CHAR_NAME_SEP_CANON, text)
        hit = get_char(canon) if canon != text else None
    return hit.name if hit is not None else None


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

    ``crop_first=True`` 走先裁剪再识别路径:小字行全图识别路径漏检、先裁路径可读时
    用(先例 = 银轨商店横幅「×0」余额行);弃 OCR 缓存,调用方按每帧调用次数取舍。
    """
    if rect is None:
        return []
    return ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect,
                                               crop_first=crop_first)


#: 小窗裁下来后放大的倍数:只含几个字符的小图(单个数字、两三位数),文字识别原尺寸
#: 检不出或者不稳,放大到这个倍数才读得出。
MAGNIFIED_OCR_SCALE: float = 3.0


def ocr_magnified(ctx: SrContext, screen: MatLike, rect: Rect) -> list:
    """把建档的小窗裁下来放大后识别;小窗是空的 → []。

    识别结果的坐标是放大后小图上的,只用文字、不用坐标。入参 screen 是 RGB 通道口径。
    悬浮窗的调试模式开着时,这份结果在调试画面里的框画在放大后的位置上,不在原图位置。
    """
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return []
    big = cv2.resize(crop, None, fx=MAGNIFIED_OCR_SCALE, fy=MAGNIFIED_OCR_SCALE,
                     interpolation=cv2.INTER_CUBIC)
    return ctx.ocr_service.ocr_matcher.ocr(big, 0, -1)


#: 非 overlay 上层屏残余段(两段式第二段;设计终版定案 2):
#: 会盖备战底层 UI、但**不是 overlay 生命周期对象**的画面——无 handler、
#: 无退场动作,注册表语义覆盖不到,显式保留 + 逐条 why 问责
#: (防「整表派生」强迫僵尸 spec 进注册表;注册表一致性测试断言
#: 「常量 = 派生值」防手改绕过派生)。
UPPER_SCREENS_NON_OVERLAY: tuple[str, ...] = (
    # 位面过渡:过渡帧(无交互对象),钩子/帧态门需排除
    '货币战争-位面过渡',
    # 攻略码输入弹窗:工具域弹窗,非对局 overlay 生命周期对象
    '货币战争-攻略码输入弹窗',
    # 备战-角色详情:检视浮窗(无 handler/无退场动作)
    '货币战争-备战-角色详情',
    # 装备详情浮窗(点右侧装备弹,备战底层 UI 全可见)与 角色信息提示(悬停角色
    # tooltip):两个形态各有自己的画面档。is_prep_like_frame 逐个上层画面单独判,
    # 在这两种帧上命中它们自己的识别标志,判为不干净帧(归档帧 equip_detail_roller /
    # equip_detail_synth_target / char_detail 实测)。识别标志认不出的浮层帧会回落成
    # 备战、被放行,那一种没有判据能挡。
    # 注意:analyze_screen 拿全部画面一次判时,这两种帧报的是普通备战(框架按注册序
    # 返首个命中,备战在前)——和逐屏判定的结果不同,别拿前者推断后者。
    '货币战争-备战-装备详情浮窗',
    '货币战争-备战-角色信息提示',
    # 赛前画面(对局外),非对局 overlay
    '货币战争-阵容编辑',
    '货币战争-模式选择',
)

#: 上层屏名单 = overlay 注册表派生段 + 非 overlay 残余段(两段拼接使残余屏
#: 移到段尾——逐屏判定的布尔结果与
#: 顺序无关,行为不变,消费方 is_prep_like_frame 零改动。防回归断言
#: 「常量 = 派生值」在测试仓 test_cw_overlay_registry.py)。
#: **逐个**判定,不能把名单与备战屏合并成一次 get_match_screen_name
#: 调用——框架按注册序返首个命中,备战在前则上层帧照样先中备战。
UPPER_SCREENS: tuple[str, ...] = (
    derive_upper_screens() + UPPER_SCREENS_NON_OVERLAY
)

# 金币说明 overlay 识别标志(Revision):C 类无档案 overlay(无独立 screen
# 档案,进不了 UPPER_SCREENS),保留识别标志 OCR 判定作为钩子帧态门的补充第三段
# (证据帧 034f8ef3:标题识别标志「标识-金币说明」pc_rect (1000,370,1165,435))。
_GOLD_INFO_ANCHOR_AREA: str = '标识-金币说明'
_GOLD_INFO_ANCHOR_TEXT: str = '金币说明'

#: 合成确认浮层识别的按帧缓存上限(条)。缓存只为「同一帧内多个钩子各调一次判定,
#: 只算一次」而设,不同帧之间不复用结果,所以必须有上限,否则随对局帧数一直长。
#: 每个条目持有一整张 1080p 帧(约 6 MB),而上限只需要盖住在飞的帧——对局线程的
#: 当前帧、analyze_screen 线程的当前帧,至多两三张——取 8 条留足余量(稳态最多占
#: 约 50 MB)。
_SYNTHESIS_OVERLAY_CACHE_MAX: int = 8

#: 合成确认浮层识别的按帧缓存(只给 :func:`is_prep_like_frame` 用):键 = 帧对象的
#: ``id``,值 = (帧引用, 识别状态)。条目必须持帧引用——帧被回收后它的编号可能被新帧
#: 复用,只按编号查会把上一帧的结果回给新帧;被持有的帧不会被回收,编号就不会被复用。
#: 末位插入、从最旧一条起淘汰(``OrderedDict`` 的单个方法调用在解释器锁下原子:这道门
#: 在对局线程和 analyze_screen 线程上都可能被调到)。
_SYNTHESIS_OVERLAY_CACHE: OrderedDict[int, tuple[MatLike, str]] = OrderedDict()

#: 采集停机钩子触发账的条数上限(条)。每个条目持有一整张 1080p 帧(约 6 MB),而账
#: 只需要盖住在飞的帧——对局线程的当前帧、analyze_screen 线程的当前帧,至多两三张
#: ——取 8 条留足余量(理由同 :data:`_SYNTHESIS_OVERLAY_CACHE_MAX`)。边界:同一时刻
#: 在飞的帧超过上限时,最旧的条目被挤掉,它那一帧的停机钩子触发过的事实查不到。
_STOP_HOOK_LEDGER_MAX: int = 8

#: 采集停机钩子触发账(按帧记):键 = 帧对象的 ``id``,值 = (帧引用, 原因代码)。
#: 条目必须持帧引用——帧被回收后它的编号可能被新帧复用,只按编号查会把上一帧的
#: 记录回给新帧;被持有的帧不会被回收,编号就不会被复用。
#: 条目寿命 = 从记下到被上限淘汰为止,不主动清除。新帧记在末尾;同一帧再记只改原因、
#: 不挪位置;从最旧一条起淘汰(``OrderedDict`` 的单个方法调用在解释器锁下原子:这本账
#: 在对局线程和 analyze_screen 线程上都可能被写到;同一时刻的写者个数由用法保证,
#: 账自身不加锁)。
_STOP_HOOK_LEDGER: OrderedDict[int, tuple[MatLike, str]] = OrderedDict()


def _synthesis_overlay_state_of(ctx: SrContext, screen: MatLike) -> str:
    """这一帧上合成确认浮层的识别状态(四态之一),按帧缓存。

    对识别模块的导入放函数内(理由见模块头)。按钮模板或搜索矩形取不到时识别函数抛
    的异常照常上抛,由调用方 :func:`is_prep_like_frame` 的既有写法接住(异常 = 非备战帧)。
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
    """帧态判据(三段式):**先**遍历 ``UPPER_SCREENS`` 逐屏
    get_match_screen_name,任一命中 → False(上层画面在场 = 非备战帧;
    上层不排除时,压在备战上的浮层帧会被当成备战帧放行误拖);**全部未命中后**再判
    画面名在不在给定名单里(id_mark 体系,框架 screen_utils):不在 → False;
    名字在 ``prep_names`` 里再判合成确认浮层——在场、成对配对有歧义、有按钮候选
    但配不成对,任一即 False,只有不在场才 True;名字在 ``shop_names`` 里不识别
    浮层,直接 True。过渡帧/结算/事件/动画帧 → False。

    第三段的理由:合成确认浮层是备战画面的子态,在场时备战的识别标志照样全中;
    该帧的装备栏读数已知失真(产物预览格会被读成已入库),采集停机钩子与读数冲突
    仲裁落在这一帧上,采到的、仲裁的都是失真读数。开商店的帧不读右侧装备栏
    (商店开着时不识别、不处置合成确认浮层的同一条口径)。

    两个名单缺省只收普通备战与开商店两个画面名,其余三个备战家族画面
    (:data:`PREP_FAMILY_SCREENS`)不算。缺省值同时是埋在读数函数深处的采集停机钩子
    的行为:停机钩子拿缺省值调本判据,改缺省名单等于让停机钩子也在另外三种帧上
    触发。要在备战家族全部画面上判「这一帧干不干净」的调用方(画面观察器)传
    ``prep_names=PREP_FAMILY_SCREENS, shop_names=()``。判浮层那一段的条件是
    「画面名在 ``prep_names`` 里」,与第二段用同一份名单——只认其中一个名字的话,
    名单里的其余画面会被直接放行,而浮层开着的帧认出来的画面正是「选择主角」。

    用途:**采集·停机钩子自检**——埋在 reader 深处的钩子
    (summon/bookcard/layout/star)任何调用路径下先过本判据,
    过渡帧不触发(防误采/误停;动画帧实证形态);画面观察器拿它判「有上层画面盖着
    或合成确认浮层在场」的帧不写状态。
    OCR 成本:上层判定与备战判定同帧复用全图 OCR 缓存(crop_first=False),
    对抗报告已证成本可忽略;浮层识别的模板匹配按帧缓存,同帧只算一次。
    best-effort:识别异常 → False(保守,不触发钩子、不写状态)。

    Args:
        ctx: 运行上下文。
        screen: 待判的帧(RGB)。
        prep_names: 算备战的画面名;命中其中之一时接着判合成确认浮层。
        shop_names: 算「商店开着」的画面名;命中其中之一时不判浮层,直接算干净帧。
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
        # 「或」的短路即口径:屏名是开商店时后半句不求值,不识别浮层;屏名在 prep_names
        # 里时才识别,且只有浮层不在场才算备战帧。
        return name not in prep_names or _synthesis_overlay_state_of(
            ctx, screen) == cw_synthesis_overlay_obs.STATE_ABSENT
    except Exception:   # noqa: BLE001  判据 best-effort;异常=不触发
        return False


def note_stop_hook_fired(screen: MatLike, reason: str) -> None:
    """记一笔:这一帧上有采集停机钩子触发了(``reason`` = 原因代码)。

    谁记:各个采集停机钩子,在「确认触发条件成立」的那一刻记——不在钩子入口记
    (入口每读一次备战席都被调,认不认得出槽位都调,记在入口等于每一帧都被记成
    触发过),也不在钩子内部的各道门之后记(那些门只管 bot 停不停,门用的画面名
    名单比本账的读者要写的画面窄;记在门后,过不了门的帧上账是空的,槽位被丢掉了、
    回执却报成可用)。

    谁读:画面观察器,调完观察之后查这一帧(:func:`stop_hook_fired_on`)。bot 的
    对局线程不读——它靠停机本身承载这件事。
    """
    _STOP_HOOK_LEDGER[id(screen)] = (screen, reason)
    while len(_STOP_HOOK_LEDGER) > _STOP_HOOK_LEDGER_MAX:
        _STOP_HOOK_LEDGER.popitem(last=False)


def stop_hook_fired_on(screen: MatLike) -> str | None:
    """这一帧有没有被采集停机钩子记过:返回原因代码,没记过返 ``None``。"""
    entry = _STOP_HOOK_LEDGER.get(id(screen))
    return None if entry is None else entry[1]


def gold_info_overlay_open(ctx: SrContext, screen: MatLike) -> bool:
    """金币说明 overlay 在场判定(Revision 第三段;识别标志 OCR,
    全图 OCR 缓存复用)。C 类无档案 overlay:无独立 screen 档案进不了
    ``UPPER_SCREENS``,两段式天然看不见 → 钩子停机前以识别标志命中作补充排除。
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


def _first_int(texts: list[str]) -> int | None:
    """从文本列表提取第一个整数(逐文本正则);无则 None。"""
    for t in texts:
        m = re.search(r'\d+', t)
        if m:
            return int(m.group())
    return None
