# 投资环境三选一(invest_env · 货币战争-投资环境)

> 代码 = `operations/cw_screen/cw_screen_invest_env.py::CwScreenInvestEnv`(两 node 直继承 `SrOperation`)。职责:投资环境 overlay 一次访问——一次读全观察 → `decide_invest_env` 决策 →(按需)整组刷新终结动作 → 选卡确认链经 `CwActionPickInvestOp` 派发(台账变异窗派发前开)。路径根 = `src/sr_od/application/currency_war/`。建档 = `assets/game_data/screen_info/currency_war_invest_env.yml`。

## 1. 分发判定

- 阶段一身份分发:id_mark「货币战争-投资环境.标识-投资环境」;处理分支 = `cw_loop.py::CwLoop._dispatch_identity_screen`(`if name == '货币战争-投资环境'` 链),登记清单 = `cw_loop.py::CwLoop.CW_DISPATCH_SCREENS`。分发单一源 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2(新增画面三件套:建档 + 处理分支 + 登记清单)。开场 1-1 前弹一次(后局中事件节点只弹投资策略,两画面不同 handler);中断恢复的对局重入此屏走同分支兜底分流。
- 链序:分发成功后外循环先跑本 op,再链 `CwScreenWaitOneOne`(等 1-1 备战画面就绪,两 op 两对 journal 行);链序代码引用 = `cw_loop.py::CwLoop.loop` 投资环境分支段。

## 2. 画面形态声明

**单选族例外**(有选择面零逻辑态账,判据 = [README.md](README.md) §3;投资环境域的例外收窄见 §6)。两 node 直继承 `SrOperation`(合同 = [op-layer.md](op-layer.md) §1.1):观察 node = 画面身份门(miss = round_fail 返回主循环重新判定)→ 调底层函数 `observe_invest_env_screen` 一次(认一遍 + 上报;`analyze_screen` 在投资环境画面上调的也是它,见 §3)→ 卡名归一失败 = 这一轮失败,零写零上报 → 成功后读到的载荷挂实例属性。决策动作 node = **不写游戏状态**(选择事实不写本 node;active_env 注册/portal 登记/环境赠卡入席全在动作落地链,见 §6)——零参决策 `match.strategy.decide_invest_env()`(候选自状态容器槽;**空候选/无有效输出 = round_fail 显式失败,不发出无依据的动作**;判据本体 = `strategies/impl/mandate_v1/invest_env.py`,权威版本 = [../skill strategy/28_invest_env_screen.md](../skill strategy/28_invest_env_screen.md);环境帧刷新判据在策略层,handler 禁直调判据算刷新建议,接口规格 = [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md) §1)→ 整组刷新结束本次访问 ∨ 选卡确认链经 `CwActionPickInvestOp` 派发(动作类型 = `CwActionPickInvestEnvParam`;**动作 op 点完确认立即上报完整结果**——经获得链 `gain_invest_env` 记)→ **round_success 终结返回主循环**(选完即结束本次访问 = [op-layer.md](op-layer.md) §1.1 + [README.md](README.md) §6;确认未生效 = 代码 bug,overlay 残留由外循环重识别重派,修法 = 点击链可靠性)。刷新 = 终结动作,无 pending 裁决:点钮后本访问即 round_success 结束本次访问,外循环重进 = 入口重建重观察重分类。

## 3. 观察面

读屏与写状态的实现不在画面 op,在底层函数 `operations/cw_screen/cw_screen_invest_env_observer.py::observe_invest_env_screen`。MCP 的 `analyze_screen` 在投资环境画面上调的也是它(画面观察器 `InvestEnvObserver`):识别只有这一段,两边只是调用方不同。它做两步:

