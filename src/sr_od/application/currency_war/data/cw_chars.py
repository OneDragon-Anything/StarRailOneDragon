"""货币战争 角色域注册表(Character + SYSTEM_UNITS;meta 层)。

**来源**:纯角色 = 攻略广场 game/config API role_list 官方镜像(63 条,含同名多档;
重生成与版本更新工序 = ``skills/sr-od-dev-currency-war/references/version-update.md``);
系统单位 = 实机采集人工登记(官方无数据)。

**库形态**(为什么建模):核心实体(角色/阵营/策略/环境/装备)应是**正规 model 类 +
注册表**(可查询、可校验、有类型关系),而非字符串散落各处。本模块是角色域:
- ``Character``:单角色(费用/站位/分类标签/阵营/流派/独立羁绊/专家/隐藏标记/技能块)。
- ``CharacterSkill``:单条技能(技能名/前台后台/分类标签/效果原文)——挂在
  ``Character.skills``,官方 ``role_list[].skills`` 镜像;原文只讲技能是干什么的、
  不含属性数值(属性数值游戏内角色详情面板才有,注册表不承载)。
- ``CHARACTERS``:官方镜像 tuple(63 条)——角色规范名单一真相源;键唯一性不成立
  (星神★阿哈 4/5/7 三档同名),按名查一律走 ``get_char``(多档返起始档,可指名取档)。
- ``SYSTEM_UNITS``:系统单位 dict(16 条,键=name)——游戏系统赠送的非购买单位
  与奇遇伙伴,与纯角色分型(命名依据见 SYSTEM_UNITS 段注)。
- ``ALL_UNITS`` / ``ALL_UNIT_NAMES``:虚拟并集(实例 63+16=79;名字集合 77 名
  ——多档同名在名字侧去重)——遍历全部单位与反扫词表等消费点统一走它,
  零拼接。

**牌池口径**:is_hide=True = 官方隐藏态(v4.7 仅丹恒·腾荒 = 饮月绑定随从,依据
``docs/game/currency_war/research/v47_tenghuang_binding.md``),剔出玩家可见列表。
**数据层查询函数(chars_by_cost 等)不过滤 is_hide**;牌池排除由购买/概率语义的
消费方执行——固定牌池/商店概率/费段统计各自过滤,效果发放与 sim 镜像保持全量。

**规范名原则**:OCR/char_id/COMP_LIBRARY.core_chars/config.character_priority
都用规范名(非粉丝昵称);规范名 = 官方 name 经 U+2022(•)→U+00B7(·)归一
(归一单一源 = gen_plaza_chars.py canon())= 模板目录名 = roster 成员名。
"""
from __future__ import annotations

from dataclasses import dataclass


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
    # 购买/概率语义消费方过滤;v4.7 仅丹恒·腾荒 = 饮月绑定随从,依据 =
    # docs/game/currency_war/research/v47_tenghuang_binding.md)。
    is_hide: bool = False
    # 技能块(官方 skills[] 镜像,官方顺序;每档各带——同名多档全同由生成器守卫保证)。
    # 纯角色恒非空;默认空只为构造兼容(系统单位走 SystemUnit,不经本类)。
    skills: tuple[CharacterSkill, ...] = ()

    def position_pref(self) -> str:
        """部署站位偏好 → "front"/"back"(common 默认 back,可被阵容层 char_positions 覆盖)。

        common(官方 Common=双排皆可)默认 back 是**无知识时的安全兜底**(后排不挨打、
        不占前排保证位),非游戏定义——游戏对 Common 本就没有排定义。排差异来自阵容
        机制面(受击方向/前后台强度分配/装备排绑定/巡海后台供增益类),有机制证据时
        经 Comp.char_positions 覆盖(2026-11-04 全量审查 17 名终局 Common 成员:
        仅绯英实证前排需覆盖,万敌/爻光/知更鸟三例既有覆盖维持,其余默认即实证)。"""
        if self.position == "front":
            return "front"
        return "back"   # back / common → back


def _ch(
    name: str,
    cost: int,
    position: str,
    category_tags: tuple[str, ...],
    factions: tuple[str, ...] = (),
    schools: tuple[str, ...] = (),
    independent: str = "",
    source: str = "",
    is_expert: bool = False,
    is_hide: bool = False,
    skills: tuple[CharacterSkill, ...] = (),
) -> Character:
    """构造助手(官方段条目文本形态;参数序 = 生成器产段契约,勿改序)。"""
    return Character(
        name=name, cost=cost, position=position, category_tags=category_tags,
        factions=factions, schools=schools, independent=independent,
        source=source, is_expert=is_expert, is_hide=is_hide, skills=skills,
    )


def _sk(
    name: str,
    front_back: str,
    category_tags: tuple[str, ...],
    desc: str,
) -> CharacterSkill:
    """技能构造助手(官方段条目内 skills=(...) 的行形态;参数序 = 生成器产段契约,勿改序)。"""
    return CharacterSkill(
        name=name, front_back=front_back, category_tags=category_tags, desc=desc,
    )


