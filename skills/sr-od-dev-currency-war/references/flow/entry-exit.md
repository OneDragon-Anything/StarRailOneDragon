# 入口链与退出链(entry-exit)

> 组件 = `currency_war_app.py` + `operations/cw_entry/`(app/enter/start/exit)+ `sr_od/operations/back_to_normal_world_plus.py`。路径根 = `src/sr_od/application/currency_war/`;代码定位一律用 `文件::符号名`。对局内循环见 [loop.md](loop.md)。

## 1. 入口链(大世界 → 大厅 → 备战)

```
CurrencyWarApp(app 四节点)
  _enter_lobby:弹窗守卫 → 暂停面板恢复预检 → 大厅 id_mark/对局屏判定(已在则跳过)→ CwEntryEnter
  _start_match:恢复预检 → 对局屏判定 → CwEntryStart
  _run_loop:CwLoop(对局内,见 loop.md)
  _exit_cleanup:交接节点(loop 结束把「该退出但还没退」的状态移交 exit 处置,见 §4)
CwEntryEnter.wait_lobby(node_max_retry_times,值见代码):弹窗守卫 → 大厅识别标志 →
  前往参与 → 点空白关弹窗 → 公告轮播 → F 交互进大厅
CwEntryStart.click_start(node_max_retry_times 缺省)
  → advance_to_prep(node_max_retry_times,值见代码):认出备战画面(`CwEntryStart._at_prep`,框架画面判定,清单 = 备战家族 + 压在备战上的「奇遇介绍」浮层;浮层的关闭归主循环备战 op 的入口清场)→ 弹窗守卫 →
  大厅残留逃逸 → 挂起局入口两屏点名委托(见 §3 处置路径) → 前进按钮分支序(难度确认/
  模式选择/简报/继续进度/投资环境/投资策略/教程叠层)→ 兜底 retry
```

- **新局确凿信号三屏(难度确认/模式选择/简报)= 弃置判定每链一次**:三屏只在无保存局的新局路径出现,是同一条路径上的三个备选「新局开始」信号;`_discard_stale_once` 的去重闩在首个信号处置位(无论当时有无残留可丢——要丢的只有进链前就在的上一局残留,首个信号一次判尽),后续信号的 `_establish_match_once` 对已在容器幂等直过。本链自建的容器不得被下一信号当成「上一局残留」弃掉重建:职级(难度确认屏读存、建容器时吸收进容器)会随被弃容器丢失,重建容器的开局种子行还会挂到被弃容器的 run 号下(一局双档案)。本局 run 在容器第一行写入之前铸好(段序与归属 token 见 [journal.md](../journal.md) §10)。

## 2. 弹窗守卫族(注册表 `ENTRY_POPUP_GUARDS` + 统一入口 `try_handle_entry_popups`,`cw_entry_start.py`)

弹窗守卫在 5 个调用位置各插入一行调用(app `_enter_lobby`/app 交接节点 `_exit_cleanup`/`CwEntryEnter.wait_lobby`/`CwEntryStart.click_start`/`CwEntryStart.advance_to_prep`);识别→动作→具名 retry 的参数住在注册表数据行(`EntryPopupGuardSpec`),元组顺序 = 调用位置执行序(supply 在 detail 族前,领取优先;积分奖励殿后,触发场景是局末自动弹与入口链途中弹窗无同帧叠加路径;序位机械防线 = 测试仓守卫序位测试,元组重排即红)。守卫参数值(识别阈值/等待时长)见代码注册表行:

| 注册表项 | 识别(同帧命中全部 id_mark) | 动作 | 返回 |
|---|---|---|---|
| `_TRAIN_SUPPLY_GUARD` | 单个 id_mark `标识-列车补给` | 点 `点击领取今日补给`(领取语义,无 X 钮;画面「列车补给」是各玩法共用的画面档) | `round_retry('列车补给领取中')` |
| `_JADE_DETAIL_GUARD` | `标识-星琼标题` + `标识-稀有货币` | 点 `按钮-关闭X` | `round_retry('星琼详情弹窗关闭中')` |
| `_STAR_BADGE_GUARD` | `标识-套组标题` + `标识-合成公式` | 点 `按钮-关闭` | `round_retry('星徽详情弹窗关闭中')` |
| `_POINT_REWARD_GUARD` | 单个 id_mark `标识-积分奖励` | 点 `按钮-一键领取` → 领后点 `按钮-关闭`(两段动作,「领后关闭」) | `round_retry('积分奖励领取中')` |

