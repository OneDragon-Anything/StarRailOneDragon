from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, TypeVar

from one_dragon.base.controller.stop_guard import StopRunInterrupted
from one_dragon.base.operation import window_run_mutex
from one_dragon.base.operation.context_event_bus import ContextEventBus
from one_dragon.base.operation.notify_pool import NotifyPool
from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.utils import thread_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log

if TYPE_CHECKING:
    from one_dragon.base.operation.application.application_config import (
        ApplicationConfig,
    )
    from one_dragon.base.operation.application.application_factory import (
        ApplicationFactory,
    )
    from one_dragon.base.operation.application_base import Application
    from one_dragon.base.operation.application_run_record import AppRunRecord
    from one_dragon.base.operation.one_dragon_context import OneDragonContext


class RunFinishReason(StrEnum):
    """应用结束原因。"""

    COMPLETED = "COMPLETED"  # 正常完成
    STOPPED = "STOPPED"  # 用户、流程或程序停止
    FAILED = "FAILED"  # 执行失败或运行异常
    NOT_STARTED = "NOT_STARTED"  # 初始化失败、超时或未取得运行权


@dataclass(slots=True)
class ApplicationRunResult:
    """应用运行结果。"""

    finish_reason: RunFinishReason
    app_id: str
    instance_idx: int | None
    group_id: str | None
    # 停止来源(开放文本,如 'mcp:stop_run' / 'hook:summon_unknown' / 'gui:hotkey');
    # 非 STOPPED 结束或未带来源的停止为空串。
    stop_source: str = ''


class ApplicationRunContextStateEnum(StrEnum):
    """应用运行上下文状态枚举。"""

    STOP = "STOP"  # 停止状态
    RUNNING = "RUNNING"  # 正在运行状态
    PAUSE = "PAUSE"  # 暂停状态


class ApplicationRunContextStateEventEnum(StrEnum):
    """应用运行上下文状态事件枚举。"""

    START = "start"  # 开始运行事件
    PAUSE = "pause"  # 暂停运行事件
    RESUME = "resume"  # 恢复运行事件
    STOP = "stop"  # 停止运行事件


CONFIG = TypeVar('CONFIG', bound="ApplicationConfig")
RECORD = TypeVar('RECORD', bound="AppRunRecord")