# === 官方段(生成器产,勿手改;重写入口 gen_plaza_chars.py) ===
# 数据源:攻略广场 game/config API role_list(63 条);名字已归一(U+2022→U+00B7);
# _ch 参数序 = 工厂签名;is_hide 条目语义见行内注;每条 skills=(...) 技能块(每技能
# 一行 _sk,各星级段原文相同只存一份)。版本更新:重跑生成器产
# registry_chars_v<版本>.py 片段,按本标记整段替换条目。
CHARACTERS: tuple[Character, ...] = (
    _ch('瓦尔特', 1, 'common', ('输出', '辅助'), factions=('开拓银轨',), schools=('群攻',), source='100402', skills=(
        _sk('引力黑洞', 'front', ('输出', '辅助'), '战技攻击敌方全体并有概率减速；攻击减速敌人时，对所有处于减速状态的敌人造成附加伤害。'),
        _sk('引力黑洞', 'back', ('输出', '辅助'), '行动时施放战技攻击敌方全体并有概率减速；攻击减速敌人时，对所有处于减速状态的敌人造成附加伤害。'),
    )),
    _ch('卡芙卡', 5, 'front', ('输出', '辅助'), factions=('星核猎手',), schools=('持续伤害',), source='100502', skills=(
        _sk('言灵缚', 'front', ('输出', '辅助'), '追击将攻击敌方全体并结算持续伤害。进入战斗后心控敌方目标，使其攻击其他敌人。'),
    )),
    _ch('希露瓦', 4, 'front', ('输出',), factions=('少女乐队',), schools=('持续伤害',), source='110302', skills=(
        _sk('电流相生', 'front', ('输出',), '战技可施放更多落雷，使敌人陷入可叠加的持续伤害，并使下次战技落雷数量提高。终结技可结算敌方全体的持续伤害。'),
    )),
    _ch('娜塔莎', 2, 'back', ('治疗', '输出'), factions=('星间旅人',), schools=('持续伤害', '治疗'), source='110502', skills=(
        _sk('妙手回春', 'back', ('治疗', '输出'), '行动时普攻敌人并施加裂伤，满能量时施放终结技治疗我方前台。可自动治疗生命值较低的队友。'),
    )),
    _ch('克拉拉', 5, 'common', ('输出',), factions=('星间旅人',), schools=('反击',), independent='机心巧匠', source='110702', skills=(
        _sk('改装大师', 'front', ('输出',), '可对史瓦罗进行多种方向的强化改装，每次改装都可以提高自身伤害。组装属于你的史瓦罗吧！'),
        _sk('改装大师', 'back', ('输出', '辅助'), '行动时发射导弹攻击敌方全体，满能量后施放终结技，我方前台受击后反击。可对史瓦罗进行多种方向的强化改装，并提高自身伤害，组装属于你的史瓦罗吧！'),
    )),
    _ch('托帕&账账', 1, 'common', ('输出', '辅助'), factions=('千星商会',), schools=('追击',), source='111202', skills=(
        _sk('债务追缴', 'front', ('输出', '辅助'), '终结技强化账账，使其攻击相邻目标。【负债证明】使敌人受到的伤害提高。'),
        _sk('债务追缴', 'back', ('输出', '辅助'), '行动时施放战技攻击敌人与相邻目标。战斗开始时召唤账账，账账行动时额外发动追加攻击。【负债证明】使敌人受到的伤害提高。'),
    )),
    _ch('罗刹', 3, 'common', ('治疗', '辅助'), factions=('星间旅人',), schools=('治疗',), source='120302', skills=(
        _sk('白花不凋', 'front', ('治疗', '辅助'), '可多次自动治疗低血量队友。天赋的结界展开后永久存在，并额外让我方小队造成的伤害提高。'),
        _sk('白花不凋', 'back', ('治疗', '辅助'), '开启治疗结界，使我方前台攻击后回复生命值。战技治疗前台单体并积攒【白花之芽】，可自动治疗低血量目标。'),
    )),
    _ch('景元', 1, 'common', ('输出',), factions=('云上五骁',), schools=('召唤',), source='120402', skills=(
        _sk('千军一击', 'front', ('输出',), '战技、终结技与我方召唤物行动额外增加【神君】攻击段数。【神君】行动时使景元行动提前。'),
        _sk('千军一击', 'back', ('输出',), '【神君】的段数叠加上限和叠加速度提升，且行动时会使景元行动提前。'),
    )),
    _ch('刃', 4, 'common', ('输出',), factions=('云上五骁',), schools=('反击',), source='120502', skills=(
        _sk('不死身', 'front', ('输出',), '刃在陷入无法战斗状态时不会扣除行动值，并强化自身、立即回复生命且施放追加攻击。获得治疗或护盾时转为消耗自身生命值。'),
        _sk('不死身', 'back', ('输出',), '我方前台受到攻击或消耗生命值后，刃会消耗自身生命值以施放追加攻击。刃行动时施放强化普攻，生命值较低时会强化我方前台且施放终结技。'),
    )),
    _ch('符玄', 3, 'back', ('治疗', '辅助'), factions=('小小巨人',), schools=('反击', '守护'), source='120802', skills=(
        _sk('穷观妙算', 'back', ('治疗', '辅助'), '前台角色分摊受到的伤害，并使我方小队获得增益。满能量时施放终结技攻击敌人并获得充能，以自动治疗生命值较低的队友。提高护盾强度可恢复更多能量。'),
    )),
    _ch('桂乃芬', 1, 'common', ('辅助', '输出'), factions=('仙舟舰队',), schools=('持续伤害',), source='121002', skills=(
        _sk('满堂彩', 'front', ('辅助', '输出'), '战技对目标及相邻敌人造成多段伤害；攻击后有概率施加可叠加的灼烧，并提高小队攻击力。'),
        _sk('满堂彩', 'back', ('辅助', '输出'), '行动时施放战技，战技额外造成多段伤害。攻击后使敌人陷入可叠加的灼烧，并提高我方小队攻击力。'),
    )),
    _ch('白露', 2, 'back', ('治疗',), factions=('云上五骁',), schools=('连击', '治疗'), source='121102', skills=(
        _sk('生生不息', 'back', ('治疗',), '行动时治疗我方前台，进入战斗后为前台附加【生息】，使其受到攻击后回复生命。可有限次治疗受到致命伤害的队友。'),
    )),
    _ch('镜流', 3, 'common', ('输出',), factions=('云上五骁',), schools=('连击',), source='121202', skills=(
        _sk('冷月剑仙', 'front', ('输出',), '强化战技有概率消耗全部充能造成额外伤害。随后重新【转魄】并恢复充能，且使我方小队伤害提高。'),
        _sk('冷月剑仙', 'back', ('输出',), '行动时施放强化战技，有概率消耗全部充能造成额外伤害。随后重新【转魄】并恢复充能，且使我方小队伤害提高。'),
    )),
    _ch('丹恒·饮月', 5, 'front', ('输出',), factions=('开拓银轨', '云上五骁'), independent='双龙吟', source='121302', skills=(
        _sk('龙生百相', 'front', ('输出',), '可在【召唤】、【连击】、【治疗】或【反击】中选择1个羁绊加入，并获得独特的角色赋能。战技可以无上限消耗战技点进行强化。'),
    )),
    _ch('雪衣', 5, 'front', ('输出', '辅助'), factions=('仙舟舰队',), schools=('击破',), source='121402', skills=(
        _sk('镣铐贯身', 'front', ('输出', '辅助'), '终结技可锁定倒计时与敌人的主动行动。我方小队攻击未削减韧性时也可充能雪衣的追击，并在成功削减时额外充能，追击造成更多段伤害。'),
    )),
    _ch('寒鸦', 4, 'back', ('辅助',), factions=('仙舟舰队',), schools=('连击',), source='121502', skills=(
        _sk('业报判罚', 'back', ('辅助',), '战技使敌人易伤，且在被攻击后额外受到伤害。终结技使目标获得【连击率】，并使我方小队速度与攻击力提高。'),
    )),
    _ch('藿藿', 4, 'back', ('治疗', '辅助'), factions=('小小巨人',), schools=('能量', '治疗'), source='121702', skills=(
        _sk('镇灵贴', 'back', ('治疗', '辅助'), '行动时对敌人施放战技，使其造成的伤害降低，且在被攻击后额外受到真实伤害。施放终结技可为小队恢复能量，并积攒充能以自动治疗低生命值队友。'),
    )),
    _ch('椒丘', 3, 'front', ('辅助', '输出'), factions=('仙舟舰队',), schools=('持续伤害',), source='121802', skills=(
        _sk('狐人策士', 'front', ('辅助', '输出'), '持有【烬煨】的敌人受到的持续伤害提高。结界持续期间，敌人回合开始时有概率额外触发持续伤害。'),
    )),
    _ch('飞霄', 3, 'front', ('输出',), factions=('仙舟舰队',), schools=('追击',), source='122002', skills=(
        _sk('百战天击', 'front', ('输出',), '提升自身星级或施放终结技后，可永久提升自身的【勋阶】以进化终结技。后台攻击也提供【飞黄】。'),
    )),
    _ch('云璃', 2, 'common', ('输出',), factions=('仙舟舰队',), schools=('反击',), source='122102', skills=(
        _sk('朱明工匠', 'front', ('输出',), '携带装备会使云璃变强，追加攻击造成额外的伤害。反击的伤害倍率提高。'),
        _sk('朱明工匠', 'back', ('输出', '辅助'), '我方队员携带装备时会造成更多伤害。我方攻击或受到攻击后为云璃恢复能量，终结技攻击敌人后获得充能以发动反击。'),
    )),
    _ch('灵砂', 1, 'common', ('治疗', '辅助'), factions=('仙舟舰队',), schools=('群攻', '治疗'), source='122202', skills=(
        _sk('浮元解厄，丹火扶伤', 'front', ('治疗', '辅助'), '进入战斗时召唤【浮元】，其可自动治疗生命值较低的队员。终结技使敌人陷入易伤。'),
        _sk('浮元解厄，丹火扶伤', 'back', ('治疗', '辅助'), '进入战斗时召唤【浮元】，其可自动治疗生命值较低的队员。灵砂行动时攻击敌人并使【浮元】行动提前，终结技使敌人陷入易伤。'),
    )),
    _ch('三月七', 1, 'back', ('辅助', '输出'), factions=('开拓银轨',), schools=('追击',), source='122402', skills=(
        _sk('拜师学艺', 'back', ('辅助', '输出'), '行动时施放强化普攻。进入战斗后使前台单体成为【师父】，基于三月七的后台强度为其提供增益。战斗后基于【师父】前台强度永久强化自身。'),
    )),
    _ch('忘归人', 1, 'common', ('辅助',), factions=('星间旅人',), schools=('击破',), source='122502', skills=(
        _sk('衔书布火', 'front', ('辅助',), '敌人受到的击破伤害提高，陷入弱点击破状态后更容易被击破。'),
        _sk('衔书布火', 'back', ('辅助',), '使我方小队获得无视弱点属性削韧，敌人陷入弱点击破状态后更容易被击破。行动时施放强化普攻攻击敌人。'),
    )),
    _ch('砂金', 4, 'common', ('护盾', '输出'), factions=('星间旅人',), schools=('追击', '守护'), source='130402', skills=(
        _sk('囚徒博弈', 'front', ('护盾', '输出'), '获得可攻击敌方全体的新追击，施放追加攻击或终结技可为该技能充能，砂金的幸运一击率越高充能越快。提供更多护盾并提高全队幸运一击率。'),
        _sk('囚徒博弈', 'back', ('护盾', '输出'), '获得可攻击敌方全体的新追击，施放追加攻击或终结技可为该技能充能，砂金的幸运一击率越高充能越快。提高全队幸运一击率且在行动时提供护盾。'),
    )),
    _ch('花火', 2, 'front', ('辅助',), factions=('小小巨人', '梦境交织'), schools=('欢愉',), source='130602', skills=(
        _sk('假面戏法', 'front', ('辅助',), '终结技额外使敌人受到的伤害提高，场上存在【阿哈时刻】时，还会额外获得笑点。'),
    )),
    _ch('黑天鹅', 1, 'back', ('输出', '辅助'), factions=('梦境交织',), schools=('持续伤害',), source='130702', skills=(
        _sk('奥迹涌现', 'back', ('输出', '辅助'), '行动时施放战技降低敌人防御，并可积攒充能以对敌人发动追加攻击，大幅提高【奥迹】层数。'),
    )),
    _ch('黄泉', 4, 'front', ('输出',), factions=('梦境交织',), schools=('群攻',), source='130802', skills=(
        _sk('归于虚无', 'front', ('输出',), '黄泉施放终结技时，每次攻击都有概率直接消灭目标。在升星时，获得更多的基础前台强度。'),
    )),
    _ch('知更鸟', 2, 'front', ('辅助',), factions=('少女乐队',), schools=('追击',), source='130902', skills=(
        _sk('协乐合颂', 'front', ('辅助',), '知更鸟终结技持续期间，我方攻击后可使其恢复能量，能量达到上限后还可加速【协奏】倒计时。'),
    )),
    _ch('流萤', 2, 'front', ('输出',), factions=('星核猎手',), schools=('击破',), source='131002', skills=(
        _sk('飞萤扑火，向死而生', 'front', ('输出',), '流萤的速度越高，基础削韧值越高。进战后永远处于「完全燃烧」状态，获得可攻击所有敌人的新终结技。'),
    )),
    _ch('星期日', 2, 'common', ('辅助',), factions=('幻月游戏', '开拓银轨'), schools=('连击',), source='131302', skills=(
        _sk('福泽恩赐', 'front', ('辅助',), '【蒙福者】的速度提高，同时我方小队暴击伤害提高。'),
        _sk('福泽恩赐', 'back', ('辅助',), '行动时，使前台单体立即行动。可为前台单体恢复能量，使其成为【蒙福者】。【蒙福者】的速度提高，同时我方小队暴击伤害提高。'),
    )),
    _ch('翡翠', 5, 'back', ('输出', '辅助'), factions=('千星商会',), schools=('群攻',), independent='黑市主理人', source='131402', skills=(
        _sk('货币战争', 'back', ('输出', '辅助'), '使前台成为【收债人】，攻击后为翡翠积攒充能以发动攻击。翡翠行动时攻击敌人，施放终结技可攻击全体敌人并强化追加攻击。'),
    )),
    _ch('波提欧', 1, 'front', ('输出',), factions=('星间旅人',), schools=('击破',), source='131502', skills=(
        _sk('领先优势', 'front', ('输出',), '【优势口袋】层数可跨战斗永久继承，可叠加上限大幅提高。且每层都会额外使我方小队击破特攻提高。'),
    )),
    _ch('乱破', 3, 'back', ('输出',), factions=('少女乐队',), schools=('击破',), source='131702', skills=(
        _sk('缭乱忍法', 'back', ('输出',), '永远处于【结印】状态，行动时发动无视弱点削减韧性的强化普攻。敌人每次被击破后，都会强化乱破的下次攻击并使其速度提高。'),
    )),
    _ch('大丽花', 3, 'common', ('辅助',), factions=('梦境交织',), schools=('击破',), source='132102', skills=(
        _sk('舞！舞！舞！', 'front', ('辅助',), '使我方小队角色全部成为【共舞者】，并使全队根据【共舞者】总星级提高全属性抗性穿透。'),
        _sk('舞！舞！舞！', 'back', ('辅助',), '敌人未处于弱点击破状态也可受到超击破伤害。我方小队角色全部成为【共舞者】，【共舞者】击破特攻提高，削韧时可造成超击破伤害。我方小队根据【共舞者】总星级提高全属性抗性穿透。'),
    )),
    _ch('大黑塔', 2, 'front', ('输出',), factions=('星间旅人',), schools=('群攻',), source='140102', skills=(
        _sk('宇宙的终极答案', 'front', ('输出',), '提高【解读】的初始层数与上限，且使敌人额外陷入易伤。层数越高，强化战技伤害与敌人受到的伤害越高。'),
    )),
    _ch('阿格莱雅', 5, 'front', ('输出',), factions=('奇兽花园',), schools=('连击',), source='140202', skills=(
        _sk('于剑锋盛开的金玫', 'front', ('输出',), '【至高之姿】状态下，阿格莱雅和队友行动会为其累积【剑锋】以升级剑刃，在连携攻击后造成更多的额外真实伤害。'),
    )),
    _ch('缇宝', 4, 'common', ('辅助', '输出'), factions=('小小巨人',), schools=('追击',), source='140302', skills=(
        _sk('缇宝的火箭仓库', 'front', ('辅助', '输出'), '我方小队攻击后，缇宝的追加攻击可以发射更多火箭。战技可使我方小队幸运一击伤害提高。'),
        _sk('缇宝的火箭仓库', 'back', ('辅助', '输出'), '我方前台攻击后为缇宝恢复能量，满能量时施放终结技攻击敌人。缇宝的追加攻击可以发射更多火箭，战技可使我方小队幸运一击伤害提高。'),
    )),
    _ch('万敌', 2, 'common', ('输出',), factions=('奇兽花园', '黄金大饭店'), schools=('反击',), source='140402', skills=(
        _sk('浴血狂狮', 'front', ('输出',), '伤害增幅随星级大幅提高。施放【弑神登神】时临时获得生命增幅，生命上限越高受击充能越快。'),
        _sk('浴血狂狮', 'back', ('输出', '辅助'), '行动时施放战技攻击并积攒充能以施放【弑神登神】。施放【弑神登神】时临时获得生命增幅。我方前台回复生命时万敌也回复生命。提高星级可为自身和队友提供更多伤害增幅。'),
    )),
    _ch('那刻夏', 1, 'front', ('输出',), factions=('奇兽花园',), schools=('连击',), source='140502', skills=(
        _sk('大表演家', 'front', ('输出',), '那刻夏施放战技可永久积攒【魔术技巧】，使后续战技额外造成随机属性附加伤害。'),
    )),
    _ch('赛飞儿', 3, 'back', ('辅助',), factions=('奇兽花园',), schools=('群攻',), source='140602', skills=(
        _sk('诡计神速', 'back', ('辅助',), '可施放战技和终结技对敌方全体造成伤害。拥有特殊装备【翻飞之币】，在敌人被消灭时累积充能，以提高天赋记录值积攒倍率，并在首领节点前提供金币。'),
    )),
    _ch('遐蝶', 3, 'common', ('输出',), factions=('黄金大饭店',), schools=('召唤',), source='140702', skills=(
        _sk('死龙新蕊', 'front', ('输出',), '死龙溢出的生命值会在自身消失后转化为遐蝶的【新蕊】，战技可造成更多伤害。'),
        _sk('死龙新蕊', 'back', ('输出',), '遐蝶行动时施放战技攻击敌人，消耗前台生命并累积【新蕊】，充满时死龙将攻击全体敌人，并使其受到的伤害提高。'),
    )),
    _ch('白厄', 5, 'common', ('输出',), factions=('黄金大饭店',), independent='盗火行者', source='140802', skills=(
        _sk('盗火行者', 'front', ('输出',), '备战阶段可将角色拖动给白厄以转化为【薪火】，提高白厄的伤害增幅与速度增幅。进入战斗时将我方前台临时转化为【薪火】。'),
        _sk('盗火行者', 'back', ('输出', '辅助'), '备战阶段可将角色拖动给白厄以转化为【薪火】，提高我方小队伤害增幅。战斗中永久变身为卡厄斯兰那，行动时攻击敌人。我方小队幸运一击率提高。'),
    )),
    _ch('风堇', 4, 'common', ('治疗', '输出'), factions=('奇兽花园',), schools=('召唤', '治疗'), source='140902', skills=(
        _sk('放晴吧！天空', 'front', ('治疗', '输出'), '可在我方前台生命值较低时自动进行治疗，施放终结技可恢复次数。使我方小队速度增幅提高。'),
        _sk('放晴吧！天空', 'back', ('治疗', '输出'), '行动时施放战技治疗前台。可在我方前台生命值较低时自动对其进行治疗，满能量时施放终结技并恢复自动治疗次数。使我方小队速度增幅提高。'),
    )),
    _ch('海瑟音', 2, 'common', ('输出',), factions=('奇兽花园',), schools=('持续伤害',), source='141002', skills=(
        _sk('盛宴无终', 'front', ('输出',), '施放终结技后，结界的物理持续伤害效果倍率永久提高。每次触发该物理伤害效果时，都会恢复能量。'),
        _sk('盛宴无终', 'back', ('输出',), '行动时施放战技攻击敌人。可施放终结技结算持续伤害并开启结界，每次施放后结界的物理持续伤害效果倍率永久提高，并在触发时恢复能量。'),
    )),
    _ch('刻律德菈', 1, 'back', ('辅助',), factions=('小小巨人',), schools=('连击',), source='141202', skills=(
        _sk('王命即法', 'back', ('辅助',), '可复制角色战技并额外施放，并使其攻击后造成额外伤害。可复制【连击】羁绊内原有角色的普攻。'),
    )),
    _ch('长夜月', 1, 'common', ('输出', '辅助'), factions=('奇兽花园', '梦境交织'), schools=('召唤',), source='141302', skills=(
        _sk('忆海长夜', 'front', ('输出', '辅助'), '处于【至暗之谜】状态时，使敌方全体受到更多伤害。'),
        _sk('忆海长夜', 'back', ('输出', '辅助'), '召唤忆灵使其行动时攻击敌人，并消耗生命治疗我方前台。行动多次后立即强化攻击全体敌人，并使其受到的伤害提高。'),
    )),
    _ch('丹恒·腾荒', 5, 'back', ('护盾',), independent='双龙吟', source='141402', is_hide=True, skills=(
        _sk('此身为舟', 'back', ('护盾',), '为丹恒•饮月提供自身所穿戴装备的效果。使队友获得【龙灵】，攻击力提高并为所有前台提供护盾，【龙灵】行动时提供护盾并攻击全体敌人。'),
    )),  # 官方隐藏态:饮月绑定随从(双龙吟召唤,星级随饮月),非独立入池员工
    _ch('昔涟', 4, 'front', ('辅助',), factions=('黄金大饭店',), schools=('召唤',), source='141502', skills=(
        _sk('誓约诗篇', 'front', ('辅助',), '结界使我方后台也能造成真实伤害，终结技可激活我方后台终结技。波次开始时，额外对敌方全体造成真实伤害。'),
    )),
    _ch('火花', 1, 'common', ('输出',), factions=('幻月游戏', '少女乐队'), schools=('欢愉',), source='150102', skills=(
        _sk('明星效应', 'front', ('输出',), '施放普攻时获得【阿哈】的属性加成，并基于自身的星级额外获得笑点。'),
        _sk('明星效应', 'back', ('输出',), '行动时施放强化普攻，且基于自身的星级额外获得笑点。普攻获得【阿哈】的属性加成，并在普攻后获得战技点。'),
    )),
    _ch('爻光', 3, 'back', ('辅助',), factions=('千星商会',), schools=('欢愉',), source='150202', skills=(
        _sk('上上签', 'back', ('辅助',), '我方小队攻击后会对敌方全体造成多次附加伤害。行动时攻击敌人。满能量后施放终结技并额外获得笑点。'),
    )),
    _ch('真珠', 1, 'back', ('治疗', '辅助'), factions=('幻月游戏', '千星商会'), schools=('守护',), source='150302', skills=(
        _sk('妙笔护佑', 'back', ('治疗', '辅助'), '可使用【好活当赏】抵御伤害，行动时施放强化普攻攻击敌人并治疗我方前台，满能量时施放终结技获得【好活当赏】并让目标行动提前。'),
    )),
    _ch('不死途', 5, 'back', ('输出',), factions=('幻月游戏',), schools=('追击',), independent='巡海游侠', source='150402', skills=(
        _sk('嘘…', 'back', ('输出',), '终结技可攻击敌方全体，不死途的强化追击将造成更多段伤害并攻击敌方全体。可将我方前台任命为巡海游侠，基于双方星级互相强化。'),
    )),
    _ch('绯英', 2, 'common', ('输出',), factions=('幻月游戏',), schools=('能量',), source='150502', skills=(
        _sk('幻月仲裁者', 'front', ('输出',), '绯英会基于【幻月游戏】的规则，获得不同的增益。施放终结技时永久提高伤害增幅。'),
        _sk('幻月仲裁者', 'back', ('输出',), '绯英会基于【幻月游戏】的规则，获得不同的增益。在我方获得【好活当赏】时，获得【好活当赏】和能量，施放终结技时永久提高伤害增幅。'),
    )),
    _ch('银狼LV.999', 3, 'front', ('输出',), factions=('幻月游戏', '星核猎手'), schools=('欢愉',), source='150602', skills=(
        _sk('！？头号玩家？！', 'front', ('输出',), '【隐藏分】档位上限提高1阶。额外回合内施放的强化普攻不消耗次数，普攻获得【阿哈】的属性加成。首次上阵和升星时，可打开控制台（？）以强化自身。'),
    )),
    _ch('千冶·刃', 4, 'common', ('输出', '辅助'), factions=('幻月游戏', '星核猎手'), schools=('群攻',), source='150702', skills=(
        _sk('我身即刃', 'front', ('输出', '辅助'), '根据我方装备数量，使装备最多的队员伤害提高，且攻击后造成附加伤害。'),
        _sk('我身即刃', 'back', ('输出', '辅助'), '行动时攻击敌方全体。进入战斗时展开结界削弱敌方并增益我方，小队攻击可使千冶•刃额外施放战技。根据我方装备数量，强化装备最多的队员。'),
    )),
    _ch('姬子·启行', 4, 'front', ('输出',), factions=('开拓银轨',), schools=('能量',), source='151002', skills=(
        _sk('星旅启明', 'front', ('输出',), '队友施放助战技后，姬子•启行终结技段数提高，同时获得两类【同行协议】下的多种增益，在队友施放终结技后额外发动助战技。后台角色也可施放助战技。'),
    )),
    _ch('星神★阿哈', 4, 'front', ('辅助',), schools=('欢愉',), independent='幻乐之主', source='151112', skills=(
        _sk('幻乐之主', 'front', ('辅助',), '积攒【幻月之力】，成为星神！星神★阿哈持有的【欢愉万相】也会使我方后台「欢愉」命途升格，随着费用提高，其欢愉技可造成更多伤害且战技可提供更多增益。'),
    )),
    _ch('星神★阿哈', 5, 'front', ('辅助',), schools=('欢愉',), independent='幻乐之主', source='151122', skills=(
        _sk('幻乐之主', 'front', ('辅助',), '积攒【幻月之力】，成为星神！星神★阿哈持有的【欢愉万相】也会使我方后台「欢愉」命途升格，随着费用提高，其欢愉技可造成更多伤害且战技可提供更多增益。'),
    )),
    _ch('星神★阿哈', 7, 'front', ('辅助',), schools=('欢愉',), independent='幻乐之主', source='151132', skills=(
        _sk('幻乐之主', 'front', ('辅助',), '积攒【幻月之力】，成为星神！星神★阿哈持有的【欢愉万相】也会使我方后台「欢愉」命途升格，随着费用提高，其欢愉技可造成更多伤害且战技可提供更多增益。'),
    )),
    _ch('知更鸟·晴歌', 2, 'common', ('辅助',), factions=('千星商会',), schools=('召唤', '能量'), source='151202', skills=(
        _sk('盛夏音浪', 'front', ('辅助',), '我方小队成员越多，全队暴击伤害越高。'),
        _sk('盛夏音浪', 'back', ('辅助',), '召唤忆灵攻击敌人，在满能量时施放终结技使目标行动提前且恢复能量。当「晴空乐手」全员登台后进入【Fever】状态，并为我方提供多种增益。'),
    )),
    _ch('砂金·戏浪', 4, 'front', ('输出',), factions=('千星商会',), schools=('欢愉',), source='151302', skills=(
        _sk('夏日饮酌', 'front', ('输出',), '进入战斗时畅饮苏乐达！临时使1名费用低于自身的角色星级提高1星。砂金•戏浪将同时获得行迹中的多个效果。'),
    )),
    _ch('帕姆王', 5, 'back', ('输出', '辅助'), factions=('开拓银轨',), source='604202', skills=(
        _sk('帕！', 'back', ('输出', '辅助'), '行动时攻击敌方全体并使其受到的伤害提高。能量满时施放终结技攻击敌人，并基于我方小队造成过的伤害额外造成真实伤害。'),
    )),
    _ch('开拓者', 3, 'common', ('辅助',), factions=('开拓银轨', '星核猎手'), schools=('能量',), source='800902', skills=(
        _sk('人气主播', 'front', ('辅助',), '使终结技目标成为【人气主播】，其施放终结技后可立即免费再施放1次，若无法施放则获得1个额外回合。「欢愉」命途队员欢愉度提高，其余队员伤害提高。'),
        _sk('人气主播', 'back', ('辅助',), '可施放战技攻击敌人，并使终结技目标在施放终结技后可立即免费再施放1次，若无法施放则获得1个额外回合。「欢愉」命途队员欢愉度提高，其余队员伤害提高。'),
    )),
)
# === 官方段结束 ===

