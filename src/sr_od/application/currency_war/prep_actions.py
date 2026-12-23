"""货币战争备战域执行器 + 出战发出链:PrepActionExecutor 机械执行备战动作,不含玩法判断,
落地判定归观察侧 reconcile;动作 op 自己写回执,本模块只在守卫分派前拦下动作时写受阻回执。
执行前防线 = 席满守卫、团队规模超限守卫、茶歇预告帧拦截,拦下即出战未发出、交回外循环。
slot 语义全域 1 基:bench 1-9 / front 1-4 / back 1-N(词表 = kernel/cw_vocab)。
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from one_dragon.base.controller.drag_timing import DragTiming
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    SUPPLY_LOCK_SCREEN_NAME,
    area_center,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwAction,
    CwActionLevelUpParam,
    CwActionSellBenchParam,
    CwActionStartBattleParam,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

#: 免战形态(右下主按钮「跳过(N/N)」)/ 茶歇预告形态(「幕后茶歇」)的画面名,
#: 都是 kernel/cw_obs_core.PREP_FAMILY_SCREENS 成员,四个画面档同布局只有主按钮文案不同。
_SKIP_FORM_SCREEN_NAME: str = '货币战争-备战-免战'
_TEA_BREAK_FORM_SCREEN_NAME: str = '货币战争-备战-茶歇预告'

#: 分派出战前认出茶歇预告帧时的受阻 detail(受阻码经
#: :func:`_prep_receipt_block_code` 映射,词表登记 = note_action_receipt docstring)。
_TEA_BREAK_BLOCK_DETAIL: str = '未执行:下一节点是幕后茶歇'

#: overlay 弹出/关闭的固定动画等待;只等动画不判效,弹窗是否就位由下一帧观察。
OVERLAY_ANIM_WAIT_S: float = 1.8

#: 商店收起动画固定等待(约 1s 后备战画面稳定);画面状态判断归建档识别层,这里只等动画。
SHOP_CLOSE_ANIM_S: float = 1.0
#: 商店打开动画固定等待;开态判定由下一帧观察侧识别标志承载。
#: 自动开店场景不经此处——cw_loop 备战分支按「备战阶段」识别。
SHOP_OPEN_ANIM_S: float = 1.0
#: 穿戴拖前固定等待,等备战面板/上件 reflow 动画收尾(非判效);
#: reflow 未收尾会按压抓空 = 未发出形态,下一入口观察对账暴露、决策环重派。禁恢复轮询。
PREP_DRAG_SETTLE_WAIT_S: float = 0.5
#: 工具族拖拽链三常量(穿装备/使用工具/拖道具到奇兽花园横幅 三处共用):
#: 按下后先停再移时长 / 移动时长 / 松开后固定等待;松开前定住取框架常量 SLEEP_BEFORE_DRAG_END。
#: 「拖后」用 POST 不用 SETTLE,避免与拖前的 PREP_DRAG_SETTLE_WAIT_S 同名异义。
TOOL_DRAG_PRESS_WAIT_S: float = 0.5
TOOL_DRAG_MOVE_DURATION_S: float = 1.3
TOOL_DRAG_POST_WAIT_S: float = 1.5


# ============================================================ 回执受阻码(分派前守卫专用)

#: 分派前守卫的受阻 detail 前缀 → 回执受阻码;表项 = (status 前缀, 受阻码),首中即返。
#: 未登记 status 走 _prep_receipt_block_code 原文兜底(受阻事实不静默)。
#: 受阻码词表登记在 kernel/cw_game_state.note_action_receipt docstring。
_PREP_RECEIPT_BLOCK_CODES: tuple[tuple[str, str], ...] = (
    # 出战前团队规模超限守卫(guard_team_size_over_cap_for_battle)
    ('未执行:团队规模超限', '未执行:团队规模超限(规模占用>上限)'),
    # 分派出战前认出茶歇预告帧(PrepActionExecutor._dispatch_action)
    ('未执行:下一节点是幕后茶歇', '未执行:下一节点是幕后茶歇'),
)


def _prep_receipt_block_code(status: str) -> str:
    """守卫的受阻 detail → 回执受阻码(闭集映射 = _PREP_RECEIPT_BLOCK_CODES)。
    未登记 status 兜底返回「未执行:<status>」;出现兜底形态 = 词表漏登,须登记。
    """
    for prefix, code in _PREP_RECEIPT_BLOCK_CODES:
        if status.startswith(prefix):
            return code
    return f'未执行:{status}'


class StopBrakeShortCircuit(RuntimeError):
    """停机短路异常:运行中被停 → 执行器拒绝执行任何动作并抛本异常,
    调用方捕获后返回主循环,下轮 loop 顶见 STOP 退出。
    触发判据 = last_run_result 非空(start 清 None / stop 写入;run_state STOP 是 idle 初始态,不能直接用)。
    """


def row_area_centers(ctx: SrContext, prefix: str,
                     screen_name: str = SCREEN_NAME) -> list[Point]:
    """从 screen_info 读全部 prefix-N 区域中心(N 升序,rect 中心);缺省备战画面,
    商店域传商店开画面(跨屏坐标不共用档)。角色拖动族(MoveUnit/SellDeployed/SellBench)
    拖点用本函数裸中心;装备 icon→角色卡族用 row_drag_points(+21),两族不混用。
    """
    si = ctx.screen_loader.get_screen(screen_name)
    if si is None:
        return []
    pts: list[tuple[int, Point]] = []
    pfx = f'{prefix}-'
    for a in si.area_list:
        if a.area_name.startswith(pfx) and a.pc_rect is not None:
            try:
                n = int(a.area_name[len(pfx):])
            except ValueError:
                continue
            pts.append((n, a.pc_rect.center))
    pts.sort(key=lambda t: t[0])
    return [p for _, p in pts]


def row_drag_points(ctx: SrContext, prefix: str,
                    screen_name: str = SCREEN_NAME) -> list[Point]:
    """prefix-N 全排 avatar 拖点列(rect 中心 x,y1+21;+21 为实机校准,落点须命中卡内头像区)。
    辖域 = 装备 icon→角色卡交互;角色拖动族(MoveUnit/SellDeployed/SellBench)用 row_area_centers 裸中心,两族不混用。
    后排档前缀由调用方按 back_slot_count 经 cw_back_layout._layout_prefixes() 解析传入;区域缺失 = 空列,禁兜底坐标。
    """
    si = ctx.screen_loader.get_screen(screen_name)
    if si is None:
        return []
    pts: list[tuple[int, Point]] = []
    pfx = f'{prefix}-'
    for a in si.area_list:
        if a.area_name.startswith(pfx) and a.pc_rect is not None:
            try:
                n = int(a.area_name[len(pfx):])
            except ValueError:
                continue
            pts.append((n, Point((a.pc_rect.x1 + a.pc_rect.x2) // 2,
                                 a.pc_rect.y1 + 21)))
    pts.sort(key=lambda t: t[0])
    return [p for _, p in pts]


def domain_slot_point(ctx: SrContext, domain: str, slot: int,
                      back_slot_count: int | None, owner: str) -> Point:
    """角色卡中心点,三域统一(角色拖动族裸中心):``domain`` = 'bench' 备战栏 / 'front' 前排 / 'back' 后排,
    ``slot`` = 该域的物理槽位(1 基:备战栏 1-9、前排 1-4、后排 1-后排格数),后排的区域前缀由
    ``back_slot_count``(布局档 6-9)解析。域外、槽位越界 → AssertionError(``owner`` 只进报错信息定位),
    禁兜底坐标、禁零值或负下标回环静默错点。
    """
    from sr_od.application.currency_war.obs.cw_back_layout import (
        _layout_prefixes,
    )
    if domain == 'bench':
        pts = row_area_centers(ctx, '备战栏')
        if not 1 <= slot <= len(pts):
            raise AssertionError(f'{owner} bench slot={slot} 越界(1-{len(pts)})')
        return pts[slot - 1]
    if domain == 'front':
        pts = row_area_centers(ctx, '前排')
        if not 1 <= slot <= len(pts):
            raise AssertionError(f'{owner} front slot={slot} 越界(1-{len(pts)})')
        return pts[slot - 1]
    if domain == 'back':
        prefixes = _layout_prefixes()
        if back_slot_count not in prefixes:
            raise AssertionError(
                f'{owner} back_slot_count={back_slot_count} 域外(6-9,布局档键域)')
        pts = row_area_centers(ctx, prefixes[back_slot_count])
        if not 1 <= slot <= len(pts):
            raise AssertionError(
                f'{owner} back slot={slot} 越界(1-{len(pts)};back_slot_count='
                f'{back_slot_count})')
        return pts[slot - 1]
    raise AssertionError(f'{owner} domain={domain!r} 非法(front/back/bench)')


def sell_point(ctx: SrContext, screen_name: str = SCREEN_NAME) -> Point:
    """出售区落点 = screen_info「区域-出售区」中心(游戏机制:拖到左下区域即出售,无按钮)。
    area 缺失 → RuntimeError 显式上抛,禁回退硬编码坐标静默点击。
    """
    pt = area_center(ctx, '区域-出售区', screen_name=screen_name)
    if pt is None:
        raise RuntimeError(
            f'area 缺失:区域-出售区({screen_name}),出售区落点不可派生,禁兜底坐标')
    return pt


def drag_char(op: SrOperation, src: Point, dst: Point,
              hold: float | None = None) -> None:
    """统一角色拖拽原语:从卡中心把角色从 src 拖到 dst;机械执行不判生效,落地归下一帧观察。
    实机坑:整卡可拖,从卡中心拖、按下即移才拾取;头像左上角小圆是星标不能拖,长按易误判;
    先 mouse_move 到源再拖否则落空,拖完光标停中立区;上阵角色拖回备战席无效,换人须拿备战席角色拖到它身上。
    ``hold`` = 鼠标到终点后定住多久再松手(秒);None = 框架缺省的防惯性等待。
    """
    op.ctx.controller.mouse_move(src)   # 先到源
    time.sleep(0.2)
    if hold is None:
        op.ctx.controller.drag_to(start=src, end=dst, duration=1.0)
    else:
        # 按下即移、移动时长与缺省路径相同,只把松开前的定住换成 hold
        op.ctx.controller.drag_to(
            start=src, end=dst,
            timing=DragTiming(press_wait=0.0,
                              move_duration=1.0 - PcControllerBase.SLEEP_BEFORE_DRAG_END,
                              release_wait=hold))
    time.sleep(0.5)
    op.park_cursor(after_wait=0.3)


def drag_char_guarded(op: SrOperation, ctx: SrContext,
                      src: Point, dst: Point, hold: float | None = None) -> None:
    """角色拖拽机械原语:模拟局整段静默返回;真机先做失焦守卫(窗口在后台时拖拽输入会被静默丢弃,
    拖前验焦点、失焦先激活)再走 drag_char。拖角色/卖备战席/卖上阵角色三个动作 op 共用本函数;
    ``hold`` 透传给 drag_char。
    """
    from sr_od.application.currency_war.sim.cw_sim_ports import (
        sim_backend_installed,
    )
    if sim_backend_installed():
        return
    try:
        gw = ctx.controller.game_win
        if not gw.is_win_active:
            log.warning('[cw!][drag] 窗口失焦(拖拽输入将静默丢)→ 先激活')
            gw.active()
            time.sleep(0.3)
    except Exception:   # noqa: BLE001  焦点守卫 best-effort
        pass
    drag_char(op, src, dst, hold=hold)


@dataclass
class PrepExecEnv:
    """备战动作 op 执行环境,op 构造时传入。``executor`` = runner 包络引用。
    ``detail`` = 遗留旁路字段(机械执行摘要,包络不再消费;发出事实归 round 结果成功态)。
    ``skip_substate`` = 免战「跳过」子态:执行器分派前写、出战 op 读(随上报携带并进回执 extra);False = 常规出战。
    """

    op: SrOperation
    match: object            # CurrencyWarMatch(避免运行时导入环,注解宽松)
    config: object = None    # 协议公共面(备战动作执行面零 config 消费)
    executor: PrepActionExecutor | None = None
    detail: str = ''
    # 免战跳过子态标记(执行器分派前写、出战 op 读;False = 常规出战)
    skip_substate: bool = False


class PrepActionExecutor:
    """备战原子动作执行器(框架层):持 ctx + 宿主 op(= CwScreenPrep)复用截图/区域匹配/拖拽原语,
    机械执行点击/拖拽/等待、不判落地(落地判定归观察侧 reconcile)。
    角色拖拽走模块级 drag_char_guarded(失焦守卫 + drag_char 中心拖)。
    """

    def __init__(self, op: SrOperation, ctx: SrContext) -> None:
        self._op = op
        self._ctx = ctx
        # 最近一次 execute 的 detail(机械执行摘要);非成败回执。
        self.last_detail: str = ''
        # 出战点击事实:True = 出战点击已执行;False = 分派前被拦下(茶歇预告帧)。
        # 消费方 = launch_prepared_battle(返回值旁路);getattr 容缺(__new__ 桩形态)。
        self.last_launch_ok: bool | None = None
        # 最近一次分派的动作 op round 结果;每次分派覆盖,分派前被拦下 = None。
        # getattr 容缺(__new__ 桩形态)。
        self.last_round_result: OperationRoundResult | None = None

    # ===== 执行入口 =====

    def execute(self, action: CwAction) -> None:
        """机械执行一个动作(无返回;发出即职责完成,落地判定归观察侧 reconcile)。
        停机刹车:运行中被停 → 拒绝执行任何动作,抛 StopBrakeShortCircuit(语义见类 docstring)。
        回执由动作 op 自己写,本包络只在守卫分派前拦下动作时写受阻回执。
        """
        _rc = getattr(self._ctx, 'run_context', None)
        if _rc is not None and getattr(_rc, 'last_run_result', None) is not None:
            log.info('[cw][battle] 停机标志已设 → 拒绝执行 %s'
                     '(W209j 刹车)', type(action).__name__)
            raise StopBrakeShortCircuit('已停止[W209j刹车]')
        detail, op_success = self._dispatch_action(action)
        self.last_detail = detail
        if isinstance(action, CwActionStartBattleParam):
            self.last_launch_ok = op_success
        log.info('[cw][exec] %s → %s', type(action).__name__,
                 detail or '(无摘要)')

    def _note_action_receipt(self, action: CwAction, detail: str,
                             extra: dict | None = None) -> None:
        """守卫拦截的受阻回执写入 GameState receipts 域(唯一写点 = kernel note_action_receipt,reason = _prep_receipt_block_code 映射的受阻码)。
        纯动作事实簿记不判成败;每次拦截恰一条,无局(session 缺)跳过,best-effort 不阻塞动作链。
        """
        try:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                game_state_from_ctx,
                note_action_receipt,
            )
            gs = game_state_from_ctx(self._ctx)
            if gs is None:
                return
            note_action_receipt(
                gs, op=type(action).__name__,
                reason=_prep_receipt_block_code(detail),
                detail=detail,
                screen=SCREEN_NAME, actor=type(self).__name__, extra=extra)
        except Exception as e:  # noqa: BLE001  回执失败不阻塞执行
            log.warning('[cw][receipt] 动作回执写入失败(不阻塞): %s', e)

    def note_blocked(self, action: CwAction, detail: str,
                     extra: dict | None = None) -> None:
        """守卫拦截的披露行:动作未发出也落一条受阻回执(拦截事实进 receipts 域可数,不只剩日志)。
        现役调用方 = 团队规模超限守卫、茶歇预告帧拦截。"""
        self._note_action_receipt(action, detail, extra=extra)

    def _claim_start_battle_form(self, action: CwAction,
                                 env: PrepExecEnv) -> bool:
        """分派出战前认一次宿主当轮截图的画面形态:右下主按钮三种文案(出战/跳过/幕后茶歇)是同一个整钮,
        出战 op 按固定坐标盲点,发不发、带不带免战跳过子态只能在这里先认出;True = 照常分派,False = 拦下
        (茶歇预告帧点了是进茶歇不是出战:不分派、写受阻回执),其余形态 AssertionError 零点击。
        形态清单与主循环当备战认领同源(含补给锁定形态,缺了会在每个补给节点出战分派前断言);sim 局先确认「按钮-出战」不可见再看「按钮-跳过」(跳过恒答可见,次序不能反)。
        """
        from sr_od.application.currency_war.sim import cw_sim_ports
        host = self._op
        shot = host.last_screenshot
        live = cw_sim_ports.mechanical_io_allowed()
        if shot is None and live:
            raise AssertionError(
                '[cw][battle] 分派出战前宿主当轮截图缺席(last_screenshot=None),'
                '认不出画面形态,零点击')
        form = host.current_prep_screen(
            shot, extra_screens=host.prep_claim_extra_screens(shot))
        if form == _TEA_BREAK_FORM_SCREEN_NAME:
            # 茶歇预告帧上点右下钮是进茶歇、不是出战;bot 没有「点幕后茶歇」的
            # 动作 op,这一帧过不了,以失败交回外循环(连续失败由外循环重派上限治理)。
            log.warning('[cw!][battle] 分派出战前认出茶歇预告帧(下一节点是幕后茶歇)'
                        '→ 不分派,受阻回执交回外循环')
            self.last_round_result = None
            self.note_blocked(action, _TEA_BREAK_BLOCK_DETAIL)
            return False
        if form not in (SCREEN_NAME, SUPPLY_LOCK_SCREEN_NAME,
                        _SKIP_FORM_SCREEN_NAME):
            raise AssertionError(
                f'[cw][battle] 分派出战前的画面形态不在登记清单内:{form!r}'
                '(登记 = 货币战争-备战 / 货币战争-备战-补给锁定 照常分派,'
                '货币战争-备战-免战 带跳过子态,货币战争-备战-茶歇预告 拦下;'
                '认不出 = 过渡帧或浮层未清 = 流程 bug),零点击')
        if live:
            skip_substate = form == _SKIP_FORM_SCREEN_NAME
        else:
            skip_substate = (
                not cw_sim_ports.visible(form, '按钮-出战')
                and cw_sim_ports.visible(form, '按钮-跳过'))
        env.skip_substate = skip_substate
        return True

    def _dispatch_action(self, action: CwAction) -> tuple[str, bool]:
        """动作分派:查注册表组装壳 op 执行,返回 (机械执行摘要, 是否实际发出)。
        摘要 = round 结果 status,发出与否 = round 结果成功态(分派前被拦下 = 受阻 detail / False)。
        出战分派前先过 _claim_start_battle_form 认画面形态。
        """
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_class_for,
        )
        env = PrepExecEnv(op=self._op, match=self._ctx.cw_match, config=None,
                          executor=self)
        if isinstance(action, CwActionStartBattleParam) \
                and not self._claim_start_battle_form(action, env):
            return _TEA_BREAK_BLOCK_DETAIL, False
        op = action_op_class_for(action)(self._ctx, action, env=env)
        # 单节点 op 直调 run(),不走 execute() 循环:重试/超时/停机查归本执行器包络,动作层零重试语义;
        # 节点异常原样上抛。
        result = op.run()
        # op round 结果留档(调用方读动作 op 结果的取数口;逐分派覆盖)
        self.last_round_result = result
        return (result.status or ''), bool(result.is_success)

    # ===== 装备/工具原子域 =====

    # ===== 商店域 =====

    def _level_up(self, action: CwActionLevelUpParam | None = None) -> tuple[str, bool]:
        """薄委托 cw_prep_level_up_action.CwActionLevelUpOp(替身接缝保留)。
        ``action`` 缺省补零价占位实例仅作注册表类型解析,单击体不读动作字段。"""
        return self._dispatch_action(
            action if action is not None else CwActionLevelUpParam(cost=0))

    # ===== 战斗域 =====
    # StartBattleOp = 出战单击(零判效,op 内零弹窗收尾——点击后弹窗归主循环弹窗 op 接管)。
    # 本入口保留薄委托替身接缝,返回序 (ok, detail)。

    def _start_battle(self) -> tuple[bool, str]:
        """薄委托(体已迁 ``cw_start_battle_action.CwActionStartBattleOp``;替身函数的接缝(stub seam)保留)。"""
        detail, op_success = self._dispatch_action(CwActionStartBattleParam())
        return op_success, detail


# ============================================================ 出战发出链(armed/resume 两调用面共用)


def locked_resume_sync_and_battle(op, ctx):
    """恢复局锁定直出战:出战前无条件插一次部署原子序同步步(零血线判据,板空 = 空 move),
    按策略层部署计划逐 move 发,发出后立即置位 ctx.cw_match.locked_sync_done(发出即写;锁定确认分支复位)。
    坑:不误卖依赖接管局 session 新鲜(新容器未观察 ⇒ 卖出通道跳过);放开复用旧 session 须先加卖出输入守卫。
    """
    return launch_battle_unified(op, ctx, face='resume')


def _battle_chain_deploy_moves(session) -> list:
    """出战链部署计划:取 mandate_v1 deploy_plan.battle_chain_deploy_params(选人/落位全在策略层)。
    恢复局同步步与达标分支共用,与 mandate 动作发出点同一计划函数,禁第二套计划。
    session 空/板空 = 空 move 序,CwActionStartBattleParam 照发。"""
    from sr_od.application.currency_war.strategies.impl.mandate_v1.deploy_plan import (
        battle_chain_deploy_params,
    )
    if session is None:
        return []
    return list(battle_chain_deploy_params(session))


# ============================================================ 出战前置席满守卫(执行前输入契约守卫)

#: 席满腾位守卫卖出后的告警复查等待:卖出 op 已自等卖出动画,本等待覆盖告警横幅消失的过场窗;
#: 游戏机制:告警 = 有未安置单位,卖 1 腾 1 后横幅消失;取卖出动画之外的保守余量。
_BENCH_OVERFLOW_SETTLE_S: float = 0.8


def _bench_overflow_banner_present(op: SrOperation) -> bool:
    """「备战席已满」告警横幅画面现读,与观察链(cw_screen_prep_observer.observe_prep_screen 溢出告警段)同 area 同查法,须保持同口径。
    横幅在场 = 游戏侧权威信号(此时出战被游戏忽略)。"""
    screen = op.screenshot()
    return op.round_by_find_area(screen, SCREEN_NAME,
                                 '告警-备战席已满',
                                 crop_first=False).is_success


def guard_bench_overflow_for_battle(op: SrOperation, ctx: SrContext,
                                    ex: PrepActionExecutor
                                    ) -> tuple[bool, str]:
    """出战前置席满守卫:「备战席已满」告警在场时出战被游戏静默忽略,故告警在场先卖一个备战席角色腾位
    (确定性选第一个 kind='unit' 槽),复查告警消失才放行;告警不在 = (True, '') 零行为变化。
    单次卖出+单次复查,重试交外循环;守卫内不做二次选槽(防基于失真逻辑态误卖)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_from_ctx,
    )
    from sr_od.application.currency_war.sim import cw_sim_ports
    if not cw_sim_ports.mechanical_io_allowed():
        return True, ''
    if not _bench_overflow_banner_present(op):
        return True, ''
    gs = game_state_from_ctx(ctx)
    _bview = gs.bench.value if gs is not None else None
    slots = list(_bview.slots) if _bview is not None else None
    if not slots:
        log.warning('[cw!][battle] 席满守卫:告警在场但备战席槽表不可用'
                    '(无局状态/未观察)→ 出战未发出,交回外循环重观察')
        return False, '未执行:席满腾位失败(告警在场但备战席槽表不可用)'
    # [索引定义] idx = BenchView.slots 列表下标(0 基,物理槽 = idx+1);
    #             取值时机 = 守卫执行期现读状态容器逻辑态,立即用于卖出。
    idx = next((i for i, s in enumerate(slots)
                if s.kind == 'unit' and s.unit is not None), None)
    if idx is None:
        log.warning('[cw!][battle] 席满守卫:告警在场但槽表无角色可卖'
                    '→ 出战未发出,交回外循环重观察')
        return False, '未执行:席满腾位失败(告警在场但无角色可卖)'
    param = CwActionSellBenchParam(slot=idx + 1,
                                   expect=slots[idx].unit.char_id,
                                   reason='self_rescue_sell')
    ex.execute(param)
    _sold_detail = getattr(ex, 'last_detail', '')
    _sold_rr = getattr(ex, 'last_round_result', None)
    _sold_ok = bool(_sold_rr is not None and _sold_rr.is_success)
    log.info('[cw][battle] 席满守卫:告警在场 → 卖备战栏%d 腾位(%s;round=%s)',
             idx + 1, _sold_detail, '成功' if _sold_ok else '受阻')
    time.sleep(_BENCH_OVERFLOW_SETTLE_S)
    if _bench_overflow_banner_present(op):
        log.warning('[cw!][battle] 席满守卫:卖出后告警仍在场(卖出未生效'
                    '或仍席满)→ 出战未发出,交回外循环重观察')
        return False, (f'未执行:席满腾位失败(卖出后告警仍在场:'
                       f'卖备战栏{idx + 1} {_sold_detail})')
    log.info('[cw][battle] 席满守卫:腾位生效(告警消失)→ 放行出战')
    return True, f'席满腾位守卫:已卖备战栏{idx + 1}腾位'


