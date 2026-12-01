"""货币战争 · 羁绊(trait)多源聚合生成器(攻略广场骨架 + BWIKI/米游社wiki/攻略广场三源文案 + 翻译对拍)。

数据源分工(全部免登录,缓存落 .debug/game_data/currency_war/plaza/):
  1. 攻略广场官方接口(结构与成员唯一真源):
     - config_v<版本>.json:
       - trait_info_list 过滤 trait_type in (0, 1, 2) = 基础羁绊骨架(trait_id /
         trait_name / trait_icon / trait_type;type 3 主角光环专属不进本域);
       - role_property_list: 属性编号 → 属性中文名(用于补全仅以图标出现的属性);
       - role_list[].trait_details[]: 羁绊描述引文源(count_mode 双向校验)。
     - lineups_Hot.jsonl:
       - 帖内 tourn_detail.role_stages[].traits[] 提供全量 layers(档位与品质)、
         role_ids(成员并集)、simple_desc、remarks;
       - 去重 = len(layers) 最大,并列取 created_at 新者(防旧帖降级快照)。
  2. BWIKI 羁绊页(https://wiki.biligame.com/sr,页面「货币战争/羁绊/<羁绊名>」):
     - 批量 revisions 接口一次拉全,缓存到 bwiki_traits_v<版本>.json(--refresh-bwiki 重拉);
     - 切出当前赛季节(SEASON_SECTION),支持单块与多规则切换板(如幻月游戏三套规则),
       完整清洗颜色模板、属性图标与提示段。
  3. 米游社 wiki 频道 240(社区维护):
     - 缓存到 wiki_trait_list_v<版本>.json / wiki_trait_parsed_v<版本>.json
       (--refresh-wiki 重拉);
     - 完整解析基础介绍、分级效果与备注,同时做质量校验(检测错括号/残缺符/空分级)
       与全量交叉核对报告。

多源文案合并策略:
  - 骨架字段(trait_id / trait_name / trait_type / trait_icon / members /
    count_mode / layers[].layer 与 quality)恒取攻略广场官方源,不被社区源覆盖;
  - 文本字段(simple_desc / layers[].trait_desc / remarks / variants)按优先级
    DESC_SOURCE_PRIORITY = ("bwiki", "miyoushe_wiki", "plaza") 选取,同时受两道守卫:
    1. 显式覆盖表 DESC_SOURCE_OVERRIDES: 已知社区源过时或有误的羁绊直接指定源
       (如巡海游侠在 BWIKI 入画奇航节沿用上赛季 1/2/3/4 档旧效果,显式走 plaza);
    2. 自动档位与质量门禁: 社区源常规羁绊的档位列表必须与攻略广场骨架完全一致,
       且无错括号/残缺转义等质量问题;不通过自动降级到下一优先级并在报告里披露;
  - 多规则羁绊(MULTI_VARIANT_TRAITS,如幻月游戏): 攻略广场各档仅为占位字,由社区源
    填入全部局内随机规则到 variants,并按攻略广场骨架档位生成每档汇总文案。

翻译与成员对拍(查表契约 = 派生形态):
  - 运行期从角色注册表 CHARACTERS 派生 plaza id → 规范名映射({c.source: c.name});
  - 覆盖对拍守卫: 派生映射键 ⊇ config role_list 全部条目 id;
  - role_ids → 规范名: 同名多档合并,is_hide 过滤(可组队员口径),fail-closed;
  - 成员对拍(集合全等): trait.members vs 注册表自报派生。

用法(项目根):
  uv run python skills/sr-od-dev-currency-war/scripts/gen_traits.py [--land] [--refresh-bwiki] [--refresh-wiki]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))  # 翻译/成员对拍查角色注册表
PLAZA_DIR = REPO / ".debug/game_data/currency_war/plaza"
REPORT_SAMPLE_DIR = REPO / ".debug/temp/currency_war"
# 落库目标(--land):src 数据层真身;模块导入路径 = sr_od.application.currency_war.data
LAND_TARGET = REPO / "src/sr_od/application/currency_war/data/cw_traits_data.py"

from sr_od.application.currency_war.data.cw_chars import CHARACTERS  # noqa: E402

TRAIT_TYPES_IN_SCOPE = (0, 1, 2)  # 0 阵营 / 1 流派 / 2 独立;type 3 不进本数据域
SEASON_SECTION = "入画奇航"  # 换季时更新,用于 BWIKI 多赛季页面切节

COUNT_MODE_DEFAULT = "TOTAL"
# count_mode 覆盖表(依据 = 官方 desc 里的句式;消费方 = 激活档位算法
# kernel/cw_bond_equips.py,面板人数算法不读它):
# 新增 STAR3 / EXACT 羁绊时人工裁定后在此补行,引文校验会同步核对 desc 文案。
COUNT_MODE_OVERRIDES: dict[str, str] = {"千星商会": "STAR3", "少女乐队": "EXACT"}
STAR3_DESC_ANCHOR = "每上场1位3星"  # 三星计数句式锚:「每上场1位3星…激活1级羁绊效果」
EXACT_DESC_ANCHOR = "恰好"          # 恰好计数句式锚:「仅在上场恰好1/4名…时激活羁绊」
#: 每种覆盖值对应的 desc 句式锚;覆盖表与全集双向校验共用
COUNT_MODE_ANCHORS: dict[str, str] = {
    "STAR3": STAR3_DESC_ANCHOR, "EXACT": EXACT_DESC_ANCHOR}

# 多源文案优先级(各源先独立解析再过门禁按此序选取)
DESC_SOURCE_PRIORITY: tuple[str, ...] = ("bwiki", "miyoushe_wiki", "plaza")

# 羁绊文案源显式特殊处理表: 羁绊名 -> (指定源, 原因说明)
# 用于已知某源过时或有错时显式锁定更优来源,避免静默误选;换季复核。
DESC_SOURCE_OVERRIDES: dict[str, tuple[str, str]] = {
    "巡海游侠": (
        "plaza",
        "BWIKI 入画奇航节沿用上赛季 1/2/3/4 档旧效果;攻略广场与米游社 wiki 为 4.7 新版 1/2 档,优先取官方源",
    ),
}

# 局内随机多套规则羁绊清单(攻略广场仅给占位字,从社区源多块切换板提取完整规则变体)
MULTI_VARIANT_TRAITS: frozenset[str] = frozenset({"幻月游戏"})

# 成员对拍例外清单(键 = (trait_id, role_id),值 = 裁决理由)。
MEMBER_EXCEPTIONS: dict[tuple[str, str], str] = {}

# 官方 config role_property_list 未给 property_type 键但文本标签会引用的属性兜底映射
PROP_NAME_FALLBACKS: dict[str, str] = {
    "StanceBreakAddedRatio": "击破效率",
    "ExtraSummonPower": "召唤力",
}

WIKI_LIST_URL = (
    "https://act-api-takumi-static.mihoyo.com/common/blackboard/sr_wiki/v1"
    "/home/content/list?app_sn=sr_wiki&channel_id=240&lang=zh-cn"
)
WIKI_INFO_URL = (
    "https://act-api-takumi-static.mihoyo.com/common/blackboard/sr_wiki/v1"
    "/content/info?app_sn=sr_wiki&content_id={cid}"
)
WIKI_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://bbs.mihoyo.com/sr/wiki/",
}
BWIKI_API_URL = "https://wiki.biligame.com/sr/api.php"
BWIKI_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
}

# 攻略广场富文本标签正则
FRONT_BACK_ICON_PAIR_RE = re.compile(
    r"<property\s+type=ExtraFrontPowerAddedRatio1\s+display=icon>"
    r"<property\s+type=ExtraBackPowerAddedRatio1\s+display=icon>"
)
PROP_OR_VARPROP_RE = re.compile(
    r"<(?:property\s+type=|variableproperty\s+name=)(\S+?)(?:\s+display=(\S+?))?>"
)
COLOR_TAG_RE = re.compile(r"</?color(?:=[^>]*)?>")
VARIABLE_TAG_RE = re.compile(r"<variable\b", re.I)
ANY_TAG_RE = re.compile(r"<[^>]+>")

# BWIKI 富文本标签正则
BWIKI_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
BWIKI_COLOR_RE = re.compile(r"\{\{颜色\|[^|]*\|([^{}]*)\}\}")
BWIKI_FRONT_BACK_PAIR_RE = re.compile(
    r"\[\[文件:货币战争-前台强度\.png\|[^\]]*\]\]"
    r"\[\[文件:货币战争-后台强度\.png\|[^\]]*\]\]"
)
BWIKI_ICON_FILE_RE = re.compile(r"\[\[文件:货币战争-([^.\]]+)\.png\|[^\]]*\]\]")
BWIKI_TAB_LABEL_RE = re.compile(r"\{\{切换板\|(?:默认显示|默认折叠)\|([^|}]+)\}\}")

# 局内实时计数行(对局过程中动态变化的当前值,静态定义里应剥除)
RUNTIME_COUNTER_LINE_RE = re.compile(r"^当前(?:装备数|【[^】]+】)\s*[：:]")

# 米游社 wiki 解析正则
WIKI_INTRO_RE = re.compile(r'<td class="h3">介绍</td>\s*<td>(.*?)</td>', re.S)
WIKI_GRADE_SECTION_RE = re.compile(r"<h2>羁绊分级效果</h2>(.*?)(?:<h2>|$)", re.S)
WIKI_GRADE_LINE_RE = re.compile(r"^(\d+)[：:]\s*(.+)$")
NUM_WORD_RE = re.compile(r"\d+(?:\.\d+)?%?")


def canon(name: str) -> str:
    """名字归一(U+2022 • 统一 U+00B7 ·),wiki 词条名与官方名的对齐规则。"""
    return name.replace(chr(0x2022), chr(0x00B7))


def _has_adjacent_prop_name(before: str, after: str, prop_name: str) -> bool:
    """判断纯图标标签两侧是否已紧邻同名属性文字,避免替换后出现「身高身高」「前/后台强度前/后台强度」。"""
    b = before.rstrip()
    a = after.lstrip()
    candidates = [prop_name, f"【{prop_name}】"]
    if prop_name == "前/后台强度":
        candidates.extend(["前后台强度", "【前/后台强度】", "【前后台强度】"])
    elif prop_name == "伤害增幅":
        candidates.append("普攻/战技伤害增幅")
    return any(b.endswith(c) for c in candidates) or any(a.startswith(c) for c in candidates)


def _strip_runtime_counter_lines(text: str) -> str:
    """剔除备注中仅在对局运行时有意义的动态计数行(如「当前装备数：0/12」或含 <variable> 标签的行)。"""
    kept: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if VARIABLE_TAG_RE.search(s) or RUNTIME_COUNTER_LINE_RE.match(s):
            continue
        kept.append(s)
    return "\n".join(kept)


def render_rich(rich: str, prop_map: dict[str, str]) -> tuple[str, list[str]]:
    """攻略广场富文本 → 可读纯文本。

    返回 (渲染文本, 警告列表);警告由调用方打印不静默。
    处理规则:
    - 剥除 <color> 标签、还原字面 \\n 与不间断空格;
    - 紧邻的前台+后台强度双图标先合并为「前/后台强度」,再按前后缀防重复决定是否补字;
    - 单个 <property>/<variableproperty> 在 display=icon 时仅当两侧未紧邻属性名才补中文名,
      解决官方文本用纯图标代指属性导致的漏字问题;
    - 未知属性或未知标签保留原文并记入警告。
    """
    warns: list[str] = []
    out = COLOR_TAG_RE.sub("", rich).replace("\\n", "\n").replace("\xa0", " ")

    # 1) 合并紧邻的前台+后台强度双图标
    while True:
        m = FRONT_BACK_ICON_PAIR_RE.search(out)
        if not m:
            break
        rep = "" if _has_adjacent_prop_name(out[:m.start()], out[m.end():], "前/后台强度") else "前/后台强度"
        out = out[:m.start()] + rep + out[m.end():]

    # 2) 逐个处理剩余 property / variableproperty 标签
    parts: list[str] = []
    pos = 0
    for m in PROP_OR_VARPROP_RE.finditer(out):
        parts.append(out[pos:m.start()])
        key, display = m.group(1), m.group(2)
        name = prop_map.get(key) or PROP_NAME_FALLBACKS.get(key)
        if not name:
            if display == "icon":
                warns.append(f"unknown icon property={key}")
            else:
                warns.append(f"unknown property={key} display={display}")
            parts.append(m.group(0))
        elif display == "icon":
            before_text = "".join(parts)
            after_text = out[m.end():]
            parts.append("" if _has_adjacent_prop_name(before_text, after_text, name) else name)
        else:
            parts.append(name)
        pos = m.end()
    parts.append(out[pos:])
    out = "".join(parts)

    for m in ANY_TAG_RE.finditer(out):
        warns.append(f"unknown tag {m.group(0)[:40]}")
    return out.strip(), warns


def load_prop_map(cfg: dict) -> dict[str, str]:
    """config role_property_list → property type → 属性中文名映射表(合并兜底表)。"""
    prop_map: dict[str, str] = dict(PROP_NAME_FALLBACKS)
    for p in cfg.get("role_property_list") or []:
        if p.get("property_type") and p.get("name"):
            prop_map[p["property_type"]] = p["name"]
    return prop_map


def build_skeleton(cfg: dict) -> dict[str, dict]:
    """骨架基座:trait_info_list 过滤 type 0/1/2,官方字段零转写直接采用。"""
    skeleton: dict[str, dict] = {}
    for t in cfg["trait_info_list"]:
        if int(t["trait_type"]) not in TRAIT_TYPES_IN_SCOPE:
            continue
        skeleton[t["trait_id"]] = {
            "trait_id": t["trait_id"],
            "trait_name": t["trait_name"],
            "trait_type": int(t["trait_type"]),
            "trait_icon": t["trait_icon"],
        }
    return skeleton


def aggregate_posts(
    lineups_path: Path, skeleton: dict[str, dict], prop_map: dict[str, str],
) -> tuple[dict[str, dict], list[str]]:
    """帖内 traits 按 trait_id 聚合。

    返回 ({trait_id: 聚合记录}, 警告列表)。去重 = len(layers) 最大,并列取
    created_at 新者;role_ids 并集;layers/simple_desc/remarks 完整渲染为纯文本。
    """
    warns: list[str] = []
    # tid -> (层数, created_at, layers, simple_desc, remarks)
    best: dict[str, tuple[int, int, list, str, list]] = {}
    role_ids_all: dict[str, set[str]] = {}
    n_posts = 0
    with lineups_path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            post = json.loads(line)
            n_posts += 1
            created_at = int(post.get("created_at") or 0)
            stages = (post.get("tourn_detail") or {}).get("role_stages") or []
            for stage in stages:
                for t in stage.get("traits") or []:
                    tid = t["trait_id"]
                    role_ids_all.setdefault(tid, set()).update(t.get("role_ids") or [])
                    if tid not in skeleton:
                        warns.append(f"帖内 trait {tid}({t.get('trait_name')}) 不在骨架过滤集,跳过")
                        continue
                    layers = t.get("layers") or []
                    key = (len(layers), created_at)
                    cur = best.get(tid)
                    if cur is None or key > (cur[0], cur[1]):
                        best[tid] = (
                            len(layers), created_at, layers,
                            t.get("simple_desc") or "",
                            t.get("remarks") or [],
                        )

    products: dict[str, dict] = {}
    for tid, base in skeleton.items():
        rec = best.get(tid)
        if rec is None:
            products[tid] = {
                **base,
                "layers": [],
                "member_ids": [],
                "simple_desc": "",
                "remarks": [],
                "variants": [],
                "desc_source": "plaza",
            }
            continue
        _, _, layers_raw, simple_desc_raw, remarks_raw = rec
        layers_out: list[dict] = []
        for lr in layers_raw:
            desc, ws = render_rich(lr.get("trait_desc") or "", prop_map)
            warns.extend(f"[plaza] {base['trait_name']}(layer {lr.get('layer')}): {w}" for w in ws)
            layers_out.append({
                "layer": int(lr["layer"]),
                "quality": int(lr.get("quality") or 0),
                "trait_desc": desc,
            })
        layers_out.sort(key=lambda x: x["layer"])

        simple_desc, ws = render_rich(simple_desc_raw, prop_map)
        warns.extend(f"[plaza] {base['trait_name']}(simple_desc): {w}" for w in ws)

        remarks_sorted = sorted(
            remarks_raw,
            key=lambda r: (int(r.get("position") or 0), int(r.get("text_order") or 0)),
        )
        remarks_out: list[str] = []
        for rm in remarks_sorted:
            raw_r = (rm.get("remark") or "").replace("\\n", "\n")
            filtered_r = _strip_runtime_counter_lines(raw_r)
            if not filtered_r:
                continue
            r_text, ws = render_rich(filtered_r, prop_map)
            warns.extend(f"[plaza] {base['trait_name']}(remark): {w}" for w in ws)
            if r_text:
                remarks_out.append(r_text)

        products[tid] = {
            **base,
            "layers": layers_out,
            "member_ids": sorted(role_ids_all.get(tid) or set()),
            "simple_desc": simple_desc,
            "remarks": remarks_out,
            "variants": [],
            "desc_source": "plaza",
        }
    print(f"[聚合] {n_posts} 帖 → {len(products)} trait 分桶(骨架 {len(skeleton)} 条)"
          f";layers 覆盖 {sum(1 for p in products.values() if p['layers'])}/{len(products)}")
    return products, warns


# ===== BWIKI 羁绊页采集与解析 =====


def clean_bwiki_rich(text: str) -> tuple[str, list[str]]:
    """BWIKI 羁绊模板字段富文本 → 可读纯文本。

    处理颜色模板、前台+后台双图标合并、单属性图标前后缀防重复补名、<br> 换行;
    残留未解析的模板或文件链接记入警告。
    """
    warns: list[str] = []
    out = BWIKI_COMMENT_RE.sub("", text).replace("\xa0", " ")
    # 循环剥离可能嵌套的颜色模板
    while True:
        nxt = BWIKI_COLOR_RE.sub(r"\1", out)
        if nxt == out:
            break
        out = nxt

    while True:
        m = BWIKI_FRONT_BACK_PAIR_RE.search(out)
        if not m:
            break
        rep = "" if _has_adjacent_prop_name(out[:m.start()], out[m.end():], "前/后台强度") else "前/后台强度"
        out = out[:m.start()] + rep + out[m.end():]

    parts: list[str] = []
    pos = 0
    for m in BWIKI_ICON_FILE_RE.finditer(out):
        parts.append(out[pos:m.start()])
        prop_name = m.group(1).strip()
        before_text = "".join(parts)
        after_text = out[m.end():]
        parts.append("" if _has_adjacent_prop_name(before_text, after_text, prop_name) else prop_name)
        pos = m.end()
    parts.append(out[pos:])
    out = "".join(parts)

    out = re.sub(r"<br\s*/?>", "\n", out, flags=re.I)
    out = html.unescape(out)

    # 清理每行首尾多余空白,保留段落空行
    lines = [ln.strip() for ln in out.splitlines()]
    out = "\n".join(lines).strip()
    out = re.sub(r"\n{3,}", "\n\n", out)

    if "{{" in out or "[[" in out:
        warns.append(f"residual wikitext markup: {out[:60]}")
    return out, warns


def _extract_bwiki_templates(text: str, template_prefix: str = "{{货币战争/羁绊") -> list[str]:
    """用花括号嵌套计数提取全部目标模板块,避免内部 {{颜色|...}} 截断。"""
    blocks: list[str] = []
    i = 0
    while True:
        idx = text.find(template_prefix, i)
        if idx == -1:
            break
        depth = 0
        j = idx
        while j < len(text):
            if text[j:j + 2] == "{{":
                depth += 1
                j += 2
            elif text[j:j + 2] == "}}":
                depth -= 1
                j += 2
                if depth == 0:
                    blocks.append(text[idx:j])
                    break
            else:
                j += 1
        else:
            break
        i = j
    return blocks


def _parse_bwiki_template_params(block: str) -> dict[str, str]:
    """解析单个 {{货币战争/羁绊 ... }} 的具名参数(|键=值,支持跨行)。"""
    inner = block[2:-2]
    params: dict[str, str] = {}
    cur_key: str | None = None
    for line in inner.splitlines():
        s = line.strip()
        # 顶层参数以 |键= 开头(排除位于 {{...}} 或 [[...]] 内部的 |)
        if s.startswith("|"):
            eq = s.find("=")
            br = s.find("{{")
            lk = s.find("[[")
            first_markup = min(x for x in (br, lk, len(s)) if x >= 0)
            if eq > 1 and eq < first_markup:
                cur_key = s[1:eq].strip()
                params[cur_key] = s[eq + 1:].strip()
                continue
        if cur_key is not None:
            params[cur_key] = (params[cur_key] + "\n" + s).strip() if params[cur_key] else s
    return params


def _parse_bwiki_block(block: str, label: str = "") -> tuple[dict, list[str]]:
    """将单个 {{货币战争/羁绊 ... }} 块解析为结构化字典。"""
    warns: list[str] = []
    params = _parse_bwiki_template_params(block)
    simple_desc, ws = clean_bwiki_rich(params.get("描述") or "")
    warns.extend(ws)

    layers: list[dict] = []
    for k, v in params.items():
        m = re.match(r"^羁绊(\d+)级$", k)
        if not m or not v.strip():
            continue
        desc, ws = clean_bwiki_rich(v)
        warns.extend(ws)
        if desc:
            layers.append({"layer": int(m.group(1)), "trait_desc": desc})
    layers.sort(key=lambda x: x["layer"])

    remarks: list[str] = []
    for tip_key in ("提示1", "提示2"):
        raw_tip = params.get(tip_key) or ""
        if not raw_tip.strip():
            continue
        tip_text, ws = clean_bwiki_rich(raw_tip)
        warns.extend(ws)
        cleaned = _strip_runtime_counter_lines(tip_text)
        if cleaned:
            remarks.append(cleaned)

    return {
        "name": label,
        "simple_desc": simple_desc,
        "layers": layers,
        "remarks": remarks,
    }, warns


def parse_bwiki_trait(wikitext: str, season: str = SEASON_SECTION) -> tuple[dict | None, list[str]]:
    """解析单页 BWIKI 羁绊源码。

    若页面包含多赛季标题(如 ==入画奇航== / ==零和博弈==),先剥 HTML 注释再切出目标赛季节;
    支持单块与多块切换板(如幻月游戏三套规则)。
    """
    if not wikitext.strip():
        return None, []
    no_comment = BWIKI_COMMENT_RE.sub("", wikitext)
    m_sec = re.search(rf"==\s*{re.escape(season)}\s*==(.*?)(?:==[^=]|$)", no_comment, re.S)
    section = m_sec.group(1) if m_sec else no_comment

    blocks = _extract_bwiki_templates(section)
    if not blocks:
        return None, [f"未找到 {{{{货币战争/羁绊}}}} 模板(赛季={season})"]

    tab_labels = [m.group(1).strip() for m in BWIKI_TAB_LABEL_RE.finditer(section)]
    warns: list[str] = []
    parsed_blocks: list[dict] = []
    for idx, blk in enumerate(blocks):
        label = tab_labels[idx] if idx < len(tab_labels) else f"规则{idx + 1}"
        item, ws = _parse_bwiki_block(blk, label=label)
        warns.extend(ws)
        parsed_blocks.append(item)

    if len(parsed_blocks) == 1:
        b = parsed_blocks[0]
        return {
            "simple_desc": b["simple_desc"],
            "layers": b["layers"],
            "remarks": b["remarks"],
            "variants": [],
        }, warns

    return {
        "simple_desc": "",
        "layers": [],
        "remarks": [],
        "variants": parsed_blocks,
    }, warns


def fetch_bwiki_traits(
    names: list[str], refresh: bool, version: str,
) -> dict[str, str]:
    """批量拉取 BWIKI 全部羁绊页源码(每批最多 50 页,29 页 1 次请求),带本地缓存。"""
    cache_path = PLAZA_DIR / f"bwiki_traits_v{version}.json"
    if not refresh and cache_path.exists():
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        print(f"[bwiki] 缓存命中 {len(data)} 页({cache_path.name});--refresh-bwiki 可强制重拉")
        return data

    result: dict[str, str] = {}
    batch_size = 50
    sorted_names = sorted(names)
    for start in range(0, len(sorted_names), batch_size):
        chunk = sorted_names[start:start + batch_size]
        titles = "|".join(f"货币战争/羁绊/{n}" for n in chunk)
        qs = urllib.parse.urlencode({
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "titles": titles,
            "format": "json",
        })
        req = urllib.request.Request(f"{BWIKI_API_URL}?{qs}", headers=BWIKI_HEADERS)
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read())
        pages = (payload.get("query") or {}).get("pages") or {}
        for pdata in pages.values():
            title = pdata.get("title") or ""
            short = title.removeprefix("货币战争/羁绊/")
            if "missing" in pdata:
                continue
            revs = pdata.get("revisions") or []
            if revs:
                result[short] = revs[0].get("slots", {}).get("main", {}).get("*", "")

    PLAZA_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[bwiki] 拉取 {len(result)}/{len(sorted_names)} 页(缓存 -> {cache_path.name})")
    return result


# ===== 米游社 wiki 频道 240 采集与完整解析 =====


def _clean_html_paragraph(raw_html: str) -> str:
    """将单个 HTML 段落转纯文本(保留 <br> 换行,解转义实体)。"""
    s = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    return "\n".join(ln.strip() for ln in s.splitlines() if ln.strip()).strip()


def check_community_text_quality(texts: list[str]) -> list[str]:
    """检测社区手工/OCR 文案中的明显质量缺陷(错括号、图标转义残渣等)。"""
    issues: list[str] = []
    joined = "\n".join(texts)
    if re.search(r"\[[^\]\n]*】", joined) or re.search(r"【[^】\n]*\]", joined):
        issues.append("错括号([…】或【…])")
    if re.search(r"(?:消耗|获得)>(?:获得|【)", joined):
        issues.append("残留转义符(>替代图标)")
    return issues


def parse_wiki_entry(html_text: str) -> dict:
    """完整解析米游社 wiki 单个羁绊词条 HTML → {simple_desc, layers, remarks, grading_text, quality_issues}。"""
    intro_lines: list[str] = []
    intro_remarks: list[str] = []
    m_intro = WIKI_INTRO_RE.search(html_text)
    if m_intro:
        for p in re.findall(r"<p[^>]*>(.*?)</p>", m_intro.group(1), re.S):
            txt = _clean_html_paragraph(p)
            if not txt:
                continue
            if "<em>" in p:
                intro_remarks.append(txt)
            else:
                intro_lines.append(txt)

    layers: list[dict] = []
    grade_remarks: list[str] = []
    grading_lines: list[str] = []
    m_grade = WIKI_GRADE_SECTION_RE.search(html_text)
    if m_grade:
        for p in re.findall(r"<p[^>]*>(.*?)</p>", m_grade.group(1), re.S):
            txt = _clean_html_paragraph(p)
            if not txt:
                continue
            grading_lines.append(txt)
            m_line = WIKI_GRADE_LINE_RE.match(txt)
            if m_line:
                layers.append({"layer": int(m_line.group(1)), "trait_desc": m_line.group(2).strip()})
            else:
                grade_remarks.append(txt)
    layers.sort(key=lambda x: x["layer"])

    remarks: list[str] = []
    for r in intro_remarks + grade_remarks:
        cleaned = _strip_runtime_counter_lines(r)
        if cleaned and cleaned not in remarks:
            remarks.append(cleaned)

    simple_desc = "\n".join(intro_lines)
    all_texts = [simple_desc] + [lr["trait_desc"] for lr in layers] + remarks
    issues = check_community_text_quality(all_texts)
    if not layers:
        issues.append("无分级效果")

    return {
        "simple_desc": simple_desc,
        "layers": layers,
        "remarks": remarks,
        "grading_text": "\n".join(grading_lines),
        "quality_issues": issues,
    }


def fetch_wiki(refresh: bool, version: str) -> tuple[list[dict], dict[str, dict]]:
    """米游社 wiki 频道 240 清单 + 逐词条结构化解析,带本地缓存。"""
    list_cache = PLAZA_DIR / f"wiki_trait_list_v{version}.json"
    parsed_cache = PLAZA_DIR / f"wiki_trait_parsed_v{version}.json"
    if not refresh and list_cache.exists() and parsed_cache.exists():
        items = json.loads(list_cache.read_text(encoding="utf-8"))
        parsed = json.loads(parsed_cache.read_text(encoding="utf-8"))
        print(f"[wiki] 缓存命中 {len(items)} 词条({parsed_cache.name});--refresh-wiki 可强制重拉")
        return items, parsed

    def _get(url: str) -> dict:
        req = urllib.request.Request(url, headers=WIKI_HEADERS)
        with urllib.request.urlopen(req, timeout=30) as resp:
            d = json.loads(resp.read())
        if d.get("retcode") != 0:
            raise RuntimeError(f"wiki retcode={d.get('retcode')} msg={d.get('message')}")
        return d["data"]

    raw = _get(WIKI_LIST_URL)
    items: list[dict] = []
    for sub in raw.get("list") or []:
        for it in sub.get("list") or []:
            items.append({"content_id": int(it["content_id"]), "title": canon(it["title"])})
    items.sort(key=lambda x: x["content_id"])
    parsed: dict[str, dict] = {}
    for it in items:
        data = _get(WIKI_INFO_URL.format(cid=it["content_id"]))
        contents = ((data.get("content") or {}).get("contents")) or []
        entry: dict = {
            "simple_desc": "", "layers": [], "remarks": [],
            "grading_text": "", "quality_issues": ["无内容"],
        }
        for c in contents:
            text = c.get("text") or ""
            if "羁绊分级效果" in text or "基础信息" in text:
                entry = parse_wiki_entry(text)
                break
        parsed[it["title"]] = entry
        if not entry["layers"]:
            print(f"[wiki] ⚠ 词条 {it['title']}({it['content_id']}) 未解析到「羁绊分级效果」节")

    PLAZA_DIR.mkdir(parents=True, exist_ok=True)
    list_cache.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    parsed_cache.write_text(json.dumps(parsed, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[wiki] 拉取 {len(items)} 词条结构化详情(缓存 -> {parsed_cache.name})")
    return items, parsed


# ===== 多源文案合并(带显式覆盖与防过时档位门禁) =====


def _build_variant_summary_layers(
    skeleton_layers: list[dict], variants: list[dict],
) -> list[dict]:
    """按攻略广场骨架档位,将多套变体规则合成为可读的逐档汇总文本。

    保留骨架 layers[].layer 与 quality 不变(确保 tiers 契约稳定);
    变体最高档与骨架最高档不一致时(如幻月游戏·愿力 9 档 vs 骨架 10 档),
    归入骨架末档并在行首标明「(N人档)」。
    """
    skel_nums = [lr["layer"] for lr in skeleton_layers]
    out: list[dict] = []
    for idx, sk in enumerate(skeleton_layers):
        lv = sk["layer"]
        is_last = idx == len(skeleton_layers) - 1
        parts: list[str] = []
        for var in variants:
            short_name = var["name"].split("·")[-1]
            v_layers = var["layers"]
            hit = next((vl for vl in v_layers if vl["layer"] == lv), None)
            if hit is not None:
                parts.append(f"【{short_name}】{hit['trait_desc']}")
            elif is_last and v_layers:
                # 兜底收容仅与骨架最高档编号不同的终极档(如 9 人档)
                unmatched_tail = [vl for vl in v_layers if vl["layer"] not in skel_nums]
                for vl in unmatched_tail:
                    parts.append(f"【{short_name}】({vl['layer']}人档) {vl['trait_desc']}")
        out.append({
            "layer": lv,
            "quality": sk["quality"],
            "trait_desc": "\n".join(parts) if parts else sk["trait_desc"],
        })
    return out


def merge_trait_texts(
    products: dict[str, dict],
    bwiki_parsed: dict[str, dict | None],
    wiki_parsed: dict[str, dict],
) -> list[str]:
    """按优先级与显式覆盖表为每条羁绊选定最佳文案源,原地更新 simple_desc/layers/remarks/variants/desc_source。

    返回逐条决策报告行;所有骨架字段(trait_id/trait_name/trait_type/members/count_mode/tiers)保持不变。
    """
    report_rows: list[str] = []
    for tid in sorted(products):
        p = products[tid]
        name = p["trait_name"]
        plaza_tiers = [lr["layer"] for lr in p["layers"]]
        is_multi = name in MULTI_VARIANT_TRAITS

        override = DESC_SOURCE_OVERRIDES.get(name)
        if override is not None:
            cand_order = (override[0],) + tuple(s for s in DESC_SOURCE_PRIORITY if s != override[0])
        else:
            cand_order = DESC_SOURCE_PRIORITY

        chosen = "plaza"
        reject_notes: list[str] = []

        for src in cand_order:
            if src == "plaza":
                if is_multi:
                    reject_notes.append("plaza=多规则占位字")
                    continue
                chosen = "plaza"
                break

            if src == "bwiki":
                cand = bwiki_parsed.get(name)
                if not cand:
                    reject_notes.append("bwiki=无页/空")
                    continue
                if is_multi:
                    variants = cand.get("variants") or []
                    if len(variants) >= 2 and all(v.get("simple_desc") and v.get("layers") for v in variants):
                        p["variants"] = variants
                        p["layers"] = _build_variant_summary_layers(p["layers"], variants)
                        chosen = "bwiki"
                        break
                    reject_notes.append(f"bwiki=多规则变体不完整({len(variants)}套)")
                    continue
                cand_tiers = [lr["layer"] for lr in cand.get("layers") or []]
                if cand_tiers != plaza_tiers:
                    reject_notes.append(f"bwiki=档位不符({cand_tiers} vs plaza {plaza_tiers})")
                    continue
                if not cand.get("simple_desc"):
                    reject_notes.append("bwiki=总述空")
                    continue
                by_layer = {lr["layer"]: lr["trait_desc"] for lr in cand["layers"]}
                p["simple_desc"] = cand["simple_desc"]
                p["layers"] = [
                    {**lr, "trait_desc": by_layer[lr["layer"]]}
                    for lr in p["layers"]
                ]
                p["remarks"] = list(cand.get("remarks") or [])
                chosen = "bwiki"
                break

            if src == "miyoushe_wiki":
                cand = wiki_parsed.get(name)
                if not cand:
                    reject_notes.append("miyoushe_wiki=缺词条")
                    continue
                if is_multi:
                    reject_notes.append("miyoushe_wiki=不支持多规则切换板")
                    continue
                issues = cand.get("quality_issues") or []
                if issues:
                    reject_notes.append(f"miyoushe_wiki=质量门禁未过({','.join(issues)})")
                    continue
                cand_tiers = [lr["layer"] for lr in cand.get("layers") or []]
                if cand_tiers != plaza_tiers:
                    reject_notes.append(f"miyoushe_wiki=档位不符({cand_tiers} vs plaza {plaza_tiers})")
                    continue
                if not cand.get("simple_desc"):
                    reject_notes.append("miyoushe_wiki=总述空")
                    continue
                by_layer = {lr["layer"]: lr["trait_desc"] for lr in cand["layers"]}
                p["simple_desc"] = cand["simple_desc"]
                p["layers"] = [
                    {**lr, "trait_desc": by_layer[lr["layer"]]}
                    for lr in p["layers"]
                ]
                p["remarks"] = list(cand.get("remarks") or [])
                chosen = "miyoushe_wiki"
                break

        p["desc_source"] = chosen
        note_parts: list[str] = []
        if override is not None and chosen == override[0]:
            note_parts.append(f"显式指定({override[1]})")
        if is_multi and p["variants"]:
            note_parts.append(f"多规则 {len(p['variants'])} 套")
        if reject_notes:
            note_parts.append("跳过: " + "; ".join(reject_notes))
        suffix = f" ({' | '.join(note_parts)})" if note_parts else ""
        report_rows.append(
            f"- {name}({tid}): {chosen} | layers={len(p['layers'])} remarks={len(p['remarks'])}"
            f" variants={len(p['variants'])}{suffix}"
        )
    return report_rows


# ===== 对拍校验函数(保持既有测试契约兼容) =====


def collect_trait_descs(cfg: dict, prop_map: dict[str, str]) -> dict[str, set[str]]:
    """config role_list[].trait_details[] → {trait_id: {渲染后 desc}}。"""
    descs: dict[str, set[str]] = {}
    for r in cfg.get("role_list") or []:
        for td in r.get("trait_details") or []:
            tid = td["id"]
            text, _ = render_rich(td.get("desc") or "", prop_map)
            descs.setdefault(tid, set()).add(text)
    return descs


def check_count_mode(
    skeleton: dict[str, dict], descs_by_tid: dict[str, set[str]],
) -> None:
    """count_mode 覆盖表双向引文校验,不符即非零退出(防版本文案漂移后口径过期)。"""
    id_by_name = {b["trait_name"]: tid for tid, b in skeleton.items()}
    for name, mode in COUNT_MODE_OVERRIDES.items():
        tid = id_by_name.get(name)
        if tid is None:
            raise SystemExit(f"[count_mode] 覆盖表条目 {name!r} 不在骨架 {len(skeleton)} 条内"
                             f"(改名/消失?人工复核覆盖表)")
        anchor = COUNT_MODE_ANCHORS.get(mode)
        if anchor is None:
            raise SystemExit(f"[count_mode] 覆盖表 {name}: 未知口径 {mode!r}"
                             f"(合法值 TOTAL/{'/'.join(COUNT_MODE_ANCHORS)})")
        descs = descs_by_tid.get(tid) or set()
        if not any(anchor in d for d in descs):
            raise SystemExit(f"[count_mode] {name}: desc 引文校验失败——未命中句式"
                             f"「{anchor}」(版本文案可能已变,人工复核)")
    for tid, base in skeleton.items():
        if base["trait_name"] in COUNT_MODE_OVERRIDES:
            continue
        descs = descs_by_tid.get(tid) or set()
        for mode, anchor in COUNT_MODE_ANCHORS.items():
            if any(anchor in d for d in descs):
                raise SystemExit(f"[count_mode] {base['trait_name']}: desc 出现{mode}句式"
                                 f"「{anchor}」但不在覆盖表——新 {mode} 候选,人工裁定")


def apply_count_mode(products: dict[str, dict]) -> None:
    """产物落 count_mode 字段:默认 TOTAL,覆盖表逐名显式覆盖。"""
    for p in products.values():
        p["count_mode"] = COUNT_MODE_OVERRIDES.get(p["trait_name"], COUNT_MODE_DEFAULT)


def crosscheck_skeleton(products: dict[str, dict], skeleton: dict[str, dict]) -> list[str]:
    """骨架对拍:聚合产物 trait_name/trait_type vs config 逐键相等;无 layers = 覆盖报警。"""
    diffs: list[str] = []
    for tid, base in skeleton.items():
        p = products.get(tid)
        if p is None:
            diffs.append(f"{tid} {base['trait_name']}: 基座有而聚合无")
            continue
        if p["trait_name"] != base["trait_name"]:
            diffs.append(f"{tid}: trait_name 聚合={p['trait_name']!r} vs 骨架={base['trait_name']!r}")
        if p["trait_type"] != base["trait_type"]:
            diffs.append(f"{tid}: trait_type 聚合={p['trait_type']} vs 骨架={base['trait_type']}")
        if not p["layers"]:
            diffs.append(f"{tid} {base['trait_name']}: 基座有而聚合无 layers(帖子覆盖报警)")
    return diffs


def crosscheck_full_coverage(products: dict[str, dict], cfg: dict) -> list[str]:
    """全覆盖对拍:聚合条数与 id 集合 = config 过滤 type 0/1/2 后全集。"""
    scope_ids = {t["trait_id"] for t in cfg["trait_info_list"]
                 if int(t["trait_type"]) in TRAIT_TYPES_IN_SCOPE}
    product_ids = set(products)
    diffs: list[str] = []
    if len(products) != len(scope_ids):
        diffs.append(f"条数不等:聚合 {len(products)} vs config 过滤后 {len(scope_ids)}")
    for tid in sorted(scope_ids - product_ids):
        diffs.append(f"{tid}: config 有而聚合缺")
    for tid in sorted(product_ids - scope_ids):
        diffs.append(f"{tid}: 聚合有而 config 无")
    return diffs


def derive_source_map() -> tuple[dict[str, str], set[str]]:
    """运行期从角色注册表派生 plaza id → 规范名映射与隐藏 id 集。"""
    source_map = {c.source: c.name for c in CHARACTERS}
    hidden_ids = {c.source for c in CHARACTERS if c.is_hide}
    return source_map, hidden_ids


def check_source_coverage(
    source_map: dict[str, str], cfg: dict,
) -> tuple[list[str], list[str]]:
    """覆盖对拍守卫:派生映射键 ⊇ config role_list 全部条目 id。"""
    cfg_ids = {str(r["id"]) for r in cfg.get("role_list") or []}
    missing = sorted(cfg_ids - set(source_map))
    rows = [f"config role_list id {rid} 不在注册表派生映射(角色批未同步?)"
            for rid in missing]
    return rows, sorted(set(source_map) - cfg_ids)


def translate_members(
    products: dict[str, dict], source_map: dict[str, str], hidden_ids: set[str],
) -> tuple[list[tuple[str, str, str]], dict[str, list[str]], str]:
    """role_ids → 规范名翻译,产物落 products[tid]['members'](名字升序 list)。"""
    hidden_filtered: list[tuple[str, str, str]] = []
    unknown: dict[str, list[str]] = {}
    merge_names: set[str] = set()
    for tid, p in products.items():
        names: set[str] = set()
        by_name: dict[str, set[str]] = {}
        for rid in p["member_ids"]:
            name = source_map.get(rid)
            if name is None:
                unknown.setdefault(tid, []).append(rid)
                continue
            by_name.setdefault(name, set()).add(rid)
            if rid in hidden_ids:
                hidden_filtered.append((tid, rid, name))
                continue
            names.add(name)
        p["members"] = sorted(names)
        merge_names.update(n for n, rids in by_name.items() if len(rids) > 1)
    note = (f"同名多档合并 {len(merge_names)} 名: {sorted(merge_names)}"
            if merge_names else "无多档 id 合并事件")
    return hidden_filtered, unknown, note


def check_hidden_consistency(
    cfg: dict, hidden_ids: set[str], source_map: dict[str, str],
) -> tuple[list[str], set[str]]:
    """is_hide 口径一致性:注册表派生隐藏集 vs config role_list is_hide 集。"""
    cfg_hidden = {str(r["id"]) for r in cfg.get("role_list") or [] if r.get("is_hide")}
    rows = [f"config is_hide {rid}({source_map.get(rid, '?')}) 注册表 is_hide=False——隐藏口径漂移"
            for rid in sorted(cfg_hidden - hidden_ids)]
    rows += [f"注册表 is_hide {rid}({source_map.get(rid, '?')}) config is_hide=False——隐藏口径漂移"
             for rid in sorted(hidden_ids - cfg_hidden)]
    return rows, cfg_hidden


def derive_bond_index(
    hidden_ids: set[str],
) -> tuple[dict[str, set[str]], dict[str, list[str]]]:
    """注册表自报派生:羁绊名 → 成员名集合(factions+schools+independent 含该名)。"""
    bond_index: dict[str, set[str]] = {}
    name_sources: dict[str, list[str]] = {}
    for c in CHARACTERS:
        if c.source in hidden_ids:
            continue
        name_sources.setdefault(c.name, []).append(c.source)
        born = set(c.factions) | set(c.schools)
        if c.independent:
            born.add(c.independent)
        for b in born:
            bond_index.setdefault(b, set()).add(c.name)
    return bond_index, name_sources


def crosscheck_members(
    products: dict[str, dict], source_map: dict[str, str], hidden_ids: set[str],
    bond_index: dict[str, set[str]], name_sources: dict[str, list[str]],
) -> tuple[list[str], list[str]]:
    """成员对拍(集合全等):members vs 注册表自报派生。"""
    info_rows: list[str] = []
    hard_rows: list[str] = []
    for tid, p in sorted(products.items()):
        name = p["trait_name"]
        left, right = set(p["members"]), bond_index.get(name, set())
        for m in sorted(left - right):
            rids = sorted(rid for rid in p["member_ids"]
                          if source_map.get(rid) == m and rid not in hidden_ids)
            if rids and all((tid, rid) in MEMBER_EXCEPTIONS for rid in rids):
                p["members"] = [x for x in p["members"] if x != m]
                reasons = sorted({MEMBER_EXCEPTIONS[(tid, rid)] for rid in rids})
                info_rows.append(f"{name} ⊃ {m}: 例外放行({' / '.join(reasons)};members 已排除)")
            else:
                hard_rows.append(f"{tid} {name}: 官方成员 {m}(role_ids {rids})不在注册表自报集合")
        for m in sorted(right - left):
            rids = sorted(name_sources.get(m) or [])
            if rids and all((tid, rid) in MEMBER_EXCEPTIONS for rid in rids):
                reasons = sorted({MEMBER_EXCEPTIONS[(tid, rid)] for rid in rids})
                info_rows.append(f"{name} ⊅ {m}: 例外放行({' / '.join(reasons)})")
            else:
                hard_rows.append(f"{tid} {name}: 注册表自报成员 {m}(ids {rids})不在帖聚合 members")
    return info_rows, hard_rows


def compare_wiki(
    products: dict[str, dict], items: list[dict], parsed_wiki: dict[str, dict],
) -> tuple[list[str], list[str]]:
    """米游社 wiki 交叉验证(包含性比对,差异只进报告供人裁,不判失败)。"""
    product_by_name = {p["trait_name"]: p for p in products.values()}
    wiki_names = {it["title"] for it in items}
    missing_in_wiki = sorted(set(product_by_name) - wiki_names)
    only_in_wiki = sorted(wiki_names - set(product_by_name))
    rows: list[str] = []
    for it in items:
        title = it["title"]
        p = product_by_name.get(title)
        entry = parsed_wiki.get(title) or {}
        if p is None:
            rows.append(f"- {title}: wiki 独有词条(聚合无此羁绊,共 {len(only_in_wiki)} 个),人工核对归属")
            continue
        wiki_layers = entry.get("layers") or []
        if not wiki_layers:
            rows.append(f"- {title}: wiki 无分级效果文本,跳过比对")
            continue
        agg_layers = p["layers"]
        if len(agg_layers) != len(wiki_layers):
            rows.append(f"- {title}: 档数 产物={len(agg_layers)} vs wiki={len(wiki_layers)}")
        wiki_text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", "\n".join(lr["trait_desc"] for lr in wiki_layers))
        agg_text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", "\n".join(lr["trait_desc"] for lr in agg_layers))
        wiki_nums = set(NUM_WORD_RE.findall(wiki_text))
        agg_nums = set(NUM_WORD_RE.findall(agg_text))
        agg_missing = sorted(agg_nums - wiki_nums, key=lambda x: (len(x), x))
        wiki_missing = sorted(wiki_nums - agg_nums, key=lambda x: (len(x), x))
        if agg_missing or wiki_missing:
            parts = []
            if agg_missing:
                parts.append(f"产物有 wiki 缺 {agg_missing}")
            if wiki_missing:
                parts.append(f"wiki 有产物缺 {wiki_missing}")
            rows.append(f"- {title}: 数值词差集({'; '.join(parts)})")
    return missing_in_wiki, rows


def write_intermediate(products: dict[str, dict], version: str) -> Path:
    """中间产物:29 条 id 形态 Trait 全量 JSON。"""
    PLAZA_DIR.mkdir(parents=True, exist_ok=True)
    path = PLAZA_DIR / f"traits_intermediate_v{version}.json"
    ordered = [{k: v for k, v in products[tid].items() if k != "members"}
               for tid in sorted(products)]
    payload = {
        "version": version,
        "generated_by": "skills/sr-od-dev-currency-war/scripts/gen_traits.py",
        "count": len(ordered),
        "traits": ordered,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[产物] 中间产物 {len(ordered)} 条(id 形态,含多源文案与 count_mode) -> {path}")
    return path


# ===== cw_traits_data.py 全文渲染与落库 =====


def _tuple_lit(items: list[str]) -> str:
    """字符串字面量清单 → 单行元组字面量(单元素补尾逗号,空集为 ())。"""
    if not items:
        return "()"
    inner = ", ".join(items)
    return f"({inner},)" if len(items) == 1 else f"({inner})"


def _multiline_str_tuple_lit(items: list[str], indent: str) -> str:
    """较长字符串列表 → 多行元组字面量。"""
    if not items:
        return "()"
    inner = ",\n".join(f"{indent}    {x!r}" for x in items)
    return f"(\n{inner},\n{indent})"


def render_traits_module(products: dict[str, dict], version: str) -> str:
    """cw_traits_data.py 全文渲染(纯字符串拼装,无副作用;落盘调用方定)。"""
    dq = '"""'
    entries: list[str] = []
    for tid in sorted(products):
        p = products[tid]
        if p["layers"]:
            layer_body = ",\n".join(
                f"            TraitLayer(layer={lr['layer']}, quality={lr['quality']},"
                f" trait_desc={lr['trait_desc']!r})"
                for lr in p["layers"]
            )
            layers_lit = f"layers=(\n{layer_body},\n        )"
        else:
            layers_lit = "layers=()"
        members_lit = _tuple_lit([repr(m) for m in p["members"]])
        remarks_lit = _multiline_str_tuple_lit(p.get("remarks") or [], "        ")

        variants = p.get("variants") or []
        if variants:
            var_chunks: list[str] = []
            for v in variants:
                v_layers = ",\n".join(
                    f"                    TraitLayer(layer={vl['layer']}, quality=0,"
                    f" trait_desc={vl['trait_desc']!r})"
                    for vl in v["layers"]
                )
                v_remarks = _multiline_str_tuple_lit(v.get("remarks") or [], "                ")
                var_chunks.append(
                    "            TraitVariant(\n"
                    f"                name={v['name']!r},\n"
                    f"                simple_desc={v['simple_desc']!r},\n"
                    f"                layers=(\n{v_layers},\n                ),\n"
                    f"                remarks={v_remarks},\n"
                    "            )"
                )
            variants_lit = "(\n" + ",\n".join(var_chunks) + ",\n        )"
        else:
            variants_lit = "()"

        entries.append(
            f"    {tid!r}: Trait(\n"
            f"        trait_id={tid!r},\n"
            f"        trait_name={p['trait_name']!r},\n"
            f"        trait_type={p['trait_type']},\n"
            f"        {layers_lit},\n"
            f"        members={members_lit},\n"
            f"        simple_desc={p['simple_desc']!r},\n"
            f"        trait_icon={p['trait_icon']!r},\n"
            f"        count_mode={p['count_mode']!r},\n"
            f"        remarks={remarks_lit},\n"
            f"        variants={variants_lit},\n"
            f"        desc_source={p.get('desc_source', 'plaza')!r},\n"
            "    ),"
        )
    body = "\n".join(entries)
    return (
        "# 警告:本文件由 skills/sr-od-dev-currency-war/scripts/gen_traits.py 生成"
        f"(v{version} 攻略广场骨架 + 多源完整文案),勿手编;\n"
        "# 版本更新重跑生成。重跑: uv run python"
        " skills/sr-od-dev-currency-war/scripts/gen_traits.py --land\n"
        f"{dq}货币战争 羁绊(trait)数据(攻略广场骨架 + 多源完整文案;生成器产物,勿手编)。\n"
        "\n"
        f"{len(products)} 条(trait_type 0/1/2;type 3 主角光环专属不进本域)。\n"
        "骨架字段(trait_id / trait_name / trait_type / members / count_mode / tiers)恒取官方攻略广场;\n"
        "文案字段(simple_desc / layers[].trait_desc / remarks / variants)按源优先级与显式规则选取,\n"
        "单条文案来源记录在 desc_source(bwiki / miyoushe_wiki / plaza)。\n"
        "TRAITS 键 = trait_id(稳定机器键:跨版本 diff/对拍/资产映射);\n"
        "trait_by_name 键 = trait_name(消费侧标签键型)。\n"
        f"{dq}\n"
        "from __future__ import annotations\n"
        "\n"
        "from dataclasses import dataclass\n"
        "\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class TraitLayer:\n"
        '    """羁绊分层效果条目(档位序号与品质对齐官方 layers[])。"""\n'
        "    layer: int        # 激活所需人数/计数档\n"
        "    quality: int      # 官方档品质(0 铜 / 1 银 / 2 金 / 3 彩 / 4 独立;变体档为 0)\n"
        "    trait_desc: str   # 分层效果全文(富文本与属性图标已还原为纯文本)\n"
        "\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class TraitVariant:\n"
        '    """局内随机多套规则羁绊的单套规则定义(如幻月游戏的愿力/经验/唱名)。"""\n'
        "    name: str                       # 规则名称(如「幻月游戏·愿力」)\n"
        "    simple_desc: str                # 该套规则总述\n"
        "    layers: tuple[TraitLayer, ...]  # 该套规则逐档效果(layer 升序)\n"
        "    remarks: tuple[str, ...] = ()   # 该套规则补充说明\n"
        "\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class Trait:\n"
        '    """单个羁绊条目(生成器产物,勿手编)。"""\n'
        "    trait_id: str                       # 官方 trait_id(稳定机器键:跨版本 diff/对拍/资产映射)\n"
        "    trait_name: str                     # 官方 trait_name(消费侧标签键型)\n"
        "    trait_type: int                     # 官方 trait_type:0 阵营 / 1 流派 / 2 独立\n"
        "    layers: tuple[TraitLayer, ...]      # 逐档效果(layer 升序,档位对齐官方骨架)\n"
        "    members: tuple[str, ...]            # 成员角色规范名(官方 role_ids 经角色注册表翻译;同名多档合并)\n"
        "    simple_desc: str                    # 总效果描述\n"
        "    trait_icon: str                     # 官方 trait_icon URL\n"
        '    count_mode: str = "TOTAL"           # 激活档位的判法:TOTAL=人数到门槛就亮 / STAR3=只数 3 星单位 / EXACT=人数恰好等于门槛才亮\n'
        "    remarks: tuple[str, ...] = ()       # 补充说明(角色独立效果、内置实体与术语机制等)\n"
        "    variants: tuple[TraitVariant, ...] = ()  # 局内随机多套规则(仅多规则羁绊非空)\n"
        '    desc_source: str = "plaza"          # 文案来源:bwiki / miyoushe_wiki / plaza\n'
        "\n"
        "    @property\n"
        "    def tiers(self) -> tuple[int, ...]:\n"
        '        """激活阈值投影(官方 layers[].layer;兼容既有激活判定消费键型)。"""\n'
        "        return tuple(layer.layer for layer in self.layers)\n"
        "\n"
        "\n"
        "TRAITS: dict[str, Trait] = {\n"
        f"{body}\n"
        "}\n"
        "\n"
        "# members 口径(可组队员):官方 role_ids 经角色注册表翻译,is_hide=True\n"
        "# 条目过滤(召唤物不算成员),同名多档合并为角色。\n"
        "# 召唤型激活特例(双龙吟类激活 = 上场成员 + 后台召唤物,通用人数计数不适用)。\n"
        "trait_by_name: dict[str, Trait] = {t.trait_name: t for t in TRAITS.values()}\n"
    )