# ===== 系统单位(游戏系统赠送的非购买单位;与纯角色分型) =====
# 命名依据:不用 SUMMONS——「召唤」是 4.7 正式羁绊名(config 内「召唤/召唤星徽/
# 召唤力/召唤概念股」),裸名正面撞车,且官方「召唤物」语义 = 战斗内羁绊召唤物
# (神君类,与本类并存的两实体),一词不能两指;用「系统单位」——对齐既有代码
# 符号(is_unsellable_system_unit / check_system_unit_layout 等)与观测层
# 「系统召唤单位恒占布局最右」表述。容器用 dict:键唯一约束在此成立(名字唯一、
# 数量小、按名查是唯一访问模式),与角色容器形态差异各有语义。


@dataclass(frozen=True)
class SystemUnit:
    """系统单位 = 游戏系统(投资策略/投资环境效果)赠送的非购买单位。

    官方无类名(效果文本直呼其名)。共享行为特性(全体一致,不逐条重复):
    cost=0(非购买)/恒后台/恒占布局最右格/不可拖动/不可卖/无羁绊。
    """
    name: str    # 规范名 = 模板目录名 = SYSTEM_UNIT_ROSTER 成员名
    source: str  # 溯源(live:<策略/环境名>,实机采集;登记保留采集时原文)
    #: 恒最右布局旗(参与 check_system_unit_layout 布局自检的成员过滤):
    #: 投资/策略召唤族(佩佩/狸猫系)实机恒占布局最右格,自检据此判「选错档」;
    #: 奇遇伙伴不恒最右(实拍:伙伴居扩展档倒数第二格、右邻格留空待后续到场)
    #: → False 免自检(其右格中心比对会对伙伴误报布局冲突)。仅影响布局
    #: 自检参与面,不改卖出资格/后台固定等其余系统单位语义。
    rightmost: bool = True


