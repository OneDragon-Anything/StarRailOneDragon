# 货币战争的杂项模板（cw_others）

货币战争里不成库的零散模板统一放这个目录，一个模板一个子目录（子目录名就是模板 id）。每个子目录里三样：`raw.png`/`raw.webp`（原图）、`mask.png`（掩码，可选）、`config.yml`（模板信息）。掩码不是按矩形、圆形这类几何形状自动生成的那种，`config.yml` 里 `auto_mask` 写 `false`，开发工具不会把它盖掉；`auto_mask: true` 的是矩形掩码（开发工具可按 `point_list` 重新生成）。

读取一律走框架的模板加载器 `ctx.template_loader.get_template('cw_others', 模板 id)`，不在业务代码里写读模板文件的函数。需要掩码的场景由一次性脚本把 `mask.png` 拆出来放进模板目录，不在加载时现算。原尺寸入库，缩放放在匹配这一侧做。

成库的模板不在这里：角色头像 `cw_character_avatar/`、装备 `cw_equip/`、装备角标 `cw_equip_corner/`、首领头像 `cw_boss_avatar/`、节点图标 `cw_plane_node_icons/`、备战顶部图标 `cw_prep_icon/`、晶矿 `cw_reward_ore/`、补给品 `cw_supply/`、商店费用数字 `cw_shop_cost/`，各自一个顶层目录。

## 1. 画面档引用型

这些模板由画面档（`assets/game_data/screen_info/`）的 area 引用（`template_sub_dir: cw_others`），框架按 area 匹配时自动加载：

| 模板 id | 内容 | 引用方（画面 → area） |
|---|---|---|
| `adv_layout_back` | 按钮-返回 | 光环图鉴/数据银行/装备图鉴/竞图详情/竞图列表/优势布局 → 按钮-返回 |
| `adventure_detail_entry` | 奇遇详情入口钮 | 备战 → 按钮-奇遇详情 |
| `adventure_dialog_arrow` | 茶歇对话推进箭头 | 茶歇对话 → 标识-对话箭头（id_mark） |
| `boss_brief_emblem` | BOSS 简报横幅阵营徽记 | BOSS简报 → 标识-阵营徽记（id_mark） |
| `changelog_close` | 更新内容弹窗关闭钮 | 更新内容弹窗 → 按钮-关闭 |
| `difficulty_lock` | 难度确认档位锁徽记 | 难度确认 → 标识-当前档位锁定 / 标识-上方档位锁定 |
| `lobby_close` | 按钮-关闭 | 大厅 / 商店卡牌详情 → 按钮-关闭 |
| `plane_card_current_ring` | 位面卡当前位面金色环 | 位面详情 → 标识-位面卡1/2/3当前位面环 |
| `plane_card_viewed_ring` | 位面卡查看态白色环 | 位面详情 → 标识-位面卡1/2/3查看态白环 |
| `rail_shop_badge` | 备战左侧开拓银轨羁绊行徽记 | 备战-开拓商店 → 标识-银轨商店徽记（收店点击锚） |
| `shop_card_locked` | 商店牌锁定角标 | 备战-开商店 → 标识-商店牌锁定 |
| `shop_lock_unlocked` | 商店锁按钮-未锁定态 | 备战-开商店 → 按钮-商店锁定 |
| `synthesis_confirm_cancel` | 按钮-合成浮层取消 | 备战-合成确认 → 按钮-合成浮层取消（id_mark） |
| `synthesis_confirm_ok` | 按钮-合成浮层通过 | 备战-合成确认 → 按钮-合成浮层通过（id_mark） |
| `elation_banner` | 欢愉横幅图案 | 备战 → 标识-欢愉横幅图案（代码侧读法同 `cw_left_panels_obs`，见 §3） |
| `moon_game_panel` | 幻月游戏面板图案 | 备战 → 标识-幻月游戏面板图案（同上） |
| `rail_shop_train` | 银轨商店横幅列车图案 | 备战 → 标识-银轨商店列车图案（同上） |
| `aura_marker` | 主角光环蓝色光标 | 备战 → 标识-主角光环光标（代码侧读法 `cw_aura_cursor`，见 §3） |

## 2. 数星与商店读数的重点模板

### 2.1 金币图标（`gold_icon`）

游戏里的名称：金币图标。在货币战争备战画面右下角的商店按钮上、金币数的左边。

