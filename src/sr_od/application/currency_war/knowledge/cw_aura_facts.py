"""主角光环团队规模代价事实(知识层;注册表效果原文派生)。
游戏机制:团队规模上限「X/Y」约束的是各单位占用之和,不是单位数——光环持有者上场时 X = 单位数 + 1;
板满后再选此类光环即超限(X > Y),出战被游戏静默拒绝。
规模代价自注册表效果原文 import 期派生,勿手编,注册表重跑自动传导;派生失配由测试暴露。
依赖方向:仅 import 数据注册表,不 import 任何决策符号。
"""
from __future__ import annotations

import re

from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 每个单位的基础团队规模占用(无光环加成时的缺省;也是未知名 / None 的缺省——
#: 代价缺省永远落在「不额外占用」侧,不虚构超限)。
DEFAULT_TEAM_SIZE_PER_UNIT: int = 1

#: 效果原文 → 规模代价(官方措辞「占用N团队规模」;括号捕获 N)。
_TEAM_SIZE_RE = re.compile(r'占用(\d+)团队规模')


def _derive() -> dict[str, int]:
    """注册表效果原文 → {光环标准名: 占用规模}(仅收原文明说代价的光环)。"""
    table: dict[str, int] = {}
    for x in _CW.spot_lights:
        m = _TEAM_SIZE_RE.search(x.desc)
        if m is not None:
            table[x.name] = int(m.group(1))
    return table


#: 主角光环 → 团队规模占用数(import 期派生;不在表内的光环 = 缺省 1)。
AURA_TEAM_SIZE_COST: dict[str, int] = _derive()


def aura_team_size_cost(aura_name: str | None) -> int:
    """主角光环持有者上场时的团队规模占用数(无光环 / 未知名 → 缺省 1)。
    调用方只需回答「持有者是否上场」:不在场(备战席 / 闭关离场)不产生额外占用,按缺省计。
    """
    if aura_name is None:
        return DEFAULT_TEAM_SIZE_PER_UNIT
    return AURA_TEAM_SIZE_COST.get(aura_name, DEFAULT_TEAM_SIZE_PER_UNIT)
