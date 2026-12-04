"""货币战争策略插件机制(CwStrategy ABC + StrategySession + CurrencyWarMatch):
把局内打法抽象成可替换的 CwStrategy 对象,换对象 = 换打法,不动框架;
唯一注册核 = mandate_v1(注册壳 = strategies/mandate_v1_strategy.py)。
本模块纯逻辑:钩子只吃状态容器 GameState/选项、出 Action/Pick,绝不碰屏幕/ctx.controller
(读屏与点击是框架职责)→ 策略可离线单测、可 replay。
"""
from __future__ import annotations

import contextlib
import functools
import random
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Generic, TypeVar

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_decision_ctx import (
    reset_decision_tag,
    set_decision_tag,
)
from sr_od.application.currency_war.kernel.cw_strategy_session import StrategySession
from sr_od.application.currency_war.kernel.cw_vocab import (
    Action,
    CwActionObsParam,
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
    CwActionSynthesisCancelParam,
    CwActionSynthesisConfirmParam,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.kernel.cw_vocab import CwAction
    from sr_od.context.sr_context import SrContext

# 刻意不 import 真类型:config 属 app 层,本模块归 strategies 实现层,禁依 app 层。
# 此绑定只是注解名的占位(字符串),config 实例由调用方按参注入。
CurrencyWarConfig = 'CurrencyWarConfig'

# : 策略器私有状态的泛型参数;框架不感知具体类型、零 import,
# : 具体绑定由各策略实现在自己的类声明上完成(内置 = mandate_state.StrategyState)。
_TState = TypeVar('_TState')


# ===== 策略遥测捕获缝 =====

# : 决策入口显式闭集(= 本模块抽象入口全集);禁按名称前缀通配——
# : 前缀规则会把 decide_shop_screen(返回 list 的序列驱动器)卷进「恰一动作」信封语义。
DECISION_ENTRY_NAMES: frozenset[str] = frozenset({
    'decide_prep_screen', 'decide_shop_action', 'decide_invest_strategy',
    'decide_invest_env', 'decide_supply', 'decide_encounter',
    'decide_planner', 'decide_star_tome',
    'decide_box_card', 'decide_expert_invite',
    'decide_synthesis_overlay',
})

#: DecisionRecord 行格式版本(envelope.schema_version;信封键闭集演进时递增)。
DECISION_RECORD_SCHEMA_VERSION: int = 1


def _node_envelope(gs: GameState | None) -> dict[str, Any] | None:
    """gs.node 现读 → 信封 node 键值 ``{plane, round_num, kind}``;
    缺(未观察/无状态容器)= None(null 帧,渲染侧不入章级挂载)。"""
    node = getattr(gs, 'node', None)
    value = getattr(node, 'value', None)
    if value is None:
        return None
    # 归因键一律 getattr 容缺(桩形态 NodeKey 无属性不抛、不丢记录)。
    return {
        'plane': getattr(value, 'plane', None),
        'round_num': getattr(value, 'round_num', None),
        'kind': getattr(value, 'kind', None),
    }


def _wrap_decision_entry(fn: Callable[..., Any]) -> Callable[..., Any]:
    """单决策入口包裹(遥测捕获):in-flight 守卫 → dseq 自增 → 原方法 → 信封+payload+sink 落盘
    → 决策标签槽操作(空动作清槽防陈旧 dtag)→ 原样返回;全程 best-effort,遥测故障不毒化决策返回值。
    决策入口抛异常的帧不落记录(异常照常上抛)。
    """

    @functools.wraps(fn)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        if getattr(self, '_decision_in_flight', False):
            return fn(self, *args, **kwargs)   # super() 嵌套内层:直通不记录
        self._decision_in_flight = True
        try:
            self._dseq_counter += 1   # 自增先于调用(构造清零;实例不跨局 → 按局天然清零)
            dseq: int = self._dseq_counter
            dtag = f'{self.STRATEGY_ID}:{dseq}'
            result = fn(self, *args, **kwargs)
            # payload 钩子异常降级 {}:遥测故障不可毒化决策返回值。
            try:
                payload = self.decision_payload(result)
            except Exception as e:  # noqa: BLE001  载荷故障降级,不毒化决策
                payload = {}
                log.debug(f'[cw-strategy] decision_payload skip: {e}')
            envelope = {
                'strategy_id': self.STRATEGY_ID,
                'schema_version': DECISION_RECORD_SCHEMA_VERSION,
                'dseq': dseq,
                'dtag': dtag,
                'entry': fn.__name__,
                'node': _node_envelope(self.gs),
                'ts': datetime.now().isoformat(timespec='seconds'),
                'emitted': [{
                    'op': type(result).__name__,
                    'reason': getattr(result, 'reason', ''),
                    'route_tag': getattr(result, 'route_tag', ''),
                }],
            }   # 键闭集不含 run_id——run_id 归 sink 落盘前补齐(策略包禁依 telemetry)
            sink = _DECISION_SINK
            if sink is not None:
                try:
                    sink({'envelope': envelope, 'payload': payload})
                except Exception as e:  # noqa: BLE001  记录层故障不毒化决策
                    log.debug(f'[cw-strategy] decision sink skip: {e}')
            try:
                if isinstance(result, CwActionObsParam):
                    # 空动作(两 scope 均不产回执)→ 主动清槽,防陈旧 dtag。
                    reset_decision_tag()
                else:
                    set_decision_tag(dtag)
            except Exception as e:  # noqa: BLE001  槽故障不毒化决策
                log.debug(f'[cw-strategy] decision tag slot skip: {e}')
            return result
        finally:
            self._decision_in_flight = False

    wrapper._decision_recorded = True   # 防双包标记(__init_subclass__ 检查)
    return wrapper


class CwStrategy(ABC, Generic[_TState]):
    """一整套货币战争局内打法(可替换的决策大脑)。
    终态契约:每局全新创建 Strategy(gs, config),实例不跨局;state 缺省 None(子类覆写
    _create_state 定制);rng 用 config.strategy_seed,None → 0 固定种子(禁静默改熵种子)。
    零参入口:决策输入一律 self.gs 自取;输出统一 CwAction 子类型,无 None。
    禁读 CurrencyWarMatch 六个流程态字段(opened_via/created_run_id/probed/locked_resume/
    locked_round/locked_sync_done)——构造签名无 Match 引用,结构性不可读。
    """

    # ===== 元数据(类属性;扫描时读,无 _const.py sidecar —— 策略比应用简单)=====
    STRATEGY_ID: str = ""        # 唯一 id(如 "default"/"aggressive_rush"),去重键;空 = 中间辅助 ABC 不注册
    STRATEGY_NAME: str = ""      # GUI 显示名(如 "内置默认策略")
    AUTHOR: str = ""             # 参赛者/作者
    VERSION: str = "0.1"         # 语义化版本
    DESCRIPTION: str = ""        # 一句话描述打法
    # 扫描器内部:True = 中间辅助 ABC,不注册;非展示元数据
    _abstract: bool = False

    def __init_subclass__(cls, **kwargs) -> None:
        """子类创建时对显式闭集内、定义于本类的决策入口包记录 wrapper(挂载点结构上不可漏报)。
        只包本类 __dict__ 里的实现;继承所得、abstract 声明、带 _decision_recorded 标记(防双包)的不包。
        """
        super().__init_subclass__(**kwargs)
        for name in DECISION_ENTRY_NAMES:
            fn = cls.__dict__.get(name)
            if (not callable(fn)
                    or getattr(fn, '_decision_recorded', False)
                    or getattr(fn, '__isabstractmethod__', False)):
                continue
            setattr(cls, name, _wrap_decision_entry(fn))

    # ===== 构造注入 =====

    def __init__(self, gs: GameState, config: CurrencyWarConfig) -> None:
        """每局全新创建(引导漏斗 ``cls(gs, config)`` 调用;实例不跨局)。
        state 经 _create_state 每局新建(缺省 None);rng 用 strategy_seed,None → 0 固定种子。
        """
        self.gs = gs
        self.config = config
        self.state = self._create_state()   # 经下方 setter 与 gs 宿主同源挂接
        seed = getattr(config, 'strategy_seed', None)
        self.rng = random.Random(seed if seed is not None else 0)
        # dseq = 决策序号,信封 dtag 的基数;in-flight 旗 = super() 嵌套链内层直通守卫。
        self._dseq_counter: int = 0
        self._decision_in_flight: bool = False

    @property
    def state(self) -> _TState | None:
        """策略器私有状态(实例属性)。setter 同步挂接 gs.strategy_state:
        state_of(gs) 经本挂接解析到同一状态对象——全局只许这一个状态对象,
        构造与事后重赋值都走 setter,不变量恒成立。
        """
        return self._state

    @state.setter
    def state(self, value: _TState | None) -> None:
        self._state = value
        with contextlib.suppress(AttributeError):
            # 状态容器为桩面(不可附着)→ 跳过;legacy session 形态仍可用。
            self.gs.strategy_state = value

    def _create_state(self) -> _TState | None:
        """策略器私有状态工厂钩子(缺省 None;子类覆写返回其私有状态类型,
        基类不感知具体字段)。生命周期 = 一局(实例不跨局 → 状态天然隔离)。"""
        return None

    def decision_payload(self, result: Any = None) -> dict:
        """决策载荷钩子(缺省 {} = 零载荷,子类覆写);wrapper 在原方法返回后调用,
        入参 result = 入口返回值,钩子异常降级 {}(不毒化决策返回值)。
        载荷只许两类来源:出口后 gs/state 现读、决策产物(词表动作字段与私有槽)透传;更细的量经私有 state 槽自存再读。
        """
        return {}

    # ===== 分画面决策入口 =====

    @abstractmethod
    def decide_prep_screen(self) -> CwAction:
        """备战画面黑板决策(单动作,None 停用;空动作发出 = CwActionObsParam
        scope='outer_loop' 返回主循环重新观察;环内重观察 = scope='in_place',原地续决策)。"""

    @abstractmethod
    def decide_shop_action(self) -> Action:
        """商店单动作决策(恒可用终结 = CwActionCloseShopParam,恒不 None)。观察帧缺失 =
        观察层失约,实现须抛错(禁静默按空态决策)。"""

    @abstractmethod
    def decide_invest_strategy(self) -> CwActionPickInvestStrategyParam | CwActionRefreshInvestCardsParam:
        """投资策略 3 选 1(候选读 ``gs.invest_strategy_opts`` 槽,离屏 None = 观察层失约抛错)。
        刷新建议 = CwActionRefreshInvestCardsParam;选卡 = CwActionPickInvestStrategyParam,两型互斥输出。"""

    @abstractmethod
    def decide_invest_env(self) -> CwActionPickInvestEnvParam | CwActionRefreshInvestCardsParam:
        """投资环境 3 选 1(选卡 = CwActionPickInvestEnvParam,屏别独立
        词表类;候选读 ``gs.invest_env_opts`` 槽;刷新建议 =
        CwActionRefreshInvestCardsParam 整组槽)。"""

    @abstractmethod
    def decide_supply(self) -> CwActionPickSupplyParam | CwActionRefreshSupplyParam:
        """补给选装备(候选读 ``gs.supply`` payload 槽;刷新建议 =
        CwActionRefreshSupplyParam 动作,非布尔位)。"""

    @abstractmethod
    def decide_encounter(self) -> CwActionPickEncounterParam | CwActionRefreshNodeOptionsParam:
        """遭遇选档(候选读 ``gs.encounter`` payload 槽;选档判据住策略层 mandate_v1/encounter_pick.decide;
        刷新建议 = CwActionRefreshNodeOptionsParam 动作,非布尔位)。"""

    @abstractmethod
    def decide_chimera_select(self) -> CwActionPickChimeraParam | CwActionRefreshChimeraParam:
        """奇兽花园招聘面板选奇美拉(候选读 ``gs.chimera_opts`` 槽;选档判据住策略层 mandate_v1/chimera_pick.decide;
        刷新建议 = CwActionRefreshChimeraParam 动作,同节点至多一次)。"""

    @abstractmethod
    def decide_dream_dance(self) -> CwActionSetDancePartnersParam:
        """梦境交织共舞弹窗选舞伴(候选读 ``gs.dream_dance_opts`` 槽;判据住 mandate_v1/dream_dance_pick.decide;
        输出 = 本帧要新点选的候选 1 基槽位集,已选满 = 空只确认)。"""

    @abstractmethod
    def decide_machinist_module(self) -> CwActionPickModuleParam:
        """机心巧匠改装弹窗选模组(候选读 ``gs.machinist_module_opts`` 槽;判据住 mandate_v1/machinist_module_pick.decide;
        输出 = 选定的候选 1 基槽位号;目标卡是否已选由流程侧按 machinist_module_selected_slot 比,不进策略)。"""

    @abstractmethod
    def decide_planner(self) -> CwActionPickPlannerParam:
        """银狼策划事件 3 选 1(候选读 ``gs.planner_opts`` 槽)。"""

    @abstractmethod
    def decide_star_tome(self) -> CwActionPickStarTomeParam:
        """星徽秘典四选一(候选读 ``gs.star_tome_opts`` 槽;返回动作子类型,
        handler 翻译既有点击链)。"""

    @abstractmethod
    def decide_box_card(self) -> CwActionPickBoxCardParam:
        """武装箱/节点弹窗装备卡 4 选 1(候选读 ``gs.box_card_names`` 槽;
        返回动作子类型)。"""

    @abstractmethod
    def decide_expert_invite(self) -> CwActionPickExpertInviteParam:
        """专家邀请函选卡(候选读 ``gs.expert_invite`` 弹窗载体槽;
        slot = 0 表现金为王,1..4 表卡位,值域见 CwActionPickExpertInviteParam 注)。"""

    # —— 备战画面子态处置区 ——
    # 合成确认浮层是备战画面 op 的优先特殊分支:浮层在场时先于一切备战动作。

    @abstractmethod
    def decide_synthesis_overlay(self) -> CwActionSynthesisConfirmParam | CwActionSynthesisCancelParam:
        """合成确认浮层处置(确认或取消,恰一个动作;坐标取 gs.synthesis_overlay 的
        ok_xy / cancel_xy,策略不自算坐标)。只在浮层在场(字段为读数结构)时被调用,
        画面 op 不拿字段旧值当触发条件;本入口不走备战画面的常规决策入口。"""


@dataclass
class CurrencyWarMatch:
    """运行时持有 strategy + session 的轻量结构,挂 ``ctx.cw_match``(子 op 都拿得到 ``self.ctx``)。
    CwLoop.__init__ 每局创建 → 挂 ctx → 局终置 ctx.cw_match = None(防跨局污染)。
    gs = 当局状态容器(ops 经 Match 取当局事实),performance = 观测统计(归框架侧)。
    """
    strategy: CwStrategy
    session: StrategySession
    gs: GameState | None = None   # 终态契约:当局状态容器正身(3.1 additive 缺省
                                  # None = 测试/防御路径旧构造容忍)
    performance: object | None = None
    # ===== 流程态字段 =====
    # opened_via/created_run_id/probed/manual 在容器建立时一次写入,运行内不再翻转
    # (重建判据走换容器,不翻旧容器字段);这些字段策略器禁读、不镜像进 GameState/StrategySession。

    # 开局方式事实:'new_game'=新局链专属画面见过,'takeover'=接管(兜底建/每次运行重建/防御兜底)。
    # 容器建立时一次写入,运行内不变;缺省 'new_game' = 漏传时不探新局(保守方向)。
    opened_via: str = 'new_game'
    # 建立本容器时的遥测 run_id,建立时一次写入(经 establish_new_match 建的恒非 None);
    # None = 外部装配直构(sim/测试裸构造,不经漏斗)。
    created_run_id: str | None = None
    # 探针去重标志:锁定裁决的识别性点击每容器恰一次。
    # takeover 容器首探前 False、探后置 True;new_game 容器恒 False。
    probed: bool = False
    # 本容器是不是手动局的对局上下文(手动局 = 不经 bot 的应用流程、由 agent 经 MCP 逐步调 op 打的局)。
    # 容器建立时一次写入:唯一写入端 = 开局原语 CwMatchContextBegin(建完置 True);
    # bot 主循环接管手动局容器时弃置重建,经 establish_new_match 建的恒为缺省 False。
    manual: bool = False
    # 锁定确认:探针零响应 → 跳过备战交互直接出战。
    # handle_init 重置 False;锁定确认置 True,出战成功置 False(锁解除)。
    locked_resume: bool = False
    # 锁定确认时的相位轮次(遥测/日志对照用,不参与判定;与 locked_resume 置 True 同帧写入,handle_init 重置 0)。
    locked_round: int = 0
    # 首战前备战同步步证据位。注意:不进 handle_init 重置——
    # 置 False 与锁定确认同帧配对,置 True 与发出核发出后写同帧配对;
    # 未经锁定确认的 Match 依赖字段初值 True。
    locked_sync_done: bool = True

    def __post_init__(self) -> None:
        # 策略器状态兜底附着:策略直用裸 session 而状态工厂已注册(mandate_v1 在场)→
        # 附着一具新建状态对象;第三方策略无工厂注册 → 保持 None(策略器惰性建)。
        from sr_od.application.currency_war.kernel.cw_strategy_session import (
            ensure_strategy_state_attached,
        )
        ensure_strategy_state_attached(self.session)


# : obs 读口注入槽(缺省关):清 obs 模块级 last-known-good 缓存的回调。
# : 分包依赖禁 decision→obs 直依,由装配点注入;未注入 = 跳过缓存清理
# : (状态隔离由 session 全量重建承担)。
_RESET_PHASE_ROUND_CACHE: Callable[[], None] | None = None


def set_obs_reset_hook(reset_phase_round_cache: Callable[[], None]) -> None:
    """装配点注入 obs 缓存清理回调(幂等,可重复调用覆盖)。"""
    global _RESET_PHASE_ROUND_CACHE
    _RESET_PHASE_ROUND_CACHE = reset_phase_round_cache


# : 策略遥测 sink 注入槽:决策信封落盘回调,缺省 None = 零写(单测零副作用)。
# : 策略包禁 import telemetry,槽位与写盘分离——写盘与 run_id 供给都归 telemetry 侧实现。
_DECISION_SINK: Callable[[dict], None] | None = None


def set_decision_sink(fn: Callable[[dict], None] | None) -> None:
    """装配点注入决策信封落盘回调(None = 关,幂等可重复覆盖)。"""
    global _DECISION_SINK
    _DECISION_SINK = fn


def discard_stale_match_container(ctx: SrContext, reason: str) -> bool:
    """把不该被沿用的 match 对象弃置(置 None):上一局异常路径残留的,或手动局建的——
    不弃置会被下一局误沿用作续跑判定,旧 session 的对账基准跨局带毒。弃手动局容器时先把那段
    运行记录收尾再弃(放函数体:调用点多,放调用点会漏)。True = 已弃置;False = 无残留。
    """
    match = getattr(ctx, 'cw_match', None)
    if match is None:
        return False
    # 遥测在函数体内导入(同 establish_new_match):本模块顶层导入不依赖遥测。
    if getattr(match, 'manual', False):
        from sr_od.application.currency_war.telemetry import (
            state as _telemetry_state,
        )
        _telemetry_state.close_open_run('abandoned', '弃置手动局容器')
    from one_dragon.utils.log_utils import log as _log
    _log.warning('[cw-entry] 弃置 match 状态容器(%s)', reason)
    ctx.cw_match = None
    if _RESET_PHASE_ROUND_CACHE is not None:
        _RESET_PHASE_ROUND_CACHE()
    return True