- `gold_icon/raw.png`：图标的官方成品图。64×64 的画布，带透明通道，硬币本体 59×53。原尺寸入库，不缩放、不压平。
- `gold_icon/mask.png`：掩码，和原图同一张 64×64 的画布，单通道。硬币本体（透明通道不低于 128 的像素）向内收 2 个像素，这一块是 255，其余是 0。
- 消费方：`src/sr_od/application/currency_war/obs/cw_observation.py`。`read_gold_opt` 先找这枚硬币，再读它右边的数字。一条龙的备战画面观察和 agent 的 `analyze_screen` 走的是同一个函数。
- 识别代码用框架的模板加载器读入原图和掩码：`ctx.template_loader.get_template('cw_others', 'gold_icon')`。每次读的时候把整张画布缩放到硬币在 1080p 画面上的大小 58×58（原图用面积插值，掩码用最近邻）。透明处不用压平：带掩码的匹配里，掩码以外的像素不参与打分。
- 数字裁片从硬币本体右缘往右 2 个像素开始。本体右缘从 `mask.png` 读：最右边一列不是 0 的地方，加上向内收的 2 个像素，再按缩放比换算到画面上。

### 2.2 金币图标的离线回归

历史截图 2125 张（商店收起态 1574 张，商店展开态 551 张）。

- 匹配上 2096 张：分数最低 0.908，中位 0.931。没匹配上的 29 张最高 0.689，画面上都不是平常的金币显示（角色详情面板开着、商店面板滑上来、金币入账时图标在闪）。
- 匹配上的 2096 张读金币：参照值可用的 1545 张全部一致；和原读法读得出数的 1993 张逐张一致。
- 采信线 0.8（代码常量 `_GOLD_ICON_TM_THR`）。没匹配上的最高分离它 0.11，这条线不能往下调。

### 2.3 角色卡的星级四角星灰度模板（`star_shape`）

游戏里的名称：星级星标。在货币战争备战画面角色卡的底部，一排四角星，几颗就是几星（1–3 颗）。

- `star_shape/raw.webp`：单颗四角星的 17×17 灰度均值小图，按 3 通道无损存（三通道同值，框架读入即 RGB）。表达「一颗四角星在灰度图上中心亮、四臂明暗分布长什么样」，金色星和冰蓝色星共用这一张（灰度上两种颜色都是暗底上的白色四角星）。
- 没有 `mask.png`：数星走无掩码灰度匹配，加掩码会改匹配语义；`config.yml` 里 `auto_mask` 写 `false`，开发工具不会生成掩码。
- 消费方：`src/sr_od/application/currency_war/obs/cw_identity_obs.py`。`read_star_opt` 数星时，在按排定好的星行窄带里做无掩码灰度模板匹配，再对 1 到 3 颗星的居中对称排布打分定星数。一条龙的备战观察和 agent 的 `analyze_screen` 走的是同一个函数。
- 识别代码用框架的模板加载器读：`TemplateLoader().get_template('cw_others', 'star_shape')`，取 `gray` 当灰度模板。
- 数星的过线门槛（代码常量 `_STAR_SCORE_MIN`）是按这张模板标定的。换了模板必须重做标定，原标定数字作废。

**官方 SVG 来源备查**：官网攻略广场 lineup 卡片星级 icon 的内联 SVG 与游戏内金星形状同源（四角星，径向渐变 #FFEECB-#FFCF70 + 描边 #FFC051）。但 SVG 渲染纯形状对实拍模板 TM 只有 0.525 / IoU 0.488——游戏内星带自发光晕圈，直接替换会掉分。用途 = 版本更新星样式变化时重标定的形状先验种子。

### 2.4 商店牌的「试用」标签（`trial_badge`）

游戏里的名称：试用标记。在货币战争备战画面商店牌的右上角，红底白字「试用」两个字的标签；账号里没有的角色发的是试用版卡，才带这个标签。

