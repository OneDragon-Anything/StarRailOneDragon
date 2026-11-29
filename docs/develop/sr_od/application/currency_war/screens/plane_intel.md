# 位面情报采集(plane_intel · 货币战争-位面详情)

> 代码 = 采集 `operations/cw_screen/cw_screen_plane_intel.py::CwScreenPlaneIntel`(位面详情屏纯识别,6 node 管线)+ 编排 `operations/cw_entry/cw_entry_plane_intel.py::CwEntryPlaneIntel`(四 node,独立可调起入口),均直继承 `SrOperation`。职责:中断恢复场景(对局进行中但状态容器(GameState)(GameState,游戏状态对象,下同)里三位面的首领名单没读全——没有,或者三个位面里有的首领名还没读到:MCP 重启丢内存 / bot 未走过简报链 / 简报上有名字没读出来 / agent 经 MCP 只看过其中一个位面 / 人工要补)下补采三位面情报——三位面 boss(大图标 SIFT)/ 敌人词缀横条 / 位面节点带与敌人难度参考值。路径根 = `src/sr_od/application/currency_war/`。

## 1. 分发判定

非外循环分支直管画面 op;两条调用路共用同一份编排(编排单一源 = `CwEntryPlaneIntel`):

- **备战委派** = `cw_screen_prep.py::CwScreenPrep._delegate_plane_intel_if_needed`(插入位置 = 观察 node;触发谓词两支取或〔扩面〕= 首领名单没读全 `not plane_bosses_complete(gs)`〔三格都有名字才算读全,判断住 `kernel/cw_screen_report/plane_intel.py`〕 ∨ 词缀随机态 `enemy_affixes ∈ gs.logic_rand_fields()`〔敌后破坏删除分支猜测名单/开局种子未验证基础数据——策略器消费前必须先补观察转正〕;「节点条可读」守卫——半开帧:第一支〔boss 面〕维持现役 return None、等下轮免费重判、不烧失败链,双支同真按第一支现役处理,仅词缀随机态支命中时**封死**为 round_wait 等待态不放行决策〔决策延后一拍零随机态消费,接入调用默认案;非重试等待态不烧 node 重试预算〕;委派结果透传,失败走外循环既有失败链);
- **手动调起** = MCP `run_operation` 独立入口(`CwEntryPlaneIntel`;首领名单读全 ∧ 词缀非随机态时门节点零点击直通,不白开白关详情屏)。

## 2. 画面形态声明

**多屏管线形态**(6 node,豁免 [op-layer.md](op-layer.md) §1.1 两 node):识别/点开子步各自独立 node 与重试预算,逐子步验收;开/关转场(进屏/出屏)归编排 op,采集 op 不开屏不关屏。

`CwScreenPlaneIntel` 节点图(`@node_from` 显式边):

```
识别位面1(start)→ 点开位面2 → 识别位面2 → 点开位面3 → 识别位面3 → 上报
```

重试预算:识别 node 3、点开 node 2,耗尽 = op fail(瞬时噪声由框架重试覆盖)。

`CwEntryPlaneIntel` 节点图(四 node,`@node_from` 显式边):

```
门(start)→ 打开位面详情 → 委派识别 → 关闭位面详情
```

## 3. 观察面

观察载体 = `CwScreenPlaneIntelObs`(`on_screen`/`screen`/`plane_bosses`/`enemy_affixes`,位于 `kernel/cw_screen_report/plane_intel.py`),由「上报」node 组装;report = `report_screen_plane_intel_obs` 写门落状态容器(写门语义见 §6)。

**恒全采位面1→2→3**(读画面的都是认一遍 `obs/cw_plane_detail_obs.py::read_plane_detail_frame`——和 MCP 的 `analyze_screen` 读这个画面是同一份读法,见 §6):

