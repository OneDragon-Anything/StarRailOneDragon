# 货币战争 · 基础资料索引(注册表已建模的数据 doc 已删;本目录存未建模唯一源 + 生成器产出 plaza_meta.md)

> **用途**:策略配置地基 + 理解攻略术语。**只存原始数据**,不含策略代码。
> **数据基准**:V4.4 赛季(数据抓取日 2026-08-03)。
> **主来源**:米游社百科「货币战争图鉴」`channel/map/209`(权威)。全部标 🟢 米游社原文 / 🟡 攻略一致 / 🔴 未找到。

---

## 抓取通道与复现方法

> 可用通道以当下环境实测为准(历史可达性判断归 git 历史);当年主通道 = chrome-devtools MCP 驱动已登录 Edge。

**复现方法**:用 chrome-devtools 连 Edge → navigate 到 `miyoushe.com/sr/wiki/channel/map/209` → evaluate_script 内 `fetch('home/content/list?channel_id=209')` 取全树(5 子频道:员工210/装备211/投资策略212/投资环境213/羁绊214,各含 content_id 列表) → 对每个 content_id 调 `fetch('content/info?content_id=X')` → 解析 `contents[0].text` 里 URL 编码的 `data-data` JSON(含 rate/type/desc/material/分级效果)。

---

## 文件说明

**已入数据层的数据 doc 已删,别再造**(单一源在 `assets/game_data/cw_*/` 的 JSON;查值直接看数据文件,运行时经 `CurrencyWarService` 读):羁绊(`cw_trait/traits.json`,29 条,`skills/sr-od-dev-currency-war/scripts/gen_traits.py` 生成勿手编)/角色(`cw_character/characters.json`,63 条含同名多档,含技能原文 `skills`)/角色 BWIKI 数值层(`cw_character/bwiki_chars.json` 的 `chars`+`gaps`,`skills/sr-od-dev-currency-war/scripts/gen_bwiki_chars.py` 生成勿手编;BWIKI 角色页的货币战争逐星数值,换季改其 `SEASON_SECTION` 重跑,在线首跑或 `--pages-dir <快照>` 离线)/投资策略与投资环境(`cw_invest/invests.json`,plaza API 直灌,两键 `augments`/`portals`)/装备(`cw_equipment/equipments.json`,127 = 官方 105 + 合成材料 11 + BWIKI 9 + 手工登记 2;装备定义的字段规矩见开发 skill `sr-od-dev-currency-war` 的 `references/equipment-definition.md`)。**数据文件全景 = `docs/develop/sr_od/services/README.md` 第 5 节清单**;⚠️ 改生成器产出的数据文件前先查 skill scripts(`skills/sr-od-dev-currency-war/scripts/`)有没有该文件的生成器(产物勿手编,改生成器再重跑)。其余仅存**未建模的唯一源**:

| 文件 | 内容 | 条目数 | 完整度 |
|---|---|---|---|
| [gameplay.md](gameplay.md) | 米游社官方玩法说明(content/6564 全文)+ 机制框架速查 | — | 🟢 完整 |
| [competitors.md](competitors.md) | 敌人词缀(~50)机制分类/克制叙事 + 竞争对手阵营(**词缀效果原文已入 `cw_enemy/affix_effects.json`——运行时采集 ground truth;本文保留机制分类与克制启示层;20 个竞争对手阵营仍未建模,本文唯一源**) | ~50词缀 | 🟡 词缀=米游社攻略统计+实机采集校准(🔴 20个竞争对手阵营待实机) |
| [advantage_layouts.md](advantage_layouts.md) | 优势布局/职级效果(等价钻钞 meta 增益;**注册表未建,本文唯一源**) | ~20 | ⚠️ bwiki,米游社-pending |
| [bosses.md](bosses.md) | boss 克制关系全集(**机制 tag 已入 `cw_enemy/enemies.json` 机制词条(20 boss)+ `matchup` 结构层;本文保留逐 boss 技能叙事与克制启示,克制方向待实机校验**) | V4.4 全量 | 🟢/🟡 |
| [plaza_meta.md](plaza_meta.md) | plaza 实战 meta 人读版(生成勿手编,`skills/sr-od-dev-currency-war/scripts/gen_plaza_comps.py`;`cw_plaza/plaza_comps.json` 校准比对源) | 29 聚类 | 🟢 官方 API |

> 战力表系(`cw_power_table`/`cw_power_table_data`/生成器 `gen_power_table.py`)已零消费停用删除;
> 停用前的人读快照 `docs/develop/currency_war/power_table_meta.md` 亦已停用,出处走 git 历史。

---

## 关键来源 URL

- 玩法说明(权威): https://www.miyoushe.com/sr/wiki/content/6564/detail
- 货币战争图鉴根: https://www.miyoushe.com/sr/wiki/channel/map/209
  - 员工(角色): channel/map/209/210
  - 装备: channel/map/209/211
  - 投资策略: channel/map/209/212
  - 投资环境: channel/map/209/213
  - 羁绊: channel/map/209/214
