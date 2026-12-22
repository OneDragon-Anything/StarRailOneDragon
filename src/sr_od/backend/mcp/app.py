"""MCP 适配器：把 ``SrBackendContext`` 以 MCP tool 的形式对外暴露。

本模块在后端 game 切片（``SrBackendContext``）之上架设一层传输适配：
- ``create_mcp_server`` 创建一个 ``MCPServer`` 实例，并通过闭包将 backend 注入到
  工具函数中，使工具调用最终落到 backend 的 game 切片方法上。
- 工具返回值尽量保持「可直接读」的字符串或传输无关结构，便于上层（CLI/Agent）消费。

注意：
    - 同步工具（check/analyze）直接调用 backend 的同步方法；
    - ``open_game`` 为异步长耗时操作，基于 ``backend.start_run`` 适配，
      ``block=True`` 阻塞到完成、``block=False`` 立刻返回。
    - 运行类 tool 工厂（``make_open_game`` 等）为模块级函数，
      只调 backend 公开方法，不戳 run_slot 私有，便于独立测试。
    - 增减 MCP method（新增/删除 tool）后需客户端 /mcp 重连才能拿到新工具清单。
    - 运行模式（player/dev）由启动参数决定:玩家模式按 ``DEV_ONLY_TOOLS``
      名单隐藏维护类工具(全量注册后移除,注册代码与名单解耦)。
      设计见 docs/develop/sr_od/backend/changes/mcp-mode-split/design.md。

tool 写法（annotations / Field / 返回 / docstring）遵循
od-dev-write-backend skill（公共仓 OneDragon-Skills）。
"""

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from one_dragon.base.controller.stop_guard import StopRunInterrupted
from sr_od.backend.backend_context import RunState, SrBackendContext
from sr_od.backend.mcp.character_tools import register_character_tools
from sr_od.backend.mcp.config_app import (
    make_add_config_item,
    make_delete_config_item,
    make_describe_config,
    make_get_config,
    make_list_app_configs,
    make_set_config,
    make_update_config_item,
)
from sr_od.backend.mcp.cw_lookup_tools import register_cw_lookup_tools
from sr_od.backend.mcp.game_config_tools import register_game_config_tools
from sr_od.backend.mcp.instance_app import make_list_instances, make_switch_instance
from sr_od.backend.mcp.light_cone_tools import register_light_cone_tools
from sr_od.backend.mcp.markdown_render import render_screen_detail
from sr_od.backend.mcp.modes import DEV_ONLY_TOOLS, MCP_MODE_DEV, MCP_MODE_PLAYER
from sr_od.backend.mcp.mys_tools import register_mys_tools
from sr_od.backend.mcp.prompts import (
    register_prompt_tools,
    register_prompts,
)
from sr_od.backend.mcp.relic_tools import register_relic_tools
from sr_od.backend.mcp.service_app import (
    make_describe_operation,
    make_describe_operation_flow,
    make_list_applications,
    make_list_operations,
    make_run_one_dragon,
    make_run_operation,
    make_run_standalone_app,
)
from sr_od.backend.schemas import (
    AnalyzeScreenOut,
    AreaMutationOut,
    GotoScreenOut,
    InputTextOut,
    RecordScreenOut,
    RunFinishOut,
    RunFinishResult,
    RunStartOut,
    RunStartResult,
    RunStatusOut,
    RunStopOut,
    ScreenCreateOut,
    ScreenDeleteOut,
    ScreenNamesOut,
    WindowStatusOut,
)

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_base import OperationResult


def make_open_game(backend: SrBackendContext) -> Callable:
    """构造 ``open_game`` tool(模块级,便于独立测试)。

    enter=True(默认)跑 ``OpenAndEnterGame``(打开+自动登录,到大世界);
    enter=False 跑 ``OpenGame``(只发出启动命令,不等游戏窗口出来,不登录)。
    """
    async def open_game(
        enter: Annotated[bool, Field(description="不传或传 true:打开游戏并自动登录,直到进入大世界;传 false:只启动游戏,不登录,也不等游戏窗口出来")] = True,
        block: Annotated[bool, Field(description="不传或传 true:等这次运行结束才返回,等多久没有上限,客户端可能先超时、拿不到这次返回;传 false:立刻返回,用 get_run_status 查进度")] = True,
    ) -> RunStartOut | RunFinishOut:
        """打开游戏(可选自动登录)。长耗时,需交互式桌面。操作类(会启动游戏进程,可能登录)。
        以当前激活实例运行;换账号用 switch_instance。

        单跑道的注意点,见 get_run_status 的说明。

        Returns:
            block 为 false 时。这时立刻返回,只表示运行已被受理、交给后台执行。成没成要用 get_run_status 查:
                app: 本次运行的操作名称,由后台线程填上。为 null 表示后台线程还没走到填名称的那一步:可能是返回的那一刻还没填上,也可能是运行在这一步之前就结束了,之后一直是 null。是哪种,看 get_run_status 的 state 和 last_status。
                started_at: 运行被受理的时刻,本机本地时间,不带时区标记。可以拿它在运行日志里定位本次运行的起点。日志每行开头的时间也是本机本地时间,但只有时、分、秒,不带日期。所以不能拿 started_at 这一整串去搜日志,只用它时、分、秒的那一段,去找从这个时刻起出现的日志行。
            block 为 true 时。这时等运行结束才返回:
                success: 这次打开游戏是否成功。运行中途被停止时也是 false,这时看 status。
                status: 结果文字。成功时的文字随 enter 变,见下面一段。失败时以「打开游戏失败: 」开头,冒号后面是失败原因;「已停止」这类固定文字和 None 的含义,见 get_run_status 的说明。
                data: 本工具不返回数据,总是 null。
            block 为 true 时,status 在成功时的文字随 enter 变:
                enter 为 true:显示「成功打开并进入星穹铁道游戏」。表示已经登录,画面到了大世界。
                enter 为 false:显示「成功打开游戏(未登录)」。这只说明启动游戏的命令已经发出,没有检查游戏窗口是否已经出来。之后要操作游戏,先用 check_game_window 确认窗口已经出来。
        """
        from sr_od.operations.enter_game.open_and_enter_game import OpenAndEnterGame
        from sr_od.operations.enter_game.open_game import OpenGame
        op_factory = (lambda ctx: OpenGame(ctx)) if not enter else (lambda ctx: OpenAndEnterGame(ctx))
        ok, future = backend.start_run('mcp', op_factory)
        if not ok:
            raise backend.run_refusal_error('先 get_run_status 查状态,或 stop_run 停止')
        if not block:
            st = backend.query_status()
            return RunStartOut.from_backend(RunStartResult(app=st.app, started_at=st.started_at))
        result: OperationResult = await asyncio.wrap_future(future)  # 中断 cancel 的是 await,底层 _run 继续
        if enter:
            status = '成功打开并进入星穹铁道游戏' if result.success else f'打开游戏失败: {result.status}'
        else:
            status = '成功打开游戏(未登录)' if result.success else f'打开游戏失败: {result.status}'
        return RunFinishOut.from_backend(RunFinishResult(success=result.success, status=status))
    return open_game


