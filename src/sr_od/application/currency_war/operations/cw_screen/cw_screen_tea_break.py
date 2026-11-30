"""货币战争 幕后茶歇交互 op(免战节点奖励交互;迭代 2026-11-20-cw-p0-chain
design §2.1)。

幕后茶歇页两态:首页双卡态(选交互入口卡)与分支选项态(交互内容三选一 +
展开确认)。本 op 按固定规则完成「选卡 → 确认」全链,做完画面已切茶歇
奖励页(判效锚保证),交回主循环(下帧派茶歇奖励 op)。

形态(1+N 无策略段,screen-op.md 通则——处理方式全固定):观察 node =
入口门(标识-茶歇标题)+ 调底层函数 ``observe_tea_break_screen`` 一次
(画面观察器调的同一个函数,识别单一源;读法住 ``obs/cw_tea_break_obs``:
标题词面态判别〔首页标题「幕后茶歇」/ 分支标题「享用茶歇」,text=茶歇为
两态共字建档锚故用词面细分〕+ 选项一次读〔分支态 = 选项卡带 y 聚合;
首页态 = 双卡带 x 聚合〕→ report 落 ``tea_break_opts``/``tea_break_opts_xy``,
有对局上下文就写;读缺那一帧不写、观察 node round_fail)→ obs 即弃零副本
(决策与点击一律按 idx 零参读 game state——白话禁令「画面 op 禁止保存
观察数据」)。首页交互 node = 首页前置段(点回血卡按钮进分支态;出边回
观察重判态,循环有界)。分支选卡 node = 固定规则决策(R1 回血优先 /
R2 负面 HP 词面排除 / R2b 返回类排除 / R3 取首)→ 点选 → 确认钮在场
= 选中生效 → 点确认 until 奖励页标题;确认钮未在场 = 点击未生效脉冲
重试 ≤3(CwScreenPartner CONFIRM_REJECT_MAX 形态);点确认连等封顶
≤3(OPEN_CLICK_MAX 同款——until 点击恒成功锚恒不出现 = 框架
round_wait 无界,节点自设连等封顶,超限 fail 交外环)。

触发链声明:茶歇对话 → 茶歇由主循环分发自然衔接,本 op 不感知上游;
茶歇 → 奖励页同理由判效锚 + 主循环下帧分发衔接,op 内不跳转。
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_from_ctx,
)
from sr_od.application.currency_war.obs.cw_tea_break_obs import (
    A_CONFIRM,
    A_TITLE,
    KIND_HOME,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_tea_break_observer import (
    observe_tea_break_screen,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )

#: 状态词(观察 → 两处置 node 的路由键;两处消费逐字同源,常量化防漂移,
#: 机制同 CwScreenPrep.SELECT_HERO_SUBSTATE_STATUS)。
STATUS_BRANCH: str = '分支态选项在场,直达分支选卡'
STATUS_HOME: str = '首页双卡态,直达首页交互'


def pick_option_idx(options: list[str]) -> int | None:
    """茶歇/茶歇对话选项固定规则(R1/R2/R2b/R3;单一源住本模块,CwScreenAdventureDialog
    卡选择决策复用同函数——两屏规则同文申报于迭代 design §2.1/§2.2)。

    - R1:文本含「回复」∧「生命」的选项优先(摇茶 +20 即时入账实证);
    - R2:含负面 HP 词面的排除——「降低」/「降到」/「失去」或「−N HP」
      「-N HP」形(智慧果咖啡 −10HP、螺丝钉 −4HP 实录);
    - R2b:含「返回」的退出选项排除(点它 = 放弃交互);
    - R3:其余取第一个未排除项;全排除/空 = None(调用方显式失败,禁盲选)。

    只产「点哪个」(idx),不预判数值(判效靠锚)。
    """
    if not options:
        return None
    hp_negative = re.compile(r'[−-]\s*\d+\s*HP')

    def _excluded(text: str) -> bool:
        if '返回' in text:
            return True
        return ('降低' in text or '降到' in text or '失去' in text
                or hp_negative.search(text) is not None)

    candidates = [i for i, t in enumerate(options) if not _excluded(t)]
    if not candidates:
        return None
    for i in candidates:
        if '回复' in options[i] and '生命' in options[i]:
            return i
    return candidates[0]


class CwScreenTeaBreak(CwOperation):
    """幕后茶歇交互:态判别 → 首页选卡(前置段)→ 分支选卡 → 确认 → 切奖励页。
    起点:货币战争-幕后茶歇(首页双卡态或分支选项态);终点:已确认交互,
    画面切货币战争-茶歇奖励(交回主循环)。

    :param ctx: 框架上下文(MCP 反射协议字段)。
    """
    # 识别侧的 area 名、聚合阈值、按钮词面集住 obs/cw_tea_break_obs(识别单一源;
    # 本 op 只留动作侧用的 area 名与动作计数上限)。
    # 确认钮未在场(点击未生效)脉冲上限(CwScreenPartner CONFIRM_REJECT_MAX
    # 形态;取值 < 节点预算,先于预算耗尽给出精确失败原因)。
    CONFIRM_REJECT_MAX: ClassVar[int] = 3
    # 确认连等封顶(点确认 until 等待在框架里是 round_wait 无界——
    # 点击恒成功锚恒不出现时框架不设限,节点自设连等封顶,同款 =
    # CwScreenTeaBreakReward.OPEN_CLICK_MAX;超限 = 奖励页锚恒不出现
    # 形态,fail 交外环)。
    CONFIRM_WAIT_MAX: ClassVar[int] = 3

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-幕后茶歇')
        # 确认未生效脉冲计数(分支选卡 node 自环重入 +1,超限 fail;
        # 实例级,单 op 生命周期)。
        self._confirm_pulses: int = 0
        # 确认连等计数(select_option until 失败分支每轮 +1,超限 fail;
        # 封顶语义见 CONFIRM_WAIT_MAX;实例级,单 op 生命周期)。
        self._confirm_waits: int = 0
        # 确认已发标志(落地复查顶部消费,见 select_option docstring;
        # partner _confirm_pending 同款形态)。
        self._confirm_sent: bool = False
        # 首页点击计数(首页交互 node 每次进入 +1,超限 fail 交外环——
        # 点了进不了分支态 = 按钮未生效形态,禁无界循环)。
        self._home_pulses: int = 0

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @node_from(from_name='首页交互')
    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门 + 调底层函数一次(认一遍 + 上报)→ 态路由。

        门 miss = round_fail 交回主循环重判(CwScreenPartner 观察段先例)。
        门后调 ``observe_tea_break_screen``(画面观察器调的同一个函数):标题词面
        判态 → 按态读选项 → ``report_screen_tea_break_obs`` 落状态容器
        ``tea_break_opts`` / ``tea_break_opts_xy``;有对局上下文就写,局外不写。
        标题读缺 / 选项读缺 = 底层函数这一帧什么都不写,本节点 round_fail
        (禁盲点)。首页交互 node 点完经兜底边回本 node 重判态(点完进没进
        分支态由下一帧观察裁决)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, '货币战争-幕后茶歇', A_TITLE).is_success:
            return self.round_fail('非幕后茶歇屏')
        result = observe_tea_break_screen(self.ctx, screen, session=self._session())
        if result.title_unread:
            return self.round_fail('茶歇标题词面读缺(态判别失败,交回主循环)')
        if result.options_unread:
            state = '首页' if result.reading.kind == KIND_HOME else '分支态'
            return self.round_fail(f'{state}选项读缺(交回主循环重判)')
        return self.round_success(
            STATUS_HOME if result.reading.kind == KIND_HOME else STATUS_BRANCH, wait=0)

    @node_from(from_name='观察', status=STATUS_HOME)
    @operation_node(name='首页交互')
    def enter_branch(self) -> OperationRoundResult:
        """首页前置段:固定规则选卡(R1/R2/R2b/R3 复用 pick_option_idx,
        消费 ``tea_break_opts`` 零参读产 idx)→ 点该卡按钮
        (``tea_break_opts_xy[idx]``,首页态上报的点击框 = 按钮框)→
        success 经兜底边回观察重判态(round_wait 会原样重跑本节点,
        永远回不了观察——回判态必须走边);点完进没进分支态由下一帧
        观察裁决,本 node 无陈帧误点面;超限 fail 交外环。"""
        self._home_pulses += 1
        if self._home_pulses > CwScreenTeaBreak.CONFIRM_REJECT_MAX:
            return self.round_fail(
                f'首页选卡连点超限(>{CwScreenTeaBreak.CONFIRM_REJECT_MAX}轮,'
                f'按钮未生效交外环)')
        opts = self._gs_opts()
        idx = pick_option_idx(opts)
        if idx is None:
            return self.round_fail(f'首页选卡无合规项(opts={opts!r})')
        pt = self._gs_point(idx, len(opts))
        log.info('[cw-tea] 首页选卡 idx=%s %s → 点按钮 %s',
                 idx, opts[idx], pt)
        self.ctx.controller.mouse_move(pt)   # 防吞点击(动态坐标点击链统一先 mouse_move 再 click)
        self.ctx.controller.click(pt)
        return self.round_success('首页选卡已点,回观察重判态', wait=1.2)

    @node_from(from_name='观察', status=STATUS_BRANCH)
    @operation_node(name='分支选卡', node_max_retry_times=10)
    def select_option(self) -> OperationRoundResult:
        """分支态选卡 → 确认链:零参读决策产 idx → 点选项卡(选中)→
        确认钮在场 = 选中生效 → 点确认 until 奖励页标题;确认钮未在场 =
        点击未生效 → 脉冲重入(round_wait 原样重跑本节点;gs 未变 idx
        恒定,重点同卡幂等),超限 fail 交外环。本 node 无出边——
        success/fail 即访问终态交回主循环(带 status 的 SUCCESS 走自环
        兜底边 = 无限循环,故脉冲重入只用 round_wait 不建自环边)。
        点确认 = area 点击原语 + until 判效锚(奖励页出现 = 交互落地),
        success_wait 显式。until 失败分支 = 确认连等(点击恒成功锚恒
        不出现 = 框架 round_wait 无界面),消费 ``_confirm_waits`` 计数
        封顶 ``CONFIRM_WAIT_MAX``,超限 round_fail 交外环。

        重入顶部落地复查(确认已发 → 奖励页标题在场 = 交互落地 →
        success;CwScreenPartner 落地复查顶部同款):until 验证轮 = 本
        节点函数重跑,不复查会按「点卡」路径重走,在奖励页帧上确认钮
        恒 miss → 脉冲耗尽假失败。"""
        screen = self.last_screenshot
        if self._confirm_sent:
            if self.round_by_find_area(
                    screen, '货币战争-茶歇奖励',
                    '标识-奖励标题').is_success:
                return self.round_success('已确认交互,画面切茶歇奖励'
                                          '(交回主循环)', wait=0.5)
            self._confirm_sent = False   # 确认未落地(罕见),继续脉冲链
        opts = self._gs_opts()
        idx = pick_option_idx(opts)
        if idx is None:
            return self.round_fail(f'分支选卡无合规项(opts={opts!r})')
        pt = self._gs_point(idx, len(opts))
        self.ctx.controller.mouse_move(pt)
        self.ctx.controller.click(pt)
        selected = self.round_by_find_area(
            self.screenshot(), '货币战争-幕后茶歇',
            A_CONFIRM, success_wait=0.8)
        if not selected.is_success:
            self._confirm_pulses += 1
            if self._confirm_pulses > CwScreenTeaBreak.CONFIRM_REJECT_MAX:
                return self.round_fail(
                    f'选项选中未生效(确认钮持续不在场,'
                    f'>{CwScreenTeaBreak.CONFIRM_REJECT_MAX}轮交外环)')
            log.info('[cw-tea] 选中未生效(idx=%s)脉冲 %s/%s',
                     idx, self._confirm_pulses,
                     CwScreenTeaBreak.CONFIRM_REJECT_MAX)
            return self.round_wait('选卡点击未生效,脉冲重试', wait=1.0)
        rr = self.round_by_find_and_click_area(
            self.screenshot(), '货币战争-幕后茶歇', A_CONFIRM,
            until_find_all=[('货币战争-茶歇奖励', '标识-奖励标题')],
            pre_delay=0.3, success_wait=2.0, retry_wait=1.0)
        if rr.is_success:
            return self.round_success('已确认交互,画面切茶歇奖励(交回主循环)',
                                      wait=0.5)
        self._confirm_waits += 1
        if self._confirm_waits > CwScreenTeaBreak.CONFIRM_WAIT_MAX:
            return self.round_fail(
                f'点确认后奖励页锚恒不出现(确认连等超限,'
                f'>{CwScreenTeaBreak.CONFIRM_WAIT_MAX}轮交外环)')
        self._confirm_sent = True
        return rr

    def _gs_opts(self) -> list[str]:
        """game state 选项文本零参读(缺席/空 = 空表,决策产出 None 显式失败;
        禁控制流回退——消费契约 = design §2.8)。"""
        gs = game_state_from_ctx(self.ctx)
        if gs is None:
            return []
        return list(gs.tea_break_opts.value or [])

    def _gs_point(self, idx: int, opts_len: int) -> Point:
        """game state 坐标伴随域按 idx 取点(守卫断言:缺席/越界 = 恒炸
        禁钳位,机制同 CwScreenPartner 守卫③)。"""
        gs = game_state_from_ctx(self.ctx)
        pts = list(gs.tea_break_opts_xy.value or []) if gs is not None else []
        if len(pts) != opts_len or not (0 <= idx < len(pts)):
            raise AssertionError(
                f'[cw-tea] 坐标伴随域失配(禁钳位): idx={idx} '
                f'len(xy)={len(pts)} len(opts)={opts_len}')
        x, y = pts[idx]
        return Point(int(x), int(y))
