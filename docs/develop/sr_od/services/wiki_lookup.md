# 养成详情查询（用到时从官方 wiki 与 BWIKI 取）

> 本文与 `src/sr_od/services/wiki_client.py`、`src/sr_od/services/wiki_parser.py`、`CharacterService` 与 `LightConeService` 的查询方法、`SrBackendContext` 的三个查询方法、`src/sr_od/backend/data_lookup.py` 保持一致。
>
> - 米游社官方 wiki 详情接口的地址、响应的原始结构：`skills/sr-od-official-api/references/米游社/wiki-角色.md`。BWIKI 页面的地址与口径：`skills/sr-od-official-api/references/BWIKI/光锥晋阶材料.md`。官方与 BWIKI 的字段怎么变成我们的字段：见第 8 节。
> - services 包的整体约定：[README.md](README.md)。

## 1. 是什么

### 1.1 四类数据

角色的行迹、星魂、晋阶、行迹材料，和光锥的晋阶材料，不进仓库：查询命中一个条目时才从两个数据源取，取过的在本机缓存。加上一直在仓库里的名单类文件，一次养成查询碰到的数据分四类：

| 类 | 内容 | 从哪来 | 在不在仓库 |
|---|---|---|---|
| 名单类 | 角色名单、光锥名单、材料到副本的反查表 | 仓库文件 `assets/game_data/` | 在 |
| 官方详情 | 一个角色的行迹（满级）、星魂（全 6 层）、晋阶材料 | 米游社官方 wiki 的详情接口（JSON） | 不在，用到才取 |
| 角色行迹材料 | BWIKI 角色页「技能晋阶材料」表里的材料名 | BWIKI（网页） | 不在，用到才取 |
| 光锥晋阶 | BWIKI 光锥页里的晋阶材料分段表 | BWIKI（网页） | 不在，用到才取 |

### 1.2 名词约定

| 名词 | 含义 |
|---|---|
| 官方词条 | 米游社官方 wiki 上一个角色的一页内容。**词条编号**是它的编号，官方接口里叫 `content_id` |
| BWIKI | 第三方的社区 wiki `wiki.biligame.com/sr`，返回的是网页 |
| 前瞻 | 官方词条还没按正式版本做完，行迹模块名带「前瞻」字样 |
| 空壳 | 官方词条只有标题、没有正文 |
| 页面不存在 | BWIKI 对这个标题的地址回 HTTP 404：要么 BWIKI 上没有这一页，要么页面的标题和我们拼出来的不一样 |
| 取数器 | 真正发请求的函数（`RequestsFetcher`） |
| 客户端 | 管缓存、在缓存拿不到时调取数器的对象（`WikiClient`） |
| 回退 | 取不到新数据时改用旧缓存 |
| 信封 | 两个查询工具返回的结构 `{"status", "message", "data"}` |

### 1.3 分层与数据流

```text
MCP 工具 character_lookup / cone_lookup / cw_char_lookup（只做注册与转发）
   │
   ▼
SrBackendContext.lookup_character / lookup_light_cone / char_base_skills（收敛层，不做就绪校验）
   │
   ▼
backend/data_lookup.py（匹配与装配，服务的来源由调用方传入）
   ├─ 名单：CharacterService.characters / LightConeService.light_cones      ← 仓库文件，不联网
   ├─ 命中一个角色后才取：
   │    行迹、星魂、晋阶 ← CharacterService.resolve_traces 等
   │                        ← WikiClient.get_character_detail   ← 米游社官方接口（JSON）
   │    行迹材料        ← CharacterService.find_trace_materials
   │                        ← WikiClient.get_bwiki_page         ← BWIKI 角色页（网页）
   ├─ 命中一把光锥且 with_ascension=true 才取：
   │    光锥晋阶        ← LightConeService.get_ascension
   │                        ← WikiClient.get_bwiki_page         ← BWIKI 光锥页（网页）
   └─ 材料到副本反查：MaterialService                            ← 仓库文件，不联网
```

- 名单类的查询不联网：列清单（`list_all=true`）、多候选、查无，都只读名单。
- 一次单命中查询最多发两个请求：官方详情一次、BWIKI 页面一次。`with_ascension=true` 不多发请求，晋阶在官方详情里。
- 取数的先后：先取官方详情（行迹、星魂，晋阶也在这一份里），后取 BWIKI 页面（行迹材料）。所以报错点到 BWIKI 时，官方那一半已经取到并核对过了。
- 依赖方向：`wiki_parser.py` 只依赖标准库；`wiki_client.py` 依赖标准库、`requests` 和 one_dragon 的日志工具。两个 service 模块在顶部导入 `wiki_parser`（运行时要用），对 `wiki_client` 只在类型注解里导入，运行时要用时在函数体里导入。`services` 包不导入 `sr_od.backend`。

## 2. 一次查询怎么走

以 `character_lookup` 查一个角色为例：

1. MCP 工具把入参按位置转给收敛层的 `lookup_character`（`src/sr_od/backend/mcp/character_tools.py` 只做注册与转发）。
2. 收敛层把 `ctx` 上惰性构造的 `CharacterService`、`MaterialService` 连同入参转给 `data_lookup.lookup_character`，不做就绪校验。
3. 匹配在名单里进行：纯数字按角色编号反查，然后英文代号或中文名精确，再名称子串模糊，命中即返回；`list_all=true` 按过滤条件列全量。名单、多候选、查无都不联网。
4. 恰好命中一个角色时才取数据：先经客户端取官方详情（先看进程内缓存，再看磁盘缓存，都没有才发请求），解析行迹、星魂；`with_ascension=true` 时晋阶也从这一份详情里解析，不多发请求。再取 BWIKI 角色页解析行迹材料。最后用 `MaterialService` 给每种材料反查刷取副本。
5. 返回信封。详情与页面在客户端里写进两层缓存。

货币战争查询工具的常规技能字段读同一类数据：`cw_char_lookup` 按名字查到恰好一个角色时，经收敛层 `char_base_skills` 取这个角色的行迹（见 7.3）。

## 3. 取数与本地缓存

模块是 `src/sr_od/services/wiki_client.py`。

### 3.1 客户端与取数器

```python
WikiClient(fetch, cache_dir, now=time.time)
get_character_detail(content_id) -> dict   # 官方详情响应（已解析的对象）
get_bwiki_page(title) -> str               # BWIKI 页面文本
forget(cache_key) -> None                  # 忘掉一条缓存（见 3.5）
```

