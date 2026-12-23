---
gameplay_name: 差分宇宙(千面英雄)
app_id: div_uni
last_updated: 2026-12-22
source: WebSearch 攻略 + `application/div_uni/` 代码
bot_coverage: 部分覆盖(饰品提取;常规演算有一套操作单元、没做成应用;周期演算未实现)
involves_screens: [饰品提取, 战斗画面, 差分宇宙, 差分宇宙-模式选择, 差分宇宙-常规演算, 差分宇宙-欢愉假面, 差分宇宙-探索, 差分宇宙-选择祝福, 差分宇宙-选择下一站, 差分宇宙-结算]
---

# 差分宇宙 / 千面英雄(div_uni)

2.3 版本常驻 Roguelike,模拟宇宙的迭代版。通关模拟宇宙第三世界解锁。三模式:**常规演算**(随机方程/祝福/首领)+ **周期演算**(每周首通额外拟合值)+ **位面饰品提取**。核心:方程(公式)+ 祝福 + 奇物构建。

## ⚠️ bot 覆盖范围(重要)

`application/div_uni/` 下都是操作单元(op),没有登记成应用,一条龙的应用列表里没有差分宇宙演算:

- ✅ **饰品提取**:`ChallengeOrnamentExtraction`(`choose_oe_file` 选套装存档 → `choose_oe_support` 选支援 → 挑战),由 `trailblaze_power` 应用调度。详见 [ornamenet_extraction](ornamenet_extraction.md)。
- ✅ **常规演算的一局**(由 agent 照开发 skill 一个一个调操作单元):`DivUniEnter` 进差分宇宙 → `DivUniStartRun` 在常规演算页选星阶、点启动 → `DivUniRunGame` 从欢愉假面页起,选面具、选方程以后一站一站走到结算页。有层操作单元的站:战斗、精英、首领、冒险、事件、财富、商店、休整、空白;奖励、异常、铸造、储蓄间没有,抽到会退出这一局。规范、每一类站怎么做、还没核到的游戏机制,单一入口是开发 skill `skills/sr-od-dev-div-uni/SKILL.md`;设计正本是 `docs/develop/sr_od/application/div_uni/run-game.md`。这里不重复。
- ❌ **周期演算**:没有操作单元。
- ❌ **开局选配队、局内换队伍**:还没有操作单元。

## 玩法机制(攻略)

- **Roguelike**:方程(公式)+ 祝福 + 奇物构建,推进位面击败首领。
- **三模式**:
  - **常规演算**:初始方程/祝福/每位面首领随机。
  - **周期演算**:每周更新(奇物/方程/Boss),每周首通额外拟合值。
  - **位面饰品提取**:刷位面饰品(消耗体力/沉浸器)。
- **拟合值 + 拟合等级**:通关常规/周期演算获拟合值,升拟合等级领奖励。
- **千面英雄奖励**(V3.x+):共 ~3500 星琼(拟合等级 1080 + 稳态数组 1000 + 可能性画廊 1030 + 常规演算 390)。
- V4.0 洞察模式 + 拟合翻倍活动。

## 画面

- **饰品提取** `ornamenet_extraction` screen(见 [ornamenet_extraction](ornamenet_extraction.md))。
- **常规演算**:入口、模式选择、常规演算、欢愉假面、对局探索、选择祝福/奇物/方程、选择下一站、结算这些画面都已建档,画面知识在 [screens](../screens/) 下文件名以「差分宇宙」开头的文档里。

## 备注 / 待查

- **周期演算没覆盖**:要做的时候先看常规演算的一局和层操作单元能不能直接复用。
- **千面英雄版本演进**:V3.x 千面英雄 / V4.0 洞察模式,bot 跟进待评估。
- **饰品提取和演算各用各的操作单元**,都在 `application/div_uni/operations/` 下。
- **拟合等级奖励**:bot 不领,用户手动。

## 参考来源

- [差分宇宙千面英雄攻略工具(官方)](https://sr.mihoyo.com/news/154494)
- [百度百科 差分宇宙](https://baike.baidu.com/item/差分宇宙/67322812)
- [萌娘百科 差分宇宙](https://zh.moegirl.org.cn/差分宇宙)
- [BWiki 差分宇宙](https://wiki.biligame.com/sr/差分宇宙)
