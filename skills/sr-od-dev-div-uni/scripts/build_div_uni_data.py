"""差分宇宙游戏数据生成器:读 BWIKI 拉取缓存,产出 assets/game_data/div_uni/ 下五个数据文件。

仓库里只留「脚本 + 脚本直接产出的数据文件」(事件表另加一份手维护覆盖表,见下)。重跑 =
先跑同目录 fetch_bwiki_div_uni.py 刷新缓存,再跑本脚本;对账办法 = 重生成后与 git 里的数据文件 diff。

输入(拉取缓存,.debug/game_data/div_uni/wiki/):
  blessings_raw.json / curios_raw.json / equations_raw.json / events_raw.json  (fetch 脚本的 SMW ask 产物)
  mask_page.wikitext                                                           (面具一览页面源码)
  events/<安全页面名>.wikitext                                                  (逐个事件页面源码)
输入(手维护覆盖表,本脚本同目录):div_uni_event_overrides.yml
  实机核对出的差异(补录整个事件 / 补一个选项 / 改一条选项的文字)写在这里,每次生成都读它、
  合进结果,重跑不会冲掉;覆盖表里定位一条用「BWIKI 的事件名 + 选项标题行原文」,
  BWIKI 改版后定位对不上会校验失败、不写盘,提醒人来更新覆盖表。

产出(assets/game_data/div_uni/):blessing.json / curio.json / equation.json / mask.json / event.json

字段口径(够「识别 + 决策」用的最少字段;识别靠文字,不抓图标):
- 祝福:名称 / 星级 1~3 / 命途 / 在用赛季 / 效果原文 / 强化后效果原文(无则为 null)
- 奇物:名称 / 类别(普通 | 加权) / 星级(1~3,负面奇物与加权奇物为 null) / 是否负面 /
        细分类别(BWIKI「类型」,如 咕咕钟 / 星神火漆) / 在用赛季 / 效果原文 / 强化后效果原文
- 方程:名称 / 星级 1~4 / 在用赛季 / 两条命途各自的需求祝福数 / 效果原文
- 面具:名称 / 介绍 / 描述 / 愿力获取 / 面具效果 / 实装版本(BWIKI 页面行序)
- 事件:名称 / 类型(BWIKI「类型」原文) / 实装版本 / 在用赛季 / 来源 /
        选项(标题行 / 说明 / 适用模式 modes / 来源 / 被实机覆盖时的 BWIKI 原文 bwiki_text)。
        多轮、带分支的事件平铺成一个选项列表,不带轮次(匹配只用标题行)。
        BWIKI 页面同槽位有多个模式的变体时,按「乐园漫记 > 人间喜剧与千面英雄共享 >
        千面英雄 > 基础(无标注)」的顺序取第一个命中的变体。
- id 为生成器按本文件排序规则赋的顺序编号(1 起),重生成时稳定;名称是识别与连表的键
- 文件头只有一个元信息键 fetched_at(缓存拉取时间,用法同 cw_character/bwiki_chars.json);
  数据来源与核对口径写在生成器文件头与 SKILL.md,不进数据文件

数据源取舍:官方 wiki(国际服 HoYoWiki menu 155 祝福 / 148 奇物 / 156 加权奇物 / 154+184 方程)
有同域条目索引,但效果原文普遍缺失(祝福多只有强化后效果、奇物只有背景故事),而 BWIKI 的
SMW 结构化字段(效果/强化效果/命途需求)最全;事件只有 BWIKI 有选项原文(官方 wiki 的差分宇宙
事件词条缺失且内容模块为空)。BWIKI 是玩家编辑站,可能出现滞后或录入错误,版本更新后建议
与官方 wiki 条目索引对一遍名单。来源与日期写进各文件文件头。

BWIKI 效果原文是 HTML(祝福/奇物/方程)或模板标记(面具/事件):悬停提示、隐藏块、模板、
标签剥离或还原;清洗后应为通顺的中文原文,发现残留标记或空效果先修这里的清洗规则。
项目根目录运行:uv run python skills/sr-od-dev-div-uni/scripts/build_div_uni_data.py
"""
import html
import json
import re
import sys
from html import unescape
from pathlib import Path

