"""主角光环选择画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_aura_select_screen` 是识别的底层函数——画面 op(``CwScreenAuraSelect``,同目录
cw_screen_aura_select.py)与画面观察器(``analyze_screen`` 在主角光环选择画面上写状态的入口)调的都是它:
识别只有这一段,两边只是调用方不同。读画面的代码在 ``obs/cw_aura_select_obs``(``read_aura_select_frame``);
本函数负责编排,和把读数写进状态容器。

画面刚淡入时标志还找不到、要等一下重找的那一段是画面 op 的事,不在底层函数里:调用方给进来的必须是
已经确认在主角光环选择画面上的那一帧。选卡、拖主角、确认是动作,也留在画面 op 的动作节点。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.aura_select import (
    CwScreenAuraSelectObs,
    report_screen_aura_select_obs,
)
from sr_od.application.currency_war.obs.cw_aura_select_obs import (
    AURA_SELECT_SCREEN,
    AuraSelectFrameReading,
    read_aura_select_frame,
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

#: 回执原因,四句,都由本模块的观察器产生。
AURA_NAMES_UNREAD_REASON: str = '没读到光环卡的名字，本帧的状态不可用'
AURA_NAMES_UNLISTED_REASON: str = '光环卡的名字对不上名单，本帧的状态不可用'
AURA_CENTERS_UNARCHIVED_REASON: str = '光环卡的区域没建档，本帧的状态不可用'
AURA_SLOTS_UNARCHIVED_REASON: str = '预览槽的区域没建档，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``aura_select_extras_of`` 返回的键集)。
AURA_SELECT_EXTRAS_DOC: dict[str, str] = {
    'aura_left': '左卡光环的名字(名单里的规范名),对应效果用 MCP cw_spot_light_lookup 查;'
                 '名字对不上名单时给画面上的原样名。',
    'aura_right': '右卡光环的名字,说明同左卡。',
    'protagonist': '中央主角槽里显示的角色(本轮选定的主角)规范名;空槽 / 槽里没认出来 / '
                   '槽区域没建档 = null。拖角色入槽后变、确认前就可读。',
    'slot_points': '预览区拖拽源点排表:键 front/back,各键 = [{slot, cx, cy}] 列表'
                   '(slot 从 1 数,画面从左到右,cx/cy = 该格卡片的中心,1080p 像素);'
                   '后台格数按对局状态里的格数选布局档,该布局没建档时整项是 null。',
    'aura_selected_slot': '被选中的光环卡位:1 = 左卡;null = 没有卡被选中,或者选中的是右卡'
                          '(这一版读不出右卡)。选主角光环前看它:目标卡已经选中就不用再点卡。',
    'aura_card_selected': '有没有卡被选中(看横幅提示):true / false;横幅区域没建档是 null。'
                          '要与 aura_selected_slot 一起看——它为 true 而 aura_selected_slot 是 null,'
                          '选中的就是右卡。',
}


@dataclass
class AuraSelectObservation:
    """主角光环选择一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: AuraSelectFrameReading
    #: 上报用的载荷。名字没读到 / 对不上名单 / 光环卡或预览槽区域没建档时是 ``None``。
    aura_select: CwScreenAuraSelectObs | None

    @property
    def names_unread(self) -> bool:
        """左右任一卡的名字都没读到。"""
        return not self.reading.raw_left or not self.reading.raw_right

    @property
    def names_unlisted(self) -> bool:
        """名字都读到了,但任一槽归一失败(对不上名单)。"""
        return (not self.names_unread
                and (not self.reading.aura_left or not self.reading.aura_right))

    @property
    def centers_missing(self) -> bool:
        """光环卡的区域没建档,中心取不出来。"""
        return self.reading.aura_centers is None

    @property
    def slots_missing(self) -> bool:
        """预览槽的区域没建档,拖拽源点产不出来。"""
        return self.reading.preview_points is None


