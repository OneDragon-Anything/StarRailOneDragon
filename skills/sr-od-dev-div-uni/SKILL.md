---
name: sr-od-dev-div-uni
description: 当在 StarRailOneDragon 仓库开发或维护差分宇宙自动化（应用标识 `div_uni`）时用——写差分宇宙的 op 或应用、排查差分宇宙的运行问题、定差分宇宙流程里的规范，秘技点的使用、层内怎么走都以本 skill 的规范为准。凡是「差分宇宙怎么写」「差分宇宙卡住了」「差分宇宙秘技点怎么用」「差分宇宙的某类站（事件/铸造/冒险这些）怎么做」「差分宇宙的层里怎么走（层操作单元、层内状态、按排交互）」「给差分宇宙补开发规范」「差分宇宙自主推进怎么开、怎么验、红线是什么」都用，即使没明说。英文：Divergent Universe automation, technique point usage。开发模拟宇宙本体（非差分宇宙）→ sr-od-dev-sim-universe；玩法规则、配队、怎么打 → sr-od-game-coach；op 与应用的通用写法 → od-dev-write-operation、od-dev-write-application；画面建档 → od-dev-screen-onboarding；版本更新整体适配 → sr-od-dev-version-update-adaptation。
---

# 差分宇宙自动化开发

## 1. 这个 skill 管什么

差分宇宙（游戏内官方玩法名）是和模拟宇宙同源的一种探索式玩法：人物在场景里直走、撞进战斗，也能在场景里放秘技（角色不进战斗、在场景里放的特殊技能，消耗秘技点）。差分宇宙自动化应用的应用标识是 `div_uni`。

本 skill 是差分宇宙开发的规范入口。规范（怎么做、不许怎么做的约定）有两处：秘技点的使用在本文件 §2；层里怎么走的规范单独一篇 `references/层操作单元规范.md`——人物进了一层到按随意门这一段怎么做、失败了怎么办、状态记在哪，写层操作单元、定层内操作规范、排查层内走动问题时读它。以后的新规范按内容放本文件或 `references/`。自主推进的差异点（目标、验证轮、红线、识别模型）单独一篇：`references/自主推进.md`，入口见 §4。差分宇宙的祝福、奇物等游戏数据放哪、怎么重新生成，见 §3。每类区域站怎么做、会遇到什么，是核实过的事实，按类拆在 `references/`（索引见 §1.2），做对应类型的流程或排查站内问题时按需读。

### 1.1 词汇

文档和 op 状态里反复出现的词：

- **站 = 区域**：一局差分宇宙由 13 个区域组成，分 3 个位面（一局里的三大段）；本项目文档口语叫「站」。
- **出生点**：每一站进站时人物的固定位置，朝向正对本站的随意门；`DivUniReturnToSpawn` 回到这里。
- **攻击框**：敌人身上的红色圆圈准星，识别模型认出的「界面提示可攻击」「界面提示被锁定」两类界面提示（不是敌人本体的框）。敌人出了画面还在攻击范围里时，准星压在画面边上（半个）。
- **随意门**：每站出口的粉色门，按交互键进下一站。
- **门醒 / 门睡**：门顶小三角 ▼ 是醒，能进下一站；门顶「Zzz」是睡，这一站的事没做完。门板的橙色亮边醒睡都会有，不能当依据。`analyze_screen` 在「差分宇宙-探索」上的 `door_state` 读的就是它，读不到为空。
- **宇宙碎片**：对局内的货币，战斗和过门会给，站里的一些交互和商店花它。
- **站点卡**：「选择下一站」页抽的卡，卡面写区域类型和等级，选一张决定进哪一站。
- **储蓄间**：「选择下一站」卡面上见到的第 13 种区域类型，站点里面没进去过。
- **面具 / 愿力**：面具是对局的全局加成（开局在「欢愉假面」页选）；愿力攒满升级面具（过门时弹「面具升级」「愿力满盈」），升级时选「奇迹」。选面具页显示的名字和对局里显示的可能不一样（实机见过同一个图标在两处分别叫「点子王面具」「贪吃面具」）。
- **一局**：操作单元 `DivUniRunGame`。从开局后的第一个选择页（「欢愉假面」页）或者续局的对局探索开始，一站一站走到通关结算页或者失败收场。一站里的动作交给层操作单元（`references/层操作单元规范.md`）；认层、过门以后的页面、选下一站、暂离重进、结束整局都由一局调度。设计正本在 `docs/develop/sr_od/application/div_uni/run-game.md`。
- **认层**：一局进到一站、人物站在对局探索时，读画面左上角那一行字（「(3/13) 第一位面-事件」这样），认出这一站的类型和站数（第几站、一共几站）。
- **过门 / 过门弹窗链**：按了随意门进下一站叫过门。按完门到「选择下一站」页以前，游戏连着弹出的页面（面具升级、站点卡升级、信标已部署这类）叫过门弹窗链，由 `DivUniReachNextStationPage` 一页一页关到「选择下一站」页。

