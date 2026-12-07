# 游戏数据服务层（services）

> `src/sr_od/services/` 的说明。星穹铁道里不随账号变化的游戏数据（光锥、遗器、角色、材料从哪里来）放在 `assets/game_data/` 下的 JSON 文件里，这个包里的 service 负责读取、构建和查询。本文写的是系统现在的设计，和代码同步维护。

## 1. 是什么

**service** 是一个类：把某一个业务域的数据文件读进来，整理成便于查询的对象，再提供查询方法。现在有四个。

| 域 | service | 数据文件 |
|---|---|---|
| 光锥 | `LightConeService` | `assets/game_data/light_cone/` 下 3 个 |
| 遗器 | `RelicService` | `assets/game_data/relic/` 下 1 个 |
| 角色 | `CharacterService` | `assets/game_data/character/` 下 5 个 |
| 材料 | `MaterialService` | `assets/game_data/material/` 下 1 个 |

另有三样配套的东西：

- **读取函数** `load_game_data`（`game_data_loader.py`）：读一份 JSON 文件。所有 service 读文件都经过它。
- **类型定义** `<域名>_def.py`：数据类，以及命途、属性、秘技类型这类取值固定的常量对象。这个文件不读数据。材料域没有数据类，所以没有这个文件。
- **模板构建** `<域名>_templates.py`：从模板库（`assets/template/` 下的图片）构建识别用的派生视图。光锥、遗器、角色三个域有。

目录结构：

```
src/sr_od/services/
├── game_data_loader.py          # 读取函数 load_game_data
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
└── material/
    └── material_service.py      # MaterialService
```

## 2. 一次读取怎么走

以「某个操作要查角色黄泉的晋阶材料」为例：

1. 操作里写 `self.ctx.character_service.find_ascension('黄泉')`。
2. `SrContext.character_service` 是 `cached_property`（第一次访问时计算，之后一直返回同一个对象）。第一次访问时新建 `CharacterService(self.template_loader)`，之后不再新建。
3. `find_ascension` 用到视图 `ascension_data`。视图也是 `cached_property`：第一次访问时调 `load_game_data('character', 'character_ascension.json')` 读文件，之后直接用已经读进来的结果。
4. 同一个 service 实例里，一份文件只读一次。

**视图**指 service 上一个 `cached_property` 属性：第一次访问时构建，之后只读。视图分两种。**数据视图**的内容来自数据文件。**模板视图**的内容来自模板库里的图片，由 `<域名>_templates.py` 构建。

**拿不到上下文的时候**（backend 的查询工具、模块级的函数），在模块顶部写 `_XXX_SERVICE = XxxService()`，不给函数加参数。

**`load_game_data(*relative_parts, data_dir=None)`** 的约定：

- 路径是 `<工作目录>/assets/game_data/` 加上传入的各段。只做拼接，不建目录。
- 文件不存在，抛 `FileNotFoundError`。内容不是合法的 JSON，抛 `ValueError`，消息里带文件路径。
- `data_dir` 只给测试用：传了就从指定的目录读，不传从工作目录读。

## 3. 写 service 的约定

- **构造函数**：`__init__(self, template_loader: TemplateLoader | None = None, data_dir: Path | None = None)`。材料域没有模板，只有 `data_dir`。构造时不读文件。
- **视图一律 `cached_property`**，构建后只读。视图把内部的字典、列表直接交给调用方，不另复制一份，所以调用方不要原地修改。
- **读文件只经 `load_game_data`**。
- **service 不持有 `SrContext`**。它和账号实例的配置无关，不在 `reload_instance_config()` 重置的范围内。
- **读模板库的模板视图需要模板加载器**。构造时 `template_loader` 传了 `None`，数据视图照常能用；访问要读模板库的模板视图（卡面、叠影圆盘、角色头像，以及由卡面派生的匹配模板）会抛 `ValueError`。读角标头像图片的三个视图（`icon_tpls`、`icon_feats`、`icon_hists`）不需要模板加载器。service 模块的顶部不导入 `<域名>_templates.py`，只在模板视图的属性函数体里导入。
- **取值固定的字段写常量名**。角色表里的命途、属性、秘技类型在文件里写的是 `character_def.py` 里常量的名字，例如 `"path": "CHARACTER_PATH_DESTRUCTION"`，读取时按名字取回对象。不能写编号：秘技类型里有两个常量的编号相同，按编号存会把它们混成一个。名字对不上时抛 `ValueError`，消息里带角色名和常量名。
- **新增一个域**：在 `services/` 下新建子包（`__init__.py` 和 `<域名>_service.py`，有数据类再加 `<域名>_def.py`，有模板再加 `<域名>_templates.py`）；在 `assets/game_data/` 下新建子目录放数据文件；在 `SrContext` 上加一个 `cached_property` 返回这个 service。

**数据文件的写法**：

- UTF-8 编码、不带 BOM，缩进 2 个空格，键不排序，文件末尾一个换行。
- 文件里只有数据。「这份数据从哪里来、怎么核对」这类说明不写在文件里，写在生成器脚本的文件头和各数据维护 skill 的文档里。
- 由生成器产出的文件不手改，要改就改生成器再重新生成。例外只有一处：`light_cone/light_cones.json` 要加新光锥时，先手工在数组末尾加一项（见第 5 节）。哪些文件是人工维护的，见第 5 节的表。

## 4. 四个 service 的接口

每一行列的是「属性或方法」和它的含义。「→」表示从什么查到什么。

### 4.1 `LightConeService`

上下文属性是 `ctx.light_cone_service`。

