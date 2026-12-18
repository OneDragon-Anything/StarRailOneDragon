# 动作 op(action-op)

> 组件 = `operations/cw_op/`(动作 op 群与注册表)+ `kernel/cw_vocab.py`(统一动作类型清单)+ `kernel/cw_action_report/`(上报函数族)。路径根 = `src/sr_od/application/currency_war/`;代码定位一律用 `文件::符号名`。动作 op 可被 MCP agent 直接调用(直调形态见 §1「入口不做画面级判定」与 §5 各行;参数面口径见 SKILL.md §1.4)。

## 目录

- §1 执行规范
- §2 动作类型清单与注册表
- §3 上报函数族与回执契约
- §4 转移动作后果声明与喂入
- §5 动作 op 全量清单
- §6 画面 op × 支持的动作 op

## 1. 执行规范

**机械执行**:动作 op 是机械执行——只负责把一个动作发出去(点击/拖拽)+ 如实上报动作事实。禁止做验证,禁止做重试。任何需要验证或需要重试的地方,一律是 bug。

**禁以偶发结案**:不存在偶发丢失——动作未生效必有确定性根因,禁止以偶发结案;失配告警拦停的每个未生效都必须查到根因(如:装备角色专属约束/前置不满足/时序错误),修法落根因层。

**点完即写**:选择动作执行就一定按成功处理——动作 op 点完就立即上报,按成功把结果写进 game state。没有选到/动作没生效就是代码 bug:显式报错修根因,不在 bug 上做无畏的补丁操作。

**参数直接使用(零防御)**:上款「显式报错修根因」的现役形态 = **参数值直接使用、让 Python 自然抛异常报错**;不为建档缺失设置检查分支出口,禁回退、禁静默兜底。参数检查的落点和三种出口见下文「校验落点契约」(调用方改一下就能过的,构造 op 时抛 `ValueError`;对局状态没就绪,`round_fail` 带原因;其余是守卫断言,含禁负下标)。本条与观察侧「识别不到就是 bug」的停机规则是同一族规范,分别约束动作 op 与观察上报。

**零读屏**:动作 op 无论执行前还是执行后,都不做画面识别——这是规范,不是取舍。动作 op 的全部职责 = 按坐标点击/拖拽 + 固定等待 + 上报动作事实。范围 = `operations/cw_op/` 下的动作 op(含不经注册表的结算确认 `CwOpSettleConfirm`)。

禁止的读屏(一律不许):
- 执行前读屏保留证据;
- 执行后读屏验证或写入记录;
- 一切以「读取画面状态」为目的的截图与识别;
- **截图找点击目标**——用 `round_by_find_and_click_area`,或先 `screenshot()` 再用 `screen_utils.find_area` / `round_by_find_area` 去找按钮、找卡、找槽。找目标这一步本身就是读屏。

登记例外(现役唯一):点晶矿 `CollectOre` 的**收尾重读**——本动作的上报链按登记采样设计会向主域落 bench/gold 随机态(猜测快照),紧随的消费方(买牌席满守卫、发射门空格判定)按它判满会假拒/漏拾(风险窗实害,K-1)。故上报落 `logic_rand_fields()` 含 bench/gold 时,op 出口前强制重读一帧备战画面走既有 heavy 观察链转正(过渡帧/点击晶矿仍在且矿集不稳不读:读前看点击点上的矿集,与上次检查相比稳定、或首查即无矿,才读;矿集有变(含晶矿消失)保守再等一拍;重试预算用尽放行读一次。读不出 = 保随机态 + 回执注记,自愈仍归下一帧读屏)。这不是「动作有没有生效」的事后确认(生效判定仍归观察侧对账),是随机采样链的消费前置转正;新增读屏例外先按本条论证再登记。

点击坐标只有三种来源:
- 画面档里的固定坐标:按钮控件,或按槽位号换算的固定槽位(如备战栏、前排/后排槽位),经 `kernel/cw_obs_core.py::area_center` 取;
- 参数里给的坐标;
- 状态容器(game state)里由观察上报写入的坐标(本节「候选点击坐标报不报,看画面档有没有建档」);点名一个:装备栏(下条第三行)——逐格位置没建档,`owned_equip_cells` 是它逐格坐标的唯一来源。

画面由调用方在调用前认出(下文「入口不做画面级判定」)。画面状态的读取一律归观察域;动作只经上报函数声明事实,真值归下一帧观察。

**入口不做画面级判定,是特意设计**:范围 = `operations/cw_op/` 下的动作 op 类(含不经注册表的结算确认 `CwOpSettleConfirm`)。下面几条说的是点击、拖拽类的动作 op。重观察动作 `Obs` 不点也不拖,入口是重新读屏——它只能经宿主画面 op 调用(不是直调单元),下面关于坐标和点击的话跟它无关。

- 项目规范要求 op 的入口节点先做画面级判定(根目录 `AGENTS.md` §3;通用写 op 的 skill `od-dev-write-operation` 里是同一条要求)。动作 op 不做这一步:入口直接按上面三种来源取坐标动作。
- 项目规范要求:涉及画面切换的操作,点击以后要等画面转移的证据(`AGENTS.md` §3)。动作 op 不等画面转移的证据,也不验证效果(本节「机械执行」「零读屏」);点击或拖拽以后的固定等待照做。
- 项目规范禁止靠逐个 area 试命中来推断现在在哪个画面(`AGENTS.md` §3)。动作 op 不找目标,不存在这种试命中。同一个按钮在不同画面形态下文案不同时(例:出战与免战「跳过」),仍按画面档固定坐标直接点,不截图查按钮上的文字;要区分当前是哪种形态,靠调用方认出的画面或状态容器。
- 在哪个画面由调用方保证。一条龙自动运行时,调用方是正在运行的画面 op;画面 op 由主循环按画面识别的结果派发(`loop.md` §2)。MCP agent 直接调用(下称直调)时,调用方是这个 agent:直调 = 两参构造 `(ctx, param)`、不传执行环境 `env`(重观察动作 `Obs` 除外);agent 调用前先 `analyze_screen` 认出画面,动作 op 要的候选名单与点击坐标由这次读屏写进 game state;调用后用 `get_run_status` 读结果、再读屏对账。
- 调错画面时,动作 op 不会报「画面不对」——它照常按坐标点击或拖拽、照常上报。所以调用方不能靠动作 op 的返回结果知道画面错了。这算调用方的 bug:修调用方,不给动作 op 加判画面。登记例外:聘用书选卡 `CwActionPickHireLetter` 入口按画面档识别标志做画面判定——点选不可逆、点错一张卡无法撤销;见 §5 全量表「唯一登记例外」行,新增同款例外按同一形态登记。
- 前一下点击以后可能弹出、也可能不弹的新弹窗(例:选主角光环点确认后,目标角色已带光环时才弹的「替换确认」),动作 op 不得截图看它出没出。先判「弹窗没出时,点该确认钮的坐标有没有副作用」——有没有副作用,对照无弹窗的画面实测确认:
  - 已确认无副作用:动作 op 可以按该确认钮的固定坐标直接点,要不要补点这一下由调用方决定(现役没有走这一分支的动作 op);
  - 有副作用、或没有实测确认:动作 op 不点它,由调用方先认出弹窗再点(一条龙自动运行 = 主循环认出弹窗后派对应画面 op;MCP agent = 先 `analyze_screen` 认出弹窗再调)。例:选主角光环点确认后、目标角色已有光环时才弹的「替换确认」——选主角光环动作 op `CwActionPickAura` 点完确认就结束,替换确认由独立画面 op `CwScreenAuraReplaceConfirm` 处理;
  - 确认钮本来就在当前这个画面上、不是点完才新弹出的(例:选择类动作选完卡点同屏的确认钮),按固定坐标直接点,不走上面的判断。

**单击原子条款**:动作 op = 取坐标(三种来源见本节「零读屏」)→ 按固定顺序执行点击或拖拽 → 自上报 → 写回执(§3)。判据看**连续多步操作之间有没有做画面识别或弹窗收尾**,不看一共点了几下:
- 各步之间零识别、每一步只用三种合法坐标之一(例:选择类动作先点卡再点同屏确认钮;`CollectOre` 依次点参数传入的晶矿坐标列)= 合规;
- 步骤之间插入任何截图识别(找按钮、找目标、认弹窗都算,带不带条件分支都一样)= 违例。典型违例形态:点击 → 截图认弹窗 → 勾选确认。

点完之后画面变成什么样,动作 op 不管,交回主循环重新识别。

**一动作一文件**:每个动作 op 单独一个文件——`operations/cw_op/` 下一个动作 op 类 = 一个独立文件。命名细则:`<action>` = op 类名 snake 化(`CwActionPickXxxOp` → `cw_pick_xxx_action.py`,与上报侧 `kernel/cw_action_report/<action>.py` 一动作一文件对称);备战域保留域前缀惯例(`cw_prep_*_action.py`);一类多清单行(注册表两行同指一 op)随 op 类单文件落。禁新增捆绑文件。

**候选点击坐标报不报,看画面档有没有建档**:观察上报报不报某个候选的点击坐标,看画面档里有没有建这个候选位置的档。

- 没建档的候选(位置或数量不固定:补给、投资环境、投资策略三屏)——观察上报把点击坐标写进 game state 的坐标域(`supply_opts_xy` / `invest_env_opts_xy` / `invest_strategy_opts_xy`,与候选名单同序等长);动作 op 按策略侧给的 1 基 `slot` 读坐标域取点。
- 建了档的候选(遭遇卡、银狼策划的策划卡)和固定网格(备战栏、前排/后排、商店牌、开拓商店商品卡,SKILL.md §1.4 第①②条)——观察只报名单与 1 基 `slot`,坐标不上报;动作 op 按画面档加槽位换算(`kernel/cw_obs_core.py::area_center`,策划卡 = `obs/cw_planner_obs.py::planner_card_point`)。
- 装备栏:固定网格,逐格位置没建档(画面档只有整栏区域和「装备追踪中」标签,整栏位置随标签变)——观察按格号把名义格心写进对局状态 `owned_equip_cells`(元素带 `slot` 与 `cx`/`cy`,认不出的格名字是空串),动作 op 按槽位号取。
- 按钮类固定控件(各屏确认钮、刷新钮、商店开关、购买经验、出战)——动作 op 按画面档直取。

