"""货币战争 · 从攻略广场的原始记录生成逐帖摘要(给聚类和细读用,版本更新、重新拉取以后重跑)。

逐帖摘要(`.debug/game_data/currency_war/plaza/reading_notes_v47/R<n>-digest.txt`)原来是一批批读帖整理出来的
(R1 到 R17)。整理的内容都在官方接口的原始记录里:三份名单和星级、打伤害标记、羁绊的人数和档位、终局装备、
投资策略、投资环境(门户)、作者说明、使用数、节奏标签、合成首选、基础件。这个脚本照原始记录生成,
格式和 R1 到 R17 一样,`gen_plaza_read_files.py` 的 `parse_digest` 能读。

已有的帖不动:细读文件头部记着「在逐帖摘要里:第几批第几帖」,重写旧批次会让这些引用失效。
只有原始记录里有、逐帖摘要里没有的帖,才写进新批次。

同一个攻略 id 在榜单文件里有几条记录(两个榜单重复收了,或者作者改过以后两个版本都在),取最后编辑时间最新的那条。

用法(项目根):
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_digest.py --compare 报告.txt   # 原始记录和已有的逐帖摘要逐帖对一遍,不写新批次
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_digest.py                    # 把新帖写进新批次的逐帖摘要
"""
import argparse
import pathlib
import sys

# 带 -I 运行时脚本所在的文件夹不在模块搜索路径上,这里补上。
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import gen_plaza_read_files as rf  # noqa: E402

VERSION = rf.CURRENT_VERSION
NONE = '-'
STRUCT_PREFIXES = ('Early: ', 'Middle: ', 'Final: ', '  羁绊: ', 'Final装备: ')


def latest_records(version: str) -> dict[str, dict]:
    """榜单文件里这个版本的全部攻略,攻略 id 前 8 位 → 最后编辑时间最新的那条记录。实现在 gen_plaza_read_files.py。"""
    return rf.latest_records(version)


def roster_line(stage: dict) -> str:
    """「瓦尔特(r1★2,后) / 花火(r2★2,前)」:先前排一栏,再后排一栏,各按记录里的顺序。只能站前台的写「前」,其余写「后」。"""
    tokens: list[str] = []
    for role in rf.record_roles(stage):
        mark = '【C】' if role['is_carry'] else ''
        side = '前' if role['front_back_type'] == 'Front' else '后'
        tokens.append(f"{role['name']}(r{role['rarity']}★{role['star']}{mark},{side})")
    return ' / '.join(tokens) or NONE


def render(record: dict, index: int) -> list[str]:
    """一帖的逐帖摘要,标题行在内。名单以前的那几行、羁绊行、终局装备行和细读文件开头的材料是同一套读法。"""
    detail = record.get('tourn_detail') or {}
    stages = {str(stage.get('stage', '')): stage for stage in detail.get('role_stages') or []}
    out = [f"=== {index}. {record.get('title', '')} ({str(record.get('id', ''))[:8]})"]
    out.extend(rf.digest_lines(record))
    for stage in rf.STAGES:
        line = roster_line(stages.get(stage) or {})
        if line == NONE:
            out.append(f'{stage}: {NONE}')
            continue
        out.append(f'{stage}: {line}')
        out.append('  羁绊: ' + rf.trait_line(stages[stage]))
    out.append('Final装备: ' + rf.gear_line(stages.get('Final') or {}))
    return out


def without_traits(lines: list[str]) -> list[str]:
    return [text for text in lines if not text.startswith('羁绊')]


def struct_lines(lines: list[str]) -> list[str]:
    """对拍只比结构性的行:三份名单、羁绊、终局装备。名单为空的阶段,旧摘要在「Middle: -」后面还写了一行空的羁绊,跳过。
    使用数会变,标签那一行是整理的人写的,都不比。"""
    kept: list[str] = []
    for line in lines:
        text = line.strip()
        if text == '羁绊:':
            continue
        if line.startswith(STRUCT_PREFIXES):
            kept.append(text)
    return kept


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='从攻略广场的原始记录生成逐帖摘要')
    parser.add_argument('--compare', type=pathlib.Path, help='不写新批次,把原始记录和已有的逐帖摘要逐帖对一遍,报告写到这个文件')
    parser.add_argument('--version', default=VERSION, help='只管这个游戏版本的攻略')
    args = parser.parse_args(argv)

    records = latest_records(args.version)
    index = rf.load_digest_index()
    known = set(index)
    fresh = sorted((record for guide_id, record in records.items() if guide_id not in known),
                   key=lambda record: int(record.get('created_at') or 0))

    report = [f'原始记录里版本 {args.version} 的攻略 {len(records)} 帖;已有的逐帖摘要 {len(index)} 帖;'
              f'逐帖摘要里有、原始记录里没有的 {len(known - set(records))} 帖;原始记录里有、逐帖摘要里没有的 {len(fresh)} 帖。']
    same = 0
    diffs: list[str] = []
    trait_diffs: list[str] = []
    for guide_id in sorted(known & set(records)):
        mine = struct_lines(render(records[guide_id], 0))
        theirs = struct_lines(index[guide_id][0].lines)
        if mine == theirs:
            same += 1
            continue
        pairs = [(a, b) for a, b in zip(mine, theirs, strict=False) if a != b]
        shown = f'{guide_id}: ' + ' | '.join(f'生成:[{a}] 已有:[{b}]' for a, b in pairs)[:300]
        # 名单和装备一样、只是羁绊行不一样的,单独数:羁绊的人数和档位旧摘要是读帖的人写的,容易写错。
        (trait_diffs if without_traits(mine) == without_traits(theirs) else diffs).append(shown)
    report.append(f'两边都有的 {len(known & set(records))} 帖里,完全一样的是 {same} 帖;'
                  f'只有羁绊行不一样的是 {len(trait_diffs)} 帖;名单或装备不一样的是 {len(diffs)} 帖。')
    report.append('## 名单或装备不一样')
    report.extend(diffs)
    report.append('## 只有羁绊行不一样(只列前 30 条)')
    report.extend(trait_diffs[:30])
    print(report[0])
    print(report[1])

    if args.compare is not None:
        args.compare.parent.mkdir(parents=True, exist_ok=True)
        args.compare.write_text('\n'.join(report) + '\n', encoding='utf-8', newline=rf.LF)
        print(f'对拍报告写进了 {args.compare}')
        return 0
    if fresh:
        batch = max(int(path.name.split('-')[0][1:]) for path in rf.DIGEST_DIR.glob('R*-digest.txt')) + 1
        target = rf.DIGEST_DIR / f'R{batch}-digest.txt'
        lines: list[str] = []
        for number, record in enumerate(fresh, start=1):
            lines.extend(render(record, number))
            lines.append('')
        rf.DIGEST_DIR.mkdir(parents=True, exist_ok=True)
        target.write_text('\n'.join(lines), encoding='utf-8', newline=rf.LF)
        print(f'新帖 {len(fresh)} 帖的逐帖摘要写进了 {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
