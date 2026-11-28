# analyze-pc-alt-hint 设计对抗报告（attack）

> 攻击执行：iteration-design.md §7 三核（核一·无前提 / 核二·规范遵循 / 核三·治本）。
> 依据主张已逐条回查代码与文档；零阻断项，建议项 4 条。

## 攻击点清单

### A1
- 【位置】landing.md「正本更新清单」第 4 条（L47）
- 【攻击内容】该条写「`mcp-implementation.md`：click_game pc_alt 参数示例文案（L50 附近摘录）← 3.1（§2.4 文案变更）」。回查 `mcp-implementation.md` L45-52：该处摘录的是 `click_game` **参数 Field description**（「点击前是否按住 Alt 解锁光标;大世界等 pc_alt=true 画面必需」），而 design §2.4 改的是 **docstring 末段**（「画面是否锁光标看建档的 pc_alt」→「看 analyze_screen 返回的 pc_alt」）——被改的那句话在 `mcp-implementation.md` 全文不出现（grep「锁光标画面点击会落空 / 看建档的 pc_alt」仅命中被审文档自身）。即：该清单项的归因（← §2.4 文案变更）与目标位置（L50 摘录）对不上。实现者按清单执行时要么发现无可改内容空转，要么越出 §2.4 范围顺手改 L50 的 Field 文案（设计未要求、未定稿措辞 = 在无审查语境自行设计）。
- 【严重度】建议
- 【规范或证据出处】iteration-design.md §5.4（全量同步复查：引用锚存在性/文件面真实路径）；§3.2 正本更新清单格式「每行：正本文档：节 ← 本迭代哪个阶段导致」——本条「节」与「导致」不对应。

### A2
- 【攻击内容】design §1 现状症状把「`click_game` 工具描述只举『大世界等』例子」列为症状的一部分，§2.4 只改 docstring 末段获取指引；但 `click_game` 参数的 Field description（`mcp/app.py` L309：「点击前是否按住 Alt 解锁光标;大世界等 pc_alt=true 画面必需,其余 False」）同样是模型可见面（经参数 schema），同样只举大世界例子、同样不指向获取渠道，本迭代不改。缓解因素：`analyze_screen` 新字段的 description 已点名 click_game 并说明双向语义，信息闭环主体成立；此处仅是「只举大世界例子」这一症状残留半边。
- 【严重度】建议
- 【规范或证据出处】核一·试读（模型消费视角走查）；design.md §1 症状表述与 §2.4 改动范围的自洽性。

### A3
- 【攻击内容】landing 3.1 完成判据第 2 条要求测试「描述文本逐字一致」（即断言 `AnalyzeScreenOut.pc_alt` 的 Field description 字符串与 §2.2 文本相等）。按项目测试纪律，这是锁文案而非锁行为的断言：描述文本不是会静默故障的代码路径，逐字断言会把措辞微调变成测试红，属低价值高脆性用例。字段存在性与默认值断言已足够守住契约。
- 【严重度】建议
- 【规范或证据出处】AGENTS.md「测试规范」10.1（写不出锁的期望表现的/琐碎逻辑不测）；「测试红了，先判断再改」——文案变更会批量触发此类红。

### A4
- 【攻击内容】design §3 末行写「实机验证判据见 landing.md 阶段 2」，landing 对应小节标题为「## 3.2 实机验证」。引用锚编号不精确（「阶段 2」≠「3.2」，按 landing 小节序号引用应写 3.2）。不影响可执行性（全文唯一实机验证阶段，不会误指），属锚点卫生问题。
- 【严重度】建议
- 【规范或证据出处】iteration-design.md §5.4（引用锚存在性，全量同步复查项）。

## 核验通过项（依据主张回查记录，无攻击点）

