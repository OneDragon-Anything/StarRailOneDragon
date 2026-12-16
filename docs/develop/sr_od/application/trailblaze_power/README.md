# 开拓力（Trailblaze Power）App 设计文档

## 定位与目标

`TrailblazePowerApp`（app_id `trailblaze_power`）按用户配置的**体力计划列表**依次自动挑战各类副本，直到计划完成或预算用尽（预算按「快捷补充开拓力」开关拼出来，见「应用级开关」）。它是对「体力类副本」的统一调度壳：**计划管理、资源预估、按副本类型分派**都在 app 层，具体挑战逻辑在各类型自己的 Operation 里。

- 计划列表与历史由 `TrailblazePowerConfig`（`config/xx/trailblaze_power.yml`）持久化，GUI 入口为主界面「体力计划」页（`sr_od/gui/interface/one_dragon/sr_power_plan_interface.py`）。
- 一个计划条目 = 一个副本 + 该副本的战斗配置 + 计划次数 / 已运行次数。

## 架构概述

app 是节点图（复用 Operation 机制），主链：

```
检查当前需要挑战的关卡（is_start_node）
  → 打开指南检查体力            （读开拓力 power、沉浸器数量 qty；
                                  「快捷补充开拓力」开着时连后备开拓力和燃料一起读）
  → 执行开拓力计划              （核心调度节点，见下）
  → 完成后返回                  （BackToNormalWorldPlus 回大世界收尾）
```

`执行开拓力计划` 的调度语义：

1. 先 `check_plan_run_times(当前刷新日)`：所有计划都跑满时，「循环执行」开着、或者当前刷新日和 `plan_reset_dt`（上次清零的刷新日，只由程序写）不一样，才把每个计划的已运行次数整体减去计划次数（清零）并记下刷新日；开关关着且这一天已经清过就不动，应用取不到计划、以「没有开拓力计划」结束。「是不是新的一天」按检查那一刻的刷新日算，一次运行跨过刷新点以后的那次检查按新的一天算。
2. `get_next_plan()` 从上次尝试的计划之后找第一个未完成的计划；找不到则结束。
3. 资源预估：`可用开拓力 = compute_power_budget(当前开拓力, 后备开拓力, 燃料数, quick_restore)`——「快捷补充开拓力」开着时是 开拓力 + 后备开拓力 + 燃料数 × 60（一个燃料换 60 点，常量 `FUEL_POWER`），关着时就是当前开拓力；`可跑次数 = 可用开拓力 // 该副本单次体力`；**饰品提取额外加沉浸器数量**（它可以消耗沉浸器）。预估为 0 则跳过该计划找下一个。预算管这次派几次；能扣什么由游戏的「快捷补充开拓力」开关守着（见「应用级开关」）。
4. 本次运行次数 = min(可跑次数, 计划次数 − 已运行次数)，为 0 视为计划完成。
5. 按副本分类（`GuideMission.cate.cn`）分派给两种执行载体（见下表），执行中通过回调扣减 `power` / `qty` 并 `add_run_times` 记账；「快速刷取」开着时标准副本在载体内部先走券刷。

### 副本类型索引

| 类型（cate.cn） | 执行载体 | 资源 | 类型文档 |
|---|---|---|---|
| 饰品提取 | `ChallengeOrnamentExtraction` | 沉浸器优先，不足扣开拓力；「开拓力补充」弹窗点取消后按状态「开拓力不足」结束，app 换下一个计划 | [missions/ornament_extraction.md](missions/ornament_extraction.md) |
| 其余标准副本（拟造花萼 / 凝滞虚影 / 侵蚀隧洞等） | `UseTrailblazePower` | 开拓力；「快捷补充开拓力」开着时开拓力不够由游戏自己扣后备开拓力和燃料 | 待补 |
| 拟造花萼 / 凝滞虚影（「快速刷取」开着时，载体内部的券刷段） | `UseTrailblazePower` 先跑 `QuickSweepByTicket` | 开拓力 + 快速刷取券（免战斗，开拓力照扣；这条路游戏只自动扣后备、不自动扣燃料） | 见下文「应用级开关」 |
| 拟造花萼 / 凝滞虚影 / 侵蚀隧洞（app 之外，按名字刷） | `UseTrailblazePowerByName`（壳，委托 `UseTrailblazePower`） | 跟随体力计划「快速刷取」「快捷补充开拓力」两个开关；返回数据含 `tickets_used` | 见下文「按名字刷本」 |
| 培养目标 | `UseTrailblazePower` | 开拓力；不走券刷，且「快捷补充开拓力」配置开着时进面板跳过调游戏的开关 | — |

类型分派的关键差异：标准副本用计划里的 `team_num`（游戏主界面预备编队 1~9）；饰品提取不用预备编队，改用 `file_num` + `team_name`（它有自己的存档与预设编队体系，详见类型文档）。

### 按名字刷本

