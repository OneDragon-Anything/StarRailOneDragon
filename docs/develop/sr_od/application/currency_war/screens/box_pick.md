# 武装箱四选一选卡(box_pick · 货币战争-备战-武装箱选择)

> 代码 = `operations/cw_screen/cw_screen_box_pick.py::CwScreenBoxPick`(两 node 直继承 `SrOperation`)。职责:备战环 `OpenBox` 终结化开箱后弹出的武装箱四选一选卡画面——OCR 卡名 → `decide_box_card` 选卡 → 点卡选中即确认(单步,无独立确认钮);**选卡即终结,返回主循环**(选卡落地由下一帧观察覆盖)。路径根 = `src/sr_od/application/currency_war/`。建档 = `assets/game_data/screen_info/currency_war_battle_prep_supply_box.yml`。

## 1. 分发判定

- 阶段一身份分发(分支号制已停用):id_mark「货币战争-备战-武装箱选择.标识-请选择」。入口链 = 备战访问内 `OpenBox` 点开启(**终结化**——开箱即返回主循环)→ 外循环按本画面分发本 op(选卡画面盖备战,历史无身份行时误派备战 op ping-pong);单一源 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2。
- 与货币战争-武装箱弹窗(道具获得说明弹窗,`CwScreenArmoryBox` 只关弹窗)是兄弟画面不同职责:前者 = 展示弹窗关闭,本屏 = 选卡画面。

## 2. 画面形态声明

**单选族例外**(有选择面零逻辑态账,判据 = [README.md](README.md) §3;选卡即终结,单步无确认)。两 node 直继承 `SrOperation`(合同 = [op-layer.md](op-layer.md) §1.1):观察 node = 闸(入口识别标志复验,分发即门 op 内机械复验防误派;画面档缺卡名行或装备卡区 = 配置问题;OCR 卡名空 = 变体字型/动画帧;名单里有认不出的格)→ 任一命中 = round_fail 返回主循环重派(认不出的名单已带标记写进状态容器,交回重读;重观察语境禁猜,禁盲点首卡)→ 逐格归一 + 坐标解点 → `report_screen_box_pick_obs` 同门双写 `box_card_names` / `box_card_names_xy` 槽 → obs + 标准化读数挂实例属性。决策动作 node = 选卡决策(无 match 局外不设早退支,用户裁决 2026-09-22 全族删门)→ 选卡链经 `CwActionPickBoxCardOp` 派发(点卡选中即确认 + 动画等待 + 自上报住动作 op,契约 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §4;点击坐标 = 观察上报状态容器 `box_card_names_xy`(op-layer.md §1.1「选择坐标观察上报」,动作 op 按下标自取))→ round_success 结束本次访问(选卡落地由下一帧观察覆盖;op 内零重试轮,重试预算归外循环重分发;`node_max_retry_times=5` 在用值仅框架异常路径消费)。零参决策 `match.strategy.decide_box_card()`(候选自状态容器槽;局内 fail-closed:异常保留证据完整栈后显式上抛 / 返回越界索引同上抛——两者都禁无声回落内联打分,策略 bug 禁永久遮蔽;薄壳语义:locked_comp 两态识别标志 + 三本库存账 → 共享机器 `kernel/cw_equip_value.py::pick_equipment` 序数分档,key 直击 > 近兑现 > 材料 > 通用,base = 通用输出先验;规格 = [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md) §1 E18)。

## 3. 观察面

单次观察(观察 node):入口识别标志复验(分发即门,op 内机械复验防误派;「标识-请选择」miss = 非本画面 → 失败结束本次访问,返回主循环重新分发)→ 调底层函数 `operations/cw_screen/cw_screen_box_pick_observer.py::observe_box_pick_screen` 一次(MCP 的 `analyze_screen` 在武装箱选择画面上调的也是它,画面观察器 `BoxPickObserver`)。它做两步:

