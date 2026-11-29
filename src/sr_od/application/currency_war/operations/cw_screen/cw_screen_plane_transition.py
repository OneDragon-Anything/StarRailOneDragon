"""货币战争 位面过渡 op。

「点击空白处继续」提示出现即点空白(简报下一步后 / 每个 boss 位面开始时各一次)。
完成 = 提示消失(真转移)结束本次访问循环;提示未现 = 该步不适用(编排壳按步分流)。
识别与点击坐标均走 screen_info(``currency_war_plane_transition``:
提示 text area + 区域-空白点击,cw_loop 实证空白点建档)。

形态(画面 op 两段式:观察 node → 决策动作 node,直继承 SrOperation):
观察 node = 提示门(「提示-点击空白继续」miss 未发 = round_fail 交编排
壳/循环重新分流)+ 调底层函数 ``observe_plane_transition_screen`` 一次读
(``analyze_screen`` 在位面过渡画面上写状态的入口调的也是它,识别单一源;
读法住 ``obs/cw_plane_transition_obs``:节点行读数 → 链值构造;与 kernel
report 的协同契约见该屏 kernel 屏文件)→ 经 ``report_screen_plane_
transition_obs`` 写 ``node_path``/``node_path_baseline``(链防御在
report 内;读+写整体 best-effort 抑制留在观察侧,不阻塞推进)→ obs 挂
实例属性进决策 node。决策动作 node = 落地复查顶部(点空白已发 → 提示
不在 = 过渡完成 → success 结束本次访问(外环通用连续 fail 预算
``cw_loop.py::CwLoop.OP_FAIL_REDISPATCH_LIMIT`` 只认 fail,完成路径必须
success);提示在 = 点击未落地 → 重点)→ 点空白推进 →
round_wait 循环(不烧节点重试预算;不收敛 = 动作 bug 响亮暴露,无防御
上限)。门在观察 node 先行,裁决住决策动作 node 顶部。本屏 sim 分支 =
不适用(sim 无对应画面段),等价判据主支撑 = 实机已登记行为测试 +
sr-od-test 画面 op 测试(test_cw_screen_plane_transition.py)。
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
        # 点空白已发待落地复查标志(零验证形态(用户裁定:动作层不做效果验证,判效归下一帧观察)):落地复查住决策动作
        # node 顶部——提示不在 + 已发 = 过渡完成 → success 结束本次访问;提示在 =
        # 点击未落地 → 重点。
        self._click_pending: bool = False
        # 观察结果(观察 node 产物;链值 None = 行空/读缺,report 诚实缺位)。
        self._obs: CwScreenPlaneTransitionObs | None = None

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """提示门 + 调底层函数一次 → 决策动作。

        门 miss = round_fail 早退交编排壳按步分流(现役首闸同 status;门
        早退不进读链)。门 hit → 调 ``observe_plane_transition_screen``:
        底部全亮行读数构造链值 → ``report_screen_plane_transition_obs`` 写链
        (基线/离场快照;防御逐位在 report 内:chain 缺诚实缺位/非开局且镜像缺
        禁猜跳写/基线幂等门;离场快照链 diff 触发 snapshot=True 随写点同迁;
        有对局上下文就写)→ obs 挂实例属性。读+写整体 best-effort(异常抑制,
        不阻塞点击推进)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, CwScreenPlaneTransition.SCREEN_NAME,
                CwScreenPlaneTransition.PROMPT_AREA, crop_first=False).is_success:
            return self.round_fail('位面过渡提示未出现')
        # 读屏点改道(sim 统一 3.3 金路径生成器批):装了后端 → 生成器产物
        #(链值诚实缺位,经同名 report 落状态容器);否则原读链(底部全亮行
        # 读数构造链值)。
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenPlaneTransition.SCREEN_NAME, self._observe_live)
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenPlaneTransitionObs:
        """live 观察读链:调底层函数 ``observe_plane_transition_screen`` 一次(认一遍 + 链值构造 + 上报),
        返回上报用的载荷。sim 生成器产物不走本链。

        读与写整体 best-effort:底层函数不吞异常,抑制留在这里——读链出错 = 链值缺位
        (载荷链为空、不写),点空白推进照常。"""
        screen = self.last_screenshot
        with contextlib.suppress(Exception):
            return observe_plane_transition_screen(
                self.ctx, screen, session=self._session()).transition
        return CwScreenPlaneTransitionObs(on_screen=True, chain=None, screen=screen)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=8)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 点空白推进 → round_wait。

        落地复查(观察驱动,零验证形态):上轮点空白已发 → 提示不在 =
        过渡完成(提示已消失)→ success 结束本次访问;提示在 = 点击未落地 → 重点。
        循环推进 = round_wait(不烧节点重试预算;不收敛 = 动作 bug 响亮
        暴露,无防御上限)。"""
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
            # sim:本点击是后端点击源(空白点击 → 节点窗口收尾推进),
            # 必须过 click_answer 端口——直连旁路静默跳过 = 状态副本零反应,
            # 过渡屏永驻 → 外循环重派风暴(sim/sim-design.md §6 直连旁路逐点
            # port 检查;动作 op 族「状态副本反应由自上报承接」形态不适用
            # 本屏,推进通道只有点击源)。
            cw_sim_ports.click_answer(
                self, CwScreenPlaneTransition.SCREEN_NAME,
                CwScreenPlaneTransition.BLANK_AREA, None, None)
        time.sleep(1.0)   # click 异步落地 + 过渡翻页动画
        # 机械部分完成即结束本次访问(零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)):提示消失与否由下一轮落地复查(act 顶部)。
        self._click_pending = True
        return self.round_wait('点空白已发,重入观察裁决')
