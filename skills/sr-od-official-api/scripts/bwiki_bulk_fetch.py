"""BWIKI 批量取表：把整个名单的 BWIKI 页面源码用很少几次请求取回来，按 wiki 自己的
小模板批量渲染成每页一张小表，再用项目现成的解析函数解析，可与本机真实页面缓存逐页比对。

什么时候用：要一次拿到很多页的时候（做全量核对、整名单刷新；全量 171 把光锥 + 94 个
角色共 10 次请求左右、一两分钟）。平时查一两条不用它：运行时的 cone_lookup /
character_lookup 会自己按需取并缓存。

做法概要：
    1. action=query 按 50 个标题一批取页面源码（接口对 titles 参数硬限 50 个，GET 和
       POST 一样，超了回 toomanyvalues 错误；POST 逐批发目前没被限流。响应里
       query.pages 每项的 revisions[0].slots.main.* 是源码，页不存在时没有 revisions）。
    2. 拼小表源码：光锥页把 |晋阶材料=、|命途材料=、|稀有度= 三个参数代入「模板:光锥图鉴」
       截出的两张小表段（晋阶材料表 + 升级材料表）；角色页按「模板:角色图鉴/技能」的变量
       定义行拼（名称、稀有度、晋阶系列材料、周本材料照取，命途、命途材料取最后一个非空
       值，参数值里的 HTML 注释去掉；名称是「开拓者」而稀有度为空时按 4 星算）。
    3. action=parse 把一批小表源码每页前面放一行 <div id="od-sep-序号"></div> 拼成一段，
       一次渲染；单次返回约 200 万字符封顶，脚本按每页小表的实测大小估算分批，渲染结果
       按同样的分隔标记切开，每段就是那一页的小表。
    4. parse_bwiki_cone_ascension（光锥）/ parse_bwiki_trace_materials（角色）解析每页小表。

请求数与限流：全部用 POST。BWIKI 对短时间连续请求限流（HTTP 567）：GET 持续每个
10 分钟 5 次连发近 5 小时没被拦，更快的节奏发到第 5 到第 14 个就被拦过；POST 目前没被
拦，原因没查清，不要当成 POST 不限流。遇到 HTTP 567 脚本立刻停（退出码 3）：已取到的
都在 --out 目录里，过一会儿原命令重跑会接着做；脚本不做自动重试。接口参数类报错
（如 titles 超过 50 个回 toomanyvalues）不是限流，按取数失败停下（退出码 4）。

用法（在主仓根目录跑）：
    uv run python skills/sr-od-official-api/scripts/bwiki_bulk_fetch.py --kind cone --out <结果目录> [选项]
    uv run python skills/sr-od-official-api/scripts/bwiki_bulk_fetch.py --kind character --out <结果目录> [选项]

参数：
    --kind cone|character   必填。cone = 光锥晋阶材料小表；character = 角色行迹材料小表
    --out 目录              必填。落 sources.json（标题 → 源码）、rendered/<标题>.html
                            （每页小表）、parsed.json（标题 → 解析结果，解析不出为 null）、
                            report.json（请求数与逐页比对结果）；光锥另有
                            cone_template_section.txt（小表段，取一次以后复用）。
                            同一目录重复跑会接着做：源码已取过的标题不再取，已渲染过的
                            不再渲染。
    --names 名称1,名称2     自给名单（逗号分隔）。不给用默认：光锥取
                            assets/game_data/light_cone/light_cones.json 里全部光锥名；
                            角色取名单里会去查 BWIKI 的页面标题（形态名经 BWIKI_TITLE_OVERRIDES
                            换算后去重，与 character_service.py 的 find_trace_materials 同一口径）
    --names-file 文件       自给名单文件（一行一个标题），与 --names 二选一
    --compare-pages 目录    真实页面缓存目录，逐页比解析结果。文件名 bwiki_<标题>.html
                            或 <标题>.html 都认（光锥缓存用前一种，角色缓存用后一种）
    --sleep 秒              两次请求之间的间隔，默认 3 秒
    --replay                不联网。只读 --out 里已经落盘的小表，重新解析、比对
    --refresh-template      光锥跑法下强制重取「模板:光锥图鉴」的小表段（默认 --out 里
                            已有 cone_template_section.txt 就复用，不发请求）

退出码：0 成功；3 被 BWIKI 限流（HTTP 567）；4 请求或接口报错；2 参数不对。
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from sr_od.services.wiki_parser import (
    parse_bwiki_cone_ascension,
    parse_bwiki_trace_materials,
)

sys.stdout.reconfigure(encoding="utf-8")

API_URL = "https://wiki.biligame.com/sr/api.php"
USER_AGENT = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
REPO_ROOT = Path(__file__).resolve().parents[3]

# 渲染单次返回约 200 万字符封顶；每页小表的实测大小（光锥约 2.2 万字符、角色约 2 万字符）。
# 按它估算每批页数：全量角色 94 页一批放得下，全量光锥 171 页分两批
RENDER_RESPONSE_CAP = 2_000_000
RENDERED_PER_PAGE_ESTIMATE: dict[str, int] = {"cone": 23_000, "character": 21_000}

# 接口对 titles 参数的硬限制：每请求最多 50 个标题，GET 和 POST 一样，超了回 toomanyvalues
SOURCE_TITLES_PER_REQUEST = 50

# BWIKI 页面标题与名单中文名写法不一样的条目；与 character_service.py 的
# BWIKI_TITLE_OVERRIDES 保持一致，那边改了这边要跟着改
BWIKI_TITLE_OVERRIDES: dict[str, str] = {
    "开拓者·同谐": "开拓者•同谐",
    "开拓者·欢愉": "开拓者•欢愉",
    "仙舟三月七": "三月七•巡猎",
}

REQUEST_COUNT = 0


class RateLimitedError(Exception):
    """BWIKI 限流（HTTP 567）。"""


class FetchFailedError(Exception):
    """除限流外的取数失败：连接、HTTP 状态、响应体或接口报错。"""


def api_post(params: dict, sleep_seconds: float, timeout_seconds: int = 180) -> dict:
    """向 BWIKI api.php 发一次 POST 表单请求；本次不是第一次请求时先睡 sleep_seconds。"""
    global REQUEST_COUNT
    if REQUEST_COUNT:
        time.sleep(sleep_seconds)
    REQUEST_COUNT += 1
    request = urllib.request.Request(
        API_URL,
        data=urllib.parse.urlencode(params).encode("utf-8"),
        headers=USER_AGENT,
        method="POST",
    )
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        print(f"  [第 {REQUEST_COUNT} 次请求] HTTP {exc.code}")
        if exc.code == 567:
            raise RateLimitedError() from exc
        raise FetchFailedError(f"HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise FetchFailedError(f"连接失败：{exc.reason}") from exc
    print(f"  [第 {REQUEST_COUNT} 次请求 {time.strftime('%H:%M:%S')}] "
          f"{time.time() - started:.2f}s，{len(raw)} 字符")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise FetchFailedError(f"响应不是合法 JSON：{exc}") from exc


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def fetch_sources(titles: list[str], out_file: Path, sleep_seconds: float) -> tuple[dict, list[str]]:
    """批量取页面源码并落盘 sources.json，返回（源码表, BWIKI 上不存在的标题）。
    已有非空源码的标题不再取；每 50 个标题一批（接口硬限），每批落一次盘，被限流时
    已取到的不丢；一页不存在时响应里没有 revisions，源码记空串。"""
    sources: dict[str, str] = load_json(out_file)
    pending = [t for t in titles if not sources.get(t)]
    for start in range(0, len(pending), SOURCE_TITLES_PER_REQUEST):
        chunk = pending[start:start + SOURCE_TITLES_PER_REQUEST]
        data = api_post({
            "action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
            "titles": "|".join(chunk), "redirects": "1", "format": "json",
        }, sleep_seconds)
        if data.get("error"):
            raise FetchFailedError("接口报错：" + json.dumps(data["error"], ensure_ascii=False)[:300])
        if data.get("warnings"):
            print("  接口警告:", json.dumps(data["warnings"], ensure_ascii=False)[:300])
        query = data.get("query") or {}
        normalized = {r["from"]: r["to"] for r in (query.get("normalized") or [])}
        redirects = {r["from"]: r["to"] for r in (query.get("redirects") or [])}
        pages: dict[str, str] = {}
        for page in (query.get("pages") or {}).values():
            revisions = page.get("revisions")
            pages[page.get("title", "")] = revisions[0]["slots"]["main"].get("*", "") if revisions else ""
        for title in chunk:
            key = redirects.get(normalized.get(title, title), normalized.get(title, title))
            sources[title] = pages.get(key, "")
        out_file.write_text(json.dumps(sources, ensure_ascii=False), encoding="utf-8")
    return sources, [t for t in titles if not sources.get(t)]


def wiki_param(wikitext: str, name: str) -> str:
    """取模板参数第一个值并去掉 HTML 注释；参数不存在时是空串。"""
    matched = re.search(r"\n\s*\|" + re.escape(name) + r"\s*=\s*([^\n]*)", wikitext)
    if not matched:
        return ""
    return re.sub(r"<!--.*?-->", "", matched.group(1)).strip()


def wiki_param_last(wikitext: str, name: str) -> str:
    """取模板参数最后一个非空的值：命途和命途材料在「角色图鉴」里可能留空，
    在技能模板里才是全的。"""
    values = [re.sub(r"<!--.*?-->", "", m.group(1)).strip()
              for m in re.finditer(r"\n\s*\|" + re.escape(name) + r"\s*=\s*([^\n]*)", wikitext)]
    values = [v for v in values if v]
    return values[-1] if values else ""


def cut_cone_template_section(template_source: str) -> str:
    """「模板:光锥图鉴」源码 → 小表段：从「==晋阶材料==」那一行之后到最后一个「|}」，
    晋阶材料表和升级材料表都在里面。"""
    lines = template_source.split("\n")
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == "==晋阶材料==") + 1
        end = max(i for i in range(start, len(lines)) if lines[i].strip() == "|}") + 1
    except (StopIteration, ValueError) as exc:
        raise FetchFailedError("「模板:光锥图鉴」的源码里找不到「==晋阶材料==」或「|}」，截不出小表段") from exc
    return "\n".join(lines[start:end])


def fetch_cone_template_section(out_file: Path, sleep_seconds: float, refresh: bool) -> str:
    """取「模板:光锥图鉴」的小表段：--out 里已有就复用，--refresh-template 才重新取。"""
    if out_file.exists() and not refresh:
        return out_file.read_text(encoding="utf-8")
    data = api_post({
        "action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
        "titles": "模板:光锥图鉴", "redirects": "1", "format": "json",
    }, sleep_seconds)
    if data.get("error"):
        raise FetchFailedError("接口报错：" + json.dumps(data["error"], ensure_ascii=False)[:300])
    source = ""
    for page in ((data.get("query") or {}).get("pages") or {}).values():
        revisions = page.get("revisions")
        if revisions:
            source = revisions[0]["slots"]["main"].get("*", "")
            break
    if not source:
        raise FetchFailedError("没有取到「模板:光锥图鉴」的源码（页不存在或没有修订）")
    section = cut_cone_template_section(source)
    out_file.write_text(section, encoding="utf-8")
    return section


def build_cone_snippet(section: str, source: str) -> str:
    """光锥页源码 → 这页的小表源码：把小表段里的三个占位参数换成这一页的参数值。"""
    snippet = section
    for key in ("晋阶材料", "命途材料", "稀有度"):
        snippet = snippet.replace("{{{" + key + "|}}}", wiki_param(source, key))
    return snippet


def build_character_snippet(source: str, page_title: str) -> str:
    """角色页源码 → 这页的小表源码：「模板:角色图鉴/技能」里定义变量的几行加最后那张
    表的调用，行顺序不能变；开头的锚点 div 是解析函数找表用的，不能省。"""
    name = wiki_param(source, "名称") or page_title
    rarity = wiki_param(source, "稀有度") or ("4星" if name == "开拓者" else "")
    series_material = wiki_param(source, "晋阶系列材料")
    weekly_material = wiki_param(source, "周本材料")
    path_material = wiki_param_last(source, "命途材料")
    path_cn = wiki_param_last(source, "命途")
    define = "{{#vardefine:%s|%s}}"
    return (
        '<div id="技能晋阶材料"></div>\n'
        + define % ("名称", name) + "\n"
        + define % ("稀有度", rarity) + "\n"
        + define % ("晋阶系列材料", series_material) + "\n"
        + define % ("周本材料", weekly_material) + "\n"
        + "{{#vardefine:晋阶材料4|{{系列材料名|{{#var:晋阶系列材料}}|4}}}}\n"
        + "{{#vardefine:晋阶材料3|{{系列材料名|{{#var:晋阶系列材料}}|3}}}}\n"
        + "{{#vardefine:晋阶材料2|{{系列材料名|{{#var:晋阶系列材料}}|2}}}}\n"
        + "{{#vardefine:命途材料4|{{系列材料名|" + path_material + "|4}}}}\n"
        + "{{#vardefine:命途材料3|{{系列材料名|" + path_material + "|3}}}}\n"
        + "{{#vardefine:命途材料2|{{系列材料名|" + path_material + "|2}}}}\n"
        + "{{角色/行迹晋阶|" + path_cn + "}}\n"
    )


def render_batches(titles: list[str], snippets: list[str], kind: str, render_title: str,
                   rendered_dir: Path, sleep_seconds: float) -> tuple[dict[str, str], list[str]]:
    """批量渲染小表源码：每批一次请求，渲染完一批立刻把这一批的小表落盘（被限流时
    已渲染的不丢）。返回（标题 → 小表 HTML, 分隔标记没找到的标题）。"""
    rendered: dict[str, str] = {}
    marks_missing: list[str] = []
    mark_base = 0
    batch_size = max(1, RENDER_RESPONSE_CAP // RENDERED_PER_PAGE_ESTIMATE[kind])
    for start in range(0, len(titles), batch_size):
        batch_titles = titles[start:start + batch_size]
        batch_snippets = snippets[start:start + batch_size]
        marks = [f'<div id="od-sep-{mark_base + i}"></div>' for i in range(len(batch_titles))]
        mark_base += len(batch_titles)
        text = "".join(mark + "\n" + snippet + "\n"
                       for mark, snippet in zip(marks, batch_snippets, strict=True))
        # 渲染一批最多约 200 万字符，服务端比取源码慢，给更长的读超时
        data = api_post({
            "action": "parse", "prop": "text", "contentmodel": "wikitext", "title": render_title,
            "text": text, "format": "json", "disableeditsection": "1", "disabletoc": "1",
        }, sleep_seconds, timeout_seconds=300)
        if data.get("error"):
            raise FetchFailedError("渲染接口报错：" + json.dumps(data["error"], ensure_ascii=False)[:300])
        if data.get("warnings"):
            print("  接口警告:", json.dumps(data["warnings"], ensure_ascii=False)[:300])
        html = ((data.get("parse") or {}).get("text") or {}).get("*", "") or ""
        positions = [html.find(mark) for mark in marks]
        print(f"  这一批 {len(batch_titles)} 页，渲染出 {len(html)} 字符，"
              f"分隔标记没找到 {sum(1 for pos in positions if pos < 0)} 个")
        for i, pos in enumerate(positions):
            if pos < 0:
                marks_missing.append(batch_titles[i])
                continue
            end = positions[i + 1] if i + 1 < len(positions) else len(html)
            segment = html[pos:end]
            rendered[batch_titles[i]] = segment
            (rendered_dir / f"{batch_titles[i]}.html").write_text(segment, encoding="utf-8")
    return rendered, marks_missing


def default_names(kind: str) -> list[str]:
    """名单不给时的默认名单：光锥 = 光锥名单里全部名字；角色 = 会去查 BWIKI 的页面标题
    （形态名经 BWIKI_TITLE_OVERRIDES 换算后去重）。都保持名单顺序、去重。"""
    if kind == "cone":
        roster = json.loads(
            (REPO_ROOT / "assets/game_data/light_cone/light_cones.json").read_text(encoding="utf-8"))
        names = [entry["name"] for entry in roster]
    else:
        roster = json.loads(
            (REPO_ROOT / "assets/game_data/character/characters.json").read_text(encoding="utf-8"))
        names = []
        for entry in roster:
            cn = entry["cn"]
            form = cn[:-2] if cn.endswith("·男") or cn.endswith("·女") else cn
            names.append(BWIKI_TITLE_OVERRIDES.get(form, form))
    deduped: list[str] = []
    seen: set[str] = set()
    for name in names:
        if name not in seen:
            seen.add(name)
            deduped.append(name)
    return deduped


def read_name_list(args: argparse.Namespace) -> list[str]:
    """--names（逗号分隔）或 --names-file（一行一个标题）→ 去重名单。"""
    raw = args.names.split(",") if args.names else Path(args.names_file).read_text(encoding="utf-8").splitlines()
    deduped: list[str] = []
    seen: set[str] = set()
    for name in (item.strip() for item in raw):
        if name and name not in seen:
            seen.add(name)
            deduped.append(name)
    return deduped


def parse_rendered(kind: str, titles: list[str], rendered_dir: Path,
                   parsed_file: Path) -> tuple[dict, list[str], int]:
    """解析 rendered/ 里已经落盘的小表，结果并入 parsed.json 落盘。
    返回（本轮各标题的解析结果, 解析不出的标题, 本轮解析页数）；没落盘小表的标题跳过。"""
    parsed_all: dict = load_json(parsed_file)
    results: dict = {}
    parse_failed: list[str] = []
    for title in titles:
        page_file = rendered_dir / f"{title}.html"
        if not page_file.exists():
            continue
        result = (parse_bwiki_cone_ascension(page_file.read_text(encoding="utf-8")) if kind == "cone"
                  else parse_bwiki_trace_materials(page_file.read_text(encoding="utf-8")))
        results[title] = result
        parsed_all[title] = result if result else None
        if not result:
            parse_failed.append(title)
    parsed_file.write_text(json.dumps(parsed_all, ensure_ascii=False, indent=1), encoding="utf-8")
    return results, parse_failed, len(results)


def find_real_page(compare_dir: Path, title: str) -> Path | None:
    """真实页面缓存文件：bwiki_<标题>.html 或 <标题>.html，两种命名都认。"""
    for name in (f"bwiki_{title}.html", f"{title}.html"):
        candidate = compare_dir / name
        if candidate.exists():
            return candidate
    return None


def compare_with_real(kind: str, titles: list[str], results: dict,
                      compare_dir: Path) -> dict:
    """逐页比解析结果：和真实页面一样 / 不一样（附两边解析值）/ 没有真实页面可比。"""
    same: list[str] = []
    diff: list[dict] = []
    no_real_page: list[str] = []
    for title in titles:
        if title not in results:
            continue
        real_file = find_real_page(compare_dir, title)
        if real_file is None:
            no_real_page.append(title)
            continue
        real_text = real_file.read_text(encoding="utf-8")
        real_result = (parse_bwiki_cone_ascension(real_text) if kind == "cone"
                       else parse_bwiki_trace_materials(real_text))
        if results[title] == real_result:
            same.append(title)
        else:
            diff.append({"title": title, "bulk": results[title], "real": real_result})
    return {"same": same, "diff": diff, "no_real_page": no_real_page}


def finish(out_dir: Path, compare_pages: str, titles: list[str], results: dict,
           parse_failed: list[str], marks_missing: list[str], report: dict) -> int:
    """逐页比对（给了 --compare-pages 才做）、落 report.json、屏幕上收尾汇报。"""
    if compare_pages:
        compare = compare_with_real(report["kind"], titles, results, Path(compare_pages))
        report["compare"] = compare
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print("=== 结果 ===")
    if marks_missing:
        print(f"渲染时分隔标记没找到 {len(marks_missing)} 页（这批没有落盘小表）：{marks_missing[:10]}")
    print(f"解析 {len(results)} 页，解析不出 {len(parse_failed)} 页")
    if parse_failed:
        print(f"  解析不出：{parse_failed}")
    compare = report.get("compare")
    if compare is None:
        print("没有给 --compare-pages，没做逐页比对")
    else:
        print(f"逐页比对：和真实页面一样 {len(compare['same'])}；不一样 {len(compare['diff'])}；"
              f"没有真实页面可比 {len(compare['no_real_page'])}")
        for item in compare["diff"]:
            print(f"  不一样「{item['title']}」批量={json.dumps(item['bulk'], ensure_ascii=False)[:400]}")
            print(f"          真实={json.dumps(item['real'], ensure_ascii=False)[:400]}")
        if compare["no_real_page"]:
            print(f"  没有真实页面可比：{compare['no_real_page']}")
    print(f"这次发了 {REQUEST_COUNT} 次请求；report.json 在 {out_dir / 'report.json'}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="BWIKI 批量取表（全量核对用），用法与限流注意事项见脚本文件头说明")
    parser.add_argument("--kind", required=True, choices=["cone", "character"],
                        help="cone=光锥晋阶材料小表；character=角色行迹材料小表")
    parser.add_argument("--out", required=True, help="结果目录")
    parser.add_argument("--names", default="", help="自给名单，逗号分隔")
    parser.add_argument("--names-file", default="", help="自给名单文件，一行一个标题")
    parser.add_argument("--compare-pages", default="", help="真实页面缓存目录，逐页比解析结果")
    parser.add_argument("--sleep", type=float, default=3.0, help="两次请求间隔秒数，默认 3")
    parser.add_argument("--replay", action="store_true", help="不联网，只重读 --out 里已落盘的小表")
    parser.add_argument("--refresh-template", action="store_true",
                        help="光锥跑法下强制重取「模板:光锥图鉴」的小表段")
    args = parser.parse_args()

    if args.names and args.names_file:
        print("--names 与 --names-file 二选一")
        return 2
    if args.replay and args.refresh_template:
        print("--replay 不联网，--refresh-template 用不上，两个不要同时给")
        return 2

    titles = default_names(args.kind) if not (args.names or args.names_file) else read_name_list(args)
    if not titles:
        print("名单是空的，没有可做的页")
        return 2
    out_dir = Path(args.out)
    rendered_dir = out_dir / "rendered"
    rendered_dir.mkdir(parents=True, exist_ok=True)
    sources_file = out_dir / "sources.json"
    parsed_file = out_dir / "parsed.json"

    existing_sources: dict[str, str] = load_json(sources_file)
    had_source = sum(1 for t in titles if existing_sources.get(t))
    pending_render = [t for t in titles if not (rendered_dir / f"{t}.html").exists()]
    batch_size = max(1, RENDER_RESPONSE_CAP // RENDERED_PER_PAGE_ESTIMATE[args.kind])

    print(f"=== 计划（kind={args.kind}{'，回放不联网' if args.replay else ''}）===")
    print(f"名单 {len(titles)} 页；--out 目录 {out_dir}")

    if args.replay:
        print("已落盘小表的标题逐个重读、重新解析并比对，发 0 次请求")
        results, parse_failed, _ = parse_rendered(args.kind, titles, rendered_dir, parsed_file)
        report = {"kind": args.kind, "replay": True, "requests": 0,
                  "pages": {"total": len(titles), "rendered": len(results), "parse_failed": parse_failed}}
        return finish(out_dir, args.compare_pages, titles, results, parse_failed, [], report)

    pending_source = [t for t in titles if not existing_sources.get(t)]
    source_requests = -(-len(pending_source) // SOURCE_TITLES_PER_REQUEST) if pending_source else 0
    template_requests = (1 if pending_render and (
        args.refresh_template or not (out_dir / "cone_template_section.txt").exists()) else 0)
    render_requests = -(-len(pending_render) // batch_size) if pending_render else 0
    plan_requests = source_requests + template_requests + render_requests
    print(f"已取源码 {had_source} 页、待取 {len(pending_source)} 页；"
          f"已渲染 {len(titles) - len(pending_render)} 页、待渲染 {len(pending_render)} 页")
    print(f"打算发 {plan_requests} 次请求（源码 {source_requests}"
          f" + 模板 {template_requests} + 渲染 {render_requests}），全部 POST，间隔 {args.sleep} 秒")

    sources, missing_pages = fetch_sources(titles, sources_file, args.sleep)
    if missing_pages:
        print(f"名单里有 {len(missing_pages)} 页在 BWIKI 上不存在，不渲染：{missing_pages[:10]}")

    section = ""
    if args.kind == "cone" and pending_render:
        section = fetch_cone_template_section(
            out_dir / "cone_template_section.txt", args.sleep, args.refresh_template)

    snippets: list[str] = []
    render_titles: list[str] = []
    for title in pending_render:
        source = sources.get(title) or ""
        if not source:
            continue
        snippets.append(build_cone_snippet(section, source) if args.kind == "cone"
                        else build_character_snippet(source, title))
        render_titles.append(title)
    if render_titles:
        render_title = next(t for t in titles if sources.get(t))
        rendered, marks_missing = render_batches(
            render_titles, snippets, args.kind, render_title, rendered_dir, args.sleep)
    else:
        rendered, marks_missing = {}, []

    results, parse_failed, _ = parse_rendered(args.kind, titles, rendered_dir, parsed_file)
    report = {
        "kind": args.kind, "replay": False, "requests": REQUEST_COUNT,
        "pages": {
            "total": len(titles),
            "source_had": had_source,
            "source_fetched_now": len(titles) - had_source - len(missing_pages),
            "source_missing": missing_pages,
            "rendered_now": len(rendered),
            "render_mark_missing": marks_missing,
            "parse_failed": parse_failed,
        },
    }
    return finish(out_dir, args.compare_pages, titles, results, parse_failed, marks_missing, report)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RateLimitedError:
        print("被限流了（HTTP 567），已取到的都在 --out 目录里，过一会儿原命令重跑会接着做")
        sys.exit(3)
    except FetchFailedError as exc:
        print(f"取数失败，停下：{exc}")
        sys.exit(4)
