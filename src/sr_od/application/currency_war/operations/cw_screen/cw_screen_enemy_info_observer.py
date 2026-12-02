"""遭遇敌人信息与敌人信息浮层画面的观察函数与画面观察器:从一张截图读出敌方情报,交给 agent。

模块级函数 :func:`observe_enemy_info_screen` 是识别的底层函数——MCP 的两个画面观察器
(``EncounterEnemyInfoObserver`` 对应 ``货币战争-遭遇敌人信息``, ``EnemyInfoObserver``
对应 ``货币战争-敌人信息浮层``)调的都是它:认一遍(:func:`read_enemy_info_frame`)。
这两个画面不写对局状态:状态容器里没有敌人信息浮层的写入项,回执照实说「没写」并带原因。
bot 的关闭 op ``CwScreenEnemyInfo`` 只点右上关闭钮,不读画面内容。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.obs.cw_enemy_info_obs import (
    ENCOUNTER_ENEMY_INFO_SCREEN,
    ENEMY_INFO_SCREEN,
    read_enemy_info_frame,
    tabs_to_json,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.obs.cw_enemy_info_obs import (
        EnemyInfoFrameReading,
    )
    from sr_od.context.sr_context import SrContext

#: 回执原因,一句,由本模块的两个观察器产生。
NOT_IN_STATE_REASON: str = '敌人信息浮层的读数不写进对局状态，看读数就行'

#: 通用敌方信息字段说明(遭遇 / 非遭遇两屏共有)。
_COMMON_EXTRAS_DOC: dict[str, str] = {
    'enemy_difficulty': '底部基础敌人难度 int(如 38、108);无底部栏(如逐光捡金)或读不到是 null。',
    'enemy_difficulty_bonus': '遭遇额外难度加成 int(如「38+19」里的 19);无加成或读不到是 null。',
    'affixes': '底部词缀横条词缀名 list(画面从左到右,逐条纠名到词缀名单,纠不回保留原文);'
               '无底部栏或读不到是 []。',
    'selected_enemy': '右侧当前选中敌人名 str(已去掉「/ 等级 N」后缀);读不到是 null。',
}

#: 遭遇敌人信息画面的字段说明(键集 = ``encounter_enemy_info_extras_of`` 返回的键集)。
ENCOUNTER_ENEMY_INFO_EXTRAS_DOC: dict[str, str] = {
    'tabs': '顶部遭遇页签 list(画面从左到右),每项 {slot 从 1 数, label 页签文字如「遭遇其二」, '
            'active 当前是否高亮选中, cx, cy 页签中心(点击可切换)}。',
    **_COMMON_EXTRAS_DOC,
}

#: 非遭遇敌人信息浮层的字段说明(键集 = ``enemy_info_extras_of`` 返回的键集)。
ENEMY_INFO_EXTRAS_DOC: dict[str, str] = dict(_COMMON_EXTRAS_DOC)


@dataclass
class EnemyInfoObservation:
    """敌人信息浮层一帧的观察载体:读数。"""

    #: 这一帧的全部读数。
    reading: EnemyInfoFrameReading


def encounter_enemy_info_extras_of(obs: EnemyInfoObservation) -> dict:
    """把遭遇敌人信息这一帧的读数拼成给 agent 看的结果(tabs 补 1 基 slot,x/y→cx/cy)。"""
    from sr_od.application.currency_war.obs.cw_slot_schema import indexed_point_item

    r = obs.reading
    tabs = [
        indexed_point_item(slot_no, t['x'], t['y'], label=t['label'], active=t['active'])
        for slot_no, t in enumerate(tabs_to_json(r.tabs), 1)
    ]
    return {
        'tabs': tabs,
        'enemy_difficulty': r.enemy_difficulty,
        'enemy_difficulty_bonus': r.enemy_difficulty_bonus,
        'affixes': list(r.affixes),
        'selected_enemy': r.selected_enemy,
    }


def enemy_info_extras_of(obs: EnemyInfoObservation) -> dict:
    """把非遭遇敌人信息浮层这一帧的读数拼成给 agent 看的结果。"""
    r = obs.reading
    return {
        'enemy_difficulty': r.enemy_difficulty,
        'enemy_difficulty_bonus': r.enemy_difficulty_bonus,
        'affixes': list(r.affixes),
        'selected_enemy': r.selected_enemy,
    }


def observe_enemy_info_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    session: StrategySession | None,
    screen_name: str = ENCOUNTER_ENEMY_INFO_SCREEN,
) -> EnemyInfoObservation:
    """从一张遭遇敌人信息或敌人信息浮层截图读出全部读数。不写对局状态。

    调用方必须给已经稳定的那一帧:本函数不停光标、不点击、不截图。
    读区没建档时对应字段留空或 ``None``,记一条告警。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        session: 对局 session;这里不用它,留着是为了和其他画面的底层函数同一个样子。
        screen_name: 画面名(``货币战争-遭遇敌人信息`` 或 ``货币战争-敌人信息浮层``)。

    Returns:
        观察载体:读数。
    """
    reading = read_enemy_info_frame(ctx, screen, screen_name=screen_name)
    if reading.areas_missing:
        log.warning('[cw][enemy-info] 画面 %s 的读区没建档,这一帧读不到它们: %s',
                    screen_name, reading.areas_missing)
    return EnemyInfoObservation(reading=reading)


class EncounterEnemyInfoObserver(CwScreenObserverBase[EnemyInfoObservation]):
    """遭遇敌人信息画面(``货币战争-遭遇敌人信息``)的观察器:调底层函数,不写状态。"""

    screen_name: str = ENCOUNTER_ENEMY_INFO_SCREEN
    extras_doc: dict[str, str] = ENCOUNTER_ENEMY_INFO_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> EnemyInfoObservation:
        """调 :func:`observe_enemy_info_screen` 一次,返回观察载体。"""
        return observe_enemy_info_screen(
            ctx, image, session=session, screen_name=ENCOUNTER_ENEMY_INFO_SCREEN,
        )

    def unwritten_reason(self, obs: EnemyInfoObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return NOT_IN_STATE_REASON

    def extras_of(self, obs: EnemyInfoObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return encounter_enemy_info_extras_of(obs)


class EnemyInfoObserver(CwScreenObserverBase[EnemyInfoObservation]):
    """非遭遇敌人信息浮层(``货币战争-敌人信息浮层``)的观察器:调底层函数,不写状态。"""

    screen_name: str = ENEMY_INFO_SCREEN
    extras_doc: dict[str, str] = ENEMY_INFO_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> EnemyInfoObservation:
        """调 :func:`observe_enemy_info_screen` 一次,返回观察载体。"""
        return observe_enemy_info_screen(
            ctx, image, session=session, screen_name=ENEMY_INFO_SCREEN,
        )

    def unwritten_reason(self, obs: EnemyInfoObservation) -> str | None:
        """这个画面的读数不进对局状态,回执恒说「没写」;读数照样给 agent。"""
        return NOT_IN_STATE_REASON

    def extras_of(self, obs: EnemyInfoObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果。"""
        return enemy_info_extras_of(obs)
