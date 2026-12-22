from dataclasses import asdict, dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from sr_od.backend.screen_match import ScreenMatch


@dataclass
class OcrText:
    """OCR 识别的单条文本。

    Attributes:
        text: 识别出的一条文字。
        pc_rect: 这条文字的位置框,在统一的 1920×1080 坐标系里;传图识别时是这张图自己的像素坐标。
    """

    text: str
    pc_rect: list[int]


@dataclass
class StateSync:
    """``analyze_screen`` 这一次写对局状态的结果:写没写进去、哪几格认不出。

    传输无关的数据类;MCP 输出模型 :class:`StateSyncOut` 与它同构。它整个为空
    (外层是 ``None``)表示这一次不适用——画面没有精准命中、精准命中的画面没有登记
    画面观察器、或观察器这一次不产生回执。实时帧和传图读的历史图都会给。

    可用(``written`` 为真):这一帧读到的观察已经写进对局状态;没读、判不了、或者读成全空的域
    保留上一次的值(候选名单例外:写带认不出格的新名单,认不出的格号看 ``unknown_slots`` 的
    ``options`` 键),``unknown_slots`` 里那个键是 null;有未知格时那些格子写的是「未知」。
    不可用(``written`` 为假):这一帧一步都没写,原因见 ``reason``。

    Attributes:
        written: 这一帧读到的观察有没有写进对局状态;有未知格(有东西但认不出)时也是 true。
        reason: ``written`` 为假的原因,为真时是 ``None``。通用的两句常量住在 ``cw_screen_observer``,
            个别画面自己的几句写在该画面观察器模块的顶部。不设「读数不完整」这一种:某个域没读到时
            照 bot 的规矩保旧值不写,整帧照写。
        unknown_slots: 这一帧写进状态的有东西但认不出的格子,以及哪几排这一帧没写。格子号从 1 数:
            备战席 1 到 9、前排 1 到 4、后排 1 到当帧格数;没有格子可判的画面为 ``None``。
            商店展开的画面(货币战争-备战-开商店)front、back 恒为 ``None``:那一帧这两排被面板挡住没读。
            带候选名单的画面多一个 ``options`` 键 = 写进对局状态的名单里认不出的卡位(1 基,从左数);
            这一帧名单没写时 ``options`` 是 ``None``。
    """

    written: bool
    reason: str | None = None
    unknown_slots: dict[str, list[int] | None] | None = None


@dataclass
class AnalyzeScreenResult:
    """画面识别结果,外加这一次写对局状态的结果(失败经异常通道上报,不占返回结构)。

    Attributes:
        ocr_texts: 整张画面上识别到的文字;没开 include_ocr 时为空。
        screens: 画面匹配结果;精准命中时只有 1 项,否则是若干候选。
        screenshot_path: 这次识别用的截图存到硬盘上的路径;没有存盘时为 None。
        extras: 认出的画面上额外读出来的内容;没有读数为 None
            (机制见 ``docs/develop/sr_od/backend/screen-recognizers.md``)。
        extras_doc: ``extras`` 各个键的说明;没有为 None。
        pc_alt: 认出的画面上点击要不要先按住 Alt 键解锁鼠标光标;没认出画面时恒为 False。
        state_sync: 这一次读屏写对局状态的结果;不适用时为 None(什么算不适用见
            :class:`StateSync`)。
    """

    ocr_texts: list[OcrText]
    screens: list[ScreenMatch] = field(default_factory=list)
    screenshot_path: str | None = None
    extras: dict | None = None
    extras_doc: dict[str, str] | None = None
    pc_alt: bool = False  # 精准命中画面建档的锁光标标记；模糊候选/无命中恒 False
    state_sync: StateSync | None = None


# —— analyze_screen 的 MCP 输出模型(字段名与框架 dataclass 同构,转换用 from_backend 一步完成;
#    字段说明只写一句「是什么」,给 agent 看的含义写在 analyze_screen 工具说明的 Returns 段)——


class OcrTextOut(BaseModel):
    """散落 OCR 文字(未确认的裸文字,不带建档语义)。"""

    text: str = Field(description='识别出的一条文字')
    pc_rect: list[int] = Field(
        description='这条文字的位置框,在统一的 1920×1080 坐标系里;传图识别时是这张图自己的像素坐标')


