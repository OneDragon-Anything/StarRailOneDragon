"""货币战争 统一动作词表 + 期望态推进机制面。
动作类型总和别名 ``CwAction``(union,非基类)+ 全动作类 + ``CW_ACTION_TYPES``
运行时元组 + ``action_key`` 幂等键函数同居此处,全仓动作单一坐标系真相源 = 本模块。
按位置指东西的动作参数一律画面物理槽位 1 基(字段名统一用 slot/src_slot/dst_slot,
与画面 area 序及 MCP extras 读数同基;上报层转 0 基 ``slot - 1`` 索引状态容器槽位表)。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

# ===== 旧路径转发(过渡 shim)=====
# 下列 import 同时是本模块自身运行时的供给面。
# 旧路径消费落库后删除本转发声明;禁新增旧路径消费。
from sr_od.application.currency_war.kernel.cw_bond_equips import (  # noqa: E402
    _recount_board,  # noqa: F401
)
from sr_od.application.currency_war.kernel.cw_deploy_logic import (  # noqa: E402
    board_unique_key,  # noqa: F401
)
from sr_od.application.currency_war.kernel.cw_economy import (  # noqa: E402
    REFRESH_COST_BASE,  # noqa: F401
    XP_CLICK_COST_FALLBACK,  # noqa: F401
    bench_char_cost,  # noqa: F401
    sell_refund,  # noqa: F401
    xp_apply_clicks,  # noqa: F401
    xp_clicks_to_level,  # noqa: F401
)
from sr_od.application.currency_war.kernel.cw_exec_state import (  # noqa: E402
    BENCH_CAPACITY,  # noqa: F401
    DEPLOYED_BACK_CAPACITY,  # noqa: F401
    DEPLOYED_CAPACITY,  # noqa: F401
    DEPLOYED_FRONT_CAPACITY,  # noqa: F401
    PlaneNodeLedger,  # noqa: F401
    fill_boss_by_position,  # noqa: F401
    get_node_ledger,  # noqa: F401
    ledger_node_type,  # noqa: F401
    ledger_update_plane,  # noqa: F401
)
from sr_od.application.currency_war.kernel.cw_merge_simulate import (  # noqa: E402
    _apply_full_bench_merge_buy,  # noqa: F401
    count_merge_material_blocked,  # noqa: F401
    merge_buy_completes,  # noqa: F401
    merge_buy_k,  # noqa: F401
    merge_material_reject_reason,  # noqa: F401
    merge_material_stale_names,  # noqa: F401
    same_star_count,  # noqa: F401
    star_base_copies,  # noqa: F401
    will_merge_on_buy,  # noqa: F401
)
from sr_od.application.currency_war.kernel.cw_run_allocator import (  # noqa: E402
    MatchOutcome,  # noqa: F401
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        ShopCard as ContainerShopCard,
    )


@dataclass
class ShopCard:
    """商店一张牌。"""
    x: int               # 牌位中心 x(购买点击坐标)
    # [索引定义] 商店牌行物理槽位 1-5(1 基,= screen_info「商店牌-N」序,进店观察帧快照);0 = 未知。
    # 牌行定长 5 格,payload 是紧凑列表(空槽跳过),紧凑下标 ≠ 物理槽位——点击按本槽号取「商店牌-slot」坐标。
    slot: int = 0
    faction: str = "?"   # 阵营(OCR);未知 "?"
    name: str = ""       # 角色名(OCR);未知 ""
    cost: int = 0        # 费用(OCR);未知 0(eval 按默认 3 估,详见 cw_decisions)
    star: int = 1        # 商店里已是几星
    # 费用信源:'badge'=画面费用徽章直读(读数=实付价,星级=读数÷roster 费的倍数 {1,3,9}→1/2/3★);
    # 'roster'=roster 查表(sim/replay 构造路径缺省);'roster_fallback'=徽章失读退回查表按原费用记 1★。
    cost_source: str = 'roster'
    # 牌面右上角红「试用」标签命中 = True;只如实标记形态,不影响点击/费用,买不买归策略侧。
    trial: bool = False
    # 卡类:'character'=角色卡(缺省);'aha_equip'=阿哈装备卡(name=装备名、faction 恒 ''、star 恒 1);
    # 'aha_special'=特殊效果卡(name=效果名原文、faction 恒 ''、star 恒 1)。
    # 消费方按本字段分派,未知的值按角色卡旧语义处理会读不到立绘身份,先判本字段。
    card_type: str = 'character'


# ===== 统一词表(动作类全集) =====
# 本族按位置指东西的槽位字段一律 1 基画面物理槽位(bench 1-9 / front 1-4 / back 1-N,
# 与 screen_info area 序及 extras 读数同基;槽位表恒稳——卖出/移位置 empty/None 不移位,上报层转 0 基 slot - 1)。

# route_tag = 策略内部路由键(发出分支的构造事实),只回答「该次落地该不该清 S1 开店标志」;
# 非卖出资格依据,检查器不得采信为放行证据;值域 = m4_fuel_sell / interest_prep,缺省 ''。
# action_key_exclude metadata = 不入动作实例键。


@dataclass
class CwActionBuyCardParam:
    """买牌:买商店牌行里第 ``slot`` 槽的那张牌。
    ``expect`` = 代际防线:提案时那一槽的牌名,'' = 不校验。参数只带槽位,
    提案指向的槽里换成别的牌也对得上,过期提案(刷新后仍按旧帧买)会直接买下
    槽里现在的牌——这道防线靠它保住。策略生产点构造时传 ``expect=牌名``,agent 不传。
    """

    # [索引定义] 商店牌行物理槽位 1-5(1 基,= 状态容器 shop 牌面 cards 下标 + 1,与「商店牌-N」area 序同基);
    # 取值时机 = 生成期快照,执行期按 expect 重校验牌名,空槽或认不出时构造买牌 op 报 `ValueError`。
    slot: int
    # [索引定义] 防线字段:提案时目标槽的牌名('' = 不校验);
    # 写入端 = 策略生产点 mandate_v1/shop.py::_emit_buy(传牌名);agent 直调不传。
    expect: str = ''
    reason: str = ''  # 买入分类(line/bridge_seed/p2_core/pair/engine/board_focus/emergency/swap/plan;''=未标)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionBuyCardParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)

    def card_of(self, gs: GameState) -> ContainerShopCard:
        """被买的牌 = 对局状态商店牌面里第 ``slot`` 槽的内容牌。
        定位一律以位置为准,牌对象自带的 ``slot`` 属性不校验(快照恢复路径读旧扁平卡字典时它可能是 0 或过期值);空槽/认不出/越界 → 断言(调用方零点击);要不抛异常的取法用 ``card_of_or_none``。
        返回状态容器版的牌对象(读屏产出的帧版牌进对局状态前已转换)。
        """
        card = self.card_of_or_none(gs)
        if card is None:
            raise AssertionError(
                f'商店牌槽 {int(self.slot)} 没有可买的牌(空槽 / 认不出 / 越界)')
        return card

    def card_of_or_none(self, gs: GameState) -> ContainerShopCard | None:
        """被买的牌,取牌条件与 ``card_of`` 完全一样;空槽/认不出/越界时返回 ``None``、不抛
        (``card_of`` 的不抛取法,唯一调用方是它)。"""
        payload = gs.shop.value
        slots = payload.cards if payload is not None else []
        slot = int(self.slot)
        target = slots[slot - 1] if 1 <= slot <= len(slots) else None
        if target is None or target.kind != 'content' or target.card is None:
            return None
        return target.card


@dataclass
class CwActionSellBenchParam:
    """bench 卖出动作。
    [坐标系] slot = 备战栏物理槽位 1-9(1 基,定长 9 槽;对应状态容器 ``BenchView.slots[slot - 1]``,与 ``extras.bench.slots`` 同基零换算)。
    ``income`` = 创建时的预期回金(策略侧按 sell_refund 算,账本/经济对账消费),未传 = None——它是记录不是指令,sim 侧不读此字段。
    ``expect`` = 提案时该槽内容的期望名(char_id),'' = 不校验;不符 → no-op + stale_proposal。
    """
    slot: int
    # [索引定义] 备战栏物理槽位 1-9(1 基,定长 9 槽,对应 BenchView.slots[slot - 1],空槽 empty);
    # 取值时机 = 生成期=执行期恒稳(卖出置 empty 不移位)。
    income: int | None = None   # 创建时预期回金(sell_refund 口径;None=未标)
    expect: str = ''           # 代际校验期望名(''=不校验,不符→拒绝)
    reason: str = ''           # 卖出通道记录字段(记录非指令,仿 CwActionLevelUpParam.auth_basis 形态;
    # ''=未标)。支撑值 = SELL_BENCH_REASONS 通道键(纯归因);
    # line_switch_collapse 兼孤儿证明标记(豁免键集 = SELL_BENCH_ORPHAN_REASONS)。
    convert_reason: str = ''   # 转化类豁免分键(结构化证明键):
    # 值域 ⊂ SELL_BENCH_CONVERT_REASONS:腾席牺牲 fuel_victim_protect_demoted 与筹资变现两键;
    # 仅放行位填写,''=未标恒不豁免;line_switch_collapse 不入本字段(孤儿证明留在 reason)。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionSellBenchParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


# 同轮买后卖检查的转化类豁免键集:'' 缺省恒不豁免,禁全开;生产发出点现无本字段填充写点。
# fuel_victim_protect_demoted = M4 腾席垫件牺牲;两个 funding_* 键 = 筹资变现;
# line_switch_collapse = 线账闭合孤儿清算(兼孤儿证明标记,打标现役留在 reason)。
SELL_BENCH_CONVERT_REASONS: frozenset[str] = frozenset({
    'fuel_victim_protect_demoted',
    'funding_support_stall_convert',
    'funding_hold_liquidated',
    'line_switch_collapse',
})


# 卖出动作发出点 reason 支撑键的值域闭集(值 = 通道名);新增发出点先在此登记再接入调用。
SELL_BENCH_REASONS: frozenset[str] = frozenset({
    'line_switch_collapse',     # 线账闭合孤儿清算(证明打标制)
    'm4_fuel_sell',             # M4 腾席/压牌库溢出清位(腾席分支构造事实)
    'interest_prep',            # 凑利息卖出(金位缺口触发;十段工序第 8 步节末凑利息承继同键)
    'funding_support',          # 支付筹资卖出(义务买金币位保障)
    'self_rescue_sell',         # 溢出告警自救卖出(十段工序第 0 步态 3;自救扩展面)
    'ore_make_room',            # 晶矿腾位垫件卖出(十段工序第 3 步;垫件谓词过滤后取价值最小)
    'shop_swap',                # 席满买入六步流程卖旧(置换账替换后的在役取用通道;
                                # 键名沿用旧场景机制名,现役 = 六步流程卖旧的发出登记值)
})


# 同轮买后卖检查的孤儿豁免键集,与 SELL_BENCH_REASONS 是两个独立闭集:
# 两集当前同值但语义不同源,登记门新增键不得静默放大本豁免面。
# 当前值 = line_switch_collapse(线账闭合孤儿清算证明标记)。
SELL_BENCH_ORPHAN_REASONS: frozenset[str] = frozenset({
    'line_switch_collapse',
})


@dataclass
class CwActionLevelUpParam:
    cost: int | None = None
    # 一次「购买经验」单击的花金(None = 动作 op 按对局状态现算单击价)。
    # 上报按 cost × clicks 直写金币数,调用方照旧帧手填的价会在下一帧制造假失配。
    clicks: int = 1
    # 购买击数(整批发出形态,执行器按本字段连点);缺省 1 = 单击形态。
    auth_basis: str = ''
    # 授权依据记录字段(非指令,执行层不读):放行时由动作发出点写入,
    # 值域 'stay_gate'=带下界>等级升级 / 'natural'=无未完成星级目标自然升级;''=未接入调用路径。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionLevelUpParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionRefreshShopParam:
    cost: int = 0    # 刷新花费(实机 OCR 补)
    # 触发源记录字段(非指令,执行层不读):'r1'=利息线门 R1;
    # 'must_spend_r1_yielded'=富余段内 R1 切分线(核算账降排序 yielded 支);''=未标(缺省)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionRefreshShopParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionCloseShopParam:
    """关店终结动作:商店画面的恒可用终结 op——「无动作可做」时策略器选它收尾。
    执行 = CwActionCloseShopOp 点画面档「按钮-商店开关」中心后返回主循环;
    期望态随终结作废,由下一次入口观察重建。
    """
    reason: str = ''   # 账本 reason(''=默认)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionCloseShopParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickEventParam:
    """选事件选项(遭遇/补给等事件面单选;投资两屏 = 屏别独立词表类)。
    ``refresh`` 是纯建议(布尔 = ``refresh_slots`` 非空):是否真刷由 handler 决定
    (逐槽计数现读 >0 才点;刷新失败/次数 0 → 照常选当前最优,失败安全)。
    """
    slot: int
    # [索引定义] 事件选项物理槽位 1 基(画面选项序左→右 1 起,cw_node_obs 读取时已按左→右排序);
    # 取值时机 = 生成期快照(执行期 handler 按同一画面序点选,选项集变化时以画面为准)。
    reason: str = ""
    refresh: bool = False
    refresh_slots: tuple[int, ...] = ()
    # [索引定义] 逐卡刷新槽位 1 基(画面选项序左→右 1-3,同 slot 坐标系);取值时机 = 生成期快照。
    # 无现役生产端(刷新建议载体 = CwActionRefreshInvestCardsParam),字段保留。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})


@dataclass
class CwActionSellDeployedParam:
    """卖场上单位(deployed 生命周期开口)。[索引/坐标定义]
    row: 上阵排别 'front'/'back' 画面物理排,生成期=执行期恒稳。
    slot: 排内 1 基画面物理槽位(front 1-4 / back 1-N 随 back_capacity_of 动态 6-9,扩格帧后排 7-9 可直卖;
    空槽 None,卖出置 None 不移位)。
    back_slot_count: 后排槽位画面物理总数(6-9),生成期快照(发出点 back_capacity_of 现读);不传时动作 op 取对局状态 back_layout 的观察值,没有观察值带原因失败。
    """
    row: str
    # [索引定义] 上阵排别('front' 前排 / 'back' 后排,画面物理排);生成期=执行期恒稳(卖出置 None 不移位)。
    slot: int
    # [索引定义] 排内画面物理槽位 1 基(front 1-4 / back 1-N,N 随 back_capacity_of 现读 6-9);
    # 对应 DeployedView 子表 slot - 1;取值时机 = 生成期=执行期恒稳(卖出置 None 不移位)。
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;row == 'front' 时忽略。
    income: int | None = None  # 预期回金(sell_refund 口径;None=未标;记录非指令,同 CwActionSellBenchParam)
    reason: str = ''           # 账本 reason(如 'evict_replaced'/'plugin_recycle')
    expect: str = ''  # 遥测观测字段(降级:记录生成期期望名供判读对照,不再承担拦截漂移职责
                               # 校验保留——名不符仍是跨代际提案的拒绝信号)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionSellDeployedParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionMoveUnitParam:
    """统一拖动(全域移动:front/back/bench 任意源 → 任意目标);拖拽语义 = 目标空 = 放置,有角色 = 交换,越界 = fail-closed 拒发。
    [索引/坐标定义] src_slot/dst_slot: 三域一律 1 基画面物理槽位(front 1-4 / back 1-N 动态 / bench 1-9,
    对应状态容器槽位表 slot-1;生成期=执行期恒稳,卖出/移位置 None/empty 不移位)。
    back_slot_count: 后排槽位画面物理总数(6-9),生成期快照(back_capacity_of 现读);不传时动作 op 取
    对局状态 back_layout 的观察值,没有观察值带原因失败。
    """
    src_domain: str
    # 源域('front'|'back'|'bench')
    src_slot: int
    # [索引定义] 三域一律 1 基画面物理槽位(front 1-4 / back 1-N 动态 / bench 1-9);
    # 取值时机 = 生成期快照(发出点从状态容器读口现取,执行与上报按同一坐标直址)。
    dst_domain: str
    dst_slot: int
    # [索引定义] 同 src_slot(三域一律 1 基画面物理槽位);取值时机 = 生成期快照。
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;src/dst 域均非 back 时忽略。
    reason: str = ''   # 归因记录字段(非指令;''=未标)
    expect: str = ''   # 代际校验期望名(''=不校验,不符→拒绝;源槽
    #             期望名——与 CwActionSellBenchParam.expect 同形)
    force: bool = False  # 是否允许强制部署(False=按角色前后台站位限制拦截错排并返回失败;True=跳过站位校验强行拖拽)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionMoveUnitParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


Action = (CwActionBuyCardParam | CwActionSellBenchParam | CwActionLevelUpParam | CwActionRefreshShopParam | CwActionCloseShopParam
          | CwActionSellDeployedParam | CwActionMoveUnitParam)


# ===== 统一词表·备战域动作 =====
# 装备源件按 item_name 机械现读定位(坐标不入动作——装备网格 reflow 会使坐标失真,
# 名字定位是唯一稳定依据);角色目标 row ∈ 'front'|'back',slot = 画面物理槽位 1 基,生成期快照。

def _points_from_json(raw: object) -> tuple[tuple[int, int], ...]:
    """JSON 形态的坐标点列表 → 整数对元组(拾晶矿 ``points`` 用)。
    合法形态 = 二维列表,每个点 ``[x, y]`` 两个整数(1080p 画面坐标);bool 不算整数。
    转不成 → ValueError,文案带可用值(调用方照着改)。
    """
    if not isinstance(raw, (list, tuple)):
        raise ValueError(
            f'points 必须是坐标点列表,如 [[1300, 400], [1450, 430]];收到 {raw!r}')
    out: list[tuple[int, int]] = []
    for i, pt in enumerate(raw, start=1):
        ok = (isinstance(pt, (list, tuple)) and len(pt) == 2
              and all(isinstance(v, int) and not isinstance(v, bool) for v in pt))
        if not ok:
            raise ValueError(
                f'points 第 {i} 项必须是 [x, y] 两个整数(1080p 画面坐标),'
                f'如 [1300, 400];收到 {pt!r}')
        out.append((int(pt[0]), int(pt[1])))
    return tuple(out)


@dataclass
class CwActionCollectOreParam:
    """点晶矿(坐标参数化机械动作:载荷 = 有序晶矿坐标点击列表)。
    ``points`` = 按点击顺序排列的晶矿心坐标 (x, y)(1080p 游戏空间)。
    挑选逻辑(大晶矿优先/上界截断)归决策侧 :func:`cw_prep_actions.select_ore_clicks`;
    执行器纯机械逐个点,零读屏零排序。
    """
    points: tuple[tuple[int, int], ...] = ()
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionCollectOreParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict);``points`` 的每个点从列表转成整数对,
        转不成抛带可用值的 ValueError。"""
        return action_param_from_dict(
            cls, {**d, 'points': _points_from_json(d.get('points', ()))})


