# 养成 op 总清单与编排(cultivation-ops)

角色养成各线已建成的 operation 总表、跨线编排口径与消耗授权纪律。
各线的游戏内交互与单线细节:等级线
[character-enhancement.md](character-enhancement.md) / 行迹线
[trace-enhancement.md](trace-enhancement.md) / 光锥线
[light-cone-enhancement.md](light-cone-enhancement.md) / 遗器线
[relic-enhancement.md](relic-enhancement.md)。

## 目录

- §1 调用方式与前置链
- §2 op 总清单
- §3 缺料手动刷取 op(全文): 3.1. FarmLightConeMaterialOp(花萼跳转手动刷) / 3.2. ChallengeEchoOfWarByName(周本手动刷) / 3.3. UseTrailblazePowerByName(按名字刷本)
- §4 缺料编排顺位(跨线通用)
- §5 授权纪律(汇总)
- §6 未来 op 建议(按价值排序)

## 1. 调用方式与前置链

- 全部经项目 MCP `run_operation` 调用,op_id 格式
  `sr_od.operations.<模块>.<类名>` 或
  `sr_od.application.<玩法>.<模块>.<类名>`。
- 一次养成 = 调用方按序串联四步(进详情 → 选角色 → 切目标页签 →
  升级 op);行迹多技能 = 追加多次 `UpgradeTraceOp`。组合编排归调用方
  是既定约定——各 op 前置不符显式失败、不互相补导航,op 间不做隐式
  兜底。

前置链三 op(各养成线通用):

- `GotoCharacterDetail`(`sr_od.operations.goto_character_detail.GotoCharacterDetail`,
  无参):任意画面 → 角色详情画面(大世界右上头像直达,不经列表)。终点 =
  详情页·默认角色。
- `SelectCharacterOp`(`sr_od.operations.select_character.SelectCharacterOp`,
  参数 `cn_name` = 角色中文全名,间隔号两式均可):详情页打开列表 → 按
  名选中(头像模板识别+翻页遍历)→ 收列表。终点 = 详情页·目标角色·
  列表已收。
- `SwitchCharacterTabOp`(`sr_od.operations.switch_character_tab.SwitchCharacterTabOp`,
  参数 `tab_name` = 详情/光锥/行迹/遗器/星魂/信息):左侧页签切换。
  ⚠️ 仅无遮挡态(列表浮层开着会显式失败)。

## 2. op 总清单

| op(类名) | 线 | 用途 | 权威档 |
|---|---|---|---|
| `UpgradeCharacterOp` | 等级 | 晋阶升级至当前上限 | character-enhancement.md §3 |
| `UpgradeLightConeOp` | 光锥 | 光锥晋阶升级至 80 上限 | light-cone-enhancement.md §3 |
| `UpgradeTraceOp` | 行迹 | 技能节点拉等级 | trace-enhancement.md §5 |
| `SelectBagRelicOp` + `EquipRelicEnhanceOp` | 遗器 | 选件 + 强化 | relic-enhancement.md §4 |
| `EquipLightConeOp` / `OpenLightConeReplaceOp` / `SuperimposeLightConeOp` | 光锥装备 | 换锥/浏览/叠影 | light-cone-enhancement.md §2/§4 |
| `EquipRelicOp` / `OpenRelicReplaceOp` | 遗器装备 | 换件/浏览 | relic-enhancement.md §3 |
| `FarmLightConeMaterialOp` | 刷料 | 缺料手动刷本(花萼,游戏跳转) | 本文 §3.1 |
| `ChallengeEchoOfWarByName` | 周本 | 周本缺料手动刷取 | 本文 §3.2 |
| `UseTrailblazePowerByName` | 刷料 | 按名字指定副本手动刷本(花萼/凝滞虚影/侵蚀隧洞) | 本文 §3.3 |

签名速记(参数与消耗门以权威档为准):

- `UpgradeCharacterOp(fill_generic=True, farm_dungeon=False, use_fast_ticket=True, farm_times_per_round, farm_rounds_max)`
  ——每次刷取消耗开拓力 30 + 快速刷取券 3;
- `UpgradeLightConeOp(同参数结构, farm_times_per_round=-1, farm_rounds_max=1)`
  ——券路线耗券 1/次、手动路线耗开拓力 10/场;
- `UpgradeTraceOp(target='技能名', fill_generic=True, farm_dungeon=False, farm_times_per_round=-1, farm_rounds_max=1)`
  ——**仅适用技能升级面板**,激活面板手动(见 trace-enhancement.md §3.2),
  券刷开拓力 10/次 + 券 1;