class AreaMatchOut(BaseModel):
    """单个区域的命中详情(实测结果)。"""

    area_name: str = Field(description='区域名')
    pc_rect: list[int] = Field(
        description='这一次实际命中的位置框,在统一的 1920×1080 坐标系里;'
                    '传图识别时是这张图自己的像素坐标')
    matched_text: str | None = Field(
        default=None, description='文字区域是这一次实际识别出的文字;图标区域为 null')
    match_target: str = Field(
        default='', description='建档时这个区域要匹配的目标:文字区域是期望文字,图标区域是模板 id')


class ScreenMatchOut(BaseModel):
    """单个画面的匹配结果。"""

    screen_name: str = Field(description='画面名')
    is_precise: bool = Field(
        description='这一项是不是精准命中,也就是画面已经确认')
    areas: list[AreaMatchOut] = Field(
        default_factory=list, description='这一帧在这个画面上命中的区域')


class StateSyncOut(BaseModel):
    """analyze_screen 这一次写对局状态的结果（不适用时外层 state_sync 为 null）。

    可用（written 为真）= 这一帧读到的观察已经写进对局状态；没读、判不了、读成全空的域保留上一次的值
    （候选名单例外：写带认不出格的新名单，认不出的格号看 unknown_slots.options），
    unknown_slots 里那个键是 null；有未知格时那些格子写的是「未知」。不可用（written 为假）= 这一帧一步都没写，
    原因见 reason。
    """

    written: bool = Field(
        description='这一帧读到的内容有没有记进对局状态,记进去了就是 true;有认不出的格子时也是 true')
    reason: str | None = Field(
        default=None,
        description='written 为 false 的原因;written 为 true 时是 null')
    unknown_slots: dict[str, list[int] | None] | None = Field(
        default=None,
        description='这一帧有东西但认不出的格子,以及哪几排这一帧没记进对局状态;格子号从 1 数,'
                    '备战席 1 到 9、前排 1 到 4、后排 1 到这一帧的格数;没有格子可判的画面为 null;'
                    '商店展开的画面(货币战争-备战-开商店)front、back 恒为 null(那一帧没读这两排);'
                    '带候选名单的画面多一个 options 键 = 写进对局状态的名单里认不出的卡位(1 基,从左数);'
                    '这一帧名单没写时 options 是 null')


class AnalyzeScreenOut(BaseModel):
    """analyze_screen 的返回结构：画面识别结果，外加这一次写对局状态的结果
    （失败经错误通道上报，不占本结构）。"""

    screens: list[ScreenMatchOut] = Field(
        default_factory=list,
        description='画面匹配结果;精准命中时只有 1 项,否则是若干候选')
    ocr_texts: list[OcrTextOut] = Field(
        default_factory=list, description='画面上识别到的文字;没开 include_ocr 时为空')
    screenshot_path: str | None = Field(
        default=None, description='这次识别用的截图存到硬盘上的路径;没有存盘时为 null')
    extras: dict | None = Field(
        default=None, description='认出的画面上额外读出来的内容;没有读数为 null')
    extras_doc: dict[str, str] | None = Field(
        default=None, description='extras 各个键的说明;没有为 null')
    pc_alt: bool = Field(
        default=False,
        description='认出的画面上点击要不要先按住 Alt 键解锁鼠标光标;没认出画面时恒为 false')
    state_sync: StateSyncOut | None = Field(
        default=None,
        description='这一次读屏写对局状态的结果;不适用时为 null')

    @classmethod
    def from_backend(cls, result: AnalyzeScreenResult) -> 'AnalyzeScreenOut':
        """框架识别结果 dataclass → MCP 输出模型。

        dataclass 字段与 Out 模型同构同名,asdict 展开后由 pydantic 递归校验
        完成嵌套转换;dataclass 字段增删时本转换自动跟随,无需手改。
        state_sync 是嵌套的数据类,同样自动转成 StateSyncOut。
        """
        return cls(**asdict(result))


