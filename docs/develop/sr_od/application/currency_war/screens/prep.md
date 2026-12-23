# 备战画面(prep · 货币战争-备战)

> 代码 = `operations/cw_screen/cw_screen_prep.py::CwScreenPrep`(编排)+ `strategies/impl/mandate_v1/bridge.py`(决策入口)+ `prep_actions.py::PrepActionExecutor`(备战执行器;部署 = 统一拖动动作 `CwActionMoveUnitOp`,路径速查 = [deploy.md](deploy.md))。职责:一次备战画面访问的完整编排——入口观察→对账(对账 = 把动作后按游戏规则推算的状态与下一帧实际观察比对核实,不符时以实际观察为准;下同)→单动作决策循环(执行→逻辑态直写;逻辑态 = 动作执行后不经观察、按游戏规则推算并直写状态容器(GameState)的预期状态,例:买牌后金币 −40、备战席 +1;下一帧观察与推算不符时以实际观察为准,下同),直到终结动作返回主循环(结束本次访问 = 本访问结束、控制权返回主循环重新识别画面;下同)。路径根 = `src/sr_od/application/currency_war/`。

## 1. 分发判定

- 外循环「备战」默认分支:**两个区域同帧命中**——「货币战争-备战.备战标识-购买经验」(非 id_mark,代码直接取区域做证据)∧「货币战争-备战.按钮-出战」(`operations/cw_loop.py::CwLoop.loop` 备战分支)。overlay 半开帧下单侧区域可从底层透出命中,两个区域同帧是防误派判据。
- 位置 = 阶段二默认分支(浮层帧由阶段一各画面身份先行接管——历史「先查备战会误派」事故见 [skills/sr-od-dev-currency-war/references/flow/loop.md](skills/sr-od-dev-currency-war/references/flow/loop.md) §2)。
- 本画面的浮层子态另立分支:「备战-开商店」= 开商店态三个识别标志(转交商店访问,[shop.md](shop.md));暗色锁定族 = `CwScreenPrepLockedReturn`(四个暗色锁定画面走阶段一身份分发;补给锁定走阶段二,按「要不要回补给画面」分两路,见 [prep_locked_return.md](prep_locked_return.md))。

## 2. 画面形态声明

**决策循环形态**。决策入口 = 契约 `strategies/impl/cw_strategy.py::CwStrategy.decide_prep_screen`(决策输入 = **状态容器(GameState,游戏状态对象,下同)game state 直读**,不读黑板——黑板 = 已删除的帧级暂存状态对象(历史概念),备战黑板帧已停用);实现链 = `strategies/impl/mandate_v1/bridge.py::decide_prep_screen`:消费方向代次(策略方向的重估序号)→ **决策链最先检查的发出点 `bridge.py::_launch_front_check`**(发出决策宿主;出战就绪帧短路三遍编排,直接产商店访问意图(OpenShop 普通开店形态)或 `StartBattle` 终点意图)→ 预算遥测披露(`economy_cycle.disclose_budget`,非出战就绪短路帧才到达)→ `bridge.py::decide_prep_frame`(三遍编排,内调 `entry.py::emit` + 帧稳定截断)。

`entry.emit` 编排序(与代码体一致;每步附白话短注):①prep 实体面(按备战栏物件类型分派动作:bookcard→OpenBookcard / supply_box→OpenBox / tome→OpenTome,书册卡分支 = 开卡时机归策略器,终结动作;晶矿状态容器域→席满让路门:备战席有空位(free>0)照常 CollectOre(单帧点击预算 = `entry.py::ORE_CLICK_BATCH_MAX_K`,执行层硬帽 = `kernel/cw_prep_actions.py::ORE_CLICK_HARD_CAP`),席满(free==0)从让位序列评估卖 1 件腾位后本轮不点晶矿(`entry.py::_step2_ore`,ore_make_room),无可卖件放弃晶矿)→ ①′愿望清单消费分支(按愿望名单闭环使用道具;名单输入 = 状态容器读口派生)→ ②检查退出信号(信号分支/换线信号判据 K/停跑标志 stop_flag/终局线级状态机/切换终局阵容)→ ②′使用工具(工具类道具的消费发出点)→ ③评估是否升级人口(升档器求值)→ ④按 M1-M7 部署阵容(先检查备战板位够不够;`mandate.py`,板满可行性门前置)→ ⑤按期望值挑牌买(EV 分支,判据 = criteria;①分支旁路)→ ⑥无动作 ⇒ StartBattle(备战环正常出口;出战就绪帧的 StartBattle 与受限访问意图由决策链最先检查的发出点短路本序直接产,见上方决策链)。动作序列经 `bridge.py` 帧稳定截断(截断点/终点/可续分类 = `entry.py` 常量族),输出恰一个动作(`CwAction`;无实动作可发时 = CwActionObsParam scope='outer_loop' 返回主循环重新观察)。

