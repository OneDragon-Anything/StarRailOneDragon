"""画面观察器(per-screen observer)的公共契约:基类 + 注册表 + 扫描结果。

本模块是游戏无关的公共包契约,与 ``screen_recognizer.py`` 同构、同域。
SR(及未来 ZZZ)的 backend 在画面**精准命中**后,按 ``screen_name`` 查注册表调用对应
observer:它读这一帧、把观察写进该游戏的状态容器,并返回一份回执(写没写进状态、
这一帧的状态能不能用、不能用的话原因是什么)。

与识别器的分工(两者并列,发现方式相同):
- **识别器(``screen_recognizer.py``)纯读**:只产出给调用方看的领域事实(extras),
  异常由框架吞掉、降级成 extras=None;
- **观察器(本模块)读 + 写状态**:写的是游戏里的对局状态,异常必须让调用方知道。

设计要点:
- **基类 ``ScreenObserver``**:子类设类属性 ``screen_name`` + 实现 ``observe()``,
  框架扫描游戏应用包自动发现(扫描根由各游戏 backend 配置,无需中心注册)。
- **注册表 ``ScreenObserverRegistry``**:``screen_name → observer`` 内存映射,
  只管存取,不管扫描(扫描由各游戏 backend 侧做 —— 公共包不能反向依赖游戏代码)。
- **``ObserverScanResult``**:扫描器返回(注册表 + failures)。
"""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.operation.one_dragon_context import OneDragonContext
    from one_dragon.base.screen.screen_info import ScreenInfo


class ScreenObserver:
    """画面观察器:画面精准命中后,框架按 ``screen_name`` 查表调用,把这一帧的观察写进状态容器。

    子类只需:① 设类属性 ``screen_name``(中文画面名,与 ``ScreenMatch.screen_name`` 一致);
    ② 实现 ``observe()``。
    框架扫描游戏应用包自动发现(扫描根由各游戏 backend 配置,SR 为
    ``sr_od.operations`` + ``sr_od.application``),无需中心注册。

    契约(写观察器前必读):
    - **观察器是该画面「观察上报」的入口**:它与画面 op 观察节点里「读屏 + 写入」那一段是
      **同一段代码**(两边调同一个函数),不是第二套实现。
    - **不动画面**:不点击、不拖拽。第一张图由调用方给,自己不截图;读数函数在实时帧上的
      自己重读(为了等读数稳定再截一张)不算在此列,照常做。
    - **停光标(把鼠标光标挪到识别区之外)由观察器做**:鼠标停在某处会压住识别区,要写进
      状态的读数得先把鼠标挪开。基类给方法 ``park_cursor(ctx) -> bool``,返回有没有移;
      基类实现 = 不移、返回假,需要停光标的观察器覆写它。调用方只负责调它、然后重截。
    - **这一次要不要写状态,也由观察器回答**:其中跟状态容器有关的前提(例如「当前这个
      容器允许不允许外部写入」)只有游戏代码知道。基类给方法 ``wants_state(ctx) -> bool``,
      基类实现 = 恒真;有前提条件的观察器覆写它。调用方在停光标之前问它,回答是真才停
      光标、才往下走。
    - **该不该写由观察器自己判**:这一帧不干净(有上层画面盖着之类)、或这一帧有采集停机
      钩子触发过(识别到没建档的东西),就不把这一帧报成可用,并在返回的回执里写明原因。
      回执的结构各画面自定(框架层不规定),但必须让调用方分得出「写了、能用」与
      「没写 / 写了但不能用」。
    - **异常不吞**:``observe`` 抛出的异常由调用方以错误通道上报。观察器写状态,吞了会让
      调用方拿着没写进去(或只写了一半)的状态去动作——与识别器「异常吞成 extras=None」
      的处置相反。
    - **可以用带进程级可变状态的读数函数**(与识别器相反):它写状态,这正是它不能放进
      识别器的原因。代价是它不可重入,所以只在「没有运行中的任务」时被调用,而且同一时间
      只跑一个——这两条由调用方保证,基类不设锁。
    """

    screen_name: str   # 关联画面名;与 analyze 命中的 ScreenMatch.screen_name 一致

    def observe(
        self,
        ctx: 'OneDragonContext',
        image: 'MatLike',
        screen_info: 'ScreenInfo',
    ) -> dict | None:
        """观察这一帧并写状态,返回给调用方的回执;这一次不产生回执时返 None。

        抛异常由调用方以错误通道上报,框架不兜。

        Args:
            ctx: 运行上下文(提供 screen_loader / ocr_service / controller 等)。
            image: 调用方已截取的 RGB 画面(复用,不重截;必要时调用方已停过光标、重新截过)。
            screen_info: 命中画面的 ScreenInfo(可读 area_list 取 pc_rect)。

        Returns:
            JSON 可序列化的回执 dict(回执最终进工具响应);或 None。
        """
        raise NotImplementedError

    def park_cursor(self, ctx: 'OneDragonContext') -> bool:
        """把鼠标光标移到该画面的识别区之外,返回有没有移。

        基类实现 = 不移、返回假;需要停光标的观察器覆写它(停在哪个点由观察器自己定)。
        调用方只看返回值:真 = 鼠标动了,要用重新截的那张图;假 = 沿用原来那张。

        Args:
            ctx: 运行上下文(提供 controller)。

        Returns:
            有没有移动鼠标。
        """
        return False

    def wants_state(self, ctx: 'OneDragonContext') -> bool:
        """回答这一次调用要不要写状态(跟状态容器有关的前提成不成立)。

        基类实现 = 恒真;有前提条件的观察器覆写它(前提是什么只有游戏代码知道)。
        调用方在停光标之前问它,回答是真才停光标、才往下走。

        Args:
            ctx: 运行上下文。

        Returns:
            这一次要不要写状态。
        """
        return True


class ScreenObserverRegistry:
    """``screen_name → observer`` 内存映射。公共包只管存取,不管扫描(扫描由各游戏 backend 侧做)。"""

    def __init__(self) -> None:
        self._map: dict[str, ScreenObserver] = {}

    def register(self, observer: ScreenObserver) -> str | None:
        """注册一个 observer。

        Args:
            observer: 已实例化的观察器(``.screen_name`` 必须非空)。

        Returns:
            错误描述(注册失败:screen_name 为空 / 已被占用);None 表示成功。
            不抛异常 —— 扫描器收集错误进 failures,不中断扫描。
        """
        name = getattr(observer, 'screen_name', '')
        if not name:
            return f'{type(observer).__name__}.screen_name 为空'
        if name in self._map:
            return f'screen_name 重复: {name}({type(observer).__name__} 与 {type(self._map[name]).__name__})'
        self._map[name] = observer
        return None

    def get(self, screen_name: str) -> ScreenObserver | None:
        """按画面名取观察器;无则 None。"""
        return self._map.get(screen_name)

    def screen_names(self) -> list[str]:
        """已注册的画面名(排序,便于排障/展示)。"""
        return sorted(self._map)


@dataclass
class ObserverScanResult:
    """扫描结果(镜像 OperationListResult 的 failures 语义)。

    Attributes:
        registry: 扫描构建的注册表(screen_name → observer)。
        failures: 单模块 import 失败 / 重复 screen_name 记录(扫描不中断)。
    """

    registry: ScreenObserverRegistry = field(default_factory=ScreenObserverRegistry)
    failures: list[str] = field(default_factory=list)