- `fetch` 必传，没有默认的真实现：真实现由 `SrContext.wiki_client` 的装配处传入 `RequestsFetcher`，测试注入假实现。`now` 返回当前时间戳，默认 `time.time`，测试注入可拨的时钟。返回的是缓存里的对象，调用方只读。
- 官方详情的地址是常量 `DETAIL_URL`（按词条编号填空）。BWIKI 页面地址是常量 `BWIKI_BASE_URL` 加标题经 `urllib.parse.quote(标题, safe='')` 编码后的部分。
- 每个请求只带 `DEFAULT_HEADERS` 里的一项 User-Agent。
- `RequestsFetcher` 用 requests 会话发 GET。一把锁把「等间隔、发请求、读响应」整体串行化：距上一次请求结束不满 `MIN_REQUEST_INTERVAL_SECONDS` 先睡够；超时是 `REQUEST_TIMEOUT_SECONDS`（连接、读各一段）；只发一次，不重试。

响应怎么分类成异常：

| 情形 | 归类 |
|---|---|
| 连接失败、超时、传到一半断开 | `WikiRequestError` |
| HTTP 429 与 5xx（BWIKI 限流时回的 567 在这里） | `WikiRequestError` |
| 内容类型是 json，响应体不是合法 JSON | `WikiRequestError` |
| 内容类型是 html，响应体不是 UTF-8 文本 | `WikiRequestError` |
| 内容类型是 html，文本里 `mw-parser-output` 和 `wgPageName` 两样都没有 | `WikiRequestError`。防 BWIKI 用 HTTP 200 回一个不是页面的内容（比如人机验证页）；两个标记是维基页面都有的 |
| HTTP 429 以外的 4xx | `WikiStructureError` |
| 上一条里 BWIKI 页面地址（html）回 404 | `WikiPageNotFoundError` |

BWIKI 页面的结构只做上面这一道认标记，不做别的校验。官方详情另做四道校验（`validate_character_detail`）：①响应不是一个 JSON 对象；②`retcode` 不是 0；③没有 `data.content`；④`data.content.id` 不等于请求的词条编号。四道都只会因为接口变了、或名单里登记的词条编号错了才不过，所以归「接口对不上」。

### 3.2 两层缓存与过期

| 层 | 存什么 | 怎么算过期 |
|---|---|---|
| 进程内 | 解析后的响应对象，加取数时间、回退标记、重试时间 | 现在减取数时间不小于 `CACHE_TTL_SECONDS`；回退条目到重试时间为止还能用 |
| 磁盘 `<工作目录>/.temp/game_data/` | 响应体的原始字节，不重新序列化 | 现在减文件修改时间不小于 `CACHE_TTL_SECONDS`；修改时间比现在还晚也算过期 |

- 文件名就是缓存键加扩展名：官方详情 `detail_<词条编号>.json`，BWIKI 页面 `bwiki_<标题>.html`。
- 进程内存的是解析后的响应对象，业务字段每次查询从它现解析；磁盘存的是原始字节，有两个用处：官方页面改版时，缓存就是排查用的原始响应；解析规则改了以后不用重取。
- 从磁盘读回时，官方详情用 `json.loads(原始字节)`，BWIKI 页面用 `原始字节.decode('utf-8')`（不走 `read_text`，它会把 `\r\n` 换成 `\n`，读回的文本就和真取到的不一样了）。官方详情读回后同样过四道校验。
- 写盘分两步：先写同目录的 `<文件名>.<随机后缀>.tmp`，再替换成目标名；失败时把已写出的临时文件删掉，只打告警，不影响本次返回。
- 缓存目录只拼路径、不建目录，建目录留给第一次写盘。MCP 服务是常驻进程、可以开机自启（见 [entry.md](../backend/entry.md)），所以进程内的数据也必须按时间过期。

### 3.3 读取顺序

官方详情与 BWIKI 页面共用同一条规则，顺序不能换：

1. 进程里记着这一条刚取失败、还没到重试时间：不发请求，直接抛 `WikiRequestError`。
2. 进程里有这条数据并且还能继续用（新鲜的非回退数据，或还没到重试时间的回退数据）：返回。
3. 磁盘上有缓存文件且未过期：读出、按内容类型还原、校验，通过后记进进程内并返回。取数时间用文件的修改时间。
4. 调取数器取，校验，写磁盘，记进进程内并返回，打一条信息日志（`向官方 wiki 取数：…` / `向 BWIKI 取数：…`，带地址和耗时）。取到了就删掉这一条的失败记录。
5. 第 4 步抛 `WikiRequestError`：有旧数据就用旧数据——先看进程里留着的那份，没有再看磁盘上的缓存文件（哪怕过期，要读出并校验通过）。把它记进进程内，标成回退得来的，重试时间设为现在加 `STALE_RETRY_SECONDS`，打一条告警。没有旧数据可用：记下这一条的失败时间，加类别前缀后抛出。
6. 第 4 步抛 `WikiStructureError`（含它的子类 `WikiPageNotFoundError`）：加类别前缀后原样抛出，不回退、不落盘；页面不存在用它自己那一行的前缀。回退会把「对不上」藏起来：对不上约定的响应不能当数据用，旧缓存只在「这一次没取到」时用。
7. 写磁盘失败：只打告警，不影响本次返回。

### 3.4 失败之后多久再试

取不到、又没有任何旧缓存可用的条目，客户端在进程里记下这次失败的时间：一张「缓存键到失败时间」的表。`STALE_RETRY_SECONDS` 之内再取这一条，不发请求，直接抛 `WikiRequestError`，原因写「{多久}前取过，没取到，{`STALE_RETRY_SECONDS`}秒内不再重试」。到了时间的记录，在下一次取这一条时删掉，照常从头走。只管 `WikiRequestError`：接口对不上要等改代码，解析不了的每次请求本身是成功的，都不记。记录只在进程里，服务重启就清零。

### 3.5 忘掉一条缓存

`forget(cache_key)` 做四件事：删进程内那一条；删这一条的失败记录；删磁盘上的文件；删失败时把这个文件当前的修改时间记进进程内的忽略清单，之后读磁盘碰到同一个文件且修改时间没变，就当作不存在。不设等待时间，下一次查询这一条会重新取。给「解析不了」和「词条没做完」用：原因分不清是词条坏了还是解析器要改，不删的话，词条修好之后查到的还是坏数据。

### 3.6 同时来两个查询

发请求在取数器里串行，一根线程的请求结束前另一根进不来。缓存的读写不加锁，两根线程同时第一次取同一份数据，最多重复取一次，结果相同。MCP 库把同步的工具函数放进线程里执行，所以取数时不卡住服务的事件循环，并发调用各占一根线程。

