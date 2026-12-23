"""定过渡阵容:查攻略帖的记录里有什么、数候选的帖数、出读作者说明用的材料。
做法见本 skill 的 `references/定过渡阵容的流程.md`。

两种用法(项目根):
  开工以前,查记录里有什么,写一份短报告:
    uv run python -I skills/sr-od-dev-currency-war/scripts/plaza_opening_scan.py --check-records --report .debug/temp/某个文件.txt
  第二步,数帖、出骨架、出作者说明:
    uv run python -I skills/sr-od-dev-currency-war/scripts/plaza_opening_scan.py --scan --config <赛季文件夹>/过渡阵容/候选.yaml --out <赛季文件夹>/过渡阵容
  同上,另外出指定的两个候选同场的帖(--pair 可以写几次):
    uv run python -I skills/sr-od-dev-currency-war/scripts/plaza_opening_scan.py --scan --config <同上> --out <同上> --pair <候选甲> <候选乙>
  同上,作者说明写全文,不截句(材料里的节选不够判断这一帖靠谁打的时候用):
    uv run python -I skills/sr-od-dev-currency-war/scripts/plaza_opening_scan.py --scan --config <同上> --out <同上> --full

每次 --scan 以前,先把输出文件夹里上一轮的骨架.txt 和 作者说明-*.md 挪进它的 _旧材料/<时间>/,不删。

只数开局和中期的名单里既没有打伤害标记、也没有装备的情形(位面 1 靠谁打,只能从作者说明里读)。
哪个赛季查出来开局、中期带着标记或装备,要先给这个脚本加按标记数帖的做法。

候选.yaml 的字段。角色、费用、羁绊每个赛季都会换,所以写进配置,脚本不认名字:
  max_cost        候选角色的费用上限(含)
  output_tag      官方分类里算输出的标签;候选从这个费用以内、分类带这个标签的角色里取
  control_traits  对照羁绊(开局最常一起激活、自己不打伤害的那一类),每个在骨架里单列一列
  exclude         读出来只是配角的候选,不再数
  groups          按羁绊算一个候选的,每个三项: name(候选名) / min_count(开局名单里至少几个人才算它在场) / members(成员)

只读攻略帖的原始记录和角色注册表,不改任何数据文件。
"""
import argparse
import pathlib
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime

import yaml

# 带 -I 运行时脚本所在的文件夹不在模块搜索路径上,读原始记录的函数又在同文件夹的 gen_plaza_read_files.py 里,这里补上。
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import gen_plaza_read_files as rf  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'src'))  # 供 import 现役角色注册表(service)

from sr_od.services.currency_war.currency_war_service import (  # noqa: E402
    CurrencyWarService,
)

_CW = CurrencyWarService()

# 「单独的帖」(开局名单里只有它一个候选)最多出多少篇;超出的按攻略 id 排序后等距抽。
SAMPLE_MAX = 45
# 「同场的帖」只出和它同场最多的那个候选,同场够这么多篇才出。
PAIR_MIN = 15
# 「同场的帖」最多出多少篇。
PAIR_MAX = 25
# 作者说明的句子里带这些词的,算提到开局。
OPENING_WORDS = ('开局', '前期', '过渡', '过度', '打工', '起手', '前中期', '第一位面', '前面')
# 一句超过这个字数,只留提到开局的那个词前后的一截。
LONG_SENTENCE = 120
# 截的时候,那个词前面留多少字;后面留到 LONG_SENTENCE 为止。
NEAR_BEFORE = 50
# 每篇的作者说明最多留几句。
SENTENCE_MAX = 3
SENTENCE_SPLIT = re.compile(r'[。！？；;\n]')
# 骨架里每个候选只列前几名:同场最多的候选、最常见的开局名单、最常激活的羁绊、终局被标打伤害的角色。
TOP_PARTNERS = 3
TOP_LINEUPS = 6
TOP_TRAITS = 8
TOP_CARRY = 5
# 角色条目上放装备的两个字段:优选、次选。
GEAR_FIELDS = ('first_equipments', 'second_equipments')
# 材料里标题最多留多少字。
TITLE_MAX = 60
# 上一轮出的骨架和材料挪进输出文件夹下的这个子文件夹,后面接时间。
OLD_DIR = '_旧材料'
# 材料每行开头的说明:只截句的那一种,和写全文的那一种。
LINE_NOTE = (
    '每行:攻略 id 前 8 位 | 候选开局几星(按羁绊算的候选不写) | 开局名单 | '
    '激活的羁绊(后面是这一帖里这个羁绊有几个人) | 标题(最多 60 字) | '
    '作者说明里提到开局的句子(是节选:最多 3 句,一句太长只留一截;一句都没提写「没提开局」) | '
    '终局被标打伤害的角色(最多 5 个)'
)
LINE_NOTE_FULL = (
    '每行:攻略 id 前 8 位 | 候选开局几星(按羁绊算的候选不写) | 开局名单 | '
    '激活的羁绊(后面是这一帖里这个羁绊有几个人) | 标题(最多 60 字) | 作者说明全文 | '
    '终局被标打伤害的角色(最多 5 个)'
)


