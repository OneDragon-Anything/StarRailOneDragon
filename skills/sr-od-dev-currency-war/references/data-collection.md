# 游戏数据采集全景(来源/生成器/运行时钩子)

> SKILL.md §单一源地图 的数据侧展开。读者 = 智能体;适用于:查某个数据域从哪来、版本更新重采、盘点采集钩子。

## 总原则

- **权威序**:游戏内图鉴(数据银行)/plaza 官方 API > 米游社百科 > 社区攻略(多篇交叉才可用)。
- **铁律**:所有影响玩法的游戏数据/描述/效果一律存盘作参考,标来源(content_id/URL+版本)——策略代码以这些为地基,别引用了不落盘。
- **遇不懂的游戏知识先搜再写**:机制/数值/规则/上限不懂就先查米游社/wiki/图鉴核实 → 补进玩法 doc,别凭猜硬写——凭猜测写的机制进代码会成为错误的判断依据。
- **两层架构**:数据层(`assets/game_data/cw_*/` 的 JSON,生成器产物勿手编)+ 判断层(人维护,cw_comps 评级/cw_investments 经济建模等)——改数据文件前先查 skill scripts(`skills/sr-od-dev-currency-war/scripts/`)是否有该文件的生成器(产物勿手编,改生成器再重跑)。
- **版本更新**:重跑生成器看内建 diff(角色/投资/羁绊/装备/聚类全家,见 skill scripts 各脚本)→ diff 驱动复核。

## 一、plaza 官方 API 直采(免登录公开接口)

基址 `act-api-takumi.miyoushe.com/event/rpgcurrencywar/game`,header `x-rpc-currencywar-tourn: tourn`:

