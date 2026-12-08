---
name: sr-od-treasures-lightward
description: 要打、自动化、开发或理解逐光捡金系列玩法（忘却之庭·混沌回忆、虚构叙事、末日幻影、异相仲裁）时用——进副本、看环境增益、查推荐阵容、选编队进战斗、领奖励的操作路由与玩法分型知识，references/gameplay.md 装玩法机制全量建档，references/ 另装三篇当期攻略（混沌回忆-当期 / 虚构叙事-当期 / 末日幻影，各写当期能打的难度里，有自动战斗证据的阵容）。凡是「打这期混沌回忆/虚构叙事/末日幻影」「这期最高难度用什么队」「当期攻略」「逐光捡金怎么自动挑战」「异相仲裁怎么进」，或开发逐光捡金相关功能（新类型适配/修挑战 bug/补画面建档）、要了解该系列玩法机制，都先用本 skill，即使没明说。基础配队与养成决策归 sr-od-game-coach；单条 op 的实现与调试归 od-dev-write-operation。
---

# 逐光捡金玩法路由（sr-od-treasures-lightward）

逐光捡金（Treasures Lightward）是常驻高难挑战合集，入口链：大世界 → 手机菜单 → 星际和平指南 → 逐光捡金 tab → 分类页（左侧四类）。玩法总机制与入口链细节见本 skill [references/gameplay.md](references/gameplay.md)；**各副本的逐步操作路由（步骤表/op 参数/结果解读/失败去向/奖励领取）见 [references/operations.md](references/operations.md)**；各画面建档细节走 MCP `get_screen_detail(画面名)`,全部画面名用 `list_screen_names()` 列出。

## 总 checklist（没做完这 5 步不算完成一次逐光捡金任务）

1. ☐ **判类型**：确认目标是四类之一——忘却之庭·混沌回忆 / 虚构叙事 / 末日幻影 / 异相仲裁（挑战 op 的 `mode` 参数对应 `'forgotten_hall'` / `'pure_fiction'` / `'apocalyptic_shadow'`）。异相仲裁未探明，直接告知用户不能自动打。必做。
2. ☐ **收集输入**：① 环境增益（按类型块的读法读当期实值）；② 敌人弱点与等级（编队屏「建议属性」等）；③ 账号练度（mys MCP 直拉：`mys_get_characters` 概况 / `mys_get_roster_detail` 全量；练度判读口径见 `sr-od-game-coach` `references/investment.md`）。判据：三样各有明确值或标「不可得」，不许缺省编造。必做。
3. ☐ **定阵容**：按 `sr-od-game-coach` 的配队决策工作流选体系与成员，交叉游戏内「通关阵容」推荐。判据：每队给出成员 + 一句核心逻辑。必做。
4. ☐ **导航并挑战**：按类型块的「操作路径」跑 op（经 MCP `run_operation`，op_id 格式 `sr_od.application.treasures_lightward.operations.<玩法子包>.<模块>.<类名>`，子包 = forgotten_hall / pure_fiction / apocalyptic_shadow，公共导航无子包段）。判据：op 返回挑战成功状态。必做。
5. ☐ **奖励确认**：挑战流程内的奖励弹窗由战斗 op 自动处理；期次累计奖励按类型块的「奖励」节核对入口。判据：奖励领取情况有明确结论。必做。

## 公共路由（所有类型通用）