# 人工维护段(生成器不产);dict 键 = name(构造约定保证一致)。
SYSTEM_UNITS: dict[str, SystemUnit] = {
    # 佩佩:投资策略族召唤(招财狗/溜佩佩/佩佩驾到/佩佩客串等)。
    '佩佩': SystemUnit(name='佩佩', source='live:招财狗/溜佩佩族召唤'),
    # 狸小虎/狸小龙:投资策略「龙虎兄弟狸」送双狸猫(弟弟狸小虎=蓝/哥哥狸小龙=红,
    # 同造型异色 → 识别走色相仲裁区分);纯增益填充位,效果=【随便骰子】。
    '狸小虎': SystemUnit(name='狸小虎', source='live:龙虎兄弟狸'),
    '狸小龙': SystemUnit(name='狸小龙', source='live:龙虎兄弟狸'),
    # 狸职狸狸:投资策略「狸职手续」(id 204001)发放的 3 个穿 1 件简易装备的【狸狸】
    # (三只各带 1 件装备恒占最右格);模板库收录同族 3 形态变体统一归本名。
    '狸职狸狸': SystemUnit(name='狸职狸狸', source='live:狸职手续204001'),
    # 姵姵:投资策略「孪生姵姵」(id 302501)发放对象,官方原文「它看起来和你的佩佩一模一样」;
    # 外观与佩佩完全相同,画面识别直接按「佩佩」处理,不另建重复模板以免 SIFT 互撞。
    '姵姵': SystemUnit(name='姵姵', source='孪生姵姵302501(与佩佩同外观)'),
    # 奇遇伙伴(每局随机一名同行;共享系统单位行为面,布局不恒最右 → rightmost=False):
    '三月兔': SystemUnit(name='三月兔', source='奇遇伙伴', rightmost=False),
    '汪汪丹': SystemUnit(name='汪汪丹', source='奇遇伙伴', rightmost=False),
    '姬奇猫': SystemUnit(name='姬奇猫', source='奇遇伙伴', rightmost=False),
    '杨叔': SystemUnit(name='杨叔', source='live:奇遇伙伴·机械支援计划', rightmost=False),
    '周天鸽': SystemUnit(name='周天鸽', source='奇遇伙伴', rightmost=False),
    '菇菇兔': SystemUnit(name='菇菇兔', source='奇遇伙伴', rightmost=False),
    '不死狼': SystemUnit(name='不死狼', source='奇遇伙伴', rightmost=False),
    '泡泡狼': SystemUnit(name='泡泡狼', source='奇遇伙伴', rightmost=False),
    '绯绯狐': SystemUnit(name='绯绯狐', source='奇遇伙伴', rightmost=False),
    '绷带猫': SystemUnit(name='绷带猫', source='奇遇伙伴', rightmost=False),
    '珠珠鱼': SystemUnit(name='珠珠鱼', source='奇遇伙伴', rightmost=False),
}

