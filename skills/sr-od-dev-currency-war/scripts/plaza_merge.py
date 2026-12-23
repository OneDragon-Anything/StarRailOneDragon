"""货币战争 · 把新拉的攻略榜单文件并进正式数据(重新拉取攻略广场以后跑)。

为什么要并:`gen_plaza_read_files.py` 只读正式目录(`.debug/game_data/currency_war/plaza/`)下的
`lineups_Hot.jsonl` 和 `lineups_HotHard.jsonl`。攻略广场每个榜只给到 1000 篇,换排序(推荐、最新)、
开筛选(适用超频博弈)各自能拿到不同的 1000 篇,要多拿帖就分几次拉,再并进这两个文件。
文件名里的 Hard 是历史叫法,指打开页面「适用超频博弈」开关后拉的那一份,和难度没有关系。

并的规则:
  - 按完整攻略 id 去重。前 8 位是发帖秒数的编码,同一秒发的两篇会相同,不能拿前 8 位当唯一标识。
  - 同一个 id 有新旧两条时,取最后编辑时间(`last_edit`)新的那条。
  - 正式文件里已有帖的位置不变:细读文件的头部按「第几批第几帖」引用逐帖摘要里的位置,挪动会对不上。新帖接在后面。
  - 写入以前先把原文件复制一份到 archive/,文件名带日期和时间。

用法(项目根):
  uv run python skills/sr-od-dev-currency-war/scripts/plaza_merge.py <jsonl 文件或所在目录> [更多...]
不带 Hard 的并进 lineups_Hot.jsonl,带 Hard 的并进 lineups_HotHard.jsonl。来源文件并完留在原地,不删。
"""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]

DATA_DIR = pathlib.Path(".debug/game_data/currency_war/plaza")
ARCHIVE_DIR = DATA_DIR / "archive"
TARGETS = {False: DATA_DIR / "lineups_Hot.jsonl", True: DATA_DIR / "lineups_HotHard.jsonl"}
PATTERN = "lineups_*.jsonl"


def find_sources(items: list[pathlib.Path]) -> list[pathlib.Path]:
    """参数里的文件和目录里所有榜单文件,去掉正式目录里的(别把目标文件并进它自己)和空文件。"""
    found: list[pathlib.Path] = []
    for item in items:
        candidates = [item] if item.is_file() else sorted(item.rglob(PATTERN))
        for path in candidates:
            if path.name.startswith("lineups_") and not path.is_relative_to(DATA_DIR) and path.stat().st_size > 0:
                found.append(path)
    return found


def load(path: pathlib.Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def edited_at(record: dict) -> int:
    return int(record.get("last_edit") or 0)


def merge(existing: list[dict], incoming: list[dict]) -> tuple[list[dict], int, int]:
    """把新拉的记录并进已有的列表。返回(合并后的列表, 新增几条, 换成新版本几条)。"""
    result: list[dict] = list(existing)
    position: dict[str, int] = {str(record.get("id")): index for index, record in enumerate(result)}
    added = replaced = 0
    for record in incoming:
        guide_id = str(record.get("id"))
        index = position.get(guide_id)
        if index is None:
            position[guide_id] = len(result)
            result.append(record)
            added += 1
        elif edited_at(record) > edited_at(result[index]):
            result[index] = record
            replaced += 1
    return result, added, replaced


def write_atomically(path: pathlib.Path, records: list[dict]) -> None:
    """先写同目录下的临时文件再改名,写到一半出错不会留下坏文件。"""
    temp = path.with_suffix(".jsonl.tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    temp.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description="把新拉的攻略榜单文件并进正式数据")
    parser.add_argument("sources", nargs="+", type=pathlib.Path, help="jsonl 文件,或放着这些文件的目录")
    args = parser.parse_args()

    sources = find_sources(args.sources)
    if not sources:
        print("没有找到可以并的榜单文件")
        return

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    everything: dict[str, dict] = {}
    for with_hard, target in TARGETS.items():
        incoming: list[dict] = []
        for source in sources:
            if ("Hard" in source.stem) == with_hard:
                incoming.extend(load(source))
        existing = load(target) if target.exists() else []
        result, added, replaced = merge(existing, incoming)
        print(f"{target.name}: 原来 {len(existing)} 条,这次并进来 {len(incoming)} 条,新增 {added},换成作者改过的新版本 {replaced},现在 {len(result)} 条")
        if added or replaced:
            ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
            backup = ARCHIVE_DIR / f"{target.stem}_{stamp}.jsonl"
            shutil.copy2(target, backup)
            write_atomically(target, result)
            print(f"  原文件备份成 {backup.name}")
        for record in result:
            everything[str(record.get("id"))] = record

    players = [r for r in everything.values() if (r.get("tourn_detail") or {}).get("create_by_env") == "TournLineupEnv_Default"]
    print(f"两个文件合起来去重以后 {len(everything)} 篇,其中玩家发的 {len(players)} 篇")
    print("来源文件留在原地,没有删。")


if __name__ == "__main__":
    main()