### 1.2 区域文档索引

| 文档 | 什么时候读 |
|---|---|
| `references/区域-战斗.md` | 普通战斗站；整条链、门和攻击框的通用规律都在这篇，先读它 |
| `references/区域-精英.md` | 精英站：战后多一页选择奇物、秘技用法不同 |
| `references/区域-首领.md` | 首领站：战后页面链最长、首领位置不从卡组抽 |
| `references/区域-事件.md` | 事件站：一到两个画框、全做完门才醒；有层操作单元 `DivUniRunEventRegion`（走到画框跟前按交互键 `DivUniApproachEventFrame` → 做完事件页 `DivUniDoEventPage` → 走到门前按门；画框的识别类别训出来以前只靠提示走） |
| `references/区域-奖励.md` | 奖励站：一到两个事件画框，全做完门才醒；「F 事件」触发位置随图变 |
| `references/区域-异常.md` | 异常站：触发点在画框旁；没有走通过 |
| `references/区域-财富.md` | 财富站：门不睡、流程最短；贵重战利品直接给碎片，蓝色机器能抽奖；有通用的层操作单元 `DivUniRunPassThroughRegion`（走到门前按门，路上的东西不碰） |
| `references/区域-商店.md` | 商店站：方程商店或奇物商店（站里开哪种不固定），不买东西门也醒；有通用的层操作单元 `DivUniRunPassThroughRegion`（走到门前按门，不买东西） |
| `references/区域-冒险.md` | 冒险站：限时挑战；等级 1/2 两张图的流程一样，`DivUniRunAdventureRegion` 能全程走 |
| `references/区域-铸造.md` | 铸造站：加权奇物装配和花宇宙碎片的服务；画框事件做完门才醒，等级 2 要两个画框都做完 |
| `references/区域-休整.md` | 休整站：门不睡，站里有复活装置；只进过一次；有通用的层操作单元 `DivUniRunPassThroughRegion`（走到门前按门，不用复活装置） |
| `references/区域-空白.md` | 空白站：空站，楼门口台阶上就是门、门醒；只进过一次；有通用的层操作单元 `DivUniRunPassThroughRegion`（走到门前按门） |
| `references/旅行指南.md` | 「旅行指南」对话框里站点卡和信标的条目原文；做选下一站的策略、遇到不认识的信标、要看某种站点卡各个等级的效果时读 |

一张地图会承载不同的站类型（篮球馆图见过铸造、奖励两种，秋天街道图见过事件、奖励两种），地图名不决定站的类型。这些站只写实机核实过的内容。还没进去过、没有文档的：储蓄间（官方名，贪吃面具的专属区域）、转化（第一/二位面首领战后的「过量转化」关）、奇遇（官方教学：稀有且强大的区域）。等实机摸过再写。

