---
name: sr-od-dev-cone-data
description: 维护崩坏:星穹铁道「光锥数据」全流程的单一入口——拉取全量光锥列表(米游社+国际服双源)、维护项目内光锥 id、生成并审阅光锥数据文件。游戏版本更新要新光锥信息、回填/核对光锥 id、查光锥词条数据来源时都用,即使没明说。遗器套装数据归 sr-od-dev-relic-data;wiki 接口细节归 sr-od-official-api。英文:maintain light cone data pipeline, version update light cone data, cone id definition。
---

# 光锥数据维护

> 分工：wiki 接口调用细节（域名/参数/字段位置）→ `sr-od-official-api`；遗器套装数据 → `sr-od-dev-relic-data`。本文只管流程编排与项目侧 id 定义；光锥图标的获取与归档见 §4。

## 1. 总流程（必做 checklist）

**没做完这 5 步不算完成。**

1. ☐ 拉国内 wiki 光锥频道清单+详情（`scripts/fetch_sr_wiki_cone_list.py`）——判据：清单条数与 `assets/game_data/light_cone/light_cones.json` 的差集可解释（新版本词条/未同步条目逐条对得上号）
2. ☐ 拉国际服英文名并中英互连（`scripts/fetch_hoyowiki_cone_en_names.py`，可能需代理环境变量）——判据：zh 有 en 无的条目逐条确认为未建页，而非接口失败
3. ☐ 生成光锥数据文件（`scripts/build_light_cones.py`,直读两个缓存产出 `assets/game_data/light_cone/light_cones.json`,无中间产物落盘）——有新光锥时，先按 §3「新光锥怎么进来」手工加进数据文件再跑，生成器不会自己加。判据：校验全过；新增词条逐条过目（手工加的光锥不算生成器的新增，过目时看数据文件的 diff）；文本漂移报告逐条确认「冻结保留」符合预期；`LightConeService().resolve_light_cone('<新光锥名>')` 命中
4. ☐ 新增光锥时补图标归档与实机验证——获取途径见 §4；账号没有新光锥则在提交信息注明「图标/实机待验证」
5. ☐ 测试锚点同步 + 分仓提交 + 重启 MCP server——判据：`sr-od-test/test/sr_od/services/light_cone/test_light_cone_service.py`（锁总数/id 契约/基准值）通过；重启后 MCP `cone_lookup` 能查到新光锥。分仓提交的意思：数据文件和模板提交到项目仓库；测试仓 `sr-od-test/` 是另一个 git 仓库，测试文件在它里面单独提交。

光锥数据在 `assets/game_data/light_cone/` 下，由光锥 service 读取（`src/sr_od/services/light_cone/light_cone_service.py` 的 `LightConeService`）。本文验证判据里的 `LightConeService()` 是这个类，在项目根目录用 `uv run python -c` 导入后调用；service 的通用约定见 `docs/develop/sr_od/services/README.md`。

## 2. 拉取全量光锥列表（存拉取缓存）

| 拉取内容 | 脚本 | 产物(`.debug/game_data/cone/wiki/`) |
|---|---|---|
| 国内 wiki 清单 + 详情（中文名/命途/星级/特效/获取途径） | 本 skill `scripts/fetch_sr_wiki_cone_list.py` | `cone_details_cn.json` |
| 国际服官方英文名（zh/en 列表按词条 id 互连） | 本 skill `scripts/fetch_hoyowiki_cone_en_names.py` | `hoyowiki_cone_en_names.json` |

- 运行方式：项目根 `uv run python <脚本路径>`（均仅标准库 + requests；国际服域名可能需代理，urllib 自动读 `HTTP_PROXY`/`HTTPS_PROXY`）。
- **收录判据**：详情解析命中命途与星级才算有效词条；解析失败重试后仍无效的记入失败清单人工看，勿静默跳过。
- **固化范围**：id、名称、星级、命途、获取途径、特效文本（官方 wiki 原文透传，含五档叠影数值）。光锥故事不进数据文件。
- **脏数据纪律**：已固化词条的 obtain/skill 文本以 `light_cones.json` 里的值为准——wiki 存在编辑损坏（梯度列表粘连、字符残缺实测），生成器自动冻结保留并报告漂移，人工只核对漂移是否该回改 wiki；wiki 只喂新增词条。
- **对账锚 = git 历史里的数据文件版本**：无中间权威表落盘，重生成后 diff `light_cones.json` 即可对账。

