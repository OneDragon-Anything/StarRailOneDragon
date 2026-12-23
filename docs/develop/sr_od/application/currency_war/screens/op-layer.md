# 画面 op 层设计(op-layer · 行为规范 + 上报接口 + 形态分型 + 观察解析工具箱)

> 本文 = 画面 op 层唯一设计权威版本:**§1 行为规范**(每个画面 op 必须表现成什么样,合同)、**§2 上报接口**(观察数据怎么进状态容器(GameState))、**§3 形态分型**(全部画面 op 的形态分类;不入型的 4 屏单列 §3.1)、**§4 适用范围边界**(本层不承载的机制)、**§5 观察解析工具箱**(obs/ 地图)、**§6 流程转点观测识别标志**(在库机制)。各画面的具体文档 = 同目录各篇(一画面一文档,索引 = [README.md](README.md))。代码引用 = `文件::符号名`(路径根 = `src/sr_od/application/currency_war/`)。
> 术语:全库术语表 = [README.md](README.md)「术语表」节(内置动作/零判效/落地复查/观察即真值/逻辑态/对账/状态容器/帧与帧代次/返回主循环/中断恢复的对局/动作类型清单/数字来源标注四形态/“零X/X即Y”句式)。**逻辑态** = 动作执行后不经观察、按游戏规则推算并直写状态容器(GameState,游戏状态对象,下同)的预期状态,例:买牌后金币 −40、备战席 +1;下一帧观察不符以实际观察为准。**obs** = 一个画面一次观察的结果对象(类型化载荷);**report** = 该画面在 kernel 侧的上报函数,把 obs 写进状态容器。**GameState/记录模型** 字段语义 = 代码字段定义注释(`kernel/cw_game_state.py`)——记录模型管「记什么」,本文管「谁在什么时机喂进去、决策怎么消费、动作怎么落回」。

## §1 行为规范

### 1.1 总则:每个画面 op = 两个 node(观察 → 决策动作),直继承 SrOperation

画面 op 不设共享基类:每个画面一个独立类直继承框架 `SrOperation`,类内声明两个 node。

```
画面 op 入口
  ├─ 观察 node(is_start_node):
  │    门(画面身份/节点完成判定;身份门 miss = round_fail 返回主循环重新判定,
  │        完成门 miss = 画面已离开,round_success 结束本次访问;就绪等待变体门
  │        (已登记唯一,WaitOneOne)= 未就绪未超时 = round_wait 等下一帧,
  │        超时 = round_fail(见下方「已登记变体」条))
  │    → 显式读屏(本 op 唯一读屏点)→ 组装 CwScreenXxxObs
  │    → report_screen_xxx_obs(gs, obs) 落状态容器(match/gs 缺席的局外兜底路径跳过)
  │    → obs 挂实例属性,round_success 进决策动作 node
  └─ 决策动作 node:
       落地复查(顶部;仅限未迁移屏:上轮动作已发 → 画面标志不在 = 已生效
         → 补记录 + success 结束本次访问;即时上报屏 = 发出即终结,零落地复查)
       → 决策(从状态容器零参读;恰一个动作;备战空动作 = CwActionObsParam
         scope='outer_loop' 合法结束本次访问——原 HoldFrame 并入,用户裁定 2026-09-20;
         备战域发出决策 = mandate_v1 决策链最先检查的发出点(`bridge._launch_front_check`,
         `decide_prep_screen` 入口消费),出战就绪帧短路三遍编排直接产
         受限商店访问/出战意图——决策面在策略器,CwScreenPrep 决策段
         消费意图落执行)
       → 动作(经动作 op 机械执行;动作 op 自上报推进逻辑态,不读屏)
       → round_wait 循环推进(node runner 每轮给新帧)
```

