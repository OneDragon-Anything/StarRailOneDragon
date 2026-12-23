# 游戏数据服务层（services）

> `src/sr_od/services/` 的说明。星穹铁道里不随账号变化的游戏数据（光锥、遗器、角色、材料、货币战争从哪里来）放在 `assets/game_data/` 下的 JSON 文件里，这个包里的 service 负责读取、构建和查询。角色的行迹、星魂、晋阶（官方详情）与行迹材料、光锥晋阶（BWIKI）不进仓库，用到时才取，见 [wiki_lookup.md](wiki_lookup.md)。本文写的是系统现在的设计，和代码同步维护。

## 1. 是什么

****service** 是一个类：把某一个业务域的数据文件读进来；用到才取的数据经取数客户端取，整理成便于查询的对象，再提供查询方法。现在有六个。

| 域 | service | 数据文件 |
|---|---|---|
| 光锥 | `LightConeService` | `assets/game_data/light_cone/` 下 1 个 |
| 遗器 | `RelicService` | `assets/game_data/relic/` 下 1 个 |
| 角色 | `CharacterService` | `assets/game_data/character/` 下 1 个 |
| 材料 | `MaterialService` | `assets/game_data/material/` 下 1 个 |
| 货币战争 | `CurrencyWarService` | `assets/game_data/cw_*` 8 个子目录共 15 个 |
| 差分宇宙 | `DivUniService` | `assets/game_data/div_uni/` 下 4 个 |

另有四样配套的东西：

- **读取函数** `load_game_data`（`game_data_loader.py`）：读一份 JSON 文件。所有 service 读文件都经过它。
- **按需取数** `wiki_client.py`（取数客户端）与 `wiki_parser.py`（解析函数）：角色和光锥用到才取的数据经它们取，见 [wiki_lookup.md](wiki_lookup.md)。
- **类型定义** `<域名>_def.py`：数据类，以及命途、属性、秘技类型这类取值固定的常量对象。这个文件不读数据。材料域没有数据类，所以没有这个文件。
- **模板构建** `<域名>_templates.py`：从模板库（`assets/template/` 下的图片）构建识别用的派生视图。光锥、遗器、角色三个域有。货币战争域的识别模板由玩法自己的识别层（`application/currency_war/obs/`）加载，不走 service。

目录结构：

```
src/sr_od/services/
├── game_data_loader.py          # 读取函数 load_game_data
├── wiki_client.py               # 取数客户端：官方详情与 BWIKI 页面的取数与两层缓存
├── wiki_parser.py               # 解析函数：官方词条与 BWIKI 页面的纯函数解析
├── light_cone/
│   ├── light_cone_def.py        # LightConeDef、LightConeAscension 等
│   ├── light_cone_service.py    # LightConeService
│   └── light_cone_templates.py  # 卡面、角标头像等识别模板的构建
├── relic/
│   ├── relic_def.py             # RelicSetDef、SrRelicPieceDef、RELIC_POS_EN
│   ├── relic_service.py         # RelicService
│   └── relic_templates.py       # 卡面、图标等识别模板的构建
├── character/
│   ├── character_def.py         # Character、CharacterPath、CharacterCombatType、CharacterTechniqueType 等
│   ├── character_service.py     # CharacterService
│   └── character_templates.py   # 角色头像模板的构建
├── material/
│   └── material_service.py      # MaterialService
├── currency_war/
│   ├── currency_war_def.py      # Character、Equipment、Trait、PlazaAugment 等数据类与类别常量
│   └── currency_war_service.py  # CurrencyWarService
└── div_uni/
    └── div_uni_service.py       # DivUniService
```

## 2. 一次读取怎么走

以「某个操作要查角色黄泉的晋阶材料」为例：

