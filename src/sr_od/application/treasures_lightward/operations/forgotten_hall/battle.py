"""忘却之庭(混沌回忆)节点战斗:编队屏点「混沌回忆」按钮后调用,全自动打完全部节点。
⚠️ 仅适用忘却之庭:虚构叙事/末日幻影的发起与节点结构不同,不可套用,需另行建档。
调用方在编队屏点击「混沌回忆」按钮后调用本 op(本 op 不点按钮);先判是否已在节点画面,
有弹窗(记忆紊流说明)先关 → 前进/秘技/开战 → 下个节点循环 → 「挑战成功」点「返回忘却之庭」收尾。
星启模式(三个节点)每个节点打完先出节点结算页,点「前往节点二」去下一个节点;
最后一个节点打完出最终结算页(只有「重新挑战」「返回忘却之庭」),点「返回忘却之庭」回选关。
节点队伍按 ``node_teams`` 顺序消费(第 N 次待命态 = 第 N 节点)。
"""

from __future__ import annotations

from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.battle.start_fight_for_elite import StartFightForElite
from sr_od.operations.sr_operation import SrOperation
from sr_od.services.character.character_def import Character

_SELECT_SCREEN: str = '逐光捡金'
_TEAM_SCREEN: str = '忘却之庭-编队'
_NODE_SCREEN: str = '忘却之庭-节点画面'
_RESULT_SCREEN: str = '末日幻影-节点结算'  # 星启模式的节点结算页与末日幻影同页,复用其 area

#: 结算页「前往节点二」的连点上限(点完返回等待,等待不清节点重试次数,防点了没用时无限点)
_NEXT_NODE_CLICK_LIMIT: int = 6

#: 最终结算页「返回忘却之庭」的连点上限(与「前往节点二」同一套三步写法,上限同款)
_FINAL_BACK_CLICK_LIMIT: int = 6

#: 结算页认出标题但两个按钮都不认识时的有限重试次数。实机测得按钮比标题晚出约 4 秒,
#: 每轮等 2 秒,4 轮约 8 到 12 秒(两倍余量);超过还不认识按未知结算页失败,不空等
_UNKNOWN_RESULT_RETRY_LIMIT: int = 4

#: 操作单元级超时:星启三节点最坏 40 轮全打完(实机自动战斗一轮 1.2 到 1.5 分钟,含过渡)。
#: 战斗等待等分支是每轮清零节点重试的等待,框架的节点重试上限管不住,由这里兜底
_BATTLE_TIMEOUT_SECONDS: float = 4200


