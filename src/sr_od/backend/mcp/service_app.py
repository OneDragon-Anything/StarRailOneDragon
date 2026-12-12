"""MCP 应用运行工具：一条龙、独立应用、应用列表与自定义 operation 运行入口。"""

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

from pydantic import Field

from sr_od.application.currency_war.operations.cw_op.cw_run_result import (
    run_result_data_of,
)
from sr_od.backend import operation_flow, operation_registry
from sr_od.backend.backend_context import SrBackendContext
from sr_od.backend.schemas import (
    AmbiguousCandidatesOut,
    AmbiguousMatchesOut,
    ApplicationListResultOut,
    FlowOut,
    OperationDescOut,
    OperationListOut,
    RunFinishOut,
    RunFinishResult,
    RunStartOut,
    RunStartResult,
)

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_base import OperationResult
    from sr_od.context.sr_context import SrContext


def make_run_one_dragon(backend: SrBackendContext) -> Callable:
    """构造 ``run_one_dragon`` tool。"""
    async def run_one_dragon(
        block: Annotated[bool, Field(description="False=立刻返回用 get_run_status 查进度(默认);True=阻塞到一条龙结束")] = False,
    ) -> RunStartOut | RunFinishOut:
        """按当前 GUI/配置的一条龙设置启动完整一条龙运行。长耗时(全套应用,可达小时级)。操作类(会控制游戏)。
        以当前激活实例运行;换账号用 switch_instance。

        跑全套已启用应用用本 tool;单个应用用 run_standalone_app;单个 operation
        用 run_operation。单跑道:已有运行时受理被拒(RunStartRefusedError,文案
        区分本进程占用与跨进程窗口占用,可先 stop_run 再重试)。
        """
        ok, future = backend.run_one_dragon('mcp')
        if not ok:
            raise backend.run_refusal_error('先 get_run_status 查状态,或 stop_run 停止')
        if not block:
            # 长耗时自动化默认不阻塞 MCP 调用，避免 agent 等待期间失去交互能力。
            st = backend.query_status()
            return RunStartOut.from_backend(RunStartResult(app=st.app, started_at=st.started_at))
        # block=True 只返回最终摘要，不把运行日志塞进 tool 输出。
        result: OperationResult | None = await asyncio.wrap_future(future)
        if result is None:
            return RunFinishOut.from_backend(
                RunFinishResult(success=False, status='一条龙运行结束,但未返回结果'))
        return RunFinishOut.from_backend(RunFinishResult(
            success=result.success,
            status='一条龙运行成功' if result.success else f'一条龙运行失败: {result.status}'))
    return run_one_dragon


def make_run_standalone_app(backend: SrBackendContext) -> Callable:
    """构造 ``run_standalone_app`` tool。"""
    async def run_standalone_app(
        app_id: Annotated[str | None, Field(description="独立应用 ID;None=用当前激活实例里「应用运行」选中的应用")] = None,
        block: Annotated[bool, Field(description="False=立刻返回用 get_run_status 查进度(默认);True=阻塞到结束")] = False,
    ) -> RunStartOut | RunFinishOut:
        """启动单个独立应用。操作类(会控制游戏)。以当前激活实例运行;换账号用 switch_instance。

        单个应用用本 tool;全套用 run_one_dragon;单个 operation 用 run_operation。
        可运行应用清单用 list_applications 查。单跑道:已有运行时受理被拒
        (RunStartRefusedError,可先 stop_run 再重试)。
        """
        ok, future = backend.run_standalone_app('mcp', app_id=app_id)
        if not ok:
            raise backend.run_refusal_error('先 get_run_status 查状态,或 stop_run 停止')
        if not block:
            # 独立应用也可能跑很久，默认立刻返回并交给 get_run_status 轮询。
            st = backend.query_status()
            return RunStartOut.from_backend(RunStartResult(app=st.app, started_at=st.started_at))
        # block=True 只返回最终摘要，不把运行日志塞进 tool 输出。
        result: OperationResult | None = await asyncio.wrap_future(future)
        if result is None:
            return RunFinishOut.from_backend(
                RunFinishResult(success=False, status='独立应用运行结束,但未返回结果'))
        return RunFinishOut.from_backend(RunFinishResult(
            success=result.success,
            status='独立应用运行成功' if result.success else f'独立应用运行失败: {result.status}'))
    return run_standalone_app


