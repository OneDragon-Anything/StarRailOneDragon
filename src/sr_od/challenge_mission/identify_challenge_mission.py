"""从挑战副本面板的标题文字认出真实副本:普通副本面板按标题行「关卡名・分类名」,
位面饰品提取面板按右栏第一行「世界名 | 难度」。只做匹配,不点击、不写状态。
"""

from dataclasses import dataclass

from one_dragon.utils import str_utils
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import GuideMission

SURVIVAL_TAB_CN: str = '生存索引'
"""指南数据里普通副本所在的页签名"""

SUPPORTED_CATEGORY_CN: tuple[str, ...] = ('拟造花萼（金）', '拟造花萼（赤）', '凝滞虚影', '侵蚀隧洞')
"""刷本操作单元 UseTrailblazePower 自己会刷的副本分类(指南数据里的分类名);位面饰品提取交给别的执行链"""

ORNAMENT_CATEGORY_CN: str = '饰品提取'
"""位面饰品提取在指南数据里的分类名,每个世界是一条关卡"""

TITLE_SEPARATORS: tuple[str, ...] = ('・', '·', '•')
"""面板标题行里关卡名和分类名之间的间隔号;实机读到前两种"""

TITLE_MATCH_CUTOFF: float = 0.5
"""标题模糊匹配的相似度;项目文字识别的缺省值"""

ORNAMENT_DIFF_KEYWORD: str = '难度'
"""位面饰品提取面板标题行的分隔词,按它把世界名和难度切开"""


@dataclass
class ResolvedMission:
    """从面板标题认出的副本"""

    mission: GuideMission  # 认出的普通副本,取自指南数据
    unit_power: int  # 这个副本挑战一次的开拓力,取自指南数据


def _supported_normal_missions(ctx: SrContext) -> list[GuideMission] | None:
    """候选关卡:生存索引页签下、支持分类里的普通关卡(不含入口型条目)。

    同一个关卡名出现在两个分类下时返回 None(认不出,数据一致性测试锁住不发生)。
    """
    by_name: dict[str, GuideMission] = {}
    for mission in ctx.guide_data.mission_list:
        if mission.cate.tab.cn != SURVIVAL_TAB_CN:
            continue
        if mission.cate.cn not in SUPPORTED_CATEGORY_CN:
            continue
        if mission.target_entry:
            continue
        if mission.mission_name in by_name and by_name[mission.mission_name].cate.cn != mission.cate.cn:
            return None
        by_name.setdefault(mission.mission_name, mission)
    return list(by_name.values())


def resolve_mission_by_panel_title(ctx: SrContext, title: str) -> ResolvedMission | None:
    """拿普通副本面板标题行的文字认出关卡。

    title 是从面板右侧标题行读出来的文字。先做子串判断(候选关卡名是 title 的子串),
    没有命中再做模糊匹配兜底:先拿第一个间隔号之前的文字,再拿整行,阈值都是 0.5。
    认不出返回 None(周本、位面饰品提取不在候选里,认不出来是预期内的)。
    """
    candidates = _supported_normal_missions(ctx)
    if candidates is None:
        return None

    sub_matches = [m for m in candidates if m.mission_name in title]
    if len(sub_matches) > 1:
        # 数据一致性测试锁住候选关卡名互不为子串,多个命中说明数据坏了,不猜
        return None
    if len(sub_matches) == 1:
        return ResolvedMission(mission=sub_matches[0], unit_power=sub_matches[0].power)

    name_list = [m.mission_name for m in candidates]
    head = title
    for sep in TITLE_SEPARATORS:
        if sep in title:
            head = title.split(sep)[0]
            break
    head = head.strip()
    if head:
        idx = _fuzzy_find(head, name_list)
        if idx is not None:
            return ResolvedMission(mission=candidates[idx], unit_power=candidates[idx].power)

    idx = _fuzzy_find(title.strip(), name_list)
    if idx is not None:
        return ResolvedMission(mission=candidates[idx], unit_power=candidates[idx].power)
    return None


def _fuzzy_find(word: str, name_list: list[str]) -> int | None:
    return str_utils.find_best_match_by_difflib(word, target_word_list=name_list, cutoff=TITLE_MATCH_CUTOFF)


def parse_ornament_title(text: str) -> tuple[str, str] | None:
    """切位面饰品提取面板右栏第一行的文字,返回 (世界名, 难度)。

    text 是右栏第一行读出的文字按从左到右拼成的一行(识别有时把两段读成一条,先拼再切)。
    按「难度」两个字切:前段去掉间隔号和空白是世界名,后段去掉空白是难度;
    切不出「难度」、或者前段是空的,返回 None;「难度」后面没有字时难度记空串。
    """
    parts = text.split(ORNAMENT_DIFF_KEYWORD, maxsplit=1)
    if len(parts) < 2:
        return None
    world = parts[0]
    for ch in TITLE_SEPARATORS:
        world = world.replace(ch, '')
    world = ''.join(world.split())
    if not world:
        return None
    diff = ''.join(parts[1].split())
    return world, diff


def resolve_ornament_by_world(ctx: SrContext, world: str) -> ResolvedMission | None:
    """拿世界名在指南数据「饰品提取」分类的普通关卡里认出关卡,阈值 0.5。

    认不出(OCR 读错太多、或数据里还没有这个世界)返回 None。
    """
    missions = [
        m for m in ctx.guide_data.mission_list
        if m.cate.cn == ORNAMENT_CATEGORY_CN and not m.target_entry
    ]
    name_list = [m.mission_name for m in missions]
    idx = _fuzzy_find(world, name_list)
    if idx is None:
        return None
    mission = missions[idx]
    return ResolvedMission(mission=mission, unit_power=mission.power)