| 域 | 生成器(skill scripts/) | 产出 | 采集要点 |
|---|---|---|---|
| 角色 | `gen_plaza_chars.py` | 三件落盘产物:角色注册表(`assets/game_data/cw_character/characters.json`,官方条目数组;每条含 `skills` 技能块——官方 `role_list[].skills` 镜像,各星级段原文相同只存一份)+ 立绘模板(`assets/template/cw_character_avatar/`,与主游同构命名)+ 掉出名单 diff 报告(`dropped_v<版本>.md`,分纯角色掉出/系统单位迁出两类,新版本不再出现的角色以它为唯一记录出口);对拍显式传参 `--check-only`(数据文件 vs config 快照逐字段含 skills,不一致**非零退出**;main 默认产数据不跑对拍);`--config <快照>` 离线读缓存不直连、`--skip-templates` 跳过立绘模板步(走网络并写 assets)——数据面重跑(只产 JSON)用这两个参数 | config API;**同名多档各一条**(星神★阿哈 4/5/7 费);`•`(U+2022)→`·`(U+00B7) canon 归一(归一单一源),产出条目名字含 • 直接报错;技能守卫:`front_back_type` 仅 Front/Back、星级段原文不全等 / 原文空即报错停手 |
| 角色 BWIKI 数值层 | `gen_bwiki_chars.py`(`--pages-dir` 离线重跑、`--check-only` 对拍不一致非零退出) | `assets/game_data/cw_character/bwiki_chars.json`(对象三键:`chars` 键集 + `gaps` 无数据名单 + `fetched_at` 抓取日期)+ 逐页快照(`.debug/game_data/currency_war/bwiki/char_pages_v<赛季>_<日期>/`)+ 缺口报告(`char_gap_v<赛季>_<日期>.md`:缺口分档 + 守卫违规/无标题页/动态尾缀三组人工过目信号) | BWIKI 角色页逐星数值(官方 `skill_stars` 不带数字,此层补货币战争逐星百分数/状况/星魂/专光/逐星属性;玩家编辑站,可能滞后于版本或与游戏实际有出入);页名清单匹配(prefixsearch 全量)、间隔号页名形态与归一、赛季节选择(剥注释先行)、跨源锚守卫(前缀全等 + 「当前…：…」型尾缀白名单),守卫违规轮不落数据文件(人工裁定后重跑,数据文件恒为干净轮产物);BWIKI 接口与限流见 sr-od-official-api 的货币战争一文;换季改生成器 `SEASON_SECTION` |
| 投资策略/环境 | `gen_plaza_invest.py` | `assets/game_data/cw_invest/invests.json`(两键 `augments`/`portals`,298+73) | 数字 id 稳定主键;效果官方全文去富文本 |
| 羁绊 | `gen_traits.py`(`--refresh-bwiki` / `--refresh-wiki` 重拉社区源) | `assets/game_data/cw_trait/traits.json`(29 条按 trait_id 稳定键 + 消费侧名索引,含 `remarks` 补充说明、`variants` 局内多规则、`desc_source` 文案来源;默认 dry-run 预览,`--land` 落库)+ 中间产物(traits_intermediate_v<版本>.json)+ 多源合并/成员对拍报告(stdout) | 多源聚合生成器+对拍一体:骨架字段(trait_id/trait_name/trait_type/members/count_mode/tiers/quality)恒取官方攻略广场 config + Hot 帖聚合(trait_type 0/1/2 = 29 条,type 3 主角光环专属不进本域;role_ids 经 CHARACTERS 派生映射 fail-closed 翻译 + 成员对拍 + count_mode 双向引文校验);文本字段(simple_desc/layers[].trait_desc/remarks/variants)分别解析 BWIKI 羁绊页(批量 revisions 一次拉全、赛季切节、切换板多规则)、米游社 wiki 频道 240(介绍+分级+备注+质量门禁)与攻略广场(图标标签前后缀防重复补名、剔除实时计数行),按 `DESC_SOURCE_PRIORITY`(bwiki > miyoushe_wiki > plaza)结合显式指定表 `DESC_SOURCE_OVERRIDES`(如巡海游侠因 BWIKI 滞留上赛季而锁定 plaza)与档位一致性门禁合并;任一硬对拍不一致非零退出 |
| 装备 | `gen_equip_registry.py`(`--refresh` 重拉官方配置和 BWIKI) | `assets/game_data/cw_equipment/equipments.json`(127 = 官方 105 + 合成材料 11 + BWIKI 9 + 手工登记 2;手工登记输入 = `equip_extra.json`) |**v4.7 起 config 单源直灌**:官方分类名直落(官方类别,加合成材料按官方材料条目上的类别名:简易装备 8、钻石 2、「?」1)、desc 即效果全文、compose_list 即合成链、properties 即结构化属性;旧图鉴 OCR 校正链退役;**官方表里没有的装备**(现 = 骇客改件 9 件)从 BWIKI 取本季页面(快照 `.debug/game_data/currency_war/bwiki/`,来处记 `bwiki:<页面名>`;它是玩家编辑站,效果原文可能和游戏有出入);没有任何在线来源的手工登记。字段的规矩、BWIKI 页面怎么读见 [equipment-definition.md](equipment-definition.md),BWIKI 接口见 sr-od-official-api 的货币战争一文 |
| 主角光环 | `gen_plaza_spot_lights.py` | `assets/game_data/cw_spot_light/spot_lights.json`(82) | config 单源直灌(spot_light_list + spot_light_tag_list 标签枚举);suitable_roles 生成期经角色注册表 fail-closed 翻译(依赖角色域先闭环);base 事实层落库即闭环,选光环策略建模无消费点不建。例外:特殊羁绊授予型 5 条(从师/连携追击/星狩誓言/四维狂潮/救世主)官方效果止于冒号,冒号后的正文人工登记在生成器 `DESC_SUPPLEMENTS`(逐字抄自社区 wiki 的游戏原文转录 BWIKI「主角光环一览」,非官方页面);重跑时 `check_supplements` 对账,id 掉出 config 直接报错 |
| 实战阵容 | `gen_plaza_comps.py` | `assets/game_data/cw_plaza/plaza_comps.json`+plaza_meta | lineup/index match_hard,过滤版本/KOL 沙盒/过期 → is_carry 聚类 |

## 二、游戏内图鉴实采(权威,需实机)

| 域 | 方式 | 要点 |
|---|---|---|
| boss 图鉴 | 用户截图批 → OCR → 人判 tag | `cw_enemy/enemies.json` 机制词条(20);俗称→规范名映射用户核对 |
| 刷新概率表 | 实机 OCR | `cw_shop_odds.REFRESH_PROB`(Lv1-10×费,行和=100% 校验);入口=商店面板底部百分比条弹窗 |
| 牌池副本数 | 攻略+用户确认 | 1/2费=27、3-5费=9(非 3 倍数的版本档**弃用**——3合1 机制决定均 3 倍数,判据可复用) |

## 三、运行时自采(边跑边采)

