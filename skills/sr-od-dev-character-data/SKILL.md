---
name: sr-od-dev-character-data
description: 维护崩坏:星穹铁道「角色数据」全流程的单一入口——拉取全量角色列表(含星魂/行迹)、按列表更新项目里的角色数据文件、头像模板获取。游戏版本更新要录入新角色、重跑角色数据的生成器、查某份角色数据文件由哪个脚本产出时都用,即使没明说。数据接口细节归 sr-od-official-api;光锥数据归 sr-od-dev-cone-data,遗器套装数据归 sr-od-dev-relic-data。英文:maintain character data pipeline, version update character data entry。
---

# 角色数据维护

> 分工:wiki 接口的调用细节(URL/字段位置/坑)→ `sr-od-official-api`;本文只管流程编排与项目侧定义;头像素材的获取途径见 §3。

## 1. 拉取全量角色列表(存临时目录)

| 拉取内容 | 脚本 | 临时产物 |
|---|---|---|
| 角色列表 + 基础字段(中文名/avatarId/命途/属性/星级/秘技) | 本 skill `scripts/fetch_sr_wiki_characters.py` | `.debug/game_data/character/wiki/wiki_channel18.json` + `details/<content_id>.json` |
| 官方英文名 | 本 skill `scripts/fetch_hoyowiki_en_names.py` | `.debug/game_data/character/wiki/hoyowiki_en_names.json` |
| 行迹满级 + 星魂全 6 详情 | 本 skill `scripts/fetch_character_details.py` | `.debug/game_data/character/wiki/char_details.json` |

- 接口细节(域名/参数/字段位置/已知坑)见 sr-od-official-api:米游社的在 `references/米游社/wiki-角色.md`,国际服英文名的在 `references/国际服wiki/wiki-角色.md`。本文不重复。
- 运行方式:项目根目录 `uv run python <脚本路径>`。`fetch_character_details.py` 用到第三方库 `requests`,`generate_ascension_const.py` 用到第三方库 `yaml` 并导入项目代码,其余脚本只用标准库。一律经 `uv run` 跑,不用另配环境。
- **收录判据**:关键字段齐全才收录;空壳词条(有页面无 avatarId)、占位(avatarId=0)、前瞻未实装(详情行迹**模块名**带「前瞻」,正文提及不算)一律不录。
- **wiki 映射内嵌于脚本**(2026-11-12 起废除中间权威表 JSON):数字 ID ↔ 中文名/英文名/命途/属性/星级的映射在 `scripts/_wiki_map.py`(WIKI_CHARACTERS dict),是各脚本与人工对账的锚;新角色手工加条目,跑 `align_character_ids.py` 对账验证;不刷不影响按列表录入。

## 2. 按角色列表更新项目的角色数据

角色数据在 `assets/game_data/character/` 下(材料从哪来的表在 `assets/game_data/material/`),由角色 service 读取(`src/sr_od/services/character/character_service.py` 的 `CharacterService`;service 的通用约定见 `docs/develop/sr_od/services/README.md`)。验证判据里的 `CharacterService()`、`MaterialService()` 是角色、材料两个 service 的类,在项目根目录用 `uv run python -c` 导入后调用。

