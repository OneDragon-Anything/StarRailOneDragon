"""拉取差分宇宙游戏数据的 BWIKI 缓存(祝福/奇物/方程/面具/事件),产出 build_div_uni_data.py 的输入。

接口依据 BWIKI(wiki.biligame.com/sr, MediaWiki + Semantic MediaWiki,免登录):
  1. SMW ask 查询(效果原文是 HTML,含悬停提示与隐藏块,由 build 侧清洗):
     [[分类:祝福]][[模式::差分宇宙]] / [[分类:奇物]][[模式::差分宇宙]] / [[分类:方程]]
     [[分类:事件]][[模式::乐园漫记]](事件的选项原文在各页面源码里,见下条)
  2. 逐页抓 wikitext 源码:面具直接抓「面具一览」;事件按上一步查到的页面名单逐页抓,
     存到 events/ 子目录,文件名经 _safe_filename 转换(build 侧用同一规则找回)。
  官方 wiki(国际服 HoYoWiki menu 155/148/156/154+184)有同域的条目索引但效果原文不全,
  取数口径与取舍见 build_div_uni_data.py 文件头与 SKILL.md「游戏数据」节。

产出(拉取缓存,统一落 .debug/game_data/div_uni/wiki/,消费方 = build_div_uni_data.py):
  blessings_raw.json / curios_raw.json / equations_raw.json / events_raw.json
                                                              (SMW ask 原始返回的 results)
  mask_page.wikitext                                          (面具一览页面源码)
  events/<安全页面名>.wikitext                                 (逐个事件页面源码)
  fetched_at.txt                                              (本次拉取时间,重跑前先看日期防用过期缓存)

限流防护:BWIKI 连续请求会被拦(HTTP 567,分钟级冷却),请求之间停顿,失败退避重试。
项目根目录运行(4 次 ask + 约 75 个事件页 + 1 个面具页,间隔 3 秒,约 5 分钟):
    uv run python skills/sr-od-dev-div-uni/scripts/fetch_bwiki_div_uni.py
"""
import json
import sys
import time
from pathlib import Path

import requests

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = PROJECT_ROOT / '.debug' / 'game_data' / 'div_uni' / 'wiki'
API = 'https://wiki.biligame.com/sr/api.php'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
RETRIES = 4
REQUEST_GAP_SECONDS = 3

#: (缓存文件名, SMW 查询, 打印字段)
ASK_JOBS = [
    ('blessings_raw.json', '[[分类:祝福]][[模式::差分宇宙]]',
     '|?名称|?命途|?差分宇宙|?稀有度|?差分宇宙效果|?差分宇宙强化效果|?实装版本'),
    ('curios_raw.json', '[[分类:奇物]][[模式::差分宇宙]]',
     '|?差分宇宙|?稀有度|?类型|?差分宇宙效果|?差分宇宙强化效果|?实装版本'),
    ('equations_raw.json', '[[分类:方程]]',
     '|?名称|?稀有度|?差分宇宙|?命途1|?命途1需求|?命途2|?命途2需求|?效果|?实装版本'),
    ('events_raw.json', '[[分类:事件]][[模式::乐园漫记]]',
     '|?名称|?模式|?类型|?选项|?实装版本'),
]
MASK_PAGE = '面具一览'

_FILENAME_UNSAFE = str.maketrans({
    '\\': '＼', '/': '／', ':': '：', '*': '＊', '?': '？', '"': '＂', '<': '＜', '>': '＞', '|': '｜',
})


def safe_filename(page_title: str) -> str:
    """BWIKI 页面名 → 可作 Windows 文件名的安全名(非法字符换全角形近字;build 侧用同一函数找回)。"""
    return page_title.translate(_FILENAME_UNSAFE)


def ask(query: str, printouts: str) -> dict:
    """一次 SMW ask 查询,返回 results(页名 → printouts);失败重试到放弃。"""
    params = {'action': 'ask', 'query': query + '|limit=500' + printouts, 'format': 'json'}
    for attempt in range(RETRIES):
        try:
            resp = requests.get(API, params=params, headers={'User-Agent': UA}, timeout=120)
            payload = resp.json()
        except Exception as e:
            print(f'  请求失败(第 {attempt + 1} 次): {e}')
            time.sleep(6 * (attempt + 1))
            continue
        if 'error' in payload:
            print(f'  SMW error(第 {attempt + 1} 次): {str(payload["error"])[:160]}')
            time.sleep(6 * (attempt + 1))
            continue
        results = payload.get('query', {}).get('results', {})
        if results:
            return results
        print(f'  查询返回 0 条(第 {attempt + 1} 次),可能被限流,退避重试')
        time.sleep(6 * (attempt + 1))
    raise RuntimeError(f'SMW 查询多次失败: {query}')


def fetch_page_wikitext(title: str) -> str:
    for attempt in range(RETRIES):
        try:
            resp = requests.get(API, params={
                'action': 'parse', 'page': title, 'prop': 'wikitext', 'format': 'json'},
                headers={'User-Agent': UA}, timeout=120)
            payload = resp.json()
        except Exception as e:
            print(f'  请求失败(第 {attempt + 1} 次): {e}')
            time.sleep(6 * (attempt + 1))
            continue
        if 'parse' in payload:
            return payload['parse']['wikitext']['*']
        print(f'  parse error(第 {attempt + 1} 次): {str(payload)[:160]}')
        time.sleep(6 * (attempt + 1))
    raise RuntimeError(f'页面拉取多次失败: {title}')


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for i, (filename, query, printouts) in enumerate(ASK_JOBS):
        if i:
            time.sleep(REQUEST_GAP_SECONDS)
        results = ask(query, printouts)
        out = OUT_DIR / filename
        out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'{query} -> {len(results)} 条 -> {out.name}')
    time.sleep(REQUEST_GAP_SECONDS)
    wikitext = fetch_page_wikitext(MASK_PAGE)
    (OUT_DIR / 'mask_page.wikitext').write_text(wikitext, encoding='utf-8')
    print(f'{MASK_PAGE} -> {len(wikitext)} 字符 -> mask_page.wikitext')
    event_titles = list(json.loads((OUT_DIR / 'events_raw.json').read_text(encoding='utf-8')).keys())
    pages_dir = OUT_DIR / 'events'
    pages_dir.mkdir(parents=True, exist_ok=True)
    for i, title in enumerate(event_titles):
        if i:
            time.sleep(REQUEST_GAP_SECONDS)
        page_wikitext = fetch_page_wikitext(title)
        out = pages_dir / f'{safe_filename(title)}.wikitext'
        out.write_text(page_wikitext, encoding='utf-8')
        print(f'[{i + 1}/{len(event_titles)}] {title} -> events/{out.name}')
    (OUT_DIR / 'fetched_at.txt').write_text(time.strftime('%Y-%m-%dT%H:%M:%S'), encoding='utf-8')
    print('完成。缓存目录:', OUT_DIR)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
