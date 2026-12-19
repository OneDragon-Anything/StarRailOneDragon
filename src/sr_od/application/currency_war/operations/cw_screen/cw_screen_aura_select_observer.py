"""主角光环选择画面的观察函数与画面观察器:``observe_aura_select_screen`` 是识别的底层函数,画面 op(``CwScreenAuraSelect``)与画面观察器(``analyze_screen`` 写状态的入口)调的都是它。
读画面的代码在 ``obs/cw_aura_select_obs``(``read_aura_select_frame``);本模块负责编排与把读数写进状态容器。调用方必须给已确认在本画面上的那一帧(画面刚淡入的等待归画面 op);选卡、拖主角、确认等动作也留在画面 op。
光环名单每帧都写:认不出的格(读不到字,或读到的字过不了归一门)写 ``CANDIDATE_UNKNOWN`` 标记;选中卡位与中央主角槽角色照常写,不再跟着卡名不写。建档缺失(光环卡区、预览槽位档)= 配置问题,仍是整帧不写交回失败。
历史图(调用方传图片路径读的图)按「没有对局上下文」处理:读数照出,一步都不写。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    CANDIDATE_UNKNOWN,
    candidate_replaced_known,
    candidate_unknown_slots,
    gs_of_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SLOT_UNKNOWN,
)
from sr_od.application.currency_war.kernel.cw_observe import (
    note_unknown_candidates,
)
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

#: 回执原因,两句,都由本模块的观察器产生(配置问题类;卡名读不清不再是失败,
#: 名单照写、看回执的 ``unknown_slots.options``)。
AURA_CENTERS_UNARCHIVED_REASON: str = '光环卡的区域没建档，本帧的状态不可用'
AURA_SLOTS_UNARCHIVED_REASON: str = '预览槽的区域没建档，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``aura_select_extras_of`` 返回的键集)。
AURA_SELECT_EXTRAS_DOC: dict[str, str] = {
    'aura_left': '左卡光环的名字(名单里的规范名),对应效果用 MCP cw_spot_light_lookup 查;'
                 '读到的字过不了归一门时给画面上的原样名(认不出的格看回执 unknown_slots.options);'
                 '整卡没读到字 = null。',
    'aura_right': '右卡光环的名字,说明同左卡。',
    'protagonist': '中央主角槽里显示的角色(本轮选定的主角)规范名;空槽 / 槽里没认出来 / '
                   '槽区域没建档 = null。拖角色入槽后变、确认前就可读。',
    'slot_points': '预览区拖拽源点排表:键 front/back,各键 = [{slot, cx, cy}] 列表'
                   '(slot 从 1 数,画面从左到右,cx/cy = 该格卡片的中心,1080p 像素);'
                   '后排那一排的格数取自对局状态里记下的后排格数(上一次读备战画面时记的);'
                   '对局状态里没有后排格数时 back 是 null,front 照给;'
                   '传图片路径读的图上 back 也是 null;对应格数档没建档时整项是 null。',
    'aura_selected_slot': '被选中的光环卡位:1 = 左卡;null = 没有卡被选中,或者选中的是右卡'
                          '(这一版读不出右卡)。选主角光环前看它:目标卡已经选中就不用再点卡。',
    'aura_card_selected': '有没有卡被选中(看横幅提示):true / false;横幅区域没建档是 null。'
                          'true 里混着横幅上的字没读出来,拿不准看图。'
                          '要与 aura_selected_slot 一起看——它为 true 而 aura_selected_slot 是 null,'
                          '选中的就是右卡。',
    'gold': '右下角「持有 N」的 N(手里有多少金币;刷新光环候选花的钱就从这里扣)。'
            '金币图标和数字都在右下角常态位的那一帧给数字;图标不在(被面板盖住、画面在过渡)、'
            '数字不是纯数字、数值超出合理带时是 null,不猜、不补默认值。',
}


@dataclass
class AuraSelectObservation:
    """主角光环选择一帧的观察载体:读数,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: AuraSelectFrameReading
    #: 上报用的载荷。光环卡或预览槽区域没建档(配置问题)时是 ``None``。
    aura_select: CwScreenAuraSelectObs | None = None
    #: 这一帧的名单写没写进对局状态(实时帧、有对局上下文才写)。
    reported: bool = False

    @property
    def names_unread(self) -> bool:
        """左右任一卡的名字都没读到。"""
        return not self.reading.raw_left or not self.reading.raw_right

    @property
    def names_written(self) -> tuple[str, ...]:
        """这一帧写进对局状态的名单(认不出的格是标记);没写 = 空元组。"""
        if self.aura_select is None:
            return ()
        return (self.aura_select.aura_left or CANDIDATE_UNKNOWN,
                self.aura_select.aura_right or CANDIDATE_UNKNOWN)

    @property
    def unknown_slots(self) -> tuple[int, ...]:
        """写进对局状态的名单里认不出的格位(1 基卡位:1 = 左卡,2 = 右卡)。"""
        return candidate_unknown_slots(list(self.names_written))

    @property
    def names_unlisted(self) -> bool:
        """名单里有认不出的格(对不上名单,或整格没读到字)。
        一条龙的画面 op 据此以失败结束这次访问、交回主循环重新读屏;agent 这边名单照写,看回执的 ``options``。"""
        return bool(self.unknown_slots)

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
    过不了归一门的槽给画面上的原样名;读不到字的槽给 ``None``;中央主角槽角色与
    槽位坐标排表同源同帧(布局档没建档是 ``None``;出口转为 [{slot, cx, cy}])。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

    slot_points: dict[str, list[dict]] | None = None
    if reading.preview_points is not None:
        slot_points = {
            row: [indexed_point_item(slot_no, pt[0], pt[1])
                  for slot_no, pt in enumerate(pts, 1)]
            for row, pts in reading.preview_points.items()
        }
        if not reading.back_count_known:
            # 后排格数不是这一局记下的(历史图 / 没写):后排那一排不给,前排照给
            slot_points['back'] = None
    return {
        'aura_left': reading.aura_left or reading.raw_left or None,
        'aura_right': reading.aura_right or reading.raw_right or None,
        'protagonist': reading.center_char,
        'slot_points': slot_points,
        'aura_selected_slot': reading.selected_slot,
        'aura_card_selected': reading.card_selected,
        'gold': reading.gold,
    }


