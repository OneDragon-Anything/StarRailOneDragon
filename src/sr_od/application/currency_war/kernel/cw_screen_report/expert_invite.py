"""专家邀请函屏观察契约与上报(kernel 纯数据;权威版本 = docs/develop/sr_od/application/currency_war/screens/op-layer.md)。
观察面 = 弹窗门判定 + 四卡区羁绊解析 + 上阵阵容的羁绊计数(取自状态容器 :attr:`GameState.board`)。
report 摄入点 = operations/cw_screen/cw_screen_expert_invite_observer.py 的 ``observe_expert_invite_screen``
(画面 op 与画面观察器都调它)。
动作事实 ``chosen_expert`` 不并入本 report,留在落地复查点。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    ExpertInvitePayload,
    GameState,
    _validate_sig,
)


@dataclass
class CwScreenExpertInviteObs:
    """专家邀请函屏观察结果(摄入口 = :func:`report_screen_expert_invite_obs`)。
    ``card_bonds`` = 四卡区羁绊解析;下标 = 画面「卡-1..卡-4」物理区序(0 基,与判据返回的卡下标同坐标系,恒稳),取值时机 = 弹窗帧 OCR 解析期快照。
    ``board`` = 上报时点的上阵羁绊计数(取自状态容器 :attr:`GameState.board`,不是画面读数);没有对局对象 = {}。
    ``card_points`` = 四卡区点击坐标,与 ``card_bonds`` 同序等长(0 基,同一卡下标坐标系),取值时机 = 弹窗帧观察期快照;任一卡区建档缺失 = 整域 None 随名字域同门照报(部分列表会错位卡下标坐标系,禁)。
    ``cash_point`` = 「卡-现金为王」区中心(词表特形 idx=-1 的独立坐标,不进列表防 -1 负下标歧义);缺失 = None 照报。
    """

    on_screen: bool = False
    card_bonds: list[str | None] = field(default_factory=list)
    board: dict[str, int] = field(default_factory=dict)
    # 坐标域(索引定义见类 docstring);sim 无画面识别不建模,恒 None。
    card_points: list[tuple[int, int]] | None = None
    cash_point: tuple[int, int] | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_expert_invite_obs(gs: GameState,
                                    obs: CwScreenExpertInviteObs, *,
                                    sig: ChannelSig | None = None) -> None:
    """专家邀请函屏观察上报:``ExpertInvitePayload`` 四字段(card_bonds/board/card_points/cash_point)同门一并写 ``expert_invite``。
    写点定位 = cw_screen_expert_invite_observer.py 的 ``observe_expert_invite_screen``;卡区没建档的那一帧底层函数不调本口。
    board 为空表 = 现金为王兜底语义由观察侧原样携带;``chosen_expert`` 留在落地复查点(动作事实边界)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenExpertInvite', mode='compute')
    _validate_sig(sig, ('logic_action',))
    # 同序等长守卫:坐标域与名字域同一写门一并落状态容器,不等长 = 观察 bug,响亮暴露禁错位双写
    # (四卡区定长 4,卡 i ↔ card_points[i] 同序)。
    if obs.card_points is not None \
            and len(obs.card_points) != len(obs.card_bonds):
        raise AssertionError(
            '[cw][expert_invite] 坐标域与名字域不同序等长(观察 bug): '
            f'len(card_points)={len(obs.card_points)} '
            f'len(card_bonds)={len(obs.card_bonds)}')
    gs.write_logic(
        gs.expert_invite,
        ExpertInvitePayload(card_bonds=list(obs.card_bonds),
                            board=dict(obs.board),
                            card_points=(None if obs.card_points is None
                                         else list(obs.card_points)),
                            cash_point=obs.cash_point),
        produced_by='CwScreenExpertInvite', sig=sig)
