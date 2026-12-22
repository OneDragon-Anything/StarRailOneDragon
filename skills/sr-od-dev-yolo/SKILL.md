---
name: sr-od-dev-yolo
description: 当要给崩坏:星穹铁道一条龙训练或更新画面识别模型（YOLO）时用——第一次配置环境、查相关的仓库在哪、加一个新的识别种类、改已有的种类（并类、拆类、改名）、判断几样东西算不算同一个类、看某个玩法为什么选这些识别类、查类别登记表和标注数据放在哪、收截图做标注和派子 agent 复核、把已有的标注全量复查一遍、查重复的截图、切子集、训练、验证、发布和接入。凡是「模型认不出某个东西」「给某个东西加一类识别」「这两种怪要不要并成一类」「这张截图是不是重复了」「识别模型的文件在哪」「这个模型要认哪些类」「标注有没有标错」「定过案的框怎么让它不再被圈出来」「模型认出来了、标注里没有的地方定了不补，怎么记下来让它不再被列出来」「补数据重训」都用，即使没明说。画面上固定图标和文字的识别（模板、文字匹配）归 od-dev-screen-onboarding，小地图定位归 sr-od-dev-map-data。英文: train SR YOLO detect model, add detect class, merge detect classes, label screenshots, dataset layout.
---

# 星铁画面识别模型

> 训练和标注的工具都在 OneDragon-YOLO 仓库。本 skill 是流程和规范的唯一入口。那边 `OneDragon-YOLO/docs/` 里的流程文档只留「脚本怎么跑」，类别怎么登记、文件在哪，都以这里为准。

## 1. 这个 skill 管什么

星铁的画面识别模型（YOLO）从一张游戏截图，到自动化项目 StarRailOneDragon 能用的模型文件，中间的事都归这里。

后面各篇都用下面这套叫法：

- **类**：模型要认的一种东西，比如「扑满」「差分宇宙随意门」。
- **类名**：一个类唯一的名字，形如 `0075-差分宇宙随意门-cfyzsym`，由脚本按命名规范生成。开头的四位数字是编号，定了永不变。
- **登记表**：`OneDragon-YOLO/labels/sr/labels.csv`，列出所有的类，按分组排。
- **模型配置**：`OneDragon-YOLO/labels/sr/<模型名>.yaml`，写这个模型要认哪些类、哪些截图重复出现。
- **标注**：在截图上用框圈出要认的东西，写明它是哪个类。
- **子集**：为一个模型从全部截图里挑出来的那部分。
- **留出**：一批不参加训练的截图，训练完专门拿来验。
- **交付说明**：一件事做完，agent 交给负责人的那段话。写做了什么、结论是什么、哪些没做到。

模型认得对不对，取决于三件事：类别定得对、标注标得全、用接入以后的样子验。

## 2. 什么时候不归这里

| 要做的事 | 归哪里 |
|---|---|
| 认画面上固定的图标、按钮、文字（用模板或文字匹配，不训练） | od-dev-screen-onboarding |
| 小地图上算人物在哪 | sr-od-dev-map-data |
| 给读画面的工具加一个「调用现有模型」的识别器 | `od-dev-write-backend/references/analyze_screen.md` |

## 3. 要做什么，读哪里

