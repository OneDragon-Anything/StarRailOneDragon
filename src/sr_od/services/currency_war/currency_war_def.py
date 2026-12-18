"""货币战争数据域的类型定义(数据类与代码常量;不读任何数据文件)。

数据本体在 ``assets/game_data/cw_*/`` 下的 JSON 文件,读取与查询在 ``currency_war_service.py``。
本文件的内容从旧 data 模块原样搬运,名字与字段不变。
"""
from __future__ import annotations

from dataclasses import dataclass

# ===== 角色域(cw_character) =====

@dataclass(frozen=True)
class CharacterSkill:
    """单个货币战争角色技能(攻略广场官方镜像数据;生成器产物勿手编)。"""
    name: str                       # 技能名(官方 skills[].name;双技能角色的前后台两技能常同名,靠 front_back 区分)
    # "front"=前台技能 / "back"=后台技能:官方 skills[].front_back_type(Front/Back)映射,
    # 表示角色处于对应排时该技能生效。技能级没有 Common(官方只给 Front/Back 两值);
    # 词汇对齐 Character.position 的 front/back。
    front_back: str
    category_tags: tuple[str, ...]  # 该技能的官方分类标签(值域同 Character.category_tags;双技能角色两技能标签可不同)
    # 技能效果原文 = 官方 skill_stars[].desc。官方逐星级段(3 或 4 段)下发但原文一字不差
    # (生成器守卫:段间不一致即报错停手),故只存一份;原文不含属性数值。
    desc: str


@dataclass(frozen=True)
class Character:
    """单个货币战争角色(攻略广场官方镜像数据)。"""
    name: str                   # 规范名(= 官方 name 经 • → · 归一;= 模板目录名)
    cost: int                   # 费用(官方 rarity;值域 1/2/3/4/5/7;多档角色每档一条各自带 cost)
    position: str               # "front"(前台)/ "back"(后台)/ "common"(双排皆可,官方 Common:技能效果不绑定排)
    category_tags: tuple[str, ...]  # 官方技能分类多标签(值域:输出/辅助/治疗/护盾;取首技能标签组)
    factions: tuple[str, ...]   # 阵营羁绊(无则空)
    schools: tuple[str, ...]    # 流派羁绊(无则空)
    independent: str = ""       # 独立羁绊名(无则 "")
    source: str = ""            # 官方 id(plaza role_list[].id,保 str;对拍锚)
    # 专家顾问:初始不参与普通商店招募(fixed_pool 排除,概率模型 v 值同口径排除),
    # 对局中经投资环境/投资策略/专家邀请函三通道解锁后本局加入商店(机制依据 =
    # docs/game/currency_war/research/economy.md §1)。名单权威 = plaza is_expert
    # 字段(v4.7 名单 63 条全 False,专家机制空转维持现状,空集下闭集闸 = 拒绝
    # 一切专家写入)。解锁写端 = cw_gain_chain(env/strategy advisor 道 + 装备
    # 通道),状态 = GameState.unlocked_experts,池消费 = cw_pool。
    is_expert: bool = False
    # 官方隐藏态:数据保留但剔出玩家可见列表——牌池排除锚(数据层查询不过滤,
    # 购买/概率语义消费方过滤;v4.7 仅丹恒·腾荒 = 饮月绑定随从)。
    is_hide: bool = False
    # 技能块(官方 skills[] 镜像,官方顺序;每档各带——同名多档全同由生成器守卫保证)。
    # 纯角色恒非空;默认空只为构造兼容(系统单位走 SystemUnit,不经本类)。
    skills: tuple[CharacterSkill, ...] = ()

    def position_pref(self) -> str:
        """部署站位偏好 → "front"/"back"(common 默认 back,可被阵容层 char_positions 覆盖)。

        common(官方 Common=双排皆可)默认 back 是**无知识时的安全兜底**(后排不挨打、
        不占前排保证位),非游戏定义——游戏对 Common 本就没有排定义。排差异来自阵容
        机制面(受击方向/前后台强度分配/装备排绑定/巡海后台供增益类),有机制证据时
        经 Comp.char_positions 覆盖。"""
        if self.position == "front":
            return "front"
        return "back"   # back / common → back


