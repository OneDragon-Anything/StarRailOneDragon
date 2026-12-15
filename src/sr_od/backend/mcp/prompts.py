"""MCP 引导内容注册:instructions(server 级)+ prompts(user-controlled)+ help tool(prompt 的 tool 镜像)。

三通道分工(MCP 协议对应;可见性均为客户端实现行为,非协议强制——spec 用 Optional/MAY):
- ``instructions``:server 级「用户手册」,握手时返回;客户端**可选**注入 system prompt
  (协议 Optional/MAY;Claude Code 等会注入)。只放跨工具全局口径(截图分辨率/坐标
  与矩形格式/各工具共有的返回外层字段);操作指引归各 tool 描述与 usage guide,不重复。
- ``prompts``(``@mcp.prompt()``):协议设计为 user-controlled(终端用户在 UI 手动选)。
  是否展示给模型由客户端决定;Claude Code 映射成 slash command,智能体平时不自动看到。
- help tool(``list_mcp_usage_guides`` / ``get_mcp_usage_guide``):prompt 模板的 tool 镜像,
  给智能体一个 ``--help`` 入口(客户端通常把 tools 暴露给模型,弥补 prompts 不一定可见)。

模式差异(开发者 / 使用者)走 guide item 的 ``mode`` 字段分流,不进 instructions
(instructions 是 server 级全局、启动时定,不支持运行时按消费者切;且两套会膨胀违背精炼)。
工具层的模式分流(server 启动参数 player/dev)沿用同一对概念:玩家模式隐藏
dev 向 guide 项 + 开发专属工具(名单见 ``mcp/app.py`` 的 ``DEV_ONLY_TOOLS``)。
"""

from typing import Annotated

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from sr_od.backend.mcp.modes import MCP_MODE_PLAYER


