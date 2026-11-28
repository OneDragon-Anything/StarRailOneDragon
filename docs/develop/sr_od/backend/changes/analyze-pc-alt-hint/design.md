# analyze_screen 锁光标提示（analyze-pc-alt-hint）迭代设计（总纲）

## 0. 元信息
- 迭代目标：`analyze_screen` 返回补画面锁光标（pc_alt）提示，补全「当前画面点击要不要按住 Alt」的信息获取闭环（用户裁定的缺口，方案经用户确认）
- 状态：定稿（对抗审报告见本目录 attack.md，4 项建议全部处置、零阻断）
- 文档清单：无详设（单文档方案，本文件即完整设计，深度按详设要求执行）

## 1. 问题与动机
- 现状症状：agent 经 MCP 实时操作游戏（截图 → `analyze_screen` → `click_game`）时，`analyze_screen` 返回不带「画面是否锁光标」信息；`click_game` 工具描述只举「大世界等」例子，而建档 `pc_alt: true` 的画面实际有 11 个（依据：`assets/game_data/screen_info/` 下 yml 逐文件检索，清单见 §2.5）。agent 在邮件 / 模拟宇宙 / 遗器强化等锁光标画面点击时不带 `pc_alt=True` → 点击落空（游戏内无反应），表象为「点了没反应」。
- 根因归层：**信息链路缺口（约定层）**——建档有 pc_alt 属性（screen 级），`click_game` 有 pc_alt 参数，但「当前画面是否锁光标」在实时识别返回里断链：模型要知道得另调 `get_screen_detail` 查档或背画面名单，名单随建档增长必漂移。
- 解决到哪：`analyze_screen` 精准命中画面时返回带该画面建档 pc_alt；`click_game` 描述的获取指引同步改；HTTP `/game/analyze` 经框架 dataclass 序列化自动同步（零代码）。
- **明确不解决**：
  - 模糊候选画面的 per-screen pc_alt——候选画面未确认，按画面识别纪律不应直接按坐标点击（依据：项目 AGENTS.md「画面识别」节——`analyze_screen` 命中项可作操作依据的前提是建档确认），顶层字段只覆盖精准命中；
  - 手柄键位等价提示——pc_alt 是 PC 端概念，gamepad 走 area 级 `gamepad_key` 既有机制；
  - area 级 pc_alt 机制——pc_alt 是 screen 级属性，`upsert_screen_area` 不单设（依据：`mcp/app.py` upsert_screen_area 描述），维持现状；
  - 锁光标画面名单类常量——名单随建档自然维护，不建第二真源。

## 2. 方案

### 2.1 系统级变化
数据流不变，只在 backend 组装层补一个字段：`find_screen_matches`（框架，不动）→ `backend.analyze` 精准命中后查命中画面建档填 pc_alt → `AnalyzeScreenResult`（dataclass 加字段）→ `AnalyzeScreenOut`（asdict 同构转换自动跟随，依据：`schemas.py` `from_backend` docstring「dataclass 字段增删时本转换自动跟随，无需手改」）→ 模型。HTTP `/game/analyze` 直接序列化框架 dataclass、字段同名自动带出（依据：`design-principles.md` P15「HTTP 侧仍序列化框架 dataclass（字段同名，输出一致）」）。

### 2.2 字段定义（最终实现名）
- `src/sr_od/backend/schemas.py` `AnalyzeScreenResult`（dataclass）加字段：

```python
pc_alt: bool = False  # 精准命中画面建档的锁光标标记；模糊候选/无命中恒 False
```

  带默认值——现有测试与调用点的 `AnalyzeScreenResult(ocr_texts=..., screens=...)` 构造全部兼容，无需改动。

- `AnalyzeScreenOut`（pydantic 输出模型）加同名字段，**描述文本实现时逐字使用**：

```python
pc_alt: bool = Field(
    default=False,
    description='本画面 PC 端点击需按住 Alt 解锁光标：click_game 须带 pc_alt=True，'
                '否则点击落空。仅精准命中（screens 含 is_precise=True）时有意义；'
                '自由光标画面为 False，Alt+点击无害')
```

  描述经 outputSchema 随工具列表对模型可见——模型从此在工具列表就知字段语义，与 `AreaMatchOut` 等字段同一机制（依据：`schemas.py` L49 注释「字段描述经 outputSchema 随工具列表对模型可见」）。

