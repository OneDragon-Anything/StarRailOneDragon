---
gameplay_name: 历战余响(周本)
app_id: echo_of_war
last_updated: 2026-12-19
source: WebSearch 攻略 + `application/echo_of_war/` 代码 + `guide` / `challenge_mission` screen_info + check_power fixture + 2026-07-30 实拍(选关/战败)
involves_screens: [星际和平指南, 星际和平指南-提前解锁提示, 挑战副本, 战斗画面, 大世界-战斗失败]
---

# 历战余响(echo_of_war)

周常副本(周本),角色行迹高级材料的核心来源。每周 3 次(周一刷新),每次消耗 30 开拓力;3 次后可免体力进入(刷成就 / 支援)。是 [开拓力玩法](trailblaze_power.md) 的子玩法(周限)。

## 玩法机制(攻略)

- **周本**:每周挑战 **3 次**(周一刷新),每次 **30 开拓力**。
- **解锁**:开拓等级 26 + 雅利洛-VI 主线。
- **难度**:最高 VI(随均衡等级解锁,均衡 6 全解锁);随均衡等级掉落提升。
- **3 次后**:可免体力进入(刷成就 / 组队支援,无奖励)。
- **奖励**:行迹高级材料(核心)+ 遗器 + 光锥 + 流光余晖。
- **培养目标**:在「星际和平指南 → 生存索引」把角色设为培养目标后,本玩法的页签会把
  目标需要的首领排到第一行、行尾的小圆图标换成目标头像;看过的三种目标——缺材料的、
  已养满的、未拥有的——都是这样,取消目标后排法退回原样。
- **提前解锁提示**:剧情还没推到的周本(账号上提前解锁)点指南里的「进入」会先弹提示框
  「提前解锁并挑战历战余响可能会影响剧情体验,是否继续?」,**每次点都弹**(点过「确认」不会被记住);
  弹窗上「对当前历战余响不再弹出此提示」勾选框是账号上的个人设置,程序不碰。
- 建议:留到周日打最高难度(性价比高)。
- 入口:指南 → 生存索引 → 历战余响传送。

## bot 流程(`application/echo_of_war`)

`EchoOfWarApp` 五节点链(`check_task` → `check_power` → `read_target` → `challenge_target` →
`_use_power`;调度与记账细则见设计正本 [README](../../develop/sr_od/application/echo_of_war/README.md)):
- **`check_task`**(起始节点,**纯配置逻辑,不读截图**):应用级开关「优先养成目标」
  (`echo_of_war_config.prefer_cultivation_target`,缺省开)开着且周限次数用完 → 以
  「本周次数用完」结束,不开指南;开关关着时读 `echo_of_war_config.next_plan_item`
  + `echo_of_war_run_record.left_times` → `STATUS_WITH_PLAN`(有计划 + 周限次数>0)/
  `STATUS_NO_PLAN`(无计划 或 周限用完);开关开着时无论计划列表有没有没打满的行都往下走
  (目标首领不打计划列表也能打)。首行还会调 `ctx.power_config.check_plan_run_times(当天刷新日)`
  按规则清零开拓力计划的已运行次数:全部计划跑满、且「循环执行」开着或到了新的游戏刷新日才清,
  开关关着且当天清过就不动(规则详见开拓力玩法 doc 的「应用级开关」)。
- **`check_power`**(委托 `GuideCheckPower`):打开指南 → 选生存索引 tab → 解析顶栏读开拓力和沉浸器
  (`power_resource_reader.read_resource_bar`;顶栏有三格、两格两种排布,两格排布不显示沉浸器、按 0),
  回填 `self.power`。
- **`read_target`**(委托 `GuideReadEchoOfWarTarget`,零消耗):开关开着时走到历战余响页签页顶,
  读游戏里有没有设培养目标。设了 → 先打页签第一行的周本,本周账上剩的奖励次数都给它;
  没设、页签没读出来、或开关关着 → 照计划列表打。
- **`challenge_target`**(委托 `ChallengeEchoOfWar`,`enter_by_first_row=True`):点页签第一行的
  「进入」进面板 → 点挑战 → 配队 / 选支援 → 战斗 → 再来一次 / 退出。`on_battle_success` 回调更新
  `run_record.left_times` + 扣体力;首行名字对得上指南数据时再记回那个计划项的
  `plan.run_times`(加到计划次数为止),配队 / 支援也取那一项;对不上时用游戏当前配队、
  不带支援、只扣账。进不了面板或打到一半失败只记一行日志,照样进计划阶段。
- **`_use_power`**(节点「挑战计划」,委托 `ChallengeEchoOfWar`):`GuideTransport` 传送去历战 boss 点 →
  点挑战 → 配队 / 选支援 → 战斗 → 再来一次 / 退出;`on_battle_success` 回调更新
  `plan.run_times` + `run_record.left_times` + 扣体力。
