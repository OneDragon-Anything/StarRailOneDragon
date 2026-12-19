"""认差分宇宙画面的纯函数:认结算页的两种(通关 / 中途被结算),以及一局
会遇到的全部页面。给一局 DivUniRunGame 和以后的应用共用同一个入口。

判定一律走框架的 screen_utils.is_target_screen(按画面名)与
screen_utils.find_area(按区域名),坐标都在画面档里,这里不写坐标。

图像通道口径:输入截图为框架 RGB 口径。
"""
from enum import Enum

from cv2.typing import MatLike

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    AREA_CLOSE_TEXT,
    NOTICE_SCREENS,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    AREA_SETTLE_REPORT,
    AREA_SETTLE_SUCCESS,
    BLESS_SCREEN,
    CARD_SCREEN,
    CURIO_SCREEN,
    EQUATION_SCREEN,
    NEXT_STATION_SCREEN,
    SETTLE_SCREEN,
    is_in_explore,
)
from sr_od.context.sr_context import SrContext
from sr_od.screen_state import common_screen_state

PAUSE_MENU_SCREEN: str = '差分宇宙-暂停菜单'
BATTLE_FAIL_SCREEN: str = '大世界-战斗失败'
AREA_BATTLE_FAIL_TITLE: str = '标题-战斗失败'
MASK_UPGRADE_SCREEN: str = '差分宇宙-面具升级'
BEACON_DEPLOYED_SCREEN: str = '差分宇宙-信标已部署'
CARD_UPGRADE_SCREEN: str = '差分宇宙-站点卡升级'
GET_CARD_SCREEN: str = '差分宇宙-获得站点卡'
LOSE_CARD_SCREEN: str = '差分宇宙-失去站点卡'
#: 过门途中的页面(六张画面档各有自己的识别标志,按画面名认)
TRANSIT_SCREENS: list[str] = [
    MASK_UPGRADE_SCREEN,
    CARD_SCREEN,
    BEACON_DEPLOYED_SCREEN,
    CARD_UPGRADE_SCREEN,
    GET_CARD_SCREEN,
    LOSE_CARD_SCREEN,
]
BATTLE_SCREEN: str = '差分宇宙-战斗'
AREA_ENEMY_ACTING: str = '标识-敌方行动中'
AREA_FRIENDLY_ACTING: str = '标识-我方行动中'
MASK_SCREEN: str = '差分宇宙-欢愉假面'
WILL_POWER_SCREEN: str = '差分宇宙-愿力满盈'
ENTRY_SCREEN: str = '差分宇宙'
MODE_SELECT_SCREEN: str = '差分宇宙-模式选择'
REGULAR_CALC_SCREEN: str = '差分宇宙-常规演算'


class DivUniSettleState(Enum):

    NONE: str = '不是结算页'
    CLEARED: str = '通关结算页'
    INTERRUPTED: str = '中途被结算的结算页'


class DivUniScreenState(Enum):

    MASK: str = '欢愉假面页'
    WILL_POWER: str = '愿力满盈页'
    EQUATION: str = '选择方程页'
    EXPLORE: str = '对局探索'
    PAUSE_MENU: str = '暂停菜单'
    NEXT_STATION: str = '选择下一站页'
    TRANSIT: str = '过门途中的页面'
    BATTLE_AFTER: str = '战后页面'
    NOTICE: str = '说明弹窗'
    BATTLE_FAILED: str = '战斗失败页'
    SETTLE_CLEARED: str = '通关结算页'
    SETTLE_INTERRUPTED: str = '中途被结算的结算页'
    ENTRY: str = '差分宇宙入口'
    MODE_SELECT: str = '模式选择页'
    REGULAR_CALC: str = '常规演算页'
    WORLD: str = '大世界'
    UNKNOWN: str = '认不出'


