# 公共框架包（common）同步维护

> `one_dragon` / `one_dragon_qt` / `onnxocr` 三个包是 OneDragon 系列跨项目共享的公共框架，游戏无关。
> 本文记录它们的性质、同步方法与模型下载机制。分层判据见 [harness/context_layering.md](../harness/context_layering.md)。

## 1. 性质：游戏无关的公共框架

这三个包是 OneDragon 系列所有游戏工具共享的底层框架：

- `one_dragon/`：通用基础框架（context、operation、controller、matcher、yolo、config 等）
- `one_dragon_qt/`：通用 Qt GUI 框架与公共组件
- `onnxocr/`：OCR 推理引擎（PaddleOCR ONNX 版）

**游戏无关**：包内代码不含任何具体游戏的业务引用（已验证：无 `sr_od` / `zzz_od` 等业务 import，仅注释/docstring 里作为「子类路径」示例出现）。

⇒ 因此可以从框架更新更活跃的同系列项目（如绝区零一条龙）整包镜像同步，不会把别的游戏业务带进来。

> 星铁业务代码只在 `src/sr_od/`，不属公共框架。

## 2. 同步方法：以共同起点做三方合并

不要整包覆盖：整包覆盖会把本项目对公共包的全部改动冲掉。做法是三方合并——以两个项目公共包内容相同的那一版（共同起点）为底，把对方的改动合进来，同时保住本项目自己的改动。在独立代码树里做（`tools/wt.ps1 new`，测试仓会一起建树；做法见 [agent_worktrees.md](../harness/agent_worktrees.md)），测试仓的改动在测试仓自己那层提交。

### 2.1 步骤

1. **定基准**：记下对方项目的提交号和本项目的提交号（§2.3）；找出三个公共包里每个文件在两边的共同起点。
2. **逐文件分类，按类处理**：

   | 分类 | 做法 |
   |---|---|
   | 只对方改过、对方新增 | 整个文件取对方的版本 |
   | 只本项目改过、本项目新增 | 不动 |
   | 两边都改过 | 三方合并，冲突块逐处选边 |
   | 对方已删、本项目没改过 | 删 |
   | 本项目的版本恰好等于对方历史上某一版 | 整个文件取对方的版本，**不做三方合并** |

   最后一行的理由：三方合并会把对方后来删掉的行当成「本项目加的」留下来。判「恰好等于某一版」要去掉行尾 CR 按内容逐字比，不能比内容编号（两个仓库入库时的行尾处理可能不同）。
3. **合并以后查重复代码**：同一段代码两边插入位置不同时，合并会把两份都留下。函数重复定义不报错，构造函数里的重复语句连重复定义检查也查不到，只能读代码。
4. **先存测试基线再适配**：在没合并的代码上跑一遍测试仓全量（含慢速那一批）存基线；合并后变红的测试逐条定性——锁的是公共包旧表现、而新行为是设计要跟的，改断言；锁的是本项目功能的，修代码。默认文字识别模型换了的话，拿存档截图把新旧模型的原始识别框各打印一遍，再判断是识别区域画得太紧、读数代码的写法要改，还是测试期望过时；测试的期望值写游戏里真实的内容，识别结果用相似度判断，不逐字比。
5. **验证**：
   - 测试仓全量（`uv run pytest sr-od-test/`，含慢速那一批；跑慢速那批加 `--timeout=300`）；
   - 类型检查对照两条：「导入解析不到」这一类不超过合并前；其余报错不比对方项目自己的版本多出本项目老报错以外的部分（合并后报错总数比合并前多是正常的——对方新版的类型标注问题本来就更多，公共框架保持对方风格、不回改）；
   - 保住本项目改动的核对：本项目在公共包里新增的行逐行看还在不在；
   - 全量搜索别游戏字样（§5.2），只允许 §5.3 列的例外；
   - 只对自己改的文件跑 `uv run ruff check`。
