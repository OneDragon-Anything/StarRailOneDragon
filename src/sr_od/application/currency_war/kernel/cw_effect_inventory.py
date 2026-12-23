"""货币战争 active effect inventory(在场效果清单)——效果模型机制层:只放机制(类型 +
inventory 读端/追踪端纯逻辑),哪些策略是什么效果的数据在 cw_investments.STRATEGY_EFFECTS
overlay。EffectSpec 四元组 = 触发时机×持续期×效果类型×bot 待办;经济/状态类 payload 复用
cw_investments.EconomyEffect 同一实例,不复制字段。零决策行为:任何决策路径不消费本模块产出。
"""
from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.services.currency_war.currency_war_def import CAT_SIMPLE_EQUIP
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    # 以下仅类型注解用(TYPE_CHECKING):cw_game_state/cw_economy 模块头反向依赖本模块,
    # 模块级 import 会成环;运行时需要真类的地方一律函数内惰性 import。
    from sr_od.application.currency_war.kernel.cw_economy import LostNodeRef
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchView,
        ChannelSig,
        GameState,
        ShopPayload,
        Unit,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        EconomyEffect,
        EnvEconomyEffect,
    )


class TriggerKind(StrEnum):
    """效果触发时机(语义出自效果规格设计评审定稿)。"""
    INSTANT = 'instant'            # 选卡当场结算(即时金/全场重写类)
    PLANE_START = 'plane_start'    # 每个位面开始时(固定理财)
    NODE_ENTER = 'node_enter'      # 进入节点时(特战资金/Gemi狸免费刷)
    LEVEL_UP = 'level_up'          # 升级时(节节高升;商业间谍战场段)
    ON_REFRESH = 'on_refresh'      # 每次刷新时(淘金客/概率事件/采购专员计数)
    ON_MERGE = 'on_merge'          # 合成时(角色3星合成共用本触发面〔星星相印〕:两域生产点分离+payload字段判别零交叉,两域分开计数禁混账;武力刷新=装备合成域)
    CONDITIONAL = 'conditional'    # 条件窗口(躺平冻结/经验就是财富改道/成长基金到级)
    SUPPLY_PHASE = 'supply_phase'  # 进入补给阶段时(打捞人才库族「每次进入补给阶段后」;
                                   # 发放源 = 上一阶段选定时刻未选列快照,见 check_strategy_supply_salvage)


class DurationKind(StrEnum):
    """效果持续期。"""
    ONCE = 'once'              # 一次性
    PERMANENT = 'permanent'    # 持有期永久
    N_NODES = 'n_nodes'        # 持续 duration_nodes 个节点(躺平 3 节点)
    WHILE_HELD = 'while_held'  # 与持有绑定(策略卡缺省;独立值供词缀源对齐语义)


class EffectKind(StrEnum):
    """效果类型四分类(效果规格设计评审定纲)。"""
    ECONOMY = 'economy'          # 经济改变(金/XP/刷新/利息流)
    STATE = 'state'              # 状态改变(发给自己的经验/金/血)
    BATTLEFIELD = 'battlefield'  # 战场改变(商店改写/偷牌/板面重掷/自动操作)
    UNIT_BUFF = 'unit_buff'      # 单位强化(游戏侧自算,bot 仅登记零响应)


@dataclass(frozen=True)
class DutyFlags:
    """bot 待办标志(「识」= 识别入 inventory 是所有条目缺省义务,不设位)。"""
    track: bool = False    # 需 inventory 计数器/剩余期
    predict: bool = False  # 执行动作前置知识(shop 读牌/买牌对账须预知)
    respond: bool = False  # 决策姿态改变


@dataclass(frozen=True)
class BattlefieldEffect:
    """战场改变族 payload(只建类型;数值随条目按官方原文填,不猜)。"""
    shop_rewrite: bool = False              # 商店改写(采购专员同费面/市场干预 3 费面)
    steal_on_level_up: int = 0              # 升级时偷商店最贵 N 张(商业间谍=3)
    auto_buy_owned: bool = False            # 自动购买场上已有角色(Gemi狸)
    free_refresh_on_node_enter: int = 0     # 进节点免费刷 N 次(Gemi狸=2)
    board_rewrite: str = ''                 # 板面重写语义(取值 = 板面重写语义词表
                                            # BOARD_REWRITE_*;写端桥 = apply_board_rewrite)
    bench_reroll: str = ''                  # 备战席区间重掷(乱成一锅粥族;已登记
                                            # 条目 = 乱成一锅粥/乱成一锅粥+,词表 BENCH_REROLL_*)
    equips_reroll: str = ''                 # 物品栏装备同品质变异(公司军火更新族,
                                            # 取值 = EQUIPS_REROLL_SAME_QUALITY;金/彩未建条目;写端 = 观察收尾)
    counter_every: int = 0                  # 每 N 次刷新计数门槛(采购专员金 7/彩 5)
    first_merge_equip_junk: float = 0.0     # 每位面首次合成进阶装备变垃圾袋概率(变宝为废=0.5;
                                            # 随机面→不建逻辑写,观察收尾)
    salvage_unchosen_supply: bool = False   # 进入补给阶段时发放上一补给阶段未选列(打捞人才库:
                                            # 发放物 = 状态副本既有列 SupplyOption 结构,非注册表池,不入 EconomyEffect)
    capacity_limit: int = 0                 # 激活期备战席容量(效果账本容量逻辑态桥
                                            # project_effect_capacity 的声明字段(字段名由该桥 docstring 钉死);首个携带条目 = 节省工位 3;
                                            # 0 = 非容量条目;注册期常量)
    expiry_simple_equips: int = 0           # 条目到期拍发放的简易装备件数(到期发放条目 =
                                            # apply_effect_expiry_grants;件数非索引,注册期常量;0 = 无到期发放)
    supply_option_delta: int = 0            # 补给屏可选项数修饰(负值 = 减少;全都要·银
                                            # = -2。现役零消费的登记申报载体(live 读链按实屏识别列数跟随);sim 列数面零建模不接数)
    salvage_all_unchosen_supply: bool = False   # 下 1 个补给阶段选择后发放全部未选列
                                            # (全都要·银;一次性语义由 DurationKind.ONCE + 事件消耗一次性标志位承载,
                                            # 字段名不带 once 尾注便于族后继复用;消费端 = check_strategy_take_all_supply)
    free_refresh_burst: int = 0             # 选卡一次性免费刷 N 次(大裁员=6)。与
                                            # free_refresh_on_node_enter 同值域,差别在发放时机:登记拍单次(burst 桥
                                            # apply_effect_burst_grant)vs 节点边界。
    equips_transform: str = ''              # 物品栏装备固定变换(分解万物:全部进阶装备变物质分解液;取值 =
                                            # EQUIPS_TRANSFORM_ADVANCED_MATTER;与 equips_reroll 互不复用(变异 = 同品质随机重掷,
                                            # 变换 = 固定目标具名件);游戏侧自动改写零执行端,写端 = 观察收尾)


@dataclass(frozen=True)
class UnitBuffRef:
    """单位强化引用(官方效果原文;~155 条游戏侧自算,bot 零响应;效果规格判读)。"""
    effect_text: str


@dataclass(frozen=True)
class EffectSpec:
    """一条投资策略的效果规格。id/name 必须与 _CW.plaza_augments 官方条目一致(构建层校验,改名/移除 import 即炸)。
    payload 类型与 category 对应:ECONOMY/STATE→EconomyEffect、BATTLEFIELD→BattlefieldEffect、UNIT_BUFF→UnitBuffRef;
    环境源经济条目 ECONOMY→EnvEconomyEffect(构建层校验)。pending=True = 效果文本二义未实采定案,消费端必须走 notes 声明的保守支。
    """
    id: str                       # plaza 稳定 id(_CW.plaza_augments 主键)
    name: str                     # 规范名(canon,=注册表键;禁昵称,如 Gemi狸 的
                                  # 官方卡名是「双手狸开键盘！」,见 204101)
    trigger: TriggerKind
    duration: DurationKind
    category: EffectKind
    payload: EconomyEffect | BattlefieldEffect | UnitBuffRef | EnvEconomyEffect
    duties: DutyFlags = DutyFlags()
    duration_nodes: int = 0       # N_NODES 类的持续节点数;**自然数计数非索引**(躺平=3);
                                  # 恒稳(注册期常量,登记时拷入 ActiveEffect.remaining_nodes)
    duration_uses: int = 0        # 次数类余量种子(免战牌=2,官方「可生效2次」;
                                  # 运行时权威 = ActiveEffect.remaining_uses;注册期常量,登记时拷入)
    pending: bool = False         # True=效果文本有二义未实采定案
    verdict: str | None = None    # 实采定案回填('改道吞引擎XP' 等);None=未定案
    notes: str = ''               # 语义出处与歧义内容(pending 条目必写保守支)


# ===== 计数器键常量(键名不散落字符串,防漂移)=====
class CounterKey:
    REFRESH = 'refresh'   # 刷新计数(采购专员门槛/Gemi狸;按策略触发面)
    BUY = 'buy'           # 购买计数(返利系每 3 张 5 费)
    REFRESH_TOTAL = 'refresh_total'   # 刷新全量累计(免费+付费;二手市场阈值评估)
    REFRESH_PAID = 'refresh_paid'     # 付费刷新累计(长线利好「花费金币进行30次刷新」)
    XP_GRANTED = 'xp_granted'   # 升级窗口已发放节点数(成功经验;写端唯一 = 发放桥 grant_effect_node_xp,窗口耗尽判定读本键)
    LOST = 'lost'  # 超发货币负债额快照:拿卡拍持有金,登记帧金读数,禁猜测写
    SHIELD_BANK = 'shield_bank'  # 现金为王护盾记忆量快照:出售退款合计×1000;空场/出售域未全读零记账,现役零消费面
    INTEREST_TOPUP = 'interest_topup'  # 开源节流息顶满待消费额(resolved 帽);置数语义禁累加,窗口异常未消费时累加会放大错发


# ===== 效果来源词表(ActiveEffect.source 取值;防散落字符串)=====
# 策略源 = 选卡登记(register_strategy);词缀源 = 敌人词缀(cw_affix_effects.AFFIX_EFFECT_SPECS
# 结构化注册);环境源 = 投资环境(ENV_PORTAL_EFFECTS 结构化条目 + 未入模环境占位登记)。
SOURCE_STRATEGY: str = 'strategy'
SOURCE_PORTAL: str = 'portal'
SOURCE_AFFIX: str = 'affix'


# ===== 板面重写语义词表(BattlefieldEffect.board_rewrite 取值;防散落字符串)=====
# 在用条目 = 全员晋升/大裁员;人力重组/降本增效/现金为王已随 v4.7 官方数据退场。
BOARD_REWRITE_UPGRADE_ALL: str = 'upgrade_all_cost+1'   # 整场上阵替换:全场升为
                                                        # 高 1 费随机角色(最大 5 费)
                                                        # 出售支两值按「卡文是否带发牌条目」细分:素出售卡(大裁员/降本增效/现金为王)用
                                                        # SELL_ALL,带发牌条目卡(人力重组)用 _DEAL;sim 发牌判据集按 _DEAL 值派生,素卡不入集防假发牌。
BOARD_REWRITE_SELL_ALL: str = 'sell_all'                # 全场出售(素语义):清场退款,
                                                        # 无发牌面
BOARD_REWRITE_SELL_ALL_DEAL: str = 'sell_all_deal'      # 全场出售+发牌条目:清场退款后
                                                        # 再按卡文档发 2★ 随机角色进席(人力重组:2★3费×1+2★2费×2+2★1费×2)


