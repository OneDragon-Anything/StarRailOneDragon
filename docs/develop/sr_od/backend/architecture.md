# 后端服务层架构

> `SrBackendContext` 是 `SrContext` 之上的传输无关 backend。它不关心调用方来自 MCP、HTTP 还是 GUI 管理页，只提供稳定的业务方法和运行状态。

## 概览

```mermaid
flowchart TB
    Entry["entry/server.py"] --> Backend["backend_context.py<br/>SrBackendContext + RunSlot"]
    Backend --> SrContext["SrContext<br/>截图/OCR/控制器/Application"]
    Backend --> RunSlot["RunSlot(单跑道)<br/>app 路径委托 run_application<br/>op 路径自管 start_running/execute/stop_running"]
    Backend --> OpRegistry["operation_registry.py<br/>自定义 op 扫描/op_id 解析/args 校验"]
    Backend --> Schemas["schemas.py<br/>传输无关 dataclass"]
    Backend --> MCPBase["mcp/app.py<br/>基础 MCP tools"]
    Backend --> MCPService["mcp/service_app.py<br/>应用运行 + 自定义 op tools"]
    MCPBase --> MCPPrompts["mcp/prompts.py<br/>MCP prompts"]
    Backend --> HTTPBase["http/routes.py<br/>基础 HTTP routes"]
    Backend --> HTTPService["http/service_routes.py<br/>应用运行 + 自定义 op routes + /health"]
```

## 模块布局

```text
src/sr_od/backend/
  schemas.py             # WindowStatus / AnalyzeScreenResult(含 extras / extras_doc / state_sync) / RunStatusResult / ApplicationListResult / OperationListResult
  backend_context.py     # SrBackendContext + RunSlot（单槽，app/op 分派）+ analyze 接入画面观察器与额外识别器
  operation_registry.py  # 自定义 op 扫描 / op_id 解析 / args 校验（纯反射，不实例化）
  screen_observer_scan.py    # 画面观察器(observer)扫描 + 注册表填充（扫描期无参实例化）
  screen_recognizer_scan.py  # 画面额外识别器(recognizer)扫描 + 注册表填充（镜像 operation_registry,扫描期无参实例化）
  screen_match.py        # find_screen_matches / find_area_with_detail：analyze 用的画面匹配（遍历候选画面全部区域，复用一次全图 OCR）
  data_lookup.py         # 角色与光锥查询的匹配与装配（lookup_character / lookup_light_cone / char_base_skills）
  mcp/
    app.py               # create_mcp_server(按运行模式过滤工具面) + 基础 game tools
    modes.py             # 运行模式常量 + 开发专属工具名单 DEV_ONLY_TOOLS(单一源)
    service_app.py       # list_applications / run_one_dragon / run_standalone_app / list_operations / describe_operation / run_operation
    instance_app.py      # list_instances / switch_instance（账号实例口径，见「账号实例口径」一节）
    mys_tools.py         # 米游社账号数据工具（登录会话按账号实例各存各的）
    prompts.py           # MCP prompt 案例与注册（不下发 server instructions，agent 必须知道的口径写在各工具说明里）
  http/
    routes.py            # register_http_routes + 基础 /game/* handler
    service_routes.py    # /health + 应用运行 + 自定义 op HTTP handler
  entry/
    server.py            # create_app / uvicorn 入口

# 公共包（游戏无关,ZZZ 可复用）
src/one_dragon/base/screen/
  screen_observer.py     # ScreenObserver 基类 + ScreenObserverRegistry + ObserverScanResult（读画面 + 写状态）
  screen_recognizer.py   # ScreenRecognizer 基类 + ScreenRecognizerRegistry + RecognizerScanResult（只读）
```

> 画面观察器（per-screen observer）和画面额外识别器（per-screen recognizer）的**契约**（基类 / 注册表 / 扫描结果）在公共包 `one_dragon/base/screen/`（`screen_observer.py`、`screen_recognizer.py`，游戏无关）;**扫描器**（扫 `sr_od` 承载包、填注册表）在 `sr_od/backend/screen_observer_scan.py`、`screen_recognizer_scan.py`（须知游戏扫描根,公共包不能反向依赖游戏代码）;**画面匹配**（`find_screen_matches`）在 `sr_od/backend/screen_match.py`（按星铁的画面档调的，两个项目各留各的）。详见下文「画面观察器」节和 [screen-recognizers.md](screen-recognizers.md)。

## SrBackendContext

`SrBackendContext` 持有一个 `SrContext`，由服务入口注入。除运行槽委托入口（`start_run` / `query_status` / `stop`）、账号实例方法（`align_active_instance` / `list_instances` / `switch_instance`，只读写配置文件与进程内下标，不需要游戏或模型在线）、运行受理被拒时的文案装配（`run_refusal_response` / `run_refusal_error`，只读运行状态）、生命周期方法（`start` / `shutdown`）与养成数据查询（`lookup_character` / `lookup_light_cone` / `char_base_skills`，只用到 ctx 上惰性构造的服务，不依赖上下文初始化的任何产物）外，对外方法在进入业务逻辑前先检查 `ctx.ready_for_application`，账号相关方法就绪校验之后再做实例对齐（见「账号实例口径」一节）。