def observe_aura_select_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> AuraSelectObservation:
    """从一张主角光环选择画面截图读出全部读数并写进状态容器;画面 op 与 ``analyze_screen`` 画面观察器共用这一个识别底层。
    调用方必须给已确认在本画面上的那一帧:本函数不等画面、不停光标、不截图、不点击。光环名单每帧都写:认不出的格写标记(读不到字,或读到的字过不了归一门);选中卡位与中央主角槽角色照常写。光环卡区或预览槽位档没建档 = 配置问题,什么都不写交回失败;中央主角槽读数不进失败门(没认出只让该项不写)。
    历史图按「没有对局上下文」处理:读数照出,一步都不写。失败诊断看 ``centers_missing`` / ``slots_missing``;卡名读不清看回执的 ``unknown_slots.options``。
    """
    if session is not None and not frame_is_live():
        session = None
    obs = AuraSelectObservation(reading=read_aura_select_frame(ctx, screen))
    reading = obs.reading
    if obs.centers_missing or obs.slots_missing:
        log.warning('[cw-aura] 光环观察失败,本帧不写状态: centers=%s slots=%s',
                    '缺档' if obs.centers_missing else '有',
                    '缺档' if obs.slots_missing else '有')
        return obs
    # 上报载荷的名字逐格给:认不出的格(读不到字,或过不了归一门)写标记。
    names = [r.canon if r.tier != SLOT_UNKNOWN else CANDIDATE_UNKNOWN
             for r in reading.resolved]
    obs.aura_select = CwScreenAuraSelectObs(
        on_screen=True, aura_left=names[0], aura_right=names[1],
        center_occupied=reading.center_occupied, protagonist=reading.center_char,
        selected_slot=reading.selected_slot, screen=screen)
    if session is not None:
        gs = gs_of_ctx(ctx, session)
        previous = gs.aura_select_opts.value
        replaced_known = candidate_replaced_known(
            previous, list(names), by_slot=True)
        # ===== 上报:写语句只在这里 =====
        report_screen_aura_select_obs(gs, obs.aura_select)
        obs.reported = True
        note_unknown_candidates(
            'aura_select_opts',
            ';'.join(f'第{i}格' + (f'(原文「{r.raw}」)' if r.raw else '(没读到字)')
                     for i, r in enumerate(reading.resolved, 1)
                     if r.tier == SLOT_UNKNOWN),
            unknown_slots=obs.unknown_slots, previous=previous,
            replaced_known=replaced_known, screen=screen)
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
        """名单每帧都写(认不出的格写标记);光环卡或预览槽区域没建档(配置问题)的那一帧没写,回执带原因。"""
        if obs.centers_missing:
            return AURA_CENTERS_UNARCHIVED_REASON
        if obs.slots_missing:
            return AURA_SLOTS_UNARCHIVED_REASON
        return None

    def unknown_slots_of(
            self, obs: AuraSelectObservation) -> dict[str, list[int] | None] | None:
        """这一帧写进对局状态的名单里认不出的格位(1 基卡位);这一帧没写 = None。"""
        if not obs.reported:
            return None
        return {'options': list(obs.unknown_slots)}

    def extras_of(self, obs: AuraSelectObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return aura_select_extras_of(obs.reading)
