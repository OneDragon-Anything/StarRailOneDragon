"""光锥列表生成器:读两份 wiki 拉取缓存和现有数据文件,直接产出 assets/game_data/light_cone/light_cones.json。

仓库里只留「脚本 + 脚本直接产出的数据文件」,不存中间表。对账办法 = 重生成后和 git 历史里的
数据文件版本做 diff。

输入(拉取缓存,先跑同目录两个 fetch 脚本刷新):
  .debug/game_data/cone/wiki/cone_details_cn.json      (fetch_sr_wiki_cone_list.py 产物)
  .debug/game_data/cone/wiki/hoyowiki_cone_en_names.json (fetch_hoyowiki_cone_en_names.py 产物)
  assets/game_data/light_cone/light_cones.json        (现有条目:定顺序;已有光锥的 obtain/skill 以它为准)

产出:assets/game_data/light_cone/light_cones.json(完整数据,含 id 字段;数组顺序即条目顺序)。

规则:
- id、星级、命途每次从 wiki 词条和英文名缓存重新填,不手改数据文件(写错了改来源,重新拉取后再生成);
- wiki 新收录、数据文件里还没有的条目,本脚本自动追加在数组末尾,文本取自 wiki;
  新词条没填全(星级认不出或特效文本为空)的跳过并提示;没有标题的、和已有光锥重名的词条也跳过并提示;
  人工登记行(MANUAL_ENTRIES,备忘用)不写进数据文件,wiki 上线后随下一次生成自动进来;
- 已有光锥的 obtain/skill 以数据文件为准,写错了直接改数据文件;wiki 侧存在编辑损坏,
  所以内容不同的只列进漂移报告并印出两边不同的片段,只差空格的只计数;
- 生成后人工审阅 diff:新增词条逐条过目,漂移报告逐条看,先判断是哪一边坏了。

校验:名称唯一 / id 唯一且仅小写字母数字(允许空串=国际服未同步) / 星级与命途枚举 /
图标归档缺失仅警告(归档走图标工序,不阻塞生成)。
项目根目录运行:uv run python skills/sr-od-dev-cone-data/scripts/build_light_cones.py
"""
import difflib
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

# 和 fetch_hoyowiki_cone_en_names.py 的 normalize_cn 是同一套规则:两边要用同一个键对上英文名缓存
CN_NORM = str.maketrans({'•': '·', '・': '·', '．': '.', ',': '，', ' ': '', '\u3000': ''})

CAREER_TO_PATH = {
    '存护': 'preservation', '智识': 'erudition', '巡猎': 'hunt', '同谐': 'harmony',
    '毁灭': 'destruction', '丰饶': 'abundance', '虚无': 'nihility',
    '记忆': 'remembrance', '欢愉': 'elation',
}

VALID_PATHS = set(CAREER_TO_PATH.values())

# 官方公告已给名、wiki 还没收录的新光锥,登记在这里备忘。
# 每条写 cn / rarity / path_id,可选 note;不写进数据文件,wiki 上线后重跑本脚本会自动加进来。
MANUAL_ENTRIES: list[dict] = []

_TAG_RE = re.compile(r'<[^>]+>')


def load_existing() -> list[dict]:
    """现有数据文件 → 条目数组(数组顺序即条目顺序)。文件不存在时提示并退出。"""
    if not DATA_FILE.is_file():
        print(f'读不到现有的光锥数据文件: {DATA_FILE}(它定条目顺序,已有光锥的 obtain/skill 也以它为准)')
        raise SystemExit(1)
    return json.loads(DATA_FILE.read_text(encoding='utf-8'))


def norm_cn(name: str) -> str:
    """中文词条名 → 查英文名缓存用的键(规则同 fetch_hoyowiki_cone_en_names.py 的 normalize_cn)。"""
    return re.sub(r'\s+', '', name.lstrip('\ufeff').translate(CN_NORM)).lower()


def plain_text(raw: str) -> str:
    """wiki skill/obtain 文本归一化:逐标签转空格(【】梯度两侧空格即由此而来)+
    HTML 实体解码+空白折叠。结构化词条(纯文本)经此为恒等变换,旧模板 HTML 词条
    剥后与结构化词条同构。"""
    text = _TAG_RE.sub(' ', raw)
    text = unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def _career(record: dict) -> str:
    return (record.get('career') or '').strip()


