"""货币战争 茶歇对话 op(1+N 特殊流程多 node;迭代 2026-11-20-cw-p0-chain
design §2.2)。

这个画面是幕后茶歇节点里点「聊一聊」以后进入的对话——茶歇流程的一步。
茶歇对话屏 = 伙伴立卡 + 对话气泡 + 右下箭头(多例事件共用同一布局,
公共锚 = 箭头模板;伙伴名随局可变不可作 mark)。本 op 完成「对话推进
循环 → 分诊 →(偶发)对话选项卡两段式」,做完切屏落点随事件而异
(备战 / 茶歇页 / 新对话段),交回主循环重判。

形态(观察 + 对话推进 + 分诊 + 两段式 = 1+N 特殊流程多 node,
screen-op.md §1「同画面子态的 node 归属」——推进/两段式为互斥子态
各一 node):

- 观察 node = 入口门(标识-对话箭头模板,miss = round_fail 交回主循环)
  + 调底层函数 ``observe_adventure_dialog_screen`` 一次(``analyze_screen``
  在茶歇对话画面上写状态的入口调的也是它,识别单一源;读法住
  ``obs/cw_adventure_dialog_obs``:箭头在场 = 对话页,读伙伴名)——伙伴名
  经 ``report_screen_adventure_dialog_obs`` 写进状态容器(读不到跳写)。
- 对话推进 node = 点箭头 + until_not 箭头消失(对话尽判效锚;点空白
  无效——玩家卡明示只点箭头),循环有界 DIALOG_MAX(失败治理出口:
  对话不收敛/箭头反复复现 = 失败态,非健康推进截断)。
- 分诊 node = 箭头 miss 后四出口(备战标志 = 茶歇对话完成;茶歇标题 = 交回
  主循环派茶歇 op——触发链由主循环分发自然衔接,op 内不跳转;选项卡 =
  两段式;箭头复现 = 回推进)+ 全 miss round_wait 等过渡帧自愈
  (连续 miss 超限 = 失败治理出口)。卡选项和箭头在不在都取自同一次
  底层函数调用(选项卡页 = 箭头不在场才读选项卡,读法模块的子态规则)。
- 两段式 node = 重入顶部先查生效判据(选项卡消失 ∨ 箭头复现 = 生效交回
  主循环——防陈帧误点:round_wait 重跑整个节点函数,字面序会先跑本段
  识别读陈帧、再按陈坐标误点底层画面真实控件)→ 同一次调用的读数
  即本段识别〔读屏例外③〕(卡选项已随底层函数写进状态容器)→ 固定规则
  决策(复用 cw_screen_tea_break.pick_option_idx,R2/R2b 排除必要——
  教学局样本含 HP 降到 1 负面卡与「返回」退出卡)→ 点卡(零参读坐标)→
  卡上确认钮出现 = 选中生效 → 点卡上确认(执行期现读:确认钮 y 随选中卡
  浮动,非固定控件不建常量)→ round_wait 重入查生效。

上报段(全在底层函数里):伙伴名写 ``adventure_partner_name``、卡选项写
``adventure_card_opts``/``adventure_card_opts_xy``(同门同帧同序等长,
读缺跳写);决策与点击按 idx 零参读 game state,op 内零观察数据副本
(白话禁令)。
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

#: 分诊出口识别锚(跨档:备战标志 / 茶歇标题)。
A_PREP_BACK: str = '备战标识-购买经验'
A_TEA_TITLE: str = '标识-茶歇标题'

#: 状态词(分诊 → 推进/两段式的路由键;两处消费逐字同源,常量化防漂移)。
STATUS_ADVANCE: str = '箭头复现,回对话推进'
STATUS_CARD: str = '对话选项卡在场,进两段式'


class CwScreenAdventureDialog(CwOperation):
    """茶歇对话:点箭头推进对话 → 分诊 → 对话选项卡两段式(若在)→ 交回主循环。
    起点:货币战争-茶歇对话(对话页);终点:对话完成(落点随事件而异,
    交回主循环重判)。

    :param ctx: 框架上下文(MCP 反射协议字段)。
    """
    # 对话推进页数帽(失败治理出口:现役样本对话均短,超限 = 对话不收敛/
    # 箭头反复复现的失败态,交外环响亮暴露;design §2.2 上限性质裁定)。
    DIALOG_MAX: ClassVar[int] = 20
    # 分诊全 miss(过渡帧)连续容忍上限,超限 = 失败治理出口交外环。
    TRIAGE_MISS_MAX: ClassVar[int] = 5
    # 两段式进入次数帽(首发 1 + 重试 3;含确认被吞/拖卡未生效形态,
    # CwScreenPartner CONFIRM_REJECT_MAX 同族有界防线)。
    CARD_ATTEMPT_MAX: ClassVar[int] = 4

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-茶歇对话')
        # 对话推进页数计数(advance 每次进入 +1;失败治理出口,见 DIALOG_MAX)。
        self._dialog_steps: int = 0
        # 分诊全 miss 连续计数(triage 自环重入累计;命中任一出口即复位语义
        # ——节点直接离开自环,计数随实例废弃)。
        self._triage_misses: int = 0
        # 两段式进入计数(首发 + 重试;CARD_ATTEMPT_MAX 有界)。
        self._card_attempts: int = 0

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门(箭头模板)+ 调底层函数一次(对话页:读伙伴名、写状态容器)→ 对话推进。

        门 miss = round_fail 交回主循环重判(选项卡页无箭头不命中本档,
        主循环身份分发自然不进本 op——分诊的卡出口只经推进后到达)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, _SCREEN, A_ARROW).is_success:
            return self.round_fail('非茶歇对话屏(箭头锚未命中)')
        observe_adventure_dialog_screen(self.ctx, screen, session=self._session())
        return self.round_success('对话页入口,交对话推进', wait=0)

    @node_from(from_name='观察')
    @node_from(from_name='分诊', status=STATUS_ADVANCE)
    @operation_node(name='对话推进', node_max_retry_times=10)
    def advance(self) -> OperationRoundResult:
        """点箭头推进一页;until_not 箭头消失 = 对话尽判效锚。

        翻页后新页箭头复现 = until 不满足再点(每成功轮推一页);最后一页
        点完箭头不再出现 = 成功交分诊。页数帽 = 失败治理出口(DIALOG_MAX)。"""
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

    @node_from(from_name='对话推进')
    @operation_node(name='分诊', node_max_retry_times=10)
    def triage(self) -> OperationRoundResult:
        """箭头 miss 后四出口 + 全 miss 过渡帧自愈(design §2.2 分诊节点):
        备战标志 = 对话完成;茶歇标题 = 交回主循环(下帧派茶歇 op,op 内
        不跳转);选项卡 = 两段式;箭头复现 = 回推进;全 miss = round_wait
        原样重跑本节点(过渡帧自愈),连续超限 = 失败治理出口。
        本 node 只建两条精确 status 边(选项卡/箭头复现)——对话完成/茶歇
        交回两出口 = 带自定义 status 的 SUCCESS 无精确边命中,op 以该
        状态成功结束交回主循环(建兜底自环边会让 SUCCESS 回本节点无限
        循环)。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, '货币战争-备战', A_PREP_BACK,
                                   crop_first=False).is_success:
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
        """对话选项卡两段式:点卡选中 → 点卡上确认执行。

        重入顶部先查生效判据(选项卡消失 ∨ 箭头复现 = 生效交回主循环)
        ——round_wait 重跑整个节点函数,不按节点体清单字面序实现(字面序
        会在成功路径上先跑本段识别读陈帧、再按陈坐标误点底层画面真实
        控件,design §2.2 重入次序定稿申报)。未生效 = 进入计数 +1(超限
        fail 交外环)→ 同一次底层函数调用的读数就是本段识别〔例外③〕
        (卡选项已随它写进状态容器)→ 零参读决策产 idx → 点卡 → 卡上确认钮
        在场 = 选中生效 → 现读确认钮中心点执行 → round_wait 原样重跑查生效;
        确认钮未在场 = 选中未生效,round_wait 重入重走整链(gs 未变 idx
        恒定,重点同卡幂等)。本 node 无出边(生效 success 即访问终态交回
        主循环——带 status 的 SUCCESS 走自环兜底边 = 无限循环,故生效重查
        只用 round_wait 不建自环边)。"""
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