| 要做的事 | 读哪里 |
|---|---|
| 第一次配置：两个仓库克隆在哪，`OneDragon-YOLO/.env` 怎么填 | `references/repos.md` |
| 找文件：登记表、标注、脚本、模型各在哪；号码怎么对应 | `references/structure.md` |
| 看一个类的图全不全（跑 `coverage.py`），或者要给它补截图 | `references/structure.md` 第 3 节 |
| 给模型加一个新类 | `references/new-class.md` |
| 几样东西算不算同一个类；并出来的类中文名怎么取；两个已有的类怎么并成一个 | `references/class_merge.md` |
| 改已有的类：改游戏里的名字、并进已有的类、把一个合并的类拆开、去掉一个类 | `references/new-class.md` 第 3 节 |
| 改某个模型要认哪些类、哪些截图重复出现 | `references/structure.md` 第 5 节 |
| 全量模型：认得所有类、给标注帮忙，怎么训、怎么用 | `references/full_model.md` |
| 锄大地靠什么识别、为什么选这些类、怎么训 | `references/world_patrol.md` |
| 模拟宇宙靠什么识别、为什么选这些类、怎么训 | `references/sim_uni.md` |
| 跑脚本：截图入库、同步标注、切子集、训练、验证、清理子集 | `references/structure.md` 第 8 节 |
| 训练一个模型（全量模型或玩法的模型）：从检查数据到验结果、清理 | `references/training.md` |
| 某个模型和别的模型不一样的地方（认哪些类、留不留出、怎么算训好、要不要发布） | 它自己那一篇的「怎么训」一节：`references/full_model.md`、`references/world_patrol.md`、`references/sim_uni.md`。差分宇宙还没有分篇，见 `references/training.md` 开头 |
| 训练完看报告：慢在哪一头，下次可以调什么 | `references/training.md` 第 3 节 |
| 做一批标注：收截图、粗标、自己标、每张图发子 agent 复核、留出；框怎么画、准不准怎么判 | `references/labeling.md` |
| 要派子 agent 复核一张图的标注：复核任务书怎么填、给它哪些材料 | `references/review_brief.md` |
| 把已有的全部标注复查一遍（训练以前清标注）：脚本怎么筛、圈出来的怎么复核、怎么处理 | `references/labeling.md` 第 5 节 |
| 负责人给一个圈出来的框定了案，要记下来、下一轮不再圈它（确认标记） | `references/labeling.md` 第 5.1 节 |
| 负责人给「认出没标」的一块定了不补，要记下来、下一轮不再把它列出来（不标标记） | `references/labeling.md` 第 5.2 节 |
| 派子 agent 复核脚本圈出来的框：全量复查的复核任务书 | `references/review_brief_full.md` |
| 查重复的截图：怎么判、全量扫描报的三类（整张重复、重复的框、同一个东西标成了两个类）、入库前查、查出以后怎么处理 | `references/labeling.md` 第 4 节 |
| 某个类的框有特别的画法；新加的类要不要记一条 | `references/special_classes.md` |
| 自己在标注工具 X-AnyLabeling 里画框、改框 | `OneDragon-YOLO/docs/sr-object-detect-pipeline.md` 第 3.3 节 |
| 发布模型，接入自动化项目 | `OneDragon-YOLO/docs/sr-object-detect-pipeline.md` 第 3.9 节 |
| 接入以后，自动化项目什么时候加载这个模型、改了模型配置什么时候生效 | `StarRailOneDragon/docs/develop/sr_od/screen_state/yolo_screen_detector.md` |

## 4. 必须知道的坑

- **OpenCV 读不了带中文的路径。** 中文 Windows 上 `cv2.imread` 找不到文件，`cv2.imwrite` 会把文件名写成乱码。读写图片一律用 `OneDragon-YOLO/src/one_dragon_yolo/common/cv2_utils.py` 里的 `read_image` 和 `save_image`。
- **两套号，别混。** 全局号码是类在 `SR-ObjectDet-Dataset/X-AnyLabeling/classes.txt` 里的行号减一，按类名里的编号排，所有类共用。模型自己的号码是切子集时重新排的，只在那一个模型里有效。模型报的号，要查它自带的 `labels.csv`（在 `OneDragon-YOLO/models/<子集名>/<训练名>/` 下）才知道是什么。
- **`classes.txt` 只放在 `SR-ObjectDet-Dataset/X-AnyLabeling/` 文件夹下。** 不能放进 `SR-ObjectDet-Dataset/yolo/`，那里的工具默认那个文件夹里只有标注。
- **`dataset.yaml` 里要写绝对路径。** 这个文件在 `OneDragon-YOLO/ultralytics/datasets/<子集名>/` 下。训练库找数据集用的是它自己记的全局设置，不一定是本项目的。切子集的脚本已经写成绝对路径，别手改成相对的。
- **导出模型的工具升级后要重新验。** `onnx`、`onnxruntime` 升级后，导出的格式可能变，而自动化项目用的加载器是另一个版本。
- **在 X-AnyLabeling 里标完，看一眼标注存没存错地方。** 它默认把标注存到图片旁边。本项目图和标注分放两个目录，所以打开 `SR-ObjectDet-Dataset/raw/` 下的图片文件夹之前，先把它的输出目录设成 `SR-ObjectDet-Dataset/X-AnyLabeling/annotation/`。用完发现 `raw/` 下面多出 json，把它挪回标注文件夹。
- **不要打印 `OneDragon-YOLO/.env`。** 里面有令牌。数据集的位置只看里面 `DATASET_PARENT_DIR` 这一项。