def get_div_uni_settle_state(ctx: SrContext, screen: MatLike) -> DivUniSettleState:
    """认当前画面是哪一种结算页。

    先认右上的「分析报告」页签(两种结算页都有它,是结算画面的识别标志),
    认不出回 NONE;认出了再看左上的大字:「探索成功」在是通关结算页
    (CLEARED),不在是中途被结算的结算页(INTERRUPTED),两种大字在
    同一个框位。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: DivUniSettleState 之一
    """
    if screen_utils.find_area(ctx, screen, SETTLE_SCREEN, AREA_SETTLE_REPORT) != FindAreaResultEnum.TRUE:
        return DivUniSettleState.NONE
    if screen_utils.find_area(ctx, screen, SETTLE_SCREEN, AREA_SETTLE_SUCCESS) == FindAreaResultEnum.TRUE:
        return DivUniSettleState.CLEARED
    return DivUniSettleState.INTERRUPTED


def get_div_uni_screen_state(ctx: SrContext, screen: MatLike) -> DivUniScreenState:
    """认当前停在哪一页,覆盖一局会遇到的页面全集,先认先停。

    认的先后是设计约定,顺序不能调:结算页最先(层操作单元都不管它);
    暂停菜单盖在对局探索上,要在对局探索之前认;战斗失败页先于过门途中
    和战后;说明弹窗要在对局探索之前认——弹窗盖着对局探索时,底下的标志
    还认得出;对局探索要在入世界之前认——对局探索的画面上,大世界的标志
    也在,先认对局探索才不会认成大世界。全都不中回 UNKNOWN。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: DivUniScreenState 之一
    """
    settle = get_div_uni_settle_state(ctx, screen)
    if settle != DivUniSettleState.NONE:
        if settle == DivUniSettleState.CLEARED:
            return DivUniScreenState.SETTLE_CLEARED
        return DivUniScreenState.SETTLE_INTERRUPTED

    if screen_utils.is_target_screen(ctx, screen, PAUSE_MENU_SCREEN):
        return DivUniScreenState.PAUSE_MENU

    if screen_utils.find_area(ctx, screen, BATTLE_FAIL_SCREEN, AREA_BATTLE_FAIL_TITLE) == FindAreaResultEnum.TRUE:
        return DivUniScreenState.BATTLE_FAILED

    for transit_screen in TRANSIT_SCREENS:
        if screen_utils.is_target_screen(ctx, screen, transit_screen):
            return DivUniScreenState.TRANSIT

    if (screen_utils.find_area(ctx, screen, BATTLE_SCREEN, AREA_ENEMY_ACTING) == FindAreaResultEnum.TRUE
            or screen_utils.find_area(ctx, screen, BATTLE_SCREEN, AREA_FRIENDLY_ACTING) == FindAreaResultEnum.TRUE):
        return DivUniScreenState.BATTLE_AFTER
    if (screen_utils.is_target_screen(ctx, screen, BLESS_SCREEN)
            or screen_utils.is_target_screen(ctx, screen, CURIO_SCREEN)):
        return DivUniScreenState.BATTLE_AFTER

    if screen_utils.is_target_screen(ctx, screen, MASK_SCREEN):
        return DivUniScreenState.MASK
    if screen_utils.is_target_screen(ctx, screen, WILL_POWER_SCREEN):
        return DivUniScreenState.WILL_POWER
    if screen_utils.is_target_screen(ctx, screen, EQUATION_SCREEN):
        return DivUniScreenState.EQUATION

    for notice_screen in NOTICE_SCREENS:
        if screen_utils.find_area(ctx, screen, notice_screen, AREA_CLOSE_TEXT) == FindAreaResultEnum.TRUE:
            return DivUniScreenState.NOTICE

    if is_in_explore(ctx, screen):
        return DivUniScreenState.EXPLORE

    if screen_utils.is_target_screen(ctx, screen, NEXT_STATION_SCREEN):
        return DivUniScreenState.NEXT_STATION

    if screen_utils.is_target_screen(ctx, screen, ENTRY_SCREEN):
        return DivUniScreenState.ENTRY
    if screen_utils.is_target_screen(ctx, screen, MODE_SELECT_SCREEN):
        return DivUniScreenState.MODE_SELECT
    if screen_utils.is_target_screen(ctx, screen, REGULAR_CALC_SCREEN):
        return DivUniScreenState.REGULAR_CALC

    if common_screen_state.is_normal_in_world(ctx, screen):
        return DivUniScreenState.WORLD

    return DivUniScreenState.UNKNOWN