1. 认一遍 `obs/cw_invest_env_obs.py::read_invest_env_frame`,同一帧读两样,**每次进屏都重读**:
   - 卡名:`read_invest_env_card_names`(「读区-环境名横带」OCR → 2–8 字含汉字的条目,按画面从左到右)→ `standardize_invest_env_options` 逐格转换归一(观察标准化门,规范 = [op-layer.md](op-layer.md) §1.1):每格两段——形变归一 `normalize_invest_name` 精确命中名单(`exact`)→ 不中再 `lcs_resolve_strict`(下限 `ENV_LCS_THRESHOLD` ∧ 最高/次高分差 ≥ `ENV_LCS_AMBIGUITY_MARGIN`;分差过近 = 名单里两个名字分不出来,拒判,`approx`);两段皆不中 = 那一格认不出(`CANDIDATE_UNKNOWN`),不再连坐整份名单;两张卡归到同一个名字(三张卡互不相同,重名一定是读错了)时只把冲突的格降成认不出,精确命中的留一格(`demote_duplicate_slots`);
   - 刷新剩余:`read_invest_refresh_counts(ctx, screen, 'env')`(「区域-剩余次数行」),首条 = (剩余次数, x, y),读缺 = None。
2. 上报:名单每帧都写——读得清的格写规范名、认不出的格写标记;一张卡名都没读到时写三个标记(「全部认不出」),坐标伴随域 `invest_env_opts_xy` 写空(本画面没有逐卡区,点不了任何一张);次数读不到时不写次数。组载荷 `CwScreenInvestEnvObs`,有对局上下文时调 `report_screen_invest_env_obs`。

传历史图(不是刚从游戏窗口截的)或没有对局上下文时只出读数,不写状态。给 agent 看的结果(`invest_env_extras_of`)从同一份读数拼出,键集 = `INVEST_ENV_EXTRAS_DOC`(`envs` 每项 `name` 是画面上的原样名——对不对得上名单看回执 `unknown_slots.options`,认不出的格号在里面;一张都没读到时三项都在、`name` 为 null、没有坐标;`refresh_left` 是刷新剩余次数)。

名单里有认不出的格时,bot 侧画面 op 以 round_fail 结束这次访问、交外循环重观察重读(名单已写进状态容器,闸挡的是策略器);agent 一侧名单照写,按回执 `unknown_slots.options` 重读,或确认后带 `force_unknown` 强制(守卫与坐标取法的规范 = skill `sr-od-dev-currency-war` 的 `references/flow/guards.md` §7)。残余风险登记:共享词素族单字误读(如「击口概念股」对击破/追击概念股近分跨名借分)由分差拒判拦截,表现为那一格认不出、重读一轮,非静默错名。决策零参读状态容器槽,刷新闸直接消费 obs 携带读数。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| `CwActionPickInvestOp`(`CwActionPickInvestEnvParam`,投资两屏拆类后两行同指一 op) | 画面 op 经共用助手 `CwOperation.run_action_op` 派发(构造、执行、读结果三步合一),两参构造 `(ctx, param)`,不构造执行环境;入口先查对局状态——没有对局上下文、候选名单未就绪、坐标域为 `None` = 首轮返回带原因的失败,`slot` 越界 = 构造 op 时抛 `ValueError`(坐标元素非法仍是守卫断言),都零点击零回执;目标格认不出(名单里是标记 `unknown`)时手动局构造 op 抛 `ValueError`(带 `force_unknown=True` 放行),名单全部认不出时坐标域为空、按「坐标未就绪」失败,带强制参数也不点;点卡坐标 = 状态容器坐标伴随域 `invest_env_opts_xy[slot - 1]`;确认钮 = 画面档「按钮-确认」中心(胶囊形按钮,微距拖拽点),不截图不找钮 | **即时上报**(动作 op 内,机械链发出后立即):`report_action_pick_invest_env_param` → 目标格认不出且没带强制参数 = 拒单 `target_unknown:invest_env_opts[N]`(对所有调用方生效,点击已发生、账不落,动作 op 以「记账拒单」失败);带了强制参数 = 受理但选了哪个环境不记账(`active_env` 不写,落一行 `forced_unknown_pick` 语义申报,状态文案写明连带后果);正常名字 → `gain_invest_env` 整链(active_env 注册 + portal 登记 + 环境赠卡入席;reason=`gain_chain_applied`,见 §6)——不分步、不等落地证据;随后自己写回执(`detail` = `slot=N name=…`,认不出的格 `name=unknown`) | **是(访问终结)**:动作 op 交回成功后 `round_success` 结束本次访问,交回失败以 `round_fail` 结束本次访问;确认未生效 = 代码 bug(外循环重识别重派,修法 = 点击链可靠性) |
| 整组重掷刷新(无注册表动作 op;`CwActionRefreshInvestCardsParam` 仅策略建议载体) | 画面 op 内置动作(`_decide_and_act` 刷新终结分支:点画面档「按钮-整组刷新」中心,`safe_click`;缺 area = `round_fail` 显式失败,不点击) | 无自上报(计数读数只作零效果保留证据,缺陷分键 `invest_env.refresh_no_effect`) | **是(访问终结)**:点击 + 动画窗 + 保留证据重读后 `round_success` 即结束本次访问;外循环重进 = 入口重建 |

