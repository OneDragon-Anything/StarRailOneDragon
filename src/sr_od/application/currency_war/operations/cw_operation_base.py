"""货币战争操作基类 CwOperation:CW operations 树全部操作类的唯一父类,继承 SrOperation,
仅在 sim 后端装配(sim/cw_sim_ports.install_sim_backend)时改写分支——观察/点击停触真实 IO,
改由后端应答(screenshot 返回空白哨兵帧;click/visible/park_cursor 走端口);实机一律 super() 原样。
其余 round_by_* / screen_utils 助手一律 super() 透传;直连 controller 旁路不在本类覆写。
sim 分支的等待参数透传丢弃:sim 状态副本瞬时呈现,不该睡实机时长的等待。
"""
from __future__ import annotations

import numbers
import time
from collections.abc import Callable

import numpy as np
from cv2.typing import MatLike

from one_dragon.base.operation.operation_base import OperationResult
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import is_target_screen
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel import cw_obs_core
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_slot_is_unknown,
    candidate_default_reject_on,
    candidate_unknown_slots,
    equip_cell_is_unknown,
    owned_equip_cell_at,
    unit_is_unknown,
)
from sr_od.application.currency_war.kernel.cw_vocab import Action
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

#: 哨兵帧缓存(sim 模式全程共用同一空白帧;纯零内容,消费者只读)。
_SENTINEL_FRAME: np.ndarray | None = None

#: 动作 op 没传后排格数、对局状态里也没有它的观察值时的失败文案(对局状态
#: 没就绪的一类;四个用到后排格数的动作 op 共用)。
BACK_LAYOUT_UNREADY_FAIL: str = (
    '没传后排格数,状态容器里还没有有效的观察值;先调一次 analyze_screen 再动作')

#: 动作 op 要用装备栏格子、对局状态里还没有装备栏逐格读数时的失败文案(对局状态
#: 没就绪的一类;用工具动作 op 的源/装备目标格子解析用)。
EQUIP_READING_UNREADY_FAIL: str = (
    '对局状态里没有装备栏读数;先调一次 analyze_screen 再动作')


def _sentinel_frame() -> np.ndarray:
    """哨兵帧(1080p 空白;惰性构建一次)。"""
    global _SENTINEL_FRAME
    if _SENTINEL_FRAME is None:
        _SENTINEL_FRAME = np.zeros((1080, 1920, 3), dtype=np.uint8)
    return _SENTINEL_FRAME


def slot_int(value: object, name: str) -> int:
    """槽位号类的参数值转成整数:不是整数(JSON 的 2.0、字符串、布尔)就抛 ValueError 带原因。"""
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise ValueError(f'槽位号必须是整数:{name}={value!r}')
    return int(value)


def reject_unknown_slot(gs: GameState | None, domain: str, slot: int,
                        force: bool = False) -> None:
    """动作的目标格子是未知格(有东西但认不出)时抛 ValueError;对局状态没就绪时不报,留给 run。
    force(= 强制执行参数 force_unknown)为真时不报:调用方自己看过画面、确认过这一格是什么。
    域的名字、槽位号是整数、槽位在范围内,由调用方自己的构造期检查先查,这里不重复查。
    [索引定义] domain ∈ bench / front / back / equip;slot = 该域 1 基物理槽号(equip = 装备栏
    1..15),取值时机 = 构造 op 那一刻现读对局状态;equip 域的读数没读到时那一格取不到元素,自然不报。
    规则出处 flow/action-op.md「带强制参数的拒绝」。"""
    if gs is None or force:
        return
    name = {'bench': '备战席', 'front': '前排', 'back': '后排',
            'equip': '装备栏'}[domain]
    if domain == 'bench':
        slots = gs.bench.value.slots if gs.bench.value is not None else []
        is_unknown = 1 <= slot <= len(slots) and bench_slot_is_unknown(slots[slot - 1])
    elif domain == 'equip':
        is_unknown = equip_cell_is_unknown(owned_equip_cell_at(gs, slot))
    else:
        row = (gs.deployed.value.front_slots if domain == 'front'
               else gs.deployed.value.back_slots) if gs.deployed.value is not None else []
        is_unknown = 1 <= slot <= len(row) and unit_is_unknown(row[slot - 1])
    if is_unknown:
        raise ValueError(f'{name}第 {slot} 格是未知格(有东西但认不出),'
                         f'不能对它做动作;换一个格子,或等下一帧认出来再试;'
                         f'自己看过画面、确定这一格是什么的,可以带 force_unknown=True 重调')