# ===== 派生集合(模块加载时派生;遍历/词表消费点统一走虚拟集合,零拼接) =====

#: 纯角色规范名集合(61 名;官方段 63 条含星神★阿哈三档同名,名字侧去重。
#: 系统单位不在内)。闭集闸按消费方语义分流:校验对象
#: 可能是系统单位的闸(发放角色/反扫词表)走 ALL_UNIT_NAMES;纯角色语义闸
#: (判据角色/参与名/奖励角色等发放对象恒为角色的)保持本集合。
CHARACTER_ROSTER: frozenset[str] = frozenset(c.name for c in CHARACTERS)

SYSTEM_UNIT_ROSTER: frozenset[str] = frozenset(SYSTEM_UNITS)

#: 全部单位名字词表(= CHARACTER_ROSTER ∪ SYSTEM_UNIT_ROSTER;识别 resolve/
#: 反扫守卫等含系统单位的词表统一走它)。
ALL_UNIT_NAMES: frozenset[str] = CHARACTER_ROSTER | SYSTEM_UNIT_ROSTER

#: 全部单位实例虚拟并集(63 角色 + 6 系统单位 = 69;遍历全部单位处统一走它)。
#: 角色在前、系统单位在后,顺序无语义。
ALL_UNITS: tuple[Character | SystemUnit, ...] = (*CHARACTERS, *SYSTEM_UNITS.values())


