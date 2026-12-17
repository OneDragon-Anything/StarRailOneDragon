# 锄大地：靠什么识别，为什么选这些类

## 1. 靠什么识别

- **走路线**：靠小地图算人物在哪，不用识别模型。
- **打怪**：靠画面上的两个界面提示。出现「被锁定」或「可攻击」，就朝它所在的方向攻击。

调用模型的地方是 `StarRailOneDragon/src/sr_od/screen_state/yolo_screen_detector.py` 里的 `detect_should_attack_in_world`。用它的操作在 `StarRailOneDragon/src/sr_od/operations/move/move_directly.py`。

## 2. 选了哪些类

名单在 `OneDragon-YOLO/labels/sr/world_patrol.yaml`，以它为准。`include` 里只点名两个类：`0068-被锁定-bsd`、`0069-可攻击-kgj`。代码取的也是这两个分类。

锄大地用的模型文件和模拟宇宙是同一个。模型里 38 个类都在，代码只取这两个。

## 3. 为什么是这些

- **只收这两个。** 走路线靠小地图，打怪靠这两个提示，别的用不上。
- **没收怪物。** 有些地方没有小地图，想过像模拟宇宙那样靠识别怪物往前走。但锄地路线已经很多，没有小地图的路线实现难度大，性价比不高，所以没做。

## 4. 以后要新训的类

现在没有。