@dataclass(frozen=True)
class SystemUnit:
    """系统单位 = 游戏给出的非购买单位,来源两类(见 source):投资策略/投资环境发放的召唤单位(佩佩族、狸猫系),
    和本局奇遇的奇遇伙伴。

    官方无类名(效果文本直呼其名)。两类共同:非购买(查询工具一律报作 0 费)/在后排/无羁绊。
    投资召唤单位:恒占布局最右格、不可拖动、不可卖、不占部署名额。奇遇伙伴:不恒最右(见 rightmost),
    上场占一个部署位、不能拖到前排或备战席(杨叔实拍),能不能卖没有实测记录。依据:
    skills/sr-od-currency-war/references/screens/货币战争-备战.md「系统单位最右」一条(投资召唤单位放后排最右、不可拖动、
    不占部署名额;奇遇伙伴不能拖到前排或备战席);docs/game/currency_war/research/board_structure.md「召唤类伙伴单位占部署位」一条
    (奇遇伙伴占部署位、卖出未测);「不可卖」见 application/currency_war/strategies/impl/mandate_v1/statefn/predicates.py 的
    ``is_unsellable_system_unit`` 说明。
    """
    name: str    # 规范名 = 模板目录名 = SYSTEM_UNIT_ROSTER 成员名
    source: str  # 溯源,照登记原文给,写法不统一(投资召唤单位多带 live: 前缀,是实机采集的来源;奇遇伙伴多直接写「奇遇伙伴」)
    # 恒最右布局旗(参与 check_system_unit_layout 布局自检的成员过滤):
    # 投资/策略召唤族(佩佩/狸猫系)实机恒占布局最右格,自检据此判「选错档」;
    # 奇遇伙伴不恒最右(实拍:伙伴居扩展档倒数第二格、右邻格留空待后续到场)
    # → False 免自检(其右格中心比对会对伙伴误报布局冲突)。仅影响布局
    # 自检参与面,不改卖出资格/后台固定等其余系统单位语义。
    rightmost: bool = True


# ===== BWIKI 数值层(cw_character/bwiki_chars.json) =====

@dataclass(frozen=True)
class BwikiSkill:
    """货币战争里的一条具体技能(BWIKI 页面原文;数字为 BWIKI 口径)。"""
    name: str        # 技能名(页面 |名称=;空串=BWIKI 未填名)
    tag: str         # 标签(页面 |标签=:战技/终结技/天赋…)
    situation: str   # 状况行(页面 |状况=:触发条件;空串=无)
    desc: str        # 效果原文(富文本剥净;逐星数值写在百分号串里,如 72%/90%/130%/202% 对应 1-4 星)


@dataclass(frozen=True)
class BwikiSide:
    """一侧(前台或后台)的技能组;未填组不产出。"""
    title: str                       # 前台/后台
    skills: tuple[BwikiSkill, ...]   # 该侧技能条(页面顺序)


@dataclass(frozen=True)
class BwikiChar:
    """单个货币战争角色单个费用档的 BWIKI 数值块(join 键 = (name, cost) 对齐角色注册表)。"""
    name: str                      # 规范名
    cost: int                      # 费用档(对齐 Character.cost)
    sides: tuple[BwikiSide, ...]   # 已填组(页面顺序)
    eidolons: tuple[str, ...]      # 货币战争星魂 1-6 原文(顺序=序号;空元组=页面未填)
    light_cone_name: str           # 专属光锥名;空串=未填/无
    light_cone_desc: str           # 专属光锥效果原文(逐星百分串);空串=未填/无
    stats: tuple[tuple[str, str], ...]  # 逐星属性 (属性名, 逐星值串)(页面 |逐星属性=;顺序=页面)
    page: str                      # BWIKI 页面名(溯源)