- `EquipLightConeOp(cone_name, rank?, level?, allow_take_over=False)` /
  `EquipRelicOp(piece_name, expected_character?, allow_take_over=False)`
  ——已装备同名件幂等成功;抢件语义与边界见各自权威档。

## 3. 缺料手动刷取 op(全文)

### 3.1. FarmLightConeMaterialOp(花萼跳转手动刷)

`sr_od.application.cultivation.light_cone.operations.farm_material.FarmLightConeMaterialOp`
(参数 `times`/`team_num`=0/`support`):**缺料手动刷取(游戏跳转路径,
推荐顺位③——只耗开拓力但耗时最长,优先推荐①通用材料补全/②快速
刷取)**——起点 = 光锥晋阶画面(调用方经 前往详情→选角色→切光锥→
点强化 到达),扫描消耗材料栏计数条红字定位缺料格(「拥有数」不足
变红、颜色统计判定,OCR 对红字漏读不可用)→ 点格开材料弹窗 → 弹窗
标题 OCR 材料名(difflib 容错误读)按静态表预期取目标 → OCR 定位带
【区域】的途径行(**行 Y 随描述长度漂移,不可固定**;预期行可能在
视口下方,列表内拖动重扫有界 3 轮,不用滚轮)→ 点击直达副本挑战
画面 → 委托 `UseTrailblazePower(skip_transport=true)` 完成选次数/
配队/战斗。导航真相源 = 游戏自己的跳转链接,无需预先知道副本位置。
缺料材料无可刷副本(途径均为敌方掉落/合成类,如实机样本永寿荣枝)→
显式失败 `MATERIAL_NO_DUNGEON`;无缺料 → `NO_LACKING`。⚠️
`times × mission.power` 开拓力真实消耗,发起前须向用户说明并获同意。
战斗失败自动继续(委托共享件回挑战画面,预算内重发)。✅ 全链实机
验证通过(花萼×1 实跑 48.5s);拖动重扫为单元验证(自然样本未现,
预期行均在首屏)。

### 3.2. ChallengeEchoOfWarByName(周本手动刷)

`sr_od.application.echo_of_war.challenge_echo_of_war_by_name.ChallengeEchoOfWarByName`
(参数 `mission` = 周本关卡中文名(如「坏灭的喜剧」,与关卡名互相包含
即命中)或关卡 ID / `plan_times` 默认 1):**周本缺料手动刷取(推荐
顺位③的周本路线——行迹高级材料出自周本;花萼材料的分流见 §4 ③:
光锥线走 `FarmLightConeMaterialOp`,行迹线勿套用)**——起点任意(自行回大世界导航,行迹面板
态起跑已实测),配队固定取周本计划该关卡项:**计划配队=0 时沿用当前
编队并在日志显性提示——当前编队可能是上个玩法残留,周本败场照扣
开拓力;换配队去周本计划/GUI 改,无 override 参数**。链路 = 回大世界
→指南传送→挑战循环(三弹窗防线/战斗失败自动继续/连败放弃/超时
收尾)→收尾回大世界。成功终态恒「已返回大世界」;`本周次数耗尽`
(弹确认框自动取消,零消耗零次数)/`开拓力不足`/`连败放弃` 等按
status 如实回报并转告用户;失败原样透传、画面停原地交调用方处置。
⚠️ `plan_times × 30` 开拓力 + 周本次数真实消耗,发起前须向用户说明
并获同意。✅ 零消耗链实机验证(0/3 面板态起跑→次数耗尽弹窗取消→
回大世界,33.8s);全胜链待周本次数恢复实测。

### 3.3. UseTrailblazePowerByName(按名字刷本)

`sr_od.application.trailblaze_power.use_trailblaze_power_by_name.UseTrailblazePowerByName`
(参数 `category` = 指南「生存索引」下的分类名 / `mission` = 关卡名 /
`region` = 区域名 / `plan_times` = 计划次数 / `team_num` = 配队编号):
**按名字指定副本手动刷取**——三项的写法与 `character_lookup(with_ascension=true)`
返回的 `trace_materials.missions_by_material` 一致(例:拟造花萼（赤）、
丰饶之蕾、边缘通路);分类只有 拟造花萼（金）/ 拟造花萼（赤）/ 凝滞虚影 /
侵蚀隧洞 四种。起点任意可控画面;链路 = 指南传送→选次数→配队→战斗
(委托 `UseTrailblazePower`)→收尾回大世界。`team_num=0` = 沿用游戏里
当前编队(可能是上个玩法残留,败场照扣开拓力),尽量别传 0。