| 数据文件 | 方式 | 生成器/操作 | 验证判据 |
|---|---|---|---|
| `assets/game_data/character/characters.json` | **手动** | 在数组末尾追加一名角色:一个对象,八个字段;字段规则见附录 A | `CharacterService().get_by_id('<新id>')` 命中且字段正确;旧角色抽查非 None;文件仍是合法的 JSON |
| `assets/game_data/character/character_details.json` | 脚本生成 | `uv run python skills/sr-od-dev-character-data/scripts/gen_character_details.py`(输入步骤 1 的 char_details.json) | `CharacterService().resolve_traces(<avatarId>)`/`resolve_eidolons(<avatarId>)` 非空 |
| `assets/game_data/character/character_ascension.json` + `assets/game_data/material/dungeon_drops.json` | 脚本生成 | `uv run python skills/sr-od-dev-character-data/scripts/generate_ascension_const.py`(官方 wiki 直拉) | `CharacterService().find_ascension('<cn>')` 命中;**产出表覆盖**——本轮新实装材料经 `MaterialService().find_missions_by_material('<材料名>')` 命中实例;官方词条滞后导致实例映射缺失时(材料只进分类清单、无映射)登记待补,commit 注明,wiki 补齐后重跑本生成器追补 |
| `assets/game_data/character/character_trace_levelup_costs.json` | 脚本生成(低频) | `generate_trace_cost_const.py`;全 5 星统一固定表,仅游戏机制变更时重跑 | 表结构不变即无需动 |
| `assets/game_data/character/character_trace_materials.json` | 脚本生成 | `generate_trace_material_const.py`(BWIKI 角色页「技能晋阶材料」逐角色抓取,页面缓存可断点续跑;BWIKI 标题与角色定义名不一致走脚本内标题覆盖表) | `CharacterService().find_trace_materials('<cn>')` 命中;三重锚点(星神★阿哈/黄泉/藿藿)固化前强制校验。注:行迹材料名随命途线与实装年代变化,数量表的样本页名称不作归属依据 |

- **先手动追加角色,再跑生成器**:`generate_trace_material_const.py` 按这份文件的角色清单逐个抓取,角色没录进去就不会为它产出条目;`generate_ascension_const.py` 读它查角色属性(同一区域有多个凝滞虚影时,靠属性判断材料属于哪个)。
- 生成器均项目根运行。数据文件里只有数据,来源与口径的说明写在生成器脚本的文件头。**生成器产出的文件禁手改**(单一源 = 官方 wiki,修正走重新生成);生成后过目 diff。
- 实机验证(账号有该角色时):编入队伍进大世界,经 MCP `run_operation` 跑 `CheckTeamMembersInWorld`(op_id `sr_od.operations.team.check_team_members_in_world.CheckTeamMembersInWorld`),OCR 读名与头像兜底都认出;账号没有则提交信息注明「头像模板待实机验证」。
- **边界**:角色专属的光锥归 `sr-od-dev-cone-data`、遗器套装归 `sr-od-dev-relic-data` 的版本工序,不在本流程。

## 3. 头像获取

- 默认模板库:`assets/template/character_avatar/<Character.id>/raw.webp`,目录名 = Character.id,图非 webp 先无损转 webp。
- 获取途径:到米游社获取官方头像展示图,或游戏内截图,或参考当前模板库既有件;统一源口径见下条。
- 统一源口径:160×188 方形官方头像;皮肤衣装模板目录 `<Character.id>_skin<序号>`(定义见附录 B)。
- 小头像角标库(64×64)的归档见附录 C,新角色如需角标同步归档。

## 附录 A. 项目 Character id 定义

- **id**:英文代号,= 官方英文名归一化——小写、空格转下划线、其余符号删除(先例 The Herta → `the_herta`、Yao Guang → `yao_guang`、Aeon☆Aha → `aeonaha`);形态/变体加后缀(先例 `march7th_hunt`、`silverwolf_999`)。id 定了不改:用户 config yaml 与头像目录都引用它。
  - **英文名来源**:国际版 HoYoWiki 词条名(`fetch_hoyowiki_en_names.py` 拉取,官方英文唯一源)。米游社国内站只有中文名,**推不出英文 id**;国际版词条未同步时,人工从官方实机情报定名(先例:阿哈 ←「AEON ☆ AHA」,定名时国际版词条尚未上线)。