- **插入位置序位**:守卫列位于各节点一切既有分支之前(模态弹窗盖住画面时背景 id_mark 全部不可命中,守卫不处理的话兜底分支会白白消耗节点重试预算);`advance_to_prep` 内先于一切状态分支,且守卫轮不消耗 `_advance_steps` 推进预算。
- **返回语义**:守卫一律 `round_retry`(计入 `node_max_retry_times`),禁 `round_wait`(框架对 WAIT 不计 retry 且归零计数 → 无界空转);守卫×领取交替循环每圈耗 2 次预算,任一节点预算内具名 FAIL。
- **两段动作(领后关闭)**:规格字段 `post_action_area_name` 非 None 时,主动作(领取)点击后取新帧再点第二段目标;领完弹窗自关或留关两种形态都由守卫循环重识别收敛(第二段点击落空无害,识别标志持续命中期间逐轮重清)。
- **对局屏白名单口径**:`cw_screen_state.LOBBY_STATE_SCREENS` 显式排除入口链可达的非对局屏;带 `货币战争-` 前缀的新建档屏默认进对局屏集,入口链可达的弹窗/奖励页漏排除 = 误判「已在对局中」跳过 enter(由测试钉死)。

## 3. 退出链(返回大世界 × 对局退出)

`CwEntryExit` 现役生产消费点(三处):

1. app 启动预检恢复链(`currency_war_app.py` `_recover_if_paused`:上局残留战斗暂停面板 → 退局链回大厅;自有残留恢复,非人为介入);
2. 回大世界链(`sr_od/operations/back_to_normal_world_plus.py`:任意画面 → 普通大世界的通用兜底,对局中画面委托 `CwEntryExit`);
3. app 交接节点(`currency_war_app.py::CurrencyWarApp._exit_cleanup`:loop 两交接出口的承接,见 §4)。

三层结构(消费点②的展开形态;①③直接调 `CwEntryExit` 同一入口):

```
BackToNormalWorldPlus(sr_od/operations/back_to_normal_world_plus.py)
   职责:任意画面 → 普通大世界的通用兜底。逐帧认画面分支:
   货币战争-大厅 → 点右上角关闭;对局中画面 → 委托 CwEntryExit;
     └─ CwEntryExit(cw_entry/cw_entry_exit.py)
        职责:退出对局调度器——只做画面识别与分发,不内联画面处理
          └─ 委托 CwLoop(stop_at_prep=True)
             职责:对局内画面统一处理器——处理到可交还备战态即停机交还
             (PREP_DIRECT_EXIT_SCREENS)
```

**route⑤(默认委托分支)的定位 = 退出流程借用的清理手段,不是所有权反转**:交接契约保证 exit 被调用时画面 ∈ {大厅,A 类备战态,战斗/暂停态,其余对局中画面(仅异常交接场景)};异常交接场景下 route⑤ 的委托 loop(`CwLoop(stop_at_prep=True)`)仍是「把任意对局中画面清理到备战态」的现成能力(loop 停机位常开语义既有),不构成所有权反转——所有权在 app 编排层(§4)。清理语义如实申报:**清理 = 把画面处理到可安全交还退出的备战态,期间按正常流程继续跑(含战斗),不是立即放弃**。委托实例构造参数 `cleanup_delegate=True`(route⑤ 构造点 `cw_entry_exit.py::CwEntryExit.delegate_loop`):防线耗尽维持 `round_fail`(现状语义),由 exit 节点重试承接——委托实例失败计数从零重算,耗尽出口若翻成交接 success 会让 exit 误判清理完成、残局遗留且账面成功(静默失败)。残局面申报:委托清理覆盖 loop 分发表已知分支;分发表外画面(未建档浮层)委托耗尽 → exit fail → app 失败收尾 → 残局由下次启动预检兜底——显式接受,非静默。

对局中画面判定单一源 = `cw_screen_state.get_in_match_screen_name`(建档全集:「货币战争-」前缀 − `LOBBY_STATE_SCREENS` 大厅态白名单)。新对局画面建档即自动进入识别与委托域,无需登记任何清单。

