# 星徽秘典四选一(bookcard · 货币战争-星徽秘典弹窗)

> 代码 = `operations/cw_screen/cw_screen_bookcard.py::CwScreenBookcard`(两 node 直继承 `SrOperation`)。职责:星徽秘典四选一弹窗一次访问——OCR「XX星徽」卡名 → `decide_star_tome` 选卡 → 点卡即选(弹窗自关,无确认钮);选卡落地由落地复查承载并补写 chosen_tome + 到账登记。路径根 = `src/sr_od/application/currency_war/`。建档 = `assets/game_data/screen_info/currency_war_star_tome_popup.yml`。

## 1. 分发判定

- 阶段一身份分发(分支号制已停用):id_mark「货币战争-星徽秘典弹窗.标识-星徽秘典」(lcs 0.9);命中即接管,不放行备战分支。单一源 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2。

## 2. 画面形态声明

**单选族例外**(有选择面零逻辑态账,判据 = [README.md](README.md) §3)。两 node 直继承 `SrOperation`(合同 = [op-layer.md](op-layer.md) §1.1):观察 node = 入口门(「标识-星徽秘典」,miss = round_fail 返回主循环重新判定)→ 逐格名单一次读(「星徽卡-N」区没建档 = 配置问题;名单里有认不出的格——一张都没读到时全部认不出,也成立 = round_fail 交回主循环重读,认不出的名单已带标记写进状态容器)→ `report_screen_bookcard_obs` 落状态容器(GameState) `star_tome_opts` / `star_tome_opts_xy`(同门双写)→ obs 挂实例属性。决策动作 node = 顶部落地复查(选卡 pending = 上轮已发选卡的星徽名;弹窗不在 = 选卡落地 → 此刻才写 chosen_tome + 到账登记 + success;弹窗在 = 点击未落地 → 重走重选,不留假记录)→ 零参决策 `match.strategy.decide_star_tome()`(候选自状态容器槽;打分:target 阵营命中 / board 已有阵营 / 配方框架阵营命中,权重 = `strategies/impl/pick_bias.py::PICK_BIAS` tome_* 常量,规格 = [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md) §1 E17)。决策出口守卫:决策无有效输出(候选空/返回 None/动作类型清单外的值)= 具名 round_fail,不发出无依据的动作(op-layer §1.1 出口③,消息含原值);无 match 局外不设早退支(用户裁决 2026-09-22 全族删门);pick idx 越界 = 守卫断言 AssertionError(op-layer §1.3,禁钳位);各分支与守卫均在派发前、零点击;选卡派发 = 策略产实例直发(无重建无钳位,流程侧零值域改写)。选卡链经 `CwActionPickStarTomeOp` 派发(点卡即选机械链+自上报在动作 op 内;选卡坐标 = 动作 op 自状态容器 `star_tome_opts_xy` 按 idx 取)→ `round_wait` 循环推进(无防御上限;`node_max_retry_times=5` 在用值仅框架异常路径消费)。

## 3. 观察面

观察 node = 入口门(「标识-星徽秘典」)+ 逐格名单一次读(每访问恰一次,决策轮复用实例载体)。底层函数 `operations/cw_screen/cw_screen_bookcard_observer.py::observe_bookcard_screen`(MCP 的 `analyze_screen` 在星徽秘典弹窗上调的也是它,画面观察器 `BookcardObserver`)做两步:

1. 认一遍 `obs/cw_bookcard_obs.py::read_bookcard_frame`:全屏 OCR,取「XX星徽」后缀文本(长度 > 2)去后缀 → [(阵营名, x 中心)],按建档卡区「星徽卡-1..4」对位(`place_by_area`,每条文字归给中心离它最近的卡区),格号恒等于画面物理卡位,整格没读到字的卡位不再让后面的卡顶上来;一个卡区分到几条文字时逐条归一取第一条过得去的,拼起来才过得去的算拼出来的名字(`resolve_slot_texts`)。每格再过归一门(观察标准化门,规范 = op-layer.md §1.1):精确命中羁绊注册表 `trait_by_name`(`exact`)→ 不中再 LCS 相似(阈值常量住代码,`approx`);两段皆不中 = 那一格认不出(`CANDIDATE_UNKNOWN`),不再连坐整份名单;星徽四选一为选项互斥屏,多格归到同一个名字按同名冲突降级——靠相似命中的格降成认不出,降完仍有多格精确命中的(分不出谁读错)一起降(`demote_duplicate_slots`)。「星徽卡-N」区没建档 = 配置问题,读数为空,名单没有格可写。
2. 上报:名单每帧都写——读得清的格写规范名、认不出的格(对不上名单,或整格没读到字按卡区对位)写标记;一张卡名都没读到时写四个标记(「全部认不出」)。名单里有认不出的格的那一帧点击坐标整份不给(认不出的格点击点待实机验证,坐标伴随域缺一格整份给空),动作 op 走「坐标未就绪」;名单干净时坐标 = (各卡横向——读到字的格 = 文字中心、没读到字的格 = 卡区中心,本卡位「星徽卡-N」建档中心 y)。其余情况有对局上下文时调 `report_screen_bookcard_obs`。模拟后端那条路上后端自己上报,画面 op 不另报。

观察 payload = `CwScreenBookcardObs`(`on_screen`/`options`/`option_points`/`screen`,住 `kernel/cw_screen_report/bookcard.py`;`options` 逐格给,认不出的格是标记)。传历史图(不是刚从游戏窗口截的)或没有对局上下文时只出读数,不写状态。给 agent 看的结果(`bookcard_extras_of`)从同一份读数拼出,键集 = `BOOKCARD_EXTRAS_DOC`(`options` 恒四项,`text` 是名单规范名——对得上名单的格(含近似纠回)给规范名,认不出的格给画面上的原样名,认不出的格号看回执 `unknown_slots.options`;整格没读到字的格 `text` 为 null;名单里有认不出的格的那一帧整份不带 cx/cy)。

名单里有认不出的格时,bot 侧画面 op 以 round_fail 结束这次访问、交外循环重读(名单已带标记写进状态容器,闸挡的是策略器);agent 一侧名单照写,按回执 `unknown_slots.options` 重读,或确认后带 `force_unknown` 强制(守卫与坐标取法的规范 = skill `sr-od-dev-currency-war` 的 `references/flow/guards.md` §7)。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| `CwActionPickStarTomeOp`(`CwActionPickStarTomeParam`) | 画面 op 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一),两参构造 `(ctx, param)`,不构造执行环境;入口先查对局状态——没有对局上下文、候选名单未就绪、坐标域为 `None` = 首轮返回带原因的失败,`slot` 越界 = 构造 op 时抛 `ValueError`(坐标元素非法仍是守卫断言),都零点击零回执;目标格认不出(名单里是标记 `unknown`)时手动局构造 op 抛 `ValueError`(带 `force_unknown=True` 放行),名单全部认不出时坐标域为空、按「坐标未就绪」失败,带强制参数也不点;点击坐标 = 状态容器坐标伴随域 `star_tome_opts_xy[slot - 1]`([op-layer.md](op-layer.md) §1.1「选择坐标观察上报」) | 自上报 `report_action_pick_star_tome_param`(选卡即离席清槽:消费 star_tome 登记槽 logic 清被点开槽;溢出告警在场实机口径不写让实读承接;选了什么本来就不记账,没有末道守卫),随后自己写回执(`detail` = `slot=N name=…`,认不出的格 `name=unknown`);强制放行时状态文案以「强制执行(目标是未知格);」开头 | 否(非终结):发出后 `round_wait` 循环推进(动作 op 交回失败时本次访问以 `round_fail` 结束);落地由落地复查判——「货币战争-星徽秘典弹窗.标识-星徽秘典」不在 = `_settle_picked_tome`(ConfirmTome 到账登记 + `chosen_tome` 写)+ success 返回主循环(见 §5) |

决策动作 node 决策+机械部分完成即结束本次访问链(整体经动作工厂 `cw_pick_star_tome_action.py::CwActionPickStarTomeOp` 派发;机械链+自上报不写在动作 op 内,派发 param = 策略产实例直发):

