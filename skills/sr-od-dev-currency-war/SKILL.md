---
name: sr-od-dev-currency-war
description: 当在 StarRailOneDragon 仓库开发/维护/自主推进货币战争(Currency War,app_id `currency_war`)自动化时用——改策略代码、判读遥测与对局数据、单局深度复盘/复盘模板维护、跑实机局、修运行 bug、迭代算法、维护 CW 文档、给装备加字段或基础名称、从攻略帖写阵容攻略(挑帖、生成细读文件、派子 agent 细读、整篇独立审查)、按实机反馈优化与 review 阵容攻略都算,即使没明说。凡是碰 `src/sr_od/application/currency_war/`、`docs/*/currency_war/`、cw_sim 模拟、CW 遥测判读的工作都用本 skill。新玩法从零搭建走 od-dev-write-application,通用任务待办/钩子/画面建档走对应 od-dev-* skill,本 skill 只管已存在的货币战争。
---

# 货币战争开发·维护·自主推进

> 读者 = 无会话历史的干净智能体。本 skill 是 CW 的操作手册:先建立代码架构认知(§1),再按当次任务定位主场与该走的门,门指向各域 references 的主线——没走完主线不算完成。正文只留每轮要锚定的判据;细则按节下沉 `references/`(按需读)。

## 1. 代码架构(先建立整体认知)

图 A 术语:game state 每字段三态——**观察态**(实读值)/ **逻辑态**(动作执行后按游戏规则推算的预期值)/ **未观察**;**帧** = 一次截取画面并做一轮决策的时点;**对账** = 推算的预期值与下一帧实读逐项比对,对不上 = 有 bug。

### 1.1 一局怎么跑(图 A:主数据流)

```text
                 ┌───────────────────────────────────────┐
                 │ 入口编排层                             │
                 │ currency_war_app  应用组装·单跑道     │
                 │ cw_entry/*   入局·恢复·位面情报      │
                 │ cw_loop      对局循环·看门狗·重派防线│
                 └───────────────────────────────────────┘
                                      │ 按节点类型分发画面 op
                                      ▼
┌──────────────────────────────────────────────────────────────────────┐
│ 画面 op 层(operations/cw_screen,一画面一 op;自身也是循环)             │
│ 每轮四步:观察(读屏+上报)→决策(调策略器)→执行(调动作 op)→上报       │
│ 画面族:备战·商店·战斗等待·伙伴·遭遇·投资·补给·结算·位面·弹窗 │
│                                                                       │
│ 观察解析工具箱(obs/,一屏一解析器):                                    │
│ 备战读数·节点选项·结算·简报·商店账目·角色SIFT·多源仲裁·恢复锁…│
│ recognizers/* 读数实现与 MCP agent 共用(双消费面,见图 B)              │
└──────────────────────────────────────────────────────────────────────┘
        ┬                                                 ┬
          ① 观察态上报(观察边界)                                     ③ 调动作 op 执行
        ▼                                                 │
┌───────────────────────────────┐                         │
│ game state 内核(kernel/)       │                          │
│ GameState(game state)          │                            │
│ (观察态/逻辑态/未观察 三态)    │                                   │
│ apply_* 单一转移函数族         │                               │
│ cw_reconcile 观察边界对账·锚定│                                 │
│ 领域模型族(经济/阵容/意向/     │                                   │
│ 事件/装备/合成/注册表…)       │                                  │
└──┬────────────┬───────────────┘                         │
   │             ▼ ② 策略消费口(唯一)                            │
   │             ┌──────────────────────────────────┐     │
   │             │ 策略层(strategies/impl/mandate_v1)│       │
   │             │ 读 game state、产出动作提案;      │            │
   │             │ 判据 criteria/状态函数 statefn/   │          │
   │             │ 跨段状态记忆 mandate_state        │          │
   │             └───────────────┬──────────────────┘     │
   │                             │                        │
   │                             │ ③ 动作提案                 │
   │                             │                        │
   │                             │                        │
   │ ④ 动作上报(apply_* 直写)          ▼                        ▼
   └───────────────────────────────►┌───────────────────────────────┐
                                    │ 动作 op 层(operations/cw_op)   │
                                    │ 域耦合执行器(领域 param+env):  │
                                    │ 买/卖/升/刷/关店/开卡/装备/编排│
                                    └───────────────────────────────┘
                                    │ ⑤ 执行(点击/拖拽)
                                                    ▼
                                    ┌───────────────┐
                                    │ 环境:真机画面 /│
                                    │ sim 模拟画面   │
                                    └───────────────┘
画面变化 → 回到画面 op ①(再观察),循环到局终
```

**逐线读图**(重建拓扑以此表为准,图为辅助):

