"""货币战争 mandate_v1 策略器的状态对象(StrategyState):只放「换一个策略实现就不存在的字段」,一局内存活;框架只搬运引用,不读写它的内部。
kernel 经 ``kernel.cw_strategy_session.strategy_state_of`` 访问,不 import 本模块。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import Comp
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


@dataclass(frozen=True)
class ShopOpportunity:
    """未消费机会清单记录:判据通过但被资源拦下的牌。
    商店会话正常收工时写入,备战第 4 步入口拿它做解拦复核。
    """

    card_name: str    # 牌名(注册表规范名)
    blocked_by: str
    """拦因闭集:'bench_full'(席满;**零写入死键**——现行无写入端,闭集
    保留)| 'gold_short'(金不足池穷尽)| 'priority_insufficient'(优先级
    不足·席满语境;解拦轴 = 席位空出即失效)| 'priority_insufficient_
    gold'(优先级不足·金不足语境含叠加态;解拦轴 = 金位增量 ≥ 缺口
    绝对值 ∨ 重开店帧首评货架签名对比,shop_session 解拦分轴)。"""
    price: int        # 注册表价(金的解除线比对基准)
    order_class: str  # 买入序类(统一买入策略的序归属;值域随接入调用枚举)
    gold_snapshot: int | None = None
    """[索引定义] 记录时点金快照(priority_insufficient_gold 金位增量轴
    的基值;取值时机 = 让位评估帧现读会话金;写端 = shop 统一获取让位
    评估,其他键恒 None)。"""
    gold_gap: int | None = None
    """[索引定义] 虚拟金币缺口绝对值 = |记录时虚拟金币|(前缀空口径
    gold − cost;解拦线 = 金位增量 ≥ 本值;写端同上)。"""
    shelf_signature: tuple[str, ...] | None = None
    """[索引定义] 记录时点货架签名(当前牌面名集排序元组;重开店帧首评
    对比——签名不同 = 新货架必重评,记录销项;节点边界天然换货架必换
    签名;写端同上)。"""


@dataclass
class YieldPlanStep:
    """获取让位计划的单一步骤。
    ``kind``:'sell'(卖出 ``name`` 指定的角色)| 'deploy'(把板面驱到目标,``name`` 恒空)。
    """

    kind: str                # 'sell' | 'deploy'
    name: str = ''           # sell 类目标角色名;deploy 步骤恒 ''
    issued: bool = False
    """[索引定义] 卖出动作已发出待下帧对账(卖失败检测载体:issued ∧
    目标仍在场/在席 = 卖出执行层失败 → 计划失败出口;取值时机 = 动作
    发出帧置位,对账帧读后随游标推进)。"""


@dataclass
class YieldPlan:
    """获取让位的跨画面计划:商店决策时一次定好,备战照单执行、不重新验证。
    - ``steps``:先卖(末位先卖),席位语境再驱板面;纯金语境没有 deploy 步骤(``target_board`` = None)。
    - ``context``:'seat' | 'gold',决定执行失败时记哪个拒因键。
    - ``cursor``:执行游标 = 下一个未完成步骤的下标(0 基)。
    - ``node_stamp``:(plane, round_num),均 1 基;节点边界重置为主,戳不等即失效。
    """

    steps: list[YieldPlanStep] = field(default_factory=list)
    target_board: dict[str, tuple[str, int]] | None = None
    """目标板 T(统一部署搜索定型:名 → (排, 星),就位粒度
    名+排+星——部署定型消费接口契约;席位语境 =「当前 −
    前缀」定型板面〔与步 3 的「当前 + X」定型不同输入〕;
    纯金语境 = None)。"""
    context: str = 'seat'
    cursor: int = 0
    node_stamp: tuple[int, int] | None = None
    progress_mark: int = -1
    """[索引定义] 驱板步骤的最近观察进展度量(已就位名字数——名+排
    +星全对者;取值时机 = 计划执行期观察帧对账后现读;-1 = 尚未观察)。
    卡死检测数据源:连续 2 次重观察后本值不增(含无动作帧,DF-7/S7-9)
    = 驱板卡死 → 失败出口③(驱板卡死完整版契约,替换
    阶段 3 简化版)。"""
    stall_frames: int = 0
    """连续无进展重观察次数(驱板步骤卡死计数;进展恢复即清零;
    计数域 = 观察帧对账后,被第 0 步自救抢占的帧不累加也不清零)。"""
    pending_reobserve: bool = False
    """[索引定义] 拖动/重观察交替位(D8-1):True = 上帧已发
    统一拖动、本帧提案应返回 CwActionObsParam(in_place 环内重观察)
    后清位。取值时机 = 拖动发出帧置位 / obs 发出帧清位。"""


@dataclass
class StrategyState:
    """mandate_v1 策略器的一局状态:每局由工厂全新创建,局终随 session 销毁,禁止跨局复用实例。"""

    # ===== 方向 =====
    target_comp: Comp | None = None
    """锁定线槽(候选-锁定制的锁定产物,Comp 对象;None = 未锁定)。

    终态单写者 = ``session_scope.write_line_lock``(硬规则命中帧或时点
    兜底帧一次性写入,锁后只读——候选-锁定制无换目标;旧配方物化键
    已随配方决策层退役,无第二写者)。kernel 消费面经 ist.locked_comp
    派生缓存续读(session_scope 同步)。"""

    # 定型信号累积器(CommitSignals):只供遥测,决策不读
    commit_signals: object = None

    bridge_id: str | None = None                       # 当前桥线 id(None=无)

    # ===== 意向 =====
    v3_intention: object = None      # cw_intention.IntentionState(终局阵容锁定/撤销状态机)
    v3_core_names: set = field(default_factory=set)
    v3_last_intention_event: str = ''    # 意向事件去重(判读日志基准)
    v3_intention_key: tuple | None = None   # 意向状态机驱动轮键(段级重入守卫)

    # 策略行为观测计数,只做遥测;局终由 cw_loop 的收尾点整表读出
    cw4_counters: dict = field(default_factory=dict)

    # 发出会改变已穿装备网格的动作(穿装、工具)后置 True:下一决策帧先原位重观察一次再清位,
    # 免得读到陈旧的 owned_equip_xy。标志残留只会多一次无害的重观察。
    cw4_equip_xy_pending: bool = False

    # ===== 相位与镜像(每轮重算)=====
    # v3_phase 缺省 '' = 未观察;实战初值 'FORM' 由 create_session 写入,sim 直构的会话恒为 ''
    v3_phase: str = ''
    v3_form_ok: bool = False         # 镜像现读写端(write_shop_mirrors/sim 动作发出帧)
    v3_b_t: int = 0                  # 板面目标线支撑计数(每轮重算)
    v3_mirror_key: tuple | None = None  # 镜像族的轮键戳

    # 义务实花披露:只供遥测(键 sess_release_spent),决策不读;只计刷新的实花
    v3_release_spent: int = 0

    # A/B 注册表注入通道;None = 用缺省表
    v3_registry: object = None
    # 储备线披露:只供遥测(键 sess_reserve_cap),决策不读
    v3_reserve_cap: int = 0

    # 储备富余披露:只供遥测(键 sess_reserve_overflow),决策不读
    v3_reserve_overflow: int = 0
    # 义务预算披露:只供遥测(键 sess_release_budget)
    v3_release_budget: int = 0
    # 义务来源披露:只供遥测(键 sess_release_reason)
    v3_release_reason: str = ''
    # 披露字段的轮键戳:(位面, 轮),均 1 基,披露帧现读。
    # 键戳与当前 (位面, 轮) 不一致时,先把上面的披露字段清零再盖新戳。
    v3_disclosure_key: tuple[int, int] | None = None
    # 商店拒因遥测
    cw4_shop_rejects: dict = field(default_factory=dict)

    # 段序号:每个商店访问段、备战段的入口 +1,只作相等比较。
    # 上一段残留的停摆结论、帧动作记录按序号不等自动失效。
    cw4_segment_serial: int = 0
    # 腾席拒绝结论:(True, 段序号) = 本段全量推导得出腾席无候选,None = 无结论。
    # 序号不等于当前段序号即视为失效,重新推导。
    cw4_m2_stall_latch: tuple[bool, int] | None = None
    # 帧动作记录 token:(动作类型名, 段序号);decide_shop_action 入口读取后立即清除,
    # 防同一条记录被消费两次。首次进入或序号不等的帧默认全量重推导。
    cw4_frame_action_record: tuple[str, int] | None = None


    # 素材滞留首见轮账(名 → 首见帧轮次)
    cw4_stale_seen_rounds: dict = field(default_factory=dict)
    # 统一发出登记簿:名 → (买因, 登记轮)。
    # 属性名不能改:执行侧 cw_op_deploy 按这个名字读,改了会静默断掉。
    cw4_fuel_filler_stall_buys: dict = field(default_factory=dict)

    # 武装段受限访问旗:True = 本武装段已发出过受限访问意图,失武装帧复位;
    # 复位后再次武装仍命中时可以再访问一次。
    cw4_launch_spend_visited: bool = False

    # ===== 奇兽花园选择刷新 =====
    """[索引定义] 已发过刷新建议的节点键集,键 = ``gs.node_pos`` 的 (位面, 节点)(1 基位面号 /
    节点序号,与对局状态节点位置同一坐标系;位面/节点读不到时为 None);取值时机 = 策略器发刷新建议
    帧加键,同一节点内恒在。同节点至多建议一次刷新——即使点刷新后次数条形态是「置灰、文字不变」,
    也不会挂死。每局随状态对象新建 = 天然清零。"""
    chimera_refreshed_nodes: set[tuple[int | None, int | None]] = field(default_factory=set)

    # ===== 遭遇分支刷新 =====
    """[索引定义] 已发过分支刷新建议的遭遇节点键集,键 = ``gs.node_pos`` 的
    (位面, 节点)(1 基位面号/节点序号,与对局状态节点位置同一坐标系;位面/
    节点读不到时为 None);取值时机 = 策略器发刷新建议帧加键,同一节点内恒在。
    每个遭遇节点至多建议一次分支刷新——节点推进落账后节点键换新,可再建议;
    即使点刷新后次数条形态是「置灰、文字不变」,也不会挂死。每局随状态对象新建
    = 天然清零。"""
    encounter_refreshed_nodes: set[tuple[int | None, int | None]] = field(default_factory=set)

    # ===== 节点作用域键(新增的键必须登记进 session_scope._NODE_SCOPE_RESET_TABLE)=====
    # 最后正常收工处理的节点:(位面, 轮),均 1 基;None = 当前节点未处理。
    shop_handled: tuple[int, int] | None = None
    # 判据通过但被资源拦下的牌(按追加序);正常收工时写入,节点边界清空
    shop_opportunities: tuple[ShopOpportunity, ...] = ()
    # 上次执行边界重置的节点:(位面, 轮),均 1 基;None = 本局还没执行过边界处理
    node_boundary_last_pos: tuple[int, int] | None = None
    # 节点序位首次进入第 2 位面时置位,之后不复位(是历史事实,不进节点边界重置)
    plane2_started: bool = False

    # 待执行的让位计划:None = 无计划。非 None 时前置步先于第 1-9 步逐帧执行,
    # 计划没执行完不出战。
    yield_plan: YieldPlan | None = None
    # True = 本节点内让位「场上件」的路径已失败,重评时只走备战件;
    # 写 yield_plan 不会清它,所以单独成字段。
    x_path_failed: bool = False

    # 候选 top3 线名(分数降序),每帧重算;锁定阵容后清空并停算
    line_candidates: tuple[str, ...] = ()
    # 过渡候选槽:过渡条目名的有序元组(前 3 位),每个对局轮重算;终局锁定后清空
    transition_candidates: tuple[str, ...] = ()
    # 上次评估方向的证据签名:相同就跳过重算,节点边界置 None 强制重算
    line_eval_signature: tuple | None = None
    # P2 选卡侦测基线:P1 期间每帧覆写,进 P2 后冻结;None = 还没有任何重算帧。
    # 冻结后 active_strategies 相对它的增长,才算 P2 起拿到的新策略。
    # 不能改成进 P2 时才取快照,那样会把开局的三选一吞进基线。
    p2_pick_baseline: frozenset[str] | None = None
    # P2 起首次拿到新投资策略的单调旗标,置位后不清;靠 active_strategies 相对基线增长判出
    p2_strategy_pick_done: bool = False


    # ===== 金位读数与会话循环 =====
    # 真金的最优估计:商店会话入口实读锚定,之后由记账钩子增量维护;
    # None = 已失效,等待重新锚定。
    gold_ledger: int | None = None
    # 上次锚定金位时的商店访问段序号(对比 cw4_segment_serial);-1 = 本局还没锚定过
    gold_ledger_visit_serial: int = -1
    # 场况插件的会话累计额度:会话开始帧取快照 deploy_cap − deployed,买入时递减
    # (店内 deployed 不变,现读的话额度永远不减)。
    shop_plugin_budget: int = 0
    # 返利族 5 费购买计数(伴生入金:每购买 3 个 5 费角色 +3;局级单调)。
    shop_five_cost_buys: int = 0
    # 为读数而开店时置 True:这次会话没发出处理动作的话,收工不写商店会话标记
    shop_read_intent: bool = False
    # 本次商店访问是受限访问:它的关店不写商店会话标记
    shop_visit_restricted: bool = False
    # 本次会话内发出过买、卖、刷任一动作即 True,是收工时写不写商店会话标记的依据
    shop_session_processing: bool = False
    # 持有的 3 星角色名集快照,用来做合成结果的帧差检测
    held_3star_snapshot: dict = field(default_factory=dict)
    # 刷新提案被拒时的记忆:(节点序位, 金, 席位快照, 星级目标键);None = 无标记。
    # 重进商店时四项都没变就不再提刷新,金、席位、目标一变自然解锁。
    refresh_blocked: tuple | None = None

    # 部署定型的遥测槽(挑边差距的分量),只在决策帧出口有效:入口清、读后清;None = 无。
    # 键形见 sr-od-dev-currency-war skill 的 strategy/strategy-telemetry.md。
    deploy_margin: dict | None = None

    # 策略实现层的私有临时变量(原 session.memory):键名加模块前缀,不进遥测;
    # 高频共用或需要类型守卫的状态仍应升为具名字段。
    scratch: dict[str, Any] = field(default_factory=dict)


def state_of(session: StrategySession) -> StrategyState:
    """策略器侧的状态读口:取 ``session.strategy_state`` 并收窄类型。
    入参已是 StrategyState 时原样返回;是 None 或别的类型(裸构造的 session、没覆写 create_state 的第三方策略)时新建一个并写回 session。
    """
    if isinstance(session, StrategyState):
        return session
    st = getattr(session, 'strategy_state', None)
    if not isinstance(st, StrategyState):
        st = StrategyState()
        session.strategy_state = st
    return st