def aura_select_extras_of(reading: AuraSelectFrameReading) -> dict:
    """把这一帧的读数拼成给 agent 看的结果:名字给归一后的规范名,
    纠不回的槽给画面上的原样名;读不到的槽给 ``None``;中央主角槽角色与
    槽位坐标排表同源同帧(布局档没建档是 ``None``;出口转为 [{slot, cx, cy}])。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

    slot_points: dict[str, list[dict]] | None = None
    if reading.preview_points is not None:
        slot_points = {
            row: [indexed_point_item(slot_no, pt[0], pt[1])
                  for slot_no, pt in enumerate(pts, 1)]
            for row, pts in reading.preview_points.items()
        }
    return {
        'aura_left': reading.aura_left or reading.raw_left or None,
        'aura_right': reading.aura_right or reading.raw_right or None,
        'protagonist': reading.center_char,
        'slot_points': slot_points,
        'aura_selected_slot': reading.selected_slot,
        'aura_card_selected': reading.card_selected,
    }


def observe_aura_select_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> AuraSelectObservation:
    """从一张主角光环选择画面截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在主角光环选择画面上写状态的入口)调的都是这一个函数:
    识别的底层只有它,两边只是调用方不同。

    调用方必须给已经确认在主角光环选择画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。

    它做两步:

    1. 认一遍:调 :func:`read_aura_select_frame` 读这一帧的全部读数(左右卡名 + 归一 + 光环卡中心
       + 预览槽拖拽源点 + 中央主角槽角色;后台格数按对局状态 ``back_layout`` 选布局档)。
    2. 上报:名字没读到 / 对不上名单 / 光环卡或预览槽区域没建档 → 什么都不写,交回失败(错名写进状态会
       一路传到选卡记账;bot 的画面 op 收到以后这一轮失败,回主循环重新观察)。其余情况交回载荷——
       ``session`` 不为空时调 ``report_screen_aura_select_obs``:光环名(名单里的规范名)写
       ``aura_select_opts``,被选中的卡位写 ``aura_selected_slot``,中央主角槽角色写
       ``aura_protagonist``(空槽明确写空)。中央槽的读数
       不进失败门:槽区域没建档 / 有卡没认出只让这一项不写,光环名照常上报。坐标不上报:卡中心与
       预览槽是固定建档几何,bot 动作直接读画面档(备战部署同口径),给 agent 的坐标走 ``extras``。

    历史图(调用方传图片路径读的图,不是刚从游戏窗口截的)按「没有对局上下文」处理:读数照出,
    一步都不写——一张旧图的读数不属于正在跑的那一局。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、上报用的载荷。名字没读到看 ``names_unread``,对不上名单看 ``names_unlisted``,
        光环卡区域没建档看 ``centers_missing``,预览槽区域没建档看 ``slots_missing``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_aura_select_frame(ctx, screen)
    obs = AuraSelectObservation(reading=reading, aura_select=None)
    if (obs.names_unread or obs.names_unlisted or obs.centers_missing
            or obs.slots_missing):
        log.warning('[cw-aura] 光环观察失败,本帧不写状态: left=%r right=%r centers=%s slots=%s',
                    reading.raw_left, reading.raw_right,
                    '缺档' if obs.centers_missing else '有',
                    '缺档' if obs.slots_missing else '有')
        return obs
    obs.aura_select = CwScreenAuraSelectObs(
        on_screen=True, aura_left=reading.aura_left, aura_right=reading.aura_right,
        center_occupied=reading.center_occupied, protagonist=reading.center_char,
        selected_slot=reading.selected_slot, screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_aura_select_obs(gs_of_ctx(ctx, session), obs.aura_select)
    return obs


class AuraSelectObserver(CwScreenObserverBase[AuraSelectObservation]):
    """主角光环选择画面(``货币战争-主角光环选择``)的观察器:调同一个底层函数。"""

    screen_name: str = AURA_SELECT_SCREEN
    extras_doc: dict[str, str] = AURA_SELECT_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> AuraSelectObservation:
        """调 :func:`observe_aura_select_screen` 一次,返回观察载体。"""
        return observe_aura_select_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: AuraSelectObservation) -> str | None:
        """名字没读到、对不上名单、光环卡或预览槽区域没建档的那一帧没写;读数照样给 agent。"""
        if obs.names_unread:
            return AURA_NAMES_UNREAD_REASON
        if obs.names_unlisted:
            return AURA_NAMES_UNLISTED_REASON
        if obs.centers_missing:
            return AURA_CENTERS_UNARCHIVED_REASON
        if obs.slots_missing:
            return AURA_SLOTS_UNARCHIVED_REASON
        return None

    def extras_of(self, obs: AuraSelectObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return aura_select_extras_of(obs.reading)
