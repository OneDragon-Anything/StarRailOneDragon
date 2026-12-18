# 银狼升星二选一(planner · 货币战争-银狼升星)

> 代码 = `operations/cw_screen/cw_screen_yinlang.py::CwScreenYinLang`(两 node 直继承 `SrOperation`)。职责:银狼「我来当策划」策划事件 overlay 一次访问——OCR 两卡文字 → `decide_planner` 选卡 → 点卡下半部选中(press_time 加固)→ 确认步机械完成即结束本次访问。路径根 = `src/sr_od/application/currency_war/`。建档 = `assets/game_data/screen_info/cw_yinlang_star_up.yml`。

## 1. 分发判定

- 阶段一身份分发(旧外循环分支编号已停用):id_mark 识别标志「货币战争-银狼升星.标识-我来当策划」;dispatch 带 on_fail_retry。单一源 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2。
- 触发 = 银狼**每个费用档**升达 2 星各弹一次(3/4/5 费各一次,非随机事件;判据单一源 = kernel 值回调 `cw_faction_callbacks.py` 银狼星级回调,每费用档簿记 = ScreenChanges.planner_tiers_fired 侧栏)→ 机制见 [equipment_mechanics.md §7](../../../../../game/currency_war/research/equipment_mechanics.md)。

## 2. 画面形态声明

**单选族例外**(有选择面但零逻辑态账——逻辑态 = 动作执行后不经观察、按游戏规则推算并直写状态容器(GameState)的预期状态,例:买牌后金币 −40、备战席 +1;下一帧观察与推算不符时以实际观察为准,下同;本屏选择不产生逻辑态账,判据 = [README.md](README.md) §3)。两 node 直继承 `SrOperation`(观察 node + 决策动作 node 两个运行节点,合同 = [op-layer.md](op-layer.md) §1.1);**分发即门**(无 op 内入口守卫):观察 node = 左右两卡 OCR 桶一次读 → `report_screen_planner_obs` 落状态容器(状态容器 = GameState,游戏状态对象,下同)`planner_opts` 槽(恒两卡,空桶照写;无对局上下文(match/gs 缺席)的兜底路径跳过)→ obs 挂实例属性;决策动作 node = 零参决策 `match.strategy.decide_planner()`(候选自状态容器槽;唯一入口 = 策略对象,handler 禁 kernel 直调;委托 `kernel/cw_events.py::decide_planner` 升费卡打分含银狼线/在场判定,target_comp 决定银狼线加成,规格 = [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md) §1 E16;E 系编号 = 事件面编号,目录见该篇。「何时升费非最优」由策略模块表达,handler 不写死优先级)→ 点卡+确认链经 `CwActionPickPlannerOp` 派发(机械链+即时自上报在动作 op 内,选卡动作统一迁移批)→ **点击发出后即 `round_success` 结束本次访问、返回主循环**(即时上报形态:确认点击后动作 op 一口写完整结果,无落地复查、无证据标志;确认未生效由外循环重识别重派;`node_max_retry_times=5` 在用值仅框架异常路径消费)。无 chosen_* 写端。

## 3. 观察面

