"""武装箱选择屏观察契约与上报(kernel 纯数据;权威版本 =
docs/develop/sr_od/application/currency_war/screens/op-layer.md)。

观察面 = 入口识别标志复验(标识-请选择)+ OCR 卡名行按建档卡区对位逐格读(x 升序归位;
标准化生产半住观察侧——读数经装备注册表两段转换后逐格组装 obs,
op-layer.md §1.1 观察标准化门/选择坐标观察上报)。report 摄入点 =
operations/cw_screen/cw_screen_box_pick_observer.py 的 ``observe_box_pick_screen``
(画面 op 与画面观察器都调它);适用范围边界:本屏选卡即终结,无 chosen 写端;
画面档缺卡名行或装备卡区 = 配置问题,观察侧交回失败原因,report 不调。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _validate_sig,
    payload_xy_value,
)


@dataclass
class CwScreenBoxPickObs:
    """武装箱选择屏观察结果(摄入口 = :func:`report_screen_box_pick_obs`)。

    [索引定义] ``card_names`` = 逐格装备名名单(OCR 卡名行读数按建档卡区对位,经装备注册表
    两段转换;列表序 = 画面物理卡位序,卡位恒定,格号 = 选卡动作参数 ``slot``);
    认不出的格(对不上名单,或整格没读到字)是标记 ``CANDIDATE_UNKNOWN``,名单每帧都写,
    没有整帧零写的失败(模拟后端的生成器只产名单里的规范名,认不出的格在模拟局不会出现);
    重复名合法(四卡可能同名,同装备多张,逐候选独立归一)。

    [索引定义] ``points`` = 各卡点击坐标(卡名带下方避让几何,观察期一次解出);
    列表序 = ``card_names`` 同下标(0 起,左→右画面物理序);取值时机 = 观察期快照
    (动作执行期恒稳);值形状 = 1080p 平铺元组 (x, y)。
    None = 本帧无点击点(名单里有认不出的格——认不出的格点击点待实机验证,坐标伴随域
    缺一格整份给空;或模拟局不读画面),report 写 ``box_card_names_xy``(None = 写 None,
    把上一帧实机读到的旧坐标清掉,不让动作 op 拿旧点去点)。
    """

    on_screen: bool = False
    card_names: list[str] = field(default_factory=list)
    points: list[tuple[int, int]] | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_box_pick_obs(gs: GameState, obs: CwScreenBoxPickObs, *,
                               sig: ChannelSig | None = None) -> None:
    """武装箱选择屏观察上报:逐格装备名写 ``box_card_names``(认不出的格是标记,如实写)、
    点击坐标写 ``box_card_names_xy``(同一调用同一写门一并写;坐标单一真相源 =
    观察上报,op-layer.md §1.1 :35)。

    写点定位 = cw_screen_box_pick_observer.py 的 ``observe_box_pick_screen``
    (画面 op 与画面观察器都调它;底层函数自己判「缺档不写」,到本口的载荷名单必非空)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenBoxPick', mode='compute')
    _validate_sig(sig, ('logic_action',))
    if not obs.card_names:
        return
    gs.write_logic(gs.box_card_names, list(obs.card_names),
                   produced_by='CwScreenBoxPick', sig=sig)
    # 坐标与名单同一次调用一并写(同长同序由这里保证):None 或与名单不等长 → None
    # (缺一格整份给空,宁可当没有坐标也不用一组错位的点);动作 op 走「坐标未就绪」。
    gs.write_logic(gs.box_card_names_xy,
                   payload_xy_value(obs.points, len(obs.card_names)),
                   produced_by='CwScreenBoxPick', sig=sig)
