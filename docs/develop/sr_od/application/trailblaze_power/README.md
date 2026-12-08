# 开拓力（Trailblaze Power）App 设计文档

## 定位与目标

`TrailblazePowerApp`（app_id `trailblaze_power`）按用户配置的**体力计划列表**依次自动挑战各类副本，直到计划完成或资源（开拓力 / 沉浸器）用尽。它是对「体力类副本」的统一调度壳：**计划管理、资源预估、按副本类型分派**都在 app 层，具体挑战逻辑在各类型自己的 Operation 里。

- 计划列表与历史由 `TrailblazePowerConfig`（`config/xx/trailblaze_power.yml`）持久化，GUI 入口为主界面「体力计划」页（`sr_od/gui/interface/one_dragon/sr_power_plan_interface.py`）。
- 一个计划条目 = 一个副本 + 该副本的战斗配置 + 计划次数 / 已运行次数。

## 架构概述

app 是节点图（复用 Operation 机制），主链：

```
检查当前需要挑战的关卡（is_start_node）
  → 打开指南检查体力            （读当前开拓力 power 与沉浸器数量 qty）
  → 执行开拓力计划              （核心调度节点，见下）
  → 完成后返回                  （BackToNormalWorldPlus 回大世界收尾）
```

`执行开拓力计划` 的调度语义：

1. 先 `check_plan_run_times()`：所有计划都跑满时，把已运行次数整体减去计划次数（回绕，供循环执行）。
2. `get_next_plan()` 从上次尝试的计划之后找第一个未完成的计划；找不到则结束。
3. 资源预估：`可跑次数 = 开拓力 // 该副本单次体力`；**模拟宇宙 / 饰品提取两类额外加沉浸器数量**（这两类消耗沉浸器）。预估为 0 则跳过该计划找下一个。
4. 本次运行次数 = min(可跑次数, 计划次数 − 已运行次数)，为 0 视为计划完成。
5. 按副本分类（`GuideMission.cate.cn`）分派给三种执行载体（见下表），执行中通过回调扣减 `power` / `qty` 并 `add_run_times` 记账。

### 副本类型索引

| 类型（cate.cn） | 执行载体 | 资源 | 类型文档 |
|---|---|---|---|
| 饰品提取 | `ChallengeOrnamentExtraction` | 沉浸器优先，不足扣开拓力 | [missions/ornament_extraction.md](missions/ornament_extraction.md) |
| 模拟宇宙 | `SimUniApp`（指定世界号） | 沉浸器优先，不足扣开拓力 | 见 `docs/develop/sr_od/application/sim_universe.md` |
| 其余标准副本（拟造花萼 / 凝滞虚影 / 侵蚀隧洞 / 历战余响等） | `UseTrailblazePower` | 开拓力 | 待补 |
| 拟造花萼 / 凝滞虚影 / 侵蚀隧洞（app 之外，按名字刷） | `UseTrailblazePowerByName`（壳，委托 `UseTrailblazePower`） | 开拓力 | 见下文「按名字刷本」 |

类型分派的关键差异：标准副本用计划里的 `team_num`（游戏主界面预备编队 1~9）；饰品提取不用预备编队，改用 `file_num` + `team_name`（它有自己的存档与预设编队体系，详见类型文档）。

### 按名字刷本

`UseTrailblazePowerByName`（`use_trailblaze_power_by_name.py`）是 app 之外、供智能体经 MCP `run_operation` 调用的入口。`UseTrailblazePower` 只收运行时的关卡对象，消息接口传不进去；这一层按「分类、关卡、区域」三个名字在指南数据里找到副本（`SrGuideData.get_mission_by_guide_info`），再委托 `UseTrailblazePower`（下称内层）完成指南传送、选次数、配队、战斗。三项的写法与材料反查的结果一致（`MaterialService.missions` 的每项）。

- 构造校验，不符抛 `ValueError`：分类只能是 `SUPPORTED_CATEGORIES` 里的四种（周本走 `ChallengeEchoOfWarByName`，模拟宇宙和饰品提取走各自的应用）；三项要对上指南里的一个副本，报错消息列出该分类下全部的关卡和区域；计划次数不小于 1。配队编号由调用方传入，0 = 沿用游戏内当前配队（运行日志提示）。
- 节点：刷本（起始）→ 收尾回大世界 → 汇报。内层成功、失败都接到收尾；收尾跑 `BackToNormalWorldPlus`，失败就原样失败，画面停原地交调用方处置。
- 不透传内层的结果：内层的常规结局都返回成功，其中两种就地结束不回大世界，调用方分不清刷成了几次。「汇报」节点按下表的行序判定，定这个入口的终态：

