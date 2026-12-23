"""select-and-confirm overlay 通用收尾助手。事件节点交互结构 = 点选项选中 → 点确认推进;
确认点击带 mouse_move 防吞点击(bug#1:before_screenshot 移光标 → click 落空)+ 固定等待。
不做落地判定:机械完成即 round_retry,overlay 关没关由调用方下一轮重入的入口观察裁决
(入口词不在 = success 结束本次访问;仍在 = 重做确认,耗尽 node_max_retry_times FAIL)。
现役 emit_overlay_confirm 唯一消费方 = 未达上限;选项选中点击用 safe_click,确认统一走 emit_overlay_confirm。
"""
import time
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.sim.cw_sim_ports import (
    mechanical_io_allowed,
)
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


def register_confirm_arrival(session: 'StrategySession | None', op: str, item: str,
                             produced_by: str = 'overlay_confirm') -> None:
    """overlay 选卡确认的逻辑推进(两态制:推算值直接写 session 字段,策略器立即可读;实读帧照常覆盖)。
    ConfirmBox/ConfirmTome/ConfirmExpertCash 走 apply_confirm_effect(owned += item;现金为王 gold +4);
    ConfirmStrategy 本函数零写(投资策略事实由动作落地获得链写)。best-effort:session 缺失或异常不阻塞确认收尾。
    """
    if session is None or not item:
        return
    try:
        from sr_od.application.currency_war.kernel.cw_exec_state import (
            apply_confirm_effect,
        )
        if op in ('ConfirmBox', 'ConfirmTome', 'ConfirmExpertCash'):
            apply_confirm_effect(session, {'op': op, 'item': item},
                                 produced_by=produced_by)
            return
    except Exception as e:  # noqa: BLE001  观测面不阻塞确认
        log.info(f'[cw-overlay] 逻辑推进跳过: {e}')


def safe_click(op: SrOperation, point: Point, *, tag: str = 'cw-overlay') -> None:
    """防吞点击:click 前 ``mouse_move``(零移动),防 ``before_screenshot`` 移光标 → click 落空。

    给选项选中点击(卡身/候选/勾选)用。确认点击走 ``emit_overlay_confirm``(已含 mouse_move)。
    """
    log.info(f'[{tag}] safe_click {point}')
    if not mechanical_io_allowed():
        # sim:机械分支静默成功(状态副本变化由调用方紧随的上报承接)
        return
    op.ctx.controller.mouse_move(point)
    op.ctx.controller.click(point)


def emit_overlay_confirm(
    op: SrOperation, *, confirm_point: Point, entry_keyword: str, lcs_percent: float = 0.5,
    confirm_wait: float = 1.0, success_wait: float = 2.0, tag: str = 'cw-overlay',
    press_time: float = 0.1,
) -> OperationRoundResult:
    """点确认按钮(mouse_move 防吞点击)+ 固定等待,机械完成即无条件 round_retry,零验证——落地判定
    归下一轮重入的入口观察;始终不落地 = 每圈耗 1 次节点预算,耗尽 FAIL。press_time 默认 0.1
    (输入管线半死态短按下可能不被采样);entry_keyword 仅作日志与落地复查对照词;success_wait = 调用方落地复查 success 出口的等待值。
    """
    log.info(f'[{tag}] emit_confirm@{confirm_point} (entry_keyword={entry_keyword!r})')
    if mechanical_io_allowed():
        op.ctx.controller.mouse_move(confirm_point)
        op.ctx.controller.click(confirm_point, press_time=press_time)
    time.sleep(confirm_wait)
    # 机械部分完成即结束本次访问(观察驱动):下一轮重入由调用方节点顶部入口
    # 观察裁决出口(不在 = 已关 → success;在 = 重做确认,计节点预算)。
    _ = success_wait   # 保留签名兼容调用方出口等待取值;本函数零观察零判效
    return op.round_retry(wait=1)