策略侧输出 1 基 `slot`(多选用 `slots`);键特形:专家邀请函动作类型 `slot = 0`(现金为王)→ 独立 `cash_point` 字段显式分支(`1..4` 取 `card_points[slot - 1]`);商店域键 = 物理槽 slot(BuyCard 动作类型槽 1 基)。对局状态没就绪(名单缺席、坐标域为空)→ `round_fail` 带原因、首轮即返回、不上报不写回执;槽位越界 → 调用方可纠正的拒绝,按「校验落点契约」在构造 op 时抛 `ValueError`;元素缺坐标 = 守卫断言 AssertionError 显式报错。禁回退、禁静默兜底。禁新增第二坐标源——禁的是画面档已经建档的位置另起一套观察坐标;装备栏逐格位置没建档,`owned_equip_cells` 是它唯一的逐格坐标来源(过渡期 `owned_equip_xy` 里的同一批格心坐标出自同一次读数、同一个派生入口 `obs/cw_observe_full._owned_equip_cells_of`,不算第二源;坐标消费方改槽位号以后退役)。

**离屏清场**:离开某个画面时清掉它的候选名单与坐标域——一条龙主循环与 MCP 观察器的写入路径调同一个内核函数 `kernel/cw_game_state.py::clear_stale_payloads`,所以直调的动作 op 面对的永远是最近一次读屏写进来的名单。

**允许读当屏选中态**:动作 op 可以读 game state 里「当屏哪张卡已被选中」的读数,目标卡已选中就跳过点卡那一步(再点已选卡可能反选)——现役三处:选奇美拉 `chimera_selected`、选机心模组 `machinist_module_selected_slot`、选主角光环 `aura_selected_slot`。这不算本节「禁止的写法」里的判重/防重复保护:那条禁的是为「同一个选择被上报两次」加保护,这里跳过的是会改变游戏状态的一次点击。

**记账路径总契约**:动作 op 上报它实际动过的坐标,kernel 记账层用观察产出的坐标伴随域对照表反查出具体内容再记账——名称从「记账键」降级为「反查产物」;名称字段在 op 机械面与 kernel 记账面均零消费(宪法③原样成立)。三条契约:①反查时序不变式——上报反查消费拖前快照,重观察刷新必须晚于上报;②记账后→重观察前的坐标伴随域陈旧条目窗口禁消费(框架侧由动作/重观察交替保证);③反查唯一性前提 = 同一快照内坐标↔条目一一对应(观察路径逐格分类保证,sim 占位路径唯一化保证);反查不到 = 拒单零写(拒单发生在拖拽后,禁止补拖,处置 = 交还框架决策循环刷新对照表重派);反查命中但名单缺条目 = 记账拒单(零写 + 留存证据,处置同前;初稿的「以异常响亮暴露」已退役——拖拽之后抛异常,框架会把节点从头重跑、每遍重新拖;工具原子七类已落地:名单缺条目按缺的键交回执,源键 = `tool_not_in_inventory`,equip 目标键 = `tool_target_slot_unresolved`;穿装(总契约首例)名单缺条目 = `wear_not_in_inventory`(检查前置在域账之前,域写/次数笔/摘除都不落);拒单后就地返回、不再往下写第二笔)。全动作 op 迁移继承本契约,不再逐个报批;八批迁移(穿装 WearEquip/工具原子七类/MoveUnit/SellDeployed/SellBench/OpenBookcard/OpenTome/OpenBox)已全量落地收官,记账形态按反查键域分四型并存:①坐标伴随域反查族(键 = `gs.owned_equip_xy`,反查函数 = kernel `cw_game_state.resolve_item_by_xy` 公共口)——首例 WearEquip = 单键(src_cx/src_cy),拒单码 `wear_item_xy_unresolved`;②槽位反查族(键 = 1 基槽位号 `slot`,槽位表本身即名称↔位置对照表,零坐标伴随域;记账载荷 = 槽位反查产物/状态推导名)——第二适用者工具原子 = **双槽**(源工具装备栏槽位号 `src_slot` 七类通用 + equip 模式目标件装备栏槽位号,冶金炉/特权赋予卡两类;两键同读 `gs.owned_equip_cells` 按槽位号取格),拒单码 `tool_src_slot_unresolved`(源键;精密扳手 consume=False 豁免 = 不拒单、evidence 注记形态)+ `tool_target_slot_unresolved`(equip 目标键),`tool_target_unit_missing` 槽位解析失败升格拒单,反查产物严格摘除/状态推导名容错分裂;第三适用者 MoveUnit/第四适用者 SellDeployed(row, slot)/第五适用者 SellBench(slot,bench 装备恒空零改造),代际防线字段 `expect` = 发出点写入、上报层拒单消费(非名称语义参数);③占席件离席直址写族(键 = 槽位下标,占席件槽 kind→empty 直址写零身份反查;不变量 = 每件占席件的离席写端唯一且时点 = 该件的游戏离席时点)——适用者两支:占席件选卡两件 PickStarTome/PickBoxCard(时点 = 选卡落地〔弹窗期件仍占席〕,槽号 = 开件登记携带 `PendingScreen.slot`,登记缺位/槽不符/溢出告警在场 = 不清+披露〔kind `pick_open_slot_uncleared`,evidence 后缀区分出口〕,溢出告警在场实机口径不写让实读承接)+ OpenBookcard 开件上报(第六适用者,**不同态件**:书册卡点开即离席,开件上报腾位直址写即其离席写端,长期保留非候迁;拒单码 `bookcard_slot_missing` 进 round detail,禁补点,处置 = 交还决策循环重读板面按新状态重派;随附纯转移声明 trigger = '',next_screen = `node_screen_now` 底层屏);④零写占位形态(第七/第八适用者 OpenTome/OpenBox,同构)——`param.slot` 读入登记载体与声明载体(非键域反查),零状态容器写端(弹窗期件仍占席),登记(kind `star_tome`/`box_card`)携被点开槽 + 声明携槽(`WorldDecl.slots`),零拒单出口(错槽真值归 heavy 实读对账,总契约三条在本域整族退化;离席归选卡上报清槽,见③)。交替载体 = `StrategyState.cw4_equip_xy_pending`(穿装与工具 aftermath 共置位共用重观察帧;开件三类 aftermath 零置位端)。

**禁止的写法**(禁新增;截图找钮一类违例已随动作 op 改造清完,现存违例为零——再出现按本节修 op):

- **分两步上报**:点的时候只记一条日志,等确认真的生效了才补写结果(先发出后落地两相形态已全域停用,禁回潮);
- **等下一轮看画面才补写**:点完不写结果,等下一轮重新截屏、看到弹窗没了,才把选择结果补进 game state;
- **探下一个画面才上报**:先看看有没有跳到下一个画面,再决定上报;
- **判重/防重复保护**:选择面绝不第二次给相同的牌(游戏事实),同一个选择不可能被上报两次——真上报了两次只可能是代码 bug,按 bug 修,不为它加防重复保护。

写错了的最终纠正手段 = 下一帧重新读画面,以实际读到的为准;不是在动作层做事后确认。

**归属说明(每类需求去哪一层)**:

| 需求 | 归属层 |
|---|---|
| 「动作有没有生效」的落地判定 | 观察侧对账(reconcile):挂起预期 vs 下一帧实读,失配 = 纠偏或写入缺陷记录行(journal 的 obs_event 行);入口 = 画面 op 生命周期 reconcile 段 |
| 动作失败后的重试 | 决策循环 / 失败网:逻辑态保持事实,下一帧策略对未完成事项自然重派;重派预算由外循环节点轮次预算封顶,无动作级重试 |
| 动作点不响/拖不动本身 | 动作层修可靠性:点击链坐标、时序、确认序列——不为它加验证这种复杂度 |

**决策侧参数现算契约**:动作参数的合法性由**现算纪律**保证,不靠 op 侧校验。同帧性承诺(参数依据与动作执行之间不发生状态变更)只适用于单动作决策环(备战 act 与 shop visit act 每个动作都重新 decide、decide 读 game state → 产参数 → op 立即执行,op 面对的是同一个 game state——坏参数只能是决策逻辑 bug,自然异常即正确处置)。

- 边界载体登记(不适用同帧性纪律句):战斗链批量发射(`launch_prepared_battle`,`prep_actions.py`)——一次产整批 MoveUnit 参数,逐个 execute 之间 game state 被自上报改写;其陈旧化治理 = report 静态域拒绝 + 观察 reconcile。
- 违纪承接双层:纪律下陈旧参数不应存在;违纪现行承接 = ①商店环 proposal 守卫(`cw_shop_action_ops.py::guard_proposal_vs_expected`,loop 级同帧复检——买牌参数的 `expect` 非空时,`slot` 槽里现在的牌名必须等于 `expect`,不等 = 过期提案,断言拦下)+ ②动作 op 取值自然异常(兜底)。索引类负值形态不炸(to_slot ≤ 0 → `pts[-1]` 合法索引静默错槽)——参数违法类校验收拢到对应动作 op 内,出口按「校验落点契约」。
- **校验落点契约**:动作参数合法性校验的唯一落点 = **对应动作 op 内**(op 是参数语义的唯一所有者,校验随语义走;执行器不设集中参数校验),出口三种:①**调用方改一下就能过的拒绝**(改参数,或者换一个动作:槽位越界、槽位号不是整数、非法枚举、参数缺、参数和对局状态里的内容对不上、刷新次数已用完)在**构造 op 时**抛 `ValueError`——模块级函数 `_reject_caller_fixable` 由 `__init__` 第一句调用,节点里不重复这一类检查;②**我们自己的 bug**(动作类型没登记、画面档缺区域、名单与坐标长度对不上)是**守卫断言**(`raise AssertionError`),写在节点里;③**对局状态没就绪**(名单缺席、坐标域为空、后排格数没有观察值、刷新余量读不到)→ `round_fail` 带原因、首轮即返回。三种都不上报、不写回执。构造期检查要的参照物没就绪时不在构造期报:名单、商品池、刷新余量没读到的留给③;画面档点表为空的,留给节点里的断言(属②)——取点处写一句显式的「画面档缺 area:<行前缀>-*(<画面名>)」断言(现役所有从画面档点表取点的动作 op);经共用取点函数 `prep_actions.domain_slot_point` 取点的(现役 = 拖角色 op),点表为空时由它报「越界(1-0)」。槽位号类的参数值先经 `slot_int()` 取整数,不是整数按①拒绝。消息一律含定位信息(动作类型/参数名/非法值/合法域)。agent 经 MCP 直调:①的状态原文是 `执行异常: <原因>`(运行槽把构造 op 时的异常转成这句,op 不执行、不重试、不截图;构造期检查自身的 bug 也是这个开头),③是原因本身,②只有状态词「异常」(框架先把节点从头重跑满 4 遍才回它,点击之后才出的异常每一遍都重新点);MCP 提交前的参数校验拒收不进运行状态(工具调用直接报错)。bot 路径:构造和执行之间没有别的步骤,①②的异常照常向上抛(选择族画面 op 经 `CwOperation.run_action_op` 把①转成带原因的 `round_fail`)。凡负值/零值可合法索引的槽位参数,①的检查里下界必须显式闭合(现役 = 拖角色 op 构造期检查的槽位域检查,bench/front/back slot 越界与 domain 非法,`cw_move_unit_action.py`)。