def get_char(name: str, cost: int | None = None) -> Character | None:
    """按规范名取 Character;无则 None。

    cost=None:身份查询——唯一档角色返该档,多档角色返起始档(cost 最小);
    cost 给定:档位查询——未命中(名字不存在或该档不存在)返 None。
    """
    if cost is None:
        chars = [c for c in CHARACTERS if c.name == name]
        return min(chars, key=lambda c: c.cost) if chars else None
    for c in CHARACTERS:
        if c.name == name and c.cost == cost:
            return c
    return None


# 专家顾问名单(从 CHARACTERS 派生,查询便捷口;权威标注在各条目 is_expert)。
# v4.7 名单 is_expert 全 False → 空集;空集下 assert_expert_names 闭集闸 =
# 拒绝一切专家写入(专家机制空转维持现状;解锁写端/状态容器/池消费链路不变)。
EXPERT_CHARS: frozenset[str] = frozenset(c.name for c in CHARACTERS if c.is_expert)


def assert_expert_names(names: frozenset[str] | set[str] | tuple[str, ...]) -> None:
    """成员闭集校验:传入名集必须 ⊆ 专家名单(防御调用方拼写漂移造状态)。

    越界名 raise ValueError(unlocked_experts 写端与池派生的构建/写入期闸)。
    """
    unknown = sorted(set(names) - EXPERT_CHARS)
    if unknown:
        raise ValueError(f'非专家顾问名混入解锁状态(注册表 is_expert 无此人,'
                         f'版本改名/拼写漂移?):{unknown}')