观察 node = 左右两卡 OCR 桶一次读(入口帧一次读,决策轮复用实例载体;恒两元素 0=左卡/1=右卡)。卡面读取 = 单次全图 OCR,文本归属 = **中心点落入建档两卡 rect**(`骇入选项-左卡/右卡`,坐标单一真相源回 yml;判定语义先例 = `_anchor_hit_full_ocr` 中心点同式;卡位 area 缺失 = observe round_fail 返回主循环重新识别画面,禁兜底 rect;捕获集变化申报 = 旧 y 带 [300,420] → 卡全域 rect,卡内文本全属该卡语义,classify 关键词匹配面不变)join 为 `PlannerOption(idx, text)`。观察 payload = `CwScreenPlannerObs`(`on_screen`/`options`/`screen`,位于 `kernel/cw_screen_report/planner.py`);report = `report_screen_planner_obs` 候选写状态容器 `planner_opts` 槽(恒写,空桶照写)。sim 分支:观察走金路径生成器 `sim/cw_sim_obs_gen.py::gen_planner` 回读 `planner_opts` 槽;候选由 sim 后端呈现本屏模态时合成写入(`sim/cw_sim_backend.py::SimBackend._present_planner_options`,与模态呈现成对——同族 = 巨星):现费用档 < 5 = 升费卡(含「提升费用」+ 目标档 = 现档 + 1)+ 非升费卡;档 ≥ 5 = 两卡皆非升费(费用封顶)。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回主循环 `cw_loop.py::CwLoop.loop` 重新识别画面并重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| `CwActionPickPlannerOp`(`CwActionPickPlannerParam`) | 画面 op 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一),两参构造 `(ctx, param)`,不构造执行环境;入口先查对局状态——没有对局上下文、候选名单未就绪 = 首轮返回带原因的失败,`slot` 越界 = 构造 op 时抛 `ValueError`,都零点击零回执;点卡坐标 = 动作 op 自己调 `planner_card_point(ctx, slot)` 按画面档「骇入选项-左卡/右卡」推导(画面 op 不算点);确认钮 = 画面档「按钮-骇入确认」中心,不截图不找钮 | 即时单相 `report_action_pick_planner_param`(动作 op 确认点击后一口写,宿主 = `kernel/cw_action_report/pick_planner.py`:条件效果分支 rider 先行 → 装备效果分支入栏+获得后果链,同时清掉场上银狼LV.999 名下的左上角件 / 升费效果分支变换窗三态+`lv999_cost_tier` 档行 / unknown 保留证据 / unrouted 兜底零写;分支类型与归一名由上报函数按 `slot` 读状态容器 `planner_opts` 现判,参数只带 `slot`),随后自己写回执(`detail` = `slot=N name=…`) | 是(发出即终结):点卡+确认链发出并上报后 `round_success` 结束本次访问、返回主循环;动作 op 交回失败以 `round_fail` 结束本次访问;确认未生效由外循环重识别重派(见 §5) |

决策动作 node 选卡+确认链(点卡+确认+即时自上报+回执整体经动作 op `cw_pick_planner_action.py::CwActionPickPlannerOp`,派发 param 携真实选中 `slot`;取点与确认都在动作 op 里,画面 op 只做决策出口守卫):

```
options = 观察轮 obs 载体(恒两卡;候选空 = 守卫① 具名 round_fail 零盲发)
→ decide_planner()(零参;候选读状态容器 planner_opts 槽)
→ 守卫② 返回动作类型清单外/None = 具名 round_fail(含原值);
  守卫③ pick.slot 越界 = 守卫断言 AssertionError(禁钳位;守卫均在派发前)
→ 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一;两参构造;取点、确认、上报、回执都在动作 op 内):
  取点 = planner_card_point(slot)(obs/cw_planner_obs.py):卡 area(「骇入选项-左卡/右卡」)
  rect 相对几何推导 = 中心 x + 71% 高度(卡下半部选中),详情钮避让 clamp(底缘上移 11% 比例);
  area 缺失 = 断言,零点击(禁兜底坐标)
  mouse_move + click(press_time 0.15 常量,输入管线半死态短按下不采样的加固)
  → 1.2s 等选中动画
→ 确认:「按钮-骇入确认」中心固定坐标点一下(area_center,不截图不找钮;
  area 缺失 = 断言;机械部分完成即结束本次访问零判效——零判效 =
  执行侧不判定动作是否生效,落地事实归下一帧观察,下同)
→ 动作 op 确认点击后即时自上报完整结果(单相一口写)→ 写回执
→ 画面 op 读动作 op 的结果:成功 = round_success 结束本次访问、返回主循环;
  失败 = round_fail 结束本次访问
```

交互陷阱:点卡上半部 = 弹「属性详情」非选中(选中点击几何治理,见 §7);布局漂移下绝对 y 常数会落卡外 → 选中失败 → 确认无效,防线 = 相对几何(只更 yml rect,本方法零改)。

## 5. 终结与交回

| 条件 | 级别 | 交回落点 |
|---|---|---|
| 选卡确认链发出完成 | **画面终结** | round_success 返回主循环重新分发(点击发出后即结束本次访问;确认未生效 = overlay 残留由外循环重识别重派) |
| (决策无有效输出 / pick idx 越界,非动作;见 §8 守卫①②③) | 守卫 fail(op FAIL)/ 守卫断言 | 候选空、`decide_planner` 返回动作类型清单外的值/None = 具名 round_fail;idx 越界 = AssertionError(框架异常路径,保留证据截图 + `node_max_retry_times=5` 预算)——均零点击零派发返回主循环;连续 fail 由外循环重派上限兜底(规则单一源 = `skills/sr-od-dev-currency-war/references/flow/guards.md` §1) |

