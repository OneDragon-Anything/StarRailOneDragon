# 遗器套装数据体系设计总览

## 1. 分层

- **数据文件(公开仓,唯一权威载体)**:`assets/game_data/relic/relic_sets.json`——名称域(中文名/件名/效果/描述/获取途径)+ 套装英文 id,由遗器 service(`src/sr_od/services/relic/relic_service.py` 的 `RelicService`)读取。新增条目人工审阅后手工维护。
- **对账报告(公开 skill 脚本)**:`scripts/build_relic_authority_table.py` 直接对账数据文件与双 wiki 缓存,stdout 报告(零落盘);数据文件是数据本体,脚本是 wiki 管道与数据文件之间的对账连接件。
- **编号映射(本机私有)**:图标编号↔名称映射、图标导出与转档;公开仓只知「有这个映射」,不知内容。

## 2. 挂接架构(id 中枢)

```
国内 wiki(channel 30)          国际服 wiki(menu 108)
  content_id ──┐                  entry_page_id / en 名 ──┐
               │                                          │
               └────────► 名称域(数据文件里的中文名)◄──────────────┘
                              │
                              ▼
                    套装英文 id(归一化)
                              ▲
                              │
编号映射(本机私有)────────────┘
```

两源各自经名称域挂到 id,互不直连;新增数据源(如未来实机接口)同理挂 id。

## 3. 模板规范库

`assets/template/relic_icon/<套装id>_<部位英文>/raw.webp`;模板视图在遗器 service 里(`src/sr_od/services/relic/`:视图在 `relic_service.py`,构建代码在 `relic_templates.py`;目录名校验违例 raise、挂在 `SrContext` 上缓存,和光锥 service 同构)。与光锥的差异:套装多件,template_id = id + 部位段;部位英文是 6 常量映射(`RELIC_POS_EN`,在 `relic_def.py`),不逐件存字段。

## 4. 约束

- 空 id 套装的 id 留空串(国际服的英文名、词条页编号都不写进数据文件)、不入模板库;名单测试白名单锁定。
- 效果文本冻结语义与光锥同:固化后数据文件为唯一权威,wiki 只喂新增,漂移只报告。
- 数字编号不出公开仓;commit message 避免私有相关字眼。

## 5. 状态

validated。`SKILL.md` 由没有会话历史的子 agent 只凭文档离线演练过「新版本新增套装」的录入，做通。