**带强制参数的拒绝**:「校验落点契约」的出口三种里,第①类「调用方改一下就能过的拒绝」有一种的理由是「程序读不准,调用方自己另有办法确认」。这种拒绝要给调用方留强制执行参数。判断:调用方看一眼画面就能判断该不该做的,适用(例:目标格是未知格——看得出有东西、认不出是谁;目标候选卡认不出——摆出来让玩家选卡的画面里,那一格看得出有卡、说不出是名单里的哪一个,九个选卡动作都有这道,见 §5 各行;买商店牌例外,认不出的槽没有牌对象和牌价,不适用);调用方确认不了的,不适用(例:槽位越界、槽位号不是整数),照①拒绝、不留参数。**适用范围里「候选卡认不出」这一道构造期拒绝只在手动局生效**(判法 = `kernel/cw_game_state.py::candidate_default_reject_on`;一条龙打的局不设这道闸,动作 op 行为照旧);备战席/上场未知格与买开拓商店的拒绝对所有调用方生效,不受此限。适用的按下面写:

1. 默认拒绝,带原因:构造 op 时抛 `ValueError`,文案写明原因和强制参数的名字。
2. 留强制执行参数:参数类加一个布尔字段,名字 = `force_` 加拒绝的原因(未知格 = `force_unknown`),缺省 `False`,带 `action_key_exclude`(不入动作实例键)。没有参数类的 op(构造函数直接收参数,例:拖角色给白厄转化的 `CwFeedPhainon`)把强制参数加在构造函数上,缺省 `False`。字段要在参数类里声明:`action_param_from_dict` 只取已声明字段,没声明的键被悄悄忽略。同一个 op 已有的 `force` 是别的意思时另起名字,不复用(例:拖角色 op 的 `force` 同时管两道闸——站位限制拒绝、上阵已满时往场上空格拖的拒绝;两道都是「调用方可纠正」的参数合法性闸,共用一个开关)——一个开关管两件事,调用方为放开一件带上它,另一件也被放开。
3. 带上以后照常执行、照常记账。记账把认不出的目标当成一个没有身份的条目,跟着动作走(卖出、开件 = 条目离席;拖动 = 条目搬到终点)。要用身份才算得出的量(例:卖出收入、复制角色)这一笔不记,以下一次读数为准。效果和工具消耗写在同一笔的动作(用工具七类)整笔不记、工具消耗也不记(现役投影仪的先例 `forced_unknown:copy_skipped`;冶金炉/特权赋予卡 equip 目标同理 `forced_unknown:mutate_skipped`/`forced_unknown:transform_skipped`)——依据 = 工具原子里「消耗移除与效果同笔、禁拆两笔」。运行结果的状态文案写明是强制执行、哪几笔没记。
4. 记账函数里同一道守卫读同一个字段:没带就拒单,带了就放行。构造 op 时的检查是第一道,这道是最后一道,防新的调用方绕过前一道。这道守卫装在哪几个动作上按需定:卖/拖/开件族全装;候选卡里只有三个裸名单域动作(投资环境、投资策略、主角光环卡名)装——它们的标记 `'unknown'` 不是名字、获得链拦不住,不拒单会当成环境名/策略名写进选择事实,这道守卫对所有调用方生效(投资环境、投资策略、主角光环已全部落地);其余候选卡动作(星徽秘典、武装箱、专家邀请函、补给)的上报不用卡的身份,不装。拒单码形如 `target_unknown:<对局状态字段名>[<格号>]`,动作 op 看到以后以「记账拒单」失败结束、不补点(点击已发生、账未落)。分工:选择类动作照这句以「记账拒单」失败结束;用工具的动作拖出以后记账被拒,照旧以成功返回、状态文案带「记账拒单」段(拖拽确实发出去了,效果归下一帧读屏对账;一条龙路径上非终结动作返回失败会让画面操作以失败结束本次访问,动它有停机风险)。
5. 策略不传强制参数。策略只对对局状态里认得出的东西发动作;对认不出的目标发动作是策略 bug,按默认拒绝处理。
6. 例:卖备战席第 6 格,那一格是未知格。传 `{"param": {"slot": 6}}` → 运行状态 `执行异常: 备战席第 6 格是未知格(有东西但认不出),…`,零拖拽。agent 看过画面、确认第 6 格是要卖的牌,改传 `{"param": {"slot": 6, "force_unknown": true}}` → 拖拽发出,记账把第 6 格置空,卖出收入不记,状态文案以「强制执行(目标是未知格)」开头。

## 2. 动作类型清单与注册表

- **动作类型清单单一源** = `kernel/cw_vocab.py::CW_ACTION_TYPES`(统一动作类型清单,封闭——新增动作必须同步登记;漏登记 = 执行面拒「未知动作类型」,动作从未真正执行)。
- **注册表单一源** = `operations/cw_op/cw_action_registry.py`(动作类型清单条目类 → 动作 op 类一张表;`action_op_for`/`action_op_class_for` 全动作唯一注册点;行序 isinstance 首中即返)。清单外类型 = AssertionError 显式报错(非法返回 = 策略器 bug,禁静默跳过)。
- **备战域动作全集**(参数清单单一源 = `kernel/cw_vocab.py` 词表):`CollectOre(points)`(有序晶矿心坐标点击列,挑选逻辑归决策侧)/`OpenBox(slot)`/`OpenTome(slot)`/`OpenBookcard(slot)`(开件三类 slot 必填,备战栏物理槽 1 基,None 语义已随参数清单迁移废除)/`SellBench(slot, income?, reason)`(slot = 备战栏 1 基物理槽位 1-9;income = 预期回金记录字段)/`SellDeployed(row, slot, back_slot_count, income?, reason)`(row = 'front'/'back',slot = 排内 1 基槽位 1-4 / 1-N)/`MoveUnit(src_domain, src_slot, dst_domain, dst_slot, back_slot_count)`(统一拖动,部署统一批:front/back/bench 任意源 → 任意目标四元组,三域统一 1 基——front 槽 1-4 / back 槽 1-N 动态(N=`back_capacity_of`;op 参数 = `back_slot_count` 布局档快照 6-9,非 back 目标忽略)/ bench 槽 1-9,越界 fail-closed)/`WearEquip(src_cx, src_cy, row, slot, back_slot_count)`(坐标参数化穿装单步)/工具原子七类(`src_slot` 源槽位号(装备栏 1 基 1..15)七类通用;双模类冶金炉/特权赋予卡 equip 分支带装备栏 1 基 `slot`(1..15),char 模式另带 `row, slot`)/`SynthesisConfirm(cx, cy)`/`SynthesisCancel(cx, cy)`(合成确认浮层处置;cx/cy = 浮层上 ✓ / ✕ 按钮中心的 1080p 画面坐标,来源 = game state `synthesis_overlay` 的 `ok_xy` / `cancel_xy`,MCP 直调 = 当帧 extras 同名读数;发出点 = 策略器 `decide_synthesis_overlay`,经备战画面 op 的优先分支消费)/`LevelUp`/`OpenShop`/`StartBattle`/`Obs(scope)`(重观察动作;`in_place` = 缺省,在当前画面原地重新观察上报,零点击零拖拽、不返回主循环;`outer_loop` = 结束本次画面访问、返回主循环后重新观察;现役只被备战决策环调用)。
- `SellBench.reason` = 卖出原因备注字段,仅供日志归因、执行代码不读(**记录非指令**);发出侧取值封闭集 = `kernel/cw_vocab.py::SELL_BENCH_REASONS`。
- 动作实例键 `action_key(action)` = 类型 + 参数字段(词表 `action_key_exclude` 排除面除外:全族 `route_tag` 与 pick 族归因载荷字段);现役消费 = 备战决策环日志标识与终结口透传(屏蔽计数消费者已退役,幂等键语义保留)。
- **事件线动作与开拓商店动作**(参数清单单一源同上,执行面见 §5):选择族十一个 + 选主角光环 `PickAura(aura_card_slot, row, slot)` + 共舞 `SetDancePartners(slots)` + 刷新奇美拉 `RefreshChimera(reason?)` + 开拓商店 `BuyTrainShopCard(slot)` / `RefreshTrainShop(slot)`。其中聘用书选卡 `PickHireLetter(slot)` 是直调专用(bot 不发):对局状态没有聘用书选择的字段,读数只在 `analyze_screen` extras。
- 刷新动作四个:`RefreshChimera`(奇兽花园选择)是注册表里的动作 op(画面 op `CwScreenChimeraSelect` 派发);RefreshNodeOptions / RefreshSupply / RefreshInvestCards 三个刷新建议动作不经注册表(分屏形态各异,刷新链由画面 op 内置动作承载)。执行语义全域规范 = **刷新即终结、结束本次访问返回主循环重观察 + 闸 = 剩余次数观察真值**。

## 3. 上报函数族与回执契约