## 3. 观察面

入口单次 heavy(heavy = 全量重量级观察,与轻量观察相对;下同);唯一决策读屏点 = 入口对账(统一规范 = [op-layer.md](op-layer.md) §1.3)。MCP 工具 `analyze_screen` 读这个画面时调的也是同一个底层函数（`operations/cw_screen/cw_screen_prep_observer.py::observe_prep_screen`；它先调 `obs/cw_observe_full.py::read_prep_frame` 认一遍，再写对局状态）：bot 的画面 op 和 MCP 只是调用方不同，识别和写状态是同一份代码。

- **环入口序列**:`_clear_entry_overlays`(残留模态一键关,清场注册表 `ENTRY_OVERLAY_CLOSE`)→ `_try_collapse_open_shop`(开商店态收起探针;店开着则走「商店开画面」分支/商店访问路径)→ `_observe(heavy=True)`〔取帧后先过画面门 `_upper_screen_of`:这一帧被框架认成压在备战上的上层画面(`cw_obs_core.UPPER_SCREENS`)就不读棋盘,观察 node 以「交回外循环重识别」结束本次访问;认不出上层画面的帧照旧重观察〕→ 帧代次标注 `gs.frame_class_prep='full'`(帧代次 = 一帧观察的完整度标记:'full'=完整帧、'none'=轻量帧,见 §4 循环段)→ `obs.event_overlay` 非空即返回主循环重新分发(不计数)→ 接管补采委派 `_delegate_plane_intel_if_needed`(触发谓词两支取或〔扩面〕= 状态容器无位面真值 `not gs.plane_bosses.value` ∨ 词缀随机态 `enemy_affixes ∈ gs.logic_rand_fields()`;「节点条可读」守卫 = 半开帧:第一支〔boss 面〕维持现役不委派、等下轮免费重判,双支同真按第一支,仅词缀随机态支命中时封死为 round_wait 等待态不放行决策〔决策延后一拍零随机态消费,接入调用默认案〕;编排单一源 = `CwEntryPlaneIntel`([plane_intel.md](plane_intel.md)),委派结果透传——成功 = round_success 返回主循环重识别,失败 = round_fail 走外循环既有失败链,无自带计数/放弃分支)。书册卡不在入口代清(开卡时机归策略器):识别 kind('bookcard')由观察读链识别期定 kind(``_bench_item_kind_by_slot``)进状态容器 bench,开卡动作由策略器 entry ① 卡片分支发出(终结动作,结束本次访问语义不变)。(已证伪的识别目标:「试用角色揭示卡」只是备战栏动画的一帧,不是真实道具,禁止再为它建模;详见 `cw_identity_obs` 模块内注释。)
- **heavy 观察消费 obs 解析工具箱**:SIFT 身份(bench/deployed)+ GameState 全量(读漏斗 `obs/cw_observation.py::read_game_state` 状态容器直写,观察渠道含 carry/prior/leave_screen/relay)+ cap 读取 + 装备域三路(`obs/cw_observe_full.py::read_prep_frame` 组装单一源:owned 件名池全量(含材料带上的道具:槽位 1..3,道具注册表类别「消耗品」,认得员工投影仪、完美投影仪(与员工投影仪按颜色分)、冶金炉、拆装扳手、精密拆装扳手五种,模板住 `assets/template/cw_others/`,读法在 `obs/cw_equipment.py`;装备栏双键 = 名单 + 坐标伴随域,逐格伴随读数 `owned_equip_cells`(占用格 {slot, name, 名义格心},认不出格名字空串)与双键同一次读、同一个派生入口 `cw_observe_full._owned_equip_cells_of`)/occupied 已穿明细(只含卡片下面的装备位;左上角认出的骇客改件写进上场角色的 `corner_equip`,现认得数据拷贝仪、炫酷墨镜两种,模板同住 `cw_others/`)/后排布局选档);光标 parking 先行(防 OCR/SIFT 污染)。观察产物 = **状态容器 game state 直写**(CwScreenPrep 观察装配点,渠道①:bench 含箱/典籍/未知 kind 细分(unknown = 有东西认不出,占位不算角色;备战席全空的帧,给 agent 的读数是空格,对局状态沿用上一次的值;合成特效窗内认不出的格子只进读数,不写对局状态)/deployed/equips/occupied_equips/owned_equip_cells(装备栏逐格伴随读数,写门与坐标伴随域同族:产物无键不写保现值)/spheres 载荷坐标/node_chain/aura_slot 主角光环光标槽位——前排头顶蓝色雪花光标带内 TM(obs/cw_aura_cursor 单一识别实现,给 agent 看的读数同源;商店开态与合成特效窗两门跳读,读不到不写保旧值;合成特效窗的连续时长有上限,到了上限的帧照写,见 guards.md §4;选择侧记账由动作 op `CwActionPickAura` 点完确认即写,同字段同语义互证)/team_size_used 团队规模占用数观察值(「X/Y」的 X;`cw_observation.py::read_game_state` spec 键 'deployed_count',X 过超限双帧确认门才写、否则 carry 沿用)/chosen_aura 选中主角光环标准名(无观察写端,写端 = 动作上报 `kernel/cw_action_report/pick_aura.py::report_action_pick_aura_param`,动作 op 点完确认即写、取消替换时由同文件的 `rollback_pick_aura` 写回旧值,与 aura_slot 同拍)/phainon_convert_ready 白厄「可转化」标记在不在(见下方「白厄「可转化」标记读数」));`PrepObservation` 局部对象载控制信号(shop_open/substate/event_overlay)和这一帧的全部读数(`reading`;只做轻量观察时为空),不进 gs、不进 session、不是策略器输入(黑板 = 已删除的帧级暂存状态对象(历史概念),已停用)。
- **商店开着的帧**（画面是 `货币战争-备战-开商店` 时调的是同一个底层函数）：认一遍只读没被面板影响的部分——备战席、武装箱、左侧横幅，加上数字类读数里开店阶段的几项（`read_game_state` 传 `phase=PHASE_PREP_SHOP_OPEN`，字段范围见 `cw_observation.py::PHASE_FIELD_SPEC`，与 [shop.md](shop.md) §3 的入口观察是同一份）。不读的有：前排、后排和两排穿戴的装备（商店展开时棋盘缩小挪位，备战档的槽位区域对不上卡片），以及右侧装备栏、奖励晶矿、节点行、主角光环光标、奇兽花园横幅、白厄「可转化」标记（被面板盖住）。上报时这些项不写，对局状态里留着关店时读到的值；上场位给对账传「未读」（`reconcile_tracking` 只对账备战席、不报漂移），部署数与占用数的交叉核对、上限审计这两项也不做。给 agent 看的结果省掉这些键（数字类读数里开店阶段不读的连胜数也在内），字段说明里的 `state_note` 写明原因（键集见 `cw_observe_full.py::SHOP_OPEN_PREP_EXTRAS_DOC`）。
- **奇兽花园横幅读数**(obs/cw_chimera_banner_obs.py,纯读模块按线程规矩拆两半):CV 半(`read_chimera_banner_cv`)挂进 heavy 并行段的认图标路(工作线程、零文字识别),文字半(`read_chimera_energy_text`)在 `read_prep_frame` 收尾**主线程**调、以 CV 半的 `board_ok` 为门(横幅不在场的帧零 OCR 付出);`merge_chimera_garden` 纯函数是 `present`/`layout`/`slots` 的唯一判定点,读数全部在画面档固定区域实测(`区域-奇兽花园横幅`/`区域-奇兽花园槽位-1~4`/`区域-奇兽花园能量文字`/`区域-奇兽花园能量条`),代码无坐标常量。extras 键 = `chimera_garden`(形状见 `PREP_EXTRAS_DOC`,详见 `cw_observe_full.py`);边界:商店开着整键不出现(商店面板盖住横幅);第 5 格及以后不读(已知盲区,原 4 格照读);`name=None ∧ occupied=True` = 已招但库里没有的物种或分不开;`energy` 与 `bar` 两源各报各的不仲裁,招聘时机归调用方判。
- **白厄「可转化」标记读数**(`obs/cw_convert_marker.py`,纯读):白厄在上阵的前排或后排时,他卡片上部有一个紫色发光标记,标记在 = 这个备战阶段还能把 1 个角色转化为火种。认完前后排角色才知道白厄在哪张卡片,所以在 `read_prep_frame` 的并行段之后读:卡片区域取画面档「前排-N」或后排槽位表,统计卡片顶部小范围里亮紫像素过门槛算标记在(判法与门槛依据见模块常量注释,代码无坐标常量)。白厄坐在备战席、商店开着、合成特效窗内(门命中,并且这一局里门连续命中的时长还没到上限,见 guards.md §4)、头像模板没加载这四种帧读数为空。标记会闪,单帧没看到不定「不在」:`resolve_marker_seen` 按对局状态里这个字段的现值和证据标签定——本节点已经确认过「不在」才算不在,否则重新截图复看,复看到一次算在,连续都没看到才算不在(位面或轮次没读到的帧不算同一个节点,旧值不作数)。重新截图函数由调用方给(画面 op 传自己的截图口;画面观察器只对实时帧传 `capture_now`,传历史图不传——传图读屏只分析这一张,复看会回抓实时窗口、混进别的时刻的画面;复看函数都不动鼠标、不点击)。有没有对局上下文都做这一步定值,定下的值先写回读数再拼给 agent 看的结果,所以给 agent 看的和写进状态容器的是同一个值。extras 键 = `phainon_convert_ready`(空 = 这一帧没读);对局状态字段 `GameState.phainon_convert_ready`,读数为空的帧不写、保原值。
- **金币读数**(`obs/cw_observation.py::read_gold_opt`,纯读):右下角商店按钮的下半块里,金币图标和数字是一整组,位数越多整组越往左挪,所以不按固定的框读。做法分两步。第一步找金币图标:在画面档「标识-金币图案」这块搜索范围里做带掩码的模板匹配(掩码 = 和模板一样大的一张黑白图,白的部分参与比较、黑的不参与;模板 = 金币图标的官方成品图和它的掩码,放在 `assets/template/cw_others/gold_icon/`,由框架的模板加载器读入;识别代码每次读的时候把整张图缩放到硬币在画面上的大小 `_GOLD_ICON_TMPL_SIZE`(原图用面积插值,掩码用最近邻),透明处不用压平——掩码以外的像素不参与打分),分数过采信线 `_GOLD_ICON_TM_THR` 才算找到。第二步只读数字:从硬币本体右缘往右 `_GOLD_ICON_GAP` 个像素起(本体右缘从掩码文件读:最右边一列不是 0 的地方,加上掩码向内收的 `_GOLD_ICON_MASK_INSET`,再按缩放比换算到画面上),到画面档「文本-金币数」的右沿,裁出数字那一块(上沿、下沿、右沿用「文本-金币数」这个区域的三条边),放大后做文字识别;每一框文字去掉首尾空白、按从左到右拼起来,整串是数字、且在 `GOLD_MIN` 到 `GOLD_MAX` 之间才采。图标没找到 = 这一帧金币那一块不是平常的显示(被面板盖住、画面在过渡、金币刚入账图标在闪),按读不到处理,不换裁法补读。读不到的时候:状态容器里沿用上一次读到的值(写法见 `cw_observation.py::read_game_state`);给 agent 的 `gold` 是空值,不是 0(字段说明见 `cw_observe_full.py::PREP_EXTRAS_DOC`)。一条龙的备战画面观察和 agent 的 `analyze_screen` 读的是同一个函数。采信线和模板缩放到多大只写在代码常量里:画面档那块区域不带模板字段,模板也不挂在画面档上,是识别代码自己向框架的模板加载器要模板、自己匹配。
- **节点行观察消费位**(`cw_screen_prep.py::_write_prep_node_chain`,备战 heavy 观察链同帧同点):节点行识别**零新增**——`cw_observe_full.py::read_prep_frame` 在用 `read_node_sequence` 调用回传 slots,写点接入调用在本消费位依次落:未识别图标采集(300s 时间窗防抖;screen 缺席跳写)、槽序表 `store_plane_table`(按位面首帧写,含 `plane_lengths_seen`)、节点台账按位合并(`ledger_update_plane` 'prep_row' 源;守卫 = 轮位对齐门 current idx == round_num−1 + 环境宽限窗关)。触发面 = 每次备战入口 heavy 观察(识别复用在用调用,零新增读屏);读器自带非 clean 备战帧空转守卫(返回空即跳过等下轮)。链语义权威版本 = kernel/cw_game_state.py node_path 字段注释与 build_prep_node_chain。
- **对账边界**:本屏观察写入 = ①观察态上报进 GameState 的观察边界,对账唯一发生点在此——动作落地判定 = 状态容器逻辑态直写 + 本帧观察覆盖(两者不符时以实际观察为准),观察侧失配经失配告警钩子处置(gs 缺陷行,活功能);状态容器侧比对与仲裁 = `kernel/cw_reconcile.py`(节点基准核对/槽位号健康不变量/bench 写回)。未知格(占用为真、身份认不出的格子)带来三种特例:读数和现值在同一个未知格上不同不算纠漂——新读是未知格记「身份读不出」、现值是未知格记「身份恢复」,都以读数为准;认不出期间的身份与备战席装备存放在对账层的一张过渡记录(身份旁表),同一格后来认出同名角色时把装备接回去;带未知格的失配不算真失配(细则见 `skills/sr-od-dev-currency-war/references/game-state.md` §6)。上阵两排的漂移若纯粹是「旧的空格上新增了未知格」(其余格子和旧值一致、没有已知格变成未知或换成别人),首帧保旧、连续两帧读到同形才采(星级抖动门同纪律,`kernel/cw_reconcile.py`;混有任何真差照旧当帧采);读层配套:认出加候选的人数超过画面上阵人数的帧上阵两排整帧不采(同被挡帧,人数证据见 `kernel/cw_obs_core.py`)。
- 可信门:gold 仅 shop 开态可信(商店开态金价可信检查门 = shop_open 现算派生);hp 决策消费统一经 `kernel/cw_hp_policy.py::decision_hp` 门(`cw_strategy.py::gated_hp` = 策略实现层既有调用点的薄委托)。