- 内容详情 API: `https://act-api-takumi-static.mihoyo.com/common/blackboard/sr_wiki/v1/content/info?app_sn=sr_wiki&content_id=<id>`
- 内容列表 API(取全树): `https://act-api-takumi-static.mihoyo.com/common/blackboard/sr_wiki/v1/home/content/list?app_sn=sr_wiki&channel_id=209` → 返回 5 子频道 + 各条目 content_id 列表(⚠️ 图鉴**无「竞争对手」子频道**,该 20 项需实机补)
- 赛季扩充说明: V3.8(article/71454150)、V4.0(73128301)、V4.2(74751746)、V4.4(76641553)

---

## 剩余缺口

| 缺口 | 影响 | 补法 |
|---|---|---|
| **米游社图鉴 vs 游戏内数据银行差额** | ~~策略差19(315/334)~~ **已闭**(plaza API 334 全量)、环境差5 已闭(API 83)、~~装备差2~~ **已闭并随 v4.7 换赛季全量重灌**(注册表 127 件 = plaza config 官方 105 + 配方链派生合成材料 11 + BWIKI 9 + 手工登记 2,官方分类直落) | 投资策略/环境已切 plaza API 直出(`gen_plaza_invest.py`,内建 diff);装备已切 plaza config 单源直灌(`gen_equip_registry.py`,图鉴 OCR 校正链退役——v4.7 config desc 即效果全文,三 wiki 均停旧赛季不可作数值源) |
| 竞争对手阵营(20个) | ~~A8 boss 阵营/克制关系~~ **已闭**(2026-08-17 游戏内数据银行 20/20 采集,叙事层=bosses.md,注册表=cw_enemy/enemies.json 机制词条) | 无 |
| 概念股"角色:/装备:"具体清单 | 概念股送的精确角色名 | 图鉴原文是图标,抓取被剥离;效果文本已含规律(送某羁绊角色+装备) |
| 敌人词缀完整名单(效果已采) | A8 对策配置 | 词缀**效果原文**已由 HandleBriefing 运行时采集入 `cw_enemy/affix_effects.json`(进行中,实机遇新词缀自动补);米游社图鉴无词缀分类,名单补全靠实采;competitors.md 机制分类为攻略统计🟡 |
| 罗刹站位/类型 | 角色表小缺口 | content/6252 单独取(本次批量漏取) |
| **优势布局全量(钻钞 cost + 效果原文)** | 跨局 meta(R2-1 / 09) | advantage_layouts.md 暂用 bwiki;米游社图鉴 channel/map/209 **无此项**,玩法说明 6564 只有机制 → 待米游社专页(若日后收录)或实机校准 |
| **费用刷新概率表(等级 × 1-5 费)** | ~~A4 牌池模型精度~~ **已闭** | `cw_shop_odds.REFRESH_PROB` 游戏内实机 OCR 全量落地;economy.md 指常量名 |
| ~~装备合成配方(哪 2 简易→哪进阶)~~ | ~~07 装备合成树(EQUIP_RECIPES)~~ **已闭** | 装备注册表 `cw_equipment/equipments.json` 的 `recipes` 字段(官方 compose_list 直灌)经 `data/cw_synthesis.py` import 期派生全量两基础件→进阶图谱,kernel 六处消费;`EQUIP_RECIPES` 为从未落地的旧工具名,不存在该工件 |

> **注**:旧文件 `../cw_game_data.md` 已废弃,数据已拆分到本目录各文件。

---

## 版本更新流程(赛季扩充时重抓,方便迭代)

货币战争是赛季制(gameplay:"赛季重新划分角色定位/羁绊/费用/投资策略"),版本更新数据会变。**更新步骤**:

1. **查版本变更**:读官方赛季扩充说明 article —— V3.8=`71454150`、V4.0=`73128301`、V4.2=`74751746`、V4.4=`76641553`(新版本找对应 article)→ 知道改了哪些(新角色/羁绊调整/费用变/新投资策略环境/新装备)。
2. **重抓米游社图鉴**:chrome-devtools + Edge → `channel/map/209` 各子频道(员工=210/装备=211/投资策略=212/投资环境=213/羁绊=214)→ API `content/info?content_id=<id>` 顺序取(见"复现方法")→ 同步本目录未建模 doc;注册表数据(角色/羁绊/装备/投资/主角光环)走生成器重产(直接产 `assets/game_data/cw_*/` JSON),流程见开发 skill `sr-od-dev-currency-war` 的 `references/version-update.md`。
3. **核对 diffs**:新抓 vs 旧,标变更(羁绊增删/档位变?character 费用/阵营变?新事件?新装备?)→ 生成器产物随重跑自动更新;手判层(`kernel/cw_comps.py` 的 `COMP_LIBRARY` 等)按 diff 复核。
4. **源标注**:每条数据标米游社 content_id/URL + 版本(V4.x),便于追溯 + 下次更新定位。**一切游戏数据都要有来源**(用户要求:攻略可看其他源,具体游戏数据以米游社/游戏内为准)。
5. **回归测试**:注册表数据/config 改后跑 `sr-od-test/test/sr_od/application/currency_war/`,确保策略代码不崩。

> **数据源优先级**:米游社百科/游戏内(权威)>>> bwiki/NGA/攻略(参考,需米游社校准)。标注 🟢 米游社原文 / 🟡 攻略一致 / 🔴 未找到。
