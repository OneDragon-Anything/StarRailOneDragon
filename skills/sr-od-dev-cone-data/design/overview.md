# 光锥数据 skill 设计总览

## 1. 定位

维护项目「光锥数据」（`assets/game_data/light_cone/` 下的三份数据文件，由光锥 service `LightConeService` 读取）的版本刷新全流程与项目内光锥 id 定义。对齐 `sr-od-dev-character-data` 的三步法结构：拉列表 → 更新数据文件 → 资产口径，区别在数据形态（光锥无行迹/星魂，多一条 id 定义线）。

## 2. 边界

- 遗器套装数据不归本 skill（版本更新工序归 `sr-od-dev-relic-data`）。
- 光锥图标的导出手法不归本 skill（不在本仓维护）；本 skill 只定归档口径（id 键/稀有度底色）。
- wiki 接口的字段位置与坑不进本文（归 `sr-od-official-api` 的 references）。

## 3. 构成

- `SKILL.md`：五步 checklist 流程 + id 定义附录（智能体执行入口）。
- `scripts/fetch_sr_wiki_cone_list.py`：国内 wiki 频道清单+详情抓取。
- `scripts/fetch_hoyowiki_cone_en_names.py`：国际服英文名拉取与中英互连（连表键归一化含脏字符清理）。
- `scripts/build_light_cones.py`：单脚本管道——直读两个 wiki 缓存产出数据文件 `assets/game_data/light_cone/light_cones.json`（排序解析 + manual 行登记 + 冻结纪律 + 漂移报告；无中间权威表落盘,2026-11-12 起废除 cones-full.json 中转层,对账锚 = git 历史里的数据文件版本）。
- 项目侧配套：光锥 service `src/sr_od/services/light_cone/light_cone_service.py`（读三份数据文件；`card_faces` 是识别模板库 `assets/template/light_cone_icon/<id>/raw.webp` 的遍历单一入口，id 键命名约定即注册表）。

## 4. 关键设计动机

- **数据放数据文件、不写在源码里**：光锥数据是随游戏版本变的内容，不是代码。放在 `assets/game_data/light_cone/` 下由光锥 service 读取，源码只留逻辑；项目级的约定见 `docs/develop/sr_od/services/README.md`。生成器 `generate_light_cone_ascension_const.py`、`generate_light_cone_material_const.py` 的文件名里仍带 `_const`，是沿用旧名，不代表产物还是源码。
- **id 线独立于名称线**：项目此前光锥只有名称无 id（装备域按名称寻址），id（官方英文名归一化）为装备域按 id 寻址铺路；id 与名称分离登记在数据文件，名称域消费方不受影响。
- **冻结纪律写进生成器**：wiki 词条存在编辑损坏（梯度列表粘连、字符残缺实测），已有词条文本一律冻结保留、wiki 只喂新增、漂移只报告——人工审阅从「逐字校对全量」缩小为「核对文本漂移报告」。
- **manual 行机制**：官方公告已给名、wiki 未上线的新词条，在生成器的 `MANUAL_ENTRIES` 里登记占位（每条写 cn、rarity、path_id）。登记的条目不写进数据文件。生成器不自动往数据文件里加条目：wiki 里有、文件里没有的，它报「wiki 详情未被数据文件引用」并且不写盘。新光锥进来靠手工在数组末尾加一项，再跑生成器校验，做法写在 `SKILL.md` §3。
- **中英互连靠词条 id 不靠名字**：国际服 zh/en 列表共享 entry_page_id，名字对齐零启发式；名字只用作连表键（归一化清理脏字符后）。
- **无中间权威表**（2026-11-12 用户裁定）：脚本可直接重建的内容不进仓——build/gen 两步合并单脚本内存传递,skill 仓只留「脚本 + 脚本直接产出的数据文件」。

## 5. 状态

validated。`SKILL.md` 由没有会话历史的子 agent 只凭文档离线演练过「新版本新增光锥」的录入，做通。