单决策体 `_decide_and_act`(零参,输入 = 观察轮 obs 载体):

```
names = opts 卡名;空候选 → round_fail 显式失败(不发出无依据的动作——
  空候选 = OCR 读缺 bug 面,显式失败契约)
未注册环境名逐个告警(该项 env_fit 走中性 fallback)
(无 match 局外不设早退支——单跑缺上下文沿正常链路失败即预期;
  用户裁决 2026-09-22 全族删门,禁回填此类单跑防御分支)
act = match.strategy.decide_invest_env()(零参,输入 = 状态容器标准名
  invest_env_opts 槽——观察标准化门产出,值域 = 标准注册名)
├─ 整组重掷刷新 = 终结动作(与策略屏不同构:单全局钮 + 单全局计数):
│    闸 = obs.refresh 携带读数 >0 才有授权(观察段一次读全,决策环不识别;
│      读缺 = 无授权失败安全)∧ 状态容器 env_refresh_left 剩余口径对照(≤0 = 尽)
│    闸败(建议帧但无授权/读缺)→ 同访问重调 decide_invest_env 落选卡:
│      flow 层 scratch 键 (kind, 候选元组) 同帧去重——建议帧首调发建议、
│      紧随重调落选卡并清键,选卡不漂移;防御 = 重调仍返刷新建议(策略
│      未实现去重)则弃动作 → round_fail 显式失败
│    授权 → 点画面档「按钮-整组刷新」中心(safe_click;缺 area = round_fail
│      显式失败,不点击)
│    → 动画窗固定等待 1.5s → round_success = 本访问结束本次访问
│      (选卡/确认均不在本访问;外循环重进 = 入口重建;刷新生效性由
│       重入观察覆盖 + env_refresh_left 对账暴露,不另设刷后重读——
│       零效果留证面随缺陷台账废弃拆除)
├─ 决策无有效选卡输出 → round_fail 显式失败(不盲选)
├─ 选卡(选择事实不写游戏状态,active_env/portal 登记不在画面 op——全走获得链
│    `kernel/cw_gain_chain.py::gain_invest_env`,动作 op 点完确认立即上报;
│    session 形参显式传入[局外/测试 = None 登记分支跳过]。环境即时效果写入分支 =
│    `on_env_gained` 枚举(`ENV_GIFTS` `chars_immediate` 送卡入席 / advisor
│    解锁分道 = `_unlock_experts` 写 `unlocked_experts` 顾问入商店,条件形态
│    首例特邀专家:银狼含环境获得时点在场判定);欢愉契约的附带条件授予不在该枚举——触发事件 = 头号玩家选项
│    弹窗被处理(银狼策划选择上报),授予 = 附带条件分支(代码 branch_type='rider')
│    `kernel/cw_action_report/pick_planner.py::_grant_joy_conditional`
│    (`active_env` 欢愉契约已登记 → `gain_character` 1★ rand=True,写端 =
│    rider 链内落位/合成写),权威版本 = kernel/cw_gain_chain.py 枚举回调)
├─ 台账变异窗:选卡链派发**前**开窗(env_grace_until = now + 45s 常量
│    ENV_GRACE_S)——环境选择是位面节点序列唯一变异源,确认到节点行
│    重读之间的查表不一致是合法变异,三票校验不得告警
│    (关窗迁备战帧链写端)
└─ 选卡确认链:派发 CwActionPickInvestOp(两参构造;机械链在动作 op 内,点完确认
     立即上报完整结果经获得链记、写回执;派发 param 携真实选中 slot(纯 slot 上报,
     名字自状态容器标准名单一源按序号提供——规范 = op-layer.md §1.1),
     点卡坐标 = 状态容器坐标伴随域 invest_env_opts_xy[观察上报:候选 OCR 命中的
     横坐标 + 画面档卡行中心 y;点立绘/卡名不选中,点描述区才选中],
     确认钮 = 画面档「按钮-确认」中心微距拖拽,裁决词「投资环境」;
     交回失败时本次访问以 round_fail 结束)
     → round_success = 本访问终结返回主循环
```