| 线 | 起点 → 终点 | 语义 |
|---|---|---|
| 分发 | cw_loop → 画面 op | 对局主循环按当前节点类型(遭遇/商店/投资/补给…)派发对应画面 op(一画面一 op) |
| ① | 画面 op → game state | 读屏解析(经 obs/),把实读值写进观察态 |
| ② | game state → 策略层 | 策略唯一消费口:策略只读 game state,不读屏、不点鼠标 |
| ③ | 策略层 → 画面 op → 动作 op | 策略产出动作提案交画面 op;画面 op 调用动作 op 执行 |
| ④ | 动作 op → game state | 动作上报:经 apply_* 函数族写入逻辑态;动作 op 不自己记账 |
| ⑤ | 动作 op → 环境 | 执行点击/拖拽,作用于真机画面或 sim 模拟画面;MCP agent 也可直接调动作 op(§1.4) |
| 回环 | 环境 → 画面 op | 画面变化后再观察,循环到局终 |

### 1.2 各层职责

| 层 | 位置 | 职责 |
|---|---|---|
| 入口编排 | `currency_war_app` / `operations/cw_entry` / `cw_loop` | 应用组装、入局与中断局的恢复接管、对局主循环与看门狗 |
| 画面 op | `operations/cw_screen`(一画面一 op) | 该画面的识别、交互、观察上报、调动作 op;自身是「观察→决策→执行→上报」循环 |
| 动作 op | `operations/cw_op` | 动作提案的执行器:理解动作语义(带领域参数),执行、上报并写回执;可被 MCP agent 直接调用 |
| 策略 | `strategies/impl/mandate_v1` | 读 game state、产出动作提案;量化判据(criteria)与状态函数(statefn) |
| 内核 | `kernel/` | GameState(game state)+ 经济/阵容/装备等领域纯函数 |
| 观察 | `obs/`(一屏一解析器 + `recognizers/`) | 读屏解析;`analyze_screen` 经画面观察器或识别器读它(§1.4) |
| 数据 | `data/` | 注册表(角色/羁绊/装备/投资/主角光环/敌情),官方 API 口径镜像 |
| 模拟 | `sim/` | 单局模拟器,充当游戏后端:只模拟环境,不评判策略 |
| 遥测 | `telemetry/` | run 生命周期、状态流水、对局档案 |
| 知识 | `knowledge/` | 引擎与阵容线的事实常量(玩法知识的代码消费形态) |

### 1.3 铁律(改代码前必须成立的不变量)

- game state 是局内状态唯一容器,每字段三态:观察态 / 逻辑态 / 未观察;
- 逻辑态写入独占:只有 `apply_*` 函数族写(动作 op 只上报动作);
- 策略消费口唯一:策略器只从 game state 读;
- 对账只在观察边界(`cw_reconcile`):推算预期 vs 下一帧实读,对不上 = 有 bug;
- sim 局与实机局跑同一套循环/op/策略,只换环境;
- 决策控制分层:凡控制「该不该做某动作」的判断(策略级开关、动作许可、花钱限制、取值范围过滤)必须在策略侧实现——流程侧(外循环/画面 op/动作执行)禁止任何形式的决策拦截判断,合法判断仅限画面识别与路由、防 bug 守卫断言、调用方可纠正的拒绝(动作 op 构造时抛 `ValueError` 带原因,`references/flow/action-op.md` §1「校验落点契约」)、失败治理与停机;流程侧出现「需要判断该不该放某个动作过」= 分层错误,修法 = 迁策略侧。
- **推进口径 = 能做多少做多少(暂行口径)**:货币战争的自动化程序(bot)整体实现难度太高。流程侧(外循环/画面 op/动作执行)、策略侧、sim 三块都不要求做全,按「能做多少做多少」推进。
  - 做得动的照常做。
  - 做不动的部分不硬上大工程。做不动的部分登记下来,留着以后做:流程侧和策略侧做不动的,登记进待跟进事项(§3 单一源地图「待跟进事项」行)。sim 缺的机制按 §2 分诊表「改 sim 后端 / 加观察生成器 / 端口与声明契约」那一行读 sim 设计文档,登记进文档里的未建模申报清单。
  - 已经能跑的部分照常维护:出 bug 就修,游戏版本更新照常适配。
  - 这条是暂行口径:用户发话解除以前一直照此执行。
- **没有策略设计的决策点 = 固定取一个合法值(暂行口径)**:策略侧还没有设计判据的决策点(例:主角光环选哪张卡、给哪个角色;替换确认弹窗点确认还是取消),不写默认实现。默认实现 = 没有设计依据、先编一套像样的判断逻辑顶着。
  - 代码里已有的实现留在原位置。
  - 写新代码时遇到这种决策点,固定取一个合法值。固定取值就地写在用到它的流程侧代码里:画面 op(`operations/cw_screen`)或动作 op(`operations/cw_op`)。不迁到策略侧,也不新开策略接口。
  - 代码注释写明「没有策略设计,固定取值」。以这条注释为记,不另登记进待跟进事项。
  - 固定取值不是判断,不算违反「决策控制分层」铁律。
  - 要改成真判断,先有策略设计(走 §2 分诊表「改策略 / 迭代算法」那一行),设计有了再把固定取值换掉。
  - 这条是暂行口径:用户发话解除以前一直照此执行。
