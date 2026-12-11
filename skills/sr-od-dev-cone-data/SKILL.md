---
name: sr-od-dev-cone-data
description: 维护崩坏:星穹铁道「光锥数据」全流程的单一入口——拉取全量光锥列表(米游社+国际服双源)、维护项目内光锥 id、生成并审阅光锥数据文件。游戏版本更新要新光锥信息、回填/核对光锥 id、查光锥词条数据来源时都用,即使没明说。遗器套装数据归 sr-od-dev-relic-data;wiki 接口细节归 sr-od-official-api。英文:maintain light cone data pipeline, version update light cone data, cone id definition。
---

# 光锥数据维护

> 分工：wiki 接口调用细节（域名/参数/字段位置）→ `sr-od-official-api`；遗器套装数据 → `sr-od-dev-relic-data`。本文只管流程编排与项目侧 id 定义；光锥图标的获取与归档见 §4。

本文用到三个 wiki，各管一件事。米游社的国内官方 wiki 提供中文名、星级、命途、获取途径和特效文本。国际服官方 wiki（HoYoWiki）提供英文名，用来定光锥 id。BWIKI 是第三方 wiki，只用来取光锥的晋阶材料；这份材料不进数据文件，查询工具用到时才取。

## 1. 总流程（必做 checklist）

**没做完这 6 步不算完成。**

1. ☐ 拉国内 wiki 光锥频道清单+详情（`scripts/fetch_sr_wiki_cone_list.py`）——判据：把缓存 `cone_details_cn.json` 里的词条标题和数据文件 `light_cones.json` 里的 `name` 对一遍。wiki 有、数据文件没有的，应该是这个版本的新光锥。数据文件有、wiki 没有的，是这一步没拉到它，原因看这一步输出的失败清单
2. ☐ 拉国际服英文名并中英互连（`scripts/fetch_hoyowiki_cone_en_names.py`，可能需代理环境变量）——判据：zh 有 en 无的条目逐条确认为未建页，而非接口失败。「逐条确认」的动作：看脚本输出里的「zh 有 en 无(n): [...]」一行（脚本走到这一行，说明两个接口都拉取成功；接口失败会直接报错中断，不会有这一行），清单里是归一化前的原始中文名，逐条到 HoYoWiki 光锥菜单里搜一遍，确认确实没有词条页。菜单入口的指向：国际服 wiki 的接口网址与光锥菜单的编号见该脚本文件头说明与 `LIST_URL`、`MENU_ID` 两个常量（`https://sg-act-public-api.hoyolab.com/hoyowiki/hsr/wapi/get_entry_page_list`、107），接口打式见 `sr-od-official-api` 的 `references/国际服wiki/wiki-角色.md`。用缓存离线核对时，wiki 词条标题要先按脚本 `normalize_cn` 的同一套规则归一化（间隔号统一成「·」、去掉空白、转小写；完整规则见脚本），才能和英文名缓存的键比——直接拿原始标题比，间隔号写法不同（如「•」和「·」）的条目会被误判成 zh 有 en 无。这个离线核对只是近似：脚本联网时，「zh 有 en 无」比的是国际服 wiki 的中文光锥清单（拉完不落盘），拿国内缓存的标题代替它，会多出「国内已收录、国际服连中文页都没建」的光锥
3. ☐ 生成一份数据文件——光锥列表用 `scripts/build_light_cones.py`（直读两个缓存，产出 `assets/game_data/light_cone/light_cones.json`，无中间产物落盘）。wiki 新收录的光锥，列表生成器会自己加在数组末尾，不用手工往数据文件里加。判据：列表生成器的输出里有「已生成」；输出里「新增词条（wiki 取文）」列出的光锥，和数据文件 diff 里新增的条目对得上，逐条过目；文本漂移报告里列的光锥逐条核对（怎么核对见 §3）；`LightConeService().resolve_light_cone('<新光锥名>')` 命中
4. ☐ 新增光锥时补图标归档与实机验证——获取途径见 §4；账号没有新光锥则在提交信息注明「图标/实机待验证」。判据：重跑列表生成器，输出里没有「图标模板缺失」这一行，或者这一行里没有新光锥的名字
5. ☐ 改测试文件 + 分仓提交 + 重启 MCP server（重启办法见项目根 `AGENTS.md` 第 6 节）——判据：`sr-od-test/test/sr_od/services/light_cone/test_light_cone_service.py` 通过；重启后 MCP `cone_lookup` 传新光锥名和 `with_ascension=true`（要联网），`ascension` 不为空，算过。`ascension` 为空、服务日志里有「BWIKI 上没有「…」这个页面」或「找不到晋阶材料表」的告警，说明 BWIKI 上还没有这把光锥的页面或晋阶表：在提交信息里登记「BWIKI 晋阶表待补」，不挡适配。报的是别的错（取不到 BWIKI 的数据、BWIKI 的页面对不上）：先看网络和服务日志，查不出原因再报给维护者。新增光锥后，这个测试文件里的光锥总数要改成新的条数（做法见 §3）
6. ☐ 回头核对——判据：第 1 步对出来的每一把新光锥都在数据文件里；第 3 步输出里报的新增光锥和数据文件的 diff 一致；测试通过；MCP `cone_lookup` 能查到新光锥；该提交的都提交了

