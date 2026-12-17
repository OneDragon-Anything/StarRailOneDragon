# 压在备战上的商店面板收回(prep_panel_close · 货币战争-备战-开拓商店 / 货币战争-备战-黑市商店)

> 代码 = `operations/cw_screen/cw_screen_pioneer_shop_close.py::CwScreenPioneerShopClose`、`operations/cw_screen/cw_unlock_train_shop.py::CwUnlockTrainShop`(agent 侧的首开解锁机械操作)、`operations/cw_screen/cw_screen_black_market_close.py::CwScreenBlackMarketClose`。职责:主循环认出压在备战界面上的商店面板时,先把面板收回、结束本次访问,下一帧回备战分支。路径根 = `src/sr_od/application/currency_war/`。

两个面板的共同点:面板在时备战界面已经在底下,但点击落不到备战界面上(开拓商店面板的遮罩吃点击、锁住出战钮;黑市商店面板盖住棋盘上半部),备战 op 在它上面跑不了——所以它们不算备战,主循环按画面身份派本篇两个 op。

## 1. 分发判定

- 阶段一身份分发(两画面都登记在 `kernel/cw_dispatch_tables.py::CW_DISPATCH_SCREENS`;分发结构 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2):
  - 「货币战争-备战-开拓商店」(开拓银轨凑够两人时游戏自动弹出一次)→ 链形分支(先解锁、拒绝即收店):先派 `operations/cw_screen/cw_unlock_train_shop.py::CwUnlockTrainShop`,journal 名「开拓商店解锁」——展示卡形态(首开空池锁住态,徽记不渲染)只有解锁一条路,只有一种选择的直接写死;它自己认面板形态,非展示卡形态带原因拒绝,拒绝或解锁未生效 → 接派 `CwScreenPioneerShopClose`(journal 名「开拓商店收起」);解锁成功后面板已是四槽形态,下一帧照常走收店;
  - 「货币战争-备战-黑市商店」(翡翠在场上时每进一个新节点自动弹出)→ `CwScreenBlackMarketClose`,journal 名「黑市商店关闭」。
- 「开拓商店收起」「黑市商店关闭」两个 journal 名都在 `FAIL_STREAK_NON_CLEARING_JOURNALS`(清理型:收回面板不改变对局内容,成功不清连续失败计数窗);「开拓商店解锁」成功 = 面板解锁回四槽形态(领取免费的展示卡),是推进型,不入表。op 失败 → 外循环 `on_fail_retry` 重试,连续失败达 `OP_FAIL_REDISPATCH_LIMIT` 停局;开拓商店链两 dispatch 传同一 chain_key「开拓商店链」归组计数,解锁连续点不开(认不出形态、点击没生效)与收店连续失败达上限才停局。
- 画面档:`currency_war_battle_prep_pioneer_shop.yml`(识别标志「标识-开拓商店」)、`cw_prep_black_market.yml`(识别标志 黑市主理人 / 招牌商品 / 轮换商品)。

## 2. 画面形态声明

**空决策形态**(不问策略器)。单 node、`round_wait` 循环推进,每轮三步:

1. 落地复查:面板标题(开拓商店 =「标识-开拓商店」;黑市 =「标识-黑市主理人标题」)不在 → 面板已收起,`round_success` 结束本次访问(一次没点标题就不在 = 派发后画面已切走,同样算结束);
2. 点击计数已到 `MAX_CLICKS` → `round_fail`,状态文案「…点了 N 次…仍在(关不掉)」——框架的「点击恒成功但面板恒不消失」是 `round_wait` 无界,本 op 自设封顶;
3. 点一次 → `round_wait(1.5)`,下一轮复查。

两个 op 的点击动作不同:

| op | 点击 | 动作本体 |
|---|---|---|
| `CwScreenPioneerShopClose` | 画面左缘的开拓银轨徽记(钉在羁绊列表「开拓银轨」那一行旁边,纵向位置随它排第几行而变;带内模板定位) | 委托同文件的模块级函数 `toggle_pioneer_shop_panel(ctx, screen_name=开拓商店)`:搜索带内模板命中以后,在命中位做一次微距拖拽(徽记在部分局面下不认静态点击;手势同 `CwCapsuleDragClick`,横移 `BADGE_DRAG_MOVE_PX` 像素、耗时 `BADGE_DRAG_DURATION_S` 秒);agent 手动局收店也调本画面 op。它失败(徽记不在场)→ 本 op `round_fail`,状态文案带它的状态 |
| `CwScreenBlackMarketClose` | 「货币战争-备战-黑市商店.区域-空白关闭」中心(纯定位区) | `round_by_find_and_click_area` |

开拓商店的**首开空池锁住态**(面板无关闭钮、徽记不渲染,只有点中央的展示卡才解锁)由主循环先派机械操作 `CwUnlockTrainShop`(点中央展示卡,展示卡免费、点它即解锁,解锁回四槽形态;agent 手动局调同一个 op),本 op 只在四槽形态被派;解锁连续点不开(认不出形态、点击没生效)与收店连续失败达上限才停局(见 §1)。

**agent 侧的首开解锁**(机械操作 `operations/cw_screen/cw_unlock_train_shop.py::CwUnlockTrainShop`;不进注册表,不记账、不写回执):单 node、`round_wait` 循环。入口认画面、认面板形态(调 `obs/cw_trainshop_obs.py::read_trainshop_panel`,不自写判据):四槽形态拒绝、零点击(展示卡的位置上是第 3 槽商品),展示卡形态才在读数 `showcase_card` 的坐标上点一下;点完只复查、不重点:徽记出现或面板变成四槽形态即成功,复查满 `MAX_VERIFY_ROUNDS` 次仍没有证据就 `round_fail`。两处读屏归 screen-op.md §2 读屏例外的第③类(标志判定、落地复查位),不新增登记条目。一条龙主循环遇展示卡形态也派本 op(先解锁、拒绝即收店;分发见 `operations/cw_loop.py` 的开拓商店分支)。

sim 不建模这两个面板(后端画面身份不会答出这两屏),两个 op 在 sim 不可达。

## 3. 观察面

无 report 接口、零 GameState 写端:只判面板标题在不在。

## 4. 动作面

无动作 op:收回动作由画面 op 内置(见 §2 表)。agent 侧另有机械操作 `CwUnlockTrainShop`(首开解锁,见 §2)。

## 5. 终结与交回

面板标题消失 → `success` 结束本次访问,返回主循环重新识别画面(下一帧 = 备战家族画面 → 备战分支;或战后自动展开的金币商店 → 商店访问路径)。

## 6. 状态上报面

无。

## 7. 子态与 overlay

本 op 自身即面板处理件;底层屏返回主循环重新判定。

## 8. 守卫与防线

点击次数封顶 `MAX_CLICKS`(见 §2);外环连续失败上限(见 §1)。`CwUnlockTrainShop` 的守卫:入口四槽形态拒绝(防把第 3 槽商品当展示卡买下)、复查封顶 `MAX_VERIFY_ROUNDS`、单次点击不重试(面板变了以后再点就是买商品)。`node_max_retry_times` 只消费框架异常路径。

## 9. 遥测与测试面

- journal op 名 = 「开拓商店收起」/「黑市商店关闭」;frame_tag = `overlay_pioneer_shop` / `overlay_black_market`。
- 测试:`sr-od-test/test/sr_od/application/currency_war/operations/cw_screen/test_cw_screen_pioneer_shop_close.py`、`…/test_cw_unlock_train_shop.py`、`…/test_cw_screen_black_market_close.py`(harness 剧本:点一次面板消失 / 进来时面板已不在 / 点不到徽记 / 点满仍在);分发 = `…/operations/test_cw_loop_prep_claim.py`。
- 画面知识与玩家操作 = 玩家 skill `sr-od-currency-war` 的画面文档(货币战争-备战-开拓商店 / 货币战争-备战-黑市商店)。
