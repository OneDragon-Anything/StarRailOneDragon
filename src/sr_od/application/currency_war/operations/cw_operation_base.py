"""货币战争操作基类 CwOperation(sim 接缝覆写面;驱动反转迭代)。

CW operations 树全部操作类的唯一父类(实机路径行为零变化):继承框架
``SrOperation``,仅在 sim 后端装配(``sim/cw_sim_ports.install_sim_backend``)
时改写三条分支——观察/点击/按键停触真实 IO,改由后端应答:

- ``screenshot()`` —— sim 返回哨兵帧(空白 1080p 帧,模块级缓存),不触
  controller;框架每轮自动截图(``Operation._execute_one_round`` →
  ``self.screenshot()`` → ``last_screenshot``)无感运转。与 controller 桩
  构成双保险:漏改的帧消费者在哨兵帧上真识别 → 恒未找到 → retry 耗尽
  fail(帧取全屏空白形状,area 裁剪不崩、识别恒空,失败形态干净可归因)。
- ``round_by_find_and_click_area()`` —— sim 委托端口 ``click_answer``
  (后端按点击处理画面状态机转移,机械镜 = 档案点位直成功 + until =
  ``visible`` 问询,见 ``cw_sim_ports.mirror_click_answer``);until 轮询分支
  (点击已发出再问转移证据)在本层直接以 ``visible`` 问询收尾,不重进后端
  (重复进 = 重复触发转移);实机 → ``super()`` 原样。
- ``round_by_find_area()`` —— sim 以端口 ``visible`` 应答;实机 →
  ``super()``。
- ``park_cursor()`` —— sim 零光标可停,静默跳过;实机 → ``super()``。
- ``current_prep_screen()`` —— 「这帧是不是备战家族画面」的统一答口:实机走
  框架画面判定(限定画面清单,调用方可追加画面),sim 走后端画面身份。
- ``at_screen()`` —— 「这帧是不是某个指定画面」的统一答口(子态判定用):实机走
  框架画面判定(该画面档识别标志全中),sim 走后端画面身份。
- ``prep_claim_extra_screens()`` / ``round_fail_if_action_op_failed()`` /
  ``round_fail_back_layout_unready()`` —— 跨 op 共用的三个助手(主循环当备战
  认领的附加画面清单 / 读动作 op 交回的结果 / 后排格数没有观察值时的失败出口),
  实机与 sim 同一条路径。

其余 round_by_* / screen_utils 助手一律 ``super()`` 透传(全量清点表 =
sim/sim-design.md 端口语义口节);直连 controller 旁路不在本类覆写(逐点 port 检查
归各旁路文件,运行器 controller 桩兜底触碰即炸)。

sim 分支的等待语义:等待参数透传丢弃(sim 状态副本瞬时呈现,测试侧
``fast_sleep`` 旁路真实等待;sim 运行不该睡实机时长的等待)。
"""
from __future__ import annotations

import time
from collections.abc import Callable

import numpy as np
from cv2.typing import MatLike

from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import is_target_screen
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel import cw_obs_core
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

#: 哨兵帧缓存(sim 模式全程共用同一空白帧;纯零内容,消费者只读)。
_SENTINEL_FRAME: np.ndarray | None = None

#: 动作 op 没传后排格数、对局状态里也没有它的观察值时的失败文案(对局状态
#: 没就绪的一类;四个用到后排格数的动作 op 共用)。
BACK_LAYOUT_UNREADY_FAIL: str = (
    '没传后排格数,状态容器里还没有有效的观察值;先调一次 analyze_screen 再动作')


def _sentinel_frame() -> np.ndarray:
    """哨兵帧(1080p 空白;惰性构建一次)。"""
    global _SENTINEL_FRAME
    if _SENTINEL_FRAME is None:
        _SENTINEL_FRAME = np.zeros((1080, 1920, 3), dtype=np.uint8)
    return _SENTINEL_FRAME