| 方法 | 作用 | 返回 |
|---|---|---|
| `check_window()` | 查询游戏窗口状态 | `WindowStatus` |
| `analyze()` | 截图（实时模式缺省先把鼠标光标停到停放点）+ 画面匹配 + 全图文字识别 + 精准命中调该画面的观察器（没登记观察器的画面调额外识别器） | `AnalyzeScreenResult`（含 `extras`、`extras_doc`、`state_sync`） |
| `start_run(source, op_factory, display_name=None)` | 启动 operation（op 路径，供 `open_game` / `run_operation` 经适配器调用）；提交前先对齐当前激活实例（不做就绪校验） | `(ok, future)` |
| `run_one_dragon(source)` | 按当前激活实例的配置启动完整一条龙（app 路径；就绪校验后先对齐再提交） | `(ok, future)` |
| `run_standalone_app(source, app_id=None)` | 启动独立应用（app 路径）；不传应用编号时用当前激活实例里选中的独立应用（先对齐再读） | `(ok, future)` |
| `list_applications()` | 列出当前激活实例一条龙应用清单（一条龙入口本身 + 进一条龙列表的应用，没启用的也在内；不进一条龙列表、只能单独运行的应用不在清单里）和独立应用选择状态（只读；入口先对齐，不做运行前的全量刷新） | `ApplicationListResult` |
| `list_instances()` | 列全部账号实例（下标 / 名称 / 是否启用）与服务进程当前作用的实例下标 | `InstanceListResult` |
| `switch_instance(instance_idx)` | 切换当前激活实例（运行槽锁内先对齐再切；目标已是启用实例时不写盘）；有运行时拒绝 | `InstanceInfo`；被拒 raise `InstanceSwitchError`，下标不存在 raise `ValueError` |
| `align_active_instance()` | 对齐：把服务进程当前作用的实例同步成当前激活实例（有运行时跳过） | 无（`None`） |
| `query_status()` | 查询当前或最近一次运行状态（单槽，直接委托） | `RunStatusResult` |
| `stop()` | 发出停止信号（单槽） | `dict` |
| `close_game()` | 发关闭窗口信号，不走运行槽 | `str` |
| `lookup_character(query='', rarity=None, path_cn=None, element_cn=None, list_all=False, with_ascension=False)` | 角色查询：按名单匹配；命中一个时取行迹、星魂、行迹材料，`with_ascension=true` 时另取晋阶并附「材料到副本」反查。不做就绪校验 | 信封字典 `{"status", "message", "data"}` |
| `lookup_light_cone(query='', rarity=None, path_id=None, list_all=False, with_ascension=False)` | 光锥查询：按名单匹配；`with_ascension=true` 且命中一把时取晋阶并附「材料到副本」反查。不做就绪校验 | 信封字典 |
| `char_base_skills(cw_name)` | 货币战争角色在常规玩法里的技能原文；取不到时返回空元组。不做就绪校验 | `tuple[CharBaseSkill, ...]` |

> 自定义 operation 运行入口（`list_operations` / `describe_operation` / `run_operation` / `describe_operation_flow`）不经过 `SrBackendContext` 方法，而是由 MCP / HTTP 适配器直接调用 `operation_registry`（扫描 / 解析 / 校验）+ 经收敛层的 `start_run` 提交（op 路径），详见 [http.md](http.md)。

## 账号实例口径

账号实例是一个游戏账号对应的一份配置目录，下标 N 对应 `config/0N`；配置文件里标了「启用」的实例是**当前激活实例**。结果取决于账号实例的工具——配置七件、运行一条龙 / 独立应用 / 单个操作 / 打开游戏、米游社五件、列应用——遵守三条规则：

1. **当前激活实例是唯一依据**。服务进程每次处理账号相关工具的调用前，先把自己切到当前激活实例，这个动作叫**对齐**。实例没变时，对齐只重建全局配置对象，不动任何缓存；实例变了时，重载实例级配置，操作组件跟着换找窗口用的标题、按新账号的配置切换输入方式（`SrContext.on_switch_instance` → 重连控制器）。
2. **有运行时实例不变**。运行槽里有运行在跑时，对齐直接跳过（继续用在跑的那个实例）；主动切换实例被拒。一条龙连跑多个账号时由框架自己切换，后端不介入。
3. **工具不接账号参数**。账号相关工具一律作用于服务进程当前作用的实例（对齐之后就是当前激活实例；运行中不追），不提供「指定账号」的参数；要换账号，先切换实例。

收敛层三个方法：`align_active_instance()` 对齐（不写盘；不发事件总线上的实例切换事件——框架的 `switch_instance` 既调切换回调也在事件总线发事件，对齐只调回调）、`list_instances()` 列全部实例与服务进程当前作用的实例下标、`switch_instance(instance_idx)` 切换（运行槽锁内先对齐再切；判据是「目标是否已启用」而非「是否等于进程内当前下标」，目标没有启用标记时才调框架函数写回；目标已是启用实例时不写盘）。对齐与切换的「判运行槽忙 + 执行」经 `run_if_idle` 原语在锁内原子完成，与运行受理互斥。

对齐入口（除 `start_run` 外都是就绪校验之后对齐）：

| 入口 | 在哪一层对齐 |
|---|---|
| 配置七件里的六件（`list_app_configs` 不对齐） | 适配器：工具函数入口（过渡做法——读写与校验仍在适配器） |
| 运行一条龙、运行独立应用 | 收敛层：方法入口（先对齐再读「选中的独立应用」） |
| 运行单个操作、打开游戏 | 收敛层：`start_run` 入口（提交前对齐，不做就绪校验） |
| 列应用 | 收敛层：方法入口 |
| 米游社五件 | 适配器：取控制器之前 |

> 网页端的列应用处理器经线程池调后端方法；三个运行端点在处理线程上直接调，对齐随调用发生。

两项随口径定下的处理：

- **只读标注保留**：触发对齐的只读工具在账号变化那一次会改变操作组件的窗口目标和输入方式，只读标注仍保留——这只是让服务进程追上用户已经在界面上做过的切换，切换动作是用户发起的，工具自己不写文件、不操作游戏。
- **界面保存会盖掉启用标记**：服务进程切了账号之后、界面重新打开之前，在界面上改账号列表或运行设置会把旧的启用标记写回。切账号工具的说明写明这段期间不要在界面上改这些设置；治本要动公共界面包，另立项。

## 运行槽

`SrBackendContext` 只持有**一个** `RunSlot`，所有运行（一条龙 / 独立应用 / `open_game` / 自定义 op）都经 `run_slot._start` 进入同一条单跑道。槽只做两件事：**单跑道调度** + **终态固化**；执行序列在槽内按 app / op 分派。

