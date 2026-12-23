"""位面详情画面的观察函数与画面观察器:从一张截图读出全部读数,并写进对局状态。

模块级函数 :func:`observe_plane_detail_screen` 是识别的底层函数——MCP 的画面观察器(``analyze_screen``
在位面详情画面上的入口)调它一次:认一遍(``read_plane_detail_frame``),再把读到的敌人词缀和首领名
写进对局状态。

bot 这边读位面详情的是接管补采的画面 op(``CwScreenPlaneIntel``,同目录 cw_screen_plane_intel.py)。
它要连看三个位面才一起上报,所以调的是同一个认一遍函数和同一个上报写门(``report_screen_plane_intel_obs``),
不调本函数。
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.plane_intel import (
    CwScreenPlaneIntelObs,
    report_plane_boss_obs,
    report_screen_plane_intel_obs,
)
from sr_od.application.currency_war.obs.cw_plane_detail_obs import (
    PLANE_DETAIL_SCREEN_NAME,
    PlaneDetailFrameReading,
    read_plane_detail_frame,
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

#: 回执原因,一句,由本模块的观察器产生。
NOTHING_NEW_REASON: str = '位面详情这一帧没有读到对局状态里还没有的词缀或首领名字，没有东西要写'
BOSS_SINGLE_EVIDENCE_REASON: str = (
    '位面详情这一帧读到了首领名，但没把握它属于第几个位面（位面卡上的环和详情条节点编号'
    '要读出同一个位面才写），首领名没有写进对局状态；名字在给 agent 的结果里')
AFFIX_NAME_UNLISTED_REASON: str = (
    '位面详情这一帧读到了词缀名，但有的纠不回词缀名单里的准确名字，词缀名单没有写进'
    '对局状态；名字在给 agent 的结果里（原样）')

#: 给 agent 看的字段说明(键集 = ``plane_detail_extras_of`` 返回的键集)。
PLANE_DETAIL_EXTRAS_DOC: dict[str, str] = {
    'node_types': '底部节点条的读数 list(正在看的那个位面的全部节点,从左到右);每格 {slot, type, cx, cy}。'
                  'slot 从 1 数。type 是节点类型:battle 战斗节点 / encounter 遭遇节点 / supply 补给节点 / '
                  'reward 奖励节点 / boss 首领节点 / tea_break 幕后茶歇(奇遇伙伴带来的特殊奖励节点);'
                  'diamond、main_star、planet、skip 是另外四种图标,游戏里叫什么没有核实,先按图标的样子叫;'
                  'unknown 是这一格没认出来。最后一格按位置恒为 boss。'
                  'cx、cy 是节点圆心的坐标,点它就是选中这个节点。一格都没认出来时整个是 null',
    'viewing_plane': '正在看第几个位面 int(1 到 3),看位面卡上的环认的;认不出是 null',
    'node_type_label': '详情条上选中节点的类型名(画面原文,如「首领节点」);读不到是 null',
    'boss_name': '选中的是首领节点时,详情条首领大图标认出的首领名;选中的不是首领、或者认不出,是 null。'
                 '想知道某个位面的首领,先点那个位面的卡,再点节点条最后一格,每次点完等一两秒再重新读屏。'
                 '首领名以这里为准:对局状态里的首领名单不一定会跟着写上(要位面卡上的环和详情条节点编号'
                 '读出同一个位面才写),没写时 state_sync 的 reason 会说明',
    'affixes': '底部词缀横条上的敌人词缀名 list,从左到右;空列表 = 这个位面没有词缀,或词缀名没读出来'
               '(读区没建档时也是空列表),分不开,拿不准看图。名字已纠正到词缀名单里的准确名字,'
               '有纠不回来的名字时给文字识别的原样名字。效果原文用 MCP cw_affix_lookup 查',
}


@dataclass
class PlaneDetailObservation:
    """位面详情一帧的观察载体:读数,和这一帧有没有往对局状态里写进东西。"""

    #: 这一帧的全部读数。
    reading: PlaneDetailFrameReading = field(default_factory=PlaneDetailFrameReading)
    #: 这一帧有没有往对局状态里写进东西(敌人词缀,或者某个位面的首领名)。
    written: bool = False
    #: 这一帧读到了首领名、但「正在看第几个位面」没有两样证据一致,首领名没写进对局状态。
    boss_unfilled: bool = False

    @property
    def affix_name_unlisted(self) -> bool:
        """读到了词缀名、但有纠不回名单的:词缀名单这一帧不写(首领名照常)。"""
        return bool(self.reading.affixes) and self.reading.affixes_canonical is None


def plane_detail_extras_of(obs: PlaneDetailObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。"""
    r = obs.reading
    return {
        'node_types': r.nodes,
        'viewing_plane': r.viewing_plane,
        'node_type_label': r.node_type_label,
        'boss_name': r.boss_icon_name,
        'affixes': (list(r.affixes_canonical) if r.affixes_canonical is not None
                    else list(r.affixes)),
    }