**退出路由分发序(CwEntryExit.route,判定序即优先序)**:

| 序 | 判定 | 去向 |
|---|---|---|
| ① | 全集建档识别 → 屏名 | None 走⑥ |
| ② | 屏名 ∈ `ROUTE_BY_SCREEN`(退出过程画面:中断挑战弹窗/结算/结算-终局/结算-通关-战果/挑战失败/结算-对局详情/结算-战报) | 跳对应退出链节点 |
| ③ | 屏名 ∈ `PREP_DIRECT_EXIT_SCREENS`(={备战, 备战-免战, 备战-茶歇预告, 备战-茶歇锁定})**且合成确认浮层不在场**(判定 = `cw_screen_state.is_exit_safe_prep_frame`);浮层在场的备战帧不满足 → 落⑤委托,由 `CwScreenPrep` 的优先分支先处置浮层,下一帧再交回 | 备战退局发起(点门形图标;两个出战钮形态变体与无出战钮的茶歇锁定态复用备战档纯定位区;入表判据 = 归档帧左上门形退出图标在场且与备战帧同位同一) |
| ④ | 认「货币战争-大厅」白名单 | 大厅确认(op 成功终点) |
| ④b | 认挂起对局入口两屏白名单(模式选择-进行中/结束结算确认;屏级显式点名,模块常量 `MODE_ONGOING_SCREEN`/`GIVEUP_CONFIRM_SCREEN`) | 处置路径:模式选择放弃挂起局 / 结束结算确认放弃(放弃不续跑,语义见 CwEntryExit docstring);下半段(挑战失败→详情→战报→大厅)复用既有节点零复制 |
| ⑤ | 屏名非 None 且未命中②③④④b = **默认委托**(例外:结算演出页〔已建档〕不落委托——路由在查表之前多一条只等,每轮固定等 3 秒,计入路由节点的重试预算;委托的对局循环会点空白加速,演出页只等它放完) | 委托对局循环(零特判;敌人信息浮层等清理型浮层由委托的 loop 经阶段一身份分发派对应画面 op——敌人信息浮层的独立 op = `CwScreenEnemyInfo`(1+N 无策略段),内联特判已清偿,义务登记见待跟进事项文件「敌人信息浮层建画面 op」条) |
| ⑥ | 屏名 None(未建档/过渡帧) | 认不出画面的那一轮先读一句提示(只读不点):「货币战争-结算.提示-点击空白加速」(`round_by_find_area`,`crop_first=True`)——读得到 = 结算开场动画没放完(识别标志还没全出来的更早几帧;演出页本体在只等分支,这里只剩它的兜底),只等不点、把已累计的「认不出」计数清零(提示在场等于知道自己在哪),1.5 秒后再认;读不到才计数:每 1.5 秒一轮,连续 `BATTLE_STREAK_ENTER` 次认不出 → 「战斗中点右上X」节点兜底关闭。节点每轮**先认画面**:只认路由有去处的画面(对局中画面名单 + 「货币战争-大厅」,常量 `BATTLE_X_OWN_SCREENS` 里的战斗/战斗暂停两个自家画面除外——认出也按认不出处理,不回头不计数);认出则不点、返回成功并回「画面路由」重新分发(状态 `ST_SCREEN_RECOGNIZED`),连续 `BATTLE_X_RECOGNIZED_REPEAT_LIMIT` 次认出同一画面则判失败(路由对该画面无力,失败优于空转);认不出才检查画面是否静止(连续同帧逐像素不变则提前判失败,常量 `BATTLE_X_DEAD_CLICK_LIMIT`)、再点右上角 X |

- ④b 与④同构:两屏在 `LOBBY_STATE_SCREENS` 白名单内(入口链可达非对局屏),对 `get_in_match_screen_name` 不可见,须屏级显式点名(`get_match_screen_name` = 全 id_mark AND 双锚);不进 `ROUTE_BY_SCREEN`(该表只收对局中屏)。三个消费点同防线:route ④b / `CwEntryStart.advance_to_prep` 挂起分支 / `BackToNormalWorldPlus.check_screen` 挂起分支——后两者命中即委托 CwEntryExit,处置回大厅由 CwEntryStart 的重入旗标短路(点开始重开,不走残留逃逸弯路)。