1. 认一遍 `obs/cw_box_pick_obs.py::read_box_pick_frame`:「区域-卡名行」建档 rect 约束 OCR(2-注册表最长名字数过滤),读到的每条文字按文字框中心归给最近的建档卡区「装备卡-1..4」(`place_by_area`),格号恒等于画面物理卡位,整格没读到字的卡位不再让后面的卡顶上来;一个卡区分到几条文字时逐条归一取第一条过得去的,拼起来才过得去的算拼出来的名字(`resolve_slot_texts`)。每格再过归一门(观察标准化门,规范 = op-layer.md §1.1):形变归一 `normalize_registry_equip_name` 精确命中装备注册表(`exact`)→ 不中再 LCS 相似(下限 `EQUIP_LCS_THRESHOLD` ∧ 最高/次高分差 ≥ `EQUIP_LCS_AMBIGUITY_MARGIN`,`approx`);两段皆不中 = 那一格认不出(`CANDIDATE_UNKNOWN`),不再连坐整份名单;重复名合法(四卡可能同名,同装备多张),不做同名冲突降级。画面档缺卡名行或装备卡区 = 配置问题,读数为空,名单没有格可写。
2. 上报:名单每帧都写——读得清的格写规范名、认不出的格(对不上名单,或整格没读到字按卡区对位)写标记;一张卡名都没读到时写四个标记(「全部认不出」)。名单里有认不出的格的那一帧点击坐标整份不给(认不出的格点击点待实机验证,坐标伴随域缺一格整份给空),动作 op 走「坐标未就绪」;名单干净时坐标 = 各卡横向(读到字的格 = 文字中心,没读到字的格 = 卡区中心)+ 卡身 y 常量 290(避「查看详情」按钮)。其余情况有对局上下文时调 `report_screen_box_pick_obs`。模拟后端那条路上后端自己上报,画面 op 不另报。

观察 payload = `CwScreenBoxPickObs`(`on_screen`/`card_names`/`points`/`screen`,住 `kernel/cw_screen_report/box_pick.py`;`card_names` 逐格给,认不出的格是标记)。传历史图(不是刚从游戏窗口截的)或没有对局上下文时只出读数,不写状态。给 agent 看的结果(`box_pick_extras_of`)从同一份读数拼出,键集 = `BOX_PICK_EXTRAS_DOC`(`cards` 恒四项,`name` 是名单规范名——对得上名单的格(含近似纠回)给规范名,认不出的格给画面上的原样名,认不出的格号看回执 `unknown_slots.options`;整格没读到字的格 `name` 为 null;名单里有认不出的格的那一帧整份不带 cx/cy)。

名单里有认不出的格时,bot 侧画面 op 以 round_fail 结束这次访问、交外循环重读(名单已带标记写进状态容器,闸挡的是策略器);agent 一侧名单照写,按回执 `unknown_slots.options` 重读,或确认后带 `force_unknown` 强制(守卫与坐标取法的规范 = skill `sr-od-dev-currency-war` 的 `references/flow/guards.md` §7)。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| `CwActionPickBoxCardOp`(`CwActionPickBoxCardParam`,点卡即选注册行) | 画面 op 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一),两参构造 `(ctx, param)`,不构造执行环境;入口先查对局状态——没有对局上下文、候选名单未就绪、坐标域为 `None` = 首轮返回带原因的失败,`slot` 越界 = 构造 op 时抛 `ValueError`(坐标元素非法仍是守卫断言),都零点击零回执;目标格认不出(名单里是标记 `unknown`)时手动局构造 op 抛 `ValueError`(带 `force_unknown=True` 放行),名单全部认不出时坐标域为空、按「坐标未就绪」失败,带强制参数也不点;点击坐标 = 状态容器坐标伴随域 `box_card_names_xy[slot - 1]`(观察期按文字中心/卡区中心 + 卡身 y 常量 290 解出上报) | 自上报 `report_action_pick_box_card_param`(选卡即离席清槽:消费 box_card 登记槽 logic 清被点开槽;溢出告警在场实机口径不写让实读承接;选了什么本来就不记账,没有末道守卫),随后自己写回执(`detail` = `slot=N name=…`,认不出的格 `name=unknown`);强制放行时状态文案以「强制执行(目标是未知格);」开头 | **是(选卡即终结)**:点卡选中即确认(单步,无确认钮),动作 op 动画等待后旁路回传;画面 op 派发后 `round_success`(wait=`_OVERLAY_ANIM_WAIT_S`)即结束本次访问(动作 op 类属性 `terminal=False` 为执行模型标记,结束本次访问语义住画面 op) |

