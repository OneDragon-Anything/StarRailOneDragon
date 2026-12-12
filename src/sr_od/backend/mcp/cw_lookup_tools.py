"""货币战争静态数据查询 MCP 工具:角色 / 羁绊 / 装备 / 道具 / 投资(策略与环境) /
主角光环 / 敌方词缀七域注册表的只读查询薄壳。

数据单一真相源 = ``CurrencyWarService``(``src/sr_od/services/currency_war/``;
角色、角色 BWIKI 数值层、羁绊、装备、道具、投资策略与环境、主角光环、敌方词缀),
存储 = ``assets/game_data/cw_*/`` JSON——除角色常规技能经收敛层按需向官方 wiki 取数外,
本模块不读外部数据、无游戏依赖;JSON 随版本重跑更新后本族工具自动跟上(无复制数据)。

与 ``analyze_screen`` 分工:本族查**静态定义**(角色费用与羁绊所属、角色赋能与常规
技能原文与货币战争逐星数值、羁绊档位效果、装备效果与配方、道具效果与来源);对局动态(商店在售、
板面在场、装备栏持有)走 ``analyze_screen``。角色的技能分三块给,只看一块判断不了
他该站哪一排:``skills`` = 「角色赋能」,官方攻略广场 config 的描述镜像(各星级段
相同只给一份;只讲是干什么的,不含属性数值——属性数值看游戏内角色详情面板);
``base_skills`` = 角色在常规玩法里的技能(``cw_char_base_skills`` 经收敛层按需向
米游社官方 wiki 取,按名字查到恰好一个角色时才取);``bwiki`` = 货币战争里的逐星数值列表
(``_CW.bwiki_chars``,BWIKI 角色页
镜像——玩家编辑站,可能滞后于版本;按费用档各一条,多费用角色如星神★阿哈按 4/5/7 费
各有一块;BWIKI 没填的角色为空列表)。
角色赋能加在本体技能上,站前台的角色照常用本体技能。本族给到的是决策
静态面(费用/羁绊/站位/定位标签/技能原文)。

道具域数据口径:效果原文来自 BWIKI 词条页与「装备一览」页(逐字照抄;官方攻略
广场 config 无道具说明文本),来源来自官方攻略广场 v4.7 配置——详见
``items.json``(运行时视图 ``_CW.items``)。

投资/光环/词缀三域数据口径:投资策略与投资环境、主角光环 = plaza 官方 API
V4.7 镜像(生成器产物,数字 id 为稳定主键;主角光环里特殊羁绊授予型 5 条的官方
效果止于冒号,冒号后的效果正文取自社区 wiki 的游戏原文转录,登记在生成器
``DESC_SUPPLEMENTS``);敌方词缀 = 游戏原文注册表(运行时 OCR 采集 + 人工从社区
wiki 转录补全,只增不覆盖,人工可校准)——详见 ``assets/game_data/cw_*/``
对应 JSON(运行时视图 ``_CW``)。

匹配策略(七域一致,按优先级,命中即返回):
1. 规范名精确(如「瓦尔特」「欢愉」「蓄能帆」「冶金炉」「特战资金」「蚁群效应」
   「皮糙肉厚」);道具域、装备域另认别名(装备域如「管理员手套」=「管理员手⬛？！」),且道具域
   比对名字时忽略圆点(•/·)与空格——
   「开拓·员工投影仪」「开拓•员工投影仪」同键;投资域同名重条全部返回
   (投资环境「群攻概念股」1015/2208 两条,靠 id 与效果文本区分);
2. 名称子串模糊(双向包含;装备域、道具域连别名一起比)——单命中即 success;多命中 status=ambiguous,
   matches 携带全部命中条目(条目本身轻量,不另设纯名字候选通道);
3. ``list_all=true`` 忽略 query 按过滤条件列全量(投资域需 kind_cn 过滤,两域
   条目多防全表膨胀;主角光环/词缀域数据量小,直接列全量);过滤结果为空列表时
   status=success(matches 空)。

status 判定:精确命中恒 success(角色同名多档合并为一条,如星神★阿哈
costs=[4,5,7];道具、装备精确命中规范名或别名都算;投资域同名重条多条全返);
not_found 仅用于 query 查无。
"""