# ===== 装备域(cw_equipment) =====

@dataclass(frozen=True)
class Equipment:
    """单件装备。"""
    name: str           # 规范名(• 统一 ·)
    category: str  # 官方分类名直落:进阶装备/特权装备/星徽/餐品改件/列车改件/宝钻/固有装备;合成材料按官方类别名(简易装备/钻石/?),BWIKI 条目按其写的类型
    effect: str         # 效果纯文本(desc 剥富文本标签;\n 为字面换行)
    stacking: bool      # 效果可叠加(「可叠加/叠加N层」→True;文本推断,实机抽检另账)
    source: str = ""    # 来处:官方数字 id / bwiki:<页面名> / 空 = 手工登记
    recipes: tuple[tuple[str, ...], ...] = ()   # 官方合成路线(材料名组),多路线全收;空 = 该条无 compose(特权/固有等)
    props: tuple[tuple[str, str], ...] = ()     # 结构化基础属性 (属性名, 数值) —— plaza properties 直取
    basic_names: tuple[str, ...] = ()           # 基础名称;名录与规则 = service 的 equip_basic_names 视图(equip_basic_names.json)
    aliases: tuple[str, ...] = ()  # 别名,查询时可代替装备名(get_equip 认);别名登记在 equip_extra.json 的 aliases 键
    template: str = ""                          # 认这件装备用的图标模板名(assets/template/cw_equip 里文件名去掉后缀);两条共用一张图时相同,识别按角标分


@dataclass(frozen=True)
class ExtraEquip:
    """手工登记的一件装备。"""
    name: str
    """装备名,写法和官方条目一致。"""
    category: str
    """类别。官方类别表里没有的类别(如骇客改件)只在这里和基础名称名录里出现。"""
    evidence: str
    """出处,一句话。"""


@dataclass(frozen=True)
class EquipBasicName:
    """一个基础名称(名录里的一条)。"""
    name: str
    """基础名称。类别就是游戏里的类别名;形态用游戏里的叫法。"""
    kind: str
    """``BASIC_NAME_CATEGORY`` = 类别;``BASIC_NAME_FORM`` = 形态。"""
    badge: str = ''
    """图标右下角标出它的角标名(= 识别层报的角标名,角标图在 ``assets/template/cw_equip_corner/``);图标上没有角标 = 空。"""
    how: str = ''
    """图标上怎么认出来(一句话,给人看)。"""


@dataclass(frozen=True)
class EquipmentWearRule:
    """单件装备的结构化穿戴规则(值全部游戏定义,零自由参数)。"""
    name: str
    """装备规范名(= 注册表 EQUIPMENTS 键)。"""
    predicate: str
    """穿戴前置类型(现役单一值 = ``WEAR_PREREQ_EMPTY_SLOTS``)。"""
    prose_ref: str
    """名字作对拍键 → 注册表同名键(effect 原文含前置措辞,对拍义务载体)。"""


# 装备类别名:注册表 ``Equipment.category`` 的全部取值。代码里按类别取装备时引这里的常量,不写字面量。
# 类别名从哪来、谁能定,见开发 skill ``sr-od-dev-currency-war`` 的 equipment-definition 文档 §3.4:官方类别表里有的用官方的名字;
# 官方表里没有的由负责人定。换赛季类别名变了,先改这里——测试守住「这里的常量 = 注册表里出现过的全部类别」,漏改、多改都会红。

