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
分发即门)→ 观察 node = 左右两卡 OCR 桶一次读(入口帧一次读,与现役决策
体读同帧等价)→ ``report_screen_planner_obs`` 落状态容器 ``planner_opts``
(恒写两卡,空桶照写)→ obs 挂实例属性进决策 node。决策动作 node =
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
from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_events import (
    classify_planner_branch,
)
from sr_od.application.currency_war.kernel.cw_screen_report.planner import (
    CwScreenPlannerObs,
    report_screen_planner_obs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickPlannerParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext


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

    # 卡身选中点击点(⚠️ 23:33 交互已实测确认:卡上半部点击=弹「属性详情」((755,400)/
    # (1225,310) 均触发详情非选中)——**点卡下半部生效选中**(右卡选中+确认亮)。
    # 布局漂移实证:卡上移后固定点 (1225,480) 落卡外 → 未选中 → 确认无效
    # 死循环;防线 = 由 area rect 推导:71% 高度(旧实证点击高度比例)+
    # 详情钮避让 clamp;rect 单一源在 cw_yinlang_star_up.yml。
    CARD_AREA_SCREEN: ClassVar[str] = '货币战争-银狼升星'
    CARD_AREAS: ClassVar[tuple[str, str]] = ('骇入选项-左卡', '骇入选项-右卡')
    # 点卡/确认按住时长(值沿 prep_actions 同族参数实证;漏定义 = live
    # AttributeError——类属性与引用点同批实现的纪律)
    CLICK_PRESS_TIME: ClassVar[float] = 0.15
    # 选中点击高度比例:旧实证 (755/1225,480) 对旧 rect y 280-560 = 卡内 71%
    # (⚠️ 迁移样本 n=1,单次交互实证;半区经验值非充分统计)。
    SELECT_Y_RATIO: ClassVar[float] = 0.71
    # 详情钮避让 = **rect 底缘上移固定比例**:实帧
    # 详情钮带贴卡底(高 20-28px ≈ 卡高 8-10%,含余量取 11%)。绝对 y 常数对
    # 多布局不成立(单帧耦合:弹窗整体下移 >46px 即被压回详情危险半区);
    # 相对几何下布局再漂移恢复「只更 yml」承诺。clamp 语义 = 详情钮在其上方。
    DETAIL_MARGIN_RATIO: ClassVar[float] = 0.11

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-策划事件')
        # 观察结果(观察 node 产物,决策动作 node 消费;options = 入口帧一次
        # 读,恒两元素 0=左卡/1=右卡)。
        self._obs: CwScreenPlannerObs | None = None

    def _card_point(self, idx: int) -> Point | None:
        """卡选中点击点 = area rect 相对几何推导(中心 x,71% 高度)。

        详情钮避让 = rect 底缘上移 DETAIL_MARGIN_RATIO(相对几何
        ——绝对 y 常数对多布局不成立,见类属性注释)。两比例皆 rect 相对,
        布局再漂移时只更 yml rect,本方法零改。area 缺失 = 返回 None
        (建档漂移,调用方显式 round_fail 返回主循环重读,禁兜底坐标——
        用户裁定)。确认钮动画/多步 overlay 零覆盖声明:本方法
        只产选中点,确认链与上报归动作 op,本 op 派发即终结返回主循环。
        """
        area = self.ctx.screen_loader.get_area(
            CwScreenYinLang.CARD_AREA_SCREEN,
            CwScreenYinLang.CARD_AREAS[idx])
        if area is None or area.pc_rect is None:
            return None
        rect = area.pc_rect
        y = min(rect.y1 + int(rect.height * CwScreenYinLang.SELECT_Y_RATIO),
                rect.y2 - int(rect.height * CwScreenYinLang.DETAIL_MARGIN_RATIO))
        return Point(rect.center.x, y)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """左右两卡 OCR 桶一次读 → report 落状态容器(恒写两卡,空桶照写;
        match/gs 缺席的局外兜底路径跳过 report)。

        读屏点改道(sim 统一金路径生成器):装了后端 → 生成器产物
        (经同名 report 落状态容器);否则原读链。live 读链早退形态(卡位 area
        缺失 round_fail)原样返回主循环。"""
        obs = cw_sim_ports.sim_or_live_observation(
            '货币战争-银狼升星', self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        return self.round_success(wait=0)

    def _observe_live(self) -> 'CwScreenPlannerObs | OperationRoundResult':
        """live 观察读链(读屏点改道原样迁移;sim 生成器产物不走本链)。"""
        screen = self.last_screenshot
        # OCR 两卡区域文字:单次全图读(贵操作只算一次),文本归属 =
        # 中心点落入建档两卡 rect(坐标单一真相源 = yml;判定语义 =
        # 中心点,先例 _anchor_hit_full_ocr 同式)。卡位 area 缺失 =
        # 显式 round_fail 返回主循环重读(禁兜底 rect 静默降级——用户裁定
        #;捕获集 = 卡全域 rect,卡内文本全属该卡语义,
        # classify 关键词匹配面不变)。
        _rects: list[Rect] = []
        for _area_name in self.CARD_AREAS:
            _area = self.ctx.screen_loader.get_area(
                CwScreenYinLang.CARD_AREA_SCREEN, _area_name)
            if _area is None or _area.pc_rect is None:
                return self.round_fail(
                    f'卡位 area 缺失:{_area_name}'
                    f'({CwScreenYinLang.CARD_AREA_SCREEN}),'
                    '禁兜底 rect 交回重读')
            _rects.append(_area.pc_rect)
        ocr_map = self.ctx.ocr_service.get_ocr_result_map(
            image=screen, rect=None, color_range=None, crop_first=False,
        )
        left_text, right_text = [], []
        for text, mrl in ocr_map.items():
            if mrl.max is None:
                continue
            cx = mrl.max.center.x
            cy = mrl.max.center.y
            for _i, _rect in enumerate(_rects):
                if _rect.x1 <= cx <= _rect.x2 and _rect.y1 <= cy <= _rect.y2:
                    (left_text if _i == 0 else right_text).append(text)
                    break
        from sr_od.application.currency_war.kernel.cw_events import PlannerOption
        obs = CwScreenPlannerObs(
            on_screen=True,
            options=[PlannerOption(idx=0, text=' '.join(left_text)),
                     PlannerOption(idx=1, text=' '.join(right_text))],
            screen=screen)
        _match = getattr(self.ctx, 'cw_match', None)
        _gs = getattr(_match, 'gs', None) if _match is not None else None
        if _gs is not None:
            report_screen_planner_obs(_gs, obs)
        return obs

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
        # 守卫序 = 先输入、后返回契约、再值域(族规 op-layer.md §1.3;同族
        # 样板 cw_screen_megastar.py::_do_action):空候选不进策略器——
        # 策略器对空候选回落 idx=0,放进去 = 盲选派发。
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
        # 确认错卡/索引崩,拦在取点与派发前——_card_point 内 CARD_AREAS[idx]
        # 与下方 options[pick.idx] 同受本守卫保护;断言分支经框架异常路径计
        # 节点预算)。
        if not (0 <= pick.idx < len(options)):
            raise AssertionError(
                f'[cw][planner] pick idx 越界(策略器 bug,禁钳位): '
                f'idx={pick.idx} len(options)={len(options)} pick={pick!r}')
        target = self._card_point(pick.idx)
        if target is None:
            # 点卡定位点不可派生 = 卡位建档漂移,显式失败返回主循环重读
            #(零派发零点击,禁兜底坐标;用户裁定)。
            return self.round_fail(
                f'卡位 area 缺失:{CwScreenYinLang.CARD_AREAS[pick.idx]}'
                f'({CwScreenYinLang.CARD_AREA_SCREEN}),禁兜底坐标交回重读')
        # 分支类型载荷:判定单源 = kernel
        # classify_planner_branch(装备域优先);随 env 透传给动作 op 上报
        # (确认点击后立即写完整效果分支,单相即时上报)。idx 合法性已由
        # 守卫③ 保证,此处直取(无静默回落——回落 = 禁钳位条款反例)。
        _opt_text = options[pick.idx].text
        branch_type, norm_item = classify_planner_branch(_opt_text)
        log.info('[cw][planner] 策划决策:%s → %s卡(%s) branch=%s/%s',
                 pick.reason, '左' if pick.idx == 0 else '右',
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
