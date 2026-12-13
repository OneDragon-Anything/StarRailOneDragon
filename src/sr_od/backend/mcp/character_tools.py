"""角色静态基础信息查询 MCP 工具：本模块只做工具注册与转发，查询的匹配与装配在收敛层。

收敛层入口是 ``SrBackendContext.lookup_character``（实现住在 ``sr_od/backend/data_lookup.py``）。
数据来源：角色名单是仓库里的 ``assets/game_data/character/characters.json``（经
``CharacterService`` 读取）；行迹、星魂与晋阶材料取自米游社官方 wiki，行迹升级材料取自
BWIKI，查询用到时才取并写本地缓存；副本反查用材料域的 ``MaterialService``。与
``mys_get_characters`` 的分工：本工具查**静态基础信息**（全角色，不随账号变、
不需要登录）；查**账号拥有与练度**（等级/星魂解锁/遗器词条/面板）走 mys 工具。

匹配策略（按优先级，命中即返回）：
1. 纯数字 = 游戏内部角色数字 id（avatar_id，mys equip 同源）→ 精确反查
2. 英文代号精确 / 中文名精确
3. 名称子串模糊（双向包含，中英文都扫）——多命中返回候选不猜
``list_all=true`` 忽略 query 按过滤条件列全量基础信息（不带行迹/星魂详情）。
"""

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field