CAT_SIMPLE_EQUIP: str = '简易装备'
"""合成材料(官方写在材料条目上的类别名)。"""
CAT_ADVANCED_EQUIP: str = '进阶装备'
CAT_PRIVILEGE_EQUIP: str = '特权装备'
CAT_STAR_BADGE: str = '星徽'
CAT_DISH_MOD: str = '餐品改件'
CAT_TRAIN_MOD: str = '列车改件'
CAT_HACKER_MOD: str = '骇客改件'
"""官方类别表里没有的类别,名字由负责人定。"""
CAT_DIAMOND: str = '钻石'
"""红钻、蓝钻;合成材料(官方写在材料条目上的类别名)。"""
CAT_TREASURE: str = '宝钻'
CAT_INHERENT_EQUIP: str = '固有装备'
CAT_UNKNOWN: str = '?'
"""只有垃圾袋一件;「?」是官方数据里原样填的类别名。"""

EQUIP_CATEGORIES: frozenset[str] = frozenset({
    CAT_SIMPLE_EQUIP, CAT_ADVANCED_EQUIP, CAT_PRIVILEGE_EQUIP, CAT_STAR_BADGE,
    CAT_DISH_MOD, CAT_TRAIN_MOD, CAT_HACKER_MOD, CAT_DIAMOND, CAT_TREASURE,
    CAT_INHERENT_EQUIP, CAT_UNKNOWN,
})
"""全部类别名(= 注册表里出现过的 ``Equipment.category``)。"""

EQUIP_TOOL_CATEGORY: str = '工具'
"""注册表装备分类学里的「工具」类名(不可 drag 穿戴,只能拖到装备/角色上
消耗使用)。消费 = kernel 判据面(cw_equip_wear_plan 穿戴候选过滤等);
禁再写本地平行定义。

[v4.7 待裁] v4.7 官方 7 类(进阶装备/特权装备/星徽/餐品改件/列车改件/
宝钻/固有装备)无「工具」类,旧工具 7 件全部不在官方名单——本常量判据
失效。暂保留旧值防断裂消费面(cw_equip_env / cw_equip_wear_plan /
cw_gain_chain / cw_investments / mandate.py);实机确认 v4.7 消耗品形态
后重裁迁移。"""


CONSUMABLE_EQUIP_CATEGORIES: frozenset[str] = frozenset(
    {EQUIP_TOOL_CATEGORY, '特殊'})
"""消耗品类别判据单一源(「工具」= ``EQUIP_TOOL_CATEGORY`` 常量引名,
零第二字面量;「特殊」字面只在此写一次)。口径出处 = 右侧装备栏读数里
「装备 + 消耗品混排」的分类:类别落在本集合里的算消耗品,其余算装备。
消费 = kernel 判据面(空仓经验条件谓词的「消耗品除外」豁免);禁再写本地平行定义。

[v4.7 待裁] 官方 7 类无「工具」「特殊」类(旧工具 7 件不在官方名单;宝钻
1 件单列且可穿戴非消耗品)——两键判据失效。暂保留旧值防断裂消费面
(同 EQUIP_TOOL_CATEGORY 消费面);实机确认 v4.7 消耗品形态后重裁迁移。"""

BASIC_NAME_CATEGORY: str = 'category'
BASIC_NAME_FORM: str = 'form'

# ===== 羁绊域(cw_trait) =====

@dataclass(frozen=True)
class TraitLayer:
    """羁绊分层效果条目(档位序号与品质对齐官方 layers[])。"""
    layer: int        # 激活所需人数/计数档
    quality: int      # 官方档品质(0 铜 / 1 银 / 2 金 / 3 彩 / 4 独立;变体档为 0)
    trait_desc: str   # 分层效果全文(富文本与属性图标已还原为纯文本)


@dataclass(frozen=True)
class TraitVariant:
    """局内随机多套规则羁绊的单套规则定义(如幻月游戏的愿力/经验/唱名)。"""
    name: str                       # 规则名称(如「幻月游戏·愿力」)
    simple_desc: str                # 该套规则总述
    layers: tuple[TraitLayer, ...]  # 该套规则逐档效果(layer 升序)
    remarks: tuple[str, ...] = ()   # 该套规则补充说明


