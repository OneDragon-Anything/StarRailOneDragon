"""历战余响页签读取:读「指南-生存索引」左列「历战余响」选中后右栏页顶的状态。

页面顶部的横幅「本周可领取奖励次数:」只在右栏滚动位置最上面时看得到,是「右栏在页顶」的凭据;
左下角的「添加 / 更换培养目标」按钮说明游戏里有没有设培养目标,设了时页签第一行就是培养目标的周本。
读取只看三样:右栏在不在页顶、有没有设培养目标、第一行的首领名字;不读横幅上的次数数字,
不读第一行以外的行,不认首行名字右边的小圆图标。

读取函数只做识别和解析,不点击、不写状态。输入图像是框架截图的 RGB 画面,输出不包含图像。
"""

from dataclasses import dataclass
from enum import Enum, auto

from cv2.typing import MatLike

from one_dragon.base.screen.screen_utils import FindAreaResultEnum, find_area_in_screen
from one_dragon.utils import str_utils
from sr_od.application.echo_of_war.echo_of_war_config import get_war_mission_list
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import GuideMission

BOSS_NAME_MATCH_CUTOFF: float = 0.6
"""首行名字和指南数据周本名字的相似度下限:名字都是五个字,错一个字 0.8、错两个字 0.6;不同名字之间最像 0.4"""


class EchoOfWarTargetState(Enum):
    NO_TARGET = auto()  # 游戏里没有设培养目标
    NEEDED = auto()  # 设了培养目标:页签第一行就是它的周本
    UNREADABLE = auto()  # 页面没读出来:不在页顶、左下角的培养目标按钮没认出


@dataclass
class EchoOfWarTargetReading:
    """一次读取的结果"""
    state: EchoOfWarTargetState  # 读取结果的三种状态
    boss_name: str  # 首行名字区识别出的文字;没读是空串
    mission: GuideMission | None  # 对上的指南关卡;只有 NEEDED 且名字对得上时有,对不上是 None
    detail: str  # 一句说明,给日志和运行结果用


def match_war_boss_name(text: str, war_missions: list[GuideMission]) -> GuideMission | None:
    """拿识别出的文字和周本关卡的名字比,返回最像的那个;都不够 BOSS_NAME_MATCH_CUTOFF 返回空"""
    if not text:
        return None
    idx = str_utils.find_best_match_by_difflib(
        text, [mission.display_name for mission in war_missions], cutoff=BOSS_NAME_MATCH_CUTOFF)
    return war_missions[idx] if idx is not None else None


def read_echo_of_war_target(ctx: SrContext, screen: MatLike) -> EchoOfWarTargetReading:
    """读一张历战余响分类页的截图,页面在页顶时调用才能读全。

    输入 screen 是 RGB 画面;输出不含图像。
    """
    banner_area = ctx.screen_loader.get_area('指南-生存索引', '文本-本周可领取奖励次数')
    if find_area_in_screen(ctx, screen, banner_area, screen_name='指南-生存索引') != FindAreaResultEnum.TRUE:
        return EchoOfWarTargetReading(
            state=EchoOfWarTargetState.UNREADABLE,
            boss_name='',
            mission=None,
            detail='右栏不在页顶',
        )

    add_area = ctx.screen_loader.get_area('指南-生存索引', '按钮-添加培养目标')
    if find_area_in_screen(ctx, screen, add_area, screen_name='指南-生存索引') == FindAreaResultEnum.TRUE:
        return EchoOfWarTargetReading(
            state=EchoOfWarTargetState.NO_TARGET,
            boss_name='',
            mission=None,
            detail='左下角是「添加培养目标」,游戏里没有设培养目标',
        )

    change_area = ctx.screen_loader.get_area('指南-生存索引', '按钮-更换培养目标')
    if find_area_in_screen(ctx, screen, change_area, screen_name='指南-生存索引') != FindAreaResultEnum.TRUE:
        return EchoOfWarTargetReading(
            state=EchoOfWarTargetState.UNREADABLE,
            boss_name='',
            mission=None,
            detail='左下角的培养目标按钮没认出',
        )

    name_area = ctx.screen_loader.get_area('指南-生存索引', '首领首行-名字区')
    name_items = ctx.ocr_service.get_ocr_result_list(screen, rect=name_area.rect, crop_first=True)
    boss_name: str = ''.join(item.data or '' for item in name_items).strip()

    mission = match_war_boss_name(boss_name, get_war_mission_list(ctx.guide_data))
    if mission is not None:
        detail = f'首行是「{boss_name}」,对上指南数据里的「{mission.display_name}」'
    elif boss_name:
        detail = f'首行是「{boss_name}」,指南数据里没有这个首领'
    else:
        detail = '首行名字没读出来'
    return EchoOfWarTargetReading(
        state=EchoOfWarTargetState.NEEDED,
        boss_name=boss_name,
        mission=mission,
        detail=detail,
    )
