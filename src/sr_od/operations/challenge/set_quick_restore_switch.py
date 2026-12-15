import time
from dataclasses import dataclass
from typing import ClassVar

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

_STATE_ON: str = '开'
_STATE_OFF: str = '关'

_STATUS_TO_ADJUST: str = '要调'

# 圆点亮斑与行带黄度的读法参数;黄度分界取开、关两组样本正中间:
# 开着的行带黄度 56–66,关着的 −24、−3,分界 25 两头各留 28、31 余量。
_DOT_BRIGHT_MIN: int = 215
_DOT_SIZE_MIN: int = 16
_DOT_SIZE_MAX: int = 30
_DOT_AREA_MIN: int = 250
_BAND_HALF_HEIGHT: int = 10
_YELLOW_THRESHOLD: float = 25.0


@dataclass
class SwitchReading:
    """开关的一次读数:状态和圆点中心(截图坐标系,1920×1080)。"""

    state: str
    """「开」或「关」。"""

    center_x: int
    """圆点中心的横坐标,截图坐标系。"""

    center_y: int
    """圆点中心的纵坐标,截图坐标系。"""


def read_quick_restore_switch(
        screen: MatLike,
        boxes: list[tuple[int, int, int, int]],
) -> SwitchReading | None:
    """从截图上读「快捷补充开拓力」开关的状态。

    :param screen: 游戏截图(RGB)。
    :param boxes: 「挑战副本」建档的「快捷补充开关-挪了」「快捷补充开关-没挪」两个纯定位区的
        位置框,顺序必须挪了的在前:面板挪了时,没挪的框里正好是下面的加号按钮。
    :return: 状态和圆点中心(截图坐标系,供点击);找不到圆点、或者圆点位置和滑条底色两个
        信号说的状态不一致时返回 None。
    """
    for box in boxes:
        x1, y1, x2, y2 = box
        part = screen[y1:y2, x1:x2]
        dot = _find_switch_dot(part)
        if dot is None:
            continue
        dot_x, dot_y = dot
        state_by_pos = _STATE_ON if x1 + dot_x >= (x1 + x2) // 2 else _STATE_OFF
        yellowness = _band_yellowness(part, dot_y)
        state_by_color = _STATE_ON if yellowness > _YELLOW_THRESHOLD else _STATE_OFF
        if state_by_pos != state_by_color:
            return None
        return SwitchReading(state=state_by_pos, center_x=x1 + dot_x, center_y=y1 + dot_y)
    return None


