"""货币战争 经济 / 等级 / 节奏骨架模型(纯函数:金 / 经验 / 息 / 刷新成本,EconomyEffect 消费 + 单击经验模型 + 重复性效果折算;node_plan 节点×等级节奏骨架——三层共享底层,economy/evaluate/plan 均消费)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    gold_of,
    level_of,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_ECONOMY,
    EconomyEffect,
    aggregate_economy,
)
from sr_od.application.currency_war.kernel.cw_plane_table import (
    GOLD_CAP_INTEREST,
)
from sr_od.application.currency_war.kernel.cw_registry import (
    DEFAULT_REGISTRY,
    DecisionV2Registry,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.kernel.cw_vocab import ShopCard

# ===== 经济域词汇(金/经验/刷新/卖出回金/血线族) =====


# 卖出回金 = cost × 合成倍数(2/3/4 星各再 −1 手续费),规则见
# docs/game/currency_war/research/economy.md §3(卖出退金)。
_SELL_MULT: dict[int, int] = {1: 1, 2: 3, 3: 9, 4: 27}  # 星级 → cost 倍数(3合1 折算:1星1/2星3/3星9/4星27 张基础副本);sell_refund 对 star≥2 且 cost≥2 再 −1 手续费

# 购买经验:每点一次 +XP_PER_BUY 经验、花小额金币(花金看按钮实读 level_up_cost);
# 攒够当前级门槛自动升级、溢出结转。下表 = 升下一级所需总经验。
XP_PER_BUY: int = 4
XP_TO_NEXT_LEVEL: dict[int, int] = {3: 4, 4: 6, 5: 20, 6: 40, 7: 52, 8: 72, 9: 84}
XP_CLICK_COST_FALLBACK: int = 4   # 单击经验花金兜底(level_up_cost OCR 缺失时;telemetry lv5 实测 4 金/击)
#: 玩家等级封顶:10 级后购买经验无效。
MAX_PLAYER_LEVEL: int = 10


def xp_apply_clicks(level: int, xp_cur: int, clicks: int,
                    xp_per_buy: int = XP_PER_BUY,
                    level_cap: int = MAX_PLAYER_LEVEL) -> tuple[int, int]:
    """N 次「购买经验」后的期望 (level, xp_cur)(纯函数):每击 +xp_per_buy 经验,攒满当前级门槛即升级、溢出结转;封顶 ``level_cap`` 级,达帽后购买经验无效;clicks ≤ 0 → 原值返回(无意图零推进)。
    [字段定义] level = 游戏玩家等级 1-10(整局单调,坐标系 = 游戏 XP 条);xp_cur = 当前级已攒经验;取值时机 = 意图应用时纯推算(非执行期现读);写入端 = CwScreenPrep XP 期望态账本。
    持等级帽卡时由调用方传 ``level_cap_of(gs)`` 的 resolved 值,缺省 = MAX_PLAYER_LEVEL。
    """
    if clicks <= 0 or level >= level_cap:
        return level, xp_cur   # 封顶/零意图:购买经验无效,零推进(live 语义)
    cur = xp_cur + clicks * xp_per_buy
    while level < level_cap:
        need = XP_TO_NEXT_LEVEL.get(level, 4)
        if cur < need:
            break
        cur -= need
        level += 1
    return level, cur


def xp_apply_amount(level: int, xp_cur: int, amount: int,
                    level_cap: int = MAX_PLAYER_LEVEL) -> tuple[int, int]:
    """任意经验量推进 ``(level, xp_cur)``:攒满门槛即升级、溢出结转;cap 形参缺省 = ``MAX_PLAYER_LEVEL``,达帽零推进(lv10 分母未定,不再累计)。
    通用量版原因:节点基础经验含非单击倍数(+2/+12),无法折成「购买经验击数」。
    持等级帽卡时须经 ``level_cap_of`` 随链传帽,任一处漏传会越帽高估;无卡缺省语义不变。
    """
    if amount <= 0 or level >= level_cap:
        return level, xp_cur
    cur = xp_cur + amount
    while level < level_cap:
        need = XP_TO_NEXT_LEVEL.get(level, 4)
        if cur < need:
            break
        cur -= need
        level += 1
    return level, cur


def xp_clicks_to_level(level: int, xp_cur: int,
                       xp_per_buy: int = XP_PER_BUY) -> int:
    """当前级攒到**恰升 1 级**所需的最少购买经验次数(纯函数)。
    = ceil((need − cur) / xp_per_buy);cur 已达门槛 → 1(再点一次即升)。
    已升满 MAX_PLAYER_LEVEL(10)级 → 0(点击无效,调用方零推进)。
    """
    if level >= MAX_PLAYER_LEVEL:
        return 0
    need = XP_TO_NEXT_LEVEL.get(level, 4)
    gap = need - xp_cur
    if gap <= 0:
        return 1
    return (gap + xp_per_buy - 1) // xp_per_buy

# 刷新商店实付基价 = 建模值,非 OCR 读数;实付恒 2,不随金位/次数/等级变。
# 右下角「文本-刷新金币数」rect 读到的是面板徽标(利息公式值),不是刷价,勿用作刷价。
# 状态容器 shop_refresh_cost 缺读帧回退本常量;非缺读帧读现值(长线利好改价后为 1)。
REFRESH_COST_BASE: int = 2


def card_cost(card: ShopCard) -> int:
    """牌的费用:OCR 读到用真值,未知按 3 估(费用 1-5 中位)。"""
    return card.cost or 3


def sell_refund(star: int, cost: int) -> int:
    """卖出回金(规则见 docs/game/currency_war/research/economy.md §3 卖出退金):1星 = cost;
    2星 = cost×3、3星 = cost×9、4星 = cost×27,star≥2 且 cost≥2 再 −1 手续费;cost=1 免手续费(实测 2★1费 出售 = +3 金)。
    cost≥2 的 −1 与 3/4星 倍数尚待实机核,消费侧按保守下界(mult×c−1)组装。
    """
    refund = max(cost, 1) * _SELL_MULT.get(star, 1)
    if star >= 2 and cost >= 2:
        refund -= 1  # 合成手续费;cost=1 免手续费(实测 2★1费=3 无费)
    return max(refund, 0)


def bench_char_cost(bc, gs: GameState | None = None) -> int:
    """备战角色的招募费(sell_refund / 经济决策用):char_id 已识别 → 查 CHARACTERS,未知 → 3(中费保守估)。
    银狼LV.999 档感知:gs 给定时经 :func:`effective_cost` 取当前档(升费后卖价按新费用档标准公式,无特殊口径),gs 缺省 = 注册表起始费。
    入参 = 状态容器 ``Unit``(duck 读 char_id)。"""
    c = _CW.get_char(bc.char_id) if getattr(bc, 'char_id', '') else None
    if c is None or not c.cost:
        return 3
    if bc.char_id in (_LV999_ID, _YINGYUE_ID) and gs is not None:
        return effective_cost(gs, bc.char_id)
    return c.cost


_LV999_ID: str = '银狼LV.999'   # 规范名(单一源 = _CW.characters 注册名;档分支成员,
                            # 动作报告写端族)
_YINGYUE_ID: str = '景元'  # 规范名 = _CW.characters 注册名;飞光·映月赋予型变费成员:特殊 1 费随镜流星级 3/5 费(档载体 gs.yingyue_cost_tier)

#: 飞光·映月「商店经济跟随费用档」读法 v0 披露键(未实测;读法 = 全场同名同档,含商店在架卡)。
#: 依据是攻略语非官方机制文,若真值不跟随属过量建模(读数不入合法倍数集走观察侧兜底)。
STRATEGY_YINGYUE_TIER_SHOP_FOLLOW_V0: str = (
    'strategy_yingyue_tier_shop_follow_v0')


def effective_cost(gs: GameState, char_id: str) -> int:
    """角色**当前费用档**唯一读口(观察除数/账实结算/随机授予采样空间)。
    - 银狼LV.999 → 状态容器档 ``gs.lv999_cost_tier.value``;None = 未触发任何变换,归约 3(开局档默认);
    - 景元(飞光·映月持卡局)→ ``gs.yingyue_cost_tier.value``;None = 未拿卡,落注册表起始 5 费;
    - 其余角色 → 注册表静态起始费;**未注册名 → 0**(无费用语义,禁用于金额计算——与 bench_char_cost 未知 → 3 分野,不互借);
    - 本口 = 当前费用档;静态画像族(低费集合/费用分布)语义 = 起始费,直读注册表,不经本口;
    - 第三变费成员接入时在本口扩展成员档表,禁另起平行访问器。
    """
    if char_id == _LV999_ID:
        tier = getattr(gs.lv999_cost_tier, 'value', None)
        return tier if tier in (3, 4, 5) else 3
    if char_id == _YINGYUE_ID:
        tier = getattr(gs.yingyue_cost_tier, 'value', None)
        if tier in (1, 3, 5):
            return tier
    c = _CW.get_char(char_id)
    return c.cost if c and c.cost else 0


STREAK_GOLD_TABLE: tuple[int, ...] = (1, 1, 2, 2, 2, 3, 4)
"""连胜金实测真值表(索引=连胜数,越界取末值;49/49 样本,economy.md §10.1)。

