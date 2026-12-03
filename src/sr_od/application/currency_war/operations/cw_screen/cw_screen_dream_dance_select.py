"""梦境交织共舞弹窗画面 op(事件 overlay 族一画面一文件 = ``cw_screen_*.py``;
入口门由主循环身份分发承担)。

形态(node = 1 + 0 + 策略器):观察 node(入口画面判定 → 认一遍 + 上报,经
``observe_dream_dance_screen`` 底层函数,与 MCP ``analyze_screen`` 同源)+ 决策动作 node
(零参决策 ``strategy.decide_dream_dance()`` → 选舞伴动作 ``CwActionSetDancePartnersOp``
〔选满即走,结束本次访问〕)。单动作访问形态:一种出口返回主循环。

守卫(防 bug,非决策——「选谁」全在策略侧,流程侧只守画面事实):
- 候选空 → round_fail「未读到候选舞伴」零盲发;
- 帧自相矛盾(标记 ≥2 ∧ 红条在场)→ round_fail 带矛盾码零点击——两边都不可信时盲点可能
  反选,宁可重观察;持续矛盾走到 ``OP_FAIL_REDISPATCH_LIMIT`` 停机留证,好过在弹窗里反复
  toggle;
- ``(not ready) ∧ len(candidates) < 2`` → round_fail「候选不足 2 名,选不满」(机制上
  不可达——弹窗要求选 2 名;出现即异常,留证交回)。

决策动作 node 断言(策略器 bug 即 AssertionError):ready 为真时 slots 必须为空(已选满还
点卡);ready 为假时 ``len(slots) + selected_count == 2``(少了确认点不动,多了无意义)。

本屏 sim 分支 = 不适用:后端不呈现本画面(``cw_sim_obs_gen.py`` 覆盖面不含它),本读点在
sim 局不可达;若被调到,observe 无生成器 = 显式报错(fail loud 兜底),不写静默分支。
"""
from __future__ import annotations

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionSetDancePartnersParam,
)
from sr_od.application.currency_war.obs.cw_dream_dance_obs import (
    DREAM_DANCE_SCREEN,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_dream_dance_observer import (
    DreamDanceObservation,
    observe_dream_dance_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

#: 选舞伴确认后结束访问的等待(弹窗关闭动画)。
PICK_DONE_WAIT_S: float = 2.0


class CwScreenDreamInterweaveSelect(CwOperation):
    """梦境交织共舞弹窗(强制模态,无关闭钮):观察上报 → decide_dream_dance 选满 2 名舞伴并确认。
    起点:货币战争-备战-梦境交织共舞画面;终点:确认已发出,结束访问返回主循环。

    重弹继承帧(已选满)只点确认,零卡点击(策略层 confirm-only)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-梦境交织共舞')
        # 观察载体(观察 node 产物,决策动作 node 消费;决策输入与门槛判定只取本载体或 game state 槽)。
        self._obs: DreamDanceObservation | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口画面判定 → 认一遍 + 上报(唯一读屏点)。

        不在本画面 → round_fail(入口门由主循环身份分发承担,这里是 op 自己的前置检查);
        载体失败(候选空/帧矛盾/候选不足)→ round_fail 零盲发交回。
        """
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(
            screen, screen_name_list=[DREAM_DANCE_SCREEN])
        if name != DREAM_DANCE_SCREEN:
            return self.round_fail(
                f'[cw-dream] 不在梦境交织共舞画面(识别={name!r}),不处置')
        obs = cw_sim_ports.sim_or_live_observation(
            DREAM_DANCE_SCREEN, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> DreamDanceObservation | OperationRoundResult:
        """live 观察读链:底层函数认一遍 + 上报,再做三道守卫(候选空/帧矛盾/候选不足)。"""
        _match = self.ctx.cw_match
        _gs = getattr(_match, 'gs', None)
        if _match is None or _gs is None:
            # 画面 op 不支持局外单独调用:缺上下文沿正常链路在此失败即预期,禁回填防御分支。
            raise AssertionError('[cw-dream] 缺对局上下文(画面 op 不支持局外单独调用)')
        obs = observe_dream_dance_screen(
            self.ctx, self.last_screenshot, session=_match.session)
        if obs.candidates_unread:
            return self.round_fail(
                '[cw-dream] 未读到候选舞伴(零盲发,交回重观察): '
                f'ready={obs.reading.ready} detail_count={obs.reading.detail_count} '
                f'orphan_marks={obs.reading.orphan_marks}')
        contradiction = obs.reading.contradiction
        if contradiction:
            # 帧自相矛盾不下点击:两边都不可信时盲点可能反选,零点击交回重观察。
            return self.round_fail(
                f'[cw-dream] 帧自相矛盾(零点击交回): {contradiction} '
                f'selected={obs.reading.selected_count} ready={obs.reading.ready}')
        if (not obs.reading.ready) and len(obs.reading.candidates) < 2:
            # 弹窗要求选 2 名,候选不足 = 机制上不可达的异常帧,留证交回。
            return self.round_fail(
                f'[cw-dream] 候选不足 2 名,选不满(零点击交回): '
                f'candidates={len(obs.reading.candidates)}')
        return obs

    @node_from(from_name='观察')
    @operation_node(name='决策动作')
    def act(self) -> OperationRoundResult:
        """零参决策 → 选舞伴动作 op(终结,结束本次访问);词表外/None = 具名 round_fail。"""
        _match = self.ctx.cw_match
        _gs = _match.gs
        reading = self._obs.reading
        decision = _match.strategy.decide_dream_dance()
        if not isinstance(decision, CwActionSetDancePartnersParam):
            return self.round_fail(
                f'[cw-dream] decide_dream_dance 决策无有效输出(词表外/None): {decision!r}')
        # 守卫断言(防 bug,非决策):已选满还点卡 / 补选数与选满要求对不上 = 策略器 bug。
        if reading.ready:
            assert not decision.slots, (
                f'[cw-dream] 已选满还发卡点击(策略器 bug): slots={decision.slots}')
        else:
            assert len(decision.slots) + reading.selected_count == 2, (
                f'[cw-dream] 补选数 + 已选数 != 2(策略器 bug): '
                f'slots={decision.slots} selected={reading.selected_count}')
        opts = _gs.dream_dance_opts.value or []
        # len(candidates) 与 detail_count 的差值是幻影候选(名字带混入杂散 ≥2 汉字片段)的
        # 唯一现场线索,没有结构性守卫(名字读到而详情漏读是合法形态),靠日志判读。
        selected_list = [i for i, c in enumerate(reading.candidates, 1) if c.selected]
        log.info(f'[cw-dream] candidates={[(o.name, o.selected) for o in opts]} '
                 f'selected={selected_list} '
                 f'ready={reading.ready} detail_count={reading.detail_count} '
                 f'pick={list(decision.slots)} {decision.reason}')
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        action_op_for(decision, self.ctx,
                      OverlayPickExecEnv(op=self, need_select=False)).execute()
        # 选满即走:结束本次访问返回主循环。
        return self.round_success(
            f'舞伴已选定并确认 slots={list(decision.slots)}', wait=PICK_DONE_WAIT_S)