- **§1「11 个锁光标画面」**：`assets/game_data/screen_info/` 下 `pc_alt: true` 的分 yml 恰为 11 个（`_od_merged.yml` 为合并缓存不计），与 §2.5 名单逐条一致，无名单外第 12 个。
- **§2.1「asdict 同构转换自动跟随」**：`schemas.py` L100-106 `from_backend` 为 `cls(**asdict(result))`，docstring L104 明言「dataclass 字段增删时本转换自动跟随」。主张成立（注意 pydantic 对多余 kwarg 静默忽略，故 `AnalyzeScreenOut` 必须显式加同名字段——design §2.2 已明确要求，无缺口）。
- **§2.1 HTTP 零改动主张**：`design-principles.md` P15（L142）原文逐字含「HTTP 侧仍序列化框架 dataclass（字段同名，输出一致）」；`http.md` L14 `/game/analyze` 返回列存在。锚点对位。
- **§2.3 填值代码**：`screen_loader.screen_info_map` 存在（`screen_loader.py` L49）；`screen_info.pc_alt` 存在（`screen_info.py` L20）；`backend_context.analyze`（L869 起）现有 `screens[0].is_precise` 判定先例（L935、L943），插值点真实存在。
- **§2.4 原文引用**：`mcp/app.py` L315-316 与 design「原」句逐字一致。
- **§2.5「第 3 行 pc_alt: true」**：11 个 yml 均在第 3 行。核实。
- **§2.6 取舍依据**：`screen_match.py` L8/L29「纯实测/非建档配置」语义存在；`markdown_render.py` L86-87 `get_screen_detail` pc_alt 提示先例存在；「自由光标下 Alt+点击无害」先例存在于 `enter_game.py` L98 与 `back_to_normal_world_plus.py` L216/L305。
- **§3 重连语义**：`mcp.md` L32 先例句「字段本身不重连也在返回 JSON 里」存在，引用语义准确。
- **landing 文件面**：六个文件路径全部真实存在；三个测试文件均在（`test_backend_context.py` L123/L146/L352/L393 有 analyze 精准/模糊用例，`test_schemas.py` L27-28、`test_mcp_app.py` L178/L338 现有构造均为带默认值字段的 kwargs 构造，「现有构造兼容」主张成立，含 `test_http_routes.py` 的既有构造同样兼容、无需入文件面）。
- **正本更新清单锚点**：`architecture.md` L25（schemas.py 行）/ L55（analyze() 表行）、`mcp.md` L31「返回体只含识别数据」、`http.md` L14、`mcp-implementation.md` L50 均存在（唯 A1 所述归因错位）。
- **实现者试读**：以实现者身份走 design §2.2→§2.4 与 landing 3.1——字段定义、逐字文案、填值代码、测试口径（精准=true / 精准=false / 模糊=false / 透传 / 默认值）均有确定答案，无需再设计；离线路径、防御分支（查不到按 False）均已裁定。

## 核二·规范遵循

- design 三节（§0 元信息含状态与文档清单 / §1 含明确不解决 / §2 单文档完整深度）：齐。
- landing 三阶段各七件（范围/设计依据/文件面/依赖/优先级建议/完成判据/验收凭据形式）：齐；首节完成前常规检查自包含、阶段判据引用不复述；固定末阶段=正本更新且判据=清单清零：齐。
- 依据就地标注：关键主张均带「依据：」且经回查成立（见上节）；无过程叙事；README 格式符合模板。
- 依据标注外的发现仅 A3（测试判据与测试纪律的张力）、A4（锚点编号）。

## 核三·治本

- **归层成立**：pc_alt 信息在建档与 click_game 参数两端都存在，缺的是「识别返回→模型」这一段链路，定位为信息链路缺口（约定层）准确——不是表示层缺属性，也不是流程层缺陷。
- **修的是根**：方案是机制级补链（字段随建档通用填充，任意画面自动跟随，不建名单第二真源、不逐画面打补丁），明确不解决清单划清边界。非症状补丁。
- **同族问题**：`get_screen_detail` 渲染层的同款提示（markdown_render L86-87）是同族前例，但两者是不同信息通道（查档通道 vs 识别通道）各补一次，且本迭代方案是通用机制而非逐件文案——不构成「第二次逐件修、该升架构件」的形态。

## 结论

**收敛（可定稿）。** 无阻断项。建议项 A1-A4 可在定稿或落地期顺手处置（A1 建议修正清单第 4 条的归因指向或改为「补 L50 Field 描述获取指引」并纳入 §2.4 范围；A3 建议判据改为断言字段存在与默认值，不逐字锁文案），不构成定稿门槛。
