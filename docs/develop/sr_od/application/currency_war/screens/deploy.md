# 部署(deploy · 已停用的画面 op;部署 = 备战决策环动作)

> **停用申报**:部署机画面 op `CwScreenDeploy`(原 `operations/cw_screen/cw_screen_deploy.py`,单 node 拖拽批处理)已停用删除——组合壳 RunDeploy 随动作类型清单统一而停用后,部署的生产路径 = **备战决策环动作**:动作发出核(`strategies/impl/mandate_v1/mandate.py` R2〔原子部署〕步的动作发出点)逐帧现算发 `CwActionDeployMoveParam` 原子序 → 决策动作 node 经备战访问执行面按注册表 `action_op_for` 分派 `CwActionDeployMoveOp` 执行拖拽(原执行器薄委托 `prep_actions.py::PrepActionExecutor._deploy_move` 已随死代码清偿移除) → 动作自上报 `kernel/cw_action_report/deploy_move.py::report_action_deploy_move_param` 计算部署逻辑态 → 决策循环以逻辑态续算(无防御上限;不收敛 = 策略实现 bug)。本篇不再描述画面 op,仅作路径指针与历史交互模型的单一索引。
>
> 「前台无角色」场景 = 确认步(`cw_loop.py::_frontless_confirm_step`,点掉提示弹窗,零恢复动作)+ 备战环自然重部署(重观察发现 bench 有人 → mandate 发部署序);原「前台无角色」恢复链(直调已停用的部署机画面 op 重拖)已停用。

## 1. 在用路径速查

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判。本篇无独立画面 op,对照表记部署动作在备战决策环内的真实落点):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无画面 op——部署 = 备战决策环动作 `CwActionDeployMoveOp`(`CwActionDeployMoveParam`,注册表已登记行;备战访问执行面经注册表 `action_op_for` 分派,原 `prep_actions.py::PrepActionExecutor._deploy_move` 薄委托已随死代码清偿移除) | 动作发出核 = `strategies/impl/mandate_v1/mandate.py` R2〔原子部署〕步的动作发出点逐帧发序 | 自上报 `report_action_deploy_move_param`(`kernel/cw_action_report/deploy_move.py`;bench→deployed 槽位平移) | 否(非终结,`terminal=False`):部署序在备战决策环内消化,机械执行零判效,落地归下一帧观察对账、拖拽静默未生效由决策循环按新观察自然重派;本访问不因部署终结,结束本次访问由备战画面 op(`CwScreenPrep`)自身出口承载 |

部署拖点坐标全部来自备战建档(`货币战争-备战.备战栏-N` → `货币战争-备战.前排-N`/`货币战争-备战.后排-N` 中心,`DragCwChar.drag_char` 中心拖 + hold0)。

| 环节 | 单一源 |
|---|---|
| 部署选人/排路由/槽位计划 | `strategies/impl/mandate_v1/deploy_plan.py`(`select_deployments_reasoned`/`deploy_row_pref`/`deploy_slot_plans`/`deploy_plan_moves`) |
| 围栏常量与共用判定谓词 | `kernel/cw_deploy_logic.py`(`recipe_floor_holds`/`select_swap_plan`/`residual_fill_plan`) |
| 动作类型清单 | `kernel/cw_vocab.py::CwActionDeployMoveParam`(槽位表下标 0 基) |
| 拖拽执行 | `operations/cw_op/cw_deploy_move_action.py::CwActionDeployMoveOp`(原语 = `operations/dev/drag_cw_char.py::DragCwChar.drag_char`,中心拖 + hold0) |
| 部署逻辑态 | `kernel/cw_action_report/deploy_move.py::report_action_deploy_move_param`(bench→deployed 槽位平移) |
| 落地对账 | 备战环下一帧入口观察(以实际观察为准;星级抖动门/两态仲裁驻 `kernel/cw_reconcile.py`) |
| 后排布局选档 | `obs/cw_back_layout.py::resolve_back_slots`(单一入口:公式「6 + (上限 − 等级)+ 召唤物占格」与像素实测双通道对账,未知态写类冻结;由备战识别入口在认完前排之后调、一帧一次(角色信号要从认前排的结果算;画面信号 `cv_plus_one` 由它自己看画面)。`select_back_layout` 是只要格数和前缀的透传包装,主仓库里没有调用方) |
| deployed 计数双源仲裁 | `obs/cw_observation.py::arbitrate_deployed_count`(取低值 fail-closed;cap 已知且 X > cap 的超限态不取低值、直接采 X——X 是团队规模占用数,CV 只数单位看不见规模;cap 未知退回取低值;内核 `obs/cw_arbitration.py::combine_deployed_count`) |
| 换人卖出分支(部署期换人时的卖上阵) | 动作发出面 mandate + `kernel/cw_deploy_logic.py::swap_sell_exclusion_reason`(判定单一源;转型域 = `swap_bond_gate_domain` 判别子分派的双门资格面);卖出动作 = `CwActionSellDeployedParam`(`cw_sell_deployed_action.py`) |

## 2. 历史交互模型索引(供考古)

拖拽机制验证(中心拖 + hold0)、遮蔽哨在动作发出前拦截、排位纠错、off-target 卖出腾位、deployed 双源仲裁保留证据、残余补部署支配语义——判定单一源已全部并入 `kernel/cw_deploy_logic.py`(函数级对应关系见其模块头与各函数 docstring);执行编排与状态机的历史形态 = 本文件 git 历史(`operations/cw_screen/cw_screen_deploy.py`)。

## 3. 建档与坐标

部署在备战画面上以拖拽执行(非独立建档画面):槽位坐标全部来自备战建档(`assets/game_data/screen_info/currency_war_battle_prep.yml`:备战栏-1..9 / 前排-1..4 / 后排-N / 区域-出售区),在用消费方 = `CwActionDeployMoveOp`(拖点)与 `prep_actions.py::sell_point`(卖出落点)。
