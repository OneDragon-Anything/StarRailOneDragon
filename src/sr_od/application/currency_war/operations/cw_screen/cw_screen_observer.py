"""货币战争画面观察器的公共部分:取对局上下文、调底层函数、定回执。
每个画面的画面观察器都从 CwScreenObserverBase 长出来,只写三样:调哪个底层函数、怎么拼给 agent 看的结果、这个画面有没有自己的「没写」原因;
有格子要报的画面(哪几格有东西但认不出)再重写 unknown_slots_of(不重写 = 回执里这一项是 None)。
回执的四个键、原因的先后、来源标记,都只在这里有一份。
住在这个目录而不住 obs/ 的理由同 cw_screen_prep_observer:这是「写进哪个容器」的编排。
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

#: 回执原因文案(回执 ``reason`` 键的取值),两句通用的,各画面自己的原因写在各画面的模块里。
NO_MANUAL_MATCH_REASON: str = '没有对局上下文，先调 CwMatchContextBegin'
OFFLINE_FRAME_REASON: str = '传的是历史图，只读不写对局状态'


def observer_receipt(*, written: bool, reason: str | None = None,
                     unknown_slots: dict[str, list[int] | None] | None = None,
                     extras: dict | None = None) -> dict:
    """画面观察器的回执,四个键:written = 这一帧的观察写没写进状态容器;
    reason = written 为假的原因(为真时 None);
    unknown_slots = 这一帧写进状态的有东西但认不出的格子号(各画面观察器的 ``unknown_slots_of`` 给;没有格子可判的画面是 None);
    extras = 这一帧给 agent 看的读数(键和字段说明见观察器的 extras_doc)。这四个键少一个、或多出别的键,都整次报错。
    """
    return {'written': written, 'reason': reason, 'unknown_slots': unknown_slots,
            'extras': extras}


def find_area(ctx: SrContext, screen: MatLike, screen_name: str,
              area_name: str) -> bool:
    """按画面档找区域,不经 op 实例(观察器给底层函数的 find_area)。
    与画面 op 的 round_by_find_area(...).is_success 同义;
    op 那一层对模拟后端的改道这里没有——观察器在模拟后端下不干活。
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
    """货币战争画面观察器的基类:类名以 Base 结尾——观察器扫描器不登记以 Base 结尾的类,本类不是运行单元。
    analyze_screen 精准命中画面后调 observe:把这一帧的观察写进对局状态容器,并把给 agent 看的读数交回去;本类调它包在 mcp_write_path 里,期间写出的行来源名带 @mcp。
    observe 按序:1) 装了模拟后端 → 不产生回执;2) 取对局上下文(有对局容器拿它的 session,没有 = 空);3) 调 read_and_report 一次(观察器不判画面状态)。
    实时帧 + 有对局上下文时顺手清场:把不属于本画面的画面附加载荷清成空(clear_stale_payloads)——不清的话上一屏留下的候选名单、点击点会一直留着。
    回执原因先后:传历史图 → 没写(读数照样给);没有对局上下文 → 没写;画面自己的原因(unwritten_reason)→ 没写;其余写进去了、回执可用带读数。
    可用(written 为真)= 这一帧读到的观察已经写进对局状态;没读、判不了、读成全空的域保留上一次的值(候选名单例外:写带认不出格的新名单),哪几格认不出、哪个域这一帧没写进状态看回执的 unknown_slots。
    """

    #: 给 agent 看的字段说明(键集 = ``extras_of`` 返回的键集)。
    extras_doc: dict[str, str]

    def observe(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo | None,
    ) -> dict | None:
        """观察这一帧并写状态,返回回执;装了模拟后端时返 ``None``。
        ``screen_info`` 给 None = 调用方没给画面档,不做离屏清场。"""
        if cw_sim_ports.sim_backend_installed():
            return None
        live = frame_is_live()
        match = getattr(ctx, 'cw_match', None)
        session = getattr(match, 'session', None)
        with mcp_write_path():
            obs = self.read_and_report(ctx, image, session)
            screen_name = (screen_info.screen_name
                           if screen_info is not None else None)
            if live and session is not None and screen_name:
                clear_stale_payloads(gs_of_ctx(ctx, session), screen_name,
                                     actor='mcp_route_clear')
        reason: str | None
        if not live:
            reason = OFFLINE_FRAME_REASON
        elif session is None:
            reason = NO_MANUAL_MATCH_REASON
        else:
            reason = self.unwritten_reason(obs)
        return observer_receipt(written=reason is None, reason=reason,
                                unknown_slots=self.unknown_slots_of(obs),
                                extras=self.extras_of(obs))

    def read_and_report(self, ctx: SrContext, image: MatLike,
                        session: StrategySession | None) -> _TObs:
        """调这个画面的底层函数一次(认一遍 + 上报),返回它交回的观察载体。"""
        raise NotImplementedError

    def unwritten_reason(self, obs: _TObs) -> str | None:
        """这个画面自己的「没写」原因;写了、或者没有这种失败时返回 ``None``。"""
        return None

    def unknown_slots_of(self, obs: _TObs) -> dict[str, list[int] | None] | None:
        """这一帧写进对局状态的未知格子号,给回执用;缺省 None(本画面没有格子可判)。
        [索引定义] 值的三个键 bench / front / back:这一帧这个域写进了对局状态 → 1 基槽号列表(没有未知格是空列表);
        没写 → None。槽号 = 备战席 1..9、前排 1..4、后排 1..当帧格数;取值时机 = 本帧写入口。"""
        return None

    def extras_of(self, obs: _TObs) -> dict:
        """把观察载体里的读数拼成给 agent 看的结果。

        只返回这个画面识别范围里的键。读数函数交给 bot 的值可以带默认值;这里按「读到了没有」的标记给:
        这一帧没读到的键给 ``None``,不拿默认值、上一次的值、估出来的值、对局状态里的值来填
        (规则出处 ``docs/develop/sr_od/backend/architecture.md``「画面观察器」一节)。
        """
        raise NotImplementedError
