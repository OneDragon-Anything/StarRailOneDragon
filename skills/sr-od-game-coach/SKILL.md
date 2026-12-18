---
name: sr-od-game-coach
description: 需要崩坏:星穹铁道基础玩法知识或要做游戏决策时用——配队选人换人（「怎么配队」「这期打什么」）、角色养成（光锥/遗器/词条/练度、「词条堆什么」）、玩法规则与机制理解（角色机制/大招充能/命途规则）、新手日常指引、抽卡投入决策（「阿哈值得抽吗」「星魂怎么规划」）、练度评价（「练度够不够进队」）、养成与装备操作路由（装/换/查占用、升级/晋阶/行迹/领奖励该用哪个 op、缺料去哪刷——「这件遗器谁占着」「角色升级后的奖励怎么领」；设置 / 更换 / 取消养成目标（游戏里叫「培养目标」）、看养成缺口——「把XX设成培养目标」「现在还缺什么材料」）、角色/光锥/遗器基础信息查询（是什么/什么效果/几星/怎么获得）。凡任务中出现崩铁游戏内容概念词（角色名/光锥/遗器/玩法/机制/奖励等，哪怕只作宾语、哪怕任务本体是执行或开发测试操作），或要做任何游戏决策，都先用本 skill 对齐概念与知识再动手，即使没明说。兄弟分工：逐光捡金系列的每期轮换环境增益与进副本操作 → sr-od-treasures-lightward（选人配队决策仍归本 skill）；买月卡/兑换/抽卡执行与付款 → sr-od-game-consume；货币战争自动化开发 → sr-od-dev-currency-war；版本更新的攻略知识适配统筹 → sr-od-dev-version-update-adaptation（本 skill 管具体调研与知识档内容）；op/app 实现调试测试的方法 → od-dev-write-operation 等开发 skill（其中的游戏概念与玩法知识对齐仍归本 skill）；官方 wiki 接口直查（基础信息 MCP 不可用时的兜底、当期卡池 UP 与概率）→ sr-od-official-api；知识库维护（新角色实装调研/上版本角色盖棺复核/攻略知识时效巡检——「建定时巡检任务」「跑一轮巡检」「检查攻略知识过时没有」）的流程见 design/maintenance/（patrol.md 任务书 + research-methodology.md 调研方法论）。
---

# 星穹铁道基础玩法教练（game-coach）

agent 通过本 skill + MCP 掌握怎么玩崩铁：本 skill 装**基础玩法公共知识**（怎么判断），项目 MCP 的三个查询工具提供**角色/光锥/遗器静态基础信息**（relic_lookup / cone_lookup / character_lookup），项目 `sr_od` MCP server 的 mys 工具组提供**账号数据**（`mys_get_characters` 概况 / `mys_get_roster_detail` 全量明细，会话管理 `mys_login`/`mys_logout`；运行时拉取），游戏操作 MCP 执行动作。skill 家族分工：

- **本 skill（基础）**：机制规则 / 体系与阵容 / 角色养成 / 玩法框架 / 新手日常——任何场景都成立的知识；养成操作路由（装/换/升级该用哪个 op、消耗门在哪）装在 mechanics/ 养成档
- **专项 skill（特殊变形）**：逐光捡金（`sr-od-treasures-lightward`，期次环境/星启/速报）、货币战争（玩法特有知识归 `sr-od-dev-currency-war`，本 skill `references/modes/货币战争.md` 只留玩法层框架）等——本 skill 玩法层只留框架并**按 skill 名称**指向专项
- 边界：不含玩法画面自动化流程（进本/编队怎么点，归玩法自动化 skill）、不含 op/app 的实现与调试（开发事务，本 skill 只对齐其中的游戏概念）、不含任何账号数据（运行时拉取）、知识档不出现特定账号信息

## 配队决策工作流（必做 5 步）

> 没做完这 5 步不算完成一次配队决策。

1. ☐ **收集输入**：目标环境每波次的敌人弱点、当期环境增益/湍流（可得时）、可用角色池与练度快照。判据：三样输入都有明确值或明确标「不可得」，不许缺省编造。必做。
2. ☐ **按弱点与环境筛体系**：读 `references/teams/INDEX.md`，按弱点属性×环境增益筛候选体系。判据：每个候选给一句「为什么匹配」，被排除的当前主流体系给一句排除理由。必做。
3. ☐ **读候选体系档**：拿到骨架槽位、绑定规则、替补矩阵。判据：能回答「这个体系缺某成员时换谁、损失什么」。必做。
4. ☐ **逐成员读角色档并做练度门槛检查**：对照角色档的转化上限与有效词条口径检查练度快照。判据：每个成员给出「够格 / 短板+差多少数值」；角色档「绑定与互斥」节里的硬否决必须拦截（例：护盾生存位进生命烧血体系）。必做。
5. ☐ **输出编队与缺口报告**：最终每队编成 + 一句核心逻辑 + 练度/配装缺口清单。判据：缺口具体到「谁差什么词条、差多少数值」（例：效果命中 109%、转化上限 140%，差 31%）。必做。

## 路由表（按问题域，含数据源优先级）