- **三位面 boss**(每个识别 node 同体执行 `_recognize_current_plane`):点该位面卡(「货币战争-位面详情.按钮-位面卡1..3」;转移证据 = 查看位面判据命中位联动到目标位面——`_selected_plane_no`,实机读 `read_viewing_plane`)→ 认一遍:节点条每格 `{slot, type, cx, cy}`(官方节点图标模板匹配;最后一格按位置恒为首领,取它的圆心去点,节点数随位面/投资策略变,不硬编码)→ 点最后一格 → 再认一遍:详情条类型名标签验「首领」(读数里的 `node_type_label`;非首领 = 位置先验失效,重试)→ 首领大图标认名字(读数里的 `boss_icon_name`;只在类型名读到「首领」时才认,「货币战争-位面详情.区域-boss大图标」~107px 对 cw_boss_avatar 模板库做 SIFT,`obs/cw_node_reader.py::match_boss_sift`;锁态小图 SIFT 特征塌缩认不出,大图标增熵破局)。
  **boss 节点两种渲染态**:①头像态——节点 = 红框头像,大图标 SIFT 命中;②**纹章风头像渲染变体**——节点 = 金色纹章风头像图案,图案即 boss 的纹章风头像(boss 身份在屏;游戏侧画面档 = [../../../../game/screens/货币战争-位面详情.md](../../../../game/screens/货币战争-位面详情.md))。模板库缺该风格致 SIFT 未命中,属识别能力缺口;证据帧 = `sr-od-test/screens/货币战争-位面详情/位面详情-纹章风头像-run30.png`。两种态统一同一失败语义:**识别失败 = node 重试,耗尽 = op fail 响亮暴露,无 None/占位/降级分支**(把识别失败降级为 None 违反对账真值纪律;纹章风头像模板采集另行立项前,含该类 boss 的中断恢复对局会响亮失败,属预期失败暴露)。
- **敌人词缀**:「货币战争-位面详情.区域-词缀横条」(认一遍里的 `affixes`;横条上从左到右是模式名、职级、敌人难度、词缀,前三样都不是词缀;位面1 同帧读一次,词缀不随位面卡切换变;空 = 无词缀〔含删尽态有效语义读数〕,上报走写门三分支)。
- **位面节点带**:该位面全节点预览序列随采随存(`_detail_seqs`,键 = 位面号 1 基;图标名里台账词汇表有的五种——battle / encounter / supply / reward / boss——照写,别的〔幕后茶歇、四种没核实名字的图标、unknown〕记空;「上报」node 经台账口统一落账)。
- **敌人难度参考值**:认一遍里的 `difficulty_ref`(每个识别 node 同帧顺带读当位面值;「上报」node 逐位面落账;生产难度主源 = 备战画面敌方难度读数两级管线,本值仅参考)。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回主循环 `cw_loop.py::CwLoop.loop` 重新识别画面并重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| 无注册表动作 op——识别/点开子步 node(入口门:非位面详情屏 = round_fail 存证;恒点「货币战争-位面详情.按钮-位面卡1」保证从位面1起采 + 单位面识别体) | 管线 node(识别位面1,start) | 无(读数暂挂实例属性 `_plane_bosses`/`_affixes`/`_detail_seqs`/`_difficulty_refs`,落写归「上报」node) | 否(管线子步;识别预算 3 耗尽 = op 失败结束本次访问) |
| 无注册表动作 op——识别/点开子步 node(点「货币战争-位面详情.按钮-位面卡2」;转移证据 = 查看位面判据联动) | 管线 node(点开位面2) | 无(同上) | 否(管线子步;点开预算 2 耗尽 = op 失败结束本次访问) |
| 无注册表动作 op——识别/点开子步 node(点 boss 节点圆 → 标签验「首领」→ 大图标 SIFT,同单位面识别体) | 管线 node(识别位面2) | 无(同上) | 否(管线子步;识别预算 3 耗尽 = op 失败结束本次访问) |
| 无注册表动作 op——识别/点开子步 node(点「货币战争-位面详情.按钮-位面卡3」+ 联动证据) | 管线 node(点开位面3) | 无(同上) | 否(管线子步;点开预算 2 耗尽 = op 失败结束本次访问) |
| 无注册表动作 op——识别/点开子步 node(同单位面识别体) | 管线 node(识别位面3) | 无(同上) | 否(管线子步;识别预算 3 耗尽 = op 失败结束本次访问) |
| 无注册表动作 op——纯上报 node(零点击;组装 `CwScreenPlaneIntelObs`) | 管线 node(上报) | `report_screen_plane_intel_obs`(`plane_bosses` 只填空格、已有的名字不覆写 / `enemy_affixes` 写门三分支,扩面见 §6)+ 台账/难度/词缀登记(session 通道,best-effort) | 是(管线走完 = 采集访问终结;round_success 交编排 `CwEntryPlaneIntel` 委派点,编排关闭位面详情后 success 才结束本次访问 `CwLoop.loop`;上报时无对局 session = round_fail 返回主循环) |

