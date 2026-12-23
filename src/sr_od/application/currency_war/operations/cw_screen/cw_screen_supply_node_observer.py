"""补给节点画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。
模块级函数 observe_supply_node_screen 是识别的底层函数:画面 op(cw_screen_supply_node)的实机读链与
画面观察器(analyze_screen 在补给节点画面上写状态的入口)调的都是它,识别只有这一段。
选卡、刷新是动作,留在画面 op 的决策节点。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    gs_of_ctx,
    observe_node_anchor,
)
from sr_od.application.currency_war.kernel.cw_screen_report.supply_node import (
    CwScreenSupplyNodeObs,
    report_screen_supply_node_obs,
)
from sr_od.application.currency_war.obs.cw_node_obs import (
    SUPPLY_REFRESH_BTN_DX,
    SUPPLY_SCREEN,
    SupplyFrameReading,
    read_supply_frame,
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

#: 回执原因,由本模块的观察器产生。
OPTIONS_UNREAD_REASON: str = '没读到补给节点的选项，本帧的状态不可用'

#: 给 agent 看的字段说明(键集 = ``supply_node_extras_of`` 返回的键集)。
SUPPLY_NODE_EXTRAS_DOC: dict[str, str] = {
    'options': '各列选项,画面从左到右,每列 {slot, kind, char, equip, extra_equips, has_diamond, anchor_text, cx, cy}:'
               'slot 从 1 数;kind = char(角色卡)/ supply_box(武装箱组合卡)/ unknown(卡名行的字既不是角色名也不是武装箱名);'
               'char = 角色名(只有角色卡有);equip / extra_equips = 这一列的装备名(画面上读到的原文);'
               'has_diamond = 装备里有红钻 / 蓝钻 / 财富宝钻;anchor_text = 卡名行原文;'
               'cx/cy = 点卡坐标(点卡身 = 选中,再点「确认」才生效)。'
               '一列都没读到是 null,不是空列表。'
               '装备没读到时 equip、extra_equips、has_diamond 都是 null;没有第二件时 extra_equips 是 []。'
               '武装箱组合卡的 char 是空字符串(卡上没有角色)。'
               'char 是 null 时是没认出角色名:kind 是 unknown 是卡名行读到了、没认成角色名;'
               'kind 也是 null 是这一列只认出了装备、卡名行没读到,这时 anchor_text 也是 null。'
               '装备效果用 MCP cw_equip_lookup 查。',
    'refresh_left': '底行「剩余次数:N」里的 N(刷新还能用几次);没读到 = null。',
    'refresh_point': '刷新圆钮的点击坐标 (x, y);没读到「剩余次数」= null。刷新会重掷全部选项。',
    'node_pos': '顶部节点条读出的 [位面, 轮次],例如 [1, 5] = 备战阶段 1-5;没读到 = null。',
}


@dataclass
class SupplyNodeObservation:
    """补给节点一帧的观察载体:读数、节点条锚定的处置标记,和上报用的载荷。"""

    #: 这一帧的全部读数。
    reading: SupplyFrameReading
    #: 上报用的载荷。选项读缺时也在(选项为空)——画面 op 靠「选项为空」走零点击结束那条路。
    supply: CwScreenSupplyNodeObs
    #: 顶部节点条锚定后状态容器交回的处置标记(``observe_node_anchor`` 的返回值);
    #: 没读到节点条 / 没有对局上下文 = None。画面 op 用它判「备战帧是否已锚定过本节点」。
    anchor_token: str | None = None

    @property
    def options_unread(self) -> bool:
        """一列选项都没读到。"""
        return not self.reading.options


def supply_node_extras_of(obs: SupplyNodeObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果(合并为 options=[{slot, ..., cx, cy}])。
    空值两态:一列都没读到 options 是 null;一列里装备没读到(空串)equip、extra_equips、has_diamond 是 null;
    孤儿列(只认出了装备、卡名行没读到,拼装层凭「卡名行原文是空串」认出;读数载体的 kind 被兜底成 char,
    这里不改读数载体)kind、char、anchor_text 都给 null;卡名行读到了、没认成角色名的列(kind 是 unknown)
    char 给 null;武装箱组合卡的 char 照给空串(卡上没有角色,规则值)。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

    options: list[dict] = []
    for slot_no, (opt, pt) in enumerate(obs.reading.options, 1):
        d = asdict(opt)
        d.pop('slot', None)
        if not d['equip']:
            # 装备没读到:第二件和带钻判断也无从谈起
            d['equip'] = None
            d['extra_equips'] = None
            d['has_diamond'] = None
        else:
            d['extra_equips'] = list(d['extra_equips'])
        if d['anchor_text'] == '':
            # 孤儿列:归并时装备簇离每个卡名行都太远、自成一列,卡名行没读到
            d['kind'] = None
            d['char'] = None
            d['anchor_text'] = None
        elif d['kind'] == 'unknown':
            # 卡名行读到了、没认成角色名
            d['char'] = None
        options.append(indexed_point_item(slot_no, pt.x, pt.y, **d))
    return {
        'options': (None if obs.options_unread else options),
        'refresh_left': obs.reading.refresh_left,
        'refresh_point': (None if obs.reading.refresh_point is None
                          else (obs.reading.refresh_point[0] + SUPPLY_REFRESH_BTN_DX,
                                obs.reading.refresh_point[1])),
        'node_pos': (None if obs.reading.node_pos is None else list(obs.reading.node_pos)),
    }


def observe_supply_node_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> SupplyNodeObservation:
    """从一张补给节点截图读出全部读数并写进状态容器;画面 op 的实机读链与画面观察器调的都是它。
    调用方必须给已确认在补给节点画面上的那一帧,本函数不等画面、不停光标、不截图、不点击;screen = 画面(RGB,1920×1080);session None = 没有对局上下文。
    有对局上下文才写:节点条锚定,选项写 supply、supply_opts_xy、supply_refresh_left;一列都没读 → 什么都不写,载荷选项为空;历史图同无上下文,只读不写。
    """
    if session is not None and not frame_is_live():
        session = None
    gs = gs_of_ctx(ctx, session) if session is not None else None
    reading = read_supply_frame(
        ctx, screen, None if gs is None else gs.node_seq_by_plane.value)
    supply = CwScreenSupplyNodeObs(
        in_node=True, options=[o for o, _pt in reading.options],
        # 每列的点击点随名单一并上报(动作 op 按槽位从对局状态取点,与给 agent 看的坐标同一个来源)。
        points=[(int(pt.x), int(pt.y)) for _o, pt in reading.options],
        refresh_left=reading.refresh_left, screen=screen)
    anchor_token: str | None = None
    if gs is not None and reading.node_pos is not None:
        # ===== 节点条锚定:写语句只在这里 =====
        anchor_token = observe_node_anchor(
            gs, reading.node_pos, trigger_screen=SUPPLY_SCREEN,
            actor='CwScreenSupplyNode')
    if gs is not None and supply.options:
        # ===== 上报:写语句只在这里 =====
        report_screen_supply_node_obs(gs, supply)
    return SupplyNodeObservation(reading=reading, supply=supply, anchor_token=anchor_token)


class SupplyNodeObserver(CwScreenObserverBase[SupplyNodeObservation]):
    """补给节点(``货币战争-补给``)的观察器:调同一个底层函数。"""

    screen_name: str = SUPPLY_SCREEN
    extras_doc: dict[str, str] = SUPPLY_NODE_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> SupplyNodeObservation:
        """调 :func:`observe_supply_node_screen` 一次,返回观察载体。"""
        return observe_supply_node_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: SupplyNodeObservation) -> str | None:
        """选项读缺的那一帧没写;读数照样给 agent。"""
        return OPTIONS_UNREAD_REASON if obs.options_unread else None

    def extras_of(self, obs: SupplyNodeObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return supply_node_extras_of(obs)
