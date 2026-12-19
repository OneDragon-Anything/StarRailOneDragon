"""后端服务层：传输无关地包装 SrContext，提供感知/操作方法。

本模块是后端 game 切片的地基：
- ``SrBackendContext`` 持有 ``SrContext``，管理其生命周期，并对外暴露与
  传输协议（HTTP/IPC 等）无关的感知/操作方法。
- ``BackendNotReadyError`` 在前置校验失败（SrContext 尚未就绪）时抛出。

game 切片方法（``check_window``/``analyze``）从
``SrContext`` 的控制器、OCR 服务、运行上下文中读取数据，并以 ``sr_od.backend.schemas``
中的传输无关结构返回。运行类操作（``start_run``/``run_one_dragon``/
``run_standalone_app``/``query_status``/``stop``）统一委托给单个 ``RunSlot``，
槽内按 app / op 路径分派（详见 ``RunSlot``）。
"""

import asyncio
import contextlib
import json
import os
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.config.basic_game_config import TypeInputWay
from one_dragon.base.controller.pc_clipboard import PcClipboard
from one_dragon.base.controller.stop_guard import (
    StopRunInterrupted,
    stop_guard_exemption,
)
from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.operation import window_run_mutex
from one_dragon.base.operation.application import application_const
from one_dragon.base.operation.application.application_run_context import (
    RunFinishReason,
)
from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_area import ScreenArea
from one_dragon.base.screen.screen_info import ScreenInfo
from one_dragon.utils import cv2_utils, debug_utils, os_utils, str_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log, mask_text
from sr_od.backend import data_lookup
from sr_od.backend.schemas import (
    AnalyzeScreenResult,
    ApplicationInfo,
    ApplicationListResult,
    AreaMutationResult,
    GotoScreenResult,
    InputTextResult,
    InstanceInfo,
    InstanceListResult,
    OcrText,
    RecordScreenResult,
    RunStatusResult,
    RunStopResult,
    ScreenCreateResult,
    ScreenDeleteResult,
    StateSync,
    WindowStatus,
)
from sr_od.backend.screen_match import find_screen_matches
from sr_od.backend.screen_observer_scan import get_observer
from sr_od.backend.screen_recognizer_scan import get_recognizer
from sr_od.context.frame_source import offline_frame, readonly_frame
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.operation.operation import Operation
    from one_dragon.base.screen.screen_observer import ScreenObserver
    from sr_od.application.currency_war.knowledge.cw_char_base_skills import (
        CharBaseSkill,
    )
    from sr_od.backend.screen_match import ScreenMatch


class AnalyzeScreenError(Exception):
    """画面分析失败(窗口未就绪 / 截图失败 / 截图读取失败 / 识别内部异常 /
    写对局状态时画面观察器抛了异常)。

    失败走异常通道(MCP 层转 tool error、HTTP 层转错误响应),不占成功返回结构。
    """

    pass


class ScreenInfoError(Exception):
    """画面建档校验失败(area CRUD 的入参/引用校验:area_name 空 / pc_rect 非法 /
    模板不存在 / 画面或 area 未找到等)。

    失败走异常通道,不占成功返回结构。
    """

    pass


class ScreenWriteBusyError(Exception):
    """画面档案写档互斥拒绝:已有写档调用进行中时,新写档请求立即失败(fail-fast,非排队)。

    用户裁定(2026-11-24):merged 画面缓存全量重写不支持并发,同 server 并发
    写档互相覆盖(待跟进事项 §一.54);并发到达的后续写档请求快速失败并提示等待
    重试,由调用方稍后自行重试。读类调用不受影响。
    """

    pass


class RunStartRefusedError(Exception):
    """运行受理被拒(单跑道已有运行 / 游戏窗口被其他进程占用)。

    文案区分两类原因(双进程交替操作事故的排查教训);调用方可据此行动
    (stop_run 停当前运行后重试 / get_run_status 查现状),走异常通道
    (MCP isError=True / HTTP 错误响应)表达「本次启动意图未达成」。
    """

    pass


class InstanceSwitchError(Exception):
    """切换账号实例被拒(运行槽已有运行在进行中)。

    运行中实例不变:调用方先 get_run_status 查现状,必要时 stop_run 后再切换。
    走异常通道(仅 MCP 通道,HTTP 无账号端点)。
    """


def _screen_not_found_error(screen_loader: object, screen_name: str, original: Exception) -> ScreenInfoError:
    """画面名未找到的统一包装:文案带「完全一致」提示 + 既有画面名示例 + 指路句。

    screen_loader.get_screen 未找到抛裸 Exception,各建档工具统一 catch 后
    经本函数转 ScreenInfoError,保证同族口径一致。
    """
    known = '、'.join(sorted(s.screen_name for s in screen_loader.screen_info_list)[:10])
    return ScreenInfoError(
        f'画面名未找到: {screen_name}(须与 screen_info 的 screen_name 完全一致;'
        f'示例: {known} …可用 list_screen_names 工具查全量;原始错误: {original})')


def _iso(ts: float | None) -> str | None:
    """epoch 秒 → ISO 字符串(None 透传)。"""
    if ts is None:
        return None
    return datetime.fromtimestamp(ts).isoformat()


def _validate_pc_rect(pc_rect: list[int]) -> str | None:
    """校验 pc_rect=[x1,y1,x2,y2];合法返 None,否则返错误描述。"""
    if (not isinstance(pc_rect, list) or len(pc_rect) != 4
            or not all(isinstance(v, int) for v in pc_rect)):
        return f'pc_rect 非法(需 4 个整数): {pc_rect}'
    x1, y1, x2, y2 = pc_rect
    if not (0 <= x1 < x2 <= 1920 and 0 <= y1 < y2 <= 1080):
        return f'pc_rect 越界或非正(需 1920×1080 内、x2>x1、y2>y1): {pc_rect}'
    return None


class RunState(str, Enum):
    """运行槽状态。

    IDLE:从未运行;RUNNING:operation 活(含 stop 后退出中的间隙,统一报 RUNNING);
    SUCCESS/FAILED/STOPPED:终态(固化)。无 PAUSED(当前不可达)、无 STOPPING(框架无此态)。
    """

    IDLE = 'idle'
    RUNNING = 'running'
    SUCCESS = 'success'
    FAILED = 'failed'
    STOPPED = 'stopped'


class RunType(str, Enum):
    """运行单元类型:app 路径委托 run_application,op 路径槽自管生命周期。"""

    APPLICATION = 'application'
    OPERATION = 'operation'


