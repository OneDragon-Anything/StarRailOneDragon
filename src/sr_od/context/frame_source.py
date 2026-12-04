"""帧来源信号:告诉识别链「当前处理的这一帧是不是实机实时画面」。
本模块只提供信号,不提供任何写盘/停机/截图能力;需要离线语义的调用方 ``with offline_frame():`` 即可,零副作用。
「只读识别标记」(``readonly_frame()``)是另一个独立信号,不并入帧来源:它表示这一帧正由 ``analyze`` 的识别器段处理,
写状态容器的读数函数看到它就跳过;识别器段内实时帧的 ``frame_is_live()`` 仍为真。
"""
from __future__ import annotations

import contextvars
from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum


class FrameSource(Enum):
    """帧来源取值。"""

    LIVE = 'live'       #: 实时帧:刚从游戏窗口截到的当前画面
    OFFLINE = 'offline'  # 离线帧:调用方传入的历史图(路径 / debug 图名 / 样本)


#: 当前识别链处理的帧来源。缺省 LIVE——对局运行链(op / heavy 观察 / 对局记录器)
#: 与直接调读链的测试 / 脚本都不进 ``offline_frame()``,读到的就是这个缺省值。
_current: contextvars.ContextVar[FrameSource] = contextvars.ContextVar(
    'sr_od_frame_source', default=FrameSource.LIVE)


def frame_is_live() -> bool:
    """当前识别链处理的帧是否实时帧(缺省 True;``offline_frame()`` 内为 False)。"""
    return _current.get() is FrameSource.LIVE


@contextmanager
def offline_frame() -> Iterator[None]:
    """把当前调用上下文标记为「离线帧」的上下文管理器。

    进入置 OFFLINE;退出(含异常退出)复位到进入前的值——嵌套时内层退出不会
    把外层的标记也清掉。效果限于当前执行线程 / 任务的上下文副本。
    """
    token = _current.set(FrameSource.OFFLINE)
    try:
        yield
    finally:
        _current.reset(token)


#: 当前识别链是否正由 ``SrBackendContext.analyze`` 的识别器段处理(只读识别标记)。
#: 缺省假——画面 op、画面观察器、直接调读链的测试 / 脚本都不进 ``readonly_frame()``。
_readonly: contextvars.ContextVar[bool] = contextvars.ContextVar(
    'sr_od_frame_readonly', default=False)


def frame_is_readonly() -> bool:
    """当前这一帧是不是正由 ``analyze`` 的识别器段处理(缺省 False;``readonly_frame()`` 内为 True)。

    它与帧来源是两个独立的信号:实时帧走识别器段时 ``frame_is_live()`` 仍为真,
    ``frame_is_live()`` 只回答「这张图是不是刚从窗口截的」。会写状态容器的读数函数
    看到本信号为真就要跳过——公共包对识别器的契约是纯读。
    """
    return _readonly.get()


@contextmanager
def readonly_frame() -> Iterator[None]:
    """把当前调用上下文标记为「只读识别」的上下文管理器。

    进入置真;退出(含异常退出)复位到进入前的值——嵌套时内层退出不会把外层的
    标记也清掉。效果限于当前执行线程 / 任务的上下文副本。
    """
    token = _readonly.set(True)
    try:
        yield
    finally:
        _readonly.reset(token)
