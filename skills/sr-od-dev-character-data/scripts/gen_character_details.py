"""角色详情抓取结果 → character_details.json 数据文件生成。

输入:.debug/game_data/character/wiki/char_details.json(wiki 抓取)
    + 同目录 _wiki_map.py 内嵌映射(wiki_content_id → 数字 avatarId)
过滤:error(rpg 空旧模板)/前瞻占位(traces<8)跳过并标注。
产出:assets/game_data/character/character_details.json。数组,每项一名角色:
    avatar_id(游戏内部角色数字 id,与 characters.json 的 avatar_id 同源)、
    traces(行迹,只存满级行数值 tableData 末行)、eidolons(星魂,全 6 层)。
    效果描述是官方原文剥标签透传(含【】梯度标记不清洗,展示原样)。
    这里是全量静态定义,不随账号变;账号运行时的星魂/行迹(含解锁与练度状态)走 mys_get_roster_detail。
版本刷新:游戏新版本后重跑官方 wiki 角色详情抓取并重新生成,生成后人工审阅 diff。
项目根目录运行:uv run python skills/sr-od-dev-character-data/scripts/gen_character_details.py
"""
import json
from pathlib import Path

from _wiki_map import (
    WIKI_CHARACTERS,  # noqa: E402  同目录内嵌映射(sys.path[0] = 脚本目录)
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # 仓库根（scripts 上三级）
DETAILS = PROJECT_ROOT / '.debug' / 'game_data' / 'character' / 'wiki' / 'char_details.json'
DATA_FILE = PROJECT_ROOT / 'assets' / 'game_data' / 'character' / 'character_details.json'


def write_data(traces_data: dict[int, list[dict]], eidolons_data: dict[int, list[dict]]) -> None:
    """角色数字编号 → 行迹列表、星魂列表 → 数据文件(按角色数字编号升序)。"""
    items = [
        {
            'avatar_id': avatar_id,
            'traces': [
                {'tag': t['tag'], 'name': t['name'], 'max_level': t['max_level'],
                 'max_values': list(t['max_values']), 'desc': t['desc']}
                for t in traces_data[avatar_id]
            ],
            'eidolons': [
                {'pos': e['pos'], 'name': e['name'], 'desc': e['desc']}
                for e in eidolons_data[avatar_id]
            ],
        }
        for avatar_id in sorted(traces_data)
    ]
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(DATA_FILE, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(items, ensure_ascii=False, indent=2) + '\n')
    print(f'产出 {DATA_FILE} ({len(items)} 名角色)')


def main() -> int:
    details = json.loads(DETAILS.read_text(encoding='utf-8'))
    auth = WIKI_CHARACTERS
    # wiki_content_id → (avatarId, cn)
    cid_to_aid: dict[int, tuple[int, str]] = {}
    for aid_str, info in auth.items():
        wcid = info.get('wiki_content_id')
        if wcid:
            cid_to_aid[int(wcid)] = (int(aid_str), info.get('cn') or '')

    skipped: list[str] = []
    traces_data: dict[int, list[dict]] = {}
    eidolons_data: dict[int, list[dict]] = {}
    for record in details:
        cid = record.get('content_id')
        if cid is None or 'error' in record:
            skipped.append(f"cid={cid} {record.get('title') or record.get('name')} error={record.get('error')}")
            continue
        traces = record.get('traces') or []
        eidolons = record.get('eidolons') or []
        if len(traces) < 8 or len(eidolons) != 6:
            skipped.append(f"cid={cid} {record.get('name')} traces={len(traces)} eido={len(eidolons)} 前瞻占位/模板异常")
            continue
        pair = cid_to_aid.get(cid)
        if pair is None:
            skipped.append(f'cid={cid} {record.get("name")} 权威表无此 wiki_content_id')
            continue
        avatar_id, _cn = pair
        traces_data[avatar_id] = traces
        eidolons_data[avatar_id] = eidolons

    print(f'固化 {len(traces_data)} 角色(行迹 {sum(len(v) for v in traces_data.values())} 节,'
          f'星魂 {sum(len(v) for v in eidolons_data.values())} 魂);跳过 {len(skipped)}')
    for s in skipped:
        print(f'  跳过: {s}')

    write_data(traces_data, eidolons_data)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