- **一条龙遇选择局面的通用约定(暂行口径)**:一条龙遇到必须做选择的局面,先随便选一个合法的;只有一种选择的,直接写死,注释写明「只有一种选择,写死」。有多种合法取值而策略侧还没有设计判据的,按上一条「固定取一个合法值」标记与处置。两者都不是策略判断,不算违反「决策控制分层」铁律;要换成真判断,同样先有策略设计(先例:开拓商店首开展示卡只有解锁一条路,主循环写死派 `CwUnlockTrainShop`,见 `references/flow/loop.md` §2)。
  - 这条是暂行口径:用户发话解除以前一直照此执行。
- 识别的底层是同一套代码,它管上报对局状态;MCP 的 `analyze_screen` 和 bot 的画面 op 只是调用方不同(做法见 §1.4)。所有画面都要这样统一。

### 1.4 双消费面(图 B):一条龙与 MCP agent 共用底层件

extras = `analyze_screen` 对已建档画面的结构化读数扩展(工具返回的 extras 字段);state_sync = 它这一次写对局状态的结果(写没写进去、不能用时的原因)。

每个画面识别什么、返回什么,以它的识别范围为准,范围外的键不返回。范围内的键这一帧没读到时给 `None`,一条龙用的值照旧(条文在 `flow/screen-op.md` §2)。

```text
               analyze_screen:extras 读数 + state_sync 回执
┌────────────┐                            ┌────────────────────┐
│ MCP agent   │  ────────────────────────►│ 画面观察器(observers) │
│ (经项目 MCP)│                              │ (都与画面 op 观察同源)│
└────────────┘   run_operation:直调         └────────────────────┘
                 ─────────►┌──────────────────┐
                           │ 动作 op(cw_op/*)  │
                           │ (可直调·零读屏)     │
                           └──────────────────┘
回环:agent 执行后读运行结果,再 analyze_screen 观察对账(点击生效与否由调用方验证)
```