- `plan.mission_id`(`echo_of_war_config.plan_list`,指定哪个历战 boss);`plan_times` 计划次数。

## 与开拓力玩法关系

历战余响是 [trailblaze_power](trailblaze_power.md) 的**周限子玩法**(与花萼 / 饰品 / 模拟宇宙并列):
- 花萼 / 饰品:无周限,按体力。
- **历战余响:周限 3 次 + 体力**(双重限制)。
- 模拟宇宙:独立 Roguelike。

## 画面

无独立 `echo_of_war` screen_info —— 复用共享画面:
- **指南-生存索引**(`guide_survival_index`):`check_power` 在此读开拓力 / 沉浸器(解析整条顶栏,
  画面说明见 [../screens/星际和平指南.md](../screens/星际和平指南.md))。开关「优先养成目标」
  开着时,`read_target` / `challenge_target` 也在本页工作,用三个区域(画面说明见
  [../screens/指南-生存索引.md](../screens/指南-生存索引.md) §2.5):
  `文本-本周可领取奖励次数`(横幅,只在页顶看得到,是「右栏在页顶」的凭据)、
  `首领首行-名字区`(读第一行首领名字,设了培养目标时第一行就是目标需要的周本)、
  `首领首行-进入`(点它进第一行那个周本的面板)。
- **挑战副本**(`challenge_mission`,共享):挑战按钮 / 开拓力弹框 / 开始挑战按钮 / 阵亡弹框 /
  提示弹框(均已建模,见 `challenge_mission.yml`)。
- **战斗 / 领奖励**:通用 `battle`(挑战成功结算) + 通用奖励画面。
- **战斗失败结算**:⚠️ 归属 **「大世界-战斗失败」** screen(非「战斗画面」,2026-07-30 实测)。
  `is_battle_fail` 查该 screen 的「标题-战斗失败」area(已修,见 [battle.md](../screens/battle.md))。
  fixture:`screens/历战余响/选关-铁骸的锈冢.webp`(选关) + `screens/大世界-战斗失败/战斗失败-历战余响.webp`(战败)。
- **指南传送**:生存索引 → 历战余响点(`GuideTransport`,`等待加载-历战余响` area)。
- **提前解锁提示框**:提前解锁的周本点「进入」后先弹的确认弹窗,两条进面板路(页签首行「进入」/按关卡传送)
  都会经过;画面说明见 [../screens/星际和平指南-提前解锁提示.md](../screens/星际和平指南-提前解锁提示.md)。

## 备注 / 待查

- **`check_task` 是纯配置逻辑**:不读截图,节点测试用 mock config 覆盖三分支
  (有计划 / 无计划 / 周限用完);`check_power` 的读数用例在 `sr-od-test/.../interastral_peace_guide/test_guide_check_power.py`
  (真图走识别,见 `sr-od-test/.../echo_of_war/test_echo_of_war_app.py` 文件头的说明)。
- **已实拍(2026-07-30)**:历战余响选关(铁骸的锈冢 难度VI,`screens/历战余响/`)+ 战败结算(「大世界-战斗失败」screen,`screens/大世界-战斗失败/战斗失败-历战余响.webp`)。战败 screen 归属已确认 —— 与拟造花萼/凝滞虚影/侵蚀隧洞**一致**(副本战败统一进「大世界-战斗失败」)。
- **待补实拍**:历战 boss 战斗过程态 / 挑战成功结算 / 奖励领取(需正常打赢一场)。
- **周限判断**:`check_task` 读 `run_record.left_times`(本周剩余次数),bot 按周限跑。
- **体力检查**:`GuideCheckPower`(指南生存索引层 OCR 开拓力,不足则后续 `_use_power` 跳过)。
- **难度选择**:`ChallengeEchoOfWar` **未实现难度选择**(无任何难度侧栏交互,同饰品提取家族缺口)——打的是面板记住的上次难度。当前记住档可胜利(2026-09-01 周本三连胜实证);若游戏侧被手动调到打不过的难度,bot 会连败(参照饰品提取难度Ⅴ 2026-09-01/02 事故)。
- **3 次后免体力**:bot 是否覆盖(刷成就 / 支援),待确认 —— 通常 bot 只跑奖励次数(3 次)。

## 参考来源

- [百度百科 历战余响](https://baike.baidu.com/item/%E5%8E%86%E6%88%98%E4%BD%99%E5%93%8D/63857979)
- [TapTap 全角色行迹材料攻略](https://www.taptap.cn/moment/797240343924837460)
- [B站 历战余响各级掉落统计](https://www.bilibili.com/read/cv24534160)
- [灰机Wiki 均衡等级收益速查](https://starrail.huijiwiki.com/wiki/%E5%9D%87%E8%A1%A1%E7%AD%89%E7%BA%A7/%E6%94%B6%E7%9B%8A%E9%80%9F%E6%9F%A5%E8%A1%A8)
