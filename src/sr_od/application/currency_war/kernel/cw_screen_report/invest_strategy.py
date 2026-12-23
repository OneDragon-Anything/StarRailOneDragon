"""投资策略屏观察契约与上报(kernel 纯数据;权威版本 = docs/develop/sr_od/application/currency_war/screens/op-layer.md)。
观察面 = 入口识别标志命中与稳定窗 + 一次读全(逐卡读数 (卡名, x, y) + 逐卡刷新剩余次数配对 + 分组形态下的分组)。
report 摄入点 = operations/cw_screen/cw_screen_invest_strategy_observer.py::``observe_invest_strategy_screen``
(画面 op 的观察节点和 MCP 的画面观察器调的都是它)。
选择事实(active_strategies)经动作落地链写(权威版本 = kernel/cw_gain_chain.py 模块 docstring),不经本 report;``strategy_refresh_left`` 观察写端在本 report(认不出格挂不上名字与读缺键同路跳写)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _validate_sig,
    candidate_is_unknown,
    payload_xy_value,
)


@dataclass
class CwScreenInvestStrategyObs:
    """投资策略屏观察结果(摄入口 = :func:`report_screen_invest_strategy_obs`;决策环零识别,直接消费本载荷)。
    - ``entry_ok``:入口识别标志命中且在窗内(True 才进决策;False = 复探超窗,观察侧 round_retry,report 不调)。
    - ``options``:(卡名, x, y) 元组列表;列表序 = 画面物理卡位序(左→右,刷新建议 slots 为此序的 1 基卡位号,s ↔ 本列表[s − 1]),取值时机 = 入口帧一次读全 OCR 快照。卡名逐格给:对不上名单、或整格没读到字(按建档卡区对位)的格是认不出标记 ``CANDIDATE_UNKNOWN``,没有整帧零写的失败(模拟后端的生成器只产名单里的规范名,认不出的格在模拟局不会出现)。
    - ``refresh_slots``:逐卡刷新剩余次数配对,列表序与 ``options`` 同下标(0 基画面卡位序);
      元素 = (剩余次数,计数文本 center-x, center-y) 或 None(该槽读缺);report 逐槽摄入 ``strategy_refresh_left``(键 = 规范卡名,认不出的格挂不上名字与 None 槽同路跳写)。
    """

    entry_ok: bool = False
    options: list[tuple[str, int, int]] = field(default_factory=list)
    #: 分组形态下的分组:元素 (组标题, 组内卡位),组按画面从左到右,卡位 1 基、与 ``options`` 同序号;
    #: ``()`` = 不分组(模拟局的生成器不产分组,恒为它)。report 写 ``invest_strategy_groups``,动作上报按它把右组整组入账。
    groups: tuple[tuple[str, tuple[int, ...]], ...] = ()
    refresh_slots: list[tuple[int, int, int] | None] = field(
        default_factory=list)
    #: 策略卡点击点 (x, y) 列表(1080p 游戏空间),下标 = 0 基画面卡位序,与 ``options`` 同长同序
    #: (x = 卡名文字框中心横坐标,y = 画面档卡名带的中心〔常规「区域-卡名行」、分组「区域-卡名行-带走形态」〕——点卡名才选中);
    #: 取值时机 = 本帧观察快照。None = 本帧无点击点(模拟局不读画面),report 写 ``invest_strategy_opts_xy``(None = 写 None)。
    points: list[tuple[int, int]] | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_invest_strategy_obs(gs: GameState,
                                      obs: CwScreenInvestStrategyObs, *,
                                      sig: ChannelSig | None = None) -> None:
    """投资策略屏观察上报:逐卡名写 ``invest_strategy_opts``(认不出的格是标记,如实写)+ 逐卡刷新剩余次数合并写 ``strategy_refresh_left``(观察写端;认不出的格挂不上名字、读缺键都跳写,已观察键覆盖——屏上数字即真值)+ 分组写 ``invest_strategy_groups``(不分组写 ``()``;分组不再因为「没读全」不写,照写)。
    写点定位 = operations/cw_screen/cw_screen_invest_strategy_observer.py::``observe_invest_strategy_screen``。
    names 空 = OCR 未读得,不写;刷新键 = ``normalize_invest_name`` 归一(状态容器字段键口径,免双坐标系换算)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenInvestStrategy', mode='compute')
    _validate_sig(sig, ('logic_action',))
    names = [n for n, _x, _y in obs.options]
    if not names:
        return
    gs.write_logic(gs.invest_strategy_opts, list(names),
                   produced_by='CwScreenInvestStrategy', sig=sig)
    # 分组随名单同一次调用一并写。不分组写 ()——把上一帧留下的分组清掉,不让动作 op 按旧分组整组入账。
    gs.write_logic(gs.invest_strategy_groups,
                   tuple((title, tuple(cards)) for title, cards in obs.groups),
                   produced_by='CwScreenInvestStrategy', sig=sig)
    # 选项坐标与名单同一次调用一并写(同长同序由这里保证):动作 op 按槽位从这里取点。
    # 没有点击点(模拟局)写 None——把上一帧实机读到的旧坐标清掉,不让动作 op 拿旧点去点。
    gs.write_logic(gs.invest_strategy_opts_xy, payload_xy_value(obs.points, len(names)),
                   produced_by='CwScreenInvestStrategy', sig=sig)
    # 刷新剩余次数观察写端(与 options 同帧一次读全;键 = 规范卡名;认不出的格挂不上名字,跳写)
    from sr_od.application.currency_war.kernel.cw_investments import (
        normalize_invest_name,
    )
    left_map = dict(gs.strategy_refresh_left.value or {})
    wrote = False
    for i, (name, _x, _y) in enumerate(obs.options):
        slot = obs.refresh_slots[i] if i < len(obs.refresh_slots) else None
        if slot is None or candidate_is_unknown(name):
            continue   # 该槽读缺、或认不出挂不上名字 = 跳写,值留观察覆盖
        left_map[normalize_invest_name(name)] = int(slot[0])
        wrote = True
    if wrote:
        gs.write_logic(gs.strategy_refresh_left, left_map,
                       produced_by='CwScreenInvestStrategy', sig=sig)