- **动作 op 可直调**:全部执行型动作 op(`operations/cw_op/`,清单见 [references/flow/action-op.md](references/flow/action-op.md) §5)都能被 MCP `run_operation` 直接运行:两参构造 `(ctx, param)`,不传执行环境 `env`;参数只用 JSON 简单类型(参数类是联合类型时——七件工具、投资环境/投资策略——字典带 `__type__` 写明参数类名)。agent 直调时自己就是调用方,三条纪律不变:**零效果验证**(点完不验证,对账归调用方下一帧观察)、**零决策**(买哪张/选哪个/何时做归调用方,槽位/坐标/次数全为参数)、**零读屏**(坐标从画面档静态解析、参数或对局状态取,动作 op 不截图,见 action-op.md §1)。agent 直调的做法:调用前 `analyze_screen` 认出画面(动作 op 要的候选名单、点击坐标由这次读屏写进对局状态)→ `run_operation` → `get_run_status` 读结果 → 再读屏对账。四件不是动作 op、但同样是 agent 可直接调的机械操作:`CwCapsuleDragClick`(`operations/cw_entry/`,胶囊按钮的微距拖拽点击)、`CwUseChimeraItemOnBanner`(`operations/cw_screen/`,把奇美拉道具拖到奇兽花园横幅上)、`CwFeedPhainon`(`operations/cw_screen/`,把一个角色拖到白厄身上、停住再松手,转化为火种)与 `CwUnlockTrainShop`(`operations/cw_screen/`,点开拓商店面板中央的展示卡解锁回四槽形态:入口先认面板形态,不是展示卡形态拒绝不点;一条龙主循环遇展示卡形态也自动派它,分发见 `references/flow/loop.md` §2)——不记账、不写回执,agent 调它们前后自己读屏。
- **参数面与读数位置口径规范（全部动作 op 参数与画面读数的规范形态）**:
  - **统一编号规则**：所有按位置指东西的读数字段与 MCP 工具参数一律从 **1** 数（数组第 1 个元素的 `slot = 1`，空格也带 `slot`）；读数列表元素自带 `slot` 字段，不让调用方数数组下标，也不拆成「名字数组 + 坐标数组」平行数组；元素内点击坐标统一叫 `cx`/`cy`（1080p 整数）；MCP 工具参数名与读数同名同基、零换算透传:单选用 `slot`,多选用 `slots`,拖动角色用 `src_domain`/`src_slot`/`dst_domain`/`dst_slot`,选主角光环的光环卡位用 `aura_card_slot`。新写读数通过 `obs/cw_slot_schema.py`（`indexed_item` / `indexed_point_item`）构造，靠结构本身保证不漏 `slot`，禁写扫源码做断言的守门测试。
  - ①固定槽位/固定网格:传 1 基 `slot`——商店牌 1..5、开拓商店 1..4、备战栏 1..9、前排 1..4、装备栏 1..15（按填充序：1..3 材料带右→左，4..9 装备区右列上→下，10..15 左列上→下；装备栏与格子记法 `(列, 行)` 的对应：列从右往左数、行从上到下数、都从 1 起，slot 1..3 = 行 1 的列 1..3，slot 4..9 = 列 1 的行 2..7，slot 10..15 = 列 2 的行 2..7；记法详见玩家 skill「货币战争-备战」画面卡 §2.6），坐标由动作 op 按 screen_info 建档直算
  - ②布局随局变化的槽位:传 1 基 `slot`——后排槽数 6/7/8/9 随部署上限与等级的差变化,格数在 game state `back_layout`,动作 op 自己取;调用方不传格数
  - ③动态元素:显式传 (cx,cy) + 语义参数(如确认/取消)——仅限位置随局浮动、坐标无法由槽位号换算的目标(晶矿、合成浮层钮),坐标来自调用方当帧读数(MCP extras 读数或 game state)
  - 名称字段(装备名/角色名)= 语义参数:可选传入,不参与定位与校验,仅决定 op 日志内容
  - 执行路径读 game state 只限登记过的用途,不读它做决策:①按下标换算坐标所需的布局数据(后台格数、横幅位移);②自上报记账(点完即写);③当屏哪张卡已被选中(选奇美拉、选机心模组、选主角光环三个动作 op——目标卡已选中就不再点卡,再点会反选);④两屏都能做的动作,回执里写哪个画面名(卖备战席、买经验:看对局状态里的当前画面是不是开商店);⑤买经验的单击价(参数没传 `cost` 时现算);⑥选主角光环上报前的旧值(随运行结果 `data['prev']` 回传,给取消替换时回滚用);⑦回执 `detail` 里写当帧候选的名字;⑧拖角色的站位闸门(角色只能站前排或后排、拖到另一排又没传 `force` = 构造 op 时抛 `ValueError`);⑨直调出战时判免战跳过形态(对局状态里免战牌在场且本节点可跳过 → 点的是「跳过」);⑩目标格子是不是未知格(卖、拖、穿装备、用工具、开件、选主角光环这些动作 op,和拖角色给白厄转化的 `CwFeedPhainon`——对局状态里那一格是未知格时构造 op 就拒绝,不让对认不出的东西做动作;调用方带了强制执行参数 `force_unknown` 时不拒,写法见 `references/flow/action-op.md` §1「带强制参数的拒绝」);⑪刷新商店以前查金币够不够刷价(刷新商店动作 op:要花金币而对局状态里的金币不够刷价时构造 op 就拒绝;有免费刷新次数时不查,金币读数没读到时带原因失败);⑫买牌以前查金币够不够买下这一下要买的牌(买牌动作 op:对局状态里的金币少于「牌价 × 这一下要买的张数」时构造 op 就拒绝,备战席满时张数按 `merge_buy_k` 算;牌价或金币读数没读到时带原因失败);⑬买经验以前查金币够不够买经验(买经验动作 op:金币本位帧对局状态里的金币不够「单价 × 击数」总价时构造 op 就拒绝,血本位帧不查,金币读数没读到时带原因失败)。参数缺失 = 参数校验显式报错(禁静默兜底);取不到布局数据(没有对局上下文、横幅位移未读到)同样显式报错
  - 坐标新鲜度纪律归调用方:op 纯机械不做落点前校验(目标格是不是未知格的检查除外,见 `references/flow/action-op.md` §1「带强制参数的拒绝」);坐标须来自当帧读数,读完即用
  - 参数 dataclass 统一补 `from_dict`(run_operation JSON 通道构造要求);配套的 game state 给实体记录定位信息(下标或坐标,按实体归属的参数分类,策略层从 game state 取定位传参的前提)
  - 迁移按 op 切迭代(每 op 所有牵涉面一次改净),流程 = 设计→review→实施→review 四角色子代理流水线;设计稿归 CW 设计文档区 changes/ 迭代目录
- **画面读数的入口**(在 `analyze_screen` 精准命中画面后自动调,按画面名查表):
  - 画面观察器(公共包基类 `ScreenObserver`,扫描器 `backend/screen_observer_scan.py`):读画面并写对局状态,交回读数(`extras`)和回执(`state_sync`,写明状态写没写进去、不能用时的原因)。货币战争备战家族五个画面(备战、免战、选择主角、茶歇预告、开商店)登记的是它——底层函数是 `operations/cw_screen/cw_screen_prep_observer.py::observe_prep_screen`,bot 的画面 op 和 MCP 的 `analyze_screen` 调的都是它;它先调 `obs/cw_observe_full.py::read_prep_frame` 认一遍,再按认到的读数写对局状态。
  - 货币战争里带读数的画面现在登记的全部是画面观察器(简报、投资环境、投资策略、结算、开拓商店、位面详情原先是画面识别器——公共包基类 `ScreenRecognizer`,只交回读数、不写状态——已全部统一成观察器)。别再往画面识别器里加读法;新画面的读数一律做成画面观察器。

