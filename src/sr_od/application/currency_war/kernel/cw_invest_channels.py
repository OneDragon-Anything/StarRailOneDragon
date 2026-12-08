"""货币战争 投资通道派生:投资环境/策略 → 目标线加分。通道档值:②定向刷新率(概念股)+300;
③星徽(邀请类目/策略「【X星徽】」原文)+150(实证近硬绑升 +750,见 ``EVIDENCE_UPGRADE``);
④期货任务链(契约)+300;⑤引擎手编表 +150;①送人跳过(证据分量自动覆盖);通用类 0;
专家类目走顾问入商店通道(见 ``ENV_ADVISOR_CHARS``)。加分按羁绊命中:∈ 线档 0 键 = 全档,
仅 ∈ 档 ≥1 或 flex = 降档(强→+30/中→0),未命中 0;``DEFINING_CARDS`` 点名登记不走羁绊命中。入口先 ``normalize_invest_name`` 归一。
"""
from __future__ import annotations

import re

from sr_od.application.currency_war.kernel.cw_investments import (
    INVESTMENT_ENVS,
    INVESTMENT_STRATEGIES,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_line_scales import (
    INVEST_DEFINING,
    INVEST_MID,
    INVEST_SOFT,
    INVEST_STRONG,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

#: 实证覆盖升档表:键 = (规范卡名, 线名);值 = 升强档 +750,覆盖通道③默认 +150。
#: 出处 = final_comps/README.md A3 开局信号分层。V4.7 换季原卡全部退场,表暂空,
#: 新卡实证升档随 final_comps 证据链重建后重采。
EVIDENCE_UPGRADE: dict[tuple[str, str], int] = {
}

#: 定义卡表:「拿到即定义线」的手编登记(效果原文解析不出,逐条人工判定)。
#: 键 = 策略规范名;值 = (线名, 依据)。V4.7 换季原卡全部退场,表暂空,
#: 新卡定义登记随 final_comps 证据链重建后重采。
DEFINING_CARDS: dict[str, tuple[tuple[str, ...], str]] = {
}

#: ⑤引擎匹配手编表:战斗增益策略 → 羁绊键,走羁绊命中/降档规则;随机类记 0。
#: v4.7 换赛季:原 value 轴为 V4.4 羁绊名(量子同频×2/减益),均入退场档,命中规则在新注册表下永不命中——
#: 不为消失键换名续命,待按新版本效果重采;未命中键归 0 不炸。
ENGINE_SYNERGY_FACTIONS: dict[str, tuple[str, ...]] = {
}
# 通道②③④与⑤引擎表按羁绊键命中,不分引擎结算方向(列车系两套档 0 同键加分相同,属预期);
# 未来引擎表新增条目按 ``cw_affinity_table.LINE_ENGINE_KIND`` 轴挂。

#: 环境类目 → 通道档:经济/规则/时代三类目不在表 = 线分 0;
#: 专家类目走顾问入商店通道——见 ``_advisor_line_bonus``。
_ENV_CATEGORY_TIER: dict[str, int] = {
    '概念股': INVEST_STRONG,   # ②定向刷新率
    '邀请': INVEST_MID,        # ③星徽
    '契约': INVEST_STRONG,     # ④期货任务链
}

#: 特邀专家顾问入商店卡 → 顾问角色名(效果原文「获得专家顾问【X】,并使其在本局游戏中加入商店」直读)。
#: 档位 = 中档 +150:顾问卡只有入池效果(不免费入席、需付费购买、不提率),比概念股弱一档。
#: 目标线 = 顾问角色羁绊(factions∪schools)∩ 线核心键,同 ``_faction_hit_bonus`` 降档规则(flex 归 0)。
ENV_ADVISOR_CHARS: dict[str, str] = {
}

#: 策略侧专家顾问卡 → 顾问角色名(与 env 侧同一「顾问入商店」语义;
#: 效果原文同款句式直读)。查序在定义卡/引擎匹配/星徽之后——
#: 定义卡短路优先于本表,同卡双登防重。
STRATEGY_ADVISOR_CHARS: dict[str, str] = {
}

#: 顾问名待验证映射表(仿 ``cw_affinity_table.BOSS_NAME_PENDING``:不静默丢):
#: 效果原文点名顾问而角色注册表无此名时的挂核登记,核归位后
#: 入 :data:`STRATEGY_ADVISOR_CHARS`;核前期持有 0 分(无羁绊可查)。
ADVISOR_NAME_PENDING: dict[str, str] = {
}

#: 策略效果原文的星徽授予模式(通道③:「获得…【X星徽】」直读)。
_EMBLEM_PATTERN = re.compile(r'【(.{1,8}?)星徽】')


def _faction_hit_bonus(faction: str, tier: int, comp) -> int:
    """羁绊命中档判定:faction ∈ 目标线档 0 键 → 全档值;
    仅 ∈ 档 ≥1(加分层)或 ``flex_factions`` → 降档(强档 → 软档 +30/中档 → 0);未命中 → 0(通用卡)。
    """
    if not faction:
        return 0
    core_keys = set(comp.core_faction_reqs)
    if faction in core_keys:
        return tier
    if faction in comp.bonus_faction_reqs \
            or faction in (comp.flex_factions or ()):
        return INVEST_SOFT if tier >= INVEST_STRONG else 0
    return 0


def _advisor_line_bonus(advisor_name: str, comp) -> int:
    """顾问入商店通道(档位与目标线语义见 ``ENV_ADVISOR_CHARS`` 表注):顾问角色羁绊 ∩ 线核心键 → 中档;
    仅 flex → 0(中档降档规则);顾问角色不在注册表 → 0(fail 方向不误伤)。"""
    ch = _CW.get_char(advisor_name)
    if ch is None:
        return 0
    return max((_faction_hit_bonus(f, INVEST_MID, comp)
                for f in (*ch.factions, *ch.schools)), default=0)


def env_line_bonus(env_name: str, comp) -> int:
    """投资环境 → 单线加分(线分「投资环境分」分量;通道②③④按类目派生;
    专家类目 = 顾问入商店通道,见 :func:`_advisor_line_bonus`)。"""
    norm = normalize_invest_name(env_name)
    upgraded = EVIDENCE_UPGRADE.get((norm, comp.name))
    if upgraded is not None:
        return upgraded
    e = INVESTMENT_ENVS.get(norm)
    if e is None:
        return 0
    if e.category == '专家':
        advisor = ENV_ADVISOR_CHARS.get(norm)
        return _advisor_line_bonus(advisor, comp) if advisor else 0
    tier = _ENV_CATEGORY_TIER.get(e.category)
    if tier is None:
        return 0   # 通用类(经济/规则/时代):线分 0
    return _faction_hit_bonus(e.faction, tier, comp)


def strategy_line_bonus(strategy_name: str, comp) -> int:
    """投资策略 → 单线加分(线分「投资策略分」分量/选卡方向分)。查序 = 实证覆盖升档 → 定义卡 → 引擎匹配表 →
    星徽效果原文 → 顾问通道(定义卡/引擎表在前短路防双计);①送人跳过(证据分自动覆盖);②④策略侧现无对应条目。
    未注册名 → 0(OCR 形变先经 ``normalize_invest_name`` 归一,fail 方向 = 0 分不误伤)。
    """
    norm = normalize_invest_name(strategy_name)
    upgraded = EVIDENCE_UPGRADE.get((norm, comp.name))
    if upgraded is not None:
        return upgraded
    defining = DEFINING_CARDS.get(norm)
    if defining is not None and comp.name in defining[0]:
        return INVEST_DEFINING
    st = INVESTMENT_STRATEGIES.get(norm)
    if st is None:
        return 0
    factions = ENGINE_SYNERGY_FACTIONS.get(norm)
    if factions:
        return max((_faction_hit_bonus(f, INVEST_MID, comp)
                    for f in factions), default=0)
    emblems = set(_EMBLEM_PATTERN.findall(st.effect))
    if emblems:
        return max((_faction_hit_bonus(f, INVEST_MID, comp)
                    for f in emblems), default=0)
    advisor = STRATEGY_ADVISOR_CHARS.get(norm)
    if advisor:
        return _advisor_line_bonus(advisor, comp)
    return 0


def env_line_bonuses(env_name: str) -> dict[str, int]:
    """环境名 → {线名: 加分}(全库扫描;flow 遥测/观测诊断查询面)。"""
    from sr_od.application.currency_war.kernel.cw_comps import COMP_LIBRARY
    norm = normalize_invest_name(env_name)
    return {c.name: v for c in COMP_LIBRARY
            if (v := env_line_bonus(norm, c)) > 0}


def env_strong_lines(env_name: str) -> tuple[str, ...]:
    """环境名 → 全档命中线名元组(羁绊 ∈ 线档 0 才算;加分层与 flex 弱关联线不入)——本函数回答「是否定向」,
    与线分的 flex 降档规则分工(线分回答「值几分」,flex 仍值软档分);供阵容冲突护栏取指向集。
    """
    from sr_od.application.currency_war.kernel.cw_comps import COMP_LIBRARY
    norm = normalize_invest_name(env_name)
    e = INVESTMENT_ENVS.get(norm)
    if e is None or e.category not in _ENV_CATEGORY_TIER or not e.faction:
        return ()
    out: list[str] = []
    for comp in COMP_LIBRARY:
        if e.faction in set(comp.core_faction_reqs):
            out.append(comp.name)
    return tuple(out)


def strategy_line_bonuses(strategy_name: str) -> dict[str, int]:
    """策略名 → {线名: 加分}(全库扫描;flow 遥测喂入的查询口,判读口径 = 通道派生线分加分,非 0..1 亲和权重)。"""
    from sr_od.application.currency_war.kernel.cw_comps import COMP_LIBRARY
    norm = normalize_invest_name(strategy_name)
    return {c.name: v for c in COMP_LIBRARY
            if (v := strategy_line_bonus(norm, c)) > 0}


def _validate_manual_tables() -> None:
    """构建校验(import 即炸):手编表卡名必须落在对应注册表,防版本改名后静默失联;
    顾问表卡名落对应注册表,顾问角色名必须 ∈ 角色注册表(写错名 = 通道静默 0)。"""
    from sr_od.application.currency_war.data.cw_dropped_names import (
        GUARD_CHARACTER_ROSTER,
    )
    for card, line in EVIDENCE_UPGRADE:
        if card not in INVESTMENT_ENVS and card not in INVESTMENT_STRATEGIES:
            raise ValueError(f'实证覆盖升档表孤儿卡名(注册表无此卡):{card!r}')
        if not _line_exists(line):
            raise ValueError(f'实证覆盖升档表孤儿线名:{line!r}')
    for card, (lines, _why) in DEFINING_CARDS.items():
        if card not in INVESTMENT_STRATEGIES:
            raise ValueError(f'定义卡表孤儿卡名(策略注册表无此卡):{card!r}')
        for line in lines:
            if not _line_exists(line):
                raise ValueError(f'定义卡表孤儿线名:{line!r}')
    for card in ENGINE_SYNERGY_FACTIONS:
        if card not in INVESTMENT_STRATEGIES:
            raise ValueError(f'引擎匹配表孤儿卡名(策略注册表无此卡):{card!r}')
    for card in ENV_ADVISOR_CHARS:
        if card not in INVESTMENT_ENVS:
            raise ValueError(f'env 顾问表孤儿卡名(环境注册表无此卡):{card!r}')
        if ENV_ADVISOR_CHARS[card] not in GUARD_CHARACTER_ROSTER:
            raise ValueError(
                f'env 顾问表角色不在角色注册表:{card!r}×{ENV_ADVISOR_CHARS[card]!r}')
    for card in STRATEGY_ADVISOR_CHARS:
        if card not in INVESTMENT_STRATEGIES:
            raise ValueError(f'策略顾问表孤儿卡名(策略注册表无此卡):{card!r}')
        if STRATEGY_ADVISOR_CHARS[card] not in GUARD_CHARACTER_ROSTER:
            raise ValueError(
                f'策略顾问表角色不在角色注册表:{card!r}×{STRATEGY_ADVISOR_CHARS[card]!r}')


def _line_exists(line_name: str) -> bool:
    from sr_od.application.currency_war.kernel.cw_comps import get_comp
    return get_comp(line_name) is not None


_validate_manual_tables()
