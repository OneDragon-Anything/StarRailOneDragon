from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.cultivation_target_reader import (
    CultivationTargetBand,
    CultivationTargetRow,
)
from sr_od.interastral_peace_guide.guid_choose_tab import GuideChooseTab
from sr_od.interastral_peace_guide.guide_choose_category import GuideChooseCategory
from sr_od.interastral_peace_guide.guide_choose_mission import GuideChooseMission
from sr_od.interastral_peace_guide.guide_def import GuideMission
from sr_od.interastral_peace_guide.guide_early_unlock_prompt import (
    handle_early_unlock_prompt,
)
from sr_od.interastral_peace_guide.guide_enter_cultivation_target_row import (
    GuideEnterCultivationTargetRow,
)
from sr_od.interastral_peace_guide.open_guide import GuideOpen
from sr_od.operations.sr_operation import SrOperation


class GuideTransport(SrOperation):

    def __init__(self, ctx: SrContext, mission: GuideMission,
                 max_power: int = 0, ornament_qty: int = 0, deep_qty: int = 0):
        """
        使用指南进行传送。遇到提前解锁的提示框会点「确认」关闭(不点「取消」,不勾「不再弹出」)。
        :param max_power: 入口型条目专用:这次最多花多少开拓力,原样转给 GuideEnterCultivationTargetRow 筛行;其余条目不传
        :param ornament_qty: 入口型条目专用:现在的沉浸器数量,原样转给 GuideEnterCultivationTargetRow;其余条目不传
        :param deep_qty: 入口型条目专用:现在的深度沉浸器数量,原样转给 GuideEnterCultivationTargetRow;其余条目不传
        """
        SrOperation.__init__(self, ctx, op_name=f'{gt("指南传送")} {gt(mission.display_name, "game")}')

        self.mission: GuideMission = mission
        self.early_unlock_prompt_confirmed: bool = False

        self.max_power: int = max_power
        self.ornament_qty: int = ornament_qty
        self.deep_qty: int = deep_qty

        self.target_row: CultivationTargetRow | None = None  # 入口型条目选中的行;其余条目恒为 None
        # 选中那一行时最底下处在哪个段;给刷本操作单元换行再进时传回
        self.target_band_above: CultivationTargetBand = CultivationTargetBand.MATERIAL
        # 入口型条目传送时读到的、属于它要看的段的全部行;其余条目恒为空;条数给刷本操作单元当换行次数上限
        self.target_rows: tuple[CultivationTargetRow, ...] = ()

    @operation_node(name='打开指南', is_start_node=True)
    def open_guide(self) -> OperationRoundResult:
        op = GuideOpen(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开指南')
    @operation_node(name='选择TAB')
    def choose_tab(self) -> OperationRoundResult:
        op = GuideChooseTab(self.ctx, self.mission.cate.tab)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择TAB')
    @operation_node(name='选择分类')
    def choose_category(self) -> OperationRoundResult:
        # 入口型条目一律从「培养目标」页进:「按养成目标」住在各自副本类型的分类下,不选它自己那个分类
        target = self.mission.target_page if self.mission.target_entry else self.mission.cate
        op = GuideChooseCategory(self.ctx, target)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择分类')
    @operation_node(name='选择副本')
    def choose_mission(self) -> OperationRoundResult:
        if self.mission.target_entry:
            op = GuideEnterCultivationTargetRow(self.ctx, self.mission,
                                                max_power=self.max_power, ornament_qty=self.ornament_qty,
                                                deep_qty=self.deep_qty)
        else:
            op = GuideChooseMission(self.ctx, self.mission)
        result = op.execute()

        if not result.success:
            return self.round_by_op_result(result)

        if self.mission.target_entry:
            self.target_row = op.selected_row
            self.target_band_above = op.band_at_bottom
            self.target_rows = tuple(op.candidate_rows)
            if result.status == GuideEnterCultivationTargetRow.STATUS_IDLE:
                # 无可刷内容:传送操作单元以这个状态成功结束,不走等待加载
                return self.round_by_op_result(result)

        # GuideChooseMission 自己返回的状态字不带「已选择」,改写后等待加载的边才匹配得上
        return self.round_by_op_result(result, status='已选择')

    @node_from(from_name='选择副本', status='已选择')
    @operation_node(name='等待加载', node_max_retry_times=20)
    def wait_at_last(self) -> OperationRoundResult:
        screen = self.last_screenshot

        prompt_result = handle_early_unlock_prompt(self, screen)
        if prompt_result is not None:
            return prompt_result

        # 入口型条目进的是培养目标页选中的行,进哪个本不定:尝试匹配任意一个等待加载区域
        if self.mission.target_entry:
            # 动态获取所有等待加载区域
            guide_screen_info = self.ctx.screen_loader.get_screen('星际和平指南')
            if guide_screen_info is not None:
                wait_areas = [area.area_name for area in guide_screen_info.area_list if area.area_name.startswith('等待加载-')]

                for area_name in wait_areas:
                    result = self.round_by_find_area(screen, '星际和平指南', area_name, retry_wait=0.1)
                    if result.is_success:
                        return result

            # 如果都没匹配到，重试
            return self.round_retry(wait=1)

        # 模拟宇宙的cate是差分宇宙 需要特殊判断
        if self.mission.mission_name == '前往模拟宇宙':
            return self.round_by_find_area(screen, '星际和平指南', '等待加载-模拟宇宙', retry_wait=1)

        return self.round_by_find_area(screen, '星际和平指南', '等待加载-' + self.mission.cate.cn, retry_wait=1)


def __debug():
    ctx = SrContext()
    ctx.init_by_config()
    ctx.init_ocr()
    ctx.run_context.start_running()

    tab = ctx.guide_data.best_match_tab_by_name('生存索引')
    category = ctx.guide_data.best_match_category_by_name('拟造花萼（金）', tab)
    mission = ctx.guide_data.best_match_mission_by_name('回忆之蕾', category, '城郊雪原')

    op = GuideTransport(ctx, mission)
    op.execute()


if __name__ == '__main__':
    __debug()
