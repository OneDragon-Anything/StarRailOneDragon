"""动作 op 的回执收尾助手(回执契约 =
skills/sr-od-dev-currency-war/references/flow/action-op.md §3「回执契约」)。

每个执行型动作 op 走完「按坐标点击 → 机械执行 → 上报」以后调一次
:func:`note_receipt`,自己写恰一条回执。动作 op 之外写回执的只剩一类:守卫在
分派动作 op 之前把动作拦下的受阻行(备战执行器 ``prep_actions.py`` 的
``note_blocked``)。回执的行形状与唯一写点在
:func:`sr_od.application.currency_war.kernel.cw_game_state.note_action_receipt`;
本助手只做三件事——按动作 op 与参数对象取来源名、取不到对局状态就跳过、
把载荷构造和写入包进保护圈。
"""
from __future__ import annotations

from collections.abc import Callable

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_from_ctx,
    note_action_receipt,
)


def note_receipt(
    op: object,
    param: object,
    *,
    reason: str = '',
    detail: str = '',
    screen: str,
    extra: dict | None = None,
    extra_factory: Callable[[], dict | None] | None = None,
) -> None:
    """动作 op 的回执收尾:往对局状态的 receipts 域写恰一条回执。

    - ``op`` = 动作 op 实例:渠道来源名 ``actor`` 取它的类名,对局状态从它的
      ``ctx`` 取;
    - ``param`` = 动作参数对象:回执的 ``op`` 字段取它的类名(复盘渲染器按
      参数类名认领动作节);
    - ``reason`` 空 = 动作已发出;非空 = 受阻码(词表见 ``note_action_receipt``
      docstring);
    - ``detail`` = 机械执行摘要;``screen`` = 动作发出画面名;
    - ``extra`` = 执行面字段;载荷要现组装的动作(例:买牌的 ``serialize_action``)
      改传 ``extra_factory``,在保护圈内求值。

    保护圈盖两段,都不向上抛——动作已经执行完,簿记出问题不能让动作 op 报错,
    也不能让整条回执丢失:载荷构造抛异常 → 记告警、降级写最小回执(不带
    ``extra``);写入抛异常 → 只记日志。取不到对局状态(局外直调、测试桩)直接
    返回,不写。
    """
    gs = game_state_from_ctx(getattr(op, 'ctx', None))
    if gs is None:
        return
    actor = type(op).__name__
    payload = extra
    try:
        if extra_factory is not None:
            payload = extra_factory()
    except Exception as e:  # noqa: BLE001  载荷构造失败不毒化已执行完的动作
        log.warning('[cw][receipt] 回执载荷构造失败,降级写最小回执(%s): %s',
                    actor, e)
        payload = None
    try:
        note_action_receipt(gs, op=type(param).__name__, reason=reason,
                            detail=detail, screen=screen, actor=actor,
                            extra=payload)
    except Exception as e:  # noqa: BLE001  回执失败不阻塞动作链
        log.warning('[cw][receipt] 动作回执写入失败(不阻塞): %s', e)
