import time

from cv2.typing import MatLike

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import OcrClickResultEnum, find_and_click_area
from one_dragon.utils import cv2_utils, str_utils
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class ChooseChallengeTimes(SrOperation):

    def __init__(self, ctx: SrContext, total_times: int, mission_type: str):
        """
        在挑战副本的选择难度页面选择挑战次数。
        total_times: 总共挑战次数(<=6);mission_type: 挑战类型,饰品提取/其他。
        """
        SrOperation.__init__(self, ctx, op_name=gt('选择挑战次数'))
        self.total_times: int = total_times
        self.mission_type: str = mission_type

    @operation_node(name='选择', node_max_retry_times=5, is_start_node=True)
    def choose(self) -> OperationRoundResult:
        screen = self.last_screenshot

        current = self._get_current_times(screen)
        if current == 0:  # 可能界面还没有加载出来 等等
            return self.round_retry(wait=0.5)

        if current == self.total_times:
            return self.round_success()
        elif current < self.total_times:
            if self._click_plus(screen, self.total_times - current):
                return self.round_success()
        else:
            if self._click_minus(screen, current - self.total_times):
                return self.round_success()

        return self.round_retry('未能判断当前选择次数', wait=1)

    def _get_current_times(self, screen: MatLike) -> int:
        """
        判断当前选择的次数
        :param screen: 屏幕截图
        :return: 当前选择次数
        """
        area = self.ctx.screen_loader.get_area('副本连续挑战次数', '文本-挑战次数-' + self.mission_type)
        part = cv2_utils.crop_image_only(screen, area.rect)
        # 面板行位置上移后次数文字不在固定单行,空框单行识别还会吐假读数
        ocr_result_map = self.ctx.ocr.run_ocr(part)
        for word in ocr_result_map:
            if word.startswith('挑战次数'):
                return str_utils.get_positive_digits(word[len('挑战次数'):], err=0)
        return 0

    def _click_plus(self, screen: MatLike, click_times: int) -> bool:
        """找到加号并点击,每次点击前重新查找、点匹配到的位置,找不到不点。click_times: 需要点击的次数;返回是否点击成功。"""
        return self._click_button(screen, '次数加-', click_times)

    def _click_minus(self, screen: MatLike, click_times: int) -> bool:
        """找到减号并点击,每次点击前重新查找、点匹配到的位置,找不到不点。click_times: 需要点击的次数;返回是否点击成功。"""
        return self._click_button(screen, '次数减-', click_times)

    def _click_button(self, screen: MatLike, area_prefix: str, click_times: int) -> bool:
        """查找加减号模板区并点击,每次点击前重新查找,找不到即返回不点。"""
        for _ in range(click_times):
            result = find_and_click_area(self.ctx, screen, '挑战副本', area_prefix + self.mission_type)
            if result != OcrClickResultEnum.OCR_CLICK_SUCCESS:
                return False
            time.sleep(0.2)

        return True