import yaml

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_DIR = Path(__file__).resolve().parent
CACHE_DIR = PROJECT_ROOT / '.debug' / 'game_data' / 'div_uni' / 'wiki'
OUT_DIR = PROJECT_ROOT / 'assets' / 'game_data' / 'div_uni'
OVERRIDES_FILE = SCRIPT_DIR / 'div_uni_event_overrides.yml'
EVENT_PAGES_DIR = CACHE_DIR / 'events'

SEASONS_KNOWN = ('人间喜剧', '千面英雄', '乐园漫记')
PATHS_KNOWN = ('存护', '记忆', '虚无', '丰饶', '巡猎', '毁灭', '欢愉', '繁育', '智识', '同谐')

_EVENT_TEMPLATE = '模拟宇宙事件2'
#: 事件选项模板有两个版本;找旧版时新版名会被「实例名后不是参数分隔」的边界检查跳过,不会重复命中
_OPT_TEMPLATES = ('模拟宇宙事件选项2', '模拟宇宙事件选项')

_TAG_RE = re.compile(r'<[^>]+>')
_HTML_COMMENT_RE = re.compile(r'<!--.*?-->', re.S)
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


# ===== 事件(BWIKI 事件页 wikitext → 乐园漫记口径的选项集) =====

_FILENAME_UNSAFE = str.maketrans({
    '\\': '＼', '/': '／', ':': '：', '*': '＊', '?': '？', '"': '＂', '<': '＜', '>': '＞', '|': '｜',
})

_VARIANT_PRIORITY = (('乐园漫记',), ('人间喜剧', '千面英雄'), ('千面英雄',), ('',))

_INFO_RE = re.compile(r'\{\{#info:[^}]*\}\}')
_COLOR_RE = re.compile(r'\{\{颜色\|[^|}]*\|([^}]*)\}\}')
_ICON_RE = re.compile(r'\{\{图标(?:/奇物)?\|(.*?)\}\}')
_VARDEFINE_RE = re.compile(r'\{\{#vardefine:([^|}]+)\|')
_VAR_NESTED_RE = re.compile(r'[{}]')
_QUOTE_STAR_RE = re.compile(r'[\'"「」『』“”‘’〝〞*＊·•・‧]')
_ELLIPSIS_RE = re.compile(r'\.{3}|…|⋯')
_FULLWIDTH_RE = str.maketrans({'（': '(', '）': ')', '：': ':', '，': ',', '！': '!', '？': '?', '％': '%'})


def safe_filename(page_title: str) -> str:
    """BWIKI 页面名 → Windows 文件名的安全名(非法字符换全角形近字;fetch 脚本用同一规则存盘)。"""
    return page_title.translate(_FILENAME_UNSAFE)


def _split_top_level(text: str, sep: str) -> list[str]:
    """按顶层分隔符切段:嵌套在 {{模板}} 或 [[链接]] 里的 sep 不算。"""
    parts: list[str] = []
    buf: list[str] = []
    depth_template = depth_link = 0
    i = 0
    while i < len(text):
        two = text[i:i + 2]
        if two == '{{':
            depth_template += 1
            buf.append(two)
            i += 2
            continue
        if two == '}}':
            depth_template -= 1
            buf.append(two)
            i += 2
            continue
        if two == '[[':
            depth_link += 1
            buf.append(two)
            i += 2
            continue
        if two == ']]':
            depth_link -= 1
            buf.append(two)
            i += 2
            continue
        if text[i] == sep and depth_template == 0 and depth_link == 0:
            parts.append(''.join(buf))
            buf = []
            i += 1
            continue
        buf.append(text[i])
        i += 1
    parts.append(''.join(buf))
    return parts