- **上报函数族**(`kernel/cw_action_report/`,一动作一文件):每动作恰一个具名函数 = 该动作的字段写操作语义单点(`report_action_<snake>_param`);分派只允许 op 直调与商店序列驱动器(回放/既有序列测试消费)直调;终结跳写(refresh/close 生产不写)与零写族策略声明在包 `__init__`。取消替换主角光环的回滚 `kernel/cw_action_report/pick_aura.py::rollback_pick_aura` 不是上报函数:它是画面 op `CwScreenAuraReplaceConfirm` 点「取消」时调的撤销写(来源名 = 画面 op 类名),把 `chosen_aura` / `aura_slot` 写回旧值。
- **点击即上报(全动作通用契约)**:动作 op 不做任何确认、不探下一画面识别标志、不等转移证据——无证据等待 ⇒「上报先于下一节点任何画面渲染」恒成立;节点推进类上报有前置条件检查(kernel 内):只有当 game state 的 `node_pos` 字段已有观察来源(source=observation)的值时,上报才被放行;不满足时把证据写入观察事件行(obs_event),不推进节点。兜底 = 观察 id_mark 确认(kernel `observe_node_anchor` 补推)。推进经生效写入函数 `advance_node_effective` 记入 game state。
- **回执契约**:回执唯一写点 = `note_action_receipt`(`kernel/cw_game_state.py`)。谁写:每个执行型动作 op 在机械发出并上报以后,经收尾助手 `operations/cw_op/cw_action_receipt.py::note_receipt` 自己写恰一条(经执行器分派时也是 op 写,执行器不代写);取不到对局状态(局外直调、测试桩)不写;回执的写入与载荷构造都在保护圈里,簿记出错不阻塞动作链。动作 op 之外写回执的只剩一类:分派前的守卫把动作拦下时的受阻行(`prep_actions.py::note_blocked`)。shape = `{op, reason='', detail?, screen?, **extra, dtag?}`:`op` = 参数类名(复盘渲染器按它认领动作节);`reason=''` = 正常发出,非空 = 受阻事实码(现役三个:团队规模超限、茶歇预告帧拦下出战——分派前守卫拦的「未发出」;「未执行:备战席无空格(状态容器判席满)」——点晶矿 op 消费 kernel 判定写的唯一特例形态,点击已机械发出但预计零开启;动作 op 不截图找钮以后没有「找不到」这一步);`screen` = 动作发出画面名(卖备战席、买经验两个动作备战与开商店两屏都能发,按动作从哪个画面发出区分,助手 `note_two_screen_receipt`)。**码词表的权威版本 = `note_action_receipt` 的 docstring**,新码先登记再使用。同来源名约定:回执的来源名 `actor` = 执行动作的 op 类名,与这个动作的上报行来源名相同。`extra` 可带执行面字段(买牌带 `action`,出战跳过带 `skip_substate`,选主角光环带 `choice` / `prev`——`prev` 另随以 `block=True` 调用的运行结果 `data` 回传)。上报函数族出参 `LogicOutcome.applied/reason`(拒绝语义)不是回执字段(点晶矿把 `outcome.reason` 映射成受阻码进 `reason`,映射 = 采晶矿 op)。
- **固定等待族(等待不做效果验证)**:动作后的等待全部是固定时长常量(等待归产生动画的操作),无轮询、无「画面就位才算成功」判读;弹窗/画面是否就位交下一帧观察与外循环画面分支接住。

## 4. 转移动作后果声明与喂入

- 「转移动作」= 执行成功后游戏画面会切换到下一画面的动作。
- 上报函数在动作生效出口(`applied=True`)构造下一画面声明 `WorldDecl`(`kernel/cw_world_decl.py`):两维 = `next_screen`(动作后确定的下一画面 screen_info 档名,`''` = 无画面/局终)与 `trigger`(推进分派类别,`''` = 纯画面转移);载体 = `LogicOutcome.world_decl`,拒绝/未发出出口 = None。
- 动作 op 自上报后紧跟一行 `cw_sim_ports.declare_world(outcome.world_decl)` 把声明喂给 sim;一次动作多支上报 = 每支上报出口各自紧跟一行;非转移动作 `world_decl` 恒 None,无喂入行。
- 局终:`sequence_next` 无后继时零写入零效果 tick 仍返回 `applied=True, reason='match_end'`,并声明空画面;局终声明事件式,重复上报幂等。
- 喂入行与机械执行同判,op 侧零分支:实机(端口未装)= no-op,sim(装配后)= 驱动后端按 `trigger` 分派推进;sim 消费与对账契约 = `docs/develop/sr_od/application/currency_war/sim/sim-design.md` §6.3。
- **实机面的消费原则**:`WorldDecl` 在实机 = 记账(喂入 no-op;声明随 op 的内部结果 `data` 走,不落 journal)——**禁止用作效果验证断言**;动作是否落地以观察边界对账为准。
- **经 MCP 透出时的形态**:经 `backend/mcp/service_app.py::make_run_operation`(`block=True` 出口)交回调用方时,声明由 `operations/cw_op/cw_run_result.py::run_result_data_of` 整形,键的含义以 `run_operation` 工具说明为准;各项各报各的,不合成「下一屏是哪个」,下一屏以下一次 `analyze_screen` 为准。

**转移动作声明终表(`trigger` 封闭集单一源 = `sim/cw_sim_backend.py::ADVANCE_TRIGGER_KINDS`)**:

| # | 动作 | 上报落点 | op 落点(`operations/cw_op/`) | trigger | next_screen |
|---|---|---|---|---|---|
| 1 | settle_confirm | `kernel/cw_game_state.py::report_node_advance` | `cw_op_settle_confirm.py` | `node_advance` | 节点序推导(见表下规则) |
| 2 | supply_finish | 同上 | `cw_start_battle_action.py`(出战动作) | `node_advance` | 同上 |
| 3 | StartBattle | `cw_action_report/start_battle.py` | `cw_start_battle_action.py` | `battle_resolve` | 货币战争-结算 |
| 4 | 免战跳过(StartBattle 跳过分支) | 同上 | 同上 | `battle_skip` | 下一节点窗稳态推导(`cw_game_state.successor_window_stable_screen`) |
| 5 | PickEncounter | `cw_action_report/pick_encounter.py` | `cw_pick_encounter_action.py` | `pick_encounter` | 货币战争-备战-开商店 |
| 6 | OpenBox | `cw_action_report/zero_writes.py` | `cw_open_box_action.py` | `open_box` | 底层屏推导(`node_screen_now`;武装箱选择画面出现事实 = 登记 kind `box_card` 携开件槽;声明 `slots` = (开件槽,)) |
| 7 | OpenBookcard | `cw_action_report/open_bookcard.py` | `cw_open_bookcard_action.py` | `''` | 货币战争-备战(专家邀请函出现事实 = 登记 kind `expert_invite`;**不同态件**:书册卡点开即离席,开件上报直写即其离席写端) |
| 8 | PickInvestEnv | `cw_action_report/pick_invest_env.py` | `cw_pick_invest_action.py`(两行同指一 op) | `pick_invest_env` | 货币战争-备战 |
| 9 | PickInvestStrategy | `cw_action_report/pick_invest_strategy.py` | 同上 | `pick_invest_strategy` | 窗稳态推导(`window_stable_screen_now`;offer 选完 overlay 关闭回备战,游戏自动弹店开商店) |
| 10 | PickBoxCard | `cw_action_report/zero_writes.py` | `cw_pick_box_card_action.py` | `pick_box_card` | 货币战争-备战 |
| 11 | PickPlanner | `cw_action_report/pick_planner.py` | `cw_pick_planner_action.py` | `pick_planner` | 货币战争-备战 |
| 12 | PickSupply | `cw_action_report/pick_supply.py` | `cw_pick_supply_action.py` | `pick_supply` | 节点序推导(见表下规则) |
| 13 | PickStarTome | `cw_action_report/zero_writes.py` | `cw_pick_star_tome_action.py` | `''` | 货币战争-备战 |
| 14 | PickExpertInvite | `cw_action_report/zero_writes.py` | `cw_pick_expert_invite_action.py` | `''` | 货币战争-备战 |
| 15 | CloseShop | `cw_action_report/close_shop.py` | `cw_close_shop_action.py` | `''` | 货币战争-备战 |
| 16 | OpenTome | `cw_action_report/zero_writes.py` | `cw_open_tome_action.py` | `open_tome` | 底层屏推导(`node_screen_now`;星徽四选一画面出现事实 = 登记 kind `star_tome` 携开件槽;声明 `slots` = (开件槽,)——sim 无星徽弹窗呈现面、选卡拍不存在,后端据此在开件拍代清席,与实机「选卡拍清槽」的时点分歧在 `_on_open_tome` 披露键申报) |
| 17 | SetDancePartners | `cw_action_report/zero_writes.py` | `cw_set_dance_partners_action.py` | `''` | 货币战争-备战 |
| 18 | PickChimera | `cw_action_report/zero_writes.py` | `cw_pick_chimera_action.py` | `''` | 货币战争-备战 |
| 19 | PickModule | `cw_action_report/zero_writes.py` | `cw_pick_module_action.py` | `''` | 货币战争-备战 |
| 20 | SynthesisConfirm | `cw_action_report/zero_writes.py` | `cw_synthesis_confirm_action.py` | `''` | 货币战争-备战 |
| 21 | SynthesisCancel | `cw_action_report/zero_writes.py` | `cw_synthesis_cancel_action.py` | `''` | 货币战争-备战 |
| 22 | RefreshInvestCards | `cw_action_report/zero_writes.py` | `cw_screen_invest_env.py`/`cw_screen_invest_strategy.py`(投资画面 op 内置刷新链) | `refresh_invest_strategy` / `refresh_invest_env` | 货币战争-投资策略 / 货币战争-投资环境(按 `active_env` ∨ `env_refresh_left` 现值分支) |
| 23 | LevelUp | `cw_action_report/level_up.py`(声明出队;构造点 = `kernel/cw_levelup_callbacks.py`) | `cw_prep_level_up_action.py` | `spy_shop_refresh`(条件声明) | 货币战争-备战(固定值) |
| 24 | tea_break_finish | `kernel/cw_game_state.py::report_node_advance` | `cw_open_tea_break_reward.py` | `node_advance` | 节点序推导(见表下规则) |

