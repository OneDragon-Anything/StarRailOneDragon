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
            description="查询词,按优先级匹配:①官方全名精确(如「于夜色中」);"
                        "②名称子串模糊(如「于夜色」,多命中返回候选);list_all=true 时忽略本参数")] = "",
        rarity: Annotated[int | None, Field(
            description="星级过滤:3/4/5;None 不过滤")] = None,
        path_id: Annotated[str | None, Field(
            description="命途id过滤:destruction/preservation/hunt/abundance/nihility/erudition/harmony/remembrance/elation;None 不过滤")] = None,
        list_all: Annotated[bool, Field(
            description="true=忽略 query,按 rarity/path_id 过滤返回全量列表(需提供其一);默认 false 按名称查询")] = False,
        with_ascension: Annotated[bool, Field(
            description="true=单命中结果附带 ascension 晋阶材料块:分段需求 stages(「Y级」=突破段,"
                        "「X～Y级」=经验段以稀薄以太计)+满晋阶总量 total+材料→刷取副本反查 "
                        "dungeon_by_material(键=指南分类名)+实例级 missions_by_material(具体关卡,"
                        "与指南关卡同名对齐)+副本外途径 extra_sources_by_material;list_all 模式不带;"
                        "默认 false")] = False,
    ) -> dict:
        """观察类(只读;数据来自仓库里的光锥名单和 BWIKI,用到时才取;不需要登录与游戏在线;本地没有缓存时第一次查询需要联网)。按名字查询崩坏:星穹铁道光锥的静态定义（星级/命途/获取途径/图标路径/特效文本）;可选打通「光锥→晋阶材料→所属副本」链路。

        与 ``relic_lookup`` 分工：本工具查**光锥**（武器卡牌）；查**遗器套装**走
        ``relic_lookup``；查**账号实际穿戴**走 ``mys_get_characters`` 的 equip 摘要。
        skill 字段为特效全文（含叠影 S1-S5 梯度数值,【】括号序列自左至右）。

        Returns:
            统一信封 ``{"status","message","data"}``：
            - ``success``：``data`` 含 name/rarity/path_cn(命途中文)/
              obtain(获取途径)/skill(特效全文)/icon(图标相对路径)/match(命中方式)；
              ``with_ascension=true`` 时另附 ``ascension``(stages 分段需求/
              total 满晋阶总量/dungeon_by_material 分类级副本反查/
              missions_by_material 实例级/extra_sources_by_material 副本外
              途径;BWIKI 上没有这把光锥的页面、或页面里没有晋阶表时为 null)；
              ``list_all=true`` 时为 ``{'list': [...], 'count': n}``
              (不带详情与 ascension)；
            - ``ambiguous``：模糊查询多命中，``data.candidates`` 为候选名称；
            - ``not_found``：查无。
        """
        return backend.lookup_light_cone(query, rarity, path_id, list_all, with_ascension)
