"""机心巧匠改装弹窗观察契约与上报(kernel 纯数据)。

观察面 = 一帧认一遍的全部读数(候选模组卡 + 已选下标 + 确认可点性)。report 摄入点 =
operations/cw_screen/cw_screen_machinist_module_observer.py::``observe_machinist_module_screen``
(画面 op 的观察节点和 MCP 的画面观察器调的都是它);写语句只在那里调本函数。

写入规则:候选非空才写 ``machinist_module_opts`` 与 ``machinist_module_selected_idx``
(空 = 观察层失约,不写——决策入口拿到 None 显式报错,禁带空候选上报);
``machinist_module_ready`` 只要帧到就写(与候选是否读到无关)。
选择事实零逻辑写端:模组选择结果没有 game state 字段可承载自记——下一帧若重弹,
观察层按卡底白描边重读,比自记真;若不重弹,没有任何策略消费它,写了就是无人对账的账。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_events import MachinistModuleOption
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _validate_sig,
)


@dataclass
class CwScreenMachinistModuleObs:
    """机心巧匠改装弹窗观察结果(摄入口 = :func:`report_screen_machinist_module_obs`)。

    - ``options``:候选,[索引定义] 列表序 = 画面物理卡列序(左→右 = 观察顺序),与
      ``MachinistModuleOption.idx`` 同下标;取值时机 = 本帧 OCR 快照。空 = 本帧没读到
      候选,report 不写 ``machinist_module_opts`` 与 ``machinist_module_selected_idx``;
    - ``selected_idx``:已选候选下标(卡底白描边判定);None = 没选或描边漏检;
    - ``ready``:确认钮是否可点(红提示条「请选择强化」不在场)。
    """

    options: list[MachinistModuleOption] = field(default_factory=list)
    selected_idx: int | None = None
    ready: bool = False
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_machinist_module_obs(gs: GameState,
                                       obs: CwScreenMachinistModuleObs, *,
                                       sig: ChannelSig | None = None) -> None:
    """机心巧匠改装弹窗观察上报:写 ``machinist_module_opts`` /
    ``machinist_module_selected_idx`` / ``machinist_module_ready`` 三字段
    (观察写端唯一;屏上读数即真值,整表覆盖)。

    候选空 = 不写 ``machinist_module_opts`` 与 ``machinist_module_selected_idx``
    (决策入口拿到 None = 观察层失约,显式报错,禁带空候选上报);
    ``machinist_module_ready`` 照写。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenMachinistModuleSelect', mode='compute')
    _validate_sig(sig, ('logic_action',))
    if obs.options:
        gs.write_logic(gs.machinist_module_opts, list(obs.options),
                       produced_by='CwScreenMachinistModuleSelect', sig=sig)
        gs.write_logic(gs.machinist_module_selected_idx, obs.selected_idx,
                       produced_by='CwScreenMachinistModuleSelect', sig=sig)
    gs.write_logic(gs.machinist_module_ready, obs.ready,
                   produced_by='CwScreenMachinistModuleSelect', sig=sig)