from collections.abc import Callable
from typing import Annotated

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from sr_od.application.currency_war.data.cw_equipment_wear_rules_data import wear_check
from sr_od.application.currency_war.knowledge.cw_char_base_skills import CharBaseSkill
from sr_od.backend.backend_context import SrBackendContext
from sr_od.services.currency_war.currency_war_def import (
    CharacterSkill,
    Equipment,
    Item,
    PlazaAugment,
    PlazaPortal,
    SpotLight,
    Trait,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

# trait_type 官方枚举 → 中文(0 阵营 / 1 流派 / 2 独立;Trait 字段注释)
_TRAIT_KIND_CN: dict[int, str] = {0: '阵营', 1: '流派', 2: '独立'}


# ===== Out 模型(返回体纯数据;status 为业务多态判别字段,失败走异常通道) =====

class CwSkillInfo(BaseModel):
    """货币战争角色的一条角色赋能(静态注册表口径)。"""
    name: str = Field(description='角色赋能名(两边都能站的角色两条常同名,靠 front_back 区分)')
    front_back: str = Field(
        description='front=站前台时的角色赋能 / back=站后台时的角色赋能')
    category_tags: list[str] = Field(description='该角色赋能的官方分类标签(输出/辅助/治疗/护盾,可多个)')
    desc: str = Field(
        description='角色赋能效果原文(官方原文透传;各星级段相同只给一份;只讲是干什么的,不含属性数值)')


class CwBaseSkillInfo(BaseModel):
    """货币战争角色在常规玩法里的一条技能(官方 wiki 原文口径)。"""
    tag: str = Field(
        description='技能类型:普攻/战技/终结技/天赋,或欢愉技/忆灵技/忆灵天赋/星神权能这类命途专属技能')
    name: str = Field(description='技能名(官方没给名字的为空字符串)')
    desc: str = Field(
        description='效果原文(官方 wiki 原文透传,带【低级/满级】数值梯度;是常规玩法里的写法,货币战争里可能另有改动)')


class CwBwikiSkillInfo(BaseModel):
    """货币战争里的一条具体技能(BWIKI 页面原文口径)。"""
    name: str = Field(description='技能名(页面没填的为空字符串)')
    tag: str = Field(description='标签:战技/终结技/天赋等')
    situation: str = Field(
        description='状况行,触发条件(页面 |状况=);空字符串=无。数值同样按星级写,如 160%/200%/240%/280% 对应 1-4 星')
    desc: str = Field(
        description='效果原文;逐星数值写在百分号串里,如 72%/90%/130%/202% 对应 1-4 星')


class CwBwikiSideInfo(BaseModel):
    """一侧(前台或后台)的技能组;BWIKI 没填的侧不出现。"""
    title: str = Field(description='前台/后台')
    skills: list[CwBwikiSkillInfo] = Field(description='该侧技能条(页面顺序)')


class CwBwikiInfo(BaseModel):
    """单个角色单个费用档的 BWIKI 数值块。BWIKI(玩家编辑站,不是官方数据)抓的页面原文,可能滞后于版本或与游戏实际有出入;
    官方文字(skills/base_skills)讲技能干什么,这块补货币战争里的逐星数值。"""
    cost: int = Field(description='对应费用档(与 costs 对齐;多费用角色如星神★阿哈按档各有一块)')
    sides: list[CwBwikiSideInfo] = Field(description='已填侧(页面顺序)')
    eidolons: list[str] = Field(
        description='货币战争星魂 1-6 原文(顺序=序号);空列表=页面未填')
    light_cone_name: str = Field(description='专属光锥名;空字符串=未填/无')
    light_cone_desc: str = Field(description='专属光锥效果;空字符串=未填/无')
    stats: list[list[str]] = Field(
        description='逐星属性 [名, 值] 对偶,如 生命增幅=0%/30%/60%/90% 对应 1-4 星;空列表=页面未填')
    page: str = Field(description='BWIKI 页名(溯源)')


class CwCharInfo(BaseModel):
    """货币战争角色条目(静态注册表口径)。"""
    name: str = Field(description='角色规范名(官方名归一口径)')
    costs: list[int] = Field(
        description='费用档(1-5);多档角色多条目合并(如星神★阿哈=[4,5,7]);0=系统赠送单位(非购买)')
    position: str = Field(
        description='站位类型:front=只能站前台 / back=只能站后台 / common=两边都能站(前台、后台各有一条角色赋能)')
    category_tags: list[str] = Field(description='官方技能分类标签(输出/辅助/治疗/护盾,可多个)')
    factions: list[str] = Field(description='所属阵营羁绊名(空列表=无)')
    schools: list[str] = Field(description='所属流派羁绊名(空列表=无)')
    independent: str = Field(description='独立羁绊名(空字符串=无)')
    is_expert: bool = Field(description='专家顾问:初始不在普通商店招募,需局内经投资策略/环境/邀请函解锁后加入')
    is_hide: bool = Field(description='隐藏单位:数据保留但不在玩家可见列表(如饮月绑定随从丹恒·腾荒)')
    system_note: str = Field(description='系统赠送单位的来源说明(投资策略/环境赠送,恒后台不可卖;普通角色为空字符串)')
    skills: list[CwSkillInfo] = Field(
        description='角色赋能列表(官方顺序;只能站一边的只有那一边的一条,两边都能站的前台、后台各一条;'
                    '系统赠送单位为空列表)')
    base_skills: list[CwBaseSkillInfo] = Field(
        description='角色在常规玩法里的技能(普攻/战技/终结技/天赋,加额外能力)。站前台时照常用的就是这套,角色赋能加在它上面;'
                    '货币战争专属、常规玩法里没有的角色(如帕姆王)和系统赠送单位为空列表;'
                    '只有按名字查到恰好一个角色时才带;列清单与模糊命中多个时为空列表,要看某个角色的常规技能就按名字单独查他;'
                    '常规技能取不到时也是空列表(官方接口不通、官方词条还没做完、名单里这个角色的官方词条编号没登记对),'
                    '这时服务日志里有一条告警')
    bwiki: list[CwBwikiInfo] = Field(
        default_factory=list,
        description='BWIKI 的货币战争数值块列表(按费用升序,多费用角色如星神★阿哈按档各有一块;'
                    '空列表 = BWIKI 还没填这个角色或系统赠送单位,名单见数据文件 GAPS,上方官方原文照旧可用)')


class CwCharLookupOut(BaseModel):
    """cw_char_lookup 返回体。"""
    status: str = Field(description='success=命中(含多档合并与 list_all)/ambiguous=名称模糊多命中/not_found=查无')
    matches: list[CwCharInfo] = Field(description='命中条目列表(ambiguous 时为全部命中,按名消歧后重查)')


class CwTraitLayerInfo(BaseModel):
    """羁绊单档效果条目。"""
    layer: int = Field(description='档位序号;激活所需的计数按 count_mode 的口径算(人数、三星人数或恰好的人数)')
    desc: str = Field(description='该档效果全文(富文本与属性图标已还原为纯文本,来源见外层 desc_source)')


class CwTraitVariantInfo(BaseModel):
    """局内随机多套规则羁绊的单套规则(如幻月游戏的愿力/经验/唱名)。"""
    name: str = Field(description='规则名称(如「幻月游戏·愿力」)')
    simple_desc: str = Field(description='该套规则总述')
    layers: list[CwTraitLayerInfo] = Field(description='该套规则逐档效果(layer 升序)')
    remarks: list[str] = Field(description='该套规则补充说明;空列表=无')


class CwTraitInfo(BaseModel):
    """货币战争羁绊条目(静态注册表口径)。"""
    trait_id: str = Field(description='官方稳定机器键(跨版本对拍/资产映射用)')
    name: str = Field(description='羁绊规范名')
    kind: str = Field(description='阵营/流派/独立')
    count_mode: str = Field(
        description='激活计数口径(讲激活几档;画面左侧面板上的数字恒为上场人数,与它不同):'
                    'TOTAL=按上场人数(含穿戴该羁绊星徽的角色)/'
                    'STAR3=上场至少 2 个成员、其中有三星成员才激活,每个三星成员开一档(全表仅千星商会)/'
                    'EXACT=上场人数恰好等于档位才亮(全表仅少女乐队)')
    members: list[str] = Field(description='全部成员角色名(注册表口径)')
    layers: list[CwTraitLayerInfo] = Field(description='逐档效果(layer 升序;多规则羁绊为各规则按档合并的汇总行,细则看 variants)')
    simple_desc: str = Field(description='总效果简述')
    remarks: list[str] = Field(description='补充说明(角色独立效果/内置实体与术语机制等,如【共舞】细节、【星槎】数值);空列表=无')
    variants: list[CwTraitVariantInfo] = Field(
        description='局内随机多套规则(仅幻月游戏这类开局随机规则的羁绊非空,每套一个条目);空列表=单一规则')
    desc_source: str = Field(
        description='文案来源:bwiki(BWIKI 羁绊页,玩家编辑站) / miyoushe_wiki(米游社 wiki 社区词条) / plaza(官方攻略广场)。'
                    '骨架字段(编号/成员/档位/计数口径)恒为官方;文本按源优先级与档位门禁选取')


class CwTraitLookupOut(BaseModel):
    """cw_trait_lookup 返回体。"""
    status: str = Field(description='success=命中(含 list_all)/ambiguous=名称模糊多命中/not_found=查无')
    matches: list[CwTraitInfo] = Field(description='命中条目列表')


def equip_source_label(e: Equipment) -> str:
    """装备信息的来处(给查询结果标来源用):注册表 ``source`` 是官方数字 id → 官方装备表;
    以 ``bwiki:`` 开头 → BWIKI;空 → 手工登记。"""
    if e.source.startswith('bwiki:'):
        return 'BWIKI(玩家编辑站,不是官方数据)'
    return '官方装备表' if e.source else '手工登记(没有在线来源)'


class CwEquipInfo(BaseModel):
    """货币战争装备条目(静态注册表口径)。"""
    name: str = Field(description='装备规范名(照游戏里的叫法)')
    aliases: list[str] = Field(
        description='别名,查询时可以用来代替装备名(如「管理员手⬛？！」的别名是「管理员手套」);空列表=没有别名')
    category: str = Field(
        description='官方分类:进阶装备/特权装备/星徽/餐品改件/列车改件/宝钻/固有装备;另含派生类「简易装备」'
                    '和官方表里没有的类别「骇客改件」(来自 BWIKI)')
    source: str = Field(
        description='信息来源:官方装备表 / BWIKI(玩家编辑站,不是官方数据) / 手工登记(没有在线来源)。'
                    'BWIKI 来的效果原文照页面抄,可能和游戏里有出入')
    effect: str = Field(
        description='效果全文。来源是官方装备表的 = 官方原文;来源是 BWIKI 的 = 页面原文(按档分页的装备一档一行,'
                    '写成「页面名：效果（基础属性 …）」);来源是手工登记的 = 空字符串')
    stacking: bool = Field(description='效果是否可叠加(效果文本推断口径)')
    recipes: list[str] = Field(description='合成路线,每条为材料组合(如「红钻+光能电池」);空列表=不可合成')
    props: list[str] = Field(description='结构化基础属性(如「前台强度 30%」);空列表=无')
    basic_names: list[str] = Field(
        description='基础名称(看图标就能叫出的名字):这件装备的类别,如 列车改件、骇客改件、星徽。'
                    '只说看图能叫它什么,不表示谁能穿;阿哈装备、剧本装备这类靠角标认出的形态不在这里')
    wear_only_by: list[str] = Field(
        description='只能给谁装备:羁绊名或角色名的列表(查穿戴规则表,这件装备叫得出的每个名字的限制都在里面,'
                    '每条都要满足);空列表=没查到限制、谁都能穿、或谁都不能穿(看 wearable)')
    wearable: bool | None = Field(
        description='能不能穿:true=有能穿的人(登记了能穿的范围,或者登记了谁都能穿:简易装备、进阶装备、特权装备、星徽、宝钻、钻石、垃圾袋);'
                    'false=谁都不能穿;null=没查到、不表示谁都能穿。'
                    '这里不带角标:阿哈装备(带面具的装备)谁都不能穿,要画面认出角标才知道,用 analyze_screen 的读数')


class CwEquipLookupOut(BaseModel):
    """cw_equip_lookup 返回体。"""
    status: str = Field(description='success=命中(含 list_all)/ambiguous=名称模糊多命中/not_found=查无')
    matches: list[CwEquipInfo] = Field(description='命中条目列表')


class CwItemInfo(BaseModel):
    """货币战争道具条目(静态注册表口径)。"""
    name: str = Field(description='道具规范名(BWIKI「装备一览」页逐字;圆点 = 字符 •)')
    aliases: list[str] = Field(description='其他写法(羁绊页/词条页写法不一致时双收);空列表=无')
    category: str = Field(description='分类:消耗品/武装箱/邀请函/聘用书/秘典')
    effect: str | None = Field(
        description='效果原文(BWIKI 词条页/装备一览页逐字照抄);null=公开渠道未给出效果原文')
    scope: str = Field(description='作用范围:通用/仅【开拓银轨】角色/仅阿哈装备')
    sources: list[str] = Field(
        description='来源,官方攻略广场 v4.7 配置口径(投资策略「名」/投资环境「名」/羁绊档位);空列表=未查明')
    version_added: str = Field(description='实装版本(如 3.7/4.0/4.7);空字符串=未查明')


class CwItemLookupOut(BaseModel):
    """cw_item_lookup 返回体。"""
    status: str = Field(description='success=命中(含别名与 list_all)/ambiguous=名称模糊多命中/not_found=查无')
    matches: list[CwItemInfo] = Field(description='命中条目列表')


class CwInvestInfo(BaseModel):
    """货币战争投资条目(投资策略/投资环境,静态注册表口径)。"""
    kind: str = Field(description='条目种类:投资策略(局内 3 选 1,可刷新)/投资环境(开局或固定节点 3 选 1)')
    id: str = Field(description='plaza 官方数字 id(稳定主键;同名重条靠 id 区分,如「群攻概念股」1015 与 2208)')
    name: str = Field(description='规范名(canon 归一口径)')
    rarity: str = Field(description='稀有度:棱彩/金/银;仅投资策略有,投资环境恒为空字符串')
    effect: str = Field(description='官方效果全文(官方原文透传)')


class CwInvestLookupOut(BaseModel):
    """cw_invest_lookup 返回体。"""
    status: str = Field(description='success=命中(含 list_all)/ambiguous=名称模糊多命中/not_found=查无')
    matches: list[CwInvestInfo] = Field(description='命中条目列表')


class CwSpotLightInfo(BaseModel):
    """货币战争主角光环条目(静态注册表口径)。"""
    id: str = Field(description='plaza 官方数字 id(稳定主键)')
    name: str = Field(description='光环规范名(canon 归一口径)')
    desc: str = Field(
        description='官方效果全文(官方原文透传)。特殊羁绊授予型光环(星狩誓言/从师/连携追击/'
                    '四维狂潮/救世主)的 desc 只写到「获得羁绊【X】」,羁绊本体档位效果'
                    '不在羁绊注册表(cw_trait_lookup 查无同名羁绊),数据如此,照实返回')
    tags: list[str] = Field(description='官方标签名(官方序,如「1费」「输出」「特殊羁绊」)')
    suitable_roles: list[str] = Field(description='适配角色规范名;空列表=全局/非角色绑定型光环(官方原样,非缺数据)')


class CwSpotLightLookupOut(BaseModel):
    """cw_spot_light_lookup 返回体。"""
    status: str = Field(description='success=命中(含 list_all)/ambiguous=名称模糊多命中/not_found=查无')
    matches: list[CwSpotLightInfo] = Field(description='命中条目列表')


class CwAffixInfo(BaseModel):
    """货币战争敌方词缀条目(游戏原文注册表口径)。"""
    name: str = Field(description='词缀名(游戏内原文)')
    effect: str = Field(description='词缀效果全文(游戏原文)')


class CwAffixLookupOut(BaseModel):
    """cw_affix_lookup 返回体。"""
    status: str = Field(description='success=命中(含 list_all)/ambiguous=名称模糊多命中/not_found=查无')
    matches: list[CwAffixInfo] = Field(description='命中条目列表')


# ===== 查询实现(模块级纯函数,测试直调) =====

def _skill_infos(skills: tuple[CharacterSkill, ...]) -> list[CwSkillInfo]:
    """注册表技能块 → 返回体技能条目(官方顺序;字段透传)。"""
    return [CwSkillInfo(name=s.name, front_back=s.front_back,
                        category_tags=list(s.category_tags), desc=s.desc) for s in skills]


def _base_skill_infos(name: str,
                      base_skills_of: Callable[[str], tuple[CharBaseSkill, ...]] | None) -> list[CwBaseSkillInfo]:
    """角色名 → 常规玩法技能条目(官方顺序;字段透传);来源为 None(列清单与多候选路径)时给空列表。"""
    if base_skills_of is None:
        return []
    return [CwBaseSkillInfo(tag=s.tag, name=s.name, desc=s.desc) for s in base_skills_of(name)]


def _bwiki_infos(name: str, costs: list[int]) -> list[CwBwikiInfo]:
    """(角色名, 费用升序表) → BWIKI 数值块列表(键集外 = GAPS 无数据条目跳过;系统单位不走本函数也不在键集)。"""
    out: list[CwBwikiInfo] = []
    for cost in costs:
        char = _CW.bwiki_chars.get((name, cost))
        if char is None:
            continue
        out.append(CwBwikiInfo(
            cost=char.cost,
            sides=[CwBwikiSideInfo(
                title=s.title,
                skills=[CwBwikiSkillInfo(name=sk.name, tag=sk.tag, situation=sk.situation, desc=sk.desc)
                        for sk in s.skills])
                for s in char.sides],
            eidolons=list(char.eidolons),
            light_cone_name=char.light_cone_name,
            light_cone_desc=char.light_cone_desc,
            stats=[[k, v] for k, v in char.stats],
            page=char.page,
        ))
    return out


def _merge_char_entries(name: str,
                        base_skills_of: Callable[[str], tuple[CharBaseSkill, ...]] | None) -> list[CwCharInfo]:
    """按规范名合并同名多档条目(星神★阿哈 4/5/7 → costs=[4,5,7] 单条)。

    多档 skills 全同(生成器同名多档守卫保证),取首档;任一档 is_expert/is_hide
    即置真(既有口径)。常规技能按角色名取,和费用档无关,仅在按名字单命中路径传入
    来源(list_all 与模糊多候选传 None,条目的 base_skills 为空列表);bwiki 按费用档逐档取齐。
    """
    same_name = [c for c in _CW.characters if c.name == name]
    if not same_name:
        return []
    first = same_name[0]
    costs = sorted({c.cost for c in same_name})
    return [CwCharInfo(
        name=first.name,
        costs=costs,
        position=first.position,
        category_tags=list(first.category_tags),
        factions=list(first.factions),
        schools=list(first.schools),
        independent=first.independent,
        is_expert=any(c.is_expert for c in same_name),
        is_hide=any(c.is_hide for c in same_name),
        system_note='',
        skills=_skill_infos(first.skills),
        base_skills=_base_skill_infos(name, base_skills_of),
        bwiki=_bwiki_infos(name, costs),
    )]


def _system_unit_info(name: str, note: str) -> CwCharInfo:
    """系统赠送单位(投资策略/环境送的召唤物类)的条目形态(注册表常量语义;官方无技能数据)。"""
    return CwCharInfo(
        name=name, costs=[0], position='back',
        category_tags=[], factions=[], schools=[],
        independent='', is_expert=False, is_hide=False,
        system_note=note, skills=[], base_skills=[],
        bwiki=[],
    )


def lookup_cw_char(
    query: str = '',
    cost: int | None = None,
    list_all: bool = False,
    *,
    base_skills_of: Callable[[str], tuple[CharBaseSkill, ...]],
) -> CwCharLookupOut:
    """角色域查询实现(匹配策略见模块 docstring)。

    base_skills_of: 角色名 → 常规玩法技能元组(收敛层 ``SrBackendContext.char_base_skills``),
    仅按名字查到恰好一个角色时才调用;列清单与模糊命中多个的路径不取常规技能(向装配传 None,
    条目的 base_skills 为空列表)——一次列清单最多十几个角色,逐个等外网会拖到超过客户端超时。
    """
    all_names = [c.name for c in _CW.characters]
    if list_all:
        if cost is None:
            raise ValueError('list_all 需要至少一个过滤条件(如 cost=4);查询已知名字用 query 精确/模糊匹配')
        entries: list[CwCharInfo] = []
        for name in dict.fromkeys(all_names):
            merged = _merge_char_entries(name, None)
            if merged and cost in merged[0].costs:
                entries.append(merged[0])
        return CwCharLookupOut(status='success', matches=entries)

    if not query:
        return CwCharLookupOut(status='not_found', matches=[])
    exact = query in set(all_names)
    fuzzy = sorted({name for name in all_names if query in name or name in query}
                   | {name for name in _CW.system_units if query in name or name in query})
    system_exact = query in _CW.system_units
    if exact:
        return CwCharLookupOut(status='success', matches=_merge_char_entries(query, base_skills_of))
    if system_exact:
        return CwCharLookupOut(status='success',
                               matches=[_system_unit_info(query, _CW.system_units[query].source)])
    if len(fuzzy) == 1:
        name = fuzzy[0]
        if name in _CW.system_units:
            return CwCharLookupOut(status='success',
                                   matches=[_system_unit_info(name, _CW.system_units[name].source)])
        return CwCharLookupOut(status='success', matches=_merge_char_entries(name, base_skills_of))
    if len(fuzzy) > 1:
        matches: list[CwCharInfo] = []
        for name in fuzzy:
            if name in _CW.system_units:
                matches.append(_system_unit_info(name, _CW.system_units[name].source))
            else:
                matches.extend(_merge_char_entries(name, None))
        return CwCharLookupOut(status='ambiguous', matches=matches)
    return CwCharLookupOut(status='not_found', matches=[])


def lookup_cw_trait(
    query: str = '',
    kind_cn: str | None = None,
    list_all: bool = False,
) -> CwTraitLookupOut:
    """羁绊域查询实现(匹配策略见模块 docstring)。"""
    traits = sorted(_CW.traits.values(), key=lambda t: t.trait_name)

    def to_info(t: Trait) -> CwTraitInfo:
        return CwTraitInfo(
            trait_id=t.trait_id,
            name=t.trait_name,
            kind=_TRAIT_KIND_CN.get(t.trait_type, str(t.trait_type)),
            count_mode=t.count_mode,
            members=list(t.members),
            layers=[CwTraitLayerInfo(layer=ly.layer, desc=ly.trait_desc) for ly in t.layers],
            simple_desc=t.simple_desc,
            remarks=list(t.remarks),
            variants=[
                CwTraitVariantInfo(
                    name=v.name,
                    simple_desc=v.simple_desc,
                    layers=[CwTraitLayerInfo(layer=vly.layer, desc=vly.trait_desc) for vly in v.layers],
                    remarks=list(v.remarks),
                )
                for v in t.variants
            ],
            desc_source=t.desc_source,
        )

    if list_all:
        if kind_cn is None:
            raise ValueError('list_all 需要至少一个过滤条件(如 kind_cn=阵营);查询已知羁绊用 query 精确/模糊匹配')
        if kind_cn not in _TRAIT_KIND_CN.values():
            raise ValueError(f'kind_cn 合法值: {sorted(_TRAIT_KIND_CN.values())}')
        return CwTraitLookupOut(
            status='success',
            matches=[to_info(t) for t in traits if _TRAIT_KIND_CN.get(t.trait_type) == kind_cn])

    if not query:
        return CwTraitLookupOut(status='not_found', matches=[])
    by_name = {t.trait_name: t for t in traits}
    if query in by_name:
        return CwTraitLookupOut(status='success', matches=[to_info(by_name[query])])
    fuzzy = sorted(name for name in by_name if query in name or name in query)
    if len(fuzzy) == 1:
        return CwTraitLookupOut(status='success', matches=[to_info(by_name[fuzzy[0]])])
    if len(fuzzy) > 1:
        return CwTraitLookupOut(status='ambiguous', matches=[to_info(by_name[n]) for n in fuzzy])
    return CwTraitLookupOut(status='not_found', matches=[])


def lookup_cw_equip(
    query: str = '',
    category: str | None = None,
    list_all: bool = False,
) -> CwEquipLookupOut:
    """装备域查询实现(匹配策略见模块 docstring)。"""
    def to_info(e: Equipment) -> CwEquipInfo:
        # 查询只按装备名查,没有角标;带形态角标才生效的限制(阿哈装备)在查询里查不到,在返回字段说明里讲清
        who, wearable = wear_check(e.name)
        return CwEquipInfo(
            name=e.name,
            aliases=list(e.aliases),
            category=e.category,
            source=equip_source_label(e),
            effect=e.effect,
            stacking=e.stacking,
            recipes=['+'.join(recipe) for recipe in e.recipes],
            props=[f'{k} {v}' for k, v in e.props],
            basic_names=list(e.basic_names),
            wear_only_by=who,
            wearable=wearable,
        )

    equips = sorted(_CW.equipments.values(), key=lambda e: e.name)
    if list_all:
        if category is None:
            raise ValueError('list_all 需要至少一个过滤条件(如 category=星徽);查询已知装备用 query 精确/模糊匹配')
        valid = sorted({e.category for e in equips})
        if category not in valid:
            raise ValueError(f'category 合法值: {valid}')
        return CwEquipLookupOut(
            status='success',
            matches=[to_info(e) for e in equips if e.category == category])

    if not query:
        return CwEquipLookupOut(status='not_found', matches=[])
    if query in _CW.equipments:
        return CwEquipLookupOut(status='success', matches=[to_info(_CW.equipments[query])])
    if query in _CW.equip_aliases:
        return CwEquipLookupOut(status='success', matches=[to_info(_CW.equipments[_CW.equip_aliases[query]])])
    # 模糊匹配连别名一起比;一个写法只对一件装备,命中列表按写法排序后按装备去重
    by_label: dict[str, Equipment] = {}
    for e in equips:
        by_label[e.name] = e
        by_label.update(dict.fromkeys(e.aliases, e))
    fuzzy = sorted(label for label in by_label if query in label or label in query)
    hits: list[Equipment] = []
    for label in fuzzy:
        if all(h.name != by_label[label].name for h in hits):
            hits.append(by_label[label])
    if len(hits) == 1:
        return CwEquipLookupOut(status='success', matches=[to_info(hits[0])])
    if len(hits) > 1:
        return CwEquipLookupOut(status='ambiguous', matches=[to_info(h) for h in hits])
    return CwEquipLookupOut(status='not_found', matches=[])


def _norm_item_key(name: str) -> str:
    """道具名比对键:去掉圆点(• U+2022 / · U+00B7)与空格(半角/全角)后归一。

    BWIKI 各页面对同一道具的圆点写法不一致(羁绊页用 ·,词条页用 •),去掉后
    「开拓·员工投影仪」「开拓•员工投影仪」「开拓员工投影仪」同键。
    """
    for ch in ('•', '·', ' ', '\u3000'):
        name = name.replace(ch, '')
    return name


def lookup_cw_item(
    query: str = '',
    category: str | None = None,
    list_all: bool = False,
) -> CwItemLookupOut:
    """道具域查询实现(匹配策略见模块 docstring;比对键经 _norm_item_key 归一)。"""
    def to_info(it: Item) -> CwItemInfo:
        return CwItemInfo(
            name=it.name,
            aliases=list(it.aliases),
            category=it.category,
            effect=it.effect,
            scope=it.scope,
            sources=list(it.sources),
            version_added=it.version_added,
        )

    if list_all:
        if category is None:
            raise ValueError('list_all 需要至少一个过滤条件(如 category=消耗品);查询已知道具用 query 精确/模糊匹配')
        valid = sorted({it.category for it in _CW.items})
        if category not in valid:
            raise ValueError(f'category 合法值: {valid}')
        return CwItemLookupOut(
            status='success',
            matches=[to_info(it) for it in _CW.items if it.category == category])

    if not query:
        return CwItemLookupOut(status='not_found', matches=[])
    # 精确:规范名或别名,比对键归一(别名与规范名都不止一种写法)
    key = _norm_item_key(query)
    exact = [it for it in _CW.items
             if key == _norm_item_key(it.name)
             or key in {_norm_item_key(a) for a in it.aliases}]
    if exact:
        return CwItemLookupOut(status='success', matches=[to_info(it) for it in exact])
    # 模糊:双向子串(归一化后);同一道具可经规范名与别名重复命中,按规范名去重
    fuzzy: dict[str, Item] = {}
    for it in _CW.items:
        keys = [_norm_item_key(it.name), *(_norm_item_key(a) for a in it.aliases)]
        if any(key in k or k in key for k in keys):
            fuzzy.setdefault(it.name, it)
    if len(fuzzy) == 1:
        return CwItemLookupOut(status='success', matches=[to_info(next(iter(fuzzy.values())))])
    if len(fuzzy) > 1:
        return CwItemLookupOut(status='ambiguous', matches=[to_info(it) for it in fuzzy.values()])
    return CwItemLookupOut(status='not_found', matches=[])


# invest 条目种类官方口径(_CW.plaza_augments=投资策略 / _CW.plaza_portals=投资环境)
_INVEST_KINDS: tuple[str, str] = ('投资策略', '投资环境')


def _invest_info(kind: str, entry: PlazaAugment | PlazaPortal) -> CwInvestInfo:
    """注册表投资条目 → 返回体条目(kind 定稀有度归属:仅投资策略有稀有度;字段透传)。"""
    rarity = entry.rarity if kind == '投资策略' else ''
    return CwInvestInfo(kind=kind, id=entry.id, name=entry.name, rarity=rarity, effect=entry.effect)


def _invest_entries() -> list[tuple[str, PlazaAugment | PlazaPortal]]:
    """两域合并条目序列(策略在前环境在后;同名重条保留各自条目,不合并)。"""
    return [('投资策略', a) for a in _CW.plaza_augments] + [('投资环境', p) for p in _CW.plaza_portals]


def lookup_cw_invest(
    query: str = '',
    kind_cn: str | None = None,
    list_all: bool = False,
) -> CwInvestLookupOut:
    """投资域(投资策略/投资环境)查询实现(匹配策略见模块 docstring)。"""
    entries = _invest_entries()
    if list_all:
        if kind_cn is None:
            raise ValueError('list_all 需要至少一个过滤条件(kind_cn=投资策略/投资环境);查询已知名字用 query 精确/模糊匹配')
        if kind_cn not in _INVEST_KINDS:
            raise ValueError(f'kind_cn 合法值: {list(_INVEST_KINDS)}')
        return CwInvestLookupOut(
            status='success',
            matches=[_invest_info(kind, e) for kind, e in entries if kind == kind_cn])

    if not query:
        return CwInvestLookupOut(status='not_found', matches=[])
    # 精确:同名重条全给(投资环境「群攻概念股」1015/2208 两条)
    exact = [_invest_info(kind, e) for kind, e in entries if e.name == query]
    if exact:
        return CwInvestLookupOut(status='success', matches=exact)
    fuzzy = [_invest_info(kind, e) for kind, e in entries if query in e.name or e.name in query]
    if len(fuzzy) == 1:
        return CwInvestLookupOut(status='success', matches=fuzzy)
    if len(fuzzy) > 1:
        return CwInvestLookupOut(status='ambiguous', matches=fuzzy)
    return CwInvestLookupOut(status='not_found', matches=[])


def _spot_light_info(s: SpotLight) -> CwSpotLightInfo:
    """注册表光环条目 → 返回体条目(字段透传,tuple → list)。"""
    return CwSpotLightInfo(
        id=s.id, name=s.name, desc=s.desc,
        tags=list(s.tags), suitable_roles=list(s.suitable_roles))


def lookup_cw_spot_light(query: str = '', list_all: bool = False) -> CwSpotLightLookupOut:
    """主角光环节点查询实现(匹配策略见模块 docstring)。"""
    if list_all:
        return CwSpotLightLookupOut(
            status='success', matches=[_spot_light_info(s) for s in _CW.spot_lights])

    if not query:
        return CwSpotLightLookupOut(status='not_found', matches=[])
    exact = [s for s in _CW.spot_lights if s.name == query]
    if exact:
        return CwSpotLightLookupOut(status='success', matches=[_spot_light_info(s) for s in exact])
    fuzzy = sorted({s.name for s in _CW.spot_lights if query in s.name or s.name in query})
    if len(fuzzy) == 1:
        hit = next(s for s in _CW.spot_lights if s.name == fuzzy[0])
        return CwSpotLightLookupOut(status='success', matches=[_spot_light_info(hit)])
    if len(fuzzy) > 1:
        hits = [s for s in _CW.spot_lights if s.name in set(fuzzy)]
        return CwSpotLightLookupOut(status='ambiguous', matches=[_spot_light_info(s) for s in hits])
    return CwSpotLightLookupOut(status='not_found', matches=[])


def _affix_info(name: str) -> CwAffixInfo:
    """词缀名 → 返回体条目(注册表 dict 直取,字段透传)。"""
    return CwAffixInfo(name=name, effect=_CW.affix_effects[name])


def lookup_cw_affix(query: str = '', list_all: bool = False) -> CwAffixLookupOut:
    """敌方词缀域查询实现(匹配策略见模块 docstring)。"""
    if list_all:
        return CwAffixLookupOut(
            status='success', matches=[_affix_info(name) for name in _CW.affix_effects])

    if not query:
        return CwAffixLookupOut(status='not_found', matches=[])
    if query in _CW.affix_effects:
        return CwAffixLookupOut(status='success', matches=[_affix_info(query)])
    fuzzy = sorted(name for name in _CW.affix_effects if query in name or name in query)
    if len(fuzzy) == 1:
        return CwAffixLookupOut(status='success', matches=[_affix_info(fuzzy[0])])
    if len(fuzzy) > 1:
        return CwAffixLookupOut(status='ambiguous', matches=[_affix_info(n) for n in fuzzy])
    return CwAffixLookupOut(status='not_found', matches=[])


# ===== MCP 工具注册(角色常规技能经收敛层取数,其余静态查询不触达 backend 运行时) =====

def register_cw_lookup_tools(mcp: MCPServer, backend: SrBackendContext) -> None:
    """注册货币战争静态查询工具族(签名与各 register_* 族一致;backend 仅供 ``cw_char_lookup``
    的常规技能字段经收敛层取数,其余六工具不消费)。"""

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title='查询货币战争角色'))
    def cw_char_lookup(
        query: Annotated[str, Field(
            description='查询词:①角色名精确(如「瓦尔特」「星神★阿哈」,同名多档合并返回);'
                        '②名称子串模糊(多命中返回全部条目按名消歧);list_all=true 时忽略本参数')] = '',
        cost: Annotated[int | None, Field(
            description='费用过滤:1-5;list_all 必填(list_all=true 需要至少一个过滤)')] = None,
        list_all: Annotated[bool, Field(
            description='true=忽略 query,按 cost 过滤返回全量角色(如「4 费都有谁」);需提供 cost;默认 false')] = False,
    ) -> CwCharLookupOut:
        """观察类(只读;不读游戏画面;费用、羁绊、角色赋能和逐星数值来自本地的角色数据文件,不联网;常规技能来自米游社官方 wiki,用到才取,本地没有缓存时第一次查询需要联网;不需要登录与游戏在线)。按名字查货币战争角色的静态定义——费用/能站的站位/技能分类标签/所属羁绊(阵营、流派、独立)/专家顾问标记/隐藏标记/系统赠送单位的来源,以及三块技能原文:角色赋能(放对站位才生效的专属能力)/角色在常规玩法里的技能/货币战争里的逐星数值(技能、星魂、专属光锥和属性里按角色星级分的数值)。

        决策用途:商店出牌时快速判断「这张牌是什么、进哪条线」(费用与羁绊所属)、
        凑羁绊时确认候选成员、看到陌生角色时读技能原文了解它靠什么打。判断一个角色
        该站前台还是后台,角色赋能和常规技能要一起看:站前台的角色,照常用常规玩法里的
        技能,角色赋能加在这些技能上面;站后台的角色,按站后台时用的那一套技能行动,
        是干什么的看角色赋能里站后台的那一条,具体数值看 ``bwiki`` 里「后台」那一侧
        (BWIKI 没填的角色没有这一侧)。

        与 ``cw_trait_lookup``/``cw_equip_lookup`` 分工:本工具查角色;查羁绊档位效果
        走 ``cw_trait_lookup``,factions、schools、independent 里就是羁绊的名字,可以原样
        当查询词;查装备效果配方走 ``cw_equip_lookup``;查对局动态(商店在售/板面在场)
        走 ``analyze_screen``。

        Returns:
            按查询词查的时候(list_all 为 false):普通角色和系统赠送的单位一起找,列表里两种都可能有。
                matches: 命中的角色条目。查询词正好对上某个名字,列表里就是这一个,名字里只是带着查询词的其他角色这时不在列表里。没有正好对上的,改按包含关系找:查询词里面带着某个名字,或者某个名字里面带着查询词,这个名字就算找到。只找到一个时,列表里就是这一条;找到多个时,找到的全部在列表里。条目的先后不代表哪个更接近查询词:找到多个时按名字排序。每项有:
                    name: 角色的名字。写法是统一过的:官方名字里的圆点统一写成「·」。从别处拿来的名字,圆点如果写成「•」,要先改成「·」再查。不改就对不上想查的这个角色,却可能查到名字只是它一部分的另一个角色,状态同样是查到了。
                    costs: 招募这个角色要花的金币数,1 费就是 1 金币。同一个角色在货币战争里有几个费用的,几个费用都列在这里,从小到大排,合并成这一条。0 不是费用,表示这是系统赠送的单位,不是招募来的,商店里买不到。
                    position: 这个角色能站的站位,只有三个值。front 只能站前台,back 只能站后台,common 两边都能站。放错了站位,羁绊照常生效,只是这个角色没有角色赋能。
                    category_tags: 官方给这个角色的技能分类标签,只有输出、辅助、治疗、护盾四种,可以不止一个。它只是 skills 里第一条角色赋能的标签,不是两条角色赋能的标签合起来的。两条角色赋能的标签可以不一样,另一条的要看 skills 里那一条自己的 category_tags。
                    factions: 这个角色属于的阵营羁绊的名字,可以不止一个。空列表表示他不属于任何阵营羁绊。
                    schools: 这个角色属于的流派羁绊的名字,可以不止一个。空列表表示他不属于任何流派羁绊。
                    independent: 这个角色自带的独立羁绊的名字,最多一个。空字符串表示他没有独立羁绊。
                    is_expert: 是不是专家顾问。true 表示他一开始不会在商店里出现,对局里靠投资环境、投资策略或专家邀请函把他解锁以后,这一局他才会出现在商店里;false 表示不是专家顾问。现在的数据里没有专家顾问,这一项全是 false。
                    is_hide: 是不是隐藏单位。true 表示游戏里正常拿不到他:数据里留着他的信息,但商店不会卖。按名字查他、列清单,都照常把他列出来,靠这一项把他认出来。现在只有丹恒·腾荒一个,他不用买,是丹恒·饮月上场时由羁绊双龙吟召出来的。
                    system_note: 系统赠送的单位是从哪里来的,照数据里登记的原文,写法没有统一:有的以「live:」开头,后面是在实机对局里采到的来源;有的没有「live:」,直接写着来源。普通角色是空字符串。
                    skills: 角色赋能,照官方原文给。角色赋能是这个角色放对站位才生效的专属能力:或者让他本来的技能更强,或者给他一套新的技能。只能站一边的角色一条,两边都能站的角色两条。每项有:
                        name: 这条角色赋能的名字。两边都能站的角色,两条的名字现在都一样,分不出哪条是哪一边的,要看 front_back。
                        front_back: 这条角色赋能是站哪一边时用的,只有 front(前台)和 back(后台)两个值。
                        category_tags: 这条角色赋能的官方分类标签,可以不止一个,能取的值和条目的 category_tags 相同。
                        desc: 这条角色赋能的效果原文,来自官方。各个星级的内容都一样,不分星级。它只讲是干什么的,不含属性数值;技能在货币战争里的数值看 bwiki,角色完整的属性数值要看游戏里的角色详情面板。
                    base_skills: 这个角色在常规玩法里的技能,原文取自米游社官方 wiki。站前台时放的就是这一套。常规玩法里有几个形态的角色,给的是货币战争里对应的那个形态:三月七给的是巡猎形态,开拓者给的是欢愉形态。空列表的来路有四种:①这次不是只查到一个普通角色,也就是列清单的时候,或者查询词没有正好对上名字、按包含关系找到多个的时候;查询词正好对上名字,或者按包含关系只找到一个普通角色,才取常规技能,想看哪个角色的,拿他的名字单独再查一次;②常规玩法里没有这个角色,或者在常规玩法的角色名单里对不上他的名字,这样的角色现在只有帕姆王;③这是系统赠送的单位;④没取到(官方接口不通、官方词条还没做完、名单里这个角色的官方词条编号没登记对),这时服务日志里有一条告警,只是对局里的 agent 读不到服务日志。每项有:
                        tag: 技能的类型。普攻、战技、终结技、天赋、额外能力,或者欢愉技、忆灵技这类只有个别命途才有的技能。秘技和属性加成不在这里。
                        name: 技能名。官方没给名字的技能,这一项是空字符串。
                        desc: 技能的效果原文,取自官方 wiki,是常规玩法里的写法,货币战争里可能另有改动。带【】的数值用斜线隔开两个数:前面是技能等级低的时候,后面是满级的时候,不是按角色星级分的。
                    bwiki: 玩家编辑站 BWIKI 的角色页上,这个角色在货币战争里的逐星数值,页面原文照抄。它不是官方数据,可能比游戏版本慢,也可能和游戏有出入。skills 和 base_skills 是官方文字,讲技能是干什么的;这里讲在货币战争里数值是多少。一个费用档一块,按费用从小到大排;BWIKI 没填的费用档没有这一块,所以块数可能比 costs 里的个数少。空列表表示 BWIKI 还没填这个角色的任何一个费用档(没填的名单记在数据文件 bwiki_chars.json 的 gaps 里),或者这是系统赠送的单位;这时上面的官方文字照常可用。每项有:
                        cost: 这一块是哪个费用档的数值,对得上 costs 里的一个。
                        sides: 站某一排时用的技能,一排一组。有哪几组和 position 对应:只能站一边的只有那一组,两边都能站的前台、后台各一组;页面没填的那一排没有这一组。每项有:
                            title: 这一排是前台还是后台。
                            skills: 站这一排时放的技能,照页面的先后排。每项有:
                                name: 技能名。
                                tag: 技能的类型,照页面的标签:有战技、终结技、天赋、普攻,也有召唤、固有行迹和欢愉技这类。
                                situation: 这条技能什么时候放。是页面上写在效果前面的那一行,只有站后台那一组的技能才有:写的是轮到他行动时放、能量满了放这类条件,有的还写着他行动多快、放完回多少能量。站前台那一组的技能,和页面没写这一行的,都是空字符串。
                                desc: 技能的效果原文。按条件分档的数值写成用斜线隔开的一串,一档一个数,段数不固定。多数是按角色星级分档,从低星级到高星级;也有按别的条件分档的,按什么分档写在这串数前面的句子里。
                        eidolons: 站后台时用的星魂 1 到 6 的效果文字,一条是一个星魂,顺序就是星魂的序号。空列表表示这一块没有星魂文字。只能站前台的角色现在都是空列表:官方说明里写的是,站后台的角色的星魂和专属光锥,才在货币战争里得到调整和强化。
                        light_cone_name: 站后台时用的专属光锥的名字。空字符串只说明页面没填光锥的名字,不代表没有专属光锥的效果,有没有效果要看 light_cone_desc。
                        light_cone_desc: 专属光锥的效果文字,里面的数值也写成用斜线隔开的一串。空字符串表示没有这部分文字。
                        stats: 逐星属性,一项属性一条,每条前半是属性名,后半是按角色星级排的一串数值,用斜线隔开。现在是生命增幅、基础前台强度、基础后台强度、速度增幅、基础治疗强度、基础护盾强度六项。空列表表示页面没填。
                        page: 这一块抄自 BWIKI 的哪一页,是页名。页名可以和角色名不一样:圆点可能写成「•」,有的角色按形态另起了一页。要再查这个角色,用 name,不要用页名。

            list_all 为 true 的时候:只列一个费用的全部普通角色,系统赠送的单位不在列表里。
                matches: 费用里有 cost 的全部角色,照数据文件里的先后排。费用有好几档的角色,查他的任何一个费用都会列出他,列出的还是合并成的那一条。标了隐藏的角色也照常列出。没有角色是这个费用时,列表是空的,状态仍是 success。每项的各个字段同上面,其中 base_skills 全是空列表。

            条目是系统赠送的单位的时候(只会出现在按查询词查的时候):条目里的大部分字段是空的。
                matches: 这一条的各个字段同上面,其中 costs 是 0,position 是 back,system_note 写着它从哪里来;category_tags、factions、schools、skills、base_skills、bwiki 都是空列表,independent 是空字符串,is_expert 和 is_hide 都是 false。
        """
        return lookup_cw_char(query, cost, list_all, base_skills_of=backend.char_base_skills)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title='查询货币战争羁绊'))
    def cw_trait_lookup(
        query: Annotated[str, Field(
            description='查询词:①羁绊名精确(如「欢愉」「开拓银轨」);②名称子串模糊(多命中返回全部条目);'
                        'list_all=true 时忽略本参数')] = '',
        kind_cn: Annotated[str | None, Field(
            description='羁绊类型过滤:阵营/流派/独立;list_all 必填(list_all=true 需要至少一个过滤)')] = None,
        list_all: Annotated[bool, Field(
            description='true=忽略 query,按类型过滤返回全量羁绊(如「全部阵营羁绊」);需提供 kind_cn;默认 false')] = False,
    ) -> CwTraitLookupOut:
        """观察类(只读;数据来自本地的羁绊数据文件,不联网,也不读游戏画面;不需要登录与游戏在线)。按名字查货币战争羁绊的静态定义——全部成员/逐档效果/补充说明(角色独立效果与内置实体机制)/局内多套规则(如幻月游戏)/激活计数口径(按人数、按三星人数或按恰好的人数)/类型(阵营/流派/独立)。

        决策用途:凑羁绊时确认「还差几人、差谁」(成员表)与「下一档值不值得追」
        (逐档效果与 remarks 补充机制)。

        与 ``cw_char_lookup``/``cw_equip_lookup``/``analyze_screen`` 分工:本工具查羁绊的成员、
        每一档的效果和亮档的计数口径;查某个角色属于哪些羁绊走 ``cw_char_lookup``;查星徽这类
        让穿着的角色加入某个羁绊的装备走 ``cw_equip_lookup``;对局里每个羁绊此刻的人数走
        ``analyze_screen``(备战画面的 board 读数)。

        Returns:
            按查询词查的时候(list_all 为 false):三个类别的羁绊一起找,列表里哪个类别都可能有。
                matches: 命中的羁绊条目。查询词正好对上某个羁绊的名字,列表里就是这一个羁绊。没有正好对上的,改按包含关系找:查询词里面带着某个羁绊的名字,或者某个羁绊的名字里面带着查询词,这个羁绊就算找到。只找到一条时,列表里就是这一条;找到多条时,找到的全部在列表里。条目的先后不代表哪个更接近查询词:都按羁绊的名字排序。每项有:
                    trait_id: 这个羁绊在官方数据里的编号。游戏版本更新以后,同一个羁绊的编号不变。
                    name: 羁绊的名字,照官方的写法。
                    kind: 羁绊的类别,只有三个值:阵营、流派、独立。阵营和流派基本都靠多上属于这个羁绊的角色来亮档,例外看 count_mode。独立羁绊在 members 里只有 1 个角色,不靠多上角色凑人数,每个有自己的规则,看它的效果说明。
                    count_mode: 档位按哪种计数才亮,是三个英文标记之一。TOTAL 按上场人数算:人数到了某一档的数字,这一档就亮;穿着这个羁绊的星徽的角色也算进人数,不看穿着者是几星。STAR3 按 3 星成员的人数算,只有千星商会是这种:上场至少 2 个成员、其中有 3 星成员,羁绊才激活;激活以后每有 1 个 3 星成员,多亮一档。它的出身成员不到 3 星也算成员,画面左侧面板上的数字也是这样数的;靠星徽成为成员的角色,要穿着者自己是 3 星才算,不到 3 星的不算成员,面板上的数字、上场的人数、3 星成员的人数里都没有它。EXACT 是上场人数恰好等于某一档的数字,才亮那一档,只有少女乐队是这种:1 人亮一档,4 人亮另一档,2 人、3 人不亮。
                    members: 这个羁绊全部成员的名字,按名字排序。名字和 cw_char_lookup 里的角色名是同一份写法,可以原样拿去查角色。由羁绊召唤出来的单位不算成员,不在这里,它们在商店里也买不到。效果文字里出现的角色名,写法可能和这里不一样:圆点有「·」和「•」两种写法,拿这里的名字去效果文字里找,可能对不上。
                    layers: 这个羁绊的每一档,按档位数字从小到大排。有几套规则的羁绊(见 variants)在这里是汇总:一条是一档,里面一套规则占一行,行首【】里是规则的简称。某套规则的最后一档,人数和这一条写的数字不一样时,它那一行的行首另标着「(几个人档)」,括号里的数就是这套规则亮这一档要到的上场人数。每项有:
                        layer: 这一档的门槛数字,不是第几档。门槛数的是哪种计数,看 count_mode:TOTAL 和 EXACT 数上场人数,STAR3 数 3 星成员的人数。
                        desc: 这一档的效果文字。原文里的排版标记和属性图标已经换成了纯文字。
                    simple_desc: 这个羁绊总的效果说明,可以有好几行。它不是把各档的效果缩成一段:有的效果只写在这里,哪一档的效果里都没有,要和 layers 一起看。
                    remarks: 补充说明,一条写一件事,一条里面可以有好几行。写的是两类内容。一类是效果文字里出现的名词和机制具体怎么算。另一类是只对某个成员生效的效果:这类效果各成员的具体数值只写在这里,哪一档的效果里都没有。空列表表示没有补充说明。
                    variants: 这个羁绊在一局里可能用的几套规则,一套一个条目。只有每局开局随机定规则的羁绊才不是空列表,现在只有幻月游戏一个。别的羁绊是空列表,表示只有一套规则,效果直接看 layers。几套规则这里都给出来。本局用的是哪一套,这里不告诉,要看游戏里本局的羁绊说明。规则的名字不是单独的羁绊:拿它当查询词,查到的还是这个羁绊。每项有:
                        name: 这套规则的名字,写成「羁绊名·规则简称」。后半段的简称,就是外层 layers 里每行行首【】里的那个。
                        simple_desc: 这套规则的说明,可以有好几行。
                        layers: 这套规则自己的每一档,按档位数字从小到大排。各套规则的档位数字可以不一样,和外层 layers 的数字也不一定一样。每项有:
                            layer: 读法同上面 layers 里的 layer,是这套规则下这一档的门槛数字。
                            desc: 这套规则下这一档的效果文字,读法同上面 layers 里的 desc。
                        remarks: 这套规则的补充说明。空列表表示没有。
                    desc_source: 效果文字是从哪里收来的。它管 simple_desc、layers 里的 desc、remarks 和 variants 这几项,同一条目里这几项来自同一个地方。bwiki 是玩家编辑站 BWIKI 的羁绊页,不是官方数据,可能比游戏版本慢,也可能和游戏有出入。miyoushe_wiki 是米游社 wiki 的社区词条,也不是官方数据。plaza 是官方攻略广场。挑来源的先后是 BWIKI、米游社 wiki、官方攻略广场;社区来源的档位和官方对不上时,不用它。编号、名字、类别、成员、档位数字、计数口径不归它管,恒为官方攻略广场的数据。

            list_all 为 true 的时候:只列一个类别的全部羁绊。
                matches: kind_cn 指定的那一类的全部羁绊,按羁绊的名字排序。每项的各个字段同上面,其中 kind 全是 kind_cn 指定的那一类。
        """
        return lookup_cw_trait(query, kind_cn, list_all)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title='查询货币战争装备'))
    def cw_equip_lookup(
        query: Annotated[str, Field(
            description='查询词:①装备名精确(如「蓄能帆」「火力风暴潮」);②名称子串模糊(多命中返回全部条目);'
                        'list_all=true 时忽略本参数')] = '',
        category: Annotated[str | None, Field(
            description='分类过滤:进阶装备/特权装备/星徽/餐品改件/列车改件/宝钻/固有装备/简易装备/骇客改件;'
                        'list_all 必填(list_all=true 需要至少一个过滤)')] = None,
        list_all: Annotated[bool, Field(
            description='true=忽略 query,按分类过滤返回全量装备(如「全部星徽」);需提供 category;默认 false')] = False,
    ) -> CwEquipLookupOut:
        """观察类(只读;数据来自本地的装备数据文件,不联网,也不读游戏画面;不需要登录与游戏在线)。按名字查货币战争装备的静态定义——效果全文/合成配方(材料组合)/分类(进阶/星徽/宝钻…)/基础属性/可叠加性/基础名称(看图标就能叫出的名字)/穿戴限制(只能给谁穿、能不能穿)。

        决策用途:合成前确认配方材料、穿戴前确认效果与唯一性、看到陌生装备名时
        快速了解它是什么、判断一件装备是不是某一类(如列车改件、骇客改件)。星徽类装备的效果是
        「装备者加入某羁绊」——是凑羁绊档位的正规手段,与 ``cw_trait_lookup`` 配合使用。
        道具(消耗品、武装箱、邀请函、聘用书、秘典)不在装备工具里,用 ``cw_item_lookup`` 查。

        Returns:
            matches: 命中的装备条目。条目的先后不代表哪个更接近查询词:按查询词匹配到多条时,按命中的那个写法(装备名或别名)排序;list_all 为 true 时按装备名排序。每项有:
                name: 装备名,照游戏里的叫法。名字里的圆点统一是「·」;再拿它当查询词时原样传,圆点写成别的样子,匹配不到这件装备,却可能查到名字相近的另一件装备,状态同样是查到了。
                aliases: 这件装备的别名,当查询词用能查到同一件装备。条目是靠别名命中的时候,查询词出现在这里,不出现在 name 里。空列表表示这件装备没有别名。
                category: 装备的类别。进阶装备、特权装备、星徽、餐品改件、列车改件、宝钻、固有装备是官方的装备类别;简易装备、钻石和「?」是官方给合成用的材料填的类别名,「?」是原样照抄,不是数据出错;骇客改件是玩家编辑站 BWIKI 的页面上写的类型,官方类别里没有。
                source: 这条装备信息是从哪里收来的,有三种:官方装备表、BWIKI(玩家编辑站,不是官方数据)、手工登记(没有在线来源)。它决定 effect、recipes、props 这几项该怎么读,分别写在这几项里。
                effect: 效果文字。来源是官方装备表的,是官方原文,去掉了排版标记。来源是 BWIKI 的,是页面原文照抄,可能和游戏里有出入;同一件装备分几档的,一档一行,每行以这一档的名字开头,基础属性写在行尾的括号里。效果文字末尾标着「唯一装备」的,是唯一装备;是不是唯一没有单独的字段,只看这句。空字符串只说明这件装备没有效果文字,不是查错了:手工登记的装备恒为空,官方数据或 BWIKI 页面本身没写效果描述的也是空,这时看 props。
                stacking: 效果能不能叠加。这个值是从 effect 的文字推断出来的:文字里出现「可叠加」,或者出现「叠加」后面跟着数字和「层」,才是 true;没有这类字样就是 false。它不是在游戏里逐件核实的结果;效果文字为空的装备恒为 false。
                recipes: 合成出这件装备要用的材料。一条是一种材料组合,材料名之间用加号连接,有几种组合就列几条。空列表表示这份数据里没有它的合成路线。来源是 BWIKI 或手工登记的装备不记合成路线,恒为空列表;官方数据里没给它配路线的,也是空列表。
                props: 装备的基础属性。一条是一项,写成「属性名 数值」。来源是官方装备表的,官方数据给了就列在这里,没给就是空列表。来源是 BWIKI 的,不分档的装备,基础属性列在这里;分几档的装备,基础属性写在 effect 每行的括号里,这里是空列表。手工登记的装备恒为空列表。
                basic_names: 这件装备看图标就能叫出的名字:按它的类别登记的,个别装备另加的也在。靠图标右下角的角标才认得出的形态不带进来。
                wear_only_by: 这件装备只能给谁穿,名单里每一项是角色名或羁绊名。限制按名字登记:这件装备的装备名、它的类别名,可以各有一条。每条都要对上才算能穿;角色在这条限制里,或者角色所属的羁绊在这条限制里,都算对上。这里给的名单是把几条限制合并在一起的,合并以后分不出哪个名字属于哪一条。所以带好几条限制的装备,只对上名单里一部分名字的角色可能还是不能穿。名单为空时不代表谁都能穿,看 wearable。
                wearable: 这件装备能不能穿。true 表示有能穿的人,来路有两种:查到了只能给谁穿的名单;或者没查到限制,但它的装备名或类别名登记过谁都能穿。false 表示谁都不能穿。null 表示没查到,不等于谁都能穿。这个工具只按装备名和类别名查穿戴规则,不带图标右下角的角标:带角标的形态(阿哈装备)另有限制,这里查不到,要看 analyze_screen 的读数。效果文字里写的穿戴条件也不在这里判断,要看 effect。
        """
        return lookup_cw_equip(query, category, list_all)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title='查询货币战争道具'))
    def cw_item_lookup(
        query: Annotated[str, Field(
            description='查询词:①道具名精确(如「冶金炉」「千星特权卡」,认别名;比对忽略圆点与空格);'
                        '②名称子串模糊(多命中返回全部条目);list_all=true 时忽略本参数')] = '',
        category: Annotated[str | None, Field(
            description='分类过滤:消耗品/武装箱/邀请函/聘用书/秘典;'
                        'list_all 必填(list_all=true 需要至少一个过滤)')] = None,
        list_all: Annotated[bool, Field(
            description='true=忽略 query,按分类过滤返回全量道具(如「全部消耗品」);需提供 category;默认 false')] = False,
    ) -> CwItemLookupOut:
        """观察类(只读;数据来自本地的道具数据文件,不联网,也不读游戏画面;不需要登录与游戏在线)。按名字查货币战争道具的静态定义——效果原文/作用范围(通用/仅【开拓银轨】角色/仅阿哈装备)/来源(投资策略/投资环境/羁绊档位)/实装版本/分类(消耗品/武装箱/邀请函/聘用书/秘典)。

        决策用途:拿到或看到道具时快速了解它是干什么的、只对谁生效、从哪来;
        选投资策略/环境时核对哪一条发这个道具。道具与可穿戴装备是两个体系:
        道具使用/开启后消失、不可穿戴。

        与 ``cw_equip_lookup`` 分工:本工具查道具;查可穿戴装备(进阶/特权/星徽/
        宝钻/改件)走 ``cw_equip_lookup``;查对局动态走 ``analyze_screen``。

        Returns:
            matches: 命中的道具条目。按查询词查的时候,查询词正好对上某件道具的名字或别名,列表里就只有正好对上的道具,名字里带着查询词的其他道具这时不在列表里。没有正好对上的,改按名字或别名来找:查询词里面带着某件道具的名字或别名,或者某件道具的名字或别名里面带着查询词,这件道具就算找到。只找到一件时,列表里就是这一件;找到多件时,找到的全部在列表里。条目的先后不代表哪个更接近查询词:按查询词查到多条时和 list_all 为 true 时,都照数据文件里的先后排。每项有:
                name: 道具名,照 BWIKI(玩家编辑站,不是官方数据)「装备一览」页的写法。名字里的圆点统一写成「•」。
                aliases: 这件道具的其他叫法,当查询词用能查到同一件道具。用这里的叫法去查,查到的条目的道具名和查询词不一样,那是同一件道具。空列表表示这件道具没有登记别名。
                category: 道具的类别。能取的值,就是 list_all 为 true 时 category 参数能填的那几个值。
                effect: 道具的效果文字,照抄 BWIKI 上这件道具自己的页面和「装备一览」页。官方数据里没有道具的说明文字。文字里的换行是页面原来的分行。null 表示公开渠道没有给出这件道具的效果文字,不代表这件道具没有效果。
                scope: 道具的作用范围,只分三类。这个分类分得粗:具体的使用条件要看 effect。
                sources: 这件道具从哪里来,一条写一个来路。来路写的是发它的投资策略或投资环境,或者是发它的羁绊和档位。按官方攻略广场 4.7 版本的配置登记。投资策略和投资环境的名字,可以拿去用 cw_invest_lookup 查那一条。空列表表示没查到它从哪里来,不是它没有来源。
                version_added: 这件道具是哪个游戏版本加进来的。空字符串表示没查到是哪个版本。
        """
        return lookup_cw_item(query, category, list_all)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title='查询货币战争投资策略与投资环境'))
    def cw_invest_lookup(
        query: Annotated[str, Field(
            description='查询词:①名字精确(如「特战资金」「火药味」;同名重条全部返回,靠 id 区分);'
                        '②名称子串模糊(多命中返回全部条目);list_all=true 时忽略本参数')] = '',
        kind_cn: Annotated[str | None, Field(
            description='种类过滤:投资策略/投资环境;list_all 必填(list_all=true 需要至少一个过滤)')] = None,
        list_all: Annotated[bool, Field(
            description='true=忽略 query,按种类过滤返回全量(两域条目多,务必带过滤);需提供 kind_cn;默认 false')] = False,
    ) -> CwInvestLookupOut:
        """观察类(只读;数据来自本地的投资策略与投资环境数据文件,不联网,也不读游戏画面;不需要登录与游戏在线)。按名字查货币战争投资条目的静态定义——投资策略(对局中三选一、可刷新)与投资环境(在固定节点三选一;实际对局里见到的是开局那一次,在第一个节点之前)的名字/官方数字 id/官方效果全文;投资策略另带稀有度。

        决策用途:投资策略/环境三选一时对比候选项的效果原文;核对道具来源
        (``cw_item_lookup`` 的 sources 字段写的就是投资策略/环境「名」,可用本
        工具对回去)。

        与 ``cw_spot_light_lookup``/``cw_item_lookup`` 分工:本工具查投资策略与
        投资环境;查主角光环走 ``cw_spot_light_lookup``;查投资策略/环境发放的
        道具本体(消耗品等)走 ``cw_item_lookup``。

        Returns:
            按查询词查的时候(list_all 为 false):投资策略和投资环境一起找,列表里两种都可能有。
                matches: 命中的投资条目。查询词正好对上某一条的名字时,列表里就是名字正好对上的条目。名字里只是带着查询词的其他条目,这时不在列表里。没有正好对上的,改按包含关系找:某一条的名字里带着查询词,或者查询词里带着某一条的名字,这一条就算找到,找到的全部在列表里。同一个名字下有好几条的时候(投资环境「群攻概念股」就是这样,有两条),不管按哪种办法找,这几条要么都在列表里,要么都不在。它们是不同的条目,不是重复返回,靠 id 和 effect 分辨。条目的先后不代表哪个更接近查询词:投资策略排在投资环境前面,同一种里照数据文件里的先后。每项有:
                    kind: 这一条是投资策略还是投资环境,只有这两个值。
                    id: 这一条的官方数字 id。游戏版本更新、数据文件重新生成以后,同一条的 id 不变。同一个名字下有几条时,靠它分辨。
                    name: 这一条的名字。写法是统一过的:圆点写成「·」,冒号和逗号用半角,名字里不带空格。从游戏画面读到的名字,写法可能和这里不一样。要再查这一条,把这里的 name 原样当查询词传。
                    rarity: 稀有度。三个值从高到低是棱彩、金、银。投资环境的这一项恒为空字符串。空字符串不是没查到,只是投资环境本来就没有稀有度。
                    effect: 这一条的效果文字,来自官方配置,排版用的标签已经去掉。

            list_all 为 true 的时候:只列一种的全部条目。
                matches: kind_cn 指定的那一种的全部条目,照数据文件里的先后排。每项的各个字段同上面,其中 kind 全是 kind_cn 指定的那一种。
        """
        return lookup_cw_invest(query, kind_cn, list_all)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title='查询货币战争主角光环'))
    def cw_spot_light_lookup(
        query: Annotated[str, Field(
            description='查询词:①光环名精确(如「蚁群效应」「从师」);②名称子串模糊(多命中返回全部条目,'
                        '如「收藏家」命中三条);list_all=true 时忽略本参数')] = '',
        list_all: Annotated[bool, Field(
            description='true=忽略 query 列全量(数据量小,无需过滤);默认 false')] = False,
    ) -> CwSpotLightLookupOut:
        """观察类(只读;数据来自本地的主角光环数据文件,不联网,也不读游戏画面;不需要登录与游戏在线)。按名字查货币战争主角光环的静态定义——名字/数字 id/官方效果全文(desc)/官方标签(tags)/适配角色(suitable_roles)。主角光环 = 首领战前为主角选定的全局增强。

        决策用途:主角光环节点上对比候选光环。

        与 ``cw_char_lookup`` 分工:本工具查主角光环(全局增强);查角色自身的
        角色赋能走 ``cw_char_lookup`` 的 skills 字段。

        Returns:
            matches: 命中的主角光环条目。按查询词查的时候,查询词正好对上某条光环的名字,列表里就是名字正好对上的这一条;名字里只是带着查询词的其他光环,这时不在列表里。没有正好对上的,改按包含关系找:某条光环的名字里带着查询词,或者查询词里带着某条光环的名字,这条光环就算找到,找到的全部在列表里。list_all 为 true 的时候,查询词不起作用,列表里是全部光环。条目的先后不代表哪个更接近查询词:两种查法都照数据文件里的先后排。每项有:
                id: 这条光环的官方数字 id。官方数据靠它认一条光环:同一条光环改了名字,id 不变。
                name: 光环的名字。写法是统一过的:圆点写成「·」,冒号和逗号用半角,名字里不带空格。analyze_screen 在主角光环选择画面给的两张候选光环卡的名字(aura_left、aura_right)就是这份名单里的写法,原样当查询词传,正好对上这一条。再拿名字当查询词时要原样传:圆点写成别的样子,或者名字里多出空格,都对不上想查的这一条,却可能查到名字相近的另一条光环,状态同样是查到了。画面上的名字对不上这份名单时,analyze_screen 给的是从画面读出来的原样名,可能带着读错的字;拿它查不到,不代表数据里没有这条光环。
                desc: 光环的效果文字,来自官方配置,排版用的标签已经去掉,文字里的换行是官方原文的分行。有 5 条是例外:星狩誓言、从师、连携追击、四维狂潮、救世主。它们的效果文字是接起来的一句:官方原文止于一个全角冒号(连冒号),冒号后面接的正文是人工登记的,逐字抄自玩家编辑站 BWIKI 的「主角光环一览」页(不是官方页面);返回的文字里不标这条分界。别的光环的效果文字整句都是官方原文,句子里出现冒号也是。这 5 条光环授予的羁绊不在羁绊数据里,它们的效果看这里的 desc;拿「连携追击」去 cw_trait_lookup 查,会查到流派羁绊「追击」,那是另一个羁绊。
                tags: 这条光环的官方标签,照官方的先后排。标签只是官方给的粗分类,具体效果和适用条件看 desc。标签不能当查询词,查询词只和光环名字比;要按标签找光环,用 list_all 取全部,再自己按 tags 挑。效果文字分两段的那 5 条,靠标签找不齐:救世主的官方标签是「羁绊」,不带「特殊羁绊」。
                suitable_roles: 官方给这条光环登记的适配角色。名字和 cw_char_lookup 里的角色名是同一份写法,可以原样拿去查角色。名单不是硬性限制:主角光环选择画面上,不在名单里的角色也能拖进主角槽、拿到这份光环;效果对谁起作用,看 desc 里写的条件。空列表表示官方没有给这条光环登记适配角色,不是数据缺失;效果文字里写着「该角色」的,光环照样戴在选定的主角身上。
        """
        return lookup_cw_spot_light(query, list_all)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title='查询货币战争敌方词缀'))
    def cw_affix_lookup(
        query: Annotated[str, Field(
            description='查询词:①词缀名精确(如「皮糙肉厚」「风之熄火」);②名称子串模糊(多命中返回全部条目,'
                        '如「熄火」命中所有名字带「熄火」的词缀);list_all=true 时忽略本参数')] = '',
        list_all: Annotated[bool, Field(
            description='true=忽略 query 列全量(数据量小,无需过滤);默认 false')] = False,
    ) -> CwAffixLookupOut:
        """观察类(只读;数据来自本地的词缀名单文件,不联网,也不读游戏画面;不需要登录与游戏在线)。按名字查货币战争敌方词缀的静态定义——词缀名与效果全文(游戏原文)。敌方词缀 = 对局中敌方携带的规则修正(锁某属性伤害/倒计时增减/行动增减速等),遭遇/首领节点备战时可读到。

        本工具查的词缀名单,本服务启动后只加载一次。本服务运行期间,对局里从画面上新采到的词缀会记进名单文件;但要等本服务重启以后,本工具才查得到它。

        决策用途:读简报/备战选项时查陌生词缀是干什么的、评估对当前阵容是克是利
        (克/利方向判断不在这张表,本表只给效果原文);投资策略「退化」与投资环境
        「敌后破坏」的效果是使词缀失效,可用本工具确认被失效词缀的原效果。

        与 ``cw_invest_lookup`` 分工:本工具查敌方词缀;查投资策略/环境走
        ``cw_invest_lookup``。

        Returns:
            matches: 命中的词缀条目。条目的先后不代表哪个更接近查询词:匹配到多条时按词缀名排序,list_all 为 true 时按名单文件里的先后。每项有:
                name: 词缀名,游戏里显示的写法。
                effect: 词缀的效果全文。文字有两种来源,返回时不逐条标明是哪一种:多数是程序运行时用文字识别从游戏画面上读到的,可能有个别字识别错;画面上没采到的,是人工从社区 wiki 转录的游戏原文(BWIKI「竞争对手一览」)补的。
        """
        return lookup_cw_affix(query, list_all)