class ApplicationRunContext:
    """应用运行上下文管理类。

    负责管理应用的生命周期、状态转换、实例创建和运行调度。
    提供应用注册、状态查询、异步运行等功能，并维护当前运行的应用信息。

    Attributes:
        _application_factory_map: 应用工厂映射表，存储app_id到工厂的对应关系
        default_group_apps: 默认进入一条龙列表的应用ID列表
        standalone_apps: 允许用户在通用应用列表中选择的应用ID列表
        _run_state: 当前运行状态
        _executor: 线程池执行器，用于异步运行应用
        current_app_id: 当前运行的应用ID
        current_instance_idx: 当前运行的实例下标
        current_group_id: 当前运行的组ID
    """

    def __init__(
        self,
        ctx: OneDragonContext
    ):
        """
        初始化应用运行上下文。

        创建空的工厂映射表、设置初始状态为停止、初始化线程池和事件总线。
        """
        self.ctx: OneDragonContext = ctx
        self._application_factory_map: dict[str, ApplicationFactory] = {}
        self._run_state: ApplicationRunContextStateEnum = (
            ApplicationRunContextStateEnum.STOP
        )
        self._executor = ThreadPoolExecutor(
            thread_name_prefix="one_dragon_app_run_context", max_workers=1
        )
        self.event_bus: ContextEventBus = ContextEventBus()
        self.default_group_apps: list[str] = []  # 默认进入一条龙列表的应用ID列表
        self.standalone_apps: list[str] = []  # 允许在通用应用列表中选择的应用ID列表

        # 当前运行的应用
        self.current_app_id: str | None = None
        self.current_instance_idx: int | None = None
        self.current_group_id: str | None = None
        self.current_application: Application | None = None
        self.last_run_result: ApplicationRunResult | None = None
        # 同步运行应用的最近一次结果，供 backend 运行槽固化终态使用。
        self.last_application_result: OperationResult | None = None

        # 通知池，应用开始时清空重用
        self.notify_pool: NotifyPool = NotifyPool()

        # 跨进程窗口运行锁(机制见 window_run_mutex 模块头注):start_running 取得、
        # _finish_running 释放,使「单跑道」约束跨进程成立(server / GUI / 直驱脚本
        # 同驱一窗口时第二家拒绝启动,2026-08-24 双进程交替操作事故的根治)。
        # _window_mutex_blocker = 最近一次取锁失败的占用者描述,供调用方拼
        # 「游戏窗口被他进程占用」类消息;持锁中与无阻塞时为 None。
        self._window_mutex: window_run_mutex.WindowRunMutex | None = None
        self._window_mutex_guard: threading.Lock = threading.Lock()
        self._window_mutex_blocker: str | None = None

        # 停机中断一次性标志位:True = 本次运行被停止信号中断且尚未被消费。
        # 仅 stop_running 在「运行中/暂停中被停」时置位;start_running 清位;
        # 正常收尾(finish_running / run_application 自然完成)不置位——
        # 区别于 is_context_stop(STOP 也是 idle 初始态,不能作停机中断判据,
        # 否则 idle 下的手动操作会被全拦)。controller 停机守卫读本标志位拦截输入。
        self._stop_interrupted: bool = False

    def registry_application(
        self,
        factory: ApplicationFactory | list[ApplicationFactory],
    ) -> None:
        """
        注册应用工厂。

        将应用工厂或工厂列表注册到上下文中，后续可以通过app_id创建对应的应用实例。
        同时按工厂的 default_group 和 internal_app 维护两个派生列表。

        Args:
            factory: 应用工厂实例或工厂列表
        """
        factory_list = factory if isinstance(factory, list) else [factory]
        for f in factory_list:
            self._application_factory_map[f.app_id] = f
            if f.internal_app:
                continue
            self.standalone_apps.append(f.app_id)
            if f.default_group:
                self.default_group_apps.append(f.app_id)

    def clear_applications(self) -> None:
        """清空所有已注册的应用工厂

        在刷新应用注册前调用，清空现有的注册信息。
        """
        self._application_factory_map.clear()
        self.default_group_apps.clear()
        self.standalone_apps.clear()

    def clear_application_cache(self) -> None:
        """清理已注册应用工厂缓存的配置和运行记录。

        外置 backend server 与 GUI 是不同进程；GUI 保存 YAML 后，本进程内
        已缓存的 ApplicationConfig / AppRunRecord 不会自动刷新，运行前通过
        这里清理缓存，让后续读取落到最新配置。
        """
        for factory in self._application_factory_map.values():
            factory.clear_cache()

    @property
    def notify_app_map(self) -> dict[str, str]:
        """返回需要通知的应用字典: {app_id: app_name}。

        说明:
            1. 通过工厂的 need_notify 标记判断是否需要通知。
            2. 若应用没有设置 app_name，则使用 app_id 作为值兜底。

        Returns:
            dict[str,str]: need_notify 为 True 的应用映射，按 app_id 排序。
        """
        tmp: list[tuple[str, str]] = []
        for app_id, factory in self._application_factory_map.items():
            if factory.need_notify:
                app_name = factory.app_name or app_id
                tmp.append((app_id, app_name))

        return dict(sorted(tmp, key=lambda x: x[0]))

    def is_app_registered(self, app_id: str) -> bool:
        """
        检查应用是否已注册。

        Args:
            app_id: 应用ID

        Returns:
            bool: 应用是否已注册
        """
        return app_id in self._application_factory_map

    def is_app_internal(self, app_id: str) -> bool:
        """检查应用是否只能由代码固定入口调用。

        未注册应用返回 False，调用方可用 `is_app_registered` 单独区分。
        """
        factory = self._application_factory_map.get(app_id)
        return factory.internal_app if factory else False

    def is_app_standalone_available(self, app_id: str) -> bool:
        """检查应用是否允许通过通用应用列表选择。"""
        factory = self._application_factory_map.get(app_id)
        return factory is not None and not factory.internal_app

    def is_app_need_notify(self, app_id: str) -> bool:
        """
        检查应用是否需要通知。

        Args:
            app_id: 应用ID

        Returns:
            bool: 应用是否需要通知，如果应用未注册则返回False
        """
        factory = self._application_factory_map.get(app_id)
        return factory.need_notify if factory else False

    def get_application(
        self, app_id: str, instance_idx: int, group_id: str
    ) -> Application:
        """
        创建应用实例。

        通过已注册的工厂创建指定参数的应用实例。

        Args:
            app_id: 应用ID
            instance_idx: 账号实例下标
            group_id: 应用组ID，可将应用分组运行

        Returns:
            Application: 创建的应用实例
        """
        if app_id not in self._application_factory_map:
            raise Exception(f"应用未注册 {app_id}")
        factory = self._application_factory_map[app_id]
        return factory.create_application(instance_idx=instance_idx, group_id=group_id)

    def get_application_name(self, app_id: str) -> str:
        """
        获取应用名称

        Args:
            app_id: 应用ID

        Returns:
            str: 应用名称
        """
        if app_id not in self._application_factory_map:
            raise Exception(f"应用未注册 {app_id}")

        return self._application_factory_map[app_id].app_name

    def get_config(
        self,
        app_id: str | None = None,
        instance_idx: int | None = None,
        group_id: str | None = None,
    ) -> CONFIG:
        """
        获取配置实例。

        通过已注册的工厂获取指定参数的应用配置。

        Args:
            app_id: 应用ID 为空时使用当前运行的
            instance_idx: 账号实例下标 为空时使用当前运行的
            group_id: 应用组ID 为空时使用当前运行的，不同应用组可以有不同的应用配置

        Returns:
            ApplicationConfig: 应用配置对象

        Raises:
            Exception: 如果注册应用无需配置(ApplicationFactory.create_config未实现)时，调用本方法会抛出异常
        """
        if app_id is None:
            app_id = self.current_app_id
        if instance_idx is None:
            instance_idx = self.current_instance_idx
        if group_id is None:
            group_id = self.current_group_id

        if app_id is None or instance_idx is None or group_id is None:
            raise Exception("参数不能为空")

        if app_id not in self._application_factory_map:
            raise Exception(f"应用未注册 {app_id}")

        factory = self._application_factory_map[app_id]
        return factory.get_config(instance_idx, group_id)

    def get_run_record(
        self,
        app_id: str | None = None,
        instance_idx: int | None = None,
    ) -> RECORD | None:
        """
        获取运行记录实例。

        通过已注册的工厂获取指定参数的应用运行记录。

        Args:
            app_id: 应用ID 为空时使用当前运行的
            instance_idx: 账号实例下标 为空时使用当前运行的

        Returns:
            AppRunRecord | None: 运行记录对象；应用没有记录时返回 None

        Raises:
            Exception: 应用未注册、参数为空或运行记录创建失败时抛出异常
        """
        if app_id is None:
            app_id = self.current_app_id
        if instance_idx is None:
            instance_idx = self.current_instance_idx

        if app_id is None or instance_idx is None:
            raise Exception("参数不能为空")

        if app_id not in self._application_factory_map:
            raise Exception(f"应用未注册 {app_id}")

        factory = self._application_factory_map[app_id]
        return factory.get_run_record(instance_idx)

    @property
    def is_context_stop(self) -> bool:
        """
        检查上下文是否处于停止状态。

        Returns:
            bool: 是否处于停止状态
        """
        return self._run_state == ApplicationRunContextStateEnum.STOP

    @property
    def is_context_running(self) -> bool:
        """
        检查上下文是否处于运行状态。

        Returns:
            bool: 是否处于运行状态
        """
        return self._run_state == ApplicationRunContextStateEnum.RUNNING

    @property
    def is_context_pause(self) -> bool:
        """
        检查上下文是否处于暂停状态。

        Returns:
            bool: 是否处于暂停状态
        """
        return self._run_state == ApplicationRunContextStateEnum.PAUSE

    @property
    def is_stop_interrupted(self) -> bool:
        """本次运行是否已被停止信号中断(停机守卫判据)。

        与 ``is_context_stop`` 的区别:后者 STOP 也是 idle 初始态;本标志位只在
        「运行中/暂停中被 stop_running 打断」后为 True,直到下一次
        ``start_running``。无显式消费入口——手动外部接管走
        ``stop_guard.stop_guard_exemption`` 本地豁免(不清标志位;
        旧 consume_stop_interrupted 因在 run 收尾期全局摘守卫已移除)。
        """
        return self._stop_interrupted

    def _create_run_result(
        self,
        finish_reason: RunFinishReason,
        app_id: str | None = None,
        instance_idx: int | None = None,
        group_id: str | None = None,
    ) -> ApplicationRunResult:
        """创建运行结果对象。"""
        return ApplicationRunResult(
            finish_reason=finish_reason,
            app_id=(self.current_app_id if app_id is None else app_id) or "",
            instance_idx=self.current_instance_idx if instance_idx is None else instance_idx,
            group_id=self.current_group_id if group_id is None else group_id,
        )

    def _finish_running(
        self,
        result: ApplicationRunResult,
        dispatch_event: bool = True,
        stop_reason: str = '',
    ) -> ApplicationRunResult:
        """统一收尾运行结束逻辑。

        Args:
            result: 运行结果对象。
            dispatch_event: 是否发送停止事件。
            stop_reason: 停止来源(stop_running 传入),仅用于幂等 no-op 日志。
        """
        # 窗口锁与运行态同生命周期:收尾即还锁(幂等,未持锁时 no-op)。
        # 幂等 no-op 也覆盖「已被停止后再收口」的重复路径——锁已在首次收尾释放。
        self._release_window_mutex()
        if self.is_context_stop:
            if self.last_run_result is None:
                self.last_run_result = result
            else:
                log.info('忽略重复停止请求(reason=%s),保留首次结果(%s/%s)',
                         stop_reason or '(空)', self.last_run_result.finish_reason,
                         self.last_run_result.stop_source or '(无来源)')
            return self.last_run_result

        self.last_run_result = result
        # 停止路径状态直达 STOP,不借 switch_context_pause_and_run 绕道:
        # 借双向切换器会打「暂停运行」日志并发出 PAUSE 事件,误导外部归因(似有外部 pause);
        # PAUSE 态下被停也直接落 STOP(暂停中被停=合理)。
        self._run_state = ApplicationRunContextStateEnum.STOP
        if dispatch_event:
            self.event_bus.dispatch_event(
                ApplicationRunContextStateEventEnum.STOP, result
            )
        return result

    @property
    def window_mutex_blocker(self) -> str | None:
        """最近一次 start_running 因跨进程窗口占用被拒的占用者描述。

        供运行槽等调用方在启动失败时拼「游戏窗口被他进程占用」类状态消息;
        取锁成功或已释放后为 None。非占用类拒绝(进程内已有运行等)不写此字段。
        """
        return self._window_mutex_blocker

    def _acquire_window_mutex(self) -> bool:
        """取得跨进程窗口运行锁;被占时记录占用者描述并返回 False。

        锁键从控制器游戏窗口标题推导(两边进程配置一致即同键);标题不可得时
        回退全局默认键(保守互斥,见 window_run_mutex.resolve_lock_key)。
        """
        mutex = window_run_mutex.WindowRunMutex(
            window_run_mutex.default_lock_dir(),
            window_run_mutex.resolve_lock_key(self.ctx.controller),
        )
        acquired = mutex.acquire()
        with self._window_mutex_guard:
            self._window_mutex = mutex if acquired else None
            self._window_mutex_blocker = (
                None if acquired else mutex.other_holder_description()
            )
        if not acquired:
            log.error('游戏窗口被他进程占用(%s),本次运行拒绝启动',
                      mutex.other_holder_description())
        return acquired

    def _release_window_mutex(self) -> None:
        """释放跨进程窗口运行锁(幂等);同时清空占用描述。

        取锁在运行线程,释放可能在停止信号线程(stop_running 经 _finish_running),
        句柄换出与释放按 guard 串行,防止取/放交叠漏锁。
        """
        with self._window_mutex_guard:
            mutex = self._window_mutex
            self._window_mutex = None
            self._window_mutex_blocker = None
        if mutex is not None:
            mutex.release()

    def start_running(self) -> bool:
        """
        开始运行。

        将上下文状态设置为运行，初始化控制器并发送开始事件。
        只有在停止状态下才能开始运行。

        Returns:
            bool: 是否成功开始运行
        """
        with self._window_mutex_guard:
            self._window_mutex_blocker = None  # 新一次尝试,清上一轮占用描述
        if not self.is_context_stop:
            log.error("请先结束其他运行中的功能 再启动")
            return False
        if self.ctx.controller is None:
            log.error("未初始化控制器")
            return False

        # 跨进程窗口互斥:进程内单跑道检查通过后、进入 RUNNING 前先取窗口锁。
        # 拿锁失败 = 另一进程正在驱动同一游戏窗口,缺省拒绝(安全优先,不排队)。
        # 锁先于控制器初始化取得:初始化失败或后续异常都走释放,锁不跨运行泄漏。
        if not self._acquire_window_mutex():
            return False
        try:
            if self.ctx.controller.init_before_context_run():
                self.last_run_result = None
                self._stop_interrupted = False  # 新运行开始,清停机中断一次性标志位
                self._run_state = ApplicationRunContextStateEnum.RUNNING
                self.event_bus.dispatch_event(
                    ApplicationRunContextStateEventEnum.START, self._run_state
                )
                return True
            else:
                log.error("运行前初始化失败")
                self._release_window_mutex()
                return False
        except Exception:
            # 取锁后任何异常都先还锁再上抛,避免锁悬到进程退出才由系统回收。
            self._release_window_mutex()
            raise

    def stop_running(self, reason: str = '', save_screenshot: bool = False) -> ApplicationRunResult:
        """
        停止运行。

        将上下文状态设置为停止(RUNNING/PAUSE 均直达 STOP,不再绕道暂停),发送停止事件。
        已经停止时返回首次收尾结果，不重复发送停止事件或覆盖结束原因。

        Args:
            reason: 停止来源标识(开放文本,如 'mcp:stop_run' / 'hook:summon_unknown'
                / 'gui:hotkey'),写入结果 ``stop_source`` 供归因;空串表示未声明来源。
            save_screenshot: True = 停机现场截图留证并落一行 ``[stop]`` 日志
                (reason + 截图文件名 = 停机事实载体,值班按日志定位现场)。
                自动停机钩子传 True;用户主动停机不传(默认 False,行为不变)。
                仅在「运行中/暂停 → 停止」的收尾转态拍一张(幂等重入不重复拍);
                截图或落盘失败不拦截停机本身。
        """
        # 「运行中/暂停中被停」才置停机中断一次性标志位:idle 态的杂散 stop
        # 不应把守卫留给后续(如 MCP 手动操作)。先读状态再收尾(收尾后恒 STOP)。
        was_live = self.is_context_running or self.is_context_pause
        result = self._create_run_result(RunFinishReason.STOPPED)
        result.stop_source = reason
        if save_screenshot and was_live:
            # 证据先落盘再收尾(stop 钩子既有时序);shot 空 = 截图/落盘失败,
            # 日志照落(失败可见,不静默吞证据——教训见 save_debug_image 契约注)。
            shot = self._save_stop_evidence(reason)
            log.warning('[stop] reason=%s shot=%s', reason, shot or '(落盘失败)')
        run_result = self._finish_running(result, stop_reason=reason)
        if was_live:
            self._stop_interrupted = True
        return run_result

    def _save_stop_evidence(self, reason: str) -> str:
        """停机现场截图留证(:meth:`stop_running` ``save_screenshot=True`` 时调用)。

        独立抓帧(不污染 op 循环帧缓存,先例 = cw_observe._save_andon_frame)
        → ``.debug/images/stop_<reason>_<毫秒时间戳>.png``。best-effort:
        窗口未就绪/截图/落盘任一失败返回空串,绝不抛出拦截停机。
        reason 拼进文件名前替换文件系统非法字符(: 等,Windows 文件名禁忌)。
        """
        try:
            # 函数级导入:debug_utils 顶层带 cv2/win32 依赖,本模块是全应用
            # 导入根,基础层不为低频路径(停机才触发)扛平台级导入重量。
            from one_dragon.utils.debug_utils import save_debug_image
            controller = self.ctx.controller
            if controller is None or not controller.is_game_window_ready:
                return ''
            _ts, img = controller.screenshot(independent=True)
            if img is None:
                return ''
            safe_reason = str(reason)
            for ch in ':/\\<>|"?*':
                safe_reason = safe_reason.replace(ch, '_')
            return save_debug_image(img, prefix=f'stop_{safe_reason}')
        except Exception as e:  # noqa: BLE001  证据失败不拦截停机
            log.warning('[stop] 停机截图失败(不拦截停机): %s', e)
            return ''

    def finish_running(self) -> ApplicationRunResult:
        """正常收尾(非停止中断):运行自然结束后的清理路径专用。

        与 ``stop_running`` 的唯一区别:不置 ``stop_interrupted`` 标志位——
        backend op 槽 finally 的收尾调用发生在运行自然完成后(执行流已停),
        不是用户/钩子停止,不应让停机守卫拦截后续显式外部操作
        (如 MCP 手动点击的残局清理)。语义见 `stop_guard` 模块头。
        """
        was_live = self.is_context_running or self.is_context_pause
        result = self._create_run_result(RunFinishReason.STOPPED)
        if was_live:
            return self._finish_running(result)
        # 已停止(idle/已被停):与 stop_running 的幂等路径一致,返回首次结果。
        if self.last_run_result is None:
            self.last_run_result = result
        return self.last_run_result

    def switch_context_pause_and_run(self):
        """
        切换暂停和运行状态。

        根据当前状态在暂停和运行之间切换，并发送相应的事件。
        """
        if self._run_state == ApplicationRunContextStateEnum.RUNNING:
            log.info("暂停运行")
            self._run_state = ApplicationRunContextStateEnum.PAUSE
            self.event_bus.dispatch_event(
                ApplicationRunContextStateEventEnum.PAUSE, self._run_state
            )
        elif self._run_state == ApplicationRunContextStateEnum.PAUSE:
            log.info("恢复运行")
            self._run_state = ApplicationRunContextStateEnum.RUNNING
            self.event_bus.dispatch_event(
                ApplicationRunContextStateEventEnum.RESUME, self._run_state
            )

    @property
    def run_status_text(self) -> str:
        if self._run_state == ApplicationRunContextStateEnum.STOP:
            return gt('空闲')
        elif self._run_state == ApplicationRunContextStateEnum.RUNNING:
            return gt('运行中')
        elif self._run_state == ApplicationRunContextStateEnum.PAUSE:
            return gt('暂停中')
        else:
            return gt('未知')

    def run_application(
        self,
        app_id: str,
        instance_idx: int,
        group_id: str,
        init_timeout: int = 60,
    ) -> ApplicationRunResult:
        """
        同步运行指定的应用。

        设置当前运行信息，创建应用实例并执行，最后清理运行状态。

        Args:
            app_id: 应用ID
            instance_idx: 账号实例下标
            group_id: 应用组ID，可将应用分组运行
            init_timeout: 等待初始化的超时时间(秒)

        Returns:
            ApplicationRunResult: 应用运行结束结果。
        """
        start_time = time.time()
        while not self.ctx.ready_for_application:
            now = time.time()
            if now - start_time >= init_timeout:
                log.error("等待应用 %s 初始化超时", app_id)
                return self._create_run_result(
                    RunFinishReason.NOT_STARTED, app_id, instance_idx, group_id
                )

            time.sleep(1)

        if not self.is_app_registered(app_id):
            log.error("应用 %s 未注册", app_id)
            return self._create_run_result(
                RunFinishReason.NOT_STARTED, app_id, instance_idx, group_id
            )

        if not self.start_running():
            return self._create_run_result(
                RunFinishReason.NOT_STARTED, app_id, instance_idx, group_id
            )

        self.last_application_result = None
        try:
            app = self.get_application(app_id, instance_idx, group_id)
        except Exception:
            log.error("创建应用 %s 失败", app_id, exc_info=True)
            return self._finish_running(
                self._create_run_result(
                    RunFinishReason.FAILED, app_id, instance_idx, group_id
                )
            )

        finish_reason: RunFinishReason
        try:
            self.current_app_id = app_id
            self.current_instance_idx = instance_idx
            self.current_group_id = group_id
            self.current_application = app

            self.last_application_result = app.execute()
            finish_reason = (
                RunFinishReason.COMPLETED
                if self.last_application_result.success
                else RunFinishReason.FAILED
            )
        except StopRunInterrupted:
            # 停机守卫在 controller 层拦截输入后穿透到这:收尾为
            # 「已停止」而非执行异常;stop_source 来自先到的 stop_running。
            finish_reason = RunFinishReason.STOPPED
            log.info('应用 %s 被停机守卫中断', app_id)
            self.last_application_result = OperationResult(
                success=False,
                status=f'已停止[{getattr(self.last_run_result, "stop_source", "") or "guard"}]',
            )
        except Exception as e:
            finish_reason = RunFinishReason.FAILED
            log.error("运行应用 %s 失败", app_id, exc_info=True)
            # 异常时固化失败终态，避免 last_application_result 留 None 被误判为成功。
            self.last_application_result = OperationResult(
                success=False, status=f'执行异常: {e}'
            )
        finally:
            if self.last_run_result is None:
                run_result = self._finish_running(
                    self._create_run_result(finish_reason)
                )
            else:
                run_result = self.last_run_result
            self.current_app_id = None
            self.current_instance_idx = None
            self.current_group_id = None
            self.current_application = None

        return run_result

    def run_application_async(
        self,
        app_id: str,
        instance_idx: int,
        group_id: str,
        init_timeout: int = 60,
    ) -> bool:
        """
        异步运行指定的应用。

        使用线程池在后台运行应用，不阻塞主线程。
        只有在上下文处于停止状态时才能启动异步运行。

        Args:
            app_id: 应用ID
            instance_idx: 账号实例下标
            group_id: 应用组ID，可将应用分组运行
            init_timeout: 等待初始化的超时时间(秒)

        Returns:
            bool: 是否成功提交到线程池（不关心运行结果）
        """
        if not self.is_context_stop:
            return False

        if not self.is_app_registered(app_id):
            return False

        future = self._executor.submit(self.run_application, app_id, instance_idx, group_id, init_timeout)
        future.add_done_callback(thread_utils.handle_future_result)

        return True

    def check_and_update_all_run_record(self, instance_idx: int) -> None:
        """
        检查并刷新账号实例下的所有运行记录
        Args:
            instance_idx: 账号实例下标
        """
        for app_id in self._application_factory_map:
            run_record = self.get_run_record(app_id=app_id, instance_idx=instance_idx)
            if run_record is not None:
                run_record.check_and_update_status()

    def after_app_shutdown(self) -> None:
        """
        整个脚本运行结束后的清理

        关闭应用运行上下文，包括停止当前运行任务、清除运行状态。
        """
        # 首先停止当前运行的应用，清除运行状态
        if not self.is_context_stop:
            self.stop_running()

        # 关闭执行器
        self._executor.shutdown(wait=False, cancel_futures=True)