已加载后先分清去哪：

- 开发的是模拟宇宙本体（非差分宇宙）→ `sr-od-dev-sim-universe`。
- 问的是玩法规则、配队、怎么打 → 不是开发任务，归 `sr-od-game-coach`。
- 本 skill 没覆盖的差分宇宙环节：op（框架里的单个指令，Operation）和应用的通用写法按 `od-dev-write-operation`、`od-dev-write-application` 做；涉及游戏机制该怎么处理还没有定论时，先把现象和证据整理清楚交给负责人定，不猜着改。

## 2. 规范：秘技点的使用

差分宇宙的探索场景由一块块区域组成，人物直走会进以战斗为主的区域。秘技点怎么用，先看对局里能不能补。

### 2.1 规则

**先分清「能不能补」**：秘技点不够的时候，对局里能不能靠吃零食「奇巧零食」把点数补回来。能补和不能补，用法不同：

- 能补：秘技随便用。普通、精英、首领三类区域都用秘技开战，点不够了吃零食补。
- 不能补：秘技点只花在普通战斗区域的小怪上。精英区域和首领区域不放秘技。

**普通战斗区域**，能不能补都一样：

- 只按方向键往前走，不转镜头（出生时的朝向就对着这一站的目标和门）。边走边用模拟宇宙的识别模型认「攻击框」。攻击框指模型认出的「可攻击」「被锁定」两种界面提示框（敌人进入攻击范围时画面上出现的提示），不是敌人本体的框——敌人本体被自己角色挡住时认不出，提示框照样认得出。认到就进战斗。走的时候要一直认（`analyze_screen` 的 `attack_boxes`），不要走一段再停下来认。
- 用秘技开战，秘技点花在小怪上提速。

**精英区域、首领区域**：

- 往前走，认出攻击框就停下。
- 能补就用秘技开战；不能补就不放秘技，直接进战斗。理由：点数补不回来的时候，精英战、首领战用秘技提速不多，留给小怪更划算。

**op 里怎么判「能不能补」**：看项目已有的「吃不吃奇巧零食」开关（`use_quirky_snacks`，在 `src/sr_od/config/game_config.py`）。开着按能补做，关着按不能补做。开着但补点的时候没有零食可吃，这一局后面都按不能补做。

### 2.2 依据（游戏机制）

规范靠下面这些游戏机制成立。「查到的」是官方词条或资料原文能对上的，来源链接给维护者版本更新后复核用；「实机核到的」是在对局里实际看到的。

查到的：

1. 秘技点上限 5，均衡等级越高上限越高。来源：HoYoWiki 官方教学词条「秘技与秘技点」（https://wiki.hoyolab.com/pc/hsr/entry/1115）。
2. 差分宇宙对局里默认不能使用消耗品；要点亮灵感回路（差分宇宙的常驻技能树，用探索获得的灵感点亮）里的「便携食品」节点以后才能用消耗品；阈值协议（难度 5「俯瞰大地」的折磨难度档，和协议突破的 Ⅴ1–Ⅴ8 档）生效时「便携食品」失效。来源：BWiki 差分宇宙页灵感回路节（https://wiki.biligame.com/sr/差分宇宙）。
3. 消耗品里能回秘技点的是奇巧零食：使用后立即回复 2 点秘技点。来源：BWiki 词条「奇巧零食」（https://wiki.biligame.com/sr/奇巧零食）。
4. 场景里的可破坏物能回复秘技点（击破物件可随机获得宇宙碎片、回复生命值或恢复秘技点）。来源：HoYoWiki 模拟宇宙教学词条（https://wiki.hoyolab.com/pc/hsr/entry/1003）。
5. 商店、休整这类区域里有秘技点罐（打碎回复秘技点的可破坏物），奇遇区域也有；每区几个罐的资料偏旧期，以实机为准。来源：萌百「差分宇宙」条目（https://zh.moegirl.org.cn/差分宇宙）。
6. 「进入区域时回复全部秘技点」是奇物「水上书」的效果，不是默认行为。来源：BWiki 奇物一览（差分）（https://wiki.biligame.com/sr/奇物一览（差分））。