def _find_switch_dot(part: MatLike) -> tuple[int, int] | None:
    """在一块像素里找开关的圆点:三个通道都大于阈值、宽高 16–30、面积不小于 250 的
    亮斑里面积最大的那块。返回中心在这块像素里的坐标,找不到返回 None。
    """
    mask = (part.min(axis=2) > _DOT_BRIGHT_MIN).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    best: tuple[int, int, int] | None = None
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        if _DOT_SIZE_MIN <= w <= _DOT_SIZE_MAX \
                and _DOT_SIZE_MIN <= h <= _DOT_SIZE_MAX \
                and area >= _DOT_AREA_MIN:
            if best is None or area > best[2]:
                best = (x + w // 2, y + h // 2, area)
    if best is None:
        return None
    return best[0], best[1]


def _band_yellowness(part: MatLike, dot_y: int) -> float:
    """圆点中心那一行往上下各 10 像素的一条带(横向取全部宽度)的黄度:红绿均值减蓝。
    只算行带不算整框:框里还有面板底色,底色随副本类型变。
    """
    band = part[max(0, dot_y - _BAND_HALF_HEIGHT):dot_y + _BAND_HALF_HEIGHT + 1, :]
    mean = band.reshape(-1, 3).mean(axis=0)
    return float((mean[0] + mean[1]) / 2 - mean[2])


class SetQuickRestoreSwitch(SrOperation):
    """在挑战副本面板上把游戏里的「快捷补充开拓力」开关调成指定的状态。
起点:挑战副本面板(已经传送到位);终点:挑战副本面板。
副作用:会改游戏里一个全局的、会记住的设置。开着它,开拓力不够时游戏会自动扣后备开拓力、再自动扣燃料;关着它,游戏会弹「开拓力补充」窗口。调完不改回去,以后进任何副本都是这个状态。
成功时状态两种:「本来就一致」开关原本就是你要的状态,没点任何东西;「已调好」点了一下开关,复查确认调过来了。
返回数据是字典:state 现在的状态(「开」或「关」)。
失败的状态:「不在挑战副本面板」「开关读不到」「开关调不动」,另有框架自己给的「异常」;失败时不再点任何东西。

:param turn_on: 要把开关调成开还是关
"""

    STATUS_ALREADY: ClassVar[str] = '本来就一致'
    STATUS_CHANGED: ClassVar[str] = '已调好'

    def __init__(self, ctx: SrContext, turn_on: bool) -> None:
        SrOperation.__init__(self, ctx, op_name=gt('调快捷补充开关'))
        self.turn_on: bool = turn_on
        # 「点过了」「等了几个识别轮次」:在「入口判定」带着「要调」返回以前清零,
        # 「调开关」自己开头不清——带等待的节点每个识别轮次从头重跑,开头清零会把圆点反复点。
        self._switch_clicked: bool = False
        self._switch_wait_rounds: int = 0
        self._dot_x: int | None = None
        self._dot_y: int | None = None

    @operation_node(name='入口判定', is_start_node=True, node_max_retry_times=3)
    def check_entry(self) -> OperationRoundResult:
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(screen, screen_name_list=['挑战副本'])
        if not current:
            # 紧跟传送后面,面板右下角可能晚一帧才读得出,认不出也重试
            return self.round_retry('不在挑战副本面板', wait=0.5)
        reading = self._read_switch(screen)
        if reading is None:
            return self.round_retry('开关读不到', wait=0.5)
        if self._state_matches(reading.state):
            return self.round_success(status=self.STATUS_ALREADY, data={'state': reading.state})
        self._dot_x = reading.center_x
        self._dot_y = reading.center_y
        self._switch_clicked = False
        self._switch_wait_rounds = 0
        return self.round_success(status=_STATUS_TO_ADJUST)

    @node_from(from_name='入口判定', status=_STATUS_TO_ADJUST)
    @operation_node(name='调开关', node_max_retry_times=3, timeout_seconds=10)
    def toggle_switch(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完以后面板可能挪位,两个框都找
        reading = self._read_switch(screen)
        if reading is None:
            return self.round_retry('开关读不到', wait=0.5)
        if self._state_matches(reading.state):
            return self.round_success(status=self.STATUS_CHANGED, data={'state': reading.state})
        if not self._switch_clicked:
            # 点一下就该变,没变多半是读错或画面在动,不再点第二下免得来回拨;
            # 点完不能立刻挪光标,游戏会把按住-移动判成拖拽、点击落空,先等 0.3 秒
            time.sleep(0.3)
            self.ctx.controller.click(Point(self._dot_x, self._dot_y))
            self._switch_clicked = True
            time.sleep(0.3)
            self.park_cursor(before_wait=0)
            return self.round_wait(wait=0.8)
        self._switch_wait_rounds += 1
        if self._switch_wait_rounds < 3:
            return self.round_wait(wait=0.8)
        self.save_screenshot(prefix='调开关')
        return self.round_fail('开关调不动')

    def _state_matches(self, state: str) -> bool:
        return (state == _STATE_ON) == self.turn_on

    def _read_switch(self, screen: MatLike) -> SwitchReading | None:
        boxes = self._load_switch_boxes()
        if boxes is None:
            return None
        return read_quick_restore_switch(screen, boxes)

    def _load_switch_boxes(self) -> list[tuple[int, int, int, int]] | None:
        """开关两个纯定位区的位置框,挪了的在前;任一未建档时返回 None(按读不到处理)。"""
        moved = self.ctx.screen_loader.get_area('挑战副本', '快捷补充开关-挪了')
        unmoved = self.ctx.screen_loader.get_area('挑战副本', '快捷补充开关-没挪')
        if moved is None or unmoved is None:
            return None
        return [
            (moved.pc_rect.x1, moved.pc_rect.y1, moved.pc_rect.x2, moved.pc_rect.y2),
            (unmoved.pc_rect.x1, unmoved.pc_rect.y1, unmoved.pc_rect.x2, unmoved.pc_rect.y2),
        ]
