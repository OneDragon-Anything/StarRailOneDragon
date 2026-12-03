# 奖励晶矿模板(货币战争-备战 奖励面板晶矿识别用)

消费方:`src/sr_od/application/currency_war/obs/cw_identity_obs.py::find_ore_sights`(多尺度模板匹配)。

游戏内晶矿仅金、蓝、灰三种(同色球在面板上的直径差异由 3D 透视产生,由多尺度扫描覆盖),各保留 1 张无邻球干扰的无损 webp 裁片。

## 裁剪来源

- **金晶矿** ← fixture `reward_spheres_2_gold_clean.webp` (1376,331) r45 → 90px 方裁片(稀疏双金球干净源,无切边与杂线干扰)。
- **蓝晶矿** ← fixture `reward_spheres_2_clean.webp` (1328,297) r32 → 64px 方裁片(稀疏 2 球干净源,无邻球与边界线干扰)。
- **灰晶矿** ← fixture `reward_spheres_11_sparse.png` (1451,402) r19 → 38px 方裁片(稀疏分离小球干净源,球体居中完整)。

## 离线回归(全量 70 张备战存档帧)

- 检出:33 张正例帧全数命中(含 `reward_spheres_8` 1 金 5 蓝 2 灰、`reward_spheres_15` 14/15 零假阳、`shop_closed_lowhp` 20 颗全检)。
- 假响应:37 张负例帧零误报(非开商店负例最高响应 0.445,距阈值 0.62 余量 ≥0.175)。
- 颜色分类:全量 234 颗检出球模板色与圆心 HSV 分类(`s < 105` 判灰)100% 一致(灰球 S 44~84、蓝球 S 128~223、金球 H 22~28 且 S 128~207)。