### 1.5 影响面申报要对照的三样

迭代设计写 landing 影响面申报、对抗和 review 查申报,都按这三样对:

- **核心面(策略面)**:`strategies/`(策略行为、量化判据与状态函数),加「决策控制分层」铁律那一面(流程侧出现决策闸门 = 分层错误,判据见 §1.3 铁律)。画面、流程任务的改动不得触碰策略行为模块(评分、权重、搜索、选择);局内状态对象(GameState)的字段定义不算核心面。
- **共享资产**:`kernel/cw_vocab.py` 词表;`data/` 全部注册表;`knowledge/` 事实常量;screen_info 的 `currency_war_*.yml`、`cw_*.yml` 画面档与 `_od_merged.yml` 合并缓存;模板资产 `assets/template/` 根级 cw_ 前缀模板目录(currency_war 类目已退役上移;装备库 equip_legacy、equip_plaza 暂留该类目);立绘库、首领头像库(cw_character_avatar、cw_boss_avatar)。动到其中任一项,申报按共享资产层申报。
- **重启标记**:改 `src/sr_od/` 运行时代码的迭代,申报的共享资源面必带重启标记;模板文件的改动不带(标记只管运行时代码)。

## 2. 入口分诊(按当次任务定位;「门」=该任务的硬判据)

