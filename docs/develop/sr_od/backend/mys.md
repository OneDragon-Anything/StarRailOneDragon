# mys（米游社账号接入：sr_od 封装与 MCP 工具）

> 权威版本文档：与 `src/sr_od/mys/`、`src/sr_od/backend/mcp/mys_tools.py` 实现保持一致。通用层（登录/客户端/会话）见 [one_dragon/mys README](../../one_dragon/mys/README.md)；协议规格见 [application/account_profile/miyoushe-api-flow.md](../application/account_profile/miyoushe-api-flow.md)。

## 1. sr_od/mys（崩铁特有封装）

`SrMysClient(client: MysClient, store: SessionStore)`——组合通用 client，提供崩铁角色列表：

- `get_characters() -> list[SrCharacter]`（轻口径，`hkrpg/api/index` 一次调用）：
  1. **过期短路**：会话已标记过期 → 直接 `MysSessionExpired`（不发注定失败的请求）
  2. 角色定位：`role.json` 缓存（`{role_id, server}`）→ 无缓存则 `ROLE_LIST_URL?game_biz=hkrpg_cn` 自动发现（is_chosen 优先、role_id 字符串化）并写缓存
  3. `hkrpg/api/index` → `data.avatar_list` 映射 `SrCharacter`（**冻结字段集**：id/name/level/rarity/rank/element/**element_cn**/base_type/**base_type_cn**/equip 光锥摘要——`element_cn`/`base_type_cn` 为封装层按本机对照表（`sr_codes.py`）查出的属性/命途中文名，查表 miss 落「未知元素(…)」/「未知命途(bt=…)」兜底文字，消费方零查表；icon 等大字段不透传）
- `get_characters_detail() -> list[CharacterDetail]`（全量明细，**`hkrpg/api/avatar/info?need_wiki=true`** 一次调用——注意与 index 是两个端点：index 只出轻名册 10 字段/角色，遗器/星魂/行迹/面板明细只在 avatar/info；`need_wiki=true` 是响应内五词典 property_info/equip_wiki/relic_wiki/recommend_property/relic_properties 的来源开关）：
  1. 过期短路同上；角色定位同上（role.json）
  2. `hkrpg/api/avatar/info` → `data.avatar_list` 映射 `CharacterDetail`（**冻结字段集**：`id/name/level/rarity/rank/element/element_cn/base_type/base_type_cn/equip/relics[]/ornaments[]/ranks[]/skills[]/properties[]`）：
     - `SrRelic`（隧洞遗器与位面饰品同构）：`name/pos/pos_cn(头部|手部|躯干|脚部|位面球|连结绳)/set_name(套装名)/rarity/level/main: SrPropertyEntry/subs: list[SrPropertyEntry]`；`SrPropertyEntry = {name_cn, value, times 强化次数}`
     - `SrRank`：`pos(星魂序号 1-6，勿与遗器部位码混淆)/name/desc/is_unlocked`
     - `SrSkill`：`name(普攻|战技|终结技|天赋|秘技|额外能力|属性加成|欢愉技)/level/is_activated/stages: list[SrSkillStage{name, desc, level}]`
     - `SrPanelProperty`：`name_cn/base/add/final`（字符串数值，百分比带 %）
     - `CharacterDetail` 末位另有 `set_effects: list[SrSetEffect]`（已激活套装效果聚合）：`SrSetEffect = {set_name, kind(cavern|ornament), piece_count, pieces(实际佩戴件名), activated: list[SrSetEffectEntry{count, desc}]}`——只列已激活档（隧洞套 piece_count≥2 出 2 件效果、=4 加 4 件效果；位面饰品 =2 出 2 件效果）
     - 词条/面板中文名经**三层查表**：响应原生 `property_info` 词典（优先，取 `property_name_relic` 防模板占位符）→ `sr_codes.py` 快照（56 码全集/命途 9/元素 7/部位 6）→ 「未知属性(pt=N)」兜底不抛异常（详见 `sr_codes.py`）
     - **套装名与激活效果**来自遗器数据文件 `assets/game_data/relic/relic_sets.json`（经遗器 service `RelicService` 读取；版本更新后按 skill `sr-od-dev-relic-data` 的工序刷新）：单件 `set_name` 经件名反查（miss → 「未知套装」+ warning 不抛异常）；角色级聚合只列已激活档

