# 锄大地：靠什么识别，为什么选这些类，怎么训

## 1. 靠什么识别

- **走路线**：靠小地图算人物在哪，不用识别模型。
- **打怪**：靠画面上的两个界面提示。出现「被锁定」或「可攻击」，就朝它所在的方向攻击。

调用模型的地方是 `StarRailOneDragon/src/sr_od/screen_state/yolo_screen_detector.py` 里的 `detect_should_attack_in_world`。用它的操作在 `StarRailOneDragon/src/sr_od/operations/move/move_directly.py`。

## 2. 选了哪些类

名单在 `OneDragon-YOLO/labels/sr/world_patrol.yaml`，以它为准。`include` 里只点名两个类：`0068-被锁定-bsd`、`0069-可攻击-kgj`。代码取的也是这两个分类。

自动化项目里，锄大地和模拟宇宙各有一项模型设置，各用自己的模型文件。锄大地还没训出自己的模型时，锄大地那一项先配模拟宇宙的模型（`yolov8n-640-simuni-0601`，它是照模拟宇宙的名单训的）。锄大地自己训出模型、发布以后，把那一项换成它，做法见第 4 节。

## 3. 为什么是这些

- **只收这两个。** 走路线靠小地图，打怪靠这两个提示，别的用不上。
- **没收怪物。** 有些地方没有小地图，想过像模拟宇宙那样靠识别怪物往前走。但锄地路线已经很多，没有小地图的路线实现难度大，性价比不高，所以没做。

## 4. 怎么训

照 `training.md` 第 1 节的必做清单走，模型名是 `world_patrol`。和别的模型不一样的地方：

- **只认两个类。** 切完子集打印的类别个数是 2。不是 2，先查 `OneDragon-YOLO/labels/sr/world_patrol.yaml`。
- **训练前先看这两个类的图够不够。** 跑 `coverage.py 0068 0069`，看表里哪些大小、位置是空的，读法见 `structure.md` 第 3 节。各种怪、各种场景都要有，这个表里看不出来，到文件夹 `SR-ObjectDet-Dataset/raw/0068-被锁定-bsd/` 和 `SR-ObjectDet-Dataset/raw/0069-可攻击-kgj/` 里抽看。
- **最怕误认。** 自动化项目走路时反复让这个模型看画面，报了「被锁定」或「可攻击」，就朝那个方向攻击。误认一次，人物就白打一次。所以验的时候两头都要看：
  - 有提示的截图：认得出。
  - 没有提示的截图（走路、对话、打开菜单、战斗结算）：一个框都不该报。
  - 自动化项目只取分数在 0.85 以上的框，验收也用 0.85（跑 `eval.py` 时最后一个参数传 0.85）。做法见 `training.md` 第 1 节第 5 步。
- **验误认的截图要自己留。** 子集只收有要认的类的截图，没有提示的截图不进子集。从自动化项目运行时存的截图里挑一批没有提示的，列一张清单交给 `eval.py`。运行时的截图在 `StarRailOneDragon/.debug/sr_od_mcp/screenshot/`。有提示的截图照常留出，写进 `OneDragon-YOLO/labels/sr/world_patrol_heldout.txt`。
- **训好要发布、接入。** 先按 `OneDragon-YOLO/docs/sr-object-detect-pipeline.md` 第 3.9 节发布模型。自动化项目那边改三处，把锄大地换成新模型：
  - `StarRailOneDragon/config/repository.yml`：`resource_download.models.world_patrol` 的 `default` 改成新模型名。
  - `StarRailOneDragon/src/sr_od/config/model_config.py`：`_DEFAULT_WORLD_PATROL` 改成新模型名，`_BACKUP_WORLD_PATROL` 改成上一个模型名。属性只认这两个常量，别的名字读出来会被改回默认。
  - `StarRailOneDragon/.github/workflows/test-check.yml`：CI 测试预下载模型那一步写死了模型名和目录，也改成新模型名。

## 5. 以后要新训的类

现在没有。
