"""差分宇宙游戏数据生成器:读 BWIKI 拉取缓存,产出 assets/game_data/div_uni/ 下四个数据文件。

仓库里只留「脚本 + 脚本直接产出的数据文件」,不存中间表。重跑 = 先跑同目录
fetch_bwiki_div_uni.py 刷新缓存,再跑本脚本;对账办法 = 重生成后与 git 里的数据文件 diff。

输入(拉取缓存,.debug/game_data/div_uni/wiki/):
  blessings_raw.json / curios_raw.json / equations_raw.json  (fetch 脚本的 SMW ask 产物)
  mask_page.wikitext                                          (面具一览页面源码)

产出(assets/game_data/div_uni/):blessing.json / curio.json / equation.json / mask.json

字段口径(够「识别 + 决策」用的最少字段;识别靠文字,不抓图标):
- 祝福:名称 / 星级 1~3 / 命途 / 在用赛季 / 效果原文 / 强化后效果原文(无则为 null)
- 奇物:名称 / 类别(普通 | 加权) / 星级(1~3,负面奇物与加权奇物为 null) / 是否负面 /
        细分类别(BWIKI「类型」,如 咕咕钟 / 星神火漆) / 在用赛季 / 效果原文 / 强化后效果原文
- 方程:名称 / 星级 1~4 / 在用赛季 / 两条命途各自的需求祝福数 / 效果原文
- 面具:名称 / 介绍 / 描述 / 愿力获取 / 面具效果 / 实装版本(BWIKI 页面行序)
- id 为生成器按本文件排序规则赋的顺序编号(1 起),重生成时稳定;名称是识别与连表的键
- 文件头只有一个元信息键 fetched_at(缓存拉取时间,用法同 cw_character/bwiki_chars.json);
  数据来源与核对口径写在生成器文件头与 SKILL.md,不进数据文件

数据源取舍:官方 wiki(国际服 HoYoWiki menu 155 祝福 / 148 奇物 / 156 加权奇物 / 154+184 方程)
有同域条目索引,但效果原文普遍缺失(祝福多只有强化后效果、奇物只有背景故事),而 BWIKI 的
SMW 结构化字段(效果/强化效果/命途需求)最全;BWIKI 是玩家编辑站,可能出现滞后或录入错误,
版本更新后建议与官方 wiki 条目索引对一遍名单。来源与日期写进各文件文件头。

BWIKI 效果原文是 HTML:悬停提示(smwttcontent,术语的释义弹层)整段剔除,display:none 块剔除,
其余标签剥离;清洗后应为通顺的中文原文,发现残留标记或空效果先修这里的清洗规则。
项目根目录运行:uv run python skills/sr-od-dev-div-uni/scripts/build_div_uni_data.py
"""
import html
import json
import re
import sys
from html import unescape
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CACHE_DIR = PROJECT_ROOT / '.debug' / 'game_data' / 'div_uni' / 'wiki'
OUT_DIR = PROJECT_ROOT / 'assets' / 'game_data' / 'div_uni'

SEASONS_KNOWN = ('人间喜剧', '千面英雄', '乐园漫记')
PATHS_KNOWN = ('存护', '记忆', '虚无', '丰饶', '巡猎', '毁灭', '欢愉', '繁育', '智识', '同谐')

_TAG_RE = re.compile(r'<[^>]+>')
_TT_RE = re.compile(r'<span class="smwttcontent"[^>]*>.*?</span>', re.S)
_HIGHLIGHT_RE = re.compile(r'<span class="smw-highlighter"[^>]*>(.*?)</span>', re.S)
_HIDDEN_DIV_RE = re.compile(r'<div style="display:none;?">.*?</div>', re.S)
_WIKI_LINK_RE = re.compile(r'\[\[(?:[^|\]]*\|)?([^\]]+)\]\]')


def _first(values: list | None) -> str:
    """SMW printout 是数组,取首个;空数组给空串。"""
    if not values:
        return ''
    return values[0] if isinstance(values[0], str) else str(values[0])


def _as_list(values: list | None) -> list[str]:
    if not values:
        return []
    return [v if isinstance(v, str) else str(v) for v in values]


