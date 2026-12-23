# 画面额外识别器（per-screen recognizer）

> `analyze_screen` / `/game/analyze` 画面**精准命中**后,按 `screen_name` 自动跑该画面声明的额外识别器,把**结构化领域事实**塞进返回的 `extras` 字段。本文讲怎么加一个识别器。
> 原则见 od-dev-write-backend skill §3.1（server 给领域事实）。
> 登记了**画面观察器**的画面不走识别器（观察器读画面并写对局状态，和 bot 的画面 op 调同一段代码），见 [architecture.md](architecture.md)「画面观察器」节。

## 机制一句话

每个画面把自己的「额外识别」写成一个 `ScreenRecognizer` 子类（类属性 `screen_name` + `recognize()` 方法),放在 `sr_od.application`（或 `sr_od.operations`)下的任意位置 → 框架扫描自动发现、注册 → `analyze` 精准命中该画面时自动调用,结果进 `extras`。**无需改中心注册表**。

## 契约（公共包 `one_dragon/base/screen/screen_recognizer.py`)

```python
class ScreenRecognizer:
    screen_name: str   # 中文画面名,与 ScreenMatch.screen_name 一致(如 '货币战争-备战')
    extras_doc: dict[str, str] = {}   # extras 字段名 → 一行语义说明(键集与 recognize 返回一致)

    def recognize(self, ctx, image, screen_info) -> dict | None:
        # 对该画面做额外识别,返 JSON 可序列化的领域事实 dict;无内容/不适用返 None
        ...
```

- `ctx`:运行上下文（`screen_loader` / `ocr_service` / `tm`）。
- `image`:`analyze` 已截的 RGB 画面（复用,别重截）。
- `screen_info`:命中画面的 `ScreenInfo`（可读 `area_list` 取 `pc_rect`）。
- 返回:**JSON 可序列化 dict**（画面特定结构,框架不规定）。
- `extras_doc`:**必声明**（字段说明的单一源,随代码走）。`analyze` 把它与 `extras` **平级**返回
  （`AnalyzeScreenResult.extras_doc`,数据归数据、说明归说明,不塞进 extras）—— 调用方拿到
  extras 的同时就拿到字段语义,不必知道当前是什么画面、也不必另查文档。说明里写清取值格式、
  读不到时的值（不给默认值，规矩见 [architecture.md](architecture.md)「画面观察器」一节的「给 agent 的读数不补默认值」）、可靠性注意（如 SIFT 待实测）;加 / 改字段时同步键集。

## 加一个识别器（3 步）

**1. 建文件**:在对应 app 目录下（推荐 `<app>/recognizers/<xxx>_recognizer.py`),或通用 operation 包下（非 app 画面如登录 / 菜单）。

**2. 写子类**:设 `screen_name` + 声明 `extras_doc` + 实现 `recognize()`。鼓励内部用领域模型类组装再 `asdict()` 转 dict（工程化质量:类型化单一真相源;`extras_doc` 键集与该模型字段一致）。

```python
# 例:src/sr_od/application/<app>/recognizers/foo_recognizer.py
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer

if TYPE_CHECKING:
    from cv2.typing import MatLike
    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext


@dataclass
class _FooState:
    count: int | None
    name: str | None


class FooRecognizer(ScreenRecognizer):
    screen_name: str = '某画面'   # 必须与 screen_info 的 screen_name 一致

    # extras 字段说明(随 analyze 响应平级返回 extras_doc;键集与 _FooState 一致)
    extras_doc: dict[str, str] = {
        'count': '某数量(int;读不到→None 不伪造)',
        'name': '某名字(str;读不到→None)',
    }

    def recognize(self, ctx: 'SrContext', image: 'MatLike', screen_info: 'ScreenInfo') -> dict | None:
        # 读画面、组装领域事实(SR 端 ctx 类型按项目惯例窄化为 SrContext,同 SrOperation)
        return asdict(_FooState(count=..., name=...))
```

**3. 验证**:无需注册 —— 扫描器（`screen_recognizer_scan.scan_recognizers`）启动后/首次精准命中时自动发现。测试见 `sr-od-test/.../test_<xxx>_recognizer.py`。

## 硬约束（recognize 作者必读）

### 并发安全（关键）

`analyze_screen` 是观察类 tool,**不查 `run_slot`** → 可在某 operation **运行期间**被并发调用（观察类可与 bot run 并行）。故 `recognize` 必须是**纯读**:

- **不写 `self.`**:缓存的 recognizer 实例在并发 `recognize()` 间共享,`recognize` 不得改实例状态,只读 / 用传入的 `ctx` / `image` / `screen_info`（保持可重入）。
- **不复用带「业务语义」进程级可变状态的 reader**:如货币战争 `cw_observation.read_phase_round` 成功时写模块全局 `_last_phase_round`（last-known-good 兜底）,并发 analyze 会和 operation 竞争污染兜底值。要 phase 就用纯解析（只 OCR + 正则,不缓存）,如 `cw_observation.parse_phase_round_text`,别直接复用这类会写状态的 reader。
- **透明缓存类共享状态可放心复用**:如 `ocr_service._cache`,其并发异常已被内部兜住（`_clean_expired_cache` 吞 `ValueError`）,属透明缓存,不在上条禁止之列。