def make_list_applications(backend: SrBackendContext) -> Callable[[], ApplicationListResultOut]:
    """构造 ``list_applications`` tool。"""
    def list_applications() -> ApplicationListResultOut:
        """列出当前激活实例的可运行应用、独立应用列表和当前选中项。观察类(只读)。换账号用 switch_instance。

        列应用用本 tool;列可运行 operation 用 list_operations。
        清单里的启用状态、独立应用列表和选中项取自本服务上一次加载的配置,不会跟着软件界面即时变化;
        在界面上改过后,要等下次经本服务启动一条龙或独立应用才会重新加载。

        Returns:
            current_instance_idx: 这次返回的各项数据所属的账号实例下标,下标 N 对应配置目录 config/0N。本服务有运行在进行时,它是正在运行所用的实例,可能不是配置里标了启用的那个;哪个账号标了启用用 list_instances 查。
            active_standalone_app_id: current_instance_idx 所指账号实例里选中的独立应用;run_standalone_app 不传 app_id 时运行的就是它。空字符串表示没有选中独立应用,这时 run_standalone_app 必须显式传 app_id。选中的应用不在 applications 里时,只能从这里看到它。
            applications: current_instance_idx 所指账号实例的应用清单,最前面是一条龙入口本身,后面是会进一条龙列表的应用,没启用的也在里面;不进一条龙列表、只能单独运行的应用不在清单里。每项有:
                app_id: 应用 ID,单独运行它时作为 run_standalone_app 的 app_id 传入。
                app_name: 应用的显示名。
                enabled_in_one_dragon: 这个应用在一条龙里是否启用;run_one_dragon 只运行启用的应用,没启用的会跳过。一条龙入口自己的这一项总是 false,不代表一条龙被禁用。
                in_standalone_list: 这个应用是否在独立应用列表里,也就是软件界面上手动添加进来、可以选中运行的那批应用;不在列表里也能用 run_standalone_app 指定 app_id 运行它。
                is_active_standalone: 这个应用是否就是选中的独立应用,清单里最多只有一项为 true;没有选中独立应用、或选中的应用不在清单里时,所有项都是 false。
        """
        return ApplicationListResultOut.from_backend(backend.list_applications())
    return list_applications


def make_list_operations(backend: SrBackendContext) -> Callable[..., OperationListOut]:
    """构造 ``list_operations`` tool(自定义 operation 运行入口)。"""
    def list_operations(
        query: Annotated[str, Field(description="子串过滤 op_id(大小写不敏感),如 'move'/'battle';空=全量")] = "",
    ) -> OperationListOut:
        """列出可运行的自定义 operation 的定位符清单。观察类(只读取代码里的类定义,不创建、不运行任何 operation,不需要登录与游戏在线,不改任何状态)。

        参数详情用 describe_operation 查;列应用用 list_applications。
        清单取自本服务启动后的第一次扫描,之后一直沿用;那之后新写的 operation 不会
        出现在清单里,要重启服务后才会出现。

        Returns:
            total: 扫描到的可运行 operation 总数。它不受 query 过滤影响:不传 query 时,它等于 operations 的条数;传了 query 时,operations 只是其中匹配上的那部分。导入失败的模块里的 operation 不算在它里面。
            operations: 定位符清单,只含定位符本身,不带参数说明;清单里的元素可以直接传给 describe_operation 或 run_operation。类名没有重复时,定位符就是类名;有几个 operation 同名时,它们的定位符都是「模块路径.类名」的完整形态,所以清单里带点的和不带点的元素混在一起是正常的。query 匹配的是完整定位符,查询词可能只出现在模块路径里,元素本身不含查询词是正常的。清单按完整定位符排序,不是按显示出来的名字排序。空列表表示没有查到任何 operation:传了 query,就是查询词没匹配上;没传 query 而 total 是 0,才是一个 operation 都没有。
            failures: 导入失败的模块记录,每条是模块路径加冒号加报错信息。它不受 query 影响。空列表表示所有模块都导入成功。有内容时,这些模块里的 operation 不会出现在 operations 里,也不计入 total,其余模块的结果不受影响;清单里找不到想要的 operation 时,先看这里。
        """
        result = operation_registry.scan_operations(backend.ctx)
        payload = operation_registry.compact_operation_list(result, query)
        return OperationListOut(
            total=payload['total'],
            operations=payload['operations'],
            failures=payload['failures'],
        )
    return list_operations


