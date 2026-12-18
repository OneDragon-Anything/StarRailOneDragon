"""主角光环选择屏观察契约与上报(kernel 纯数据;权威版本 =
docs/develop/sr_od/application/currency_war/screens/op-layer.md)。

观察面 = 入口门后的光环名一次读(观察标准化门两段转换,逐格结果;注册表 =
svc.spot_lights;认不出的格写 ``CANDIDATE_UNKNOWN`` 标记,名单每帧整写)
+ 中央主角槽里的角色(本轮选定主角;拖进去就变、确认前就可读)
+ 哪张卡被选中(光束读区;选主角光环动作 op 点卡前读它,防反选)。
坐标不上报:光环卡中心与预览槽拖拽源点是固定建档几何,动作直接读画面档
(备战部署同口径),给 agent 的坐标走 analyze_screen extras。
report 摄入点 = operations/cw_screen/cw_screen_aura_select_observer.py 的
``observe_aura_select_screen``(画面 op 与画面观察器都调它);
适用范围边界:确认动作的记账不并入(归选主角光环动作 op ``CwActionPickAura`` 的上报,
kernel/cw_action_report/pick_aura)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    CANDIDATE_UNKNOWN,
    ChannelSig,
    GameState,
    _validate_sig,
)


@dataclass
class CwScreenAuraSelectObs:
    """主角光环选择屏观察结果(摄入口 = :func:`report_screen_aura_select_obs`)。

    [索引定义] ``aura_left``/``aura_right`` = 逐格归一后的标准名,固定二槽
    [左, 右];认不出的格(读不到字,或读到的字过不了归一门)写 ``CANDIDATE_UNKNOWN``
    标记,不沿用上一帧名单。``center_occupied`` = 中央主角槽里有没有卡(True/False;
    None = 没判,不写);``protagonist`` = 槽里角色的规范名(没认出来 = None)。
    两者合起来定 ``aura_protagonist`` 怎么写:有卡认出 = 写名;空槽 = 写 None
    (明确写空,不沿用旧值——换下 / 清空后沿用旧值会报一个不在槽里的人);
    有卡没认出 / 没判 = 不写。
    [索引定义] ``selected_slot`` = 被选中的光环卡位(1 基画面物理序:1 = 左卡;
    None = 没有卡被选中、右卡被选中〔这一版读不出右卡〕或读区没建档),取值时机 =
    本帧观察快照;每一帧都整写(包括 None——上一帧选中的卡这一帧可能已被换掉)。
    """

    on_screen: bool = False
    aura_left: str | None = None
    aura_right: str | None = None
    center_occupied: bool | None = None
    protagonist: str | None = None
    selected_slot: int | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_aura_select_obs(gs: GameState, obs: CwScreenAuraSelectObs, *,
                                  sig: ChannelSig | None = None) -> None:
    """主角光环选择屏观察上报:光环名写 ``aura_select_opts``(逐格归一后的
    标准名,固定二槽 [左, 右],名单每帧整写:认不出的格写 ``CANDIDATE_UNKNOWN``
    标记,空名也按标记落,不沿用上一帧名单);被选中的卡位写 ``aura_selected_slot``
    (每帧整写,None 也写);中央主角槽角色按 :class:`CwScreenAuraSelectObs`
    的三态写 ``aura_protagonist``。

    写点定位 = cw_screen_aura_select_observer.py 的 ``observe_aura_select_screen``
    (画面 op 与画面观察器都调它);卡名有格认不出的帧,名单照写,选中卡位与
    主角槽角色也照常写(候选名单逐格写认不出;建档缺失类的整帧不写在观察器侧,
    到不了本口)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenAuraSelect', mode='compute')
    _validate_sig(sig, ('logic_action',))
    names = [obs.aura_left or CANDIDATE_UNKNOWN,
             obs.aura_right or CANDIDATE_UNKNOWN]
    gs.write_logic(gs.aura_select_opts, names,
                   produced_by='CwScreenAuraSelect', sig=sig)
    gs.write_logic(gs.aura_selected_slot, obs.selected_slot,
                   produced_by='CwScreenAuraSelect', sig=sig)
    if obs.center_occupied is False:
        gs.write_logic(gs.aura_protagonist, None,
                       produced_by='CwScreenAuraSelect', sig=sig)
    elif obs.center_occupied and obs.protagonist:
        gs.write_logic(gs.aura_protagonist, obs.protagonist,
                       produced_by='CwScreenAuraSelect', sig=sig)
