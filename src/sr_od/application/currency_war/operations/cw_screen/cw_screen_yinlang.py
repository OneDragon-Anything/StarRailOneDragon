# live-verified:坐标来自实机对局当场实测
# (左卡中心 (755,400) 命中选中)。机制见
# docs/game/currency_war/research/equipment_mechanics.md §7 策划事件(用户口述)。

"""货币战争 银狼「我来当策划」策划事件 overlay 处理 op。

银狼首次升 2 星(及 5 费升 2 星)触发的二选一 overlay:
- 首次:选项含「升费」(卡面「提升费用至 4 费」;升费分支 = 变为下一个
  费用档的 1 星银狼LV.999 [口述·权威];机制单一源 =
  docs/game/currency_war/research/equipment_mechanics.md §7)
  vs 其他(破解芯片/专属装备)
  → **默认选升费**(成长滚动投资前提;用户口述:选了升费新费档银狼刷进商店,
  不选则停留当前费用——机会只有一次);
- 5 费升 2 星:两选项都是装备(无法升费),任选其一。

识别:OCR 左/右卡区域,找「提升费用」字样 → 那张是升费卡;无 → 任选(左)。
点卡 = 机械单发(用户裁定:详情面板检测拆,用户定性 = 详情
弹出 = 点错所致)——选卡后可能自动弹「属性详情」面板(点错区所致),
不判不关,后果归下一帧重入(外循环按当前画面重分派自愈)。

形态:观察 node + 决策动作 node 两
段直继承 SrOperation。本屏无 op 内入口门(入口判定归主循环阶段一身份分发,
分发即门)→ 观察 node = 读屏点改道(装了模拟后端 → 生成器产物;否则调底层函数
``observe_planner_screen`` 一次——``analyze_screen`` 在策划事件画面上写状态的入口调的
也是它,识别单一源;读法住 ``obs/cw_planner_obs``:左右两卡文字一次读)——它经
``report_screen_planner_obs`` 落状态容器 ``planner_opts``
(恒写两卡,空桶照写;有对局上下文就写;卡区域没建档 = 这一轮失败、不写)→ obs 挂实例属性进决策 node。决策动作 node =
零参决策 → ``classify_planner_branch``
分支类型 → 组装 env → 选卡确认链派发即 ``round_success`` 终结返回主循环
(``skills/sr-od-dev-currency-war/references/flow/action-op.md`` §1 与 §5 PickPlanner 行:动作 op 确认
点击后立即上报完整效果分支,零落地复查、零落地补写面——确认未生效 =
代码 bug,overlay 残留由外循环按当前画面重识别重派)。本屏无 chosen_* 写端(选择存证行已停用);
本屏 sim 分支 = 后端呈现本屏模态时合成两卡候选写槽
(sim/cw_sim_backend.py::SimBackend._present_planner_options,按现费用档
定升费卡与非升费卡),观察经生成器 ``gen_planner`` 回读同槽。决策出口 =
选卡族三守卫(候选空具名 fail / 返回契约 / 越界断言,op-layer.md §1.1
出口③ / §1.3),等价判据 = test_cw_screen_yinlang(守卫剧本)+
test__present_planner_options(候选合成与升费链);接入调用/基建测试补档 =
开放设计注,见 screens/planner.md §9)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_events import (
    classify_planner_branch,
)
from sr_od.application.currency_war.kernel.cw_screen_report.planner import (
    CwScreenPlannerObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickPlannerParam,
)
from sr_od.application.currency_war.obs.cw_planner_obs import (
    CARD_AREAS,
    planner_card_point,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_yinlang_observer import (
    observe_planner_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from one_dragon.base.geometry.point import Point
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenYinLang(CwOperation):
    """银狼 2 星奖励画面(用户 定名;弹窗标题「我来当策划」,银狼升
    起点:货币战争-银狼奖励画面出现;终点:处理完成,画面离开(返回主循环)。
    2★ 时触发——非随机事件):OCR 两卡 → 策略选卡 → 确认 → 关详情面板。
    两选项=扑满病毒(敌人变扑满)vs 升费卡(升费分支 = 变为下一个费用档的
    1 星银狼LV.999,单位身份保持银狼LV.999、费用档升一级、星级为 1 星
    [口述·权威]);选卡委托 kernel 纯函数 decide_planner 打分
    (升费卡基础分最高,
    target 银狼线加成/银狼不在场降权;弱化/装备类按通用原则评分)——
    handler 不写死优先级,「何时升费非最优」由策略模块表达(用户定调必接策略)。"""

    # 两卡矩形和确认钮建档在的画面;点卡身的位置按 obs/cw_planner_obs 的比例常量从矩形推出来。
    CARD_AREA_SCREEN: ClassVar[str] = '货币战争-银狼升星'
    # 点卡/确认按住时长(值沿 prep_actions 同族参数实证;漏定义 = live
    # AttributeError——类属性与引用点同批实现的纪律)
    CLICK_PRESS_TIME: ClassVar[float] = 0.15

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-策划事件')
        # 观察结果(观察 node 产物,决策动作 node 消费;options = 入口帧一次
        # 读,恒两元素 slot 1=左卡/2=右卡)。
        self._obs: CwScreenPlannerObs | None = None

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    def _card_point(self, slot: int) -> Point | None:
        """卡选中点击点,几何推导住 ``obs/cw_planner_obs.planner_card_point``(画面 op 点卡和给 agent
        的点击点同一个函数)。``slot`` 是左右卡 1 基物理槽位(1 = 左、2 = 右);卡区域没建档 = None
        (调用方显式 round_fail 返回主循环重读,禁兜底坐标——用户裁定)。"""
        return planner_card_point(self.ctx, slot)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """读屏点改道 + 调底层函数一次 → 决策动作。

        读屏点改道(sim 统一金路径生成器):装了后端 → 生成器产物
        (经同名 report 落状态容器);否则调底层函数 ``observe_planner_screen``
        (认一遍 + 上报)。卡区域没建档 = 这一轮失败,原样返回主循环。"""
        obs = cw_sim_ports.sim_or_live_observation(
            '货币战争-银狼升星', self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenPlannerObs | OperationRoundResult:
        """live 观察读链:调底层函数 ``observe_planner_screen`` 一次(认一遍 + 上报);sim 生成器产物不走本链。

        卡位 area 缺失 = 显式 round_fail 返回主循环重读(禁兜底 rect 静默降级——用户裁定)。"""
        result = observe_planner_screen(
            self.ctx, self.last_screenshot, session=self._session())
        if result.planner is None:
            return self.round_fail(
                f'卡位 area 缺失:{result.reading.missing_area}'
                f'({CwScreenYinLang.CARD_AREA_SCREEN}),'
                '禁兜底 rect 交回重读')
        return result.planner

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=5)
    def act(self) -> OperationRoundResult:
        """零参决策 → 分支类型判定 → 组装 env → 派发即 ``round_success`` 终结。

        动作 op ``CwActionPickPlannerOp`` 确认点击后立即上报完整效果分支
        (单相即时上报,权威版本 = ``skills/sr-od-dev-currency-war/references/flow/action-op.md`` §1  与
        PickPlanner 行)——本 op 派发即终结返回主循环重新观察,零重入
        裁决轮、零证据标志(确认未生效 = 代码 bug,overlay 残留由外循环按
        当前画面重识别重派)。"""
        options = self._obs.options if self._obs is not None else []
        # 守卫① 决策输入:候选空 = 具名 fail 零盲发(op-layer.md §1.1 出口③)。
        # 守卫序 = 先输入、后返回契约、再值域(族规 op-layer.md §1.3):
        # 空候选不进策略器——
        # 策略器对空候选回落 slot=1,放进去 = 盲选派发。
        if not options:
            return self.round_fail(
                '[cw][planner] 决策无有效输出零盲发(候选空 options=0)')
        # 策略层决策(唯一入口 = 策略对象,handler 禁 kernel 直调——决策
        # 控制分层铁律,flow/README.md §1;写槽已由 report 落状态容器 → 零参
        # 决策)。无 match 局外兜底决策支已删(用户裁决 全族
        # 删门,op-layer.md §1.1「画面 op 不支持局外单独调用」):单跑缺
        # 上下文沿正常链路失败即预期,禁回填此类兜底分支。
        pick = self.ctx.cw_match.strategy.decide_planner()
        # 守卫② 返回契约:词表外/None = 具名 fail 含原值留存证据
        #(注解的运行期执行;族规 = op-layer.md §1.3)。
        if not isinstance(pick, CwActionPickPlannerParam):
            return self.round_fail(
                f'decide_planner 决策无有效输出(词表外/None): {pick!r}')
        # 守卫③ 值域:越界 = 断言恒炸禁钳位(op-layer.md §1.3;越界放行会
        # 确认错卡/索引崩,拦在取点与派发前——_card_point 内 CARD_AREAS[slot - 1]
        # 与下方 options[pick.slot - 1] 同受本守卫保护;断言分支经框架异常路径计
        # 节点预算)。
        if not (1 <= pick.slot <= len(options)):
            raise AssertionError(
                f'[cw][planner] pick slot 越界(策略器 bug,禁钳位): '
                f'slot={pick.slot} len(options)={len(options)} pick={pick!r}')
        target = self._card_point(pick.slot)
        if target is None:
            # 点卡定位点不可派生 = 卡位建档漂移,显式失败返回主循环重读
            #(零派发零点击,禁兜底坐标;用户裁定)。
            return self.round_fail(
                f'卡位 area 缺失:{CARD_AREAS[pick.slot - 1]}'
                f'({CwScreenYinLang.CARD_AREA_SCREEN}),禁兜底坐标交回重读')
        # 分支类型载荷:判定单源 = kernel
        # classify_planner_branch(装备域优先);随 env 透传给动作 op 上报
        # (确认点击后立即写完整效果分支,单相即时上报)。slot 合法性已由
        # 守卫③ 保证,此处直取(无静默回落——回落 = 禁钳位条款反例)。
        _opt_text = options[pick.slot - 1].text
        branch_type, norm_item = classify_planner_branch(_opt_text)
        log.info('[cw][planner] 策划决策:%s → %s卡(%s) branch=%s/%s',
                 pick.reason, '左' if pick.slot == 1 else '右',
                 _opt_text[:24], branch_type, norm_item or '-')
        # 点卡选中 → 确认链经注册表工厂 ``action_op_for`` 派发
        # ``CwActionPickPlannerOp``(替身函数的接缝(stub seam)= 工厂派发调用点,测试经
        # monkeypatch ``action_op_for`` 承接);
        # 决策半(策略选卡/分支类型判定)见上方,派发实例 = 策略 pick 本体,
        # 机械参数 target 经 env 传递。派发即 round_success 终结返回主循环
        # (效果分支已在动作 op 内即时上报;确认未生效 = 代码 bug,外循环
        # 按当前画面重识别重派)。
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        _env = OverlayPickExecEnv(op=self, target=target,
                                  branch_type=branch_type, norm_item=norm_item)
        action_op_for(pick, self.ctx, _env).execute()
        return self.round_success('策划选卡已派发(结果已即时上报)')
