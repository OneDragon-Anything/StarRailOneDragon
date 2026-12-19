"""差分宇宙的策略:挑祝福、挑奇物、挑方程的规则,事件选项的认清单与排序。

纯函数、无上下文:名单和开关来自差分宇宙策略配置,经上下文的
``ctx.div_uni_strategy_config.to_strategy()`` 转成 :class:`DivUniStrategy`
交给这里的函数;函数自己不读文件、不碰游戏。换策略只改本文件。
"""
from dataclasses import dataclass

from one_dragon.utils.str_utils import longest_common_subsequence_length
from sr_od.application.div_uni.obs.recognizers.div_uni_choose_common import CardRead

#: 事件名粗筛阈值:清单事件名和画面事件名两个方向的比例都要不低于它
EVENT_NAME_SIMILARITY: float = 0.75
#: 选项标题行匹配阈值:清单标题行和画面标题行两个方向的比例都要不低于它
OPTION_TITLE_SIMILARITY: float = 0.8

#: 标题行比之前两边的写法统一:去掉的字符(空白、引号族、星号、间隔号族、
#: 省略号族和句点、破折号、波浪线;画面把『』读成「」或 *…*,间隔号 • 读成 ·,
#: 省略号读成 ... 或 …)
_NORMALIZE_DROP_CHARS = set(' \t\n\r\'"‘’“”「」『』*＊·•….—～~　')
#: 全角标点转半角(括号、冒号、逗号、叹号、问号)
_NORMALIZE_TRANSLATE = str.maketrans({'（': '(', '）': ')', '：': ':',
                                      '，': ',', '！': '!', '？': '?'})


def normalize_text(text: str) -> str:
    """两边文字统一写法,比之前用:去空白;去掉引号、星号、间隔号、省略号
    (含画面把省略号读成的 ...);全角括号、冒号、逗号、叹号、问号转半角。"""
    return ''.join(ch for ch in text.translate(_NORMALIZE_TRANSLATE)
                   if ch not in _NORMALIZE_DROP_CHARS)


def lcs_ratio(source: str, target: str) -> float:
    """相似比例:两串按序共有的最长部分占 source 长度的比例(0~1)。

    :param source: 被比的那个串(比例按它的长度算)
    :param target: 比过去的串
    """
    a, b = normalize_text(source), normalize_text(target)
    if not a:
        return 0.0
    return longest_common_subsequence_length(a, b) / len(a)


def similar_both_way(text_a: str, text_b: str, threshold: float) -> bool:
    """两个方向的相似比例都不低于 threshold。任一边统一写法后是空串算不相似。"""
    a, b = normalize_text(text_a), normalize_text(text_b)
    if not a or not b:
        return False
    common = longest_common_subsequence_length(a, b)
    return common >= len(a) * threshold and common >= len(b) * threshold


def cards_log_text(reads: list[CardRead]) -> str:
    """一行日志摘要:每张卡的序号、卡名(没读出写「没读出」)、对上的星级和
    命途或类别(没对上写「没对上」)。对上数据表的卡写数据表里的名字:文字
    识别读出的写法会错字,照抄进日志不好对着数据表查。"""
    parts: list[str] = []
    for read in reads:
        name = card_table_name(read) or read.name or '没读出'
        if read.entries is None:
            brief = '没对上'
        else:
            best = max(read.entries, key=lambda e: e.get('rarity') or 0)
            kind = best.get('path') or best.get('category') or ''
            brief = f"{best.get('rarity') or 0}星{kind}"
        parts.append(f'第{read.slot}张「{name}」{brief}')
    return '、'.join(parts)


#: 起点判定连等封顶(轮,每轮 1 秒):等画面从淡入里稳定出来
START_MAX_WAITS: int = 3
#: 一页点卡的封顶(次):点完「确认」没亮 = 没选中,重点封顶
MAX_CARD_CLICKS: int = 3
#: 每页第一次点卡前的等待(秒):页面淡入动画约 1~2 秒,动画没完时游戏不接受点击
FADE_IN_WAIT_SECONDS: float = 2.0
#: 点卡后到验「确认」亮没亮的等待(秒)
CLICK_CHECK_WAIT_SECONDS: float = 1.5
#: 确认节点连等封顶(轮):点确认后换页动画通常 1~2 秒
MAX_CONFIRM_WAITS: int = 15