| 域 | 机制 | 状态/删留条件 |
|---|---|---|
| **敌人词缀效果** | `HandleBriefing` 简报 OCR → `cw_enemy/affix_effects.json` 自写 | 常驻:采新不覆盖旧(静态数据已有值更可信,divergent 只 log+截图待 review);写回数据文件不影响已加载视图(重新加载后生效);人可直接编辑校准、也可补全画面上没采到的词缀(文字抄自社区 wiki 的游戏原文转录,如 BWIKI「竞争对手一览」的敌人词缀表)。新词缀的效果文字带「金币」「小队生命值」等改写面的,要在 `kernel/cw_affix_effects.py` 申报(SPEC 或点名豁免),否则该模块导入时报错 |
| **节点奖励明细(基础奖励+连胜档金)** | `prep_director._probe_node_reward`:备战点六边形(商店按钮左)→截图(`cw_reward` 前缀)→ OCR 全文记 log(`[cw][reward-probe]` 行)→关弹窗 | **临时采集埋点(用户交办,采集完成后删除)**:capture-only;采集目标=位面 1 第 3-8 轮**基础奖励真值**(该段零弹窗样本;已采 7 帧=1-1=3、1-2=4、1-9=5、2-1×4=5,判读见 `docs/game/currency_war/research/economy.md` 实测表),连胜各档**金额**真值表仍是待采集目标;判读入口=log 行+shots;采完埋点整段删除、本行一并清理 |
| **连胜档金真值(结算屏)** | `cw_settlement_obs`:连胜≥3 存整屏(`streak_gold_stN` 前缀) | **临时钩子,采齐删**:与上方六边形钩子同目标两路采集(结算屏「获得金币总览」分连胜行) |
| **未识别商店卡** | `shop.py` 停机钩子:全 unknown 且重读 2 帧不自愈 → 停机留画面 | 保留(真未知兜底:新版本新卡/非角色内容);触发时按调研档案排查序走(防抖自愈=瞬时帧) |
| **未识别节点图标** | 备战顶部节点行的未来格,图标在官方节点图标库(`cw_node_icon_matcher`)里对不上 → 裁图标存盘 | 新节点类型的前置检测(新节点类型如扑满);判定用 HSV 颜色三分法而非单一特征(亮/暗两态的 V 值有重叠,单特征会误判) |

### 已定值的经济常量(采集→真值已闭环;记「凭什么信」)

| 常量 | 值的依据 | 残余缺口 |
|---|---|---|
| `streak_gold` 连胜档金 | 奖励弹窗 VLM 判读 + 六边形弹窗 OCR 复核 | 各档金额的独立复核(上方两钩子采齐后终验);~~cw_sim 注释与 cw_economy 双表冲突~~ **已解决**:旧 cw_sim 代码里的过时注释已随统一数据源改造删除,现行单一源 = `cw_economy.STREAK_GOLD_TABLE`/`streak_gold`(0-1→1/2-4→2/5→3/6+→4;49/49 样本,出处见该表 docstring 引 economy.md §10.1),sim 收入模型 import 同函数防漂移 |
| `BASE_REWARD_GOLD` 节点基础奖励 | 弹窗实测恒 5 + 对账首轮→次轮子集中位 +1 双重支持(分轮次裁决) | ~~冲突~~ **已解决**:混轮中位 +5 是后期事件金拉高;残余=晶矿/节点事件金未入对账模型(sim 校准层候选) |
| `XP_TO_NEXT_LEVEL` 升级门槛 {3:4,4:6,5:20,6:40,7:52,8:72,9:84} | **用户口述门槛表 + telemetry XP 分母独立交叉核对一致**(曾推翻旧「整级大金」错模型) | **lv1-2 门槛缺失**(表从 LV.3 起);lv7-9 档交叉核对样本少;版本更新需复核 |
| `XP_PER_BUY=4` / 单击价 | 用户口述+实测 | 商业间谍类折扣另算(效果层) |

## 四、派生/人判层

- 同费种类数 `DISTINCT_CARDS_PER_COST` 从角色注册表(`cw_character/characters.json`)**派生**(改注册表自动传导)。
- 合成图谱 `cw_synthesis`:从装备注册表(`cw_equipment/equipments.json`)的 `recipes` 字段(官方 API compose_list)**import 期派生**(注册表改/重拉自动跟上,无手抄);不直接采集——采集入口是装备注册表生成器 `gen_equip_registry.py`。
- 节点类型/连胜数的**读取**(非采集):节点行 `cw_node_reader`(HoughCircles 找圆 + HSV 分走过/当前/未来 + 未来格用官方节点图标库认图标 + 当前格读节点名标签);连胜 `parse_streak`(结算屏「连胜×N」前缀=方向,fixture 核实)——这些是观测层不是数据采集,别混。

