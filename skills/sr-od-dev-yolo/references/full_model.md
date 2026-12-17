# 全量模型：认得所有的类，用来辅助标注

## 1. 它是什么

一个把登记表里所有的类都放进去训的模型。它不放进自动化项目，只在训练这边用：给新截图先粗标一遍，人或者 agent 再核对、补标，比从零画框快。

| | 全量模型 | 玩法的模型（锄大地、模拟宇宙、差分宇宙） |
|---|---|---|
| 认哪些类 | 登记表里所有的类 | 只有这个玩法用得上的 |
| 在哪里用 | 训练这边，给标注帮忙 | 自动化项目，边跑边认 |
| 要不要快 | 不要求 | 要 |

## 2. 怎么配

- 要认的类：`OneDragon-YOLO/labels/sr/full.yaml`，写的是 `groups: all`。登记表加了新类，这里不用改。
- 训练参数：`OneDragon-YOLO/src/one_dragon_yolo/sr/object_detect/sr_object_det_models.py` 里 `full` 那一条。
- 训练用的子集：`OneDragon-YOLO/ultralytics/datasets/full-2208/`。
- 训练好的权重：`OneDragon-YOLO/ultralytics/runs/full-2208/<训练名>/weights/best.pt`。导出的模型：`OneDragon-YOLO/models/full-2208/<训练名>/`。

## 3. 什么时候重训

加了新类，或者给已有的类补了不少截图和标注以后。它认不全，粗标就帮不上忙。

## 4. 怎么训、怎么拿来粗标

训练照 `training.md` 走，模型名是 `full`。全量模型不留出截图，有标注的图都拿去训。

粗标有两种用法：

- **人来做**：X-AnyLabeling 能加载导出的 `model.onnx`，对打开的图片自动标注，再由人核对。
- **agent 来做**：跑 `sr_object_det_prelabel.py full <截图文件夹> <输出文件夹>`。它用全量模型识别，把框写成 json，一个都没认出的图不写。参数见脚本开头的说明。
- **核对框画得准不准**：跑 `sr_object_det_grid_crop.py <截图> <输出文件夹> --json <标注文件>`。截图被切成几块放大，每块画着坐标网格，标注里的框也画在上面。小目标看得清，照着网格能读准坐标。改完一个框，加 `--box x1 y1 x2 y2` 把它单独裁出来看。

粗标出来的框只是草稿。没框出来的要补，框错类的要改，核对完才算标好。直接看整张截图估坐标经常偏，读坐标要对着放大的网格块读。

## 5. 认得不准的时候

看这个类的文件夹 `SR-ObjectDet-Dataset/raw/<类名>/`：图够不够，角度、大小全不全。不够就专门截图补进去，做法见 `structure.md` 第 3 节。补完同步、重训。