## 4. 怎么对上

### 4.1 名单里的词条编号

`assets/game_data/character/characters.json` 每个条目有九个字段，第九个是 `wiki_content_id`：这个角色的官方词条编号，整数，0 表示没登记。`Character` 类有同名字段，读名单时条目缺这个字段也照常读出来（按 0）。登记得对不对，运行时靠 4.4 的三道核对把关；仓库里的名单靠一条测试把关（第 9 节）。

### 4.2 按编号与按中文名找角色

- **按编号**：`CharacterService.by_avatar_id`（角色数字编号 → `Character`）。`resolve_traces`、`resolve_eidolons` 的入参是数字编号，编号不在名单里返回空元组。
- **按中文名**（`find_ascension`、`find_trace_materials` 的入参是角色定义里的中文名），两步，命中即停：
  1. 名单里有中文名恰好等于入参的角色，就是它。带性别后缀的登记写法（如「开拓者·同谐·女」）在这一步就精确对上了。
  2. 否则，把入参去掉间隔号（`·`、`•`、`・`三种都删）后，对开拓者的**形态名**。形态名是开拓者中文名去掉结尾的「·男」「·女」；一个形态男女各一条，取数字编号小的那条。这一步管的是不带性别后缀的形态名（如「开拓者·同谐」）。裸「开拓者」、子串（如「三月」）、名单里登记写法之外的别的后缀，都对不上，返回 `None`。

### 4.3 到 BWIKI 页面标题

- 常规角色的标题就是名单里的中文名；开拓者的标题是形态名。
- 三个标题写法不一样的条目，登记成 `character_service.py` 的模块常量 `BWIKI_TITLE_OVERRIDES`：`开拓者·同谐 → 开拓者•同谐`、`开拓者·欢愉 → 开拓者•欢愉`、`仙舟三月七 → 三月七•巡猎`。取标题的写法是 `BWIKI_TITLE_OVERRIDES.get(形态名, 形态名)`。
- 光锥没有标题对照表：页面标题就是光锥名单里的 `name`。
- 标题对不上时 BWIKI 回 404，按「页面不存在」处理（见第 5 节）：只缺那一块，不报错。

### 4.4 取到详情后怎么核对没取错

三道核对，都对着官方详情响应自带的字段：

| 哪一道 | 谁做 | 不过时 |
|---|---|---|
| 响应里 `data.content.id` 等于请求的词条编号 | 客户端（3.1 四道校验的最后一道） | 报错，归「接口对不上」 |
| `data.content.rpg_new_tmp_content.base.userInfo.avatarId` 是正整数时，等于名单里这个角色的 `avatar_id` | `CharacterService` | 报错 `ValueError`，归「名单登记错」 |
| 响应里的标题去掉间隔号后，等于角色中文名去掉间隔号（开拓者用形态名） | `CharacterService` | 第二道核对过了：只打一条告警，照常返回。第二道没法核对（`avatarId` 是空的或是 `"0"`）：报错 `ValueError` |

`avatarId` 是空或是 `"0"` 时不能当对不上（官方词条确实有这样的内容齐全的条目），第二道跳过，这时靠标题那一道把关。

标题那一道在第二道过了的时候只告警，是因为：认出「取错了词条」靠的是 `avatarId`，它和名单里的数字编号同源；官方词条的标题是别人能改的，名单里的中文名又必须等于游戏里的显示名、不能跟着改。标题一改就报错的话，这个角色会一直查不了，报错还会让人去改其实没错的词条编号。

## 5. 失败分四类，页面不存在单列

### 5.1 异常与文案

| 类 | 定义在 | 什么时候 | 处置 |
|---|---|---|---|
| `WikiRequestError` | `wiki_client.py` | 这一次没取到，等一等可能会好（3.1 的表） | 有旧缓存就回退；没有就报错，并记下失败时间 |
| `WikiStructureError` | `wiki_client.py` | 接口或页面和约定对不上，改代码才会好（四道校验不过、HTTP 429 以外的 4xx） | 直接报错，不回退，不落盘 |
| `WikiPageNotFoundError` | `wiki_client.py`，是 `WikiStructureError` 的子类 | 只有 BWIKI 页面地址回 HTTP 404，也就是页面不存在 | 两个 service 接住它，当成「BWIKI 上没有这一页」：那一块给空、打告警，其余照常。别处接不到它 |
| `WikiParseError` | `wiki_parser.py` | 取到了但解析不了，或者词条没做完 | `resolve_traces`、`resolve_eidolons` 抛出它时先删掉这一条详情的缓存，再报错；`find_ascension` 解析晋阶抛错时不删缓存 |

MCP 框架把异常转成工具报错时不带类名，调用方只能靠文案认出类别，所以每类文案都以类别开头。类别前缀由客户端向外抛时统一加，并分出数据源：

| 情形 | 文案 |
|---|---|
| 官方详情没取到 | `取不到米游社官方 wiki 的数据：{原因}。请稍后重试` |
| BWIKI 页面没取到 | `取不到 BWIKI 的数据：{原因}。请稍后重试` |
| 官方详情对不上 | `米游社官方 wiki 的接口对不上：{原因}。只有个别角色查不了，请检查 assets/game_data/character/characters.json 里这个角色的 wiki_content_id；所有角色都查不了，要等一条龙更新后才能查询，请把这句话转给维护者` |
| BWIKI 页面对不上 | `BWIKI 的页面对不上：{原因}。要等一条龙更新后才能查询，请把这句话转给维护者` |
| BWIKI 上没有这一页 | `BWIKI 上没有这个页面：{原因}`（服务层接住它换成告警，这句话只在服务层没接住时才会露出来） |

分界线只有一条：等一等可能会好的失败回退旧缓存，改代码才会好的失败直接报错。页面不存在不算失败：BWIKI 上没有这一页，就是数据源里没有这项数据。

### 5.2 查询的各情形怎么表现

主线是：数据齐，或者报错说明缺哪一块。信封的 `status` 只表达业务分支（成功、多候选、查无），失败走异常通道，成为工具报错。

