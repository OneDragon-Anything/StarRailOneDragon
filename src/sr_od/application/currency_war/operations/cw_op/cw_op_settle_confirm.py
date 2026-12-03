"""货币战争 结算确认动作 op(规范 = skills/sr-od-dev-currency-war/references/flow/action-op.md §1 零读屏、§4 触发点 1;
screens/op-layer.md §2.1 画面框 op 形态;跃迁判定 = kernel
report_node_advance)。

非策略动作面(不经动作注册表、无 CwAction param;画面框 op 惯例形态,
动作 op 规范 = skills/sr-od-dev-currency-war/references/flow/action-op.md §1)。
职责 = 点一下「货币战争-结算/按钮-继续挑战」(画面档固定坐标)→
``report_node_advance(trigger='settle_confirm')`` → 返回。

**去证据门 = 点击即上报**:动作 op 不做任何确认——点了就是
上报推进;推进里只有 node_pos 为观察态(source==observation 且 value
在场)才落账(观察态门为唯一门,kernel ``report_node_advance``
结构性承载;P2 末终局确认走 kernel 终局事件式出口 applied=True
reason='match_end',零写入零推进)。转移证据机制(探测识别标志/等待/bail/补报)
已停用。无证据等待 ⇒「上报先于下一节点任何画面渲染」恒成立。死点击
自愈链:幻影上报(logic 态)→ 重试点击再上报被观察态门挡(零推进)→
某次点击落地 → 备战帧读数 = hist → 等值 reanchor 翻锚定 → 下一节点
解锁(最坏损失 = 幻影那次多 tick 一档发放,用户已知悉接受)。

**画面由宿主认**(动作 op 零读屏):本 op 不截图、不找钮、不认画面。
「继续挑战」在不在由宿主 ``CwScreenBattleWait`` 每轮先认,认出结算帧才
委托——所以本 op 没有「在别的画面上点这个坐标」的路径。一次运行只点
一下;点击没生效时宿主在下一轮再委托,结算屏一次停留里的停留计数与
长按兜底的触发放宿主(宿主每轮重入结算分支,本 op 不驻留)。

**归属界定**:随本 op 的仅 = 点击(含长按形态)/兑现回调/推进上报;结算
读点、``_record_round_outcome``、rounds_done 计数、停留计数等结算链记留
宿主 ``CwScreenBattleWait``。战败分支不进本 op、不推进(终局流转,
节点序止于终局)。完成判据白名单(``SETTLE_COMPLETION_ANCHORS``/
``hit_settle_completion_anchor``)= 宿主 ③段出口判定独用
(``cw_screen_battle_wait.py``)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        LogicOutcome,
    )
    from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl


class CwOpSettleConfirm(CwOperation):
    """点一下结算画面的「继续挑战」,把战斗节点推进到下一个节点。
    起点:货币战争-结算画面(宿主战斗等待画面 op 每轮认出结算帧后委托;本 op 不认画面);
    终点:货币战争-结算画面(点击后留在原画面,转没转走由宿主下一轮判)。

    按动作 op 规范零读屏执行:点击点 = 画面档「按钮-继续挑战」中心,不截图、不找钮;
    一次运行只点一下。模拟局点击段跳过、上报照旧。本 op 不写回执;不要经 MCP 直接调
    ——它不认画面,点了就按「节点推进」上报。

    :param long_press: 为真时在同一个点按住 0.5 秒。宿主在结算屏一次停留里连续委托
        满 ``SETTLE_STAY_LONG_PRESS`` 次以后传真,是短点击不响应时的兜底。
    """

    #: 结算屏一次停留里连续进入结算分支多少次以后改长按。计数住在宿主
    #: (``CwScreenBattleWait`` 的 ``SettlementState.settle_stay_rounds``),
    #: 常量留在本类:它描述的是这里的点击力学(实机对局实证:「继续挑战」
    #: 短点击不响应 → 停留到这个次数 → 长按建档区域中心推进)。
    SETTLE_STAY_LONG_PRESS: ClassVar[int] = 3

    def __init__(self, ctx: SrContext, long_press: bool = False):
        CwOperation.__init__(self, ctx, op_name='货币战争-结算确认')
        self._long_press = long_press

    def _report_node_advance(self) -> LogicOutcome | None:
        """settle_confirm 上报(状态容器获取参照宿主 gs 获取方式:session
        旁表;局外/session 缺 = 跳过上报 best-effort,返回 None 不炸
        主流程)。返回 LogicOutcome(``applied`` = 推进落账位;局终出口 =
        match_end 终结事实,声明 next_screen='';声明随 ``world_decl``,
        签名改形申报 = 动作后果声明化详设 world-decl.md §1 D1)。"""
        _match = getattr(self.ctx, 'cw_match', None)
        _session = getattr(_match, 'session', None) if _match is not None else None
        if _session is None:
            log.info('[cw-settle-confirm] 局外/session 缺 → 跳过推进上报'
                     '(best-effort)')
            return None
        from sr_od.application.currency_war.kernel.cw_game_state import (
            gs_of_ctx,
            report_node_advance,
        )
        return report_node_advance(gs_of_ctx(self.ctx, _session),
                                   trigger='settle_confirm')

    def _claim_encounter_reward(self) -> None:
        """遭遇奖励兑现回调(遭遇扩围批;best-effort:局外/session 缺跳过、
        异常不炸主流程——兑现是语义账面,不阻塞结算推进)。判据与单次
        消费语义 = ``cw_encounter_selection.claim_encounter_reward``。"""
        _match = getattr(self.ctx, 'cw_match', None)
        _session = getattr(_match, 'session', None) if _match is not None else None
        if _session is None:
            return
        try:
            from sr_od.application.currency_war.kernel.cw_encounter_selection import (
                claim_encounter_reward,
            )
            from sr_od.application.currency_war.kernel.cw_game_state import (
                gs_of_ctx,
            )
            _verdict = claim_encounter_reward(gs_of_ctx(self.ctx, _session))
            if _verdict == 'claimed':
                log.info('[cw-settle-confirm] 遭遇奖励已兑现'
                         '(单次消费:chosen 已清)')
            elif _verdict != 'not-encounter':
                log.info('[cw-settle-confirm] 兑现未触发(%s)', _verdict)
        except Exception as e:   # noqa: BLE001  兑现面不阻塞结算
            log.info('[cw-settle-confirm] 兑现回调异常(不阻塞): %s', e)

    @operation_node(name='结算确认', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """点一下「继续挑战」→ 兑现回调 → 推进上报 → 交回宿主(等待归宿主)。"""
        point = area_center(self.ctx, '按钮-继续挑战', '货币战争-结算')
        if point is None:
            # 画面由宿主认出了才委托,走到这里说明画面档缺这一块 = 档案损坏。
            raise AssertionError('画面档缺 area:货币战争-结算/按钮-继续挑战')
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.click(
                point, press_time=0.5 if self._long_press else 0)
            self.park_cursor(after_wait=0.1)
        # 遭遇奖励兑现(推进上报前调:语义顺序 = 先记账后推进;并防御
        # 下一备战帧观察早到覆写 node 镜像——report_node_advance 只
        # 推进 node_pos,镜像读值本身不随推进变。本局结算数据就绪性
        # 由宿主 battle_wait ②段保证:一次停留的第一次进入先读结算数据)。
        self._claim_encounter_reward()
        # 点击即上报(去证据门):重复上报被
        # kernel 观察态门挡(零推进),死点击重试链自愈。
        # 上报后一行声明喂入(动作后果声明化喂入契约 = design.md
        #契约 3;实机端口未装 = no-op,sim 装配后驱动后端
        # node_advance);round 结果 data 携带声明(journal 记账面)。
        outcome = self._report_node_advance()
        world_decl: WorldDecl | None = (
            outcome.world_decl if outcome is not None else None)
        cw_sim_ports.declare_world(world_decl)
        log.info('[cw-settle-confirm] 继续挑战点击已发(%s)→ settle_confirm '
                 '上报(advanced=%s)',
                 '长按' if self._long_press else '短点击',
                 outcome.applied if outcome is not None else False)
        return self.round_success('继续挑战点击已发,推进已上报', wait=0,
                                  data=world_decl)