```
cards = 观察轮实例载体(逐格名单,认不出的格是标记 unknown;闸已拦——名单里有
  认不出的格时观察 node 已 round_fail,进不了决策)
  → 零参决策 decide_star_tome()(候选读状态容器 star_tome_opts 槽)
  (无 match 局外不设早退支——单跑缺上下文沿正常链路失败即预期,
   用户裁决 2026-09-22 全族删门;cards 空 / 返回动作类型清单外的值 = 守卫 fail
   不发出无依据的动作;idx 越界 = 守卫断言)
坐标 = 状态容器 star_tome_opts_xy[slot - 1](动作 op 内取;名单缺席、坐标域为空 =
  首轮返回带原因的失败,slot 越界 = 构造 op 时抛 `ValueError`;op-layer §1.1「选择坐标观察上报」)
  → 置选卡 pending → 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一),
    交回失败时本次访问以 round_fail 结束
  (动作 op 内:自状态容器取点 safe_click(防吞点击)→ 1.0s
   → 自上报 report_action_pick_star_tome_param → 写回执)
  (机械部分完成即结束本次访问零判效;弹窗关没关由下一轮落地复查)
```

交互陷阱:点卡即选、弹窗自关(无确认步骤);决策无有效输出 = 守卫 失败结束本次访问,返回主循环重新访问重新识别画面,无 fallback 轮(哨兵通道已停用);选卡名恒 = 策略产值候选名;选卡坐标 = 动作 op 自状态容器 `star_tome_opts_xy` 按 `slot` 取(op-layer.md §1.1「选择坐标观察上报」)。与备战动作类型 `OpenTome`(开秘密典籍道具)分属两域——本屏是弹窗选卡画面,OpenTome 是备战开道具动作。

## 5. 终结与交回

| 条件 | 级别 | 交回落点 |
|---|---|---|
| 落地复查弹窗不在(选卡落地) | **画面终结** | `_settle_picked_tome`(到账登记 + chosen_tome 写)→ round_success(wait = `CW_OVERLAY_SETTLE_S`)返回主循环重新分发 |
| 落地复查弹窗在(点击未落地) | 节点循环重访 | 重走重选(`round_wait` 循环推进,不烧节点重试预算,无防御上限) |
| 无 match(局外) | 不设早退支(op-layer §1.1;用户裁决 2026-09-22 全族删门) | 未支持用法:单跑缺上下文沿正常链路自然失败,局内不达此态 |
| 决策无有效输出(候选空/返回动作类型清单外的值)/ pick idx 越界 | 守卫 fail(op FAIL) | round_fail(含原值)返回主循环 / 框架异常路径(round_retry + 保留证据截图,计 node_max_retry_times=5 预算)耗尽 fail;连续 fail 由外环重派网兜底(flow/README §4) |
| 入口识别标志 miss | op FAIL | 返回主循环重新分发 |
| 星徽卡-N 建档缺失(配置问题) | 观察失败(op FAIL) | 名单没有格可写,round_fail 交回主循环重新分发;补档即修 |
| 名单里有认不出的格(标准化门,一张都没读到时全部认不出也成立) | 显式失败 | 名单已写进状态容器(认不出的格写标记),round_fail 交回主循环重读;闸挡的是策略器,agent 一侧照读回执 |

「确认离开 = 画面终结」= [README.md](README.md) §6(本屏确认 = 点卡本身)。

## 6. 状态上报面

- 候选观察:底层函数 `observe_bookcard_screen` 调 `report_screen_bookcard_obs`,逐格名单写状态容器 `star_tome_opts` 槽(认不出的格写标记)+ 点击点写 `star_tome_opts_xy`(名单里有认不出的格的那一帧写 `None`,把上一帧的旧坐标清掉)。
- `chosen_tome` write_logic(落地复查点写;值 = 选中卡阵营名,标准化注册名)。
- 到账登记 `ConfirmTome`(`kernel/cw_exec_state.py::apply_confirm_effect` dict 分支,owned += 「X星徽」;OCR 卡名已去后缀作阵营名,登记时回拼全名,已是全名则原样)。
- 字段语义 = cw_game_state 对应字段注释(chosen_*/opts 域组);到账登记 = kernel `apply_confirm_effect`(ConfirmTome,owned +1)。

## 7. 子态与 overlay

本屏无子态。建档已登记「按钮-关闭」(×)area 为画面元素档,本 op 不消费(选卡即关,无独立关闭路径)。

## 8. 守卫与防线

