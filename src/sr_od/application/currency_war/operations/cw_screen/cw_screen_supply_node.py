
"""货币战争 补给节点画面 op:观察 node 读屏一次(选项 + 刷新剩余同帧)→ 决策动作 node 零参决策(match.strategy.decide_supply())。
出口三选一:空候选零点击终结 / 刷新终结 / 选卡派发,全部出口终结本访问交回外循环。
空候选 = 零点击终结交回,禁盲选派发——选卡确认不可逆消耗本节点;pick.slot 越界 = AssertionError 禁钳位(越界放行会确认错卡不可逆)。
刷新 = 终结动作,对照闸 = 状态容器 supply_refresh_left 读数 ≥1 ∧ 识别标志分量(实机 = _refresh_point 在位;sim 恒过)。
补给列数动态(通常 4 选 1,augment 改写下实测 3-5 不等),以 read_supply_options 实际识别为准,禁写死。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.supply_node import (
    CwScreenSupplyNodeObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickSupplyParam,
    CwActionRefreshSupplyParam,
)
from sr_od.application.currency_war.obs.cw_node_obs import (
    A_SUPPLY_REFRESH_TEXT,
    SUPPLY_REFRESH_BTN_DX,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_supply_node_observer import (
    observe_supply_node_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenSupplyNode(CwOperation):
    """补给节点:点卡身选中 + 确认,overlay 消失(门 miss)= 节点完成。
    起点:货币战争-补给节点浮层出现;终点:选卡并确认,浮层消失(节点完成,返回主循环)。"""

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-补给节点')
        # 观察 node 产物,决策动作 node 消费:决策输入与门槛唯一来源 = 本载体 options
        # (实机/sim 两态同构),禁改挂其它载体。
        self._obs: CwScreenSupplyNodeObs | None = None
        # 实机专用执行载体 = 刷新钮文字中心,只被刷新分支机械执行消费;
        # 禁承载决策输入、禁作决策门槛(sim 改道不回填本载体,门槛挂错 = sim 策略器不可达)。
        # 点卡坐标不经本载体:经观察上报进状态容器 supply_opts_xy,动作 op 自取。
        self._refresh_point: Point | None = None
        # 节点条锚定 token = 'reanchor'(备战帧已锚定本节点,常规形态)时置位;置位后利息推算
        # 基座可用 = 备战帧 gs.gold(领取前真值);「自动弹」形态不置位 → 宁缺不计数(只会漏计,无多计向)。
        self._prep_anchored: bool = False

    def _in_node(self, screen) -> bool:
        # 还在补给屏 = 标识-补给阶段 area 命中(位置区分,非全屏 LCS:防「补给阶段」与「备战阶段」共享「阶段」误匹配)。
        return self.round_by_find_area(screen, '货币战争-补给', '标识-补给阶段', crop_first=False).is_success

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """节点完成门:miss = 已不在本节点画面(overlay 消失 / 进了下一节点)= 节点完成,success 交还外层。
        门内 → 调底层函数 observe_supply_node_screen 一次(选项 + 刷新剩余次数 + 顶部节点条同帧,
        零新增截图),经 report 落状态容器 supply + supply_refresh_left(选项空 = 读缺零点击终结路径)。"""
        screen = self.last_screenshot
        if not self._in_node(screen):
            return self.round_success(f'{self.op_name} 节点完成(已离开本节点画面)')
        # sim 后端在 → 生成器产物(经同名 report 落状态容器);否则 live 读链(选项+刷新同帧一次读)。
        obs = cw_sim_ports.sim_or_live_observation(
            '货币战争-补给', self._observe_live)
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenSupplyNodeObs:
        """live 观察读链:调底层函数 observe_supply_node_screen 一次(认一遍 + 节点条锚定 + 上报),
        把刷新分支要用的刷新钮文字中心、锚定处置标记记到实例上;sim 生成器产物不走本链。
        处置标记 = 'reanchor' → 备战帧已锚定本节点 = 常规形态;其余 = 「自动弹」形态(无备战帧)→ 基座宁缺不计数。"""
        result = observe_supply_node_screen(
            self.ctx, self.last_screenshot, session=self._session())
        rp = result.reading.refresh_point
        self._refresh_point = Point(rp[0], rp[1]) if rp is not None else None
        self._prep_anchored = result.anchor_token == 'reanchor'
        return result.supply

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=8)
    def act(self) -> OperationRoundResult:
        """门 miss = 已离开本节点画面(确认链已发即离开 = 节点完成)→ success 交还外层。
        全部出口终结本访问:空候选零点击终结交回;刷新点钮后结束本次访问(外循环重进重建入口);
        选卡派发即终结;对照闸拒绝防线 = 实机 round_fail / sim 零点击终结。"""
        if not self._in_node(self.last_screenshot):
            return self.round_success(f'{self.op_name} 节点完成(已离开本节点画面)')
        return self._do_action()

    def _refresh_gate_allows(self, left: int | None) -> bool:
        """刷新对照闸:状态容器 supply_refresh_left 读数 ≥1 ∧ 识别标志分量。
        实机 = _refresh_point 在位(识别标志缺并入拒绝面,防机械点击 None);sim 无识别标志条件,恒过。
        纯读,零写。"""
        if left is None or int(left) < 1:
            return False
        return not (cw_sim_ports.mechanical_io_allowed()
                    and self._refresh_point is None)

    def _do_action(self) -> OperationRoundResult:
        """决策 + 单动作体(决策输入与门槛 = self._obs.options 载体)。
        出口:空候选零点击终结(禁盲选派发,选卡确认不可逆);刷新点钮一次后终结;对照闸拒绝重调一次仍建议刷 = 实机 round_fail / sim 零点击终结。
        选卡 = 双守卫后派发确认链,派发即终结(词表外/None 具名 round_fail;slot 越界 AssertionError 禁钳位)。
        """
        obs = self._obs
        options = obs.options if obs is not None else []
        if not options:
            log.info('[cw-supply] 候选读缺(options=%d) → 零点击终结交回重读',
                     len(options))
            return self.round_success('候选读缺,零点击终结交回重读', wait=1.5)
        # 画面 op 不支持局外单独调用:缺对局上下文沿正常链路失败即预期,禁回填单跑防御分支。
        match = self.ctx.cw_match
        _gs = match.gs
        # 刷新剩余读数:None = 未观察/读缺,≤0 = 已刷尽;读缺时状态容器留残值,靠逐访问覆盖承接。
        _left = _gs.supply_refresh_left.value
        pick = match.strategy.decide_supply()
        if isinstance(pick, CwActionRefreshSupplyParam) \
                and not self._refresh_gate_allows(_left):
            # 对照闸拒绝 → 重调一次决策确认(次数闸已内嵌 decide,同输入同输出仍建议刷 = 持续不一致);
            # 实机活面 = 刷新识别标志缺/残值,sim 活面 = left 读缺/残值。
            pick = match.strategy.decide_supply()
            if isinstance(pick, CwActionRefreshSupplyParam):
                if cw_sim_ports.mechanical_io_allowed():
                    # 实机防线:零点击 success 交回对「识别标志持续读缺 ∧ 恒建议刷」无防护,
                    # 用 round_fail 计入外循环 OP_FAIL_REDISPATCH_LIMIT 有界收敛。
                    log.warning('[cw-supply] 重调仍建议刷新(对照闸拒绝,'
                                'left=%r) → round_fail 交回(计入重派上限)',
                                _left)
                    return self.round_fail('刷新锚点读缺,交回重读')
                # sim 无机械识别标志面,拒绝仅剩 left 读缺形态;零点击终结交回,重进重读即恢复。
                log.info('[cw-supply] 建议刷新但对照闸拒绝(sim,left=%r)'
                         ' → 零点击终结交回', _left)
                return self.round_success('建议刷新但对照闸拒绝,零点击终结交回',
                                          wait=1.5)
        if isinstance(pick, CwActionRefreshSupplyParam):
            # 刷新 = 终结动作:点钮后本访问交回,新选项由外循环重进后的入口观察现读。
            if cw_sim_ports.mechanical_io_allowed():
                target = Point(
                    self._refresh_point.x + SUPPLY_REFRESH_BTN_DX,
                    self._refresh_point.y)
                log.info('[cw-supply] 建议刷新 → 圆钮@(%d,%d)(文本锚定)'
                         ' 点钮一次后终结交回', target.x, target.y)
                # 防吞点击:click 前 mouse_move 到目标(零移动),防
                # before_screenshot 移光标 → click 落空。
                self.ctx.controller.mouse_move(target)
                self.ctx.controller.click(target)
                # 刷新重掷动画约 2s 才稳:等不满会读到重掷尾帧(选项读缺 → 决策建立在残缺选项上)。
                time.sleep(2.0)
                return self.round_success(
                    '补给刷新已点,本访问终结交回(外循环重进重建入口)',
                    wait=1.5)
            # sim:area 点击经基类改道到后端 _supply_refresh(剩余闸内嵌再验 + left−1 + 选项重掷落状态容器),
            # 点击后本访问终结交回,新选项由重进后的入口观察承载。
            self.round_by_find_and_click_area(
                self.last_screenshot, '货币战争-补给',
                A_SUPPLY_REFRESH_TEXT)
            return self.round_success(
                '补给刷新已点(sim area 点击),本访问终结交回', wait=1.5)
        if not isinstance(pick, CwActionPickSupplyParam):
            return self.round_fail(
                f'decide_supply 决策无有效输出(词表外/None): {pick!r}')
        # slot 越界 = 策略器 bug,断言禁钳位:放行会确认错卡(不可逆),必须拦在派发前。
        if not (1 <= pick.slot <= len(options)):
            raise AssertionError(
                f'[cw-supply] pick slot 越界(策略器 bug,禁钳位): '
                f'slot={pick.slot} len(options)={len(options)} pick={pick!r}')
        # 选定内容自 obs 载体取用(供下方 chosen_supply / unchosen_supply 写入)。
        _opt = options[pick.slot - 1]
        # chosen_supply 确认即写(与 chosen_tome 的「出口验真后写」不同:supply 暂存载体已停用,直写是唯一
        # 形态;确认未落地窗短暂持未落地值,无决策读者,低危接受)。值 = (角色, 装备名列表) 2 元组:
        # 角色 = 注册表规范名,装备名 = OCR 原文 y 序,不带钻字段(消费侧按名单自行派生)。
        try:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
            )
            _confirm_sig = ChannelSig(family='logic_action',
                                      actor='CwScreenSupplyNode',
                                      mode='compute')
            _gs.write_logic(
                _gs.chosen_supply,
                (_opt.char, (_opt.equip, *_opt.extra_equips)),
                produced_by='CwScreenSupplyNode',
                sig=_confirm_sig)
            # unchosen_supply 与 chosen_supply 同一确认动作同窗写:值 = 终屏列按选定 idx 消账后的余列,
            # 按列身份计数不按内容去重(重复列下按内容消账有歧义);消费端 = check_strategy_supply_salvage
            # (进下一补给阶段发放被掷列后写回 None)。sim 局不写(补给 char 面未建模,发放域 fail-closed)。
            if cw_sim_ports.mechanical_io_allowed():
                _gs.write_logic(
                    _gs.unchosen_supply,
                    tuple(o for i, o in enumerate(options, 1) if i != pick.slot),
                    produced_by='CwScreenSupplyNode',
                    sig=_confirm_sig)
        except Exception as e:   # noqa: BLE001  记录面失败不阻塞节点动作
            log.warning(f'[cw-supply] 选定/未选列记录失败(不阻塞): {e}')
        log.info('[cw-supply] options=%s pick=slot%d %s left=%s',
                 [(o.char, o.equip, o.has_diamond, o.kind) for o in options],
                 pick.slot, pick.reason, _left)
        # 点卡选中 → 确认机械半经工厂(坐标与内容均由动作 op 按 slot 读对局状态自取)。
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        _param = CwActionPickSupplyParam(slot=pick.slot)
        res = action_op_for(_param, self.ctx).execute()
        fail = self.round_fail_if_action_op_failed(res, 'pick_supply')
        if fail is not None:
            return fail
        self._count_interest_after_pick(match)
        return self.round_success('补给选卡确认链已派发,本访问终结交回',
                                  wait=1.5)

    def _count_interest_after_pick(self, match) -> None:
        """领取完成刻的息推算计数(best-effort,失败不阻塞节点收尾)。
        基座金 = 备战帧 gs.gold 观察(领取前真值);形态门 _prep_anchored:「自动弹」形态(无备战帧)/接管局同归宁缺不计数;
        刷新 / 对照闸拒绝路径不经本方法,天然防重入双计;推算 = estimate_node_interest,sig 组号 'supply-node:env-grant'。
        """
        if match is None:
            return   # 局外兜底路径无状态容器,零计数
        try:
            from sr_od.application.currency_war.kernel.cw_env_grants import (
                check_env_interest_grants,
            )
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
            )
            from sr_od.application.currency_war.obs.cw_settlement_obs import (
                estimate_node_interest,
            )
            _gs = match.gs
            _base_gold = (_gs.gold.value if self._prep_anchored else None)
            _est = estimate_node_interest(_gs, _base_gold)
            if _est is None:
                log.info('[cw-supply] 息推算基座缺失(自动弹形态/金未观察)'
                         '→ 宁缺不计数')
                return
            _gs.effects.record_interest_earned(int(_est))
            granted = check_env_interest_grants(
                _gs,
                ChannelSig(family='logic_hook',
                           actor='CwScreenSupplyNode',
                           group_id='supply-node:env-grant'))
            if granted is not None:
                log.info(f'[cw-supply] 利息条件发放:{granted}'
                         f'(累计息{_gs.effects.interest_earned})')
        except Exception as e:   # noqa: BLE001  计数面不阻塞节点动作
            log.warning(f'[cw-supply] 补给息计数失败(不阻塞): {e}')