class EventOptionEntry:
    """事件选项优先级清单里的一条。

    tier 是档位:'prefer' 优先选 / 'avoid' 不要选;event 是事件名;
    option 是选项的标题行,两边文字原样写(比之前先统一写法)。
    """

    def __init__(self, tier: str, event: str, option: str):
        self.tier: str = tier
        self.event: str = event
        self.option: str = option


class DivUniStrategy:
    """策略函数用的纯数据:十个字段和差分宇宙策略配置一一对应。

    由 ``DivUniStrategyConfig.to_strategy()`` 生成;测试里也可以手搓。
    """

    def __init__(self,
                 event_option_priority: dict[str, list[EventOptionEntry]],
                 shop_type_priority: list[str],
                 level_type_priority: list[str],
                 bless_priority: list[str],
                 curio_priority: list[str],
                 curio_blacklist: list[str],
                 equation_priority: list[str],
                 bless_buy_priority_only: bool,
                 curio_buy_priority_only: bool,
                 equation_buy_priority_only: bool):
        self.event_option_priority: dict[str, list[EventOptionEntry]] = event_option_priority
        self.shop_type_priority: list[str] = shop_type_priority
        self.level_type_priority: list[str] = level_type_priority
        self.bless_priority: list[str] = bless_priority
        self.curio_priority: list[str] = curio_priority
        self.curio_blacklist: list[str] = curio_blacklist
        self.equation_priority: list[str] = equation_priority
        self.bless_buy_priority_only: bool = bless_buy_priority_only
        self.curio_buy_priority_only: bool = curio_buy_priority_only
        self.equation_buy_priority_only: bool = equation_buy_priority_only


def _max_rarity(read: CardRead) -> int:
    """一张卡的分:对上的条目里最高的星级(rarity);没对上或星级是空的记 0。"""
    if read.entries is None:
        return 0
    return max((entry.get('rarity') or 0) for entry in read.entries)


def card_table_name(read: CardRead) -> str | None:
    """一张卡对上的数据表名字(读卡时已拿卡名对过数据表;跨期同名多条时
    同名,取第一条)。没对上数据表(含名字没读出)返回 None。"""
    if read.entries is None:
        return None
    return read.entries[0]['name']


def unknown_priority_names(priority: list[str], table_names: list[str]) -> list[str]:
    """优先级名单里在数据表全部名字里对不上的名字,按名单里的先后
    (给操作单元挑卡时记警告日志用;对不上的条目挑卡时不生效)。"""
    known = set(table_names)
    return [name for name in priority if name not in known]


def _priority_rank(read: CardRead, rank: dict[str, int]) -> int:
    """一张卡在优先级名单里的下标:对上的数据表名字在名单里查下标;
    没对上数据表或不在名单里记 len(rank),排在名单里有的后面。"""
    name = card_table_name(read)
    if name is None:
        return len(rank)
    return rank.get(name, len(rank))


def pick_bless(cards: list[CardRead], strategy: DivUniStrategy | None) -> CardRead:
    """祝福页的挑卡规则:先按「祝福优先级」名单——名单里的按下标先后排
    前面;名单里没有的(含没对上数据表的)排在名单里有的后面,它们之间照
    原规则:星级高的优先,同星级取左起第一张。策略拿不到(None)或名单是
    空的,就是原规则。

    :param cards: 本页读到的各卡(约定非空,slot 从 1 起按从左到右)
    :param strategy: 策略数据;当前策略配置拿不到传 None
    :return: 选中的那张卡
    """
    priority = [] if strategy is None else strategy.bless_priority
    rank: dict[str, int] = {name: idx for idx, name in enumerate(priority)}
    return sorted(cards, key=lambda read: (_priority_rank(read, rank),
                                           -_max_rarity(read), read.slot))[0]


def _has_negative(read: CardRead) -> bool:
    """一张卡对上的条目里有没有负面(任一条目 negative 为真就算)。"""
    if read.entries is None:
        return False
    return any(entry.get('negative') for entry in read.entries)