def _find_param_eq(seg: str) -> int | None:
    """参数段里第一个「参数名 =」的下标:嵌套内容里的 = 不算;没有回 None(无名参数)。"""
    depth_template = depth_link = 0
    i = 0
    while i < len(seg):
        two = seg[i:i + 2]
        if two == '{{':
            depth_template += 1
            i += 2
            continue
        if two == '}}':
            depth_template -= 1
            i += 2
            continue
        if two == '[[':
            depth_link += 1
            i += 2
            continue
        if two == ']]':
            depth_link -= 1
            i += 2
            continue
        if seg[i] == '=' and depth_template == 0 and depth_link == 0:
            return i
        i += 1
    return None


def split_template_params(body: str) -> dict[str, str]:
    """模板内文 → 参数表(顶层 | 分段,重复参数取先出现的,MediaWiki 语义)。"""
    params: dict[str, str] = {}
    for seg in _split_top_level(body, '|'):
        eq = _find_param_eq(seg)
        if eq is None:
            continue
        key = seg[:eq].strip()
        if key and key not in params:
            params[key] = seg[eq + 1:].strip()
    return params


def _read_template_body(text: str, start: int) -> tuple[str, int]:
    """从 text[start] 起读一个 {{ ... }} 模板,回 (内文, 结束下标);未闭合时取到文末。"""
    depth = 0
    i = start
    body_start = start + 2
    while i < len(text):
        two = text[i:i + 2]
        if two == '{{':
            depth += 1
            i += 2
            continue
        if two == '}}':
            depth -= 1
            if depth == 0:
                return text[body_start:i], i + 2
            i += 2
            continue
        i += 1
    return text[body_start:], len(text)


def find_template_instances(text: str, name: str) -> list[str]:
    """找出 text 里全部 {{<name> ...}} 模板实例的内文,按出现顺序。

    嵌套在同类实例(父实例的剧情参数里套子实例)里的也会单独收集:多轮、带分支的事件
    靠这个平铺出全部层级的选项,重复标题由 _merge_duplicate_options 合并。
    """
    instances: list[str] = []
    opener = '{{' + name
    start = 0
    while True:
        idx = text.find(opener, start)
        if idx < 0:
            return instances
        after = idx + len(opener)
        if after < len(text) and text[after] not in ('|', '}', '\n', '\r', ' ', '\t'):
            start = after  # 同名前缀的其他模板(如 模拟宇宙事件20),跳过
            continue
        body, _end = _read_template_body(text, idx)
        instances.append(body)
        start = idx + 2


def _icon_label(inner: str) -> str:
    """图标模板内文 → 图标名(取第一个非「小」、非命名参数的位置参数)。"""
    for part in inner.split('|'):
        part = part.strip()
        if not part or part == '小' or '=' in part:
            continue
        return part
    return ''


def clean_wiki_text(raw: str) -> str:
    """事件页字段 wikitext → 纯文本(悬停提示去除,颜色/图标/链接/粗体模板还原,残余模板删除)。"""
    text = _INFO_RE.sub('', raw)
    text = _COLOR_RE.sub(r'\1', text)

    def _repl_icon(m: re.Match) -> str:
        label = _icon_label(m.group(1))
        # 页面常写「{{图标|小|银枝}}银枝」(模板渲染的名字后编辑者又写了名字),留后缀去模板防重复
        if label and text[m.end():].startswith(label):
            return ''
        return label

    text = _ICON_RE.sub(_repl_icon, text)
    text = _WIKI_LINK_RE.sub(r'\1', text)
    text = re.sub(r"'''([^']*)'''", r'\1', text)
    text = re.sub(r"''([^']*)''", r'\1', text)
    text = text.replace('&nbsp;', ' ')
    text = _TAG_RE.sub(' ', text)
    while '{{' in text:
        stripped = re.sub(r'\{\{[^{}]*\}\}', '', text)
        if stripped == text:
            break
        text = stripped
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def normalize_text(text: str) -> str:
    """标题行匹配与查重用的统一写法:去空白;去引号/星号/间隔号/省略号;全角括号冒号逗号叹号问号百分号转半角。"""
    t = re.sub(r'\s+', '', text)
    t = _ELLIPSIS_RE.sub('', t)
    t = _QUOTE_STAR_RE.sub('', t)
    return t.translate(_FULLWIDTH_RE)


