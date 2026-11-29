"""按最后当核心机制的角色聚类攻略帖,给写阵容攻略的第一步(聚类)用。

规矩见本 skill 的 `references/写阵容攻略的流程.md` 第 2 节:
逐帖摘要的终局名单里,这篇阵容里当核心机制的角色带着打伤害的标记(【C】)的帖,都算候选。

只做第一步(按当核心机制的角色挑候选)和分组统计。「同一个核心机制、围绕的羁绊不同就是不同的打法」
这一步要看名单和标题再定,脚本按「角色 × 主要羁绊」粗分,少数要归并的例外写在 GUIDE_MERGE 里。
分篇清单里每种打法的帖 id 排好了读的先后(最多 rf.CANDIDATE_MAX 帖候选,排法见 gen_plaza_read_files.py 的 candidate_order)。

材料是逐帖摘要:.debug/game_data/currency_war/plaza/reading_notes_v47/R<n>-digest.txt,怎么读见 gen_plaza_read_files.py。
挑出来的帖用 gen_plaza_read_files.py 生成细读文件。

用法(项目根):
  uv run python skills/sr-od-dev-currency-war/scripts/plaza_cluster_carry.py --carry 景元 --report .debug/temp/某个文件.txt   # 某个当核心机制的角色的全部候选帖
  uv run python skills/sr-od-dev-currency-war/scripts/plaza_cluster_carry.py --carries --report .debug/temp/某个文件.txt      # 每个角色带【C】出现在多少帖
  uv run python skills/sr-od-dev-currency-war/scripts/plaza_cluster_carry.py --styles --report .debug/temp/某个文件.txt       # 按「角色 × 主要羁绊」粗分,标出够门槛的
  uv run python skills/sr-od-dev-currency-war/scripts/plaza_cluster_carry.py --guide-list --report 某个文件夹/分篇清单.md     # 照粗分出分篇清单
"""
import argparse
import math
import pathlib
import re
import sys
from collections import Counter

# 带 -I 运行时脚本所在的文件夹不在模块搜索路径上,读逐帖摘要的函数又在同文件夹的 gen_plaza_read_files.py 里,这里补上。
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import gen_plaza_read_files as rf  # noqa: E402

FINAL = 'Final'
# 终局羁绊里人数达到这个数的,才算这一帖「围绕」的羁绊,拿来做分组的钥匙。
AROUND_COUNT = 3
# 报告里每帖作者说明只留前几个字,够认出是哪一帖就行。
DESC_CHARS = 60
# 一个阵容的帖数占到全部玩家攻略帖的这个百分比以上,才纳入要写的范围;过渡阵容的直通线不受这条限制(用户 2026-11-26 上午定)。
SHARE_MIN_PERCENT = 3
# 「相近」的羁绊算同一种打法。键是(角色, 主要羁绊),值是归并后的打法名。
# 银狼LV.999 的欢愉和幻月游戏总是同时出场(【6欢愉3幻月游戏】和【5幻月游戏5欢愉】是同一套),算一种。
GUIDE_MERGE: dict[tuple[str, str], str] = {
    ('银狼LV.999', '欢愉'): '欢愉加幻月游戏',
    ('银狼LV.999', '幻月游戏'): '欢愉加幻月游戏',
}
# 标题或作者说明里带这个词的帖,分篇清单先不算进帖数(用户 2026-11-26 定「娱乐玩法不要」)。这只是按字面初筛。
FUN_WORD = '娱乐'
# 分篇清单第二部分只列这么多帖以上的打法。
LIST_MIN = 20


def player_records() -> dict[str, dict]:
    """原始记录里这个版本、玩家发的帖,攻略 id 前 8 位 → 记录。官方演示帖不算(用户 2026-11-26 定)。
    实现在 gen_plaza_read_files.py,那边运行时数、数一次留着用。"""
    return rf.player_records()


def share_denominator() -> int:
    """占比的分母:玩家发的攻略帖数。"""
    return len(player_records())


def carries(entry: rf.DigestEntry) -> list[str]:
    """终局名单里带着打伤害标记(【C】)的角色,名字去过点。"""
    return [rf.plain(rf.token_parts(token)[0])
            for token in rf.digest_tokens(entry.rosters.get(FINAL, ''))
            if '【C】' in token]


