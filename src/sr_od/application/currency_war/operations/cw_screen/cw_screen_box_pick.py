"""货币战争 备战-武装箱选择 四选一画面 op。

武装箱 4 选 1 的访问面 = **独立建档画面**「货币战争-备战-武装箱选择」,
外循环阶段一身份分发进本 op(分发判定单一源 = ``skills/sr-od-dev-currency-war/references/flow/loop.md``
武装箱选卡不属备战动作词表(单选族例外:选卡即终结,判据 =
``screens/README.md`` §3)。链路:备战环 ``CwActionOpenBoxParam`` 点开启
(**终结化**——开箱即结束本次访问)→ 外循环按本画面分发本 op → OCR 卡名 →
选卡决策(局内策略 ``decide_box_card`` 契约面;无 match 局外不设早退
支,用户裁决 全族删门)→ 点卡 → 固定动画等待 → **选卡即终结,返回主循环**
(选卡落地由下一帧观察覆盖)。

决策分层纪律:打分只住机器——策略契约 ``decide_box_card``
(``strategies/impl/cw_strategy.py`` abstract 零参 + ``strategies/impl/flow.py``
实现)与 kernel 机器 ``pick_equipment``(``kernel/cw_equip_value.py``)
是仅有的两处决策面,本 op 禁第二打分实现;``decide_box_card`` 异常留存证据
(完整栈)后显式上抛、返回越界索引同 fail-closed 上抛——两者都禁无声
回落内联打分(策略 bug 禁遮蔽;权威版本 = ``flow/README.md`` §1 决策控制
分层铁律 + ``screens/op-layer.md`` §1.1 出口三语义)。无 match 局外
不设早退支(op-layer.md §1.1「画面 op 不支持局外单独调用」;用户裁决
 全族删门),本 op 不设任何兜底决策路径;
``pick_equipment`` 打分单一源留在策略器 ``decide_box_card`` 消费(策略
器自限域)。

单选族交互(实机实测口径):点卡选中即确认(单步,无独立确认钮);
点卡名带下方一点(y=290,避「查看详情」按钮)。

形态(画面 op 两段式:观察 node → 决策动作 node,直继承 SrOperation):
观察 node = 入口识别标志复验(「标识-请选择」,分发即门,op 内机械复验防误派;
miss 未发 = round_fail 返回主循环按画面重分发)+ 读屏点改道(装了模拟后端 →
生成器产物;否则调底层函数 ``observe_box_pick_screen`` 一次:认一遍 + 上报,识别
单一源与画面观察器共用;读法住 ``obs/cw_box_pick_obs``:「区域-卡名行」OCR 卡名
〔读数闸下限 2 字、上限 = 装备注册表最长名派生〕→ 观察标准化门〔装备注册表两段
转换:分层归一精确命中 → LCS 相似 + 次高分差拒判;任一候选转换失败 = 观察失败
round_fail 零写零上报返回主循环重新识别画面,名字与坐标同进退;重复名合法逐卡
独立归一——屏契约 = ``screens/box_pick.md`` §3〕→ 解点〔候选 x + 卡名带下方
固定 y,观察期一次解出〕→ ``report_screen_box_pick_obs`` 写槽 ``box_card_names`` /
``box_card_names_xy`` 落状态容器(「写槽以本访问将决策为前提」由门 + 非空闸保证;
无对局上下文 → 跳过写)。读空 / 标准化失败 = round_fail 返回主循环重派,禁盲点
首卡兜底——选错不可逆)。决策动作 node 零坐标现算。决策动作 node = 选卡决策
(``_decide_card_index`` 局内专用,fail-closed 契约)→ 选卡链经 ``CwActionPickBoxCardOp`` 派发(点卡选中即确认 +
动画等待 + 自上报住动作 op,机械链契约 = ``skills/sr-od-dev-currency-war/references/flow/action-op.md`` §4;
点击坐标 = 状态容器 ``box_card_names_xy[idx]`` 动作 op 自取)→ 选卡即终结
结束本次访问(单选族例外,判据 = ``screens/README.md`` §3;选卡落地由下一帧
观察覆盖,无落地复查旗标)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.box_pick import (
    CwScreenBoxPickObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickBoxCardParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_box_pick_observer import (
    observe_box_pick_screen,
)
from sr_od.application.currency_war.prep_actions import _OVERLAY_ANIM_WAIT_S
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenBoxPick(CwOperation):
    """武装箱 4 选 1 选卡画面 op(选卡即终结;单选族例外,判据 = screens/README.md §3)。
    起点:货币战争-武装箱 4 选 1 画面;终点:选卡完成(选卡即终结,返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = '货币战争-备战-武装箱选择'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name=CwScreenBoxPick.SCREEN_NAME)
        # 观察结果(观察 node 产物,决策动作 node 消费)。
        self._obs: CwScreenBoxPickObs | None = None
        # 标准化读数 [(标准注册名,卡 x 中心), ...](x 升序;卡名与坐标
        # 一并上报入状态容器 ``box_card_names`` / ``box_card_names_xy``
        # (op-layer.md §1.1 :35 坐标单一真相源 = 观察上报),本 op 零
        # 坐标现算,读数 x 仅供观察侧解点)。
        self._cards: list[tuple[str, int]] = []

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口识别标志复验 + OCR 卡名 → 标准化门/解点 → report 落状态容器。

        两道闸(入口识别标志/读数,均在观察 node):识别标志 miss = 非本画面;
        卡名空 = 未发出通道(变体字型/动画帧)——都 失败结束本次访问,返回主循环重派
        (重观察语境禁猜,禁盲点首卡),report 不调(状态容器不进盲值)。
        标准化门任一候选转换失败同 fail 早退(零写零上报,与「读空」闸
        同型并列;名字与坐标同进退)。"""
        screen = self.last_screenshot
        # 入口识别标志复验(分发即门,op 内机械复验防误派;识别标志 miss = 非本画面
        # → 失败结束本次访问,返回主循环按画面重分发)
        if not self.round_by_find_area(
                screen, CwScreenBoxPick.SCREEN_NAME, '标识-请选择',
                crop_first=False).is_success:
            return self.round_fail('非武装箱选择画面(标识-请选择 miss)')
        # 读屏点改道(sim 统一 3.3 金路径生成器批):装了后端 → 生成器产物
        #(经同名 report 落状态容器);否则原读链。live 读链早退形态(读空闸/
        # 标准化门 round_fail)原样结束本次访问。
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenBoxPick.SCREEN_NAME, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        self._obs = obs
        # 卡名-x 配对自 obs 统一派生(两模式同径;live 原读链内赋值随改道
        # 迁移。坐标域 y 分量仅供动作 op 点卡避让,本配对只留 x)。
        self._cards = [(n, x)
                       for n, (x, _y) in zip(obs.card_names, obs.points,
                                             strict=False)]
        return self.round_success(wait=0)

    def _observe_live(self) -> CwScreenBoxPickObs | OperationRoundResult:
        """实机读链(调底层函数一次:认一遍 + 上报;sim 生成器产物不走本链)。

        底层函数 ``observe_box_pick_screen``:区域 OCR 卡名 → 两道闸(读空/标准化,失败 =
        round_fail 早退零写零上报返回主循环重派)→ 解点 → report 落状态容器。"""
        screen = self.last_screenshot
        result = observe_box_pick_screen(self.ctx, screen, session=self._session())
        if result.cards_unread:
            # OCR 未读卡名(变体字型/动画帧)= 未发出通道:失败返回主循环
            # 重派(重观察语境禁猜),禁盲点首卡兜底(选错不可逆)。
            return self.round_fail('OCR 未读到卡名(变体/动画帧),交回重派')
        if result.names_unlisted:
            log.warning('[cw][boxpick] 观察标准化门失败:卡名转换不到标准'
                        '注册名(零写零上报,交回重观察)')
            return self.round_fail('卡名标准化失败(零写零上报,交回重观察)')
        # 两道闸已过 = 读到且全部纠回,载荷必在(底层函数只在这两条失败路径上留 None)
        assert result.box_pick is not None
        return result.box_pick

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=5)
    def act(self) -> OperationRoundResult:
        """选卡决策 → 选卡链经工厂派发 → 选卡即终结,返回主循环。

        点卡选中即确认 + 动画等待 + 自上报住 ``CwActionPickBoxCardOp``
        (机械链契约 = skills/sr-od-dev-currency-war/references/flow/action-op.md §4;点击坐标 = 状态容器
        ``box_card_names_xy[idx]`` 动作 op 自取,选卡落地归下一帧观察
        覆盖);本 op 只决策(局内;fail-closed 契约)与返回主循环;无 match
        局外不设早退支(op-layer.md §1.1;用户裁决 全族删门)。
        派发实例携真实选中下标(上报 param 即真实选择)。"""
        # 无 match 局外不设早退支(画面 op 不支持局外单独调用,op-layer.md
        #;用户裁决 全族删门):单跑缺上下文沿正常链路
        # 在此失败即预期,禁回填此类单跑防御分支。
        slot = self._decide_card_slot([n for n, _ in self._cards])
        chosen = self._cards[slot - 1][0]
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        _env = OverlayPickExecEnv(op=self, slot=slot)
        action_op_for(CwActionPickBoxCardParam(slot=slot), self.ctx,
                      _env).execute()
        log.info(f'[cw][boxpick] 选卡 {chosen} → 点击已发(选卡即终结,'
                 '交回外循环)')
        return self.round_success(
            f'选卡 {chosen}(选卡即终结,交回外循环)',
            wait=_OVERLAY_ANIM_WAIT_S)

    def _decide_card_slot(self, names: list[str]) -> int:
        """选卡决策(局内专用;状态容器写归观察 node 的
        ``report_screen_box_pick_obs`` 调用,本方法只决策):策略契约
        ``decide_box_card``(fail-closed:异常留存证据上抛/越界上抛,禁
        无声回落)。无 match 局外不设早退支(op-layer.md §1.1;用户
        裁决 全族删门),本方法无兜底分支。返回 1 基槽号(1..len(names))。"""
        try:
            slot = self.ctx.cw_match.strategy.decide_box_card().slot
        except Exception:   # noqa: BLE001  留存证据后显式上抛,禁无声回落
            import traceback

            log.error('[cw!][boxpick] decide_box_card 异常(留证后上抛):\n%s',
                      traceback.format_exc())
            raise
        if not (1 <= slot <= len(names)):
            raise ValueError(
                f'decide_box_card 返回越界槽位 {slot}(实读卡数 '
                f'{len(names)});策略契约违约 fail-closed,禁回落内联选卡')
        return slot