| 情形 | 表现 |
|---|---|
| 官方详情没取到，有旧缓存 | 用旧缓存，照常返回。只有服务日志里有一条告警 |
| 官方详情没取到、本地也没有缓存，或还没到重试时间 | 整次查询报错。文案以「取不到米游社官方 wiki 的数据：」开头，并记下失败时间 |
| 官方详情对不上（四道校验不过、429 以外的 4xx） | 整次查询报错。文案以「米游社官方 wiki 的接口对不上：」开头。不回退 |
| BWIKI 页面没取到，有旧缓存 | 用旧缓存，照常返回 |
| BWIKI 页面没取到、本地也没有缓存，或还没到重试时间 | 整次查询报错。文案以「取不到 BWIKI 的数据：」开头，并记下失败时间 |
| BWIKI 上没有这一页（404，`WikiPageNotFoundError`） | 只缺依赖它的那一块：角色是 `trace_materials`，光锥是 `ascension`，给 `null`；其余照常返回。打一条告警。不用旧缓存，也不记「没有这一页」：下一次查询会再请求一次 |
| BWIKI 页面对不上（404 以外的 4xx） | 整次查询报错。文案以「BWIKI 的页面对不上：」开头 |
| 官方详情里找不到行迹/星魂模块或组件、结构和约定对不上、词条没做完 | 整次查询报错，文案以「米游社官方 wiki 词条解析不了：」开头。`resolve_traces`、`resolve_eidolons` 抛出时先删掉这条详情的缓存；`find_ascension` 解析晋阶抛的「结构和约定对不上」不删缓存 |
| BWIKI 角色页里找不到「技能晋阶材料」的表 | `trace_materials` 为 `null`，其余照常返回。打一条告警 |
| 官方详情里晋阶模块没有任何带材料的段 | `ascension` 为 `null`，其余照常返回。打一条告警 |
| BWIKI 光锥页里没有任何带材料的晋阶段 | `ascension` 为 `null`，其余照常返回。打一条告警 |
| 名单登记错（`ValueError`），或服务没传入取数客户端 | 整次查询报错 |

调用的人照文案开头能分清四类：「取不到…的数据」「…对不上」「…词条解析不了」、点名 `characters.json` 的是名单登记错。

### 5.3 词条没做完怎么判、怎么报

只判行迹和星魂。四条判据各归各的方法（都在 `CharacterService` 取到详情之后）：

| 判据 | 在哪判 |
|---|---|
| 详情是空壳（`detail_is_shell`） | 私有的 `_raise_if_unfinished`，`resolve_traces` 与 `resolve_eidolons` 都判 |
| 行迹模块名带前瞻（`trace_is_forward`） | 同上 |
| 行迹解析出来少于 `MIN_TRACE_COUNT` 条（下限值见 `character_service.py`） | `resolve_traces` |
| 星魂解析出来的层号不是恰好 1 到 6 各一层 | `resolve_eidolons` |

文案统一以「米游社官方 wiki 词条解析不了：词条「{标题}」还没做完」开头：空壳写「（官方 wiki 上是空壳）」，前瞻写「（官方 wiki 上还标着前瞻）」，行迹写「（行迹少于 {`MIN_TRACE_COUNT`} 条）」，星魂写「（星魂不是 6 层）」，都以「，稍后再查」结尾。

凡是 `resolve_traces`、`resolve_eidolons` 在解析官方详情时抛出的 `WikiParseError`——没做完、找不到模块或组件、结构对不上——都先 `forget('detail_<词条编号>')`，再抛出去。

晋阶不判没做完：前瞻和空壳词条的晋阶段里没有材料，解析出来自然是没有，服务层打一条告警按没有处理（5.5 的表）。

### 5.4 名单登记错与缺东西

这类错抛 `ValueError`——是仓库里登记的数据错了或缺了装配条件，与两个数据源无关，所以不用 wiki 的异常类：

| 情形 | 文案 |
|---|---|
| 第二道核对不过 | `角色「{中文名}」的官方词条对不上：名单登记的词条编号是 {N}，取到的词条里角色编号是 {Z}。请检查 assets/game_data/character/characters.json 里这个角色的 wiki_content_id` |
| 第三道核对不过、第二道没法核对 | `角色「{中文名}」的官方词条对不上：名单登记的词条编号是 {N}，取到的词条标题是「{标题}」，词条里没有可核对的角色编号。请检查 assets/game_data/character/characters.json 里这个角色的 wiki_content_id；编号没错，就是官方词条改了标题，要等一条龙更新后才能查询，请把这句话转给维护者` |
| 名单没登记词条编号 | `角色「{中文名}」的名单里没有登记官方词条编号（wiki_content_id），查不了行迹、星魂和晋阶` |
| 服务没传入取数客户端 | `查养成详情需要取数客户端：构造 CharacterService（或 LightConeService）时传入 wiki_client` |

### 5.5 服务日志的告警

| 情形 | 文案 |
|---|---|
| BWIKI 上没有角色页 | `BWIKI 上没有「{标题}」这个页面，行迹材料按没有处理。页面标题和名单里的中文名不一样时，在 character_service.py 的 BWIKI_TITLE_OVERRIDES 加一条` |
| BWIKI 角色页里找不到表 | `BWIKI 页面「{标题}」里找不到「技能晋阶材料」的表，行迹材料按没有处理` |
| BWIKI 上没有光锥页 | `BWIKI 上没有「{光锥名}」这个页面，光锥晋阶按没有处理` |
| BWIKI 光锥页里找不到晋阶表 | `BWIKI 页面「{光锥名}」里找不到晋阶材料表，光锥晋阶按没有处理` |
| 官方词条晋阶没有带材料的段 | `官方词条「{标题}」的晋阶数据里没有带材料的段，晋阶按没有处理` |
| 官方词条标题和名单对不上、角色编号核对过了 | `官方词条「{标题}」的标题和名单里「{中文名}」对不上（词条编号 {N}）。角色编号核对过了，按取对了处理；名单登记错了或官方改了标题，都会出现这句话` |
| 货币战争常规技能取失败 | `取角色「{名字}」的常规技能失败，本次给空列表：{异常文案}` |

## 6. 服务层接口

### 6.1 `CharacterService`（`src/sr_od/services/character/character_service.py`）

构造函数 `CharacterService(template_loader=None, data_dir=None, wiki_client=None)`。不传 `wiki_client` 时，名单与头像模板照常能用；查养成详情的方法抛 `ValueError`（5.4 的表）。构造时不读文件、不发请求、不建缓存目录。

