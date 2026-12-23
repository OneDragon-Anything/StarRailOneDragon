"""货币战争 主流程驱动核(CwFlowStrategy),提供 mandate_v1 未覆写的域实现:
生命周期(create_session/create_state)、方向节拍内化(_refresh_direction)、
pick 族(各 decide_*)、商店单动作接口 decide_shop_action 与商店序列兼容驱动器 decide_shop_screen 缺省实现。
本类为中间辅助 ABC(_abstract=True,不注册);具现 = mandate_v1.bridge.MandateV1Strategy,
生产注册壳 = strategies/mandate_v1_strategy.py。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel import cw_events
from sr_od.application.currency_war.kernel.cw_comps import get_comp
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    ShopActionExecuted,
    gold_of,
    plane_of,
    round_num_of,
    shop_payload_content_cards,
)
from sr_od.application.currency_war.kernel.cw_intention import (
    IntentionState,
    update_transition_candidates,
)
from sr_od.application.currency_war.kernel.cw_registry import (
    DEFAULT_REGISTRY,
    DecisionV2Registry,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    Action,
    CwActionCloseShopParam,
    CwActionPickBoxCardParam,
    CwActionPickChimeraParam,
    CwActionPickEncounterParam,
    CwActionPickExpertInviteParam,
    CwActionPickInvestEnvParam,
    CwActionPickInvestStrategyParam,
    CwActionPickModuleParam,
    CwActionPickPlannerParam,
    CwActionPickStarTomeParam,
    CwActionPickSupplyParam,
    CwActionRefreshChimeraParam,
    CwActionRefreshInvestCardsParam,
    CwActionRefreshNodeOptionsParam,
    CwActionRefreshSupplyParam,
    CwActionSetDancePartnersParam,
)
from sr_od.application.currency_war.strategies.impl.cw_strategy import (
    CwStrategy,
    StrategySession,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
    chimera_pick,
    dream_dance_pick,
    encounter_pick,
    invest_env,
    invest_strategy,
    machinist_module_pick,
    session_scope,
    supply,
)
from sr_od.application.currency_war.strategies.impl.mandate_v1.mandate_state import (
    StrategyState,
)
from sr_od.application.currency_war.strategies.impl.pick_bias import (
    PICK_BIAS,
)

if TYPE_CHECKING:
    pass

# config 在 app 层,impl 层禁 import,这里用字符串注解;实例由调用方注入。
CurrencyWarConfig = 'CurrencyWarConfig'

class CwFlowStrategy(CwStrategy[StrategyState]):
    """主流程驱动核(生命周期 + 战略层意向 + pick 族 + 备战主流程栈)。
    本核即 mandate_v1 流程核:泛型 _TState 在此绑定为 StrategyState;
    kernel/one_dragon 不 import 本类型。
    """

    STRATEGY_ID: str = ''            # 中间辅助 ABC,不注册(_abstract=True)
    STRATEGY_NAME: str = '主流程驱动核(内部基类)'
    _abstract: bool = True

    def __init__(self, gs, config, registry: DecisionV2Registry | None = None):
        """构造注入(gs/config 归基类);registry 可注入(A/B 两套注册表各跑一分支),缺省 = 标定版。"""
        super().__init__(gs, config)
        self.registry = registry or DEFAULT_REGISTRY

    # ===== 生命周期 =====

    def _create_state(self) -> StrategyState:
        """每局全新创建 StrategyState(本核即 mandate_v1 流程核),live 初值 v3_phase='FORM'。
        sim 直构不经本钩子时相位恒缺省 ''。
        """
        st = StrategyState()
        st.v3_phase = 'FORM'
        return st

    # ===== 镜像族观察写者(mandate_v1 单分支)=====

    def write_shop_mirrors(self, state: GameState,
                           _ms: StrategyState) -> None:
        """逐帧写 v3_b_t 板面目标线支撑计数与 v3_form_ok 板面现读(纯遥测,不进判据)。
        B_t = deployed 中全羁绊 ∩ SYSTEM_LINE_FACTIONS 非空件数(希儿本人单卡计入,bench 囤件不计)。
        v3_form_ok = readiness_form_ok 现读(与出战就绪判据同源);board 未播种的观察帧 form_ok 恒 False,判读以 sim 账本为准。
        """
        from sr_od.application.currency_war.kernel.cw_deploy_logic import (
            board_target_line_weight,
        )
        from sr_od.application.currency_war.kernel.cw_game_state import (
            deployed_rows_of,
        )
        from sr_od.application.currency_war.kernel.cw_launch_admission import (
            readiness_form_ok,
        )
        front, back = deployed_rows_of(state)
        deployed = [d for d in (*front, *back) if d is not None]
        # deployed 空 = 板面真空的事实态,照写 0 不虚构(策略层禁读执行侧簿记,无回退补缺)。
        # 名字列表保留重复件(同名多件各计 1),禁 frozenset 去重。
        dep_names = [(getattr(d, 'char_id', '') or '') for d in deployed]
        _ms.v3_b_t = board_target_line_weight(dep_names)
        from sr_od.application.currency_war.kernel.cw_game_state import (
            plane_of as _plane_of,
        )
        from sr_od.application.currency_war.kernel.cw_game_state import (
            round_num_of as _round_num_of,
        )
        _ms.v3_form_ok = readiness_form_ok(
            state, getattr(_ms, 'target_comp', None))
        _ms.v3_mirror_key = (_plane_of(state), _round_num_of(state))

    # ===== 方向节拍内化 =====

    def _ensure_intention(self, _ms) -> IntentionState:
        """意向状态机惰性就位;view 类帧刷新同样需要 ist 在位,故独立成共用段。"""
        ist = _ms.v3_intention
        if not isinstance(ist, IntentionState):
            ist = _ms.v3_intention = IntentionState()
        return ist

    def _refresh_direction(self, state: GameState,
                           _ms: StrategyState) -> None:
        """方向节拍贵段,每 game-round 恰一次(键守卫):驱动过渡候选机器(计分/候选/成型锁定)。
        过渡机制开闭读终局锁定态:锁定线槽非空即停驱;位面 2 未终局锁定的帧过渡层照常活跃。
        终局线选择不经本段,在 session_scope.refresh_line_if_needed 前置段(两入口先于本段执行)。
        """
        ist = self._ensure_intention(_ms)
        key = (plane_of(state), round_num_of(state))
        if _ms.v3_intention_key != key:
            _ms.v3_intention_key = key
            if getattr(_ms, 'target_comp', None) is None:
                update_transition_candidates(state, ist, st=_ms)
        self._refresh_direction_views(state, _ms)

    def _refresh_direction_views(self, state: GameState,
                                 _ms: StrategyState) -> None:
        """派生视图刷新(便宜段;view 类帧入口只走本段)。
        v3_core_names = 现行方向核心名,经 direction_comp_of 现读,优先级:锁定线 > 终局候选首位 > 过渡锁定条目 > 过渡候选首位。
        target_comp 本段零写,唯一写端 = session_scope.write_line_lock。
        """
        ist = self._ensure_intention(_ms)
        direction = session_scope.direction_comp_of(state)
        _ms.v3_core_names = set(direction.core_chars) if direction else set()
        if ist.last_event and ist.last_event not in (
                _ms.v3_last_intention_event,):
            log.info('[cw][d2] 意向 %s mode=transition(%s)',
                     ist.phase, ist.last_event)
        _ms.v3_last_intention_event = ist.last_event

    # ===== 决策入口统一内务:黑板帧代次消费=====

    def _consume_prep_direction_frame(self) -> None:
        """备战黑板帧代次消费(备战入口与 pick 族入口共用):full → 全程刷新,view → 只刷派生视图,none → 读后复位即返回。
        读后即复位 'none'(消费即清,防同帧重复刷新)。刷新失败不阻塞决策(日志哨兵 [cw!])。"""
        cls = self.gs.frame_class_prep
        if cls not in ('full', 'view'):
            return
        self.gs.frame_class_prep = 'none'
        try:
            if cls == 'full':
                self._refresh_direction(self.gs, self.state)
            else:
                self._refresh_direction_views(self.gs, self.state)
        except Exception as e:   # noqa: BLE001  方向刷新失败不阻塞决策(沿用旧向)
            log.warning('[cw!][strategy] 方向刷新异常(沿用旧方向): %s', e)

    def _consume_shop_direction_frame(self) -> None:
        """商店黑板帧代次消费(decide_shop_action 入口):visit 首段 full 帧 → 刷新,续段 none → 保持首段值(仅首段重估)。
        不捕获异常(无守卫):失败面与执行侧首段直调一致。"""
        cls = self.gs.frame_class_shop
        if cls not in ('full', 'view'):
            return
        self.gs.frame_class_shop = 'none'
        if cls == 'full':
            self._refresh_direction(self.gs, self.state)
        else:
            self._refresh_direction_views(self.gs, self.state)

    # ===== pick 族(事件/选卡决策)=====
    # 入口一律零参:候选 = gs payload 槽,离屏(None)抛错,禁静默按空候选决策;
    # 输出恰一个动作,刷新建议与选卡互斥单发。

    #: invest 刷新建议同帧去重键(StrategyState.scratch 键,局级生命周期)。
    _INVEST_ADVICE_MEMO_KEY = 'cw4_flow_invest_advice_key'

    def _require_slot_options(self, slot: object, slot_name: str) -> list:
        """payload 槽候选读口,全部 pick 决策入口共用(prep/shop 决策不经此口):
        候选为 None = 观察层失约,抛错,禁静默按空候选决策。
        任何选卡帧在此失效金位账面(选中即失效实读),刷新建议帧同样适用(保守侧,代价 = 下次实读锚定)。
        """
        from sr_od.application.currency_war.strategies.impl.mandate_v1.criteria import (
            shop_session as _shop_sess,
        )
        _shop_sess.note_pick_frame(self.gs)
        value = getattr(slot, 'value', None)
        if value is None:
            raise ValueError(
                f'decide: payload 槽离屏(None = 观察层失约,'
                f'禁静默按空态决策;槽 = {slot_name})')
        return value

    def decide_invest_strategy(self) -> CwActionPickInvestStrategyParam | CwActionRefreshInvestCardsParam:
        """投资策略 3 选 1(终态零参口;候选 = ``gs.invest_strategy_opts``)。"""
        return self._decide_invest('strategy', self.gs.invest_strategy_opts,
                                   'invest_strategy_opts',
                                   CwActionPickInvestStrategyParam)

    def decide_invest_env(self) -> CwActionPickInvestEnvParam | CwActionRefreshInvestCardsParam:
        """投资环境 3 选 1(终态零参口;候选 = ``gs.invest_env_opts``)。"""
        return self._decide_invest('env', self.gs.invest_env_opts,
                                   'invest_env_opts',
                                   CwActionPickInvestEnvParam)

    def _decide_invest(self, kind: str, slot: object, slot_name: str,
                       pick_param_cls: type) -> CwActionPickInvestStrategyParam | CwActionPickInvestEnvParam | CwActionRefreshInvestCardsParam:
        """投资策略/投资环境共用决策核,kind 分派;意向解析留本层,三参(locked_comp/demoted_endgame/evicted)同源直通策略层。
        投资选卡优先经济、然后终局阵容,不为过渡阵容服务(target_comp 对 invest 不消费)。
        同帧去重 memo(scratch 键 = (kind, 候选元组)):首调发建议,handler 三闸全败回退的重调落选卡并清键。
        """
        options = list(self._require_slot_options(slot, slot_name))
        # 入口内务(:pick 入口入触发面;消费最近一次备战黑板帧)
        self._consume_prep_direction_frame()
        _ist = self._ensure_intention(self.state)
        if kind == 'env':
            return self._decide_invest_env_frame(options, pick_param_cls, _ist)
        return self._decide_invest_strategy_frame(options, pick_param_cls, _ist)

    def _decide_invest_strategy_frame(self, options: list, pick_param_cls: type,
                                      ist: IntentionState,
                                      ) -> CwActionPickInvestStrategyParam | CwActionRefreshInvestCardsParam:
        """投资策略轴决策:判据 = invest_strategy.decide,纯值出口在此包装动作词表。
        建议帧发逐卡刷新建议(slots = 策略层动作集,与选卡互斥单发);重调落选卡走 decide_pick 同一评分基线。"""
        out = invest_strategy.decide(
            options, self.gs,
            locked_comp=ist.locked_comp,
            demoted_endgame=ist.demoted_endgame,
            evicted=frozenset(ist.evicted),
            config=self.config)
        memo_key = ('strategy', tuple(options))
        if isinstance(out, invest_strategy.StrategyRefreshSuggestion):
            if self.state.scratch.get(self._INVEST_ADVICE_MEMO_KEY) == memo_key:
                # 同帧重调(handler 三闸点击全败后回退)= 建议已发过,这里改落选卡并清键;
                # 清键后下次访问恢复首调发建议语义。
                self.state.scratch.pop(self._INVEST_ADVICE_MEMO_KEY, None)
                out = invest_strategy.decide_pick(
                    options, self.gs,
                    locked_comp=ist.locked_comp,
                    demoted_endgame=ist.demoted_endgame,
                    evicted=frozenset(ist.evicted),
                    config=self.config)
            else:
                self.state.scratch[self._INVEST_ADVICE_MEMO_KEY] = memo_key
                return CwActionRefreshInvestCardsParam(slots=tuple(out.slots),
                                                       reason=out.reason)
        # 选卡结果喂 CommitSignals(条件活遥测;建议帧不落此段)。
        self._feed_invest_strategy_signals(options)
        # margin 拷入动作字段:经 decision_payload 钩子按 pick_margin 透传;建议帧不选卡,不经过这里。
        return pick_param_cls(slot=out.slot, reason=out.reason,
                              margin=out.margin)

    def _feed_invest_strategy_signals(self, options: list) -> None:
        """所选帧对各线的通道派生线分加分 → 阵容分贡献(纯遥测,决策面零消费)。
        值 = cw_line_scales 数量级(实证升档 750/定义卡 500/强档 300/中档 150/flex 软档 30),非旧 augment_affinity 的 0..1 亲和权重,勿混读;
        不含词缀/boss 敌情分(另属敌方克制分遥测面)。best-effort:喂入失败不影响决策。"""
        try:
            from sr_od.application.currency_war.kernel.cw_invest_channels import (
                strategy_line_bonuses,
            )
            scores: dict[str, float] = {}
            for opt in options:
                aff = strategy_line_bonuses(opt)
                for comp_name, v in aff.items():
                    scores[comp_name] = max(scores.get(comp_name, 0.0), float(v))
            if scores:
                from sr_od.application.currency_war.kernel.cw_transition import (
                    CommitSignals,
                )
                _cs = self.state.commit_signals
                if _cs is None:
                    _cs = self.state.commit_signals = CommitSignals()
                _cs.add('invest_strategy', scores)
        except Exception:   # noqa: BLE001  信号喂入 best-effort
            pass

    def _decide_invest_env_frame(self, options: list, pick_param_cls: type,
                                 ist: IntentionState,
                                 ) -> CwActionPickInvestEnvParam | CwActionRefreshInvestCardsParam:
        """投资环境轴决策:判据 = invest_env.decide,纯值出口在此包装动作词表。
        环境屏 = 整组重掷(单全局钮):建议帧 slots = 全帧槽位;重调落选卡走 decide_pick 同一评分基线。"""
        out = invest_env.decide(
            options, self.gs,
            locked_comp=ist.locked_comp,
            demoted_endgame=ist.demoted_endgame,
            evicted=frozenset(ist.evicted),
            config=self.config)
        memo_key = ('env', tuple(options))
        if isinstance(out, invest_env.RefreshSuggestion):
            if self.state.scratch.get(self._INVEST_ADVICE_MEMO_KEY) == memo_key:
                # 同帧重调(handler 刷新点击全败后回退)= 建议已发过,这里改落选卡并清键;
                # 清键后下次访问恢复首调发建议语义。
                self.state.scratch.pop(self._INVEST_ADVICE_MEMO_KEY, None)
                out = invest_env.decide_pick(
                    options, self.gs,
                    locked_comp=ist.locked_comp,
                    demoted_endgame=ist.demoted_endgame,
                    evicted=frozenset(ist.evicted),
                    config=self.config)
            else:
                self.state.scratch[self._INVEST_ADVICE_MEMO_KEY] = memo_key
                return CwActionRefreshInvestCardsParam(
                    slots=tuple(range(1, len(options) + 1)), reason=out.reason)
        return pick_param_cls(slot=out.slot, reason=out.reason,
                              margin=out.margin)

    def decide_supply(self) -> CwActionPickSupplyParam | CwActionRefreshSupplyParam:
        """补给选装备/出钻(零参口;候选 = gs.supply payload)。
        判据 = 策略层 supply.decide:三级字典序 钻>终局角色>装备,三级全空才刷,次数闸内嵌 decide。
        locked_comp 套名经 get_comp 解析:空串 = 未锁(None 无告警);解析失败 = None + 告警哨兵。"""
        options = self._require_slot_options(self.gs.supply,
                                             'supply').options
        self._consume_prep_direction_frame()   # 入口内务
        _ist = self._ensure_intention(self.state)
        locked_comp = None
        if _ist.locked_comp:
            locked_comp = get_comp(_ist.locked_comp)
            if locked_comp is None:
                # 注册表漂移:按未锁口径选卡(保守向——漏提权非错提权)
                log.warning('[cw!][supply] locked_comp 解析失败(%s),'
                            '按未锁口径选卡', _ist.locked_comp)
        # config 透传 = 给补给第 2 级虚拟全局评估供随机种子(种子来源 config.strategy_seed)。
        out = supply.decide(options, self.gs, locked_comp,
                            _ist.demoted_endgame, config=self.config)
        if isinstance(out, supply.SupplyRefreshSuggestion):
            return CwActionRefreshSupplyParam(reason=out.reason)
        return CwActionPickSupplyParam(slot=out.slot, reason=out.reason)

    def decide_encounter(self) -> CwActionPickEncounterParam | CwActionRefreshNodeOptionsParam:
        """遭遇选档/分支刷新(零参口;候选 = gs.encounter payload)。判据 = 策略层 encounter_pick.decide。
        刷新次数闸内嵌 decide:读 gs.encounter_refresh_left 剩余次数(None = 未观察 → 不可刷,fail-closed)
        ∧ 每个遭遇节点至多建议一次(StrategyState.encounter_refreshed_nodes 节点键集)。"""
        options = self._require_slot_options(self.gs.encounter,
                                             'encounter').options
        self._consume_prep_direction_frame()   # 入口内务
        out = encounter_pick.decide(options, self.gs, self.state)
        if isinstance(out, encounter_pick.EncounterRefreshSuggestion):
            return CwActionRefreshNodeOptionsParam(reason=out.reason)
        return CwActionPickEncounterParam(slot=out.slot, reason=out.reason)

    def decide_chimera_select(self) -> CwActionPickChimeraParam | CwActionRefreshChimeraParam:
        """奇兽花园招聘面板选奇美拉(零参口;候选 = 状态容器 chimera_opts,名字 = 画面原文不归一)。
        判据 = chimera_pick.decide:档序 专属未持有 > 专属已持有(升星) > 其余 > 经济型 > 道具候选;
        最佳落低档且可刷且本节点未建议过 → 刷新建议(刷新即终结,同节点至多一次)。候选空不可达(画面 op 守卫零盲发)。"""
        options = self._require_slot_options(self.gs.chimera_opts,
                                             'chimera_opts')
        self._consume_prep_direction_frame()   # 入口内务
        out = chimera_pick.decide(options, self.gs, self.state)
        if isinstance(out, chimera_pick.ChimeraRefreshSuggestion):
            return CwActionRefreshChimeraParam(reason=out.reason)
        return CwActionPickChimeraParam(slot=out.slot, reason=out.reason)

    def decide_dream_dance(self) -> CwActionSetDancePartnersParam:
        """梦境交织共舞弹窗选舞伴(零参口;候选 = 状态容器 dream_dance_opts,名字 = 画面原文不归一)。
        判据 = dream_dance_pick.decide:输出位 > 非输出,同档星高优先,注册表查不到落最低档;
        已选满(ready)→ 空选只确认,已选舞伴保留不换人。候选空不可达(画面 op 守卫零盲发)。"""
        options = self._require_slot_options(self.gs.dream_dance_opts,
                                             'dream_dance_opts')
        self._consume_prep_direction_frame()   # 入口内务
        out = dream_dance_pick.decide(options, self.gs)
        return CwActionSetDancePartnersParam(slots=out.slots, reason=out.reason)

    def decide_machinist_module(self) -> CwActionPickModuleParam:
        """机心巧匠改装弹窗选模组(零参口;候选 = 状态容器 machinist_module_opts,名字/效果 = 画面原文不归一)。
        判据 = machinist_module_pick.decide:价格优先(角标漏读视同 0 价),同价取最左。
        目标卡是否已选是画面事实(machinist_module_selected_slot),由画面 op 按 need_select 比,不进策略。候选空不可达。"""
        options = self._require_slot_options(self.gs.machinist_module_opts,
                                             'machinist_module_opts')
        self._consume_prep_direction_frame()   # 入口内务
        out = machinist_module_pick.decide(options, self.gs)
        return CwActionPickModuleParam(slot=out.slot, reason=out.reason)

    def decide_planner(self) -> CwActionPickPlannerParam:
        """银狼策划事件(零参口;候选 = gs.planner_opts),判据委托 cw_events.decide_planner。
        升费卡打分含银狼线/在场判定(state.bench+deployed 的 char_id),target_comp 决定银狼线加成。"""
        options = self._require_slot_options(self.gs.planner_opts,
                                             'planner_opts')
        self._consume_prep_direction_frame()   # 入口内务
        pick = cw_events.decide_planner(
            options, self.gs, session_scope.direction_comp_of(self.gs))
        return CwActionPickPlannerParam(slot=pick.slot, reason=pick.reason)

    def decide_star_tome(self) -> CwActionPickStarTomeParam:
        """星徽秘典四选一(零参口;候选 = gs.star_tome_opts)。
        打分:①target_comp.all_factions 命中 +40(终局线需要的阵营);②board 已有该阵营(板上已有 = 边际价值高,board 计数 ×8);
        ③当前配方框架阵营命中 +15(双轨期过渡配方需要)。无命中 fallback slot=1。"""
        options = self._require_slot_options(self.gs.star_tome_opts,
                                             'star_tome_opts')
        self._consume_prep_direction_frame()   # 入口内务
        if not options:
            return CwActionPickStarTomeParam(slot=1)
        # 过渡层方向阵营 = 过渡层活跃条目(锁定条目/候选)的档 0 键集。
        _fw_facs: set[str] = set()
        from sr_od.application.currency_war.kernel.cw_intention import (
            transition_active_entries,
        )
        for _e in transition_active_entries(self.state):
            _fw_facs |= set(_e.core_faction_reqs)
        _dir_c = session_scope.direction_comp_of(self.gs)
        _tgt_facs: set[str] = set(
            _dir_c.all_factions or []) if _dir_c is not None else set()
        best_i, best_s = 0, -1.0
        for i, name in enumerate(options):
            s = 0.0
            from one_dragon.utils import str_utils
            if name in _tgt_facs:
                s += PICK_BIAS.tome_target_faction
            _board = (self.gs.board.value or {})
            hit = next((b for b, n in _board.items()
                        if n > 0 and str_utils.find_by_lcs(b, name, percent=0.8)), None)
            if hit is not None:
                s += PICK_BIAS.tome_board_hit * _board[hit]
            if name in _fw_facs:
                s += PICK_BIAS.tome_framework_faction
            if s > best_s:
                best_i, best_s = i, s
        return CwActionPickStarTomeParam(slot=best_i + 1)

    def decide_box_card(self) -> CwActionPickBoxCardParam:
        """武装箱/节点弹窗装备卡 4 选 1(零参口;候选 = gs.box_card_names)。打分唯一住共享机器 pick_equipment(kernel/cw_equip_value.py),本壳零打分。
        打分基准 = 意向 locked_comp 两态(get_comp 失败落未锁 + 日志哨兵,保守向)。
        库存账 = 备用 gs.equips 现值(近兑现对数)+ deployed/bench 穿戴账;无信息 fallback slot=1。"""
        names = self._require_slot_options(self.gs.box_card_names,
                                           'box_card_names')
        self._consume_prep_direction_frame()   # 入口内务
        if not names:
            return CwActionPickBoxCardParam(slot=1)
        _ist = self._ensure_intention(self.state)
        locked = _ist.locked_comp
        key_equips: list[str] = []
        if locked:
            comp = get_comp(locked)
            if comp is None:
                # 注册表漂移:按未锁态打分(保守向——漏提权非错提权)
                log.warning('[cw!][box] locked_comp 解析失败(%s),按未锁态打分',
                            locked)
            else:
                key_equips = list(comp.key_equips or ())
        # spare 库存打分源 = gs.equips 现值(镜像已停用)。
        spare = list(self.gs.equips.value or [])
        # 在身装备只从 game state 读(策略禁读执行侧簿记):
        # deployed 成员带 equips,bench 槽位视图成员 = Unit(含 equips 透传)。
        from sr_od.application.currency_war.kernel.cw_game_state import (
            bench_units_of,
            deployed_rows_of,
        )
        _gs_wear = self.gs
        _wf, _wb = deployed_rows_of(_gs_wear)
        worn = [eq
                for _u in (*_wf, *_wb, *bench_units_of(_gs_wear))
                if _u is not None
                for eq in (getattr(_u, 'equips', None) or [])]
        from sr_od.application.currency_war.kernel.cw_equip_value import (
            pick_equipment,
        )
        return CwActionPickBoxCardParam(slot=pick_equipment(
            names, key_equips=tuple(key_equips),
            owned_spare=spare,
            owned_total=spare + worn) + 1)

    # ===== 判据并入 kernel 的新入口(本壳零打分,委托 kernel 同 decide_box_card)=====

    def decide_expert_invite(self) -> CwActionPickExpertInviteParam:
        """专家邀请函选卡(零参口;候选 = gs.expert_invite 弹窗载体:卡羁绊解析 + 板面羁绊计数,写端 = CwScreenExpertInvite)。
        判据 = kernel choose_expert_index 三级语义原样(在场浓度版);slot = 0 表现金为王,1..4 表卡位。
        kernel 判据与 13_pick_family.md E9 在案规格分叉,本入口保持实码行为,不擅自切规格。"""
        payload = self._require_slot_options(self.gs.expert_invite,
                                             'expert_invite')
        self._consume_prep_direction_frame()   # 入口内务
        return CwActionPickExpertInviteParam(slot=cw_events.choose_expert_index(
            list(payload.card_bonds), dict(payload.board)))

    def decide_shop_action(self) -> Action:
        """商店单动作决策接口:输入 = gs 状态容器,输出恰一个动作、永不 None——「无动作可做」由恒可用的 CwActionCloseShopParam 表达。
        观察帧缺失(shop=None)= 观察层失约,抛错;受限会话活跃帧(出战就绪 ∧ 金超利息线)经 kernel launch_arbitration_gate 谓词检,
        拒 = 改发 CwActionCloseShopParam(本动作不执行,不改试次优),受阻计数 launch_arbitrage_gate_blocked 落 cw4_counters。"""
        from sr_od.application.currency_war.strategies.impl.mandate_v1 import (
            shop,
        )
        # 决策输入 = 状态容器单例,不做二次快照;shop 离屏(None)抛错,禁静默按空牌面决策。
        # 开店态 OCR 失读窗:容器沿用上一开店牌面(喂入口失读不写),照旧决策,执行侧核对兜底。
        gs = self.gs
        if gs.shop.value is None:
            raise ValueError(
                'decide_shop_action: 状态容器商店 payload 离屏(shop=None)'
                '(黑板契约容器化:在屏前置 gs.shop.value is not None;'
                'None=观察层失约,禁静默按空态决策)')
        # 未观察门:主账未按屏幕真值锚定(接管/重置/账失效后 heavy 观察未置位)时席面输入不可信,
        # 发恒可用终结 CwActionCloseShopParam 收店,外循环重判落回备战节点,锚定完成后再进店;
        # 店内不做原地重建。判定 = kernel cw_game_state.tracked_unobserved。
        from sr_od.application.currency_war.kernel.cw_game_state import (
            tracked_unobserved,
        )
        if tracked_unobserved(self.gs):
            log.info('[cw][shop] tracked 未观察(待备战 heavy 观察锚定)'
                     '→ CwActionCloseShopParam 交回外循环重判')
            return CwActionCloseShopParam()
        # 入口刷新先于镜像/决策(方向视图 = 本帧语境;内化位点)
        self._consume_shop_direction_frame()
        # v3_b_t 逐帧镜像写者(纯遥测,零行为面;口径与边界见 write_shop_mirrors docstring);
        # 写位 = 决策核入口,生产单动作循环与序列驱动器共同必经点。
        self.write_shop_mirrors(gs, self.state)
        # 决策本体宿主传 gs:state_of(gs) 同源挂接策略器状态;
        # 传 self.state 会让 kernel 侧 game_state_of 解析到一次性空状态容器,禁。
        action = shop.decide_shop_action(gs, gs, self.config,
                                         registry=self.registry)
        # 动作发出帧受限消费·策略侧自限:标记派生与谓词都直调 kernel,零复制;
        # 金读走状态容器读口 gold_of,与 flow 闸同帧同值(决策与检之间零动作)。
        from sr_od.application.currency_war.kernel.cw_launch_arbitrage import (
            KEY_GATE_BLOCKS,
            launch_arbitration_gate,
        )
        from sr_od.application.currency_war.strategies.impl.mandate_v1.bridge import (
            launch_restricted_session_active,
        )
        if not launch_restricted_session_active(gs):
            return action   # 非受限会话帧:现行为逐位不变(零检零遥测)
        _ok, _why = launch_arbitration_gate(action, gold_of(gs), gs)
        if _ok:
            return action
        # 拒 = 消费终止:本动作不执行,改发 CloseShop 收访问,不改试次优动作。
        # 受阻计数按 kernel 常量 KEY_GATE_BLOCKS 计入 cw4_counters。
        _ct = getattr(self.state, 'cw4_counters', None)
        if isinstance(_ct, dict):
            _ct[KEY_GATE_BLOCKS] = _ct.get(KEY_GATE_BLOCKS, 0) + 1
        return CwActionCloseShopParam()

    def decide_shop_screen(self, session: StrategySession | None = None,
                           config: CurrencyWarConfig | None = None
                           ) -> list[Action]:
        """商店序列兼容驱动器(回放/序列测试消费;生产执行侧走单动作循环)。形参 = 兼容宿主,本体不消费。
        逐帧调 decide_shop_action + 逐动作直调上报函数推进期望态;RefreshShop 截停,CloseShop 收尾不入序列;观察帧缺失抛错。
        mandate 特有记账(已买件/段序号/续段 token)在 MandateV1Strategy.decide_shop_screen 覆写。"""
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
        )
        # 驱动器同路:决策读状态容器单例,期望态推进 = 逐动作直调上报函数;
        # 逐域期望态由投影测试钉住(cw_action_report/test_<动作>.py)。
        # 帧缺失 = 状态容器离屏,同型抛错。
        gs = self.gs
        if gs.shop.value is None:
            raise ValueError(
                'decide_shop_screen 驱动器: 状态容器商店 payload 离屏'
                '(shop=None;黑板契约:观察段是唯一写者;None=观察层失约,'
                '禁静默按空态决策)')
        _sig = ChannelSig(family='logic_action', actor='CwFlowStrategy',
                          mode='compute',
                          group_id=f'act:CwFlowStrategy@{gs.write_seq + 1}')

        def _report(a) -> None:
            """逐动作直调上报(离线驱动无落地门);k 判据与生产执行侧 merge_buy_k 同源派生,禁按动作对象预估第二实现。"""
            if isinstance(a, cw_state.CwActionBuyCardParam):
                # 满席才评多买:按状态容器 kind 逐槽占用判满,刻意不走 bench_is_full
                # (其随 BenchView.capacity 走,读数不同);bench 未观察 = 不满 = 单买。
                _k = 1
                from sr_od.application.currency_war.kernel.cw_game_state import (
                    slot_occupies,
                )
                _view = gs.bench.value
                if _view is not None and all(
                        s is not None and slot_occupies(s.kind)
                        for s in _view.slots):
                    from sr_od.application.currency_war.kernel.cw_game_state import (
                        bench_entries_of,
                        deployed_rows_of,
                    )
                    from sr_od.application.currency_war.kernel.cw_merge_simulate import (
                        merge_buy_k,
                    )
                    _front, _back = deployed_rows_of(gs)
                    _card = a.card_of(gs)
                    _k = max(1, merge_buy_k(
                        _card.name, _card.star or 1, bench_entries_of(gs),
                        [d for d in (*_front, *_back) if d is not None],
                        shop_payload_content_cards(gs.shop.value)
                        if gs.shop.value is not None else []))
                report_action_buy_card_param(
                    gs, a, _sig, executed=ShopActionExecuted(bought_count=_k))
            elif isinstance(a, cw_state.CwActionSellBenchParam):
                report_action_sell_bench_param(gs, a, _sig)
            elif isinstance(a, cw_state.CwActionSellDeployedParam):
                report_action_sell_deployed_param(gs, a, _sig)
            elif isinstance(a, cw_state.CwActionLevelUpParam):
                report_action_level_up_param(
                    gs, a, _sig, executed=ShopActionExecuted(levelup_clicks=1))

        out: list[Action] = []
        for _ in range(512):   # 防御上界:决策循环不收敛 = 策略器 bug 响亮暴露
            a = self.decide_shop_action()
            if isinstance(a, cw_state.CwActionCloseShopParam):
                return out
            out.append(a)
            if isinstance(a, cw_state.CwActionRefreshShopParam):
                return out      # 终结 op:序列到止(重观察语境)
            _report(a)
        from sr_od.application.currency_war.kernel.cw_game_state import (
            bench_is_full,
        )
        raise RuntimeError(
            'decide_shop_screen 驱动器 512 帧未收敛(策略器 bug:'
            f'末态 gold={gold_of(gs)} '
            f'bench={bench_is_full(gs)})')



