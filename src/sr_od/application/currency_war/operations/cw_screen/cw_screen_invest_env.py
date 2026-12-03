
"""货币战争 投资环境 3 选 1 op(两 node 直继承 SrOperation)。

观察 node = 入口门(标识-投资环境,miss = round_fail 返回主循环重新判定)
→ 调底层函数 ``observe_invest_env_screen`` 一次(同目录 cw_screen_invest_env_observer.py:
一次读全 3 张环境卡名 + 全局刷新剩余次数 → 观察标准化门〔逐候选两段转换:形变归一精确
匹配 → LCS 相似匹配兜底;任一候选转换失败 ∨ 两候选命中同一注册名 = 这一轮失败,零写零
上报,交外循环重观察——规范 = screens/op-layer.md §1.1〕→ ``report_screen_invest_env_obs``
落状态容器〔候选 ``invest_env_opts`` 值域 = 标准注册名 + ``env_refresh_left`` 观察写端〕;
``analyze_screen`` 在投资环境画面上调的也是它,识别只有那一段)。决策动作
node = 零参决策(候选自状态容器槽;空候选/无有效输出 = round_fail 显式失
败,零盲发 = op-layer.md §1.1 + skills/sr-od-dev-currency-war/references/flow/action-op.md §1)→ 环境帧刷新
判据可发整组重掷(结束本次访问)∨ 点**最优**卡底 + 确认链经
``CwActionPickInvestOp`` 派发(上报纯 idx,名字自状态容器标准名单一源)→
**round_success 结束本次访问**(选完即结束本次访问 = op-layer.md §1.1;确认未生效
= 代码 bug,overlay 残留由外循环按当前画面重识别重派,修法 = 点击链
可靠性——skills/sr-od-dev-currency-war/references/flow/action-op.md §1  即时上报契约)。

环境刷新 = 终结动作(刷新 = 唯一引入新事实的动作,须返回主循环重新观察;
结构语义 = screens/op-layer.md §1.4):决策返回 ``refresh_slots`` 非空 ∧
剩余次数授权(obs 携带 + 状态容器 ``env_refresh_left``)→ 点刷新圆钮一次
(文本锚定偏移)→ 动画窗固定等待 → 零效果缺陷留存证据对账 → 本访问即终结
结束本次访问。

选择事实(active_env)经动作落地链写:动作 op 确认后立即自上报 →
``gain_invest_env`` 整链(active_env 注册 + portal 登记 + on_env_gained
效果枚举,权威版本 = kernel/cw_gain_chain.py 模块 docstring);画面 op 零选择写点。计数 =
屏上剩余次数观察真值(屏上数字即真值,剩余语义写端规范 =
screens/op-layer.md §1.4),写端 = 观察 report 摄入。无 match 局外不设早退支(画面 op
不支持局外单独调用——op-layer.md §1.1;用户裁决 全族删门)。
本屏 sim 分支 = 可见(sim 后端呈现本屏,读屏点经 ``sim_or_live_observation``
改道生成器产物;整组刷新状态副本侧分支 = 刷新自上报声明喂入,2026-10-19 用户
裁定批),判据/策略层改动属 sim 可 A/B 面(A/B 批跑通道现缺,
候补登记的待办),行为支撑 = 实机已登记行为测试。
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
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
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
    # ---- 环境刷新执行链常量(执行层时序/几何常量,非策略数值)----
    # 刷新圆钮 = 「剩余次数」文本中心 + 固定偏移(文本锚定,先例
    # ——单帧证据不足判文本漂移形态,固定 area 不可行;遭遇屏/策略屏同款)。
    # 偏移实测收尾(归档帧 sr-od-test/screens/货币战争-投资环境/default.webp
    # 亮像素簇质心:钮心 x≈671、计数文本中心 x≈772,y 同带 ≈983)→ dx ≈ −101。
    # 偏移错 → 刷新未命中(计数不扣、牌不变):零效果由重入观察覆盖 +
    # 状态容器 env_refresh_left 对账暴露,不另设留证重读;
    # 重进后计数未扣、预算仍在 → 再次刷新,每圈耗 1 次外环重进,能力退化
    # 非事故,复测即修。
    _REFRESH_BTN_DX: ClassVar[int] = -101
    # 刷新后等待(整组重掷动画覆盖;沿策略屏 REFRESH_ANIM_WAIT_S 同值先例)。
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
        """入口门 + 调底层函数一次(认一遍 + 上报)。

        门 miss = round_fail 早退返回主循环重新判定(现役首闸同 status)。
        零稳定帧等待;一次读全 = 环境卡名 + 全局刷新剩余计数,同一帧读取。
        卡名归一失败(含两候选命中同名)= round_fail 整函数早退,零写状态容器
        零上报(op-layer.md §1.1)。读屏与写状态的实现不在本方法,在
        ``observe_invest_env_screen``(画面观察器调的也是它,两条路径同一段代码)。"""
        screen = self.last_screenshot
        _hit = self.round_by_find_area(screen, CwScreenInvestEnv.SCREEN_NAME,
                                       '标识-投资环境').is_success
        log.info(f'[cw-env] enter find_area(标识-投资环境)={_hit}')
        if not _hit:
            return self.round_fail('非投资环境屏')
        # 读屏点改道(sim 统一 3.3 金路径生成器批):装了后端 → 生成器产物
        #(经同名 report 落状态容器);否则调底层函数。卡名归一失败 = round_fail
        # 原样结束本次访问。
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

        选卡链派发后本访问即终结返回主循环(选完即结束本次访问 = op-layer.md
        确认未生效 = 代码 bug,overlay 残留由外循环按当前画面重
        识别重派,修法 = 点击链可靠性,skills/sr-od-dev-currency-war/references/flow/action-op.md §1)。"""
        obs = self._obs
        return self._decide_and_act(obs)

    def _report_refresh_action(
            self, act: CwActionRefreshInvestCardsParam) -> 'WorldDecl | None':
        """刷新动作自上报(2026-10-19 用户裁定批):构造投资刷新状态副本声明
        并喂入 sim——实机端口未装 = no-op(实机真值归重入观察覆盖,零行为
        变化),装配后驱动整组重掷状态副本侧分支。状态容器零写;局外(gs 缺席)静默
        跳过。返回声明(journal 记账面)。"""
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
        """决策+动作内聚体(决策面):零参决策(候选自状态容器槽,观察标准化
        门已保证值域 = 标准注册名)→ 环境刷新终结动作(obs 余量授权 +
        状态容器 env_refresh_left)→ 点最优卡底 → 确认链派发(动作 op 内
        即时上报)→ round_success 结束本次访问。空候选/决策无有效输出 =
        round_fail 显式失败(零盲发 = op-layer.md §1.1 + skills/sr-od-dev-currency-war/references/flow/action-op.md
        「没有选到就是代码 bug」);无 match 局外不设早退支
        (画面 op 不支持局外单独调用——op-layer.md §1.1;用户裁决
        全族删门)。"""

        opts = obs.options
        names = [n for n, _ in opts]
        if not names:
            # 空候选 = OCR 读缺 = bug 面:显式失败交外循环重观察重派
            #(零盲发,显式失败契约)。
            return self.round_fail('投资环境候选 OCR 读缺(零盲发,显式失败)')
        for _n in names:
            if not is_known_env(_n):
                log.warning(f'[cw-env] 投资环境名不在注册表(数据缺口): {_n!r} → 该项 env_fit 走中性 fallback')
        match = self.ctx.cw_match
        # 无 match 局外不设早退支(画面 op 不支持局外单独调用,op-layer.md
        #;用户裁决 全族删门):单跑缺上下文沿正常链路
        # 在此失败即预期,禁回填此类单跑防御分支。
        # 零参决策(写槽已由观察轮 report 落状态容器 invest_env_opts;候选 =
        # 标准注册名)。输出 = 单一 CwAction:CwActionRefreshInvestCardsParam
        #(整组刷新建议)/ CwActionPickInvestEnvParam(选卡)互斥单发。
        act = match.strategy.decide_invest_env()
        refresh_slots: tuple[int, ...] = ()
        if isinstance(act, CwActionRefreshInvestCardsParam):
            refresh_slots = act.slots
        # ===== 环境刷新 = 终结动作(刷新 = 唯一引入新事实的动作,须结束本次访问
        # 外循环重观察;环境屏 = 整组重掷:单全局钮 + 单计数。闸输入 =
        # obs.refresh(同帧一次读全,决策环零识别)+ 状态容器 env_refresh_left;
        # 读缺 = 无授权失败安全)=====
        if refresh_slots and obs.refresh is not None:
            _budget, _tx, _ty = obs.refresh
            # 闸:状态容器剩余口径对照(≤0 = 尽;键缺失由 obs 现值裁决)。
            _mgs = self._match_gs()
            _left = (_mgs.env_refresh_left.value
                     if _mgs is not None else None)
            if _budget > 0 and not (_left is not None and _left <= 0):
                # 点钮:「剩余次数」文本中心 + 固定偏移(safe_click 自带
                # mouse_move 缓解)。
                safe_click(self,
                           Point(_tx + CwScreenInvestEnv._REFRESH_BTN_DX, _ty),
                           tag='cw-env')
                # 动画窗固定等待(整组重掷动画覆盖;机械执行时序,非判效)。
                time.sleep(CwScreenInvestEnv.REFRESH_ANIM_WAIT_S)
                # 刷新动作自上报(2026-10-19 用户裁定「sim 与实机一致提供
                # 刷新次数」批):状态容器零写(真值归重入观察覆盖),取状态副本
                # 声明喂入 sim——实机端口未装 = no-op,装配后驱动整组重掷
                # 状态副本侧分支;声明另行返回(round data 记账面)。
                _decl = self._report_refresh_action(act)
                log.info(f'[cw-env] 环境刷新终结交回(刷前计数 {_budget}),'
                         f'重进后重观察重分类')
                # 结束本次访问:选卡/确认均不在本访问;外循环重进 = 入口重建。
                # (刷后帧机械重读与零效果证据对账已随缺陷台账废弃拆除——
                # 刷新生效性现役由重入观察覆盖 + 状态容器 env_refresh_left
                # 对账承载,不另设留证重读。)
                return self.round_success('投资环境刷新终结交回(重进重观察重分类)',
                                          wait=1, data=_decl)
            # 闸全败(建议帧但计数无授权)→ 同访问重调落选卡:策略侧同帧
            # 去重(建议帧首调发建议、紧随重调落选卡),零选卡漂移。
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
        # 选择事实零状态容器写(active_env 注册在动作落地获得链 gain_invest_env,
        # 动作 op 即时上报;权威版本 = kernel/cw_gain_chain.py 模块 docstring)。

        # 点最优卡的**描述行**选中(Y = 建档「区域-卡牌描述行」rect 中心,缺失
        # 显式失败不再兜底常量)+ 确认链经工厂派发。实机点验画面事实:点立绘
        # 不选中且开角色详情,点描述行(立绘下方)才选中;x 随 OCR 命中。
        _sel = area_center(self.ctx, '区域-卡牌描述行', CwScreenInvestEnv.SCREEN_NAME)
        if _sel is None:
            # 选卡动作发出前显式失败交回主循环(与上方「决策无有效选卡输出」
            # 同位同语义;生产 area 恒在,此态 = 档案损坏)。
            return self.round_fail('area 缺失:区域-卡牌描述行(货币战争-投资环境)')
        target = Point(choose_x, _sel.y)

        # 台账(节点序列表):确认前开「投资环境变异窗」豁免——环境选择是
        # 位面节点序列唯一变异源(用户口述),确认到节点行重读刷新之间查表
        # 与逐帧校验的不一致是合法变异,三票校验不得告警。重读成功后关窗(置 0)。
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
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        # 确认钮不进 env(确认查找 = 动作 op 执行体 round_by_find_and_click_area
        # 全族统一,用户裁定;env.confirm 变体已停用)。
        _env = OverlayPickExecEnv(op=self, slot=pick_slot, target=target)
        action_op_for(CwActionPickInvestEnvParam(slot=pick_slot, reason=reason),
                      self.ctx, _env).execute()
        # 本访问终结:结果已由动作 op 即时上报写入 game state(active_env
        # 注册 + 赠卡效果;确认未生效 = 代码 bug,见类 docstring)。
        return self.round_success(f'{chosen} 已派发(结果即时上报)', wait=2.0)
