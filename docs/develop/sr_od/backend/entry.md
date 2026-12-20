# 服务入口

> `SrBackendContext` 的进程入口：装配 backend + MCP / HTTP 适配器，uvicorn 运行。本地 headless 入口见下；远程 SSH daemon（管本入口启停）见 [remote-ssh.md](remote-ssh.md)。

## 命令行运行

```shell
uv run --env-file .env python -m sr_od.backend.entry.server --host 127.0.0.1 --port 24001
```

如果项目根目录没有 `.env`，可省略 `--env-file .env`：

```shell
uv run python -m sr_od.backend.entry.server --host 127.0.0.1 --port 24001
```

以上都不带 `--mode`，默认玩家模式；开发模式加 `--mode dev`：

```shell
uv run python -m sr_od.backend.entry.server --host 127.0.0.1 --port 24001 --mode dev
```

运维要点（任何启动途径通用）：

- **detached 启动**（如 PowerShell `Start-Process`）优于挂在会话子树下前台跑——前台进程随会话结束连坐；detached 后 server 常驻。detached 不重定向 stdout，判死活看进程列表 + `.log/mcp_server.log`（框架日志，当次现场）；`.log/stdout.log` 是追加模式的 stdout 兜底，尾部内容可能来自历史启动，勿作当次现场判读。
- **重启前确认旧进程已停**（端口 24001 被占直接起会绑不上）：`Stop-Process` 按 PID，或经 daemon 的 stop 工具（daemon 有对局守卫；无 daemon 的环境自行确认无运行中 run 再停）。

启动流程：

1. 创建 `SrContext()`。
2. 创建 `SrBackendContext(ctx)`。
3. `await backend.start()` 在线程池中执行同步初始化。
4. 注册 MCP `/mcp` 和 HTTP 路由（`/health`、`/game/*`，含应用运行与自定义 op 端点，详见路由总览）。
5. `uvicorn.serve` 监听本机端口。
6. 关闭时调用 `backend.shutdown()`。

## 路由总览

同一进程同时挂载 MCP（tool-call）和 HTTP（REST）两套适配器，共享同一个 `SrBackendContext`：

| 适配器 | 入口 | 能力 |
|---|---|---|
| MCP | `POST /mcp`（streamable-http） | 感知/操作 + 应用运行 + 账号实例 + 自定义 op 运行 + 米游社账号 + 帮助指南；工具契约以各 tool docstring 为准（注册入口 `src/sr_od/backend/mcp/app.py`） |
| HTTP | `GET /health` | 本机服务探测（GUI「MCP 服务」页用） |
| HTTP | `GET /game/window` `/game/analyze` | 窗口状态 / 画面分析 |
| HTTP | `POST /game/enter?block=` | 打开游戏（op 路径） |
| HTTP | `GET /game/applications` | 应用列表（只读） |
| HTTP | `POST /game/run/one-dragon?block=` `/game/run/standalone?app_id=&block=` | 一条龙 / 独立应用（app 路径） |
| HTTP | `GET /game/operations` `/game/operations/describe?op_id=` | 自定义 op 列表 / 单个 op 参数 schema |
| HTTP | `POST /game/run/operation?op_id=&block=` | 运行自定义 op（`args` 走 body；业务失败 200+body） |
| HTTP | `GET /game/status` `/game/stop` `/game/close` | 运行状态 / 停止 / 关闭游戏 |

路由分两层注册：`http/routes.py` 注册基础 `/game/*` handler，`http/service_routes.py` 注册应用运行、自定义 op 与 `/health`。每个端点的语义见 [http.md](http.md)。

CLI 参数：

- `--host`：默认 `127.0.0.1`。
- `--port`：默认 `24001`。
- `--mode`：MCP 运行模式，`player`（默认，只暴露游戏内容工具）/ `dev`（额外暴露维护类工具）；进程级状态，切换需重启 + MCP 客户端重连。

## GUI 启动

GUI 的「开发工具 -> MCP 服务」页面提供本机 server 管理：

