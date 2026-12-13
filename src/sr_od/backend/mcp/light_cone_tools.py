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
                        "②前一步没对上时模糊找:查询词包含某把光锥的名字,或者某把光锥的名字包含查询词(如「于夜色」),"
                        "只有一个就直接返回它(它不一定是想查的那把,要拿返回的 name 核对),有多个返回候选。"
                        "查询词首尾的空白会被去掉;list_all=true 时忽略本参数")] = "",
        rarity: Annotated[int | None, Field(
            description="只查这个星级的光锥,3 星、4 星或 5 星。不传:不看星级")] = None,
        path_id: Annotated[str | None, Field(
            description="只查这个命途的光锥,填命途的英文代号:destruction/preservation/hunt/abundance/nihility/erudition/harmony/remembrance/elation。不传:不看命途")] = None,
        list_all: Annotated[bool, Field(
            description="开关,默认 false。传 true:不看 query,把同时符合星级、命途筛选条件的光锥都列出来;两个筛选条件至少要传一个,一个都不传是查无。不传或传 false:按 query 查一把光锥")] = False,
        with_ascension: Annotated[bool, Field(
            description="开关,默认 false。传 true:查到一把光锥时,返回里多一块 ascension,写的是这把光锥从 1 级升到满级"
                        "各段的材料需求(突破材料、升级经验和信用点都在内)和各段加起来的合计,以及每种材料能从哪个副本分类、"
                        "哪些具体关卡刷到、副本以外还有什么来源。不传或传 false:不带这一块。list_all=true 时也不带")] = False,
    ) -> dict:
        """观察类(只读,不操作游戏、不改任何设置;光锥名单是仓库里的文件,按名字查光锥、看特效文字不用联网;传 with_ascension 且查到一把光锥时,要从 BWIKI 取这把光锥的晋阶材料表,取到的页面会存进本机的缓存文件,本机没有缓存的那一次查询需要联网,联网失败时这次调用会直接报错;不需要登录与游戏在线)。按名字查询崩坏:星穹铁道光锥的静态定义——星级、命途、获取途径、特效文字、图标路径;传 with_ascension 时,还能查到这把光锥晋阶要用的材料,以及能刷到这些材料的副本。

        与 ``relic_lookup`` 分工：本工具查**光锥**（武器卡牌）；查**遗器套装**走
        ``relic_lookup``；查**账号实际穿戴**走 ``mys_get_characters`` 的 equip 摘要。

        Returns:
            status: 只有 success、ambiguous、not_found 三种。

            status 是 success、list_all 为 false 时:查询词按官方中文名对上了唯一一把光锥;英文代号查不到。data 是这把光锥的资料。其中:
                name: 光锥的官方全名,名单里不收玩家起的简称。名字里的间隔号、引号、感叹号这些符号照官方写法,再拿它当 query 查时要原样照抄,符号写得不一样就对不上。
                rarity: 星级。
                path_id: 命途的英文代号,和参数 path_id 的取值是同一套写法。
                path_cn: 命途的中文名。
                obtain: 获取途径,照官方 wiki 词条里「实装版本」这一栏的原文,说的是这把光锥实装时的来源。空字符串表示官方 wiki 词条里没有写这一栏,这时获取途径不清楚,不是拿不到。
                skill: 光锥特效的全文,照官方 wiki 词条的原文,去掉了网页标记。开头是特效的名字,空一格后面是效果文字。效果文字里用【】括起来、用斜线隔开的几个数,从左到右依次是叠影 1 到 5 级各自的数值,同一段文字里可以有好几组;【】里面是文字而不是数时,那不是叠影数值。
                icon: 光锥图标的文件路径,是从一条龙项目文件夹算起的相对路径,不是网址;使用者的环境里没有一条龙的项目文件时,读不到这张图。路径是按固定规则拼出来的,本工具不检查这张图在不在。为 null 表示这把光锥的英文代号还没有登记。
                match: 这把光锥是怎么对上查询词的。name_exact 是查询词和官方全名完全相等。fuzzy 是没有完全相等的,只是查询词包含了某把光锥的名字,或者某把光锥的名字包含了查询词,并且这样的光锥只有一把;传了星级、命途筛选条件时,只在符合条件的光锥里找。fuzzy 时查到的不一定是要查的那把,要拿 name 核对。
                ascension: 这把光锥从 1 级升到满级一共要用的材料(分段列出),以及每种材料从哪里来,取自 BWIKI 的光锥页面。传了 with_ascension 才有这一项。为 null 表示 BWIKI 上没有这把光锥的页面,或者页面里没有晋阶材料表;这时晋阶材料不清楚,不是不需要材料。其中:
                    stages: 各段的材料需求。段名只有一个等级数字的是突破段,材料是晋阶(突破)要用的材料和信用点;段名是两个等级数字、中间用「～」连起来的是经验段,材料是升级经验和信用点,升级经验统一按稀薄以太这种材料计,游戏里的界面会按手上有的经验材料折算显示,数字可能和这里不一样。每项有:
                        name: 这一段的名字。
                        materials: 这一段要的材料,材料名对应数量。
                    total: 把 stages 里各段材料加起来的合计,材料名对应数量;经验段的稀薄以太和各段的信用点也算在里面,不只是突破用的材料。
                    dungeon_by_material: 每种材料对应能刷到它的副本分类名列表,分类名和游戏里星际和平指南的分类名一致。只列有副本能刷到的材料;某种材料不在这里,表示数据里没有能刷到它的副本,来源看 extra_sources_by_material。
                    missions_by_material: 每种材料对应能刷到它的具体关卡,只登记了一部分,不是能刷到它的全部关卡;某种材料在 dungeon_by_material 里有分类、这里却没有,是正常的。每项有:
                        category: 关卡所属的副本分类名,和 dungeon_by_material 里是同一套写法。
                        mission: 关卡名,和星际和平指南里的关卡名一致。
                        region: 关卡所在的地图区域名。
                    extra_sources_by_material: 每种材料对应副本以外的来源说明,每条是一句文字。只列有登记的材料。

            status 是 success、list_all 为 true 时:data 是按星级、命途筛选出来的光锥清单,不看 query。其中:
                list: 光锥清单,顺序照仓库里光锥名单文件的排列,本工具不另外排序。每一项有 name、rarity、path_id、path_cn、obtain、skill、icon、match,含义和查单把光锥时相同,其中 match 固定是 list_all;没有 ascension,传了 with_ascension 也不带。没有光锥同时满足筛选条件时,这里是空列表,这时 status 仍然是 success;筛选条件的取值写错了,也是空列表。
                count: 清单里的光锥个数。

            status 是 ambiguous 时:查询词对上了多把光锥,本工具不替使用者选,data 里只有候选名单。其中:
                candidates: 候选光锥的官方全名,按文字顺序排,和匹配程度无关。传了星级、命途筛选条件时,只列符合条件的光锥。从中挑出要查的那把,原样当 query 再查。

            status 是 not_found 时:除了查询词对不上任何光锥,下面两种情况也是 not_found。一是 list_all 为 true,但星级、命途一个都没传。二是光锥存在,名字也对上了,但被星级、命途的筛选条件排除了;这时 message 也只说查无光锥,不会提到是被条件排除的。
        """
        return backend.lookup_light_cone(query, rarity, path_id, list_all, with_ascension)
