"""光锥管道单脚本:wiki 双缓存 → 直接产出 assets/game_data/light_cone/light_cones.json。

skill 仓里只留「脚本 + 脚本直接产出的数据文件」。对账锚 = git 历史里的数据文件版本:
重生成后 diff 现文件,冻结纪律保证已有词条不动、漂移仅报告人工核对。

输入(拉取缓存,先跑同目录两个 fetch 脚本刷新):
  .debug/game_data/cone/wiki/cone_details_cn.json      (fetch_sr_wiki_cone_list.py 产物)
  .debug/game_data/cone/wiki/hoyowiki_cone_en_names.json (fetch_hoyowiki_cone_en_names.py 产物)
  assets/game_data/light_cone/light_cones.json        (现有条目:定顺序;兼冻结源)

产出:assets/game_data/light_cone/light_cones.json(完整数据,含 id 字段;数组顺序即条目顺序)。

纪律:
- 数据块禁手改(单一源 = 官方 wiki,修正走重新生成);
- manual 行(官方公告占位,wiki 未收录)跳过不生成,等 wiki 上线后随 diff 进数据;
- 已有词条 obtain/skill 冻结保留(wiki 侧存在编辑损坏),文本漂移仅报告人工核对;
- 生成后人工审阅 diff:skill/obtain 文本与旧数据的漂移要逐条过目(wiki 侧回改)。

校验:名称唯一 / id 唯一且仅小写字母数字(允许空串=国际服未同步) / 星级与命途枚举 /
图标归档缺失仅警告(归档走图标工序,不阻塞生成)。
项目根目录运行:uv run python skills/sr-od-dev-cone-data/scripts/build_light_cones.py
"""
import json
import re
import sys
from html import unescape
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # 仓库根（scripts 上三级）
DETAILS = PROJECT_ROOT / '.debug' / 'game_data' / 'cone' / 'wiki' / 'cone_details_cn.json'
EN_NAMES = PROJECT_ROOT / '.debug' / 'game_data' / 'cone' / 'wiki' / 'hoyowiki_cone_en_names.json'
DATA_FILE = PROJECT_ROOT / 'assets' / 'game_data' / 'light_cone' / 'light_cones.json'
TEMPLATE_DIR = PROJECT_ROOT / 'assets' / 'template' / 'light_cone_icon'

CN_NORM = str.maketrans({'•': '·', '・': '·', '．': '.', ' ': '', '\u3000': ''})

CAREER_TO_PATH = {
    '存护': 'preservation', '智识': 'erudition', '巡猎': 'hunt', '同谐': 'harmony',
    '毁灭': 'destruction', '丰饶': 'abundance', '虚无': 'nihility',
    '记忆': 'remembrance', '欢愉': 'elation',
}

VALID_PATHS = set(CAREER_TO_PATH.values())

# wiki 尚未收录、但已有官方公告名的新词条(id/rarity/path 以公告为准;wiki 同步后自动转正)。
# 2300x 段续排 tid 由客户端资产侧证实存在,skill/obtain 等词条数据以 wiki 上线为准。
# 每条写 cn / rarity / path_id,可选 note;wiki 未收录前不写进数据文件(见文件头「纪律」)。
MANUAL_ENTRIES: list[dict] = []

_TAG_RE = re.compile(r'<[^>]+>')


def load_existing() -> list[dict]:
    """现有数据文件 → 条目数组(数组顺序即条目顺序)。文件不存在时提示并退出。"""
    if not DATA_FILE.is_file():
        print(f'读不到现有的光锥数据文件: {DATA_FILE}(它定条目顺序,也是冻结文本的来源)')
        raise SystemExit(1)
    return json.loads(DATA_FILE.read_text(encoding='utf-8'))


def norm_cn(name: str) -> str:
    return name.translate(CN_NORM).lower()


def plain_text(raw: str) -> str:
    """wiki skill/obtain 文本归一化:逐标签转空格(【】梯度两侧空格即由此而来)+
    HTML 实体解码+空白折叠。结构化词条(纯文本)经此为恒等变换,旧模板 HTML 词条
    剥后与结构化词条同构。"""
    text = _TAG_RE.sub(' ', raw)
    text = unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def build_table(details: dict[str, dict], en_map: dict[str, dict],
                existing: list[dict]) -> tuple[dict[str, dict], list[str]]:
    """wiki 详情 × intl 英文名 × 现有条目顺序 → 权威表(内存) + 问题清单。"""
    table: dict[str, dict] = {}
    problems: list[str] = []
    used_cids: set[str] = set()
    for order, item in enumerate(existing):
        name = item['name']
        key = norm_cn(name)
        cid = next((cid for cid, r in details.items() if r.get('title') == name), None)
        record = details.get(cid) if cid is not None else None
        if record is None:
            problems.append(f'{name}: wiki 详情缺失')
            continue
        used_cids.add(cid)
        en_row = en_map.get(key)
        career = record.get('career') or ''
        if career not in CAREER_TO_PATH:
            problems.append(f'{name}: 未知命途 {career!r}')
            continue
        rate_digits = re.sub(r'[^0-9]', '', record.get('rate') or '')
        if rate_digits not in ('3', '4', '5'):
            problems.append(f'{name}: 未知星级 {record.get("rate")!r}')
            continue
        table[key] = {
            'cn': name,
            'en': en_row['en'] if en_row else '',
            'id': en_row['en_normalized'] if en_row else '',
            'rarity': int(rate_digits),
            'path_id': CAREER_TO_PATH[career],
            'wiki_content_id': int(cid),
            'hoyowiki_page_id': en_row['hoyowiki_page_id'] if en_row else None,
            'order': float(order),
            'source': 'wiki',
        }

    # 人工登记行:仅占 wiki 未收录的键;wiki 同步后同键自动被 wiki 行覆盖
    for manual in MANUAL_ENTRIES:
        key = norm_cn(manual['cn'])
        if key in table:
            problems.append(f'人工行 {manual["cn"]}: wiki 已收录,删除 MANUAL_ENTRIES 该行')
            continue
        table[key] = {
            'cn': manual['cn'], 'en': '', 'id': '', 'rarity': manual['rarity'],
            'path_id': manual['path_id'], 'wiki_content_id': None,
            'hoyowiki_page_id': None, 'order': max((r['order'] for r in table.values()), default=-1) + 0.5,
            'source': 'manual',
            'note': manual.get('note', ''),
        }

    unused = sorted(set(details) - used_cids)
    if unused:
        problems.append(f'wiki 详情未被数据文件引用: {[details[c]["title"] for c in unused]}')

    id_vals = [r['id'] for r in table.values() if r['id']]
    dup = {v for v in id_vals if id_vals.count(v) > 1}
    if dup:
        problems.append(f'id 重复: {sorted(dup)}')
    return table, problems