@dataclass(frozen=True)
class Group:
    """按羁绊算的一个候选:几个同羁绊的角色一起才打得动,单看哪一个都不算。"""

    name: str                 # 候选名
    min_count: int            # 一帖的开局名单里有几个成员,才算这个候选在这一帖的位面 1(执行期逐帖现读)
    members: frozenset[str]   # 成员的名字,和开局名单比的就是名字


@dataclass(frozen=True)
class ScanConfig:
    """候选.yaml 读出来的配置。"""

    max_cost: int                     # 候选角色的费用上限(含)
    output_tag: str                   # 官方分类里算输出的标签
    control_traits: tuple[str, ...]   # 对照羁绊,每个在骨架里单列一列
    exclude: frozenset[str]           # 拿掉的候选
    groups: tuple[Group, ...]         # 按羁绊算的候选


def load_config(path: pathlib.Path) -> ScanConfig:
    """读候选.yaml;必填的字段缺了,抛 KeyError,字段名就是缺的那一个。"""
    data = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    groups = tuple(
        Group(
            name=str(item['name']),
            min_count=int(item['min_count']),
            members=frozenset(str(name) for name in item['members']),
        )
        for item in data.get('groups') or ()
    )
    return ScanConfig(
        max_cost=int(data['max_cost']),
        output_tag=str(data['output_tag']),
        control_traits=tuple(str(name) for name in data.get('control_traits') or ()),
        exclude=frozenset(str(name) for name in data.get('exclude') or ()),
        groups=groups,
    )


def char_candidates(config: ScanConfig) -> list[str]:
    """单角色候选的名字,按名字排。

    取费用在上限以内、分类带输出标签、玩家在商店里买得到(不隐藏、不是专家顾问)的角色。
    同名多档的按名字只算一个。按羁绊算一组的成员不单算(已经跟着那一组数了),拿掉的也不算。
    """
    grouped: set[str] = set()
    for group in config.groups:
        grouped |= group.members
    found = {
        character.name
        for character in _CW.characters
        if character.cost <= config.max_cost
        and config.output_tag in character.category_tags
        and not character.is_hide
        and not character.is_expert
    }
    return sorted(found - grouped - config.exclude)


def activated_traits(early: dict) -> dict[str, int]:
    """开局名单里已经激活的羁绊(2 人以上),返回羁绊名到人数。"""
    result: dict[str, int] = {}
    for trait in early.get('traits') or []:
        layers = [layer.get('layer', 0) for layer in trait.get('layers') or [] if layer.get('is_activated')]
        count = int(trait.get('current_role_count') or 0)
        if layers and count >= 2:
            result[str(trait.get('trait_name') or '')] = count
    return result


def units_in(roster: set[str], char_units: frozenset[str], groups: tuple[Group, ...]) -> set[str]:
    """这一帖的开局名单里有哪几个候选。"""
    found = set(char_units) & roster
    for group in groups:
        if len(roster & group.members) >= group.min_count:
            found.add(group.name)
    return found


def opening_sentences(description: str) -> str:
    """作者说明里提到开局的句子,最多几句;一句太长就只留关键词附近。一句都没有写「没提开局」。"""
    picked: list[str] = []
    for sentence in SENTENCE_SPLIT.split(description):
        sentence = sentence.strip()
        if not sentence:
            continue
        positions = [sentence.find(word) for word in OPENING_WORDS if word in sentence]
        if not positions:
            continue
        if len(sentence) > LONG_SENTENCE:
            start = max(0, min(positions) - NEAR_BEFORE)
            sentence = sentence[start:start + LONG_SENTENCE]
        picked.append(sentence)
        if len(picked) == SENTENCE_MAX:
            break
    return ' / '.join(picked) if picked else '没提开局'