def make_get_run_status(backend: SrBackendContext) -> Callable[..., RunStatusOut]:
    """构造 ``get_run_status`` tool(模块级,便于独立测试)。"""
    def get_run_status(
        include_screen: Annotated[bool, Field(
            description='不传或传 true:有运行在跑时,另截一张游戏画面认出当前画面,结果在 current_screen,'
                        '要多花几秒,截图不保存;传 false:不截图也不认。认不出画面(画面正在切换、还没建档)时 '
                        'current_screen 也是 null;没有运行在跑时不认')] = True,
    ) -> RunStatusOut:
        """查询当前或最近一次运行的状态。观察类(只读,不改任何状态;有运行在跑时,默认另截一张游戏画面识别当前画面,截图不保存,不动鼠标键盘)。停止运行用 stop_run。
        只查得到经本服务的 MCP 工具或 HTTP 接口启动的运行;软件界面上启动的这里看不到。

        启动运行的工具共用的两件事写在这里,它们的说明都指过来:
        block 参数:传 false 立刻返回,只表示运行已被受理,成没成要用本工具查;传 true 等运行结束才返回,等多久没有上限,客户端可能先超时、拿不到这次返回,而运行照常跑完。可能跑很久的运行,用 false 发起、再用本工具等它结束。
        单跑道:本服务同一时刻只跑一个运行。启动时本服务已有运行在跑、或游戏窗口被别的程序占着,启动会被拒,拒绝文字写明是哪种;前者可先 stop_run 停掉再重试,后者 stop_run 停不了对方,等它结束再重试。

        Returns:
            state: 运行状态,五种:idle=启动以来还没经它启动过运行;running=有运行没结束(stop_run 后到真正退出前也是 running,停止还没完成);success、failed、stopped=已结束:成功、失败、中途被停止。结果留到下次运行被启动才被取代。
            其余字段说的是一次运行:running=正在跑的这次,结束=刚结束的那次;idle 时除了 op_stack 是空列表,其余都是 null。
            source: 当初的启动入口:mcp=经 MCP 工具,http=经 HTTP 接口。
            app: 这次运行启动的是什么:应用是显示名,operation 是显示名、取不到时是类名;running 时 null=后台还没填,结束了还是 null=填名前就结束了,看 last_status。
            started_at: 运行被受理的时刻,本机本地时间,不带时区;到日志(.log/mcp_server.log)找起点只用时分秒那段对(日志时间也不带日期)。
            duration_seconds: 运行持续的秒数,从被受理那刻算起;running 时是到这次查询为止的时长,每查一次都变大,结束后是总时长。
            只有 running 时才有内容,已结束和 idle 时都是 null(op_stack 是空列表):
                op_stack: 正在执行的操作单元链,从最外层到最里层;第一项是最外层,最后一项是此刻真正在干活的最里层。应用里套着操作单元、操作单元里又套着操作单元的,一层一项,全在这里。想看某一层有哪几步,拿它的类名去 describe_operation。running 时也可能是空列表:运行刚受理还没开始跑第一个操作单元、正在收尾、或两个操作单元之间的空当,过一会儿再查。每项有:
                    op: 这一层操作单元的类名。
                    node: 这一层此刻所在的节点名;null=这一层刚进来、还没建好节点,很快就会有。
                    retry_count: 这一步到此刻重试了几次,换下一步归零。
                current_op: op_stack 最后一项的 op,也就是最里层那一层操作单元的类名;始终是类名,和 app 显示名对不上是正常的。op_stack 为空时是 null。
                current_node: op_stack 最后一项的 node。current_op 有值而它为 null=最里层那一层刚进来、还没建好节点。
                retry_count: op_stack 最后一项的 retry_count。连续几次查询一直变大=最里层这一步一直没成功、在反复重试。current_op 为 null 时也是 null。
                current_screen: 查询这刻的游戏画面名(已建档画面),只有 running 且 include_screen=true 才识别;也可能 null:窗口没就绪、截图失败、正在切换画面、画面没建档——运行中 null 是正常现象,不是出问题。
            只有运行已结束时才有内容,running 和 idle 时都是 null:
                last_status: 运行结束时给出的结果文字:成功时是结束说明,失败时是失败原因;没给出文字就是 null。其余文字多数是运行自己给的,照意思处理,拿不准查运行日志(.log/mcp_server.log)。固定写好的几种如下;启动运行的工具在 block 为 true 时,返回的 status 里也会出现同样的文字。
                    「异常」=某个节点里的代码出错,重试用完仍错,细节查运行日志。
                    「执行异常: 」开头=节点以外的代码抛了异常(如开始运行前的准备步骤、结束后的收尾步骤),冒号后是异常文字。
                    「执行超时」=总时长或某个节点停留超上限。
                    「初始化失败」=正式开始前的初始化就失败,一步没跑。
                    「start_running 失败(原因)」=开始前被拦下,运行没有启动。
                    「应用未启动: 」=应用没能启动,冒号后是原因。
                    「应用运行失败: 」=应用没能启动或创建应用时出错,细节查日志。
                    原因写「游戏窗口被他进程占用」的,等那个程序结束再重试,括号里是占用者的说明。
                    没给出失败原因(文字是 None)=去查运行日志。
                    「已停止」开头、方括号里是停止来源=运行是中途被停止的。来源:mcp:stop_run=经 stop_run 或 HTTP 停的,hook=运行自带的自动停机检查停的,gui=软件界面上停的,guard=停止信号发出后运行还没自己退出、下一次操作游戏时会被拦下(具体来源查日志里带「已停止[guard:来源]」的那一行),unknown=没记录来源。
                failed_node: 只有 failed 时有内容(success、stopped 为 null):operation 运行时是失败停在哪一步;取不到步骤名(比如一步没跑就失败)和应用运行时,放的是和 last_status 相同的文字,当失败原因读。
        """
        st = RunStatusOut.from_backend(backend.query_status())
        if include_screen and st.state == RunState.RUNNING.value:
            st.current_screen = backend.recognize_current_screen()
        return st
    return get_run_status


def make_stop_run(backend: SrBackendContext) -> Callable[[], RunStopOut]:
    """构造 ``stop_run`` tool(模块级,便于独立测试)。"""
    def stop_run() -> RunStopOut:
        """向正在运行的 operation 发出停止信号(当前节点完成后退出,非强杀)。操作类(会停止正在进行的运行)。

        本工具只停得到通过本服务的 MCP 工具或 HTTP 接口启动的运行。在软件界面上点按钮启动的运行不归本工具管。

        Returns:
            stopped: 是否发出了停止信号。为 true 只表示信号已发出,不表示运行已经结束:运行退出前有过渡期,期间 get_run_status 的状态仍是 running,等它离开 running 才算运行结束。为 false 表示当前没有未结束的运行可以停(本服务启动后还没有运行过,或上一次运行已经结束),本次什么都没做;这是正常结果,不是错误。
            source: 被停运行的触发方,即那次运行当初的启动入口:mcp 表示经 MCP 工具启动,http 表示经 HTTP 接口启动。它不是本次停止请求的来源。stopped 为 false 时总是 null,这不代表之前没有运行过;之前运行的来源用 get_run_status 查。
        """
        return RunStopOut.from_backend(backend.stop())
    return stop_run


