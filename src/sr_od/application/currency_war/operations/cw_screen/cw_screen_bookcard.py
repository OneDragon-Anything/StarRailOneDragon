"""货币战争 星徽秘典四选一画面 op:OCR 卡名 → decide_star_tome 选卡(点卡即选,弹窗自关),完成承诺固定时长 CW_OVERLAY_SETTLE_S。
观察 node = 入口 id_mark 校验 + 调 observe_bookcard_screen 落状态容器 star_tome_opts/star_tome_opts_xy;
星徽卡建档缺失 / 名单里有认不出的格 = 观察失败 round_fail 返回主循环重读(认不出的名单已带标记写进状态)。
决策动作 node = 顶部落地复查(弹窗不在 = 选卡落地,此刻才写 chosen_tome + 到账登记)
+ 出口守卫(候选空/返回 None/词表外 = fail,slot 越界 = 断言)后点卡。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.bookcard import (
    CwScreenBookcardObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickStarTomeParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_flow_const import (
    CW_OVERLAY_SETTLE_S,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_bookcard_observer import (
    observe_bookcard_screen,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenBookcard(CwOperation):
    """星徽秘典四选一画面 op:OCR 卡名 → decide_star_tome 选卡(点卡即选,弹窗自关)。
    起点:货币战争-星徽秘典四选一画面;终点:选卡完成弹窗自关(返回主循环)。
    决策面 = 策略器零参决策(打分逻辑在 strategies/impl/flow.py::decide_star_tome),本 op 零选卡倾向判断。
    决策出口守卫(全部在任何点击之前):候选空/返回 None/词表外 = 具名 fail 零盲发;
    pick idx 越界 = 断言 AssertionError。选卡坐标 = 自状态容器 star_tome_opts_xy 按 idx 取。
    """

    SCREEN_NAME: ClassVar[str] = '货币战争-星徽秘典弹窗'
    MARK_AREA: ClassVar[str] = '标识-星徽秘典'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-星徽秘典')
        # 选卡点击已发、待落地复查的星徽名:决策动作 node 顶部复查,弹窗不在 = 选卡落地
        # (此刻才写 chosen_tome + 到账登记);弹窗仍在 = 点击未落地 → 清标志重走重选
        self._pick_pending: str | None = None
        # _obs = 观察 node 的识别结果,_cards = 候选卡名读数,均供决策动作 node 消费
        self._obs: CwScreenBookcardObs | None = None
        self._cards: list[tuple[str, int]] = []

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门 + 调 observe_bookcard_screen 落状态容器 star_tome_opts/star_tome_opts_xy。
        门 miss / 星徽卡建档缺失 / 名单里有认不出的格(一张都没读到时全部认不出,也成立)
        = round_fail 返回主循环重读——认不出的名单已带标记写进状态容器,交回重读。"""
        # TODO: 读候选之前等画面稳定(刚进画面时卡名常未渲染完,第一帧常全部认不出);待跟进事项落实后移除本缺口。
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, self.SCREEN_NAME, self.MARK_AREA, crop_first=False).is_success:
            return self.round_fail('非星徽秘典画面')
        result = observe_bookcard_screen(self.ctx, screen, session=self._session())
        if result.cards_missing:
            return self.round_fail(
                '星徽秘典缺「星徽卡-N」建档(观察侧解点,双域零写)')
        if result.factions_unlisted:
            log.warning('[cw-flow-bookcard] 名单里有认不出的格'
                        '(名单已带标记写进状态,交回重读)')
            return self.round_fail('名单里有认不出的格,交回重读')
        self._obs = result.bookcard
        # 逐卡区对位后格号恒等卡位:候选 = (规范名, 点击点横向),与 star_tome_opts 同序
        self._cards = [(r.canon, x)
                       for r, x in zip(result.reading.resolved,
                                       result.reading.click_x, strict=True)]
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=5)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 决策出口守卫 → 零参决策 → 派发点卡 → round_wait。
        上轮选卡已发而弹窗不在 = 选卡落地 → 补写 chosen_tome + 到账登记后 success 返回主循环;
        弹窗仍在 = 点击未落地 → 清标志重读重选。守卫必须全部在任何点击之前(点卡不可逆)。"""
        if self._pick_pending is not None:
            _p = self._pick_pending
            self._pick_pending = None
            if not self.round_by_find_area(
                    self.last_screenshot, self.SCREEN_NAME, self.MARK_AREA,
                    crop_first=False).is_success:
                self._settle_picked_tome(_p)
                return self.round_success('星徽秘典选卡完成(重入观察裁决)',
                                          wait=CW_OVERLAY_SETTLE_S)
        cards = self._cards
        _match = getattr(self.ctx, 'cw_match', None)
        # 无 match = 局外单跑缺上下文,属预期:沿正常链路失败即可,禁加缺 match 的防御分支
        if not cards:
            return self.round_fail(
                f'决策无有效输出零盲发(候选={len(cards)})')
        pick = _match.strategy.decide_star_tome()
        if not isinstance(pick, CwActionPickStarTomeParam):
            return self.round_fail(
                f'decide_star_tome 决策无有效输出(词表外/None): {pick!r}')
        if not (1 <= pick.slot <= len(cards)):
            raise AssertionError(
                f'pick slot 越界(策略器 bug,禁钳位): '
                f'slot={pick.slot} len(候选)={len(cards)} pick={pick!r}')
        pick_name = cards[pick.slot - 1][0]
        log.info('[cw-flow-bookcard] 候选=%s → 选 %s → slot=%d',
                 [c[0] for c in cards], pick_name, pick.slot)
        # 点卡后不做效果验证:弹窗关没关由下一轮顶部 _pick_pending 落地复查裁决,
        # chosen_tome/ConfirmTome 到账随裁决出口写;用 round_wait 推进循环不烧重试预算
        self._pick_pending = pick_name
        # 点卡的机械动作在 CwActionPickStarTomeOp 内(它自 star_tome_opts_xy 按 slot-1 取坐标),本 op 只决策
        fail = self.run_action_op(pick, 'pick_star_tome')
        if fail is not None:
            return fail
        # 动作 op 自己已等过选中动画;这里不额外等待,直接重入观察裁决。
        return self.round_wait('选卡点击已发,重入观察裁决', wait=0)

    def _settle_picked_tome(self, pick_name: str) -> None:
        """落地复查出口的登记面(弹窗已关 = 选卡落地):到账登记(ConfirmTome:
        owned += 星徽)+ chosen_tome 写端。装备名与注册表对齐
        「X星徽」(标准化阵营名回拼;已是全名则原样)。"""
        if not pick_name:
            return
        from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
            register_confirm_arrival,
        )
        _eq_name = pick_name if pick_name.endswith('星徽') else f'{pick_name}星徽'
        _sess = getattr(getattr(self.ctx, 'cw_match', None), 'session', None)
        register_confirm_arrival(_sess, 'ConfirmTome', _eq_name,
                                 produced_by='CwScreenBookcard')
        if _sess is not None:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
                game_state_of,
            )
            # ChannelSig 的 actor 填本 op 类名;sig 必填,校验在 kernel/cw_game_state.py::_validate_sig
            game_state_of(_sess).write_logic(
                game_state_of(_sess).chosen_tome,
                pick_name,
                produced_by='CwScreenBookcard',
                sig=ChannelSig(family='logic_action',
                               actor='CwScreenBookcard', mode='compute'))
