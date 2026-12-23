"""忘却之庭(混沌回忆)完整挑战(组合 op):编队屏清空并按名单填人 → 点「最终开始」发起挑战 →
两个节点依次打完回到选关。两个子 op 各自可单独运行:team_fill.TlFhTeamFillOp(清空 + 按名单填
两节点)、battle.TlFhBattleOp(等画面离开编队屏 → 逐节点开战 → 结算返回选关)。
前置:已在忘却之庭-编队屏(从选关进编队屏由调用方跑进关操作单元 select_stage.TlFhEnterStage
完成,本 op 不做导航)。
"""
from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.treasures_lightward.operations.forgotten_hall.battle import (
    TlFhBattleOp,
)
from sr_od.application.treasures_lightward.operations.forgotten_hall.team_fill import (
    TlFhTeamFillOp,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

_TEAM_SCREEN: str = '忘却之庭-编队'
_TEAM_SIZE: int = 4  #: 每个节点的队伍人数


class TlForgottenHallChallenge(SrOperation):
    """忘却之庭(混沌回忆)完整挑战:在编队屏按名单填人,点「最终开始」,打完两个节点回到选关。
    起点:忘却之庭-编队屏;终点:逐光捡金选关屏。
    副作用:发起挑战,结果写进账号的星数和战绩。编队屏上原有的队伍会被清空重填。

    :param ctx: 上下文
    :param team_names: 按节点顺序的 8 个角色中文名,前 4 人是节点一;与脸库识别名一致
    """

    #: 「最终开始」的点击上限:带到达验证的点击在验证不过时返回等待(不计节点重试预算),
    #: 按钮一直在、点了没反应时会无限点下去,到了上限转失败
    _START_CLICK_LIMIT: ClassVar[int] = 6

    def __init__(self, ctx: SrContext, team_names: list[str]):
        if len(team_names) != _TEAM_SIZE * 2:
            raise ValueError(
                f'名单须恰好 {_TEAM_SIZE * 2} 个角色(两个节点各 {_TEAM_SIZE} 人),'
                f'收到 {len(team_names)} 个')
        SrOperation.__init__(self, ctx, op_name='忘却之庭 挑战')
        self.fill_op = TlFhTeamFillOp(ctx, team_names)
        self.battle_op = TlFhBattleOp(
            ctx, [team_names[:_TEAM_SIZE], team_names[_TEAM_SIZE:]])
        self._start_clicks: int = 0  #: 「最终开始」成功点击计数(点击成功返回等待时加 1,见 _START_CLICK_LIMIT)

    @operation_node(name='进入编队屏', is_start_node=True)
    def _enter_team(self) -> OperationRoundResult:
        """入口画面判定:只认忘却之庭-编队;认不出显式失败,不做导航。"""
        current = self.check_and_update_current_screen(
            self.last_screenshot, screen_name_list=[_TEAM_SCREEN])
        if current == _TEAM_SCREEN:
            return self.round_success(wait=0)
        return self.round_fail(
            '不在忘却之庭-编队(前置:先到忘却之庭选关,再跑进关操作单元 TlFhEnterStage)')

    @node_from(from_name='进入编队屏')
    @operation_node(name='编队选人')
    def _fill(self) -> OperationRoundResult:
        """清空编队并按名单填两个节点(结果透传 TlFhTeamFillOp)。"""
        return self.round_by_op_result(self.fill_op.execute(), wait=0)

    @node_from(from_name='编队选人')
    @operation_node(name='点击最终开始')
    def _click_start(self) -> OperationRoundResult:
        """点「按钮-最终开始」发起挑战,三步统一写法(`docs/develop/sr_od/application/treasures_lightward/design.md` §3):
        先验编队屏标题行消失,再查连点上限,最后才点(不传 until)。"""
        if not self.round_by_find_area(
                self.last_screenshot, _TEAM_SCREEN, '标题-编队行').is_success:
            return self.round_success('编队屏已消失,挑战已发起', wait=2)
        if self._start_clicks >= self._START_CLICK_LIMIT:
            return self.round_fail(
                f'点了 {self._START_CLICK_LIMIT} 次「最终开始」,编队屏没有消失,挑战可能没有发起')
        result = self.round_by_find_and_click_area(
            self.last_screenshot, _TEAM_SCREEN, '按钮-最终开始',
            pre_delay=0.5, success_wait=0, retry_wait=2,
        )
        if result.is_success:
            self._start_clicks += 1
            return self.round_wait(f'已点「最终开始」({self._start_clicks})', wait=2)
        return result

    @node_from(from_name='点击最终开始')
    @operation_node(name='节点战斗')
    def _battle(self) -> OperationRoundResult:
        """等画面离开编队屏,逐节点开战,结算后返回选关(结果透传 TlFhBattleOp)。"""
        return self.round_by_op_result(self.battle_op.execute(), wait=0)