- **两 node 职责**:观察 node = 门 + 读屏 + 观察结果上报,无循环、小预算(已登记变体例外唯一 = 等待 1-1 就绪等待,见下条变体注);决策动作 node = 落地复查(仅限未迁移屏)+ 决策 + 动作,迭代一律 `round_wait`(不烧 node 重试预算)。act node 保留在用 `node_max_retry_times` 值(仅框架异常路径消费,不新建上限机制)。**投资两屏/补给/遭遇/策划/装备已迁即时上报 + 发出即终结形态**(用户裁定 2026-09-21,skills/sr-od-dev-currency-war/references/flow/action-op.md §1「点完即写」;遭遇 = 事件屏刷新链统一迭代拉齐,策划/装备 = 删除两步写法的迭代拉齐):零落地复查——发出确认链(动作 op 内点完确认或点卡即选,立即按成功写结果)后 `round_success` 终结返回主循环;确认未生效 = 代码 bug,overlay 残留由外循环按当前画面重识别重派,修法 = 点击链可靠性。
- **已登记变体:等待 1-1 就绪等待(全部画面 op 中唯一观察轮询;用户裁定特殊等待)**:`operations/cw_screen/cw_screen_wait_one_one.py::CwScreenWaitOneOne` 的观察 node = 就绪轮询主体。这条特例存在的原因:1-1 开局补给动画长且无结束标志(用户口述;op 模块头「用户裁定特殊等待」),只能轮询到备战画面出现;无完成门可判:未就绪 ≠ 画面已离开,miss 即 success 结束本次访问会落未知画面重判;无动作可迭代:act 零动作,循环无处挂靠。所以轮询放在观察 node 里,这是全库唯一允许观察 node 内循环的特例。口径:框架认出备战画面(清单与判定见 [wait_one_one.md](wait_one_one.md) §1)= obs 装载 + 占位 report → `round_success` 进 act(无动作 success 结束本次访问);未就绪未超时 = `round_wait(ONE_ONE_POLL_INTERVAL_S)` 等下一帧(wait 语义不耗框架 retry 预算);超时 ≥ `ONE_ONE_MAX_WAIT_S` = 存图保留证据 + `round_fail` 交外循环(失败治理出口)。边界:①闭集 = 本条唯一,新增观察轮询屏先登记本条再写入代码;②固定超时 = 失败治理出口非迭代上限,与「循环无上限规范」不冲突(彼条适用于决策动作 node 循环与外循环轮次推进,失败类出口不属于迭代上限);③轮询轮与超时轮不装载 obs,画面判定外不读屏——读屏点纪律不放宽;④超时后重派预算归外循环(`operations/cw_loop.py::CwLoop.OP_FAIL_REDISPATCH_LIMIT` 网)不变。as-built 细节单一源 = [wait_one_one.md](wait_one_one.md);行为测试 = `sr-od-test/test/sr_od/application/currency_war/operations/cw_screen/test_cw_screen_wait_one_one.py`(就绪判据),超时路径见 `sr-od-test/test/sr_od/application/currency_war/operations/test_cw_loop.py` 的投资环境链测试。
- **观察标准化门(用户裁定 2026-09-22,全域行为规范)**:观察内容在所属域存在标准注册数据(名字类:投资环境/投资策略/角色/装备等注册表)时,观察 node 必须在观察时把读数转换成标准注册数据再上报——转换两段:①形变归一(分隔符/全半角等 OCR 形变族)后精确匹配;②不中再 LCS 相似匹配(域级单一实现 `kernel/cw_obs_core.py::lcs_resolve_strict`,阈值常量住各屏);两段皆不中 = 转换失败。**相似匹配(LCS)阶段执行次高分差拒判——最高分未明显高于次高分(差值不足已登记常量)= 歧义 = 转换失败,禁直接取最高分**(先例 = 投资环境屏;用户裁定 2026-09-22 全族统一)。读到的名字比归到的名单名长、而名单里有更长的名字把它整个包含在内(如「特战资金」/「特战资金+」)= 同样是分不清,同判转换失败。**候选名单逐格写认不出(带候选名单的画面专用)**:候选名单按格转换,某一格转换失败 = 那一格写认不出标记(裸名单域写保留名 `CANDIDATE_UNKNOWN`,判法收在 `kernel/cw_game_state.py::candidate_is_unknown`),名单照写、观察照常成功——不再整帧不写;多候选命中同一注册名(选项互斥屏)时只把冲突的格降成认不出,精确命中的留一格(重复名合法的观察面不查)。一条龙画面 op 的闸照旧:名单里有认不出的格 = 观察 node round_fail 交外循环重读(名单已写进状态容器,闸挡的是策略器);agent 一侧看回执 `unknown_slots` 的 `options` 键。标准化后下游全链只在标准名上工作:决策消费标准名打分;动作上报只携带选择序号(`slot`),名字由状态容器标准名单一源按序号提供,动作/上报层零名字转换。收敛在途:投资环境屏已落地;其余名字类观察屏为登记已登记的待修问题,逐批收敛,禁新增未标准化直报。
- **候选坐标观察上报(用户裁定 2026-09-22 定方向、2026-12-03 定判据,全域行为规范)**:候选卡这类「点哪个选项」的点击坐标,要不要随观察一并上报进 game state,看画面档里有没有给这个位置建档。没建档的(补给、投资环境、投资策略,以及星徽秘典、武装箱选择、幕后茶歇、茶歇对话;清单 = `kernel/cw_game_state.py` 的 `_PAYLOAD_DOMAINS` 里带 `_xy` 的域)——观察时把每个候选的点击坐标连同归一化内容一并写进状态容器的坐标伴随域(`<名单域>_xy`,与名单同长同序)。建了档的(遭遇、银狼策划的候选卡)和固定网格(备战栏、前排/后排、商店牌)——不上报,动作 op 按画面档加槽位换算点击位置。装备栏:固定网格,逐格位置没建档(画面档只有整栏区域和「装备追踪中」标签,整栏位置随标签变)——观察按格号把名义格心写进对局状态 `owned_equip_cells`,动作 op 按槽位号取。**坐标单一真相源**:上报了的只在状态容器(策略侧只输出槽位,动作 op 按槽位取坐标执行);没上报的只在画面档——两条路都禁止从环境对象现算第二份坐标(禁的是画面档已建档的位置另起一套观察坐标;装备栏逐格位置没建档,`owned_equip_cells` 是它唯一的逐格坐标来源,过渡期 `owned_equip_xy` 同一批坐标出自同一次读数、同一个派生入口,不算第二源,坐标消费方改槽位号以后退役)。固定控件(确认钮、刷新钮、商店开关)恒按画面档固定坐标点,不进坐标域;位置随局浮动的目标(晶矿、浮层按钮)记画面坐标。判据的单一来源 = skills/sr-od-dev-currency-war/references/flow/action-op.md §1「候选点击坐标报不报,看画面档有没有建档」。
- **实例载体纪律(决策输入与机械执行载体分立,全域行为规范)**:凡用于**决策**的输入(候选内容)与**门槛判定**(候选非空与否)一律取 **obs 载体**(观察 node 挂实例属性的 `self._obs.<字段>`)或**状态容器槽**(`*_opts`/payload 槽零参读);画面 op 实例上的其他载体只准存**机械执行细节**(点击点/文本识别标志等「往哪点」),**禁承载决策输入、禁作决策门槛**。依据 = 全族决策面 op 既成约定(遭遇/投资环境/投资策略/银狼/专家邀请等决策面 op 的决策动作 node 一致消费 obs 载体;契约权威版本 = [../flow/README.md](../flow/README.md) §2.2 pick 族「状态容器槽零参读」);教训 = 补给节点曾把决策门槛挂实机专用执行载体(唯一写点在实机读链,sim 观察改道不回填)→ sim 局策略器结构性不可达、动作恒走盲点兜底无声消耗节点,已根修(输入与门槛统一 `self._obs.options`;执行载体 = 同文件的 `_refresh_point`,只被刷新分支的机械执行消费;点卡坐标经观察上报进状态容器 `supply_opts_xy`,动作 op 按 `slot` 自取)。新增决策面 op 禁再挂实例执行载体作门槛。
- **决策控制分层铁律(用户裁定 2026-09-21;规范单一源 = [../flow/README.md](../flow/README.md) §1)**:凡用于**控制决策行为**的闸门与判断(政策闸/动作发出闸/花金与消费限制/动作值域过滤)必须在**策略侧**实现(策略器决策时自限,会话状态存 StrategyState);流程侧——含画面 op 的决策动作 node——**禁止任何形式的决策闸门与政策判断**。决策动作 node 的职责只有两件:调策略器拿动作、把动作交给动作 op 执行。流程侧的合法判断面仅限:防 bug 守卫断言(非控制流)、调用方可纠正的拒绝(动作 op 构造时抛 `ValueError` 带原因,非控制流;口径见 action-op.md §1「校验落点契约」)、失败治理与停机(失败出口非决策)。出现「需要判断该不该放某个动作过」= 分层错误,修法 = 迁策略侧。
- **画面 op 不支持局外单独调用(用户裁定 2026-09-22)**:画面 op 是对局上下文内的组件,不支持脱离对局(`cw_match` 缺席)单独调用调试,此类支持代码不做。不设单跑防御分支;无 match 场景属未支持用法,由上下文缺失自然失败(用户裁决 2026-09-22 全族删门),不设任何兜底决策路径——流程侧兜底决策同时受决策控制分层铁律(本节前条)禁止。
- **循环无上限规范(用户裁定)**:框架不负责多轮循环的上限限制——决策动作 node 的循环与外循环轮次推进均不设迭代数上限(无防御帽、无兜底计数,健康循环永不因计数被截断);不收敛/死循环 = **策略实现 bug**,响亮暴露(挂起可观测),修策略根因。失败类出口(异常 fail、外循环 fail 熔断、未知画面兜底)不属于迭代上限。循环兜底不变量 = 1.4 恒可用终结。
- **出口三语义**:决策动作 node 的循环只有三种出口——①**终结动作**(1.4,执行即本访问结束返回主循环;投资两屏/补给/遭遇/策划/装备的选卡确认链按此语义:发出即终结);②**落地复查成功**(动作已生效,补记录后结束本次访问;仅限未迁移屏);③**异常 fail**(策略异常/执行异常,错误传播交外循环,非防御上限;投资两屏/遭遇/补给的空候选/决策无有效输出也走此出口——不发出无依据的动作;遭遇/补给空候选 = 不点击直接结束本次访问、返回主循环重新识别画面,禁盲选派发)。备战域另有合法结束本次访问通道:策略器返回 `CwActionObsParam(scope='outer_loop')`(本帧无动作,返回主循环重新观察;原 HoldFrame 并入,`kernel/cw_vocab.py::CwActionObsParam`)= round_success 返回主循环,不折算战替身;策略发出 `CwActionObsParam(scope='in_place')` 环内重观察见事件 overlay = `CwObsOverlayBail`(动作 op 抛出,决策循环捕获)返回主循环重新分发(画面路由归外循环,环内不消化)。
- **落地复查放在决策动作 node 顶部(仅限未迁移屏)**:「确认已发 → 下一轮标志不在 = 已生效」是动作生效判定,属循环出口判定,不回观察 node。chosen_* 类落地记录在此刻写(见 §2 动作事实边界;星徽秘典等 = 落地复查点维持,投资两屏已改动作执行时经获得链记,遭遇已改动作侧发出即写,补给的确认即写由画面 op 选卡分支承载)。
- **显式读屏只在观察 node**:决策动作 node 迭代用 node runner 进 node 时给的 `last_screenshot`(`round_wait` 每轮新帧)。除观察 node 外,画面 op 内不调 `screenshot()`。**已登记例外**:①**(动作通道)**策略显式发出 `CwActionObsParam(scope='in_place')`(环内重观察)= 经注册表派发 `CwActionObsOp` → 宿主画面 op `reobserve_in_visit`(在用 = `CwScreenPrep`)重跑 heavy 观察链——漏斗直写状态容器即「重新观察上报」,决策环原地续跑(通道细则 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §5);②**(终结分支保留证据读)**——例外已撤销:唯一在用成员(投资环境刷新终结分支的刷后帧机械重读)已随缺陷台账废弃拆除(其读数唯一去向 = 缺陷台账保留证据行,机制废弃后无出口;刷新生效性归重入观察对账),本例外现役零成员,登记位保留防类推复用。③**(分派出战前认画面形态)**:备战执行器分派出战前,用宿主画面 op 当轮的截图认一次当前是哪个备战家族画面(`prep_actions.PrepActionExecutor._claim_start_battle_form`,不新截图)——备战、补给已选过的「补给锁定」照常分派,「免战」带跳过子态分派,「茶歇预告」不分派并写受阻回执,其余形态守卫断言零点击;形态清单 = `CwOperation.prep_claim_extra_screens`,与主循环认领备战用的同一份。新增读屏点必须先登记本条再写入代码;除上述登记的例外,其余路径不读屏。
- **外循环形态不变**:画面识别分发、轮次推进、停机/遥测钩子([skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md))不随本规范改动。

