"""MCP 账号实例工具：列出账号实例、切换当前激活实例。

业务全部在 ``SrBackendContext`` 的同名方法里，工具函数只做委托与输出模型转换。
账号口径（账号相关工具都作用于当前激活实例、运行中实例不变、工具不接账号参数）
见 od-dev-write-backend skill §1.5。
"""
from collections.abc import Callable
from typing import Annotated

from pydantic import Field

from sr_od.backend.backend_context import SrBackendContext
from sr_od.backend.schemas import InstanceListOut, InstanceOut


def make_list_instances(backend: SrBackendContext) -> Callable[[], InstanceListOut]:
    """构造 ``list_instances`` tool。"""
    def list_instances() -> InstanceListOut:
        """列出全部账号实例和本服务当前作用的下标。观察类(只读,不改任何状态)。

        账号实例是一个游戏账号对应的一份配置目录,下标 N 对应 config/0N。配置里标了「启用」的那个账号实例
        叫当前激活实例,也就是软件界面上标着「当前」的账号。配置、运行、米游社这类账号相关工具都作用于
        当前激活实例;要换账号用 switch_instance。有运行在进行时,本服务作用的实例不跟着当前激活实例变。

        Returns:
            current_instance_idx: 本服务当前作用的账号实例的下标,账号相关工具此刻作用的就是这个账号。instances 里哪个账号的 active 为 true,它就是那个账号的下标。有运行在进行时,界面上换了启用的账号,它也不跟着换。一个 true 都没有时,它是本服务上一次作用的账号,这个账号可能已经被删掉、不在 instances 里。
            instances: 全部账号实例,按新建的先后排列,新建的排在最后,不是按下标从小到大排。没有运行在进行时,每次调用前本服务都会重新读配置文件,这里是最新的账号名单。有运行在进行时本服务不重新读配置文件,运行期间在界面上加过账号、删过账号、改过名字、换过启用的账号,这里都还是旧的。要等运行结束后再调用才会更新。每项有:
                idx: 账号实例的下标,从 1 开始数。切换账号时把它原样传给 switch_instance 的 instance_idx。账号删掉以后,它的下标会分给之后新建的账号。
                name: 账号的名字,就是界面上「多账户管理」里给这个账号填的文字。名字只是给人看的,可以重复,也可以是空的,要指向某个账号时用 idx。
                active: 这个账号是不是启用的账号,也就是界面上标着「当前」的那个。列表里最多只有一个为 true。一个 true 都没有,表示配置文件里没有启用任何账号,比如启用着的账号被删了。
        """
        return InstanceListOut.from_backend(backend.list_instances())
    return list_instances


def make_switch_instance(backend: SrBackendContext) -> Callable[[int], InstanceOut]:
    """构造 ``switch_instance`` tool。"""
    def switch_instance(
        instance_idx: Annotated[int, Field(description='目标账号实例的下标,取 list_instances 返回的 idx')],
    ) -> InstanceOut:
        """切换当前激活的账号实例,之后账号相关工具(配置、运行、米游社)都作用于新实例。
        操作类(会改配置文件)。账号实例和当前激活实例是什么,见 list_instances 的说明。

        目标已是启用实例时直接返回,不写配置文件。有运行在进行时拒绝切换
        (InstanceSwitchError,先 get_run_status 查状态,必要时 stop_run 后重试)。
        切换途中报错时启用标记可能已经写进配置文件,先用 list_instances 确认当前启用的实例,再决定要不要重试。
        切换与界面上点「启用」是同一个入口,会把启用标记写进配置文件。界面不会自动显示新账号,要重新打开才显示;
        界面重新打开之前不要在界面上改账号列表和运行设置,否则界面保存时会把旧的启用标记写回。
        切换后截图与点击类工具作用于新账号的游戏窗口,输入方式也随新账号的配置切换。

        Returns:
            idx: 切换到的账号实例的下标,和传进来的 instance_idx 一样。下标从 1 开始数,下标 N 对应配置目录 config/0N。
            name: 切换到的账号的名字,就是界面上「多账户管理」里给这个账号填的文字。名字只是给人看的,可以重复,也可以是空的,要指向某个账号时用 idx。
            active: 这个账号是不是启用的账号,也就是当前激活的账号实例,界面上标着「当前」的就是它。切换成功后它一定是 true,不管是刚刚切换过去的,还是本来就启用的。
        """
        return InstanceOut.from_backend(backend.switch_instance(instance_idx))
    return switch_instance