class TlFhBattleOp(SrOperation):
    """忘却之庭/混沌回忆节点战斗推进:逐节点施放秘技开战打完,直到全部
    节点结算返回选关。常规模式两个节点;星启模式三个节点,节点之间的
    节点结算页自动点「前往节点二」,最后一个节点打完的最终结算页(只有
    「重新挑战」「返回忘却之庭」两个按钮)自动点「返回忘却之庭」。
    起点:忘却之庭-编队屏(已填人已装配),或节点结算页;终点:选关画面(挑战完成)。"""

    STATUS_SUCCESS: ClassVar[str] = '挑战成功'
    STATUS_FAIL: ClassVar[str] = '战斗失败'

    def __init__(self, ctx: SrContext, node_teams: list[list[str]]):
        """
        Args:
            node_teams: 每节点编队的角色中文名列表(外层=节点顺序,内层 4 人按槽位序;
                与 TlFhTeamFillOp 填充一致,秘技顺序按角色 technique_type 决策)。
                从节点结算页起跑时只传还没打的节点(待命态按出现顺序消费这份名单)。
        """
        SrOperation.__init__(self, ctx, op_name='逐光捡金 节点战斗',
                             timeout_seconds=_BATTLE_TIMEOUT_SECONDS)
        self.teams: list[list[Character]] = []
        for names in node_teams:
            team: list[Character] = []
            for name in names:
                char = next((c for c in self.ctx.character_service.characters if c.cn == name), None)
                if char is None:
                    # 构造期参数错误直接 raise(run_operation 捕获后干净上报);
                    # 不能用 round_fail —— 其返回值在 __init__ 里会被丢弃
                    raise ValueError(f'未知角色名: {name}')
                team.append(char)
            self.teams.append(team)
        self._node_idx: int = 0            #: 当前待填充的节点(0 基,按待命态出现顺序消费)
        self._next_node_clicks: int = 0    #: 结算页「前往节点二」已点次数,到节点画面待命态时清零
        self._final_back_clicks: int = 0   #: 最终结算页「返回忘却之庭」已点次数,到待命态时清零
        self._unknown_result_rounds: int = 0  #: 结算页按钮全不认识的累计轮数,认出按钮或到待命态时清零

    @operation_node(name='等待进入节点画面', is_start_node=True, node_max_retry_times=30)
    def _wait_enter(self) -> OperationRoundResult:
        """确认已离开编队屏并进入节点画面(或其首波弹窗、节点间的结算页);加载过渡则等待。"""
        screen = self.last_screenshot
        if (self._is_node_standby(screen) or self._popup_visible(screen)
                or self._on_node_result_page(screen)):
            return self.round_success()
        if self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success:
            return self.round_retry('仍在编队屏(按钮未生效或调用方未点击)', wait=1)
        return self.round_wait('节点画面加载中', wait=1)

    @node_from(from_name='等待进入节点画面')
    # 循环由 round_wait/round_retry 机制自动重跑本节点,不声明自环(自环出边会吞成功结果)
    @operation_node(name='节点循环', node_max_retry_times=240)
    def _node_loop(self) -> OperationRoundResult:
        """按画面特征分流的节点状态机(选关到达 → 收尾;最终结算页 → 返回选关;
        节点结算页 → 前往下一节点;弹窗 → 关闭;待命 → 开战;其余 → 等待)。
        弹窗检查必须前置:记忆紊流说明弹窗全屏暗化会遮蔽待命态三锚,
        埋进待命态分支内将永远不可达。
        """
        screen = self.last_screenshot

        # 1. 选关屏上的成败浮层 / 选关标题(点过「返回忘却之庭」以后的到达证据)→ 收尾
        if (self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_AFTER_BATTLE_SUCCESS_1').is_success
                or self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_AFTER_BATTLE_SUCCESS_2').is_success):
            return self.round_success(TlFhBattleOp.STATUS_SUCCESS)
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_AFTER_BATTLE_FAIL').is_success:
            return self.round_fail(TlFhBattleOp.STATUS_FAIL)
        if self._final_back_clicks > 0 and self.round_by_find_area(
                screen, _SELECT_SCREEN, 'FH_TITLE').is_success:
            # 计数大于 0 才认:编队屏与选关屏同位同文有「忘却之庭」,防战斗流程中误判到达
            return self.round_success(TlFhBattleOp.STATUS_SUCCESS)

        # 2. 节点结算页:最终结算页 → 返回选关;中间结算页 → 前往下一个节点
        # (待命态是「前往节点二」的到达证据,对上了就不再点)
        if self._on_node_result_page(screen) and not self._is_node_standby(screen):
            if self.round_by_find_area(screen, _RESULT_SCREEN, '按钮-返回忘却之庭').is_success:
                self._unknown_result_rounds = 0
                if self._final_back_clicks >= _FINAL_BACK_CLICK_LIMIT:
                    return self.round_fail(
                        f'点了 {_FINAL_BACK_CLICK_LIMIT} 次 按钮-返回忘却之庭，'
                        f'{_SELECT_SCREEN} 的 FH_TITLE 未出现')
                rect = self._area_rect(_RESULT_SCREEN, '按钮-返回忘却之庭')
                self.ctx.controller.click(
                    Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2), press_time=0.15)
                self._final_back_clicks += 1
                return self.round_wait(
                    f'最终结算页点「返回忘却之庭」({self._final_back_clicks})', wait=3)
            if self.round_by_find_area(screen, _RESULT_SCREEN, '按钮-前往节点二').is_success:
                self._unknown_result_rounds = 0
                if self._next_node_clicks >= _NEXT_NODE_CLICK_LIMIT:
                    return self.round_fail(
                        f'点了 {_NEXT_NODE_CLICK_LIMIT} 次 按钮-前往节点二，'
                        f'{_NODE_SCREEN} 的待命态未出现')
                rect = self._area_rect(_RESULT_SCREEN, '按钮-前往节点二')
                self.ctx.controller.click(
                    Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2), press_time=0.15)
                self._next_node_clicks += 1
                return self.round_wait(f'结算页点「前往节点二」({self._next_node_clicks})', wait=3)
            # 标题认得、按钮一个都不认识:按钮可能比标题晚出,有限重试后按未知页失败
            self._unknown_result_rounds += 1
            if self._unknown_result_rounds >= _UNKNOWN_RESULT_RETRY_LIMIT:
                return self.round_fail('结算页上没找到认识的按钮')
            return self.round_retry('结算页按钮尚未出现', wait=2)

        # 3. 弹窗(全屏暗化,遮蔽三锚)→ 关闭
        if self._popup_visible(screen):
            # 不走 round_by_click_area:框架点击 press_time=0(短按),锁光标场景
            # 需非零按压才生效(实机 0.1s+ 有效,0s 落空);坐标从建档 area 中心取
            rect = self._area_rect(_NODE_SCREEN, 'NODE_FIRST_CLICK_EMPTY')
            if rect is not None:
                center = Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2)
                self.ctx.controller.click(center, press_time=0.15, pc_alt=True)
            return self.round_wait('关闭记忆紊流说明', wait=1)

        # 4. 节点待命态 → 节点流程(前进→秘技→开战)
        if self._is_node_standby(screen):
            self._next_node_clicks = 0
            self._final_back_clicks = 0
            self._unknown_result_rounds = 0
            if self._node_idx >= len(self.teams):
                return self.round_fail(f'节点待命但队伍预算用尽(共 {len(self.teams)} 节点)')
            team = self.teams[self._node_idx]
            self.ctx.controller.move('w', press_time=2)
            op = StartFightForElite(
                self.ctx,
                character_list=team,
                skip_point_check=True,       # 逐光捡金秘技点固定,跳过识别
                skip_resurrection_check=True,
            )
            op_result = op.execute()
            if not op_result.success:
                return self.round_fail(f'节点 {self._node_idx + 1} 开战失败: {op_result.status}')
            self._node_idx += 1
            return self.round_wait(f'节点 {self._node_idx} 开战指令完成', wait=3)

        # 5. 战斗进行中 / 加载过渡
        return self.round_wait('战斗进行中', wait=3)

    @node_from(from_name='节点循环', status=STATUS_SUCCESS)
    @operation_node(name='点击返回忘却之庭', node_max_retry_times=12)
    def _click_back(self) -> OperationRoundResult:
        """结算画面点返回(3.x 文案「返回忘却之庭」,旧文案「返回逐光捡金」兜底)。
        首次 3 星通关最高解锁关会先弹「快速通关」补发列表(视同 3 星通关所有前置)
        → 点确认 → 获得物品页(点击空白关闭)→ 之后才是结算返回,需依次处理。
        """
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'FH_TITLE').is_success:
            return self.round_success()
        # 快速通关补发列表 → 点确认
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'AFTER_BATTLE_QUICK_PASS_TITLE').is_success:
            click = self.round_by_find_and_click_area(
                screen, _SELECT_SCREEN, 'AFTER_BATTLE_QUICK_PASS_CONFIRM', success_wait=2)
            if click.is_success:
                return self.round_wait('确认快速通关补发', wait=1.5)
            return self.round_retry('快速通关弹窗未找到确认按钮', wait=1)
        # 获得物品页(点击空白关闭)→ 点页面空白区
        if self.round_by_find_area(screen, _SELECT_SCREEN, 'AFTER_BATTLE_QUICK_PASS_EMPTY').is_success:
            rect = self._area_rect(_SELECT_SCREEN, '按钮-获得物品空白')
            if rect is not None:
                self.ctx.controller.click(
                    Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2),
                    press_time=0.15)
            return self.round_wait('关闭获得物品页', wait=1.5)
        for btn_area in ('FH_AFTER_BATTLE_BACK_BTN_2', 'FH_AFTER_BATTLE_BACK_BTN_1'):
            click = self.round_by_find_and_click_area(
                screen, _SELECT_SCREEN, btn_area, success_wait=2)
            if click.is_success:
                return self.round_wait('返回忘却之庭中', wait=1)
        return self.round_retry('未找到返回按钮', wait=1)

    def _is_node_standby(self, screen) -> bool:
        """节点待命态判定:节点画面三锚齐(剩余轮+状态效果+查看详情)。

        战斗中左栏被战斗 UI 替换,三锚不齐故不会误判;加载过渡亦不齐。
        """
        return (self.round_by_find_area(screen, _NODE_SCREEN, '标识-剩余轮行').is_success
                and self.round_by_find_area(screen, _NODE_SCREEN, '面板-状态效果').is_success
                and self.round_by_find_area(screen, _NODE_SCREEN, '面板-查看详情').is_success)

    def _area_rect(self, screen_name: str, area_name: str):
        """某画面某 area 的 pc_rect(点击坐标来源;屏/area 缺失 None)。"""
        si = self.ctx.screen_loader.get_screen(screen_name)
        if si is None:
            return None
        area = next((a for a in si.area_list if a.area_name == area_name), None)
        return area.pc_rect if (area is not None and area.pc_rect is not None) else None

    def _popup_visible(self, screen) -> bool:
        """记忆紊流说明弹窗是否可见(首波进入时)。"""
        return self.round_by_find_area(screen, _NODE_SCREEN, 'NODE_FIRST_CLICK_EMPTY').is_success

    def _on_node_result_page(self, screen) -> bool:
        """是否在节点结算页上(中间结算页与最终结算页共用同一标题,按钮再区分)。"""
        return self.round_by_find_area(screen, _RESULT_SCREEN, '标题-挑战结束').is_success
