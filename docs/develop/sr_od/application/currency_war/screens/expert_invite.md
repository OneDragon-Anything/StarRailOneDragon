# 专家邀请函(expert_invite · 货币战争-备战-专家邀请函)

> 代码 = `operations/cw_screen/cw_screen_expert_invite.py::CwScreenExpertInvite`(两 node 直继承 `SrOperation`)。职责:书册卡开卡后弹出的专家邀请函选卡——按上阵阵容的羁绊计数(状态容器按上阵行读时现算)→ 默认策略选卡(羁绊同线优先,兜底现金为王)→ 点卡 → 弹窗关 = 选卡落地(落地复查收案)。路径根 = `src/sr_od/application/currency_war/`。建档 = `assets/game_data/screen_info/currency_war_expert_invitation.yml`。

## 1. 分发判定

- 阶段一身份分发(分支号制已停用):id_mark「货币战争-备战-专家邀请函.标识-专家邀请函」;命中即接管。单一源 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2。
- 处理链分工:开卡半 = 备战动作类型 `OpenBookcard`(`kernel/cw_vocab.py::CwActionOpenBookcardParam` 已登记;执行器 = `cw_open_bookcard_action.py::CwActionOpenBookcardOp`,终结动作 `terminal=True`;动作发出点 = 策略器 entry ① prep 实体面卡片分支 `strategies/impl/mandate_v1/entry.py`,开卡时机归策略实现管,备战观察不再入口代清;开卡即结束本次访问)→ 弹窗由阶段一身份分发本 op——**本 op 只适用于弹窗已开后的选卡**,入口态单一 = 弹窗已开。

## 2. 画面形态声明

**单选族例外**(有选择面零逻辑态账,判据 = [README.md](README.md) §3)。两 node 直继承 `SrOperation`(合同 = [op-layer.md](op-layer.md) §1.1):观察 node = 弹窗在场门(「标识-专家邀请函」,miss = round_fail 返回主循环重识别自愈)→ 弹窗载体一次读(卡羁绊 + 选卡坐标解算;羁绊计数取自状态容器,不读画面)→ `report_screen_expert_invite_obs` 落状态容器(GameState) `expert_invite` 槽 → obs 挂实例属性。决策动作 node = 顶部落地复查(选卡 pending = 上轮已发的 `(idx, card_bonds)` 快照;弹窗不在 = 选卡落地 → 补写 chosen_expert + 现金分支到账登记 + success;弹窗在 = 未落地 → 重走)→ 零参决策 `match.strategy.decide_expert_invite()`(候选自状态容器槽;判据单一源 = kernel `cw_events.py::choose_expert_index`,羁绊同线优先兜底现金为王,判据见 §4)。屏内无兜底:决策返回 None/动作类型清单外的值 = 具名 round_fail,不发出无依据的动作,交外循环(op-layer.md §1.1 出口③,消息含原值);idx 域外(动作类型值域 0..3 ∨ -1)= 守卫断言 AssertionError(op-layer.md §1.3,禁静默并入现金分支);策略异常自然传播(含离屏失约 ValueError);两守卫均在派发前、零点击;选卡派发 = 策略产 `CwActionPickExpertInviteParam` 直发,流程侧零值域改写;无 match 局外不设早退支(用户裁决 2026-09-22 全族删门)。选卡链经 `CwActionPickExpertInviteOp` 派发(直发策略产实例;点卡即选机械链+自上报在动作 op 内,选卡动作统一迭代)→ `round_wait` 循环推进(无防御上限;`node_max_retry_times=6` 在用值仅框架异常路径消费)。

## 3. 观察面

观察 node = 弹窗在场门(「标识-专家邀请函」;miss = round_fail 返回主循环重识别自愈)+ 弹窗载体一次读(每访问恰一次,决策轮复用实例载体):

- **给 agent 看的结果**：这个画面的识别范围只有选项。返回两项：四张卡的羁绊名和点击坐标（`cards`）、「现金为王」的点击坐标（`cash_point`）。上阵羁绊计数不是这个画面读的，只随上报载荷带给一条龙（选卡判据用），不返回给 agent（登记在货币战争开发 skill `flow/screen-op.md` §2「只给一条龙的读数类」）。
- 上阵羁绊计数 board:取自状态容器(`GameState.board`,按上阵行读时现算),不读画面上的羁绊面板;没有对局对象 = 空 dict 走现金为王兜底;
- 卡羁绊解析 `_resolve_card_bonds`(逐卡 area 约束 OCR):文本精确命中羁绊注册表键(`CurrencyWarService.trait_by_name`,源 `cw_trait/traits.json`)→ 文本含键(OCR 噪声容错)→ 文本 = 运行时 `CurrencyWarService.get_char` 角色名命中取其首个羁绊(factions 优先,空则 schools)→ 全未命中 = None(策略层走兜底);
- 选卡坐标解算(坐标随观察上报,[op-layer.md](op-layer.md) §1.1「选择坐标观察上报」):四卡区中心(`CARD_AREAS` 逐区 `area_center`)+「卡-现金为王」区中心,观察期一次解算,值形状 = 1080p 平铺元组,随 payload 同门一并上报;坐标单一真相源 = 观察上报(动作 op 自状态容器按 `slot` 取,见 §4)。