实机核到的：

7. 进入下一个区域时秘技点不回满；暂离对局再继续，秘技点保留。所以同一区域里多场战斗共用同一池秘技点（奇物「水上书」的「进区域回满秘技点」、藏品「英雄的足迹」的「进首领区域回 2 点」也因此才有价值）。
8. 对局的暂停菜单里没有消耗品页签，也没有「快速恢复」按钮。对局里吃零食只能走快速恢复弹窗（秘技点不够时游戏弹出的窗口，可以在里面吃消耗品）。
9. 秘技打中敌人会直接进战斗，打完照常弹「选择祝福」；附近没有敌人时按秘技，点数不变。
10. 秘技的距离只用黄泉试过：打中的那几次，敌人都在人物正前方约 2~5 米内；更远的按过多次都没打中，原因没分开验证。按键要按住约 0.15 秒，按 0.1 秒那次打空了。别的角色的秘技没试过。打中扣 1 点，打空不扣。
11. 秘技点可能到不了 0。有一局里，点数该归零的那三次击杀，打完以后点数都变成 2 而不是 0。所以秘技点不足时游戏弹的快速恢复弹窗，那一局里一次都没弹出来。是哪件东西在归零时把秘技点补回 2 点，没查清；别的局里不一定一样。

### 2.3 现成实现（写 op 从哪起步）

模拟宇宙这边已经有完整的「秘技开怪 + 零食补点」实现，差分宇宙直接复用：

- 秘技开战主流程 `SimUniEnterFight`（`src/sr_od/application/sim_universe/operations/sim_uni_enter_fight.py`）：用识别模型认攻击方向，配置开了 `technique_fight` 就用 `UseTechnique` 秘技开战；秘技点不足弹出的快速恢复弹窗由 `_fast_recover` 兜底。
- 差分宇宙的战斗 op `DivUniEnterFight`（`src/sr_od/application/div_uni/operations/run/div_uni_enter_fight.py`）：参数 `technique_first` 开着时，认到攻击框、读到的秘技点大于 0 就先按秘技，否则直接攻击；秘技点不足弹出的快速恢复弹窗只点「取消」，不吃零食。按过以后要等到这一场打完才交回：回到对局探索且连续 2 秒没有攻击框才算完；楼层画面上又出框就接着打，没有攻击框也先点攻击（原地、不横移、不转镜头、不用秘技；这段时间不读门的状态）。按下去 2 秒以后提示框还在原处就是没打中，交「按了秘技和攻击都没打中(提示框还在原处)」。做完事件页的操作单元在战斗画面上调它时传 `caller_saw_battle=True`（调用方已经看到战斗画面，不再从头等认出战斗画面）。§2.1 的用法由调用方传参决定：普通战斗区域传 True；精英、首领区域能补就传 True，不能补传 False。
- 秘技通用 op（`src/sr_od/operations/technique.py`）：`UseTechnique`（施放一次秘技，秘技点不足自动处理快速恢复弹窗；`trick_snack=True` 时只吃奇巧零食）、`FastRecover`（快速恢复弹窗吃零食，处理「暂无可用消耗品」「使用满了」两种分支）、`CheckTechniquePoint`（读当前秘技点数）。
- 画面建档（保存识别区域的项目配置，screen_info）：`assets/game_data/screen_info/normal_world.yml` 的「秘技-点数-1/2」「秘技-快捷键」（差分宇宙探索画面右下角的秘技界面和这套区域位置吻合）；`assets/game_data/screen_info/fast_recover_dialog.yml` 的快速恢复弹窗区域。
- 相关配置：`technique_fight`（秘技开战开关，默认关）、`technique_only`（只用秘技开怪）在 `src/sr_od/application/sim_universe/sim_uni_challenge_config.py`；`use_quirky_snacks`（吃不吃奇巧零食）在 `src/sr_od/config/game_config.py`。奇巧零食库存由对局外的合成应用 `src/sr_od/application/trick_snack/` 负责，差分宇宙不用新实现。

