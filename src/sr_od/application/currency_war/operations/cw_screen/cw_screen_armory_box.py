"""货币战争 道具获得弹窗 op(武装箱族说明弹窗):叠在 3 选 1 屏(投资策略/环境)或备战上的获得道具说明浮层;特权武装箱等异品名弹窗同布局,画面身份由标题承担。
弹窗顶部箱图标是展示图不可点;唯一动作 = 点 × 关闭,道具进背包。不关会挡死底层屏。
开箱走备战箱槽 prep_actions 的 CwActionOpenBoxParam;四选一选卡在 ``cw_screen_box_pick.py::CwScreenBoxPick``,本 op 只关弹窗。
观察 node = 标识门(「标识-武装箱」,单档覆盖简易/特权弹窗族;miss = round_fail 交编排壳按步分流)+ 装载 obs → report_screen_armory_box_obs(占位,match/gs 缺席跳过)。
决策动作 node = 落地复查(点 × 已发后识别标志不在 = 弹窗已关 → success)→ 点 × → round_wait 循环。
"""
import time
from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_screen_report.armory_box import (
    CwScreenArmoryBoxObs,
    report_screen_armory_box_obs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext


class CwScreenArmoryBox(CwOperation):
    """道具获得说明弹窗:点 × 关闭 + 落地复查后结束本次访问(零验证)。
    起点:货币战争-道具获得说明弹窗出现;终点:弹窗已关闭(返回主循环)。"""

    DIALOG_SCREEN: ClassVar[str] = '货币战争-武装箱弹窗'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-武装箱弹窗')
        # 点 × 已发待复查标志:重入时识别标志不在 = 弹窗已关(道具进背包)→ success 结束本次访问;识别标志还在 = 点击未落地 → 重点。
        self._click_pending: bool = False
        # 观察结果(观察 node 产物,决策动作 node 消费)。
        self._obs: CwScreenArmoryBoxObs | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """标识门 + 装载 obs → report_screen_armory_box_obs(本屏零状态容器写点,占位接口;match/gs 缺席跳过)。
        门 miss = round_fail 交编排壳按步分流。"""
        screen = self.last_screenshot
        _hit = self.round_by_find_area(
            screen, CwScreenArmoryBox.DIALOG_SCREEN, '标识-武装箱', crop_first=False).is_success
        if not _hit:
            return self.round_fail('非武装箱弹窗')
        obs = CwScreenArmoryBoxObs(on_screen=True, screen=screen)
        _match = getattr(self.ctx, 'cw_match', None)
        _gs = getattr(_match, 'gs', None) if _match is not None else None
        if _gs is not None:
            report_screen_armory_box_obs(_gs, obs)
        self._obs = obs
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=8)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 点 × 关闭 → round_wait。
        复查:上轮点 × 已发且识别标志不在 = 弹窗已关 → success;识别标志还在 = 点击未落地,清标志重点。循环推进不烧节点重试预算,不收敛 = 动作 bug 直接暴露。"""
        if self._click_pending:
            self._click_pending = False
            if not self.round_by_find_area(
                    self.last_screenshot, CwScreenArmoryBox.DIALOG_SCREEN,
                    '标识-武装箱', crop_first=False).is_success:
                log.info('[cw-armbox] 弹窗已关(重入观察裁决,底层屏交还 loop)')
                return self.round_success(wait=1.0)
        return self._close_dialog()

    def _close_dialog(self) -> OperationRoundResult:
        """点 × 关闭体:读「按钮-关闭」center(缺失 = fail)→ mouse_move + click + 1s → 置 _click_pending;弹窗是否已关归下一轮落地复查判定。"""
        _pt = area_center(self.ctx, '按钮-关闭', CwScreenArmoryBox.DIALOG_SCREEN)
        if _pt is None:
            return self.round_fail('武装箱弹窗缺「按钮-关闭」坐标')
        log.info(f'[cw-armbox] 关闭说明弹窗({_pt.x},{_pt.y})(道具入背包;开箱走备战箱槽)')
        self.ctx.controller.mouse_move(_pt)   # 防吞点击(截图前移光标)
        self.ctx.controller.click(_pt)
        time.sleep(1.0)
        # 机械动作完成即返回 round_wait:弹窗是否已关由下一轮落地复查(act 顶部)判定。
        self._click_pending = True
        return self.round_wait('点 × 已发,重入观察裁决', wait=1)