# ===== 备战席区间重掷语义词表(BattlefieldEffect.bench_reroll 取值;防散落字符串)=====
# 已登记:公司人才流动→右3、乱成一锅粥→左6(注册表 cw_investments.STRATEGY_EFFECTS);
# 重掷面随机零逻辑写,观察收尾;姊妹卡乱成一锅粥+(352102)未建条目。
BENCH_REROLL_RIGHT3: str = 'right3_same_cost'   # 备战席最右 3 位变为随机同费角色
BENCH_REROLL_LEFT6: str = 'left6_same_cost'     # 备战席最左 6 位变为随机同费角色
                                                # (已登记:乱成一锅粥)


# ===== 物品栏装备同品质变异语义词表(BattlefieldEffect.equips_reroll 取值;防散落字符串)=====
# 已登记:公司军火更新·银(注册表 STRATEGY_EFFECTS);变异面随机零逻辑写,观察收尾。
# 「同品质」= 同 category(冶金炉先验,未证);银/金/彩三卡变异条目同文共用本常量。
EQUIPS_REROLL_SAME_QUALITY: str = 'same_quality_all'   # 物品栏全部装备变为
                                                       # 同品质的其他装备


# ===== 物品栏装备固定变换语义词表(BattlefieldEffect.equips_transform 取值;防散落字符串)=====
# 已登记:分解万物(注册表 STRATEGY_EFFECTS);游戏侧自动改写(「本局游戏中」持续标记),
# bot 零执行端,备战帧 equips 整表观察收真值。
EQUIPS_TRANSFORM_ADVANCED_MATTER: str = 'advanced_to_matter_all'   # 物品栏全部进阶装备变为物质分解液


# 事件标记键(追踪端标记,非策略计数器;下划线前缀与策略计数器空间隔离)
_EVENT_LEVEL_UP = '_event_level_up'
_EVENT_BATTLE_END = '_event_battle_end'


@dataclass
class ActiveEffect:
    """一条在场效果实例(spec + 来源 + 登记时点 + 余期/计数器)。"""
    spec: EffectSpec
    source: str                # 取值=SOURCE_* 词表('strategy'/'portal'/'affix');
    acquired_key: tuple[int, int] | None
    # 登记时点;(位面,轮) 节点序位元组(cw_node_schedule.NodePos 同形)。登记期快照
    # (登记端 = _portal_acquired_key / register_affixes_from_names);零 import 包内模块,类型就地写。
    remaining_nodes: int | None  # N_NODES 类余期;**自然数计数非索引**;None=不限;
                                 # 插入位置(tick_node)现读递减
    remaining_uses: int | None   # 次数类余量(免战牌×2 等);插入位置现读递减
    anchor_pos: tuple[int, int] | None = None
    # 条件窗口达成位(成功经验「升8级后3节点」):坐标系 = (位面,轮) 节点序位,与 acquired_key 同键;
    # None = 未达成/未记录;只经 set_xp_window_anchor 写,已设置拒绝重写(达成位单调不可改)。
    # 窗口剩余 = payload 窗口节点数 − counters[XP_GRANTED],计算侧导出,不另存「剩余」键。
    counters: dict[str, int] = field(default_factory=dict)   # CounterKey 键 → 计数


class ActiveEffectInventory:
    """在场效果清单(宿主 = GameState.effects,单一实例——session 无独立字段,写读直经
    game_state_of(session).effects,防双账本)。纯数据 + 读端/追踪端;零 import 包内模块(可离线单测)。
    """

    def __init__(self) -> None:
        self.entries: list[ActiveEffect] = []
        # 事件标记:键 → 计数(_EVENT_* 常量);on_level_up/on_battle_end 写
        self._events: dict[str, int] = {}
        # 节点 tick 去重键:最近已推进的节点序位 (位面,轮);None=未推进过。
        # 同节点多次调用只推进一次(幂等);随清单实例走,新局天然清零。
        self._last_tick_key: tuple[int, int] | None = None
        # 装备效果进度侧栏:键 = (装备名,装备者 char_id),值 = 单调计数器
        # (从 0 起、事件 +1、永不重置)。装备源效果无 EffectSpec 实例,进展量落本侧栏。
        self.equip_progress: dict[tuple[str, str], int] = {}
        # 刷新计数组:写端 = 刷新上报函数 report_action_refresh_shop_param 统一触发。
        # 免费刷新剩余次数已升格状态容器字段 gs.free_refresh_left,本账本只留两累计。
        self.refresh_total: int = 0           # 全量累计(免费+付费)
        self.refresh_paid: int = 0            # 付费累计(长线利好阈值型)
        # 累计入账利息金(统一公式 interest 分量全分支累计,含息 flat 修饰):
        # sim 收入应用 + live 三来源(结算面板息行/败局推算/补给推算)计数。
        # 不入快照(快照只含 entries + equip_progress)→ 接管局计数归零,托帕&账账契约晚发/不发。
        self.interest_earned: int = 0
        # 晶矿开启累计(战技点契约「打开20个晶矿后」):写端 = 采晶矿上报函数 report_action_collect_ore_param,
        # 点开才计数(席满/缺级跳点不入账),全量语义(不限矿色/来源/奖励类型)。
        # 不入快照 → 接管局计数归零,晚发/不发。
        self.ore_open_total: int = 0

    # —— 登记端 ——
    @staticmethod
    def _seed_progress(spec: EffectSpec) -> tuple[int | None, int | None]:
        """余期播种(登记端共用):N_NODES → remaining_nodes=duration_nodes;duration_uses>0 →
        remaining_uses=duration_uses。两类维度同装一条记录(账本形状),互不排斥。
        """
        return (
            spec.duration_nodes if spec.duration == DurationKind.N_NODES else None,
            spec.duration_uses if spec.duration_uses > 0 else None,
        )

    def _register(self, spec: EffectSpec, source: str,
                  acquired_key: tuple[int, int] | None) -> ActiveEffect:
        """登记端共用体:spec + 来源 + 登记时点入清单(acquired_key 坐标系见
        ActiveEffect.acquired_key;余期播种见 _seed_progress)。"""
        remaining_nodes, remaining_uses = self._seed_progress(spec)
        entry = ActiveEffect(
            spec=spec, source=source, acquired_key=acquired_key,
            remaining_nodes=remaining_nodes, remaining_uses=remaining_uses,
        )
        self.entries.append(entry)
        return entry

    def register_strategy(self, spec: EffectSpec,
                          acquired_key: tuple[int, int] | None) -> ActiveEffect:
        """策略获得 → 入清单。"""
        return self._register(spec, SOURCE_STRATEGY, acquired_key)

    def register_affix(self, spec: EffectSpec,
                       acquired_key: tuple[int, int] | None) -> ActiveEffect:
        """词缀效果获得 → 入清单(source=affix;结构化注册 = cw_affix_effects.AFFIX_EFFECT_SPECS,
        spec.id = 词缀名)。
        """
        return self._register(spec, SOURCE_AFFIX, acquired_key)

    def register_portal(self, spec: EffectSpec,
                        acquired_key: tuple[int, int] | None) -> ActiveEffect:
        """投资环境效果获得 → 入清单(source=portal):经济环境 = env_portal_effects 结构化条目,
        未入模环境 = register_portal_from_env 运行期构造的占位 spec,两类同经本方法入册。
        """
        return self._register(spec, SOURCE_PORTAL, acquired_key)

    # —— 查表端(形状保证;决策消费归后续)——
    def by_source(self, source: str) -> list[ActiveEffect]:
        """按来源词表(SOURCE_*)过滤——词缀源读端(消费接入调用归后续)。"""
        return [e for e in self.entries if e.source == source]

    def first(self, spec_id: str) -> ActiveEffect | None:
        for e in self.entries:
            if e.spec.id == spec_id:
                return e
        return None

    def counter(self, spec_id: str, key: str) -> int:
        """按 (spec_id, key) 读计数——多策略同 key 天然隔离,不串账。"""
        e = self.first(spec_id)
        return e.counters.get(key, 0) if e is not None else 0

    # —— 追踪端(插入位置调用;纯逻辑,sim 与生产同一实现)——
    def advance_node(self, node_key: tuple[int, int] | None = None
                     ) -> tuple[bool, list[ActiveEffect]]:
        """进节点边界推进(余期递减,到期 = 移除),返回 (是否真实推进, 本次到期移除的条目);同节点重复调用 advanced=False(余额累加闸门,调用方据此跳过重复累加)。
        ``node_key`` = (位面,轮) 节点序位元组(与 acquired_key 同键),给定时同节点只推进一次,None = 无条件推进。
        登记当节点不推进(acquired_key >= node_key 跳过,元组字典序):「持续 N 个节点」= 登记节点的后继 N 节点。
        余期是自然数计数非索引:登记 3 → 三次有效推进后移除。
        """
        if node_key is not None and node_key == self._last_tick_key:
            return False, []
        self._last_tick_key = node_key
        expired: list[ActiveEffect] = []
        for e in list(self.entries):
            if e.remaining_nodes is None:
                continue
            if (node_key is not None and e.acquired_key is not None
                    and e.acquired_key >= node_key):
                continue
            e.remaining_nodes -= 1
            if e.remaining_nodes <= 0:
                self.entries.remove(e)
                expired.append(e)
        return True, expired

    def tick_node(self, node_key: tuple[int, int] | None = None
                  ) -> list[ActiveEffect]:
        """兼容口:仅返回到期条目(忽略 advanced 位;余额累加等桥插入位置用
        :meth:`advance_node` 取推进有效性)。"""
        return self.advance_node(node_key)[1]

    def consume_use(self, spec_id: str) -> int | None:
        """次数类余量递减:remaining_uses −1,归零移除(用尽 = 效果离场)。无已登记条目或该条目
        非次数类 → 返回 None 且零动作(登记面缺位的局不炸执行链,不虚构递减)。
        """
        e = self.first(spec_id)
        if e is None or e.remaining_uses is None:
            return None
        e.remaining_uses -= 1
        if e.remaining_uses <= 0:
            self.entries.remove(e)
        return e.remaining_uses

    def consume_uses_up_to(self, spec_id: str, n: int) -> int:
        """次数类余量批量递减(「接下来 N 次购买免费」):逐张扣减至 n 张扣完或余量耗尽,返回实际
        覆盖张数 = min(n, 递减前余量)——部分免费 = 免余量张、余张照付。未登记/非次数类 → 0。
        归零后单次移除,不做循环 consume_use(归零移除下 first() 返 None,循环形会踩空)。"""
        e = self.first(spec_id)
        if e is None or e.remaining_uses is None:
            return 0
        free = min(max(0, int(n)), e.remaining_uses)
        e.remaining_uses -= free
        if e.remaining_uses <= 0:
            self.entries.remove(e)
        return free

    def on_level_up(self) -> None:
        """升级事件标记(插入位置 = prep_actions._level_up 成功返回处)。"""
        self._events[_EVENT_LEVEL_UP] = self._events.get(_EVENT_LEVEL_UP, 0) + 1

    def on_buy(self, card, star: int, k: int = 1) -> None:
        """购买回调:bump CounterKey.BUY(返利族门槛面),满栏合成一击多买按实际张数 k 计 k 次。
        ``card``/``star`` = 效果分派预留位入参,现役零消费。
        """
        self.bump_key(CounterKey.BUY, n=max(1, int(k)))

    def on_battle_end(self) -> None:
        """战斗结算事件标记:真实结算才标记,败局页 telemetry-only 补录不标记。"""
        self._events[_EVENT_BATTLE_END] = self._events.get(_EVENT_BATTLE_END, 0) + 1

    def event_count(self, kind: str) -> int:
        return self._events.get(kind, 0)

    def set_xp_window_anchor(self, spec_id: str,
                             pos: tuple[int, int]) -> bool:
        """条件窗口达成位伴生基准写入(载体 = ActiveEffect.anchor_pos;一次性,已设置拒绝重写)。
        条目在场且 anchor_pos 为 None → 返回 True;条目不在场或已设置 → 零动作返回 False
        (达成位单调不可改,重复上报天然幂等)。
        """
        e = self.first(spec_id)
        if e is None or e.anchor_pos is not None:
            return False
        e.anchor_pos = pos
        return True

    def bump(self, spec_id: str, key: str, n: int = 1) -> None:
        """计数器自增(按 (spec_id, key) 定点;测试/定向修正用)——生产计数走动作上报链
        (on_buy/record_refresh)与 XP_GRANTED 发放桥,不经本方法。
        """
        e = self.first(spec_id)
        if e is not None:
            e.counters[key] = e.counters.get(key, 0) + n

    def set_counter(self, spec_id: str, key: str, value: int) -> None:
        """计数器置数(覆盖写非自增;条目不在场零动作):适用「条件评估结果」类单拍快照键
        (现役 = INTEREST_TOPUP),每拍覆写。置数键禁走 bump——累加会把单拍值放大成错发。
        """
        e = self.first(spec_id)
        if e is not None:
            e.counters[key] = value

    def bump_key(self, key: str, n: int = 1) -> None:
        """动作侧全量计数推进:对全部 duties.track=True 的已登记条目推进 counters[key],计数消费
        按 (spec_id, key) 隔离读。只推进不解释——按触发类型过滤(如只推进 ON_REFRESH 条目)
        不在此做,需触发→条目谓词表,注册表未结构化前属过度建模。
        """
        for e in self.entries:
            if not e.spec.duties.track:
                continue
            e.counters[key] = e.counters.get(key, 0) + n

    def record_refresh(self, free: bool) -> None:
        """刷新执行计数统一入账:refresh_total 恒 +1;free=True 不动 refresh_paid(免费帧混入付费
        累计即毒化「花费金币进行30次刷新」阈值),free=False 才 +1;同帧 bump_key(REFRESH)。
        免费余额不在本方法——免费刷新剩余住状态容器字段 gs.free_refresh_left。
        """
        self.refresh_total += 1
        self.bump_key(CounterKey.REFRESH)
        if not free:
            self.refresh_paid += 1

    def record_interest_earned(self, amount: int) -> None:
        """利息入账统一唯一入口,禁调用方旁路直加;amount < 0 拒收 raise(单调累计账只增),0 合法(息 0 轮照常入账)。"""
        if amount < 0:
            raise ValueError(f'amount 须为非负数(累计账只增),得 {amount}')
        self.interest_earned += amount

    def record_ore_open(self, n: int) -> None:
        """晶矿开成入账统一唯一入口,禁旁路直加;席满/缺级跳点不入账(「点开才计数」)。
        n <= 0 拒收 raise;不进快照,接管局计数从 0 起。
        """
        if n <= 0:
            raise ValueError(f'n 须为正数(单调计数器只增),得 {n}')
        self.ore_open_total += n

    def bump_equip_progress(self, equip_name: str, wearer: str,
                            n: int = 1) -> int:
        """装备效果进度推进(单调计数器:+1、永不递减永不重置),返回推进后的累计值;n 非正数 =
        调用错显式炸错。同名装备多件同主合并计数(合并 = 少发向,保守)。"""
        if n <= 0:
            raise ValueError(f'n 须为正数(单调计数器只增),得 {n}')
        key = (equip_name, wearer)
        self.equip_progress[key] = self.equip_progress.get(key, 0) + n
        return self.equip_progress[key]


