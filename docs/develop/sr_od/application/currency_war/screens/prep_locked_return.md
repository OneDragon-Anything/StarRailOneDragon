# 备战暗色锁定返回(prep_locked_return · 策略锁定/遭遇锁定/主角锁定/茶歇锁定四画面档 + 补给锁定)

> 代码 = `operations/cw_screen/cw_screen_prep_locked_return.py::CwScreenPrepLockedReturn`。职责:备战「锁定」子态族的一次访问——点右上「返回XX」按钮回对应页面结束本次访问。一份 op 类服务整个锁定族,分发处传命中的那对(带参构造,先例 = `cw_screen_battle_wait.py::CwScreenBattleWait`)。四个暗色锁定画面档走阶段一身份分发,对照表 = `cw_loop.py::_LOCK_RETURN_AREAS`;补给锁定走阶段二,派发对 = (`货币战争-备战-补给锁定`,按钮-返回补给阶段),见 §1。路径根 = `src/sr_od/application/currency_war/`。

## 1. 分发判定

- 阶段一身份分发(旧外循环分支编号已停用):四画面档参数化,识别标志对 = 策略锁定 →(`货币战争-备战-策略锁定`.按钮-返回投资策略选择)/ 遭遇锁定 →(`货币战争-备战-遭遇锁定`.按钮-返回遭遇选择)/ 主角锁定 →(`货币战争-备战-主角锁定`.按钮-返回主角选择)/ 茶歇锁定 →(`货币战争-备战-茶歇锁定`.按钮-返回幕后茶歇);命中哪对传哪对(`cw_loop.py::_LOCK_RETURN_AREAS`,锁定族同一分支带参派发)。判据(用户口述的暗色态通用规则):暗色态判别识别标志 = 右上操作按钮。建档 = `currency_war_prep_strategy_lock.yml` / `currency_war_prep_encounter_lock.yml` / `cw_prep_protagonist_lock.yml` / `currency_war_prep_tea_lock.yml`。
- **备战身份与锁定态互斥**(框架 `is_target_screen` 只有「识别标志全中」一种判定,没有排除标志):备战画面档的识别标志含右上角「数据银行」「数据统计」两个图标模板,锁定态上这两个图标被返回钮盖掉,所以锁定态帧不会被认成备战。五档一致(茶歇锁定同样盖掉图标)。`analyze_screen` 这类不限定画面清单的识别,按画面加载顺序取第一个全中的画面档,备战排在前——所以互斥只能靠识别标志本身成立,不能靠顺序。
- **补给锁定(`currency_war_prep_supply_lock.yml`,识别标志 = 按钮-返回补给阶段 ∧ 标识-备战阶段)走阶段二**:带「返回补给阶段」钮的帧不都要回补给画面,判据单一源 = `obs/cw_observation.py::supply_divert_needed`(节点序列当前节点是补给节点 ∧ 对局状态里补给没选过才算要回)。要回 → 阶段二不认领,落到阶段二之后的锁定分支,以(`货币战争-备战-补给锁定`,按钮-返回补给阶段)派本 op;不要回(补给已选过,游戏已回备战、出战才完成节点)→ 加进备战认领的额外画面清单,当备战派 `CwScreenPrep`。它不在 `_LOCK_RETURN_AREAS` 和分发清单里:那两处只表达「认出画面 = 要回去」,补给锁定多一步判断。`CwScreenPrep` 内部对同一判据另有一道分流查(备战 op 被直接派到这种帧时的处置,与 a 查对策略锁定画面的关系一致)。

## 2. 画面形态声明

**空决策形态**(纯推进:不问策略器,只做固定的观察与推进动作)。两 node 直继承 `SrOperation`(观察 node + 决策动作 node 两个运行节点,合同 = [op-layer.md](op-layer.md) §1.1;画面档/入口识别标志经构造参数覆写,**构造两形态**:area 标志形态 = 默认形态,生产在用——分发恒传具体标志(`cw_loop.py::_LOCK_RETURN_AREAS` 逐屏带参派发);空 area 构造 = 免标志形态,休眠变体、在用代码零调用点):观察 node = 入口识别标志门(构造传入的返回按钮,与分发判定同源同参;miss = round_fail 返回主循环重新判定;免标志形态恒过——缺省缺位语义)+ obs{on_screen} 挂实例属性;决策动作 node = 顶部落地复查(落地复查 = 动作发出后下一轮检查上一动作是否已生效——画面标志消失;下同。推进已发 → 标志不在 = 已离开本画面 → success 结束本次访问;免标志形态无「已离开」观察信号,复查不可达)→ 点返回按钮单次推进 → 标志形态 `round_wait` 循环推进(无防御上限;`node_max_retry_times=2` 在用值仅框架异常路径消费),免标志形态发出即 `round_success` 终结(原无验效出口,有界性归外循环重派/分发)。空决策形态无 report 接口。