弹窗底部固定规则表,与对局状态无关:0-1→1 / 2-4→2 / 5→3 / 6+→4(末位即 6+ 档)。"""


def streak_gold(streak: int) -> int:
    """连胜奖励金(真值源 = 奖励弹窗 VLM 判读;表化)。
    查 STREAK_GOLD_TABLE,越界(连胜 6+)取表尾。"""
    idx = max(0, min(streak, len(STREAK_GOLD_TABLE) - 1))
    return STREAK_GOLD_TABLE[idx]


# ===== 息账/收入日程 =====

#: 默认利息帽 = 息封顶金位/10 的结构派生(机制真值),禁在本模块另写裸 5。
DEFAULT_INTEREST_CAP: int = GOLD_CAP_INTEREST // 10

#: 注册表 interest_cap 值域上界(10);消费位一律用本上确界,不用决策帧现值 cap_resolved。
INTEREST_CAP_SUP: int = 10


def interest(gold: int, cap: int = DEFAULT_INTEREST_CAP) -> int:
    """利息 = min(g//10, cap);g<0 按 0 计(防负金越界,p47 A1 同源)。"""
    return min(max(gold, 0) // 10, cap)


def interest_cap_resolved(interest_cap_override: int | None = None) -> int:
    """resolved 利息帽(「无覆写回默认」的单点归一):override=None → DEFAULT_INTEREST_CAP,
    覆写值(开源节流 9/利息上调 10/买断制 0)由调用方经聚合链传入。
    **0 是有效覆写**(买断制),判别只认 None,禁 ``override or 缺省`` 真值折叠——那会让买断制静默回 5。
    """
    if interest_cap_override is None:
        return DEFAULT_INTEREST_CAP
    return max(0, int(interest_cap_override))


def level_cap_resolved(level_cap_override: int | None = None) -> int:
    """resolved 等级帽(「无覆写回默认」的单点归一):override=None → MAX_PLAYER_LEVEL,
    覆写值(控制规模 7)由调用方经聚合链传入。归一 = min(MAX_PLAYER_LEVEL, max(1, 覆写)):覆写是合法收窄,非提升。
    """
    if level_cap_override is None:
        return MAX_PLAYER_LEVEL
    return min(MAX_PLAYER_LEVEL, max(1, int(level_cap_override)))


def level_cap_of(gs: GameState) -> int:
    """持卡等级帽现读(active_strategies 聚合链 → resolved):持等级帽卡(控制规模 7)→ 聚合取严(并持双帽卡更严上限赢),
    未持帽卡 → MAX_PLAYER_LEVEL。
    注意策略侧等级判据(lv9_stop 等)读注册表 level_max,是「实机无卡真值」另一把尺,禁为对齐改注册表常量。
    """
    strategies = list(gs.active_strategies.value or [])
    override = (aggregate_economy(strategies).level_cap_override
                if strategies else None)
    return level_cap_resolved(override)


def strategy_interest_floor(gs: GameState) -> int:
    """开源节流条件息顶满额(条件金「进入新节点时,如果上个节点你没有花费金币,则可获得最大利息的金币数」):
    持卡 ∧ 上节点未花费(prev_node_spent is False)→ resolved 利息帽;未持卡/已花费(True)/不可评估(None)→ 0(None 禁猜口径)。
    捕获须在滚位前(cw_gain_chain.capture_strategy_interest_topup),滚位后读恒 False、顶满恒不发。
    与 cw_registry.RegView.interest_floor() 同名异义(那是策略侧预算面地板),两域无数据耦合。"""
    if '开源节流' not in (gs.active_strategies.value or []):
        return 0
    if gs.prev_node_spent.value is not False:   # True=已花费不授;None=不可评估禁猜
        return 0
    cap = aggregate_economy(
        list(gs.active_strategies.value or [])).interest_cap_override
    return interest_cap_resolved(cap)


def cap_resolved_of_session(session: StrategySession | None) -> int:
    """session 的 cap_resolved 现读(利息帽三源归一):已持投资策略 → 聚合取 cap 覆写(并持取宽),
    未持利息帽卡 → 回 DEFAULT_INTEREST_CAP;None/0 判别语义由 :func:`interest_cap_resolved` 承载。
    消费共用本式,禁再内联 ``interest_cap×10`` 或 loss_exact 裸缺省 cap(利息律投资 cap=10 局,裸缺省 5 会低估 C_int)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import game_state_of
    # active_strategies 单一源 = gs(write_logic 选择写点)。
    strategies = (game_state_of(session).active_strategies.value
                  or []) if session is not None else []
    override = (aggregate_economy(list(strategies)).interest_cap_override
                if strategies else None)
    return interest_cap_resolved(override)


def saturation_line(cap_resolved: int) -> int:
    """利息律饱和线 g* = 10×cap_resolved(保利息门/arm2 金下限同源派生)。"""
    return 10 * cap_resolved


def next_interest_line(gold: int, cap_resolved: int) -> int | None:
    """下一利息档线(凑息卖出止盈目标):跨档所需金位线,缺口 = 本线 − 当前金。
    返回 None = 无档可跨,凑息零收益,消费位必须零发出:已达满档(gold ≥ cap×10)或买断制(cap_resolved ≤ 0)。
    """
    gold_n = int(gold or 0)
    if cap_resolved <= 0 or gold_n >= 10 * cap_resolved:
        return None
    return (min(gold_n // 10, cap_resolved - 1) + 1) * 10


def in_must_spend_zone(gold: int, session: StrategySession | None) -> bool:
    """富余段判定:g > 10 × cap_resolved(饱和线)。
    买断制语境(cap_resolved = 0)恒 False,金出口归一般判据。
    """
    cap = cap_resolved_of_session(session)
    if cap <= 0:
        return False   # 买断制不适用
    return gold > saturation_line(cap)


def in_launch_spend_zone(gold: int, session: StrategySession | None) -> bool:
    """动作发出帧溢出段判定:gold > 饱和线(与 :func:`in_must_spend_zone` 同阈值)。
    与富余段不同域,禁并键:富余段覆盖有动作决策点的 shop/备战帧,本谓词覆盖动作发出帧;两域互斥靠调用点约定。
    """
    cap = cap_resolved_of_session(session)
    if cap <= 0:
        return False   # 买断制不适用(同口径)
    return gold > saturation_line(cap)


def loss_exact(gold: int, spend: int, rounds: int, net_income: int,
               cap: int = DEFAULT_INTEREST_CAP) -> int:
    """金位 gold 花 spend 金后未来 rounds 轮的精确期望息损(双轨迹对照:基线 B 不花守饱和线 vs A 花后守线,两轨迹同收入演化)。
    rounds 由调用方按场现算,禁写死;gold<0 钳 0。
    """
    gold_cap = 10 * cap
    g0 = max(gold, 0)
    b = min(g0, gold_cap)
    a = max(g0 - spend, 0)
    total = 0
    for _ in range(rounds):
        ib, ia = interest(b, cap), interest(a, cap)
        total += ib - ia
        b = min(b + net_income + ib, gold_cap)
        a = min(a + net_income + ia, gold_cap)
    return total


def round_base_income(round_num: int) -> int:
    """基础奖励金的 **P1 规划投影**(round 单键形态;决策数学规划用)= ``reward_base_gold(1, round_num)``。
    决策数学没有 plane 入参,取 P1 键当全平面规划曲线:对 P2/P3 的 r1/r2 轮与真值有差(P2r1 真值 5,本投影返 3)。
    """
    return reward_base_gold(1, round_num)


def net_income(round_num: int, streak_pre: int,
               lost_node_type: str | None = None) -> int:
    """逐节点净收入 Ī。
    - ``round_num``:日程轮号(1 基);``streak_pre``:决策前相连胜数(进轮连胜,奖励轮照发不动计数);
    - ``lost_node_type``:上一轮若为败掉的战斗类节点则传其类型(battle/encounter/boss → LOSS_GOLD_BY_NODE),非败轮传 None;
      败补取类型表底金,是规划下界(与记账口径 loss_compensation_base 有差);现役决策消费点均传 streak_pre=0, lost_node_type=None,败补支零消费。
    """
    inc = reward_base_gold(1, round_num) + streak_gold(streak_pre)
    if lost_node_type is not None:
        inc += LOSS_GOLD_BY_NODE.get(lost_node_type, 0)
    return inc


# ===== 轮首收入三支·kernel 单一源函数族 =====


def reward_base_gold(plane: int, round_num: int) -> int:
    """基础奖励金·平面感知键(奖励轮/常规轮共用;真值源 = 弹窗 VLM 直读,economy.md §10.1):
    P1 r1=3 / r2=4;P2r1=5;P3r1 按 5 近似(无直读样本);其余轮恒 5。
    **禁按 round_num 单键直查 REWARD_BASE_GOLD_BY_ROUND**:该表键是 P1 实测的 round 键,P2r1/P3r1 会误返 3。
    """
    if plane == 1:
        return REWARD_BASE_GOLD_BY_ROUND.get(round_num, _REWARD_BASE_DEFAULT)
    return _REWARD_BASE_DEFAULT


def loss_compensation_base(plane: int, round_num: int, node_type: str) -> int:
    """战斗败轮的补发基项:按**被败节点**的基础奖励取值(平面感知键与奖励轮同款),
    ``round_num`` = 被败轮节点(败 P1r9 后 P2r1 补发按 P1r9 口径取键)。
    与 LOSS_GOLD_BY_NODE 类型表口径的冲突经分桶重放实验仍数据不足定案,维持本口径待确认。
    """
    return reward_base_gold(plane, round_num)


@dataclass(frozen=True)
class LostNodeRef:
    """被败战斗节点的引用(败补分支的取键输入)。
    ``node_type`` = 节点类型 token(battle/encounter/boss,与 LOSS_GOLD_BY_NODE 键同域);坐标系 = 节点序列台账(plane+round_num,跨位面 round 重启)。
    由调用方在战斗结算段构造:仅当上一战斗类节点败(delta<=0)且败态未被消费时传入。
    """

    plane: int
    round_num: int
    node_type: str


@dataclass(frozen=True)
class RoundStartIncome:
    """轮首收入三分支的分解账(实机/sim 记账与决策共读同一份分解)。
    ``branch`` 四值:supply=补给轮(连胜不动)、reward=奖励轮(连胜照发×倍率)、loss_comp=败补(连胜取 0)、combat=常规战斗胜轮(连胜照发×倍率);
    派发序 supply→reward→败补→常规,奖励/补给轮不发 LOSS_GOLD。
    """

    branch: str
    base: int            # 基础奖励分量(败补分支=补发基项)
    interest: int        # 利息分量(含息 flat 修饰)
    streak: int          # 连胜分量(已乘 win_reward_mult;supply/loss_comp 恒 0)
    total: int           # 三分量之和

    def as_dict(self) -> dict[str, int | str]:
        """账本行形态(sim 后端收入分支 dict 行与实机遥测行共用的投影)。"""
        return {'branch': self.branch, 'base': self.base,
                'interest': self.interest, 'streak': self.streak,
                'total': self.total}


def _streak_component(streak: int, win_reward_mult: float) -> int:
    """连胜分量 = streak_gold(进轮连胜) × win_reward_mult(四舍五入取整);倍率聚合取最大、不叠乘。
    施于连胜分量**含奖励轮**(否则持卡局奖励轮系统性少计)。
    """
    return int(round(streak_gold(streak) * win_reward_mult))


def round_start_income(
        plane: int, round_num: int, node_type: str, gold: int, streak: int,
        *, lost_node: LostNodeRef | None = None,
        win_reward_mult: float = 1.0,
        interest_flat: int = 0,
        interest_cap: int | None = None,
        interest_floor: int = 0,
        lost_round: bool = False) -> RoundStartIncome:
    """轮首收入三支单一源(分支派发 supply→reward→败补→常规):
    supply → base+息,连胜不动;reward → base+连胜×倍率+息(连胜照发);当前为战斗类节点且 ``lost_node`` 在场 → 败补(base=补发基项+息,连胜取 0,倍率不生效);其余 → 常规战斗胜轮。
    - ``lost_node``:上一战斗类节点败且败态未被消费时传入(败态跨奖励/补给轮的归宿由调用方策略决定);
    - ``lost_round``:reward 轮败局形(战败无连胜成分);战斗轮败局走败补支,不在本参数域;
    - ``interest_flat``:每节点固定息,与利息帽无关;``interest_cap``:None → DEFAULT_INTEREST_CAP;
    - ``interest_floor``:息分量下限(max(息, floor) 后再加 flat);传值只能来自 tick 闸捕获载体,禁现读 strategy_interest_floor 顶替(滚位后读恒 False,顶满恒不发);
    r8 位面大奖励与事件金不在本函数适用范围(触发面不同,调用方单列)。
    """
    if node_type == 'supply':
        base = reward_base_gold(plane, round_num)
        streak_amt = 0
        branch = 'supply'
    elif node_type == 'reward':
        base = reward_base_gold(plane, round_num)
        streak_amt = (0 if lost_round
                      else _streak_component(streak, win_reward_mult))
        branch = 'reward'
    elif lost_node is not None:
        base = loss_compensation_base(lost_node.plane, lost_node.round_num,
                                      lost_node.node_type)
        streak_amt = 0
        branch = 'loss_comp'
    else:
        base = reward_base_gold(plane, round_num)
        streak_amt = _streak_component(streak, win_reward_mult)
        branch = 'combat'
    interest_amt = (max(interest(gold, interest_cap_resolved(interest_cap)),
                        interest_floor)
                    + interest_flat)
    return RoundStartIncome(branch=branch, base=base, interest=interest_amt,
                            streak=streak_amt,
                            total=base + interest_amt + streak_amt)


#: 各节点基础收入的统一近似值;真实值随节点变(1-1=3/1-2=4,
#: 见 docs/game/currency_war/research/economy.md「基础奖励」行),奖励采集成表后替换为查表。
BASE_INCOME: int = 5

#: 败轮收入按节点类型固定(实机 gold 差分实证;见 docs/develop/sr_od/application/currency_war/
#: decisions/0439-sim-economy-income-caliber.md)。独立常量,不动 STREAK_GOLD_TABLE:
#: 那是胜轮弹窗真值(streak≥1 域),败轮走本表。
LOSS_GOLD_BY_NODE: dict[str, int] = {'battle': 2, 'encounter': 4, 'boss': 4}

#: 奖励节点基础收入查表(弹窗 VLM 判读实测:P1 1-1=3 / 1-2=4;
#: 其余轮与全部非奖励节点仍按 BASE_INCOME 近似)。与奖励轮 streak 分量成对:
#: BASE_INCOME=5 恰好盖住奖励轮照发的连胜金 table[0]=1,单独改 streak 不改本表会让奖励轮多发 1。
REWARD_BASE_GOLD_BY_ROUND: dict[int, int] = {1: 3, 2: 4}

#: P1 之外各轮基础奖励的统一近似值(与 BASE_INCOME 同值,禁在本模块另写裸 5;
#: P2r1=5 有实测定案,P3r1=5 是无直读样本的近似——详见 reward_base_gold)。
_REWARD_BASE_DEFAULT: int = BASE_INCOME

# streak 带符号(连胜 + / 连败 −);真值归宿 = gs.streak 结算覆盖写端
# (kernel/cw_game_state.py::apply_settlement_cover),经济/观察消费读状态容器。

# —— 购买经验决策 helper(机制常量 XP_TO_NEXT_LEVEL/XP_PER_BUY 在本模块)——
# 字段读统一经状态容器公共读口(kernel/cw_game_state),禁各消费点自写兜底。

def _strategy_economy(gs: GameState) -> EconomyEffect:
    """当前持有投资策略的聚合经济效果(active_strategies → 数值效果,策略层算账)。"""
    return aggregate_economy(list(gs.active_strategies.value or []))



def refresh_cost_effective(refresh_count: int = 0,
                           registry: DecisionV2Registry | None = None,
                           gs: GameState | None = None) -> int:
    """刷新 EV 判据用的参数化刷价(基价直通):``refresh_count``/``registry`` 参数保留占位,现行恒基价(长线利好 30 刷后 1 金的机制真值仍在 _CW.plaza_portals)。
    ``gs`` 给定时 = GameState.shop_refresh_cost 现场识别值;未读到(None)→ 建模基价 SHOP_REFRESH_COST。
    """
    if gs is not None:
        _v = gs.shop_refresh_cost.value
        return int(_v) if _v is not None else SHOP_REFRESH_COST
    return SHOP_REFRESH_COST


def world_shop_refresh_cost(gs: GameState) -> int:
    """当前环境改价规则下商店刷新的状态副本刷价(改价分支渲染):环境注册了 ``refresh_cost_after``
    (语义 = (刷新阈值, 新成本),如长线利好 (30, 1))且 ``gs.effects.refresh_paid`` 已达阈值 → 新成本;否则基价 REFRESH_COST_BASE。
    """
    env = gs.active_env.value
    econ = ENV_ECONOMY.get(env) if env else None
    cost_after = econ.refresh_cost_after if econ is not None else None
    if cost_after is not None and gs.effects.refresh_paid >= cost_after[0]:
        return int(cost_after[1])
    return REFRESH_COST_BASE



def xp_click_cost(gs: GameState) -> int:
    """一次「购买经验」单击花金(观察优先、逻辑兜底),来源凭 ``gs.level_up_cost`` 是否有值判别:
    - 显示价支(OCR 实读):游戏侧已算好全部折扣,原样直通不再减,下限 0;0 与缺省同义走兜底支;
    - 兜底支(观察缺省):XP_CLICK_COST_FALLBACK(恒 4)− 折扣族(xp_buy_cost_discount + 成长的快乐等级门折扣),max(0) 钳。
    出域:血本位局购经验币种为血,本函数不适用(xp_batch_payment_gate 承接);按钮显示非金数值时显示价支读数同样出域。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        level_of,
    )
    lvl_cost = gs.level_up_cost.value
    if lvl_cost:
        return max(0, int(lvl_cost))
    _level = level_of(gs)
    eff = _strategy_economy(gs)
    discount = eff.xp_buy_cost_discount
    if (eff.xp_click_discount_from_level_at
            and _level >= eff.xp_click_discount_from_level_at):
        discount += eff.xp_click_discount_from_level
    return max(0, XP_CLICK_COST_FALLBACK - discount)



def clicks_to_next_level(gs: GameState) -> int:
    """从当前 XP 到升 1 级还需的单击次数(xp 未知按 0 进度向上取整;满级返 0)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        level_of,
    )
    _level = level_of(gs)
    if _level >= MAX_PLAYER_LEVEL:
        return 0
    xp_v = gs.xp.value
    if xp_v:
        cur, need = int(xp_v[0]), int(xp_v[1])
    else:
        cur, need = 0, XP_TO_NEXT_LEVEL.get(_level, 4)
    return max(0, -(-(need - cur) // XP_PER_BUY))


# ===== 经验批支付门(币种通式):支付能力检查,非 hp 判据 =====
# 血本位局「血余额够不够买下一级」与金本位局「金不够买不起」同构。

def blood_xp_full_clicks(level: int) -> int:
    """下一级**全量击数** = ⌈XP_TO_NEXT_LEVEL[level]/XP_PER_BUY⌉(血本位「下一级血成本 ⌈need/4⌉×6」的击数项)。
    与 ``clicks_to_next_level``(剩余口径 ⌈(need−cur)/4⌉)语义不同,勿混用:cur>0 是常态,剩余口径会系统性压低门槛、恒向放行。
    满级 → 0 击(购买经验无效);1/2 级权威表未收录,按兜底 need=4 → 1 击。
    """
    if level >= MAX_PLAYER_LEVEL:
        return 0
    return -(-XP_TO_NEXT_LEVEL.get(level, 4) // XP_PER_BUY)


def xp_batch_payment_gate(balance: int | None, balance_readable: bool,
                          level: int, cost: int) -> bool:
    """经验批支付门·币种通式(纯函数):支付币余额 ≥ 整批成本(``balance ≥ blood_xp_full_clicks(level) × cost``)才买经验,True=放行。
    支付能力检查,账户读数非质量信号(血本位局血即购经验币种;金本位局的同构检查由升级发射门序资金线门承担)。
    - ``balance_readable`` = 该帧支付币读数可信位(调用方经 ``cw_discipline_rules.hp_decision_trusted`` 解析后传入);不可信或 None → False(误放与误拦代价不对称,取拒侧);
    - 禁读 hp_pay 遥测,支付币输入 = 最近可信备战帧值。
    """
    if not balance_readable:
        return False
    if balance is None:
        # 无真值帧保守拒(False):误放与误拦代价不对称,取拒侧。
        return False
    return balance >= blood_xp_full_clicks(level) * cost


def xp_batch_payment_gate_for(gs: GameState | None,
                              session: StrategySession) -> bool:
    """经验批支付门消费面适配(mode 解析 + 状态容器帧输入)。
    金本位(blood_xp_mode → None)→ True 直通;gs 缺席 → False fail-closed;
    支付币读数 = ``decision_hp`` 门后值 + ``hp_decision_trusted`` 可信位(店开态读数不可见时沿用最近备战帧可信值),level 取状态容器读口。
    """
    from sr_od.application.currency_war.kernel.cw_investments import (
        blood_xp_mode,
    )
    mode = blood_xp_mode(session)
    if mode is None:
        return True
    if gs is None:
        return False
    from sr_od.application.currency_war.kernel.cw_discipline_rules import (
        hp_decision_trusted,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import level_of
    from sr_od.application.currency_war.kernel.cw_hp_policy import decision_hp
    return xp_batch_payment_gate(decision_hp(gs, session),
                                 hp_decision_trusted(gs),
                                 level_of(gs), mode[1])



#: 刷新基价别名,非第二源:改值只改 REFRESH_COST_BASE,禁在此另写数值。
SHOP_REFRESH_COST: int = REFRESH_COST_BASE


def _expected_level(round_num: int, plane: int) -> int:
    """阶段期望等级(里程碑刻度;663 帖攻略精读实证,社区先验、无游戏定义出处)。
    P1:1-3 上5 / 1-7 遭遇前6 / boss 前 6-7(通用曲线取 6)。
    P2:2-1 即 7(升7找主C)/ 2-5 前留 7 慢D主C三星 / 2-6 升 8 搜5费 / 2-7 遭遇前阵容齐。
    P3:3-1 升 8 / 3-3+ 冲 9(3-7 boss 前瓦尔特[5费]需 9)。
    """
    if plane == 1:
        return min(4 + round_num // 2, 6)
    if plane == 2:
        return 7 if round_num <= 5 else 8    # 2-1→7(找主C);2-5 前留7慢D;2-6→8(搜5费)
    return 8 if round_num <= 2 else 9        # 3-1→8;3-3+→9(3-7 前瓦尔特)


# ===== node_plan:节点×等级×动作节奏骨架(阵容无关) =====
# plan() 读 NodeGoal.target_level 作等级 gate 地板;spend_mode 驱经济档位(allin 跳卖息 等)。
@dataclass

class NodeGoal:
    """某节点(位面-轮)的节奏目标(阵容无关骨架;阵容相关参数只有找牌目标 core 通道)。"""
    target_level: int           # 该节点目标等级(地板);plan level gate 显式 gate
    spend_mode: str             # saving/interest/level/hold/spend/allin/adaptive(经济档位)
                                # 'release' 档现役无生产位(义务语义归 economy_cycle 义务核算/disclose_budget 披露面)
    action_focus: str = ""      # 描述辅(d_search/chase_star/rush_level;指导动作偏好,不直接驱评分)
    #: DP 授权的可刷次数上界:消费侧与 plan 层 _refresh_cap 合并
    #: (release 是义务下界,激活时义务优先,未激活时许可取交)。
    #: None = 无 DP 信息,不参与合并,许可侧取原值。
    refresh_budget: int | None = None


def get_node_goal(plane: int, round_num: int, *,
                  gold: int | None = None, level: int | None = None,
                  committed: bool = True,
                  strategies: list[str] | None = None) -> NodeGoal:
    """查 (plane, round) → NodeGoal:刷新预算 > 0 → adaptive/d_search,否则 interest/hold。
    供给任意帧恒有定义;gold/level 传参不全时退 ``_expected_level`` 平滑先验 + adaptive。
    升级不占姿态位(升级资金保护归升级资格门与刷新判据,不经本预算);'release' 档不经本函数。
    """
    _partial = (gold, level)
    if any(v is not None for v in _partial) and None in _partial:
        log.debug('[cw-seam] get_node_goal 部分传参(%s)→ 走先验 fallback;迁移漏点排查',
                  ('g' if gold is not None else '-') + ('l' if level is not None else '-'))
    if None not in (gold, level):
        # 标量投影:按入参构造最小决策状态容器(无 session;字段契约见
        # cw_game_state.scalar_projection_state)。
        # 注意 session=None 时利息帽 resolved 链恒为默认值,持利息帽卡局的判据按 base 口径。
        from sr_od.application.currency_war.kernel.cw_game_state import (
            scalar_projection_state as _proj,
        )
        _st_gs = _proj(gold=gold, level=level, plane=plane,
                       round_num=round_num, strategies=strategies)
        _rolls = min(6, refresh_ev_budget(_st_gs, None))
        if _rolls > 0:
            return NodeGoal(level, 'adaptive', 'd_search',
                            refresh_budget=_rolls)
        return NodeGoal(level, 'interest', 'hold')
    return NodeGoal(_expected_level(round_num, plane), "adaptive", "rush_level")


def effective_refresh_prob(gs: GameState, level: int, cost: int) -> float:
    """轮岗感知的有效刷新概率:refresh_probs 不可得(None/非 dict)、结构内缺键、键值 ≤0 → 退基线表
    (概率条 0 = 采样不可信,轮岗只翻倍不归零);键值 >0 → 实读真值。
    """
    from sr_od.application.currency_war.data.cw_shop_odds import refresh_prob
    # refresh_probs = payload 域:离屏/缺读 None → 基线表(缺省语义同门)。
    _payload = gs.shop.value
    rp = _payload.refresh_probs if _payload is not None else None
    if not isinstance(rp, dict):
        return refresh_prob(level, cost)
    bar = rp.get(cost)
    if bar is None or bar <= 0:
        return refresh_prob(level, cost)
    return bar


# ===== 经济循环接缝族 =====
# 放 kernel 层的原因:get_node_goal 标量投影要消费接缝,kernel 禁 import 决策包(会成环)。

REFRESH_ROLL_CAP: int = 6


def _registry_of(session: StrategySession) -> DecisionV2Registry:
    """接缝函数的注册表解析:strategy_state_of(session).v3_registry 显式注入优先,缺省落 DEFAULT_REGISTRY。"""
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        strategy_state_of,
    )
    reg = getattr(strategy_state_of(session), 'v3_registry', None)
    return reg if isinstance(reg, DecisionV2Registry) else DEFAULT_REGISTRY


def _vd_core_of(session: StrategySession) -> str:
    """V_D/V_level 共用的目标核心解析(scoring.vd_target_core 同源):读意向锁定状态机的锁定阵容核心。
    未锁定或锁定阵容无效返回 ''(兜底链帧)。
    """
    from sr_od.application.currency_war.kernel.cw_intention import (
        IntentionState,
        intention_core,
    )
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        strategy_state_of,
    )
    ist = getattr(strategy_state_of(session), 'v3_intention', None)
    if not isinstance(ist, IntentionState) or ist.phase != 'locked' \
            or not ist.locked_comp:
        return ''
    from sr_od.application.currency_war.kernel.cw_comps import get_comp
    comp = get_comp(ist.locked_comp)
    if comp is None:
        return ''
    return intention_core(comp)


def _target_peak_level(gs: GameState, session: StrategySession) -> int:
    """目标核心费用档 → 概率峰值级(解析链:意向锁定核心 → 缺省 3 费)。"""
    from sr_od.application.currency_war.kernel.cw_plane_table import (
        peak_refresh_level,
    )
    core = _schedule_target_core(session)
    ch = _CW.get_char(core) if core else None
    cost = ch.cost if ch is not None and ch.cost else 3
    return peak_refresh_level(cost)


def _schedule_target_core(session: StrategySession) -> str:
    """排程目标核心解析(锁定核单一源 = _vd_core_of);未锁帧返回 '' → 调用方缺省 3 费档。"""
    return _vd_core_of(session)


def _target_core_cost(session: StrategySession) -> tuple[str, int]:
    """排程目标核心 → (核心名,费用档)(解析单一源 = _schedule_target_core,与 _target_peak_level 同链拆值)。"""
    core = _schedule_target_core(session)
    ch = _CW.get_char(core) if core else None
    cost = ch.cost if ch is not None and ch.cost else 3
    return core, cost


def _owned_core_copies(gs: GameState, core: str) -> int:
    """目标核心已持有基础副本数 j(3合1 折算:star s → 3^(s-1),1★1/2★3/3★9;bench∪deployed 逐件计)。
    身份未识别的槽不计——低估持有 → E_find 偏大 → 帽偏松(保守方向)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_units_of,
        deployed_rows_of,
    )
    front, back = deployed_rows_of(gs)
    n = 0
    for u in (*front, *back, *bench_units_of(gs)):
        if u is not None and u.char_id == core:
            n += 3 ** ((u.star or 1) - 1)
    return n


