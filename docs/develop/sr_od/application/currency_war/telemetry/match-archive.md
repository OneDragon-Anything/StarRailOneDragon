# 对局档案(match_archive)生命周期

> 正本(as-built):对局档案是什么、一次收局装配怎么走、不合格档案怎么清理、摘要缓存怎么落盘。
> 实现:`src/sr_od/application/currency_war/telemetry/match_archive.py`。

## 1. 档案与目录里每个文件

- **档案**:档案目录里的一份 `match_<局号>.json`,一局一份,由装配从源流(状态流水
  `state/journal.jsonl` 等纯读文件)重新派生。生产的档案目录是
  `.debug/currency_war/telemetry/matches/`(`matches_dir`:生产 live 流根 → 兄弟目录;
  测试合成流/sim 批目录保持子目录语义 `<replay_dir>/matches`)。
- `index.jsonl`:每份档案一行摘要(身份、段集、终局、轮数、策略版本戳、
  `schema_version`),按 `start_ts` 排序,原子整体替换。
- `.watermark.json`:水位线(`archived_through`),结束时间不晚于它的局装配时不再自动装。
- `archive.retirement.jsonl`:清理台账,本机制每删一份档案追加一行,六个键:
  `game_id`、`file`、`schema_version`、`reason`、`bytes`、`retired_at`。内容读不出来的
  档案,`game_id` 从文件名取;读到坏行跳过。
- `.summary_cache.json`:摘要缓存(见 §4),只是缓存,删掉最多让下一次扫描多解析一遍。
- `match_*.json.*.tmp` / `index.jsonl.*.tmp` / `.summary_cache.json.*.tmp`:原子写的
  中间产物;残留超 `_TMP_LEFTOVER_MAX_AGE_HOURS` 的在每次扫描时清掉(打一条 INFO,
  不进台账——它不是档案)。

## 2. 一次收局装配怎么走

收局的三个生产调用点都走 `assemble_pending`(`cw_loop` 收局收尾、大厅返回步、
`CwMatchContextEnd`);手动清 = 跑
`uv run python -m sr_od.application.currency_war.telemetry.cli assemble`(不带 `--game`),
同一入口。逐局处理:

1. 分局(`assign_games`),不变。
2. 水位线之后的局:已有版本更高的档案 → WARNING、跳过、不重装;已有当前版本且段集
   无增长 → 跳过;其余(新局、续段并入、版本过期、损坏)重装。写出后直接拿内存档案
   更新摘要缓存条目,不回读。
3. 结束时间早于水位线又没有档案的局:告警窗(`_BEHIND_WARN_WINDOW_HOURS`)内打
   WARNING;台账里记过的局不打(台账只记被本机制删掉的档案,真漏装的局照旧告警)。
4. 扫描(§3、§4):清理 + 摘要;清掉过档案就地重建 `index.jsonl`。
5. 有新装配:重建 `index.jsonl`,推进水位线。
6. 跨档归属守卫(`_converge_cross_archive_ownership`)与跨档重复核验
   (`_warn_cross_archive_dups`)用第 4 步的摘要;守卫改写过档案就再扫一次,只解析
   改写过的。版本更高的档案不在扫描摘要里,守卫天然不碰它。
7. 末尾几次不带摘要的重复扫描保留:缓存热时只取每份档案的修改时间和大小,不值得
   为省它改结构。

## 3. 清理规则

扫描每解析一份档案,按下表从上往下判,命中一行就停:

| 情况 | 处理 | 台账原因 |
|---|---|---|
| 文件打不开(被占用/没权限) | 这次跳过,不删 | 不记 |
| 读不成一个 JSON 对象(非法 JSON/非 UTF-8/最外层不是对象) | 删 | `corrupt` |
| `schema_version` 大于当前版本 | 不删、不改、不重装、不进摘要;每进程首次遇到打 WARNING | 不记 |
| 缺必需键或键的类型不对 | 删 | `missing_keys` |
| `schema_version` 小于当前版本 | 删 | `stale_schema` |

- 必需键四个:`schema_version` 整数、`game_id` 非空字符串、`segments` 列表、`slices`
  字典。版本号不是整数按「没有版本号」算,落第 4 行;解析成功但摘要函数抛异常的
  怪形态(如 `endgame` 是列表、`segments` 里有非对象元素)也落第 4 行。
- 命中缓存、不用解析的档案也判版本(只对第 3、5 行):缓存条目版本低 → 不读文件直接删。
  格式升版后,水位线以下的旧档案就是这样在第一次扫描里全部清掉。
- 删除次序:先往台账追加一行,再删文件,最后打 WARNING(写明原因与「源流还在的局可以
  用 `assemble --game` 补装」)——先记账再删,与状态流水的寿命清理同序。
- 只删档案目录里文件名匹配 `match_*.json` 的普通文件,不递归。sim 批目录和测试合成流
  目录同一条规则原样成立:装配哪个流,就清哪个流的档案目录。
- 中途出事的自愈(不加锁,靠「删除可重复 + 原子整体替换 + 台账逐行追加」顶住命令行与
  服务并跑):台账记了没删成 → 下次再判再删,重复行无害;台账写不进 → 这份这次不删,
  下次再试;文件删不掉 → 台账已记,下次再试,一直删不掉是每次 WARNING 的真问题;
  缓存/索引没写成 → 下次多解析一遍/重建,结果不受影响。

## 4. 摘要缓存

- 缓存文件 `<档案目录>/.summary_cache.json`:一个 JSON 对象,`cache_version` 加一个
  `entries` 列表,每条 `{file, mtime_ns, size, summary}`;`summary` 与 `index.jsonl`
  的一行相同(含 `schema_version`)。
- 「没改动就不解析」的判据:修改时间(纳秒)+ 字节数都没变 = 没改动。档案都经
  「临时文件 + 改名」写出,改过必变签名;本模块不原地改写。
- 分层:进程内字典 `_ARCHIVE_SUMMARY_CACHE` 在上,磁盘垫底——每次扫描开始读缓存文件,
  把进程里还没有的条目并进去(进程里已有的为准);扫描结束,本目录现存档案的条目和
  缓存文件不一样才写一次,缓存文件只留本目录现存档案的条目。
- 缓存文件缺失/坏/`cache_version` 不对 → 当它不存在,全扫一遍再重写;单条字段不全、
  `summary` 里没有版本号、`file` 带路径分隔符 → 只丢这一条。
- 刚写出的档案不回读:三个写出点(`assemble_pending` 重装、`assemble_game`、定向剪枝)
  写完直接拿内存档案更新缓存条目。

## 5. 测试

- `sr-od-test/test/sr_od/application/currency_war/telemetry/match_archive/test_archive_scan.py`:
  清理表(不合格被清/合格与更高版本不动)、损坏与缺键被清、打不开的不删、残留 tmp
  清理、磁盘缓存免解析、升版后缓存旧档不读就清。
- `sr-od-test/test/sr_od/application/currency_war/telemetry/match_archive/test_assemble_pending.py`:
  刚写出的档案不回读、被清掉的近期局不刷假告警。
- 真实装配路径由 `test_cw_match_context_end.py` 盖住(临时目录里跑真装配)。