选卡+确认链经动作工厂(`CwActionPickInvestOp`)派发;刷新圆钮点击由画面 op 内置动作执行(点画面档「按钮-整组刷新」中心,`safe_click`),刷新分支无刷后重读(零效果留证面随缺陷台账废弃拆除,生效性归重入观察对账),不进决策。

## 5. 终结与交回

| 条件 | 级别 | 交回落点 |
|---|---|---|
| 整组刷新点击 | **访问终结** | round_success 返回主循环重进 = 入口重建,重进后重观察重分类 |
| 选卡确认链派发 | **访问终结** | round_success 返回主循环重新分发(本屏身份分支链尾接 `CwScreenWaitOneOne`;结果已即时上报写入;确认未生效 = 代码 bug,overlay 残留由外循环重识别重派) |
| 名单里有认不出的格(标准化门) | 显式失败 | 名单已写进状态容器(认不出的格写标记),round_fail 交回主循环重读;闸挡的是策略器,agent 一侧照读回执 |
| 空候选/决策无有效输出 | 显式失败 | round_fail 交外循环(不发出无依据的动作) |
| 入口识别标志 miss | op FAIL | 返回主循环按当前画面重分发 |

刷新 = 唯一引入新事实的动作,结束本次访问语义 = [op-layer.md](op-layer.md) §1.4;「确认离开 = 画面终结」= [README.md](README.md) §6。

## 6. 状态上报面

- `active_env` 写入:动作落地获得链写(`kernel/cw_gain_chain.py::gain_invest_env`,
  写行署名 `GAIN_CHAIN_PRODUCER`;**写时点 = 动作执行时**——动作 op 点完确认
  立即上报,契约 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §1「用户裁定(点完即写)」、
  链式规范权威版本 = kernel/cw_gain_chain.py(原语与模块拆分);链内无效载荷拒绝 = 不写保留证据,权威版本 = kernel/cw_gain_chain.py(链式规范住模块与函数 docstring) §2.1 步 0;本屏不写游戏状态)。
- portal 效果登记:`gain_invest_env` 链内分支 → `kernel/cw_effect_inventory.py::
  register_portal_from_env`(best-effort,失败保留证据不阻塞;经济判据接登记数据归后续批)。
- 环境赠卡入席/席满溢出落位:`gain_invest_env` → `on_env_gained` 枚举 →
  `gain_character`(入席/溢出/升星链)。欢愉契约的附带条件授予不在本枚举
  (触发条件/写端/权威版本 = kernel/cw_gain_chain.py(链式规范住模块与函数 docstring) §3;
  见 §4 选卡分支申报)。
