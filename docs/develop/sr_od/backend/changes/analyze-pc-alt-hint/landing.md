# analyze-pc-alt-hint 落地

## 完成前常规检查（各阶段完成判据引用本节，不复述）

- `uv run ruff check` 对本阶段改动文件全部通过；
- 本阶段直接受影响测试全量一次通过（`uv run pytest` 相关子集，路径见各阶段）；
- 测试仓（sr-od-test，独立 git 仓）同步改动随本阶段提交；
- 提交：逐文件点名 `git add`（禁 `-A`/目录级），commit message 含阶段号；提交后 `git show --stat` 复核入库面 = 申报面；
- 检查项来源 = 项目 AGENTS.md「测试规范」「提交流程与协作边界」节。

## 3.1 代码与测试落地
**范围**：按 design.md §2.2–§2.4 实现——`schemas.py` 加 `AnalyzeScreenResult.pc_alt` 与 `AnalyzeScreenOut.pc_alt`（描述逐字用 §2.2）；`backend_context.py` `analyze()` 按 §2.3 填值；`mcp/app.py` `click_game` 按 §2.4 改两处文案（工具描述末段 + 参数 `pc_alt` Field description）。同步测试：`test_backend_context.py` 现有 analyze 精准/模糊用例补 pc_alt 断言（精准命中建档 pc_alt=true 的画面 → True；模糊候选 → False；精准命中建档 pc_alt=false 的画面 → False），`test_schemas.py` 补字段默认值断言，`test_mcp_app.py` 补透传断言。**不含**：实机验证（阶段 3.2）、正本更新（末阶段）、HTTP 侧代码（零改动，自动同步）。
**设计依据**：design.md §2.1–§2.5
**文件面**：`src/sr_od/backend/schemas.py`、`src/sr_od/backend/backend_context.py`、`src/sr_od/backend/mcp/app.py`、`sr-od-test/test/sr_od/backend/test_backend_context.py`、`sr-od-test/test/sr_od/backend/test_schemas.py`、`sr-od-test/test/sr_od/backend/test_mcp_app.py`
**依赖**：无
**优先级建议**：9
**完成判据**：
- analyze 返回行为对照 design.md §2.3 填值规则（精准/模糊/离线三路径）；
- 新增测试断言 `pc_alt` 字段存在、默认值 False 与 §2.3 填值行为（精准/模糊/离线）；§2.2/§2.4 描述文案不进测试断言（测试纪律不锁文案），文案正确性以 design §2.2–§2.4 对照 review 验收；
- 完成前常规检查（本文首节）——测试子集：`uv run pytest sr-od-test/test/sr_od/backend/ -m "not slow"`。
**验收凭据形式**：测试名（analyze pc_alt 断言用例）+ `git show --stat`

## 3.2 实机验证
**范围**：重启项目 MCP server（daemon `restart_sr_od_mcp_server`；有运行中 run 先 `stop_run`）→ 游戏在线时：① `analyze_screen` 于锁光标画面（大世界）→ 返回 `pc_alt=true`；② 任选建档无 pc_alt 的画面（`list_screen_names` 挑一个）→ 返回 `pc_alt=false`；③ 确认 MCP 工具列表里 `analyze_screen` outputSchema 出现 `pc_alt` 字段描述（客户端已重连；工具列表未刷新则重连 MCP 后再看）。游戏不在线时本阶段挂起，待机补验。
**设计依据**：design.md §2.3、§3
**文件面**：无代码改动（验证阶段）
**依赖**：3.1
**优先级建议**：5
**完成判据**：
- ①② 两条画面实测返回值与建档一致；
- ③ outputSchema 含 `pc_alt` 字段描述且文案 = design.md §2.2 逐字文本。
**验收凭据形式**：画面对照（两次 `analyze_screen` 返回 JSON）+ 工具列表片段

## 末阶段：正本更新
**范围**：按「正本更新清单」逐条更新正本
**设计依据**：本文件「正本更新清单」节
**文件面**：清单所列正本文档
**依赖**：3.1、3.2
**优先级建议**：0
**完成判据**：清单清零；正本与实现一致
**验收凭据形式**：文档对照 review

## 正本更新清单
- `docs/develop/sr_od/backend/architecture.md`：L25 schemas.py 文件注释行与 L55 `analyze()` 方法表行 ← 3.1（返回结构加 pc_alt）
- `docs/develop/sr_od/backend/mcp.md`：`analyze_screen` 返回描述段（「返回体只含识别数据」附近）补 pc_alt 字段与获取闭环说明 ← 3.1
- `docs/develop/sr_od/backend/http.md`：`/game/analyze` 返回列说明补 pc_alt ← 3.1
- `docs/develop/sr_od/backend/mcp-implementation.md`：L50 附近 `click_game` 参数 `pc_alt` Field description 摘录，随 §2.4 参数描述变更同步 ← 3.1