def _parse_slot_key(key: str) -> tuple[str, str, str] | None:
    """「选项/内容/模式[-标签][序号]」→ (类别, 标签, 序号);不匹配回 None。

    序号 = 键尾的数字段(可空);标签 = 序号前的任意文字(可空),如
    选项1 / 选项-1(无标签) / 选项-乐园1 / 选项-乐园漫记(无序号) / 选项-千面英雄昼。
    """
    for kind in ('选项', '内容', '模式'):
        if not key.startswith(kind):
            continue
        rest = key[len(kind):]
        if not rest:
            return kind, '', ''
        if not rest.startswith('-'):
            if rest.isdigit():
                return kind, '', rest
            return None
        m = re.match(r'^(.*?)(\d*)$', rest[1:])
        return kind, m.group(1), m.group(2)
    return None


def _expand_wiki_variables(text: str) -> str:
    """展开 MediaWiki 变量:{{#vardefine:名|值}} 收集进表,{{#var:名}} 替换成值(迭代到不再变化)。

    #loop / #expr 等解析器函数与动态变量名(值里嵌 {{#var:...}})不模拟,引用它们的残余
    由 clean_wiki_text 的兜底删除处理。
    """
    variables: dict[str, str] = {}
    for m in _VARDEFINE_RE.finditer(text):
        body, _end = _read_template_body(text, m.start())
        parts = _split_top_level(body, '|')
        name = m.group(1).strip()
        if name and not _VAR_NESTED_RE.search(name) and len(parts) > 1:
            variables[name] = '|'.join(parts[1:])
    for _ in range(5):
        changed = False
        out: list[str] = []
        i = 0
        while i < len(text):
            idx = text.find('{{#var:', i)
            if idx < 0:
                out.append(text[i:])
                break
            out.append(text[i:idx])
            body, end = _read_template_body(text, idx)
            name = body.strip()
            if name in variables:
                out.append(variables[name])
                changed = True
            else:
                out.append(text[idx:end])
            i = end
        text = ''.join(out)
        if not changed:
            break
    return text


def _merge_duplicate_options(options: list[dict]) -> list[dict]:
    """同一事件里统一写法后标题行相同的选项合并成一条(匹配只用标题行,同标题运行时分不出先后)。

    desc 不同用「 / 」并列拼接、和已拼进去的一字不差的只拼一次(BWIKI 页面汇总字段同款写法),
    modes 取并集,idx 重排为 1 起的快照。
    """
    merged: list[dict] = []
    by_key: dict[str, dict] = {}
    desc_parts: dict[str, list[str]] = {}
    for opt in options:
        key = normalize_text(opt['title'])
        if not key:
            merged.append(opt)
            continue
        seen = by_key.get(key)
        if seen is None:
            by_key[key] = opt
            merged.append(opt)
            desc_parts[key] = [opt['desc']] if opt['desc'] else []
            continue
        parts = desc_parts[key]
        if opt['desc'] and opt['desc'] not in parts:
            parts.append(opt['desc'])
            seen['desc'] = ' / '.join(parts)
        for mode in opt['modes']:
            if mode not in seen['modes']:
                seen['modes'].append(mode)
    for n, opt in enumerate(merged, start=1):
        opt['idx'] = n
    return merged