| 查询方法 | 含义 |
|---|---|
| `resolve_traces(avatar_id)` | 角色数字编号 → 行迹定义（满级），`tuple[CharacterTraceDef, ...]`。编号不在名单返回空元组；词条没做完或解析不了抛 `WikiParseError`，并删掉这条详情的缓存 |
| `resolve_eidolons(avatar_id)` | 角色数字编号 → 星魂定义（全部层），`tuple[CharacterEidolonDef, ...]`。其余同上 |
| `find_ascension(character_cn)` | 角色中文名 → 晋阶材料表 `CharacterAscension`。名单里没有返回 `None`；官方词条的晋阶数据里没有带材料的段时返回 `None` 并打一条告警 |
| `get_ascension(cn_name)` | 与 `find_ascension` 相同 |
| `find_trace_materials(character_cn)` | 角色中文名 → 行迹材料名列表。名单里没有返回 `None`；BWIKI 上没有这一页、或页面里找不到「技能晋阶材料」的表时返回 `None` 并打一条告警。别的取数异常照旧往外抛 |

`resolve_traces` 与 `resolve_eidolons` 是两次调用，第二次不发请求：详情已经在缓存里。`CharacterAscension.cn_name` 填角色在名单里的中文名。

### 6.2 `LightConeService`（`src/sr_od/services/light_cone/light_cone_service.py`）

构造函数同样多一个 `wiki_client` 参数；没传时查晋阶的方法抛 `ValueError`。

| 查询方法 | 含义 |
|---|---|
| `get_ascension(cn_name)` | 光锥中文名 → 晋阶材料表 `LightConeAscension`。名单里没有这把光锥返回 `None`；BWIKI 上没有这一页、或页面里没有带材料的晋阶段时返回 `None` 并打一条告警。别的取数异常照旧往外抛 |
| `material_totals(cn_name)` | 满晋阶材料总量，调 `get_ascension`。名单里没有、页面不存在或没有晋阶表，都返回空字典 |

### 6.3 上下文挂载

`SrContext.wiki_client` 是 `cached_property`（`src/sr_od/context/sr_context.py`）：在里面装配真取数器 `RequestsFetcher`，磁盘缓存目录是 `<工作目录>/.temp/game_data/`（只拼路径，不建目录）。`character_service`、`light_cone_service` 两个属性构造服务时把客户端传进去，所以经上下文取到的服务天生带取数能力。这三个属性与账号实例无关，不进 `reload_instance_config()` 的重置范围。图形界面的进程取得到服务但不查详情，就不会发请求、不会建缓存目录。

## 7. 收敛层方法与三个工具

### 7.1 收敛层的三个方法

`SrBackendContext`（`src/sr_od/backend/backend_context.py`）：

| 方法 | 返回 |
|---|---|
| `lookup_character(query='', rarity=None, path_cn=None, element_cn=None, list_all=False, with_ascension=False)` | 信封字典 `{"status", "message", "data"}` |
| `lookup_light_cone(query='', rarity=None, path_id=None, list_all=False, with_ascension=False)` | 信封字典 |
| `char_base_skills(cw_name)` | `tuple[CharBaseSkill, ...]`；取不到时返回空元组 |

- 前两个各是一行：把 `self._ctx.character_service`（或 `light_cone_service`）、`self._ctx.material_service` 连同入参转给 `data_lookup` 里的同名函数。第三个转给 `cw_char_base_skills.get_char_base_skills`（见 7.3）。
- 查询的匹配与装配都在 `src/sr_od/backend/data_lookup.py`：服务的来源由调用方传入；角色匹配沿用服务上建好复用的英文代号索引（`by_id`），中文名索引每次调用现建；光锥查询不建索引，按名单遍历。光锥命途代号到中文的对照 `_PATH_ID_CN` 也在这里。匹配顺序（角色：纯数字编号反查、精确、子串模糊；光锥：名称精确、子串模糊，命中即返回）的完整说明写在两个工具函数的说明文字里。
- 三个方法不做就绪校验（`backend_context.py` 类说明里「不做就绪校验的方法」四类之一）：查询只用到 ctx 上惰性构造的服务，不依赖上下文初始化的任何产物。服务抛出的异常原样向外抛，不包装、不吞。
- 信封的分支：精确或模糊命中一个 → `success`，`data` 含基础字段、`traces`、`eidolons`、`trace_materials`，`with_ascension=true` 时另有 `ascension`；`list_all=true` → `{"list": [基础字段…], "count": n}`，不带详情；模糊命中多个 → `ambiguous`，`data.candidates` 为候选名；查无、缺过滤条件 → `not_found`。字段全文只留在两个工具函数的说明文字里（`character_tools.py`、`light_cone_tools.py`），`data_lookup.py` 的函数说明只写指向。

### 7.2 两个查询工具

`character_lookup`、`cone_lookup`（`src/sr_od/backend/mcp/character_tools.py`、`light_cone_tools.py`）只做工具注册与转发：工具名、参数名、参数顺序、默认值、参数的说明文字都不变，工具函数把入参按位置转给收敛层。带只读标注：它说的是工具不改变被操作系统的状态（不写游戏、不写配置、不操作窗口），往外只发查询请求，往本机写的只有缓存。只有 MCP 面，没有 HTTP 端点，消费者只有 MCP 会话。

### 7.3 货币战争角色查询的常规技能字段

`cw_char_lookup` 返回的 `base_skills`（角色在常规玩法里的技能原文）读的是角色的行迹，经收敛层 `char_base_skills` 从官方词条按需取：

- **只有按名字查到恰好一个角色时才取**。`list_all=true` 与模糊命中多个名字时不取，条目的 `base_skills` 是空列表。理由：一次列清单有十几个角色，每个没缓存的都要等一次取数，按取数间隔算会把这次调用拖过 MCP 客户端的超时；货币战争查询是对局里用的工具，不能有一条等外网的路径。列清单的用处是按费用和羁绊圈人，读技能原文是按名字单查时的事。
- 取行迹那一步抛 `WikiRequestError`、`WikiStructureError`、`WikiParseError`、`ValueError` 时，打一条告警（5.5 的表最后一条），返回空元组（`cw_char_base_skills.get_char_base_skills`）。不让一块附加信息取不到，就连费用、羁绊、角色赋能这些仓库里就有的信息一起查不出来。包进来的 `ValueError` 是名单一侧的错（名单没登记或登记错词条编号、服务没传入取数客户端）；同一个错在 `character_lookup` 里是报错，那边不包。
- 名字到形态的对应登记在 `cw_char_base_skills.py`：货币战争里一个名字、常规玩法里不止一个形态的，写在 `_FORM_OVERRIDES`（三月七取巡猎形态，开拓者取欢愉形态的男形态）；货币战争专属、常规玩法里没有这个角色的（帕姆王），没有本体技能可给。
- 收进 `base_skills` 的技能类型是常量 `_BASE_SKILL_TAGS`：普攻、战技、终结技、天赋、欢愉技、忆灵技、忆灵天赋、星神权能、额外能力。
- 对局里的 agent 收不到服务日志。它能知道的只有说明里的那句话：空列表可能是没查到角色，也可能是取不到（官方接口不通、官方词条还没做完、名单里词条编号没登记对），这时服务日志里有一条告警。这句话写在两处（`cw_lookup_tools.py`）：`CwCharInfo.base_skills` 的字段说明，和工具 `cw_char_lookup` 的说明正文。两处都要写：字段说明随返回结构说明一起给，但客户端不一定把它交给 agent 看（实测 ZCode 只交给 agent 说明正文和参数说明），调用方必须知道的事不能只写在字段说明里。