def write_traits_preview(text: str) -> Path:
    """dry-run 预览落盘(不落 src)。"""
    path = REPORT_SAMPLE_DIR / "cw_traits_data.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"[产物] cw_traits_data.py 全文预览({len(text)} 字符,dry-run 不落 src) -> {path}")
    return path


def land_traits_module(text: str) -> Path:
    """--land 落库:渲染全文写入 src 数据层真身。"""
    path = LAND_TARGET
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"[落库] cw_traits_data.py 全文落 src({len(text)} 字符) -> {path}")
    return path


def smoke_import_data_module(sys_path: Path, module: str) -> None:
    """数据模块 import 烟测:子进程 uv run 按真实模块名导入,验证数据层合法可导入。"""
    code = (
        "import sys\n"
        f"sys.path.insert(0, r'{sys_path}')\n"
        f"import {module} as m\n"
        "assert len(m.TRAITS) == len(m.trait_by_name)\n"
        "assert all(t.trait_name == n and m.TRAITS[t.trait_id] is t"
        " for n, t in m.trait_by_name.items())\n"
        "assert all(t.tiers == tuple(l.layer for l in t.layers)"
        " for t in m.TRAITS.values())\n"
        "print('import OK: TRAITS=%d trait_by_name=%d' % (len(m.TRAITS), len(m.trait_by_name)))\n"
    )
    proc = subprocess.run(
        ["uv", "run", "python", "-c", code], cwd=REPO,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise SystemExit(f"[烟测] {module} import 失败({sys_path}):\n{proc.stdout}\n{proc.stderr}")


def _config_ver_key(p: Path) -> tuple[int, int]:
    """config 快照文件名的版本序(数值比较,防 v4.10 字典序误排在 v4.7 前)。"""
    m = re.search(r"config_v(\d+)\.(\d+)", p.name)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def latest_config_path() -> Path:
    """plaza 缓存目录内最新版本 config 快照。"""
    cfgs = sorted(PLAZA_DIR.glob("config_v*.json"))
    if not cfgs:
        raise SystemExit(f"无 config 快照({PLAZA_DIR});先重采或显式传 --config")
    return max(cfgs, key=_config_ver_key)


class Report:
    """stdout 同步收行的报告器(收行落样本文件,验收凭据)。"""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def line(self, text: str = "") -> None:
        print(text)
        self.lines.append(text)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        print(f"[报告] 样本 -> {path}")


def main() -> None:
    ap = argparse.ArgumentParser(description="CW 羁绊多源聚合生成器(攻略广场骨架 + BWIKI/米游社wiki/攻略广场三源文案)")
    ap.add_argument("--config", default="", help="config 快照路径(默认 plaza 目录最新 config_v*.json)")
    ap.add_argument("--lineups", default="", help="帖 jsonl 路径(默认 plaza 目录 lineups_Hot.jsonl)")
    ap.add_argument("--refresh-bwiki", action="store_true", help="强制重拉 BWIKI 羁绊页(默认缓存命中即用)")
    ap.add_argument("--refresh-wiki", action="store_true", help="强制重拉米游社 wiki(默认缓存命中即用)")
    ap.add_argument("--land", action="store_true",
                    help="落库:全文写入 src/sr_od/application/currency_war/data/cw_traits_data.py"
                         "(默认 dry-run 只落 temp 预览,不碰 src)")
    args = ap.parse_args()

    cfg_path = Path(args.config) if args.config else latest_config_path()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    cfg = cfg.get("data", cfg)
    version = cfg["rpg_game_big_version"]
    lineups_path = Path(args.lineups) if args.lineups else PLAZA_DIR / "lineups_Hot.jsonl"
    report = Report()

    skeleton = build_skeleton(cfg)
    prop_map = load_prop_map(cfg)
    report.line(f"[骨架] {cfg_path.name} trait_info_list {len(cfg['trait_info_list'])} 条,"
                f"过滤 type {TRAIT_TYPES_IN_SCOPE} → {len(skeleton)} 条基座;prop_map {len(prop_map)} 项")

    products, render_warns = aggregate_posts(lineups_path, skeleton, prop_map)

    descs_by_tid = collect_trait_descs(cfg, prop_map)
    check_count_mode(skeleton, descs_by_tid)
    apply_count_mode(products)
    by_mode = {mode: [p["trait_name"] for p in products.values() if p["count_mode"] == mode]
               for mode in COUNT_MODE_ANCHORS}
    report.line(f"[count_mode] 覆盖表 {len(COUNT_MODE_OVERRIDES)} 条引文校验通过;"
                + "; ".join(f"{mode} = {names}" for mode, names in by_mode.items())
                + f";其余 {len(products) - len(COUNT_MODE_OVERRIDES)} 条 TOTAL")

    skel_diffs = crosscheck_skeleton(products, skeleton)
    report.line("[对拍-骨架] 聚合 trait_name/trait_type vs config 逐键:")
    if skel_diffs:
        for d in skel_diffs:
            report.line(f"  ✗ {d}")
    else:
        report.line(f"  ✓ 一致({len(skeleton)} 键,layers 覆盖无报警)")

    cov_diffs = crosscheck_full_coverage(products, cfg)
    report.line("[对拍-全覆盖] 聚合条数与 id 集合 vs config 过滤后全集:")
    if cov_diffs:
        for d in cov_diffs:
            report.line(f"  ✗ {d}")
    else:
        report.line(f"  ✓ 一致({len(products)} = {len(skeleton)} 条)")

    source_map, hidden_ids = derive_source_map()
    guard_rows, reg_extra_ids = check_source_coverage(source_map, cfg)
    n_cfg_roles = len(cfg.get("role_list") or [])
    report.line(f"[查表] 覆盖守卫:注册表派生映射 {len(source_map)} id vs config role_list {n_cfg_roles} id:")
    for d in guard_rows:
        report.line(f"  ✗ {d}")
    if reg_extra_ids:
        report.line(f"  - 注册表多出(config 无,版本倾斜仅报告): {reg_extra_ids}")
    if guard_rows:
        report.line("[result] FAIL——查表覆盖守卫不符")
        write_intermediate(products, version)
        report.save(REPORT_SAMPLE_DIR / f"gen_traits_report_v{version}.txt")
        raise SystemExit(1)
    report.line("  ✓ 派生映射 ⊇ config role_list 全部 id")

    hidden_rows, cfg_hidden = check_hidden_consistency(cfg, hidden_ids, source_map)
    hidden_filtered, unknown_by_tid, merge_note = translate_members(products, source_map, hidden_ids)
    if unknown_by_tid:
        report.line("[翻译] FAIL-CLOSED——以下 role_id 翻译失败(角色未建/已删?),禁静默丢弃:")
        for tid, rids in sorted(unknown_by_tid.items()):
            report.line(f"  ✗ {products[tid]['trait_name']}({tid}): {rids}")
        write_intermediate(products, version)
        report.save(REPORT_SAMPLE_DIR / f"gen_traits_report_v{version}.txt")
        raise SystemExit(1)
    report.line(f"[翻译] {len(products)} 条 role_ids → 规范名;{merge_note};"
                f"is_hide 过滤 {len(hidden_filtered)} 处:")
    for tid, rid, name in hidden_filtered:
        report.line(f"  - {products[tid]['trait_name']}({tid}): 过滤 {rid} {name}(is_hide=True)")
    if not hidden_filtered:
        report.line("  - 无")
    report.line(f"[查表] is_hide 口径核对(注册表派生 {sorted(hidden_ids)} vs config {sorted(cfg_hidden)}):")
    if hidden_rows:
        for d in hidden_rows:
            report.line(f"  ✗ {d}")
    else:
        report.line("  ✓ 一致")

    bond_index, name_sources = derive_bond_index(hidden_ids)
    member_info_rows, member_hard_rows = crosscheck_members(
        products, source_map, hidden_ids, bond_index, name_sources)
    report.line("[对拍-成员] trait.members vs 注册表自报派生(factions+schools+independent;集合全等):")
    for r in member_info_rows:
        report.line(f"  {r}")
    if member_hard_rows:
        for d in member_hard_rows:
            report.line(f"  ✗ {d}")
    else:
        report.line(f"  ✓ 一致({len(products)} 键;例外清单 {len(MEMBER_EXCEPTIONS)} 条)")

    # ---- 拉取与解析 BWIKI + 米游社 wiki,执行多源文案合并 ----
    trait_names = [b["trait_name"] for b in skeleton.values()]
    bwiki_raw = fetch_bwiki_traits(trait_names, args.refresh_bwiki, version)
    bwiki_parsed: dict[str, dict | None] = {}
    for name in sorted(trait_names):
        wt = bwiki_raw.get(name, "")
        parsed_bw, ws = parse_bwiki_trait(wt)
        bwiki_parsed[name] = parsed_bw
        render_warns.extend(f"[bwiki] {name}: {w}" for w in ws)

    items, parsed_wiki = fetch_wiki(args.refresh_wiki, version)
    ids = [it["content_id"] for it in items]
    contiguous = ids == list(range(ids[0], ids[-1] + 1)) if ids else False
    report.line(f"[wiki] 频道 240 共 {len(items)} 词条,content_id {ids[0]}-{ids[-1]}"
                f"({'连续' if contiguous else '不连续,人工复核'})")

    merge_rows = merge_trait_texts(products, bwiki_parsed, parsed_wiki)
    src_counts: dict[str, int] = {}
    for p in products.values():
        src_counts[p["desc_source"]] = src_counts.get(p["desc_source"], 0) + 1
    report.line(f"[多源合并] 优先级 {DESC_SOURCE_PRIORITY},显式指定 {len(DESC_SOURCE_OVERRIDES)} 条,"
                f"最终分布: {src_counts}")
    for row in merge_rows:
        report.line(f"  {row}")

    missing_in_wiki, wiki_rows = compare_wiki(products, items, parsed_wiki)
    report.line(f"[wiki] 缺收清单(产物有 wiki 无,共 {len(missing_in_wiki)} 条):")
    for name in missing_in_wiki:
        report.line(f"  - {name}")
    report.line(f"[wiki] 交叉比对差异 {len(wiki_rows)} 行(社区改写仅供参考):")
    for r in wiki_rows:
        report.line(f"  {r}")

    if render_warns:
        uniq = sorted(set(render_warns))
        report.line(f"[渲染] 警告 {len(render_warns)} 处(去重 {len(uniq)} 种,未知标签/属性需补档):")
        for w in uniq:
            report.line(f"  - {w}")
    else:
        report.line("[渲染] 无警告,三源富文本标签全部解析干净")

    hard_diffs = skel_diffs + cov_diffs + hidden_rows + member_hard_rows
    if hard_diffs:
        report.line(f"[result] FAIL——对拍不一致 {len(hard_diffs)} 条(骨架 {len(skel_diffs)}"
                    f"/全覆盖 {len(cov_diffs)}/隐藏口径 {len(hidden_rows)}"
                    f"/成员 {len(member_hard_rows)})")
        write_intermediate(products, version)
        report.save(REPORT_SAMPLE_DIR / f"gen_traits_report_v{version}.txt")
        raise SystemExit(1)

    write_intermediate(products, version)
    module_text = render_traits_module(products, version)
    preview_path = write_traits_preview(module_text)
    smoke_import_data_module(preview_path.parent, "cw_traits_data")
    report.line(f"[烟测] cw_traits_data.py 预览 import 通过 -> {preview_path}")
    if args.land:
        land_path = land_traits_module(module_text)
        smoke_import_data_module(REPO / "src", "sr_od.application.currency_war.data.cw_traits_data")
        report.line(f"[落库] {land_path}(src 真身完整模块名 import 烟测通过)")
    report.line("[result] PASS——骨架/全覆盖/成员对拍零 diff,count_mode 引文校验通过;"
                + ("已落库 src 数据层,预览落 temp 供比对"
                   if args.land else "预览 dry-run 落 temp(--land 落库 src)"))
    report.save(REPORT_SAMPLE_DIR / f"gen_traits_report_v{version}.txt")


if __name__ == "__main__":
    main()