def _omega_collapse_zeroed(gs: GameState, session: StrategySession,
                           registry: DecisionV2Registry,
                           target_cost: int) -> bool:
    """归零带判据:refresh_prob(当前级, target_cost) / refresh_prob(峰值级, target_cost)
    < registry.omega_collapse_ratio → 当前级对该目标费档无望,预算归零。
    空帧豁免:非锁定核帧恒 False(对兜底假目标算归零会缩真目标供给);分母 ≤0 恒 False,防换表后除零。
    """
    if not _vd_core_of(session):
        return False
    from sr_od.application.currency_war.data.cw_shop_odds import refresh_prob
    peak = _target_peak_level(gs, session)
    denom = refresh_prob(peak, target_cost)
    if denom <= 0:
        return False
    return refresh_prob(level_of(gs), target_cost) / denom \
        < registry.omega_collapse_ratio


def _find_budget_cap(gs: GameState, session: StrategySession,
                     registry: DecisionV2Registry, target_cost: int,
                     core: str) -> int:
    """有望帧帽 ⌈−ln(1−q)·E_find⌉:E_find = expected_refreshes_for_card(level, target_cost,
    target_star=2, owned=j) = 首次集齐目标牌所需刷数的期望;q = registry.refresh_find_quantile。
    E_find=inf(P(0)≈1)时帽不覆盖,回落 6 刷帽(REFRESH_ROLL_CAP)。"""
    import math

    from sr_od.application.currency_war.data.cw_shop_odds import (
        expected_refreshes_for_card,
    )
    j = _owned_core_copies(gs, core)
    e = expected_refreshes_for_card(level_of(gs), target_cost,
                                    target_star=2, owned=j)
    if e == float('inf'):
        return REFRESH_ROLL_CAP
    return math.ceil(-math.log(1.0 - registry.refresh_find_quantile) * e)


