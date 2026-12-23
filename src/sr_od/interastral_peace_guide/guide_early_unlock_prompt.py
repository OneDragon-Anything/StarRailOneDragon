from cv2.typing import MatLike

from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from sr_od.operations.sr_operation import SrOperation

PROMPT_SCREEN: str = '星际和平指南-提前解锁提示'
PROMPT_MARK_AREA: str = '文本-提前解锁'
PROMPT_CONFIRM_AREA: str = '按钮-确认'


def handle_early_unlock_prompt(op: SrOperation, screen: MatLike) -> OperationRoundResult | None:
    """「点了进入以后等面板」的每一轮最先调用:提前解锁的提示框在就点一次「确认」。

    - 提示框不在,或这次运行已经点过「确认」:返回 None,调用方走原有等待逻辑;
    - 提示框在:点「确认」(不点「取消」,不碰勾选框——勾选框是账号上的个人设置)。
      点击成功后返回 round_wait,面板/加载是否就绪由下一轮调用方的原有等待逻辑
      验证(等到了按原成功走,没等到回到原重试);点击没发出去原样返回,下一轮可再试。
    一次运行点「确认」最多 1 次:提示框一次进入只弹一次,点完没等到面板不许一直点。

    消耗:零——只点「确认」关闭提示框,不产生任何消耗。无画面(screen 为 None)时
    无法判定,视为提示框不在。
    """
    if op.early_unlock_prompt_confirmed or screen is None:
        return None

    found = screen_utils.find_area(ctx=op.ctx, screen=screen,
                                   screen_name=PROMPT_SCREEN, area_name=PROMPT_MARK_AREA)
    if found != FindAreaResultEnum.TRUE:
        return None

    click_result = op.round_by_find_and_click_area(
        screen=screen, screen_name=PROMPT_SCREEN, area_name=PROMPT_CONFIRM_AREA,
        pre_delay=0.1, success_wait=1, retry_wait=0.5)
    if not click_result.is_success:
        return click_result

    op.early_unlock_prompt_confirmed = True
    return op.round_wait('已点提前解锁确认', wait=1)