@dataclass(frozen=True)
class Trait:
    """单个羁绊条目(生成器产物,勿手编)。"""
    trait_id: str                       # 官方 trait_id(稳定机器键:跨版本 diff/对拍/资产映射)
    trait_name: str                     # 官方 trait_name(消费侧标签键型)
    trait_type: int                     # 官方 trait_type:0 阵营 / 1 流派 / 2 独立
    layers: tuple[TraitLayer, ...]      # 逐档效果(layer 升序,档位对齐官方骨架)
    members: tuple[str, ...]            # 成员角色规范名(官方 role_ids 经角色注册表翻译;同名多档合并)
    simple_desc: str                    # 总效果描述
    trait_icon: str                     # 官方 trait_icon URL
    count_mode: str = "TOTAL"           # 激活档位的判法:TOTAL=人数到门槛就亮 / STAR3=只数 3 星单位 / EXACT=人数恰好等于门槛才亮
    remarks: tuple[str, ...] = ()       # 补充说明(角色独立效果、内置实体与术语机制等)
    variants: tuple[TraitVariant, ...] = ()  # 局内随机多套规则(仅多规则羁绊非空)
    desc_source: str = "plaza"          # 文案来源:bwiki / miyoushe_wiki / plaza

    @property
    def tiers(self) -> tuple[int, ...]:
        """激活阈值投影(官方 layers[].layer;兼容既有激活判定消费键型)。"""
        return tuple(layer.layer for layer in self.layers)


# ===== 投资域(cw_invest) =====

@dataclass(frozen=True)
class PlazaAugment:
    """投资策略 base 条目(局内 3 选 1,可刷新)。"""
    id: str      # plaza 稳定 id(fight_augment_list.id)
    name: str    # canon 归一名(注册表键)
    rarity: str  # 棱彩/金/银(quality 3/2/1)
    effect: str  # 官方效果全文


@dataclass(frozen=True)
class PlazaPortal:
    """投资环境 base 条目(固定节点三选一;实机记录里是位面 1 开场、1-1 开局前弹一次,之后局中的事件节点只弹投资策略)。"""
    id: str
    name: str
    effect: str


# ===== 道具域(cw_item) =====

@dataclass(frozen=True)
class Item:
    """单件道具(效果原文 = BWIKI 词条口径;来源 = 官方攻略广场 v4.7 配置口径)。"""
    name: str                 # 规范名(照 BWIKI「装备一览」页逐字;圆点 = 字符 • U+2022)
    aliases: tuple[str, ...]  # 另一种写法(羁绊页/词条页写法不一致时双收;仅登记有出处的,不自造)
    category: str             # 分类全集:消耗品/武装箱/邀请函/聘用书/秘典
    effect: str | None        # 效果原文(BWIKI 逐字;\n 为词条页原分行;None = 公开渠道未给出)
    scope: str                # 作用范围全集:通用/仅【开拓银轨】角色(名带「开拓•」)/仅阿哈装备(名带「阿哈•」)
    sources: tuple[str, ...]  # 来源描述(投资策略「名」/投资环境「名」/羁绊「千星商会」5 档;空 = 配置里查不到来源)
    version_added: str        # 实装版本(如 3.7/4.0/4.7;空 = 未查明)

# 道具类别名:注册表 ``Item.category`` 的全部取值。换赛季类别名变了,先改这里——
# 测试守住「这里的常量 = 注册表里出现过的全部类别」,漏改、多改都会红。
# 新类别名由负责人定;类别登错了判据就错,新增道具必须登记类别。

ITEM_CATEGORY_CONSUMABLE: str = '消耗品'
"""道具类别名:消耗品。用掉就没了、不能穿到角色身上,和装备一起摆在装备栏的材料带上。"""

ITEM_CATEGORIES: frozenset[str] = frozenset({
    ITEM_CATEGORY_CONSUMABLE, '武装箱', '邀请函', '聘用书', '秘典',
})
"""道具注册表 ``Item.category`` 的全部取值。"""