## 3. 生成数据文件（单脚本直产）

| 数据文件 | 方式 | 操作 | 验证判据 |
|---|---|---|---|
| `assets/game_data/light_cone/light_cones.json` | 脚本生成 | `uv run python skills/sr-od-dev-cone-data/scripts/build_light_cones.py`（读两个 wiki 缓存 + 现数据文件的冻结文本,直产数据文件） | `LightConeService().resolve_light_cone('<新光锥名>')` 命中且 id/星级/命途正确；文件仍是合法的 JSON |
| `assets/game_data/light_cone/light_cone_ascension.json` | 脚本生成 | `uv run python skills/sr-od-dev-cone-data/scripts/generate_light_cone_ascension_const.py`（BWIKI 逐光锥页逐页抓取，约几分钟） | 内置锚点校验与解析数下限，不符即拒绝生成；生成后过目 diff |
| `assets/game_data/light_cone/light_cone_materials.json` | 脚本生成 | 用浏览器打开 BWIKI「光锥晋阶材料一览」页，把网页另存为 `.debug/temp/bwiki_lc_materials.html`（EdgeOne 反爬，脚本直接请求会被拦，所以要先用浏览器拿到页面），再 `uv run python skills/sr-od-dev-cone-data/scripts/generate_light_cone_material_const.py` | 生成后过目 diff |
| `sr-od-test/test/sr_od/services/light_cone/test_light_cone_service.py` | 手动 | 总数、空 id 白名单（`PENDING_INTL_SYNC`）、基准值（含 id 基准）随版本同步改 | 相关测试全量通过 |

- 数据文件里只有数据，来源与口径的说明写在生成器脚本的文件头。生成器产出的文件**禁手改**（修正走重新生成）；生成后**人工审阅 diff**——数据文件 diff 里新增的词条逐条过目，文本漂移报告确认冻结语义符合预期。
- 条目顺序：生成器按数据文件里现有的顺序写回条目。它自己不插入条目，也不追加条目。
- 新光锥怎么进来：先在 `light_cones.json` 的数组末尾手工加一项，再跑生成器，由它校验。校验通过时输出里有「已生成」；没通过时输出里有「校验失败,未写盘」，这时文件没有被改写。手工加这一项是上面「禁手改」的例外。wiki 里有、数据文件里没有的光锥，生成器会报「wiki 详情未被数据文件引用」，不写盘。一项怎么填见本节末尾的「新光锥一项怎么填」。
- 养成材料两表源 = BWIKI（官方 wiki 无结构化突破数据，实证在 `generate_light_cone_ascension_const.py` docstring），版本更新后同样重跑刷新。
- 实机验证：账号抽到新光锥后，在装备替换列表/详情页识别验证（识别手法归装备域）；未抽取则提交信息注明。

**新光锥一项怎么填**

| 字段 | 填什么 |
|---|---|
| `id` | 按附录 A 的规则定。国际服还没建页就留空串 |
| `name` | 官方中文名，要和 wiki 词条的标题逐字一样。生成器按它找 wiki 词条 |
| `rarity` | 星级，填 3、4、5。wiki 词条里是 `rate` 字段，形如「4星」，取数字 |
| `path_id` | 命途的英文小写名。wiki 词条里是 `career` 字段，值是中文命途，在生成器的 `CAREER_TO_PATH` 里查到英文小写名 |
| `obtain` | 获取途径，取法见下面 |
| `skill` | 特效文本，取法见下面 |

生成器写盘时，`id`、`rarity`、`path_id` 三个字段会按 wiki 词条和英文名缓存重新填，不读手填的值，最后以生成器写出来的为准。`name`、`obtain`、`skill` 三个必须写，缺了生成器直接崩溃。

- `obtain`、`skill` 要和生成器归一化以后的 wiki 文字逐字一样，差一个空格这把光锥就会出现在「文本漂移报告」里。
- 归一化的规则是生成器的 `plain_text` 函数：每个网页标签换成一个空格，解码 HTML 实体，连续空白压成一个空格，去掉首尾空白。
- wiki 词条在拉取缓存 `cone_details_cn.json` 里：一个对象，键是词条的数字编号，按 `title` 字段找中文名。缓存里的 `skill` 带网页标签，不能直接抄。
- 手抄容易错，直接调这个函数取。把下面几行存成 `.py` 文件，放 `.debug/temp/` 下，把名字换成新光锥的中文名，在项目根目录用 `uv run python <文件路径>` 跑。打出来的第一行填 `obtain`，第二行填 `skill`。