def render_instructions() -> str:
    """生成 server 级 instructions(跨工具全局口径:截图分辨率/坐标与矩形格式/位置编号/各工具共有的返回外层字段)。"""
    return """星穹铁道一条龙MCP说明:

- 游戏画面相关的截图，分辨率/坐标系统一使用 1920*1080
- 描述矩形区域时，统一使用 (x1, y1, x2, y2)
- 货币战争按位置编号的读数字段与工具参数统一叫 slot（从 1 开始数，直接透传，不做加一减一换算）；元素内点击坐标统一叫 cx、cy
- 账号实例是一个游戏账号对应的一份配置目录。配置里标了「启用」的那个账号实例叫当前激活实例，也就是软件界面上标着「当前」的账号。配置、运行、米游社这类和账号有关的工具都作用于当前激活实例；要换账号，用 switch_instance。有运行在跑的时候，本服务在这次运行里作用的账号不会跟着变。

- 返回结果带 status（结果状态）、message（提示文字）、data（结果本体）三个字段的工具：character_lookup、cone_lookup、relic_lookup，和 mys_ 开头的五个工具（mys_login、mys_logout、mys_get_characters、mys_get_roster_detail、mys_evaluate_relic_substats）。
  - 这三个字段每次都有。没有内容时，值是 null。
  - data 里具体放什么，看各工具自己的说明。
  - status 的取值按工具家族分成两套。个别工具还有只属于它自己的取值。每个工具实际会返回哪几种，以它自己的说明为准。
  - 游戏资料查询这一族（character_lookup、cone_lookup、relic_lookup），status 有三种。这一族的 message 在 success 时是 null，在另外两种状态下是一句说明原因的文字。
    - success：查到了。结果在 data 里。
    - ambiguous：查询词匹配到多个。工具不替你选。候选名字在 data.candidates 里。从中挑出要查的那个。用它的官方全名重查。
    - not_found：没有结果可返回。data 是 null。原因写在 message 里。按原因改了再查。原因不一定是名字对不上。查询词是空的，也是 not_found。character_lookup 和 cone_lookup 开了 list_all 时不看查询词，不受这一条影响。
  - 米游社账号数据这一族（mys_ 开头的五个工具），多数工具都会返回的 status 有四种：
    - success：做成了。message 是一句简短说明。取到数据时，数据在 data 里。
    - error：没做成。data 是 null。原因写在 message 里。按 message 处理。
    - verification_required：需要先完成人机验证。这次没有取到数据。data.url 是验证页地址。
    - session_expired：登录已过期。data 是 null。本机数据不受影响。
    - 三个取数工具（mys_get_characters、mys_get_roster_detail、mys_evaluate_relic_substats）遇到下面这几种情况时的处理：
      - 需要人机验证(verification_required)：之前调用 mys_login 时米游社要求人机验证，使用者还没有完成，登录没有完成。验证页由 mys_login 在本机临时提供，不是米游社网站的页面;取数工具不会打开它，页面没有打开时把地址交给使用者在浏览器里打开。使用者完成验证后，登录会在后台自动继续;之后调一次取数工具确认结果:验证通过，才向米游社取数据;验证没有通过，那一次调用返回 error，并且只返回那一次。使用者在验证页取消验证时，这次登录作废，之后的返回里看不出有过这次取消，登录还是没有完成，要重新调用 mys_login。
      - 登录过期(session_expired)：可能是米游社这次明确说登录失效了，也可能是本机的登录会话之前就记了过期标记、这次根本没有向米游社发请求。过期标记记下之后，取数工具不再向米游社发请求，一直返回这个状态，直到调用 mys_login 重新登录成功。
      - 连续 3 次验证没通过：不会当场返回，而是记下来，等之后调用任何一个取数工具时，才以 error 返回，并且只返回这一次;返回它的那次调用没有向米游社取数据。
      - 取数返回错误码 1034：米游社要求先做风控验证。这种验证本版本没有实现，不会有验证页，只能稍后重试或反馈。
- 货币战争的七个查询工具不用上面那套三个字段：cw_char_lookup、cw_trait_lookup、cw_equip_lookup、cw_item_lookup、cw_invest_lookup、cw_spot_light_lookup、cw_affix_lookup。
  - 它们的返回只有 status 和 matches（命中的条目列表）两个字段。
  - 它们的 status 也只有 success、ambiguous、not_found 三种：
    - success：查到了。条目在 matches 里。开了 list_all 列清单时，没有条目也是 success，这时 matches 是空列表。
    - ambiguous：匹配到多条。matches 里是全部命中的条目。条目可以直接用。
    - not_found：没查到。matches 是空列表。没开 list_all 时，查询词没传，或者是空的，也是 not_found。
- 运行类工具（open_game、run_one_dragon、run_standalone_app、run_operation、get_run_status）共用的几件事：
  - block 参数（只有四个启动类工具有，get_run_status 没有）：传 false 立刻返回，只表示运行已被受理，成没成要用 get_run_status 查；传 true 等运行结束才返回，等多久没有上限，客户端可能先超时、拿不到这次返回，而运行照常跑完。可能跑很久的运行，用 false 发起、再用 get_run_status 等它结束。
  - 单跑道：启动类工具启动时，本服务已有运行在跑、或游戏窗口被别的程序占着，启动会被拒（RunStartRefusedError），拒绝文字写明是哪种。前者可先 stop_run 停掉再重试；后者 stop_run 停不了对方，等它结束再重试。
  - 结果文字里固定写好的几种，出现在失败时的 status 和 get_run_status 的 last_status 里：「异常」=某个节点里的代码出错，重试用完仍错，细节查运行日志（.log/mcp_server.log）；「执行异常: 」开头=节点以外的代码抛了异常（如开始运行前的准备步骤、结束后的收尾步骤），冒号后是异常文字；「执行超时」=总时长或某个节点停留超上限；「初始化失败」=正式开始前的初始化就失败，一步没跑；「start_running 失败(原因)」=开始前被拦下，运行没有启动；「应用未启动: 」=应用没能启动，冒号后是原因；「应用运行失败: 」=应用没能启动或创建应用时出错，细节查日志；原因写「游戏窗口被他进程占用」的，等那个程序结束再重试，括号里是占用者的说明；没给出失败原因（文字是 None）=去查运行日志；「已停止」开头、方括号里是停止来源=运行是中途被停止的，来源：mcp:stop_run=经 stop_run 或 HTTP 停的，hook=运行自带的自动停机检查停的，gui=软件界面上停的，guard=停止信号发出后运行还没自己退出、下一次操作游戏时会被拦下（具体来源查日志里带「已停止[guard:来源]」的那一行），unknown=没记录来源。其余文字多数是运行自己给出的，照文字意思处理，拿不准查日志。"""



