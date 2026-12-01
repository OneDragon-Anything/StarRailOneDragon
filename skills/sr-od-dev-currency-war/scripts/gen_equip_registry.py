"""装备获取:拉官方配置和 BWIKI 页面,合成一份装备表,生成 cw_equipment_data.py。

装备表里的每一条都有来处,来处写在 ``source`` 字段里:

1. **官方攻略广场配置**(官方数据):``equipment_list`` 的全部条目,加从合成路线里展开出来的合成材料。
   本地快照 ``.debug/game_data/currency_war/plaza/config_v<版本>.json``,``plaza_fetch.py config`` 拉的。
   类别、效果、合成路线、基础属性都照官方写的落,不改。``source`` = 官方的数字 id。
2. **BWIKI**(玩家编辑站,wiki.biligame.com/sr):官方配置里没有、游戏里有的装备,目前是银狼LV.999 的骇客改件。
   只取「类型」在 ``BWIKI_PULL_TYPES`` 里、「实装版本」等于官方配置版本的那些页面。本地快照
   ``.debug/game_data/currency_war/bwiki/equip_pages_v<版本>_<抓取日期>.json``。``source`` = ``bwiki:<页面名>``。
   BWIKI 不是官方数据,效果原文可能和游戏里有出入;条目标了来处,用的人自己判断。
3. **手工登记**(没有任何在线来源):``data/cw_equipment_extra_data.py`` 的 ``EXTRA_EQUIPS``,名字、类别照抄,效果留空。
   ``source`` 为空。

**BWIKI 的页面怎么变成装备表的一条**:一页里可能有几个赛季的模板块,只取「实装版本」等于当前版本的那块。
同一件装备按档分成几页(数据拷贝仪 LV.1 / LV.2 / LV.3,欢愉卡带 / 欢愉卡带+),图标是同一张,认装备只能认到是哪一件,
所以并成一条:效果里一档一行,写成「页面名：效果（基础属性 …）」。只有一页的,效果照抄,基础属性拆进 ``props``。
页面名去掉档位后缀就是装备名——游戏里叫什么,页面就叫什么,不改。

**别名**:装备名里有不好打、不好读的符号时,在 ``data/cw_equipment_extra_data.py`` 的 ``EQUIP_ALIASES`` 里给它起别名。
本脚本把别名填进每条的 ``aliases``,并检查别名不跟任何装备名、别的别名相同。查询工具按别名也查得到;
图标文件名放不了装备名里的符号时,用别名当文件名。

**基础名称**:每条装备的 ``basic_names``(看图标就能叫出的名字)按 ``data/cw_equipment_basic_names_data.py`` 的
「类别 → 基础名称」和「单件 → 基础名称」填。形态(阿哈装备、剧本装备)不填进装备表——同一件装备可带可不带,
读画面时认出角标才带上。规范见 ``references/equipment-definition.md``。

**图标**:不在这个脚本里入库(模板库人工入库)。生成后核对一遍并打印:图标库里有、装备表里没有的名字;
装备表里有、图标库里没有图的名字(特权装备和原来的进阶装备同图,不单独算)。核对结果只报告,不拦——
拦人的地方在测试仓 ``test_cw_equipment_basic_names_data.py``。

== 用法(项目根运行)==
    uv run python skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py
        → 读本地两份快照(官方配置、BWIKI),对拍旧装备表,覆盖写 cw_equipment_data.py
    uv run python skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py --refresh
        → 先重新拉官方配置(走 plaza_fetch)和 BWIKI 页面,再生成。BWIKI 拒绝访问(请求太频繁会被暂时拦)时
          直接报错,旧快照不动,过几分钟再跑。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PLAZA_DIR = REPO / ".debug/game_data/currency_war/plaza"
BWIKI_DIR = REPO / ".debug/game_data/currency_war/bwiki"
OUT_PATH = REPO / "src/sr_od/application/currency_war/data/cw_equipment_data.py"
#: 装备图标库目录:一张图对一条装备,或者对共用这一张的几条;文件名 = 模板名(装备名或它的别名;几条共用一张时是其中
#: 类别不带角标那一条的,填法见 ``with_templates``)。认装备栏、认穿戴装备、开拓商店认列车改件都从这里取图
ICON_DIR = REPO / "assets/template/cw_equip"

BWIKI_API = "https://wiki.biligame.com/sr/api.php"
BWIKI_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
BWIKI_TEMPLATE = "装备图鉴"
#: 两次请求之间的停顿,和被拒绝后的等待(秒)。BWIKI 连着十几次请求就会回 HTTP 567,所以要慢、要退避
BWIKI_PAUSE_S = 0.5
BWIKI_RETRY_WAIT_S: tuple[int, ...] = (5, 20, 60)


# ===== 通用小工具 =====

def _norm_name(raw: str) -> str:
    """装备名规范形:• 统一 ·(机械规则,与角色域同款)。"""
    return raw.replace(chr(0x2022), chr(0x00B7))


def _strip_tags(desc: str) -> str:
    """剥富文本标签保纯文本。desc 里的 ``\\\\n`` 是转义字面,**保留字面**
    (还原成真换行会破坏生成产物的 Python 字符串字面量语法)。
    剥掉尾部的「只剩标签」实时计数行——``<variable>`` 运行时占位被剥空后,
    留下的「【饭店星级】：」空标签行(黄金大饭店六件餐品改件实抓);数值
    游戏运行时才算得出来,静态表里只留空标签是脏数据。只锚尾部(该计数行
    恒在效果末尾),不动正文里的合法「【名】：内容」行。分隔换行两种口径
    都收:真换行与字面 ``\\n`` 两字串(官方 desc 用字面,见上)。"""
    text = re.sub(r"<[^>]+>", "", desc)
    return re.sub(r"(?:\n|\\n|[ \t])*【[^】]+】：(?:\n|\\n|[ \t])*$", "", text)


def _stacking(effect: str) -> bool:
    """效果可叠加:含「可叠加」「叠加N层」→ True(文本推断;实机抽检另账)。"""
    return ("可叠加" in effect) or bool(re.search(r"叠加\s*\d+\s*层", effect))


def _props(pe: dict) -> tuple[tuple[str, str], ...]:
    """plaza equipment 条目 → 结构化数值 ((属性名, 数值), ...)。"""
    return tuple((p["name"], p.get("num") or "") for p in (pe.get("properties") or []))


def _recipes(pe: dict) -> tuple[tuple[str, ...], ...]:
    """plaza compose_list → 官方合成路线 (((材料名), ...), ...);多路线全收(宝钻 3 路)。"""
    routes: list[tuple[str, ...]] = []
    for c in pe.get("compose_list") or []:
        ch = tuple(_norm_name(x["name"]) for x in (c.get("childrens") or []))
        if len(ch) >= 2:
            routes.append(ch)
    return tuple(routes)


# ===== 来源一:官方攻略广场配置 =====

def latest_config_path() -> Path:
    """缓存目录最新版 config:glob 后按解析出的版本数字比较取最大
    (禁字符串词序比较——``v4.10`` 词序小于 ``v4.7`` 的陷阱)。"""
    candidates: list[tuple[tuple[int, ...], Path]] = []
    for p in PLAZA_DIR.glob("config_v*.json"):
        m = re.fullmatch(r"config_v(\d+(?:\.\d+)*)\.json", p.name)
        if m:
            candidates.append((tuple(int(x) for x in m.group(1).split(".")), p))
    if not candidates:
        raise FileNotFoundError(f"{PLAZA_DIR} 下无 config_v*.json 快照,先跑本脚本 --refresh")
    return max(candidates, key=lambda pair: pair[0])[1]


def collect_official(cfg: dict) -> list[dict]:
    """官方条目直灌:category_name 原样直落(不自造归类);effect = desc 剥
    富文本标签;source = plaza 数字 id(溯源主键;icon URL 带资源 hash 会变,
    不可作键)。特权条目独立登记(自带翻倍 properties,名字不同不撞键)。
    ``icon`` 只在生成时用来找出「共用同一张图」的条目(见 ``with_templates``),
    不写进注册表。
    API 字段 ``ability_name``(全空)、``priority``(类别级排序码,条目级无
    信息量)、数字码 ``category`` 不登记。"""
    entries: list[dict] = []
    for pe in cfg["equipment_list"]:
        desc = _strip_tags(pe.get("desc") or "")
        entries.append({"name": _norm_name(pe["name"]),
                        "category": pe.get("category_name") or "",
                        "effect": desc,
                        "stacking": _stacking(desc),
                        "source": str(pe["id"]),
                        "icon": pe.get("icon") or "",
                        "recipes": _recipes(pe),
                        "props": _props(pe)})
    return entries


def derive_materials(cfg: dict) -> list[dict]:
    """compose_list 子件展开去重 → 合成材料派生条目。

    类别取官方写在材料条目上的类别名(红钻、蓝钻是「钻石」,不是简易装备;垃圾袋官方填「?」)。
    官方没写类别名的留空,不自己归成某一类——留空的条目没有基础名称,测试仓的一致性测试会拦下;
    条目自带子件 id 与 desc/properties。
    """
    seen: dict[str, dict] = {}
    for pe in cfg["equipment_list"]:
        for route in pe.get("compose_list") or []:
            for ch in route.get("childrens") or []:
                nm = _norm_name(ch["name"])
                if nm in seen:
                    continue
                desc = _strip_tags(ch.get("desc") or "")
                seen[nm] = {"name": nm,
                            "category": ch.get("category_name") or "",
                            "effect": desc,
                            "stacking": _stacking(desc),
                            "source": str(ch["id"]),
                            "recipes": _recipes(ch),
                            "props": _props(ch)}
    return list(seen.values())


def refresh_official_config() -> None:
    """重新拉官方配置(走同目录的 ``plaza_fetch.py``,它负责落快照和 manifest)。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import plaza_fetch  # noqa: PLC0415  同目录脚本,没有包路径

    plaza_fetch.fetch_config()