| 终态（status） | 成败 | 判定条件 | data |
|---|---|---|---|
| `STATUS_FINISHED` | 成功 | 刷成次数 ≥ 计划次数 | `finish_times`、`battle_fail_times`、`power_used` |
| `STATUS_POWER_INSUFFICIENT` | 成功 | 内层的记账回调里出现过 `POWER_INSUFFICIENT_CALLBACK`，刷成次数 < 计划次数 | 同上 |
| `STATUS_GIVE_UP_ON_LOSING_STREAK` | 成功 | 失败场次 ≥ `GIVE_UP_FAIL_TIMES`，刷成次数 < 计划次数，且没出现开拓力不足 | 同上 |
| 无状态名 | 失败 | 内层返回失败；或内层返回成功但未刷满、又不属于上面两种。状态文字带内层的状态和已刷次数 | 无 |

`power_used` = 单次开拓力 ×（刷成次数 + 失败场次），同时写进运行日志。刷成次数数的是次数、失败场次数的是场数，计划次数大于 1 时它是估算值，计划次数为 1 时准确。记账回调的记录在内层运行时逐笔记下，刷成次数、失败场次在「刷本」节点跑完内层以后记下；`handle_init` 在每次执行前把这几样清空。

## 计划条目字段语义（TrailblazePowerPlanItem）

| 字段 | 语义 |
|---|---|
| `mission_id` | 星际和平指南副本唯一 id；加载时按它反查 `GuideMission`，查不到的旧数据被过滤丢弃 |
| `team_num` | 标准副本使用的预备编队号；0 = 游戏内当前配队。饰品提取不使用此字段 |
| `file_num` | 饰品提取存档号；0 = 游戏内当前存档。仅饰品提取使用 |
| `team_name` | 饰品提取预设编队名；空串 = 默认配队（不切队）。仅饰品提取使用 |
| `support` | 支援角色 id；`'none'` / None = 不带支援 |
| `plan_times` / `run_times` | 计划次数 / 已运行次数；跑满后由回绕机制复位 |
| `diff` | 难度；0 = 自动。**饰品提取当前未实现难度选择**（op 内相关节点停用），恒传 0 |

配置文件另有 `history_teams`（按 mission_id 记住上次的战斗配置，新增计划时回填）与 `loop`（GUI「循环执行」开关，循环语义由上面的回绕机制支撑）。

## 文件映射

| 文件 | 职责 |
|---|---|
| `src/sr_od/application/trailblaze_power/trailblaze_power_app.py` | app 节点图 + 类型分派 + 资源记账 |
| `src/sr_od/application/trailblaze_power/trailblaze_power_config.py` | 计划列表持久化 / 下一个计划选择 / 次数回绕 |
| `src/sr_od/application/trailblaze_power/trailblaze_power_run_record.py` | 按日运行记录 |
| `src/sr_od/application/trailblaze_power/trailblaze_power_app_factory.py` | 约定式自动注册 |
| `src/sr_od/gui/interface/one_dragon/sr_power_plan_interface.py` | 体力计划 GUI（计划卡片增删改 / 排序 / 循环开关） |
| `src/sr_od/application/div_uni/operations/ornamenet_extraction.py` | 饰品提取执行链（见类型文档） |
| `src/sr_od/application/trailblaze_power/use_trailblaze_power.py` | 标准副本执行链(op 迁入本域;战斗等待窗常量已抽 `challenge_mission/battle_wait_windows.py` 共享模块,周本挑战核心同源消费) |
| `src/sr_od/application/trailblaze_power/use_trailblaze_power_by_name.py` | 按名字刷本的入口：委托 `UseTrailblazePower`，结局放进返回状态（见「按名字刷本」） |

## 迭代设计

本文件是开拓力应用的设计正本，只写系统现在就是这么设计的，架构改了就更新它。增量迭代不在设计文档区里设目录：每次迭代的设计、任务、对抗报告和交付物放项目临时区 `.temp/changes/`（活跃的在 `active/<立项日期-主题>/`，收口后移入 `archive/`），流程见 skill `od-dev-run-iteration`；收口时把定稿的设计更新回本文件，本文件不引用迭代目录里的内容。