- ③⑤的判据基础是「识别屏名」,不依赖任何 id_mark 子集判定:id_mark 子集会穿透浮层误判(引导态下底层 id_mark 可见 ≠ 可退出,引导态游戏禁用退出图标 → 点击无响应死循环)。
- `ROUTE_BY_SCREEN` 本义 = 可走退出流程后续节点的画面分发表;表外画面默认委托(⑤),缺项无害化——新画面建档即被⑤覆盖,表不膨胀。
- **A 类名单与停机位同源契约**:`PREP_DIRECT_EXIT_SCREENS` 被两处共用、禁各自另写:路由③(判定直接退出)+ `CwLoop` stop_at_prep 停机位。两处都经 `cw_screen_state.is_exit_safe_prep_frame` 判定 = 屏名 ∈ A 类名单 **且合成确认浮层不在场**(浮层在场的备战帧是全局模态,点门形图标会被游戏吞掉;A 类名单本身不动)。两侧判定恒一致 ⇒ 委托后对局循环处理浮层到 A 类态立即交还。停机位语义 = 可安全交还退出的备战态(含免战、茶歇预告两个出战钮形态变体,和无出战钮的茶歇锁定态——在幕后茶歇页点「返回备战界面」后的备战形态,门形图标同位同样,举证帧 `货币战争-备战-茶歇锁定/返回备战子态`),与主循环阶段二的备战认领(`CwOperation.current_prep_screen`,框架认画面:画面身份是备战家族或压着奇遇介绍浮层的备战即认领,认领后浮层交给备战 op 的入口处置)是**两种语义**:停机位多一条「合成确认浮层不在场」,禁与认领判定混用。
- 分发反转(默认委托 + 穷举归档)治的是「识别结果被手工清单丢弃」的结构病;反转后识别、分类、处理三段各自单一源,新画面建档即全覆盖。

## 4. 交接节点(app 编排层的 loop→exit 交接)

loop 的退出触发(正常完成/节点出错过多/非 debug 停点弃局)都以 `round_success` 出口交接(出口总表见 loop.md §6;出口文本常量 = `cw_loop.py` 模块级 `STATUS_LOBBY_DONE`/`STATUS_HANDOFF_PREFIX`,单一源)。交接动作挂在 app 节点链末端(`currency_war_app.py::CurrencyWarApp._exit_cleanup`),不在 loop 内联调用 exit——所有权表达归编排层:app 是单局生命周期主人,loop/exit 都是被它调度的 op。两 op 的引用方向保持单向:exit 可构造 loop(route⑤ 委托清理,见 §3);**loop 不 import exit**——「loop 交 exit」的语义由 app 节点链表达,loop 侧零退出依赖。

- **三形态判定**,载体 = `self._previous_round_result.status`(框架在节点转移时写入;带动态后缀的结束文本不能走节点边文本全等,故读上一轮结果对象):大厅完成 → exit 大厅确认形态(幂等确认,无弹窗压制时近 no-op);异常交接(前缀命中;来源 = loop 防线耗尽与非 debug 停点弃局的交接出口)→ exit 清场退局形态(exit 自按当前画面路由:备战态点退出图标/战斗态走退局流程/其余 route⑤ 委托清理,exit 不区分形态传参;非 debug 停点经此弃局回大厅,重开由下一次 app 运行承载);其余(max_rounds 停备战留局采样,仅 is_debug=True / 开局失败-中断〔假局守卫,已在大厅且对局状态已清〕)→ 跳过退出直接结束。loop fail(看门狗/框架超时/未捕获/未知兜底)不经本节点,走 app 失败收尾现状语义(残局下次启动预检兜底)。
- **两段式**:弹窗守卫段(复用进局链注册表统一入口 `try_handle_entry_popups`,清掉局末自动弹、会压住 exit 识别的弹窗——不守卫则 exit 识别全落空)→ exit 调用段。
- **收尾清理**:两交接形态 exit 成功后置 `ctx.cw_match=None`(兜底清理点,分层清理口径的 app 层,幂等;同进程下一局 `CwLoop.handle_init` 兜底建判据 `ctx.cw_match is None` 的前提)。exit 调用失败或守卫预算耗尽 → 本节点 fail → 无出边 → app 失败收尾(与硬失败同型,残局可见非静默)。