| 数据视图 | 含义 |
|---|---|
| `light_cones` | 全部光锥，`tuple[LightConeDef, ...]`，顺序和文件一致 |
| `by_name` | 光锥中文名 → `LightConeDef` |
| `ascension_data` | 光锥中文名 → 段名 → 材料名 → 数量 |
| `material_data` | 材料名 → 用这种材料晋阶的光锥名列表 |

| 查询方法 | 含义 |
|---|---|
| `resolve_light_cone(name)` | 光锥名 → `LightConeDef`。查不到返回 `None` |
| `get_ascension(cn_name)` | 光锥中文名 → `LightConeAscension`。查不到返回 `None` |
| `material_totals(cn_name)` | 光锥中文名 → 满晋阶的材料总量。查不到返回空字典 |
| `light_cones_for_material(material_name)` | 材料名 → 光锥名列表。表外材料返回空列表 |
| `materials_for_light_cone(cone_name)` | 光锥名 → 它晋阶要用的专属材料列表。表外光锥返回空列表 |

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
| `characters` | 全部角色，`list[Character]`，顺序和文件一致（即实装顺序） |
| `by_id` | 角色英文代号 → `Character` |
| `ascension_data` | 角色中文名 → 段名 → 材料名 → 数量 |
| `traces` | 角色数字编号 → 行迹定义（满级），`tuple[CharacterTraceDef, ...]` |
| `eidolons` | 角色数字编号 → 星魂定义（全部层），`tuple[CharacterEidolonDef, ...]` |
| `trace_materials` | 角色中文名 → 行迹材料名列表 |
| `trace_levelup_costs` | 段名（如 `1→2`）→ 材料名 → 数量 |

| 查询方法 | 含义 |
|---|---|
| `get_by_id(c_id)` | 角色英文代号 → `Character`。查不到返回 `None` |
| `is_attack_character(character_id)` | 是不是输出位角色：命途是巡猎、毁灭、智识，或者是名单里的特殊角色 |
| `is_survival_character(character_id)` | 是不是生存位角色：命途是存护、丰饶 |
| `is_support_character(character_id)` | 是不是辅助位角色：命途是同谐、虚无 |
| `get_ascension(cn_name)` | 角色中文名 → 晋阶材料表 `CharacterAscension`。表里没有返回 `None` |
| `find_ascension(character_cn)` | 和 `get_ascension` 一样，多一层归一化：去掉名字里的分隔符后按前缀匹配，所以带性别后缀的开拓者名字也能查到。表里没有、或者匹配到不止一条，返回 `None` |
| `find_trace_materials(character_cn)` | 角色中文名 → 行迹材料名列表。归一化的做法同上。表里没有返回 `None` |
| `total_trace_cost(from_level, to_level)` | 行迹技能从 `from_level` 升到 `to_level` 各段的材料合计。区间含 `to_level` 那一段，不含 `from_level` 那一段 |
| `resolve_traces(avatar_id)` | 角色数字编号 → 行迹定义。查不到返回空元组 |
| `resolve_eidolons(avatar_id)` | 角色数字编号 → 星魂定义。查不到返回空元组 |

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

## 5. 数据文件清单（10 个）

| 文件 | 内容 | 谁维护 |
|---|---|---|
| `light_cone/light_cones.json` | 光锥数组，每项有 `id`、`name`、`rarity`、`path_id`、`obtain`、`skill` | 生成器 `build_light_cones.py` 校验并写回。生成器自己不加条目，新光锥要先手工加到数组末尾再跑生成器（做法见 `sr-od-dev-cone-data` skill 第 3 节） |
| `light_cone/light_cone_ascension.json` | 光锥晋阶材料表 | 生成器 `generate_light_cone_ascension_const.py` |
| `light_cone/light_cone_materials.json` | 光锥晋阶材料使用表 | 生成器 `generate_light_cone_material_const.py` |
| `relic/relic_sets.json` | 遗器套装数组，每项有 `id`、`set_name`、`kind`、`pieces`、`effects`、`obtain` | 人工维护。对账脚本是 `build_relic_authority_table.py` |
| `character/characters.json` | 角色数组，每项有 `id`、`cn`、`path`、`combat_type`、`level`、`technique_type`、`buff_lasting_seconds`、`avatar_id` | 人工维护 |
| `character/character_ascension.json` | 角色晋阶材料表 | 生成器 `generate_ascension_const.py` |
| `character/character_details.json` | 每名角色的行迹和星魂 | 生成器 `gen_character_details.py` |
| `character/character_trace_materials.json` | 角色行迹材料归属表 | 生成器 `generate_trace_material_const.py` |
| `character/character_trace_levelup_costs.json` | 行迹升级材料数量表 | 生成器 `generate_trace_cost_const.py` |
| `material/dungeon_drops.json` | 一个对象，三个键 `drops`、`extra_sources`、`missions`，对应 4.4 的三个数据视图 | 生成器 `generate_ascension_const.py` |

生成器脚本都在各数据维护 skill 的 `scripts/` 目录下。文件路径都在 `assets/game_data/` 下。

- 光锥的三个生成器在 `sr-od-dev-cone-data`。
- 遗器的对账脚本在 `sr-od-dev-relic-data`。
- 角色的四个生成器和材料的生成器在 `sr-od-dev-character-data`。

游戏版本更新时怎么刷新这些文件，见 [version-update-adaptation](../../../../skills/sr-od-dev-version-update-adaptation/SKILL.md) 和上面三个 skill。

## 6. 相关文档

- [养成域](../application/cultivation/README.md)：光锥、遗器识别器怎么用模板视图
- [mys 数据层](../application/account_profile/mys-data.md)：账号数据里的遗器怎么用遗器 service 反查套装
