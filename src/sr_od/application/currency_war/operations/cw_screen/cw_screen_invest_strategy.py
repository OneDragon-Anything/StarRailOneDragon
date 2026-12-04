
"""货币战争 投资策略 3 选 1 op(两 node 直继承 SrOperation)。
观察 node:入口识别标志复探窗(有界自愈:复探窗内自愈、超窗 round_retry)内调底层函数 ``observe_invest_strategy_screen``(同目录 cw_screen_invest_strategy_observer.py)一次:认一遍 = 3 张卡名(归一成名单里的规范名,任一张对不上名单或两张同名 = 这一轮失败,零写零上报交回重观察)+ 逐卡刷新剩余次数,零稳定帧等待;经 ``report_screen_invest_strategy_obs`` 落状态容器(候选 ``invest_strategy_opts`` + 逐卡剩余 ``strategy_refresh_left``),obs 挂实例属性。``analyze_screen`` 在投资策略画面上调的也是它。
决策动作 node:零参决策(候选自状态容器槽)。空候选/无有效输出 = round_fail 显式失败交外循环重派,零盲发(没有选到就是代码 bug)。逐卡刷新 = 终结动作:刷新建议非空 ∧ 逐槽余量闸(obs 携带 + 状态容器 ``strategy_refresh_left`` 双闸,剩余 ≤0 = 尽)→ 定点点刷新圆钮一次 → 固定等待 → 本访问即结束(外循环重进 = 入口重建,刷后零比对);计数 = 屏上剩余次数观察真值,写端 = 观察 report,本 op 零计数写点。投资策略屏刷新是逐卡刷新(每卡独立按钮、独立计数)。
选卡确认链经 ``CwActionPickInvestOp`` 派发(派发实例携归一名),round_success 结束本次访问(选完即返回主循环);确认未生效 = 代码 bug,overlay 残留由外循环按当前画面重识别重派。选择事实(active_strategies)经动作落地链写(动作 op 立即自上报 → gain 链),画面 op 零选择写点。
本屏 sim 分支 = 可见:装了后端读屏点经 ``sim_or_live_observation`` 改道生成器产物。
"""
import time
from typing import TYPE_CHECKING, ClassVar

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_refresh_invest_cards_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    get_strategy,
    is_blood_economy,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_screen_report.invest_strategy import (
    CwScreenInvestStrategyObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickInvestStrategyParam,
    CwActionRefreshInvestCardsParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_strategy_observer import (
    observe_invest_strategy_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl


def _guard_classify(name: str, config) -> tuple[bool, bool, bool]:
    """刷新链逐步守卫的单名分类(纯函数可单测)。返回 ``(exact, blood, forbidden)``:exact = 策略注册表归一后精确命中(False = 不可分类,消费方停链 fail-closed,与 kernel 帧级闸同一严格轴);blood/forbidden = L1 守卫输入(L1 = 非血∧非禁)。
    本 helper 只服务执行期守卫与中断检查,不产决策:帧级判据(对齐档 N/max_N)只在 kernel,handler 禁直调 kernel 判据算刷新建议。
    """
    st = get_strategy(name)
    forbidden = any(p in name
                    for p in (getattr(config, 'strategy_forbid', None) or []))
    if st is None:
        return False, False, forbidden
    blood = is_blood_economy(st.economy)
    return True, blood, forbidden


class CwScreenInvestStrategy(CwOperation):
    """投资策略 3 选 1:OCR 卡名 → decide_invest 决策 → (按需逐卡刷新)→ 点最优卡 + 确认。
    起点:货币战争-投资策略 3 选 1 画面;终点:选卡并确认完成,画面离开(返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = '货币战争-投资策略'   # screen_info 画面(currency_war_invest_strategy.yml)
    # : 入口识别标志复探窗(动画帧容忍):派发帧 → 本 op 首帧之间落在入场过渡段,首帧采样可 miss 标志;
    # : 首 miss → 短窗后新截图复探,窗口内命中即继续;超窗仍 miss 才 round_retry(防无限等真非目标屏)。执行层时序常量,非策略数值。
    ENTRY_REPROBE_TIMES: ClassVar[int] = 4
    ENTRY_REPROBE_WAIT_S: ClassVar[float] = 0.8
    # 逐卡刷新圆钮中心 = 「刷新次数N」文本中心 + 固定偏移(文本锚定,固定 area 不可行:单帧证据不足判文本漂移形态)。
    # 偏移量按归档帧 sr-od-test/screens/货币战争-投资策略/default.webp 实测定值;
    # 偏移错 → 刷新未命中、重读=原卡名集,重决策结果等价(能力退化非事故,复测即修)。
    _REFRESH_BTN_DX: ClassVar[int] = -88
    # 刷新后等待:刷新动画 ~1s,等待 1.5s 覆盖(执行层时序常量,非策略数值)。
    REFRESH_ANIM_WAIT_S: ClassVar[float] = 1.5

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-投资策略')
        # 观察结果(观察 node 产物,决策动作 node 消费;entry_ok False = 复探
        # 超窗,观察轮 round_retry 不装载)。
        self._obs: CwScreenInvestStrategyObs | None = None

    def _entry_anchor_hit(self, screen: MatLike) -> bool:
        """入口识别标志探测:screen_info id_mark「标识-请选择投资策略」命中(与
        外循环阶段一身份分发 / cw_entry 2b 分支同识别标志同源)。"""
        return self.round_by_find_area(
            screen, CwScreenInvestStrategy.SCREEN_NAME, '标识-请选择投资策略',
        ).is_success

    def _ensure_entry_screen(self) -> bool:
        """入口识别标志判定 + 动画帧复探(语义见 ENTRY_REPROBE_* 注):首帧 miss →
        短窗后新截图复探,窗口内命中即 True;超窗仍 miss 返回 False(调用方
        才报失败,防无限等真非目标屏)。"""
        screen = self.last_screenshot
        hit = self._entry_anchor_hit(screen)
        for _ in range(CwScreenInvestStrategy.ENTRY_REPROBE_TIMES):
            if hit:
                return True
            # 复探等待走可中断睡眠:裸 time.sleep 最坏 3.2s 不可停机中断,绕过框架停机加固。
            self._interruptible_sleep(CwScreenInvestStrategy.ENTRY_REPROBE_WAIT_S)
            screen = self.screenshot()
            hit = self._entry_anchor_hit(screen)
        # 末次复探结果必须返回:循环内 if 只判上一轮采样,最后一次采样的命中不在此返回会被整体丢弃。
        return hit

    def _observe_frame(self) -> 'CwScreenInvestStrategyObs | OperationRoundResult':
        """入口识别标志复探窗 + 调底层函数一次(观察轮读链,零稳定帧等待;读数和写状态都在底层函数里)。
        读缺 = 对应槽 None,由复探窗/外循环重派自愈;超窗 = entry_ok False(调用方 round_retry 有界自愈);卡名归一失败 = round_fail(调用方原样交回)。"""
        if not self._ensure_entry_screen():
            return CwScreenInvestStrategyObs(entry_ok=False, options=[])
        return self._observe_live()

    def _observe_live(self) -> 'CwScreenInvestStrategyObs | OperationRoundResult':
        """实机读链:自己重新截一张,调底层函数一次(认一遍 + 上报;sim 生成器产物不走本链)。

        卡名归一失败(含两张卡对上同一个名字)= round_fail 早退(零写零上报),结束本次访问、交回重观察。"""
        result = observe_invest_strategy_screen(
            self.ctx, self.screenshot(), session=self._session())
        obs = result.invest_strategy
        if result.names_unlisted or obs is None:
            return self.round_fail('投资策略候选标准化失败(零写零上报,交回重观察)')
        return obs

    def _session(self) -> 'StrategySession | None':
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True, node_max_retry_times=10)
    def observe(self) -> OperationRoundResult:
        """入口识别标志复探窗(有界自愈)+ 调底层函数一次(认一遍 + 写状态容器:候选 + 逐卡剩余)→ obs 挂实例属性。
        超窗走 round_retry 而非 round_fail:复探窗仍盖不住个别过渡段,retry 消耗观察节点 node_max_retry_times 预算有界自愈,且不产生 ERROR 行——round_fail 会让整个 op 失败并触发哨兵退出。
        读屏点改道:装了模拟后端 → 生成器产物(entry_ok 恒真,上报归模拟后端);否则实机读链 ``_observe_frame``。"""
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenInvestStrategy.SCREEN_NAME, self._observe_frame)
        if isinstance(obs, OperationRoundResult):
            return obs   # 卡名归一失败:实机读链交回的失败结果原样交回主循环重新观察
        if not obs.entry_ok:
            return self.round_retry('投资策略屏未稳定,复探超窗重试')
        self._obs = obs
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=10)
    def act(self) -> OperationRoundResult:
        """零参决策 → 逐卡刷新结束本次访问 / 点卡+确认后立即终结 → round_success。
        选卡链派发后本访问即终结返回主循环(选完即结束本次访问);确认未生效 = 代码 bug,overlay 残留由外循环按当前画面重识别重派,修法 = 点击链可靠性(skills/sr-od-dev-currency-war/references/flow/action-op.md)。"""
        obs = self._obs
        return self._decide_and_act(obs)

    def _report_refresh_action(
            self, act: CwActionRefreshInvestCardsParam) -> 'WorldDecl | None':
        """刷新动作自上报:构造投资刷新状态副本声明并喂入 sim——实机端口未装 = no-op(实机真值归重入观察覆盖,零行为变化),装配后驱动刷新状态副本侧分支(槽位重掷 + 计数扣减)。状态容器零写;局外(gs 缺席)静默跳过。返回声明(随 round data 携带,journal 记账面)。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return None
        outcome = report_action_refresh_invest_cards_param(
            gs, act,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        cw_sim_ports.declare_world(outcome.world_decl)
        return outcome.world_decl

    def _decide_and_act(self, obs: CwScreenInvestStrategyObs) -> OperationRoundResult:
        """决策+动作内聚体:零参决策(候选自状态容器槽)→ 逐卡刷新终结动作(obs 余量闸 + 状态容器剩余口径双闸)→ 选卡确认链派发(动作 op 内即时上报)→ round_success 结束本次访问。
        空候选/决策无有效输出 = round_fail 显式失败(零盲发)。
        无 match 局外不设早退支:画面 op 不支持局外单独调用,单跑缺上下文沿正常链路在此失败即预期。"""

        config = CurrencyWarConfig(self.ctx.current_instance_idx)
        opts = obs.options
        names = [n for n, _x, _y in opts]
        if not names:
            # 空候选 = OCR 读缺 = bug 面:显式失败交外循环重观察重派(复探窗已自愈过渡帧,此态 = 真读缺)。
            return self.round_fail('投资策略候选 OCR 读缺(零盲发,显式失败)')
        match = self.ctx.cw_match
        # 无 match 局外不设早退支:画面 op 不支持局外单独调用,单跑缺上下文沿正常链路在此失败即预期,禁回填防御分支。
        # 零参决策(候选已由观察轮 report 落状态容器 invest_strategy_opts);输出 = 单一 CwAction(刷新建议 / 选卡,互斥单发)。
        act = match.strategy.decide_invest_strategy()
        refresh_slots: tuple[int, ...] = ()
        if isinstance(act, CwActionRefreshInvestCardsParam):
            refresh_slots = act.slots

        # ===== 逐卡刷新 = 终结动作:点钮后本访问即结束,外循环重进后重观察重决策 =====
        if refresh_slots:
            # 闸 2 读源 = 状态容器逐卡剩余:键 = 规范卡名,≤0 = 尽;键缺失 = 该卡尚未观察过余量,由闸 1 现值裁决。
            from sr_od.application.currency_war.kernel.cw_game_state import (
                game_state_of,
            )
            _left_map = dict(game_state_of(
                match.session).strategy_refresh_left.value or {})
            for _s in refresh_slots:
                if not 1 <= _s <= len(opts):
                    continue
                _idx = _s - 1
                # 闸 1:obs 逐槽余量(权威闸;None = 读缺 = 无授权失败安全)。
                _hit = (obs.refresh_slots[_idx]
                        if _idx < len(obs.refresh_slots) else None)
                if _hit is None or _hit[0] <= 0:
                    continue
                # 闸 2:状态容器剩余口径对照(≤0 = 尽)。
                _left = _left_map.get(normalize_invest_name(names[_idx]))
                if _left is not None and _left <= 0:
                    continue
                # 闸 3:F2 唯一 L1 槽守卫(按当前名集现算,1 基槽号)。
                _l1_now = [j for j, (_ex_flag, _b, _f) in
                           enumerate((_guard_classify(n, config) for n in names), 1)
                           if _ex_flag and not _b and not _f]
                if _l1_now == [_s]:
                    continue
                # 点钮:该槽「刷新次数N」文本中心 + 偏移(safe_click 带 mouse_move 防吞点击)。
                _tx, _ty = _hit[1], _hit[2]
                safe_click(self, Point(_tx + CwScreenInvestStrategy._REFRESH_BTN_DX, _ty),
                           tag='cw-strat')
                # 动画窗固定等待(机械时序,非判效)→ 结束本次访问:本访问零比对(刷后不重读不比对不重决策)。
                time.sleep(CwScreenInvestStrategy.REFRESH_ANIM_WAIT_S)
                # 刷新动作自上报:状态容器零写(真值归重入观察覆盖),取状态副本声明喂入 sim——
                # 实机端口未装 = no-op,装配后驱动槽位重掷 + 计数扣减;声明随 round data 携带(journal 记账面)。
                _decl = self._report_refresh_action(act)
                log.info(f'[cw-strat] 槽{_s}刷新终结交回:重进后重观察重决策')
                return self.round_success('投资策略刷新终结交回(重进重观察重决策)',
                                          wait=1, data=_decl)
            # 三闸全败(建议帧但无可执行刷新)→ 同访问重调落选卡(策略侧同帧去重:首调发建议、紧随重调落选卡)。
            act = match.strategy.decide_invest_strategy()
            if isinstance(act, CwActionRefreshInvestCardsParam):   # 防御:策略未实现去重
                act = None

        # ===== 选卡确认链(派发即即时上报,本访问结束本次访问)=====
        if isinstance(act, CwActionPickInvestStrategyParam) and 1 <= act.slot <= len(opts):
            chosen, choose_x, choose_y = opts[act.slot - 1]
            reason = act.reason
            pick_slot = act.slot
        else:
            # 决策无有效选卡输出(策略器契约 = 恰一个动作,此态 = bug 面)= 显式失败,禁盲点。
            return self.round_fail(f'投资策略决策无有效选卡输出: {act!r}')
        log.info(f'[cw-strat] options={names} chose={chosen!r}@({choose_x},{choose_y}) reason={reason}')
        # 未注册名告警(注册表只 T0 子集,数据缺口可见化,不阻塞)。
        for _c in opts:
            _n = _c[0]
            if _n not in ('?',) and get_strategy(_n) is None:
                log.warning(f'[cw-strat] 投资策略名不在注册表(数据缺口): {_n!r}')

        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        res = action_op_for(
            CwActionPickInvestStrategyParam(slot=pick_slot),
            self.ctx,
        ).execute()
        fail = self.round_fail_if_action_op_failed(res, 'pick_invest_strategy')
        if fail is not None:
            return fail
        # 本访问终结:结果已由动作 op 即时上报写入 game state(确认未生效
        # = 代码 bug,overlay 残留由外循环重识别重派,见类 docstring)。
        return self.round_success(f'{chosen} 已派发(结果即时上报)', wait=2.0)