# ============================================================ portal 登记端(环境源)
# 结构化条目 = 经济环境(payload 复用 ENV_ECONOMY 表内同一实例);未入模环境登记 UnitBuffRef 占位(效果原文存档,bot 零响应)。
# 表是惰性构建函数而非模块级常量:payload 需 cw_investments 真类,模块级 import 它会成环(它反向 import 本模块)。

#: 经济环境 EffectSpec 条目缓存(首调 :func:`env_portal_effects` 填充;
#: 直读禁——未构建时为 None,消费端一律走构建函数)。
_ENV_PORTAL_EFFECTS: dict[str, EffectSpec] | None = None


def env_portal_effects() -> dict[str, EffectSpec]:
    """经济环境 EffectSpec 条目表(首调构建 + 缓存 + 校验,幂等)。条目键 = 环境规范名;
    payload = cw_investments.ENV_ECONOMY 表内同一实例,不复制数值。
    """
    global _ENV_PORTAL_EFFECTS
    if _ENV_PORTAL_EFFECTS is not None:
        return _ENV_PORTAL_EFFECTS
    from sr_od.application.currency_war.kernel.cw_investments import ENV_ECONOMY

    specs: dict[str, EffectSpec] = {
        '增发货币': EffectSpec(
            id='103', name='增发货币', trigger=TriggerKind.PLANE_START,
            duration=DurationKind.PERMANENT, category=EffectKind.ECONOMY,
            payload=ENV_ECONOMY['增发货币'],
            notes='整局规则面:每位面开局 6/8/12 金晶矿(位面周期);payload 单一源 = ENV_ECONOMY'),
        # 选卡当场 +6 金(id 113):即时面 → INSTANT/ONCE(随机环境期望不计)。
        '蓝海': EffectSpec(
            id='113', name='蓝海', trigger=TriggerKind.INSTANT,
            duration=DurationKind.ONCE, category=EffectKind.ECONOMY,
            payload=ENV_ECONOMY['蓝海'],
            notes='选卡当场 +6 金(一次性;随机环境期望不计)'),
        # 成功经验(升8级后3节点 +12XP/节点):不走 N_NODES 余期通道——登记时点(开局选环境)
        # ≠条件达成时点(lv8),余期从登记起递减会提前耗尽;窗口状态 = anchor_pos 达成位 +
        # XP_GRANTED 单调计数(发放 = kernel/cw_game_state 发放桥 grant_effect_node_xp),duration=PERMANENT 保占位。
        '成功经验': EffectSpec(
            id='138', name='成功经验', trigger=TriggerKind.CONDITIONAL,
            duration=DurationKind.PERMANENT, category=EffectKind.ECONOMY,
            payload=ENV_ECONOMY['成功经验'],
            notes='条件窗口:升8级后3节点每节点+12XP;期限排程已落地(载体 = 本条目'
                  'anchor_pos 达成位 + XP_GRANTED 单调计数,剩余计算侧导出;发放 = '
                  'kernel 发放桥 grant_effect_node_xp 节点边界每拍检查,达成当拍不计、'
                  '后继 3 节点各计;主插入位置 = 购买经验上报尾段记达成位)'),
        # 每取一张策略 +2×已持有数:TriggerKind 无 ON_PICK 值 → 占 CONDITIONAL + notes 声明,禁私加枚举值。
        '策略大师': EffectSpec(
            id='147', name='策略大师', trigger=TriggerKind.CONDITIONAL,
            duration=DurationKind.PERMANENT, category=EffectKind.ECONOMY,
            payload=ENV_ECONOMY['策略大师'],
            notes='触发面 = 每次取投资策略(词表无 ON_PICK 值,占 CONDITIONAL 声明);'
                  '金面 = +2×含本张已持有数(用户裁定 2026-10-26;第 k 张到手'
                  '发 2k,首张 2)'),
    }
    _validate_env_portal_effects(specs)
    _ENV_PORTAL_EFFECTS = specs
    return specs


def _validate_env_portal_effects(specs: dict[str, EffectSpec]) -> None:
    """ENV_PORTAL_EFFECTS 构建校验(构建期炸):键必须在 INVESTMENT_ENVS、spec.id 必须等于
    plaza id、条目一律 ECONOMY ↔ EnvEconomyEffect、表键 ⊆ ENV_ECONOMY(表外经济环境走
    占位登记不炸,非经济环境建 spec 拒绝)。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_ECONOMY,
        INVESTMENT_ENVS,
        EnvEconomyEffect,
    )

    orphans = [n for n in specs if n not in INVESTMENT_ENVS]
    if orphans:
        raise ValueError(f"ENV_PORTAL_EFFECTS 孤儿键(base 无此环境?):{sorted(orphans)}")
    for _name, _spec in specs.items():
        if INVESTMENT_ENVS[_name].source != f"plaza:{_spec.id}":
            raise ValueError(
                f"ENV_PORTAL_EFFECTS id 漂移:{_name!r} spec.id={_spec.id} "
                f"base={INVESTMENT_ENVS[_name].source}")
        if _spec.category != EffectKind.ECONOMY or \
                not isinstance(_spec.payload, EnvEconomyEffect):
            raise ValueError(
                f"ENV_PORTAL_EFFECTS payload↔category 不一致:{_name!r} "
                f"category={_spec.category} payload={type(_spec.payload).__name__}"
                f"(本表条目一律 ECONOMY ↔ EnvEconomyEffect)")
        if _spec.pending and not _spec.notes:
            raise ValueError(f"ENV_PORTAL_EFFECTS pending 条目必须写保守支 notes:{_name!r}")
    _off_econ = set(specs) - set(ENV_ECONOMY)
    if _off_econ:
        raise ValueError(
            f"ENV_PORTAL_EFFECTS 覆盖越界(非经济环境禁建结构化条目,走占位):{sorted(_off_econ)}")


def _portal_placeholder_spec(env_name: str) -> EffectSpec | None:
    """未入模环境的 UnitBuffRef 占位 spec(运行期构造,不入注册表):payload.effect_text 存官方
    效果全文(判读面可读,bot 零响应);G 组(ENV_GIFTS)占位 notes 附 GiftGrant 摘要。
    trigger/duration 统一 PLANE_START/PERMANENT;id = plaza 数字 id(从 source 剥前缀)。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_GIFTS,
        INVESTMENT_ENVS,
    )
    _env = INVESTMENT_ENVS[env_name]
    grant = ENV_GIFTS.get(env_name)
    if grant is not None:
        # 发放形状字段全量渲染进占位 notes;sell_value_note 除外——它是注释性估值注记(下界)
        # 非发放形状。
        _parts = ['GiftGrant']
        if grant.chars_immediate:
            _parts.append(f"即时[{'、'.join(grant.chars_immediate)}]")
        if grant.chars_conditional:
            _parts.append('条件[' + ';'.join(
                f'{c}:{note}' for c, note in grant.chars_conditional) + ']')
        if grant.items_immediate:
            _parts.append(f"道具[{'、'.join(grant.items_immediate)}]")
        if grant.items_scheduled:
            _parts.append('定时道具[' + ';'.join(
                f'{item}@{node_key}'
                for node_key, item in grant.items_scheduled) + ']')
        if grant.chars_random_immediate:
            _parts.append('随机[' + ';'.join(
                (f'{s.cost}费' if s.cost is not None else f'阵营{s.faction}')
                + f'@{s.star}星'
                for s in grant.chars_random_immediate) + ']')
        if grant.equips_random_immediate:
            _parts.append(f"随机装备[{'、'.join(grant.equips_random_immediate)}]")
        if grant.equips_immediate:
            _parts.append(f"即时装备[{'、'.join(grant.equips_immediate)}]")
        if grant.advisor:
            _parts.append('advisor=顾问入商店')
        if grant.replaces_opening_supply:
            _parts.append('开局替换')
        _notes = ('未入模占位(效果原文存档,bot 零响应);'
                  + ' '.join(_parts))
    else:
        _notes = '未入模占位(效果原文存档,bot 零响应)'
    _pid = (_env.source.split(':', 1)[1]
            if _env.source.startswith('plaza:') else _env.source)
    return EffectSpec(
        id=_pid, name=_env.name, trigger=TriggerKind.PLANE_START,
        duration=DurationKind.PERMANENT, category=EffectKind.UNIT_BUFF,
        payload=UnitBuffRef(effect_text=_env.effect), notes=_notes)


