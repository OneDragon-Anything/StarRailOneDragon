"""BWIKI 货币战争角色页 → ``cw_chars_bwiki_data.py`` 生成器。

用法(项目根运行;接口细节与模板结构沉淀在 sr-od-official-api 的
``references/米游社/货币战争.md``「BWIKI 货币战争角色页」节,本 docstring 只写用法):

    # 在线首跑(拉页名清单 + 批量 revisions 抓全量,快照落 .debug/):
    uv run python skills/sr-od-dev-currency-war/scripts/gen_bwiki_chars.py
    # 离线重跑(读快照,不联网):
    uv run python skills/sr-od-dev-currency-war/scripts/gen_bwiki_chars.py \
        --pages-dir .debug/game_data/currency_war/bwiki/char_pages_v入画奇航_<日期>
    # 对拍(重生成与盘上数据文件逐字对比,不一致非零退出;不写任何文件):
    uv run python skills/sr-od-dev-currency-war/scripts/gen_bwiki_chars.py \
        --check-only --pages-dir <同上快照目录>

产出:
    src/sr_od/application/currency_war/data/cw_chars_bwiki_data.py  全量直写,勿手编;
    .debug/game_data/currency_war/bwiki/char_gap_v<赛季>_<日期>.md  缺口报告(缺口分档 +
    守卫违规清单 / 无标题页名单 / 跨源锚动态尾缀警告三组人工过目信号)。

行为要点:守卫违规全量收集——单页违规记录后继续抓后续页,一轮跑完出清单,退出码非零且
不写数据文件(不产残数据);BWIKI 限流(HTTP 567)时直接报错退出、已有快照不动,冷却后
重跑。换季:改 ``SEASON_SECTION`` 常量(版本更新工序见 sr-od-dev-currency-war 的
version-update.md)。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))  # 供名册与守卫锚 import 现役注册表(cw_chars)

from sr_od.application.currency_war.data.cw_chars import CHARACTERS  # noqa: E402

API_BASE = "https://wiki.biligame.com/sr/api.php"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
PAGE_PREFIX = "货币战争/"
RETRIES = 3
FETCH_INTERVAL_SECONDS = 2.0  # 批次间隔;BWIKI 对连续单页 parse 限流(HTTP 567,冷却分钟级),改批量 revisions 后全程仅 2 批

# 当前赛季节标题(换季手工改;页面多节时取该节,无任何赛季标题的页取「历史调整」前全文)。
SEASON_SECTION = "入画奇航"
_SEASON_TITLES = frozenset({SEASON_SECTION, "零和博弈"})  # 已知赛季标题集(新季随 SEASON_SECTION 同步扩)

# 规范名 → BWIKI 页名(别名仅用于两种情形,每条挂依据,首跑守卫⑥机械复核):
# - 归一零命中:货币战争开拓者是欢愉形态(判据同 cw_char_base_skills._FORM_OVERRIDES
#   的赋能原文机制锚),BWIKI 按形态拆页、无同名页;
# - 同名词页是旧赛季形态:三月七同名页 = 费用 1 护盾旧数据(2026-12-01 实抓,与注册表
#   「师父」赋能不符),巡猎页才是当前季。
PAGE_ALIASES: dict[str, str] = {
    "开拓者": "开拓者•欢愉",
    "三月七": "三月七•巡猎",
}

# 守卫⑥出入例外:name → 组标题 → 页面技能组描述原文(2026-12-01 首跑逐字核对登记;
# BWIKI 文字与官方 config 的一字级既有出入,逐星数值不受影响)。页面改齐(与官方前缀
# 全等)后本条不再被查表,可删;页面再改 → 前缀与例外都不中 → 违规重裁。
ANCHOR_DESC_EXCEPTIONS: dict[str, dict[str, str]] = {
    "星期日": {
        "后台": "行动时，使前台单体立即行动。为前台单体恢复能量，使其成为【蒙福者】。【蒙福者】的速度提高，同时我方小队暴击伤害提高。基础【连击率】：15%。",
    },
    "万敌": {
        "前台": "伤害增幅随天赋等级大幅提高。施放【弑神登神】时临时获得生命增幅，生命上限越高受击充能越快。",
    },
    "海瑟音": {
        "前台": "施放终结技后，结界的物理持续伤害效果倍率永久提高。每次触发结界的物理持续伤害效果时，都会恢复能量。当前倍率提高：0%",
    },
    "星神★阿哈": {
        "前台": "积攒【幻月之力】，成为星神！星神★阿哈持有的【欢愉万相】也会使我方后台「欢愉」命途升格，随着费用的提高，其欢愉技可造成更多伤害且战技可提供更多增益。",
    },
}

# 间隔号三种写法(·•・)跨形态归一:比对时全部剥除(归一实测 61 规范名 = 2 别名 +
# 59 唯一命中、清单侧无撞名;接口与页名形态正本 = sr-od-official-api 的米游社/货币战争一文)。
_NAME_SEP_CHARS = "·•・"

OUT_DATA = REPO / "src" / "sr_od" / "application" / "currency_war" / "data" / "cw_chars_bwiki_data.py"
SNAP_BASE = REPO / ".debug" / "game_data" / "currency_war" / "bwiki"

# 技能组标题 → 注册表 front_back(Character.position 词汇)
_SIDE_TITLE_TO_FB = {"前台": "front", "后台": "back"}
# position → 允许的已填组标题集合(守卫④站位相容)
_POSITION_ALLOWED = {"front": ("前台",), "back": ("后台",), "common": ("前台", "后台")}

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_HEADING_RE = re.compile(r"^(=+)\s*([^=\n]+?)\s*=+\s*$", re.M)
# 跨源锚动态尾缀白名单:「当前…：…」与「基础…：…」型行(全角冒号;页面尾段的动态数值行,
# 实抓形态 = 三月七•巡猎「当前后台强度提高：0」、星期日「基础【连击率】：15%。」)。
_DYNAMIC_TAIL_LINE_RE = re.compile(r"^(?:当前|基础)[^\n]*：")
# 组标题参数名变体(页面笔误形态,如云璃页「技能组标题输出2」;单变体可确定恢复,记警告)
_TITLE_VARIANT_RE = re.compile(r"技能组标题\S*\d+$")
# 富文本剥净:已知模板由内向外替换到不动点(只匹配最内层、花括号内无更深 {{ 的已知模板,
# 防跨嵌套错配;实抓坑例 = 托帕&账账页「{{颜色|受到的{{效果说明|追加攻击}}伤害提高描述2|50%}}」,
# 贪婪正则会吃掉模板前半、留下半截残迹)。未知模板不动,剥不净的残留由守卫拦下。
_INNERMOST_KNOWN_TEMPLATE_RE = re.compile(r"\{\{(颜色|效果说明)\|([^{}]*)\}\}")
# 颜色模板参数1(色名)的已知取值(61 页快照全量扫描 1428 处:描述2/描述/description2);
# 坏形态 = 文案误写进参数1、色名挂在文案尾(托帕&账账页实抓「…伤害提高描述2|50%」),
# 剥色名尾缀把文案与数值拼回,不丢效果正文。
_KNOWN_COLOR_LABELS = ("描述2", "描述", "description2")
# 文件链接 → 属性名还原:[[文件:货币战争-<属性>.png|…]] 的属性名在文件名里
# (61 页快照全量扫描 19 处:身高/连击率/召唤力/同频;其中 5 处后缀已带同名文案,
# 补名前先查后缀防重复)。裸剥成空串会把公式变量(15%+15%*身高)丢成残式。
_FILE_LINK_RE = re.compile(r"\[\[文件:货币战争-([^|\]]+?)(?:\.png)?(?:\|[^\]]*)?\]\]")
_LINK_TEXT_RE = re.compile(r"\[\[([^|\]]*)\|([^\]]*)\]\]")
_LINK_PLAIN_RE = re.compile(r"\[\[([^\]|]*)\]\]")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
# 剥余 HTML 标签:要求闭合尖括号——不写闭合会静默吞掉裸「<」后的正文(残留守卫拦下更诚实)
_TAG_RE = re.compile(r"<[^>]+>")


# ===== 抓取层 =====


def api_get(params: dict) -> dict:
    """GET MediaWiki API 并解析 JSON;网络异常按退避重试,失败抛错(快照不动,冷却重跑)。"""
    url = API_BASE + "?" + urllib.parse.urlencode(params)
    last_err: Exception | None = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read())
        except Exception as e:  # 限流(567)/网络抖动都值得退避;重试耗尽由调用方停跑
            last_err = e
            time.sleep(2**attempt)
    raise RuntimeError(f"重试 {RETRIES} 次仍失败(限流时冷却几分钟再跑): {url} -> {last_err}")


def fetch_manifest() -> list[str]:
    """页名清单:prefixsearch 全量;按完整标题的斜杠计数过滤嵌套子页(≥2 个 / 即弃)。"""
    d = api_get({
        "action": "query", "list": "prefixsearch", "pssearch": PAGE_PREFIX,
        "pslimit": "200", "format": "json",
    })
    items = d.get("query", {}).get("prefixsearch", [])
    pages: list[str] = []
    for it in items:
        title = it.get("title") or ""
        if title.count("/") >= 2:  # 嵌套子页(货币战争/羁绊/…)
            continue
        pages.append(title[len(PAGE_PREFIX):] if title.startswith(PAGE_PREFIX) else title)
    return pages


def extract_wikitext(response: dict) -> str:
    """parse API 响应 → wikitext 正文(成功响应无 retcode 字段,只有 ``parse.wikitext.*``;
    缺 parse 节 = 接口层报错,按空串处理,缺口/守卫路径承接)。单页 parse 是批量
    revisions 的兜底通道(限流时的手工逐页形态),响应形态锁由测试维持。"""
    return (response.get("parse", {}).get("wikitext", {}) or {}).get("*", "") or ""


def fetch_pages_wikitext(page_titles: list[str]) -> dict[str, str]:
    """批量取页面 wikitext(query revisions,一次最多 50 页)→ {页名: wikitext}。

    BWIKI 对连续单页 parse 限流(HTTP 567,间隔 2.0s 仍跑不全量),批量 revisions
    实测两次请求拉完全量;redirects=1 与 parse API 的重定向跟随语义一致。
    缺页/接口层报错按空串处理(缺口/守卫路径承接,与单页抓取同口径)。
    """
    out: dict[str, str] = {}
    redirects: dict[str, str] = {}
    for i in range(0, len(page_titles), 50):
        chunk = page_titles[i:i + 50]
        d = api_get({
            "action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
            "titles": "|".join(f"{PAGE_PREFIX}{t}" for t in chunk),
            "redirects": "1", "format": "json",
        })
        q = d.get("query", {})
        for r in q.get("redirects") or []:
            redirects[r["from"]] = r["to"]
        for p in (q.get("pages") or {}).values():
            revs = p.get("revisions")
            out[p.get("title", "")] = revs[0]["slots"]["main"]["*"] if revs else ""
        time.sleep(FETCH_INTERVAL_SECONDS)
    return {t: out.get(redirects.get(t, t), "") for t in page_titles}


# ===== 名与解析层 =====


def strip_seps(name: str) -> str:
    """剥间隔号与首尾空白(跨形态归一比对口径)。"""
    return name.translate({ord(c): None for c in _NAME_SEP_CHARS}).strip()


def resolve_page_name(name: str, manifest: list[str]) -> tuple[str | None, str | None]:
    """规范名 → BWIKI 页名;(页名, 违规说明)。

    别名命中优先;否则页名清单里按剥间隔号归一唯一匹配。零命中 → (None, None) = 无页面
    (缺口承接);多命中 → (None, 说明) = 守卫违规(人工裁定)。
    """
    if name in PAGE_ALIASES:
        return PAGE_ALIASES[name], None
    norm = strip_seps(name)
    hits = [p for p in manifest if strip_seps(p) == norm]
    if len(hits) == 1:
        return hits[0], None
    if len(hits) == 0:
        return None, None
    return None, f"页名清单归一后多命中: {hits}(人工裁定)"


def select_season_text(wikitext: str) -> tuple[str, str]:
    """赛季节选择 → (选中文本, 分支标记)。

    剥注释先行(帕姆王页尾有注释态「历史调整」标题,先切节会被假标题误导);任意级别
    标题切节,不设级别上限(封顶会让四级赛季标题静默漏进无标题分支)。分支:season =
    目标节;stale = 有赛季标题但无目标节(页面停在旧赛季);untitled = 无任何赛季标题,
    取「历史调整」标题前全文(此分支无赛季凭证,调用方记无标题页名单供人工核对时效)。
    """
    text = _COMMENT_RE.sub("", wikitext)
    heads = list(_HEADING_RE.finditer(text))
    target: tuple[int, int] | None = None
    has_season_title = False
    for i, m in enumerate(heads):
        title_name = m.group(2).strip()
        content_end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        if title_name == SEASON_SECTION:
            if target is None:  # 同页多个目标节取首个(确定性;现实单节,多节属异常形态待人工看)
                target = (m.end(), content_end)
        if title_name in _SEASON_TITLES:
            has_season_title = True
    if target is not None:
        return text[target[0]:target[1]], "season"
    if has_season_title:
        return "", "stale"
    for m in heads:
        if "历史调整" in m.group(2):
            return text[: m.start()], "untitled"
    return text, "untitled"


def find_template_spans(text: str, template_name: str) -> list[tuple[int, int, str]]:
    """选中文本内全部 ``{{模板名|…}}`` 的 ``(start, end, 全文)``(花括号与 [[ ]] 配平;
    模板名须全字匹配,防「货币战争/角色」误吞「货币战争/角色/技能」前缀)。"""
    results: list[tuple[int, int, str]] = []
    open_token = "{{" + template_name
    pos = 0
    while True:
        idx = text.find(open_token, pos)
        if idx < 0:
            break
        # 模板名与首个参数间允许空白/换行(MediaWiki 等价写法;实页形态「{{名\n    |参数」)
        after_idx = idx + 2 + len(template_name)
        after_idx += len(text[after_idx:]) - len(text[after_idx:].lstrip())
        after = text[after_idx: after_idx + 1]
        if after and after not in ("|", "}"):
            pos = idx + 2
            continue
        depth = 0
        i = idx
        end = len(text)
        while i < len(text) - 1:
            two = text[i: i + 2]
            if two in ("{{", "[["):
                depth += 1
                i += 2
                continue
            if two in ("}}", "]]"):
                depth -= 1
                i += 2
                if depth == 0:
                    end = i
                    break
                continue
            i += 1
        results.append((idx, end, text[idx:end]))
        pos = end
    return results


def find_templates(text: str, template_name: str) -> list[str]:
    """选中文本内全部 ``{{模板名|…}}`` 全文(薄包装 ``find_template_spans``)。"""
    return [span_text for _, _, span_text in find_template_spans(text, template_name)]


def parse_params(template_text: str) -> dict[str, str]:
    """模板全文 → 参数 dict(按深度 0 的 | 切分;[[ ]] 内的 | 不切;保留文档顺序)。"""
    body = template_text[2:-2] if template_text.startswith("{{") else template_text
    parts: list[str] = []
    depth = 0
    cur: list[str] = []
    i = 0
    while i < len(body):
        two = body[i: i + 2]
        if two in ("{{", "[["):
            depth += 1
            cur.append(two)
            i += 2
            continue
        if two in ("}}", "]]"):
            depth -= 1
            cur.append(two)
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            parts.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(body[i])
        i += 1
    parts.append("".join(cur))
    params: dict[str, str] = {}
    for part in parts[1:]:  # parts[0] = 模板名
        if "=" not in part:
            continue  # 位置参数不承载语义
        key, value = part.split("=", 1)
        params[key.strip()] = value.strip()
    return params


def _render_known_template(m: re.Match) -> str:
    """已知模板 → 纯文本:参数2起为正文,参数1为色名。

    标准形(「颜色|描述2|50%」/「效果说明|基础概率」)取末段;坏形(文案误写进
    颜色参数1、色名挂尾)剥色名尾缀拼回「文案+数值」。未知色名按标准形取末段
    (语料全量为已知色名,新色名出现时该形态仍正确)。
    """
    parts = m.group(2).split("|")
    value = parts[-1]
    head = "|".join(parts[:-1]).strip()
    if head in _KNOWN_COLOR_LABELS:
        return value
    for label in _KNOWN_COLOR_LABELS:
        if head.endswith(label):
            return head[: -len(label)] + value
    return value


def _render_file_link(m: re.Match) -> str:
    """文件链接 → 属性名(取自文件名);后缀紧邻同名文案时不补,防「身高身高」。"""
    name = m.group(1)
    if m.string[m.end(): m.end() + len(name)] == name:
        return ""
    return name


def clean_rich(text: str) -> str:
    """富文本剥净(已知模板由内向外替换到不动点,再还原文件链接/剥链接/br/余 HTML;
    残留由守卫拦)。颜色模板还原文案(标准形取参数2;坏形剥色名尾缀拼回,托帕&账账页
    实抓);效果说明取模板参数;文件链接按文件名还原属性名,后缀已带同名时不补
    (花火页实抓形态)。"""
    prev = None
    while prev != text:
        prev = text
        text = _INNERMOST_KNOWN_TEMPLATE_RE.sub(_render_known_template, text)
        text = _FILE_LINK_RE.sub(_render_file_link, text)
        text = _LINK_TEXT_RE.sub(r"\2", text)
        text = _LINK_PLAIN_RE.sub(r"\1", text)
        text = _BR_RE.sub("\n", text)
    return _TAG_RE.sub("", text).strip()


# ===== 单页解析 =====


def _parse_block(name: str, page_title: str, cost: int, params: dict[str, str],
                 block_text: str, official_by_fb: dict[str, str], position: str,
                 violations: list[str], warnings: list[str]) -> tuple[dict | None, bool]:
    """解析单个主模板区块(对应一个费用档) → (entry 或 None, 是否部分填写)。"""
    details = find_templates(block_text, "货币战争/角色/详情")
    if len(details) > 1:
        violations.append(f"守卫①:详情模板 {len(details)} 个(至多 1)")
    cones = find_templates(block_text, "货币战争/角色/后台星魂光锥")
    if len(cones) > 1:
        violations.append(f"守卫①:星魂光锥模板 {len(cones)} 个(至多 1)")

    # 逐组解析(技能组标题N / 技能组N;未填组不产出)
    sides: list[dict] = []
    unfilled_groups = 0
    n = 1
    while f"技能组标题{n}" in params or f"技能组{n}" in params:
        title_raw = params.get(f"技能组标题{n}", "").strip()
        if not title_raw:
            # 页面笔误形态(如云璃页「技能组标题输出2」):单变体键可确定恢复,记警告;多变体仍走守卫②
            variants = [k for k in params if _TITLE_VARIANT_RE.fullmatch(k) and k.endswith(str(n))]
            if len(variants) == 1:
                title_raw = params[variants[0]].strip()
                warnings.append(
                    f"组{n}标题参数名变体「{variants[0]}」,取值「{title_raw}」(页面笔误,人工过目信号)")
        entries_raw = [
            parse_params(t) for t in find_templates(params.get(f"技能组{n}", ""), "货币战争/角色/技能")
        ]
        filled: list[dict] = []
        for e in entries_raw:
            skill_name = clean_rich(e.get("名称", ""))
            desc = clean_rich(e.get("描述", ""))
            if not skill_name and not desc:
                continue  # 未填条(脚手架),豁免
            if not desc:
                violations.append(f"守卫③:已填技能条「{skill_name}」描述为空")
                continue
            filled.append({
                "name": skill_name,
                "tag": clean_rich(e.get("标签", "")),
                "situation": clean_rich(e.get("状况", "")),
                "desc": desc,
            })
        if not filled:
            unfilled_groups += 1
        else:
            if title_raw not in _SIDE_TITLE_TO_FB:
                violations.append(f"守卫②:技能组标题「{title_raw}」不在值域 {{前台, 后台}}")
            elif position not in _POSITION_ALLOWED:
                violations.append(f"守卫④:注册表站位「{position}」无法核(名册外或数据缺失)")
            elif title_raw not in _POSITION_ALLOWED[position]:
                violations.append(
                    f"守卫④:已填组「{title_raw}」与注册表站位 {position} 不相容")
            else:
                # 守卫⑥跨源锚(仅已填组):前缀全等 + 「当前…：…」型动态尾缀白名单;过锚才产出
                fb = _SIDE_TITLE_TO_FB[title_raw]
                official = official_by_fb.get(fb, "").strip()
                bwiki_desc = params.get(f"技能组描述{n}", "").strip()
                if not official or not bwiki_desc.startswith(official):
                    expected = ANCHOR_DESC_EXCEPTIONS.get(name, {}).get(title_raw)
                    if expected is not None and bwiki_desc == expected:
                        warnings.append(
                            f"守卫⑥出入例外({title_raw}):页面原文与官方有出入,已人工核对登记(页面改齐后可删例外)")
                    else:
                        violations.append(
                            f"守卫⑥:{title_raw}组描述与官方原文前缀不匹配"
                            f"(页面错档或官方改文 BWIKI 未跟;官方=「{official[:40]}」,页面=「{bwiki_desc[:40]}」)")
                        n += 1
                        continue
                    sides.append({"title": title_raw, "skills": filled})
                else:
                    tail = bwiki_desc[len(official):].strip()
                    anchor_ok = True
                    if tail:
                        tail_lines = [line for line in tail.splitlines() if line.strip()]
                        if all(_DYNAMIC_TAIL_LINE_RE.match(line) for line in tail_lines):
                            warnings.append(f"跨源锚动态尾缀({title_raw}):「{tail}」")
                        else:
                            violations.append(
                                f"守卫⑥:{title_raw}组描述超出部分含非「当前…：…」型内容:「{tail[:60]}」")
                            anchor_ok = False
                    if anchor_ok:
                        sides.append({"title": title_raw, "skills": filled})
        n += 1
    partial = bool(sides and unfilled_groups)

    # 专属光锥(名字取主模板或光锥模板;描述住光锥模板)
    cone_params = parse_params(cones[0]) if cones else {}
    light_cone_name = clean_rich(params.get("专光名称", "")) or clean_rich(cone_params.get("专光名称", ""))
    light_cone_desc = clean_rich(cone_params.get("专光描述", ""))

    # 星魂(0 或 6;1-5 = 页面半填,人工裁定)——住「后台星魂光锥」模板
    eidolon_source = cone_params if "星魂1描述" in cone_params else params
    eidolons: list[str] = []
    e_n = 1
    while f"星魂{e_n}描述" in eidolon_source:
        value = clean_rich(eidolon_source.get(f"星魂{e_n}描述", ""))
        if value:
            eidolons.append(value)
        e_n += 1
    if eidolons and len(eidolons) != 6:
        violations.append(f"守卫⑤:星魂 {len(eidolons)} 条(填就填满 6 条)")
    stats: list[tuple[str, str]] = []
    if details:
        for key, value in parse_params(details[0]).items():
            cleaned = clean_rich(value)
            if cleaned:
                stats.append((key, cleaned))

    # 残留标记终检(剥净后仍含未识别形态 = 解析器缺口,禁静默丢弃)
    residual_payloads = [sk["desc"] for s in sides for sk in s["skills"]] \
        + [sk["situation"] for s in sides for sk in s["skills"]] + eidolons \
        + [light_cone_desc] + [v for _, v in stats]
    for payload in residual_payloads:
        if any(tok in payload for tok in ("{{", "}}", "[[", "]]", "<")):
            violations.append(f"富文本剥净残留:「{payload[:50]}」")
            break

    if not sides:
        return None, False
    return {
        "name": name,
        "cost": cost,
        "sides": sides,
        "eidolons": eidolons,
        "light_cone_name": light_cone_name,
        "light_cone_desc": light_cone_desc,
        "stats": stats,
        "page": page_title,
    }, partial


def parse_page(name: str, page_title: str, wikitext: str, official_by_fb: dict[str, str],
               costs: set[int], position: str) -> dict:
    """单页解析 + 守卫全量收集 → 页面结果 dict(不抛异常,违规走 violations)。

    多费用档页(星神★阿哈 4/5/7 切换板每档一块主模板 + 紧随详情模板)按主模板起止切块,
    逐块解析出 ``entries``(按 cost 升序),与 ``cw_chars.CHARACTERS`` 的 ``(name, cost)`` 对齐。
    official_by_fb: front_back → 官方角色赋能 desc(守卫⑥锚;同名多档全同取首见);
    costs: 该名全部费用档;position: 注册表站位(守卫④)。
    """
    result: dict = {
        "name": name, "page": page_title, "entries": [], "violations": [],
        "warnings": [], "gap": None, "untitled": False, "partial": False,
    }
    violations = result["violations"]
    warnings = result["warnings"]

    selected, branch = select_season_text(wikitext)
    if branch == "stale":
        result["gap"] = "停在旧赛季"
        return result
    if branch == "untitled":
        result["untitled"] = True

    main_spans = find_template_spans(selected, "货币战争/角色")
    if len(main_spans) == 0:
        violations.append("守卫①:主模板 0 个(须至少 1)")
        return result

    # 单主模板取整段 selected(兼容详情/光锥写在主模板前后);多主模板按起止切块各属一档
    if len(main_spans) == 1:
        blocks = [(main_spans[0][2], selected)]
    else:
        blocks = [
            (
                main_spans[i][2],
                selected[main_spans[i][0]: (main_spans[i + 1][0] if i + 1 < len(main_spans) else len(selected))],
            )
            for i in range(len(main_spans))
        ]

    single_tier_mode = len(blocks) == 1 and len(costs) == 1
    seen_costs: set[int] = set()
    entries: list[dict] = []
    for main_text, block_text in blocks:
        params = parse_params(main_text)
        page_cost_raw = params.get("费用", "").strip()
        if single_tier_mode:
            tier_cost = next(iter(costs))
            if page_cost_raw.isdigit() and int(page_cost_raw) != tier_cost:
                warnings.append(
                    f"费用不一致:页面 {page_cost_raw} vs 注册表 {sorted(costs)}(跨季/错页信号)")
        else:
            if not page_cost_raw.isdigit():
                violations.append(f"守卫①:多费用档块缺少合法「费用」参数(页面=「{page_cost_raw}」)")
                continue
            tier_cost = int(page_cost_raw)
            if tier_cost not in costs:
                violations.append(
                    f"守卫①:费用 {tier_cost} 不在注册表费用档 {sorted(costs)} 内")
                continue
            if tier_cost in seen_costs:
                violations.append(f"守卫①:费用 {tier_cost} 主模板重复")
                continue
            seen_costs.add(tier_cost)

        entry, partial = _parse_block(
            name, page_title, tier_cost, params, block_text,
            official_by_fb, position, violations, warnings)
        if entry is not None:
            entries.append(entry)
            if partial:
                result["partial"] = True

    entries.sort(key=lambda e: e["cost"])
    if not entries:
        result["gap"] = "空壳"
        return result
    result["entries"] = entries
    return result


# ===== 渲染与写盘 =====


def render_data_file(entries: list[dict], gaps: list[tuple[tuple[str, int], str]], fetched_at: str) -> str:
    """数据文件全文(纯文本渲染,repr 保证转义;生成物勿手编)。"""
    lines: list[str] = []
    lines.append('"""货币战争角色 BWIKI 数值层(BWIKI 角色页镜像;生成器产物勿手编)。')
    lines.append("")
    lines.append("**来源**:BWIKI(wiki.biligame.com/sr)「货币战争/<角色>」页,玩家编辑站——")
    lines.append("可能滞后于版本或与游戏实际有出入;官方文字(角色赋能 skills / 本体技能")
    lines.append("base_skills)讲技能干什么,本文件补货币战争里的逐星数值。主键为")
    lines.append("``(规范名, 费用)``(与 ``cw_chars.CHARACTERS`` 对齐,多费用档角色如星神★阿哈")
    lines.append("按档各存一条);BWIKI 没填的条目在 ``GAPS``。")
    lines.append("")
    lines.append(f"**抓取日期**: {fetched_at}(快照与重跑工序 = gen_bwiki_chars.py,版本更新")
    lines.append("换季改其 ``SEASON_SECTION``;接口细节沉淀在 sr-od-official-api 的货币战争一文)。")
    lines.append('"""')
    lines.append("from __future__ import annotations")
    lines.append("")
    lines.append("from dataclasses import dataclass")
    lines.append("")
    lines.append("")
    lines.append("@dataclass(frozen=True)")
    lines.append("class BwikiSkill:")
    lines.append('    """货币战争里的一条具体技能(BWIKI 页面原文;数字为 BWIKI 口径)。"""')
    lines.append("    name: str        # 技能名(页面 |名称=;空串=BWIKI 未填名)")
    lines.append("    tag: str         # 标签(页面 |标签=:战技/终结技/天赋…)")
    lines.append("    situation: str   # 状况行(页面 |状况=:触发条件;空串=无)")
    lines.append("    desc: str        # 效果原文(富文本剥净;逐星数值写在百分号串里,如 72%/90%/130%/202% 对应 1-4 星)")
    lines.append("")
    lines.append("")
    lines.append("@dataclass(frozen=True)")
    lines.append("class BwikiSide:")
    lines.append('    """一侧(前台或后台)的技能组;未填组不产出。"""')
    lines.append("    title: str                       # 前台/后台")
    lines.append("    skills: tuple[BwikiSkill, ...]   # 该侧技能条(页面顺序)")
    lines.append("")
    lines.append("")
    lines.append("@dataclass(frozen=True)")
    lines.append("class BwikiChar:")
    lines.append('    """单个货币战争角色单个费用档的 BWIKI 数值块(join 键 = (name, cost) 对齐 cw_chars.CHARACTERS)。"""')
    lines.append("    name: str                      # 规范名")
    lines.append("    cost: int                      # 费用档(与 cw_chars.Character.cost 对齐)")
    lines.append("    sides: tuple[BwikiSide, ...]   # 已填组(页面顺序)")
    lines.append("    eidolons: tuple[str, ...]      # 货币战争星魂 1-6 原文(顺序=序号;空元组=页面未填)")
    lines.append("    light_cone_name: str           # 专属光锥名;空串=未填/无")
    lines.append("    light_cone_desc: str           # 专属光锥效果;空串=未填/无")
    lines.append("    stats: tuple[tuple[str, str], ...]  # 逐星属性(详情模板非空字段,(名,值)对偶;空元组=未填)")
    lines.append("    page: str                      # BWIKI 页名(溯源)")
    lines.append("")
    lines.append("")
    lines.append("BWIKI_CHARS: dict[tuple[str, int], BwikiChar] = {")
    for entry in entries:
        lines.append(f"    ({entry['name']!r}, {entry['cost']!r}): {render_entry(entry)},")
    lines.append("}")
    lines.append("")
    gap_comment = "; ".join(f"{n}({c}费,{w})" for (n, c), w in gaps) if gaps else "无"
    lines.append(f"# BWIKI 无数据的 (规范名, 费用) 名单({gap_comment};键集不含,查角色对应档为空)。")
    if gaps:
        lines.append("GAPS: tuple[tuple[str, int], ...] = (")
        for (name, cost), _why in gaps:
            lines.append(f"    ({name!r}, {cost!r}),")
        lines.append(")")
    else:
        lines.append("GAPS: tuple[tuple[str, int], ...] = ()")
    lines.append("")
    lines.append(f"BWIKI_FETCHED_AT: str = {fetched_at!r}  # 快照抓取日期(溯源)")
    lines.append("")
    return "\n".join(lines)


