"""货币战争 · plaza 官方接口 → 主角光环 base 数据生成器(版本更新重跑)。

数据源(免登录公开 API,同 plaza_fetch.py):
  GET https://act-api-takumi.miyoushe.com/event/rpgcurrencywar/game/config?game=hkrpg
  (必需 header x-rpc-currencywar-tourn: tourn)
  取 ``spot_light_list``(主角光环)+ ``spot_light_tag_list``(官方标签枚举)。

产出(**base 事实层,勿手编**):
  ``assets/game_data/cw_spot_light/spot_lights.json`` —— 数组,官方口径镜像
  (id/name/desc/tags/suitable_roles):数字 id 为稳定主键;desc 为官方效果全文
  (去富文本);tags 为官方标签名数组(tag_id 经 spot_light_tag_list 翻译);
  suitable_roles 为适配角色规范名数组(生成期由 plaza role id 经角色注册表
  翻译,同名多档合并)。

desc 的例外(见 ``DESC_SUPPLEMENTS``):特殊羁绊授予型 5 条(从师/连携追击/星狩誓言/
四维狂潮/救世主)在 config 里的效果只写到冒号——效果正文挂在特殊羁绊上,而 config
羁绊域这些条目(trait_id 400xxx)的 layers/simple_desc 是空骨架;冒号后面的文字人工
登记在 ``DESC_SUPPLEMENTS``,逐字抄自 BWIKI「主角光环一览」(社区 wiki 的游戏原文
转录,非官方页面)。

游戏内名称「主角光环」(API 代号 spot_light):首领战前为主角选定的全局增强,
全 82 条官方直出。其中 5 条是特殊羁绊的授予面(从师/连携追击/星狩誓言/
四维狂潮/救世主 = trait 域 400xxx 骨架),桥接信息在本表自足,不在 trait 域
重复登记。

两层架构:本生成器只管 **base 事实层**(官方镜像);「怎么选光环」的策略建模
(评序/分等)当前无决策消费点,不建——消费点出现时按 data-collection.md §五
方法论人工增量(对齐 cw_investments 模式),本文件保持生成器产物勿手编。

依赖顺序耦合:suitable_roles 的 id 翻译依赖角色注册表(CurrencyWarService().characters)
先就绪,角色域没闭环前本生成器必红——同 gen_traits 成员对拍,是顺序契约。

用法(项目根):
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_spot_lights.py
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_spot_lights.py --cache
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
sys.path.insert(0, str(REPO / "src"))  # suitable_roles 翻译查角色注册表(CurrencyWarService)
# 落库目标:JSON 数据层真身(运行时经 CurrencyWarService 读取);diff 对拍读同文件旧版
DATA_JSON = REPO / "assets/game_data/cw_spot_light/spot_lights.json"
PLAZA_DIR = REPO / ".debug/game_data/currency_war/plaza"

from sr_od.services.currency_war.currency_war_service import (  # noqa: E402
    CurrencyWarService,
)

_CW = CurrencyWarService()

CONFIG_URL = "https://act-api-takumi.miyoushe.com/event/rpgcurrencywar/game/config?game=hkrpg"
HEADERS = {
    "x-rpc-currencywar-tourn": "tourn",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://act.miyoushe.com/",
}

_CHAR_MAP: dict[str, str] = {
    "•": "·", "：": ":", "，": ",", "剎": "刹",
    "Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III",
    " ": "", "\u3000": "", "\xa0": "",
}


def canon(name: str) -> str:
    """API 名 → 注册表键(归一规则与 gen_plaza_invest 同款;当前名单无命中,幂等防御)。"""
    return "".join(_CHAR_MAP.get(c, c) for c in name)


def strip_rich(s: str) -> str:
    """去富文本标签(通用 ``<tag attr>...</tag>`` 形态:color/i 等),保正文与换行。

    字面 ``\\n`` 两字串(API 对换行的双转义形态,刷新视界族 14 条实抓)→ 还原真换行。
    ``{NICKNAME}`` = 游戏运行时模板占位符(渲染为玩家昵称)→ 归一为「开拓者」
    (当前名单无命中,与投资域同契约防未来漂移)。
    """
    s = re.sub(r"</?[a-zA-Z][a-zA-Z0-9]*[^>]*>", "", s)
    return (s.replace("\\n", "\n")
            .replace("•", "·").replace("剎", "刹")
            .replace("{NICKNAME}", "开拓者").strip())


#: 官方效果止于冒号的主角光环 → 冒号后面的效果原文(人工维护)。键 = plaza 稳定 id。
#: 官方 config 里这 5 条只写到冒号(见模块 docstring「desc 的例外」);文字逐字抄自
#: BWIKI「主角光环一览」(https://wiki.biligame.com/sr/主角光环一览,社区 wiki 的游戏原文转录)。
#: 版本更新重跑时由 ``check_supplements`` 对账:id 不在 config 里直接报错。
DESC_SUPPLEMENTS: dict[str, str] = {
    "100705": "①受益于师父的非独立羁绊效果。",  # 从师
    "100800": "①行动后有15%概率使行动提前100%。②累积的【KO】值变为原值的200%。",  # 连携追击
    "100801": "①同排其他角色为该角色提供5%伤害增幅和速度增幅，2/3/4星角色提供2/4/8倍加成。②全场角色都能为该角色提供加成。",  # 星狩誓言
    "110801": "①获得15%伤害增幅、速度增幅、前/后台强度、幸运一击率、幸运一击伤害。②每个节点获得1个【四费聘用书】。",  # 四维狂潮
    "120902": "①获得所有前台角色已激活的非独立羁绊效果，该效果不会影响羁绊效果激活的人数。",  # 救世主
}


def full_desc(x: dict) -> str:
    """主角光环条目的效果全文 = 官方效果(去富文本);止于冒号的,接上 ``DESC_SUPPLEMENTS`` 的正文。"""
    official = strip_rich(x["desc"])
    if not official.endswith("："):
        return official
    return official + DESC_SUPPLEMENTS.get(str(x["id"]), "")


def check_supplements(lights: list[dict]) -> None:
    """补全表与 config 对账(fail-closed):表里的 id 必须还在 config 里。

    版本更新后条目可能被删或改号,静默保留会把上一赛季的文字带进新数据,所以直接报错;
    官方把效果正文写全了的条目不再接补全(``full_desc`` 只认止于冒号的),打印提示去删表项。
    """
    by_id = {str(x["id"]): x for x in lights}
    for sid in sorted(DESC_SUPPLEMENTS):
        if sid not in by_id:
            raise RuntimeError(
                f"DESC_SUPPLEMENTS 的主角光环 id {sid} 不在 config 的 spot_light_list 里——"
                "条目已变,核对新条目的效果后更新补全表再重跑本生成器"
            )
        if not strip_rich(by_id[sid]["desc"]).endswith("："):
            print(f"  ! {sid} {canon(by_id[sid]['name'])} 官方效果已写全,DESC_SUPPLEMENTS 这一条可以删")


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


def translate_roles(role_ids: list[str]) -> list[str]:
    """plaza role id → 适配角色规范名数组(fail-closed;同名多档合并保序)。

    翻译查表契约 = service 派生形态:运行时从 CurrencyWarService().characters
    的 source 字段派生 id→名映射(与 gen_traits 成员翻译同构),注册表改名单
    自动跟上;未知 id 直接报错(fail-closed),不静默丢弃。
    """
    by_source: dict[str, str] = {ch.source: ch.name for ch in _CW.characters if ch.source}
    names: list[str] = []
    for rid in role_ids:
        name = by_source.get(str(rid))
        if name is None:
            raise RuntimeError(
                f"主角光环适配角色 id {rid!r} 不在角色注册表 source 中——"
                "角色域未就绪或官方新角色未录入,先闭环角色域再重跑本生成器"
            )
        if name not in names:
            names.append(name)
    return names


def build_payload(lights: list[dict], tag_names: dict[str, str]) -> list[dict]:
    """API 条目 → JSON payload(base 事实层,数组;数组序 = API 序)。"""
    return [
        {
            "id": str(x["id"]),
            "name": canon(x["name"]),
            "desc": full_desc(x),
            "tags": [tag_names[t["tag_id"]] for t in x["tag_list"]],
            "suitable_roles": translate_roles(x["suitable_role_list"]),
        }
        for x in lights
    ]


def diff_report(lights: list[dict], tag_names: dict[str, str]) -> None:
    """对比盘上旧 JSON(by id),打印 新增/移除/改名/标签变/适配变/效果变。"""
    if not DATA_JSON.exists():
        print("[diff] 无旧版 JSON,跳过 diff")
        return
    old_items: list[dict] = json.loads(DATA_JSON.read_text(encoding="utf-8"))
    old_by_id = {x["id"]: x for x in old_items}
    new_by_id = {str(x["id"]): x for x in lights}
    added = set(new_by_id) - set(old_by_id)
    removed = set(old_by_id) - set(new_by_id)
    renamed = 0
    changed: list[str] = []
    for rid, x in new_by_id.items():
        o = old_by_id.get(rid)
        if o is None:
            continue
        if canon(x["name"]) != o["name"]:
            renamed += 1
            print(f"  ~ {rid} 改名 {o['name']} -> {canon(x['name'])}")
        new_tags = [tag_names[t["tag_id"]] for t in x["tag_list"]]
        if new_tags != o["tags"]:
            changed.append(f"{rid} {o['name']} 标签 {o['tags']} -> {new_tags}")
        new_roles = translate_roles(x["suitable_role_list"])
        if new_roles != o["suitable_roles"]:
            changed.append(f"{rid} {o['name']} 适配名单变")
        if full_desc(x) != o["desc"]:
            changed.append(f"{rid} {o['name']} 效果变")
    print(f"[diff] 主角光环: +{len(added)}新增 -{len(removed)}移除 {renamed}改名 {len(changed)}条目变")
    for line in changed[:20]:
        print(f"  ~ {line}")
    if len(changed) > 20:
        print(f"  ...另 {len(changed) - 20} 条")
    for rid in sorted(added):
        print(f"  + {rid} {canon(new_by_id[rid]['name'])}(新增)")
    for rid in sorted(removed):
        print(f"  - {rid} {old_by_id[rid]['name']}(移除,核对策略消费点引用)")


def main() -> None:
    parser = argparse.ArgumentParser(description="生成主角光环 base 数据")
    parser.add_argument("--cache", action="store_true", help="用本地 config 缓存(离线)")
    args = parser.parse_args()

    cfg = fetch_config(args.cache)
    version = str(cfg.get("rpg_game_big_version", "?"))
    lights: list[dict] = cfg["spot_light_list"]
    tag_names = {str(t["tag_id"]): t["name"] for t in cfg["spot_light_tag_list"]}

    check_supplements(lights)
    diff_report(lights, tag_names)
    payload = build_payload(lights, tag_names)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + '\n'
    DATA_JSON.parent.mkdir(parents=True, exist_ok=True)
    DATA_JSON.write_text(text, encoding='utf-8', newline='\n')
    print(f"[data] 主角光环{len(lights)} 条 V{version} -> {DATA_JSON.relative_to(REPO)}")


if __name__ == "__main__":
    main()
