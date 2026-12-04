
"""货币战争 遭遇节点二选一处理 op:检测「遭遇其一」+「选择」→ decide_encounter 选卡 → 点卡身选中 + 点选择确认。
中间不要插空白点击(会取消选中 → 死循环)。分支刷新:decide_encounter 建议刷新 ∧ 剩余次数闸放行
→ 点刷新圆钮一次 + 2s 固定等待 → 结束本次访问;闸读源 = 状态容器 encounter_refresh_left。
pick.slot 选卡〔1 基〕,非默认选左。read_encounter_options 的 affixes 恒空(选项卡面不显词缀,读数通道未接通)。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.encounter import (
    CwScreenEncounterObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickEncounterParam,
    CwActionRefreshNodeOptionsParam,
)
from sr_od.application.currency_war.obs.cw_node_obs import (
    ENCOUNTER_REFRESH_BTN_DX,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_encounter_observer import (
    ENCOUNTER_SCREEN,
    observe_encounter_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenEncounter(CwOperation):
    """遭遇节点二选一:decide_encounter 选卡(必要时先分支刷新)→ 点卡选中 + 选择确认。
    起点:货币战争-遭遇节点二选一画面;终点:选卡并确认完成,画面离开(返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = ENCOUNTER_SCREEN   # screen_info 画面(currency_war_encounter.yml)

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-遭遇节点')
        # 观察结果(观察 node 产物,决策动作 node 消费;options 空 = 读缺)。
        self._obs: CwScreenEncounterObs | None = None
        # 刷新圆钮锚点:「剩余次数:N」文本中心 (x,y);None = 读缺,刷新会被对照闸拒绝。
        self._refresh_point: tuple[int, int] | None = None

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """画面身份门 + 调底层函数 observe_encounter_screen 一次:候选 + 剩余次数同帧同源,
        经 report_screen_encounter_obs 落状态容器 encounter + encounter_refresh_left(空候选不写)。
        门 miss = round_fail 返回主循环重新判定;候选读缺由 act 空候选零点击终结兜底。"""
        screen = self.last_screenshot
        # 识别用 area 模板不用 OCR「遭遇其一」:截断帧会读成「遭遇其」而 miss。
        if not self.round_by_find_area(screen, CwScreenEncounter.SCREEN_NAME,
                                       '标识-遭遇节点', crop_first=False).is_success:
            return self.round_fail('非遭遇节点屏')
        # 装了 sim 后端 → 用生成器产物(同样经 report 落状态容器);否则走 live 读链。
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenEncounter.SCREEN_NAME, self._observe_live)
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenEncounterObs:
        """live 观察读链:调底层函数 ``observe_encounter_screen`` 一次(认一遍 + 上报),
        记下刷新文本识别标志供刷新分支用。sim 生成器产物不走本链。"""
        result = observe_encounter_screen(
            self.ctx, self.last_screenshot, session=self._session())
        self._refresh_point = result.reading.refresh_point
        return result.encounter

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=10)
    def act(self) -> OperationRoundResult:
        """零参决策,出口点击发出后即结束本次访问:①刷新 = 点钮一次 + 2s → success;
        ②选卡 = 派发确认链 → success;③空候选 = 零点击 success(禁盲选——选卡确认不可逆消耗本节点)。
        建议刷 ∧ 刷新锚读缺重调仍建议刷 → round_fail(计入外循环重派上限);词表外/None = 具名 fail,slot 越界 = AssertionError,均在派发前零点击。"""
        obs = self._obs
        options = obs.options if obs is not None else []
        match = self.ctx.cw_match
        if not options:
            # 空候选 = 零点击结束本次访问,重读交外循环重进;禁盲选——选卡确认不可逆消耗本节点。
            log.info('[cw-encounter] 候选读缺(options=%d)'
                     ' → 零点击终结交回重读', len(options))
            return self.round_success('候选读缺,零点击终结交回重读',
                                      wait=1.5)
        # 不给局外缺 match 上下文设早退支:画面 op 不支持局外单独调用,缺上下文在此失败即预期,禁回填单跑防御分支。
        gs = match.gs
        # 刷新剩余次数闸读源 = 状态容器 encounter_refresh_left(观察轮同帧读数):None = 读缺,≤0 = 已刷尽。
        _left = gs.encounter_refresh_left.value
        act = match.strategy.decide_encounter()
        if isinstance(act, CwActionRefreshNodeOptionsParam) \
                and not (_left is not None and int(_left) > 0
                         and self._refresh_point is not None):
            # 判据侧次数闸已内嵌 decide,剩余读缺帧不会进本分支;活面 = 刷新圆钮读缺
            # ——重调一次决策(纯函数同输入同输出)。
            log.info('[cw-encounter] 建议刷新但对照闸拒绝(left=%r)'
                     ' → 重调一次决策', _left)
            act = match.strategy.decide_encounter()
            if isinstance(act, CwActionRefreshNodeOptionsParam):
                # 重调仍建议刷新 ∧ 刷新锚读缺会无限重进,必须 round_fail 让失败计入
                # 外循环 OP_FAIL_REDISPATCH_LIMIT(零点击 success 不计数)才有界收敛。
                log.warning('[cw-encounter] 重调仍建议刷新(刷新锚读缺,'
                            'left=%r) → round_fail 交回(计入重派上限)',
                            _left)
                return self.round_fail('刷新锚点读缺,交回重读')
        if isinstance(act, CwActionRefreshNodeOptionsParam):
            if not cw_sim_ports.mechanical_io_allowed():
                # sim 无刷新圆钮识别面 → 零点击结束;重进后按同选项重判(剩余闸 sim 未建模,刷新建议会被闸拒)。
                return self.round_success(
                    '遭遇刷新(sim 无机械识别标志)零点击终结交回', wait=1.5)
            # 刷新 = 点钮一次 + 2s 固定等待后结束本次访问;零重读零重决策,新选项由外循环
            # 重进后的入口观察现读。点偏也失败安全——结束后重进重读。
            target = Point(
                self._refresh_point[0] + ENCOUNTER_REFRESH_BTN_DX,
                self._refresh_point[1])
            log.info('[cw-encounter] 建议刷新 → 圆钮@(%d,%d)(文本锚定)'
                     ' 点钮一次后终结交回', target.x, target.y)
            self.ctx.controller.mouse_move(target)   # 防吞点击(截图前移光标)
            self.ctx.controller.click(target)
            # 刷新后画面需 2s 才稳定,等满再结束(固定等待归产生动画的操作,非判效轮询)。
            time.sleep(2.0)
            return self.round_success(
                '分支刷新已点,本访问终结交回(外循环重进重建入口)',
                wait=1.5)
        if not isinstance(act, CwActionPickEncounterParam):
            return self.round_fail(
                f'decide_encounter 决策无有效输出(词表外/None): {act!r}')
        # slot 越界 = 策略器 bug,断言响亮暴露,禁钳位——放行会确认错卡(不可逆),必须拦在派发前。
        if not (1 <= act.slot <= len(options)):
            raise AssertionError(
                f'[cw-encounter] pick slot 越界(策略器 bug,禁钳位): '
                f'slot={act.slot} len(options)={len(options)} act={act!r}')
        log.info(f'[cw-encounter] options={[(o.difficulty, o.rewards) for o in options]} '
                 f'pick=slot{act.slot} {act.reason}')
        # 选卡 = 派发后即结束本次访问:确认链与 chosen_encounter 即时上报都在动作 op 内,落地判定归观察侧。
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        res = action_op_for(act, self.ctx).execute()
        fail = self.round_fail_if_action_op_failed(res, 'pick_encounter')
        if fail is not None:
            return fail
        return self.round_success('遭遇选卡确认链已派发,本访问终结交回',
                                  wait=2.0)