- **进副本**：`GotoTreasuresLightward`（`sr_od.application.treasures_lightward.operations.goto_treasures_lightward.GotoTreasuresLightward`，参数 mode = 枚举值字符串）。任意画面出发；已在入口链画面（选关/编队屏等）自动接续，新期开场介绍页与期次更新弹窗自动处理。终点：忘却之庭 = 选关（混沌回忆视图）；虚构叙事 / 末日幻影 = 各自选关。
- **游戏基础信息**（角色/光锥/遗器静态数据）：按 `sr-od-game-coach` 的 MCP 常量查询（`character_lookup` / `cone_lookup` / `relic_lookup`），零 IO 不需登录。
- **首领原型库**：逐光捡金首领 = 「原型怪 + 当期变形」——固有机制跨期跨模式复现，且不一定写在环境文本里。挑战前查 [references/bosses.md](references/bosses.md) 的机制族谱与原型档，当期只对照变形（弱点/数值/场地特性组合以首领信息画面实读为准）；实证到的新固有机制回填原型库。
- **账号养成状态**：mys MCP 直拉（`mys_get_characters` 概况 / `mys_get_roster_detail` 全量明细）；练度判读口径见 `sr-od-game-coach` `references/investment.md`。
- **配队决策工作流（必做，禁止凭可见列表随手凑；星启满分导向）**——八步顺序执行，跳步=配队不可信：
  1. **查攻略**：每节点收集 **2-3 套**能过的阵容（可靠源见「攻略搜索」）。**多篇交叉阅读**：第 1 篇建骨架，后续篇目找增量（参考成绩×金数 / buff 实测换配 / 低配卡线视角 / 自动可行性注记，细则见 gameplay.md「多源阅读法」）。攻略骨架（多期稳定结构）= 环境效果（全局 buff 定主推体系）+ 每节点「boss 机制拆解 + 关卡效果 + 弱点属性 + BUFF 三选一——**每个 buff 都有配套阵容**」。
  2. **归因**：对每套候选回答「为什么能过」——boss 特性适配（弱点命中/召唤物处理/机制对策）还是 buff 适配（该节点 buff 与体系配套）；归因不出的阵容不选（换个期次就失效的抄队）。机制对策含**正向适配与反向避开**两向（攻略实证：击破行动提前对主C是增益，对需叠层/攒战技点的角色反而要避开——差一点满星时的微操杠杆）。
  3. **账号匹配**：推荐阵容 ∩ 账号持有（mys MCP `mys_get_characters` 拉取）——每节点分出「可直接抄」与「缺员」两栏。
  4. **缺员构想替代**：按推荐阵容的**组成构想**组类似队——同体系核心不变，缺位用账号内同定位角色平替（主C/副C/辅助/生存分层对位）。
  5. **强度评估**：对照攻略标注的金数/练度（「21」=2魂1叠影、「2+1」=2魂1专）评估组建队能否单节点拿分；练度判定以**主力输出的星魂**为先——0魂=平民配置（区分「机制完整型/机制残缺型」，后者硬凑不如换体系）、2魂=公认小康线（分层标准与角色断点表见 `sr-od-game-coach` 的 `references/investment.md`）；练度不足的节点**优先换体系而非硬凑**。
  6. **排列组合保下限**：三节点队伍分配（节点间角色不共用，各自独立 4 人队）× 每节点 buff 选择 → 先保证「三个节点强度都足够」。
  7. **分数优化提上限**：在都能过的基础上，强体系配机制最吃它的节点（如击破队配污染/召唤物多的节点），buff 严格按攻略配套表选；星启分档 6000/7800/9900/10200，对照预估总分选档——**满星分数线攻略开头直读**（跨期实证：攻略首段即给「星启 3 路均分 N 满星」，用作预期对照）。
  8. **实战校准**：打一轮拿各节点基线分 → 与攻略参考分对比 → 弱项节点回步骤 1 换阵容（星启各节点支持单独重新挑战，不必三路全重跑）。