def clean_html(raw: str) -> str:
    """BWIKI 效果原文 HTML → 纯文本(去悬停提示与隐藏块,剥标签,折叠空白)。"""
    text = _TT_RE.sub('', raw)
    text = _HIGHLIGHT_RE.sub(r'\1', text)
    text = _HIDDEN_DIV_RE.sub('', text)
    text = _TAG_RE.sub(' ', text)
    text = unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def clean_wikitext_cell(raw: str) -> str:
    """面具表格单元格 wikitext → 纯文本(去链接/标签/模板标记,折叠空白)。"""
    text = _WIKI_LINK_RE.sub(r'\1', raw)
    text = text.replace('<br />', ' ').replace('<br>', ' ').replace('<br/>', ' ')
    text = _TAG_RE.sub('', text)
    text = text.replace("''", '')
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def parse_masks(wikitext: str) -> list[dict]:
    """面具一览页面源码 → 行数组。按 |- 切行;行首 | 是一格,无前缀续行并入上一格。

    每行 7 格:图片 / 名称 / 介绍 / 描述 / 愿力获取 / 面具效果 / 实装版本,图片格跳过。
    """
    rows: list[list[str]] = []
    for block in wikitext.split('\n|-'):
        cells: list[str] = []
        for line in block.splitlines():
            if not line.startswith('|'):
                if cells and line.strip() and not line.startswith('!'):
                    cells[-1] += ' ' + line.strip()
                continue
            body = line[1:].strip()
            if '文件:' in body:
                continue  # 图片格
            # 「class="…" | 值」这类属性前缀:取最后一个 | 之后
            if body.startswith(('class=', 'style=')):
                body = body.rsplit('|', 1)[-1].strip()
            if body:
                cells.append(body)
        if len(cells) >= 6:
            rows.append(cells[:6])
    masks = []
    for cells in rows:
        masks.append({
            'name': clean_wikitext_cell(cells[0]),
            'intro': clean_wikitext_cell(cells[1]),
            'desc': clean_wikitext_cell(cells[2]),
            'will_gain': clean_wikitext_cell(cells[3]),
            'effect': clean_wikitext_cell(cells[4]),
            'version': clean_wikitext_cell(cells[5]),
        })
    return masks


def _seasons(printouts: dict) -> list[str]:
    return [s for s in _as_list(printouts.get('差分宇宙')) if s in SEASONS_KNOWN]


def _rarity_star(text: str) -> int | None:
    """「N星」→ N;负面奇物等非星级的给 None。"""
    digits = re.sub(r'[^0-9]', '', text or '')
    return int(digits) if digits else None


def build_blessings(raw: dict) -> list[dict]:
    entries = []
    for page_title, row in raw.items():
        p = row.get('printouts', {})
        star = _rarity_star(_first(p.get('稀有度')))
        path = _first(p.get('命途'))
        desc = clean_html(_first(p.get('差分宇宙效果')))
        desc_upgraded = clean_html(_first(p.get('差分宇宙强化效果'))) or None
        entries.append({
            'name': _first(p.get('名称')) or page_title,
            'rarity': star,
            'path': path,
            'seasons': _seasons(p),
            'desc': desc,
            'desc_upgraded': desc_upgraded,
        })
    # 排序:命途(固定序) → 星级降序 → 名称,保证 id 稳定
    entries.sort(key=lambda e: (PATHS_KNOWN.index(e['path']) if e['path'] in PATHS_KNOWN else 99,
                                -(e['rarity'] or 0), e['name']))
    for idx, e in enumerate(entries, start=1):
        e_full = {'id': idx, **e}
        e.clear()
        e.update(e_full)
    return entries


def build_curios(raw: dict) -> list[dict]:
    entries = []
    for page_title, row in raw.items():
        p = row.get('printouts', {})
        rarity_text = _first(p.get('稀有度'))
        if rarity_text == '加权奇物':
            category, star = '加权', None
        else:
            category, star = '普通', _rarity_star(rarity_text)
        desc = clean_html(_first(p.get('差分宇宙效果')))
        desc_upgraded = clean_html(_first(p.get('差分宇宙强化效果'))) or None
        entries.append({
            'name': page_title,
            'category': category,
            'rarity': star,
            'negative': rarity_text == '负面奇物',
            'type_family': _first(p.get('类型')) or None,
            'seasons': _seasons(p),
            'desc': desc,
            'desc_upgraded': desc_upgraded,
        })
    entries.sort(key=lambda e: (e['category'], -(e['rarity'] or 0), e['negative'], e['name']))
    for idx, e in enumerate(entries, start=1):
        e_full = {'id': idx, **e}
        e.clear()
        e.update(e_full)
    return entries