`UseTrailblazePowerByName`（`use_trailblaze_power_by_name.py`）是 app 之外、供智能体经 MCP `run_operation` 调用的入口。`UseTrailblazePower` 只收运行时的关卡对象，消息接口传不进去；这一层按「分类、关卡、区域」三个名字在指南数据里找到副本（`SrGuideData.get_mission_by_guide_info`），再委托 `UseTrailblazePower`（下称内层）完成指南传送、选次数、配队、战斗。三项的写法与材料反查的结果一致（`MaterialService.missions` 的每项）。

- 构造校验，不符抛 `ValueError`：分类只能是 `SUPPORTED_CATEGORIES` 里的四种（周本走 `ChallengeEchoOfWarByName`，饰品提取走自己的应用）；三项要对上指南里的一个副本，报错消息列出该分类下全部的关卡和区域；计划次数不小于 1。配队编号由调用方传入，0 = 沿用游戏内当前配队（运行日志提示）。
- 节点：刷本（起始）→ 收尾回大世界 → 汇报。内层成功、失败都接到收尾；收尾跑 `BackToNormalWorldPlus`，失败就原样失败，画面停原地交调用方处置。
- 不透传内层的结果：内层的常规结局都返回成功，其中两种就地结束不回大世界，调用方分不清刷成了几次。「汇报」节点按下表的行序判定，定这个入口的终态：

| 终态（status） | 成败 | 判定条件 | data |
|---|---|---|---|
| `STATUS_FINISHED` | 成功 | 刷成次数 ≥ 计划次数 | `finish_times`、`battle_fail_times`、`power_used`、`tickets_used` |
| `STATUS_POWER_INSUFFICIENT` | 成功 | 内层的记账回调里出现过 `POWER_INSUFFICIENT_CALLBACK`，刷成次数 < 计划次数 | 同上 |
| `STATUS_GIVE_UP_ON_LOSING_STREAK` | 成功 | 失败场次 ≥ `GIVE_UP_FAIL_TIMES`，刷成次数 < 计划次数，且没出现开拓力不足 | 同上 |
| 无状态名 | 失败 | 内层返回失败；或内层返回成功但未刷满、又不属于上面两种。状态文字带内层的状态和已刷次数，内层券刷出过错时文字带上出错原因 | 无 |

`power_used` = 单次开拓力 ×（刷成次数 + 失败场次），同时写进运行日志。刷成次数数的是次数、失败场次数的是场数，计划次数大于 1 时它是估算值，计划次数为 1 时准确。`tickets_used` = 内层券刷用掉的券数（没走券刷就是 0）。记账回调的记录在内层运行时逐笔记下，刷成次数、失败场次在「刷本」节点跑完内层以后记下；`handle_init` 在每次执行前把这几样清空。

## 计划条目字段语义（TrailblazePowerPlanItem）

| 字段 | 语义 |
|---|---|
| `mission_id` | 星际和平指南副本唯一 id；加载时按它反查 `GuideMission`，查不到的旧数据被过滤丢弃 |
| `team_num` | 标准副本使用的预备编队号；0 = 游戏内当前配队。饰品提取不使用此字段 |
| `file_num` | 饰品提取存档号；0 = 游戏内当前存档。仅饰品提取使用 |
| `team_name` | 饰品提取预设编队名；空串 = 默认配队（不切队）。仅饰品提取使用 |
| `support` | 支援角色 id；`'none'` / None = 不带支援 |
| `plan_times` / `run_times` | 计划次数 / 已运行次数；全部计划跑满后按清零规则复位（见「架构概述」调度语义第 1 条） |
| `diff` | 难度；0 = 自动。**饰品提取当前未实现难度选择**（op 内相关节点停用），恒传 0 |

配置文件另有 `history_teams`（按 mission_id 记住上次的战斗配置，新增计划时回填）与 `plan_reset_dt`（上次清零计划已运行次数的游戏刷新日，只由程序写）。

## 应用级开关

`TrailblazePowerConfig` 上有三个应用级开关，GUI 在主界面「体力计划」页并排三张卡（「循环执行」「快捷补充开拓力」两张开关卡 + 「快速刷取」下拉卡）：

| 配置键 | 界面标题 | 取值 | 缺省 |
|---|---|---|---|
| `loop` | 循环执行 | 开 / 关 | 开 |
| `quick_restore` | 快捷补充开拓力 | 开 / 关 | 开 |
| `use_fast_ticket` | 快速刷取 | 不使用 / 有券就用 | 不使用 |

