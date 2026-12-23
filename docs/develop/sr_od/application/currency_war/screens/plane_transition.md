# 位面过渡(plane_transition · 货币战争-位面过渡)

> 代码 = `operations/cw_screen/cw_screen_plane_transition.py::CwScreenPlaneTransition`(两 node 直继承 `SrOperation`)。职责:「点击空白处继续」提示出现即点空白(简报「下一步」后 / 换位面时各一次;位面中途也会出现);完成 = 提示消失(真转移)结束本次访问循环;提示未现 = 该步不适用(fail 交编排壳/循环重新分流)。路径根 = `src/sr_od/application/currency_war/`。

## 1. 分发判定

- 分发 = **阶段一身份行(节点识别标志)**:双「位面」id_mark 全命中即派发本屏 op;身份分支含 boss 判别排他——帧含「强敌」片段(判别单一源 = `cw_screen_boss_briefing.py`)时接管派发 BOSS 简报,不派本屏 op(防 boss 帧位面识别标志可读时误派空 fail)。连续 fail 预算归外循环通用重派防线(`OP_FAIL_REDISPATCH_LIMIT`,[../flow/guards.md](../flow/guards.md) §1)。
- 原位面过渡节点误读兜底(提示 rect 派发)已停用(停用记录 = [../flow/outer_loop.md](../flow/outer_loop.md) §2.3)——节点识别标志 miss 的帧走未知兜底停机保留证据,证据入库后再议标志加固(节点盘模板化)。

## 2. 画面形态声明

**空决策形态**(纯推进 + 链观察;不问策略器,只做固定的观察与推进动作)。两 node 直继承 `SrOperation`(观察 node + 决策动作 node 两个运行节点,合同 = [op-layer.md](op-layer.md) §1.1):观察 node = 提示门(「提示-点击空白继续」,miss = round_fail 返回主循环重新判定)→ 调底层函数 `observe_plane_transition_screen` 一次(`analyze_screen` 在本画面写状态的入口调的也是它;识别只有这一段)——底部节点行读数构造链值 → `report_screen_plane_transition_obs` 落状态容器(GameState)(状态容器 = GameState,游戏状态对象,下同;node_path 整行覆盖 + 开局基线,见 §6)→ 按位合并进节点台账 → obs 挂实例属性。决策动作 node = 顶部落地复查(落地复查 = 动作发出后下一轮检查上一动作是否已生效——画面标志消失;下同。点空白已发 → 提示不在 = 过渡完成 → success;提示在 = 点击未落地 → 再点)→ 点空白推进 → `round_wait` 循环推进(无防御上限;`node_max_retry_times=8` 在用值仅框架异常路径消费)。

## 3. 观察面

提示门 = 「货币战争-位面过渡.提示-点击空白继续」(**本档 area 名无「处」字**;与 BOSS 简报档「提示-点击空白处继续」为两张画面档各自的 area,不相通用)。门 hit → 链观察一次读:认一遍 = `obs/cw_plane_transition_obs.py::read_plane_transition_frame`——三个位面圆盘里找金的 → 位面号;底部节点行每次从画面上找圆定格数(格数不固定:默认位面 1 九格、位面 2 和 3 七格,带「人身意外险」这类投资环境会更多),走过 / 没走过按圆心亮暗分(走过的图标变灰),没走过的用官方图标库认图标(图标匹配与位面详情共用 `obs/cw_node_icon_matcher.py`),最右一格是首领头像、走头像比对;另读推进点。链值构造 = `build_transition_chain`(位面号读不出 / 一格都没读到 = chain None 诚实缺位)。读+写整体 best-effort(异常抑制,不阻塞点击推进)。观察 payload = `CwScreenPlaneTransitionObs`(`on_screen`/`chain`/`screen`,位于 `kernel/cw_screen_report/plane_transition.py`);report = `report_screen_plane_transition_obs` 链写状态容器(见 §6)。提示未现 = 未到位(上位面未结束)或已过去 → fail 交重新分流。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回主循环 `cw_loop.py::CwLoop.loop` 重新识别画面并重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无动作 op——单步推进由画面 op 内置动作完成 | 画面 op 内置动作(内置动作 = 画面 op 内部代码直接执行的固定动作,不经动作注册表派发;决策动作 node `act`:`area_center` 读「货币战争-位面过渡.区域-空白点击」center → mouse_move + click) | 无自上报(观察上报 = `report_screen_plane_transition_obs` 链写状态容器,观察 node 承载) | 是(点空白即终结):`round_wait` 机械部分完成即结束本次访问循环推进,落地复查提示不在 = `round_success`(wait=1.0)返回主循环重新判定 |