## 4. 动作面

**动作 op 与交回对照表**(本篇唯一动作清单;「返回主循环」= 本访问结束、控制权返回主循环 `cw_loop.py::CwLoop.loop` 重新识别画面并重判):

| 动作 op(动作类型清单参数) | 发出方式 | 上报 | 触发返回外循环 |
|---|---|---|---|
| `CwActionMoveUnitOp`(`CwActionMoveUnitParam`) | 注册表工厂(执行器 `_dispatch_action`:`action_op_class_for` + `PrepExecEnv` 组装) | 自上报 `report_action_move_unit_param` | 否(非终结):发出后决策环原地续跑,下一动作读状态容器逻辑态 |
| `CwActionSellBenchOp`(`CwActionSellBenchParam`,备战域注册行) | 注册表工厂(同上) | 自上报 `report_action_sell_bench_param` | 否(非终结)同上 |
| `CwActionSellDeployedOp`(`CwActionSellDeployedParam`) | 注册表工厂(同上) | 自上报 `report_action_sell_deployed_param` | 否(非终结)同上 |
| `CwActionLevelUpOp`(`CwActionLevelUpParam`) | 注册表工厂(同上) | 自上报 `report_action_level_up_param` | 否(非终结)同上 |
| `CwActionCollectOreOp`(`CwActionCollectOreParam`) | 注册表工厂(同上) | 自上报 `report_action_collect_ore_param` | 否(非终结)同上 |
| `CwActionOpenTomeOp`(`CwActionOpenTomeParam`) | 注册表工厂(同上) | 自上报 `report_action_open_tome_param` | 否(非终结)同上 |
| `CwActionWearEquipOp`(`CwActionWearEquipParam`) | 注册表工厂(同上) | 自上报 `report_action_wear_equip_param` | 否(非终结)同上 |
| `CwActionToolUseOp`(工具原子七类 `CwActionFurnaceUseParam`/`CwActionPrivilegeCardUseParam`/`CwActionWrenchUseParam`/`CwActionPrecisionWrenchUseParam`/`CwActionStaffProjectorUseParam`/`CwActionPerfectProjectorUseParam`/`CwActionLuckyTokenUseParam`) | 注册表工厂(同上) | 自上报 `report_action_<snake>_param` 七类各一 | 否(非终结)同上 |
| `CwActionObsOp`(`CwActionObsParam`,scope='in_place') | 注册表工厂;执行半 = 宿主 `reobserve_in_visit()` heavy 观察链重跑 | 自上报 `report_action_obs_param` | 否(非终结):帧代次标 full 后决策环原地续跑(访问/段序号不重启);重观察见事件 overlay = `CwObsOverlayBail` 返回主循环重新分发 |
| `CwActionObsOp`(`CwActionObsParam`,scope='outer_loop') | 决策环参数校验之前拦截(不进参数校验/执行器/动作记录) | 无自上报(拦截型空动作) | **是(返回主循环重新观察)**:round_success 返回主循环重新观察 |
| `CwActionStartBattleOp`(`CwActionStartBattleParam`) | 画面 op 执行位(`_act_execute_default` 分流 → `prep_actions.py::launch_battle_unified(face='armed')`:部署原子序→席满守卫→团队规模超限守卫→分派前画面形态认领→出战单击) | 自上报 `report_action_start_battle_param`(免战跳过子态随上报携带) | **是(访问终结)**:单击完成即 `_terminal_exit` round_success 返回主循环战斗分支(terminal_wait=3 覆盖弹窗渲染窗;点击后弹窗归独立弹窗 op 经主循环阶段一身份分发处理) |
| `CwActionOpenShopOp`(`CwActionOpenShopParam`) | 画面 op 执行位(`_act_execute_default` 分流:`_open_shop_phase` 先 `CwActionOpenShopOp(ctx, CwActionOpenShopParam()).run()` 开店——它点画面档「按钮-商店开关」面板中部、写回执,交回失败时本次访问以失败结束——再 `visit_open_shop` 商店访问;开店 = 唯一普通形态) | 无自上报(状态容器逻辑态推进 = 商店域各动作 op 自上报单点) | **是(访问终结)**:完整商店访问(开→访问→收店)完成后 `_terminal_exit` round_success 返回主循环重识别(terminal_wait=1.0);仅访问失败路径店开态结束本次访问 |
| `CwActionOpenBoxOp`(`CwActionOpenBoxParam`,终结化) | 注册表工厂(执行器 `_dispatch_action`) | 自上报 `report_action_open_box_param`(零写族) | **是(访问终结)**:武装箱选择画面出现 = 新事实 → `_terminal_exit` round_success 返回主循环按该画面分发(terminal_wait=1.8) |
| `CwActionOpenBookcardOp`(`CwActionOpenBookcardParam`,终结) | 注册表工厂(执行器 `_dispatch_action`) | 自上报 `report_action_open_bookcard_param` | **是(访问终结)**:专家邀请函弹窗在场 = 新事实 → `_terminal_exit` round_success 返回主循环重新分发(专家邀请函身份分支,terminal_wait=1.8) |
| 无注册表动作 op——环入口清场分支(`_clear_entry_overlays`,观察 node 序列) | 画面 op 内置动作(内置动作 = 画面 op 内部代码直接执行的固定动作,不经动作注册表派发;按清场注册表 `ENTRY_OVERLAY_CLOSE` 逐屏探测识别标志,命中点该屏关闭 area) | 无自上报(纯清场,零字段写操作) | 否(非终结):清完继续观察 node 序列 |
| 无注册表动作 op——开商店收起探针(`_try_collapse_open_shop`,观察 node 序列) | 画面 op 内置动作(点「货币战争-备战-开商店.按钮-收起」) | 无自上报 | 否(非终结):收起后继续 heavy 观察 |
| 无注册表动作 op——heavy 观察前的画面门(`_upper_screen_of`,观察 node 序列) | 画面 op 内置判定(不点击):入口 heavy 观察取的那一帧若被框架认成压在备战上的上层画面(名单 = `cw_obs_core.UPPER_SCREENS`),不读棋盘 | 无(不读棋盘、不写状态) | 是(本次访问结束):以「交回外循环重识别」返回主循环。入口认画面到取帧隔了几秒,战后延迟弹出的浮层(投资策略等)会盖上来,在它上面读棋盘读到的是空板;认不出上层画面的帧照旧 heavy 观察 |