def register_character_tools(mcp, backend) -> None:  # noqa: ANN001 backend 类型见 app.py 装配处
    """注册角色静态信息查询工具（app.py 装配入口）。"""

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="查询角色基础信息"))
    def character_lookup(
        query: Annotated[str, Field(
            description="查询词,按优先级匹配,对上就返回:①全是数字:只按角色的数字编号找(如1217=藿藿),对不上就是查无,"
                        "不再往下找;②和官方中文名完全相等(如「黄泉」),或和英文代号完全相等(如acheron;英文代号区分大小写);"
                        "③前两步没对上时模糊找:查询词包含某个角色的中文名或英文代号,或者反过来某个名字包含查询词,"
                        "只有一个时直接返回它(它不一定是想查的角色,要拿返回的 cn 核对),有多个时返回候选。"
                        "查询词首尾的空白会被去掉;list_all=true 时忽略本参数")] = "",
        rarity: Annotated[int | None, Field(
            description="只查这个星级的角色,4 星或 5 星。不传:不看星级")] = None,
        path_cn: Annotated[str | None, Field(
            description="只查这个命途的角色,填命途的中文名:毁灭/存护/巡猎/丰饶/虚无/智识/同谐/记忆/欢愉。不传:不看命途")] = None,
        element_cn: Annotated[str | None, Field(
            description="只查这个属性的角色,填属性的中文名:火/冰/风/雷/量子/物理/虚数。不传:不看属性")] = None,
        list_all: Annotated[bool, Field(
            description="开关,默认 false。传 true:不看 query,把同时符合星级、命途、属性筛选条件的角色都列出来,每项只有基础信息,没有行迹、星魂和材料这些详情;三个筛选条件至少要传一个,一个都不传是查无。不传或传 false:按 query 查单个角色")] = False,
        with_ascension: Annotated[bool, Field(
            description="开关,默认 false。传 true:查到一个角色时,返回里多一块 ascension,写的是这个角色晋阶(突破)各段"
                        "要用的材料(信用点也算在内)和各段加起来的合计,以及每种材料能从哪个副本分类、哪些具体关卡刷到、"
                        "副本以外还有什么来源。不传或传 false:不带这一块。list_all=true 时也不带")] = False,
    ) -> dict:
        """观察类(只读,不操作游戏、不改任何设置;数据来自米游社官方 wiki 和 BWIKI,用到才取,取到的数据会存进本机的缓存文件;不需要登录与游戏在线;本机没有缓存的那一次查询需要联网)。按名字查询崩坏:星穹铁道角色的**静态基础信息**——角色本身的定义(命途、属性、星级、秘技类型、数字id、头像路径)、行迹满级效果、星魂全6层效果;传 with_ascension 时,还能查到这个角色的晋阶(突破)材料,以及能刷到这些材料的副本。

        与 ``mys_get_characters`` 分工：本工具查**静态定义**（全部角色,不随账号变,
        不需要登录）；查**账号拥有与练度**（等级/星魂解锁状态/遗器词条/面板）走
        mys 工具。

        Returns:
            status: 只有 success、ambiguous、not_found 三种。

            status 是 success、查到一个角色时:查询词是数字编号、中文名或英文代号,对上的角色只有一个。data 是这个角色的资料。其中:
                avatar_id: 游戏内部的角色编号,和 mys_get_characters 返回的角色 id 是同一种编号。
                id: 角色的英文代号,每个角色只有一个。
                cn: 角色的中文名。名字中间的间隔号,不同角色用的符号不一样(「·」或「•」),精确查询时写的符号要和它一样。
                path_cn: 命途的中文名。
                element_cn: 属性的中文名。
                rarity: 星级。
                technique_type: 秘技的类型,用编号表示:buff 是增益类,buff_area 是领域,buff_attack 是要先攻击敌人触发的增益类,attack 是攻击类。攻击后增益就消失的那一类秘技,编号也是 buff_attack,从这里分不出来。
                icon: 头像图片的文件路径,是从一条龙项目文件夹算起的相对路径,不是网址;使用者的环境里没有一条龙的项目文件时,读不到这张图。
                match: 这个角色是怎么对上查询词的。avatar_id 是查询词为数字编号,并且和它完全相等;name_exact 是查询词和中文名或英文代号完全相等;fuzzy 是没有完全相等的,只是查询词包含了某个角色的中文名或英文代号,或者反过来某个名字包含了查询词,并且这样的角色只有一个。fuzzy 时查到的不一定是要查的角色,要拿 cn 核对:查询词只要包含着某个角色的名字就算对上,名字中间的间隔号写法不一样、或者查询词和名字只有一部分相同,都可能对上另一个角色。
                traces: 行迹列表,取自米游社官方 wiki 的角色词条,顺序照官方词条里行迹的排列。每项有:
                    tag: 这一条行迹的类别,文字照官方词条的写法:普攻、战技、终结技、天赋、秘技、额外能力、属性加成,以及只有部分角色才有的欢愉技、忆灵技、忆灵天赋、星神权能,这些都会出现。有两种情况它不是类别。一是「开拓者·毁灭·男」的官方词条里类别和技能名填的是反的:这里是这一条自己的名字,name 里才是类别。二是官方词条没按类别填:这里照原样返回,是空字符串或别的文字,这时靠 name 或 desc 认这条行迹。
                    name: 这一条行迹的名字。官方词条没给名字时是空字符串,名字为空不代表这条行迹没有内容,这时靠 tag 和 desc 认它。官方词条还没做完时,这里也可能是代替名字的一句说明文字,不是真的行迹名。
                    max_level: 数值表最后一行的等级,本工具把这一行当作满级,文字照官方词条的写法。没有等级的行迹(秘技、额外能力、属性加成这些)这里是「数值1」或「等级1」,不是等级;官方词条没有数值表时是空字符串。
                    max_values: 满级那一行的各项数值,一列一项,先后顺序照数值表的列顺序,表头不随本工具返回;没有数值表的行迹是空列表。desc 里用【低值/高值】标出的数值,通常对应的是比 max_level 更低的等级,所以高值通常比这里的数小,个数也不一定一样多;两处对不上不是数据有错。
                    desc: 效果文字,照官方词条原文,去掉网页标记,可以有多行。空字符串表示官方词条这一条没有写效果文字。
                eidolons: 星魂,取自米游社官方 wiki 的角色词条,按层数从低到高,固定 6 项;官方词条的星魂不满 6 层时,这次查询直接报错,不会返回缺层的列表。每项有:
                    pos: 第几层星魂,从 1 数到 6。
                    name: 这一层星魂的名字。
                    desc: 效果文字,照官方词条原文,可以有多行。
                trace_materials: 升级行迹要用的材料,以及每种材料从哪里来,取自 BWIKI 的角色页面。为 null 表示 BWIKI 上没有这个角色的页面,或者页面里没有行迹升级材料这张表;这时行迹材料不清楚,不是不需要材料。其中:
                    materials: 升级行迹要用到的材料名,顺序照 BWIKI 页面上的表,信用点也算一种材料;只有名字,没有数量。材料因角色而异,随命途和实装的版本变化。
                    dungeon_by_material: 每种材料对应能刷到它的副本分类名列表,分类名和游戏里星际和平指南的分类名一致。只列有副本能刷到的材料;某种材料不在这里,表示数据里没有能刷到它的副本,来源看 extra_sources_by_material。
                    missions_by_material: 每种材料对应能刷到它的具体关卡,只登记了一部分,不是能刷到它的全部关卡;某种材料在 dungeon_by_material 里有分类、这里却没有,是正常的。每项有:
                        category: 关卡所属的副本分类名,和 dungeon_by_material 里是同一套写法。
                        mission: 关卡名,和星际和平指南里的关卡名一致。
                        region: 关卡所在的地图区域名。
                    extra_sources_by_material: 每种材料对应副本以外的来源说明,每条是一句文字。只列有登记的材料。
                ascension: 晋阶(突破)要用的材料,以及每种材料从哪里来,取自米游社官方 wiki 的角色词条。传了 with_ascension 才有这一项。为 null 表示官方词条里没有晋阶这一块,或者晋阶数据里没有任何带材料的段;这时晋阶材料不清楚,不是不需要晋阶。其中:
                    stages: 各段晋阶的材料需求,按等级从低到高。每项有:
                        name: 这一段的名字,等级数字加「级晋阶」,和游戏里晋阶界面的写法一致。
                        materials: 这一段要的材料,材料名对应数量。
                    total: 全部段都晋阶完一共要的材料,材料名对应数量,是 stages 里各段材料的合计。
                    dungeon_by_material: 同 trace_materials 的 dungeon_by_material,材料换成 total 里的这些。
                    missions_by_material: 同 trace_materials 的 missions_by_material,材料换成 total 里的这些。
                    extra_sources_by_material: 同 trace_materials 的 extra_sources_by_material,材料换成 total 里的这些。

            status 是 success、list_all 为 true 时:data 是按星级、命途、属性筛选出来的角色清单,不看 query。其中:
                list: 角色清单,星级高的排前面,星级相同的按英文代号的字母顺序。每一项只有 avatar_id、id、cn、path_cn、element_cn、rarity、technique_type、icon、match,含义和查单个角色时相同,其中 match 固定是 list_all;没有 traces、eidolons、trace_materials、ascension。筛选条件一个角色都没筛到时,这里是空列表。
                count: 清单里的角色个数。

            status 是 ambiguous 时:查询词对上了多个角色,本工具不替使用者选,data 里只有候选名单。其中:
                candidates: 候选角色的中文名,按文字顺序排,和匹配程度无关;里面没有英文代号。从中挑出要查的那个,原样当 query 再查。

            status 是 not_found 时:除了查询词对不上任何角色,下面两种情况也是 not_found。一是 list_all 为 true,但星级、命途、属性一个都没传。二是角色存在,但被星级、命途、属性的筛选条件排除了;这时 message 也只说查无角色,不会提到是被条件排除的。
        """
        return backend.lookup_character(query, rarity, path_cn, element_cn, list_all, with_ascension)