def _choose_variant(variants: dict[tuple[str, str], str]) -> str | None:
    """一个槽位里按 乐园漫记 > 人间喜剧与千面英雄共享 > 千面英雄 > 基础(无标注) 挑变体,回标签;没命中回 None。

    只收差分宇宙口径:模式不含任何差分宇宙赛季的变体(模拟宇宙/寰宇蝗灾/黄金与机械等)跳过;
    基础变体(无标签、无模式标注 = 页面未细分,适用全部模式)在带标签变体全部落空后兜底;
    写了模式却不含任何差分宇宙赛季的基础变体同样不选。
    模式值里的页面源码注释先去掉再判断。
    """
    for tags in _VARIANT_PRIORITY[:-1]:
        for (tag, kind) in variants:
            if kind != '选项':
                continue
            # 页面源码残余的注释不是变体标签,注释里的赛季名不参与判断
            mode = _HTML_COMMENT_RE.sub('', variants.get((tag, '模式'), ''))
            if not mode or not any(s in mode for s in SEASONS_KNOWN):
                continue
            if all(t in mode for t in tags):
                return tag
    base = variants.get(('', '选项'), '')
    if not base:
        return None
    base_mode = _HTML_COMMENT_RE.sub('', variants.get(('', '模式'), ''))
    if base_mode and not any(s in base_mode for s in SEASONS_KNOWN):
        return None
    return ''


def _pick_slot_options(params: dict[str, str]) -> list[dict]:
    """一个选项模板实例 → 乐园漫记口径的选项集(title/desc/modes)。

    槽位按「选项[-标签][序号]」的序号分组,无序号的槽位排最后;每槽按 _choose_variant 挑一个变体。
    """
    slots: dict[str, dict[tuple[str, str], str]] = {}
    for key, raw in params.items():
        parsed = _parse_slot_key(key)
        if parsed is None:
            continue
        kind, tag, num = parsed
        slots.setdefault(num, {})[(tag, kind)] = raw
    ordered_nums = sorted(slots, key=lambda x: (0, int(x)) if x else (1, 0))
    options: list[dict] = []
    for num in ordered_nums:
        variants = slots[num]
        tag = _choose_variant(variants)
        if tag is None:
            continue
        title = clean_wiki_text(variants.get((tag, '选项'), ''))
        if not title:
            continue
        desc = clean_wiki_text(variants.get((tag, '内容'), ''))
        modes_raw = variants.get((tag, '模式'), '')
        # 页面源码残余的 HTML 注释不是变体标签,切分前先去掉
        modes = [x.strip() for x in _HTML_COMMENT_RE.sub('', modes_raw).split('、') if x.strip()]
        options.append({'title': title, 'desc': desc or None, 'modes': modes})
    return options


def parse_event_wikitext(page_title: str, wikitext: str) -> dict | None:
    """事件页 wikitext → 事件基本信息(name/category/version)与平铺的乐园漫记口径选项;没有事件模板回 None。

    只解析页面里第一个事件模板实例的选项,页面出现多个实例时其余实例的选项不会收进来;
    先展开页面级 MediaWiki 变量再找模板;多轮、带分支的事件平铺成一个选项列表,
    统一写法后标题行相同的选项合并(见 _merge_duplicate_options)。
    """
    instances = find_template_instances(_expand_wiki_variables(wikitext), _EVENT_TEMPLATE)
    if not instances:
        return None
    params = split_template_params(instances[0])
    options: list[dict] = []
    for template_name in _OPT_TEMPLATES:
        for body in find_template_instances(instances[0], template_name):
            options.extend(_pick_slot_options(split_template_params(body)))
    return {
        'name': clean_wiki_text(params.get('名称', '')) or page_title,
        'category': clean_wiki_text(params.get('类型', '')) or None,
        'version': clean_wiki_text(params.get('实装版本', '')) or None,
        'options': _merge_duplicate_options(options),
    }