单动作决策循环(`while True`,循环内零读屏——已登记例外 = CwActionObs 环内重观察,见下方通道行;无防御上限——不收敛 = 策略 bug 响亮暴露,不加兜底帽):

```
action = strategy.decide_prep_screen(状态容器 game state 直读;
           无实动作可发时 = CwActionObsParam(scope='outer_loop') → 返回主循环重新观察)
→ 参数校验(参数非法 = 拒绝执行 + 结束本次访问保留证据;执行前输入契约检查,非动作后判效)
→ 执行 _act_execute_default(机械执行,动作 op 自己写回执,发出即职责完成;
   动作事实走各动作 op 自上报,画面 op 侧无登记面)
→ 终结判定读注册表 action_op_class_for(action).terminal(终结 → _terminal_exit 结束本次访问)
→ op 自上报 report_action_<snake>_param(动作后逻辑态唯一更新点 = 上报函数单点,
   纯计算零读屏;下一动作决策读状态容器逻辑态)
   (直写帧代次 = 'none':同 visit 内续动作不重复触发方向刷新;
    CwActionObs(in_place) = 'full':访问内重观察 = 新观察写点,方向重估触发同入口帧)
```

- **重观察通道(CwActionObs,scope 选口径)**:`scope='in_place'` → 注册表派发 `CwActionObsOp` → 宿主 `reobserve_in_visit()` heavy 观察链重跑(漏斗直写状态容器 = 重新观察上报),帧代次标 full 后**决策环原地续跑**(不返回主循环,访问/段序号不重启);重观察见事件 overlay = `CwObsOverlayBail` 抛出、决策循环捕获返回主循环重新分发。`scope='outer_loop'` → 决策环参数校验之前拦截返回主循环重新观察(不进执行器/动作记录)。通道细则单一源 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §5。