动作定位点与转移证据明细(上表点击的落点级细节;含编排 op 的开/关点击,编排不在注册表动作域):

| 动作 | 归属 | 定位点 | 等待/转移证据 |
|---|---|---|---|
| 点位面卡切查看位面 | 采集 op(点开 node;识别位面1 首步恒点卡1 保证从位面1起采) | 「货币战争-位面详情.按钮-位面卡1/2/3」 | 切卡等待后验查看位面判据命中位 = 目标位面(查看态白环优先:「标识-位面卡N查看态白环」三 area 模板 `cw_plane_card_viewed_ring` = 非当前位面卡被查看时的白色细环;金环兜底:「标识-位面卡N当前位面环」三 area 模板 `cw_plane_card_current_ring` = 当前位面恒亮标记,白环全 miss 时命中位 = 正在查看的当前位面;两族全 miss = 未联动),未联动则重点一次 |
| 点 boss 节点圆 | 采集 op(识别 node) | 节点条读数里最后一格的圆心(认一遍给的 1080p 坐标,`_boss_node_center` 取) | 固定短等后再认一遍,读详情条 |
| 点备战节点图标开详情 | 编排(打开 node) | 备战节点条动态 center(current 槽优先,无则首个检出圆;点任意节点图标都开) | 开屏等待后验「货币战争-位面详情.标识-位面详情标题」出现 |
| 点 X 关闭位面详情 | 编排(关闭 node) | 「货币战争-位面详情.按钮-关闭位面详情」 | 点后验「货币战争-位面详情.标识-位面详情标题」消失 = 真转移 |

## 5. 终结与交回

- 采集 op 入口门:非位面详情屏 = round_fail + 存证截图(调用时机错误——开屏归编排 op,不进重试空转);出口留在位面详情屏(关闭归编排 op)。
- 失败语义(响亮暴露):节点条读不出 / 详情条类型名未读出 / 非首领 / 大图标 SIFT 未命中 = 该识别 node round_retry,耗尽 = op fail;上报时无对局 session = round_fail(真值无处落,不静默丢)。
- 编排门三重(零点击):对局中(session 在,缺席 = fail 存证)→ 画面合法(备战/位面详情;其它屏 = 调用时机错误快速 fail 存证,不空转 retry 烧预算)→ 真值跳过(首领名单三格都有名字 **∧** 词缀非随机态 → 零点击直通成功〔扩面:词缀随机态时放行补观察转正,防旧门把正常局拦在委派之外〕;名单没读全时放行——只填了一格、或者简报上只读出两个名字时另外的首领永远补不回来;放在屏幕门之后,错屏先报错屏,别让跳过门吞掉真实状态信号)。
- 编排委派 = `round_by_op_result` 结果透传(失败 = 编排 fail 交调用方失败链,不自旋);委派失败详情屏留场、无专用清理——下一轮再进时「已在详情屏直通」分支跳过打开直接委派(自愈);连续失败 = 连续响亮。
- 编排关闭 = 点 X 验标题消失 → success 返回主循环。

## 6. 状态上报面

