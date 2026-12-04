"""任意画面 → 逐光捡金分类入口/对应玩法画面的导航 operation。
在入口链上(大世界/指南/分类页/选关/编队屏)就从所在位置接续,不在链上先回大世界再走菜单链;
分类页按 mode 显式点左侧目标分类(默认选中项不固定,勿依赖默认态)。
英文名依据国际服官方译名:逐光捡金=Treasures Lightward,忘却之庭=Forgotten Hall,
虚构叙事=Pure Fiction,末日幻影=Apocalyptic Shadow,异相仲裁=Anomaly Arbitration。
"""

from enum import Enum

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

_SELECT_SCREEN: str = '逐光捡金'
_CATEGORY_SCREEN: str = '指南-逐光捡金'
_GUIDE_SCREEN: str = '星际和平指南'
_TEAM_SCREEN: str = '忘却之庭-编队'
_MENU_SCREEN: str = '菜单'


class TLMode(Enum):
    """逐光捡金的目标玩法类型(分类页左侧四类,「最近更新」仅为快捷入口不在此列)。"""

    FORGOTTEN_HALL = 'forgotten_hall'
    PURE_FICTION = 'pure_fiction'
    APOCALYPTIC_SHADOW = 'apocalyptic_shadow'
    ANOMALY_ARBITRATION = 'anomaly_arbitration'


# 分类页:mode → 左侧分类条目 area
_CATEGORY_AREA: dict[TLMode, str] = {
    TLMode.FORGOTTEN_HALL: '分类-忘却之庭',
    TLMode.PURE_FICTION: '分类-虚构叙事',
    TLMode.APOCALYPTIC_SHADOW: '分类-末日幻影',
    TLMode.ANOMALY_ARBITRATION: '分类-异相仲裁',
}

# 分类页:mode → 选中后右面板的入口按钮 area(到达动作的点击目标)
_ENTER_AREA: dict[TLMode, str] = {
    TLMode.FORGOTTEN_HALL: '按钮-传送-卡片式',
    TLMode.PURE_FICTION: '按钮-传送-卡片式',
    TLMode.APOCALYPTIC_SHADOW: '按钮-传送-卡片式',
    TLMode.ANOMALY_ARBITRATION: '按钮-前往挑战-异相仲裁',
}

# 分类页:mode → category_select 的选中验证(右面板入口按钮出现=选中生效)
_ENTER_STATUS: dict[TLMode, str] = {
    TLMode.FORGOTTEN_HALL: 'ENTER_FORGOTTEN_HALL',
    TLMode.PURE_FICTION: 'ENTER_PURE_FICTION',
    TLMode.APOCALYPTIC_SHADOW: 'ENTER_APOCALYPTIC_SHADOW',
    TLMode.ANOMALY_ARBITRATION: 'ENTER_ANOMALY_ARBITRATION',
}