class RunSlot:
    """单跑道运行槽:MCP/HTTP 共享,固化终态,运行中读 operation 实例。

    状态判据用固化字段 terminal_state(单一事实源),不读 run_context 推中间态。
    详见 docs/superpowers/specs/2026-07-05-mcp-run-state-design.md。
    """

    def __init__(self, ctx: 'SrContext', thread_name_prefix: str = 'sr_backend_run') -> None:
        self._ctx: SrContext = ctx
        self._lock: threading.Lock = threading.Lock()
        self._executor: ThreadPoolExecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=thread_name_prefix)
        self.source: str | None = None
        self.op_id: str | None = None          # 唯一标识(定位用):app 路径=app_id、op 路径=display_name 或类名
        self.run_type: RunType | None = None   # APPLICATION / OPERATION
        self.app: str | None = None            # 展示名(_run 内固化):op 路径=op.op_name、app 路径=get_application_name
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.terminal_state: RunState | None = None
        self.last_status: str | None = None
        self.failed_node: str | None = None
        self.future: Future | None = None
        self.current_op: Operation | None = None
        # 最近一次 _start 拒绝的原因;None = 拒绝源于本进程已有运行。
        # 跨进程窗口占用与本进程已有 run 须可区分,受理成功时清空。
        self.last_refusal_reason: str | None = None

    def is_running(self) -> bool:
        """当前槽是否有未完成的运行。"""
        with self._lock:
            return self.future is not None and not self.future.done()

    def has_history(self) -> bool:
        """当前槽是否有可查询的历史运行。"""
        with self._lock:
            return self.started_at is not None

    def run_if_idle(self, fn: Callable[[], None]) -> bool:
        """槽空闲时在锁内执行 ``fn`` 并返回 True;有未完成的运行时不执行,返回 False。

        判忙条件与 ``_start`` 的受理检查相同,且共用同一把锁:``fn`` 执行期间不会有运行
        被提交,与运行受理互斥。需要返回值的调用方在闭包里带出。
        """
        with self._lock:
            if self.future is not None and not self.future.done():
                return False
            fn()
            return True

    def _start(
        self,
        source: str,
        op_factory: 'Callable[[SrContext], Operation] | None' = None,
        app_id: str | None = None,
        instance_idx: int | None = None,
        group_id: str | None = None,
        display_name: str | None = None,
        refresh_config: 'Callable[[], None] | None' = None,
    ) -> tuple[bool, Future | None]:
        """触发运行(单跑道)。op_factory 与 app_id 二选一,互斥校验。

        - op 路径(op_factory):槽自管 start_running/execute/stop_running(open_game / 自定义 op)。
        - app 路径(app_id):委托 run_application(复用 GUI/CLI 共享入口)。

        check 与 submit 在同一把锁内原子,消除跨槽 check-then-act 竞态。

        Args:
            source: 触发方标识(如 ``"mcp"``/``"http"``)。
            op_factory: operation 构造器(op 路径,与 app_id 互斥)。
            app_id: 应用 id(app 路径,与 op_factory 互斥)。
            instance_idx: 账号实例下标;op 路径 None 时取 ctx.current_instance_idx。
            group_id: 应用组 id(app 路径)。
            display_name: op 路径定位标识(如 op_id);None 时 _run 内 fallback 类名。
            refresh_config: 配置刷新钩子(app 路径在 run_application 前、_start 已赢锁后调用)。

        Returns:
            (ok, future):ok=False 表示已有运行在进行(future=None);ok=True 表示已启动。

        Raises:
            ValueError: op_factory 与 app_id 同时传或同时缺省。
        """
        if (op_factory is None) == (app_id is None):
            raise ValueError('op_factory 与 app_id 必须二选一')
        with self._lock:
            if self.future is not None and not self.future.done():
                # 本进程已有 run 的拒绝:清掉可能残留的上一次拒绝原因,让拒绝
                # 响应回落「已有运行在进行中」历史文案(每次拒绝只记自己的因)。
                self.last_refusal_reason = None
                return False, None                         # 单跑道:已在跑就拒(拒绝路径不刷新配置)
            # 跨进程窗口占用探测:本槽空闲但游戏窗口被他进程驱动时,受理前即拒。
            # 权威判定仍在运行门(start_running 真实取锁),此处只是快速拒绝的提示层;
            # 探测有竞态窗口,漏过时由运行门兜住、运行快速失败。
            blocker = window_run_mutex.describe_window_blocker(self._ctx.controller)
            if blocker is not None:
                self.last_refusal_reason = f'游戏窗口被他进程占用({blocker})'
                return False, None
            self.last_refusal_reason = None
            self.terminal_state = None
            self.last_status = None
            self.failed_node = None
            self.finished_at = None
            self.op_id = app_id or display_name            # app 路径=app_id;op 路径=display_name,未传则 _run 内 fallback 类名
            self.run_type = RunType.APPLICATION if app_id is not None else RunType.OPERATION
            self.app = None                                # 展示名待 _run 填
            self.source = source
            self.started_at = time.time()
            self.future = self._executor.submit(
                self._run, source, op_factory, app_id, instance_idx, group_id, refresh_config,
            )
            return True, self.future

    def _run(
        self,
        source: str,
        op_factory: 'Callable[[SrContext], Operation] | None',
        app_id: str | None,
        instance_idx: int | None,
        group_id: str | None,
        refresh_config: 'Callable[[], None] | None',
    ) -> OperationResult | None:
        """后台线程:按 app / op 分派执行,顶层 try/except/finally 固化终态。

        - app 路径:refresh_config → 委托 run_application → 读 last_application_result。
        - op 路径:start_running → op_factory(ctx) → op.execute() → stop_running。

        任何异常都固化终态(镜像原 RunSlot 安全网),避免卡 terminal_state=None/RUNNING。
        """
        ctx = self._ctx
        run_context = ctx.run_context
        result: OperationResult | None = None
        failed_node: str | None = None
        try:
            if app_id is not None:
                # —— app 路径:委托 run_application(共享入口)——
                if refresh_config is not None:
                    refresh_config()                       # 槽线程内、_start 已赢锁后、run_application 前(修刷新竞态)
                # 刷新后再读实例下标(refresh_config 可能切实例),修 instance_idx 回归
                run_context.current_instance_idx = ctx.current_instance_idx
                try:
                    self.app = run_context.get_application_name(app_id)   # 固化应用中文名
                except Exception:  # noqa: BLE001
                    self.app = app_id
                run_result = run_context.run_application(
                    app_id, run_context.current_instance_idx, group_id
                )
                if run_result.finish_reason == RunFinishReason.NOT_STARTED:
                    # 未启动时透出跨进程窗口占用(若有):占用拒绝与其它未启动
                    # 原因须可区分,否则 agent 只见 NOT_STARTED 无从归因。
                    blocker = getattr(run_context, 'window_mutex_blocker', None)
                    if isinstance(blocker, str) and blocker:
                        result = OperationResult(
                            success=False,
                            status=f'应用未启动: 游戏窗口被他进程占用({blocker})',
                        )
                    else:
                        result = OperationResult(
                            success=False,
                            status=f'应用运行失败: {run_result.finish_reason}',
                        )
                else:
                    result = run_context.last_application_result
                    if result is None:
                        result = OperationResult(
                            success=False,
                            status=f'应用运行失败: {run_result.finish_reason}',
                        )
            else:
                # —— op 路径:槽自管生命周期(open_game / 自定义 op 通用)——
                run_context.current_instance_idx = instance_idx if instance_idx is not None else ctx.current_instance_idx
                if not run_context.start_running():
                    # 失败原因区分跨进程窗口占用与进程内其它运行(运行门在
                    # window_mutex_blocker 记录占用描述;isinstance 防测试替身)。
                    blocker = getattr(run_context, 'window_mutex_blocker', None)
                    if isinstance(blocker, str) and blocker:
                        result = OperationResult(
                            success=False,
                            status=f'start_running 失败(游戏窗口被他进程占用: {blocker})',
                        )
                    else:
                        result = OperationResult(success=False, status='start_running 失败(有其它运行)')
                else:
                    op: Operation | None = None
                    try:
                        op = op_factory(ctx)
                        with self._lock:
                            self.current_op = op
                            if self.op_id is None:
                                self.op_id = op.__class__.__name__   # open_game 未传 display_name 时 fallback 类名
                            self.app = op.op_name or op.__class__.__name__   # 优先 Operation.op_name(中文),空时类名
                        result = op.execute()
                    except StopRunInterrupted:
                        # 停机守卫穿透到顶层:收尾「已停止」,终态计算
                        # 按 '已停止' 前缀落 STOPPED,不误标执行异常。
                        result = OperationResult(success=False, status='已停止[guard]')
                    except Exception as e:  # noqa: BLE001 execute 抛异常也兜住,避免卡 RUNNING
                        result = OperationResult(success=False, status=f'执行异常: {e}')
                    finally:
                        # 清除句柄前本地捕获失败节点(修 failed_node 丢失),与原 RunSlot 一致
                        failed_node = getattr(getattr(op, '_current_node', None), 'cn', None) if op is not None else None
                        with self._lock:
                            self.current_op = None
                        # 正常收尾而非 stop_running:op 自然完成后清理运行态,
                        # 不置停机中断一次性标志位——否则后续 MCP 手动操作(残局清理)会被守卫误拦。
                        run_context.finish_running()
        except StopRunInterrupted:
            # 停机守卫穿透(app 路径兜底:run_application 已收尾,此为
            # refresh_config 等外层环节被拦的极端路径):不误标执行异常。
            result = OperationResult(success=False, status='已停止[guard]')
        except Exception as e:  # noqa: BLE001 兜底:refresh_config/run_application 等抛异常也固化,避免卡 RUNNING
            result = OperationResult(success=False, status=f'执行异常: {e}')
        finally:
            # —— 固化终态(任何路径都执行)——
            # 此处任何一处抛异常会让 future 异态完成且被 executor 静默吞掉,terminal_state 永不赋值、状态恒报 running
            # (stop_run/新 _start 又认为无运行);内层再兜一层:异常时强制 FAILED + 栈留痕。
            try:
                _status = result.status if (result is not None and result.status) else ''
                terminal = (RunState.SUCCESS if (result is not None and result.success)
                            else RunState.STOPPED if _status.startswith('已停止')
                            else RunState.FAILED)
                if failed_node is None:
                    failed_node = self._node_name() or (_status or None)
            except Exception as e:  # noqa: BLE001 固化前置计算炸 → 强制失败终态,别让状态悬空
                from one_dragon.utils.log_utils import log as _diag_log
                _diag_log.error('[slot-diag] 终态计算异常(强制 FAILED): %s', e, exc_info=True)
                terminal = RunState.FAILED
                result = OperationResult(success=False, status=f'终态计算异常: {e}')
            with self._lock:
                self.terminal_state = terminal
                self.last_status = result.status if result is not None else '执行异常'
                self.failed_node = failed_node if terminal == RunState.FAILED else None   # 仅 FAILED 记失败节点
                self.finished_at = time.time()
            from one_dragon.utils.log_utils import log as _diag_log
            _diag_log.info('[slot-diag] _run finally 固化: terminal=%s op_id=%s', terminal, self.op_id)
        return result

    def _node_name(self) -> str | None:
        """统一读进度句柄的当前节点(app 路径读 current_application,op 路径读 current_op)。"""
        op = self.current_op or self._ctx.run_context.current_application
        node = getattr(op, '_current_node', None) if op is not None else None
        return getattr(node, 'cn', None) if node is not None else None

    def _query_status(self) -> RunStatusResult:
        """查询运行状态。判据用固化 terminal_state(单一事实源),不读 run_context。

        终态:返固化 terminal_state + last_status/failed_node。
        运行中(started_at 非 None 且 terminal_state None):统一 RUNNING,
        进度读 progress = current_op or run_context.current_application(Application 也是 Operation)。
        空闲(从未运行,started_at None):返 idle。
        """
        with self._lock:
            if self.terminal_state is not None:
                duration = (self.finished_at - self.started_at) if (self.finished_at and self.started_at) else None
                return RunStatusResult(
                    state=self.terminal_state.value,
                    source=self.source, app=self.app,
                    started_at=_iso(self.started_at), duration_seconds=duration,
                    last_status=self.last_status, failed_node=self.failed_node,
                )
            source = self.source
            app = self.app
            started_at = self.started_at
            op = self.current_op
            if started_at is None:
                return RunStatusResult(state=RunState.IDLE.value, source=source)
        # 进度句柄:op 路径读 current_op,app 路径(current_op=None)读 run_context.current_application
        progress = op if op is not None else self._ctx.run_context.current_application
        # 沿节点挂载的子 op 下钻到最深执行层:节点执行子 op 时 node.op 就是阻塞中的实例,
        # 一条龙顶层 app 的节点只报「跑某应用」,查询方需要的是真正在执行的子 op 与其节点;
        # 子 op 已受理未进节点时 _current_node 为 None,下钻到该层终止,当前层仍如实返回。
        while progress is not None:
            node = getattr(progress, '_current_node', None)
            if node is None or getattr(node, 'op', None) is None:
                break
            progress = node.op
        node = getattr(progress, '_current_node', None) if progress is not None else None
        current_node = getattr(node, 'cn', None) if node is not None else None
        current_op = progress.__class__.__name__ if progress is not None else None
        retry_count = getattr(progress, 'node_retry_times', None) if progress is not None else None
        duration = (time.time() - started_at) if started_at else None
        return RunStatusResult(
            state=RunState.RUNNING.value,
            source=source, app=app,
            started_at=_iso(started_at), duration_seconds=duration,
            current_op=current_op, current_node=current_node, retry_count=retry_count,
        )

    def _stop(self) -> tuple[bool, str | None]:
        """发出停止信号(run_context.stop_running 直接设 STOP,非阻塞)。

        operation 实际退出有过渡期(下一轮才退),期间 _query_status 仍报 running。

        Returns:
            (stopped, source):无运行 → (False, None);否则 (True, 被停运行的触发方)。
        """
        with self._lock:
            if self.future is None or self.future.done():
                return False, None
            source = self.source
        self._ctx.run_context.stop_running(reason='mcp:stop_run')
        return True, source

    def shutdown(self) -> None:
        """关闭运行槽:停掉单跑道线程池,释放其后台线程。

        backend 关闭时调用;不等待在跑的 operation(ThreadPoolExecutor 无法中断
        在跑任务,仍在跑的会在进程退出时随线程结束)。``cancel_futures`` 取消排队
        中的 future(Py3.9+,本项目 3.11 满足)。
        """
        self._executor.shutdown(wait=False, cancel_futures=True)


class BackendNotReadyError(Exception):
    """后端未就绪。

    当 ``SrContext`` 尚未完成初始化，或控制器/游戏窗口缺失时抛出，
    用于在调用 game 切片方法前做统一的前置校验。
    """


def _save_screenshot(image: 'MatLike') -> str:
    """将 RGB 截图以 BGR 写盘到 ``.debug/sr_od_mcp/screenshot/``,返回绝对路径。

    Args:
        image: backend ``analyze`` 截到的 RGB ``ndarray``。

    Returns:
        保存后的截图文件绝对路径。

    Raises:
        RuntimeError: ``cv2.imwrite`` 写盘失败时抛出。
    """
    import cv2

    screenshot_dir = Path(os_utils.get_path_under_work_dir('.debug', 'sr_od_mcp', 'screenshot'))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    img_path = screenshot_dir / f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.png"
    bgr_image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    if not cv2.imwrite(str(img_path), bgr_image):
        raise RuntimeError(f'截图写盘失败: {img_path}')
    return str(img_path)


# start 模式宽限期(秒):覆盖 gdigrab 打开 + 编码器会话初始化(实测约 1.5-2s 产出
# 首帧),又要短于「活着但注定失败」的误报窗口——采集源/编码器错误均在 1s 内退出,
# 2.5s 能把两类干净分开。
_RECORDER_START_GRACE_SECONDS: float = 2.5


def _resolve_ffmpeg_exe() -> str | None:
    """延迟解析 ffmpeg 路径(imageio_ffmpeg → PATH),缺失返回 None。

    延迟导入的原因:imageio-ffmpeg 是 dev 依赖,缺失时不能影响 server 启动,
    只能在真正录屏时暴露。
    """
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        import shutil
        return shutil.which('ffmpeg')