class WindowStatusOut(BaseModel):
    """游戏窗口状态。"""

    win_title: str | None = Field(
        default=None,
        description='找游戏窗口时用的窗口标题,不是从游戏窗口上读来的;游戏没开时照样有值')
    is_win_valid: bool = Field(
        description='游戏窗口是否存在,也就是按标题找到了窗口,而且它还开着')
    is_win_active: bool = Field(description='游戏窗口现在是不是最前面的窗口')
    is_win_scale: bool = Field(
        description='游戏窗口里显示画面的那一块是不是标准大小 1920×1080')
    x: int | None = Field(
        default=None,
        description='游戏窗口里显示画面的那一块的左上角在电脑屏幕上的横坐标;读不到时为 null')
    y: int | None = Field(
        default=None,
        description='游戏窗口里显示画面的那一块的左上角在电脑屏幕上的纵坐标;读不到时为 null')
    width: int | None = Field(
        default=None, description='游戏窗口里显示画面的那一块的宽度;读不到时为 null')
    height: int | None = Field(
        default=None, description='游戏窗口里显示画面的那一块的高度;读不到时为 null')

    @classmethod
    def from_backend(cls, result: 'WindowStatus') -> 'WindowStatusOut':
        """框架窗口状态 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class OpStackLayerOut(BaseModel):
    """运行中操作单元链上的一层(MCP 输出模型)。"""

    op: str = Field(description='这一层操作单元的类名')
    node: str | None = Field(
        default=None, description='这一层此刻所在的节点名;刚进来、节点还没建好时为 null')
    retry_count: int = Field(default=0, description='这一步到此刻重试了几次')


class RunStatusOut(BaseModel):
    """运行状态查询结果(MCP/HTTP 共享,传输无关)。"""

    state: str = Field(
        description='运行状态:idle、running、success、failed、stopped 之一')
    source: str | None = Field(
        default=None, description='这次运行当初的启动入口,mcp 或 http')
    app: str | None = Field(
        default=None,
        description='这次运行的应用或 operation 的显示名,取不到显示名时是应用 ID 或类名')
    started_at: str | None = Field(
        default=None, description='运行被受理的时刻,本机本地时间,不带时区')
    duration_seconds: float | None = Field(
        default=None,
        description='运行持续了多少秒:运行中是到这次查询为止,结束后是整个运行的总时长')
    op_stack: list[OpStackLayerOut] = Field(
        default_factory=list,
        description='运行中正在执行的操作单元链,从最外层到最里层;不是运行中或此刻没有操作单元在执行时为空列表')
    current_op: str | None = Field(
        default=None,
        description='运行中最里层那一层 operation 的类名(op_stack 的最后一项);没有操作单元在执行时为 null')
    current_node: str | None = Field(
        default=None, description='op_stack 最后一项那一层此刻所在的节点名')
    retry_count: int | None = Field(
        default=None, description='op_stack 最后一项那一步到此刻重试了几次')
    current_screen: str | None = Field(
        default=None, description='运行中识别出的当前画面名;没识别或认不出时为 null')
    last_status: str | None = Field(
        default=None, description='运行结束时给出的结果文字;运行中或没有给出文字时为 null')
    failed_node: str | None = Field(
        default=None, description='运行失败时停在哪一步;取不到步骤名时是结果文字')

    @classmethod
    def from_backend(cls, result: 'RunStatusResult') -> 'RunStatusOut':
        """框架运行状态 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class ApplicationInfoOut(BaseModel):
    """单个可运行应用的信息。"""

    app_id: str = Field(description='应用的 ID')
    app_name: str = Field(description='应用的显示名')
    enabled_in_one_dragon: bool = Field(description='这个应用在一条龙里是否启用')
    in_standalone_list: bool = Field(description='这个应用是否在独立应用列表里')
    is_active_standalone: bool = Field(
        description='这个应用是否就是当前激活实例里选中的独立应用')