### 2.3 填值规则（确定性，实现者无需再设计）
1. `backend.analyze`（`src/sr_od/backend/backend_context.py`）在 `find_screen_matches` 返回后：

```python
pc_alt = False
if screens and screens[0].is_precise:
    screen_info = self._ctx.screen_loader.screen_info_map.get(screens[0].screen_name)
    if screen_info is not None:
        pc_alt = screen_info.pc_alt
```

   `screen_info_map` 查不到（理论不可达：候选名来自 loader 本身）按 False 防御，不抛错。
2. 模糊候选、无命中：恒 False（§1 不解决项）。
3. 离线模式（传截图路径）同规则——锁光标是画面建档属性，与实时/离线无关。
4. `from_backend` 不改（asdict 同构自动跟随，见 §2.1 依据）。

### 2.4 配套文案（逐字，两处）
- `src/sr_od/backend/mcp/app.py` `click_game` 工具描述末段：
  - 原：「大世界等锁光标画面点击会落空,需传 pc_alt=True 解锁光标(画面是否锁光标看建档的 pc_alt)。」
  - 改：「大世界等锁光标画面点击会落空,需传 pc_alt=True 解锁光标(画面是否锁光标看 analyze_screen 返回的 pc_alt)。」
- `src/sr_od/backend/mcp/app.py` `click_game` 参数 `pc_alt` 的 Field description（模型经参数 schema 可见，与 docstring 同病：只举大世界例、不指获取渠道）：
  - 原：「点击前是否按住 Alt 解锁光标;大世界等 pc_alt=true 画面必需,其余 False」
  - 改：「点击前是否按住 Alt 解锁光标;锁光标画面必需(看 analyze_screen 返回的 pc_alt),其余 False」
- 获取路径从「另查建档」改为「识别返回直接带」，信息闭环；`get_screen_detail` 渲染里的同款提示（`markdown_render.py`）不重复改——查档场景的提示依然正确。

### 2.5 现存锁光标画面清单（建档事实，非本迭代产物）
`normal_world` / `normal_world_basic`（大世界）/ `email`（邮件）/ `sim_uni`（模拟宇宙）/ `tl_node_scene` / `treasures_light_team`（逐光捡金）/ `currency_war_settlement_detail` / `currency_war_settlement_report`（CW 结算）/ `relic_detail` / `relic_enhance` / `relic_enhance_result`（遗器）——依据：各 `assets/game_data/screen_info/<screen_id>.yml` 第 3 行 `pc_alt: true`。本迭代不改任何建档。

### 2.6 关键取舍
- **顶层 bool vs 候选内 per-screen 字段**：选顶层。①点击动作只发生在已确认画面（精准命中时 `screens[0]` 即它）；②框架 `ScreenMatch` 是纯实测结构（依据：`screen_match.py` 模块 docstring 与 `AreaMatchDetail` docstring「全部为本次实测，非建档配置」），塞建档配置破坏其语义；③不碰公共框架 `one_dragon`，无跨项目同步负担；④顶层字段从 outputSchema 一眼可见，不用进嵌套数组找。
- **False 语义安全**：自由光标画面 Alt+点击无害（先例依据：`enter_game.py` 注释「自由光标下 Alt+点击无害」，同款口径 `back_to_normal_world_plus.py`），故模糊场景下字段缺省不产生误操作风险。
- **不在 `markdown_render` 加 analyze 的文本渲染**：`analyze_screen` 走结构化 outputSchema 通道（FastMCP 序列化 pydantic 模型），无 markdown 渲染层；同款提示已在 `get_screen_detail` 渲染存在，本迭代只补结构化字段。
- **描述里点名 `click_game` 而非泛写「点击工具」**：消费方唯一（PC 端点击即 `click_game`），点名可直接指导动作。

## 3. 生效条件与验证口径
- 改 Python 代码须重启项目 MCP server（依据：项目 AGENTS.md「MCP」节——server 进程缓存已加载模块）。
- `AnalyzeScreenOut` 加字段属 **outputSchema 变更**：MCP 客户端重连后新字段描述才进工具列表；字段本身重启 server 后即在返回 JSON 里（同款语义先例：`mcp.md` extras 字段「字段本身不重连也在返回 JSON 里」）。
- 实机验证判据见 landing.md §3.2。