1. 操作里写 `self.ctx.character_service.find_ascension('黄泉')`。
2. `SrContext.character_service` 是 `cached_property`（第一次访问时计算，之后一直返回同一个对象）。第一次访问时新建 `CharacterService(self.template_loader, wiki_client=self.wiki_client)`，之后不再新建。
3. `find_ascension` 在名单里找到黄泉，向 `wiki_client` 要词条 2300 的官方详情。
4. 客户端先看进程内的缓存，再看磁盘上的 `.temp/game_data/detail_2300.json`，都没有才联网取，取到后写盘。名单本身也是第一次访问时经 `load_game_data` 读进来的，一个 service 实例里一份文件只读一次。
5. 服务从详情里解析晋阶并返回。

**视图**指 service 上一个 `cached_property` 属性：第一次访问时构建，之后只读。视图分两种。**数据视图**的内容来自数据文件。**模板视图**的内容来自模板库里的图片，由 `<域名>_templates.py` 构建。

**拿不到上下文的时候**（backend 的查询工具、模块级的函数），只读名单和模板的查询可以这样写：在模块顶部写 `_XXX_SERVICE = XxxService()`，不给函数加参数。要联网的查询得有取数客户端：走上下文（`ctx.wiki_client`），或由调用方传进来。

**`load_game_data(*relative_parts, data_dir=None)`** 的约定：

- 路径是 `<工作目录>/assets/game_data/` 加上传入的各段。只做拼接，不建目录。
- 文件不存在，抛 `FileNotFoundError`。内容不是合法的 JSON，抛 `ValueError`，消息里带文件路径。
- `data_dir` 只给测试用：传了就从指定的目录读，不传从工作目录读。

## 3. 写 service 的约定

- **构造函数**：`__init__(self, template_loader: TemplateLoader | None = None, data_dir: Path | None = None)`。材料域和货币战争域没有模板，只有 `data_dir`。角色、光锥两个域多一个 `wiki_client`。构造时不读文件。
- **需要联网的查询方法**，取数客户端由构造函数的 `wiki_client` 传入；没传时调用会报 `ValueError`。
- **视图一律 `cached_property`**，构建后只读。视图把内部的字典、列表直接交给调用方，不另复制一份，所以调用方不要原地修改。
- **读文件只经 `load_game_data`**。
- **service 不持有 `SrContext`**。它和账号实例的配置无关，不在 `reload_instance_config()` 重置的范围内。
- **读模板库的模板视图需要模板加载器**。构造时 `template_loader` 传了 `None`，数据视图照常能用；访问要读模板库的模板视图（卡面、叠影圆盘、角色头像，以及由卡面派生的匹配模板）会抛 `ValueError`。读角标头像图片的三个视图（`icon_tpls`、`icon_feats`、`icon_hists`）不需要模板加载器。service 模块的顶部不导入 `<域名>_templates.py`，只在模板视图的属性函数体里导入。
- **取值固定的字段写常量名**。角色表里的命途、属性、秘技类型在文件里写的是 `character_def.py` 里常量的名字，例如 `"path": "CHARACTER_PATH_DESTRUCTION"`，读取时按名字取回对象。不能写编号：秘技类型里有两个常量的编号相同，按编号存会把它们混成一个。名字对不上时抛 `ValueError`，消息里带角色名和常量名。
- **新增一个域**：在 `services/` 下新建子包（`__init__.py` 和 `<域名>_service.py`，有数据类再加 `<域名>_def.py`，有模板再加 `<域名>_templates.py`）；在 `assets/game_data/` 下新建子目录放数据文件；在 `SrContext` 上加一个 `cached_property` 返回这个 service。

**数据文件的写法**：

- UTF-8 编码、不带 BOM，缩进 2 个空格，键不排序，文件末尾一个换行。
- 文件里只有数据。「这份数据从哪里来、怎么核对」这类说明不写在文件里，写在生成器脚本的文件头和各数据维护 skill 的文档里。
- 由生成器产出的文件不手改，要改就改生成器再重新生成。例外是 `light_cone/light_cones.json` 里已有光锥的获取途径和特效文本：生成器原样沿用文件里的值，写错了直接改文件里那一条（见 `sr-od-dev-cone-data` skill 第 3 节）。哪些文件是人工维护的，见第 5 节的表。

## 4. 六个 service 的接口

每一行列的是「属性或方法」和它的含义。「→」表示从什么查到什么。

### 4.1 `LightConeService`