复用前提：

1. 识别模型按需建：模拟宇宙的识别模型在两个模拟宇宙识别方法（`sim_uni_detect`、`sim_uni_combat_detect`）第一次被调用时由检测器建，用它的 op 只管调这两个方法，不自己加载（`docs/develop/sr_od/screen_state/yolo_screen_detector.md` §2）。
2. 秘技点读数不经过画面识别：`get_technique_point` 按「大世界」画面档里「秘技-点数-1/2」区域的坐标直接裁图认字，对局探索画面上这块位置相同，照样读得到。
3. 对局里的快速恢复弹窗没触发过（§2.2 第 11 条）。它长什么样、能不能吃零食还没核过，见 §2.4。
4. 零食能不能吃是账号状态：点亮「便携食品」且阈值协议没挂上才有零食可用；没点亮时 `FastRecover` 会走「未匹配到奇巧零食 → 取消退出」分支，不会卡死，但秘技点补不上。账号处于哪种状态以实机为准。
5. 差分宇宙自己有认画面的函数，在 `src/sr_od/application/div_uni/div_uni_screen_state.py`：`get_div_uni_screen_state` 认当前停在一局会遇到的哪一页（17 种状态），`get_div_uni_settle_state` 认结算页是通关的还是中途被结算的。认的先后是约定、不能调（结算页最先；暂停菜单、说明弹窗先于对局探索；对局探索先于大世界）。要分「在大世界」还是「在差分宇宙探索」用它，不靠模拟宇宙的画面状态机。
6. 一局和层操作单元：一局 `DivUniRunGame`、战斗类、冒险层和事件层的层操作单元在 `src/sr_od/application/div_uni/operations/run/`（`div_uni_run_game.py`、`div_uni_run_combat_region.py`、`div_uni_run_adventure_region.py`、`div_uni_run_pass_through_region.py`、`div_uni_run_event_region.py`）；走到事件画框跟前按交互键是同目录的 `div_uni_approach_event_frame.py`；认层（`read_region_type`、`read_station_progress`）在 `div_uni_run_utils.py`。三者的分工和约定见 `docs/develop/sr_od/application/div_uni/run-game.md`。

### 2.4 还没核到的

下面这件事还没有实机结论，写差分宇宙 op 时遇到，先把证据整理清楚交给负责人，不猜着执行：

- 对局里的快速恢复弹窗长什么样、能不能在里面吃奇巧零食、和 `fast_recover_dialog.yml` 是不是同一套界面。这个窗口在对局里还没触发过。op 遇到它弹出来：先存一张截图，只点「取消」，不选任何消耗品，再把截图交给负责人。

## 3. 游戏数据与策略配置

差分宇宙里会出现在「选择祝福」「选择奇物」等页上的条目数据，放在 `assets/game_data/div_uni/` 下五个文件里，由 `DivUniService`（`src/sr_od/services/div_uni/div_uni_service.py`）懒加载读取：

| 文件 | 内容 | 条目字段 |
|---|---|---|
| `blessing.json` | 祝福（全赛季） | 名称 / 星级 1~3 / 命途 / 在用赛季 `seasons` / 效果原文 / 强化后效果 |
| `curio.json` | 奇物（普通 + 加权） | 类别（普通 / 加权）/ 星级 / 是否负面 / 细分类别 / 在用赛季 / 效果原文 / 强化后效果 |
| `equation.json` | 方程（各赛季各一条） | 星级 1~4 / 在用赛季 / 两条命途各自的需求数 / 效果原文 |
| `mask.json` | 面具 | 介绍 / 描述 / 愿力获取 / 面具效果 / 实装版本 |
| `event.json` | 事件和选项 | 事件名、类型、实装版本、在用赛季；每个选项的标题行、说明、适用模式、来源；来源写「BWIKI / 实机补录 / 实机覆盖」 |