单动作 = 点空白:`kernel/cw_obs_core.py::area_center('区域-空白点击', '货币战争-位面过渡')` → mouse_move 先行 + click(overlay 族同款点击时序)→ 固定短等(点击异步落地 + 过渡翻页动画)→ 置位。建档缺失 → `round_fail` 保留证据。

## 5. 终结与交回

落地复查:提示已消失 → `round_success(wait=1.0)` 返回主循环重新判定(下一位面/流转由全分支判定);点击未落地 → 再点一次(`round_wait` 循环推进,无防御上限);首发 miss → fail。

## 6. 状态上报面

链观察写(`report_screen_plane_transition_obs`,纯观测写点,调用方的 best-effort 抑制由观察侧保留):`gs.observe(node_path, chain, evidence='transition_row')` 整行覆盖——位面号取自画面上的金色圆盘,不看状态容器里记的当前位面(刚换位面时画面领先一位面,`chain_node_type` 按位面号过滤);`node_path_baseline` 开局写一次(位面 1、没有走过的格子、基线为空——这是投资环境选择之前的节点排列),位面中途的过渡屏(有走过的格子)不写基线。防御逐位:chain 缺 = 位面号读不出 / 行空,不写(诚实缺位)。链 diff 触发(`maybe_emit_chain_diff`,snapshot=True 豁免两帧门)随写点调用;「两条链是同一个位面才比」的门在 `maybe_emit_chain_diff` 自己里面(备战那一处和这里共用,跨位面比长度和类型没有意义)。

节点台账:底层函数在 report 之后把链上每格的类型按位合并进 `plane_node_sequences`(来源 `transition_row`;走过 / 没认出的格子是 None,不动旧值;投资环境变异窗内不写,守卫与备战顶部那一处同一个)。槽序表、计划表不在本屏写。node_path 字段语义 = cw_game_state 字段注释;链权威版本 = kernel/cw_game_state.py node_path 字段注释与 maybe_emit_chain_diff。

## 7. 子态与 overlay

过渡全屏动画帧,无子态;与 boss 简报的排他见 §1。

## 8. 守卫与防线

`node_max_retry_times=8` 在用值仅框架异常路径消费;连续 fail 预算归外循环通用重派防线([../flow/guards.md](../flow/guards.md) §1);误派防线 = 阶段一身份分支 boss 判别排他(§1);节点识别标志 miss 的帧走未知兜底停机保留证据(位面过渡误读兜底已停用,证据入库后再议标志加固)。

## 9. 遥测与测试面

- journal op 名 = 「位面过渡」;日志前缀 `[cw-flow-plane]`。
- 测试(路径根 = `sr-od-test/test/sr_od/application/currency_war/`):读法 = `obs/test_cw_plane_transition_obs.py`;观察函数与画面观察器 = `operations/cw_screen/test_cw_screen_plane_transition_observer.py`(真帧写 node_path + 节点台账、开局基线只写一次、序列缺位不写、没有对局上下文 / 历史图不写、变异窗内台账不写);op 全链路 = `operations/cw_screen/test_cw_screen_plane_transition.py`(提示门、真读法写链、读链出错不阻塞推进)。
- game 侧知识:「点击空白处继续」提示出现后可点;进位面 2、3 的 1 号节点照常自动开商店,仅开局 1-1 例外(用户口述);底部节点行 = 金色圆盘那个位面的全部节点,走过的格子图标变灰,刚换位面时全是亮的,格数不固定(投资环境会加节点);首领头像在这一屏小、偏暗,裁片按 `cw_node_reader.BOSS_SMALL_PATCH_SCALES` 放大后各比一次、都过线且认出同一家才认(认不出 = 末格记 none);画面档 = `assets/game_data/screen_info/currency_war_plane_transition.yml`。