上下文属性是 `ctx.light_cone_service`。

| 数据视图 | 含义 |
|---|---|
| `light_cones` | 全部光锥，`tuple[LightConeDef, ...]`，顺序和文件一致 |
| `by_name` | 光锥中文名 → `LightConeDef` |

| 查询方法 | 含义 |
|---|---|
| `resolve_light_cone(name)` | 光锥名 → `LightConeDef`。查不到返回 `None` |
| `get_ascension(cn_name)` | 光锥中文名 → `LightConeAscension`。名单里没有返回 `None`；BWIKI 上没有这一页、或页面里没有带材料的晋阶段时返回 `None` 并打一条告警 |
| `material_totals(cn_name)` | 满晋阶的材料总量，调 `get_ascension`。名单里没有、BWIKI 上没有这一页或页面里没有晋阶表，都返回空字典 |

| 模板视图 | 含义 |
|---|---|
| `card_faces` | 卡面库全部模板，`list[LightConeTemplate]` |
| `tm_prep_tpls` | 光锥名 → 按档位排好的（RGB 模板，前景掩码） |
| `superimpose_tpls` | 模板 id → 归一化的灰度圆盘 |
| `icon_tpls` | 角色代号 → 角标头像模板 |
| `icon_feats` | 角色代号 → 上采样倍率 →（关键点，描述子） |
| `icon_hists` | 角色代号 → 角标头像的 HSV 直方图 |

### 4.2 `RelicService`

上下文属性是 `ctx.relic_service`。

| 数据视图 | 含义 |
|---|---|
| `relic_sets` | 全部套装，`tuple[RelicSetDef, ...]`，顺序和文件一致（即实装顺序） |
| `piece_to_set` | 遗器件名 → 所属套装 `RelicSetDef` |
| `by_set_name` | 套装名 → `RelicSetDef` |

| 查询方法 | 含义 |
|---|---|
| `resolve_set_name(piece_name)` | 遗器件名 → 套装名。查不到返回 `None` 并打一条告警 |
| `resolve_set_kind(set_name)` | 套装名 → 类别，`'cavern'` 是隧洞遗器，`'ornament'` 是位面饰品。查不到返回 `None` |
| `build_set_effects(relic_piece_names, ornament_piece_names)` | 佩戴的遗器件名列表和饰器件名列表 → 已激活的套装效果条目列表 |

| 模板视图 | 含义 |
|---|---|
| `card_faces` | 遗器模板库全部模板，`list[RelicTemplate]` |
| `tm_prep_tpls` | 遗器件名 → 按档位排好的（RGB 模板，前景掩码） |
| `icon_tpls` | 角色代号 → 角标头像模板 |
| `icon_feats` | 角色代号 → 上采样倍率 →（关键点，描述子） |
| `icon_hists` | 角色代号 → 角标头像的 HSV 直方图 |

### 4.3 `CharacterService`

上下文属性是 `ctx.character_service`。

| 数据视图 | 含义 |
|---|---|
| `characters` | 全部角色，`list[Character]`，顺序和文件一致（即实装顺序）。每条含官方词条编号 `wiki_content_id` |
| `by_id` | 角色英文代号 → `Character` |
| `by_avatar_id` | 角色数字编号 → `Character` |

| 查询方法 | 含义 |
|---|---|
| `get_by_id(c_id)` | 角色英文代号 → `Character`。查不到返回 `None` |
| `is_attack_character(character_id)` | 是不是输出位角色：命途是巡猎、毁灭、智识，或者是名单里的特殊角色 |
| `is_survival_character(character_id)` | 是不是生存位角色：命途是存护、丰饶 |
| `is_support_character(character_id)` | 是不是辅助位角色：命途是同谐、虚无 |
| `get_ascension(cn_name)` | 与 `find_ascension` 相同 |
| `find_ascension(character_cn)` | 角色中文名 → 晋阶材料表 `CharacterAscension`。名单里没有返回 `None`；官方词条的晋阶数据里没有带材料的段时返回 `None` 并打一条告警 |
| `find_trace_materials(character_cn)` | 角色中文名 → 行迹材料名列表。名单里没有返回 `None`；BWIKI 上没有这一页、或页面里找不到「技能晋阶材料」的表时返回 `None` 并打一条告警 |
| `resolve_traces(avatar_id)` | 角色数字编号 → 行迹定义（满级），`tuple[CharacterTraceDef, ...]`。编号不在名单返回空元组；词条没做完或解析不了抛 `WikiParseError`，并删掉这条详情的缓存 |
| `resolve_eidolons(avatar_id)` | 角色数字编号 → 星魂定义（全部层），`tuple[CharacterEidolonDef, ...]`。其余同上 |

