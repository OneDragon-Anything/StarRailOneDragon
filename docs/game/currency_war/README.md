# 货币战争(currency_war)游戏数据

> 玩法概览(机制 / 流程)见玩家 skill 的 [01-玩法基础.md](../../../skills/sr-od-currency-war/references/01-玩法基础.md)。
> **本目录 = 游戏玩法数据**(玩家视角事实:机制 / 数据,游戏版本改才变,**与自动化代码无关**)。
> 自动化实现设计(bot 流程 / 策略 / 决策 why)见 [docs/develop/sr_od/application/currency_war/](../../develop/sr_od/application/currency_war/)。
> 依据 `od-dev-gameplay-automation` :docs/game/ 只放游戏玩法,自动化归 docs/develop/。判据:「游戏改了它变 → 本目录;代码改了它变 → docs/develop/」。

## `data/` —— 游戏数据(⚠️ 2026-08-18 大收敛:注册表全量建模的 doc 已删,数据单一源铁律)

**已删(JSON 数据文件即单一源,版本更新重跑生成器+测试,doc 不再维护)**:
- ~~characters.md + characters/~~ → `cw_character/characters.json`(查角色用 MCP 工具 `cw_char_lookup`)
- ~~traits.json + traits/ 34 文件 + factions.md~~ → `cw_trait/traits.json`(29 条,`skills/sr-od-dev-currency-war/scripts/gen_traits.py` 生成)
- ~~equipment.md~~ → `cw_equipment/equipments.json`(158)
- ~~invest_cards.md~~ → `cw_invest/invests.json`(plaza API 生成器直灌)
- ~~comp_library.md~~ → `cw_comps.COMP_LIBRARY`(20 套,含 V4.4 评级)

**保留(未全量建模:注册表承载结构化数据,本文承载叙事/启示层)**:
- [README](data/README.md) —— 索引 + 数据源 / 抓取通道 / 剩余缺口
- [gameplay.md](data/gameplay.md) —— 官方玩法说明(content/6564 全文)+ 机制速查(**有限行动值(AV)限时** 等)
- [competitors.md](data/competitors.md) —— ~50 敌人词缀机制分类/克制叙事(**词缀效果原文已入 `cw_enemy/affix_effects.json`,HandleBriefing 运行时采集;选卡克制面 = 策略层 `pick_common.AFFIX_COUNTERS_FACTIONS` 直写表**)+ 竞争对手阵营(未建模,唯一源)
- [advantage_layouts.md](data/advantage_layouts.md) —— 优势布局(跨局 meta;注册表未建,唯一源)
- [bosses.md](data/bosses.md) —— boss 克制(**机制 tag 已入 `cw_enemy/enemies.json` 机制词条(20)+ `matchup`;本文=逐 boss 技能叙事/克制启示层**)

## `research/` —— 玩法研究(我们提炼/核实的知识,活文档)

索引与权威序见 [research/README](research/README.md):**口述登记簿(已退役 2026-10-16,判据权威归设计文档)** / economy(经济机制核实)/ **combat(战斗机制:三乘区/星级/血量星/连胜)** / **transitions(过渡体系:P1 骨架/护航/买牌纪律)** / plaza_methodology(M1-M16 玩法方法论)/ **final_comps(终局阵容十类深读,单套 comp 打法知识单一源)** / invest_effects(投资效果全量分类)。与原 `sources/` 外部攻略存档相对——research 是经我们核实、随版本原地更新的知识;写作纪律(证据分级/无实现进度/值单一源在注册表)见 [docs/game/README.md](../README.md)。

## `sources/` —— 已删除(2026-08-23,commit eb9c72a1)

原为外部攻略原文存档(17 套阵容攻略 + 公共知识必修一/二/三 + 难度攻略 + 视频目录,V3.7-V4.4 按版本冻结)。**用户裁决整体删除**:版本过期致误引(如 V4.0 狼狩/贝洛伯格过渡建议已被 V4.4 实测推翻)。原文不恢复;有实质细节(阵容配置/数值/操作要领/适用边界)且文档仅有简记的条目,已从 git 历史(`git show eb9c72a1~1:...`)内联回填至 research/ 各篇,补记块统一标注「攻略存档已删[eb9c72a1],信源=过期攻略存档(版本 V3.7/V4.x,已被 V4.4 实测部分推翻)」。提炼后的现行结论以 [research/](research/README.md) 为准。

## 画面事实
画面(screen doc,游戏提供的 UI)算游戏玩法,仍在 [docs/game/screens/](../screens/)(`currency_war_*.md`)。

## 版本维护
货币战争赛季制,数据随版本变。更新流程(生成器直接产 `assets/game_data/cw_*/` JSON,流程总表见开发 skill `sr-od-dev-currency-war` 的 `references/version-update.md`):① 投资/环境:重跑 `skills/sr-od-dev-currency-war/scripts/gen_plaza_invest.py`(plaza API,内建 diff 报告)→ 按 diff 修 overlay 孤儿键;② 角色:重跑 `skills/sr-od-dev-currency-war/scripts/gen_plaza_chars.py`;③ 羁绊:重跑 `skills/sr-od-dev-currency-war/scripts/gen_traits.py`(config 骨架过滤 + 攻略广场帖聚合 + 翻译与成员对拍 + wiki 交叉报告;默认 dry-run 预览,`--land` 落库 `cw_trait/traits.json`;依赖角色注册表先行,顺序不可倒);④ 其余:装备/主角光环重跑对应生成器(`gen_equip_registry.py` / `gen_plaza_spot_lights.py`);敌情(boss 图鉴/词缀)重抓米游社图鉴与实机采集 → 手工同步 `cw_enemy/` 数据文件 → 回归测试。data/ 仅 bosses/competitors 等未建模 doc 需手工同步。
数据源优先级:plaza 官方 API / 游戏内(权威)>>> 米游社百科 >>> bwiki / NGA / 攻略(参考)。标 🟢 官方原文 / 🟡 攻略一致 / 🔴 未找到。
