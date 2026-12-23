"""奇兽花园选择屏观察契约与上报(kernel 纯数据)。

观察面 = 一帧认一遍的全部读数(面板类型 + 标题 + 候选 + 选中态 + 刷新剩余次数)。report 摄入点 =
operations/cw_screen/cw_screen_chimera_select_observer.py::``observe_chimera_select_screen``
(画面 op 的观察节点和 MCP 的画面观察器调的都是它);写语句只在那里调本函数。

选择事实不写(招聘结果零写):奇美拉没有 game state 字段可承载,写了就是编造。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_events import ChimeraOption
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _validate_sig,
)


@dataclass
class CwScreenChimeraSelectObs:
    """奇兽花园选择屏观察结果(摄入口 = :func:`report_screen_chimera_select_obs`)。

    - ``panel_kind``:``'recruit'``(招聘面板)/ ``'item'``(道具使用面板);
    - ``options``:候选,[索引定义] 列表序 = 画面物理卡位序(左→右),元素自带 1 基
      ``ChimeraOption.slot``(对应 ``options[slot - 1]``);取值时机 = 本帧 OCR 快照。
      空 = 本帧没读到候选,report 不写 ``chimera_opts``;
    - ``selected``:已有选中卡;``refresh_left``:刷新剩余次数,``None`` = 画面无刷新区。
    """

    panel_kind: str = 'recruit'
    options: list[ChimeraOption] = field(default_factory=list)
    selected: bool = False
    refresh_left: int | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_chimera_select_obs(gs: GameState,
                                    obs: CwScreenChimeraSelectObs, *,
                                    sig: ChannelSig | None = None) -> None:
    """奇兽花园选择屏观察上报:写 ``chimera_panel_kind`` / ``chimera_opts`` / ``chimera_selected`` /
    ``chimera_refresh_left`` 四字段(观察写端唯一;屏上读数即真值,整表覆盖)。

    候选空 = 不写 ``chimera_opts``(决策入口拿到 None = 观察层失约,显式报错,禁带空候选上报);
    其余三字段照写(类型/选中态/刷新次数与候选是否读到无关)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenChimeraSelect', mode='compute')
    _validate_sig(sig, ('logic_action',))
    gs.write_logic(gs.chimera_panel_kind, obs.panel_kind,
                   produced_by='CwScreenChimeraSelect', sig=sig)
    if obs.options:
        gs.write_logic(gs.chimera_opts, list(obs.options),
                       produced_by='CwScreenChimeraSelect', sig=sig)
    gs.write_logic(gs.chimera_selected, obs.selected,
                   produced_by='CwScreenChimeraSelect', sig=sig)
    gs.write_logic(gs.chimera_refresh_left, obs.refresh_left,
                   produced_by='CwScreenChimeraSelect', sig=sig)