# ===== 来源二:BWIKI =====

def _bwiki_get(**params: str) -> dict:
    """打一次 BWIKI 接口;连不上或被拒绝时按 ``BWIKI_RETRY_WAIT_S`` 退避重试,重试完还失败才报错。"""
    params.setdefault("format", "json")
    url = f"{BWIKI_API}?{urllib.parse.urlencode(params)}"
    last: Exception | None = None
    for wait in BWIKI_RETRY_WAIT_S:
        try:
            req = urllib.request.Request(url, headers=BWIKI_HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read())
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(wait)
            continue
        time.sleep(BWIKI_PAUSE_S)
        if "error" in data:
            raise RuntimeError(f"BWIKI 接口报错: {data['error']}")
        return data
    raise RuntimeError("BWIKI 连不上或拒绝访问(请求太频繁会被暂时拦)。已有的快照照常能用;过几分钟再跑 --refresh。"
                       ) from last


def bwiki_search_titles(type_name: str) -> tuple[list[str], int]:
    """全文搜「源码里含 类型=<某类型>」的页面名,返回(页面名, 搜索命中总数)。
    命中总数大于页面数说明一次没拿全,调用方要报出来。"""
    data = _bwiki_get(action="query", list="search", srsearch=f'insource:"类型={type_name}"',
                      srlimit="500", srprop="")
    hits = data.get("query", {}).get("search", [])
    return [h["title"] for h in hits], int(data.get("query", {}).get("searchinfo", {}).get("totalhits", len(hits)))


