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
            description="查询词,按优先级匹配,对上就返回:①全是数字:按角色数字编号精确找(如1217=藿藿),对不上就是查无;"
                        "②和官方中文名或英文代号完全相等(如「黄泉」、acheron;英文代号区分大小写);"
                        "③没对上时模糊找:查询词和某角色的中文名或英文代号互相包含,"
                        "只有一个时直接返回(不一定想查的角色,拿 cn 核对),有多个时返回候选。"
                        "首尾空白会被去掉;list_all=true 时忽略本参数")] = "",
        rarity: Annotated[int | None, Field(
            description="只查这个星级的角色,4 星或 5 星。不传:不看星级")] = None,
        path_cn: Annotated[str | None, Field(
            description="只查这个命途的角色,填命途的中文名:毁灭/存护/巡猎/丰饶/虚无/智识/同谐/记忆/欢愉。不传:不看命途")] = None,
        element_cn: Annotated[str | None, Field(
            description="只查这个属性的角色,填属性的中文名:火/冰/风/雷/量子/物理/虚数。不传:不看属性")] = None,
        list_all: Annotated[bool, Field(
            description="开关,默认 false。传 true:不看 query,把同时符合星级、命途、属性筛选条件的角色列成清单;"
                        "三个筛选条件至少要传一个,一个都不传是查无。不传或传 false:按 query 查单个角色")] = False,
        with_ascension: Annotated[bool, Field(
            description="开关,默认 false。传 true:返回里多一块 ascension,写晋阶(突破)各段的材料和合计。"
                        "list_all=true 时也不带")] = False,
    ) -> dict:
        """观察类(只读;会联网取米游社官方 wiki 和 BWIKI 的数据并写本机缓存,没缓存的那次要联网;不需要登录与游戏在线)。按名字查询角色的静态定义和行迹、星魂效果;传 with_ascension 另带晋阶材料。查账号练度走 mys 工具。

        Returns:
            status: 结果状态,三种。按查询词查游戏资料的这几个工具,返回都有 status、message、data 三个字段,每次都有,没有内容时是 null,口径都是这一条。success=查到了,结果在 data 里,message 是 null;ambiguous=查询词对上了多个,工具不替你选,候选名字在 data.candidates 里,从中挑出要查的那个,用它的官方全名重查,message 是一句说明;not_found=没有结果可返回,data 是 null,原因写在 message 里,按原因改了再查,原因不一定是名字对不上;查询词是空的,也是 not_found,开了 list_all 时不看查询词,不受这一条影响。

            status 是 success、查到角色时:data 是角色资料。traces、eidolons、ascension 取自米游社官方 wiki 词条,trace_materials 取自 BWIKI。其中:
                avatar_id: 游戏内部编号,和 mys_get_characters 的角色 id 同一种。
                id: 角色的英文代号。
                cn: 角色的中文名。间隔号写法不一(「·」/「•」),重查时要写一样。
                path_cn: 命途的中文名。
                element_cn: 属性的中文名。
                rarity: 星级。
                technique_type: 秘技类型:buff 增益/buff_area 领域/buff_attack 攻击触发/attack 攻击;攻击后增益消失的也编为 buff_attack,分不出来。
                icon: 头像图片路径(项目相对路径,非网址);环境里没有项目文件时读不到。
                match: 查询词怎么对上的:avatar_id 数字编号精确命中,name_exact 名字完全相等,fuzzy 双向包含模糊命中;fuzzy 不一定是想查的角色,拿 cn 核对。
                traces: 行迹列表。每项有:
                    tag: 类别:普攻、战技、终结技、天赋、秘技、额外能力、属性加成,或部分角色才有的欢愉技、忆灵技、忆灵天赋、星神权能;词条没按类别填的照原样返回,靠 name 或 desc 认。「开拓者·毁灭·男」的 tag 和 name 是反的。
                    name: 行迹名。空字符串不代表没有内容;词条没做完时也可能是代替名字的一句说明文字。
                    max_level: 满级的等级,取自数值表最后一行。没有等级的行迹(秘技、额外能力、属性加成)这里是「数值1」或「等级1」;无数值表时是空字符串。
                    max_values: 满级那一行的数值,顺序照数值表的列,表头不随本工具返回;无数值表时是空列表。desc 里【低值/高值】标的是比满级低的等级,对不上不是数据错。
                    desc: 效果文字,可多行;空字符串表示词条没写。
                eidolons: 星魂,固定 6 项;词条不满 6 层时这次查询直接报错。每项有:
                    pos: 第几层,1 到 6。
                    name: 星魂名。
                    desc: 效果文字。
                trace_materials: 升级行迹要用的材料和来源。null 表示 BWIKI 没有这个角色的页面或没有这张表;材料不清楚,不是不需要材料。其中:
                    materials: 材料名列表,只有名字没有数量。
                    dungeon_by_material: 每种材料能刷到的副本分类名(口径同游戏里星际和平指南)。只列有副本的;不在里面表示没有,来源看 extra_sources_by_material。
                    missions_by_material: 每种材料能刷到的具体关卡,只登记了一部分;有分类却没有关卡是正常的。每项有:
                        category: 副本分类名。
                        mission: 关卡名。
                        region: 关卡所在的地图区域名。
                    extra_sources_by_material: 副本以外的来源说明,只列有登记的。
                ascension: 晋阶各段的材料需求和合计。null 表示官方词条没有带材料的晋阶段;材料不清楚,不是不需要材料。其中:
                    stages: 各段材料需求。每项有:
                        name: 段名,等级数字加「级晋阶」,同游戏晋阶界面的写法。
                        materials: 这段要的材料,材料名对应数量。
                    total: 全部段合计,材料名对应数量。
                    dungeon_by_material: 同 trace_materials 里的,键是 total 里的材料。
                    missions_by_material: 同 trace_materials 里的,键是 total 里的材料。
                    extra_sources_by_material: 同 trace_materials 里的,键是 total 里的材料。

            status 是 success、list_all 为 true 时:data 是按筛选条件出来的角色清单,不看 query。其中:
                list: 每项只有 avatar_id、id、cn、path_cn、element_cn、rarity、technique_type、icon、match,含义同上,match 固定 list_all;没有 traces、eidolons、trace_materials、ascension。没筛到或筛选条件写错时是空列表,status 仍是 success。
                count: 清单里的角色个数。

            status 是 ambiguous 时:查询词对上了多个角色。其中:
                candidates: 候选角色的中文名;顺序不分匹配程度,没有英文代号。

            status 是 not_found 时:传了筛选条件且角色被它排除时,message 只说查无,不提是被排除的。
        """
        return backend.lookup_character(query, rarity, path_cn, element_cn, list_all, with_ascension)
