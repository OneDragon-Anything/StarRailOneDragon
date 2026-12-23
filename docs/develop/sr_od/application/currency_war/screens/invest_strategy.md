# 投资策略三选一(invest_strategy · 货币战争-投资策略)

> 代码 = `operations/cw_screen/cw_screen_invest_strategy.py::CwScreenInvestStrategy`(两 node 直继承 `SrOperation`)。职责:投资策略 overlay 一次访问——入口稳定帧观察 → `decide_invest` 决策 →(按需)逐卡刷新终结动作 → 选卡确认链经 `CwActionPickInvestOp` 派发。路径根 = `src/sr_od/application/currency_war/`。建档 = `assets/game_data/screen_info/currency_war_invest_strategy.yml`。

## 1. 分发判定

- 外循环分发(阶段一身份行):id_mark「货币战争-投资策略.标识-请选择投资策略」命中即派发。历史「双信号+复探」判据与 OCR 全短语读法已停用(用户裁定:横幅中间态不处理,帧落阶段二守卫等待)。
- 分发 = 阶段一身份行(标题识别标志);判定不复制分发表,单一源 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2。

## 2. 画面形态声明

**横幅中间态**(2026-09-15 决策帧实证 + 用户裁定):入口展开为两段——备战画面先完整可见,选卡页展开过程中存在「备战完整可见 + 中部横幅『请选择投资策略』(y≈510,选卡未渲染)」的中间态。横幅态**无任何可交互元素,裁定不派发不处理**(等展开完成;横幅态标题不在 id_mark 位 [855,78,1065,118],识别标志判定天然 miss,现行分发判据与该裁定一致)。

**单选族例外**(有选择面零逻辑态账,判据 = [README.md](README.md) §3;不入决策规范,op 形态照常)。两 node 直继承 `SrOperation`(合同 = [op-layer.md](op-layer.md) §1.1):观察 node = 入口识别标志复探窗(有界自愈)→ 调底层函数 `observe_invest_strategy_screen` 一次(认一遍 + 上报,无稳定帧等待——用户裁定 2026-09-21;`analyze_screen` 在投资策略画面上调的也是它,见 §3)→ 读到的载荷挂实例属性。决策动作 node = 零参决策 `strategies/impl/cw_strategy.py::CwStrategy.decide_invest_strategy`(候选自状态容器槽;**空候选/无有效输出 = round_fail 显式失败,不发出无依据的动作**;判据本体 = `strategies/impl/mandate_v1/invest_strategy.py`,权威版本 = [../skill strategy/29_invest_strategy_screen.md](../skill strategy/29_invest_strategy_screen.md);接口规格 = [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md) §1)→ 逐卡刷新结束本次访问 ∨ 选卡确认链经 `CwActionPickInvestOp` 派发(动作类型 = `CwActionPickInvestStrategyParam`;**动作 op 点完确认立即上报完整结果**——选择事实经获得链 `gain_invest_strategy` 记:无效载荷拒绝/active_strategies 按名字去重追加/效果账本登记分支/`on_strategy_gained` 效果分派,权威版本 = kernel/cw_gain_chain.py(链式规范住模块与函数 docstring))→ **round_success 终结返回主循环**(选完即结束本次访问,用户裁定 2026-09-21;确认未生效 = 代码 bug,overlay 残留由外循环重识别重派,修法 = 点击链可靠性)。刷新 = 终结动作,无 pending 裁决:点钮后本访问即 round_success 结束本次访问,外循环重进 = 入口重建重观察重决策。

## 3. 观察面

入口单次观察(观察 node;决策环零识别)——`_observe_frame` 序:

1. 入口识别标志复探窗(语义):首帧探测「标识-请选择投资策略」,miss → 可中断睡眠 0.8s × 4 次复探;超窗仍 miss = `entry_ok=False` → 观察 node round_retry 有界自愈(观察 node `node_max_retry_times=10` 预算内,不炸 op);
2. 调底层函数 `operations/cw_screen/cw_screen_invest_strategy_observer.py::observe_invest_strategy_screen` 一次。MCP 的 `analyze_screen` 在投资策略画面上调的也是它(画面观察器 `InvestStrategyObserver`):识别只有这一段,两边只是调用方不同。它做两步:
   - 认一遍 `obs/cw_invest_strategy_obs.py::read_invest_strategy_frame`:同一帧读卡名 + 逐卡刷新剩余计数(`read_invest_refresh_counts(..., 'strategy')`,x 就近配对到卡位,读缺 = None)。先认两块组标题区:两个组标题都认出 = 分组形态(左组「选择一个」一张卡、右组「两个都带走」两张卡),卡名改从建档区域「区域-卡名行-带走形态」读,刷新次数先配到组、组里每个卡位用组的;只认出一个组标题的帧照常规形态读(那条带里没有卡名,三格全是整格没读到字)。卡名逐格读(`read_strategy_slots`):读到的每条文字按文字框中心归给最近的建档卡区(常规「图标-策略卡1/2/3」、分组「图标-单选卡/带走卡A/带走卡B」),格号恒等于画面物理卡位,整格没读到字的卡位不再让后面的卡顶上来;一个卡区分到几条文字时逐条归一取第一条过得去的,拼起来才过得去的算拼出来的名字(`resolve_slot_texts`)。每格再过归一门(观察标准化门,规范 = op-layer.md §1.1):形变归一 `normalize_invest_name` 精确命中名单(`exact`)→ 不中再 `lcs_resolve_strict`(下限 `STRATEGY_LCS_THRESHOLD` ∧ 最高/次高分差 ≥ `STRATEGY_LCS_AMBIGUITY_MARGIN`;读到的比归到的名单名长、而名单里有更长的名字把它整个包含在内时也认不出——名单里有「固定理财」「固定理财+」这类只差一个加号的名字,多出来的字分不清);两段皆不中 = 那一格认不出(`CANDIDATE_UNKNOWN`),不再连坐整份名单;三张卡互不相同,多格归到同一个名字时只把冲突的格降成认不出,精确命中的留一格(`demote_duplicate_slots`);
   - 上报:名单每帧都写——读得清的格写规范名、认不出的格(对不上名单,或整格没读到字按卡区对位)写标记;分组不再因为「没读全」不写,分组照写(组里的卡位按对位后的物理卡位);逐卡剩余合并写 `strategy_refresh_left`(观察写端,键 = 规范卡名,认不出的格挂不上名字与读缺键同路跳写);分组写 `invest_strategy_groups`(不分组写 `()`)。画面档缺卡名带或卡区 = 配置问题,名单没有格可写,这一步不做、交回失败。其余情况有对局上下文时调 `report_screen_invest_strategy_obs`。模拟后端那条路上后端自己上报,画面 op 不另报。

(旧 1s 稳定帧已删,读缺自愈 = 复探窗 + 外循环重派;空候选 → 决策动作 node round_fail 显式失败,见 §2/§5。)

观察 payload = `CwScreenInvestStrategyObs`(`entry_ok`/`options`/`refresh_slots`/`groups`/`points`/`screen`,住 `kernel/cw_screen_report/invest_strategy.py`;`options` 的卡名逐格给,认不出的格是标记)。传历史图或没有对局上下文时只出读数,不写状态。给 agent 看的结果(`invest_strategy_extras_of`)从同一份读数拼出,键集 = `INVEST_STRATEGY_EXTRAS_DOC`(`strategies` 恒三项,`name` 是画面上的原样名——对不对得上名单看回执 `unknown_slots.options`,认不出的格号在里面;整格没读到字的格 `name` 为 null、坐标照带(横向取卡区中心);`strategy_groups` 分组的组标题与组内卡位)。点击点 = 状态容器坐标伴随域 `invest_strategy_opts_xy`(x = 各卡位横向——读到字的格是文字中心、没读到字的格是卡区中心;y = 当前形态卡名行中心——这个画面点卡名才选中,点图标、点卡底不选中)。