**跟随体力计划的两个开关**(不另收开关参数,直接读「体力计划」页的配置):
那边开了「快速刷取」,这次对有「快速刷取」按钮的副本(拟造花萼金/赤、
凝滞虚影)也走券刷——免打战斗、开拓力照扣,消耗快速刷取券;那边开了
「快捷补充开拓力」(缺省开),开拓力不够时游戏自动先扣后备开拓力、不够
再扣燃料(一个燃料换 60 开拓力)。程序进副本面板时还会把游戏里的
「快捷补充开拓力」全局开关按体力计划的配置拨好,调完不恢复。返回数据多
一个 `tickets_used` = 这次用掉的券数(没走券刷就是 0)。

**结局看运行状态里的状态文字**:`run_operation` 默认不阻塞,运行以后用
`get_run_status` 看状态文字;刷成次数、失败场次、消耗看运行日志里「汇报」
节点打的那一行(「刷成 N 次 失败 M 场 实际消耗 开拓力 P」;计划次数大于
1 时这个消耗是估算)。返回成功时状态有三种,各是什么意思:

- 「刷完」:刷成次数到了计划次数,回去续跑升级;
- 「开拓力不足」:点挑战或点「再来一次」时游戏弹出开拓力不足的提示,已经
  点取消停手,不再刷。一场都没刷成,是开场开拓力就不够;刷成了一部分,
  是打到一半不够;
- 「连败放弃」:战斗连败到放弃的场次(5 场)自己停手,报给用户,不接着刷。

失败有三种情况,画面落点分两类:

- `UseTrailblazePower` 没跑完,或者没刷满又不是上面两种(如战斗超时提前
  退出):收尾已经做过,画面在大世界,状态文字带它的状态和已刷次数;
- 回不了大世界:直接失败,状态文字是回大世界那一步自己的状态,画面停原地。

刷完画面在大世界;行迹线回续 `UpgradeTraceOp` 以前,要重走 §1 的前置链、
点开目标技能的面板。真实消耗:`plan_times × 单次开拓力`(拟造花萼 10 /
凝滞虚影 30 / 侵蚀隧洞 40,每次)+ 跟随开关的部分(上面的券、后备开拓力、
燃料),发起前须向用户说明并获同意。

**养成线侧的开关行为**:升角色、升光锥进副本面板时,共用步骤先把游戏里的
「快捷补充开拓力」开关调成开——不跟着体力计划的配置,调完不恢复;行迹线的
券刷从养成资源窗口直接进快速刷取弹窗、不经过副本面板,不调这个开关。

## 4. 缺料编排顺位(跨线通用)

缺材料时按推荐顺位(负责人定案:通用材料最优先):

1. **① `fill_generic` 默认已开**(无需操作,通用材料非稀缺);
2. **② 授权 `farm_dungeon=true`**(快速刷取,报预计消耗并获同意)——
   消耗档位各线不同,见各线权威档;
3. **③ 判停**(op 到达材料不足类终点状态而停止)**后手动刷(按养成线
   分流)**:光锥的花萼材料 → 切光锥晋阶
   画面跑 `FarmLightConeMaterialOp`(跳转手动刷,times = 缺口 ÷ 单次
   产量估算);**行迹的花萼材料勿套用 `FarmLightConeMaterialOp`**——
   它只认光锥缺料格,改跑 `run_operation(UseTrailblazePowerByName)`,
   按「分类、关卡、区域」三项指定副本,起跑画面任意,配队编号由调用方
   传(见 §3.3);周本材料 → `run_operation(ChallengeEchoOfWarByName)`,
   起跑画面任意,配队查周本计划 → 回续升级;
4. **④ 当期都不方便时挂一条龙开拓力计划**(操作见
   character-enhancement.md §4——**改的是用户常驻计划,改前必问
   用户**),下次一条龙批量完成。

## 5. 授权纪律(汇总)

凡真实消耗类操作(`farm_dungeon` 券刷、手动刷本、周本挑战、叠影
合成等),**发起前必须向用户说明预计消耗并获明确同意**——各 op 的
具体消耗量与触发条件以权威档条目为准,本节是跨线统一纪律。

## 6. 未来 op 建议(按价值排序)

- 一键「选角色+升级」组合 op:前置链 + 指定养成线封装为单次调用,
  收敛调用方的编排负担与前置踩错面。
- 材料缺口自动闭环:读游戏内材料库存 → 自动算缺口与次数 →
  `FarmLightConeMaterialOp` 刷满 → 回续升级(现在次数仍由调用方估算;
  单次产量表未固化)。
