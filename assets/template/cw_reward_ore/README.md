# 奖励晶矿模板(货币战争-备战 奖励面板晶矿识别用)

消费方:`src/sr_od/application/currency_war/obs/cw_identity_obs.py::find_ore_sights`(经框架 `TemplateLoader` 加载,带圆形掩码的多尺度模板匹配)。

游戏内晶矿仅金、蓝、灰三种(同色球在面板上的直径差异由 3D 透视产生,由多尺度扫描覆盖)。三套模板均按项目标准 `TemplateInfo` 圆形模板结构存放(`raw.png` + 圆形 `mask.png` + `config.yml`,由未压缩原始 PNG 源帧生成)。

## 目录与裁剪来源

- `gold/`(金晶矿,90×90,圆形掩码)← 原始双金球干净帧(归档 `reward_spheres_2_gold_clean.webp`),圆心 (1376, 331) r=45。
- `blue/`(蓝晶矿,64×64,圆形掩码)← 原始双球干净帧(归档 `reward_spheres_2_clean.webp`),圆心 (1328, 297) r=32。
- `gray/`(灰晶矿,38×38,圆形掩码)← 稀疏分离小球帧 `reward_spheres_11_sparse.png`,圆心 (1451, 402) r=19。

## 离线回归(全量 71 张备战存档帧)

- 识别方式:0.5x 降采样 + 圆形 `mask.png` + `TM_CCOEFF_NORMED`,阈值 0.68,单帧耗时 ~82ms。
- 检出:34 张正例帧顶层晶矿全命中(含 `reward_spheres_8` 1 金 5 蓝 2 灰、`reward_spheres_15` 顶层 13 颗全中且颜色 100% 一致、`shop_closed_lowhp` 20 颗全中);堆叠压在底层的晶矿待拾取顶层后下一帧自然露出。
- 假响应:37 张负例帧全部零误报(非开商店负例最高响应 0.645,开商店帧 0.657)。