def build_events(raw: dict, pages: dict[str, str]) -> list[dict]:
    """SMW 事件结果 + 事件页源码 → 事件表(不含覆盖表,id 未赋)。

    raw: fetch 的 SMW ask 结果(页面名 → printouts),提供 名称/赛季/类型索引;
    pages: 事件页源码,键 = safe_filename(页面名),值 = wikitext;缺页打印警告并跳过。
    """
    entries: list[dict] = []
    for page_title, row in raw.items():
        p = row.get('printouts', {})
        wikitext = pages.get(safe_filename(page_title), '')
        parsed = parse_event_wikitext(page_title, wikitext)
        if parsed is None:
            print(f'警告: 事件页源码缺失或没有事件模板,已跳过 {page_title}')
            continue
        entries.append({
            'name': _first(p.get('名称')) or parsed['name'],
            'category': parsed['category'],
            'version': parsed['version'],
            'seasons': [s for s in _as_list(p.get('模式')) if s in SEASONS_KNOWN],
            'source': 'bwiki',
            'options': [{'idx': n, **opt, 'source': 'bwiki', 'bwiki_text': None}
                        for n, opt in enumerate(parsed['options'], start=1)],
        })
    return entries


def apply_event_overrides(events: list[dict], overrides: dict) -> list[str]:
    """把手维护覆盖表合进事件表,回问题清单(定位对不上/与 BWIKI 重名,由 validate 汇总后不写盘)。

    add_events 补录整个事件(BWIKI 没词条或按赛季查不到,source=manual);
    add_options 给已有事件补 BWIKI 页面漏收的选项(source=manual,排在已有选项后面);
    edit_options 改一条选项的文字(实机口径,source=override,bwiki_text 留 BWIKI 原文)。
    定位与查重都按 normalize_text 的统一写法比对。
    """

    def find_event(name: str) -> dict | None:
        key = normalize_text(name)
        for e in events:
            if normalize_text(e['name']) == key:
                return e
        return None

    problems: list[str] = []
    for item in overrides.get('add_events') or []:
        name = item.get('name') or ''
        if not name:
            problems.append('覆盖表: 补录事件缺名称')
            continue
        if find_event(name) is not None:
            problems.append(f'覆盖表: 补录事件与已有事件重名 {name}')
            continue
        options: list[dict] = []
        for opt in item.get('options') or []:
            title = opt.get('title') or ''
            if not title:
                problems.append(f'覆盖表: 补录事件 {name} 有空标题行')
                continue
            options.append({
                'title': title,
                'desc': opt.get('desc') or None,
                'modes': [str(m) for m in (opt.get('modes') or [])],
            })
        events.append({
            'name': name,
            'category': item.get('category') or None,
            'version': item.get('version') or None,
            'seasons': [str(s) for s in (item.get('seasons') or [])],
            'source': 'manual',
            'options': [{'idx': n, **opt, 'source': 'manual', 'bwiki_text': None}
                        for n, opt in enumerate(options, start=1)],
        })

    for item in overrides.get('add_options') or []:
        event = find_event(item.get('event') or '')
        if event is None:
            problems.append(f'覆盖表: 补选项定位不到事件 {item.get("event")}')
            continue
        title = item.get('title') or ''
        if not title:
            problems.append(f'覆盖表: 补选项 {event["name"]} 标题行为空')
            continue
        event['options'].append({
            'idx': len(event['options']) + 1,
            'title': title,
            'desc': item.get('desc') or None,
            'modes': [str(m) for m in (item.get('modes') or [])],
            'source': 'manual',
            'bwiki_text': None,
        })

    for item in overrides.get('edit_options') or []:
        event = find_event(item.get('event') or '')
        if event is None:
            problems.append(f'覆盖表: 改文字定位不到事件 {item.get("event")}')
            continue
        want = normalize_text(item.get('bwiki_title') or '')
        target = None
        for opt in event['options']:
            if normalize_text(opt['title']) == want:
                target = opt
                break
        if target is None:
            problems.append(f'覆盖表: 改文字定位不到选项 {item.get("event")} / {item.get("bwiki_title")}')
            continue
        target['bwiki_text'] = {'title': target['title'], 'desc': target['desc']}
        target['title'] = item.get('title') or target['title']
        if item.get('desc') is not None:
            target['desc'] = item['desc']
        target['source'] = 'override'
    return problems