| 模板视图 | 含义 |
|---|---|
| `avatar_templates` | 角色头像模板库全部模板（默认衣装和皮肤），`list[AvatarTemplate]` |

### 4.4 `MaterialService`

上下文属性是 `ctx.material_service`。这个域没有类型定义，也没有模板。

| 数据视图 | 含义 |
|---|---|
| `dungeon_drops` | 指南分类名 → 这个分类的副本能产出的材料名列表 |
| `extra_sources` | 材料名 → 副本以外的来源说明 |
| `missions` | 材料名 → 能刷到它的具体关卡，每个关卡有 `category`、`mission`、`region` 三个字段 |

| 查询方法 | 含义 |
|---|---|
| `find_dungeon_by_material(material_name)` | 材料名 → 指南分类名列表。表里没有返回空列表 |
| `find_missions_by_material(material_name)` | 材料名 → 具体关卡列表。表里没有返回空列表 |

### 4.5 `CurrencyWarService`

上下文属性是 `ctx.currency_war_service`。这个域没有模板。数据类（`Character`、`Equipment`、`Item`、`Trait`、`PlazaAugment` 等）和装备、道具类别常量在 `currency_war_def.py`。视图按玩法子域分组。

| 数据视图 | 含义 |
|---|---|
| `characters` | 全部角色，`tuple[Character, ...]`（官方注册表镜像） |
| `system_units` | 系统单位名 → `SystemUnit`（手工登记，如召唤物） |
| `all_units` | 角色和系统单位的并集 |
| `character_roster` / `system_unit_roster` / `all_unit_names` | 角色 / 系统单位 / 全部单位的名字集合（派生） |
| `expert_chars` | 专家顾问角色名集合 |
| `bwiki_chars` | (角色名, 费用) → `BwikiChar`，BWIKI 的逐星数值层 |
| `bwiki_gaps` | BWIKI 还没填的角色名单，(名, 费) 元组 |
| `bwiki_fetched_at` | BWIKI 抓取日期戳 |
| `equipments` | 装备规范名 → `Equipment` |
| `equipment_roster` | 装备规范名集合（派生） |
| `equip_aliases` | 别名 → 装备规范名（手工登记与派生合并） |
| `equip_extra` / `equip_manual_aliases` / `bwiki_pull_types` | 手工登记的额外装备 / 手工别名 / BWIKI 拉取类别 |
| `equip_basic_names` | 基础名称 → `EquipBasicName` |
| `category_basic_names` / `item_basic_names` | 类别名 / 道具名 → 该类下基础名称列表 |
| `wear_only_by` / `wear_prerequisites` / `wear_by_anyone` | 装备佩戴限制三张表（专用 / 有前提 / 谁都能穿） |
| `traits` | 羁绊 id → `Trait` |
| `trait_by_name` | 羁绊名 → `Trait` |
| `plaza_augments` / `plaza_portals` | 投资策略 / 投资环境全表，tuple |
| `spot_lights` | 全部主角光环，tuple |
| `items` | 全部道具，tuple |
| `boss_nicknames` | 首领简称 → 规范名 |
| `boss_mechanics` | 规范名 → 机制词条列表 |
| `boss_mechanic_nicks` | 机制词条 → 简称（派生） |
| `affix_effects` | 词缀名 → 游戏原文效果。运行时识别到新词缀会写回对应 JSON 文件，已加载的视图不变 |
| `wear_affix_semantics` | 词缀名 → `AffixWearSemantics`（结构化穿戴语义） |
| `plaza_carry_clusters` | 攻略语料按主 C 的实战聚类，`tuple[PlazaCarryCluster, ...]` |
| `plaza_global` | 语料全局统计（开局过渡池先验等） |