## 3. 观察面

轻观察:观察 node = `entry_ok` area 标志原语(构造传入的返回按钮,入口与点击同标志)→ obs = `CwScreenPrepLockedReturnObs`(`on_screen`/`screen`,位于 `kernel/cw_screen_report/prep_locked_return.py`;无 report 接口)。零 GameState 写端——暗色态下 gold/牌面不可信,不读不写。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回主循环 `cw_loop.py::CwLoop.loop` 重新识别画面并重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无动作 op——单步推进由画面 op 内置动作完成(`progress_once`:点「返回XX」按钮,各档自己的返回钮) | 画面 op 内置动作(内置动作 = 画面 op 内部代码直接执行的固定动作,不经动作注册表派发;`progress_once`,`round_by_find_and_click_area` 点返回按钮 + success_wait=1.5) | 无 report 接口(推进型规范形态,[op-layer.md](op-layer.md) §3) | 是(标志形态 = 落地复查结束本次访问:点返回 → `round_wait` 重入,构造传入的返回按钮标志不在 = 已离开本画面 → `round_success` 结束本次访问;推进未落地 = `round_fail` 结束本次访问;免标志形态 = 发出即 `round_success` 结束本次访问,休眠变体)(见 §5) |

`progress_once` = `round_by_find_and_click_area(self._screen_name, self._entry_area, success_wait=1.5)`(点返回按钮后等转场动画再结束本次访问裁决)。目标 = 回各档对应页面(策略选择 / 遭遇节点 / 主角选择 / 幕后茶歇),后续由阶段一身份分发接管。

## 5. 终结与交回

| 出口条件 | 级别 | 交回落点 |
|---|---|---|
| 入口识别标志门 miss(首发 miss = 误分发/过渡帧) | 显式失败 | `round_fail` 返回主循环重新判定(「下一帧重判」是外循环职责) |
| 推进未落地(`progress_once` False:返回按钮查找/点击未成功) | 显式失败 | `round_fail` 返回主循环(如实结束本次访问,不静默续推) |
| 标志形态:推进已发 → 复查标志 miss = 已离开本画面 | 画面终结 | `round_success` 返回主循环(落地复查出口) |
| 免标志形态:推进已发即结束本次访问(休眠变体,在用代码零调用点) | 画面终结 | `round_success` 即刻结束本次访问(无「已离开」观察信号,发出即终结;有界性归外循环重派/分发) |

落点 = 各档对应页面(策略选择 / 遭遇节点 / 主角选择 / 幕后茶歇),由阶段一身份分发接管。标志形态循环无防御上限。

## 6. 状态上报面

无:零逻辑态直写、零落地登记件。

## 7. 子态与 overlay

本 op 自身即子态处理件(暗色蒙层是备战画面的覆盖态,无独立底层屏);返回后 overlay 分支接管。茶歇锁定态例外:它没有暗色蒙层,是备战画面本体(在幕后茶歇页点「返回备战界面」后的形态,没有出战钮);返回后由「货币战争-幕后茶歇」画面 op 接管。

## 8. 守卫与防线

`node_max_retry_times=2` 在用值仅框架异常路径消费;无停机钩子/失配告警面(细则 = [../flow/guards.md](../flow/guards.md))。

## 9. 遥测与测试面

- journal op 名 = 「备战暗色锁定」;frame_tag = `overlay_lock`(dispatch 包装,on_result 闭包记录命中画面档)。测试:op 行为 = `sr-od-test/test/sr_od/application/currency_war/operations/cw_screen/test_cw_screen_prep_locked_return.py`(三种锁定帧各点一次返回钮后离开);四画面档的主循环接线 = `.../operations/test_cw_loop.py::TestDispatchNewScreens`;补给锁定的两路分流 = `.../operations/test_cw_loop_prep_claim.py`;锁定态不被认成备战 = `sr-od-test/test/sr_od/screen_state/test_get_match_screen_name/test_id_mark.py`(撞车检查,无豁免)。

## 开放设计注

- 主角锁定没有归档帧,「锁定态不被认成备战」在它上面没有实测,按同族形态推定。