| 当次任务 | 主节(门) | 细则 |
|---|---|---|
| 改策略 / 迭代算法 | strategy-work 按流水线走:改前(判读上局→读文档→定位→设计)→开关落地→验证→单帧测试 | strategy-work |
| 改外循环(分发路由/轮次推进/循环结构/停机遥测钩子) | 改前必读 [references/flow/loop.md](references/flow/loop.md)(两阶段身份分发/备战进入序/循环上限规范;新增画面三处缺一不可 = 建档+处理器分支+CW_DISPATCH_SCREENS 登记) | flow/loop |
| 改画面 op / 观察解析(obs) | 改前必读 [references/flow/screen-op.md](references/flow/screen-op.md)(职责四段·node=1+N+策略器按需/唯一读屏点/观察上报;完整细则在 docs screens/,后续批次迁) | flow/screen-op |
| 改动作 op(cw_op)/ 上报函数族 | 改前必读 [references/flow/action-op.md](references/flow/action-op.md)(规范集:零验证/零重试/点完即写/零读屏/一动作一文件/坐标契约/直调形态;全量清单与转移声明表) | flow/action-op |
| 改入口链 / 退出链 / 弹窗守卫族 | 改前必读 [references/flow/entry-exit.md](references/flow/entry-exit.md)(三层结构/退出分发序/A 类名单与停机位同源契约) | flow/entry-exit |
| 改守卫 / 停机 / 降级链 | 改前必读 [references/flow/guards.md](references/flow/guards.md)(重派上限/未知兜底/停机处理流程/降级链表) | flow/guards |
| 改策略契约面 / 状态分离(session/StrategyState/GameState 分工) | 改前必读 [references/flow/strategy-contract.md](references/flow/strategy-contract.md)(四身份分离/17 接口/三条契约) | flow/strategy-contract |
| 判读一局 / 跨局对照 | telemetry-reading「判读流程」(步骤0=先定标准:当期目标行判据) | telemetry-reading |
| 单局深度复盘 / 复盘模板修订 | match-review(粒度=外层循环画面op调用序,报告按画面章组织:0 观察+动作节+策略评价;判定尺=玩法文档+既有规范,算法自洽≠合格;产出含算法缺陷候选清单,落点=报告文末复盘者附加) | match-review |
| 起局 / 停局 / 监控 / 残局清理 | runtime-ops「启动与重启+局间交接序」 | runtime-ops |
| sim 批量 / A/B / 压测 / 改 sim 基建 | sim-testing「找问题三步+边界」(A/B 归 strategy-work「验证」) | sim-testing |
| 阵容知识提炼 / 修订 / 版本重跑 | compo-knowledge(证据三层;先读再动) | compo-knowledge |
| 从攻略帖写阵容攻略 / 重写阵容攻略(圈定要细读的帖、出材料、派子 agent 细读、改正稿) | 改前必读 [references/写阵容攻略的流程.md](references/写阵容攻略的流程.md)(只给派活的人看:圈定要细读的帖、出材料、派活和看进度、子 agent 交回以后怎么办、反馈怎么处理、写的先后;派写稿子 agent 时复制 [细读任务书模板](references/任务书模板-细读攻略帖写阵容攻略.md);整篇审查正稿时复制 [审查任务书模板](references/任务书模板-审查阵容攻略.md);攻略成品长什么样在玩家 skill `sr-od-currency-war` 的 `design/阵容攻略怎么写.md`) | 写阵容攻略的流程 |
| 定过渡阵容(赛季开始或版本更新、写阵容攻略以前:先定下位面 1 有哪几种过渡阵容、哪些算直通线) | 改前必读 [references/定过渡阵容的流程.md](references/定过渡阵容的流程.md)(查记录里有什么、列候选、数帖、读作者说明、每种写四件事、排序定名单;脚本 `scripts/plaza_opening_scan.py`;这个赛季的配置和结论在赛季文件夹的 `过渡阵容/`) | 定过渡阵容的流程 |
| 阵容定义字段设计(Comp schema 新增/修订/评审) | comp-definition(两条定谳:①不抄攻略三阶段,按终局形态定义,时间过程归策略机制层;②角色靠深入游戏理解逐个敲定(统计只给候选),两层分离=文档层完全理解/实现层策略消费最小集;字段准入五判据;先读再动) | comp-definition |
| 游戏版本更新(CW 侧适配) | version-update 清单(判型/各域明细/换赛季战役组织;总流程归 sr-od-dev-version-update-adaptation) | version-update |
| 数据采集 / 版本重采 / 新字段建模 | §3单一源地图·数据行(权威序;生成器分层) | data-collection |
| 改装备数据 / 加装备 / 加装备基础名称 / 改「只能给谁穿」/ 改装备识别 | 改前必读 [references/equipment-definition.md](references/equipment-definition.md)(一件装备的定义分住四处;加一件装备的八步;注册表、基础名称、角标、只能给谁穿、图标、测试各自的必须和禁止) | equipment-definition |
| 改用户配置字段(增/删/语义) | 改前必读 [references/config.md](references/config.md)(归属判据红线:用户会因个人目的想改它吗;转向轴四类×三档语义表) | config |
| 改 game state(写入入口 / 上报函数 / 字段增删) | 改前必读 [references/game-state.md](references/game-state.md)(三种来源与对账 / 上报函数族形态 / 字段设计纪律) | game-state |
| 改状态流水 / 判读方法(行结构 / 渠道签名 / 版本号 / 落盘 / 寿命清理) | 改前必读 [references/journal.md](references/journal.md)(两种行型 / 签名字段面 / 单版本事务 / 三道判据滚动清理 / 常开装配) | journal |
| 改获得链 / 加获得类效果(原语 / 事件回调 / 检查分支 / 升星合成) | 链式规范单一源 = `kernel/cw_gain_chain.py` 模块 docstring(七原语契约 / 枚举回调 / 固定时序 / 随机态纪律 / 失败安全)+ 各函数 docstring;策略卡效果体注册表在 `kernel/cw_gain_effects.py` | — |
| 改效果域 / 加卡建模(规格声明 / 计数器 / 事件接入 / 词缀源) | 改前必读 [references/effect-inventory.md](references/effect-inventory.md)(声明式建模 / 单调计数器 / 写入两分 / 事件映射 / 零响应教义);逐卡是什么效果归注册表条目注释(`kernel/cw_investments.py::STRATEGY_EFFECTS` 各源注册表) | effect-inventory |
| 改 sim 后端 / 加观察生成器 / 端口与声明契约 | 架构正本 = docs 设计区 sim/ 两篇(sim-design.md 驱动反转与保真度分层 + sim-wiring.md 逐域对接表,接入调用变更须同步更新对接表);跑 sim 测试的操作面见 [references/sim-testing.md](references/sim-testing.md) | sim-testing |
| 自主推进(各场景:场景由用户开启时说明 / 实机探索 agent+修复线+攻略优化线(场景一)/ app 自动流程跑局(场景二)/ 问题处置循环 / 窗口所有权) | 通用框架 = od-dev-agent-autonomous-mode(公共 skill,需求线流水线);货币战争:编排者读 [orchestrator.md](references/autonomous/orchestrator.md)(场景、通用编排、领域叠加件;只调度与传话,不做技术判断),实机探索 agent 读 [exploration.md](references/autonomous/exploration.md),阵容攻略优化与 review 读 [guide-optimize.md](references/autonomous/guide-optimize.md) | autonomous |
| as-built 维护 | §4文档同步 | — |
| 未命中任何行(任务不属上表) | 大概率非 CW 专属:按任务性质走对应公共 skill(写 op→od-dev-write-operation / 画面建档→od-dev-screen-onboarding);确属 CW 但表中无行 → 先查 §3 单一源地图,仍定位不了 → 给分诊表补行 | — |

开发循环轮从分诊表进,走所属域的主线;分诊同时服务窄任务与新会话入口。会话开工的通用步(读进度追踪文件/确认窗口/查钩子)与 commit 前的通用验证(ruff/全量测试)属项目级规范,在项目 AGENTS.md 类指令文件/公共 skill 承载,本 skill 不复述。

**派子 agent 做设计、对抗、实现、review 时,任务书的「领域规范」栏照下面这段抄**。四类任务书都抄这一段:只引用文件,不抄规范的内容;派发的人只照抄,不用判断该读哪些。子 agent 开工时只拿得到任务书,不会自己来读这个 skill。

