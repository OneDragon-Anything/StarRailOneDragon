---
app_id: sim_universe
last_updated: 2026-12-17
source: application/sim_universe/ 代码(@operation_node 节点链)
---

# 模拟宇宙 应用编排(sim_universe)

重 app(多 op 编排),常驻 Roguelike 玩法自动化。玩法机制见 [gameplay/sim_uni](../../../game/gameplay/sim_uni.md),画面见 [screen 模拟宇宙](../../../game/screens/模拟宇宙.md)。

## 顶层编排:SimUniApp(`sim_uni_app.py`)

**入口循环**(完成后回到「检查运行次数」跑下一个宇宙,直到次数满 / 异常超限):

```
检查运行次数 → 识别初始画面 → 传送 → 选择宇宙 → 选择难度 → 开始挑战
            → 选择命途 → 自动宇宙 → [异常退出] → 领取每周奖励 → 完成后返回
```

节点链(状态分支):
- **检查运行次数**(is_start):`init_for_sim_uni`(加载文字识别、异步预热小地图、按当前配置校正模拟宇宙的识别模型;操作单元经项目服务单独运行时，识别模型由检测器按需建，见 [../screen_state/yolo_screen_detector.md](../screen_state/yolo_screen_detector.md));精英日/周次数满 → `STATUS_ALL_FINISHED`;异常 ≥10 → `STATUS_EXCEPTION`。
- **识别初始画面**:`get_sim_uni_initial_screen_state`;若已 `SIM_TYPE_NORMAL`(在入口)+ all_finished → `STATUS_TO_WEEKLY_REWARD`。应用约定的起点是大世界、指南或模拟宇宙入口;人物还在楼层内时不保证能正确起步。
- **传送**:`GuideTransport`(指南·旷宇纷争·差分宇宙·前往模拟宇宙)。
- **选择宇宙**(`ChooseSimUniNum`):`STATUS_RESTART`(重新开始)→ 选难度;`STATUS_CONTINUE`(继续)→ 开始挑战。
- **选择难度**(`ChooseSimUniDiff`)→ 开始挑战。
- **开始挑战**(`SimUniStart`):`STATUS_RESTART` → 选命途;`STATUS_CONTINUE` → 自动宇宙。
- **选择命途**(`SimUniChoosePath`)→ 自动宇宙。
- **自动宇宙**(`SimUniRunWorld`):跑层;`success=False` → 自动宇宙发生异常。
- **自动宇宙发生异常**:debug 原地 fail;否则 → 异常退出。
- **异常退出**(`SimUniExit`)→ (边)回检查运行次数。
- **领取每周奖励**(`SimUniClaimWeeklyReward`)← `STATUS_TO_WEEKLY_REWARD`。
- **完成后返回**(`BackToNormalWorldPlus`)← `STATUS_EXCEPTION` / 领取每周奖励(含 fail)。

## 宇宙级:SimUniRunWorld(`auto_run/sim_uni_run_world.py`,完成整个宇宙)

**挑战楼层**(`SimUniRunLevel`)循环:
- `STATUS_BOSS_CLEARED`(首领通关)→ 结束(`STATUS_SUCCESS` 通关)。
- `success=False` → 异常处理(debug `round_fail` / 否则 `SimUniExit`)。
- 战斗失败(`SimUniEnterFight.STATUS_BATTLE_FAIL`)→ 战斗失败结算 → 战斗失败结算确认 → 点击空白处继续。

连续两次同队伍后 `skip_check_members=True` 跳过组队检测。

## 楼层级:SimUniRunLevel(`auto_run/sim_uni_run_level.py`,单楼层)

```
等待加载 → 识别组队成员 → 切换1号位 → 识别楼层类型 → 匹配路线 → 按类型运行路线指令v1
                                                                       ↓ (失败/无路线)
                                                                  按类型运行路线指令v2
                                                                       ↓ (ENTRY_NOT_FOUND)
                                                                  重置(最多1次)→ 回识别楼层类型

按类型运行路线指令v1 —(失败·开场未发现目标)→ 按预录路线走 —(失败)→ 按类型运行路线指令v2
```

