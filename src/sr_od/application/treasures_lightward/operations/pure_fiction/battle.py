"""虚构叙事节点战斗推进:进入故事 → 简报关闭 → 前进+秘技+开战 → 战斗等待 → 结算返回。

起点 = 虚构叙事-编队屏(已装配);终点 = 结算「返回虚构叙事」后到达选关
(首次三星通关的「快速通关」弹窗已处理或守候期满未弹)。"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.treasures_lightward.obs.tl_team_common import (
    get_area_center_point,
)
from sr_od.operations.sr_operation import SrOperation
from sr_od.operations.technique import UseTechnique

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

_SELECT_SCREEN: str = '逐光捡金'
_TEAM_SCREEN: str = '虚构叙事-编队'
_NODE_SCREEN: str = '忘却之庭-节点画面'  # 节点画面左栏锚(查看详情)与 FH 同构,复用其 area
_PF_QUICK_SCREEN: str = '虚构叙事-快速通关'

#: 操作单元级超时,按同族取同值(4200 秒 = 忘却之庭/末日幻影战斗操作单元的最坏口径)。
#: 本 op 有自己能结束的路径(成败浮层收尾,战斗等待分支 round_retry 受节点重试上限
#: 封顶),但「关卡简报处理」「返回虚构叙事」点完按钮的等待是 round_wait(每轮清零
#: 节点重试),点不动时会无限转,由这里兜底
_BATTLE_TIMEOUT_SECONDS: float = 4200

#: 「确认」「获得物品空白」的连点上限:点击不生效时到上限转失败,失败消息写明等的是哪条证据
_QUICK_PASS_CLICK_LIMIT: int = 6

#: 回到选关屏后守候快速通关弹窗的轮数(每轮 wait 1 秒 ≈ 10 秒):实机弹窗在操作单元
#: 返回成功约 4 秒后才出现(首次三星通关,前置关卡按快速通关补发,见
#: reports/live-result.md 5.5 第 2 条),给 2 倍余量
_QUICK_PASS_WATCH_ROUNDS: int = 10


class TlPfBattleOp(SrOperation):
    """节点战斗推进:进入故事 → 简报关闭 → 前进+秘技+开战 → 战斗等待 → 结算返回。

    起点 = 虚构叙事-编队屏(已装配);终点 = 结算「返回虚构叙事」后到达选关。"""

    STATUS_DONE: ClassVar[str] = '挑战完成'

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='虚构叙事 节点战斗',
                             timeout_seconds=_BATTLE_TIMEOUT_SECONDS)
        self._tech_used: bool = False  #: 当前节点秘技已施放(节点自动衔接共 2 节点
                                       #  一场连续战斗,全程只需一次)
        self._quick_pass_seen: bool = False  #: 守望期间见过快速通关弹窗或获得物品页
        self._watch_rounds: int = 0    #: 守望已等轮数(无弹窗时递增,封顶 _QUICK_PASS_WATCH_ROUNDS)
        self._confirm_clicks: int = 0  #: 快速通关「确认」已点次数(连点上限用)
        self._blank_clicks: int = 0    #: 获得物品页空白已点次数(连点上限用)

    @operation_node(name='进入故事', is_start_node=True, node_max_retry_times=10)
    def _start(self) -> OperationRoundResult:
        """点「进入故事」→ 到达验证:关卡简报横幅或节点画面出现。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success
                or self.round_by_find_area(screen, _NODE_SCREEN, '面板-查看详情').is_success):
            return self.round_success()
        if self.round_by_find_area(screen, _TEAM_SCREEN, '按钮-进入故事').is_success:
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _TEAM_SCREEN, '按钮-进入故事'),
                press_time=0.2)
            return self.round_retry('点击进入故事', wait=2)
        return self.round_retry('画面异常(既非编队屏也未见简报/节点)', wait=1.5)

    @node_from(from_name='进入故事')
    @operation_node(name='关卡简报处理', node_max_retry_times=8)
    def _brief(self) -> OperationRoundResult:
        """关卡简报横幅(本期战斗机制说明页)→ 点空白关闭;节点画面 → 进入战斗循环。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success:
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _SELECT_SCREEN, '区域-简报空白关闭点'),
                press_time=0.15)
            return self.round_wait('关闭关卡简报', wait=2)
        if self.round_by_find_area(screen, _NODE_SCREEN, '面板-查看详情').is_success:
            return self.round_success()
        return self.round_retry('等待节点画面', wait=1.5)

    @node_from(from_name='关卡简报处理')
    @operation_node(name='节点战斗循环', node_max_retry_times=360)
    def _battle_loop(self) -> OperationRoundResult:
        """单循环按画面特征每轮分流:结算 → 收尾;待命 → 秘技开战;其余 → 战斗中等待。

        待命态判据 = 节点画面左栏「查看详情」(PF 与 FH 节点画面同构);
        战斗中左栏被战斗 UI 替换故不误判。节点间自动衔接(游戏自动切队伍到
        下一节点出生点),一场连续战斗,秘技全程施放一次。"""
        screen = self.last_screenshot

        if (self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_AFTER_BATTLE_SUCCESS_1').is_success
                or self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_AFTER_BATTLE_SUCCESS_2').is_success):
            return self.round_success(TlPfBattleOp.STATUS_DONE)
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_AFTER_BATTLE_FAIL').is_success:
            return self.round_fail('战斗失败')

        if self.round_by_find_area(screen, _NODE_SCREEN, '面板-查看详情').is_success:
            if not self._tech_used:
                # 未施秘技:前进接近后施放(攻击型秘技施放即入战斗,本轮结束
                # 重新分流走战斗等待;增益型下一轮走到点击开战分支)
                self.ctx.controller.move('w', press_time=2)
                tech_op = UseTechnique(self.ctx)
                tech_op.execute()
                self._tech_used = True
                return self.round_retry('施放秘技', wait=3)
            # 秘技已施放:前进 + 框架标准开战(initiate_attack = 点击画面中心)
            self.ctx.controller.move('w', press_time=2)
            self.ctx.controller.initiate_attack()
            return self.round_retry('发起战斗', wait=5)

        # 战斗中等待(一局 2 节点 6 波正常 ~60 轮内,360 轮 = 30 分钟兜底退出)
        return self.round_retry('战斗进行中', wait=5)

    @node_from(from_name='节点战斗循环', status=STATUS_DONE)
    @operation_node(name='返回虚构叙事', node_max_retry_times=12)
    def _click_back(self) -> OperationRoundResult:
        """结算画面点「返回虚构叙事」→ 虚构叙事选关。

        快速通关弹窗/获得物品页已经弹出时先处理一步(连点上限与到达证据见
        _handle_quick_pass);到达选关后由「快速通关守望」节点继续等迟到的弹窗。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_TITLE').is_success:
            return self.round_success()
        handled = self._handle_quick_pass(screen)
        if handled is not None:
            return handled
        click = self.round_by_find_and_click_area(
            screen, _SELECT_SCREEN, 'PF_AFTER_BATTLE_BACK_BTN', success_wait=2)
        if click.is_success:
            return self.round_wait('返回虚构叙事中', wait=1.5)
        return self.round_retry('未找到返回按钮', wait=1)

    @node_from(from_name='返回虚构叙事')
    @operation_node(name='快速通关守望', node_max_retry_times=12)
    def _watch_quick_pass(self) -> OperationRoundResult:
        """守候首次三星通关的「快速通关」弹窗:实机弹窗在点击返回、操作单元即将返回
        成功约 4 秒后才出现,回到选关屏后每轮 1 秒守候 _QUICK_PASS_WATCH_ROUNDS 轮。

        弹窗/获得物品页在场就处理(见 _handle_quick_pass);守候期满没弹照旧成功
        (非首次三星通关不弹)。"""
        screen = self.last_screenshot
        handled = self._handle_quick_pass(screen)
        if handled is not None:
            return handled
        at_select = self.round_by_find_area(screen, _SELECT_SCREEN, 'PF_TITLE').is_success
        if self._quick_pass_seen:
            # 弹窗与获得物品页都不在 = 处理完,回到选关屏收尾
            if at_select:
                return self.round_success('快速通关弹窗已处理')
            return self.round_wait('等待获得物品页关闭', wait=1)
        if self._watch_rounds >= _QUICK_PASS_WATCH_ROUNDS:
            return self.round_success('无快速通关弹窗')
        self._watch_rounds += 1
        return self.round_wait(
            f'守候快速通关弹窗({self._watch_rounds}/{_QUICK_PASS_WATCH_ROUNDS})', wait=1)

    def _handle_quick_pass(self, screen: MatLike) -> OperationRoundResult | None:
        """快速通关弹窗/获得物品页在场上时处理一步;都不在场返回 None。

        弹窗 → 点「确认」,到达证据 = 获得物品页「点击空白处关闭」出现;
        获得物品页 → 点「区域-获得物品空白」,到达证据 = 选关屏 PF_TITLE 重新可见。
        各有连点上限,到上限转失败并写明等的是哪条证据。"""
        if self.round_by_find_area(screen, _PF_QUICK_SCREEN, '标题-快速通关').is_success:
            self._quick_pass_seen = True
            if self._confirm_clicks >= _QUICK_PASS_CLICK_LIMIT:
                return self.round_fail(
                    f'点了 {self._confirm_clicks} 次 快速通关「确认」，'
                    f'获得物品页「点击空白处关闭」没出现')
            self._confirm_clicks += 1
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _PF_QUICK_SCREEN, '按钮-确认'),
                press_time=0.15)
            return self.round_wait(f'点快速通关确认({self._confirm_clicks})', wait=1.5)
        if self.round_by_find_area(screen, _PF_QUICK_SCREEN, '文本-点击空白处关闭').is_success:
            self._quick_pass_seen = True
            if self._blank_clicks >= _QUICK_PASS_CLICK_LIMIT:
                return self.round_fail(
                    f'点了 {self._blank_clicks} 次 获得物品页空白，'
                    f'选关屏 PF_TITLE 没出现')
            self._blank_clicks += 1
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _PF_QUICK_SCREEN, '区域-获得物品空白'),
                press_time=0.15)
            return self.round_wait(f'点空白关获得物品页({self._blank_clicks})', wait=1.5)
        return None