## 8. 字段对应总表

规则的实现是 `src/sr_od/services/wiki_parser.py`（全部纯函数，只依赖标准库）与两个服务的方法。这是全项目唯一的总表：`wiki_parser.py` 各函数的说明只写本函数用到的字段，并指向本节。

### 8.1 公共：HTML 剥文本

`strip_html(html)`：`</p>`、`<br>`、`<br/>`、`<br />`、`</h3>`、`</td>`、`</tr>` 换成换行；删掉其余标签；每行去首尾空白；丢掉空行；各行用 `\n` 连接。

### 8.2 官方详情 → 行迹、星魂、晋阶

组件都按「模块名 + 组件标识」找：在 `data.content.rpg_new_tmp_content.modules[]` 里按模块的 `name` 找，再在模块的 `components[]` 里按 `componentId` 找；组件的 `data` 是 JSON 字符串，解码后用。按标识找、不按位置取第一个：`character_rich` 在光锥推荐、遗器推荐、配队推荐三个模块里也有。

词条级的字段：

| 详情里的位置 | 变成什么 | 用在哪 |
|---|---|---|
| `data.content.id` | 词条编号 | 第一道核对（4.4） |
| `data.content.title`（去首尾空白） | 词条标题 | 第三道核对、报错文案 |
| `data.content.rpg_new_tmp_content.base.userInfo.avatarId` | 角色数字编号；空、`"0"`、转不出正整数都是 `None` | 第二道核对（4.4） |
| `rpg_new_tmp_content` 没有，或它的 `modules` 不是非空列表 | 空壳判定 | 没做完判据（5.3） |
| 行迹模块名以「角色行迹」开头、又不等于「角色行迹」 | 前瞻判定 | 没做完判据（5.3） |

行迹（「角色行迹」模块的 `trace_graph` 组件 → `find_traces` → `resolve_traces` → 工具返回 `traces`）：

| 详情里的字段 | 变成什么 |
|---|---|
| `points[]` 里 `tag` 与 `name` 去首尾空白后都为空的点 | 跳过 |
| `point.tag` / `point.name`（原文，数值不清洗，空白照留） | `tag` / `name` |
| `tableData.rows` 末行（表按等级升序，末行是满级）的第一格，转成字符串 | `max_level` |
| 同一行其余各格，各转成字符串 | `max_values` |
| `subList[].subDesc` 各自经 `strip_html` 后用 `\n` 连接 | `desc` |

→ `CharacterTraceDef(tag, name, max_level, max_values, desc)`。

星魂（「角色星魂」模块的 `character_rich` 组件 → `find_eidolons` → `resolve_eidolons` → 工具返回 `eidolons`）：

组件的 `richText` 经 `strip_html` 后逐行看。一行里匹配到 `【N】名字`（N 是 1 到 6）就开新的一层：`pos` 是 N，`name` 是其后到行尾的文字；同一行剩下的文字与本层后面的各行用 `\n` 连成 `desc`。→ `CharacterEidolonDef(pos, name, desc)`。

晋阶（「角色晋阶」模块的 `role_ascension` 组件 → `find_ascension` → `CharacterService.find_ascension` → 工具返回 `ascension`）：

| 详情里的字段 | 变成什么 |
|---|---|
| 组件 `data` 的 `list[]` 里，`tabName` 去首尾空白后形如「数字级晋阶」的段 | 段名。总量表、纯属性表跳过 |
| 段里 `materials[].title` 去首尾空白 | 材料名，空名跳过 |
| `materials[].amount` 去掉逗号后转整数 | 数量，转不了跳过 |
| 没有任何带材料的段 | 返回 `None`，服务层打告警按没有处理 |

→ `CharacterAscension(stages=[AscensionStage(段名, 材料名到数量)], total=各段合并)`。工具返回的 `ascension` 块另附三份反查，来自仓库文件 `assets/game_data/material/dungeon_drops.json`（经 `MaterialService`，不联网）：`dungeon_by_material`（材料 → 指南分类名，可路由导航刷本）、`missions_by_material`（材料 → 具体关卡，与指南关卡同名对齐）、`extra_sources_by_material`（材料 → 副本以外的来源）。

**结构对不上时**：解析函数里遇到没列举过的结构异常（组件的 `data` 不是字符串、不是合法 JSON、`points` 不是列表、`tableData` 不是字典、取不到键这类），一律转成 `WikiParseError`，不让 `KeyError`、`TypeError`、`json.JSONDecodeError` 之类漏出去。「模块或组件不存在」不算结构异常：返回 `None`，由服务层报「找不到…模块或组件」。

### 8.3 BWIKI 角色页 → 行迹材料

`parse_bwiki_trace_materials(html)` → `find_trace_materials` → 工具返回 `trace_materials`：

- 找 `id="技能晋阶材料"` 最后一次出现的位置，往后一个固定长度的窗口里找第一张 `<table>…</table>`（窗口长度见 `src/sr_od/services/wiki_parser.py` 的 `parse_bwiki_trace_materials`）。找不到表时是空列表。
- 取表里全部 `alt="…"` 的值，去首尾空白，丢掉含 `.png` 的，保序去重 → 材料名列表。行迹材料名随命途线与实装年代变化、非全角色统一；信用点是通用项也含在列表内。

工具返回的 `trace_materials` 块同样附 `dungeon_by_material` / `missions_by_material` / `extra_sources_by_material` 三份反查（口径与 8.2 相同）。

### 8.4 BWIKI 光锥页 → 光锥晋阶

`parse_bwiki_cone_ascension(html)` → `LightConeService.get_ascension` → 工具返回 `ascension`：

- 遍历页面里全部 `<table>…</table>`，只看含 `cailiaoxiao` 的。
- 每张表按行走：`<th>` 行记下段名（去掉标签与空白），后面的 `<td>` 行与段名按顺序配对（个别行阶段格与材料格错位时按短边配对，宁缺勿错）。
- 一格按 `class="cailiaoxiao"` 切成几块，每块的 `title="…"` 是材料名、`<div>数字</div>` 是数量（去掉逗号转整数）。
- 段名「总计」不要（表尾汇总行，计入会让总量翻倍）；同一段名后写的覆盖先写的；没有任何带材料的段时返回 `None`。