- **当期攻略（skill 自带，先用这个）**：[references/混沌回忆-当期.md](references/混沌回忆-当期.md)、[references/虚构叙事-当期.md](references/虚构叙事-当期.md)、[references/末日幻影.md](references/末日幻影.md) 各写一个玩法当期能打的难度里，有自动战斗证据的阵容，按难度、按节点写推荐配队、优势、特殊要求，每套阵容出自同一个来源。写到哪几个难度，看各篇开头的说明。要打的难度某一篇里没有，改走下面的攻略搜索。每篇开头写着适用期的期名；进游戏读到的期名和它不一样，说明这篇过期了，不要用，改走下面的攻略搜索。
- **攻略搜索**：优先 `sr-od-game-coach` 路由表（玩法档/体系档/阵容档）；知识库未命中再查攻略，**固定在米游社**（miyoushe.com，星穹铁道板块路径 /sr/；用户指定的唯一攻略源）——站内搜「<玩法名> <期名> 攻略」（例：末日幻影 支配遗忘 攻略），米游社攻略多含 boss 机制拆解与按 buff 配套的阵容；转述时对未实证项声明「未实证」。三篇当期攻略的成稿收米游社的帖子和 B 站的视频；运行时现搜，来源只有米游社。仅当米游社搜不到当期内容时才 web 搜索兜底（冻梨 taptap/知乎专栏、巴哈姆特分享串为后备源）。检索手段实测：通用搜索引擎索引不到米游社站内——用浏览器后台标签打开 miyoushe 搜索页直接读结果最可靠；文章全文可经 `bbs-api.miyoushe.com/post/wapi/getPostFull?post_id=<id>` 拉取（正文 HTML 含完整文本；图片懒加载，图内信息需另行下载判读）。
- **游戏内推荐阵容**：各类型编队屏的「通关阵容」入口（分布见各类型块）。
- **增益读取（MCP 直读）**：增益弹窗画面已建档的，用 MCP `analyze_screen` 识别对应画面，返回的 extras 字段直接给出结构化增益（槽位/名称/装配态/描述）。**增益选择一律按卡片位置（1 基 = 从 1 开始数），不按名称**——名称随期轮换，锚名称会跨期失效。
- **挑战策略（所有类型）**：直接挑战**最高已解锁难度/关卡**，不逐难度重打——最高 3 星难度跨期记录，新一期自动解锁该难度及全部前置；3 星通关最高解锁难度 = 视同通关全部前置并补发前置奖励（战斗 op 自动处理弹窗）。常规满星后星启开启（3 支不同队伍挑战 3 关）。
- **期次时效**：增益内容、关卡名、敌人配置随期轮换（约 42 天一期），需当期实读，不使用历史值。

## 忘却之庭 · 混沌回忆（FORGOTTEN_HALL）

### 玩法概貌

传统回合制挑战，相对普通：每关 2 波连续战斗（上下半各 1 支 4 人队，共 8 人），波间无结算直接衔接；星数按剩余行动轮计（满星 36）。每关有独立环境增益（记忆紊流，仅当前关生效），是三类中唯一「单层 buff」的玩法。机制细节见 references/gameplay.md「玩法机制」节。

### 操作路径（agent 从零到通关）

逐步路由表（含结果解读与失败去向）见 [references/operations.md](references/operations.md) §2；概要：

1. `GotoTreasuresLightward(mode='forgotten_hall')` → 选关（记忆紊流更新弹窗自动关闭）。
2. 选关界面点目标关卡水晶 → 编队屏（画面：忘却之庭-编队）。水晶的区域名是「水晶-关卡10」「水晶-关卡11」，直接点区域中心。不用通用跳转工具 `goto_screen` 进编队屏：两个水晶通向同一个画面，它只点排在前面登记的那个。
3. 读输入：编队屏每半场「建议属性」（= 该半场敌人弱点表）+ 敌人等级 +「词条-记忆紊流」看本关增益。
4. 跑挑战 ops（见「编队与战斗 op」）。
5. 战斗收尾自动回选关；换下一关回到步骤 2。多关循环编排无现成 op，由调用方控制。

### 攻略与推荐阵容

- `sr-od-game-coach` 路由到混沌回忆玩法档与体系档。
- 编队屏「按钮-通关阵容」→ 弹窗双 tab：推荐 = 全服统计（新期显示「数据统计中」）；好友 = 好友满星记录（各节点 4 人 + 星数 + 一键上阵按钮，套用效果未实测）。页签选中态 = 标签文字转白 + 标签下方 3px 白下划线（y≈296-298），未选中 = 中灰文字、无下划线；档案只识别「弹窗在场」不区分页签（无 op 消费页签态），需要时按白下划线建模板 area 区分。

### 编队与战斗 op

- 组合 op（把子 op 串成完整挑战的入口 op）`TlForgottenHallChallenge`（`sr_od.application.treasures_lightward.operations.forgotten_hall.challenge.TlForgottenHallChallenge`，参数 team_names = 8 个角色中文名的列表（按节点顺序，每 4 人切一节点））：先判断在忘却之庭-编队，清空编队并按名单填人，点「按钮-最终开始」，打完两个节点回到选关。前置 = 已在忘却之庭-编队（组合 op 不做选关→编队屏跳转，操作路径步骤 2 由调用方完成）；不在这一屏会直接失败。
  - 注意：
    - 它会先清空编队屏上原有的队伍，再按名单填。
    - 想用屏上现成的编队：不要跑组合 op，自己点「按钮-最终开始」，改跑战斗 op `TlFhBattleOp`。