def bwiki_batch_wikitext(titles: list[str]) -> dict[str, str]:
    """批量取页面源码(MediaWiki 一次最多 50 页)。"""
    out: dict[str, str] = {}
    for i in range(0, len(titles), 50):
        data = _bwiki_get(action="query", prop="revisions", rvprop="content", rvslots="main",
                          titles="|".join(titles[i:i + 50]))
        for p in data.get("query", {}).get("pages", {}).values():
            revs = p.get("revisions")
            if revs:
                out[p["title"]] = revs[0]["slots"]["main"]["*"]
    return out


def template_blocks(text: str, name: str) -> list[str]:
    """取出 wikitext 里每个 ``{{<name> … }}`` 模板的内部文本。模板里还会嵌 ``{{PAGENAME}}``,
    所以要数花括号层数找到真正的结尾,不能用非贪婪匹配。"""
    out: list[str] = []
    key = "{{" + name
    i = 0
    while True:
        j = text.find(key, i)
        if j < 0:
            return out
        depth, k = 0, j
        while k < len(text):
            if text.startswith("{{", k):
                depth += 1
                k += 2
            elif text.startswith("}}", k):
                depth -= 1
                k += 2
                if depth == 0:
                    break
            else:
                k += 1
        out.append(text[j + len(key):k - 2])
        i = k


def parse_equip_templates(wikitext: str) -> list[dict[str, str]]:
    """一页源码里的每个装备模板块 → 参数字典(键、值都去了首尾空白)。
    一页可能按赛季放了好几块(欢愉卡带页里有「入画奇航」和「零和博弈」两块),所以返回列表。
    空白只认空格和制表符,不认换行——值是空的参数(「|获取方式=」)后面紧跟下一行,
    用 ``\\s*`` 会把换行吃掉、把下一行并进这个空值里。"""
    out: list[dict[str, str]] = []
    for blk in template_blocks(wikitext, BWIKI_TEMPLATE):
        params: dict[str, str] = {}
        for m in re.finditer(r"\n\|[ \t]*([^|=\n]+?)[ \t]*=[ \t]*(.*?)(?=\n\||\Z)", blk, re.S):
            params[m.group(1).strip()] = _strip_tags(re.sub(r"<!--.*?-->", "", m.group(2))).strip()
        out.append(params)
    return out


def current_blocks(wikitext: str, version: str, pull_types: tuple[str, ...]) -> list[dict[str, str]]:
    """一页里属于当前版本、属于要取的类型的模板块。"""
    return [b for b in parse_equip_templates(wikitext)
            if b.get("实装版本", "") == version and b.get("类型", "") in pull_types]