- 探测：请求 `http://127.0.0.1:<port>/health`。
- 启动：在项目根目录执行 `uv run python -m sr_od.backend.entry.server --port <port>`；如果项目根目录存在 `.env`，会自动补上 `--env-file .env`。不带 `--mode`，即默认玩家模式；需要开发模式时经 daemon 启动或手动命令行加 `--mode dev`。
- 停止 / 重启：查找并管理 `sr_od.backend.entry.server` 进程。
- 日志：`.log/stdout.log`，默认关闭 uvicorn access log;uvicorn logger 族经 log_config=None 不自配 handler,统一归 .log/mcp_server.log 单一信道，避免状态轮询刷屏。
- MCP 地址：`http://127.0.0.1:<port>/mcp`。
- 当前运行状态：请求 `http://127.0.0.1:<port>/game/status`。

页面会低频轮询 `/game/status`，并尾读 `.log/stdout.log` 到消息框；这些日志只用于 GUI 展示，不通过 MCP tool 返回给 agent。GUI 会过滤自身轮询、`GET /mcp` 探测和 Windows 连接重置这类噪音，并限制消息框保留行数，避免长时间打开后卡顿。

这个 GUI 页面管理的是一个本机 server 子进程，不是把 MCP server 嵌进 GUI 主进程。当前不做 GUI 主进程与 server 子进程之间的跨进程运行互斥。

## `.env`

`uv run --env-file .env ...` 会要求项目根目录存在 `.env`。如果本地没有 `.env`，命令会在启动前报错。GUI 启动会先判断 `.env` 是否存在；命令行手动启动时，开发环境可以按项目需要创建 `.env`，或在不需要环境变量的场景下省略 `--env-file .env`。

## 进程模型

- server 进程独立持有一个 `SrContext`。
- 每个进程内通过运行槽保证同进程单跑道。
- 常驻 `SrContext` 可避免 OCR 冷启动成本。识别模型不随服务启动加载：进程里第一次用到的时候建一次，之后复用，见 [../screen_state/yolo_screen_detector.md](../screen_state/yolo_screen_detector.md)。

## 依赖（dev 组）

- `mcp`：MCPServer / streamable-http。
- `uvicorn`：ASGI server。

## 远程 SSH

远程 SSH 场景由 daemon 管 server 启停，详见 [remote-ssh.md](remote-ssh.md)。

## 接入 MCP 客户端

主 server 是标准 streamable-http，任何 MCP 客户端都可挂载；先按上文启动本机 server，再在客户端新增服务器（只实现 streamable HTTP，不是 STDIO；本机接口无鉴权，不需要 token / headers）：

- **Claude Code**：`claude mcp add --transport http sr_od http://127.0.0.1:24001/mcp`
- **Codex GUI**：名称 `sr_od`、类型 `Streamable HTTP`、URL `http://127.0.0.1:24001/mcp`，令牌 / 头 / 启动命令留空
- **DSH**：项目根 `.dsh/mcp.servers.yml` 写 `servers: sr_od: {transport: streamable-http, url: http://127.0.0.1:24001/mcp}`（不入库，本地建）

MCP 客户端只负责连接已启动的 server；启动 / 停止 / 重启由 GUI「MCP 服务」页、命令行或 daemon 负责。运行模式（player / dev）随启动命令的 `--mode` 决定。

## 开机自启（主 server）

- 启动脚本：`tools/mcp/start_mcp_server.ps1`（默认 host 127.0.0.1 / port 24001，stdout 日志写 `.log/stdout.log`，与 GUI / daemon start tool 同路径）。
- 装自启快捷方式：`.\tools\mcp\create_mcp_server_startup_shortcut.ps1` —— 在 Startup 文件夹建 `SR OD MCP Server.lnk`，登录后隐藏窗口调上面脚本；卸载即删该 `.lnk`。
- 与 daemon 开机自启（[remote-ssh.md](remote-ssh.md)）相互独立、可共存；daemon 的 start 工具按命令行检测进程已存在则跳过，不会重复拉起 / 端口冲突。

## 相关文档

- [architecture.md](architecture.md) - backend 生命周期和进程模型
- [http.md](http.md) - HTTP 端点
- MCP/HTTP 开发方法论（tool 设计 / 实现 / 工具集实践 / 日志）：`od-dev-write-backend` skill（公共仓 OneDragon-Skills，本项目经 `.agents/skills/` junction 挂载）
