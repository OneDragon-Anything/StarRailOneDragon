
"""货币战争 投资环境 3 选 1 op(两 node 直继承 SrOperation)。
观察 node = 入口门(miss = fail 返回主循环重判)→ 调 observe_invest_env_screen 一次:一帧读全 3 张卡名 + 全局刷新剩余次数,
经标准化门(候选名归一,失败或两候选同名 = 本轮失败零写零上报)→ report 落状态容器 invest_env_opts + env_refresh_left。
决策动作 node = 零参决策 → 整组刷新(终结动作:刷新是唯一引入新事实的动作)∨ 点最优卡 + 确认链派发 → 结束本次访问;
选择事实由动作落地链写,画面 op 零选择写点。sim 分支可见(读屏点改道生成器产物)。
"""
import time
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.zero_writes import (
    report_action_refresh_invest_cards_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_investments import is_known_env
from sr_od.application.currency_war.kernel.cw_screen_report.invest_env import (
    CwScreenInvestEnvObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickInvestEnvParam,
    CwActionRefreshInvestCardsParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
    safe_click,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_env_observer import (
    observe_invest_env_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl


class CwScreenInvestEnv(CwOperation):
    """投资环境 3 选 1:零参决策(候选自状态容器槽,策略器 ``decide_invest_env``;
    起点:货币战争-投资环境 3 选 1 画面;终点:选卡并确认完成,画面离开(返回主循环)。
    判据 = 策略层 ``invest_env``(skill strategy/28_invest_env_screen.md))→ 刷新终结分支 ∨ 选卡确认链派发。"""

    SCREEN_NAME: ClassVar[str] = '货币战争-投资环境'   # screen_info 画面(currency_war_invest_env.yml)
    # 变异窗宽限(秒):覆盖确认动画 + 节点行刷新重试窗;超时后三票校验恢复落账。
    ENV_GRACE_S: ClassVar[float] = 45.0
    # ---- 环境刷新执行链常量(非策略数值)----
    # 刷新圆钮 = 「剩余次数」文本中心 + dx(文本锚定,固定 area 不可行;偏移标定见
    # sr-od-test/screens/货币战争-投资环境/default.webp)。偏移错 = 刷新未命中:由重入观察 + env_refresh_left 对账暴露,重进会再刷,能力退化非事故。
    _REFRESH_BTN_DX: ClassVar[int] = -101
    # 刷新后固定等待,覆盖整组重掷动画。
    REFRESH_ANIM_WAIT_S: ClassVar[float] = 1.5

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-投资环境')
        # 观察结果(观察 node 产物,决策动作 node 消费)。
        self._obs: CwScreenInvestEnvObs | None = None

    def _match_gs(self):
        """局状态容器单例读口(读缺 = None,调用方按无授权失败安全处理)。"""
        _match = getattr(self.ctx, 'cw_match', None)
        return getattr(_match, 'gs', None) if _match is not None else None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门 + 调 observe_invest_env_screen 一次(画面观察器调的也是它,两条路径同一段代码)。
        门 miss = round_fail 返回主循环重新判定;零稳定帧等待,环境卡名 + 全局刷新剩余计数同帧一次读全。
        卡名归一失败(含两候选命中同名)= round_fail 整函数早退,零写零上报。"""
        screen = self.last_screenshot
        _hit = self.round_by_find_area(screen, CwScreenInvestEnv.SCREEN_NAME,
                                       '标识-投资环境').is_success
        log.info(f'[cw-env] enter find_area(标识-投资环境)={_hit}')
        if not _hit:
            return self.round_fail('非投资环境屏')
        # 装了 sim 后端 → 用生成器产物(同样经 report 落状态容器);否则走 live 读链。
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenInvestEnv.SCREEN_NAME, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> 'CwScreenInvestEnvObs | OperationRoundResult':
        """live 观察读链:调底层函数一次(认一遍 + 上报;sim 生成器产物不走本链)。

        卡名归一失败 = round_fail 早退(零写零上报),结束本次访问、交回重观察。
        自己重新截一张再读(和入口门判定用的不是同一帧)。"""
        result = observe_invest_env_screen(
            self.ctx, self.screenshot(), session=self._session())
        obs = result.invest_env
        if result.names_unlisted or obs is None:
            return self.round_fail('投资环境候选标准化失败(零写零上报,交回重观察)')
        return obs

    def _session(self) -> 'StrategySession | None':
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=10)
    def act(self) -> OperationRoundResult:
        """零参决策 → 环境刷新结束本次访问 / 选卡+确认后立即终结 → round_success。
        选卡链派发后本访问即终结返回主循环;确认未生效 = 代码 bug,overlay 残留由外循环按当前画面重识别重派。"""
        obs = self._obs
        return self._decide_and_act(obs)

    def _report_refresh_action(
            self, act: CwActionRefreshInvestCardsParam) -> 'WorldDecl | None':
        """刷新动作自上报:构造投资刷新状态副本声明喂入 sim——实机端口未装 = no-op(实机真值归重入观察覆盖),
        装配后驱动整组重掷的状态副本分支。状态容器零写;局外(gs 缺席)静默跳过。返回声明(journal 记账面)。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return None
        outcome = report_action_refresh_invest_cards_param(
            gs, act,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'))
        cw_sim_ports.declare_world(outcome.world_decl)
        return outcome.world_decl

    def _decide_and_act(self, obs: CwScreenInvestEnvObs) -> OperationRoundResult:
        """决策+动作内聚体:零参决策(候选自状态容器槽,观察标准化门已保证值域 = 标准注册名)
        → 环境刷新终结动作(obs 余量授权 + env_refresh_left)∨ 点最优卡 → 确认链派发(动作 op 内即时上报)→ 结束本次访问。
        空候选/决策无有效输出 = round_fail 显式失败(零盲发);无 match 局外不设早退支(画面 op 不支持局外单独调用)。"""

        opts = obs.options
        names = [n for n, _ in opts]
        if not names:
            return self.round_fail('投资环境候选 OCR 读缺(零盲发,显式失败)')
        for _n in names:
            if not is_known_env(_n):
                log.warning(f'[cw-env] 投资环境名不在注册表(数据缺口): {_n!r} → 该项 env_fit 走中性 fallback')
        match = self.ctx.cw_match
        # 不给缺 match 上下文设早退支:画面 op 不支持局外单独调用,缺上下文在此失败即预期,禁回填单跑防御分支。
        # 零参决策:写槽已由观察轮 report 落状态容器 invest_env_opts(候选 = 标准注册名);
        # 输出互斥单发:刷新建议(CwActionRefreshInvestCardsParam)或选卡(CwActionPickInvestEnvParam)。
        act = match.strategy.decide_invest_env()
        refresh_slots: tuple[int, ...] = ()
        if isinstance(act, CwActionRefreshInvestCardsParam):
            refresh_slots = act.slots
        # ===== 环境刷新(终结动作:刷新是唯一引入新事实的动作,须结束本次访问交外循环重观察)=====
        # 闸输入 = obs.refresh + 状态容器 env_refresh_left,读缺 = 无授权走失败安全。
        if refresh_slots and obs.refresh is not None:
            _budget, _tx, _ty = obs.refresh
            # 闸:状态容器剩余口径对照(≤0 = 尽;键缺失由 obs 现值裁决)。
            _mgs = self._match_gs()
            _left = (_mgs.env_refresh_left.value
                     if _mgs is not None else None)
            if _budget > 0 and not (_left is not None and _left <= 0):
                safe_click(self,
                           Point(_tx + CwScreenInvestEnv._REFRESH_BTN_DX, _ty),
                           tag='cw-env')
                # 动画窗固定等待(整组重掷动画覆盖;机械执行时序,非判效)。
                time.sleep(CwScreenInvestEnv.REFRESH_ANIM_WAIT_S)
                _decl = self._report_refresh_action(act)
                log.info(f'[cw-env] 环境刷新终结交回(刷前计数 {_budget}),'
                         f'重进后重观察重分类')
                return self.round_success('投资环境刷新终结交回(重进重观察重分类)',
                                          wait=1, data=_decl)
            # 建议刷新但计数无授权 → 同访问重调落选卡:策略侧同帧去重,首调发建议、紧随重调落选卡。
            act = match.strategy.decide_invest_env()
            if isinstance(act, CwActionRefreshInvestCardsParam):   # 防御:策略未实现去重
                act = None
        # ===== 选卡确认链(派发即即时上报,本访问结束本次访问)=====
        if isinstance(act, CwActionPickInvestEnvParam) and 1 <= act.slot <= len(opts):
            chosen, choose_x = opts[act.slot - 1]
            reason = act.reason
            pick_slot = act.slot
        else:
            # 决策无有效选卡输出 = bug 面:显式失败(零盲点)。
            return self.round_fail(f'投资环境决策无有效选卡输出: {act!r}')
        log.info(f'[cw-env] options={names} chose={chosen!r}@x={choose_x} reason={reason}')
        # 选择事实本 op 零写:active_env 注册在动作落地获得链 gain_invest_env(动作 op 即时上报)。

        # 确认前在节点台账开「投资环境变异窗」豁免:环境选择是位面节点序列唯一变异源,
        # 确认到节点行重读刷新之间的查表与逐帧校验不一致是合法变异,三票校验不得告警。
        try:
            from sr_od.application.currency_war.kernel.cw_exec_state import (
                get_node_ledger,
            )
            _ledger = get_node_ledger(getattr(getattr(self.ctx, 'cw_match', None), 'session', None))
            if _ledger is not None:
                _ledger.env_grace_until = time.monotonic() + CwScreenInvestEnv.ENV_GRACE_S
        except Exception:   # noqa: BLE001  观测面 best-effort
            pass

        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        res = action_op_for(
            CwActionPickInvestEnvParam(slot=pick_slot, reason=reason),
            self.ctx,
        ).execute()
        fail = self.round_fail_if_action_op_failed(res, 'pick_invest_env')
        if fail is not None:
            return fail
        return self.round_success(f'{chosen} 已派发(结果即时上报)', wait=2.0)