段名口径：「Y级」是突破段，「X～Y级」是经验段（以稀薄以太计）。工具返回的 `ascension` 块同样附三份反查。

## 9. 运行时的质量检查

| 检查 | 在哪 |
|---|---|
| 官方详情的四道校验 | `wiki_client.validate_character_detail`，客户端在真取数后与磁盘读回后都做 |
| BWIKI 页面认两个维基标记 | `wiki_client.RequestsFetcher` |
| 取到详情后的三道核对（词条编号、角色编号、标题） | 第一道在客户端；第二、三道在 `CharacterService._fetch_checked_detail` |
| 词条没做完的四条判据 | `CharacterService`（见 5.3） |
| 解析结构对不上转成 `WikiParseError` | `wiki_parser.py` 各解析函数 |
| 名单每条的 `wiki_content_id` 是正整数 | 测试仓一条测试（`test_character_service.py` 的 `test_wiki_content_id_positive_int`） |
| 解析规则由固定样本锁住 | `test_wiki_parser.py`（第 11 节） |

## 10. 官方页面改版后怎么排查

1. **看工具报错开头是哪一类**：取不到、对不上、词条解析不了。「取不到」与「对不上」的分界线在 `wiki_client.py`（取数器与 `validate_character_detail`）；「解析不了」在 `CharacterService` 判没做完的地方与 `wiki_parser.py`。报错文案带着原因和实测到的值，先读它。
2. **对照接口手册**：官方接口的地址与响应结构在 `skills/sr-od-official-api/references/米游社/wiki-角色.md`，BWIKI 两个页面的地址与口径在 `skills/sr-od-official-api/references/BWIKI/光锥晋阶材料.md`。字段怎么对应查第 8 节。
3. **取新样本**：缓存目录 `.temp/game_data/` 里的 `detail_<词条编号>.json` 与 `bwiki_<标题>.html` 就是原始响应。整份拷进测试仓的 `sr-od-test/test/fixtures/wiki/`，再按第 11 节写的裁法裁小。BWIKI 页面缺缓存要重取很多页时，用批量脚本 `skills/sr-od-official-api/scripts/bwiki_bulk_fetch.py`（少页照旧单取；官方详情接口按词条编号逐条取，没有批量取法）。
4. **改解析规则**（`wiki_parser.py`），让对应的测试重新通过。

## 11. 测试

测试不发真实网络请求：取数器与时钟都做成可注入的，测试注入假实现；假取数回调是测试仓的 `sr-od-test/test/harness/fake_wiki_fetch.py`（`make_fake_wiki_fetch` 返回取数函数和调用记录，`make_wiki_client` 返回注入了它、缓存目录自定的客户端）。样本放 `sr-od-test/test/fixtures/wiki/`，从本机缓存里的原始响应裁小，只删与被测内容无关的模块或表，留下的部分与原始响应解析结果相同。

| 样本 | 是谁 | 冲着什么 | 怎么裁 |
|---|---|---|---|
| `detail_2300.json` | 黄泉 | 常规角色；星魂 6 层 | 顶层结构不动；`modules` 只留三个模块：模块名以「角色行迹」开头的那个、「角色星魂」、「角色晋阶」，留下的整块原样 |
| `detail_3124.json` | 开拓者·毁灭·男 | 开拓者词条：行迹的 `tag` 是技能名，星魂与晋阶的取法和别人一样 | 同上 |
| `detail_564.json` | 白露 | `avatarId` 是 `"0"` 但内容齐全：第二道核对要跳过 | 同上 |
| `detail_8175.json` | 耀嘉音（不在名单里） | 前瞻词条：行迹模块名带前瞻；星魂解析出来恰好 1 层（名字是占位文字），原文里 2 到 6 层的标记在、名字为空，不够开层条件；晋阶段没有材料 | 同上；它的行迹模块名带前瞻，按「以『角色行迹』开头」留下来 |
| `detail_1712.json` | 藿藿 | 晋阶与「材料到副本」反查链的锚点 | 同上 |
| `detail_3121.json` | 仙舟三月七 | 货币战争常规技能取的是巡猎形态：战技描述带「【师父】」。这份只读行迹 | `modules` 只留「角色行迹」那一个模块 |
| `detail_7047.json` | 开拓者·欢愉·男 | 货币战争常规技能取的是欢愉形态：技能类型里有「欢愉技」 | 同上 |
| `bwiki_char_黄泉.html` | 黄泉的 BWIKI 角色页 | 行迹材料的解析；锚点材料「蛀星孕灾的旧恶」 | 从 `id="技能晋阶材料"` 起到第一张 `</table>` 止 |
| `bwiki_char_三月七•巡猎.html` | 三月七•巡猎的 BWIKI 角色页 | 标题覆盖表的那一条 | 同上 |
| `bwiki_cone_惊魂夜.html` | 惊魂夜的 BWIKI 光锥页 | 光锥晋阶 13 段、「总计」行不要；实机锚点 | 只留页面里含 `cailiaoxiao` 的表，按原顺序用换行连接 |

空壳词条的样本在测试里手造：照常规样本的外壳，把 `rpg_new_tmp_content` 换成 `None`。「【奇缘星魂】不被当成新一层」也用测试手造的输入。