- **动作全集**(备战域):OpenBox/OpenTome/OpenBookcard/CollectOre/MoveUnit/SellBench/SellDeployed/WearEquip/LevelUp/OpenShop/StartBattle/Obs(环内重观察,零点击零拖拽;通道细则 = 上方「环内重观察通道」行)(部署 = MoveUnit 统一拖动动作由动作发出点逐帧现算,穿戴 = WearEquip 原子,工具 = 工具原子类经 `CwActionToolUseOp`)。动作类型清单单一源 = `kernel/cw_vocab.py::CW_ACTION_TYPES`;注册表 = `operations/cw_op/cw_action_registry.py`(SellBench/LevelUp 注册行 = 备战域 op)。
- **逻辑态直写覆盖**(上报函数族申报):有字段写操作语义动作 = SellBench/SellDeployed/MoveUnit/LevelUp/CollectOre/PickStarTome/PickBoxCard(占席件选卡清槽:消费登记槽 logic 清被点开槽 = 占席件离席单一写端,溢出告警在场实机口径不写让实读承接)/OpenBookcard(不同态件:书册卡点开即离席,开件上报直写即离席写端)/**WearEquip(状态容器 equips 写 owned−1 + 目标角色 equips +1)**/工具原子七类(状态容器直写,权威版本 = `tool_use.py`)(各一上报函数,op 自上报单点);零写族 = OpenBox/OpenTome(开件拍零写,登记与声明携被点开槽)/OpenShop/事件线 pick 族集中 `zero_writes.py`(零写族 = 上报函数不写状态容器、消费真值归观察的动作类;截断点的发出帧零写入窗口;文件内唯一非零写例外 = 上列占席件选卡两件的前置清槽步)。规则全集 = 各动作上报函数 docstring(kernel/cw_action_report/ 与 zero_writes.py)。
- 段序号置位:访问入口 `strategy_state.cw4_segment_serial += 1`(访问 = 腾位拒绝结论的输入不变性段——段内输入不变,结论可复用;上一访问/上一域残留的续段 token/结论标志按序号不等自动失效)。
- 执行要点(交互陷阱):拖拽类 = 统一拖拽原语机械单发(确认 settle → hold 短拖 → 光标 parking,零判效——判效 = 执行侧判定动作是否生效,零判效 = 不判定、落地事实归下一帧观察;下同;零重试);CollectOre 批式一次全点 → 固定等待 2s 等飞行动画 → 自上报结束本次访问;席满未点开的晶矿由下一帧观察回补;LevelUp 逐帧单击至升满一级(发出面单击成本 = `xp_click_cost` 现算装载,失读回退 `kernel/cw_economy.py::XP_CLICK_COST_FALLBACK`)。细则 = [skills/sr-od-dev-currency-war/references/flow/action-op.md](skills/sr-od-dev-currency-war/references/flow/action-op.md) §5。

