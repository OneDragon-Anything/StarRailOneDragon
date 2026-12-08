# 位面简报(briefing · 货币战争-简报)

> 代码 = `operations/cw_screen/cw_screen_briefing.py::CwScreenBriefing`(两 node 直继承 `SrOperation`)。职责:开局序列第一步的简报观察收敛单 op——读词缀/三 boss/敌人难度(report 落状态容器(GameState))+ 词缀效果采集(best-effort)+ 点「下一步」。路径根 = `src/sr_od/application/currency_war/`。
> 两 node 直继承 `SrOperation`(合同 = [op-layer.md](op-layer.md) §1.1):观察 node = 画面身份门 → 调底层函数 `observe_briefing_screen` 一次(认一遍 + 上报;`analyze_screen` 在简报画面上调的也是它,见 §3)→ 首领名归一失败 = 这一轮失败,零写零上报 → 成功以后才点词缀采效果(留在观察侧)。决策动作 node = 顶部落地复查(「下一步」已发 → 标识不在 = 已离开简报 → success 结束本次访问;标识在 = 未落地重点)→ 点「下一步」→ `round_wait` 循环推进(无防御上限;`node_max_retry_times=10` 在用值仅框架异常路径消费)。

## 1. 分发判定

- 外循环阶段一身份行命中(screen = 货币战争-简报):id_mark「货币战争-简报.标识-本场对局首领」(简报独有,建档 is_precise);中断恢复的对局/开局序列重入首帧落此屏时兜底分流。
- 分发 = 阶段一身份行(单一源 = [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2;位面过渡身份行之后、投资环境身份行之前)。本屏无排他/穿透形态;「按钮-下一步」与外循环「下一步」兜底的 OCR 词形重叠由本屏身份先行接管消解(不复制外循环表)。

## 2. 画面形态声明

**空决策形态**(观察收敛单 op:入口观察 + 三字段状态容器直写 + 词缀点采 + 推进 + 结束本次访问;零策略器问询、零逻辑态账)。内嵌词缀效果采集段 = 观察面义务(点采 tooltip 不终结;画面能力面 = [README.md](README.md) §5.1)。落地复查标志 `_click_pending`(零验证形态(用户裁定:动作层不做效果验证,判效归下一帧观察):机械部分完成即结束本次访问,落地判定归下一轮复查的标识观察)。

## 3. 观察面

读屏与写状态的实现不在画面 op,在底层函数 `operations/cw_screen/cw_screen_briefing_observer.py::observe_briefing_screen`。MCP 的 `analyze_screen` 在简报画面上调的也是它(画面观察器 `BriefingObserver`):识别只有这一段,两边只是调用方不同。它做两步:

1. 认一遍 `obs/cw_briefing_obs.py::read_briefing_frame`:单帧四读,**每次进屏都重读**,无已读跳过守卫——读数一局内恒定,重读成本 = 区域 OCR,自愈首次误读。
   - 词缀:`read_affixes_with_pos`(「区域-词缀行」OCR → 名 + center;名字开头被文字认成符号或数字的图标字符去掉);
   - 位面序真值:`read_bosses`(「区域-首领行」,按画面从左到右)→ `clean_boss_names_by_lcs` 两段转换归一(boss_fit 消费端规范名);
   - 敌人难度:`read_briefing_enemy_difficulty`(「标识-敌人难度」→ `parse_enemy_difficulty`);
   - 奇遇伙伴名:`read_oddity_partner_name`(「读区-奇遇名」;只进给 agent 看的结果,状态容器不接)。
2. 上报:首领读到了名字但归一失败(任一候选两段皆不中)= 这一步不做,交回失败(规范 = op-layer.md §1.1 观察标准化门);其余情况 `report_screen_briefing_obs` 落状态容器(三闸在 report 内),再把词缀登记进效果账本。

传历史图(不是刚从游戏窗口截的)或没有对局上下文时只出读数,不写状态。给 agent 看的结果(`briefing_extras_of`)从同一份读数拼出,键集 = `BRIEFING_EXTRAS_DOC`。

词缀效果采集段 `_collect_affix_effects`(在画面 op 里,排在底层函数之后;读数都取自没点过词缀的画面):逐词缀点采(center 点击 → tooltip 弹出等待 → 截图 → `read_affix_effect`)→ 对注册表 `assets/game_data/cw_enemy/affix_effects.json` 最新(`load_affix_effects_from_file`)比对 → **新名/不一致才** `save_affix_screenshot` + 收集写回(`write_affix_effects`;写回不影响已加载视图,下轮启动生效);OCR 采不到即跳过;best-effort 失败不阻塞点「下一步」。观察 payload = `CwScreenBriefingObs`;观察上报即对账边界 = `report_screen_briefing_obs` 落状态容器(三闸在 report 内;字段语义见 §6)。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回 `cw_loop.py::CwLoop.loop` 重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无注册表动作 op——词缀效果点采(观察侧采集分支) | 画面 op 内置动作(观察 node `_collect_affix_effects`:逐词缀 center 点击采 tooltip) | 无 report(采集写端 best-effort,见 §3) | 否(点采 tooltip 不终结;采集/登记失败不阻塞推进) |
| 无动作 op——单步推进由内置动作完成 | 画面 op 内置动作(决策动作 node `act`:`round_by_find_and_click_area` 点「货币战争-简报.按钮-下一步」) | 无自上报(观察上报 = `report_screen_briefing_obs` 落状态容器,观察 node 承载) | 是(点推进即终结):`round_wait` 机械部分完成即结束本次访问循环推进,落地复查标识不在 = `round_success`(wait=`BRIEFING_SETTLE_S`)返回主循环 |

单动作 = 点「货币战争-简报.按钮-下一步」(`round_by_find_and_click_area`,success_wait=2)。交互时序:识别标志(本场对局首领)出现后 ~1s 动画完结为可点稳定时机(用户口述);固定时长完成承诺在出口等待(`BRIEFING_SETTLE_S`,常量单一源 = `operations/cw_screen/cw_flow_const.py`),点击本身无前缓冲。无已知交互陷阱。

## 5. 终结与交回

- 点「下一步」已发 → `round_wait`(机械部分完成即结束本次访问,零验证:不读屏判「是否已转移」)。
- 落地复查(`_click_pending` 在):标识不在 = 已离开简报 → `round_success(wait=BRIEFING_SETTLE_S)` 返回主循环(等待 = 识别标志出现后约 1s 动画完结的口径,用户口述);标识在 = 点击未落地 → 重点(`round_wait` 循环推进,无防御上限)。
- 首发标识 miss(中断恢复的对局/序列中后段首帧形态)→ `round_fail('非简报屏')` 交编排壳按步分流。

## 6. 状态上报面

状态容器直写(`report_screen_briefing_obs`,三字段统一写语义;obs = `CwScreenBriefingObs`(`on_screen`/`enemy_affixes`/`plane_bosses`/`enemy_difficulty`/`screen`,住 `kernel/cw_screen_report/briefing.py`);session 份停用,gs 单一源)。三字段同口径:**读到非空恒覆写,读空跳过写**——读缺=跳过写项目口径(瞬时 OCR 失手不擦同局已读真值);三读数一局内恒定,覆写无信息损失;跨局残留由每局状态容器开局新建、局终整体丢弃挡死,不靠本写点清场:

- `gs.enemy_affixes` → mechanics_fit;
- `gs.plane_bosses`:语义 = 位面序真值(boss_fit 消费端规范名,经 `clean_boss_names_by_lcs` 两段转换归一;任一候选转换失败 = 观察失败,round_fail 不写不上报返回主循环重新观察,规范 = op-layer.md §1.1 观察标准化门);
- `gs.enemy_difficulty`:恒稳开局基线(逐帧敌方难度读数真读到达即覆盖)。

词缀效果采集留在画面 op 的观察侧,排在读数之后:每次进屏重读重采,点采对注册表 `assets/game_data/cw_enemy/affix_effects.json` 比对自身幂等(一致即跳过,无重复收集)。词缀的运行时登记在底层函数的上报一步:`kernel/cw_affix_effects.py::register_affixes_from_names`(命中结构化注册才入账本;best-effort)。无落地登记件(三字段状态容器直写 = 观察写端,非动作发出登记)。

## 7. 子态与 overlay

无子态。词缀 tooltip 为点采副产物(词缀条上方,切换不关旧);本屏无已知 overlay 覆盖面。

## 8. 守卫与防线

`node_max_retry_times=10` 在用值仅框架异常路径消费;点采对注册表比对自身幂等(复查轮重复点采无重复收集);采集/登记/首领读空全部 best-effort 或可见化(首领空读日志与读得覆写可区分),零停机钩子。

## 9. 遥测与测试面

- journal op 名 = 「位面简报」;日志前缀全集:`[cw-flow-briefing]`(act 落地复查 1 行)+ `[cw-briefing]`(词缀效果采集与账本登记,宿主 = `operations/cw_screen/cw_screen_briefing.py`)+ `[cw][briefing]` / `[cw!][briefing]`(新词条注册 / 垃圾值拒写 / 与已有读数不一致时不覆盖 / boss 名两段归一失败,宿主 = `obs/cw_briefing_obs.py`);观察三读数日志(「简报词缀读得(观察)」/「简报首领读得(位面序…)」/「简报首领未读到…」/「简报敌人难度读得(观察)」)及 boss 两段归一失败 warning(「简报首领 boss 名两段归一失败…」,观察失败不写不上报返回主循环重新识别画面)无前缀,检索键 = journal op 名 + 日志文本。
- 测试(都在 `sr-od-test/test/sr_od/application/currency_war/` 下):`operations/cw_screen/test_cw_screen_briefing.py`(观察节点:先读、后采效果;归一失败一下都不点)、`operations/cw_screen/test_cw_screen_briefing_observer.py`(底层函数与观察器:只读一次、归一失败零写、没有对局上下文不写)、`obs/test_cw_briefing_obs.py`(读法,归档帧)、`operations/test_cw_entry_start.py`(入口链上的接线)。
- game 侧知识:首领出现后约 1s 动画完结、可点「下一步」(用户口述);画面档 = `assets/game_data/screen_info/currency_war_briefing.yml`。