## 2. MCP 工具（register_mys_tools，`backend/mcp/mys_tools.py`）

`MysAccessController`（按账号实例各一份，不再进程级单例）：装配 SessionStore/DeviceIdentity/MysClient/AigisVerifier（requests 与 webbrowser 真实实装由控制器=运行入口传入）；米游社工具调用前先对齐当前激活实例，再按当前实例取控制器；状态机 `idle`/`awaiting_ticket`；验证循环上限 3（client 单轮，循环在控制器）；并发语义（按账号实例划分，各实例的登录流程互相独立——一个实例在等人机验证时可以切换到别的实例登录）：awaiting 期二次 login 复用 URL 且新账密即弃、awaiting 期数据请求不裸打、awaiting 期登出取消验证且迟到票据丢弃、票据 payload.session_id 与当前挑战再比对一道。

| MCP tool | 行为 | 返回（统一信封 `{status, message, data}`） |
|---|---|---|
| `mys_login(username?, password?)` | 密码登录；账密缺省时经注入来源读当前激活实例 `game_account.yml` 的 account/password（B 服实例不存米哈游密码，只能显式传参），补齐后仍缺 → `error`；验证触发时起本地验证页并返回 URL（后台续跑，循环≤3） | `success` / `already_logged_in` / `verification_required`（含 URL）/ `error`（配置缺账密、-3208 密码过多、-3235 账号风险等即停） |
| `mys_logout()` | 清 session.json 与 role.json、留 device.json；幂等；awaiting 期调用取消验证 | `success` |
| `mys_get_characters()` | 过期短路 → 角色发现 → index → 冻结字段集映射 | `success` + 角色数组（含 element_cn/base_type_cn 中文名）／`verification_required`（含 URL）／`session_expired`／`error`（1034 → 专属文案） |
| `mys_get_roster_detail(names?)` | 过期短路 → 角色发现 → avatar/info(need_wiki=true) → 全量明细映射；`names` 可选（角色中文名列表，与名册 name 精确匹配），传了只返回点中角色的明细（保持名册顺序），不传或传空列表照旧返回全部。全量回包约 1MB、会被客户端截断：只要少数角色的明细（如实打前复查阵容练度、逐角色缺口分析）必须传 `names` | `success` + 角色明细数组（每名角色的隧洞遗器和位面饰品的词条明细/星魂/行迹/属性面板/已激活套装效果，词条含套装名，均中文名；按名过滤时只含点中角色，点名未命中名册的在 message 里列出）／`verification_required`（含 URL）／`session_expired`／`error` |
| `mys_evaluate_relic_substats(criteria, roster_data?)` | 纯计算（`relic_eval_tools.evaluate()`，零 IO；roster_data 缺省经 get_characters_detail 自拉，非 success 信封原样透传） | `success` + results（每角色 total_rolls/effective_hits/hit_ratio/hits_by_stat/wasted_rolls_by_stat/main_stat_check/threshold_report/weakest_piece/warnings/verdict）+ not_found + team_summary／`session_expired`/`verification_required`（仅自拉路径透传）／`error`（criteria 空或重名、roster_data 结构非法、1034 透传）。口径由调用方提供（取自 sr-od-game-coach 角色档「有效口径」行），工具不内置默认口径 |

- ⚠️ `mys_login` 描述含知情声明：仅显式传入的密码会作为工具参数进入大模型上下文，由使用者自行决定；账密缺省走配置（当前激活实例 `game_account.yml`），密码不进大模型上下文（框架层不记录工具入参，实测 mcp 1.28.1 源码）
- **会话失效不清任何本机数据**：只写 expired 标记 + 提醒重登；数据接口触发 1034 时返回专属错误（验证链后续迭代实现）
- 会话目录随实例下标走：`config/<实例>/mys/`（session.json/role.json/device.json，gitignore 内）；**会话备份恢复规程 = 先停 MCP server 再离线恢复文件**（进程内滚动写会话会覆盖恢复文件，实测教训）

## 3. 相关文档

- 通用层：[one_dragon/mys README](../../one_dragon/mys/README.md)
- 协议规格：[application/account_profile/miyoushe-api-flow.md](../application/account_profile/miyoushe-api-flow.md)
- 登录验证分支规格与跨项目对照：[application/account_profile/login-verification-research.md](../application/account_profile/login-verification-research.md)