## 五、建模增量层(API 给不了的人工属性)

官方 API 给的是**事实**(名字/效果原文/数值),策略消费不了原文——各实体在注册表里有人工建模的增量层。**建模方法论**:

### 方法论(怎么建一个增量属性)

1. **问「哪个决策消费它」再动手**:每个建模字段对应一个决策消费点(mechanics_fit/boss_fit/equip_fit/经济算账/星级目标…),没有消费点的属性不建——防止「为建模而建模」的装饰字段。
2. **效果原文 → 结构化数值,只收能进模型的**:经济效果按语义归位到具名字段(一次性 vs 每节点 vs 触发式分开;曾把 9 条重复性效果错装 instant_gold,按原文归位修正)。战力类不进经济模型(走战力评估);反向激励的(损血换钱)只建档不进分。
3. **边界靠效果原文,不脑补**:仅建 API 文本明说的数值;歧义处标注释;异质效果(契约/时代/规则类环境)不硬塞一个维度,**待分类建模**而非硬建模。
4. **人判维度标注判断层身份**:category/评级/站位要求等是人的判断——判断层文件头反向标注「生成器不写本文件」,防被覆盖。
5. **交叉核对基准防漂移**:层间对账让两层数据互相可校验(对账形态 = 生成器末尾的差异报告,如 gen_plaza_comps 的「聚类 carry vs 手判 core[0]」——统计实证是校准证据,不进运行时字段;引用完整性校验:效果条目引用了不存在的注册键时,import 阶段直接报错,防登记笔误与数据漂移)。
6. **机制特例单独建模,不泛化**(如银狼升费变换窗、同名多档各一条):特例进注册表的机制字段/映射表,别把特例逻辑散进消费代码。

### 各实体增量清单(查「这字段哪来的/谁消费」)