「确认离开 = 画面终结」= [README.md](README.md) §6。

## 6. 状态上报面

本屏无 chosen_hack 写端(该字段位申报不变,cw_game_state 字段注释)。**动作侧即时上报**:动作 op 确认点击后经 `report_action_pick_planner_param`(即时单相一口写,宿主 = `kernel/cw_action_report/pick_planner.py`)按效果分支写——条件效果分支 rider 先行;装备效果分支 `equips` 入栏+获得后果链,同时清掉场上银狼LV.999 名下的左上角件 / 升费效果分支 `bench`/行域变换 + `lv999_cost_tier` 档行(cw_game_state 字段注释)/ unknown 零记账+保留证据(弱化词卡文落此)/ unrouted 兜底零写。候选观察:`report_screen_planner_obs` 候选写状态容器 `planner_opts` 槽(恒写,空桶照写)。字段语义 = cw_game_state planner_opts/lv999_cost_tier 字段注释。

## 7. 子态与 overlay

「属性详情」面板 = 点卡上半部误触发的伴随形态,**未建模独立处理**(点卡 = 机械单发;面板若真弹出,后果归下一帧重入:外循环按当前画面重分派——详情 overlay 族分支或本 op 重走链;族注 = [README.md](README.md) §5.5)。不检测这个面板、也不为它建画面档:选卡点固定落在卡下半部,正常操作点不出它;点出来了说明点错了位置,按误触发处理,不另立防线。

## 8. 守卫与防线

- 决策出口守卫(选卡族守卫序,合同 = [op-layer.md](op-layer.md) §1.1 出口③ / §1.3;三守卫均在派发前、零点击):① 候选空 = 具名 round_fail,不发出无依据的动作;② `decide_planner` 返回动作类型清单外的值/None = 具名 round_fail(消息含策略器原值 repr);③ `slot` 越界 = 守卫断言 AssertionError(禁钳位;这里拦的是策略产值,动作 op 构造时对对局状态名单再查一次,越界抛 `ValueError`)。
- 选中点 = area rect 相对几何(SELECT_Y_RATIO / DETAIL_MARGIN_RATIO 两比例,rect 单一源 = 建档;布局再漂移只更 yml)。
- press_time 加固(点卡与确认同参数;短按下不被采样的输入管线形态)。
- 详情面板检测分支已拆除(症状侧补丁已停用;根治理 = 选中点几何)。
- 无本屏专属停机钩子;守卫总册 = [../flow/guards.md](../flow/guards.md)。

## 9. 遥测与测试面

- journal op 名 =「策划事件」;op 内日志 tag = `[cw][planner]`(决策 reason/左右卡;守卫具名 fail 与断言文案同前缀)。
- 测试:`sr-od-test/test/sr_od/application/currency_war/operations/cw_screen/test_cw_screen_yinlang.py`(决策出口守卫:候选空 / 词表外 None 具名 fail 零派发、idx 越界断言、合法 pick 派发携分支类型与日志卡文案);sim 呈现侧候选合成 = `sr-od-test/test/sr_od/application/currency_war/sim/cw_sim_backend/test__present_planner_options.py`。代码注引的 planner 策略接入调用测试/基建测试(test_cw_planner_strategy_wiring / test_cw_infra_locks)未登记(开放设计注)。
- game 侧知识:事件机制 = [equipment_mechanics.md](../../../../../game/currency_war/research/equipment_mechanics.md) §7(银狼 2 星升费与策划事件);建档 = `assets/game_data/screen_info/cw_yinlang_star_up.yml`,字段语义 = cw_game_state 字段注释。

## 开放设计注

- chosen_hack 字段位仍无写端(单相上报写的是效果分支域,非选择存证;cw_game_state 字段注释申报不变)。
- 选中点击高度比例(71%)为单次交互实证的经验值,半区归属的充分统计待补。
- 观察捕获集变化(旧 y 带 → 卡全域 rect)的实机交叉核对待实机窗口。
- 选卡坐标不进状态容器:银狼策划的候选卡位置在画面档里建了档(「骇入选项-左卡/右卡」),
  按动作 op 规范([op-layer.md](op-layer.md) §1.1「选择坐标观察上报」)建了档的不上报坐标——
  动作 op 按画面档加 `slot` 换算点击位置(`planner_card_point`),状态容器 `planner_opts`
  只存候选文案(observe 组装 PlannerOption(slot, text)),策略只出 `slot`。