| 查询方法 | 含义 |
|---|---|
| `get_char(name, cost=None)` | 角色名（可带费用档）查 `Character`。查不到返回 `None` |
| `assert_expert_names(names)` | 名单里有不是专家顾问的角色就抛错 |
| `char_first_faction(char_id)` | 角色的第一个阵营名 |
| `chars_by_cost(cost)` / `chars_by_faction(faction, include_schools=True)` | 按费用 / 按阵营查角色列表 |
| `get_equip_or_item(name)` | 按名字或别名查装备注册表和道具注册表,返回 `Equipment` 或 `Item`;两本表都没有返回 `None`。名字比对忽略圆点变体与空格,只认整个名字(精确查) |
| `is_consumable(name)` | 是不是消耗品:只有道具注册表里类别「消耗品」的条目返回 `True`;装备、别的类别的道具、两本表都没登记的名字都返回 `False` |
| `get_equip(name)` | 装备规范名或别名查 `Equipment`(比对同样忽略圆点变体与空格);查到的是道具、或两本表都没有返回 `None` |
| `basic_name_of_badge(badge)` / `basic_names_of(name, badge='')` | 按角标 / 按名字加角标推断装备基础名称 |
| `augments_by_id()` / `portals_by_id()` / `spot_light_by_id()` | id → 投资策略 / 投资环境 / 主角光环条目 |
| `normalize_boss_name(name)` | 首领简称归一化成规范名 |
| `boss_tags(bosses)` | 首领列表 → (规范名串, 机制标签串) |
| `cluster_by_carry()` | 主 C 名 → 聚类条目 |
| `early_transition_pool()` | 开局阶段单位名 → 出现频次 |

### 4.6 `DivUniService`

上下文属性是 `ctx.div_uni_service`。这个域没有类型定义，也没有模板；条目是数据文件里的原样 dict，字段口径见生成器 `build_div_uni_data.py` 的文件头。数据来源与重跑办法见 `sr-od-dev-div-uni` skill 第 3 节。

| 数据视图 | 含义 |
|---|---|
| `blessings` | 全部祝福（含已退役赛季的；当期池按条目 `seasons` 过滤） |
| `curios` | 全部奇物，含加权奇物（`category` 区分普通 / 加权） |
| `equations` | 全部方程（各赛季各一条） |
| `masks` | 全部面具 |

| 查询方法 | 含义 |
|---|---|
| `get_blessing(name, fuzzy=False)` / `get_curio(...)` / `get_equation(...)` / `get_mask(...)` | 名称 → 条目。查不到返回 `None`；`fuzzy=True` 时未精确命中再按相似度兜底（OCR 脏名） |
| `get_blessing_by_id(id)` / `get_curio_by_id(id)` | 编号 → 条目。查不到返回 `None` |
| `find_blessings(path=None, rarity=None)` | 按命途 / 星级筛祝福；参数为 `None` 表示不限 |
| `find_curios(category=None, rarity=None)` | 按类别（普通 / 加权）/ 星级筛奇物；参数为 `None` 表示不限 |

## 5. 数据文件清单（23 个）

