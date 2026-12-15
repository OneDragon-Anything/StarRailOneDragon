import time
from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


def _read_area_text(ctx: SrContext, screen, screen_name: str, area_name: str) -> str:
    """读画面建档 area 内的 OCR 文本,多行结果按识别序拼接,读不到返回空串。"""
    area = ctx.screen_loader.get_area(screen_name, area_name)
    ocr_result_list = ctx.ocr_service.get_ocr_result_list(
        screen, rect=area.rect, crop_first=False)
    return ''.join(result.data for result in ocr_result_list)


class DivUniStartRun(SrOperation):
    """开一局新的常规演算:进入常规演算页选星阶、点启动,停在选面具页。
    起点:差分宇宙(入口)或差分宇宙-模式选择,且没有进行中的对局;终点:差分宇宙-欢愉假面。
    副作用:开新局不可逆——「进行中」的位置被占,要结束只能走「结束并结算」;
    常规演算不消耗体力。周期演算与星阶 X 不支持。

    :param star_rank: 星阶,1-5 对应星阶Ⅰ-Ⅴ;其它值构造时抛 ValueError。
    """
    STATUS_RUNNING_EXISTS: ClassVar[str] = '已有进行中的对局'

    STAR_RANK_LIST: ClassVar[list[int]] = [1, 2, 3, 4, 5]

    def __init__(self, ctx: SrContext, star_rank: int):
        """
        :param ctx: 上下文
        :param star_rank: 星阶,1-5 对应星阶Ⅰ-Ⅴ
        """
        if star_rank not in DivUniStartRun.STAR_RANK_LIST:
            raise ValueError(
                f'star_rank 只支持 1-5(星阶Ⅰ-Ⅴ),收到 {star_rank};星阶 X 未支持')
        SrOperation.__init__(self, ctx,
                             op_name=f'开始差分宇宙常规演算 星阶{star_rank}')
        self.star_rank: int = star_rank  # 星阶,1-5,对应画面档 area「星阶-{n}」

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙', '差分宇宙-模式选择'])
        if screen_name == '差分宇宙':
            return self.round_success(status='在差分宇宙入口')
        if screen_name == '差分宇宙-模式选择':
            return self.round_success(status='在模式选择')
        return self.round_fail(status='起点不对,需在差分宇宙入口或模式选择页')

    @node_from(from_name='起点判定', status='在差分宇宙入口')
    @operation_node(name='打开模式选择')
    def open_mode_select(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return self.round_by_find_and_click_area(
            screen, '差分宇宙', '按钮-开始游戏',
            until_find_all=[('差分宇宙-模式选择', '标题-模式选择')],
            pre_delay=0.3, success_wait=1, retry_wait=1)

    @node_from(from_name='打开模式选择')
    @node_from(from_name='起点判定', status='在模式选择')
    @operation_node(name='判断有无进行中对局')
    def check_no_running(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self.round_by_find_area(screen, '差分宇宙-模式选择', '文本-进行中').is_success:
            return self.round_fail(status=DivUniStartRun.STATUS_RUNNING_EXISTS)
        return self.round_success()

    @node_from(from_name='判断有无进行中对局')
    @operation_node(name='选择常规演算')
    def choose_mode(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-模式选择', '模式-常规演算',
            until_find_all=[('差分宇宙-常规演算', '标题-常规演算')],
            pre_delay=0.3, success_wait=1, retry_wait=1)

    @node_from(from_name='选择常规演算')
    @operation_node(name='选择星阶')
    def choose_star_rank(self) -> OperationRoundResult:
        # 星阶格是纯定位区;选中态未建档(设计书:不做选中验证),点完读难度标题
        # 写进 status 供日志与调用方核对选的是哪一档
        click_result = self.round_by_click_area(
            '差分宇宙-常规演算', f'星阶-{self.star_rank}',
            pre_delay=0.3, success_wait=0, retry_wait=0)
        if not click_result.is_success:
            return click_result
        time.sleep(0.5)  # 等右侧栏随选中星阶刷新
        screen = self.screenshot()
        title = _read_area_text(self.ctx, screen,
                                '差分宇宙-常规演算', '文本-难度标题')
        if title == '':
            return self.round_success(status=f'已选星阶{self.star_rank},难度标题未读到',
                                      data=None, wait=1)
        return self.round_success(status=f'已选星阶{self.star_rank},{title}',
                                  data=title, wait=1)

    @node_from(from_name='选择星阶')
    @operation_node(name='启动', node_max_retry_times=5)
    def launch(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 按钮文案随星阶变(Ⅰ-Ⅴ 是「启动「差分宇宙」」),按钮-启动是纯定位区;
        # 点击后进选面具页
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-常规演算', '按钮-启动',
            until_find_all=[('差分宇宙-欢愉假面', '标题-欢愉假面')],
            pre_delay=0.5, success_wait=2, retry_wait=2)
        if result.is_success:
            # 选择星阶节点读到的难度标题写进运行结果 data,给调用方核对选档(设计书)
            return self.round_success(status=result.status,
                                      data=self.previous_node.data, wait=2)
        return result
