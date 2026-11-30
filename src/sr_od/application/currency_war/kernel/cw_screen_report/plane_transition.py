"""位面过渡屏观察契约与上报(kernel 纯数据;权威版本 =
docs/develop/sr_od/application/currency_war/screens/op-layer.md)。

观察面 = 金色圆盘那个位面的整行节点读数拼成的节点序列(认一遍与序列构造归观察侧)。
report 摄入点 = operations/cw_screen/cw_screen_plane_transition_observer.py::``observe_plane_transition_screen``
(画面 op 的实机读链与画面观察器调的同一个底层函数);适用范围边界:
纯观测写点,调用方的 best-effort 抑制 contextlib.suppress 留在观察侧
(画面 op),本函数不吞异常。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    NodeChain,
    _validate_sig,
    maybe_emit_chain_diff,
)


@dataclass
class CwScreenPlaneTransitionObs:
    """位面过渡屏观察结果(摄入口 = :func:`report_screen_plane_transition_obs`)。

    ``chain`` = 金色圆盘那个位面的节点序列(认一遍与序列构造归观察侧;None = 位面号读不出 /
    一格都没读到,report 不写,诚实缺位)。
    """

    on_screen: bool = False
    chain: NodeChain | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_plane_transition_obs(gs: GameState,
                                       obs: CwScreenPlaneTransitionObs, *,
                                       sig: ChannelSig | None = None) -> None:
    """位面过渡屏观察上报:节点序列写 ``node_path``;开局的第一次另写 ``node_path_baseline``。

    写点定位 = cw_screen_plane_transition_observer.py::``observe_plane_transition_screen``。
    - ``node_path``:整行覆盖,和备战顶部那一行写的是同一个字段、同一种记法(evidence='transition_row');
      位面号取自画面上的金色圆盘,不看状态容器里记的当前位面(刚换位面时两者差一位面)。
    - ``node_path_baseline``:位面 1、还没有走过的格子、且基线为空时写一次——这是「投资环境选择之前」
      的节点排列,备战第一帧回填的是选择之后的。位面中途出现的过渡画面(有走过的格子)不写基线。
    - 链对比:只在现行序列和基线是同一个位面时触发(跨位面比长度和类型没有意义)。
    纯观测写点:调用方的 best-effort 抑制(contextlib.suppress)由观察侧保留,本函数不吞异常。
    """
    if sig is None:
        # family='obs'/screen=画面建档名/mode='read' 沿原写点(观察渠道①)。
        sig = ChannelSig(family='obs', actor='CwScreenPlaneTransition',
                         screen='货币战争-位面过渡', mode='read')
    _validate_sig(sig, ('obs',))
    if obs.chain is None:
        return
    gs.observe(gs.node_path, obs.chain, evidence='transition_row', sig=sig)
    baseline = gs.node_path_baseline.value
    if (baseline is None and obs.chain.plane == 1
            and not any(c.channel == 'dim' for c in obs.chain.seq)):
        baseline = obs.chain
        gs.observe(gs.node_path_baseline, baseline, evidence='transition_row', sig=sig)
    if baseline is not None and baseline.plane == obs.chain.plane:
        maybe_emit_chain_diff(gs, snapshot=True, in_mutation_window=False,
                              sig=sig)
