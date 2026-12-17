import time

from cv2.typing import MatLike

from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_round_result import OperationRoundResult

#: 通用说明弹窗(获得物品、开局链、失去站点卡等)的关闭文字所在画面与区域
GENERAL_NOTICE_SCREEN: str = '差分宇宙-说明弹窗'
#: 面具升级弹窗自己的关闭文字所在画面;位置比通用那张偏上,通用区域认不到它
MASK_UPGRADE_SCREEN: str = '差分宇宙-面具升级'
#: 两处关闭文字的区域名(建档里同名)
AREA_CLOSE_TEXT: str = '文本-点击空白处关闭'

#: 关闭文字出现的两处画面,先认面具升级(位置偏上)再认通用那张
NOTICE_SCREENS: list[str] = [MASK_UPGRADE_SCREEN, GENERAL_NOTICE_SCREEN]

#: 连续这么多轮看到关闭文字才开始点:刚进下一站时弹窗已经显示、游戏还在播
#: 进场动画,这时点空白没有反应
POPUP_CONFIRM_ROUNDS: int = 2
#: 看到关闭文字但还没点的那一轮等多久(秒)
POPUP_CONFIRM_WAIT: float = 1.0
#: 点完一层到下一轮之间等多久(秒):给关一层的动画留时间,别对着同一层连点
POPUP_CLICK_WAIT: float = 1.0
#: 两层弹窗之间没看到关闭文字时的等待(秒)
POPUP_MISS_WAIT: float = 0.5


class NoticePopupState:
    """关说明弹窗循环的计数器:op 构造时建一份,循环期间由公共函数读写。

    op 有回环(关完弹窗后上层流程再回到关弹窗节点)时,重进循环前调 reset() 清零。
    """

    def __init__(self, max_clicks: int, miss_rounds_to_done: int = 2,
                 max_wait_seconds: float = 30):
        """
        :param max_clicks: 连点空白的封顶次数,超过即判「弹窗关不完」失败
        :param miss_rounds_to_done: 连续这么多轮看不到关闭文字才算弹窗关完
            (防两层弹窗间的一帧空档)
        :param max_wait_seconds: 从第一次看到关闭文字算起,这么多秒还没关完也判失败
        """
        self.max_clicks: int = max_clicks  # 连点空白封顶(次)
        self.miss_rounds_to_done: int = miss_rounds_to_done  # 判关完所需的连续未见轮数
        self.max_wait_seconds: float = max_wait_seconds  # 一串弹窗从第一次看到到关完的时限(秒)
        self.clicks: int = 0  # 已点空白的次数
        self.miss_rounds: int = 0  # 连续未见关闭文字的轮数
        self.seen_rounds: int = 0  # 连续看到关闭文字的轮数(够数才开始点)
        self.first_seen_time: float = 0.0  # 这串弹窗第一次看到关闭文字的时刻(秒时间戳;0 = 还没看到)

    def reset(self) -> None:
        self.clicks = 0
        self.miss_rounds = 0
        self.seen_rounds = 0
        self.first_seen_time = 0.0


def close_notice_popup(op: Operation,
                       screen: MatLike,
                       state: NoticePopupState,
                       success_status: str = '说明弹窗已关完') -> OperationRoundResult:
    """关说明弹窗的公共循环体(节点体一行调用):两处关闭文字谁在点谁,
    连续两轮看到才开始点,点空白关掉一层继续看;连续多轮看不到关闭文字才算
    关完,连点和总时长封顶兜底。

    供「点击空白处关闭」类弹窗的关弹窗节点使用:节点体写
    ``return close_notice_popup(self, self.last_screenshot, self._popup_state)``。
    节点出口状态:弹窗关完 round_success(success_status);关不完 round_fail;
    其余 round_wait 原节点重入。弹窗盖着底页时关闭文字是唯一锚,本函数
    不做画面级判定,也不带 until(点完下一张画面是什么本身就是证据)。

    :param op: 调用的 op 自己(round_* 系列由它发起)
    :param screen: 当前截图(op 节点的 last_screenshot)
    :param state: 该 op 的计数器(op 构造时建,回环重进前 reset)
    :param success_status: 弹窗关完时的出口状态文字,默认「说明弹窗已关完」;
        op 的出边按状态路由时传自己的状态常量
    :return: 本轮的 round 结果
    """
    now = time.time()
    for screen_name in NOTICE_SCREENS:
        if not op.round_by_find_area(screen, screen_name, AREA_CLOSE_TEXT).is_success:
            continue
        state.miss_rounds = 0
        if state.first_seen_time == 0:
            state.first_seen_time = now
        waited = now - state.first_seen_time
        if waited > state.max_wait_seconds:
            return op.round_fail(
                status=f'说明弹窗关不完,已连点 {state.clicks} 次空白、等了 {int(waited)} 秒')
        state.seen_rounds += 1
        if state.seen_rounds < POPUP_CONFIRM_ROUNDS:
            return op.round_wait(status='看到说明弹窗,等画面稳定再点', wait=POPUP_CONFIRM_WAIT)
        result = op.round_by_find_and_click_area(
            screen, screen_name, AREA_CLOSE_TEXT,
            pre_delay=0.3, success_wait=0, retry_wait=0)
        if result.is_fail:  # 区域未配置等真失败原样上抛
            return result
        if result.is_success:
            # 下一层要重新看够轮数再点
            state.seen_rounds = 0
            state.clicks += 1
            if state.clicks > state.max_clicks:
                return op.round_fail(
                    status=f'说明弹窗关不完,已连点 {state.clicks} 次空白')
            return op.round_wait(status='已点空白关闭一层说明弹窗', wait=POPUP_CLICK_WAIT)
    # 两处都没看到弹窗
    state.seen_rounds = 0
    state.miss_rounds += 1
    if state.miss_rounds >= state.miss_rounds_to_done:
        state.first_seen_time = 0
        return op.round_success(status=success_status)
    return op.round_wait(status='未见说明弹窗,再确认一轮', wait=POPUP_MISS_WAIT)