`node_advance` 三行(#1/#2 和茶歇奖励那一行)的 `next_screen` 不是固定值:由上报函数按节点序表推导下一画面(推导函数 = `cw_game_state.window_stable_screen_now` 与后继序位版 `cw_game_state.successor_window_stable_screen`,节点序来源 = kernel 后继函数 `sequence_next`,`kernel/cw_node_schedule.py`)。推导规则:进入新位面 → 位面过渡画面;战斗/奖励节点进入稳态 → 自动弹店开商店;补给/遭遇/BOSS 简报这类弹窗型节点 → 备战画面之上叠加节点弹窗。唯一例外:位面 1 第 1 节点稳态停在备战画面。无后继节点 = 局终,声明空画面 `''`。「返回节点屏」声明族(#6-#8/#10/#11/#13/#14/#16-#19,构造 = `zero_writes._decl_bottom`/`open_bookcard._decl` 或上报函数内联 `node_screen_now` 直构)的 `next_screen` 按当前底层画面推导(`node_screen_now`:稳态落点恒为备战画面,位面起点例外 = 位面过渡画面;2026-10-29 呈现改版后旧的「节点类型→画面名」映射表已废弃,表内该族行的备战画面值 = 稳态推导值)。#4 免战跳过的 `next_screen` 同为推导值:按生效序位的后继序位推导下一节点窗稳态屏(`cw_game_state.successor_window_stable_screen`)。#9 的 `next_screen` = 窗稳态推导(`window_stable_screen_now`,顶层稳态含自动弹店)。#15/#20/#21/#23 的 `next_screen` 是固定值备战画面(合成两钮与关店不换画面;#23 买经验 = 条件声明,商业间谍在场 ∧ sim 后端已装才入队,`trigger` = `spy_shop_refresh` 同屏状态副本分支零转移)。#22 刷新投资卡按 `active_env` ∨ `env_refresh_left` 现值分支,同为同屏状态副本分支零转移。#12 补给的 `next_screen` = 节点序推导三态:推进落账取窗稳态推导;被观察态门挡住且指针停在补给节点时取后继的画面(后继序位窗稳态推导);其余被挡或生效序位缺位,前者仍取窗稳态推导、缺位回退商店档。#12 补给 = 现役唯一单 op 多支上报。OpenTome 构造声明 trigger='open_tome'/slots 携开件槽(星徽四选一画面的出现事实由登记 kind `star_tome` 携槽承载;声明 = sim 后端无星徽弹窗呈现面时开件拍代清席的喂入通道)。

选主角光环 `CwActionPickAura` 不在本表:确认后的下一画面不唯一(回备战,或先弹替换确认),模拟后端也没有这一屏,没有可声明的固定下一画面。

**overlay(画面浮层,指弹窗/选卡页等盖在底层画面上的 UI 层)登记与动作上报的关系**:弹窗类「画面出现事实」由 game state 登记(`kernel/cw_overlay_register.py` 三个登记入口 + 登记目录——封闭集,新增类型必须登记)承载,与动作上报的关系分三族——①**开件直登族**:OpenBox/OpenBookcard/OpenTome 上报内登记(OpenBox/OpenTome 登记携被点开槽 `PendingScreen.slot`),弹窗出现与动作落地同点;②**选卡消费族**:选卡上报函数体内消费同 kind 登记(`consume_screen_change`,sim/实机同一行代码),选卡落地即弹窗处理完毕;其中占席件两件 PickStarTome/PickBoxCard 的选卡上报消费登记取槽并 logic 清该槽(选卡即离席 = 占席件离席的单一写端;溢出告警在场实机口径不写让实读承接、sim 口径经包级注入槽写 empty);③**判据登记族**(不经动作 op):planner/阿哈由 kernel 值回调(`kernel/cw_faction_callbacks.py`,deployed 逻辑写尾)或对应上报登记,消费 = 实机在备战画面兜底清空 / sim 懒呈现位。登记生命周期权威版本 = sim/sim-design.md §4。

## 5. 动作 op 全量清单(基准 = `cw_action_registry.py`;行数以代码现值为准)

> **阅读口径**:本节按代码现值记录。全部执行型动作 op 都能直调(`env` 可省、两参构造);各 op 的类说明(经 MCP `describe_operation` 读到的那份)是直调用法的单一源——参数、起点画面、副作用、等待都在那里,本表只记执行链要点。重观察动作 `Obs` 例外:它必须带 `env`(宿主画面 op),不是直调单元。

**商店族**:

| 动作类型 | op 类 | 文件 | 说明 |
|---|---|---|---|
| BuyCard | CwActionBuyCardOp | `cw_buy_card_action.py` | 点买一张牌:`param.slot`(商店牌行物理槽位 1-5)→ 画面档「商店牌-slot」中心点击(空槽 / 认不出的牌 / 越界三类拒绝文案各一句,让调用方分得清「再读一次有用」和「没用」;禁兜底坐标静默点击);点之前先查(只读对局状态,零读屏):对局状态里的金币不够买下这一下要买的牌 = 构造 op 时抛 `ValueError`(备战席已满时按这一下要买的总张数算总价);牌价没读到(费用记 0,或徽章失读退回角色表基准价)= 入口 `round_fail` 带原因;金币读数没读到 = 入口 `round_fail` 带原因;这些出口都零点击、不上报、不写回执;**没有强制参数**(认不出的槽没有牌对象和牌价,买牌的记账整段按牌的名字和星级写,做强制路径要新写一条分支——agent 确认了那张牌是什么,也只能等它认出来再买);`expect`(提案时的牌名)非空时由商店环守卫在分派前对槽内现牌(§1「决策侧参数现算契约」),直调不传;恒发出即记账;满栏自动多买补差(k = `merge_buy_k`);落地归观察侧对账。点击后等 0.4 秒;回执带 `action`。 |
| RefreshShop | CwActionRefreshShopOp | `cw_refresh_shop_action.py` | 刷新商店(终结动作,结束后返回主循环重进 = 入口观察重建牌面):点之前先查(只读对局状态,零读屏):要花金币而对局状态里的金币不够刷价 = 构造 op 时抛 `ValueError`;金币读数没读到 = 入口 `round_fail` 带原因;有免费刷新次数时不查金币;两种出口都零点击、不上报、不写回执 → 按画面档「按钮-刷新」中心点一下 → 固定等待 1s(`REFRESH_CLICK_SETTLE_WAIT_S`)→ 刷价记账(失读回基价常量)→ 自上报同一上报口三支(计数触发/免费次数扣减分支——None = 未观察保守按付费/随机采样分支 = kernel 采样器 `cw_shop_deal.sample_shop_deal` 经 `write_logic_rand` 写牌面随机态,observe 覆盖差异 = 预期内不进失配告警)。体内零读屏零验证;执行侧零重试。 |
| CloseShop | CwActionCloseShopOp | `cw_close_shop_action.py` | 关店恒可用终结 op:按画面档「按钮-商店开关」中心点一下 + 固定等待 1s(面板收起动画)+ 自上报清场(对局状态里的商店牌面随之清掉);零转移验证(点击未生效 = 外循环重分发自然重派)。直调起点 = 货币战争-备战-开商店;`env` 可省(体内不读)。发出条件 = 商店决策无动作可做时主动选它终结本画面访问(全函数契约要求的恒可用终结)。 |

**备战族**:

| 动作类型 | op 类 | 文件 | 说明 |
|---|---|---|---|
| SellBench | CwActionSellBenchOp | `cw_prep_sell_bench_action.py` | 卖备战席角色:drag 备战栏槽中心(`slot` = 1 基物理槽位 1-9)→ 出售区,机械执行后自上报(置 empty + 回金 + 装备回收 + 溢出分支)+ 固定等待 1s + 回执。备战与开商店两屏都能发:对局状态里当前画面是开商店时按开商店画面档取坐标,否则按备战画面档(`env` 可省)。拖拽发出后即使对局状态没记这笔也不要补拖(补拖会卖两次)。装备回收只收下面装备位的件,左上角件随角色消失。 |
| LevelUp | CwActionLevelUpOp | `cw_prep_level_up_action.py` | 买经验:按画面档「备战标识-购买经验」中心连点 `clicks` 下(缺省 1;小于 1 = 构造 op 时抛 `ValueError`,零点击),点完把光标移到空白处(防止光标悬停在等级显示区上、让识别读到错误数字)再等 1 秒;`cost`(单击价,0 或正整数;负数 = 构造 op 时抛 `ValueError`)可省,不传时取对局状态里现算的单击价;不做授权检查(击数由发出侧定);点之前先查(只读对局状态,零读屏):金币本位帧对局状态里的金币不够「单价 × 击数」总价 = 构造 op 时抛 `ValueError`(单价 = 传入 `cost` 照判,没传取现算单击价,与上报扣金同价);血本位帧(`blood_xp_mode`,购经验花血非花金)不查金币;金币读数没读到 = 入口 `round_fail` 带原因;单价恒可算,不设失读出口;两种出口都零点击、不上报、不写回执;金币写入 = 金币本位帧 op 自上报按 `cost × clicks` 直写,血本位帧上报不写金币、不置花费事件(花血不花金,血真值归观察域)。直调起点 = 货币战争-备战 或 货币战争-备战-开商店(`env` 可省)。 |
| MoveUnit | CwActionMoveUnitOp | `cw_move_unit_action.py` | 统一拖动(全域移动四元组,唯一拖动承载;旧 DeployMove/SwapDeploy 两类已随部署统一批退役):front/back/bench 任意源 → 任意目标,单坐标系(§2);拖拽语义 = 游戏规则:目标槽空 = 放置、有人 = 交换交互,执行层不判断占位、不拒、禁静默换槽;目标格是未知格时构造 op 就拒绝,见 §1「带强制参数的拒绝」;载荷槽越界(含负下标)= 构造 op 时抛 `ValueError`。拖后零落地判定 + 固定等待 2s(羁绊徽章动画窗)。站位闸门:角色只能站前排或后排、拖到另一排 = 构造 op 时抛 `ValueError`、零拖拽;上阵已满闸门:对局状态里上阵人数已达上限、备战席角色拖到场上空格(游戏放不进去,只允许和场上角色对调)= 构造 op 时抛 `ValueError`、零拖拽,上限或上阵人数没有观察读数时不拦、留给运行那一步——两道都传 `force=True` 放行。`back_slot_count` 可省,起点或终点在后排且没传时取对局状态里的后排格数读数。部署差分序消费见本节末尾「层级区别」。 |
| SellDeployed | CwActionSellDeployedOp | `cw_sell_deployed_action.py` | 卖上阵角色:drag 排槽中心 → 出售区(直接按 `(row, slot)` 排内 1 基定位),自上报(摘槽 + 回金 + 装备回收)+ 固定等待 1s + 回执。`back_slot_count` 可省,卖后排角色且没传时取对局状态里的后排格数读数。拖拽发出后不要补拖。装备回收只收下面装备位的件,左上角件随角色消失。 |
| WearEquip | CwActionWearEquipOp | `cw_wear_equip_action.py` | 穿装备单步(坐标参数化):显式起点 src_cx/src_cy(owned 格心;动作发出侧从 game state 实体坐标字段 `gs.owned_equip_xy` 取,MCP 直调按当帧 extras 传)→ 槽位拖点静态解析(row/slot + back_slot_count → 布局档 area 表,守卫三形越界 = 构造 op 时抛 `ValueError`,零截图零定位);拖后零落地判定;自上报 = 记账路径总契约首例(按坐标反查件名再写入,反查不到 = `wear_item_xy_unresolved` 拒单零写、名单缺条目 = `wear_not_in_inventory` 拒单零写,round detail 带拒单码);新鲜度 = 装备网格交替标志 `cw4_equip_xy_pending`(cw4 前缀 = 历史策略包代号的遥测键命名残留,该包已删除;置位帧产 `Obs(in_place)`,穿装与工具 aftermath 共用)+ 坐标缺席时跳过该动作、下一帧重观察的自愈双通道。骇客改件穿到 `corner_equip`,不数上限;左上角已有件时按顶替记(没有样本)。 |
| SynthesisConfirm | CwActionSynthesisConfirmOp | `cw_synthesis_confirm_action.py` | 点合成确认浮层上的 ✓ 一次:按传入坐标单击(坐标守卫 = 非负且在 1080p 画面内,否则构造 op 时抛 `ValueError`、零点击),点完光标留在按钮上等满收起等待、再把光标移到装备栏外(两段等待 = 模块常量 `COLLAPSE_WAIT_S` + 类属性 `terminal_wait`;点完立刻挪走这次点击会被游戏吞掉,实机对照手动点击光标不动;移开仍必须在下一帧读屏前——✓ 中心对着装备栏右列下一行的格子,悬停会弹出框架接不住的装备详情浮窗);零读屏零验证。零写族(上报函数住 `zero_writes.py`):不写 `synthesis_overlay`、不写装备库存——「浮层已处理」与库存真值由下一帧观察覆盖;后果声明 = 仍在备战画面。回执:op 自己写一条(取不到对局状态时不写)。终结动作。 |
| SynthesisCancel | CwActionSynthesisCancelOp | `cw_synthesis_cancel_action.py` | 与确认合成同构(点后光标留驻 ✕ 等满收起等待 3.0s 再移到装备栏外,点完立刻挪走点击会被游戏吞掉——同 ✓ 的吞点击实证;收起等待 = `COLLAPSE_WAIT_S` 两边同为 3.0,终结口等待更短 `terminal_wait`),点的是 ✕;材料不动,库存无变化。 |
| CollectOre | CwActionCollectOreOp | `cw_collect_ore_action.py` | 点晶矿:载荷 = 有序晶矿心坐标点击列(`points`,至少 1 个、至多 12 个;任何一个点不在画面档「区域-奖励」矩形内 = 构造 op 时抛 `ValueError`,一个都不点),纯机械逐个点,零读屏零排序零截断(大晶矿优先/上界挑选归决策侧 kernel `select_ore_clicks`);固定等待 2s 等飞行动画;自上报(精确摘除晶矿;晶矿获得的金币窗口期登记与摘除晶矿在上报函数内一并完成);收尾重读 = 零读屏唯一登记例外(§零读屏):上报落 bench/gold 随机态 → 出口前重读备战帧转正,读不出保随机态 + 回执注记。 |
| OpenBox | CwActionOpenBoxOp | `cw_open_box_action.py` | 开简易武装箱(终结动作,terminal_wait=1.8s;开件三类 slot 必填,None 语义已废除——现算归发出点 `entry._consumable_open_action` 单点;MCP 直调双口径任一:当帧 extras `bench.slots` kind='supply_box' 槽下标+1,或 extras `armory_boxes` 元素 `slot` 字段直传,同一物理槽位号语义):守卫上界 op 内现读备战栏槽位点击坐标表(screen_info 各槽位 area 中心点,1 基,None/越界 = 构造 op 时抛 `ValueError`、零点击)→ 点「武装箱开启位-{slot}」开启钮区单击(mouse_move 防吞点击;独立 area 族,非备战栏槽本体)→ 固定动画等待;返回主循环按 box_card 登记分发 CwScreenBoxPick 选卡。记账 = 记账路径总契约第八适用者**零写占位形态**:不写任何 game state 字段(弹窗期箱仍占席)+ box_card 登记携被点开槽 + `_decl_bottom(gs,'open_box',slots=(slot,))` 底层屏声明携槽(trigger='open_box' 挂 backend 开箱采样分派);箱体离席归 `pick_box_card` 选卡上报清槽(选卡即离席);本动作没有拒单出口(零写入路径恒 applied=True,错槽真值归全量观察实读对账)。无箱 = 发出点不产动作。 |
| OpenTome | CwActionOpenTomeOp | `cw_open_tome_action.py` | 开秘密典籍(非终结;开件三类 slot 必填,None 语义已废除——现算归发出点 `entry._consumable_open_action` 单点;MCP 直调 = 当帧 extras `bench.slots` kind='tome' 槽下标+1):守卫上界 op 内现读备战栏槽位点击坐标表(1 基,None/越界 = 构造 op 时抛 `ValueError`、零点击)→ 点「备战栏-{slot}」槽本体一次开启即弹(单击族,mouse_move 防吞点击)→ 固定动画等待;星徽四选一 overlay 经 director 环 overlay-pending 通用路径交回外循环,分发 CwScreenBookcard 接管选卡。记账 = 记账路径总契约第七适用者**零写占位形态**(与 OpenBox 同构):不写任何 game state 字段(弹窗期典籍仍占席)+ star_tome 登记携被点开槽 + `WorldDecl(trigger='open_tome', slots=(slot,))` 声明携槽(sim 无星徽弹窗呈现面、选卡拍不存在,后端据此在开件拍代清席;round data 携声明);典籍离席归 `pick_star_tome` 选卡上报清槽;零拒单出口(错槽真值归 heavy 实读对账)。 |
| OpenBookcard | CwActionOpenBookcardOp | `cw_open_bookcard_action.py` | 开书册卡(访问终结,terminal_wait=1.8;开件三类 slot 必填,None 语义已废除——现算归发出点 `entry._consumable_open_action` 单点;MCP 直调 = 当帧 extras `bench.slots` kind='bookcard' 槽下标+1):守卫上界 op 内现读备战栏槽位点击坐标表(1 基,None/越界 = 构造 op 时抛 `ValueError`、零点击)→ 点「备战栏-{slot}」槽本体单击(单击族,mouse_move 防吞点击)→ 固定动画等待;专家邀请函弹窗 = 新事实,返回主循环按画面分发 CwScreenExpertInvite 选卡。记账 = 记账路径总契约第六适用者**槽位键退化形态**(不同态件:书册卡点开即离席,开件上报直写即其离席写端,非候迁件):按槽位号直接把该槽置空(kind 'bookcard'→empty),不做身份反查;记账拒单 `bookcard_slot_missing` 进 round detail(禁补点,处置 = 重新读 game state 按新状态重派)。随附纯转移声明 WorldDecl(trigger = '',next_screen = `node_screen_now` 底层屏)。 |

**工具原子七类**(注册表 7 行同指 `CwActionToolUseOp`;参数分三类——①源槽位号 `src_slot` 七类通用(装备栏 1 基槽位号 1..15,动作发出侧从 game state 逐格读数 `gs.owned_equip_cells` 经 `owned_equip_slots_of` 取,`cw_equip_env.tool_use_params_of` 单点;MCP 直调按当帧 extras.owned_equips 传,单件会话);②equip 模式目标 = 装备栏 1 基槽位号 `slot` 1..15(双模类冶金炉/特权赋予卡才带;0 = 未传哨兵,op 构造时抛 `ValueError`;拖拽落点 = 对局状态 `owned_equip_cells` 那一格的名义格心;实机只有右列 4..9 能当落点——左列 10..15 等 T-500 查清机器拖拽问题、材料带 1..3 等实机样本,两段构造 op 即拒;左列、材料带、同格(`src_slot == slot`)三条只在实机判,模拟局不拖拽不判);③char 模式 row/slot 半固定(+ `back_slot_count` 布局档 6-9,拖点经 `row_drag_points` 静态解析,+21 权威派生式与穿装统一,后排 7-9 槽可用);守卫断言清单见 op docstring,调用方可纠正的拒绝在构造 op 时抛 `ValueError`,其余守卫断言,都零拖拽。记账 = 源与目标按槽位号取格(`owned_equip_cells`;判序:名单观察 → 源格未知格〔带 `force_unknown` = 整笔不记 `forced_unknown:consume_skipped`〕 → 源槽位读不到 → 目标格未知格 → 目标格缺元素 → 严格摘除),反查产物严格摘除、状态推导名容错;名称参数已删(七类无 item_name/char_name 字段),op 从对局状态自读名字、日志与记账同源;拒单码 = `tool_src_slot_unresolved`(源槽位那格不在读数里)/`tool_not_in_inventory`(源那件已不在名单)/`tool_target_slot_unresolved`(目标那格不在读数里或那件已不在名单)/`tool_target_unit_missing`(角色目标无单位),round detail 带码禁补拖;`target_unknown:equip<槽号>` = 源格或目标格认不出而没带强制参数,带 `force_unknown` 照常执行但整笔不记(冶金炉/特权卡/投影仪);拖拽链 = 穿装批权威链(mouse_move → 拖前固定等待 → duration 按 `TOOL_DRAG_MOVE_DURATION_S` → 拖后固定等待);新鲜度 = 装备网格交替标志 `cw4_equip_xy_pending`(穿装与工具共置位,entry 第 7 步步首检查上提 + 提前 return,置位帧零参数构造)。上报 = 机械执行直接按成功写,记账载体 = `gs.equips` 合并单笔写——消耗移除与效果同笔禁拆两笔):

| 动作类型 | 说明 |
|---|---|
| FurnaceUse | 冶金炉:equip 模式 = 单笔 `write_logic_rand` 合并写(反查产物严格摘除工具 ∧ 目标件 → 同类别采样替换;采样池 = `cw_sim_equips.furnace_reroll` 同源);char 模式 = equips rand 合并(工具端严格摘除 + 穿戴件端状态推导名容错采样)+ 行域穿戴清空。变异重铸不走获得链。只动下面装备位的件。 |
| PrivilegeCardUse | 特权赋予卡:equip 模式 = 单笔 `write_logic` 合并(源坐标反查 + 目标按槽位号取格,反查产物件名 → `privilege_counterpart` 特权名替换,前置 index 防静默空变换);char 模式 = fail-closed 零写保留证据。 |
| WrenchUse | 拆装扳手:两笔 `write_logic`——equips 合并(源键解析产物严格摘除工具 ∧ 追加目标角色全部穿戴件;源键解析不到 = `tool_src_slot_unresolved` 拒单零写)+ 行域穿戴清空;工具消耗品 −1 合并同笔。只动下面装备位的件。 |
| PrecisionWrenchUse | 精密拆装扳手:同拆装扳手两笔 logic,equips 不移除工具(无限次用不递减);源键解析不到**豁免不拒单**(无消耗笔可拒,拒单 = 物理卸装无账),evidence 注记 `tool_src_slot_unresolved` 形态。只动下面装备位的件。 |
| StaffProjectorUse | 员工投影仪:equips 反查产物严格摘除;复制走获得链 `gain_character(char,1★)`(落位→回调→3 合 1 升星);费用上限 ≤3 的前置检查按注册表现读。 |
| PerfectProjectorUse | 完美投影仪:同员工投影仪走链,无费用门。 |
| LuckyTokenUse | 好运令牌:零写入 + 保留证据行(判据现役 fail-closed 永不进准入;写入代码随判据批收敛)。 |

**转场族**:

| 动作类型 | op 类 | 文件 | 说明 |
|---|---|---|---|
| StartBattle | CwActionStartBattleOp | `cw_start_battle_action.py` | 出战单击(终结动作,点击后等 3 秒覆盖弹窗渲染与转场):按画面档「按钮-出战」中心点一下(免战形态下「跳过」钮与它同位,同一坐标)→ 自上报(免战递减内聚,跳过子态事实携带;补给节点形态上报走 supply_finish 推进)→ 回执 → 终结返回主循环重判。跳过子态从哪来:bot 路径 = 备战执行器分派前认画面形态后写 `env.skip_substate`;直调 = 读对局状态里免战牌的余量与当前节点类型。商店面板开着时直调不拦:右下角这个位置是商店开关,点一下只收起面板、不进战斗,照样按「出战已点击」上报(所以先读屏确认画面是「货币战争-备战」,开着就先调关店 op 收店、读一次屏再调,归调用方);下一节点是茶歇时点了会进茶歇,分派前的茶歇预告帧拦截与团队规模守卫见 guards.md §6。点击后弹窗归独立弹窗 op(经主循环阶段一身份分发接管),op 内零弹窗识别零收尾。 |
| OpenShop | CwActionOpenShopOp | `cw_open_shop_action.py` | 开店(终结动作):按画面档「按钮-商店开关」中心点一下 + 等待 1 秒(面板展开动画)+ 上报零写 + 回执;`env` 可省(体内不读)。直调起点 = 货币战争-备战(面板已经开着时点同一个开关是收起,调之前先确认画面);下一帧读屏认出开商店画面后牌面写进 game state。bot 路径:`cw_screen_prep._open_shop_phase` 调本 op 并读它的 round 结果(不成功 → `round_fail` 结束本次访问);模拟局不点击,向端口报一次点击源(键 = 「货币战争-备战 / 按钮-商店」,sim-design.md §3.2)。 |
| OpenTeaBreakReward | CwOpenTeaBreakReward | `cw_open_tea_break_reward.py` | 茶歇奖励页「开启」单击(不经注册表,形态同结算确认):按画面档「按钮-开启」中心点一下 → 上报 tea_break_finish 推进节点(指针为观察态才落账)→ 点后等 2 秒交回调用方;一次运行只点一下、零读屏,画面切走由下一帧读屏确认;玩家路径直调入口(一条龙路径 = `CwScreenTeaBreakReward` 的「开启」点击,同一触发器上报)。 |

**观察族**:

| 动作类型 | op 类 | 文件 | 说明 |
|---|---|---|---|
| Obs | CwActionObsOp | `cw_obs_action.py` | 重观察动作,口径由 `scope` 选(值域封闭集 = `cw_vocab.OBS_SCOPES`)。scope='in_place'(缺省)= 在当前画面原地重新观察上报,不返回主循环:执行体 = 宿主画面 op `reobserve_in_visit` 的全量观察链(heavy = 一次读全部槽位/装备/羁绊的重型识别,定义见 screen-op.md)重跑,经观察上报链直接写入 game state;零点击零拖拽;自上报 = 零写占位;非终结,执行后当前帧的观察完整度标记为 full(完整帧),决策环原地续跑;重观察时看到事件浮层 = 抛 `CwObsOverlayBail` 返回主循环重分发。scope='outer_loop' = 结束本次画面访问、返回主循环后重新观察:决策环在参数校验步骤之前分支拦截(不经本表派发、不进执行器、不写动作记录)。动作发出侧没有重观察能力 = AssertionError 显式报错(策略器 bug)。 |

**事件线 pick 族(op 类体内零决策;`env` 可省,全部可直调)**:每屏选择动作 = 一个 `CwActionPickXxxOp`,op 内 = 选中点击 → 确认点击(或点卡即选)→ 自上报 → 回执;**上报形态 = 全族一步到位**(点完确认或点卡即选后立即按成功写完整结果,不先记日志等确认再补写;确认未生效 = 代码 bug,overlay 残留由外循环按当前画面重识别重派)。确认钮一律按画面档固定坐标点(`kernel/cw_obs_core.py::area_center`,不截图找钮)。选卡点击坐标的来源按画面档有没有建档分(§1「候选点击坐标报不报,看画面档有没有建档」):补给、投资环境、投资策略三屏按 1 基 `slot` 读 game state 的坐标域(`supply_opts_xy` / `invest_env_opts_xy` / `invest_strategy_opts_xy`);遭遇按画面档「遭遇卡-其一/其二」、策划按 `obs/cw_planner_obs.py::planner_card_point`;点卡即选三件读名单域 `star_tome_opts` / `box_card_names` / `expert_invite`。参数一律是 1 基 `slot`;选中的内容(哪个角色、哪件装备、哪个分支)由上报函数按 game state 名单自取,`char_name` / `norm_item` / `norm_name` 这些名字字段降为可选日志字段。

| 动作类型 | op 类 | 文件 | 说明 |
|---|---|---|---|
| PickEncounter | CwActionPickEncounterOp | `cw_pick_encounter_action.py` | 遭遇节点选卡确认链:点遭遇卡(`slot=1` 左卡 / `slot=2` 右卡,越界 = 构造 op 时抛 `ValueError`)→ 固定等 0.8s → 「按钮-选择」确认 → 发出即写(值组装 = game state encounter payload 槽所选卡,离屏/越界保留证据不写)。 |
| PickSupply | CwActionPickSupplyOp | `cw_pick_supply_action.py` | 补给节点选卡确认链:按 `param.slot` 读坐标域 `supply_opts_xy` 点卡 → 固定等 0.6s → 按画面档点「按钮-确认」→ 立即自上报完整结果(owned 规范名 0..n 件 + 单位获得写入 + 装备后果链一口写 + 选卡时点检查);确认即节点收尾,声明见 §4 #12。目标列什么内容都没读出来(卡名行没认出类型 ∧ 无角色名 ∧ 无装备文字)时手动局构造 op 拒绝,带 `force_unknown=True` 放行(判法 = `supply_unreadable_slots`;只分不出卡名类型但装备文字读得到的列不拦)。 |
| PickPlanner | CwActionPickPlannerOp | `cw_pick_planner_action.py` | 骇入策划确认链:按 `obs/cw_planner_obs.py::planner_card_point` 取卡身下半部的选中点(避开「详情」钮)点卡 → 固定等 1.2s → 按画面档点「按钮-骇入确认」→ 确认点击后立即自上报完整结果(条件分支 rider 先行 → equip 分支入栏+后果链,同时清掉场上银狼LV.999 名下的左上角件;升费分支不碰 / upgrade 分支变换窗三态 / unknown 保留证据 / unrouted 兜底零写)。 |
| PickInvestStrategy | CwActionPickInvestOp | `cw_pick_invest_action.py` | 投资策略屏选择行(与 PickInvestEnv 两行同指一 op;传字典时 `param` 带 `__type__: CwActionPickInvestStrategyParam`):按 `param.slot` 读坐标域 `invest_strategy_opts_xy` 点卡 → 固定等 0.7s → 按画面档微距拖拽点「确认」(胶囊形按钮,静态点击不稳)→ 立即自上报 → 整支走获得链 `gain_invest_strategy`(无效载荷拒绝 → active_strategies 去重追加 → 效果登记表登记 → 效果分派)。目标卡(分组形态下整组任一张)认不出时手动局构造 op 拒绝,带 `force_unknown=True` 放行;强制时同组认得出的卡照常入账、认不出那张不记账,末道拒单见 §1「带强制参数的拒绝」第 4 条。 |
| PickInvestEnv | CwActionPickInvestOp | `cw_pick_invest_action.py` | 投资环境屏选择行(同上共 op;传字典时 `param` 带 `__type__: CwActionPickInvestEnvParam`;点卡坐标读 `invest_env_opts_xy`):上报 = `param.slot`,名字自 game state `invest_env_opts` 标准名单一源按 1 基槽位提供 → 整支走获得链 `gain_invest_env`。目标卡认不出时手动局构造 op 拒绝,带 `force_unknown=True` 放行;强制时选了哪个环境不记账(`active_env` 不写,末道拒单对所有调用方生效),状态文案写明连带后果。 |
| PickStarTome | CwActionPickStarTomeOp | `cw_pick_star_tome_action.py` | 星徽秘典(点卡即选):选中点击 + 动画等待,零确认步 → 自上报(选卡即离席清槽:消费 star_tome 登记取被点开槽 logic 清;溢出告警在场实机口径不写让实读承接、sim 口径写 empty)。目标卡认不出时手动局构造 op 拒绝,带 `force_unknown=True` 放行。 |
| PickBoxCard | CwActionPickBoxCardOp | `cw_pick_box_card_action.py` | 武装箱(点卡即选):同上形态;自上报 = 选卡即离席清槽(box_card 登记槽,同上口径)。目标卡认不出时手动局构造 op 拒绝,带 `force_unknown=True` 放行。 |
| PickExpertInvite | CwActionPickExpertInviteOp | `cw_pick_expert_invite_action.py` | 专家邀请函(点卡即选):`slot=0` = 现金为王(点「卡-现金为王」区),`1..4` = 候选卡槽(点击坐标读对局状态 `expert_invite` 的 `cash_point` / `card_points`)。目标卡认不出时手动局构造 op 拒绝,带 `force_unknown=True` 放行(现金为王不涉及,不拦)。 |
| PickChimera | CwActionPickChimeraOp | `cw_pick_chimera_action.py` | 奇兽花园选择(选中 → 确认):读对局状态 `chimera_selected`,已有选中卡就不再点卡(防反选),没选中才按 `param.slot` 读 `chimera_opts[slot-1].xy` 点卡 → 等 0.6 秒 → 按画面档点「按钮-确认选择」→ 等待 0.9 秒 → 自上报零写 + 回执。 |
| PickModule | CwActionPickModuleOp | `cw_pick_module_action.py` | 机心巧匠改装(单选 → 确认):读对局状态 `machinist_module_selected_slot`,目标卡已是选中卡就不再点卡,否则按 `machinist_module_opts[slot-1].xy` 点卡 → 等待 → 按画面档点「按钮-确认选择」→ 自上报(按卡面角标价格扣金币)+ 回执。 |
| SetDancePartners | CwActionSetDancePartnersOp | `cw_set_dance_partners_action.py` | 梦境交织共舞(多选确认,不属 pick 族单选形态):按 `param.slots`(严格升序、互不重复、0~2 个)逐个点还没带「已选择」标记的候选(已带的跳过不点;全部已带或长度 0 = 只确认)→ 等待 → 按画面档点「按钮-确认选择」→ 自上报零写 + 回执。 |
| PickAura | CwActionPickAura | `cw_pick_aura_action.py` | 选主角光环:读对局状态 `aura_selected_slot`(= 目标卡位就不点卡;读数读不出右卡,目标正是已选中的右卡时会点一下把它取消、这一次确认点不动,重调即选中)→ 按画面档点光环卡 → 把 `row`/`slot` 指的角色预览卡拖进中央主角槽(拖拽时序 = `prep_actions` 统一口径)→ 微距拖拽点「确认」(胶囊形按钮)→ 等 3 秒 → 自上报(`chosen_aura` / `aura_slot` 立即写入;上报前的旧值随运行结果 `data['prev']` 回传,`block=True` 调用才拿得到)+ 回执。光环名单缺席 = 带原因失败零点击(先读主角光环选择画面);卡位/排/槽位越界 = 构造 op 时抛 `ValueError`。两个强制参数各管一件事:目标角色那一格认不出传 `force_unknown`(先例语义),光环卡的名字认不出传 `force_card_unknown`(手动局构造 op 拒绝;强制时 `chosen_aura` 不写、旧名字作废,末道拒单对所有调用方生效)。认不出那张卡的点击点(卡区中心)还没实机验证过,实机里带 `force_card_unknown` 也以「坐标未就绪」失败、零点击(实机验证通过后放宽)。确认后替换确认弹窗由画面 op `CwScreenAuraReplaceConfirm` 处理,本 op 不看它。 |
| RefreshChimera | CwActionRefreshChimera | `cw_refresh_chimera_action.py` | 刷新奇兽花园候选(终结动作,画面 op `CwScreenChimeraSelect` 派发):点之前读对局状态里的刷新余量——没读到(画面上没有刷新区,或还没读过这一屏)= 带原因失败;读到了但已用完 = 构造 op 时抛 `ValueError`;两种都零点击不写回执。通过后按画面档点「按钮-刷新」→ 等 1.5 秒 → 自上报零写 + 回执。 |
| PickHireLetter | CwActionPickHireLetter | `cw_pick_hire_letter_action.py` | 聘用书选择弹窗选卡(点卡即选,agent 直调专用,bot 不发):入口先按画面档识别标志判定画面——不在聘用书选择画面 = 带原因失败、零点击(点选不可逆,弹窗没有关闭按钮必须选一张,错画面点击没有回头路;动作 op 族「入口不做画面级判定」的唯一登记例外);卡位越界 / 不是整数 = 构造 op 时抛 `ValueError`(`slot` 1-4)。通过后按画面档点「候选卡-slot」→ 等 1.5 秒 → 自上报零写 + 回执。对局状态没有这一屏的字段(读数只在 `analyze_screen` extras),选卡结果归下一帧读屏对账。 |
| BuyTrainShopCard | CwActionBuyTrainShopCard | `cw_buy_train_shop_card_action.py` | 买一张开拓商店商品(点卡即买):`param.slot`(商品槽 1-4)→ 按画面档「商品卡-slot」中心点一下 → 等 1.2 秒 → 自上报零写 + 回执。名单未就绪 / 该槽是「全部刷新」卡或认不出 / 面板是中央展示卡形态 = 失败零点击;认不出的拒绝现役就对所有调用方生效,带 `force_unknown=True` 放行。 |
| RefreshTrainShop | CwActionRefreshTrainShop | `cw_refresh_train_shop_action.py` | 刷新开拓商店商品池:`param.slot`(「全部刷新」卡所在槽 1-4)→ 按画面档「商品卡-slot」中心点一下 → 等 1.2 秒 → 自上报零写 + 回执。名单未就绪 / 该槽不是刷新卡 / 展示卡形态 = 失败零点击。它依赖卡的身份(必须确认那一格就是「全部刷新」卡才发),那一格认不出时自己失败,不吃默认拒绝也不带强制参数。 |

**层级区别(动作域之外的组合壳/画面 op,不进注册表)**:

- `_open_shop_phase`(`cw_screen_prep.py`):开店编排——派发开店动作 op `CwActionOpenShopOp` 并读它的 round 结果(不成功 → `round_fail` 结束本次访问),面板展开后 `visit_open_shop` 商店画面 op 直驱;动作的回执由动作 op 自己写,这里不写。
- `PrepActionExecutor`(`prep_actions.py`):备战域执行器——分派备战动作 op、组装 `PrepExecEnv`(定义处);备战决策环对非终结动作读动作 op 交回的 round 结果,不成功以 `round_fail` 结束本次访问;分派出战前用宿主当轮截图认画面形态(茶歇预告帧不分派、免战帧带跳过子态)。
- 部署 = 备战决策环的动作(旧「部署画面 op」已删除):统一部署搜索算出目标上场阵容(`deploy_search.search_deploy_target`,经 `mandate.select_deployment` 定型接口)→ 差分执行器生成动作序列(`deploy_diff.deploy_diff_target_actions`)→ `CwActionMoveUnitOp` 机械拖拽 → 自上报;差分序 = 换星直卖 → 缺位者上场(目标槽被占 = 交换)→ 错位者排位修正 → 多余者下场;计划执行期 = 逐个拖动把计划落到场上,拖动与重观察交替(每发一个统一拖动后下一帧发 `Obs(in_place)` 环内重观察对账,连续 2 次无进展 = 级联卡死 → 计划失败出口);新鲜度守卫 = 下场/交换步涉及本帧刚买件跳过挂起(卖出不拦)。

## 6. 画面 op × 支持的动作 op

> 「支持」= 该画面的策略决策环可产出的动作类型(发出域视角的分组索引;逐动作执行面见 §5)。零策略动作的画面 op(战斗等待/下一步/位面过渡/BOSS 简报/武装箱说明弹窗/阿哈装备选择等固定流程屏)不入表,形态见 [screen-op.md](screen-op.md)。
> **能力面 vs 策略面**:本表按能力面记(画面机制上可做的动作全集);策略面(某策略实际会做的子集)收缩只改决策入口的提案集——动作类型/注册表/上报函数族不随策略收缩删除,被策略弃用的动作在表内保留不删行。

| 画面 op | 文件(`operations/cw_screen/`) | 动作类型集 |
|---|---|---|
| 备战 CwScreenPrep | `cw_screen_prep.py` | SellBench / LevelUp / MoveUnit / SellDeployed / WearEquip / CollectOre / OpenBox / OpenTome / OpenBookcard / 工具七类(见 §5)/ SynthesisConfirm / SynthesisCancel(合成确认浮层处置,经优先分支消费)/ StartBattle(补给节点形态上报走 supply_finish)/ OpenShop / Obs(in_place;outer_loop 分支拦截不派发) |
| 商店访问 CwScreenShop | `cw_screen_shop.py` | BuyCard / RefreshShop / CloseShop |
| 遭遇 CwScreenEncounter | `cw_screen_encounter.py` | PickEncounter + 刷新链(RefreshNodeOptions,不经注册表) |
| 补给 CwScreenSupplyNode | `cw_screen_supply_node.py` | PickSupply + 刷新链(RefreshSupply,不经注册表) |
| 投资策略屏 CwScreenInvestStrategy | `cw_screen_invest_strategy.py` | PickInvestStrategy + 逐卡刷新(RefreshInvestCards,不经注册表) |
| 投资环境屏 CwScreenInvestEnv | `cw_screen_invest_env.py` | PickInvestEnv |
| 策划 CwScreenYinLang | `cw_screen_yinlang.py` | PickPlanner |
| 星徽四选一 CwScreenBookcard | `cw_screen_bookcard.py` | PickStarTome |
| 武装箱四选一 CwScreenBoxPick | `cw_screen_box_pick.py` | PickBoxCard |
| 专家邀请函 CwScreenExpertInvite | `cw_screen_expert_invite.py` | PickExpertInvite |
| 梦境交织共舞 CwScreenDreamInterweaveSelect | `cw_screen_dream_dance_select.py` | SetDancePartners(多选确认形态——一次动作内点 0~2 张候选卡 + 确认,不在 pick 族单选形态;共舞弹窗为强制模态,经阶段一身份分发接管) |
| 奇兽花园选择 CwScreenChimeraSelect | `cw_screen_chimera_select.py` | PickChimera(选中 → 确认)+ RefreshChimera(注册表内的动作 op,守「刷新即终结」;画面 op 读它的 round 结果,不成功 → `round_fail`) |
| 机心巧匠改装 CwScreenMachinistModuleSelect | `cw_screen_machinist_module_select.py` | PickModule(单选 → 确认) |
| 主角光环选择 CwScreenAuraSelect | `cw_screen_aura_select.py` | PickAura(画面 op 的动作节点调它并读结果;判效节点看到替换确认弹窗在场 → `round_success` 交回主循环,由 `CwScreenAuraReplaceConfirm` 接管) |

注册表外的执行体(不经 `cw_action_registry.py` 派发):三个刷新建议动作(RefreshNodeOptions / RefreshSupply / RefreshInvestCards)走各画面 op 内置刷新链(§2,刷新即终结);结算确认 `CwOpSettleConfirm`(`operations/cw_op/cw_op_settle_confirm.py`,上报 settle_confirm 推进节点)住结算画面,非策略决策环产物;茶歇开启 `CwOpenTeaBreakReward`(`operations/cw_op/cw_open_tea_break_reward.py`,上报 tea_break_finish 推进节点)住茶歇奖励画面,同形态非策略决策环产物。

**推进类步骤做成哪一种**。推进类步骤 = 点一个位置固定的东西,点完游戏自己把流程往前推,这一步不带选择。按下面选实现:

- 一条龙点了以后要记账的:用带记账的动作 op,已有的可直调(例:结算「继续挑战」= `CwOpSettleConfirm`)。
- 不记账、静态点击点得动的:机械操作 `CwClickScreenArea`,画面档给按钮建区域。
- 不记账、按钮是实测对静态点击免疫的胶囊按钮:机械操作 `CwCapsuleDragClick`。
- 不记账、但点之前要先认画面子态(点错会买到别的东西)、或点完要看到证据才算数的:另做专用机械操作,入口认子态、点完复查(先例:开拓商店首开解锁 `CwUnlockTrainShop`)。
- 目标画面只有一个、跳转关系已建的:现成的 MCP `goto_screen` 已覆盖,不新做。
- 一条龙自己也不点的:判不做。

机械操作(不是动作 op,不记账、不写回执)的清单见 SKILL.md §1.4。