class ScreenCreateOut(BaseModel):
    """新建画面结果(create_screen 返回)。"""

    screen_id: str = Field(description='新建画面的 ID,建档文件拿它当文件名')
    screen_name: str = Field(description='新建画面的画面名')

    @classmethod
    def from_backend(cls, result: 'ScreenCreateResult') -> 'ScreenCreateOut':
        """框架新建画面结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class ScreenDeleteOut(BaseModel):
    """删除画面结果(delete_screen 返回)。"""

    screen_id: str = Field(description='被删画面的 ID,建档文件拿它当文件名')
    screen_name: str = Field(description='被删画面的画面名')
    removed_area_count: int = Field(description='随画面一起删掉的区域数')

    @classmethod
    def from_backend(cls, result: 'ScreenDeleteResult') -> 'ScreenDeleteOut':
        """框架删除画面结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class AreaMutationOut(BaseModel):
    """画面区域变更结果(upsert/delete_screen_area 返回)。"""

    screen_name: str = Field(description='这次改的画面的画面名')
    area_name: str = Field(description='这次新增、更新或删除的区域的名字')
    action: str = Field(
        description='这次实际做的动作:inserted 是新增,updated 是整体替换已有区域,deleted 是删除')
    area_count: int = Field(description='改完以后这个画面里的区域总数')

    @classmethod
    def from_backend(cls, result: 'AreaMutationResult') -> 'AreaMutationOut':
        """框架 area 变更结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class GotoScreenOut(BaseModel):
    """画面导航结果(goto_screen 返回;arrived=False 是带现场的正常结果,非错误)。"""

    arrived: bool = Field(description='有没有到达目标画面')
    current_screen: str | None = Field(description='这次调用最后一次认出的画面名;认不出时为 null')
    steps: list[str] = Field(description='实际点过的跳转步骤,每步是「画面 --区域--> 画面」')
    reason: str | None = Field(description='中途停下的原因;到达时为 null')

    @classmethod
    def from_backend(cls, result: 'GotoScreenResult') -> 'GotoScreenOut':
        """框架导航结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class ApplicationListResultOut(BaseModel):
    """应用运行配置概览(list_applications 返回)。"""

    current_instance_idx: int = Field(
        description='这次返回的各项数据所属的账号实例下标,下标 N 对应配置目录 config/0N')
    active_standalone_app_id: str | None = Field(
        default=None, description='当前激活实例里选中的独立应用的 ID;没有选中时是空字符串')
    applications: list[ApplicationInfoOut] = Field(
        default_factory=list,
        description='应用清单,最前面是一条龙入口本身,后面是会进一条龙列表的应用')

    @classmethod
    def from_backend(cls, result: 'ApplicationListResult') -> 'ApplicationListResultOut':
        """框架应用列表 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class InstanceOut(BaseModel):
    """单个账号实例的信息(list_instances 的列表项 / switch_instance 的返回)。"""

    idx: int = Field(description='账号实例的下标,下标 N 对应配置目录 config/0N')
    name: str = Field(description='账号的名字,就是界面上「多账户管理」里给这个账号填的文字')
    active: bool = Field(description='这个账号实例是不是当前激活实例')

    @classmethod
    def from_backend(cls, result: 'InstanceInfo') -> 'InstanceOut':
        """框架账号实例 dataclass → MCP 输出模型。"""
        return cls(**asdict(result))


class InstanceListOut(BaseModel):
    """账号实例列表(list_instances 返回)。"""

    current_instance_idx: int = Field(description='本服务当前作用的账号实例的下标')
    instances: list[InstanceOut] = Field(
        default_factory=list, description='全部账号实例,按配置文件里的顺序')

    @classmethod
    def from_backend(cls, result: 'InstanceListResult') -> 'InstanceListOut':
        """框架账号实例列表 dataclass → MCP 输出模型(嵌套 dict 由 pydantic 递归校验转换)。"""
        return cls(**asdict(result))


class ScreenNamesOut(BaseModel):
    """画面名清单(list_screen_names 返回)。"""

    screen_names: list[str] = Field(description='全部已建档画面的画面名,已排序')


class InputTextOut(BaseModel):
    """文本输入结果(input_text 返回)。"""

    method: str = Field(description='实际用的输入方式:clipboard 是剪贴板粘贴,keyboard 是逐键输入')
    masked_text: str = Field(description='传入的文本打码后的回显')

    @classmethod
    def from_backend(cls, result: 'InputTextResult') -> 'InputTextOut':
        """框架输入结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


