"""梦境交织共舞弹窗观察契约与上报(kernel 纯数据)。

观察面 = 一帧认一遍的全部读数(候选舞伴 + 选中 1 基槽位集 + 确认可点性)。report 摄入点 =
operations/cw_screen/cw_screen_dream_dance_observer.py::``observe_dream_dance_screen``
(画面 op 的观察节点和 MCP 的画面观察器调的都是它);写语句只在那里调本函数。

写入规则:候选非空才写 ``dream_dance_opts`` 与 ``dream_dance_selected_slots``(空 = 观察层失约,
不写——决策入口拿到 None 显式报错,禁带空候选上报);``dream_dance_ready`` 只要帧到就写
(与候选是否读到无关)。选择事实零逻辑写端:舞伴结果没有 game state 字段可承载自记——
下一帧若重弹,观察层按「已选择」标记重读,比自记真;若不重弹,没有任何策略消费它,
写了就是无人对账的账。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_events import DreamDanceOption
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _validate_sig,
)


@dataclass
class CwScreenDreamDanceObs:
    """梦境交织共舞弹窗观察结果(摄入口 = :func:`report_screen_dream_dance_obs`)。

    - ``options``:候选,[索引定义] 列表序 = 画面物理卡列序(左→右 = 观察顺序),元素自带 1 基
      ``DreamDanceOption.slot``(对应 ``options[slot - 1]``);取值时机 = 本帧 OCR 快照。
      空 = 本帧没读到候选,report 不写 ``dream_dance_opts`` 与 ``dream_dance_selected_slots``;
    - ``selected_slots``:[索引定义] 坐标系 = 候选舞伴物理卡位 1 基升序元组(与 options 内
      selected 项一致);取值时机 = 本帧 OCR 快照;
    - ``ready``:确认钮是否可点(红提示条「请选择2名共舞的角色」不在场)。
    """

    options: list[DreamDanceOption] = field(default_factory=list)
    selected_slots: tuple[int, ...] = ()
    # [索引定义] 坐标系: 带「已选择」标记的候选舞伴物理卡位 1 基升序元组(与 DreamDanceOption.slot 同基)
    #             取值时机: 本帧 OCR 快照
    ready: bool = False
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_dream_dance_obs(gs: GameState,
                                  obs: CwScreenDreamDanceObs, *,
                                  sig: ChannelSig | None = None) -> None:
    """梦境交织共舞弹窗观察上报:写 ``dream_dance_opts`` / ``dream_dance_selected_slots`` /
    ``dream_dance_ready`` 三字段(观察写端唯一;屏上读数即真值,整表覆盖)。

    候选空 = 不写 ``dream_dance_opts`` 与 ``dream_dance_selected_slots``(决策入口拿到
    None = 观察层失约,显式报错,禁带空候选上报);``dream_dance_ready`` 照写。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenDreamInterweaveSelect', mode='compute')
    _validate_sig(sig, ('logic_action',))
    if obs.options:
        gs.write_logic(gs.dream_dance_opts, list(obs.options),
                       produced_by='CwScreenDreamInterweaveSelect', sig=sig)
        gs.write_logic(gs.dream_dance_selected_slots, tuple(obs.selected_slots),
                       produced_by='CwScreenDreamInterweaveSelect', sig=sig)
    gs.write_logic(gs.dream_dance_ready, obs.ready,
                   produced_by='CwScreenDreamInterweaveSelect', sig=sig)
