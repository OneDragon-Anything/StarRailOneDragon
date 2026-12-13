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
        block: Annotated[bool, Field(description="False=立刻返回,用 get_run_status 查进度(默认);True=等一条龙结束才返回,等多久没有上限,客户端可能先超时、拿不到这次返回")] = False,
    ) -> RunStartOut | RunFinishOut:
        """按软件界面或配置文件里当前的一条龙设置启动完整一条龙运行。长耗时(全套应用,可达小时级)。操作类(会控制游戏)。

        一条龙跑哪些账号实例,由一条龙自己的「运行实例」设置决定。设成「全部实例」(默认)时,
        它跑的是所有选了「一条龙中运行」的账号实例;一个都没选时,只跑当前激活实例。
        跑的顺序从当前激活实例开始;它不在要跑的账号实例里时,从其中第一个开始,
        它自己这次不跑。跑完一个换下一个,全部跑一圈才结束,花的时间也相应变长。
        设成「仅运行当前」时,只跑当前激活实例。「运行实例」和每个账号实例的
        「一条龙中运行」都在软件界面里改。switch_instance 换的是当前激活实例:
        「全部实例」时它决定从哪个账号实例开始,「仅运行当前」时它决定跑哪个账号实例。
        这次实际跑了哪些账号实例,本工具的返回里看不出来。

        跑全套已启用应用用本工具;单个应用用 run_standalone_app;单个 operation
        用 run_operation。单跑道:本服务已有运行在跑,或游戏窗口被别的程序占着时,
        这次启动会被拒(RunStartRefusedError),拒绝的文字写明是哪一种。前一种可先
        stop_run 停掉再重试;后一种 stop_run 停不了对方,等它结束再重试。

        Returns:
            block 为 false 时。这时立刻返回,只表示运行已被受理、交给后台执行。成没成要用 get_run_status 查:
                app: 这次启动的是什么的名字,也就是「一条龙」这个应用的显示名,由后台线程填上。为 null 表示后台线程还没走到填名字的那一步:可能是返回的那一刻还没填上,也可能是运行在这一步之前就结束了,之后一直是 null。是哪种,看 get_run_status 的 state 和 last_status。
                started_at: 运行被受理的时刻,本机本地时间,不带时区标记。可以拿它在运行日志里定位本次运行的起点。日志每行开头的时间也是本机本地时间,但只有时、分、秒,不带日期。所以不能拿 started_at 这一整串去搜日志,只用它时、分、秒的那一段,去找从这个时刻起出现的日志行。
            block 为 true 时。这时等一条龙结束才返回。一条龙可达小时级,客户端等不了这么久时,会在超时后拿不到这次返回,运行本身照常跑完;拿不准时用 block 为 false 发起,再用 get_run_status 等它结束:
                success: 这次一条龙是否成功结束。运行中途被停止时也是 false,这时看 status。为 true 只表示一条龙这个流程走完了,不代表里面每个启用的应用都跑成了:里面某个应用没跑成时,一条龙会记下它,接着跑后面的应用,最后照样按成功结束。哪个应用没跑成,这个返回里看不出来,要去运行日志(.log/mcp_server.log)里看。用 get_run_status 查到的 state 为 success,也是同一个意思。
                status: 结果文字。成功时是「一条龙运行成功」。失败时以「一条龙运行失败: 」开头,冒号后面是失败原因。冒号后面是「应用未启动: 游戏窗口被他进程占用(…)」的,表示因为有别的程序正在操作这个游戏窗口,一条龙没能启动;等那个程序结束再重试,括号里是占用者的说明。冒号后面是「应用运行失败: NOT_STARTED」的,表示一条龙没能启动;是「应用运行失败: FAILED」的,表示创建一条龙这个应用时出了错;具体原因都要去本服务的运行日志(.log/mcp_server.log)里看。冒号后面是「异常」的,表示一条龙自己的某个节点运行时代码出了错(里面单个应用没跑成不是这一种,那种见 success 一行),重试次数用完仍然出错,运行就此失败结束;出的是什么错,要去这个日志里看。冒号后面以「执行异常: 」开头的,表示节点以外的代码抛了异常,后面是异常的文字,比如出在开始运行前的准备步骤(重新加载配置),或者运行结束后的收尾步骤(更新运行记录、发通知)。节点里出的错不走这一种,是前面「异常」那一种。冒号后面以「已停止」开头的,表示运行是中途被停止的,方括号里是停止的来源,各个取值的意思见 get_run_status 的 last_status 一行。冒号后面是 None 的,表示失败时没有给出原因,也是去这个日志里看。还有一种取值是「一条龙运行结束,但未返回结果」,表示运行结束了,但没有拿到一条龙给出的结果,这时 success 是 false。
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
        block: Annotated[bool, Field(description="False=立刻返回,用 get_run_status 查进度(默认);True=等运行结束才返回,等多久没有上限,客户端可能先超时、拿不到这次返回")] = False,
    ) -> RunStartOut | RunFinishOut:
        """启动单个独立应用。操作类(会控制游戏)。以当前激活实例运行;换账号用 switch_instance。

        单个应用用本工具;全套用 run_one_dragon;单个 operation 用 run_operation。
        list_applications 列出的是一条龙入口(也就是「一条龙」这个应用)和会进一条龙列表的应用,
        每个都带着应用 ID。
        不进一条龙列表、只能单独运行的应用不在这份清单里。这一类应用都有哪些,本服务的工具列不全,
        但它们同样能用本工具运行。它们的应用 ID 这样找:介绍它的 skill 里写了的,照着作为
        app_id 传入;哪里都没写的,向用户要。所以清单里找不到某个应用,不等于它不能运行。
        单跑道:本服务已有运行在跑,或游戏窗口被别的程序占着时,
        这次启动会被拒(RunStartRefusedError),拒绝的文字写明是哪一种。前一种可先
        stop_run 停掉再重试;后一种 stop_run 停不了对方,等它结束再重试。

        Returns:
            block 为 false 时。这时立刻返回,只表示运行已被受理、交给后台执行。成没成要用 get_run_status 查:
                app: 这次启动的是什么的名字,也就是这次运行的那个独立应用的显示名,和 list_applications 返回的 app_name 是同一个名字,不是应用的 ID。不传 app_id 时,实际运行的是哪个应用就从这里看。传入的 app_id 在本服务里找不到对应的应用时取不到显示名,这时这里放的就是传入的 app_id。它由后台线程填上。为 null 表示后台线程还没走到填名字的那一步:可能是返回的那一刻还没填上,也可能是运行在这一步之前就结束了,之后一直是 null。是哪种,看 get_run_status 的 state 和 last_status。
                started_at: 运行被受理的时刻,本机本地时间,不带时区标记。可以拿它在运行日志里定位本次运行的起点。日志每行开头的时间也是本机本地时间,但只有时、分、秒,不带日期。所以不能拿 started_at 这一整串去搜日志,只用它时、分、秒的那一段,去找从这个时刻起出现的日志行。
            block 为 true 时。这时等独立应用结束才返回。独立应用可能跑很久,客户端等不了这么久时,会在超时后拿不到这次返回,运行本身照常跑完;拿不准时用 block 为 false 发起,再用 get_run_status 等它结束:
                success: 这次独立应用是否成功结束。运行中途被停止时也是 false,这时看 status。为 true 只表示这个应用自己的流程走完了,它在游戏里具体做成了什么,这个返回里看不出来。用 get_run_status 查到的 state 为 success,也是同一个意思。
                status: 结果文字。成功时是「独立应用运行成功」。失败时以「独立应用运行失败: 」开头,冒号后面是失败原因。冒号后面是「应用未启动: 游戏窗口被他进程占用(…)」的,表示因为有别的程序正在操作这个游戏窗口,独立应用没能启动;等那个程序结束再重试,括号里是占用者的说明。冒号后面是「应用运行失败: NOT_STARTED」的,表示独立应用没能启动;传入的 app_id 在本服务里找不到对应的应用时,结果就是这一种。是「应用运行失败: FAILED」的,表示创建这个独立应用时出了错。这两种的具体原因都要去本服务的运行日志(.log/mcp_server.log)里看。冒号后面是「异常」的,表示运行中这个应用的某个节点代码出了错,重试次数用完仍然出错,运行就此失败结束;出的是什么错,要去这个日志里看。冒号后面以「执行异常: 」开头的,表示节点以外的代码抛了异常,后面是异常的文字,比如出在开始运行前的准备步骤(重新加载配置),或者运行结束后的收尾步骤(更新运行记录、发通知)。节点里出的错不走这一种,是前面「异常」那一种。冒号后面以「已停止」开头的,表示运行是中途被停止的,方括号里是停止的来源,各个取值的意思见 get_run_status 的 last_status 一行。其余情况,冒号后面是这次运行自己给出的失败说明,没有固定的几种,内容随应用和出错的步骤而定。冒号后面是 None 的,表示失败时没有给出原因,也是去这个日志里看。还有一种取值是「独立应用运行结束,但未返回结果」,表示运行结束了,但没有拿到独立应用给出的结果,这时 success 是 false。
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

        按类名查找时,用的是本服务启动后第一次扫描得到的清单。这份清单和 list_operations 列出的是同一份,只收定义在 sr_od.operations 和 sr_od.application 这两个包里、不是应用(Application 及其子类)、不是基类(SrOperation 这类,以及名字以 Base 结尾的类)的 operation。所以下面几类按类名查不到,这是预期的,要用完整定位标识查:应用、基类、定义在别的包里的 operation(比如 sr_od.sr_map 里的)。服务启动之后新写的 operation 也不在这份清单里,按类名同样查不到,要重启服务后才查得到。查不到时本工具报错,报错文字里附相似类名建议。

        传完整定位标识时不用这份清单,每次调用都直接按模块路径和类名到代码里找。所以服务启动之后新写的 operation:写在新文件里的,用完整定位标识就能查到;写进服务已经读进来的旧文件里的,要重启服务后才查得到。

        Returns:
            按返回里有没有 ambiguous 字段分两种情况。

            只查到一个类时。这时 op_id 传的是完整定位标识,或者只传类名而类名相同的 operation 只有一个。返回这个类自己的描述:
                op_id: 这个类的完整定位标识,由模块路径加类名组成。传进来的是类名时,这里给的也是完整定位标识;之后调用 run_operation,op_id 就传这里的值。
                class_name: 这个类的类名,是 op_id 的最后一段。
                module: 定义这个类的模块路径,是 op_id 去掉最后一段类名后剩下的部分。
                docstring: 这个类自己写的说明文字。它是说明这个 operation 的唯一来源:做什么、从哪个画面到哪个画面、有什么副作用、每个参数是什么意思,都以它为准;先读完它,再决定怎么传参。没有值表示这个类自己没写说明文字,父类的说明文字不会被带过来。
                params: 这个类的构造参数,按代码里定义的先后排。ctx 不在里面,它由本服务自动传入。空列表表示这个类除了 ctx 没有别的构造参数,调用 run_operation 时不传 args。每项有:
                    name: 参数名。传给 run_operation 时,args 里用这个名字作键。
                    annotation: 这个参数的类型,写成文字。值是 Any 表示代码里没给这个参数写类型,这时运行前不会按类型检查传给它的值。值写成「dict(带 '__type__' = …)」的形式时,表示这个参数有几个类可选:给它传一个字典,并在字典里加一个 __type__ 键,值写等号后面列出的类名之一,run_operation 按这个键决定转成哪个类的对象。
                    required: 是否必填。为 true 表示这个参数没有默认值,不在 args 里传它,run_operation 就不会启动运行,只会报错。
                    default: 默认值。没有值表示这个参数必填、没有默认值。有值时,它是代码里默认值的原样文字写法,只用来判断不传时等于什么;要把默认值写进 args 时,按值本身写,不要照抄。默认值是空值时,这里是 None 这四个字母组成的文字,和没有值不是一回事。
                    json_serializable: 是否可以直接在 args 里给这个参数传值(文字、数字、true 或 false、列表、字典这些普通的值),run_operation 会按这个参数要的形式交给这个类。
                    coercible: 是否可以给这个参数传一个字典,由 run_operation 自动转成它要的对象,转不了的会在启动前被拒绝。字典里该有哪些字段,本工具不列出。先看这个 operation 的 docstring 里对这个参数的说明;那里没写,再看定义这个参数类型的源码。参数是列表或字典、只有里面的元素才是这种对象时,照这个结构传。它和 json_serializable 都是 false 时,run_operation 不接受这个参数,传了会报错;这个参数不是必填时,不传它就行。
                debuggable: 这个类的必填参数是否都能经 run_operation 传入。为 true 表示可以用 run_operation 运行它。为 false 表示至少有一个必填参数 run_operation 传不了,这种 operation 只在代码里由别的代码使用,不能从这里单独运行。它只看必填参数:不是必填的参数传不了,不影响这个值。
            查到多个同名类时。这时 op_id 只传了类名,而类名相同的 operation 有多个。返回全部候选,由调用方来挑:
                ambiguous: 恒为 true。
                count: 候选的个数,和 matches 的条数相同。
                matches: 全部候选,按完整定位标识排序。每项是一个候选类的完整描述,字段(含 params 每一项里的字段)和上面「只查到一个类时」列的一样,这里不重复。逐个读 docstring,挑出要用的那一个,把那一项的 op_id 传给 run_operation。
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

        describe_operation 看有哪些构造参数、每个参数该怎么传;本工具看节点怎么流转
        (怎么走、失败走哪、在哪里收尾),两者互补。改一个 operation 之前先看图了解
        现状,改完再看图核对;不运行就能查出编排上的错误,比如有的边写了图里没有的
        节点名、起点不止一个。按类名查不到是预期的:按类名查的那份清单和
        list_operations 列的是同一份,应用的类、基类、定义在 sr_od.operations 和
        sr_od.application 这两个包以外的 operation 都不在里面。这几类要用完整定位标识查。

        Returns:
            按返回里有没有 ambiguous 字段分两种情况。

            只查到一个类时。这时 op_id 传的是完整定位标识,或者只传类名而类名相同的 operation 只有一个。返回这个类的节点流转图:
                op_id: 这个类的完整定位标识,由模块路径加类名组成。传进来的是类名时,这里给的也是完整定位标识。
                class_name: 这个类的类名,是 op_id 的最后一段。
                module: 定义这个类的模块路径,是 op_id 去掉最后一段类名后剩下的部分。
                start_node: 起点节点的节点名,运行时从它开始往下走。代码里没有把任何节点标成起点时,取唯一一个没有边指向它的节点。没有值表示定不出唯一的起点,这时 diagnostics 里有一条 level 为 error 的记录说明原因。有一种情况除外:这个类一个节点都没有(比如节点都写在子类里的父类),这时没有值,也不会有 error 记录。
                node_count: 节点的个数,和 nodes 的条数相同。
                edge_count: 边的个数,和 edges 的条数相同,包括来源节点找不到的那些边。
                flow: 把节点和边画成文字的流转图。第一行是类名、节点数、边数和起点,第二行是图例。后面一个节点一行,节点下面缩进列出从这个节点出发的每条边,括号里是走这条边的条件:成功、失败指这个节点是成功返回还是失败返回;带「status=」的,还要求返回的状态文字正好是等号后面的;带「兜底」的是兜底边。精确规则见 edges。节点按从起点出发走到的先后排,从起点走不到的节点排在最后。行首的 [起点] 表示这个节点被判成了起点,起点不止一个时会有多个节点都带它。节点行里的 method 是定义这个节点的方法名。行尾的 [终点] 表示这个节点没有出发的边,[不可达] 表示从起点走不到它。「←入:」表示有两条或更多的边指向这个节点,冒号后面是来源节点。「←✗不存在的来源」表示有一条边指向这个节点,但那条边写的来源节点名在图里找不到。
                mermaid: 传 mermaid=true 才有值,是同一张图用 mermaid 语法写的流程图源码,可以交给支持 mermaid 的工具画成图;不传时没有值。节点按 flow 里的先后从 1 开始编号。来源节点找不到的边,画成一个名字前带 ✗ 的节点。起点、走不到的节点、这种节点分别用 start、unreachable、missing 三种样式标出。
                nodes: 全部节点的清单,顺序和 flow 一样,从父类继承来的节点也在里面。两个方法用了同一个节点名时会有两项,靠 method 区分。每项有:
                    cn: 节点名,和 flow、edges 里的节点名是同一个名字。
                    method: 定义这个节点的方法名。这个节点具体做什么,去看这个方法的代码。
                    is_start_node: 代码里有没有把这个节点标成起点。它只反映代码里写没写,不是这次判定的起点:代码里没标时全部是 false,而真正的起点看 start_node。
                    timeout_seconds: 进入这个节点后最多允许多少秒。超过后,这个节点再执行时直接按超时失败。没有值表示这个节点不单独限时间。
                    node_max_retry_times: 这个节点最多重试几次。重试次数用完还要求重试时,按失败处理。
                    reachable: 从起点能不能走到这个节点。为 false 表示运行时不会执行到它,diagnostics 里会有一条 warn 记录。整个图找不到起点时例外:这时全部是 false,不逐个报。
                edges: 全部边的清单,每条边是一条跳转规则:from 节点返回后,按下面几项的条件挑一条边,跳到它指向的 to 节点。同一个出发节点的边排在一起,组内的先后就是运行时挑选的先后,怎么挑见 ignore_status 一行。来源节点找不到的边排在最后。每项有:
                    from: 出发节点的节点名。没有值表示这条边写的来源节点名在图里找不到,那个名字写在 diagnostics 里 code 为 missing_node 的记录里。
                    to: 要跳到的节点的节点名。
                    success: 这条边属于哪个方向。为 true 是成功方向,from 节点返回成功时才看它;为 false 是失败方向,返回失败时才看它。
                    status: 这条边要匹配的状态文字。状态文字是节点返回时可以带的一段文字,就是节点代码里传给 round_success、round_fail 这些方法的 status。有值时,from 节点返回的状态文字和它完全一样,这条边才算对得上。没有值时,from 节点返回时不带状态文字,这条边才算对得上。
                    ignore_status: 为 true 表示这条是兜底边。运行时在同一个方向上从头往后找第一条对得上的边,找到就走它,兜底边和别的边一样参与挑选。一条都对不上时,走排在最后的那条兜底边。为 false 的边只能靠对得上来走,不做这种补位。兜底边也没有时,整个 operation 就按这次的返回结束。
                diagnostics: 只读代码、不运行就查出来的编排结构问题,每项一条,error 级的排在 warn 级的前面。空列表表示没查出编排结构上的问题;节点里的代码写得对不对,本工具不检查。每项有:
                    level: 严重程度。error 表示编排有错,这个 operation 一运行就在初始化阶段失败,要先修。warn 表示结构有可疑的地方,能运行,但效果可能不是想要的。
                    code: 问题的种类名。error 级有四种:missing_node 是边写了图里没有的节点名,duplicate_node_name 是两个方法用了同一个节点名,multiple_start 是起点不止一个,no_start 是找不到起点。warn 级有三种:unreachable_node 是节点从起点走不到,duplicate_fallback_edge 是同一个节点的同一个方向有多条兜底边,edge_on_non_node 是方法写了 @node_from 却没有 @operation_node、这条边不生效。查的是父类、它引用的节点写在子类里时,也会报 missing_node。
                    message: 问题的文字说明,写着涉及哪个节点、哪个方法、哪条边。
                notes: 固定的读图说明,每次调用都一样,和查的是哪个 operation 无关。
            查到多个同名类时。这时 op_id 只传了类名,而类名相同的 operation 有多个。返回全部候选,由调用方来挑:
                ambiguous: 恒为 true。
                count: 候选的个数,和 candidates 的条数相同。
                candidates: 全部候选的完整定位标识,已经排好序。从中挑出要用的那一个,把它作为 op_id 再查一次。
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
        args: Annotated[dict | None, Field(description="构造参数,写成字典:键是参数名,值只能是文字、数字、true 或 false、null、列表、字典这些普通的值。每个参数具体能传什么、怎么传,以 describe_operation 返回的 params 为准;不传表示没有参数")] = None,
        block: Annotated[bool, Field(description="False=立刻返回,用 get_run_status 查进度(默认);True=等运行结束才返回,等多久没有上限,客户端可能先超时、拿不到这次返回")] = False,
    ) -> RunStartOut | RunFinishOut:
        """按 op_id 运行一个 operation,运行它要用的参数由 args 传入。操作类(会控制游戏,具体做什么由运行的那个 operation 决定)。
        以当前激活实例运行;换账号用 switch_instance。

        单个 operation 用本工具;全套用 run_one_dragon;单个应用用
        run_standalone_app。短名命中多个同名类时拒绝并列出候选(防误运行);
        复杂参数先用 describe_operation 看参数与传法。单跑道:本服务已有运行在跑,
        或游戏窗口被别的程序占着时,这次启动会被拒(RunStartRefusedError),拒绝的
        文字写明是哪一种。前一种可先 stop_run 停掉再重试;后一种 stop_run 停不了
        对方,等它结束再重试。读游戏画面用 analyze_screen(手动局里它会
        先移鼠标光标、再写对局状态,不是只读工具;有运行在跑时只回识别结果),
        别为拿数据造读数 op——op 占单跑道,不是读数接口。

        Returns:
            block 为 false 时。这时立刻返回,只表示运行已被受理、交给后台执行。成没成要用 get_run_status 查:
                app: 这次启动的是什么的名字,也就是这次运行的那个 operation 的显示名,没有显示名时是它的类名。它不是传入的 op_id:这里不带模块路径,这个 operation 有显示名时,和 op_id 里的类名也不一样。它由后台线程填上。为 null 表示后台线程还没走到填名字的那一步:可能是返回的那一刻还没填上,也可能是运行在这一步之前就结束了,之后一直是 null。是哪种,看 get_run_status 的 state 和 last_status。
                started_at: 运行被受理的时刻,本机本地时间,不带时区标记。可以拿它在运行日志里定位本次运行的起点。日志每行开头的时间也是本机本地时间,但只有时、分、秒,不带日期。所以不能拿 started_at 这一整串去搜日志,只用它时、分、秒的那一段,去找从这个时刻起出现的日志行。
            block 为 true 时。这时等这个 operation 结束才返回。operation 可能跑很久,客户端等不了这么久时,会在超时后拿不到这次返回,运行本身照常跑完;拿不准时用 block 为 false 发起,再用 get_run_status 等它结束。还有一种情况也是这次调用拿不到返回,而 operation 照常跑完:这个 operation 给出的结果数据里有转不成 JSON 的东西(程序里自己定义的类的对象常常转不了),这时这次调用以报错收场,报错文字里有 Unable to serialize unknown type。这种报错不表示这个 operation 没跑,它已经结束了,做成了还是没做成用 get_run_status 查。不要一看到报错就当成没跑成去重跑:它可能已经做完了,重跑可能把游戏里的动作再做一遍。以后运行这种 operation,用 block 为 false 发起就不会这样报错:
                success: 这次 operation 是否成功结束。运行中途被停止时也是 false,这时看 status。为 true 表示这个 operation 按自己的流程正常结束了。用 get_run_status 查到的 state 为 success,也是同一个意思。
                status: 结果文字。成功时是「operation 运行成功」。这时这个 operation 自己返回的状态文字不在这次返回里,要用 get_run_status 查 last_status 才看得到。失败时以「operation 运行失败: 」开头,冒号后面是失败原因。冒号后面以「start_running 失败」开头的,表示这次运行在正式开始之前就被拦下了,这个 operation 没有运行。它后面括号里写着「游戏窗口被他进程占用」的,是有别的程序正在操作这个游戏窗口,等那个程序结束再重试,后面是占用者的说明。括号里写着「有其它运行」的,字面意思是还有别的运行没结束;但本服务同一时刻只跑一个运行,真有运行在跑时这次调用在更早一步就被拒了,正常情况下走不到这里。所以见到这一句,不要按「等别的运行结束」处理,具体原因要去本服务的运行日志(.log/mcp_server.log)里看。冒号后面以「执行异常: 」开头的,表示节点以外的代码抛了异常,后面是异常的文字。创建这个 operation 时就出了错是这一种,这时它同样还没有开始运行;开始运行前的准备步骤,或者运行结束后的收尾步骤出了错,也是这一种。节点里出的错不走这一种,是下一种。冒号后面是「异常」的,表示运行这个 operation 的某个节点时出了错,重试次数用完仍然出错,才按失败结束;出的是什么错,要去这个日志里看。冒号后面以「已停止」开头的,表示运行是中途被停止的,方括号里是停止的来源,各个取值的意思见 get_run_status 的 last_status 一行。其余情况,冒号后面是失败说明,多数是这个 operation 自己给出的,内容随 operation 和出错的步骤而定;不随 operation 变的固定文字还有「执行超时」和「初始化失败」。失败停在哪一步,这次返回里没有,用 get_run_status 查 failed_node。冒号后面是 None 的,表示失败时没有给出原因,也是去这个日志里看。还有一种取值是「operation 运行结束,但未返回结果」,表示运行结束了,但没有拿到这个 operation 给出的结果,这时 success 是 false。
                data: 这个 operation 结束时自己给出的结果数据。给不给、给了什么、里面各个键是什么意思,都随 operation 而定,本工具不附带说明,要看这个 operation 自己的说明(describe_operation 返回的 docstring)。不给时是 null,这只说明它没有给数据,不表示运行出了问题;成功和失败时都可能有值。只有货币战争里执行一步动作的 operation 是例外,它给出的结果由本工具整理成固定四个键:
                    predicted_next_screen: 按货币战争对局模型的推算,这个动作做完、画面稳定下来后游戏会停在哪个画面,值是画面建档里的画面名。它不是从游戏画面上读出来的,实际停在哪个画面,以下一次 analyze_screen 认出的结果为准。打开武装箱、星徽秘典这类开件动作,给出的是弹窗收起后的底层画面,不是那个弹窗,会弹出什么看 pending_overlays。结算确认、免战跳过,给出的是按接下来节点的类型推算出来的画面,进入新节点时先弹出来的投资策略三选一不在里面。空字符串表示这一局已经结束,后面没有画面了。
                    trigger: 这次动作在货币战争对局模型里对应的名字。空字符串表示这个动作在模型里没有对应的名字。
                    slots: 这次动作涉及的位置编号,都从 1 开始数。打开星徽秘典、武装箱时,是被点开的那个备战栏位置;刷新投资策略、投资环境时,是被刷新的投资卡槽位置;其余动作是空列表。
                    pending_overlays: 这个 operation 结束时,按货币战争对局模型的记账还挂着、没处理掉的弹窗,按登记的先后排。它是模型记下来的账,不是从游戏画面上读到的。没有待处理的弹窗时是空列表;为 null 表示取不到这一局的对局状态,不等于没有弹窗。每项有:
                        kind: 弹窗的种类,同一种弹窗只会记一条。取值固定五种:planner 是银狼升星,star_tome 是星徽秘典四选一,box_card 是武装箱四选一,expert_invite 是专家邀请函五选一,aha 是阿哈简易装备选择。
                        screen_name: 这个弹窗对应的画面名,是画面建档里的名字。只有 aha 没有自己的画面,这里给的是它底下的备战画面的名字。
                        slot: 只有星徽秘典弹窗和武装箱弹窗有值,是被点开的那个备战栏位置,从 1 开始数;其余弹窗都是 null。专家邀请函弹窗也是打开占着备战栏位置的书册卡时登记的,但登记时不记位置,所以同样是 null。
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
