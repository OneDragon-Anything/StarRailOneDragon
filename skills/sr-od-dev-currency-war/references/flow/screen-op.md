# 画面 op 与观察域(screen-op)

> 组件 = `operations/cw_screen/`(一画面一 op)+ `obs/`(一屏一解析器)。路径根 = `src/sr_od/application/currency_war/`;代码定位一律用 `文件::符号名`。

## 1. 画面 op(职责四段 · node = 1 + N + 策略器按需)

- **一画面一 op**,每屏独立类直继承框架 `SrOperation`(无共享基类)。职责按四段组织:识别 → 上报 → 特殊画面流程处理 → 正常画面的策略器处理。

1. **识别**:判定当前画面身份(进入本 op 的前置检查);
2. **上报**:显式读屏〔唯一读屏点〕→ CwScreenXxxObs → `report_screen_*_obs` 写入 game state(`kernel/cw_screen_report/` 每屏一文件)——**上报先于处理**,特殊流程与策略器消费同一份观察;子态分支例外(备战特殊流程段,见「备战(CwScreenPrep)特殊」行):非常规子态帧的子态识别前置(段 1 先于读屏上报,命中即跳过全量读屏与上报),段 2 语义扩展 = **子态流程事实写**(Match 流程态字段配对写 + 接管失效写)非 obs 上报——流程事实不进 game state(真值域不混流程事实);
3. **特殊画面流程处理**:弹窗/锁定态/按钮换形态这类**答案固定**的状态——画面 op 自己的流程反射(识别 + 点击 + until 验证),不问策略器;
4. **正常画面的策略器处理**:需要判断的交策略器——决策(game state 零参读;本帧无动作 = Obs outer_loop 口径)→ 动作〔零读屏〕→ round_wait 循环无防御上限;**终结动作返回主循环**。

- **分段判据**:答案固定的 → 特殊流程;需要判断的 → 策略器。(「单选族」= 事件选卡屏的旧称:有选择面但选完即走,选择判断归策略器、确认链是机械反射。)
- **出口语义**(决策循环只有三种出口):①**终结动作**(执行即本访问结束返回主循环);②**异常 fail**(策略/执行异常上抛交外循环 retry 链;空候选 = 零点击 success 交回,禁盲选派发);③**Obs outer_loop**(本帧无动作的合法返回)。决策无有效输出/返回词表外类型 = 具名 round_fail 保留证据,不发出无依据的动作。
- **画面 op 不支持局外单独调用**:是对局上下文内的组件,不设单跑防御分支、不设兜底决策路径——无 match 场景由上下文缺失自然失败。
- **已登记变体:等待 1-1 就绪等待**(全部画面 op 中唯一允许观察 node 内轮询的特例):1-1 开局补给动画长且无结束标志,只能轮询到框架认出备战画面(清单 = 备战家族 + 压在备战上的「奇遇介绍」浮层,见设计文档 `docs/develop/sr_od/application/currency_war/screens/wait_one_one.md` §1)——轮询放观察 node,超时 = 存图保留证据 + round_fail 交外循环。已登记例外仅此一条,新增观察内轮询画面必须先登记再写代码。
- **复盘同步义务**:新增/停用画面 op 须同步渲染器 `skills/sr-od-dev-currency-war/scripts/replay_to_md.py` 的画面注册表(ACTOR_REGISTRY/SCREEN_REGISTRY)——未注册的 CwScreen 前缀 actor 会在复盘报告暴露「未注册写入者」尾注。
- **派发动作 op 后读结果**:画面 op 派发动作 op 的每个调用点(备战决策环、开店流程段、选择族画面 op、刷新奇美拉与主角光环两个画面 op)都读动作 op 交回的 round 结果——不成功(对局状态没就绪的带原因失败)就以 `round_fail` 结束本次访问,状态文案带上动作 op 的 `status`;动作 op 在构造那一步被拒(调用方可纠正的拒绝,`ValueError`)同样以 `round_fail` 结束本次访问、状态文案带原因——经 `execute()` 派发的选择族画面 op 用助手 `CwOperation.run_action_op` 把构造、执行、读结果合成一步,其余调用点构造完紧接着 `run()`、异常照常向上抛([action-op.md](action-op.md) §1「校验落点契约」);不重试、不换动作,交外循环按当前画面重识别重派。不读结果的话,动作 op 的失败在 bot 路径上没人接:画面 op 原地重新决策、不停机。
- **node 结构 = 1 + N + 策略器(按需)**:即「1 个识别+上报节点 + N 个特殊流程节点 + 1 个策略器节点」——识别+上报合并一个 node(前置检查 → 读屏 → 上报);特殊流程每类一个独立 node(按需 0..N,**禁多个特殊流程挤在一个 node**);策略器循环一个 node——**有判断需求才有**:处理方式全固定的屏无策略段,画面 op = 1 + N(现役实例 = 敌人信息浮层 `CwScreenEnemyInfo`:识别+上报 node + 点「按钮-关闭」特殊流程 node)。特殊流程 node 的本段识别(标志判定/确认定位)= 决策环读屏例外第三类(§2)。「识别+上报合并一个 node」的线性序在子态分支例外:备战子态识别五查落观察 node 最顶部(先于读屏上报,命中即跳过读屏上报)——子态识别前置 = 识别的细化,处置段的 node 归属按「同画面子态的 node 归属」判。
- **同画面子态的 node 归属**:同一画面的不同子态,处置类似(同一段处置逻辑,子态只是入口条件不同)→ 可共享一个 node;子态间处置互斥(某子态一定只做的事,另一子态完全不做)→ 每类处置一个独立 node——处置完成的出口直达终点(round_success 专属状态词、无后续边 = 本访问结束交回主循环),未命中子态经状态词条件边过到下一处置 node。
- **弹窗归宿形态三分**:
  - **有独立 id_mark 身份的弹窗屏** → **独立画面 op**:四段只走「识别 → 上报 → 特殊流程」即交回主循环,无策略段(先例 = `CwScreenDeployNotFull` / `CwScreenNoFrontHint`——出战单击后渲染的两类真弹窗,经主循环阶段一身份分发接管);
  - **无独立档但经阶段三规则派发的独立 op**(阿哈装备)= 合法现役形态——归宿细化(判定宿主画面与是否设独立 op 的前置检查形态)随下批迭代裁;
  - **无独立身份的浮层/子态** → **宿主画面 op 的特殊流程段**;
  - **处置需要判断的子态 → 宿主画面 op 的优先分支**:子态在场时本次访问先走它,常规路径一步不做——观察 node 顶部识别子态并上报读数(零点击),决策动作 node 顶部调策略器的专属入口,由动作 op 落地;不设独立画面档、不设独立收尾 op。先例 = 合成确认浮层(备战的子态,见下方「备战(CwScreenPrep)特殊」行)。