```
names = 观察轮 obs 载体(逐格名单,认不出的格是标记 unknown)
  → 空 = round_fail(OCR 未读卡名(变体字型/动画帧)= 未发出通道返回主循环
    重派,重观察语境禁猜;禁「盲点首卡」兜底——选错不可逆;闸在观察 node)
  → 名单里有认不出的格 = round_fail(名单已带标记写进状态容器,交回主循环重读;
    闸挡的是策略器,agent 一侧照读回执)
idx = _decide_card_index(决策动作 node):
  局内 = decide_box_card()(零参;候选读状态容器 box_card_names 槽;
    fail-closed:异常保留证据完整栈后显式上抛 / 返回越界索引
    同上抛——两者都禁无声回落内联打分,策略 bug 禁永久遮蔽)
  (无 match 局外不设早退支——单跑缺上下文沿正常链路失败即预期;
    用户裁决 2026-09-22 全族删门)
坐标 = 状态容器 box_card_names_xy[slot - 1](动作 op 内取;观察期按
  选中卡横向 + 卡身 y 常量 290 解出上报,点卡名带下方一点,
  避「查看详情」按钮;名单里有认不出的格的那一帧坐标域整份为空,
  按「坐标未就绪」失败零点击,强制参数也不放开坐标)→
→ 派发 CwActionPickBoxCardOp(两参构造;动作 op 内:safe_click 点卡
  → 点卡选中即确认[单步]→ 固定动画等待
  [_OVERLAY_ANIM_WAIT_S = prep_actions overlay 动画等待常量]
  → 自上报 report_action_pick_box_card_param → 写回执;交回失败时
  本次访问以 round_fail 结束)
→ round_success(选卡即终结,返回主循环)
```

选卡+确认+自上报经动作工厂(`CwActionPickBoxCardOp`)派发;武装箱选卡不属备战动作类型清单(与备战 `OpenBox` 开箱动作分属两域)。

## 5. 终结与交回

| 条件 | 级别 | 交回落点 |
|---|---|---|
| 点卡成功 | **选卡即终结** | round_success 返回主循环(选卡落地由下一帧观察覆盖;与 `OpenBox` 终结化结束本次访问等待同源) |
| 入口识别标志 miss / OCR 未读卡名 | op FAIL | 返回主循环按当前画面重分发(重派重观察) |
| 名单里有认不出的格(标准化门) | 显式失败 | 名单已写进状态容器(认不出的格写标记),round_fail 交回主循环重读;闸挡的是策略器,agent 一侧照读回执 |
| 画面档缺卡名行或装备卡区 | 显式失败 | 名单没有格可写(配置问题),round_fail 交回主循环;补档即修 |
| 决策契约违约 | 异常上抛 | fail-closed(保留证据后上抛,禁回落) |

「确认离开 = 画面终结」= [README.md](README.md) §6(本屏确认 = 点卡本身);`node_max_retry_times=5` 在用值仅框架异常路径消费。

## 6. 状态上报面