6. **并入**：`tools/wt.ps1` 的检查 → 变基 → 全量测试 → 快进并入。只提交不推送，推送要用户明确要求。

### 2.2 星铁长期独有的内容（同步时要保住）

- **星铁自己新增的公共包文件**：`src/one_dragon/base/controller/stop_guard.py`（停机守卫）、`src/one_dragon/base/operation/window_run_mutex.py`（窗口锁）、`src/one_dragon/base/operation/op_stack.py`（操作单元调用栈）、`src/one_dragon/base/screen/screen_observer.py` 和 `screen_recognizer.py`（给后端用的画面观察器和识别器）。
- **星铁对公共包既有文件的改动（同步做三方合并时要保住）**：
  - `src/one_dragon/base/operation/operation.py`：`execute()` 是进出操作单元调用栈的薄壳，主体在私有方法 `_execute_inner()` 里（执行模型见 [modules/operation.md](modules/operation.md)）。
  - `src/one_dragon/base/operation/one_dragon_context.py`：`__init__` 里建的操作单元调用栈属性 `op_stack`。
  - 绝区零把这两处同步过去以后，下一次更新同步基准（§2.3）时把这条摘掉。
- **星铁有意不跟对方的改动**：
  - `pc_controller_base.py` 的拖拽方法里带停机守卫调用。
  - `screen_info.py`、`screen_utils.py`、`cv2_utils.py` 和对方冲突的地方取星铁这一侧（画面区域的数据结构、读图口径）。
  - 悬浮窗：取对方的新版，但不带对方的自动战斗代码；YOLO 日志只挂框架日志这一个通道（见 [runtime-observability.md](runtime-observability.md)）。
- **依赖**：对方依赖清单里的 `vgamepad` 星铁用不到，不写进来（它在 Windows 上从源码安装会弹驱动安装向导）；对方的 `mss` 已随截图控制器一起退役，星铁也不再依赖。

### 2.3 上次同步基准

| 项目 | 提交 | 日期 |
|---|---|---|
| 绝区零一条龙 | `c7e53170` | — |
| 星铁一条龙 | `d09002ac8`（分支 `feat/mcp-backend-sync2`） | 2026-11-29 |

## 3. 模型下载机制（模型文件不进 git）

OCR / YOLO 等模型文件走运行时资源下载，不进 git：

- `.gitignore` 已忽略 `assets/models/`（`models/` 规则）；**禁止 `git add` 模型文件**（`.onnx` / `.zip` 等）。
- **下载地址和下载源写在 `config/repository.yml`**（这份文件进 git）：`resource_download.sources` 列出下载源（github 走代理、gitee 不走），`resource_download.recommend` 按语言给推荐源（中文 gitee、英文 github），`resource_download.repos.main` 是本项目的发布页地址。模型地址 = 发布页地址 + 模型路径，由 `ModelConfig` 和 `RepoConfig.get_model_download_base_url` 算出。
- **图形界面的入口是「资源管理」页面**（导航容器 `ResourceManagerInterface` 在 `one_dragon_qt/view/resource_manager_interface.py`，页面内容在 `resource_management_interface.py`；星铁主窗口在 `sr_full_app.py` 里挂载）：代码同步、启动器、OCR 识别、锄大地、模拟宇宙各一张卡片。
- **第一次用到某个模型时目录不存在会自动下载**（`onnx_model_loader.py` 的 `check_and_download_model`）；OCR 模型的下载走压缩包下载器（`zip_downloader.py`）。
- **每个项目都要有自己的 `config/repository.yml`，打包清单要把它带进发布包**（星铁的 4 个打包清单文件都带了），否则发布包里图形界面起不来。

### 3.1 OCR 模型版本