### 1.2 动作 op 契约与动作粒度

- **动作 op 形态** = `CwActionXxxOp`(框架 `SrOperation` 子类,构造 = `(ctx, param)`,`env` 可选、只有宿主要传执行环境时才传):机械执行后直调自己的上报函数(`kernel/cw_action_report/report_action_<snake>_param`),逻辑态由上报函数族独占写入,动作 op 自身不记账;随后自己写回执(契约 = skills/sr-od-dev-currency-war/references/flow/action-op.md §3)。**上报 = 点完即写完整结果**(用户裁定 2026-09-21,契约单一源 = skills/sr-od-dev-currency-war/references/flow/action-op.md §1「点完即写」:执行即按成功处理,分步上报/落地证据等待禁;有字段写操作的全部 pick 屏(投资两屏/补给/遭遇/策划/装备)已按此形态即时上报,先发出后落地证据的两步写法与证据标志已全域清除)。执行异常上抛。**验证不是生命周期段**:动作 op 只管机械执行,禁做任何验证、禁设「验证失败→重试/恢复」编排;动作未生效(观察正确而下一帧对账失配)的处置 = 修动作执行链本身的可靠性(点击链坐标/时序/确认序列),禁止以验证+重试结构兜底。**观察识别不是动作 op 的职责**(规范单一源 = skills/sr-od-dev-currency-war/references/flow/action-op.md §1「零读屏」):动作 op 无论执行前后均不做观察识别——不保留证据读、不验证读、不读数落账;截图找点击目标(`round_by_find_and_click_area`、`screenshot()` 加 `find_area` / `round_by_find_area`)也算识别,同样禁止——点击坐标只取画面档固定坐标、参数坐标或状态容器坐标;画面状态的读取一律归观察域,真值归下一帧观察。节点推进上报(结算/补给确认与茶歇奖励「开启」的 `report_node_advance` 调用)同样**点击即上报**——不探下一画面 id_mark、不等转移证据、不设证据 miss 分支(用户裁定 2026-09-21,原「转移证据上报时点门例外」随证据机制整体停用;推进落账的唯一门 = kernel 观察态门)。
- **overlay 登记消费(选卡动作族)**:走登记的选卡上报(pick_planner/pick_star_tome/pick_box_card/pick_expert_invite)在函数体内消费同 kind 的状态容器登记(`kernel/cw_overlay_register.py::consume_screen_change`,sim/实机同一行代码)——选卡动作落地即弹窗处理完毕,消费归上报不归执行器。开件三动作(open_box/open_bookcard/open_tome)上报内**直登**(kind = box_card/expert_invite/star_tome,成功分支才登记)。判据登记(planner/阿哈)归 kernel 值回调(`kernel/cw_faction_callbacks.py`,deployed 逻辑写尾)与相关上报,**不经动作 op**。宿主画面 op(备战/商店)在每动作执行后检查状态容器登记非空 → 确定性提前返回主循环(取代等重观察发现弹窗);外循环身份解析对登记条目两段式优先(pending 首中),识别回备战底屏兜底清空(生命周期权威版本 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2)。
- **动作后果声明喂入(转移动作;全集与声明终值 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §4)**:转移类上报函数在 `applied=True` 出口构造后果声明 `WorldDecl`(`kernel/cw_world_decl.py`,两维 = `next_screen` 下一画面档名 + `trigger` 推进分派类别;载体 = `LogicOutcome.world_decl`,拒绝/未发出出口 = None),动作 op 在自上报出口紧跟一行 `cw_sim_ports.declare_world(outcome.world_decl)` 喂入(多支上报 = 每支出口各自紧跟一行),round 结果 `data` 携带最后一份声明;非转移动作无喂入行。声明对实机 = **数据面**:随 op 的内部结果 `data` 走、不落 journal,禁作判效断言;经 MCP `run_operation` 透出时的整形口径见 action-op.md §4「实机面的消费原则」;实机端口未装 = no-op,喂入行与机械执行同判零分支。喂入在动作 op 内(上报出口 `LogicOutcome` 在手即喂),画面 op 派发点不转递、结束本次访问判断不消费声明——结束本次访问语义仍由注册表 `terminal` 单独承载(refresh 族「访问终结但画面档不变」与局终「必须结束本次访问但无下一画面」为此边界两识别标志)。sim 面 = 声明即驱动(`trigger` 分派 + `next_screen` 等值对账,契约权威版本 = [../sim/sim-design.md](../sim/sim-design.md) §6.3)。
- **动作粒度**:买一张 = 一个 op、卖一张 = 一个 op、买经验一击 = 一个 op(单击 +4XP;升级 = XP 过门槛表结果,非动作)、刷新 = 一个 op。**满栏例外**:板凳满时点合成槽位,游戏机制自动多买至 3 的倍数张(每张原价)——一击多张 = 一个动作 op,逻辑态直写按实际张数计。复合宏动作(整档替换)已全链停用。
- **每个动作 op 单独一个文件(用户裁定 2026-09-22)**:动作 op 一 op 一文件,禁多个动作 op 同居一个文件——与上报侧 `kernel/cw_action_report/<action>.py` 每动作一文件对称(§2.1);禁新增同类同居。

