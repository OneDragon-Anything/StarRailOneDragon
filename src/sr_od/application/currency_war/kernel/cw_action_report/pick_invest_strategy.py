"""货币战争动作上报:投资策略选择(report_action_pick_invest_strategy_param)。

即时上报形态(skills/sr-od-dev-currency-war/references/flow/action-op.md §1 用户裁定增补 2:选择动作执行按成功处理,
点完立即上报把结果写进 game state):动作 op 机械链(点选中 → 点确认)
发出后调用本函数,一次调用 = 完整结果写入——整支走获得链
``gain_invest_strategy``(无效载荷拒绝 → active_strategies 按名字去重
追加 → 效果账本登记分支 → ``on_strategy_gained`` 效果分派,权威版本 =
kernel/cw_gain_chain.py 模块 docstring)。本包 → 状态容器单向依赖。

**后果声明**(动作后果声明化详设 world-decl.md §2 表 #8):applied 出口
构造 ``WorldDecl``(trigger = ``pick_invest_strategy``;``next_screen`` =
当前节点屏,推导 = :func:`node_screen_now`——选卡结束 = 返回被 offer
压住的节点窗底层屏,遭遇/补给/boss 槽各归其档,备战档 = battle/reward
槽的映射结果),转移事件广播随本动作单轨切换摘除。
"""
from __future__ import annotations

import random
from typing import Any