| 测试文件（都在 `sr-od-test/test/` 下） | 锁什么 |
|---|---|
| `sr_od/services/test_wiki_parser.py` | 三个模块各解析一份样本的关键字段；前瞻与空壳的两个判定；`detail_avatar_id` 对 `"0"`、空、正常三种的取值；BWIKI 角色页与光锥页片段的解析；奇缘星魂不算新一层；结构对不上时抛的是 `WikiParseError`，不是 `KeyError`、`TypeError` 之类 |
| `sr_od/services/test_wiki_client.py` | 客户端：读取顺序、过期、回退旧缓存与重试时间、失败记录、时钟拨回、缓存文件损坏、写盘失败、`forget` 与删失败后的忽略清单。真取数器：连接失败与状态码各归哪类异常；响应体不是约定格式归「取不到」；BWIKI 页面 404 抛 `WikiPageNotFoundError`、官方详情 404 仍抛 `WikiStructureError`；页面内容没有两个维基标记时不落盘；第二次请求前等够间隔；两根线程同时调用时请求串行 |
| `sr_od/services/character/test_character_service.py` | 名单每条的 `wiki_content_id` 是正整数；按编号与按中文名（含开拓者形态名）找角色；单命中取数；缺词条编号或缺取数客户端报错；没做完报错并删缓存；三道核对的三种表现；BWIKI 上没有页面返回 `None` |
| `sr_od/services/light_cone/test_light_cone_service.py` | 名单里没有的光锥返回 `None` 且不取数；页面里没有晋阶表或页面不存在返回 `None`；没传取数客户端报错 |
| `sr_od/backend/test_data_lookup.py` | 数字编号、精确、模糊单命中、多候选、过滤、列清单、缺过滤条件、`with_ascension` 开关与「材料到副本」反查；只读名单的查询一次都不取数 |
| `sr_od/backend/backend_context/test_lookup_character.py`、`test_lookup_light_cone.py`、`test_char_base_skills.py` | 收敛层三个方法：入参原样转发；不做就绪校验 |
| `sr_od/context/test_sr_context.py` | 接线：`character_service`、`light_cone_service` 持有的是同一个 `wiki_client`；缓存目录没有被建出来 |
| `sr_od/backend/mcp/test_character_tools.py`、`test_light_cone_tools.py` | 注册冒烟；工具函数把入参转给收敛层并原样返回它的结果；只读标注还在 |
| `sr_od/backend/mcp/test_cw_lookup_tools.py` | 按名字命中一个时带常规技能；列清单与多候选时为空；来源抛异常时为空；`base_skills` 的字段说明和工具说明正文里都写着空列表的几种来路 |
| `sr_od/application/currency_war/knowledge/test_cw_char_base_skills.py` | 取的是对的形态（三月七巡猎、开拓者欢愉）；额外能力也带上；每个货币战争角色要么登记为给不出、要么能在名单里按名字对上数字编号；取数失败返回空元组 |

## 12. 边界与已知限制

不做的事：

| 不做的事 | 理由 |
|---|---|
| 刷新参数 | 缓存到期后，下一次查询自动重取 |
| 名单类数据、识别模板、`dungeon_drops.json` 的内容、货币战争的数据文件、账号数据接口链路、图形界面 | 本机制只管第 1 节的四类按需取的数据，其余不动 |
| 改两个查询工具的返回形状（信封不补输出模型） | 返回形状不变是定下的方向 |
| 遗器查询工具 `relic_lookup` | 它的数据文件 `relic_sets.json` 是名单类，照旧留在仓库 |
| 网页端点（`/game/*`） | 两个工具只有 MCP 面，消费者只有 MCP 会话 |
| 境外网络能不能直连两个数据源 | 没测过 |
| 打包脚本的扫描排除表、打包模块清单的既有差异 | 与本机制无关 |

已知限制：

- Windows 的文件名不区分大小写：两个只差大小写的标题会共用一个缓存文件。现行名单里没有这样的标题。
- 名字里有 Windows 文件名不许的字符（`\ / : * ? " < > |`）时写盘会失败，只打告警、不影响查询。现行名单里没有这样的名字。
- BWIKI 页面只认两个维基标记：BWIKI 改版把 `mw-parser-output` 和 `wgPageName` 都去掉的话，所有页面都会被当成「这一次没取到」——有旧缓存的回退，没有的报错。
- 名单外的条目查不到：官方词条还是前瞻的角色不在名单里，查不了。
- 取不到、又没有旧缓存的条目，第一次仍要等到超时：连接与读的上限在 `REQUEST_TIMEOUT_SECONDS`，域名解析出几个地址就可能各等一份连接超时，域名解析本身的时间不在超时里。之后 `STALE_RETRY_SECONDS` 之内不再重试。失败记录只在进程里，服务重启就清零。
- 所有取数共用一个取数器，一次只发一个请求、间隔不小于 `MIN_REQUEST_INTERVAL_SECONDS`。别的会话在批量查询时，这一次查询排在它们的请求后面，等多久没有上限。对局里的 agent 收不到服务日志，只能从工具说明正文和字段说明知道空列表可能是取不到。
- BWIKI 上没有页面的条目不记「没有这一页」：每查一次都向 BWIKI 发一个请求。新角色刚上线、BWIKI 还没建页时会出现。
- BWIKI 整站的页面地址变了（全部回 404）时，所有角色的行迹材料和光锥晋阶都变成 `null`。没有报错，只有服务日志里的告警。
- 官方接口会不会用不是 0 的 `retcode` 表达限流或临时故障，没有摸过。现在一律当成「接口对不上」，不回退旧缓存。
- 一次调用最坏约 23 秒（两次取数各等满 `REQUEST_TIMEOUT_SECONDS` 的两段，加一次取数间隔）。MCP 客户端一侧的超时设置没有统一摸底，调用方要留意自己的上限。
- BWIKI 对短时间里的连续请求限流，回 HTTP 567，阈值摸不准。逐页 GET 的单机实测：隔 2 秒连发 8 个请求、隔 15 分钟再来一轮，连做三轮都成功；紧接着 2 分多钟后又连发，到第 14 个请求被拦。12 分钟里发到第 10 次被拦；隔 44 分钟再发，5 次通过、第 6 次被拦，之后两分多钟再发仍被拦；也碰到过只连发 5 个就被拦的。被拦后的恢复时间不稳定：有隔 20 到 30 分钟才恢复的，也有隔 44 分钟就通过的。按每个 10 分钟 5 次的节奏，连发近 5 小时没有再被拦。POST 目前没被拦：16 次全部通过，其中有几次是 GET 刚被拦之后隔一两分钟发的；另有 2 次 POST 被接口拒绝过，那是一次带的标题超过 50 个回 toomanyvalues，参数超限不是限流。原因没查清，不要当成 POST 不限流。没被拦的时候，换请求头、换发请求的库，三组结果一样；是不是按来源地址算的，没有验证过。这一类失败归「取不到 BWIKI 的数据」：有旧缓存先回退，没有的报错并记失败时间。对查询的影响：短时间里连着查十来个本地没有缓存的行迹材料或光锥晋阶，可能触发；触发后后面的报「取不到 BWIKI 的数据」，`STALE_RETRY_SECONDS` 之内再查同一条目直接报错（失败记录不重试、有旧缓存先回退这两条照旧管用）。零星地查不受影响。要一次拿很多页（做全量核对）时别逐页抓：用批量脚本 `skills/sr-od-official-api/scripts/bwiki_bulk_fetch.py`（用法见该脚本文件头说明），全量 171 把光锥 + 94 个角色 10 次请求左右。