- **字段写操作门(唯一一份)** = `kernel/cw_screen_report/plane_intel.py::report_screen_plane_intel_obs`(挂采集 op「上报」node,gs 通道):`plane_bosses` **只填空格、已有的名字不覆写**(简报源先落 = 真值已在,实采读到的别的名字不冲它;名单没读全的两种来路——简报上有的名字没读出来、MCP 的画面观察器只填了一格——都由这次采集把空格填齐;三格都已经有名字时不写;合并 = `_merged_bosses`,单格填写 `report_plane_boss_obs` 用同一个);`enemy_affixes` 写门三分支〔分支序即短路序〕:①读数 None = 本轮无此面/失读,非语义读数不进写门(维持现态);②状态容器随机态(logic_rand,删除分支猜测名单/开局种子)→ **observe 通道覆盖转正**,读数非空或空列表均可——被覆盖对象是猜测不是真值,「空表覆写抹掉已有真值」的幂等门理由在本分支不适用,删尽态(单词缀局删后 = [])读数 [] 是 obs 契约有效语义读数,经 observe 写空表转正、补观察谓词解除闭环收敛(差异落 `logic_rand_outcome` 台账、等值零台账);③状态容器非随机态:空状态容器 + 非空读数 → 现役 logic 直写(幂等门原语义),非空状态容器 → 不写(防真值互踩)。写门签名按分支定死:logic 直写分支 = `ChannelSig(family='logic_action', actor='CwScreenPlaneIntel', screen='货币战争-位面详情', mode='compute')`,随机态覆盖分支 = obs 族新签名 `ChannelSig(family='obs', actor='CwScreenPlaneIntel', screen='货币战争-位面详情', mode='read')`(两签名并存各分支各语义),evidence = `plane_intel_row` / `plane_intel_affixes`(screen = 实际采集画面)。
- **MCP 这条路** = `operations/cw_screen/cw_screen_plane_detail_observer.py::observe_plane_detail_screen`(`analyze_screen` 在这个画面上调的底层函数):认一遍 → 敌人词缀走上面同一份写门(这一帧一个词缀名都没读出来时按「读数 None」处理、不进写门:agent 可能在画面还没切完的半开帧上读,空名单在 MCP 这条路上不是「亲眼看过了没有词缀」的证据,报了会把随机猜出来的那份抹成空的)→ 详情条选中的是首领节点、大图标认出了名字、并且「正在看第几个位面」有两样读数一致(位面卡上的环 `viewing_plane`、详情条节点编号里的位面号 `detail_plane`)时,首领名走 `report_plane_boss_obs` 填进对局状态里那个位面的空格(恒三格的名单,已有名字的不动;一次只看得到一个位面,所以一格一格地填;这个写的写者名和签名是它自己的,`actor='PlaneDetailObserver'`)。只有一样读数(编号是小字,整行漏读很常见)或者两样对不上时不填——填错一格以后没有东西会改回来,宁可这一格先空着,名字照样在给 agent 的结果里 → 读到了词缀就登记词缀效果。这一帧没有往对局状态里写进东西时回执说「没写」,原因是两句之一:「位面详情这一帧没有读到对局状态里还没有的词缀或首领名字，没有东西要写」/「位面详情这一帧读到了首领名，但没把握它属于第几个位面…首领名没有写进对局状态」。采集 op 不调这个底层函数(它连看三个位面才一起上报),调的是同一个认一遍和同一个写门。
- **附属机制**(与写门同居「上报」node 簇,session 通道;异常口径 best-effort,不阻塞上报主链):
  - 节点类型台账:`kernel/cw_exec_state.py::ledger_update_plane` plane_detail 源(详情条整面覆盖,None 位保旧)+ boss 位按「首领 = 位面最后节点」位置先验回填(`fill_boss_by_position`,回填依据 = 本 op 标签验证语义)。台账值载体宿主 = `GameState.plane_node_sequences`(`PlaneNodeLedger`,状态容器非 Field 簿记)。
  - 敌人难度参考值:`get_node_ledger().difficulty_ref` 逐位面落账。
  - 词缀效果账本登记:`kernel/cw_affix_effects.py::register_affixes_from_names`(上报后登记;中断恢复的对局这是词缀登记唯一活源——简报侧登记插入位置在中断恢复的对局不运行;命中结构化注册才入账本,登记体按已登记条目幂等,补采重跑不双登记;登记面纪律 = skills/sr-od-dev-currency-war/references/effect-inventory.md 词缀源同轨)。