货币战争这边没有识别器：备战家族、简报、投资环境、投资策略、结算三个画面、开拓商店、位面详情都登记了画面观察器，bot 那边读同一个画面用的也是同一段读法（见 [architecture.md](architecture.md)「画面观察器」节）；`currency_war/obs/recognizers/` 目录已经不存在。

游戏业务侧参考（SIFT 头像识别 + tab 态分支）：

- `treasures_lightward/obs/recognizers/tl_team_recognizer.py`（忘却之庭-编队）：读核心在同级 `obs/tl_team_obs.py`——tab 激活态按标签区亮度判别驱动左侧列表分支；队伍槽/网格/预设卡头像走脸库 `character_avatar` SIFT（`TemplateLoader` 特征缓存 + `feature_match_for_one`，与 `check_team_members_in_world` 同范式）；歧义以候选集诚实返回不硬猜。

> 识别器只读不 click / 不写状态，这一条只对走识别器的画面成立。要读又要写状态的画面，做成画面观察器：认画面和上报是同一段代码，bot 的画面 op 调的也是它（见 [architecture.md](architecture.md)「画面观察器」节）。要点击才能拿到的信息（如简报的词缀效果，要点词缀才弹出来）观察器和识别器都不做——那是动作，归 bot 的画面 op（`CwScreenBriefing._collect_affix_effects`）。

### OCR 缓存复用（省冗余 OCR）

缓存怎么算同一次查询见 [文字识别](../../one_dragon/modules/ocr.md) 第 1 节。框架各识别入口的 `crop_first` 默认是 `True`（先裁剪），所以 `analyze` 这条链上要复用全图 OCR 的地方都显式传 `False`：`find_screen_matches`（`sr_od/backend/screen_match.py`）遍历候选画面的全部区域，其中不带颜色范围的区域，和回传 OCR 文本的那次全图识别共用同一份；带颜色范围的区域按先裁剪查（原因见同一篇文档 3.2）。

- 识别器（recognizer）里读文字要**显式传 `crop_first=False`**，且读 `color_range=None` 的 area → 命中 analyze 同一缓存，不触发冗余 OCR。不传就按默认值各裁各的，每处多一次识别。
- 自带 crop+resize（新 ndarray，不同 `id(image)`）的 reader → 独立 OCR（结果正确但非零成本）。

### 错误隔离 + JSON 可序列化

- `recognize` 抛异常 → 框架兜成 `extras=None`,**不中断 analyze**（OCR + 画面匹配结果照常返回)。故识别器内部不必层层 try,但**返回的 dict 必须 JSON 可序列化**（框架会 `json.dumps` 校验;含 `datetime` / numpy 标量 / 自定义对象的值会被拦下 → `extras=None`)。
- **保持精简**:`extras` 直接计入 MCP tool 响应 token 预算（计入 MCP 客户端的 tool 响应 token 预算),只返决策需要的语义字段,别倒整张原始 OCR / 坐标表。

### 读数怎么给

和画面观察器同两条规矩：见 [architecture.md](architecture.md)「画面观察器」一节的「画面的识别范围有界定」和「给 agent 的读数不补默认值」。识别器交回的读数同样照办。

### 不稳定字段不硬塞（避免假信号）

某字段这一帧没读到时返 `None`，标量和列表都是；只有读了、确实没有的列表才给空 `list`，**不编造**（规矩见 [architecture.md](architecture.md)「画面观察器」一节的「给 agent 的读数不补默认值」）。能稳定产出哪些字段就产出哪些,其余等识别成熟后再加。

## 扫描与缓存

- 扫描根:`sr_od.operations` + `sr_od.application`（同 `operation_registry`)。新建 recognizer 文件即自动发现。
- 三重过滤:`ScreenRecognizer` 子类 + `__module__` 守卫（防 re-export）+ 排除基类 / `*Base`。
- 惰性:首次精准命中触发整树扫描（rglob + importlib,一次性几十~几百 ms);之后进程级缓存,只 `dict.get`。`refresh=True` 强制重扫（测试 / 热加 recognizer）。
- 与 `operation_registry` 唯一差异:扫描期**无参实例化**（op 扫描纯反射不实例化)→ recognizer `__init__` 必须无副作用、零参数。

## 相关

- 架构:[architecture.md](architecture.md)「画面额外识别器」节
- MCP:`analyze_screen`(适配器结构见 [architecture.md](architecture.md)「适配器」节) / HTTP:[http.md](http.md) `/game/analyze`
- 原则:od-dev-write-backend skill（§3.1 server 给领域事实;识别器硬约束见其 references/analyze_screen.md）
