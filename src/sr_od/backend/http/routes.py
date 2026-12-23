"""HTTP 适配器：``/game/*`` 端点，把 ``SrBackendContext`` 暴露给 web/skill。

本模块在后端 game 切片（``SrBackendContext``）之上架设一层 HTTP 传输适配：
- ``register_http_routes`` 通过 MCPServer 的 ``custom_route`` 挂 6 个端点
  （``window``/``analyze``/``enter``/``status``/``stop``/``close``），与 MCP ``/mcp``
  端点同进程共存。
- 处理器函数（``handle_game_*``）为模块级、可独立调用，便于直接测试，
  不依赖 MCP 协议层；需要截图的消费者走 ``/game/analyze?save_image=true``
  （识别与落盘同一帧，响应带 ``screenshot_path``）。
- 同步 backend 方法通过 ``asyncio.to_thread`` 放到线程池执行，避免阻塞事件循环；
  ``enter`` 走 ``backend.start_run`` 异步派发，``block=true`` 时用
  ``asyncio.wrap_future`` 阻塞到运行结束。
"""

import asyncio
from dataclasses import asdict

from mcp.server import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from sr_od.backend.backend_context import (
    AnalyzeScreenError,
    BackendNotReadyError,
    RunState,
    SrBackendContext,
)
from sr_od.backend.http.service_routes import register_service_routes


def _err(msg: str, status: int = 503) -> JSONResponse:
    """构造统一的错误 JSON 响应。

    Args:
        msg: 错误描述。
        status: HTTP 状态码，默认 503（服务未就绪）。

    Returns:
        body 为 ``{"error": msg}`` 的 ``JSONResponse``。
    """
    return JSONResponse({"error": msg}, status_code=status)


def _query_bool(request: Request | None, key: str, default: bool = False) -> bool:
    """从 ``request.query_params`` 读布尔值,无 request / 无 key 时返 default。

    '1' / 'true' / 'yes'(大小写不敏感)→ True,其余 → False。

    Args:
        request: Starlette 请求对象;None 时直接返 default。
        key: query 参数名。
        default: 缺省值。

    Returns:
        解析后的布尔值。
    """
    if request is None:
        return default
    raw = request.query_params.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes')


async def handle_game_window(backend: SrBackendContext, _request: Request | None = None) -> Response:
    """处理 ``GET /game/window``：返回游戏窗口状态 JSON。

    通过线程池调用 backend 的 ``check_window``，将其结构化结果序列化为 JSON。

    Args:
        backend: 提供游戏切片能力的 ``SrBackendContext``。
        _request: Starlette 请求对象（本处理器不使用，仅为对齐 custom_route 签名）。

    Returns:
        200 + 窗口状态 JSON；backend 未就绪时返回 503 + 错误描述。
    """
    try:
        status = await asyncio.to_thread(backend.check_window)
    except BackendNotReadyError as e:
        return _err(str(e))
    return JSONResponse(asdict(status))


async def handle_game_analyze(backend: SrBackendContext, request: Request | None = None) -> Response:
    """处理 ``GET /game/analyze``：返回画面识别结果 JSON,外加这一次写对局状态的结果。

    save_image=true(query,**仅实时模式**)→ 截图落盘并把路径放进响应 ``screenshot_path``
    (供 vision 复用,省掉第二次截图)。默认 false。

    move_mouse(query,默认 true)与 MCP 的 ``analyze_screen`` 缺省相同:实时帧截图前先把鼠标
    光标移到画面左下角显示 UID 的位置(停光标),``analyze`` 自己只截一张——观察器的读数链里
    读数不稳时会自己再读一帧,再截时光标仍停在停放点;画面精准命中且登记了画面
    观察器时,把这一帧的观察写进对局状态容器(传图的历史图不写)。传 false = 不动鼠标光标、
    就地截图,读鼠标悬停才出现的浮层内容时用。

    Args:
        backend: 提供游戏切片能力的 ``SrBackendContext``。
        request: Starlette 请求对象(读 query 中的 save_image / move_mouse)。

    Returns:
        200 + 识别结果 JSON(ocr_texts / screens / screenshot_path / extras / extras_doc /
        state_sync),失败经错误响应上报;决策优先看 ``screens``,散落文本看
        ``ocr_texts``;精准命中画面若登记了画面观察器,``extras`` 带观察器交回的读数、
        ``extras_doc`` 带观察器声明的字段说明;没有观察器、注册了额外识别器的,``extras`` 带该画面的
        结构化领域事实,``extras_doc`` 带识别器声明的字段说明(都没有时两者为 None);
        ``state_sync`` 带这一次写对局状态的结果(写没写进去、不能用的话原因是什么),
        不适用时为 null。
        backend 未就绪 / 窗口未就绪 / 识别失败 / 写对局状态时出错 → 503 + 错误 JSON。
    """
    try:
        save_image = _query_bool(request, 'save_image', False)
        move_mouse = _query_bool(request, 'move_mouse', True)
        result = await asyncio.to_thread(
            backend.analyze, screenshot=None, save_image=save_image,
            include_ocr=False, move_mouse=move_mouse)
    except (BackendNotReadyError, AnalyzeScreenError) as e:
        return _err(str(e))
    return JSONResponse({
        "ocr_texts": [asdict(t) for t in result.ocr_texts],
        "screens": [asdict(s) for s in result.screens],
        "screenshot_path": result.screenshot_path,
        "extras": result.extras,
        "extras_doc": result.extras_doc,
        # 这个响应是逐字段拼的,后端结果里新增的字段不在这里写出来就静默丢掉。
        "state_sync": asdict(result.state_sync) if result.state_sync is not None else None,
    })