def make_describe_operation(backend: SrBackendContext) -> Callable[[str], OperationDescOut | AmbiguousMatchesOut]:
    """构造 ``describe_operation`` tool(自定义 operation 运行入口)。"""
    def describe_operation(
        op_id: Annotated[str, Field(description="operation 定位标识 <module>.<ClassName>,可从 list_operations 获取;也可只传类名短名(如 MoveDirectly),命中多个同名类时全部返回")],
    ) -> OperationDescOut | AmbiguousMatchesOut:
        """描述单个 operation 的参数 schema。观察类(纯反射,不实例化,不改任何状态)。

        op_id 短名命中多个同名类时返回全部候选(ambiguous),未找到时报错附
        相似类名建议;返回的 docstring 是该 op 的语义唯一来源(做什么/起终点
        画面/副作用/参数语义),先读它再决定怎么传参。
        """
        payload = operation_registry.describe_operation(backend.ctx, op_id)
        if payload.get('ambiguous'):
            # hint 是用法引导(ambiguous 字段描述已承载「用完整 op_id 重查」),不进返回体
            return AmbiguousMatchesOut.model_validate(
                {k: v for k, v in payload.items() if k != 'hint'})
        return OperationDescOut.model_validate(payload)
    return describe_operation


def make_describe_operation_flow(backend: SrBackendContext) -> Callable[[str, bool], FlowOut | AmbiguousCandidatesOut]:
    """构造 ``describe_operation_flow`` tool(自定义 operation 运行入口)。

    核心函数纯反射不依赖 backend.ctx,签名保留 backend 与既有工厂对齐
    (挂接层统一注入模式);MCP / HTTP 同契约走同一核心函数,registry dict
    负载为两适配器共用(形状不动),本工具只做 MCP 面的 Out 包装。
    """
    def describe_operation_flow(
        op_id: Annotated[str, Field(description="operation 定位标识 <module>.<ClassName>,可从 list_operations 获取;也可只传类名短名(如 MoveDirectly);完整形态实时解析,接受任意 Operation 子类含 Application")],
        mermaid: Annotated[bool, Field(description="True 时额外返回 mermaid 字段(flowchart 源码,渲染交给客户端);默认 False 不占返回体")] = False,
    ) -> FlowOut | AmbiguousCandidatesOut:
        """查看单个 operation 的节点流转图(节点/边/诊断)。观察类(纯反射,不实例化,不改任何状态)。

        describe_operation 看参数 schema,本 tool 看节点怎么流转(怎么走/失败走哪/
        收尾在哪),两者互补;改 op 前先看图了解现状,改完再看图核对。纯静态提取
        零副作用,可在运行前发现断名边/多起点等编排错误。短名查不到属预期
        (App 类不进扫描缓存),改用完整 op_id。
        """
        payload = operation_flow.describe_operation_flow(op_id, mermaid=mermaid)
        if payload.get('ambiguous'):
            return AmbiguousCandidatesOut.model_validate(
                {k: v for k, v in payload.items() if k != 'hint'})
        return FlowOut.model_validate(payload)
    return describe_operation_flow