名单里有认不出的格时,bot 侧画面 op 以 round_fail 结束这次访问、交外循环重读(名单已带标记写进状态容器,闸挡的是策略器);agent 一侧名单照写,按回执 `unknown_slots.options` 重读,或确认后带 `force_unknown` 强制(守卫与坐标取法的规范 = skill `sr-od-dev-currency-war` 的 `references/flow/guards.md` §7)。残余风险登记:共享词素族单字误读(如「击口邀请」对连击/击破/追击邀请近分跨名借分)由分差拒判拦截,表现为那一格认不出、重读一轮,非静默错名。决策零参读状态容器槽,刷新闸直接消费 obs 携带余量。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| `CwActionPickInvestOp`(`CwActionPickInvestStrategyParam`,投资两屏拆类后两行同指一 op) | 画面 op 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一),两参构造 `(ctx, param)`,不构造执行环境;入口先查对局状态——没有对局上下文、候选名单未就绪、坐标域为 `None` = 首轮返回带原因的失败,`slot` 越界 = 构造 op 时抛 `ValueError`(坐标元素非法仍是守卫断言),都零点击零回执;目标格(分组形态 = 它所在的「两个都带走」组的全部格)认不出(名单里是标记 `unknown`)时手动局构造 op 抛 `ValueError`(带 `force_unknown=True` 放行);点卡坐标 = 状态容器坐标伴随域 `invest_strategy_opts_xy[slot - 1]`(没读到字的格横向取卡区中心);确认钮 = 画面档「按钮-确认」中心(胶囊形按钮,微距拖拽点),不截图不找钮 | **即时上报**(动作 op 内,机械链发出后立即):`report_action_pick_invest_strategy_param` → 目标格(分组 = 整组)有认不出的卡且没带强制参数 = 拒单 `target_unknown:invest_strategy_opts[<格号>]`(多格逗号连;对所有调用方生效,点击已发生、账不落,动作 op 以「记账拒单」失败);带了强制参数 = 受理但认不出的那几张不记账(`active_strategies` 不写,同组里认得出的卡照常入账,落一行 `forced_unknown_pick` 语义申报,状态文案写明连带后果);正常名字 → `gain_invest_strategy` 整链(无效载荷拒绝/持卡面按名字去重追加/登记分支/效果分派;reason=`gain_chain_applied`)——不分步、不等落地证据;分组形态下 `slot` 落在「两个都带走」组里 = 右组每张卡各走一遍获得链;随后自己写回执(`detail` = `slot=N name=甲\|乙`,认不出的格 `name=unknown`) | **是(访问终结)**:动作 op 交回成功后 `round_success` 结束本次访问,交回失败以 `round_fail` 结束本次访问;确认未生效 = 代码 bug(外循环重识别重派,修法 = 点击链可靠性) |
| 逐卡刷新(无注册表动作 op;`CwActionRefreshInvestCardsParam` 仅策略建议载体) | 画面 op 内置动作(`_decide_and_act` 逐卡刷新终结分支:obs 携带余量闸 + 文本锚定偏移 `safe_click`) | 无自上报(刷新计数 = 剩余语义,写端 = 观察 report 摄入;访问内不比对,刷后不重读) | **是(访问终结)**:点击 + 1.5s 动画窗后 `round_success` 即结束本次访问;外循环重进 = 入口重建 |

决策动作 node 单决策体 `_decide_and_act`(零参,输入 = 观察轮 obs 载体):

```
names = opts 卡名;空候选 → round_fail 显式失败(不发出无依据的动作)
(无 match 局外不设早退支——单跑缺上下文沿正常链路失败即预期;
  用户裁决 2026-09-22 全族删门,禁回填此类单跑防御分支)
act = match.strategy.decide_invest_strategy()(零参,候选读状态容器 invest_strategy_opts 槽)
├─ 逐卡刷新 = 终结动作(act.refresh_slots 非空):
│    闸1 obs.refresh_slots 槽余量 >0(权威闸,读缺 = 无授权失败安全);
│    闸2 状态容器 strategy_refresh_left 剩余口径对照(剩余次数 ≤0 = 已刷完,
│      不能再刷;键缺失由闸1裁决;观察写端每访问覆盖,与闸1同帧同值);
│    闸3 唯一 L1 档守卫(_guard_classify 现算:候选中只剩一张既非血量类、
│      也非禁用类的卡[L1 档] → 该槽禁止刷新——避免把唯一可选卡刷掉)
│    三闸全败(建议帧但无槽可执行)→ 同访问重调一次落选卡:
│      策略侧同帧去重(scratch 键 = (kind, 候选元组):建议帧首调发建议、
│      紧随重调落选卡,选卡不漂移;依据 = strategies/impl/flow.py::
│      _decide_invest docstring、skill strategy/13_pick_family.md §1 invest
│      行「重决策仍经本入口」;重调发生在任何刷新执行之前、零新事实,
│      不触 op-layer.md §1.4「禁重调决策」的刷新链禁令——已登记形态非违例)
│        重调返回选卡 → 落「选卡确认链」分支;
│        重调仍返回刷新(策略器未实现去重 = bug 面)→ act=None
│          → 汇入「决策无有效选卡输出」round_fail 显式失败(单次重调,
│            不二次重调、不成环,对照 encounter.md §4 同款申报口径)
│    → 点「货币战争-投资策略.区域-刷新次数行」OCR 命中文本中心
│      + 固定偏移 _REFRESH_BTN_DX(-88,safe_click)
│    → 动画窗固定等待 1.5s(机械时序)→ round_success = 本访问结束本次访问
│      (访问内不比对:刷后不重读不比对不重决策;新事实归重进访问重建)
├─ 决策无有效选卡输出 → round_fail 显式失败(不盲选)
└─ 选卡确认链:派发 CwActionPickInvestOp
     (两参构造;机械链在动作 op 内,点完确认立即上报完整结果、写回执;派发 param
      携真实选中 slot,归一名由上报函数按 slot 读状态容器候选名单自取;
      点卡坐标 = 状态容器坐标伴随域 invest_strategy_opts_xy,确认钮 =
      「货币战争-投资策略.按钮-确认」中心微距拖拽,裁决词「投资策略」;
      交回失败时本次访问以 round_fail 结束)
     → round_success = 本访问终结返回主循环
```

