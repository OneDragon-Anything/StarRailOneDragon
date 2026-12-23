# 等待 1-1 备战(wait_one_one · 开局补给动画等待)

> 代码 = `operations/cw_screen/cw_screen_wait_one_one.py::CwScreenWaitOneOne`(两 node 形态,继承 `CwOperation`)。职责:投资环境确认后进 1-1 的开局补给动画等待——动画长且无结束标志,轮询到框架认出备战画面为止;固定上界仅作超时兜底。路径根 = `src/sr_od/application/currency_war/`。

## 1. 分发判定

非独立分支:外循环投资环境分支 **链序第二段**(`CwScreenInvestEnv` → 本 op,用户裁定的特殊等待;两 op 两对 journal 行,首段轮次结果只记日志不分流,返回尾段结果——链序代码位置 = `cw_loop.py::CwLoop.loop` 投资环境分支段)。就绪判据 = 框架认出备战画面,清单 = 备战家族四个画面(`kernel/cw_obs_core.py::PREP_FAMILY_SCREENS`:备战 / 免战 / 选择主角 / 茶歇预告)加「货币战争-备战-奇遇介绍」——压在备战上的「奇遇介绍」浮层,进 1-1 备战时自动弹出、点空白才关,它出现同样说明开局动画已结束,所以算就绪(该画面档的识别标志含备战底屏的「备战阶段」,只在压在备战上时被认出);判定走 `operations/cw_operation_base.py::CwOperation.current_prep_screen`。这个判据只回答「就绪没有」,**不据它做画面分发**(分发仍归外循环全分支;浮层的关闭归备战 op 的入口清场)。

## 2. 画面形态声明

**空决策纯等待形态**(不问策略器,无推进动作)。两 node 形态(观察 node + 决策动作 node 两个运行节点,合同 = [op-layer.md](op-layer.md) §1.1;本屏 = 其已登记就绪等待变体,观察 node 轮询为已登记形态非偏离):观察 node = 轮询主体——认出备战画面 → obs 装载 + 占位 report → success 进决策动作 node;超时 → 存图保留证据 + round_fail 返回主循环;未就绪未超时 → `round_wait(ONE_ONE_POLL_INTERVAL_S)` 轮询(wait 语义不耗框架 retry 预算,轮询由固定超时兜底)。决策动作 node = 零动作 success 结束本次访问(纯等待型无推进动作)。`_monotonic` = 可测时钟模块级单点(测试换假时钟验超时)。

## 3. 观察面

轮询画面判定(观察 node 两早退:认出备战画面 / 超时);超时基 = `_first_seen_ts`(首见非就绪帧时钟起点)。obs = `CwScreenWaitOneOneObs`(`on_screen`/`screen`,位于 `kernel/cw_screen_report/wait_one_one.py`;认出轮装载,轮询轮与超时轮不装载——画面判定外零读屏);report = `report_screen_wait_one_one_obs` 占位调用(本屏在用代码零字段写操作点,接口为统一形态占位;match/gs 缺席跳过)。零字段写操作端。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回主循环 `cw_loop.py::CwLoop.loop` 重新识别画面并重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无动作 op——纯等待零推进(无任何点击;就绪轮询由画面 op 内置完成) | 画面 op 内置动作(内置动作 = 画面 op 内部代码直接执行的固定动作,不经动作注册表派发;观察 node `observe` 轮询 `round_wait`;决策动作 node `act` 零动作 success 结束本次访问) | `report_screen_wait_one_one_obs` 占位调用(认出轮;在用代码零字段写操作点,统一形态占位) | 是(认出备战画面 → act round_success 结束本次访问;超时 ≥ `ONE_ONE_MAX_WAIT_S` → 存图保留证据 + round_fail 返回主循环) |

零动作(纯等待;轮询间隔 = `ONE_ONE_POLL_INTERVAL_S`,上界 = `ONE_ONE_MAX_WAIT_S`,常量单一源 = `operations/cw_screen/cw_flow_const.py`)。

## 5. 终结与交回

- 认出备战画面 → `round_success('1-1 备战就绪')` 结束本次访问(外循环下轮全分支重判进备战分支)。
- 超时 ≥ `ONE_ONE_MAX_WAIT_S` → 存图(`wait_one_one_timeout`)保留证据 + `round_fail` 交循环(一直认不出备战画面 = 异常,不静默续等)。

## 6. 状态上报面

零写端。

## 7. 子态与 overlay

无子态。开局补给动画无结束标志 = 本 op 存在的原因(用户口述:1-1 是唯一不自动开商店、动画最长的开局节点)。

## 8. 守卫与防线

固定超时兜底 = 唯一防线(上界常量待实机校准只改常量);轮询不吃框架 retry 预算。

## 9. 遥测与测试面

- journal op 名 = 「等待1-1」;日志前缀 `[cw-flow-wait11]`。
- 测试:就绪判据(存档帧:干净的 1-1 到达帧、压着「奇遇介绍」浮层的帧)= `sr-od-test/test/sr_od/application/currency_war/operations/cw_screen/test_cw_screen_wait_one_one.py`;超时路径经主循环投资环境链的测试覆盖(`sr-od-test/test/sr_od/application/currency_war/operations/test_cw_loop.py`,假时钟)。
- game 侧知识:1-1 是唯一不自动开商店、动画最长的开局节点(用户口述);开局补给动画时长与就绪标志见玩家画面文档 [货币战争-投资环境.md](../../../../../../skills/sr-od-currency-war/references/screens/货币战争-投资环境.md)。