@dataclass
class CwActionSynthesisConfirmParam:
    """确认合成(点合成确认浮层上的 ✓ 一次;浮层收起,合成产物入库);本动作只按坐标点一下,不读屏、不验证;
    终结动作——点击没生效时下一帧仍读到浮层,会再进一次这个动作。[索引/坐标定义]
    cx/cy: 坐标系 = 1080p 全局像素(✓ 按钮中心);取值时机 = 观察帧现读(框架跑局 = 状态容器
    synthesis_overlay 的 ok_xy,由观察上报写入;MCP 直接调用 = 当帧 extras 的 synthesis_overlay.ok_xy,读完即用);
    写入端 = 观察上报(策略器不自算坐标)。op 只守卫坐标非负且在画面内,不做落点前校验。
    """
    cx: int         # 1080p 点击点 x(✓ 按钮中心)
    cy: int         # 1080p 点击点 y(✓ 按钮中心)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionSynthesisConfirmParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionSynthesisCancelParam:
    """取消合成(点合成确认浮层上的 ✕ 一次;浮层收起,材料不动)。

    与 ``CwActionSynthesisConfirmParam`` 同构,坐标换成取消按钮 ✕ 的中心
    (``cancel_xy``);坐标系、取值时机、写入端同前,不赘述。
    """
    cx: int         # 1080p 点击点 x(✕ 按钮中心)
    cy: int         # 1080p 点击点 y(✕ 按钮中心)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionSynthesisCancelParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionOpenBoxParam:
    """开简易武装箱(点「武装箱开启位-N」开启钮 → 弹武装箱四选一;弹窗期箱仍占席,选完才离席);
    点完开启本动作即终结返回主循环,武装箱选择画面由外循环分发 CwScreenBoxPick 选卡。
    slot 必填(None 语义已废除):缺 slot 键 = from_dict 构造面 TypeError;显式传 null = 构造 op 时抛 `ValueError`。
    MCP 直调传参双口径任一:①当帧 extras bench.slots 中 kind='supply_box' 槽的下标 + 1;
    ②当帧 extras armory_boxes 元素的 slot 字段直接传(无需 +1,与口径①同一物理槽位号语义等价)。
    """
    slot: int  # [索引定义] 备战栏画面物理槽位 1 基(area 序);取值时机 = 生成期快照,发出点按 bench kind='supply_box' 槽现算
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionOpenBoxParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionOpenTomeParam:
    """开秘密典籍(点槽一次即开:单击即弹星徽四选一;弹窗期典籍仍占席,选完才离席;
    外循环分发 CwScreenBookcard 接管选卡,非终结动作)。秘密典籍道具占备战席 1 槽(类补给箱)。
    slot 必填(None 语义已废除):缺 slot 键 = from_dict 构造面 TypeError;显式传 null = 构造 op 时抛 `ValueError`。
    MCP 直调传参 = 当帧 extras bench.slots 中 kind='tome' 槽的下标 + 1
    (注意与 OpenBox 的 kind='supply_box' 不同串)。
    """
    slot: int  # [索引定义] 备战栏画面物理槽位 1 基(area 序);取值时机 = 生成期快照,发出点按 bench kind='tome' 槽现算
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionOpenTomeParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionOpenBookcardParam:
    """开书册卡(点槽「开启」→ 弹专家邀请函五选一;开卡即腾席);书册卡 = 备战席占槽道具,
    弹窗由外循环分发 CwScreenExpertInvite 选卡,本动作终结(返回主循环重新观察)。
    slot 必填(None 语义已废除):缺 slot 键 = from_dict 构造面 TypeError;显式传 null = 构造 op 时抛 `ValueError`。
    MCP 直调传参 = 当帧 extras bench.slots 中 kind='bookcard' 槽的下标 + 1。
    """
    slot: int  # [索引定义] 备战栏画面物理槽位 1 基(area 序);取值时机 = 生成期快照,发出点按 bench kind='bookcard' 槽现算
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionOpenBookcardParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