def render_check_status_guide() -> str:
    """生成状态检查提示词。"""
    return """请按以下顺序检查星穹铁道一条龙当前状态：

1. 调用 `get_run_status`，确认是否已有后台任务正在运行。
2. 调用 `check_game_window`，确认游戏窗口是否存在、是否激活、缩放是否正常。
3. 如需要判断当前画面，再调用 `analyze_screen` 获取 OCR 与画面匹配结果。
4. 汇总时明确说明：运行状态、窗口状态、当前画面判断，以及下一步建议。
"""


def render_run_one_dragon_guide() -> str:
    """生成一条龙运行提示词。"""
    return """请按以下顺序运行星穹铁道一条龙：

1. 调用 `get_run_status`，如果已有任务在 running，先向用户说明当前任务，不要重复启动。
2. 调用 `check_game_window`。如果游戏窗口不可用，调用 `open_game(enter=True, block=True)` 进入游戏。
3. 调用 `run_one_dragon(block=False)`，按软件界面当前配置启动完整一条龙。一条龙跑哪些账号实例，由它自己的「运行实例」设置决定。设成「全部实例」（默认）时，跑的是所有选了「一条龙中运行」的账号实例。设成「仅运行当前」时，只跑当前激活的账号实例。跑的顺序等规则，看 run_one_dragon 的说明。
4. 周期性调用 `get_run_status`，直到状态不再是 running，或用户要求停止。
5. 只有用户明确要求中断时，才调用 `stop_run`。
6. 最终汇总应用名、最终状态、失败节点或结果文本、耗时。
"""


def render_run_standalone_app_guide(app_id: str | None = None) -> str:
    """生成独立应用运行提示词。

    Args:
        app_id: 要运行的应用 ID；为空时使用当前激活实例里选中的独立应用。
    """
    target = "`run_standalone_app(app_id=None, block=False)` 启动独立应用，运行的是当前激活实例里在「应用运行」中选中的应用"
    if app_id:
        target = f"`run_standalone_app(app_id={app_id!r}, block=False)` 启动独立应用"
    return f"""请按以下顺序运行星穹铁道独立应用：

1. 调用 `get_run_status`，如果已有任务在 running，先向用户说明当前任务，不要重复启动。
2. 调用 `list_applications`，确认当前激活实例可运行的独立应用列表。
3. 如果用户没有指定应用，使用当前激活实例里在「应用运行」中选中的应用。
4. 调用 {target}。
5. 周期性调用 `get_run_status`，直到状态不再是 running，或用户要求停止。
6. 只有用户明确要求中断时，才调用 `stop_run`。
7. 最终汇总应用名、最终状态、失败节点或结果文本、耗时。
"""


def render_dev_validate_op_guide() -> str:
    """生成开发者 op 实操验证指南(dev 模式;走 tool,不做 prompt)。"""
    return """验证一个 operation(如战斗 op)的实操流程:

1. 经 daemon 启动 MCP server(必须在交互桌面会话,否则输入注入失败)→ 客户端 /mcp 重连。
2. 导航到目标画面(大世界 → 对应入口),用 analyze_screen 确认到达。
3. list_operations / describe_operation 确认 op_id 与参数。
4. run_operation(op_id=..., args=..., block=True) 跑;跑完看返回 status。跑得久的操作单元(比如要等一场战斗打完的)不要传 block=True:客户端 30 秒就超时、拿不到返回数据,运行照常跑完,用不阻塞的方式发起、再用 get_run_status 等它结束。
5. 战斗 op 边界:op 只到「判断战斗结束返回 status」,结束后操作(领奖/撤退/进下一层)交外层 —— op 返回后看 status 决定下一步,别以为跑完就全完事。
6. 验证:op 返回后 analyze_screen / 视觉看画面是否符合预期;失败查 server 运行日志(.log/mcp_server.log)看节点流转卡哪。
7. 改了 op 代码 → 经 daemon 重启 server(清 Python import 缓存)+ 重连,否则跑的是旧代码。"""


