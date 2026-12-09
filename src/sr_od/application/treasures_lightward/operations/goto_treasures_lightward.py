"""任意画面 → 逐光捡金分类入口/对应玩法画面的导航 operation。
在入口链上(大世界/指南/分类页/选关/编队屏)就从所在位置接续,不在链上先回大世界再走菜单链;
分类页按 mode 显式点左侧目标分类(默认选中项不固定,勿依赖默认态)。
英文名依据国际服官方译名:逐光捡金=Treasures Lightward,忘却之庭=Forgotten Hall,
虚构叙事=Pure Fiction,末日幻影=Apocalyptic Shadow,异相仲裁=Anomaly Arbitration。
"""

from enum import Enum

from cv2.typing import MatLike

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

# 分类页:mode → 左侧目标分类的选中标记 area(到达证据)。矩形与分类条目同位,靠颜色过滤只认
# 选中态的金色文字:没选中时标题是黑字读不出,别的玩法选中时它也为假
_SELECTED_AREA: dict[TLMode, str] = {
    TLMode.FORGOTTEN_HALL: '分类-忘却之庭-选中',
    TLMode.PURE_FICTION: '分类-虚构叙事-选中',
    TLMode.APOCALYPTIC_SHADOW: '分类-末日幻影-选中',
    TLMode.ANOMALY_ARBITRATION: '分类-异相仲裁-选中',
}

# 分类页:mode → category_select 的选中验证(左侧目标分类的选中标记出现=选中生效)
_ENTER_STATUS: dict[TLMode, str] = {
    TLMode.FORGOTTEN_HALL: 'ENTER_FORGOTTEN_HALL',
    TLMode.PURE_FICTION: 'ENTER_PURE_FICTION',
    TLMode.APOCALYPTIC_SHADOW: 'ENTER_APOCALYPTIC_SHADOW',
    TLMode.ANOMALY_ARBITRATION: 'ENTER_ANOMALY_ARBITRATION',
}

# 目标玩法 → 它自己的选关页画面,框架认出其中任何一个就算到了
_MODE_SELECT_SCREENS: dict[TLMode, tuple[str, ...]] = {
    TLMode.FORGOTTEN_HALL: (_SELECT_SCREEN,),
    TLMode.PURE_FICTION: ('虚构叙事-选关',),
    TLMode.APOCALYPTIC_SHADOW: ('末日幻影-选关',),
    TLMode.ANOMALY_ARBITRATION: ('异相仲裁-选关', '异相仲裁-开场'),
}

# 目标玩法 → 认出自己的选关页时返回的状态
_MODE_ARRIVED_STATUS: dict[TLMode, str] = {
    TLMode.FORGOTTEN_HALL: 'AT_TREASURES',
    TLMode.PURE_FICTION: 'AT_PF_SELECT',
    TLMode.APOCALYPTIC_SHADOW: 'AT_AS_SELECT',
    TLMode.ANOMALY_ARBITRATION: 'AT_AA_ENTRY',
}

# 「逐光捡金内退出一步」的离开表:画面名 → (出口区域名, 到达证据说明)。只收实机证实过的出口;
# 到达证据不交给点击调用去验,只写进到上限时的失败消息,它在起始画面上必须为假
_LEAVE_TABLE: dict[str, tuple[str, str]] = {
    _SELECT_SCREEN: ('按钮-关闭X', '大世界 的 角色图标'),
    _TEAM_SCREEN: ('按钮-返回箭头', '逐光捡金 的 FH_TITLE 命中且 忘却之庭-编队 的 标题-编队行 消失'),
    '末日幻影-选关': ('按钮-关闭X', '大世界 的 角色图标'),
    '异相仲裁-编队': ('按钮-返回箭头', '异相仲裁-选关 的 标题-异相仲裁行 和 按钮-战绩回顾'),
    '异相仲裁-选关': ('按钮-关闭X', '大世界 的 角色图标'),
}

# 带到达验证的点击,同一处最多点这么多次:点击后返回的等待不计节点重试预算,
# 按钮一直在、点了没反应时会无限点下去,到了上限转失败
_CLICK_LIMIT: int = 6