> 数据源优先级：**MCP 查询工具【官：名单随项目版本更新；行迹、星魂、晋阶材料用到时才向官方 wiki 与 BWIKI 取】≈ 百科官方表【官】> 视频实证【攻：B站+BV号】> 推导口径【攻】**；数值一律满级；装备推荐是条件式（按阵容选择）。
>
> **基础信息查询走 MCP（优先）**：角色定义/行迹满级/星魂效果 → `character_lookup`；光锥（星级/命途/特效全文/获取）→ `cone_lookup`；遗器套装（效果/单件/部位）→ `relic_lookup`。都不需要登录。`relic_lookup` 读仓库里的数据，不联网；`character_lookup` 的行迹、星魂在本地没有缓存时要联网，第一次会慢一两秒；`character_lookup` 与 `cone_lookup` 的晋阶材料只有传 `with_ascension=true` 才取，取的时候同样要联网；数据源里没有的那一块给空值，其余照常返回；联网失败又没有旧缓存时整次报错；模糊多命中返回候选，用官方全名精确查。MCP 不可用或无对应工具（如当期卡池查询）时，直连官方接口——端点与坑见 `sr-od-official-api`；`mechanics/` 速查表兜底。
>
> 路由表内文档路径均相对 skill 根目录（`references/` = 知识语料；`design/maintenance/` = 维护者档案）。

| 问题域 | 典型问题 | 路由 |
|---|---|---|
| **基础信息查询** | 这个角色/光锥/遗器是什么、什么效果、几星什么命途、XX怎么获得/哪里弄 | MCP：`character_lookup`（含行迹满级+星魂全6；`with_ascension=true` 带晋阶突破材料+所属副本，含具体关卡实例）/ `cone_lookup`（含特效全文+获取途径）/ `relic_lookup`（含套装效果+单件+获取途径）；`character_lookup` 按中文名/数字id精确查，`cone_lookup` / `relic_lookup` 按官方全名精确查，模糊多命中用全名 |
| **配队决策** | 怎么配队/选人/换人/这期打什么 | `references/modes/<玩法>.md`（场景）→ `references/teams/INDEX.md`（体系选型）→ `references/lineups/INDEX.md`（阵容档）→ `references/characters/INDEX.md`（按命途定位角色档）；小众玩法不必为其优化配队 |
| **装备选择** | 穿什么/光锥选谁/套装选型/词条堆什么 | 角色档「二、推荐装备」（光锥链+套装条件式+主副词条+转化上限）→ 具体光锥/遗器数据 MCP `cone_lookup` / `relic_lookup`（兜底 `references/mechanics/relic-sets.md` / `references/mechanics/light-cones.md`） |
| **装备与养成操作** | 角色升级怎么操作、缺料怎么补/挂计划；怎么把光锥/遗器装上角色/换下来/查谁占用；升级/晋阶/行迹该用哪个 op、缺料时消耗门在哪；设置 / 更换 / 取消养成目标（游戏里叫「培养目标」）、看养成缺口；周本怎么跟着培养目标走 | `references/mechanics/cultivation-goal.md`（培养目标：怎么读培养目标页、设置 / 更换 / 取消、改培养设置、挂进体力计划、周本怎么跟着培养目标走——键鼠操作 + 读页签操作单元路由）· `references/mechanics/character-enhancement.md`（角色等级线：决策规则/晋阶界面交互/`UpgradeCharacterOp` 路由/缺料四档与④用 MCP 改开拓力·周本计划排产——**改前必问用户**纪律）· `references/mechanics/light-cone-enhancement.md` §2（装备与更换操作路由：浏览清单/试换不抢/明确要抢三情况，含 op 名与失败语义）· `references/mechanics/relic-enhancement.md`（遗器浏览/更换/强化操作路由）· `references/mechanics/trace-enhancement.md`（行迹两阶段：技能升级 + 节点激活，激活归 agent 手动）· op 总清单与编排 → `references/mechanics/cultivation-ops.md` |
| **玩法适配** | 混沌/虚构/末日/异相仲裁怎么打 | `references/modes/玩法层总览.md` → 对应玩法档（规则/增益/适配体系） |
| **机制理解** | 某角色机制/大招充能/命途规则/战斗基础 | MCP `character_lookup`（行迹/星魂官方文本）→ 角色档「一、技能说明」+ `references/mechanics/INDEX.md` → 对应机制档（combat-basics/damage-and-affix/ult-resources/path-joy/path-remembrance 等） |
| **练度评价** | 够不够格进队/差多少 | 角色档「转化上限」+ 深挖实证的毕业面板/配速（参考向）→ `references/mechanics/damage-and-affix.md`（上限语义）；练度成色分层（主力输出星魂优先，0魂平民/2魂小康、角色机制断点表）→ `references/investment.md` |
| **知识库维护** | 新角色实装调研/上版本角色盖棺复核/抽卡决策调研（这期 UP 值不值得抽）/补档/建定时巡检任务或跑一轮攻略知识巡检 | `design/maintenance/research-methodology.md`（米游社+B站 bili-cli 调研流程与入档格式）+ `design/maintenance/patrol.md`（常态化巡检任务书：周期性对照社区共识与环境修正知识库，自包含可交定时任务执行；待复核清单与调研轮次记录等维护状态存巡检工作区，位置见任务书）；角色页数据重跑与比对流程 `design/maintenance/data-pipeline.md`（基础信息已走 MCP，兜底走官方 wiki API） |

**红线**：未命中（知识库无该档）→ 如实告知，给官方 wiki 核验路径，禁止凭训练记忆编造；信息缺口项向用户转述时必须声明「未实证」。

## 知识档公共约定（读档时）

- 证据层级标注：【官】= 官方技能/星魂/行迹文本；【攻】= 攻略交叉验证（标注时效）；无标注 = 两层都有。
- 「有效词条」= 该角色遗器副词条该堆什么；「转化上限」= 转模行迹的收益封顶线，即练度毕业线。
- 角色档/体系档随游戏版本演进；档内「信息缺口」节记录未证实项——向用户转述缺口项时必须声明「未实证」。
- 词条口径结论只对档内标注的版本负责；版本更新后平衡性改动的角色，档内会滞后，交叉验证以官方文本为准。
