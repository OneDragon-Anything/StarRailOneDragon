"""货币战争 · 桥线池——纯数据表(消费 = cw_intention / cw_line_defs)。
手维护调研数据:数据候选来自战力表 P1/P2 榜 + transition_combos 调研的 fixed/core 三档。
桥线 = 线库的短线子集(无终局形态,只有位面内配方)。
字段语义:fixed 缺 = 不选此桥(判据级);core = 重合度计分的主力件;flex = 凑数位;
engine_bonds = 该桥凑的羁绊(战力表键的组成部分);budget = 预期成型金币(全员 1-2 费)。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class BridgeCombo:
    """一条桥线(位面内配方;引擎乐高式拆分 + 三档角色构成)。"""
    bridge_id: str
    engine_bonds: dict[str, int]          # 要凑的羁绊档
    fixed: list[str]                      # 100% 件(缺=不选)
    core: list[str]                       # 准固定(重合度计分)
    flex: list[str] = field(default_factory=list)   # 凑数
    budget: int = 6                       # 预期成型金
    phase: str = 'P1'                     # 主力位面


# : 桥线池(调研数据,顺序无行为面,消费面按键集精确匹配)。数据底 = 81/41/31 篇攻略。
# : 版本口径 = V4.0+:V3.7「仙舟+DOT」桥在 V4.0+(A830+)不提升羁绊基础伤害,
# : 怪血翻倍而 DOT 不涨,3仙舟+2DOT 过渡不稳;过渡框架见 sources/V4.0-4.4_公共_难度攻略.md §中期过渡。
BRIDGE_POOL: list[BridgeCombo] = [
    BridgeCombo(
        bridge_id='xianzhou_dot',
        engine_bonds={'仙舟': 3, '持续伤害': 2},
        fixed=['爻光'],
        core=['藿藿', '丹恒·饮月', '艾丝妲', '椒丘'],
        flex=['卡芙卡', '忘归人'],
        budget=6,
        phase='P1',
    ),
    BridgeCombo(
        bridge_id='xianzhou_train',
        engine_bonds={'仙舟': 3, '列车同行': 2},
        fixed=['藿藿', '爻光'],
        core=['丹恒·饮月', '三月七'],
        flex=['丹恒·腾荒', '星期日'],
        budget=7,
        phase='P1',
    ),
    BridgeCombo(
        bridge_id='train_dot',
        engine_bonds={'列车同行': 2, '持续伤害': 2},
        fixed=['丹恒·饮月'],
        core=['三月七', '椒丘', '艾丝妲'],
        flex=['卡芙卡', '赛飞儿'],
        budget=5,
        phase='P1',
    ),
    # 狼狩/贝洛伯格体系不入桥池(四体系封闭);贝洛伯格只在希儿系判据
    # `_seele_system_activated` 内保留计数,不作独立伤害源。
]

#: P2 桥(列车4+护盾3=40 篇验证的 P2→P3 平滑桥;攻略 P2 榜)
BRIDGE_POOL_P2: list[BridgeCombo] = [
    BridgeCombo(
        bridge_id='train4_shield3',
        engine_bonds={'列车同行': 4, '护盾': 3},
        fixed=['姬子·启行', '三月七'],
        core=['丹恒·腾荒', '砂金', '杰帕德'],
        flex=['星期日', '符玄'],
        budget=20,
        phase='P2',
    ),
]


# : 本表为调研期手选(逐篇提取 fixed/core 三档),版本更新靠人重跑调研,不是运行时从战力表自动派生;
# : 「数据派生」只指 P1/P2 榜数据决定哪些组合够格入池,入池后的角色构成是调研产物。

#: 构造期一致性断言:combo.phase 必须与所在池一致(S3)
for _pool, _ph in ((BRIDGE_POOL, 'P1'), (BRIDGE_POOL_P2, 'P2')):
    for _c in _pool:
        assert _c.phase == _ph, f'{_c.bridge_id} phase 与所在池不符'
