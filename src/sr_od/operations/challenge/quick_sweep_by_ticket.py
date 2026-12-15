import math
import re
import time
from collections.abc import Callable
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.power_resource_reader import read_resource_bar
from sr_od.operations.sr_operation import SrOperation

_STATUS_ON_PANEL: str = '在面板'
_STATUS_OPENED: str = '已打开'
_STATUS_READ: str = '已读到'
_STATUS_TIMES_SET: str = '已设好'
_STATUS_CONFIRMED: str = '已点确认'
_STATUS_BLOCKED: str = '被拦下'
_STATUS_RECONFIRM: str = '重发确认'
_STATUS_SWEEP_AGAIN: str = '还要刷'
_STATUS_ACCOUNTED: str = '已记账'

# 判「确认没生效」的等待与「等结果」超时都是暂定值,任务 4.1 实测后定:
# 弹窗还在的分支每轮等 1 秒,10 轮即 10 秒;收尾每轮等 5 秒,10 轮即 50 秒,
# 给节点的 60 秒超时留 10 秒余量。
_CONFIRM_VALID_ROUNDS: int = 10
_RECONFIRM_LIMIT: int = 3
_TIMEOUT_TAIL_ROUNDS: int = 10


class QuickSweepByTicket(SrOperation):
    """在挑战副本面板上用快速刷取券刷本，不打战斗。
起点:挑战副本面板(已经传送到位);终点:挑战副本面板。
副作用:真实消耗开拓力和快速刷取券(只免战斗,开拓力照扣),不可退;quick_restore 为真时开拓力不够游戏还会自动扣后备开拓力。燃料不算进次数算式——实机确认券刷这条路游戏不会自动扣燃料,算上了只会被「开拓力补充」弹窗拦下;算少了只是少刷几次,剩下的回战斗路,战斗路上游戏会自己扣燃料。
成功时状态八种:「刷完」刷了;「券不够」「开拓力不够」「该副本没有快速刷取」「弹窗没打开」「读不到刷取消耗」「次数设不上」「确认没点上」都没有刷,
画面在挑战副本面板,调用方照常走战斗的路。
返回数据是字典:times 实际刷了几次(没刷就是 0), tickets_left 还剩多少张券的估算(没读过券数就是 None)。
失败的状态:「不在挑战副本面板」「拦路的弹窗关不掉」「确认三次都没生效」「确认后一直没有结果」「刷取结果不明」「再来一次没反应」「关闭后没回到面板」,
另有框架自己给的「异常」「执行超时」;失败时不保证画面在哪,调用方自己回大世界。

:param unit_power: 这个副本刷一次要多少开拓力,取指南数据;弹窗里读到的消耗和它对不上就按读不到处理
:param max_times: 这次最多刷几次,>=1
:param quick_restore: 游戏的「快捷补充开拓力」开关这次是不是开着;开着时次数算式算上后备开拓力
:param on_sweep_success: 记账回调 (次数, 开拓力, 券数),每出一个结果弹窗调一次;只给代码里的调用方用,经 MCP 运行时不传
"""

    STATUS_FINISHED: ClassVar[str] = '刷完'
    STATUS_NO_TICKETS: ClassVar[str] = '券不够'
    STATUS_POWER_SHORT: ClassVar[str] = '开拓力不够'
    STATUS_NOT_SUPPORTED: ClassVar[str] = '该副本没有快速刷取'
    STATUS_DIALOG_NOT_OPEN: ClassVar[str] = '弹窗没打开'
    STATUS_UNREADABLE: ClassVar[str] = '读不到刷取消耗'
    STATUS_TIMES_NOT_SET: ClassVar[str] = '次数设不上'
    STATUS_CONFIRM_NOT_CLICKED: ClassVar[str] = '确认没点上'

    def __init__(self, ctx: SrContext, unit_power: int, max_times: int, quick_restore: bool,
                 on_sweep_success: Callable[[int, int, int], None] | None = None) -> None:
        SrOperation.__init__(self, ctx, op_name=gt('快速刷取券刷本'))
        self.unit_power: int = unit_power
        self.max_times: int = max_times
        self.quick_restore: bool = quick_restore
        self._on_sweep_success: Callable[[int, int, int], None] | None = on_sweep_success
        self.times: int = 0
        # 标记在交棒的上游节点带状态返回以前清零,节点函数自己开头不清——
        # 带等待的节点每个识别轮次从头重跑,开头清零会把按钮反复点。
        self._error_node: str = ''
        self._open_btn_clicked: bool = False
        self._open_wait_rounds: int = 0
        self._again_btn_clicked: bool = False
        self._again_wait_rounds: int = 0
        self._reconfirm_count: int = 0
        self._result_wait_rounds: int = 0
        self._timeout_wait_rounds: int = 0
        self._sweep_round_count: int = 0
        self._round_sweep_times: int = 0
        self._sweep_per_ticket: int = 0
        self._max_sweep: int = 0
        self._tickets_read: int | None = None
        self._reserve_read: int = 0
        self._power_read: int = 0

    @operation_node(name='入口判定', is_start_node=True)
    def check_entry(self) -> OperationRoundResult:
        self._error_node = '入口判定'
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(screen, screen_name_list=['挑战副本'])
        if current != '挑战副本':
            self.save_screenshot(prefix='入口判定')
            return self.round_fail('不在挑战副本面板')
        if not self._area_present(screen, '挑战副本', '文本-快速刷取'):
            # 没有弹窗挡着,面板文字读得出来;「有没有快速刷取」只在这里判一次
            return self.round_success(status=self.STATUS_NOT_SUPPORTED, data=self._early_data())
        self._open_btn_clicked = False
        self._open_wait_rounds = 0
        return self.round_success(status=_STATUS_ON_PANEL)

    @node_from(from_name='入口判定', status=_STATUS_ON_PANEL)
    @operation_node(name='打开刷取弹窗', timeout_seconds=30)
    def open_popup(self) -> OperationRoundResult:
        self._error_node = '打开刷取弹窗'
        screen = self.last_screenshot
        if self._area_present(screen, '快速刷取弹窗', '标题-快速刷取弹窗'):
            return self.round_success(status=_STATUS_OPENED)
        if not self._open_btn_clicked:
            # 点过就记,这一轮没点中也不重复点,靠等待轮次计数兜底
            self.round_by_find_and_click_area(
                screen=screen, screen_name='挑战副本', area_name='按钮-快速刷取副本', pre_delay=0.3)
            self._open_btn_clicked = True
        self._open_wait_rounds += 1
        if self._open_wait_rounds >= 4:
            self.save_screenshot(prefix='打开刷取弹窗')
            return self.round_fail('打开刷取弹窗超时')
        return self.round_wait(wait=1)

    @node_from(from_name='打开刷取弹窗', status=_STATUS_OPENED)
    @node_from(from_name='再来一次或关闭', status=_STATUS_SWEEP_AGAIN)
    @operation_node(name='拉满读单次消耗', node_max_retry_times=5)
    def read_cost(self) -> OperationRoundResult:
        self._error_node = '拉满读单次消耗'
        click_result = self.round_by_click_area('快速刷取弹窗', '按钮-刷取次数拉满')
        if not click_result.is_success:
            return self.round_retry('读不到刷取消耗', wait=1)
        time.sleep(1)  # 滑条动画
        screen = self.screenshot()
        m = self._read_times(screen)
        if m is None:
            return self.round_retry('读不到刷取消耗', wait=1)
        cost = self._read_cost_line(screen)
        if cost is None:
            return self.round_retry('读不到刷取消耗', wait=1)
        power_total, tickets_total = cost
        # 关卡数据是可信的一方,读错的数算多了游戏会拿后备补差额,对不上按读错处理;
        # 单次券数算不出正数也是读错(券总数为 0 时除法会炸),一并挡掉
        if m <= 0 or power_total != self.unit_power * m or tickets_total % m != 0:
            return self.round_retry('读不到刷取消耗', wait=1)
        sweep_per_ticket = tickets_total // m
        if sweep_per_ticket <= 0:
            return self.round_retry('读不到刷取消耗', wait=1)
        readings = read_resource_bar(self.ctx, screen, '快速刷取弹窗', ticket_leading=True)
        if readings is None or readings.ticket is None:
            return self.round_retry('券数读不到', wait=1)
        self._sweep_per_ticket = sweep_per_ticket
        self._max_sweep = m
        self._tickets_read = readings.ticket
        self._reserve_read = readings.reserve if readings.reserve is not None else 0
        self._power_read = readings.power if readings.power is not None else 0
        # 重发确认几次每个刷取轮从头数
        self._reconfirm_count = 0
        return self.round_success(status=_STATUS_READ)

    @node_from(from_name='拉满读单次消耗', status=_STATUS_READ)
    @operation_node(name='设次数', node_max_retry_times=3)
    def set_times(self) -> OperationRoundResult:
        self._error_node = '设次数'
        available_power = self._power_read + (self._reserve_read if self.quick_restore else 0)
        n = min(self.max_times,
                self._tickets_read // self._sweep_per_ticket,
                available_power // self.unit_power,
                self._max_sweep)
        if n <= 0:
            closed = self.close_popup('快速刷取弹窗', '标题-快速刷取弹窗', '按钮-取消')
            if not closed:
                self.save_screenshot(prefix='设次数')
                return self.round_fail('弹窗关不掉')
            if self._tickets_read < self._sweep_per_ticket:
                return self.round_success(status=self.STATUS_NO_TICKETS, data=self._early_data())
            return self.round_success(status=self.STATUS_POWER_SHORT, data=self._early_data())
        screen = self.last_screenshot
        c = self._read_times(screen)
        if c is None:
            return self.round_retry('次数设不上', wait=0.5)
        if c > n:
            self._click_minus(c - n)
        elif c < n:
            click_result = self.round_by_click_area('快速刷取弹窗', '按钮-刷取次数拉满')
            if not click_result.is_success:
                return self.round_retry('次数设不上', wait=0.5)
            time.sleep(1)  # 滑条动画
            self._click_minus(self._max_sweep - n)
        check_screen = self.screenshot()
        if self._read_times(check_screen) == n:
            self._round_sweep_times = n
            return self.round_success(status=_STATUS_TIMES_SET)
        return self.round_retry('次数设不上', wait=0.5)

    @node_from(from_name='设次数', status=_STATUS_TIMES_SET)
    @node_from(from_name='等结果', status=_STATUS_RECONFIRM)
    @operation_node(name='确认', node_max_retry_times=3)
    def confirm(self) -> OperationRoundResult:
        self._error_node = '确认'
        click_result = self.round_by_find_and_click_area(
            screen=self.last_screenshot, screen_name='快速刷取弹窗', area_name='按钮-确认快速刷取',
            pre_delay=0.5, success_wait=1, retry_wait=1)
        if not click_result.is_success:
            return self.round_retry('确认没点上', wait=1)
        self._result_wait_rounds = 0
        self._timeout_wait_rounds = 0
        return self.round_success(status=_STATUS_CONFIRMED)

    @node_from(from_name='打开刷取弹窗', success=False)
    @node_from(from_name='拉满读单次消耗', success=False)
    @node_from(from_name='设次数', success=False)
    @node_from(from_name='确认', success=False)
    @operation_node(name='出错就关窗')
    def close_on_error(self) -> OperationRoundResult:
        # 不写 _error_node:收尾节点要按上游出错节点的名字定返回状态
        if not self.close_popup('开拓力补充弹窗', '标题-开拓力补充弹窗', '按钮-取消'):
            self.save_screenshot(prefix='出错就关窗')
            return self.round_fail('拦路的弹窗关不掉')
        if not self.close_popup('快速刷取弹窗', '标题-快速刷取弹窗', '按钮-取消'):
            self.save_screenshot(prefix='出错就关窗')
            return self.round_fail('拦路的弹窗关不掉')
        status_by_node: dict[str, str] = {
            '打开刷取弹窗': self.STATUS_DIALOG_NOT_OPEN,
            '拉满读单次消耗': self.STATUS_UNREADABLE,
            '设次数': self.STATUS_TIMES_NOT_SET,
            '确认': self.STATUS_CONFIRM_NOT_CLICKED,
        }
        return self.round_success(status_by_node.get(self._error_node, self.STATUS_DIALOG_NOT_OPEN),
                                  data=self._early_data())

    @node_from(from_name='确认', status=_STATUS_CONFIRMED)
    @operation_node(name='等结果', timeout_seconds=180)
    def wait_result(self) -> OperationRoundResult:
        self._error_node = '等结果'
        screen = self.last_screenshot
        if self._area_present(screen, '开拓力补充弹窗', '标题-开拓力补充弹窗'):
            # 游戏拦下了这次刷取:开拓力和后备加起来不够
            return self.round_success(status=_STATUS_BLOCKED)
        if self._area_present(screen, '快速刷取结果弹窗', '按钮-关闭刷取结果'):
            self._account_round(screen)
            return self.round_success(status=_STATUS_ACCOUNTED)
        if self._area_present(screen, '快速刷取弹窗', '标题-快速刷取弹窗'):
            self._result_wait_rounds += 1
            if self._result_wait_rounds < _CONFIRM_VALID_ROUNDS:
                # 万一点确认以后弹窗还要停留一小会儿,马上再点会多刷一个刷取轮
                return self.round_wait(wait=1)
            self._reconfirm_count += 1
            if self._reconfirm_count > _RECONFIRM_LIMIT:
                self.save_screenshot(prefix='等结果')
                return self.round_fail('确认三次都没生效')
            return self.round_success(status=_STATUS_RECONFIRM)
        return self.round_wait(wait=5)

    @node_from(from_name='等结果', status=_STATUS_BLOCKED)
    @operation_node(name='关掉补充弹窗')
    def close_restore_popup(self) -> OperationRoundResult:
        self._error_node = '关掉补充弹窗'
        if not self.close_popup('开拓力补充弹窗', '标题-开拓力补充弹窗', '按钮-取消'):
            self.save_screenshot(prefix='关掉补充弹窗')
            return self.round_fail('拦路的弹窗关不掉')
        return self.round_success()

    @node_from(from_name='关掉补充弹窗')
    @operation_node(name='关掉刷取弹窗')
    def close_sweep_popup(self) -> OperationRoundResult:
        self._error_node = '关掉刷取弹窗'
        if not self.close_popup('快速刷取弹窗', '标题-快速刷取弹窗', '按钮-取消'):
            self.save_screenshot(prefix='关掉刷取弹窗')
            return self.round_fail('拦路的弹窗关不掉')
        return self.round_success(status=self.STATUS_POWER_SHORT, data=self._early_data())

    @node_from(from_name='等结果', success=False, status='执行超时')
    @operation_node(name='刷取超时收尾', timeout_seconds=60)
    def wait_result_timeout(self) -> OperationRoundResult:
        self._error_node = '刷取超时收尾'
        screen = self.last_screenshot
        if self._area_present(screen, '快速刷取结果弹窗', '按钮-关闭刷取结果'):
            # 刷完了、只是比等结果的超时慢
            self._account_round(screen)
            return self.round_success(status=_STATUS_ACCOUNTED)
        if self._area_present(screen, '快速刷取弹窗', '标题-快速刷取弹窗'):
            self.close_popup('快速刷取弹窗', '标题-快速刷取弹窗', '按钮-取消')
            self.save_screenshot(prefix='刷取超时收尾')
            return self.round_fail('确认后一直没有结果')
        self._timeout_wait_rounds += 1
        if self._timeout_wait_rounds >= _TIMEOUT_TAIL_ROUNDS:
            self.save_screenshot(prefix='刷取超时收尾')
            log.warning('券刷: 超时收尾,这个刷取轮设了 %d 次,没记上账',
                        self._round_sweep_times)
            return self.round_fail('刷取结果不明')
        return self.round_wait(wait=5)

    @node_from(from_name='等结果', status=_STATUS_ACCOUNTED)
    @node_from(from_name='刷取超时收尾', status=_STATUS_ACCOUNTED)
    @operation_node(name='再来一次或关闭', timeout_seconds=30)
    def again_or_close(self) -> OperationRoundResult:
        self._error_node = '再来一次或关闭'
        screen = self.last_screenshot
        tickets_left = self._tickets_read - self.times * self._sweep_per_ticket
        if self.max_times - self.times >= 1 and tickets_left >= self._sweep_per_ticket:
            # 每个刷取轮至少刷 1 次,刷取轮数天然不超过剩余次数 ÷ 每轮上限向上取整,多留 2 次余量
            round_limit = math.ceil((self.max_times - self.times) / self._max_sweep) + 2
            if self._sweep_round_count >= round_limit:
                return self.round_success(status=self.STATUS_FINISHED, data=self._finished_data())
            if self._area_present(screen, '快速刷取弹窗', '标题-快速刷取弹窗'):
                self._sweep_round_count += 1
                return self.round_success(status=_STATUS_SWEEP_AGAIN)
            if not self._again_btn_clicked:
                # 点过就记,这一轮没点中也不重复点,靠等待轮次计数兜底
                self.round_by_find_and_click_area(
                    screen=screen, screen_name='快速刷取结果弹窗', area_name='按钮-再来一次', pre_delay=0.3)
                self._again_btn_clicked = True
            self._again_wait_rounds += 1
            if self._again_wait_rounds >= 4:
                self.save_screenshot(prefix='再来一次或关闭')
                return self.round_fail('再来一次没反应')
            return self.round_wait(wait=1)
        if not self._area_present(screen, '快速刷取结果弹窗', '标题-快速刷取弹窗'):
            # 成功证据只看结果弹窗自己的标志,不看「挑战按钮」
            return self.round_success(status=self.STATUS_FINISHED, data=self._finished_data())
        if not self._again_btn_clicked:
            # 点过就记,这一轮没点中也不重复点,靠等待轮次计数兜底
            self.round_by_find_and_click_area(
                screen=screen, screen_name='快速刷取结果弹窗', area_name='按钮-关闭刷取结果', pre_delay=0.3)
            self._again_btn_clicked = True
        self._again_wait_rounds += 1
        if self._again_wait_rounds >= 4:
            self.save_screenshot(prefix='再来一次或关闭')
            return self.round_fail('关闭后没回到面板')
        return self.round_wait(wait=1.5)

    def _account_round(self, screen: MatLike) -> None:
        """按这个刷取轮自己设的次数记账并清「再来一次或关闭」的标记。

        结果弹窗到现在没实机见过,它的读数只做交叉核对、不进账。
        """
        n = self._round_sweep_times
        if self._on_sweep_success is not None:
            self._on_sweep_success(n, n * self.unit_power, n * self._sweep_per_ticket)
        self.times += n
        log.info('券刷: 本轮 %d 次,累计 %d 次', n, self.times)
        result_times = self._read_result_times(screen)
        if result_times is None:
            log.info('券刷: 结果弹窗的次数读不到,按设的 %d 次记账', n)
        elif result_times != n:
            self.save_screenshot(prefix='等结果')
            log.info('券刷: 结果弹窗显示 %d 次,按设的 %d 次记账', result_times, n)
        self._again_btn_clicked = False
        self._again_wait_rounds = 0

    def _area_present(self, screen: MatLike, screen_name: str, area_name: str) -> bool:
        return screen_utils.find_area(ctx=self.ctx, screen=screen,
                                      screen_name=screen_name, area_name=area_name) == FindAreaResultEnum.TRUE

    def _read_times(self, screen: MatLike) -> int | None:
        """读「快速刷取弹窗」的「读区-刷取次数」;读不出数字返回 None。"""
        return self._read_number(screen, '快速刷取弹窗', '读区-刷取次数')

    def _read_result_times(self, screen: MatLike) -> int | None:
        """读「快速刷取结果弹窗」的「读区-刷取次数结果」;读不出数字返回 None。"""
        return self._read_number(screen, '快速刷取结果弹窗', '读区-刷取次数结果')

    def _read_number(self, screen: MatLike, screen_name: str, area_name: str) -> int | None:
        area = self.ctx.screen_loader.get_area(screen_name, area_name)
        if area is None:
            return None
        results = self.ctx.ocr_service.get_ocr_result_list(image=screen, rect=area.pc_rect, crop_first=True)
        for r in results:
            m = re.search(r'\d+', str(r.data or ''))
            if m:
                return int(m.group())
        return None

    def _read_cost_line(self, screen: MatLike) -> tuple[int, int] | None:
        """读「读区-消耗行」,按 x 从左到右取数字:最后一个是券总数,其余相加是开拓力总数;
        数字少于两个(含整行被读成一个词)返回 None。
        """
        area = self.ctx.screen_loader.get_area('快速刷取弹窗', '读区-消耗行')
        if area is None:
            return None
        results = self.ctx.ocr_service.get_ocr_result_list(image=screen, rect=area.pc_rect, crop_first=True)
        nums: list[tuple[int, int]] = []
        for r in results:
            text = str(r.data or '').replace('消耗', '')
            for m in re.finditer(r'\d+', text):
                nums.append((int(r.x), int(m.group())))
        if len(nums) < 2:
            return None
        nums.sort(key=lambda item: item[0])
        tickets_total = nums[-1][1]
        power_total = sum(num for _x, num in nums[:-1])
        return power_total, tickets_total

    def _click_minus(self, times: int) -> None:
        """点「按钮-刷取次数减」times 次,间隔 0.4 秒等滑条动画。"""
        area = self.ctx.screen_loader.get_area('快速刷取弹窗', '按钮-刷取次数减')
        if area is None:
            return
        for _ in range(times):
            self.ctx.controller.click(area.center)
            time.sleep(0.4)

    def _early_data(self) -> dict[str, int | None]:
        """提前返回的返回数据:没刷成,times 是 0,tickets_left 是读到的券数。"""
        return {'times': 0, 'tickets_left': self._tickets_read}

    def _finished_data(self) -> dict[str, int | None]:
        tickets_left: int | None = None
        if self._tickets_read is not None:
            tickets_left = self._tickets_read - self.times * self._sweep_per_ticket
        return {'times': self.times, 'tickets_left': tickets_left}