光锥数据在 `assets/game_data/light_cone/` 下，由光锥 service 读取（`src/sr_od/services/light_cone/light_cone_service.py` 的 `LightConeService`）。本文验证判据里的 `LightConeService()` 是这个类，在项目根目录用 `uv run python -c` 导入后调用，例如：`uv run python -c "from sr_od.services.light_cone.light_cone_service import LightConeService; print(LightConeService().resolve_light_cone('<新光锥名>'))"`；service 的通用约定见 `docs/develop/sr_od/services/README.md`。

## 2. 拉取全量光锥列表（存拉取缓存）

| 拉取内容 | 脚本 | 产物(`.debug/game_data/cone/wiki/`) |
|---|---|---|
| 国内 wiki 清单 + 详情（中文名/命途/星级/特效/获取途径） | 本 skill `scripts/fetch_sr_wiki_cone_list.py` | `cone_details_cn.json` |
| 国际服官方英文名（zh/en 列表按词条 id 互连） | 本 skill `scripts/fetch_hoyowiki_cone_en_names.py` | `hoyowiki_cone_en_names.json` |

- 运行方式：项目根 `uv run python <脚本路径>`（均仅标准库 + requests；国际服域名可能需代理，urllib 自动读 `HTTP_PROXY`/`HTTPS_PROXY`）。
- **收录判据**：详情解析命中命途与星级才算有效词条；解析失败重试后仍无效的记入失败清单人工看，勿静默跳过。
- **固化范围**：id、名称、星级、命途、获取途径、特效文本（取自官方 wiki 词条，去掉网页标签后存入，含五档叠影数值）。光锥故事不进数据文件。
- **脏数据纪律**：已有的光锥，获取途径和特效文本以 `light_cones.json` 里的值为准。wiki 词条存在编辑损坏（特效数字中间多出符号、缺一段），生成器每次都原样保留数据文件里的文字，只把内容不一样的光锥列进文本漂移报告。wiki 只提供新光锥的文字。漂移怎么核对见 §3。
- **怎么对账**：生成器不存中间文件。重新生成以后，用 `git diff` 比较数据文件和上一个提交里的版本，差异就是这次变了什么。

## 3. 生成数据文件

| 数据文件 | 方式 | 操作 | 验证判据 |
|---|---|---|---|
| `assets/game_data/light_cone/light_cones.json` | 脚本生成 | `uv run python skills/sr-od-dev-cone-data/scripts/build_light_cones.py`（读两个 wiki 缓存和数据文件里已有光锥的文字，直接写出数据文件） | `LightConeService().resolve_light_cone('<新光锥名>')` 命中且 id/星级/命途正确；文件仍是合法的 JSON |
| `sr-od-test/test/sr_od/services/light_cone/test_light_cone_service.py` | 手动 | 总数、空 id 白名单（`PENDING_INTL_SYNC`）、基准值（含 id 基准）随版本同步改。测试仓 `sr-od-test/` 是另一个 git 仓库，这个文件在它里面单独提交 | 相关测试全量通过 |