- **等待加载**(`SimUniWaitLevelStart`)。
- **识别组队成员**(`CheckTeamMembersInWorld`,可 skip)→ **切换1号位**(`SwitchMember`)。
- **识别楼层类型**:`get_level_type`;失败 `round_retry`。
- **匹配路线**:仅 **3-8 宇宙 COMBAT 楼层**,小地图 `match_best_sim_uni_route`,**两次一致**才认定(牺牲时间换稳定)。
- **按类型运行路线指令v1** → `_get_route_op`;BOSS 通关 → `STATUS_BOSS_CLEARED`。
- **按预录路线走**:v1 以 `SimUniRunCombatRouteV2.STATUS_NOTHING_AT_START` 失败时,改跑 `SimUniRunCombatRoute`(预录路线);失败(`MoveDirectly.STATUS_NO_POS` / `MoveToNextLevel.STATUS_ENTRY_NOT_FOUND`)→ v2 兜底。进本节点即记「本层已试过预录路线」。
- **v2**:`v1` 失败(`MoveDirectly.STATUS_NO_POS`)/ 无路线 / 匹配路线失败 → v2 兜底。
- **重置**:`ENTRY_NOT_FOUND` → `ResetSimUniLevel`(最多 1 次)→ 回识别楼层类型;超限 `STATUS_NO_RESET`。

**楼层类型**(`SimUniLevelTypeEnum`):`COMBAT`(战斗)/`EVENT`(事件)/`TRANSACTION`(交易)/`ENCOUNTER`(遭遇)/`RESPITE`(休整)/`ELITE`(精英)/`BOSS`(首领)/`ANY`(差分4.0 位面)。

## 路线 op 分工(`_get_route_op`,按楼层类型选 op)

| 楼层类型 | v1(预录路线) | v2(算法兜底) |
|---|---|---|
| COMBAT 战斗 | `SimUniRunCombatRoute`(需 route,3-8 宇宙) | `SimUniRunCombatRouteV2` |
| EVENT / TRANSACTION / ENCOUNTER | — | `SimUniRunEventRouteV2` |
| RESPITE 休整 | — | `SimUniRunRespiteRouteV2` |
| ELITE / BOSS 精英/首领 | — | `SimUniRunEliteRouteV2` |

## 精英层、首领层路线(SimUniRunEliteRouteV2)

精英层和首领层共用这条路线(`move_v2/sim_uni_run_elite_route_v2.py`),走目标引导:识别小地图红点 → 向红点走近 → 进入战斗 → 战斗后处理 → 找下层入口;首领层打完直接退出。节点流转(`describe_operation_flow` 输出,不含框架自动加的两个节点,共 10 个节点、13 条边;`status=` 表示只有节点返回该状态才走这条边,「兜底」是该方向其余状态的落点):

```
[起点] 区域开始前
  └─(兜底·成功)→ 识别小地图红点
识别小地图红点
  ├─(成功·status=小地图有红点)→ 向红点移动
  ├─(成功·status=小地图无红点)→ 无红点处理
  └─(成功·status=已进行战斗)→ 识别下层入口
向红点移动
  └─(成功·status=已到达)→ 进入战斗
无红点处理
  └─(兜底·成功)→ 识别下层入口
识别下层入口
  ├─(成功·status=首领后退出)→ 首领后退出
  ├─(成功·status=识别到下层入口)→ 向下层移动
  └─(成功·status=识别不到下层入口)→ 转动找目标
进入战斗
  ├─(兜底·成功)→ 战斗后处理
  └─(成功·status=开战失败 重新走位)→ 向红点移动
首领后退出 [终点]
向下层移动 [终点]
转动找目标
  └─(兜底·成功)→ 识别小地图红点
战斗后处理
  └─(兜底·成功)→ 识别下层入口
```

**开战落空重新走位**:「进入战斗」调 `SimUniFightElite` 开战。点过攻击、人还在楼层移动画面、没进战斗画面叫「开战落空」,此时开战指令以「尝试攻击进入战斗画面」失败。第一次落空,「进入战斗」返回成功并带状态「开战失败 重新走位」,回到「向红点移动」重新走位一次,再开一次战;第二次落空按上限失败,路线以「尝试攻击进入战斗画面」失败,不再多试。开战的别的失败(战斗失败、未知状态等)不触发重新走位,整条路线以那个失败结束;「向红点移动」失败,整条路线同样以那个失败结束。