def sort_and_number_events(events: list[dict]) -> None:
    """事件按名称排序并赋 id(1 起的重生成稳定快照;BWIKI 事件与补录事件一起排)。"""
    events.sort(key=lambda e: e['name'])
    for idx, e in enumerate(events, start=1):
        e_full = {'id': idx, **e}
        e.clear()
        e.update(e_full)


def validate_events(events: list[dict]) -> list[str]:
    """事件表一致性校验:名称非空/不重复(统一写法)、至少 1 个选项、标题行非空、
    同一事件标题行(统一写法后)不重复、source 枚举。失败不写盘。"""
    problems: list[str] = []
    seen_names: set[str] = set()
    for e in events:
        name = e['name']
        name_key = normalize_text(name)
        if not name.strip():
            problems.append('事件: 有空名称')
        elif name_key in seen_names:
            problems.append(f'事件: 名称重复(统一写法) {name}')
        seen_names.add(name_key)
        if e.get('source') not in ('bwiki', 'manual'):
            problems.append(f'事件: {name} 未知来源 {e.get("source")!r}')
        options = e.get('options') or []
        if not options:
            problems.append(f'事件: {name} 没有选项')
            continue
        seen_titles: set[str] = set()
        for opt in options:
            title = opt.get('title') or ''
            if not title.strip():
                problems.append(f'事件: {name} 有空标题行')
                continue
            title_key = normalize_text(title)
            if title_key in seen_titles:
                problems.append(f'事件: {name} 标题行重复(统一写法) {title}')
            seen_titles.add(title_key)
            if opt.get('source') not in ('bwiki', 'manual', 'override'):
                problems.append(f'事件: {name} 选项 {title} 未知来源 {opt.get("source")!r}')
    return problems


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
             masks: list[dict], events: list[dict]) -> list[str]:
    """一致性校验:编号唯一 / 名称非空 / 星级范围 / 命途枚举 / 赛季枚举 / 事件表校验。失败不写盘。"""
    problems: list[str] = []
    for key, entries in (('祝福', blessings), ('奇物', curios), ('方程', equations), ('面具', masks),
                         ('事件', events)):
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
    problems.extend(validate_events(events))
    return problems


def main() -> int:
    blessings_raw = json.loads((CACHE_DIR / 'blessings_raw.json').read_text(encoding='utf-8'))
    curios_raw = json.loads((CACHE_DIR / 'curios_raw.json').read_text(encoding='utf-8'))
    equations_raw = json.loads((CACHE_DIR / 'equations_raw.json').read_text(encoding='utf-8'))
    events_raw = json.loads((CACHE_DIR / 'events_raw.json').read_text(encoding='utf-8'))
    mask_wikitext = (CACHE_DIR / 'mask_page.wikitext').read_text(encoding='utf-8')
    pages = {p.stem: p.read_text(encoding='utf-8') for p in EVENT_PAGES_DIR.glob('*.wikitext')}
    overrides = yaml.safe_load(OVERRIDES_FILE.read_text(encoding='utf-8')) or {}

    blessings = build_blessings(blessings_raw)
    curios = build_curios(curios_raw)
    equations = build_equations(equations_raw)
    masks = parse_masks(mask_wikitext)
    for idx, m in enumerate(masks, start=1):
        m_full = {'id': idx, **m}
        m.clear()
        m.update(m_full)
    events = build_events(events_raw, pages)
    override_problems = apply_event_overrides(events, overrides)
    sort_and_number_events(events)
    print(f'祝福 {len(blessings)} / 奇物 {len(curios)} / 方程 {len(equations)} / '
          f'面具 {len(masks)} / 事件 {len(events)}')

    problems = validate(blessings, curios, equations, masks, events) + override_problems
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
    write_data('event.json', 'events', events)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
