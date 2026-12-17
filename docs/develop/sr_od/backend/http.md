# HTTP 适配器

> 把 `SrBackendContext`（见 [architecture.md](architecture.md)）以 **HTTP** 暴露。它是 **web 前端 + skill 的共同目标**——任何能发 HTTP 的客户端（含 AI 经 Bash / curl）都能用；MCP 客户端另走并行的 MCP 适配器（结构见 [architecture.md](architecture.md)「适配器」节，接入配置见 [entry.md](entry.md)「接入 MCP 客户端」节）。两个适配器并行、共享同一 backend。

## 端点

按作用对象分前缀：`/game/*` 直接作用于游戏（窗口 / 画面 / 启动 / 自定义 op 运行）、流程类（`/app/*`）与账号类（`/instances/*`）端点未做、属路线图（账号切换的收敛层方法与 MCP 工具已有）、`/health` 用于本机服务探测。

| 方法 | 端点 | 委托 | 返回 |
|---|---|---|---|
| GET | `/health` | backend 进程探测 | `{"ok": true, "server": "sr_od", "ready": bool}` |
| GET | `/game/window` | `backend.check_window()` | `WindowStatus` JSON |
| GET | `/game/analyze?save_image=&move_mouse=` | `backend.analyze()` | `AnalyzeScreenResult` JSON（`save_image=true` 实时模式多带 `screenshot_path`;精准命中画面若登记了画面观察器，多带 `extras`、`extras_doc` 和这一次写对局状态的结果 `state_sync`，见 [architecture.md](architecture.md)「画面观察器」节；没有观察器、注册了额外识别器的，多带 `extras`、`extras_doc`，见 [screen-recognizers.md](screen-recognizers.md)） |
| POST | `/game/enter?block=` | `backend.start_run('http', op_factory)` | `block=true`（默认）：终态 `{"success": bool, "result": 文本}`；`block=false`：受理 `{"started": true, ...}`；并发拒绝返 `{"started": false, ...}` |
| GET | `/game/applications` | `backend.list_applications()` | 当前激活实例一条龙应用清单（一条龙入口本身 + 进一条龙列表的应用，没启用的也在内；不进一条龙列表、只能单独运行的应用不在清单里）和当前选中的独立应用（只读；入口先对齐，不做运行前的全量刷新） |
| POST | `/game/run/one-dragon?block=` | `backend.run_one_dragon('http')` | 默认返受理 `{"started": true, ...}`；`block=true` 等待结束返终态 `{"success": bool, "result": 文本}` |
| POST | `/game/run/standalone?app_id=&block=` | `backend.run_standalone_app('http', app_id)` | `app_id` 为空时使用当前激活实例里选中的独立应用;返回形态同 `/game/run/one-dragon` |
| GET | `/game/operations` | `operation_registry.scan_operations(ctx)` + `compact_operation_list` | 定位符紧凑列表（`{total, count, operations[], failures[], hint}`；元素无同名类时为类名短名、冲突时为完整 op_id，可直接传 describe/run；`?query=` 按完整 op_id 子串过滤大小写不敏感；与 MCP `list_operations` 同数据单源——MCP 面为 Out 包装（去 count/hint，见 schemas.py `OperationListOut`），参数 schema 走 `/game/operations/describe`） |
| GET | `/game/operations/describe?op_id=` | `operation_registry.describe_operation(ctx, op_id)` | 单个 op 参数 schema（每参数标 `json_serializable` + `coercible` + 整体 `debuggable`）；`op_id` 亦接受类名短名，多命中返 `{ambiguous: True, matches[]}`，未找到报错附相似类名；与 MCP `describe_operation` 同数据单源（MCP 面为 Out 包装，去 hint） |
| GET | `/game/operations/flow?op_id=&mermaid=` | `operation_flow.describe_operation_flow(op_id, mermaid)`（纯反射不实例化，不依赖 backend 就绪） | 节点流转图：`{op_id, class_name, module, start_node, node_count, edge_count, flow, mermaid, nodes[], edges[], diagnostics[], notes[]}`——`flow` 文本图（BFS 执行序 + 汇聚点入边标注 + 断名边挂 to 侧）、`diagnostics` 静态诊断（error=运行时必炸 / warn=结构可疑）、`mermaid=true` 多带 flowchart 源码；完整 op_id 可查 Application 类；与 MCP `describe_operation_flow` 同数据单源（MCP 面为 Out 包装，多命中形态去 hint，见 schemas.py `FlowOut`） |
| POST | `/game/run/operation?op_id=&block=` | `operation_registry.resolve_unique_op` + `validate_args` 校验 + 经 `start_run` 提交（op 路径；实例化前与 MCP `run_operation` 同走 `coerce_params` 规整参数） | 默认返受理;`block=true` 等结束返终态 `{"success": bool, "result": 文本}`;`args` 走 JSON body;`op_id` 亦接受类名短名，多命中拒绝并列候选 op_id |
| GET | `/game/status` | `backend.query_status()` | `RunStatusResult` JSON |
| POST | `/game/stop` | `backend.stop()` | `{"stopped": bool, ...}` JSON |
| POST | `/game/close` | `backend.close_game()` | `{"success": true, "result": 文本}` JSON；窗口未就绪返回 503 |

