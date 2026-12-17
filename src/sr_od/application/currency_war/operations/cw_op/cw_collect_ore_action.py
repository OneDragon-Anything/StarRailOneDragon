"""点晶矿动作 op:载荷 = kernel ``select_ore_clicks`` 产出的有序点击列,本 op 纯机械逐个点,
机械执行后直调自己的上报函数。非终结。
零读屏契约(action-op.md §零读屏)的唯一登记例外 = 收尾重读:上报落 bench/gold
随机态时出口前强制重读备战帧转正——随机猜测值不得裸露在 op 出口外
(消费面按 bench 判满,窗内会假拒买牌/漏拾,K-1 风险窗实害)。"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_action_report.collect_ore import (
    report_action_collect_ore_param,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    game_state_from_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import SCREEN_NAME
from sr_od.application.currency_war.kernel.cw_prep_actions import (
    ORE_CLICK_HARD_CAP,
)
from sr_od.application.currency_war.kernel.cw_vocab import CwActionCollectOreParam
from sr_od.application.currency_war.obs.cw_identity_obs import (
    SPHERE_PERSIST_POS_TOL,
    read_ore_sights,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_receipt import (
    note_receipt,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_prep_observer import (
    observe_prep_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.prep_actions import PrepExecEnv

#: 备战画面档里的奖励区 area 名:晶矿只出现在这个矩形里,点击点必须落在其中。
_REWARD_AREA: str = '区域-奖励'

#: kernel 判全批席满时的回执受阻码(词表登记 = note_action_receipt docstring):
#: 特殊受阻形态 = 点击已机械发出但预计零开启,区别于分派前拦截的「未发出」。
_RECEIPT_REASON_BENCH_FULL: str = '未执行:备战席无空格(状态容器判席满)'

#: 收尾重读要转正的随机态域:bench(角色奖励落位/席满判定基准)与 gold(金币奖励/
#: 账实对账基准)。其余随机域(spheres/ore_rewards 等)不在本例外范围,照旧等下一帧。
_REREAD_RAND_DOMAINS: frozenset[str] = frozenset({'bench', 'gold'})

#: 重读尝试上限与重试间隔(秒):点后已等满 2s 飞行动画,点击点无矿时正常一次过;
#: 余量给过渡帧/动画尾,每次重读前再等 1s;预算用尽再无条件放行读一次。
_REREAD_MAX_ATTEMPTS: int = 3
_REREAD_RETRY_WAIT_S: float = 1.0

#: 两 attempt 间判「同一颗矿」的稳定性容差(位置/半径):取观察配对通道
#: (SPHERE_PERSIST_POS_TOL/_SPHERE_PERSIST_R_TOL = 12/6)之半,比配对严——
#: 小抖动判稳、真变动判变;存档帧两帧长存矿读数零漂,取值待实机局标定。
_ORE_SET_POS_TOL: int = 6
_ORE_SET_R_TOL: int = 3

#: 重读结果的回执 detail 注记(判读面按词辨认转正与否;无注记 = 未触发重读)。
#: FAIL 原因列全四形态:过渡帧/矿集不稳不读、观察链被门挡不落写、观察链异常放弃。
_REREAD_OK_NOTE: str = '收尾重读备战帧:随机态已转正(猜测值已被实读覆盖)'
_REREAD_FAIL_NOTE: str = ('收尾重读备战帧未转正:过渡帧、矿集不稳、'
                          '读数被挡或读数异常,随机态保留,等下一帧读屏覆盖')


def _ore_set_at(clicked: list[tuple[int, int]],
                ores: list[tuple[str, Point, int]]) -> list[tuple[str, int, int, int]]:
    """点击点上的矿集:落在任一点击点 ±SPHERE_PERSIST_POS_TOL 内的读数,
    元素 = (颜色, x, y, 半径),按识别序。"""
    return [(color, int(pt.x), int(pt.y), int(r))
            for color, pt, r in ores
            if any(abs(pt.x - x) <= SPHERE_PERSIST_POS_TOL
                   and abs(pt.y - y) <= SPHERE_PERSIST_POS_TOL
                   for x, y in clicked)]


def _ore_sets_stable(cur: list[tuple[str, int, int, int]],
                     prev: list[tuple[str, int, int, int]]) -> bool:
    """两 attempt 的矿集是否稳定:个数相同且逐颗同色、位置与半径都在稳定性
    容差内(逐颗贪心配对;矿数不大于点击数,线性扫足够)。"""
    if len(cur) != len(prev):
        return False
    unmatched = list(prev)
    for color, x, y, r in cur:
        for i, (p_color, p_x, p_y, p_r) in enumerate(unmatched):
            if (p_color == color and abs(x - p_x) <= _ORE_SET_POS_TOL
                    and abs(y - p_y) <= _ORE_SET_POS_TOL
                    and abs(r - p_r) <= _ORE_SET_R_TOL):
                unmatched.pop(i)
                break
        else:
            return False
    return True


def _reject_caller_fixable(ctx: SrContext, action: CwActionCollectOreParam) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;参照物没就绪时不报,留给 run。"""
    if not action.points:
        raise ValueError(
            'CwActionCollectOreParam 载荷为空'
            '(挑选归决策侧 kernel,空载荷 = 无对象)')
    if len(action.points) > ORE_CLICK_HARD_CAP:
        raise ValueError(
            f'CwActionCollectOreParam 载荷 {len(action.points)} '
            f'超硬上限 {ORE_CLICK_HARD_CAP}(挑选越权)')
    # 不读屏的落点检查:晶矿只在奖励区里,有一个点不在 = 参数给错;
    # 全部查完再点,不许点了一半才发现。模拟局晶矿坐标是状态副本合成的身份键,
    # 不在画面坐标系里,不查。
    if not cw_sim_ports.mechanical_io_allowed():
        return
    area = ctx.screen_loader.get_area(SCREEN_NAME, _REWARD_AREA)
    rect = area.pc_rect if area is not None else None
    if rect is None:
        return
    for _x, _y in action.points:
        if not (rect.x1 <= _x <= rect.x2 and rect.y1 <= _y <= rect.y2):
            raise ValueError(
                f'CwActionCollectOreParam 点({_x}, {_y}) 不在'
                f'{_REWARD_AREA} 矩形 {rect} 内,一个都不点')