| 路径 | 触发入口 | 执行序列 | 进度句柄 | 结果来源 |
|---|---|---|---|---|
| **app** | `run_one_dragon` / `run_standalone_app` | 委托 `run_application`（复用 GUI/CLI 共享入口，内含 `start_running` / 绑定 / `execute` / `stop_running`） | `run_context.current_application` | `run_context.last_application_result` |
| **op** | `open_game` / `run_operation`（自定义 op） | 槽自己 `start_running → op_factory(ctx) → op.execute() → finish_running()`（自然完成走 `finish_running` 收尾，不置停机中断一次性标志位）；`op_factory(ctx)` 抛异常（op 在构造函数里拒绝调用方，如货币战争动作 op 的参数检查）和 `op.execute()` 抛异常走同一个出口——状态 `执行异常: <异常文案>`、终态 failed，不重试、不截图 | 槽内 `current_op` | `op.execute()` 返回值 |

- **单跑道互斥**收进 `_start` 锁内：`future` 未完成检查与 `executor.submit` 在同一把锁中原子完成（check-then-submit），消除跨槽 check-then-act 竞态；框架层 `run_context.start_running` 不可重入是第二重保证。
- **字段**（单一事实源）：`source`、`op_id`（app 路径=app_id、op 路径=`package.path.ClassName` 或类名）、`run_type`（`APPLICATION` / `OPERATION`）、`app`（展示名，`_run` 内固化）、`started_at` / `finished_at`、`terminal_state`、`last_status`、`failed_node`、`current_op`（op 路径回填，app 路径为 `None`）。
- **终态固化**：`_run` 用顶层 try/except/finally 包裹，任何路径（含 `refresh_config` / `run_application` 抛异常）都固化 `terminal_state`，避免卡 `RUNNING`。
- **进度读取**统一：`_query_status` 在运行态读 `progress = current_op or run_context.current_application`（Application 也是 Operation，都有 `_current_node` / `node_retry_times`）；终态读固化的 `terminal_state`。
- **空闲时执行**：`run_if_idle(fn)` 在锁内判忙后执行 `fn`，忙时返回 `False` 不执行——账号对齐与切换的「判忙 + 执行」用它原子完成，与运行受理互斥（见「账号实例口径」一节）。
- **配置刷新**：app 路径把 `_refresh_runtime_config` 作为 `refresh_config` 钩子注入 `_run`（槽线程内、`_start` 已赢锁后、`run_application` 前执行）——拒绝路径不进 `_run`，因此不刷新，修原跨方法刷新竞态；`_refresh_runtime_config` 与账号对齐共用内核，启用实例没变时也重载实例级配置（界面上改过的实例级配置在运行前生效），变了时先同步实例再刷新；`current_instance_idx` 在刷新后重读（可能切实例）。`list_applications` 等只读入口在方法入口对齐，不做运行前的全量刷新。
- **stop**：`_stop` 对未完成运行调 `run_context.stop_running()` 发信号；停机中断一次性标志位置位后，controller 层停机守卫在**任何游戏输入动作前**抛 `StopRunInterrupted` 穿透执行链——信号到实际退出间不再有游戏输入落地（完结/遥测等只读收尾仍有短暂过渡期，期间 `_query_status` 仍报 `running`，`RunState` 无 `STOPPING` 态，沿用现状）。手动输入端点（`click_game` 等四个输入族）经 `stop_guard_exemption()` **本地豁免**放行（显式外部接管；豁免按线程隔离、不清一次性标志位——旧「消费标志位」语义已退役）。

`SrBackendContext.query_status()` 和 `SrBackendContext.stop()` 各自塌缩为一次 `run_slot._query_status()` / `_stop()`，不再跨槽仲裁。

## 自定义 operation 运行入口

`operation_registry.py` 提供「按 operation 运行」的通用能力（不框死为调试；当前主用于开发者复现 bug 时逐个 op 精确定位，未来智能体可经此自由组合 op）：

- `scan_operations(ctx, refresh=False)`：扫描 `sr_od.operations` 和 `sr_od.application` 两个承载包（定义在别的包里的 operation 不在扫描范围内），三重过滤（`__module__` 守卫 + 显式抽象基类集 + `*Base` 兜底 + 排除 `Application` 子类），纯反射 `__init__` 参数（**不实例化**），结果缓存。
- `resolve_op_class(op_id)`：按 `<dotted module path>.<ClassName>` 解析出 Operation 子类（`importlib` + `__module__` 守卫 + `issubclass(cls, Operation)`）。
- `validate_args(cls, args)`：校验必填参数齐全 + 参数类型可传入(JSON 标量/列表/字典,或 `@dataclass`+`from_dict` 可从 dict 反序列化);其余复杂数据类拒绝(提示走 application)+ 值可 JSON 序列化。`float` 注解的参数接受整数;`int` 注解不放宽。
- `coerce_params(cls, args)`：实例化前把 `@dataclass`+`from_dict` 参数的 dict 值用 `from_dict` 反序列化为实例;MCP `run_operation` 与 HTTP `/game/run/operation` 构造 op 前调用,使这类参数可经 JSON dict 传入(货币战争的动作 op 都是这个形态)。联合类型(多个数据类分支)的参数,字典须带 `__type__` 键写明参数类名(例:`{'__type__': 'CwActionPickInvestEnvParam', 'slot': 1}`),没带、或名字不在分支里就报错并列出可选类名;单分支的 `Optional` 不用带。`float` 注解的参数收到整数,实例化前规整成小数。
- `describe_operation(ctx, op_id)`：纯反射返回单个 op 的参数 schema(每个参数标 `json_serializable` + `coercible`——后者表示 `@dataclass`+`from_dict` 可从 dict 反序列化;整体 `debuggable` = 必填参数都可传入)。
- `run_operation` 的 `block=True` 出口：`OperationResult.data` 是货币战争的后果声明（`WorldDecl`）时，先经 `sr_od/application/currency_war/operations/cw_op/cw_run_result.py::run_result_data_of` 整形再装进 `RunFinishOut.data`（键的含义以 `run_operation` 工具说明为准）；对局状态取自 op 实际运行用的 `ctx`，由 `op_factory` 闭包记下；其余 data 原样。网页端 `/game/run/operation` 不返回 data，不经这一步。