def render_entry(entry: dict) -> str:
    """单条 BwikiChar 构造调用文本(repr 转义;非空元组恒带尾逗号防退化,空元组渲染 ``()``
    ——固定尾逗号策略对空内容会产出 ``(,)`` 非法语法,椒丘空星魂首跑实证)。"""

    def tuple_literal(items: str) -> str:
        return f"({items},)" if items else "()"

    sides_items = [
        "BwikiSide(title={t!r}, skills={skills})".format(
            t=side["title"],
            skills=tuple_literal(", ".join(
                "BwikiSkill(name={n!r}, tag={g!r}, situation={s!r}, desc={d!r})".format(
                    n=sk["name"], g=sk["tag"], s=sk["situation"], d=sk["desc"])
                for sk in side["skills"])),
        )
        for side in entry["sides"]
    ]
    stats_items = [f"({k!r}, {v!r})" for k, v in entry["stats"]]
    return (
        "BwikiChar(name={n!r}, cost={cost!r}, sides={sides}, eidolons={eido}, "
        "light_cone_name={lcn!r}, light_cone_desc={lcd!r}, stats={stats}, page={page!r})"
    ).format(
        n=entry["name"],
        cost=entry["cost"],
        sides=tuple_literal(", ".join(sides_items)),
        eido=tuple_literal(", ".join(repr(e) for e in entry["eidolons"])),
        lcn=entry["light_cone_name"],
        lcd=entry["light_cone_desc"],
        stats=tuple_literal(", ".join(stats_items)),
        page=entry["page"],
    )