def register_portal_from_env(session: object, env_name: str) -> EffectSpec | None:
    """投资环境确认落地 → portal 源登记:经济环境命中 env_portal_effects 条目入册;已知名非经济
    环境入 _portal_placeholder_spec 占位;未知名零动作(调用侧已告警)。幂等:portal 源已登记
    同名跳过——返回本次登记的 spec,幂等跳过/未知名返回 None。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        INVESTMENT_ENVS,
        normalize_invest_name,
    )

    _name = normalize_invest_name(env_name)
    if _name not in INVESTMENT_ENVS:
        return None
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
    )
    gs = game_state_of(session)
    effects = gs.effects
    if any(e.spec.name == _name for e in effects.by_source(SOURCE_PORTAL)):
        return None
    _spec = env_portal_effects().get(_name)
    if _spec is None:
        _spec = _portal_placeholder_spec(_name)
    effects.register_portal(_spec, _portal_acquired_key(gs, session))
    return _spec


def _portal_acquired_key(gs: object, session: object) -> tuple[int, int] | None:
    """登记时点节点序位快照((位面,轮) 元组,与 advance_node 的 node_key 同键——「登记当节点
    不推进」守卫靠同键比较成立);节点未观察返回 None。session 参数仅为签名兼容,不再消费。"""
    _nd = getattr(gs, 'node', None)
    _nd_val = _nd.value if _nd is not None else None
    if _nd_val is not None:
        return int(_nd_val.plane), int(_nd_val.round_num)
    return None


# ============================================================ 账本→字段桥·板面重写
# 宿主放本侧:cw_game_state 模块头 import 本模块,桥落那侧会模块级成环;ChannelSig/BenchView
# 运行期惰性取。生产接入调用 = 获得链 kernel/cw_gain_chain.py::gain_invest_strategy 登记分支(选卡时点)。


# ===== 现金为王单卡判别/换算常量(板面重写桥出售支记账门用)=====
# 与注册表 cw_investments.STRATEGY_EFFECTS['现金为王'].id 的一致性由对拍测试直锁;
# 本模块模块头零包内 import,不能反向引注册表,常量故宿本侧。
CASH_KING_SPEC_ID: str = '250301'
#: 卡文「护盾量等同于该次出售角色所获得总金币数*1000」的换算系数直读
#(金币→护盾量;数值单一源在此,桥记账与测试对拍共用,禁散落副本)。
CASH_KING_SHIELD_PER_GOLD: int = 1000


@dataclass(frozen=True)
class BoardRewriteReport:
    """板面重写桥执行报告(留存证据/测试用;零决策消费)。"""

    rewrite: str                   # board_rewrite 语义值(BOARD_REWRITE_* 词表)
    refund_gold: int               # sell_all 出售面退款合计(sell_refund 口径,
                                   # 只含已读单位);是否已入金看 partial_read 与金字段本身(部分读时仅在此留存证据、未入金);
                                   # upgrade_all 恒 0(无出售面)
    sold_units: int                # sell_all 已读出的出售单位数(前台+后台+备战席;
                                   # 字段从未观察 = 0,不代表实际卖数)
    cleared_fields: tuple[str, ...] = ()   # 实际执行逻辑清空的 GameState 字段名
    partial_read: bool = False     # True = 出售域未全读(deployed/bench
                                   # 任一从未观察)→ 退款公式输入不完整,退款零写入等观察收尾;upgrade_all 恒 False(无出售面)


def apply_board_rewrite(gs: GameState, spec: EffectSpec, *,
                        frame: str = '') -> BoardRewriteReport | None:
    """桥·板面重写形态(选卡时点一次性):按 payload.board_rewrite 落写入归属,非板面重写条目
    返回 None。全员晋升 = 随机面零逻辑写、观察收尾;出售支 = 清空 + 退款公式入金(发牌面禁替
    造单位,进席落位归观察/sim 后端);出售域未全读 → 退款零写入(partial_read=True)等观察收尾。
    """
    rewrite = str(getattr(getattr(spec, 'payload', None), 'board_rewrite', '')
                  or '')
    if not rewrite:
        return None
    if rewrite not in (BOARD_REWRITE_UPGRADE_ALL, BOARD_REWRITE_SELL_ALL,
                       BOARD_REWRITE_SELL_ALL_DEAL):
        log.warning('[cw!][effect-bridge] 未知板面重写语义 %r(spec=%s)'
                    ' → 保守 no-op(禁猜;扩归属分支后生效)', rewrite, spec.name)
        return None

    if rewrite == BOARD_REWRITE_UPGRADE_ALL:
        # 整场上阵替换形态:替换面随机,零逻辑写,报告仅作留存证据;本分支禁新增任何写入。
        return BoardRewriteReport(rewrite=rewrite, refund_gold=0, sold_units=0)

    # —— sell_all 族(素出售 + 兼发牌条目):全场出售形态,出售面两语义值同段执行 ——
    # 发牌面不归本桥(live 观察覆盖/sim 后端承接);函数内 import 维持模块头零包内 import 契约。
    from sr_od.application.currency_war.kernel.cw_economy import (
        bench_char_cost,
        sell_refund,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        BenchView,
        ChannelSig,
        anchor_aware_write,
    )

    front = gs.deployed.value
    view = gs.bench.value
    bench_units = [s.unit for s in view.slots
                   if s.kind == 'unit' and s.unit is not None] \
        if view is not None else []
    from sr_od.application.currency_war.kernel.cw_game_state import (
        deployed_rows_of_view,
    )
    _front_units, _back_units = deployed_rows_of_view(front)
    sold = _front_units + _back_units + bench_units
    refund = sum(sell_refund(int(u.star), bench_char_cost(u, gs))
                 for u in sold)
    # 出售域全读判据:front/back 与 bench view 均已读,退款输入(实际卖数)才完整;
    # 任一子域从未观察时 refund 只是已读面的部分值,该退款禁入金(等观察收尾)。
    partial_read = front is None or view is None

    ev = f'effect_board_rewrite@{frame}' if frame else 'effect_board_rewrite'
    # 组签名:一次出售清空 = 一次逻辑计算,组内行同 group;actor = 同族写入者名 EffectLedgerBridge。
    sig = ChannelSig(family='logic_hook', actor='EffectLedgerBridge',
                     mode='compute',
                     group_id=f'hook:EffectLedgerBridge@{gs.write_seq + 1}')

    cleared: list[str] = []
    # 清空写经锚定标志择道(anchor_aware_write,rand=False):未锚定走随机态(首观察静默覆盖不告警),
    # 锚定后走 write_logic,失配告警生效。
    # 空视图保持定长:front_slots 4 / back_slots 按现视图容量(缺省 6)——空列表违反定长不变量,前排直址写会 IndexError。
    write = anchor_aware_write(gs, rand=False)
    if front is not None:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            DEPLOYED_BACK_CAPACITY_DEFAULT,
            DEPLOYED_FRONT_CAPACITY_DEFAULT,
            DeployedView,
        )
        _back_len = len(getattr(front, 'back_slots', None) or []) \
            or DEPLOYED_BACK_CAPACITY_DEFAULT
        write(gs.deployed,
              DeployedView(front_slots=[None] * DEPLOYED_FRONT_CAPACITY_DEFAULT,
                           back_slots=[None] * _back_len),
              produced_by='EffectLedgerBridge',
              evidence=ev, sig=sig)
        cleared.append('deployed')
    if view is not None:
        write(
            gs.bench,
            # 槽位表原位清空:槽数保持观察现值,全槽置空,容量保留现值(容量改写归 project_effect_capacity 桥)。
            BenchView(slots=[BenchSlot(kind='empty')] * len(view.slots),
                      capacity=view.capacity),
            produced_by='EffectLedgerBridge', evidence=ev, sig=sig)
        cleared.append('bench')
    # 金写入门三条件齐备才 write_logic:基座已读 + 退款非零 + 出售域全读。
    # 零退款/部分读两种情形金字段保持原来源不动,禁把观察金翻标成 logic;
    # 部分读的已读面退款在报告留存证据(refund_gold × partial_read)。
    if partial_read and refund > 0:
        log.warning(
            '[cw!][effect-bridge] 板面重写出售域部分读(deployed=%s'
            '/bench=%s)→ 退款 %d 零写入等观察读数(§6.3 输入不完整)',
            front is not None, view is not None, refund)
    if gs.gold.value is not None and refund > 0 and not partial_read:
        gs.write_logic(gs.gold, int(gs.gold.value) + refund,
                       produced_by='EffectLedgerBridge', evidence=ev, sig=sig)
    # 护盾记忆量记账(现金为王单卡,spec-id 门控):与退款写入同闸(出售域全读 ∧ 退款非零)。
    # 禁部分记账——护盾量 = 退款合计的一次性函数,按部分退款记账即记错量;登记分支每局至多一次。
    # 实例 = 获得链登记分支先注册的同 id 条目,缺席(直调桥未登记形态)静默跳过。
    if spec.id == CASH_KING_SPEC_ID and not partial_read and refund > 0:
        _shield_entry = gs.effects.first(spec.id)
        if _shield_entry is not None:
            _shield_entry.counters[CounterKey.SHIELD_BANK] = \
                refund * CASH_KING_SHIELD_PER_GOLD
    return BoardRewriteReport(rewrite=rewrite, refund_gold=refund,
                              sold_units=len(sold),
                              cleared_fields=tuple(cleared),
                              partial_read=partial_read)


# ============================================================ 账本→字段桥·装备改写写端
# 写形按触发窗口独占性分三类:写端桥(apply_/spawn_/grant_/transform_ 前缀)窗口天然独占,write_logic 直写;贡献算术(equip_*_gold)与轮首收入/战利品共享窗口,零直写,组合写归结算载体;
# 随机面/真值同拍送达面零直写(独立直写会双计或失配告警刷屏);宿主放本侧同板面重写桥(免模块级成环)。


def _equip_bridge_sig(gs: GameState) -> ChannelSig:
    """装备改写桥写入签名单一构造点(actor = EffectLedgerBridge,组 id = hook:<写入者名>@<seq>)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import ChannelSig
    return ChannelSig(family='logic_hook', actor='EffectLedgerBridge',
                      mode='compute',
                      group_id=f'hook:EffectLedgerBridge@{gs.write_seq + 1}')


#: 极·阿瓦隆获得时点小队生命增益(官方文「获得该宝具时，获得50点小队生命值」,
#: _CW.equipments 极·阿瓦隆条目;数值单一源在本常量,申报表不复写数值)。
TREASURE_ACQUIRE_HP: int = 50
#: 财富每节点金(官方文「进入新节点时，提供4金币」,_CW.equipments 财富条目)。
WEALTH_GOLD_PER_NODE: int = 4
#: 财富宝钻金面周期(官方文「装备者每3个备战阶段提供1金币」——每 3 阶段 1 金,
#: 整除触发;phases_elapsed 按累计口径供给,零头阶段经整除天然结转不丢)。
DIAMOND_PHASE_STEP: int = 3
#: 进阶→特权装备映射后缀(注册表 36 进阶 ↔ 36 特权全量双射,覆盖率由测试
#: 对 _CW.equipments 钉死;特权赋予卡确定性变换的映射单一源)。
EQUIP_PRIVILEGE_SUFFIX: str = '·特权'


def held_equip_count(gs: GameState, name: str) -> int:
    """装备持有件数:前排已穿 + 后排已穿 + 备战席已穿(记录内)+ 装备库存,四源求和。
    已穿口径 = ``unit_worn_items``(卡片下面的装备位 + 卡片左上角件);备战席左上角恒无。
    备战席单位记录的 equips 通常为空表(观察面盲区),持有可能被低估;字段从未观察 = 该源跳过不猜。
    """
    total = 0
    from sr_od.application.currency_war.kernel.cw_game_state import (
        deployed_rows_of,
        unit_worn_items,
    )
    for units in deployed_rows_of(gs):
        for u in units:
            total += sum(1 for e in unit_worn_items(u) if e == name)
    view = gs.bench.value
    if view is not None:
        for s in view.slots:
            if s.kind == 'unit' and s.unit is not None:
                total += sum(1 for e in unit_worn_items(s.unit) if e == name)
    inv = gs.equips.value
    if inv is not None:
        total += sum(1 for e in inv if e == name)
    return total