本屏无 chosen_\* 写端、无到账登记(装备到账归下一帧 owned 观察覆盖;OpenBox 箱体离席归 `pick_box_card` 上报清槽——开件拍零写、弹窗期箱仍占席,选卡拍消费登记槽 logic 清,契约 = 开发 skill `references/game-state.md` §3.1)。候选观察:底层函数 `observe_box_pick_screen` 调 `report_screen_box_pick_obs`,逐格名单写状态容器 `box_card_names` 槽(认不出的格写标记)+ 点击点写 `box_card_names_xy`(名单里有认不出的格的那一帧写 `None`,把上一帧的旧坐标清掉)。字段语义 = cw_game_state box_card_names(_xy) 字段注释(选择坐标观察上报 = op-layer.md §1.1)。

## 7. 子态与 overlay

本屏无子态。同一武装箱域的两画面分工:说明弹窗(关闭动作,非本 op)/ 选卡画面(本 op);建档中「装备卡-1..4」area = 逐格对位与没读到字的卡位点击点横向的依据(格号恒等于画面物理卡位),在用点击坐标 = 状态容器 `box_card_names_xy`(观察期自文字中心/卡区中心 + 卡身 y 常量解出上报;「区域-卡名行」rect 为读数单一源)。

## 8. 守卫与防线

- 决策 fail-closed 契约:策略异常/越界索引 = 保留证据后上抛,禁无声回落内联打分(策略 bug 禁遮蔽;行为测试已登记)。
- OCR 未读卡名 = 未发出通道 失败结束本次访问,返回主循环重派(选错不可逆,禁盲点兜底)。
- 观察标准化门:卡名经装备注册表两段转换逐格归一,对不上的格写认不出标记、其它格照写(一格失败不再连坐整份名单;重复名合法,不做同名冲突降级);画面 op 的闸 = 名单里有认不出的格 → round_fail 交回重读。
- 目标格认不出的默认拒绝:手动局构造 op 时拒绝,带 `force_unknown=True` 放行;自动局不设闸(守卫与强制语义 = skill `sr-od-dev-currency-war` 的 `references/flow/action-op.md` §1,坐标取法 = `references/flow/guards.md` §7)。
- 坐标防线:名单里有认不出的格的那一帧坐标伴随域整份写空(认不出的格按卡区中心横推的点击点待实机验证),动作 op 按「坐标未就绪」失败零点击,强制参数只放开「目标是认不出的卡」、不放开坐标。
- 点击 y 避让「查看详情」按钮带(几何防线,解点住观察侧)。
- 无本屏专属停机钩子;守卫总册 = [../flow/guards.md](../flow/guards.md)。

## 9. 遥测与测试面

- journal op 名 =「武装箱选择」(阶段一身份分发);op 内日志 tag = `[cw][boxpick]`(选中卡名/结束本次访问)。
- 测试(路径从 `sr-od-test/test/sr_od/` 起):`application/currency_war/obs/test_cw_box_pick_obs.py`(读法:归档帧逐格读、逐格三档、重复名不降级、按卡区对位与卡区中心兜底、拆条定名、全部认不出横向取卡区中心、缺档读数为空)、`application/currency_war/operations/cw_screen/test_cw_screen_box_pick_observer.py`(底层函数与观察器:只读一次、认不出的格写标记并整份收坐标、上一帧已知被当帧盖掉并留证、全部认不出、缺档不写并带原因、没有对局上下文和历史图不写)、`application/currency_war/operations/cw_op/test_cw_pick_box_card_action.py`(动作 op:字典构造点卡、坐标域缺席失败;目标格认不出:手动局构造拒绝、强制放行、自动局照常、全部认不出零点击)、`application/currency_war/kernel/cw_action_report/test_zero_writes.py`(上报:选卡即离席清槽)。
- game 侧知识:画面与机制 = [screens/货币战争-备战-武装箱选择.md](../../../../../../skills/sr-od-currency-war/references/screens/货币战争-备战-武装箱选择.md);决策规格 = [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md) §1 E18。
