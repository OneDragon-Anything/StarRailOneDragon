# 新角色数据录入

版本新增可操作角色(限定 / 常驻 / 赠送 / 开拓者新形态)时,把角色数据录进项目。目标:新角色能出现在 GUI 配置下拉里、能被 OCR 读名与头像特征识别、能被配队与战斗逻辑使用。

**没做完下面 6 步不算完成。**

> 本适配项的完整方法(字段录入规则、秘技分类判据、头像模板算法边界、验证细节)承载在 `sr-od-dev-character-data` skill(若已挂载),本文只留步骤骨架与判据。本机没有对应 skill 时,按以下口径取材:参考当前模板库,到游戏内截图,或到米游社尝试获取相关信息。

## checklist(必做)

1. ☐ 拉官方数据——按 sr-od-official-api 的 `references/米游社/wiki-角色.md` 查该角色:中文名、英文名、avatarId(游戏内数字 ID)、命途、属性、稀有度、秘技描述、官方词条编号(接口里叫 `content_id`)。英文名米游社查不到(国内站只有中文名):按 `sr-od-dev-character-data` 第 1 步的表格,用它的 `scripts/fetch_hoyowiki_en_names.py` 拉国际服 HoYoWiki 的官方英文名;国际版词条还没同步时怎么定名,见该 skill 附录 A。判据:字段齐全才往下走;空壳词条(有页面但字段缺失)与未实装角色(官方建了前瞻占位页;判读细节见该文档 §3)一律不录入,等正式实装再跟【必做】
2. ☐ 录入 `assets/game_data/character/characters.json`——在数组末尾追加一名角色(一个对象,九个字段 id/cn/path/combat_type/level/technique_type/buff_lasting_seconds/avatar_id/wiki_content_id;其中 path、combat_type、technique_type 写常量名,不写编号);录入前 grep 确认 id 未被占用;字段规则见 `sr-od-dev-character-data`。判据:用项目的角色 service(`CharacterService`,在项目根目录 `uv run python -c` 里导入)读入后 `get_by_id('<新id>')` 能查到,旧角色不受影响,文件仍是合法的 JSON。导入写法(项目根目录跑):`uv run python -c "from sr_od.services.character.character_service import CharacterService; s = CharacterService(); print(len(s.characters), s.get_by_id('<新id>'))"`(打印总条数,并按 id 查新角色那条)【必做】
3. ☐ 新增头像模板 `assets/template/character_avatar/<id>/raw.webp`——目录名 = 角色的 id,无损 webp;头像素材获取与导出方法见本机 skill。判据:文件入库,非 webp 先无损转 webp【必做】
4. ☐ 验证——判据:`CharacterService().characters` 的条数比录入前多 1,新增条目的字段与录入意图一致;账号有该角色时实机识别认得出(OCR 读名 + 头像兜底),账号没有则 commit 注明「头像模板待实机验证」;重启 MCP server 后 `character_lookup` 传新角色的中文名(要联网),`status` 是 `success`、`traces` 不为空,说明 `wiki_content_id` 登记对了。这条查不过时的去向:
   - 报错点名 `characters.json` 里的 `wiki_content_id`:编号抄错了,改正名单后重启服务再查(名单在服务进程里只读一次,不重启查出来还是旧编号)。
   - 报错以「取不到 BWIKI 的数据」或「BWIKI 的页面对不上」开头:官方那一半已经过了,编号也算登记对了,行迹材料等 BWIKI 恢复再查(取数先官方后 BWIKI)。
   - 报错写「…还没做完」:官方词条是前瞻或空壳,按收录判据这个角色不该录,回头核对。
   - `trace_materials` 是空的:BWIKI 上还没有这个角色的页面,或页面标题和名单中文名不一样。不挡录入,登记待补;标题不一样的(开拓者出新命途时常有)到 `src/sr_od/services/character/character_service.py` 的 `BWIKI_TITLE_OVERRIDES` 加一条。【必做】
5. ☐ 提交——git add 逐文件点名(characters.json + 头像文件),commit message 写清新增了哪些角色【必做】
6. ☐ 回头核对——判据:名单条数比录入前多 1,新角色按 id 查得到(`get_by_id('<新id>')`);头像文件在它该在的位置(`assets/template/character_avatar/<id>/raw.webp`);第 4 步的几层验证(实机识别或 commit 注明、重启后 MCP `character_lookup` 查询)都过了;该提交的都提交了【必做】
