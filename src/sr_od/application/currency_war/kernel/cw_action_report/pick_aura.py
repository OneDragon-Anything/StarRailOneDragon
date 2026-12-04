"""货币战争动作上报:选主角光环记账(:func:`report_action_pick_aura_param`)与取消替换的
回滚(:func:`rollback_pick_aura`)。

选主角光环 = 位面末 BOSS 战前的强制选择(确认后本位面主角绑定生效,光环随位面重选)。
选择落地记录归动作上报(动作 op 的确认点击发出后立即写,与其他动作 op 同形):
上报函数的唯一调用方 = 动作 op ``CwActionPickAura`` 自己。

两字段同拍写(同一选择落地事件的两个事实):

- ``chosen_aura`` = 选中的光环标准名,按 ``param.aura_card_slot``(1 基,左卡 1 / 右卡 2)转
  0 基序号取自 ``aura_select_opts`` 名单(观察标准化产物)——上报层零名字转换;
  名单缺席 / 序号越界 = AssertionError(动作 op 点卡前已按同一规则查过一遍,这里是第二道)。
- ``aura_slot`` = 光环归属前排槽(值域 = 前排物理槽 1 基,坐标系申报住 ``aura_slot`` 字段注释)。
  只有 ``param.row == 'front'`` 时写:它的值域装不下后排的持有者,观察也读不到后排的
  持有者(``aura_slot`` 的识别域 = 前排四槽头顶带),所以光环给后排角色时这一笔不写
  ``aura_slot``(保留旧值),只写光环名。

取消替换的回滚(:func:`rollback_pick_aura`)不是上报函数族成员:不叫 ``report_action_*``、
不出 ``LogicOutcome``,由替换确认弹窗的画面 op ``CwScreenAuraReplaceConfirm`` 的取消分支
直调,是「动作上报的撤销」——它撤销的是一笔动作上报写出的字段(选择落地记录域),取值来自
那条动作的运行结果。渠道族归 ``logic_action`` 而非 ``logic_hook``:后者是 game state 内部
派生逻辑(节点推进 / 效果推进 / 局终收尾),这里没有派生。

动作上报函数族拆分件(每动作一文件;族规约 = 包 ``cw_action_report.__init__`` docstring)。
本包 → 状态容器单向依赖。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    DEPLOYED_FRONT_CAPACITY_DEFAULT,
    ChannelSig,
    GameState,
    _validate_sig,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_vocab import CwActionPickAuraParam

#: 选主角光环动作 op 的类名:上报行的来源名(渠道签名)与产生者;效果行与回执同来源名。
PICK_AURA_ACTOR: str = 'CwActionPickAura'
#: 替换确认弹窗画面 op 的类名:回滚行的来源名(它没有同来源的回执,渲染器按来源名单独开章)。
ROLLBACK_ACTOR: str = 'CwScreenAuraReplaceConfirm'
#: 两个画面名:选主角光环的起点画面 / 替换确认弹窗(两条渠道签名的 screen 字段)。
AURA_SELECT_SCREEN: str = '货币战争-主角光环选择'
AURA_REPLACE_CONFIRM_SCREEN: str = '货币战争-主角光环选择-替换确认'


def report_action_pick_aura_param(gs: GameState, param: CwActionPickAuraParam,
                                  *, sig: ChannelSig) -> None:
    """选主角光环记账:选中的光环标准名写 ``chosen_aura``;光环给前排角色时归属槽写 ``aura_slot``。

    Args:
        gs: 局内状态容器。
        param: 动作参数。``aura_card_slot`` = 光环卡位(1 = 左卡 / 2 = 右卡,与
            ``aura_select_opts`` 同序);``row`` / ``slot`` = 光环给哪个角色(前排 / 后台,
            槽位 1 基画面物理序)。
        sig: 渠道②签名(logic_action;来源名 = 动作 op 类名 :data:`PICK_AURA_ACTOR`)。

    Raises:
        ValueError: ``sig`` 的渠道族不对;或 ``row == 'front'`` 而 ``slot`` 不在 1..前排容量
            (值域守卫显式报错,禁钳位禁静默)。两项校验都在写之前做完,任一失败整笔零写。
        AssertionError: 光环名单缺席,或 ``aura_card_slot`` 越界(动作 op 点卡前已查过,这里是第二道)。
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
    if slot is not None:
        gs.write_logic(gs.aura_slot, slot, produced_by=PICK_AURA_ACTOR,
                       evidence='aura_pick_sent', sig=sig)
    gs.write_logic(gs.chosen_aura, str(opts[aura_idx]), produced_by=PICK_AURA_ACTOR,
                   evidence='aura_pick_sent', sig=sig)


def rollback_pick_aura(gs: GameState, prev: dict, *, sig: ChannelSig) -> None:
    """取消替换以后,把选主角光环动作上报写过的字段改回旧值。

    Args:
        gs: 局内状态容器。
        prev: 动作 op 上报前读到的旧值(随它的运行结果 ``data['prev']`` 回传,由调用方显式传回)。
            ``chosen_aura`` 键必有;``aura_slot`` 键只在那一笔写过它时有(光环给了前排角色)——
            有这个键才写回,没有就不动(那一笔没写过它)。
        sig: 渠道②签名(logic_action;来源名 = 画面 op 类名 :data:`ROLLBACK_ACTOR`)。

    Raises:
        ValueError: ``sig`` 的渠道族不对;或 ``prev`` 里的值不合字段值域(光环名不是字符串,
            槽号不是 1..前排容量的整数)——旧值来自调用方传回的字典,写进状态容器之前显式校验。
        AssertionError: ``prev`` 缺 ``chosen_aura`` 键(画面 op 的构造函数已按「取消必带旧值」
            校验过,这里是第二道)。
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
