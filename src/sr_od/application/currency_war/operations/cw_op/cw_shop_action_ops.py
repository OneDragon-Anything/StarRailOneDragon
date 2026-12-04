"""商店单动作 op 集。动作 op 单方法 execute(env):机械执行(点击/拖拽),无判断;
op 框架的重试/等待语义在这一层。
非满栏常态下合成槽位买的一击张数无 research 记载,本实现保守取一击一张
(满栏例外按 merge_buy_k 一击多张),误差由下一入口的观察对账兜底。
动作 op 执行前后不做观察识别:机械执行 + 上报动作事实;双态对账归 kernel cw_reconcile,op 层不做。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionBuyCardParam,
    CwActionSellBenchParam,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_vocab import Action
    from sr_od.context.sr_context import SrContext
    from sr_od.operations.sr_operation import SrOperation  # noqa: F401


# ===== 访问账本与执行环境 =====

@dataclass
class ShopVisitLedger:
    """商店访问执行账:各计数是执行回执 detail 汇总串与上报 executed 计数的唯一来源
    (total_buy/total_xp_buy/total_refresh;编排侧分键同读此处)。
    """

    total_buy: int = 0
    total_xp_buy: int = 0   # 买经验击数(单击=+4XP 非整级;真实升级=XP 过门槛,以读屏为准)
    total_refresh: int = 0
    total_sell: int = 0
    spend_executed: int = 0
    bought_names: list[str] = field(default_factory=list)
    # `w536_merge_expect/` 买牌期望态基座(单元尾计算消费):
    buy_purchases: list = field(default_factory=list)


@dataclass
class ShopExecEnv:
    """动作 op 执行环境(画面 op 注入,动作 op 不自持画面层状态)。
    executor 为 None = 执行器端口未注入,该族动作发出即 AttributeError。
    """

    op: SrOperation
    match: object            # CurrencyWarMatch(避免运行时导入环,注解宽松)
    config: object
    click_pts: list
    level_btn: Point
    refresh_btn: Point
    ledger: ShopVisitLedger
    # 当前期望态:执行侧经状态容器单例 game_state_of(match.session) 读。
    state: GameState
    executor: ShopActionExecutor | None = None


class ShopActionExecutor:
    """商店域动作执行器端口适配。
    最小端口面 = _ctx(SrContext) / _op(宿主画面 op:拖拽原语与光标 parking 经其取 controller)。
    screen_name = 域坐标权威画面:备战域共用动作的 area 读(备战栏/出售区/购买经验按钮)
    在商店域必须解析到商店画面档;备战 runner 无本属性,消费点 getattr 缺省回落备战画面。
    """

    def __init__(self, op: SrOperation, ctx: SrContext) -> None:
        from sr_od.application.currency_war.kernel.cw_obs_core import (
            SHOP_SCREEN_NAME,
        )
        self._op = op
        self._ctx = ctx
        self.screen_name: str = SHOP_SCREEN_NAME


def _plane_of(state: GameState) -> int:
    from sr_od.application.currency_war.kernel.cw_game_state import plane_of
    return plane_of(state)


# ===== 守卫断言 =====

def guard_proposal_vs_expected(action: Action, state: GameState) -> None:
    """防策略器算术 bug 的守卫断言:提案动作引用的对象在期望态中存在且未被消费,
    断言炸出 = 策略器 bug,禁静默跳过。CwActionSellBenchParam 校验槽位占用与 expect 名一致;
    CwActionBuyCardParam 的 expect 非空时校验槽里现在的牌名 = expect(expect 为空 = 不校验)。
    """
    # 状态容器读口必须在函数顶导入:分支内 import 会把名字绑定为全函数局部变量,
    # 未执行该分支就引用会 UnboundLocalError。
    # 席位域 = BenchView.slots(BenchSlot),身份经 bench_slot_unit 解包;动作 slot = 备战栏 1 基槽号,对应 slots[slot - 1]。
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        bench_slot_unit,
    )
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_view_slots_of,
    )
    if isinstance(action, CwActionBuyCardParam):
        if not action.expect:
            return
        _actual = action.card_of(state).name or ''
        if _actual != action.expect:
            raise AssertionError(
                f'[cw-shop][guard] CwActionBuyCardParam 提案槽里的牌与提案时不一致:'
                f'slot={action.slot} expect={action.expect!r} 实际={_actual!r}'
                '(策略器 bug:过期提案——刷新后仍按旧帧买)')
        return
    if isinstance(action, CwActionSellBenchParam):
        _slots = bench_view_slots_of(state)
        tgt = (_slots[action.slot - 1]
               if 1 <= action.slot <= len(_slots) else None)

        def _cid(s) -> str:
            u = bench_slot_unit(s)
            return (u.char_id if u is not None else '') or ''

        if tgt is None:
            raise AssertionError(
                f'[cw-shop][guard] CwActionSellBenchParam 提案指向空槽/越界:'
                f'slot={action.slot} expect={action.expect!r} '
                f'bench={[(_cid(s) if s is not None else None) for s in _slots]}'
                '(策略器 bug:期望态无此对象)')
        if action.expect and _cid(tgt) != action.expect:
            raise AssertionError(
                f'[cw-shop][guard] CwActionSellBenchParam 名-槽不一致:'
                f'slot={action.slot} expect={action.expect!r} '
                f'实际={_cid(tgt)!r}'
                '(策略器 bug:跨代际提案)')


# 商店单动作 op 各住 cw_<action>_action.py;词表→op 工厂 = cw_action_registry.py。
# 本文件 = 账本 + 守卫 + 执行支撑:ShopExecEnv(op 构造时传入的域执行环境结构化包)与 ShopVisitLedger 定义在此。