def _curio_tier(read: CardRead) -> int:
    """奇物卡的归档:0 = 对上且无负面;1 = 没对上(不知道是不是负面);
    2 = 对上且有负面。档小的优先。"""
    if read.entries is None:
        return 1
    return 2 if _has_negative(read) else 0


def pick_curio(cards: list[CardRead], strategy: DivUniStrategy | None) -> CardRead:
    """奇物页的挑卡规则:避开负面(对上且无负面 → 没对上 → 对上且有负面);
    档内先按「奇物优先级」名单——名单里的按下标先后排前面,名单里没有的
    (含没对上数据表的)排后面;再比星级高的优先(星级是空的按 0 星排,
    加权奇物没有星级也按 0 星),还分不出取左起第一张。黑名单里的奇物排
    所有卡的最后(比负面奇物还靠后),组内照原规则(档、星级、位置),不比
    名单。策略拿不到(None)或名单是空的,就是原规则(黑名单同理)。

    :param cards: 本页读到的各卡(约定非空,slot 从 1 起按从左到右)
    :param strategy: 策略数据;当前策略配置拿不到传 None
    :return: 选中的那张卡
    """
    priority = [] if strategy is None else strategy.curio_priority
    blacklist = [] if strategy is None else strategy.curio_blacklist
    rank: dict[str, int] = {name: idx for idx, name in enumerate(priority)}
    blacklist_set = set(blacklist)
    unlisted_rank: int = len(rank)  # 名单外档位值,排在名单里有的后面

    def _sort_key(read: CardRead) -> tuple[int, int, int, int, int]:
        tier = _curio_tier(read)
        name = card_table_name(read)
        if name is not None and name in blacklist_set:
            # 黑名单组内照原规则(档、星级、位置),不比名单下标
            return (1, tier, unlisted_rank, -_max_rarity(read), read.slot)
        return (0, tier, _priority_rank(read, rank),
                -_max_rarity(read), read.slot)

    return sorted(cards, key=_sort_key)[0]


def pick_equation(cards: list[CardRead], strategy: DivUniStrategy | None) -> CardRead:
    """方程页的挑卡规则:先按「方程优先级」名单——名单里的按下标先后排
    前面;名单里没有的(含卡名读不出、没对上数据表的)排在名单里有的后面,
    它们之间取左起第一张(不比星级:实机见过开局一页三星、首领战后第二页
    一星,同页里星级一样)。策略拿不到(None)或名单是空的,取左起第一张。

    :param cards: 本页读到的各卡(约定非空,slot 从 1 起按从左到右)
    :param strategy: 策略数据;当前策略配置拿不到传 None
    :return: 选中的那张卡
    """
    priority = [] if strategy is None else strategy.equation_priority
    rank: dict[str, int] = {name: idx for idx, name in enumerate(priority)}
    return sorted(cards, key=lambda read: (_priority_rank(read, rank),
                                           read.slot))[0]


def pick_station_slot(reads: list[dict], priority: list[str]) -> int | None:
    """选择下一站页按楼层类型优先级挑卡(纯函数)。

    在各卡读数里选「类型在 priority 名单里排得最靠前」的那张,返回它的
    slot(左起第几张,从 1 起);同类型抽到几张,取左起第一张。类型读不出
    的卡(读数里 type 是 None)当不在名单里。名单是空的、没有任何一张卡的
    类型在名单里、一张卡都没有,返回 None,调用方按参数给的序号选。

    :param reads: 本页各卡的卡面读数(read_station_card 返回的那种字典,
        从左到右排)
    :param priority: 楼层类型优先级名单,越靠前越优先
    :return: 选中的卡左起第几张(从 1 起);挑不出返回 None
    """
    if not priority or not reads:
        return None
    rank: dict[str, int] = {name: idx for idx, name in enumerate(priority)}
    best_slot: int | None = None
    best_rank: int | None = None
    for read in reads:
        card_rank = rank.get(read.get('type'))
        if card_rank is None:
            continue
        if best_rank is None or card_rank < best_rank:
            best_rank = card_rank
            best_slot = read['slot']
    return best_slot


