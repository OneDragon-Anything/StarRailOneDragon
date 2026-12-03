"""货币战争 专家邀请函弹窗画面 op(选卡;2026-08-30 停机钩子实机建档后实现)。

「书册卡」= 备战席占槽道具(青蓝卡+白色书册 icon+「开启」,模板
``assets/template/cw_supply/书册卡_未知.png``,find_bookcards 识别):
其开卡动作 = 备战词表 ``CwActionOpenBookcardParam``(``kernel/cw_vocab.py``);
用户裁定 2026-09-19 开卡时机归策略实现管后,动作发出点 = 策略器 entry ①
prep 实体面卡片分支(原备战环入口清场段代发撤销)——本 op 只覆盖
**弹窗已开后的选卡**:点选一个 → 该角色加入商店(由正常商店逻辑接管)/
或 +4 金 → 弹窗关回备战。

处理链(开卡半 = 备战词表 ``CwActionOpenBookcardParam`` 链承接;弹窗由外
循环阶段一身份分发进本 op,分发判定单一源 = ``skills/sr-od-dev-currency-war/references/flow/loop.md`` §2):
  弹窗在场门 → 选卡(按上阵阵容的羁绊计数 → 默认策略选卡)→ 机械部分完成即结束本次访问(落地复查收案)。
  交互事实来源 = 2026-08-30 实机人工处理实录(点槽开弹窗;点停云卡 → 弹窗关、
  回备战、停云入商店)。

默认策略判据(普查迁移 并入 kernel:单一源 =
``kernel/cw_events.choose_expert_index``,三级语义原样=在场浓度版):
用状态容器的上阵羁绊计数(board,按上阵行读时现算;没有对局对象 = 空表)→ ①选与**主力
阵营**(在场计数最大)同线的卡;②无主力同线 → 选与任一在场阵营同线的卡
(凑档边际仍正);③全无同线 → 现金为王(经济兜底,不引入板外新阵营)。
实机首例:board 仙舟3 → 四选一人工选停云(仙舟),与本判据一致。
消费唯一入口 = 策略器零参 ``decide_expert_invite()``,
写槽(弹窗载体 = 卡羁绊解析 + 上阵阵容的羁绊计数)→ 零参决策,handler 零判据实现。
行为分叉申报:E9 在案规格(13_pick_family.md §2,目标线成员优先 → 池
浓度)与实码(在场计数版)分叉,已登记待办:独立行为变更(迁移报告),
迁移保持实码行为。

形态(screens/op-layer.md 两 node 形态):观察 node + 决策动作 node 两
段直继承 SrOperation。观察 node = 弹窗在场门(标识-专家邀请函,miss =
round_fail 返回主循环重新识别)+ 调底层函数 ``observe_expert_invite_screen``
一次(认一遍 + 上报,识别单一源与画面观察器共用;读法住
``obs/cw_expert_invite_obs``:四卡区羁绊解析〔全屏 OCR 一次,各卡取落在区内
的文本,三级解析:命中羁绊注册表 → 含注册表键 → 角色名取首个羁绊〕+ 四卡区中心
与现金为王点解算;上阵阵容的羁绊计数不读画面、取自状态容器按上阵行现算,
没有对局上下文 = 空表)→
``report_screen_expert_invite_obs`` 落状态容器 ``expert_invite``(payload 打包:
card_bonds/board/card_points/cash_point 四字段同门一并上报,op-layer.md
选择坐标观察上报;卡区或现金区没建档 = 观察失败 round_fail 零写零上报)
→ obs 挂实例属性进决策 node。决策动作 node = 重入
裁决顶部(选卡点击已发 → 弹窗不在 = 选卡落地 → 此刻才写 chosen_expert +
现金为王到账登记 + success 返回主循环;在 = 点击未落地 → 清标志重走)→ 决策从
状态容器零参读(两守卫:返回词表外/None = 具名 fail 零盲发;idx 域外 = 守卫
断言;策略异常自然传播;无 match 局外不设早退支,用户裁决 2026-09-22
全族删门)→ 点选 → round_wait 循环(不烧节点
重试预算,无防御上限)。chosen_expert 与
ConfirmExpertCash 到账登记 = 落地复查点留在原位(动作事实边界,不进 report;
ConfirmExpertCash 逻辑推进 = gold +4 直推);本屏 sim 分支 = 不适用(sim 无
对应画面段,事件浮层族即时落定),等价判据主支撑 = 实机已登记行为测试与
`test_cw_screen_expert_invite.py`(观察上报的羁绊计数取自状态容器;上阵行给定
→ 选卡结果与三级判据一致,见 screens/expert_invite.md §9)。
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
        # 选卡点击已发待落地复查的 (idx, card_bonds)(零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)形态):
        # 落地复查由决策动作 node 顶部承载(弹窗不在 = 选卡落地)→ 此刻才写
        # chosen_expert + 到账登记;弹窗仍在 = 点击未落地 → 重走。
        self._pick_pending: tuple[int, list[str | None]] | None = None
        # 观察结果(观察 node 产物,决策动作 node 消费;card_bonds = 弹窗帧一次读,
        # board = 状态容器的上阵羁绊计数)。
        self._obs: CwScreenExpertInviteObs | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """弹窗在场门 + 调底层函数一次(认一遍 + 上报)→ 决策动作。

        门 miss = round_fail 早退(弹窗不在 → 返回主循环重新识别,外循环按下一帧画面
        重分发自愈;开卡缺位由备战词表 CwActionOpenBookcardParam 链承接,与本 op 无关)。
        门后调底层函数 ``observe_expert_invite_screen``:四卡羁绊解析 + 点击点解算 +
        上阵羁绊计数(取自状态容器,不读画面;没有对局上下文 = 空表,选卡走「现金为王」兜底)
        → ``report_screen_expert_invite_obs`` 四字段同门一并写 ``expert_invite``。
        卡区或现金区没建档 = 观察失败 round_fail 早退、零写零上报。"""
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

        落地复查(观察驱动,零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)形态):上轮选卡已发 → 弹窗不在 = 选卡
        落地 → 写 chosen_expert + 到账登记 + success 返回主循环;弹窗仍在 = 未落地
        → 重走。"""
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
        # 选卡判据(单一源 = kernel choose_expert_index,经策略器消费状态容器
        # expert_invite 槽;唯一入口 = 策略对象,handler 零自拟判据)。
        # 写槽已由 report 落状态容器 → 零参决策。
        _match = getattr(self.ctx, 'cw_match', None)
        # 无 match 局外不设早退支(画面 op 不支持局外单独调用,op-layer.md
        #;用户裁决 2026-09-22 全族删门):单跑缺上下文沿正常链路
        # 在此失败即预期,禁回填此类单跑防御分支。
        pick = _match.strategy.decide_expert_invite()
        # 守卫①(返回契约):词表外/None = 决策无有效输出,具名 fail
        # 零盲发(op-layer.md §1.1 出口③);消息含原值 repr = 保留证据。
        if not isinstance(pick, CwActionPickExpertInviteParam):
            return self.round_fail(
                f'[cw-bookcard] decide_expert_invite 决策无有效输出'
                f'(词表外/None): {pick!r}')
        # 守卫②(值域):词表值域 = 1..4 ∨ 0(0 = 现金为王);域外 =
        # 策略器 bug,守卫断言响亮暴露,禁静默并入现金分支
        # (op-layer.md §1.3)。
        if not (pick.slot == 0 or 1 <= pick.slot <= len(CARD_AREAS)):
            raise AssertionError(
                f'[cw-bookcard] pick slot 域外(策略器 bug,禁并入现金分支): '
                f'slot={pick.slot} 值域=1..{len(CARD_AREAS)}∨0 '
                f'pick={pick!r}')
        slot = pick.slot
        _param = pick
        pick_desc = ('现金为王(经济兜底)' if slot == 0
                     else f'卡{slot}(羁绊={card_bonds[slot - 1]})')
        # 坐标不在此取(op-layer.md §1.1 :35,坐标单一真相源 = 观察上报,
        # 禁决策段现算):动作 op 自状态容器 expert_invite.card_points[slot - 1] ∨
        # cash_point(slot=0)取点执行(``cw_pick_expert_invite_action.py``)。
        log.info('[cw-bookcard] 邀请函选卡: board=%s 卡羁绊=%s → %s',
                 board, card_bonds, pick_desc)
        # 选卡链经工厂(pick-op-unify 批:点卡即选 + 弹窗关闭动画等待迁入
        # ``CwActionPickExpertInviteOp``,本 op 只决策;定位点 = 动作 op 自
        # 状态容器 ``expert_invite.card_points[slot - 1]`` ∨ ``cash_point``(slot=0)
        # 取,op-layer.md §1.1 :35,本 op 零坐标现算)。派发 = 直发策略产
        # 实例(上报 param 即真实选择,含 0 现金为王语义)。
        # 机械部分完成即结束本次访问(零验证:用户裁定——动作层不做效果验证,判效归下一帧观察):弹窗关没关由下一轮落地复查(本方法顶部
        # _pick_pending 分支),chosen_expert/ConfirmExpertCash 到账随裁决
        # 出口。round_wait 推进循环(不烧节点重试预算,无防御上限)。
        self._pick_pending = (slot, card_bonds)
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        _env = OverlayPickExecEnv(op=self, slot=slot)
        action_op_for(_param, self.ctx, _env).execute()
        return self.round_wait('邀请函选卡点击已发,重入观察裁决', wait=1)

    def _record_chosen_expert(self, slot: int, card_bonds: list[str | None]) -> None:
        """选卡落地记录面:写 ``chosen_expert``(单次逻辑写入,申报豁免;
        调用点 = 落地复查出口,选卡落地后值才可信)。

        真选守卫照 chosen_tome 式(CwScreenBookcard):仅卡分支写,值 = 该卡
        羁绊原文名(kernel choose_expert_index 仅在羁绊读出时返 1..4 槽位);
        「现金
        为王」兜底分支(slot=0)不写——chosen_expert 语义 = 受邀专家(羁绊),现金 =
        无专家受邀,该事实由 ConfirmExpertCash +4 金到账登记通道承载(照旧
        不动)。记录面失败不阻塞收案。"""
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