- **循环执行**：语义见「架构概述」调度语义第 1 条——全部计划跑满时，开关开着、或者到了新的游戏刷新日才清零重来；关着时计划跑完一遍这次运行就结束。
- **快捷补充开拓力**：对应游戏里全局的「快捷补充开拓力」开关（每个副本挑战面板右下，游戏默认开）。程序每进一块副本面板，先按配置把游戏的开关调好（`SetQuickRestoreSwitch`：开→开、关→关），调完不恢复——程序跑完以后，游戏里的开关停在最后一个调过它的应用说的状态（体力计划按配置调，养成线调成开）。调不成（读不到开关、点了没变化）这次派发按失败停，不带着没调成的开关去点「挑战」。唯一例外：培养目标分类配置开着时跳过这一步不调。
  - 开关开着时开拓力不够由游戏自己扣：先后备开拓力、不够再扣燃料。游戏内「规则说明」原文：「开启快捷补充开拓力后，如果当前开拓力小于需要消耗的开拓力，则会根据所缺开拓力数量自动调取后备开拓力」「若后备开拓力也不足，则会自动消耗燃料进行补充」「消耗燃料将会自动转换成开拓力，多余的开拓力则会返还」——一个燃料换 60 点（常量 `FUEL_POWER`），不足一份的零头不浪费。后备和燃料都不够才弹「开拓力补充」窗口，程序点取消，这一轮算开拓力不足。
  - 开关关着时游戏不会自动扣：开拓力不够点「挑战」就弹「开拓力补充」窗口，程序点取消、这一轮算开拓力不足。点完要确认窗口真的消失了（`SrOperation.close_popup`，最多点 3 次取消）；3 次以后窗口还在，按「开拓力补充弹窗关不掉」失败返回。
- **快速刷取**：开着时拟造花萼、凝滞虚影这类面板上有「快速刷取」按钮的副本先走券刷（`QuickSweepByTicket`，免打战斗，开拓力照扣），没有张数上限，券和养成线的快速刷取共用；培养目标不走券刷。券刷这条路游戏只自动扣后备开拓力、不自动扣燃料——开拓力和后备不够时游戏弹「开拓力补充」窗口，程序点取消，剩下的次数改走战斗路。券刷点了确认以后出错（确认没生效、等不到结果、结果不明）时这一轮按失败结束，应用不回头再派同一个计划；点确认以前出的毛病（券不够、开拓力不够、该副本没有快速刷取等）什么都没花，照常改走战斗路。
- **按名字刷本跟随开关**：`UseTrailblazePowerByName` 读同一份配置的两个开关，不另加参数——体力计划里开了「快速刷取」或「快捷补充开拓力」，临时点名刷某本也会花券、后备开拓力、燃料，也会调游戏的开关。
- 「快捷补充开拓力」「循环执行」缺省都开着：一次运行会把后备开拓力和燃料一直用到不够刷一次为止。要保留资源得自己关掉开关。

## 文件映射

| 文件 | 职责 |
|---|---|
| `src/sr_od/application/trailblaze_power/trailblaze_power_app.py` | app 节点图 + 类型分派 + 资源记账（预算按 `compute_power_budget` 算；饰品提取带「开拓力不足」回来时把估算记成 0） |
| `src/sr_od/application/trailblaze_power/trailblaze_power_config.py` | 计划列表持久化 / 下一个计划选择 / 次数清零规则 / 三个应用级开关 / 预算函数与常量 |
| `src/sr_od/application/trailblaze_power/trailblaze_power_run_record.py` | 按日运行记录 |
| `src/sr_od/application/trailblaze_power/trailblaze_power_app_factory.py` | 约定式自动注册 |
| `src/sr_od/gui/interface/one_dragon/sr_power_plan_interface.py` | 体力计划 GUI（计划卡片增删改 / 排序 / 三个应用级开关卡） |
| `src/sr_od/application/div_uni/operations/ornamenet_extraction.py` | 饰品提取执行链（见类型文档） |
| `src/sr_od/application/trailblaze_power/use_trailblaze_power.py` | 标准副本执行链（进面板调游戏开关、券刷分流、开拓力不足弹窗点取消走「完成后退出」；op 迁入本域;战斗等待窗常量已抽 `challenge_mission/battle_wait_windows.py` 共享模块,周本挑战核心同源消费） |
| `src/sr_od/application/trailblaze_power/use_trailblaze_power_by_name.py` | 按名字刷本的入口：委托 `UseTrailblazePower`，结局放进返回状态（见「按名字刷本」） |
| `src/sr_od/operations/challenge/set_quick_restore_switch.py` | 在挑战副本面板上把游戏的「快捷补充开拓力」开关调成指定状态（圆点位置 + 滑条底色两个信号一致才算读到） |
| `src/sr_od/operations/challenge/quick_sweep_by_ticket.py` | 券刷单元：从挑战副本面板用快速刷取券连刷（拉满读消耗、设次数、确认、按自己设的次数记账） |
| `src/sr_od/interastral_peace_guide/power_resource_reader.py` | 顶栏资源条解析纯函数（严 / 宽两种模式，含「斜杠被认成 1」的修法） |

## 迭代设计

本文件是开拓力应用的设计正本，只写系统现在就是这么设计的，架构改了就更新它。增量迭代不在设计文档区里设目录：每次迭代的设计、任务、对抗报告和交付物放项目临时区 `.temp/changes/`（活跃的在 `active/<立项日期-主题>/`，收口后移入 `archive/`），流程见 skill `od-dev-run-iteration`；收口时把定稿的设计更新回本文件，本文件不引用迭代目录里的内容。