async def handle_game_enter(backend: SrBackendContext, request: Request | None = None) -> Response:
    """处理 ``POST /game/enter?block=``：打开并进入星穹铁道游戏。

    通过 ``backend.start_run('http', op_factory)`` 异步派发；``block=true``（默认）
    阻塞到运行结束并返回结果文本，``block=false`` 立刻返回已启动状态。

    Args:
        backend: 提供游戏切片能力的 ``SrBackendContext``。
        request: Starlette 请求对象，可携带 ``block`` query。

    Returns:
        200 + JSON：成功派发（block=true 时含 ``success`` + 运行结果文本；block=false 时含
        ``started_at``）；已有运行进行中时返回 ``started=False`` + 来源 + 提示。
    """
    block = True
    if request is not None:
        block = request.query_params.get('block', 'true').lower() != 'false'
    from sr_od.operations.enter_game.open_and_enter_game import OpenAndEnterGame

    ok, future = backend.start_run('http', lambda ctx: OpenAndEnterGame(ctx))
    if not ok:
        # 拒绝响应区分「本进程已有 run」与「游戏窗口被他进程占用」,方便归因。
        return JSONResponse(backend.run_refusal_response('先 /game/status 查状态,或 /game/stop 停止'))
    if not block:
        st = backend.query_status()
        return JSONResponse({'started': True, 'source': 'http', 'started_at': st.started_at,
                             'hint': '用 /game/status 查进度与结果'})
    result = await asyncio.wrap_future(future)
    msg = '成功打开并进入星穹铁道游戏' if result.success else f'打开游戏失败: {result.status}'
    return JSONResponse({'success': result.success, 'result': msg})


async def handle_game_status(backend: SrBackendContext, request: Request | None = None) -> Response:
    """处理 ``GET /game/status``：返回当前/最近运行状态 JSON。

    Args:
        backend: 提供游戏切片能力的 ``SrBackendContext``。
        request: Starlette 请求对象,可携带 ``include_screen`` query
            (默认 true=运行中时截图识别当前画面,秒级耗时)。

    Returns:
        200 + ``RunStatusResult`` 全字段 JSON。
    """
    include_screen = True
    if request is not None:
        include_screen = request.query_params.get('include_screen', 'true').lower() != 'false'
    st = backend.query_status()
    if include_screen and st.state == RunState.RUNNING.value:
        st.current_screen = backend.recognize_current_screen()
    return JSONResponse(asdict(st))


async def handle_game_stop(backend: SrBackendContext, _request: Request | None = None) -> Response:
    """处理 ``POST /game/stop``：发出停止信号。

    Args:
        backend: 提供游戏切片能力的 ``SrBackendContext``。
        _request: Starlette 请求对象（本处理器不使用）。

    Returns:
        200 + ``{stopped, source}``(stopped=False = 当前无运行,幂等结果)。
    """
    return JSONResponse(asdict(backend.stop()))


async def handle_game_close(backend: SrBackendContext, _request: Request | None = None) -> Response:
    """处理 ``POST /game/close``：关闭游戏(发关闭窗口信号)。

    通过线程池调用 backend 的 ``close_game``，将其返回文本包装为 JSON。
    controller 吞异常不返成功标志，故响应仅表「信号已发」，用
    ``GET /game/window`` 验证是否真关。

    Args:
        backend: 提供游戏切片能力的 ``SrBackendContext``。
        _request: Starlette 请求对象（本处理器不使用）。

    Returns:
        200 + ``{"success": true, "result": <文本>}``(仅表信号已发);backend 未就绪时返回 503 + 错误描述。
    """
    try:
        msg = await asyncio.to_thread(backend.close_game)
    except BackendNotReadyError as e:
        return _err(str(e))
    return JSONResponse({"success": True, "result": msg})


def register_http_routes(mcp: MCPServer, backend: SrBackendContext) -> None:
    """把 ``/game/*`` 端点挂到 MCPServer。

    使用 ``custom_route``（装饰器工厂二次调用）在 Starlette 层挂载 7 个端点，
    与 MCP ``/mcp`` 同进程共存。通过闭包将 ``backend`` 注入到各 lambda 处理器。

    Args:
        mcp: 目标 ``MCPServer`` 实例。
        backend: 已就绪的 ``SrBackendContext``，提供 game 切片能力。
    """
    register_service_routes(mcp, backend)

    @mcp.custom_route("/game/window", methods=["GET"])
    async def _game_window(request: Request) -> Response:
        """GET /game/window 路由分发：委托 ``handle_game_window``。"""
        return await handle_game_window(backend, request)

    @mcp.custom_route("/game/analyze", methods=["GET"])
    async def _game_analyze(request: Request) -> Response:
        """GET /game/analyze 路由分发：委托 ``handle_game_analyze``。"""
        return await handle_game_analyze(backend, request)

    @mcp.custom_route("/game/enter", methods=["POST"])
    async def _game_enter(request: Request) -> Response:
        """POST /game/enter 路由分发：委托 ``handle_game_enter``。"""
        return await handle_game_enter(backend, request)

    @mcp.custom_route("/game/status", methods=["GET"])
    async def _game_status(request: Request) -> Response:
        """GET /game/status 路由分发：委托 ``handle_game_status``。"""
        return await handle_game_status(backend, request)

    @mcp.custom_route("/game/stop", methods=["POST"])
    async def _game_stop(request: Request) -> Response:
        """POST /game/stop 路由分发：委托 ``handle_game_stop``。"""
        return await handle_game_stop(backend, request)

    @mcp.custom_route("/game/close", methods=["POST"])
    async def _game_close(request: Request) -> Response:
        """POST /game/close 路由分发：委托 ``handle_game_close``。"""
        return await handle_game_close(backend, request)
