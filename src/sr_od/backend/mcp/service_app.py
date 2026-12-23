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
        block: Annotated[bool, Field(description="False=立刻返回,用 get_run_status 查进度(默认);True=等一条龙结束才返回")] = False,
    ) -> RunStartOut | RunFinishOut:
        """按软件界面或配置文件里当前的一条龙设置启动完整一条龙运行。长耗时(全套应用,可达小时级)。操作类(会控制游戏)。

        一条龙跑哪些账号实例,由一条龙自己的「运行实例」设置决定:「全部实例」(默认)跑的是所有选了「一条龙中运行」的账号实例,一个都没选时只跑当前激活实例;「仅运行当前」只跑当前激活实例。跑的顺序从当前激活实例开始,它不在要跑的名单里时从名单第一个开始、它自己这次不跑;跑完一个换下一个,全部跑一圈才结束。「运行实例」和每个账号实例的「一条龙中运行」都在软件界面里改;switch_instance 换的是当前激活实例,「全部实例」时决定从哪个实例开始,「仅运行当前」时决定跑哪个实例。这次实际跑了哪些账号实例,返回里看不出来。

        跑全套已启用应用用本工具;单个应用用 run_standalone_app;单个 operation 用 run_operation。单跑道和 block 两种方式的注意点,见 get_run_status 的说明。

        Returns:
            block 为 false 时。立刻返回,只表示运行已被受理,成没成要用 get_run_status 查:
                app: 「一条龙」这个应用的显示名,由后台线程填上。为 null 表示后台还没走到填名字那一步:返回那一刻还没填上,或运行在填名前就结束了;是哪种,看 get_run_status 的 state 和 last_status。
                started_at: 运行被受理的时刻,本机本地时间,不带时区。拿它在运行日志里定位本次运行的起点时,只用时分秒那一段去搜:日志每行开头也只有时分秒,不带日期。
            block 为 true 时。等一条龙结束才返回:
                success: 这次一条龙是否成功结束。为 true 只表示流程走完了,不代表里面每个启用的应用都跑成了:某个应用没跑成时,一条龙记下它接着跑后面的应用,最后照样按成功结束,哪个没跑成要去运行日志(.log/mcp_server.log)里看;get_run_status 查到的 state 为 success 是同一个意思。中途被停止时也是 false,看 status。
                status: 成功时是「一条龙运行成功」。失败时以「一条龙运行失败: 」开头,冒号后面是失败原因;固定写好的几种失败文字见 get_run_status 的说明(「异常」不算单个应用没跑成,那种见 success 一行)。还有一种「一条龙运行结束,但未返回结果」,不以失败开头,但 success 同样是 false。
                data: 本工具不返回数据,总是 null。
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
        app_id: Annotated[str | None, Field(description="要运行的独立应用的 ID;不传或传空字符串时,运行当前激活实例里在「应用运行」上选中的应用,这时没有选中任何应用的话调用会报错")] = None,
        block: Annotated[bool, Field(description="False=立刻返回,用 get_run_status 查进度(默认);True=等运行结束才返回")] = False,
    ) -> RunStartOut | RunFinishOut:
        """启动单个独立应用。操作类(会控制游戏)。以当前激活实例运行;换账号用 switch_instance。

        单个应用用本工具;全套用 run_one_dragon;单个 operation 用 run_operation。
        list_applications 列的是一条龙入口(「一条龙」这个应用)和会进一条龙列表的应用,每个都带应用 ID;不进一条龙列表、只能单独运行的应用不在清单里,但同样能用本工具运行。这类应用的应用 ID:介绍它的 skill 里写了的,照着传;哪里都没写的,向用户要。
        单跑道和 block 两种方式的注意点,见 get_run_status 的说明。

        Returns:
            block 为 false 时。立刻返回,只表示运行已被受理,成没成要用 get_run_status 查:
                app: 这次运行的独立应用的显示名,和 list_applications 返回的 app_name 是同一个名字,不是应用 ID;不传 app_id 时,实际运行的是哪个应用从这里看。传入的 app_id 在本服务里找不到对应的应用时,这里放的就是传入的 app_id。为 null 表示后台还没走到填名字那一步,看 get_run_status 的 state 和 last_status。
                started_at: 运行被受理的时刻,本机本地时间,不带时区。拿它在运行日志里定位本次运行的起点时,只用时分秒那一段去搜:日志每行开头也只有时分秒,不带日期。
            block 为 true 时。等独立应用结束才返回:
                success: 这次独立应用是否成功结束。为 true 只表示应用自己的流程走完了,它在游戏里具体做成了什么,返回里看不出来。中途被停止时也是 false,看 status。
                status: 成功时是「独立应用运行成功」。失败时以「独立应用运行失败: 」开头,冒号后面是失败原因;固定写好的几种失败文字见 get_run_status 的说明,传入的 app_id 找不到对应的应用时,失败文字是「应用运行失败: NOT_STARTED」这种。还有一种「独立应用运行结束,但未返回结果」,不以失败开头,但 success 同样是 false。
                data: 本工具不返回数据,总是 null。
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

        列应用用本工具;列可运行 operation 用 list_operations。
        清单里的启用状态、独立应用列表和选中项取自本服务上一次加载的配置,不会跟着软件界面即时变化;
        在界面上改过后,要等下次经本服务启动一条龙或独立应用才会重新加载。

        Returns:
            current_instance_idx: 这次返回的各项数据所属的账号实例下标,下标 N 对应配置目录 config/0N。本服务有运行在进行时,它是正在运行所用的实例,可能不是配置里标了启用的那个。哪个账号标了启用用 list_instances 查。有运行在进行时 list_instances 不重新读配置文件:运行期间在界面上换过启用的账号,查到的还是换之前那个;要等运行结束后再查,才是最新的。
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
        query: Annotated[str, Field(description="查询词,按完整定位标识(模块路径加类名)做子串过滤,大小写不敏感,如 'move'/'battle';空=全量")] = "",
    ) -> OperationListOut:
        """列出可运行的自定义 operation 的定位符清单。观察类(只读取代码里的类定义,不创建、不运行任何 operation,不需要登录与游戏在线,不改任何状态)。

        参数详情用 describe_operation 查;列应用用 list_applications。
        清单只收定义在 sr_od.operations 和 sr_od.application 这两个包里、不是应用(Application
        及其子类)、不是基类(SrOperation 这类,以及名字以 Base 结尾的类)的 operation。定义在
        别的包里的 operation 也不在清单里,比如 sr_od.sr_map 里的;它们同样能用完整定位标识经
        describe_operation 查、经 run_operation 运行。
        清单取自本服务启动后的第一次扫描,之后一直沿用;那之后新写的 operation 不会
        出现在清单里,要重启服务后才会出现。

        Returns:
            total: 扫描到的可运行 operation 总数。它不受 query 过滤影响:不传 query 时,它等于 operations 的条数;传了 query 时,operations 只是其中匹配上的那部分。导入失败的模块里的 operation 不算在它里面。
            operations: 定位符清单,只含定位符本身,不带参数说明;清单里的元素可以直接传给 describe_operation 或 run_operation。类名没有重复时,定位符就是类名;有几个 operation 同名时,它们的定位符都是「模块路径.类名」的完整定位标识,所以清单里带点的和不带点的元素混在一起是正常的。query 匹配的是完整定位标识,查询词可能只出现在模块路径里,元素本身不含查询词是正常的。清单按完整定位标识排序,不是按显示出来的名字排序。空列表表示没有查到任何 operation:传了 query,就是查询词没匹配上;没传 query 而 total 是 0,才是扫描到的可运行 operation 一个都没有。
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
        """描述单个 operation 的构造参数:有哪些参数、每个参数该怎么传。观察类(只读取代码里的类定义,不创建、不运行任何 operation,不需要登录与游戏在线,不改任何状态)。

        按类名查用的是本服务启动后第一次扫描的清单:应用的类、基类、别的包里的、启动后新写的 operation 按类名都查不到,要用完整定位标识查(它不用清单,每次直接按模块路径和类名找代码,新写的写在新文件里就能查到;写进已加载旧文件里的要重启后才查得到);查不到时报错,报错文字里附相似类名建议。

        Returns:
            按返回里有没有 ambiguous 字段分两种情况。

            只查到一个类时(op_id 是完整定位标识,或类名相同的只有一个)。返回这个类自己的描述:
                op_id: 这个类的完整定位标识;传类名进来时,这里给的也是完整标识,run_operation 的 op_id 就传这里的值。
                class_name: 类名,op_id 的最后一段。
                module: 定义这个类的模块路径,即 op_id 去掉最后一段。
                docstring: 这个类自己写的说明文字,是了解这个 operation 的唯一来源:做什么、有什么副作用、每个参数什么意思都以它为准,先读完再传参。没有值=类自己没写说明文字,父类的不带过来。
                params: 构造参数;ctx 不在里面,由本服务自动传入。空列表=除了 ctx 没有别的参数,run_operation 时不传 args。每项有:
                    name: 参数名,run_operation 的 args 里用它作键。
                    annotation: 参数的类型文字。Any=代码里没写类型,传值不做类型检查;写成「dict(带 '__type__' = …)」的形式=这个参数有几个类可选:传一个字典,加 __type__ 键(值写列出的类名之一),run_operation 按它决定转成哪个类的对象。
                    required: 是否必填。true=没有默认值;不传它 run_operation 直接报错、不会启动。
                    default: 默认值。没有值=必填无默认。有值=代码里默认值的原样文字写法,用来看不传时等于什么;写进 args 按值本身写,别照抄这段文字。默认值为空时这里是 None 四个字母,和没有值不是一回事。
                    json_serializable: 是否可以直接在 args 里给这个参数传值(文字、数字、true 或 false、列表、字典这些普通的值)。
                    coercible: 是否可以传一个字典、由 run_operation 自动转成它要的对象,转不了的启动前被拒绝。字典要哪些字段:先看 docstring 对这个参数的说明,没写再看类型源码;列表/字典参数只有元素是这种对象时,照那个结构传。它和 json_serializable 都是 false=不接受这个参数:必填报错,非必填不传就行。
                debuggable: 必填参数是否都能经 run_operation 传入。true=可以用 run_operation 运行它;false=至少一个必填参数传不了,这种 operation 只在代码里由别的代码使用,不能从这里单独运行。
            查到多个同名类时(op_id 只传了类名,同名类有多个)。返回全部候选,由调用方来挑:
                ambiguous: 恒为 true。
                count: 候选个数,和 matches 条数相同。
                matches: 全部候选,按完整定位标识排序,每项是一个候选类的完整描述,字段(含 params 每一项里的字段)和上面单类时一样。逐个读 docstring 挑出要用的,把那一项的 op_id 传给 run_operation。
        """
        payload = operation_registry.describe_operation(backend.ctx, op_id)
        if payload.get('ambiguous'):
            # hint 是用法引导(该传哪个 op_id,工具说明的 Returns 段已经写了),不进返回体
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
        op_id: Annotated[str, Field(description="operation 定位标识 <module>.<ClassName>,可从 list_operations 获取;也可只传类名短名(如 MoveDirectly)。传完整定位标识时不用清单,每次调用都直接按模块路径和类名到代码里找,只要是 Operation 的子类就能查,应用的类(Application 及其子类)也可以;但这个类必须定义在定位标识所指的那个模块里")],
        mermaid: Annotated[bool, Field(description="True 时 mermaid 字段给出同一张图的 mermaid 流程图源码,交给支持 mermaid 的工具画成图;默认 False,这时 mermaid 字段是 null")] = False,
    ) -> FlowOut | AmbiguousCandidatesOut:
        """查看单个 operation 的节点流转图:有哪些节点、节点之间按什么条件跳转、编排结构上有没有问题。观察类(只读取代码里的类定义,不创建、不运行任何 operation,不需要登录与游戏在线,不改任何状态)。

        参数与传法用 describe_operation 看,本工具看节点怎么流转,两者互补;不运行就能查出编排错误,比如有的边写了图里没有的节点名、起点不止一个。按类名查不到的几类,见 describe_operation 的说明。

        Returns:
            按返回里有没有 ambiguous 字段分两种情况。

            只查到一个类时(op_id 是完整定位标识,或类名相同的只有一个)。返回这个类的节点流转图:
                op_id: 这个类的完整定位标识;传进来的是类名时,这里给的也是完整标识。
                class_name: 类名,op_id 的最后一段。
                module: 定义这个类的模块路径,即 op_id 去掉最后一段。
                start_node: 起点节点名,运行时从它开始。没有值=定不出唯一起点,diagnostics 里有一条 error 记录说明原因;例外:类里一个节点都没有(如节点写在子类里的父类),没有值但不报 error。
                node_count: 节点个数,和 nodes 条数相同。
                edge_count: 边的个数,和 edges 条数相同。
                flow: 文字版流转图。第一行是类名、节点数、边数和起点,第二行是图例;之后一个节点一行(行内 method=定义节点的方法名),下面缩进列出它出发的每条边,括号里是走边条件(精确含义见 edges)。[起点]=被判成了起点(不止一个时多个都带),[终点]=没有出发的边,[不可达]=从起点走不到;「←入:」=多条边指向它,冒号后是来源节点;「←✗不存在的来源」=有边写的来源节点在图里找不到(见 edges 的 from)。
                mermaid: 传 mermaid=true 才有值,是同一张图的 mermaid 源码;不传时没有值。节点按 flow 先后从 1 编号;来源找不到的边画成名字前带 ✗ 的节点;起点、走不到的节点、这种节点用 start、unreachable、missing 样式标出。
                nodes: 全部节点的清单,顺序同 flow,父类继承来的也在;两个方法用同一节点名时有两项,靠 method 区分。每项有:
                    cn: 节点名,和 flow、edges 里同名。
                    method: 定义节点的方法名;节点具体做什么看这个方法的代码。
                    is_start_node: 代码里有没有标成起点,不是这次判定的起点;真正的起点看 start_node。
                    timeout_seconds: 进入后最多允许多少秒,超过再执行时直接按超时失败;没有值=不单独限时间。
                    node_max_retry_times: 最多重试几次,用完还要求重试按失败处理。
                    reachable: 从起点能不能走到;false=运行时不会执行到它,diagnostics 有一条 warn。全图找不到起点时全部 false,不逐个报。
                edges: 全部边的清单,每条边是一条跳转规则:from 节点返回后,按各项条件挑一条,跳到它指向的 to 节点。同一出发节点的边排在一起,组内先后=运行时挑选先后。每项有:
                    from: 出发节点名;没有值=边写的来源节点在图里找不到(见 diagnostics 的 missing_node)。
                    to: 要跳到的节点名。
                    success: 边的方向。true=成功方向,from 成功返回时才看它;false=失败方向。
                    status: 要匹配的状态文字,即节点代码里传给 round_success、round_fail 的 status;有值=from 返回的状态文字和它完全一样才算对上,没有值=返回不带状态文字才算对上。
                    ignore_status: true=兜底边:同方向从头找第一条对得上的边,兜底边一样参与挑选;全对不上时走排最后的那条兜底边。false=只能靠对得上走。兜底边也没有时,整个 operation 按这次返回结束。
                diagnostics: 只读代码、不运行就查出的编排结构问题,error 级排在 warn 级前面;空列表=没查出结构问题(节点里的代码写得对不对,本工具不检查)。每项有:
                    level: error=编排有错,一运行就在初始化阶段失败,要先修;warn=结构可疑,能运行,但效果可能不是想要的。
                    code: 问题种类名。error 级:missing_node=边写了图里没有的节点名,duplicate_node_name=两方法用同一节点名,multiple_start=起点不止一个,no_start=找不到起点;warn 级:unreachable_node=节点走不到,duplicate_fallback_edge=同一节点同一方向多条兜底边,edge_on_non_node=写了 @node_from 没有 @operation_node、这条边不生效。查父类、引用节点写在子类里时,也报 missing_node。
                    message: 问题的文字说明,写着涉及哪个节点、哪个方法、哪条边。
                notes: 固定的读图说明。
            查到多个同名类时(op_id 只传了类名,同名类有多个)。返回全部候选,由调用方来挑:
                ambiguous: 恒为 true。
                count: 候选个数,和 candidates 条数相同。
                candidates: 全部候选的完整定位标识,已排好序;挑出要用的那一个,作为 op_id 再查一次。
        """
        payload = operation_flow.describe_operation_flow(op_id, mermaid=mermaid)
        if payload.get('ambiguous'):
            return AmbiguousCandidatesOut.model_validate(
                {k: v for k, v in payload.items() if k != 'hint'})
        return FlowOut.model_validate(payload)
    return describe_operation_flow


def make_run_operation(backend: SrBackendContext) -> Callable:
    """构造 ``run_operation`` tool(自定义 operation 运行入口)。

    按 op_id 运行任意 operation;args 经 ``coerce_params`` 规整后以构造参数
    ``cls(ctx, **coerced_args)`` 烤进闭包。resolve_unique_op + validate_args 在调用方线程
    先校验,通过后才经 ``backend.start_run``
    提交单跑道运行槽(提交前对齐当前激活实例)。
    """
    async def run_operation(
        op_id: Annotated[str, Field(description="operation 定位标识 <module>.<ClassName>,可从 list_operations 获取;也可只传类名短名(如 MoveDirectly),命中多个同名类时报错并列出候选")],
        args: Annotated[dict | None, Field(description="构造参数,写成字典:键是参数名,值只能是文字、数字、true 或 false、null、列表、字典这些普通的值。每个参数具体能传什么、怎么传,以 describe_operation 返回的 params 为准;不传表示没有参数")] = None,
        block: Annotated[bool, Field(description="False=立刻返回,用 get_run_status 查进度(默认);True=等运行结束才返回")] = False,
    ) -> RunStartOut | RunFinishOut:
        """按 op_id 运行一个 operation,运行它要用的参数由 args 传入。操作类(会控制游戏,具体做什么由运行的那个 operation 决定)。以当前激活实例运行;换账号用 switch_instance。

        单个 operation 用本工具;全套用 run_one_dragon;单个应用用 run_standalone_app。短名命中多个同名类时拒绝并列出候选;复杂参数先用 describe_operation 看参数与传法。读游戏画面用 analyze_screen,别为拿数据造读数 op——op 占单跑道,不是读数接口。单跑道和 block 两种方式的注意点,见 get_run_status 的说明。

        Returns:
            block 为 false 时。立刻返回,只表示运行已被受理,成没成要用 get_run_status 查:
                app: 这次运行的 operation 的显示名(没有显示名时是类名),不是传入的 op_id。null=后台还没走到填名字那一步,看 get_run_status 的 state 和 last_status。
                started_at: 运行被受理的时刻,本机本地时间,不带时区;拿它在运行日志里定位起点时,只用时分秒那一段去搜(日志行开头也只有时分秒,不带日期)。
            block 为 true 时。等这个 operation 结束才返回。除了客户端超时拿不到返回(运行照常跑完),还有一种同类情况:结果数据里有转不成 JSON 的东西时,这次调用以报错收场(报错文字里有 Unable to serialize unknown type)——但 operation 已经跑完,别当成没跑成去重跑,重跑会把游戏里的动作再做一遍;以后跑这种 operation 用 block=false 发起就不报错:
                success: 这次 operation 是否按自己的流程正常结束(get_run_status 的 state 为 success 是同一个意思);中途被停止时也是 false,看 status。
                status: 成功时是「operation 运行成功」,此时 operation 自己返回的状态文字不在这次返回里,要用 get_run_status 的 last_status 才看得到。失败时以「operation 运行失败: 」开头,冒号后面是失败原因,固定写好的几种见 get_run_status 的说明;其中「start_running 失败(…)」括号里写「有其它运行」时,别按「等别的运行结束」处理:本服务同一时刻只跑一个运行,正常走不到这一句,直接查运行日志。失败停在哪一步用 get_run_status 的 failed_node 查。还有一种「operation 运行结束,但未返回结果」,不以失败开头,但 success 同样是 false。
                data: 这个 operation 结束时自己给出的结果数据,各个键是什么意思看这个 operation 自己的说明(describe_operation 返回的 docstring)。null 只是没有数据,不表示运行出了问题,成功和失败时都可能有值。货币战争里执行一步动作的 operation 是例外,结果固定四个键:
                    predicted_next_screen: 按货币战争对局模型推算的、动作做完画面稳定后游戏会停在的画面,值是画面建档里的画面名;不是画面实读,实际停在哪个画面以下一次 analyze_screen 为准。开件动作(武装箱、星徽秘典)给的是弹窗收起后的底层画面,会弹什么看 pending_overlays;结算确认、免战跳过给的是按下一个节点类型推算的画面,新节点先弹的投资策略三选一不在里面;空字符串=这一局已结束,后面没有画面了。
                    trigger: 这次动作在货币战争对局模型里对应的名字;空字符串=模型里没有对应。
                    slots: 这次动作涉及的位置编号,从 1 开始数:开星徽秘典、武装箱=被点开的备战栏位置,刷新投资策略、投资环境=被刷新的投资卡槽位置;其余动作是空列表。
                    pending_overlays: operation 结束时,模型记账里还挂着、没处理掉的弹窗,按登记先后排;是模型记的账,不是画面实读。没有时是空列表;null=取不到这一局的对局状态,不等于没有弹窗。每项有:
                        kind: 弹窗种类,同一种只记一条。固定五种:planner=银狼升星,star_tome=星徽秘典四选一,box_card=武装箱四选一,expert_invite=专家邀请函五选一,aha=阿哈简易装备选择。
                        screen_name: 弹窗对应的画面建档名;只有 aha 没有自己的画面,给的是它底下备战画面的名字。
                        slot: 只有星徽秘典、武装箱弹窗有值(被点开的备战栏位置,从 1 数);其余弹窗为 null。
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
