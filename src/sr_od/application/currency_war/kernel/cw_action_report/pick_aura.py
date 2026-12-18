"""货币战争动作上报:选主角光环记账(report_action_pick_aura_param)与取消替换的回滚(rollback_pick_aura)。
选主角光环 = 位面末 BOSS 战前的强制选择;上报函数的唯一调用方 = 动作 op ``CwActionPickAura`` 自己。
取消替换的回滚由替换确认弹窗画面 op ``CwScreenAuraReplaceConfirm`` 的取消分支直调,取值来自那条动作的运行结果。
光环给后排角色时识别读不到持有者,只写光环名、不写 ``aura_slot``(保留旧值);光环归属前排槽,前排物理槽 1 基。
目标格是认不出的卡:参数没带 ``force_card_unknown`` = 拒单(这道守卫对所有调用方生效,标记不是名字,
不能进 ``chosen_aura``);带了照常受理,光环归属照记(位置事实),``chosen_aura`` 写空(意思是「未记」,
上一次选的旧名字作废——留着旧名字会把上一次光环的规模占用算进这一次),只落一行语义申报。
动作上报函数族拆分件(每动作一文件;族规约 = 包 ``cw_action_report.__init__`` docstring)。本包 → 状态容器单向依赖。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    DEPLOYED_FRONT_CAPACITY_DEFAULT,
    ChannelSig,
    GameState,
    LogicOutcome,
    _emit_defect,
    _validate_sig,
    candidate_unknown_slots,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_vocab import CwActionPickAuraParam

#: 强制选了认不出的卡时落的语义申报行(非缺陷,不入 DEFECT 词表)。
FORCED_UNKNOWN_PICK: str = 'forced_unknown_pick'
#: 拒单码与证据行里的域名。
_DOMAIN: str = 'aura_select_opts'
#: 选主角光环动作 op 的类名:上报行的来源名(渠道签名)与产生者;效果行与回执同来源名。
PICK_AURA_ACTOR: str = 'CwActionPickAura'
#: 替换确认弹窗画面 op 的类名:回滚行的来源名(它没有同来源的回执,渲染器按来源名单独开章)。
ROLLBACK_ACTOR: str = 'CwScreenAuraReplaceConfirm'
#: 两个画面名:选主角光环的起点画面 / 替换确认弹窗(两条渠道签名的 screen 字段)。
AURA_SELECT_SCREEN: str = '货币战争-主角光环选择'
AURA_REPLACE_CONFIRM_SCREEN: str = '货币战争-主角光环选择-替换确认'


def report_action_pick_aura_param(gs: GameState, param: CwActionPickAuraParam,
                                  *, sig: ChannelSig) -> LogicOutcome:
    """选主角光环记账:选中的光环标准名写 ``chosen_aura``;光环给前排角色时归属槽写 ``aura_slot``。
    param: ``aura_card_slot`` = 光环卡位(1 = 左卡 / 2 = 右卡,与 ``aura_select_opts`` 同序);``row`` / ``slot`` = 光环给哪个角色(槽位 1 基画面物理序)。
    校验都在写之前做完,任一失败整笔零写;光环名单缺席或 ``aura_card_slot`` 越界 = AssertionError(调用方 bug);
    前排槽号域外 = ValueError。
    目标格是认不出的卡:参数没带 ``force_card_unknown`` = 拒单 ``target_unknown:aura_select_opts[<格号>]``,
    这道守卫对所有调用方生效(标记不是名字,不能进 ``chosen_aura``);带了照常受理——光环给前排角色时
    ``aura_slot`` 照记(位置事实),``chosen_aura`` 写空(未记,旧名字作废),落一行语义申报。
    出参 applied=True = 受理;reason = ``chosen_written``(正常)/ ``forced_unknown:chosen_aura_not_recorded``(强制)。
    """
    _validate_sig(sig, ('logic_action',))
    opts = list(gs.aura_select_opts.value or [])
    aura_idx = int(param.aura_card_slot) - 1
    if not 0 <= aura_idx < len(opts) or not opts[aura_idx]:
        raise AssertionError(
            f'[cw-aura] chosen_aura 取名失败:aura_select_opts={opts!r} '
            f'aura_card_slot={param.aura_card_slot}(名单缺席 / 卡位越界 = 调用方 bug,禁静默)')
    slot: int | None = None
    if param.row == 'front':
        slot = int(param.slot)
        if not 1 <= slot <= DEPLOYED_FRONT_CAPACITY_DEFAULT:
            raise ValueError(
                f'[cw-aura] aura_slot 值域外:{slot}(合法 = 1..'
                f'{DEPLOYED_FRONT_CAPACITY_DEFAULT} 前排物理槽;禁静默收下)')
    if aura_idx + 1 in candidate_unknown_slots(opts):
        if not bool(getattr(param, 'force_card_unknown', False)):
            return LogicOutcome(
                applied=False,
                reason=f'target_unknown:{_DOMAIN}[{aura_idx + 1}]')
        # 强制受理:归属槽是位置事实照记;选了哪张光环记不了(chosen_aura 写空,
        # 之后没有画面读数会补这一笔),落一行语义申报。
        _emit_defect(field_name=_DOMAIN, expected='picked_aura_name',
                     actual='unknown',
                     evidence=f'{FORCED_UNKNOWN_PICK}:{_DOMAIN}[{aura_idx + 1}]',
                     sig=sig, kind=FORCED_UNKNOWN_PICK)
        if slot is not None:
            gs.write_logic(gs.aura_slot, slot, produced_by=PICK_AURA_ACTOR,
                           evidence='aura_pick_sent', sig=sig)
        gs.write_logic(gs.chosen_aura, None, produced_by=PICK_AURA_ACTOR,
                       evidence='aura_pick_sent', sig=sig)
        return LogicOutcome(
            applied=True, reason='forced_unknown:chosen_aura_not_recorded')
    if slot is not None:
        gs.write_logic(gs.aura_slot, slot, produced_by=PICK_AURA_ACTOR,
                       evidence='aura_pick_sent', sig=sig)
    gs.write_logic(gs.chosen_aura, str(opts[aura_idx]), produced_by=PICK_AURA_ACTOR,
                   evidence='aura_pick_sent', sig=sig)
    return LogicOutcome(applied=True, reason='chosen_written')


def rollback_pick_aura(gs: GameState, prev: dict, *, sig: ChannelSig) -> None:
    """取消替换以后,把选主角光环动作上报写过的字段改回旧值。
    prev = 动作 op 上报前读到的旧值(随它的运行结果 ``data['prev']`` 回传,由调用方显式传回):``chosen_aura`` 键必有,``aura_slot`` 键有才写回、没有就不动。
    ValueError:``prev`` 里的值不合字段值域——旧值来自调用方传回的字典,写进状态容器之前显式校验。
    """
    _validate_sig(sig, ('logic_action',))
    if not isinstance(prev, dict) or 'chosen_aura' not in prev:
        raise AssertionError(
            f'[cw-aura] 取消替换的回滚缺旧值:prev={prev!r}(缺 chosen_aura 键 = 调用方 bug,禁静默)')
    aura = prev['chosen_aura']
    if aura is not None and not isinstance(aura, str):
        raise ValueError(
            f'[cw-aura] 回滚的 chosen_aura 旧值不是光环名(字符串)或空:{aura!r},拒写')
    slot: int | None = None
    if 'aura_slot' in prev:
        slot = prev['aura_slot']
        if slot is not None and (not isinstance(slot, int) or isinstance(slot, bool)
                                 or not 1 <= slot <= DEPLOYED_FRONT_CAPACITY_DEFAULT):
            raise ValueError(
                f'[cw-aura] 回滚的 aura_slot 旧值不在 1..{DEPLOYED_FRONT_CAPACITY_DEFAULT}:'
                f'{slot!r},拒写')
    if 'aura_slot' in prev:
        gs.write_logic(gs.aura_slot, slot, produced_by='rollback_pick_aura',
                       evidence='aura_replace_cancelled', sig=sig)
    gs.write_logic(gs.chosen_aura, aura, produced_by='rollback_pick_aura',
                   evidence='aura_replace_cancelled', sig=sig)