@dataclass
class WindowStatus:
    """游戏窗口状态。

    Attributes:
        win_title: 找游戏窗口时用的窗口标题,不是从游戏窗口上读来的;游戏没开时照样有值,
            不能拿它判断游戏在不在跑。
        is_win_valid: 游戏窗口是否存在,也就是按标题找到了窗口,而且它还开着。
        is_win_active: 游戏窗口现在是不是最前面的窗口。
        is_win_scale: 游戏窗口里显示画面的那一块是不是标准大小 1920×1080。
        x: 游戏窗口里显示画面的那一块的左上角在电脑屏幕上的横坐标;读不到时为 None。
        y: 游戏窗口里显示画面的那一块的左上角在电脑屏幕上的纵坐标;读不到时为 None。
        width: 游戏窗口里显示画面的那一块的宽度;读不到时为 None。
        height: 游戏窗口里显示画面的那一块的高度;读不到时为 None。
    """

    win_title: str | None
    is_win_valid: bool
    is_win_active: bool
    is_win_scale: bool
    x: int | None = None
    y: int | None = None
    width: int | None = None
    height: int | None = None


@dataclass
class OpStackLayer:
    """运行中操作单元链上的一层。

    Attributes:
        op: 这一层操作单元的类名。
        node: 这一层此刻所在的节点名;刚进来、节点还没建好时为 None。
        retry_count: 这一步到此刻重试了几次。
    """

    op: str
    node: str | None = None
    retry_count: int = 0


@dataclass
class RunStatusResult:
    """运行状态查询结果(MCP/HTTP 共享,传输无关)。

    Attributes:
        state: 运行状态:idle、running、success、failed、stopped 之一。
        source: 这次运行当初的启动入口,mcp 或 http。
        app: 这次运行的应用或 operation 的显示名,取不到显示名时是应用 ID 或类名。
        started_at: 运行被受理的时刻,本机本地时间,不带时区。
        duration_seconds: 运行持续了多少秒:运行中是到这次查询为止,结束后是整个运行的总时长。
        op_stack: 运行中正在执行的操作单元链,从最外层到最里层;不是运行中、或此刻没有操作单元在执行时为空列表。
        current_op: 运行中最里层那一层 operation 的类名(op_stack 的最后一项);没有操作单元在执行时为 None。
        current_node: op_stack 最后一项那一层此刻所在的节点名。
        retry_count: op_stack 最后一项那一步到此刻重试了几次。
        current_screen: 运行中识别出的当前画面名;没识别或认不出时为 None。
        last_status: 运行结束时给出的结果文字;运行中或没有给出文字时为 None。
        failed_node: 运行失败时停在哪一步;取不到步骤名时是结果文字。
    """
    state: str
    source: str | None = None
    app: str | None = None
    started_at: str | None = None
    duration_seconds: float | None = None
    op_stack: list[OpStackLayer] = field(default_factory=list)
    current_op: str | None = None
    current_node: str | None = None
    retry_count: int | None = None
    current_screen: str | None = None
    last_status: str | None = None
    failed_node: str | None = None


@dataclass
class ApplicationInfo:
    """可通过 backend 触发运行的应用信息。

    字段同时描述「一条龙组里是否启用」和「独立应用列表里是否出现」，
    这样 MCP/HTTP 客户端能区分完整一条龙运行与单个应用运行。
    """

    app_id: str
    app_name: str
    enabled_in_one_dragon: bool = False
    in_standalone_list: bool = False
    is_active_standalone: bool = False


@dataclass
class ApplicationListResult:
    """应用运行配置概览。

    用于 ``list_applications`` / ``GET /game/applications`` 返回当前激活实例下
    可运行应用、当前激活实例里选中的独立应用，以及各应用在不同运行模式中的状态。

    Attributes:
        current_instance_idx: 这次返回的各项数据所属的账号实例下标,下标 N 对应配置目录 config/0N;
            有运行在进行时,是正在运行所用的实例,可能不是配置里标了启用的那个。
        active_standalone_app_id: 当前激活实例里选中的独立应用的 ID;没有选中时是空字符串。
        applications: 应用清单,最前面是一条龙入口本身,后面是会进一条龙列表的应用。
    """

    current_instance_idx: int
    active_standalone_app_id: str | None
    applications: list[ApplicationInfo]


