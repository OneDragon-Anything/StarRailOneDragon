"""货币战争 茶歇对话 op:幕后茶歇节点点「聊一聊」进入的对话屏(伙伴立卡 + 对话气泡;
伙伴名随局可变不可作 mark)。一个视觉画面两套画面档:对话页(箭头锚,cw_adventure_dialog)
与选项步(玩家头像∧选项返回锚,cw_adventure_dialog_options,选项卡/卡上确认两态)。
完成「对话推进 → 分诊 →(偶发)选项卡两段式」,落点随事件而异,交回主循环重判。
观察 node 调底层函数 observe_adventure_dialog_screen 一次(analyze_screen 入口同调,识别单一源);
对话推进 = 点箭头 + until_not 箭头消失(点空白无效,玩家卡明示只点箭头),有界 DIALOG_MAX。
分诊:回备战/见茶歇标题 = 完成、交回主循环;选项卡 = 两段式(决策复用 pick_option_idx,
确认钮 y 随选中卡浮动、执行期现读);箭头复现 = 回推进。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_from_ctx,
)
from sr_od.application.currency_war.obs.cw_adventure_dialog_obs import (
    A_ARROW,
    A_CARD_CONFIRM,
    read_card_confirm_point,
)
from sr_od.application.currency_war.obs.cw_adventure_dialog_obs import (
    ADVENTURE_DIALOG_OPTIONS_SCREEN as _OPTIONS_SCREEN,
)
from sr_od.application.currency_war.obs.cw_adventure_dialog_obs import (
    ADVENTURE_DIALOG_SCREEN as _SCREEN,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_adventure_dialog_observer import (
    observe_adventure_dialog_screen,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_tea_break import (
    pick_option_idx,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 分诊出口识别锚:茶歇标题(回备战出口走框架画面判定,不另认区域)。
A_TEA_TITLE: str = '标识-茶歇标题'

#: 状态词(观察/分诊 → 推进/两段式的路由键;两处消费逐字同源,常量化防漂移)。
STATUS_OPTIONS_ENTRY: str = '选项页入口,交分诊'
STATUS_ADVANCE: str = '箭头复现,回对话推进'
STATUS_CARD: str = '对话选项卡在场,进两段式'


class CwScreenAdventureDialog(CwOperation):
    """茶歇对话:点箭头推进对话 → 分诊 → 对话选项卡两段式(若在)→ 交回主循环。
    起点:货币战争-茶歇对话(对话页)/货币战争-茶歇对话-选项(选项页,双入口按锚分流);
    终点:对话完成(落点随事件而异,交回主循环重判)。

    :param ctx: 框架上下文(MCP 反射协议字段)。
    """
    # 对话推进页数帽:超限 = 对话不收敛/箭头反复复现的失败态,交外环响亮暴露。
    DIALOG_MAX: ClassVar[int] = 20
    # 分诊全 miss(过渡帧)连续容忍上限,超限 = 失败治理出口交外环。
    TRIAGE_MISS_MAX: ClassVar[int] = 5
    # 两段式进入次数帽(首发 + 重试):含确认被吞/拖卡未生效形态。
    CARD_ATTEMPT_MAX: ClassVar[int] = 4

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-茶歇对话')
        # 对话推进页数计数(advance 每次进入 +1;失败治理出口,见 DIALOG_MAX)。
        self._dialog_steps: int = 0
        # 分诊全 miss 连续计数(triage 自环重入累计;离开自环即随实例废弃,不显式清零)。
        self._triage_misses: int = 0
        # 两段式进入计数(首发 + 重试;CARD_ATTEMPT_MAX 有界)。
        self._card_attempts: int = 0

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门(对话页箭头锚 ∨ 选项步档框架画面判定)+ 调底层函数一次(读伙伴名/选项卡,写状态容器)
        → 按锚分流:箭头在场 = 对话页交推进;选项档锚全中 = 选项页交分诊(分诊的卡出口接两段式)。
        门 miss = round_fail 交回主循环重判。"""
        screen = self.last_screenshot
        if self.round_by_find_area(
                screen, _SCREEN, A_ARROW).is_success:
            observe_adventure_dialog_screen(self.ctx, screen, session=self._session())
            return self.round_success('对话页入口,交对话推进', wait=0)
        if self.at_screen(screen, _OPTIONS_SCREEN):
            observe_adventure_dialog_screen(self.ctx, screen, session=self._session())
            return self.round_success(STATUS_OPTIONS_ENTRY, wait=0)
        return self.round_fail('非茶歇对话屏(箭头/选项档锚均未命中)')

    @node_from(from_name='观察')
    @node_from(from_name='分诊', status=STATUS_ADVANCE)
    @operation_node(name='对话推进', node_max_retry_times=10)
    def advance(self) -> OperationRoundResult:
        """点箭头推进一页;until_not 箭头消失 = 对话尽判效锚(新页箭头复现 = 再点,每成功轮推一页;
        最后一页点完箭头不再出现 = 交分诊)。页数帽 DIALOG_MAX = 失败治理出口。"""
        self._dialog_steps += 1
        if self._dialog_steps > CwScreenAdventureDialog.DIALOG_MAX:
            return self.round_fail(
                f'对话推进超限(>{CwScreenAdventureDialog.DIALOG_MAX}页,'
                f'箭头反复复现交外环)')
        rr = self.round_by_find_and_click_area(
            self.last_screenshot, _SCREEN, A_ARROW,
            until_not_find_all=[(_SCREEN, A_ARROW)],
            success_wait=1.0, retry_wait=0.8)
        if rr.is_success:
            return self.round_success('箭头已消失(对话尽),交分诊', wait=0.5)
        return rr

    @node_from(from_name='观察', status=STATUS_OPTIONS_ENTRY)
    @node_from(from_name='对话推进')
    @operation_node(name='分诊', node_max_retry_times=10)
    def triage(self) -> OperationRoundResult:
        """推进尽/选项页入口共用分诊:四出口 + 全 miss 过渡帧自愈(round_wait 重跑,连续超限 = 失败治理出口):
        回备战家族画面 = 对话完成;茶歇标题 = 交回主循环(op 内不跳转);选项卡 = 两段式;箭头复现 = 回推进。
        只建两条精确 status 边——对话完成/茶歇出口是带自定义 status 的 SUCCESS,建兜底自环边会让它回本节点无限循环。"""
        screen = self.last_screenshot
        if self.current_prep_screen(screen) is not None:
            return self.round_success('茶歇对话完成,已回备战(交回主循环)', wait=0.5)
        if self.round_by_find_area(screen, '货币战争-幕后茶歇', A_TEA_TITLE,
                                   crop_first=False).is_success:
            return self.round_success('茶歇对话完成,切茶歇页(交回主循环派茶歇 op)',
                                      wait=0.5)
        result = observe_adventure_dialog_screen(self.ctx, screen, session=self._session())
        if result.reading.card_options:
            return self.round_success(STATUS_CARD, wait=0)
        if result.reading.arrow_on_screen:
            return self.round_success(STATUS_ADVANCE, wait=0)
        self._triage_misses += 1
        if self._triage_misses > CwScreenAdventureDialog.TRIAGE_MISS_MAX:
            return self.round_fail(
                f'分诊连续全 miss(>{CwScreenAdventureDialog.TRIAGE_MISS_MAX}帧'
                f',过渡帧不收敛交外环)')
        return self.round_wait('分诊全 miss(过渡帧),等下一帧重跑', wait=0.8)

    @node_from(from_name='分诊', status=STATUS_CARD)
    @operation_node(name='两段式', node_max_retry_times=10)
    def card_phase(self) -> OperationRoundResult:
        """对话选项卡两段式:点卡选中 → 点卡上确认执行。重入顶部先查生效判据(卡消失 ∨ 箭头复现 = 交回主循环)
        ——round_wait 重跑整个节点函数,生效查询必须放顶部(按节点体字面序会先读陈帧、按陈坐标误点);未生效计数 +1 超限 fail。
        本 node 无出边(生效 success 即访问终态;带 status 的 SUCCESS 走自环兜底边 = 无限循环,故只用 round_wait)。"""
        screen = self.last_screenshot
        result = observe_adventure_dialog_screen(self.ctx, screen, session=self._session())
        card_gone = not result.reading.card_options
        arrow_back = result.reading.arrow_on_screen
        if card_gone or arrow_back:
            return self.round_success('两段式生效(卡消失/箭头复现),交回主循环',
                                      wait=0.5)
        self._card_attempts += 1
        if self._card_attempts > CwScreenAdventureDialog.CARD_ATTEMPT_MAX:
            return self.round_fail(
                f'两段式超限(>{CwScreenAdventureDialog.CARD_ATTEMPT_MAX}次进入'
                f',卡未消失交外环)')
        units = result.reading.card_options
        if not units:
            return self.round_fail('两段式卡选项读缺(交外环)')
        opts = self._gs_opts()
        idx = pick_option_idx(opts)
        if idx is None:
            return self.round_fail(f'卡选择无合规项(opts={opts!r})')
        pt = self._gs_point(idx, len(opts))
        self.ctx.controller.mouse_move(pt)
        self.ctx.controller.click(pt)
        log.info('[cw-adventure] 点卡 idx=%s %s @%s', idx, opts[idx], pt)
        selected = self.round_by_find_area(
            self.screenshot(), _SCREEN, A_CARD_CONFIRM, success_wait=0.8)
        if not selected.is_success:
            return self.round_wait('点卡未生效(卡上确认钮未现),重入重走',
                                   wait=1.0)
        confirm_pt = read_card_confirm_point(self.ctx, self.screenshot())
        if confirm_pt is None:
            return self.round_wait('卡上确认钮现读失败,重入重走', wait=1.0)
        self.ctx.controller.mouse_move(confirm_pt)
        self.ctx.controller.click(confirm_pt)
        return self.round_wait('卡上确认已发,重入查生效判据', wait=1.2)

    def _gs_opts(self) -> list[str]:
        """game state 卡选项文本零参读(缺席 = 空表,决策产出 None 显式失败)。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return []
        return list(gs.adventure_card_opts.value or [])

    def _gs_point(self, idx: int, opts_len: int) -> Point:
        """game state 卡坐标伴随域按 idx 取点(守卫断言禁钳位,
        机制同 cw_screen_tea_break._gs_point)。"""
        gs = game_state_from_ctx(self.ctx)
        pts = list(gs.adventure_card_opts_xy.value or []) \
            if gs is not None else []
        if len(pts) != opts_len or not (0 <= idx < len(pts)):
            raise AssertionError(
                f'[cw-adventure] 坐标伴随域失配(禁钳位): idx={idx} '
                f'len(xy)={len(pts)} len(opts)={opts_len}')
        x, y = pts[idx]
        return Point(int(x), int(y))
