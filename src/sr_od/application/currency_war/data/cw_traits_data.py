# 警告:本文件由 skills/sr-od-dev-currency-war/scripts/gen_traits.py 生成(v4.7 攻略广场骨架 + 多源完整文案),勿手编;
# 版本更新重跑生成。重跑: uv run python skills/sr-od-dev-currency-war/scripts/gen_traits.py --land
"""货币战争 羁绊(trait)数据(攻略广场骨架 + 多源完整文案;生成器产物,勿手编)。

29 条(trait_type 0/1/2;type 3 主角光环专属不进本域)。
骨架字段(trait_id / trait_name / trait_type / members / count_mode / tiers)恒取官方攻略广场;
文案字段(simple_desc / layers[].trait_desc / remarks / variants)按源优先级与显式规则选取,
单条文案来源记录在 desc_source(bwiki / miyoushe_wiki / plaza)。
TRAITS 键 = trait_id(稳定机器键:跨版本 diff/对拍/资产映射);
trait_by_name 键 = trait_name(消费侧标签键型)。
"""
from __future__ import annotations

from dataclasses import dataclass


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


TRAITS: dict[str, Trait] = {
    '100102': Trait(
        trait_id='100102',
        trait_name='仙舟舰队',
        trait_type=0,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='变化1件简易装备。'),
            TraitLayer(layer=4, quality=1, trait_desc='变化3件简易装备为推荐装备。【星槎】基于【仙舟舰队】队员累计总伤害造成真实伤害。'),
            TraitLayer(layer=6, quality=2, trait_desc='变化所有简易装备。'),
            TraitLayer(layer=9, quality=3, trait_desc='所有简易装备都会变为特权装备！'),
        ),
        members=('云璃', '寒鸦', '桂乃芬', '椒丘', '灵砂', '雪衣', '飞霄'),
        simple_desc='【仙舟舰队】召唤【星槎】攻击敌方全体目标。战斗开始前，【仙舟舰队】队员的部分简易装备临时变为随机进阶装备！\n我方队员携带更多装备时，可提升【舰队等级】强化【星槎】和【仙舟舰队】队员，每件装备还会使【星槎】速度提高20，【仙舟舰队】队员伤害增幅提高4%。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/8e33e8688f74275077af0a224a43c3ce.png',
        count_mode='TOTAL',
        remarks=(
            '进阶装备/特权装备算作2/4件简易装备，【仙舟舰队】变化的进阶装备/特权装备算作3/6件简易装备。\n小队累计穿戴0/12/24/36/66件简易装备时，激活【孤舟】/【十旌】/【百舸】/【千帆】/【万舰齐征】舰队加成。',
            '【星槎】：以200/200/200/400速度行动，对敌方全体目标造成300%/500%/800%/1500%基础伤害的火属性伤害，额外造成【仙舟舰队】队员累计总伤害0%/60%/100%/150%的真实伤害，由敌方全体分摊，攻击后清空累计值。\n【孤舟】：1倍羁绊伤害增幅，1倍【星槎】基础伤害。\n【十旌】：1.5倍羁绊伤害增幅，1.5倍【星槎】基础伤害。\n【百舸】：2倍羁绊伤害增幅，2倍【星槎】基础伤害。\n【千帆】：3倍羁绊伤害增幅，3倍【星槎】基础伤害。\n【万舰齐征】：4倍羁绊伤害增幅，4倍【星槎】基础伤害。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '100202': Trait(
        trait_id='100202',
        trait_name='奇兽花园',
        trait_type=0,
        layers=(
            TraitLayer(layer=3, quality=0, trait_desc='30%前/后台强度。每4点【奇美能量】可招聘奇美拉。'),
            TraitLayer(layer=5, quality=1, trait_desc='60%前/后台强度。每3点【奇美能量】可招聘更多种奇美拉，并可刷新1次。'),
            TraitLayer(layer=7, quality=2, trait_desc='120%前/后台强度。每2点【奇美能量】可招聘奇美拉。每个奇美拉星级额外提高150%倍率，40速度。'),
            TraitLayer(layer=10, quality=3, trait_desc='300%前/后台强度。奇美拉全体集结！'),
        ),
        members=('万敌', '海瑟音', '赛飞儿', '那刻夏', '长夜月', '阿格莱雅', '风堇'),
        simple_desc='每节点获得1点【奇美能量】，用于招聘奇美拉入住【奇兽花园】，它们提供各类加成，角色专属奇美拉还可以二合一升星！【奇兽花园】角色获得前/后台强度。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/55ced9b489792a141d4288903315d1e7.png',
        count_mode='TOTAL',
        remarks=(
            '【奇美拉小队】：战斗中，奇美拉们组成小队，以200速度行动，攻击敌方全体造成300%基础伤害的物理属性伤害。每1个奇美拉总星级，都使【奇美拉小队】的倍率提高150%，速度提高40。',
            '首次激活3/5/7/10羁绊时，可免费招聘一次！进入新节点时，若有足够【奇美能量】，则消耗能量以招聘奇美拉。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '100302': Trait(
        trait_id='100302',
        trait_name='幻月游戏',
        trait_type=0,
        layers=(
            TraitLayer(layer=3, quality=0, trait_desc='【愿力】20%前/后台强度。3点【愿力】。\n【经验】10%前/后台强度。每个商店等级额外提高2%前/后台强度。获得1经验。\n【唱名】最强的角色进行【唱名】，前/后台强度提高30%。'),
            TraitLayer(layer=5, quality=1, trait_desc='【愿力】40%前/后台强度。10点【愿力】。\n【经验】20%前/后台强度。每级额外提高4%前/后台强度。获得2经验。\n【唱名】立刻获得1个【幻造•主角光环】。'),
            TraitLayer(layer=7, quality=2, trait_desc='【愿力】100%前/后台强度。20点【愿力】。\n【经验】60%前/后台强度。每级额外提高8%前/后台强度。获得4经验。\n【唱名】持有主角光环的角色都进行【唱名】，前/后台强度提高100%，速度提高50%。'),
            TraitLayer(layer=10, quality=3, trait_desc='【愿力】(9人档) 300%前/后台强度。60点【愿力】。\n【经验】200%前/后台强度。【经验】超出了商店的法则！升至11级，并获得一大笔金币！每级16%前/后台强度。\n【唱名】战斗开始时，所有队员成为【100行动值星神】！获得大幅增强！'),
        ),
        members=('不死途', '千冶·刃', '星期日', '火花', '真珠', '绯英', '银狼LV.999'),
        simple_desc='每局游戏开始时，【幻月游戏】将为你带来不同的游戏规则。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/020319b765d0c0e325cf9a2d77203a84.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(
            TraitVariant(
                name='幻月游戏·愿力',
                simple_desc='每局游戏开始时，【幻月游戏】将展示不同的游戏规则。\n本局游戏规则：【愿力】。\n每个战斗阶段后，积蓄【愿力】，完胜后获得2倍。积蓄足够的【愿力】可以获得晶矿奖励。【幻月游戏】队员的前/后台强度提高。',
                layers=(
                    TraitLayer(layer=3, quality=0, trait_desc='20%前/后台强度。3点【愿力】。'),
                    TraitLayer(layer=5, quality=0, trait_desc='40%前/后台强度。10点【愿力】。'),
                    TraitLayer(layer=7, quality=0, trait_desc='100%前/后台强度。20点【愿力】。'),
                    TraitLayer(layer=9, quality=0, trait_desc='300%前/后台强度。60点【愿力】。'),
                ),
                remarks=(),
            ),
            TraitVariant(
                name='幻月游戏·经验',
                simple_desc='每局游戏开始时，【幻月游戏】将展示不同的游戏规则。\n本局游戏规则：【经验】。\n进入新节点时，获得经验。【幻月游戏】队员的前/后台强度提高，每个商店等级额外提高前/后台强度。',
                layers=(
                    TraitLayer(layer=3, quality=0, trait_desc='10%前/后台强度。每个商店等级额外提高2%前/后台强度。获得1经验。'),
                    TraitLayer(layer=5, quality=0, trait_desc='20%前/后台强度。每级额外提高4%前/后台强度。获得2经验。'),
                    TraitLayer(layer=7, quality=0, trait_desc='60%前/后台强度。每级额外提高8%前/后台强度。获得4经验。'),
                    TraitLayer(layer=10, quality=0, trait_desc='200%前/后台强度。【经验】超出了商店的法则！升至11级，并获得一大笔金币！每级16%前/后台强度。'),
                ),
                remarks=(),
            ),
            TraitVariant(
                name='幻月游戏·唱名',
                simple_desc='每局游戏开始时，【幻月游戏】将展示不同的游戏规则。\n本局游戏规则：【唱名】。\n你的角色进行【唱名】并获得属性加成。',
                layers=(
                    TraitLayer(layer=3, quality=0, trait_desc='最强的角色进行【唱名】，前/后台强度提高30%。'),
                    TraitLayer(layer=5, quality=0, trait_desc='立刻获得1个【幻造•主角光环】。'),
                    TraitLayer(layer=7, quality=0, trait_desc='持有主角光环的角色都进行【唱名】，前/后台强度提高100%，速度提高50%。'),
                    TraitLayer(layer=10, quality=0, trait_desc='战斗开始时，所有队员成为【100行动值星神】！获得大幅增强！'),
                ),
                remarks=(),
            ),
        ),
        desc_source='bwiki',
    ),
    '100402': Trait(
        trait_id='100402',
        trait_name='星间旅人',
        trait_type=0,
        layers=(
            TraitLayer(layer=1, quality=0, trait_desc='100%加成。'),
            TraitLayer(layer=2, quality=0, trait_desc='120%加成。'),
            TraitLayer(layer=3, quality=1, trait_desc='140%加成。'),
            TraitLayer(layer=4, quality=1, trait_desc='170%加成。'),
            TraitLayer(layer=5, quality=2, trait_desc='200%加成。'),
            TraitLayer(layer=6, quality=2, trait_desc='240%加成。'),
            TraitLayer(layer=7, quality=2, trait_desc='290%加成。'),
            TraitLayer(layer=8, quality=2, trait_desc='350%加成。'),
        ),
        members=('克拉拉', '大黑塔', '娜塔莎', '忘归人', '波提欧', '砂金', '罗刹'),
        simple_desc='【星间旅人】角色会为你的小队提高特定属性，该效果会随着场上【星间旅人】角色数量而提升。\n【星间旅人】队员获得双倍收益。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/476eb61290a95257c3f3825a01dcce58.png',
        count_mode='TOTAL',
        remarks=(
            '【忘归人】后台强度提高20%。\n【波提欧】击破效率提高20%。\n【娜塔莎】伤害减免提高10%。\n【大黑塔】前台强度提高20%。\n【罗刹】速度增幅提高10%。\n【砂金】幸运一击率提高10%。\n【克拉拉】伤害增幅提高10%。\n【星徽】幸运一击伤害提高18%。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '100502': Trait(
        trait_id='100502',
        trait_name='开拓银轨',
        trait_type=0,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='20【开拓力】。星穹列车，启动！'),
            TraitLayer(layer=4, quality=1, trait_desc='45【开拓力】。商品变得更好。'),
            TraitLayer(layer=6, quality=2, trait_desc='75【开拓力】。商品变得更好，并出现羁绊专属改件。'),
            TraitLayer(layer=8, quality=2, trait_desc='125【开拓力】。'),
            TraitLayer(layer=10, quality=3, trait_desc='225【开拓力】！列车进化！'),
        ),
        members=('三月七', '丹恒·饮月', '姬子·启行', '帕姆王', '开拓者', '星期日', '瓦尔特'),
        simple_desc='每个战斗阶段后积攒【开拓力】，可用于在【开拓商店】内购买角色和道具。随着羁绊层级提升，【开拓商店】还会解锁更稀有的商品！',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/3960bd6e5d75f938bf31c041da55dbed.png',
        count_mode='TOTAL',
        remarks=(
            '【开拓商店】：消费【开拓力】，在商店购买【开拓银轨】角色、属性加成、消耗品、羁绊专属改件，以及强化你的列车！',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '100602': Trait(
        trait_id='100602',
        trait_name='千星商会',
        trait_type=0,
        layers=(
            TraitLayer(layer=1, quality=0, trait_desc='每次花费金币刷新商店时，获得1点经验。'),
            TraitLayer(layer=2, quality=1, trait_desc='进入新节点时，获得1次免费刷新。'),
            TraitLayer(layer=3, quality=1, trait_desc='进入新节点时，商店中出现1个【千星商会】角色。星级提供的属性加成提高100%。'),
            TraitLayer(layer=4, quality=2, trait_desc='开启千星宝库，从中挑选战利品!'),
            TraitLayer(layer=5, quality=2, trait_desc='获得【千星·特权赋予卡】。根据本局商店刷新次数充值该卡，每15次可用次数+1。'),
            TraitLayer(layer=6, quality=3, trait_desc='商店里刷到的角色随机升星成为2/3/4星，但只需要1星的价格即可购买！'),
        ),
        members=('托帕&账账', '爻光', '真珠', '知更鸟·晴歌', '砂金·戏浪', '翡翠'),
        simple_desc='每上场1位3星【千星商会】角色，将激活1级羁绊效果。\n每位【千星商会】角色为羁绊内队员提供2%幸运一击率和幸运一击伤害，加成随星级提高。\n【千星商会】角色的出现概率不会随着商店等级提升而下降。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/d2838735fca282c94b0a664576221c6a.png',
        count_mode='STAR3',
        remarks=(
            '1/2/3/4星的【千星商会】队员，提供1/2/4/8倍幸运一击率和幸运一击伤害。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '100702': Trait(
        trait_id='100702',
        trait_name='云上五骁',
        trait_type=0,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='【五骁连携】造成等同于300%基础伤害的【云上五骁】队员对应属性伤害，并使我方小队获得10%伤害增幅，该效果可叠加。'),
            TraitLayer(layer=3, quality=1, trait_desc='速度提高至250，倍率提高至600%，20%伤害增幅。'),
            TraitLayer(layer=4, quality=2, trait_desc='速度提高至300，倍率提高至1200%，40%伤害增幅。'),
            TraitLayer(layer=5, quality=2, trait_desc='五骁聚首！【云上五骁】队员获得120%前/后台强度，70%伤害增幅，50%速度增幅，50%幸运一击率。速度提高至400，倍率提高至2400%，60%伤害增幅。'),
        ),
        members=('丹恒·饮月', '刃', '景元', '白露', '镜流'),
        simple_desc='【云上五骁】队员的伤害增幅提高20%，并在行动条上召唤速度为200的【五骁连携】，行动时攻击敌方全体，并在攻击后使我方小队伤害增幅提高，该效果可叠加。【云上五骁】队员行动后，使【五骁连携】行动提前5%。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/0cb741fe47937abbef057e91e089568b.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(),
        desc_source='bwiki',
    ),
    '100802': Trait(
        trait_id='100802',
        trait_name='星核猎手',
        trait_type=0,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='解锁并发放1件装备。剧本装备提供给装备者/我方小队20%/8%伤害增幅。'),
            TraitLayer(layer=3, quality=1, trait_desc='解锁并发放2件装备。'),
            TraitLayer(layer=5, quality=2, trait_desc='解锁并发放3件装备。剧本装备提供30%/12%伤害增幅。'),
            TraitLayer(layer=7, quality=3, trait_desc='羁绊发放的装备全部变为特权装备，剧本装备提供60%/24%伤害增幅。'),
        ),
        members=('千冶·刃', '卡芙卡', '开拓者', '流萤', '银狼LV.999'),
        simple_desc='艾利欧为【星核猎手】揭示3件进阶装备为本局剧本装备，并随羁绊等级解锁并发放。\n不同类型的剧本装备，将为装备者/我方小队将提供伤害增幅，【星核猎手】穿戴时双倍生效。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/f448aaeb024e3bb3dd9ec09038f76674.png',
        count_mode='TOTAL',
        remarks=(
            '【剧本装备】：与所揭示装备同名的所有装备都是剧本装备，并提供对应加成。去合成更多剧本装备吧！',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '100902': Trait(
        trait_id='100902',
        trait_name='小小巨人',
        trait_type=0,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='获得1点【身高】。敌人受到的伤害提高12%，造成的伤害降低6%。'),
            TraitLayer(layer=3, quality=1, trait_desc='获得2点身高。敌人受到的伤害提高24%，造成的伤害降低12%。'),
            TraitLayer(layer=4, quality=2, trait_desc='获得3点身高。敌人受到的伤害提高36%，造成的伤害降低18%。'),
            TraitLayer(layer=5, quality=2, trait_desc='获得4点身高。敌人受到的伤害提高48%，造成的伤害降低24%。'),
            TraitLayer(layer=6, quality=2, trait_desc='获得6点身高。敌人受到的伤害提高60%，造成的伤害降低30%。'),
        ),
        members=('刻律德菈', '符玄', '缇宝', '花火', '藿藿'),
        simple_desc='敌方目标受到的伤害提高，造成的伤害降低。\n【小小巨人】可随羁绊层数不断提升【身高】，以强化技能效果！',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/23ff056ccda2ef7c993e197569b2a4c8.png',
        count_mode='TOTAL',
        remarks=(
            '【身高】：每点【身高】都会强化【小小巨人】角色的技能。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '101002': Trait(
        trait_id='101002',
        trait_name='梦境交织',
        trait_type=0,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='总计行动12次后将触发【共舞】。'),
            TraitLayer(layer=3, quality=1, trait_desc='战斗中，舞伴互相提供40%前/后台强度和20%速度增幅，前/后台强度取较高项。'),
            TraitLayer(layer=4, quality=2, trait_desc='【共舞】效果提高。80%前/后台强度和40%速度增幅转化。'),
            TraitLayer(layer=5, quality=2, trait_desc='【共舞】效果提高。120%前/后台强度和60%速度增幅转化。'),
        ),
        members=('大丽花', '花火', '长夜月', '黄泉', '黑天鹅'),
        simple_desc='选择两位【梦境交织】角色，总计行动12次后触发【共舞】，共同进行攻击。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/8bcabf666c41ad1aa1358539a7befc24.png',
        count_mode='TOTAL',
        remarks=(
            '【共舞】：双方共同攻击，并提供独特效果，初始已计入6次行动。',
            '【黑天鹅】：施放追加攻击，使敌方全体受到的伤害提高20%，持续2回合。\n【长夜月】：获得16点【忆质】并施放忆灵技，并提高我方小队10%生命增幅和10%治疗强度，持续2回合。\n【花火】：施放战技，并使目标造成的伤害提高40%，持续2回合。\n【大丽花】：使舞伴【共舞】效果提高100%，并施放追加攻击。\n【黄泉】：施放终结技，造成等同于原伤害150%的伤害。\n【星徽】：获得额外回合并自动行动，获得自身20%前/后台强度和10点速度。\n仅激活角色赋能的【梦境交织】角色可生效【共舞】效果。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '101102': Trait(
        trait_id='101102',
        trait_name='少女乐队',
        trait_type=0,
        layers=(
            TraitLayer(layer=1, quality=0, trait_desc='独奏，获得该队员的效果。'),
            TraitLayer(layer=4, quality=2, trait_desc='全员大合奏！所有队员提供三倍效果！'),
        ),
        members=('乱破', '希露瓦', '火花', '知更鸟'),
        simple_desc='【少女乐队】进行独奏或全员大合奏：仅在上场恰好1/4名【少女乐队】角色时激活羁绊。\n每位【少女乐队】队员都可为我方小队提供独特效果。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/6f79d3d77fb01b7f22ce2a9b67d72b97.png',
        count_mode='EXACT',
        remarks=(
            '【火花】：8%速度增幅。2/3/4星队友获得2/3/5倍加成。\n【知更鸟】：6%+团队规模上限*3%的伤害增幅。\n【乱破】：15%前/后台强度，我方小队携带的每件装备额外提供3%。\n【希露瓦】：自身1/2/3星时，使我方小队获得16%/28%/40% 幸运一击率，并使我方小队造成的持续伤害有16%/28%/40%固定概率触发幸运一击。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '101202': Trait(
        trait_id='101202',
        trait_name='黄金大饭店',
        trait_type=0,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='获得第一个餐品改件。'),
            TraitLayer(layer=3, quality=1, trait_desc='获得第二个餐品改件。'),
            TraitLayer(layer=4, quality=2, trait_desc='餐品改件激活额外加成，变得更好吃！'),
        ),
        members=('万敌', '昔涟', '白厄', '遐蝶'),
        simple_desc='每局游戏中，根据今日菜单，获得仅供【黄金大饭店】角色穿戴的招牌菜改件。【黄金大饭店】角色的总星级计为【饭店星级】。餐品改件的效果随【饭店星级】提升而获得强化。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/1abc74368838f82fde1eb56e2e128439.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(),
        desc_source='bwiki',
    ),
    '200102': Trait(
        trait_id='200102',
        trait_name='追击',
        trait_type=1,
        layers=(
            TraitLayer(layer=3, quality=0, trait_desc='20%前/后台强度。敌方目标受到伤害的20%累积为【KO值】。'),
            TraitLayer(layer=5, quality=1, trait_desc='50%前/后台强度。累积比例提高至30%。'),
            TraitLayer(layer=7, quality=2, trait_desc='80%前/后台强度。累积比例提高至50%。触发【KO】时，对相邻目标造成等同于800%基础伤害的量子属性附加伤害。'),
            TraitLayer(layer=10, quality=3, trait_desc='160%前/后台强度。累积比例提高至100%，附加伤害倍率提高至1600%。触发【KO】时，每有1个被【KO】的敌方目标，额外对敌方全体目标造成3000%基础伤害的量子属性伤害。'),
        ),
        members=('三月七', '不死途', '托帕&账账', '知更鸟', '砂金', '缇宝', '飞霄'),
        simple_desc='敌方目标受到伤害后，可累积【KO值】以触发斩杀。\n【追击】队员前/后台强度提高，攻击后额外累积等同于基础伤害100%的【KO值】。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/cb1110dc8d36afef6b5120b23bbe40f0.png',
        count_mode='TOTAL',
        remarks=(
            '【KO值】：敌人被攻击后，会将受到的非真实伤害按一定比例累积为【KO值】，若累积值大于等于当前生命值，则立即被斩杀，受到等同于当前生命值的固定伤害。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '200202': Trait(
        trait_id='200202',
        trait_name='持续伤害',
        trait_type=1,
        layers=(
            TraitLayer(layer=3, quality=0, trait_desc='20%持续伤害增幅。'),
            TraitLayer(layer=5, quality=1, trait_desc='50%持续伤害增幅。【深红荆棘】的行动速度提高至300。'),
            TraitLayer(layer=7, quality=2, trait_desc='100%持续伤害增幅。【深红荆棘】行动时，额外使敌人陷入的持续伤害产生1次伤害。'),
            TraitLayer(layer=9, quality=3, trait_desc='180%持续伤害增幅。【深红荆棘】的行动速度提高至500，基础伤害倍率提高至2000%，结算倍率提高至600%。'),
        ),
        members=('卡芙卡', '娜塔莎', '希露瓦', '桂乃芬', '椒丘', '海瑟音', '黑天鹅'),
        simple_desc='【持续伤害】队员的持续伤害增幅提高，并召唤【深红荆棘】攻击敌方全体目标，施加随机持续伤害，并结算敌方目标的持续伤害效果。\n我方行动中使敌方目标陷入持续伤害时，【深红荆棘】的结算倍率提高40%，行动提前5%。\n我方小队获得20%伤害减免。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/62749197e606c42451e43b06de19015d.png',
        count_mode='TOTAL',
        remarks=(
            '【深红荆棘】：以200速度行动，行动时攻击敌方全体，造成200%基础伤害的风属性伤害，并有120%基础概率施加随机持续伤害，使目标陷入的持续伤害立即产生等同于原伤害400%的伤害。我方行动中使敌人陷入持续伤害时，【深红荆棘】的结算倍率提高40%，且行动提前5%。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '200302': Trait(
        trait_id='200302',
        trait_name='群攻',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='15%伤害增幅。【灵魂】的伤害转移效率为15%。'),
            TraitLayer(layer=4, quality=1, trait_desc='30%伤害增幅。20%伤害转移效率。使首领敌人受到的伤害提高50%。'),
            TraitLayer(layer=6, quality=2, trait_desc='60%伤害增幅。伤害转移效率提高至25%。被攻击后记录受到非真实伤害的35%，每击中1个目标，记录值提高100%。行动序列上出现300速度的【灵魂】，【灵魂】的本体被消灭或【灵魂】行动时，造成等同记录值、由敌方全体分摊的真实伤害，行动后记录值清零。使首领敌人受到的伤害提高50%。'),
            TraitLayer(layer=8, quality=2, trait_desc='120%伤害增幅。30%伤害转移效率，记录比例提高至50%。使首领敌人受到的伤害提高50%。'),
        ),
        members=('千冶·刃', '大黑塔', '灵砂', '瓦尔特', '翡翠', '赛飞儿', '黄泉'),
        simple_desc='【群攻】队员的伤害增幅提高。战斗中，为生命上限最高的敌方目标创造能够转移伤害的【灵魂】。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/438ecca139441155cf93da47c1656773.png',
        count_mode='TOTAL',
        remarks=(
            '【灵魂】：受到攻击后，对本体造成真实伤害，数值等同于所受非真实伤害的一定比例。【灵魂】免疫控制类负面状态。【灵魂】的本体被消灭时，重新创造当前生命上限最高的敌方目标的【灵魂】。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '200402': Trait(
        trait_id='200402',
        trait_name='连击',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='15%幸运一击率。10%【连击率】。'),
            TraitLayer(layer=4, quality=1, trait_desc='30%幸运一击率。20%连击率，后台额外生成【连击地格】。【连击地格】上的角色在消耗连击率获得的额外回合内的攻击额外造成原伤害30%的真实伤害，首次施放普攻或战技后必定消耗连击率并获得额外回合。'),
            TraitLayer(layer=6, quality=2, trait_desc='45%幸运一击率。30%连击率，连击的额外回合中额外造成的真实伤害提高至60%。'),
            TraitLayer(layer=8, quality=2, trait_desc='60%幸运一击率。40%连击率，连击的额外回合中额外造成的真实伤害提高至90%。'),
        ),
        members=('刻律德菈', '寒鸦', '星期日', '白露', '那刻夏', '镜流', '阿格莱雅'),
        simple_desc='【连击】队员的幸运一击率提高。在场上生成【连击地格】，可提供普攻/战技伤害增幅和【连击率】。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/3306c48f615c29c427be9ffc5c8abe16.png',
        count_mode='TOTAL',
        remarks=(
            '【连击率】：施放普攻或战技后，每1%【连击率】有1%概率获得额外回合，并消耗当前【连击率】至基础值。默认基础【连击率】为0。',
            '【连击地格】：进入战斗时，此地格上的角色获得15%普攻/战技伤害增幅，【连击】角色获得双倍；此地格上的角色施放普攻或战技时获得【连击率】。额外回合不能获得【连击率】。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '200502': Trait(
        trait_id='200502',
        trait_name='击破',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='20%击破伤害增幅，10%速度增幅。【多重韧性条】为初始值的60%。每次击破后比例上升为上一层的130%，最高不超过初始值的400%。'),
            TraitLayer(layer=4, quality=1, trait_desc='40%击破伤害增幅，20%速度增幅。52%【多重韧性条】。击破后比例上升为上一层的130%，不超过初始值的400%。'),
            TraitLayer(layer=6, quality=2, trait_desc='60%击破伤害增幅，30%速度增幅。44%【多重韧性条】。击破后比例上升为上一层的130%，不超过初始值的400%。'),
            TraitLayer(layer=8, quality=3, trait_desc='100%击破伤害增幅，50%速度增幅。36%【多重韧性条】。击破后比例上升为上一层的130%，不超过初始值的400%。'),
        ),
        members=('乱破', '大丽花', '忘归人', '波提欧', '流萤', '雪衣'),
        simple_desc='【击破】队员的击破伤害增幅和速度增幅提高。\n敌方全体目标获得【多重韧性条】：初始韧性被削减至0后，可继续削减，被削减至0时再次受到弱点击破伤害。敌方目标受到弱点击破伤害时，额外受到1次持有的随机弱点属性的击破伤害。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/06a79656fbf13329ce0ee6c2cf4bd048.png',
        count_mode='TOTAL',
        remarks=(
            '【多重韧性条】：敌方目标额外获得等同于自身韧性上限一定比例的【多重韧性条】，被削减至0时会再次受到弱点击破伤害。单次攻击可击破多条。【多重韧性条】的初始比例较低，每次击破后比例上升。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '200602': Trait(
        trait_id='200602',
        trait_name='召唤',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='20%前/后台强度。1点【召唤力】。'),
            TraitLayer(layer=4, quality=1, trait_desc='40%前/后台强度。2点【召唤力】。'),
            TraitLayer(layer=6, quality=2, trait_desc='80%前/后台强度。3点【召唤力】。'),
            TraitLayer(layer=8, quality=2, trait_desc='180%前/后台强度。4点【召唤力】。'),
        ),
        members=('昔涟', '景元', '知更鸟·晴歌', '遐蝶', '长夜月', '风堇'),
        simple_desc='【召唤】队员的前/后台强度提高，并获得20%生命增幅。\n激活【召唤】专属角色赋能，并根据【召唤力】增强其效果。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/9ca54424af8db57fa98fc29a079c4b14.png',
        count_mode='TOTAL',
        remarks=(
            '【召唤力】：每点【召唤力】都会强化【召唤】专属角色赋能。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '200702': Trait(
        trait_id='200702',
        trait_name='欢愉',
        trait_type=1,
        layers=(
            TraitLayer(layer=3, quality=0, trait_desc='10%幸运一击率，6%速度增幅。'),
            TraitLayer(layer=5, quality=1, trait_desc='20%幸运一击率，12%速度增幅。二星阿哈，2个装备栏，出现【阿哈小道具】。'),
            TraitLayer(layer=6, quality=2, trait_desc='30%幸运一击率，18%速度增幅。三星阿哈，3个装备栏，更妙妙的【阿哈小道具】。'),
            TraitLayer(layer=8, quality=3, trait_desc='40%幸运一击率，24%速度增幅。四星阿哈，竟然能穿4件装备？！有较高概率掉落棱彩晶矿。'),
        ),
        members=('星神★阿哈', '火花', '爻光', '砂金·戏浪', '花火', '银狼LV.999'),
        simple_desc='【欢愉】队员的幸运一击率和速度增幅提高。\n备战阶段召唤【阿哈】为小队提供增益，【阿哈】拥有初始属性并穿戴3件随机简易装备，可从商店购买【阿哈装备】拖拽给【阿哈】，与【阿哈】装备栏中的简易装备依次合成对应进阶装备。\n商店中也有概率刷出【阿哈小道具】！【阿哈】会参演阿哈时刻，并有概率掉落晶矿奖励！',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/69f83217bc9f68c03f8c05283d8c91aa.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(),
        desc_source='bwiki',
    ),
    '200802': Trait(
        trait_id='200802',
        trait_name='反击',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='反伤对攻击者造成500%基础反击伤害。【挑衅】使敌方全体受到的伤害提高20%。'),
            TraitLayer(layer=4, quality=1, trait_desc='800%倍率反伤。【挑衅】使敌方全体受到的伤害提高40%。'),
            TraitLayer(layer=6, quality=2, trait_desc='1200%倍率反伤。【挑衅】使敌方全体受到的伤害提高80%。'),
        ),
        members=('万敌', '云璃', '克拉拉', '刃', '符玄'),
        simple_desc='装备最多的前台【反击】角色成为【反击王】：更易受到攻击并【反伤】。\n进入战斗时，每个后台【反击】角色为其提供30%伤害增幅，10%生命增幅。【反击】队员可以【挑衅】敌方目标。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/bbe5df1fcc8b8c4a81e3e34b4d4e94b8.png',
        count_mode='TOTAL',
        remarks=(
            '【挑衅】：【反击】队员/【反击王】行动后积攒1点/2点充能。充满15点时，【反击王】的攻击消耗充能，并使该次攻击中生命上限最高的敌方目标立即行动，且敌方全体受到的伤害提高，持续3回合。',
            '【反伤】：基于基础反击伤害造成相应属性附加伤害，基础反击伤害随节点进度提高。反伤无法消灭敌方目标。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '200902': Trait(
        trait_id='200902',
        trait_name='能量',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='激活2名【能量】角色的终结技，【能量】队员获得25%伤害增幅。'),
            TraitLayer(layer=4, quality=1, trait_desc='激活所有【能量】角色的终结技，【能量】队员获得50%伤害增幅。'),
            TraitLayer(layer=6, quality=2, trait_desc='激活我方小队全体的终结技！【能量】队员获得100%伤害增幅。'),
        ),
        members=('姬子·启行', '开拓者', '知更鸟·晴歌', '绯英', '藿藿'),
        simple_desc='我方小队获得10%伤害增幅，并在施放终结技后积攒充能。首次充满5点后，【能量】队员立即激活终结技并获得额外伤害增幅，持续至战斗结束。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/c17221a6cca3abde0d1d2e831ebb7b28.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(),
        desc_source='bwiki',
    ),
    '201002': Trait(
        trait_id='201002',
        trait_name='治疗',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='治疗强度提高20%。'),
            TraitLayer(layer=4, quality=1, trait_desc='治疗强度提高40%。'),
            TraitLayer(layer=6, quality=2, trait_desc='60%治疗强度，我方小队获得60%伤害增幅。'),
        ),
        members=('娜塔莎', '灵砂', '白露', '罗刹', '藿藿', '风堇'),
        simple_desc='我方小队伤害减免12%。【治疗】队员的治疗强度提高。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/21edb47ee01463dd31899bd99eb809bf.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(),
        desc_source='bwiki',
    ),
    '201102': Trait(
        trait_id='201102',
        trait_name='守护',
        trait_type=1,
        layers=(
            TraitLayer(layer=2, quality=0, trait_desc='20%护盾强度。50%生命上限+100%防御力。'),
            TraitLayer(layer=3, quality=1, trait_desc='40%护盾强度。90%生命上限+160%防御力。'),
        ),
        members=('真珠', '砂金', '符玄'),
        simple_desc='我方小队护盾强度提高。【守护】队员施放终结技后，基于自身生命上限和防御力，为我方前台回复生命值。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/235d8c536a7bff8e09252221047501d6.png',
        count_mode='TOTAL',
        remarks=(
            '【守护】队员的技能会受护盾强度影响。战斗中，【守护】队员的治疗强度始终等同于护盾强度。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '300102': Trait(
        trait_id='300102',
        trait_name='双龙吟',
        trait_type=2,
        layers=(
            TraitLayer(layer=1, quality=4, trait_desc='进入战斗时，在后台区域召唤【丹恒•腾荒】。'),
            TraitLayer(layer=2, quality=4, trait_desc='1/2/3星时，可为【丹恒•腾荒】穿戴1/2/3件装备。'),
        ),
        members=('丹恒·饮月',),
        simple_desc='【丹恒•饮月】在后台区域召唤星级相同的【丹恒•腾荒】，并复制其穿戴的装备以获得相应效果，可穿戴数量随星级提高。\n【丹恒•饮月】/【丹恒•腾荒】行动后为【双龙吟】充能，充能满时合击敌人并为我方前台提供护盾。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/5a0c1a67a05d18adba7c14f4d3395916.png',
        count_mode='TOTAL',
        remarks=(
            '【双龙吟】：进入战斗时初始已计入8点。【丹恒•饮月】/【丹恒•腾荒】/【龙灵】行动后，为【双龙吟】充能2/1/1点，上限12点。充满时消耗12点，对敌方全体造成1500%基础伤害的虚数属性伤害和1500%基础伤害的物理属性伤害，并为我方前台提供等同于其生命上限30%的护盾。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '300202': Trait(
        trait_id='300202',
        trait_name='盗火行者',
        trait_type=2,
        layers=(
            TraitLayer(layer=1, quality=4, trait_desc='每个备战阶段，可将1个角色持续拖动给白厄以转化为火种，根据其价值永久获得【薪火】点数，黄金裔被转化时，额外获得30%。'),
        ),
        members=('白厄',),
        simple_desc='可将角色持续拖动给白厄以吸收火种转化为【薪火】，为自身或小队提供增益。黄金裔额外转化30%。\n战斗中出现【盗火行者】，可盗取挑战进度上限，并在进度达到上限时发动【灭世】，获得战斗胜利。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/a1bc491a1938ab7c340c25d59637b4c5.png',
        count_mode='TOTAL',
        remarks=(
            '【薪火】：在前台时，每1点【薪火】使自身获得2.0%伤害增幅，2.0%速度增幅。在后台时，每1点【薪火】为小队提供3.0%伤害增幅。',
            '【盗火行者】：变身为卡厄斯兰那后，召唤速度为200的【盗火行者】，行动时攻击敌方全体，造成等同于卡厄斯兰那1000%攻击力的物理属性伤害，并使挑战进度上限降低3%，最多18%。挑战进度达到上限时，发动【灭世】，获得战斗胜利。\n每持有1点【薪火】，盗火行者的速度提高1%，伤害倍率提高10%。',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '300302': Trait(
        trait_id='300302',
        trait_name='巡海游侠',
        trait_type=2,
        layers=(
            TraitLayer(layer=1, quality=4, trait_desc='任命1名前台角色为【巡海游侠】。'),
            TraitLayer(layer=2, quality=4, trait_desc='每名【巡海游侠】提供12%伤害增幅，12%速度增幅，2/3/4星角色提供2/4/8倍。'),
        ),
        members=('不死途',),
        simple_desc='不死途在场时，选择1名前台角色，将其任命为【巡海游侠】，【巡海游侠】们的星级会提高他们的伤害增幅和速度增幅。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/65343a5ae2627977158aa9c1278f0a81.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(),
        desc_source='plaza',
    ),
    '300402': Trait(
        trait_id='300402',
        trait_name='黑市主理人',
        trait_type=2,
        layers=(
            TraitLayer(layer=1, quality=4, trait_desc='1/2/3星翡翠会出售1/2/3种随节点刷新的普通商品。'),
        ),
        members=('翡翠',),
        simple_desc='作为货币战争主理人，翡翠利用职务之便，为你打开可购买各类道具的黑市商店。\n黑市商店出售一款可无限次购买的招牌商品，和一些随节点刷新的轮换商品。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/110b153228307f0f1db2243513694248.png',
        count_mode='TOTAL',
        remarks=(
            '宇宙市场瞬息万变，每局游戏都会提供不同的招牌商品！',
        ),
        variants=(),
        desc_source='bwiki',
    ),
    '300502': Trait(
        trait_id='300502',
        trait_name='机心巧匠',
        trait_type=2,
        layers=(
            TraitLayer(layer=1, quality=4, trait_desc='克拉拉为史瓦罗提供多种改装模组，拥有任意颜色的改装模组时，同色改装出现的概率会提高。\n每拥有1个改装，克拉拉的伤害增幅提高6%。'),
        ),
        members=('克拉拉',),
        simple_desc='每进入2个新节点，克拉拉就可对史瓦罗进行强化改装，提供多种方向的强力效果。\n克拉拉心灵手巧，上场时立即进行首次强化改装，前3次改装仅需进入1个新节点就可触发。',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/b7c53156722a67f789f652e22cd65f65.png',
        count_mode='TOTAL',
        remarks=(),
        variants=(),
        desc_source='bwiki',
    ),
    '300602': Trait(
        trait_id='300602',
        trait_name='幻乐之主',
        trait_type=2,
        layers=(
            TraitLayer(layer=1, quality=4, trait_desc='星神★阿哈提升费用时，祂在商店中的神迹效果也逐渐变强。'),
        ),
        members=('星神★阿哈',),
        simple_desc='获取星神★阿哈可积攒【幻月之力】，以提高祂的费用。借助【幻月游戏】或【欢愉】的角色总星级，阿哈寻回属于祂的星神之力，升格为7费的欢愉星神！\n\n星神★阿哈的目光垂落于商店，欢愉神迹随之降临：商店中出现阿哈的神迹、更幸运的阿哈小道具与更高费用的角色！',
        trait_icon='https://act-webstatic.mihoyo.com/darkmatter/hkrpg/prod_gf_cn/item_icon_ubd4re/5a25c6a8aad4ecb6664140756dff3932.png',
        count_mode='TOTAL',
        remarks=(
            '【4费】：【欢愉】羁绊提供的【阿哈小道具】变得更好。\n进入新节点时，商店中的1名角色变为提升1费的角色，不超过星神★阿哈的费用。\n商店中开始出现星神★阿哈的【神迹】！\n【5费】：2名角色变为提升1费的角色。\n【7费】：星神归位！可以提升星神★阿哈的星级，【神迹】升格！',
        ),
        variants=(),
        desc_source='bwiki',
    ),
}

# members 口径(可组队员):官方 role_ids 经角色注册表翻译,is_hide=True
# 条目过滤(召唤物不算成员),同名多档合并为角色。
# 召唤型激活特例(双龙吟类激活 = 上场成员 + 后台召唤物,通用人数计数不适用)。
trait_by_name: dict[str, Trait] = {t.trait_name: t for t in TRAITS.values()}