def refresh_ev_budget(gs: GameState, session: StrategySession,
                      registry: DecisionV2Registry | None = None) -> int:
    """刷新 EV 授权刷数 = min(6 刷帽 REFRESH_ROLL_CAP, ⌊(g − R*)/刷价⌋, ⌈−ln(1−q)·E_find⌉),只花储备线之上的富余。
    求值次序 = 先归零带(``_omega_collapse_zeroed``)后帽;返回 0 = 无行动授权(下游 refresh_budget<=0 → 让位)。
    ``registry`` 显式注入优先,缺省 _registry_of(session) → DEFAULT_REGISTRY。
    """
    reg = registry or _registry_of(session)
    over = gold_of(gs) - reserve_cap(gs, session)
    if over <= 0:
        return 0
    cost = refresh_cost_effective(gs=gs)
    core, target_cost = _target_core_cost(session)
    if _omega_collapse_zeroed(gs, session, reg, target_cost):
        return 0
    return min(min(REFRESH_ROLL_CAP, over // cost),
               _find_budget_cap(gs, session, reg, target_cost, core))


def reserve_cap(gs: GameState, session: StrategySession | None) -> int:
    """R*(t) = 保利利息线 = saturation_line(cap_resolved_of_session(session))。
    利息帽必须走 cap_resolved(策略利息帽),不能 registry.interest_cap × 10 直乘——买断制(cap=0)囤金
    部分存活、利息上调(cap=10)时保利利息线会被低估。升级不占 R*(升级触发归策略层单判据)。
    """
    return saturation_line(cap_resolved_of_session(session))