class CwActionCollectOreOp(CwOperation):
    """点晶矿:按给定坐标逐个点掉备战画面上的晶矿。
    起点:货币战争-备战画面,有晶矿可点(调用前先调 analyze_screen 认出本画面,晶矿坐标随之
    给出);终点:点击已发完,仍在备战画面;bench/gold 随机态已收尾重读转正(重读读不出
    = 保留随机态,等下一帧读屏),晶矿消失与进账真值由观察确认。
    副作用:消耗零 —— 只领奖励,不花任何资源。
    等待:点完后等 2 秒(晶矿飞行动画);收尾重读每次不稳再等 1 秒,至多 3 次,
    预算尽再放行读一次;``env`` 不传(两参构造)。

    :param param: ``CwActionCollectOreParam``,可传字典
        ``{'points': [[1300, 400], [1350, 420]]}``;``points`` = 按点击顺序排列的晶矿坐标列表,
        至少 1 个、至多 12 个,取自最近一次读屏回执里的晶矿坐标;任何一个点不在备战画面档
        「区域-奖励」矩形内时报错,一个都不点。"""

    #: 非终结动作(每类显式声明,无基类缺省)。
    terminal = False
    terminal_wait = 0.0

    def __init__(self, ctx: SrContext, param: CwActionCollectOreParam,
                 env: PrepExecEnv | None = None):
        _reject_caller_fixable(ctx, param)
        CwOperation.__init__(self, ctx, op_name='CwActionCollectOreOp',
                             need_check_game_win=False)
        self.param = param
        self.env = env

    def _reread_rand_domains(self, gs: GameState) -> str:
        """收尾重读(零读屏契约的登记例外,见模块 docstring):上报落了 bench/gold
        随机态时,重读一帧备战画面走既有 heavy 观察链(observe_prep_screen),让
        观察覆盖在出口前发生。读前判帧稳,判据只用机械事实(点击点集)+ 读屏
        证据(点击点上的矿集),不用内核推演——猜测奖励与游戏实发有结构性偏差,
        推演出的开成点集不可靠(实机事故形态两局双向验证)。判据:点击点上的
        矿集与上一 attempt 相比稳定、或首查即无矿 → 动画已毕,读;矿集有变
        (含晶矿消失)→ 保守再等一拍;重试预算用尽 → 无条件放行读一次。
        席满跳点矿合法长存,两读稳定即放行,不再拦;配对通道按坐标同身份重挂
        不重掷,读屏对其无害。
        失败口径 = 宁保留随机态 + 回执注记,不拒出口:点击已机械完成、上报事实
        已写,拒出口会把成功的动作报成失败并烧调用方重试预算;自愈通道(下一帧
        读屏覆盖)是登记设计,本重读只是把窗口收进 op 内。
        sim(采样即真值,无截图可读)与无目标随机态时跳过。返回 detail 注记
        (空串 = 未触发)。"""
        if not (set(gs.logic_rand_fields()) & _REREAD_RAND_DOMAINS):
            return ''
        if not cw_sim_ports.mechanical_io_allowed():
            return ''
        session = getattr(getattr(self.ctx, 'cw_match', None), 'session', None)
        clicked = [(int(x), int(y)) for x, y in self.param.points]
        prev_set: list[tuple[str, int, int, int]] | None = None
        for attempt in range(1, _REREAD_MAX_ATTEMPTS + 2):
            if attempt > _REREAD_MAX_ATTEMPTS:
                time.sleep(_REREAD_RETRY_WAIT_S)
                log.info('[cw][ore] 收尾重读重试预算用尽,无条件放行读一次')
            elif attempt > 1:
                time.sleep(_REREAD_RETRY_WAIT_S)
            try:
                self.park_cursor()
                frame: MatLike = self.screenshot()
                if self.current_prep_screen(frame) is None:
                    log.info(f'[cw][ore] 收尾重读第 {attempt} 次:过渡帧不读,重试')
                    continue
                ores = read_ore_sights(self.ctx, frame)
                if attempt <= _REREAD_MAX_ATTEMPTS:
                    cur_set = _ore_set_at(clicked, ores)
                    settled = (not cur_set if prev_set is None
                               else _ore_sets_stable(cur_set, prev_set))
                    if not settled:
                        first_look = prev_set is None
                        prev_set = cur_set
                        log.info(f'[cw][ore] 收尾重读第 {attempt} 次:'
                                 + ('点击点晶矿仍在(动画未完保守处理),建基线,重试'
                                    if first_look else
                                    '点击点矿集有变(动画未完保守处理)不读,重试'))
                        continue
                observe_prep_screen(
                    self.ctx, self.screenshot(), heavy=True, session=session,
                    find_area=lambda screen, screen_name, area_name:
                        self.round_by_find_area(screen, screen_name, area_name,
                                                crop_first=False).is_success,
                    is_screen=self.at_screen,
                    prev_spheres_raw=ores,
                    gold_reread=self.screenshot,
                    confirm_frame=self.screenshot)
            except Exception as e:   # noqa: BLE001  重读失败不毒化已完成的动作
                log.warning(f'[cw][ore] 收尾重读第 {attempt} 次失败(不阻塞): {e!r}')
                continue
            if not (set(gs.logic_rand_fields()) & _REREAD_RAND_DOMAINS):
                log.info(f'[cw][ore] {_REREAD_OK_NOTE}(第 {attempt} 次)')
                return f';{_REREAD_OK_NOTE}'
        log.info(f'[cw][ore] {_REREAD_FAIL_NOTE}')
        return f';{_REREAD_FAIL_NOTE}'

    @operation_node(name='collect_ore', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """逐坐标采晶矿(载荷 = kernel ``select_ore_clicks`` 产出的有序点击列;挑选归决策侧)。
        零读屏零排序零截断,纯机械逐个点;上报返回的 kernel 判定消费进回执
        (全批席满 = 受阻码,部分席满 = detail 注记),晶矿未消由下一帧观察回补。
        掉箱归下一帧观察(CwActionOpenBoxParam 分支)。
        收尾 = 唯一登记例外:上报落 bench/gold 随机态时重读备战帧转正
        (:meth:`_reread_rand_domains`),随机猜测值不裸露出 op。
        """
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return self.round_fail('没有对局上下文:先调 CwMatchContextBegin', wait=0)
        action: CwActionCollectOreParam = self.param
        host = self.env.op if self.env is not None else self
        if cw_sim_ports.mechanical_io_allowed():
            area = self.ctx.screen_loader.get_area(SCREEN_NAME, _REWARD_AREA)
            rect = area.pc_rect if area is not None else None
            if rect is None:
                raise AssertionError(
                    f'画面档缺 area:{_REWARD_AREA}({SCREEN_NAME}),零点击')
        for _x, _y in action.points:
            center = Point(_x, _y)
            if cw_sim_ports.mechanical_io_allowed():
                self.ctx.controller.mouse_move(center)   # 防吞点击(截图前移光标)
                self.ctx.controller.click(center)
            host.park_cursor(after_wait=0.1)
        # 晶矿飞行动画最长 ~2s,等满
        time.sleep(2.0)
        # 自上报(机械发出后):摘晶矿 + 收入待吸收窗;kernel 已按状态容器 bench
        # 逐点判席满(零读屏),判定消费进回执 reason/detail,不另设拦截闸
        outcome = report_action_collect_ore_param(
            gs, action,
            ChannelSig(family='logic_action',
                       actor=type(self).__name__, mode='compute'),
            session=getattr(getattr(self.ctx, 'cw_match', None),
                            'session', None))
        if outcome.reason == 'bench_full_no_open':
            reason = _RECEIPT_REASON_BENCH_FULL
            detail = (f'采晶矿 {len(action.points)} 个(载荷机械点):'
                      '点击已全部机械发出,状态容器判备战席满预计 0 颗开启,'
                      '腾出空格后由下一帧观察回补')
        elif outcome.reason == 'ore_partial_open_skipped':
            reason = ''
            detail = (f'采晶矿 {len(action.points)} 个(载荷机械点):'
                      '部分点位因备战席满被跳过,已开与未开由下一帧观察对账')
        else:
            reason = ''
            detail = (f'采晶矿 {len(action.points)} 个(载荷机械点;'
                      f'动画等待 2s,晶矿未消由下一帧观察回补)')
        detail += self._reread_rand_domains(gs)
        log.info(f'[cw][ore] {detail}')
        note_receipt(self, action, reason=reason, detail=detail,
                     screen=SCREEN_NAME)
        return self.round_success(detail)