- 默认模型 `ppocrv6`（`onnx_ocr_matcher.py` 的 `DEFAULT_OCR_MODEL_NAME`）；`ppocrv5` 列在过时名单里（`DEPRECATED_OCR_MODEL_NAMES`），配置里还存着 `ppocrv5` 的，升级后会换成 `ppocrv6`。
- 模型目录：`assets/models/onnx_ocr/<model_name>/`（含 `det/cls/rec.onnx` + 字典 + 字体）。
- 换识别模型后画面的读数可能变：新模型会把同一行相邻的文字合成一个识别框，撞上「识别框要有 70% 落在建档区域里才保留」的规则；排查办法见 §2.1 第 4 步。

## 4. 同步前的判断

同步公共框架前先确认：

- 当前分支的 common 包是否真的落后（对比文件数 / 关键文件存在性）。
- `main` 是否已含最新框架同步（避免重复或倒退——历史上有分支做过的较浅同步，其成果可能已被 `main` 后续同步超越）。
- sr_od 业务侧是否需要适配（API 变化）——通常 `main` 的 sr_od 已适配最新框架，整包同步后启动即可验证；若有失配，只修到能启动，业务架构调整另算。

## 5. 从 ZZZ 照搬代码的替换 token 清单

无论是同步公共框架（§2）还是从 `zzz_od/` 照搬业务模块（如 `backend/`）到 `sr_od/`，都要把别游戏标识替换成本项目语境。**易错点在于 token 形式多样，单一 `sed` / `grep` pattern 覆盖不全**——下面是实战验证的完整清单，照搬后逐条 `sed`，再用合集 pattern 做残留检查。

### 5.1 替换 token（按 sed 顺序）

| 类别 | 旧 → 新 | 说明 |
|---|---|---|
| 进游戏 import | `zzz_od.operation.enter_game` → `sr_od.operations.enter_game` | **单数→复数**；须先于全局 `zzz_od` 替换，否则被吞成 `sr_od.operation.enter_game`（漏 s） |
| 包名 | `zzz_od` → `sr_od` | 覆盖 import 路径、特征串、日志目录（`zzz_od_mcp`→`sr_od_mcp`）、tool/函数名、命令 |
| 模块文件名 | `zzz_context` → `sr_context` | **易漏**：`zzz_od`→`sr_od` 覆盖不到（`zzz_context` 不含 `zzz_od`） |
| Context 类名 | `ZContext` → `SrContext` | 大写类名，与上面的模块文件名成对 |
| 业务层类名 | `ZzzBackendContext` → `SrBackendContext` | 业务侧自定义类名（按实际类名替换） |
| 游戏名文案 | `绝区零` → `星穹铁道` | docstring / 返回文案 |
| 项目缩写 | `ZZZ` → `SR` | log 文案、标题（大写，`zzz_od` 覆盖不到） |
| 文档路径形式 | `zzz/backend` → `sr_od/backend` | **易漏**：文档里 `docs/develop/zzz/backend` 这类路径，`zzz_od` 覆盖不到 `zzz/` |
| 端口（照搬 server/daemon 时） | `23000`→`24000`、`23001`→`24001` | 避与 ZZZ 同机并存冲突；sed 用**裸形式**（不带反引号），否则 `` `23001` `` 这种带包裹的 pattern 命中不到裸端口 |
| 小写前缀（线程/日志等） | `zzz_backend_run` → `sr_backend_run` | **易漏**：小写 `zzz_*` 前缀（如 `ThreadPoolExecutor(thread_name_prefix=...)`），不在 `zzz_od` / `ZZZ` / `绝区零` 覆盖内 |
| 业务子类（Z 前缀） | `ZPcController` → `SrPcController` | **易漏**：`Z` 开头的业务子类（PcController 等），`ZzzBackendContext` 规则覆盖不到 `ZPc*`，按 SR 实际类名替换 |
| 游戏名英文字面量 | `"ZenlessZoneZero"` → `"StarRail"` | **易漏**：测试数据 / 窗口标题里的英文字面量，中文 `绝区零` 与大写 `ZZZ` 都覆盖不到 |
| 端口片段（findstr 等） | `:2300` → `:2400` | **易漏**：`netstat \| findstr :2300` 这类端口片段（匹配 24000/24001），独立于完整端口号 |
| spec / 文件名引用 | `2026-07-02-mcp-async-operation-design` → `2026-07-05-mcp-run-state-design` | **易漏**：docstring / 文档里引用的 spec 等文件名；常只改 spec 文件内部、漏了代码里对它的引用 |
| 对方的指示灯图片目录 | `fairy_badge` → `overlay_badge` | **易漏**：资源目录名 `assets/ui/fairy_badge/`，别游戏专有；图片换成自己的，目录一起改名 |
| 对方的自动战斗上下文 | `auto_battle_context` → （删除） | **易漏**：星铁没有对应物，引用它的代码整段删掉，不是换成别的名字 |

