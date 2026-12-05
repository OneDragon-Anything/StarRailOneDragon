"""货币战争商店画面 op(两 node 形态)。观察 node 每访问恰一次、唯一读屏点:兜底建核(独立单跑)
→ 入口观察(读 + 未识别卡停机闸,= _shop_entry_read)→ obs 镜像 → 段首簿记。
决策动作 node = round_wait 单动作循环,循环内零读屏:决策 → 守卫 → 注册表派发 execute →
簿记;非终结 round_wait,终结(RefreshShop/CloseShop)round_success 返回主循环。
出参交接:失败判定 = 轮结果 is_success;执行账 = 实例 ledger(run 完成后有效);生产调用点节点函数直驱,不经框架 execute 循环。
"""

import contextlib
import time
from typing import TYPE_CHECKING, Any

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import (
    OperationRoundResult,
)
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.kernel.cw_game_state import (
    bench_entries_of,
    game_state_of,
    tracked_unobserved,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SHOP_SCREEN_NAME,
    area_center,
    shop_card_click_points,
)
from sr_od.application.currency_war.kernel.cw_screen_report.shop import (
    CwScreenShopObs,
)
from sr_od.application.currency_war.kernel.cw_strategy_session import (
    strategy_state_of,
)
from sr_od.application.currency_war.obs.cw_observation import (
    PHASE_PREP_SHOP_OPEN,
    GameStateReadReceipt,
    read_game_state,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.decision_frame_hooks import (
    save_decision_frame,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    # 仅注解用;运行时走函数内 lazy import,保持画面 op → 动作 op 单向惰性依赖。
    from sr_od.application.currency_war.kernel.cw_comps import Comp
    from sr_od.application.currency_war.kernel.cw_vocab import (
        Action,
        CwActionBuyCardParam,
        CwActionCloseShopParam,
        CwActionLevelUpParam,
        CwActionRefreshShopParam,
        CwActionSellBenchParam,
    )
    from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
        ShopVisitLedger,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        CurrencyWarMatch,
    )


def _shop_entry_read(op: SrOperation, match: 'CurrencyWarMatch',
                     ) -> tuple[GameStateReadReceipt | None, Any,
                                OperationRoundResult | None]:
    """商店入口观察读半部(读 + 未识别卡停机闸两段):单次读零防抖(开店转场帧读缺交决策前置门
    响亮失败,禁重读等待);读链终判仍含 unknown 槽 = stop_running 截图留证 + round_fail。
    Returns:正常 (入口回执,入口帧,None);停机闸命中 (None,None,round_fail),调用方照此收工。
    """
    _entry_shot = op.screenshot()
    _entry = read_game_state(op.ctx, _entry_shot,
                             phase=PHASE_PREP_SHOP_OPEN,
                             screen_name=SHOP_SCREEN_NAME)   # 开店动作期
    _unk = [i + 1 for i, s in enumerate(_entry.shop)
            if getattr(s, 'kind', '') == 'unknown']
    if _unk:
        log.warning('[cw!] [shop] 未识别卡槽%s(读链终判)→ 停机留证待建档',
                    _unk)
        _rc = getattr(op.ctx, 'run_context', None)
        if _rc is not None:
            _rc.stop_running(reason='hook:shop_unknown_card',
                             save_screenshot=True)
        return (None, None, op.round_fail(
            status=f'shop 未识别卡槽{_unk},停机留证'))
    return _entry, _entry_shot, None


def _form_progress(comp: 'Comp', session) -> float:
    """fp 遥测 helper(调用方保证阵容非 None):从 session 状态容器单例现读(入口观察帧已在段顶合成进去)。"""
    from sr_od.application.currency_war.kernel.cw_comps import form_progress
    return form_progress(comp, game_state_of(session))


# 「购买经验」按钮(= 买经验升等级)screen_info area 名;中心运行时读(area_center)
BUY_EXP_AREA: str = '备战标识-购买经验'


def _fmt_action(a: 'Action') -> str:
    """单 Action → 紧凑日志串(调试/复盘读 plan 用)。"""
    from sr_od.application.currency_war.kernel.cw_vocab import (
        CwActionBuyCardParam,
        CwActionLevelUpParam,
        CwActionRefreshShopParam,
        CwActionSellBenchParam,
    )
    if isinstance(a, CwActionBuyCardParam):
        return f'Buy(slot{a.slot})'   # 牌名看回执载荷(执行后槽已清,这里不读牌)
    if isinstance(a, CwActionLevelUpParam):
        return f'LvUp({a.cost})'
    if isinstance(a, CwActionRefreshShopParam):
        return 'Refresh'
    if isinstance(a, CwActionSellBenchParam):
        return f'Sell(bench{a.slot})'
    return type(a).__name__


def apply_action_outcome(
        action: 'CwActionBuyCardParam | CwActionRefreshShopParam | CwActionSellBenchParam | CwActionLevelUpParam | CwActionCloseShopParam',
        _ok: bool, _cur: 'GameStateReadReceipt',
        match: 'CurrencyWarMatch', ledger: 'ShopVisitLedger',
        visit_actions: list) -> None:
    """执行结果落地门:未落地(_ok=False,如执行侧检出购买未生效)⇒ 不动任何账、不写逻辑态。
    本门保留面 = 卖出 route-tag 泄漏暴露(其余计数已并入各动作 op 自上报)。
    ``_cur`` = 入口观察回执(visit 内 plane/round 恒定)。
    """
    visit_actions.append(action)


def accrue_release_spent(match: 'CurrencyWarMatch',
                         action: 'CwActionBuyCardParam | CwActionRefreshShopParam | CwActionSellBenchParam | CwActionLevelUpParam | CwActionCloseShopParam',
                         ok: bool) -> None:
    """v3_release_spent 记账,只计刷新实花(买牌/升级计入「义务实花」口径未证明,混入会虚高)。
    仅当披露面键戳 == 当前 (plane, round)(mandate_v1 本轮 prep 已装配)才累计,防
    「spent>0 而预算三字段=None」的混合行;在 apply_action_outcome 之后调用。
    """
    from sr_od.application.currency_war.kernel.cw_vocab import (
        CwActionRefreshShopParam,
    )
    if not ok or not isinstance(action, CwActionRefreshShopParam):
        return
    from sr_od.application.currency_war.kernel.cw_game_state import (
        plane_of,
        round_num_of,
    )
    _gs_ar = game_state_of(match.session)
    st = strategy_state_of(match.session)
    key = (int(plane_of(_gs_ar)), int(round_num_of(_gs_ar)))
    if getattr(st, 'v3_disclosure_key', None) != key:
        return
    st.v3_release_spent += max(0, int(getattr(action, 'cost', 0) or 0))


# ===== 未观察商店访问:跳过留痕与连续跳过熔断( ④)=====

#: 连续「未观察跳过」熔断上限(对局级,载体 = strategy_state.cw4_counters)。
#: K=2:连续两次跳过 = 两轮完整备战观察均未锚定,非单帧瞬时;继续静默循环 = 无界重试,禁。
SHOP_UNOBSERVED_SKIP_LIMIT: int = 2

#: 连续跳过计数的载体键(cw4_counters):_note_shop_skip_unobserved 递增,
#: 访问完成出口复位,熔断谓词消费。
CW4_KEY_SHOP_SKIP_UNOBSERVED_STREAK = 'shop_skipped_unobserved_streak'


def _note_shop_skip_unobserved(op: SrOperation,
                               match: Any) -> OperationRoundResult | None:
    """未观察态商店访问跳过的留痕与熔断:每次跳过计数 +1(warning 留痕),达 SHOP_UNOBSERVED_SKIP_LIMIT
    = round_fail 交兜底链,禁无限静默重试;载体缺席 = 只留日志不计数不熔断。
    Returns:None = 留痕完成照常收工;OperationRoundResult = 熔断停机支,调用方以 (round_fail, None) 收工。
    """
    _ct = getattr(strategy_state_of(match.session), 'cw4_counters', None)
    _streak = 0
    if isinstance(_ct, dict):
        _streak = _ct.get(CW4_KEY_SHOP_SKIP_UNOBSERVED_STREAK, 0) + 1
        _ct[CW4_KEY_SHOP_SKIP_UNOBSERVED_STREAK] = _streak
    log.warning('[cw!][shop] tracked 未观察 → 商店访问跳过(策略关店,'
                '连续 %s/%s)', _streak, SHOP_UNOBSERVED_SKIP_LIMIT)
    if isinstance(_ct, dict) and _streak >= SHOP_UNOBSERVED_SKIP_LIMIT:
        with contextlib.suppress(Exception):
            op.save_screenshot(prefix='shop_skip_unobserved_stop')
        log.error('[cw!] 未观察商店访问连续 %s 次(上限 %s)→ 锚定失败'
                  '显式出口,round_fail 交兜底链', _streak,
                  SHOP_UNOBSERVED_SKIP_LIMIT)
        return op.round_fail(
            f'未观察商店访问连续跳过 {_streak}/{SHOP_UNOBSERVED_SKIP_LIMIT}'
            f'(锚定失败,交兜底链)')
    return None


class CwScreenShop(CwOperation):
    """货币战争商店画面 op(两 node 规范形态)。
    起点:货币战争-商店画面;终点:商店决策循环至终结动作(离开商店,返回主循环)。
    生产两路(外循环转交 ``visit_open_shop``、``run_operation`` 单跑)构造本类并节点函数直驱
    (观察 node 恰一次 → 决策动作 node round_wait 循环至终结)。出参交接:实例暴露
    :attr:`ledger`(访问执行账,run 完成后有效);失败判定 = 轮结果 ``is_success``。
    观察 node(每访问恰一次,唯一读屏点)= 兜底建核(独立单跑)→ 点击点位/升级钮/刷新钮
    screen_info 锚定(缺失 = 建档漂移显式 round_fail,禁兜底坐标静默点击)→ settle + park +
    入口观察(:func:`_shop_entry_read`,读 + 未识别卡停机闸两段,单次读零防抖)→ obs 镜像 →
    段首簿记(段序号 +1 / 帧代次 ``frame_class_shop = 'full'`` / 店开帧预算披露覆写 /
    本访问已买件清零 / 状态行日志 / ``save_decision_frame('shop_entry')``)。
    决策动作 node = round_wait 单动作循环(循环内零读屏):决策(异常留存证据后上抛)→
    (CloseShop 且 tracked 未观察 → 留痕/熔断,留痕后照常执行)→ proposal 守卫 →
    注册表解析 + ``ShopExecEnv`` 组装 + execute(CloseShop = 真点击)→ 簿记 →
    非终结 round_wait;终结 round_success 返回主循环(回执 detail = 执行账汇总串)。
    刷新无次数上限(无限刷新环 = 策略实现 bug,框架不兜底)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-商店')
        from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
            ShopVisitLedger,
        )
        # 访问执行账(run 完成后调用方读本属性;失败路径由外层薄壳映射为 None,成败以轮结果 is_success 判定)。
        self.ledger = ShopVisitLedger()
        # 观察 node 产物,决策动作 node 消费:_obs = 入口观察结果;_entry = 入口回执位。
        # sim 改道后两载同为 CwScreenShopObs(逐字段同源镜像)。
        self._obs: CwScreenShopObs | None = None
        self._entry: GameStateReadReceipt | CwScreenShopObs | None = None
        self._config: Any = None
        self._click_pts: list = []
        self._level_btn: Any = None
        self._refresh_btn: Any = None
        self._visit_actions: list = []

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """①兜底建核(独立单跑)②area 锚定 ③入口观察(单次读+停机闸)
        ④obs 镜像 ⑤段首簿记(每访问恰一次)。"""
        config = CurrencyWarConfig(self.ctx.current_instance_idx)
        match = getattr(self.ctx, 'cw_match', None)
        if match is None:
            # 防御:独立 run_operation 无对局态 → 兜底建核,必须走生产建立漏斗 establish_new_match,
            # 不能裸构造(裸构造差 rng 种子/布局未知态计数复位/遥测 run_id_provider 三处);
            # 先弃置残留状态容器再建(局外不复用,每次独立 run_operation 新建)。
            from sr_od.application.currency_war.strategies.impl.cw_strategy import (
                discard_stale_match_container,
            )
            from sr_od.application.currency_war.strategies.impl.cw_strategy_manager import (
                establish_new_match,
            )
            discard_stale_match_container(self.ctx, 'buy_cards_defensive_rebuild')
            establish_new_match(self.ctx, config, 'takeover')
            match = self.ctx.cw_match
        self._config = config
        self._click_pts = shop_card_click_points(self.ctx)
        if len(self._click_pts) < 5:
            # 商店牌行定长 5 槽,不存在少于 5 槽的合法形态;shop_card_click_points 对缺失槽静默缩短列表,
            # 不逐槽复查就按位取点会点错槽,故 fail fast 收缺失 area 名报告失败交修档。
            _miss_cards = [f'商店牌-{i}' for i in range(1, 6)
                           if area_center(self.ctx, f'商店牌-{i}',
                                          SHOP_SCREEN_NAME) is None]
            return self.round_fail(
                f'area 缺失:{",".join(_miss_cards)}({SHOP_SCREEN_NAME}),'
                f'禁兜底点击')
        self._level_btn = area_center(self.ctx, BUY_EXP_AREA,
                                      screen_name=SHOP_SCREEN_NAME)
        if self._level_btn is None:
            return self.round_fail(
                f'area 缺失:{BUY_EXP_AREA}({SHOP_SCREEN_NAME}),禁兜底点击')
        self._refresh_btn = area_center(self.ctx, '按钮-刷新', SHOP_SCREEN_NAME)
        if self._refresh_btn is None:
            return self.round_fail(
                f'area 缺失:按钮-刷新({SHOP_SCREEN_NAME}),禁兜底点击')
        # 等 board 面板稳定 + 停放光标后再读入口帧。
        time.sleep(0.3)
        self.park_cursor(after_wait=0.1)
        # ---- 入口观察(本 op 唯一读屏点)----
        # 装了 sim 后端 → 生成器产物(经同名 report 落状态容器);否则 live 读链(读漏斗 + 停机闸)。
        obs = cw_sim_ports.sim_or_live_observation(
            SHOP_SCREEN_NAME, lambda: self._entry_read_live(match))
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        self._entry = obs
        # 免费刷新次数的观察写入在入口观察漏斗 shop-open 段(刷新钮三态),本 op 零额外调用;
        # 段序号 +1(visit 开始):上一 visit/备战残留的续段 token、结论标志按序号不等自动失效
        # (跨 visit 伪命中封死);状态对象缺席 = 跳过置位。
        _st_seg = strategy_state_of(match.session)
        if _st_seg is not None:
            _st_seg.cw4_segment_serial += 1
        if not self._entry.shop:
            log.info('[cw] 店开入口牌面空(买空/OCR 失读窗):离屏语义关断,'
                     '状态容器沿用现值牌面决策')
        # 帧代次 = full(每访问入口):方向视图由 decide_shop_action 入口重估,限频每 game-round 恰一次。
        game_state_of(match.session).frame_class_shop = 'full'
        # 店开帧预算披露覆写:prep 帧关店态读不到金币,overflow/budget 恒 0;此处店开帧 gold 为真值,
        # 经 disclose_budget_at_shop_frame 覆写三预算字段。遥测 best-effort:失败保留 prep 帧值
        # 不阻塞动作循环,warning 留痕。
        try:
            from sr_od.application.currency_war.strategies.impl.mandate_v1.economy_cycle import (
                disclose_budget_at_shop_frame,
            )
            disclose_budget_at_shop_frame(
                None, match.session,
                registry=getattr(getattr(match, 'strategy', None),
                                 'registry', None))
        except Exception:  # noqa: BLE001  遥测 best-effort(降级留痕)
            log.warning('[cw][shop] 店开帧预算披露覆写失败(降级保留 prep 值)',
                        exc_info=True)
        # A2:target 由策略器状态管理(方向刷新写,内化)。
        _tc = getattr(strategy_state_of(match.session), 'target_comp', None)
        target_name = _tc.name if _tc is not None else ''
        _fp_v = _form_progress(_tc, match.session) if _tc is not None else -1.0
        from sr_od.application.currency_war.kernel.cw_game_state import (
            node_kind_of,
        )
        _gs_row = match.gs if match.gs is not None else game_state_of(match.session)
        _node = node_kind_of(_gs_row) or '?'
        _next = '?'
        log.info(f'[cw] state gold={self._entry.gold} hp={self._entry.hp} '
                 f'lv={self._entry.level} '
                 f'plane={self._entry.plane} round={self._entry.round_num} '
                 f'node={_node} '
                 f'next={_next} board={self._entry.board} '
                 f'target={target_name!r} fp={_fp_v:.2f} '
                 f'bench={len(bench_entries_of(game_state_of(match.session)))}')
        self._visit_actions = []
        # 未观察态靠备战环 heavy 观察锚定,店内不重建;观察态 = GameState.tracked_account_observed。
        # 跳过留痕/熔断见 _note_shop_skip_unobserved,连续跳过计数复位在访问终结出口。
        return self.round_success(wait=0)

    def _entry_read_live(self,
                         match) -> 'CwScreenShopObs | OperationRoundResult':
        """live 入口观察链(sim 生成器产物不走本链):读漏斗 + 未识别卡停机闸 → obs 镜像 + 原始帧留存证据。
        返回的 CwScreenShopObs 与入口回执逐字段同源,调用 node 以之同时承载 ``self._entry`` 回执位。"""
        _entry, _entry_shot, _stop = _shop_entry_read(self, match)
        if _stop is not None:
            return _stop
        # 识别完成点原始帧留存证据(牌面仲裁基准;每访问一帧)。
        save_decision_frame(self, 'shop_entry', _entry_shot)
        return CwScreenShopObs(
            gold=_entry.gold, gold_readable=_entry.gold_readable,
            hp=_entry.hp, hp_readable=_entry.hp_readable,
            hp_trusted=_entry.hp_trusted,
            level=_entry.level, level_readable=_entry.level_readable,
            plane=_entry.plane, round_num=_entry.round_num,
            node_type=_entry.node_type, board=dict(_entry.board or {}),
            shop=list(_entry.shop or []), screen=_entry_shot)

    @node_from(from_name='观察')
    @operation_node(name='决策动作')
    def act(self) -> OperationRoundResult:
        """单动作 round_wait 循环(每轮恰一动作;循环内零读屏,帧不消费)。
        受限消费政策 = 策略侧自限,本循环零政策闸。
        """
        from sr_od.application.currency_war.kernel.cw_vocab import (
            CwActionCloseShopParam,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_class_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_shop_action_ops import (
            ShopActionExecutor,
            ShopExecEnv,
            guard_proposal_vs_expected,
        )

        match = self.ctx.cw_match
        # 决策异常留存证据(完整栈到 log,再向上抛,行为不变)。
        try:
            action = match.strategy.decide_shop_action()   # 终态零参口
        except Exception:
            import traceback

            _tb = traceback.format_exc()
            log.error('[cw!][plan] decide_shop_action 异常(留证后上抛):\n%s', _tb)
            raise
        # 未观察态的策略关店 = 跳过本次访问:留痕 + 连续跳过熔断后仍照常执行关店(零消费动作),
        # 备战环 heavy 观察锚定后再进店。
        if isinstance(action, CwActionCloseShopParam) \
                and tracked_unobserved(match.session):
            _stop = _note_shop_skip_unobserved(self, match)
            if _stop is not None:
                return _stop
        # proposal 守卫:提案动作的对象应在期望态中存在且未被消费,炸出 = 策略器 bug。
        _cur_gs = game_state_of(match.session)
        guard_proposal_vs_expected(action, _cur_gs)
        # 动作 op 经注册表类级解析后组装运行;上报与回执由动作 op 自己写,本层落地门只留计数。
        _op_cls = action_op_class_for(action)
        # env.executor = 执行器端口:备战域共用动作(SellBench/LevelUp 族)在商店域的适配注入,
        # 商店原生动作(买/刷/关)不经此端口。
        _env = ShopExecEnv(
            op=self, match=match, config=self._config,
            click_pts=self._click_pts, level_btn=self._level_btn,
            refresh_btn=self._refresh_btn, ledger=self.ledger,
            state=_cur_gs,
            executor=ShopActionExecutor(self, self.ctx))
        _result = _op_cls(self.ctx, action, env=_env).run()
        _ok = bool(_result.is_success)
        # 回执由每个动作 op 执行完自己写恰一条,本循环再写 = 双写;异常终止的分派(构造被拒或 op 内断言)不产行。
        apply_action_outcome(action, _ok, self._entry, match,
                             self.ledger, self._visit_actions)
        # 续段 token:动作确认执行后置位 (动作型名, 当前段序号),策略器入口读后即清;
        # 未执行路径不写,状态对象缺席 = 跳过。
        if _ok:
            _st_tok = strategy_state_of(match.session)
            if _st_tok is not None:
                _st_tok.cw4_frame_action_record = (
                    type(action).__name__, _st_tok.cw4_segment_serial)
        accrue_release_spent(match, action, _ok)
        if not _op_cls.terminal:
            # pending 非空 = 触发动作已落地、弹窗将现(典型 = 买分支三合一 planner 叠商店弹)→ 提前交回
            # 主循环分发,不等重观察发现;非终结帧的 round_wait 让位本出口。
            _pending_n = len(game_state_of(match.session).screen_changes.pending)
            if _pending_n:
                log.info('[cw][plan] overlay 已登记 %d 项 → 交回外循环分发',
                         _pending_n)
                return self.round_success(
                    f'overlay 已登记 {_pending_n} 项,交回外循环分发', wait=0.8)
            return self.round_wait(wait=0.8)
        log.info('[cw] shop=%s plan=%s',
                 [(s.kind,
                   (s.card.name, s.card.faction, s.card.cost)
                   if s.card else None) for s in (self._obs.shop
                                                  if self._obs else [])],
                 [_fmt_action(a) for a in self._visit_actions])
        # 连续跳过计数复位条件 = 完成了一次未跳过的正常访问;跳过 visit 与中途停机都不复位。
        if not tracked_unobserved(match.session):
            _ct_fin = getattr(strategy_state_of(match.session),
                              'cw4_counters', None)
            if isinstance(_ct_fin, dict):
                _ct_fin[CW4_KEY_SHOP_SKIP_UNOBSERVED_STREAK] = 0
        return self.round_success(
            f'plan 买{self.ledger.total_buy}张 经验{self.ledger.total_xp_buy}击 '
            f'刷{self.ledger.total_refresh}次 卖{self.ledger.total_sell}张')