def final_traits(entry: rf.DigestEntry) -> list[tuple[str, int, int]]:
    """终局羁绊,每个是(名字, 人数, 档),按人数从多到少。「连击x4@4档; 召唤x4@4档」→ [('连击', 4, 4), ('召唤', 4, 4)]。"""
    result: list[tuple[str, int, int]] = []
    for part in entry.traits.get(FINAL, '').split(';'):
        head, _, tail = part.strip().partition('@')
        name, _, count = head.strip().rpartition('x')
        if not name.strip() or not count.strip().isdigit():
            continue
        level = tail.strip().removesuffix('档')
        result.append((name.strip(), int(count), int(level) if level.isdigit() else 0))
    return sorted(result, key=lambda item: (-item[1], item[0]))


def around_key(entry: rf.DigestEntry) -> str:
    """这一帖围绕的羁绊组合:人数达到 AROUND_COUNT 的羁绊,名字加人数。「连击4+召唤4」。一个也没有写「(无)」。"""
    parts = [f'{name}{count}' for name, count, _ in final_traits(entry) if count >= AROUND_COUNT]
    return '+'.join(parts) if parts else '(无)'


def title_tag(entry: rf.DigestEntry) -> str:
    """标题里第一个【】里的内容;没有写「(无)」。"""
    start = entry.title.find('【')
    end = entry.title.find('】')
    return entry.title[start + 1:end] if 0 <= start < end else '(无)'


def description(entry: rf.DigestEntry) -> str:
    """「描述: 」那一行的前 DESC_CHARS 个字,去掉开头空行。"""
    for line in entry.lines:
        if line.startswith('描述:'):
            text = line[len('描述:'):].strip()
            return text[:DESC_CHARS]
    return ''


def unique_entries() -> list[rf.DigestEntry]:
    """每个攻略 id 取逐帖摘要里第一次出现的那一条(同一帖在两批里重复的,只算一次)。"""
    index = rf.load_digest_index()
    return [entries[0] for entries in index.values()]


def render_traits(entry: rf.DigestEntry) -> str:
    return ' '.join(f'{name}{count}({level}档)' for name, count, level in final_traits(entry))


def report_carries(entries: list[rf.DigestEntry]) -> list[str]:
    """每个角色带着【C】出现在多少帖的终局,从多到少。"""
    counter: Counter[str] = Counter()
    for entry in entries:
        for name in set(carries(entry)):
            counter[name] += 1
    out = [f'逐帖摘要一共 {len(entries)} 帖(同一帖重复出现的只算一次)。终局带【C】的角色,出现在多少帖:']
    out.append('  ' + '、'.join(f'{name} {count}' for name, count in counter.most_common()))
    return out


def major_trait(entry: rf.DigestEntry) -> str:
    """主要羁绊,粗分用:标题【】里从左到右第一个凑到 AROUND_COUNT 人的羁绊。
    角色自带的羁绊人少(巡海游侠 1 人、双龙吟 2 人),排在标签第一位也凑不够,自然跳过,不会把各种打法混成一组。
    标题没有这样的标签,取终局名单里凑到 AROUND_COUNT 人的羁绊中档位最高的(并列的用「/」连)。都没有写「(无)」。

    读法二(用户 2026-11-26 上午定):一个角色加一个相近的主要羁绊算一篇,档位不同、第二羁绊不同不算别的打法。
    「相近」要人看,脚本只做这一步粗分;要归并的例外写在 GUIDE_MERGE。"""
    for count, name in re.findall(r'(\d+)\s*([^\d【】]+)', title_tag(entry)):
        if int(count) >= AROUND_COUNT:
            return name.strip()
    traits = [item for item in final_traits(entry) if item[1] >= AROUND_COUNT]
    if not traits:
        return '(无)'
    top = max(level for _, _, level in traits)
    return '/'.join(name for name, _, level in traits if level == top)


MAJOR_NOTE = ('主要羁绊 = 标题【】里第一个凑到 3 人的羁绊;没有这样的标签,取终局名单里凑到 3 人的羁绊中档位最高的。'
              '角色自带的羁绊人少,自动跳过。「相近」的羁绊要人再归并。')


