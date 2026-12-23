"""货币战争 战斗等待 op:接出战之后的战斗/结算窗口——等结算画面 → 结算处理 → 完成判据白名单(备战系/补给/遭遇/投资策略/强敌来袭/位面过渡)任一出现 → 交回主循环分发。
团灭终局链(「前往结算」多页 → 回到大厅)= 第三出口,terminal_lobby 交整局退出。
驻留状态机形态:单 node 内逐轮重判出口判定与分支链(分支序禁重排,分支语义详见 screens/battle_wait.md)——拆两 node 会把出口判定与分支序的轮次耦合切开。
自动战斗检测:①段轮询「我方行动中」待操作帧,两个识别标志连续 ~5s 命中 = 自动未开 → 点「按钮-自动战斗开关」自愈。
SettlementState 跨局状态机由 RunLoop 注入(``__init__(ctx, st, config)``),``node_max_retry_times=400`` 归节点;sim 分支不适用(sim 事实来源为结算产出,非画面段)。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.kernel.cw_obs_core import (
    CW_BLANK_CLICK_RECT,
    PREP_INTRO_OVERLAY_SCREENS,
    PREP_PANEL_SCREENS,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_strategy_session import strategy_state_of
from sr_od.application.currency_war.obs.cw_observation import read_phase_round
from sr_od.application.currency_war.obs.cw_settlement_obs import (
    estimate_node_interest,
    parse_progress_fill_ratio,
    parse_settle_coin_overview,
    parse_settle_interest,
    parse_settlement_progress,
    read_settle_damage_breakdown,
    read_settle_interest_panel,
    read_settlement_frame,
    round_outcome_from_reading,
    settle_page1_progress_sign,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_settlement_observer import (
    report_settlement_frame,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_performance import (
        RoundOutcome,
    )
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


#: 结算完成判据白名单 = 「已回备战系画面」的宽到达判定,面板处置归主循环。
#: 位面简报不在切换链上(仅入场出现一次),不列;备战系也不在表里——判据是框架认出备战家族画面,清单见 :data:`PREP_ARRIVAL_EXTRA_SCREENS`。
#: BOSS简报识别标志 = 阵营徽记模板(OCR 标题误读免疫)。
SETTLE_COMPLETION_ANCHORS: tuple[tuple[str, str], ...] = (
    ('货币战争-补给', '标识-补给阶段'),
    ('货币战争-遭遇节点', '标识-遭遇节点'),
    ('货币战争-投资策略', '标识-请选择投资策略'),
    ('货币战争-BOSS简报', '标识-阵营徽记'),
)
#: 「已回到备战」判据里,备战家族之外还算作到达的画面:压在备战上的奇遇介绍浮层与
#: 三个商店面板(金币商店 / 开拓商店 / 黑市商店)。它们都在备战界面上头,出现 = 战斗
#: 已经结束、备战界面已经回来;面板和浮层的处置归主循环。
PREP_ARRIVAL_EXTRA_SCREENS: tuple[str, ...] = (
    *PREP_INTRO_OVERLAY_SCREENS, *PREP_PANEL_SCREENS)


def hit_settle_completion_anchor(op: CwOperation, screen) -> bool:
    """结算完成判据白名单任一命中(出口判定,非动作验证)。备战系 = 框架认画面(清单 = 备战家族 + :data:`PREP_ARRIVAL_EXTRA_SCREENS`;宽到达判定,面板/浮层处置归主循环)。
    BOSS简报识别标志 = 阵营徽记模板(OCR 误读免疫);「强敌」片段判别为徽记 miss 的兜底(判别见 cw_screen_boss_briefing);位面过渡识别标志每位面开始出现一次,boss 简报帧已排他不误判。
    """
    if op.current_prep_screen(
            screen, extra_screens=PREP_ARRIVAL_EXTRA_SCREENS) is not None:
        return True
    for _scr, _area in SETTLE_COMPLETION_ANCHORS:
        if op.round_by_find_area(screen, _scr, _area,
                                 crop_first=False).is_success:
            return True
    from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing import (
        is_boss_briefing_texts,
        read_ocr_texts,
    )
    _texts = read_ocr_texts(op.ctx, screen)
    if is_boss_briefing_texts(_texts):
        return True   # boss 简报帧(徽记模板识别标志 miss 的形态)→ 完成判定,结束本次访问循环阶段一身份接管
    return op.round_by_ocr(screen, '点击空白处继续',
                           lcs_percent=0.8).is_success


def _write_settlement_observation(session: StrategySession,
                                  obs: RoundOutcome) -> None:
    """结算观察直写(单一写点):session.performance.record(obs);streak/hp/gold/level 的状态容器真值另由结算覆盖写(report_settlement_frame)直写。独立成模块级函数 = 让单测直调生产写点。
    """
    session.performance.record(obs)


@dataclass
class SettlementState:
    """战斗/结算链跨迭代状态机。

    [字段定义] 生命周期 = 每局(handle_init 随 RunLoop 新建),不是每场战斗——页间暂存/防重指纹都是「本局内跨场」语义(残留屏判定/败局页防重按局记忆)。坐标系:
    - last_outcome_hp = outcomes 内存轨迹末条真 hp(summary final_hp 真值源;conf≥0.9 才更新);
    - saw_defeat_settlement = 败局标志:本局见过任一显式败局结算帧;
    - rounds_done = 已完成战斗轮数(新结算帧计数;轮基准点 = 挑战成功结算);
    - settle_page1_progress / settle_page1_settle = 结算页1 三项遥测暂存(页2 记录时合并消费,用后清);
    - settle_p1_ts = 结算页1 面板渲染延迟门计时(SETTLE_PANEL_WAIT_S);
    - last_settle_fp / last_loss_fp = 同屏指纹防重(结算帧计数/败局行防重);
    - auto_off_first_ts = 自动战斗未开检测首见时刻(连续 ~5s 待操作两个识别标志命中才判未开并点击开关;防技能演出相似视觉单帧误判);
    - first_settlement_seen / run_start_ts / is_new_match = relaunch 残留结算屏判据三件(run_start_ts 由 RunLoop handle_init 注入;is_new_match 由 handle_init 按 ``Match.opened_via == 'takeover'`` 注入,值注入语义,字段名不随 Match 侧字段改名);
    - battle_ts = 出战时刻(RunLoop 战斗窗口开窗点注入;op 据此判「战斗进行中合法静止」宽限);
    - saw_settlement = 本窗口已见结算屏(RunLoop 据此关战斗 watch 宽限);
    - settle_stay_rounds = 结算屏一次停留里连续进入结算分支的次数(长按兜底的触发计数,阈值 = ``CwOpSettleConfirm.SETTLE_STAY_LONG_PRESS``;从 0 变 1 的那一次读结算数据,之后只委托点击)。
    """
    last_outcome_hp: int | None = None
    saw_defeat_settlement: bool = False
    rounds_done: int = 0
    settle_page1_progress: int | None = None
    settle_page1_settle: dict = field(default_factory=dict)
    settle_p1_ts: float | None = None
    # 页1 暂存所属战斗窗标记(= 填充时点的 battle_ts;消费时同窗才取用——
    # 跨窗滞留即弃,防上一场页1 暂存污染下一场结算行)
    settle_p1_battle_ts: float | None = None
    last_settle_fp: tuple | None = None
    last_loss_fp: tuple | None = None
    auto_off_first_ts: float | None = None   # 自动未开检测首见时刻(见类头字段表)
    first_settlement_seen: bool = False
    run_start_ts: float = 0.0
    is_new_match: bool = True
    battle_ts: float | None = None
    saw_settlement: bool = False
    # 利息入账一次性标志:最近一次利息入账的 (位面, 轮),入账成功刻写入;同节点重处理与跨路径重放据此零双加(每节点收入恰入账一次)。
    interest_counted_pos: tuple[int, int] | None = None
    # 结算屏一次停留里连续进入结算分支的次数;0 = 不在结算屏停留中。
    # _dispatch_frame 进门现写(结算帧加 1、非结算帧归零);wait() 出口离开时也归零——那条路不经过 _dispatch_frame 的归零点,不归零会把下一场战斗的第一次进入当重入、漏读结算数据。
    # 长按触发后不归零:归零会把长按下一次进入当成一次停留的第一次进入、重读结算数据。
    settle_stay_rounds: int = 0


class CwScreenBattleWait(CwOperation):
    """战斗等待 op:等结算 → 结算处理 → 白名单完成判据 / 团灭终局分叉。
    起点:货币战争-战斗/结算画面;终点:结算完成,回到备战画面(返回主循环)。"""

    #: 结算页1 掉血说明 tooltip 渲染延迟门:面板进页 ~2-4s 才出现;面板 visible 或超时才放行推进(超时兜底覆盖面板整块不出现的胜轮)。
    SETTLE_PANEL_WAIT_S: ClassVar[float] = 4.0
    #: 败局标志次级证据的节点序位下限:(位面,轮) 字典序比较,序位 ≥ 本值(默认局 18 节点的中位)+ 面板负分量,双证据才置位败局标志。
    SETTLE_DEFEAT_LATCH_MIN_POS: ClassVar[tuple[int, int]] = (2, 5)
    #: relaunch 残留结算屏判据宽限。
    RELAUNCH_SETTLE_GRACE_S: ClassVar[float] = 30.0
    #: 出战宽限:战斗进行中合法静止,不进未知帧计数。
    BATTLE_WATCH_GRACE_S: ClassVar[float] = 600.0
    #: 未知帧上限:连续超限 = 留存证据 + 失败交主循环未知画面分支超时兜底;战斗特效长帧期已由 BATTLE_WATCH_GRACE_S 挡在计数外,本值只覆盖「结算后卡死」形态。
    UNKNOWN_BAIL_N: ClassVar[int] = 10
    # 点空白区用 kernel 共享常量 CW_BLANK_CLICK_RECT(跨屏消费,不建档,理由见该常量注释)。

    def __init__(self, ctx: SrContext, st: SettlementState,
                 config: CurrencyWarConfig):
        CwOperation.__init__(self, ctx, op_name='货币战争-战斗等待')
        self._st = st
        self._cw_config = config
        self._unknown_streak: int = 0

    # ===== ①段:等结算画面 =====

    def _in_battle_grace(self, now: float) -> bool:
        """战斗进行中宽限判定:未见过结算屏且出战未超
        宽限 → 合法静止,不进未知帧计数。"""
        return (not self._st.saw_settlement
                and self._st.battle_ts is not None
                and now - self._st.battle_ts < CwScreenBattleWait.BATTLE_WATCH_GRACE_S)

    # ===== ③段:完成判据白名单 =====

    def _hit_completion_anchor(self, screen) -> bool:
        """完成判据白名单任一命中(纯判定;语义详见
        :func:`hit_settle_completion_anchor`)。"""
        return hit_settle_completion_anchor(self, screen)

    def _cw_selection_write(self, session: StrategySession,
                            obs: RoundOutcome, plane: int, round_num: int,
                            node_type: str, *, residual: bool) -> str:
        """结算遥测行写入口(由 _record_round_outcome 调用)。difficulty_node:D_ENC_VARIANT 定案前 None;普战行仅 observation 态非空给值;遭遇行 i 档 = observation、ii 档 = observation/carried(简报值无状态容器入口)。
        encounter_tier = 遭遇行取 chosen_encounter 落点档;残留行(旧局键)不写防跨局污染;返回归因串。"""
        from sr_od.application.currency_war.kernel.cw_encounter_selection import (
            D_ENC_VARIANT,
            record_settlement_row,
        )
        from sr_od.application.currency_war.kernel.cw_game_state import (
            gs_of_ctx,
        )
        gs = gs_of_ctx(None, session)
        _f = gs.enemy_difficulty
        _val, _src = _f.value, _f.source
        diff = None
        tier = None
        if _val is not None and node_type != "遭遇":
            if _src == "observation":
                diff = float(_val)
        elif _val is not None:
            if D_ENC_VARIANT == "i":
                diff = float(_val) if _src == "observation" else None
            elif D_ENC_VARIANT == "ii":
                diff = (float(_val) if _src in ("observation", "carried")
                        else None)
            _chosen = gs.chosen_encounter.value
            if isinstance(_chosen, tuple) and _chosen:
                try:
                    tier = int(_chosen[0])
                except (TypeError, ValueError):
                    tier = None
        return record_settlement_row(gs, obs, plane=plane,
                                     round_num=round_num, node_type=node_type,
                                     difficulty_node=diff,
                                     encounter_tier=tier, residual=residual)

    def _cw_selection_capture(self, session: StrategySession,
                              obs: RoundOutcome, plane: int, round_num: int,
                              node_type: str, *, suppressed: bool = False) -> None:
        """对账落盘 hook 占位:缺省关、零副作用,启用与落盘格式随标定采集协议定。
        数据源 = 写点同位置的 hook 全量落盘序列(含抑制行留痕),不是运行时环形缓冲 dump——环形缓冲旋转会制造假缺行。"""
        return None

    # ===== 结算链遥测 =====

    def _record_round_outcome(self, screen, telemetry_only: bool = False) -> None:
        """结算观测回路:结算屏 → 认一遍 → 拼遥测行 → 观察直写 + 上报状态容器;读画面(``read_settlement_frame``)与写状态容器(``report_settlement_frame``)的代码和 MCP 画面观察器是同一份。
        本回路在识别与上报之间夹着只有 bot 才有的事:遥测、页1 暂存合并、结算后的条件发放。telemetry-only(败局页补录)不写任何一侧。
        """
        if self.ctx.cw_match is None:
            return
        if not telemetry_only:
            self._st.saw_settlement = True   # 见结算屏 → 窗口关
        _st = self._st
        # 残留判定只在这里调一次:_mark_relaunch_residual 首调即置 first_settlement_seen,重复调用会失真;各结算分支共用本值排除残留行。
        _residual = self._mark_relaunch_residual()
        try:
            _session = self.ctx.cw_match.session
            from sr_od.application.currency_war.kernel.cw_game_state import (
                game_state_from_ctx,
            )
            _caps_gs = game_state_from_ctx(self.ctx)
            _round_caps = (_caps_gs.node_seq_by_plane.value
                           if _caps_gs is not None else None)
            _plane, _round = read_phase_round(self.ctx, screen,
                                              round_caps=_round_caps)
            # 认一遍:这一帧的全部读数只读这一次,后面的位面轮次、遥测行、上报都从这一份里取。
            _reading = read_settlement_frame(self.ctx, screen, round_caps=_round_caps)
            _ocr_texts = _reading.ocr_texts
            # plane/轮归属:结算屏头部「X-Y」屏面真值,经单调门覆盖 last-known;读数支持两位数轮次((1,10) 这类行可读)。
            _scr = _reading.plane_round
            if _scr is not None:
                if _residual:
                    log.warning('[cw][bwait] relaunch 残留结算屏:round 按「%s-%s」校正'
                                '(原兜底 P%s-r%s)', _scr[0], _scr[1], _plane, _round)
                    _plane, _round = _scr
                else:
                    # 结算单调门:(位面,轮) 元组字典序比较即时间序,(2,1)>(1,10) 恒成立;读数落后 last-known = 陈旧重放,拒绝覆盖。
                    _t_old = (_plane, _round) if (_plane and _round) else None
                    if _t_old is None or _scr >= _t_old:
                        if (_scr[0], _scr[1]) != (_plane, _round):
                            log.info('[cw-bwait] plane/round 结算屏真值「%s-%s」覆盖 '
                                     'last-known「%s-%s」', _scr[0], _scr[1],
                                     _plane, _round)
                        _plane, _round = _scr
                    else:
                        log.warning('[cw-bwait] 结算屏「%s-%s」落后 last-known「%s-%s」'
                                    '= OCR 假阳 → 单调门拒',
                                    _scr[0], _scr[1], _plane, _round)
            _tc = getattr(strategy_state_of(_session), 'target_comp', None)
            _comp_tag = _tc.name if _tc is not None else '?'
            _is_boss = self.round_by_find_area(
                screen, '货币战争-结算', '标识-首领').is_success
            from sr_od.application.currency_war.kernel.cw_game_state import (
                gs_of_ctx,
                node_kind_of,
            )
            _node = 'boss' if _is_boss else self._normalize_node_type(
                node_kind_of(gs_of_ctx(self.ctx, _session))
                or self._node_type_from_table(_session, _plane, _round)
                or '普通战斗')
            _obs = round_outcome_from_reading(_reading, plane=_plane, round_num=_round,
                                              comp_tag=_comp_tag, node_type=_node)
            if telemetry_only and _obs.killed is not False:
                log.info('[cw-bwait] loss_page 行不落:killed=%s 非显式败局',
                         _obs.killed)
                # 非显式败局的败局页行不入记录(防脏数据),但照发对账 hook 带 suppressed=True 留痕。
                self._cw_selection_capture(_session, _obs, _plane, _round,
                                           _node, suppressed=True)
                return
            # 页1 progress 合并(暂存源 = SettlementState)
            if _obs.progress_delta is None:
                _pg1 = _st.settle_page1_progress
                if _pg1 is not None and _st.settle_p1_battle_ts == _st.battle_ts:
                    _obs.progress_delta = _pg1
                    log.info('[cw-bwait] progress 合并(第一页暂存):%s', _pg1)
                _st.settle_page1_progress = None
            # boss 胜局 killed 真值两路:progress 符号(本处)+ killed 文本(读链 read_settlement_frame 内),都要求从结算画面识别出来。
            # 不做 HP 推断:血量对比在位面交界不可靠,两路同失时 killed 留 None(诚实缺位)。
            if _obs.killed is None and _obs.progress_delta is not None:
                _obs.killed = _obs.progress_delta > 0
                log.info('[cw-bwait] killed 进度符号判定:progress=%s → %s',
                         _obs.progress_delta, _obs.killed)
            # 结算三项遥测页1 暂存合并(同 progress 合并法;暂存值优先于页2 同帧读数);heal_longline 同并入——回血分量只在页1 瞬窗可见。
            _st1 = _st.settle_page1_settle
            if _st1 and _st.settle_p1_battle_ts != _st.battle_ts:
                _st1 = {}   # 异窗滞留即弃(跨场污染排除)
            if _st1:
                for _k in ('progress_fill_ratio', 'damage_base',
                           'damage_unfinished_progress', 'heal_longline'):
                    if _st1.get(_k) is not None:
                        setattr(_obs, _k, _st1[_k])
                if _st1.get('damage_breakdown_visible'):
                    _obs.damage_breakdown_visible = True
            _st.settle_page1_settle = {}
            _st.settle_p1_ts = None
            # 遭遇选档观测写点必须在页1 暂存合并消费之后、观察半直写之前;同场去重合并(键 = plane+round),残留行排除。对账 hook 同点,缺省关。
            self._cw_selection_capture(_session, _obs, _plane, _round, _node)
            self._cw_selection_write(_session, _obs, _plane, _round, _node,
                                     residual=_residual)
            if telemetry_only:
                # 来源 B:败局轮息推算计数,只在 killed is False 的显式败局计;killed=None 不计数(宁缺勿造);「前往结算」补录路径不进本块防双计,同节点重放由 interest_counted_pos 拦。
                # 基座金 = 出战前最后备战帧金观察(战斗期间金库不变,gs.gold 现值即该值;从未观察 = None → 推算 None 不计数),推算走 kernel estimate_node_interest。
                # 独立 try:本刻失败不阻塞外层结算观测。
                if _st.interest_counted_pos != (_plane, _round):
                    try:
                        from sr_od.application.currency_war.kernel.cw_env_grants import (
                            check_env_interest_grants,
                        )
                        from sr_od.application.currency_war.kernel.cw_game_state import (
                            ChannelSig,
                            gs_of_ctx,
                        )
                        _ib_gs = gs_of_ctx(self.ctx, _session)
                        _est = estimate_node_interest(
                            _ib_gs, _ib_gs.gold.value)
                        if _est is not None:
                            _ib_gs.effects.record_interest_earned(int(_est))
                            check_env_interest_grants(
                                _ib_gs,
                                ChannelSig(family='logic_hook',
                                           actor='CwScreenBattleWait',
                                           group_id='battle-wait:env-grant'))
                            _st.interest_counted_pos = (_plane, _round)
                    except Exception as e:  # noqa: BLE001  计数面不阻塞对局
                        log.warning('[cw-bwait] 败局息推算计数失败'
                                    '(不阻塞): %s', e)
            if not telemetry_only:
                _write_settlement_observation(_session, _obs)
                if _obs.hp_confidence >= 0.9:
                    _st.last_outcome_hp = _obs.hp_after
                # 结算屏真值覆盖(hp/gold/streak/level 全可信,直写状态容器);best-effort 失败不阻塞,与推算失配由下一帧观察覆盖纠偏。
                try:
                    from sr_od.application.currency_war.obs.cw_settlement_obs import (
                        read_settle_gold_opt,
                    )
                    _gold = _reading.assets.get('gold')
                    if _gold is None:
                        # 页面 assets 里没读到金币时退定点读右上角金币存量(read_settle_gold_opt);仍失败则本局无金真值覆盖(gold=None)。
                        _gold = read_settle_gold_opt(self.ctx, screen)
                    if _gold is None \
                            and getattr(_obs, 'killed', None) is True:
                        # 胜局结算页必有金币明细面板(economy.md:面板只在胜局结算屏出现),双失败 = 布局漂移,落全帧 token 留证;败局页无面板,读失败是预期,不刷屏。
                        log.warning('[cw-bwait] 结算屏金读失败(token+定点双失败,'
                                    '胜局,本局无金真值覆盖): ocr_tokens=%s',
                                    _ocr_texts)
                    # 结算覆盖写(report_settlement_frame):hp/streak 带方向,gold/level/xp 仅胜局;金/等级/经验缺席(败局页无面板)不写。注记带 battle_done:<节点类型>。
                    from sr_od.application.currency_war.kernel.cw_env_grants import (
                        check_env_dot_grants,
                        check_env_interest_grants,
                        check_env_streak_grants,
                    )
                    from sr_od.application.currency_war.kernel.cw_game_state import (
                        ChannelSig,
                        gs_of_ctx,
                    )
                    _streak_after = getattr(_obs, 'streak', None)
                    # 胜负和进度取遥测行上的(上面按进度符号定过胜负、并过第一页暂存的进度)。
                    report_settlement_frame(
                        gs_of_ctx(self.ctx, _session), _reading,
                        gold=_gold, outcome=_obs,
                        note=f'battle_done:{getattr(_obs, "node_type", None)}')
                    # 环境连胜条件发放:必须在结算真值落账后触发——与覆盖写共享本 try,覆盖写失败(streak 未落账)连检查一并跳过。
                    # 返回值刻意忽略:live 无回调(宝钻 deploy_cap/back_layout 联动由识别器读屏跟踪,逻辑侧禁写),回调仅 sim 侧消费。
                    if _streak_after is not None:
                        check_env_streak_grants(
                            gs_of_ctx(self.ctx, _session),
                            int(_streak_after),
                            ChannelSig(family='logic_hook',
                                       actor='CwScreenBattleWait',
                                       group_id='battle-wait:env-grant'))
                    # 策略卡到级装备效果检查:level 真值恰在此落账,level None(覆盖写端没读到)不调;实机和模拟器两边同链。
                    # 返回值刻意忽略:live 无回调(宝钻 deploy_cap/back_layout/diamond_count 联动由识别器跟踪,逻辑侧禁写),回调仅 sim 侧消费。
                    if _reading.level is not None:
                        from sr_od.application.currency_war.kernel.cw_gain_chain import (
                            check_strategy_level_equip_grants,
                        )
                        check_strategy_level_equip_grants(
                            gs_of_ctx(self.ctx, _session),
                            ChannelSig(family='logic_hook',
                                       actor='CwScreenBattleWait',
                                       group_id='battle-wait:strategy-level-grant'))
                    # 来源 A:胜局结算屏「获得金币总览」面板息行直读入账,计数时点在金真值落账后;同节点重处理由 interest_counted_pos 拦零双加。
                    # 息行缺席(面板在)= 息 0 照常入账;识别标志不在/值失读 = None 该刻不计数(宁缺勿造)。面板只在胜局结算屏出现,「前往结算」补录帧无面板 = 零计数。
                    # 金币总览闭合校验失配只留证不阻塞。
                    _ia_gs = gs_of_ctx(self.ctx, _session)
                    if _st.interest_counted_pos != (_plane, _round):
                        _panel_items = read_settle_interest_panel(
                            self.ctx, screen)
                        _interest = (parse_settle_interest(_panel_items)
                                     if _panel_items else None)
                        if _interest is not None:
                            _ia_gs.effects.record_interest_earned(
                                int(_interest))
                            _ov = parse_settle_coin_overview(_panel_items)
                            if None not in (_ov['overview'], _ov['base'],
                                            _ov['streak']) \
                                    and _ov['overview'] != (_ov['base']
                                                            + _ov['streak']
                                                            + _interest):
                                log.warning(
                                    '[cw-bwait] 金币总览闭合失配(留证不阻塞):'
                                    '总览=%s 基础=%s 连胜=%s 息=%s',
                                    _ov['overview'], _ov['base'],
                                    _ov['streak'], _interest)
                            check_env_interest_grants(
                                _ia_gs,
                                ChannelSig(family='logic_hook',
                                           actor='CwScreenBattleWait',
                                           group_id='battle-wait:env-grant'))
                            _st.interest_counted_pos = (_plane, _round)
                    # 持续伤害条件猜测写:每次战斗结算把「假设获得黑天鹅」随机态垫入备战(幂等守卫防叠写);证实只认备战屏观察,live 无定时保底。
                    # 本窗不计数(进度分支 sim 专用,count_battle 缺省 False);返回值忽略,无回调。
                    check_env_dot_grants(
                        _ia_gs,
                        ChannelSig(family='logic_hook',
                                   actor='CwScreenBattleWait',
                                   group_id='battle-wait:env-grant'))
                except Exception as e:  # noqa: BLE001  观测面不阻塞对局
                    log.warning('[cw-bwait] 结算覆盖写失败(不阻塞): %s', e)
                # 效果账本的战斗结算触发点:on_battle_end 在此提供确定性时点;现役注册表无战斗结算触发条目,行为面只有事件标记,后续新增条目经同一触发点自动生效。
                # best-effort,失败不阻塞结算链。
                try:
                    from sr_od.application.currency_war.kernel.cw_game_state import (
                        gs_of_ctx,
                    )
                    gs_of_ctx(self.ctx, _session).effects.on_battle_end()
                except Exception as e:  # noqa: BLE001  观测面不阻塞对局
                    log.warning('[cw-bwait] effect inventory 结算插入位置失败'
                                '(不阻塞): %s', e)
                # 拷贝仪参与计数结算:逐件推进已登记穿戴单位(前台+后台)的参与计数,达到整除阈值成熟即落 1★ 复制;无拷贝仪穿戴 = 零扫描零行为差。
                # 独立 best-effort try(刻意不与上面结算覆盖写共享异常域),失败不阻塞结算链。
                try:
                    from sr_od.application.currency_war.kernel.cw_effect_inventory import (
                        settle_copy_machine_participation,
                    )
                    from sr_od.application.currency_war.kernel.cw_game_state import (
                        gs_of_ctx,
                    )
                    for _cm in settle_copy_machine_participation(
                            gs_of_ctx(self.ctx, _session),
                            frame=f'p{_plane}-r{_round}'):
                        log.info('[cw-bwait] 拷贝仪成熟入席(equip=%s wearer='
                                 '%s count=%s placed=%s)', _cm.equip,
                                 _cm.wearer, _cm.count, _cm.placed)
                except Exception as e:  # noqa: BLE001  观测面不阻塞对局
                    log.warning('[cw-bwait] 拷贝仪参与结算插入位置失败'
                                '(不阻塞): %s', e)
            log.info('[cw-bwait] 结算观测 plane=%s round=%s hp_after=%s conf=%s '
                     'comp=%s node=%s%s',
                     _plane, _round, _obs.hp_after, _obs.hp_confidence, _comp_tag,
                     _obs.node_type,
                     ' [loss_page telemetry-only]' if telemetry_only else '')
        except Exception as e:  # noqa: BLE001  观测回路失败不阻塞对局
            log.warning('[cw-bwait] 结算观测失败(不阻塞): %s', e)

    def _record_loss_page(self, screen, pre_fp: tuple | None = None) -> None:
        """局终页 → telemetry-only 补一行 outcome + 同屏指纹防重。"""
        try:
            if pre_fp is not None:
                _fp = pre_fp
            else:
                _fp = tuple(sorted((r.data, r.y) for r in
                                   self.ctx.ocr_service.get_ocr_result_list(
                                       image=screen, rect=None, color_range=None,
                                       crop_first=False)))
            if self._st.last_loss_fp == _fp:
                return
            self._st.last_loss_fp = _fp
            self._record_round_outcome(screen, telemetry_only=True)
        except Exception as e:  # noqa: BLE001  补录失败不阻塞对局
            log.warning('[cw-bwait] loss_page 补录失败(不阻塞): %s', e)

    def _defeat_latch_by_secondary(self, pnl: dict) -> None:
        """进度符号漏读帧的败局标志次级证据裁决。"""
        _neg = ((pnl.get('damage_base') is not None and pnl['damage_base'] < 0)
                or (pnl.get('damage_unfinished_progress') is not None
                    and pnl['damage_unfinished_progress'] < 0))
        _pos = None
        _match = self.ctx.cw_match
        _sess = getattr(_match, 'session', None) if _match else None
        # 序位取状态容器的节点读数;节点未观察 = 证据不足,不置败局标志。
        if _sess is not None:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                gs_of_ctx,
            )
            _nd = gs_of_ctx(self.ctx, _sess).node.value
            if _nd is not None:
                _pos = (_nd.plane, _nd.round_num)
        _min_pos = CwScreenBattleWait.SETTLE_DEFEAT_LATCH_MIN_POS
        if _neg and _pos is not None and _pos >= _min_pos:
            self._st.saw_defeat_settlement = True
            log.info('[cw-bwait] 败局一次性标志位次级证据:面板负分量 + 序位%s≥%s → 置一次性标志位',
                     _pos, _min_pos)
        else:
            log.info('[cw-bwait] 败局一次性标志位次级证据不足(负分量=%s, 序位=%s, 门限=%s)→ '
                     '不置一次性标志位留证', _neg, _pos, _min_pos)

    def _mark_relaunch_residual(self) -> bool:
        """relaunch 残留结算屏判据(只标记不改行为)。"""
        _res = (not self._st.first_settlement_seen and self._st.is_new_match
                and time.monotonic() - self._st.run_start_ts
                < CwScreenBattleWait.RELAUNCH_SETTLE_GRACE_S)
        self._st.first_settlement_seen = True
        return _res

    @staticmethod
    def _normalize_node_type(raw: str) -> str:
        """节点类型词汇表统一(裸值原样放行;映射表见函数体)。"""
        _MAP = {'battle': '普通战斗', 'reward': '奖励', 'encounter': '遭遇',
                'supply': '补给', 'boss': 'boss', 'megastar': '巨星',
                '战斗': '普通战斗', '奖励': '奖励', '遭遇': '遭遇',
                '补给': '补给', '首领': 'boss', '巨星': '巨星',
                '普通战斗': '普通战斗', '精英': '精英'}
        return _MAP.get((raw or '').strip(), raw or '普通战斗')

    @staticmethod
    def _node_type_from_table(_session, plane: int | None,
                              round_num: int | None) -> str | None:
        """首节点冷启动兜底:槽序表查节点类型。"""
        try:
            # 宿主 = gs.node_books(内嵌函数无 self → 桥取)。
            from sr_od.application.currency_war.kernel.cw_game_state import (
                game_state_of as _gso_nt,
            )
            _table = _gso_nt(_session).node_books.plane_node_table or []
            _r = int(round_num or 0)
            if _table and 1 <= _r <= len(_table):
                return str(_table[_r - 1])
        except Exception:   # noqa: BLE001  best-effort 兜底
            pass
        return None

    # ===== 主节点(flat 分类;单元作用域预算 = UNKNOWN_BAIL_N)=====

    @operation_node(name='战斗等待', is_start_node=True, node_max_retry_times=400)
    def wait(self) -> OperationRoundResult:
        """驻留轮(出口判定先行,分支链随后;逐轮 round_wait 重判)。"""
        screen = self.last_screenshot
        # ③出口 B:团灭终局链终点 = 回到大厅(「返回货币战争」落点)→ terminal_lobby 交主循环收尾(runs summary/分配器/存档都在主循环做)。
        if self.round_by_find_area(screen, '货币战争-大厅', '标识-玩法名',
                                   crop_first=False).is_success:
            log.info('[cw-bwait] 终局分叉:已回大厅 → terminal_lobby(交整局退出收尾)')
            self._st.settle_stay_rounds = 0
            return self.round_success('terminal_lobby')

        # ③出口 A:完成判据白名单任一命中 → 结束本次访问循环分发
        if self._hit_completion_anchor(screen):
            log.info('[cw-bwait] 完成判据白名单命中 → 交回循环分发')
            self._st.settle_stay_rounds = 0
            return self.round_success('back_to_loop')
        return self._dispatch_frame(screen)

    def _dispatch_frame(self, screen) -> OperationRoundResult:
        """分支链(挑战成功结算/局终页/点空白加速/前往结算链/过场屏/战斗宽限/未知帧)的序位即语义,分支序禁重排;出口判定(终局识别标志/白名单)归 wait() 原位先行。"""
        # ②段:挑战成功结算。一次停留里第一次进入才读结算数据(按钮出现后数据约 1.5s 才渲染完,先等 1.5s 再重截),之后每次进入只委托结算确认 op 点一下。
        # 读段不能重复执行:结算观察记录纯追加、残留屏首见标志只在首调为真、重读会用第二次读数覆盖真值。
        _settle_hit = self.round_by_find_area(
            screen, '货币战争-结算', '按钮-继续挑战').is_success
        self._st.settle_stay_rounds = self._st.settle_stay_rounds + 1 if _settle_hit else 0
        if _settle_hit:
            self._unknown_streak = 0
            if self._st.settle_stay_rounds == 1:
                log.info('[cw-bwait][battle_end] 结算屏首见(战斗结束识别标志)')
                from sr_od.application.currency_war.operations.settle_collect_hooks import (
                    settle_frame_collect,
                )
                # 采集钩子仍抓首见帧(时序价值在动画帧)。
                settle_frame_collect(screen)
                time.sleep(1.5)
                screen = self.screenshot()
                self._record_round_outcome(screen)
                # 新结算帧才计数(点击不生效循环不虚增 rounds_done)
                _fp = tuple(sorted((r.data, r.y) for r in
                                   self.ctx.ocr_service.get_ocr_result_list(
                                       image=screen, rect=None, crop_first=False)))
                if self._st.last_settle_fp != _fp:
                    self._st.rounds_done += 1
                    self._st.last_settle_fp = _fp
                time.sleep(0.2)
            from sr_od.application.currency_war.operations.cw_op.cw_op_settle_confirm import (
                CwOpSettleConfirm,
            )
            _long_press = (self._st.settle_stay_rounds
                           >= CwOpSettleConfirm.SETTLE_STAY_LONG_PRESS)
            if _long_press:
                log.info('[cw-bwait] 结算屏停留 %s 轮(点击未生效)→ 长按兜底推进',
                         self._st.settle_stay_rounds)
            _confirm = CwOpSettleConfirm(self.ctx, long_press=_long_press)
            _res = _confirm.execute()
            if _res.success:
                return self.round_wait(wait=1.0)
            log.warning('[cw!][bwait] 结算确认动作 op 失败:%s → bail 交主循环兜底',
                        _res.status)
            return self.round_fail('结算确认失败,bail 交主循环兜底')

        # ①段:局终页(1f:模板组合门 + 进度符号标志 + 面板延迟门
        # + 页1 三项暂存 + 败局补录 + 翻页/点空白)
        _1f_tpl_hit = (
            self.round_by_find_area(screen, '货币战争-结算-终局', '标识-挑战进度',
                                    crop_first=False).is_success
            and self.round_by_find_area(screen, '货币战争-结算-终局', '标识-挑战结束',
                                        crop_first=False).is_success
            and not self.round_by_find_area(
                screen, '货币战争-结算', '按钮-继续挑战', crop_first=False).is_success)
        _1f_items: list | None = None
        _1f_sign: str | None = None
        if _1f_tpl_hit:
            try:
                _1f_items = self.ctx.ocr_service.get_ocr_result_list(
                    image=screen, rect=None, color_range=None, crop_first=False)
                _1f_sign = settle_page1_progress_sign([r.data for r in _1f_items])
            except Exception as e:  # noqa: BLE001  判定失败按漏读处理(fail-open)
                log.warning('[cw-bwait] 结算页1 进度符号判定失败: %s', e)
                _1f_items = None
        if _1f_tpl_hit and _1f_sign != 'pos':
            self._unknown_streak = 0
            if _1f_sign == 'neg':
                self._st.saw_defeat_settlement = True
            from sr_od.application.currency_war.operations.settle_collect_hooks import (
                settle_frame_collect,
            )
            settle_frame_collect(screen)
            # 面板渲染延迟门(SETTLE_PANEL_WAIT_S;1f 是失败页主通道)
            _pnl = read_settle_damage_breakdown(self.ctx, screen)
            # 点击空白加速 lcs 0.8:拒「点击空白处继续」互串(4/6≈0.67 过默认)
            if (self.round_by_ocr(screen, '点击空白加速',
                                  lcs_percent=0.8).is_success
                    and not _pnl['visible']):
                _now = time.monotonic()
                if self._st.settle_p1_ts is None:
                    self._st.settle_p1_ts = _now
                if _now - self._st.settle_p1_ts < CwScreenBattleWait.SETTLE_PANEL_WAIT_S:
                    return self.round_wait(wait=0.5)
            self._st.settle_p1_ts = None
            if _1f_sign is None:
                self._defeat_latch_by_secondary(_pnl)
            # 页1 三项遥测暂存(填充率后帧覆盖)
            try:
                _on_p1_1f = _1f_items is not None and any(
                    '点击空白加速' in (r.data or '') for r in _1f_items)
                if _1f_items is not None:
                    _pg1f = parse_settlement_progress([r.data for r in _1f_items])
                    if _pg1f is not None:
                        self._st.settle_page1_progress = _pg1f
                    self._st.settle_p1_battle_ts = self._st.battle_ts
                _fr_1f = parse_progress_fill_ratio(screen) if _on_p1_1f else None
                _st_1f = self._st.settle_page1_settle or {}
                for _k, _v in (('damage_base', _pnl['damage_base']),
                               ('damage_unfinished_progress',
                                _pnl['damage_unfinished_progress']),
                               ('heal_longline', _pnl.get('heal_longline'))):
                    if _st_1f.get(_k) is None and _v is not None:
                        _st_1f[_k] = _v
                if _pnl['visible']:
                    _st_1f['damage_breakdown_visible'] = True
                if _fr_1f is not None:
                    _st_1f['progress_fill_ratio'] = _fr_1f
                self._st.settle_page1_settle = _st_1f
            except Exception as e:  # noqa: BLE001  暂存 best-effort
                log.warning('[cw-bwait] 结算页1(1f)三项暂存失败(不阻塞): %s', e)
            _pre_fp = (tuple(sorted((r.data, r.y) for r in _1f_items))
                       if _1f_items is not None else None)
            self._record_loss_page(screen, pre_fp=_pre_fp)
            for _btn in ('前往结算', '下一页', '下一步', '返回货币战争'):
                if self.round_by_ocr(screen, _btn, lcs_percent=0.8).is_success:
                    # 点 OCR 命中位置而非固定点(四按钮位置不同,固定点会落空);本趟 miss = 无点击交下轮重判,pre_delay=0 保持「检测即点」时序。
                    self.round_by_ocr_and_click(screen, _btn, lcs_percent=0.8,
                                                pre_delay=0)
                    self.park_cursor(after_wait=0.1)
                    return self.round_wait(wait=1)
            self.ctx.controller.click(CW_BLANK_CLICK_RECT.center)
            self.park_cursor(after_wait=0.1)
            return self.round_wait(wait=1)

        # ②段:点空白加速(结算页1 动画帧/强敌来袭横幅)。lcs 0.8:拒「点击空白处继续」互串(4/6≈0.67 过默认),容忍 1 字误读(5/6≈0.83)。
        _accel_hit = self.round_by_ocr(screen, '点击空白加速',
                                       lcs_percent=0.8)
        if _accel_hit.is_success:
            self._unknown_streak = 0
            from sr_od.application.currency_war.operations.settle_collect_hooks import (
                settle_frame_collect,
            )
            settle_frame_collect(screen)
            try:
                _texts1 = [r.data for r in self.ctx.ocr_service.get_ocr_result_list(
                    image=screen, rect=None, crop_first=False)]
                # TODO: 这里用 parse_settlement_progress,演出中带负数的帧上识别丢负号,读不到数;
                #  可改调 read_settle_anim_progress_delta(obs/cw_settlement_obs.py,按颜色定负号读得到),一条龙这边还没改用。
                _pg1 = parse_settlement_progress(_texts1)
                if _pg1 is not None:
                    self._st.settle_page1_progress = _pg1
                    self._st.settle_p1_battle_ts = self._st.battle_ts
            except Exception as e:   # noqa: BLE001  暂存 best-effort
                log.warning('[cw-bwait] 结算页1 progress 暂存失败(不阻塞): %s', e)
            _panel_now = None
            try:
                _panel_now = read_settle_damage_breakdown(self.ctx, screen)
                _fr = parse_progress_fill_ratio(screen)
                _stash = self._st.settle_page1_settle or {}
                for _k, _v in (('damage_base', _panel_now['damage_base']),
                               ('damage_unfinished_progress',
                                _panel_now['damage_unfinished_progress']),
                               ('heal_longline', _panel_now.get('heal_longline'))):
                    if _stash.get(_k) is None and _v is not None:
                        _stash[_k] = _v
                if _panel_now['visible']:
                    _stash['damage_breakdown_visible'] = True
                if _fr is not None:
                    _stash['progress_fill_ratio'] = _fr
                self._st.settle_page1_settle = _stash
                self._st.settle_p1_battle_ts = self._st.battle_ts
            except Exception as e:   # noqa: BLE001  暂存 best-effort
                log.warning('[cw-bwait] 结算页1 三项暂存失败(不阻塞): %s', e)
            if _accel_hit.is_success and not (
                    _panel_now is not None and _panel_now['visible']):
                _now = time.monotonic()
                if self._st.settle_p1_ts is None:
                    self._st.settle_p1_ts = _now
                if _now - self._st.settle_p1_ts < CwScreenBattleWait.SETTLE_PANEL_WAIT_S:
                    return self.round_wait(wait=0.5)
            self._st.settle_p1_ts = None
            self.ctx.controller.click(CW_BLANK_CLICK_RECT.center)
            return self.round_wait(wait=0.8)

        # ②段:前往结算链(轮败/位面结束/团灭多页 → 逐页点进;
        # 「前往结算」帧补 outcome 行,「挑战失败」帧 hp=0 补录置位标志)
        for btn in ('前往结算', '下一页', '下一步', '返回货币战争'):
            if self.round_by_ocr(screen, btn, lcs_percent=0.8).is_success:
                self._unknown_streak = 0
                if btn == '前往结算':
                    _fp = tuple(sorted((r.data, r.y) for r in
                                       self.ctx.ocr_service.get_ocr_result_list(
                                           image=screen, rect=None, crop_first=False)))
                    if self._st.last_loss_fp != _fp:
                        self._st.last_loss_fp = _fp
                        self._record_round_outcome(screen)
                if btn == '下一步' and self.round_by_ocr(
                        screen, '挑战失败',
                        lcs_percent=0.8).is_success:
                    # 「挑战失败」4 字词 lcs 0.8:拒失败页「挑战结束」互串(2/4=0.5 恰过默认,会让 hp=0 补录时序错位);1 字误读 miss = 漏一轮下轮重判,有界。
                    self._st.last_outcome_hp = 0
                    self._st.saw_defeat_settlement = True
                    log.info('[cw-bwait] 战败结算屏 → hp=0 补录 outcomes 真值源')
                from sr_od.application.currency_war.operations.settle_collect_hooks import (
                    settle_frame_collect,
                )
                settle_frame_collect(screen)
                self.round_by_ocr_and_click(screen, btn, lcs_percent=0.8,
                                            pre_delay=0)
                self.park_cursor(after_wait=0.1)
                return self.round_wait(wait=1)

        # ①段:战斗/过场屏(总伤害/数据统计)→ 点空白推进。「总伤害」3 字词 lcs 0.8 全等,拒他屏「伤害」词形误命中(误中会白点一下空白)。
        if (self.round_by_ocr(screen, '总伤害', lcs_percent=0.8).is_success
                or self.round_by_find_area(screen, '货币战争-结算', '标识-数据统计').is_success):
            self._unknown_streak = 0
            self.ctx.controller.click(CW_BLANK_CLICK_RECT.center)
            return self.round_wait(wait=1.0)

        # ①段:等待结算画面出现。战斗进行中 = 合法静止(宽限)。
        if self._in_battle_grace(time.monotonic()):
            # 自动战斗检测:「我方行动待操作」两个识别标志(单攻+回复技能按钮)连续 ~5s 命中 = 自动未开,点右上自动战斗开关。
            # 连续计时防单帧误判(技能演出相似视觉);点击而非按键(开关是画面按钮,键盘对窗口焦点敏感);开关动作后 wait=2 覆盖切换生效窗。
            _auto_pending = (
                self.round_by_find_area(
                    screen, '货币战争-战斗', '标识-我方行动待操作',
                    crop_first=False).is_success
                and self.round_by_find_area(
                    screen, '货币战争-战斗', '标识-回复技能',
                    crop_first=False).is_success)
            _now = time.monotonic()
            if _auto_pending:
                if self._st.auto_off_first_ts is None:
                    self._st.auto_off_first_ts = _now
                    log.info('[cw-bwait] 自动战斗疑似未开(我方行动待操作首见)')
                elif _now - self._st.auto_off_first_ts >= 5.0:
                    log.info('[cw-bwait] 连续 %.0fs 我方行动待操作 → 点击自动战斗开关',
                             _now - self._st.auto_off_first_ts)
                    self._st.auto_off_first_ts = None
                    _toggle = area_center(self.ctx, '按钮-自动战斗开关',
                                          '货币战争-战斗')
                    if _toggle is not None:
                        self.ctx.controller.mouse_move(_toggle)
                        self.ctx.controller.click(_toggle)
                    return self.round_wait(wait=2)
            else:
                self._st.auto_off_first_ts = None
            return self.round_wait(wait=2)
        # 宽限外连续未知帧:留存证据后失败交主循环未知画面分支超时兜底(不停机,兜底裁决权在外循环)。
        self._unknown_streak += 1
        if self._unknown_streak >= CwScreenBattleWait.UNKNOWN_BAIL_N:
            try:
                _shot = self.save_screenshot(prefix='battle_wait_bail')
            except Exception:  # noqa: BLE001  留存证据失败不阻塞 bail
                _shot = ''
            log.warning('[cw!][bwait] 连续 %s 轮未识别 → bail 交主循环兜底'
                        '(shot=%s,处理流程归 guards.md §2)',
                        self._unknown_streak, _shot)
            return self.round_fail('战斗等待连续未识别,bail 交主循环兜底')
        return self.round_wait(wait=1.5)