def evenly(items: list[str], limit: int) -> list[str]:
    """按顺序等距抽 limit 条;不够 limit 条就全要。"""
    if len(items) <= limit:
        return items
    step = len(items) / limit
    return [items[int(index * step)] for index in range(limit)]


def material_line(
    record: dict,
    roster: set[str],
    traits: dict[str, int],
    star_of: dict[str, int],
    units: set[str],
    char_units: frozenset[str],
    final_carries: list[str],
    full: bool,
) -> str:
    """一篇帖在材料里的一行。开局几星只写单角色候选的;按羁绊算的候选有几个人,不写。

    full=False 时作者说明只留提到开局的句子;full=True 时写全文(换行并成空格)。
    标题里的竖线换成全角的:材料按半角竖线分栏,标题自带竖线会让这一行看着多出一栏。
    """
    stars = '、'.join(f'{name} {star_of[name]}星' for name in sorted(units & char_units)) or '-'
    traits_text = '、'.join(f'{name} {count}' for name, count in sorted(traits.items(), key=lambda pair: -pair[1]))
    description = str(record.get('description') or '').replace('\r', '')
    author = ' '.join(description.split()) if full else opening_sentences(description)
    title = str(record.get('title') or '').replace('|', '｜')[:TITLE_MAX]
    return (
        f'{str(record.get("id", ""))[:8]} | 开局几星: {stars} | 开局: {"、".join(sorted(roster))} | '
        f'激活: {traits_text or "无"} | {title} | 作者: {author or "没写"} | '
        f'终局打伤害: {"、".join(final_carries[:TOP_CARRY]) or "无"}'
    )


def check_records(records: dict[str, dict]) -> list[str]:
    """开工以前查记录:三个阶段各有多少帖带着打伤害的标记(角色条目上带的、单独一份打伤害名单里带的)、多少角色带着装备,作者说明有多少篇。"""
    stage_stat: dict[str, Counter[str]] = {name: Counter() for name in rf.STAGES}
    described = 0
    described_chars = 0
    titled = 0
    for record in records.values():
        title = str(record.get('title') or '')
        description = str(record.get('description') or '')
        titled += bool(title.strip())
        described += bool(description.strip())
        described_chars += len(description)
        for stage_name in rf.STAGES:
            stage = rf.record_stage(record, stage_name)
            roles = rf.record_roles(stage)
            item = stage_stat[stage_name]
            item['posts'] += bool(roles)
            item['list_marked'] += bool(stage.get('carry_list'))
            for role in roles:
                item['entries'] += 1
                item['role_marked'] += bool(role.get('is_carry'))
                item['geared'] += any(role.get(field) for field in GEAR_FIELDS)

    lines = [
        f'玩家攻略帖 {len(records)} 篇。有标题的 {titled} 篇;有作者说明的 {described} 篇,'
        f'平均每篇 {described_chars / (described or 1):.0f} 字。',
        '作者说明和标题在攻略的原始记录里:说明是 description 字段,标题是 title 字段。',
        '阶段 | 有名单的帖 | 角色条目 | 条目上带打伤害标记的 | 打伤害名单里有字的帖 | 条目上带装备的',
    ]
    for stage_name in rf.STAGES:
        item = stage_stat[stage_name]
        lines.append(
            f'{rf.STAGE_CN[stage_name]} | {item["posts"]} | {item["entries"]} | {item["role_marked"]} | '
            f'{item["list_marked"]} | {item["geared"]}'
        )
    opening = stage_stat['Early']
    middle = stage_stat['Middle']
    if not (opening['role_marked'] + opening['list_marked'] + opening['geared']
            + middle['role_marked'] + middle['list_marked'] + middle['geared']):
        lines.append('开局和中期的名单里既没有打伤害的标记,也没有装备:位面 1 靠谁打,只能从作者说明里读。')
    return lines


def move_old_material(out_dir: pathlib.Path) -> int:
    """把输出文件夹里上一轮出的骨架和作者说明挪进 _旧材料/<时间>/,免得新旧两轮的材料混在一起。不删。返回挪了几个文件。"""
    olds = [path for path in (out_dir / '骨架.txt', *out_dir.glob('作者说明-*.md')) if path.exists()]
    if not olds:
        return 0
    target = out_dir / OLD_DIR / datetime.now().strftime('%Y%m%d-%H%M%S')
    target.mkdir(parents=True, exist_ok=True)
    for path in olds:
        path.replace(target / path.name)
    return len(olds)


