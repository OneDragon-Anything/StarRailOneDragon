# 角色数据 skill 设计总览

## 1. 定位

维护项目「角色数据」的版本刷新全流程与项目内角色 id 定义。数据在 `assets/game_data/character/` 下，共一份文件（角色名单），由角色 service `CharacterService` 读取；行迹、星魂、晋阶材料、行迹材料不进仓库，查询时用到才取（见 `docs/develop/sr_od/services/wiki_lookup.md`）；另有一份材料数据（`dungeon_drops.json`）由本 skill 的生成器产出。

流程分三步：拉列表 → 更新数据文件 → 头像，和光锥、遗器两个数据 skill 同构。区别在角色表里有人工判断的字段，所以角色表是手工维护的，另有一份材料数据由生成器产出。

## 2. 边界

- wiki 接口的调用细节不归本 skill（归 `sr-od-official-api`）。
- 角色专属的光锥、遗器不归本 skill（归 `sr-od-dev-cone-data`、`sr-od-dev-relic-data`）。
- 头像图片怎么导出不归本 skill。本 skill 只定归档口径：目录名、尺寸、皮肤的命名。

## 3. 构成

- `SKILL.md`：三步流程，加三个附录（角色 id 定义、皮肤模板 id 定义、两个模板库的位置与用途）。
- 拉取脚本两个：`fetch_sr_wiki_characters.py`、`fetch_hoyowiki_en_names.py`。
- 生成器一个：`generate_ascension_const.py`（产出材料的副本产出表）。
- 对账脚本 `align_character_ids.py`。对账的锚是 `scripts/_wiki_map.py` 里的 `WIKI_CHARACTERS`（字典以 avatarId 为键），对账键是每个条目里的 `en_normalized` 字段，英文名单个词时它等于 `Character.id`；多词英文名（归一化后不带下划线）靠脚本里的 `MANUAL` 手工表。
- 项目侧配套：角色 service `src/sr_od/services/character/character_service.py`。

## 4. 关键设计动机

- **数据放数据文件，不写在源码里**。这和把游戏数据写成代码常量的做法不一样。理由：角色数据随游戏版本变，不是代码。读取和查询归角色 service，源码只留逻辑。项目级的约定见 `docs/develop/sr_od/services/README.md`。生成器脚本名里仍带 `_const`，是沿用旧名，不代表产物还是源码。
- **角色表手工维护，其余文件由生成器产出**。这和「整条链路全自动生成」不一样。理由：角色表里有要人判断的字段。国际服词条没同步时，英文名要人工定；秘技类型要读描述来分类；增益持续秒数拿不准时要按先例定。生成器只产出能从 wiki 机械得到的部分：材料的副本产出表。行迹、星魂、晋阶材料、行迹材料不进仓库，查询时用到才取，理由见 `docs/develop/sr_od/services/wiki_lookup.md`。
- **先手工追加角色，再跑生成器**。理由：`generate_ascension_const.py` 读角色表里的属性，判断材料属于哪个角色。
- **wiki 映射放在脚本里**（`scripts/_wiki_map.py`），各脚本直接导入，对账脚本也拿它当锚。刻意不采纳的备选：单独的中间映射 JSON 文件（已废除）。映射只留一个副本。
- **角色表的命途、属性、秘技类型写常量名，不写编号**。理由：两个秘技类型常量的编号相同，按编号存会把它们混成一种。规则和例子见 `docs/develop/sr_od/services/README.md` 第 3 节。
- **id 定了不改**。理由：用户的配置文件和头像目录都按 id 引用角色，改 id 会让这两处悄悄断链。
- **收录判据卡在拉取这一步**。空壳词条、占位、前瞻里没实装的内容一律不录，免得没实装的角色进到数据里。
- **实测教训**：`SKILL.md` 的「运行方式」按脚本逐个写明用到哪些第三方库、哪个导入项目代码。笼统的分类会让人在不该联网的步骤去联网，或者反过来跑错脚本。

## 5. 状态

validated。`SKILL.md` 由没有会话历史的子 agent 只凭文档离线演练过「新版本新增角色」的录入，做通。