观察 payload = `CwScreenExpertInviteObs`(`on_screen`/`card_bonds`/`board`/`card_points`/`cash_point`/`screen`,住 `kernel/cw_screen_report/expert_invite.py`);report = `report_screen_expert_invite_obs` 载体写状态容器 `expert_invite` 槽(`ExpertInvitePayload` card_bonds/board/card_points/cash_point 四字段同门一并写,恒写;match/gs 缺席的局外兜底路径跳过)。

**转换成功性边界(观察标准化门条款下登记的待修问题)**:本屏名字域转换失败在用语义 = 照报不早退——单卡解析全不中 → 该卡 None 照报(`_resolve_card_bonds` 三级解析全未命中)、board 为空(没有对局对象)→ `{}` 照报,两态进状态容器照常决策(kernel 判据无依据 → -1 现金为王);与 [op-layer.md](op-layer.md) §1.1 观察标准化门「转换失败 = 观察失败 round_fail 不写不上报」不一致面已登记为待修问题形态。坐标域随同门:任一卡区建档缺失 → `card_points` 整域 None 照报(禁部分列表——错位 idx 坐标系);report 组装处等长守卫 `len(card_points) == len(card_bonds)`(定长 4,卡 i ↔ card_points[i] 同序)。收敛方向 = 转换失败 round_fail 不写不上报或维持屏契约边界,名字与坐标同门一次落净(该待修问题的修复由专门批次裁决),修复前零行为改动。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| `CwActionPickExpertInviteOp`(`CwActionPickExpertInviteParam`,`slot=0` = 现金为王语义,`1..4` = 卡位) | 画面 op 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一),两参构造 `(ctx, param)`,派发实例 = 策略产 `CwActionPickExpertInviteParam`(画面 op 的两道守卫在派发前:返回动作类型清单外的值 = 具名失败、`slot` 域外 = 守卫断言;无 match 局外不设早退支——用户裁决 2026-09-22 全族删门,无派发);动作 op 入口再查对局状态——没有对局上下文、候选未就绪、坐标未就绪 = 首轮返回带原因的失败,槽位越界 = 构造 op 时抛 `ValueError`,坐标域长度不对或坐标元素非法 = 守卫断言,都零点击零回执;目标卡羁绊没读出(该卡羁绊是 `None`)时手动局构造 op 抛 `ValueError`(带 `force_unknown=True` 放行,照常点卡;`slot=0` 现金为王不涉及;一条龙的局不设这道闸);坐标 = 状态容器 `expert_invite.card_points[slot - 1]` ∨ `cash_point`(`slot=0`),[op-layer.md](op-layer.md) §1.1「选择坐标观察上报」 | 自上报 `report_action_pick_expert_invite_param`(不写游戏状态的占位上报),随后自己写回执(`detail` = `slot=N name=…`);强制放行时状态文案以「强制执行(目标是未知格);」开头 | 否(非终结):发出后 `round_wait` 循环推进(动作 op 交回失败时本次访问以 `round_fail` 结束);落地由落地复查判——「货币战争-备战-专家邀请函.标识-专家邀请函」不在 = 补写 `chosen_expert`(仅卡分支)/ `ConfirmExpertCash` 到账登记(仅现金分支)+ success 返回主循环(见 §5) |

决策动作 node 选卡链(整体经动作工厂 `cw_pick_expert_invite_action.py::CwActionPickExpertInviteOp` 派发,选卡动作统一迭代;机械链+自上报不写在动作 op 内;派发 = 直发策略产 `CwActionPickExpertInviteParam` 实例,含 -1 现金为王语义):

```
board/card_bonds = 观察轮 obs 载体
pick = decide_expert_invite()(零参;候选读状态容器 expert_invite 槽;
  判据本体 = kernel choose_expert_index;屏内无兜底)
  ① 主力阵营(在场计数最大,并列取名字序首个保证确定性)同线卡优先;
  ② 次选与任一在场阵营(board 计数 >0)同线卡(board 按上阵单位的全部羁绊
    标签〔出身标签与装备授予的标签〕并计、按上场人数数,卡上标签同属一个羁绊命名空间);
  ③ 全无同线 / board 空 / card_bonds 空 → -1(现金为王:选卡无依据时
    经济兜底优于盲选)
+ 守卫①(pick 非 CwActionPickExpertInviteParam → round_fail 含原值,
  不发出无依据的动作)
+ 守卫②(pick.slot 域外 0..4 → AssertionError)→ slot = pick.slot
坐标 = 状态容器 expert_invite.card_points[slot - 1] ∨ cash_point(slot=0;
  动作 op 内取,缺席/越界 = 守卫断言,op-layer.md §1.1「选择坐标观察上报」)
→ 置选卡 pending → 直发策略产实例派发
  (动作 op 内:状态容器取点 → mouse_move + click → 1.2s[选卡 → 弹窗关闭动画窗]
   → 自上报 report_action_pick_expert_invite_param)
  (机械部分完成即结束本次访问零判效;落地归决策动作 node 顶部落地复查)
```

