# 相关的仓库和放在哪

## 1. 两个仓库

| 仓库 | 地址 | 放什么 |
|---|---|---|
| OneDragon-YOLO | `https://github.com/OneDragon-Anything/OneDragon-YOLO` | 训练工具、类别登记表。导出的模型不进 git |
| SR-ObjectDet-Dataset | `https://www.modelscope.cn/datasets/DoctorReid/SR-ObjectDet-Dataset` | 截图和标注 |

StarRailOneDragon 是用模型的自动化项目，本身也是一个 git 仓库。

## 2. 放在哪

三个并排，放在同一个父目录下：

```
<父目录>/
├── StarRailOneDragon/          自动化项目
├── OneDragon-YOLO/             训练工具
└── dataset/                    数据集的上一级目录
    └── SR-ObjectDet-Dataset/   截图和标注
```

- `dataset/` 这个名字随意。其他游戏的数据集也放在它下面。
- 把 `OneDragon-YOLO/.env.example` 复制成 `OneDragon-YOLO/.env`，`DATASET_PARENT_DIR` 填 `dataset/` 的路径。

## 3. 数据集仓库要知道的

- **不登录拿不到。** 匿名克隆和匿名接口都会被拒。先用有权限的 ModelScope 账号登录，登录办法以 ModelScope 数据集页面上的说明为准。
- **它带着全部原图，体积大。** 原图有几 GB，下载前留够磁盘空间。
- **本机这一份不一定带 git。** 克隆来的，文件夹里有 `.git`，能提交、推送；下载来的，没有，改动只存在于这一台机器上。动它以前先看有没有 `.git`。没有 git，删了、改错了就找不回来，所以删和改以前，先把要动的文件复制到数据集外面。
- **截图和标注都只在这个数据集里。** 在标注工具 X-AnyLabeling 里画的框、agent 写的标注、入库的截图，改的都是这个数据集里的文件。有 git 的，改完提交、推送。没有的，要同步回 ModelScope 得另外想办法，交付说明里写明哪些改动还只在本机。