- 备战(CwScreenPrep)特殊:全量观察(heavy)+接管补采+审计留在观察侧的观察 node;决策动作 = 单动作 while 循环;商店编排(`_open_shop_phase`)。**特殊流程段消费首批实例 = 备战交互三段链**(自主循环备战分支迁入,迭代 2026-11-18-prep-special-flow;宿主表述 = `operations/cw_screen/cw_screen_prep.py`):**合成确认浮层优先分支**(浮层 = 备战的子态:在装备栏内找成对的 ✕/✓ 定位,识别住 `obs/cw_synthesis_overlay_obs.py`;读数写 game state `synthesis_overlay`,该字段只有观察上报一个写端)。观察 node 最顶部先探商店开态(只找不点,判据 = 框架认出「货币战争-备战-开商店」画面,走 `CwOperation.at_screen`,该画面档的识别标志「按钮-收起」∧「标识-备战阶段」全中才算;商店开着的帧不识别浮层——商店开着时不识别右侧装备),商店没开再识别浮层并立即上报。浮层在场 = 本次访问走**零点击观察通道**:观察 node 只做三件事——上报浮层读数、过 match 缺席前置检查、提前构建动作执行器——子态识别/清场/收店探测/接管补采/全量观察/审计全部跳过;决策动作 node 顶部(三处置之前)调策略器 `decide_synthesis_overlay` → 确认/取消动作 op → 经终结口交回主循环。有按钮候选但配不成对、或配对有歧义 = 观察失败(round_fail 交外循环重读,不写该字段);处置连续三次后浮层仍在场 = round_fail(计数 = `cw4_counters` 分键 `synthesis_overlay_click`,只在确认浮层不在场的帧清零)。处置的触发只认本次访问的识别结果,不拿字段值当触发(字段留着上一帧的值)。浮层不在场,接着做**子态识别五查**(先于 match 缺席前置检查/清场/收店探测/全量观察/补采/审计;优先序 0 > 选择主角 > a > b > c),命中即跳过全部既有前置段,五查全未命中走现行全量路径零变化。画面类的子态一律按画面档认(框架认画面,`CwOperation.at_screen`:该画面档的识别标志全中才算),不挑区域认字。五查逐条(触发条件 → 处置):
  - **0 锁定确认态**:`Match.locked_resume` 在场(含 3b 重试耗尽后主循环重派发的重入帧)→ 直达处置 3b;
  - **选择主角变体态**:框架认出「货币战争-备战-选择主角」画面(识别标志 = 按钮「选择主角」∧「前台区域」;位面末 BOSS 战前强制环节)→ 经状态词条件边直达独立处置 node(点「按钮-选择主角」,直到光环屏标题出现;连等封顶 `SELECT_HERO_CLICK_MAX`);
  - **a 返回按钮子态**:框架认出「货币战争-备战-策略锁定」画面(识别标志 = 右上「返回投资策略选择」钮 ∧「备战阶段」;投资策略屏上没有这两块,不会被认成锁定态)→ 进入处置 a;
  - **b 接管局探针子态**:`opened_via=='takeover'` 且尚未探测过(接管局必经,位面 1 第 1 节点的接管局同样探测)→ 分支进入即写接管失效字段(先于探测点击,覆盖全部接管局)→ 点「按钮-商店」试探商店可开性(识别性点击,读屏例外 §2④;可开 = 框架认出「货币战争-备战-开商店」画面)→ 判定:可开 = 非锁定 / 不可开 = 锁定 → 探测后写去重标志(一次写);非锁定时收店恢复后按序跑齐全部既有前置段走常规 / 锁定时三字段配对写直达处置 3b;
  - **c 补给分流子态**:节点序表当前节点为 supply 且补给未确认 → 进入处置 c。

  决策动作 node 顶部(段序号置位之前)做**三处置**:a 点「货币战争-备战-策略锁定.按钮-返回投资策略选择」(成败均交回主循环,计数 = `cw4_counters` 分键 `back_to_strategy_symptom`,cw4 前缀 = 历史策略包代号的遥测键命名残留,该包已删除)/ b `locked_resume_sync_and_battle` 同步步骤+出战(成功 = 锁解除+交回;未执行时重试保持锁定,每访问最多 4 次,耗尽 → 访问 fail → 外循环连续失败计数)/ c 点「返回补给阶段」(成败均交回主循环);交回 = round_success(wait 2/3/2),战斗窗置位由外循环回调统一承载。三子态不拆独立 op(宿主同 = 备战画面;a 子态的锁定帧在外循环另按「货币战争-备战-策略锁定」画面身份派 `CwScreenPrepLockedReturn`,本 op 里的 a 查是访问中途才出现时的深防线;c 子态同理——外循环对「货币战争-备战-补给锁定」画面按同一判据 `supply_divert_needed` 先分流,要回补给画面的帧在主循环就派锁定返回 op,本 op 里的 c 查是深防线);三处置互斥(a 只点返回投资/b 只锁定出战链/c 只点返回补给)→ 按「同画面子态的 node 归属」应拆三个独立特殊流程 node,现状三类处置挤在决策动作 node 顶部 = 待整改(登记在待跟进事项文件 `.temp/tracking/currency-war/待跟进事项.md` 的「备战三处置拆独立 node」条)。