def _level_key(title: str) -> tuple[int, int]:
    """页面名的档位顺序:不带后缀的在前,然后 LV.1、LV.2…,最后带「+」的。"""
    m = re.search(r"LV\.(\d+)$", title)
    if m:
        return 1, int(m.group(1))
    return (2, 0) if title.endswith("+") else (0, 0)


def _base_page_name(title: str) -> str:
    """页面名去掉档位后缀(LV.n 或 +)= 这一件装备在 BWIKI 上的名字。"""
    return re.sub(r"(LV\.\d+|\+)$", "", title)


def _bwiki_props(text: str) -> tuple[tuple[str, str], ...]:
    """BWIKI 的「基础属性」文本(「速度增幅10%」或「前台强度99%、速度增幅99%」)→ ((属性名, 数值), ...)。"""
    out: list[tuple[str, str]] = []
    for part in text.split("、"):
        m = re.fullmatch(r"\s*(.+?)\s*(\d+%?)\s*", part)
        if m:
            out.append((m.group(1), m.group(2)))
    return tuple(out)


def bwiki_fetch(version: str, pull_types: tuple[str, ...]) -> dict:
    """从 BWIKI 拉「要取的类型」的全部页面,只留有当前版本模板块的那些,连同抓取时间存成快照。"""
    titles: set[str] = set()
    total = 0
    for type_name in pull_types:
        found, hits = bwiki_search_titles(type_name)
        titles.update(found)
        total += hits
    if total > len(titles):
        print(f"[BWIKI] 警告:搜索命中 {total} 页,只拿到 {len(titles)} 个页面名,可能没拿全")
    texts = bwiki_batch_wikitext(sorted(titles))
    pages = {t: tx for t, tx in texts.items() if current_blocks(tx, version, pull_types)}
    now = datetime.now()
    return {"version": version,
            "fetched_at": now.strftime("%Y-%m-%d %H:%M"),
            "fetched_on": now.strftime("%Y%m%d"),
            "pages": pages}


def bwiki_snapshot(version: str, pull_types: tuple[str, ...], refresh: bool) -> tuple[dict, str]:
    """读本地 BWIKI 快照(版本相同的最新一份);没有、或者要求刷新,就重新拉。返回(快照, 文件名)。"""
    if not refresh and BWIKI_DIR.is_dir():
        found = sorted(BWIKI_DIR.glob(f"equip_pages_v{version}_*.json"))
        if found:
            return json.loads(found[-1].read_text(encoding="utf-8")), found[-1].name
    snap = bwiki_fetch(version, pull_types)
    BWIKI_DIR.mkdir(parents=True, exist_ok=True)
    path = BWIKI_DIR / f"equip_pages_v{version}_{snap['fetched_on']}.json"
    path.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    return snap, path.name


def bwiki_entries(pages: dict[str, str], version: str, pull_types: tuple[str, ...]) -> list[dict]:
    """BWIKI 快照里的页面 → 装备表条目,一件一条(按页面名去掉档位后缀归并)。

    ``source`` 写 ``bwiki:<这件装备在 BWIKI 上的名字>``,和官方条目的数字 id 分得开。
    """
    by_item: dict[str, list[tuple[str, dict[str, str]]]] = {}
    for title, wikitext in pages.items():
        blocks = current_blocks(wikitext, version, pull_types)
        if blocks:
            by_item.setdefault(_base_page_name(title), []).append((title, blocks[0]))
    entries: list[dict] = []
    for base, items in by_item.items():
        items.sort(key=lambda ti: _level_key(ti[0]))
        if len(items) == 1:
            blk = items[0][1]
            effect = blk.get("描述", "")
            props = _bwiki_props(blk.get("基础属性", ""))
        else:
            # 一档一行;官方条目里的换行就是「反斜杠 + n」两个字面,这里保持同一种写法
            lines = []
            for title, blk in items:
                line = f"{title}：{blk['描述']}" if blk.get("描述") else title
                if blk.get("基础属性"):
                    line += f"（基础属性 {blk['基础属性']}）"
                lines.append(line)
            effect = "\\n".join(lines)
            props = ()
        entries.append({"name": _norm_name(base),
                        "category": items[0][1]["类型"],
                        "effect": effect,
                        "stacking": _stacking(effect),
                        "source": f"bwiki:{base}",
                        "recipes": (),
                        "props": props})
    return entries


