"""货币战争 专家邀请函弹窗画面 op,只覆盖弹窗已开后的选卡(开卡动作归备战词表 CwActionOpenBookcardParam 链):
点选一个 → 该角色加入商店,或 +4 金(现金为王)→ 弹窗关回备战。
默认策略判据(kernel choose_expert_index):按状态容器上阵羁绊计数 board——①选与主力阵营(在场计数最大)同线的卡;
②无主力同线选任一在场阵营同线;③全无同线选现金为王(不引入板外新阵营)。
观察 node = 弹窗在场门 + observe_expert_invite_screen 一次(四卡羁绊解析 + 点击点解算,board 取自状态容器;卡区没建档 = round_fail 零写零上报),决策动作 node = 落地复查 + 点选,sim 不适用。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.expert_invite import (
    CwScreenExpertInviteObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickExpertInviteParam,
)
from sr_od.application.currency_war.obs.cw_expert_invite_obs import CARD_AREAS
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_expert_invite_observer import (
    observe_expert_invite_screen,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )

#: 专家邀请函弹窗画面(assets/game_data/screen_info/currency_war_expert_invitation.yml)
INVITE_SCREEN: str = '货币战争-备战-专家邀请函'
#: 弹窗 id_mark area(画面身份判定)
INVITE_MARK_AREA: str = '标识-专家邀请函'


class CwScreenExpertInvite(CwOperation):
    """专家邀请函弹窗选卡(默认策略)→ 验弹窗关(收案)。
    起点:货币战争-专家邀请函弹窗出现;终点:选卡且弹窗已关闭(返回主循环)。

    入口态单一 = 弹窗已开(外循环阶段一身份分发,分发判定单一源 =
    ``skills/sr-od-dev-currency-war/references/flow/loop.md`` §2;开卡半 = 备战词表
    ``CwActionOpenBookcardParam``,见模块 docstring)。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-书册卡处理')
        # 选卡点击已发待落地复查的 (idx, card_bonds):落地复查在决策动作 node 顶部,
        # 弹窗不在 = 选卡落地,此刻才写 chosen_expert + 到账登记;弹窗仍在 = 点击未落地 → 重走。
        self._pick_pending: tuple[int, list[str | None]] | None = None
        # 观察结果;card_bonds = 弹窗帧一次读,board = 状态容器的上阵羁绊计数。
        self._obs: CwScreenExpertInviteObs | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """弹窗在场门 + 调 observe_expert_invite_screen 一次:四卡羁绊解析 + 点击点解算 +
        上阵羁绊计数(取自状态容器不读画面;没有对局上下文 = 空表,选卡走「现金为王」兜底)
        → report 四字段一并写 expert_invite。门 miss = round_fail 返回主循环重新识别;卡区/现金区没建档 = round_fail 零写零上报。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, INVITE_SCREEN, INVITE_MARK_AREA,
                crop_first=False).is_success:
            return self.round_fail('选卡入口:邀请函弹窗未现')
        result = observe_expert_invite_screen(self.ctx, screen, session=self._session())
        if result.areas_missing:
            return self.round_fail('专家邀请函卡区域没建档(坐标解不出,零写零上报)')
        self._obs = result.expert_invite
        return self.round_success(wait=0)

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=6)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 零参决策 → 点选 → round_wait。
        上轮选卡已发 ∧ 弹窗不在 = 选卡落地 → 写 chosen_expert + 到账登记 + success 返回主循环;弹窗仍在 = 未落地 → 重走。"""
        if self._pick_pending is not None:
            _slot, _bonds = self._pick_pending
            self._pick_pending = None
            if not self.round_by_find_area(
                    self.last_screenshot, INVITE_SCREEN, INVITE_MARK_AREA,
                    crop_first=False).is_success:
                self._record_chosen_expert(_slot, _bonds)
                if _slot == 0:
                    from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
                        register_confirm_arrival,
                    )
                    _sess = getattr(getattr(self.ctx, 'cw_match', None),
                                    'session', None)
                    register_confirm_arrival(_sess, 'ConfirmExpertCash', '现金为王',
                                             produced_by='CwScreenExpertInvite')
                return self.round_success('邀请函选卡已确认(重入观察裁决)', wait=2)
        obs = self._obs
        board = obs.board if obs is not None else {}
        card_bonds = (list(obs.card_bonds) if obs is not None else [])
        # 选卡判据在 kernel choose_expert_index,经策略器消费状态容器 expert_invite 槽
        # (写槽已由 report 落状态容器,这里零参决策)。
        _match = getattr(self.ctx, 'cw_match', None)
        # 不给缺 match 上下文设早退支:画面 op 不支持局外单独调用,缺上下文在此失败即预期,禁回填单跑防御分支。
        pick = _match.strategy.decide_expert_invite()
        if not isinstance(pick, CwActionPickExpertInviteParam):
            return self.round_fail(
                f'[cw-bookcard] decide_expert_invite 决策无有效输出'
                f'(词表外/None): {pick!r}')
        # 词表值域 = 1..4 ∨ 0(0 = 现金为王);域外 = 策略器 bug,禁静默并入现金分支。
        if not (pick.slot == 0 or 1 <= pick.slot <= len(CARD_AREAS)):
            raise AssertionError(
                f'[cw-bookcard] pick slot 域外(策略器 bug,禁并入现金分支): '
                f'slot={pick.slot} 值域=1..{len(CARD_AREAS)}∨0 '
                f'pick={pick!r}')
        slot = pick.slot
        _param = pick
        pick_desc = ('现金为王(经济兜底)' if slot == 0
                     else f'卡{slot}(羁绊={card_bonds[slot - 1]})')
        # 坐标不在此取:动作 op 自状态容器 expert_invite.card_points[slot - 1]
        # ∨ cash_point(slot=0)取点执行。
        log.info('[cw-bookcard] 邀请函选卡: board=%s 卡羁绊=%s → %s',
                 board, card_bonds, pick_desc)
        # 点卡即选 + 弹窗关闭动画等待都在动作 op 内,本 op 只决策;派发直发策略产实例(0 = 现金为王)。
        # 机械部分完成即结束本次访问,弹窗关没关由下一轮落地复查裁决(顶部 _pick_pending 分支),
        # chosen_expert/到账登记随该出口写。round_wait 推进,不烧节点重试预算。
        self._pick_pending = (slot, card_bonds)
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        res = action_op_for(_param, self.ctx).execute()
        fail = self.round_fail_if_action_op_failed(res, 'pick_expert_invite')
        if fail is not None:
            return fail
        return self.round_wait('邀请函选卡点击已发,重入观察裁决', wait=1)

    def _record_chosen_expert(self, slot: int, card_bonds: list[str | None]) -> None:
        """选卡落地后记录:仅卡分支写 chosen_expert,值 = 该卡羁绊原文名(kernel choose_expert_index 仅在羁绊读出时返 1..4 槽位)。
        现金为王(slot=0)不写——chosen_expert 语义 = 受邀专家(羁绊),现金 = 无专家受邀,该事实由 ConfirmExpertCash +4 金到账登记承载。
        记录失败不阻塞收案。"""
        _sess = getattr(getattr(self.ctx, 'cw_match', None), 'session', None)
        if _sess is None or not (1 <= slot <= len(card_bonds)):
            return
        _bond = card_bonds[slot - 1]
        if not _bond:
            return
        try:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
                game_state_of,
            )
            _gs = game_state_of(_sess)
            _gs.write_logic(_gs.chosen_expert, _bond,
                            produced_by='CwScreenExpertInvite',
                            sig=ChannelSig(family='logic_action',
                                           actor='CwScreenExpertInvite',
                                           mode='compute'))
        except Exception as e:   # noqa: BLE001  记录面失败不阻塞收案
            log.warning('[cw-bookcard] chosen_expert 记录失败(不阻塞): %s', e)