- 数据文件里只有数据，来源与口径的说明写在生成器脚本的文件头。生成器产出的文件不手改：`id`、星级、命途每次生成都从 wiki 词条和英文名缓存重新填，直接改数据文件，下次生成时会被改回去。这几样写错了要改的是来源（wiki 词条、国际服英文名），重新拉取后再生成。例外是已有光锥的获取途径和特效文本，见下面「写错了怎么改」。生成后人工审阅 diff，数据文件 diff 里新增的词条逐条过目。
- 生成器输出开头两行是条数统计（wiki 词条数、英文名缓存条数、数据文件现有条数、合并后的条数），不用处理。
- 条目顺序：生成器按数据文件里现有的顺序写回条目，新光锥接在数组末尾。一次进来多把时，按 wiki 词条编号从小到大排。
- 新光锥怎么进来：wiki 收录了、数据文件里还没有的光锥，生成器自己加进去。获取途径和特效文本取自 wiki 词条；获取途径允许为空（wiki 词条没写「实装版本」时就是空的）。`id` 按附录 A 的规则填。星级取 wiki 词条星级栏里的数字（3、4、5）。命途是 wiki 词条的中文命途在对照表 `CAREER_TO_PATH` 里对应的英文代号。
- 某把光锥的 `id` 是空串时（新光锥的国际服还没建页；或者已有光锥在 wiki 上改了名字，英文名缓存还没跟上）：把它的中文名加进测试文件 `sr-od-test/test/sr_od/services/light_cone/test_light_cone_service.py` 的 `PENDING_INTL_SYNC`（一个装中文名的集合，照现有条目的样子加一个），否则那条测试会红。新增了光锥的话，同时把测试文件里的光锥总数改成新的条数：两处断言 `assert len(light_cones) == 171` 和 `assert len(set(names)) == 171` 都要改，说明文字里写着「171 把」的两处也一起改掉。国际服建页（或者那边的名字也改过来）、重新拉取英文名缓存后重跑生成器，`id` 自动填上，再把名字从 `PENDING_INTL_SYNC` 里删掉。
- 文本漂移报告怎么核对：报告里列的是 wiki 词条和数据文件文字内容不一样的光锥。只差空格的不列，生成器只报有几处，不用管。报告的格式：一把光锥一行名字，下面每行是一种差异。每行开头是字段名，也就是数据文件里的键名（`obtain` 是获取途径，`skill` 是特效文本）。后面印着「数据文件「…」 wiki「…」」两边的片段，不同的地方在中间，前后各带几个字。一种差异在这段文字里出现多次时，行尾注明共几处，只列一次。照着片段判断哪一边是坏的（特效数字中间多出符号、缺一段）。wiki 词条坏了，数据文件不用动，想清掉这条漂移就去 wiki 上把词条改对。数据文件里的坏了，或者 wiki 词条改了错字、补全了内容，按下一条改数据文件。两边都坏了的，先找第三个来源核对原文（游戏里的光锥详情），再改数据文件。
- 已有光锥的获取途径或特效文本写错了怎么改：直接改数据文件里这把光锥的这个字段（键名 `obtain`、`skill`）。这两段文字生成器每次都原样沿用数据文件里的值，不走别的来源，所以改文件就是修正它们的办法，这两段文字不受「不手改」约束。改完重跑生成器，改动会保留。wiki 词条和改后的文字内容不一样时，这把光锥会留在文本漂移报告里；wiki 词条也写错了的话，到 wiki 上改成一样的，下次运行就不报了。攻略 skill `sr-od-game-coach` 里还有一份人工维护的光锥速查表（`references/mechanics/light-cones.md`），同样的文字错误要在那里一起改。
- wiki 新词条生成器没有加进数据文件的，分两种：
  - 跳过这一条，其余照常写盘（这一条不进数据文件）。输出里有一行以「提示(不挡写盘)」开头，写明是哪一条、为什么跳过。会跳过的有三种。一是 wiki 词条刚建页还没填全（星级认不出，或特效文本为空），补全后重跑生成器，它自动进来。二是 wiki 词条没有标题。三是 wiki 上多了一条和已有光锥同名的词条，这时数据文件不用动：同名词条有多条时，生成器用的是星级和命途跟数据文件一致的那一条；多出来的那条在 wiki 上处理掉之前，每次运行都会打印这行提示，不影响数据。
  - 整次不写盘。输出里有「校验失败,未写盘」，这时数据文件没有被改写。先看这一行下面印出的原因，再按原因处理：
    1. 原因写着「未知命途」。先看引号里印出的命途名。它是游戏真的新出的命途，才做下面三件事。它是已有命途写错了（多了字、有错字），那是 wiki 词条坏了，去 wiki 上把词条改对，不要动对照表。
       - 角色数据里还没有这个命途的常量时，先按 `sr-od-dev-character-data` 的做法在 `character_def.py` 里加常量。代号在那里定一次：按官方英文命途名定，写成小写，现有九个都是这样（The Hunt 写作 `hunt`）。
       - 在列表生成器的对照表 `CAREER_TO_PATH` 里加一行，值填角色数据里这个命途的代号（`character_def.py` 里 `CHARACTER_PATH_` 开头那一行，`id=` 后面的值）。光锥这边只填角色数据里定好的代号。
       - 测试文件里写死的命途集合 `valid_paths`，和 `src/sr_od/backend/data_lookup.py` 里的 `_PATH_ID_CN` 表，都加上这个代号（后者还要写上中文命途名）。
    2. 原因写着「wiki 详情缺失」。数据文件里已有的光锥，wiki 拉取缓存里找不到它。回到第 1 步重新拉取，看失败清单里有没有它。wiki 上这个词条确实改了名字的，把数据文件里这把光锥的 `name` 改成新名字再重跑。`id` 是按名字去英文名缓存里取的：国际服那边的名字也改过来、重新拉取英文名缓存（第 2 步）之前，这把光锥的 `id` 是空串，生成器会打印一行提示。这段时间卡面模板按 `id` 找不到这把光锥，测试白名单按上面「`id` 是空串时」那条处理。
    3. 别的原因（比如「id 重复」）。按印出的原因核对 wiki 词条和英文名缓存。