def worn_equip_count(gs: GameState, name: str) -> int:
    """装备已穿件数(「装备者」口径):前排 + 后排已穿(卡片下面的装备位 + 卡片左上角件,
    ``unit_worn_items`` 口径);备战席已穿与装备库存(未穿)不计。"""
    total = 0
    from sr_od.application.currency_war.kernel.cw_game_state import (
        deployed_rows_of,
        unit_worn_items,
    )
    for units in deployed_rows_of(gs):
        for u in units:
            total += sum(1 for e in unit_worn_items(u) if e == name)
    return total


def equip_node_gold_grant(gs: GameState) -> int:
    """贡献算术·财富金面(进新节点 +4×持有件数),纯算术零直写——同窗增量归节点边界金结算
    载体组合写。持有口径 = held_equip_count:官方文无「装备者」限定,未穿戴是否生效待实采。
    """
    return held_equip_count(gs, '财富') * WEALTH_GOLD_PER_NODE


def equip_diamond_phase_gold(gs: GameState, *, phases_elapsed: int) -> int:
    """贡献算术·财富宝钻金面(装备者每 3 备战阶段 +1 金×已穿件数),纯算术零直写。
    ``phases_elapsed`` = 穿戴起累计备战阶段数,本函数零状态不记进度;返回值 = **累计口径**,非
    本节点增量——调用方跨次调用自行做差取增量,逐节点累加返回值 = 重付历史段(双计)。
    """
    if phases_elapsed < 0:
        raise ValueError('phases_elapsed 为穿戴起累计备战阶段数(自然数),'
                         '负值=调用错')
    return (worn_equip_count(gs, '财富宝钻')
            * (phases_elapsed // DIAMOND_PHASE_STEP))


def equip_wrench_duplicate_gold(gs: GameState) -> int:
    """贡献算术·精密拆装扳手金面(持有精密后再获得拆装扳手改 +1 金),纯算术零直写——组合写归
    获得结算载体。调用时机 = 拆装扳手获得回执(每次一件);0 = 精密不在场,扳手照常入栏不发金。"""
    return 1 if held_equip_count(gs, '精密拆装扳手') >= 1 else 0


def apply_equip_acquire_hp(gs: GameState, *, frame: str = '') -> int:
    """桥·获得时点小队生命增益(极·阿瓦隆 +50):获得回执时点 write_logic 直写 hp + 50。
    hp 从未读(None)= 无累加基座,跳过零写入返回 0。
    """
    if gs.hp.value is None:
        return 0
    ev = f'equip_acquire_hp@{frame}' if frame else 'equip_acquire_hp'
    gs.write_logic(gs.hp, int(gs.hp.value) + TREASURE_ACQUIRE_HP,
                   produced_by='EffectLedgerBridge', evidence=ev,
                   sig=_equip_bridge_sig(gs))
    return TREASURE_ACQUIRE_HP


def spawn_equip_bench_unit(gs: GameState, char_id: str, star: int,
                           cost: int, *, cost_gate: int = 0,
                           frame: str = '') -> bool:
    """桥·装备族单位入席(共享):复制/发放单位落进备战席第一个空槽,write_logic 直写。现役服务面
    = 数据拷贝仪族计数分支(员工/完美投影仪/分身墨镜系已改走获得链或获得后果函数)。
    ``cost``/``cost_gate``:目标费用与其门(>0 时超门拒落,无门传 0);席满/bench 未观察 → False。
    """
    if not 1 <= star <= 3:
        raise ValueError(f'star 须在 1..3(Unit 星级值域),得 {star}'
                         '(星级未采证的单位禁走本桥,只靠画面读数)')
    if cost_gate > 0 and cost > cost_gate:
        return False
    view = gs.bench.value
    if view is None:
        return False
    # 真类运行期惰性取(模块头零包内 import 契约,板面重写桥同纪律)。
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        BenchView,
        Unit,
    )
    slots = list(view.slots)
    idx = next((i for i, s in enumerate(slots) if s.kind == 'empty'), None)
    if idx is None:
        return False
    slots[idx] = BenchSlot(kind='unit', unit=Unit(char_id=char_id, star=star,
                                                  equips=[]))
    ev = f'equip_spawn@{frame}' if frame else 'equip_spawn'
    gs.write_logic(gs.bench,
                   BenchView(slots=slots, capacity=view.capacity),
                   produced_by='EffectLedgerBridge', evidence=ev,
                   sig=_equip_bridge_sig(gs))
    return True


def grant_equip_item(gs: GameState, name: str, *, frame: str = '') -> bool:
    """桥·装备单件入区(选定后确定面,如好运令牌):装备库存追加一件,write_logic 直写。
    库存从未观察(None)= 跳过返回 False;名单合法性归调用侧,本桥不做注册表校验。"""
    inv = gs.equips.value
    if inv is None:
        return False
    ev = f'equip_grant@{frame}' if frame else 'equip_grant'
    gs.write_logic(gs.equips, list(inv) + [name],
                   produced_by='EffectLedgerBridge', evidence=ev,
                   sig=_equip_bridge_sig(gs))
    return True


#: 锻冶专家:刃卡规范名(持卡判定键,record_forge_privilege_gain 门控用;
#: 卡文 = _CW.plaza_augments id 360601,STRATEGY_GRANTS/STRATEGY_BINDINGS 同名条目已登记)。
FORGE_PRIVILEGE_CARD: str = '锻冶专家:刃'
#: 该卡辖域角色(卡面「【刃】的装备栏」/「【刃】在场上或备战席」)。
FORGE_PRIVILEGE_CHAR: str = '刃'
#: 扩次阈值(卡面「每获得10件任意装备,额外可生效一次」)。
FORGE_PRIVILEGE_GAINS_PER_CHARGE: int = 10


def record_forge_privilege_gain(gs: GameState, *, write: Callable[..., None],
                                sig: ChannelSig, producer: str) -> None:
    """刃锻特权化装备获得计数(锻冶专家:刃):门①持卡 ∧ 门②计数时点刃在场(deployed∪bench
    现值),双门全过才计数——离场期间获得不计数不补计,名单未观察按不在场计。
    计数口径 = 经获得链原语净新增即 1 件(合成/变异/特权化替换产物不计),每 10 件充能 +1。
    """
    if FORGE_PRIVILEGE_CARD not in (gs.active_strategies.value or []):
        return
    present = False
    view = gs.deployed.value
    if view is not None:
        for unit in list(view.front_slots or []) + list(view.back_slots
                                                        or []):
            if unit is not None and unit.char_id == FORGE_PRIVILEGE_CHAR:
                present = True
                break
    if not present:
        bench_view = gs.bench.value
        if bench_view is not None:
            # 运行期惰性取(模块头零包内 import 契约,解包读口单一源)。
            from sr_od.application.currency_war.kernel.cw_exec_state import (
                bench_slot_unit,
            )
            for slot in bench_view.slots:
                unit = bench_slot_unit(slot)
                if unit is not None and unit.char_id == FORGE_PRIVILEGE_CHAR:
                    present = True
                    break
    if not present:
        return
    count = int(gs.forge_privilege_gained_count.value or 0) + 1
    write(gs.forge_privilege_gained_count, count, produced_by=producer,
          evidence='forge_privilege_gain', sig=sig)
    if count % FORGE_PRIVILEGE_GAINS_PER_CHARGE == 0:
        charges = int(gs.forge_privilege_charges_left.value or 0) + 1
        write(gs.forge_privilege_charges_left, charges,
              produced_by=producer, evidence='forge_privilege_recharge',
              sig=sig)


def privilege_counterpart(name: str) -> str:
    """进阶 → 对应特权装备名(加 EQUIP_PRIVILEGE_SUFFIX 后缀);非进阶名入参得到无意义拼接,
    键域由调用侧保证。"""
    return name + EQUIP_PRIVILEGE_SUFFIX


def transform_equip_to_privilege(gs: GameState, source_name: str, *,
                                 frame: str = '') -> str | None:
    """桥·进阶装备特权化(特权赋予卡拖装备回执 = 库存分支):库存中该件替换为对应·特权名,
    write_logic 直写;库存未观察/无此件 → None 零写入。拖角色入账分支不在此——归穿域
    特权化桥 transform_worn_equip_to_privilege,接入调用前观察覆盖兜底。"""
    inv = gs.equips.value
    if inv is None or source_name not in inv:
        return None
    target = privilege_counterpart(source_name)
    ev = f'equip_transform@{frame}' if frame else 'equip_transform'
    gs.write_logic(gs.equips, [target if n == source_name else n for n in inv],
                   produced_by='EffectLedgerBridge', evidence=ev,
                   sig=_equip_bridge_sig(gs))
    return target


# ============================================================ 节点边界金结算载体
# 两窗结构:节点边界窗(settle_node_boundary_gold)= 轮首收入(单一源 round_start_income)+ 财富/宝钻贡献合并为单次 write_logic;
# 获得回执窗(settle_wrench_duplicate_gold)= 精密扳手重复获得金,窗口独占直接直写。到账战利品金面仍走观察覆盖,不进组合写。


@dataclass(frozen=True)
class NodeBoundarySettlement:
    """节点边界金结算载体的执行报告(留存证据/测试用;零决策消费)。"""

    branch: str            # 轮首收入分支(supply/reward/loss_comp/combat;
                           # 金未读跳过时 '')
    income_total: int      # 轮首收入三分量合计(base+息+连胜;round_start_income 口径)
    wealth_gold: int       # 财富贡献(+4×持有,equip_node_gold_grant)
    diamond_gold: int      # 宝钻贡献(调用侧进度载体折算的本拍增量,缺省 0)
    total: int             # 本拍合计增量(income_total+wealth_gold+diamond_gold)
    written: bool          # 是否发生金面 logic 写入(False=金未读/零增量跳过)


def settle_node_boundary_gold(
        gs: GameState, *, plane: int, round_num: int, node_type: str,
        streak: int, lost_node: LostNodeRef | None = None,
        win_reward_mult: float = 1.0, interest_flat: int = 0,
        interest_cap: int | None = None, diamond_gold: int = 0,
        frame: str = '') -> NodeBoundarySettlement:
    """节点边界金结算载体:轮首收入(经 cw_economy.round_start_income,禁第二份)+ 装备贡献的
    **单次**金面组合写;``diamond_gold`` = 调用侧折算的宝钻本拍增量,缺省 0。
    金未读或合计 0 = 整拍跳过零写入;到期尾款金/事件金/STRATEGY_ECONOMY gold_per_node 族不在本载体。
    """
    gold = gs.gold.value
    if gold is None:
        return NodeBoundarySettlement(branch='', income_total=0, wealth_gold=0,
                                      diamond_gold=0, total=0, written=False)
    # 收入单一源运行期惰性取(模块头零包内 import 契约;详见段头注成环说明)。
    from sr_od.application.currency_war.kernel.cw_economy import (
        round_start_income,
    )
    income = round_start_income(plane, round_num, node_type, int(gold), streak,
                                lost_node=lost_node,
                                win_reward_mult=win_reward_mult,
                                interest_flat=interest_flat,
                                interest_cap=interest_cap)
    wealth = equip_node_gold_grant(gs)
    total = income.total + wealth + diamond_gold
    if total <= 0:
        return NodeBoundarySettlement(branch=income.branch,
                                      income_total=income.total,
                                      wealth_gold=wealth,
                                      diamond_gold=diamond_gold,
                                      total=total, written=False)
    ev = f'node_boundary_gold@{frame}' if frame else 'node_boundary_gold'
    gs.write_logic(gs.gold, int(gold) + total, produced_by='EffectLedgerBridge',
                   evidence=ev, sig=_equip_bridge_sig(gs))
    return NodeBoundarySettlement(branch=income.branch,
                                  income_total=income.total, wealth_gold=wealth,
                                  diamond_gold=diamond_gold, total=total,
                                  written=True)


def settle_wrench_duplicate_gold(gs: GameState, *, frame: str = '') -> int:
    """获得回执窗金结算:精密扳手在场时拆装扳手获得改 +1 金。返回实际入账金(0 = 精密不在场/
    金未读,零写入——扳手照常入栏不发金);消耗品处置归调用侧,本函数只管金面。
    """
    amount = equip_wrench_duplicate_gold(gs)
    if amount <= 0 or gs.gold.value is None:
        return 0
    ev = f'equip_wrench_gold@{frame}' if frame else 'equip_wrench_gold'
    gs.write_logic(gs.gold, int(gs.gold.value) + amount,
                   produced_by='EffectLedgerBridge', evidence=ev,
                   sig=_equip_bridge_sig(gs))
    return amount


# ============================================================ 工具执行批·穿域特权化分支
# 特权赋予卡拖角色入账分支:选定后变换确定性(36 进阶 ↔ 36 特权后缀映射,privilege_counterpart)→ 逻辑写;「选择」面归调用侧,本载体只管选定后的写端。
# 本分支现役不接(上报侧 char 分支 fail-closed 留证,库存分支走工具上报合并单笔消费);实机证可拖即升格接入。


def transform_worn_equip_to_privilege(gs: GameState, target: Unit,
                                      worn_name: str, *,
                                      frame: str = '') -> str | None:
    """桥·穿域特权化(特权赋予卡拖角色入账分支):已穿进阶装备单件原位变换为对应·特权名。
    ``target`` 按 frozen dataclass 全字段相等定位——状态已变则定位失败零写入返回 None,
    禁按陈旧快照盲写;单件语义 = 只变换首个命中件;worn_name 不在 target.equips = 调用错炸错。
    """
    if worn_name not in target.equips:
        raise ValueError(
            f'worn_name 须为 target 已穿装备(「选择一件」合法输入域),'
            f'得 {worn_name!r} ∉ {target.equips!r}')
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        BenchView,
    )
    counterpart = privilege_counterpart(worn_name)

    def _replaced(unit: Unit) -> Unit:
        equips = list(unit.equips)
        equips[equips.index(worn_name)] = counterpart
        # 用 dataclasses.replace 复制保留原 uid:手动三字段新构造会清零 uid,
        # 被环境上场锁锁住的单位经特权换装即丢身份,sim 端守卫提前放行。
        return replace(unit, equips=equips)

    ev = f'equip_worn_transform@{frame}' if frame else 'equip_worn_transform'
    from dataclasses import replace as _dc_replace

    dep_view = gs.deployed.value
    if dep_view is not None:
        for sub_name in ('front_slots', 'back_slots'):
            units = getattr(dep_view, sub_name, None)
            if units is None:
                continue
            for i, u in enumerate(units):
                if u == target:
                    new_units = list(units)
                    new_units[i] = _replaced(u)
                    new_view = _dc_replace(dep_view, **{sub_name: new_units})
                    gs.write_logic(gs.deployed, new_view,
                                   produced_by='EffectLedgerBridge',
                                   evidence=ev,
                                   sig=_equip_bridge_sig(gs))
                    return counterpart
    view = gs.bench.value
    if view is not None:
        for i, s in enumerate(view.slots):
            if s.kind == 'unit' and s.unit is not None and s.unit == target:
                slots = list(view.slots)
                slots[i] = BenchSlot(kind='unit', unit=_replaced(s.unit))
                gs.write_logic(gs.bench,
                               BenchView(slots=slots, capacity=view.capacity),
                               produced_by='EffectLedgerBridge', evidence=ev,
                               sig=_equip_bridge_sig(gs))
                return counterpart
    return None


