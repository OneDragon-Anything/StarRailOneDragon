"""光锥查询 MCP 工具：本模块只做工具注册与转发，查询的匹配与装配在收敛层。

收敛层入口是 ``SrBackendContext.lookup_light_cone``（实现住在
``sr_od/backend/data_lookup.py``）。数据来源：光锥名单是仓库里的
``assets/game_data/light_cone/light_cones.json``（经 ``LightConeService`` 读取）；
晋阶分段表取自 BWIKI，``with_ascension=true`` 且命中一把时用到才取并写本地缓存；
材料→副本反查用材料域的 ``MaterialService``。

匹配策略（按优先级，命中即返回）：
1. 名称精确命中（按中文名建索引）
2. 名称子串模糊（双向包含，如「于夜色」→「于夜色中」）——多命中返回
   候选列表不猜（社区简称不入数据表）
过滤参数（与 query 组合使用）：rarity / path_id 缩小模糊结果域；
``list_all=true`` 忽略 query 直接按过滤条件列全量（agent 圈选场景）。
"""

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field


def register_light_cone_tools(mcp, backend) -> None:  # noqa: ANN001 backend 类型见 app.py 装配处
    """注册光锥查询工具（app.py 装配入口）。"""

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="查询光锥"))
    def cone_lookup(
        query: Annotated[str, Field(
            description="查询词,按优先级匹配,对上就返回:①和官方全名完全相等(如「于夜色中」);"
                        "②没对上时模糊找:查询词和某把光锥的名字互相包含(如「于夜色」),"
                        "只有一个时直接返回(不一定想查的那把,拿 name 核对),有多个时返回候选。"
                        "首尾空白会被去掉;list_all=true 时忽略本参数")] = "",
        rarity: Annotated[int | None, Field(
            description="只查这个星级的光锥,3 星、4 星或 5 星。不传:不看星级")] = None,
        path_id: Annotated[str | None, Field(
            description="只查这个命途的光锥,填命途的英文代号:destruction/preservation/hunt/abundance/nihility/erudition/harmony/remembrance/elation。不传:不看命途")] = None,
        list_all: Annotated[bool, Field(
            description="开关,默认 false。传 true:不看 query,把同时符合星级、命途筛选条件的光锥列成清单;"
                        "两个筛选条件至少要传一个,一个都不传是查无。不传或传 false:按 query 查一把光锥")] = False,
        with_ascension: Annotated[bool, Field(
            description="开关,默认 false。传 true:返回里多一块 ascension,写从 1 级升到满级各段的材料和合计。"
                        "list_all=true 时也不带")] = False,
    ) -> dict:
        """观察类(只读;查名字和特效用本地文件,不用联网;传 with_ascension 另带晋阶材料——命中一把时联网取 BWIKI 材料表并写本机缓存,联网失败这次调用直接报错;不需要登录与游戏在线)。按名字查询光锥的静态定义。查遗器套装走 relic_lookup;查账号穿戴走 mys_get_characters 的 equip 摘要。

        Returns:
            status: 结果状态,三种取值的含义见 character_lookup 的说明。

            status 是 success、list_all 为 false 时:查询词按官方中文名对上唯一一把光锥;英文代号查不到。data 是这把光锥的资料;name、skill、obtain 照官方 wiki 词条原文。其中:
                name: 光锥的官方全名,名单里不收玩家起的简称。间隔号、引号、感叹号照官方写法,重查时要原样照抄。
                rarity: 星级。
                path_id: 命途的英文代号,取值同参数 path_id。
                path_cn: 命途的中文名。
                obtain: 获取途径,即官方 wiki 的「实装版本」一栏。空字符串表示词条没写,不是拿不到。
                skill: 特效全文。开头是特效名,空一格后是效果文字;【】括起、斜线隔开的数从左到右是叠影 1 到 5 级的数值;【】里是文字时不是叠影数值。
                icon: 图标路径(项目相对路径,非网址);本工具不检查这张图在不在,环境里没有项目文件时读不到。null 表示这把光锥的英文代号未登记。
                match: 查询词怎么对上的:name_exact 官方全名完全相等,fuzzy 双向包含模糊命中;fuzzy 不一定是想查的那把,拿 name 核对。
                ascension: 从 1 级升到满级的材料,取自 BWIKI 的光锥页面。null 表示 BWIKI 没有这把光锥的页面或没有材料表;材料不清楚,不是不需要材料。其中:
                    stages: 各段材料需求。段名一个数字是突破段(突破材料、信用点),两个数字用「～」连是经验段(升级经验、信用点;经验按稀薄以太计);游戏界面折算显示的数字可能和这里不一样。每项有:
                        name: 这一段的名字。
                        materials: 这段要的材料,材料名对应数量。
                    total: stages 各段合计;经验段的稀薄以太和信用点也在里面,不只是突破材料。
                    dungeon_by_material: 每种材料能刷到的副本分类名(口径同游戏里星际和平指南)。只列有副本的;不在里面表示没有,来源看 extra_sources_by_material。
                    missions_by_material: 每种材料能刷到的具体关卡,只登记了一部分;有分类却没有关卡是正常的。每项有:
                        category: 副本分类名。
                        mission: 关卡名。
                        region: 关卡所在的地图区域名。
                    extra_sources_by_material: 副本以外的来源说明,只列有登记的。

            status 是 success、list_all 为 true 时:data 是按星级、命途筛出来的光锥清单,不看 query。其中:
                list: 每项有 name、rarity、path_id、path_cn、obtain、skill、icon、match,含义同上,match 固定 list_all;没有 ascension。没筛到或筛选条件写错时是空列表,status 仍是 success。
                count: 清单里的光锥个数。

            status 是 ambiguous 时:查询词对上了多把光锥。其中:
                candidates: 候选光锥的官方全名;顺序不分匹配程度,带筛选条件时只列符合条件的光锥。

            status 是 not_found 时:传了筛选条件且光锥被它排除时,message 只说查无,不提是被排除的。
        """
        return backend.lookup_light_cone(query, rarity, path_id, list_all, with_ascension)