`run_operation`（MCP）与 `/game/run/operation`（HTTP）两个入口在各自适配器侧组合上述能力，做法一致：`resolve_unique_op` + `validate_args` 先校验，通过后把 `cls` + `args` 烤进闭包 `op_factory(ctx)`（MCP 侧的闭包同时记下运行槽传入的 `ctx`，运行结束后整形运行结果 `data` 时用；网页端的闭包不记），经收敛层的 `start_run` 提交（op 路径，`display_name=op_id`）。参数规整发生在 `op_factory` 内，两个入口调用的是同一个 `coerce_params`。槽只认统一签名 `op_factory(ctx) → Operation`，对 `open_game` 与自定义 op 一视同仁。

## 画面观察器（per-screen observer）

画面观察器是 `analyze_screen` 读一个画面的入口：它读这一帧、把观察写进对局状态，并交回给调用方看的读数。规范（货币战争开发 skill 入口文件 §1.3 铁律）：**识别的底层是同一套代码，这套代码也管上报对局状态；MCP 的 `analyze_screen` 和 bot 的画面 op 只是调用方不同**。观察器里不写第二套识别，它调的读数函数和画面 op 观察节点调的是同一个。

一次调用的过程（`backend_context.analyze()`）：

1. 实时模式：`move_mouse` 为真（缺省）时先把鼠标光标停到停放点，再截**一张**图。`analyze` 自己只截这一张；观察器的读数链里有几道「读数不稳时再读一帧」的门，它们会按需自己再截图，再截时光标仍停在停放点。`move_mouse=false` 不动鼠标（读悬停才出现的浮层时用）。传截图路径的模式不截图，读的是那张图（下称历史图）。
2. 画面匹配、存盘（`save_image=true`）、全图文字识别（结果供观察器和识别器复用），和没有观察器时一样。
3. 按 `screen_name` 查观察器注册表（`screen_observer_scan.scan_observers`，扫描 `sr_od.operations` + `sr_od.application` 下的 `ScreenObserver` 子类，无参实例化后按画面名注册，惰性）。**有观察器**：调一次 `observe(ctx, image, screen_info)`，历史图也调；从它的返回里取给调用方看的读数（放进 `extras`）和回执（放进 `state_sync`），字段说明取观察器类上的 `extras_doc`。**没有观察器**：走下一节的识别器。

观察器这一路的规矩：

- **异常不吞**：观察器写状态，吞了会让调用方拿着没写进去的状态去动作。`observe` 抛出的异常由 `analyze` 包成 `AnalyzeScreenError` 往外报。读数转不成 JSON 时只把 `extras` 置空、照常返回，不影响别的内容。
- **写没写进状态由回执说清**：`state_sync.written` 为真 = 这一帧的观察已经写进对局状态（没写进状态的域保留上一次的值——候选名单例外：带候选名单的画面名单每帧整表写，读不清的格写认不出标记；回执 `unknown_slots` 里没写的那个键是 null；有未知格〔有东西但认不出〕时那些格子写的是「未知」）。为假 = 这一步没写，原因见 `reason`。通用的两句（常量在 `currency_war/operations/cw_screen/cw_screen_observer.py`）：没有对局上下文（`CwMatchContextBegin` 还没调）、传的是历史图（只读不写对局状态）。个别画面另有自己的，写在那个画面的观察器模块顶部：简报一句（首领名字对不上名单），投资策略一句（投资策略画面档缺卡名带或卡区区域——候选名单逐格写认不出已落地，旧的「没读到策略卡的名字」「策略卡的名字对不上名单」两句已退休），结算一句（结算画面上什么都没读到），结算演出一句（结算演出的读数不写进对局状态，看读数就行），黑市商店、聘用书选择、备战-奇遇介绍、难度确认、结算演出、遭遇敌人信息与敌人信息浮层各一句（这几个画面的读数不写进对局状态，它们在对局状态里没有对应写入项），位面详情两句（这一帧没有读到对局状态里还没有的词缀或首领名字；读到了首领名，但没把握它属于第几个位面，没往对局状态里写）。前几种情况都是这一帧状态一步没写，读数照给；黑市商店、聘用书选择、备战-奇遇介绍、难度确认、结算演出、遭遇敌人信息与敌人信息浮层是这几个画面本来就没有东西要写，读数照给。其余画面的原因写在那个画面的观察器模块顶部（和通用两句同一个位置）。`unknown_slots` 键集：备战家族给 `bench`/`front`/`back` 三键；带候选名单的画面给 `options` 键 = 写进对局状态的名单里认不出的卡位（1 基，从左数），这一帧名单没写时是 null。
- **历史图不写状态**：传截图路径读的图不属于正在跑的那一局，读数照给（`extras` 是图里自己的值），对局状态一个字不写。
- **不判「有没有运行中的任务」，也不加锁**:`analyze` 不查 `run_slot`,也不因为「有任务在跑」拒绝写。依据是货币战争的规矩——bot 运行期间 agent 不会同时来读屏，手动局里 agent 调工具是一件一件执行的（货币战争开发 skill 入口文件 §1.3 铁律）；同一时间只有一个写者是靠用法保证的。
- **停光标不归观察器**：鼠标由 `analyze` 在截图前统一停到停放点，观察器自己不挪鼠标；它读数链里「再读一帧」的门会自己再截图，这时光标还停在停放点。
- **画面的识别范围有界定**：每个画面识别什么、返回什么，以那个画面的文档里写的范围为准
  （同一画面的不同形态各算一个范围）。范围以这个画面上看得见、用得上的内容为限，不是有的都读、读了都返回。
  范围里的内容这一帧读不到，按下一条给空值。范围外的不读、不返回（键不出现），
  也不从对局状态或别的表里取一个来顶上。先例：备战画面商店开着的形态只读没被面板影响的部分
  （货币战争设计文档区 `screens/prep.md`「商店开着的帧」）。