def _register_affixes(session: StrategySession, names: list[str]) -> None:
    """把读到的敌人词缀登记进效果账本(登记体按已登记条目去重;登记失败不阻塞)。"""
    if not names:
        return
    from sr_od.application.currency_war.kernel.cw_affix_effects import (
        register_affixes_from_names,
    )
    with contextlib.suppress(Exception):
        registered = register_affixes_from_names(session, names)
        if registered:
            log.info('[cw-plane-detail] 词缀效果账本登记: %s', registered)


def observe_plane_detail_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
) -> PlaneDetailObservation:
    """从一张位面详情截图读出全部读数,并把读到的敌人词缀和首领名写进对局状态。

    MCP 的画面观察器(``analyze_screen`` 在位面详情画面上写状态的入口)调的就是这一个函数。
    调用方必须给已经稳定的那一帧:本函数不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_plane_detail_frame` 读这一帧的全部读数。
    2. 上报(``session`` 不为空时):
       - 敌人词缀走 ``report_screen_plane_intel_obs`` 原有的写门(对局状态里还没有词缀才写;
         是随机猜出来的那份就换成读到的;写的是纠名后的规范名)。这一帧词缀横条一个名字都没读
         出来时不报——空名单不是「亲眼看过了没有词缀」的证据,报了会把随机猜出来的那份抹成空的;
         读到了但有纠不回名单的名字也不报,同「空名单」处理(半截名单会把猜出来的那份顶掉);
       - 详情条选中的是首领节点、大图标认出了名字、并且「正在看第几个位面」有两样证据说的是
         同一个位面(位面卡上的环、详情条节点编号)时,把这个名字填进对局状态里那个位面的格子,
         那格里已经有名字就不动(``report_plane_boss_obs``)。只认出环、编号没读出来或者对不上时
         不填:填错一格以后没有东西会改回来,宁可这一格先空着。
       读不到的不写,这一帧没有「观察失败」这一说。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、这一帧有没有写进东西。
    """
    if session is not None and not frame_is_live():
        session = None
    obs = PlaneDetailObservation(reading=read_plane_detail_frame(ctx, screen))
    if session is None:
        return obs
    # ===== 上报:写语句只在这里 =====
    gs = gs_of_ctx(ctx, session)
    seq_before = gs.write_seq
    reading = obs.reading
    report_screen_plane_intel_obs(gs, CwScreenPlaneIntelObs(
        on_screen=True, screen=screen,
        enemy_affixes=(list(reading.affixes_canonical)
                       if reading.affixes_canonical else None)))
    if reading.boss_icon_name is not None:
        if reading.viewing_plane is not None and reading.viewing_plane == reading.detail_plane:
            report_plane_boss_obs(gs, reading.viewing_plane, reading.boss_icon_name)
        else:
            obs.boss_unfilled = True
    obs.written = gs.write_seq != seq_before
    if reading.affixes_canonical is not None:
        _register_affixes(session, reading.affixes_canonical)
    return obs


class PlaneDetailObserver(CwScreenObserverBase[PlaneDetailObservation]):
    """位面详情画面(``货币战争-位面详情``)的观察器:调底层函数。"""

    screen_name: str = PLANE_DETAIL_SCREEN_NAME
    extras_doc: dict[str, str] = PLANE_DETAIL_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> PlaneDetailObservation:
        """调 :func:`observe_plane_detail_screen` 一次,返回观察载体。"""
        return observe_plane_detail_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: PlaneDetailObservation) -> str | None:
        """没往对局状态里写进东西的那一帧没写;读数照样给 agent。"""
        if obs.written:
            return None
        if obs.boss_unfilled:
            return BOSS_SINGLE_EVIDENCE_REASON
        if obs.affix_name_unlisted:
            return AFFIX_NAME_UNLISTED_REASON
        return NOTHING_NEW_REASON

    def extras_of(self, obs: PlaneDetailObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return plane_detail_extras_of(obs)
