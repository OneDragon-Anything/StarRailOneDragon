"""货币战争 等待 1-1 备战 op:投资环境确认后进 1-1,开局补给动画长且无结束标志,轮询等框架认出备战画面。
主判据 = current_prep_screen;固定 ~10s(ONE_ONE_MAX_WAIT_S)仅作超时兜底:一直认不出 = 异常,存图留证 fail 交循环。
不给备战循环加「现在是 1-1」特殊状态参数。
观察 node = 就绪 / 超时两早退:认出 → obs 装载 + 占位 report(本屏零状态容器写点,match/gs 缺席跳过)→ success;未认出且未超时 → round_wait 轮询(wait 语义不吃重试预算)。
决策动作 node = 零动作返回节点,备战就绪即 success 返回主循环。
"""
import time

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import PREP_INTRO_OVERLAY_SCREENS
from sr_od.application.currency_war.kernel.cw_screen_report.wait_one_one import (
    CwScreenWaitOneOneObs,
    report_screen_wait_one_one_obs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_flow_const import (
    ONE_ONE_MAX_WAIT_S,
    ONE_ONE_POLL_INTERVAL_S,
)
from sr_od.context.sr_context import SrContext


def _monotonic() -> float:
    """可测时钟(模块级单点:测试换假时钟验超时,生产等价 time.monotonic)。"""
    return time.monotonic()


class CwScreenWaitOneOne(CwOperation):
    """等待 1-1 备战就绪:轮询到框架认出备战画面;超上界保留证据 fail 交循环。
    起点:货币战争对局内(1-1 开局过渡态);终点:货币战争-备战画面(框架认出)。"""

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-等待1-1备战')
        self._first_seen_ts: float | None = None   # 首见非就绪帧的时钟起点(超时兜底基)
        # 观察结果(观察 node 产物;备战画面认出轮装载)。
        self._obs: CwScreenWaitOneOneObs | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """备战画面认出 / 超时两早退判定:认出 → obs 装载 + 占位 report(match/gs 缺席跳过)→ success 进决策动作 node;
        超时 → 存图留证 + round_fail;未认出且未超时 → round_wait 轮询(wait 不吃重试预算)。
        轮询轮与超时轮不装载 obs(画面判定外零读屏)。"""
        screen = self.last_screenshot
        if self.current_prep_screen(
                screen, extra_screens=PREP_INTRO_OVERLAY_SCREENS) is not None:
            log.info('[cw-flow-wait11] 备战画面认出(1-1 备战就绪)')
            obs = CwScreenWaitOneOneObs(on_screen=True, screen=screen)
            _match = getattr(self.ctx, 'cw_match', None)
            _gs = getattr(_match, 'gs', None) if _match is not None else None
            if _gs is not None:
                report_screen_wait_one_one_obs(_gs, obs)
            self._obs = obs
            # wait=1.0 对齐轮询间隔(ONE_ONE_POLL_INTERVAL_S),覆盖认出备战画面到备战 UI 稳定的残段
            return self.round_success(wait=1.0)
        now = _monotonic()
        if self._first_seen_ts is None:
            self._first_seen_ts = now
        if now - self._first_seen_ts >= ONE_ONE_MAX_WAIT_S:
            self.save_screenshot(prefix='wait_one_one_timeout')   # 保留证据交循环
            log.warning('[cw-flow-wait11] 等待超时(%.0fs 未认出备战画面),留证交循环',
                        ONE_ONE_MAX_WAIT_S)
            return self.round_fail('等待 1-1 备战超时(未认出备战画面,已留证)')
        return self.round_wait(wait=ONE_ONE_POLL_INTERVAL_S)

    @node_from(from_name='观察')
    @operation_node(name='决策动作')
    def act(self) -> OperationRoundResult:
        """零动作返回节点:纯等待型无推进动作,备战就绪即 success 返回主循环。"""
        return self.round_success('1-1 备战就绪')