- `trial_badge/raw.webp`：标签本体的实帧裁片，41×25，按 3 通道存（框架读入即 RGB）。消费方读入后取 `gray` 转灰度做整块比对。
- 没有 `mask.png`：整块比对不需要掩码；`config.yml` 里 `auto_mask` 写 `false`，开发工具不会生成掩码。
- 消费方：`src/sr_od/application/currency_war/obs/cw_observation.py`。`_get_trial_badge_gray` 用框架的模板加载器读：`TemplateLoader().get_template('cw_others', 'trial_badge')`；`_trial_badge_hit_in_crop` 在商店牌右上角的搜索带里做灰度模板匹配。一条龙的商店观察和 agent 的 `analyze_screen` 走的是同一个函数。
- 采信线 0.68（代码常量 `_TRIAL_BADGE_TM_THRESH`）是按这张模板标定的：带标签牌过线侧最低 0.8875、不带标签牌最高 0.4645（551 张商店展开帧全量扫描，带标签 979 张过线 973 张，即 99.4%）；带标签却没过线的 6 张落在 0.33–0.46，和不带标签的分数带重叠。换了模板必须重做标定，上面这些数字作废。

## 3. 代码读取型（obs 模块经 TemplateLoader 读）

| 模板 id | 内容 | 消费方 |
|---|---|---|
| `aura_marker` | 备战前排角色头顶主角光环蓝色光标（39×41 紧裁） | `obs/cw_aura_cursor.py`：光标带内 TM → 光环归属槽位；阈值 0.7 |
| `elation_banner` | 欢愉横幅红面具脸图案（118×54 实帧裁片） | `obs/cw_left_panels_obs.py`：左侧浮动面板在场锚，多尺度 TM |
| `moon_game_panel` | 幻月面板左段小生物图案（104×52 实帧裁片） | 同上（面板只建了【愿力】规则模板） |
| `rail_shop_train` | 银轨商店横幅列车图案（128×62 实帧裁片） | 同上：横幅 + 「打开商店 ×N」余额读数的锚 |
| `chimera_gulu_yuer` / `chimera_jiao_tang_juan` / `chimera_mi_guo_geng` / `chimera_nunus` | 奇兽花园横幅头像 ×4 | `obs/cw_chimera_banner_obs.py`：已招奇兽判定（TM ≥0.9 + 次高分差 ≥0.08） |
| `chimera_paw` | 奇兽花园空位爪印 | 同上：空位判定（多尺度 TM ≥0.75） |
| `chimera_star` | 奇兽花园星级四角星 | 同上：单排星级峰计数（阈值 0.63） |
| `loot` | 惊喜盒板件徽记（129×86 实帧裁片，⏳N 读数锚） | `obs/cw_identity_obs.py::_get_giftbox_gray`：⏳ 倒计时读数的定位锚 |
| `shop_aha_mask` | 新月+面具纹样（98×52 实帧裁片） | `obs/cw_observation.py::_get_aha_mask_gray`：阿哈装备卡框分流（阈值 0.6） |
| `shop_special_crest` | 菱形纹章（65×48 实帧裁片） | 同上 `::_get_special_crest_gray`：星神阿哈特殊卡框分流（阈值 0.6） |
| `star_shape` | 角色卡星级四角星灰度模板（17×17） | 见 §2.3 |
| `tool_projector` / `tool_furnace` / `tool_wrench` / `tool_precision_wrench` | 材料带道具四张（员工投影仪、冶金炉、拆装扳手 70×44；精密拆装扳手 70×50，均实帧裁片，图标上半部、不含数量数字） | `obs/cw_equipment.py`：`_TOOL_BAND_TMPL` 材料带匹配池（占用线与投影仪色温门槛按该模块常量注释标定） |
| `hack_mod_data_copier` / `hack_mod_cool_shades` | 穿着状态的骇客改件两张（数据拷贝仪、炫酷墨镜，31×28 实帧裁片，内芯+白色浮标、不含等级色外框） | `obs/cw_equipment.py`：`_WORN_HACK_TMPL` 卡片左上角读法（过线分数按该模块常量注释标定） |
| `equip_below_confidence_injector` | 信心注入器卡下小图标（34×34 实帧裁片，含星核猎手角标；官方平面图满底无透明边距，below ~32px 小图标 TM 结构性错配读空） | `obs/cw_equipment.py`：`_BELOW_ICON_TMPL` below-avatar 读链对该件的模板替换（判别力按该模块常量注释标定；装备栏与合成浮层仍用 `cw_equip` 官方图） |
| `synthesis_confirm_ok` / `synthesis_confirm_cancel` | 合成确认浮层两颗按钮 | `obs/cw_synthesis_overlay_obs.py`：✕/✓ 候选峰配对定位浮层（带掩码 TM ≥0.80） |

这些模板的阈值与标定数字都在各自消费方模块的常量注释里，换了模板必须重做标定。改任何模板文件后要重启 MCP server（obs 模块的模板是模块级缓存）。
