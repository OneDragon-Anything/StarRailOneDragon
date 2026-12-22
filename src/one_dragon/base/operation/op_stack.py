"""操作单元调用栈:记着此刻从最外层到最里层正在执行的操作单元。

跑运行的线程经 push/pop 进出栈;查状态的线程经 snapshot() 取某一刻完整的一条链。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log

if TYPE_CHECKING:
    from one_dragon.base.operation.operation import Operation


@dataclass(frozen=True, slots=True)
class OpStackFrame:
    """栈里的一层。不可变;节点名和重试次数每轮都在变,不存进栈,从操作单元上现读。"""

    op: Operation

    @property
    def op_class(self) -> str:
        """这一层的操作单元类名"""
        return self.op.__class__.__name__

    @property
    def node(self) -> str | None:
        """当前节点名;刚进栈、节点网络还没建好时是 None"""
        current_node = getattr(self.op, '_current_node', None)
        return current_node.cn if current_node is not None else None

    @property
    def retry_count(self) -> int:
        """这一层当前这个节点的重试次数;换到下一个节点就归零"""
        return getattr(self.op, 'node_retry_times', 0)


class OpStack:
    """push/pop 由 Operation.execute() 调用;snapshot 给别的线程查状态用。"""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._frames: list[OpStackFrame] = []

    def push(self, op: Operation) -> None:
        """把这个操作单元记成新的一层,压在最上面。"""
        frame = OpStackFrame(op=op)
        with self._lock:
            self._frames.append(frame)

    def pop(self, op: Operation) -> None:
        """把这个操作单元从栈里拿掉。

        栈顶就是自己时弹出;栈顶不是自己时,从上往下找到第一个是自己的删掉,
        压在它上面的层不动(那些层的 execute() 还没返回,还在跑);
        整个栈里都没有自己时什么都不做。三种情况都不抛异常——出栈的代码在
        execute() 的 finally 里,这里抛会把操作单元真正的结果或异常盖掉。
        """
        op_class_name = op.__class__.__name__
        above_class_name: str | None = None
        removed = False
        with self._lock:
            if self._frames and self._frames[-1].op is op:
                self._frames.pop()
                return
            for idx in range(len(self._frames) - 1, -1, -1):
                if self._frames[idx].op is op:
                    above = self._frames[idx + 1] if idx + 1 < len(self._frames) else None
                    above_class_name = above.op_class if above is not None else None
                    del self._frames[idx]
                    removed = True
                    break
        if removed:
            log.warning('出栈时栈顶不是自己 %s,上面压着 %s', op_class_name, above_class_name)
        else:
            log.warning('出栈时栈里没有这个操作单元 %s', op_class_name)

    def snapshot(self) -> list[OpStackFrame]:
        """返回此刻整条链的一份拷贝。下标 0 是最外层,最后一个是最里层;栈空时返回空列表。"""
        with self._lock:
            return list(self._frames)