- **给 agent 的读数不补默认值**：`extras` 里的值只有两种来路——这一帧从画面上读到的；拿读到的值按游戏规则算出来的。
  这一帧没读到，就给空值（`None`）。
  空列表、空字符串、`False` 也是值，同样只有读到了才给（例：备战席这一排读成了、上面没有武装箱，武装箱清单给 `[]`，不给 `None`）。
  不许拿下面四种值来填：编出来的固定值（例：金币读不到给 0）；上一次读到的值；
  按别的量估出来的值（例：等级读不到时按位面和轮次估）；从对局状态或别的表里取来的值。
  写进对局状态的那一份不归这条管：它读不到时照货币战争开发 skill `references/game-state.md` §3 办（不写新的，沿用上一次的值）。
  识别只做一份：读数函数不变，它交给一条龙的值照旧可以带保守的默认值；给 agent 的那一份由拼读数的那一层按读数函数交回来的
  「读到了没有」标记给（回执里的位、读数载体上的集合或布尔值，都算）。
  传图片路径读的图（历史图）不是正在跑的那一局，读数里不带对局状态的值：凡是要从对局状态取数的键，历史图上一律给 `None`。
  判断对错的办法：找一帧某个键读不到的画面去读屏，对局状态里这个键照常有值、`extras` 里这个键是 `null`，才算对。
  可以给的例外只有下面几种，新增一种要先登记进这里：
  ① 拿读到的值算出来的值照给（例：上阵羁绊计数 `board`、`team_size_over_cap`）。算它的每个输入，要么是这一帧读到的，
  要么是游戏规则的定值。输入里有没读到的，结果给 `None`（例：`team_size_over_cap`、结算页标题没读到时的 `is_failed`）。
  输入不全、但算出来的部分仍然有用的照给，字段说明里写明少了什么（例：后排格数没认出来时 `board` 不含后排）。
  ② 「有东西但认不出」的格子，给写明的认不出标记（`kind='unknown'`），不算没读到；格子里的星级是 `None`。
     候选名单的读数形态同此：名单照列全（读到的格数或卡数固定的格数），认不出的格号在回执
     `unknown_slots.options` 里；读到字、对不上名单的格名字给画面上的原样名；整格没读到字、
     画面档建了卡区的格名字给 `None`、照列并带坐标；画面档没建逐卡区的画面（投资环境）没读到字的
     卡不列——一张都没读到时例外，列出卡数的固定值那么多项，名字都是 `None`、没有坐标。
  ③ 范围里该读、但这一帧读不准的键，可以整个不出现（例：读不准的合成确认浮层）。同一个画面的某个形态读不到这个键、
  又分不清现在是不是那个形态的，也照这条办：什么都没读到时键不出现
  （例：敌人信息浮层底部那一栏上的三个键，逐光捡金入口没有这一栏）。
  这是登记过的做法，新加要先登记。
  ④ 判断「在不在」的量（识别标志、模板命中不命中）：检查跑过了、没找到，给 `False`；检查没跑成（这一帧不读它、
  画面被盖住、它依赖的东西自己没读到），给 `None`。读数里带着「读到了没有」的标记时按标记给。
  「没找到」里混着漏判、分不开的，字段说明里写明混的是哪一侧。
  ⑤ 列表、名字：一个都没有、或者按规则就是空的，给空列表、空字符串，不给 `None`。
  空列表、空字符串里混着「找了没认出来」、或者「真没有」和「没读出来」分不开的，字段说明里写明。
  ⑥ 东西本身在画面上、只是换算要用对局状态里记下的布局的，照给，字段说明里写明来路；对局状态里没有布局、
  或者画面上的东西这一帧没读到的时候给 `None`（例：主角光环选择画面后排那一排的点位——点位是画面上的，
  按几格排取自对局状态里记的后排格数，没有记录时是 `None`）。
  画面上根本看不见、只能从对局状态或别的表里取的数，属于范围外，不返回（例：备战席容量，画面上没有这个数）。
  ⑦ 按游戏规则由位置或卡类定下来的值照给，字段说明里写明。判据：不依赖这一帧的读数，按规则恒成立
  （例：位面详情节点条的最后一格恒为首领节点；阿哈装备卡和特殊效果卡的 `faction` 恒为空字符串，装备没有阵营）。
  识别器交回的读数同这两条。

现在登记了观察器的画面都在货币战争。观察器的公共部分（取对局上下文、调底层函数、回执和原因的先后）在 `currency_war/operations/cw_screen/cw_screen_observer.py`，一个画面一个子类；bot 的画面 op 和观察器调的是同一个底层函数——它先认一遍，再按认到的读数写对局状态：

