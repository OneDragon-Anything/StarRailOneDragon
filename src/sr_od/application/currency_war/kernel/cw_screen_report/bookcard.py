"""星徽秘典屏观察契约与上报(kernel 纯数据;权威版本 =
docs/develop/sr_od/application/currency_war/screens/op-layer.md)。

观察面 = 入口门判定 + 卡阵营名 OCR(「X星徽」去后缀,按建档卡区对位逐格读;
标准化生产半住观察侧——读数经羁绊注册表(trait_by_name)两段转换后逐格组装 obs,
op-layer.md §1.1 观察标准化门/选择坐标观察上报)。report 摄入点 =
operations/cw_screen/cw_screen_bookcard_observer.py 的
``observe_bookcard_screen``(画面 op 与画面观察器都调它);
适用范围边界:动作事实 ``chosen_tome`` 不并入,留在落地复查点;
「星徽卡-N」区没建档 = 配置问题,观察侧交回失败原因,report 不调。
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
class CwScreenBookcardObs:
    """星徽秘典屏观察结果(摄入口 = :func:`report_screen_bookcard_obs`)。

    [索引定义] ``options`` = 逐格阵营名名单(「X星徽」去后缀,按建档卡区对位,经羁绊注册表
    trait_by_name 两段转换;列表序 = 画面物理卡位序,卡位恒定,格号 = ``CwActionPickStarTomeParam.slot``);
    认不出的格(对不上名单,或整格没读到字)是标记 ``CANDIDATE_UNKNOWN``,名单每帧都写,
    没有整帧零写的失败(模拟后端的生成器只产名单里的规范名,认不出的格在模拟局不会出现)。

    [索引定义] ``option_points`` = 各候选卡槽位坐标,与 ``options`` 同长同序
    (x = 卡名文字框中心读数、y = 本卡位「星徽卡-N」建档中心,观察期一次解出);
    取值时机 = 观察期快照(动作执行期恒稳,禁执行期现读现算);
    值形状 = 1080p 平铺元组 (x, y)(遥测 JSON 序列化安全形)。
    None = 本帧无点击点(名单里有认不出的格——认不出的格点击点待实机验证,坐标伴随域
    缺一格整份给空;或模拟局不读画面),report 写 ``star_tome_opts_xy``
    (None = 写 None,把上一帧实机读到的旧坐标清掉,不让动作 op 拿旧点去点)。
    """

    on_screen: bool = False
    options: list[str] = field(default_factory=list)
    option_points: list[tuple[int, int]] | None = None
    #: 稳定帧引用(实机识别域载体,与现役观察类一致)。
    screen: Any = None


def report_screen_bookcard_obs(gs: GameState, obs: CwScreenBookcardObs, *,
                               sig: ChannelSig | None = None) -> None:
    """星徽秘典屏观察上报:逐格卡阵营名写 ``star_tome_opts``(认不出的格是标记,如实写)、
    点击坐标写 ``star_tome_opts_xy``(同门同写,op-layer.md §1.1 :35)。

    写点定位 = cw_screen_bookcard_observer.py 的 ``observe_bookcard_screen``
    (画面 op 与画面观察器都调它);options 空 = 不写;``chosen_tome``
    留在落地复查点(动作事实边界)。
    """
    if sig is None:
        sig = ChannelSig(family='logic_action',
                         actor='CwScreenBookcard', mode='compute')
    _validate_sig(sig, ('logic_action',))
    if not obs.options:
        return
    gs.write_logic(gs.star_tome_opts, list(obs.options),
                   produced_by='CwScreenBookcard', sig=sig)
    # 坐标与名单同一次调用一并写(同长同序由这里保证):None 或与名单不等长 → None
    # (缺一格整份给空,宁可当没有坐标也不用一组错位的点);动作 op 走「坐标未就绪」。
    gs.write_logic(gs.star_tome_opts_xy,
                   payload_xy_value(obs.option_points, len(obs.options)),
                   produced_by='CwScreenBookcard', sig=sig)
