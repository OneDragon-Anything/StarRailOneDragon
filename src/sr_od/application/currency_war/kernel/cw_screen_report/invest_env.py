"""投资环境屏观察契约与上报(kernel 纯数据;权威版本 =
docs/develop/sr_od/application/currency_war/screens/op-layer.md)。

观察面 = 画面识别标志命中 + 一次读全(环境卡读数 (环境名,卡 x 中心) + 全局
刷新剩余次数)。report 摄入点 = operations/cw_screen/cw_screen_invest_env_observer.py::
``observe_invest_env_screen``(画面 op 的观察节点和 MCP 的画面观察器调的都是它);
适用范围边界:选择事实
(active_env)经动作落地链写(动作 op 立即自上报 → gain_invest_env,
权威版本 = kernel/cw_gain_chain.py 模块 docstring);``env_refresh_left`` 观察写端在本 report
(读缺跳写)。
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
class CwScreenInvestEnvObs:
    """投资环境屏观察结果(摄入口 = :func:`report_screen_invest_env_obs`)。

    - ``hit``:画面识别标志命中(标识-投资环境;False = 非本屏,观察侧早退,
      report 不调)。
    - ``options``:(环境名,卡 x 中心) 元组列表;[索引定义] 列表序 =
      画面物理卡位序(左→右,与原 OCR x 近邻分流序一致,恒稳);取值
      时机 = 入口帧一次读全 OCR 快照。report 提取名序列写
      ``invest_env_opts``。
    - ``refresh``:全局刷新剩余次数读数(屏上「剩余次数：N」,整组重掷
      单钮单计数);元素 = (剩余次数,计数文本 center-x, center-y) 或
      None(读缺);取值时机 = 同一帧一次读全。report 摄入写
      ``env_refresh_left``(None = 跳写)。决策环零识别,直接消费本载荷。
    """

    hit: bool = False
    options: list[tuple[str, int]] = field(default_factory=list)
    refresh: tuple[int, int, int] | None = None
    #: [索引定义] 环境卡点击点 ``tuple[int, int]``(x, y,1080p 游戏空间)列表,下标 = 0 基
    #: 画面卡位序,与 ``options`` 同长同序(x = 卡名文字框中心横坐标,y = 画面档「区域-卡牌
    #: 描述行」中心——点描述行才选中);取值时机 = 本帧观察快照。None = 这一帧没有点击点
    #: (模拟局不读画面);report 据此写 ``invest_env_opts_xy``(None = 写 None)。
    points: list[tuple[int, int]] | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_invest_env_obs(gs: GameState, obs: CwScreenInvestEnvObs, *,
                                 sig: ChannelSig | None = None) -> None:
    """投资环境屏观察上报:环境名写 ``invest_env_opts`` + 全局刷新剩余
    次数写 ``env_refresh_left``(观察写端;读缺跳写——屏上数字即真值,
    剩余语义写端规范 = screens/op-layer.md §1.4)。

    写点定位 = operations/cw_screen/cw_screen_invest_env_observer.py::
    ``observe_invest_env_screen``(画面 op 的观察节点和 MCP 的画面观察器调的都是它)。
    选择事实不在本 report(active_env 经动作落地链获得链写,
    权威版本 = kernel/cw_gain_chain.py 模块 docstring)。names 空 = OCR 未读得,整函数早退
    不写(含 env_refresh_left,摄入序 = 候选先于计数)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenInvestEnv', mode='compute')
    _validate_sig(sig, ('logic_action',))
    names = [n for n, _x in obs.options]
    if not names:
        return
    gs.write_logic(gs.invest_env_opts, list(names),
                   produced_by='CwScreenInvestEnv', sig=sig)
    # 选项坐标与名单同一次调用一并写(同长同序由这里保证):动作 op 按槽位从这里取点。
    # 没有点击点(模拟局)写 None——把上一帧实机读到的旧坐标清掉,不让动作 op 拿旧点去点。
    gs.write_logic(gs.invest_env_opts_xy, payload_xy_value(obs.points, len(names)),
                   produced_by='CwScreenInvestEnv', sig=sig)
    if obs.refresh is not None:
        gs.write_logic(gs.env_refresh_left, int(obs.refresh[0]),
                       produced_by='CwScreenInvestEnv', sig=sig)
