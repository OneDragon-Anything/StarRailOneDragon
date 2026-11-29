"""简报画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_briefing_screen` 是识别的底层函数——画面 op(``CwScreenBriefing``,同目录
cw_screen_briefing.py)与画面观察器(``analyze_screen`` 在简报画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_briefing_obs``(``read_briefing_frame``);
本函数负责编排,和把读数写进状态容器。

点词缀看效果是动作,不在底层函数里:它在画面 op 里,排在读数之后。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_obs_core import BRIEFING_SCREEN
from sr_od.application.currency_war.kernel.cw_screen_report.briefing import (
    CwScreenBriefingObs,
    report_screen_briefing_obs,
)
from sr_od.application.currency_war.obs.cw_briefing_obs import (
    BriefingFrameReading,
    read_briefing_frame,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)
from sr_od.context.frame_source import frame_is_live

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因:首领读到了名字,其中有的对不上名单里的规范名。
BOSS_NAME_UNLISTED_REASON: str = '首领名字对不上名单，本帧的状态不可用'
#: 回执原因:词缀读到了名字,其中有的纠不回词缀名单里的规范名。
AFFIX_NAME_UNLISTED_REASON: str = '词缀名字对不上名单，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``briefing_extras_of`` 返回的键集)。
BRIEFING_EXTRAS_DOC: dict[str, str] = {
    'affixes': '敌人词缀名 list,按画面从左到右;读不到是 []。词缀左边的图标不算在名字里;'
               '被禁用的词缀(词缀徽章上叠着红色斜杠)不报。名字已纠正到词缀名单里的准确名字,'
               '有纠不回来的名字时给文字识别的原样名字。只给名字:效果原文用 MCP cw_affix_lookup 查。',
    'bosses': '三个位面的首领名 list,按位面顺序(画面从左到右),画面上的原名;读不到是 []。',
    'enemy_difficulty': '敌人难度 int(画面左下「敌人难度N」);读不到是 null。',
    'oddity_partner_name': '本局奇遇伙伴名 str(右下「本局奇遇」名牌),文字识别的原名;'
                           "读不到是空字符串 ''。",
}


@dataclass
class BriefingObservation:
    """简报一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: BriefingFrameReading = field(default_factory=BriefingFrameReading)
    #: 上报用的载荷(模拟后端的生成器产的也是它)。首领名或词缀名纠名失败时是 ``None``。
    briefing: CwScreenBriefingObs | None = None

    @property
    def boss_name_unlisted(self) -> bool:
        """首领读到了名字、但对不上名单:这一帧观察失败,状态一步都没写。"""
        return bool(self.reading.bosses) and self.reading.bosses_canonical is None

    @property
    def affix_name_unlisted(self) -> bool:
        """词缀读到了名字、但有纠不回名单的:这一帧观察失败,状态一步都没写。"""
        return bool(self.reading.affixes_pos) and self.reading.affixes_canonical is None


def briefing_extras_of(reading: BriefingFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    return {
        'affixes': (list(reading.affixes_canonical) if reading.affixes_canonical is not None
                    else [name for name, _ in reading.affixes_pos]),
        'bosses': list(reading.bosses),
        'enemy_difficulty': reading.enemy_difficulty,
        'oddity_partner_name': reading.oddity_partner_name,
    }


def observe_briefing_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> BriefingObservation:
    """从一张简报画面截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在简报画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经稳定的那一帧:本函数不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_briefing_frame` 读这一帧的全部读数。
    2. 上报:首领读到了名字、其中有的对不上名单,或词缀读到了名字、其中有的纠不回名单
       → 什么都不写,交回失败(错名写进状态会直接进线分的 boss/词缀分量;bot 的画面 op
       收到以后这一轮失败,回主循环重新观察)。
       其余情况写状态容器——敌人词缀(纠名后的规范名)、位面首领、敌人难度
       (``report_screen_briefing_obs``:读到非空就覆写,读空不写),再把词缀登记进效果账本。
       ``session`` 为空(没有对局上下文)时不写,只产读数。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、上报用的载荷(失败时是 ``None``)。失败与否看 ``boss_name_unlisted``
        和 ``affix_name_unlisted``。
    """
    obs = BriefingObservation()
    if session is not None and not frame_is_live():
        session = None
    obs.reading = read_briefing_frame(ctx, screen)
    if obs.boss_name_unlisted or obs.affix_name_unlisted:
        # 哪个名字没对上,纠名那一步已经打过告警;这里不再重复。
        return obs
    reading = obs.reading
    obs.briefing = CwScreenBriefingObs(
        on_screen=True,
        enemy_affixes=list(reading.affixes_canonical) if reading.affixes_canonical else None,
        plane_bosses=list(reading.bosses_canonical) if reading.bosses_canonical else None,
        enemy_difficulty=reading.enemy_difficulty,
        screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_briefing_obs(gs_of_ctx(ctx, session), obs.briefing)
        _register_affixes(session, obs.briefing.enemy_affixes)
    return obs


def _register_affixes(session: StrategySession, names: list[str]) -> None:
    """把这一局的敌人词缀登记进效果账本。

    登记体自己按已登记条目去重(每次进简报屏都重读)。命中结构化注册的词缀才入账本;
    登记失败不阻塞(登记面是 best-effort)。
    """
    if not names:
        return
    from sr_od.application.currency_war.kernel.cw_affix_effects import (
        register_affixes_from_names,
    )
    try:
        registered = register_affixes_from_names(session, names)
        if registered:
            log.info('[cw-briefing] 词缀效果账本登记: %s', registered)
    except Exception as e:   # noqa: BLE001  登记面失败不阻塞
        log.warning(f'[cw-briefing] 词缀效果账本登记失败(不阻塞): {e}')


class BriefingObserver(CwScreenObserverBase[BriefingObservation]):
    """简报画面(``货币战争-简报``)的观察器:调同一个底层函数。"""

    screen_name: str = BRIEFING_SCREEN
    extras_doc: dict[str, str] = BRIEFING_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> BriefingObservation:
        """调 :func:`observe_briefing_screen` 一次,返回观察载体。"""
        return observe_briefing_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: BriefingObservation) -> str | None:
        """首领名或词缀名对不上名单的那一帧没写;读数照样给 agent。"""
        if obs.boss_name_unlisted:
            return BOSS_NAME_UNLISTED_REASON
        if obs.affix_name_unlisted:
            return AFFIX_NAME_UNLISTED_REASON
        return None

    def extras_of(self, obs: BriefingObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return briefing_extras_of(obs.reading)