def guard_team_size_over_cap_for_battle(op: SrOperation, ctx: SrContext,
                                        ex: PrepActionExecutor
                                        ) -> tuple[bool, str]:
    """出战前团队规模超限守卫:规模上限约束各单位占用之和(光环可占 2),超限时点「出战」被游戏静默拒绝
    (无横幅按钮仍亮),bot 会假前进。经 read_paddle_pair_confirmed 现读「X/Y」(双帧一致才采信:超限是持续态、误读是瞬态),
    占用 > 上限 → 拦下交回外循环,解除归策略侧;不可读/不超限放行(不可判 ≠ 超限)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_from_ctx,
    )
    from sr_od.application.currency_war.obs.cw_observation import (
        read_paddle_pair_confirmed,
    )
    from sr_od.application.currency_war.sim import cw_sim_ports
    if not cw_sim_ports.mechanical_io_allowed():
        return True, ''
    screen = op.screenshot()
    if screen is None:
        return True, ''   # 截图不可得 = 不可判,同失读放行
    size_used, cap = read_paddle_pair_confirmed(ctx, screen)
    if size_used is None or cap is None or size_used <= cap:
        return True, ''
    gs = game_state_from_ctx(ctx)
    _aura = gs.chosen_aura.value if gs is not None else None
    detail = (f'未执行:团队规模超限(规模占用 {size_used} > 上限 {cap};'
              f'此时出战被游戏静默拒绝,须先让占用 ≤ 上限〔撤/卖场上单位或'
              f'升上限,归策略侧〕)')
    log.warning('[cw!][battle] 规模超限守卫:占用 %d > 上限 %d(双帧确认;'
                '光环=%s)→ 出战未发出,交回外循环(解除归策略侧)',
                size_used, cap, _aura)
    ex.note_blocked(CwActionStartBattleParam(), detail, extra={
        'blocked': 'team_size_over_cap',
        'team_size_used': int(size_used),
        'deploy_cap': int(cap),
        'chosen_aura': _aura,
    })
    return False, detail


def launch_prepared_battle(op, ctx, *, sync_once: bool = False):
    """出战底层动作发出核:部署原子序 → 席满守卫 → 规模超限守卫 → 出战单击,恢复局面与达标分支两调用面共用,禁各写一套发出点。
    sync_once=True(恢复局面)首战前插同步步,发出即置位 locked_sync_done;False(达标分支)不看标志,每达标帧都发部署原子序+出战。
    返回 (launch_ok, detail) = 出战点击已执行;False = 分派前被拦下(席满守卫/超限守卫/茶歇预告帧);停机刹车 → (False, '已停止[W209j刹车]')。
    """
    ex = PrepActionExecutor(op, ctx)
    try:
        _moves = []
        if sync_once:
            # 证据位宿主 = Match.locked_sync_done;读侧 Match 缺席/字段缺按 False 容缺。
            _m_lpb = getattr(ctx, 'cw_match', None)
            if not getattr(_m_lpb, 'locked_sync_done', False):
                _sess_lpb = getattr(_m_lpb, 'session', None) \
                    if _m_lpb is not None else None
                _moves = (_battle_chain_deploy_moves(_sess_lpb)
                          if _sess_lpb is not None else [])
                for _mv in _moves:
                    ex.execute(_mv)   # 机械执行无返回
                # 发出即写:写侧 Match 缺席结构性不可达——本入口仅经 locked_resume 门可达,置位蕴含 Match 在场。
                _m_lpb.locked_sync_done = True
                log.info('[cw-loop] 恢复局备战同步步(部署原子×%d)已发出: %s',
                         len(_moves), getattr(ex, 'last_detail', ''))
            else:
                log.debug('[cw-loop] 恢复局同步步已置位,跳过部署原子序')
        else:
            # 达标分支面:每帧部署原子序(部署面现读重建;已同步形态零 move)
            _m_lpb = getattr(ctx, 'cw_match', None)
            _sess_lpb = getattr(_m_lpb, 'session', None) \
                if _m_lpb is not None else None
            _moves = (_battle_chain_deploy_moves(_sess_lpb)
                      if _sess_lpb is not None else [])
            for _mv in _moves:
                ex.execute(_mv)
            log.info('[cw-loop] 达标臂部署原子序 ×%d: %s',
                     len(_moves), getattr(ex, 'last_detail', ''))
        # 出战前置席满守卫:部署原子序先行可能移动 bench 单位改变席位占用,守卫按部署后画面现读判定;
        # 守卫失败 = 出战未发出交回外循环(发了必被游戏静默忽略)。
        _guard_ok, _guard_detail = guard_bench_overflow_for_battle(op, ctx,
                                                                   ex)
        if not _guard_ok:
            return False, _guard_detail
        # 团队规模超限守卫,席满守卫之后:两守卫互斥于画面形态(席满有横幅,超限无横幅走「X/Y」双帧确认)。
        # 占用 > 上限 → 出战未发出(发了必被游戏静默拒绝且逻辑态假前进),解除归策略侧。
        _size_ok, _size_detail = guard_team_size_over_cap_for_battle(op, ctx,
                                                                     ex)
        if not _size_ok:
            return False, _size_detail
        ex.execute(CwActionStartBattleParam())
    except StopBrakeShortCircuit as e:
        log.info('[cw-loop] 停机刹车(%s)→ 出战链动作未发出,交回外循环', e)
        return False, '已停止[W209j刹车]'
    return bool(getattr(ex, 'last_launch_ok', False) or False), \
        getattr(ex, 'last_detail', '')


def launch_battle_unified(op, ctx, *, face: str) -> tuple[bool, str]:
    """出战统一执行器:按 face 分轨到 launch_prepared_battle('armed'=达标分支每帧现算不过标志;'resume'=恢复局面标志覆盖一次)。
    本函数只返回事实 (launch_ok, detail),计数与复位归调用方。
    """
    if face not in ('armed', 'resume'):
        raise ValueError(f'未知调用面: {face!r}(合法 = armed/resume)')
    if face == 'armed':
        return launch_prepared_battle(op, ctx, sync_once=False)
    return launch_prepared_battle(op, ctx, sync_once=True)