# ============================================================ 拷贝仪参与计数载体
# 数据拷贝仪族「每参与 N 场战斗得自身 1★ 复制」:参与计数走装备效果进度侧栏(bump_equip_progress),成熟判定 = 计数整除阈值,成熟写端 = 入席桥 spawn_equip_bench_unit。
# 参战者 = 战斗结算时点前台+后台已登记单位(备战席未上场不参战);随机/伤害增幅分支不在本载体。

#: 拷贝仪族成熟阈值(官方文「每参与 N 场战斗」;数值单一源在本表,
#: _CW.equipments 对应条目官方原文:数据拷贝仪/Pro=3,Max=2)。
COPY_MACHINE_MATURE_BATTLES: dict[str, int] = {
    '数据拷贝仪': 3,
    '数据拷贝仪Pro': 3,
    '数据拷贝仪Max': 2,
}


@dataclass(frozen=True)
class CopyMachineSpawn:
    """拷贝仪成熟入席结果(留存证据/测试用;零决策消费)。"""

    equip: str       # 装备名(COPY_MACHINE_MATURE_BATTLES 键)
    wearer: str      # 装备者 char_id(复制母本)
    count: int       # 成熟时点的参与计数(阈值整倍数)
    placed: bool     # 是否成功入席;False = 席满/席未观察(成熟已消费——
                     # 参与计数是事实推进,不因落位失败回退,单调不重置)


def settle_copy_machine_participation(gs: GameState, *,
                                      frame: str = '') -> list[CopyMachineSpawn]:
    """拷贝仪参与计数载体·战斗参与结算:扫前台+后台穿戴者逐件推进计数,整除阈值 = 成熟,成熟即落
    一个穿戴者 1★ 复制进备战席;备战席未上场不计,行字段未观察跳过不猜。进度键 = (装备名,
    装备者 char_id) 单调永不重置;成熟落位失败(席满/席未观察)不回退计数——报告 placed=False。
    """
    matured: list[CopyMachineSpawn] = []
    for equip_name, threshold in COPY_MACHINE_MATURE_BATTLES.items():
        wearers: list[str] = []
        from sr_od.application.currency_war.kernel.cw_game_state import (
            deployed_rows_of,
            unit_is_unknown,
            unit_worn_items,
        )
        for units in deployed_rows_of(gs):
            for u in units:
                # 穿戴者是未知格:没有身份,算不出复制谁,连计数一起跳过(复制会往备战席写名字为空的角色)
                if unit_is_unknown(u):
                    continue
                if equip_name in unit_worn_items(u) and u.char_id not in wearers:
                    wearers.append(u.char_id)
        for wearer in wearers:
            count = gs.effects.bump_equip_progress(equip_name, wearer)
            if count % threshold != 0:
                continue
            placed = spawn_equip_bench_unit(gs, wearer, 1, 0, frame=frame)
            matured.append(CopyMachineSpawn(equip=equip_name, wearer=wearer,
                                            count=count, placed=placed))
            if not placed:
                log.warning(
                    '[cw!][effect-carrier] 拷贝仪成熟未入席(equip=%s wearer=%s'
                    ' count=%d)——席满/席未观察,成熟已消费不回退', equip_name,
                    wearer, count)
    return matured


# ============================================================ 装备获得后果应用(全渠道统一)
# 获得表内装备时赠送单位直接进备战席(与商店购买一致,可触发合成/升星);全渠道统一后置钩子:
# 确定性通道随 write_logic 入栏同链应用,随机通道(骇客改件采样链)在链内随 write_logic_rand 应用。

#: 获得后果表(件名 → (送出单位名,星级);表外件 = 无获得后果声明,后果函数零写零行为)。
#: 冶金炉变异面不走获得链,但采样命中本表键集时上报侧落 ``furnace_mutate_consequence_candidate``
#: 留证行,供实机局判读比对「变异产物是否触发后果」。
EQUIP_ACQUIRE_CONSEQUENCES: dict[str, tuple[str, int]] = {
    '分身墨镜': ('银狼', 1),
    '分身墨镜Max': ('银狼', 2),
    '数据拷贝仪Max': ('银狼LV.999', 1),
}

def _slot_sig(slots: list) -> list:
    """槽表值签名(变更检测用):兼容 bench 侧 BenchSlot 与 deployed 侧 Unit 双形,防共享对象
    原地变异造成「签名没变值已变」的假阴。"""
    out = []
    for x in (slots or []):
        if x is None:
            out.append(None)
            continue
        kind = getattr(x, 'kind', None)
        if kind is not None:
            u = x.unit if kind == 'unit' else None
            out.append((kind, None if u is None else
                        (u.char_id, u.star, tuple(u.equips or ()))))
        else:
            out.append((x.char_id, x.star, tuple(x.equips or ())))
    return out