class CwOperation(SrOperation):
    """CW 全域 op 的公共基类(operations 树唯一父类;sim 覆写面见模块 docstring)。
    中间基类,非独立运行单元——由各画面 op / 动作 op 继承使用,不直接运行。"""

    def __init__(self, ctx: SrContext,
                 node_max_retry_times: int = 3,
                 op_name: str = '',
                 timeout_seconds: float = -1,
                 op_callback: Callable[[OperationResult], None] | None = None,
                 need_check_game_win: bool = True
                 ):
        SrOperation.__init__(self, ctx,
                             node_max_retry_times=node_max_retry_times,
                             op_name=op_name,
                             timeout_seconds=timeout_seconds,
                             op_callback=op_callback,
                             need_check_game_win=need_check_game_win)

    def screenshot(self) -> MatLike:
        """sim → 哨兵帧不触 controller;实机 → super() 原样。"""
        if cw_sim_ports.sim_backend_installed():
            frame = _sentinel_frame()
            self.last_screenshot_time = time.time()
            self.last_screenshot = frame
            return frame
        return super().screenshot()

    def park_cursor(self, before_wait: float = 0.1,
                    after_wait: float = 0.2) -> None:
        """sim → 无光标可停,静默跳过;实机 → super() 原样。"""
        if cw_sim_ports.sim_backend_installed():
            return
        super().park_cursor(before_wait=before_wait, after_wait=after_wait)

    def round_by_find_and_click_area(
        self,
        screen: MatLike | None = None,
        screen_name: str | None = None,
        area_name: str | None = None,
        pre_delay: float = 0.3,
        success_wait: float | None = None,
        success_wait_round: float | None = None,
        retry_wait: float | None = None,
        retry_wait_round: float | None = None,
        until_find_all: list[tuple[str, str]] = None,
        until_not_find_all: list[tuple[str, str]] = None,
        crop_first: bool = False,
        center_x: bool = False,
    ) -> OperationRoundResult:
        """sim → 端口 click_answer(状态机转移 + 机械镜应答);实机 → super()。

        until 轮询分支在本层收尾:点击已发出(``node_clicked``)且带 until 时,
        直接以端口 ``visible`` 问询出结果,**不再进后端 click_answer**——
        后端按点击处理状态机转移,轮询重入会重复触发转移(「sim 点击分支
        已成功不重发」,正本 = sim/sim-design.md §6)。
        """
        if cw_sim_ports.sim_backend_installed():
            if self.node_clicked and (until_find_all is not None
                                      or until_not_find_all is not None):
                if until_find_all is not None and all(
                        cw_sim_ports.visible(_s, _a)
                        for _s, _a in until_find_all):
                    return self.round_success(status=area_name)
                if until_not_find_all is not None and not any(
                        cw_sim_ports.visible(_s, _a)
                        for _s, _a in until_not_find_all):
                    return self.round_success(status=area_name)
                return self.round_wait(status=area_name)
            return cw_sim_ports.click_answer(
                self, screen_name, area_name,
                until_find_all, until_not_find_all)
        return super().round_by_find_and_click_area(
            screen=screen,
            screen_name=screen_name,
            area_name=area_name,
            pre_delay=pre_delay,
            success_wait=success_wait,
            success_wait_round=success_wait_round,
            retry_wait=retry_wait,
            retry_wait_round=retry_wait_round,
            until_find_all=until_find_all,
            until_not_find_all=until_not_find_all,
            crop_first=crop_first,
            center_x=center_x,
        )

    def round_by_find_area(
        self,
        screen: MatLike,
        screen_name: str,
        area_name: str,
        success_wait: float | None = None,
        success_wait_round: float | None = None,
        retry_wait: float | None = None,
        retry_wait_round: float | None = None,
        crop_first: bool = False,
    ) -> OperationRoundResult:
        """sim → 端口 visible 应答(可见 = success,不可见 = retry);
        实机 → super() 原样。等待参数 sim 侧丢弃。"""
        if cw_sim_ports.sim_backend_installed():
            if cw_sim_ports.visible(screen_name, area_name):
                return self.round_success(status=area_name)
            return self.round_retry(status=f'未找到 {area_name}')
        return super().round_by_find_area(
            screen,
            screen_name,
            area_name,
            success_wait=success_wait,
            success_wait_round=success_wait_round,
            retry_wait=retry_wait,
            retry_wait_round=retry_wait_round,
            crop_first=crop_first,
        )

    def current_prep_screen(self, screen: MatLike,
                            extra_screens: tuple[str, ...] = ()) -> str | None:
        """当前帧是不是备战家族画面:是 → 画面名,不是 → None。

        画面清单 = ``cw_obs_core.PREP_FAMILY_SCREENS`` 加 ``extra_screens``
        (调用方按自己的语义额外算作备战的画面,例如压在备战上的浮层)。
        实机走框架画面判定 ``check_and_update_current_screen`` 限定清单(各画面档的
        识别标志全中才算);sim 走后端画面身份(``cw_sim_ports.sim_or_live_identity``,
        清单过滤)。
        """
        names = [*cw_obs_core.PREP_FAMILY_SCREENS, *extra_screens]
        return cw_sim_ports.sim_or_live_identity(
            names,
            lambda: self.check_and_update_current_screen(
                screen, screen_name_list=names))

    def at_screen(self, screen: MatLike, screen_name: str) -> bool:
        """当前帧是不是指定画面:实机走框架画面判定(该画面档的全部识别标志命中才算);
        sim 走后端画面身份。「这是不是某个画面」的子态判定统一走这里,不挑区域认字。"""
        return cw_sim_ports.sim_or_live_identity(
            (screen_name,),
            lambda: screen_name if is_target_screen(
                self.ctx, screen, screen_name=screen_name) else None) is not None

    def prep_claim_extra_screens(self, screen: MatLike) -> tuple[str, ...]:
        """主循环把当前帧当备战认领时,备战家族四画面之外额外算作备战的画面清单。

        恒含压在备战上的奇遇介绍浮层(浮层出现 = 备战界面已经在底下);当前帧是
        「货币战争-备战-补给锁定」且不用回补给画面(判据 = supply_divert_needed)
        时再加它——补给选过以后,带「返回补给阶段」钮的备战帧就是补给节点的常规
        备战形态,买经验、拖角色、出战都在它上面发。

        主循环阶段二认领备战与备战执行器分派出战前认画面形态
        (prep_actions.PrepActionExecutor._dispatch_action)调同一个方法:主循环当
        备战认领的帧,备战 op 才会在上面走到出战分派,两处的清单必须同源。
        「是不是补给锁定画面」走 self.at_screen——模拟局由后端画面身份回答,
        不跑真识别。
        """
        extra = cw_obs_core.PREP_INTRO_OVERLAY_SCREENS
        if self.at_screen(screen, cw_obs_core.SUPPLY_LOCK_SCREEN_NAME):
            from sr_od.application.currency_war.obs.cw_observation import (
                supply_divert_needed,
            )
            if not supply_divert_needed(self.ctx, screen):
                extra = (*extra, cw_obs_core.SUPPLY_LOCK_SCREEN_NAME)
        return extra

    def round_fail_if_action_op_failed(
            self,
            result: OperationRoundResult | OperationResult | None,
            action_key: str,
    ) -> OperationRoundResult | None:
        """画面 op 派发动作 op 以后读它交回的结果:不成功就出 round_fail 结束本次访问。

        入参两种结果都收——动作 op ``run()`` 的 round 结果,或子 op ``execute()`` 的
        运行结果;成功或 None(调用点拿不到动作 op 的结果)返回 None,调用点照常往下走。
        不读结果的话,动作 op 里「对局状态没就绪」的 round_fail 在 bot 路径上没人
        接:画面 op 原地重新决策、不停机。状态文案带动作 op 的 status,进主循环的
        连败治理;等待时长与「交回外循环重观察」的出口同值。

        :param result: 动作 op 交回的结果。
        :param action_key: 动作标识(进状态文案,调用方与日志用同一个)。
        """
        if result is None:
            return None
        if isinstance(result, OperationRoundResult):
            ok = result.is_success
        else:
            ok = bool(getattr(result, 'success', False))
        if ok:
            return None
        status = str(getattr(result, 'status', '') or '')
        return self.round_fail(f'{action_key} 未成功:{status}', wait=1.0)

    def round_fail_back_layout_unready(self, action_name: str) -> OperationRoundResult:
        """动作 op 没传后排格数、对局状态里也没有它的观察值时的失败出口。

        对局状态没就绪的一类:先读屏是调用方下一步做得到的事,所以带原因回给
        调用方、首轮即返回不重试。bot 路径都显式传格数,命中 = 流程 bug,记错误
        日志。
        """
        log.error('[cw][%s] 没传后排格数,对局状态里也没有后排格数的观察值',
                  action_name)
        return self.round_fail(BACK_LAYOUT_UNREADY_FAIL, wait=0)