def write_data(entries: list[dict]) -> None:
    """条目 → 数据文件。每个条目六个字段都写出来,键顺序固定。"""
    items = [{'id': e['id'], 'name': e['cn'], 'rarity': e['rarity'], 'path_id': e['path_id'],
              'obtain': e['obtain'], 'skill': e['skill']} for e in entries]
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(DATA_FILE, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(items, ensure_ascii=False, indent=2) + '\n')


def main() -> int:
    details: dict[str, dict] = json.loads(DETAILS.read_text(encoding='utf-8'))
    en_map: dict[str, dict] = json.loads(EN_NAMES.read_text(encoding='utf-8'))
    existing = load_existing()
    print(f'wiki 详情 {len(details)} 条 / intl 互连 {len(en_map)} 条 / 现有光锥 {len(existing)} 条')

    table, build_problems = build_table(details, en_map, existing)
    n_en = sum(1 for r in table.values() if r['en'])
    n_manual = sum(1 for r in table.values() if r['source'] == 'manual')
    print(f'权威表(内存) {len(table)} 条(en 已回填 {n_en},manual {n_manual})')

    frozen = {item['name']: {'obtain': item['obtain'], 'skill': item['skill']} for item in existing}

    rows = sorted(table.values(), key=lambda r: r['order'])
    problems = list(build_problems)
    skipped_manual: list[str] = []
    drift: list[str] = []
    fresh_names: list[str] = []
    entries: list[dict] = []
    for row in rows:
        if row['source'] != 'wiki' or row.get('wiki_content_id') is None:
            skipped_manual.append(row['cn'])
            continue
        record = details.get(str(row['wiki_content_id']))
        if record is None:
            problems.append(f"{row['cn']}: wiki 详情缺失(cid={row['wiki_content_id']})")
            continue
        name = row['cn']
        fresh_obtain = plain_text(record.get('obtain') or '')
        fresh_skill = plain_text(record.get('skill') or '')
        old = frozen.get(name)
        if old is not None:
            # 固化纪律:已有词条 obtain/skill 以现有数据为准(wiki 侧存在编辑损坏,
            # 如梯度列表粘连),wiki 只喂新增词条;文本漂移仅报告供人工核对 wiki。
            if old['obtain'] != fresh_obtain or old['skill'] != fresh_skill:
                drift.append(name)
            entries.append({**row, 'obtain': old['obtain'], 'skill': old['skill']})
        else:
            fresh_names.append(name)
            entries.append({**row, 'obtain': fresh_obtain, 'skill': fresh_skill})

    names = [e['cn'] for e in entries]
    if len(names) != len(set(names)):
        problems.append('名称重复')
    ids = [e['id'] for e in entries if e['id']]
    if len(ids) != len(set(ids)):
        problems.append('id 重复')
    bad_id = [e['id'] for e in entries if e['id'] and not re.fullmatch(r'[a-z0-9]+', e['id'])]
    if bad_id:
        problems.append(f'id 含非法字符: {bad_id}')
    for e in entries:
        if e['rarity'] not in (3, 4, 5):
            problems.append(f"{e['cn']}: 星级 {e['rarity']}")
        if e['path_id'] not in VALID_PATHS:
            problems.append(f"{e['cn']}: 命途 {e['path_id']}")
        if not e['skill']:
            problems.append(f"{e['cn']}: skill 为空")
        # obtain 允许为空:旧模板词条无「实装版本」键值行(先例 暖夜不会漫长)

    n = len(entries)
    if problems:
        print('校验失败,未写盘:')
        for p in problems:
            print(f'  {p}')
        return 1

    write_data(entries)
    print(f'已生成 {DATA_FILE}（{n} 把；新增 {len(fresh_names)}）')
    if fresh_names:
        print(f'新增词条（wiki 取文）: {fresh_names}')
    if drift:
        print(f'文本漂移 {len(drift)} 条（保持冻结值,请人工核对 wiki 是否误改）: {drift}')
    if skipped_manual:
        print(f'跳过 manual 行（等 wiki 词条）: {skipped_manual}')
    missing_icons = [e['cn'] for e in entries
                     if e['id'] and not (TEMPLATE_DIR / e['id'] / 'raw.webp').is_file()]
    if missing_icons:
        print(f'图标模板缺失 {len(missing_icons)}(图标工序补): {missing_icons}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