- 备战家族五个：`货币战争-备战`、`货币战争-备战-免战`、`货币战争-备战-选择主角`、`货币战争-备战-茶歇预告`、`货币战争-备战-开商店`。底层函数 `cw_screen_prep_observer.py::observe_prep_screen`，认一遍是 `currency_war/obs/cw_observe_full.py::read_prep_frame`。
- 简报 `货币战争-简报`。底层函数 `cw_screen_briefing_observer.py::observe_briefing_screen`，认一遍是 `currency_war/obs/cw_briefing_obs.py::read_briefing_frame`。
- 投资环境 `货币战争-投资环境`。底层函数 `cw_screen_invest_env_observer.py::observe_invest_env_screen`，认一遍是 `currency_war/obs/cw_invest_env_obs.py::read_invest_env_frame`。
- 投资策略 `货币战争-投资策略`。底层函数 `cw_screen_invest_strategy_observer.py::observe_invest_strategy_screen`，认一遍是 `currency_war/obs/cw_invest_strategy_obs.py::read_invest_strategy_frame`。
- 结算三个画面：`货币战争-结算`（带「继续挑战」的那一页）、`货币战争-结算-终局`（局终页：通关首屏和败局页是同一个画面）、`货币战争-挑战失败`（团灭页）。底层函数 `cw_screen_settlement_observer.py::observe_settlement_screen`，认一遍是 `currency_war/obs/cw_settlement_obs.py::read_settlement_frame`。bot 这边读结算画面的是战斗等待状态机 `cw_screen_battle_wait.py::CwScreenBattleWait._record_round_outcome`：它调同一个认一遍和同一个上报函数 `report_settlement_frame`，不调底层函数本身——读完和上报之间夹着只有 bot 才有的事（拼遥测行、把第一页暂存的进度并进去、用带稳定门的读法读金币、结算后的条件发放）。
- 结算演出页 `货币战争-结算-演出`（一场战斗打完先弹出的开场动画页，按钮还没出来；三类结算页前面都有它）。底层函数 `cw_screen_settlement_observer.py::observe_settlement_anim_screen`，读法是 `currency_war/obs/cw_settlement_obs.py::read_settle_anim_progress_delta`（心形宝石旁带正负号的数）。这个画面在对局状态里没有字段：底层函数只读不写，回执恒为「没写」并带这个画面的原因（「结算演出的读数不写进对局状态，看读数就行」）——这个数是动画进行中的值，不是结算真值。
- 开拓商店 `货币战争-备战-开拓商店`。底层函数 `cw_screen_train_shop_observer.py::observe_train_shop_screen`，认一遍是 `currency_war/obs/cw_trainshop_obs.py::read_trainshop_frame`。有对局上下文的实时帧写三个字段：开拓力余额 `train_shop_balance`、商品池四槽 `train_shop_cards`（每槽 `{slot, kind, card}`，与给 agent 的读数 `shop_cards` 同形；不存坐标——四个商品槽是画面档固定矩形，点击点由动作 op 按画面档直算；面板是展示卡形态或认不出形态时置空，离开画面清掉）、本局累计消费进度 `train_shop_spent`（帕姆王进度「N/500」的 N）。余额和进度读不到时不写那一个。这三个字段只有这一处写：买商品、刷新两个动作 op 不写，真值归下一帧读数覆盖。bot 不用开拓商店（主循环只收起面板），不走这里。读数过程抛异常时照上面「异常不吞」那条整次报错。
- 黑市商店面板 `货币战争-备战-黑市商店`。底层函数 `cw_screen_black_market_observer.py::observe_black_market_screen`，认一遍是 `currency_war/obs/cw_black_market_obs.py::read_black_market_frame`（金币余额 + 轮换商品、招牌商品各商品卡的名字、金币价、点击点）。这个画面在对局状态里没有字段：底层函数只读不写，回执恒为「没写」并带这个画面的原因（「黑市商店的读数不写进对局状态，看读数就行」）。读这个画面的另外只有 bot 收回面板的画面 op `CwScreenBlackMarketClose`，它只点面板外的空白，不读商品。价格按「整帧识别 → 先裁剪 → 裁下来放大」三级读（整帧识别会漏掉白字价格的那一帧）。画面档现在只建了每个区的第 1 个商品位，读数也只读这一位。
- 聘用书选择弹窗 `货币战争-备战-聘用书选择`。底层函数 `cw_screen_hire_letter_observer.py::observe_hire_letter_screen`，认一遍是 `currency_war/obs/cw_hire_letter_obs.py::read_hire_letter_frame`（标题里的费用档 + 四张候选卡的名字、卡上的羁绊名、试用标、点击点）。这个画面在对局状态里没有字段：底层函数只读不写，回执恒为「没写」并带这个画面的原因（「聘用书选择的读数不写进对局状态，看读数就行」）。这个弹窗不在 bot 的分发清单里，bot 没有读它的地方。名字归一到角色名单、羁绊名归一到羁绊名单，对不上名单的保留识别原文。
- 备战-奇遇介绍浮层 `货币战争-备战-奇遇介绍`。底层函数 `cw_screen_adventure_intro_observer.py::observe_adventure_intro_screen`，认一遍是 `currency_war/obs/cw_adventure_intro_obs.py::read_adventure_intro_frame`（伙伴名牌 + 伙伴说明气泡 + 「本局奇遇」下方的具体效果原文）。这个画面在对局状态里没有字段：底层函数只读不写，回执恒为「没写」并带这个画面的原因（「奇遇介绍的读数不写进对局状态，看读数就行」）。bot 处理这个浮层时只点空白关掉，不读文字。
- 难度确认 `货币战争-难度确认`。底层函数 `cw_screen_difficulty_confirm_observer.py::observe_difficulty_confirm_screen`，认一遍是 `currency_war/obs/cw_difficulty_confirm_obs.py::read_difficulty_confirm_frame`（左上职级代号 + 焦点带当前档位序号 + 底部敌人难度数值；三块读区先走全屏识别缓存，漏检再裁剪重读。档位号排除锁图标误读，两道：识别框的中心落在锁图标区域「标识-当前档位锁定」里的，排除；锁图标在场（这块模板区域过线）时，与这块区域的相交面积达到框面积 `LOCK_OVERLAP_RATIO` 的识别框也排除——裁剪重读会把锁图标和档位号认成一个框，读出一个错的数。两遍读下来都没有有效框、锁图标又在场，从这块区域右缘往右 `TIER_REREAD_GAP_PX` 像素起重读一遍；还读不出，档位序号给空）。开局前切换与确认阶段不写对局状态：底层函数只读不写，回执恒为「没写」并带这个画面的原因（「难度确认的读数不写进对局状态，看读数就行」）。bot 开局入口 `CwEntryStart` 读职级时共用同一模块的 `read_selected_difficulty`。
- 遭遇敌人信息 `货币战争-遭遇敌人信息` 与敌人信息浮层 `货币战争-敌人信息浮层`。底层函数 `cw_screen_enemy_info_observer.py::observe_enemy_info_screen`，认一遍是 `currency_war/obs/cw_enemy_info_obs.py::read_enemy_info_frame`（底部基础敌人难度与遭遇加成 + 词缀列表〔逐条纠名到词缀名单、带「侵蚀」前缀变体不向无前缀折叠、纠不回保留原文〕+ 右侧选中敌人名；遭遇敌人信息另读顶部遭遇页签与激活态）。这两个画面在对局状态里没有写入项：底层函数只读不写，回执恒为「没写」并带同一个原因（「敌人信息浮层的读数不写进对局状态，看读数就行」）。bot 的关闭 op `CwScreenEnemyInfo` 只点右上关闭钮，不读画面内容。
- 梦境交织共舞 `货币战争-备战-梦境交织共舞`。底层函数 `cw_screen_dream_dance_observer.py::observe_dream_dance_screen`,认一遍是 `currency_war/obs/cw_dream_dance_obs.py::read_dream_dance_frame`(候选卡带三子带 OCR:候选卡、已选择标记归属、红提示条)。bot 的画面 op `CwScreenDreamInterweaveSelect` 调同一个底层函数。这个画面在对局状态里有三个槽(候选/选中下标/已选满),弹窗离屏时整体清空。
- 位面详情 `货币战争-位面详情`。底层函数 `cw_screen_plane_detail_observer.py::observe_plane_detail_screen`，认一遍是 `currency_war/obs/cw_plane_detail_obs.py::read_plane_detail_frame`（节点条、正在看第几个位面、详情条节点编号里的位面号、详情条类型名和首领大图标、词缀横条、敌人难度）。上报两样：敌人词缀走原有的写门 `report_screen_plane_intel_obs`（对局状态里还没有词缀才写；是随机猜出来的那份就换成读到的；这一帧一个词缀名都没读出来时不报，不拿空名单去抹掉猜出来的那份）；详情条选中的是首领节点、大图标认出了名字、并且「正在看第几个位面」有两样读数说的是同一个位面（位面卡上的环、详情条节点编号）时，把首领名填进对局状态里那个位面的空格（`report_plane_boss_obs`，已有名字的不动）。只有一样读数时不填：填错一格以后没有东西会改回来。bot 这边读位面详情的是接管补采的画面 op `cw_screen_plane_intel.py::CwScreenPlaneIntel`：它连看三个位面才一起上报，调的是同一个认一遍和同一个写门，不调底层函数本身。
- 主角光环选择 `货币战争-主角光环选择`。底层函数 `cw_screen_aura_select_observer.py::observe_aura_select_screen`，认一遍是 `currency_war/obs/cw_aura_select_obs.py::read_aura_select_frame`（左右两张光环卡的名字逐格归一到名单、中央主角槽里的角色、右下角持有金币）。候选名单逐格写认不出已落地：光环名单每帧整写（认不出的格〔读不到字或过不了归一门〕写认不出标记，回执 `unknown_slots.options` 列格号），选中卡位与主角槽角色照常写；预览槽区域没建档（配置问题）= 不写。
- 星徽秘典弹窗 `货币战争-星徽秘典弹窗`。底层函数 `cw_screen_bookcard_observer.py::observe_bookcard_screen`，认一遍是 `currency_war/obs/cw_bookcard_obs.py::read_bookcard_frame`（四张卡的阵营名归一 + 点击点）。
- 武装箱选择 `货币战争-备战-武装箱选择`。底层函数 `cw_screen_box_pick_observer.py::observe_box_pick_screen`，认一遍是 `currency_war/obs/cw_box_pick_obs.py::read_box_pick_frame`（四张卡的装备名归一 + 点击点）。
- 专家邀请函 `货币战争-备战-专家邀请函`。底层函数 `cw_screen_expert_invite_observer.py::observe_expert_invite_screen`，认一遍是 `currency_war/obs/cw_expert_invite_obs.py::read_expert_invite_frame`（四卡羁绊 + 点击点 + 现金点）。阵容的羁绊计数不读画面，底层函数从对局状态里取。
- 幕后茶歇 `货币战争-幕后茶歇`。底层函数 `cw_screen_tea_break_observer.py::observe_tea_break_screen`，认一遍是 `currency_war/obs/cw_tea_break_obs.py::read_tea_break_frame`（标题判态 + 按态读选项）。标题读缺、选项读缺 = 不写。
- 遭遇节点 `货币战争-遭遇节点`。底层函数 `cw_screen_encounter_observer.py::observe_encounter_screen`，认一遍是 `currency_war/obs/cw_node_obs.py::read_encounter_frame`（候选卡 + 「剩余次数」）。候选读缺 = 不写。
- 补给 `货币战争-补给`。底层函数 `cw_screen_supply_node_observer.py::observe_supply_node_screen`，认一遍是 `currency_war/obs/cw_node_obs.py::read_supply_frame`（各列选项、「剩余次数」、顶部节点条）。底层函数先按顶部节点条锚定本节点，读到选项再上报；选项读缺 = 不写。
- 策划事件 `货币战争-银狼升星`。底层函数 `cw_screen_yinlang_observer.py::observe_planner_screen`，认一遍是 `currency_war/obs/cw_planner_obs.py::read_planner_frame`（左右两卡的文字）。卡区没建档 = 不写。
- BOSS 简报 `货币战争-BOSS简报`。底层函数 `cw_screen_boss_briefing_observer.py::observe_boss_briefing_screen`。这个画面不读内容：上报 = 把当前节点直定成首领节点，再跑一次首领节点的环境条件发放检查。
- 位面过渡 `货币战争-位面过渡`。底层函数 `cw_screen_plane_transition_observer.py::observe_plane_transition_screen`，认一遍是 `currency_war/obs/cw_plane_transition_obs.py::read_plane_transition_frame`（金色圆盘是哪个位面 + 底部节点行 + 推进点）。节点行每次从画面上找圆定格数（格数不固定），走过 / 没走过按圆心亮暗分，没走过的用官方图标库认图标——图标匹配和位面详情共用 `currency_war/obs/cw_node_icon_matcher.py`。读到节点序列才写：现行链（`evidence='transition_row'`，位面 = 金色圆盘的位面）；开局的过渡屏（位面 1、没有走过的格子）另写基线链；再按位合并进节点台账（来源 `transition_row`）。位面号看不出 / 一格都没读到 = 不写。
- 茶歇对话 `货币战争-茶歇对话`。底层函数 `cw_screen_adventure_dialog_observer.py::observe_adventure_dialog_screen`，认一遍是 `currency_war/obs/cw_adventure_dialog_obs.py::read_adventure_dialog_frame`（按「标识-对话箭头」在不在分子态：对话页读伙伴名、取箭头中心；箭头不在场读选项卡页的选项）。伙伴名写 `adventure_partner_name`，读到选项卡时写 `adventure_card_opts` 和 `adventure_card_opts_xy`；两样都没读到 = 不写。bot 的画面 op `CwScreenAdventureDialog` 的观察、分诊、两段式三个节点都调同一个底层函数。这个画面的识别标志只有箭头，选项卡页没有箭头，`analyze_screen` 在选项卡页上认不出这个画面——观察器这条路实际只在对话页上跑。

