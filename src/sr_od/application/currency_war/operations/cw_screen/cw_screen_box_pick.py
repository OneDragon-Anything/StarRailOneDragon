"""货币战争 备战-武装箱四选一画面 op:外循环身份分发进本 op → OCR 卡名 → decide_box_card 选卡决策
→ 点卡(点卡选中即确认,单步无独立确认钮;点卡名带下方一点 y=290 避「查看详情」按钮)
→ 选卡即终结返回主循环,选卡落地由下一帧观察覆盖。
决策分层:打分只在策略契约 decide_box_card 与 kernel 机器 pick_equipment 两处,本 op 禁第二打分实现;
decide_box_card 异常留存证据后上抛、返回越界索引同 fail-closed 上抛,禁无声回落内联打分。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.box_pick import (
    CwScreenBoxPickObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickBoxCardParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_box_pick_observer import (
    observe_box_pick_screen,
)
from sr_od.application.currency_war.prep_actions import OVERLAY_ANIM_WAIT_S
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenBoxPick(CwOperation):
    """武装箱 4 选 1 选卡画面 op(选卡即终结;单选族例外,判据 = screens/README.md §3)。
    起点:货币战争-武装箱 4 选 1 画面;终点:选卡完成(选卡即终结,返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = '货币战争-备战-武装箱选择'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name=CwScreenBoxPick.SCREEN_NAME)
        # 观察结果(观察 node 产物,决策动作 node 消费)。
        self._obs: CwScreenBoxPickObs | None = None
        # 标准化读数 [(标准注册名, 卡 x 中心), ...],x 升序;卡名与坐标上报入状态容器
        # box_card_names/box_card_names_xy,本 op 零坐标现算
        self._cards: list[tuple[str, int]] = []

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口识别标志复验 + OCR 卡名 → 逐格归一 → report 落状态容器。
        闸(识别标志 miss = 非本画面;缺档 = 配置问题;卡名空 = 变体字型/动画帧;
        名单里有认不出的格)都 round_fail 返回主循环重派——认不出的名单已带标记写进
        状态容器,交回重读(重观察语境禁猜,禁盲点首卡)。"""
        # TODO: 读候选之前等画面稳定(刚进画面时卡名常未渲染完,第一帧常全部认不出);待跟进事项落实后移除本缺口。
        screen = self.last_screenshot
        # 入口识别标志复验:外循环已按画面分发,这里机械复验防误派;miss = 失败返回主循环按画面重分发
        if not self.round_by_find_area(
                screen, CwScreenBoxPick.SCREEN_NAME, '标识-请选择',
                crop_first=False).is_success:
            return self.round_fail('非武装箱选择画面(标识-请选择 miss)')
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenBoxPick.SCREEN_NAME, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        # 卡名-x 配对统一自 obs 派生(sim/live 两模式同径);y 分量仅供动作 op 点卡避让,这里只留 x
        self._cards = [(n, x)
                       for n, (x, _y) in zip(obs.card_names, obs.points or [],
                                             strict=False)]
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenBoxPickObs | OperationRoundResult:
        """实机读链:调底层函数 observe_box_pick_screen 一次(认一遍 + 上报);sim 生成器产物不走本链。"""
        screen = self.last_screenshot
        result = observe_box_pick_screen(self.ctx, screen, session=self._session())
        if result.areas_missing:
            # 画面档缺卡名行或装备卡区(配置问题):名单没有格可写,交回主循环(缺档每帧都在,重读也无用但归因清晰)
            return self.round_fail('武装箱选择画面档缺卡名行或装备卡区域(配置问题)')
        if result.cards_unread:
            # 未读到卡名(变体字型/动画帧)= 交回主循环重观察禁猜;禁盲点首卡兜底,选错不可逆
            return self.round_fail('OCR 未读到卡名(变体/动画帧),交回重派')
        if result.names_unlisted:
            log.warning('[cw][boxpick] 名单里有认不出的格'
                        '(名单已带标记写进状态,交回重读)')
            return self.round_fail('名单里有认不出的格,交回重读')
        # 三道闸已过 = 名单干净、坐标齐,载荷必在(底层函数只在这些失败路径上留 None)
        assert result.box_pick is not None
        return result.box_pick

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=5)
    def act(self) -> OperationRoundResult:
        """选卡决策(fail-closed)→ 选卡链经 CwActionPickBoxCardOp 派发(点卡选中即确认 + 动画等待 + 自上报住动作 op,
        点击坐标 = 状态容器 box_card_names_xy[idx] 动作 op 自取)→ 选卡即终结返回主循环,选卡落地归下一帧观察覆盖。
        无 match 局外不设早退支;派发实例携真实选中下标(上报 param 即真实选择)。"""
        # 无 match = 局外单跑缺上下文,属预期:沿正常链路失败即可,禁加缺 match 的防御分支
        slot = self._decide_card_slot([n for n, _ in self._cards])
        chosen = self._cards[slot - 1][0]
        fail = self.run_action_op(CwActionPickBoxCardParam(slot=slot), 'pick_box_card')
        if fail is not None:
            return fail
        log.info(f'[cw][boxpick] 选卡 {chosen} → 点击已发(选卡即终结,'
                 '交回外循环)')
        return self.round_success(
            f'选卡 {chosen}(选卡即终结,交回外循环)',
            wait=OVERLAY_ANIM_WAIT_S)

    def _decide_card_slot(self, names: list[str]) -> int:
        """选卡决策(局内专用,状态容器写归观察 node 的 report 调用,本方法只决策):
        策略契约 decide_box_card,fail-closed(异常留存证据上抛/越界上抛,禁无声回落)。
        返回 1 基槽号(1..len(names))。"""
        try:
            slot = self.ctx.cw_match.strategy.decide_box_card().slot
        except Exception:   # noqa: BLE001  留存证据后显式上抛,禁无声回落
            import traceback

            log.error('[cw!][boxpick] decide_box_card 异常(留证后上抛):\n%s',
                      traceback.format_exc())
            raise
        if not (1 <= slot <= len(names)):
            raise ValueError(
                f'decide_box_card 返回越界槽位 {slot}(实读卡数 '
                f'{len(names)});策略契约违约 fail-closed,禁回落内联选卡')
        return slot
