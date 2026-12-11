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
            description="查询词,按优先级匹配:①角色数字id(如1217=藿藿);②官方中文名精确(如「黄泉」)或英文代号(如acheron);"
                        "③名称子串模糊(多命中返回候选);list_all=true 时忽略本参数")] = "",
        rarity: Annotated[int | None, Field(
            description="星级过滤:4/5;None 不过滤")] = None,
        path_cn: Annotated[str | None, Field(
            description="命途中文过滤:毁灭/存护/巡猎/丰饶/虚无/智识/同谐/记忆/欢愉;None 不过滤")] = None,
        element_cn: Annotated[str | None, Field(
            description="属性中文过滤:火/冰/风/雷/量子/物理/虚数;None 不过滤")] = None,
        list_all: Annotated[bool, Field(
            description="true=忽略 query,按过滤条件返回全量角色基础列表(不含行迹/星魂详情,需提供至少一个过滤);默认 false")] = False,
        with_ascension: Annotated[bool, Field(
            description="true=单命中结果附带 ascension 晋阶(突破)材料块:分段需求 stages+满晋阶总量 total+材料→刷取副本反查 "
                        "dungeon_by_material(键=指南分类名,可路由导航刷本)+实例级 missions_by_material(具体虚影/boss,与指南关卡同名对齐,"
                        "可直接规划开拓力刷本)+副本外途径 extra_sources_by_material;list_all 模式不带;默认 false")] = False,
    ) -> dict:
        """观察类(只读;数据来自米游社官方 wiki 和 BWIKI,用到时才取;不需要登录与游戏在线;本地没有缓存时第一次查询需要联网)。按名字查询崩坏:星穹铁道角色的**静态基础信息**——本体定义(命途/属性/星级/秘技类型/数字id/头像路径)与行迹满级效果、星魂全6层效果;可选打通「角色→突破材料→所属副本」链路。

        与 ``mys_get_characters`` 分工：本工具查**静态定义**（全部角色,不随账号变,
        不需要登录）；查**账号拥有与练度**（等级/星魂解锁状态/遗器词条/面板）走
        mys 工具。行迹为满级口径,星魂全 6 层,均为官方原文透传。

        Returns:
            统一信封 ``{"status","message","data"}``：
            - ``success``：精确/模糊单命中时 ``data`` 含基础字段(avatar_id/id/cn/
              path_cn/element_cn/rarity/technique_type/icon)+``traces``(行迹满级
              列表: tag/name/max_level/max_values/desc)+``eidolons``(星魂:
              pos/name/desc)+``trace_materials``(行迹升级材料名 materials + 刷取
              副本反查 dungeon_by_material/missions_by_material + 副本外途径;
              材料随命途线与实装年代变化非统一,BWIKI 上没有这个角色的页面、
              或页面里没有这张表时为 null)；
              ``with_ascension=true`` 时另附 ``ascension``
              (stages 分段需求/total 满晋阶总量/dungeon_by_material 材料→刷取副本
              分类级/missions_by_material 实例级:具体虚影·boss,与指南关卡同名对齐/
              extra_sources_by_material 副本外途径;官方词条的晋阶数据里
              没有带材料的段时为 null)；
              ``list_all=true`` 时 ``data`` 为 ``{'list': [...], 'count': n}``
              仅基础字段(不带 traces/eidolons/trace_materials/ascension)；
            - ``ambiguous``：模糊多命中，``data.candidates`` 为候选角色名；
            - ``not_found``：查无。
        """
        return backend.lookup_character(query, rarity, path_cn, element_cn, list_all, with_ascension)