## 画面额外识别器（per-screen recognizer）

`analyze()` 在画面**精准命中**且**没有登记观察器**时,按 `screen_name` 查注册表调用该画面声明的**额外识别器（recognizer）**,做该画面特有的额外识别,把结构化领域事实塞进 `AnalyzeScreenResult.extras` 回传。这是 per-screen **注册机制 + 自动加载**:od-dev-write-backend skill §3.1（server 给领域事实）。

- **契约在公共包**:`one_dragon/base/screen/screen_recognizer.py` 的 `ScreenRecognizer`（类属性 `screen_name` + `recognize(ctx, image, screen_info) -> dict | None`）+ `ScreenRecognizerRegistry` + `RecognizerScanResult`。游戏无关,ZZZ 可复用。
- **扫描器在 SR backend**:`screen_recognizer_scan.scan_recognizers(ctx, refresh=False)` 镜像 `operation_registry.scan_operations`（`_SCAN_ROOTS` + rglob + `__module__` 守卫 + 模块级 `_CACHE`）,扫描 `sr_od.operations` + `sr_od.application`,挑 `ScreenRecognizer` 子类 → **无参实例化** → 按 `.screen_name` 注册（唯一差异:op 扫描纯反射不实例化,recognizer 扫描会 `attr()` 实例化,故 recognizer `__init__` 必须无副作用零参数）。惰性,首次精准命中触发整树扫描,之后 `dict.get`。
- **接入**:`backend_context.analyze()` 精准命中、没有观察器时 `get_recognizer(ctx, screen_name)` → `recognizer.recognize(...)`;整个查表+调用包在 try 里,**任一步异常 → `extras=None`,绝不中断 analyze**（错误隔离）,`json.dumps(extras)` 校验防非序列化值漏到序列化层。
- **并发安全(关键)**:识别器这条路不写状态,`analyze_screen` 也不查 `run_slot`,所以 `recognize` 必须是**纯读**:不写 `self.`、不写模块全局、不读写 `cw_match.session`。要写状态的画面走上一节的观察器,不往识别器里加。
- **读数怎么给**:识别器交回的读数,和画面观察器同两条规矩——见上一节「画面的识别范围有界定」「给 agent 的读数不补默认值」。
- 新增画面识别器（怎么写 / 放哪 / 契约）见 [screen-recognizers.md](screen-recognizers.md)。