### 1.3 守卫断言与对账边界

- 执行侧出口怎么分、调用的人怎么应对,单一源 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §1 校验落点契约;本节只登记在用守卫。在用守卫 = `operations/cw_op/cw_shop_action_ops.py::guard_proposal_vs_expected`(提案对象在期望态存在且未被消费——防策略器算术 bug,恒炸)。守卫登记(逐屏条目,新增屏随其批补录):
  - 星徽秘典:`operations/cw_screen/cw_screen_bookcard.py::CwScreenBookcard.act` 决策出口——守卫①:候选空 = 具名 round_fail,不发出无依据的动作(§1.1 出口③);守卫②:decide_star_tome 返回动作类型清单外的值/None = 具名 round_fail,不发出无依据的动作(§1.1 出口③);守卫③:pick.idx 越界 = 守卫断言 AssertionError(本节)。
  - 专家邀请函:`operations/cw_screen/cw_screen_expert_invite.py::CwScreenExpertInvite.act` 决策出口——守卫①:decide_expert_invite 返回动作类型清单外的值/None = 具名 round_fail,不发出无依据的动作(§1.1 出口③);守卫②:pick.idx 域外 = 守卫断言 AssertionError(本节;动作类型值域 0..3 ∨ -1,-1 = 现金为王放行,域外负值禁并入现金分支)。
  - 策划事件(银狼升星):`operations/cw_screen/cw_screen_yinlang.py::CwScreenYinLang.act` 决策出口——守卫①:候选空 = 具名 round_fail,不发出无依据的动作(§1.1 出口③);守卫②:decide_planner 返回动作类型清单外的值/None = 具名 round_fail,不发出无依据的动作(§1.1 出口③);守卫③:pick.idx 越界 = 守卫断言 AssertionError 禁钳位(本节;卡位取点与决策日志行同索引,拦在取点前)。
  - 遭遇节点二选一:`operations/cw_screen/cw_screen_encounter.py::CwScreenEncounter.act` 决策出口——守卫①:decide_encounter 返回动作类型清单外的值/None = 具名 round_fail,不发出无依据的动作(§1.1 出口③);守卫②:pick.idx 越界 = 守卫断言 AssertionError(本节)。
  - 补给节点:`operations/cw_screen/cw_screen_supply_node.py::CwScreenSupplyNode.act` 决策出口——守卫①:decide_supply 返回动作类型清单外的值/None = 具名 round_fail,不发出无依据的动作(§1.1 出口③,消息含策略器原值 repr 留证);守卫②:pick.idx 越界 = 守卫断言 AssertionError 禁钳位(本节;越界放行会确认错卡不可逆,拦在派发前)。空候选(门槛 = obs 载体 `options` 非空)不属守卫 = 零点击 round_success 终结交回的合法出口(§1.1 出口③禁盲选派发)。
守卫不读屏。op 框架既有的重试/等待语义属 execute 执行实现层,不算第二道合法性门。
- **对账唯一发生点 = 观察边界(硬规则)**:对账(推算状态 vs 下一帧实读逐项比对,对不上 = 有 bug)唯一合法时点 = **观察数据经 report 进入 game state 的观察边界**(画面 op 观察 node / 动作自上报后的下一观察帧),由 game state 执行比对与仲裁(`kernel/cw_reconcile.py`;锚定机制属 game state 层内部实现);**其余任何状态/op 层不做双态比对,也不做店内原地重建**——动作级「发出即登记 + 下一帧对账」不属于双态比对(归观察侧闭环)。**摄入逻辑住屏文件**:该画面观察进状态容器的全部逻辑(写点/屏级门/派生/对账特判)住 kernel 屏文件(§2),op 层只组装 obs 并调用 report;依赖读帧的观察审计链(如备战羁绊显示核对)不迁 kernel,保留在画面 op 观察 node(§2 适用范围边界)。

### 1.4 终结动作集与期望态生命周期

