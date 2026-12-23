"""货币战争 · plaza 官方接口 → 投资策略/环境 base 数据生成器(版本更新重跑)。

数据源(免登录公开 API,同 plaza_fetch.py):
  GET https://act-api-takumi.miyoushe.com/event/rpgcurrencywar/game/config?game=hkrpg
  (必需 header x-rpc-currencywar-tourn: tourn)
  取 ``fight_augment_list``(投资策略)/``portal_list``(投资环境)。

产出(**base 事实层,勿手编**):
  ``assets/game_data/cw_invest/invests.json`` —— 两键结构:
  ``augments``(投资策略数组)/``portals``(投资环境数组),数字 id 为稳定主键;
  name 经 canon 归一为注册表键(OCR 友好形);effect 为官方效果全文(去富文本标签,保换行)。
  人读版(效果全量建模分类知识) = ``docs/game/currency_war/research/invest_effects.md``,
  人工维护非生成器产物;原同源生成表格已删(git 可溯),本脚本不再产出文档。

两层架构:本生成器只管 **base 事实层**(名字/品质/效果,API 直出);
人工建模增量(economy 数值化/评估分/环境分类/阵营绑定/补遗条目)在
kernel ``cw_investments.py`` 手维护,合并层应用 —— 版本更新 = 重跑本脚本 +
按 diff 报告核对 overlay 孤儿键。

canon 键归一(显式小表,勿扩大):
  - ``•``(U+2022)→``·``(U+00B7,与角色侧一致);
  - 全角冒号/逗号 → 半角(live OCR 实测读半角:战术专家:佩拉);叹号/问号**不动**
    (无实测证据,保持官方原样);
  - 去空格(``摸个鱼吧 III``→``摸个鱼吧III``,对齐既有键);
  - 罗马数字 Ⅰ/Ⅱ/Ⅲ → 拉丁 I/II/III(对齐既有键);
  - ``剎``→``刹``(游戏真名为刹,OCR 常见形变剎 → 键用真名,形变走 LCS 兜底)。

用法(项目根):
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_invest.py            # 在线拉取 + 生成 + diff
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_invest.py --cache    # 用本地最新 config 缓存(离线调试)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
# 落库目标:JSON 数据层真身(运行时经 CurrencyWarService 读取);diff 对拍读同文件旧版
DATA_JSON = REPO / "assets/game_data/cw_invest/invests.json"
PLAZA_DIR = REPO / ".debug/game_data/currency_war/plaza"

CONFIG_URL = "https://act-api-takumi.miyoushe.com/event/rpgcurrencywar/game/config?game=hkrpg"
HEADERS = {
    "x-rpc-currencywar-tourn": "tourn",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://act.miyoushe.com/",
}

_QUALITY: dict[int, str] = {1: "银", 2: "金", 3: "棱彩"}
_CHAR_MAP: dict[str, str] = {
    "•": "·", "：": ":", "，": ",", "剎": "刹",
    "Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III",
    " ": "", "\u3000": "", "\xa0": "",  # API 混用三种空格(摸个鱼吧\xa0I 实测 NBSP)
}


def canon(name: str) -> str:
    """API 名 → 注册表键(归一规则见模块 docstring)。"""
    return "".join(_CHAR_MAP.get(c, c) for c in name)


def strip_rich(s: str) -> str:
    """去富文本标签(通用 ``<tag attr>...</tag>`` 形态:color/property/gridfight*/i 等),保正文与换行。

    ``•``→``·``、``剎``→``刹``(与注册表键字符一致 —— strategy_bindings 从 effect 文本
    提取阵营/角色名,字符不统一会绑不上);其余标点/空格保持官方原样。
    ``{NICKNAME}`` = 游戏运行时模板占位符(渲染为玩家昵称,即开拓者卡;仅 盗用身份 1 处)
    → 归一为「开拓者」。字面 ``\\n`` 两字串(API 对换行的双转义形态,装备变现族实抓)
    → 还原真换行(与 row 内其他换行同口径)。
    """
    s = re.sub(r"</?[a-zA-Z][a-zA-Z0-9]*[^>]*>", "", s)
    return (s.replace("\\n", "\n")
            .replace("•", "·").replace("剎", "刹")
            .replace("{NICKNAME}", "开拓者").strip())


def fetch_config(use_cache: bool) -> dict:
    """拉 config(在线直连或本地缓存)。"""
    if use_cache:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import plaza_config  # noqa: PLC0415  同目录脚本,没有包路径

        return json.loads(plaza_config.latest_config(PLAZA_DIR).read_text(encoding="utf-8"))
    req = urllib.request.Request(CONFIG_URL, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        d = json.loads(resp.read())
    if d.get("retcode") != 0:
        raise RuntimeError(f"config retcode={d.get('retcode')} msg={d.get('message')}")
    return d["data"]


def build_payload(augments: list[dict], portals: list[dict]) -> dict:
    """API 条目 → JSON payload(base 事实层,两键数组;数组序 = API 序)。"""
    return {
        "augments": [
            {
                "id": str(a["id"]),
                "name": canon(a["name"]),
                "rarity": _QUALITY[a["quality"]],
                "effect": strip_rich(a["desc"]),
            }
            for a in augments
        ],
        "portals": [
            {
                "id": str(p["id"]),
                "name": canon(p["title"]),
                "effect": strip_rich(p["desc"]),
            }
            for p in portals
        ],
    }


def diff_report(augments: list[dict], portals: list[dict]) -> None:
    """对比盘上旧 JSON(by id),打印 新增/移除/改名/品质变/效果变。"""
    if not DATA_JSON.exists():
        print("[diff] 无旧版 JSON,跳过 diff")
        return
    old: dict = json.loads(DATA_JSON.read_text(encoding="utf-8"))
    for kind, old_items, new_raw, name_of, extra_of in (
        ("策略", old.get("augments") or [], augments, lambda a: a["name"], lambda a: _QUALITY[a["quality"]]),
        ("环境", old.get("portals") or [], portals, lambda p: p["title"], lambda p: ""),
    ):
        old_by_id = {x["id"]: x for x in old_items}
        new_by_id = {str(x["id"]): x for x in new_raw}
        added = set(new_by_id) - set(old_by_id)
        removed = set(old_by_id) - set(new_by_id)
        renamed = quality_changed = 0
        effect_changed: list[str] = []
        for rid, x in new_by_id.items():
            o = old_by_id.get(rid)
            if o is None:
                continue
            if canon(name_of(x)) != o["name"]:
                renamed += 1
                print(f"  ~ {kind} {rid} 改名 {o['name']} -> {canon(name_of(x))}")
            if extra_of(x) and extra_of(x) != o.get("rarity", ""):
                quality_changed += 1
                print(f"  ~ {kind} {rid} 品质变 {o.get('rarity', '')} -> {extra_of(x)}")
            if strip_rich(x.get("desc", "")) != o["effect"]:
                effect_changed.append(f"{rid} {canon(name_of(x))}")
        print(f"[diff] {kind}: +{len(added)}新增 -{len(removed)}移除 {renamed}改名 "
              f"{quality_changed}品质变 {len(effect_changed)}效果变")
        if effect_changed:
            for line in effect_changed[:20]:
                print(f"  ~ {kind} 效果变: {line}")
            if len(effect_changed) > 20:
                print(f"  ...另 {len(effect_changed) - 20} 条")
            # 提示:语义建模(绑定/经济/分类)可能过期,需回 kernel 重审
            print(f"  ⚠ 效果变化的{kind}需重审 kernel/cw_investments.py 人工建模:"
                  f"STRATEGY_BINDINGS(语义绑定)/STRATEGY_ECONOMY(经济)/ENV_CATEGORY·ENV_FACTION(环境)")
        for rid in sorted(removed):
            print(f"  - {kind} {rid} {old_by_id[rid]['name']}(移除,核对 overlay 孤儿)")


def main() -> None:
    parser = argparse.ArgumentParser(description="生成投资策略/环境 base 数据")
    parser.add_argument("--cache", action="store_true", help="用本地 config 缓存(离线)")
    args = parser.parse_args()

    cfg = fetch_config(args.cache)
    version = str(cfg.get("rpg_game_big_version", "?"))
    augments: list[dict] = cfg["fight_augment_list"]
    portals: list[dict] = cfg["portal_list"]

    diff_report(augments, portals)
    payload = build_payload(augments, portals)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + '\n'
    DATA_JSON.parent.mkdir(parents=True, exist_ok=True)
    DATA_JSON.write_text(text, encoding='utf-8', newline='\n')
    qn: dict[str, int] = {}
    for a in augments:
        qn[_QUALITY[a["quality"]]] = qn.get(_QUALITY[a["quality"]], 0) + 1
    print(f"[data] 策略{len(augments)}({qn}) 环境{len(portals)} V{version} -> {DATA_JSON.relative_to(REPO)}")


if __name__ == "__main__":
    main()
