"""货币战争 胜率模型特征工程(win_model M1):从 decisions 帧 ``state.deployed``(战前上场名单,角色级)提取训练特征——BoW 角色计数/星级分布/羁绊档位计数/装备件数/total_cost 完成度代理;node_type 等非 deployed 派生特征由训练表侧 join 提供,见 ``features_from_deployed`` docstring 的消费契约。
本模块纯函数(无 I/O / 无游戏依赖),sim 与离线训练脚本共用;训练管线/特征列序 = skills/sr-od-dev-currency-war/scripts/win_model_m1.py。
数值口径:阵营计数复用 ``cw_battle_calib._board_factions_of``(factions+schools 并计);档位调 ``cw_bond_equips.achieved_tiers``(判法在羁绊注册表);只数三星的羁绊(千星商会)激活计数另调 ``cw_bond_equips.recount_activation``(要数 3 星的和戴星徽的);角色费用读 ``_CW.get_char(name).cost``。
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from sr_od.application.currency_war.kernel.cw_battle_calib import _board_factions_of
from sr_od.application.currency_war.kernel.cw_bond_equips import (
    achieved_tiers,
    counts_star3_only,
    recount_activation,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()


def _tier_of(faction: str, count: int) -> int:
    """单个羁绊激活到第几档(0 = 一档没亮;单一源 = ``cw_bond_equips.achieved_tiers``:
    档位亮不亮看注册表的 ``count_mode``,恰好型的羁绊要计数等于档位)。
    """
    return achieved_tiers(faction, count)


def features_from_deployed(deployed: list[dict]) -> dict[str, Any]:
    """战前上场名单 → 胜率模型特征 dict(win_model M1)。输入 decisions 行 ``state.deployed``(每项含 ``char_id/star/equips/corner_equip/slot``,缺字段容忍——旧档案缺 ``corner_equip`` 当没有;空 ``char_id`` = 占位槽,不计入任何计数);输出 JSON 可序列化 dict。
    各键:char_count/bow;star_sum/star_hist({1:..,2:..,3:..});equip_count(卡片下面装备位的件数,当前语料零方差〔仅 1.1% 非空〕,训练侧可按需排除);total_cost(完成度代理:注册表 cost = 起始费,升星升费未建模,系统性低估高星阵容);unknown_char_count(char_id 非空但不在注册表,识别形变残留,>0 时 bow/total_cost 有漏计);faction_counts(factions+schools 并计);tier_hist({1:..,2:..,3:..,4:..})/max_tier/tier3_count(tier_hist 中档位==3 的个数)。
    千星商会类只数三星羁绊按激活计数(含戴星徽的、只数 3 星的),可能进了档位却不在 ``faction_counts``;⚠️ node_type 不在输出(它是训练表侧 join 的强先验特征,非 deployed 派生量),消费侧拼特征向量须显式加入 node_type(训练表已由 ``win_model_build_table.py`` join 带上该列)。
    """
    bow: dict[str, int] = {}
    star_hist: dict[int, int] = {}
    star_sum = 0
    equip_count = 0
    total_cost = 0
    unknown_char_count = 0

    for d in deployed or []:
        cid = (d.get('char_id') or '').strip()
        if not cid:
            continue  # 占位槽(空 char_id)不计
        bow[cid] = bow.get(cid, 0) + 1
        star = d.get('star') or 0
        star_sum += star
        star_hist[star] = star_hist.get(star, 0) + 1
        equip_count += len(d.get('equips') or [])
        ch = _CW.get_char(cid)
        if ch is None:
            unknown_char_count += 1
        else:
            total_cost += ch.cost

    # 阵营计数复用 sim 生产口径(dict → attr shim,零复制)
    shim = [SimpleNamespace(char_id=(d.get('char_id') or '').strip())
            for d in (deployed or [])]
    faction_counts: dict[str, int] = _board_factions_of(shim)

    # 只数三星的羁绊要数 3 星的和戴星徽的:垫片带上星级、装备和左上角件
    # (旧档案条目缺 ``corner_equip`` 键当没有),和其余各处调同一个激活计数函数
    full_shim = [SimpleNamespace(char_id=(d.get('char_id') or '').strip(),
                                 star=d.get('star'),
                                 equips=list(d.get('equips') or []),
                                 corner_equip=d.get('corner_equip'))
                 for d in (deployed or []) if (d.get('char_id') or '').strip()]
    activation: dict[str, int] = recount_activation(full_shim)

    tier_hist: dict[int, int] = {}
    max_tier = 0
    for faction in sorted(set(faction_counts)
                          | {t for t in activation if counts_star3_only(t)}):
        count = (activation.get(faction, 0) if counts_star3_only(faction)
                 else faction_counts.get(faction, 0))
        t = _tier_of(faction, count)
        if t > 0:
            tier_hist[t] = tier_hist.get(t, 0) + 1
            max_tier = max(max_tier, t)

    return {
        'char_count': sum(bow.values()),
        'bow': bow,
        'star_sum': star_sum,
        'star_hist': {str(k): v for k, v in sorted(star_hist.items())},
        'equip_count': equip_count,
        'total_cost': total_cost,
        'unknown_char_count': unknown_char_count,
        'faction_counts': faction_counts,
        'tier_hist': {str(k): v for k, v in sorted(tier_hist.items())},
        'max_tier': max_tier,
        'tier3_count': tier_hist.get(3, 0),
    }
