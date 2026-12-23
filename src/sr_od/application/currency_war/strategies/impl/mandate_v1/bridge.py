"""cw4 桥:mandate_v1 决策本体(decision 桶纯函数面)。

实现分两层:本模块 = 决策纯函数(``decide_prep_frame`` 三遍编排 + 帧稳定截断,依赖只可依 data/kernel);
注册壳在 ``strategies/mandate_v1_strategy.py``(零逻辑纯注册壳)。
商店线:生产执行侧入口 = ``decide_shop_action``(商店画面 op 单动作循环消费),``decide_shop_screen`` 仅保留给回放/序列测试;换线权威 = 意向状态机。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    Action,
    CwAction,
    CwActionObsParam,
    CwActionSynthesisCancelParam,
    CwActionSynthesisConfirmParam,
)
from sr_od.application.currency_war.strategies.impl.flow import (
    CwFlowStrategy,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
    decision_payload,
    entry,
    session_scope,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    state_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_registry import (
        DecisionV2Registry,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        StrategySession,
    )

# config 在 app 层,decision 桶禁 import,这里用字符串注解;实例由注册桥壳注入。
CurrencyWarConfig = 'CurrencyWarConfig'


def _launch_front_check(gs: GameState) -> CwAction | None:
    """前置动作发出点:出战就绪帧短路三遍编排,非出战就绪复位段旗并返回 None(走正常三遍编排)。
    计划槽非空让位十段扫描;质量推迟帧不发出(分键 ``launch_quality_defer_frames``;评估异常分键
    ``launch_quality_eval_error`` 后照常发出防死锁)。金位命中开店(段旗每出战就绪段至多一次),未命中出战。
    """
    from sr_od.application.currency_war.kernel.cw_economy import (
        gold_of,
        in_launch_spend_zone,
    )
    from sr_od.application.currency_war.kernel.cw_launch_admission import (
        LAUNCH_QUALITY_DEFER_FRAMES_KEY,
        LAUNCH_QUALITY_EVAL_ERROR_KEY,
        readiness_launch_decision,
    )
    from sr_od.application.currency_war.kernel.cw_vocab import (
        CwActionOpenShopParam,
        CwActionStartBattleParam,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
        launch_deploy_pending,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.predicates import (
        line_members,
    )
    _st = state_of(gs)
    _decision = readiness_launch_decision(
        gs, getattr(_st, 'target_comp', None), line_members=line_members,
        deploy_pending_fn=lambda _gs: launch_deploy_pending(gs, _gs))
    if not _decision.get('armed'):
        _st.cw4_launch_spend_visited = False   # 出战就绪段结束,段旗复位
        return None
    if getattr(_st, 'yield_plan', None) is not None:
        # 计划槽非空 → 让位于十段扫描:计划未完成不出战,备战前置步优先于第 1-9 全部步
        # (含开店与出战);计划期打断出战就绪段,段旗复位,计划完成后新段可再访。
        _st.cw4_launch_spend_visited = False
        return None
    _ct = _st.cw4_counters
    _quality = _decision.get('quality')
    if _decision.get('quality_eval_error'):
        if isinstance(_ct, dict):
            _ct[LAUNCH_QUALITY_EVAL_ERROR_KEY] = \
                _ct.get(LAUNCH_QUALITY_EVAL_ERROR_KEY, 0) + 1
    elif isinstance(_quality, dict) and _quality.get('defer_by_quality'):
        if isinstance(_ct, dict):
            _ct[LAUNCH_QUALITY_DEFER_FRAMES_KEY] = \
                _ct.get(LAUNCH_QUALITY_DEFER_FRAMES_KEY, 0) + 1
        return None  # 质量推迟帧:本帧不发出(防死锁)
    if in_launch_spend_zone(gold_of(gs), gs):
        if not _st.cw4_launch_spend_visited:
            _st.cw4_launch_spend_visited = True
            return CwActionOpenShopParam()   # 普通开店形态(受限访问自限,见 flow 受限消费段)
        # 段内已访问:落无条件发出
    return CwActionStartBattleParam()


def launch_restricted_session_active(gs: GameState) -> bool:
    """受限会话门:出战就绪 ∧ 金 >= 利息线(gold == g* 恰落线帧视为受限,与 kernel 预算闸拒域对齐;
    ``in_launch_spend_zone`` 严格 > 与本判定并存)。买断制(cap_resolved = 0)恒 False;每帧现算,
    不读不写段旗/缓存。消费点 = flow ``decide_shop_action`` 受限自限(拒时改发 CloseShop)。
    """
    from sr_od.application.currency_war.kernel.cw_economy import (
        cap_resolved_of_session,
        gold_of,
        saturation_line,
    )
    from sr_od.application.currency_war.kernel.cw_launch_admission import (
        readiness_launch_decision,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
        launch_deploy_pending,
    )
    from sr_od.application.currency_war.strategies.impl.mandate_v1.statefn.predicates import (
        line_members,
    )
    _decision = readiness_launch_decision(
        gs, getattr(state_of(gs), 'target_comp', None), line_members=line_members,
        deploy_pending_fn=lambda _gs: launch_deploy_pending(gs, _gs))
    if not _decision.get('armed'):
        return False
    cap = cap_resolved_of_session(gs)
    if cap <= 0:
        return False   # 买断制不在设计范围内(同 in_launch_spend_zone 口径)
    return gold_of(gs) >= saturation_line(cap)


class MandateV1Strategy(CwFlowStrategy):
    """mandate_v1 新核:三遍化决策序(证明→骨架→EV)+ 单动作循环发出。
    继承 ``CwFlowStrategy``,覆写备战决策与商店线驱动器为 cw4 形态(pick 族用基类缺省实现)。
    """

    _abstract: bool = False   # 覆写 flow 基类的辅助 ABC 位:本类 = 可注册的活策略核
    STRATEGY_ID: str = 'mandate_v1'
    STRATEGY_NAME: str = '新数学框架核(mandate_v1;十段全扫工序)'
    AUTHOR: str = 'OneDragon'
    VERSION: str = '0.1'
    DESCRIPTION: str = ('cw4 新核:备战十段全扫工序(溢出自救→随机态'
                        '重开→消耗品→晶矿→升级→商店会话→部署→装备工具'
                        '→凑息→出战);单动作循环发射(帧稳定截断为决策核'
                        '内发射组织,非流程侧契约)')

    def __init__(self, gs, config,
                 registry: DecisionV2Registry | None = None) -> None:
        """核构造:gs/config/registry 原样透传基类构造,入参即状态容器。"""
        super().__init__(gs, config, registry)

    def decide_prep_screen(self) -> CwAction:
        """备战画面决策(单动作):返回决策核发出序列的首个动作;空序列 → ``CwActionObsParam(scope='outer_loop')``
        返回主循环重新观察(None 路径已停用)。「观察先于决策」前提由画面 op 保证(op 观察先于本调用),
        输入 = 状态容器 game state 直读。
        """
        # 节点边界处理 + 方向签名前置:备战/商店两入口调同一对函数,时序 = 边界 → 签名 → 决策。
        session_scope.handle_node_boundary(self.gs)
        session_scope.refresh_line_if_needed(self.gs)
        # deploy_margin 私有槽入口清:上一 prep 帧写槽后 emit/truncate 抛异常的残留
        # 在此兜底清空,保证非部署帧读到恒空。
        state_of(self.gs).deploy_margin = None
        # 方向重估先于决策(触发 = 帧代次标注)
        self._consume_prep_direction_frame()
        # 前置动作发出点:出战就绪帧短路三遍编排;非出战就绪帧返回 None,编排零变化。
        _launch_action = _launch_front_check(self.gs)
        if _launch_action is not None:
            return _launch_action
        # 预算遥测披露:仅非出战就绪帧到达(出战就绪短路帧不披露);
        # 披露面禁决策消费。
        from sr_od.application.currency_war.strategies.impl.mandate_v1.economy_cycle import (
            disclose_budget,
        )
        # 宿主双槽都传 gs:经 self.state 传递会让下游 game_state_of 解析一次性空状态,禁。
        disclose_budget(self.gs, self.gs, self.registry)
        actions = decide_prep_frame(self.gs, self.config,
                                    registry=self.registry)
        return actions[0] if actions else CwActionObsParam(scope='outer_loop')

    def decide_synthesis_overlay(self) -> CwActionSynthesisConfirmParam | CwActionSynthesisCancelParam:
        """合成确认浮层处置:恒返回确认动作,坐标取状态容器 ``synthesis_overlay`` 的 ``ok_xy``
        ——流程性收尾确认,替玩家点掉他已发起的合成。浮层不在场时被调 = 观察层失约,显式抛错
        (画面 op 只在观察到浮层时才调);本入口不读帧代次,不走备战常规入口内务。
        """
        value = self.gs.synthesis_overlay.value
        assert isinstance(value, dict), (
            f'合成确认浮层不在场时调用了处置入口(synthesis_overlay={value!r})'
            '——观察层失约,画面 op 只应在本次访问观察到浮层时调用')
        cx, cy = value['ok_xy']
        return CwActionSynthesisConfirmParam(cx, cy)

    def decide_shop_action(self) -> Action:
        """商店单动作入口:覆写只做前置内务(节点边界处理 + 方向签名刷新,时序 = 边界 → 签名 → 决策),
        决策本体 = flow 基类现行决策。生产单动作循环与 ``decide_shop_screen`` 驱动器都经本口。
        """
        session_scope.handle_node_boundary(self.gs)
        session_scope.refresh_line_if_needed(self.gs)
        return super().decide_shop_action()

    def decide_shop_screen(self, session: StrategySession | None = None,
                           config: CurrencyWarConfig | None = None) -> list:
        """商店序列兼容驱动器,保留给回放/既有序列测试;生产执行侧已改调 ``decide_shop_action``,
        形参仅为兼容旧调用面。驱动 = 逐帧调单动作核 + 状态容器逻辑态直写推进期望态;
        ``CwActionRefreshShopParam`` 截停序列,``CwActionCloseShopParam`` 收尾不入序列;观察帧缺失 = 抛错。
        """
        from sr_od.application.currency_war.kernel import cw_vocab as cw_state
        from sr_od.application.currency_war.kernel.cw_action_report.buy_card import (
            report_action_buy_card_param,
        )
        from sr_od.application.currency_war.kernel.cw_action_report.level_up import (
            report_action_level_up_param,
        )
        from sr_od.application.currency_war.kernel.cw_action_report.sell_bench import (
            report_action_sell_bench_param,
        )
        from sr_od.application.currency_war.kernel.cw_action_report.sell_deployed import (
            report_action_sell_deployed_param,
        )
        from sr_od.application.currency_war.kernel.cw_game_state import (
            ChannelSig,
            ShopActionExecuted,
        )
        # 驱动器同路:决策读状态容器单例,期望态推进 = 逐动作直调上报函数;
        # 在屏前置 = gs.shop.value 非空,离屏 = 观察层失约抛错。
        gs = self.gs
        if gs.shop.value is None:
            raise ValueError(
                'mandate_v1.decide_shop_screen: 状态容器商店 payload 离屏'
                '(shop=None;黑板契约:商店观察段是唯一写者;'
                'None=观察层失约,禁静默按空态决策)')
        _sig = ChannelSig(family='logic_action', actor='MandateV1Strategy',
                          mode='compute',
                          group_id=f'act:MandateV1Strategy@{gs.write_seq + 1}')
        # 段序号 visit 入口 +1(生产对应位 = 商店画面 op 观察 node):
        # 使上一 visit/上一域残留 token/标志按序号不等失效。
        self.state.cw4_segment_serial += 1
        out: list = []
        for _ in range(512):   # 防御上界:决策循环不收敛 = 策略器 bug 响亮暴露
            a = self.decide_shop_action()
            if isinstance(a, cw_state.CwActionCloseShopParam):
                return out
            out.append(a)
            # 续段 token 写入(驱动器位):采纳并 append = 动作确认执行
            # (终结 op 由消费侧执行后重观察,其执行不触停摆结论输入);
            # 策略器入口读后即清,下一帧据此判定 M2 停摆续段缓存命中。
            self.state.cw4_frame_action_record = (
                type(a).__name__, self.state.cw4_segment_serial)
            if isinstance(a, cw_state.CwActionRefreshShopParam):
                return out      # 终结 op:序列到止(重观察语境)
            # 期望态推进 = 逐动作直调上报(单动作核逐帧恰一动作,击数恒 1)。
            if isinstance(a, cw_state.CwActionBuyCardParam):
                report_action_buy_card_param(gs, a, _sig)
            elif isinstance(a, cw_state.CwActionSellBenchParam):
                report_action_sell_bench_param(gs, a, _sig)
            elif isinstance(a, cw_state.CwActionSellDeployedParam):
                report_action_sell_deployed_param(gs, a, _sig)
            elif isinstance(a, cw_state.CwActionLevelUpParam):
                report_action_level_up_param(
                    gs, a, _sig,
                    executed=ShopActionExecuted(levelup_clicks=1))
        from sr_od.application.currency_war.kernel.cw_game_state import (
            bench_is_full,
            gold_of,
        )
        raise RuntimeError(
            'decide_shop_screen 驱动器 512 帧未收敛(策略器 bug:'
            f'末态 gold={gold_of(gs)} '
            f'bench={bench_is_full(gs)})')

    def decision_payload(self, result: Action | None = None) -> dict:
        """决策遥测载荷(mandate_v1 八键 = 现读 6 + 产物透传 2;键表权威 = skill strategy/strategy-telemetry.md)。
        实现 = ``decision_payload.build_decision_payload`` 纯读投影,零写不改决策行为;异常不自吞,
        基类 wrapper 的降级 {} 兜底是唯一降级通道;``deploy_margin`` 私有槽读后即清(一次性消费,非部署帧恒空)。
        """
        payload = decision_payload.build_decision_payload(
            self.gs, self.registry, result=result)
        st = state_of(self.gs)
        if st.deploy_margin is not None:
            st.deploy_margin = None
        return payload


def decide_prep_frame(session: StrategySession, config: object,
                      *, registry: DecisionV2Registry | None = None,
                      ) -> list[CwAction]:
    """备战决策帧(十段全扫 + 帧稳定截断;纯函数;决策输入 =
    状态容器 game state 直读)。

    截断语境供给:conditional 类名-槽一致性复检消费的 bench 占用槽位集,
    状态容器 kind 口现读派生。
    """
    emitted = entry.emit(session, config, registry=registry)
    # route_tag = 动作发出分支身份,自 Emitted.reason 写入动作自带字段:
    # 策略内部路由键,非放行证据,禁作放行依据;唯一消费位 = mandate.mark_s1_route_check 的 S1 清键枚举。
    # 字段不入 action_key(kw_only + metadata 排除),幂等粒度不变。
    for _e in emitted:
        _e.action.route_tag = _e.reason
    actions = [e.action for e in emitted]
    # 复检语境 = 生成期占用的 1 基物理槽位集(bench slot = 定长 9 槽 1-9,空槽保洞不移位):
    # 取法 = bench_view_slots_of 全槽表逐位 + slot_occupies 谓词,禁用 bench_entries_of 紧缩序下标代替
    # (备战席前部有洞时紧缩下标 ≠ 物理槽号,会错杀合法引用 → 备战环「本帧无动作」活锁)。
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_view_slots_of,
        game_state_of,
        slot_occupies,
    )
    bench_slots = {i for i, s in enumerate(bench_view_slots_of(game_state_of(session)), 1)
                   if s is not None and slot_occupies(s.kind)}
    return entry.truncate_frame_stable(actions, session,
                                       bench_slots=bench_slots)



