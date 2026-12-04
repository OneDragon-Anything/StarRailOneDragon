"""备战执行器 CwScreenPrep(备战决策环画面 op,三 node)。
观察 node = 子态识别五查(命中即跳前置段直达处置)+ 环装配前置 + 环入口清场 + 开商店收起 +
heavy 观察(CwScreenPrepObs 可选域落状态容器)+ 事件 overlay 早退 + 接管补采委派;选择主角处置
node = 备战变体态跨画面处置(经状态词条件边接入);决策动作 node = 特殊流程三处置 + 单动作决策循环
(循环内零读屏,无防御上限)。合成确认浮层(全局模态)优先于一切:观察 node 最顶部识别上报,在场走零点击观察通道,读不准的帧直接失败。
"""

from __future__ import annotations

import contextlib
import time
from typing import TYPE_CHECKING

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_of,
    gs_of_ctx,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SHOP_SCREEN_NAME,
    UPPER_SCREENS,
)
from sr_od.application.currency_war.kernel.cw_overlay_registry import (
    derive_clearable,
)
from sr_od.application.currency_war.kernel.cw_prep_actions import (
    PrepObservation,
)
from sr_od.application.currency_war.kernel.cw_screen_report.prep import (
    CwScreenPrepObs,
    report_screen_prep_obs,
)
from sr_od.application.currency_war.kernel.cw_strategy_session import strategy_state_of
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwAction,
    CwActionObsParam,
    CwActionOpenShopParam,
    CwActionStartBattleParam,
    CwActionSynthesisCancelParam,
    CwActionSynthesisConfirmParam,
    action_key,
)
from sr_od.application.currency_war.obs.cw_observation import (
    read_node_sequence,
    read_phase_round,
    supply_divert_needed,
)
from sr_od.application.currency_war.obs.cw_resume_lock import (
    locked_after_start_battle,
    probe_resolve,
)
from sr_od.application.currency_war.obs.cw_synthesis_overlay_obs import (
    STATE_AMBIGUOUS,
    STATE_PRESENT,
    STATE_UNPAIRED,
    SynthesisOverlayInputError,
    read_synthesis_overlay_of,
)
from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
    action_op_class_for,
)
from sr_od.application.currency_war.operations.cw_op.cw_obs_action import (
    CwObsOverlayBail,
)
from sr_od.application.currency_war.operations.cw_op.cw_open_bookcard_action import (
    CwActionOpenBookcardOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_open_box_action import (
    CwActionOpenBoxOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_open_shop_action import (
    CwActionOpenShopOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_start_battle_action import (
    CwActionStartBattleOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_synthesis_cancel_action import (
    CwActionSynthesisCancelOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_synthesis_confirm_action import (
    CwActionSynthesisConfirmOp,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_prep_observer import (
    observe_prep_screen,
)
from sr_od.application.currency_war.prep_actions import (
    PrepActionExecutor,
    StopBrakeShortCircuit,
    locked_resume_sync_and_battle,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        CurrencyWarMatch,
    )

# ===== 环入口清场段 =====
#: 可一键关闭的 overlay 注册表,只收无决策语义的弹窗/面板:星徽秘典/补给/投资环境/
#: 投资策略等交互 overlay 关闭即丢决策内容,不进此集,改走 event_overlay bail 交对应画面消化。
ENTRY_OVERLAY_CLOSE: dict[str, str] = {
    spec.screen_name: spec.close_area for spec in derive_clearable()
}
#: 清场轮数上限(每轮:逐屏识别标志探查 → 命中点关闭 → settle;无命中即出)。
ENTRY_OVERLAY_CLEAR_ROUNDS: int = 4
#: 点关闭后的画面过渡等待(秒)。
ENTRY_OVERLAY_SETTLE_S: float = 1.0

#: 观察 node round_success 与选择主角处置 node 的 node_from status 共用的条件边匹配键,
#: 两处必须逐字相等,失配则精确边永不命中、变体帧走兜底边进错分支。
SELECT_HERO_SUBSTATE_STATUS: str = '选择主角子态,直达选择主角处置'

#: 选择主角处置的连等次数上限(含首发点击;每轮重入 +1,超限 round_fail 交外循环)。
SELECT_HERO_CLICK_MAX: int = 3

#: 选择主角变体画面档(备战家族成员):位面末 BOSS 战前强制「选择主角」环节的备战形态,
#: 识别标志 = 按钮「选择主角」∧「前台区域」。观察 node 段 1 的选择主角查按它认画面。
SELECT_HERO_SCREEN_NAME: str = '货币战争-备战-选择主角'
#: 策略锁定画面档(备战的暗色锁定态):识别标志 = 右上「返回投资策略选择」钮 ∧「备战阶段」。
#: 观察 node 段 1 的返回按钮查按它认画面;段 3a 点它档里的「按钮-返回投资策略选择」。
STRATEGY_LOCK_SCREEN_NAME: str = '货币战争-备战-策略锁定'

#: 合成确认浮层处置计数的键(存策略器私有状态 cw4_counters,寿命每局):
#: 处置函数每执行一次 +1,观察 node 确认浮层不在场的帧清零。
CW4_KEY_SYNTHESIS_OVERLAY_CLICK: str = 'synthesis_overlay_click'

#: 同一个浮层连续处置的次数上限:进入处置函数时计数已达此值 = 点击已发出但浮层仍在场,
#: 本次不再点击、直接失败交外循环。不设上限则外循环的失败计数永不增长,循环无界。
SYNTHESIS_OVERLAY_CLICK_MAX: int = 3


class CwScreenPrep(CwOperation):
    """备战决策环画面 op(两 node 形态)。起点:货币战争-备战画面;终点:备战决策环推进至出战/离开备战(返回主循环)。
    观察 node:合成确认浮层优先分支(最顶部,浮层在场或读不准时本 node 即刻结束)→ 段1 子态识别五查
    (优先序 0 > 选择主角 > a > b > c,命中即跳过全部既有前置段;选择主角变体态经状态词条件边直达独立处置 node)
    → 执行器构建 + 缓存复位 → 环入口清场 → 开商店收起探针 → heavy 观察(CwScreenPrepObs 可选域经
    report_screen_prep_obs 落状态容器)→ 帧代次标注 → 事件 overlay 早退 → 接管补采委派。
    决策动作 node:合成确认浮层处置(顶部,先于段3 与段序号置位)→ 段3 特殊流程三处置(先于段序号置位)
    → 单动作决策循环(决策(状态容器直读,F3 校验)→ 执行(机械执行,无成败回执)→ 逻辑态直写(动作 op 自上报);
    循环内零读屏,已登记例外 = CwActionObs 环内重观察)。已知画面出口(开店/出战/开箱)= 终结 op,
    执行即返回主循环;非终结动作不成功 = 以失败结束本次访问。决策循环无防御上限(不收敛 = 策略实现 bug)。
    常规帧五查全否 → 既有全量路径零变化。
    """

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-备战决策环')
        self._executor: PrepActionExecutor | None = None
        # 访问内子态载体(观察 node 段1 写,处置/决策动作 node 读;取值 =
        # 'back_to_strategy'/'supply_divert'/'select_hero',None = 常规帧)。锁定子态不经此载体(经 Match.locked_resume);
        # select_hero 经状态词边直达独立 node,此处仅作剧本断言面;每 visit 新实例,载体不跨访问存活。
        self._prep_substate: str | None = None
        # 本次访问观察到的合成确认浮层状态:STATE_PRESENT 在场 / STATE_ABSENT 不在场 / None 未识别
        # (商店开着的帧不识别);不跨访问存活。处置函数只认它、不读状态容器同名字段——字段在商店开着
        # 与读不准的帧上不写,留着的是上一帧的旧值。
        self._synthesis_overlay_state: str | None = None
        # 入口 heavy 观察那一帧认出的上层画面名(投资策略这类压在备战上的浮层);
        # 非 None = 本帧没读棋盘,观察 node 据此交回外循环重识别。
        self._observe_upper_screen: str | None = None
        # 选择主角处置的连等计数(挂实例因重入重跑整个 node 函数;每 visit 新实例天然复位):
        # 框架的 until 等待无界,点击恒成功锚恒不出现时需节点自设封顶。
        self._select_hero_retries: int = 0

    # ===== 观察(只由现成 reader 产出)=====

    def _upper_screen_of(self, screen: MatLike) -> str | None:
        """这一帧若是压在备战上的上层画面(名单 = ``UPPER_SCREENS``)→ 画面名;不是或认不出 → None。
        入口认画面到 heavy 观察隔了几秒(清场点击、收店动画),战后延迟弹出的浮层可能已盖上来——在它上面
        读棋盘读到的是空板,对账会把场上账清空并停机。只拦认得出的上层画面,认不出的过渡帧照旧往下读。
        """
        from one_dragon.base.screen import screen_utils
        return cw_sim_ports.sim_or_live_identity(
            UPPER_SCREENS,
            lambda: screen_utils.get_match_screen_name(
                ctx=self.ctx, screen=screen,
                screen_name_list=list(UPPER_SCREENS), crop_first=False))

    def _observe(self, heavy: bool, screen: MatLike | None = None) -> PrepObservation:
        """组装备战观察。heavy = 画面 op 入口单次,期望态重建的唯一读屏点(即对账);调用点 = 单轮入口 /
        reobserve_in_visit(CwActionObs 环内重观察)。读屏与写状态容器的实现不在本方法,在 observe_prep_screen
        (画面观察器调的也是它);本方法只做三件事:heavy 时停光标;取帧(没传图就自己截);把本帧的晶矿原始
        读数存回实例属性,给下一帧做两帧持存过滤。screen 传入时(调用方持有已验证稳定帧)复用该帧不重截——
        稳定帧的全图 OCR 已按 id(image) 缓存,后续读取全部缓存命中;且观察的就是「已验证稳定」的那一帧,
        而非稳定后又隔一拍的帧。
        """
        if heavy:
            self.park_cursor()
        screen = screen if screen is not None else self.screenshot()
        self._observe_upper_screen = self._upper_screen_of(screen) if heavy else None
        if self._observe_upper_screen is not None:
            self._prev_spheres_raw = None
            return PrepObservation(), []
        obs, spheres_raw = observe_prep_screen(
            self.ctx, screen, heavy=heavy, session=self._session(),
            find_area=lambda screen, screen_name, area_name:
                self.round_by_find_area(screen, screen_name, area_name,
                                        crop_first=False).is_success,
            is_screen=self.at_screen,
            prev_spheres_raw=getattr(self, '_prev_spheres_raw', None),
            gold_reread=self.screenshot)
        self._prev_spheres_raw = spheres_raw
        return obs

    def reobserve_in_visit(self) -> PrepObservation:
        """访问内重观察(CwActionObs 动作执行通道):决策环内策略显式发出 CwActionObs 才触发的 heavy 观察链重跑,
        结果直写状态容器。适用范围 = 最小重观察:入口专属段(环入口清场/开商店收起/接管补采等)不在本通道;
        帧代次不写(归决策循环写点);event_overlay 由调用方裁决(动作 op 抛 CwObsOverlayBail 返回主循环重新分发)。
        唯一调用方 = CwActionObsOp。sim 装配后由后端观察生成器直出(控制信号在 .prep 域,getattr 归一),
        禁直跑 live 链(sim controller 桩触碰即炸)。
        """
        _screen_obs = cw_sim_ports.sim_or_live_observation(
            '货币战争-备战', lambda: self._observe(heavy=True))
        return getattr(_screen_obs, 'prep', _screen_obs)

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return match.session if (match is not None and match.session is not None) else None

    def _match(self) -> CurrencyWarMatch | None:
        return getattr(self.ctx, 'cw_match', None)

    def _invalidate_tracked_on_takeover(self) -> None:
        """接管确认点(探针分支进入,先于探针点击)→ 状态容器观察态失效(tracked_account_observed=False)。
        与主循环战斗帧恢复检测确认点(cw_loop._invalidate_tracked_on_takeover)两确认点分流:本写点 = 备战帧。
        接管必经(含 1-1 接管局,不按轮次过滤),heavy 观察同 visit 重锚补偿(reconcile_tracking 锚定写 True);
        best-effort 不阻塞探针链,session 缺(局外/桩)静默跳过。
        """
        try:
            match = self._match()
            session = getattr(match, 'session', None) \
                if match is not None else None
            if session is None:
                return
            _gs = gs_of_ctx(self.ctx, session)
            _gs.write_logic(
                _gs.tracked_account_observed, False,
                produced_by='CwScreenPrep', evidence='takeover_invalidation',
                sig=ChannelSig(family='logic_action', actor='CwScreenPrep',
                               mode='compute'))
        except Exception as e:  # noqa: BLE001  失效写入不阻塞探针链
            log.debug(f'[cw-prep] 接管观察态失效写入跳过: {e}')

    def _read_synthesis_overlay_at_entry(
            self, match: CurrencyWarMatch | None) -> OperationRoundResult | None:
        """观察 node 最顶部的合成确认浮层优先分支(先于子态五查):浮层是备战画面的子态、全局模态,
        在场时备战识别标志照样全中,而一切点击都会被它吞掉,所以每次访问先处理它。
        序列:先探商店开态(只认不点)——商店开着的帧不识别浮层、不写状态、不清处置计数,按原路径走
        (这道探测兜的是商店开合动画里被认成备战的过渡帧);商店没开则识别浮层并立即上报,识别状态记在
        ``_synthesis_overlay_state`` 上,决策动作 node 的处置函数只认它。
        不在场 → 处置计数清零、原路径照走;配不成对/配对歧义/按钮模板或搜索矩形取不到 → 直接失败交外循环
        重读(判成不在场的话探针点击被吞、失真装备读数会写进状态容器);在场 → 零点击观察通道,只做上报、
        过 match 缺席门、构建执行器,其余步骤全部跳过、延到浮层收起后的下一访问。
        Args:
        match: 观察节点入口取到的对局容器(可为 ``None``,局外)。
        Returns:
        ``None`` = 按原路径继续;其余 = 结束观察 node 的结果。
        """
        screen = self.last_screenshot
        if self.at_screen(screen, SHOP_SCREEN_NAME):
            self._synthesis_overlay_state = None
            return None
        try:
            result = read_synthesis_overlay_of(self.ctx, screen)
        except SynthesisOverlayInputError as e:
            log.error('[cw!][prep] 合成确认浮层识别入参缺失: %s', e)
            return self.round_fail(status=f'合成确认浮层识别入参缺失({e})')
        if result.state in (STATE_UNPAIRED, STATE_AMBIGUOUS):
            # 两种形态文案分开:排查时从日志就能分清是哪一种;候选明细随文案留证
            _what = ('有按钮候选但配不成对' if result.state == STATE_UNPAIRED
                     else '成对配对有歧义')
            log.warning('[cw!][prep] 合成确认浮层%s,本帧读不准 → 交外循环重读(%s)',
                        _what, result.candidates_detail())
            return self.round_fail(
                status=f'合成确认浮层{_what}({result.candidates_detail()})')
        self._synthesis_overlay_state = result.state
        present = result.state == STATE_PRESENT
        session = match.session if match is not None else None
        if session is not None:
            report_screen_prep_obs(
                game_state_of(session),
                CwScreenPrepObs(synthesis_overlay=(
                    result.reading if present else 'none')))
            if not present:
                self._clear_synthesis_overlay_click_count(session)
        if not present:
            return None
        # —— 在场:零点击观察通道(下方原路径的构建点在被跳过的路径上,执行器提前构建)——
        if match is None or match.strategy is None:
            return self.round_fail(status='无 cw_match(对局未初始化)')
        self._executor = PrepActionExecutor(self, self.ctx)
        return self.round_success('合成确认浮层在场,交决策动作节点处置', wait=0)

    @staticmethod
    def _clear_synthesis_overlay_click_count(session: StrategySession) -> None:
        """确认浮层不在场的帧:处置计数清零(之后新出现的浮层重新从一数起)。
        载体缺席或计数已是 0 时不写——每个干净帧都写,会让所有对局的计数表里都多出一个恒为 0 的键。
        """
        counters = getattr(strategy_state_of(session), 'cw4_counters', None)
        if isinstance(counters, dict) and counters.get(CW4_KEY_SYNTHESIS_OVERLAY_CLICK):
            counters[CW4_KEY_SYNTHESIS_OVERLAY_CLICK] = 0

    # ===== 备战单轮 op(两 node 形态)=====

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """环装配前置 + 数据观察 + 对账。
        序列:合成确认浮层优先分支(最顶部,见 _read_synthesis_overlay_at_entry;浮层在场或读不准时本 node
        即刻结束)→ 段1 子态识别五查(优先序 0 > 选择主角 > a > b > c;非常规子态帧命中即跳过全部既有前置段
        ——heavy 观察在锁定帧上执行会把板面真值写入状态容器,恢复局同步步的部署计划会从「空计划零部署」
        漂移为「真部署」)→ 执行器构建 + 缓存复位 → 环入口清场 → 开商店收起探针 → heavy 观察
        (CwScreenPrepObs 经 report_screen_prep_obs 落状态容器)→ 帧代次标注 → 事件 overlay 早退 →
        接管补采委派。书册卡不入口代清:识别 kind 进状态容器,开卡时机由策略器 entry ① 卡片分支裁决。"""
        match = self._match()
        # ===== 合成确认浮层优先分支(先于子态五查)=====
        _overlay_rr = self._read_synthesis_overlay_at_entry(match)
        if _overlay_rr is not None:
            return _overlay_rr
        # ===== 段1 子态识别五查(变体态处置 = 独立 node,a/b/c 处置在决策动作 node 段3)=====
        # Match 缺席(局外/桩)时 0/a/b/c 四查按否处理,落到下方 match 缺席门;
        # 选择主角查纯视觉、不依赖 Match,缺席语境照判无害。
        if match is not None and match.locked_resume:
            return self.round_success('锁定确认态直达出战段(段3b)', wait=0)
        screen = self.last_screenshot
        if self.at_screen(screen, SELECT_HERO_SCREEN_NAME):
            # 选择主角查:备战变体态(位面末 BOSS 战前强制「选择主角」环节,钮与出战/跳过同位同形)。
            # 用画面档识别不用裸 OCR——「选择主角」是光环屏标题「选择一个角色获得主角光环」的子串,裸 OCR 有形近误判。
            # 命中经状态词条件边(SELECT_HERO_SUBSTATE_STATUS)直达独立处置 node,未命中落 a 查。
            self._prep_substate = 'select_hero'
            return self.round_success(SELECT_HERO_SUBSTATE_STATUS, wait=0)
        if match is not None and self.at_screen(screen, STRATEGY_LOCK_SCREEN_NAME):
            # a 查:返回按钮子态 = 框架认出「货币战争-备战-策略锁定」画面(上游投资策略屏处理失败的表现)。
            # 判据带「备战阶段」:投资策略屏上没有这四个字,不会被认成锁定态。
            self._prep_substate = 'back_to_strategy'
            return self.round_success('返回按钮子态,直达处置段(段3a)', wait=0)
        if match is not None and match.opened_via == 'takeover' \
                and not match.probed:
            # b 查:接管局必经探针;轮次/位面不参与判定,1-1 接管照探
            # (无锁则探针必可开走常规,结果正确),轮次读数仅供 locked_round 遥测。
            _caps_gs = game_state_of(match.session)
            _pr = read_phase_round(
                self.ctx, screen,
                round_caps=(_caps_gs.node_seq_by_plane.value
                            if _caps_gs is not None else None))
            self._invalidate_tracked_on_takeover()
            # 探针 = 识别性点击:点「按钮-商店」试探,以框架认不认得出「货币战争-备战-开商店」画面判定。
            self.round_by_find_and_click_area(
                screen, '货币战争-备战', '按钮-商店', success_wait=1.2)
            _opened = self.at_screen(self.screenshot(), SHOP_SCREEN_NAME)
            # 去重标志一次写(探后置 True,防同容器重探针;容器重建天然归零)。
            match.probed = True
            if probe_resolve(_opened) == 'normal':
                self.round_by_find_and_click_area(
                    self.screenshot(), '货币战争-备战-开商店', '按钮-收起',
                    success_wait=1.0)
                log.info('[cw-prep] 接管局商店可开 → 非锁定,走常规')
            else:
                # 锁定确认:三字段同帧配对写(配对不变量见 Match.locked_sync_done 字段注)→ 直达段3b。
                match.locked_resume = True
                match.locked_round = _pr[1]
                match.locked_sync_done = False   # 新锁定局:首战前同步步待执行
                log.warning('[cw!][prep] 接管局锁定确认(P%s-r%s,商店探针'
                            '零响应)→ 直接出战', _pr[0], _pr[1])
                return self.round_success('恢复局锁定确认,直达出战段(段3b)',
                                          wait=0)
        # c 查:补给分流子态,判据 = cw_observation.supply_divert_needed
        # (当前节点是补给 ∧ 补给没选过;钮为什么不能单独当依据、读失败怎么办见其 docstring)。
        # 主循环对补给锁定画面按同一判据先分流,本查是备战 op 被直接派到这种帧时的同款处置。
        if match is not None and supply_divert_needed(self.ctx, screen):
            self._prep_substate = 'supply_divert'
            return self.round_success('补给未确认子态,直达处置段(段3c)', wait=0)
        # —— match 缺席门(既有;五查全否后到达)——
        if match is None or match.strategy is None:
            return self.round_fail(status='无 cw_match(对局未初始化)')
        session = match.session
        self._executor = PrepActionExecutor(self, self.ctx)

        # —— 数据观察:清场 + 开商店合法态收起(读互斥:hp 关态可读)→ heavy 全量观察写 session
        self._clear_entry_overlays()
        self._try_collapse_open_shop()
        # 读屏点改道:装了 sim 后端 → 生成器产物(控制信号在 .prep 域),否则原 heavy 读链。
        # getattr 归一:live 产物无 .prep 属性原样返回,sim 产物取其 .prep 域。
        _screen_obs = cw_sim_ports.sim_or_live_observation(
            '货币战争-备战', lambda: self._observe(heavy=True))
        if self._observe_upper_screen is not None:
            log.info('[cw-prep] 观察帧是上层画面 %s,不是备战 → 不读棋盘,交回外循环重识别',
                     self._observe_upper_screen)
            return self.round_success(
                f'观察帧是{self._observe_upper_screen},交回外循环重识别', wait=0.5)
        obs = getattr(_screen_obs, 'prep', _screen_obs)
        game_state_of(session).frame_class_prep = 'full'
        if obs.event_overlay is not None:
            # overlay 在场 → 返回主循环重新识别分发(无计数;对应外循环 overlay 分发/op 接管)
            log.info(f'[cw][director] 事件 overlay({obs.event_overlay})→ 交回外循环分发')
            return self.round_success(f'事件overlay({obs.event_overlay})交回外循环分发', wait=0.8)
        _tk = self._delegate_plane_intel_if_needed(session)
        if _tk is not None:
            return _tk
        return self.round_success(wait=0)

    @node_from(from_name='观察', status=SELECT_HERO_SUBSTATE_STATUS)
    @operation_node(name='选择主角处置')
    def handle_select_hero(self) -> OperationRoundResult:
        """选择主角变体态处置(独立 node,经状态词条件边接入,独立于段3):点「按钮-选择主角」切主角光环屏,
        until 光环屏标题出现才算成功——跨画面转移验证,点了≠成了。连等封顶 = SELECT_HERO_CLICK_MAX
        (含首发点击;每轮重入 +1,超限 round_fail 交外循环——框架的 until 等待无界,须节点自设封顶;
        点击目标中途消失走框架 retry 预算,双界并存取小)。成功 = round_success 专属状态词,访问结束交回主循环,
        下帧身份分发命中主角光环屏派 CwScreenAuraSelect。
        """
        from one_dragon.base.operation.operation_round_result import (
            OperationRoundResultEnum,
        )
        self._select_hero_retries += 1
        if self._select_hero_retries > SELECT_HERO_CLICK_MAX:
            return self.round_fail(
                status=f'选择主角连等超限(>{SELECT_HERO_CLICK_MAX}轮)')
        _rr = self.round_by_find_and_click_area(
            self.last_screenshot, '货币战争-备战-选择主角', '按钮-选择主角',
            until_find_all=[('货币战争-主角光环选择', '标识-主角光环标题')],
            pre_delay=0.3, success_wait=1.2, retry_wait=1.0)
        if _rr.result == OperationRoundResultEnum.SUCCESS:
            return self.round_success('已点选择主角进入主角光环屏'
                                      '(交回主循环分发)', wait=0.5)
        return _rr

    @node_from(from_name='观察')
    @operation_node(name='决策动作')
    def act(self) -> OperationRoundResult:
        """单动作决策循环:入口 heavy 一次观察 → 逐动作『决策(状态容器直读)→ F3 校验 → 执行 → 逻辑态直写』
        循环,循环内零读屏(已登记例外 = CwActionObs 环内重观察:策略显式发出才触发宿主观察链重跑)。
        已知画面出口(开店/出战/开箱)= 终结 op,执行即本访问结束返回主循环;动作机械执行(无成败回执);
        动作 op 交回的结果照读:非终结动作不成功(对局状态没就绪类 round_fail)= 以失败结束本次访问,
        不在原地重新决策。段3 特殊流程三处置(先于段序号置位):a 返回按钮 → 点返回交回(下轮进投资策略屏);
        b 锁定 → locked_resume_sync_and_battle 同步步+出战(未执行 = retry 保锁,预算耗尽 → 访问 fail);
        c 补给未确认 → 点返回补给阶段交回(下轮进补给屏)。a/c 点击成败均交回:下轮重识别自然重试。
        合成确认浮层处置在 node 顶部(先于段3 与段序号置位),见 _handle_synthesis_overlay。
        """
        match = self._match()
        # 缺席门:判 session 而非 strategy(与观察门同文案是刻意选择,谓词不能对齐)
        # ——act 下游首消费是 session,局外 session 空 ∧ strategy 意外非空时两门行为必须分叉。
        if match is None or match.session is None:
            return self.round_fail(status='无 cw_match(对局未初始化)')
        session = match.session
        # 合成确认浮层处置(优先特殊分支):单一调用点,先于段 3 三处置与段序号置位。
        _overlay_rr = self._handle_synthesis_overlay(match)
        if _overlay_rr is not None:
            return _overlay_rr
        # ===== 段3 特殊流程三处置(先于段序号置位,子态帧不动 serial)=====
        if match.locked_resume:
            progressed, detail = locked_resume_sync_and_battle(self, self.ctx)
            if progressed:
                match.locked_resume = locked_after_start_battle(progressed)
                log.info('[cw-prep] 锁定恢复局 → 出战成功,锁解除'
                         '(交回外循环战斗分支)')
                return self.round_success('锁定恢复局出战成功(交回外循环战斗分支)',
                                          wait=3)
            log.warning('[cw!][prep] 锁定模式出战未执行(%s)→ retry(保锁定)',
                        detail)
            return self.round_retry('锁定模式出战未执行', wait=2)
        if self._prep_substate == 'back_to_strategy':
            self.round_by_find_and_click_area(
                self.last_screenshot, STRATEGY_LOCK_SCREEN_NAME,
                '按钮-返回投资策略选择', success_wait=2)
            # 遥测计数:cw4_counters 分键 back_to_strategy_symptom;寿命每局(每局归零,进局终 MatchFinal 快照)。
            # strategy_state 缺席则跳过不记。
            _st_cnt = strategy_state_of(session)
            _counters = getattr(_st_cnt, 'cw4_counters', None)
            if isinstance(_counters, dict):
                _counters['back_to_strategy_symptom'] = \
                    _counters.get('back_to_strategy_symptom', 0) + 1
                log.warning('[cw!][prep] 返回按钮=上游选择屏处理失败症状'
                            '(策略屏点歪),第%d次',
                            _counters['back_to_strategy_symptom'])
            return self.round_success('返回按钮子态:已点返回(成败均交回,'
                                      '下轮重识别)', wait=2)
        if self._prep_substate == 'supply_divert':
            self.round_by_find_and_click_area(
                self.last_screenshot, '货币战争-备战', '按钮-返回补给阶段',
                success_wait=2)
            return self.round_success('补给未确认子态:已点返回补给阶段'
                                      '(下轮补给屏分发)', wait=2)
        # 段序号置位(唯一置位点 = 本 prep 访问入口):入口 +1 使上一访问/上一域残留的
        # 续段 token/结论标志按序号不等自动失效。状态对象缺席则跳过置位
        # (决策核侧每局全新创建自 0 起,恒重推导,保守端安全)。
        _st_seg = strategy_state_of(session)
        if _st_seg is not None:
            _st_seg.cw4_segment_serial += 1
        while True:
            # —— 决策(状态容器 game state 直读)——
            try:
                result = match.strategy.decide_prep_screen()
            except Exception as e:  # noqa: BLE001  策略异常 = 本轮 fail(外循环 retry 链兜)
                log.warning(f'[cw!][director] decide_prep_screen 异常: {e}')
                return self.round_fail(status=f'策略决策异常: {e}')
            if not isinstance(result, CwAction):
                log.warning(f'[cw!][director] 策略输出非 CwAction: '
                            f'{type(result).__name__}')
                return self.round_fail(status='策略输出非 CwAction(F3)')
            if isinstance(result, CwActionObsParam) \
                    and result.scope == 'outer_loop':
                return self.round_success('本帧无动作(Obs:outer_loop),交回外循环重观察', wait=1.0)
            action = result
            # 参数守卫在各动作 op 内的守卫断言里,本环零前置校验:违法经下方 except → round_fail 上抛,
            # 拒绝语义由断言消息在日志里暴露。
            key = action_key(action)
            # —— 执行(机械执行,发出即职责完成;动作 op 交回的结果在下方读)——
            try:
                _act_rr = self._act_execute_default(action)
            except StopBrakeShortCircuit as e:
                # 刹车短路:停机标志已设,动作未发出 → 交回主循环,下轮 loop 顶见 STOP 退出。
                log.info(f'[cw][director] 停机刹车({e}),动作未发出 → 交回外循环')
                return self.round_success(f'停机刹车({e}),动作未发出,交回外循环', wait=1.0)
            except CwObsOverlayBail as e:
                # 环内重观察发现事件 overlay:识别与路由归外循环,环内不消化 → 交回主循环重新分发;
                # 帧代次不写,返回主循环后下次入口观察重标。
                log.info(f'[cw][director] {e} → 交回外循环重分发')
                return self.round_success(f'{e},交回外循环重分发', wait=0.8)
            except Exception as e:  # noqa: BLE001  执行异常上抛 = 本轮 fail
                log.warning(f'[cw!][director] 执行异常 {key}: {e}')
                return self.round_fail(status=f'执行异常 {key}: {e}')
            # 读动作 op 交回的结果:非终结动作不成功 → 以失败结束本次访问
            # (不读的话,动作 op 里「对局状态没就绪」的失败没人接,本环会原地重新决策、不停机)。
            if not action_op_class_for(action).terminal:
                _failed_rr = self.round_fail_if_action_op_failed(_act_rr, key)
                if _failed_rr is not None:
                    return _failed_rr
            # 续段 token 写入(开店分支与执行器分支在此合流):动作发出即写;状态对象缺席则跳过。
            _st_tok = strategy_state_of(session)
            if _st_tok is not None:
                _st_tok.cw4_frame_action_record = (
                    type(action).__name__, _st_tok.cw4_segment_serial)
            # —— 结束判定 → 返回主循环(动画等待已由执行器/编排内建):终结与等待时长读
            # 注册表 op 类 terminal/terminal_wait 类属性,禁在本处私表。
            _op_cls = action_op_class_for(action)
            if _op_cls.terminal:
                return self._terminal_exit(action, key, _op_cls, _act_rr)
            # 动作逻辑态由动作 op 自上报独占直写,本环不再直写(再写即双记);假账由下一入口
            # heavy reconcile 以实读纠正逻辑态。帧代次:同 visit 续动作写 none(不重复触发方向刷新),
            # CwActionObs 写 full(触发方向重估;贵段有每 game-round 限频守卫,环内多次重观察不放大成本)。
            game_state_of(session).frame_class_prep = (
                'full' if isinstance(action, CwActionObsParam) else 'none')
            # 动作后 pending 弹窗登记非空 = 触发动作已落地、弹窗将现 → 确定性提前返回主循环
            # (两段式接住,不等重观察发现);终结动作上方已各自出口,不经此处。
            _pending_n = len(game_state_of(session).screen_changes.pending)
            if _pending_n:
                log.info('[cw][director] overlay 已登记 %d 项 → 交回外循环分发',
                         _pending_n)
                return self.round_success(
                    f'overlay 已登记 {_pending_n} 项,交回外循环分发', wait=0.8)

    def _handle_synthesis_overlay(self, match: CurrencyWarMatch
                                  ) -> OperationRoundResult | None:
        """合成确认浮层处置(决策动作 node 顶部,单一调用点;先于段3 三处置与段序号置位)。
        触发条件 = 本次访问观察 node 的识别结果为在场。不拿状态容器字段判触发:该字段留着上一帧的值,
        商店开着与读不准的帧上不写——上一帧在场时它就是一组旧坐标,拿字段判会按旧坐标再点一次。
        处置不是备战期动作:不动 cw4_segment_serial、不写续段 token;锁定态下段3 的锁定出战本次不执行,
        浮层收起后的下一访问照常走。访问内不设第二个调用点:决策环里的重观察不写该字段,访问中途出现的
        浮层由下一访问接住。连续未收起的出口:处置计数每执行一次 +1,进入时已达上限则不再点击、直接失败。
        Returns:
        ``None`` = 本次访问不是浮层帧,原路径继续;其余 = 结束本次访问的结果。
        """
        if self._synthesis_overlay_state != STATE_PRESENT:
            return None
        counters = getattr(strategy_state_of(match.session), 'cw4_counters', None)
        if not isinstance(counters, dict):
            # 计数载体缺席不静默:照「缺席即跳过」写的话计数永远不涨,下面的有界出口不存在。
            return self.round_fail(status='合成确认浮层处置计数载体缺席')
        clicked = counters.get(CW4_KEY_SYNTHESIS_OVERLAY_CLICK, 0)
        if clicked >= SYNTHESIS_OVERLAY_CLICK_MAX:
            log.error('[cw!][prep] 合成确认浮层连续 %d 次处置后仍在场 → '
                      'round_fail 交外循环失败连击链', clicked)
            return self.round_fail(
                status=f'合成确认浮层连续 {SYNTHESIS_OVERLAY_CLICK_MAX} '
                       f'次处置后仍在场')
        try:
            action = match.strategy.decide_synthesis_overlay()
        except Exception as e:  # noqa: BLE001  策略异常 = 本轮 fail(外循环 retry 链兜)
            log.warning(f'[cw!][director] decide_synthesis_overlay 异常: {e}')
            return self.round_fail(status=f'策略决策异常: {e}')
        if not isinstance(action, (CwActionSynthesisConfirmParam,
                                   CwActionSynthesisCancelParam)):
            log.warning(f'[cw!][director] 策略输出非合成浮层动作: '
                        f'{type(action).__name__}')
            return self.round_fail(status='策略输出非合成浮层动作(F3)')
        key = action_key(action)
        try:
            round_result = self._act_execute_default(action)
        except StopBrakeShortCircuit as e:
            # 停机刹车:停机标志已设、动作未发出 → 交回外循环(语义同决策环同名分支)
            log.info(f'[cw][director] 停机刹车({e}),动作未发出 → 交回外循环')
            return self.round_success(f'停机刹车({e}),动作未发出,交回外循环', wait=1.0)
        except Exception as e:  # noqa: BLE001  执行异常上抛 = 本轮 fail(同决策环)
            log.warning(f'[cw!][director] 执行异常 {key}: {e}')
            return self.round_fail(status=f'执行异常 {key}: {e}')
        # 点击已发出才计数:没发出的那几次各有自己的失败通道,不计进来——计进来会让上面
        # 的失败文案把「点击根本没发出去」说成「处置后仍在场」。
        counters[CW4_KEY_SYNTHESIS_OVERLAY_CLICK] = clicked + 1
        return self._terminal_exit(action, key, action_op_class_for(action),
                                   round_result)

    def _terminal_exit(self, action: CwAction, key: str,
                       op_cls: type[SrOperation],
                       round_result: OperationRoundResult | None
                       ) -> OperationRoundResult:
        """终结动作返回主循环:终结判定与等待时长读注册表 op 类 terminal/terminal_wait 类属性
        (消费点经注册表读类属性,禁私表)。round_result = 本拍动作 op 的 round 结果
        (执行器分派留档;出战链执行体无 op round 结果 = None):失败如实转 round_fail
        (访问仍结束、收尾照常,外环连败防线可数 → 有界;此前失败伪装成成功 = 终结口无界重进)。
        终结语义(访问结束)与成败语义(本拍动作发没发出)正交分层。
        调用契约 = 仅 op_cls.terminal 为真时进入;非终结动作到达 = 终结集与消费面失配,响亮暴露。
        """
        if round_result is not None and not round_result.is_success:
            return self.round_fail(
                f'{key} 终结动作未发出(终结口失败透传):'
                f'{round_result.status or ""}')
        if op_cls is CwActionStartBattleOp:
            # 出战发出即终结:单击完成即交回主循环战斗分支(单击事实经执行器 last_launch_ok 旁路)。
            return self.round_success('出战(交回外循环战斗分支)',
                                      wait=op_cls.terminal_wait)
        if op_cls is CwActionOpenShopOp:
            # 显式开店在本执行体内完成完整商店访问(开→访问→收店)后已回备战帧;
            # 仅访问失败路径以店开态返回主循环重新识别。
            return self.round_success(f'{key} ✓,交回外循环重识别',
                                      wait=op_cls.terminal_wait)
        if op_cls is CwActionOpenBoxOp:
            # 开箱即引入新事实(武装箱选择画面出现)→ 本访问返回主循环,
            # 外循环按武装箱选择画面分发选卡 op。
            return self.round_success(f'{key} ✓(交回:武装箱选择画面分发)',
                                      wait=op_cls.terminal_wait)
        if op_cls is CwActionOpenBookcardOp:
            # 弹专家邀请函 = 新事实 → 本访问交回,外循环按画面分发 CwScreenExpertInvite 选卡。
            return self.round_success(f'{key} ✓(交回:专家邀请函弹窗分发)',
                                      wait=op_cls.terminal_wait)
        if op_cls is CwActionSynthesisConfirmOp or op_cls is CwActionSynthesisCancelOp:
            # 合成确认浮层处置(观察 node 认到浮层 → 决策动作 node 顶部发出):浮层收起
            # 后的备战画面要全量重读,本访问交回主循环重新观察。
            return self.round_success('合成确认浮层已处理(交回外循环重观察)',
                                      wait=op_cls.terminal_wait)
        raise AssertionError(
            f'[cw][director] 非终结动作进入终结出口:{type(action).__name__}'
            '(终结集与消费面失配,响亮暴露)')

    def _act_execute_default(self, action: CwAction
                             ) -> OperationRoundResult | None:
        """现役点击链缺省执行体(决策循环执行位):CwActionOpenShopParam = 流程层商店编排(_open_shop_phase),
        其余 = 执行器机械执行。返回 = 本拍动作 op 的 round 结果(executor.last_round_result 透传):
        终结动作 = 终结口失败透传入参,非终结动作 = 决策环经 round_fail_if_action_op_failed 读它。
        出战链分支无本口 op round 结果(出战点击事实经 last_launch_ok 旁路消费)= None;开店编排分支 =
        开店动作 op 的失败 round 结果(开店已发出时,后面的商店访问级完成事实不是动作 op 的 round 结果)= None。"""
        if isinstance(action, CwActionStartBattleParam):
            # 出战意图执行 = 统一执行器(face=armed:部署原子序 → 席满守卫 → 出战点击链;
            # 执行器住 prep_actions)。
            from sr_od.application.currency_war.prep_actions import (
                launch_battle_unified,
            )
            _ok_lbu, _detail_lbu = launch_battle_unified(self, self.ctx,
                                                         face='armed')
            log.info(f'[cw][director] {action_key(action)} → {_detail_lbu}')
            if not _ok_lbu:
                # 出战未发出(席满腾位守卫/团队规模超限守卫/茶歇预告帧拦下)→ 失败如实转 round_fail:
                # 伪装成功交战斗分支会让外循环无界白等(战斗窗等不到)。
                return self.round_fail(
                    f'{action_key(action)} 终结动作未发出(出战发出链失败'
                    f'透传):{_detail_lbu}', wait=1.0)
            return None
        if isinstance(action, CwActionOpenShopParam):
            # 开店 = 唯一普通形态:受限会话进出店也走本路径,访问内消费由策略侧自限。
            open_result, detail = self._open_shop_phase()
            log.info(f'[cw][director] {action_key(action)} → {detail}')
            return open_result
        self._executor.execute(action)
        _detail = getattr(self._executor, 'last_detail', '')
        log.info(f'[cw][director] {action_key(action)} → {_detail}')
        return getattr(self._executor, 'last_round_result', None)

    def _delegate_plane_intel_if_needed(self, session: StrategySession
                                        ) -> OperationRoundResult | None:
        """接管补采委派:编排(门/开关详情屏/委派实采/真值落状态容器)全在 CwEntryPlaneIntel,本方法只判触发与透传。
        触发谓词两支取或:① gs.plane_bosses 空(本局尚无位面序真值;重复委派由编排的真值跳过门兜住,
        委派失败交外循环失败链,无自带计数/放弃分支);② enemy_affixes ∈ gs.logic_rand_fields()(词缀随机态:
        策略器消费前必须先去位面详情补观察转正)。「节点条可读」守卫 = 半开帧(过场/overlay)时读法经
        sim_or_live_node_sequence 改道:sim 自状态副本直答——裸 CV 读恒 None 会把本守卫封死成
        「随机态永远等不到可读帧」的活锁。第一支命中遇不可读帧 = return None(等下轮免费重判,不烧失败链);
        仅第二支命中遇不可读帧 = 封死(round_wait 非重试等待,不烧重试预算防自旋;静默放行会让决策消费
        未转正的随机态值)。委派结果透传:成功 = round_success 返回主循环重新识别;失败 = round_fail 走外循环失败链。
        """
        _gs = gs_of_ctx(getattr(self, 'ctx', None), session)
        _boss_missing = not _gs.plane_bosses.value
        _affix_rand = 'enemy_affixes' in _gs.logic_rand_fields()
        if not _boss_missing and not _affix_rand:
            return None
        _tk_slots = None
        with contextlib.suppress(Exception):
            _tk_slots = cw_sim_ports.sim_or_live_node_sequence(
                lambda: read_node_sequence(self.ctx, self.last_screenshot))
        if _tk_slots is None:
            if _boss_missing:
                return None   # 第一支(接管局 boss 面)半开帧:现役等下轮免费重判
            # 仅词缀随机态支命中 ∧ 半开帧 → 封死:决策延后一拍,等待后本 node 免费重判
            # (随机态值转正前零决策消费)。
            log.info('[cw][director] 敌人词缀随机态 ∧ 半开帧(节点条不可读)'
                     '→ 封死决策延后一拍')
            return self.round_wait(
                status='词缀随机态待补观察转正,节点条不可读(半开帧),'
                       '决策延后一拍', wait=1.0)
        if _boss_missing:
            log.info('[cw][director] 新局 boss/词缀无实采真值 → 委派 '
                     'CwEntryPlaneIntel(接管编排)')
        else:
            log.info('[cw][director] 敌人词缀随机态 → 委派 CwEntryPlaneIntel'
                     '(位面详情补观察转正)')
        from sr_od.application.currency_war.operations.cw_entry.cw_entry_plane_intel import (
            CwEntryPlaneIntel,
        )
        return self.round_by_op_result(
            CwEntryPlaneIntel(self.ctx).execute(),
            status='接管补采委派,交回外循环重识别')

    def _clear_entry_overlays(self) -> None:
        """环入口清场前置段(规范入口序列「先清场、再识别、后动作」):逐屏探 ENTRY_OVERLAY_CLOSE 里可一键
        关闭的 overlay(识别标志判定走现有 screen 体系),命中即点其关闭按钮,拿干净备战画面再进全量识别
        ——识别与 overlay 状态交织是死读与冲突噪声的共同根。只收无决策语义的弹窗;投资环境/策略等交互
        overlay 有专属 handler,关闭即丢决策内容,不进注册表,仍走 event_overlay bail 交外环消化路径。
        fail-open:截图/识别/点击任一异常静默返回(外循环重判兜底)。"""
        from one_dragon.base.screen import screen_utils
        for _ in range(ENTRY_OVERLAY_CLEAR_ROUNDS):
            try:
                frame = self.screenshot()
            except Exception:   # noqa: BLE001  离线契约
                return
            _hit = None
            for _name in ENTRY_OVERLAY_CLOSE:
                try:
                    if screen_utils.get_match_screen_name(
                            ctx=self.ctx, screen=frame,
                            screen_name_list=[_name],
                            crop_first=False) is not None:
                        _hit = _name
                        break
                except Exception:   # noqa: BLE001  离线契约
                    return
            if _hit is None:
                return
            _area = ENTRY_OVERLAY_CLOSE[_hit]
            log.info(f'[cw][director] P0 清场:{_hit} 在场 → 点 {_area}')
            try:
                self.round_by_find_and_click_area(
                    frame, _hit, _area, success_wait=0.5)
            except Exception:   # noqa: BLE001  离线契约
                return
            time.sleep(ENTRY_OVERLAY_SETTLE_S)

    def _try_collapse_open_shop(self) -> bool:
        """环入口遇开商店稳定态(战斗胜利后新回合游戏可能自动开)→ 收起返回 True;非开态(真特效/overlay)返回 False。
        主防线在外循环 0n 分支(按「货币战争-备战-开商店」屏名路由,商店态禁部署/出战调度),本守卫为
        纵深防御二层(0n 分支漏收帧或入口绕过路由时兜底)。唯一调用方 = 观察 node 环入口,开商店收起探针
        仅此一探(自动开商店晚于本探的帧交外循环 0n 路由兜住)。HP/gold 读取语义要求关态。
        离线契约:探测/点击异常 → False(放行,不让离线 mock 测试炸掉)。
        """
        try:
            _sc = self.screenshot()
            if not self.at_screen(_sc, SHOP_SCREEN_NAME):
                return False
            log.info('[cw][director] 环入口开商店态(合法态非特效)→ 收起')
            self.round_by_find_and_click_area(
                _sc, SHOP_SCREEN_NAME, '按钮-收起', success_wait=1.0)
            return True
        except Exception:   # noqa: BLE001  离线契约
            return False

    # ===== 流程层商店编排(整段买牌解体的承接)=====

    def _open_shop_phase(self) -> tuple[OperationRoundResult | None, str]:
        """CwActionOpenShopParam 动作的流程层编排:开店动作 op CwActionOpenShopOp(发出即职责完成,
        面板开没开归下一帧观察侧对账)→ visit_open_shop(商店访问编排)。面板已开的判定不在开店动作 op 里:
        外循环按开商店画面的识别标志直接进商店访问,不走本段。商店访问失败路径不收店
        (店留着交上层/外环重新识别)。
        Returns:
        (开店动作 op 交回的失败 round 结果, 摘要)。开店动作 op 失败 → 第一项 = 它的 round 结果,调用方经终结出口
        把它转成失败、结束本次访问(店没开就没有后面的访问);开店已发出 → 第一项 = None(之后的商店访问成败
        不是动作 op 的 round 结果,访问失败时店开着交回外循环重新识别)。
        """
        match = self._match()
        if match is None:
            return None, '无 cw_match(对局未初始化)'
        result = CwActionOpenShopOp(self.ctx, CwActionOpenShopParam()).run()
        if not result.is_success:
            return result, result.status or ''
        return None, self.visit_open_shop()[1]

    def visit_open_shop(self) -> tuple[bool, str]:
        """店已开态的商店访问编排(外循环 0n 分支入口):入口观察现读当前牌面重建期望态 → 策略器逐动作决策
        (买/卖/升/刷)→ CwActionCloseShopParam 终结收店返回主循环(收店点击由商店画面 op 执行体承担)。
        不调开店动作 op——店已开由外循环按开商店画面的识别标志判定确认,直接跳过开店动作;「收不收」由
        策略器基于期望态决定(CwActionCloseShopParam = 商店画面 op 的一等终结动作),路由层不硬编码收起
        (访问内 hp 决策消费统一经 decision_hp 状态容器读口,显式开店路径与 0n 路径同源)。
        本方法 = 商店画面 op 驱动的唯一编排点(显式开店路径与 0n 转交路径共用):构造 CwScreenShop 直驱
        节点函数,不经框架 execute 循环(轮间零截图)。失败判定 = 轮结果 is_success;执行账 = op.ledger.total_*。
        失败路径不收店(店留着交上层重新识别,同 _open_shop_phase)。
        """
        match = self._match()
        if match is None:
            return False, '无 cw_match(对局未初始化)'
        from one_dragon.base.operation.operation_round_result import (
            OperationRoundResultEnum,
        )
        from sr_od.application.currency_war.operations.cw_screen.cw_screen_shop import (
            CwScreenShop,
        )
        _visit_op = CwScreenShop(self.ctx)
        _rr = _visit_op.observe()
        if not _rr.is_success:
            return False, f'商店访问未完成({_rr.status})'
        while True:
            _rr = _visit_op.act()
            if _rr.result == OperationRoundResultEnum.SUCCESS:
                _led = _visit_op.ledger
                return True, (f'商店访问完成 买{_led.total_buy}张 '
                              f'经验{_led.total_xp_buy}击 '
                              f'刷{_led.total_refresh}次 '
                              f'卖{_led.total_sell}张')
            if _rr.result == OperationRoundResultEnum.WAIT:
                continue   # 非终结动作:round_wait 续循环(帧不消费)
            return False, f'商店访问未完成({_rr.status})'