# ===== 查询(数据层:不过滤 is_hide——牌池排除归购买/概率语义消费方) =====

def char_first_faction(char_id: str) -> str:
    """主阵营注册表派生单一源(faction 不入状态容器形状;「首位 = 定义件」
    契约正本 = skill strategy/12_line_and_intention.md §1.1 carry_anchor 行,
    三类消费口径共用):注册表命中 → ``factions[0]``
    (命中但无阵营登记 = '');未注册名/空名 = '?'。"""
    if not char_id:
        return '?'
    ch = get_char(char_id)
    if ch is None:
        return '?'
    return ch.factions[0] if ch.factions else ''


def chars_by_cost(cost: int) -> list[Character]:
    """某费用的全部角色(全档口径,含同名多档各档;不滤 is_hide)。"""
    return [c for c in CHARACTERS if c.cost == cost]


def chars_by_faction(faction: str, include_schools: bool = True) -> list[Character]:
    """属某阵营的角色(include_schools=True 则也匹配流派羁绊)。

    成员关系派生自 CHARACTERS(角色自报 factions/schools),本函数即羁绊
    成员读口的单一实现(fixture 快照生成器等直接调本函数)。
    """
    out = [c for c in CHARACTERS if faction in c.factions]
    if include_schools:
        out += [c for c in CHARACTERS if faction in c.schools and c not in out]
    return out