@dataclass
class InstanceInfo:
    """单个账号实例的信息(``list_instances`` / ``switch_instance`` 返回)。

    Attributes:
        idx: 账号实例的下标,下标 N 对应配置目录 config/0N(与 ``OneDragonInstance.idx`` 同值);
            调用时现读配置文件。
        name: 账号的名字,就是界面上「多账户管理」里给这个账号填的文字。
        active: 这个账号实例是不是当前激活实例(配置文件里的启用标记)。
    """

    idx: int
    name: str
    active: bool


@dataclass
class InstanceListResult:
    """账号实例列表(``list_instances`` 返回)。

    Attributes:
        current_instance_idx: 本服务当前作用的账号实例的下标(坐标系同 ``InstanceInfo.idx``);
            调用时读进程内当前值。
        instances: 全部账号实例,按配置文件里的顺序。
    """

    current_instance_idx: int
    instances: list[InstanceInfo]


@dataclass
class AreaMutationResult:
    """画面 area 变更结果(传输无关)。

    Attributes:
        screen_name: 这次改的画面的画面名。
        area_name: 这次新增、更新或删除的区域的名字。
        action: 这次实际做的动作:inserted 是新增,updated 是整体替换已有区域,deleted 是删除。
        area_count: 改完以后这个画面里的区域总数。
    """

    screen_name: str
    area_name: str
    action: str
    area_count: int


@dataclass
class ScreenCreateResult:
    """新建画面结果(传输无关)。

    Attributes:
        screen_id: 新建画面的 ID,建档文件拿它当文件名。
        screen_name: 新建画面的画面名。
    """

    screen_id: str
    screen_name: str


@dataclass
class ScreenDeleteResult:
    """删除画面结果(传输无关)。

    Attributes:
        screen_id: 被删画面的 ID,建档文件拿它当文件名。
        screen_name: 被删画面的画面名。
        removed_area_count: 随画面一起删掉的区域数。
    """

    screen_id: str
    screen_name: str
    removed_area_count: int


@dataclass
class RunStartResult:
    """运行受理结果(block=False 立即返回,传输无关)。

    Attributes:
        app: 本次运行的应用或 operation 的显示名,应用的显示名取不到时是应用 ID。
        started_at: 运行被受理的时刻,本机本地时间,不带时区。
    """

    app: str | None = None
    started_at: str | None = None


class RunStartOut(BaseModel):
    """运行受理结果(run_* 工具 block=False 立即返回;进度用 get_run_status 轮询)。"""

    app: str | None = Field(
        default=None, description='本次运行的应用或 operation 的显示名')
    started_at: str | None = Field(
        default=None, description='运行被受理的时刻,本机本地时间,不带时区')

    @classmethod
    def from_backend(cls, result: 'RunStartResult') -> 'RunStartOut':
        """框架受理结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


@dataclass
class RunFinishResult:
    """运行终态摘要(block=True 阻塞到结束返回,传输无关)。

    Attributes:
        success: 运行是否成功。
        status: 运行结束时的结果文字。
        data: 运行结束时 operation 自己给出的结果数据;货币战争的后果声明是四个键,各键含义见
            run_operation 工具说明的 Returns 段;没有数据为 None。
    """

    success: bool
    status: str
    data: Any = None


class RunFinishOut(BaseModel):
    """运行终态摘要(run_* 工具 block=True 阻塞返回)。"""

    success: bool = Field(description='运行是否成功')
    status: str = Field(
        description='运行结束时的结果文字')
    data: Any = Field(
        default=None,
        description='运行结束时 operation 自己给出的结果数据;只有 run_operation 可能给,'
                    '别的工具恒为 null')

    @classmethod
    def from_backend(cls, result: 'RunFinishResult') -> 'RunFinishOut':
        """框架终态摘要 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


@dataclass
class RunStopResult:
    """停止信号结果(传输无关)。

    Attributes:
        stopped: 是否发出了停止信号;当前没有运行可停时为 False。
        source: 被停的那次运行当初的启动入口,mcp 或 http;没发信号时为 None。
    """

    stopped: bool
    source: str | None = None