class GotoTreasuresLightward(SrOperation):
    """导航到逐光捡金指定玩法的入口画面。
    起点:任意可控画面;终点按玩法见下。

    - FORGOTTEN_HALL:终点=忘却之庭选关界面·混沌回忆视图·无弹窗(紊流更新弹窗自动关闭)。
    - PURE_FICTION:终点=虚构叙事选关画面(PF_TITLE;新期「开启故事」自动点击,分支待实测)。
    - APOCALYPTIC_SHADOW:终点=末日幻影选关画面(新期先落开场介绍页,自动点前往挑战)。
    - ANOMALY_ARBITRATION:目标画面未建档(登记成待办),点击入口按钮后显式失败。
    """

    def __init__(self, ctx: SrContext, mode: TLMode | str):
        """
        :param ctx: 上下文
        :param mode: 目标玩法类型(枚举或枚举值字符串,如 'forgotten_hall')
        """
        self.mode: TLMode = mode if isinstance(mode, TLMode) else TLMode(mode)
        SrOperation.__init__(self, ctx, op_name=gt('前往逐光捡金') + '-' + self.mode.value)

    @operation_node(name='识别当前画面', is_start_node=True, node_max_retry_times=5)
    def classify(self) -> OperationRoundResult:
        """按入口链画面优先级识别当前位置,分流到对应接续节点。
        判序:紊流弹窗 → 编队屏 → 选关 → 分类页 → 指南 → 大世界。
        非 FH 模式在选关不是终点:选关无到分类页的直达出口,需经右上关闭X 退出回大世界重入。
        """
        screen = self.last_screenshot

        if self.round_by_find_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success:
            status = 'AT_TREASURES' if self.mode == TLMode.FORGOTTEN_HALL else 'AT_TREASURES_OTHER'
            return self.round_success(status=status)
        if self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success:
            status = 'AT_TEAM' if self.mode == TLMode.FORGOTTEN_HALL else 'AT_TEAM_OTHER'
            return self.round_success(status=status)
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_TITLE').is_success:
            status = 'AT_TREASURES' if self.mode == TLMode.FORGOTTEN_HALL else 'AT_TREASURES_OTHER'
            return self.round_success(status=status)
        if self.round_by_find_area(screen, _CATEGORY_SCREEN, '标识-标题-逐光捡金').is_success:
            return self.round_success(status='AT_CATEGORY')
        if self.round_by_find_area(screen, _GUIDE_SCREEN, 'TAB-逐光捡金').is_success:
            return self.round_success(status='AT_GUIDE')
        if self.round_by_find_area(screen, '菜单', '开拓等级').is_success:
            return self.round_success(status='AT_MENU')
        if self.round_by_find_area(screen, '大世界', '角色图标').is_success:
            return self.round_success(status='AT_WORLD')
        return self.round_success(status='OFF_PATH')

    @node_from(from_name='识别当前画面', status='OFF_PATH')
    @operation_node(name='回大世界', node_max_retry_times=3)
    def back_to_world(self) -> OperationRoundResult:
        """不在入口链上:交给兜底 op 回大世界(其内含公告/各玩法退出分支)。
        BackToNormalWorldPlus 必须延迟导入:模块级导入会级联拉起货币战争全图依赖。"""
        from sr_od.operations.back_to_normal_world_plus import BackToNormalWorldPlus

        op = BackToNormalWorldPlus(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_success(status='AT_WORLD', wait=1)
        return self.round_retry(wait=2)

    @node_from(from_name='识别当前画面', status='AT_TEAM')
    @operation_node(name='编队返回选关', node_max_retry_times=6)
    def team_back(self) -> OperationRoundResult:
        """编队屏 → 返回箭头 → 选关(此跳无紊流弹窗,FH_TITLE 单锚验证转移——
        三视图共用,回忆视图帧也命中,不要求混沌回忆行)。"""
        screen = self.last_screenshot
        return self.round_by_find_and_click_area(
            screen, _TEAM_SCREEN, '按钮-返回箭头',
            until_find_all=[(_SELECT_SCREEN, 'FH_TITLE')],
            pre_delay=0.5, success_wait=1.5, retry_wait=1.5,
        )

    @node_from(from_name='识别当前画面', status='AT_TREASURES_OTHER')
    @node_from(from_name='识别当前画面', status='AT_TEAM_OTHER')
    @operation_node(name='非忘却之庭回大世界', node_max_retry_times=6)
    def leave_for_world(self) -> OperationRoundResult:
        """非 FH 模式:从选关/编队屏经右上关闭X 退出到大世界(关闭X 是选关唯一出口;
        编队屏先点返回箭头到选关再处理选关出口)。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _TEAM_SCREEN, '按钮-返回箭头').is_success:
            self.round_by_find_and_click_area(
                screen, _TEAM_SCREEN, '按钮-返回箭头', success_wait=1.5)
            return self.round_retry('编队先回选关', wait=1.5)
        result = self.round_by_find_and_click_area(
            screen, _SELECT_SCREEN, '按钮-关闭X',
            until_find_all=[('大世界', '角色图标')],
            pre_delay=0.5, success_wait=2, retry_wait=2,
        )
        if result.is_success:
            return self.round_success(status='AT_WORLD')
        return result

    @node_from(from_name='识别当前画面', status='AT_WORLD')
    @node_from(from_name='回大世界')
    @node_from(from_name='非忘却之庭回大世界')
    @operation_node(name='大世界打开菜单', node_max_retry_times=6)
    def open_phone_menu(self) -> OperationRoundResult:
        """大世界(含列车车厢)经左上手机图标打开电话菜单;不走右上指南快捷按钮
        (退出选关落点可能是列车车厢,车厢无此按钮,手机菜单链任何场景都可用)。
        先判后点:菜单可能已被上轮点开,再点手机图标会点中菜单内同位置的「狸狸通信」。"""
        from one_dragon.base.geometry.point import Point

        screen = self.last_screenshot
        if self.round_by_find_area(screen, _MENU_SCREEN, '开拓等级').is_success:
            # 菜单打开动画约 1 秒级:过短的下节点截图会落在动画帧,OCR 点击落空
            return self.round_success(wait=1.5)

        si = self.ctx.screen_loader.get_screen('大世界-普通')
        rect = None
        if si is not None:
            area = next((a for a in si.area_list if a.area_name == '左上图标-菜单'), None)
            rect = area.pc_rect if area is not None else None
        if rect is None:
            return self.round_fail('大世界-普通 缺少 左上图标-菜单 area')
        center = Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2)
        self.ctx.controller.click(center, press_time=0.15, pc_alt=True)
        return self.round_wait('等待菜单打开', wait=1.5)

    @node_from(from_name='大世界打开菜单')
    @node_from(from_name='识别当前画面', status='AT_MENU')
    @operation_node(name='菜单进指南', node_max_retry_times=6)
    def menu_to_guide(self) -> OperationRoundResult:
        """菜单屏点指南图标 → 星际和平指南。
        用全屏 OCR 找「指南」而非固定坐标:菜单条目动态重排,固定 rect 会被挤位点中相邻图标。
        点击后须验证转移(菜单屏锚「开拓等级」消失才算成功):菜单动画期内点击会落空。"""
        screen = self.last_screenshot
        result = self.round_by_ocr_and_click(
            screen, '指南', lcs_percent=0.9,
            success_wait=1.5, retry_wait=1.5,
        )
        if not result.is_success:
            return result
        confirm_screen = self.screenshot()
        if self.round_by_find_area(confirm_screen, _MENU_SCREEN, '开拓等级').is_success:
            return self.round_retry('指南点击落空(菜单屏未关闭)', wait=1.5)
        return self.round_success(wait=1.5)

    @node_from(from_name='菜单进指南')
    @node_from(from_name='识别当前画面', status='AT_GUIDE')
    @operation_node(name='指南切逐光捡金tab', node_max_retry_times=6)
    def guide_to_category(self) -> OperationRoundResult:
        """指南切到逐光捡金 tab。
        先短路判已在目标 tab:指南记住上次激活 tab,重入时常已激活——激活态图标
        变宽移位,收紧的模板 rect 命不中,而分类页标题此时直接可见。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _CATEGORY_SCREEN, '标识-标题-逐光捡金').is_success:
            return self.round_success(status='AT_CATEGORY', wait=0.5)
        return self.round_by_find_and_click_area(
            screen, _GUIDE_SCREEN, 'TAB-逐光捡金',
            until_find_all=[(_CATEGORY_SCREEN, '标识-标题-逐光捡金')],
            pre_delay=0.5, success_wait=1.5, retry_wait=1.5,
        )

    @node_from(from_name='指南切逐光捡金tab')
    @node_from(from_name='识别当前画面', status='AT_CATEGORY')
    @operation_node(name='分类页选目标', node_max_retry_times=6)
    def category_select(self) -> OperationRoundResult:
        """显式点目标分类(不依赖默认选中态),以右面板入口按钮出现=选中生效。"""
        screen = self.last_screenshot
        result = self.round_by_find_and_click_area(
            screen, _CATEGORY_SCREEN, _CATEGORY_AREA[self.mode],
            until_find_all=[(_CATEGORY_SCREEN, _ENTER_AREA[self.mode])],
            pre_delay=0.3, success_wait=1, retry_wait=1,
        )
        if result.is_success:
            return self.round_success(status=_ENTER_STATUS[self.mode])
        return result

    @node_from(from_name='分类页选目标', status='ENTER_FORGOTTEN_HALL')
    @operation_node(name='忘却之庭进选关', node_max_retry_times=8)
    def fh_enter(self) -> OperationRoundResult:
        """点总览混沌回忆卡的传送。传送后可能弹紊流更新弹窗(压暗底屏,选关锚不可测),
        故本节点不设 until——到达验证与弹窗处理由 选关收尾 节点负责。"""
        screen = self.last_screenshot
        result = self.round_by_find_and_click_area(
            screen, _CATEGORY_SCREEN, '按钮-传送-卡片式',
            pre_delay=0.5, retry_wait=2,
        )
        if result.is_success:
            return self.round_success(wait=2.5)
        return result

    @node_from(from_name='忘却之庭进选关')
    @node_from(from_name='编队返回选关')
    @node_from(from_name='识别当前画面', status='AT_TREASURES')
    @operation_node(name='选关收尾', node_max_retry_times=12)
    def select_settle(self) -> OperationRoundResult:
        """选关到达验证:紊流弹窗→点空白;回忆视图→切回混沌回忆;双锚干净→成功。"""
        screen = self.last_screenshot

        if self.round_by_find_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success:
            self.round_by_click_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY')
            return self.round_retry('选关-紊流弹窗', wait=1.5)

        if (self.round_by_find_area(screen, _SELECT_SCREEN, '章节名-天艟求仙迷航录').is_success
                or self.round_by_find_area(screen, _SELECT_SCREEN, '章节名-永屹之城遗秘').is_success):
            self.round_by_click_area(screen, _SELECT_SCREEN, '切换器-混沌回忆')
            return self.round_retry('选关-回忆视图切回', wait=1.5)

        if (self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_TITLE').is_success
                and self.round_by_find_area(screen, _SELECT_SCREEN, '标题-混沌回忆行').is_success):
            return self.round_success()

        return self.round_retry('选关-等待画面', wait=1.5)

    @node_from(from_name='分类页选目标', status='ENTER_PURE_FICTION')
    @operation_node(name='虚构叙事进入', node_max_retry_times=8)
    def pf_enter(self) -> OperationRoundResult:
        """卡片式传送与忘却之庭总览卡同位共用。新期可能先弹「开启故事」,由收尾节点处理(待实测)。"""
        screen = self.last_screenshot
        result = self.round_by_find_and_click_area(
            screen, _CATEGORY_SCREEN, '按钮-传送-卡片式',
            pre_delay=0.5, retry_wait=2,
        )
        if result.is_success:
            return self.round_success(wait=2.5)
        return result

    @node_from(from_name='虚构叙事进入')
    @operation_node(name='虚构叙事收尾', node_max_retry_times=12)
    def pf_settle(self) -> OperationRoundResult:
        """到达验证:新期先落「虚构叙事-开场」介绍页(点开启故事)→ 选关(PF_TITLE)。
        开场页判定必须双锚(标题+已更新标签):开场页与选关的标题文本同文同位,
        单标题锚在选关帧也命中 → 会把选关误判成开场页无限点空按钮。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, '虚构叙事-开场', '标题-虚构叙事行').is_success
                and self.round_by_find_area(screen, '虚构叙事-开场', '标签-已更新').is_success):
            self.round_by_find_and_click_area(screen, '虚构叙事-开场', '按钮-开启故事')
            return self.round_retry('虚构叙事-开场页点开启故事', wait=2.5)
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_NEW_START').is_success:
            self.round_by_find_and_click_area(screen, _SELECT_SCREEN, 'PF_NEW_START')
            return self.round_retry('虚构叙事-开启故事', wait=2)
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_TITLE').is_success:
            return self.round_success()
        return self.round_retry('虚构叙事-等待画面', wait=1.5)

    @node_from(from_name='分类页选目标', status='ENTER_APOCALYPTIC_SHADOW')
    @operation_node(name='末日幻影进入', node_max_retry_times=8)
    def as_enter(self) -> OperationRoundResult:
        """卡片式传送,落点为「末日幻影-开场」介绍页,由收尾节点处理。"""
        screen = self.last_screenshot
        result = self.round_by_find_and_click_area(
            screen, _CATEGORY_SCREEN, '按钮-传送-卡片式',
            pre_delay=0.5, retry_wait=2,
        )
        if result.is_success:
            return self.round_success(wait=2.5)
        return result

    @node_from(from_name='末日幻影进入')
    @operation_node(name='末日幻影收尾', node_max_retry_times=12)
    def as_settle(self) -> OperationRoundResult:
        """到达验证:开场介绍页(点前往挑战)→ 选关(标题+难度条双锚)。
        开场页判定双锚(已更新+前往挑战):开场页整屏无「末日幻影」标题文本(纯美术字,
        OCR 不可读),标题锚失效;已更新只在开场页出现,双锚可区分开场页与选关。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, '末日幻影-开场', '标签-已更新').is_success
                and self.round_by_find_area(screen, '末日幻影-开场', '按钮-前往挑战').is_success):
            self.round_by_find_and_click_area(screen, '末日幻影-开场', '按钮-前往挑战')
            return self.round_retry('末日幻影-开场页点前往挑战', wait=2.5)
        if (self.round_by_find_area(screen, '末日幻影-选关', '标题-末日幻影行').is_success
                and self.round_by_find_area(screen, '末日幻影-选关', '难度-01').is_success):
            return self.round_success()
        return self.round_retry('末日幻影-等待画面', wait=1.5)

    @node_from(from_name='分类页选目标', status='ENTER_ANOMALY_ARBITRATION')
    @operation_node(name='异相仲裁进入', node_max_retry_times=4)
    def aa_enter(self) -> OperationRoundResult:
        """异相仲裁目标画面未建档(登记成待办):点击前往挑战后显式失败,到达验证待建档后补。"""
        screen = self.last_screenshot
        result = self.round_by_find_and_click_area(
            screen, _CATEGORY_SCREEN, '按钮-前往挑战-异相仲裁',
            pre_delay=0.5, retry_wait=2,
        )
        if result.is_success:
            return self.round_fail('异相仲裁目标画面未建档,到达验证待建档后补')
        return result
