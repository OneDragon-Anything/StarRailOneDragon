"""忘却之庭(混沌回忆)进关:选关屏先把水晶带拖到最右头,认出是哪一种布局,再按该布局
点目标关卡的水晶进编队屏。水晶带停位随账号进度变、拖到最右头的停位又分两种布局
(第 11 关是否通关),布局画面档与判定锚的依据见 `docs/develop/sr_od/application/treasures_lightward/design.md` §6.1。
"""
from __future__ import annotations

from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

_SELECT_SCREEN: str = '逐光捡金'
_TEAM_SCREEN: str = '忘却之庭-编队'
_BAND_AREA: str = '区域-水晶带'
_CRYSTAL_AREA_FMT: str = '水晶-关卡{}'

#: 布局画面清单(只读,顺序固定):每种「拖到最右头」的停位布局一个画面档。
#: 「逐光捡金-末关未解锁」实机量了矩形、点过水晶以后才加进来;
#: 加进来以前遇到那种布局在「认布局」零点击失败。
_LAYOUT_SCREENS: tuple[str, ...] = ('逐光捡金-通关后',)


def _crystal_area_name(stage: int) -> str:
    return _CRYSTAL_AREA_FMT.format(stage)


def _layout_crystal_summary(ctx: SrContext) -> str:
    """每个布局画面档里现有的水晶区域清单(构造校验失败消息用)。"""
    parts: list[str] = []
    for screen in _LAYOUT_SCREENS:
        info = ctx.screen_loader.screen_info_map.get(screen)
        if info is None:
            parts.append(f'{screen}: 画面档未加载')
            continue
        crystals = [a.area_name for a in info.area_list
                    if a.area_name.startswith('水晶-')]
        parts.append(f'{screen}: {"、".join(crystals) if crystals else "无水晶区域"}')
    return '；'.join(parts)


