"""货币战争 位面过渡 op:「点击空白处继续」提示出现即点空白(简报「下一步」后 / 换位面时各一次;位面中途也会出现)。
完成 = 提示消失(真转移)结束本次访问循环;提示未现 = 该步不适用(编排壳按步分流)。
识别与点击坐标均走 screen_info(``currency_war_plane_transition``)。
形态:观察 node = 提示门 + 调底层函数读一次;决策动作 node = 落地复查(顶部)→ 点空白 → round_wait 循环(不烧节点重试预算,不收敛无上限)。
完成路径必须 success:外环连续 fail 预算 ``cw_loop.py::CwLoop.OP_FAIL_REDISPATCH_LIMIT`` 只认 fail。
"""
from __future__ import annotations

import contextlib
import time
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_screen_report.plane_transition import (
    CwScreenPlaneTransitionObs,
)
from sr_od.application.currency_war.obs.cw_plane_transition_obs import (
    A_BLANK,
    A_PROMPT,
    PLANE_TRANSITION_SCREEN,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_plane_transition_observer import (
    observe_plane_transition_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext


class CwScreenPlaneTransition(CwOperation):
    """位面过渡:识别「点击空白处继续」→ 点空白 → 落地复查后结束本次访问(零验证)。
    起点:货币战争-位面过渡画面出现;终点:已点空白推进,画面离开(返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = PLANE_TRANSITION_SCREEN
    PROMPT_AREA: ClassVar[str] = A_PROMPT
    BLANK_AREA: ClassVar[str] = A_BLANK

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-位面过渡')
        # 点空白已发待落地复查标志:动作层不做效果验证,判效归下一帧观察
        # (落地复查在决策动作 node 顶部:提示不在 = 过渡完成,提示在 = 点击未落地 → 重点)
        self._click_pending: bool = False
        # 观察结果(观察 node 产物;链值 None = 位面号读不出 / 一格都没读到,诚实缺位)。
        self._obs: CwScreenPlaneTransitionObs | None = None

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """提示门 + 调底层函数读一次。门 miss(提示未出现)= round_fail 交编排壳按步分流,不进读链。
        门 hit → ``observe_plane_transition_screen`` 读数构造节点序列并写状态容器,obs 挂实例属性。
        读 + 写整体 best-effort:异常抑制,不阻塞点击推进。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, CwScreenPlaneTransition.SCREEN_NAME,
                CwScreenPlaneTransition.PROMPT_AREA, crop_first=False).is_success:
            return self.round_fail('位面过渡提示未出现')
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenPlaneTransition.SCREEN_NAME, self._observe_live)
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenPlaneTransitionObs:
        """live 观察读链:调底层函数 ``observe_plane_transition_screen`` 一次(认一遍 + 链值构造 + 上报),返回上报用的载荷;sim 生成器产物不走本链。
        读与写整体 best-effort:底层函数不吞异常,抑制留在这里——读链出错 = 链值缺位(载荷链为空、不写),点空白推进照常。"""
        screen = self.last_screenshot
        with contextlib.suppress(Exception):
            return observe_plane_transition_screen(
                self.ctx, screen, session=self._session()).transition
        return CwScreenPlaneTransitionObs(on_screen=True, chain=None, screen=screen)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=8)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 点空白推进 → round_wait。
        落地复查:上轮点空白已发 → 提示不在 = 过渡完成 → success 结束本次访问;提示在 = 点击未落地 → 重点。"""
        if self._click_pending:
            self._click_pending = False
            if not self.round_by_find_area(
                    self.last_screenshot, CwScreenPlaneTransition.SCREEN_NAME,
                    CwScreenPlaneTransition.PROMPT_AREA, crop_first=False).is_success:
                log.info('[cw-flow-plane] 过渡完成(重入观察:提示已消失)')
                return self.round_success('位面过渡完成(重入观察裁决)', wait=1.0)
        blank = area_center(self.ctx, CwScreenPlaneTransition.BLANK_AREA,
                            CwScreenPlaneTransition.SCREEN_NAME)
        if blank is None:
            return self.round_fail('位面过渡缺「区域-空白点击」建档')
        log.info('[cw-flow-plane] 过渡提示命中 → 点空白 (%s,%s)', blank.x, blank.y)
        # 防吞点击(mouse_move 先,overlay 族同款)
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(blank)
            self.ctx.controller.click(blank)
        else:
            # sim:这个空白点击是本屏唯一的推进通道,必须走 click_answer 端口;
            # 直连点击会静默跳过——状态副本零反应、过渡屏永驻,触发外循环重派。
            cw_sim_ports.click_answer(
                self, CwScreenPlaneTransition.SCREEN_NAME,
                CwScreenPlaneTransition.BLANK_AREA, None, None)
        time.sleep(1.0)   # click 异步落地 + 过渡翻页动画
        self._click_pending = True
        return self.round_wait('点空白已发,重入观察裁决')
