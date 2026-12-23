"""sim 接缝端口模块:流程侧与 sim 后端的全部替换面收敛在此(模块级装配槽 + 端口函数),缺省 None = 纯实机零行为变化。
装配纪律:进程内单装配(重复安装 raise),uninstall 幂等,测试 teardown 必卸——模块槽是进程全局,残留会跨测试泄漏。
端口面:observe 整屏观察、screen_identity 画面身份、node_sequence/plane_intel_view 读点答口、sim_or_live_* 读点改道 helper、
click_answer 点击应答、visible 可见性问询、declare_world 动作后果声明喂入。
依赖方向:本模块不 import kernel/operations/后端本体(后端经装配槽注入,鸭子类型);SimBackendProtocol 只做类型面文档,不做运行时检查。
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from one_dragon.base.operation.operation import Operation
    from one_dragon.base.operation.operation_round_result import (
        OperationRoundResult,
    )
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl


class SimBackendProtocol(Protocol):
    """sim 后端端口协议(结构类型,SimBackend 按此实现)。
    形状取最小稳定面(薄协议):新增屏 = 后端注册生成器,协议签名不变。
    """

    def screen_identity(self) -> str:
        """当前画面 screen_info 档名(画面状态机唯一答口)。"""
        ...

    def observe(self, screen_name: str) -> Any:
        """生成器直出该屏观察产物(CwScreenXxxObs 形状;零截图零识别)。"""
        ...

    def node_sequence(self) -> list | None:
        """备战节点条读点答口(状态副本合成 ``cw_node_reader.NodeSlot`` 行;
        None = 当前画面无节点条可读,与实机「半开帧读条 = None」语义同形)。
        """
        ...

    def plane_intel_view(self) -> Any:
        """位面详情画面的读数答面(和实机认一遍同形:
        ``obs/cw_plane_detail_obs.PlaneDetailFrameReading``)。"""
        ...

    def visible(self, screen_name: str, area_name: str) -> bool:
        """until / 门可见性问询(画面状态机裁该 area 当前是否可见)。"""
        ...

    def click_answer(
        self,
        op: Operation,
        screen_name: str,
        area_name: str,
        until_find_all: list[tuple[str, str]] | None,
        until_not_find_all: list[tuple[str, str]] | None,
    ) -> OperationRoundResult:
        """sim 点击应答(契约见 :func:`mirror_click_answer`)。"""
        ...

    def advance(self, decl: WorldDecl) -> None:
        """声明驱动推进:按 decl.trigger 分派状态过程/画面呈现,完成后按 decl.next_screen 校验转移后画面一致。"""
        ...


#: 装配槽(进程全局,缺省 None = 纯实机);禁在模块外直接读写,一律走 install/uninstall/get
_BACKEND: SimBackendProtocol | None = None


def install_sim_backend(backend: SimBackendProtocol) -> None:
    """装配 sim 后端(进程内单装配;重复安装 raise)。

    调用方(sim 运行器)负责 teardown 必卸:模块槽是进程全局,
    残留会把后续测试/实跑静默切进 sim 模式。
    """
    global _BACKEND
    if _BACKEND is not None:
        raise RuntimeError(
            'sim 后端重复安装(进程内单装配;装前先 '
            'uninstall_sim_backend 复位,或检查装配点是否重复进入)')
    _BACKEND = backend


def uninstall_sim_backend() -> None:
    """卸载 sim 后端(幂等;未装配时调用 = 无操作)。"""
    global _BACKEND
    _BACKEND = None


def get_sim_backend() -> SimBackendProtocol | None:
    """当前装配的后端(None = 未装配 = 纯实机)。"""
    return _BACKEND


def sim_backend_installed() -> bool:
    """sim 后端是否在装配(直连旁路 port 检查与 CwOperation 覆写面共用)。"""
    return _BACKEND is not None


def _require_backend() -> SimBackendProtocol:
    """取装配槽;未装配 = AssertionError 响亮(端口六口只在 sim 分支可达,
    未装配即触达 = 调用点接错,禁静默回落实机)。"""
    if _BACKEND is None:
        raise AssertionError(
            'sim 后端未装配(端口调用只在 install_sim_backend 之后合法;'
            '检查装配点与调用序)')
    return _BACKEND


def screen_identity() -> str:
    """当前画面 screen_info 档名(后端画面状态机答)。"""
    return _require_backend().screen_identity()


def observe(screen_name: str) -> Any:
    """生成器直出该屏观察产物(后端里已经经同名上报函数落状态容器,画面 op 不用再报)。"""
    return _require_backend().observe(screen_name)


def visible(screen_name: str, area_name: str) -> bool:
    """until / 门可见性问询。"""
    return _require_backend().visible(screen_name, area_name)


def sim_or_live_observation(screen_name: str,
                            live_read: Callable[[], Any]) -> Any:
    """读屏点改道 helper:装了后端 → observe(screen_name)(生成器直出);否则执行 live_read() 原读链。
    逐屏读屏点一行机械改:
    obs = cw_sim_ports.sim_or_live_observation('货币战争-备战', lambda: 原读链())
    """
    if _BACKEND is not None:
        return _BACKEND.observe(screen_name)
    return live_read()


def sim_or_live_identity(screen_names: tuple[str, ...] | list[str],
                         live_read: Callable[[], str | None]) -> str | None:
    """画面身份读点改道 helper:装了后端 → screen_identity(),且仅当档名在调用方清单内才返回
    (清单外 = None,调用方走默认分支——与实机 get_match_screen_name 的清单过滤语义同形);
    未装配 → 执行 live_read() 原识别链,实机路径零行为变化。
    """
    if _BACKEND is not None:
        name = _BACKEND.screen_identity()
        return name if name in screen_names else None
    return live_read()


def sim_or_live_node_sequence(
        live_read: Callable[[], list | None]) -> list | None:
    """备战节点条读点改道 helper:装了后端 → node_sequence()(状态副本合成节点行——sim 帧图像上无可供 CV 识别的节点条,
    裸 CV 读恒 None 会把「画面稳定」判据封死,故改由后端直答);
    未装配 → live_read() 原 CV 读链,实机路径零行为变化。
    """
    if _BACKEND is not None:
        return _BACKEND.node_sequence()
    return live_read()


def sim_or_live_plane_intel_view(live_read: Callable[[], Any]) -> Any | None:
    """位面详情画面读数的 sim 改道 helper:装了后端 → plane_intel_view()(正在看的位面/节点条/词缀/详情条类型名/首领名,零识别直出)。
    未装配恒 None——None = 没有后端读数 = 走真读画面,不是「读数为空」;调用点先判 None 分流。
    """
    if _BACKEND is not None:
        return _BACKEND.plane_intel_view()
    return live_read()


def mechanical_io_allowed() -> bool:
    """机械 IO 分支(直连 controller 点击/拖拽)当前是否可达:实机(未装配)True,sim 装配后 False。
    False 时机械执行分支静默跳过,动作的状态副本反应由紧随的自上报(上报函数族)承接;
    漏改的直连路径仍由运行器 controller 桩兜底,触碰即炸。
    """
    return _BACKEND is None


def click_answer(
    op: Operation,
    screen_name: str,
    area_name: str,
    until_find_all: list[tuple[str, str]] | None,
    until_not_find_all: list[tuple[str, str]] | None,
) -> OperationRoundResult:
    """sim 点击应答(委托装配后端;契约 = :func:`mirror_click_answer`)。"""
    return _require_backend().click_answer(
        op, screen_name, area_name, until_find_all, until_not_find_all)


def declare_world(decl: WorldDecl | None) -> None:
    """动作后果声明喂入(声明化主通道)。
    未装配 = no-op(实机零开销零行为变化);装配后 = _BACKEND.advance(decl);
    decl is None(非转移动作,无声明可喂)本层直返,不触后端。
    """
    if _BACKEND is None or decl is None:
        return
    _BACKEND.advance(decl)


def mirror_click_answer(
    op: Operation,
    screen_name: str,
    area_name: str,
    until_find_all: list[tuple[str, str]] | None,
    until_not_find_all: list[tuple[str, str]] | None,
) -> OperationRoundResult:
    """点击应答机械镜:先按点击处理状态机转移,再出实机同形 round 结果(area 未建档 = round_fail 响亮)。
    屏门:问询屏非后端当前呈现屏(经 visible 判定)→ round_retry,防驻留型动作 op 在状态副本已切走后仍每轮「点击 + 上报」越屏推进。
    until 问询 = visible(until_not_find_all 取反);问询假 = round_wait 且不重发点击(sim 点击分支已成功,重发会重复触发状态机转移);无 until = round_success。
    """
    if until_find_all is not None and op.node_clicked:
        if all(visible(_s, _a) for _s, _a in until_find_all):
            return op.round_success(status=area_name)
    if until_not_find_all is not None and op.node_clicked:
        if not any(visible(_s, _a) for _s, _a in until_not_find_all):
            return op.round_success(status=area_name)
    area = op.ctx.screen_loader.get_area(screen_name, area_name)
    if area is None:
        return op.round_fail(status=f'区域未配置 {area_name}')
    if not visible(screen_name, area_name):
        return op.round_retry(status=f'未找到 {area_name}')
    op.node_clicked = True
    op.update_screen_after_operation(screen_name, area_name)
    if until_find_all is None and until_not_find_all is None:
        return op.round_success(status=area_name)
    return op.round_wait(status=area_name)