- **重新走位带「敌人一定存在」**:重新走位那一次「向红点移动」带 `enemy_must_exist=True`——重新走位时怪一定还在,小地图没红点不算到达,向前找约 6 秒还没有红点,以「未发现敌人」失败;首次走近不带,沿用 `SimUniMoveToEnemyByMiniMap` 的默认行为。
- **落空存两张现场图**:每次落空在 `.debug/images/` 下存两张,不看调试模式,文件名写进日志。第一张前缀 `SimUniRunEliteRouteV2_fight_miss_<第几次>_arrive`,是刚报「已到达」那一帧,用来看「为什么判到达」;第二张前缀 `SimUniRunEliteRouteV2_fight_miss_<第几次>_fail`,是落空时现截的一帧,用来看「人和怪离多远」。
- **和饰品提取各写一遍**:「走近(`SimUniMoveToEnemyByMiniMap`)→ 开战 → 开战落空时回走近重新走位,最多 1 次」这段编排,这条路线和差分宇宙饰品提取(`ChallengeOrnamentExtraction`,`src/sr_od/application/div_uni/operations/ornamenet_extraction.py`)各写一遍,共用的只有底下的两个子指令(`SimUniMoveToEnemyByMiniMap`、`StartFightForElite`),没有做成一个共用的指令。三处差异:怎么算落空(饰品提取调 `StartFightForElite`,它一失败就算落空;这条路线调 `SimUniFightElite`,只认「尝试攻击进入战斗画面」);首次走近带不带 `enemy_must_exist`(饰品提取带;这条路线首次不带,重新走位那一次带);哪些失败会重新走位(饰品提取任何开战失败都重走;这条路线只有攻击落空重走,别的失败原样失败)。规矩:再有一条路线要用这段编排,先把它抽成共用的指令,不再抄第三遍;合并以前先抹平上面三处差异。

## move v1 vs v2

- **v1**(`move_v1/`,`SimUniRunCombatRoute` + `MoveToNextLevel` + `sim_uni_move_to_enemy_by_mm`/`_detect`):靠**预录路线**(`sim_uni_route_data`,小地图对大地图定位),仅 3-8 宇宙战斗楼层;精度高但依赖路线数据;按坐标走,不依赖看见怪。
- **v2**(`move_v2/`,`SimUniRunCombatRouteV2`/`Elite`/`Event`/`Respite` + `sim_uni_run_route_base_v2`):**算法兜底**,覆盖所有楼层类型;靠目标引导(小地图红点 → 画面目标检测 → 下层入口),都找不到时盲走 1 秒、原地转圈。
- **流程**:COMBAT 楼层匹配到路线且 `algo≠2` → v1;`algo=2`、无路线、匹配路线失败 → v2;v1 定位失败(`MoveDirectly.STATUS_NO_POS`)→ v2;其他楼层直接 v2。
- **开场交棒**:战斗层匹配到路线、`algo=2`、本层还没试过预录路线时,v2 带 `exit_if_nothing_at_start=True` 运行。开场第一次「识别不到任何内容」、人物未移动、画面上没有「点击空白处关闭」弹窗 → v2 复原视角,以 `STATUS_NOTHING_AT_START` 失败;楼层指令改走预录路线(「按预录路线走」)。
  - 动机:v2 靠目标引导。打到一半退出后重新进入的楼层,人物回到路线起点,近处的怪已经没了,剩下的怪离起点太远,小地图和目标检测都够不到,v2 起不了步。
  - 约束:必须开场决定。v1 的移动(`MoveDirectly`)把路线起点当成人物当前位置,定位结果离上一个点超过大约一秒的跑动距离就丢弃;人物走过再交棒,v1 会判 `STATUS_NO_POS`。打完架以后的那一段不按这条算,按放宽期算(见下)。目标引导打完一场、在交接有效时长(`MoveDirectly.after_fight_handoff_valid_seconds`)内交给预录路线的,预录路线的第一段移动也进放宽期,日志里的来源写「巡逻后」。
  - 边界:本层试过预录路线后,v2 不再交棒(防两套算法来回踢);精英/首领层只有 v2。