def render_gap_report(gaps: list[tuple[tuple[str, int], str]], violations: list[str],
                      untitled: list[str], warnings: list[str], partial: list[str],
                      season: str, fetched_at: str) -> str:
    """缺口报告全文(四档缺口 + 三组人工过目信号;供人读,非消费面)。"""
    lines: list[str] = []
    lines.append(f"# BWIKI 货币战争角色 缺口报告(v{season} / {fetched_at})")
    lines.append("")
    lines.append("## 缺口分档(键集外,工具对应档为空)")
    lines.append("")
    for (name, cost), why in gaps:
        lines.append(f"- {name}({cost}费):{why}")
    if not gaps:
        lines.append("- (无)")
    lines.append("")
    lines.append("## 部分填写(键集内,如实透传;未填组缺口待 BWIKI 补)")
    lines.append("")
    for p in partial:
        lines.append(f"- {p}")
    if not partial:
        lines.append("- (无)")
    lines.append("")
    lines.append("## 守卫违规清单(本轮不落数据文件;逐条人工裁定后重跑)")
    lines.append("")
    for v in violations:
        lines.append(f"- {v}")
    if not violations:
        lines.append("- (无)")
    lines.append("")
    lines.append("## 无标题页名单(走「历史调整前全文」分支,无赛季凭证,逐名核对时效)")
    lines.append("")
    for u in untitled:
        lines.append(f"- {u}")
    if not untitled:
        lines.append("- (无)")
    lines.append("")
    lines.append("## 跨源锚动态尾缀警告(前缀全等,超出部分为「当前…：…」型动态数值)")
    lines.append("")
    for w in warnings:
        lines.append(f"- {w}")
    if not warnings:
        lines.append("- (无)")
    lines.append("")
    return "\n".join(lines)