要点：

- `routes.py` 放基础 game handler 与总注册入口；`service_routes.py` 放应用运行、自定义 op 和 `/health` 这组服务端点。
- 处理器调 backend 走 `asyncio.to_thread`；`BackendNotReadyError` 统一返回 503 JSON。
- `/game/analyze?save_image=true`（实时模式）让 backend 顺手存盘 + 响应多带 `screenshot_path`；默认 `false` 不落盘，离线模式忽略。取图统一走此入口（识别与落盘同一帧）；独立截图端点 `/game/capture` 已按此裁定退役。`move_mouse=true`（默认）时实时模式在截图前先把鼠标光标停到停放点，`analyze` 自己只截一张（观察器读数链里「读数不稳时再读一帧」的门会按需再截，光标全程停在停放点）；传 `move_mouse=false` 不动鼠标，读悬停才出现的浮层时用。`state_sync` 写明这一次的状态写没写进去、不能用的话原因是哪一句（通用的两种取值和个别画面自己的一句，见 [architecture.md](architecture.md)「画面观察器」节）；`state_sync.unknown_slots` 说哪几格有东西但认不出。`/game/analyze` 的响应是**手搓 JSON dict**（显式枚举字段,非自动序列化 dataclass）,故新增 `extras` 等字段时**必须在 `handle_game_analyze` 的响应 dict 里显式补**(否则 HTTP 静默丢字段);这点与 MCP 侧（MCPServer 自动序列化 dataclass）不同 —— 两适配器序列化方式差异,MCP 自动带、HTTP 要手补（od-dev-write-backend skill §1.1 对称落层）。
- 所有运行端点（`/game/enter`、`/game/run/one-dragon`、`/game/run/standalone`、`/game/run/operation`）经**同一个 `RunSlot`** 异步派发：op 路径（`enter` / `operation`）槽自管生命周期，app 路径（`one-dragon` / `standalone`）委托 `run_application`。
- 自定义 op 端点：`op_id` 走 query 参数（`?op_id=...`），`args` 走 JSON body（整体 body 即 args 字典，空 body 时 `args={}`）；`block` 走 query。**业务失败一律 `200 + body 内 error/started 标志`**（`op_id` 不存在 / 非 Operation / 参数校验失败 / 并发拒绝），不引入 400/404/409；仅 `BackendNotReadyError` 返 503。
- 调用前对齐与配置刷新：账号相关端点调用前先对齐当前激活实例——`/game/enter`、`/game/run/operation` 在 `start_run` 提交前对齐；一条龙 / 独立应用在方法入口就绪校验后对齐、再读「选中的独立应用」；列应用在方法入口对齐。app 路径在 `run_application` 前（槽线程内、`_start` 已赢锁后）经刷新钩子重载配置缓存——启用实例没变时也重载，界面上改过的实例级配置在运行前生效；拒绝路径不进 `_run`、不刷新。只读端点在方法入口对齐，不做运行前的全量刷新。
- `/game/status` 和 `/game/stop` 是统一运行态入口，覆盖 op 路径与 app 路径两类后台任务。
- GUI「开发工具 -> MCP 服务」页面用 `/health` 探测本机 server 是否已经启动，用 `/game/status` 展示当前运行状态。
- skill 教 AI 经 Bash / curl 打这些端点（通用，任何 AI 工具可用）。

## 与 MCP 的关系

| | HTTP | MCP |
|---|---|---|
| 消费者 | web 前端、脚本、skill / Bash | MCP 客户端 |
| 调用方式 | REST | tool-call |
| 共享对象 | 同一个 `SrBackendContext` | 同一个 `SrBackendContext` |

运行态三件套**对称暴露**：`/game/enter` ↔ `open_game`、`/game/status` ↔ `get_run_status`、`/game/stop` ↔ `stop_run`，两侧调同一 backend 方法（od-dev-write-backend skill（对称落层）），跨适配器状态共享同一 `RunSlot`（HTTP 触发的运行 MCP 也能查到）；应用运行端点对应 `run_one_dragon` / `run_standalone_app` / `list_applications`；自定义 op 运行入口对应 `list_operations` / `describe_operation` / `run_operation` / `describe_operation_flow`（`/game/operations` ↔ `list_operations`、`/game/operations/describe` ↔ `describe_operation`、`/game/operations/flow` ↔ `describe_operation_flow`、`/game/run/operation` ↔ `run_operation`）。

## 路线图（尚未实现）

- 事件推送（WebSocket / SSE）：订阅 `subscribe_events`，推日志 / 运行状态给 web 前端。
- `/app/*`（跑一条龙流程）、`/instances/*`（账号切换）端点；账号切换的收敛层方法与 MCP 工具已实现（`list_instances` / `switch_instance`），HTTP 端点未做。

## 相关文档

- [architecture.md](architecture.md) - backend 方法定义与 MCP 适配器
- [entry.md](entry.md) - 服务入口、接入 MCP 客户端
