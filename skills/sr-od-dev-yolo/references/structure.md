# 目录结构和关键文件

- 1. 三个地方
- 2. OneDragon-YOLO 里和星铁有关的文件
- 3. 数据集仓库的结构
- 4. 登记表的四列
- 5. 模型配置的四项
- 6. 号码怎么对应
- 7. 自动化项目 StarRailOneDragon 那边
- 8. 脚本

## 1. 三个地方

| 地方 | 放什么 |
|---|---|
| OneDragon-YOLO 仓库 | 训练工具、类别登记表、导出的模型 |
| 数据集仓库 SR-ObjectDet-Dataset | 截图和标注。它在 `OneDragon-YOLO/.env` 里 `DATASET_PARENT_DIR` 指的目录下面 |
| StarRailOneDragon 仓库 | 用模型的自动化项目 |

三个放在哪、怎么克隆，见 `repos.md`。命令都在 `OneDragon-YOLO/` 目录下用 `uv run` 跑。

## 2. OneDragon-YOLO 里和星铁有关的文件

| 位置 | 放什么 |
|---|---|
| `OneDragon-YOLO/labels/sr/labels.csv` | 登记表：所有的类，一行一个「游戏里的名字」，按分组排 |
| `OneDragon-YOLO/labels/sr/<模型名>.yaml` | 这个模型要认哪些类、哪些截图重复出现。一个模型一份，写法见第 5 节 |
| `OneDragon-YOLO/labels/sr/<模型名>_heldout.txt` | 这个模型留出的截图，一行一个，写截图的文件名去掉后缀。可以没有 |
| `OneDragon-YOLO/src/one_dragon_yolo/sr/object_detect/` | 星铁识别的脚本 |
| `OneDragon-YOLO/src/one_dragon_yolo/common/` | 各项目共用的工具：读写数据集、读写图片、导出模型、带监控的目标检测训练 |
| `OneDragon-YOLO/models/<子集名>/<训练名>/` | 导出的模型：`model.onnx` 和 `labels.csv` |
| `OneDragon-YOLO/ultralytics/datasets/<子集名>/` | 切出来的子集，不进 git |
| `OneDragon-YOLO/ultralytics/runs/<子集名>/<训练名>/` | 训练过程的数据，不进 git |

## 3. 数据集仓库的结构

```text
SR-ObjectDet-Dataset/
├── raw/                         图
│   └── <类名>/                  一个类一个文件夹
├── X-AnyLabeling/               标注
│   ├── classes.txt              类别清单
│   └── annotation/              标注的原件，不分文件夹，全部放在一起
├── yolo/                        训练用的 txt，不分文件夹，全部放在一起
└── tasks/                       旧的 Label-Studio 任务文件，不再用
```

**一张图和它的标注，靠文件名对应。** 图叫 `<名字>.png`，它的标注就叫 `<名字>.json`，训练用的就叫 `<名字>.txt`。标注和 txt 不按类分文件夹，所以要知道一个类有哪些标注，先到 `SR-ObjectDet-Dataset/raw/<类名>/` 看这个类的图，再按名字去找。

| 位置 | 放什么 |
|---|---|
| `SR-ObjectDet-Dataset/raw/<类名>/` | 截图，png 格式 |
| `SR-ObjectDet-Dataset/X-AnyLabeling/annotation/` | 标注的原件，一张图一份 json。**标注以这里为准**。每个框写着类名，和框的四个角在图上的位置 |
| `SR-ObjectDet-Dataset/X-AnyLabeling/classes.txt` | 类别清单，一行一个类名，按编号排。行号减一就是全局号码 |
| `SR-ObjectDet-Dataset/yolo/` | 训练用的 txt，由 json 转出来，不手改。每行一个框：全局号码和框的位置 |

一张图里要认的东西一个都没有时，不写它的 json 和 txt。

文件名是 `<类名>-序号.png`。早期的图序号是五位，例 `0001-扑满-pm-00001`。入库脚本收的新图序号从四位起，例 `0075-差分宇宙随意门-cfyzsym-0001`，接着这个类已有的往后排。序号的位数不统一，看序号别数位数。

两条规矩：

- 图和标注分放在两个目录。图在 `SR-ObjectDet-Dataset/raw/`，标注在 `SR-ObjectDet-Dataset/X-AnyLabeling/annotation/`。
- 一张图归哪个类的文件夹，按「拍它的时候想拍的类」定。图里别的要认的东西照样标进它的标注，不靠文件夹体现。

**一个类的文件夹，就是这一个类的图集。** 按类分文件夹，一个类的截图都在一处。标注前不认识它长什么样，就先看它的文件夹。别的文件夹里碰巧也拍到了它，是附带的，不用盯着。文件夹不用手工建，第一次给这个类入库截图时，入库脚本自动建好。

**图全不全，跑 `coverage.py` 看，不用一张张翻。** 它统计这个类每个标注框在截图上的大小和位置，出一张表。行是框的长边分成的六档（不到 32、32–64、64–128、128–256、256–512、512 以上像素），列是框的中心落在画面九宫格的哪一格。哪一格一个框都没有，就显示成 `.`。

