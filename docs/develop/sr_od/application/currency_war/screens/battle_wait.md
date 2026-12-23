# 战斗等待(battle_wait · 战斗/结算窗族)

> 代码 = `operations/cw_screen/cw_screen_battle_wait.py::CwScreenBattleWait`(驻留状态机,单 node `wait`;用户裁定豁免两 node 形态)+ `::SettlementState`(战斗/结算链跨迭代状态机;`cw_loop.py::CwLoop.handle_init` 随 RunLoop 实例化注入,`__init__(ctx, st, config)`)。职责:出战结束后的战斗/结算窗驻留——等结算 → 结算处理(遥测读点 → 点「继续挑战」)→ 完成白名单/团灭终局分叉返回主循环。战斗自动进行(auto-battler),玩家无操作面。路径根 = `src/sr_od/application/currency_war/`。
> 驻留状态机豁免(用户裁定):本 op 单 node `wait()`(「战斗等待」,`node_max_retry_times=400`)——出口判定(大厅终局识别标志/完成白名单)与分支链在单 node 内逐轮重判,拆观察/决策动作两 node 会把出口判定与分支序的轮次耦合切开;内部结算链(`_write_settlement_observation`/上报函数 `report_settlement_frame`/SettlementState)的时序不变。report = `kernel/cw_screen_report/battle_wait.py` 占位(结算覆盖写端在结算域,非画面观察记账,op 层零调用)。

## 1. 分发判定

- 外循环战斗窗分支,**双入口**(`cw_loop.py::CwLoop.loop` 战斗窗分支):①出战驻留标志 `_battle_wait_active`(备战分支出战成功置位);②帧判定 `_frame_in_battle_window`(中断恢复的对局/残留结算屏;判定集 = 继续挑战按钮/局终页标题/数据统计/点击空白加速/总伤害/前往结算·返回货币战争——简报「下一步」刻意不列,与终局链共享词形宁缺勿造)。分发时注入宽限计时起点 `self._settle.battle_ts = self._battle_ts`。
- 位置:阶段二默认分支之后、大厅收尾分支之前(分发结构 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2「战斗窗」行)。外循环只回答「在不在战斗窗口」,单元内部分类(等待/结算页/败局链/过场屏)归本 op 分支链,不进外循环。
- 完成白名单的备战系一项与外循环备战认领同一个函数、画面清单更宽:`_hit_completion_anchor` 经 `CwOperation.current_prep_screen` 判「已回到备战」,清单 = 备战家族四画面 + 压在备战上的奇遇介绍浮层 + 压在备战上的三个商店面板(`PREP_ARRIVAL_EXTRA_SCREENS`;战后回到备战时商店自动展开、进新节点时黑市商店自动弹出——面板和浮层的处置归主循环);外循环阶段二只认备战家族 + 奇遇介绍浮层(面板要先收回才派备战 op)。两者都不按「购买经验」那块文字判(满级时显示「满级」)。白名单另含补给 / 遭遇节点 / 投资策略 / BOSS简报的识别标志 + boss 简报片段判别与位面过渡 OCR(共享文案「点击空白处继续」不作跨画面判据,排他单一源 = [boss_briefing.md](boss_briefing.md) §1);位面简报不在切换链上,不列。

## 2. 画面形态声明

**空决策形态**(无选择面 ∧ 无逻辑态账;推进为流程义务)。本 op 为结算链并入的既有 op:轮询等待/长按兜底/宽限等重试语义为 as-built 保留,不在「新 op 单尝试」适用范围内([README.md](README.md) §3 形态判据的既有 op 豁免);无策略器问询。结构判据 = 逻辑单元生命周期 owner:战斗+结算是一个单元(开始 = 出战,结束 = 白名单识别标志/团灭终局),单元内多阶段由分支链分类。sim 侧对应项 = 不适用(sim 事实来源为 coarse 结算产出非画面段)。节点 = `wait`(`@operation_node(name='战斗等待', node_max_retry_times=400)`)。

## 3. 观察面