- 行为规范与观察域细则 = 本篇;逐屏观察实现细节 = obs 解析器代码注释;画面身份 = screen_info yml(id_mark 组合)+ [loop.md](loop.md) 分发规范;画面能力清单(每屏能发什么动作)= [action-op.md](action-op.md) §6。

## 2. 观察域(obs/)

- **唯一读屏点**:画面 op 观察 node 的显式读屏(备战入口全量观察 `operations/cw_screen/cw_screen_prep_observer::observe_prep_screen` 为其重型形态,里面认一遍的一步是 `obs/cw_observe_full::read_prep_frame`;MCP 的 `analyze_screen` 读备战家族画面时调的也是 `observe_prep_screen`,见 SKILL.md §1.4);已登记读屏例外——①策略显式发出 Obs(in_place) 触发的重观察;②终结分支返回前机械保留证据读(零决策、不做效果验证,读数只写入缺陷记录行);③特殊流程 node 的本段识别(§1 段 3:答案固定状态的标志判定与确认定位,先例 = `CwScreenDeployNotFull` 落地复查位与 `CwScreenNoFrontHint` 确认后的标志复测);④段 1 子态识别的识别性点击(备战特殊流程:探测点击〔点「按钮-商店」试探商店可开性〕与非锁定收店恢复点击——点击 = 识别手段非策略动作,裁决结论经段 2 流程事实写上报);⑤观察 node 顶部的子态前置识别(备战:商店开态探测与合成确认浮层识别——只找不点,读的是子态标志不是全量观察,结果决定本次访问走不走浮层分支);⑥备战执行器分派出战前认画面形态(`prep_actions.PrepActionExecutor._claim_start_battle_form`:用宿主画面 op 当轮的截图 `last_screenshot`,不新截图,认一次当前是哪个备战家族画面——备战、补给已选过的「补给锁定」照常分派,「免战」带跳过子态分派,「茶歇预告」不分派并写受阻回执,其余形态守卫断言零点击;形态清单 = `CwOperation.prep_claim_extra_screens`,与主循环认领备战用的同一份)。
- **观察标准化规则**:观察内容在所属域存在标准注册数据(名字类:投资环境/投资策略/角色/装备等注册表)时,观察 node 必须把读数**转换成标准注册数据再上报**——转换两段:①形变归一(分隔符/全半角等 OCR 常见形变)后精确匹配;②不中再做 LCS(最长公共子序列,OCR 文本相似匹配算法)相似匹配(域级单一实现 `kernel/cw_obs_core.py::lcs_resolve_strict`,阈值常量住各屏);两段皆不中 = 转换失败。**LCS 阶段执行次高分差拒判**——最高分未明显高于次高分 = 歧义 = 转换失败,禁直接取最高分;读到的名字比归到的名单名长、而名单里有更长的名字把它整个包含在内(如「特战资金」/「特战资金+」)= 分不清,同判转换失败。**候选名单逐格写认不出(带候选名单的画面专用,细则登记于 game-state.md §5)**:候选名单(投资环境/投资策略/武装箱/星徽秘典/主角光环这类摆出来让玩家从中选卡的画面)按格转换,某一格两段皆不中、或整格没读到字 = 那一格写认不出标记(裸名单域写保留名 `CANDIDATE_UNKNOWN`,判法收在 `kernel/cw_game_state.py::candidate_is_unknown`),名单照写、观察照常成功——不再因为一格读不清就不写整份名单;多候选命中同一注册名(选项互斥屏)时只把冲突的格降成认不出,精确命中的留一格(重复名合法的观察面不查)。一条龙画面 op 的闸照旧在:名单里有认不出的格 = 本轮 round_fail 交外循环重读(名单已写进 game state,闸挡的是策略器);agent 一侧看回执 `unknown_slots` 的 `options` 键。标准化后下游全链只在标准名上工作:决策消费标准名,动作上报只携 idx,名字由 game state 标准名单一源按序号提供——动作/上报层零名字转换。未标准化的名字类直报 = 待修问题,禁新增。**登记例外——参考读数类**:流程不依赖的名字读数,对不上注册表时不上报失败。先例 = 合成确认浮层框内的装备名:以 `name=None` 连同分数照报、观察照常成功(流程只依赖按钮坐标;按规则提前失败会让模态浮层永远收不起来、整局停);对得上时取的仍是注册表标准名。新增此类例外,必须在代码注释里写明「流程为什么不依赖这个名字」。
- **实例载体纪律**(决策输入与机械执行载体分立):凡用于**决策**的输入(候选内容)与**门槛判定**(候选非空)一律取 **obs 载体**(观察 node 挂实例属性)或**game state 槽**(零参读);画面 op 实例上的其他载体只准存**机械执行细节**(点击点等「往哪点」),禁承载决策输入、禁作决策门槛。
- 观察 node 上报 = `report_screen_*_obs` 写入 game state(`kernel/cw_screen_report/` 每屏一文件)。**上报接口包形态**:每屏一文件(obs 类 + report 函数同居,与动作侧 `cw_action_report/` 每动作一文件对称);obs 类 = `CwScreenXxxObs`(该屏一次观察的类型化载荷,纯数据);上报函数 = `report_screen_<snake>_obs`(「一个上报概念一个形状」,禁按类型聚合的分派转移函数)。节点推进上报族例外:推进走 kernel `report_node_advance`(trigger 封闭集单一源 = 内核 `NODE_ADVANCE_TRIGGERS`),不设 report_screen 形态。chosen_*(选择落地记录)不进 report——由动作上报/获得链按「点完即写」契约承载,字段级归属 = 代码字段定义注释(`kernel/cw_game_state.py`)。
- **观察对账唯一发生点**:推算状态 vs 下一帧实读的比对只在观察边界(report 写入 game state 时,由 game state 执行仲裁 `kernel/cw_reconcile.py`);其余任何层不做双态比对。
- 观察 node 上报 = `report_screen_*_obs` 写入 game state(`kernel/cw_screen_report/` 每屏一文件)。
- **观察坐标上报按动作 op 需要定**:实体坐标能由动作 op 按画面建档(固定槽位/固定网格)从下标换算出的(前排/后台/备战栏/商店牌/装备栏等),观察只报下标事实,坐标不上报;动作 op 无法从下标换算坐标的实体(位置随局浮动,如晶矿/浮层按钮),观察必须报坐标——这类坐标是 SKILL.md §1.4 参数分类第③类(显式传坐标)的唯一来源,动作 op 零内部识别。需要坐标的实体,坐标 game state 与 extras 同源可得,不得只存在于 extras。坐标字段只由观察上报写入(每次整表覆盖、随帧刷新);**禁止动作执行后回填坐标**(实体刚获得时还没有画面读数);坐标缺席语义 = 动作发出侧跳过该动作、下一帧重新观察后重派,禁止猜值回填。先例:事件线 pick 族的选项坐标字段。
- **观察层失约抛错**:决策入口消费的 payload 槽离屏 None = 观察层失约(如 shop payload 离屏)——显式报错,禁策略侧兜底。
- MCP 的 `analyze_screen` 读货币战争的画面,走的都是画面观察器:调的读数函数和画面 op 的观察相同,并且写对局状态(个别画面在对局状态里没有字段,只交回读数,回执里说明原因)。逐屏的入口函数见 `docs/develop/sr_od/backend/architecture.md`「画面观察器」一节末尾的清单和 SKILL.md §1.4,这里不重复列。
- **观察事实双面同集**:同一画面单帧读屏得到的结构化观察事实,op 上报(game state)与给 agent 的结果(extras)两面键集一致——op 读到的,extras 必须同键返回;只加一面 = 违例,实现同源不豁免(共用同一实现但 extras 不把结果带回仍算缺)。跨帧推导状态与流程事实不属观察事实,两面都不放。用途 = MCP 调用方与策略层消费同一次识别,MCP 侧零推算。键集的例外按下面两条登记。同名的键,两面的值可以不一样:写进对局状态的值按本篇和 game-state.md §3,给 agent 的值按下一条。
- **画面的识别范围和读数怎么给**:每个画面识别什么、返回什么,以它的识别范围为准,范围外的键不返回。范围内的键这一帧没读到时给 `None`,不拿默认值、上一次的值、估出来的值、对局状态里的值来填;写进对局状态的那一份照旧。条文和例外清单的单一源 = `docs/develop/sr_od/backend/architecture.md`「画面观察器」一节,这里不复述。
- **仅给 agent 的读数类**(双面同集的登记例外,封闭清单):入列要同时满足两条——对局状态里零读端、不参与 bot 决策;能由两面共有的读数直接算出,或只用于 agent 判断某个 op 能不能调。现役:主角光环选择的 `aura_card_selected`(有没有卡被选中;bot 读 `aura_selected_slot`)与 `gold`(右下角「持有 N」的金币数;bot 刷新/买卡的余量判定读备战金币,这个数只给 agent 判断刷新光环候选的余额)、开拓商店的 `mode` / `refresh_slot` / `pam_progress` / `showcase_card`、开商店画面的 `shop_cards` 里每张牌的 `affordable`(这张牌现在买不买得起;一条龙自己按金币判,不读它)。新增须先登记进本条再写代码。
- **只给一条龙的读数类**(双面同集的登记例外,封闭清单):对局状态里有、给 agent 的结果里不返回的键。入列要同时满足两条——它不是这一帧从画面上读的,是按这个画面的识别范围从对局状态带给一条龙用的;agent 用不上,或者画面上另有来路。现役:专家邀请函的上阵羁绊计数 `board`(这个画面只识别选项;阵容计数取自对局状态,给一条龙的选卡判据用;agent 要阵容羁绊计数,看备战画面的读数)。新增须先登记进本条再写代码。
- **识别不到就是 bug 的停机规则**(与动作侧「点完即写」同族规范):商店未识别卡等观察侧停机见 [guards.md](guards.md);认不出的格子按未知格上报,见 guards.md §4。