用法要点：

- 条目是原样 dict；按名称查（精确 + 相似）、按编号查、按命途 / 星级 / 类别筛的方法见 service 的 docstring。识别到 OCR 脏名时用 `fuzzy=True` 查。
- 每个条目的 `seasons` 标它在哪些差分宇宙赛季可用；只取当期（乐园漫记）在用的池子时，按 `seasons` 含 `'乐园漫记'` 过滤。差分宇宙的祝福和模拟宇宙的祝福**不是同一套**，模拟宇宙的祝福不在这张表里。
- 数据来源是 BWIKI（玩家编辑站）的结构化查询；官方 wiki（国际服 HoYoWiki）有同域条目索引（祝福 menu 155 / 奇物 menu 148 / 加权奇物 menu 156 / 方程 menu 154+184）但效果原文不全，所以效果文以 BWIKI 为准。BWIKI 可能滞后或录错，版本更新后重拉时，先拿官方 wiki 的条目名单对一遍数量。
- 识别祝福页、奇物页会返回识别到的选项，对不上数据表时是 None。
- 事件表由生成脚本从 BWIKI 生成，生成时读一份手维护的实机覆盖表 `scripts/div_uni_event_overrides.yml`；实机核对出的差异写在覆盖表里，重跑不会冲掉。
- 事件表是手维护和脚本生成混出来的，和四个纯生成的表不一样：改实机口径改覆盖表，不改 `event.json`。
- 选祝福、选奇物、选方程的 op（`DivUniChooseBless` / `DivUniChooseCurio` / `DivUniChooseEquation`）用和画面识别器同一套读卡函数读本页的卡，按当前策略配置的优先级名单挑。名单里的按名单先后排前面；名单里没有的排后面，祝福和奇物在名单外比星级（同星级取左起第一张），方程取左起第一张、不比星级。奇物另有两个条件比名单更优先：黑名单里的奇物排所有卡的最后；负面奇物排在非负面的后面（各自那一档里再按名单、星级排）。名单是空的、或拿不到配置，等于原来的规则。挑卡规则和事件选项的策略纯函数都在 `src/sr_od/application/div_uni/operations/run/div_uni_strategy.py`：挑祝福 `pick_bless`、挑奇物 `pick_curio`、挑方程 `pick_equation`，事件选项认清单 `match_option`、排序 `plan_event_options`。

重新生成（版本更新后数据变了才跑，要外网）：

```shell
uv run python skills/sr-od-dev-div-uni/scripts/fetch_bwiki_div_uni.py   # 拉 BWIKI 缓存到 .debug/game_data/div_uni/wiki/
uv run python skills/sr-od-dev-div-uni/scripts/build_div_uni_data.py    # 缓存 → 五个数据文件（校验不过不写盘）
```

### 3.1 策略配置

差分宇宙自动化按用户定的取舍选东西（事件选项、祝福、奇物、方程的优先顺序，进什么商店、买不买名单外的），放在 `config/div_uni/strategy/`：一份配置一个文件、文件名就是配置名（可用中文）。出厂自带四份默认配置（`默认-通用.sample.yml`、`默认-耀变流.sample.yml`、`默认-逆会心流.sample.yml`、`默认-基础伤害流.sample.yml`）：`.sample.yml` 是框架认的样本名，只读、随软件更新；用户复制一份出来（去掉 `.sample`）改自己的，升级互不冲掉。配置类 `DivUniStrategyConfig`（`src/sr_od/application/div_uni/div_uni_strategy_config.py`），加载即校验（事件清单结构、商店种类、开关、三份优先级名单（每条是文字、不重复）、黑名单和优先级不重叠），不对抛 `ValueError`；名字在游戏数据表里对不上的条目不报错、只是不生效。配置由人维护，不用脚本重新生成。

