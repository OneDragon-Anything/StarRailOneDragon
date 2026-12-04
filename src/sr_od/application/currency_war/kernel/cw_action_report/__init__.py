"""货币战争动作上报函数族包(每动作一个文件,专覆盖该动作的状态容器上报语义)。
规约:词表类 ``CwActionXxxParam`` 恰有一个具名上报函数 ``report_action_<snake>_param``(snake = 去前缀/后缀转下划线,机械可推导;包级 ``__getattr__`` 按此规约 lazy 解析;消费面 = op 组装期直 import 具名函数,漏函数 = 导入期 ImportError 响亮)。
文件布局:有字段写语义的动作 = 一动作一文件(文件名 = snake);工具原子七类 = ``tool_use``;零写动作族 = ``zero_writes``(占席件选卡上报的前置清槽步为该文件唯一非零写例外);刷新上报 = refresh_shop(付费/全量两计数经效果账本 ``record_refresh`` 唯一入口,免费分支 = 状态容器字段 free_refresh_left 判定扣减,payload 随机态 = kernel 采样器 write_logic_rand)。
依赖方向:本包 → cw_game_state(状态容器/渠道签名/值类型/读口),反向模块级零 import;``__getattr__`` 未命中依次落 ``tool_use`` / ``zero_writes`` 族模块,包级直取合法;生产 op 直调面建议直接 import 具名模块(文件归属显式)。
"""

# ===== 动作上报接口(每动作一个具名函数) =====
# 出参统一 LogicOutcome(拒绝 = applied=False + reason + 零字段写,live 调用方可忽略出参);清空槽写 kind 'empty'。
# 域级跳写:gold/xp/level 未读(None)该域跳写,值留观察覆盖。禁新增按类型聚合的转移函数。

from __future__ import annotations

import importlib
import random
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        GameState,
    )

_ZERO_WRITE_MODULE = 'zero_writes'
_TOOL_USE_MODULE = 'tool_use'


# ===== 动作分支采样 rng 提供槽 =====
# 实机缺省 None = 上报函数 rng=None 回退自掷随机(采样是猜测);sim 装配后由运行器经本槽注入流键 rng
# (采样即状态副本真值,全程确定性)。

_ACTION_RNG_PROVIDER: Callable[[str], random.Random] | None = None


def set_action_rng_provider(
        fn: Callable[[str], random.Random] | None) -> None:
    """注入动作分支采样 rng 提供者(注入槽模式,None = 关,缺省态)。

    ``fn(tool) -> random.Random``:``tool`` = 采样分支具名键(如
    'collect_ore'/'refresh_shop'),每次采样调用取一个新 rng,调用方
    (sim 装配方)负责键序确定性。
    """
    global _ACTION_RNG_PROVIDER
    _ACTION_RNG_PROVIDER = fn


def provided_action_rng(tool: str) -> random.Random | None:
    """取动作分支采样注入 rng(未装配 = None,调用方回退自掷)。"""
    return None if _ACTION_RNG_PROVIDER is None \
        else _ACTION_RNG_PROVIDER(tool)


def action_sampling_rng(tool: str, rng: random.Random | None,
                        _fallback: random.Random | None = None
                        ) -> random.Random:
    """上报函数采样 rng 统一解析口(显式传入 > 注入槽 > 缺省回退)。

    ``_fallback`` = 模块自持的历史缺省(如 tool_use 的共享实例);None =
    现掷 ``random.Random()``(实机未播种口径)。
    """
    if rng is not None:
        return rng
    injected = provided_action_rng(tool)
    if injected is not None:
        return injected
    return _fallback if _fallback is not None else random.Random()


# ===== 溢出告警在场时占席件选卡拍的被腾槽终态解析槽 =====
# 实机口径选卡拍不写被腾槽与 overflow 两字段,留原源由下一 heavy 实读承接真实终态;
# sim 无 bench 观察通道必须定模,经本槽注入写 empty(装配点唯一 = sim 后端 install_backend/uninstall_backend)。

_OVERFLOW_PICK_RESOLVER: Callable[[GameState], BenchSlot | None] | None = None


def set_overflow_pick_resolver(
        fn: Callable[[GameState], BenchSlot | None] | None) -> None:
    """注入溢出告警在场时占席件选卡拍的被腾槽终态解析器(注入槽模式,None = 关,缺省态 = 实机口径不写)。
    ``fn(gs) -> BenchSlot | None``:返回槽件 = 被腾槽写该槽件(sim 装配方注入 ``BenchSlot(kind='empty')``);返回 None = 不写 bench、不写 overflow 两字段(实机缺省,让下一 heavy 实读承接)。
    teardown 必卸(模块槽进程全局)。
    """
    global _OVERFLOW_PICK_RESOLVER
    _OVERFLOW_PICK_RESOLVER = fn


def overflow_pick_resolver(gs: GameState) -> BenchSlot | None:
    """取被腾槽终态槽件(未装配 = None = 实机口径不写)。"""
    return None if _OVERFLOW_PICK_RESOLVER is None \
        else _OVERFLOW_PICK_RESOLVER(gs)



def __getattr__(name: str):
    """命名规约 lazy 解析(``report_action_<snake>_param`` → 同名
    模块;未命中依次落工具族/零写族模块)。ModuleNotFoundError 之外的导入
    异常原样上抛(目标模块真实损坏必须响亮,禁吞)。"""
    if name.startswith('report_action_') and name.endswith('_param'):
        snake = name[len('report_action_'):-len('_param')]
        for mod_name in (snake, _TOOL_USE_MODULE, _ZERO_WRITE_MODULE):
            try:
                mod = importlib.import_module(
                    f'{__name__}.{mod_name}')
            except ModuleNotFoundError:
                continue
            fn = getattr(mod, name, None)
            if fn is not None:
                return fn
    raise AttributeError(
        f'module {__name__!r} has no attribute {name!r}')