class RunStopOut(BaseModel):
    """停止信号结果(stop_run 返回)。"""

    stopped: bool = Field(description='是否发出了停止信号;当前没有运行可停时为 false')
    source: str | None = Field(
        default=None, description='被停的那次运行当初的启动入口,mcp 或 http;没发信号时为 null')

    @classmethod
    def from_backend(cls, result: 'RunStopResult') -> 'RunStopOut':
        """框架停止结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class ConfigReadOut(BaseModel):
    """配置读取结果(get_config 返回)。"""

    value: object = Field(
        default=None, description='传了字段名时,是那个字段存下来的值;没传字段名时为 null')
    data: dict | None = Field(
        default=None, description='没传字段名时,是这份配置里存下来的全部字段和值;传了字段名时为 null')


class ConfigSchemaOut(BaseModel):
    """配置结构描述(describe_config 返回;set/add 调用的字段结构依据)。"""

    description: str = Field(description='这份配置的用途说明')
    set_fields: list[dict] = Field(description='可以用 set_config 改的字段,每项是一个字段')
    ro_fields: list[str] = Field(description='不允许用 set_config 改的字段名')
    list_fields: list[dict] = Field(
        description='这份配置里的列表的结构,加项、删项、改项照它来填')


class ConfigListOut(BaseModel):
    """可改配置清单(list_app_configs 返回)。"""

    configs: list[dict] = Field(description='可改配置的清单,每项是一份配置')


@dataclass
class RecordScreenResult:
    """录屏操作结果(传输无关)。

    Attributes:
        action: 实际执行的动作:fixed 是录满自停,started 是后台开录,stopped 是停止收尾。
        path: 视频文件的绝对路径。
        pid: 后台录屏的 ffmpeg 进程号;started 以外为 None。
        encoder: 这次录屏用的视频编码器,h264_nvenc 或 libx264;stopped 时为 None。
        returncode: ffmpeg 进程的退出码;started 时为 None。
    """

    action: str
    path: str | None = None
    pid: int | None = None
    encoder: str | None = None
    returncode: int | None = None


class RecordScreenOut(BaseModel):
    """录屏操作结果(record_screen 返回)。"""

    action: str = Field(
        description='实际执行的动作:fixed 是录满自停,started 是后台开录,stopped 是停止收尾')
    path: str | None = Field(default=None, description='视频文件的绝对路径')
    pid: int | None = Field(default=None, description='后台录屏的 ffmpeg 进程号;started 以外为 null')
    encoder: str | None = Field(
        default=None, description='这次录屏用的视频编码器,h264_nvenc 或 libx264;stopped 时为 null')
    returncode: int | None = Field(
        default=None, description='ffmpeg 进程的退出码;started 时为 null')

    @classmethod
    def from_backend(cls, result: 'RecordScreenResult') -> 'RecordScreenOut':
        """框架录屏结果 dataclass → MCP 输出模型(同构 asdict 转换)。"""
        return cls(**asdict(result))


class OperationListOut(BaseModel):
    """operation 定位符清单(list_operations 返回)。"""

    total: int = Field(description='扫描到的可运行 operation 总数,不受 query 过滤影响')
    operations: list[str] = Field(
        description='定位符清单,元素可直接传给 describe_operation 或 run_operation')
    failures: list[str] = Field(
        description='导入失败的模块记录,每条是模块路径加冒号加报错信息')


class ParamOut(BaseModel):
    """operation 构造参数的反射描述。"""

    name: str = Field(description='参数名')
    annotation: str = Field(description='参数的类型,写成文字')
    required: bool = Field(description='是否必填')
    default: str | None = Field(default=None, description='默认值的文字写法;必填参数为 null')
    json_serializable: bool = Field(
        description='run_operation 能否直接给这个参数传普通的值')
    coercible: bool = Field(
        description='run_operation 能否给这个参数传一个字典,由它自动转成这个参数要的对象')


class OperationDescOut(BaseModel):
    """单个 operation 的反射描述(describe_operation 单命中)。"""

    op_id: str = Field(description='这个类的完整定位标识,由模块路径加类名组成')
    class_name: str = Field(description='类名')
    module: str = Field(description='定义这个类的模块路径')
    docstring: str | None = Field(
        default=None, description='这个类自己写的说明文字;没写时为 null')
    params: list[ParamOut] = Field(
        default_factory=list, description='这个类的构造参数,按代码里定义的先后排')
    debuggable: bool = Field(
        description='这个类的必填参数是否都能经 run_operation 传入')


class AmbiguousMatchesOut(BaseModel):
    """短名多命中的候选形态(describe_operation)。"""

    ambiguous: bool = Field(
        description='恒为 true')
    count: int = Field(description='候选的个数')
    matches: list[OperationDescOut] = Field(
        description='全部候选,每项是一个候选类的完整描述')


class AmbiguousCandidatesOut(BaseModel):
    """短名多命中的轻量候选形态(describe_operation_flow)。"""

    ambiguous: bool = Field(
        description='恒为 true')
    count: int = Field(description='候选的个数')
    candidates: list[str] = Field(description='全部候选的完整定位标识,已经排好序')


class FlowOut(BaseModel):
    """operation 节点流转描述(describe_operation_flow 单命中)。"""

    op_id: str = Field(description='这个类的完整定位标识,由模块路径加类名组成')
    class_name: str = Field(description='类名')
    module: str = Field(description='定义这个类的模块路径')
    start_node: str | None = Field(default=None, description='起点节点的节点名')
    node_count: int = Field(description='节点的个数')
    edge_count: int = Field(description='边的个数')
    flow: str = Field(
        description='把节点和边画成文字的流转图')
    mermaid: str | None = Field(
        default=None, description='同一张图用 mermaid 语法写的流程图源码;没传 mermaid 时为 null')
    nodes: list[dict] = Field(
        default_factory=list,
        description='全部节点的清单')
    edges: list[dict] = Field(
        default_factory=list,
        description='全部边的清单')
    diagnostics: list[dict] = Field(
        default_factory=list,
        description='只读代码、不运行就查出的编排结构问题')
    notes: list[str] = Field(
        default_factory=list, description='固定的读图说明,每次调用都一样')


@dataclass
class GotoScreenResult:
    """画面导航结果(传输无关;arrived=False 是带现场的正常结果,非错误)。

    Attributes:
        arrived: 有没有到达目标画面;没到达是带现场的正常结果,不是错误。
        current_screen: 这次调用最后一次认出的画面名;认不出时为 None。
        steps: 实际点过的跳转步骤,每步是「画面 --区域--> 画面」;中途停下时含已点过的部分。
        reason: 中途停下的原因;到达时为 None。
    """

    arrived: bool
    current_screen: str | None
    steps: list[str]
    reason: str | None = None


@dataclass
class InputTextResult:
    """文本输入结果(传输无关)。

    Attributes:
        method: 实际用的输入方式,clipboard 是剪贴板粘贴,keyboard 是逐键输入;
            use_clipboard 为 None 时由配置里的输入方式决定。
        masked_text: 传入的文本打码后的回显。
    """

    method: str
    masked_text: str


@dataclass
class OperationParam:
    """自定义 operation 的单个参数(纯反射得到,不实例化类)。

    Attributes:
        name: 参数名。
        annotation: 参数的类型,写成文字。
        required: 是否必填。
        default: 默认值的文字写法;必填参数为 None。
        json_serializable: run_operation 能否直接给这个参数传普通的值。
        coercible: run_operation 能否给这个参数传一个字典,并在实例化前转成它要的对象。
    """

    name: str
    annotation: str
    required: bool
    default: str | None = None
    json_serializable: bool = True
    coercible: bool = False


@dataclass
class OperationInfo:
    """单个 operation 的反射信息。

    Attributes:
        op_id: 完整定位标识,由模块路径加类名组成。
        class_name: 类名。
        module: 定义这个类的模块路径。
        params: 构造参数,不含 ctx。
    """

    op_id: str
    class_name: str
    module: str
    params: list[OperationParam] = field(default_factory=list)


@dataclass
class OperationListResult:
    """operation 扫描结果。

    Attributes:
        operations: 扫描到的可运行 operation,按完整定位标识排好序。
        failures: 导入失败的模块记录,每条是模块路径加冒号加报错信息。
    """

    operations: list[OperationInfo] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