## 5. 终结与交回

- **StartBattle = 唯一完成态**:发出即终结返回主循环,外循环置战斗窗口(`_battle_ts` 置位 + `_battle_wait_active`,下轮战斗等待分支接管;`skills/sr-od-dev-currency-war/references/flow/loop.md` §4)。
- **OpenShop = 备战环终结**:执行 = 流程层商店访问编排(`_open_shop_phase` → 派发开店动作 op `CwActionOpenShopOp`、读它的结果 → `visit_open_shop`);开店 = 唯一普通形态,受限会话进出店同走本路径,访问内消费由策略侧自限。访问完成后经终结出口返回主循环(文档 = [shop.md](shop.md))。
- **OpenBookcard = 终结**:开卡即引入新事实(专家邀请函弹窗在场),返回主循环重新观察;原备战环入口清场代发通道撤销,发出点 = 策略器 entry ① 卡片分支。
- **OpenBox = 终结**(终结化):开箱即引入新事实(武装箱选择画面出现),返回主循环按该画面分发选卡 op;等待时长 = 注册表 `CwActionOpenBoxOp.terminal_wait`。
- CwActionObs(scope='outer_loop')通道(本帧无动作合法返回主循环重新观察)/ overlay 结束本次访问 / 终结动作;CwActionObs(in_place) 执行见事件 overlay = `CwObsOverlayBail` 返回主循环重新分发(画面路由归外循环);决策循环无防御上限(不收敛 = 逻辑态或策略 bug,响亮暴露,返回主循环由 stall 防线接管,不静默续跑)。
- 环让位重入契约:备战 op 结束后必须先返回主循环、由主循环重新识别画面;不允许备战分支内部直接再次进入备战。

