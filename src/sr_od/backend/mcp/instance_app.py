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
        """列出全部账号实例和服务进程当前作用的下标。观察类(只读,不改任何状态)。

        账号实例是一个游戏账号对应的一份配置目录,下标 N 对应 config/0N。配置、运行、米游社
        这类账号相关工具都作用于当前激活实例;要换账号用 switch_instance。
        有运行在进行时当前激活实例不会变,此时 current_instance_idx 可能不是标了启用的那个。
        """
        return InstanceListOut.from_backend(backend.list_instances())
    return list_instances


def make_switch_instance(backend: SrBackendContext) -> Callable[[int], InstanceOut]:
    """构造 ``switch_instance`` tool。"""
    def switch_instance(
        instance_idx: Annotated[int, Field(description='目标账号实例的下标,取 list_instances 返回的 idx')],
    ) -> InstanceOut:
        """切换当前激活的账号实例,之后账号相关工具(配置、运行、米游社)都作用于新实例。
        操作类(会改配置文件)。

        目标已是启用实例时直接返回,不写配置文件。有运行在进行时拒绝切换
        (InstanceSwitchError,先 get_run_status 查状态,必要时 stop_run 后重试)。
        切换途中报错时启用标记可能已经写进配置文件,先用 list_instances 确认当前启用的实例,再决定要不要重试。
        切换与界面上点「启用」是同一个入口,会把启用标记写进配置文件。界面不会自动显示新账号,要重新打开才显示;
        界面重新打开之前不要在界面上改账号列表和运行设置,否则界面保存时会把旧的启用标记写回。
        切换后截图与点击类工具作用于新账号的游戏窗口,输入方式也随新账号的配置切换。
        """
        return InstanceOut.from_backend(backend.switch_instance(instance_idx))
    return switch_instance