- 内部子 op 也可单独跑：`TlFhTeamFillOp`（team_names，清空编队 + 按节点填人）/ `TlFhBattleOp`（node_teams = [[节点1四人],[节点2四人]]，前进 → 秘技 → 开战 → 两节点自动循环 → 挑战成功收尾）。两个子 op 的编队屏布局按混沌回忆标定，别的玩法不可套用；完整 op_id 见 [references/operations.md](references/operations.md) §2。

### 奖励

- 首次 3 星通关最高解锁关弹「快速通关」（视同通关全部前置，奖励列表 + 确认）→「获得物品」页——由 `TlFhBattleOp` 自动处理。
- 期次累计奖励：领奖 op `TlRewardClaimOp(mode='forgotten_hall')`。入口是选关界面右下的「按钮-星芒礼包」，弹窗画面是「忘却之庭-星芒礼包」（印记馈赠 / 回忆馈赠两页签）。前置 = 已在忘却之庭选关屏，或弹窗已经打开。完整 op_id 与用法见 [references/operations.md](references/operations.md) §2.2。

## 虚构叙事（PURE_FICTION）

### 玩法概貌

多波群怪速刷，按击杀数计分。增益双层：编队屏左栏「战意效果」全局单选（对全部关卡生效）+ 每行行尾加号打开「荒腔走板」弹窗三选一（每关独立）。

### 操作路径

逐步路由表（含结果解读与失败去向）见 [references/operations.md](references/operations.md) §3；概要：

1. `GotoTreasuresLightward(mode='pure_fiction')` → 选关（新期开场介绍页自动点「开启故事」）。
2. 选关点目标关卡纸鹤 → 编队屏（画面：虚构叙事-编队）。
3. 读输入：左栏「战意效果」列表 + 每行「荒腔走板」——点行尾加号开弹窗后，用 MCP `analyze_screen` 识别「虚构叙事-荒腔走板」，extras 返回 node_no/boss_name/buffs（含 slot/name/equipped/desc）。
4. 跑挑战 op（见「编队与战斗 op」）。

### 攻略与推荐阵容

- `sr-od-game-coach` 路由到虚构叙事玩法档（群怪/速击体系优先）。
- 编队屏「按钮-通关阵容」辅助查看。

### 编队与战斗 op

- 组合 op（把子 op 串成完整挑战的入口 op）`TlPureFictionChallengeOp`（`sr_od.application.treasures_lightward.operations.pure_fiction.challenge.TlPureFictionChallengeOp`）：参数 team_names（8 人按行序）、buff_slot（战意效果序号，1 基）、buff_slots（每行荒腔走板序号列表，1 基）。前置 = 已在虚构叙事编队屏（组合 op 不做选关→编队屏跳转，操作路径步骤 2 由调用方完成）。
- 内部子 op 也可单独跑：`TlPfTeamFillOp` / `TlPfBuffEquipOp`（buff_slot + buff_slots）/ `TlPfBattleOp`（完整 op_id 见 [references/operations.md](references/operations.md) §3）。

### 奖励

- 3 星首通最高难度弹「快速通关」补发前置奖励——由 `TlPfBattleOp` 自动处理。
- 期次累计奖励领取 op 未建模（挂账；建模可参照 AS `TlRewardClaimOp` 的「覆盖页/领取/无可领」三分支状态机）。

## 末日幻影（APOCALYPTIC_SHADOW）

### 玩法概貌

少怪打机制击破首领 boss：每行（节点）一支 4 人队，共 2 节点；增益 = 每行行尾圆圈按钮打开「终焉公理」弹窗三选一。行内「坚防守备」类按钮是敌方特性查看器（点击只弹说明，不改装配），不是 buff 选项。

### 操作路径

逐步路由表（含结果解读与失败去向）见 [references/operations.md](references/operations.md) §4；概要：

1. `GotoTreasuresLightward(mode='apocalyptic_shadow')` → 选关（新期开场介绍页自动点「前往挑战」；画面：末日幻影-选关）。
2. 选关默认选中最高可玩难度——进编队屏前重新点目标难度标签。
3. 读输入：「末日幻影-首领信息」画面看 boss 弱点与机制；行尾圆圈开「终焉公理」弹窗后，用 MCP `analyze_screen` 识别「末日幻影-终焉公理」，extras 返回 node_no/boss_name/buffs（含 slot/name/equipped/desc）。
4. 跑挑战 op（见「编队与战斗 op」）。