- 空着的格子，就是这种大小、这个位置还没有图。补图就冲着空格子去。补完入库、同步，再跑一遍，看格子填上没有。
- 表只说明哪一格是空的，不说明实机会不会遇到那一格。自动化运行时镜头的上下角度基本固定，要认的东西只出现在某些高度的范围内，有的格子空着是正常的。空格子要不要补、补不补得上，另定。
- 角度、状态、场景上的不同，这张表看不出来。
- 不带参数，每个类出一行汇总，按框数从少到多排。带类名就只统计这些类，各出一行汇总加一张表；类名可以只写开头几位，如 `0075`。

文件夹里的图，标注里必须真的有这个类，不然看文件夹会看不准。同步脚本跑完会报出没做到的图：没有标注文件的，和标注里只有别的类的。见到了先补标注，或者把图挪走。

## 4. 登记表的四列

`OneDragon-YOLO/labels/sr/labels.csv` 有四列：`name`、`cate`、`v1`、`group`。

| 列 | 是什么 | 例子 | 谁在用 |
|---|---|---|---|
| `v1` | 类名 | `0075-差分宇宙随意门-cfyzsym` | 唯一和标注数据挂钩的一列。文件夹名、标注框上写的名字，用的都是它。按命名规范由脚本生成，写法见 `new-class.md` 第 2 节第 4 步。开头的四位编号是模型配置选类用的 |
| `name` | 游戏里的名字 | 差分宇宙·随意门 | 给人看 |
| `cate` | 分类 | 差分宇宙随意门 | 导出模型时写进模型自带的 `OneDragon-YOLO/models/<子集名>/<训练名>/labels.csv`。自动化项目按它筛选识别结果 |
| `group` | 分组 | 模拟宇宙与差分宇宙 | 表按它排，同组的东西挨在一起。模型配置可以按它选类。不参与号码，也不写进模型 |

分组有这些：怪物、可破坏物、模拟宇宙与差分宇宙、界面提示。模拟宇宙和差分宇宙共用的东西放在同一组，比如下层入口和随意门。

长得像的几个怪可以共用一个类名，例子里 `0004-重子-zz` 这一个类就含重子、反重子、无想面具。标注只写到类名这一层，所以合进去以后数据里分不出是哪一个。

## 5. 模型配置的四项

一个模型一份：`OneDragon-YOLO/labels/sr/<模型名>.yaml`。训练轮数这类参数不在里面，在 `specs.py`。

```yaml
# 按分组选：这些分组里的类全进。写 all 是全部的类
groups: []
# 按编号加：类名开头的四位数字，要加引号
include: ['0068', '0069', '0075', '0076']
# 按编号去掉
exclude: []
# 含有这些类的截图在子集里重复出现几次，1 是不重复
oversample:
  ids: ['0075', '0076']
  times: 5
```

一个类进不进这个模型，只看一条规则：分组在 `groups` 里，或者编号在 `include` 里，并且编号不在 `exclude` 里。

- **玩法还会长期加新东西的**（差分宇宙）：用 `groups` 选。以后往登记表加了新类，只要分组填对，这里不用改，下次切子集它自己进来。
- **玩法不再变的**（锄大地、模拟宇宙）：用 `include` 逐个点名。名单定死，别处加类不会带到它身上。
- **整组里有个别不用的**：`groups` 选整组，再用 `exclude` 摘掉那几个。
- **某个类的截图太少**：写进 `oversample` 的 `ids`。它必须也是这个模型要认的类。
- **全量模型**：`groups` 写 `all`，见 `full_model.md`。

写错了脚本会停下来报错，并列出能写的值。会报错的有：分组名不在登记表里、编号不存在、项名写错、要重复出现的类不是这个模型认的类。

## 6. 号码怎么对应

1. **全局号码。** 类在 `SR-ObjectDet-Dataset/X-AnyLabeling/classes.txt` 里的行号减一。所有类共用这一套，按类名里的编号从小到大排。编号永不变，所以登记表怎么重排都不影响它。
2. **标注。** json 里每个框写的是类名，不写号码。
3. **同步。** 脚本把 json 转成 `SR-ObjectDet-Dataset/yolo/` 里的 txt，每个框写成「全局号码 + 框的位置」。
4. **模型自己的号码。** 切子集时，脚本挑出这个模型要的类，重新从 0 排号，写进子集的 `dataset.yaml`。
5. **导出。** 模型自带的 `OneDragon-YOLO/models/<子集名>/<训练名>/labels.csv` 有三列：模型自己的号码、去掉中文的类名、分类。自动化项目拿到模型报的号，查这份文件，按分类筛选识别结果。

拿随意门举例：它的全局号码是 74。在差分宇宙模型里它是 2 号，`OneDragon-YOLO/models/<子集名>/<训练名>/labels.csv` 里写着 `2,0075-cfyzsym,差分宇宙随意门`。

## 7. 自动化项目 StarRailOneDragon 那边

