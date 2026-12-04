"""货币战争 策略会话载体:``StrategySession`` = 一局跨步状态载体(纯 dataclass 字段,零行为;框架每局新建、局终销毁)。
只承载「从游戏画面观察到的数据」(框架读屏与识别层守卫产生,策略器只读)+ 框架设施(rng 种子契约基准 / performance 观测反馈)+ ``strategy_state`` 黑盒引用;策略器推导产生的中间状态归实现包私有的状态对象(mandate_v1 = ``StrategyState``,经 ``create_state`` 工厂按局每局全新创建)。
执行层不设独立状态载体:op/流程侧产生的局内事实写 GameState 状态容器(宿主 ``kernel/cw_game_state.py``),防重入由决策面读状态容器计数自行裁决。
驻 kernel:kernel 判据层以本类为观察数据载体消费;kernel 不持有策略内部结构的字段注解,运行时零 impl 包 import(TYPE_CHECKING 承载)。
"""
from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field

from sr_od.application.currency_war.kernel.cw_performance import (
    PerformanceTracker,
)

# : 策略器状态工厂注入槽(kernel 不识策略状态具体类型——依赖矩阵禁 kernel→impl 边)。
# : 注册点 = ``strategies/impl/mandate_v1/__init__``(包被导入即安装,三方策略不装 = 缺省关)。
# : kernel 写路径(drive_intention/_bump_obs)经惰性附着取状态,读路径用 :func:`strategy_state_of`。
_STATE_FACTORY: Callable[[], object] | None = None


def install_strategy_state_factory(factory: Callable[[], object]) -> None:
    """注册策略器状态工厂(幂等覆盖;仅 impl 包装配点调用)。"""
    global _STATE_FACTORY
    _STATE_FACTORY = factory


def ensure_strategy_state_attached(session) -> object:
    """读+惰性附着:无状态对象且工厂已注册 → 每局全新创建并写回 session;装配点 = ``CurrencyWarMatch.__post_init__``(局状态容器建立即保证当局状态对象在位)+ kernel 写路径。工厂未注册 → None(不代建)。"""
    st = strategy_state_of(session)
    if st is not None:
        return st
    factory = _STATE_FACTORY
    if factory is None:
        return None
    st = factory()
    session.strategy_state = st
    return st


def strategy_state_of(session: StrategySession) -> object:
    """策略器状态访问函数(kernel/遥测/sim/ops 统一读口):返回 ``session.strategy_state`` 黑盒引用——类型注解以 object 承载(依赖矩阵禁 kernel→impl 边,策略状态内部结构对 kernel 不可见,消费面走 getattr)。
    None = 策略器状态未装配(裸构造 session 且工厂未注册 / 第三方策略未覆写 ``create_state``);内置策略路径由 create_session + ``__post_init__`` 附着 + kernel 写路径惰性兜底保证在位。判据/披露面读法 = ``getattr(strategy_state_of(s), 'x', d)`` 防御形态(异型状态对象字段可能缺席,缺席退缺省)。
    行为面读点(ops 主链决策输入等)直接解引用,None 态 = AttributeError 显式炸错(mis-assembly 信号,不静默降级产 None 假数据);禁直读 session 猜策略字段——遥测可见性唯一通道 = 本访问函数。
    """
    return getattr(session, 'strategy_state', None)


@dataclass(eq=False)
class StrategySession:
    """一局货币战争的观察数据载体(框架每局新建,局终销毁)。
    ``rng`` 可种子化(公平/replay):default = 固定种子 0 的独立实例,确定性由构造保证,真实随机面由消费方显式注入;``performance`` 是观测反馈(掉血/胜负)。
    ``strategy_state`` 是策略器状态黑盒引用(框架只搬运引用,不识内部;所有权归策略器)。
    ``eq=False``:session 是身份对象(局状态容器/执行侧旁表按键引用),值相等语义无消费面。
    """
    # 显式种子化:default = 固定种子 0 的独立实例,禁止 OS 熵种子;
    # 真实随机面由消费方显式注入——生产 run loop 按 cw_config.strategy_seed 覆盖(operations/cw_loop.py)。
    # 本字段是公开随机接口的种子契约基准。
    rng: random.Random = field(default_factory=lambda: random.Random(0))
    performance: PerformanceTracker = field(default_factory=PerformanceTracker)  # 观测反馈(双侧 OCR)
    # 策略器状态黑盒引用:类型由实现包自定义(mandate_v1 = StrategyState);
    # 框架经 create_state 工厂按局每局全新创建,只搬运引用不识内部(所有权归策略器;生命周期 = 一局,局终随 session 销毁)。
    # 第三方策略未覆写 create_state → None,None 契约见 :func:`strategy_state_of` docstring。
    strategy_state: object = None