- **cn**:游戏内显示名原文(含间隔号与装饰符号,如「阮•梅」「星神★阿哈」「银狼LV.999」);开拓者形态写「开拓者·<命途>·<男/女>」。OCR 按此名做最长公共子序列匹配,必须与游戏内显示一致。
- **avatar_id**:米游社 wiki 详情的数字 avatarId,录入时人工从词条抄录(对账的锚 = 本 skill `scripts/_wiki_map.py`);勿猜勿复用。
- **path / combat_type / level**:文件里写常量名(字符串),不写编号。`path` 写 `src/sr_od/services/character/character_def.py` 里 `CHARACTER_PATH_` 开头的常量名(如 `"CHARACTER_PATH_DESTRUCTION"`);`combat_type` 写同一个文件里属性的常量名(如 `"LIGHTNING"`、`"FIRE"`)。常量都现成,直接用。出了新命途:先在该文件加常量,再按定位归入 `ATTACK_PATH_LIST`(输出)/`SURVIVAL_PATH_LIST`(生存)/`SUPPORT_PATH_LIST`(辅助)。level = 稀有度(5 星 = 5)。
- **technique_type**(读秘技描述分类,决定战斗 op 先放秘技还是先攻击;文件里写的就是这里的常量名):直接攻击无增益 → `TECHNIQUE_ATTACK`;获得持续增益不攻击 → `TECHNIQUE_BUFF`;部署持续领域 → `TECHNIQUE_AREA`;增益由攻击触发或强化攻击 → `TECHNIQUE_BUFF_ATTACK`;同上且攻击后消失 → `TECHNIQUE_BUFF_ATTACK_DISAPPEAR`。拿不准就对比同型既有角色。
- **buff_lasting_seconds**:秘技增益持续秒数;描述明确给秒数按描述,常驻类填 999(先例 ruanmei),拿不准用默认 20。
- **注册点**:`characters.json` 的数组末尾追加(按实装顺序);`src/sr_od/services/character/character_service.py` 的 `_SPECIAL_ATTACK_CHARACTER_IDS` 仅当非输出命途但玩法 op 需当攻击位才加(先例 kafka、acheron),无消费方不加。
- **对齐链**:`avatarId ↔ 本 skill scripts/_wiki_map.py(键 en_normalized == Character.id) ↔ 模板目录名`。消费方:`src/sr_od/services/character/character_templates.py`(模板链,目录名直连)、`assets/game_data/character/character_details.json` 与 `src/sr_od/backend/mcp/character_tools.py`(数字 id 链)。例外:开拓者 8001-8010 奇数男(caelum_*)偶数女(stelle_*)按命途配对;三月七 1224 官方名「仙舟三月七」无独立英文名 → march7th_hunt;同名多形态禁止裸中文名连表。

## 附录 B. 皮肤头像模板 id 定义

- 目录名 = `<Character.id>_skin<序号>`;皮肤挂哪个形态的 avatarId 就用哪个形态的全名(先例:三月七皮肤挂存护 = `march7th_preservation_skin01`)。
- 识别层(`src/sr_od/services/character/character_templates.py`)按命名约定解析:目录名 == Character.id 即默认衣装,`_skin<序号>` 即皮肤,两者皆非直接 raise——不合命名目录会在遍历时立即暴露。
- ⚠️ 项目 id 转写可能与常见拼写不同(如遐蝶 = `casorice` 非 castorice),以 `assets/game_data/character/characters.json` 为准。

## 附录 C. 两个模板库的位置与用途

| 模板库 | 内容 | 消费方 | 用途 |
|---|---|---|---|
| `assets/template/character_avatar/` | 160×188 方形头像(默认 + 皮肤) | `CharacterService.avatar_templates`(视图;构建代码在 `src/sr_od/services/character/character_templates.py`,默认+皮肤统一仲裁,同位冲突按内点数取最高) | 大世界队伍栏、编队、支援选择等场景的角色头像特征识别(OCR 读名为主通道,此为兜底) |
| `assets/template/character_avatar_mini/` | 64×64 小头像 | 光锥、遗器两个域的模板构建代码:`src/sr_od/services/light_cone/light_cone_templates.py`、`src/sr_od/services/relic/relic_templates.py`(视图是 `LightConeService.icon_tpls`、`RelicService.icon_tpls`) | 装备替换列表的「装备者头像角标」识别 |