@dataclass
class EventOptionRead:
    """事件页读到的一个选项(从画面上读出来是下一批的事,本文件只定义类型)。"""

    slot: int  # 从上往下第几个,从 1 起(本页 options 的序号,读数时现定)
    title: str | None  # 标题行读数;没读到是 None
    selectable: bool | None  # True 能选 / False 灰色不可选 / None 判不出


@dataclass
class EventPageRead:
    """事件页的一页读数。"""

    event_name: str | None  # 左下角的事件名;没读出是 None
    options: list[EventOptionRead]  # 各选项,从上到下


@dataclass
class PlannedOption:
    """``plan_event_options`` 交出的一项:按哪个顺序试哪个选项。"""

    slot: int  # 从上往下第几个选项,从 1 起(输入 EventPageRead.options 的序号,生成计划时快照)
    tier: str | None  # 在优先级清单里的档位:prefer / avoid;没列到或对不上是 None
    try_order: int  # 自动化第几个试它,从 1 起(本次排出的尝试顺序内)


def match_option(event_name: str | None, title: str | None,
                 strategy: DivUniStrategy) -> EventOptionEntry | None:
    """认画面上的一个选项是清单里的哪一条。

    先事件名粗筛(两个方向都要 ≥ ``EVENT_NAME_SIMILARITY``;画面事件名没读出
    就不筛),再比标题行(两个方向都要 ≥ ``OPTION_TITLE_SIMILARITY``);
    过线的里取分数最高的,分数一样取清单里靠前的(prefer 在前,同一名单里
    靠前的先)。一条都没过线返回 None(没列到),不报错。

    :param event_name: 画面左下角的事件名;没读出传 None
    :param title: 画面上的选项标题行
    :param strategy: 策略数据
    :return: 对上的清单条目(带档位);没列到返回 None
    """
    if title is None or not normalize_text(title):
        return None
    best: EventOptionEntry | None = None
    best_score: float = 0.0
    for tier in ('prefer', 'avoid'):
        for entry in strategy.event_option_priority.get(tier, []):
            if event_name is not None and not similar_both_way(
                    entry.event, event_name, EVENT_NAME_SIMILARITY):
                continue
            if not similar_both_way(entry.option, title, OPTION_TITLE_SIMILARITY):
                continue
            score = lcs_ratio(entry.option, title)
            if best is None or score > best_score:
                best = entry
                best_score = score
    return best


def plan_event_options(reads: EventPageRead,
                       strategy: DivUniStrategy) -> list[PlannedOption]:
    """把一页事件选项读数排成尝试顺序。回的永远是输入的一个排列,不会回空。

    排序:①清单里优先选的、能选的,按清单里的先后;②没列到的、能选的,
    画面从上到下;③清单里不要选的、能选的,画面从上到下;④灰色的(不管档位)
    排最后,先按 ①②③ 的档位再按画面从上到下。没读到字、判不出灰亮的当能选。

    :param reads: 一页读数
    :param strategy: 策略数据
    :return: 每个输入选项一项,try_order 从 1 起按尝试先后
    """
    prefer_list = strategy.event_option_priority.get('prefer', [])
    prefer_index: dict[tuple[str, str], int] = {
        (entry.event, entry.option): idx for idx, entry in enumerate(prefer_list)}

    items: list[tuple[EventOptionRead, EventOptionEntry | None, bool]] = []
    for option in reads.options:
        entry = match_option(reads.event_name, option.title, strategy)
        items.append((option, entry, option.selectable is not False))

    def _rank(item: tuple[EventOptionRead, EventOptionEntry | None, bool]
              ) -> tuple[int, int]:
        option, entry, selectable = item
        if entry is None:
            tier_group = 1
        elif entry.tier == 'prefer':
            tier_group = 0
        else:
            tier_group = 2
        # 能选的 prefer 组内按清单先后,其余组内按画面从上到下;
        # 灰色的整体排最后(组号 +3),组内一律按画面从上到下,不按清单先后
        if selectable and tier_group == 0:
            inner = prefer_index[(entry.event, entry.option)]
        else:
            inner = option.slot
        return (tier_group + (0 if selectable else 3), inner)

    items.sort(key=_rank)
    return [PlannedOption(
        slot=option.slot,
        tier=None if entry is None else entry.tier,
        try_order=try_order)
        for try_order, (option, entry, _selectable) in enumerate(items, start=1)]