def _probe_h264_nvenc(ffexe: str) -> bool:
    """探测本机 h264_nvenc 可用性:lavfi 合成源试编码 3 帧,可用返回 True。

    为什么探测而不是直接录:无 NVIDIA 显卡/驱动的机器上 nvenc 在编码器初始化时
    直接退出,录屏以失败告终。合成源试编码约 0.3s(实测)换确定性的编码器
    选择,不可用时回退 libx264 软编(imageio-ffmpeg 自带),去除硬编码的
    NVIDIA 硬依赖。探测异常(如缺 lavfi 滤镜)一律按不可用处理,走向软编。
    """
    try:
        proc = subprocess.run(
            [ffexe, '-hide_banner', '-loglevel', 'error',
             '-f', 'lavfi', '-i', 'color=c=black:s=256x256:d=0.1',
             '-frames:v', '3', '-c:v', 'h264_nvenc', '-f', 'null', '-'],
            capture_output=True, timeout=10,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _record_dir() -> Path:
    """录屏输出目录。独立成函数仅为让测试重定向到 tmp_path(禁写真实 .debug)。"""
    return Path('.debug', 'record')


def _build_record_cmd(
    ffexe: str,
    input_arg: str,
    encoder: str,
    out_path: str,
    mode: str,
    fps: int,
    bitrate: str,
    duration: float,
) -> list[str]:
    """组装 ffmpeg 录屏命令。fragmented 参数组仅 start 模式携带,见分支内注释。"""
    cmd = [ffexe, '-hide_banner', '-loglevel', 'error',
           '-f', 'gdigrab', '-framerate', str(fps), '-draw_mouse', '1',
           '-i', input_arg,
           '-c:v', encoder, '-preset', 'fast', '-b:v', bitrate,
           '-pix_fmt', 'yuv420p']
    if mode == 'fixed':
        # -t 让 ffmpeg 录满自停:正常收尾写 moov trailer,产出干净 mp4。
        cmd += ['-t', str(duration)]
    else:
        # start 模式 = kill-safe fragmented mp4,四个参数缺一不可,少任何一件被 kill 后都不可播:
        # empty_moov 误拼会让 ffmpeg 直接退出、产出 0 字节文件;g=fps 让 frag_keyframe 每秒切一个 fragment;
        # flush_packets=1 把每个 fragment 立刻写盘;nvenc 须 delay=0(默认攒到 EOF 才吐包,kill 全丢;libx264 无此选项)。
        cmd += ['-g', str(fps),
                '-movflags', '+frag_keyframe+empty_moov+default_base_moof',
                '-flush_packets', '1']
        if encoder == 'h264_nvenc':
            cmd += ['-delay', '0']
    cmd += [out_path, '-y']
    return cmd


def _drain_stderr(proc: subprocess.Popen, limit: int = 400) -> str:
    """读出子进程 stderr 摘要文本(loglevel error 下输出量极小,不会撑爆管道)。

    Args:
        proc: 目标进程(通常已退出;stderr 可能为 None——继承句柄或假对象)。
        limit: 摘要最大字符数。

    Returns:
        去掉换行后的 stderr 前 ``limit`` 字符;读不到返回空串。
    """
    stream = getattr(proc, 'stderr', None)
    if stream is None:
        return ''
    try:
        text = stream.read().decode('utf-8', errors='replace')
    except Exception:
        return ''
    return ' '.join(text.split())[:limit]


def _wait_recorder_early_death(proc: subprocess.Popen, grace_seconds: float) -> str | None:
    """start 模式宽限等待:ffmpeg 在宽限期内退出则返回 stderr 摘要,存活返回 None。

    为什么需要:Popen 成功不等于 ffmpeg 活着——坏 flag、编码器不可用、采集源
    失败都会让它在启动后 1 秒内退出;不检查就会把死进程当「录屏中」报给调用方,
    stop 收尾拿到 0 字节文件还报成功。
    """
    time.sleep(grace_seconds)
    if proc.poll() is None:
        return None
    err = _drain_stderr(proc)
    return err if err else f'ffmpeg 已退出(returncode={proc.returncode})'


def _observer_failure_text(e: BaseException) -> str:
    """画面观察器抛异常时的错误文案:出了什么事、这一帧的状态不能用、下一步怎么做。

    观察器抛异常时读数可能已经写进去一部分,所以这一帧的状态整体不能用,不能只当
    「少一份数据」;调用方只看这条文案就知道该停下、可以怎样重调。
    """
    return (f'写对局状态时出错,这一帧的状态不可用,不要照它做动作。'
            f'{type(e).__name__}: {e}。过几秒重调一次 analyze_screen;还出错就停下来回报。')


#: 布局变体消歧表:键 = 基础画面名,值 = 更具体的布局画面名(键画面的整页布局变体)。
#: 画面档同帧双命中时 get_match_screen_name 按加载顺序取先命中者,路由点击落点
#: 不确定;goto_screen 在点击前用本表把基础画面解析成具体布局画面——直接探测
#: 具体布局画面自己的 id_mark 在不在场,不依赖加载顺序。新增布局变体画面时在此登记。
_LAYOUT_REFINEMENT: dict[str, str] = {
    '虚构叙事-选关': '虚构叙事-选关-通关后',
    '逐光捡金': '逐光捡金-通关后',
}

#: goto_screen 一步内认不出画面时的重采等待(秒)与最多重采次数:等 1 秒 = op 层
#: round_by_goto_screen 的 retry_wait 缺省;重采 3 次 = 一个节点的重试预算,加首跑
#: 共 4 个采样点,盖住 2~4 秒量级的转场动画。
GOTO_SCREEN_UNKNOWN_RETRY_WAIT: float = 1.0
GOTO_SCREEN_UNKNOWN_RETRIES: int = 3


def _refine_layout_variant(ctx: 'SrContext', image: 'MatLike', current: str) -> str:
    """按布局消歧表把识别出的基础画面解析成实际布局画面(见 ``_LAYOUT_REFINEMENT``)。

    判据 = 具体布局画面的全部 id_mark 在这一帧全命中(``is_target_screen``);
    不在场(或画面档未加载)保持原识别结果。
    """
    refined = _LAYOUT_REFINEMENT.get(current)
    if refined is None:
        return current
    try:
        if screen_utils.is_target_screen(ctx, image, screen_name=refined):
            return refined
    except Exception as e:
        log.warning('布局消歧探测失败,按识别结果 %s 继续: %s', current, e)
    return current


class SrBackendContext:
    """后端 context：持有 ``SrContext``，管理生命周期，暴露传输无关方法。

    设计要点：
        - 生命周期方法（``start``/``shutdown``）通过 ``asyncio.to_thread``
          在线程池中调用 ``SrContext`` 的同步初始化/清理逻辑，避免阻塞事件循环。
        - ``ctx`` 属性仅供同进程内部使用，不应通过适配器对外暴露原始 context。
        - 不做就绪校验的方法有六类，其余对外方法在进入业务逻辑前先调用 ``_ensure_ready`` 校验：
          运行槽委托入口（``start_run`` / ``query_status`` / ``stop``，及 ``query_status``
          附带的画面识别 ``recognize_current_screen``）；账号实例方法
          （``align_active_instance`` / ``list_instances`` / ``switch_instance``，只读写配置文件
          和进程内的账号下标，不需要游戏在线）；运行受理被拒时的文案装配
          （``run_refusal_response`` / ``run_refusal_error``，只读运行状态）与生命周期方法
          （``start`` / ``shutdown``）；养成数据查询（``lookup_character`` / ``lookup_light_cone`` /
          ``char_base_skills``，只用到 ctx 上惰性构造的服务，不依赖上下文初始化的任何产物）；
          画面建档读写（``upsert_screen_area`` / ``delete_screen_area`` / ``delete_screen`` /
          ``create_screen`` / ``list_screen_names`` / ``get_screen_detail``，只读写画面档文件，
          不需要游戏在线）；录屏（``record_screen``，独立于运行槽）。
    """

    def __init__(self, ctx: SrContext) -> None:
        """初始化后端 context。

        Args:
            ctx: 被包装的 ``SrContext`` 实例，由调用方负责构造并注入。
        """
        self._ctx: SrContext = ctx
        self.run_slot: RunSlot = RunSlot(ctx)
        # 画面档案写档互斥:同一时刻只放行一个写档调用,防并发写 _od_merged.yml 全量重写互相覆盖。
        # 作用域=单次写档调用全程(校验→改内存→写分文件+merged 全量重写→reload),不只包 save 一步
        # (并发改内存会让遍历炸迭代或写出交叠内容);MCP 与 HTTP 适配器共用同一实例,此处加锁两通道全覆盖。
        self._screen_write_lock = threading.Lock()
        # 录屏状态(dev-only record_screen 用);操作类,独立于单跑道,可与 bot run 并行。
        self._recorder_lock = threading.Lock()
        self._recorder_proc: subprocess.Popen | None = None
        self._recorder_path: str | None = None
        # 已探测的录屏视频编码器('h264_nvenc'|'libx264');None=未探测(首次录屏时探测一次)。
        self._recorder_encoder: str | None = None

    @property
    def ctx(self) -> SrContext:
        """底层 ``SrContext``（仅同进程内部使用，不对外通过适配器暴露）。"""
        return self._ctx

    def _ensure_ready(self) -> None:
        """前置校验：确认 ``SrContext`` 已完成初始化、可运行应用。

        Raises:
            BackendNotReadyError: 当 ``ctx.ready_for_application`` 为 False 时抛出。
        """
        if not self._ctx.ready_for_application:
            raise BackendNotReadyError('SrContext 未就绪（ready_for_application=False）')

    @contextlib.contextmanager
    def _screen_write_mutex(self) -> Iterator[None]:
        """画面档案写档互斥(非重入):同一时刻只放行一个写档调用。

        acquire(blocking=False) 抢不到锁立即抛 ``ScreenWriteBusyError``
        (fail-fast,非排队阻塞——用户裁定 2026-11-24,并发后续请求直接失败
        提示等待重试);抢到后全程持锁,finally 必释放——写档中途任何异常
        (校验 / IO)都不留死锁。

        Raises:
            ScreenWriteBusyError: 已有写档调用进行中。
        """
        if not self._screen_write_lock.acquire(blocking=False):
            raise ScreenWriteBusyError(
                '画面档案正在被修改(上一次写档调用尚未完成),请等待重试;'
                '不要并发提交画面建档写操作')
        try:
            yield
        finally:
            self._screen_write_lock.release()

    def _reload_global_config(self) -> int | None:
        """重建全局配置对象 ``one_dragon_config``（丢弃缓存、从 YAML 重新读取）。

        Returns:
            配置文件里标了启用的账号实例下标；没有启用实例时返回 None。
        """
        # one_dragon_config 是 cached_property；删除缓存后会从 YAML 重新构造。
        if 'one_dragon_config' in self._ctx.__dict__:
            del self._ctx.__dict__['one_dragon_config']
        active_instance = self._ctx.one_dragon_config.current_active_instance
        return getattr(active_instance, 'idx', None)

    def _apply_instance(self, instance_idx: int) -> None:
        """把服务进程的当前实例同步成 ``instance_idx``（只改进程内状态）。

        不写配置文件、不派发实例切换事件：本方法只用于「跟上配置文件里已经发生的变化」，
        写回是多余的写盘；服务进程内没有实例切换事件的监听者。实例变化时框架的
        ``on_switch_instance`` 会让操作组件换找窗口用的标题、按新账号的配置切换输入方式。
        """
        self._ctx.current_instance_idx = instance_idx
        self._ctx.reload_instance_config()
        self._ctx.on_switch_instance()

    def _align_active_instance_in_memory(self) -> None:
        """对齐的内核：配置文件里的启用实例与进程内当前实例不同时切过去，相同则什么都不动。"""
        active_instance_idx = self._reload_global_config()
        if isinstance(active_instance_idx, int) and active_instance_idx != self._ctx.current_instance_idx:
            self._apply_instance(active_instance_idx)

    def align_active_instance(self) -> None:
        """账号相关入口的调用前对齐：运行槽空闲时，把服务进程的当前实例同步成
        配置文件里标了启用的账号实例（当前激活实例）。

        有运行时不执行（运行中实例不变）。实例没变时只重建全局配置对象，不动任何缓存；
        实例变了时由 ``_apply_instance`` 同步进程内状态。不做就绪校验：对齐只读配置文件、
        更新进程内下标，不需要游戏或模型在线。
        """
        self.run_slot.run_if_idle(self._align_active_instance_in_memory)

    def _refresh_runtime_config(self) -> None:
        """刷新外部 GUI 可能已经写入 YAML 的运行配置。

        MCP server 是独立进程，GUI 修改配置后不会自动更新本进程内的
        ``YamlConfig`` / ``ApplicationFactory`` 缓存。运行前刷新一次，可减少
        独立应用选择、体力计划、自动战斗配置等与 GUI 设置不一致的问题。

        实例对齐段与 ``align_active_instance`` 共用内核；这里实例没变时也重载实例配置，
        让 GUI 改过的账号级配置在运行前生效。
        """
        active_instance_idx = self._reload_global_config()
        if isinstance(active_instance_idx, int) and active_instance_idx != self._ctx.current_instance_idx:
            # GUI 改了当前启用实例时，server 进程要同步切到同一个实例再运行。
            self._apply_instance(active_instance_idx)
        else:
            self._ctx.reload_instance_config()
        # 应用配置和运行记录在工厂里有缓存；运行前清掉，下一次读取会落到最新 YAML。
        self._ctx.run_context.clear_application_cache()
        self._ctx.app_group_manager.clear_config_cache()

    def check_window(self) -> WindowStatus:
        """检查游戏窗口状态。

        读取控制器上当前的游戏窗口信息，封装为传输无关的 ``WindowStatus`` 返回。
        窗口矩形不可用时，坐标/尺寸字段为 None。

        Returns:
            游戏窗口状态（标题、有效性、激活态、缩放、客户区矩形）。

        Raises:
            BackendNotReadyError: ``SrContext`` 未就绪，或控制器/游戏窗口未初始化时抛出。
        """
        self._ensure_ready()
        controller = self._ctx.controller
        if controller is None or controller.game_win is None:
            raise BackendNotReadyError('控制器或游戏窗口未初始化')
        game_win = controller.game_win
        rect = game_win.win_rect
        return WindowStatus(
            win_title=game_win.win_title,
            is_win_valid=game_win.is_win_valid,
            is_win_active=game_win.is_win_active,
            is_win_scale=game_win.is_win_scale,
            x=rect.x1 if rect is not None else None,
            y=rect.y1 if rect is not None else None,
            width=rect.width if rect is not None else None,
            height=rect.height if rect is not None else None,
        )

    def recognize_current_screen(self) -> str | None:
        """截图识别当前游戏画面名(运行状态查询附带的画面信息用)。

        独立截图(independent=True):运行中的 op 正共享控制器截图通道,
        走临时截图器避免争用;不落盘不外传故不打 UID 码。

        Returns:
            精确命中的画面名;窗口未就绪/截图失败/过渡帧或未建档无法识别时 None,
            由调用方决定如何呈现。
        """
        controller = self._ctx.controller
        if controller is None or not controller.is_game_window_ready:
            return None
        image = controller.get_screenshot(independent=True)
        if image is None:
            return None
        return screen_utils.get_match_screen_name(self._ctx, image, crop_first=False)

    def _resolve_game_hwnd_input(self) -> str | None:
        """解析游戏窗口的 gdigrab 输入串 ``hwnd=<句柄>``;解析不出有效窗口返回 None。

        为什么不让 gdigrab 按 title 找窗:gdigrab 的 ``title=`` 内部是 FindWindow
        按标题取第一处命中,会命中同名隐藏 0×0 窗录到无效画面(录屏通道诊断结论,
        产物存 .debug/record/);框架 ``PcGameWindow`` 用 pygetwindow 枚举 +
        ``is_win_valid`` + ``win_rect``(零尺寸客户区判无效、最小化先恢复)解析出
        的句柄与 bot 截图同源,是已验证的采集目标,以它为准。
        """
        try:
            controller = self._ctx.controller
            game_win = controller.game_win if controller is not None else None
            if game_win is None:
                return None
            hwnd = game_win.get_hwnd()
            if not hwnd or not game_win.is_win_valid or game_win.win_rect is None:
                return None
            return f'hwnd={int(hwnd)}'
        except Exception:
            return None

    def record_screen(
        self,
        mode: str = 'fixed',
        duration: float = 10.0,
        out_name: str = 'rec',
        fps: int = 30,
        capture: str = 'window',
        bitrate: str = '6M',
    ) -> RecordScreenResult:
        """录屏(dev-only,需 dev 依赖 imageio-ffmpeg)。操作类,不占单跑道,可与 bot run 并行。

        ffmpeg gdigrab 采集,跑在本 server 进程(Session 1 / 交互桌面),故能录到
        游戏画面 —— 从 SSH / 服务会话(Session 0)直跑 ffmpeg 会 BitBlt
        ACCESS_DENIED,录不到交互桌面,这是录屏放 backend 的根本原因。

        编码器自动探测:h264_nvenc 可用(有 NVIDIA 显卡)则用之,否则回退 libx264
        软编,结果带 ``encoder`` 字段可观测。

        Args:
            mode: 'fixed'(默认)= 录 ``duration`` 秒后 ffmpeg 自停(-t,正常写 moov,
                mp4 干净),阻塞返回; 'start'= 后台开始(返回 pid),之后调
                ``mode='stop'`` 收尾(启动后经宽限期存活检查,启动即死的 ffmpeg
                直接报错而不是假成功;fragmented mp4,被 kill 也安全可播);
                'stop'= 停止进行中的录屏。
            duration: fixed 模式录制秒数。
            out_name: 输出文件名(可带可不带 .mp4),存 ``.debug/record/``。
            fps: 帧率。
            capture: 'window'= 按框架解析的游戏窗口句柄(hwnd=,防同名隐藏窗,
                解析不到退回 desktop);'desktop'= 全桌面。
            bitrate: 目标码率,如 ``6M``。

        Returns:
            录屏操作结果(动作 / 产物路径 / pid / 编码器 / 退出码)。

        Raises:
            RuntimeError: 无 ffmpeg(装 dev 依赖) / ffmpeg 启动失败或非零退出 /
                stop 时无进行中录屏 / mode 不支持。imageio-ffmpeg 为延迟导入,
                缺失不影响 server 启动。
        """
        with self._recorder_lock:
            if mode == 'stop':
                proc = self._recorder_proc
                out = self._recorder_path
                self._recorder_proc = None
                self._recorder_path = None
                if proc is None:
                    raise RuntimeError('没有正在进行的录屏')
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    with contextlib.suppress(Exception):
                        proc.kill()
                # fragmented mp4 被 TerminateProcess 截断也保持可播(参数组依据见
                # _build_record_cmd start 分支),故 stop 无需优雅收尾。
                return RecordScreenResult(action='stopped', path=out,
                                          returncode=proc.returncode)

            ffexe = _resolve_ffmpeg_exe()
            if not ffexe:
                raise RuntimeError('未找到 ffmpeg。录屏是 dev-only,需 dev 依赖 '
                                   'imageio-ffmpeg;确认已 uv sync --group dev,'
                                   '或把 ffmpeg 放到 PATH')

            out_dir = _record_dir()
            out_dir.mkdir(parents=True, exist_ok=True)
            if not out_name.lower().endswith('.mp4'):
                out_name = out_name + '.mp4'
            out_path = str((out_dir / out_name).resolve())

            input_arg = 'desktop'
            if capture == 'window':
                input_arg = self._resolve_game_hwnd_input() or 'desktop'

            encoder = self._recorder_encoder
            if encoder is None:
                encoder = 'h264_nvenc' if _probe_h264_nvenc(ffexe) else 'libx264'
                self._recorder_encoder = encoder

            cmd = _build_record_cmd(ffexe, input_arg, encoder, out_path, mode, fps, bitrate, duration)

            try:
                # stderr 接管道只为把 ffmpeg 的失败原因带回给调用方(loglevel
                # error 输出量极小,长录也不会撑爆管道缓冲)。
                proc = subprocess.Popen(cmd, stderr=subprocess.PIPE)
            except Exception as e:
                raise RuntimeError(f'启动 ffmpeg 失败: {e}') from e

            if mode == 'fixed':
                try:
                    proc.wait(timeout=duration + 10)
                    ok = proc.returncode == 0
                except subprocess.TimeoutExpired:
                    proc.kill()
                    with contextlib.suppress(Exception):
                        proc.wait()
                    ok = False
                if not ok:
                    err = _drain_stderr(proc)
                    raise RuntimeError(err or f'ffmpeg 非零退出(returncode={proc.returncode})')
                return RecordScreenResult(action='fixed', path=out_path,
                                          returncode=proc.returncode, encoder=encoder)

            if mode == 'start':
                death_err = _wait_recorder_early_death(proc, _RECORDER_START_GRACE_SECONDS)
                if death_err is not None:
                    raise RuntimeError(f'ffmpeg 启动后立即退出: {death_err}')
                self._recorder_proc = proc
                self._recorder_path = out_path
                return RecordScreenResult(action='started', path=out_path,
                                          pid=proc.pid, encoder=encoder)
            with contextlib.suppress(Exception):
                proc.kill()
            raise RuntimeError(f'未知 mode={mode}(支持 fixed/start/stop)')

    @staticmethod
    def _resolve_screenshot(screenshot: str) -> 'tuple[MatLike | None, str]':
        """把 screenshot(图片路径或 debug 图名)解析为(图像, 解析后完整路径)。

        绝对路径按路径原样读(后缀不限,png/webp 都行)。其余按顺序取第一个读到图的:
        带后缀时先按项目根下的相对路径原样(如测试仓归档图),再当 ``.debug/images``
        下的图名;不带后缀时只当 ``.debug/images`` 图名,依次补 ``.png``、``.webp``。
        全部读不到时返回 ``(None, 首个候选)``,由调用方报错。

        Args:
            screenshot: 图片路径(绝对或项目根相对),或 ``.debug/images`` 下的图名(可带后缀)。

        Returns:
            (image, resolved_path):image 为 RGB ndarray,文件不存在/不可读时为 None。
        """
        if Path(screenshot).is_absolute():
            resolved = screenshot
            return cv2_utils.read_image(resolved), resolved
        if Path(screenshot).suffix:
            # 项目根相对路径用普通拼接;get_path_under_work_dir 会沿路径建目录,读图不能用
            candidates = [
                os.path.join(os_utils.get_work_dir(), screenshot),
                debug_utils.get_debug_image_path(screenshot, suffix=''),
            ]
        else:
            candidates = [
                debug_utils.get_debug_image_path(screenshot, suffix='.png'),
                debug_utils.get_debug_image_path(screenshot, suffix='.webp'),
            ]
        for resolved in candidates:
            image = cv2_utils.read_image(resolved)
            if image is not None:
                return image, resolved
        return None, candidates[0]

    def _capture_live_frame(self) -> 'MatLike':
        """截一张实时画面并打码 UID,给 ``analyze`` 当识别输入。

        实时分支的取帧只有这一处,``analyze`` 自己只截这一张(要停光标的,在截之前停,
        见 :meth:`_park_cursor`)。画面观察器的读数链里有几道「读数不稳时再读一帧」的门,
        它们自己再截图,不经过这里;再截时光标还停在停放点。UID 打码对齐
        ``controller.screenshot()``——``analyze`` 的 OCR / 画面匹配不依赖 UID 区域。

        Returns:
            RGB 画面。

        Raises:
            AnalyzeScreenError: 游戏窗口未就绪 / 截图失败。
        """
        controller = self._ctx.controller
        if controller is None or not controller.is_game_window_ready:
            raise AnalyzeScreenError('游戏窗口未就绪(先 check_game_window / open_game)')
        image = controller.get_screenshot(independent=False)
        if image is None:
            raise AnalyzeScreenError('截图失败')
        return controller.fill_uid_black(image)

    def _park_cursor(self) -> None:
        """把鼠标光标停到停放点,给 ``analyze`` 在实时帧截图之前调。

        停放点 = ``SrOperation.PARK_POINT``(画面左下角显示 UID 的位置;各屏截图管线都会把这块
        涂黑,光标停在这里既看不见、也不压任何识别区)。鼠标停在某处会压住识别区,压住的读数
        写进状态就是带毒的状态。上下文还没接上控制器时没有鼠标可移,跳过;装了模拟后端时
        没有光标可停,也跳过(与货币战争 op 的 ``park_cursor`` 同一道守卫)。
        """
        controller = self._ctx.controller
        if controller is None:
            return
        from sr_od.application.currency_war.sim import cw_sim_ports
        if cw_sim_ports.sim_backend_installed():
            return
        from sr_od.operations.sr_operation import SrOperation
        controller.park_cursor(SrOperation.PARK_POINT, before_wait=0.1, after_wait=0.2)

    def _observer_for(self, screens: list['ScreenMatch']) -> 'ScreenObserver | None':
        """取 ``screens`` 里精准命中的画面登记的画面观察器;没精准命中或没登记 → ``None``。

        首次调用触发观察器扫描(扫描内部已把单模块失败记进 failures,不抛)。
        """
        if not screens or not screens[0].is_precise:
            return None
        return get_observer(self._ctx, screens[0].screen_name)

    def analyze(self, screenshot: str | None = None, save_image: bool = False,
                include_ocr: bool = False, move_mouse: bool = True) -> AnalyzeScreenResult:
        """识别层客观回读:截图 + 画面匹配(精准/模糊)+ area 命中;命中登记了画面观察器的
        画面时,另调观察器一次——它把这一帧的观察写进对局状态容器,并交回给调用方的结构化读数。

        screenshot 省略 → 截当前游戏画面(需游戏窗口就绪);精准命中回写
        ``ctx.screen_loader.update_current_screen_name``,为下次 BFS 提供起点。
        screenshot 传入 → 解析指定截图,**无需游戏窗口就绪**:绝对路径按路径读(后缀
        不限,png/webp 都行),相对路径按项目根解析,纯名字到 ``.debug/images`` 下按
        ``.png``、``.webp`` 找;读不到抛 ``AnalyzeScreenError``(带解析后路径)。
        **不回写**识别状态(离线 / 可能是旧图,不污染实时识别)。
        传图路径下整段识别链按**离线帧**跑(``sr_od.context.frame_source.offline_frame``):
        不写留证图(认不出的格子也不复核、不留证)、不往运行中对局的状态容器和账本写、不回抓实时窗口——
        返回的 ``extras`` 是图里自己的值,不是当前画面的值;画面观察器照样调(读数从同一个
        底层函数来),它对历史图不写,回执里写明。

        **鼠标**。``move_mouse`` 缺省真:实时帧在截图之前先把鼠标光标停到停放点(画面左下角
        显示 UID 的位置,bot 的动作做完以后停的同一点),再截图,``analyze`` 自己只有这一张(观察器
        读数链里「读数不稳时再读一帧」的门会自己再截,那时光标还停在停放点)。鼠标停在
        某处会压住识别区,压住的读数写进状态就是带毒的状态。传假 = 不动鼠标、就地截图,
        读鼠标悬停才出现的浮层内容时用。不做成「先截一张判画面、再决定挪不挪」:那样要多
        截一张、多认一次画面。历史图不受这个参数影响。

        **调画面观察器**:画面精准命中且该画面登记了观察器 → 调它一次(实时帧、历史图都调),
        从它交回的回执里取 ``state_sync`` 和 ``extras``,``extras_doc`` 取观察器上的声明。
        这一段不在只读识别标记里——观察器写状态,正是它不能放进识别器的原因。该不该写由
        观察器自己判(没有对局上下文不写、历史图不写),
        本方法不读 ``ctx.cw_match``、不查运行槽(bot 运行期间 agent 不读屏;手动局里经 MCP
        调工具是一件一件执行的——同一时间只有一个写者,靠用法保证,不加锁)。

        返回给调用方的 ``screens`` / ``extras`` / ``extras_doc`` / ``pc_alt`` / ``screenshot_path``
        / ``ocr_texts`` 都是这一张图上的(``extras`` 里有几项过了「再读一帧」的门,采信的可能是
        再读那一帧的值):``save_image`` 的落盘与 ``include_ocr`` 的散落文字都排在认画面之后。

        观察器抛出的任何异常(含不是 ``Exception`` 的那些,例如框架的停机中断信号)都包成
        ``AnalyzeScreenError``,不吞、不裸透传——观察器写状态,吞了会让调用方拿着没写进去
        (或只写了一半)的状态去动作;裸透传会穿过适配层的通用异常兜底,把连接搞断。
        识别器的异常则吞成 ``extras=None``:识别器只读,吞了顶多少一份数据。

        save_image=True(**仅实时模式生效**)→ 把截到的内存图落盘到
        ``.debug/sr_od_mcp/screenshot/``,路径写入 ``screenshot_path`` 返回,
        供调用方视觉判读复用(省掉第二次截图)。离线模式忽略(调用方本就有路径)。

        include_ocr=False(默认)→ ``ocr_texts`` 恒为空列表,散落 OCR 按需开启。

        Args:
            screenshot: 图片路径(绝对或项目根相对,后缀不限),或 ``.debug/images`` 下的
                图名(可带后缀);None 表示实时截当前画面。
            save_image: 实时模式下是否把截图落盘并回传路径(默认 False)。
            include_ocr: 是否返回全量散落 OCR 文本(默认 False)。
            move_mouse: 实时模式下截图前要不要先把鼠标光标停到停放点(默认 True)。
                历史图不受影响。

        Returns:
            识别结果(纯数据):OCR 文本列表(include_ocr=False 时为空)、画面匹配列表、
            screenshot_path(本次新存的截图路径,实时+save_image=True 时有值)、
            extras / extras_doc(精准命中画面的结构化读数与字段说明:有画面观察器的画面取
            观察器交回的,没有的取识别器的,都没有时 None)、
            pc_alt(精准命中画面建档的锁光标标记,模糊候选/无命中恒 False)、
            state_sync(这一次写对局状态的结果;不适用时 None,见 :class:`StateSync`)。

        Raises:
            BackendNotReadyError: backend 未就绪。
            AnalyzeScreenError: 游戏窗口未就绪 / 截图失败 / 截图读取失败 / 识别内部异常 /
                写对局状态时出错(画面观察器抛了异常,或它交回的回执与 ``StateSync``
                的字段对不上)。
        """
        self._ensure_ready()
        should_save: bool = save_image and screenshot is None
        saved_path: str | None = None
        if screenshot is None:
            if move_mouse:
                self._park_cursor()
            image = self._capture_live_frame()
            live = True
        else:
            image, resolved = self._resolve_screenshot(screenshot)
            if image is None:
                raise AnalyzeScreenError(f'读取截图失败: {resolved}')
            live = False
        # 离线帧上下文只在这里套(实时分支是空上下文):范围 = 从画面匹配起到观察器止,
        # 下游的留证汇点 / 状态容器写端都靠 frame_is_live() 判定;取帧与停光标只在实时分支发生,不在块内。
        with contextlib.nullcontext() if live else offline_frame():
            try:
                screens = find_screen_matches(self._ctx, image)

                if should_save:
                    saved_path = _save_screenshot(image)  # 写盘失败抛错,由本 except 兜住
                # crop_first=False:与 find_screen_matches 内的全图 OCR 复用同一份缓存(cache key 含 crop_first,
                # 不复用会触发两次全图 OCR);rect=None 时该值不影响 OCR 结果,只改 cache key。
                # 全图 OCR 总是要跑(find_screen_matches 的文字 area 匹配依赖它),include_ocr 只控制是否回传。
                ocr_texts: list[OcrText] = []
                if include_ocr:
                    ocr_result_list = self._ctx.ocr_service.get_ocr_result_list(image=image, crop_first=False)
                    ocr_texts = [
                        OcrText(text=r.data,
                                pc_rect=[int(r.x), int(r.y), int(r.x) + int(r.w), int(r.y) + int(r.h)])
                        for r in ocr_result_list
                    ]
                if live and screens and screens[0].is_precise:
                    self._ctx.screen_loader.update_current_screen_name(screens[0].screen_name)

                # pc_alt:精准命中画面建档的锁光标标记;模糊候选/无命中恒 False
                # (候选画面未确认,按画面识别纪律不应直接按坐标点击)。
                # screen_info_map 查不到按 False 防御(理论不可达:候选名来自 loader 本身)。
                pc_alt = False
                if screens and screens[0].is_precise:
                    screen_info = self._ctx.screen_loader.screen_info_map.get(screens[0].screen_name)
                    if screen_info is not None:
                        pc_alt = screen_info.pc_alt

                extras: dict | None = None
                extras_doc: dict[str, str] | None = None
                # 画面登记了观察器的,读数由观察器交回(下面那段),不再跑识别器。
                observer: ScreenObserver | None = self._observer_for(screens)
                if observer is None:
                    # 只读识别标记只罩住识别器这一段:识别器只读,读数链上会写状态容器的写端
                    # (后排格数写进 back_layout)看到它就跳过。画面匹配与下面的画面观察器不在
                    # 标记内——观察器写状态,正是它不能放进识别器的原因。
                    with readonly_frame():
                        if screens and screens[0].is_precise:
                            # —— 精准命中 → 按画面查表跑额外识别器(无注册则 None,稳态零额外开销)——
                            #    整个查表+调用都包在 try 里(含 get_recognizer 触发的惰性首扫):任一步异常 → extras=None,绝不中断 analyze。
                            #    extras_doc(字段说明)在 recognize 调用前先取:识别器异常时 extras=None 但说明照常返回,调用方可对照排障。
                            try:
                                recognizer = get_recognizer(self._ctx, screens[0].screen_name)   # 惰性首扫在此触发;扫描内部已 try/except 记 failures 不抛,但兜底防 rglob 等意外
                                if recognizer is not None:
                                    extras_doc = getattr(recognizer, 'extras_doc', None) or None   # 声明为空 dict → None(稀疏返回)
                                    screen_info = self._ctx.screen_loader.get_screen(screens[0].screen_name)   # 精准命中保证该画面已建档故能取到(非 Optional);理论边界异常由本 try 兜成 extras=None
                                    extras = recognizer.recognize(self._ctx, image, screen_info)
                                    if extras is not None:
                                        json.dumps(extras)   # 提前校验 JSON 可序列化,违例走下面 except(extras=None),不让坏值漏到序列化层拖垮响应
                            except Exception as e:  # noqa: BLE001 recognizer 异常(含扫描/读取/返回非 JSON 可序列化值)绝不中断 analyze
                                log.warning(f'recognizer[{screens[0].screen_name}] 异常: {e}')
                                extras = None
            except AnalyzeScreenError:
                raise
            except Exception as e:  # noqa: BLE001 OCR/匹配/存盘异常兜底:转领域异常(存盘已成功的把路径带进消息排障)
                msg = f'{e}(本次截图已存: {saved_path})' if saved_path else str(e)
                raise AnalyzeScreenError(msg) from e

            # 观察器放在上面那段通用异常兜底之外调:它抛出的任何异常都要包成固定文案,被兜底接住会改写文案。
            # 回执转成 StateSync 也放在这段里:交回的字典与 StateSync 字段对不上时观察已做完、状态写没写未知,
            # 同样按「写对局状态时出错」报,不裸抛类型错误。
            state_sync: StateSync | None = None
            if observer is not None:
                try:
                    screen_info = self._ctx.screen_loader.get_screen(screens[0].screen_name)
                    receipt = observer.observe(self._ctx, image, screen_info)
                    if receipt is not None:
                        extras = receipt.pop('extras', None)
                        extras_doc = getattr(observer, 'extras_doc', None) or None   # 声明为空 dict → None(稀疏返回)
                        if extras is not None:
                            try:
                                json.dumps(extras)   # 提前校验 JSON 可序列化:违例只丢这一份读数(状态已经写了,回执照常给)
                            except (TypeError, ValueError) as e:
                                log.warning(f'observer[{screens[0].screen_name}] 交回的 extras 不能转成 JSON,'
                                            f'本次不给: {e}')
                                extras = None
                        state_sync = StateSync(**receipt)
                except BaseException as e:  # noqa: BLE001 含停机中断信号这类不是 Exception 的异常,一律包成领域异常
                    raise AnalyzeScreenError(_observer_failure_text(e)) from e

        return AnalyzeScreenResult(ocr_texts=ocr_texts, screens=screens,
                                   screenshot_path=saved_path,
                                   extras=extras, extras_doc=extras_doc,
                                   pc_alt=pc_alt, state_sync=state_sync)

    def upsert_screen_area(
        self,
        screen_name: str,
        area_name: str,
        pc_rect: list[int],
        text: str = '',
        lcs_percent: float = 0.5,
        template_sub_dir: str = '',
        template_id: str = '',
        template_match_threshold: float = 0.7,
        color_range: list[list[int]] | None = None,
        goto_list: list[str] | None = None,
        id_mark: bool = False,
        gamepad_key: str | None = None,
    ) -> AreaMutationResult:
        """按 area_name 在指定 screen 插入或更新一个 area(写 yml + reload)。操作类。

        area_name 已存在 → 整体更新;不存在 → 追加。写回 screen_info yml 并重载,
        下次 analyze_screen 即生效。无需游戏窗口在线。
        写档互斥:已有写档调用进行中时本调用立即失败(等待重试)。

        Args:
            screen_name: 目标画面名(中文,对齐 get_screen / analyze 返回)。
            area_name: 区域名(同 screen 内唯一,作匹配键)。
            pc_rect: ``[x1, y1, x2, y2]``,1920×1080 内、x2>x1、y2>y1。
            text: 文本区域的 OCR 文本(空则非文本区)。
            lcs_percent: 文本匹配阈值。
            template_sub_dir / template_id: 模板引用;template_id 非空时模板必须存在,否则阻断。
            template_match_threshold: 模板匹配阈值。
            color_range: 文本颜色筛选 ``[[lower], [upper]]`` 或 None。
            goto_list: 交互后可能跳转的画面名列表。
            id_mark: 是否画面唯一标识。
            gamepad_key: 手柄动作名。

        Returns:
            变更结果(画面名 / area 名 / 动作 / 变更后 area 总数)。

        Raises:
            ScreenInfoError: 校验失败(area_name 空 / pc_rect 非法 / 模板不存在 /
                goto_list 目标画面不存在 / 画面名未找到)。
            ScreenWriteBusyError: 已有写档调用进行中(等待重试)。
        """
        with self._screen_write_mutex():
            if not area_name:
                raise ScreenInfoError('area_name 不能为空')
            rect_msg = _validate_pc_rect(pc_rect)
            if rect_msg is not None:
                raise ScreenInfoError(rect_msg)
            if template_id and self._ctx.template_loader.load_template(template_sub_dir, template_id) is None:
                raise ScreenInfoError(f'模板不存在: {template_sub_dir}/{template_id}')
            # goto_list 是画面路由图的边(填错要到运行时 round_by_goto_screen 才 log.error),
            # 建档时就在这里拦下,并列出既有画面名供修正。
            known_screen_names = {s.screen_name for s in self._ctx.screen_loader.screen_info_list}
            bad_goto = [g for g in (goto_list or []) if g not in known_screen_names]
            if bad_goto:
                sample = '、'.join(sorted(known_screen_names)[:10])
                raise ScreenInfoError(f'goto_list 目标画面不存在: {bad_goto}(画面名须与 screen_info 的 screen_name 完全一致;示例: {sample} …可用 list_screen_names 工具查全量)')
            area = ScreenArea(
                area_name=area_name,
                pc_rect=Rect(int(pc_rect[0]), int(pc_rect[1]), int(pc_rect[2]), int(pc_rect[3])),
                text=text, lcs_percent=lcs_percent,
                template_id=template_id, template_sub_dir=template_sub_dir,
                template_match_threshold=template_match_threshold,
                color_range=color_range, goto_list=goto_list or [],
                id_mark=id_mark, gamepad_key=gamepad_key,
            )
            try:
                screen_info = self._ctx.screen_loader.get_screen(screen_name)  # 未找到 raise
            except Exception as e:
                raise _screen_not_found_error(self._ctx.screen_loader, screen_name, e) from e
            action = screen_info.upsert_area(area)
            self._ctx.screen_loader.save_screen(screen_info)
            return AreaMutationResult(screen_name=screen_name, area_name=area_name,
                                      action=action, area_count=len(screen_info.area_list))

    def delete_screen_area(self, screen_name: str, area_name: str) -> AreaMutationResult:
        """按 area_name 删除指定 screen 的一个 area(写 yml + reload)。操作类。

        写档互斥:已有写档调用进行中时本调用立即失败(等待重试)。

        Args:
            screen_name: 目标画面名。
            area_name: 要删除的区域名;不存在则报错。

        Returns:
            变更结果(动作恒为 deleted)。

        Raises:
            ScreenInfoError: area_name 为空 / area 未找到 / 画面名未找到。
            ScreenWriteBusyError: 已有写档调用进行中(等待重试)。
        """
        with self._screen_write_mutex():
            if not area_name:
                raise ScreenInfoError('area_name 不能为空')
            try:
                screen_info = self._ctx.screen_loader.get_screen(screen_name)  # 未找到 raise
            except Exception as e:
                raise _screen_not_found_error(self._ctx.screen_loader, screen_name, e) from e
            if not screen_info.remove_area_by_name(area_name):
                raise ScreenInfoError(f'未找到 area: {area_name}')
            self._ctx.screen_loader.save_screen(screen_info)
            return AreaMutationResult(screen_name=screen_name, area_name=area_name,
                                      action='deleted', area_count=len(screen_info.area_list))

    def delete_screen(self, screen_name: str) -> ScreenDeleteResult:
        """删除整个画面档(含全部 area;删单独 yml + 重写合并缓存 + reload)。操作类,不可逆。

        被其他画面的跳转边(goto_list)指向时拒绝删除:画面删掉后那些边指向不存在的画面,
        路由初始化(ScreenLoader.init_screen_route)只 log.error 不报错,故在此拦下并列出引用方。
        只删画面档本身;assets/template/<类别>/<模板>/ 下的模板图片与代码里的画面名引用
        不随之删(MCP 也没有删模板的工具),由调用方自行清理。
        无需游戏在线。
        写档互斥:已有写档调用进行中时本调用立即失败(等待重试)。

        Args:
            screen_name: 要删除的画面名(中文,建档匹配键)。

        Returns:
            删除结果(画面 ID / 画面名 / 随画面一并删除的 area 数)。

        Raises:
            ScreenInfoError: screen_name 为空 / 画面名未找到 / 画面仍被其他画面的跳转边指向。
            ScreenWriteBusyError: 已有写档调用进行中(等待重试)。
        """
        with self._screen_write_mutex():
            if not screen_name:
                raise ScreenInfoError('screen_name 不能为空')
            loader = self._ctx.screen_loader
            try:
                screen_info = loader.get_screen(screen_name)  # 未找到 raise
            except Exception as e:
                raise _screen_not_found_error(loader, screen_name, e) from e
            # 画面名.区域名 形式列出引用方,方便逐个去改 goto_list
            referrers = sorted(
                f'{other.screen_name}.{area.area_name}'
                for other in loader.screen_info_list if other.screen_name != screen_name
                for area in other.area_list if screen_name in (area.goto_list or []))
            if referrers:
                raise ScreenInfoError(
                    f'画面仍被跳转边引用,未删除: {referrers}'
                    f'(先用 upsert_screen_area 改掉这些 area 的 goto_list,再删除画面)')
            screen_id = screen_info.screen_id
            removed_area_count = len(screen_info.area_list)
            loader.delete_screen(screen_id)
            return ScreenDeleteResult(screen_id=screen_id, screen_name=screen_name,
                                      removed_area_count=removed_area_count)

    def create_screen(self, screen_id: str, screen_name: str, app_id: str = '', pc_alt: bool = False) -> ScreenCreateResult:
        """创建一个新画面(空 area_list;写 yml + reload)。操作类。

        screen_id 不与既有冲突、screen_name 唯一。创建后用 ``upsert_screen_area`` 加 area。
        无需游戏在线。
        写档互斥:已有写档调用进行中时本调用立即失败(等待重试)。

        Args:
            screen_id: 画面 ID(英文 snake_case,作 yml 文件名;如 currency_war_lobby)。
            screen_name: 画面名(中文,作 get_screen / analyze 的 key;如 货币战争-大厅)。
            app_id: 所属应用 ID(空 = 全局 screen)。
            pc_alt: PC 端点击是否需 Alt。

        Returns:
            新建画面结果(screen_id / screen_name)。

        Raises:
            ScreenInfoError: screen_id / screen_name 为空或已存在。
            ScreenWriteBusyError: 已有写档调用进行中(等待重试)。
        """
        with self._screen_write_mutex():
            if not screen_id or not screen_name:
                raise ScreenInfoError('screen_id / screen_name 不能为空')
            loader = self._ctx.screen_loader
            if screen_id in loader._id_2_screen:
                raise ScreenInfoError(f'screen_id 已存在: {screen_id}')
            if screen_name in loader.screen_info_map:
                raise ScreenInfoError(f'screen_name 已存在: {screen_name}')
            screen_info = ScreenInfo({
                'screen_id': screen_id, 'screen_name': screen_name,
                'app_id': app_id, 'pc_alt': pc_alt, 'area_list': [],
            })
            loader.save_screen(screen_info)
            return ScreenCreateResult(screen_id=screen_id, screen_name=screen_name)

    def list_screen_names(self) -> list[str]:
        """列出全部画面名(排序后,只读,无副作用)。

        供 goto_list 填写与 goto_screen 目标选择时查全量;screen_name 是
        screen_info 的匹配键(中文),须完全一致。只读内存里已加载的画面名单,
        不读文件。
        """
        return sorted(s.screen_name for s in self._ctx.screen_loader.screen_info_list)

    def get_screen_detail(self, screen_name: str) -> dict:
        """读取单个画面档全集(只读):全部 area 含 goto_list,加路由图可达邻居。

        analyze_screen 只回当前帧命中;本方法回建档全集 —— agent 建档/核对
        screen_info 与查「从这里能 goto 到哪」用。

        Args:
            screen_name: 目标画面名(与 screen_info 的 screen_name 完全一致)。

        Returns:
            ``{screen_name, screen_id, pc_alt, area_count, areas[], goto_neighbors[]}``
            (纯数据,无成败字段);areas 元素含 area_name/id_mark/pc_rect/text/
            lcs_percent/template_id/template_sub_dir/template_match_threshold/goto_list。

        Raises:
            ScreenInfoError: 画面名未找到(文案含可用画面名提示)。
        """
        try:
            screen_info = self._ctx.screen_loader.get_screen(screen_name)  # 未找到 raise
        except Exception as e:
            raise _screen_not_found_error(self._ctx.screen_loader, screen_name, e) from e
        areas = [
            {
                'area_name': a.area_name,
                'id_mark': a.id_mark,
                'pc_rect': [a.rect.x1, a.rect.y1, a.rect.x2, a.rect.y2],
                'text': a.text,
                'lcs_percent': a.lcs_percent,
                'template_id': a.template_id,
                'template_sub_dir': a.template_sub_dir,
                'template_match_threshold': a.template_match_threshold,
                'goto_list': list(a.goto_list),
            }
            for a in screen_info.area_list
        ]
        route_map = self._ctx.screen_loader.screen_route_map.get(screen_name, {})
        neighbors = sorted(
            to for to, route in route_map.items()
            if to != screen_name and route is not None and route.can_go
        )
        return {
            'screen_name': screen_name,
            'screen_id': screen_info.screen_id, 'pc_alt': screen_info.pc_alt,
            'area_count': len(areas), 'areas': areas,
            'goto_neighbors': neighbors,
        }

    def _find_area_click_point(self, screen: 'MatLike', screen_info: ScreenInfo,
                               area: ScreenArea) -> Point | None:
        """在截图内定位 area 的可点击点;找不到返 None。

        与 screen_utils.find_and_click_area 同匹配逻辑,差异:pc_alt 取
        ``area.pc_alt or screen_info.pc_alt`` —— 锁光标画面(如大世界)的
        area 通常不单设 pc_alt,只按 area 判会落空。
        纯定位区(无 text 无 template)直接回 area.center。
        """
        if area.is_text_area:
            ocr_result_list = self._ctx.ocr_service.get_ocr_result_list(
                image=screen, rect=area.rect, color_range=area.color_range)
            for ocr_result in ocr_result_list:
                if str_utils.find_by_lcs(gt(area.text, 'game'), ocr_result.data,
                                         percent=area.lcs_percent):
                    return ocr_result.center
            return None
        if area.is_template_area:
            mrl = self._ctx.tm.crop_and_match_template(
                screen, area.rect, area.template_sub_dir, area.template_id,
                threshold=area.template_match_threshold)
            if mrl.max is None:
                return None
            return mrl.max.center + area.rect.left_top
        return area.center

    def _shot_and_match_screen(self) -> 'tuple[MatLike | None, str | None]':
        """截一帧并认画面:截图失败返 ``(None, None)``;否则返 (这一帧, 认出的画面名),认不出画面名 = None。"""
        # 对齐 analyze:controller.get_screenshot 返 ndarray;
        # controller.screenshot() 返 (image, 时间) 元组,不能直接喂识别。
        image = self._ctx.controller.get_screenshot(independent=False)
        if image is None:
            return None, None
        return image, screen_utils.get_match_screen_name(self._ctx, image, crop_first=False)

    def goto_screen(self, target_screen_name: str, max_steps: int = 10) -> GotoScreenResult:
        """沿建档 goto_list 路由导航到目标画面。操作类(会实际点击游戏)。

        复用 op 层 round_by_goto_screen 的同一套路由图(screen_loaderFloyd
        预计算),供 MCP agent 手工导航用,不再逐步 click_game 造轮子。
        识别结果先过布局消歧表(``_LAYOUT_REFINEMENT``):双命中的布局变体
        画面按 id_mark 在场解析,点击落点不依赖画面档加载顺序。
        边界:路由取决于画面档 goto_list 的完整度 —— 「无路径」中断 = 两画面间
        的跳转边未建档,补 area 的 goto_list 而非硬试坐标。每步点击后等
        1.5s 转场再识别(同 op 层 success_wait 口径);每一步认不出画面时隔
        ``GOTO_SCREEN_UNKNOWN_RETRY_WAIT`` 秒重采一次,最多重采
        ``GOTO_SCREEN_UNKNOWN_RETRIES`` 次,仍认不出才中断。

        Args:
            target_screen_name: 目标画面名(与 screen_info 的 screen_name 一致)。
            max_steps: 最多点击次数(防路由环/坏边打转)。

        Returns:
            导航结果:arrived=True 到达;False 为正常中断结果(current_screen/steps
            带现场,reason 带原因)——导航中断不占异常通道。

        Raises:
            BackendNotReadyError: 游戏窗口未就绪。
            ScreenInfoError: 目标画面名不存在(文案含查全量提示)。
        """
        self._ensure_ready()
        if self._ctx.controller is None or not self._ctx.controller.is_game_window_ready:
            raise BackendNotReadyError('游戏窗口未就绪')
        known = {s.screen_name for s in self._ctx.screen_loader.screen_info_list}
        if target_screen_name not in known:
            raise ScreenInfoError(f'目标画面不存在: {target_screen_name}(用 list_screen_names 查全量)')
        steps: list[str] = []
        current: str | None = None

        def interrupted(reason: str) -> GotoScreenResult:
            """导航中断的统一出口(带现场,业务多态而非异常)。"""
            return GotoScreenResult(arrived=False, current_screen=current,
                                    steps=steps, reason=reason)

        try:
            for _ in range(max(1, max_steps)):
                image, current = self._shot_and_match_screen()
                for _retry in range(GOTO_SCREEN_UNKNOWN_RETRIES):
                    if image is None or current is not None:
                        break
                    time.sleep(GOTO_SCREEN_UNKNOWN_RETRY_WAIT)
                    image, current = self._shot_and_match_screen()
                if image is None:
                    return interrupted('截图失败')
                if current is None:
                    return interrupted('当前画面无法识别(过渡帧或未建档),稍后重试或先 analyze_screen 判现状')
                # 双命中的布局变体画面(如虚构叙事选关通关后)按加载顺序消歧落点不确定,
                # 点击前按消歧表用 id_mark 探测解析成实际布局画面
                current = _refine_layout_variant(self._ctx, image, current)
                self._ctx.screen_loader.update_current_screen_name(current)
                if current == target_screen_name:
                    return GotoScreenResult(arrived=True, current_screen=current, steps=steps, reason=None)
                route = self._ctx.screen_loader.get_screen_route(current, target_screen_name)
                if route is None or not route.can_go or not route.node_list:
                    return interrupted(f'路由图中无 {current} -> {target_screen_name} 的路径(画面档 goto_list 未建档)')
                node = route.node_list[0]
                screen_info = self._ctx.screen_loader.get_screen(current)
                area = self._ctx.screen_loader.get_area(current, node.from_area)
                to_click = self._find_area_click_point(image, screen_info, area)
                if to_click is None:
                    return interrupted(f'画面 {current} 与建档不符:area {node.from_area} 未命中(画面可能已流转,重试或 analyze_screen 核对)')
                if not self._ctx.controller.click(to_click, pc_alt=area.pc_alt or screen_info.pc_alt):
                    return interrupted(f'点击 {current}/{node.from_area} 失败')
                steps.append(f'{current} --{node.from_area}--> {node.to_screen}')
                self._ctx.screen_loader.update_current_screen_name(node.to_screen)
                time.sleep(1.5)  # 等转场动画,下一轮截图再识别(同 op 层 success_wait 口径)
            return interrupted(f'超过 max_steps={max_steps} 步未到达 {target_screen_name}(路由可能成环)')
        except StopRunInterrupted:
            # goto_screen 不做 stop_guard_exemption(与手动单次输入族不同):本方法连点可达 max_steps 次,
            # 停机后「零游戏输入」不变式优先,守卫拦截是本方法真实可达的主路径;
            # 拦截转中断结果(带现场)而非异常,agent 仍可拿 current_screen/steps 排障。
            return interrupted('运行已被停机中断(守卫拦截本次导航点击)')

    def close_game(self) -> str:
        """关闭游戏(发关闭窗口信号,秒级,不走运行槽)。

        controller.close_game() 内部 try/except 吞异常(log)、不返成功标志,
        故无法区分关成功/失败 —— 返「已发送关闭信号」,用 check_game_window 验证。

        Returns:
            '已发送关闭游戏信号,可用 check_game_window 验证'。

        Raises:
            BackendNotReadyError: SrContext 未就绪或游戏窗口未就绪时抛。
        """
        self._ensure_ready()
        controller = self._ctx.controller
        if controller is None or not controller.is_game_window_ready:
            raise BackendNotReadyError('游戏窗口未就绪')
        controller.close_game()
        return '已发送关闭游戏信号,可用 check_game_window 验证'

    def click_game(self, x: int | float, y: int | float, press_time: float = 0.1, pc_alt: bool = False) -> bool:
        """点击游戏窗口内指定坐标(1080p 游戏空间,同源 screen_info pc_rect)。操作类。

        坐标经控制器自动缩放到真实屏幕。坐标不在游戏窗口内时控制器返 False(不点击)。

        Args:
            x, y: 默认分辨率(1920×1080)下的游戏窗口坐标。
            press_time: >0 时长按若干秒。
            pc_alt: 点击前是否先按住 Alt 解锁光标。大世界等 ``pc_alt=true`` 画面必需
                (星穹铁道会锁光标,不按 Alt 点击落空);其余画面保持 False。

        Returns:
            True=点击已发出;False=坐标不在游戏窗口内,未点击(正常结果,非错误)。

        Raises:
            BackendNotReadyError: SrContext 未就绪或游戏窗口未就绪时抛。
        """
        self._ensure_ready()
        controller = self._ctx.controller
        if controller is None or not controller.is_game_window_ready:
            raise BackendNotReadyError('游戏窗口未就绪')
        # 手动入口 = 停机后的显式外部接管:本地豁免不清全局停机一次性标志位,豁免按线程隔离,
        # unwind 中的 run 线程输入仍被守卫拦截。
        with stop_guard_exemption():
            controller.active_window()
            return controller.click(Point(int(x), int(y)), press_time=press_time, pc_alt=pc_alt)

    def key_tap(self, key: str, press_time: float = 0.0) -> str:
        """键盘按键:``press_time=0`` 短按(tap),``press_time>0`` 长按(press→保持→release)。操作类。

        覆盖框架 ``btn_controller`` 能发的键:移动 ``w``/``a``/``s``/``d``、交互 ``f``、
        ``esc``、``space`` 等。键名沿用框架约定。需游戏窗口就绪。

        Args:
            key: 按键名(如 ``'w'``/``'f'``/``'esc'``/``'space'``)。
            press_time: >0 时长按若干秒(如移动长按 1-2s);=0 短按。

        Returns:
            确认文案(「已按下 <key>」/长按附时长)。

        Raises:
            BackendNotReadyError: SrContext / 游戏窗口未就绪时抛。
        """
        self._ensure_ready()
        controller = self._ctx.controller
        if controller is None or not controller.is_game_window_ready:
            raise BackendNotReadyError('游戏窗口未就绪')
        with stop_guard_exemption():  # 手动接管本地豁免,不清全局停机一次性标志位
            controller.active_window()
            if press_time > 0:
                # 走公开入口 btn_press(带停机守卫与后台模式处理),不直按 btn_controller
                controller.btn_press(key, press_time=press_time)
            else:
                controller.btn_tap(key)
        if press_time > 0:
            return f'已长按 {key}(press_time={press_time}s)'
        return f'已按下 {key}'

    def drag(self, x1: int | float, y1: int | float, x2: int | float, y2: int | float, duration: float = 1.0) -> str:
        """鼠标按住拖拽:从 (x1,y1) 拖到 (x2,y2),持续 duration 秒。操作类。

        1080p 游戏空间坐标(同 screen_info ``pc_rect``)。覆盖刮刮卡刮开、八卦收集
        来回拖、咖啡拖动等。需游戏窗口就绪。

        Args:
            x1, y1: 起点坐标(1920×1080)。
            x2, y2: 终点坐标。
            duration: 拖拽持续秒数(默认 1.0)。

        Returns:
            确认文案(「已拖拽 (x1,y1)→(x2,y2)」)。

        Raises:
            BackendNotReadyError: SrContext / 游戏窗口未就绪时抛。
        """
        self._ensure_ready()
        controller = self._ctx.controller
        if controller is None or not controller.is_game_window_ready:
            raise BackendNotReadyError('游戏窗口未就绪')
        with stop_guard_exemption():  # 手动接管本地豁免,不清全局停机一次性标志位
            controller.active_window()
            controller.drag_to(Point(int(x2), int(y2)), start=Point(int(x1), int(y1)), duration=duration)
        return f'已拖拽 ({int(x1)},{int(y1)})→({int(x2)},{int(y2)})'

    def input_text(self, text: str, use_clipboard: bool | None = None) -> InputTextResult:
        """向当前焦点输入框输入文本(账号/密码等)。操作类。

        use_clipboard=None → 跟随 ``game_config.type_input_way``(同 ``EnterGame``);
        True/False → 强制剪贴板/逐键。输入前激活游戏窗口(键盘注入 / Ctrl+V 均需前台焦点)。

        Args:
            text: 要输入的文本。
            use_clipboard: True=剪贴板(copy_and_paste,支持中文/特殊字符);
                False=逐键(controller.input_str);None=跟随全局配置。

        Returns:
            实际输入方式与脱敏文本。

        Raises:
            BackendNotReadyError: SrContext 未就绪或游戏窗口未就绪时抛。
        """
        self._ensure_ready()
        controller = self._ctx.controller
        if controller is None or not controller.is_game_window_ready:
            raise BackendNotReadyError('游戏窗口未就绪')
        with stop_guard_exemption():  # 手动接管本地豁免,不清全局停机一次性标志位
            use_cb = self._resolve_use_clipboard(use_clipboard)
            controller.active_window()
            if use_cb:
                PcClipboard.copy_and_paste(text)
                method = 'clipboard'
            else:
                controller.input_str(text)
                method = 'keyboard'
        return InputTextResult(method=method, masked_text=mask_text(text))

    def _resolve_use_clipboard(self, use_clipboard: bool | None) -> bool:
        """解析输入方式:非 None 原样返回;None 读 game_config.type_input_way(== CLIPBOARD 则 True)。"""
        if use_clipboard is not None:
            return use_clipboard
        return self._ctx.game_config.type_input_way == TypeInputWay.CLIPBOARD.value.value

    def start_run(
        self,
        source: str,
        op_factory: 'Callable[[SrContext], Operation]',
        display_name: str | None = None,
    ) -> tuple[bool, Future | None]:
        """触发运行(op 原语入口,供 open_game 等经适配器调用)。

        单跑道委托 ``run_slot._start``(op 路径):已有运行在进行时返回 ``ok=False``，
        适配器据此返回并发拒绝；其余由 RunSlot 在后台线程内执行 operation。
        单跑道互斥由 ``run_slot._start`` 锁内 check-then-submit 原子保证。
        提交前先对齐当前激活实例(账号相关入口的调用前对齐,见 ``align_active_instance``)。

        Args:
            source: 触发方标识，如 ``"mcp"``/``"http"``。
            op_factory: operation 构造器，由适配器提供。
            display_name: op 路径定位标识(如 op_id);None 时 _run 内 fallback 类名。

        Returns:
            ``(ok, future)``：``ok=False`` 表示已有运行在进行(``future=None``)；
            ``ok=True`` 表示已启动，``future`` 可供阻塞 await 取结果。
        """
        self.align_active_instance()
        return self.run_slot._start(source, op_factory=op_factory, display_name=display_name)

    def run_one_dragon(self, source: str) -> tuple[bool, Future | None]:
        """按当前一条龙配置启动完整一条龙运行(app 路径,经 ``_start_app``)。"""
        self._ensure_ready()
        self.align_active_instance()
        return self._start_app(source, application_const.ONE_DRAGON_APP_ID, application_const.DEFAULT_GROUP_ID)

    def run_standalone_app(self, source: str, app_id: str | None = None) -> tuple[bool, Future | None]:
        """启动独立应用；app_id 为空时使用当前激活实例里选中的独立应用(app 路径,经 ``_start_app``)。

        受理之前先对齐:不传 app_id 时要读「选中的独立应用」,读之前必须已经切到当前激活实例
        (运行前的刷新钩子要到运行被受理之后才执行,只靠它会读到旧账号的选中项)。
        """
        self._ensure_ready()
        self.align_active_instance()
        target_app_id = app_id or self._ctx.standalone_app_config.active_app_id
        if not target_app_id:
            raise BackendNotReadyError('未选择独立应用')
        return self._start_app(source, target_app_id, application_const.DEFAULT_GROUP_ID)

    def _start_app(self, source: str, app_id: str, group_id: str) -> tuple[bool, Future | None]:
        """app 路径统一入口:委托 ``run_slot._start`` 的 app 分派。

        ``refresh_config`` 作为钩子注入槽线程:仅在 ``_start`` 赢锁后、``run_application``
        前执行(拒绝路径不进 ``_run``,不刷新),修原 ``run_one_dragon``/``run_standalone_app``
        的刷新竞态;``instance_idx`` 由 ``_run`` 在刷新后重读(可能切实例)。

        Args:
            source: 触发方标识。
            app_id: 应用 id(同时作唯一标识 op_id)。
            group_id: 应用组 id。

        Returns:
            ``(ok, future)``:``ok=False`` 表示单跑道已有运行在跑。
        """
        return self.run_slot._start(
            source, app_id=app_id, group_id=group_id,
            instance_idx=self._ctx.current_instance_idx,
            refresh_config=self._refresh_runtime_config,
        )

    def list_applications(self) -> ApplicationListResult:
        """列出当前激活实例的可运行应用和独立应用选择状态(只读)。

        入口先对齐账号实例(实例变了会重载账号级配置);不做运行前的全量配置刷新。
        """
        self._ensure_ready()
        self.align_active_instance()
        active_standalone_app_id = self._ctx.standalone_app_config.active_app_id
        standalone_app_ids = set(self._ctx.standalone_app_config.app_list)
        group_config = self._ctx.app_group_manager.get_one_dragon_group_config(self._ctx.current_instance_idx)
        enabled_map = {item.app_id: item.enabled for item in group_config.app_list}

        # 展示顺序与运行语义一致：先固定一条龙入口，再追加默认组注册的独立应用。
        app_ids: list[str] = []
        if self._ctx.run_context.is_app_registered(application_const.ONE_DRAGON_APP_ID):
            app_ids.append(application_const.ONE_DRAGON_APP_ID)
        for app_id in self._ctx.run_context.default_group_apps:
            if app_id not in app_ids:
                app_ids.append(app_id)

        applications: list[ApplicationInfo] = []
        for app_id in app_ids:
            try:
                app_name = self._ctx.run_context.get_application_name(app_id)
            except Exception:  # noqa: BLE001 应用列表用于展示，跳过异常名称
                app_name = app_id
            applications.append(ApplicationInfo(
                app_id=app_id,
                app_name=app_name,
                enabled_in_one_dragon=enabled_map.get(app_id, False),
                in_standalone_list=app_id in standalone_app_ids,
                is_active_standalone=app_id == active_standalone_app_id,
            ))
        return ApplicationListResult(
            current_instance_idx=self._ctx.current_instance_idx,
            active_standalone_app_id=active_standalone_app_id,
            applications=applications,
        )

    def list_instances(self) -> InstanceListResult:
        """列出全部账号实例与服务进程当前作用的下标。

        入口先对齐(有运行时跳过):有运行时读到的是进程内的实例列表,
        ``current_instance_idx`` 是进程内当前值,可能与配置文件里标了启用的那个不同。
        """
        self.align_active_instance()
        instances = [
            InstanceInfo(idx=instance.idx, name=instance.name, active=instance.active)
            for instance in self._ctx.one_dragon_config.instance_list
        ]
        return InstanceListResult(
            current_instance_idx=self._ctx.current_instance_idx,
            instances=instances,
        )

    def switch_instance(self, instance_idx: int) -> InstanceInfo:
        """切换当前激活的账号实例到 ``instance_idx``。

        三步在运行槽的锁内执行:先对齐(以配置文件为准确定「当前是哪个实例」);
        目标实例的启用标记为假时调框架的 ``ctx.switch_instance`` 写回启用标记并同步
        进程内;读出目标实例的信息。有运行时拒绝切换。

        Args:
            instance_idx: 目标账号实例下标(下标 N 对应配置目录 ``config/0N``,即
                ``OneDragonInstance.idx``;取值来自 ``list_instances`` 的返回)。

        Returns:
            切换后的目标实例信息。

        Raises:
            ValueError: 下标对应的账号实例不存在。
            InstanceSwitchError: 已有运行在进行中。
        """
        result: list[InstanceInfo] = []

        def _switch() -> None:
            self._align_active_instance_in_memory()
            instance_list = self._ctx.one_dragon_config.instance_list
            target = next((i for i in instance_list if i.idx == instance_idx), None)
            if target is None:
                available = sorted(i.idx for i in instance_list)
                raise ValueError(f'不存在下标为 {instance_idx} 的账号实例(可用: {available})')
            # 判据取「目标是否已启用」而非「是否等于进程内当前下标」:配置文件里没有启用实例时,
            # 目标可以等于当前下标却没有启用标记,这时仍要调框架函数把启用标记写进去。
            if not target.active:
                # 框架函数会重建实例列表里的对象,切换后必须重新读目标实例的信息。
                self._ctx.switch_instance(instance_idx)
            result.append(self._instance_info(instance_idx))

        if not self.run_slot.run_if_idle(_switch):
            # query_status 要拿运行槽的锁,必须在 run_if_idle 之外调用(锁不可重入)。
            raise self._instance_switch_refused_error()
        return result[0]

    def _instance_info(self, instance_idx: int) -> InstanceInfo:
        """按账号实例下标从全局配置对象里读出一条实例信息。"""
        instance = next(i for i in self._ctx.one_dragon_config.instance_list if i.idx == instance_idx)
        return InstanceInfo(idx=instance.idx, name=instance.name, active=instance.active)

    def _instance_switch_refused_error(self) -> InstanceSwitchError:
        """切账号被拒(运行槽已有运行)时的异常,文案带运行来源与下一步提示。"""
        st = self.query_status()
        return InstanceSwitchError(
            f'已有运行在进行中，账号实例保持不变(当前/最近运行来源: {st.source})；'
            f'先 get_run_status 查状态，必要时 stop_run 后再切换')

    def query_status(self) -> RunStatusResult:
        """查询当前或最近一次运行状态(单槽,直接委托)。"""
        return self.run_slot._query_status()

    def run_refusal_response(self, hint: str) -> dict:
        """start 类入口被拒(``_start`` 返回 ok=False)时的统一拒绝响应(HTTP 用)。

        error 优先取 ``run_slot.last_refusal_reason``:跨进程窗口占用与本进程
        已有 run 必须可区分(2026-08-24 双进程交替操作事故的排查教训——笼统的
        「已有运行在进行中」会把 agent 的处置引向错误进程)。

        Args:
            hint: 各入口按自身协议给出的下一步提示(如 MCP 查 get_run_status)。

        Returns:
            ``{started: False, error, source, hint}``;source 为当前/最近运行触发方。
        """
        st = self.query_status()
        # isinstance 防御:测试替身的 run_slot 常是 MagicMock,非 str 原因回落历史文案。
        reason = self.run_slot.last_refusal_reason
        error = reason if isinstance(reason, str) and reason else '已有运行在进行中'
        return {
            'started': False,
            'error': error,
            'source': st.source,
            'hint': hint,
        }

    def run_refusal_error(self, hint: str) -> RunStartRefusedError:
        """start 类入口被拒时的统一拒绝异常(MCP 用,与 HTTP 的 dict 响应同文案)。

        Args:
            hint: 下一步提示(如「先 get_run_status 查状态,或 stop_run 停止」)。

        Returns:
            装配好文案的异常(调用方 raise)。
        """
        st = self.query_status()
        reason = self.run_slot.last_refusal_reason
        error = reason if isinstance(reason, str) and reason else '已有运行在进行中'
        return RunStartRefusedError(f'{error}(当前/最近运行来源: {st.source};{hint})')

    def stop(self) -> RunStopResult:
        """停止当前运行(单槽)。无运行时 stopped=False(幂等正常结果,目标态已成立)。"""
        stopped, source = self.run_slot._stop()
        return RunStopResult(stopped=stopped, source=source if stopped else None)

    def lookup_character(self, query: str = '', rarity: int | None = None, path_cn: str | None = None,
                         element_cn: str | None = None, list_all: bool = False,
                         with_ascension: bool = False) -> dict:
        """角色基础信息查询（MCP 工具 ``character_lookup`` 的收敛层入口）。

        返回的信封与字段的完整用法见 ``sr_od.backend.mcp.character_tools`` 里
        ``character_lookup`` 的说明，入参的名字、顺序、默认值与它逐一相同。
        """
        return data_lookup.lookup_character(self._ctx.character_service, self._ctx.material_service,
                                            query, rarity, path_cn, element_cn, list_all, with_ascension)

    def lookup_light_cone(self, query: str = '', rarity: int | None = None, path_id: str | None = None,
                          list_all: bool = False, with_ascension: bool = False) -> dict:
        """光锥定义查询（MCP 工具 ``cone_lookup`` 的收敛层入口）。

        返回的信封与字段的完整用法见 ``sr_od.backend.mcp.light_cone_tools`` 里
        ``cone_lookup`` 的说明，入参的名字、顺序、默认值与它逐一相同。
        """
        return data_lookup.lookup_light_cone(self._ctx.light_cone_service, self._ctx.material_service,
                                             query, rarity, path_id, list_all, with_ascension)

    def char_base_skills(self, cw_name: str) -> 'tuple[CharBaseSkill, ...]':
        """货币战争角色在常规玩法里的技能原文（MCP 工具 ``cw_char_lookup`` 的 ``base_skills``
        字段经它取数）。取不到（官方接口不通、官方词条还没做完、名单登记错、没传取数客户端）
        时返回空元组并打服务日志告警，不报错；字段为空的几种来路见 ``cw_char_lookup`` 工具说明的 Returns 段（``cw_lookup_tools``）。
        """
        return data_lookup.char_base_skills(self._ctx.character_service, cw_name)

    async def start(self) -> None:
        """启动服务：在线程池中初始化 ``SrContext``，不阻塞事件循环。

        ``SrContext.init()`` 是同步且可能较重的初始化流程（含 OCR/onnx 模型加载、
        控制器构建等）。通过 ``asyncio.to_thread`` 将其放到默认线程池执行，
        保证事件循环可继续调度其它协程。

        注意：
            ``ctx.init_async()`` 返回 None（fire-and-forget），不可 await；
            要等待初始化真正完成，必须使用 ``asyncio.to_thread(ctx.init)``。
        """
        await asyncio.to_thread(self._ctx.init)

    async def shutdown(self) -> None:
        """关闭服务：在线程池中释放 ``SrContext`` 持有的资源。

        ``SrContext.after_app_shutdown()`` 是同步的清理流程（遥测、战斗上下文、
        框架服务等），同样通过 ``asyncio.to_thread`` 避免阻塞事件循环。
        并关闭 ``RunSlot`` 的单跑道线程池,释放其后台线程。
        """
        self.run_slot.shutdown()
        await asyncio.to_thread(self._ctx.after_app_shutdown)
