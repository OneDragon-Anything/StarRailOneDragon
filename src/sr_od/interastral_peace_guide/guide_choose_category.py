from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_area import ScreenArea
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import GuideCategory
from sr_od.operations.sr_operation import SrOperation
from sr_od.screen_state import common_screen_state

# 回顶拖拽:手指下滑 = 列表回卷露出顶部(drag_to 终点在前);短时长大范围甩动,
# 单次位移超过拖距,连拖两次覆盖整列滚深;顶部多余拖拽被回弹吞掉,无害
_TOP_DRAG_START_Y: int = 350
_TOP_DRAG_END_Y: int = 870
_TOP_DRAG_DURATION: float = 0.2
_TOP_DRAG_TIMES: int = 2
# 往深处翻的拖距(手指上滑,像素)
_DEEPER_DRAG_PX: int = 200
# 重试上限要覆盖「空帧等画完(最多 2 轮) + 回顶 + 往深处兜底 + 找到点中」各一轮
_CHOOSE_MAX_RETRY_TIMES: int = 5


class GuideChooseCategory(SrOperation):
    """在 星际和平指南 的左侧分类列表中选中一个类目,供进入对应分类页的流程复用。

    起点画面:星际和平指南。调用前通常已用 GuideOpen 打开指南、GuideChooseTab 切到
    目标页签,此时 skip_wait 传真(缺省),本单元直接开始找类目;无法保证指南已在目标
    页签画面时传假,本单元先等页签画面就绪再找。

    成功:点中目标类目,返回成功,状态为命中的文字(类目备注小字或类目名)。
    失败:重试用尽仍未选中。典型失败状态:「分类列表还没画出来」=分类列表一个字都
    没识别到(画面尚未画完,期间不做任何动作);「找不到 <目标文字>」=列表已画出但
    没有目标。找不到时先把列表拖回顶部重认,再往深处翻一下重认(每步等 1 秒)。
    调用方按「选上 / 没选上」处理返回结果即可,失败不改变指南所在页签。
    """

    def __init__(self, ctx: SrContext, target: GuideCategory,
                 skip_wait: bool = True):
        """
        :param ctx: 上下文
        :param target: 目标类目
        :param skip_wait: 跳过等待加载
        """
        SrOperation.__init__(self, ctx, op_name=f'{gt("指南")} {gt(target.cn)}')

        self.target: GuideCategory = target
        self.skip_wait: bool = skip_wait
        self._back_top_first: bool = True  # 打开时列表停在哪不可信,第一次没找到先回顶再找

    @operation_node(name='等待画面加载', node_max_retry_times=5, is_start_node=True)
    def wait_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot

        if self.skip_wait or common_screen_state.in_secondary_ui(self.ctx, screen, self.target.tab.cn):
            return self.round_success()
        else:
            return self.round_retry(f'未在画面 {self.target.tab.cn}', wait=1)

    @node_from(from_name='等待画面加载')
    @operation_node(name='选择', node_max_retry_times=_CHOOSE_MAX_RETRY_TIMES)
    def choose(self) -> OperationRoundResult:
        screen = self.last_screenshot
        area = self.ctx.screen_loader.get_area('星际和平指南', '分类列表')

        if self._category_list_empty(screen, area):  # 画面还没画完,不动,等下一帧
            return self.round_retry('分类列表还没画出来', wait=1)

        # 下方的小文本可以区分花萼金/赤
        result = self.round_by_ocr_and_click(screen, self.target.remark_in_game, area=area)
        if result.is_success:
            return self.round_success(result.status, wait=1)

        result = self.round_by_ocr_and_click(screen, self.target.cn, area=area)
        if result.is_success:
            return self.round_success(result.status, wait=1)

        log.info('分类列表未找到 %s', self.target.cn)
        if self._back_top_first:
            self._drag_list_to_top(area)
            self._back_top_first = False
        else:
            self._drag_list_deeper(area)
            self._back_top_first = True
        return self.round_retry(result.status, wait=1)

    def _category_list_empty(self, screen: MatLike, area: ScreenArea) -> bool:
        """分类列表区域一个可读文本都没有时为真(画面还没画完,不能在上面做动作)。"""
        ocr_result_map = self.ctx.ocr_service.get_ocr_result_map(
            image=screen,
            rect=area.rect,
            color_range=area.color_range,
            crop_first=True,
        )
        return all(
            key is None or str(key).strip() == ''
            for key in ocr_result_map
        )

    def _drag_list_to_top(self, area: ScreenArea) -> None:
        """手指下滑把分类列表甩回顶部(drag_to 终点在前)。"""
        center_x = area.rect.center.x
        for _ in range(_TOP_DRAG_TIMES):
            self.ctx.controller.drag_to(
                Point(center_x, _TOP_DRAG_END_Y),
                Point(center_x, _TOP_DRAG_START_Y),
                duration=_TOP_DRAG_DURATION,
            )

    def _drag_list_deeper(self, area: ScreenArea) -> None:
        """手指上滑让分类列表向深处翻一页(drag_to 终点在前)。"""
        point_from = area.rect.center
        self.ctx.controller.drag_to(point_from + Point(0, -_DEEPER_DRAG_PX), point_from)


def __debug():
    ctx = SrContext()
    ctx.init_by_config()
    ctx.init_ocr()
    ctx.run_context.start_running()

    tab = ctx.guide_data.best_match_tab_by_name('生存索引')
    category = ctx.guide_data.best_match_category_by_name('侵蚀隧洞', tab)

    op = GuideChooseCategory(ctx, category)
    op.execute()


if __name__ == '__main__':
    __debug()