def bwiki_summary(pages: dict[str, str], version: str, pull_types: tuple[str, ...]) -> list[str]:
    """给人看的清单:每件装备有哪些档、BWIKI 写的获取途径和适配角色。"""
    by_item: dict[str, list[str]] = {}
    obtain: dict[str, str] = {}
    for title, wikitext in pages.items():
        blocks = current_blocks(wikitext, version, pull_types)
        if blocks:
            base = _base_page_name(title)
            by_item.setdefault(base, []).append(title)
            obtain[base] = f"{blocks[0].get('获取途径', '')} / {blocks[0].get('适配角色', '')}"
    lines = []
    for base in sorted(by_item):
        lines.append(f"  {base}({'、'.join(sorted(by_item[base], key=_level_key))})"
                     f" 获取途径/适配角色 = {obtain[base]}")
    return lines


# ===== 来源三:手工登记 =====

def collect_extra() -> list[dict]:
    """手工登记的装备(没有任何在线来源)→ 装备表条目(名字、类别照抄;效果/配方/属性留空)。"""
    from sr_od.application.currency_war.data.cw_equipment_extra_data import EXTRA_EQUIPS

    return [{"name": e.name, "category": e.category, "effect": "", "stacking": False,
             "source": "", "recipes": (), "props": ()} for e in EXTRA_EQUIPS]


# ===== 合成、写文件 =====

def with_basic_names(entries: list[dict]) -> list[dict]:
    """给每条填基础名称 ``basic_names``:类别对应 + 单件对应(单一源 = ``cw_equipment_basic_names_data``)。
    填出来的基础名称是否都在名录里、每个类别是否都有对应,由测试仓 ``test_cw_equipment_basic_names_data.py`` 核对。"""
    from sr_od.application.currency_war.data.cw_equipment_basic_names_data import (
        CATEGORY_BASIC_NAMES,
        ITEM_BASIC_NAMES,
    )

    for e in entries:
        e["basic_names"] = (tuple(CATEGORY_BASIC_NAMES.get(e["category"], ()))
                            + tuple(ITEM_BASIC_NAMES.get(e["name"], ()))
        )
    return entries


def with_aliases(entries: list[dict]) -> list[dict]:
    """给每条填别名 ``aliases``(单一源 = ``cw_equipment_extra_data`` 的 ``EQUIP_ALIASES``,按装备名查)。"""
    from sr_od.application.currency_war.data.cw_equipment_extra_data import (
        EQUIP_ALIASES,
    )

    for e in entries:
        e["aliases"] = tuple(EQUIP_ALIASES.get(e["name"], ()))
    return entries


def with_templates(entries: list[dict]) -> list[dict]:
    """给每条填 ``template``:认这件装备用的模板名(= 图标库 ``assets/template/cw_equip`` 里文件名去掉后缀)。

    规范 = 开发 skill ``references/equipment-definition.md``「模板」一节。填法:
    1. 一条装备的「自带模板名」= 第一个别名;没有别名就是装备名(装备名放不进文件名时用别名当文件名)。
    2. 官方条目里图标地址相同的几条共用一张图。组里只有一条 → ``template`` = 自带模板名。
    3. 组里有多条 → 组里「类别不带角标」的必须恰好一条(叫底),其余每一条的类别都带角标、角标互不相同;
       不满足就报错、不写文件(识别按角标在共用一张图的几条之间选名字,这个形状是它的前提)。满足 → 每一条的
       ``template`` = 底的自带模板名。
    4. 没有图标地址的条目(合成材料、BWIKI、手工登记)→ ``template`` = 自带模板名。
    类别带不带角标,单一源 = ``cw_equipment_basic_names_data`` 的 ``EQUIP_BASIC_NAMES``。
    """
    from sr_od.application.currency_war.data.cw_equipment_basic_names_data import (
        EQUIP_BASIC_NAMES,
    )

    def own(e: dict) -> str:
        return e["aliases"][0] if e["aliases"] else e["name"]

    def badge_of(e: dict) -> str:
        basic_name = EQUIP_BASIC_NAMES.get(e["category"])
        return basic_name.badge if basic_name is not None else ""

    by_icon: dict[str, list[dict]] = {}
    for e in entries:
        e["template"] = own(e)
        if e.get("icon"):
            by_icon.setdefault(e["icon"], []).append(e)
    for members in by_icon.values():
        if len(members) < 2:
            continue
        base = [e for e in members if not badge_of(e)]
        others = [e for e in members if badge_of(e)]
        badges = [badge_of(e) for e in others]
        if len(base) != 1 or len(set(badges)) != len(badges):
            raise ValueError(f"图标地址相同的几条装备分不出谁是谁(要恰好一条类别不带角标,其余各带不同的角标): "
                             f"{[(e['name'], e['category']) for e in members]}——认画面时分不出这几条,先理清它们在图标上的记号")
        for e in members:
            e["template"] = own(base[0])
    return entries