- ①决策输入守卫:无 match 局外不设早退支(op-layer.md §1.1;用户裁决 2026-09-22 全族删门)——原「cards 空 / 无 match = idx 0 fallback」的无 match 半边停用申报;候选空 = 具名 round_fail,不发出无依据的动作(op-layer §1.1 出口③)——原句候选空半边停用申报。
- ②返回契约与值域守卫:None/动作类型清单外的值 = 具名 round_fail(消息含原值)、idx 越界 = 守卫断言 AssertionError(op-layer.md §1.3,禁钳位)——原「静默钳 0」停用申报。
- ③坐标域:选卡坐标 = 状态容器 `star_tome_opts_xy`(与候选名域 `star_tome_opts` 同序等长)——观察上报与名字域同门一并入状态容器(op-layer.md §1.1「选择坐标观察上报」,坐标单一真相源 = 观察上报),动作 op 按 `slot` 自状态容器取点,名单缺席、坐标域为 `None` = 首轮返回带原因的失败,槽位越界 = 构造 op 时抛 `ValueError`,坐标域越界或坐标元素非法 = 守卫断言,都零点击;禁 screen_info 现取(禁第二坐标源);坐标失读语义与名字域同格(已有正式值失读 = carried,从未读过 = None);确认钮等静态控件识别标志 = screen_info area 现取,不入坐标域。
- ④观察标准化门:阵营名经羁绊注册表两段转换逐格归一,对不上的格写认不出标记、其它格照写(一格失败不再连坐整份名单);互斥屏多格归到同一个名字按同名冲突降级(相似命中的降,都精确命中的一起降);画面 op 的闸 = 名单里有认不出的格 → round_fail 交回重读。
- 「星徽卡-N」area 缺失 = 配置问题:没有格可对位,round_fail 交回主循环(缺档每帧都在,重读也无用但归因清晰;补档即修)。
- 目标格认不出的默认拒绝:手动局构造 op 时拒绝,带 `force_unknown=True` 放行;自动局不设闸(守卫与强制语义 = skill `sr-od-dev-currency-war` 的 `references/flow/action-op.md` §1,坐标取法 = `references/flow/guards.md` §7)。
- 坐标防线:名单里有认不出的格的那一帧坐标伴随域整份写空(认不出的格按卡区中心横推的点击点待实机验证),动作 op 按「坐标未就绪」失败零点击,强制参数只放开「目标是认不出的卡」、不放开坐标。
- 落地判定点写(防未落地轮留下假记录——选卡其实没成功的假登记);选卡名恒 = 策略产值候选名(哨兵通道停用),`_settle_picked_tome` 保留空名守卫防假记录。
- 无本屏专属停机钩子;守卫总册 = [../flow/guards.md](../flow/guards.md)。

## 9. 遥测与测试面

- journal op 名 =「星徽秘典」;op 内日志 tag = `[cw-flow-bookcard]`(候选/选中/idx)。
- 测试(路径从 `sr-od-test/test/sr_od/` 起):`application/currency_war/obs/test_cw_bookcard_obs.py`(读法:归档帧逐格读、逐格三档、同名冲突降级两种情形、按卡区对位与卡区中心兜底、拆条定名、全部认不出横向取卡区中心、缺档读数为空)、`application/currency_war/operations/cw_screen/test_cw_screen_bookcard_observer.py`(底层函数与观察器:只读一次、认不出的格写标记并整份收坐标、上一帧已知被当帧盖掉并留证、全部认不出、缺档不写并带原因、没有对局上下文和历史图不写)、`application/currency_war/operations/cw_op/test_cw_pick_star_tome_action.py`(动作 op:字典构造点卡、坐标域缺席失败;目标格认不出:手动局构造拒绝、强制放行、自动局照常、全部认不出零点击)、`application/currency_war/kernel/cw_action_report/test_zero_writes.py`(上报:选卡即离席清槽)、`application/currency_war/sim/cw_sim_backend/test_advance.py`(sim 侧开件与选卡衔接)。
- game 侧知识:画面与机制(星徽 = 阵营徽记装备) = [screens/货币战争-星徽秘典弹窗.md](../../../../../../skills/sr-od-currency-war/references/screens/货币战争-星徽秘典弹窗.md)。