def report_styles(entries: list[rf.DigestEntry]) -> list[str]:
    """按「角色 × 主要羁绊」粗分:每组帖数从多到少,标出占到全部玩家攻略帖 SHARE_MIN_PERCENT 以上的。"""
    groups: dict[tuple[str, str], list[str]] = {}
    for entry in entries:
        for name in set(carries(entry)):
            groups.setdefault((name, major_trait(entry)), []).append(entry.guide_id)
    denominator = share_denominator()
    out = [f'逐帖摘要一共 {len(entries)} 帖,其中玩家发的 {denominator} 帖。按读法二粗分:一个角色加一个主要羁绊算一组,'
           f'占到玩家攻略帖 {denominator} 帖的 {SHARE_MIN_PERCENT}% 以上(至少 {min_posts()} 帖)标「达标」。', MAJOR_NOTE]
    for (name, major), ids_ in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])):
        percent = len(ids_) / denominator * 100
        mark = '达标' if percent >= SHARE_MIN_PERCENT else '不到'
        out.append(f'  {len(ids_)} 帖  {percent:.1f}%  {mark}  {name} × {major}: ' + ' '.join(ids_))
    return out


def min_posts() -> int:
    """占到 SHARE_MIN_PERCENT 至少要几帖。"""
    return math.ceil(share_denominator() * SHARE_MIN_PERCENT / 100)


def is_fun(record: dict) -> bool:
    """标题或作者说明里带「娱乐」二字。"""
    return FUN_WORD in str(record.get('title') or '') or FUN_WORD in str(record.get('description') or '')


def reading_order(records: dict[str, dict], kept: list[str], style: str) -> tuple[list[str], list[str]]:
    """一种打法的帖分成两段:先读的(最多 rf.CANDIDATE_MAX 帖,排法见 rf.candidate_order)和其余不细读的。

    分档用的主羁绊:打法名本身就是羁绊名的(例:连击),按它终局几人分档;归并以后的名字(例:欢愉加幻月游戏)不是羁绊名,按终局上场人数分。"""
    posts = [(guide_id, records[guide_id]) for guide_id in kept]
    known = {name for _, record in posts for name, _, _ in rf.trait_members(record, FINAL)}
    first = [guide_id for guide_id, _ in rf.candidate_order(posts, style if style in known else '')]
    first_set = set(first)
    return first, [guide_id for guide_id in kept if guide_id not in first_set]


def report_guide_list(entries: list[rf.DigestEntry]) -> list[str]:
    """分篇清单:照「角色 × 主要羁绊」分组,不算官方演示帖和标题、说明里带「娱乐」的帖,按剩下的帖数排。
    每种打法的帖 id 先列细读候选(最多 rf.CANDIDATE_MAX 帖,已排好顺序),再列其余不细读的。
    分子分母口径一致(都只算玩家帖),所以踩在门槛上的打法以这里的数为准,不以 --styles 粗分报告的数为准。"""
    records = player_records()
    denominator = share_denominator()
    threshold = min_posts()
    groups: dict[tuple[str, str], list[str]] = {}
    for entry in entries:
        major = major_trait(entry)
        for name in set(carries(entry)):
            groups.setdefault((name, GUIDE_MERGE.get((name, major), major)), []).append(entry.guide_id)
    rows: list[tuple[str, str, list[str], list[str], list[str]]] = []
    for (name, style), ids_ in groups.items():
        official = [guide_id for guide_id in ids_ if guide_id not in records]
        fun = [guide_id for guide_id in ids_ if guide_id in records and is_fun(records[guide_id])]
        kept = [guide_id for guide_id in ids_ if guide_id not in official and guide_id not in fun]
        rows.append((name, style, kept, official, fun))
    rows.sort(key=lambda row: (-len(row[2]), row[0], row[1]))

    out = ['# 分篇清单', '',
           '> 由 `plaza_cluster_carry.py --guide-list` 生成,别手改。攻略数据重新拉取、合并以后重跑。', '',
           '## 口径说明', '',
           f'- 数据:逐帖摘要一共 {len(entries)} 帖,其中玩家发的 {denominator} 帖。'
           f'一种打法至少 {threshold} 帖(占玩家攻略帖的 {SHARE_MIN_PERCENT}%)才纳入要写的范围;过渡阵容的直通线攻略不受这条限制。',
           f'- {MAJOR_NOTE}',
           '- 归并:同一个核心机制,主要羁绊相同算同一种打法;档位不同、第二羁绊不同不算别的打法。'
           '人定的例外:' + ';'.join(f'{role} 的 {major} 归到「{style}」' for (role, major), style in GUIDE_MERGE.items()) + '。',
           f'- 不算进帖数的:官方演示帖;标题或作者说明里带「{FUN_WORD}」二字的帖(只是按字面初筛,算不算娱乐玩法由细读的人再看)。',
           f'- 「帖数」是算进这一种打法的全部帖。帖 id 先列细读候选(最多 {rf.CANDIDATE_MAX} 帖,已排好顺序),竖线后面是不细读的。'
           '排法:按主羁绊终局几人分档,各档按帖数的比例分名额,档里作者说明字数多的在前,各档再按名额的比例交错排。',
           '- 一帖里带打伤害标记的角色不止一个时,每个角色名下各算一次,所以各打法合计会多于帖数。', '']
    for title, picked in ((f'够 {threshold} 帖的打法', [row for row in rows if len(row[2]) >= threshold]),
                          (f'不到 {threshold} 帖的打法(只列 {LIST_MIN} 帖以上的)', [row for row in rows if LIST_MIN <= len(row[2]) < threshold])):
        out.extend([f'## {"第一部分" if title.startswith("够") else "第二部分"}:{title}', '',
                    '| 角色 | 打法 | 帖数 | 没算进去的帖 | 帖 id(先读的在前,已排好顺序) |', '|---|---|---|---|---|'])
        for name, style, kept, official, fun in picked:
            dropped = ' '.join(([f'官方演示 {len(official)} 帖'] if official else []) + ([f'带「{FUN_WORD}」{len(fun)} 帖'] if fun else []))
            first, rest = reading_order(records, kept, style)
            ids_text = ' '.join(first) + (f' ｜其余 {len(rest)} 帖不细读:' + ' '.join(rest) if rest else '')
            out.append(f'| {name} | {style} | {len(kept)} | {dropped} | {ids_text} |')
        out.append('')
    return out