def merge_cascade_write(gs: GameState, work_bench: list, work_dep: list, *,
                        rand: bool, evidence: str, producer: str,
                        sig: ChannelSig,
                        orig_view: BenchView | None = None,
                        merge_facts_out: list[tuple[str, int]] | None = None
                        ) -> int:
    """合成级联写(调用方持工作列表副本):全员 merge_simulate 正常推演,逐级合并后受影响域各落
    一行(bench + deployed);rand=True 走 write_logic_rand,否则 write_logic。
    ``work_dep`` = list[Unit | None] 定长 10 下标工作表;``orig_view``/``merge_facts_out`` None = 默认容量/不采集升星事实。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_view_of_working,
    )
    from sr_od.application.currency_war.kernel.cw_merge_simulate import (
        _merge_bench,
    )

    write = gs.write_logic_rand if rand else gs.write_logic
    rows = 0
    step_no = 0
    last_bs = _slot_sig(work_bench)
    last_ds = _slot_sig(work_dep)

    def on_step() -> None:
        nonlocal step_no, rows, last_bs, last_ds
        step_no += 1
        ev = f'{evidence}#merge{step_no}'
        bs = _slot_sig(work_bench)
        if bs != last_bs:
            write(gs.bench, bench_view_of_working(work_bench, orig_view),
                  produced_by=producer, evidence=ev, sig=sig)
            last_bs = bs
            rows += 1
        ds = _slot_sig(work_dep)
        if ds != last_ds:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                deployed_view_of_indexed,
            )
            write(gs.deployed,
                  deployed_view_of_indexed(work_dep, gs.deployed.value),
                  produced_by=producer, evidence=ev, sig=sig)
            last_ds = ds
            rows += 1

    def on_merge(cid: str, new_star: int) -> None:
        # 升星事实采集(合并升星触发发放;纯追加,与步写无顺序耦合)
        if merge_facts_out is not None:
            merge_facts_out.append((cid, new_star))

    _merge_bench(work_bench, work_dep, on_step=on_step, on_merge=on_merge,
                 gs=gs)
    return rows


@dataclass(frozen=True)
class BenchGrantResult:
    """单位入席+级联应用结果(留存证据/测试用;零决策消费)。"""

    placed: bool     # 是否成功落位(False = 席满/席未观察零写)
    merge_steps: int  # 级联合并级数(拒落路径恒 0)
    detail: str = ''  # 拒落因:'' / 'bench_unobserved' / 'bench_full'


def grant_bench_unit_cascade(gs: GameState, name: str, star: int, *,
                             rand: bool = False, evidence: str = 'bench_grant',
                             producer: str = 'EffectLedgerBridge',
                             sig: ChannelSig | None = None) -> BenchGrantResult:
    """单位入席 + 合成级联共用核心:落备战席首空槽后**立即**级联合并(与获得链 gain_character
    双时序并存——本函数升星产物不重进获得链、无回调;消费点迁移完成后本函数停用)。
    合并升星触发发放 best-effort 不阻塞入席主链;bench 未观察/席满 → 零写拒落(无级联无发火)。
    """
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_place,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BenchSlot,
        Unit,
        bench_view_of_working,
        deployed_indexed_of_view,
    )
    orig_view = gs.bench.value
    if orig_view is None:
        return BenchGrantResult(placed=False, merge_steps=0,
                                detail='bench_unobserved')
    work_bench = list(orig_view.slots)
    work_dep = deployed_indexed_of_view(gs.deployed.value)
    if bench_place(work_bench, BenchSlot(
            kind='unit', unit=Unit(char_id=name, star=star))) is None:
        return BenchGrantResult(placed=False, merge_steps=0,
                                detail='bench_full')
    write = gs.write_logic_rand if rand else gs.write_logic
    _sig = sig if sig is not None else _equip_bridge_sig(gs)
    write(gs.bench, bench_view_of_working(work_bench, orig_view),
          produced_by=producer, evidence=evidence, sig=_sig)
    merge_facts: list[tuple[str, int]] = []
    steps = merge_cascade_write(gs, work_bench, work_dep, rand=rand,
                                evidence=evidence, producer=producer,
                                sig=_sig, orig_view=orig_view,
                                merge_facts_out=merge_facts)
    if merge_facts:
        # 合成级联写完后再触发发放(此时 gs 状态一致);失败只记日志,不阻塞入席主链。
        # kernel 内反向 import 会成环,只能函数内惰性取。
        try:
            from sr_od.application.currency_war.kernel.cw_env_grants import (
                check_env_merge_grants,
            )
            check_env_merge_grants(gs, tuple(merge_facts), sig=_sig)
        except Exception as e:  # noqa: BLE001  触发分支失败不阻塞(留 log)
            log.warning('[cw-effect] 合并升星触发发放分支失败(不阻塞):'
                        f'{merge_facts} {e}')
        # 策略卡合成触发发放(「合成2星2费角色时获得砂金」族,注册表 = STRATEGY_MERGE_GRANTS):
        # 复用上方 merge_facts,判据 = 产物星级+费用双匹配;与上方条目各用独立 try,互不短路。
        # 发放函数内自门:仅 sim 装配态发放,live 零写。
        try:
            from sr_od.application.currency_war.kernel.cw_gain_chain import (
                check_strategy_merge_grants,
            )
            check_strategy_merge_grants(gs, tuple(merge_facts), sig=_sig)
        except Exception as e:  # noqa: BLE001  触发分支失败不阻塞(留 log)
            log.warning('[cw-effect] 策略卡合成发放分支失败(不阻塞):'
                        f'{merge_facts} {e}')
    # 专家条件触发(「首次获得 X 时,顾问入商店」族,首例 = 特邀专家:银狼):
    # 入席+级联+发放分支全走完后判一次(与购买链同时序);发放分支失败可弃,本状态写不可静默失败。
    # cw_gain_chain 模块级 import 本模块,反向 import 会成环,只能函数内惰性取。
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        expert_conditional_trigger,
    )
    expert_conditional_trigger(gs, name, rand=rand, sig=_sig,
                               evidence=evidence)
    return BenchGrantResult(placed=True, merge_steps=steps)


@dataclass(frozen=True)
class EquipAcquireReport:
    """获得后果应用结果(留存证据/测试用;零决策消费)。"""

    item: str        # 入栏装备名(调用侧传入)
    granted: str     # 送出单位名('' = 表外件无后果声明)
    star: int        # 送出单位星级(表外件 0)
    merge_steps: int  # 级联合并级数(拒落路径恒 0)
    performed: bool  # 是否发生字段写(授予分支或级联行;False = 表外件/
                     # 席满/席未观察零写)
    detail: str = ''


def apply_equip_acquire_consequence(gs: GameState, item: str, *,
                                    frame: str = '', rand: bool = False,
                                    sig: ChannelSig | None = None) -> EquipAcquireReport:
    """桥·装备获得后果应用(全渠道统一后置钩子,正本 = cw_gain_chain.on_equipment_gained):
    件名命中 EQUIP_ACQUIRE_CONSEQUENCES → 送出单位经 grant_bench_unit_cascade 入席+级联;
    表外件零写零行为。装备入栏不在本函数覆盖——入栏写端归各渠道宿主,本函数只管「获得即送」。
    """
    granted = EQUIP_ACQUIRE_CONSEQUENCES.get(item)
    if granted is None:
        return EquipAcquireReport(item=item, granted='', star=0,
                                  merge_steps=0, performed=False,
                                  detail='no_consequence_declared')
    name, star = granted
    ev = f'equip_acquire@{frame}' if frame else 'equip_acquire'
    r = grant_bench_unit_cascade(gs, name, star, rand=rand, evidence=ev,
                                 sig=sig)
    return EquipAcquireReport(item=item, granted=name, star=star,
                              merge_steps=r.merge_steps, performed=r.placed,
                              detail=r.detail)


# ===== 打捞人才库族:进入补给阶段时点检查 =====
# 卡面(id 100701,官方原文):「每次进入补给阶段后，随机获得一个未被选择的角色及其携带的装备。」
# 触发 = 进入补给阶段 N+1 后的首个成功观察帧,消费上一阶段选定时刻的未选列快照;局内首个补给阶段无源零发。

#: 持卡判定名单:任一成员 ∈ active_strategies 即持卡(打捞人才库 id 100701 / 打捞人才库+ id 100702)。
#: 命中即发放一次,非逐名发放。
_SALVAGE_STRATEGY_NAMES: tuple[str, ...] = ('打捞人才库', '打捞人才库+')

#: 未选列抽样的采样流键(cw_action_report.action_sampling_rng 解析,注入槽优先,缺省自掷)。
#: 禁为 sim 装配本键:sim 局恒在第 2 门早退,键只服务 live 与测试,装了会白白消耗 sim 采样序列。
STRATEGY_SALVAGE_RNG_TOOL: str = 'strategy_salvage'

#: 发放列角色入席星级先验:该途径单位恒 1★,升星仅经合成;rand=True 先验错不响灯,观察覆盖纠偏。
_SALVAGE_GRANT_STAR: int = 1

#: 建模假设档披露键(静态登记,无运行时动作),各键登记一件待实采假设:
#: 触发按「进入…后」时点读、未选列均匀采样、星级 1★ 先验、sim 局恒零发放;实采定案后改值或退役。
STRATEGY_SALVAGE_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_salvage_trigger_entry_reading',
    'strategy_salvage_uniform_over_unchosen',
    'strategy_salvage_star_prior',
    'strategy_salvage_sim_failclosed_decision_leg',
)


def check_strategy_supply_salvage(gs: GameState, sig: ChannelSig) -> None:
    """打捞人才库族·进入补给阶段时点检查:持卡且 ``gs.unchosen_supply`` 非空时,未选列上均匀掷
    1 列发放(char 走 grant_bench_unit_cascade rand=True 猜测写由观察纠偏;装备逐件归一,失败
    禁猜零入账留证),随后写回 None(消费即清,重入幂等)。rng 注入槽优先,缺省自掷。
    """
    strategies = gs.active_strategies.value or []
    if not any(name in strategies for name in _SALVAGE_STRATEGY_NAMES):
        return
    unchosen = gs.unchosen_supply.value
    if not unchosen:
        return
    # action_sampling_rng 住上报函数族包,模块级 import 会成环,函数内惰性取。
    from sr_od.application.currency_war.kernel.cw_action_report import (
        action_sampling_rng,
    )
    from sr_od.application.currency_war.kernel.cw_events import (
        normalize_registry_equip_name,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        _emit_defect,
    )
    roll_rng = action_sampling_rng(STRATEGY_SALVAGE_RNG_TOOL, None)
    col = roll_rng.choice(unchosen)
    if col.char:
        grant_bench_unit_cascade(
            gs, col.char, _SALVAGE_GRANT_STAR, rand=True,
            evidence=(f'strategy_salvage:{col.char}'
                      f'@{_SALVAGE_GRANT_STAR}star'),
            producer='CwScreenSupplyNode', sig=sig)
    equip_texts = (col.equip, *col.extra_equips)
    if not any(equip_texts):
        # 无装备名(char-only 列或件名全失读,读链分不出两形态):装备域零写零缺陷,
        # 失配由下一帧 equips 整表观察覆盖暴露。
        pass
    else:
        for text in equip_texts:
            norm = normalize_registry_equip_name(text) if text else ''
            if norm:
                # 装备入账:owned += 规范名(账面恒存标准名);随后走获得后果链(获得即送)。
                owned = list(gs.equips.value or [])
                owned.append(norm)
                gs.write_logic_rand(
                    gs.equips, owned, produced_by='CwScreenSupplyNode',
                    evidence=f'strategy_salvage_equip:{norm}', sig=sig)
                apply_equip_acquire_consequence(gs, norm,
                                                frame='strategy_salvage',
                                                rand=True, sig=sig)
            else:
                # 件名解析失败:禁猜,不写入,只翻来源 + 留缺陷证;错名不入账,由观察覆盖自愈。
                # 未选列不经选定窗验证,归一失败率天然高于被选列。
                if gs.equips.value is not None:
                    gs.write_logic_rand(
                        gs.equips, gs.equips.value,
                        produced_by='CwScreenSupplyNode',
                        evidence='strategy_salvage_name_unresolved',
                        sig=sig)
                _emit_defect(field_name='equips',
                             expected='strategy_salvage_equip_name',
                             actual='unresolved',
                             evidence='strategy_salvage_landing',
                             sig=sig, kind='strategy_salvage_name_unresolved')
    gs.write_logic(gs.unchosen_supply, None,
                   produced_by='CwScreenSupplyNode',
                   evidence='strategy_salvage_consumed', sig=sig)


# ===== 全都要族:补给选定时点检查 =====
# 卡面「下 N 个补给阶段选择后,额外获得所有未选择的角色及装备」(银 N=1 / 金 N=2 / 彩无 N = 每次选择后触发)。
# 配额按事件消耗:每个 applied 选择事件耗 1 格(兜底轮也是游戏侧真实选择);与打捞族同持时本族先清空 unchosen_supply,打捞条目饿死。

#: 族一次性标志位键前缀:完整键 = ``<前缀><卡名>#<已耗序号>``。
_TAKE_ALL_LATCH_PREFIX: str = 'take_all#'

#: 持卡判定与配额合一:键 = 卡规范名,int = 「下 N 个」的配额格数(全都要·银 id 131001 = 1、全都要·金 id 203501 = 2),
#: None = 显式无界(全都要·彩 id 331701,每次选择后触发),非「未配置」。
_TAKE_ALL_SUPPLY_QUOTA: dict[str, int | None] = {
    '全都要·银': 1, '全都要·金': 2, '全都要·彩': None,
}

#: 发放列角色入席星级先验:该途径单位恒 1★,升星仅经合成;rand=True 先验错不响灯,观察覆盖纠偏。
_TAKE_ALL_GRANT_STAR: int = 1

#: 建模假设档披露键(静态登记,无运行时动作),登记两件待实采假设:
#: 未选钻列的钻归属卡面未写明(零建模,列内装备随列发放)、sim 局未接决策恒零发放;实采定案后改值或退役。
STRATEGY_TAKE_ALL_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_take_all_unchosen_diamond_pending',
    'strategy_take_all_sim_failclosed_decision_leg',
)


def check_strategy_take_all_supply(gs: GameState, sig: ChannelSig) -> None:
    """全都要族·补给选定时点检查(事件消耗制:每个选择事件耗 1 格,发放即清):持卡且配额未耗尽
    时对全部未选列逐卡逐列发放(双持重复发放 = 卡面叠加语义,全链零 rng),随后写回 None(重入幂等)。
    配额封账 = ``take_all#<卡名>#<序号>`` 键追加计数(键数 ≥ 配额即耗尽);None 配额卡(彩)恒放行。
    """
    strategies = gs.active_strategies.value or []
    held = tuple(n for n in _TAKE_ALL_SUPPLY_QUOTA if n in strategies)
    if not held:
        return
    done = tuple(gs.strategy_conditional_done.value or ())
    # 门 2:前缀键数 = 已耗格数,< 配额才放行。禁布尔形(键存在 = 已耗):配额 >1 时部分耗尽会被误判耗尽 = 静默漏发。
    # None 配额卡不入 spent,恒放行无耗尽态。
    spent = {n: sum(1 for k in done
                    if k.startswith(f'{_TAKE_ALL_LATCH_PREFIX}{n}#'))
             for n in held if _TAKE_ALL_SUPPLY_QUOTA[n] is not None}
    due = tuple(n for n in held
                if _TAKE_ALL_SUPPLY_QUOTA[n] is None
                or spent[n] < _TAKE_ALL_SUPPLY_QUOTA[n])
    if not due:
        return
    # 门 3:逐未耗尽卡追加一键,先于发放分支——兜底轮(源不可记录)也在此封账;
    # None 配额卡跳过(零配额格零 done 键,发放照常)。
    for name in due:
        if _TAKE_ALL_SUPPLY_QUOTA[name] is None:
            continue
        latch = f'{_TAKE_ALL_LATCH_PREFIX}{name}#{spent[name] + 1}'
        gs.write_logic(gs.strategy_conditional_done, done + (latch,),
                       produced_by='CwScreenSupplyNode',
                       evidence=f'strategy_take_all:{name}', sig=sig)
        done = done + (latch,)
    unchosen = gs.unchosen_supply.value
    if not unchosen:
        return
    # 模块级反向 import 会成环,函数内惰性取。
    from sr_od.application.currency_war.kernel.cw_events import (
        normalize_registry_equip_name,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        _emit_defect,
    )
    # 门 5 逐卡逐列发放:多卡同持各发各的(银+金+彩),内容同源重复 = 卡面叠加语义。
    for _name in due:
        for col in unchosen:
            if col.char:
                grant_bench_unit_cascade(
                    gs, col.char, _TAKE_ALL_GRANT_STAR, rand=True,
                    evidence=(f'strategy_take_all:{col.char}'
                              f'@{_TAKE_ALL_GRANT_STAR}star'),
                    producer='CwScreenSupplyNode', sig=sig)
            equip_texts = (col.equip, *col.extra_equips)
            if not any(equip_texts):
                # 无装备名(char-only 列或件名全失读,读链分不出两形态):装备域零写零缺陷,
                # 失配由 equips 整表观察覆盖暴露。
                continue
            for text in equip_texts:
                norm = normalize_registry_equip_name(text) if text else ''
                if norm:
                    # 装备入账:owned += 规范名;随后走获得后果链(获得即送)。
                    owned = list(gs.equips.value or [])
                    owned.append(norm)
                    gs.write_logic_rand(
                        gs.equips, owned, produced_by='CwScreenSupplyNode',
                        evidence=f'strategy_take_all_equip:{norm}', sig=sig)
                    apply_equip_acquire_consequence(gs, norm,
                                                    frame='strategy_take_all',
                                                    rand=True, sig=sig)
                else:
                    # 件名解析失败:禁猜,不写入,只翻来源 + 留缺陷证;错名不入账,由观察覆盖自愈。
                    # 未选列不经选定窗验证,归一失败率天然高于被选列。
                    if gs.equips.value is not None:
                        gs.write_logic_rand(
                            gs.equips, gs.equips.value,
                            produced_by='CwScreenSupplyNode',
                            evidence='strategy_take_all_name_unresolved',
                            sig=sig)
                    _emit_defect(field_name='equips',
                                 expected='strategy_take_all_equip_name',
                                 actual='unresolved',
                                 evidence='strategy_take_all_landing',
                                 sig=sig,
                                 kind='strategy_take_all_name_unresolved')
    gs.write_logic(gs.unchosen_supply, None,
                   produced_by='CwScreenSupplyNode',
                   evidence='strategy_take_all_consumed', sig=sig)


# ===== 合成事件发放条目:穿戴 applied 出口检查 =====
# 卡面(官方原文):「合成装备时，获得2次刷新。」插入位置 = 穿戴上报函数 report_action_wear_equip_param 的 applied 出口
# (穿着即合成规则住上报,实机与 sim 同口);merges = 输入件数−输出件数,只认装备合成不认角色升星。

#: 持卡判定名单(账本条目名精确匹配):现役 = 武力刷新(id 101801),装备合成触发经济卡仅此一张。
#: 钉名单而非按 trigger/category 匹配,防同触发面的其他条目误入;后继同触发卡随其建模批入名单。
_ON_MERGE_REFRESH_STRATEGY_NAMES: tuple[str, ...] = ('武力刷新',)

#: 建模假设档披露键(静态登记,无运行时动作),登记两件实机未证事实:
#: 「合成装备时 +2 刷新」的到账时点与数值未实采;变宝为废垃圾化发生时合成事件是否照发未证。实机合成帧轨迹定案后回填 verdict。
STRATEGY_ON_MERGE_LIVE_UNVERIFIED: tuple[str, ...] = (
    'strategy_on_merge_live_timing_and_value',
    'strategy_on_merge_junked_still_grants',
)


def apply_on_merge_refresh_grant(gs: GameState, *, merges: int,
                                 frame: str = '') -> None:
    """合成事件发放条目:逐 ON_MERGE 名单条目累计 ``payload.refresh_per_compose × merges``,
    write_logic 累加进 gs.free_refresh_left(None 基 = 0 起算)。``merges`` = 本次动作内装备
    合成次数(插入位置按输入件数−输出件数现算);merges <= 0 或零命中 = no-op。"""
    if merges <= 0:
        return
    total = 0
    srcs: list[str] = []
    for e in gs.effects.entries:
        if e.spec.name not in _ON_MERGE_REFRESH_STRATEGY_NAMES:
            continue
        n = int(getattr(e.spec.payload, 'refresh_per_compose', 0) or 0)
        if n > 0:
            total += n * merges
            srcs.append(e.spec.name)
    if total <= 0:
        return
    left = gs.free_refresh_left.value
    gs.write_logic(gs.free_refresh_left,
                   (0 if left is None else int(left)) + total,
                   produced_by=('EffectLedgerBridge:' + '+'.join(srcs))
                   if srcs else 'EffectLedgerBridge',
                   evidence=(f'effect_on_merge@{frame}' if frame
                             else 'effect_on_merge'),
                   sig=_equip_bridge_sig(gs))


# ===== 刷新出对条件金条目 =====
# 卡面(id 102901,官方原文):「刷新商店时，若刷新的角色中出现2个相同的角色，获得1金币。获得4次免费刷新。」
# 「刷新商店时」只辖手动刷新(节点窗自动全刷走 sim deal_shop 另口);仅 sim 装配态执行,live 采样是猜测,金面禁猜测直写。

#: 发金观察笔证据串;刻意不带 ``sim:engine`` 前缀——该前缀语义 = sim 后端事件写,本条目是 kernel 条件发放。
#: 正常流程每次刷新前有商店入口观察锚定,本笔不触失配;连续刷新链若跳过入口观察,失配会照真报出(信号正确非缺陷)。
_REFRESH_PAIR_GOLD_EVIDENCE: str = 'strategy_refresh_pair_gold'

#: 建模假设档披露键(静态登记,无运行时动作),登记两件待实采/感知边界事实:
#: 「仅手动刷新」辖域未实采;live 多次刷新出对未重进商店时 gs.gold 读数滞后真值,下次商店入口观察锚定收敛(非缺陷)。
STRATEGY_REFRESH_PAIR_SCOPE_UNVERIFIED: tuple[str, ...] = (
    'strategy_refresh_pair_scope_unverified',
    'strategy_refresh_pair_live_lag',
)


def apply_on_refresh_pair_gold_grant(gs: GameState, payload: ShopPayload, *,
                                     frame: str = '') -> None:
    """刷新出对条件金条目:5 槽内存在任意同名 card ≥2 即发金(单次刷新至多一笔,星级不参与判定),
    金额 = Σ ON_REFRESH 经济条目的 gold_per_refresh_pair,走 observe 通道发金。
    仅 sim 装配态调用——live 采样是猜测,金面禁猜测直写;gold 未读跳过,下次刷新自动重查。
    """
    counts: dict[str, int] = {}
    for slot in payload.cards:
        card = slot.card
        if slot.kind != 'content' or card is None:
            continue
        name = str(card.name or '')
        if not name:
            continue
        counts[name] = counts.get(name, 0) + 1
    if not any(c >= 2 for c in counts.values()):
        return
    total = 0
    for e in gs.effects.entries:
        if e.spec.trigger is not TriggerKind.ON_REFRESH \
                or e.spec.category is not EffectKind.ECONOMY:
            continue
        n = int(getattr(e.spec.payload, 'gold_per_refresh_pair', 0) or 0)
        if n > 0:
            total += n
    if total <= 0:
        return
    g = gs.gold.value
    if g is None:
        return
    from sr_od.application.currency_war.kernel.cw_game_state import ChannelSig
    gs.observe(gs.gold, int(g) + total,
               evidence=(f'{_REFRESH_PAIR_GOLD_EVIDENCE}@{frame}' if frame
                         else _REFRESH_PAIR_GOLD_EVIDENCE),
               sig=ChannelSig(family='obs', actor='StrategyRefreshPairGrant',
                              mode='synthesized',
                              group_id='strategy:refresh-pair-gold'))


# ===== 到期发放条目:tick 到期段首个消费客户端 =====
# 卡面(id 101901,官方原文):「在接下来3个节点只有3个备战席位置。随后，获得3件简易装备。」
# 「随后」= 条目到期移除拍:到期列表由 advance_node 返回、条目移除即不可重入,无需第二账本或一次性标志位。

#: 简易装备池:注册表里类别为简易装备的全部装备,字母序保证确定性,口径随注册表传导。
#: 与 cw_ore_reward._SIMPLE_EQUIP_POOL 同表达式,两处独立定义不互引私有名,漂移由测试同集断言守住。
_EXPIRY_SIMPLE_EQUIP_POOL: tuple[str, ...] = tuple(sorted(
    name for name, eq in _CW.equipments.items() if eq.category == CAT_SIMPLE_EQUIP))

#: 建模假设档披露键(静态登记,无运行时动作),登记三件 desc 未载/未证事实:
#: 窗口读法沿用 advance_node「后继 N 节点」算术;到期 3 件 = 简易池逐件独立均匀可重复采样;
#: 进窗占席 >3 的压缩行为未建模(桥不截断,读链丢弃容量外命中,实机命中即缺陷)。
STRATEGY_CAPACITY_EXPIRY_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_capacity_window_node_reading',
    'strategy_expiry_grant_simple_pool_uniform',
    'bench_capacity_shrink_overflow_unmodeled',
)


def apply_effect_expiry_grants(gs: GameState, expired: list[ActiveEffect], *,
                               frame: str = '',
                               rng: random.Random | None = None) -> None:
    """到期发放条目:逐到期条目按 ``payload.expiry_simple_equips`` 件数自简易池逐件独立均匀采样,
    经 gain_equipment(rand=True)入栏;鸭子缺省 0 = 无到期发放。一次性由构造保证——到期即从
    账本移除,无重入面,不设一次性标志位。``rng`` 缺省 None = 函数内自掷,注入槽供测试钉样。
    """
    # cw_gain_chain 模块级依赖 cw_game_state(后者 import 本模块),模块级反向 import 即成环,函数内惰性取。
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        gain_equipment,
    )
    if rng is None:
        rng = random.Random()
    for eff in expired:
        n = int(getattr(eff.spec.payload, 'expiry_simple_equips', 0) or 0)
        for _ in range(max(0, n)):
            item = rng.choice(_EXPIRY_SIMPLE_EQUIP_POOL)
            evidence = f'strategy_grant_expiry:{item}'
            if frame:
                evidence = f'{evidence}@{frame}'
            gain_equipment(gs, item, rand=True, sig=_equip_bridge_sig(gs),
                           evidence=evidence, producer='EffectLedgerBridge')