```python
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'build_light_cones', 'skills/sr-od-dev-cone-data/scripts/build_light_cones.py')
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)
details = json.loads(Path('.debug/game_data/cone/wiki/cone_details_cn.json').read_text(encoding='utf-8'))
row = next(r for r in details.values() if r['title'] == '这里换成新光锥的中文名')
print(gen.plain_text(row['obtain']))
print(gen.plain_text(row['skill']))
```

- 缓存里找不到这个名字时，上面几行报 `StopIteration`。这说明 wiki 还没收录这把光锥，或者填的名字和词条标题不一致。
- `skill` 不能留空。留空会被当成冻结的空文本，校验报「skill 为空」，不写盘。`obtain` 留空是允许的：wiki 词条没有获取途径时，打出来的第一行是空的，照原样留空。

## 4. 图标获取与归档

- **识别模板库（规范库，唯一归档）**：`assets/template/light_cone_icon/<LightConeDef.id>/raw.webp`（id 键，命名约定即注册表）；遍历单一入口 = 项目光锥 service 的 `LightConeService.card_faces`（`src/sr_od/services/light_cone/light_cone_service.py`）。新光锥同步入库；空 id（国际服未同步）暂缺，回填后补录。原名称键归档（`assets/game_data/light_cone_icons/` + `icon_webp_rel_path`）已随消费方迁移删除——**勿再按名称键归档或寻址**。
- 获取途径：到米游社 wiki 词条取展示图，或游戏内截图（两途径均按本节口径归档）。归档件卡框底色按稀有度与实机一致（5 星金框/4 星紫框/3 星蓝框）。

## 附录 A. 项目光锥 id 定义

- **id**：英文代号 = 官方英文名归一化——小写、仅保留字母数字、符号一律剥离（先例：In the Night → `inthenight`）。id 与角色域 `Character.id` 同风格、独立命名空间。
- **英文名来源**：国际版 HoYoWiki 光锥菜单（zh/en 列表按词条 id 互连，`fetch_hoyowiki_cone_en_names.py` 拉取，官方英文唯一源）。拉下来的缓存 `hoyowiki_cone_en_names.json` 是以处理过的中文名为键的对象（去掉空格，`•` 和 `・` 换成 `·`，全角句点 `．` 换成 `.`，英文字母转小写），每项有 `en`（官方英文名）、`en_normalized`（已经按上面的规则归一化，可以直接当 id 用）、`hoyowiki_page_id`。米游社国内站只有中文名，**推不出英文 id**。
- **未同步处理**：国际服未建页 → id 留空串，**宁缺勿错勿猜**；官方公告已给名、wiki 还没收录的，先把新光锥登记进 `scripts/build_light_cones.py` 的 `MANUAL_ENTRIES`（每条写 cn、rarity、path_id，可选 note）。登记只是占位记录，生成器不会把它写进数据文件。wiki 上线后这把光锥也不会自动进来，这时生成器报「wiki 详情未被数据文件引用」并且不写盘。处理分两步。第一步，按 §3「新光锥怎么进来」把这一项手工加进数据文件。第二步，把 `MANUAL_ENTRIES` 里这一行删掉。两步都做完生成器才会写盘。只做第一步的话，生成器提示「wiki 已收录,删除 MANUAL_ENTRIES 该行」，照样不写盘。先例：当第一声「阿哈」响起。国际服词条名含脏字符（前导空格/换行/BOM/半角标点实测），连表键归一化会清掉，勿手工对名。
- **对齐链**：`light_cones.json`（git 历史版本即对账锚）→ id/rarity/path_id + 模板 id。消费方：名称域 `LightConeService.by_name`/`resolve_light_cone`/MCP `cone_lookup`（icon 字段按 id 模板路径）；id 域 `LightConeService.card_faces`（卡面模板遍历,识别消费方一律经它取模板）。
- **tid 边界**：游戏内部数字 tid 不入公开仓（数据文件/MCP 契约/测试均无）；tid ↔ 名称的数字映射不在本仓维护，本 skill 的 id 体系以官方英文名归一化为准。