from sr_od.application.currency_war.kernel.cw_gain_chain import (
    gain_invest_strategy,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    LogicOutcome,
    _emit_defect,
    _validate_sig,
    candidate_unknown_slots,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    INVEST_GROUP_TAKE_BOTH_TITLE,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

#: 强制选了认不出的卡时落的语义申报行(非缺陷,不入 DEFECT 词表)。
FORCED_UNKNOWN_PICK: str = 'forced_unknown_pick'
#: 拒单码与证据行里的域名。
_DOMAIN: str = 'invest_strategy_opts'
#: 投资策略声明的推进分派类别(正本 = skills/sr-od-dev-currency-war/references/flow/action-op.md §4 转移动作声明终表;封闭集单一源 = sim 后端
#: advance 分派表键集,值零新词沿用现役动作名)。
_DECL_TRIGGER: str = 'pick_invest_strategy'


def _canon_invest_name(name: str) -> str:
    """归一卡名(全角冒号→半角 OCR 形变 + 注册表归一;注册表规范名键域)。
    链内入口会再 normalize(幂等)。"""
    from sr_od.application.currency_war.kernel.cw_investments import (
        normalize_invest_name,
    )
    return normalize_invest_name((name or '').replace('：', ':'))


def taken_strategy_slots(slot: int, groups: tuple[tuple[str, tuple[int, ...]], ...] | None,
                         option_count: int) -> tuple[int, ...]:
    """选了第 ``slot`` 张卡,实际拿到手的是哪几张(1 基卡位,升序;纯函数)。

    ``groups`` = 对局状态里的分组(``invest_strategy_groups``)。``None`` = 没观察到分组,``()`` = 不分组,都只拿 ``slot`` 这一张。
    ``slot`` 在「两个都带走」组里 → 整组的卡位都返回。那组的卡位超出名单范围 = 分组和名单对不上,AssertionError。
    """
    for title, cards in groups or ():
        if title != INVEST_GROUP_TAKE_BOTH_TITLE or not cards:
            continue
        taken = tuple(sorted(int(card) for card in cards))
        if taken[-1] > option_count:
            raise AssertionError(
                f'[cw-pick-invest-strategy] 「{INVEST_GROUP_TAKE_BOTH_TITLE}」组和候选名单对不上: '
                f'组内卡位={taken}, 可用槽位=1..{option_count}')
        return taken if slot in taken else (slot,)
    return (slot,)


def report_action_pick_invest_strategy_param(
        gs: GameState, param: Any, sig: ChannelSig, *,
        rng: random.Random | None = None,
        session: object | None = None) -> LogicOutcome:
    """投资策略选择上报(即时形态):按成功应用完整结果。

    - 按 1 基 ``param.slot`` 读 ``gs.invest_strategy_opts`` 取卡名再归一
      (名单缺席或槽位越界 → AssertionError);归一后空/'?' = 无效载荷,
      链内零写 + 缺陷留存证据;
    - 目标格(分组形态 = 它所在的「两个都带走」组的全部格)有认不出的卡:
      参数没带 ``force_unknown`` = 拒单 ``target_unknown:invest_strategy_opts[<格号>]``(多格逗号连),
      这道守卫对所有调用方生效(标记不是名字,不能进获得链);带了照常受理,但选了哪个策略记不了 ——
      认不出的那几张不入 ``active_strategies``,同组里认得出的卡照常入账,只落一行语义申报,
      之后也没有画面读数会补这一笔;
    - 分组形态(``gs.invest_strategy_groups``)下 ``slot`` 落在「两个都带走」组里 = 整组每张卡
      各走一遍获得链(:func:`taken_strategy_slots`);其余情况只入账 ``slot`` 这一张;
    - ``session`` = 策略会话(效果账本登记分支消费;kernel 禁自取上下文,
      由动作 op 显式传入;``None`` = 登记分支跳过[局外/测试形态],字段写
      照常);
    - ``rng`` = 采样注入(sim 可播种;缺省链内生成);
    - 出参 applied=True = 受理;reason = ``gain_chain_applied``(获得链
      结果可辨形态,投资双支对齐;强制分支 = ``forced_unknown:`` 开头,动作 op
      按「没记的账」接进状态文案);出口构造后果声明
      (:data:`_DECL_TRIGGER`,next_screen = :func:`window_stable_screen_now`
      窗稳态预测——offer 选完 overlay 关闭回备战,游戏自动弹出商店,
      改节点序列环境下为遭遇模态屏,推导单一源收尾)。
    """
    _validate_sig(sig, ('logic_action',))
    opts = gs.invest_strategy_opts.value
    if not opts or not (1 <= param.slot <= len(opts)):
        raise AssertionError(
            f'[cw-pick-invest-strategy] 投资策略候选名单缺席或槽位越界: '
            f'slot={param.slot}, 可用槽位=1..{len(opts) if opts else 0}, '
            f'invest_strategy_opts={opts!r}')
    from sr_od.application.currency_war.kernel.cw_action_report import (
        action_sampling_rng,
    )
    sample_rng = action_sampling_rng('pick_invest_strategy', rng)
    taken = taken_strategy_slots(param.slot, gs.invest_strategy_groups.value, len(opts))
    unknown = set(candidate_unknown_slots(opts))
    hit = sorted(set(taken) & unknown)
    slots_to_gain = taken
    reason = 'gain_chain_applied'
    if hit:
        hit_text = ','.join(str(s) for s in hit)
        if not bool(getattr(param, 'force_unknown', False)):
            return LogicOutcome(
                applied=False, reason=f'target_unknown:{_DOMAIN}[{hit_text}]')
        # 强制受理:整组里认得出的卡照常入账,认不出的那几张记不了(active_strategies 不写,
        # 之后没有画面读数补这一笔),落一行语义申报。
        _emit_defect(field_name=_DOMAIN, expected='picked_strategy_names',
                     actual='unknown',
                     evidence=f'{FORCED_UNKNOWN_PICK}:{_DOMAIN}[{hit_text}]',
                     sig=sig, kind=FORCED_UNKNOWN_PICK)
        slots_to_gain = [s for s in taken if s not in unknown]
        reason = 'forced_unknown:active_strategies_not_recorded'
    for slot in slots_to_gain:
        canon = _canon_invest_name(opts[slot - 1])
        gain_invest_strategy(gs, session, canon, rand=False, sig=sig, rng=sample_rng)
        # 阿哈直登(用户确认:选中
        # 「阿哈大悦」确认后弹简易装备四选一,唯一路径 = 本上报)。
        if canon == '阿哈大悦':
            from sr_od.application.currency_war.kernel.cw_overlay_register import (
                KIND_SCREEN_NAMES,
                register_screen_change,
            )
            register_screen_change(
                gs, 'aha', KIND_SCREEN_NAMES['aha'],
                source='s5_pick@pick_invest_strategy')
    from sr_od.application.currency_war.kernel.cw_game_state import (
        window_stable_screen_now,
    )
    return LogicOutcome(
        applied=True, reason=reason,
        world_decl=WorldDecl(next_screen=window_stable_screen_now(gs),
                             trigger=_DECL_TRIGGER))
