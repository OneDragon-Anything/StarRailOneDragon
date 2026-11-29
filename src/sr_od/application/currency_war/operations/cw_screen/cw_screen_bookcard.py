"""货币战争 星徽秘典四选一画面 op。

OCR 卡名 → decide_star_tome 选卡(点卡即选,弹窗自关);入口 id_mark 校验 +
出口由落地复查判落地(弹窗不在 = 选卡落地)+ 完成承诺固定时长
``CW_OVERLAY_SETTLE_S``。

形态(screens/op-layer.md 两 node 形态):观察 node + 决策动作 node 两
段直继承 SrOperation。观察 node = 入口门(标识-星徽秘典,miss = round_fail
返回主循环重新判定)+ 调底层函数 ``observe_bookcard_screen`` 一次(认一遍 +
上报,识别单一源与画面观察器共用;读法住 ``obs/cw_bookcard_obs``:四张卡的
阵营名全屏 OCR、过观察标准化门〔羁绊注册表两段转换:精确命中 → LCS 相似 +
次高分差拒判;任一张转换失败/歧义/多张归到同一注册名 = 观察失败 round_fail
零写零上报返回主循环重读,op-layer.md §1.1〕、点击点解算〔点 = OCR x 中心 +
x 近邻「星徽卡-N」建档中心 y;任一建档缺失 = 观察失败 round_fail 双域零写〕
→ ``report_screen_bookcard_obs`` 落状态容器 ``star_tome_opts`` /
``star_tome_opts_xy``(空候选不写,闸在 report 内,双域一体,同门同写,
op-layer.md §1.1 :35))→ 读数挂实例属性进决策 node。
决策动作 node = 落地复查顶部(选卡点击已发 → 弹窗不在 = 选卡落地 → 此刻
才写 chosen_tome + 到账登记 + success 返回主循环;在 = 点击未落地 → 清标志重走
重选)→ 决策出口守卫(无 match 局外不设早退支,用户裁决 2026-09-22
全族删门;候选空/返回 None/词表外 = 具名 fail 零盲发[出口③];idx 越界
= 守卫断言[])→ 决策从状态容器零参读 → 点卡
(坐标 = 动作 op 自状态容器 ``star_tome_opts_xy`` 按 idx 取,op-layer.md §1.1
:35)→ round_wait 循环(不烧节点重试预算,无防御上限)。chosen_tome 与
ConfirmTome 到账登记 = 落地复查点留在原位(动作事实边界,不进 report;
ConfirmTome 逻辑推进 = owned 本体直推);本屏 sim 分支 = 不适用(sim 无对应
画面段,事件浮层族即时落定),等价判据主支撑 = 实机已登记行为测试
(test_game_state chosen_record_face chosen_tome 测试 +
test_screen_two_node_family 形态测试;典籍通道真 op 测试补档 =
开放设计注,见 screens/bookcard.md §9)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.bookcard import (
    CwScreenBookcardObs,
)
from sr_od.application.currency_war.kernel.cw_vocab import (
    CwActionPickStarTomeParam,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_flow_const import (
    CW_OVERLAY_SETTLE_S,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_bookcard_observer import (
    observe_bookcard_screen,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenBookcard(CwOperation):
    """星徽秘典四选一:OCR 卡名 → decide_star_tome 选卡(点卡即选,弹窗自关)。
    起点:货币战争-星徽秘典四选一画面;终点:选卡完成弹窗自关(返回主循环)。

    决策面 = 策略器零参决策(打分:target 阵营/board 已有/配方框架;单一
    源 = ``strategies/impl/flow.py::decide_star_tome``),本 op 零选卡倾向
    判断——决策出口守卫:无 match 局外不设早退支(用户裁决 2026-09-22
    全族删门);候选空/返回 None/词表外 = 具名 fail 零盲发(出口③);
    pick idx 越界 = 守卫断言。选卡坐标 = 动作 op 自状态容器 ``star_tome_opts_xy`` 按 idx
    取(坐标单一真相源 = 观察上报,op-layer.md §1.1 :35)。
    """

    SCREEN_NAME: ClassVar[str] = '货币战争-星徽秘典弹窗'
    MARK_AREA: ClassVar[str] = '标识-星徽秘典'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-星徽秘典')
        # 选卡点击已发待落地复查的星徽名(零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)形态):落地复查由决策
        # 动作 node 顶部承载(弹窗不在 = 选卡落地)→ 此刻才写 chosen_tome
        # + 到账登记;弹窗仍在 = 点击未落地 → 重走重选(不留幻影登记)。
        self._pick_pending: str | None = None
        # 观察结果(观察 node 产物,决策动作 node 消费)与候选名读数
        # (坐标生产输入 x 近邻识别标志留观察侧;坐标经 obs ``option_points``
        # 入状态容器 ``star_tome_opts_xy``,op-layer.md §1.1 :35)。
        self._obs: CwScreenBookcardObs | None = None
        self._cards: list[tuple[str, int]] = []

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """入口门 + 调底层函数一次(认一遍 + 上报)→ 决策动作。

        门 miss = round_fail 早退(返回主循环重新判定)。门后调底层函数
        ``observe_bookcard_screen``:卡名 OCR → 标准化门 → 解点 → report 落状态容器
        ``star_tome_opts`` / ``star_tome_opts_xy``。纠不回名单 / 星徽卡区域没建档 =
        观察失败 round_fail 早退、零写零上报返回主循环重读。一张卡都没读到 =
        不算观察失败(候选空由决策动作节点的出口守卫具名 fail 零盲发);
        局外(无对局上下文)不写(底层函数按 session 判)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, self.SCREEN_NAME, self.MARK_AREA, crop_first=False).is_success:
            return self.round_fail('非星徽秘典画面')
        result = observe_bookcard_screen(self.ctx, screen, session=self._session())
        if result.factions_unlisted:
            log.warning('[cw-flow-bookcard] 观察标准化门失败:阵营名转换不到'
                        '羁绊注册表标准名(零写零上报,交回重观察)')
            return self.round_fail('阵营名标准化失败(零写零上报,交回重观察)')
        if result.cards_missing:
            return self.round_fail(
                '星徽秘典缺「星徽卡-N」建档(观察侧解点,双域零写)')
        self._obs = result.bookcard
        self._cards = result.reading.cards
        return self.round_success(wait=0)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=5)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 决策出口守卫 → 零参决策 → 派发 → round_wait。

        落地复查(观察驱动,零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)形态):上轮选卡已发 → 弹窗不在 =
        选卡落地 → 补写 chosen_tome + 到账登记 + success 返回主循环;弹窗仍在 =
        点击未落地 → 重走(重读重选)。

        决策出口守卫(次序:候选空分支 → 返回契约 → 值域;各守卫均在任何
        点击之前——派发即点卡、弹窗自关,选择不可逆,必须派发前拦):
        无 match 局外不设早退支(op-layer.md §1.1;用户裁决 2026-09-22
        全族删门),单跑缺上下文沿正常链路失败即预期——原「盲点卡 1」
        停用申报;候选空 = 具名 fail 零盲发(出口③);返回 None/词表外
        = 具名 fail 零盲发(出口③,消息含原值);idx 越界 = 守卫断言
        AssertionError(op-layer.md §1.3,禁钳位——原「静默钳 0」停用
        申报)。"""
        if self._pick_pending is not None:
            _p = self._pick_pending
            self._pick_pending = None
            if not self.round_by_find_area(
                    self.last_screenshot, self.SCREEN_NAME, self.MARK_AREA,
                    crop_first=False).is_success:
                self._settle_picked_tome(_p)
                return self.round_success('星徽秘典选卡完成(重入观察裁决)',
                                          wait=CW_OVERLAY_SETTLE_S)
        cards = self._cards
        # 决策出口守卫(次序 = 候选空分支 → 返回契约 → 值域;均在任何点击
        # 之前):候选空 = 具名 fail 零盲发(op-layer.md §1.1 出口③)/
        # 返回 None/词表外 = 具名 fail 零盲发(出口③)/idx 越界 = 守卫
        # 断言(op-layer.md §1.3)。
        _match = getattr(self.ctx, 'cw_match', None)
        # 无 match 局外不设早退支(画面 op 不支持局外单独调用,op-layer.md
        #;用户裁决 2026-09-22 全族删门):单跑缺上下文沿正常链路
        # 在此失败即预期,禁回填此类单跑防御分支。
        if not cards:
            return self.round_fail(
                f'决策无有效输出零盲发(候选={len(cards)})')
        pick = _match.strategy.decide_star_tome()
        if not isinstance(pick, CwActionPickStarTomeParam):
            return self.round_fail(
                f'decide_star_tome 决策无有效输出(词表外/None): {pick!r}')
        if not (0 <= pick.idx < len(cards)):
            raise AssertionError(
                f'pick idx 越界(策略器 bug,禁钳位): '
                f'idx={pick.idx} len(候选)={len(cards)} pick={pick!r}')
        pick_name = cards[pick.idx][0]
        log.info('[cw-flow-bookcard] 候选=%s → 选 %s → idx=%d',
                 [c[0] for c in cards], pick_name, pick.idx)
        # 机械部分完成即结束本次访问(零验证:用户裁定——动作层不做效果验证,判效归下一帧观察):弹窗关没关由下一轮落地复查(本方法顶部
        # _pick_pending 分支),chosen_tome/ConfirmTome 到账随裁决出口。
        # round_wait 推进循环(不烧节点重试预算,无防御上限)。
        self._pick_pending = pick_name
        # 选卡链经工厂(点卡即选机械链在 ``CwActionPickStarTomeOp`` 内,
        # 本 op 只决策;定位点 = 动作 op 自状态容器 ``star_tome_opts_xy`` 按
        # idx 取,op-layer.md §1.1 :35)。派发 = 直发策略产实例(idx 即
        # 策略产值;守卫①②③派发前置)。
        from sr_od.application.currency_war.operations.cw_op.cw_action_registry import (
            action_op_for,
        )
        from sr_od.application.currency_war.operations.cw_op.cw_overlay_pick_env import (
            OverlayPickExecEnv,
        )
        _env = OverlayPickExecEnv(op=self, idx=pick.idx)
        action_op_for(pick, self.ctx, _env).execute()
        return self.round_wait('选卡点击已发,重入观察裁决')

    def _settle_picked_tome(self, pick_name: str) -> None:
        """落地复查出口的登记面(弹窗已关 = 选卡落地):到账登记(ConfirmTome:
        owned += 星徽)+ chosen_tome 写端。装备名与注册表对齐
        「X星徽」(标准化阵营名回拼;已是全名则原样)。"""
        if not pick_name:
            return
        from sr_od.application.currency_war.operations.cw_screen._overlay_confirm import (
            register_confirm_arrival,
        )
        _eq_name = pick_name if pick_name.endswith('星徽') else f'{pick_name}星徽'
        _sess = getattr(getattr(self.ctx, 'cw_match', None), 'session', None)
        register_confirm_arrival(_sess, 'ConfirmTome', _eq_name,
                                 produced_by='CwScreenBookcard')
        # GameState 写端(chosen_tome = 卡名,选卡落地后写;单次逻辑写入,
        # 申报豁免;CwScreenMegastar chosen_megastar 同式)。候选读取链在役
        # +建档已登记,tome 非「暂无画面建档」屏——写端自此接通。
        if _sess is not None:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
                game_state_of,
            )
            # 渠道②签名(②类属 = op 类名;sig 必填,校验单一源 =
            # ``kernel/cw_game_state.py::_validate_sig``)
            game_state_of(_sess).write_logic(
                game_state_of(_sess).chosen_tome,
                pick_name,
                produced_by='CwScreenBookcard',
                sig=ChannelSig(family='logic_action',
                               actor='CwScreenBookcard', mode='compute'))
