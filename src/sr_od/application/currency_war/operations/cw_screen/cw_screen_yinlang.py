
"""货币战争 银狼「我来当策划」策划事件 overlay 处理 op:银狼首次升 2 星(及 5 费升 2 星)触发的二选一。
首次:升费卡(「提升费用至 4 费」;升费 = 变为下一费用档的 1 星银狼LV.999)vs 其他(破解芯片/专属装备),默认选升费——
选了升费新费档银狼刷进商店,不选停留当前费用,机会只有一次;5 费升 2 星两选项都是装备无法升费,任选其一。
识别:OCR 左/右卡区域找「提升费用」→ 那张是升费卡,无 → 任选(左);机制见 docs/game/currency_war/research/equipment_mechanics.md §7。
点卡 = 机械单发,选卡后可能自动弹「属性详情」面板:不判不关,后果归下一帧重入由外循环按当前画面重分派自愈。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.planner import (
    CwScreenPlannerObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickPlannerParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_yinlang_observer import (
    observe_planner_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenYinLang(CwOperation):
    """银狼 2 星奖励画面(弹窗标题「我来当策划」,银狼升 2★ 时触发,非随机事件)。
    起点:货币战争-银狼奖励画面出现;终点:处理完成,画面离开(返回主循环)。
    OCR 两卡 → 策略选卡 → 确认;两选项 = 扑满病毒(敌人变扑满)vs 升费卡
    (升费 = 变为下一费用档的 1 星银狼LV.999,费用档升一级、星级为 1 星)。
    选卡委托 kernel 纯函数 decide_planner 打分(升费卡基础分最高,target 银狼线加成/银狼不在场降权);handler 不写死优先级,何时升费非最优由策略模块表达。"""

    # 两卡矩形和确认钮建档在的画面;观察读链按它取卡区矩形。
    CARD_AREA_SCREEN: ClassVar[str] = '货币战争-银狼升星'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-策划事件')
        # 观察结果(观察 node 产物,决策动作 node 消费);options 恒两元素,slot 1=左卡 / 2=右卡,入口帧一次读
        self._obs: CwScreenPlannerObs | None = None

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """读屏点改道:装了模拟后端 → 生成器产物(经同名 report 落状态容器);否则调底层函数 observe_planner_screen(认一遍 + 上报)。
        卡区域没建档 = 这一轮失败,原样返回主循环。"""
        obs = cw_sim_ports.sim_or_live_observation(
            '货币战争-银狼升星', self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenPlannerObs | OperationRoundResult:
        """live 观察读链:调底层函数 observe_planner_screen 一次(认一遍 + 上报);sim 生成器产物不走本链。
        卡位 area 缺失 = 显式 round_fail 返回主循环重读,禁兜底 rect 静默降级。"""
        result = observe_planner_screen(
            self.ctx, self.last_screenshot, session=self._session())
        if result.planner is None:
            return self.round_fail(
                f'卡位 area 缺失:{result.reading.missing_area}'
                f'({CwScreenYinLang.CARD_AREA_SCREEN}),'
                '禁兜底 rect 交回重读')
        return result.planner

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=5)
    def act(self) -> OperationRoundResult:
        """零参决策 → 守卫 → 派发 CwActionPickPlannerOp → 读它交回的结果。
        派发成功即终结返回主循环重新观察(动作 op 点卡确认后立即上报完整效果分支,零落地复查);确认未生效 = 代码 bug,overlay 残留由外循环按当前画面重识别重派。
        派发不成功(动作 op 带原因失败,如「对局状态没就绪」)以 round_fail 结束本次访问,不吞掉。"""
        options = self._obs.options if self._obs is not None else []
        # 守卫序 = 先输入、后返回契约、再值域;空候选不进策略器——策略器对空候选回落 slot=1,放进去 = 盲选派发
        if not options:
            return self.round_fail(
                '[cw][planner] 决策无有效输出零盲发(候选空 options=0)')
        # 决策唯一入口 = 策略对象(零参,写槽已由 report 落状态容器),handler 禁 kernel 直调。
        # 无 match 局外不设兜底决策支:画面 op 不支持局外单独调用,缺上下文沿正常链路失败即预期,禁回填兜底分支。
        pick = self.ctx.cw_match.strategy.decide_planner()
        if not isinstance(pick, CwActionPickPlannerParam):
            return self.round_fail(
                f'decide_planner 决策无有效输出(词表外/None): {pick!r}')
        # 越界禁钳位:放行会让动作 op 按越界槽位取点、上报函数按下标取卡文,拦在派发前
        if not (1 <= pick.slot <= len(options)):
            raise AssertionError(
                f'[cw][planner] pick slot 越界(策略器 bug,禁钳位): '
                f'slot={pick.slot} len(options)={len(options)} pick={pick!r}')
        _opt_text = options[pick.slot - 1].text
        log.info('[cw][planner] 策划决策:%s → %s卡(%s)',
                 pick.reason, '左' if pick.slot == 1 else '右',
                 _opt_text[:24])
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        res = action_op_for(pick, self.ctx).execute()
        fail = self.round_fail_if_action_op_failed(res, 'pick_planner')
        if fail is not None:
            return fail
        return self.round_success('策划选卡已派发(结果已即时上报)', wait=0)