def list_prompt_guides() -> list[dict[str, str]]:
    """列出可通过 help tool 获取的操作指南(help 目录;user 模式项也有对应 prompt,dev 模式项只走 tool)。"""
    return [
        {
            "name": "sr_check_status",
            "title": "星穹铁道状态检查",
            "description": "检查运行状态、游戏窗口和当前画面。",
            "arguments": "",
            "mode": "user",
        },
        {
            "name": "sr_run_one_dragon",
            "title": "运行星穹铁道一条龙",
            "description": "按软件界面当前配置启动一条龙并轮询状态。一条龙跑哪些账号实例，由它自己的「运行实例」设置决定。设成「全部实例」（默认）时，跑的是所有选了「一条龙中运行」的账号实例。设成「仅运行当前」时，只跑当前激活的账号实例。",
            "arguments": "",
            "mode": "user",
        },
        {
            "name": "sr_run_standalone_app",
            "title": "运行星穹铁道独立应用",
            "description": "选择或使用当前激活实例里选中的独立应用，启动后轮询状态。",
            "arguments": "app_id: str | None",
            "mode": "user",
        },
        {
            "name": "sr_dev_validate_op",
            "title": "开发者-op 实操验证",
            "description": "用 run_operation 实操验证 op、看节点流转、视觉验证、战斗 op 边界。",
            "arguments": "",
            "mode": "dev",
        },
    ]


def render_prompt_guide(name: str, app_id: str | None = None) -> str:
    """按名称渲染操作指南。

    Args:
        name: 指南名称。
        app_id: 独立应用 ID，仅 ``sr_run_standalone_app`` 使用。

    Returns:
        操作指南文本；未知名称返回可用名称提示。
    """
    if name == "sr_check_status":
        return render_check_status_guide()
    if name == "sr_run_one_dragon":
        return render_run_one_dragon_guide()
    if name == "sr_run_standalone_app":
        return render_run_standalone_app_guide(app_id)
    if name == "sr_dev_validate_op":
        return render_dev_validate_op_guide()
    names = ", ".join(item["name"] for item in list_prompt_guides())
    return f"未知指南: {name}。可用指南: {names}"


def register_prompts(mcp: MCPServer) -> None:
    """把星穹铁道一条龙常用操作 prompt 注册到 MCPServer(仅 user 模式项;dev 走 tool)。

    prompts 协议上 user-controlled(给人手动选),智能体平时看不到;
    对应内容同时由 ``register_prompt_tools`` 做 tool 镜像供智能体主动取。
    """

    @mcp.prompt(
        name="sr_check_status",
        title="星穹铁道状态检查",
        description="检查游戏窗口、画面识别与当前后台运行状态。",
    )
    def sr_check_status() -> str:
        """生成状态检查提示词。"""
        return render_check_status_guide()

    @mcp.prompt(
        name="sr_run_one_dragon",
        title="运行星穹铁道一条龙",
        description="按软件界面当前配置启动一条龙，并持续查询运行状态。一条龙跑哪些账号实例，由它自己的「运行实例」设置决定。设成「全部实例」（默认）时，跑的是所有选了「一条龙中运行」的账号实例。设成「仅运行当前」时，只跑当前激活的账号实例。",
    )
    def sr_run_one_dragon() -> str:
        """生成一条龙运行提示词。"""
        return render_run_one_dragon_guide()

    @mcp.prompt(
        name="sr_run_standalone_app",
        title="运行星穹铁道独立应用",
        description="选择或使用当前选中独立应用，启动后持续查询运行状态。",
    )
    def sr_run_standalone_app(app_id: str | None = None) -> str:
        """生成独立应用运行提示词。"""
        return render_run_standalone_app_guide(app_id)