十个字段：

| 键 | 类型 | 默认值 |
|---|---|---|
| `event_option_priority` | 表：`prefer`、`avoid` 两个名单，每条带 `event`、`option` | 出厂名单（四份默认配置相同） |
| `shop_type_priority` | 名单 | `['祝福商店']` |
| `level_type_priority` | 名单（区域类型名，站点卡卡面右下角） | 出厂顺序：战斗、精英、事件、财富、商店、空白、休整、奖励、铸造、储蓄间、异常、冒险 |
| `bless_priority` | 名单（祝福全名） | 出厂名单 |
| `curio_priority` | 名单（奇物全名） | 出厂名单 |
| `curio_blacklist` | 名单（奇物全名） | 出厂名单：自动化体验、银河大乐透、钢筋铁骨按摩器 |
| `equation_priority` | 名单（方程全名） | 出厂名单 |
| `bless_buy_priority_only` | 开关 | `true` |
| `curio_buy_priority_only` | 开关 | `true` |
| `equation_buy_priority_only` | 开关 | `true` |

「选择下一站」的操作单元 `DivUniChooseNextStation`（`src/sr_od/application/div_uni/operations/run/div_uni_choose_next_station.py`）传 `follow_priority=True` 时按 `level_type_priority` 挑站点卡：类型在名单里排得最靠前的优先，同类型取左起第一张，抽到的卡都不在名单里（或名单是空的）选左起第 1 张。它另有一个参数 `runnable_types`（能走的类型名单），只在 `follow_priority` 开着时起作用：传了就先筛出这一页里能走的卡（类型读得出、且类型在名单里的卡），有能走的卡就只在能走的卡里按 `level_type_priority` 挑，挑不出取能走的卡里左起第一张，不回参数的序号；能走的卡一张都没有、或名单是空的，照前面的办法挑。一局发起时传有层操作单元的几种层（战斗、精英、首领、冒险、事件、财富、商店、休整、空白）。黑名单里的奇物：选奇物页不选、商店不买、铸造站不装配（商店购买、铸造站装配还没做，名单先存着）；选奇物页一页全是黑名单里的奇物时，照原来的规则挑一张，并记一条警告。「当前用哪一份」按账号记在 `DivUniConfig.strategy`（`src/sr_od/application/div_uni/div_uni_config.py`，文件 `config/<账号>/div_uni.yml`，默认「默认-通用」）；操作单元经 `ctx.div_uni_strategy_config` 拿当前生效的那份。记的名字在目录里找不到时记警告、退回「默认-通用」。

名单接到操作单元的情况（没接的字段先存着，配置照常校验）：已接的是 `level_type_priority`（选下一站挑站点卡）、`bless_priority`、`curio_priority`、`curio_blacklist`、`equation_priority`（选祝福、选奇物、选方程三个操作单元按名单挑卡）和 `event_option_priority` 两份名单（做完事件页的操作单元 `DivUniDoEventPage` 按名单排出尝试顺序、逐个试；拿不到配置时当名单是空的）；还没接的是 `shop_type_priority`、三个「只购买优先级」开关（商店购买还没做）。

## 4. 自主推进

差分宇宙的自主推进按公共 skill `od-dev-agent-autonomous-mode` 的默认模式走。差分宇宙自己的部分只在一篇：目标（bot 的自动运行，不设策略复盘）、验证轮的做法与报告骨架、实机红线、识别模型这条线。开启或推进差分宇宙自主推进、要发实机验证轮时，读 `references/自主推进.md`。实机验证用一局的操作单元 `DivUniRunGame` 跑、开关 `stop_on_fail` 开着（层操作单元失败时它不自己暂离、不结算，停下来把局面交还给接手的 agent）；做法在 `references/自主推进.md` §2。