def load_baseline() -> dict[str, object]:
    """importlib 动态加载现有注册表文件作对拍基准。加载前必须先注册
    ``sys.modules``(dataclass 装饰器回查 ``cls.__module__`` 的既有坑)。"""
    import importlib.util

    mod_name = "cw_equipment_data_baseline"
    spec = importlib.util.spec_from_file_location(mod_name, OUT_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(mod_name, None)
    return {e.name: e for e in mod.EQUIPMENTS.values()}


def render_module(entries: list[dict], season: str) -> str:
    """entries → 模块全文(_MODULE_TEMPLATE 占位填充)。分组按首现序
    (官方条目 config 序在前,派生合成材料收尾),确定性输出。"""
    by_cat: dict[str, list[dict]] = {}
    for e in entries:
        by_cat.setdefault(e["category"], []).append(e)

    eq_lines: list[str] = []
    counts: list[str] = []
    for cat, es in by_cat.items():
        counts.append(f"{cat} {len(es)}")
        eq_lines.append(f"    # —— {cat}({len(es)}) ——")
        for e in es:
            eff = e["effect"].replace('"', '\\"')
            stk = "True" if e["stacking"] else "False"
            extra = ""
            if e["recipes"]:
                extra += f", recipes={e['recipes']!r}"
            if e["props"]:
                extra += f", props={e['props']!r}"
            if e.get("basic_names"):
                extra += f", basic_names={e['basic_names']!r}"
            if e.get("aliases"):
                extra += f", aliases={e['aliases']!r}"
            extra += f", template={e['template']!r}"
            eq_lines.append(
                f'    _eq("{e["name"]}", "{e["category"]}", "{eff}", '
                f'{stk}, "{e["source"]}"{extra}),')
        eq_lines.append("")

    return (_MODULE_TEMPLATE
            .replace("__ENTRIES__", "\n".join(eq_lines))
            .replace("__TOTAL__", str(len(entries)))
            .replace("__COUNTS__", " / ".join(counts))
            .replace("__SEASON__", season))


def icon_report(entries: list[dict]) -> tuple[list[str], list[str]]:
    """图标库和装备表对不对得上,按 ``template`` 核(先跑 ``with_templates``)。
    返回(图标库有、装备表没有的, 装备表有、图标库没有图的)。"""
    icons: set[str] = set()
    if ICON_DIR.is_dir():
        icons.update(p.stem for p in ICON_DIR.glob("*.png"))
    used = {e["template"] for e in entries if e.get("template")}
    missing = [e["name"] for e in entries if e.get("template") and e["template"] not in icons]
    return sorted(icons - used), missing


def main() -> None:
    parser = argparse.ArgumentParser(description="装备获取 + 生成 cw_equipment_data.py")
    parser.add_argument("--config", default="", help="官方配置快照路径(默认 = plaza 缓存目录里版本最新的 config_v*.json)")
    parser.add_argument("--refresh", action="store_true", help="先重新拉官方配置和 BWIKI 页面,再生成")
    args = parser.parse_args()

    from sr_od.application.currency_war.data.cw_equipment_extra_data import (
        BWIKI_PULL_TYPES,
    )

    if args.refresh:
        refresh_official_config()
    cfg_path = Path(args.config) if args.config else latest_config_path()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    cfg = cfg.get("data", cfg)
    season = cfg_path.stem.removeprefix("config_")
    version = season.removeprefix("v")

    official = collect_official(cfg)
    materials = derive_materials(cfg)
    snap, snap_name = bwiki_snapshot(version, BWIKI_PULL_TYPES, args.refresh)
    bwiki = bwiki_entries(snap["pages"], version, BWIKI_PULL_TYPES)
    extra = collect_extra()
    print(f"[来源] 官方配置 {cfg_path.name}:官方 {len(official)} 件 + 合成材料 {len(materials)} 件")
    print(f"[来源] BWIKI 快照 {snap_name}({snap.get('fetched_at', '?')} 抓取,{len(snap['pages'])} 页):"
          f"{len(bwiki)} 件,类型 {'、'.join(BWIKI_PULL_TYPES)}")
    for line in bwiki_summary(snap["pages"], version, BWIKI_PULL_TYPES):
        print(line)
    print(f"[来源] 手工登记 {len(extra)} 件:{'、'.join(e['name'] for e in extra)}")

    entries = with_templates(with_aliases(with_basic_names(official + materials + bwiki + extra)))
    names = [e["name"] for e in entries]
    # 装备名和别名放在一起查重:别名撞了别的装备名,按别名查就会查到别的装备
    labels = names + [alias for e in entries for alias in e["aliases"]]
    dup = sorted({n for n in labels if labels.count(n) > 1})
    if dup:
        raise ValueError(f"装备名和别名里有重复的写法(按名字或别名查会查错): {dup}"
                         "——BWIKI 页面、手工登记或 EQUIP_ALIASES 里的写法撞了,看哪个该留")
    official_set = {e["name"] for e in official}

    old = load_baseline()
    old_set, new_set = set(old), set(names)
    dropped = sorted(old_set - new_set)
    added = sorted(new_set - old_set)
    kept = old_set & new_set
    print(f"[对拍] 基准 {cfg_path.name}:旧注册表 {len(old)} 件 vs 新注册表 {len(entries)} 件")
    print(f"[对拍] 保留 {len(kept)}(官方侧 {len(kept & official_set)}"
          f" + 其余来源 {len(kept - official_set)})"
          f" / 掉出 {len(dropped)} / 新增 {len(added)}")
    if dropped:
        print("[掉出清单](供模板清理与消费方迁移参考):")
        for n in dropped:
            print(f"  - {n}")
    if added:
        print("[新增清单]:")
        for n in added:
            print(f"  + {n}")
    stray, missing = icon_report(entries)
    print(f"[图标核对] 图标库有、装备表没有:{stray or '无'};装备表有、图标库没有图:{missing or '无'}")

    OUT_PATH.write_text(render_module(entries, season), encoding="utf-8")
    print(f"写全量注册表 → {OUT_PATH}({len(entries)} 件,基准 {season})")


# 模块模板(生成器用占位符 .replace 填充;字面花括号无需转义。
# 勿手改生成产物 —— 改模板/重跑生成器再落盘)
_MODULE_TEMPLATE = '''"""货币战争 装备领域模型(Equipment + EQUIPMENTS 全量注册表;meta 层,数据基准 __SEASON__)。

**生成**:本文件由 ``skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py`` 生成(**勿手改**;
重跑 ``uv run python skills/sr-od-dev-currency-war/scripts/gen_equip_registry.py``,加 ``--refresh``
会先重新拉官方配置和 BWIKI 页面;覆盖写前先对拍旧文件,stdout 掉出/新增清单)。

**数据来源(三路,来处写在每条的 ``source`` 里)**:
- 官方攻略广场配置 ``equipment_list``(快照 ``.debug/game_data/currency_war/plaza/config_v*.json``):每条含效果全文、
  结构化基础属性、合成配方链;合成材料从各条目的合成路线里展开,类别取官方写在材料条目上的类别名
  (「简易装备」8 件、红钻蓝钻是「钻石」、垃圾袋是「?」)。特权条目独立登记(「XX·特权」自带数值翻倍)。
  ``source`` = 官方数字 id。
- BWIKI(玩家编辑站,不是官方数据):官方配置里没有的装备,现为银狼LV.999 的骇客改件。同一件按档分几页,
  并成一条,效果里一档一行。``source`` = ``bwiki:<页面名>``。效果原文可能和游戏里有出入,用的人自己判断。
- 手工登记(``data/cw_equipment_extra_data.py``,没有任何在线来源):名字、类别照抄,效果留空。``source`` 为空。
装备图标模板不在本文件——模板库人工入库,每条用哪张见下面的「模板」。

**基础名称(basic_names)**:看图标就能叫出的名字。生成器按
``data/cw_equipment_basic_names_data.py`` 的 ``CATEGORY_BASIC_NAMES`` / ``ITEM_BASIC_NAMES`` 填;
形态(阿哈装备、剧本装备)不在这里——同一件装备可带可不带,读画面时认出角标才带上。
规范 = 开发 skill ``references/equipment-definition.md``。

**别名(aliases)**:装备名照游戏里的叫法写,不改。名字里有不好打、不好读的符号时给它起别名,查询时用别名也查得到
(``get_equip`` 认别名)。图标文件名可以是装备名,也可以是它的别名。

**模板(template)**:认这件装备用的图标模板名(图标库 ``assets/template/cw_equip`` 里文件名去掉后缀)。生成器按
``with_templates`` 填:每条默认用自己的装备名(有别名用第一个别名);官方数据里图标地址相同的几条共用一张,
都写其中类别不带角标那一条的。认画面时共用一张图的几条按角标分,在 ``cw_equipment.py``。

**用途**:装备规范名单一真相源 —— COMP_LIBRARY.key_equips / 补给决策 / equip_fit 引用规范装备名。
装备身份默认 bot 跟踪(部署/备战栏),视觉库作恢复旁路。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Equipment:
    """单件装备。"""
    name: str           # 规范名(• 统一 ·)
    category: str       # 官方分类名直落:进阶装备/特权装备/星徽/餐品改件/列车改件/宝钻/固有装备;合成材料按官方材料条目上的类别名(简易装备/钻石/?);BWIKI 来的按它写的类型(骇客改件)
    effect: str         # 效果纯文本(desc 剥富文本标签;\\n 为字面换行)
    stacking: bool      # 效果可叠加(「可叠加/叠加N层」→True;文本推断,实机抽检另账)
    source: str = ""    # 来处:官方数字 id / bwiki:<页面名> / 空 = 手工登记
    recipes: tuple[tuple[str, ...], ...] = ()   # 官方合成路线(材料名组),多路线全收;空 = 该条无 compose(特权/固有等)
    props: tuple[tuple[str, str], ...] = ()     # 结构化基础属性 (属性名, 数值) —— plaza properties 直取
    basic_names: tuple[str, ...] = ()           # 基础名称(看图标就能叫出的名字);名录和对应规则在 cw_equipment_basic_names_data,别处不写
    aliases: tuple[str, ...] = ()               # 别名(查询时可以用来代替装备名);装备名照游戏里的叫法不改,别名的单一源在 cw_equipment_extra_data 的 EQUIP_ALIASES
    template: str = ""                          # 认这件装备用的图标模板名(assets/template/cw_equip 里文件名去掉后缀);两条共用一张图时相同,识别按角标分


def _eq(name: str, category: str, effect: str, stacking: bool, source: str = "",
        recipes: tuple[tuple[str, ...], ...] = (),
        props: tuple[tuple[str, str], ...] = (),
        basic_names: tuple[str, ...] = (),
        aliases: tuple[str, ...] = (),
        template: str = "") -> Equipment:
    return Equipment(name=name, category=category, effect=effect, stacking=stacking,
                     source=source, recipes=recipes, props=props, basic_names=basic_names,
                     aliases=aliases, template=template)


EQUIP_TOOL_CATEGORY: str = '工具'
"""注册表装备分类学里的「工具」类名(不可 drag 穿戴,只能拖到装备/角色上
消耗使用)。分类全集单一源 = 本文件 ``Equipment.category`` 字段注释;
消费 = kernel 判据面(`cw_equip_wear_plan` 穿戴候选过滤,import 本常量);
按名定位读已随工具原子族坐标显式化退役(原 `prep_actions._owned_grid_locate`),
坐标伴随域 = gs.owned_equip_xy(观察装配点写入),发出面坐标源 + 记账面
反查键(穿装与工具原子两类);工具消费 = `CwActionToolUseOp`;
禁再写本地平行定义。

[v4.7 待裁] v4.7 官方 7 类(进阶装备/特权装备/星徽/餐品改件/列车改件/
宝钻/固有装备)无「工具」类,旧工具 7 件全部不在官方名单——本常量判据
失效。暂保留旧值防断裂消费面(cw_equip_env / cw_equip_wear_plan /
cw_gain_chain / cw_investments / mandate.py);实机确认 v4.7 消耗品形态
后重裁迁移。"""


CONSUMABLE_EQUIP_CATEGORIES: frozenset[str] = frozenset(
    {EQUIP_TOOL_CATEGORY, '特殊'})
"""消耗品类别判据单一源(「工具」= 本文件 EQUIP_TOOL_CATEGORY 常量引名,
零第二字面量;「特殊」字面只在此写一次)。口径出处 = 右侧装备栏读数里
「装备 + 消耗品混排」的分类:类别落在本集合里的算消耗品,其余算装备。
消费 = kernel 判据面(空仓经验条件谓词
check_strategy_empty_equip_xp 的「消耗品除外」豁免);禁再写本地平行定义。

[v4.7 待裁] 官方 7 类无「工具」「特殊」类(旧工具 7 件不在官方名单;宝钻
1 件单列且可穿戴非消耗品)——两键判据失效。暂保留旧值防断裂消费面
(同 EQUIP_TOOL_CATEGORY 消费面);实机确认 v4.7 消耗品形态后重裁迁移。"""


# ===== EQUIPMENTS 全量注册表(__TOTAL__ 件;__COUNTS__)=====
EQUIPMENTS: dict[str, Equipment] = {e.name: e for e in [
__ENTRIES__]}

EQUIPMENT_ROSTER: frozenset[str] = frozenset(EQUIPMENTS.keys())

EQUIP_ALIASES: dict[str, str] = {alias: e.name for e in EQUIPMENTS.values() for alias in e.aliases}
"""别名 → 装备名。按名字或别名找装备走 ``get_equip``(它认别名),别处不另写映射。"""


def get_equip(name: str) -> Equipment | None:
    """按装备名或别名取 Equipment;都不是 → None。"""
    return EQUIPMENTS.get(name) or EQUIPMENTS.get(EQUIP_ALIASES.get(name, ''))
'''


if __name__ == "__main__":
    main()