## 3. 观察解析工具箱(obs/ 地图)

一屏一解析器;识别机制不出观察域,解析器只回答「读到什么/可不可信」(符号 = `obs/<模块>`):

| 模块 | 管什么 |
|---|---|
| `cw_observation.py` | 备战屏观察上报主链(read_game_state 直写 game state) |
| `cw_observe_full.py` | 全量观察(heavy)认一遍 `read_prep_frame`(只被 `observe_prep_screen` 调,认完不写状态;bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是 `observe_prep_screen`;装备三路) |
| `cw_chimera_banner_obs.py` | 奇兽花园横幅读法(纯读两半:CV 半进 `read_prep_frame` 认图标路、文字半主线程收尾以 `board_ok` 为门,`merge_chimera_garden` 纯函数唯一判定点;结果挂 `PrepFrameReading.chimera_garden`,只被 `read_prep_frame` 调) |
| `cw_identity_obs.py` | 备战屏视觉身份观测(SIFT;bench/deployed 槽位身份) |
| `currency_war_char_id.py` | 角色识别 SIFT 模板匹配(立绘模板库) |
| `currency_war_cv.py` | 备战阶段传统 CV 检测工具 |
| `cw_back_layout.py` | 后排槽位布局(公式 + CV 实测双通道) |
| `cw_equipment.py` | 装备视觉识别 |
| `cw_node_obs.py` | 节点选项观测(遭遇/补给 → 类型化 Option) |
| `cw_dream_dance_obs.py` | 梦境交织共舞弹窗读法(纯函数 `read_dream_dance_frame`:`read_prep_frame` 不消费;候选卡带内三子带 OCR——名字/详情/已选择标记 → 候选 + 选中归属 + `orphan_marks` 孤儿标记数;红提示条 → `ready`;bot 画面 op `CwScreenDreamInterweaveSelect` 与画面观察器 `cw_screen_dream_dance_observer.py` 共用) |
| `cw_node_reader.py` | 节点行类型识别(纯 CV) |
| `cw_briefing_obs.py` | 简报屏读法:认一遍 `read_briefing_frame`(敌人词缀 + 位面首领 + 敌人难度 + 奇遇伙伴名;只被 `observe_briefing_screen` 调,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是它) |
| `cw_invest_env_obs.py` | 投资环境屏读法:认一遍 `read_invest_env_frame`(三张环境卡的名字 + 整组刷新剩余次数;只被 `observe_invest_env_screen` 调,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是它) |
| `cw_invest_strategy_obs.py` | 投资策略屏读法:认一遍 `read_invest_strategy_frame`(三张策略卡的名字 + 逐卡刷新剩余次数,分组形态按组标题定排法;只被 `observe_invest_strategy_screen` 调,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是它) |
| `cw_settlement_obs.py` | 结算画面的读法:认一遍 `read_settlement_frame`(战后生命值、胜负、连胜连败、挑战进度、头部位面轮次与节点类型、等级经验、伤害遥测) + 各解析纯函数 |
| `cw_trainshop_obs.py` | 开拓商店画面的读法:认一遍 `read_trainshop_frame`(四槽商品 + 开拓力余额 + 帕姆王进度);MCP 的 `analyze_screen`(经画面观察器 `cw_screen_train_shop_observer.py`)读整个面板并写对局状态;买商品、全部刷新两个动作 op 读自己要用的那一小块 |
| `cw_plane_detail_obs.py` | 位面详情画面的读法:认一遍 `read_plane_detail_frame`(底部节点条每格的类型和坐标、正在看第几个位面、详情条类型名和首领大图标、词缀横条、敌人难度参考值);接管补采的画面 op `CwScreenPlaneIntel` 和 MCP 的 `analyze_screen` 读的都是它 |
| `cw_shop_refresh_obs.py` | 商店刷新钮标价/按钮态现场 OCR |
| `cw_arbitration.py` | 观察层读数多源仲裁统一注册面 |
| `cw_resume_lock.py` | 恢复局锁定检测纯函数 |
| `cw_anchor.py` | 流程转点观测识别标志机制(ANCHOR_REGISTRY;惰性纯机制面,观测-only) |