交互陷阱:选中点击 = **卡名行**(常规形态 = 画面档「区域-卡名行」的中心,分组形态 = 画面档「区域-卡名行-带走形态」的中心);点描述区/卡底不选中(选中失败 → 确认灰置;确认未生效 = 点击链 bug 面修因,不设重试)。选卡+确认链经动作工厂(`CwActionPickInvestOp`)派发,刷新圆钮点击由画面 op 内置动作执行(safe_click);刷新槽位坐标 = 观察段配对产物(槽位下标 = 画面左→右 0-2;`RefreshInvestCards.slots` 为 1 基槽号,按下标 = 槽号 − 1 取配对产物)。

## 5. 终结与交回

| 条件 | 级别 | 交回落点 |
|---|---|---|
| 逐卡刷新点击(点一槽即交) | **访问终结** | round_success 返回主循环重进 = 入口重建,重进后重观察重决策 |
| 选卡确认链派发 | **访问终结** | round_success 返回主循环重新分发(结果已即时上报写入;确认未生效 = 代码 bug,overlay 残留由外循环重识别重派,修法 = 点击链可靠性) |
| 名单里有认不出的格(标准化门) | 显式失败 | 名单已写进状态容器(认不出的格写标记),round_fail 交回主循环重读;闸挡的是策略器,agent 一侧照读回执 |
| 画面档缺卡名带或卡区 | 显式失败 | 名单没有格可写(配置问题),round_fail 交回主循环;补档即修 |
| 三闸全败重调仍返回刷新 | 显式失败 | round_fail(「决策无有效输出」同出口;策略器同帧去重未实现的 bug 面响亮暴露,零二次重调) |
| 空候选/决策无有效输出 | 显式失败 | round_fail 交外循环(不发出无依据的动作,bug 面响亮暴露) |
| 入口识别标志复探超窗 | 有界重试 | 观察 node round_retry 消耗其 `node_max_retry_times=10` 预算,超限 op FAIL 交外循环 |

单选族「确认离开 = 画面终结」语义 = [README.md](README.md) §6;本屏刷新同商店刷新的「唯一引入新事实动作」终结原则([op-layer.md](op-layer.md) §1.4),落点 = 重入访问重建观察。

## 6. 状态上报面

- **持卡登记**(获得链 `gain_invest_strategy`,动作 op 即时上报):GameState `active_strategies` 按名字去重追加(裁定:持卡列表恒无重复名)+ 效果账本登记分支 best-effort(`STRATEGY_EFFECTS` 命中 → `effects.register_strategy`(acquired_key = 节点序位快照)+ burst 桥 `apply_effect_burst_grant` + 板面重写桥 `apply_board_rewrite`;失败 log + 缺陷保留证据 `gain_chain_strategy_register_failed`,不阻塞)+ `on_strategy_gained` 效果分派(骇客专家:银狼 = 狼单位授予分支经 `gain_character` 入席 + 商店池申报行 + 改件 `gain_equipment` 采样链)。目标格(分组 = 整组)有认不出的卡且带强制参数时,认不出的那几张不入 `active_strategies`(落 `forced_unknown_pick` 语义申报,之后没有画面读数补这一笔),同组里认得出的照常入账。画面 op 无选择写点(三桥已自画面 op 迁链)。
- **刷新剩余次数**:`strategy_refresh_left` 观察写端(观察 report 摄入「刷新次数N」读数,认不出的格挂不上名字与读缺键同路跳写、已观察键覆盖;值 = 剩余,≤0 = 尽);画面 op 零计数写点,闸 1 = obs 携带余量、闸 2 = 状态容器对照。
- **候选观察**:底层函数 `observe_invest_strategy_screen` 调 `report_screen_invest_strategy_obs`,候选逐格写状态容器 `invest_strategy_opts` 槽(认不出的格写标记)+ 点击点写 `invest_strategy_opts_xy` + 刷新剩余写 `strategy_refresh_left` + 分组写 `invest_strategy_groups`。
- **分组**:`invest_strategy_groups` 观察写端(观察 report 随名单一并写;元素 = 组标题 + 组内卡位,不分组写 `()`;动作上报按它把「两个都带走」组整组入账)。
- 字段语义 = cw_game_state invest_strategy_opts/invest_strategy_opts_xy/invest_strategy_groups/strategy_refresh_left 字段注释;效果账 = 事件线选择非逻辑态通道(选择族零逻辑写,chosen_* 落地;有到账登记的经 kernel apply_confirm_effect)。