驻留型轻观察(每轮 `round_wait` 后重截重判 = 等待型轮询观察;终局识别标志/完成白名单出口判定含早退轮次语义,归 `wait` node 内)。结算观测回路(`_record_round_outcome`)的读和写与 MCP 的画面观察器是同一份代码:认一遍 `obs/cw_settlement_obs.py::read_settlement_frame`(一帧上的全部读数——战后生命值、胜负、连胜连败、挑战进度、头部「X-Y」与节点类型、等级经验、伤害遥测)→ `round_outcome_from_reading`(遥测行 `RoundOutcome`);上报 = `operations/cw_screen/cw_screen_settlement_observer.py::report_settlement_frame`(见 §6)。MCP 这条路(`analyze_screen` 在三个结算画面上)调的底层函数 `observe_settlement_screen` 是这两个零件的连用。分支链另消费解析工具箱(`obs/cw_settlement_obs.py`):`parse_settlement_progress`/`parse_progress_fill_ratio`/`read_settle_damage_breakdown`/`settle_page1_progress_sign`;`obs/cw_observation.py::read_phase_round`(last-known 兜底源)。结算金读链:读数里的「存量 <N>」token 解析失败(当前版本结算布局无该 token)→ `read_settle_gold_opt` 右上角货币计数定点读 + 稳定门(首读失败补采一帧;帧间不一致取末帧 + 冲突保留证据,补采上限 = `SETTLE_GOLD_MAX_POLLS`);token 与定点读双失败且胜局 = 落全帧 token 保留证据行供解析器加固对账;败局页无面板,读失败为预期形态。结算读数即对账边界:结算写点见 §6(时序红线 = 「结算即写」,禁惰性化)。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;本屏无注册表动作 op、无策略器问询,动作 = 驻留状态机内的内置机械动作 + 一个画面框 op 委托分支(继续挑战推进 = `cw_op/cw_op_settle_confirm.py::CwOpSettleConfirm`,形态归属 = [op-layer.md](op-layer.md) §2.1 节点推进上报族例外——非动作注册表面、无 CwAction param);「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无注册表动作 op——继续挑战推进分支(挑战成功结算段) | 宿主每轮认出结算帧后**委托 `CwOpSettleConfirm`**(一次运行只点一下画面档「按钮-继续挑战」中心,不截图不找钮)。agent 手动局先认出结算画面后直接调同一个 op。一次停留的第一次进入先做结算链(采集钩子 `settle_frame_collect` → 读点前等 1.5s + 重截 → `_record_round_outcome` → 新帧指纹计数),之后每次进入只委托;宿主的停留计数 `SettlementState.settle_stay_rounds` 满 `CwOpSettleConfirm.SETTLE_STAY_LONG_PRESS` 次以后以 `long_press=True` 委托(在同一个点按住 0.5 秒兜底)。op 里:点击 → 遭遇奖励兑现回调(`kernel/cw_encounter_selection.py::claim_encounter_reward`)→ `report_node_advance(trigger='settle_confirm')` 点击即上报;宿主对 op 失败 `round_fail` 退出 | 节点推进上报 settle_confirm([skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §4;宿主侧无动作上报) | 否(非终结):op `round_success` 返回宿主 `round_wait` 驻留,出口判定 = 宿主 ③段白名单 |
| 无注册表动作 op——终局链按钮族推进分支(局终页/前往结算链) | 画面 op 内置动作(OCR 按钮族「前往结算/下一页/下一步/返回货币战争」命中即点;全 miss 点空白 `BLANK`) | 无自上报(败局补录 `_record_loss_page` = telemetry-only 观察写端) | 否(非终结):发出后 `round_wait` 逐页推进 |
| 无注册表动作 op——点空白加速分支(结算页1 动画帧) | 画面 op 内置动作(OCR「点击空白加速」命中点空白) | 无自上报(progress/三项暂存 = 观察写端) | 否(非终结):发出后 `round_wait` |
| 无注册表动作 op——过场屏推进分支 | 画面 op 内置动作(OCR「总伤害」∨「货币战争-结算.标识-数据统计」命中点空白) | 无自上报 | 否(非终结):发出后 `round_wait` |
| 无注册表动作 op——自动战斗自愈分支 | 画面 op 内置动作(「货币战争-战斗.标识-我方行动待操作」∧「标识-回复技能」两个 id_mark 连续命中 → 点「货币战争-战斗.按钮-自动战斗开关」) | 无自上报 | 否(非终结):开关动作后 `round_wait(wait=2)` 覆盖切换生效窗 |
| 无注册表动作 op——未知帧 bail 分支 | 画面 op 内置动作(宽限外连续 `UNKNOWN_BAIL_N` 轮全 miss → 截图保留证据) | 无自上报 | **是(bail 结束本次访问)**:round_fail 交由主循环未知画面兜底链接手(不停机,裁决权留外循环) |

分支链 `_dispatch_frame` 自上而下(OCR 检测命中即点命中位置,检测/点击同源;`pre_delay=0` 保持检测即点):

| 分支 | 判定识别标志 | 动作与等待语义 |
|---|---|---|
| 挑战成功结算 | 「货币战争-结算.按钮-继续挑战」 | 一次停留的第一次进入:采集钩子 → 读点前等 1.5s + 重截(结算数据后于按钮渲染,用户口述)→ `_record_round_outcome` → 新帧指纹计数(`last_settle_fp` 同屏指纹,点击不生效不虚增 `rounds_done`);每次进入:停留计数加 1 → 委托 `CwOpSettleConfirm`(点击〔停留满了改长按〕/兑现回调/settle_confirm 推进上报随 op);op 失败 → bail 交外循环兜底链 |
| 局终页 | 「货币战争-结算-终局.标识-挑战进度」∧「标识-挑战结束」∧ 无继续挑战 | 进度符号(`settle_page1_progress_sign`):neg → 置败局标志;面板延迟门(`SETTLE_PANEL_WAIT_S`:伤害说明面板 visible 或超时才放行推进,超时兜底覆盖胜轮面板整块不现);页1 三项暂存(`settle_page1_progress`/`settle_page1_settle`,消费时同窗校验 `settle_p1_battle_ts == battle_ts`);`_record_loss_page`(telemetry-only 补录,同屏指纹防重)→ 按钮族 OCR(`前往结算/下一页/下一步/返回货币战争`)命中即点,全 miss 点空白 `BLANK` |
| 点空白加速 | OCR「点击空白加速」 | progress/三项暂存 + 面板延迟门 → 点空白加速(结算页1 动画帧) |
| 前往结算链 | OCR 按钮族(同上四按钮) | 「前往结算」帧补 outcome 行(指纹防重);「下一步」∧ OCR「挑战失败」→ hp=0 补录 + 置败局标志;命中即点 |
| 战斗/过场屏 | OCR「总伤害」∨「货币战争-结算.标识-数据统计」 | 点空白推进 |
| 等待结算画面 | `_in_battle_grace` 宽限内(§8) | 自动战斗未开检测:「货币战争-战斗.标识-我方行动待操作」∧「标识-回复技能」两个 id_mark 连续命中(时长 = 代码内联判定值,防技能演出相似视觉单帧误判)→ 点「按钮-自动战斗开关」自愈(点击非按键:开关为画面按钮,对窗口焦点敏感);否则静止 `round_wait` 轮询 |
| 未知帧 | 全 miss | 连续 `UNKNOWN_BAIL_N` 轮 → 截图保留证据(`battle_wait_bail` 前缀)→ `round_fail` 交由主循环未知画面兜底链接手(不停机,裁决权留外循环) |

## 5. 终结与交回

出口在 `wait()` node 内、分支链之前:

| 出口 | 判定 | 语义 |
|---|---|---|
| `terminal_lobby` | 「货币战争-大厅.标识-创业指南」 | 团灭终局链终点(「返回货币战争」落点)→ round_success 交外循环大厅收尾分支(运行收尾/分配器/存档装配写端在彼处,不随 op 化迁移;对局循环终止) |
| `back_to_loop` | 完成白名单:框架认出已回到备战(`current_prep_screen`,清单 = 备战家族 + 奇遇介绍浮层 + 商店面板)∨ `cw_screen_battle_wait.py::SETTLE_COMPLETION_ANCHORS` 任一(判定本体 = 同文件 `hit_settle_completion_anchor`;补给/遭遇节点/投资策略/BOSS简报识别标志)∨ boss 简报片段判别 ∨ 位面过渡 OCR(带 boss 排他) | 「已回备战系画面」宽到达判定 → 返回主循环全分支重判;白名单后的面板处置由循环分发承接,不在本 op 承诺内 |
| bail | 未知帧超 `UNKNOWN_BAIL_N` | round_fail 交兜底链(超时兜底语义) |

外循环 `on_result` 回调 = 战斗宽限守卫域(留外循环):`_settle.saw_settlement` → `_battle_ts=None`(窗口关,watch 恢复);`_battle_wait_active=False` 标志清除出口归一(白名单/终局/bail 都清)。

## 6. 状态上报面

结算读数 → GameState/Session 覆盖链(`_record_round_outcome` = 结算观测回路,结算点即时直写;观察半写点单一源 = 模块级 `_write_settlement_observation`):

- **观察半直写**(「结算即写」时序红线,禁惰性化):`_write_settlement_observation` = `session.performance.record(obs)`(`RoundOutcome` 入 history 存档;last_streak/last_hp 等 session 防御缓存已随终态契约 §A/§B 停用——streak/hp/gold/level 真值链由结算覆盖写端直入状态容器(GameState) gs,失读 None 化跳过语义由覆盖写端承载);同点过 `hp_confidence ≥ 0.9` 门更新 `SettlementState.last_outcome_hp`(summary final_hp 真值源)。
- **状态容器半覆盖写**:`operations/cw_screen/cw_screen_settlement_observer.py::report_settlement_frame`(结算真值的唯一上报口,bot 的结算观测回路和 MCP 的画面观察器都调它;bot 传遥测行,胜负和进度取行上并过页 1 暂存的值)→ `kernel/cw_game_state.py::apply_settlement_cover`(GameState settlement 域:hp_after/streak_after/killed/progress_delta/gold/level/xp——金/等级/经验仅胜局,缺席不写;note=`battle_done:<节点类型>`;best-effort 失败不阻塞)。金读链在用形态见 §3;读失败 = gold 缺席不写(本局无金真值覆盖)。结算域字段语义 = cw_game_state Settlement 字段注释。
- **利息累计计数刻(公司契约条件分支,来源 A/B)**:结算覆盖窗内金真值落账后,胜局结算屏「获得金币总览」面板息行直读(区域裁剪放大 OCR;息行缺席 = 0、识别标志不在/值失读 = None 该刻不计数)→ `record_interest_earned` + `check_env_interest_grants`(条件发放两笔写,sig = logic_hook 族 group `battle-wait:env-grant` 同 streak 形态);败局侧唯一计数刻 = 1f 失败页败局行写点(telemetry 分支 killed is False 门内)推算入账(息 = interest(备战帧金, resolved cap)+ flat;`estimate_node_interest` 单一源),「前往结算」补录路径零计数防双计;同节点结算重处理由 `SettlementState.interest_counted_pos` 节点一次性标志位拦零双加。计数/条件矩阵域规格 = cw_game_state env_grants_done 字段注释 interest_threshold 条件键。
- **plane/round 真值覆盖**:结算屏头部「X-Y」对 last-known 走单调门覆盖;双读不等 → log 行披露(缺陷台账留证面随缺陷台账废弃拆除);残留屏(`_mark_relaunch_residual`)豁免并按屏面真值校正。
- **节点类型**:首领识别 id_mark(『货币战争-结算.标识-首领』画面位)> gs 推导(`kernel/cw_game_state.py::node_kind_of`;session 识别源已停用,单一源 = 状态容器)> 探针表兜底(`_node_type_from_table`,宿主 = `gs.node_books.plane_node_table`)> 缺省『普通战斗』;节点类型名统一 = `_normalize_node_type`。
- **killed 判定两路**:进度符号(`progress_delta > 0`)+ killed 文本双置信度(认一遍 `read_settlement_frame` 内)——均须在结算画面识别出来(胜负判定必须在结算画面识别,用户裁定);两主路径同失 = `killed=None` 观察收尾(诚实缺位,禁 HP 推断)。
- **遭遇选档观测面**(环写位):`_cw_selection_write` → `kernel/cw_encounter_selection.py::record_settlement_row`(残留行不入环;telemetry-only 面 `killed` 非显式败局行抑制不入环);对账落盘 hook `_cw_selection_capture`(缺省关,启用点 = 标定采集显式接通)。
- **效果账本结算插入位置**:`game_state_of(session).effects.on_battle_end()`(在用注册表零战斗结算触发条目 = 行为面仅事件计数)+ 拷贝仪参与计数 `kernel/cw_effect_inventory.py::settle_copy_machine_participation`(成熟入席落日志)。各独立 best-effort 异常域,失败不阻塞结算链。
- **页1 暂存合并**:进度/三项遥测暂存在页2 记录时合并消费(暂存值优先于页2 同帧读数;跨窗滞留即弃,防上一场污染下一场)。

## 7. 子态与 overlay

子态 = 战斗进行中(宽限静止)/ 结算页1 动画帧(「点击空白加速」)/ 挑战成功结算页 / 败局链多页(前往结算 → 下一页 → 下一步 → 返回货币战争)/ 战斗/过场屏(总伤害/数据统计)/ 自动战斗未开双 id_mark 态。event overlay 不在本窗内(阶段一身份分发/特殊规则分支先行分流);白名单 miss = 继续驻留,不结束本次访问。

## 8. 守卫与防线

- **出战宽限(口径)**:`BATTLE_WATCH_GRACE_S` 内未见结算屏 = 战斗进行中合法静止,不进未知帧计数;关窗 = 见结算屏(`saw_settlement`)。`battle_ts` 由外循环注入。
- 未知帧 bail 上界 `UNKNOWN_BAIL_N`(节点作用域预算;战斗特效长帧期已由宽限挡在计数外,本值只适用于「结算后卡死」形态)。
- 结算屏点击未生效的长按兜底(停留计数 `settle_stay_rounds` 归宿主,阈值常量 `SETTLE_STAY_LONG_PRESS` 与长按点击在 `CwOpSettleConfirm`;中间出现非结算帧计数归零;见 §4 分支表);同屏指纹防重(`last_settle_fp`/`last_loss_fp`);败局标志 `saw_defeat_settlement` 的判定取两类证据之一:进度符号为负;或面板出现负数条目且其位置序号不小于 `SETTLE_DEFEAT_LATCH_MIN_POS`(= `(2, 5)`,按元组比较)——次级证据裁决 = `_defeat_latch_by_secondary`,节点真值键 = 状态容器 node 读口,证据不足时不置败局标志;relaunch 残留结算屏判据宽限 `RELAUNCH_SETTLE_GRACE_S`。
- 自动战斗检测连续命中计时(防单帧误判);开关动作后 wait 覆盖切换生效窗。

## 9. 遥测与测试面

- journal op 名 = 「战斗等待」(dispatch 包装统一落 `[cw-op]` 行)+ 委托 op「货币战争-结算确认」(日志前缀 `[cw-settle-confirm]`);节点推进上报 = settle_confirm journal 行(actor 归因 = `kernel/cw_game_state.py::_NODE_ADVANCE_ACTORS` → CwOpSettleConfirm;判定语义 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §4 / kernel `report_node_advance` 注释);缺陷分键 = `phase_round`/`perception_conflict`(reader_source=`settlement_vs_prep_round`);结算观测日志前缀 `[cw-bwait]`,bail 保留证据 `[cw!]` 行;结算屏时序帧采集 = `operations/settle_collect_hooks.py::settle_frame_collect`(临时采集件,文件自声明清单完成后整段可删)。
- 测试(路径从 `sr-od-test/test/sr_od/` 起):`application/currency_war/operations/cw_screen/test_cw_screen_battle_wait.py`(结算观测回路:画面只读一遍、状态容器经上报函数写入、胜负和进度取并过页 1 暂存的遥测行)、`application/currency_war/operations/cw_screen/test_cw_screen_settlement_observer.py`(底层函数与观察器:读一次、写进状态容器的值、三态真帧、历史图和没有对局上下文不写;结算演出页只给 progress_delta 一个键且不写)、`application/currency_war/obs/test_cw_settlement_obs.py`(认一遍在归档帧上的读数、胜负三态解析、金币稳定门)、`backend/test_screen_observer_scan.py`(结算画面登记的是观察器)。
- game 侧知识:结算时序(用户口述:「继续挑战」按钮出现后约 1.5s 结算数据才渲染完);画面档 = `assets/game_data/screen_info/currency_war_battle.yml`/`currency_war_settlement.yml`/`currency_war_settlement_final.yml`/`currency_war_lobby.yml`。

## 开放设计注

① 结算写点 = 「结算即写」时序红线:驻留状态机豁免两 node 拆分,结算写点不迁不拆(拆入独立对账段必改执行时序,零变更红线优先;用户裁定)。② 结算识别标志 boundary 触发口([op-layer.md](op-layer.md) §6,转点识别标志 boundary 触发口待裁决)不接入调用——结算登记 = 观察写端非动作发出登记,动作识别标志注册表无登记件。