# ===== plaza 语料域(cw_plaza) =====

@dataclass(frozen=True)
class PlazaCarryCluster:
    """单个 carry 主C的实战聚类(base 事实层;判断语义在 kernel/cw_comps.py 手判层)。"""
    carry: str
    n_posts: int
    total_use: int                       # 被使用次数合计(可信度权重;头部帖才有计数)
    carry_star3_rate: float              # carry 终局 3 星率(客观频次,校准对拍用;不作星目标决策输入)
    traits: tuple[tuple[str, int], ...]      # Final 激活羁绊频次(核心+次要混排)
    units: tuple[tuple[str, int], ...]       # 常驻角色频次(不含 carry)
    carry_equips: tuple[tuple[str, int], ...]  # carry 装备频次(Final 目标套装)
    augs: tuple[tuple[str, int], ...]        # 投资策略实选频次(两轮合并)
    labels: tuple[tuple[str, int], ...]      # 节奏标签(5/6/7级搜牌/速升8/9)
    portals: tuple[tuple[str, int], ...]     # 投资环境偏好


# ===== 主角光环域(cw_spot_light) =====

@dataclass(frozen=True)
class SpotLight:
    """主角光环 base 条目(官方口径镜像;生成器产物,勿手编)。"""
    id: str               # plaza 稳定 id(spot_light_list.id)
    name: str             # canon 归一名
    desc: str             # 官方效果全文(去富文本);特殊羁绊授予型 5 条冒号后为社区 wiki 转录
    tags: tuple[str, ...] # 官方标签名元组(官方序)
    suitable_roles: tuple[str, ...]  # 官方登记的适配角色规范名;空 = 官方没给这条光环登记适配角色(效果文字里照样可能写「该角色」,名单也不是硬性限制)


# ===== 词缀穿戴语义(cw_enemy/affix_wear_semantics.json) =====

@dataclass(frozen=True)
class AffixWearSemantics:
    """单条词缀的结构化穿戴语义(值全部游戏定义,零自由参数)。"""
    name: str
    """词缀名(= 散文注册表 affix_effects 视图的键)。"""
    wear_predicate: tuple[str, int] | None
    """穿戴条件谓词:(谓词类型, N)。现役类型单一值:
    ``min_worn_per_char`` = 每个角色至少穿 N 件装备,否则吃罚(软弱无力
    「没有穿戴3件装备的角色…伤害为80%」→ ('min_worn_per_char', 3))。
    None = 无穿戴件数谓词(如额外打击按空栏结算,不构成本层谓词)。"""
    penalty_side: str
    """罚则方向:'output' 输出侧(伤害衰减)| 'damage_taken' 承伤侧。
    承伤侧族不入分配优先层(分配罚只与集中度相关的层不管承伤罚:
    承伤罚只与总空槽数相关,与分配集中度无关)。"""
    penalty_value: float
    """罚值(游戏定义):输出侧 = 罚后伤害乘数(0.8 = 伤害×80%);
    承伤侧 = 单位罚值(0.08 = 每空栏额外 8% 真实伤害)。"""
    prose_ref: str
    """词缀名作对拍键 → 散文注册表同名词缀键(对拍义务载体;行号不稳故用名字匹配)。"""

WEAR_PREREQ_EMPTY_SLOTS: str = 'empty_slots_only'
"""穿戴前置类型:「需要空装备栏才能装备」族(注册表 随便骰子/随便骰子·特权 effect
原文,v4.7 注册表恰 2 处)。判定读法空间 =「全空 vs ≥2 空槽」(「≥1 空槽」读法
已被实机实证排除:2 件在身 + 1 空槽拖骰子被拒);两读法已定案前消费端取
最保守「身上有任意件即拒」——两读法下有件均拒,保守缺省无需先行定案;
已定案义务 = 实机被动采集(区分样本:1 件在身 = 2 空槽被拒 →「全空」;
可穿 →「≥2 空槽」)。"""
