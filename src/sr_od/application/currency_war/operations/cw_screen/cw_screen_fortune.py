# live-verified(局32 P2r2 卡死 30min 后建;交互已实测确认:点卡下半部
# y≈480 选中,确认 (1491,600) 消费成功——同策划事件坐标族)。

"""货币战争 命运卜者「强化效果三选一」overlay 处理 op(r115)。

事件族:策划系 overlay(标题=事件名+「请选择N个强化效果」+N 卡+Q 详情+确认)。
银狼策划(r103)同族;命运卜者强化在 P2 出现(黑天鹅/奥迹系强化)。
布局(局32 实拍):标题 y~58-94 / 指令 y~122 / 卡文字 y~296-405 / 三卡
x≈510/900/1290 / 确认 (1441-1543,584-615)。

识别:「请选择」+「强化效果」关键词(id_mark 由 screen_info 承担)。
策略:OCR 三卡文字 → 判据单一源 = kernel ``cw_events.decide_fortune``
(战力关键词权重 argmax,无匹配缺省卡 1;本文件零内联打分,判据本体
单一源),消费唯一入口 = 策略器零参 ``decide_fortune()``,
写槽 → 零参决策,handler 零打分实现。

形态(迭代-screen-op-flat-report):观察 node + 决策动作 node 两
段直继承 SrOperation。本屏无 op 内入口门(入口判定归主循环阶段一身份分发,
分发即门)→ 观察 node = 调底层函数 ``observe_fortune_screen`` 一次
(``analyze_screen`` 在命运卜者强化画面上写状态的入口调的也是它,识别单一源;
读法住 ``obs/cw_fortune_obs``:三卡位文字 + 三卡点击坐标,入口帧一次读)——它经
``report_screen_fortune_obs`` 双写状态容器 ``fortune_opts``/``fortune_opts_xy``
(无空门,空表照写;有对局上下文就写)→ obs 挂实例属性进决策 node。决策动作 node = 落地复查
顶部(入口词「命运卜者」不在 = overlay 已关 → success 结束本次访问)→ 决策从状态容器
零参读;无 match 局外不设早退支(用户裁决 全族删门)→ 两守卫
(返回词表外/None = 具名 round_fail 零盲发;idx 越界 = 守卫断言
AssertionError;策略异常自然传播)→ 选卡+确认链经
``CwActionPickFortuneOp`` 派发(pick-op-unify 批机械链迁入动作 op)→
round_wait 循环(不烧节点重试预算,无防御上限;确认未落地轮重走)。
本屏无 chosen_* 写端(写端未接通调用 = 先补档,已登记;
选择后果走下一帧观察覆盖);本屏 sim 分支
= 不适用(sim 无对应画面段,事件浮层族即时落定),等价判据主要支撑 = 实机
已登记行为测试。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.fortune import (
    CwScreenFortuneObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickFortuneParam,
)
from sr_od.application.currency_war.obs.cw_fortune_obs import (
    CARD_XS,
    FORTUNE_SCREEN,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_fortune_observer import (
    observe_fortune_screen,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenFortune(CwOperation):
    """命运卜者强化三选一:OCR 卡文字 → 文本策略选卡 → 确认。
    起点:货币战争-命运卜者三选一画面;终点:选卡并确认完成,画面离开(返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = FORTUNE_SCREEN   # screen_info 画面(cw_fortune_picker.yml)
    # 卡位 / 文字带 / 点击点回落的常量住 obs/cw_fortune_obs(识别单一源);守卫②的槽数从那里取 CARD_XS。

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-命运卜者强化')
        # 确认已发待落地复查标志(零验证形态(用户裁定:动作层不做效果验证,判效归下一帧观察)):本屏分发即门(无 op 内入口
        # 守卫),重入出口裁决区分「首发 miss」与「重入 miss(= overlay 已关
        # → success 结束本次访问)」,见决策动作 node 顶部。
        self._confirm_pending: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费;options = 入口帧一次读)。
        self._obs: CwScreenFortuneObs | None = None

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """调底层函数一次 → 决策动作。

        调 ``observe_fortune_screen``:三卡位文字 + 三卡点击坐标一次读——它经
        ``report_screen_fortune_obs`` 双写状态容器 ``fortune_opts``/``fortune_opts_xy``
        (无空门,空表照写;有对局上下文就写,局外不写)。"""
        result = observe_fortune_screen(
            self.ctx, self.last_screenshot, session=self._session())
        self._obs = result.fortune
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=5)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 零参决策 → 选卡+确认步机械完成即结束本次访问 → round_wait。

        落地复查(观察驱动;形态权威版本 = screens/op-layer.md §1.1「落地复查
        留在决策动作 node 顶部」):本屏分发即门(无 op 内入口守卫),
        round_wait 重入不经外循环分发 → 顶部出口门补位:入口词不在 =
        overlay 已关(上轮确认已落地)→ success 返回主循环;在 = 重走
        选卡+确认。

        决策出口守卫:无 match 局外不设早退支(用户裁决 全族
        删门);决策返回词表外/None = 具名 round_fail 零盲发;idx 越界 =
        守卫断言 AssertionError;策略
        异常自然传播(离屏失约 ValueError 不再被吞)——守卫均在派发前、
        零点击;派发 env 仅携 op,点击坐标 = 动作 op 自状态容器读(坐标随报
        条款)。"""
        if self._confirm_pending:
            self._confirm_pending = False
            # 命运卜者 4 字词 lcs 0.8 全等语义:收紧使失败形态从「误留访
            # (假阳 hit 烧轮)」移向「早退交回重判」,两态均有界,后者更贴
            # 「确认已落地」真实语义;标题大字清晰,1 字误读率低。
            if not self.round_by_ocr(self.last_screenshot, '命运卜者',
                                     lcs_percent=0.8).is_success:
                return self.round_success('命运卜者强化已确认(重入观察裁决)',
                                          wait=2.0)
        texts = self._obs.options if self._obs is not None else []
        _match = getattr(self.ctx, 'cw_match', None)
        # 无 match 局外不设早退支(画面 op 不支持局外单独调用,op-layer.md
        #;用户裁决 全族删门):单跑缺上下文沿正常链路
        # 在此失败即预期,禁回填此类单跑防御分支。
        pick = _match.strategy.decide_fortune()
        # 守卫①(返回契约):词表外/None = 决策无有效输出,具名 fail 零盲发
        # (op-layer.md §1.1 出口③);消息含原值 repr = 留存证据。
        if not isinstance(pick, CwActionPickFortuneParam):
            return self.round_fail(
                f'[cw][fortune] decide_fortune 决策无有效输出(词表外/None): {pick!r}')
        # 守卫②(值域):idx 越界 = 策略器 bug,守卫断言响亮暴露,禁钳位
        # (op-layer.md §1.3);界 = CARD_XS 槽数(与候选槽 fortune_opts 恒 3 同长)。
        if not (0 <= pick.idx < len(CARD_XS)):
            raise AssertionError(
                f'[cw][fortune] pick idx 越界(策略器 bug,禁钳位): '
                f'idx={pick.idx} 槽数={len(CARD_XS)} pick={pick!r}')
        _card_text = texts[pick.idx] if 0 <= pick.idx < len(texts) else ''
        log.info('[cw][fortune] 命运卜者强化:卡=%s → 选卡%d(%s)',
                 [t[:12] for t in texts], pick.idx + 1, _card_text[:20] or 'OCR空')
        # 选卡+确认链经工厂直发(派发实例 = 策略产 CwActionPickFortuneParam,
        # 守卫后直发;上报 param 即真实选择)。env 仅携 op——点击坐标 =
        # 动作 op 按下标自状态容器 fortune_opts_xy 读(坐标随报条款),env.idx/
        # target 停喂。round_wait 推进循环(不烧节点重试预算;确认未落地轮
        # 重走,无防御上限)。
        self._confirm_pending = True
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        _env = OverlayPickExecEnv(op=self)
        action_op_for(pick, self.ctx, _env).execute()
        return self.round_wait(wait=2.0)
