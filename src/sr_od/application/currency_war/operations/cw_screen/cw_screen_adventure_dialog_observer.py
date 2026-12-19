"""茶歇对话画面的观察函数与画面观察器:从一张截图读出所在子态和内容,并写进状态容器。
模块级函数 observe_adventure_dialog_screen 是识别的底层函数——画面 op(CwScreenAdventureDialog)的
实机读链与 analyze_screen 的画面观察器调的都是它,识别只有这一段;读画面代码在 obs/cw_adventure_dialog_obs。
点箭头推进对话、点选项卡、点卡上确认是动作,留在画面 op。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import gs_of_ctx
from sr_od.application.currency_war.kernel.cw_screen_report.adventure_dialog import (
    CwScreenAdventureDialogObs,
    report_screen_adventure_dialog_obs,
)
from sr_od.application.currency_war.obs.cw_adventure_dialog_obs import (
    ADVENTURE_DIALOG_OPTIONS_SCREEN,
    ADVENTURE_DIALOG_SCREEN,
    AdventureDialogFrameReading,
    read_adventure_dialog_frame,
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
NOTHING_READ_REASON: str = '茶歇对话这一帧伙伴名和选项卡的选项都没读到，本帧没写'

#: 给 agent 看的字段说明(键集 = 茶歇对话画面上 ``adventure_dialog_extras_of`` 返回的键集)。
ADVENTURE_DIALOG_EXTRAS_DOC: dict[str, str] = {
    'substate': '这一帧是哪个子态:dialog = 对话页(右下角有箭头,点箭头推进对话);card = 选项卡页'
                '(右侧列着几张选项卡,没有箭头);other = 两个都不是(过渡帧)。'
                '走 analyze_screen 这条路时恒为 dialog:这个画面只认得出有箭头的对话页,选项卡页认不出本画面。',
    'partner_name': '伙伴的名字(只在对话页读;读不到是 null)。名字是画面上的原文,没有纠正成名单里的准确名字。',
    'advance_point': '对话页箭头的中心坐标 (x, y),点它推进一页对话;不在对话页 / 区域没建档 = null。',
}

#: 选项步画面(货币战争-茶歇对话-选项)比对话页多给的键:选项卡页在这里是识别范围本身。
ADVENTURE_DIALOG_OPTIONS_EXTRAS_DOC: dict[str, str] = {
    **ADVENTURE_DIALOG_EXTRAS_DOC,
    'card_options': '对话里选项卡的选项 list,自上而下,每项 {slot, text, cx, cy}:slot 从 1 数;text = 这张卡上的全部文字'
                    '(标题行和说明行接在一起);cx/cy = 点这张卡的 1080p 坐标。'
                    '选项一个都没读到时这个键不出现(选项卡页和过渡帧分不开)。'
                    '选卡之前先看 text:有的选项会让队伍失去生命值。',
}


@dataclass
class AdventureDialogObservation:
    """茶歇对话一帧的观察载体:读数、上报用的载荷。"""

    #: 这一帧的读数(子态、伙伴名、选项卡、推进点)。
    reading: AdventureDialogFrameReading
    #: 上报用的载荷。没读到的域在载荷里是空(report 对空域跳写)。
    dialog: CwScreenAdventureDialogObs

    @property
    def nothing_read(self) -> bool:
        """这一帧伙伴名和选项卡都没读到(没有东西可写)。"""
        return self.dialog.partner_name is None and not self.dialog.card_options


def adventure_dialog_extras_of(obs: AdventureDialogObservation) -> dict:
    """把这一帧的读数拼成给 agent 看的结果。

    ``substate`` 按箭头和选项卡定:箭头在 = dialog;箭头不在、读到选项卡 = card;其余 = other。
    选项卡的选项只在选项步画面(货币战争-茶歇对话-选项)给:茶歇对话画面只认得出有箭头的对话页,
    对话页不读选项卡,这个键在那边怎么读都读不到(条文例外③:范围外的键不出现)。
    """
    reading = obs.reading
    if reading.arrow_on_screen:
        substate = 'dialog'
    elif reading.card_options:
        substate = 'card'
    else:
        substate = 'other'
    out: dict = {
        'substate': substate,
        'partner_name': reading.partner_name,
        'advance_point': reading.advance_point,
    }
    if substate == 'card':
        from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

        out['card_options'] = [
            indexed_point_item(
                slot_no,
                (box[0] + box[2]) // 2,
                (box[1] + box[3]) // 2,
                text=text,
            )
            for slot_no, (text, box) in enumerate(reading.card_options, 1)]
    return out


def observe_adventure_dialog_screen(
        ctx: SrContext,
        screen: MatLike,
        *,
        session: StrategySession | None,
) -> AdventureDialogObservation:
    """从一张茶歇对话截图读出所在子态和它的内容,并写进状态容器。画面 op 的实机读链与 analyze_screen 的
    画面观察器调的都是这一个函数,识别的底层只有它。调用方必须给已确认在茶歇对话流程里的那一帧
    (对话页 / 选项卡页 / 过渡帧):本函数不判画面、不等画面、不截图、不点击。
    箭头在场 = 对话页(读伙伴名、取箭头中心),不在场 = 读选项卡;有对局上下文才上报,哪一项没读到
    report 自己跳过(过渡帧两样都没有,这一帧什么都不写,读数照样交回)。历史图(不是刚从游戏窗口截的)
    按「没有对局上下文」处理:读数照出,一步都不写——旧图的读数不属于正在跑的那一局。
    写门 = 有 session 就写,容器取口 gs_of_ctx(优先 ctx.cw_match.gs,缺省按 session 惰性建旁表容器)。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;``None`` = 没有对局上下文。给的是历史图时本函数自己当空处理。

    Returns:
        观察载体:读数、上报用的载荷。两样都没读到看 ``nothing_read``。
    """
    if session is not None and not frame_is_live():
        session = None
    reading = read_adventure_dialog_frame(ctx, screen)
    dialog = CwScreenAdventureDialogObs(
        on_screen=True, partner_name=reading.partner_name,
        card_options=list(reading.card_options), screen=screen)
    if session is not None:
        # ===== 上报:写语句只在这里 =====
        report_screen_adventure_dialog_obs(gs_of_ctx(ctx, session), dialog)
    return AdventureDialogObservation(reading=reading, dialog=dialog)


class AdventureDialogObserver(CwScreenObserverBase[AdventureDialogObservation]):
    """茶歇对话(``货币战争-茶歇对话``)的观察器:调同一个底层函数。"""

    screen_name: str = ADVENTURE_DIALOG_SCREEN
    extras_doc: dict[str, str] = ADVENTURE_DIALOG_EXTRAS_DOC

    def read_and_report(
            self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> AdventureDialogObservation:
        """调 :func:`observe_adventure_dialog_screen` 一次,返回观察载体。"""
        return observe_adventure_dialog_screen(ctx, image, session=session)

    def unwritten_reason(self, obs: AdventureDialogObservation) -> str | None:
        """两样都没读到的那一帧没写;读数照样给 agent。"""
        return NOTHING_READ_REASON if obs.nothing_read else None

    def extras_of(self, obs: AdventureDialogObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return adventure_dialog_extras_of(obs)


class AdventureDialogOptionsObserver(AdventureDialogObserver):
    """茶歇对话选项步(``货币战争-茶歇对话-选项``)的观察器:同一对话屏的选项卡
    子态独立画面档,读链/回执/extras 全继承对话页观察器,只换挂靠的画面名与字段说明
    (选项卡的选项在这里是识别范围本身,比对话页多给 ``card_options``)。"""

    screen_name: str = ADVENTURE_DIALOG_OPTIONS_SCREEN
    extras_doc: dict[str, str] = ADVENTURE_DIALOG_OPTIONS_EXTRAS_DOC
