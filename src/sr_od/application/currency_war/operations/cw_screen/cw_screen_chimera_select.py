"""奇兽花园选择画面 op(事件 overlay 族一画面一文件 = ``cw_screen_*.py``;入口门由主循环身份分发承担)。

形态(node = 1 + 0 + 策略器):观察 node(入口画面判定 → 认一遍 + 上报,经
``observe_chimera_select_screen`` 底层函数,与 MCP ``analyze_screen`` 同源)+ 决策动作 node
(零参决策 ``strategy.decide_chimera_select()`` → 刷新建议 = 画面 op 内置刷新链〔刷新即终结,结束本次访问〕
∨ pick 动作 ``CwActionPickChimeraOp``〔选完即走,结束本次访问〕)。单动作访问形态:两种出口都返回主循环。

守卫(防 bug,非决策——「该不该刷」全在策略侧,流程侧只守画面事实):
- 道具使用面板(``gs.chimera_panel_kind == 'item'``)→ 具名 round_fail「道具使用面板不由 bot 处置」:bot 不拖道具,
  该面板在 bot 局里理论不可达;出现即异常,禁照常选卡确认(那会消耗道具);
- 刷新建议 ∧ 画面无刷新区(``gs.chimera_refresh_left`` None 或 ≤ 0)→ AssertionError(策略器 bug);
- 候选空 → round_fail 零盲发交回。

本屏 sim 分支 = 不适用(sim 无此画面段,同盛会之星口径)。
"""
from __future__ import annotations

import time

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickChimeraParam,
    CwActionRefreshChimeraParam,
)
from sr_od.application.currency_war.obs.cw_chimera_select_obs import (
    CHIMERA_SELECT_SCREEN,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_chimera_select_observer import (
    ChimeraSelectObservation,
    observe_chimera_select_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

#: 刷新点击后的固定等待(候选卡换牌动画;零判效)。
REFRESH_SETTLE_WAIT_S: float = 1.5
#: 选卡确认后结束访问的等待(面板关闭动画)。
PICK_DONE_WAIT_S: float = 2.0


class CwScreenChimeraSelect(CwOperation):
    """奇兽花园选择面板(招聘面板):观察上报 → decide_chimera_select 选奇美拉 + 确认(或刷新即终结)。
    起点:货币战争-备战-奇兽花园选择画面;终点:选卡确认或刷新已发出,结束访问返回主循环。

    道具使用面板不由本 op 处置(观察 node 具名 fail 交回,零点击)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-奇兽花园选择')
        # 观察载体(观察 node 产物,决策动作 node 消费;决策输入与门槛判定只取本载体或 game state 槽)。
        self._obs: ChimeraSelectObservation | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口画面判定 → 认一遍 + 上报(唯一读屏点)。

        不在本画面 → round_fail(入口门由主循环身份分发承担,这里是 op 自己的前置检查);
        载体失败(候选空/道具面板)→ round_fail 零盲发交回。
        """
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(
            screen, screen_name_list=[CHIMERA_SELECT_SCREEN])
        if name != CHIMERA_SELECT_SCREEN:
            return self.round_fail(
                f'[cw-chimera] 不在奇兽花园选择画面(识别={name!r}),不处置')
        obs = cw_sim_ports.sim_or_live_observation(
            CHIMERA_SELECT_SCREEN, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> ChimeraSelectObservation | OperationRoundResult:
        """live 观察读链:底层函数认一遍 + 上报,再做两道守卫(候选空 / 道具面板)。"""
        _match = self.ctx.cw_match
        _gs = getattr(_match, 'gs', None)
        if _match is None or _gs is None:
            # 画面 op 不支持局外单独调用:缺上下文沿正常链路在此失败即预期,禁回填防御分支。
            raise AssertionError('[cw-chimera] 缺对局上下文(画面 op 不支持局外单独调用)')
        obs = observe_chimera_select_screen(
            self.ctx, self.last_screenshot, session=_match.session)
        if obs.candidates_unread:
            return self.round_fail(
                f'[cw-chimera] 未读到候选奇美拉(零盲发,交回重观察): panel_kind='
                f'{obs.payload.panel_kind} title={obs.reading.title!r}')
        if _gs.chimera_panel_kind.value == 'item':
            # bot 不拖道具;道具面板在 bot 局里理论不可达,出现即异常,禁照常选卡确认(会消耗道具)。
            return self.round_fail(
                f'[cw-chimera] 道具使用面板不由 bot 处置(零点击交回): title='
                f'{obs.reading.title!r}')
        return obs

    @node_from(from_name='观察')
    @operation_node(name='决策动作')
    def act(self) -> OperationRoundResult:
        """零参决策 → 刷新(终结)∨ pick 动作 op(终结);词表外/None = 具名 round_fail。"""
        _match = self.ctx.cw_match
        _gs = _match.gs
        decision = _match.strategy.decide_chimera_select()
        if isinstance(decision, CwActionRefreshChimeraParam):
            # 守卫:流程侧只守「画面上有刷新区」这一事实;不满足 = 策略器 bug。
            left = _gs.chimera_refresh_left.value
            assert left is not None and left > 0, (
                f'[cw-chimera] 刷新建议但画面无刷新区(策略器 bug): refresh_left='
                f'{left!r} reason={decision.reason!r}')
            pt = area_center(self.ctx, '按钮-刷新', CHIMERA_SELECT_SCREEN)
            assert pt is not None, '[cw-chimera] 画面档缺「按钮-刷新」area'
            log.info(f'[cw-chimera] 刷新候选: {decision.reason} left={left}')
            safe_click(self, pt, tag='cw-chimera')
            time.sleep(REFRESH_SETTLE_WAIT_S)
            # 刷新即终结:结束本次访问返回主循环重观察(闸 = 剩余次数观察真值,收敛由策略侧节点键保障)。
            return self.round_success(f'奇兽花园候选已刷新(left={left})', wait=REFRESH_SETTLE_WAIT_S)
        if isinstance(decision, CwActionPickChimeraParam):
            opts = _gs.chimera_opts.value or []
            log.info(f'[cw-chimera] candidates={[o.name for o in opts]} pick=idx{decision.idx} '
                     f'{decision.reason}')
            need_select = not _gs.chimera_selected.value
            from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
                action_op_for,
            )
            from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
                OverlayPickExecEnv,
            )
            action_op_for(decision, self.ctx,
                          OverlayPickExecEnv(op=self, need_select=need_select)).execute()
            # 选完即走:结束本次访问返回主循环。
            return self.round_success(f'奇兽花园已选 idx={decision.idx}', wait=PICK_DONE_WAIT_S)
        return self.round_fail(
            f'[cw-chimera] decide_chimera_select 决策无有效输出(词表外/None): {decision!r}')