def run(page_dir: Path | None, check_only: bool) -> int:
    """主流程:解析名册 → 取页(在线/离线)→ 逐页解析 → 守卫收集 → 渲染落盘/对拍。"""
    roster: list[str] = []
    seen: set[str] = set()
    official_anchor: dict[str, dict[str, str]] = {}
    costs_by_name: dict[str, list[int]] = {}
    position_by_name: dict[str, str] = {}
    for char in CHARACTERS:
        if char.name not in seen:
            seen.add(char.name)
            roster.append(char.name)
            position_by_name[char.name] = char.position
        for sk in char.skills:
            official_anchor.setdefault(char.name, {}).setdefault(sk.front_back, sk.desc)
        costs_by_name.setdefault(char.name, [])
        if char.cost not in costs_by_name[char.name]:
            costs_by_name[char.name].append(char.cost)

    fetched_at = time.strftime("%Y%m%d")
    offline = page_dir is not None
    pages_wikitext: dict[str, str] = {}  # 页名 → wikitext(仅在线模式预取全量;离线逐名读快照)
    if offline:
        try:
            manifest_data = json.loads((page_dir / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"快照目录不可用({page_dir},需 manifest.json + 逐页 json): {e}")
            return 2
        manifest: list[str] = manifest_data["pages"]
        fetched_at = manifest_data.get("fetched_at") or _date_from_dir(page_dir)
    else:
        manifest = fetch_manifest()
        page_dir = SNAP_BASE / f"char_pages_v{SEASON_SECTION}_{fetched_at}"
        page_dir.mkdir(parents=True, exist_ok=True)
        (page_dir / "manifest.json").write_text(
            json.dumps({"pages": manifest, "fetched_at": fetched_at}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        pages_wikitext = fetch_pages_wikitext(manifest)

    entries: list[dict] = []
    gaps: list[tuple[tuple[str, int], str]] = []
    violations: list[str] = []
    untitled_pages: list[str] = []
    warnings: list[str] = []
    partial_names: list[str] = []
    for name in roster:
        char_costs = costs_by_name[name]
        page_title, err = resolve_page_name(name, manifest)
        if err:
            violations.append(f"{name}:{err}")
            continue
        if page_title is None:
            for c in char_costs:
                gaps.append(((name, c), "无页面"))
            continue
        snap_file = page_dir / f"{name}.json"
        if snap_file.exists():
            wikitext = json.loads(snap_file.read_text(encoding="utf-8"))["wikitext"]
        elif offline:
            violations.append(f"{name}:快照缺页({snap_file.name}),离线模式不联网")
            continue
        else:
            wikitext = pages_wikitext.get(page_title, "")
            snap_file.write_text(
                json.dumps({"title": page_title, "wikitext": wikitext}, ensure_ascii=False, indent=1),
                encoding="utf-8")
        result = parse_page(
            name, page_title, wikitext, official_anchor.get(name, {}),
            set(char_costs), position_by_name.get(name, ""))
        violations.extend(f"{name}({page_title}):{v}" for v in result["violations"])
        warnings.extend(f"{name}({page_title}):{w}" for w in result["warnings"])
        if result["untitled"]:
            untitled_pages.append(f"{name}({page_title})")
        if result["violations"]:
            pass  # 违规页既不进键集也不进 GAPS——数据文件只在无违规的干净轮落盘,键/GAPS 不变式由这一点保证
        elif result["gap"]:
            for c in char_costs:
                gaps.append(((name, c), result["gap"]))
        else:
            by_cost = {e["cost"]: e for e in result["entries"]}
            for c in char_costs:
                if c in by_cost:
                    entries.append(by_cost[c])
                else:
                    gaps.append(((name, c), "空壳或无该费用档"))
            if result["partial"]:
                partial_names.append(name)

    report_file = SNAP_BASE / f"char_gap_v{SEASON_SECTION}_{fetched_at}.md"
    if check_only:
        if violations:
            print(f"守卫违规 {len(violations)} 条,对拍前提被破坏(--check-only 非零退出,未写任何文件):")
            for v in violations:
                print(f"  - {v}")
            return 1
        data_text = render_data_file(entries, gaps, fetched_at)
        on_disk = OUT_DATA.read_text(encoding="utf-8")
        if on_disk == data_text:
            print(f"对拍归零({len(entries)} 条,GAPS {len(gaps)})")
            return 0
        print("对拍不一致(--check-only 非零退出,未写任何文件)")
        return 1
    report_text = render_gap_report(
        gaps, violations, untitled_pages, warnings, partial_names, SEASON_SECTION, fetched_at)
    report_file.write_text(report_text, encoding="utf-8")
    if violations:
        # 不产残数据:违规轮只出清单不写数据文件(键/GAPS 不变式 = 数据文件恒为干净轮产物)
        print(f"守卫违规 {len(violations)} 条,本轮不落数据文件(逐条人工裁定后重跑) → {report_file}")
        for v in violations:
            print(f"  - {v}")
        return 1
    data_text = render_data_file(entries, gaps, fetched_at)
    OUT_DATA.write_text(data_text, encoding="utf-8")
    print(f"写全量注册表 → {OUT_DATA}({len(entries)} 条,GAPS {len(gaps)};"
          f"无标题页 {len(untitled_pages)},动态尾缀警告 {len(warnings)})")
    print(f"缺口报告 → {report_file}")
    return 0


def _date_from_dir(page_dir: Path) -> str:
    """快照目录名(char_pages_v<赛季>_<日期>)尾段取抓取日期。"""
    tail = page_dir.name.rsplit("_", 1)[-1]
    return tail if tail.isdigit() else "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description="BWIKI 货币战争角色页 → cw_chars_bwiki_data.py")
    parser.add_argument("--pages-dir", default=None, help="离线模式:读该快照目录(manifest.json + 逐页 json)")
    parser.add_argument("--check-only", action="store_true", help="对拍:重生成与盘上文件逐字对比,不写任何文件")
    args = parser.parse_args()
    page_dir = Path(args.pages_dir) if args.pages_dir else None
    if args.check_only and page_dir is None:
        parser.error("--check-only 需要配 --pages-dir(对拍必须离线可复现)")
    try:
        return run(page_dir, args.check_only)
    except RuntimeError as e:
        print(f"抓取失败(快照不动,冷却后重跑): {e}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