> 公共框架同步要搜表里**全部**的词，不只前 4 行（注释里的 `zzz_od` / `zzz_context` / `ZContext`）：框架代码里还会出现界面描述文件头部的别游戏说法、说明文字里的角色名例子、资源目录名、别游戏专有的模块名。

### 5.2 验证纪律

1. **残留检查的 grep pattern 必须覆盖所有 token 形式**（含小写 `zzz`、路径形式 `zzz/`、英文游戏名、端口片段），不只 `zzz_od`：
   ```bash
   git grep -n -I -E "zzz_od|zzz_context|ZContext|ZzzBackendContext|绝区零|ZZZ|zzz/|Zenless|ZPc|zzz_backend|23000|23001|:2300|fairy_badge|auto_battle_context" <目标目录>
   ```
   查版本库里的内容用 `git grep`（本机 Bash 里的 `grep` 是会跳过被忽略文件的包装，全量搜会静默漏）；含中文的搜索词写进文件用 `git grep -f`。
   实战曾因 pattern 只写 `zzz_od|ZContext|...` 而漏掉 `zzz_context`（模块名）和 `zzz/backend`（文档路径）——前者靠 pyright 才抓到，后者靠通读才抓到。MCP backend 同步轮又补出 `Zenless`（英文字面量）、`ZPc`（Z 前缀子类）、`zzz_backend`（小写前缀）、`:2300`（端口片段）四类——皆靠通读 / final review 才抓到，sed 集 grep 都没覆盖。
2. **pyright 是最终兜底**：`uv run pyright <目标目录>`，import 解析失败（如 `sr_od.context.zzz_context`）会报 warning，能抓到 sed 遗漏的模块名。
3. **文档要单独通读**：pyright 不查 `.md`，文档里的路径/文案残留只能靠 grep（pattern 含 `zzz/`）+ 人工通读。
4. **对比 SR/ZZZ 同名文件加 `--strip-trailing-cr`**：Windows 下两边行尾常不一致（SR 多 CRLF、ZZZ 多 LF），裸 `diff` 会把整文件报成差异（假阳性），淹没真实的 token 差异。始终用 `diff --strip-trailing-cr <SR文件> <ZZZ文件>`，或先统一行尾再 diff。实战：曾因裸 `diff` 误判 13 个公共框架文件「完全不同」，加 `--strip-trailing-cr` 后 10 个字节级一致、仅 3 个有真实 token 差异。

### 5.3 允许出现的例外

公共框架里下面几处提到对方项目是**有意保留**的，残留检查命中它们不算漏改：

- `src/one_dragon/base/screen/screen_observer.py`、`screen_recognizer.py` 模块说明里的「SR(及未来 ZZZ)」——星铁自己写的文件，说明它适用的项目范围。
- `src/one_dragon_qt/view/setting/setting_instance_interface.py` 里账号实例设置页顶部那张帮助卡片的链接（`https://one-dragon.com/zzz/zh/config.html`）——通用配置的说明两边一样，暂不换。