def scan(
    records: dict[str, dict],
    config: ScanConfig,
    out_dir: pathlib.Path,
    extra_pairs: list[tuple[str, str]] = (),
    full: bool = False,
) -> list[str]:
    """第二步:数每个候选的四个数,写骨架和作者说明。返回骨架的每一行。

    extra_pairs:除「同场最多的一对」以外,另外要出材料的几对候选(每对两个候选名,顺序不限)。
    full:作者说明写全文;默认只留提到开局的句子。
    """
    char_list = char_candidates(config)
    char_units = frozenset(char_list)
    group_names = [group.name for group in config.groups]
    stat: dict[str, Counter[str]] = defaultdict(Counter)
    partner: dict[str, Counter[str]] = defaultdict(Counter)
    alone_lines: dict[str, list[str]] = defaultdict(list)
    pair_lines: dict[tuple[str, str], list[str]] = defaultdict(list)
    rosters: dict[str, Counter[str]] = defaultdict(Counter)
    trait_posts: dict[str, Counter[str]] = defaultdict(Counter)
    final_carry: dict[str, Counter[str]] = defaultdict(Counter)
    with_early = 0
    for record_id in sorted(records):
        record = records[record_id]
        early = rf.record_stage(record, 'Early')
        roles = rf.record_roles(early)
        if not roles:
            continue
        with_early += 1
        roster = {rf.canon(str(role.get('name') or '')) for role in roles}
        star_of = {rf.canon(str(role.get('name') or '')): int(role.get('star') or 0) for role in roles}
        traits = activated_traits(early)
        units = units_in(roster, char_units, config.groups)
        final_carries = sorted({
            rf.canon(str(role.get('name') or '')) for role in rf.record_roles(rf.record_stage(record, 'Final')) if role.get('is_carry')
        })
        for unit in units:
            item = stat[unit]
            item['n'] += 1
            for trait in config.control_traits:
                item[f'control={trait}'] += trait in traits
            others = units - {unit}
            if others:
                item['other'] += 1
                partner[unit].update(others)
            else:
                item['alone'] += 1
            if unit in char_units:
                item['star_sum'] += star_of.get(unit, 0)
            rosters[unit]['、'.join(sorted(roster))] += 1
            trait_posts[unit].update(traits.keys())
            final_carry[unit].update(final_carries)
        line = material_line(record, roster, traits, star_of, units, char_units, final_carries, full)
        if len(units) == 1:
            alone_lines[next(iter(units))].append(line)
        ordered_units = sorted(units)
        for index, unit in enumerate(ordered_units):
            for other in ordered_units[index + 1:]:
                pair_lines[(unit, other)].append(line)

    # 骨架表按「只有它一个候选」的帖数从多到少排。
    order = sorted(char_list + group_names, key=lambda unit: (-stat[unit]['alone'], unit))
    control_heads = ''.join(f' 其中也激活{trait} |' for trait in config.control_traits)
    skeleton = [
        f'有开局名单的 {with_early} 篇。单角色候选 {len(char_list)} 个,按羁绊算的 {len(group_names)} 个;对照羁绊: '
        f'{"、".join(config.control_traits) or "没写"}',
        f'同场的帖只出和它同场最多的那个候选,同场够 {PAIR_MIN} 篇才出;单独的帖和同场的帖,分别最多出 {SAMPLE_MAX} 篇、{PAIR_MAX} 篇。',
        '',
        f'候选 | 有它的帖 |{control_heads} 其中还有别的候选 | 只有它一个候选 | 同场最多的三个候选(后面是同场的帖数) | 开局几星(平均)',
    ]
    for unit in order:
        item = stat[unit]
        controls = ''.join(f' | {item[f"control={trait}"]}' for trait in config.control_traits)
        partners_text = '、'.join(f'{name} {count}' for name, count in partner[unit].most_common(TOP_PARTNERS)) or '-'
        star_text = f'{item["star_sum"] / (item["n"] or 1):.2f}' if unit in char_units else '-'
        skeleton.append(
            f'{unit} | {item["n"]}{controls} | {item["other"]} | {item["alone"]} | {partners_text} | {star_text}'
        )
    skeleton.append('')
    for unit in order:
        item = stat[unit]
        skeleton.append(f'== {unit}:有它 {item["n"]} 篇,只有它一个候选 {item["alone"]} 篇')
        skeleton.append('  常见开局名单: ' + '；'.join(f'{lineup} {count}' for lineup, count in rosters[unit].most_common(TOP_LINEUPS)))
        skeleton.append('  激活的羁绊: ' + '、'.join(f'{name} {count}' for name, count in trait_posts[unit].most_common(TOP_TRAITS)))
        skeleton.append('  终局被标打伤害: ' + '、'.join(f'{name} {count}' for name, count in final_carry[unit].most_common(TOP_CARRY)))

    moved = move_old_material(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_lines(out_dir / '骨架.txt', skeleton)
    # 同场的一对只出一份材料;开局名单里没出现过的候选,不出材料。
    pair_done: set[tuple[str, str]] = set()
    for unit in order:
        if not stat[unit]['n']:
            continue
        write_material(out_dir, f'单独-{unit}', f'{unit}:开局名单里只有它一个候选的帖', alone_lines[unit], SAMPLE_MAX, full)
        top_partner = partner[unit].most_common(1)
        if not top_partner or top_partner[0][1] < PAIR_MIN:
            continue
        pair = tuple(sorted((unit, top_partner[0][0])))
        if pair not in pair_done:
            pair_done.add(pair)
            write_pair_material(out_dir, pair, pair_lines[pair], full)
    # 指定要读的几对:读的人想看同场不是最多的那一对时用。
    for first, second in extra_pairs:
        pair = tuple(sorted((first, second)))
        if pair not in pair_done:
            write_pair_material(out_dir, pair, pair_lines.get(pair, []), full)
    print(f'上一轮的骨架和材料挪走了 {moved} 个' if moved else '没有上一轮的骨架和材料')
    return skeleton


def write_pair_material(out_dir: pathlib.Path, pair: tuple[str, str], lines: list[str], full: bool) -> None:
    """一对候选同场的帖,写一份材料。"""
    write_material(out_dir, f'同场-{pair[0]}和{pair[1]}', f'开局名单里同时有「{pair[0]}」和「{pair[1]}」的帖', lines, PAIR_MAX, full)


def write_material(out_dir: pathlib.Path, name: str, title: str, lines: list[str], limit: int, full: bool) -> None:
    """一份作者说明材料:不到 limit 篇全出,多的按攻略 id 排序后等距抽(行已经按攻略 id 排好)。"""
    sampled = evenly(lines, limit)
    body = [f'# {title}(共 {len(lines)} 篇,这里 {len(sampled)} 篇,按攻略 id 排序后等距抽)', '', LINE_NOTE_FULL if full else LINE_NOTE, '']
    body.extend(f'- {line}' for line in sampled)
    write_lines(out_dir / f'作者说明-{name}.md', body)


def write_lines(path: pathlib.Path, lines: list[str]) -> None:
    """按 LF 写文件。"""
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='定过渡阵容:查记录里有什么、数候选的帖数、出作者说明')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check-records', action='store_true', help='开工以前用:查记录里有什么,写一份短报告')
    mode.add_argument('--scan', action='store_true', help='第二步:数帖、出骨架、出作者说明')
    parser.add_argument('--report', type=pathlib.Path, help='--check-records 的输出文件')
    parser.add_argument('--config', type=pathlib.Path, help='候选.yaml')
    parser.add_argument('--out', type=pathlib.Path, help='--scan 的输出文件夹')
    parser.add_argument(
        '--pair', nargs=2, action='append', default=[], metavar=('候选甲', '候选乙'),
        help='--scan 可选,可以写几次:另外出这两个候选同场的帖(默认只出同场最多的一对)',
    )
    parser.add_argument('--full', action='store_true', help='--scan 可选:材料里作者说明写全文,不截句')
    args = parser.parse_args(argv)

    records = rf.player_records()
    if args.check_records:
        if args.report is None:
            parser.error('--check-records 要配 --report')
        write_lines(args.report, check_records(records))
        print(f'写了 {args.report}')
        return 0
    if args.config is None or args.out is None:
        parser.error('--scan 要配 --config 和 --out')
    try:
        config = load_config(args.config)
    except KeyError as error:
        print(f'{args.config} 缺字段: {error.args[0]}')
        return 2
    skeleton = scan(
        records, config, args.out, [(first, second) for first, second in args.pair], full=args.full,
    )
    print(f'写了 {args.out}:骨架 {len(skeleton)} 行')
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
