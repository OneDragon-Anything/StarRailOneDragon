"""游戏配置 MCP 工具:update_game_config(语言 / 游戏路径,白名单键)。

与通用配置工具(make_set_config,按 app_id 路由到 ApplicationConfig 体系)的
分界:本工具面向 **框架级游戏配置** —— ``game_config.lang``(文本语言,
窗口标题/i18 默认语言/OCR 阈值表的状态源)与 ``game_account_config.game_path``
(游戏安装路径,启动器定位用)。这两个键不在 ApplicationConfig 体系内,
通用配置工具路由不到,故单独开白名单入口。

lang 语义边界:本工具改 **配置状态源**,并把跟着它取值的找窗口用的标题、默认语言
一起刷新,不动游戏内设置(游戏内切换走 ``SwitchLanguageOp``;用户手动在游戏内改语言后,
也用本工具校正配置)。
"""
import os
from typing import Annotated

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from one_dragon.utils.i18_utils import update_default_lang
from sr_od.backend.backend_context import SrBackendContext
from sr_od.backend.mcp.config_app import ConfigError

#: lang 合法值(与 ``GameLanguageEnum`` 一致)
_LANG_VALUES: dict[str, str] = {'cn': '简体中文', 'en': 'English'}


def register_game_config_tools(mcp: MCPServer, backend: SrBackendContext) -> None:
    """注册游戏配置工具(update_game_config;由 ``create_mcp_server`` 调用)。"""

    @mcp.tool(annotations=ToolAnnotations(title="更新游戏配置"))  # 操作类:写框架级配置
    def update_game_config(
        key: Annotated[str, Field(description="配置键,暂只支持 'lang'(游戏文本语言) 与 'game_path'(游戏安装路径)")],
        value: Annotated[str, Field(description="配置值;lang 取 'cn'/'en',game_path 取游戏安装目录绝对路径")],
    ) -> str:
        """更新游戏配置里的游戏文本语言(lang)或游戏安装路径(game_path),目前只能改这两项。操作类(写当前激活实例的配置文件;换账号用 switch_instance)。

        与通用配置工具(set_config)的分界:改应用级配置用 set_config,本工具只管框架级配置。
        本工具不动游戏内设置——游戏内切换语言走 SwitchLanguageOp;
        用户手动在游戏内改了语言后,也用本工具校正配置(key=lang)。
        改 lang 时,找游戏窗口用的标题、大地图上选星球/选传送点比对名字用的相似度门槛(OCR 阈值表)、画面建档和代码里找文字用的对照文字,调用之后马上按新语言取值。

        Returns:
            一句确认文字「已设置 key=value」;value 是传入值原样写出的,不是从配置里读回来的。
            key 是 lang 时:
                确认文字括号里的「配置与控制器窗口标题已同步」指 MCP 服务找游戏窗口时对照的标题,已换成新语言对应的那个;游戏窗口上的标题本身不会跟着变,还是原来的。
                value 和游戏现在显示的语言不一致时,从这次调用起找不到窗口(check_game_window 的 is_win_valid 为 false),之后运行 operation、应用和确认文字里让你运行的 SwitchLanguageOp,开头的窗口检查都不会通过,会转去打开并进入游戏;一致时照常找得到窗口。
                账号实例开了「自定义窗口标题」时,从这次调用起不再按自定义标题找窗口,改按新语言标题找;游戏窗口标题就是自定义那个时就找不到它。之后切换账号(switch_instance)或重启服务,按目标实例自己的设置重新定找窗口用的标题。
            key 是 game_path 时:
                只检查路径存在且是目录,没检查里面有没有游戏程序,确认文字不代表用这个路径能打开游戏。
                路径供打开游戏时用;这次调用不会打开游戏,也不动已经开着的游戏。
            软件界面开着时,界面内存里另有一份配置,不知道这次写入;界面之后保存会把那份配置整份写回文件,这次的改动就被盖掉。盖掉后 MCP 服务内存里仍是这次改动后的值;每次开始运行一条龙或独立应用前会重新读配置文件,那之后运行读到的才是文件里的值。
        """
        backend.align_active_instance()  # game_path 写实例级配置,先对齐到当前激活实例
        if key == 'lang':
            if value not in _LANG_VALUES:
                raise ConfigError(f"lang 只支持 {'/'.join(_LANG_VALUES)},实际: {value}")
            backend.ctx.game_config.lang = value
            # 控制器按自己记着的标题找窗口,配置的语言改了要跟着换——
            # 不换的话它还拿旧标题去找,而游戏窗口的标题已是新语言,找不到会触发
            # 「检测游戏窗口」的重新启动游戏兜底(误拉起第二个游戏实例)。
            backend.ctx.controller.set_window_title(backend.ctx.game_config.win_title)
            # 找画面文字用的对照文字按默认语言翻译,要和配置、窗口标题一起换——不换就还按旧语言找
            update_default_lang(backend.ctx.game_config.lang)
            return f'已设置 {key}={value}(配置与控制器窗口标题已同步;游戏内实际切换语言请运行 SwitchLanguageOp)'
        if key == 'game_path':
            if not os.path.isdir(value):
                raise ConfigError(f'路径不存在或不是目录: {value}')
            backend.ctx.game_account_config.game_path = value
            return f'已设置 {key}={value}'
        raise ConfigError(f"不支持的配置键: {key}(暂只支持 'lang'/'game_path')")
