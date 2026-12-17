# 部署(deploy · 备战决策环动作)

> 部署不是独立画面 op:部署 = **备战决策环动作**——动作发出核(`strategies/impl/mandate_v1/mandate.py` M5 开局板/M1 同帧部署步,经统一部署链 `strategies/impl/mandate_v1/deploy_plan.py::battle_chain_deploy_params` 逐帧现算)发 `CwActionMoveUnitParam` 拖动序(板满换人帧同序携 `CwActionSellDeployedParam` 卖上阵;`strategies/impl/mandate_v1/entry.py` 溢出告警帧自救态 1 的 `_emit_deploy_moves_scoped` 同参发出)→ 决策动作 node 经备战访问执行面按注册表 `action_op_for` 分派 `CwActionMoveUnitOp` 执行拖拽 → 动作自上报 `kernel/cw_action_report/move_unit.py::report_action_move_unit_param` 写部署逻辑态 → 决策循环以逻辑态续算(无防御上限;不收敛 = 策略实现 bug)。
>
> 「前台无角色」场景 = 外循环确认分支(`operations/cw_loop.py` 前台无角色分支,派 `CwScreenNoFrontHint` 点掉提示弹窗,零恢复动作)+ 备战环自然重部署(重观察发现 bench 有人且板面有空位 → mandate 发部署序)。

## 1. 在用路径速查

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判。本篇无独立画面 op,对照表记部署动作在备战决策环内的真实落点):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无画面 op——部署 = 备战决策环动作 `CwActionMoveUnitOp`(`CwActionMoveUnitParam`,注册表登记行;备战访问执行面经注册表 `action_op_for` 分派) | 动作发出核 = `strategies/impl/mandate_v1/mandate.py` M5 开局板/M1 同帧部署步,经统一部署链 `deploy_plan.battle_chain_deploy_params` 逐帧现算(板满换人帧同序携 `CwActionSellDeployedParam`;告警帧自救 = `entry.py::_emit_deploy_moves_scoped` 同参发出) | 自上报 `report_action_move_unit_param`(`kernel/cw_action_report/move_unit.py`;bench/deployed 两域按推演矩阵写逻辑态) | 否(非终结,`terminal=False`):部署动作在备战决策环内消化,机械执行零判效,落地归下一帧观察对账、拖拽静默未生效由决策循环按新观察自然重派;本访问不因部署终结,结束本次访问由备战画面 op(`CwScreenPrep`)自身出口承载 |

部署拖点 = 动作 op 内经 `prep_actions.py::domain_slot_point` 按「域 + 槽位」从备战建档取角色卡裸中心(`货币战争-备战.备战栏-N`/`货币战争-备战.前排-N`/`货币战争-备战.后排-N`,后排区域前缀由 back_slot_count 布局档解析),再交 `prep_actions.drag_char_guarded` 拖拽(失焦守卫 + `drag_char` 中心拖;hold 缺省 = 框架缺省防惯性等待)。

| 环节 | 单一源 |
|---|---|
| 部署定型(选人/排路由) | `strategies/impl/mandate_v1/deploy_search.py`(`build_deploy_panel`/`search_deploy_target`) |
| 部署换人序/落位动作 | `strategies/impl/mandate_v1/deploy_diff.py::deploy_diff_target_actions`(产 `CwActionMoveUnitParam`;换星直卖步携 `CwActionSellDeployedParam`) |
| 槽位计划/统一部署链 | `strategies/impl/mandate_v1/deploy_plan.py`(`deploy_row_pref`/`deploy_slot_plans` 排路由与槽位;`battle_chain_deploy_params` = 定型 → 换人序 → `deploy_front_filler.py::front_filler_moves` 前排补位) |
| deploy 域判定纯逻辑 | `kernel/cw_deploy_logic.py`(`board_unique_key`/`engines_count` 族/`deployed_bond_counts`/`board_target_line_weight`/fresh 账本族;部署域判定单一源并入本模块) |
| 动作类型清单 | `kernel/cw_vocab.py::CwActionMoveUnitParam`(三域 1 基物理槽位:前排 1-4/后排 1-后排格数/备战栏 1-9) |
| 拖拽执行 | `operations/cw_op/cw_move_unit_action.py::CwActionMoveUnitOp`(拖拽 = `prep_actions.py::drag_char_guarded`:失焦守卫 + `drag_char` 中心拖,hold 缺省 = 框架缺省防惯性等待) |
| 部署逻辑态 | `kernel/cw_action_report/move_unit.py::report_action_move_unit_param`(四元组载荷按推演矩阵写 bench/deployed 两域;目标槽空 = 放置、有角色 = 交换) |
| 落地对账 | 备战环下一帧入口观察(以实际观察为准;星级抖动门/两态仲裁驻 `kernel/cw_reconcile.py`) |
| 后排布局选档 | `obs/cw_back_layout.py::resolve_back_slots`(单一入口:公式「6 + (上限 − 等级)+ 召唤物占格」与像素实测双通道对账,未知态写类冻结;由备战识别入口在认完前排之后调、一帧一次(角色信号要从认前排的结果算;画面信号 `cv_plus_one` 由它自己看画面)。`select_back_layout` 是只要格数和前缀的透传包装,主仓库里没有调用方) |
| deployed 计数双源仲裁 | `obs/cw_observation.py::arbitrate_deployed_count`(取低值 fail-closed;cap 已知且 X > cap 的超限态不取低值、直接采 X——X 是团队规模占用数,CV 只数单位看不见规模;cap 未知退回取低值;内核 `obs/cw_arbitration.py::combine_deployed_count`) |
| 换人卖出分支(部署期换人时的卖上阵) | 动作发出面 = `strategies/impl/mandate_v1/deploy_diff.py` 换人序的换星直卖步(场上低星且 bench 有该名高星副本时直卖,reason='deploy_star_swap');卖出动作 = `CwActionSellDeployedParam`(`cw_sell_deployed_action.py`) |

## 2. 建档与坐标

部署在备战画面上以拖拽执行(非独立建档画面):槽位坐标全部来自备战建档(`assets/game_data/screen_info/currency_war_battle_prep.yml`:备战栏-1..9 / 前排-1..4 / 后排-N / 区域-出售区),在用消费方 = `CwActionMoveUnitOp`(拖点)与 `prep_actions.py::sell_point`(卖出落点)。