货币战争的画面都登记观察器，不登记识别器：货币战争新画面的读法直接做成画面观察器（两边调同一个函数），不往识别器里加。识别器留给只交回读数、不写对局状态的画面。

## 适配器

MCP 与 HTTP 只做传输适配：

- MCP 基础工具在 `mcp/app.py`，应用运行 + 自定义 op 工具在 `mcp/service_app.py`，账号实例工具在 `mcp/instance_app.py`，prompt 在 `mcp/prompts.py`。不下发 server instructions：多数 agent 客户端不把它交给模型。agent 必须知道的口径（查询工具共用的返回外壳 `status` / `message` / `data` 的含义、画面坐标的约定这类几个工具共用的内容）写在其中一个最贴切的工具说明里，其余工具用工具名指过去。
- HTTP 基础端点在 `http/routes.py`，应用运行 + 自定义 op 和 `/health` 在 `http/service_routes.py`。
- 应用运行类 tool / 端点只调 `SrBackendContext` 公开方法；自定义 op 类 tool / 端点额外经 `operation_registry` 校验后经 `start_run` 提交（op 路径）。
- 角色与光锥两个查询工具、货币战争角色查询的常规技能字段，经收敛层的方法取数，适配器不自己建服务。

## 进程模型

- `entry/server.py` 是 headless server 入口，会创建独立 `SrContext`。
- GUI 主程序仍是另一个入口；「开发工具 -> MCP 服务」页面启动的是本机 server 子进程。
- 当前只保证同一 server 进程内的运行互斥；GUI 主进程与外置 server 子进程之间不做跨进程互斥。

## 路线图（尚未实现）

- 事件推送：WebSocket / SSE 或 MCP notifications。
- 更多 game 感知与交互 tool。
- 更完整的 AI 操作范式。

## 相关文档

- [README.md](README.md) - 总览
- [http.md](http.md) - HTTP 适配器
- [entry.md](entry.md) - 服务入口