> 领域规范:开工前读完下面这些再动工。
> ① skill `sr-od-dev-currency-war` 的 `SKILL.md` §1(代码架构、铁律、双消费面、影响面申报要对照的三样);
> ② 同一文件的 §2 分诊表:和这次改动对得上的行,读它指定的文档。

对抗任务书在这一段后面多加一句:「对抗的「规范遵循」按这些文件逐条对账;查出违反的,按阻断级报。」

## 3. 单一源地图(知识在哪,别造第二源)

| 要什么 | 去哪 |
|---|---|
| **策略工作统一说明**(策略是什么与方法主线/改前/开关落地/验证/单帧测试) | [references/strategy-work.md](references/strategy-work.md);改策略前的必读文档面(全目录+阅读顺序)→ `docs/game/currency_war/research/README.md`「策略相关文档」节 |
| **模拟测试说明**(sim 能信什么/测试手段/sim 测试角色/分诊与固化) | [references/sim-testing.md](references/sim-testing.md) |
| **CW 工具脚本**(数据采集生成器/哨兵组/复盘渲染/calibration——全家住本 skill `scripts/`,usage 看各脚本 docstring) | `scripts/`(采集生成器 data-collection、哨兵 runtime-ops、渲染 match-review) |
| **测试分层**(T1 快速集 `uv run pytest sr-od-test/test/sr_od/application/currency_war -m "not slow"` ≈1.2min/T2=T1+受影响域点名/T3 全量 `uv run pytest sr-od-test/ -m "not slow"` ≈2min 仅 commit 前;禁跳到实机试错,实机运行期=做便宜层的窗口;改名注:原 L1/L2/L3 与部署评分层 L1/L2/L3 撞名,测试族改 T 前缀消歧——部署评分层与验证阶梯 L0+L1 的 L 编号不变) | 策略验证阶梯单一源 = strategy-work「验证」 |
| **实机局数据判读**(判读流程/查询工具/观察面全量/已知缺口) | [references/telemetry-reading.md](references/telemetry-reading.md) |
| **单局复盘协议**(局终深度复盘:粒度=外层循环画面op调用序,报告按画面章组织——每画面 op 一章,章内 0 观察+动作节×N+策略评价,报告由渲染器 skills/sr-od-dev-currency-war/scripts/replay_to_md.py 生成,复盘者填判定与文末复盘者附加;判定尺=玩法文档+既有规范,算法自洽≠合格;产出含算法缺陷候选;app 自动流程跑局的局终后由编排者按需派单执行,产出的缺陷候选交编排者按问题处置循环分诊=autonomous/orchestrator.md §2.4;自主推进场景一的对局由 agent 自己手动打——调过 `CwMatchContextBegin` / `CwMatchContextEnd` 的局,局终后同样可派) | [references/match-review.md](references/match-review.md) |
| **实机运维细则**(单跑道 MCP 一次一 run;**改代码必须重启 server 才生效;重启会丢 server 自己在跑的对局 → 改动集中到局间一次重启,局中不改**;实机探索 agent 自己打的对局:代码改了随时可以,重启要等它这一局打完或先让它停下,见 autonomous/orchestrator.md §6.4;重启/早停/残局清理/监控栈与哨兵;效率剖析与巡检阈值回填=「一局时间花在哪」的拆分方法与巡检阈值回填去向) | [references/runtime-ops.md](references/runtime-ops.md) |
| **自主推进模式运转框架**(开启/停止 checklist/需求线流水线/并行度与实机占用) | `od-dev-agent-autonomous-mode`(公共 skill);货币战争的部分见 §2 分诊表「自主推进」行;迭代流程与迭代内进度(tasks.md)归 od-dev-run-iteration |
| 系统设计 as-built(为什么有 v2/架构/决策链/模块地图/边界)+ 设计 why | `skills/sr-od-dev-currency-war/references/strategy/README.md`(分篇入口;判据权威 = skill strategy/ 各编号篇;决策 why 收敛于设计文档动机段与代码注释) |
| 单套阵容打法知识 | `docs/game/currency_war/research/final_comps/`(唯一源) |
| 阵容知识怎么提炼/修订/版本重跑 | [references/compo-knowledge.md](references/compo-knowledge.md)(证据三层+三笔账) |
| **阵容定义字段设计方法论**(字段准入判据/目标态快照原则/时间维度归属/名单多胞胎警惕) | [references/comp-definition.md](references/comp-definition.md) |
| 过渡阵容(引擎池/核心池/渐进路径) | `research/transition_combos.md` + `combo_methodology.md` + `transitions.md` |
| 游戏数据值(角色/羁绊/装备/概率) | 数据层数据文件 `assets/game_data/cw_*/` 的 JSON(概率 = 保留模块 `cw_shop_odds`)——**值只在数据文件,data doc 只记「凭什么信」** |
| **装备定义**(注册表字段、基础名称名录、穿戴规则、图标模板各住哪;新装备怎么进来) | [references/equipment-definition.md](references/equipment-definition.md) |
| 数据怎么采集/版本更新重采/采集钩子盘点 | [references/data-collection.md](references/data-collection.md) |
| 版本更新后 CW 域要做哪些事(适配清单) | [references/version-update.md](references/version-update.md)(判型/各域明细/换赛季战役组织) |
| 新版本实机探索局怎么打(实机探索 agent 的开工、步骤、局内情况处理、单局报告) | [exploration.md](references/autonomous/exploration.md);版本适配总流程归 version-update |
| 画面识别与动作 op 的追踪文件(按画面记识别核对的日期和结论、每个该有动作 op 的动作有没有动作 op、该画面的缺口;长期保存,打到哪个画面查哪一章) | [references/screen-tracking.md](references/screen-tracking.md)(文件路径/格式/谁在什么时候写/什么不记在这里) |
| 运行状态/焦点/待办 | 新迭代走 `.temp/changes/active/<迭代名>/`(迭代目录含 tasks.md 进度,规范见 od-dev-run-iteration);`.debug/progress/` 下的 CW 存量目录(dag.jsonl 与旧文法 `进度.md`)只读封存,新登记事项不再写入。**卫生纪律**:只放活状态(焦点/待办/判读结论),轮次叙事/过期记录切归档文件留指针 |
| **待跟进事项**(货币战争专用的待办文件,只放寿命超过单个迭代的事项。条目怎么写见 [orchestrator.md](references/autonomous/orchestrator.md) §2.5。原名「跨迭代挂账板」,别处按旧名字提到它的就是这一份) | `.temp/tracking/currency-war/待跟进事项.md`(全域唯一文件;迭代内欠账留各迭代收尾清单,收口时转移进该文件) |
| **玩法指引的不足**(实机探索 agent 照玩家 skill 的指引打的时候,感到写得不好或不够用的地方;什么算不足、一条怎么写,见 [exploration.md](references/autonomous/exploration.md) §6.4;其中对应阵容攻略的条目在场景一由攻略优化线按规范评估优化并经独立 review 通过后直接进玩家 skill,见 [orchestrator.md](references/autonomous/orchestrator.md) §5.8 与 [guide-optimize.md](references/autonomous/guide-optimize.md)) | `.temp/tracking/currency-war/玩法指引的不足.md`(不在版本控制里,会话结束了也留着;文件不存在 = 还没有登记过) |
| **攻略细读、阵容攻略草稿、出处记录**(写阵容攻略时留下的三样,从一动笔起就放在这里。攻略细读 = 一帖一份的细读记录,按赛季分子目录,文件名是攻略 id;阵容攻略草稿 = 还没核对完的正稿;出处记录 = 一篇一份,记每条打法的出处、做过的选择) | `.temp/tracking/currency-war/<赛季>/攻略细读/`、`.temp/tracking/currency-war/<赛季>/阵容攻略草稿/`(赛季分在追踪目录的下一层,一个赛季一个文件夹;都不在版本控制里,会话结束了也留着;赛季文件夹不存在 = 那个赛季还没写过);每条线的进度、要实机的记录、规范装不下的记录在 `.temp/tracking/currency-war/autonomous/<任务文件夹>/<攻略名>/`;流程和文件格式在 [references/写阵容攻略的流程.md](references/写阵容攻略的流程.md);派给子 agent 的写稿任务书模板在 [references/任务书模板-细读攻略帖写阵容攻略.md](references/任务书模板-细读攻略帖写阵容攻略.md)，整篇审查正稿的任务书模板在 [references/任务书模板-审查阵容攻略.md](references/任务书模板-审查阵容攻略.md) |
| **位面 1 的过渡阵容**(一个赛季有哪几种、哪些算直通线;配置、骨架、读后记) | 流程在 [references/定过渡阵容的流程.md](references/定过渡阵容的流程.md);每个赛季的产物在 `.temp/tracking/currency-war/<赛季>/过渡阵容/`(`读后记.md` = 名单和每种过渡阵容的四件事;`候选.yaml` = 这个赛季的配置;不在版本控制里,会话结束了也留着;文件夹不存在 = 那个赛季还没定过) |

分层判据:**游戏改了它变 → game 侧;代码改了它变 → develop 侧;进度/踩坑 → 本地进度追踪文件,一律不进共享文档。**

## 4. 文档同步(行为变更同步)

策略行为/权重/算法语义/config·screen_info·GameState 字段/实跑根因任一变更 → commit 前:
1. strategy as-built 正文更新语义(值只进代码,文档写语义+指常量名);
2. 代码注释引用设计出处(写设计文档的章节名或代码里的符号名)。

游戏知识变更(机制/阵容结论)进 `game/currency_war/research/` 对应篇(带证据分级),不进 develop;决策 why 当场记(实跑演进当场写进动机段/注释,攒了再补的成本远高于顺手写一条)。