## 6. 状态上报面

- 动作 → 上报函数:逐动作规格 = 各上报函数 docstring(备战域 = `kernel/cw_action_report/<snake>.py::report_action_<snake>_param`;dict 确认族到账 = `kernel/cw_exec_state.py::apply_confirm_effect`)。
- 席位单账直写:动作落地由上报函数直写主域字段(bench/deployed),无平行第二账;动作落地判定归观察边界对账(两态制:逻辑态直写 + 观察覆盖,失配 = 纠偏/失配告警,零决策不重执行);期望态暂存记账机制已随执行层状态类目停用。
- 观察写端:备战 heavy 观察的观察-only 字段由 `observe_prep_screen` 经统一写入口 `_gs_obs.observe` 直写(例:`GameState.chimera_garden`,值 None 时不写保现值;审计行 `kernel/cw_projection_audit.py` 记 `AUDIT_OBSERVATION_ONLY`;单画面观察读数不进 `DEFAULT_GS_SCHEMA`、不进 `_seed`)。

## 7. 子态与 overlay

- 子态「备战-开商店」:外循环「商店开画面」分支转交商店访问(文档 = [shop.md](shop.md));环入口 `_try_collapse_open_shop` 收起探针兜底漏帧。
- 锁定子态(策略锁定/遭遇锁定/主角锁定/茶歇锁定):`CwScreenPrepLockedReturn` 点右上返回按钮回各档对应页面(文档 = [prep_locked_return.md](prep_locked_return.md));锁定态帧不会被认成备战——备战的识别标志含右上角「数据银行」「数据统计」两个图标,锁定态上被返回钮盖掉;茶歇锁定态没有暗色蒙层、没有出战钮。
- overlay 覆盖:全部 overlay 在外循环先行分流;外循环认完画面以后才弹出来的 overlay 由入口重观察的画面门接住(`_upper_screen_of`:观察帧是压在备战上的上层画面就不读棋盘,交回外循环重识别);观察段 `obs.event_overlay` 非空 = 返回主循环重新分发(第三道)。

## 8. 守卫与防线

- 观察对账失配告警面在役:失配先经豁免/吸收分流,真失配停机;细则单一源 = [../flow/guards.md](../flow/guards.md) §5。

## 9. 遥测与测试面

- journal op 名 = 「备战」(dispatch 包装统一落 `[cw-op]` 主日志行);商店开画面分支分键 branch_shop_open_hit / branch_shop_open_visit_ok / branch_shop_open_visit_fail。
- 测试:动作注册表完备性与动作 op 契约(`operations/cw_op/test_action_registry.py`)、部署差分/定型(`strategies/impl/mandate_v1/deploy_diff/test_deploy_diff.py`、`deploy_search/test_search_deploy_target.py`)、prep 节点链写入(`operations/cw_screen/cw_screen_prep_observer/test_write_prep_node_chain.py`)等,测试面 = `sr-od-test/test/sr_od/application/currency_war/`。
- game 侧知识:过渡体系/战斗机制 = [../../../../game/currency_war/research/README.md](../../../../../game/currency_war/research/README.md);画面建档 = `assets/game_data/screen_info/currency_war_battle_prep.yml`。