# ===== 动作参数 JSON 通道构造(MCP run_operation from_dict 共享形态)=====

def action_param_from_dict(cls, d: dict):
    """动作参数 dataclass ← dict(MCP run_operation JSON 通道的共享构造形态):
    只取已声明字段、未知键忽略、缺字段落 dataclass 默认值。
    坐标是跨进程契约,直调方按 action-op.md §5 各 op docstring 传参。"""
    import dataclasses

    known = {f.name for f in dataclasses.fields(cls)}
    return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class CwActionWearEquipParam:
    """穿装备(装备库 owned 件 → 目标角色物理槽位;显式起点坐标 + 半固定槽位,op 机械面零读屏零定位)。
    op 上报实际动过的坐标(src_cx/src_cy),记账层按坐标伴随域 gs.owned_equip_xy 反查装备名记账,名称字段零消费(纯日志);
    反查不到 = 记账拒单(wear_item_xy_unresolved),拒单后禁止补拖。[索引/坐标定义]
    src_cx/src_cy: 1080p owned 装备条目格心,发出面决策帧坐标伴随域快照(MCP 直调 = 当帧 extras.owned_equips 元素 cx/cy,读完即用);
    slot: 排内 1 基画面物理槽位(前排 1-4/后排 1-N 非列表下标),生成期快照,记账面兼目标定位键(槽空 = 拒单)。
    """
    src_cx: int         # 1080p 拖拽起点 x(owned 装备条目格心;兼记账反查键)
    src_cy: int         # 1080p 拖拽起点 y(owned 装备条目格心;兼记账反查键)
    row: str            # 'front' | 'back'(见上方通用坐标系声明)
    slot: int           # 画面物理槽位 1 基(前排 1-4 / 后排 1-N)
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行忽略。
    item_name: str = ''   # 语义参数(纯日志,机械面与记账面均零消费,可省)
    char_name: str = ''   # 语义参数(纯日志,机械面与记账面均零消费,可省)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionWearEquipParam:
        """dict → 动作实例(MCP run_operation JSON 通道;只取已声明字段,
        未知键忽略,缺字段落默认值——形态单一源 = cw_replay_reader.from_dict)。"""
        import dataclasses

        known = {f.name for f in dataclasses.fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


# equip 目标的装备栏槽位号边界(三条各管一段,各有各的放行条件,不并成一个名单):
# 左列 = 槽位号 10..15:机器拖拽放到左列格会被游戏认成同一行右列的装备(行对、列错),原因未查清
# (T-500),查清以前先拦,防拖错件、记错账;查清以后放开只改 EQUIP_TGT_LEFT_COLUMN_SLOT_MIN;
# 材料带 = 槽位号 1..3:那一行只放消耗品,装备从行 2 起,没有一件工具的装备目标会落在那里,
# 拖过去游戏怎么处理没有实机样本,拿不准就拒,样本出来再定放不放(改回把 MAX 改 0)。
# 左列、材料带、同格三条只在实机判(模拟局占位槽位号没有几何意义)。
EQUIP_BAR_SLOT_MAX: int = 15
EQUIP_TGT_LEFT_COLUMN_SLOT_MIN: int = 10
EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX: int = 3


@dataclass
class CwActionFurnaceUseParam:
    """冶金炉(双模式:源 = 装备栏槽位号 src_slot;equip 模式目标 = 装备栏槽位号 slot,char 模式目标 = row/slot + back_slot_count)。
    记账层:源 = 逐格伴随读数 gs.owned_equip_cells 按槽位号取格,equip 目标 = 同一读数按槽位号取格;
    名字 op 从对局状态自读(参数面无名字字段)。
    反查不到 = 记账拒单(源键 tool_src_slot_unresolved / equip 目标键 tool_target_slot_unresolved),拒单后禁止补拖。
    target_kind='equip':拖装备 = 原地变异同类型随机;'char':拖角色 = 全拆 + 每件变异随机(变异面不走获得链不触发获得回调)。
    [索引/坐标定义] src_slot 与 slot 双义:src_slot = 装备栏 1 基槽位号 1..15(必填,0 = 非法值构造期拒;
    与目标同格实机构造期拒);equip 分支 slot = 装备栏 1 基槽位号 1..15(0 = 未传哨兵,必填;与源同格、
    左列 10..15、材料带 1..3(见 EQUIP_TGT_LEFT_COLUMN_SLOT_MIN / EQUIP_TGT_MATERIAL_TRAIL_SLOT_MAX)实机构造期拒);
    char 分支 slot = 排内 1 基画面物理槽位。
    """
    target_kind: str    # 'equip' | 'char'(作用对象模式;值域封闭)
    src_slot: int       # 源槽位号 = 装备栏 1 基槽位号 1..15(必填);工具和装备同一坐标系,取值时机 = 动作发出前最近一次读屏(装备栏每拖一次会重排,连用多件每件前重读)
    row: str = ''        # target_kind='char':见上方通用坐标系声明;equip 分支必须为空
    slot: int = 0        # equip 分支:装备栏 1 基槽位号 1..15,0 = 未传;char 分支:排内画面物理槽位 1 基
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行与 equip 分支忽略。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionFurnaceUseParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPrivilegeCardUseParam:
    """特权赋予卡(两条分支;源 = 装备栏槽位号 src_slot,equip 模式目标 = 装备栏槽位号 slot,
    char 模式目标 = row/slot + back_slot_count;字段坐标定义同 CwActionFurnaceUseParam)。
    反查不到 = 记账拒单零写,拒单后禁止补拖(拒单码同 CwActionFurnaceUseParam 族)。
    target_kind='equip'(库存分支,现役执行分支):按槽位号取格反查产物件名替换为对应·特权名
    (映射 = cw_effect_inventory.privilege_counterpart);'char'(拖角色入账分支)不支持——收到 char 分支 = 零写留存证据(tool_privilege_worn_unsupported)。
    """
    target_kind: str    # 'equip' | 'char'(值域封闭,同 CwActionFurnaceUseParam)
    src_slot: int       # 源槽位号 = 装备栏 1 基槽位号 1..15(必填);同 CwActionFurnaceUseParam
    row: str = ''        # target_kind='char':见上方通用坐标系声明;equip 分支必须为空
    slot: int = 0        # equip 分支:装备栏 1 基槽位号 1..15,0 = 未传;char 分支:排内画面物理槽位 1 基
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行与 equip 分支忽略。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPrivilegeCardUseParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionWrenchUseParam:
    """拆装扳手(源 = 装备栏槽位号 src_slot)+ row/slot 半固定(+ back_slot_count):target = 角色槽位
    (取下该角色全部穿戴,装备归属面回区);工具消耗品 −1。上报 = 两笔 logic 合并写
    (equips 严格移除工具 ∧ 追加穿戴件;行域穿戴清空)。源键反查不到 = 记账拒单(tool_src_slot_unresolved),拒单后禁止补拖。
    [索引/坐标定义] src_slot 同 CwActionFurnaceUseParam;slot: 排内 1 基画面物理槽位(前排 1-4/后排 1-N),生成期快照,记账面兼目标定位键;
    back_slot_count: 后排槽位画面物理总数(6-9);不传时动作 op 取对局状态 back_layout 的观察值,没有观察值带原因失败;front 行忽略。
    """
    src_slot: int       # 源槽位号 = 装备栏 1 基槽位号 1..15(必填);同 CwActionFurnaceUseParam
    row: str            # 见上方通用坐标系声明
    slot: int           # 画面物理槽位 1 基
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行忽略。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionWrenchUseParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPrecisionWrenchUseParam:
    """精密拆装扳手(参数面三分法同 CwActionWrenchUseParam):target = 角色槽位
    (同拆装扳手);无限次用,工具库存面不递减(equips 不移除工具)。
    源键解析仅作记账 evidence 归因——解析不到不拒单(行域清空照写 +
    evidence 注记 tool_src_slot_unresolved 形态),否则物理卸装无账。
    [索引/坐标定义] 逐字段同 CwActionWrenchUseParam。
    """
    src_slot: int       # 源槽位号 = 装备栏 1 基槽位号 1..15(必填;记账 evidence 归因键);同 CwActionFurnaceUseParam
    row: str            # 见上方通用坐标系声明
    slot: int           # 画面物理槽位 1 基
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行忽略。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPrecisionWrenchUseParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionStaffProjectorUseParam:
    """员工投影仪(投影仪按型号两类之一;参数面三分法同 CwActionWrenchUseParam):
    target = 角色槽位(在备战席创造该角色 1 星复制);费用门 = 3 费及以下,
    门由动作发出点判据面覆盖。上报 = 复制走获得链 ``gain_character``
    (落位 → 3 合 1 升星判断)+ equips 严格移除工具。
    [索引/坐标定义] 逐字段同 CwActionWrenchUseParam。
    """
    src_slot: int       # 源槽位号 = 装备栏 1 基槽位号 1..15(必填);同 CwActionFurnaceUseParam
    row: str            # 见上方通用坐标系声明
    slot: int           # 画面物理槽位 1 基
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行忽略。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionStaffProjectorUseParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPerfectProjectorUseParam:
    """完美投影仪(投影仪按型号两类之二;参数面三分法同 CwActionWrenchUseParam):
    target = 角色槽位(同员工投影仪但无费用门;上报同走获得链)。
    [索引/坐标定义] 逐字段同 CwActionWrenchUseParam。
    """
    src_slot: int       # 源槽位号 = 装备栏 1 基槽位号 1..15(必填);同 CwActionFurnaceUseParam
    row: str            # 见上方通用坐标系声明
    slot: int           # 画面物理槽位 1 基
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行忽略。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPerfectProjectorUseParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionLuckyTokenUseParam:
    """好运令牌(参数面三分法同 CwActionWrenchUseParam):拖到角色 → 从其推荐进阶装备中获得一件。
    现役 fail-closed 永不进准入(cw_equip_env.evaluate_tool_actions rc_missing 拒因已登记),
    动作发出点禁无判据发出;上报侧 = 零写留存证据(tool_token_not_admitted 注记)。
    [索引/坐标定义] 逐字段同 CwActionWrenchUseParam。
    """
    src_slot: int       # 源槽位号 = 装备栏 1 基槽位号 1..15(必填);同 CwActionFurnaceUseParam
    row: str            # 见上方通用坐标系声明
    slot: int           # 画面物理槽位 1 基
    back_slot_count: int | None = None
    # [索引定义] 后排槽位画面物理总数 n(6-9,布局档键域);取值时机 = 生成期快照(发出点 back_capacity_of 现读);
    # 缺省 None = 没传,动作 op 取对局状态 back_layout 的观察值,没有观察值时带原因失败;front 行忽略。
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionLuckyTokenUseParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionOpenShopParam:
    """开商店意图(唯一普通开店形态)。
    显式开店:动作 op ``CwActionOpenShopOp`` 点商店开关把面板打开(面板已开
    时重复点会把面板收起,调前先认画面)。
    bot 流程层在开店后接着编排商店访问;agent 直调只开店,之后的商店动作另调。
    受限会话(出战就绪 ∧ 金超利息线)同走本形态,访问内限流由策略侧自限。
    """
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionOpenShopParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionStartBattleParam:
    """出战(环出口;单击原子):按画面档固定坐标点一次右下主按钮即返回主循环。
    点击后的弹窗渲染与画面转移归返回后下一帧观察裁决(弹窗处理归独立弹窗 op);
    茶歇预告帧上的出战由备战执行器在分派前拦下,不经动作 op。"""
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionStartBattleParam:
        """dict → 动作实例(MCP run_operation JSON 通道;共享形态单一源 =
        cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickAuraParam:
    """选主角光环:点光环卡、把目标角色拖进中央主角槽、点确认(确认点击发出即记账)。
    ``aura_card_slot`` 与 ``slot`` 别混:前者指画面上方两张光环卡里的哪一张,后者指预览区里哪个角色当主角。
    确认后目标角色已有光环时游戏弹替换确认弹窗:点「确认」才替换,点「取消」保住原光环;
    由画面 op ``CwScreenAuraReplaceConfirm`` 把对局状态光环记录改回旧值
    (旧值在本动作运行结果 ``data['prev']`` 里,要以 ``block=True`` 调用才拿得到)。"""
    # [索引定义] 光环卡位 1 基画面物理序(1 = 左卡「卡-左光环」/ 2 = 右卡「卡-右光环」,与 aura_select_opts 同序);
    # 取值时机 = 生成期快照(调用方按最近一次读屏回执定)。
    aura_card_slot: int
    # [索引定义] 目标角色所在排,'front' = 前排 / 'back' = 后台;取值时机 = 生成期快照。
    row: str
    # [索引定义] 目标角色在所在排的槽位号,1 基画面物理序(前排 1-4 / 后台 1-N,N = 当前后台格数,
    # 对应画面档「前排-N / 后台N槽-N」);取值时机 = 生成期快照。
    slot: int
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    # 目标格是未知格时是否照常执行(缺省 False = 构造 op 时拒绝)。调用方自己看过画面、确认过那一格是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})
    # 光环卡的名字认不出时是否照常执行(缺省 False = 手动局里构造 op 时拒绝)。上面的 force_unknown 管的是另一件事
    # (目标角色那一格认不出),两个开关各管一件事,不合并。调用方自己看过画面才传 True;策略不传。不入动作实例键。
    force_card_unknown: bool = field(default=False, kw_only=True,
                                     metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickAuraParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionBuyTrainShopCardParam:
    """买开拓商店商品:点一下商品池里第 ``slot`` 张商品卡,点卡即买(没有确认步)。
    ``slot`` = 商品槽 1 到 4,画面物理槽序(左→右,= 画面档「商品卡-N」的 N),取自最近读屏回执的 ``shop_cards[].slot``。
    刷新卡所在的槽不能买(动作 op 报错、零点击);面板是中央展示卡形态时商品池没写进对局状态,动作 op 带原因失败。
    """
    slot: int
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    # 目标槽认不出时是否照常执行(缺省 False = 构造 op 时拒绝;这道拒绝对所有调用方生效,不分手动局自动局)。
    # 调用方自己看过画面、确认过那一槽是什么才传 True;策略不传。不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionBuyTrainShopCardParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionRefreshTrainShopParam:
    """刷新开拓商店商品池:点一下「全部刷新」卡,消耗 1 开拓力。
    ``slot`` = 刷新卡所在的商品槽 1 到 4(刷新卡轮转占位,四个槽里任选一个;取自最近读屏回执的 ``refresh_slot``)。
    该槽不是刷新卡时动作 op 报错、零点击。
    """
    slot: int
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionRefreshTrainShopParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


# 选择族公共契约:slot = 该画面候选物理槽位 1 基(左→右 1 起,对应 payload 槽 options[slot - 1],
# 与写槽时 OCR 顺序一致);取值时机 = 生成期快照。
# CwActionPickExpertInviteParam.slot = 0 语义 = 现金为王(1..4 为候选卡位)。


@dataclass
class CwActionPickEncounterParam:
    """遭遇节点选择(策略层载体 =
    ``strategies/impl/mandate_v1/encounter_pick.py`` ``EncounterPickDecision``
    的动作包装;刷新建议另发 CwActionRefreshNodeOptionsParam)。"""
    slot: int
    # [索引定义] 遭遇候选物理槽位 1 基(左→右,1=遭遇卡-其一 / 2=遭遇卡-其二,对应 encounter.options[slot - 1]);
    # 取值时机 = 生成期快照(reason = 归因记录字段,''=未标)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickEncounterParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickSupplyParam:
    """补给节点选择(策略层载体 = strategies/impl/mandate_v1/supply.py
    ``SupplyDecision`` 的动作包装;刷新建议另发 CwActionRefreshSupplyParam)。
    char_name/norm_item/extra_norm_items 为可选日志字段(缺省空、不入动作实例键),上报与回执均按 1 基 slot 从对局状态 gs.supply 现读。
    动作 op 确认点击后立即上报,按实际开出内容应用(单位入账 + 装备入账 0..n 件 + 后果链)。
    """
    slot: int
    # [索引定义] 补给候选列物理槽位 1 基(左→右,对应 supply.options[slot - 1],与 SupplyOption.slot 同基);
    # 取值时机 = 生成期快照(reason = 归因记录字段,''=未标)。
    reason: str = ''
    char_name: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    norm_item: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    extra_norm_items: tuple[str, ...] = field(default=(), kw_only=True,
                                              metadata={'action_key_exclude': True})
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    # 目标列什么内容都没读出(卡名行认不出、无角色名、无装备文字)时是否照常执行
    # (缺省 False = 手动局里构造 op 时拒绝)。调用方自己看过画面、确认过那一列是什么才传 True;策略不传。
    # 不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickSupplyParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        if 'extra_norm_items' in d and isinstance(d['extra_norm_items'], list):
            d = {**d, 'extra_norm_items': tuple(str(x) for x in d['extra_norm_items'])}
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickInvestStrategyParam:
    """投资策略屏选择(投资策略 3 选 1;投资环境屏 = CwActionPickInvestEnvParam)。
    ``norm_name`` 为可选日志字段(缺省空、不入动作实例键),上报函数按 1 基 slot 从对局状态 invest_strategy_opts 现读卡名并归一。
    动作 op 点完确认立即自上报完整结果(写入 game state)。
    ``margin`` = 次名分量遥测载荷(决策评分帧的竞争域次名),None = 非选卡出口/空候选帧不落值;margin/norm_name/route_tag 均不入动作实例键。
    """
    slot: int
    # [索引定义] 投资策略候选物理槽位 1 基(左→右 1-3,对应 invest_strategy_opts[slot - 1],与写槽时 OCR 顺序一致);
    # 取值时机 = 生成期快照(reason = 归因记录字段,''=未标)。
    reason: str = ''
    norm_name: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    margin: dict | None = field(default=None, kw_only=True,
                                metadata={'action_key_exclude': True})
    # 目标卡认不出时是否照常执行(缺省 False = 手动局里构造 op 时拒绝)。调用方自己看过画面、确认过这张卡是什么才传 True;策略不传。
    # 不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickInvestStrategyParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickInvestEnvParam:
    """投资环境屏选择(投资环境 3 选 1;投资策略屏 = CwActionPickInvestStrategyParam)。
    上报语义同 CwActionPickInvestStrategyParam:点完确认立即自上报完整结果(获得投资环境 → gain_invest_env 整链),``margin`` 语义同策略屏侧。
    """
    slot: int
    # [索引定义] 投资环境候选物理槽位 1 基(左→右 1-3,对应 invest_env_opts[slot - 1],同投资策略屏 slot 口径);
    # 取值时机 = 生成期快照。
    reason: str = ''
    norm_name: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    margin: dict | None = field(default=None, kw_only=True,
                                metadata={'action_key_exclude': True})
    # 目标卡认不出时是否照常执行(缺省 False = 手动局里构造 op 时拒绝)。调用方自己看过画面、确认过这张卡是什么才传 True;策略不传。
    # 不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickInvestEnvParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickChimeraParam:
    """奇兽花园选择面板:选一个奇美拉并确认(招聘面板;道具使用面板 bot 不处置,不会发出本动作)。
    [索引定义] slot = 画面物理卡位 1 基(左→右 = 观察顺序,对应对局状态 ``chimera_opts[slot - 1]``,与策略器输出同一坐标系);
    取值时机 = 生成期快照(本帧观察),动作 op 按 ``slot - 1`` 取点击坐标;``reason`` = 归因记录字段('' = 未标)。
    """
    slot: int
    # [索引定义] 奇美拉候选物理卡位 1 基(左→右,对应 chimera_opts[slot - 1]);
    # 取值时机 = 生成期快照(本帧观察)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickChimeraParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickModuleParam:
    """机心巧匠改装弹窗:选 1 个模组并确认(pick 族单选 + 确认形态)。
    [索引定义] slot = 画面物理卡位 1 基(左→右 = 观察顺序,对应对局状态 ``machinist_module_opts[slot - 1]``,与策略器输出同一坐标系);
    取值时机 = 生成期快照(本帧观察),动作 op 按 ``slot - 1`` 取点击坐标;已是选中卡时流程侧按 ``need_select`` 只确认,不重复点卡。
    ``reason`` = 归因记录字段('' = 未标)。
    """
    slot: int
    # [索引定义] 候选模组物理卡位 1 基(左→右,对应 machinist_module_opts[slot - 1]);
    # 取值时机 = 生成期快照(本帧观察)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickModuleParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionSetDancePartnersParam:
    """梦境交织共舞弹窗:选满 2 名舞伴并确认(多选一确认形态,不属 pick 族单选)。
    [索引定义] slots = 画面物理卡位 1 基(左→右 = 观察顺序,每项 1..len(opts),对应对局状态 ``dream_dance_opts[s - 1]``);取值时机 = 生成期快照。
    元素严格升序、互不重复、长度 0–2;语义 = 本帧要新点选的候选(已带「已选择」标记的不在内;长度 0 = 已选满,只确认)。
    ``reason`` = 归因记录字段('' = 未标)。
    """
    slots: tuple[int, ...]
    # [索引定义] 候选舞伴物理卡位 1 基元组(左→右,严格升序互不重复,对应 dream_dance_opts[s - 1]);
    # 取值时机 = 生成期快照(本帧观察)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionSetDancePartnersParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        if 'slots' in d and isinstance(d['slots'], list):
            d = {**d, 'slots': tuple(int(x) for x in d['slots'])}
        return action_param_from_dict(cls, d)


@dataclass
class CwActionRefreshChimeraParam:
    """奇兽花园选择面板刷新建议——执行体 = 动作 op ``CwActionRefreshChimera``(点画面档
    「按钮-刷新」中心,刷新即终结;画面上有没有刷新区由动作 op 读对局状态的刷新剩余次数把关);
    「该不该刷」的判据全在策略侧(``mandate_v1/chimera_pick.py``,同节点至多建议一次)。"""
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionRefreshChimeraParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickPlannerParam:
    """骇入策划选择(替代 PlannerPick)。"""
    slot: int
    # [索引定义] 策划选项物理卡位 1 基(1=左卡 / 2=右卡,对应 planner_opts[slot - 1],与 PlannerOption.slot 同基);
    # 取值时机 = 生成期快照(reason = 归因记录字段,''=未标)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickPlannerParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickStarTomeParam:
    """星徽秘典选择(替代裸 int 返回)。"""
    slot: int
    # [索引定义] 星徽秘典候选物理槽位 1 基(左→右 1 起,对应 star_tome_opts[slot - 1],与写槽时 OCR 顺序一致);
    # 取值时机 = 生成期快照(reason = 归因记录字段,''=未标)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    # 目标卡认不出时是否照常执行(缺省 False = 手动局里构造 op 时拒绝)。调用方自己看过画面、确认过这张卡是什么才传 True;策略不传。
    # 不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickStarTomeParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickBoxCardParam:
    """武装箱选择(替代裸 int 返回)。"""
    slot: int
    # [索引定义] 武装箱候选物理槽位 1 基(左→右 1 起,对应 box_card_names[slot - 1],与写槽时 OCR 顺序一致);
    # 取值时机 = 生成期快照(reason = 归因记录字段,''=未标)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    # 目标卡认不出时是否照常执行(缺省 False = 手动局里构造 op 时拒绝)。调用方自己看过画面、确认过这张卡是什么才传 True;策略不传。
    # 不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickBoxCardParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickExpertInviteParam:
    """专家邀请函选卡选择。
    [索引定义] slot 取值域:1..4 = 候选卡区物理槽位 1 基(卡-1..卡-4,对应 ``card_points[slot - 1]``);
    0 = 现金为王(经济兜底,非候选卡槽,kernel ``choose_expert_index`` 契约原样;动作 op 据此取状态容器 ``cash_point`` 点「卡-现金为王」区)。
    """
    slot: int
    # [索引定义] 专家邀请函选择槽位(0 = 现金为王;1..4 = 候选卡物理槽位 1 基,
    # 对应 card_bonds[slot - 1] / card_points[slot - 1]);取值时机 = 生成期快照,reason ''=未标。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})
    # 目标卡的羁绊没读出(认不出)时是否照常执行(缺省 False = 手动局里构造 op 时拒绝;
    # slot=0 现金为王不涉及)。调用方自己看过画面、确认过那张卡是什么才传 True;策略不传。
    # 不入动作实例键。
    force_unknown: bool = field(default=False, kw_only=True,
                                metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickExpertInviteParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionPickHireLetterParam:
    """聘用书选择弹窗选卡(点卡即选,点选不可逆,弹窗自己关闭)——执行体 = 动作 op
    ``CwActionPickHireLetter``(入口按画面档识别标志判定画面,不在聘用书选择画面就拒绝;
    点击坐标按画面档「候选卡-N」直取)。对局状态没有聘用书选择的字段(读数只在
    ``analyze_screen`` extras),选卡结果归下一帧读屏对账。"""
    slot: int
    # [索引定义] 候选角色卡物理卡位 1 基(左→右 1..4,对应画面档「候选卡-slot」);
    # 取值时机 = 生成期快照(reason = 归因记录字段,''=未标)。
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})

    @classmethod
    def from_dict(cls, d: dict) -> CwActionPickHireLetterParam:
        """dict → 动作实例(共享形态单一源 = cw_vocab.action_param_from_dict)。"""
        return action_param_from_dict(cls, d)


@dataclass
class CwActionRefreshNodeOptionsParam:
    """遭遇节点刷新建议(策略层载体 = strategies/impl/mandate_v1/encounter_pick.py
    ``EncounterRefreshSuggestion`` 的动作包装):刷新链 = 同访问重决策——发出本动作前须以重读产物覆盖写槽再决策,禁沿用旧槽内容。"""
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})


@dataclass
class CwActionRefreshSupplyParam:
    """补给节点刷新建议(策略层载体 = ``strategies/impl/mandate_v1/supply.py``
    ``SupplyRefreshSuggestion`` 的动作包装):supply 刷新链 =
    发出后返回主循环重入型(重入访问走常规写槽→决策起点链)。"""
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})


@dataclass
class CwActionRefreshInvestCardsParam:
    """投资逐卡刷新建议(投资两屏刷新动作载体;纯建议)——是否真刷由 handler 决定(逐槽计数现读 >0 才点,失败安全)。
    [索引定义] slots = 待刷新投资卡物理槽位集,坐标系 = 投资界面卡槽物理排位(1 基,1-3);取值时机 = 生成期快照。"""
    slots: tuple[int, ...] = ()
    reason: str = ''
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})


#: CwActionObsParam.scope 值域闭集:in_place 走执行器(环内重观察)、
#: outer_loop 拦截并返回主循环重新观察。
OBS_SCOPES: frozenset[str] = frozenset({'in_place', 'outer_loop'})


@dataclass
class CwActionObsParam:
    """重观察动作(策略发出 → 请求新鲜观察,口径由 ``scope`` 选择)。
    ``scope='in_place'``(缺省):当前画面重新观察上报(宿主画面 op 的 heavy 观察链重跑),决策环原地续跑——访问不重启、段序号不置位、外循环零往返;
    重观察发现事件 overlay 在场 = 抛 ``CwObsOverlayBail`` 返回主循环重新分发(环内不消化,捕获点 = ``cw_screen_prep.act``)。
    ``scope='outer_loop'``:返回主循环重新观察——决策环在执行器之前分支拦截(不进执行器、不写续段 token/动作记录);
    本帧无动作可发时发本口径,返回后归外循环重判/等待。现役接入调用域 = 备战决策环(CwScreenPrep),in_place 在其他决策域发出 = AssertionError。
    """
    scope: str = 'in_place'   # 观察口径,值域闭集 = OBS_SCOPES('in_place' 环内重观察 / 'outer_loop' 返回主循环重新观察)
    reason: str = ''   # 归因记录字段(非指令;''=未标)
    route_tag: str = field(default='', kw_only=True,
                           metadata={'action_key_exclude': True})


# union 类型别名,非基类;isinstance(x, CwAction) 判定靠 Python 3.10+ 的 union isinstance 支持。
CwAction = (
        CwActionBuyCardParam | CwActionSellBenchParam | CwActionLevelUpParam |
        CwActionRefreshShopParam | CwActionCloseShopParam | CwActionSellDeployedParam |
        CwActionMoveUnitParam | CwActionCollectOreParam | CwActionSynthesisConfirmParam | CwActionSynthesisCancelParam |
        CwActionOpenBoxParam | CwActionOpenTomeParam |
        CwActionOpenBookcardParam | CwActionWearEquipParam | CwActionFurnaceUseParam | CwActionPrivilegeCardUseParam |
        CwActionWrenchUseParam | CwActionPrecisionWrenchUseParam | CwActionStaffProjectorUseParam | CwActionPerfectProjectorUseParam |
        CwActionLuckyTokenUseParam | CwActionStartBattleParam | CwActionOpenShopParam | CwActionPickEventParam |
        CwActionPickEncounterParam | CwActionPickSupplyParam | CwActionPickInvestStrategyParam | CwActionPickInvestEnvParam |
        CwActionPickChimeraParam |
        CwActionPickModuleParam |
        CwActionSetDancePartnersParam |
        CwActionPickPlannerParam | CwActionPickStarTomeParam |
        CwActionPickBoxCardParam | CwActionPickExpertInviteParam |
        CwActionPickHireLetterParam |
        CwActionRefreshNodeOptionsParam | CwActionRefreshSupplyParam | CwActionRefreshInvestCardsParam |
        CwActionRefreshChimeraParam |
        CwActionPickAuraParam |
        CwActionBuyTrainShopCardParam | CwActionRefreshTrainShopParam |
        CwActionObsParam
)
# 动作类型漏登记时,注册表解析拒「动作词表外类型」(AssertionError 响亮暴露),动作从未真正执行。
CW_ACTION_TYPES: tuple = (
    CwActionBuyCardParam, CwActionSellBenchParam, CwActionLevelUpParam, CwActionRefreshShopParam,
    CwActionCloseShopParam, CwActionSellDeployedParam,
    CwActionMoveUnitParam,
    CwActionCollectOreParam, CwActionSynthesisConfirmParam, CwActionSynthesisCancelParam,
    CwActionOpenBoxParam, CwActionOpenTomeParam, CwActionOpenBookcardParam,
    CwActionWearEquipParam,
    CwActionFurnaceUseParam, CwActionPrivilegeCardUseParam, CwActionWrenchUseParam, CwActionPrecisionWrenchUseParam,
    CwActionStaffProjectorUseParam, CwActionPerfectProjectorUseParam, CwActionLuckyTokenUseParam,
    CwActionStartBattleParam,
    CwActionOpenShopParam,
    CwActionPickEncounterParam, CwActionPickSupplyParam, CwActionPickInvestStrategyParam, CwActionPickInvestEnvParam,
    CwActionPickChimeraParam,
    CwActionPickModuleParam,
    CwActionSetDancePartnersParam,
    CwActionPickPlannerParam, CwActionPickStarTomeParam, CwActionPickBoxCardParam,
    CwActionPickExpertInviteParam,
    CwActionPickHireLetterParam,   # 聘用书选择(点卡即选;bot 不调,sim 不接)
    CwActionRefreshNodeOptionsParam, CwActionRefreshSupplyParam, CwActionRefreshInvestCardsParam,
    CwActionRefreshChimeraParam,
    CwActionPickAuraParam,
    # 开拓商店(买商品 / 刷新商品池;bot 不调,sim 不接)
    CwActionBuyTrainShopCardParam, CwActionRefreshTrainShopParam,
    CwActionObsParam,
)

#: pick 子类型单表(单选 + 确认形态),供 handler 分派与注册完备测试遍历;四刷新动作与 Obs 不属选择族,不入本表。
PICK_ACTION_TYPES: tuple = (
    CwActionPickEncounterParam, CwActionPickSupplyParam, CwActionPickInvestStrategyParam, CwActionPickInvestEnvParam,
    CwActionPickChimeraParam,
    CwActionPickModuleParam,
    CwActionPickPlannerParam, CwActionPickStarTomeParam, CwActionPickBoxCardParam,
    CwActionPickExpertInviteParam,
    CwActionPickHireLetterParam,
)

#: 工具原子七类的联合类型别名(工具动作 op CwActionToolUseOp 的 param 注解)。
#: run_operation 传字典时按 __type__ 写明参数类名选分支,op 描述里列得出的可选类名来自本注解;
#: 注解若写成 CwAction,可选的就是全词表。
CwToolUseAction = (
        CwActionFurnaceUseParam | CwActionPrivilegeCardUseParam |
        CwActionWrenchUseParam | CwActionPrecisionWrenchUseParam |
        CwActionStaffProjectorUseParam | CwActionPerfectProjectorUseParam |
        CwActionLuckyTokenUseParam
)


def action_key(action: CwAction) -> str:
    """动作实例键 = ``类型名(排除后字段 dict)``;带 ``action_key_exclude`` metadata 的字段不入键。
    排除面 = 全族 route_tag、CwActionPickSupplyParam 的 char_name/norm_item/extra_norm_items、投资两屏的 norm_name/margin。
    其余字段(含 reason/income/expect/convert_reason/auth_basis 等归因记录)均入键——键携带归因供日志判读。
    """
    import dataclasses

    if dataclasses.is_dataclass(action):
        params = dict(vars(action))
        for f in dataclasses.fields(action):
            if f.metadata.get('action_key_exclude'):
                params.pop(f.name, None)
        if not params:
            return type(action).__name__   # 无字段 dataclass(CwActionStartBattleParam 等)→ 裸名
        return f'{type(action).__name__}({params})'
    return type(action).__name__
# ===== 布局未知态的策略侧支撑 =====
# 布局未知态计数复位的槽式转发,供 strategies 面消费;
# strategies 不得直依 obs,真实现由 obs 侧在 resolve 时注册。

_layout_unknown_reset: Callable[[], None] | None = None


def reset_layout_unknown_state() -> None:
    """复位布局未知态计数(槽式转发;obs.cw_back_layout 在 resolve 时
    注册真实现,未注册=noop。新局起点由策略 create_session 调用,
    防跨局残留让开局提前吃冻结)。"""
    fn = _layout_unknown_reset
    if fn is not None:
        fn()