def build_equations(raw: dict) -> list[dict]:
    entries = []
    for page_title, row in raw.items():
        p = row.get('printouts', {})
        need1 = _rarity_star(_first(p.get('命途1需求')))
        need2 = _rarity_star(_first(p.get('命途2需求')))
        entries.append({
            'name': _first(p.get('名称')) or page_title,
            'rarity': _rarity_star(_first(p.get('稀有度'))),
            'seasons': _seasons(p),
            'path1': _first(p.get('命途1')),
            'path1_need': need1,
            'path2': _first(p.get('命途2')),
            'path2_need': need2,
            'desc': clean_html(_first(p.get('效果'))),
        })
    entries.sort(key=lambda e: (-(e['rarity'] or 0), e['name']))
    for idx, e in enumerate(entries, start=1):
        e_full = {'id': idx, **e}
        e.clear()
        e.update(e_full)
    return entries


def write_data(filename: str, entries_key: str, entries: list[dict]) -> None:
    fetched_at = (CACHE_DIR / 'fetched_at.txt').read_text(encoding='utf-8').strip()
    payload = {
        'fetched_at': fetched_at,
        entries_key: entries,
    }
    out = OUT_DIR / filename
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
    print(f'已生成 {out}({len(entries)} 条)')


def validate(blessings: list[dict], curios: list[dict], equations: list[dict],
             masks: list[dict]) -> list[str]:
    """一致性校验:编号唯一 / 名称非空 / 星级范围 / 命途枚举 / 赛季枚举。失败不写盘。"""
    problems: list[str] = []
    for key, entries in (('祝福', blessings), ('奇物', curios), ('方程', equations), ('面具', masks)):
        ids = [e['id'] for e in entries]
        if len(ids) != len(set(ids)):
            problems.append(f'{key}: id 重复')
        empty = [e['name'] for e in entries if not e['name']]
        if empty:
            problems.append(f'{key}: 名称空串 {len(empty)} 条')
        for e in entries:
            if e.get('rarity') is not None:
                lo, hi = (1, 3) if key != '方程' else (1, 4)
                if not lo <= e['rarity'] <= hi:
                    problems.append(f'{key}: {e["name"]} 星级越界 {e["rarity"]}')
            if 'path' in e and e['path'] and e['path'] not in PATHS_KNOWN:
                problems.append(f'{key}: {e["name"]} 未知命途 {e["path"]!r}')
            for season in e.get('seasons', []):
                if season not in SEASONS_KNOWN:
                    problems.append(f'{key}: {e["name"]} 未知赛季 {season!r}')
    for e in blessings:
        if not e['desc']:
            problems.append(f'祝福: {e["name"]} 效果为空')
    for e in curios:
        if not e['desc']:
            problems.append(f'奇物: {e["name"]} 效果为空')
    return problems


def main() -> int:
    blessings_raw = json.loads((CACHE_DIR / 'blessings_raw.json').read_text(encoding='utf-8'))
    curios_raw = json.loads((CACHE_DIR / 'curios_raw.json').read_text(encoding='utf-8'))
    equations_raw = json.loads((CACHE_DIR / 'equations_raw.json').read_text(encoding='utf-8'))
    mask_wikitext = (CACHE_DIR / 'mask_page.wikitext').read_text(encoding='utf-8')

    blessings = build_blessings(blessings_raw)
    curios = build_curios(curios_raw)
    equations = build_equations(equations_raw)
    masks = parse_masks(mask_wikitext)
    for idx, m in enumerate(masks, start=1):
        m_full = {'id': idx, **m}
        m.clear()
        m.update(m_full)
    print(f'祝福 {len(blessings)} / 奇物 {len(curios)} / 方程 {len(equations)} / 面具 {len(masks)}')

    problems = validate(blessings, curios, equations, masks)
    if problems:
        print('校验失败,未写盘:')
        for p in problems[:30]:
            print(f'  {p}')
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_data('blessing.json', 'blessings', blessings)
    write_data('curio.json', 'curios', curios)
    write_data('equation.json', 'equations', equations)
    write_data('mask.json', 'masks', masks)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