- **放宽期**:每条「进入战斗」指令(`SimUniEnterFight` / `WorldPatrolEnterFight`)结束时,把该场里人物被按方向键走的总秒数登记到上下文(`ContextPosInfo.hand_over_after_fight`),成功、失败都登记;下一条「移动」指令开始时取走并清零(`take_after_fight_handoff`),登记后超过 `MoveDirectly.after_fight_handoff_valid_seconds` 作废。进放宽期的来源有三种:新起的移动取到有效登记(来源记「巡逻后」)、移动指令内部的打斗打完(「内部打斗」)、被困重找改用了新位置(「被困重找」)。预录路线里,巡逻跑完由「执行路线指令」的「巡逻后量位置」节点先量(操作单元「原地量位置」),量到的位置成为路线指令手里的位置;下一条「移动」取不到登记、不进放宽期;量不到以「无法识别坐标」结束。放宽期里人物站住,每轮以锚点(打斗前最后记下的位置;被困重找改用后即新位置)为中心、按放宽的范围找位置。范围 = 移动距离 + 5 格,移动距离 = 跑速 × (走路秒数 + `MoveDirectly.after_fight_extra_seconds`) 向上取整。连续两轮算出的位置相差小于 `MoveDirectly.after_fight_confirm_distance` 才确认;确认的位置记为上一个记录点,直线检查的起点(`MoveDirectly.line_start`)换成它,下一轮起回到平时算法。放宽期里又打了一场:锚点不变、走路秒数相加,打完从头数两轮确认。从第一次算位置起满 `MoveDirectly.after_fight_timeout_seconds` 还没确认,以 `MoveDirectly.STATUS_NO_POS` 结束;楼层指令本就对这个状态有去向,转给目标引导。放宽期每轮算出位置都存一份小地图样本,没算出的轮不存。战后放宽、放宽期确认对模拟宇宙、锄大地、自定义组合路线都生效。
- **被困重找**(只在模拟宇宙打开,`MoveDirectlyInSimUni` 覆盖 `MoveDirectly.refind_on_stuck`):判定人物被困时,先重找位置再脱困。以原来以为的位置为中心,按 `MoveDirectly.refind_radii` 逐级扩大范围,最后一级是整张大地图;每级取分数最高的一处,离原以为的位置小于 `MoveDirectly.refind_near_distance` 判「确实被挡住」,照旧脱困;超过它且把握达到 `MoveDirectly.refind_min_confidence` 判「位置错了」,改用新位置并进放宽期;其余情况扩大到下一级;到整张大地图这一级还没有结论(没有找到、或位置远而把握不到 `MoveDirectly.refind_min_confidence`),判「确实被挡住」,照旧脱困。改用的新位置在下一次被困时先在整张大地图上核实;一段移动改用不超过 `MoveDirectly.refind_max_adopt_times` 次。锄大地和自定义组合路线不开被困重找,判定被困直接脱困。
- **强制只用画面目标检测**(`force_yolo`):战斗层路线 `SimUniRunCombatRouteV2` 和事件层路线 `SimUniRunEventRouteV2` 带参数 `force_yolo`,默认 `False`。传 `True` 时,小地图上有红点(事件层是事件图标)也按没有处理,直接走画面目标检测;排查画面识别的问题时用。楼层指令 `SimUniRunLevel` 的同名参数原样传给它建出的这两条路线,所以经 MCP 单跑楼层指令时传 `force_yolo=True` 就能整层只用画面目标检测。调试开关 `is_debug` 不参与选路:调试模式下同样先看小地图。

## 子 op 目录(`operations/`)

