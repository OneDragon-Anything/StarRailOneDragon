"""差分宇宙「选择祝福」「选择奇物」的挑卡规则:按读到的卡(序号、卡名、
数据表原始条目)挑一张,纯函数、无上下文。以后接真策略(按命途、阵容、
优先名单)只改本文件这两个函数的函数体,两个选择 op 的节点图、读卡不动。
"""
from sr_od.application.div_uni.obs.recognizers.div_uni_choose_common import CardRead


def cards_log_text(reads: list[CardRead]) -> str:
    """一行日志摘要:每张卡的序号、卡名(没读出写「没读出」)、对上的星级和
    命途或类别(没对上写「没对上」)。"""
    parts: list[str] = []
    for read in reads:
        name = read.name if read.name else '没读出'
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


def _max_rarity(read: CardRead) -> int:
    """一张卡的分:对上的条目里最高的星级(rarity);没对上或星级是空的记 0。"""
    if read.entries is None:
        return 0
    return max((entry.get('rarity') or 0) for entry in read.entries)


def pick_bless(cards: list[CardRead]) -> CardRead:
    """祝福页的挑卡规则:星级高的优先,同星级取左起第一张。

    :param cards: 本页读到的各卡(约定非空,slot 从 1 起按从左到右)
    :return: 选中的那张卡
    """
    return sorted(cards, key=lambda read: (-_max_rarity(read), read.slot))[0]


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


def pick_curio(cards: list[CardRead]) -> CardRead:
    """奇物页的挑卡规则:避开负面(对上且无负面 → 没对上 → 对上且有负面),
    档内星级高的优先(星级是空的按 0 星排,加权奇物没有星级也按 0 星),
    还分不出取左起第一张。

    :param cards: 本页读到的各卡(约定非空,slot 从 1 起按从左到右)
    :return: 选中的那张卡
    """
    return sorted(cards, key=lambda read: (_curio_tier(read), -_max_rarity(read),
                                           read.slot))[0]