def forced_unknown_status(action: object, detail: str, reason: str = '', *,
                          attrs: tuple[str, ...] = ('force_unknown',),
                          repairs_by_read: bool = True,
                          consequence: str = '') -> str:
    """带强制执行参数 ``force_unknown`` 的动作 op 的状态文案:以「强制执行(目标是未知格);」开头,
    后面接动作摘要;记账函数交回的 ``reason`` 里有没记的账(``forced_unknown:`` 开头的那几笔)就接在末尾。
    没带强制执行参数时原样交回 ``detail``(bot 路径的状态文案不变)。

    :param action: 动作参数对象;没有参数类的 op 传它自己(读得到 ``force_unknown`` 属性就行)。
    :param detail: 动作摘要,原来写进状态文案的那一句。
    :param reason: 记账函数交回的 ``reason``;不记账的动作不传。
    :param attrs: 强制执行参数的字段名,可以给几个,任何一个为真都加「强制执行」开头
        (选主角光环是 ``('force_unknown', 'force_card_unknown')``,两个开关各管一件事)。
    :param repairs_by_read: 没记的账能不能被之后的读屏补上。能 = 尾注「以下一次读屏为准」;
        不能(选卡类:选了什么之后没有画面读数会再读一遍)= 尾注改成说明这笔账补不上。
    :param consequence: 强制以后会跟着错的东西,一句话,接在没记的账后面;没有就不传。
    """
    if not any(bool(getattr(action, name, False)) for name in attrs):
        return detail
    skipped = [p for p in str(reason or '').split(';')
               if p.startswith('forced_unknown:')]
    text = f'强制执行(目标是未知格);{detail}'
    if skipped:
        tail = ('(以下一次读屏为准)' if repairs_by_read
                else '(选没选中以下一次读屏为准;之后没有画面读数补这一笔)')
        text += f';没记的账:{";".join(skipped)}{tail}'
    if consequence:
        text += f';{consequence}'
    return text


def reject_unknown_candidate(payload: object, target: str, slots: object,
                             force: bool = False, *,
                             force_attr: str = 'force_unknown',
                             judge: Callable[[object], tuple[int, ...]] = candidate_unknown_slots,
                             ) -> None:
    """动作要用到的候选格里有认不出的时抛 ValueError;只在手动局生效,名单缺席(离屏)时不报,留给 run 入口。
    force(= 强制执行参数的值)为真时不报:调用方自己看过画面、确认过那一格是什么。
    target = 画面或名单的中文名,进报错文案。
    slots = 这个动作实际用到身份的格位(1 基):单个格位,或格位集合(投资策略分组形态下是整组的格位);
    越界由调用方自己的构造期检查先查,这里不重复查。
    force_attr = 强制执行参数的字段名,进报错文案;同一个 op 里另起名字的开关传它自己的名字。
    judge = 认不出的判法;补给传 ``supply_unreadable_slots``(它的 ``kind`` 是 ``'unknown'`` 不算)。
    规则出处 flow/action-op.md「带强制参数的拒绝」。"""
    if force or not candidate_default_reject_on():
        return
    unknown = set(judge(payload))
    if not unknown:
        return
    wanted = {slots} if isinstance(slots, int) else set(slots)
    hit = sorted(unknown & wanted)
    if not hit:
        return
    raise ValueError(
        f'{target}第 {"、".join(str(s) for s in hit)} 张卡认不出'
        f'(对局状态里记的是未知),不能对它做动作;换一张卡,或等下一帧认出来再试;'
        f'自己看过画面、确定这一张是什么的,可以带 {force_attr}=True 重调')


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
        """sim → 端口 click_answer;实机 → super()。
        until 轮询分支在本层收尾:点击已发出(node_clicked)且带 until 时,直接以端口 visible 问询出结果,
        不再进后端 click_answer——轮询重入会重复触发状态机转移。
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
        画面清单 = cw_obs_core.PREP_FAMILY_SCREENS 加 extra_screens(调用方按语义额外算作备战的画面)。
        实机走框架画面判定限定清单(识别标志全中才算);sim 走后端画面身份。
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
        """主循环当备战认领时额外算作备战的画面清单:恒含压在备战上的奇遇介绍浮层;当前帧是补给锁定
        画面且不用回补给(supply_divert_needed)时再加它(补给选过后,带「返回补给阶段」钮的备战帧
        就是补给节点的常规备战形态)。主循环认领与备战执行器分派出战前认画面形态调同一方法,两处清单必须同源。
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
        """画面 op 派发动作 op 后读它交回的结果:不成功就 round_fail 结束本次访问;入参收动作 op
        run() 的 round 结果或子 op execute() 的运行结果,成功或 None 返回 None、调用点照常往下走。
        不读结果的话,动作 op「对局状态没就绪」的 round_fail 在 bot 路径上没人接:画面 op 原地重新决策、不停机。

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

    def run_action_op(self, action: Action, action_key: str) -> OperationRoundResult | None:
        """画面 op 派发选择族动作 op:构造它、执行它、读结果,三步合成一步。
        构造被拒(调用方可纠正的拒绝,ValueError)和执行不成功,都以 round_fail 结束本次访问,
        状态文案带原因;成功返回 None,调用点照常往下走。

        :param action: 动作参数实例,按它的类型查动作 op 类。
        :param action_key: 动作标识(进状态文案,调用方与日志用同一个)。
        """
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )

        try:
            op = action_op_for(action, self.ctx)
        except ValueError as e:
            return self.round_fail(f'{action_key} 未成功:{e}', wait=1.0)
        return self.round_fail_if_action_op_failed(op.execute(), action_key)

    def round_fail_back_layout_unready(self, action_name: str) -> OperationRoundResult:
        """动作 op 没传后排格数、对局状态里也没有它的观察值时的失败出口:带原因回给调用方、
        首轮即返回不重试。bot 路径都显式传格数,命中 = 流程 bug。
        """
        log.error('[cw][%s] 没传后排格数,对局状态里也没有后排格数的观察值',
                  action_name)
        return self.round_fail(BACK_LAYOUT_UNREADY_FAIL, wait=0)