class GotoTreasuresLightward(SrOperation):
    """导航到逐光捡金某个玩法的入口画面。
    起点:任意可控画面;终点按玩法见下。已经在目标玩法的选关画面时不点击,直接成功;
    起点在逐光捡金选关(含回忆视图、紊流弹窗)、忘却之庭编队屏或末日幻影选关而它不是终点时,
    先按画面点出口退一步(多半退到大世界),再接着走,退到大世界也算走通。
    带到达验证的点击同一处最多点 6 次,点了没到达就失败,失败消息写明点了什么、等的是什么。

    - 'forgotten_hall'(忘却之庭):终点=忘却之庭选关界面·混沌回忆视图·无弹窗(紊流更新弹窗自动关闭)。
    - 'pure_fiction'(虚构叙事):终点=虚构叙事选关画面(PF_TITLE;新期「开启故事」自动点击,分支待实测)。
    - 'apocalyptic_shadow'(末日幻影):终点=末日幻影选关画面(新期先落开场介绍页,自动点前往挑战)。
    - 'anomaly_arbitration'(异相仲裁):终点=异相仲裁选关画面(新期先落开场介绍页,自动点接受试炼)。

    :param ctx: 上下文
    :param mode: 目标玩法,传上面列的四个字符串之一(枚举 TLMode 的值),如 'forgotten_hall';
        成员名(如 'FORGOTTEN_HALL')不认,构造时报错
    """

    def __init__(self, ctx: SrContext, mode: str):
        mode_values = [m.value for m in TLMode]
        if mode not in mode_values:
            raise ValueError(f"未知的玩法 mode: {mode!r}(可用: {' / '.join(mode_values)})")
        self.mode: TLMode = TLMode(mode)
        SrOperation.__init__(self, ctx, op_name=gt('前往逐光捡金') + '-' + self.mode.value)

    _team_back_clicks: int = 0  #: 「编队返回选关」已点返回箭头的次数
    _menu_clicks: int = 0  #: 「大世界打开菜单」已点手机图标的次数
    _guide_tab_clicks: int = 0  #: 「指南切逐光捡金tab」已点页签的次数
    _category_clicks: int = 0  #: 「分类页选目标」已点左侧目标分类的次数
    _leave_screen: str | None = None  #: 「逐光捡金内退出一步」当前的停留画面名;忘却之庭的紊流弹窗子态记作「逐光捡金-紊流弹窗」
    _leave_clicks: int = 0  #: 「逐光捡金内退出一步」在当前停留画面已点出口的次数

    def handle_init(self) -> None:
        """每次执行前复位各处连点计数(同一个操作单元对象可以重复执行)。"""
        self._team_back_clicks = 0
        self._menu_clicks = 0
        self._guide_tab_clicks = 0
        self._category_clicks = 0
        self._leave_screen = None
        self._leave_clicks = 0

    def _entry_screens(self) -> list[str]:
        """框架认画面的候选:目标玩法自己的选关页在前,离开表的画面在后。"""
        return list(dict.fromkeys(_MODE_SELECT_SCREENS[self.mode] + tuple(_LEAVE_TABLE)))

    def _arrived_status(self, screen_name: str) -> str | None:
        """认出的画面是不是目标玩法自己的选关页;是就返回到达状态,不是返回 None。"""
        if screen_name in _MODE_SELECT_SCREENS[self.mode]:
            return _MODE_ARRIVED_STATUS[self.mode]
        return None

    @operation_node(name='识别当前画面', is_start_node=True, node_max_retry_times=5)
    def classify(self) -> OperationRoundResult:
        """识别当前画面,分流到对应接续节点。判序:框架认画面 → 紊流弹窗 → 回忆视图 → 分类页 → 指南 → 菜单 → 大世界。
        框架认画面排最先:「逐光捡金」的 FH_TITLE 和「忘却之庭-编队」的「标题-忘却之庭行」同位同文,松散探针在前会把编队屏当成选关页;
        两个子态没有精准识别档,认不出以后才宽松判。"""
        screen = self.last_screenshot
        at_select = 'AT_TREASURES' if self.mode == TLMode.FORGOTTEN_HALL else 'AT_TL_OTHER'

        current = self.check_and_update_current_screen(screen, screen_name_list=self._entry_screens())
        if current is not None:
            if current in _MODE_SELECT_SCREENS[self.mode]:
                return self.round_success(status=_MODE_ARRIVED_STATUS[self.mode])
            if current == _TEAM_SCREEN and self.mode == TLMode.FORGOTTEN_HALL:
                return self.round_success(status='AT_TEAM')
            return self.round_success(status='AT_TL_OTHER')
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success:
            return self.round_success(status=at_select)
        if (self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_TITLE').is_success
                and not self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success):
            return self.round_success(status=at_select)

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
        """编队屏点返回箭头回选关。到达证据 = FH_TITLE 命中且「标题-编队行」未命中:回忆视图帧也命中,不要求混沌回忆行;
        编队屏上 FH_TITLE 同样命中,单看它会零点击误判到达。两者都不命中是过渡画面:返回箭头是纯定位区,等画面定了再点。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_TITLE').is_success
                and not self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success):
            return self.round_success(wait=1.5)
        if not self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success:
            return self.round_retry('编队返回选关-等待画面', wait=1.5)
        if self._team_back_clicks >= _CLICK_LIMIT:
            return self.round_fail(
                f'点了 {_CLICK_LIMIT} 次 按钮-返回箭头，'
                f'{_SELECT_SCREEN} 的 FH_TITLE 没出现或 {_TEAM_SCREEN} 的 标题-编队行 没消失')
        result = self.round_by_find_and_click_area(
            screen, _TEAM_SCREEN, '按钮-返回箭头',
            pre_delay=0.5, success_wait=0, retry_wait=1.5,
        )
        if result.is_success:
            self._team_back_clicks += 1
            return self.round_wait(f'编队返回选关-已点返回箭头({self._team_back_clicks})', wait=1.5)
        return result

    @node_from(from_name='识别当前画面', status='AT_TL_OTHER')
    @operation_node(name='逐光捡金内退出一步', node_max_retry_times=12)
    def leave_tl_step(self) -> OperationRoundResult:
        """人在逐光捡金家族的别的画面上:按离开表点出口退一步,退到大世界也算成功。
        判序与入口节点一致(先判大世界,再框架认画面,最后判忘却之庭无精准档的两个子态),编队屏才不会被 FH_TITLE 抢先当成选关。
        出口点击不带 until、点完留在本节点,落点由下一轮开头的判定收口。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, '大世界', '角色图标').is_success:
            return self.round_success(status='AT_WORLD')

        current = self.check_and_update_current_screen(screen, screen_name_list=self._entry_screens())
        if current is not None:
            arrived = self._arrived_status(current)
            if arrived is not None:
                return self.round_success(status=arrived)
            exit_area, evidence = _LEAVE_TABLE[current]
            return self._click_leave_exit(
                screen, current, current, exit_area, f'没等到 {evidence}')
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success:
            if self.mode == TLMode.FORGOTTEN_HALL:
                return self.round_success(status='AT_TREASURES')
            return self._click_leave_exit(
                screen, '逐光捡金-紊流弹窗', _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY', '弹窗未关闭')
        if (self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_TITLE').is_success
                and not self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success):
            if self.mode == TLMode.FORGOTTEN_HALL:
                return self.round_success(status='AT_TREASURES')
            return self._click_leave_exit(
                screen, _SELECT_SCREEN, _SELECT_SCREEN, '按钮-关闭X', '没退到大世界')
        return self.round_retry(
            f'逐光捡金内退出-等待画面(上一个停留画面 {self._leave_screen or "无"})', wait=2)

    def _click_leave_exit(
        self, screen: MatLike, stop_screen: str, area_screen: str, area_name: str, not_arrived: str,
    ) -> OperationRoundResult:
        """点离开表的一个出口:停留画面换了就清零计数;到上限转失败;没到才点,点完返回等待。
        not_arrived 是到上限时失败消息的结尾,写明等的是哪一条到达证据。"""
        if stop_screen != self._leave_screen:
            self._leave_screen = stop_screen
            self._leave_clicks = 0
            self.node_clicked = False
        if self._leave_clicks >= _CLICK_LIMIT:
            return self.round_fail(f'在{stop_screen}点了 {_CLICK_LIMIT} 次 {area_name}，{not_arrived}')
        result = self.round_by_find_and_click_area(
            screen, area_screen, area_name,
            pre_delay=0.5, success_wait=0, retry_wait=2,
        )
        if result.is_success:
            self._leave_clicks += 1
            return self.round_wait(f'{stop_screen} 已点 {area_name}({self._leave_clicks})', wait=2)
        return result

    @node_from(from_name='识别当前画面', status='AT_WORLD')
    @node_from(from_name='回大世界')
    @node_from(from_name='逐光捡金内退出一步', status='AT_WORLD')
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
        if self._menu_clicks >= _CLICK_LIMIT:
            return self.round_fail(
                f'点了 {_CLICK_LIMIT} 次 左上图标-菜单，{_MENU_SCREEN} 的 开拓等级 未出现')
        center = Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2)
        if not self.ctx.controller.click(center, press_time=0.15, pc_alt=True):
            return self.round_retry('左上图标-菜单 没点成', wait=1.5)
        self._menu_clicks += 1
        return self.round_wait(f'已点 左上图标-菜单({self._menu_clicks})', wait=1.5)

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
        if self._guide_tab_clicks >= _CLICK_LIMIT:
            return self.round_fail(
                f'点了 {_CLICK_LIMIT} 次 TAB-逐光捡金，'
                f'{_CATEGORY_SCREEN} 的 标识-标题-逐光捡金 未出现')
        result = self.round_by_find_and_click_area(
            screen, _GUIDE_SCREEN, 'TAB-逐光捡金',
            pre_delay=0.5, success_wait=0, retry_wait=1.5,
        )
        if result.is_success:
            self._guide_tab_clicks += 1
            return self.round_wait(f'已点 TAB-逐光捡金({self._guide_tab_clicks})', wait=1.5)
        return result

    @node_from(from_name='指南切逐光捡金tab')
    @node_from(from_name='识别当前画面', status='AT_CATEGORY')
    @operation_node(name='分类页选目标', node_max_retry_times=6)
    def category_select(self) -> OperationRoundResult:
        """显式点目标分类(不依赖默认选中态),以左侧目标分类的选中标记出现=选中生效。
        选中标记只在选中以后出现:起点停在别的玩法上时它为假,第一下没生效下一轮再点,
        不会把右面板上别的玩法的入口按钮误当成已选中。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _CATEGORY_SCREEN, _SELECTED_AREA[self.mode]).is_success:
            return self.round_success(status=_ENTER_STATUS[self.mode])
        if self._category_clicks >= _CLICK_LIMIT:
            return self.round_fail(
                f'点了 {_CLICK_LIMIT} 次 {_CATEGORY_AREA[self.mode]}，'
                f'{_CATEGORY_SCREEN} 的 {_SELECTED_AREA[self.mode]} 未出现')
        result = self.round_by_find_and_click_area(
            screen, _CATEGORY_SCREEN, _CATEGORY_AREA[self.mode],
            pre_delay=0.3, success_wait=0, retry_wait=1,
        )
        if result.is_success:
            self._category_clicks += 1
            return self.round_wait(
                f'已点 {_CATEGORY_AREA[self.mode]}({self._category_clicks})', wait=1)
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
    @node_from(from_name='逐光捡金内退出一步', status='AT_TREASURES')
    @operation_node(name='选关收尾', node_max_retry_times=12)
    def select_settle(self) -> OperationRoundResult:
        """选关到达验证:紊流弹窗→点空白;回忆视图→切回混沌回忆;双锚干净→成功。"""
        screen = self.last_screenshot

        if self.round_by_find_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success:
            result = self.round_by_click_area(
                _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY', pre_delay=0, success_wait=0, retry_wait=1.5)
            if not result.is_success:
                return result
            return self.round_retry('选关-紊流弹窗', wait=1.5)

        if (self.round_by_find_area(screen, _SELECT_SCREEN, '章节名-天艟求仙迷航录').is_success
                or self.round_by_find_area(screen, _SELECT_SCREEN, '章节名-永屹之城遗秘').is_success):
            result = self.round_by_click_area(
                _SELECT_SCREEN, '切换器-混沌回忆', pre_delay=0, success_wait=0, retry_wait=1.5)
            if not result.is_success:
                return result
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
    @node_from(from_name='识别当前画面', status='AT_PF_SELECT')
    @node_from(from_name='逐光捡金内退出一步', status='AT_PF_SELECT')
    @operation_node(name='虚构叙事收尾', node_max_retry_times=12)
    def pf_settle(self) -> OperationRoundResult:
        """到达验证:新期先落「虚构叙事-开场」介绍页(点开启故事)→ 选关(PF_TITLE)。
        开场页判定必须双锚(标题+已更新标签):开场页与选关的标题文本同文同位,
        单标题锚在选关帧也命中 → 会把选关误判成开场页无限点空按钮。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, '虚构叙事-开场', '标题-虚构叙事行').is_success
                and self.round_by_find_area(screen, '虚构叙事-开场', '标签-已更新').is_success):
            result = self.round_by_find_and_click_area(
                screen, '虚构叙事-开场', '按钮-开启故事',
                pre_delay=0.3, success_wait=0, retry_wait=2.5)
            if not result.is_success:
                return result
            return self.round_retry('虚构叙事-开场页点开启故事', wait=2.5)
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_NEW_START').is_success:
            result = self.round_by_find_and_click_area(
                screen, _SELECT_SCREEN, 'PF_NEW_START',
                pre_delay=0.3, success_wait=0, retry_wait=2)
            if not result.is_success:
                return result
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
    @node_from(from_name='识别当前画面', status='AT_AS_SELECT')
    @node_from(from_name='逐光捡金内退出一步', status='AT_AS_SELECT')
    @operation_node(name='末日幻影收尾', node_max_retry_times=12)
    def as_settle(self) -> OperationRoundResult:
        """到达验证:开场介绍页(点前往挑战)→ 选关(标题+难度条双锚)。
        开场页判定双锚(已更新+前往挑战):开场页整屏无「末日幻影」标题文本(纯美术字,
        OCR 不可读),标题锚失效;已更新只在开场页出现,双锚可区分开场页与选关。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, '末日幻影-开场', '标签-已更新').is_success
                and self.round_by_find_area(screen, '末日幻影-开场', '按钮-前往挑战').is_success):
            result = self.round_by_find_and_click_area(
                screen, '末日幻影-开场', '按钮-前往挑战',
                pre_delay=0.3, success_wait=0, retry_wait=2.5)
            if not result.is_success:
                return result
            return self.round_retry('末日幻影-开场页点前往挑战', wait=2.5)
        if (self.round_by_find_area(screen, '末日幻影-选关', '标题-末日幻影行').is_success
                and self.round_by_find_area(screen, '末日幻影-选关', '难度-01').is_success):
            return self.round_success()
        return self.round_retry('末日幻影-等待画面', wait=1.5)

    @node_from(from_name='分类页选目标', status='ENTER_ANOMALY_ARBITRATION')
    @operation_node(name='异相仲裁进入', node_max_retry_times=4)
    def aa_enter(self) -> OperationRoundResult:
        """点分类页右侧的「前往挑战」:本期开场页接受过以后不再出,实机两跑均直接落选关页,
        到达分流(开场页或选关页)由 收尾节点 按双锚收口,本节点只负责把点击送出去。"""
        screen = self.last_screenshot
        result = self.round_by_find_and_click_area(
            screen, _CATEGORY_SCREEN, '按钮-前往挑战-异相仲裁',
            pre_delay=0.5, retry_wait=2,
        )
        if result.is_success:
            return self.round_success(wait=2.5)
        return result

    @node_from(from_name='异相仲裁进入')
    @node_from(from_name='识别当前画面', status='AT_AA_ENTRY')
    @node_from(from_name='逐光捡金内退出一步', status='AT_AA_ENTRY')
    @operation_node(name='异相仲裁收尾', node_max_retry_times=12)
    def aa_settle(self) -> OperationRoundResult:
        """到达验证:开场介绍页(点接受试炼)→ 选关(标题+战绩回顾双锚)。
        开场页判定双锚(标题+接受试炼):开场页与选关页左上都有「异相仲裁」标题、位置接近,
        单标题锚在选关帧也命中 → 会把选关误判成开场页无限点空按钮。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, '异相仲裁-开场', '标题-异相仲裁行').is_success
                and self.round_by_find_area(screen, '异相仲裁-开场', '按钮-接受试炼').is_success):
            result = self.round_by_find_and_click_area(
                screen, '异相仲裁-开场', '按钮-接受试炼',
                pre_delay=0.3, success_wait=0, retry_wait=2.5)
            if not result.is_success:
                return result
            return self.round_retry('异相仲裁-开场页点接受试炼', wait=2.5)
        if (self.round_by_find_area(screen, '异相仲裁-选关', '标题-异相仲裁行').is_success
                and self.round_by_find_area(screen, '异相仲裁-选关', '按钮-战绩回顾').is_success):
            return self.round_success()
        return self.round_retry('异相仲裁-等待画面', wait=1.5)