def make_run_operation(backend: SrBackendContext) -> Callable:
    """构造 ``run_operation`` tool(自定义 operation 运行入口)。

    按 op_id 运行任意 operation;args 以构造参数 ``cls(ctx, **args)`` 烤进闭包。
    resolve_op_class + validate_args 在调用方线程先校验,通过后才经 ``backend.start_run``
    提交单跑道运行槽(提交前对齐当前激活实例)。
    """
    async def run_operation(
        op_id: Annotated[str, Field(description="operation 定位标识 <module>.<ClassName>,可从 list_operations 获取;也可只传类名短名(如 MoveDirectly),命中多个同名类时报错并列出候选")],
        args: Annotated[dict | None, Field(description="构造参数 dict;JSON 标量/列表/字典;@dataclass+from_dict 参数及其 Optional/list/dict 容器形态传对应 JSON 结构(dict/list[dict]),实例化前自动规整;tuple/set 参数传 list 自动转换;其余复杂数据类走 application")] = None,
        block: Annotated[bool, Field(description="False=立刻返回用 get_run_status 查进度(默认);True=阻塞到结束")] = False,
    ) -> RunStartOut | RunFinishOut:
        """按 op_id(package.path.ClassName)或类名短名运行任意 operation;args 传构造参数。操作类(会控制游戏)。
        以当前激活实例运行;换账号用 switch_instance。

        单个 operation 用本 tool;全套用 run_one_dragon;单个应用用
        run_standalone_app。短名命中多个同名类时拒绝并列出候选(防误运行);
        复杂参数先用 describe_operation 看参数与传法。单跑道,已有运行时受理
        被拒(RunStartRefusedError)。读游戏画面用 analyze_screen(手动局里它会
        先移鼠标光标、再写对局状态,不是只读工具;有运行在跑时只回识别结果),
        别为拿数据造读数 op——op 占单跑道,不是读数接口。
        """
        cls = operation_registry.resolve_unique_op(op_id)
        err = operation_registry.validate_args(cls, args or {})
        if err:
            raise ValueError(err)
        # 闭包把 cls + args bake 进 op_factory(槽只认统一签名 op_factory(ctx) → Operation)
        # 记下 op 实际运行用的 ctx:运行结束后整形运行结果 data,要读它上面的对局状态。
        run_ctx: SrContext | None = None
        def op_factory(ctx):  # noqa: ANN202 闭包签名固定 Callable[[SrContext], Operation]
            nonlocal run_ctx
            run_ctx = ctx
            # 参数值规整为注解形态(dataclass from_dict 及其 Optional/容器级,tuple/set 的 list 转换)
            coerced_args = operation_registry.coerce_params(cls, args or {})
            return cls(ctx, **coerced_args)
        # display_name 用解析后的完整 op_id:短名传入时也能在运行状态/日志定位到具体 op
        ok, future = backend.start_run(
            'mcp', op_factory,
            display_name=f'{cls.__module__}.{cls.__name__}',
        )
        if not ok:
            raise backend.run_refusal_error('先 get_run_status 查状态,或 stop_run 停止')
        if not block:
            st = backend.query_status()
            return RunStartOut.from_backend(RunStartResult(app=st.app, started_at=st.started_at))
        # block=True 只返回最终摘要,不把运行日志塞进 tool 输出。
        result: OperationResult | None = await asyncio.wrap_future(future)
        if result is None:
            return RunFinishOut.from_backend(
                RunFinishResult(success=False, status='operation 运行结束,但未返回结果'))
        # data 是节点编排内部传值通道,偶随顶层 op 透出;非读数接口,无数据为 None,不占输出。
        # 货币战争的后果声明在这里整形:字段改名、附登记簿待处理弹窗。
        data = run_result_data_of(run_ctx, result.data)
        return RunFinishOut.from_backend(RunFinishResult(
            success=result.success,
            status='operation 运行成功' if result.success else f'operation 运行失败: {result.status}',
            data=data))
    return run_operation