- 候选观察:底层函数 `observe_invest_env_screen` 调 `report_screen_invest_env_obs`,候选写状态容器 `invest_env_opts` 槽 +
  刷新剩余写 `env_refresh_left`(观察写端,读缺跳写;没读到卡名不写)。
- 字段语义 = cw_game_state invest_env_opts/env_refresh_left 字段注释;效果落地 = 获得链(cw_gain_chain.gain_invest_env,投资环境域例外);效果激活账本规范 = skills/sr-od-dev-currency-war/references/effect-inventory.md。

## 7. 子态与 overlay

本屏无子态、无 overlay 覆盖面。本屏分发链尾的「等待 1-1」不是本屏子态,是独立推进 op(`CwScreenWaitOneOne`)。

## 8. 守卫与防线

- 未注册环境名告警(数据缺口可见化;env_fit 走中性 fallback 不阻塞)。
- 刷新未命中暴露面 = 重进后重观察(计数未扣、预算仍在 → 状态容器 env_refresh_left 对账;零效果缺陷留证面随缺陷台账废弃拆除);画面档缺「按钮-整组刷新」→ 刷新分支 `round_fail` 显式失败、不点击,交外循环重判(坐标只从画面档来,补档即修)。
- 读缺守卫:计数读缺 = 无授权(失败安全);无帧 = 刷新链跳过。
- 台账变异窗(45s)防确认后节点行刷新窗口内的三票校验误报。
- 获得链守卫(动作落地时点,权威版本 = kernel/cw_gain_chain.py(链式规范住模块与函数 docstring)):
  portal 登记分支 best-effort 失败保留证据不阻塞(已迁链内);特邀专家(advisor)卡面
  不入席——经解锁写原语 `_unlock_experts` 写 `unlocked_experts`(顾问入商店;
  条件形态首例特邀专家:银狼含环境获得时点在场判定,未命中零写效果串空尾);
  bench 未观察/溢出位被占 = 不写保留证据不停机。
- 零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)(不做效果验证)与预算语义同 [op-layer.md](op-layer.md) §1.2;无本屏专属停机钩子([../flow/guards.md](../flow/guards.md))。

## 9. 遥测与测试面

- journal op 名 =「投资环境」(本屏身份分支链另有「等待 1-1」独立行);op 内日志 tag = `[cw-env]`(计数读数/options/chose/reason、刷新结束本次访问)。
- 测试(路径从 `sr-od-test/test/sr_od/` 起):`application/currency_war/obs/test_cw_invest_env_obs.py`(读法:归档帧逐格认不出、本赛季帧、逐格归一与同名冲突降级)、`application/currency_war/obs/test_cw_node_obs.py`(刷新次数漏读时补读)、`application/currency_war/operations/cw_screen/test_cw_screen_invest_env_observer.py`(底层函数与观察器:只读一次、认不出的格写标记、全部认不出坐标写空、上一帧已知被当帧盖掉并留证、没有对局上下文和历史图不写)、`application/currency_war/operations/cw_screen/test_cw_screen_invest_env.py`(观察节点调底层函数一次、接到状态容器;名单里有认不出的格交回重读;空候选不问策略直接失败)、`application/currency_war/operations/cw_op/test_cw_pick_invest_action.py`(点卡与确认链;目标格认不出:手动局构造拒绝、强制放行零记账、自动局末道拒单)、`application/currency_war/kernel/cw_action_report/test_pick_invest_env.py`(上报函数:守卫拒单与强制零写)、`application/currency_war/operations/test_cw_loop.py`(主循环分发上的接线)、`backend/test_screen_observer_scan.py` 与 `backend/test_screen_recognizer_scan.py`(这一屏登记的是观察器、不再有识别器)。
- game 侧知识:画面与机制(环境 = 整局增益) = [screens/货币战争-投资环境.md](../../../../../../skills/sr-od-currency-war/references/screens/货币战争-投资环境.md);环境刷新判据 = `kernel/cw_events.py` 环境帧分支 + [../skill strategy/13_pick_family.md](../skill strategy/13_pick_family.md) §1。
