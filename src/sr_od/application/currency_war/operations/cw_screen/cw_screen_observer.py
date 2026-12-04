"""货币战争画面观察器的公共部分:取对局上下文、调底层函数、定回执。

每个画面的画面观察器都从 :class:`CwScreenObserverBase` 长出来,只写三样:调哪个底层函数、
怎么拼给 agent 看的结果、这个画面有没有自己的「没写」原因。回执的四个键、原因的先后、
来源标记,都只在这里有一份。

住在这个目录而不住 ``obs/`` 的理由同 ``cw_screen_prep_observer``:这是「写进哪个容器」的编排。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Generic, TypeVar

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_observer import ScreenObserver
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.application.currency_war.kernel.cw_game_state import (
    clear_stale_payloads,
    gs_of_ctx,
    mcp_write_path,
)
from sr_od.application.currency_war.kernel.cw_obs_core import stop_hook_fired_on
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.frame_source import frame_is_live

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 底层函数交回的观察载体(每个画面自己的类型)。
_TObs = TypeVar('_TObs')

#: 回执原因文案(回执 ``reason`` 键的取值),三句通用的,各画面自己的原因写在各画面的模块里。
NO_MANUAL_MATCH_REASON: str = '没有对局上下文，先调 CwMatchContextBegin'
UNKNOWN_ITEM_REASON: str = '识别到没建档的东西，本帧的状态不可用'
OFFLINE_FRAME_REASON: str = '传的是历史图，只读不写对局状态'


def observer_receipt(*, written: bool, reason: str | None = None,
                     halt_reason: str | None = None,
                     extras: dict | None = None) -> dict:
    """画面观察器的回执,四个键。

    - ``written``:状态容器里的观察数据现在能不能当作这一帧的结果来用;
    - ``reason``:``written`` 为假的原因,为真时是 ``None``;
    - ``halt_reason``:这一帧触发过的采集停机钩子的原因代码,没有就是 ``None``;
    - ``extras``:这一帧给 agent 看的读数(键和字段说明见观察器的 ``extras_doc``)。

    后端 ``analyze`` 拿前三个键拼状态同步的回执,第四个键进工具响应的 ``extras``。
    前三键少一个、或多出别的键,都整次报错。
    """
    return {'written': written, 'reason': reason, 'halt_reason': halt_reason,
            'extras': extras}


def find_area(ctx: SrContext, screen: MatLike, screen_name: str,
              area_name: str) -> bool:
    """按画面档找区域,不经 op 实例(观察器给底层函数的 ``find_area``)。

    与画面 op 的 ``round_by_find_area(...).is_success`` 同义:框架那个方法只是把
    ``screen_utils.find_area`` 的结果包成成功 / 重试 / 失败三种。op 那一层对模拟后端的
    改道这里没有——观察器在模拟后端下不干活。
    """
    return screen_utils.find_area(
        ctx, screen, screen_name, area_name,
        crop_first=False) == FindAreaResultEnum.TRUE


def is_screen(ctx: SrContext, screen: MatLike, screen_name: str) -> bool:
    """「这帧是不是某个画面」,不经 op 实例(观察器给底层函数的 ``is_screen``)。

    与画面 op 的 ``CwOperation.at_screen`` 同义:框架认画面,该画面档的识别标志全中才算。
    """
    return screen_utils.is_target_screen(ctx, screen, screen_name=screen_name)


class CwScreenObserverBase(ScreenObserver, Generic[_TObs]):
    """货币战争画面观察器的基类。类名以 ``Base`` 结尾——观察器扫描器不登记以 ``Base``
    结尾的类,本类不是运行单元。

    ``analyze_screen`` 在画面上精准命中之后调 :meth:`observe`:把这一帧的观察写进对局状态容器,
    并把给 agent 看的读数交回去。写的动作与画面 op 的入口观察是同一个函数(子类的
    :meth:`read_and_report` 调它);两路的区别由来源标记区分——本类调它时包在
    :func:`mcp_write_path` 里,期间写出的每一行来源名带 ``@mcp``。

    :meth:`observe` 按序做:

    1. 装了模拟后端 → 不产生回执。模拟装配下实机读链不该跑(它的截图与点击一碰就报错)。
    2. 取对局上下文:有对局容器就拿它的 session,没有就是空。
    3. 调 :meth:`read_and_report` 一次。是哪个画面由认画面那一步区分,观察器不判画面状态。
       写完顺手清场:这一帧是实时帧、又有对局上下文时,把不属于这个画面的画面附加载荷清成空
       (:func:`clear_stale_payloads`,和 bot 主循环路由点调的是同一个函数)。手动局不跑主循环,
       不清的话上一屏留下的候选名单、点击点会一直留着,动作 op「名单缺席、坐标没就绪就失败」
       这道门只拦得住没读过的屏,拦不住别的屏留下的旧值。读过压在别的画面上的浮层(敌人信息、
       奇遇介绍这类)以后,底下画面的候选也被清掉,回原画面要重新读屏再动作——不会误点,多一次往返。
    4. 定回执,原因的先后:传的是历史图 → 没写(读数照样给);没有对局上下文 → 没写;
       这个画面自己的原因(:meth:`unwritten_reason`)→ 没写;这一帧有采集停机钩子触发过 →
       写了但不可用,带上原因代码。停机钩子那一条:读数已经写进去了,撤不回来(bot 的做法
       也是先写、再停);这一路径上的「停」由回执承载——调用方见到就停下回报,不照这一帧做动作。
    5. 其余情况回执可用,带上给 agent 看的读数。
    """

    #: 给 agent 看的字段说明(键集 = ``extras_of`` 返回的键集)。
    extras_doc: dict[str, str]

    def observe(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,
    ) -> dict | None:
        """观察这一帧并写状态,返回回执;装了模拟后端时返 ``None``。"""
        if cw_sim_ports.sim_backend_installed():
            return None
        live = frame_is_live()
        match = getattr(ctx, 'cw_match', None)
        session = getattr(match, 'session', None)
        with mcp_write_path():
            obs = self.read_and_report(ctx, image, session)
            screen_name = getattr(screen_info, 'name', None)
            if live and session is not None and screen_name:
                clear_stale_payloads(gs_of_ctx(ctx, session), screen_name,
                                     actor='mcp_route_clear')
        halt_reason = stop_hook_fired_on(image)
        reason: str | None
        if not live:
            reason = OFFLINE_FRAME_REASON
        elif session is None:
            reason = NO_MANUAL_MATCH_REASON
        else:
            reason = self.unwritten_reason(obs)
            if reason is None and halt_reason is not None:
                reason = UNKNOWN_ITEM_REASON
        return observer_receipt(written=reason is None, reason=reason,
                                halt_reason=halt_reason, extras=self.extras_of(obs))

    def read_and_report(self, ctx: SrContext, image: MatLike,
                        session: StrategySession | None) -> _TObs:
        """调这个画面的底层函数一次(认一遍 + 上报),返回它交回的观察载体。"""
        raise NotImplementedError

    def unwritten_reason(self, obs: _TObs) -> str | None:
        """这个画面自己的「没写」原因;写了、或者没有这种失败时返回 ``None``。"""
        return None

    def extras_of(self, obs: _TObs) -> dict:
        """把观察载体里的读数拼成给 agent 看的结果。"""
        raise NotImplementedError