| 文件 | 内容 | 谁维护 |
|---|---|---|
| `light_cone/light_cones.json` | 光锥数组，每项有 `id`、`name`、`rarity`、`path_id`、`obtain`、`skill` | 生成器 `build_light_cones.py`。新光锥由生成器从官方 wiki 词条自动追加到数组末尾（做法见 `sr-od-dev-cone-data` skill 第 3 节） |
| `relic/relic_sets.json` | 遗器套装数组，每项有 `id`、`set_name`、`kind`、`pieces`、`effects`、`obtain` | 人工维护。对账脚本是 `build_relic_authority_table.py` |
| `character/characters.json` | 角色数组，每项有 `id`、`cn`、`path`、`combat_type`、`level`、`technique_type`、`buff_lasting_seconds`、`avatar_id`、`wiki_content_id` | 人工维护 |
| `material/dungeon_drops.json` | 一个对象，三个键 `drops`、`extra_sources`、`missions`，对应 4.4 的三个数据视图 | 生成器 `generate_ascension_const.py` |
| `cw_character/characters.json` | 货币战争角色注册表数组（官方镜像），每项含技能块 | 生成器 `gen_plaza_chars.py` |
| `cw_character/system_units.json` | 系统单位，对象（键 = 单位名） | 人工维护 |
| `cw_character/bwiki_chars.json` | BWIKI 逐星数值层，对象三键 `chars`、`gaps`、`fetched_at` | 生成器 `gen_bwiki_chars.py` |
| `cw_equipment/equipments.json` | 装备注册表，对象（键 = 规范名） | 生成器 `gen_equip_registry.py`（手工登记的输入在 `equip_extra.json`） |
| `cw_equipment/equip_extra.json` | 手工登记的额外装备、别名、BWIKI 拉取类别，三键 | 人工维护 |
| `cw_equipment/equip_basic_names.json` | 装备基础名称名录，三键 | 人工维护 |
| `cw_equipment/equip_wear_rules.json` | 装备佩戴限制，三键 | 人工维护 |
| `cw_trait/traits.json` | 羁绊注册表，对象（键 = 羁绊 id） | 生成器 `gen_traits.py` |
| `cw_invest/invests.json` | 投资策略与投资环境，两键 `augments`、`portals` | 生成器 `gen_plaza_invest.py` |
| `cw_spot_light/spot_lights.json` | 主角光环，数组 | 生成器 `gen_plaza_spot_lights.py` |
| `cw_item/items.json` | 道具，数组 | 人工维护 |
| `cw_enemy/enemies.json` | 首领简称、机制词条、机制简称，三键 | 人工维护 |
| `cw_enemy/affix_effects.json` | 词缀名 → 效果原文 | 运行时写回：识别器（`cw_briefing_obs`）采到新词缀时追加 |
| `cw_enemy/affix_wear_semantics.json` | 词缀的结构化穿戴语义 | 人工维护 |
| `cw_plaza/plaza_comps.json` | 攻略语料聚类与全局统计，两键 `carry_clusters`、`global` | 生成器 `gen_plaza_comps.py` |
| `div_uni/blessing.json` | 差分宇宙祝福数组（全赛季，条目带 `seasons` 标可用赛季） | 生成器 `build_div_uni_data.py`（BWIKI 缓存 → 数据，`fetch_bwiki_div_uni.py` 先拉缓存） |
| `div_uni/curio.json` | 差分宇宙奇物数组（普通 + 加权，条目带 `seasons`） | 同上 |
| `div_uni/equation.json` | 差分宇宙方程数组（各赛季各一条） | 同上 |
| `div_uni/mask.json` | 差分宇宙面具数组 | 同上 |

生成器脚本都在各数据维护 skill 的 `scripts/` 目录下。文件路径都在 `assets/game_data/` 下。

- 光锥的一个生成器在 `sr-od-dev-cone-data`。
- 遗器的对账脚本在 `sr-od-dev-relic-data`。
- 材料的一个生成器在 `sr-od-dev-character-data`。
- 货币战争的七个生成器（含 `gen_plaza_chars`）在 `sr-od-dev-currency-war`。
- 差分宇宙的两个生成器（`fetch_bwiki_div_uni` + `build_div_uni_data`）在 `sr-od-dev-div-uni`。

游戏版本更新时怎么刷新这些文件，见 [version-update-adaptation](../../../../skills/sr-od-dev-version-update-adaptation/SKILL.md) 和上面几个 skill。

## 6. 相关文档

- [养成详情查询](wiki_lookup.md)：角色的行迹、星魂、晋阶、行迹材料与光锥晋阶怎么按需取数
- [养成域](../application/cultivation/README.md)：光锥、遗器识别器怎么用模板视图
- [mys 数据层](../application/account_profile/mys-data.md)：账号数据里的遗器怎么用遗器 service 反查套装