| 位置 | 放什么 |
|---|---|
| `StarRailOneDragon/assets/models/<类别>/<模型名>/` | 下载来的模型：`model.onnx` 和 `labels.csv` |
| `StarRailOneDragon/src/sr_od/config/model_config.py` | 每个用途用哪个模型 |
| `StarRailOneDragon/config/repository.yml` | 模型从哪里下载 |
| `StarRailOneDragon/src/sr_od/screen_state/yolo_screen_detector.py` | 调用模型的识别器 |

## 8. 脚本

都在 `OneDragon-YOLO/src/one_dragon_yolo/sr/object_detect/` 下。在 `OneDragon-YOLO/` 目录下跑，写法是 `uv run python -m one_dragon_yolo.sr.object_detect.<脚本名>`。参数看每个脚本开头的说明。

训练分两层。训练本身（开监控、训练、训完出报告）是各项目共用的，在 `OneDragon-YOLO/src/one_dragon_yolo/common/train_det_utils.py`。星铁继承它，加上自己管数据的那一段（切子集）和导出，就是下面的 `trainer.py`。

| 脚本 | 做什么 | 什么时候跑 |
|---|---|---|
| `import_images.py` | 把截图收进 `SR-ObjectDet-Dataset/raw/<类名>/`。清单是一张文本文件，一行一张：截图路径、制表符、类名。类名不在登记表里就拒绝。入库前查重复，重复的不入库 | 有新截图 |
| `sync_labels.py` | 按登记表重写 `SR-ObjectDet-Dataset/X-AnyLabeling/classes.txt`，再把 json 转成 `SR-ObjectDet-Dataset/yolo/` 里的 txt。最后报出放在类的文件夹里、标注里却没有这个类的图，和散落在图片文件夹里的标注文件 | 登记表改过、标注改过之后 |
| `build_subset.py` | 切子集。读 `OneDragon-YOLO/labels/sr/<模型名>.yaml`，挑图、拼图、排模型自己的号码。有要认的类一个框都没有时，会单独提醒 | 训练之前 |
| `train.py` | 训练并导出。训练期间记资源占用，训完出一份训练报告 | 训练 |
| `eval.py` | 用自动化项目自己的加载器，在一批截图上跑导出的模型 | 训练之后 |
| `naming.py` | 给新类起类名：传游戏里的名字，按命名规范打印类名。只打印，不写文件 | 登记新类之前 |
| `rename.py` | 给已有的类改类名：一起改登记表、数据集里的文件夹和文件名、标注里写的类名、留出清单。加 `--dry` 只预览 | 游戏改了名字，或者名字写错了 |
| `move_misfiled.py` | 把放在类的文件夹里、标注里却没有这个类的图，挪到标注里有的某个类的文件夹。加 `--dry` 只预览 | 同步脚本报出这种图以后 |
| `prelabel.py` | 用训练好的模型给一批截图先粗标，把框写成 json。一个都没认出的图不写 | 标新截图之前 |
| `grid_crop.py` | 把一张截图切成几块放大，每块画上坐标网格。加 `--json` 把一份标注里的框画上去；加 `--box x1 y1 x2 y2` 只裁这个框周围 | 核对框、读准坐标 |
| `class_gallery.py` | 看一个类长什么样：从数据集里挑这个类的几个框，裁出来放大排成图，配上那张截图上方的名字条。带几个类名加 `--compare` 是几个类各一行拼成一张；加 `--gray` 出黑白的；加 `--skip` 跳过最大的几个框 | 判断几样东西算不算同一类；不认识一个类长什么样 |
| `review_pack.py` | 给一张截图的标注出复核用的材料包：整张图切四块放大、每个框单独放大、涉及类的示例，外加一份清单。复核的子 agent 只看这个文件夹 | 每张图标完、发子 agent 复核之前 |
| `coverage.py` | 按类统计标注框的大小和位置，出表，空格子显示成 `.`。不带参数每个类一行汇总；带类名只统计这些类，各出汇总和表；加 `--all` 全部出表。读法见第 3 节 | 要给一个类补截图之前，补完以后 |
| `duplicates.py` | 找重复的截图。不带参数是全量扫描，报三类：整张重复的截图组、重复的框、同一个东西标成了两个类（有这一类时退出码是 1）。带截图路径是入库前查：每张给「能加入」或「不建议加入」。怎么判、查出以后怎么办见 `labeling.md` 第 4 节 | 训练之前；入库脚本会自动调 |
| `specs.py` | 每个模型的训练设置，一个模型一条：子集名、输入大小、轮数、批大小这些。要认的类不在这里。不是命令 | 加新模型、改训练设置 |
| `trainer.py` | 星铁的训练类：切子集、训练、导出。继承公共包的训练。`build_subset.py` 和 `train.py` 两个命令调的就是它。不是命令 | 改训练的做法时用 |
| `config.py` | 读登记表和各类清单的函数。不是命令 | 改脚本时用 |

`eval.py` 要在自动化项目的环境里跑，写法见它开头的说明。

每次训练的目录 `OneDragon-YOLO/ultralytics/runs/<子集名>/<训练名>/` 里有三样东西：`results.csv`（每一轮的分数）、`resources.csv`（资源占用记录）、`train_report_<时间>.txt`（训完的报告，每次一份）。怎么看见 `training.md` 第 3 节。
