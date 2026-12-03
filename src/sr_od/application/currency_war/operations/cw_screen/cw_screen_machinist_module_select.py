"""机心巧匠改装弹窗画面 op(事件 overlay 族一画面一文件 = ``cw_screen_*.py``;
入口门由主循环身份分发承担)。

形态(node = 1 + 0 + 策略器):观察 node(入口画面判定 → 认一遍 + 上报,经
``observe_machinist_module_screen`` 底层函数,与 MCP ``analyze_screen`` 同源)+
决策动作 node(零参决策 ``strategy.decide_machinist_module()`` → 选模组动作
``CwActionPickModuleOp``〔单选确认即走,结束本次访问〕)。单动作访问形态:
一种出口返回主循环。

守卫(防 bug,非决策——「选哪张」全在策略侧,流程侧只守画面事实):
- 候选空 → round_fail「未读到候选模组」零盲发;
- 帧自相矛盾(描边说选了 ∧ 红条说没选 / 详情钮多于候选)→ round_fail 带矛盾码
  零点击——两边都不可信时盲点可能反选,宁可重观察;持续矛盾走到
  ``OP_FAIL_REDISPATCH_LIMIT`` 停机留证,好过在弹窗里反复 toggle。

「目标卡是否已是选中卡」的比对(``need_select``)在流程侧按观察事实比,不进策略:
已是选中卡就只确认(点已选卡是否取消未实证,不赌);已选 A、策略要 B = 点 B 再确认,
两种单选语义下都安全。

本屏 sim 分支 = 不适用:后端不呈现本画面(``cw_sim_obs_gen.py`` 覆盖面不含它),本读点在
sim 局不可达;若被调到,observe 无生成器 = 显式报错(fail loud 兜底),不写静默分支。
"""
from __future__ import annotations

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickModuleParam,
)
from sr_od.application.currency_war.obs.cw_machinist_module_obs import (
    MACHINIST_MODULE_SCREEN,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_machinist_module_observer import (
    MachinistModuleObservation,
    observe_machinist_module_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

#: 选模组确认后结束访问的等待(弹窗关闭动画)。初版拍定值,待实机复核。
PICK_DONE_WAIT_S: float = 2.0


class CwScreenMachinistModuleSelect(CwOperation):
    """机心巧匠改装弹窗(强制模态:无关闭钮,未选红条在场、确认不可点):
    观察上报 → decide_machinist_module 选 1 个模组并确认。
    起点:货币战争-备战-机心巧匠改装画面;终点:确认已发出,结束访问返回主循环。

    重弹继承帧(已选且策略选同卡)只点确认,零卡点击(策略层 confirm-only)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-机心巧匠改装')
        # 观察载体(观察 node 产物,决策动作 node 消费;决策输入与门槛判定只取本载体或 game state 槽)。
        self._obs: MachinistModuleObservation | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口画面判定 → 认一遍 + 上报(唯一读屏点)。

        不在本画面 → round_fail(入口门由主循环身份分发承担,这里是 op 自己的前置检查);
        载体失败(候选空/帧矛盾)→ round_fail 零盲发交回。
        """
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(
            screen, screen_name_list=[MACHINIST_MODULE_SCREEN])
        if name != MACHINIST_MODULE_SCREEN:
            return self.round_fail(
                f'[cw-machinist] 不在机心巧匠改装画面(识别={name!r}),不处置')
        obs = cw_sim_ports.sim_or_live_observation(
            MACHINIST_MODULE_SCREEN, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> MachinistModuleObservation | OperationRoundResult:
        """live 观察读链:底层函数认一遍 + 上报,再做两道守卫(候选空/帧矛盾)。"""
        _match = self.ctx.cw_match
        _gs = getattr(_match, 'gs', None)
        if _match is None or _gs is None:
            # 画面 op 不支持局外单独调用:缺上下文沿正常链路在此失败即预期,禁回填防御分支。
            raise AssertionError('[cw-machinist] 缺对局上下文(画面 op 不支持局外单独调用)')
        obs = observe_machinist_module_screen(
            self.ctx, self.last_screenshot, session=_match.session)
        if obs.candidates_unread:
            return self.round_fail(
                '[cw-machinist] 未读到候选模组(零盲发,交回重观察): '
                f'ready={obs.reading.ready} detail_count={obs.reading.detail_count} '
                f'border_orphan={obs.reading.border_orphan}')
        contradiction = obs.reading.contradiction
        if contradiction:
            # 帧自相矛盾不下点击:两边都不可信时盲点可能反选,零点击交回重观察。
            return self.round_fail(
                f'[cw-machinist] 帧自相矛盾(零点击交回): {contradiction} '
                f'selected={obs.reading.selected_slot} ready={obs.reading.ready}')
        return obs

    @node_from(from_name='观察')
    @operation_node(name='决策动作')
    def act(self) -> OperationRoundResult:
        """零参决策 → 选模组动作 op(终结,结束本次访问);词表外/None = 具名 round_fail。"""
        _match = self.ctx.cw_match
        _gs = _match.gs
        reading = self._obs.reading
        decision = _match.strategy.decide_machinist_module()
        if not isinstance(decision, CwActionPickModuleParam):
            return self.round_fail(
                f'[cw-machinist] decide_machinist_module 决策无有效输出(词表外/None): '
                f'{decision!r}')
        # 守卫断言(防 bug,非决策):决策槽位越界 = 策略器 bug。
        opts = _gs.machinist_module_opts.value or []
        assert 1 <= decision.slot <= len(opts), (
            f'[cw-machinist] decision.slot 越界 machinist_module_opts 槽(策略器 bug): '
            f'slot={decision.slot} len={len(opts)}')
        # 目标卡是否已是选中卡是画面事实(观察上报),不是决策:已是选中卡就只确认
        # (点已选卡是否取消未实证,不赌);已选另一张 = 点目标卡再确认(换选)。
        need_select = _gs.machinist_module_selected_slot.value != decision.slot
        log.info(f'[cw-machinist] candidates='
                 f'{[(o.name, o.cost) for o in opts]} '
                 f'selected_slot={_gs.machinist_module_selected_slot.value} '
                 f'ready={reading.ready} detail_count={reading.detail_count} '
                 f'pick=slot{decision.slot} {decision.reason}')
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        action_op_for(decision, self.ctx,
                      OverlayPickExecEnv(op=self, need_select=need_select)).execute()
        # 单选确认即走:结束本次访问返回主循环。
        return self.round_success(
            f'改装已选定并确认 slot={decision.slot}', wait=PICK_DONE_WAIT_S)