class TlFhEnterStage(SrOperation):
    """忘却之庭(混沌回忆)从选关屏进指定关卡的编队屏:先把水晶带往右拖固定的几次,拖到最右头,认出选关屏是哪一种布局,再按这种布局点这一关的水晶。
    起点:逐光捡金的混沌回忆选关视图,没有弹窗;终点:忘却之庭-编队。
    不消耗任何游戏资源,不改账号记录。
    选关屏有两种布局:第 11 关通关以后右边多出星启模式面板,拖到最右头以后水晶的位置跟着变。进屏时水晶带停的位置也不固定,所以先拖到最右头、认出布局再点。认不出布局就失败,不点;这时不要按坐标点水晶。
    只能进画面档里建了水晶区域的关卡。
    进了编队屏先读关卡名,和要打的关对不上就退出来重跑。

    :param ctx: 上下文
    :param stage: 关卡序号,如 11;至少一种布局的画面档里要有「水晶-关卡<编号>」这个区域,没有会报错并列出可用的
    """

    #: 拖水晶带到最右头的次数:任务 1.6 实测从最左头到最右头 6 次,加 1 容一次没被受理的拖拽
    DRAG_TO_END_TIMES: ClassVar[int] = 7
    #: 带到达验证的点击连点上限(三步统一写法,见 `docs/develop/sr_od/application/treasures_lightward/design.md` §3)
    _CRYSTAL_CLICK_LIMIT: ClassVar[int] = 6
    #: 「认布局」看满几张都没认出才失败:张数节点自己数,
    #: 不靠节点重试上限(到上限时框架带不出这里的失败文案)
    _LAYOUT_CHECK_LIMIT: ClassVar[int] = 3
    #: 拖拽行程:起点取「区域-水晶带」右缘往里 200 像素、终点左缘往里 80 像素,
    #: 手指从右往左拖 1 秒(任务 1.6 实机标定)
    _DRAG_FROM_RIGHT: int = 200
    _DRAG_TO_LEFT: int = 80
    _DRAG_DURATION: float = 1.0

    def __init__(self, ctx: SrContext, stage: int):
        if not isinstance(stage, int) or isinstance(stage, bool) or stage <= 0:
            raise ValueError(f'stage 须为正整数,收到 {stage!r}')
        area_name = _crystal_area_name(stage)
        holders = [s for s in _LAYOUT_SCREENS
                   if ctx.screen_loader.get_area(s, area_name) is not None]
        if not holders:
            raise ValueError(
                f'布局画面档里没有 {area_name} 区域,只能进建了水晶区域的关卡;'
                f'现有水晶区域: {_layout_crystal_summary(ctx)}')
        SrOperation.__init__(self, ctx, op_name='忘却之庭 进关')
        self.stage: int = stage  #: 要进的关卡序号(1 基)
        self._drag_count: int = 0  #: 水晶带已拖次数(见 DRAG_TO_END_TIMES)
        self._layout_screen: str | None = None  #: 认布局认出的画面档名(None = 还没认出)
        self._layout_checks: int = 0  #: 认布局已看的张数(见 _LAYOUT_CHECK_LIMIT)
        self._crystal_clicks: int = 0  #: 点水晶已点次数(见 _CRYSTAL_CLICK_LIMIT)

    def handle_init(self) -> None:
        self._drag_count = 0
        self._layout_screen = None
        self._layout_checks = 0
        self._crystal_clicks = 0

    @operation_node(name='确认在选关屏', is_start_node=True)
    def _confirm_select_screen(self) -> OperationRoundResult:
        """入口画面判定:只认逐光捡金;认不出显式失败,零点击零拖拽,不做导航。"""
        current = self.check_and_update_current_screen(
            self.last_screenshot, screen_name_list=[_SELECT_SCREEN])
        if current == _SELECT_SCREEN:
            return self.round_success(wait=0)
        return self.round_fail(
            f'不在{_SELECT_SCREEN}(前置:先导航到忘却之庭选关,本操作单元不做导航)')

    @node_from(from_name='确认在选关屏')
    @operation_node(name='拖水晶带到最右头')
    def _drag_band_to_end(self) -> OperationRoundResult:
        """拖固定 N 次,不靠识别判断到没到头:已经在最右头时再拖是空操作,多拖不出错。"""
        if self._drag_count >= self.DRAG_TO_END_TIMES:
            return self.round_success(f'已拖 {self._drag_count} 次', wait=0)
        rect = self.ctx.screen_loader.get_area(
            _SELECT_SCREEN, _BAND_AREA).pc_rect
        band_y = (rect.y1 + rect.y2) // 2
        self.ctx.controller.drag_to(
            Point(rect.x1 + self._DRAG_TO_LEFT, band_y),
            start=Point(rect.x2 - self._DRAG_FROM_RIGHT, band_y),
            duration=self._DRAG_DURATION)
        self._drag_count += 1
        return self.round_wait(
            f'已拖水晶带({self._drag_count}/{self.DRAG_TO_END_TIMES})', wait=0.8)

    @node_from(from_name='拖水晶带到最右头')
    @operation_node(name='认布局')
    def _recognize_layout(self) -> OperationRoundResult:
        """零点击认布局:清单里的画面一种一种认(每次调用只传一个画面名,
        结果不依赖画面档加载顺序);认出哪个就点哪个画面档里的水晶区域。"""
        for layout in _LAYOUT_SCREENS:
            current = self.check_and_update_current_screen(
                self.last_screenshot, screen_name_list=[layout])
            if current == layout:
                self._layout_screen = layout
                return self.round_success(f'认出布局 {layout}', wait=0)
        self._layout_checks += 1
        if self._layout_checks >= self._LAYOUT_CHECK_LIMIT:
            stopped = self.check_and_update_current_screen(self.last_screenshot)
            stopped_name = stopped if stopped else '认不出画面名'
            return self.round_fail(
                f'拖了 {self.DRAG_TO_END_TIMES} 次水晶带以后没认出任一种布局'
                f'({"、".join(_LAYOUT_SCREENS)}),停在{stopped_name}。'
                '多半是带子没到最右头,或者这种布局操作单元还不认识。'
                '不要按坐标点水晶:看图确认带子到了最右头、要点的是哪一颗水晶,'
                '再自己点,或者报回')
        return self.round_wait('没认出布局,等画面稳定再认', wait=1)

    @node_from(from_name='认布局')
    @operation_node(name='点关卡水晶')
    def _click_crystal(self) -> OperationRoundResult:
        """点「认布局」记下的画面档里的「水晶-关卡<编号>」,三步统一写法:
        先验编队屏双锚,再查连点上限,最后才点(不传 until)。"""
        if (self.round_by_find_area(
                self.last_screenshot, _TEAM_SCREEN, '标题-忘却之庭行').is_success
                and self.round_by_find_area(
                    self.last_screenshot, _TEAM_SCREEN, '标题-编队行').is_success):
            return self.round_success('已进入忘却之庭-编队', wait=2)
        crystal_area = _crystal_area_name(self.stage)
        if self._crystal_clicks >= self._CRYSTAL_CLICK_LIMIT:
            stopped = self.check_and_update_current_screen(self.last_screenshot)
            stopped_name = stopped if stopped else '认不出画面名'
            return self.round_fail(
                f'点了 {self._CRYSTAL_CLICK_LIMIT} 次 {self._layout_screen} 的 '
                f'{crystal_area},{_TEAM_SCREEN} 没出现,停在{stopped_name}')
        result = self.round_by_find_and_click_area(
            self.last_screenshot, self._layout_screen, crystal_area,
            pre_delay=0.5, success_wait=0, retry_wait=2,
        )
        if result.is_success:
            self._crystal_clicks += 1
            return self.round_wait(f'已点{crystal_area}({self._crystal_clicks})', wait=2)
        return result
