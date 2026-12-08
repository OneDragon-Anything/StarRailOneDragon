"""达标分支动作发出面的纯逻辑准入核,消费面(生产 cw_loop 调用面/测试)共用,禁内联第二实现。
出战就绪质量合取:配方完备(readiness_form_ok) ∧(板面支撑满额 ∨ 部署差分不在途 fail-open);质量维只消费支撑结构派生量,禁 2★ 计数/装备覆盖/强度评分直入。
deploy_pending_fn 注入部署差分在途谓词:差分非空 = 还有部署动作在途,质量推迟帧等部署收敛;kernel 层禁直引 strategies,实现由调用方注入(依赖倒置契约同 line_members)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    deployed_rows_of,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from collections.abc import Callable

    from sr_od.application.currency_war.kernel.cw_comps import Comp
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )

# 质量闸观测分键名;写点 = cw_loop 达标分支判定位,消费面禁字面量散写,键名改这里即全链跟随。
LAUNCH_QUALITY_DEFER_FRAMES_KEY: str = 'launch_quality_defer_frames'
#: 质量评估异常帧分键:quality=None 时区分「评估异常 fail-open」与「配方不完备」常态帧。
LAUNCH_QUALITY_EVAL_ERROR_KEY: str = 'launch_quality_eval_error'


def readiness_form_ok(gs: GameState | None, comp: Comp | None) -> bool:
    """配方完备判据:阵容/state 输入齐备 ∧ ``cw_comps.form_progress(阵容, state) >= 1.0``。
    消费面 = 镜像族写端与 :func:`readiness_launch_decision` 的配方分支,禁内联第二实现。
    """
    from sr_od.application.currency_war.kernel.cw_comps import form_progress
    return (comp is not None and gs is not None
            and form_progress(comp, gs) >= 1.0)


def launch_board_quality_report(gs: GameState, comp: Comp, *,
                                deploy_pending_fn: Callable[[GameState], bool]
                                ) -> dict:
    """出战就绪质量维报告(纯函数,配方完备帧调用):line_weight = deployed 非空件中,名字 ∈ 阵容自家核准集(``comp.members``,core∪shared)或全羁绊视图非空的件数,未注册/未识别名按线外计(fail-closed:支撑不认);occupied = 状态容器占用数(元素非 None 计 1,含未识别占位单位)。
    deploy_pending = 注入的部署差分在途谓词(kernel 层禁直引 strategies,由调用方注入同一函数对象,依赖倒置契约同 line_members)。
    fail-open:线外件在场但部署差分不在途 ⇒ 质量不可达帧,降格为配方完备发出(不可达不关闸,防死锁);推迟帧必有部署动作在途。
    """
    front, back = deployed_rows_of(gs)
    deployed = [d for d in (*front, *back) if d is not None]
    view = set(getattr(comp, 'all_factions', None) or [])
    # 自家核准集 = 阵容成员名单 comp.members(core∪shared)。
    # 空羁绊单卡与视图外 shared 件经此计入支撑,防自家核心被误判线外致出战就绪恒推迟。
    sanctioned = set(comp.members)
    line_weight = 0
    for d in deployed:
        name = d.char_id or ''
        if name in sanctioned:
            line_weight += 1
            continue
        ch = _CW.get_char(name) if name else None
        if ch is None:
            continue   # 未识别件支撑不认(fail-closed)
        if (set(ch.factions) | set(ch.schools)) & view:
            line_weight += 1
    occupied = len(deployed)
    plan_available = bool(deploy_pending_fn(gs))
    load_bearing_full = line_weight >= occupied
    return {'load_bearing_full': load_bearing_full,
            'deploy_plan_available': plan_available,
            'line_weight': line_weight, 'occupied': occupied,
            'defer_by_quality': not load_bearing_full
                                and plan_available}


def readiness_launch_decision(gs: GameState, comp: Comp | None,
                              *, line_members: Callable[[Comp], set[str]],
                              deploy_pending_fn: Callable[[GameState], bool]
                              ) -> dict:
    """达标分支判据核,禁任一消费面内联第二实现。返回 dict:``armed`` = 配方完备 ``readiness_form_ok`` ∧(板面支撑满额 ∨ 部署差分不在途 fail-open,质量维语义见 :func:`launch_board_quality_report`);``auth_basis`` = 触发分支名(与生产 LaunchBattle/CwActionLevelUpParam.auth_basis 观测同键名族);``quality`` = 配方完备帧的质量维报告,None = 配方不完备帧或质量评估异常 fail-open 帧(异常帧出战就绪维持配方分支结果,防死锁优先);``quality_eval_error`` = True 时 quality=None 系评估异常而非配方不完备,消费面经 ``LAUNCH_QUALITY_EVAL_ERROR_KEY`` 分键落盘。
    :param line_members: 线成员谓词注入参;:param deploy_pending_fn: 部署差分在途谓词注入参(语义 = 统一部署搜索定型 + 差分非空)。单一源均在 strategies.impl.mandate_v1,kernel 桶禁直引,由调用方注入同一函数对象(依赖倒置契约同 line_members)。
    出战就绪关闸帧(配方完备 ∧ 质量推迟)的判读观测位 = ``quality.defer_by_quality``。
    """
    armed = readiness_form_ok(gs, comp)
    quality = None
    quality_eval_error = False
    if armed:
        try:
            quality = launch_board_quality_report(
                gs, comp, deploy_pending_fn=deploy_pending_fn)
        except Exception:   # noqa: BLE001  质量评估异常 fail-open(算不出
            # 不关闸,防死锁优先)
            quality = None
            # quality=None 兼有「配方不完备」常态义,异常帧经本旗与消费面分键单义区分。
            quality_eval_error = True
        armed = True if quality is None else (
            quality['load_bearing_full']
            or not quality['deploy_plan_available'])
    return {'armed': armed, 'auth_basis': 'readiness_form_ok',
            'quality': quality,
            'quality_eval_error': quality_eval_error}