def create_mcp_server(backend: SrBackendContext, name: str = "sr_od",
                      mode: str = MCP_MODE_PLAYER) -> MCPServer:
    """创建 MCP 服务器并注册 game 工具与 prompt。

    通过闭包将 ``backend`` 注入到各工具函数中，使工具调用最终落到 backend 的
    game 切片方法（``check_window``/``analyze``）；运行类操作
    （``open_game``/``get_run_status``/``stop_run``）经模块级工厂
    构造后用 ``mcp.tool()(...)`` 注册。

    Args:
        backend: 已就绪的 ``SrBackendContext``，提供 game 切片能力。
        name: MCP 服务器名称，默认 ``sr_od``。
        mode: 运行模式。``player``(默认)=按 ``DEV_ONLY_TOOLS`` 名单隐藏维护类
            工具;``dev``=全量暴露。由启动参数决定,进程级状态(切换需重启+客户端重连)。

    Returns:
        注册好工具的 ``MCPServer`` 实例。

    Raises:
        ValueError: ``mode`` 不在合法值内(fail-fast,不静默回退玩家)。
    """
    if mode not in (MCP_MODE_PLAYER, MCP_MODE_DEV):
        raise ValueError(f"未知 MCP 运行模式: {mode}(合法值: {MCP_MODE_PLAYER} / {MCP_MODE_DEV})")
    # mcp 2.0:无状态模式不再是构造参数,改在 streamable_http_app(stateless_http=True)
    # 处开启(server.py create_app),动机见该处注释。
    mcp = MCPServer(name)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="检查游戏窗口"))
    def check_game_window() -> WindowStatusOut:
        """检查星穹铁道游戏窗口状态。观察类(只读:不截图,不点击,不按键;只有一种情况例外:游戏窗口处于最小化时,这次查询可能把它恢复成正常大小,并且可能把它带到最前面、抢走焦点)。

        Returns:
            win_title: 本工具找游戏窗口时用的窗口标题,也就是配置里预期的游戏窗口标题。配置里开了「自定义窗口标题」就是自定义的那个,没开就是游戏文本语言对应的官方窗口标题。它不是从游戏窗口上读来的。所以游戏没开时它照样有值,不能拿它判断游戏是否在跑、窗口是否存在。
            is_win_valid: 游戏窗口是否存在,也就是有没有找到标题和 win_title 一样的窗口。判断游戏是否在跑、窗口是否存在,看这一个字段。为 true 表示找到了,而且这个窗口还开着。为 false 表示没找到:游戏没开、已经关了,或者开着的游戏窗口标题和 win_title 对不上。它只说明窗口存在,不说明游戏已经加载完或者已经登录,也不说明游戏现在停在哪个画面。要知道停在哪个画面,用 analyze_screen。
            is_win_active: 游戏窗口现在是不是最前面的那个窗口,也就是正在接收键盘输入的那个窗口。为 false 有两种情况,要结合 is_win_valid 才能分清。is_win_valid 也是 false 时,游戏窗口不存在,谈不上在不在最前面。is_win_valid 是 true 时,游戏窗口存在,但最前面的是别的窗口。
            is_win_scale: 游戏窗口的大小是不是标准大小,看的是下面 width、height 的值。正好是 1920×1080 时为 false,否则为 true。不是标准大小也不影响截图和操作坐标,不用换算(坐标系的约定见 analyze_screen 的说明)。另外,width 和 height 是 null 时,说明这次没有读到窗口的大小,这时的 false 不代表窗口是标准大小。
            下面四个字段 x、y、width、height 说的都是同一块区域:游戏窗口里显示游戏画面的那一块,不含窗口的标题栏和边框。x、y 是这块区域左上角在电脑屏幕上的位置,width、height 是这块区域的大小,单位都是像素。它们不是游戏画面里的坐标,不在统一的 1920×1080 坐标系里。四个字段同时为 null,表示这次没有读到这块区域的位置和大小,有两种情况。① 游戏窗口不存在。② 游戏窗口存在,但这次没读到它的位置和大小;遇到这种情况,过一会儿再查。
            x: 这块区域的左上角在电脑屏幕上的横向位置。
            y: 这块区域的左上角在电脑屏幕上的纵向位置。
            width: 这块区域的宽度。
            height: 这块区域的高度。
        """
        return WindowStatusOut.from_backend(backend.check_window())

    @mcp.tool(annotations=ToolAnnotations(title="分析游戏画面"))  # 操作类:缺省会移鼠标光标、会写对局状态
    def analyze_screen(
        screenshot: Annotated[str | None, Field(description="不传或传 null:实时截当前游戏画面来识别,需要游戏开着;传图片路径(绝对路径或项目根下的相对路径,png/webp 等后缀都可以,测试仓归档的 webp 图直接传路径就能识别,不用先转 png):读这张图来识别,不需要游戏开着;只传一个名字(不带路径):读项目目录下 .debug/images/<名字>.png,没有再找 <名字>.webp。传图识别时不存调试用的截图、不把读到的内容记进对局状态、也不再截当前游戏画面;extras 里是这张图上读到的值,不是当前游戏画面上的值")] = None,
        save_image: Annotated[bool, Field(description="不传或传 false:不存截图,screenshot_path 是 null;传 true:把这次识别用的那张截图存成图片,路径在 screenshot_path 里,可以按路径读图、和识别结果对照。只在实时截图(screenshot 不传)时有效,传图识别时不起作用")] = False,
        include_ocr: Annotated[bool, Field(description="不传或传 false:ocr_texts 是空列表;传 true:ocr_texts 里返回画面上识别到的全部文字和各自的位置,不区分是不是已经算在某个建档区域里。要读建档区域以外的文字时才开")] = False,
        move_mouse: Annotated[bool, Field(description="不传或传 true:实时截图前,先把鼠标光标移到画面左下角显示 UID 的位置再截图,因为鼠标停在某处会挡住那一块的识别;传 false:不动鼠标,就地截图,要读鼠标停在上面才出现的浮层内容时传 false,鼠标一移浮层就消失。只在实时截图(screenshot 不传)时有效,传图识别时不起作用")] = True,
    ) -> AnalyzeScreenOut:
        """基于已建档的画面信息(screen_info)，通过 OCR 和图像算法识别画面内容。操作类(会控制游戏:认出的画面登记了画面观察器(读一个画面、把读到的内容记进对局状态的程序)时，读到的内容写进对局状态)。

        画面坐标的约定,其他工具的说明不再重复,都按这里算:游戏截图统一成 1920×1080;本服务里和游戏画面有关的坐标、位置框,没有特别说明的都在这个坐标系里,不随游戏窗口的实际大小变,不用换算,有特别说明的按那个说明算;位置框(矩形)写成四个数,顺序是左、上、右、下,也就是 (x1, y1, x2, y2);货币战争里按位置编号的读数和参数都叫 slot,从 1 开始数,读到的 slot 直接填给动作参数,不用加一减一;读数里叫 cx、cy 的,是那个元素的点击点,也是这个坐标系里的坐标。只有 screenshot 传了图让它识别时返回的坐标不是这样(pc_rect 和读数里的 cx、cy):它们是这张图自己的像素坐标,图不是 1920×1080 时不能直接拿去点击,见最后一段。
        未建档的内容不在返回里，要用大模型读图补全;要用本工具的精准坐标，不要用大模型目测。
        运行被停止后到下次运行开始前，实时截图挪鼠标那步会被拦下报错:把 move_mouse 传 false 就能照常识别;传图不受影响。

        Returns:
            is_precise 为 true 的项即认出画面(下称「精准命中」)，一项都没有即没认出;实时截图和传图字段一样，只有最后一段三处含义不同。
            screens: 对已建档画面的匹配结果:精准命中只有 1 项;没认出时是候选，按命中区域数从多到少排，排第一不代表就在这个画面;都未命中时是空列表。每项有:
                screen_name: 画面名，同建档;可拿它调 get_screen_detail。
                is_precise: 是否精准命中。true=画面独有的标志区域全命中、已确认;false=只是候选，看图确认在哪个画面。
                areas: 这一帧命中的区域(没有某区域不等于没建档);没认出画面时是候选命中，不能拿它的坐标去点击。每项有:
                    area_name: 区域名，含义建档时确认过，按名字理解这块画面是什么。
                    pc_rect: 这次实际命中的位置框，四个数按左、上、右、下排，不是建档配置的框:文字区域是识别到的文字框，图标区域是匹配到的位置(1920×1080)。
                    matched_text: 文字区域是这次识别出的文字，可能有误差;图标区域没有文字，为 null 不是没识别到。
                    match_target: 建档时该区域要匹配的目标:文字区域=期望文字，图标区域=模板 id。
            ocr_texts: 画面上识别到的全部文字，未经建档确认，语义要结合画面和建档区域判断;只有 include_ocr=true 才返回，空列表不表示画面上没有字。每项有:
                text: 识别出的一条文字，可能有识别误差。
                pc_rect: 这条文字的位置框，口径同 areas 的 pc_rect。
            只有实时截图且 save_image 为 true 时才有内容，其余都是 null:
                screenshot_path: 这次识别用那张截图的存盘路径，可读图对照;左下角 UID 一小块被故意涂灰。
            只有精准命中时才有内容。没认出画面时，extras、extras_doc、state_sync 都是 null，pc_alt 是 false:
                extras: 认出画面额外读出的读数，键随画面变，意思看 extras_doc。读数里的 null 表示这一帧没读到(不是 0、空表、空字符串,也不是没有),数字、列表、名字、判断「在不在」的量都是这样;少数键不在场时也是 null,看字段说明。要用就自己看图,或过一会儿重读一次。空表、false、空字符串是读到了才给,但有的键会混着漏读,拿不准就看图;每个键混不混,看和读数一起返回的字段说明(extras_doc);缺键不一定是漏读(不在识别范围);extras 本身为 null=画面没登记读数程序、或登记了这次没交回(extras_doc 有值即后者)，不是错。
                extras_doc: extras 各键的说明，一行一个键;画面没登记读数程序时为 null。
                pc_alt: 点击这个画面前要不要按住 Alt 解锁鼠标光标。true 时调 click_game 必须也传 true，否则点击落空;没认出画面时恒 false，不代表不用解锁。
                state_sync: 这一帧读屏有没有记进对局状态(一条龙给正在打的这一局记的内容，识别读数、做过的动作都记在内，后续动作靠它检查)、哪几格认不出、哪几排没记;画面没登记画面观察器时为 null。其中:
                    written: 对局状态里的内容能不能当这帧的结果用。true=读到的已记进对局状态，可照它做动作(认不出的格子记成未知，也算 true);false=一帧都没记，不要照它做动作。
                    reason: written=false 的原因，照它说的做;true 时是 null。说「没有对局上下文，先调 CwMatchContextBegin」:先调一次它再读屏(这一帧读数仍在 extras，可先看);说没读到、没读全、没读出的(末尾说没有东西要写的除外):再读一次屏，一直读不到就自己看图;说没建档:再读也没用，要补建档;说读数不写进对局状态、或没有东西要写:不是错，照 extras 往下做;其余照文字说的做。带候选名单的画面不再回「对不上名单」:名单已逐格写进对局状态，回执的 unknown_slots.options 列了认不出的格号——重读一次;一直认不出就自己看图，确认那张卡是什么后带强制参数动作(投资环境、投资策略、武装箱、星徽秘典、主角光环五屏均已落地)。
                    unknown_slots: 这一帧认不出的格子号和没记的排;备战画面给三键 bench(备战席)、front(前排)、back(后排)，恒在，格子号从 1 数起:备战席 1-9、前排 1-4、后排到这帧格数。空列表=这排没有认不出的;null=这排没记，对局状态里还是上一次的值，不要当空位。商店开着的那帧(画面是货币战争-备战-开商店)front、back 恒是 null:那一帧这两排被商店面板挡住没读，不是场上空了两格。带候选名单的画面(投资环境、投资策略、武装箱、星徽秘典、主角光环)多一个 options 键 = 名单里认不出的卡位(1 基，从左数)，没有认不出是空列表，这一帧名单没写才是 null(五屏均已落地)。written=false 时这些键都是 null，认不出的格子看 extras 的 kind。格子记成未知:占位不算角色，对它卖、拖、穿装备、开件等动作会被拒，报错写「是未知格」;候选名单认不出的格，选它的动作同样默认被拒(报错写「认不出」)。处理:被拒后隔十几秒再读(同一格至少隔 10 秒才再认，刚被拒十秒内重读还是未知)，认出来照常操作;一直认不出就照剩下的角色继续打，告知使用者哪几格认不出;确定那格是什么的可带强制参数执行——多数画面是 force_unknown=true，主角光环画面是 force_card_unknown=true(卖出收入这类账不记，以下次读屏为准;选卡类选了什么不会补记账，状态文案写明后果)。
            传图时(screenshot 传了路径或纯名字)三处和实时截图含义不同:
                pc_rect: areas 和 ocr_texts 里的 pc_rect 是这张图自己的像素坐标，不在 1920×1080 坐标系(图正好 1920×1080 时相同)。
                extras: 是这张图上读到的值;靠对局状态的键为 null;认不出的格子直接按认不出给，不读一帧复核。
                state_sync: 照样返回，但 written 恒为 false，reason 恒是「传的是历史图，只读不写对局状态」;unknown_slots 为 null，或三键都是 null。
        """
        return AnalyzeScreenOut.from_backend(backend.analyze(
            screenshot=screenshot, save_image=save_image, include_ocr=include_ocr,
            move_mouse=move_mouse))

    @mcp.tool(annotations=ToolAnnotations(title="录屏(dev)"))  # 操作类:写视频文件、另起 ffmpeg 进程
    def record_screen(
        mode: Annotated[str, Field(description="录屏怎么进行,三种取值。fixed(不传时的默认值):录满 duration 秒后自己停下,这次调用等录完才返回;start:在后台开始录,本工具等约 2.5 秒、确认 ffmpeg 没有马上退出后返回,之后用 stop 来停;stop:停掉最近一次 start 开的那路后台录屏")] = 'fixed',
        duration: Annotated[float, Field(description="mode 为 fixed 时录多少秒;不传是 10。别的 mode 不用它")] = 10.0,
        out_name: Annotated[str, Field(description="视频文件的名字,不带路径,文件存在项目目录的 .debug/record/ 下;不传是 rec。不以 .mp4 结尾时自动补上 .mp4(传 a.mkv 得到的是 a.mkv.mp4)。名字不带时间,同名文件会被直接覆盖、不询问;要留住上一段录屏就换一个名字")] = 'rec',
        fps: Annotated[int, Field(description="每秒录多少帧;不传是 30")] = 30,
        capture: Annotated[str, Field(description="录哪一块,默认 window:只录游戏窗口。开录前会去找游戏窗口:游戏窗口正处在最小化时,会把它恢复成正常大小,可能把它带到最前面、抢走焦点;找不到游戏窗口时(游戏没开、窗口还没出来),会改成录整个桌面,返回结果里看不出来录的是哪一个。desktop:录整个桌面")] = 'window',
        bitrate: Annotated[str, Field(description="视频的目标码率,也就是每秒视频数据的目标大小,如 6M;不传是 6M")] = '6M',
    ) -> RecordScreenOut:
        """录屏(只有本服务以开发者模式启动时才有这个工具)。操作类(会另起一个叫 ffmpeg 的程序,把画面录成视频文件,写进项目目录 .debug/record/ 下;mode 为 start 时它留在后台继续录,之后用 mode 为 stop 停)。它不动鼠标键盘;不占单跑道,可以和正在运行的一条龙、独立应用或单个 operation 同时用;但本工具的调用同一时间只处理一个,前一个还没返回时下一个要等。用之前本机要找得到 ffmpeg 程序:装了开发依赖 imageio-ffmpeg 就自带,否则要自己把 ffmpeg 加进 PATH。

        典型流程:mode='start' 开录 → 跑 bot → mode='stop' 收尾;start 用 fragmented mp4,中途被 kill 也安全可播。

        Returns:
            path: 录出来的视频文件的绝对路径,在项目目录 .debug/record/ 下,文件名就是 out_name(不以 .mp4 结尾时补上)。名字不带时间、也不自动换:out_name 相同就写进同一个文件,原来的同名文件被直接覆盖、不询问,要留住上一段录屏就换一个名字。含义随 mode 变:fixed=录好的完整视频;start=正在写入、还没收尾的文件;stop=最近一次 start 返回的那个路径,已停止写入。
            encoder: 这次录屏用的视频编码器,两种:h264_nvenc 是 NVIDIA 显卡的硬件编码;libx264 不依赖显卡,本机 h264_nvenc 用不了时自动改用。fixed 和 start 时有值,stop 时为 null。
            action: fixed=已经录满 duration 秒,ffmpeg 自己停下了;started=ffmpeg 已经在后台录(只保证启动后头 2.5 秒没有退出,之后它自己退出本工具不会知道);stopped=停止已经做过(只说明找到一路后台录屏并做了停止,不说明这一路从头到尾正常录:ffmpeg 在 start 返回之后自己退出的话,stop 不检查它还在不在,照样返回 stopped,不报错)。
            pid: 后台录屏的 ffmpeg 进程号。start 时是正在录的那一路,之后 mode 为 stop 停的就是它;本工具同一时间只记一路,还没 stop 就又 start 的话改记新的一路,旧进程不会被停、之后也 stop 不到(本服务重启后同样 stop 不到,再调 stop 会报没有正在进行的录屏;要确认它还在不在、或要结束它,拿这个进程号去查)。fixed 和 stop 时为 null。
            returncode: ffmpeg 进程的退出码。fixed 时恒为 0(ffmpeg 退出码不是 0、或启动后过了 duration 加 10 秒还没退出,本工具都直接报错,不会返回结果);start 时为 null(还在录);stop 时是被停那一路的退出码:被本工具强行结束是 1,ffmpeg 在 stop 之前自己退出的话是它自己的退出码、可能也是 1——不要拿这个值判断录屏成没成功。
        """
        return RecordScreenOut.from_backend(
            backend.record_screen(mode, duration, out_name, fps, capture, bitrate))

    @mcp.tool(annotations=ToolAnnotations(title="增改画面区域"))  # 操作类:改 screen_info(写 yml + reload)
    def upsert_screen_area(
        screen_name: Annotated[str, Field(description="要新增或更新区域的那个画面,填画面名,和 list_screen_names 列出的画面名一字不差")],
        area_name: Annotated[str, Field(description="区域的名字。这个画面里已有同名的区域,就把那个区域整个替换;没有,就新加一个。同名指一字不差,只在这个画面的区域里找,别的画面里有同名区域不算")],
        pc_rect: Annotated[list[int], Field(description="区域的位置框,写成 [左, 上, 右, 下] 四个数,在统一的 1920×1080 坐标系里。必须是 4 个整数:左和上不小于 0,右不大于 1920,下不大于 1080,并且右大于左、下大于上;不满足会报错。按图标模板比对的区域,位置框建议比图标图片每边各大 10 像素")],
        text: Annotated[str, Field(description="文字区域的期望文字:程序在这个区域的位置框里识别文字,识别出的文字和期望文字对得上,这个区域才算找到,对的时候不分大小写。写游戏画面上显示的原话,用中文写;游戏的文本语言不是中文时,程序会按翻译表自动转换,不用自己翻译。不传或传空字符串:这个区域不是文字区域。它和 template_id 只传其中一个;两个都传时按文字区域处理,template_id 不起作用")] = '',
        lcs_percent: Annotated[float, Field(description="文字区域的相似度,是 0 到 1 的数;不传是 0.5。识别出的文字里,按先后顺序能和期望文字对上的字,占到期望文字字数的比例不低于它,这个区域才算找到。越大越严")] = 0.5,
        template_sub_dir: Annotated[str, Field(description="图标模板所在的分类文件夹,也就是项目目录 assets/template 下第一层文件夹的名字;不传或传空字符串表示模板不在分类文件夹里。只在传了 template_id 时有用")] = '',
        template_id: Annotated[str, Field(description="图标模板的名字,也就是 assets/template/<分类文件夹>/ 下面那个模板文件夹的名字。传了它,这个区域就是图标区域:程序拿模板图片在位置框里比对,比得上才算找到。模板必须已经存在,不存在会报错。不传或传空字符串:这个区域不是图标区域;这时如果也没传 text,这个区域只用来定位")] = '',
        template_match_threshold: Annotated[float, Field(description="图标区域的阈值,是 0 到 1 的数;不传是 0.7。模板图片和位置框里那一块画面的像的程度不低于它,这个区域才算找到。越大越严")] = 0.7,
        color_range: Annotated[list[list[int]] | None, Field(description="文字区域的颜色范围,写成 [[下界], [上界]]:两个列表各三个 0 到 255 的数,依次是红、绿、蓝;下界不能高于上界。设了它,识别文字之前先按颜色筛一遍,只有颜色落在范围内的部分参与识别。不传或传 null:不按颜色筛")] = None,
        goto_list: Annotated[list[str] | None, Field(description="这个区域的跳转清单,就是点了这个区域之后可能会来到的画面的画面名。每一项都要是已经建档的画面名,和 list_screen_names 列出的画面名一字不差,不然会报错。goto_screen 工具靠它算路:从现在的画面到目标画面,该依次点哪几个区域。一条龙里按跳转找路的步骤用的也是它。不传或传 null:这个区域没有登记跳转")] = None,
        id_mark: Annotated[bool, Field(description="这个区域是不是标志区域。标志区域是判断现在是不是这个画面的依据:一个画面的标志区域至少要有一个,并且全部在画面上找到,这个画面才算被认出。不传或传 false:不是标志区域,不参与判断画面。传 true:是标志区域;它得认得出来才起作用,文字区域要同时传 text,图标区域要同时传 template_id")] = False,
        gamepad_key: Annotated[str | None, Field(description="后台模式下,一条龙点这个区域时用来代替鼠标点击的手柄动作名。现在用不上:一条龙现在不跑后台模式。不传或传 null:不用手柄")] = None,
    ) -> AreaMutationOut:
        """按 area_name 在指定画面里新增或更新一个区域。操作类(会改画面建档。画面建档是记着每个画面有哪些区域、各怎么识别的配置)。这个工具把区域写进指定画面的建档文件,写完后本服务立即重新加载,下一次 analyze_screen 就按新的建档识别。它不动鼠标键盘,不操作游戏。不需要游戏在线。

        画面里已有同名区域时,整个替换成这次传的设置:没传的参数按默认值写,不是只改传了的参数。想保住原来区域的其他设置,调用时把那些参数一起传进来。没有同名区域时,就是新增一个区域。同名指区域名一字不差,只在这个画面的区域里找,别的画面里有同名区域不算。

        pc_alt 是画面级属性(create_screen 设置),区域不单独设。
        写档互斥:已有写档请求进行中时本请求立即失败并提示等待重试(非排队),
        收到拒绝就稍后重试,不要并发提交写档请求。

        Returns:
            screen_name: 这次改的画面的名字,和传入的 screen_name 一样。
            area_name: 这次新增或更新的区域的名字,和传入的 area_name 一样。
            action: 这次实际做的是哪一种,只有两种取值。updated: 这个画面里原来就有同名的区域,这次把它整个替换了。inserted: 这个画面里原来没有同名的区域,这次新加了一个。
            area_count: 改完以后这个画面里一共有多少个区域,只数这一个画面。action 是 updated 时,它和调用前一样。action 是 inserted 时,它比调用前多 1。
        """
        return AreaMutationOut.from_backend(backend.upsert_screen_area(
            screen_name, area_name, pc_rect, text, lcs_percent,
            template_sub_dir, template_id, template_match_threshold,
            color_range, goto_list, id_mark, gamepad_key,
        ))

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True, title="删除画面区域"))  # 操作类+不可逆:删 screen_info area
    def delete_screen_area(
        screen_name: Annotated[str, Field(description="要删的区域在哪个画面里,填画面名,和 list_screen_names 列出的画面名一字不差")],
        area_name: Annotated[str, Field(description="要删的区域的名字,和 get_screen_detail 返回里的区域名一字不差;只在这个画面的区域里找")],
    ) -> AreaMutationOut:
        """按 area_name 删除指定画面里的一个区域。操作类(会改画面建档,删掉后不能撤销。画面建档是记着每个画面有哪些区域、各怎么识别的配置)。这个工具把这个区域从指定画面的建档文件里删掉,写完后本服务立即重新加载,下一次 analyze_screen 就按新的建档识别。它不动鼠标键盘,不操作游戏。不需要游戏在线。

        本工具不检查这个区域还在不在被用。下面两种后果删之前要自己确认,从返回值里看不出来。
        标志区域:建档里 id_mark 为 true 的区域叫标志区域,判断现在是不是这个画面,看的就是它。
        一个画面的标志区域至少要有一个,并且全部在画面上找到,这个画面才算被认出。
        analyze_screen、goto_screen 和一条龙里的各个流程(operation)判断当前画面,用的都是
        这条规则。删掉画面最后一个标志区域后,这个画面就认不出了:analyze_screen 只在它别的
        区域有命中时,把它列进候选;goto_screen 和那些流程同样认不出它。
        跳转边:区域的跳转清单(goto_list)里每一项是一条跳转边,记的是点了这个区域会到哪个
        画面。区域删掉,从它出发的跳转边也跟着删掉。原来只能走这条边才能到的目标画面,
        goto_screen 会报无路径;有别的路可绕的,照常能到。
        删之前想确认这个区域是不是标志区域、带不带跳转清单,用 get_screen_detail 查这个画面。

        写档互斥:已有写档请求进行中时本请求立即失败并提示等待重试(非排队),
        收到拒绝就稍后重试,不要并发提交写档请求。

        Returns:
            screen_name: 这次删的区域所在的画面,名字和传入的 screen_name 一样。
            area_name: 这次删掉的区域的名字,和传入的 area_name 一样。
            action: 这次实际做的是哪一种,只有一种取值。deleted: 这个画面里找到了这个区域,已经把它删掉,并且已经写进了建档文件。
            area_count: 删完以后这个画面里还剩多少个区域,只数这一个画面。它比调用前少 1。它是 0 时,表示这个画面里已经没有区域了,但画面本身还在;这时的画面没有标志区域,analyze_screen 既认不出它,也不会把它列进候选。要把画面也删掉,用 delete_screen。
        """
        return AreaMutationOut.from_backend(backend.delete_screen_area(screen_name, area_name))

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True, title="删除画面"))  # 操作类+不可逆:删整个 screen_info
    def delete_screen(
        screen_name: Annotated[str, Field(description="要删的画面的名字,和 list_screen_names 列出的画面名一字不差(如 邮件)")],
    ) -> ScreenDeleteOut:
        """按画面名删除整个画面,连同它的全部区域。操作类(会改画面建档,删掉后不能撤销。画面建档是记着每个画面有哪些区域、各怎么识别的配置)。这个工具把这个画面的建档文件整个删掉,写完后本服务立即重新加载,下一次 analyze_screen 就按新的建档识别,不会再认出这个画面。它不动鼠标键盘,不操作游戏。不需要游戏在线。

        被其他画面的跳转边(goto_list)指向时会拒绝并列出引用方(画面名.区域名):
        先用 upsert_screen_area 改掉那些区域的跳转清单(goto_list),再来删除。
        只想删画面里的一个区域用 delete_screen_area。

        本工具只删画面建档本身。下面两样东西不动:
        图标模板图片:建档里的图标区域靠它来认画面上的图标。这个画面的区域用到的图标模板图片不删。
        它们放在 assets/template 下,按目录分类,不按画面分,同一个模板别的画面可能也在用。
        流程里的画面名:流程(operation)的代码里写着这个画面名的地方不改。画面删掉后,这些流程再按
        这个名字找画面或它的区域会找不到,运行到那里就失败。别的画面的跳转边指向这个画面时,本工具
        会拒绝(上一段);流程代码里写着这个画面名,本工具不检查。
        删之前先到 src/sr_od 的流程代码里搜这个画面名,确认没有流程还在用它。

        写档互斥:已有写档请求进行中时本请求立即失败并提示等待重试(非排队),
        收到拒绝就稍后重试,不要并发提交写档请求。

        Returns:
            screen_id: 被删掉的画面的 ID,和 screen_name 说的是同一个画面。这个画面的建档文件就是拿它当文件名的。别的工具找画面用的是画面名,不是这个 ID。
            screen_name: 这次删掉的画面的名字,和传入的 screen_name 一样。
            removed_area_count: 随画面一起删掉的区域有几个,也就是这个画面删之前一共有多少个区域。它是 0 时,表示这个画面删之前就没有区域,不表示画面没删掉。
        """
        return ScreenDeleteOut.from_backend(backend.delete_screen(screen_name))

    @mcp.tool(annotations=ToolAnnotations(title="新建画面"))  # 操作类:建新 screen_info(写 yml + reload)
    def create_screen(
        screen_id: Annotated[str, Field(description="新画面的 ID。建档文件拿它当文件名,所以只用英文小写、数字和下划线(如 currency_war_lobby)。不能为空,也不能和已有画面的 ID 相同")],
        screen_name: Annotated[str, Field(description="新画面的画面名,之后别的工具找这个画面都用它(如 货币战争-大厅)。不能为空,也不能和已有画面的画面名相同;别的工具要一字不差地填它,所以首尾不要带空格")],
        app_id: Annotated[str, Field(description="这个画面属于哪个应用,填应用的 ID。不传或传空字符串:任何时候都拿这个画面来认画面。填了:平时和所属的应用运行时都拿它来认;只有别的应用在运行、并且那个应用自己也带着填了所属应用的画面时,不拿它来认")] = '',
        pc_alt: Annotated[bool, Field(description="在这个画面上点击,要不要先按住 Alt 键解锁鼠标光标。不传或传 false:不用按。传 true:要先按住 Alt,analyze_screen 认出这个画面后返回的 pc_alt 就是 true,调 click_game 时要把 pc_alt 也传 true。这是整个画面共用的一个设置,不按区域区分")] = False,
    ) -> ScreenCreateOut:
        """创建一个新画面。操作类(会改画面建档。画面建档是记着每个画面有哪些区域、各怎么识别的配置)。这个工具给这个新画面新建一份建档文件,画面里还没有任何区域;写完后本服务立即重新加载。它不动鼠标键盘,不操作游戏。不需要游戏在线。

        screen_id 不与既有冲突,screen_name 唯一;创建后用 upsert_screen_area 加区域。

        新建出来的画面 analyze_screen 现在认不出,要等加上标志区域以后才认得出。
        标志区域:建档里 id_mark 为 true 的区域叫标志区域,判断现在是不是这个画面,看的就是它。
        一个画面的标志区域至少要有一个,并且全部在画面上找到,这个画面才算被认出。
        所以加区域时,至少给一个区域把 id_mark 设为 true(调用 upsert_screen_area 时 id_mark 传 true)。
        标志区域还得能认出来:它是文字区域时要写了期望文字,是图标区域时要填了图标模板。
        只标了 id_mark、这两样都没有的区域,判断画面时不看它。

        写档互斥:已有写档请求进行中时本请求立即失败并提示等待重试(非排队),
        收到拒绝就稍后重试,不要并发提交写档请求。

        Returns:
            screen_id: 这次新建的画面的 ID,和传入的 screen_id 一样。这个画面的建档文件就是拿它当文件名的。别的工具找画面用的是画面名,不是这个 ID。
            screen_name: 这次新建的画面的名字,和传入的 screen_name 一样。之后往这个画面里加区域(upsert_screen_area)、查这个画面的建档(get_screen_detail)、删这个画面(delete_screen),传的都是这个名字。
        """
        return ScreenCreateOut.from_backend(backend.create_screen(screen_id, screen_name, app_id, pc_alt))

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="列出画面名"))
    def list_screen_names() -> ScreenNamesOut:
        """列出全部已建档画面的画面名。观察类(只读:只看本服务内存里已经加载的画面建档,不读游戏画面,不动鼠标键盘,不操作游戏,不改任何文件;不需要游戏在线)。

        画面建档是记着每个画面有哪些区域、各怎么识别的配置。
        别的工具因为画面名填错而报错时,用这个工具查准确的写法。
        想知道某个画面里有哪些区域,用 get_screen_detail 查。
        标志区域:建档里 id_mark 为 true 的区域叫标志区域,判断现在是不是某个画面,看的就是它。

        Returns:
            screen_names: 全部已建档画面的画面名,按字符编码排过序。调用 get_screen_detail、goto_screen、upsert_screen_area、delete_screen_area、delete_screen 时,画面名参数原样填这里的一个,一字不差。create_screen 新建的画面、delete_screen 删掉的画面,这里立刻跟着变。清单里有某个画面,不代表 analyze_screen 现在认得出它,有两种情况。一种情况是这个画面没有能认出来的标志区域:一个标志区域都没有,或者标志区域只标了 id_mark、既没写期望文字也没填图标模板。刚用 create_screen 新建出来的画面就是这种。另一种情况是这个画面在建档里登记了所属的应用,也就是填了 app_id。有别的应用在运行、并且那个应用自己也带了画面的时候,analyze_screen 不拿它来认。空列表表示本服务没有加载到任何画面建档。正常不会这样,原因看本服务的运行日志(.log/mcp_server.log)。
        """
        return ScreenNamesOut(screen_names=backend.list_screen_names())

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="读取画面档全集"))
    def get_screen_detail(
        screen_name: Annotated[str, Field(description="要查的画面的名字,和 list_screen_names 列出的画面名一字不差(如 邮件)")],
    ) -> str:
        """按画面名读取一个画面的建档全集(全部区域,含跳转清单;和从这个画面能走到哪些画面)。观察类(只读:只看内存里已加载的画面建档,不读游戏画面,不动鼠标键盘,不改任何文件;不需要游戏在线)。
        画面建档=记着每个画面有哪些区域、各怎么识别的配置;analyze_screen 只返回这一帧命中的区域,本工具返回全集,用于核对建档、查可达画面、补漏。

        Returns:
            一段 markdown 文字:第一行标题(行首「#」),接着几行画面信息,最后每区域一行,画面信息行和区域行行首都是「-」(markdown 排版,不属于内容);画面名找不到时直接报错,报错文字里带可用画面名示例。
            标题行: 「画面档:」后面是画面名,「·」后面是区域个数。个数是 0 时没有区域行,只有一行「(这个画面还没有任何区域)」。
            pc_alt: 画面信息坐标行末尾有「本画面 pc_alt=true」才有;没写=这个画面点击不用按 Alt。
            能走到的画面: 括号里是共几个,后面是画面名,可当 goto_screen 的目标;没有这一行=走不到任何画面。
            区域行: 每个区域一行,顺序和建档一致。每行有:
                区域名: 冒号前、不含行首「- 」的部分。画面内不重名,别的画面可有同名,指明区域要画面名+区域名。
                id_mark: 带「id_mark」的行是标志区域;识别方式写「纯定位」的带了也不算,整个画面没有能算的标志区域时 analyze_screen 认不出它。
                识别方式: 区域名或 id_mark 后、到「区域[」前的一段,三种:「OCR 找」=文字区域,期望文字是后面引号里的全部文字(可含逗号引号);「模板比对」=图标区域,后面是模板路径(斜杠前=子目录);「纯定位」=无文字无模板。
                相似度: 期望文字后括号里的数:识别文字与期望按序对上的比例不低于它才算找到,越大越严。
                阈值: 图标模板后括号里的数:模板与画面那块的相似程度不低于它才算找到,越大越严。
                位置框: 「区域[左,上,右,下]」是建档划定的查找范围;不是实际找到的位置,实际的看 analyze_screen 的 pc_rect。
                中心: 「中心(x,y)」是位置框正中;一条龙和 goto_screen 点文字、图标区域点实际找到的中心,只有纯定位才点位置框正中。
                点击后: 行末「点击后→」后是跳转清单(goto_list),「、」隔开的画面名=点了可能来到这些画面;没写=没登记跳转,goto_screen 找路用不到。清单可含本画面名,不算进「能走到的画面」。
            各项对应 upsert_screen_area 的参数:区域名=area_name,id_mark=id_mark,位置框=pc_rect,期望文字=text,相似度=lcs_percent,模板=template_sub_dir 和 template_id,阈值=template_match_threshold,点击后=goto_list。
            下面这些设置返回文字里没有,没看到不等于没设置:
                颜色范围: 文字区域可设的颜色筛选;两个文字区域只差它时,返回行上看不出。照返回文字改这类区域时不传 color_range,原值会被清掉。
                手柄按键: 区域可设的手柄动作名,后台模式一条龙点它时代替鼠标点击(现在用不上)。照返回文字改区域时不传 gamepad_key,原值会被清掉。
                画面所属的应用: 填了的画面,有别的应用在运行、且那个应用自己也带画面时,analyze_screen 不拿它来认。
                画面 ID: 画面的建档文件名;别的工具找画面用的是画面名,不是它。
        """
        return render_screen_detail(backend.get_screen_detail(screen_name))

    @mcp.tool(annotations=ToolAnnotations(title="按路由导航画面"))  # 操作类:实际点击游戏
    def goto_screen(
        target_screen_name: Annotated[str, Field(description="要去的画面的名字,和 list_screen_names 列出的画面名一字不差(如 邮件)")],
        max_steps: Annotated[int, Field(description="这次调用最多点几次,点满这个次数还没到目标画面就停下;不传是 10,可以填 1 到 30。用来防止在几个画面之间来回打转时一直点下去", ge=1, le=30)] = 10,
    ) -> GotoScreenOut:
        """沿画面建档里登记的跳转边(跳转边是一条记录,写着在哪个画面点哪个区域会到哪个画面)自动导航到目标画面。操作类(会控制游戏:每一步先截一张图认出当前画面,再点这个画面上的一个区域,一次调用最多点 max_steps 次;点击前不把游戏窗口切到最前面)。需游戏窗口就绪。

        跳转边如实记录(含不可逆/消耗类出口),本工具不做安全过滤,路径安全由
        调用方负责。每一步认不出当前画面时(多为转场动画未完)会等约 1 秒后重采,
        最多 3 次,仍认不出才中断。

        Returns:
            arrived: 有没有到达目标画面。为 true 时,最后一次认出来的画面就是目标画面,一次都没点也算到达,这时 steps 是空列表。为 false 时是中途停下,不是出错:停在哪、为什么停看 current_screen、steps 和 reason,下一步照 reason 里说的做。
            current_screen: 这次调用最后一次认出的画面名。arrived 为 true 时就是目标画面的画面名。停下时,它是停下那一刻所在的画面,例外有两个。一个是原因说超过了 max_steps:这时它是最后那一步点击之前认出的画面,点完之后没有再认,所以比实际所在的画面慢一步,实际到了哪里用 analyze_screen 认一次。另一个是为 null:这时最后那一张截图没截到,或者截到了但认不出画面;为 null 不表示这次调用什么都没做,之前点过的步骤照样在 steps 里。
            steps: 这次调用实际点过的步骤,按点击的先后排,点了几次就有几行。每行是一段文字,从左到右写着三样:点之前认出的画面名、点过的区域名、去向画面名。去向画面名是建档里登记的「点了这个区域会到的画面」,不是点击之后认出来的结果。空列表表示一次都没点:要么一认出来就已经在目标画面,要么还没点就停下了。
            reason: 停下的原因,是一句文字,文字随原因变,照它说的做。arrived 为 true 时是 null,为 false 时才有。下面几类原因光看文字容易读错。说路由图中没有路径的,是从当前画面到目标画面,建档里没有登记路,再调用还是这样:要给出发的那个画面里的区域补上跳转清单(goto_list),别改用 click_game 去试坐标。说点击失败的,是点击没有发出去,原因和 click_game 返回 false 相同:算出来的点击位置不在游戏画面范围内,或者这次读不到游戏窗口的位置和大小。说「超过 max_steps」的,是已经点满了 max_steps 次,每一次都发出去了,只是还没到目标,多半是在几个画面之间来回打转。说「运行已被停机中断」的,是有运行在跑着的时候被停止了(stop_run 发的停止信号,或者运行自带的自动停机检查,都算),从那一刻起本工具的点击就被拦下,被拦的那一步不在 steps 里。这个拦截不看运行退没退出来:它一直留到下一次有运行通过本服务的 MCP 工具或 HTTP 接口开始才解除(一条龙、独立应用、单个 operation、打开游戏都算),所以等 get_run_status 的状态不再是 running 再调用,还是这一个原因。在那之前,当前画面本来就是要去的画面时不用点击,本工具照常返回到达;要去别的画面,用 click_game、key_tap、drag 自己点过去,它们不被拦。这段时间调 analyze_screen 读画面,要把 move_mouse 传 false;按默认调用,它截图前挪鼠标光标那一步也会被拦下,同样拿不到识别结果。
        """
        return GotoScreenOut.from_backend(backend.goto_screen(target_screen_name, max_steps))

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True, title="关闭游戏"))  # 操作类+破坏性:关游戏
    def close_game() -> str:
        """关闭游戏窗口。操作类,破坏性(会关闭游戏:向游戏窗口发关闭信号,几秒内返回)。需游戏窗口就绪。

        Returns:
            一句固定的确认文字,内容是「已发送关闭游戏信号,可用 check_game_window 验证」。它只说明关闭信号已经发出,不说明游戏已经关掉:返回的时候游戏不一定已经关掉,关闭没成功时返回的也是这一句,不另外报错。要知道是不是真的关了,用 check_game_window 查,查到游戏窗口不存在才算关掉。
        """
        try:
            return backend.close_game()
        except StopRunInterrupted as e:
            # BaseException 不能裸透传(MCPServer/Starlette 只接 Exception,穿透即连接断):
            # 按名转普通异常走错误通道。防御纵深:当前调用链是窗口关闭信号(非输入
            # 动作),不经过停机守卫检查点,本分支不可达;防未来改走守卫拦截路径。
            raise RuntimeError('运行已被停机中断(守卫拦截本次操作)') from e

    @mcp.tool(annotations=ToolAnnotations(title="点击游戏坐标"))  # 操作类:操作游戏点击(非破坏)
    def click_game(
        x: float, y: float,
        press_time: Annotated[float, Field(description="鼠标左键按住多久再松开,单位是秒;不传是 0.1,这是游戏能识别的下限。传 0 是极短的点按,游戏可能不认")] = 0.1,
        pc_alt: Annotated[bool, Field(description="不传或传 false:不按 Alt,直接点;传 true:先按住 Alt 键解锁鼠标光标再点。画面锁着鼠标光标时(大世界这类画面)必须传 true,不然点击会落空;要不要传看 analyze_screen 认出这个画面后返回的 pc_alt")] = False,
    ) -> bool:
        """点击游戏窗口内的指定坐标(坐标取画面建档里要点的那个区域的位置框 pc_rect 的中心)。操作类(会控制游戏:先把游戏窗口切到最前面,再把鼠标光标移到这个坐标,按下并松开鼠标左键)。需游戏窗口就绪。

        鼠标点击用本工具;键盘按键用 key_tap;拖拽用 drag。
        运行被停止后、真正退出之前,它自己还要做的点击、按键会被拦下;本工具是手动
        操作,不被拦,照常点击。

        本工具不等待:点了界面上的东西(菜单、弹窗、进入某个画面)以后,游戏常常要播
        一段动画才换完画面。连续操作或者截图之前,自己先等大约 1 秒,不然截到的是
        切换到一半的画面。

        Returns:
            为 true 时点击已经发出:鼠标已经在这个坐标按下并松开过。它不表示游戏响应了这次点击,游戏里有没有反应要自己看画面。为 false 时没有点击,这不是报错:传的坐标不在统一的 1920×1080 坐标系的范围里,或者这次读不到游戏窗口的位置和大小。
        """
        try:
            return backend.click_game(x, y, press_time, pc_alt)
        except StopRunInterrupted as e:
            # 停机守卫异常是 BaseException,不能裸透传(MCPServer/Starlette 只接
            # Exception,穿透即 ASGI 错误 + 连接断)。手动端点在 backend 层已
            # stop_guard_exemption 豁免,本兜底是防御纵深:转普通异常走错误通道。
            raise RuntimeError('运行已被停机中断(守卫拦截本次输入)') from e

    @mcp.tool(annotations=ToolAnnotations(title="键盘按键"))  # 操作类:键盘输入(非破坏)
    def key_tap(
        key: Annotated[str, Field(description="按键名。单个字符的键直接写这个字符,如 w、a、s、d 是移动,f 是交互;其余的写键的名字,写法同 pynput 库的键盘按键名,如 esc、space、enter、方向键 up、down、left、right、功能键 f1 到 f20;小键盘数字键写 numpad_0 到 numpad_9")],
        press_time: Annotated[float, Field(description="不传或传 0:短按,按下就松开;传大于 0 的数:按住这么多秒再松开,比如要移动时长按 1 到 2 秒")] = 0.0,
    ) -> str:
        """向游戏发送键盘按键(短按/长按)。操作类(会控制游戏:先把游戏窗口切到最前面,再按下并松开传进来的那个键;press_time 大于 0 时按住那么久再松开)。需游戏窗口就绪。

        键盘按键用本工具;鼠标点击用 click_game;拖拽用 drag。
        运行被停止后、真正退出之前,它自己还要做的点击、按键会被拦下;本工具是手动
        操作,不被拦,照常按键。

        本工具不等待:按了移动键(w、a、s、d)以后,要等大约 1 秒角色才到位;按了交互键
        (f)以后,要等大约 1 到 2 秒才进入场景或对话;按了 esc 以后,要等大约 0.5 秒
        菜单才打开或关上。连续操作之前,照这些时间自己等。

        Returns:
            一句确认文字,短按时是「已按下」加键名,长按时是「已长按」加键名和按住的秒数。它只说明按键已经发出,不表示游戏收到了、游戏里有了反应;游戏里实际怎么了要自己看画面。
        """
        try:
            return backend.key_tap(key, press_time)
        except StopRunInterrupted as e:
            # 同 click_game:BaseException 按名转普通异常,防穿透 ASGI(防御纵深)。
            raise RuntimeError('运行已被停机中断(守卫拦截本次输入)') from e

    @mcp.tool(annotations=ToolAnnotations(title="鼠标拖拽"))  # 操作类:鼠标拖拽(非破坏)
    def drag(
        x1: float, y1: float, x2: float, y2: float,
        duration: Annotated[float, Field(description="从按下到松开一共拖多久,单位是秒;不传是 1.0")] = 1.0,
    ) -> str:
        """鼠标按住拖拽:从起点 (x1,y1) 拖到终点 (x2,y2)。操作类(会控制游戏:先把游戏窗口切到最前面,再把鼠标光标移到起点,按下鼠标左键,按住拖到终点后松开)。需游戏窗口就绪。

        鼠标拖拽用本工具;点击用 click_game;按键用 key_tap。列表滚动/翻页用
        拖拽实现,手指移动方向决定滚动方向(触摸语义:手指上滑=列表向深处翻页)。
        运行被停止后、真正退出之前,它自己还要做的点击、按键会被拦下;本工具是手动
        操作,不被拦,照常拖拽。

        本工具不等待:拖完以后画面会变(刮开、滚动),接着操作或者截图之前,自己先等
        大约 0.5 秒。

        Returns:
            一句确认文字,内容是「已拖拽」,后面跟着起点和终点,坐标的小数部分去掉后再写进去。这句话在拖动了和没拖动两种情况下完全一样,从返回值里分不出来:起点和终点都在统一的 1920×1080 坐标系的范围里时,拖动做完才返回;起点或者终点只要有一个超出这个范围,或者这次读不到游戏窗口的位置和大小,这次不会拖动,照样返回这句话。没拖动的情况只记在本服务的运行日志(.log/mcp_server.log)里。所以看到这句话不等于拖过了,拖没拖、拖完画面变成什么样,要看拖动之后的画面。
        """
        try:
            return backend.drag(x1, y1, x2, y2, duration)
        except StopRunInterrupted as e:
            # 同 click_game:BaseException 按名转普通异常,防穿透 ASGI(防御纵深)。
            raise RuntimeError('运行已被停机中断(守卫拦截本次输入)') from e

    @mcp.tool(annotations=ToolAnnotations(title="输入文本"))  # 操作类:文本输入(非破坏)
    def input_text(
        text: Annotated[str, Field(description="要输入的文本(账号/密码/兑换码等)")],
        use_clipboard: Annotated[bool | None, Field(description="用哪种方式输入。不传或传 null:用配置里设的输入方式;传 true:把文本放进系统剪贴板再粘贴进去,中文和特殊字符都能输;传 false:模拟一个键一个键地把文本打进去")] = None,
    ) -> InputTextOut:
        """向当前焦点输入框输入文本。操作类(会控制游戏:先把游戏窗口切到最前面,再向游戏打字或者粘贴;用粘贴方式时,系统剪贴板里原来的内容会没掉,它先被换成这段文本,粘贴完又被清空)。需游戏窗口就绪。

        需先用 click_game 点击输入框聚焦。
        运行被停止后、真正退出之前,它自己还要做的点击、按键会被拦下;本工具是手动
        操作,不被拦,照常输入。

        Returns:
            method: 这次实际用的输入方式,只有两种取值。clipboard: 把文本放进系统剪贴板,再按 Ctrl+V 粘贴进去,中文和特殊字符都能输。keyboard: 模拟一个键一个键地把文本打进去。use_clipboard 传了 true 或 false 时,这里就是它指定的那种方式,没有别的信息;传 null 时用哪种由配置里 type_input_way 这一项决定,这时看 method 才知道这次用的是哪种。
            masked_text: 传入的 text 打了码之后的样子,不是从输入框里读回来的。打码规则是固定的,不管输的是不是密码都打:前两个字符和最后两个字符原样留着,中间每个字符换成一个星号「*」;文本不足 5 个字符时只留第一个字符,其余都换成星号。所以看到星号不是文字输错了,它的长度和原来的文本一样长。它是在输入动作做完之后才生成的,看到它说明输入动作已经做完;但文字有没有进输入框、进去的是不是这些字,要自己看画面。
        """
        try:
            return InputTextOut.from_backend(backend.input_text(text, use_clipboard))
        except StopRunInterrupted as e:
            # BaseException 不能裸透传(MCPServer/Starlette 只接 Exception,穿透即连接断):
            # 按名转普通异常走错误通道(防御纵深;手动端点已在 backend 层豁免,正常不达)
            raise RuntimeError('运行已被停机中断(守卫拦截本次输入)') from e

    # 运行类 / 查询类工厂 tool:annotations(含 title)在注册时传(函数定义在 service_app.py)
    mcp.tool(annotations=ToolAnnotations(title="打开游戏"))(make_open_game(backend))
    mcp.tool(annotations=ToolAnnotations(title="运行一条龙"))(make_run_one_dragon(backend))
    mcp.tool(annotations=ToolAnnotations(title="运行独立应用"))(make_run_standalone_app(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="列出可运行应用"))(make_list_applications(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="查询运行状态"))(make_get_run_status(backend))
    mcp.tool(annotations=ToolAnnotations(title="停止运行"))(make_stop_run(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="列出可运行 operation"))(make_list_operations(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="查看 operation 参数"))(make_describe_operation(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="查看 operation 节点流转"))(make_describe_operation_flow(backend))
    mcp.tool(annotations=ToolAnnotations(title="运行 operation"))(make_run_operation(backend))
    # 配置修改工具(通用入口,按 app_id 路由到各 config 领域方法)
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="读取配置"))(make_get_config(backend))
    mcp.tool(annotations=ToolAnnotations(title="修改配置字段"))(make_set_config(backend))
    mcp.tool(annotations=ToolAnnotations(title="增改配置列表项"))(make_add_config_item(backend))
    mcp.tool(annotations=ToolAnnotations(destructive_hint=True, title="删除配置列表项"))(make_delete_config_item(backend))
    mcp.tool(annotations=ToolAnnotations(title="原位更新配置列表项"))(make_update_config_item(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="描述配置结构"))(make_describe_config(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="列出可改配置"))(make_list_app_configs(backend))
    mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="列出账号实例"))(make_list_instances(backend))
    mcp.tool(annotations=ToolAnnotations(title="切换账号实例"))(make_switch_instance(backend))
    # 米游社账号五工具（登录/登出/角色列表/名册明细/遗器词条评估；控制器按账号
    # 实例各一份、首次调用时装配，注册期不构建——backend 为测试替身时零副作用）
    register_mys_tools(mcp, backend)
    register_character_tools(mcp, backend)
    register_cw_lookup_tools(mcp, backend)  # 货币战争静态查询(角色/羁绊/装备;玩家面;角色常规技能经 backend 取数,其余六工具不消费)
    register_light_cone_tools(mcp, backend)
    register_relic_tools(mcp, backend)
    register_game_config_tools(mcp, backend)
    register_prompts(mcp)
    register_prompt_tools(mcp, mode)

    if mode == MCP_MODE_PLAYER:
        # 先全量注册再按名单移除(而非条件注册):注册代码零改动,名单是唯一分流依据。
        # 取交集再删:remove_tool 对未注册名抛 ToolError,名单含尚未存在的工具名
        # (如登记笔误)不炸启动,偏差由契约测试暴露。
        registered = set(mcp._tool_manager._tools.keys())
        for tool_name in DEV_ONLY_TOOLS & registered:
            mcp.remove_tool(tool_name)

    return mcp