def _same_facts(record: dict, item: dict) -> bool:
    """wiki 词条的星级、命途是否与数据文件里这一条一致。"""
    rate = re.sub(r'[^0-9]', '', record.get('rate') or '')
    return rate == str(item['rarity']) and CAREER_TO_PATH.get(_career(record)) == item['path_id']


def _snippet(text: str, start: int, end: int, ctx: int = 6) -> str:
    """text[start:end] 前后各带几个字;截到头尾时那一侧不加省略号。"""
    return ('…' if start > ctx else '') + text[max(0, start - ctx):end + ctx] + ('…' if end + ctx < len(text) else '')


def text_diffs(old: str, new: str) -> list[tuple[str, str, int]]:
    """两段文字的不同之处:每处是(数据文件里的片段,wiki 里的片段,这一处共几次),同样的一处只列一次。"""
    counted: dict[tuple[str, str], tuple[str, str, int]] = {}
    for _, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        key = (old[i1:i2], new[j1:j2])
        if key[0] != key[1]:
            x, y, n = counted.get(key, (_snippet(old, i1, i2), _snippet(new, j1, j2), 0))
            counted[key] = (x, y, n + 1)
    return list(counted.values())


def build_table(details: dict[str, dict], en_map: dict[str, dict],
                existing: list[dict]) -> tuple[dict[str, dict], list[str], list[str]]:
    """wiki 详情 × intl 英文名 × 现有条目顺序 → 权威表(内存) + 问题清单 + 提示清单。

    问题清单非空时不写盘;提示清单只打印,不挡写盘。
    """
    table: dict[str, dict] = {}
    problems: list[str] = []
    notices: list[str] = []
    used_cids: set[str] = set()
    for order, item in enumerate(existing):
        name = item['name']
        key = norm_cn(name)
        # 同名的 wiki 词条可能有多条(重复页):取星级和命途与数据文件一致的那条
        matches = [cid for cid, r in details.items() if r.get('title') == name]
        same = [cid for cid in matches if _same_facts(details[cid], item)]
        if not matches:
            problems.append(f'{name}: wiki 详情缺失')
            continue
        if len(matches) > 1 and not same:
            problems.append(f'{name}: wiki 上有 {len(matches)} 条同名词条,星级和命途没有一条与数据文件一致')
            continue
        cid = same[0] if same else matches[0]
        record = details[cid]
        used_cids.add(cid)
        en_row = en_map.get(key)
        career = _career(record)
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

    # wiki 新收录、数据文件里还没有的条目:按词条编号排,接在现有条目后面;文本在写出时从 wiki 取
    next_order = max((r['order'] for r in table.values()), default=-1) + 1
    for offset, cid in enumerate(sorted(set(details) - used_cids, key=lambda c: (len(c), c))):
        record = details[cid]
        title = record.get('title') or ''
        key = norm_cn(title)
        # 没有标题的、和已有光锥重名的词条是 wiki 上的重复页,跳过不挡写盘
        if not title:
            notices.append(f'wiki 词条(cid={cid}) 没有标题,跳过')
            continue
        if key in table:
            notices.append(f'wiki 上「{title}」多了一条重名词条(cid={cid}),跳过它')
            continue
        career = _career(record)
        if career not in CAREER_TO_PATH:
            problems.append(f'{title}: 未知命途 {career!r}')
            continue
        rate_digits = re.sub(r'[^0-9]', '', record.get('rate') or '')
        # 新词条没填全(wiki 刚建页)不挡写盘:跳过并提示,补全后重跑自动进来
        if rate_digits not in ('3', '4', '5') or not plain_text(record.get('skill') or ''):
            notices.append(f'wiki 新词条「{title}」: 星级认不出或特效文本为空,这次不收录,wiki 补全后重跑会自动进来')
            continue
        en_row = en_map.get(key)
        table[key] = {
            'cn': title,
            'en': en_row['en'] if en_row else '',
            'id': en_row['en_normalized'] if en_row else '',
            'rarity': int(rate_digits),
            'path_id': CAREER_TO_PATH[career],
            'wiki_content_id': int(cid),
            'hoyowiki_page_id': en_row['hoyowiki_page_id'] if en_row else None,
            'order': next_order + offset,
            'source': 'wiki',
        }

    # 人工登记行:只做备忘,写出时被跳过;这把光锥 wiki 已收录(或已在数据文件里)时提示可以删掉这一行
    for manual in MANUAL_ENTRIES:
        key = norm_cn(manual['cn'])
        if key in table:
            notices.append(f'人工行 {manual["cn"]}: wiki 已收录,数据文件里会有它,MANUAL_ENTRIES 这一行可以删了')
            continue
        table[key] = {
            'cn': manual['cn'], 'en': '', 'id': '', 'rarity': manual['rarity'],
            'path_id': manual['path_id'], 'wiki_content_id': None,
            'hoyowiki_page_id': None, 'order': max((r['order'] for r in table.values()), default=-1) + 0.5,
            'source': 'manual',
            'note': manual.get('note', ''),
        }

    id_vals = [r['id'] for r in table.values() if r['id']]
    dup = {v for v in id_vals if id_vals.count(v) > 1}
    if dup:
        problems.append(f'id 重复: {sorted(dup)}')
    return table, problems, notices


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
    print(f'wiki 词条 {len(details)} 条 / 英文名缓存 {len(en_map)} 条 / 数据文件现有 {len(existing)} 把')

    table, build_problems, notices = build_table(details, en_map, existing)
    n_en = sum(1 for r in table.values() if r['en'])
    n_manual = sum(1 for r in table.values() if r['source'] == 'manual')
    print(f'合并后 {len(table)} 把(有英文名 {n_en},人工登记 {n_manual})')
    for notice in notices:
        print(f'提示(不挡写盘): {notice}')

    frozen = {item['name']: {'obtain': item['obtain'], 'skill': item['skill']} for item in existing}
    old_ids = {item['name']: item['id'] for item in existing}

    rows = sorted(table.values(), key=lambda r: r['order'])
    problems = list(build_problems)
    skipped_manual: list[str] = []
    drift: dict[str, list[str]] = {}
    drift_space: list[str] = []
    id_lost: list[str] = []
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
            # 已有光锥的 id 按名字去英文名缓存取;名字在 wiki 上改了、英文名缓存还没跟上时,id 会变成空串,要提示
            if old_ids.get(name) and not row['id']:
                id_lost.append(f'「{name}」原来的 id 是 {old_ids[name]!r},这次成了空串:英文名缓存里按它现在的名字找不到。'
                               '国际服那边的名字改过来、重新拉取英文名缓存以后重跑,才会填上')
            # 已有光锥的 obtain/skill 以数据文件为准(wiki 侧存在编辑损坏,如梯度列表粘连),
            # wiki 只喂新增光锥;文本漂移只报告,报告里带两边不同的片段。
            for field, a, b in (('obtain', old['obtain'], fresh_obtain), ('skill', old['skill'], fresh_skill)):
                if a == b:
                    continue
                if a.replace(' ', '') == b.replace(' ', ''):
                    # 只差空格 = wiki 词条的排版变了,不用核对,只计数
                    drift_space.append(f'{name}/{field}')
                    continue
                drift.setdefault(name, []).extend(
                    f'{field}: 数据文件「{x}」 wiki「{y}」' + (f'（这段文字里同样的差异共 {n} 处,只列一次）' if n > 1 else '')
                    for x, y, n in text_diffs(a, b))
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
    for line in id_lost:
        print(f'提示: {line}')
    if fresh_names:
        print(f'新增词条（wiki 取文）: {fresh_names}')
    if drift:
        print('文本漂移:下面每把光锥的两段文字内容不一样,生成器保留的是数据文件里的。请核对是哪一边坏了:')
        for drift_name, drift_lines in drift.items():
            print(f'  {drift_name}')
            for line in drift_lines:
                print(f'    {line}')
    if drift_space:
        print(f'另有 {len(drift_space)} 处文本只差空格（wiki 词条的排版变了,不用核对）')
    if skipped_manual:
        print(f'跳过 manual 行（等 wiki 词条）: {skipped_manual}')
    missing_icons = [e['cn'] for e in entries
                     if e['id'] and not (TEMPLATE_DIR / e['id'] / 'raw.webp').is_file()]
    if missing_icons:
        print(f'图标模板缺失 {len(missing_icons)}(图标工序补): {missing_icons}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