| 实体 | 增量属性(人维护) | 消费点 |
|---|---|---|
| **投资策略/环境**(`cw_investments`) | `STRATEGY_ECONOMY`(EconomyEffect 45 字段:给金/免费刷/利息覆写/难度Δ/连胜倍率/合成与购买触发族…,字段三分 = 计分/待建模/不计)+ 卡级待建模登记 `STRATEGY_ECONOMY_PENDING_MODELING`;`STRATEGY_GRANTS` 策略卡具名发放(登记判据 = strategy/29_invest_strategy_screen.md §2.3);`ENV_CATEGORY` 七类+`ENV_FACTION` 阵营绑定。选卡评序 = 策略层组件分(strategy/29_invest_strategy_screen.md 与 strategy/28_invest_env_screen.md),本表不留选卡分 | 两屏选卡策略器(invest_strategy/invest_env)/`_refresh_cost`/`_refresh_cap`/利息引擎/难度记录/env 亲和 |
| **角色**(`cw_character/characters.json`) | 纯角色无人工增量字段——费用/站位/category_tags 多标签/羁绊三字段(factions+schools+independent)/is_expert/is_hide/技能块(`skills` 名/前台后台/分类标签/原文,各星级段相同存一份,不含属性数值)全为官方镜像字段;人工维护面 = `cw_character/system_units.json` 系统单位段(实机采集溯源,生成器不触碰) | 部署站位/羁绊计数/牌池与费段统计(`is_hide` 过滤由购买/概率语义消费方执行,数据层查询不过滤)/概率 v 值派生(`DISTINCT_CARDS_PER_COST`)/`cw_char_lookup` 技能原文返回 |
| **角色 BWIKI 数值层**(`cw_character/bwiki_chars.json`) | 无人工增量——`chars` 键集/`gaps` 名单为 BWIKI 页面镜像(生成器产物勿手编);主键 = `(规范名, 费用)`(与角色注册表对齐,多费用档角色如星神★阿哈按档各存一条),`gaps` = BWIKI 无数据的 `(规范名, 费用)` 名单(键集不含;`keys ∪ gaps` = 注册表全部 `(name, cost)` 且互斥,测试锁) | `cw_char_lookup` 的 `bwiki` 列表(按费用升序每档一块,含逐星数值/状况/星魂/专光/逐星属性;gaps 与系统单位为空列表) |
| **羁绊**(`cw_trait/traits.json`) | 无人工增量层——注册表与消费侧名索引由生成器产出(勿手编):骨架与成员恒取官方攻略广场,文案按三源优先级(`bwiki > miyoushe_wiki > plaza` + 显式指定表 + 档位门禁)补齐 `remarks`/`variants` 并记录 `desc_source`;count_mode 是激活计数的口径(TOTAL 到档位就亮 / STAR3 只数 3 星的单位 / EXACT 人数恰好等于档位才亮),由生成器的覆盖表固化(带官方 desc 引文校验防漂移) | 激活档位判定(tiers + count_mode,算法 = `kernel/cw_bond_equips.py` 的激活计数)/成员关系派生(members)/评分与成型判定/`cw_trait_lookup` 完整效果与补充说明返回 |
| **comp**(`cw_comps`) | core/shared 名单二分/faction_reqs(羁绊要求优先级结构:档 0 核心、档 ≥1 加分层;原 form_tiers/sub_tiers 已合并)/flex_factions(弹性)/key_equips(可重复)/equip_assign(到人配方)/char_positions(comp 级站位覆盖)/need_star(星级目标;mechanic_attributes/countered_by_bosses 与 level_plan 曲线等评估字段已先后退役,git 可溯) | 线分/候选与锁定/成型判定/部署搜索/装备分配 |
| **装备**(`cw_equipment/equipments.json`) | category 九类/stacking/recipes 多路/props 结构化数值 | 补给选择/合成/equip_fit |
| **plaza 派生**(`cw_plaza/plaza_comps.json`) | star3_by_cost(费用档 3 星率,**客观频次仅校准交叉核对用**——费用档星目标启发式已废弃,星目标只认成型档显式要求;语义单一源 = 生成器 `gen_plaza_comps.py` 注释)/labels 节奏/craft_first/transition_pool | 星级目标/等级节奏/合成优先 |
| **主角光环**(`cw_spot_light/spot_lights.json`) | 暂无人工增量——全字段为官方镜像;「怎么选光环」的策略建模(评序/分等)当前无决策消费点不建,消费点出现时按上方方法论另建 | (暂无;base 落库待用:光环详情查询/特殊羁绊授予面登记) |

## 钩子统一使用(产物路径与纪律)

**产物路径约定(CW 钩子运行时产物统一落点)**:`.debug/temp/currency_war/`——推导自项目两级约定(临时文件统一放项目根 `.debug/temp/` + 玩法工作区 `.debug/temp/<玩法>/`),新埋任何钩子的产物路径遵循同约定,别另开新根。例外:**需跨会话/跨版本存活的数据类底稿**(攻略帖采集、精读笔记)落 `.debug/game_data/currency_war/`(拉取缓存统一落点,temp 清理不波及)。

| 产物 | 落点 | 命名 | 消费入口 |
|---|---|---|---|
| 停机 flag+sentinel 截图 | `.debug/temp/currency_war/*.flag`(+同名截图) | flag 文件名 = 钩子标识;内容含 flag 三要素 | od-dev-write-operation references/runtime-craft「钩子触发停 bot 留画面」 |
| 采集样本 | `.debug/temp/currency_war/shots/` | 前缀 = 数据域名(`cw_shot_unique` 内容哈希去重) | 本文件 §三 钩子清单 |
| 哨兵水位/状态 | `.debug/temp/currency_war/*.pos` 等 | 按哨兵脚本自定;重新启动前删旧水位 | runtime-ops 监控栈 |

**纪律**:

- **临时钩子必须带删留条件**(「采齐删/采完删」写进注释);处理流程:样本攒够 → 离线判读(OCR/VLM)→ 真值进注册表/常量 → **删钩子+删样本**(或改名存档);别让临时钩子变常驻。
- **停机 vs 采集分流**:bot 能继续推进但数据想要 → 采集(截图继续跑);bot 卡住无法推进 → 停机钩子(op 节点内检测目标态 → 存 sentinel(截图+flag)→ 直调 `run_context.stop_running()` → `return` 不点击保画面;作法细则见 od-dev-write-operation references/runtime-craft「钩子触发停 bot 留画面」)。
- 长期存在的 `.flag` 可能是常驻兜底登记项(处置见 runtime-ops「常置 flag 处置」),别一律当临时残留。