- **entry/**:`choose_sim_uni_num`(选世界)、`choose_sim_uni_diff`(选难度)、`sim_uni_start`(开始挑战)、`sim_uni_claim_weekly_reward`(领每周奖励)。
- **bless/**:`sim_uni_choose_bless`(选祝福)、`sim_uni_drop_bless`(弃祝福)、`sim_uni_upgrade_bless`(强化祝福)、`sim_uni_choose_path`(选命途)。
- **curio/**:`sim_uni_choose_curio`(选奇物)、`sim_uni_drop_curio`(弃奇物)。
- **event/**:`sim_uni_event`(事件)。
- **battle/**:`sim_uni_fight_elite`(打精英)。
- **move_v1/**:`move_to_next_level`、`sim_uni_move_to_enemy_by_mm`/`_detect`、`sim_uni_run_combat_route_v1`、`move_directly_in_sim_uni`、`sim_uni_route_op`。
- **move_v2/**:`sim_uni_run_combat_route_v2`、`sim_uni_run_elite_route_v2`、`sim_uni_run_event_route_v2`、`sim_uni_run_respite_route_v2`、`sim_uni_run_route_base_v2`、`sim_uni_move_to_next_level_v3`。
- **auto_run/**:`sim_uni_run_world`、`sim_uni_run_level`、`reset_sim_uni_level`、`sim_uni_wait_level_start`。
- **根**:`sim_uni_exit`(退出结算)、`sim_uni_enter_fight`(进战斗)、`sim_uni_event`、`sim_uni_move_utils`。

## 祝福选择:SimUniChooseBless(`bless/sim_uni_choose_bless.py`)

调用方:`SimUniEnterFight._handle_not_in_world`(战斗结束后画面分派,识别为 `SIM_BLESS` 才调用)、`SimUniChoosePath` / `SimUniEvent` 等流程尾部的连续祝福。

节点链:`等待画面 → 选择祝福 → 选择后等待结束`。

- **等待画面**:`in_sim_uni_choose_bless` = 左上角标题**裁剪 OCR**(通用画面/左上角标题 area,非全图)对「选择祝福」做 LCS≥0.55 匹配(LCS=最长公共子序列,相似度=长度占比,对 OCR 局部误字鲁棒);`skip_first_screen_check=True` 时跳过(调用方已确认画面)。
- **选择祝福**:全图 OCR(`bless_utils.get_bless_pos`)——祝福名与库(`SimUniBlessEnum`)difflib 匹配,且须与卡片正下方的命途词(毁灭/记忆/巡猎…)**配对成功**才算识别成功(防非祝福词误配);选卡按 `SimUniChallengeConfig` 优先级,无优先级可满足时点重置祝福换一批。
- **选择后等待结束**(快速返回设计,见下节)。

### 快速返回设计(攻击尽早开始)

**设计约束(游戏机制)**:模拟宇宙楼层内战斗结束后怪物不消失,祝福选择期间队伍处于可被攻击的暴露状态;祝福选择流程的收尾耗时直接换算成受击风险。

**设计响应(as-built)**:选择确认后尽快让「进入战斗」(`SimUniEnterFight`)恢复攻击判定——

- `choose` 点确认后仅 0.1s 即交棒;
- `wait_not_in_bless` 单一轮询分支(0.2s 步长):title 裁剪 OCR 读到「选择祝福」消失(收祝福动画完成)立即成功返回,让 `SimUniEnterFight` 尽早恢复攻击判定;确认后仍在页超过 **3s**(自 `choose_bless_time` 起算)= 连续祝福页刷新,返回 `STATUS_STILL_BLESS` 交上层分派再起一轮(每连续祝福轮多约 1.5s,换取不与收页动画竞态)。采用轮询而非固定时长等待:动画超 1s 时固定时长会使父 op 误判仍有祝福再起一轮,对着已关闭页面空识别至 FAIL(边界见下)。
- `SimUniEnterFight._choose_bless`:op 成功 → `round_wait()` 零等待立刻回到攻击判定。

**边界**:默认分支的固定 1s 与收祝福动画时长存在竞态——动画超过 1s 时,`SimUniEnterFight` 下一轮的标题裁剪 OCR 仍读到「选择祝福」,误判「仍有祝福要选」而再起一轮 `ChooseBless`;该轮对着已关闭的页面空识别至 FAIL(非致命:失败后流程继续,但产生误报失败与噪音)。轮询分支等「真实状态」而非固定时长,不存在该竞态。

## 配置 / 数据

- `sim_uni_config.py` / `sim_uni_challenge_config.py`:挑战配置(周宇宙 / 难度 / 命途 / 精英日·周次数)。
- `sim_uni_route_data.py` + `sim_uni_route.py`:预录路线数据 + 路线模型(v1 用)。
- `sim_uni_data.py`:世界(`SimUniWorldEnum`)/ 命途(`SimUniPath`)/ 楼层类型(`SimUniLevelTypeEnum`)枚举。
- `sim_uni_run_record.py`:运行记录(精英日 / 周次数)。
- `sim_uni_screen_state.py`:画面状态判定(`get_sim_uni_screen_state` / `get_level_type` / `get_sim_uni_initial_screen_state`)。

## 待查

- v1 预录路线数据覆盖范围(3-8 宇宙战斗楼层)是否随版本更新需补。
- 差分宇宙 4.0(`ANY` 楼层 / 选择站点 / 选择奇迹 / 欢愉假面)目前仅在 `BackToNormalWorldPlus` 有退出处理,`SimUniRunLevel` 的 `ANY` 分支未在 `_get_route_op` 覆盖(返回 None → fail)—— 是否需补待评估。
- 战斗失败路径:`SimUniRunWorld` 处理「战斗失败-终止/确认/点击空白」,与 `sim_uni.yml` 的战斗失败 area 对应;`BackToNormalWorldPlus` 也有战斗失败兜底,两者职责边界待确认。