def report_carry(entries: list[rf.DigestEntry], name: str) -> list[str]:
    """某个当核心机制的角色的全部候选帖:按围绕的羁绊分组、按标题标签分组,再逐帖列出来。"""
    wanted = rf.plain(name)
    picked = [entry for entry in entries if wanted in carries(entry)]
    out = [f'当核心机制的角色「{name}」:终局带【C】的帖 {len(picked)} 个(逐帖摘要一共 {len(entries)} 帖)。']

    by_around: dict[str, list[rf.DigestEntry]] = {}
    for entry in picked:
        by_around.setdefault(around_key(entry), []).append(entry)
    out.append(f'按围绕的羁绊分组(终局人数达到 {AROUND_COUNT} 的羁绊算围绕):')
    for key, group in sorted(by_around.items(), key=lambda item: (-len(item[1]), item[0])):
        out.append(f'  {len(group)} 帖  {key}: ' + ' '.join(entry.guide_id for entry in group))

    by_tag: dict[str, list[rf.DigestEntry]] = {}
    for entry in picked:
        by_tag.setdefault(title_tag(entry), []).append(entry)
    out.append('按标题里【】的标签分组:')
    for key, group in sorted(by_tag.items(), key=lambda item: (-len(item[1]), item[0])):
        out.append(f'  {len(group)} 帖  【{key}】: ' + ' '.join(entry.guide_id for entry in group))

    out.append('逐帖(攻略 id | 在逐帖摘要里 | 标题 | 终局【C】 | 终局羁绊 | 作者说明开头):')
    for entry in picked:
        out.append(f'- {entry.guide_id} | 第 {entry.batch} 批第 {entry.index} 帖 | {entry.title} '
                   f'| 【C】{"、".join(carries(entry))} | {render_traits(entry)} | {description(entry)}')
    return out


def main(argv: list[str] | None = None) -> int:
    # 输出重定向到文件时 Windows 默认按 GBK 写,角色名里的「•」写不出去;统一成 UTF-8。
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='按最后当核心机制的角色聚类攻略帖')
    parser.add_argument('--carry', help='当核心机制的角色名字(游戏里的全名,中间的点写「·」或「•」都行)')
    parser.add_argument('--carries', action='store_true', help='列出每个角色带【C】出现在多少帖')
    parser.add_argument('--styles', action='store_true', help='按「角色 × 主要羁绊」粗分,标出够门槛的')
    parser.add_argument('--guide-list', action='store_true', help='照粗分出分篇清单(markdown)')
    parser.add_argument('--report', type=pathlib.Path, required=True, help='报告写到哪个文件')
    args = parser.parse_args(argv)
    if not args.carry and not args.carries and not args.styles and not args.guide_list:
        parser.error('要给 --carry <角色名>、--carries、--styles 或者 --guide-list')
    entries = unique_entries()
    if args.carries:
        lines = report_carries(entries)
    elif args.styles:
        lines = report_styles(entries)
    elif args.guide_list:
        lines = report_guide_list(entries)
    else:
        lines = report_carry(entries, args.carry)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'报告写进了 {args.report}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