- 光锥晋阶材料的来源是 BWIKI（官方 wiki 没有结构化的突破数据）。它不进数据文件，`cone_lookup` 传 `with_ascension=true` 时用到才取，版本更新后不用重跑。
- 实机验证：账号抽到新光锥后，在装备替换列表/详情页识别验证（识别手法归装备域）；未抽取则提交信息注明。

## 4. 图标获取与归档

- **卡面模板库（唯一的归档位置）**：`assets/template/light_cone_icon/<光锥 id>/raw.webp`，一把光锥一个目录，目录名就是它的 id。要遍历这套模板，只经光锥 service 的 `LightConeService.card_faces`（`src/sr_od/services/light_cone/light_cone_service.py`）这一处。新光锥的卡面要归档进来；id 还是空串的（国际服没建页）先缺着，id 填上以后补。
- 获取途径：到米游社 wiki 词条取展示图，或游戏内截图（两途径均按本节口径归档）。归档的卡面图，卡框底色按星级和实机一致（5 星金框/4 星紫框/3 星蓝框）。

## 附录 A. 项目光锥 id 定义

- **id**：英文代号 = 官方英文名归一化——小写、仅保留字母数字、符号一律剥离（先例：In the Night → `inthenight`）。写法和角色的 id（`Character.id`）一样，两边各管各的。
- **英文名来源**：国际服官方 wiki HoYoWiki 的光锥菜单（中文名列表和英文名列表按词条编号对上，`fetch_hoyowiki_cone_en_names.py` 拉取）。拉下来的缓存 `hoyowiki_cone_en_names.json` 是一个对象，键是处理过的中文名，值里有三项：`en`（官方英文名）、`en_normalized`（已经按 id 的规则归一化，可以直接当 id 用）、`hoyowiki_page_id`。中文名的处理规则见 `fetch_hoyowiki_cone_en_names.py` 的 `normalize_cn`，列表生成器用同一套规则去查这个缓存。米游社国内站只有中文名，**推不出英文 id**。
- **国际服还没给这把光锥建页时**：id 留空串，**宁缺勿错勿猜**。这把光锥照样进数据文件，测试白名单 `PENDING_INTL_SYNC` 和光锥总数要跟着改（见 §3），卡面模板等 id 填上以后再补（见 §4）。
- **官方公告先出了名字、wiki 还没收录时**：不用做任何事，wiki 收录并填全后重跑生成器，这把光锥自动进来。怕忘的话，可以把它登记进 `scripts/build_light_cones.py` 的 `MANUAL_ENTRIES`（每条写 cn、rarity、path_id，可选 note）。登记只是备忘，不写进数据文件。登记以后每次运行都会打印「跳过 manual 行」；wiki 收录并填全后，生成器提示这一行可以删了。先例：当第一声「阿哈」响起，官方公告先出，wiki 词条后来才收录。
- **谁在用这些数据**：按名称找光锥的地方有 `LightConeService.by_name`、`LightConeService.resolve_light_cone`，和 MCP 查询工具 `cone_lookup`（它的 icon 字段按 id 拼卡面模板的路径）。按 id 找卡面模板的地方只有 `LightConeService.card_faces`，要用卡面模板的使用方都经它取。
- **不收游戏内部的数字编号**：游戏内部的光锥数字编号（tid）不进公开仓，数据文件、MCP 查询工具、测试里都没有；它和中文名的对应表也不在本仓维护。本 skill 的 id 只以官方英文名归一化为准。
