"""敌人词缀「穿戴条件谓词」结构化载体(派生缓存,带交叉核对义务)。

**与散文注册表互不触碰**(结构批/采集批各管各的):散文注册表
(``svc.affix_effects`` = assets/game_data/cw_enemy/affix_effects.json)由运行时
采集批整文件重写,结构化条目混入其中会被下次重写冲掉——
散文文件只随采集批更新,本文件(现 = equip 环境的缓存视图 + 检查逻辑)只随结构批/交叉核对批更新。

真值与缓存的关系:散文注册表(affix_effects.json)= 真值源;
结构值(affix_wear_semantics.json)= 带交叉核对义务的派生缓存。``prose_ref`` = 词缀名基准,指向散文
注册表同名词缀键。游戏改罚值时散文更新而本缓存 divergent → 首次消费交叉核对锁(测试)与
D-81 守卫拦截,禁止静默沿用旧值;交叉核对为采集批常设项。

已登记词缀集判定规则(消费侧):结构化条目存在 ∧
``wear_predicate`` 非空 ∧ ``penalty_side == 'output'`` 才进词缀条件优先层
——缺结构化条目的散文词缀不进(防解析散文)。

邻接排除族(谓词与「穿戴件数」同族但本体非穿戴,显式排除防检测面一般形误扫,
见 ``EXCLUDED_ADJACENT_AFFIXES``):
- 挫其锋芒(谓词 = 伤害减免属性未达阈,减益面);
- 形单影只(谓词 = 未激活羁绊数;现建模只含「免罚」半边)。
"""
from __future__ import annotations

from sr_od.services.currency_war.currency_war_def import AffixWearSemantics
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

# 数据来源 = 货币战争 service(结构表在 affix_wear_semantics.json,散文真值在 affix_effects.json);
# 本文件保留检测/排除常量与互检逻辑,模块级名字不变,消费方零改动
_CW = CurrencyWarService()

AFFIX_EFFECTS = _CW.affix_effects
WEAR_AFFIX_SEMANTICS: dict[str, AffixWearSemantics] = _CW.wear_affix_semantics

#: 检测面排除表(邻接/异域条目:关键词会命中但**不进本层**,显式点名
#: 防一般形误扫;每条带排除理由,新排除须先过结构批)。
EXCLUDED_ADJACENT_AFFIXES: dict[str, str] = {
    '挫其锋芒': '谓词=伤害减免属性阈,减益面(点名排除族)',
    '形单影只': '谓词=未激活羁绊数,羁绊面(点名排除族)',
    '高费审美': '谓词=角色费用档,伤害衰减但非穿戴条件',
    '低费审美': '谓词=角色费用档,伤害衰减但非穿戴条件',
    '以人为本': '无条件全队效果(羁绊/投资策略基础伤害衰减),非穿戴条件',
    '库藏生锈': '走 row4 豁免行专属判据(registry RUST_AFFIX_NAME),非本层谓词载体',
}

#: 检测面关键词族(「互检显警」):散文命中穿戴/伤害衰减类
#: 关键词但无同名结构条目 → 显警。'件装备' 取窄于裸「件」防噪声。
_COVERAGE_KEYWORDS: tuple[str, ...] = ('穿戴', '件装备', '伤害变为')


def check_wear_semantics_coverage() -> list[str]:
    """散文注册表 ↔ 结构化载体互检(检测面;纯函数)。

    两个方向的显警(返回警告文案列表,空 = 无缺口):
    - 正向:散文命中关键词族 ∧ 无同名结构条目 ∧ 不在排除表 → 疑似新词缀
      漏建模(显警保留证据,不静默);
    - 反向:结构条目在散文中无同名行 → 孤儿缓存(散文重写后词缀更名/删除)。

    值差异不在此拦截(散文不可靠机读)——走首次消费交叉核对锁(测试)与
    D-81 守卫(采集批 divergent 拦截)。消费点 = kernel/cw_equip_env.
    output_penalty_release_active(每 op 一次;dict 扫描,量级 = 词缀
    总数,零性能顾虑)。
    """
    warnings: list[str] = []
    for name, prose in AFFIX_EFFECTS.items():
        if name in WEAR_AFFIX_SEMANTICS or name in EXCLUDED_ADJACENT_AFFIXES:
            continue
        if any(k in prose for k in _COVERAGE_KEYWORDS):
            warnings.append(
                f'词缀[{name}]散文命中穿戴/伤害衰减关键词但无结构条目'
                f'(疑似漏建模,未登记进排除表): {prose}')
    for name in WEAR_AFFIX_SEMANTICS:
        if name not in AFFIX_EFFECTS:
            warnings.append(f'结构条目[{name}]在散文注册表无同名行(孤儿缓存)')
    return warnings