### 攻略与推荐阵容

- `sr-od-game-coach` 路由到末日幻影玩法档（击破/爆发体系优先），boss 机制核对画面：末日幻影-首领信息（`get_screen_detail('末日幻影-首领信息')`）。
- 编队屏通关阵容入口未建档；攻略缺口用 web 搜索补。

### 编队与战斗 op

- 组合 op `TlApocalypticShadowChallengeOp`（`sr_od.application.treasures_lightward.operations.apocalyptic_shadow.challenge.TlApocalypticShadowChallengeOp`）：参数 team_names（8 人按行序）、buff_slots（每行终焉公理序号，1 基，默认 (1,1)）。入口节点自行处理「选关屏→编队屏」跳转（已在编队屏 / 挑战进行中也直接接续）。
- 队伍须避开带警告标记的角色（如当期试用）——可落位但「前往挑战」校验不过、点击无反应。
- 内部子 op 也可单独跑：`TlAsTeamFillOp` / `TlAsAxiomEquipOp`（buff_slots）/ `TlAsBattleOp`（完整 op_id 见 [references/operations.md](references/operations.md) §4）。

### 末日幻影补充（星启交互模型与通关阵容）

- 「通关阵容」按钮位置随布局漂移：双节点(01-03)在编队屏右上 y≈147；星启(04)在同区域 y≈65——点击前以 OCR 实读「通关阵容」文本位置为准。
- 星启编队屏交互模型（2026-11-06 实机）：点行内槽位剪影（x≈1494）= 展开选人列表 + 选中该行；行尾「+」（x≈1826）= 打开该行终焉公理增益弹窗；右上垃圾桶 = 清空全部三行（连增益一起清）；**退出编队屏直接关闭丢弃修改，从节点结算页「退出」回编队屏则保留**；改队后再挑战会弹「战绩重置」确认。
- 通关阵容弹窗已建档，画面名「逐光捡金-通关阵容推荐」（三模式共用组件：推荐/好友 tab、三节点行、一键上阵、换一批、关闭回本模式编队屏）；推荐头像识别实测全部命中。
- **满员验证（星启）**：槽位像素判空在星启布局不可用（V 亮度/SIFT 特征数/剪影模板三方案实测均无区分度——空槽底板 V≈182 与头像同亮、剪影本身高纹理）；可靠信号 = **角色列表卡上的「队伍N」标记 OCR 计数**（12 标记 = 满员）+ 一键上阵确认弹窗预告的各节点持有数（持有不足的位会留空，需手动点槽位补人）。

### 奖励

- 快速通关补发——由 `TlAsBattleOp` 自动处理。
- 期次累计奖励：选关屏左下礼物盒 → 「末日幻影-祭礼奖励」弹窗，两 tab（永劫祭礼=期次星数累计 / 终局祭礼=各难度首通）**各点一次「领取」即全 tab 一键发放**，领取后弹「获得物品」页点空白处关闭——`TlRewardClaimOp` 已建模实跑（无领路径实机验证、领取路径离线样本验证）。⚠️「奇珍琳琅」袋子入口是兑换商店（消耗代币兑换材料），不是领奖入口。
- 星启模式（难度04，三节点）：挑战链已实机打通——`TlApocalypticShadowChallengeOp(team_names 12 人按行序, buff_slots 三节点序号)` 跑全链；`TlAsBattleOp` 可单独重打或从中断接续（起点=选关屏或节点画面）。识别阈值已按实机定标（以 MCP `get_screen_detail` 为准；选关屏部分阈值待复验）。

## 异相仲裁（ANOMALY_ARBITRATION）

未探明：无画面建档、无挑战 op。`GotoTreasuresLightward` 对它的分支点击入口按钮后显式失败挂账。用户要打它时如实告知未支持——需要先完成画面建档与挑战 op 建模（开发侧工作），再谈自动化。

## 现状边界

- app 整体（选关循环 / 星数检测 / 满星自动下一关）未迁移新框架：单次挑战的各 op 可用，多关编排由调用方控制。
- 忘却之庭星启模式（难度 12,3 节点）未适配。
- 所有增益按位置选择不按名称；所有点击坐标以 MCP `get_screen_detail` 建档为准，不在本文硬编码。