## 7. 子态与 overlay

入口前提 = 已在位面详情屏(采集 op)/ 备战或位面详情(编排门);编排打开 node 备战节点条未读出 = 半开帧重试(开屏动画落定不足由 node 重试账兜)。已通过位面的节点会变暗;节点条按官方图标做模板匹配,存档帧上变暗的节点照常读出,恒全采不按变暗裁剪跳位面。boss 节点两种渲染态(头像态/纹章风头像渲染变体)见 §3,游戏侧描述 = 画面档。

## 8. 守卫与防线

点卡转移证据(查看位面判据联动——查看态白环优先/当前位面金环兜底,两族模板在三卡位搜索域逐位匹配,信号不依赖 OCR 检测参数,防在错误位面上继续跑);位置先验失效 retry 兜底(点到的非首领节点);识别失败响亮失败(无 None/占位/降级,瞬时噪声由框架 node 重试覆盖);编排真值跳过门 + 详情屏留场自愈;委派失败透传(prep 侧不自旋、无自带计数/放弃分支)。守卫细则指针 = [../flow/guards.md](../flow/guards.md)。

## 9. 遥测与测试面

- journal op 名 = 「货币战争-位面情报采集」(采集子 op,随宿主编排访问的 `[cw-op]` 行承载)与「货币战争-接管补采位面情报」(编排);日志前缀 `[cw-plane-intel]` / `[cw-takeover]`。
- 测试 = `sr-od-test/test/sr_od/application/currency_war/obs/test_cw_plane_detail_obs.py`(节点条在七节点、九节点两种网格上的读数;认一遍在存档帧上的位面、节点编号里的位面号、类型名、首领大图标、词缀、敌人难度;节点编号只认位面数字位置的那一段,轮次数字不算;首领大图标只在类型名读到「首领」时才认)、`.../operations/cw_screen/test_cw_screen_plane_intel.py`(查看位面判据语料帧信号:金环态判 1/白环态判 2/浮层负样本判 None / sim 改道口直出 / 联动核点击-复查剧本 / 识别一个位面:认一遍两次、点最后一格、首领名和节点序列记下、类型名不是首领时重试)、`.../operations/cw_screen/test_cw_screen_plane_detail_observer.py`(底层函数与观察器:读一次、词缀写进状态容器、空词缀读数不抹随机猜的那份、首领名要两样读数一致才填、没有新东西时回执带原因、历史图和没有对局上下文不写)、`.../sim/cw_sim_backend/test__plane_intel_view.py`(模拟后端给出的读数跟点击走、内容取自状态副本)、`.../kernel/cw_screen_report/test_plane_intel.py`(首领名单只填空格;三格都有名字才算读全)、`.../operations/test_cw_entry_plane_intel.py`(编排的门:名单没读全时放行、读全时跳过)、`.../operations/cw_screen/cw_screen_prep/test__delegate_plane_intel_if_needed.py`(备战的委派:名单没读全时委派、读全时不委派)。
- game 侧知识:画面档 = [../../../../game/screens/货币战争-位面详情.md](../../../../game/screens/货币战争-位面详情.md);位面结构/节点链 = [../../../../game/currency_war/research/README.md](../../../../../game/currency_war/research/README.md)(台账状态容器侧对接 = kernel/cw_game_state.py node_path 字段注释);画面建档 = `assets/game_data/screen_info/currency_war_plane_detail.yml`(+ 备战档节点条 area)。