def register_prompt_tools(mcp: MCPServer, mode: str = MCP_MODE_PLAYER) -> None:
    """把 prompt 模板以普通 MCP tool 形式暴露,便于智能体发现。

    Args:
        mcp: MCPServer 实例。
        mode: 运行模式。玩家模式目录与读取均只覆盖 user 项(dev 向指南
            按未知名称处理);开发模式全量。
    """
    player_only = mode == MCP_MODE_PLAYER

    def _visible_guides() -> list[dict[str, str]]:
        """玩家模式只回 user 项;开发模式全量(guide item 的 mode 字段分流)。"""
        guides = list_prompt_guides()
        return [g for g in guides if g.get('mode') == 'user'] if player_only else guides

    def _is_visible(name: str) -> bool:
        """指南名在当前模式下是否可见(玩家模式 dev 项按未知处理)。"""
        return any(g['name'] == name for g in _visible_guides())

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="列出操作指南"))
    def list_mcp_usage_guides() -> list[dict[str, str]]:
        """列出本服务可用的操作指南,相当于帮助目录。观察类(只读,不改任何状态;不需要登录与游戏在线)。

        不知道有哪些指南、指南名该填什么时,先调它。清单是程序里固定写好的,不读配置文件,
        和账号无关。指南的内容用 get_mcp_usage_guide 读。
        本服务以玩家模式启动时,只列面向普通使用者的指南;以开发模式启动时,面向开发者的
        指南也列出来。清单里的指南名,就是 get_mcp_usage_guide 现在认得的全部指南名。

        Returns:
            操作指南的清单,每项是一份指南。每项有:
                name: 指南名。读这份指南时,把它原样填进 get_mcp_usage_guide 的 name 参数。
                title: 指南的中文名字。它只是给人看的,读指南时用 name,不用它。
                description: 这份指南是教人做什么的简短说明。
                arguments: 读这份指南时用得到的参数,每个参数写着参数名和它的类型。用到哪个参数,就把它的参数名传给 get_mcp_usage_guide 的同名参数。空字符串表示读这份指南不用传参数。
                mode: 这份指南面向谁。user 面向普通使用者,教的是运行一条龙、运行独立应用这类事;dev 面向开发者,教的是验证 operation、调试这类事。
        """
        return _visible_guides()

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="读取操作指南"))
    def get_mcp_usage_guide(
        name: Annotated[str, Field(description="指南名称,可先调 list_mcp_usage_guides 查看")],
        app_id: Annotated[str | None, Field(description="独立应用 ID,仅 sr_run_standalone_app 使用")] = None,
    ) -> str:
        """读取一份操作指南,相当于查某一件事该怎么一步步做。观察类(只读,不改任何状态;不需要登录与游戏在线)。

        指南是一段事先写好的文字,按顺序写着做完一件事要调用哪些工具。本工具只把这段文字
        取回来,不执行里面的步骤。

        Returns:
            按 name 是不是 list_mcp_usage_guides 列出的指南名,返回的文字分两种。

            是的时候。返回这份指南的正文。同一份指南每次返回的都一样,只有 sr_run_standalone_app 例外,它的第 4 步随 app_id 变:传了 app_id,写的是运行这个应用;没传,或者传的是空字符串,写的是运行当前激活实例里选中的独立应用。

            不是的时候。返回一句以「未知指南」开头的提示,后面列出现在能读的全部指南名,和 list_mcp_usage_guides 列的一样。这是正常的返回,不是报错。可能是名字写错了,也可能是本服务以玩家模式启动,而读的是面向开发者的指南。提示里看不出是哪一种。从列出的指南名里挑一个再读。
        """
        if not _is_visible(name):
            names = ", ".join(item["name"] for item in _visible_guides())
            return f"未知指南: {name}。可用指南: {names}"
        return render_prompt_guide(name, app_id)