- **终结动作是一等动作**(策略器主动选择,不是循环逃生口);执行即画面 op 结束、返回主循环。**恒可用终结不变量**:每个决策画面的动作空间至少含一个恒可用终结动作(商店 = 关店、备战 = 开战、单选族 = 确认、等待/切换类 = 推进)。终结判定现值 = 注册表 op 类 `terminal`/`terminal_wait` 属性,消费点经 `action_op_class_for` 读取(禁消费点私表);终结集总表 = [README.md](README.md) §6。
- **刷新 = 终结(全刷新链统一规范,用户裁定 2026-09-21)**:一切「刷新/重掷」类动作(商店 `RefreshShop`;事件屏三刷新建议动作——遭遇/补给/投资两屏)= 终结动作:执行 = 点钮 + 固定动画等待 → 本访问结束返回主循环 → 重进 = 入口重建,新牌面/新选项由入口观察现读。理由 = 刷新是唯一引入新事实的动作,牌面/选项 = 决策输入,决策输入必须经入口观察重建(观察即真值)——**禁访问内重读新选项、禁观察上报二次覆盖写、禁重调决策**(§1.1 读屏点纪律的刷新链具体化)。违反处 = 登记的待修问题,逐批改掉,禁新增(遭遇/补给链已修复,在用全链合规)。
- **刷新闸 = 剩余语义观察真值(全域,用户裁定 2026-09-21)**:「可否再刷」判定一律消费屏显「剩余次数：N」观察读数——观察 report 摄入 `*_refresh_left` 剩余语义字段(读缺跳写,None = 未观察;字段先例 = `env_refresh_left`/`strategy_refresh_left`(cw_game_state 字段注释);**禁「已用计数」推算**(原 `encounter_refresh_used`/`supply_refresh_used` 两已用字段已随剩余语义化停用,全链现为剩余语义观察写端)。**商店域接入(非例外)**:免费刷新次数 = `gs.free_refresh_left`(Field,剩余语义;观察锚定 = 入口观察漏斗 shop-open 段刷新钮三态,免费态识别标志次数/付费域识别标志 0/判不出跳写)。**商店刷新与事件画面不同**:次数本身不设「余量尽」闸;但读到与否决定按免费还是付费判定,付费帧走金币闸(见 action-op.md §5 RefreshShop 行);免费次数字段有三个写入来源(观察读取、刷新后扣减、发放时登记),不一致时触发既有的字段失配告警。
- **期望态生命周期**:入口观察(重建,即对账)→ 逐动作逻辑态直写(经动作自上报函数族,不读屏)→ 终结(失效,返回主循环下次重建)。逐动作转移函数的写入分支规格 = 各动作上报函数 docstring(kernel/cw_action_report/,动作类型清单逐动作有逻辑态分支;清单外的动作类型 = AssertionError 响亮暴露)。
- **字段未观察态**:席位主域(bench/deployed)的「未观察」态由锚定标志 `tracked_account_observed` 承载(三态语义:None 缺省可信/False 失效获得时点未落定,值不可消费/True 已锚定)——无任何观察锚定,与「已观察下的空」类型可分。进入 = 显式失效事件;退出 = 入口观察对账的屏幕真值写回。观察 vs 逻辑对账(含升星确认比较基线 = 主域席位视图现读,无平行第二账)唯一发生点 = §1.3 观察边界。策略消费口唯一 = game state。策略默认实现 = 商店开遇未观察 → 返回关店 → 外循环重判落回备战 → 入口观察锚定后再进店;未观察跳过的访问留遥测分键,连续循环 = 锚定失败显式失败出口,禁静默重试。
- **读屏点**:显式读屏只在画面 op 的观察 node;终结结束后外循环重分发,下一次访问的观察 node 即下一次读屏。

### 1.5 形态判据

- 画面 op 按观察/决策/上报三面的有无分型(全形态/多屏管线/节点循环/推进型空决策/画面框 op/驻留状态机/重型屏),判据与分类总表(含 §3.1 不入型屏)= §3。

## §2 上报接口(kernel/cw_screen_report/)

### 2.1 包形态

- **每画面一文件**:obs 类与该画面上报函数同居(`kernel/cw_screen_report/<画面snake>.py`);与动作侧 `kernel/cw_action_report/<action>.py` 每动作一文件对称。文件名 = 画面 snake;`__init__.py` 不暴露模块(项目惯例),消费方按画面文件名直接 import。
- **命名机械规约**:obs 类 = `CwScreenXxxObs`(商店框 op = `CwOpXxxObs`);上报函数 = `report_screen_<snake>_obs`(obs 类去前缀 `CwScreen` 去后缀 `Obs` 转 snake)。与动作上报函数族同约定:**一个「上报」概念一个形状**,动作/画面观察两族互不混用,都禁按类型聚合的分派转移函数。完备测试遍历包内 obs 类,断言 report 函数在场/不在场分侧(推进型不在场)。
- **节点推进上报族例外(触发矩阵外)**:节点推进上报走 kernel `report_node_advance`(trigger 封闭集单一源 = 内核 `NODE_ADVANCE_TRIGGERS`),不设 `report_action_*`/`report_screen_*` 形态——推进是节点域状态容器语义(经推进生效原语 `advance_node_effective`),不是单动作逻辑态或单画面观察。形态归属:`settle_confirm` 宿主 = `CwOpSettleConfirm`(画面框 op 形态——非动作注册表面、无 CwAction param;一次运行只点一下画面档「按钮-继续挑战」中心,宿主 `CwScreenBattleWait` 每轮认出结算帧后委托);`pick_supply` 宿主 = 补给选卡确认(动作参数 `CwActionPickSupplyParam`,上报点 `cw_action_report/pick_supply.py` 三个落账出口);`supply_finish` 宿主 = 出战动作(动作参数 `CwActionStartBattleParam`,上报点 `cw_action_report/start_battle.py` 补给节点分支);`tea_break_finish` 宿主 = 茶歇奖励页「开启」,两个上报点共用(屏 op `CwScreenTeaBreakReward` 决策动作 node——点击发出过至少一次后上报,宿主类名带进 sig;画面框 op `CwOpenTeaBreakReward`——不传 sig,用缺省来源名);锚定写端 = `CwScreenPrep`/`CwScreenSupplyNode` 观察 node(→ `observe_node_anchor`)。
- **obs 类**:该画面一次观察的类型化载荷,字段 = 该屏读到的结构化结果 + 稳定帧引用(`screen: Any`,实机识别域载体)。纯数据:只可 import kernel 既有类型 + `cv2.typing.MatLike`。
- **sig 逐位沿原值**:上报函数的 `ChannelSig`(family/actor/evidence)沿用该画面原写点原值(如 actor='CwScreenEncounter');journal 写行语义与迁出前连续。sig 缺省 = 函数体内按原值构造;对 obs 字段缺失的防御口径与原写点一致(读缺 = 跳过写,不加强不减弱)。

### 2.2 适用范围边界

- **屏文件 = 该画面观察进状态容器的全部逻辑的家**:①写点(类型化 obs 载荷 → 状态容器字段,含屏级幂等门/懒写/恒覆写等写法);②该屏更新逻辑(写点之上的派生/优先级);③该屏对账特判(只在类型化 obs 载荷上运算的观察 vs 逻辑态比对)。**判断线(按角色分流):类型化 obs 载荷的生产半(识别 + 标准化转换,含跨帧读数稳定化、读数有效性门)住观察侧(画面 op 观察 node 或 obs/ 工具箱);落状态容器半(写点/屏级写门/写点之上的派生/观察 vs 逻辑对账特判)进 kernel 屏文件,恒只在类型化载荷上运算**——识别机制不出观察域,kernel 不碰像素的纪律不破;kernel→obs 直依被分包矩阵禁止,观察侧纯函数以「函数体搬进」kernel 屏文件的方式落地,不是 import。
- **漏斗边界**:`obs/cw_observation.py::read_game_state` 漏斗内部的字段写操作端 = 既有观察边界,不经 report 接口、不重复承接(备战/买牌的整包观察直写状态容器,report 相应保持占位或不设摄入面)。
- **动作事实边界(硬规则)**:chosen_*(选择落地记录)与 per-visit 位由画面 op 自身处理——其值在「确认已生效」落地复查后才可信,记账随判定点走(落地复查点/选择点),不进 report。**例外(均为显式用户裁定迁移)**:①**投资域收窄条款(用户裁定 2026-09-21,投资两屏迁移时扩为双屏)**:投资环境/投资策略两屏的选择事实(active_env/active_strategies)经**动作落地获得链**记(动作 op 点完确认立即上报 → `kernel/cw_gain_chain.py::gain_invest_env`/`gain_invest_strategy` 写选择事实 + 赠卡入席/溢出落位/效果账本登记,权威版本 = kernel/cw_gain_chain.py(链式规范住模块与函数 docstring));②**遭遇条目(事件屏刷新链统一迭代)**:`chosen_encounter` 写端 = 动作侧发出即写(`kernel/cw_action_report/pick_encounter.py`,值组装 = 状态容器 payload 槽;兑现后清 = 单次消费);③**补给即写**(确认即写,由画面 op 选卡分支承载,时点前置;确认窗同窗并写未选集快照 `unchosen_supply` = 终屏列 − 选定列〔按列身份消账,机械执行态限定写,sim 局不种〕,消费即清双消费端 = 打捞人才库族检查函数 `check_strategy_supply_salvage`〔R-entry,下一补给进入时点〕+ 全都要族选卡时点检查 `check_strategy_take_all_supply`〔R-choice,挂补给选定上报 `report_action_pick_supply_param` 三 applied 出口前,先到即清〕)。其余 chosen_*(星徽秘典等)维持由画面 op 自身处理(迁移归后续批次)。
- **刷新计数不在画面 op 层**:节点屏刷新计数全域 = 剩余语义观察写端——投资两屏 = `strategy_refresh_left`/`env_refresh_left`、补给 = `supply_refresh_left`、遭遇 = `encounter_refresh_left`(**均在各屏观察 report 内摄入,读缺跳写**,用户裁定 2026-09-21:game state 记录画面可观察的剩余次数);原「已用」计数(`*_refresh_used`)与遭遇 per-visit 位已停用。画面 op 决策环不识别计数、不写计数。

## §3 形态分型(全部画面 op)

画面 op 全集 = `operations/cw_screen/` 下画面 op 类 + 画面框类(`operations/cw_op/` 下 `CwOpSettleConfirm` 与 `CwOpenTeaBreakReward`;开店、关店是动作 op `CwActionOpenShopOp` / `CwActionCloseShopOp`,不是画面 op)。分七型,不入型的 4 屏单列 §3.1:

复盘认知同步义务识别标志(journal-review-renderer 迭代裁定,2026-10-16):**新增/停用画面 op 须同步渲染器 `skills/sr-od-dev-currency-war/scripts/replay_to_md.py` 画面注册表**。判定口径 = actor 带 `CwScreen` 前缀且未入 `ACTOR_REGISTRY` → 复盘报告暴露「未注册写入者」缺口尾注(响亮暴露,防静默);豁免 = 快照章形态 op(CwScreenPrep/CwScreenShop/CwScreenBattleWait,由 `current_screen` 值开章,不经 actor 判定)与已知动作类豁免清单 `_ACTION_ACTOR_EXEMPT`(历史动作命名,如 CwScreenBuyCards)。同步动作:新增画面 op → 补 `ACTOR_REGISTRY`(章名/决策面/0 观察键集)与 `SCREEN_REGISTRY`(快照屏 id);新增 CwScreen 前缀动作类 → 补 `_ACTION_ACTOR_EXEMPT`。

| 型 | 判据 | 屏清单 | report |
|---|---|---|---|
| **全形态** | 观察 node + 决策动作 node + report;决策动作 node 承载完整决策循环(落地复查/分支刷新/确认链)——其中简报/BOSS 简报/位面过渡/等待 1-1/未达上限弹窗/前台无角色提示/简易武装箱/敌人信息浮层八屏为**空决策变体**:决策动作 node = 落地复查 + 固定推进,零策略器问询(与各屏文档「空决策形态」声明同义;归本型仅因两 node + report 齐备;其中等待 1-1 = §1.1 已登记就绪等待变体,观察轮询口径与边界单一源见彼条) | CwScreenEncounter(刷新终结分支 + 选卡发出即终结;遭遇扩围迭代)、CwScreenSupplyNode、CwScreenInvestStrategy、CwScreenInvestEnv、CwScreenBriefing、CwScreenBossBriefing、CwScreenWaitOneOne、CwScreenDeployNotFull、CwScreenNoFrontHint、CwScreenPlaneTransition(链观察)、CwScreenBoxPick、CwScreenArmoryBox、CwScreenChimeraSelect(奇兽花园选择:刷新即终结 ∨ 选卡发出即终结)、CwScreenEnemyInfo(空决策变体;敌人信息浮层关闭,画面名参数化两档 = 货币战争-敌人信息浮层/货币战争-遭遇敌人信息) | 14 屏全设;其中 WaitOneOne/DeployNotFull/NoFrontHint/ArmoryBox/EnemyInfo 在用代码中不写状态容器,接口为统一形态占位;BossBriefing 为真实写面(BOSS 类型直定;写语义单一源 = `kernel/cw_screen_report/boss_briefing.py`) |
| **节点循环** | overlay 单选族:两 node,决策动作 node = 零参决策 + 选卡确认链派发(`CwActionPickXxxOp` 经注册表,机械链在动作 op 内,选卡动作统一迭代);投资两屏/补给/遭遇/策划 = 发出后 `round_success` 终结(即时上报形态,零落地复查),其余屏 `round_wait` 循环推进 | CwScreenYinLang、CwScreenBookcard、CwScreenExpertInvite、CwScreenDreamInterweaveSelect(**多选确认变体**——梦境交织共舞强制弹窗:决策 = `decide_dream_dance` 产 `CwActionSetDancePartnersParam`(0~2 下标),动作 op 一次点满 + 确认即终结;非 `CwActionPickXxxOp` 派发形态,不在 pick 族;强制模态经阶段一身份分发 + overlay 注册表 decision 条目接管)、CwScreenMachinistModuleSelect(机心巧匠改装强制模态:零参决策 `decide_machinist_module` → `CwActionPickModuleOp` 单选确认即走) | 各屏全设(候选写 `*_opts` 槽;原 CwScreenEquipPick 随选择装备屏误判停用删除,2026-09-22;DreamInterweaveSelect 写 `dream_dance_opts/_selected_idx/_ready` 三槽) |
| **推进型空决策** | 无选择面无状态容器域:观察 node = 门判定;决策动作 node = 单步推进 + 落地复查;**无 report 接口** | CwScreenNextButton、CwScreenPlaneDetail、CwScreenEmblemDetailPopup、CwScreenInterruptDialog、CwScreenRefreshOddsPopup、CwScreenRoleDetailOverlay、`cw_screen_shop_card_detail.py::CwScreenShopCardDetailPopup`、CwScreenPrepLockedReturn、CwScreenAhaEquipPick、CwScreenTeaBreakReward(茶歇奖励:点「开启」= 节点完成触发器,obs 构造即弃零保留)、CwScreenPioneerShopClose、CwScreenBlackMarketClose(后两个 = 压在备战上的商店面板收回,单 node 带点击封顶,见 [prep_panel_close.md](prep_panel_close.md)) | 无(obs 类只记入口裁决;完备测试断言函数不在场;茶歇奖励的节点推进上报走 `report_node_advance`,不经 report 接口) |
| **画面框 op**(用户裁定 2026-09-22 入表) | 不入常规分发(无 CwAction param,不经动作注册表与画面分发漏斗)、随宿主流程构造直驱(生产路径 = 宿主画面 op 委托 `execute()`);形态各自已登记 | CwOpSettleConfirm(单 node、不驻留:一次运行只点一下画面档「按钮-继续挑战」中心;宿主 = `CwScreenBattleWait` 每轮认出结算帧后委托,停留计数与长按兜底归宿主;agent 手动局先认出结算画面后也可直接调它;推进上报 = `report_node_advance(trigger='settle_confirm')`,节点推进上报族例外 = §2.1)、CwOpenTeaBreakReward(单 node、不驻留:一次运行只点一下画面档「按钮-开启」中心;无宿主,agent 手动局先认出茶歇奖励画面后直接调它;推进上报 = `report_node_advance(trigger='tea_break_finish')`,节点推进上报族例外 = §2.1) | 无(两者推进上报走 `report_node_advance`,不经 report 接口) |
| **驻留状态机**(用户裁定豁免两 node) | 内部 while 处理结算帧、逐轮分类;出口判定(大厅终局识别标志/完成白名单)与分支链的轮次耦合拆进两 node 会切开 | CwScreenBattleWait(单 node `wait()`;内部结算链 `_write_settlement_observation`/`apply_settlement_cover`/SettlementState 零改动) | report 占位(结算覆盖写端在结算域,非画面观察记账) |
| **多屏管线**(用户裁定豁免两 node) | 单屏识别体的逐位面子步 = 显式 `node_from` 边图(识别/点开子步各自独立 node 与重试预算,逐子步验收);拆进两 node 会把子步序列塞回单 node 内部循环(退回不可逐屏验收的巨型节点);开/关转场(进屏/出屏)归编排 op,本形态不设决策动作 node | CwScreenPlaneIntel(6 node:识别位面 1 → 点开位面 2 → 识别位面 2 → 点开位面 3 → 识别位面 3 → 上报;识别失败 = node 重试,耗尽 = op fail 响亮暴露;编排 = [plane_intel.md](plane_intel.md)) | report 设(`report_screen_plane_intel_obs`:`plane_bosses`/`enemy_affixes` 写门——已有真值不覆写/词缀幂等) |
| **重型屏** | 观察 = 既有漏斗 + op 层散落写点并入;决策动作 = 无帽循环 | CwScreenPrep(观察 node = 环装配 + heavy 观察 + 接管补采委派(编排单一源 = `CwEntryPlaneIntel`,委派结果透传)+ 纯观察审计保留;决策动作 node = 单动作决策 `while True` 循环,无防御上限;可选域经 report 落状态容器)、CwScreenShop(观察 node = 兜底建核(独立单跑)+ 点击点位/升级钮/刷新钮 area 锚定 + 入口段 `_shop_entry_read` 含未识别卡停机闸 + 段首簿记(段序号/帧代次 full/预算披露/状态行/决策帧);决策动作 node = 单动作 round_wait 循环(状态容器零参决策 → 守卫 → 注册表派发 execute,含 CloseShop 真点击)→ 终结读注册表结束本次访问,循环内零读屏) | prep = 可选域(链域)report;shop = report 占位(字段写操作端在漏斗) |

### §3.1 不入型的画面 op

4 屏不入上表七型:`CwScreenAuraSelect`(主角光环选择)、`CwScreenAuraReplaceConfirm`(主角光环替换确认)、`CwScreenTeaBreak`(幕后茶歇)、`CwScreenAdventureDialog`(茶歇对话)。不入型原因 = 上表各型的基判据都对不上:决策面不是策略器零参决策(主角光环 = op 内固定规则 v1;茶歇/茶歇对话 = op 内固定规则 `pick_option_idx` 零参读状态容器产 idx;替换确认 = 决策由构造参数 confirm/cancel 传入),node 结构也不是「观察 + 决策动作」两 node(主角光环 = 观察/动作/判效三 node;替换确认 = 点按钮/收尾回滚两 node;茶歇 = 观察/首页交互/分支选卡三 node 态路由;茶歇对话 = 观察/对话推进/分诊/两段式四 node 边图)。四屏的 node 结构按现行「1 + N + 策略器(按需)」规范属常规形态,规范单一源 = skills/sr-od-dev-currency-war/references/flow/screen-op.md §1。report 面:aura_select/tea_break/adventure_dialog 三屏 report 设(`kernel/cw_screen_report/` 候选与坐标伴随域真实写面);替换确认无 report 接口(取消分支改写状态容器走 `kernel/cw_action_report/pick_aura.py::rollback_pick_aura`)。

部署 = 备战决策环动作(路径速查 = [deploy.md](deploy.md)),部署判定单一源驻 `kernel/cw_deploy_logic.py`。开店 = 动作 op `CwActionOpenShopOp`(`CwScreenPrep._open_shop_phase` 直接构造 `.run()`、读它的结果;sim 机械 IO 关闭下不点,向端口报一次点击源 `click_answer`,状态副本(GameState)照常推进),幂等判定归流程层(见 [shop.md](shop.md) §2);关店 = 动作 op `CwActionCloseShopOp`(见 [shop.md](shop.md) §4)。合计 = `operations/cw_screen/` 全部画面 op 类 + 画面框类(入型 + 不入型 4 = §3.1)。

注(选卡动作统一迭代 + 投资两屏拆类):单选族 13 屏的选卡动作全集并入为 13 个 pick 动作 op 行(投资两屏拆类后 = `CwActionPickInvestStrategyParam`/`CwActionPickInvestEnvParam` 两行同指 `CwActionPickInvestOp`,全节点循环/全形态单选屏经注册表派发),op 内 = 选中 → 确认(或点卡即选)→ 自上报(**有字段写操作的投资两屏/补给/遭遇/策划/装备 = 点完即写完整结果**,两步写法/证据标志全域清零;其余屏 = 不写游戏状态的占位上报,例外 = 星徽秘典/武装箱两屏选卡上报前置清槽步——消费登记槽 logic 清,溢出告警在场实机口径不写让实读承接;专家邀请函屏仍为占位上报——书册卡点开即离席,不同态件);刷新链由画面 op 内置动作执行,全域终结语义(§1.4)。

## §4 适用范围边界(本层不承载的机制)

- **画面 op 基类/端口/段迹/登记注册表/决策帧假环境分支不存在**:画面 op 只有"观察 node + 决策动作 node"两个节点,没有其他生命周期结构;下列旧机制已整体删除、不得复活(详 git 历史):五段生命周期基类、观察/动作适配器端口与装配点分流、生命周期段迹、on_outcome 落地登记注册表、决策帧观察证据注入分支。观察/决策两段职责由两 node 直接承载(§1),观察进状态容器由 report 接口承载(§2)。
- **刷新计数记账不在画面 op 层;闸口径全域 = 剩余语义观察写端**(规范单一源 = §1.4「刷新闸 = 剩余语义观察真值」):`*_refresh_left` 由各屏观察 report 摄入(读缺跳写,None = 未观察),画面 op 只保留 obs 刷新读数与读端闸,不写计数、不做已用推算。**商店域接入**:`free_refresh_left` 三写端同格(观察锚定 = 漏斗 shop-open 段/动作扣减 = 刷新上报函数/发放登记 = 两效果桥;None = 未观察保守按付费——付费帧走金币闸,细节 = §1.4 商店域接入行);付费/全量刷新计数留效果账本累计。原已用计数遗留(`encounter_refresh_used`/`supply_refresh_used`)已随剩余语义化停用,全链合规。
- **观察审计链保留在画面 op**:依赖读帧的观察审计住画面 op——备战羁绊显示对账住观察 node,投资环境刷新零效果保留证据住决策动作 node 刷新终结分支(其读屏 = §1.1 已登记例外②);均消费 obs/ 工具箱识别产物,不迁 kernel、不进 report。
- **策略判据面不在本层**:买/卖/升/刷数学归策略器(策略文档区);画面 op 只做状态容器零参读 + 动作编排放大。

## §5 观察解析工具箱(obs/)

一屏一解析器;识别机制不出观察域(§2 适用范围边界),解析器只回答「读到什么/可不可信」。清单(符号 = `obs/<模块>::符号`):

| 模块 | 管什么 |
|---|---|
| `cw_observation.py` | 备战屏观测主漏斗:`read_game_state` 状态容器直写 + 轻量回执(观察流/PHASE_FIELD_SPEC 逐字段门) |
| `cw_observe_full.py` | heavy 全面识别组装层 `read_prep_frame`(备战入口单次;只被 `observe_prep_screen` 调,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是 `observe_prep_screen`;装备域三路) |
| `cw_identity_obs.py` | 备战屏视觉身份观测(SIFT,非 OCR;bench/deployed 槽位身份) |
| `currency_war_char_id.py` | 角色识别 SIFT 模板匹配(生产用立绘模板库) |
| `currency_war_cv.py` | 备战阶段传统 CV 检测工具 |
| `cw_back_layout.py` | 后排槽位布局(公式「6 + (团队规模上限 − 等级)+ 召唤物占格」+ CV 实测双通道对账;召唤物占格 = 丹恒·饮月在场时后排多一格,腾荒占格但不进团队规模数字;角色信号〔前排认出饮月〕与画面信号〔`cv_plus_one`〕有任一个就加) |
| `cw_equipment.py` | 装备视觉识别(手维护) |
| `cw_node_obs.py` | 节点选项观测(遭遇/补给/伙伴 → 类型化 Option) |
| `cw_node_reader.py` | 备战顶部节点行识别(纯 CV,图标模板由调用方传入;`read_node_sequence` 包装接入) |
| `cw_briefing_obs.py` | 简报屏读法:认一遍 `read_briefing_frame`(敌人词缀 + 位面首领 + 敌人难度 + 奇遇伙伴名;只被 `observe_briefing_screen` 调,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是它) |
| `cw_invest_env_obs.py` | 投资环境屏读法:认一遍 `read_invest_env_frame`(三张环境卡的名字 + 整组刷新剩余次数;只被 `observe_invest_env_screen` 调,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是它) |
| `cw_invest_strategy_obs.py` | 投资策略屏读法:认一遍 `read_invest_strategy_frame`(三张策略卡的名字 + 逐卡刷新剩余次数;分组形态认两个组标题定排法,卡归组、刷新次数配给组;只被 `observe_invest_strategy_screen` 调,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是它) |
| `cw_settlement_obs.py` | 结算画面的读法:认一遍 `read_settlement_frame`(战后生命值、胜负、连胜连败、挑战进度、头部位面轮次与节点类型、等级经验、伤害遥测) + 各解析纯函数 |
| `cw_trainshop_obs.py` | 开拓商店画面的读法:认一遍 `read_trainshop_frame`(四槽商品 + 开拓力余额 + 帕姆王进度);MCP 的 `analyze_screen` 读整个面板,买商品、全部刷新两个动作 op(`CwActionBuyTrainShopCard`、`CwActionRefreshTrainShop`)只读自己要用的那一小块;读数经画面观察器写进对局状态;首开解锁的机械操作 `CwUnlockTrainShop` 读面板形态(`mode` 和展示卡的坐标) |
| `cw_plane_detail_obs.py` | 位面详情画面的读法:认一遍 `read_plane_detail_frame`(底部节点条每格的类型和坐标、正在看第几个位面、详情条类型名和首领大图标、词缀横条、敌人难度参考值);接管补采的画面 op `CwScreenPlaneIntel` 和 MCP 的 `analyze_screen` 读的都是它 |
| `cw_shop_refresh_obs.py` | 商店刷新钮标价/按钮态现场 OCR |
| `cw_arbitration.py` | 观察层读数多源仲裁统一注册面 |
| `cw_resume_lock.py` | 中断恢复对局(locked-resume)检测纯函数 |
| `cw_anchor.py` | 流程转点观测识别标志机制(ANCHOR_REGISTRY/AnchorSpec/emit_anchor;见 §6) |

**类型化载荷出料**:`kernel/cw_screen_report/` 包 = 各画面 obs 类 + `report_screen_<snake>_obs` 上报函数同居处(§2;每画面一文件,与动作侧 `kernel/cw_action_report/` 对称)——obs/ 解析器产读数,kernel 屏文件承载「读数 → 状态容器」的落写语义。

## §6 流程转点观测识别标志(机制在库,接入调用待批)

- **识别标志** = 在流程确定性转点上触发的一次结构化观测,三要素 = 确定性触发时点 × 该时点权威事实集 × 落载体登记;是画面/动作上报面族的观测扩员,不是新机制。目的 = 让框架提供更准确的游戏观察数据(事件事实零读屏即确定;事后从散点帧推断是多次实证的缺陷类)。**观测-only 边界**:只做记录面,状态改写/效果施加出栈(payload 预留 effect_ref 槽位恒空,非空 = 红)。
- **触发三型**:landed(动作生效事实,如买牌落地 = 卡名/扣金/合成判定三事实同点唯一可得处)/ emitted(动作发出即登记,如遭遇·策略刷新计数)/ boundary(流程边界:进节点/进位面/结算)。识别标志事件集 = 登记式封闭集(`kernel/cw_anchor.py::ANCHOR_REGISTRY`,在用闭集 8 识别标志;新识别标志先登记再接入调用,集外 = 红);**当前无生产调用点**(惰性纯机制面),动作识别标志接入调用随执行器并入批次、boundary 触发口待裁决,禁实现时静默选型。
- **识别标志行封装**:anchor_id/trigger_type/时点键/payload/scope(口径域:global|plane|unit,防跨批口径混用)/evidence_refs(判定事实型必填)/produced_by。载体三面全部复用既有设施:事件行 = ExogenousEvent kind 枚举扩展(schema 修订归一个批次,防逐识别标志散改)、状态识别标志 = GameState 既有写入 API(source 标注 `anchor:<id>`)、计数 = 效果账本既有插入位置。
- **防双源声明**:识别标志是上报接口面的登记清单面,非平行触发机制;与采集钩子(临时采样)适用范围互补禁混同;与停机钩子无交(识别标志永不触碰 run 状态);帧观察 → 识别标志 → 遥测落盘是一条管道的三段,识别标志不产生独立数据域。节点推进权威 = **终结动作上报(`report_node_advance`)+ 观察锚定(`observe_node_anchor`)**(判定语义单一源 = kernel 三原语注释,cw_game_state.py),非统一 state 派生规则;识别标志行禁携带第二份节点序计数。