交互事实(点选语义):点选一个角色卡 → 该角色加入商店(由正常商店逻辑接管);点「现金为王」→ +4 金;弹窗关回备战。

## 5. 终结与交回

| 条件 | 级别 | 交回落点 |
|---|---|---|
| 落地复查弹窗不在(选卡落地) | **画面终结** | 补写 `chosen_expert`(仅卡分支)+ `ConfirmExpertCash` 到账登记(仅现金分支)→ round_success 返回主循环重新分发 |
| 落地复查弹窗在(点击未落地) | 节点循环重访 | 重走选卡(`round_wait` 循环推进,不烧节点重试预算,无防御上限) |
| 入口门弹窗未现 | op FAIL | 返回主循环按下一帧画面重分发(自愈;开卡缺位归备战动作 `OpenBookcard` 链) |
| 决策无有效输出(返回动作类型清单外的值/None)/ idx 域外 / 策略异常 | 守卫 fail(op FAIL / 异常上抛) | round_fail(含原值)返回主循环 / 框架异常路径(保留证据截图 + `node_max_retry_times=6` 预算耗尽)fail;连续 fail 由外环 fail 重派网兜底([flow/README.md](../flow/README.md) §4) |
| 无 match(局外) | 不设早退支(op-layer §1.1;用户裁决 2026-09-22 全族删门) | 未支持用法:单跑缺上下文沿正常链路自然失败,局内不达此态 |

「确认离开 = 画面终结」= [README.md](README.md) §6。

## 6. 状态上报面

- 弹窗载体观察:`report_screen_expert_invite_obs` 载体写状态容器 `expert_invite` 槽(`ExpertInvitePayload` card_bonds/board/card_points/cash_point 四字段同门一并写)。
- `chosen_expert` write_logic(落地复查点写;仅卡分支,值 = 该卡羁绊原文名——chosen_expert 语义 = 受邀专家羁绊;「现金为王」= 无专家受邀,不写)。
- 到账登记 `ConfirmExpertCash`(`kernel/cw_exec_state.py::apply_confirm_effect` dict 分支,gold +4 固定回金;仅现金分支)。⚠️ 与投资策略卡「现金为王」撞名两实体、效果域不同,按画面域限定匹配禁跨屏按名。
- 字段语义 = cw_game_state 对应字段注释(chosen_*/opts 域组);到账登记 = kernel `apply_confirm_effect`(ConfirmExpertCash,弃卡回金 +4)。

## 7. 子态与 overlay

本屏无子态。专家邀请函道具本体(备战席占槽道具,旧称书册卡;模板 = `assets/template/cw_supply/专家邀请函.png`,识别 = `obs/cw_identity_obs.py::find_bookcards`)属备战画面域,非本屏子态。

## 8. 守卫与防线

- board 为空(没有对局对象,或上阵行还没写过)→ 现金为王兜底(kernel 判据侧合法缺省 = `choose_expert_index` board 空返 -1,观察域语义,非流程侧决策兜底;决策出口处置见守卫两条)(卡羁绊解析失败态 = None 照报,在用为 [op-layer.md](op-layer.md) §1.1 观察标准化门下登记的待修问题;收敛方向 = 转换失败 round_fail 不写不上报或屏契约登记转换成功性边界——本屏现按后者登记,见 §3 转换成功性边界)。
- 决策返回契约守卫:decide_expert_invite 返回 None/动作类型清单外的值 = 具名 round_fail,不发出无依据的动作、策略异常自然传播(原「决策链异常降级同直调」停用申报)。
- 值域守卫:pick slot 域外 = 守卫断言 AssertionError,域 = `0`（现金）∨ `1..4`（卡位）。
- 选卡坐标缺席(载荷或坐标为 `None`)= 动作 op 首轮返回带原因的失败,越界 = 守卫断言 AssertionError(坐标单一真相源 = 观察上报,[op-layer.md](op-layer.md) §1.1「选择坐标观察上报」,动作 op 按 `slot` 自状态容器 `expert_invite` 取,禁现算回退)。
- 落地判定点写(防未落地轮留下假记录);记录面失败不阻塞收案。
- 无本屏专属停机钩子;守卫总册 = [../flow/guards.md](../flow/guards.md)。

## 9. 遥测与测试面

- journal op 名 =「专家邀请函」;op 内日志 tag = `[cw-bookcard]`(board/卡羁绊/选卡描述)。
- 测试:`sr-od-test/test/sr_od/application/currency_war/operations/cw_screen/test_cw_screen_expert_invite.py`(观察节点上报的羁绊计数取自状态容器、没有对局对象时为空表;上阵行给定 → 选卡结果与三级判据一致,经策略入口 `decide_expert_invite` 间接覆盖 `choose_expert_index`)。
- game 侧知识:画面与书册卡机制 = [screens/货币战争-备战-专家邀请函.md](../../../../../../skills/sr-od-currency-war/references/screens/货币战争-备战-专家邀请函.md)。
