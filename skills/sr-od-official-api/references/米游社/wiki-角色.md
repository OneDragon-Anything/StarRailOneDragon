# 米游社 wiki·角色数据接口

> 角色维度的官方中文数据:游戏内数字 avatarId、中文名、命途/属性/星级、技能描述、养成材料、阵营/实装日期。国际服(官方英文名)见 `../国际服wiki/wiki-角色.md`,两平台连表见 `../平台互连.md`。

## 1. 列表(channel_id=18 = 角色频道)

```
GET https://act-api-takumi-static.mihoyo.com/common/blackboard/sr_wiki/v1/home/content/list
    ?app_sn=sr_wiki&channel_id=18&lang=zh-cn
```

返回 `data.list`(频道数组)→ `.list`(条目)。每条:`content_id`、`title`(中文名)、`ext`(JSON 字符串,内含 `c_18.filter.text` = `["星级/五星","命途/记忆","属性/风"]` 筛选标签)。其他频道:19 光锥、20 养成材料、23 敌对物种、209 货币战争图鉴(父频道,员工词条在子频道 241「员工4.7」;210 到 214 旧频道号已不存在,照旧号拉会报「内容不存在」,见 `货币战争.md` §2)。

## 2. 详情

```
GET https://act-api-takumi-static.mihoyo.com/common/blackboard/sr_wiki/v1/content/info
    ?app_sn=sr_wiki&content_id=<content_id>
```

关键字段位置:
- `data.content.id` → 词条编号(即请求参数里的 `content_id`),拿来核对取到的是不是请求的那一条
- `data.content.rpg_new_tmp_content.base.userInfo` → **`avatarId`(游戏内数字 ID)**、`name`、`baseType`(命途类名,大小写混杂)、`elementId`(已小写)、`rarity`
- `rpg_new_tmp_content.modules` → 行迹在「角色行迹」模块(模块名可能带「前瞻」后缀)。从模块到点的路径:模块的键是 `id`、`name`、`switch`、`components`;`components[]` 里只有一个组件,组件的键是 `componentId`、`layout`、`data`、`style`,`componentId` 恒为 `trace_graph`;组件的 `data` 是字符串,内容是一段 JSON 文本,先解码,解码后才有 `points[]`。`points[]` 每个点有 `name`、`tag`、`subList[]`(另有 `icon`、`tableData`),点本身没有描述字段;`tag=='秘技'` 的点就是秘技,描述在它的 `subList[]` 里,每项有 `subDesc`(HTML 写的描述)、`subTag`(字符串列表,削韧/强化/妨害等战斗标签,每项一个)、`subTitle`;每个角色多技能,按 tag 找,别按位置——tag 可能带首尾空格(实测有 `' 秘技'`、`'终结技 '` 这样的写法),比较之前先去掉首尾空格,不去会漏
- 星魂在 modules 里「角色星魂」模块的 `character_rich` 组件,`data` 是 JSON 字符串,里面 `richText` 是 HTML 表格
- 晋阶在 modules 里「角色晋阶」模块的 `role_ascension` 组件(晋阶数值表与养成材料),`data` 是 JSON 字符串,`list[]` 每项的 `tabName` 与 `materials[]`

## 3. 已知坑

- `lang` 参数无效,恒中文
- 少数旧词条是空壳(有页面无 avatarId,实测:椒丘);`avatarId=="0"` 多数是占位词条(未实装,如真珠),也有内容齐全、只是编号填了 0 的(实测:白露)
- **前瞻未上线过滤**:行迹模块名带「前瞻」(如「角色行迹前瞻【请以正式版本为准】」)= 未实装;只查**模块名**,正文提及「前瞻」不算(攻略区常提及,整页文本搜索会误杀已上线角色)
- `baseType` 大小写混杂(Preservation/TheHunt/remembrance…),消费前统一 lower;TheHunt→hunt
- 实装日期/阵营在 `character_info` 组件的 textMap 里(键名「实装日期」「阵营」)
- 开拓者男女各一个词条、标题相同,标题里的间隔号有 `•` 和 `·` 两种
- 空壳词条的 `rpg_new_tmp_content` 是空的