## 7. 子态与 overlay

- 本屏无子态;无独立 overlay 覆盖面(浮层自身即分发对象)。
- 点卡身上部误触发的「属性详情」面板未建模独立处理:面板残留由下一帧重新识别自愈(重分发重走链/详情 overlay 族分支,族注 = [README.md](README.md) §5.5)。

## 8. 守卫与防线

- 入口复探窗(语义):过渡帧单探测误 fail 防线;超窗 round_retry 不炸 op(节点预算兜底)。
- 刷新偏移错(文本识别标志漂移)→ 刷新未命中:重读 = 原卡名集、重决策结果天然等价(能力退化非事故);obs 余量权威闸防超刷。
- 零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)(不做效果验证):访问内刷后不比对、确认后零判效;确认未生效 = 代码 bug(点击链治理),overlay 残留由外循环重识别重派(数据面零回滚零判重,skills/sr-od-dev-currency-war/references/flow/action-op.md §1「用户裁定(点完即写)」)。
- 空候选/决策无有效输出 = round_fail 显式失败(不发出无依据的动作,fallback 路径已废)。
- 同帧去重契约(三闸全败重调):重调仍返回刷新 = 策略器未实现去重的 bug 面 →「决策无有效选卡输出」round_fail 显式失败;去重单一源 = 策略器(flow.py::_decide_invest scratch 键),画面 op 只重调一次、重调仍刷新即弃,不成环。
- 未注册卡名告警(注册表数据缺口可见化,不阻塞)。
- 守卫总册域(停机钩子/失配告警/预算)不设本屏专属防线,细则 = [../flow/guards.md](../flow/guards.md)。

## 9. 遥测与测试面

- journal op 名 =「投资策略」(dispatch 包装统一落 `[cw-op]` 主日志行);op 内日志 tag = `[cw-strat]`(options/chose/reason、槽位刷新结束本次访问);获得链侧 tag = `[cw-gain]`(效果账本登记/板面重写桥/策略落地分步)。
- 缺陷面:登记分支失败 = `gain_chain_strategy_register_failed`;无效载荷 = `pick_invest_invalid_payload`(不发出无依据的动作的配套)。
- 测试(路径从 `sr-od-test/test/sr_od/` 起):`application/currency_war/obs/test_cw_invest_strategy_obs.py`(读法:本赛季真帧逐格归一、逐格三档、同名冲突降级、按卡区对位与卡区中心兜底、拆条定名、分组形态真帧、只认出一个组标题三格全认不出)、`application/currency_war/operations/cw_screen/test_cw_screen_invest_strategy_observer.py`(底层函数与观察器:只读一次、认不出的格写标记并跳写刷新、上一帧已知被当帧盖掉并留证、全部认不出坐标照带、分组照写、缺档不写并带原因、没有对局上下文和历史图不写)、`application/currency_war/operations/cw_screen/test_cw_screen_invest_strategy.py`(观察节点:标志找不到时重找、名单里有认不出的格交回重读、缺档失败、空候选不问策略直接失败)、`application/currency_war/kernel/cw_action_report/test_pick_invest_strategy.py`(上报:分组展开、守卫拒单手动/自动局、强制分支认得出的照常入账)与 `application/currency_war/operations/cw_op/test_cw_pick_invest_action.py`(动作 op:分组回执、目标格认不出三条路径)、`backend/test_screen_observer_scan.py` 与 `backend/test_screen_recognizer_scan.py`(这一屏登记的是观察器、不再有识别器)。
- game 侧知识:画面建档与交互 = [screens/货币战争-投资策略.md](../../../../../../skills/sr-od-currency-war/references/screens/货币战争-投资策略.md);刷新判据 = skill strategy/ 对应篇;决策规格 = [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md)。
